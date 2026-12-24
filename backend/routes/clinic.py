"""Auto-generated from server.py refactor — DO NOT manually copy code from server_old.py."""
from core import *
from datetime import datetime, timezone, timedelta
from fastapi import HTTPException, Depends, Request, Response, UploadFile, File, Query
from fastapi.responses import StreamingResponse, Response as FastResponse
import os, uuid, io, csv, re, hmac, hashlib, secrets, asyncio, jwt, bcrypt, requests, resend, razorpay
from typing import Optional, List
from pydantic import BaseModel

# ----------------------- Team Management (Admin/Owner only) -----------------------
# Security (audit High 6): a non-owner doctor must not be able to create an
# admin, promote themselves, or delete the owner. Only a clinic admin or the
# clinic owner (clinics.owner_id — the signup user, who may hold the doctor
# role on a trial) may manage the team.
async def _clinic_owner_id(clinic_id: str):
    clinic = await db.clinics.find_one({"clinic_id": clinic_id}, {"_id": 0, "owner_id": 1})
    return (clinic or {}).get("owner_id")

async def require_team_admin(user: dict = Depends(get_current_user)):
    if user.get("role") in ("admin", "super_admin") or user.get("is_owner") is True:
        return user
    if user.get("clinic_id") and user["clinic_id"] != "super":
        if await _clinic_owner_id(user["clinic_id"]) == user.get("user_id"):
            return user
    raise HTTPException(status_code=403, detail="Only a clinic admin or the clinic owner can manage the team")

async def _assert_doctor_seat_available(clinic_id: str, ent: dict):
    """Plan doctor_accounts limit: None = unlimited, int = max doctor seats."""
    limit = ent["features"].get("doctor_accounts")
    if isinstance(limit, int):
        doctor_count = await db.users.count_documents({"clinic_id": clinic_id, "role": "doctor"})
        if doctor_count >= limit:
            raise HTTPException(
                status_code=402,
                detail=f"Your plan includes {limit} doctor account{'s' if limit != 1 else ''}. "
                       "Upgrade to Pro for unlimited doctors.",
            )

def _doctor_profile_fields(payload) -> dict:
    """Validate/normalise doctor profile + timings; returns user fields."""
    days = [d for d in (getattr(payload, "consultation_days", None) or []) if d in WEEKDAY_KEYS]
    start = (getattr(payload, "consultation_start", None) or "").strip()
    end = (getattr(payload, "consultation_end", None) or "").strip()
    for label, val in (("start", start), ("end", end)):
        if val:
            try:
                h, m = val.split(":"); assert 0 <= int(h) <= 23 and 0 <= int(m) <= 59
            except Exception:
                raise HTTPException(status_code=400, detail=f"Consultation {label} time must be HH:MM")
    if start and end and end <= start:
        raise HTTPException(status_code=400, detail="Consultation end time must be after start time")
    slot = getattr(payload, "slot_duration_minutes", None)
    if slot is not None and slot not in (5, 10, 15, 20, 30, 45, 60):
        raise HTTPException(status_code=400, detail="Slot duration must be 5/10/15/20/30/45/60 minutes")
    phone = re.sub(r"[^0-9+]", "", getattr(payload, "phone", None) or "")
    if phone and not (10 <= len(re.sub(r"\D", "", phone)) <= 13):
        raise HTTPException(status_code=400, detail="Enter a valid phone number")
    day_labels = {"mon": "Mon", "tue": "Tue", "wed": "Wed", "thu": "Thu", "fri": "Fri", "sat": "Sat", "sun": "Sun"}
    timings = ""
    if days and start and end:
        timings = f"{', '.join(day_labels[d] for d in days)} {start}-{end}"
    return {"phone": phone, "consultation_fee": getattr(payload, "consultation_fee", None),
            "consultation_days": days, "consultation_start": start, "consultation_end": end,
            "slot_duration_minutes": slot, "timings": timings}

async def _sync_doctor_schedule(clinic_id: str, doctor_id: str, profile: dict):
    """Timings entered in Add doctor drive appointment/microsite slots."""
    if not (profile.get("consultation_days") and profile.get("consultation_start") and profile.get("consultation_end")):
        return
    weekly = {d: ([{"start": profile["consultation_start"], "end": profile["consultation_end"]}]
                   if d in profile["consultation_days"] else []) for d in WEEKDAY_KEYS}
    await db.doctor_schedules.update_one(
        {"clinic_id": clinic_id, "doctor_id": doctor_id},
        {"$set": {"weekly_hours": weekly,
                  "slot_duration_minutes": profile.get("slot_duration_minutes") or 30,
                  "updated_at": datetime.now(timezone.utc).isoformat()},
         "$setOnInsert": {"clinic_id": clinic_id, "doctor_id": doctor_id, "leaves": []}},
        upsert=True)

