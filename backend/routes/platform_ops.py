"""Control panel ops: impersonation, broadcasts, health alerts.

Impersonation: super-admin only (padmin session), reason required,
<=30 minutes, read-only by default, revocable server session checked on
every clinic-API request (see core.get_current_user), audit-logged.

Broadcasts: draft -> preview -> explicit confirm -> queued recipients ->
batched send. Segments only (no arbitrary lists), suspended/cancelled
excluded, per-channel opt-out honoured at queue time AND send time,
24h same-segment cooldown, 500-recipient cap, opt-out link in every
message. Nothing sends from draft creation.

Health alerts: computed live (no login / no patient / payment failed /
trial ending), acknowledge+snooze, manual owner digest.
"""
from core import *  # noqa: F403
from routes.platform_admin import (
    padmin_router, get_platform_admin, log_admin_action, send_owner_alert, ReasonBody,
)
from routes.platform_clinics import (
    clinic_state, trial_ends_at, _parse, _iso, _account_type, _get_clinic_or_404,
    PAID_PLANS, _counts_by_clinic,
)
from routes.auth import send_email
from routes.whatsapp import send_text as whatsapp_send_text

from datetime import datetime, timezone, timedelta
from fastapi import HTTPException, Depends, Request, Response, Query
from fastapi.responses import HTMLResponse
from typing import Optional, Literal
from pydantic import BaseModel, Field
import html as html_lib
import os
import uuid
import asyncio
import jwt

APP_BASE_URL = os.environ.get("APP_BASE_URL", "https://hedesk.help").rstrip("/")
SEGMENTS = ("trial_expiring", "trial", "paid", "hospitals", "clinics", "expired", "all_active")
MAX_BROADCAST_RECIPIENTS = 500
BROADCAST_COOLDOWN_HOURS = 24


# ----------------------- Models -----------------------
class ImpersonateBody(BaseModel):
    reason: str = Field(min_length=3, max_length=500)
    mode: Literal["read_only", "full"] = "read_only"
    minutes: int = Field(default=15, ge=5, le=30)


class BroadcastDraft(BaseModel):
    title: str = Field(min_length=3, max_length=120)
    channel: Literal["email", "whatsapp", "both"] = "email"
    segment: Literal["trial_expiring", "trial", "paid", "hospitals",
                     "clinics", "expired", "all_active"]
    subject: Optional[str] = Field(default=None, max_length=160)
    message: str = Field(min_length=10, max_length=2000)


class BroadcastPreview(BaseModel):
    channel: Literal["email", "whatsapp", "both"] = "email"
    segment: Literal["trial_expiring", "trial", "paid", "hospitals",
                     "clinics", "expired", "all_active"]


class BroadcastConfirm(BaseModel):
    confirm: bool = False
    force: bool = False  # override 24h same-segment cooldown


class BroadcastSend(BaseModel):
    batch: int = Field(default=25, ge=1, le=50)


class OptOutBody(BaseModel):
    email: Optional[bool] = None
    whatsapp: Optional[bool] = None
    reason: str = Field(min_length=3, max_length=500)


class AlertAck(BaseModel):
    note: Optional[str] = Field(default=None, max_length=500)
    snooze_days: int = Field(default=7, ge=1, le=30)


# ----------------------- Shared clinic/contact loading -----------------------
async def _clinics_with_contacts():
    clinics = await db.clinics.find({}, {"_id": 0}).to_list(5000)
    owner_ids = [c.get("owner_id") for c in clinics if c.get("owner_id")]
    owners = {
        u["user_id"]: u
        for u in await db.users.find(
            {"user_id": {"$in": owner_ids}},
            {"_id": 0, "user_id": 1, "email": 1, "name": 1, "phone": 1,
             "broadcast_opt_out_email": 1, "broadcast_opt_out_whatsapp": 1},
        ).to_list(len(owner_ids) + 1)
    } if owner_ids else {}
    for c in clinics:
        owner = owners.get(c.get("owner_id")) or {}
        c["_owner"] = owner
        c["contact_email"] = (c.get("email") or owner.get("email") or "").strip().lower() or None
        c["contact_phone"] = c.get("phone") or owner.get("phone")
        c["owner_name"] = owner.get("name")
        ends = trial_ends_at(c) or _parse(c.get("plan_expires_at"))
        c["_ends"] = ends
        c["_state"] = clinic_state(c)
        c["_days_left"] = (ends - datetime.now(timezone.utc)).days if ends else None
    return clinics


