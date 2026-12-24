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
from datetime import datetime, timezone, timedelta
from urllib.parse import urlparse
import hashlib
import httpx
import os
import re
import secrets

# Security (audit High 9): WhatsApp sends from the shared platform number are
# role-gated, Indian-mobile only, length-capped, deduplicated, opt-out aware
# and capped per clinic per rolling 24h (counted from whatsapp_messages).
# Trial clinics keep a generous allowance; platform trial reminders to the
# clinic owner are exempt from quota/dedup/opt-out/feature-switch.
WHATSAPP_MAX_TEXT_LEN = 1500
WHATSAPP_DEDUP_WINDOW = timedelta(minutes=10)
WHATSAPP_DAILY_QUOTA_BY_PLAN = {"trial": 100, "basic": 200, "pro": 500, "hospital": 1000}
WHATSAPP_SENDER_ROLES = ("admin", "doctor", "receptionist", "super_admin")


def _normalize_indian_phone(phone: str) -> str:
    """Normalize an Indian mobile to +91XXXXXXXXXX; reject anything else.

    No international fallback: an arbitrary country code was a spam vector.
    Indian mobiles are 10 digits starting 6-9, optionally prefixed by
    +91 / 91 / 0.
    """
    if not phone:
        raise HTTPException(status_code=400, detail="Missing phone number")
    digits = re.sub(r"\D+", "", phone)
    if digits.startswith("91") and len(digits) == 12:
        digits = digits[2:]
    elif digits.startswith("0") and len(digits) == 11:
        digits = digits[1:]
    if len(digits) == 10 and digits[0] in "6789":
        return f"+91{digits}"
    raise HTTPException(status_code=400, detail="Enter a valid 10-digit Indian mobile number")


async def require_whatsapp_sender(user: dict = Depends(get_current_user)):
    if user.get("role") not in WHATSAPP_SENDER_ROLES:
        raise HTTPException(status_code=403, detail="Your role cannot send WhatsApp messages")
    return user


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


def _dedup_key(phone: str, text: str) -> str:
    return hashlib.sha256(f"{phone}\n{text}".encode("utf-8")).hexdigest()


async def _assert_not_opted_out(clinic_id: str, patient_id: Optional[str], phone: str):
    """Honour opt-out flags where they exist on the patient record.

    Checked by patient_id when given, and also by number, so a manual send
    to an opted-out patient's phone cannot bypass it by omitting patient_id.
    """
    opted_out = {"$or": [{"whatsapp_opt_out": True},
                         {"whatsapp_opt_in": False},
                         {"do_not_contact": True}]}
    if patient_id:
        patient = await db.patients.find_one(
            {"patient_id": patient_id, "clinic_id": clinic_id, **opted_out},
            {"_id": 0, "patient_id": 1})
        if patient:
            raise HTTPException(status_code=403, detail="This patient has opted out of WhatsApp messages")
    last10 = phone[-10:]
    candidates = await db.patients.find(
        {"clinic_id": clinic_id, **opted_out}, {"_id": 0, "phone": 1}).limit(1000).to_list(1000)
    for candidate in candidates:
        if re.sub(r"\D+", "", candidate.get("phone") or "")[-10:] == last10:
            raise HTTPException(status_code=403, detail="This patient has opted out of WhatsApp messages")


