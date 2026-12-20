"""Auto-generated from server.py refactor — DO NOT manually copy code from server_old.py."""
from core import *
from datetime import datetime, timezone, timedelta
from fastapi import HTTPException, Depends, Request, Response, UploadFile, File, Query
from fastapi.responses import StreamingResponse, Response as FastResponse
import os, uuid, io, csv, re, hmac, hashlib, secrets, asyncio, jwt, bcrypt, requests, resend, razorpay
from typing import Optional, List
from pydantic import BaseModel

# ----------------------- Team Management (Admin/Doctor) -----------------------
@api_router.get("/team/members")
async def list_team_members(user: dict = Depends(require_admin_or_doctor)):
    members = await db.users.find(
        {"clinic_id": user["clinic_id"]},
        {"_id": 0, "password_hash": 0},
    ).sort("created_at", 1).to_list(500)
    return members

@api_router.post("/team/members")
async def add_team_member(payload: TeamMemberCreate, user: dict = Depends(require_admin_or_doctor)):
    email = payload.email.lower().strip()
    existing = await db.users.find_one({"email": email})
    if existing:
        raise HTTPException(status_code=400, detail="A user with this email already exists")
    if len(payload.password) < 6:
        raise HTTPException(status_code=400, detail="Password must be at least 6 characters")
    # doctor_accounts limit: None = unlimited, int = max doctor seats on the plan
    ent = await get_clinic_entitlements(user["clinic_id"])
    limit = ent["features"].get("doctor_accounts")
    if isinstance(limit, int) and payload.role == "doctor":
        doctor_count = await db.users.count_documents({"clinic_id": user["clinic_id"], "role": "doctor"})
        if doctor_count >= limit:
            raise HTTPException(
                status_code=402,
                detail=f"Your plan includes {limit} doctor account{'s' if limit != 1 else ''}. "
                       "Upgrade to Pro for unlimited doctors.",
            )
    new_user_id = f"user_{uuid.uuid4().hex[:12]}"
    await db.users.insert_one({
        "user_id": new_user_id,
        "email": email,
        "password_hash": hash_password(payload.password),
        "name": payload.name,
        "role": payload.role,
        "account_type": ent.get("account_type") or "clinic",
        "clinic_id": user["clinic_id"],
        "provider": "email",
        "tour_seen": False,
        "created_at": datetime.now(timezone.utc).isoformat(),
    })
    member = await db.users.find_one({"user_id": new_user_id}, {"_id": 0, "password_hash": 0})
    return member


@api_router.put("/team/members/{member_user_id}")
async def update_team_member(member_user_id: str, payload: TeamMemberUpdate, user: dict = Depends(require_admin_or_doctor)):
    target = await db.users.find_one({"user_id": member_user_id, "clinic_id": user["clinic_id"]}, {"_id": 0})
    if not target:
        raise HTTPException(status_code=404, detail="Team member not found")
    if target.get("role") == "super_admin":
        raise HTTPException(status_code=403, detail="Cannot modify super admin")
    updates = {k: v for k, v in payload.model_dump().items() if v is not None}
    if not updates:
        raise HTTPException(status_code=400, detail="No fields to update")
    await db.users.update_one({"user_id": member_user_id}, {"$set": updates})
    member = await db.users.find_one({"user_id": member_user_id}, {"_id": 0, "password_hash": 0})
    return member

@api_router.delete("/team/members/{member_user_id}")
async def remove_team_member(member_user_id: str, user: dict = Depends(require_admin_or_doctor)):
    if member_user_id == user["user_id"]:
        raise HTTPException(status_code=400, detail="You cannot remove yourself")
    target = await db.users.find_one({"user_id": member_user_id, "clinic_id": user["clinic_id"]}, {"_id": 0})
    if not target:
        raise HTTPException(status_code=404, detail="Team member not found")
    if target.get("role") == "super_admin":
        raise HTTPException(status_code=403, detail="Cannot remove super admin")
    await db.users.delete_one({"user_id": member_user_id, "clinic_id": user["clinic_id"]})
    return {"ok": True}