def _in_segment(c: dict, segment: str) -> bool:
    state, plan = c["_state"], c.get("plan", "trial")
    if state in ("suspended", "cancelled"):
        return False
    if segment == "trial_expiring":
        return plan == "trial" and state in ("trial", "expiring") \
            and c["_ends"] is not None \
            and datetime.now(timezone.utc) <= c["_ends"] <= datetime.now(timezone.utc) + timedelta(days=7)
    if segment == "trial":
        return plan == "trial" and state in ("trial", "expiring")
    if segment == "paid":
        return plan in PAID_PLANS and state in ("active", "expiring")
    if segment == "hospitals":
        return _account_type(c) == "hospital" and state != "expired"
    if segment == "clinics":
        return _account_type(c) == "clinic" and state != "expired"
    if segment == "expired":
        return state == "expired"
    if segment == "all_active":
        return state in ("trial", "expiring", "active")
    return False


async def _optout_keys():
    rows = await db.broadcast_optouts.find({}, {"_id": 0}).to_list(10000)
    return {(r.get("clinic_id"), r.get("channel")) for r in rows}


def _opted_out(c: dict, channel: str, optouts: set) -> bool:
    if (c["clinic_id"], channel) in optouts or (c["clinic_id"], "both") in optouts:
        return True
    if c.get(f"broadcast_opt_out_{channel}") or (c.get("_owner") or {}).get(f"broadcast_opt_out_{channel}"):
        return True
    return False


def _mask(value: Optional[str], channel: str) -> Optional[str]:
    if not value:
        return None
    if channel == "email" and "@" in value:
        local, domain = value.split("@", 1)
        return f"{local[:2]}***@{domain}"
    digits = "".join(ch for ch in str(value) if ch.isdigit())
    return f"******{digits[-4:]}" if len(digits) >= 4 else "***"


async def _resolve_recipients(segment: str, channel: str):
    """Eligible recipient rows + exclusion counts for a segment/channel."""
    clinics = await _clinics_with_contacts()
    optouts = await _optout_keys()
    channels = ["email", "whatsapp"] if channel == "both" else [channel]
    rows, excluded = [], {"opted_out": 0, "no_contact": 0}
    segment_clinics = [c for c in clinics if _in_segment(c, segment)]
    for c in segment_clinics:
        for ch in channels:
            to = c["contact_email"] if ch == "email" else c["contact_phone"]
            if _opted_out(c, ch, optouts):
                excluded["opted_out"] += 1
                continue
            if not to:
                excluded["no_contact"] += 1
                continue
            rows.append({
                "clinic_id": c["clinic_id"], "clinic_name": c.get("name"),
                "account_type": _account_type(c), "channel": ch, "to": to,
                "owner_name": c.get("owner_name"), "plan": c.get("plan"),
                "days_left": c["_days_left"],
            })
    return rows, {"segment_clinics": len(segment_clinics), **excluded}


