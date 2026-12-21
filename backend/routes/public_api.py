"""Public REST API for the HeDesk Patient mobile app.

All endpoints under /api/public/* require an `X-API-Key` header that matches
PATIENT_APP_API_KEY. Patient-specific endpoints additionally require a
`Authorization: Bearer <patient_jwt>` header obtained via /auth/login.

Security layers:
  1. API key gate (verify_api_key dependency)
  2. Rate limiting (per IP + endpoint, in-memory token bucket)
  3. Pydantic request validation (4xx on bad payloads)
  4. Patient JWT (subject = patient_app_user_id; signed with PATIENT_JWT_SECRET)
  5. Razorpay signature verification on payment confirmation
  6. Audit logs (every request → db.audit_logs)

The patient app NEVER sees database credentials. All writes go through these
endpoints. Appointments created here appear immediately in the clinic dashboard
because they land in db.appointments with source='patient_app'.
"""
from core import *
from datetime import datetime, timezone, timedelta
from collections import defaultdict, deque
from fastapi import HTTPException, Depends, Request, Header, Query
from typing import Optional, List
from pydantic import BaseModel, EmailStr, Field
import uuid, hmac, hashlib, jwt, bcrypt, secrets, asyncio, threading, re
import resend
from pymongo import ReturnDocument

# ----------------------- Rate limiting (in-memory token bucket) -----------------------
# Keyed by (ip, scope). Each scope has its own limit. Resets every window.
_RATE_BUCKETS: dict = defaultdict(deque)
_RATE_LOCK = threading.Lock()

RATE_LIMITS = {
    "default": (60, 60),   # 60 req / 60s
    "auth":    (10, 60),   # 10 auth requests / 60s
    "booking": (10, 60),   # 10 booking attempts / 60s
}

def _client_ip(request: Request) -> str:
    return client_ip(request)  # core: XFF only when TRUST_PROXY set

def rate_limit(scope: str = "default"):
    """FastAPI dependency factory — raises 429 when over budget."""
    async def _dep(request: Request):
        max_req, window = RATE_LIMITS.get(scope, RATE_LIMITS["default"])
        key = f"{_client_ip(request)}:{scope}"
        now = datetime.now(timezone.utc).timestamp()
        cutoff = now - window
        with _RATE_LOCK:
            bucket = _RATE_BUCKETS[key]
            while bucket and bucket[0] < cutoff:
                bucket.popleft()
            if len(bucket) >= max_req:
                retry = int(window - (now - bucket[0]) + 1)
                raise HTTPException(
                    status_code=429,
                    detail=f"Rate limit exceeded. Retry in {retry}s",
                    headers={"Retry-After": str(retry)},
                )
            bucket.append(now)
    return _dep

# ----------------------- API key auth -----------------------
async def verify_api_key(x_api_key: Optional[str] = Header(default=None, alias="X-API-Key")):
    """Require a valid X-API-Key header. Configured via PATIENT_APP_API_KEY env var."""
    if not PATIENT_APP_API_KEY:
        raise HTTPException(status_code=503, detail="Public API not configured on this server")
    if not x_api_key:
        raise HTTPException(status_code=401, detail="Missing X-API-Key header")
    # Constant-time compare
    if not hmac.compare_digest(x_api_key, PATIENT_APP_API_KEY):
        raise HTTPException(status_code=401, detail="Invalid API key")
    return True

# ----------------------- Patient JWT -----------------------
PATIENT_JWT_ALGORITHM = "HS256"
PATIENT_JWT_TTL_DAYS = 30

def create_patient_token(patient_app_user_id: str, email: str) -> str:
    payload = {
        "sub": patient_app_user_id,
        "email": email,
        "type": "patient_access",
        "exp": datetime.now(timezone.utc) + timedelta(days=PATIENT_JWT_TTL_DAYS),
    }
    return jwt.encode(payload, PATIENT_JWT_SECRET, algorithm=PATIENT_JWT_ALGORITHM)

async def get_current_patient(authorization: Optional[str] = Header(default=None)) -> dict:
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(status_code=401, detail="Missing Bearer token")
    token = authorization.split(" ", 1)[1].strip()
    try:
        payload = jwt.decode(token, PATIENT_JWT_SECRET, algorithms=[PATIENT_JWT_ALGORITHM])
    except jwt.ExpiredSignatureError:
        raise HTTPException(status_code=401, detail="Token expired")
    except jwt.PyJWTError:
        raise HTTPException(status_code=401, detail="Invalid token")
    if payload.get("type") != "patient_access":
        raise HTTPException(status_code=401, detail="Invalid token type")
    pid = payload.get("sub")
    user = await db.patient_app_users.find_one(
        {"patient_app_user_id": pid}, {"_id": 0, "password_hash": 0, "otp_hash": 0})
    if not user:
        raise HTTPException(status_code=401, detail="Patient account not found")
    return user

# ----------------------- Audit log -----------------------
async def log_audit(event: str, request: Request, *, patient_app_user_id: Optional[str] = None,
                    payload_summary: Optional[dict] = None, status: str = "ok",
                    extra: Optional[dict] = None):
    """Persist an audit event. Best-effort — never blocks the response."""
    try:
        doc = {
            "audit_id": f"aud_{uuid.uuid4().hex[:12]}",
            "event": event,
            "ip": _client_ip(request),
            "user_agent": (request.headers.get("user-agent") or "")[:200],
            "path": str(request.url.path),
            "method": request.method,
            "patient_app_user_id": patient_app_user_id,
            "payload_summary": payload_summary or {},
            "status": status,
            "extra": extra or {},
            "created_at": datetime.now(timezone.utc).isoformat(),
        }
        await db.audit_logs.insert_one(doc)
    except Exception as e:
        logger.warning(f"Audit log failed for {event}: {e}")

# ----------------------- Pydantic models -----------------------
class PatientSignup(BaseModel):
    email: EmailStr
    password: str = Field(min_length=6, max_length=72)
    name: str = Field(min_length=1, max_length=80)
    phone: str = Field(min_length=10, max_length=20)
    age: Optional[int] = Field(default=None, ge=0, le=150)
    gender: Optional[str] = Field(default=None, pattern="^(male|female|other)$")

class PatientLogin(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=128)

class CreateOrderRequest(BaseModel):
    clinic_id: str
    doctor_id: str
    date_time: str  # ISO
    # Deprecated/ignored: the fee is always derived server-side from the
    # doctor/clinic record. Kept so older app builds do not break.
    amount: Optional[float] = None

