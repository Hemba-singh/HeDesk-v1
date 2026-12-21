"""Auto-generated from server.py refactor — DO NOT manually copy code from server_old.py."""
from core import *
from datetime import datetime, timezone, timedelta
from fastapi import HTTPException, Depends, Request, Response, UploadFile, File, Query
from fastapi.responses import StreamingResponse, Response as FastResponse
import os, uuid, io, csv, re, hmac, hashlib, secrets, asyncio, jwt, bcrypt, requests, resend, razorpay
from typing import Optional, List
from pydantic import BaseModel

# ----------------------- Prescriptions -----------------------
@api_router.post("/prescriptions")
async def create_prescription(payload: PrescriptionCreate, user: dict = Depends(require_clinical_write)):
    # RBAC: receptionist/nurse/pharmacist/accountant/lab cannot create Rx.
    p = await db.patients.find_one(
        {"patient_id": payload.patient_id, "clinic_id": user["clinic_id"]}, {"_id": 0}
    )
    if not p:
        raise HTTPException(status_code=404, detail="Patient not found")

    if payload.appointment_id:
        apt = await db.appointments.find_one(
            {"appointment_id": payload.appointment_id, "clinic_id": user["clinic_id"]}, {"_id": 0}
        )
        if not apt:
            raise HTTPException(status_code=404, detail="Appointment not found")

    from routes.clinic_plus import resolve_branch_id, maybe_create_followup, normalize_vitals
    branch_id = await resolve_branch_id(user["clinic_id"], payload.branch_id)
    clinic = await db.clinics.find_one({"clinic_id": user["clinic_id"]}, {"_id": 0}) or {}

    prescription_id = f"rx_{uuid.uuid4().hex[:12]}"
    now = datetime.now(timezone.utc)
    rx_date = payload.date or now.date().isoformat()

    doc = {
        "prescription_id": prescription_id,
        "patient_id": payload.patient_id,
        "patient_name": p["name"],
        "appointment_id": payload.appointment_id,
        "clinic_id": user["clinic_id"],
        "doctor_id": user["user_id"],
        "doctor_name": user["name"],
        "date": rx_date,
        "diagnosis": payload.diagnosis,
        "medicines": [m.model_dump() for m in payload.medicines],
        "notes": payload.notes or "",
        # EMR depth
        "branch_id": branch_id,
        "complaints": payload.complaints or "",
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
        # Doctor identity snapshot for the printed Rx (user record wins,
        # clinic-level defaults are the fallback)
        "doctor_reg_no": user.get("reg_no") or clinic.get("doctor_reg_no") or "",
        "doctor_specialty": user.get("specialty") or clinic.get("doctor_specialty") or "",
        "doctor_qualifications": user.get("qualifications") or clinic.get("doctor_qualifications") or "",
        "doctor_signature": user.get("signature") or clinic.get("doctor_signature") or "",
        "share_token": secrets.token_urlsafe(16),
        "created_at": now.isoformat(),
    }
    await db.prescriptions.insert_one(doc)
    doc.pop("_id", None)
    if payload.follow_up_date:
        followup = await maybe_create_followup(
            user, p, payload.follow_up_date,
            reason=payload.follow_up_reason or payload.diagnosis or "Follow-up",
            source="prescription", source_id=prescription_id, branch_id=branch_id)
        if followup:
            doc["followup"] = followup
    return doc

@api_router.get("/prescriptions")
async def list_prescriptions(
    patient_id: Optional[str] = None,
    user: dict = Depends(get_current_user),
):
    query = clinic_filter(user)
    if patient_id:
        query["patient_id"] = patient_id
    items = await (
        db.prescriptions.find(query, {"_id": 0})
        .sort("created_at", -1)
        .limit(200)
        .to_list(200)
    )
    return items

@api_router.get("/prescriptions/{prescription_id}")
async def get_prescription(prescription_id: str, user: dict = Depends(get_current_user)):
    rx = await db.prescriptions.find_one(
        {"prescription_id": prescription_id, "clinic_id": user["clinic_id"]}, {"_id": 0}
    )
    if not rx:
        raise HTTPException(status_code=404, detail="Prescription not found")
    return rx