# ----------------------- Impersonation -----------------------
@padmin_router.post("/clinics/{clinic_id}/impersonate")
async def padmin_impersonate(clinic_id: str, body: ImpersonateBody, request: Request,
                             response: Response, admin: dict = Depends(get_platform_admin)):
    clinic = await _get_clinic_or_404(clinic_id)
    if clinic_id == "super":
        raise HTTPException(status_code=400, detail="Cannot impersonate the platform account")
    target = None
    if clinic.get("owner_id"):
        target = await db.users.find_one(
            {"user_id": clinic["owner_id"]}, {"_id": 0, "password_hash": 0})
    if not target or target.get("clinic_id") != clinic_id:
        target = await db.users.find_one(
            {"clinic_id": clinic_id, "role": {"$in": ["admin", "doctor"]}},
            {"_id": 0, "password_hash": 0}, sort=[("created_at", 1)])
    if not target:
        raise HTTPException(status_code=400, detail="This clinic has no staff account to log in as")
    if target.get("role") == "super_admin":
        raise HTTPException(status_code=403, detail="Cannot impersonate a super admin")

    now = datetime.now(timezone.utc)
    expires = now + timedelta(minutes=body.minutes)
    # One live impersonation per admin: starting a new one ends the old.
    await db.impersonation_sessions.update_many(
        {"admin_id": admin["user_id"], "revoked": False},
        {"$set": {"revoked": True, "revoked_reason": "replaced",
                  "revoked_at": _iso(now)}})
    session_id = f"imp_{uuid.uuid4().hex[:16]}"
    await db.impersonation_sessions.insert_one({
        "session_id": session_id,
        "admin_id": admin["user_id"], "admin_email": admin.get("email"),
        "clinic_id": clinic_id, "clinic_name": clinic.get("name"),
        "target_user_id": target["user_id"], "target_email": target.get("email"),
        "mode": body.mode, "reason": body.reason,
        "created_at": _iso(now), "expires_at": _iso(expires),
        "revoked": False,
        "ip": request.headers.get("x-forwarded-for", "").split(",")[0].strip()
              or (request.client.host if request.client else None),
    })
    token = jwt.encode(
        {"sub": target["user_id"], "email": target.get("email"), "type": "impersonation",
         "sid": session_id, "admin_id": admin["user_id"], "clinic_id": clinic_id,
         "exp": expires},
        JWT_SECRET, algorithm=JWT_ALGORITHM)
    set_auth_cookie(response, token, max_age=body.minutes * 60)
    response.delete_cookie("session_token", path="/")
    await log_admin_action(admin, "clinic.impersonate.start", request, clinic_id=clinic_id,
                           clinic_name=clinic.get("name"), entity_type="impersonation",
                           entity_id=session_id, reason=body.reason,
                           meta={"mode": body.mode, "minutes": body.minutes,
                                 "target_email": target.get("email"),
                                 "expires_at": _iso(expires)})
    if body.mode == "full":
        await send_owner_alert("Full-access impersonation started", [
            f"Clinic: <b>{clinic.get('name')}</b> ({clinic_id})",
            f"Admin: {admin.get('email')}", f"Reason: {body.reason}",
            f"Expires in {body.minutes} minutes. Audit-logged.",
        ])
    return {
        "ok": True, "session_id": session_id, "mode": body.mode,
        "expires_at": _iso(expires), "clinic_name": clinic.get("name"),
        "redirect_to": "/hospital" if _account_type(clinic) == "hospital" else "/dashboard",
    }


@padmin_router.get("/impersonations")
async def padmin_impersonations(admin: dict = Depends(get_platform_admin)):
    rows = await db.impersonation_sessions.find({}, {"_id": 0}) \
        .sort("created_at", -1).limit(50).to_list(50)
    now = datetime.now(timezone.utc)
    for r in rows:
        ends = _parse(r.get("expires_at"))
        r["active"] = bool(not r.get("revoked") and ends and ends > now)
    return {"items": rows}


@padmin_router.post("/impersonations/{session_id}/revoke")
async def padmin_revoke_impersonation(session_id: str, body: ReasonBody, request: Request,
                                      admin: dict = Depends(get_platform_admin)):
    session = await db.impersonation_sessions.find_one({"session_id": session_id}, {"_id": 0})
    if not session:
        raise HTTPException(status_code=404, detail="Impersonation session not found")
    await db.impersonation_sessions.update_one(
        {"session_id": session_id},
        {"$set": {"revoked": True, "revoked_reason": "revoked_by_admin",
                  "revoked_at": _iso(datetime.now(timezone.utc))}})
    await log_admin_action(admin, "clinic.impersonate.revoke", request,
                           clinic_id=session.get("clinic_id"),
                           clinic_name=session.get("clinic_name"),
                           entity_type="impersonation", entity_id=session_id,
                           reason=body.reason)
    return {"ok": True}


# ----------------------- Broadcasts -----------------------
@padmin_router.post("/broadcasts/preview")
async def padmin_broadcast_preview(body: BroadcastPreview,
                                   admin: dict = Depends(get_platform_admin)):
    rows, counts = await _resolve_recipients(body.segment, body.channel)
    by_channel = {"email": 0, "whatsapp": 0}
    for r in rows:
        by_channel[r["channel"]] += 1
    return {
        "segment": body.segment, "channel": body.channel,
        "eligible": len(rows), "by_channel": by_channel, **counts,
        "cap": MAX_BROADCAST_RECIPIENTS,
        "sample": [{"clinic_name": r["clinic_name"], "channel": r["channel"],
                    "to": _mask(r["to"], r["channel"])} for r in rows[:10]],
    }