@api_router.get("/team/members")
async def list_team_members(user: dict = Depends(require_team_admin)):
    members = await db.users.find(
        {"clinic_id": user["clinic_id"]},
        {"_id": 0, "password_hash": 0},
    ).sort("created_at", 1).to_list(500)
    return members

@api_router.post("/team/members")
async def add_team_member(payload: TeamMemberCreate, user: dict = Depends(require_team_admin)):
    email = payload.email.lower().strip()
    existing = await db.users.find_one({"email": email})
    if existing:
        raise HTTPException(status_code=400, detail="A user with this email already exists")
    if len(payload.password) < 6:
        raise HTTPException(status_code=400, detail="Password must be at least 6 characters")
    ent = await get_clinic_entitlements(user["clinic_id"])
    role_error = validate_team_role(ent.get("account_type") or user.get("account_type") or "clinic", payload.role)
    if role_error:
        raise HTTPException(status_code=400, detail=role_error)
    if payload.role == "doctor":
        await _assert_doctor_seat_available(user["clinic_id"], ent)
    profile = _doctor_profile_fields(payload) if payload.role == "doctor" else {}
    new_user_id = f"user_{uuid.uuid4().hex[:12]}"
    await db.users.insert_one({
        "user_id": new_user_id,
        "email": email,
        "password_hash": hash_password(payload.password),
        "name": payload.name,
        "role": payload.role,
        "specialty": payload.specialty or "",
        "reg_no": payload.reg_no or "",
        "qualifications": payload.qualifications or "",
        "signature": payload.signature or "",
        **profile,
        "account_type": ent.get("account_type") or "clinic",
        "clinic_id": user["clinic_id"],
        "provider": "email",
        "tour_seen": False,
        "created_at": datetime.now(timezone.utc).isoformat(),
    })
    if payload.role == "doctor":
        await _sync_doctor_schedule(user["clinic_id"], new_user_id, profile)
    member = await db.users.find_one({"user_id": new_user_id}, {"_id": 0, "password_hash": 0})
    await log_audit(user, "team.member_created", "user", new_user_id, {"role": payload.role})
    return member


@api_router.put("/team/members/{member_user_id}")
async def update_team_member(member_user_id: str, payload: TeamMemberUpdate, user: dict = Depends(require_team_admin)):
    target = await db.users.find_one({"user_id": member_user_id, "clinic_id": user["clinic_id"]}, {"_id": 0})
    if not target:
        raise HTTPException(status_code=404, detail="Team member not found")
    if target.get("role") == "super_admin":
        raise HTTPException(status_code=403, detail="Cannot modify super admin")
    updates = {k: v for k, v in payload.model_dump().items() if v is not None}
    if not updates:
        raise HTTPException(status_code=400, detail="No fields to update")
    new_role = updates.get("role")
    if new_role is not None and new_role != target.get("role"):
        ent = await get_clinic_entitlements(user["clinic_id"])
        role_error = validate_team_role(ent.get("account_type") or user.get("account_type") or "clinic", new_role)
        if role_error:
            raise HTTPException(status_code=400, detail=role_error)
    owner_id = await _clinic_owner_id(user["clinic_id"])
    actor_is_owner = owner_id is not None and user.get("user_id") == owner_id
    if member_user_id == owner_id:
        # The owner can only be modified by themselves, and can never be
        # demoted out of admin/doctor (that would lock them out of their
        # own clinic). Name changes by the owner are fine.
        if not actor_is_owner:
            raise HTTPException(status_code=403, detail="The clinic owner cannot be modified by another team member")
        if new_role is not None and new_role not in ("admin", "doctor"):
            raise HTTPException(status_code=403, detail="The clinic owner must keep an admin or doctor role")
        if new_role == "doctor" and target.get("role") != "doctor":
            ent = await get_clinic_entitlements(user["clinic_id"])
            await _assert_doctor_seat_available(user["clinic_id"], ent)
        if target.get("role") == "admin" and new_role not in (None, "admin"):
            admin_count = await db.users.count_documents({"clinic_id": user["clinic_id"], "role": "admin"})
            if admin_count <= 1:
                raise HTTPException(status_code=403, detail="Cannot demote the last admin; promote another admin first")
    elif new_role is not None and new_role != target.get("role"):
        if member_user_id == user.get("user_id") and not actor_is_owner:
            raise HTTPException(status_code=403, detail="You cannot change your own role; ask another admin or the owner")
        if target.get("role") == "admin":
            admin_count = await db.users.count_documents({"clinic_id": user["clinic_id"], "role": "admin"})
            if admin_count <= 1:
                raise HTTPException(status_code=403, detail="Cannot demote the last admin; promote another admin first")
        if new_role == "doctor":
            # Seat limit applies on role change too, not just on create.
            ent = await get_clinic_entitlements(user["clinic_id"])
            await _assert_doctor_seat_available(user["clinic_id"], ent)
    profile = {}
    if (new_role or target.get("role")) == "doctor" and any(
            k in updates for k in ("phone", "consultation_fee", "consultation_days",
                                   "consultation_start", "consultation_end", "slot_duration_minutes")):
        merged = {**target, **updates}
        profile = _doctor_profile_fields(type("P", (), merged)())
        updates.update(profile)
    await db.users.update_one(
        {"user_id": member_user_id, "clinic_id": user["clinic_id"]}, {"$set": updates})
    if profile:
        await _sync_doctor_schedule(user["clinic_id"], member_user_id, profile)
    member = await db.users.find_one({"user_id": member_user_id}, {"_id": 0, "password_hash": 0})
    await log_audit(user, "team.member_updated", "user", member_user_id,
                    {"role_from": target.get("role"), "role_to": new_role or target.get("role")})
    return member

