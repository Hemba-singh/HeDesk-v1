# hedesk — PRD

## Original Problem Statement
Multi-tenant SaaS web app called "hedesk" — a Patient Appointment & Record Manager for small clinics in India.
Tech: FastAPI + React + MongoDB. Mobile responsive. Indian context (₹, +91 phone format).

## User Personas / Roles
- **Super Admin** — manages subscriptions and clinics (deferred)
- **Clinic Admin / Doctor** — manages own clinic data (✅ implemented)
- **Receptionist** — books appointments, checks in patients (role exists, dashboard same)

## Architecture
- **Multi-tenant**: every collection has `clinic_id`, queries filter on it
- **Auth**: JWT email/password (httpOnly `access_token` cookie, 12h) + Emergent Google OAuth (httpOnly `session_token` cookie, 7d)
- **Storage**: Emergent Object Storage for prescription images
- **SMS**: MSG91 V5 Flow API (Indian DLT-compliant). Returns 503 with setup instructions when `MSG91_AUTH_KEY` / `MSG91_TEMPLATE_ID` not configured. Requires server IP whitelisted in MSG91 account.

## Implemented (2026-04-26 / 2026-05-10 / 2026-06-05)

### Backend Refactor — Modular routes (2026-06-11)
- **server.py 3360 → 95 lines**, split into `core.py` (497 lines: app, db, models, auth deps, slug/MSG91/schedule helpers, auto-export `__all__`) + `routes/{auth,patients,prescriptions,appointments,billing,clinic,microsite,admin,seed}.py`.
- **Zero behavior changes** — same endpoints, same auth, same multi-tenant isolation. Verified via `testing_agent_v3` iteration_12: 185/189 backend (4 failures are stale tests for old pricing 799 vs current 699; not regressions), 100% frontend.
- **Refactor fixes applied during testing**: 
  - Added `StripeCheckout`, `CheckoutSessionRequest` to `__all__` (now auto-computed via `globals()` filter to prevent recurrence)
  - Re-added `CORSMiddleware` registration in server.py
  - Re-added `/api/` root + `/api/system/integrations` endpoint
  - Fixed duplicate `FileText` import in PatientDetail.jsx (CRITICAL — was breaking React build)
- **`core.py.__all__` is now self-maintaining** — uses `globals()` filter to auto-include every helper/model/constant, so future additions don't need manual `__all__` updates.
- `server_old.py` retained as rollback reference.

### Premium Landing Page Redesign (2026-06-14)
- **Complete rewrite** of `/app/frontend/src/pages/Landing.jsx` (~860 lines) — dark glassmorphism aesthetic inspired by Linear/Stripe/Notion/Vercel.
- **Sections**: animated background (gradient mesh + floating orbs + noise), floating glass navbar (shrinks on scroll), hero with parallax dashboard mockup + 4 floating stat cards with `framer-motion` count-up, 8-card feature grid, 7-step workflow flow, browser-mockup microsite showcase, auto-scrolling testimonial marquee, 3-tier pricing (Pro highlighted), gradient CTA, multi-column footer.
- **Tech**: installed `framer-motion@12.40.0`. Custom CSS keyframes added to `index.css` (`float-slow`, `float-slower`, `marquee`) with `prefers-reduced-motion` respect.
- **Animations**: section-reveal fade-up, staggered card entrance, hover lift, scroll-driven dashboard `scale + y + rotateX`, animated number counters using `useInView` + `animate()`, infinite testimonial marquee with edge fade mask.
- **Design tokens**: `bg-[#05060f]` base, blue→indigo gradient accents, `bg-white/[0.04]` glass surfaces, `backdrop-blur-xl` (24px+), border-white/10, multi-stop radial glows.
- **Accessibility**: semantic `<header>`/`<aside>`/`<section>`/`<dl>`, ARIA labels on icon-only social links, motion-reduce safe, mobile-first responsive (390 → 1920).
- **SEO**: PageMeta on root, canonical to `https://hedesk.help/`, dense semantic copy (175+ words on hero alone).


### Public API — Patient self-data endpoints (2026-06-14)
- `GET /api/public/me/appointments?scope=all|upcoming|past&limit=N` — paginated patient view of their own appointments across every clinic.
- `GET /api/public/me/prescriptions?limit=N` — all prescriptions written for the patient.
- `GET /api/public/me/invoices?status=paid|unpaid&limit=N` — invoices with embedded `public_share_path` link for one-tap PDF download.
- Each item includes an inlined `clinic: {name, phone, slug}` mini-object so the mobile app can render the card without a second API call.
- **Cross-tenant isolation**: identity is resolved via `patient_app_user_id` link on `db.patients` (set when booking through API) OR phone-number last-10 match (so existing clinic patients also see their data after signing up). A brand-new patient app user with no matching records sees empty arrays — verified by test.
- Tests: 29/29 pytest pass (8 new tests covering `/me/*` endpoints + isolation).