@padmin_router.post("/broadcasts")
async def padmin_broadcast_create(body: BroadcastDraft, request: Request,
                                  admin: dict = Depends(get_platform_admin)):
    if body.channel in ("email", "both") and not (body.subject or "").strip():
        raise HTTPException(status_code=400, detail="Email broadcasts need a subject")
    now = datetime.now(timezone.utc)
    broadcast_id = f"bcast_{uuid.uuid4().hex[:12]}"
    doc = {
        "broadcast_id": broadcast_id, "title": body.title, "channel": body.channel,
        "segment": body.segment, "subject": (body.subject or "").strip() or None,
        "message": body.message.strip(), "status": "draft",
        "created_by": admin.get("email"), "created_at": _iso(now),
        "counts": {"queued": 0, "sending": 0, "sent": 0, "failed": 0, "cancelled": 0},
    }
    await db.broadcasts.insert_one(dict(doc))
    await log_admin_action(admin, "broadcast.draft.create", request,
                           entity_type="broadcast", entity_id=broadcast_id,
                           meta={"segment": body.segment, "channel": body.channel,
                                 "title": body.title})
    return doc


async def _get_broadcast_or_404(broadcast_id: str) -> dict:
    doc = await db.broadcasts.find_one({"broadcast_id": broadcast_id}, {"_id": 0})
    if not doc:
        raise HTTPException(status_code=404, detail="Broadcast not found")
    return doc


async def _refresh_broadcast_counts(broadcast_id: str) -> dict:
    rows = await db.broadcast_recipients.aggregate([
        {"$match": {"broadcast_id": broadcast_id}},
        {"$group": {"_id": "$status", "n": {"$sum": 1}}},
    ]).to_list(10)
    counts = {"queued": 0, "sending": 0, "sent": 0, "failed": 0, "cancelled": 0}
    for r in rows:
        if r["_id"] in counts:
            counts[r["_id"]] = r["n"]
    await db.broadcasts.update_one({"broadcast_id": broadcast_id}, {"$set": {"counts": counts}})
    return counts


@padmin_router.get("/broadcasts")
async def padmin_broadcasts(admin: dict = Depends(get_platform_admin)):
    rows = await db.broadcasts.find({}, {"_id": 0}).sort("created_at", -1).limit(50).to_list(50)
    return {"items": rows}


@padmin_router.get("/broadcasts/{broadcast_id}")
async def padmin_broadcast_detail(broadcast_id: str, admin: dict = Depends(get_platform_admin)):
    doc = await _get_broadcast_or_404(broadcast_id)
    recipients = await db.broadcast_recipients.find(
        {"broadcast_id": broadcast_id}, {"_id": 0}).sort("created_at", 1).limit(500).to_list(500)
    for r in recipients:
        r["to"] = _mask(r.get("to"), r.get("channel"))
    return {**doc, "recipients": recipients}


@padmin_router.post("/broadcasts/{broadcast_id}/confirm")
async def padmin_broadcast_confirm(broadcast_id: str, body: BroadcastConfirm,
                                   request: Request, admin: dict = Depends(get_platform_admin)):
    doc = await _get_broadcast_or_404(broadcast_id)
    if doc["status"] != "draft":
        return {"ok": True, "status": doc["status"], "counts": doc.get("counts"),
                "note": "Already confirmed; not queued twice."}
    if not body.confirm:
        raise HTTPException(status_code=400,
                            detail="Set confirm=true after reviewing the preview. Nothing was queued.")
    now = datetime.now(timezone.utc)
    if not body.force:
        recent = await db.broadcasts.find_one({
            "broadcast_id": {"$ne": broadcast_id}, "segment": doc["segment"],
            "channel": doc["channel"],
            "status": {"$in": ["queued", "sending", "sent", "partially_sent"]},
            "confirmed_at": {"$gte": _iso(now - timedelta(hours=BROADCAST_COOLDOWN_HOURS))},
        }, {"_id": 0, "broadcast_id": 1, "confirmed_at": 1})
        if recent:
            raise HTTPException(
                status_code=409,
                detail=f"A {doc['segment']} {doc['channel']} broadcast was already queued in the "
                       f"last {BROADCAST_COOLDOWN_HOURS}h. Re-send with force=true only if intentional.")
    rows, counts = await _resolve_recipients(doc["segment"], doc["channel"])
    if not rows:
        raise HTTPException(status_code=400, detail="No eligible recipients (all opted out or no contact).")
    if len(rows) > MAX_BROADCAST_RECIPIENTS:
        raise HTTPException(status_code=400,
                            detail=f"{len(rows)} recipients exceeds the {MAX_BROADCAST_RECIPIENTS} cap. Narrow the segment.")
    await db.broadcast_recipients.insert_many([{
        "recipient_id": f"brec_{uuid.uuid4().hex[:12]}",
        "broadcast_id": broadcast_id, **r,
        "status": "queued", "attempts": 0, "created_at": _iso(now),
    } for r in rows])
    await db.broadcasts.update_one({"broadcast_id": broadcast_id}, {"$set": {
        "status": "queued", "confirmed_at": _iso(now), "confirmed_by": admin.get("email"),
        "excluded": counts,
    }})
    await _refresh_broadcast_counts(broadcast_id)
    await log_admin_action(admin, "broadcast.confirm", request, entity_type="broadcast",
                           entity_id=broadcast_id,
                           meta={"segment": doc["segment"], "channel": doc["channel"],
                                 "recipients": len(rows), "excluded": counts,
                                 "force": body.force})
    return {"ok": True, "status": "queued", "recipients": len(rows), "excluded": counts}


