# HeDesk — Queue + Billing audit & Pharmacy module · Final report
_December 2026_

## 1. Existing architecture findings (audit)

**Queue (before)** — queue entries lived directly on the `appointments` collection with
`queue_status ∈ {waiting, in_progress, done, skipped}` and a `queue_number` for walk-ins.
One shared page served everybody. Gaps found:
* no `called` state (calling a patient jumped straight into consultation) and no `cancelled`
* no priority, no explicit position / reordering
* no distinction between `called_at` and `consultation_started_at`
* **CALL NEXT auto-completed the current consultation** (COMPLETE and CALL NEXT were one click)
* **no concurrency guard** — two users could call/serve the same patient
* no Reception vs Doctor separation, no "billing pending" worklist
* queue entries were not linked to a `visit`

**Billing (before)** — `invoices` with embedded `payments[]`, statuses `unpaid|partial|paid`.
Partial payments, mixed methods and UPI refs already worked. Gaps:
* no `draft` / `cancelled` status
* no payment ledger → no `received_by`, no duplicate-payment protection
* invoices were not linked to a visit / queue entry
* **receptionists were blocked** from `/api/invoices` and payments (`require_admin_or_doctor`)

**Other** — no audit trail for staff actions (only the patient-app API logged events);
no realtime channel. ⚠️ The brief assumed Supabase/PostgreSQL (RLS, RPC); HeDesk runs
**FastAPI + MongoDB**, so the same guarantees were implemented with clinic-scoped queries,
atomic conditional updates and an append-only ledger collection (confirmed with the user).

## 2. Changes made

### Queue engine v2 (`backend/routes/queue.py`)
* Canonical lifecycle `waiting → called → in_consultation → completed`, plus `skipped`
  (recallable) and `cancelled`. Legacy values are accepted and mapped (`core.normalize_queue_status`).
* New fields per entry: `priority`, `position`, `called_at`, `consultation_started_at`,
  `completed_at`, `skipped_at`, `cancelled_at`, `visit_id`, `queue_date`.
* Every transition is a single atomic `find_one_and_update` guarded by the allowed source
  statuses → a conflicting action returns **409** instead of corrupting state.
* CALL NEXT no longer completes anybody; COMPLETE CONSULTATION is an explicit action and
  **never touches invoice/payment state**.
* Starting a consultation opens (or reuses) the `visit` for that encounter.
* Legacy one-click behaviour preserved at `POST /api/queue/call-next-legacy`.

### Billing (`backend/routes/billing.py`)
* `require_billing_access` → admin, doctor, **receptionist**, super admin.
* Invoice statuses now include `draft` and `cancelled`; `partially_paid` accepted as an API
  alias of the stored `partial`. `POST /api/invoices/{id}/cancel` refuses once money arrived.
* New **payments ledger** (`db.payments`): `invoice_id, amount, payment_method,
  transaction_reference, paid_at, received_by` + `client_payment_id` idempotency key
  (unique partial index) → duplicate payment rows are impossible; overpayment is rejected.
* Invoices link to `visit_id` / `appointment_id`; `GET /api/invoices/{id}/payments`.

### Pharmacy & inventory (`backend/routes/pharmacy.py`, new)
Collections: `clinic_medicines`, `medicine_batches`, `pharmacy_suppliers`,
`pharmacy_purchases` (items embedded), `pharmacy_dispensations`,
`pharmacy_inventory_transactions` (append-only ledger), `pharmacy_returns`.
* Stock leaves **only** when reception confirms dispensing.
* **FEFO** allocation — nearest expiry first; expired batches are never allocated.
* Each deduction is a conditional update `{qty_available: {$gte: n}}` → never negative,
  safe under concurrency; partial allocation failures are rolled back.
* Duplicate protection: atomic `pending → processing` claim, optional `idempotency_key`,
  and a **cumulative cap** — `dispensed − returned` per medicine can never exceed the
  prescribed quantity, across any number of dispensing sessions.
* Partial dispensing deducts only what was handed over; only the newly handed-over units
  are billed (topping up never re-charges the patient).
* Returns restore stock into the original batch, are capped by what was dispensed and
  duplicate lines in one request are merged.
* Prices: MRP per batch (GST-inclusive), GST % per medicine, split out for reporting.

### Audit trail
`core.log_audit` appends every queue and billing/pharmacy action to `db.audit_logs`
(check-in, token, assign, call, start, skip, recall, complete, cancel, invoice create/cancel,
payment, stock received, dispensed, return, adjustment).

## 3. Database / migrations
Idempotent, additive, data-preserving (run at startup in `server.py`):
* `in_progress → in_consultation`, `done → completed`, `queue_date` backfilled from `date_time`.
* Indexes: queue (clinic+date+status, clinic+doctor+date), `queue_versions`, token counters,
  payments (unique `payment_id`, partial-unique `client_payment_id`), invoices by
  appointment/visit, medicines, batches (clinic+medicine+expiry), dispensations
  (unique id, prescription, partial-unique `idempotency_key`), ledger, purchases, suppliers.