@api_router.delete("/team/members/{member_user_id}")
async def remove_team_member(member_user_id: str, user: dict = Depends(require_team_admin)):
    if member_user_id == user["user_id"]:
        raise HTTPException(status_code=400, detail="You cannot remove yourself")
    target = await db.users.find_one({"user_id": member_user_id, "clinic_id": user["clinic_id"]}, {"_id": 0})
    if not target:
        raise HTTPException(status_code=404, detail="Team member not found")
    if target.get("role") == "super_admin":
        raise HTTPException(status_code=403, detail="Cannot remove super admin")
    if member_user_id == await _clinic_owner_id(user["clinic_id"]):
        raise HTTPException(status_code=403, detail="The clinic owner cannot be removed")
    if target.get("role") == "admin":
        admin_count = await db.users.count_documents({"clinic_id": user["clinic_id"], "role": "admin"})
        if admin_count <= 1:
            raise HTTPException(status_code=403, detail="Cannot remove the last admin; promote another admin first")
    await db.users.delete_one({"user_id": member_user_id, "clinic_id": user["clinic_id"]})
    await log_audit(user, "team.member_removed", "user", member_user_id, {"role": target.get("role")})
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
    # A default Word template overrides letterhead PDFs; surface it so the
    # Settings card can warn instead of letterhead silently not applying.
    default_templates = await db.document_templates.distinct(
        "doc_type", {"clinic_id": user["clinic_id"], "is_default": True,
                     "is_deleted": {"$ne": True}})
    bg_content_type = None
    if clinic.get("letterhead_background_file_id"):
        rec = await db.files.find_one(
            {"file_id": clinic["letterhead_background_file_id"],
             "clinic_id": user["clinic_id"], "is_deleted": False},
            {"_id": 0, "content_type": 1})
        bg_content_type = (rec or {}).get("content_type")
    return {**clinic, "current_plan": plan,
            "letterhead_background_content_type": bg_content_type,
            "default_template_types": sorted(default_templates)}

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
    # A logo/banner pointer may only reference this clinic's own uploaded
    # branding file — never another clinic's file or a prescription upload
    # (which would otherwise become publicly fetchable as a "logo").
    for cfield in ("primary_color", "secondary_color"):
        if updates.get(cfield) and not re.fullmatch(r"#[0-9A-Fa-f]{6}", str(updates[cfield])):
            raise HTTPException(status_code=400, detail=f"{cfield} must be a hex color like #2563EB")
    for tfield in ("letterhead_header_text", "letterhead_footer_text"):
        if updates.get(tfield) is not None:
            updates[tfield] = str(updates[tfield])[:200]
    # Content-overlay margins for a full-page letterhead background (mm).
    for mfield, lo, hi in (("letterhead_margin_top_mm", 0, 120),
                           ("letterhead_margin_bottom_mm", 0, 80),
                           ("letterhead_margin_left_mm", 5, 50),
                           ("letterhead_margin_right_mm", 5, 50)):
        if updates.get(mfield) is not None:
            try:
                val = float(updates[mfield])
            except (TypeError, ValueError):
                raise HTTPException(status_code=400, detail=f"{mfield} must be a number (mm)")
            if not lo <= val <= hi:
                raise HTTPException(status_code=400, detail=f"{mfield} must be between {lo} and {hi} mm")
            updates[mfield] = val
    if updates.get("microsite") is not None:
        updates["microsite"] = sanitize_microsite(updates["microsite"])
        if updates["microsite"].get("content_mode") == "custom":
            await require_plan_feature(user["clinic_id"], "custom_microsite")
        # Gallery pointers may only reference this clinic's own gallery
        # uploads, otherwise another clinic's image becomes public here.
        for fid in updates["microsite"]["gallery_file_ids"]:
            rec = await db.files.find_one(
                {"file_id": fid, "clinic_id": user["clinic_id"], "is_deleted": False},
                {"_id": 0, "kind": 1})
            if not rec or rec.get("kind") != "microsite_gallery":
                raise HTTPException(status_code=400, detail="Invalid gallery file")
    current = await db.clinics.find_one(
        {"clinic_id": user["clinic_id"]},
        {"_id": 0, "logo_file_id": 1, "banner_file_id": 1,
         "letterhead_header_file_id": 1, "letterhead_footer_file_id": 1,
         "letterhead_background_file_id": 1,
         "signature_file_id": 1}) or {}
    for field, kind in (("logo_file_id", "logo"), ("banner_file_id", "banner"),
                        ("letterhead_header_file_id", "letterhead_header"),
                        ("letterhead_footer_file_id", "letterhead_footer"),
                        ("letterhead_background_file_id", "letterhead_background"),
                        ("signature_file_id", "signature")):
        file_id = updates.get(field)
        if file_id and file_id != current.get(field):
            rec = await db.files.find_one(
                {"file_id": file_id, "clinic_id": user["clinic_id"], "is_deleted": False},
                {"_id": 0, "kind": 1})
            if not rec or rec.get("kind") not in (kind, None):
                raise HTTPException(status_code=400, detail=f"Invalid {kind} file")
    await db.clinics.update_one({"clinic_id": user["clinic_id"]}, {"$set": updates})
    clinic = await db.clinics.find_one({"clinic_id": user["clinic_id"]}, {"_id": 0})
    return clinic