def _optout_token(clinic_id: str, channel: str) -> str:
    return jwt.encode(
        {"type": "broadcast_optout", "clinic_id": clinic_id, "channel": channel,
         "exp": datetime.now(timezone.utc) + timedelta(days=90)},
        JWT_SECRET, algorithm=JWT_ALGORITHM)


def _render(template: str, r: dict) -> str:
    text = template
    for key, value in {
        "{clinic_name}": r.get("clinic_name") or "your clinic",
        "{owner_name}": r.get("owner_name") or "there",
        "{days_left}": str(r["days_left"]) if r.get("days_left") is not None else "",
        "{plan}": str(r.get("plan") or ""),
    }.items():
        text = text.replace(key, value)
    return text


@padmin_router.post("/broadcasts/{broadcast_id}/send")
async def padmin_broadcast_send(broadcast_id: str, body: BroadcastSend, request: Request,
                                admin: dict = Depends(get_platform_admin)):
    doc = await _get_broadcast_or_404(broadcast_id)
    if doc["status"] == "draft":
        raise HTTPException(status_code=400, detail="Confirm the draft first; drafts never send.")
    if doc["status"] in ("sent", "cancelled"):
        return {"ok": True, "status": doc["status"], "counts": doc.get("counts")}
    await db.broadcasts.update_one({"broadcast_id": broadcast_id}, {"$set": {"status": "sending"}})
    optouts = await _optout_keys()
    sent = failed = skipped = 0
    for _ in range(body.batch):
        # Atomic claim so two admins / double-clicks never double-send.
        r = await db.broadcast_recipients.find_one_and_update(
            {"broadcast_id": broadcast_id, "status": "queued"},
            {"$set": {"status": "sending"}, "$inc": {"attempts": 1}},
            return_document=True)
        if not r:
            break
        clinic = await db.clinics.find_one({"clinic_id": r["clinic_id"]}, {"_id": 0}) or {}
        owner = await db.users.find_one({"user_id": clinic.get("owner_id")}, {"_id": 0}) or {}
        probe = {**clinic, "_owner": owner}
        if clinic.get("suspended") or _opted_out(probe, r["channel"], optouts):
            await db.broadcast_recipients.update_one(
                {"recipient_id": r["recipient_id"]},
                {"$set": {"status": "cancelled", "error": "opted_out_or_suspended_at_send"}})
            skipped += 1
            continue
        text = _render(doc["message"], r)
        optout_url = f"{APP_BASE_URL}/api/broadcast/opt-out?token={_optout_token(r['clinic_id'], r['channel'])}"
        try:
            if r["channel"] == "email":
                body_html = "".join(
                    f"<p style='margin:4px 0;color:#334155'>{html_lib.escape(line)}</p>"
                    for line in text.splitlines() if line.strip())
                html = (f"<div style='font-family:ui-sans-serif,system-ui,Arial;max-width:560px'>"
                        f"{body_html}<hr style='border:0;border-top:1px solid #e2e8f0;margin:24px 0'/>"
                        f"<p style='color:#94a3b8;font-size:12px'>HeDesk · hedesk.help<br/>"
                        f"<a href='{optout_url}'>Unsubscribe from HeDesk updates</a></p></div>")
                result = await send_email(r["to"], _render(doc.get("subject") or "HeDesk update", r), html)
                if result is None:
                    raise HTTPException(status_code=503,
                                        detail="Email not configured or send failed (check Resend)")
            else:
                await whatsapp_send_text(
                    clinic_id=r["clinic_id"], patient_id=None, phone=r["to"],
                    text=f"{text}\n\n— HeDesk (hedesk.help)\nStop updates: {optout_url}",
                    msg_type="broadcast", sent_by=admin.get("user_id"))
            await db.broadcast_recipients.update_one(
                {"recipient_id": r["recipient_id"]},
                {"$set": {"status": "sent", "sent_at": _iso(datetime.now(timezone.utc))},
                 "$unset": {"error": ""}})
            sent += 1
        except HTTPException as e:
            if e.status_code == 429:
                # Provider rate limit: requeue this row and stop the batch.
                await db.broadcast_recipients.update_one(
                    {"recipient_id": r["recipient_id"]}, {"$set": {"status": "queued"}})
                break
            await db.broadcast_recipients.update_one(
                {"recipient_id": r["recipient_id"]},
                {"$set": {"status": "failed", "error": str(e.detail)[:300]}})
            failed += 1
        await asyncio.sleep(0.2)  # gentle pacing, no blast
    counts = await _refresh_broadcast_counts(broadcast_id)
    if counts["queued"] or counts["sending"]:
        status = "queued" if counts["queued"] else "sending"
    elif counts["failed"] and counts["sent"]:
        status = "partially_sent"
    elif counts["failed"]:
        status = "failed"
    else:
        status = "sent"
    await db.broadcasts.update_one({"broadcast_id": broadcast_id}, {"$set": {"status": status}})
    await log_admin_action(admin, "broadcast.send.batch", request, entity_type="broadcast",
                           entity_id=broadcast_id,
                           meta={"sent": sent, "failed": failed, "skipped": skipped,
                                 "status": status, "counts": counts})
    return {"ok": True, "status": status, "sent": sent, "failed": failed,
            "skipped": skipped, "counts": counts}


