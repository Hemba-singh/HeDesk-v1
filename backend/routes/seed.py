"""Auto-generated from server.py refactor — DO NOT manually copy code from server_old.py."""
from core import *
from datetime import datetime, timezone, timedelta
from fastapi import HTTPException, Depends, Request, Response, UploadFile, File, Query
from fastapi.responses import StreamingResponse, Response as FastResponse
import os, uuid, io, csv, re, hmac, hashlib, secrets, asyncio, jwt, bcrypt, requests, resend, razorpay
from typing import Optional, List
from pydantic import BaseModel

# ----------------------- Demo Seed -----------------------
async def _seed_today_demo_appointments(clinic_id: str, doctor_id: str, doctor_name: str):
    """Idempotently refresh 3 demo appointments for today so the dashboard always shows a live schedule."""
    today = datetime.now(timezone.utc).date()
    start_iso = datetime.combine(today, datetime.min.time(), tzinfo=timezone.utc).isoformat()
    end_iso = datetime.combine(today, datetime.max.time(), tzinfo=timezone.utc).isoformat()
    # Wipe any previous demo-today appts for this doctor to avoid duplication
    await db.appointments.delete_many({
        "clinic_id": clinic_id,
        "doctor_id": doctor_id,
        "date_time": {"$gte": start_iso, "$lte": end_iso},
    })
    patients = await db.patients.find(
        {"clinic_id": clinic_id}, {"_id": 0, "patient_id": 1, "name": 1, "phone": 1}
    ).limit(3).to_list(3)
    if len(patients) < 3:
        return
    times = [
        datetime.combine(today, datetime.min.time(), tzinfo=timezone.utc).replace(hour=9, minute=30),
        datetime.combine(today, datetime.min.time(), tzinfo=timezone.utc).replace(hour=11, minute=0),
        datetime.combine(today, datetime.min.time(), tzinfo=timezone.utc).replace(hour=15, minute=30),
    ]
    reasons = ["General checkup", "Follow-up consultation", "Fever and cold"]
    now_iso = datetime.now(timezone.utc).isoformat()
    for i, t in enumerate(times):
        p = patients[i]
        await db.appointments.insert_one({
            "appointment_id": f"apt_{uuid.uuid4().hex[:12]}",
            "clinic_id": clinic_id,
            "patient_id": p["patient_id"],
            "patient_name": p["name"],
            "patient_phone": p.get("phone", ""),
            "doctor_id": doctor_id,
            "doctor_name": doctor_name,
            "date_time": t.isoformat(),
            "duration_minutes": 30,
            "reason": reasons[i],
            "status": "scheduled",
            "created_at": now_iso,
        })

