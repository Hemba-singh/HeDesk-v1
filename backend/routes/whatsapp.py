"""
WasenderAPI WhatsApp integration.

Sends automated WhatsApp messages (plain text + document attachments) from the clinic's
connected WhatsApp session. Every flow that previously used a manual `wa.me` link now has
an "auto-send via WhatsApp" endpoint that clinic staff can trigger from the UI. The manual
`wa.me` fallback remains available in the UI when auto-send fails or when WaSender is not
configured.

Sends are logged to `whatsapp_messages` in MongoDB for delivery tracking / audit.
"""
from core import *
from fastapi import HTTPException, Depends
from typing import Optional, Dict, Any
from pydantic import BaseModel
from datetime import datetime, timezone
import httpx
import re
import secrets


def _normalize_indian_phone(phone: str) -> str:
    """Normalize any Indian phone to +91XXXXXXXXXX format."""
    if not phone:
        raise HTTPException(status_code=400, detail="Missing phone number")
    digits = re.sub(r"\D+", "", phone)
    if digits.startswith("91") and len(digits) == 12:
        return f"+{digits}"
    if digits.startswith("0") and len(digits) == 11:
        digits = digits[1:]
    if len(digits) == 10:
        return f"+91{digits}"
    if phone.startswith("+") and len(digits) >= 11:
        return f"+{digits}"
    raise HTTPException(status_code=400, detail=f"Invalid Indian phone number: {phone}")


def _wasender_configured() -> bool:
    return bool(WASENDER_API_KEY)


async def _wasender_send(payload: Dict[str, Any], timeout_s: float = 12.0) -> Dict[str, Any]:
    """Low-level POST /send-message. Raises HTTPException with WaSender's error detail on failure."""
    if not _wasender_configured():
        raise HTTPException(status_code=503, detail="WaSender not configured (WASENDER_API_KEY missing)")
    url = f"{WASENDER_BASE_URL.rstrip('/')}/send-message"
    headers = {
        "Authorization": f"Bearer {WASENDER_API_KEY}",
        "Content-Type": "application/json",
    }
    try:
        async with httpx.AsyncClient(timeout=timeout_s) as client:
            r = await client.post(url, headers=headers, json=payload)
    except httpx.RequestError as e:
        raise HTTPException(status_code=502, detail=f"WaSender network error: {e}")
    if r.status_code == 401:
        raise HTTPException(status_code=502, detail="WaSender: invalid API key")
    if r.status_code == 422:
        try:
            body = r.json()
        except Exception:
            body = {"message": r.text[:200]}
        raise HTTPException(status_code=422, detail=f"WaSender validation: {body.get('message') or body}")
    if r.status_code == 429:
        raise HTTPException(status_code=429, detail="WaSender rate limit — please retry in a few seconds")
    if r.status_code >= 500:
        raise HTTPException(status_code=502, detail=f"WaSender upstream error {r.status_code}")
    try:
        return r.json()
    except Exception:
        return {"success": True, "raw": r.text[:200]}


async def _log_message(clinic_id: str, patient_id: Optional[str], phone: str, msg_type: str,
                       payload: Dict[str, Any], response: Dict[str, Any], sent_by: Optional[str]):
    doc = {
        "clinic_id": clinic_id,
        "patient_id": patient_id,
        "phone": phone,
        "type": msg_type,
        "payload": payload,
        "response": response,
        "success": bool(response.get("success", True)) if isinstance(response, dict) else False,
        "sent_by": sent_by,
        "sent_at": datetime.now(timezone.utc).isoformat(),
        "provider": "wasender",
    }
    try:
        await db.whatsapp_messages.insert_one(doc)
    except Exception as e:
        logger.warning(f"Failed to log whatsapp message: {e}")


async def send_text(clinic_id: str, patient_id: Optional[str], phone: str, text: str, msg_type: str, sent_by: Optional[str] = None) -> Dict[str, Any]:
    """Reusable helper: send plain text (with URL support via WhatsApp link preview)."""
    to = _normalize_indian_phone(phone)
    payload = {"to": to, "text": text}
    resp = await _wasender_send(payload)
    await _log_message(clinic_id, patient_id, to, msg_type, payload, resp, sent_by)
    return resp


async def send_document(clinic_id: str, patient_id: Optional[str], phone: str, document_url: str,
                        caption: Optional[str], msg_type: str, sent_by: Optional[str] = None) -> Dict[str, Any]:
    to = _normalize_indian_phone(phone)
    payload: Dict[str, Any] = {"to": to, "documentUrl": document_url}
    if caption:
        payload["text"] = caption
    resp = await _wasender_send(payload)
    await _log_message(clinic_id, patient_id, to, msg_type, payload, resp, sent_by)
    return resp


# ----------------------- Public status + generic send endpoints -----------------------
@api_router.get("/whatsapp/status")
async def whatsapp_status(user: dict = Depends(get_current_user)):
    return {
        "provider": "wasender",
        "configured": _wasender_configured(),
        "base_url": WASENDER_BASE_URL,
    }