async def _assert_send_allowed(clinic_id: str, patient_id: Optional[str], phone: str,
                               text: str, msg_type: str):
    """Feature switch, plan state, daily quota, dedup and opt-out gate.

    Runs inside send_text/send_document so every caller (manual, invoice,
    prescription, reminder, hospital notify) is covered, not just the
    generic endpoint.
    """
    if msg_type == "trial_reminder":
        return  # platform message to the clinic owner, not clinic sending
    await assert_feature_enabled(clinic_id, "whatsapp")
    ent = await get_clinic_entitlements(clinic_id)
    if ent.get("read_only"):
        raise HTTPException(status_code=402, detail=TRIAL_READ_ONLY_DETAIL)
    await _assert_not_opted_out(clinic_id, patient_id, phone)
    now = datetime.now(timezone.utc)
    # Dedup: identical message to the same number within the window.
    duplicate = await db.whatsapp_messages.find_one({
        "clinic_id": clinic_id,
        "phone": phone,
        "dedup_key": _dedup_key(phone, text),
        "success": {"$ne": False},
        "sent_at": {"$gte": (now - WHATSAPP_DEDUP_WINDOW).isoformat()},
    }, {"_id": 0, "sent_at": 1})
    if duplicate:
        raise HTTPException(
            status_code=429,
            detail="This exact message was already sent to this number a few minutes ago")
    # Daily quota: rolling-24h DB count of this clinic's successful sends
    # (platform trial reminders excluded). Count-then-send is not atomic, so
    # a simultaneous burst can overshoot slightly; it still bounds volume.
    quota = ent.get("features",{}).get("whatsapp_daily_quota") or WHATSAPP_DAILY_QUOTA_BY_PLAN.get(ent.get("plan"), 100)
    override = os.environ.get("WHATSAPP_DAILY_QUOTA", "").strip()
    if override.isdigit() and int(override) > 0:
        quota = int(override)
    sent_24h = await db.whatsapp_messages.count_documents({
        "clinic_id": clinic_id,
        "type": {"$ne": "trial_reminder"},
        "success": {"$ne": False},
        "sent_at": {"$gte": (now - timedelta(hours=24)).isoformat()},
    })
    if sent_24h >= quota:
        raise HTTPException(
            status_code=429,
            detail=f"Daily WhatsApp limit reached for your plan ({quota} messages in 24 hours). "
                   "Please try again later or contact support to raise it.")


def _redact_log_payload(payload: Dict[str, Any]) -> Dict[str, Any]:
    """Share tokens are secrets: never persist them in whatsapp_messages.

    Invoice/prescription links and the PDF documentUrl carry the token;
    redact those URLs (and any token-looking path segment) in the log
    copy only — the message actually sent is unchanged."""
    out = dict(payload or {})
    for key in ("documentUrl", "document_url", "media_url"):
        if out.get(key):
            out[key] = "<redacted document link>"
    if out.get("text"):
        out["text"] = re.sub(
            r"https?://\S+/(?:invoice|prescription)/\S+|https?://\S+/api/public/\S+",
            "<redacted secure link>", str(out["text"]))
    return out


