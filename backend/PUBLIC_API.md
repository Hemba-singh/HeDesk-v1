# HeDesk Patient App — Public REST API

Secure REST API for the standalone HeDesk Patient mobile application.
All endpoints require an `X-API-Key` header. Patient-scoped endpoints additionally require a `Authorization: Bearer <patient_jwt>` header.

**Base URL** (preview): `https://clinic-dashboard-83.preview.emergentagent.com/api`
**Base URL** (production): `https://hedesk.help/api`

---

## Security layers

| Layer | Mechanism |
|-------|-----------|
| App identity | `X-API-Key: <PATIENT_APP_API_KEY>` (constant-time compare) |
| Patient identity | `Authorization: Bearer <jwt>` (30-day TTL, HS256, separate secret from staff JWTs) |
| Rate limit | Per-IP token bucket: `auth` 10/min, `booking` 10/min, `default` 60/min |
| Payment integrity | Razorpay HMAC-SHA256 signature verification on every booking |
| Audit log | Every public endpoint writes to `db.audit_logs` with IP, UA, event, status |
| Multi-tenant | Booking writes to `db.appointments` with `source: "patient_app"`; visible to clinic admin via existing dashboards |

---

## Endpoints

### Discovery (no patient login required)

| Method | Path | Purpose |
|--------|------|---------|
| `GET` | `/public/clinics?city=&q=&limit=` | List active clinics |
| `GET` | `/public/clinics/{clinic_id}` | Single clinic + doctor count |
| `GET` | `/public/doctors?clinic_id=&limit=` | List doctors (optionally filtered) |
| `GET` | `/public/doctors/{doctor_id}` | Single doctor + parent clinic |
| `GET` | `/public/slots/{doctor_id}?date=YYYY-MM-DD` | Available slots for date + fee |

### Patient auth

| Method | Path | Purpose |
|--------|------|---------|
| `POST` | `/public/auth/signup` | Create patient account → returns JWT |
| `POST` | `/public/auth/login` | Login → returns JWT |
| `GET` | `/public/auth/me` | Current patient (requires JWT) |
| `GET` | `/public/me/appointments?scope=all\|upcoming\|past` | List patient's own appointments across all clinics |
| `GET` | `/public/me/prescriptions` | List patient's prescriptions (newest first) |
| `GET` | `/public/me/invoices?status=paid\|unpaid` | List patient's invoices (includes `public_share_path` per invoice for PDF download) |

**Signup body:**
```json
{
  "email": "patient@example.com",
  "password": "min 6 chars",
  "name": "Jane Doe",
  "phone": "+919999900000",
  "age": 28,
  "gender": "male"
}
```

### Booking flow (pay-first)

1. `POST /public/payment/order` → returns `order_id` + Razorpay `key_id`
2. Patient app opens Razorpay checkout with that order
3. On Razorpay success: app calls `POST /public/payment-success` to verify signature
4. `POST /public/book-appointment` with the payment artefacts → server verifies signature, validates slot, creates appointment + paid invoice, fires notifications

**Create order:**
```json
POST /public/payment/order
{ "clinic_id": "clinic_demo", "doctor_id": "user_demo_doctor",
  "date_time": "2026-06-20T10:00:00", "amount": 500 }
```

**Book appointment:**
```json
POST /public/book-appointment
{ "clinic_id": "clinic_demo", "doctor_id": "user_demo_doctor",
  "date_time": "2026-06-20T10:00:00", "reason": "Headache",
  "razorpay_order_id": "order_...", "razorpay_payment_id": "pay_...",
  "razorpay_signature": "<hex>", "amount": 500 }
```

Returns `{ ok: true, appointment, invoice, clinic }`. Same call is idempotent — repeating with the same `razorpay_order_id` returns the original appointment.

---

## Error codes

| Code | Meaning |
|------|---------|
| 400 | Invalid signature / bad payload |
| 401 | Missing/invalid API key OR patient JWT |
| 403 | Order belongs to a different patient |
| 404 | Clinic/Doctor/Payment-order not found |
| 409 | Slot already booked, duplicate signup, or clinic closed |
| 422 | Pydantic validation failure |
| 429 | Rate limit exceeded (see `Retry-After` header) |
| 502 | Razorpay upstream failure |
| 503 | Razorpay or API key not configured on server |

---

## Environment

Server requires these in `backend/.env`:
```
PATIENT_APP_API_KEY="<long random string>"
PATIENT_JWT_SECRET="<long random string>"
RAZORPAY_KEY_ID="rzp_..."
RAZORPAY_KEY_SECRET="..."
```

Rotate `PATIENT_APP_API_KEY` to revoke all mobile app installs (the app must ship the new key in its next release or pull it from a config endpoint).

---

## Testing

```
cd /app/backend
REACT_APP_BACKEND_URL=<preview-url> pytest tests/test_iter17_public_api.py -v
```

21/21 passing.