class SendTextBody(BaseModel):
    phone: str
    text: str
    patient_id: Optional[str] = None
    type: Optional[str] = "manual"


@api_router.post("/whatsapp/send-text")
async def whatsapp_send_text(body: SendTextBody, user: dict = Depends(get_current_user)):
    if user["clinic_id"] == "super":
        raise HTTPException(status_code=400, detail="Super admin has no clinic")
    if len(body.text) > 4000:
        raise HTTPException(status_code=400, detail="Message too long")
    return await send_text(
        clinic_id=user["clinic_id"],
        patient_id=body.patient_id,
        phone=body.phone,
        text=body.text,
        msg_type=body.type or "manual",
        sent_by=user.get("user_id"),
    )


# ----------------------- Domain-specific one-tap sends -----------------------
async def _clinic_name(clinic_id: str) -> str:
    c = await db.clinics.find_one({"clinic_id": clinic_id}, {"_id": 0, "name": 1})
    return (c or {}).get("name") or "our clinic"


async def _public_share_link(request_origin: str, share_path: str) -> str:
    origin = (request_origin or "").rstrip("/")
    if not origin:
        return share_path
    return f"{origin}{share_path}"


class SendInvoiceBody(BaseModel):
    origin: Optional[str] = None  # e.g. window.location.origin — used to build patient-facing share link


@api_router.post("/whatsapp/invoice/{invoice_id}")
async def whatsapp_send_invoice(invoice_id: str, body: SendInvoiceBody, user: dict = Depends(get_current_user)):
    if user["clinic_id"] == "super":
        raise HTTPException(status_code=400, detail="Super admin has no clinic")
    inv = await db.invoices.find_one({"invoice_id": invoice_id, "clinic_id": user["clinic_id"]}, {"_id": 0})
    if not inv:
        raise HTTPException(status_code=404, detail="Invoice not found")
    patient = await db.patients.find_one({"patient_id": inv.get("patient_id")}, {"_id": 0}) if inv.get("patient_id") else None
    phone = (patient or {}).get("phone") or ""
    if not phone:
        raise HTTPException(status_code=400, detail="Patient phone number missing")

    clinic_name = await _clinic_name(user["clinic_id"])
    share_link = ""
    if inv.get("share_token"):
        share_path = f"/api/invoices/public/{inv['share_token']}"
        share_link = await _public_share_link(body.origin or "", share_path)
    amount = inv.get("total") or inv.get("amount") or 0
    token_line = f"\nYour token #: {inv['token_number']}" if inv.get("token_number") else ""
    text = (
        f"Hello {inv.get('patient_name', '')},\n\n"
        f"Here's your invoice from {clinic_name} for ₹{amount:,.0f}."
        f"{token_line}\n\n"
        + (f"View / download: {share_link}\n\n" if share_link else "")
        + f"Thank you for choosing {clinic_name}."
    )
    return await send_text(
        clinic_id=user["clinic_id"],
        patient_id=inv.get("patient_id"),
        phone=phone,
        text=text,
        msg_type="invoice_share",
        sent_by=user.get("user_id"),
    )


class SendPrescriptionBody(BaseModel):
    origin: Optional[str] = None
    attach_pdf: bool = False   # try to send the PDF as a document attachment


@api_router.post("/whatsapp/prescription/{prescription_id}")
async def whatsapp_send_prescription(prescription_id: str, body: SendPrescriptionBody, user: dict = Depends(get_current_user)):
    if user["clinic_id"] == "super":
        raise HTTPException(status_code=400, detail="Super admin has no clinic")
    presc = await db.prescriptions.find_one({"prescription_id": prescription_id, "clinic_id": user["clinic_id"]}, {"_id": 0})
    if not presc:
        raise HTTPException(status_code=404, detail="Prescription not found")
    patient = await db.patients.find_one({"patient_id": presc.get("patient_id")}, {"_id": 0}) if presc.get("patient_id") else None
    phone = (patient or {}).get("phone") or ""
    if not phone:
        raise HTTPException(status_code=400, detail="Patient phone number missing")

    clinic_name = await _clinic_name(user["clinic_id"])
    origin = (body.origin or "").rstrip("/")
    # Patients aren't logged in — the link must hit the public token-based PDF route.
    if not presc.get("share_token"):
        share_token = secrets.token_urlsafe(16)
        await db.prescriptions.update_one({"prescription_id": prescription_id}, {"$set": {"share_token": share_token}})
        presc["share_token"] = share_token
    pdf_link = f"{origin}/api/public/prescription/{presc['share_token']}/pdf" if origin else ""
    diagnosis_line = f"\nDiagnosis: {presc.get('diagnosis')}" if presc.get("diagnosis") else ""
    caption = (
        f"Hello {(patient or {}).get('name', '')},\n\n"
        f"Please find your prescription from {clinic_name}.{diagnosis_line}\n\n"
        f"Take care!"
    )
    if body.attach_pdf and pdf_link:
        return await send_document(
            clinic_id=user["clinic_id"],
            patient_id=presc.get("patient_id"),
            phone=phone,
            document_url=pdf_link,
            caption=caption,
            msg_type="prescription_share",
            sent_by=user.get("user_id"),
        )
    # Otherwise send the caption + a link (WhatsApp will show preview)
    text = caption + (f"\n\nView: {pdf_link}" if pdf_link else "")
    return await send_text(
        clinic_id=user["clinic_id"],
        patient_id=presc.get("patient_id"),
        phone=phone,
        text=text,
        msg_type="prescription_share",
        sent_by=user.get("user_id"),
    )


