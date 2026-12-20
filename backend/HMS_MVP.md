# HeDesk HMS — MVP modules (10–50 bed hospitals / nursing homes)

Hospital accounts (`account_type=hospital`, Hospital plan ₹1,399/mo or
₹13,990/yr, or pilot `features.hospital_enabled`) get a separate hospital
platform. One permanent **UHID** (`UHID-000001`, sequential per hospital)
flows from registration → OPD → diagnostics → IPD → billing → discharge.
Clinic accounts and pricing are unchanged.

## Modules shipped (MVP)

| Area | What works |
|---|---|
| Front office | Registration with UHID, duplicate-profile prevention (phone+name / ABHA → 409 with existing UHID), attendant + emergency contact, ABHA id stored, walk-in/appointment/emergency, department token queue with wait time, UHID backfill for old patients |
| OPD & EMR | Nurse vitals (BP/pulse/temp/SpO2/weight/BMI), doctor consultation with diagnosis + ICD code, one-click lab/radiology orders, e-prescription into pharmacy queue, longitudinal EMR timeline per UHID (visits, Rx, admissions, lab, radiology, vitals, nursing, invoices) |
| IPD & ADT | Wards/beds/bed board (available/occupied/cleaning/maintenance), admit/transfer/discharge, discharge summary, daily bed-charge posting in bill |
| Nursing | Notes + vitals, MAR (scheduled/given/missed), shift handover, fluid intake/output with balance, doctor round notes |
| Emergency | Triage red/yellow/green, MLC flag, unknown-patient fast-track registration, stabilise/admit/discharge/refer workflow, one-click admit to bed |
| OT | Surgery scheduling, surgeon/anesthetist/team, pre-op checklist, anesthesia + intra-op notes, implants/consumables |
| Lab (LIS-lite) | Order worklist, sample collected → processing → result, parameter entry with normal-range abnormal flagging, sign-off, WhatsApp report-ready |
| Radiology (RIS-lite) | Modality orders (X-ray/CT/MRI/USG), schedule → done → reported, sign-off, WhatsApp report-ready |
| Pharmacy | Existing module: catalogue, batches/expiry FEFO dispensing, suppliers/purchases, returns, low-stock alerts, GST billing |
| Inventory | Central store items, batch/expiry stock, FEFO issue to department/ward/OT, indents, purchase orders, GRN receiving, low-stock + expiring alerts |
| Billing | Separate OPD / lab-radiology / emergency bills + consolidated IPD bill (bed + department items), tariff master + surgical packages, GST per item, advance deposits, split payments (cash/UPI/card/bank/insurance), approval-based discounts (>10% needs admin/doctor), refunds, finalize to GST invoice with share token |
| Insurance/TPA | Pre-auth → approved/query/denied → submitted → settled, approved/settled amounts, TPA + package fields |
| MIS | Collections by mode/day, department revenue, doctor admissions, bed occupancy %, ALOS, lab TAT, payer mix, pending dues, OPD/token/emergency counts |
| RBAC & audit | Roles: admin, doctor, receptionist, nurse, pharmacist, lab_tech, accountant — module-scoped write access, `/hospital/permissions`, full audit log of hospital actions (`/hospital/audit`) |
| Patient Journey & role homes | Search one UHID/name/phone/ABHA -> one-screen journey: current status (admitted/emergency/OPD queue/outpatient), open items (pending lab/radiology/MAR, balance due), IPD bills, and a unified filterable timeline (token, vitals, OPD, lab, radiology, pharmacy, IPD, nursing, OT, billing). Money follows the billing role matrix. Hospital landing is now a role home: reception (token queue + call/done), nurse (MAR due + handovers), doctor (OPD queue + rounds + reports), billing (dues + collections today + claims), pharmacist and lab worklists. Endpoints: `GET /hospital/journey/search`, `GET /hospital/patients/{id}/journey`, `GET /hospital/home` |
| Patient-first flow | Register (new or existing) -> big action screen (OPD, Lab, Radiology, Admit IPD, Emergency, Billing, Journey, Done/Next patient). The patient is carried in the URL context (`patient/pname/uhid/phone/token/dept/doctor`) with a sticky context bar (name, UHID, phone, token, Next step, Journey, Change/Done) on every hospital tab, so OPD vitals/consultation, lab/radiology orders, IPD admission, emergency triage (`patient_id` sent) and OPD/Lab&Radio/dues/advance billing open pre-filled — staff never search twice. Role-home Consult/Collect and token-queue Next step set the same context; Done/Change clears it |
| WhatsApp | Token/report-ready/bill-due/discharge/appointment hooks via WaSender; queued + logged when not configured, never silently lost |