### Public Patient App REST API (2026-06-14)
- **New module** `/app/backend/routes/public_api.py` (~430 lines) — secure REST API for the standalone HeDesk Patient mobile app. Registered in `server.py`.
- **Endpoints** (all under `/api/public/*`):
  - Discovery: `GET /public/clinics`, `/public/clinics/{id}`, `/public/doctors`, `/public/doctors/{id}`, `/public/slots/{doctor_id}?date=YYYY-MM-DD`
  - Auth: `POST /public/auth/signup`, `/public/auth/login`, `GET /public/auth/me` (returns 30-day JWT signed with `PATIENT_JWT_SECRET`)
  - Booking: `POST /public/payment/order` (creates Razorpay order), `POST /public/payment-success` (signature verify), `POST /public/book-appointment` (atomic pay-first flow)
- **Security stack**:
  - `X-API-Key` header gate — constant-time compare against `PATIENT_APP_API_KEY` env var
  - Patient JWT (HS256, separate secret from staff JWTs; subject = `papp_*` user id)
  - In-memory token-bucket rate limiter (60/min default, 10/min auth + booking)
  - Razorpay HMAC-SHA256 signature verification on every booking
  - Pydantic models with `EmailStr`, `Field(min/max)` and `pattern` validators
  - Every endpoint writes to `db.audit_logs` (event, ip, user agent, status, payload summary)
- **Booking flow** (pay-first):
  1. Patient app POSTs to `/public/payment/order` → server creates Razorpay order, stores pending txn in `db.payment_transactions`
  2. App opens Razorpay checkout → patient pays
  3. App calls `/public/payment-success` to verify signature on the client side (fail fast)
  4. App calls `/public/book-appointment` with payment artefacts → server re-verifies signature, validates slot is still free, creates appointment (`source: "patient_app"`) + paid invoice, marks txn `complete`, queues email to clinic admin
  5. Appointment immediately visible in clinic dashboard via existing `/api/appointments` endpoints
- **Notifications**: Resend email to first admin/doctor of the clinic on successful booking (best-effort, never blocks response).
- **Idempotency**: re-calling `/public/book-appointment` with the same `razorpay_order_id` returns the original appointment, not a duplicate.
- **Testing**: `tests/test_iter17_public_api.py` — 21/21 pytest pass covering API key gate, JWT auth, discovery, signature verification, error cases, audit log persistence, and multi-tenant integration (verifies a public-API booking surfaces in `db.appointments` for clinic staff).
- **Docs**: `/app/backend/PUBLIC_API.md` — endpoint reference + error codes + env vars for the mobile app team.


### Workflow Optimisation — Quick Actions everywhere (2026-06-14)
- **Backend**:
  - New `POST /api/invoices` — standalone invoice creation (no visit_id required). Validates patient ownership; supports optional `payment_method` and `status` so it can also create a paid invoice in one call.
  - `InvoiceUpdate` model extended with optional `payment_method` enum (`cash` | `upi` | `card` | `bank_transfer`); `PUT /api/invoices/{id}/status` persists it on transition to paid.
- **Frontend — Patient creation split-save** (`PatientDialog`): 5 actions after filling the form — `Save only` + grid of 4 quick buttons: `Save & Book`, `Save & Queue` (walk-in), `Save & Bill`, `Save & Paid`. The parent `Patients` page chains the secondary action (navigate to /appointments with patient pre-selected, POST walk-in, open `QuickBillDialog`).
- **Frontend — `QuickBillDialog`** (`/app/frontend/src/components/QuickBillDialog.jsx`): Shared modal used from Patient dialog, Patient profile menu, Dashboard, etc. Two modes: `bill` (just create) and `paid` (create + collect with method picker). Amount prefilled from `clinic.default_consultation_fee`; falls back to ₹500. Method picker exports `MethodPicker` + `PAYMENT_METHODS` constant for reuse.
- **Frontend — Billing**:
  - `Mark paid` now opens a `pay-method-dialog` with Cash / UPI / Card / Bank picker. One tap marks paid and persists the method.
  - Each invoice row shows the payment method tag (CASH / UPI / CARD / BANK) next to the Paid badge.
  - Added `Printer` button (`print-{id}`) — opens the PDF in a new tab and triggers `window.print()`.
- **Frontend — Dashboard**: New 6-item quick action bar (`dashboard-quick-actions`) above the stats — New Patient, Walk-in, New Appointment, Generate Bill, Mark Paid, Today's Queue. Each uses router state to auto-open the destination dialog on landing.
- **Frontend — Patient Profile**: Added a "Quick actions" dropdown (`patient-quick-actions-trigger`) with 7 workflow shortcuts — Book Appointment, Add to Queue, Create Prescription, Generate Bill, Mark Paid, Schedule Follow-up, View History.
- **Frontend — Follow-up trigger expanded**: Now also fires after `Save & Paid` and `Mark Paid` on patient profile (previously only after prescription save).
- **Testing**: iter_16 — backend 9/9, frontend 5/5 pass.


