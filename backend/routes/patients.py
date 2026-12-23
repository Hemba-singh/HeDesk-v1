"""Auto-generated from server.py refactor — DO NOT manually copy code from server_old.py."""
from core import *
from datetime import datetime, timezone, timedelta
from fastapi import HTTPException, Depends, Request, Response, UploadFile, File, Query
from fastapi.responses import StreamingResponse, Response as FastResponse
import os, uuid, io, csv, re, hmac, hashlib, secrets, asyncio, jwt, bcrypt, requests, resend, razorpay
from typing import Optional, List
from pydantic import BaseModel

# ----------------------- Patients -----------------------
async def next_uhid(clinic_id: str) -> str:
    """Permanent Unique Health ID per patient, sequential per hospital/clinic.

    Atomic counter so concurrent front-desk registrations never collide.
    Format UHID-000001 (stable for life; never reused after deletion).
    """
    from pymongo import ReturnDocument
    counter = await db.counters.find_one_and_update(
        {"clinic_id": clinic_id, "kind": "uhid"},
        {"$inc": {"seq": 1}},
        upsert=True,
        return_document=ReturnDocument.AFTER,
    )
    # Prefix/length configurable in Hospital Settings (existing UHIDs never change).
    clinic = await db.clinics.find_one({"clinic_id": clinic_id},
                                       {"_id": 0, "hospital_settings.registration": 1}) or {}
    reg = ((clinic.get("hospital_settings") or {}).get("registration") or {})
    prefix = reg.get("uhid_prefix") or "UHID"
    padding = int(reg.get("uhid_padding") or 6)
    return f"{prefix}-{int((counter or {}).get('seq') or 1):0{padding}d}"

@api_router.post("/patients")
async def create_patient(payload: PatientCreate, allow_duplicate: bool = False,
                         user: dict = Depends(get_current_user)):
    # Duplicate-profile prevention: same phone + same name (case-insensitive)
    # or same ABHA id already registered -> 409 with the existing UHID so the
    # front desk reuses that profile instead of creating a second one.
    if allow_duplicate and user.get("role") not in ("admin","doctor","super_admin"):
        raise HTTPException(403, "Only admin/doctor can allow a duplicate patient")
    if user.get("role") not in ("admin","doctor","receptionist","nurse","super_admin"):
        raise HTTPException(403, "Your role cannot register patients")
    if not allow_duplicate:
        dup_query = {"clinic_id": user["clinic_id"], "phone": payload.phone,
                     "name": {"$regex": f"^{re.escape(payload.name.strip())}$", "$options": "i"}}
        existing = await db.patients.find_one(dup_query, {"_id": 0})
        if not existing and payload.abha_id:
            existing = await db.patients.find_one(
                {"clinic_id": user["clinic_id"], "abha_id": payload.abha_id}, {"_id": 0})
        if not existing and payload.aadhar_number:
            _clauses = aadhaar_search_clauses(payload.aadhar_number)
            if _clauses:
                existing = await db.patients.find_one(
                    {"clinic_id": user["clinic_id"], "$or": _clauses}, {"_id": 0})
        if existing:
            raise HTTPException(status_code=409, detail={
                "message": "Patient already registered",
                "patient_id": existing.get("patient_id"),
                "uhid": existing.get("uhid"),
                "name": existing.get("name"),
            })
    patient_id = f"pat_{uuid.uuid4().hex[:12]}"
    doc = {
        "patient_id": patient_id,
        "uhid": await next_uhid(user["clinic_id"]),
        "clinic_id": user["clinic_id"],
        **payload.model_dump(),
        **aadhaar_storage_fields(payload.aadhar_number),
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    await db.patients.insert_one(doc)
    doc.pop("_id", None)
    reveal_patient_aadhaar(doc, user)  # entry response: full for authorized staff
    await log_audit(user, "patient.register", "patient", patient_id, {"uhid": doc["uhid"]})
    return doc

@api_router.get("/patients")
async def list_patients(
    q: Optional[str] = None,
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=200),
    user: dict = Depends(get_current_user),
):
    query = clinic_filter(user)
    query["is_deleted"] = {"$ne": True}
    if q:
        query["$or"] = [
            {"name": {"$regex": re.escape(q), "$options": "i"}},
            {"phone": {"$regex": re.escape(q), "$options": "i"}},
            {"uhid": {"$regex": re.escape(q), "$options": "i"}},
            {"abha_id": {"$regex": re.escape(q), "$options": "i"}},
        ] + aadhaar_search_clauses(q)
    total = await db.patients.count_documents(query)
    patients = await (
        db.patients.find(query, {"_id": 0})
        .sort("created_at", -1)
        .skip(skip)
        .limit(limit)
        .to_list(limit)
    )
    for _p in patients:
        mask_patient_aadhaar(_p)
    return {"items": patients, "total": total, "skip": skip, "limit": limit}

