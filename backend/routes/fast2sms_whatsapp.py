"""
Fast2SMS official WhatsApp Business API — appointment reminders.

Template send: POST {FAST2SMS_BASE_URL}/dev/whatsapp
  header authorization: $FAST2SMS_API_KEY (env only, never hardcoded)
  body {message_id, phone_number_id?, numbers, variables_values, udf1}
  udf1 carries appointment_id and is returned on webhook events.

Webhook: POST /api/webhook/fast2sms-whatsapp
  Patient taps Confirm / Reschedule / Cancel (or replies that word) ->
  appointment confirmation_status / status updated, tap logged.
  Set FAST2SMS_WEBHOOK_SECRET and the same value as webhook_secret_key
  in the Fast2SMS panel; requests are rejected when it does not match.

Env vars:
  FAST2SMS_API_KEY                 only Fast2SMS env needed to send;
                                   without it reminders/invoice/prescription
                                   fall back to existing WaSender
                                   (WASENDER_API_KEY), reminders then to
                                   existing MSG91 SMS (MSG91_AUTH_KEY +
                                   MSG91_TEMPLATE_ID) if WaSender is absent
  FAST2SMS_REMINDER_TEMPLATE_ID    optional override; default 56224
  FAST2SMS_PHONE_NUMBER_ID         optional sender (virtual number) id
  FAST2SMS_CONFIRMED_TEMPLATE_ID   optional override; default 56248
  FAST2SMS_RESCHEDULE_TEMPLATE_ID  optional override; default 56247
  FAST2SMS_CANCELLED_TEMPLATE_ID   optional override; default 56249
  FAST2SMS_INVOICE_TEMPLATE_ID     optional override; default 56252
      (invoice_payment). No document header. variables_values in order:
      {{1}} patient name, {{2}} clinic/hospital name, {{3}} amount (Rs),
      then the dynamic URL-button suffix (secure share token) for
      https://hedesk.help/invoice/{{suffix}}. Set to 0/off to disable
      Fast2SMS for invoices and use the legacy sender.
  FAST2SMS_PRESCRIPTION_TEMPLATE_ID optional override; default 56255
      (prescription_pdf). Document (PDF) header: media_url is the
      generated letterhead prescription PDF
      (APP_BASE_URL/api/public/prescription/<token>/pdf), attached to
      the WhatsApp message. variables_values: {{1}} patient name,
      {{2}} clinic/hospital name, {{3}} date. Set to 0/off to disable
      Fast2SMS for prescriptions.
  FAST2SMS_PRESCRIPTION_LINK_TEMPLATE_ID optional override; default
      56253 (prescription_ready, dynamic URL button to
      https://hedesk.help/prescription/{{suffix}}). Link fallback used
      while 56255 is pending approval.
  FAST2SMS_WEBHOOK_SECRET          required (webhook fails closed without it)
  FAST2SMS_BASE_URL                default https://www.fast2sms.com
  APP_BASE_URL                     public https origin for secure links
                                   (default https://hedesk.help)

Share tokens in links/media_url are secrets: they are never written to
whatsapp_messages logs (payload is redacted before insert).
"""
from core import *
from fastapi import HTTPException, Depends, Request
from typing import Optional, Dict, Any
from pydantic import BaseModel
from datetime import datetime, timezone
import hashlib
import hmac
import httpx
import os
import re
import secrets
import uuid
from urllib.parse import urlparse

from routes.whatsapp import (
    _normalize_indian_phone, _assert_not_opted_out, _assert_send_allowed,
    require_whatsapp_sender, send_text, send_document, _safe_origin,
    _wasender_configured,
)

ACTIONS = ("confirm", "reschedule", "cancel")
_ACTION_ALIASES = {
    "confirm": "confirm", "confirmed": "confirm", "yes": "confirm",
    "reschedule": "reschedule", "reschedule_requested": "reschedule",
    "change": "reschedule",
    "cancel": "cancel", "cancelled": "cancel", "canceled": "cancel", "no": "cancel",
}


def _env(name: str) -> str:
    return (os.environ.get(name) or "").strip()


# Actual Fast2SMS templates submitted for HeDesk (message_ids are not
# secrets). Env vars override them; 0/off/none disables that template.
DEFAULT_REMINDER_TEMPLATE_ID = "56224"      # appointment_reminder
DEFAULT_CONFIRMED_TEMPLATE_ID = "56248"     # appointment_confirmed_v2
DEFAULT_RESCHEDULE_TEMPLATE_ID = "56247"    # appointment_reschedule
DEFAULT_CANCELLED_TEMPLATE_ID = "56249"     # appointment_cancelled_v2
DEFAULT_INVOICE_TEMPLATE_ID = "56252"       # invoice_payment
DEFAULT_PRESCRIPTION_TEMPLATE_ID = "56255"  # prescription_pdf (document header)
DEFAULT_PRESCRIPTION_LINK_TEMPLATE_ID = "56253"  # prescription_ready (link fallback)


def _template_id(env_name: str, default: str) -> str:
    value = _env(env_name)
    if value.lower() in ("0", "off", "none", "disabled"):
        return ""
    return value or default


