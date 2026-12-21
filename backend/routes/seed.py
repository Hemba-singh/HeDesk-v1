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
# Security (audit Critical 2): file type is decided by magic bytes only —
# never the client filename extension or Content-Type, both of which an
# attacker controls. SVG/HTML/scripts are not accepted at all, the stored
# server-side `kind` (not a storage-path substring) decides public access,
# and every file is re-sniffed on the way out so legacy rows uploaded before
# this fix cannot be served as active content either.
def _sniff_file(data: bytes):
    """Return (ext, content_type) for an allowed file, else None."""
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png", "image/png"
    if data.startswith(b"\xff\xd8\xff"):
        return "jpg", "image/jpeg"
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp", "image/webp"
    if data.startswith(b"%PDF-"):
        return "pdf", "application/pdf"
    return None

def _safe_original_filename(filename, fallback: str) -> str:
    name = re.sub(r"[^A-Za-z0-9._-]+", "_", (filename or "").replace("\\", "/").split("/")[-1])
    return name.strip("._")[:120] or fallback

def _serve_file(data: bytes, *, public: bool):
    """Serve sniffed bytes with anti-XSS headers.

    Raster images may render inline (logo/banner/prescription photo);
    anything else — PDF included — is an attachment. Unknown legacy bytes
    are served as an opaque download, never with a stored/client type.
    """
    sniffed = _sniff_file(data)
    headers = {
        "X-Content-Type-Options": "nosniff",
        "Content-Security-Policy": "default-src 'none'; sandbox",
        "Cache-Control": "public, max-age=86400, immutable" if public else "private, no-store",
    }
    if sniffed and sniffed[1].startswith("image/"):
        return FastResponse(content=data, media_type=sniffed[1], headers=headers)
    ext = sniffed[0] if sniffed else "bin"
    media_type = sniffed[1] if sniffed else "application/octet-stream"
    headers["Content-Disposition"] = f'attachment; filename="file.{ext}"'
    return FastResponse(content=data, media_type=media_type, headers=headers)

@api_router.post("/upload/prescription")
async def upload_prescription(file: UploadFile = File(...), user: dict = Depends(require_plan("prescription_uploads"))):
    max_bytes = 10 * 1024 * 1024
    # Read at most limit+1 bytes so an oversized upload is rejected without
    # first loading the whole file into memory.
    data = await file.read(max_bytes + 1)
    if len(data) > max_bytes:
        raise HTTPException(status_code=413, detail="File too large (max 10MB)")
    sniffed = _sniff_file(data)
    if not sniffed:
        raise HTTPException(status_code=400, detail="Prescription must be a PNG, JPG, WebP image or a PDF")
    ext, content_type = sniffed
    file_id = uuid.uuid4().hex
    path = f"{APP_NAME}/prescriptions/{user['clinic_id']}/{file_id}.{ext}"
    result = put_object(path, data, content_type)
    await db.files.insert_one({
        "file_id": file_id,
        "clinic_id": user["clinic_id"],
        "kind": "prescription",
        "storage_path": result["path"],
        "original_filename": _safe_original_filename(file.filename, f"prescription.{ext}"),
        "content_type": content_type,
        "size": result.get("size", len(data)),
        "is_deleted": False,
        "created_at": datetime.now(timezone.utc).isoformat(),
    })
    return {"file_id": file_id, "path": result["path"]}

@api_router.get("/files/{file_id}")
async def get_file(file_id: str, request: Request):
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
    data, _ct = get_object(rec["storage_path"])  # stored type is not trusted
    return _serve_file(data, public=False)

@api_router.get("/public/files/{file_id}")
async def get_public_file(file_id: str):
    """Public file fetcher for assets that need to be visible without auth (e.g., clinic logos on public invoice pages)."""
    rec = await db.files.find_one({"file_id": file_id, "is_deleted": False}, {"_id": 0})
    if not rec:
        raise HTTPException(status_code=404, detail="File not found")
    # Only server-tagged clinic branding is public. Legacy rows predate the
    # `kind` field: those are public only while the owning clinic actually
    # references the file as its logo/banner (never by path substring, which
    # a crafted upload filename could forge).
    kind = rec.get("kind")
    # Branding/letterhead assets are public only while the owning clinic
    # actually references the file in the matching pointer field.
    kind_field = {"logo": "logo_file_id", "banner": "banner_file_id",
                  "letterhead_header": "letterhead_header_file_id",
                  "letterhead_footer": "letterhead_footer_file_id",
                  "signature": "signature_file_id"}
    if kind in kind_field:
        referenced = await db.clinics.find_one(
            {"clinic_id": rec.get("clinic_id"), kind_field[kind]: file_id},
            {"_id": 0, "clinic_id": 1})
        if not referenced:
            raise HTTPException(status_code=403, detail="Not a public asset")
    elif kind is not None:
        raise HTTPException(status_code=403, detail="Not a public asset")
    else:
        referenced = await db.clinics.find_one(
            {"clinic_id": rec.get("clinic_id"),
             "$or": [{"logo_file_id": file_id}, {"banner_file_id": file_id}]},
            {"_id": 0, "clinic_id": 1})
        if not referenced:
            raise HTTPException(status_code=403, detail="Not a public asset")
    data, _ct = get_object(rec["storage_path"])  # stored type is not trusted
    # Public assets must be raster images; a legacy SVG logo (or anything
    # else) is refused here rather than served as active content — the
    # clinic re-uploads a PNG/JPG/WebP logo.
    sniffed = _sniff_file(data)
    if not sniffed or not sniffed[1].startswith("image/"):
        raise HTTPException(status_code=403, detail="Not a public asset")
    return _serve_file(data, public=True)