### Quick Actions + WhatsApp + Follow-Up Workflow (2026-06-14)
- **Backend**: New `POST /api/invoices/{invoice_id}/duplicate` endpoint clones an invoice as a fresh draft (unpaid, new share_token, `duplicated_from` audit field). Multi-tenant safe (9/9 pytest in iter_13). Lives in `routes/billing.py`.
- **WhatsApp helper** `/app/frontend/src/lib/whatsapp.js`: `buildWhatsAppLink(phone, msg)`, `openWhatsApp`, `formatAppointmentDateTime`, and reusable `TEMPLATES` (appointmentReminder / invoiceShare / generalMessage). Normalises Indian phone to +91.
- **Global FAB** `/app/frontend/src/components/FloatingActionButton.jsx` mounted in `AppLayout`. Context-aware: Walk-in, New Appointment, New Patient everywhere; on `/patients/{id}` it adds an extra "New visit + invoice" action. Hidden on `/login`, `/`, `/signup`, `/forgot-password`, `/reset-password`. Dispatches `hedesk:fab` CustomEvent for in-page handlers; uses router navigate state for cross-page handoff.
- **Quick Actions in tables**:
  - Patients rows → `whatsapp-patient-{id}`, `book-patient-{id}` (before View)
  - Billing rows → `whatsapp-invoice-{id}`, `duplicate-invoice-{id}` (before share/PDF)
  - Appointments cards → `whatsapp-{appointment_id}` (replaces old SMS bell)
  - Dashboard today's schedule → `whatsapp-btn-{appointment_id}` (green icon)
  - PatientDetail header → `whatsapp-patient-btn` (full button next to Edit)
- **SMS → WhatsApp swap**: All `reminder-{id}` SMS buttons removed app-wide. Backend MSG91 routes intentionally retained for future automated reminders.
- **Book Follow-Up modal** `/app/frontend/src/components/FollowUpDialog.jsx`: Appears automatically after saving a new prescription (not on edit). Offers +3 / +7 / +14 / +30 day chips, custom date/time, Skip / Book / Book&WhatsApp actions. Default time 10:00, default chip +7d.
- **Testing**: iter_15 — 5/5 frontend flows pass at 100%; iter_13 — backend 9/9 pytest pass. Test report at `/app/test_reports/iteration_15.json`.


### Branding Suite — Run 3 (2026-06-11)
- **DOCX export** — `python-docx` integrated. New endpoints: `GET /api/invoices/{id}/docx` (admin/doctor) and `GET /api/prescriptions/{id}/docx` (all roles). DOCX honors clinic `primary_color` + tagline + license + medicines table for Rx.
- **Subdomain microsite** — `detectMicrositeSlug()` in `App.js` matches `<slug>.hedesk.in` / `<slug>.hedesk.help` (excluding www/app/admin/api/dashboard). When detected, microsite mounts at root path. `MicrositeLayout` accepts `subdomainSlug` prop and exposes `basePath` via context; child pages use `basePath` for navigation. Path-based `/c/<slug>` continues to work unchanged.
- **Closure broadcast polish** — `PUT /api/clinic/status` now always returns `affected_count` (both configured + unconfigured paths) for consistent UI handling.
- **UI polish** — DOCX download buttons added next to existing PDF buttons in Billing (`docx-{id}`) and PatientDetail Rx tab (`docx-rx-{id}`).
- **Verified** — `testing_agent_v3` iteration_11: Backend 15/15, Frontend 100%. Static review of subdomain regex confirmed correct.

### Branding Suite — Run 2 (2026-06-11)
- **Clinic slug** — auto-generated on signup from clinic name, unique, editable via `PUT /api/clinic/slug` (admin/doctor, 409 on collision). Legacy clinics get slugs backfilled on first settings read.
- **Public microsite** — `/c/<slug>` routes outside auth: Home (hero + features), About (location + status), Doctors (with per-doctor book deep-link), Services, Contact, Book. Branded with clinic primary_color, logo, banner, tagline.
- **Public booking endpoints** — `GET /api/public/clinic/{slug}` (profile), `/doctors`, `/slots`, `POST /book`. No login. Auto-creates patient if phone is new; collision-checks slot; 409 when clinic.status != open.
- **Booking confirmation SMS** — uses existing MSG91 helper. When unconfigured returns `sms_sent: false` instead of erroring.
- **Patient CSV import** — `POST /api/patients/import/preview` (multipart) returns parsed rows with duplicate flags (by phone last-10) + summary KPIs. `POST /api/patients/import?skip_duplicates=true` commits. Max 5MB / 5000 rows. Receptionist 403. UI: import dialog with file picker → preview table with status (Ready / Duplicate / Error) → commit → result card.
- **Settings UI** — new "Public microsite" card with editable slug input, Save / Copy / Open link.
- **Verified** — `testing_agent_v3` iteration_10: Backend 20/20, Frontend 100%.