## 4. API surface added
Queue: `GET /queue/board`, `GET /queue/version`, `GET /queue/stream` (SSE),
`POST /queue/check-in`, `POST /queue/call-next`,
`POST /queue/{id}/{call|start|complete|skip|recall|requeue|cancel|assign-doctor|priority}`,
`POST /queue/reorder`.
Billing: `POST /invoices/{id}/cancel`, `GET /invoices/{id}/payments`, `GET /invoices?patient_id&status`.
Pharmacy: `/pharmacy/medicines` (CRUD + `/batches`), `/pharmacy/suppliers`,
`/pharmacy/purchases`, `/pharmacy/stock/adjust`, `/pharmacy/prescriptions/pending`,
`/pharmacy/dispensations` (+ `/confirm`, `/cancel`), `/pharmacy/returns`,
`/pharmacy/alerts`, `/pharmacy/transactions`, `/pharmacy/reports/summary`.

## 5. UI changes (existing HeDesk design system)
* `/queue` — one page, role-aware: **Doctor view** (current patient, next up, CALL NEXT /
  START / SKIP / RECALL / COMPLETE, history, prescribe) and **Reception view** (check-in with
  patient search, priority, reorder, doctor reassignment, with-the-doctor list, **billing
  pending** with one-click collect, completed list). Admin can toggle.
* Realtime over **SSE** (`useQueueBoard`) with version-polling fallback.
* `CollectPaymentDialog` — records a payment on the existing bill or creates one, supports
  partial amounts and UPI/UTR references, idempotency key per dialog.
* `/pharmacy` — tabs: Dispensing · Inventory · Purchases · Reports, with
  `DispenseDialog`, `MedicineFormDialog`, `ReceiveStockDialog`, `ReturnDialog`.
* Prescription dialog now has catalogue autocomplete (live stock) **and a Qty column**;
  free-typed medicines still work.
* Sidebar: new **Pharmacy** entry.

## 6. Queue statuses
`waiting` · `called` · `in_consultation` · `completed` · `skipped` · `cancelled`
(legacy `in_progress`/`done` accepted and mapped).

## 7. Billing workflow
Consultation completed → entry appears in **Billing pending** → invoice (`draft`/`unpaid`)
→ one or more payments (cash / UPI + UTR / card / other, full or partial) → `partial` → `paid`.
Dispensing adds a separate pharmacy bill or appends to an open bill (reception chooses).
Payment status and queue/dispensing status are fully independent in both directions.

## 8. Tests
* `tests/test_iter22_queue_billing.py` — 16 tests: full workflow, walk-in, skip+recall,
  multi-doctor, priority, partial payment + ledger + idempotency + overpay guard, draft /
  cancel, SSE stream, reconnect persistence, concurrent start (one 200 + one 409), permissions.
* `tests/test_iter23_pharmacy.py` — 22 tests: catalogue, receiving, FEFO, insufficient stock,
  partial dispensing, duplicate confirm, idempotent replay, concurrent confirm, append-to-bill,
  no-bill, worklist, **cumulative cap / top-up**, returned-units reopen, duplicate return lines,
  aggregated payment status, alerts, negative-stock guard, reports, auth isolation.
* `tests/test_phaseB_queue.py` updated to the new CALL NEXT semantics; stale
  receptionist-403 billing assertions updated to the new policy.
* UI verified by the testing agent: iteration 22 (queue/billing, 14/15) and
  iteration 24 (pharmacy retest — over-dispensing fix verified end-to-end).

## 9. Assumptions
* MongoDB, not Supabase (confirmed with the user) — no RLS/RPC; isolation is enforced by
  `clinic_id` on every query plus role dependencies.
* MRP is GST-inclusive (standard Indian pharmacy practice); GST is split for reporting.
* Priority/reordering is limited to admin + reception; CALL NEXT/RECALL to doctor + admin.
* `partial` remains the stored invoice status, `partially_paid` is an accepted alias.

## 10. Remaining issues / notes
* **Environment-only test failures (pre-existing, not code):** DOCX/logo/banner uploads
  return "Storage not available" in this pod; `/api/public/*` patient-app tests fail because
  `PATIENT_APP_API_KEY` differs from the test fixture; Razorpay/SMS tests are plan-gated (402);
  two super-admin list tests are pagination-brittle after many test signups.
* Minor UX: the "Recent dispensing" row aggregates a prescription's dispensing events; the
  payment badge now aggregates across linked invoices (`unpaid/partial/paid`).
* Doctor view has no inline "Prescribe" on the queue card for a *called* (not yet started)
  patient — prescribing is available once the consultation starts, and from the patient page.