# Security (audit Critical 2): uploads are typed by magic bytes only.
# The client filename extension and Content-Type are never trusted, SVG is
# not accepted (script-bearing), and the stored `kind` — set here on the
# server — is what later decides whether a file may be served publicly.
def _sniff_image(data: bytes):
    """Return (ext, content_type) for a real raster image, else None."""
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png", "image/png"
    if data.startswith(b"\xff\xd8\xff"):
        return "jpg", "image/jpeg"
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp", "image/webp"
    return None

def _safe_original_filename(filename, fallback: str) -> str:
    name = re.sub(r"[^A-Za-z0-9._-]+", "_", (filename or "").replace("\\", "/").split("/")[-1])
    return name.strip("._")[:120] or fallback

async def _store_clinic_image(file: UploadFile, user: dict, kind: str, max_bytes: int,
                              set_pointer: bool = True):
    # Read at most limit+1 bytes so an oversized upload is rejected without
    # first loading the whole file into memory.
    data = await file.read(max_bytes + 1)
    if len(data) > max_bytes:
        raise HTTPException(status_code=413, detail=f"{kind.capitalize()} too large (max {max_bytes // (1024 * 1024)}MB)")
    sniffed = _sniff_image(data)
    if not sniffed and kind == "letterhead_background" and data.startswith(b"%PDF-"):
        # Full-page own letterhead as PDF: must parse and have >=1 page.
        try:
            from pypdf import PdfReader
            reader = PdfReader(io.BytesIO(data))
            if len(reader.pages) < 1:
                raise ValueError("no pages")
        except Exception:
            raise HTTPException(status_code=400, detail="Letterhead PDF could not be read — upload a valid 1-page PDF or a PNG/JPG image")
        sniffed = ("pdf", "application/pdf")
    if not sniffed:
        raise HTTPException(status_code=400, detail=f"{kind.capitalize()} must be a PNG, JPG or WebP image (SVG is not accepted)")
    ext, content_type = sniffed
    file_id = uuid.uuid4().hex
    path = f"{APP_NAME}/{kind}s/{user['clinic_id']}/{file_id}.{ext}"
    result = put_object(path, data, content_type)
    await db.files.insert_one({
        "file_id": file_id,
        "clinic_id": user["clinic_id"],
        "kind": kind,
        "storage_path": result["path"],
        "original_filename": _safe_original_filename(file.filename, f"{kind}.{ext}"),
        "content_type": content_type,
        "size": result.get("size", len(data)),
        "is_deleted": False,
        "created_at": datetime.now(timezone.utc).isoformat(),
    })
    updates = {f"{kind}_file_id": file_id} if set_pointer else {}
    if kind in ("letterhead_header", "letterhead_footer", "letterhead_background", "signature"):
        # Uploading a letterhead asset means the clinic wants it used;
        # a previously saved letterhead_enabled=false must not silently
        # keep documents letterhead-free.
        updates["letterhead_enabled"] = True
    detected = None
    if kind == "letterhead_background":
        # Auto-fit: estimate the blank print area (below the header,
        # above the footer, ignoring a faint centre watermark) so
        # content starts inside it without manual mm guessing. The
        # clinic can still drag the preview rectangle to fine-tune.
        try:
            from letterhead_detect import detect_letterhead_margins
            detected = await asyncio.to_thread(
                detect_letterhead_margins, data, content_type)
        except Exception:
            detected = None
        if detected:
            for side, value in detected["margins"].items():
                updates[f"letterhead_margin_{side}_mm"] = value
    if kind == "microsite_gallery":
        # Append to the landing-page gallery (capped in the endpoint).
        res = await db.clinics.update_one(
            {"clinic_id": user["clinic_id"]},
            {"$addToSet": {"microsite.gallery_file_ids": file_id}})
    elif updates:
        res = await db.clinics.update_one(
            {"clinic_id": user["clinic_id"]}, {"$set": updates})
    else:
        res = await db.clinics.update_one(
            {"clinic_id": user["clinic_id"]}, {"$set": {"updated_at": datetime.now(timezone.utc).isoformat()}})
    if not res.matched_count:
        raise HTTPException(status_code=404, detail="Clinic not found")
    return {"file_id": file_id, "content_type": content_type,
            "letterhead_enabled": updates.get("letterhead_enabled"),
            "detected_margins": detected["margins"] if detected else None,
            "detection": ({"confidence": detected["confidence"],
                           "method": detected["method"]} if detected else None)}

