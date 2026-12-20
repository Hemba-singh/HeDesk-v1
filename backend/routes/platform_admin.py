"""HeDesk Control Panel API, accessed from the main site's /admin path.

Hard separation from the clinic app:
  * its own cookie (`padmin_token`) and its own session store (`db.admin_sessions`)
  * its own JWT type (`padmin`) — a clinic `access_token` is never accepted here,
    and a panel token is never accepted by the clinic API
  * API access is limited to the main HeDesk domain and trusted local/preview
    environments; panel authentication is separately enforced on every route
  * 30-minute idle timeout, 8-hour hard limit, lockout after repeated failures,
    revoke-all-sessions, and an append-only action log
"""
from core import *  # noqa: F403
from routes.auth import send_email

from datetime import datetime, timezone, timedelta
from fastapi import HTTPException, Depends, Request, Response, Query, APIRouter
from fastapi.responses import StreamingResponse
from typing import Optional, Literal
from pydantic import BaseModel, Field
import io
import csv
import uuid
import asyncio
import secrets
import jwt
import razorpay

# ----------------------- Constants -----------------------
PADMIN_COOKIE = "padmin_token"
PADMIN_JWT_TYPE = "padmin"
IDLE_TIMEOUT_MINUTES = 30
HARD_SESSION_HOURS = 8
IDLE_WARNING_SECONDS = 120          # warn the admin 2 minutes before idle logout
MAX_FAILED_ATTEMPTS = 5
LOCKOUT_MINUTES = 15
ATTEMPT_WINDOW_MINUTES = 15

padmin_router = APIRouter(prefix="/api/padmin", tags=["platform-admin"])


# ----------------------- Host guard -----------------------
def _request_host(request: Request) -> str:
    host = request.headers.get("x-forwarded-host") or request.headers.get("host") or ""
    return host.split(",")[0].split(":")[0].strip().lower()


def is_panel_host(host: str) -> bool:
    """Allow the main site, plus trusted preview and local environments."""
    if not host:
        return False
    if host in ("hedesk.help", "www.hedesk.help"):
        return True
    if host in ("localhost", "127.0.0.1", "testserver"):
        return True
    return host.endswith(".preview.emergentagent.com") or host.endswith(".emergent.host")


async def admin_host_only(request: Request):
    if not is_panel_host(_request_host(request)):
        # 404, not 403 — the panel should look non-existent on the clinic domain
        raise HTTPException(status_code=404, detail="Not Found")


# ----------------------- Session helpers -----------------------
def _client_ip(request: Request) -> str:
    fwd = request.headers.get("x-forwarded-for", "")
    if fwd:
        return fwd.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


def _set_padmin_cookie(response: Response, token: str):
    response.set_cookie(
        key=PADMIN_COOKIE,
        value=token,
        httponly=True,
        secure=True,
        samesite="none",
        max_age=HARD_SESSION_HOURS * 3600,
        path="/",
    )


async def log_admin_action(
    admin: dict,
    action: str,
    request: Optional[Request] = None,
    clinic_id: Optional[str] = None,
    clinic_name: Optional[str] = None,
    entity_type: Optional[str] = None,
    entity_id: Optional[str] = None,
    reason: Optional[str] = None,
    meta: Optional[dict] = None,
):
    """Append-only panel action log. Never raises."""
    try:
        await db.admin_audit_logs.insert_one({
            "log_id": f"alog_{uuid.uuid4().hex[:12]}",
            "action": action,
            "admin_id": (admin or {}).get("user_id"),
            "admin_email": (admin or {}).get("email"),
            "admin_name": (admin or {}).get("name"),
            "clinic_id": clinic_id,
            "clinic_name": clinic_name,
            "entity_type": entity_type,
            "entity_id": entity_id,
            "reason": reason,
            "meta": meta or {},
            "ip": _client_ip(request) if request else None,
            "user_agent": (request.headers.get("user-agent") if request else None),
            "created_at": datetime.now(timezone.utc).isoformat(),
        })
    except Exception as e:  # pragma: no cover
        logger.warning(f"admin audit log failed for {action}: {e}")


