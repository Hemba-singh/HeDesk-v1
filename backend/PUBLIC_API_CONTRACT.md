# HeDesk Patient App — Public API Contract v1

**Last updated**: 2026-06-14 · **Status**: stable

Secure REST API consumed by the standalone HeDesk Patient mobile application.

| | |
|---|---|
| **Base URL (prod)** | `https://hedesk.help/api` |
| **Base URL (preview)** | `https://clinic-dashboard-83.preview.emergentagent.com/api` |
| **Content-Type** | `application/json` (UTF-8) on every request & response |
| **Auth (app)** | `X-API-Key: <PATIENT_APP_API_KEY>` on every request |
| **Auth (patient)** | `Authorization: Bearer <jwt>` on patient-scoped endpoints (TTL 30 days) |
| **Tracing** | Every request is audit-logged to `db.audit_logs` with IP, UA, event |

---

## Global request headers

| Header | Required | Notes |
|--------|----------|-------|
| `X-API-Key` | Always | Constant-time compared against `PATIENT_APP_API_KEY`. Wrong/missing ⇒ `401` |
| `Authorization: Bearer <jwt>` | Patient endpoints only | Issued by `/public/auth/signup` or `/public/auth/login` |
| `Content-Type: application/json` | All `POST` | |
| `User-Agent` | Recommended | Logged for forensics |

## Global error envelope

All errors return:
```json
{ "detail": "Human-readable message" }
```

| HTTP | When |
|------|------|
| 400 | Invalid payment signature / malformed payload |
| 401 | Missing / wrong API key, missing / expired patient JWT |
| 403 | Patient token belongs to a different user than the resource |
| 404 | Clinic / Doctor / Patient / Order not found |
| 409 | Slot taken, duplicate email, clinic closed, payment already consumed |
| 422 | Pydantic validation failure (with `loc`/`msg` array) |
| 429 | Rate limit (see `Retry-After` header — seconds) |
| 502 | Razorpay upstream error |
| 503 | API key or Razorpay not configured on server |

## Rate limits (per IP, sliding window)

| Scope | Limit | Applies to |
|-------|-------|-----------|
| `auth` | 10 req / 60 s | `/auth/signup`, `/auth/login` |
| `booking` | 10 req / 60 s | `/payment/order`, `/payment-success`, `/book-appointment` |
| `default` | 60 req / 60 s | Everything else |

When tripped, response is `429` with `Retry-After: <seconds>` header.

---

# 1. Discovery (no patient login required)

## 1.1 `GET /public/clinics`

List active clinics. Patient app lands here.

**Query params:**

| Name | Type | Default | Notes |
|------|------|---------|-------|
| `city` | string | – | Case-insensitive prefix match on clinic `city` field |
| `q` | string | – | Case-insensitive substring match on `name` |
| `limit` | int | 50 | 1–100 |

**Response 200:**
```json
{
  "count": 2,
  "items": [
    {
      "clinic_id": "clinic_demo",
      "name": "Sanathoi",
      "slug": "sanathoi",
      "tagline": "Care first, always.",
      "address": "MG Road, Imphal",
      "phone": "+91-9999900000",
      "city": "Imphal",
      "primary_color": "#2563EB",
      "logo_file_id": "fil_...",
      "banner_file_id": "fil_...",
      "status": "open",
      "default_consultation_fee": 500
    }
  ]
}
```

## 1.2 `GET /public/clinics/{clinic_id}`

**Path param:** `clinic_id` (string)

**Response 200**: same shape as `1.1`, plus:
```json
{ "...all fields above": "...", "doctor_count": 3 }
```

**Errors:** `404` if clinic not found.

## 1.3 `GET /public/doctors`

**Query params:**

| Name | Type | Default | Notes |
|------|------|---------|-------|
| `clinic_id` | string | – | Filter to one clinic |
| `limit` | int | 100 | 1–200 |

**Response 200:**
```json
{
  "count": 1,
  "items": [
    {
      "doctor_id": "user_demo_doctor",
      "name": "Dr. Anjali Mehta",
      "clinic_id": "clinic_demo",
      "specialty": "General Physician",
      "role": "doctor"
    }
  ]
}
```

## 1.4 `GET /public/doctors/{doctor_id}`

**Response 200:**
```json
{
  "doctor_id": "user_demo_doctor",
  "name": "Dr. Anjali Mehta",
  "clinic_id": "clinic_demo",
  "specialty": "General Physician",
  "role": "doctor",
  "clinic": { "clinic_id": "clinic_demo", "name": "Sanathoi", "..." }
}
```

**Errors:** `404` if doctor not found.

## 1.5 `GET /public/slots/{doctor_id}?date=YYYY-MM-DD`

Returns the doctor's slot grid for a single calendar date.