class BookAppointmentRequest(BaseModel):
    clinic_id: str
    doctor_id: str
    date_time: str  # ISO
    reason: Optional[str] = Field(default="", max_length=200)
    # Payment artefacts (required for pay-first flow)
    razorpay_order_id: str
    razorpay_payment_id: str
    razorpay_signature: str
    # Deprecated: if sent it must equal the amount on the server-created
    # payment transaction; the invoice amount comes from that transaction.
    amount: Optional[float] = Field(default=None, gt=0)

class PhoneOtpVerifyRequest(BaseModel):
    code: str = Field(min_length=6, max_length=6, pattern=r"^\d{6}$")

class PaymentSuccessRequest(BaseModel):
    razorpay_order_id: str
    razorpay_payment_id: str
    razorpay_signature: str

# ----------------------- Helpers -----------------------
def _public_clinic_card(c: dict) -> dict:
    return {
        "clinic_id": c["clinic_id"],
        "name": c.get("name"),
        "slug": c.get("slug"),
        "tagline": c.get("tagline", ""),
        "address": c.get("address", ""),
        "phone": c.get("phone", ""),
        "city": c.get("city", ""),
        "primary_color": c.get("primary_color") or "#2563EB",
        "logo_file_id": c.get("logo_file_id"),
        "banner_file_id": c.get("banner_file_id"),
        "status": c.get("status", "open"),
        "default_consultation_fee": c.get("default_consultation_fee"),
    }

def _public_doctor_card(d: dict) -> dict:
    return {
        "doctor_id": d["user_id"],
        "name": d.get("name"),
        "clinic_id": d.get("clinic_id"),
        "specialty": d.get("specialty", ""),
        "role": d.get("role"),
    }

def _verify_razorpay_signature(order_id: str, payment_id: str, signature: str) -> bool:
    """Verifies HMAC-SHA256 signature per Razorpay docs.
    Body = `${order_id}|${payment_id}` signed with the secret."""
    if not RAZORPAY_KEY_SECRET:
        return False
    body = f"{order_id}|{payment_id}".encode("utf-8")
    expected = hmac.new(RAZORPAY_KEY_SECRET.encode("utf-8"), body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, signature)

# ----------------------- Phone verification (OTP) -----------------------
# PHI (appointments/prescriptions/invoices) is only linked to a patient-app
# account after the account proves control of its phone number via OTP.
# Signup/login themselves stay open so the app flow is not broken; an
# unverified account simply sees no clinic records and cannot book.
OTP_TTL_MINUTES = 10
OTP_MAX_ATTEMPTS = 5
OTP_RESEND_COOLDOWN_SECONDS = 60
OTP_MAX_SENDS_PER_HOUR = 5
_OTP_LOCK = asyncio.Lock()

def _phone_last10(phone) -> Optional[str]:
    digits = "".join(ch for ch in (phone or "") if ch.isdigit())
    return digits[-10:] if len(digits) >= 10 else None

def _is_phone_verified(user: dict) -> bool:
    """True only if OTP verification completed for the *current* phone.
    Legacy accounts without the flag are unverified (fail closed)."""
    last10 = _phone_last10(user.get("phone"))
    return bool(
        last10
        and user.get("phone_verified") is True
        and user.get("phone_verified_for") == last10
    )

def _public_patient(user: dict) -> dict:
    out = {k: v for k, v in user.items()
           if k not in ("_id", "password_hash", "otp_hash", "otp_code")}
    out["phone_verified"] = _is_phone_verified(user)
    return out

def _require_phone_verified(user: dict):
    if not _is_phone_verified(user):
        raise HTTPException(
            status_code=403,
            detail="Phone verification required. Verify your phone number to continue.",
        )

def _otp_hash(patient_app_user_id: str, last10: str, code: str) -> str:
    msg = f"{patient_app_user_id}:{last10}:{code}".encode("utf-8")
    return hmac.new(PATIENT_JWT_SECRET.encode("utf-8"), msg, hashlib.sha256).hexdigest()

async def _deliver_phone_otp(phone: str, code: str) -> bool:
    """Send the OTP over the existing WhatsApp (WaSender) hook.

    Uses the low-level sender directly so the plaintext code is never written
    to the WhatsApp message log. The MSG91 hook is a DLT booking-confirmation
    template and cannot carry an OTP, so it is deliberately not reused here.
    """
    if not WASENDER_API_KEY:
        return False
    try:
        from routes.whatsapp import _wasender_send, _normalize_indian_phone
        await _wasender_send({
            "to": _normalize_indian_phone(phone),
            "text": f"Your HeDesk verification code is {code}. "
                    f"It expires in {OTP_TTL_MINUTES} minutes. Do not share it.",
        })
        return True
    except Exception as e:
        logger.warning(f"Phone OTP delivery failed: {e}")
        return False

# ----------------------- Booking helpers -----------------------
def _clinic_bookable(clinic: dict) -> bool:
    if clinic.get("suspended"):
        return False
    return not clinic.get("status") or clinic["status"] == "open"

def _server_booking_fee(clinic: dict, doctor: Optional[dict]) -> float:
    """Consultation fee from server records only — never from the client."""
    for source in (doctor or {}, clinic or {}):
        for key in ("consultation_fee", "default_consultation_fee"):
            try:
                fee = float(source.get(key) or 0)
            except (TypeError, ValueError):
                fee = 0
            if 0 < fee <= 100000:
                return round(fee, 2)
    return 500.0

def _canonical_slot_datetime(raw: str) -> str:
    """Normalise a client datetime to clinic wall-time 'YYYY-MM-DDTHH:MM:SS'
    (Asia/Kolkata) so slot-collision checks cannot be dodged with equivalent
    strings ('...T10:00', '...T10:00:00+05:30', microseconds, etc.).
    Naive values are taken as clinic wall time, matching the slots endpoint."""
    try:
        dt = datetime.fromisoformat(str(raw).strip().replace("Z", "+00:00"))
    except ValueError:
        raise HTTPException(status_code=400, detail="date_time must be ISO format")
    if dt.tzinfo is not None:
        dt = dt.astimezone(timezone(timedelta(hours=5, minutes=30))).replace(tzinfo=None)
    if dt.second or dt.microsecond:
        raise HTTPException(status_code=400, detail="date_time must be on a whole minute")
    now_ist = (datetime.now(timezone.utc) + timedelta(hours=5, minutes=30)).replace(tzinfo=None)
    if dt < now_ist - timedelta(minutes=5):
        raise HTTPException(status_code=400, detail="date_time is in the past")
    if dt > now_ist + timedelta(days=90):
        raise HTTPException(status_code=400, detail="date_time is too far in the future")
    return dt.strftime("%Y-%m-%dT%H:%M:%S")