@padmin_router.post("/broadcasts/{broadcast_id}/cancel")
async def padmin_broadcast_cancel(broadcast_id: str, body: ReasonBody, request: Request,
                                  admin: dict = Depends(get_platform_admin)):
    doc = await _get_broadcast_or_404(broadcast_id)
    res = await db.broadcast_recipients.update_many(
        {"broadcast_id": broadcast_id, "status": "queued"},
        {"$set": {"status": "cancelled", "error": "cancelled_by_admin"}})
    await db.broadcasts.update_one({"broadcast_id": broadcast_id}, {"$set": {"status": "cancelled"}})
    await _refresh_broadcast_counts(broadcast_id)
    await log_admin_action(admin, "broadcast.cancel", request, entity_type="broadcast",
                           entity_id=broadcast_id, reason=body.reason,
                           meta={"cancelled_queued": res.modified_count})
    return {"ok": True, "cancelled_queued": res.modified_count}


@padmin_router.put("/clinics/{clinic_id}/broadcast-opt-out")
async def padmin_set_optout(clinic_id: str, body: OptOutBody, request: Request,
                            admin: dict = Depends(get_platform_admin)):
    clinic = await _get_clinic_or_404(clinic_id)
    changes = {}
    for channel in ("email", "whatsapp"):
        value = getattr(body, channel)
        if value is not None:
            changes[f"broadcast_opt_out_{channel}"] = value
            if value:
                await db.broadcast_optouts.update_one(
                    {"clinic_id": clinic_id, "channel": channel},
                    {"$set": {"clinic_id": clinic_id, "channel": channel,
                              "source": "admin", "created_at": _iso(datetime.now(timezone.utc))}},
                    upsert=True)
            else:
                await db.broadcast_optouts.delete_many(
                    {"clinic_id": clinic_id, "channel": {"$in": [channel, "both"]}})
    if not changes:
        raise HTTPException(status_code=400, detail="No opt-out changes supplied")
    await db.clinics.update_one({"clinic_id": clinic_id}, {"$set": changes})
    await log_admin_action(admin, "clinic.broadcast_opt_out.update", request,
                           clinic_id=clinic_id, clinic_name=clinic.get("name"),
                           reason=body.reason, meta=changes)
    return {"ok": True, **changes}