def reminder_template_id() -> str:
    return _template_id("FAST2SMS_REMINDER_TEMPLATE_ID", DEFAULT_REMINDER_TEMPLATE_ID)


def ack_template_id(action: str) -> str:
    env, default = {
        "confirm": ("FAST2SMS_CONFIRMED_TEMPLATE_ID", DEFAULT_CONFIRMED_TEMPLATE_ID),
        "reschedule": ("FAST2SMS_RESCHEDULE_TEMPLATE_ID", DEFAULT_RESCHEDULE_TEMPLATE_ID),
        "cancel": ("FAST2SMS_CANCELLED_TEMPLATE_ID", DEFAULT_CANCELLED_TEMPLATE_ID),
    }[action]
    return _template_id(env, default)


def msg91_sms_configured() -> bool:
    return bool(globals().get("MSG91_AUTH_KEY") and globals().get("MSG91_TEMPLATE_ID"))


def active_whatsapp_provider() -> str:
    """What will actually send right now, with no new env vars added."""
    if _env("FAST2SMS_API_KEY"):
        return "fast2sms"
    if _wasender_configured():
        return "wasender"
    return "none"


def invoice_template_id() -> str:
    return _template_id("FAST2SMS_INVOICE_TEMPLATE_ID", DEFAULT_INVOICE_TEMPLATE_ID)


def prescription_template_id() -> str:
    return _template_id("FAST2SMS_PRESCRIPTION_TEMPLATE_ID",
                        DEFAULT_PRESCRIPTION_TEMPLATE_ID)


def prescription_link_template_id() -> str:
    return _template_id("FAST2SMS_PRESCRIPTION_LINK_TEMPLATE_ID",
                        DEFAULT_PRESCRIPTION_LINK_TEMPLATE_ID)


def fast2sms_configured() -> bool:
    # Template ids have code defaults; the API key is the only env needed.
    return bool(_env("FAST2SMS_API_KEY") and reminder_template_id())


def parse_action(text: Any) -> Optional[str]:
    """Map a button title / payload / reply word to confirm|reschedule|cancel."""
    if not isinstance(text, str):
        return None
    key = re.sub(r"[^a-z]+", "_", text.strip().lower()).strip("_")
    if key in _ACTION_ALIASES:
        return _ACTION_ALIASES[key]
    # Button payloads often look like "confirm_apt_abc123" / "apt:cancel"
    for token in key.split("_"):
        if token in _ACTION_ALIASES:
            return _ACTION_ALIASES[token]
    return None


def _walk_strings(obj: Any, keys: tuple) -> list:
    out = []
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k.lower() in keys and isinstance(v, str):
                out.append(v)
            else:
                out.extend(_walk_strings(v, keys))
    elif isinstance(obj, list):
        for v in obj:
            out.extend(_walk_strings(v, keys))
    return out


def extract_webhook(payload: Dict[str, Any]) -> Dict[str, Any]:
    """Normalize Fast2SMS/Meta-shaped webhook payloads.

    Handles Fast2SMS incoming_message {from, body, udf1}, status_update
    {mobile, status, udf1, request_id}, and nested button/interactive
    shapes {button:{text,payload}} / {interactive:{button_reply:{id,title}}}.
    """
    if not isinstance(payload, dict):
        payload = {}
    action = None
    for cand in _walk_strings(payload, ("payload", "button_text", "title", "body", "text", "id")):
        action = parse_action(cand)
        if action:
            break
    phone = ""
    for cand in _walk_strings(payload, ("from", "mobile", "sender", "wa_id", "phone")):
        digits = re.sub(r"\D+", "", cand)
        if len(digits) >= 10:
            phone = digits[-10:]
            break
    udf1 = ""
    for cand in _walk_strings(payload, ("udf1",)):
        udf1 = cand.strip()
        break
    # appointment_id may also ride inside a button payload
    apt_id = udf1 if udf1.startswith("apt_") else ""
    if not apt_id:
        for cand in _walk_strings(payload, ("payload", "id", "udf1", "udf2")):
            m = re.search(r"apt_[A-Za-z0-9]+", cand)
            if m:
                apt_id = m.group(0)
                break
    return {
        "action": action,
        "phone_last10": phone,
        "appointment_id": apt_id,
        "request_id": str(payload.get("request_id") or ""),
        "webhook_type": str(payload.get("webhook_type") or ""),
        "status": str(payload.get("status") or ""),
    }


def build_template_payload(template_id: str, phone: str, variables: list,
                           udf1: str, udf2: str = "appointment_reminder",
                           media_url: Optional[str] = None,
                           document_filename: Optional[str] = None) -> Dict[str, Any]:
    """Fast2SMS template body. variables_values is pipe-separated, in order.

    media_url/document_filename are for templates approved with a document
    (PDF) header — Fast2SMS fetches the public https link server-side.
    """
    clean = [re.sub(r"[|\n\r]+", " ", str(v)).strip()[:400] for v in variables]
    body: Dict[str, Any] = {
        "message_id": template_id,
        "numbers": re.sub(r"\D+", "", phone)[-10:],
        "variables_values": "|".join(clean),
        "udf1": udf1,
        "udf2": udf2,
    }
    phone_number_id = _env("FAST2SMS_PHONE_NUMBER_ID")
    if phone_number_id:
        body["phone_number_id"] = phone_number_id
    if media_url:
        body["media_url"] = media_url
    if document_filename:
        body["document_filename"] = re.sub(r"[^A-Za-z0-9._-]+", "-", document_filename)[:80]
    return body