**Path param:** `doctor_id` (string)
**Query param:** `date` (`YYYY-MM-DD`, **required**)

**Response 200 — normal day:**
```json
{
  "date": "2026-06-20",
  "doctor_id": "user_demo_doctor",
  "doctor_name": "Dr. Anjali Mehta",
  "clinic_id": "clinic_demo",
  "slot_duration_minutes": 30,
  "on_leave": false,
  "consultation_fee": 500,
  "slots": [
    { "time": "10:00", "available": true },
    { "time": "10:30", "available": false }
  ]
}
```

**Response 200 — doctor on leave:** `{ "...", "on_leave": true, "slots": [] }`
**Response 200 — clinic closed:** `{ "...", "closed": true, "status": "holiday", "slots": [] }`

**Errors:** `400` bad date format · `404` doctor/clinic not found.

---

# 2. Patient authentication

## 2.1 `POST /public/auth/signup`

**Rate-limit scope:** `auth`

**Request:**
```json
{
  "email": "jane@example.com",      // EmailStr, lowercased server-side
  "password": "min6chars",          // 6–72 chars
  "name": "Jane Doe",               // 1–80 chars
  "phone": "+919999900000",         // ≥10 digits after stripping; normalised to +91XXXXXXXXXX
  "age": 28,                        // optional, 0–150
  "gender": "male"                  // optional, "male" | "female" | "other"
}
```

**Response 200:**
```json
{
  "access_token": "eyJ...",         // JWT, HS256, 30-day TTL, subject = papp_*
  "token_type": "bearer",
  "expires_in": 2592000,            // seconds
  "patient": {
    "patient_app_user_id": "papp_85c8de63b090",
    "email": "jane@example.com",
    "name": "Jane Doe",
    "phone": "+919999900000",
    "age": 28,
    "gender": "male",
    "created_at": "2026-06-14T04:20:00+00:00"
  }
}
```

**Errors:** `409` email already registered · `400` invalid phone · `422` validation · `429` rate-limit.

## 2.2 `POST /public/auth/login`

**Rate-limit scope:** `auth`

**Request:**
```json
{ "email": "jane@example.com", "password": "min6chars" }
```

**Response 200:** Same envelope as signup.

**Errors:** `401` invalid credentials · `422` validation · `429` rate-limit.

## 2.3 `GET /public/auth/me`

Returns the current patient. Requires `Authorization: Bearer <jwt>`.

**Response 200:** Same `patient` object as signup response.

---

# 3. Patient self-data ("My visits" tab)

All endpoints below require `Authorization: Bearer <jwt>`. Identity links via:
1. `patient_app_user_id` stamped on `db.patients` when booking through this API, **OR**
2. Phone-number last-10-digit match (so existing clinic patients see their history on first signup).

A brand-new user with no matching records receives empty arrays — guaranteed by tests.

## 3.1 `GET /public/me/appointments`

**Query params:**

| Name | Type | Default | Notes |
|------|------|---------|-------|
| `scope` | enum | `all` | `all` · `upcoming` · `past` |
| `limit` | int | 50 | 1–200 |

**Response 200:**
```json
{
  "count": 1,
  "items": [
    {
      "appointment_id": "apt_96524416e89b",
      "clinic_id": "clinic_demo",
      "patient_id": "pat_e5263a24f2c1",
      "patient_name": "Smoke Test",
      "patient_phone": "+919999955501",
      "doctor_id": "user_demo_doctor",
      "doctor_name": "Dr. Anjali Mehta",
      "date_time": "2026-06-16T10:00:00",
      "duration_minutes": 30,
      "reason": "Headache",
      "status": "scheduled",           // scheduled | done | cancelled | no_show
      "type": "scheduled",             // scheduled | walk_in
      "source": "patient_app",
      "payment_order_id": "order_T1Nyn...",
      "payment_id": "pay_68f47...",
      "created_at": "2026-06-14T04:51:40+00:00",
      "clinic": { "name": "Sanathoi", "phone": "+91-...", "slug": "sanathoi" }
    }
  ]
}
```

## 3.2 `GET /public/me/prescriptions`

**Query param:** `limit` (int, default 50, 1–200)

**Response 200:**
```json
{
  "count": 1,
  "items": [
    {
      "prescription_id": "rx_ab12...",
      "clinic_id": "clinic_demo",
      "patient_id": "pat_e5263a24f2c1",
      "doctor_id": "user_demo_doctor",
      "doctor_name": "Dr. Anjali Mehta",
      "date": "2026-06-16",
      "diagnosis": "Migraine",
      "medicines": [
        { "name": "Paracetamol", "dose": "500mg", "frequency": "TID", "duration_days": 5 }
      ],
      "notes": "Hydration + rest",
      "created_at": "2026-06-16T11:00:00+00:00",
      "clinic": { "name": "Sanathoi", "phone": "+91-...", "slug": "sanathoi" }
    }
  ]
}
```