class SendAppointmentReminderBody(BaseModel):
    appointment_id: str


@api_router.post("/whatsapp/appointment-reminder")
async def whatsapp_send_appointment_reminder(body: SendAppointmentReminderBody, user: dict = Depends(get_current_user)):
    if user["clinic_id"] == "super":
        raise HTTPException(status_code=400, detail="Super admin has no clinic")
    appt = await db.appointments.find_one({"appointment_id": body.appointment_id, "clinic_id": user["clinic_id"]}, {"_id": 0})
    if not appt:
        raise HTTPException(status_code=404, detail="Appointment not found")
    patient = await db.patients.find_one({"patient_id": appt.get("patient_id")}, {"_id": 0}) if appt.get("patient_id") else None
    phone = (patient or {}).get("phone") or ""
    if not phone:
        raise HTTPException(status_code=400, detail="Patient phone number missing")

    clinic_name = await _clinic_name(user["clinic_id"])
    dt = f"{appt.get('date', '')} at {appt.get('time_slot', appt.get('time', ''))}".strip()
    text = (
        f"Hello {(patient or {}).get('name', '')},\n\n"
        f"This is a reminder for your appointment at {clinic_name}"
        + (f" on {dt}." if dt else ".")
        + "\n\nReply here if you need to reschedule. See you soon!"
    )
    return await send_text(
        clinic_id=user["clinic_id"],
        patient_id=appt.get("patient_id"),
        phone=phone,
        text=text,
        msg_type="appointment_reminder",
        sent_by=user.get("user_id"),
    )


class SendBookingConfirmBody(BaseModel):
    appointment_id: str


@api_router.post("/whatsapp/booking-confirmation")
async def whatsapp_send_booking_confirmation(body: SendBookingConfirmBody, user: dict = Depends(get_current_user)):
    if user["clinic_id"] == "super":
        raise HTTPException(status_code=400, detail="Super admin has no clinic")
    appt = await db.appointments.find_one({"appointment_id": body.appointment_id, "clinic_id": user["clinic_id"]}, {"_id": 0})
    if not appt:
        raise HTTPException(status_code=404, detail="Appointment not found")
    patient = await db.patients.find_one({"patient_id": appt.get("patient_id")}, {"_id": 0}) if appt.get("patient_id") else None
    phone = (patient or {}).get("phone") or ""
    if not phone:
        raise HTTPException(status_code=400, detail="Patient phone number missing")

    clinic_name = await _clinic_name(user["clinic_id"])
    dt = f"{appt.get('date', '')} at {appt.get('time_slot', appt.get('time', ''))}".strip()
    text = (
        f"Hi {(patient or {}).get('name', '')},\n\n"
        f"Your appointment at {clinic_name} is CONFIRMED"
        + (f" for {dt}." if dt else ".")
        + f"\n\nAppointment ID: {appt.get('appointment_id')}\n\n"
        f"See you soon!\n{clinic_name}"
    )
    return await send_text(
        clinic_id=user["clinic_id"],
        patient_id=appt.get("patient_id"),
        phone=phone,
        text=text,
        msg_type="booking_confirmation",
        sent_by=user.get("user_id"),
    )


class SendTokenBody(BaseModel):
    invoice_id: str


@api_router.post("/whatsapp/token")
async def whatsapp_send_token(body: SendTokenBody, user: dict = Depends(get_current_user)):
    """After a payment in Billing v2, send the patient their queue token via WhatsApp."""
    if user["clinic_id"] == "super":
        raise HTTPException(status_code=400, detail="Super admin has no clinic")
    inv = await db.invoices.find_one({"invoice_id": body.invoice_id, "clinic_id": user["clinic_id"]}, {"_id": 0})
    if not inv:
        raise HTTPException(status_code=404, detail="Invoice not found")
    if not inv.get("token_number"):
        raise HTTPException(status_code=400, detail="No token issued on this invoice")
    patient = await db.patients.find_one({"patient_id": inv.get("patient_id")}, {"_id": 0}) if inv.get("patient_id") else None
    phone = (patient or {}).get("phone") or ""
    if not phone:
        raise HTTPException(status_code=400, detail="Patient phone number missing")
    clinic_name = await _clinic_name(user["clinic_id"])
    text = (
        f"Hi {inv.get('patient_name', '')},\n\n"
        f"Payment received at {clinic_name}. Your token number is:\n\n"
        f"        *#{inv['token_number']}*\n\n"
        f"Please wait to be called. Thank you!"
    )
    return await send_text(
        clinic_id=user["clinic_id"],
        patient_id=inv.get("patient_id"),
        phone=phone,
        text=text,
        msg_type="payment_token",
        sent_by=user.get("user_id"),
    )