def _redact_payload(body: Dict[str, Any]) -> Dict[str, Any]:
    """Log-safe copy: variables/media_url carry secure share tokens."""
    out = dict(body)
    if out.get("variables_values"):
        out["variables_values"] = f"<{len(str(out['variables_values']).split('|'))} variables redacted>"
    if out.get("media_url"):
        out["media_url"] = "<redacted document link>"
    return out


def _public_base_url() -> str:
    base = (_env("APP_BASE_URL") or "https://hedesk.help").rstrip("/")
    parsed = urlparse(base)
    if parsed.scheme != "https" or not parsed.netloc or parsed.username or parsed.password:
        raise HTTPException(status_code=503,
                            detail="APP_BASE_URL must be a public https origin for WhatsApp links")
    return base


def _secure_share_token(existing: Optional[str]) -> tuple:
    """(token, changed). 32-byte urlsafe tokens; rotate legacy short ones."""
    if existing and len(existing) >= 32:
        return existing, False
    return secrets.token_urlsafe(32), True


def _fmt_amount(amount: float) -> str:
    return f"{amount:,.2f}".rstrip("0").rstrip(".") if amount % 1 else f"{amount:,.0f}"


def _invoice_amount_due(inv: dict) -> float:
    """Mirror billing._invoice_balance_due (kept local to avoid a cycle)."""
    if inv.get("status") in ("paid", "cancelled"):
        return 0.0
    if inv.get("balance_due") is not None:
        return round(max(float(inv.get("balance_due") or 0), 0), 2)
    total = float(inv.get("total", inv.get("amount", 0)) or 0)
    return round(max(total - float(inv.get("paid_amount") or 0), 0), 2)


def invoice_template_variables(patient_name: str, clinic_name: str,
                               amount: float, token_suffix: str) -> list:
    """56252 invoice_payment: body patient/clinic/amount + button suffix.

    Fast2SMS takes one variables_values slot per variable, including the
    dynamic URL button, so the share token (suffix only, not the full
    https://hedesk.help/invoice/... URL) is the 4th value.
    """
    return [patient_name or "Patient", clinic_name or "your clinic",
            _fmt_amount(amount), token_suffix]


def _fmt_date_only(value: Any) -> str:
    text = str(value or "").strip()
    for fmt in ("%Y-%m-%d", "%Y-%m-%dT%H:%M:%S", "%d/%m/%Y"):
        try:
            return datetime.strptime(text[:19] if "T" in text else text[:10], fmt).strftime("%d %b %Y")
        except ValueError:
            continue
    return text[:10] or datetime.now(timezone.utc).strftime("%d %b %Y")


def prescription_template_variables(patient_name: str, clinic_name: str,
                                    date_value: Any) -> list:
    """56255 prescription_pdf: body patient/clinic/date. The generated
    prescription PDF rides as the document header (media_url), so no
    link/token variable is in the body."""
    return [patient_name or "Patient", clinic_name or "your clinic",
            _fmt_date_only(date_value)]


def prescription_link_template_variables(patient_name: str, clinic_name: str,
                                         date_value: Any, token_suffix: str) -> list:
    """56253 prescription_ready fallback: body patient/clinic/date +
    dynamic URL-button suffix for https://hedesk.help/prescription/{{suffix}}."""
    return [*prescription_template_variables(patient_name, clinic_name, date_value),
            token_suffix]


async def _fast2sms_send_template(body: Dict[str, Any]) -> Dict[str, Any]:
    api_key = _env("FAST2SMS_API_KEY")
    if not api_key:
        raise HTTPException(status_code=503, detail="Fast2SMS not configured (FAST2SMS_API_KEY missing)")
    url = f"{_env('FAST2SMS_BASE_URL') or 'https://www.fast2sms.com'}/dev/whatsapp"
    try:
        async with httpx.AsyncClient(timeout=15.0) as client:
            r = await client.post(url, headers={"authorization": api_key,
                                                "Content-Type": "application/json"}, json=body)
    except httpx.RequestError as e:
        raise HTTPException(status_code=502, detail=f"Fast2SMS network error: {e}")
    try:
        data = r.json()
    except Exception:
        data = {"return": False, "raw": r.text[:200]}
    if r.status_code >= 400 or data.get("return") is False:
        raise HTTPException(status_code=502,
                            detail=f"Fast2SMS send failed: {data.get('errors') or data.get('message') or r.status_code}")
    return data


def _fmt_date_time(date_time: str) -> tuple:
    # Parse to IST wall time first: legacy staff rows are UTC ISO, and
    # formatting those directly would tell the patient a time 5.5h off.
    dt = parse_appointment_datetime(date_time)
    if dt is None:
        return str(date_time)[:10], str(date_time)[11:16]
    return dt.strftime("%d %b %Y"), dt.strftime("%I:%M %p").lstrip("0")