@api_router.get("/patients/{patient_id}")
async def get_patient(patient_id: str, user: dict = Depends(get_current_user)):
    p = await db.patients.find_one({"patient_id": patient_id, "clinic_id": user["clinic_id"], "is_deleted": {"$ne": True}}, {"_id": 0})
    if not p:
        raise HTTPException(status_code=404, detail="Patient not found")
    visits = await db.visits.find({"patient_id": patient_id, "clinic_id": user["clinic_id"]}, {"_id": 0}).sort("created_at", -1).to_list(200)
    prescriptions = await db.prescriptions.find(
        {"patient_id": patient_id, "clinic_id": user["clinic_id"]}, {"_id": 0}
    ).sort("created_at", -1).to_list(200)
    return {"patient": reveal_patient_aadhaar(p, user), "visits": visits, "prescriptions": prescriptions}

@api_router.put("/patients/{patient_id}")
async def update_patient(patient_id: str, payload: PatientUpdate,
                         user: dict = Depends(require_roles(
                             "admin", "doctor", "receptionist", "nurse", "super_admin",
                             detail="Your role cannot edit patient records"))):
    updates = {k: v for k, v in payload.model_dump().items() if v is not None}
    if "aadhar_number" in updates:
        _fields = aadhaar_storage_fields(updates.pop("aadhar_number"))
        updates.update(_fields)  # {} for masked placeholder -> unchanged
    res = await db.patients.update_one(
        {"patient_id": patient_id, "clinic_id": user["clinic_id"]},
        {"$set": updates}
    )
    if res.matched_count == 0:
        raise HTTPException(status_code=404, detail="Patient not found")
    await log_audit(user, "patient.update", "patient", patient_id, {"fields": sorted(updates.keys())})
    p = await db.patients.find_one({"patient_id": patient_id, "clinic_id": user["clinic_id"]}, {"_id": 0})
    return reveal_patient_aadhaar(p, user)

@api_router.delete("/patients/{patient_id}")
async def delete_patient(patient_id: str, user: dict = Depends(get_current_user)):
    if user.get("role") not in ("admin","doctor","super_admin"):
        raise HTTPException(403, "Only admin/doctor can delete a patient")
    res = await db.patients.update_one(
        {"patient_id": patient_id, "clinic_id": user["clinic_id"]},
        {"$set": {"is_deleted": True, "deleted_at": datetime.now(timezone.utc).isoformat()}})
    if res.matched_count == 0:
        raise HTTPException(status_code=404, detail="Patient not found")
    await log_audit(user, "patient.delete", "patient", patient_id, {"soft_delete": True})
    return {"ok": True}


