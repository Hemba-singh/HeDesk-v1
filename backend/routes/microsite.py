"""Auto-generated from server.py refactor — DO NOT manually copy code from server_old.py."""
from core import *
from datetime import datetime, timezone, timedelta
from fastapi import HTTPException, Depends, Request, Response, UploadFile, File, Query
from fastapi.responses import StreamingResponse, Response as FastResponse
import os, uuid, io, csv, re, hmac, hashlib, secrets, asyncio, jwt, bcrypt, requests, resend, razorpay
import threading
from collections import defaultdict, deque
from typing import Optional, List
from pydantic import BaseModel

# ----------------------- Public Microsite -----------------------
def _public_clinic_view(clinic: dict) -> dict:
    """Strip internal fields and return only public-safe clinic data."""
    return {
        "slug": clinic.get("slug"),
        "name": clinic.get("name"),
        "tagline": clinic.get("tagline", ""),
        "address": clinic.get("address", ""),
        "phone": clinic.get("phone", ""),
        "primary_color": clinic.get("primary_color") or "#2563EB",
        "logo_file_id": clinic.get("logo_file_id"),
        "banner_file_id": clinic.get("banner_file_id"),
        "status": clinic.get("status", "open"),
        "status_message": clinic.get("status_message", ""),
        "status_until": clinic.get("status_until"),
    }

async def _get_clinic_by_slug(slug: str) -> dict:
    slug = (slug or "").strip().lower()
    clinic = await db.clinics.find_one({"slug": slug}, {"_id": 0})
    if not clinic:
        raise HTTPException(status_code=404, detail="Clinic not found")
    return clinic

# ----------------------- Abuse controls -----------------------
# In-memory sliding-window buckets (same approach as public_api). Booking is
# unauthenticated and can trigger an SMS, so it is limited per IP, per phone
# and per clinic; read endpoints get a looser per-IP cap.
_MS_BUCKETS: dict = defaultdict(deque)
_MS_LOCK = threading.Lock()

def _ms_client_ip(request: Optional[Request]) -> str:
    if request is None:
        return "unknown"
    return client_ip(request)

def _ms_rate_limit(key: str, max_req: int, window_seconds: int):
    now = datetime.now(timezone.utc).timestamp()
    cutoff = now - window_seconds
    with _MS_LOCK:
        bucket = _MS_BUCKETS[key]
        while bucket and bucket[0] < cutoff:
            bucket.popleft()
        if len(bucket) >= max_req:
            retry = int(window_seconds - (now - bucket[0]) + 1)
            raise HTTPException(
                status_code=429,
                detail="Too many requests. Please try again later.",
                headers={"Retry-After": str(retry)},
            )
        bucket.append(now)

def _ms_clinic_bookable(clinic: dict) -> bool:
    if clinic.get("suspended"):
        return False
    return not clinic.get("status") or clinic["status"] == "open"

def _ms_canonical_slot_datetime(raw: str) -> str:
    """Normalise to clinic wall-time 'YYYY-MM-DDTHH:MM:SS' (Asia/Kolkata) so
    equivalent ISO spellings cannot dodge the slot-collision check, and
    reject past / far-future bookings. Naive values are clinic wall time."""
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

async def _ms_assert_slot_on_schedule(clinic_id: str, doctor_id: str, canonical_dt: str):
    """Only allow times on the doctor's published slot grid (not on leave,
    inside weekly hours, aligned to slot duration) — as advertised by the
    slots endpoint."""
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

@api_router.get("/public/clinic/{slug}")
async def public_clinic_profile(slug: str, request: Request):
    _ms_rate_limit(f"read:{_ms_client_ip(request)}", 120, 60)
    clinic = await _get_clinic_by_slug(slug)
    return _public_clinic_view(clinic)

@api_router.get("/public/clinic/{slug}/doctors")
async def public_clinic_doctors(slug: str, request: Request):
    _ms_rate_limit(f"read:{_ms_client_ip(request)}", 120, 60)
    clinic = await _get_clinic_by_slug(slug)
    docs = await db.users.find(
        {"clinic_id": clinic["clinic_id"], "role": {"$in": ["admin", "doctor"]}},
        {"_id": 0, "user_id": 1, "name": 1, "role": 1},
    ).sort("name", 1).to_list(100)
    return docs

@api_router.get("/public/clinic/{slug}/slots")
async def public_clinic_slots(slug: str, request: Request, doctor_id: str = Query(...), date: str = Query(..., description="YYYY-MM-DD")):
    _ms_rate_limit(f"read:{_ms_client_ip(request)}", 120, 60)
    clinic = await _get_clinic_by_slug(slug)
    if not _ms_clinic_bookable(clinic):
        return {"date": date, "doctor_id": doctor_id, "on_leave": True, "slots": [],
                "closed": True, "status": clinic.get("status") or "closed",
                "status_message": clinic.get("status_message", "")}
    # Verify doctor belongs to clinic
    doc_user = await db.users.find_one(
        {"user_id": doctor_id, "clinic_id": clinic["clinic_id"]},
        {"_id": 0, "user_id": 1, "name": 1},
    )
    if not doc_user:
        raise HTTPException(status_code=404, detail="Doctor not found")
    try:
        target = datetime.strptime(date, "%Y-%m-%d").date()
    except ValueError:
        raise HTTPException(status_code=400, detail="date must be YYYY-MM-DD")
    sched = await db.doctor_schedules.find_one(
        {"clinic_id": clinic["clinic_id"], "doctor_id": doctor_id}, {"_id": 0}
    ) or _default_schedule(clinic["clinic_id"], doctor_id)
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
        "clinic_id": clinic["clinic_id"],
        "doctor_id": doctor_id,
        "date_time": {"$gte": day_start, "$lte": day_end},
        "status": "scheduled",
        "type": {"$ne": "walk_in"},
    }, {"_id": 0, "date_time": 1}).to_list(500)
    booked_times = {a["date_time"][11:16] for a in appts}
    slots = [{"time": c, "available": c not in booked_times} for c in candidates]
    return {"date": date, "doctor_id": doctor_id, "slot_duration_minutes": slot_dur, "on_leave": False, "slots": slots}