async def _stamp_reminder(appointment: dict, provider: str, request_id=None):
    now = datetime.now(timezone.utc).isoformat()
    await db.appointments.update_one(
        {"appointment_id": appointment["appointment_id"],
         "clinic_id": appointment["clinic_id"]},
        {"$set": {"reminder_sent_at": now, "reminder_provider": provider,
                  "reminder_request_id": request_id,
                  "confirmation_status": appointment.get("confirmation_status") or "unconfirmed"}})
    return now


async def _reminder_via_wasender_or_msg91(appointment: dict, clinic_name: str,
                                          sent_by: Optional[str] = None) -> Dict[str, Any]:
    """No-Fast2SMS path: existing WaSender WhatsApp text (clinic name in
    the message), else existing MSG91 DLT SMS. MSG91 is SMS-only — it
    cannot carry WhatsApp buttons or PDF attachments, so it is used
    only for this plain reminder, never invoice/prescription."""
    phone = _normalize_indian_phone(appointment.get("patient_phone") or "")
    date_s, time_s = _fmt_date_time(appointment.get("date_time") or "")
    if _wasender_configured():
        text = (
            f"Hi {appointment.get('patient_name') or 'Patient'}, reminder from "
            f"{clinic_name or 'your clinic'}. Your appointment is on {date_s} "
            f"at {time_s}. Please reply here if you need to reschedule. Thank you.")
        await send_text(appointment["clinic_id"], appointment.get("patient_id"),
                        phone, text, "appointment_reminder", sent_by=sent_by)
        await _stamp_reminder(appointment, "wasender")
        return {"ok": True, "provider": "wasender",
                "appointment_id": appointment["appointment_id"]}
    if msg91_sms_configured():
        # Same DLT variables as /appointments/sms-reminder.
        await _assert_send_allowed(
            appointment["clinic_id"], appointment.get("patient_id"), phone,
            f"msg91_reminder:{appointment['appointment_id']}:{appointment.get('date_time')}",
            "appointment_reminder")
        result = await send_msg91_sms(_format_msg91_mobile(phone), {
            "name": appointment.get("patient_name") or "Patient",
            "doctor": appointment.get("doctor_name") or "",
            "time": f"{time_s}, {date_s}",
            "clinic": clinic_name or "Clinic",
        })
        if not result.get("ok"):
            raise HTTPException(status_code=502,
                                detail=result.get("message", "MSG91 SMS reminder failed"))
        now = await _stamp_reminder(appointment, "msg91_sms")
        await db.whatsapp_messages.insert_one({
            "clinic_id": appointment["clinic_id"],
            "patient_id": appointment.get("patient_id"), "phone": phone,
            "type": "appointment_reminder", "provider": "msg91_sms",
            "appointment_id": appointment["appointment_id"],
            "dedup_key": hashlib.sha256(
                f"{phone}\nmsg91_reminder:{appointment['appointment_id']}".encode()).hexdigest(),
            "payload": {"channel": "sms"}, "response": {"ok": True},
            "success": True, "sent_by": sent_by, "sent_at": now})
        return {"ok": True, "provider": "msg91_sms",
                "appointment_id": appointment["appointment_id"]}
    raise HTTPException(
        status_code=503,
        detail="WhatsApp not configured: set WASENDER_API_KEY (existing) or "
               "FAST2SMS_API_KEY, or MSG91_AUTH_KEY + MSG91_TEMPLATE_ID for SMS")


async def send_appointment_reminder(appointment: dict, clinic_name: str,
                                    sent_by: Optional[str] = None) -> Dict[str, Any]:
    """Reminder template when Fast2SMS key exists; otherwise WaSender/MSG91.

    No new env vars are required for the fallback: template ids default
    in code, and WaSender/MSG91 reuse their existing keys. Button taps
    (Confirm/Reschedule/Cancel auto-update) need Fast2SMS + webhook
    secret; the WaSender text asks the patient to reply instead."""
    template_id = reminder_template_id()
    if not template_id or not _env("FAST2SMS_API_KEY"):
        return await _reminder_via_wasender_or_msg91(appointment, clinic_name, sent_by)
    phone = _normalize_indian_phone(appointment.get("patient_phone") or "")
    clinic_id = appointment["clinic_id"]
    date_s, time_s = _fmt_date_time(appointment.get("date_time") or "")
    variables = [appointment.get("patient_name") or "Patient", clinic_name or "your clinic",
                 date_s, time_s]
    dedup_text = f"fast2sms_reminder:{appointment['appointment_id']}:{appointment.get('date_time')}"
    await _assert_send_allowed(clinic_id, appointment.get("patient_id"), phone,
                               dedup_text, "appointment_reminder")
    body = build_template_payload(template_id, phone, variables, appointment["appointment_id"])
    try:
        resp = await _fast2sms_send_template(body)
    except HTTPException as exc:
        if not _template_not_approved(exc):
            raise
        logger.warning("appointment_reminder template not approved yet; WaSender/MSG91 fallback")
        return await _reminder_via_wasender_or_msg91(appointment, clinic_name, sent_by)
    now = datetime.now(timezone.utc).isoformat()
    await db.whatsapp_messages.insert_one({
        "clinic_id": clinic_id, "patient_id": appointment.get("patient_id"),
        "phone": phone, "type": "appointment_reminder", "provider": "fast2sms",
        "appointment_id": appointment["appointment_id"],
        "dedup_key": hashlib.sha256(f"{phone}\n{dedup_text}".encode()).hexdigest(),
        "payload": _redact_payload(body),
        "response": resp, "request_id": resp.get("request_id"),
        "success": True, "sent_by": sent_by, "sent_at": now,
    })
    await _stamp_reminder(appointment, "fast2sms", resp.get("request_id"))
    return {"ok": True, "provider": "fast2sms", "request_id": resp.get("request_id"),
            "appointment_id": appointment["appointment_id"]}