# ----------------------- Visits -----------------------
@api_router.post("/visits")
async def create_visit(payload: VisitCreate, user: dict = Depends(require_clinical_write)):
    p = await db.patients.find_one({"patient_id": payload.patient_id, "clinic_id": user["clinic_id"]}, {"_id": 0})
    if not p:
        raise HTTPException(status_code=404, detail="Patient not found")
    from routes.clinic_plus import resolve_branch_id, maybe_create_followup, normalize_vitals
    branch_id = await resolve_branch_id(user["clinic_id"], payload.branch_id)
    visit_id = f"vis_{uuid.uuid4().hex[:12]}"
    invoice_id = f"inv_{uuid.uuid4().hex[:12]}"
    now_iso = datetime.now(timezone.utc).isoformat()
    doc = {
        "visit_id": visit_id,
        "patient_id": payload.patient_id,
        "patient_name": p["name"],
        "clinic_id": user["clinic_id"],
        "doctor_id": user["user_id"],
        "doctor_name": user["name"],
        "symptoms": payload.symptoms,
        "diagnosis": payload.diagnosis,
        "prescription": payload.prescription,
        "prescription_image_path": payload.prescription_image_path,
        "fee": payload.fee,
        # EMR depth
        "appointment_id": payload.appointment_id,
        "branch_id": branch_id,
        "vitals": normalize_vitals(payload.vitals),
        "history": payload.history or "",
        "examination": payload.examination or "",
        "icd10_code": payload.icd10_code,
        "icd10_label": payload.icd10_label,
        "investigations": payload.investigations or [],
        "advice": payload.advice or "",
        "follow_up_date": payload.follow_up_date,
        "follow_up_reason": payload.follow_up_reason or "",
        "attachments": [a.model_dump() for a in (payload.attachments or [])],
        "created_at": now_iso,
    }
    await db.visits.insert_one(doc)
    # Auto-create invoice with public share token
    await db.invoices.insert_one({
        "invoice_id": invoice_id,
        "visit_id": visit_id,
        "patient_id": payload.patient_id,
        "patient_name": p["name"],
        "clinic_id": user["clinic_id"],
        "amount": payload.fee,
        "total": payload.fee,
        "paid_amount": 0,
        "balance_due": payload.fee,
        "branch_id": branch_id,
        "status": "unpaid",
        "share_token": secrets.token_urlsafe(16),
        "created_at": now_iso,
    })
    doc.pop("_id", None)
    doc["invoice_id"] = invoice_id
    if payload.follow_up_date:
        followup = await maybe_create_followup(
            user, p, payload.follow_up_date,
            reason=payload.follow_up_reason or payload.diagnosis or "Follow-up",
            source="visit", source_id=visit_id, branch_id=branch_id)
        if followup:
            doc["followup"] = followup
    return doc


# ----------------------- Patient CSV Import -----------------------
def _parse_csv_rows(raw: bytes) -> List[dict]:
    """Parse CSV file bytes. Accepts these columns (case-insensitive, any order):
    name (required), phone (required), age, gender, address, blood_group, aadhar_number"""
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = raw.decode("latin-1", errors="replace")
    reader = csv.DictReader(io.StringIO(text))
    if not reader.fieldnames:
        raise HTTPException(status_code=400, detail="CSV is empty or missing headers")
    # Normalize headers
    norm_map = {h: h.strip().lower().replace(" ", "_") for h in reader.fieldnames}
    rows = []
    for raw_row in reader:
        row = {norm_map.get(k, k): (v.strip() if isinstance(v, str) else v) for k, v in raw_row.items()}
        rows.append(row)
    return rows

def _csv_aadhaar(row: dict, out: dict):
    raw = (row.get("aadhar_number") or "").strip()
    if not raw:
        return None
    try:
        return normalize_aadhaar(raw) or None
    except ValueError:
        out["warnings"].append("Invalid Aadhaar (ignored, must be 12 digits)")
        return None

def _validate_patient_row(row: dict, idx: int) -> dict:
    out = {"index": idx, "errors": [], "warnings": []}
    name = (row.get("name") or "").strip()
    phone = (row.get("phone") or "").strip()
    if not name:
        out["errors"].append("Missing 'name'")
    if not phone:
        out["errors"].append("Missing 'phone'")
    phone_digits = "".join(ch for ch in phone if ch.isdigit())
    if phone and len(phone_digits) < 10:
        out["errors"].append("Phone must have 10 digits")
    age = row.get("age")
    if age:
        try:
            age = int(str(age).strip())
            if age < 0 or age > 130:
                out["warnings"].append("Age out of range")
        except (ValueError, TypeError):
            out["warnings"].append("Invalid age (ignored)")
            age = None
    gender = (row.get("gender") or "").strip().lower()
    if gender and gender not in ("male", "female", "other", "m", "f", "o"):
        out["warnings"].append("Unknown gender (ignored)")
        gender = ""
    gender = {"m": "male", "f": "female", "o": "other"}.get(gender, gender)
    out.update({
        "name": name[:80],
        "phone": ("+91" + phone_digits[-10:]) if phone_digits else "",
        "phone_digits10": phone_digits[-10:] if phone_digits else "",
        "age": age,
        "gender": gender,
        "address": (row.get("address") or "")[:200],
        "blood_group": (row.get("blood_group") or "")[:5],
        "aadhar_number": _csv_aadhaar(row, out),
    })
    return out