### Branding Suite — Run 1 (2026-06-10)
- **Branding** — extended `ClinicSettingsUpdate` with `banner_file_id`, `primary_color` (hex), `tagline`, `pdf_theme` (classic | modern | bold). New `POST /api/clinic/banner` upload (10MB max, PNG/JPG/WebP).
- **Custom PDF templates** — invoice + prescription PDFs honor `primary_color` and 3 layout presets (classic = solid header, modern = left accent strip, bold = oversized banner). Tagline rendered in footer. NEW `GET /api/prescriptions/{id}/pdf` returns ReportLab-rendered prescription with Rx symbol, medicines table, doctor signature.
- **Global search** — `GET /api/search?q=` substring across patients / doctors / staff (receptionists only — disjoint from doctors) / appointments / prescriptions / invoices / payments. Regex-escaped, clinic-isolated, returns grouped results + counts.
- **Clinic status** — `PUT /api/clinic/status` with `open | closed | holiday | emergency` + message + `status_until`. Optional MSG91 SMS broadcast to patients with scheduled appointments in the closure window (returns warning when MSG91 not configured).
- **Search palette UI** — `Cmd/Ctrl+K` opens modal, 220ms-debounced query, grouped results with icons, click navigates.
- **Settings UI** — new Branding card (banner upload, color picker + hex, tagline, theme presets with live mini-previews) + Clinic Status card (4 status pills, message, until-date, notify checkbox).
- **Verified** — `testing_agent_v3` iteration_9: Backend 26/26, Frontend 100%.

### Phase B: Queue Management (2026-06-10)
- **Queue data model** — `queue_status` field on appointments (`waiting` / `in_progress` / `done` / `skipped`); walk-ins auto-start as `waiting`
- **Endpoints** — `GET /api/queue/today?doctor_id=`, `PUT /api/appointments/{id}/check-in`, `PUT /api/appointments/{id}/queue-status`, `POST /api/queue/call-next?doctor_id=`
- **Queue page (`/queue`)** — Live "Now Serving" big card, KPI counts (waiting / in-consultation / done / skipped), Waiting list with rank numbers + skip, Completed list, Re-queue from skipped, auto-refresh every 15s
- **One-tap workflow** — `Call next` button atomically marks current `in_progress` as `done` + promotes next `waiting` (walk-ins prioritized by queue_number, scheduled by time)
- **Check-in on /appointments** — `Check in` button on scheduled cards adds them to queue; "In queue · waiting" badge shown
- **Dashboard widget** — "Now serving" + waiting count + Open queue button (only when queue non-empty)
- **Branding** — New HeDesk logo image, subtitle changed to "Practice Manager"
- **Verified** — `testing_agent_v3` iteration_8: Backend 14/14, Frontend ~95% (1 LOW testid added post-test)

### Phase A: Doctor Appointment Management (2026-06-05)
- **Doctor schedules** — `db.doctor_schedules` collection per (clinic, doctor); weekly hours per weekday with multiple blocks/day, configurable slot duration (5–60 min), leave dates
- **Endpoints** — `GET/PUT /api/schedules/{doctor_id}`, `GET /api/schedules`, `GET /api/doctors`, `GET /api/slots?doctor_id=&date=`, `POST /api/appointments/walk-in`, `PUT /api/appointments/{id}/reschedule`, `GET /api/reports/doctors`
- **Slot grid booking** — `/appointments` "New appointment" dialog with visual slot grid; booked slots line-through
- **Walk-in flow** — Walk-in dialog assigns daily per-doctor queue token; purple `walk-in #N` badge on card. Walk-ins excluded from slot grid; rescheduling walk-ins blocked (400)
- **Reschedule** — collision-checked time/doctor change; `rescheduled_from` field preserved
- **Multi-doctor** — Doctor picker in booking & toolbar filter; Schedules page lets admins edit any doctor, doctors edit only themselves
- **Doctor Reports** — `/reports` page with KPI cards (total/completed/cancelled/no-show/walk-ins) + per-doctor table with completion rate
- **RBAC enforced** — `/schedules` and `/reports` admin+doctor only; receptionist hidden + redirected
- **Verified** — `testing_agent_v3_fork` iteration_7: Backend 24/24, Frontend ~90% (3 LOW issues fixed post-test)

### Phase 5 (2026-06-05)
- **Multi-tenant RBAC** — Admin, Doctor, Receptionist roles enforced on API (`require_admin_or_doctor`) and sidebar nav
- **Team Management** — `GET/POST/PUT/DELETE /api/team/members` with multi-tenant isolation, duplicate-email guard, min-6 password, cannot remove self / super_admin
- **Team UI** — `/app/frontend/src/pages/Team.jsx` with add/edit/remove dialog, sidebar entry (admin+doctor only)
- **Empty states** — Patients, Appointments, Billing show friendly empty-state UI for fresh clinics
- **Pricing update** — Basic ₹699/mo, Pro ₹899/mo (backend + Landing)
- **DialogDescription** added to Team dialog (a11y warning fix)
- Verified end-to-end via `testing_agent_v3_fork` iteration_6 (Backend 18/18, Frontend 100%)

