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
    # Clinic-local (IST) today; demo times are IST wall-clock like real
    # canonical appointments (previously stored as UTC, so they displayed
    # 5.5h later and never blocked their slot).
    today = (datetime.now(timezone.utc) + timedelta(hours=5, minutes=30)).date()
    utc_today = datetime.now(timezone.utc).date()
    start_iso = datetime.combine(utc_today, datetime.min.time(), tzinfo=timezone.utc).isoformat()
    end_iso = datetime.combine(utc_today, datetime.max.time(), tzinfo=timezone.utc).isoformat()
    # Wipe any previous demo-today appts for this doctor to avoid duplication
    # (canonical IST range + legacy UTC range from earlier seeds).
    await db.appointments.delete_many({
        "clinic_id": clinic_id,
        "doctor_id": doctor_id,
        "$or": [
            {"date_time": {"$gte": f"{today.isoformat()}T00:00:00",
                           "$lte": f"{today.isoformat()}T23:59:59"}},
            {"date_time": {"$gte": start_iso, "$lte": end_iso}},
        ],
    })
    patients = await db.patients.find(
        {"clinic_id": clinic_id}, {"_id": 0, "patient_id": 1, "name": 1, "phone": 1}
    ).limit(3).to_list(3)
    if len(patients) < 3:
        return
    times = [
        f"{today.isoformat()}T09:30:00",
        f"{today.isoformat()}T11:00:00",
        f"{today.isoformat()}T15:30:00",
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
            "date_time": t,
            "duration_minutes": 30,
            "reason": reasons[i],
            "status": "scheduled",
            "created_at": now_iso,
        })