Appointments, queue, schedules, patients, billing and reports from the clinic
platform remain available to hospital accounts under the hospital sidebar.

## V2 gaps (not in MVP — do not sell as live)

- ABDM/ABHA creation + verification and consent flows (M1–M3); ABHA id is stored only
- Lab analyzer interfacing, barcoded sample tracking; PACS viewer integration
- Blood bank, diet/kitchen, dialysis/ICU/maternity/physio specialty modules
- HRMS/payroll, biometric attendance, doctor payout/commission, Tally sync
- Full accounts ledger, receivables/payables
- NABH quality indicators/incident reporting; DPDP audit suite
- Patient portal, telemedicine/video consults, doctor mobile app, waiting-room TV/audio calling
- Govt scheme (PMJAY etc.) package/claim integrations; eligibility verification API
- Multi-location hospitals, AI voice scribe

## Deploy notes

- Emergent does not auto-pull GitHub into the existing job: bring the changed
  files into the Emergent workspace, then re-publish.
- After publish: create hospital account → Front Office register patient
  (check UHID) → token → OPD vitals/consultation → admit → bill/deposit/
  split payment → finalize → discharge; check MIS + audit tabs.
- WhatsApp hooks need `WASENDER_API_KEY`; without it notifications queue.

## Hospital Settings & setup (added 2026-12-20)
`/hospital?tab=settings` (sidebar: Hospital Settings) configures the hospital
once: profile (name/legal/address/phones/license/NABH/bed strength), UHID
prefix + number length, OPD/emergency/lab/pharmacy timings, billing + tax
(GSTIN/PAN/state, invoice prefix/numbering, default GST, discount-approval
threshold, UPI, invoice footer/terms), WhatsApp toggle + message templates
({name} {uhid} {hospital} {token} {department}), pharmacy defaults, and the
role × module access matrix (admin always keeps access). Masters with
add/edit/deactivate: departments, doctors/consultants, wards, beds, tariffs,
packages, lab test catalog, radiology services. Setup checklist tracks
completion; "Add standard departments & catalogs" seeds defaults idempotently
(prices left 0 for the hospital to fill). Settings are wired into UHID
generation, invoice numbering, discount approval, default GST, WhatsApp
sending, RBAC guards and catalog-priced lab/radiology orders. API:
GET/PUT /hospital/settings, POST /hospital/settings/setup-defaults.

## Separate billing types + registration clarity (added 2026-12-20)
GHIMS-style billing split: standalone bills in `hospital_bills` for OPD
(`OPD-000001`), lab/radiology (`LAB-…`, orders claimed via `billed_bill_id`
so they cannot be double-billed; unbilled-orders list provided) and
emergency (`EMG-…`, unknown patient name allowed); the IP final bill stays
the existing admission bill. Each bill: tariff/order pricing, GST, discount
amount xor percent, split payments, due collection after finalize (no
overpayment), finalize to a GST invoice (`INV-OPD-…` etc., share token not
returned), referral (self/doctor/ASHA/runner/other) + runner share % of the
discounted total with a shares report. Unified dues (standalone + IP),
billing summary by type, discount requests (front desk requests, admin/
doctor approves; applies to standalone or IP bill, never after finalize),
and advance deposits (patient-held, or IP admission deposit). MIS
collections/dues and the patient journey include standalone bills.
Registration accepts DOB, blood group, address/city, referral type/name and
`issue_token=false` (register without a queue token), validates age/phone,
and returns `is_new_patient` / `duplicate_reused`. API under
`/hospital/billing/…` (billing module roles).