# ----------------------- Clinic Settings -----------------------
@api_router.get("/clinic/settings")
async def get_clinic_settings(user: dict = Depends(get_current_user)):
    if user["clinic_id"] == "super":
        raise HTTPException(status_code=400, detail="Super admin has no clinic")
    clinic = await db.clinics.find_one({"clinic_id": user["clinic_id"]}, {"_id": 0})
    if not clinic:
        raise HTTPException(status_code=404, detail="Clinic not found")
    # Backfill slug for legacy clinics
    if not clinic.get("slug"):
        clinic["slug"] = await _ensure_clinic_slug(clinic)
    plan = await get_clinic_plan(user["clinic_id"])
    return {**clinic, "current_plan": plan}

@api_router.put("/clinic/slug")
async def update_clinic_slug(payload: ClinicSlugUpdate, user: dict = Depends(require_admin_or_doctor)):
    if user["clinic_id"] == "super":
        raise HTTPException(status_code=400, detail="Super admin has no clinic")
    desired = _slugify(payload.slug)
    if len(desired) < 3:
        raise HTTPException(status_code=400, detail="Slug must be at least 3 characters (a-z, 0-9, -)")
    # Check uniqueness excluding self
    existing = await db.clinics.find_one({"slug": desired, "clinic_id": {"$ne": user["clinic_id"]}}, {"_id": 0, "clinic_id": 1})
    if existing:
        raise HTTPException(status_code=409, detail="This slug is already taken")
    await db.clinics.update_one({"clinic_id": user["clinic_id"]}, {"$set": {"slug": desired}})
    return {"slug": desired}

@api_router.put("/clinic/settings")
async def update_clinic_settings(payload: ClinicSettingsUpdate, user: dict = Depends(require_admin_or_doctor)):
    if user["clinic_id"] == "super":
        raise HTTPException(status_code=400, detail="Super admin has no clinic")
    updates = {k: v for k, v in payload.model_dump().items() if v is not None}
    if not updates:
        raise HTTPException(status_code=400, detail="No fields to update")
    await db.clinics.update_one({"clinic_id": user["clinic_id"]}, {"$set": updates})
    clinic = await db.clinics.find_one({"clinic_id": user["clinic_id"]}, {"_id": 0})
    return clinic

@api_router.post("/clinic/logo")
async def upload_clinic_logo(file: UploadFile = File(...), user: dict = Depends(require_admin_or_doctor)):
    if user["clinic_id"] == "super":
        raise HTTPException(status_code=400, detail="Super admin has no clinic")
    ext = file.filename.split(".")[-1].lower() if "." in file.filename else "png"
    if ext not in ("png", "jpg", "jpeg", "webp", "svg"):
        raise HTTPException(status_code=400, detail="Logo must be png/jpg/webp/svg")
    file_id = uuid.uuid4().hex
    path = f"{APP_NAME}/logos/{user['clinic_id']}/{file_id}.{ext}"
    data = await file.read()
    if len(data) > 5 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="Logo too large (max 5MB)")
    content_type = file.content_type or "image/png"
    result = put_object(path, data, content_type)
    await db.files.insert_one({
        "file_id": file_id,
        "clinic_id": user["clinic_id"],
        "storage_path": result["path"],
        "original_filename": file.filename,
        "content_type": content_type,
        "size": result.get("size", len(data)),
        "is_deleted": False,
        "created_at": datetime.now(timezone.utc).isoformat(),
    })
    await db.clinics.update_one(
        {"clinic_id": user["clinic_id"]},
        {"$set": {"logo_file_id": file_id}},
    )
    return {"file_id": file_id}