@api_router.get("/broadcast/opt-out")
async def broadcast_opt_out(token: str = Query(...)):
    """Public signed unsubscribe link from every broadcast message."""
    try:
        payload = jwt.decode(token, JWT_SECRET, algorithms=[JWT_ALGORITHM])
    except jwt.PyJWTError:
        return HTMLResponse("<p>This unsubscribe link is invalid or expired.</p>", status_code=400)
    if payload.get("type") != "broadcast_optout":
        return HTMLResponse("<p>This unsubscribe link is invalid.</p>", status_code=400)
    clinic_id, channel = payload.get("clinic_id"), payload.get("channel")
    if channel not in ("email", "whatsapp", "both") or not clinic_id:
        return HTMLResponse("<p>This unsubscribe link is invalid.</p>", status_code=400)
    channels = ["email", "whatsapp"] if channel == "both" else [channel]
    for ch in channels:
        await db.broadcast_optouts.update_one(
            {"clinic_id": clinic_id, "channel": ch},
            {"$set": {"clinic_id": clinic_id, "channel": ch, "source": "unsubscribe_link",
                      "created_at": _iso(datetime.now(timezone.utc))}},
            upsert=True)
        await db.clinics.update_one(
            {"clinic_id": clinic_id}, {"$set": {f"broadcast_opt_out_{ch}": True}})
    return HTMLResponse(
        "<div style='font-family:system-ui;max-width:480px;margin:40px auto'>"
        "<h2>Unsubscribed</h2><p>You will no longer receive HeDesk update "
        f"messages on {channel}. Account and billing emails are unaffected.</p></div>")


# ----------------------- Health alerts -----------------------
ALERT_TYPES = ("no_login", "no_patient", "payment_failed", "trial_ending")


async def _compute_health_alerts(include_acked: bool = False):
    now = datetime.now(timezone.utc)
    clinics = await _clinics_with_contacts()
    ids = [c["clinic_id"] for c in clinics]
    patient_counts = await _counts_by_clinic(db.patients, ids) if ids else {}
    # Last staff login per clinic (fallback: clinic signup for legacy rows)
    last_login = {}
    if ids:
        rows = await db.users.aggregate([
            {"$match": {"clinic_id": {"$in": ids}}},
            {"$group": {"_id": "$clinic_id", "last": {"$max": "$last_login_at"}}},
        ]).to_list(len(ids) + 1)
        last_login = {r["_id"]: _parse(r.get("last")) for r in rows}
    # Failed payments in 30d, suppressed if a later payment succeeded
    failed = {}
    if ids:
        txns = await db.payment_transactions.find(
            {"clinic_id": {"$in": ids},
             "created_at": {"$gte": _iso(now - timedelta(days=30))}},
            {"_id": 0, "clinic_id": 1, "payment_status": 1, "created_at": 1, "amount": 1},
        ).sort("created_at", 1).to_list(10000)
        for t in txns:
            row = failed.setdefault(t["clinic_id"],
                                    {"failed": 0, "last_failed_at": None, "last_paid_at": None})
            if t.get("payment_status") in ("failed", "expired"):
                row["failed"] += 1
                row["last_failed_at"] = t.get("created_at")
            elif t.get("payment_status") == "paid":
                row["last_paid_at"] = t.get("created_at")

    acks = {}
    if not include_acked:
        for a in await db.health_alert_acks.find({}, {"_id": 0}).to_list(10000):
            until = _parse(a.get("snoozed_until"))
            if until and until > now:
                acks[a["alert_key"]] = a

    alerts = []
    for c in clinics:
        if c["_state"] in ("suspended", "cancelled"):
            continue
        cid = c["clinic_id"]
        base = {
            "clinic_id": cid, "clinic_name": c.get("name"),
            "account_type": _account_type(c), "plan": c.get("plan"),
            "state": c["_state"], "contact_email": c["contact_email"],
            "contact_phone": c["contact_phone"], "days_left": c["_days_left"],
        }

        def add(alert_type, severity, detail, action):
            key = f"{cid}:{alert_type}"
            if key in acks:
                return
            alerts.append({**base, "alert_id": key, "type": alert_type,
                           "severity": severity, "detail": detail,
                           "suggested_action": action})

        created = _parse(c.get("created_at"))
        age_days = (now - created).days if created else 0
        seen = last_login.get(cid) or _parse(c.get("last_login_at")) or created
        if c["_state"] in ("trial", "expiring", "active") and seen:
            idle = (now - seen).days
            if idle >= 3:
                add("no_login", "high" if idle >= 7 else "medium",
                    f"No staff login for {idle} days",
                    "WhatsApp/email check-in; offer 10-min setup help")
        if patient_counts.get(cid, 0) == 0 and age_days >= 1 \
                and c["_state"] in ("trial", "expiring", "active"):
            add("no_patient", "high" if age_days >= 3 else "medium",
                f"Signed up {age_days}d ago, still 0 patients",
                "Send onboarding help; impersonate read-only to see where they are stuck")
        f = failed.get(cid)
        if f and f["failed"] and (not f["last_paid_at"]
                                  or (f["last_failed_at"] or "") > f["last_paid_at"]):
            add("payment_failed", "high",
                f"{f['failed']} failed payment(s) in 30d, last {f['last_failed_at']}",
                "Contact owner, share Razorpay link / manual payment option")
        if c.get("plan") == "trial" and c["_ends"] and now <= c["_ends"] <= now + timedelta(days=3):
            add("trial_ending", "high" if c["_days_left"] is not None and c["_days_left"] <= 1 else "medium",
                f"Trial ends in {max(0, c['_days_left'] or 0)} day(s)",
                "Send annual offer (2 months free) + trial-extension if needed")

    order = {"high": 0, "medium": 1, "low": 2}
    alerts.sort(key=lambda a: (order.get(a["severity"], 3), a["type"], a["clinic_name"] or ""))
    summary = {"total": len(alerts),
               "high": sum(1 for a in alerts if a["severity"] == "high"),
               "by_type": {t: sum(1 for a in alerts if a["type"] == t) for t in ALERT_TYPES},
               "clinics_at_risk": len({a["clinic_id"] for a in alerts})}
    return alerts, summary