async def get_platform_admin(request: Request) -> dict:
    """Panel session: validates the padmin cookie, the session row, the idle
    timeout and the hard limit, then slides `last_seen_at` forward."""
    await admin_host_only(request)
    token = request.cookies.get(PADMIN_COOKIE)
    if not token:
        auth = request.headers.get("X-Padmin-Token", "")
        token = auth or None
    if not token:
        raise HTTPException(status_code=401, detail="Not authenticated")
    try:
        payload = jwt.decode(token, JWT_SECRET, algorithms=[JWT_ALGORITHM])
    except jwt.PyJWTError:
        raise HTTPException(status_code=401, detail="Session expired")
    if payload.get("type") != PADMIN_JWT_TYPE:
        raise HTTPException(status_code=401, detail="Not authenticated")

    session = await db.admin_sessions.find_one({"session_id": payload.get("sid")}, {"_id": 0})
    if not session or session.get("revoked"):
        raise HTTPException(status_code=401, detail="Session ended. Please sign in again.")

    now = datetime.now(timezone.utc)
    hard_expiry = datetime.fromisoformat(session["hard_expires_at"])
    last_seen = datetime.fromisoformat(session["last_seen_at"])
    if now >= hard_expiry:
        await db.admin_sessions.update_one(
            {"session_id": session["session_id"]},
            {"$set": {"revoked": True, "revoked_reason": "hard_limit", "revoked_at": now.isoformat()}},
        )
        raise HTTPException(status_code=401, detail="Session reached its 8-hour limit. Please sign in again.")
    if now - last_seen > timedelta(minutes=IDLE_TIMEOUT_MINUTES):
        await db.admin_sessions.update_one(
            {"session_id": session["session_id"]},
            {"$set": {"revoked": True, "revoked_reason": "idle_timeout", "revoked_at": now.isoformat()}},
        )
        raise HTTPException(status_code=401, detail="Signed out after 30 minutes of inactivity.")

    admin = await db.users.find_one(
        {"user_id": session["admin_id"], "role": "super_admin"}, {"_id": 0, "password_hash": 0}
    )
    if not admin:
        raise HTTPException(status_code=401, detail="Not authenticated")

    await db.admin_sessions.update_one(
        {"session_id": session["session_id"]}, {"$set": {"last_seen_at": now.isoformat()}}
    )
    admin["session"] = {
        "session_id": session["session_id"],
        "hard_expires_at": session["hard_expires_at"],
        "last_seen_at": now.isoformat(),
        "idle_timeout_seconds": IDLE_TIMEOUT_MINUTES * 60,
        "idle_warning_seconds": IDLE_WARNING_SECONDS,
    }
    return admin


# ----------------------- Models -----------------------
class AdminLogin(BaseModel):
    email: str
    password: str


class ReasonBody(BaseModel):
    reason: str = Field(min_length=3, max_length=500)


class PlanChange(ReasonBody):
    plan: Literal["trial", "basic", "pro", "hospital", "cancelled"]
    days: Optional[int] = Field(default=None, ge=1, le=1825)


class ReferralPayout(ReasonBody):
    status: Literal["pending", "paid", "not_eligible"]


class TrialExtend(ReasonBody):
    days: int = Field(ge=1, le=365)


class ManualPayment(BaseModel):
    amount: float = Field(gt=0)
    method: Literal["bank_transfer", "cash", "cheque", "upi", "other"] = "bank_transfer"
    reference: Optional[str] = Field(default=None, max_length=120)
    plan_id: Optional[Literal["basic", "pro", "basic_annual", "pro_annual",
                               "hospital", "hospital_annual"]] = None
    extend_days: int = Field(default=30, ge=0, le=1825)
    note: Optional[str] = Field(default=None, max_length=500)


class FeatureSwitches(BaseModel):
    pharmacy: Optional[bool] = None
    whatsapp: Optional[bool] = None
    templates: Optional[bool] = None
    microsite: Optional[bool] = None
    patient_app: Optional[bool] = None


class ClinicNote(BaseModel):
    note: str = Field(min_length=1, max_length=2000)