@api_router.get("/whatsapp/fast2sms/status")
async def fast2sms_status(user: dict = Depends(get_current_user)):
    return {"provider": "fast2sms", "configured": fast2sms_configured(),
            "active_provider": active_whatsapp_provider(),
            "wasender_configured": _wasender_configured(),
            "msg91_sms_configured": msg91_sms_configured(),
            "has_api_key": bool(_env("FAST2SMS_API_KEY")),
            "has_reminder_template": bool(reminder_template_id()),
            "reminder_template_id": reminder_template_id() or None,
            "confirmed_template_id": ack_template_id("confirm") or None,
            "reschedule_template_id": ack_template_id("reschedule") or None,
            "cancelled_template_id": ack_template_id("cancel") or None,
            "has_phone_number_id": bool(_env("FAST2SMS_PHONE_NUMBER_ID")),
            "has_invoice_template": bool(invoice_template_id()),
            "invoice_template_id": invoice_template_id() or None,
            "has_prescription_template": bool(prescription_template_id()),
            "prescription_template_id": prescription_template_id() or None,
            "prescription_link_template_id": prescription_link_template_id() or None,
            "webhook_path": "/api/webhook/fast2sms-whatsapp"}


@api_router.post("/whatsapp/reminders/{appointment_id}/send")
async def send_reminder(appointment_id: str, user: dict = Depends(require_whatsapp_sender)):
    if user["clinic_id"] == "super":
        raise HTTPException(status_code=400, detail="Super admin has no clinic")
    apt = await db.appointments.find_one(
        {"appointment_id": appointment_id, "clinic_id": user["clinic_id"]}, {"_id": 0})
    if not apt:
        raise HTTPException(status_code=404, detail="Appointment not found")
    if apt.get("status") != "scheduled":
        raise HTTPException(status_code=400, detail="Only scheduled appointments can be reminded")
    clinic = await db.clinics.find_one({"clinic_id": user["clinic_id"]},
                                       {"_id": 0, "name": 1, "clinic_name": 1}) or {}
    return await send_appointment_reminder(
        apt, clinic.get("name") or clinic.get("clinic_name") or "your clinic",
        sent_by=user.get("user_id"))


# ---------------- Invoice payment + prescription button templates ----------------

async def _clinic_display_name(clinic_id: str, branch_id: Optional[str] = None) -> str:
    """Clinic/hospital name for {{2}}; branch appended when it differs."""
    clinic = await db.clinics.find_one({"clinic_id": clinic_id},
                                       {"_id": 0, "name": 1, "clinic_name": 1}) or {}
    name = clinic.get("name") or clinic.get("clinic_name") or "your clinic"
    if branch_id:
        branch = await db.branches.find_one(
            {"branch_id": branch_id, "clinic_id": clinic_id}, {"_id": 0, "name": 1}) or {}
        bname = (branch.get("name") or "").strip()
        if bname and bname.lower() not in name.lower():
            name = f"{name} ({bname})"
    return name


async def _ensure_share_token(collection, id_field: str, doc: dict, clinic_id: str) -> str:
    token, changed = _secure_share_token(doc.get("share_token"))
    if changed:
        # Condition on the old value so a concurrent rotation wins cleanly.
        res = await collection.update_one(
            {id_field: doc[id_field], "clinic_id": clinic_id,
             "share_token": doc.get("share_token")},
            {"$set": {"share_token": token}})
        if not getattr(res, "matched_count", 1):
            fresh = await collection.find_one(
                {id_field: doc[id_field], "clinic_id": clinic_id},
                {"_id": 0, "share_token": 1}) or {}
            token = fresh.get("share_token") or token
    return token


async def _patient_phone(clinic_id: str, patient_id: Optional[str], doc: dict) -> tuple:
    patient = None
    if patient_id:
        patient = await db.patients.find_one(
            {"patient_id": patient_id, "clinic_id": clinic_id}, {"_id": 0})
    phone = (patient or {}).get("phone") or doc.get("patient_phone") or doc.get("phone") or ""
    if not phone:
        raise HTTPException(status_code=400, detail="Patient phone number missing")
    name = (patient or {}).get("name") or doc.get("patient_name") or "Patient"
    return phone, name


