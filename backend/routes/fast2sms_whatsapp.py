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
  FAST2SMS_API_KEY                 required to send
  FAST2SMS_REMINDER_TEMPLATE_ID    approved reminder template message_id
  FAST2SMS_PHONE_NUMBER_ID         optional sender (virtual number) id
  FAST2SMS_CONFIRMED_TEMPLATE_ID   optional, sent after Confirm tap
  FAST2SMS_RESCHEDULE_TEMPLATE_ID  optional, sent after Reschedule tap
  FAST2SMS_WEBHOOK_SECRET          required (webhook fails closed without it)
  FAST2SMS_BASE_URL                default https://www.fast2sms.com
"""
from core import *
from fastapi import HTTPException, Depends, Request
from typing import Optional, Dict, Any
from datetime import datetime, timezone
import hashlib
import hmac
import httpx
import os
import re
import uuid

from routes.whatsapp import (
    _normalize_indian_phone, _assert_not_opted_out, _assert_send_allowed,
    require_whatsapp_sender,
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


def fast2sms_configured() -> bool:
    return bool(_env("FAST2SMS_API_KEY") and _env("FAST2SMS_REMINDER_TEMPLATE_ID"))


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
                           appointment_id: str) -> Dict[str, Any]:
    """Fast2SMS template body. variables_values is pipe-separated, in order."""
    clean = [re.sub(r"[|\n\r]+", " ", str(v)).strip()[:200] for v in variables]
    body: Dict[str, Any] = {
        "message_id": template_id,
        "numbers": re.sub(r"\D+", "", phone)[-10:],
        "variables_values": "|".join(clean),
        "udf1": appointment_id,
        "udf2": "appointment_reminder",
    }
    phone_number_id = _env("FAST2SMS_PHONE_NUMBER_ID")
    if phone_number_id:
        body["phone_number_id"] = phone_number_id
    return body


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


async def send_appointment_reminder(appointment: dict, clinic_name: str,
                                    sent_by: Optional[str] = None) -> Dict[str, Any]:
    """Send the approved reminder template for one appointment. Logs + stamps it."""
    template_id = _env("FAST2SMS_REMINDER_TEMPLATE_ID")
    if not template_id:
        raise HTTPException(status_code=503,
                            detail="Reminder template not configured (FAST2SMS_REMINDER_TEMPLATE_ID missing)")
    phone = _normalize_indian_phone(appointment.get("patient_phone") or "")
    clinic_id = appointment["clinic_id"]
    date_s, time_s = _fmt_date_time(appointment.get("date_time") or "")
    variables = [appointment.get("patient_name") or "Patient", clinic_name or "your clinic",
                 date_s, time_s]
    dedup_text = f"fast2sms_reminder:{appointment['appointment_id']}:{appointment.get('date_time')}"
    await _assert_send_allowed(clinic_id, appointment.get("patient_id"), phone,
                               dedup_text, "appointment_reminder")
    body = build_template_payload(template_id, phone, variables, appointment["appointment_id"])
    resp = await _fast2sms_send_template(body)
    now = datetime.now(timezone.utc).isoformat()
    await db.whatsapp_messages.insert_one({
        "clinic_id": clinic_id, "patient_id": appointment.get("patient_id"),
        "phone": phone, "type": "appointment_reminder", "provider": "fast2sms",
        "appointment_id": appointment["appointment_id"],
        "dedup_key": hashlib.sha256(f"{phone}\n{dedup_text}".encode()).hexdigest(),
        "payload": {k: v for k, v in body.items()},
        "response": resp, "request_id": resp.get("request_id"),
        "success": True, "sent_by": sent_by, "sent_at": now,
    })
    await db.appointments.update_one(
        {"appointment_id": appointment["appointment_id"], "clinic_id": clinic_id},
        {"$set": {"reminder_sent_at": now, "reminder_provider": "fast2sms",
                  "reminder_request_id": resp.get("request_id"),
                  "confirmation_status": appointment.get("confirmation_status") or "unconfirmed"}})
    return {"ok": True, "provider": "fast2sms", "request_id": resp.get("request_id"),
            "appointment_id": appointment["appointment_id"]}


@api_router.get("/whatsapp/fast2sms/status")
async def fast2sms_status(user: dict = Depends(get_current_user)):
    return {"provider": "fast2sms", "configured": fast2sms_configured(),
            "has_api_key": bool(_env("FAST2SMS_API_KEY")),
            "has_reminder_template": bool(_env("FAST2SMS_REMINDER_TEMPLATE_ID")),
            "has_phone_number_id": bool(_env("FAST2SMS_PHONE_NUMBER_ID")),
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
    ack_template = _env("FAST2SMS_CONFIRMED_TEMPLATE_ID") if info["action"] == "confirm" \
        else _env("FAST2SMS_RESCHEDULE_TEMPLATE_ID") if info["action"] == "reschedule" else ""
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