class RefundRequest(BaseModel):
    amount: Optional[float] = Field(default=None, gt=0)   # None = full refund
    reason: str = Field(min_length=3, max_length=500)
    idempotency_key: Optional[str] = Field(default=None, max_length=80)


class AlertRecipients(BaseModel):
    emails: list[str] = Field(default_factory=list)


# ----------------------- Alerts -----------------------
async def _alert_recipients() -> list[str]:
    doc = await db.platform_settings.find_one({"key": "alert_recipients"}, {"_id": 0})
    emails = list((doc or {}).get("emails") or [])
    if not emails:
        owner = await db.users.find_one({"role": "super_admin"}, {"_id": 0, "email": 1})
        if owner:
            emails = [owner["email"]]
    return emails


async def send_owner_alert(subject: str, lines: list[str]):
    """Email the platform owner the moment something consequential happens."""
    recipients = await _alert_recipients()
    if not recipients:
        return
    body = "".join(f"<p style='margin:4px 0;color:#334155'>{line}</p>" for line in lines)
    html = (
        "<div style='font-family:ui-sans-serif,system-ui,Arial;max-width:560px'>"
        f"<h2 style='color:#0f172a;margin-bottom:8px'>{subject}</h2>{body}"
        "<hr style='border:0;border-top:1px solid #e2e8f0;margin:24px 0'/>"
        "<p style='color:#94a3b8;font-size:12px'>HeDesk Control Panel · hedesk.help/admin</p></div>"
    )
    for to in recipients:
        await send_email(to, f"[HeDesk] {subject}", html)