@api_router.post("/clinic/banner")
async def upload_clinic_banner(file: UploadFile = File(...), user: dict = Depends(require_admin_or_doctor)):
    if user["clinic_id"] == "super":
        raise HTTPException(status_code=400, detail="Super admin has no clinic")
    ext = file.filename.split(".")[-1].lower() if "." in file.filename else "png"
    if ext not in ("png", "jpg", "jpeg", "webp"):
        raise HTTPException(status_code=400, detail="Banner must be png/jpg/webp")
    file_id = uuid.uuid4().hex
    path = f"{APP_NAME}/banners/{user['clinic_id']}/{file_id}.{ext}"
    data = await file.read()
    if len(data) > 10 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="Banner too large (max 10MB)")
    content_type = file.content_type or "image/png"
    result = put_object(path, data, content_type)
    await db.files.insert_one({
        "file_id": file_id,
        "clinic_id": user["clinic_id"],
        "storage_path": result["path"],
        "original_filename": file.filename,
        "content_type": content_type,
        "size": result.get("size", len(data)),
        "is_deleted": False,
        "created_at": datetime.now(timezone.utc).isoformat(),
    })
    await db.clinics.update_one(
        {"clinic_id": user["clinic_id"]},
        {"$set": {"banner_file_id": file_id}},
    )
    return {"file_id": file_id}


# ----------------------- Clinic Status -----------------------
@api_router.put("/clinic/status")
async def update_clinic_status(payload: ClinicStatusUpdate, user: dict = Depends(require_admin_or_doctor)):
    if user["clinic_id"] == "super":
        raise HTTPException(status_code=400, detail="Super admin has no clinic")
    update = {
        "status": payload.status,
        "status_message": payload.status_message or "",
        "status_until": payload.status_until or None,
        "status_changed_at": datetime.now(timezone.utc).isoformat(),
    }
    await db.clinics.update_one({"clinic_id": user["clinic_id"]}, {"$set": update})

    notified = 0
    failed = 0
    affected_count = 0
    if payload.notify_patients and payload.status != "open":
        # Find scheduled appointments in the closure window (today → status_until, or next 7 days)
        start = datetime.now(timezone.utc).strftime("%Y-%m-%dT00:00:00")
        if payload.status_until:
            end = f"{payload.status_until}T23:59:59"
        else:
            end = (datetime.now(timezone.utc) + timedelta(days=7)).strftime("%Y-%m-%dT23:59:59")
        affected = await db.appointments.find({
            "clinic_id": user["clinic_id"],
            "status": "scheduled",
            "date_time": {"$gte": start, "$lte": end},
        }, {"_id": 0}).to_list(1000)
        affected_count = len(affected)

        clinic = await db.clinics.find_one({"clinic_id": user["clinic_id"]}, {"_id": 0}) or {}
        if not (MSG91_AUTH_KEY and MSG91_TEMPLATE_ID):
            clinic = await db.clinics.find_one({"clinic_id": user["clinic_id"]}, {"_id": 0})
            return {"ok": True, "status": payload.status, "clinic": clinic, "affected_count": affected_count,
                    "notified": 0, "failed": 0,
                    "warning": "MSG91 not configured — affected patients NOT notified. Configure MSG91_AUTH_KEY/TEMPLATE_ID in backend .env."}

        for apt in affected:
            mobile = _format_msg91_mobile(apt.get("patient_phone", ""))
            if len(mobile) != 12:
                failed += 1
                continue
            short_msg = payload.status_message or f"Clinic {payload.status} until {payload.status_until or 'further notice'}"
            try:
                _send_msg91_sms_sync(mobile, {
                    "patient_name": apt.get("patient_name", "Patient")[:30],
                    "clinic_name": clinic.get("name", "Clinic")[:30],
                    "message": short_msg[:120],
                })
                notified += 1
            except Exception:
                failed += 1

    clinic = await db.clinics.find_one({"clinic_id": user["clinic_id"]}, {"_id": 0})
    return {"ok": True, "status": payload.status, "clinic": clinic,
            "affected_count": affected_count, "notified": notified, "failed": failed}


