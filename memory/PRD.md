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
- Auth: `/api/auth/{signup,login,logout,me,google/session,forgot-password,reset-password}`
- Patients: CRUD + search at `/api/patients`
- Visits: `POST /api/visits` (auto-creates invoice)
- Appointments: list (date range), create (with double-booking guard), update status, delete, SMS reminder stub
- Invoices: list, toggle paid/unpaid (admin/doctor only — receptionist 403)
- Billing summary (admin/doctor only)
- Subscription: `/api/subscription/{plans,status}`, `/api/payments/{checkout,status/{id}}`, `/api/webhook/stripe`
- Super Admin: `/api/admin/{summary,clinics,users,transactions}`, `PUT /api/admin/clinics/{id}/plan`
- Dashboard summary, file upload + retrieval
- Demo seed: superadmin@clinicease.com/admin123, doctor@demo.com/demo123, receptionist@demo.com/demo123, Sunrise Clinic Mumbai with 5 patients & 3 today's appointments

### Frontend (`/app/frontend/src/`)
- Routes: `/`, `/login`, `/signup`, `/forgot-password`, `/reset-password`, `/dashboard`, `/appointments`, `/patients`, `/patients/:id`, `/billing`, `/billing/upgrade`, `/admin`
- Role-based sidebar (receptionist sees no Billing/Subscription)
- RoleGuard component blocks unauthorized routes
- Super admin dashboard with Clinics/Users/Transactions tabs
- Subscription upgrade page with Stripe Checkout integration + polling
- Forgot/Reset password flows
- Mobile responsive sidebar drawer + Sonner toasts

## Backlog (P0/P1/P2)

### P1 — Next phase
- **Twilio SMS real integration** — wire credentials when user provides
- **Razorpay** — alternate Indian payment provider alongside Stripe
- **Stripe webhook secret** — currently using emergent test key; production needs real webhook signing secret
- **Email domain verification** — Resend currently in test mode (only verified emails); verify clinicease.com domain to send to anyone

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
- 21 backend pytest cases pass (`/app/backend/tests/test_clinicease_backend.py`)
- Full frontend Playwright e2e via testing agent — 100% pass

## Credentials
See `/app/memory/test_credentials.md` for demo doctor login.