# ----------------------- Auth routes -----------------------
@padmin_router.post("/auth/login")
async def padmin_login(payload: AdminLogin, request: Request, response: Response):
    await admin_host_only(request)
    email = payload.email.lower().strip()
    ip = _client_ip(request)
    now = datetime.now(timezone.utc)

    lock = await db.admin_login_locks.find_one({"email": email}, {"_id": 0})
    if lock and datetime.fromisoformat(lock["locked_until"]) > now:
        mins = max(1, int((datetime.fromisoformat(lock["locked_until"]) - now).total_seconds() // 60) + 1)
        await _record_attempt(email, ip, False, request, note="locked")
        raise HTTPException(
            status_code=429,
            detail=f"Too many failed attempts. This account is locked for {mins} more minute(s).",
        )

    user = await db.users.find_one({"email": email})
    valid = bool(user and user.get("password_hash") and verify_password(payload.password, user["password_hash"]))
    is_platform_staff = bool(user and user.get("role") == "super_admin")

    if not valid or not is_platform_staff:
        # Slow brute force down, and never reveal which half was wrong
        await asyncio.sleep(0.7)
        await _record_attempt(email, ip, False, request, note="bad_credentials" if not valid else "not_platform_staff")
        fails = await db.admin_login_attempts.count_documents({
            "email": email,
            "success": False,
            "created_at": {"$gte": (now - timedelta(minutes=ATTEMPT_WINDOW_MINUTES)).isoformat()},
        })
        if fails >= MAX_FAILED_ATTEMPTS:
            await db.admin_login_locks.update_one(
                {"email": email},
                {"$set": {"locked_until": (now + timedelta(minutes=LOCKOUT_MINUTES)).isoformat(),
                          "locked_at": now.isoformat(), "ip": ip}},
                upsert=True,
            )
            await send_owner_alert(
                "Admin sign-in locked after repeated failures",
                [f"Account: <b>{email}</b>", f"Failed attempts: {fails}", f"From IP: {ip}",
                 f"Locked for {LOCKOUT_MINUTES} minutes."],
            )
            raise HTTPException(
                status_code=429,
                detail=f"Too many failed attempts. This account is locked for {LOCKOUT_MINUTES} minutes.",
            )
        raise HTTPException(status_code=401, detail="Invalid email or password")

    session_id = f"asess_{uuid.uuid4().hex[:16]}"
    await db.admin_sessions.insert_one({
        "session_id": session_id,
        "admin_id": user["user_id"],
        "admin_email": email,
        "ip": ip,
        "user_agent": request.headers.get("user-agent", ""),
        "created_at": now.isoformat(),
        "last_seen_at": now.isoformat(),
        "hard_expires_at": (now + timedelta(hours=HARD_SESSION_HOURS)).isoformat(),
        "revoked": False,
    })
    token = jwt.encode(
        {"sub": user["user_id"], "sid": session_id, "type": PADMIN_JWT_TYPE,
         "exp": now + timedelta(hours=HARD_SESSION_HOURS)},
        JWT_SECRET, algorithm=JWT_ALGORITHM,
    )
    _set_padmin_cookie(response, token)
    await db.admin_login_locks.delete_one({"email": email})
    await _record_attempt(email, ip, True, request)
    await log_admin_action(user, "admin.login", request, meta={"ip": ip})
    return {
        "user_id": user["user_id"],
        "email": email,
        "name": user.get("name"),
        "session": {
            "session_id": session_id,
            "idle_timeout_seconds": IDLE_TIMEOUT_MINUTES * 60,
            "idle_warning_seconds": IDLE_WARNING_SECONDS,
            "hard_expires_at": (now + timedelta(hours=HARD_SESSION_HOURS)).isoformat(),
        },
        "token": token,
    }


async def _record_attempt(email: str, ip: str, success: bool, request: Request, note: str = ""):
    try:
        await db.admin_login_attempts.insert_one({
            "email": email,
            "ip": ip,
            "success": success,
            "note": note,
            "user_agent": request.headers.get("user-agent", ""),
            "created_at": datetime.now(timezone.utc).isoformat(),
        })
    except Exception as e:  # pragma: no cover
        logger.warning(f"admin login attempt log failed: {e}")


@padmin_router.get("/auth/me")
async def padmin_me(admin: dict = Depends(get_platform_admin)):
    return {
        "user_id": admin["user_id"],
        "email": admin["email"],
        "name": admin.get("name"),
        "session": admin["session"],
    }


@padmin_router.post("/auth/logout")
async def padmin_logout(request: Request, response: Response):
    await admin_host_only(request)
    token = request.cookies.get(PADMIN_COOKIE) or request.headers.get("X-Padmin-Token")
    if token:
        try:
            payload = jwt.decode(token, JWT_SECRET, algorithms=[JWT_ALGORITHM],
                                 options={"verify_exp": False})
            await db.admin_sessions.update_one(
                {"session_id": payload.get("sid")},
                {"$set": {"revoked": True, "revoked_reason": "logout",
                          "revoked_at": datetime.now(timezone.utc).isoformat()}},
            )
        except jwt.PyJWTError:
            pass
    response.delete_cookie(PADMIN_COOKIE, path="/")
    return {"ok": True}


@padmin_router.get("/auth/sessions")
async def padmin_sessions(admin: dict = Depends(get_platform_admin)):
    rows = await db.admin_sessions.find(
        {"admin_id": admin["user_id"], "revoked": False}, {"_id": 0}
    ).sort("created_at", -1).limit(50).to_list(50)
    for r in rows:
        r["current"] = r["session_id"] == admin["session"]["session_id"]
    return {"items": rows}


@padmin_router.post("/auth/sessions/revoke-all")
async def padmin_revoke_all(request: Request, response: Response, admin: dict = Depends(get_platform_admin)):
    now = datetime.now(timezone.utc).isoformat()
    res = await db.admin_sessions.update_many(
        {"admin_id": admin["user_id"], "revoked": False},
        {"$set": {"revoked": True, "revoked_reason": "revoke_all", "revoked_at": now}},
    )
    await log_admin_action(admin, "admin.sessions.revoke_all", request,
                           meta={"revoked": res.modified_count})
    response.delete_cookie(PADMIN_COOKIE, path="/")
    return {"ok": True, "revoked": res.modified_count}


@padmin_router.get("/auth/login-attempts")
async def padmin_login_attempts(
    limit: int = Query(50, ge=1, le=200), admin: dict = Depends(get_platform_admin)
):
    rows = await db.admin_login_attempts.find({}, {"_id": 0}).sort("created_at", -1).limit(limit).to_list(limit)
    return {"items": rows}