### Bug Fix (2026-06-05)
- **POST /api/appointments 405 Method Not Allowed** — Two `@api_router` decorators were glued to comment lines; split onto own lines. Also fixed `GET /api/clinic/settings`.


### Backend (`/app/backend/server.py`)
- Auth: `/api/auth/{signup,login,logout,me,google/session,forgot-password,reset-password}`
- Patients: CRUD + search at `/api/patients` (now with `aadhar_number` field)
- Visits: `POST /api/visits` (auto-creates invoice with share_token)
- Appointments: list (date range), create (with double-booking guard), update status, delete
- **SMS reminder Pro-gated** (`/api/appointments/sms-reminder` returns 402 for basic/expired clinics)
- Invoices: list, toggle paid/unpaid (admin/doctor only)
- **Invoice share**: `GET /api/invoices/{id}/share`, `GET /api/public/invoice/{token}` (no auth)
- **Invoice PDF**: `GET /api/invoices/{id}/pdf`, `GET /api/public/invoice/{token}/pdf` (reportlab-rendered, branded)
- **Clinic settings**: `GET/PUT /api/clinic/settings` (name, address, phone, GSTIN, license, default fee)
- **Clinic logo upload**: `POST /api/clinic/logo`, `GET /api/public/files/{file_id}` (logos only, security-checked)
- Subscription: `/api/subscription/{plans,status}`
- **Stripe**: `/api/payments/{checkout,status/{id}}`, `/api/webhook/stripe`
- **Razorpay**: `/api/payments/razorpay/{order,verify}` with signature verification + cross-tenant guard
- Super Admin: `/api/admin/{summary,clinics,users,transactions}`, `PUT /api/admin/clinics/{id}/plan`
- Demo seed: superadmin@hedesk.com/admin123, doctor@demo.com/demo123, receptionist@demo.com/demo123

### Frontend (`/app/frontend/src/`)
- Routes: `/`, `/login`, `/signup`, `/forgot-password`, `/reset-password`, `/dashboard`, `/appointments`, `/patients`, `/patients/:id`, `/billing`, `/billing/upgrade`, `/settings`, `/admin`, `/invoice/:token`
- **Patient Detail page** with Tabs: Visits + Prescriptions
- **Prescription feature**: medicines table (name, dosage, frequency dropdown 1-0-1 etc., duration, instructions w/ datalist), diagnosis, notes, print-friendly preview (Rx symbol, clinic header, signature, footer), WhatsApp share link, optimistic delete, active-tab persistence
- Role-based sidebar (receptionist sees no Billing/Subscription/Settings)
- **Patient form** with Aadhar field + 12-digit validation
- **Settings page** with profile, GSTIN, license, logo upload
- **Public invoice page** (no auth) with branded header, items, total, PDF download
- **Billing page** with Share + Download PDF buttons per invoice
- **Subscription page** with Razorpay (UPI/Card) primary + Stripe (international) secondary
- SMS button shows toast with 'Upgrade' action when Pro-gated

### UPI QR Payments (in-clinic, manual) — 2026-06-25
- **Settings**: new "UPI payments" card (`upi_vpa`, `upi_payee_name`) — clinic-level, persisted.
- **Component**: `/app/frontend/src/components/UpiQrDialog.jsx` — generates standard `upi://pay?pa=...` deep link, renders QR via `qrcode.react`, shows payee + masked VPA + amount, has "Copy" + "Open in UPI app" (mobile) + "I've received payment" CTA. Empty state when VPA not configured links to Settings.
- **Touchpoints**: violet QR icon button on every unpaid invoice row in Billing list; secondary "Show UPI QR" button inside QuickBillDialog (bill mode) that creates an unpaid invoice and immediately swaps to QR view.
- **Mark paid**: in-modal CTA flips invoice to `status=paid, payment_method=upi`; toast confirms.
- **Zero fees** — direct bank-to-bank UPI; receptionist confirms receipt manually.
- Backend: `upi_vpa` + `upi_payee_name` added to `ClinicSettingsUpdate` (core.py).

