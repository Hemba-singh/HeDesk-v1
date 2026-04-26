# ClinicEase — PRD

## Original Problem Statement
Multi-tenant SaaS web app called "ClinicEase" — a Patient Appointment & Record Manager for small clinics in India.
Tech: FastAPI + React + MongoDB. Mobile responsive. Indian context (₹, +91 phone format).

## User Personas / Roles
- **Super Admin** — manages subscriptions and clinics (deferred)
- **Clinic Admin / Doctor** — manages own clinic data (✅ implemented)
- **Receptionist** — books appointments, checks in patients (role exists, dashboard same)

## Architecture
- **Multi-tenant**: every collection has `clinic_id`, queries filter on it
- **Auth**: JWT email/password (httpOnly `access_token` cookie, 12h) + Emergent Google OAuth (httpOnly `session_token` cookie, 7d)
- **Storage**: Emergent Object Storage for prescription images
- **SMS**: Twilio stubbed (logs only — endpoint returns 200 with "integration pending" message)

## Implemented (2026-04-26)
### Backend (`/app/backend/server.py`)
- Auth: `/api/auth/{signup,login,logout,me,google/session}`
- Patients: CRUD + search at `/api/patients`
- Visits: `POST /api/visits` (auto-creates invoice)
- Appointments: list (date range), create (with double-booking guard), update status, delete, SMS reminder stub
- Invoices: list, toggle paid/unpaid
- Billing summary: paid_total, unpaid_total, monthly revenue
- Dashboard summary: today's appointments, total patients, recent patients, upcoming, revenue
- File upload: `/api/upload/prescription`, `/api/files/{file_id}` (cookie-auth)
- Demo seed on startup: Sunrise Clinic Mumbai, doctor@demo.com/demo123, 5 Indian patients, 3 today's appointments, 2 paid invoices

### Frontend (`/app/frontend/src/`)
- Routes: `/`, `/login`, `/signup`, `/dashboard`, `/appointments`, `/patients`, `/patients/:id`, `/billing`
- Pages: Landing (hero + features + pricing ₹799/₹1499), Login, Signup, Dashboard, Appointments (day/week calendar), Patients (table + dialog), PatientDetail (visits + image upload), Billing (cards + bars + invoices)
- AuthContext + ProtectedRoute + AppLayout with sidebar
- Design: Blue (#2563EB) + Sky accent, Manrope/IBM Plex Sans, Shadcn UI, Lucide icons
- Mobile responsive sidebar drawer
- Sonner toasts

## Backlog (P0/P1/P2)

### P1 — Next phase
- **Twilio SMS real integration** — wire credentials when user provides
- **Receptionist role view** — currently same as doctor; lock down /billing for receptionist
- **Super Admin panel** — view all clinics, manage subscriptions, plan changes
- **Stripe / Razorpay subscription billing** — currently trial-only
- **Email password reset flow** — endpoints scaffolded in playbook but not wired

### P2 — Polish
- DialogDescription on all Shadcn dialogs (a11y warning)
- Patient export to CSV
- Print-friendly invoice view
- Recurring appointments
- Doctor-side mini analytics (most common diagnoses, busy hours)
- Multiple doctors per clinic with selectable doctor on appointment
- Visit edit / delete

## Test Status
- 21 backend pytest cases pass (`/app/backend/tests/test_clinicease_backend.py`)
- Full frontend Playwright e2e via testing agent — 100% pass

## Credentials
See `/app/memory/test_credentials.md` for demo doctor login.