@api_router.post("/clinic/logo")
async def upload_clinic_logo(file: UploadFile = File(...), user: dict = Depends(require_admin_or_doctor)):
    if user["clinic_id"] == "super":
        raise HTTPException(status_code=400, detail="Super admin has no clinic")
    return await _store_clinic_image(file, user, "logo", 5 * 1024 * 1024)

@api_router.post("/clinic/banner")
async def upload_clinic_banner(file: UploadFile = File(...), user: dict = Depends(require_admin_or_doctor)):
    if user["clinic_id"] == "super":
        raise HTTPException(status_code=400, detail="Super admin has no clinic")
    return await _store_clinic_image(file, user, "banner", 10 * 1024 * 1024)

@api_router.post("/clinic/microsite/gallery")
async def upload_microsite_gallery(file: UploadFile = File(...), user: dict = Depends(require_admin_or_doctor)):
    if user["clinic_id"] == "super":
        raise HTTPException(status_code=400, detail="Super admin has no clinic")
    clinic = await db.clinics.find_one(
        {"clinic_id": user["clinic_id"]}, {"_id": 0, "microsite": 1}) or {}
    gallery = sanitize_microsite(clinic.get("microsite"))["gallery_file_ids"]
    if len(gallery) >= 12:
        raise HTTPException(status_code=400, detail="Gallery is full (max 12 photos) — remove one first")
    return await _store_clinic_image(file, user, "microsite_gallery",
                                     10 * 1024 * 1024, set_pointer=False)

@api_router.delete("/clinic/microsite/gallery/{file_id}")
async def remove_microsite_gallery(file_id: str, user: dict = Depends(require_admin_or_doctor)):
    if user["clinic_id"] == "super":
        raise HTTPException(status_code=400, detail="Super admin has no clinic")
    await db.clinics.update_one(
        {"clinic_id": user["clinic_id"]},
        {"$pull": {"microsite.gallery_file_ids": file_id}})
    return {"ok": True}