### Document Templates — clinic-uploaded DOCX (2026-06-25)
- **New module**: `/app/backend/routes/templates.py` (~630 lines) — full CRUD + render/preview/download.
- **API**: `POST /api/templates` (multipart, doc_type + .docx + set_default), `GET /api/templates`, `GET /api/templates/{id}`, `GET /api/templates/{id}/preview?format=docx|pdf`, `POST /api/templates/{id}/render` (prescription_id/invoice_id), `GET /api/templates/{id}/download`, `PUT /api/templates/{id}` (rename + set_default), `DELETE /api/templates/{id}` (soft).
- **Doc types**: Prescription, Invoice, Receipt, Certificate, Referral, Other + free-form custom slugs (`/api/templates/types` exposes known + used).
- **Engine**: `docxtpl` with Jinja support inside the .docx (variables + loops + conditions). Sandboxed Jinja env (`SandboxedEnvironment`) hardens against template injection.
- **Placeholder detection**: zip-parse `word/document.xml` + headers/footers, scan `<w:t>` runs joined per-paragraph for `{{ ... }}` and `{% ... %}` tokens; surfaced in UI as "X placeholders detected".
- **PDF export**: Headless LibreOffice (`soffice --headless --convert-to pdf -env:UserInstallation=...`) on each request; isolated profile per call to avoid LO collisions.
- **Storage**: original DOCX stored in object storage at `{APP_NAME}/templates/{clinic_id}/{file_id}.docx`; metadata in MongoDB `document_templates` collection.
- **Override**: built-in `/api/prescriptions/{id}/pdf` and `/api/invoices/{id}/pdf` now route through custom template + LibreOffice when a default exists; fall back to built-in ReportLab when none. Verified via pdfminer text extraction (unique marker test).
- **Context builders**: `build_prescription_context()` and `build_invoice_context()` expose clinic/patient/doctor/appointment/medicines as nested dicts — same shape as the sample preview data.
- **Frontend**: new page `/settings/templates` (DocumentTemplates.jsx) — list grouped by doc type with "Auto-used on Print/Share PDF" badge for overridable types, Upload dialog with doc-type selector (incl. + Custom), Placeholder Guide dialog (click-to-copy cheatsheet), Preview (PDF) / Download / Set Default / Delete row actions.
- **Frontend shortcut**: Settings page now has a "Document templates" card linking to the new page.
- **System dep**: `libreoffice-core` + `libreoffice-writer` apt-installed in pod. `docxtpl==0.20.2` added to requirements.txt.
- Tests: 6/6 pytest in `/app/backend/tests/test_iter18_upi_templates.py` PASS (UPI persist, types list, upload+preview+render+delete, reject non-docx, reject bad zip, tenant isolation).
- Verified by testing agent (iteration_17.json) — 100% backend, 100% frontend tested flows including the hard-requirement override behavior.

### Billing v2 — Phase 1 (2026-06-25)
- **New page `/billing/new`** (`/app/frontend/src/pages/BillingNew.jsx`) — 3-column workflow tailored for receptionists handling high patient volumes.
  - **Col 1 — Patient**: instant typeahead search (name/phone), select → card with recent-bills list; one-click "Duplicate previous" pre-fills items, discount, tax.
  - **Col 2 — Quick service**: favorites + recents chips, full catalog search, Enter-to-add top result. Custom charge button. Line-item editor with description / qty × unit_price / amount + remove. Discount (₹ or %) + GST(%) inline.
  - **Col 3 — Live preview + checkout**: real-time invoice preview, 4-method payment buttons + "Split / partial payment" dialog for mixed/UPI/cash/card combinations, "Show UPI QR for ₹X" CTA when UPI tendered. Big "Collect ₹X & generate bill" submit.
- **Keyboard shortcuts**: `/` focus patient search, `Enter` add top service, `⌘/Ctrl+S` save, `⌘/Ctrl+P` print, `?` show shortcuts dialog, `Esc` close.
- **Auto-save draft** to `localStorage` (`hedesk:billing-draft:<clinic_id>`); restored on next visit (toast notifies). Cleared after successful bill.
- **Auto-issued patient token**: `token_number` (sequential per clinic per day) printed prominently in the Success dialog after payment; included in WhatsApp share.
- **Success modal**: Print / WhatsApp (with token + receipt link) / PDF / "Collect balance via UPI QR" (if balance > 0).
- **Receptionist access**: `/billing` + `/billing/new` now allowed for receptionist role (sidebar item + RoleGuard).
- **Backend `clinic_services` collection + `/api/services/*` module** — CRUD, search, per-user favorites (toggled, stored on `users.favorite_service_ids`), recents driven by `usage_count` + `last_used_at` (bumped on each invoice that references the service). Auto-seeds 10 common services on first GET if catalog is empty.
- **Backend invoice schema (extended, backwards-compatible)**:
  - `items: [{description, quantity, unit_price, amount, service_id?}]`
  - `discount: {kind: "amount"|"percent", value, amount}`
  - `tax_pct`, `tax_amount`, `subtotal`, `total`
  - `payments: [{method, amount, ref?, paid_at}]` — multi-method
  - `paid_amount`, `balance_due`
  - `status: "paid"|"unpaid"|"partial"` (new partial state)
  - `payment_method`: headline — `"mixed"` when multiple methods
  - `token_number`, `token_date` — issued on first payment (full or partial), stable across subsequent settlements
- **New endpoint `POST /api/invoices/{id}/payments`** — record subsequent (partial) payments, recomputes balance + status + headline method; preserves token_number.
- **Backwards compatibility**: legacy flat-amount `POST /api/invoices` payloads still create valid invoices (synthesized as a single "Consultation" line item).
- Tests: **7/7 new pytest cases** in `/app/backend/tests/test_iter19_billing_v2.py` PASS (auto-seed, recents/favorites, CRUD, rich invoice with discount+tax+mixed, full payment, partial-then-settle, legacy compat). Combined regression run: **22/22 pytest pass** across iter16+iter18+iter19. Frontend smoke-tested with Playwright — patient search → service add via Enter → UPI tap → submit → token #5 issued in Success dialog.