async def _send_button_template(*, template_id: str, clinic_id: str,
                                patient_id: Optional[str], phone: str, variables: list,
                                udf1: str, msg_type: str, dedup_text: str,
                                sent_by: Optional[str],
                                media_url: Optional[str] = None,
                                document_filename: Optional[str] = None) -> Dict[str, Any]:
    """Send a template. media_url/document_filename only for templates
    approved with a document header (prescription_pdf 56255 attaches the
    generated PDF); button templates (56252/56253) pass neither."""
    if not template_id:
        raise HTTPException(status_code=503, detail="Template disabled")
    to = _normalize_indian_phone(phone)
    await _assert_send_allowed(clinic_id, patient_id, to, dedup_text, msg_type)
    body = build_template_payload(template_id, to, variables, udf1, udf2=msg_type,
                                  media_url=media_url,
                                  document_filename=document_filename)
    resp = await _fast2sms_send_template(body)
    now = datetime.now(timezone.utc).isoformat()
    await db.whatsapp_messages.insert_one({
        "clinic_id": clinic_id, "patient_id": patient_id, "phone": to,
        "type": msg_type, "provider": "fast2sms",
        "dedup_key": hashlib.sha256(f"{to}\n{dedup_text}".encode()).hexdigest(),
        "payload": _redact_payload(body), "response": resp,
        "request_id": resp.get("request_id"), "success": True,
        "sent_by": sent_by, "sent_at": now})
    return {"ok": True, "provider": "fast2sms", "type": msg_type,
            "template_id": template_id, "request_id": resp.get("request_id")}


def _template_not_approved(exc: HTTPException) -> bool:
    detail = str(getattr(exc, "detail", "") or "").lower()
    return getattr(exc, "status_code", None) == 502 and (
        "not approved" in detail or "invalid" in detail and "template" in detail
        or "message_id" in detail)


class SendDocumentBody(BaseModel):
    origin: Optional[str] = None  # fallback (WaSender) link origin only


@api_router.post("/whatsapp/fast2sms/invoice/{invoice_id}")
async def send_invoice_whatsapp(invoice_id: str, body: SendDocumentBody = None,
                                user: dict = Depends(require_whatsapp_sender)):
    """Invoice payment button (56252 invoice_payment by default).

    Body: patient / clinic / amount; dynamic button suffix is the secure
    share token -> https://hedesk.help/invoice/<token> (view + pay UPI).
    Legacy WaSender text is used only when Fast2SMS is unconfigured
    (no API key), the template is disabled via env, or Meta has not
    approved it yet."""
    if user["clinic_id"] == "super":
        raise HTTPException(status_code=400, detail="Super admin has no clinic")
    inv = await db.invoices.find_one(
        {"invoice_id": invoice_id, "clinic_id": user["clinic_id"]}, {"_id": 0})
    if not inv:
        raise HTTPException(status_code=404, detail="Invoice not found")
    if inv.get("status") == "cancelled":
        raise HTTPException(status_code=400, detail="Cancelled invoice cannot be sent")
    phone, patient_name = await _patient_phone(user["clinic_id"], inv.get("patient_id"), inv)
    clinic_name = await _clinic_display_name(user["clinic_id"], inv.get("branch_id"))
    token = await _ensure_share_token(db.invoices, "invoice_id", inv, user["clinic_id"])
    due = _invoice_amount_due(inv)
    amount = due or float(inv.get("total", inv.get("amount", 0)) or 0)

    async def _legacy():
        origin = _safe_origin((body.origin if body else "") or "") or _public_base_url()
        link = f"{origin}/invoice/{token}"
        text = (f"Hello {patient_name},\n\nHere's your invoice from {clinic_name} "
                f"for \u20b9{_fmt_amount(amount)}.\n\nView / pay: {link}"
                f"\n\nThank you for choosing {clinic_name}.")
        return await send_text(user["clinic_id"], inv.get("patient_id"), phone, text,
                               "invoice_share", sent_by=user.get("user_id"))

    template_id = invoice_template_id()
    if not template_id or not _env("FAST2SMS_API_KEY"):
        return await _legacy()
    # Button base is fixed in the approved template (hedesk.help), so the
    # suffix must be a token on that origin; APP_BASE_URL only guards that
    # we are not minting links for a different deployment.
    _public_base_url()
    try:
        result = await _send_button_template(
            template_id=template_id, clinic_id=user["clinic_id"],
            patient_id=inv.get("patient_id"), phone=phone,
            variables=invoice_template_variables(patient_name, clinic_name, amount, token),
            udf1=invoice_id, msg_type="invoice_payment",
            dedup_text=f"fast2sms_invoice:{invoice_id}:{amount}",
            sent_by=user.get("user_id"))
    except HTTPException as exc:
        if not _template_not_approved(exc):
            raise
        logger.warning("invoice_payment template not approved yet; legacy fallback")
        return await _legacy()
    await db.invoices.update_one(
        {"invoice_id": invoice_id, "clinic_id": user["clinic_id"]},
        {"$set": {"whatsapp_sent_at": datetime.now(timezone.utc).isoformat(),
                  "whatsapp_provider": "fast2sms"}})
    return {**result, "invoice_id": invoice_id, "amount": amount, "balance_due": due}