@api_router.get("/prescriptions/{prescription_id}/pdf")
async def get_prescription_pdf(prescription_id: str, user: dict = Depends(get_current_user)):
    rx = await db.prescriptions.find_one(
        {"prescription_id": prescription_id, "clinic_id": user["clinic_id"]}, {"_id": 0}
    )
    if not rx:
        raise HTTPException(status_code=404, detail="Prescription not found")

    try:
        from routes.templates import get_default_template_for, _load_template_bytes, build_prescription_context, _render_docx_bytes, _convert_docx_to_pdf
        custom = await get_default_template_for(user["clinic_id"], "prescription")
        if custom:
            tpl_bytes = await _load_template_bytes(custom)
            ctx = await build_prescription_context(prescription_id, user["clinic_id"])
            docx_bytes = _render_docx_bytes(tpl_bytes, ctx)
            pdf_bytes = _convert_docx_to_pdf(docx_bytes)
            from routes.billing import with_letterhead_background
            pdf_bytes = await with_letterhead_background(pdf_bytes, user["clinic_id"])
            return Response(
                content=pdf_bytes,
                media_type="application/pdf",
                headers={"Content-Disposition": f'attachment; filename=rx-{prescription_id[-8:]}.pdf'},
            )
    except HTTPException as he:
        if he.status_code != 503:
            raise
        logger.warning(f"LibreOffice not ready, serving built-in ReportLab PDF for prescription {prescription_id}")
    except Exception as e:
        logger.warning(f"Custom prescription template render failed, falling back to built-in: {e}")

    from routes.billing import _generate_prescription_pdf_bytes, _load_letterhead_images
    patient = await db.patients.find_one({"patient_id": rx.get("patient_id"), "clinic_id": user["clinic_id"]}, {"_id": 0}) or {}
    clinic = await db.clinics.find_one({"clinic_id": user["clinic_id"]}, {"_id": 0}) or {}
    doctor = None
    if rx.get("doctor_id"):
        doctor = await db.users.find_one({"user_id": rx["doctor_id"]}, {"_id": 0, "password_hash": 0})
    images = await _load_letterhead_images(clinic)
    pdf_bytes = await asyncio.to_thread(_generate_prescription_pdf_bytes, rx, clinic, patient, doctor, images)
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename=rx-{prescription_id[-8:]}.pdf'},
    )


@api_router.put("/prescriptions/{prescription_id}")
async def update_prescription(
    prescription_id: str,
    payload: PrescriptionUpdate,
    user: dict = Depends(require_admin_or_doctor),
):
    updates = {}
    raw = payload.model_dump(exclude_unset=True)
    for k, v in raw.items():
        if k == "medicines" and v is not None:
            updates["medicines"] = [m if isinstance(m, dict) else m.model_dump() for m in v]
        elif v is not None:
            updates[k] = v
    if "vitals" in updates:
        from routes.clinic_plus import normalize_vitals
        updates["vitals"] = normalize_vitals(updates["vitals"])
    if not updates:
        raise HTTPException(status_code=400, detail="No fields to update")
    res = await db.prescriptions.update_one(
        {"prescription_id": prescription_id, "clinic_id": user["clinic_id"]},
        {"$set": updates},
    )
    if res.matched_count == 0:
        raise HTTPException(status_code=404, detail="Prescription not found")
    rx = await db.prescriptions.find_one({"prescription_id": prescription_id}, {"_id": 0})
    if updates.get("follow_up_date"):
        from routes.clinic_plus import maybe_create_followup
        patient = await db.patients.find_one(
            {"patient_id": rx.get("patient_id"), "clinic_id": user["clinic_id"]}, {"_id": 0})
        if patient:
            followup = await maybe_create_followup(
                user, patient, updates["follow_up_date"],
                reason=rx.get("follow_up_reason") or rx.get("diagnosis") or "Follow-up",
                source="prescription", source_id=prescription_id,
                branch_id=rx.get("branch_id"))
            if followup:
                rx["followup"] = followup
    return rx

@api_router.delete("/prescriptions/{prescription_id}")
async def delete_prescription(
    prescription_id: str, user: dict = Depends(require_admin_or_doctor)
):
    res = await db.prescriptions.delete_one(
        {"prescription_id": prescription_id, "clinic_id": user["clinic_id"]}
    )
    if res.deleted_count == 0:
        raise HTTPException(status_code=404, detail="Prescription not found")
    return {"ok": True}