## Backlog (P0/P1/P2)

### P1 — Next phase
- **Twilio SMS real integration** — wire credentials when user provides

### LibreOffice auto-install on backend boot (2026-06-25)
- **Why**: The pod base image (`fastapi_react_mongo_shadcn_base_image_cloud_arm:release-17042026-1`) does not ship LibreOffice; without it the DOCX→PDF conversion path for custom templates can't run.
- **What**: New async startup task in `server.py` (`_ensure_libreoffice_installed`) — checks `shutil.which("soffice")`, otherwise runs `apt-get install -y --no-install-recommends libreoffice-core libreoffice-writer` in the background. Idempotent, non-blocking, env-gated via `DISABLE_LIBREOFFICE_AUTOINSTALL=1` for opt-out.
- **Graceful degradation while installing**: `templates._convert_docx_to_pdf` now raises HTTP 503 with a friendly message when `soffice` is missing. The override branches in `billing.py` (`/api/prescriptions/{id}/pdf` and `/api/invoices/{id}/pdf`) catch the 503 specifically and silently fall back to the built-in ReportLab PDF — users never see a hard error during the install window.
- **New status endpoint field**: `GET /api/system/integrations` now reports `pdf_conversion.configured` so the UI can surface install state if needed.
- Verified: backend restart logs show `"LibreOffice already present — DOCX→PDF conversion ready"`; pytest suite 6/6 still pass.

### WaSender WhatsApp integration (2026-06-25)
- Verified API key: hitting `POST wasenderapi.com/api/send-message` with `{}` returns 422 (validation) instead of 401 → key is valid.
- **Env**: `WASENDER_API_KEY` + `WASENDER_BASE_URL` (`https://wasenderapi.com/api`) in `/app/backend/.env`. **Global** (one key across all clinics).
- **New backend module** `/app/backend/routes/whatsapp.py`:
  - `GET /api/whatsapp/status` — reports `configured: bool` for the UI to toggle the auto-send button.
  - `POST /api/whatsapp/send-text` — generic sender (used for custom messages).
  - `POST /api/whatsapp/invoice/{invoice_id}` — invoice share (text + patient-facing link; includes token line if present).
  - `POST /api/whatsapp/prescription/{prescription_id}` — prescription share (link, or `attach_pdf: true` to send the actual PDF via `documentUrl`).
  - `POST /api/whatsapp/appointment-reminder` — reminder for an appointment.
  - `POST /api/whatsapp/booking-confirmation` — confirmation message.
  - `POST /api/whatsapp/token` — sends the patient their queue token after payment.