@api_router.post("/public/clinic/{slug}/book")
async def public_clinic_book(slug: str, payload: PublicBookingRequest, request: Request):
    # Rate limits first (IP, then phone/clinic once known) — this endpoint is
    # unauthenticated and can trigger an SMS to the supplied number.
    _ms_rate_limit(f"book-ip:{_ms_client_ip(request)}", 10, 3600)
    clinic = await _get_clinic_by_slug(slug)
    if not _ms_clinic_bookable(clinic):
        raise HTTPException(status_code=409, detail="Online booking is paused for this clinic.")
    _ms_rate_limit(f"book-clinic:{clinic['clinic_id']}", 60, 3600)
    # Validate doctor
    doctor = await db.users.find_one(
        {"user_id": payload.doctor_id, "clinic_id": clinic["clinic_id"]},
        {"_id": 0, "user_id": 1, "name": 1, "role": 1},
    )
    if not doctor or doctor.get("role") not in ("admin", "doctor"):
        raise HTTPException(status_code=404, detail="Doctor not found")
    # Normalize phone: exactly 10 digits after an optional +91/91/0 prefix
    phone_digits = "".join(ch for ch in payload.phone if ch.isdigit())
    if len(phone_digits) == 12 and phone_digits.startswith("91"):
        phone_digits = phone_digits[2:]
    elif len(phone_digits) == 11 and phone_digits.startswith("0"):
        phone_digits = phone_digits[1:]
    if len(phone_digits) != 10:
        raise HTTPException(status_code=400, detail="Valid phone number required")
    phone_canon = "+91" + phone_digits
    _ms_rate_limit(f"book-phone:{phone_digits}", 3, 3600)
    submitted_name = (payload.patient_name or "").strip()[:80]
    if not submitted_name:
        raise HTTPException(status_code=400, detail="Patient name required")
    # Schedule + collision validation BEFORE creating any patient record, so
    # probing/taken slots cannot litter the clinic's patient list.
    canonical_dt = _ms_canonical_slot_datetime(payload.date_time)
    slot_dur = await _ms_assert_slot_on_schedule(
        clinic["clinic_id"], payload.doctor_id, canonical_dt)
    existing = await db.appointments.find_one({
        "clinic_id": clinic["clinic_id"],
        "doctor_id": payload.doctor_id,
        # Prefix match also catches legacy non-canonical stored strings.
        "date_time": {"$regex": "^" + re.escape(canonical_dt[:16])},
        "status": "scheduled",
    })
    if existing:
        raise HTTPException(status_code=409, detail="This slot is no longer available")
    # Find or create patient. An existing record's name is kept internally
    # for the clinic but is never echoed back to the unauthenticated caller.
    patient = await db.patients.find_one(
        {"clinic_id": clinic["clinic_id"], "phone": {"$regex": re.escape(phone_digits) + "$"}},
        {"_id": 0},
    )
    if not patient:
        patient_id = f"pat_{uuid.uuid4().hex[:12]}"
        patient_doc = {
            "patient_id": patient_id,
            "clinic_id": clinic["clinic_id"],
            "name": submitted_name,
            "phone": phone_canon,
            "age": payload.age,
            "gender": payload.gender or "",
            "address": "",
            "blood_group": "",
            "source": "microsite",
            "created_at": datetime.now(timezone.utc).isoformat(),
        }
        await db.patients.insert_one(patient_doc)
        patient = patient_doc
    appointment_id = f"apt_{uuid.uuid4().hex[:12]}"
    apt = {
        "appointment_id": appointment_id,
        "clinic_id": clinic["clinic_id"],
        "patient_id": patient["patient_id"],
        "patient_name": patient["name"],
        "patient_phone": patient["phone"],
        "doctor_id": payload.doctor_id,
        "doctor_name": doctor["name"],
        "date_time": canonical_dt,
        "duration_minutes": slot_dur,
        "reason": (payload.reason or "")[:200],
        "status": "scheduled",
        "type": "scheduled",
        "source": "microsite",
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    await db.appointments.insert_one(apt)

    # Booking confirmation SMS (best-effort, never blocks). Uses only the
    # name the caller submitted — never an existing patient's stored name,
    # which would leak identity to whoever supplied the phone number.
    sms_sent = False
    if MSG91_AUTH_KEY and MSG91_TEMPLATE_ID:
        mobile = _format_msg91_mobile(phone_canon)
        if len(mobile) == 12:
            try:
                dt_label = canonical_dt[:16].replace("T", " ")
                result = _send_msg91_sms_sync(mobile, {
                    "patient_name": submitted_name[:30],
                    "doctor": doctor["name"][:30],
                    "date_time": dt_label,
                    "clinic_name": clinic.get("name", "Clinic")[:30],
                })
                sms_sent = bool(isinstance(result, dict) and result.get("ok"))
            except Exception:
                sms_sent = False

    # Minimal confirmation only: no patient name/phone/patient_id echo, and
    # nothing that reveals whether this phone already existed at the clinic.
    return {
        "ok": True,
        "appointment": {
            "appointment_id": appointment_id,
            "doctor_name": doctor["name"],
            "date_time": canonical_dt,
            "status": "scheduled",
        },
        "clinic": {"name": clinic.get("name"), "slug": clinic.get("slug")},
        "sms_sent": sms_sent,
    }