@api_router.get("/public/prescription/{token}")
async def public_prescription(token: str):
    rx = await db.prescriptions.find_one({"share_token": token}, {"_id": 0})
    if not rx:
        raise HTTPException(status_code=404, detail="Prescription not found")
    clinic = await db.clinics.find_one({"clinic_id": rx["clinic_id"]}, {"_id": 0}) or {}
    return {
        "prescription": rx,
        "clinic": {
            "name": clinic.get("name", "Clinic"),
            "address": clinic.get("address", ""),
            "phone": clinic.get("phone", ""),
            "license_number": clinic.get("license_number", ""),
            "logo_file_id": clinic.get("logo_file_id"),
            "letterhead_header_file_id": clinic.get("letterhead_header_file_id"),
            "letterhead_footer_file_id": clinic.get("letterhead_footer_file_id"),
            "signature_file_id": clinic.get("signature_file_id"),
            "primary_color": clinic.get("primary_color"),
            "secondary_color": clinic.get("secondary_color"),
            "letterhead_header_text": clinic.get("letterhead_header_text", ""),
            "letterhead_footer_text": clinic.get("letterhead_footer_text", ""),
            "document_page_size": clinic.get("document_page_size", "A4"),
            "letterhead_enabled": clinic.get("letterhead_enabled", True),
            "letterhead_background_file_id": clinic.get("letterhead_background_file_id"),
            "letterhead_margin_top_mm": clinic.get("letterhead_margin_top_mm"),
            "letterhead_margin_bottom_mm": clinic.get("letterhead_margin_bottom_mm"),
            "letterhead_margin_left_mm": clinic.get("letterhead_margin_left_mm"),
            "letterhead_margin_right_mm": clinic.get("letterhead_margin_right_mm"),
        },
    }


@api_router.get("/public/prescription/{token}/pdf")
async def public_prescription_pdf(token: str):
    """Shareable PDF for patients — same clinic-scoped template flow as the authed endpoint."""
    rx = await db.prescriptions.find_one({"share_token": token}, {"_id": 0})
    if not rx:
        raise HTTPException(status_code=404, detail="Prescription not found")

    try:
        from routes.templates import get_default_template_for, _load_template_bytes, build_prescription_context, _render_docx_bytes, _convert_docx_to_pdf
        custom = await get_default_template_for(rx["clinic_id"], "prescription")
        if custom:
            tpl_bytes = await _load_template_bytes(custom)
            ctx = await build_prescription_context(rx["prescription_id"], rx["clinic_id"])
            docx_bytes = _render_docx_bytes(tpl_bytes, ctx)
            pdf_bytes = _convert_docx_to_pdf(docx_bytes)
            from routes.billing import with_letterhead_background
            pdf_bytes = await with_letterhead_background(pdf_bytes, rx["clinic_id"])
            return Response(
                content=pdf_bytes,
                media_type="application/pdf",
                headers={"Content-Disposition": f'inline; filename=rx-{rx["prescription_id"][-8:]}.pdf'},
            )
    except HTTPException as he:
        if he.status_code != 503:
            raise
        logger.warning(f"LibreOffice not ready, serving built-in ReportLab PDF for prescription {rx['prescription_id']}")
    except Exception as e:
        logger.warning(f"Custom prescription template render failed, falling back to built-in: {e}")

    from routes.billing import _generate_prescription_pdf_bytes, _load_letterhead_images
    patient = await db.patients.find_one({"patient_id": rx.get("patient_id"), "clinic_id": rx["clinic_id"]}, {"_id": 0}) or {}
    clinic = await db.clinics.find_one({"clinic_id": rx["clinic_id"]}, {"_id": 0}) or {}
    doctor = None
    if rx.get("doctor_id"):
        doctor = await db.users.find_one({"user_id": rx["doctor_id"]}, {"_id": 0, "password_hash": 0})
    images = await _load_letterhead_images(clinic)
    pdf_bytes = await asyncio.to_thread(_generate_prescription_pdf_bytes, rx, clinic, patient, doctor, images)
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'inline; filename=rx-{rx["prescription_id"][-8:]}.pdf'},
    )