async def _assert_slot_on_schedule(clinic_id: str, doctor_id: str, canonical_dt: str):
    """Reject bookings outside the doctor's published schedule / on leave /
    off the slot grid — the same grid the slots endpoint advertises."""
    date_part, time_part = canonical_dt[:10], canonical_dt[11:16]
    target = datetime.strptime(date_part, "%Y-%m-%d").date()
    sched = await db.doctor_schedules.find_one(
        {"clinic_id": clinic_id, "doctor_id": doctor_id}, {"_id": 0}
    ) or _default_schedule(clinic_id, doctor_id)
    if date_part in (sched.get("leaves") or []):
        raise HTTPException(status_code=409, detail="Doctor is on leave on this date")
    slot_dur = sched.get("slot_duration_minutes", 30) or 30
    start_m = _hhmm_to_minutes(time_part)
    blocks = (sched.get("weekly_hours") or {}).get(WEEKDAY_KEYS[target.weekday()], [])
    for b in blocks:
        try:
            block_start, block_end = _hhmm_to_minutes(b["start"]), _hhmm_to_minutes(b["end"])
        except Exception:
            continue
        if block_start <= start_m and start_m + slot_dur <= block_end \
                and (start_m - block_start) % slot_dur == 0:
            return slot_dur
    raise HTTPException(status_code=409, detail="Selected time is outside the doctor's schedule")

def _strip_share_tokens(items: list) -> list:
    for item in items:
        if isinstance(item, dict):
            item.pop("share_token", None)
            item.pop("public_share_path", None)
    return items

# ----------------------- Public discovery endpoints -----------------------
@api_router.get("/public/clinics", dependencies=[Depends(verify_api_key), Depends(rate_limit("default"))])
async def list_public_clinics(
    request: Request,
    city: Optional[str] = Query(default=None, max_length=80),
    q: Optional[str] = Query(default=None, max_length=80),
    limit: int = Query(default=50, ge=1, le=100),
):
    """List active clinics. Optional city/text search."""
    query = {"status": {"$ne": "closed"}, "suspended": {"$ne": True}}
    if city:
        query["city"] = {"$regex": f"^{re.escape(city)}", "$options": "i"}
    if q:
        query["name"] = {"$regex": re.escape(q), "$options": "i"}
    cursor = db.clinics.find(query, {"_id": 0}).sort("name", 1).limit(limit)
    items = [_public_clinic_card(c) async for c in cursor]
    await log_audit("public.clinics.list", request, payload_summary={"count": len(items), "city": city, "q": q})
    return {"items": items, "count": len(items)}

@api_router.get("/public/clinics/{clinic_id}", dependencies=[Depends(verify_api_key), Depends(rate_limit("default"))])
async def get_public_clinic(clinic_id: str, request: Request):
    clinic = await db.clinics.find_one({"clinic_id": clinic_id}, {"_id": 0})
    if not clinic or clinic.get("suspended"):
        raise HTTPException(status_code=404, detail="Clinic not found")
    # Also include public doctor count
    doc_count = await db.users.count_documents({
        "clinic_id": clinic_id,
        "role": {"$in": ["admin", "doctor"]},
    })
    await log_audit("public.clinic.detail", request, payload_summary={"clinic_id": clinic_id})
    return {**_public_clinic_card(clinic), "doctor_count": doc_count}

@api_router.get("/public/doctors", dependencies=[Depends(verify_api_key), Depends(rate_limit("default"))])
async def list_public_doctors(
    request: Request,
    clinic_id: Optional[str] = Query(default=None),
    limit: int = Query(default=100, ge=1, le=200),
):
    """List doctors. Provide clinic_id to filter to one clinic."""
    query = {"role": {"$in": ["admin", "doctor"]}}
    if clinic_id:
        clinic = await db.clinics.find_one({"clinic_id": clinic_id}, {"_id": 0, "suspended": 1})
        if not clinic or clinic.get("suspended"):
            return {"items": [], "count": 0}
        query["clinic_id"] = clinic_id
    cursor = db.users.find(query, {"_id": 0, "password_hash": 0}).sort("name", 1).limit(limit)
    items = [_public_doctor_card(d) async for d in cursor]
    await log_audit("public.doctors.list", request, payload_summary={"clinic_id": clinic_id, "count": len(items)})
    return {"items": items, "count": len(items)}

@api_router.get("/public/doctors/{doctor_id}", dependencies=[Depends(verify_api_key), Depends(rate_limit("default"))])
async def get_public_doctor(doctor_id: str, request: Request):
    d = await db.users.find_one({"user_id": doctor_id, "role": {"$in": ["admin", "doctor"]}},
                                {"_id": 0, "password_hash": 0})
    if not d:
        raise HTTPException(status_code=404, detail="Doctor not found")
    clinic = await db.clinics.find_one({"clinic_id": d["clinic_id"]}, {"_id": 0})
    if clinic and clinic.get("suspended"):
        raise HTTPException(status_code=404, detail="Doctor not found")
    await log_audit("public.doctor.detail", request, payload_summary={"doctor_id": doctor_id})
    return {
        **_public_doctor_card(d),
        "clinic": _public_clinic_card(clinic) if clinic else None,
    }