async def _log_message(clinic_id: str, patient_id: Optional[str], phone: str, msg_type: str,
                       payload: Dict[str, Any], response: Dict[str, Any], sent_by: Optional[str],
                       dedup_text: str = ""):
    doc = {
        "clinic_id": clinic_id,
        "patient_id": patient_id,
        "phone": phone,
        "type": msg_type,
        "dedup_key": _dedup_key(phone, dedup_text),
        "payload": _redact_log_payload(payload),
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


def _clean_text(text: str) -> str:
    text = (text or "").strip()
    if not text:
        raise HTTPException(status_code=400, detail="Message is empty")
    if len(text) > WHATSAPP_MAX_TEXT_LEN:
        raise HTTPException(status_code=400, detail=f"Message too long (max {WHATSAPP_MAX_TEXT_LEN} characters)")
    return text


async def send_text(clinic_id: str, patient_id: Optional[str], phone: str, text: str, msg_type: str, sent_by: Optional[str] = None) -> Dict[str, Any]:
    """Reusable helper: send plain text (with URL support via WhatsApp link preview)."""
    to = _normalize_indian_phone(phone)
    text = _clean_text(text)
    await _assert_send_allowed(clinic_id, patient_id, to, text, msg_type)
    payload = {"to": to, "text": text}
    resp = await _wasender_send(payload)
    await _log_message(clinic_id, patient_id, to, msg_type, payload, resp, sent_by, dedup_text=text)
    return resp


async def send_document(clinic_id: str, patient_id: Optional[str], phone: str, document_url: str,
                        caption: Optional[str], msg_type: str, sent_by: Optional[str] = None) -> Dict[str, Any]:
    to = _normalize_indian_phone(phone)
    # WaSender fetches this URL server-side: https only, no embedded
    # credentials, so it cannot be pointed at an internal/plain-http target.
    parsed = urlparse(document_url or "")
    if parsed.scheme != "https" or not parsed.netloc or parsed.username or parsed.password:
        raise HTTPException(status_code=400, detail="Document link must be a valid https URL")
    caption = _clean_text(caption) if caption else None
    dedup_text = f"{document_url}\n{caption or ''}"
    await _assert_send_allowed(clinic_id, patient_id, to, dedup_text, msg_type)
    payload: Dict[str, Any] = {"to": to, "documentUrl": document_url}
    if caption:
        payload["text"] = caption
    resp = await _wasender_send(payload)
    await _log_message(clinic_id, patient_id, to, msg_type, payload, resp, sent_by, dedup_text=dedup_text)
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
async def whatsapp_send_text(body: SendTextBody, user: dict = Depends(require_whatsapp_sender)):
    if user["clinic_id"] == "super":
        raise HTTPException(status_code=400, detail="Super admin has no clinic")
    # Length/number/quota/dedup/opt-out are enforced in send_text. The
    # client-supplied type is only a log label: keep it to a safe token and
    # never let it claim a platform type (e.g. trial_reminder) that skips
    # the quota gate.
    msg_type = re.sub(r"[^a-z0-9_-]+", "_", (body.type or "manual").lower())[:40].strip("_") or "manual"
    if msg_type == "trial_reminder":
        msg_type = "manual"
    return await send_text(
        clinic_id=user["clinic_id"],
        patient_id=body.patient_id,
        phone=body.phone,
        text=body.text,
        msg_type=msg_type,
        sent_by=user.get("user_id"),
    )


# ----------------------- Domain-specific one-tap sends -----------------------
async def _clinic_name(clinic_id: str) -> str:
    c = await db.clinics.find_one({"clinic_id": clinic_id}, {"_id": 0, "name": 1})
    return (c or {}).get("name") or "our clinic"


def _safe_origin(request_origin: str) -> str:
    """Client-supplied origin for patient share links: https on a HeDesk host
    only (WHATSAPP_LINK_HOSTS adds hosts, e.g. a custom domain; http only for
    localhost dev), no credentials, no path — so a share token cannot be
    planted on an attacker/plain-http origin via this field. Returns "" for
    anything else, in which case the link is simply omitted."""
    parsed = urlparse((request_origin or "").strip())
    if parsed.username or parsed.password or not parsed.netloc:
        return ""
    if parsed.scheme == "https":
        host = (parsed.hostname or "").lower()
        extra_hosts = {h.strip().lower() for h in os.environ.get("WHATSAPP_LINK_HOSTS", "").split(",") if h.strip()}
        if host == "hedesk.help" or host.endswith(".hedesk.help") or host in extra_hosts:
            return f"https://{parsed.netloc}"
        return ""
    if parsed.scheme == "http" and parsed.hostname in ("localhost", "127.0.0.1"):
        return f"http://{parsed.netloc}"
    return ""


async def _public_share_link(request_origin: str, share_path: str) -> str:
    origin = _safe_origin(request_origin)
    if not origin:
        return ""
    return f"{origin}{share_path}"


class SendInvoiceBody(BaseModel):
    origin: Optional[str] = None  # e.g. window.location.origin — used to build patient-facing share link


@api_router.post("/whatsapp/invoice/{invoice_id}")
async def whatsapp_send_invoice(invoice_id: str, body: SendInvoiceBody, user: dict = Depends(require_whatsapp_sender)):
    if user["clinic_id"] == "super":
        raise HTTPException(status_code=400, detail="Super admin has no clinic")
    inv = await db.invoices.find_one({"invoice_id": invoice_id, "clinic_id": user["clinic_id"]}, {"_id": 0})
    if not inv:
        raise HTTPException(status_code=404, detail="Invoice not found")
    patient = await db.patients.find_one({"patient_id": inv.get("patient_id"), "clinic_id": user["clinic_id"]}, {"_id": 0}) if inv.get("patient_id") else None
    phone = (patient or {}).get("phone") or ""
    if not phone:
        raise HTTPException(status_code=400, detail="Patient phone number missing")

    clinic_name = await _clinic_name(user["clinic_id"])
    share_link = ""
    if inv.get("share_token"):
        share_path = f"/invoice/{inv['share_token']}"  # frontend public page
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
async def whatsapp_send_prescription(prescription_id: str, body: SendPrescriptionBody, user: dict = Depends(require_whatsapp_sender)):
    if user["clinic_id"] == "super":
        raise HTTPException(status_code=400, detail="Super admin has no clinic")
    presc = await db.prescriptions.find_one({"prescription_id": prescription_id, "clinic_id": user["clinic_id"]}, {"_id": 0})
    if not presc:
        raise HTTPException(status_code=404, detail="Prescription not found")
    patient = await db.patients.find_one({"patient_id": presc.get("patient_id"), "clinic_id": user["clinic_id"]}, {"_id": 0}) if presc.get("patient_id") else None
    phone = (patient or {}).get("phone") or ""
    if not phone:
        raise HTTPException(status_code=400, detail="Patient phone number missing")

    clinic_name = await _clinic_name(user["clinic_id"])
    origin = _safe_origin(body.origin or "")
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
    if body.attach_pdf and pdf_link.startswith("https://"):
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


def _appt_dt_text(appt: dict) -> str:
    """Human date/time from date_time (UTC ISO or naive IST), in IST."""
    raw = (appt.get("date_time") or "").strip()
    if raw:
        try:
            dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
            if dt.tzinfo is not None:
                dt = dt.astimezone(timezone(timedelta(hours=5, minutes=30)))
            return dt.strftime("%d %b %Y at %I:%M %p").replace(" 0", " ")
        except ValueError:
            pass
    return f"{appt.get('date', '')} at {appt.get('time_slot', appt.get('time', ''))}".strip(" at")


class SendAppointmentReminderBody(BaseModel):
    appointment_id: str


@api_router.post("/whatsapp/appointment-reminder")
async def whatsapp_send_appointment_reminder(body: SendAppointmentReminderBody, user: dict = Depends(require_whatsapp_sender)):
    if user["clinic_id"] == "super":
        raise HTTPException(status_code=400, detail="Super admin has no clinic")
    appt = await db.appointments.find_one({"appointment_id": body.appointment_id, "clinic_id": user["clinic_id"]}, {"_id": 0})
    if not appt:
        raise HTTPException(status_code=404, detail="Appointment not found")
    patient = await db.patients.find_one({"patient_id": appt.get("patient_id"), "clinic_id": user["clinic_id"]}, {"_id": 0}) if appt.get("patient_id") else None
    phone = (patient or {}).get("phone") or ""
    if not phone:
        raise HTTPException(status_code=400, detail="Patient phone number missing")

    clinic_name = await _clinic_name(user["clinic_id"])
    dt = _appt_dt_text(appt)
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
async def whatsapp_send_booking_confirmation(body: SendBookingConfirmBody, user: dict = Depends(require_whatsapp_sender)):
    if user["clinic_id"] == "super":
        raise HTTPException(status_code=400, detail="Super admin has no clinic")
    appt = await db.appointments.find_one({"appointment_id": body.appointment_id, "clinic_id": user["clinic_id"]}, {"_id": 0})
    if not appt:
        raise HTTPException(status_code=404, detail="Appointment not found")
    patient = await db.patients.find_one({"patient_id": appt.get("patient_id"), "clinic_id": user["clinic_id"]}, {"_id": 0}) if appt.get("patient_id") else None
    phone = (patient or {}).get("phone") or ""
    if not phone:
        raise HTTPException(status_code=400, detail="Patient phone number missing")

    clinic_name = await _clinic_name(user["clinic_id"])
    dt = _appt_dt_text(appt)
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
async def whatsapp_send_token(body: SendTokenBody, user: dict = Depends(require_whatsapp_sender)):
    """After a payment in Billing v2, send the patient their queue token via WhatsApp."""
    if user["clinic_id"] == "super":
        raise HTTPException(status_code=400, detail="Super admin has no clinic")
    inv = await db.invoices.find_one({"invoice_id": body.invoice_id, "clinic_id": user["clinic_id"]}, {"_id": 0})
    if not inv:
        raise HTTPException(status_code=404, detail="Invoice not found")
    if not inv.get("token_number"):
        raise HTTPException(status_code=400, detail="No token issued on this invoice")
    patient = await db.patients.find_one({"patient_id": inv.get("patient_id"), "clinic_id": user["clinic_id"]}, {"_id": 0}) if inv.get("patient_id") else None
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
