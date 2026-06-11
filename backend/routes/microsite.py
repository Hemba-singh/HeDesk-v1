"""Auto-generated from server.py refactor — DO NOT manually copy code from server_old.py."""
from core import *
from datetime import datetime, timezone, timedelta
from fastapi import HTTPException, Depends, Request, Response, UploadFile, File, Query
from fastapi.responses import StreamingResponse, Response as FastResponse
import os, uuid, io, csv, re, hmac, hashlib, secrets, asyncio, jwt, bcrypt, requests, resend, razorpay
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

@api_router.get("/public/clinic/{slug}")
async def public_clinic_profile(slug: str):
    clinic = await _get_clinic_by_slug(slug)
    return _public_clinic_view(clinic)

@api_router.get("/public/clinic/{slug}/doctors")
async def public_clinic_doctors(slug: str):
    clinic = await _get_clinic_by_slug(slug)
    docs = await db.users.find(
        {"clinic_id": clinic["clinic_id"], "role": {"$in": ["admin", "doctor"]}},
        {"_id": 0, "user_id": 1, "name": 1, "role": 1},
    ).sort("name", 1).to_list(100)
    return docs

@api_router.get("/public/clinic/{slug}/slots")
async def public_clinic_slots(slug: str, doctor_id: str = Query(...), date: str = Query(..., description="YYYY-MM-DD")):
    clinic = await _get_clinic_by_slug(slug)
    if clinic.get("status") and clinic["status"] != "open":
        return {"date": date, "doctor_id": doctor_id, "on_leave": True, "slots": [],
                "closed": True, "status": clinic["status"], "status_message": clinic.get("status_message", "")}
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
async def public_clinic_book(slug: str, payload: PublicBookingRequest):
    clinic = await _get_clinic_by_slug(slug)
    if clinic.get("status") and clinic["status"] != "open":
        raise HTTPException(status_code=409, detail=f"Clinic is currently {clinic['status']}. Online booking is paused.")
    # Validate doctor
    doctor = await db.users.find_one(
        {"user_id": payload.doctor_id, "clinic_id": clinic["clinic_id"]},
        {"_id": 0, "user_id": 1, "name": 1, "role": 1},
    )
    if not doctor or doctor.get("role") not in ("admin", "doctor"):
        raise HTTPException(status_code=404, detail="Doctor not found")
    # Normalize phone
    phone_digits = "".join(ch for ch in payload.phone if ch.isdigit())
    if len(phone_digits) < 10:
        raise HTTPException(status_code=400, detail="Valid phone number required")
    phone_canon = "+91" + phone_digits[-10:]
    # Find or create patient
    patient = await db.patients.find_one(
        {"clinic_id": clinic["clinic_id"], "phone": {"$regex": phone_digits[-10:] + "$"}},
        {"_id": 0},
    )
    if not patient:
        patient_id = f"pat_{uuid.uuid4().hex[:12]}"
        patient_doc = {
            "patient_id": patient_id,
            "clinic_id": clinic["clinic_id"],
            "name": payload.patient_name.strip()[:80],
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
    # Collision check
    existing = await db.appointments.find_one({
        "clinic_id": clinic["clinic_id"],
        "doctor_id": payload.doctor_id,
        "date_time": payload.date_time,
        "status": "scheduled",
    })
    if existing:
        raise HTTPException(status_code=409, detail="This slot is no longer available")
    appointment_id = f"apt_{uuid.uuid4().hex[:12]}"
    apt = {
        "appointment_id": appointment_id,
        "clinic_id": clinic["clinic_id"],
        "patient_id": patient["patient_id"],
        "patient_name": patient["name"],
        "patient_phone": patient["phone"],
        "doctor_id": payload.doctor_id,
        "doctor_name": doctor["name"],
        "date_time": payload.date_time,
        "duration_minutes": 30,
        "reason": (payload.reason or "")[:200],
        "status": "scheduled",
        "type": "scheduled",
        "source": "microsite",
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    await db.appointments.insert_one(apt)

    # Booking confirmation SMS (best-effort, never blocks)
    sms_sent = False
    sms_error = None
    if MSG91_AUTH_KEY and MSG91_TEMPLATE_ID:
        mobile = _format_msg91_mobile(phone_canon)
        if len(mobile) == 12:
            try:
                dt_label = payload.date_time[:16].replace("T", " ")
                _send_msg91_sms_sync(mobile, {
                    "patient_name": patient["name"][:30],
                    "doctor": doctor["name"][:30],
                    "date_time": dt_label,
                    "clinic_name": clinic.get("name", "Clinic")[:30],
                })
                sms_sent = True
            except Exception as e:
                sms_error = str(e)[:100]

    apt.pop("_id", None)
    return {
        "ok": True,
        "appointment": apt,
        "patient_created": patient.get("source") == "microsite" and not existing,
        "sms_sent": sms_sent,
        "sms_error": sms_error,
    }