@api_router.get("/public/slots/{doctor_id}", dependencies=[Depends(verify_api_key), Depends(rate_limit("default"))])
async def get_public_slots(doctor_id: str, request: Request, date: str = Query(..., description="YYYY-MM-DD")):
    doc = await db.users.find_one({"user_id": doctor_id, "role": {"$in": ["admin", "doctor"]}},
                                  {"_id": 0, "user_id": 1, "name": 1, "clinic_id": 1,
                                   "consultation_fee": 1, "default_consultation_fee": 1})
    if not doc:
        raise HTTPException(status_code=404, detail="Doctor not found")
    clinic = await db.clinics.find_one({"clinic_id": doc["clinic_id"]}, {"_id": 0})
    if not clinic:
        raise HTTPException(status_code=404, detail="Clinic not found")
    if not _clinic_bookable(clinic):
        return {"date": date, "doctor_id": doctor_id, "closed": True,
                "status": clinic.get("status") or "closed", "slots": []}
    try:
        target = datetime.strptime(date, "%Y-%m-%d").date()
    except ValueError:
        raise HTTPException(status_code=400, detail="date must be YYYY-MM-DD")
    sched = await db.doctor_schedules.find_one(
        {"clinic_id": doc["clinic_id"], "doctor_id": doctor_id}, {"_id": 0}
    ) or _default_schedule(doc["clinic_id"], doctor_id)
    if date in (sched.get("leaves") or []):
        return {"date": date, "doctor_id": doctor_id, "on_leave": True, "slots": []}
    weekday = WEEKDAY_KEYS[target.weekday()]
    blocks = (sched.get("weekly_hours") or {}).get(weekday, [])
    slot_dur = sched.get("slot_duration_minutes", 30)
    candidates = []
    for b in blocks:
        start_m = _hhmm_to_minutes(b["start"])
        end_m = _hhmm_to_minutes(b["end"])
        cur = start_m
        while cur + slot_dur <= end_m:
            candidates.append(_minutes_to_hhmm(cur))
            cur += slot_dur
    day_start = f"{date}T00:00:00"
    day_end = f"{date}T23:59:59"
    appts = await db.appointments.find({
        "clinic_id": doc["clinic_id"],
        "doctor_id": doctor_id,
        "date_time": {"$gte": day_start, "$lte": day_end},
        "status": "scheduled",
        "type": {"$ne": "walk_in"},
    }, {"_id": 0, "date_time": 1}).to_list(500)
    booked_times = {a["date_time"][11:16] for a in appts}
    slots = [{"time": c, "available": c not in booked_times} for c in candidates]
    return {
        "date": date,
        "doctor_id": doctor_id,
        "doctor_name": doc.get("name"),
        "clinic_id": doc["clinic_id"],
        "slot_duration_minutes": slot_dur,
        "on_leave": False,
        "slots": slots,
        "consultation_fee": _server_booking_fee(clinic, doc),
    }