## 3.3 `GET /public/me/invoices`

**Query params:**

| Name | Type | Default | Notes |
|------|------|---------|-------|
| `status` | enum | – | `paid` · `unpaid` (omit for both) |
| `limit` | int | 50 | 1–200 |

**Response 200:**
```json
{
  "count": 1,
  "items": [
    {
      "invoice_id": "inv_ccc7b5915154",
      "patient_id": "pat_e5263a24f2c1",
      "patient_name": "Smoke Test",
      "clinic_id": "clinic_demo",
      "amount": 500.0,
      "status": "paid",                       // paid | unpaid
      "paid_at": "2026-06-14T04:51:40+00:00",
      "payment_method": "upi",                // cash | upi | card | bank_transfer
      "share_token": "Es5Nd7k5lwgfV9XYqLvfdg",
      "public_share_path": "/public/invoice/Es5Nd7k5lwgfV9XYqLvfdg",
      "created_at": "2026-06-14T04:51:40+00:00",
      "clinic": { "name": "Sanathoi", "phone": "+91-...", "slug": "sanathoi" }
    }
  ]
}
```

The `public_share_path` is a **publicly accessible** URL that renders the invoice (HTML + PDF download) without auth — designed for forwarding via WhatsApp/email.

---

# 4. Booking & payment (pay-first flow)

The complete state machine:

```
┌──────────────────┐   POST payment/order   ┌────────────────────┐
│ slot chosen      │ ─────────────────────▶ │ Razorpay order_id  │
└──────────────────┘                        │ + key_id returned  │
                                            └─────────┬──────────┘
                                                      │
                                         Razorpay checkout SDK
                                                      │
                                                      ▼
┌──────────────────┐  POST payment-success   ┌────────────────────┐
│ payment_id +     │ ─────────────────────▶ │ signature verified │
│ signature got    │                        │ (client fail-fast) │
└──────────────────┘                        └─────────┬──────────┘
                                                      │
                                                      ▼
┌──────────────────┐  POST book-appointment  ┌────────────────────┐
│                  │ ─────────────────────▶ │ atomic write:      │
│                  │                        │  • verify sig      │
│                  │                        │  • slot guard      │
│                  │                        │  • create apt      │
│                  │                        │  • create paid inv │
│                  │                        │  • notify clinic   │
└──────────────────┘                        └────────────────────┘
```

## 4.1 `POST /public/payment/order`

**Rate-limit scope:** `booking` · Requires patient JWT.

**Request:**
```json
{
  "clinic_id": "clinic_demo",
  "doctor_id": "user_demo_doctor",
  "date_time": "2026-06-20T10:00:00",     // ISO-8601, second precision
  "amount": 500                           // optional; falls back to clinic.default_consultation_fee
}
```

**Response 200:**
```json
{
  "order_id": "order_T1NynWfayKj5tz",     // pass to Razorpay checkout
  "amount": 50000,                        // paise (₹ × 100)
  "currency": "INR",
  "key_id": "rzp_test_Sngf0lNiHTfMfY",    // Razorpay publishable key
  "patient_name": "Smoke Test",
  "patient_email": "jane@example.com",
  "patient_phone": "+919999955501"
}
```

**Side effect:** a `db.payment_transactions` row is inserted with `status: "pending"`, linked to `(clinic_id, doctor_id, date_time, patient_app_user_id)`.

**Errors:** `404` clinic / doctor not found · `409` slot already booked · `503` Razorpay not configured · `502` Razorpay upstream failure.

## 4.2 `POST /public/payment-success`

Lightweight **client-side fail-fast** signature check. Patient app calls this from its Razorpay success handler to confirm the signature is genuine **before** invoking `/book-appointment`. Does not mutate state.

**Rate-limit scope:** `booking` · Requires patient JWT.

**Request:**
```json
{
  "razorpay_order_id":   "order_T1NynWfayKj5tz",
  "razorpay_payment_id": "pay_68f473710f839db5",
  "razorpay_signature":  "1dbfa20a2287..."   // 64-hex HMAC-SHA256
}
```

**Signature formula** (server-side check):
```
expected = HMAC_SHA256( RAZORPAY_KEY_SECRET, f"{order_id}|{payment_id}" )
match    = constant_time_compare(expected, signature)
```

**Response 200:** `{ "ok": true, "verified": true }`
**Response 400:** `{ "detail": "Invalid payment signature" }`

## 4.3 `POST /public/book-appointment`

**Atomic** server-side step that turns a successful payment into a real appointment. **Idempotent** on `razorpay_order_id` — re-calling with the same order returns the original appointment.