@api_router.post("/patients/import/preview")
async def preview_patient_import(file: UploadFile = File(...), user: dict = Depends(require_admin_or_doctor)):
    if user["clinic_id"] == "super":
        raise HTTPException(status_code=400, detail="Super admin has no clinic")
    raw = await file.read()
    if len(raw) > 5 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="CSV too large (max 5MB)")
    rows = _parse_csv_rows(raw)
    if len(rows) > 5000:
        raise HTTPException(status_code=413, detail="Too many rows (max 5000). Split your file.")
    parsed = [_validate_patient_row(r, i) for i, r in enumerate(rows)]
    for _row in parsed:  # preview response shows masked Aadhaar only
        if _row.get("aadhar_number"):
            _row["aadhar_number"] = masked_aadhaar(_row["aadhar_number"][-4:])
    # Duplicate check by phone (last-10-digits) within clinic
    phones10 = [p["phone_digits10"] for p in parsed if p.get("phone_digits10")]
    existing = await db.patients.find(
        {"clinic_id": user["clinic_id"], "phone": {"$regex": "(" + "|".join(re.escape(p) for p in phones10) + ")$" if phones10 else "^$"}},
        {"_id": 0, "patient_id": 1, "name": 1, "phone": 1},
    ).to_list(5000) if phones10 else []
    existing_phones = {("".join(ch for ch in e["phone"] if ch.isdigit()))[-10:]: e for e in existing}
    for p in parsed:
        d10 = p.get("phone_digits10")
        if d10 and d10 in existing_phones:
            p["duplicate_of"] = existing_phones[d10]["patient_id"]
            p["duplicate_name"] = existing_phones[d10]["name"]
    summary = {
        "total": len(parsed),
        "valid": sum(1 for p in parsed if not p["errors"]),
        "errors": sum(1 for p in parsed if p["errors"]),
        "duplicates": sum(1 for p in parsed if p.get("duplicate_of")),
    }
    return {"summary": summary, "rows": parsed[:500], "total_rows": len(parsed)}

@api_router.post("/patients/import")
async def commit_patient_import(
    file: UploadFile = File(...),
    skip_duplicates: bool = Query(True),
    user: dict = Depends(require_admin_or_doctor),
):
    if user["clinic_id"] == "super":
        raise HTTPException(status_code=400, detail="Super admin has no clinic")
    raw = await file.read()
    if len(raw) > 5 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="CSV too large (max 5MB)")
    rows = _parse_csv_rows(raw)
    if len(rows) > 5000:
        raise HTTPException(status_code=413, detail="Too many rows (max 5000). Split your file.")

    parsed = [_validate_patient_row(r, i) for i, r in enumerate(rows)]
    phones10 = [p["phone_digits10"] for p in parsed if p.get("phone_digits10")]
    existing = await db.patients.find(
        {"clinic_id": user["clinic_id"], "phone": {"$regex": "(" + "|".join(re.escape(p) for p in phones10) + ")$" if phones10 else "^$"}},
        {"_id": 0, "phone": 1, "patient_id": 1},
    ).to_list(5000) if phones10 else []
    existing_phones = {("".join(ch for ch in e["phone"] if ch.isdigit()))[-10:] for e in existing}

    created = 0
    skipped = 0
    failed = 0
    now_iso = datetime.now(timezone.utc).isoformat()
    docs_to_insert = []
    for p in parsed:
        if p["errors"]:
            failed += 1
            continue
        d10 = p.get("phone_digits10")
        if d10 in existing_phones:
            if skip_duplicates:
                skipped += 1
                continue
            # fall through to insert; rare path
        docs_to_insert.append({
            "patient_id": f"pat_{uuid.uuid4().hex[:12]}",
            "uhid": await next_uhid(user["clinic_id"]),
            "clinic_id": user["clinic_id"],
            "name": p["name"],
            "phone": p["phone"],
            "age": p["age"],
            "gender": p["gender"],
            "address": p["address"],
            "blood_group": p["blood_group"],
            **aadhaar_storage_fields(p["aadhar_number"] or ""),
            "source": "csv_import",
            "created_at": now_iso,
        })
        if d10:
            existing_phones.add(d10)  # prevent dupes-within-file
    if docs_to_insert:
        await db.patients.insert_many(docs_to_insert)
        created = len(docs_to_insert)
    return {"ok": True, "created": created, "skipped": skipped, "failed": failed}