async def seed_demo():
    """Env-gated, versioned demo-clinic seed/reset (startup only, no route).

    Root cause of the broken demo login: this function was orphaned by the
    server refactor (never called), and the P0 gate coupled it to a
    super-admin password and never repaired an existing account. Now:
    - No-op unless SEED_DEMO_DATA=1 and SEED_DEMO_PASSWORD >= 12 chars.
      The password comes only from env, is never logged/stored in code,
      and must be a NEW strong password (never one shared in chat).
    - SEED_DEMO_VERSION makes the reset one-shot: the password hash,
      token_version bump and clinic repair happen only when the env
      version differs from the stored demo_seed_version. Same-version
      boots only refresh today's demo appointments. Rotate by setting a
      new password + new version, publishing, then unsetting
      SEED_DEMO_DATA so the path is inert in steady state.
    - Super-admin is never created/touched here.
    - Identity mismatch (demo email/clinic owned by someone else) aborts
      instead of hijacking a real tenant.
    """
    if os.environ.get("SEED_DEMO_DATA") != "1":
        return
    demo_password = os.environ.get("SEED_DEMO_PASSWORD", "")
    if len(demo_password) < 12:
        logger.warning("seed_demo skipped: set SEED_DEMO_PASSWORD (>=12 chars)")
        return
    version = os.environ.get("SEED_DEMO_VERSION", "1").strip() or "1"
    now = datetime.now(timezone.utc)
    now_iso = now.isoformat()
    clinic_id, doctor_id, recep_id = "clinic_demo", "user_demo_doctor", "user_demo_receptionist"

    doctor = await db.users.find_one({"email": "doctor@demo.com"})
    if doctor and (doctor.get("user_id") != doctor_id or doctor.get("clinic_id") != clinic_id):
        logger.error("seed_demo aborted: doctor@demo.com exists with unexpected identity")
        return
    clinic = await db.clinics.find_one({"clinic_id": clinic_id})
    if clinic and clinic.get("owner_id") not in (None, doctor_id):
        logger.error("seed_demo aborted: clinic_demo owned by unexpected owner")
        return
    recep = await db.users.find_one({"email": "receptionist@demo.com"})
    if recep and (recep.get("user_id") != recep_id or recep.get("clinic_id") != clinic_id):
        logger.error("seed_demo aborted: receptionist@demo.com exists with unexpected identity")
        return

    reset = (clinic or {}).get("demo_seed_version") != version or not doctor or not clinic
    clinic_fields = {
        "name": (clinic or {}).get("name") or "Sunrise Clinic Mumbai",
        "owner_id": doctor_id, "account_type": "clinic", "is_demo": True,
        "status": "open", "suspended": False, "plan": "pro",
        "plan_expires_at": (now + timedelta(days=30)).isoformat(),
        "demo_seed_version": version, "updated_at": now_iso,
    }
    await db.clinics.update_one(
        {"clinic_id": clinic_id},
        {"$set": clinic_fields, "$setOnInsert": {"clinic_id": clinic_id, "created_at": now_iso}},
        upsert=True)
    pw_hash = await hash_password_async(demo_password) if reset else None
    for uid, email, name, role in (
            (doctor_id, "doctor@demo.com", "Dr. Anjali Mehta", "doctor"),
            (recep_id, "receptionist@demo.com", "Sneha Iyer", "receptionist")):
        fields = {"email": email, "name": name, "role": role, "clinic_id": clinic_id,
                  "account_type": "clinic", "provider": "email",
                  "email_verified": True, "tour_seen": True, "is_demo": True,
                  "demo_seed_version": version, "updated_at": now_iso}
        update = {"$set": fields, "$setOnInsert": {"user_id": uid, "created_at": now_iso}}
        if reset:
            fields["password_hash"] = pw_hash
            update["$inc"] = {"token_version": 1}
        await db.users.update_one({"user_id": uid}, update, upsert=True)
    if reset:
        await db.auth_attempts.delete_many(
            {"scope": "login_failed",
             "email": {"$in": ["doctor@demo.com", "receptionist@demo.com"]}})

    sample_patients = [
        ("pat_demo_rahul", "Rahul Sharma", 34, "male", "+91 98765 43210", "Andheri West, Mumbai", "B+"),
        ("pat_demo_priya", "Priya Patel", 28, "female", "+91 98123 45678", "Bandra East, Mumbai", "O+"),
        ("pat_demo_arjun", "Arjun Kumar", 45, "male", "+91 98222 33445", "Powai, Mumbai", "A+"),
        ("pat_demo_meera", "Meera Nair", 52, "female", "+91 98445 12389", "Juhu, Mumbai", "AB+"),
        ("pat_demo_vikram", "Vikram Singh", 41, "male", "+91 99887 76654", "Goregaon East, Mumbai", "O-"),
    ]
    for pid, name, age, gender, phone, address, blood in sample_patients:
        await db.patients.update_one(
            {"patient_id": pid, "clinic_id": clinic_id},
            {"$setOnInsert": {"patient_id": pid, "clinic_id": clinic_id, "name": name,
                              "age": age, "gender": gender, "phone": phone,
                              "address": address, "blood_group": blood,
                              "is_demo": True, "created_at": now_iso}},
            upsert=True)
    await _seed_today_demo_appointments(clinic_id, doctor_id, "Dr. Anjali Mehta")
    logger.info("seed_demo applied version=%s reset=%s (password from env, not logged)",
                version, reset)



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
                  "letterhead_background": "letterhead_background_file_id",
                  "signature": "signature_file_id"}
    if kind in kind_field:
        referenced = await db.clinics.find_one(
            {"clinic_id": rec.get("clinic_id"), kind_field[kind]: file_id},
            {"_id": 0, "clinic_id": 1})
        if not referenced:
            raise HTTPException(status_code=403, detail="Not a public asset")
    elif kind == "microsite_gallery":
        referenced = await db.clinics.find_one(
            {"clinic_id": rec.get("clinic_id"),
             "microsite.gallery_file_ids": file_id},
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
    # A referenced full-page letterhead may be a PDF (served as attachment
    # with sandbox headers by _serve_file); everything else must be raster.
    if not sniffed or not (sniffed[1].startswith("image/")
                           or (kind == "letterhead_background" and sniffed[1] == "application/pdf")):
        raise HTTPException(status_code=403, detail="Not a public asset")
    return _serve_file(data, public=True)