# ----------------------- Patient auth -----------------------
@api_router.post("/public/auth/signup", dependencies=[Depends(verify_api_key), Depends(rate_limit("auth"))])
async def patient_signup(payload: PatientSignup, request: Request):
    email = payload.email.lower().strip()
    existing = await db.patient_app_users.find_one({"email": email})
    if existing:
        await log_audit("patient.signup", request, status="duplicate_email",
                        payload_summary={"email": email})
        raise HTTPException(status_code=409, detail="Email already registered")
    phone_digits = "".join(ch for ch in payload.phone if ch.isdigit())
    if len(phone_digits) < 10:
        raise HTTPException(status_code=400, detail="Valid phone number required")
    pid = f"papp_{uuid.uuid4().hex[:12]}"
    doc = {
        "patient_app_user_id": pid,
        "email": email,
        "password_hash": hash_password(payload.password),
        "name": payload.name.strip()[:80],
        "phone": "+91" + phone_digits[-10:],
        "age": payload.age,
        "gender": payload.gender,
        # Phone is unverified until OTP succeeds; no clinic PHI is linked
        # to this account before then (see _clinic_patient_ids_for_user).
        "phone_verified": False,
        "phone_verified_for": None,
        "phone_verified_at": None,
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    await db.patient_app_users.insert_one(doc)
    token = create_patient_token(pid, email)
    await log_audit("patient.signup", request, patient_app_user_id=pid,
                    payload_summary={"email": email})
    return {
        "access_token": token,
        "token_type": "bearer",
        "expires_in": PATIENT_JWT_TTL_DAYS * 24 * 3600,
        "phone_verification_required": True,
        "patient": _public_patient(doc),
    }

@api_router.post("/public/auth/login", dependencies=[Depends(verify_api_key), Depends(rate_limit("auth"))])
async def patient_login(payload: PatientLogin, request: Request):
    email = payload.email.lower().strip()
    user = await db.patient_app_users.find_one({"email": email})
    if not user or not verify_password(payload.password, user["password_hash"]):
        await log_audit("patient.login", request, status="invalid_credentials",
                        payload_summary={"email": email})
        raise HTTPException(status_code=401, detail="Invalid email or password")
    token = create_patient_token(user["patient_app_user_id"], email)
    await log_audit("patient.login", request, patient_app_user_id=user["patient_app_user_id"],
                    payload_summary={"email": email})
    return {
        "access_token": token,
        "token_type": "bearer",
        "expires_in": PATIENT_JWT_TTL_DAYS * 24 * 3600,
        "phone_verification_required": not _is_phone_verified(user),
        "patient": _public_patient(user),
    }

@api_router.get("/public/auth/me", dependencies=[Depends(verify_api_key), Depends(rate_limit("default"))])
async def patient_me(patient: dict = Depends(get_current_patient)):
    return _public_patient(patient)

@api_router.post("/public/auth/phone/send-otp",
                 dependencies=[Depends(verify_api_key), Depends(rate_limit("auth"))])
async def send_phone_otp(request: Request, patient: dict = Depends(get_current_patient)):
    """Send a 6-digit OTP to the account's phone via WhatsApp. Only the
    HMAC hash of the code is stored, with expiry + attempt/send caps."""
    if _is_phone_verified(patient):
        return {"ok": True, "already_verified": True}
    last10 = _phone_last10(patient.get("phone"))
    if not last10:
        raise HTTPException(status_code=400, detail="Valid phone number required")
    if not WASENDER_API_KEY:
        raise HTTPException(status_code=503,
                            detail="Phone verification is not configured on this server")
    pid = patient["patient_app_user_id"]
    async with _OTP_LOCK:
        now = datetime.now(timezone.utc)
        existing = await db.patient_phone_otps.find_one(
            {"patient_app_user_id": pid}, {"_id": 0}) or {}
        # Mongo returns naive UTC datetimes; normalise before comparing.
        sends = [(t if t.tzinfo else t.replace(tzinfo=timezone.utc))
                 for t in (existing.get("send_timestamps") or [])
                 if isinstance(t, datetime)]
        sends = [t for t in sends if t > now - timedelta(hours=1)]
        if sends and (now - max(sends)).total_seconds() < OTP_RESEND_COOLDOWN_SECONDS:
            raise HTTPException(status_code=429,
                                detail="Please wait before requesting another code")
        if len(sends) >= OTP_MAX_SENDS_PER_HOUR:
            raise HTTPException(status_code=429,
                                detail="Too many codes requested. Try again later.")
        code = f"{secrets.randbelow(1000000):06d}"
        await db.patient_phone_otps.update_one(
            {"patient_app_user_id": pid},
            {"$set": {
                "patient_app_user_id": pid,
                "phone_last10": last10,
                "otp_hash": _otp_hash(pid, last10, code),
                "attempts": 0,
                "expires_at": now + timedelta(minutes=OTP_TTL_MINUTES),
                "send_timestamps": sends + [now],
                "updated_at": now,
            }},
            upsert=True,
        )
    if not await _deliver_phone_otp(patient.get("phone"), code):
        # Do not leave a live code the user never received.
        await db.patient_phone_otps.delete_one({"patient_app_user_id": pid})
        await log_audit("patient.phone_otp.send", request, status="delivery_failed",
                        patient_app_user_id=pid)
        raise HTTPException(status_code=502, detail="Could not send verification code")
    await log_audit("patient.phone_otp.send", request, patient_app_user_id=pid)
    return {"ok": True, "expires_in": OTP_TTL_MINUTES * 60,
            "resend_after": OTP_RESEND_COOLDOWN_SECONDS}

@api_router.post("/public/auth/phone/verify-otp",
                 dependencies=[Depends(verify_api_key), Depends(rate_limit("auth"))])
async def verify_phone_otp(payload: PhoneOtpVerifyRequest, request: Request,
                           patient: dict = Depends(get_current_patient)):
    """Verify the OTP. Attempts are consumed atomically before comparison,
    so parallel guesses cannot exceed the cap."""
    if _is_phone_verified(patient):
        return {"ok": True, "already_verified": True, "patient": _public_patient(patient)}
    pid = patient["patient_app_user_id"]
    last10 = _phone_last10(patient.get("phone"))
    now = datetime.now(timezone.utc)
    doc = await db.patient_phone_otps.find_one_and_update(
        {"patient_app_user_id": pid, "phone_last10": last10,
         "expires_at": {"$gt": now}, "attempts": {"$lt": OTP_MAX_ATTEMPTS}},
        {"$inc": {"attempts": 1}},
        projection={"_id": 0},
        return_document=ReturnDocument.AFTER,
    )
    if not doc:
        await log_audit("patient.phone_otp.verify", request, status="no_active_code",
                        patient_app_user_id=pid)
        raise HTTPException(status_code=400,
                            detail="Code expired or too many attempts. Request a new code.")
    if not hmac.compare_digest(doc.get("otp_hash") or "",
                               _otp_hash(pid, last10, payload.code)):
        if doc.get("attempts", 0) >= OTP_MAX_ATTEMPTS:
            await db.patient_phone_otps.delete_one({"patient_app_user_id": pid})
        await log_audit("patient.phone_otp.verify", request, status="invalid_code",
                        patient_app_user_id=pid)
        raise HTTPException(status_code=400, detail="Invalid verification code")
    await db.patient_phone_otps.delete_one({"patient_app_user_id": pid})
    await db.patient_app_users.update_one(
        {"patient_app_user_id": pid},
        {"$set": {"phone_verified": True, "phone_verified_for": last10,
                  "phone_verified_at": now.isoformat()}},
    )
    patient = {**patient, "phone_verified": True, "phone_verified_for": last10,
               "phone_verified_at": now.isoformat()}
    await log_audit("patient.phone_otp.verify", request, patient_app_user_id=pid)
    return {"ok": True, "patient": _public_patient(patient)}

# ----------------------- Patient self-data (My visits) -----------------------
async def _clinic_patient_ids_for_user(user: dict) -> list:
    """Return (patient_id, clinic_id) pairs for this patient-app user.

    SECURITY: returns [] until the account's phone is OTP-verified. Phone
    matching (and any pre-existing patient_app_user_id link, which could have
    been created by booking with someone else's number before this fix) must
    never expose PHI to an unverified account."""
    if not _is_phone_verified(user):
        return []
    last10 = _phone_last10(user.get("phone"))
    or_clauses = [{"patient_app_user_id": user["patient_app_user_id"]}]
    if last10:
        or_clauses.append({"phone": {"$regex": re.escape(last10) + "$"}})
    cursor = db.patients.find({"$or": or_clauses}, {"_id": 0, "patient_id": 1, "clinic_id": 1})
    return [(p["patient_id"], p["clinic_id"]) async for p in cursor]

def _phi_scope_query(pairs: list) -> dict:
    """Scope PHI queries to exact (patient_id, clinic_id) pairs so a record
    is only returned for the clinic where the link was established."""
    return {"$or": [{"patient_id": pid, "clinic_id": cid} for pid, cid in pairs]}

async def _clinic_name_map(clinic_ids: list) -> dict:
    if not clinic_ids:
        return {}
    cursor = db.clinics.find({"clinic_id": {"$in": list(set(clinic_ids))}},
                             {"_id": 0, "clinic_id": 1, "name": 1, "phone": 1, "address": 1, "slug": 1})
    return {c["clinic_id"]: c async for c in cursor}

@api_router.get("/public/me/appointments",
                dependencies=[Depends(verify_api_key), Depends(rate_limit("default"))])
async def my_appointments(
    request: Request,
    scope: str = Query(default="all", pattern="^(all|upcoming|past)$"),
    limit: int = Query(default=50, ge=1, le=200),
    patient: dict = Depends(get_current_patient),
):
    """List the patient's own appointments across every clinic they've visited.
    Empty until the phone is OTP-verified."""
    pairs = await _clinic_patient_ids_for_user(patient)
    if not pairs:
        return {"items": [], "count": 0,
                "phone_verification_required": not _is_phone_verified(patient)}
    now_iso = datetime.now(timezone.utc).isoformat()
    query = _phi_scope_query(pairs)
    if scope == "upcoming":
        query["date_time"] = {"$gte": now_iso}
    elif scope == "past":
        query["date_time"] = {"$lt": now_iso}
    sort_dir = 1 if scope == "upcoming" else -1
    cursor = db.appointments.find(query, {"_id": 0, "share_token": 0}).sort("date_time", sort_dir).limit(limit)
    items = _strip_share_tokens(await cursor.to_list(limit))
    cmap = await _clinic_name_map([a["clinic_id"] for a in items])
    for a in items:
        c = cmap.get(a.get("clinic_id"))
        if c:
            a["clinic"] = {"name": c.get("name"), "phone": c.get("phone"), "slug": c.get("slug")}
    await log_audit("public.me.appointments", request,
                    patient_app_user_id=patient["patient_app_user_id"],
                    payload_summary={"scope": scope, "count": len(items)})
    return {"items": items, "count": len(items)}

@api_router.get("/public/me/prescriptions",
                dependencies=[Depends(verify_api_key), Depends(rate_limit("default"))])
async def my_prescriptions(
    request: Request,
    limit: int = Query(default=50, ge=1, le=200),
    patient: dict = Depends(get_current_patient),
):
    """List the patient's prescriptions across every clinic they've visited.
    Empty until the phone is OTP-verified; share tokens are never exposed."""
    pairs = await _clinic_patient_ids_for_user(patient)
    if not pairs:
        return {"items": [], "count": 0,
                "phone_verification_required": not _is_phone_verified(patient)}
    cursor = db.prescriptions.find(
        _phi_scope_query(pairs),
        {"_id": 0, "share_token": 0},
    ).sort("date", -1).limit(limit)
    items = _strip_share_tokens(await cursor.to_list(limit))
    cmap = await _clinic_name_map([rx.get("clinic_id") for rx in items])
    for rx in items:
        c = cmap.get(rx.get("clinic_id"))
        if c:
            rx["clinic"] = {"name": c.get("name"), "phone": c.get("phone"), "slug": c.get("slug")}
    await log_audit("public.me.prescriptions", request,
                    patient_app_user_id=patient["patient_app_user_id"],
                    payload_summary={"count": len(items)})
    return {"items": items, "count": len(items)}

@api_router.get("/public/me/invoices",
                dependencies=[Depends(verify_api_key), Depends(rate_limit("default"))])
async def my_invoices(
    request: Request,
    status: Optional[str] = Query(default=None, pattern="^(paid|unpaid)$"),
    limit: int = Query(default=50, ge=1, le=200),
    patient: dict = Depends(get_current_patient),
):
    """List the patient's own invoices. Use ?status=unpaid to show outstanding bills.
    Empty until the phone is OTP-verified; share tokens are never exposed."""
    pairs = await _clinic_patient_ids_for_user(patient)
    if not pairs:
        return {"items": [], "count": 0,
                "phone_verification_required": not _is_phone_verified(patient)}
    query = _phi_scope_query(pairs)
    if status:
        query = {"$and": [query, {"status": status}]}
    cursor = db.invoices.find(query, {"_id": 0, "share_token": 0}).sort("created_at", -1).limit(limit)
    items = _strip_share_tokens(await cursor.to_list(limit))
    cmap = await _clinic_name_map([inv.get("clinic_id") for inv in items])
    for inv in items:
        c = cmap.get(inv.get("clinic_id"))
        if c:
            inv["clinic"] = {"name": c.get("name"), "phone": c.get("phone"), "slug": c.get("slug")}
    await log_audit("public.me.invoices", request,
                    patient_app_user_id=patient["patient_app_user_id"],
                    payload_summary={"status": status, "count": len(items)})
    return {"items": items, "count": len(items)}

# ----------------------- Payment + Booking -----------------------
@api_router.post("/public/payment/order",
                 dependencies=[Depends(verify_api_key), Depends(rate_limit("booking"))])
async def create_payment_order(payload: CreateOrderRequest, request: Request,
                                patient: dict = Depends(get_current_patient)):
    """Step 1 of booking: create a Razorpay order. Patient app pays with the
    returned order_id, then sends razorpay_signature + payment_id to book-appointment.
    The amount is always the server-side doctor/clinic fee; any client-sent
    amount is ignored."""
    _require_phone_verified(patient)
    if not razorpay_client:
        raise HTTPException(status_code=503, detail="Razorpay not configured on server")
    clinic = await db.clinics.find_one({"clinic_id": payload.clinic_id}, {"_id": 0})
    if not clinic:
        raise HTTPException(status_code=404, detail="Clinic not found")
    if not _clinic_bookable(clinic):
        raise HTTPException(status_code=409, detail="Clinic is not accepting bookings")
    doctor = await db.users.find_one(
        {"user_id": payload.doctor_id, "clinic_id": payload.clinic_id, "role": {"$in": ["admin", "doctor"]}},
        {"_id": 0, "name": 1, "user_id": 1, "consultation_fee": 1, "default_consultation_fee": 1},
    )
    if not doctor:
        raise HTTPException(status_code=404, detail="Doctor not found")
    canonical_dt = _canonical_slot_datetime(payload.date_time)
    await _assert_slot_on_schedule(payload.clinic_id, payload.doctor_id, canonical_dt)
    # Pre-check slot availability (best-effort; final check happens in
    # book-appointment). Prefix match also catches legacy non-canonical
    # stored strings for the same wall-clock minute.
    collision = await db.appointments.find_one({
        "clinic_id": payload.clinic_id,
        "doctor_id": payload.doctor_id,
        "date_time": {"$regex": "^" + re.escape(canonical_dt[:16])},
        "status": "scheduled",
    })
    if collision:
        raise HTTPException(status_code=409, detail="Slot already booked")
    amount = _server_booking_fee(clinic, doctor)
    receipt = f"papp_{uuid.uuid4().hex[:10]}"
    try:
        order = razorpay_client.order.create({
            "amount": int(round(amount * 100)),
            "currency": "INR",
            "receipt": receipt,
            "notes": {
                "patient_app_user_id": patient["patient_app_user_id"],
                "clinic_id": payload.clinic_id,
                "doctor_id": payload.doctor_id,
                "date_time": canonical_dt,
            },
        })
    except Exception as e:
        logger.error(f"Razorpay order create failed: {e}")
        raise HTTPException(status_code=502, detail="Could not create payment order")
    await db.payment_transactions.insert_one({
        "session_id": order["id"],
        "provider": "razorpay_patient_app",
        "patient_app_user_id": patient["patient_app_user_id"],
        "clinic_id": payload.clinic_id,
        "doctor_id": payload.doctor_id,
        "date_time": canonical_dt,
        "amount": amount,
        "currency": "INR",
        "status": "pending",
        "payment_status": "initiated",
        "booking_status": "unclaimed",
        "created_at": datetime.now(timezone.utc).isoformat(),
    })
    await log_audit("public.payment.order", request, patient_app_user_id=patient["patient_app_user_id"],
                    payload_summary={"order_id": order["id"], "amount": amount})
    return {
        "order_id": order["id"],
        "amount": int(round(amount * 100)),  # paise
        "date_time": canonical_dt,
        "currency": "INR",
        "key_id": RAZORPAY_KEY_ID,
        "patient_name": patient["name"],
        "patient_email": patient["email"],
        "patient_phone": patient.get("phone"),
    }

async def _send_clinic_email_async(clinic_id: str, subject: str, body_text: str):
    if not RESEND_API_KEY:
        return
    try:
        # Find first admin/doctor email
        admin = await db.users.find_one(
            {"clinic_id": clinic_id, "role": {"$in": ["admin", "doctor"]}},
            {"_id": 0, "email": 1},
        )
        if not admin or not admin.get("email"):
            return
        await asyncio.to_thread(resend.Emails.send, {
            "from": f"HeDesk <{SENDER_EMAIL}>",
            "to": [admin["email"]],
            "subject": subject,
            "text": body_text,
        })
    except Exception as e:
        logger.warning(f"Resend email failed: {e}")

@api_router.post("/public/book-appointment",
                 dependencies=[Depends(verify_api_key), Depends(rate_limit("booking"))])
async def book_appointment(payload: BookAppointmentRequest, request: Request,
                            patient: dict = Depends(get_current_patient)):
    """Step 2 (pay-first flow): verify Razorpay signature, validate the payload
    against the server-created transaction, atomically claim that transaction
    (replay/concurrent calls cannot create a second booking), then create the
    appointment + a paid invoice for the transaction amount."""
    _require_phone_verified(patient)
    # 1. Verify signature first (cheap, no DB hit)
    if not _verify_razorpay_signature(payload.razorpay_order_id, payload.razorpay_payment_id,
                                       payload.razorpay_signature):
        await log_audit("public.book", request, status="invalid_signature",
                        patient_app_user_id=patient["patient_app_user_id"],
                        payload_summary={"order_id": payload.razorpay_order_id})
        raise HTTPException(status_code=400, detail="Invalid payment signature")

    # 2. Lookup the payment txn we created earlier; the booking payload must
    #    match it exactly (clinic/doctor/date/amount cannot be swapped after
    #    paying for something cheaper or different).
    txn = await db.payment_transactions.find_one({"session_id": payload.razorpay_order_id}, {"_id": 0})
    if not txn or txn.get("provider") != "razorpay_patient_app":
        raise HTTPException(status_code=404, detail="Payment order not found")
    if txn.get("patient_app_user_id") != patient["patient_app_user_id"]:
        raise HTTPException(status_code=403, detail="Order does not belong to this user")
    # Idempotent re-call: a completed booking returns the same appointment.
    if txn.get("appointment_id"):
        existing_apt = await db.appointments.find_one(
            {"appointment_id": txn["appointment_id"]}, {"_id": 0, "share_token": 0}
        )
        if existing_apt:
            return {"ok": True, "appointment": _strip_share_tokens([existing_apt])[0],
                    "already_booked": True}
    if txn.get("booking_status") in ("booked", "slot_lost") or txn.get("status") == "slot_lost":
        raise HTTPException(status_code=409, detail="Payment already consumed")
    if txn.get("payment_id") and txn["payment_id"] != payload.razorpay_payment_id:
        raise HTTPException(status_code=409, detail="Payment does not match this order")
    txn_amount = round(float(txn.get("amount") or 0), 2)
    if txn_amount <= 0:
        raise HTTPException(status_code=409, detail="Payment order has no valid amount")
    canonical_dt = txn.get("date_time")
    if payload.date_time != canonical_dt:
        # Allow equivalent ISO spellings of the same slot, nothing else.
        if _canonical_slot_datetime(payload.date_time) != canonical_dt:
            raise HTTPException(status_code=400,
                                detail="Booking details do not match the payment order")
    if (payload.clinic_id != txn.get("clinic_id")
            or payload.doctor_id != txn.get("doctor_id")
            or (payload.amount is not None
                and int(round(payload.amount * 100)) != int(round(txn_amount * 100)))):
        await log_audit("public.book", request, status="payload_txn_mismatch",
                        patient_app_user_id=patient["patient_app_user_id"],
                        payload_summary={"order_id": payload.razorpay_order_id})
        raise HTTPException(status_code=400,
                            detail="Booking details do not match the payment order")

    # 3. Validate the clinic+doctor still exist & clinic is bookable
    clinic = await db.clinics.find_one({"clinic_id": payload.clinic_id}, {"_id": 0})
    if not clinic:
        raise HTTPException(status_code=404, detail="Clinic not found")
    if not _clinic_bookable(clinic):
        raise HTTPException(status_code=409, detail="Clinic is not accepting bookings")
    doctor = await db.users.find_one(
        {"user_id": payload.doctor_id, "clinic_id": payload.clinic_id,
         "role": {"$in": ["admin", "doctor"]}},
        {"_id": 0, "user_id": 1, "name": 1},
    )
    if not doctor:
        raise HTTPException(status_code=404, detail="Doctor not found")

    # 4. Atomically claim the transaction BEFORE creating anything. Only the
    #    caller that flips booking_status to "claimed" proceeds; concurrent
    #    replays get 409. A claim abandoned for >10 minutes may be retried.
    claim_id = f"claim_{uuid.uuid4().hex[:12]}"
    claim_cutoff = datetime.now(timezone.utc) - timedelta(minutes=10)
    claimed = await db.payment_transactions.find_one_and_update(
        {
            "session_id": payload.razorpay_order_id,
            "provider": "razorpay_patient_app",
            "patient_app_user_id": patient["patient_app_user_id"],
            "clinic_id": payload.clinic_id,
            "doctor_id": payload.doctor_id,
            "date_time": canonical_dt,
            "$and": [
                {"$or": [{"appointment_id": {"$exists": False}},
                         {"appointment_id": None}]},
                {"$or": [
                    {"booking_status": {"$nin": ["claimed", "booked", "slot_lost"]}},
                    {"booking_status": "claimed",
                     "booking_claimed_at": {"$lt": claim_cutoff}},
                ]},
            ],
        },
        {"$set": {
            "booking_status": "claimed",
            "booking_claim_id": claim_id,
            "booking_claimed_at": datetime.now(timezone.utc),
            "payment_id": payload.razorpay_payment_id,
        }},
        projection={"_id": 0},
        return_document=ReturnDocument.AFTER,
    )
    if not claimed:
        raise HTTPException(status_code=409,
                            detail="Booking already in progress or payment already consumed")

    # 5. Slot guard (after claim; a lost slot marks the txn refund-due).
    #    NOTE: fully closing the two-different-orders/same-slot race also
    #    needs a unique partial index on appointments in server.py.
    collision = await db.appointments.find_one({
        "clinic_id": payload.clinic_id,
        "doctor_id": payload.doctor_id,
        "date_time": {"$regex": "^" + re.escape(canonical_dt[:16])},
        "status": "scheduled",
    })
    if collision:
        await db.payment_transactions.update_one(
            {"session_id": payload.razorpay_order_id, "booking_claim_id": claim_id},
            {"$set": {"status": "slot_lost", "payment_status": "refund_due",
                      "booking_status": "slot_lost"}},
        )
        await log_audit("public.book", request, status="slot_lost",
                        patient_app_user_id=patient["patient_app_user_id"])
        raise HTTPException(status_code=409, detail="Slot was taken — refund will be processed")

    # 6. Find or create a clinic-side patient record by phone match. The
    #    phone is OTP-verified at this point, so linking is safe.
    last10 = _phone_last10(patient.get("phone"))
    clinic_patient = None
    if last10:
        clinic_patient = await db.patients.find_one(
            {"clinic_id": payload.clinic_id, "phone": {"$regex": re.escape(last10) + "$"}},
            {"_id": 0},
        )
    if clinic_patient and not clinic_patient.get("patient_app_user_id"):
        await db.patients.update_one(
            {"patient_id": clinic_patient["patient_id"], "clinic_id": payload.clinic_id},
            {"$set": {"patient_app_user_id": patient["patient_app_user_id"]}},
        )
        clinic_patient["patient_app_user_id"] = patient["patient_app_user_id"]
    if not clinic_patient:
        new_pat_id = f"pat_{uuid.uuid4().hex[:12]}"
        clinic_patient = {
            "patient_id": new_pat_id,
            "clinic_id": payload.clinic_id,
            "name": patient["name"],
            "phone": patient.get("phone", ""),
            "age": patient.get("age"),
            "gender": patient.get("gender") or "",
            "address": "",
            "blood_group": "",
            "source": "patient_app",
            "patient_app_user_id": patient["patient_app_user_id"],
            "created_at": datetime.now(timezone.utc).isoformat(),
        }
        await db.patients.insert_one(clinic_patient)

    # 7. Create appointment + paid invoice (amount from the transaction)
    appointment_id = f"apt_{uuid.uuid4().hex[:12]}"
    now_iso = datetime.now(timezone.utc).isoformat()
    apt_doc = {
        "appointment_id": appointment_id,
        "clinic_id": payload.clinic_id,
        "patient_id": clinic_patient["patient_id"],
        "patient_name": clinic_patient["name"],
        "patient_phone": clinic_patient.get("phone", ""),
        "doctor_id": payload.doctor_id,
        "doctor_name": doctor["name"],
        "date_time": canonical_dt,
        "duration_minutes": 30,
        "reason": (payload.reason or "")[:200],
        "status": "scheduled",
        "type": "scheduled",
        "source": "patient_app",
        "patient_app_user_id": patient["patient_app_user_id"],
        "payment_order_id": payload.razorpay_order_id,
        "payment_id": payload.razorpay_payment_id,
        "created_at": now_iso,
    }
    await db.appointments.insert_one(apt_doc)

    invoice_id = f"inv_{uuid.uuid4().hex[:12]}"
    inv_doc = {
        "invoice_id": invoice_id,
        "visit_id": None,
        "patient_id": clinic_patient["patient_id"],
        "patient_name": clinic_patient["name"],
        "clinic_id": payload.clinic_id,
        "amount": txn_amount,
        "status": "paid",
        "paid_at": now_iso,
        "payment_method": "upi",  # Razorpay default; refined below if available
        "payment_order_id": payload.razorpay_order_id,
        "payment_id": payload.razorpay_payment_id,
        "share_token": secrets.token_urlsafe(16),
        "source": "patient_app",
        "appointment_id": appointment_id,
        "created_at": now_iso,
    }
    await db.invoices.insert_one(inv_doc)

    # 8. Mark txn complete + link the appointment (only our claim may do so)
    await db.payment_transactions.update_one(
        {"session_id": payload.razorpay_order_id, "booking_claim_id": claim_id},
        {"$set": {
            "status": "complete",
            "payment_status": "paid",
            "booking_status": "booked",
            "appointment_id": appointment_id,
            "invoice_id": invoice_id,
            "completed_at": now_iso,
        }},
    )

    # 9. Notifications (fire & forget)
    try:
        dt_label = canonical_dt[:16].replace("T", " ")
        body = (f"New appointment booked via patient app\n\n"
                f"Patient: {clinic_patient['name']} ({clinic_patient.get('phone','')})\n"
                f"Doctor: {doctor['name']}\n"
                f"When: {dt_label}\n"
                f"Reason: {payload.reason or 'Consultation'}\n"
                f"Amount paid: INR {txn_amount}\n"
                f"Appointment ID: {appointment_id}")
        asyncio.create_task(_send_clinic_email_async(
            payload.clinic_id,
            f"New booking · {clinic_patient['name']} · {dt_label}",
            body,
        ))
    except Exception as e:
        logger.warning(f"Notification dispatch failed: {e}")

    await log_audit("public.book", request, patient_app_user_id=patient["patient_app_user_id"],
                    payload_summary={
                        "appointment_id": appointment_id,
                        "invoice_id": invoice_id,
                        "amount": txn_amount,
                    })

    apt_doc.pop("_id", None)
    inv_doc.pop("_id", None)
    return {
        "ok": True,
        "appointment": apt_doc,
        "invoice": {
            "invoice_id": inv_doc["invoice_id"],
            "amount": inv_doc["amount"],
            "status": inv_doc["status"],
        },
        "clinic": {"name": clinic.get("name"), "phone": clinic.get("phone"), "address": clinic.get("address")},
    }

@api_router.post("/public/payment-success",
                 dependencies=[Depends(verify_api_key), Depends(rate_limit("booking"))])
async def payment_success(payload: PaymentSuccessRequest, request: Request,
                           patient: dict = Depends(get_current_patient)):
    """Lightweight signature-verify endpoint. The patient app calls this from its
    Razorpay success handler to confirm the signature is valid BEFORE calling
    book-appointment. Helps clients fail fast on tampered responses."""
    txn = await db.payment_transactions.find_one(
        {"session_id": payload.razorpay_order_id, "provider": "razorpay_patient_app",
         "patient_app_user_id": patient["patient_app_user_id"]},
        {"_id": 0, "session_id": 1},
    )
    if not txn:
        raise HTTPException(status_code=404, detail="Payment order not found")
    valid = _verify_razorpay_signature(payload.razorpay_order_id, payload.razorpay_payment_id,
                                        payload.razorpay_signature)
    await log_audit("public.payment.success.verify", request,
                    patient_app_user_id=patient["patient_app_user_id"],
                    status="ok" if valid else "invalid_signature",
                    payload_summary={"order_id": payload.razorpay_order_id, "valid": valid})
    if not valid:
        raise HTTPException(status_code=400, detail="Invalid payment signature")
    return {"ok": True, "verified": True}