@padmin_router.get("/health-alerts")
async def padmin_health_alerts(
    alert_type: Optional[str] = Query(None, alias="type"),
    severity: Optional[str] = Query(None),
    include_acked: bool = Query(False),
    admin: dict = Depends(get_platform_admin),
):
    alerts, summary = await _compute_health_alerts(include_acked=include_acked)
    if alert_type in ALERT_TYPES:
        alerts = [a for a in alerts if a["type"] == alert_type]
    if severity in ("high", "medium", "low"):
        alerts = [a for a in alerts if a["severity"] == severity]
    return {"items": alerts, "summary": summary,
            "generated_at": _iso(datetime.now(timezone.utc))}


@padmin_router.post("/health-alerts/{clinic_id}/{alert_type}/acknowledge")
async def padmin_ack_alert(clinic_id: str, alert_type: str, body: AlertAck,
                           request: Request, admin: dict = Depends(get_platform_admin)):
    if alert_type not in ALERT_TYPES:
        raise HTTPException(status_code=400, detail="Unknown alert type")
    clinic = await _get_clinic_or_404(clinic_id)
    now = datetime.now(timezone.utc)
    key = f"{clinic_id}:{alert_type}"
    await db.health_alert_acks.update_one(
        {"alert_key": key},
        {"$set": {"alert_key": key, "clinic_id": clinic_id, "type": alert_type,
                  "note": body.note, "acked_by": admin.get("email"),
                  "acked_at": _iso(now),
                  "snoozed_until": _iso(now + timedelta(days=body.snooze_days))}},
        upsert=True)
    await log_admin_action(admin, "health_alert.acknowledge", request, clinic_id=clinic_id,
                           clinic_name=clinic.get("name"), entity_type="health_alert",
                           entity_id=key, reason=body.note,
                           meta={"snooze_days": body.snooze_days})
    return {"ok": True, "alert_id": key, "snooze_days": body.snooze_days}


@padmin_router.post("/health-alerts/digest")
async def padmin_health_digest(request: Request, force: bool = Query(False),
                               admin: dict = Depends(get_platform_admin)):
    now = datetime.now(timezone.utc)
    last = await db.platform_settings.find_one({"key": "health_digest"}, {"_id": 0})
    if not force and last and _parse(last.get("sent_at")) \
            and _parse(last["sent_at"]) > now - timedelta(hours=1):
        raise HTTPException(status_code=429, detail="Digest already sent in the last hour")
    alerts, summary = await _compute_health_alerts()
    lines = [f"<b>{summary['total']}</b> open alerts · {summary['high']} high · "
             f"{summary['clinics_at_risk']} clinics/hospitals at risk"]
    for a in alerts[:20]:
        lines.append(f"[{a['severity']}] {a['clinic_name']} ({a['account_type']}) — {a['detail']}")
    if len(alerts) > 20:
        lines.append(f"…and {len(alerts) - 20} more in the control panel Health tab.")
    await send_owner_alert("HeDesk health alerts digest", lines)
    await db.platform_settings.update_one(
        {"key": "health_digest"},
        {"$set": {"sent_at": _iso(now), "sent_by": admin.get("email")}}, upsert=True)
    await log_admin_action(admin, "health_alert.digest", request, meta=summary)
    return {"ok": True, "summary": summary}