# Letterhead assets: full-width header/footer strips + signature image.
# Stored kinds are server-set; clinic pointer fields are
# letterhead_header_file_id / letterhead_footer_file_id / signature_file_id.
_LETTERHEAD_KINDS = {
    "header": ("letterhead_header", 10 * 1024 * 1024),
    "footer": ("letterhead_footer", 10 * 1024 * 1024),
    # Full-page own letterhead sheet (PDF or image) printed as background.
    "background": ("letterhead_background", 10 * 1024 * 1024),
    "signature": ("signature", 5 * 1024 * 1024),
    "logo": ("logo", 5 * 1024 * 1024),
}

@api_router.post("/clinic/letterhead/{asset}")
async def upload_letterhead_asset(asset: str, file: UploadFile = File(...), user: dict = Depends(require_admin_or_doctor)):
    if user["clinic_id"] == "super":
        raise HTTPException(status_code=400, detail="Super admin has no clinic")
    if asset not in _LETTERHEAD_KINDS:
        raise HTTPException(status_code=404, detail="Unknown letterhead asset")
    kind, max_bytes = _LETTERHEAD_KINDS[asset]
    return await _store_clinic_image(file, user, kind, max_bytes)

@api_router.delete("/clinic/letterhead/{asset}")
async def remove_letterhead_asset(asset: str, user: dict = Depends(require_admin_or_doctor)):
    if user["clinic_id"] == "super":
        raise HTTPException(status_code=400, detail="Super admin has no clinic")
    if asset not in _LETTERHEAD_KINDS:
        raise HTTPException(status_code=404, detail="Unknown letterhead asset")
    kind, _ = _LETTERHEAD_KINDS[asset]
    await db.clinics.update_one(
        {"clinic_id": user["clinic_id"]}, {"$set": {f"{kind}_file_id": None}})
    return {"ok": True, "asset": asset}

async def _letterhead_background_record(user: dict):
    clinic = await db.clinics.find_one(
        {"clinic_id": user["clinic_id"]},
        {"_id": 0, "letterhead_background_file_id": 1}) or {}
    file_id = clinic.get("letterhead_background_file_id")
    if not file_id:
        raise HTTPException(status_code=404, detail="No letterhead sheet uploaded yet")
    rec = await db.files.find_one(
        {"file_id": file_id, "clinic_id": user["clinic_id"], "is_deleted": False},
        {"_id": 0})
    if not rec:
        raise HTTPException(status_code=404, detail="Letterhead sheet not found")
    return rec

@api_router.post("/clinic/letterhead/background/detect")
async def detect_letterhead_background(user: dict = Depends(require_admin_or_doctor)):
    """Re-run blank-area auto-fit on the already-uploaded letterhead."""
    if user["clinic_id"] == "super":
        raise HTTPException(status_code=400, detail="Super admin has no clinic")
    rec = await _letterhead_background_record(user)
    data, _ct = await asyncio.to_thread(get_object, rec["storage_path"])
    from letterhead_detect import detect_letterhead_margins
    detected = await asyncio.to_thread(
        detect_letterhead_margins, data, rec.get("content_type"))
    if not detected:
        raise HTTPException(
            status_code=422,
            detail="Could not auto-detect the blank area on this letterhead — drag the preview edges instead")
    updates = {f"letterhead_margin_{side}_mm": value
               for side, value in detected["margins"].items()}
    await db.clinics.update_one({"clinic_id": user["clinic_id"]}, {"$set": updates})
    return {"detected_margins": detected["margins"],
            "detection": {"confidence": detected["confidence"],
                          "method": detected["method"]}}

@api_router.get("/clinic/letterhead/background/file")
async def letterhead_background_file(user: dict = Depends(require_admin_or_doctor)):
    """The clinic's own letterhead sheet, inline, for the drag-margin
    preview (public file serving sends PDFs as attachments, which
    cannot render inside the preview frame)."""
    if user["clinic_id"] == "super":
        raise HTTPException(status_code=400, detail="Super admin has no clinic")
    rec = await _letterhead_background_record(user)
    data, _ct = await asyncio.to_thread(get_object, rec["storage_path"])
    content_type = rec.get("content_type") or "application/octet-stream"
    ext = "pdf" if content_type == "application/pdf" else content_type.split("/")[-1]
    return FastResponse(
        content=data, media_type=content_type,
        headers={
            "Content-Disposition": f'inline; filename="letterhead.{ext}"',
            "Content-Security-Policy": "sandbox",
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "private, max-age=300",
        })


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

    patients = await db.patients.find({**clinic, "$or": [{"name": rx}, {"phone": rx}] + aadhaar_search_clauses(q)}, proj_patient).limit(limit).to_list(limit)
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