# ----------------------- Global Search -----------------------
def _safe_regex(q: str) -> str:
    # Escape mongo regex special chars
    import re as _re
    return _re.escape(q)

@api_router.get("/search")
async def global_search(
    q: str = Query(..., min_length=1),
    limit: int = Query(5, ge=1, le=20),
    user: dict = Depends(get_current_user),
):
    if user["clinic_id"] == "super":
        raise HTTPException(status_code=400, detail="Super admin has no clinic")
    pattern = _safe_regex(q.strip())
    if not pattern:
        return {"q": q, "results": {}}
    rx = {"$regex": pattern, "$options": "i"}
    clinic = {"clinic_id": user["clinic_id"]}

    proj_patient = {"_id": 0, "patient_id": 1, "name": 1, "phone": 1, "age": 1, "gender": 1}
    proj_user = {"_id": 0, "user_id": 1, "name": 1, "email": 1, "role": 1}
    proj_appt = {"_id": 0, "appointment_id": 1, "patient_name": 1, "doctor_name": 1, "date_time": 1, "status": 1, "type": 1}
    proj_presc = {"_id": 0, "prescription_id": 1, "patient_name": 1, "diagnosis": 1, "date": 1}
    proj_inv = {"_id": 0, "invoice_id": 1, "patient_name": 1, "amount": 1, "status": 1, "created_at": 1}
    proj_tx = {"_id": 0, "payment_session_id": 1, "amount": 1, "status": 1, "created_at": 1, "plan_id": 1}

    patients = await db.patients.find({**clinic, "$or": [{"name": rx}, {"phone": rx}, {"aadhar_number": rx}]}, proj_patient).limit(limit).to_list(limit)
    doctors = await db.users.find({**clinic, "role": {"$in": ["admin", "doctor"]}, "$or": [{"name": rx}, {"email": rx}]}, proj_user).limit(limit).to_list(limit)
    staff = await db.users.find({**clinic, "role": "receptionist", "$or": [{"name": rx}, {"email": rx}]}, proj_user).limit(limit).to_list(limit)
    appointments = await db.appointments.find({**clinic, "$or": [{"patient_name": rx}, {"doctor_name": rx}, {"reason": rx}]}, proj_appt).limit(limit).to_list(limit)
    prescriptions = await db.prescriptions.find({**clinic, "$or": [{"patient_name": rx}, {"diagnosis": rx}, {"notes": rx}]}, proj_presc).limit(limit).to_list(limit)
    invoices = await db.invoices.find({**clinic, "$or": [{"patient_name": rx}, {"invoice_id": rx}]}, proj_inv).limit(limit).to_list(limit)
    payments = await db.payment_transactions.find({**clinic, "$or": [{"payment_session_id": rx}, {"plan_id": rx}, {"status": rx}]}, proj_tx).limit(limit).to_list(limit)

    return {
        "q": q,
        "results": {
            "patients": patients,
            "doctors": doctors,
            "staff": staff,
            "appointments": appointments,
            "prescriptions": prescriptions,
            "invoices": invoices,
            "payments": payments,
        },
        "counts": {
            "patients": len(patients),
            "doctors": len(doctors),
            "staff": len(staff),
            "appointments": len(appointments),
            "prescriptions": len(prescriptions),
            "invoices": len(invoices),
            "payments": len(payments),
        },
    }



@api_router.post("/clinic/booking-link-shared")
async def mark_booking_link_shared(user: dict = Depends(get_current_user)):
    """Onboarding checklist step 5: owner copied/shared the booking link."""
    if user["clinic_id"] == "super":
        raise HTTPException(status_code=400, detail="Super admin has no clinic")
    now_iso = datetime.now(timezone.utc).isoformat()
    await db.clinics.update_one(
        {"clinic_id": user["clinic_id"]},
        {"$set": {"booking_link_shared_at": now_iso}},
    )
    return {"ok": True, "booking_link_shared_at": now_iso}