- Every send is logged to `whatsapp_messages` MongoDB collection (`clinic_id, patient_id, phone, type, payload, response, success, sent_by, sent_at, provider`) for audit / delivery-tracking / bulk reporting.
- Phone-number normalizer accepts 10-digit / +91 / 91XXX / 0XXX formats and outputs `+91XXXXXXXXXX`.
- Error handling: 401 → clear "invalid API key"; 422 → validation detail; 429 → rate-limit message; 5xx → 502 upstream.
- **Frontend `wa` helper** in `/app/frontend/src/lib/whatsapp.js` — `wa.status()`, `wa.sendInvoice(id)`, `wa.sendPrescription(id, attachPdf?)`, `wa.sendAppointmentReminder`, `wa.sendBookingConfirmation`, `wa.sendToken`, plus generic `wa.sendText`.
- **UI touchpoints (fallback preserved)**:
  - `/billing` list: violet Send icon **auto-send** button appears next to the existing green WhatsApp icon (which still opens `wa.me` on the receptionist's device); auto-send visible only when `waConfigured=true`.
  - `/billing/new` Success dialog: prominent green "Auto-send on WhatsApp (incl. token)" primary CTA plus a smaller "Manual" button using the existing `wa.me` flow.
- `GET /api/system/integrations` now reports the `whatsapp` block with configured + provider fields.


- **Razorpay** — alternate Indian payment provider alongside Stripe
- **Stripe webhook secret** — currently using emergent test key; production needs real webhook signing secret
- **Email domain verification** — Resend currently in test mode (only verified emails); verify hedesk.com domain to send to anyone

### P2 — Polish
- Split server.py into routers (auth.py, patients.py, appointments.py, billing.py, payments.py, admin.py) — currently 1130+ lines
- DialogDescription on all Shadcn dialogs (a11y warning)
- Patient export to CSV
- Print-friendly invoice view
- Recurring appointments
- Doctor-side mini analytics (most common diagnoses, busy hours)
- Multiple doctors per clinic with selectable doctor on appointment
- Visit edit / delete
- Team management UI (invite/remove team members from clinic settings)
- Periodic cleanup of TEST_-prefixed test users
- Stripe coupon / annual billing

## Test Status
- 21 backend pytest cases pass (`/app/backend/tests/test_hedesk_backend.py`)
- Full frontend Playwright e2e via testing agent — 100% pass

## Credentials
See `/app/memory/test_credentials.md` for demo doctor login.

## Changelog

### 2026-02 — Sidebar profile menu
- Moved **Team**, **Subscription**, **Settings** out of the main sidebar nav into an
  expandable profile menu at the bottom of the sidebar (`AppLayout.jsx`).
  Clicking the avatar/name row (`data-testid="profile-toggle"`) toggles an inline
  accordion (`data-testid="profile-menu"`) containing Team / Subscription / Settings /
  Logout. Logout now lives inside that menu. Role filtering preserved (admin + doctor only
  for the three account links). All existing testids (`nav-team`, `nav-subscription`,
  `nav-settings`, `logout-btn`) unchanged.
- Added `/app/ruff.toml` with per-file ignores for `F403/F405` in `backend/routes/*` since
  route modules intentionally share the app context via `from core import *`.

### Earlier (previous session) — Billing v2 Phase 1/2/3, DOCX templates, UPI QR, Wasender WhatsApp
- All implemented and backend-tested (17/17 pytest cases in `test_iter18/19/20`).

### 2026-02 — Sidebar height fix + skills install
- Fixed: expanding the profile menu pushed the sidebar past the viewport so the profile row
  (toggle) went off-screen and could not be clicked again to collapse. Fix in `AppLayout.jsx`:
  aside = `h-screen max-h-screen overflow-hidden`, nav = `flex-1 min-h-0 overflow-y-auto`,
  footer = `shrink-0`. Nav list now scrolls internally; the profile footer stays pinned.
  Verified by testing agent at 1280x600 / 1366x650 / 1440x720 and mobile 390x680 — 100% pass
  (`/app/test_reports/iteration_21.json`).
- Installed the `Leonxlnx/taste-skill` skill pack into `/app/.agents/skills` (13 design skills:
  brandkit, design-taste-frontend, high-end-visual-design, minimalist-ui, image-to-code, etc.).

### 2026-12 — Queue engine v2 + Billing hardening + Pharmacy & Inventory module
Full write-up: `/app/memory/PHARMACY_QUEUE_REPORT.md`

**Queue v2** (`backend/routes/queue.py`, `frontend/src/pages/Queue.jsx`,
`components/queue/*`, `hooks/useQueueBoard.js`)
- Statuses: waiting → called → in_consultation → completed (+ skipped, cancelled); legacy
  `in_progress`/`done` mapped by an idempotent startup migration.
- Atomic transitions (409 on conflict) → two users can never call/serve the same patient.
- CALL NEXT no longer auto-completes; COMPLETE CONSULTATION never settles a bill.
- Doctor view vs Reception view on one `/queue` route (toggle); SSE realtime
  (`/api/queue/stream`) + version-polling fallback.
- Reception: check-in w/ patient search, priority, reorder, doctor reassignment,
  **billing pending** list with one-click payment collection.

**Billing**
- Receptionists may now create invoices and collect payments (`require_billing_access`).
- Added `draft` + `cancelled` statuses, `POST /invoices/{id}/cancel`,
  `GET /invoices/{id}/payments`, `GET /invoices?patient_id&status`.
- New `payments` ledger collection with `received_by` + `client_payment_id` idempotency
  (duplicate payments impossible) and an overpayment guard.
- Invoices link to `visit_id` / `appointment_id`.

**Pharmacy & inventory** (`backend/routes/pharmacy.py`, `frontend/src/pages/Pharmacy.jsx`,
`components/pharmacy/*`)
- Catalogue, batches with expiry, suppliers, stock receiving, prescription-based dispensing,
  partial dispensing, returns, low-stock & expiry alerts, reports, append-only stock ledger.
- FEFO allocation, no negative stock, no duplicate/over dispensing (cumulative cap per
  prescription: dispensed − returned ≤ prescribed), idempotent confirm.
- Reception chooses per dispensing: separate pharmacy bill / append to an open bill / no bill;
  only newly handed-over units are billed.
- Doctor prescribing: catalogue autocomplete with live stock + quantity column (free text still allowed).
- Sidebar gained a **Pharmacy** entry; 8-medicine sample catalogue seeded for the demo clinic.

**Audit** — `core.log_audit` records check-in, token, assign, call, start, skip, recall,
complete, cancel, invoice create/cancel, payment, stock received, dispensed, return, adjustment.

**Tests** — `tests/test_iter22_queue_billing.py` (16) and `tests/test_iter23_pharmacy.py` (22)
all passing; `tests/cleanup_test_data.py` prunes TEST_/QA_ fixtures from the demo clinic.
UI verified by the testing agent: `/app/test_reports/iteration_22.json`, `iteration_24.json`.

**Known environment-only failures** (not code): object storage unavailable in this pod
(DOCX/logo uploads), `PATIENT_APP_API_KEY` mismatch for `/api/public/*` tests, plan-gated
Razorpay/SMS tests, pagination-brittle super-admin list tests.