**Rate-limit scope:** `booking` · Requires patient JWT.

**Request:**
```json
{
  "clinic_id":            "clinic_demo",
  "doctor_id":            "user_demo_doctor",
  "date_time":            "2026-06-20T10:00:00",
  "reason":               "Headache",          // optional, ≤200 chars
  "razorpay_order_id":    "order_T1NynWfayKj5tz",
  "razorpay_payment_id":  "pay_68f473710f839db5",
  "razorpay_signature":   "1dbfa20a2287...",
  "amount":               500.0
}
```

**Server validation chain (short-circuits on first failure):**
1. Re-verify Razorpay signature → `400` on fail
2. Look up `payment_transactions[order_id]` → `404` if missing
3. Confirm `txn.patient_app_user_id == jwt.sub` → `403` otherwise
4. If `txn.status == "complete"` and `appointment_id` exists → **return original** with `already_booked: true` (idempotent)
5. Re-fetch clinic + doctor → `404` if either missing
6. Re-check slot collision → `409` if taken (txn marked `refund_due`)
7. Find-or-create `db.patients` record (phone last-10 match)
8. Insert appointment (`source: "patient_app"`)
9. Insert paid invoice (`payment_method: "upi"`)
10. Mark txn `complete` + back-reference appointment & invoice
11. Fire-and-forget notification email via Resend

**Response 200:**
```json
{
  "ok": true,
  "appointment": { /* full appointment doc — see 3.1 */ },
  "invoice": {
    "invoice_id": "inv_ccc7b5915154",
    "amount": 500.0,
    "share_token": "Es5Nd7k5lwgfV9XYqLvfdg",
    "status": "paid"
  },
  "clinic": { "name": "Sanathoi", "phone": "+91-...", "address": "MG Road" }
}
```

**Response 200 — idempotent replay:**
```json
{ "ok": true, "appointment": { "..." }, "already_booked": true }
```

**Errors:**

| Code | When |
|------|------|
| 400 | Invalid Razorpay signature |
| 403 | Order belongs to a different patient_app user |
| 404 | Clinic / Doctor / Payment order not found |
| 409 | Slot taken between order + book (payment marked `refund_due`) · clinic closed · payment already consumed |
| 422 | Bad payload shape |
| 429 | Rate limit |

---

# 5. Webhooks (incoming)

> **None implemented yet.** The patient app uses the *pay-first* flow (4.x) which never relies on Razorpay-to-server webhooks.

For future v2, the following endpoint is reserved:

## 5.1 `POST /public/webhook/razorpay` (RESERVED — not live)

| | |
|---|---|
| **Purpose** | Receive `payment.captured` / `payment.failed` / `refund.processed` events directly from Razorpay's webhook service. |
| **Headers** | `X-Razorpay-Signature: <hex>` (HMAC-SHA256 of raw body using webhook secret — different from key secret) |
| **Validation** | `hmac.compare_digest(expected, header)` on the raw request body |
| **Idempotency** | Use `event.id` as the unique key in `db.webhook_events` |
| **Response** | `{ "ok": true }` 200 always (Razorpay retries on non-2xx) |

When you want this turned on, set `RAZORPAY_WEBHOOK_SECRET` in `.env` and enable the endpoint — the contract above is ready.

---

# 6. Outgoing notifications (from server, on booking success)

Triggered async (never blocks the booking response):

| Channel | When | Recipient | Content |
|---------|------|-----------|---------|
| **Resend email** | After `book-appointment` 200 | First admin/doctor of the clinic | Patient name, doctor, date_time, reason, amount, appointment_id |
| **In-app** | Implicit | Clinic staff | Appointment appears in `/api/appointments` and `/api/dashboard/summary` automatically (no push needed; clinic web polls) |
| **WhatsApp / SMS** | – | – | Not sent server-side. The clinic-side dashboard has WhatsApp `wa.me` quick-send links to the patient |

**Failure policy:** Notifications are best-effort. A Resend outage **does NOT fail** the booking — it just logs a warning. The audit log still records `public.book` as `status: "ok"`.

---

# 7. Versioning & deprecation

| | |
|---|---|
| **Current version** | v1 (this document) |
| **Versioning style** | URL-prefixed when v2 ships (`/public/v2/...`). v1 endpoints remain reachable for ≥6 months after v2 launch |
| **Breaking-change channel** | Bumped in `/api/system/integrations` → `patient_app_api.version` |

---

# 8. Test harness

A complete pytest suite ships with the repo:

```bash
cd /app/backend
REACT_APP_BACKEND_URL=https://...preview.emergentagent.com \
  pytest tests/test_iter17_public_api.py -v
# 29/29 passing
```

Covers: API-key gate, JWT auth, discovery, signature verification, idempotency, audit log, cross-tenant isolation, error codes, status filters.