async def seed_demo():
    """Seed demo data ONLY when explicitly enabled.

    P0 security: this used to create/reset super-admin and demo accounts
    with well-known passwords on every call. Now it is a no-op unless
    SEED_DEMO_DATA=1, passwords come from env (SEED_SUPER_ADMIN_PASSWORD /
    SEED_DEMO_PASSWORD), and existing accounts' passwords are NEVER reset.
    In production: leave SEED_DEMO_DATA unset, delete/rotate any demo or
    super-admin account created by the old seed, and set a strong unique
    password for the real platform admin.
    """
    if os.environ.get("SEED_DEMO_DATA") != "1":
        logger.info("seed_demo skipped: SEED_DEMO_DATA not set")
        return
    super_admin_password = os.environ.get("SEED_SUPER_ADMIN_PASSWORD", "")
    demo_password = os.environ.get("SEED_DEMO_PASSWORD", "")
    if len(super_admin_password) < 12 or len(demo_password) < 12:
        logger.warning("seed_demo skipped: set SEED_SUPER_ADMIN_PASSWORD and SEED_DEMO_PASSWORD (>=12 chars)")
        return
    now_iso = datetime.now(timezone.utc).isoformat()

    # Clean up any old-brand super admin that may exist from previous seeds
    await db.users.delete_one({"user_id": "user_super_admin", "email": {"$ne": "superadmin@hedesk.com"}})

    # Super admin: create only if missing; never reset an existing password.
    super_admin = await db.users.find_one({"email": "superadmin@hedesk.com"})
    if not super_admin:
        await db.users.insert_one({
            "user_id": "user_super_admin",
            "email": "superadmin@hedesk.com",
            "password_hash": hash_password(super_admin_password),
            "name": "Platform Admin",
            "role": "super_admin",
            "clinic_id": "super",
            "provider": "email",
            "created_at": now_iso,
        })

    existing = await db.users.find_one({"email": "doctor@demo.com"})
    if existing:
        # Ensure receptionist demo exists too
        recep = await db.users.find_one({"email": "receptionist@demo.com"})
        if not recep:
            await db.users.insert_one({
                "user_id": "user_demo_receptionist",
                "email": "receptionist@demo.com",
                "password_hash": hash_password(demo_password),
                "name": "Sneha Iyer",
                "role": "receptionist",
                "clinic_id": "clinic_demo",
                "provider": "email",
                "created_at": now_iso,
            })
        # Refresh today's demo appointments so the "Today's schedule" is always populated
        await _seed_today_demo_appointments("clinic_demo", "user_demo_doctor", "Dr. Anjali Mehta")
        return

    clinic_id = "clinic_demo"
    doctor_id = "user_demo_doctor"

    await db.clinics.insert_one({
        "clinic_id": clinic_id,
        "name": "Sunrise Clinic Mumbai",
        "owner_id": doctor_id,
        "plan": "pro",
        "plan_expires_at": (datetime.now(timezone.utc) + timedelta(days=30)).isoformat(),
        "created_at": now_iso,
    })

    await db.users.insert_one({
        "user_id": doctor_id,
        "email": "doctor@demo.com",
        "password_hash": hash_password(demo_password),
        "name": "Dr. Anjali Mehta",
        "role": "doctor",
        "clinic_id": clinic_id,
        "provider": "email",
        "created_at": now_iso,
    })

    await db.users.insert_one({
        "user_id": "user_demo_receptionist",
        "email": "receptionist@demo.com",
        "password_hash": hash_password(demo_password),
        "name": "Sneha Iyer",
        "role": "receptionist",
        "clinic_id": clinic_id,
        "provider": "email",
        "created_at": now_iso,
    })

    sample_patients = [
        {"name": "Rahul Sharma", "age": 34, "gender": "male", "phone": "+91 98765 43210", "address": "Andheri West, Mumbai", "blood_group": "B+"},
        {"name": "Priya Patel", "age": 28, "gender": "female", "phone": "+91 98123 45678", "address": "Bandra East, Mumbai", "blood_group": "O+"},
        {"name": "Arjun Kumar", "age": 45, "gender": "male", "phone": "+91 98222 33445", "address": "Powai, Mumbai", "blood_group": "A+"},
        {"name": "Meera Nair", "age": 52, "gender": "female", "phone": "+91 98445 12389", "address": "Juhu, Mumbai", "blood_group": "AB+"},
        {"name": "Vikram Singh", "age": 41, "gender": "male", "phone": "+91 99887 76654", "address": "Goregaon East, Mumbai", "blood_group": "O-"},
    ]
    patient_ids = []
    for p in sample_patients:
        pid = f"pat_{uuid.uuid4().hex[:12]}"
        patient_ids.append((pid, p["name"], p["phone"]))
        await db.patients.insert_one({
            "patient_id": pid,
            "clinic_id": clinic_id,
            **p,
            "created_at": now_iso,
        })

    # 3 today's appointments
    today = datetime.now(timezone.utc).date()
    times = [
        datetime.combine(today, datetime.min.time(), tzinfo=timezone.utc).replace(hour=9, minute=30),
        datetime.combine(today, datetime.min.time(), tzinfo=timezone.utc).replace(hour=11, minute=0),
        datetime.combine(today, datetime.min.time(), tzinfo=timezone.utc).replace(hour=15, minute=30),
    ]
    reasons = ["General checkup", "Follow-up consultation", "Fever and cold"]
    for i, t in enumerate(times):
        pid, pname, pphone = patient_ids[i]
        await db.appointments.insert_one({
            "appointment_id": f"apt_{uuid.uuid4().hex[:12]}",
            "clinic_id": clinic_id,
            "patient_id": pid,
            "patient_name": pname,
            "patient_phone": pphone,
            "doctor_id": doctor_id,
            "doctor_name": "Dr. Anjali Mehta",
            "date_time": t.isoformat(),
            "duration_minutes": 30,
            "reason": reasons[i],
            "status": "scheduled",
            "created_at": now_iso,
        })

    # Two sample paid invoices for revenue chart
    for i in range(2):
        pid, pname, _ = patient_ids[i]
        await db.invoices.insert_one({
            "invoice_id": f"inv_{uuid.uuid4().hex[:12]}",
            "clinic_id": clinic_id,
            "patient_id": pid,
            "patient_name": pname,
            "amount": 500.0,
            "status": "paid",
            "created_at": now_iso,
            "paid_at": now_iso,
        })

    logger.info("Demo data seeded (passwords from env, not logged)")


# ----------------------- File Upload -----------------------
@api_router.post("/upload/prescription")
async def upload_prescription(file: UploadFile = File(...), user: dict = Depends(require_plan("prescription_uploads"))):
    ext = file.filename.split(".")[-1].lower() if "." in file.filename else "bin"
    file_id = uuid.uuid4().hex
    path = f"{APP_NAME}/prescriptions/{user['clinic_id']}/{file_id}.{ext}"
    data = await file.read()
    if len(data) > 10 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="File too large (max 10MB)")
    content_type = file.content_type or "application/octet-stream"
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
    return {"file_id": file_id, "path": result["path"]}

@api_router.get("/files/{file_id}")
async def get_file(file_id: str, request: Request):
    # Allow both cookie and query param auth for img tags
    user = None
    try:
        user = await get_current_user(request)
    except HTTPException:
        pass
    if not user:
        raise HTTPException(status_code=401, detail="Not authenticated")
    rec = await db.files.find_one({"file_id": file_id, "clinic_id": user["clinic_id"], "is_deleted": False}, {"_id": 0})
    if not rec:
        raise HTTPException(status_code=404, detail="File not found")
    data, ct = get_object(rec["storage_path"])
    return FastResponse(content=data, media_type=rec.get("content_type", ct))

@api_router.get("/public/files/{file_id}")
async def get_public_file(file_id: str):
    """Public file fetcher for assets that need to be visible without auth (e.g., clinic logos on public invoice pages)."""
    rec = await db.files.find_one({"file_id": file_id, "is_deleted": False}, {"_id": 0})
    if not rec:
        raise HTTPException(status_code=404, detail="File not found")
    # Only allow clinic-branded public assets (logos, microsite banners)
    sp = rec.get("storage_path", "")
    if "/logos/" not in sp and "/banners/" not in sp:
        raise HTTPException(status_code=403, detail="Not a public asset")
    data, ct = get_object(rec["storage_path"])
    return FastResponse(content=data, media_type=rec.get("content_type", ct))