@api_router.post("/whatsapp/fast2sms/prescription/{prescription_id}")
async def send_prescription_whatsapp(prescription_id: str, body: SendDocumentBody = None,
                                     user: dict = Depends(require_whatsapp_sender)):
    """Prescription PDF attachment (56255 prescription_pdf by default).

    Document header: media_url = generated letterhead PDF
    (APP_BASE_URL/api/public/prescription/<token>/pdf), so the patient
    receives the actual PDF attached in WhatsApp. Body: patient /
    clinic / date. While 56255 is pending approval, falls back to the
    56253 prescription_ready link-button template, then to the legacy
    WaSender PDF document."""
    if user["clinic_id"] == "super":
        raise HTTPException(status_code=400, detail="Super admin has no clinic")
    rx = await db.prescriptions.find_one(
        {"prescription_id": prescription_id, "clinic_id": user["clinic_id"]}, {"_id": 0})
    if not rx:
        raise HTTPException(status_code=404, detail="Prescription not found")
    phone, patient_name = await _patient_phone(user["clinic_id"], rx.get("patient_id"), rx)
    clinic_name = await _clinic_display_name(user["clinic_id"], rx.get("branch_id"))
    token = await _ensure_share_token(db.prescriptions, "prescription_id", rx, user["clinic_id"])
    date_value = rx.get("date") or rx.get("created_at")

    async def _legacy():
        origin = _safe_origin((body.origin if body else "") or "") or _public_base_url()
        pdf_link = f"{origin}/api/public/prescription/{token}/pdf"
        caption = (f"Hello {patient_name},\n\nPlease find your prescription "
                   f"from {clinic_name}.\n\nTake care!")
        if pdf_link.startswith("https://"):
            return await send_document(user["clinic_id"], rx.get("patient_id"), phone,
                                       pdf_link, caption, "prescription_share",
                                       sent_by=user.get("user_id"))
        return await send_text(user["clinic_id"], rx.get("patient_id"), phone,
                               caption + f"\n\nView: {pdf_link}", "prescription_share",
                               sent_by=user.get("user_id"))

    template_id = prescription_template_id()
    if not template_id or not _env("FAST2SMS_API_KEY"):
        return await _legacy()
    base = _public_base_url()
    pdf_url = f"{base}/api/public/prescription/{token}/pdf"
    try:
        result = await _send_button_template(
            template_id=template_id, clinic_id=user["clinic_id"],
            patient_id=rx.get("patient_id"), phone=phone,
            variables=prescription_template_variables(patient_name, clinic_name, date_value),
            udf1=prescription_id, msg_type="prescription_pdf",
            dedup_text=f"fast2sms_prescription_pdf:{prescription_id}",
            sent_by=user.get("user_id"), media_url=pdf_url,
            document_filename=f"Prescription-{prescription_id[-8:]}.pdf")
    except HTTPException as exc:
        if not _template_not_approved(exc):
            raise
        logger.warning("prescription_pdf template not approved yet; link fallback")
        link_id = prescription_link_template_id()
        if not link_id:
            return await _legacy()
        try:
            result = await _send_button_template(
                template_id=link_id, clinic_id=user["clinic_id"],
                patient_id=rx.get("patient_id"), phone=phone,
                variables=prescription_link_template_variables(
                    patient_name, clinic_name, date_value, token),
                udf1=prescription_id, msg_type="prescription_ready",
                dedup_text=f"fast2sms_prescription:{prescription_id}",
                sent_by=user.get("user_id"))
        except HTTPException as exc2:
            if not _template_not_approved(exc2):
                raise
            logger.warning("prescription_ready template not approved yet; legacy fallback")
            return await _legacy()
    await db.prescriptions.update_one(
        {"prescription_id": prescription_id, "clinic_id": user["clinic_id"]},
        {"$set": {"whatsapp_sent_at": datetime.now(timezone.utc).isoformat(),
                  "whatsapp_provider": "fast2sms"}})
    return {**result, "prescription_id": prescription_id}

def _verify_webhook_secret(request: Request):
    secret = _env("FAST2SMS_WEBHOOK_SECRET")
    if not secret:
        # Fail closed: an unauthenticated webhook can cancel appointments.
        raise HTTPException(status_code=503, detail="Webhook secret not configured")
    supplied = (request.headers.get("webhook_secret_key")
                or request.headers.get("x-webhook-secret")
                or request.headers.get("x-fast2sms-secret") or "")
    if not hmac.compare_digest(supplied, secret):
        raise HTTPException(status_code=401, detail="Invalid webhook secret")


async def _find_appointment(info: Dict[str, Any]) -> Optional[dict]:
    if info["appointment_id"]:
        apt = await db.appointments.find_one(
            {"appointment_id": info["appointment_id"]}, {"_id": 0})
        if apt:
            return apt
    if info["phone_last10"]:
        # Fallback: nearest upcoming scheduled appointment for that number.
        now = datetime.now(timezone.utc).isoformat()
        cands = await db.appointments.find(
            {"status": "scheduled", "date_time": {"$gte": now[:10]}}, {"_id": 0}
        ).sort("date_time", 1).limit(200).to_list(200)
        for c in cands:
            if re.sub(r"\D+", "", c.get("patient_phone") or "")[-10:] == info["phone_last10"]:
                return c
    return None


async def apply_patient_action(apt: dict, action: str) -> dict:
    """Confirm keeps the slot; reschedule flags + front-desk task; cancel frees it."""
    now = datetime.now(timezone.utc).isoformat()
    updates: Dict[str, Any] = {"confirmation_status": {
        "confirm": "confirmed", "reschedule": "reschedule_requested",
        "cancel": "cancelled"}[action],
        "confirmation_source": "whatsapp_fast2sms", "confirmation_at": now}
    if action == "cancel":
        updates["status"] = "cancelled"
        updates["cancelled_at"] = now
        updates["cancelled_by"] = "patient_whatsapp"
        if apt.get("queue_status"):
            updates["queue_status"] = "cancelled"
    await db.appointments.update_one(
        {"appointment_id": apt["appointment_id"], "clinic_id": apt["clinic_id"]},
        {"$set": updates})
    if action == "reschedule":
        existing = await db.followups.find_one({
            "clinic_id": apt["clinic_id"], "appointment_id": apt["appointment_id"],
            "status": "pending", "source": "whatsapp_reschedule"}, {"_id": 0})
        if not existing:
            await db.followups.insert_one({
                "followup_id": f"fu_{uuid.uuid4().hex[:12]}",
                "clinic_id": apt["clinic_id"], "patient_id": apt.get("patient_id"),
                "patient_name": apt.get("patient_name") or "",
                "patient_phone": apt.get("patient_phone") or "",
                "doctor_id": apt.get("doctor_id"), "doctor_name": apt.get("doctor_name") or "",
                "branch_id": apt.get("branch_id"),
                "due_date": now[:10], "reason": "Patient asked to reschedule on WhatsApp",
                "notes": "", "status": "pending", "source": "whatsapp_reschedule",
                "source_id": apt["appointment_id"], "appointment_id": apt["appointment_id"],
                "last_reminded_at": None, "reminder_count": 0, "completed_at": None,
                "created_by": None, "created_at": now, "updated_at": now})
    return updates


@api_router.post("/webhook/fast2sms-whatsapp")
async def fast2sms_webhook(request: Request):
    _verify_webhook_secret(request)
    try:
        payload = await request.json()
    except Exception:
        form = await request.form()
        payload = dict(form)
    info = extract_webhook(payload if isinstance(payload, dict) else {})
    now = datetime.now(timezone.utc).isoformat()
    # Always log + 200 quickly; Fast2SMS retries non-200s.
    await db.whatsapp_webhook_events.insert_one({
        "provider": "fast2sms", "received_at": now, **info,
        "payload_keys": sorted(payload.keys()) if isinstance(payload, dict) else []})
    if info["webhook_type"] == "status_update" and info["request_id"]:
        await db.whatsapp_messages.update_one(
            {"request_id": info["request_id"]},
            {"$set": {"delivery_status": info["status"], "delivery_status_at": now}})
        return {"ok": True, "event": "status_update", "status": info["status"]}
    if not info["action"]:
        return {"ok": True, "event": "ignored", "reason": "no confirm/reschedule/cancel action"}
    apt = await _find_appointment(info)
    if apt and info.get("phone_last10"):
        # Sender must be the appointment's own number (known-id spoof guard).
        apt_phone = re.sub(r"\D+", "", apt.get("patient_phone") or "")[-10:]
        if apt_phone and apt_phone != info["phone_last10"]:
            return {"ok": True, "event": "ignored", "reason": "sender phone mismatch"}
    if not apt:
        return {"ok": True, "event": "ignored", "reason": "appointment not found"}
    if apt.get("status") in ("completed", "cancelled"):
        return {"ok": True, "event": "ignored", "reason": f"appointment already {apt['status']}"}
    updates = await apply_patient_action(apt, info["action"])
    # Optional acknowledgement template (confirmed / reschedule help).
    ack_template = ack_template_id(info["action"])
    ack_sent = False
    if ack_template and _env("FAST2SMS_API_KEY"):
        try:
            clinic = await db.clinics.find_one({"clinic_id": apt["clinic_id"]},
                                               {"_id": 0, "name": 1, "clinic_name": 1}) or {}
            date_s, time_s = _fmt_date_time(apt.get("date_time") or "")
            body = build_template_payload(
                ack_template, apt.get("patient_phone") or "",
                [apt.get("patient_name") or "Patient",
                 clinic.get("name") or clinic.get("clinic_name") or "your clinic",
                 date_s, time_s], apt["appointment_id"])
            await _fast2sms_send_template(body)
            ack_sent = True
        except Exception as e:  # ack is best-effort; the update already landed
            logger.warning(f"Fast2SMS ack template failed: {e}")
    return {"ok": True, "event": info["action"], "appointment_id": apt["appointment_id"],
            "confirmation_status": updates["confirmation_status"], "ack_sent": ack_sent}
