"""Auto-generated from server.py refactor — DO NOT manually copy code from server_old.py."""
from core import *
from datetime import datetime, timezone, timedelta
from fastapi import HTTPException, Depends, Request, Response, UploadFile, File, Query
from fastapi.responses import StreamingResponse, Response as FastResponse
import os, uuid, io, csv, re, hmac, hashlib, secrets, asyncio, jwt, bcrypt, requests, resend, razorpay
import html as _html_lib
from typing import Optional, List
from pydantic import BaseModel

# ----------------------- Auth rate limiting -----------------------
# DB-backed so limits survive restarts. Records failed logins and
# signup/forgot-password attempts; rows expire via TTL index on expires_at.
def _client_ip(request: Request) -> str:
    # X-Forwarded-For is only honoured when TRUST_PROXY is set (core.client_ip);
    # otherwise it is client-spoofable and would defeat these rate limits.
    return client_ip(request)


def _is_super_admin(user: dict) -> bool:
    return bool(user) and (user.get("role") == "super_admin" or user.get("is_super_admin") is True)


_SUPER_ADMIN_LOGIN_DETAIL = (
    "Super-admin accounts must sign in via the platform control panel "
    "(adm.hedesk.help), not the clinic login."
)

_dummy_password_hash = None


async def _verify_password_or_dummy(password: str, user) -> bool:
    """Verify against the user's hash, or a dummy hash when there is no user /
    no password, so login timing does not reveal whether an email exists."""
    global _dummy_password_hash
    hashed = (user or {}).get("password_hash")
    if not hashed:
        if _dummy_password_hash is None:
            _dummy_password_hash = await hash_password_async(secrets.token_urlsafe(32))
        hashed = _dummy_password_hash
        await verify_password_async(password, hashed)
        return False
    return await verify_password_async(password, hashed)

async def _auth_attempt_count(scope: str, email: str, ip: str, window_minutes: int) -> int:
    since = (datetime.now(timezone.utc) - timedelta(minutes=window_minutes)).isoformat()
    return await db.auth_attempts.count_documents({
        "scope": scope, "created_at": {"$gte": since},
        "$or": [{"email": email}, {"ip": ip}],
    })

async def _record_auth_attempt(scope: str, email: str, ip: str, ttl_hours: int = 24):
    now = datetime.now(timezone.utc)
    await db.auth_attempts.insert_one({
        "scope": scope, "email": email, "ip": ip,
        "created_at": now.isoformat(),
        "expires_at": now + timedelta(hours=ttl_hours),
    })

async def _account_type_for(user: dict) -> str:
    """Hospital vs clinic for UI routing/branding. Team members created
    before account_type was stored on users fall back to the org record,
    so a hospital's staff never land in the clinic platform."""
    if user.get("account_type") in ("clinic", "hospital"):
        return user["account_type"]
    clinic_id = user.get("clinic_id")
    if clinic_id and clinic_id != "super":
        clinic = await db.clinics.find_one(
            {"clinic_id": clinic_id}, {"_id": 0, "account_type": 1})
        if clinic and clinic.get("account_type") in ("clinic", "hospital"):
            return clinic["account_type"]
    return "clinic"

# ----------------------- Auth Routes -----------------------
@api_router.post("/auth/signup")
async def signup(payload: SignupRequest, response: Response, request: Request):
    email = payload.email.lower().strip()
    phone = re.sub(r"[^0-9]", "", payload.phone or "")
    if phone.startswith("91") and len(phone) == 12:
        phone = phone[2:]
    if len(phone) != 10:
        raise HTTPException(status_code=400, detail="Enter a valid 10-digit mobile number (for WhatsApp setup help)")
    if len(payload.password) < 8:
        raise HTTPException(status_code=400, detail="Password must be at least 8 characters")
    ip = _client_ip(request)
    if await _auth_attempt_count("signup", email, ip, 60) >= 10:
        raise HTTPException(status_code=429, detail="Too many signup attempts. Please try again later.")
    await _record_auth_attempt("signup", email, ip)
    existing = await db.users.find_one({"email": email})
    if existing:
        raise HTTPException(status_code=400, detail="Email already registered")

    # Trial-farming signal only (never blocks signup: a shared/owner phone can
    # be legitimate) — flagged on the clinic for admin review.
    trial_phone_reused = bool(await db.users.find_one(
        {"phone": phone}, {"_id": 0, "user_id": 1}))

    referral_code = re.sub(r"[^A-Za-z0-9_-]", "", payload.referral_code or "")[:40].upper()
    clinic_id = f"clinic_{uuid.uuid4().hex[:12]}"
    user_id = f"user_{uuid.uuid4().hex[:12]}"
    now_iso = datetime.now(timezone.utc).isoformat()
    slug = await _unique_slug(payload.clinic_name)

    await db.clinics.insert_one({
        "clinic_id": clinic_id,
        "name": payload.clinic_name,
        "slug": slug,
        "owner_id": user_id,
        "account_type": payload.account_type,
        "intended_plan": "hospital" if payload.account_type == "hospital" else "pro",
        "referral_code": referral_code or None,
        "phone": phone,
        "trial_phone_reused": trial_phone_reused,
        "plan": "trial",
        "trial_expires_at": (datetime.now(timezone.utc) + timedelta(days=TRIAL_DAYS)).isoformat(),
        "status": "open",
        "created_at": now_iso,
        "last_login_at": now_iso,
    })

    await db.users.insert_one({
        "user_id": user_id,
        "email": email,
        "password_hash": await hash_password_async(payload.password),
        "name": payload.name,
        "role": payload.role,
        "account_type": payload.account_type,
        "phone": phone,
        "email_verified": False,
        "tour_seen": False,
        "clinic_id": clinic_id,
        "provider": "email",
        "token_version": 0,
        "created_at": now_iso,
        "last_login_at": now_iso,
    })

    await _send_verification_email(user_id, email, payload.name)
    token = create_access_token(user_id, email, token_version=0)
    set_auth_cookie(response, token)

    return {
        "user_id": user_id,
        "email": email,
        "name": payload.name,
        "role": payload.role,
        "account_type": payload.account_type,
        "phone": phone,
        "email_verified": False,
        "tour_seen": False,
        "clinic_id": clinic_id,
    }

@api_router.post("/auth/login")
async def login(payload: LoginRequest, response: Response, request: Request):
    email = payload.email.lower().strip()
    ip = _client_ip(request)
    # Brute-force guard: 10 failed logins / 15 min per email or IP.
    if await _auth_attempt_count("login_failed", email, ip, 15) >= 10:
        raise HTTPException(status_code=429, detail="Too many failed login attempts. Please try again in 15 minutes.")
    user = await db.users.find_one({"email": email})
    if not await _verify_password_or_dummy(payload.password, user):
        await _record_auth_attempt("login_failed", email, ip)
        raise HTTPException(status_code=401, detail="Invalid email or password")
    if _is_super_admin(user):
        # Platform admins use the padmin control panel (own lockout/idle
        # controls); the clinic login must not mint a super-admin session.
        # Checked only after the password verifies, so it leaks nothing.
        raise HTTPException(status_code=403, detail=_SUPER_ADMIN_LOGIN_DETAIL)
    # Check/heal the org before minting a session: previously login
    # succeeded for an orphaned account and every later call 403'd,
    # which presented as the session being lost on reload.
    await assert_clinic_active(user)
    await db.auth_attempts.delete_many({"scope": "login_failed", "email": email})
    now_iso = datetime.now(timezone.utc).isoformat()
    await db.users.update_one({"user_id": user["user_id"]}, {"$set": {"last_login_at": now_iso}})
    if user.get("clinic_id") and user["clinic_id"] != "super":
        await db.clinics.update_one({"clinic_id": user["clinic_id"]}, {"$set": {"last_login_at": now_iso}})

    token = create_access_token(user["user_id"], email, token_version=user_token_version(user))
    set_auth_cookie(response, token)

    return {
        "user_id": user["user_id"],
        "email": user["email"],
        "name": user["name"],
        "role": user["role"],
        "account_type": await _account_type_for(user),
        "email_verified": user.get("email_verified", True),
        "tour_seen": user.get("tour_seen", True),
        "clinic_id": user["clinic_id"],
    }

@api_router.post("/auth/logout")
async def logout(response: Response, request: Request):
    session_token = request.cookies.get("session_token")
    if session_token:
        await db.user_sessions.delete_many({"$or": [
            {"session_token_hash": hashlib.sha256(session_token.encode()).hexdigest()},
            {"session_token": session_token}]})
    clear_auth_cookies(response)
    return {"ok": True}

@api_router.post("/auth/impersonation/end")
async def end_impersonation(response: Response, request: Request):
    """End a support login-as session: revoke server-side, clear cookies,
    audit. Works with an expired token too so the banner button never traps
    the admin in a dead session."""
    token = request.cookies.get("access_token")
    session = None
    if token:
        try:
            payload = jwt.decode(token, JWT_SECRET, algorithms=[JWT_ALGORITHM],
                                 options={"verify_exp": False})
            if payload.get("type") == "impersonation":
                session = await db.impersonation_sessions.find_one(
                    {"session_id": payload.get("sid")}, {"_id": 0})
                if session and not session.get("revoked"):
                    now_iso = datetime.now(timezone.utc).isoformat()
                    await db.impersonation_sessions.update_one(
                        {"session_id": session["session_id"]},
                        {"$set": {"revoked": True, "revoked_reason": "ended_by_admin",
                                  "revoked_at": now_iso}})
                    try:
                        await db.admin_audit_logs.insert_one({
                            "log_id": f"alog_{uuid.uuid4().hex[:12]}",
                            "action": "clinic.impersonate.end",
                            "admin_id": session.get("admin_id"),
                            "admin_email": session.get("admin_email"),
                            "clinic_id": session.get("clinic_id"),
                            "clinic_name": session.get("clinic_name"),
                            "entity_type": "impersonation",
                            "entity_id": session["session_id"],
                            "reason": session.get("reason"),
                            "meta": {"mode": session.get("mode")},
                            "created_at": now_iso,
                        })
                    except Exception as e:
                        logger.warning(f"impersonation end audit failed: {e}")
        except jwt.PyJWTError:
            pass
    clear_auth_cookies(response)
    return {"ok": True, "ended": bool(session)}


@api_router.get("/auth/me")
async def me(user: dict = Depends(get_current_user)):
    features = await get_clinic_features(user.get("clinic_id"))
    # Existing users (no flag) are treated as seen; only new signups get
    # the first-login tour automatically. Replay is always available.
    return {**user, "account_type": await _account_type_for(user),
            "tour_seen": user.get("tour_seen", True), "features": features}

@api_router.post("/auth/tour-seen")
async def mark_tour_seen(user: dict = Depends(get_current_user)):
    await db.users.update_one(
        {"user_id": user["user_id"]},
        {"$set": {"tour_seen": True,
                  "tour_seen_at": datetime.now(timezone.utc).isoformat()}},
    )
    return {"ok": True, "tour_seen": True}

@api_router.post("/auth/google/session")
async def google_session(request: Request, response: Response):
    body = await request.json()
    session_id = body.get("session_id")
    account_type = body.get("account_type") if body.get("account_type") in ("clinic", "hospital") else "clinic"
    referral_code = re.sub(r"[^A-Za-z0-9_-]", "", str(body.get("referral_code") or ""))[:40].upper()
    phone = re.sub(r"[^0-9]", "", str(body.get("phone") or ""))
    if phone.startswith("91") and len(phone) == 12:
        phone = phone[2:]
    if phone and len(phone) != 10:
        phone = ""  # Google signup: phone optional, ignore invalid
    if not session_id:
        raise HTTPException(status_code=400, detail="Missing session_id")
    ip = _client_ip(request)
    # Email unknown until the provider responds; key the bucket by IP in both
    # fields (an empty email would match every record in this scope).
    if await _auth_attempt_count("google_session", f"ip:{ip}", ip, 60) >= 30:
        raise HTTPException(status_code=429, detail="Too many Google sign-in attempts. Please try again later.")
    await _record_auth_attempt("google_session", f"ip:{ip}", ip)
    try:
        resp = await asyncio.to_thread(
            requests.get,
            "https://demobackend.emergentagent.com/auth/v1/env/oauth/session-data",
            headers={"X-Session-ID": session_id},
            timeout=15,
        )
        resp.raise_for_status()
        data = resp.json()
    except Exception as e:
        logger.error(f"Google session-data failed: {e}")
        raise HTTPException(status_code=400, detail="Google authentication failed")

    if not isinstance(data, dict) or not data.get("email") or not data.get("session_token"):
        raise HTTPException(status_code=400, detail="Google authentication failed")
    email = str(data["email"]).lower().strip()
    name = data.get("name", email.split("@")[0])
    picture = data.get("picture", "")
    session_token = data["session_token"]

    # Pre-hijacking guard: never trust/link an email the provider has not
    # verified. If the provider payload carries no verified flag at all this
    # fails closed (Google UI is retired; email signup/login is unaffected).
    _verified_raw = next((data[k] for k in ("email_verified", "verified_email", "emailVerified")
                          if k in data), None)
    provider_email_verified = _verified_raw is True or str(_verified_raw).lower() in ("true", "1", "yes")
    if not provider_email_verified:
        raise HTTPException(status_code=403, detail="Google account email is not verified. Please verify it with Google, or sign in with email and password.")

    existing = await db.users.find_one({"email": email})
    if existing:
        if _is_super_admin(existing):
            raise HTTPException(status_code=403, detail=_SUPER_ADMIN_LOGIN_DETAIL)
        # Auto-link only into an account that itself proved ownership of the
        # email. An unverified password signup with this email must not be
        # taken over (or silently merged) via Google: reject and let the
        # owner sign in with their password and verify first. Legacy Google-
        # created accounts (provider=google, pre-flag) are the same identity
        # method, so they are not a pre-hijack vector.
        existing_verified = existing.get("email_verified") is True or (
            "email_verified" not in existing and existing.get("provider") == "google")
        if not existing_verified:
            raise HTTPException(status_code=403, detail="An account with this email exists but is not verified. Sign in with your password and verify your email before using Google sign-in.")
        user_id = existing["user_id"]
        clinic_id = existing["clinic_id"]
        account_type = existing.get("account_type") or "clinic"
    else:
        user_id = f"user_{uuid.uuid4().hex[:12]}"
        clinic_id = f"clinic_{uuid.uuid4().hex[:12]}"
        now_iso = datetime.now(timezone.utc).isoformat()
        await db.clinics.insert_one({
            "clinic_id": clinic_id,
            "name": f"{name}'s {'Hospital' if account_type == 'hospital' else 'Clinic'}",
            "owner_id": user_id,
            "account_type": account_type,
            "intended_plan": "hospital" if account_type == "hospital" else "pro",
            "referral_code": referral_code or None,
            "phone": phone,
            "plan": "trial",
            "trial_expires_at": (datetime.now(timezone.utc) + timedelta(days=TRIAL_DAYS)).isoformat(),
            "created_at": now_iso,
        })
        await db.users.insert_one({
            "user_id": user_id,
            "email": email,
            "name": name,
            "picture": picture,
            "role": "admin",
            "account_type": account_type,
            "phone": phone,
            "email_verified": True,
            "tour_seen": False,
            "clinic_id": clinic_id,
            "provider": "google",
            "token_version": 0,
            "created_at": now_iso,
        })

    expires_at = datetime.now(timezone.utc) + timedelta(days=7)
    await db.user_sessions.insert_one({
        "user_id": user_id,
        # Hash at rest: a DB leak must not yield live session cookies.
        "session_token_hash": hashlib.sha256(str(session_token).encode()).hexdigest(),
        "token_version": user_token_version(existing) if existing else 0,
        "expires_at": expires_at.isoformat(),
        "created_at": datetime.now(timezone.utc).isoformat(),
    })

    now_iso = datetime.now(timezone.utc).isoformat()
    await db.users.update_one({"user_id": user_id}, {"$set": {"last_login_at": now_iso}})
    if clinic_id and clinic_id != "super":
        await db.clinics.update_one({"clinic_id": clinic_id}, {"$set": {"last_login_at": now_iso}})

    response.set_cookie(
        key="session_token",
        value=session_token,
        httponly=True,
        secure=True,
        samesite="none",
        max_age=7 * 24 * 60 * 60,
        path="/",
    )
    return {"user_id": user_id, "email": email, "name": name, "account_type": account_type, "clinic_id": clinic_id}


# ----------------------- Password Reset -----------------------
def _send_email_async(to_email: str, subject: str, html: str):
    if not RESEND_API_KEY:
        logger.warning(f"[EMAIL STUB] No Resend key. Would send to {to_email}: {subject}")
        return None
    try:
        params = {"from": SENDER_EMAIL, "to": [to_email], "subject": subject, "html": html}
        return resend.Emails.send(params)
    except Exception as e:
        logger.error(f"Resend send failed: {e}")
        return None

async def send_email(to_email: str, subject: str, html: str):
    return await asyncio.to_thread(_send_email_async, to_email, subject, html)

@api_router.post("/auth/forgot-password")
async def forgot_password(payload: ForgotPasswordRequest, request: Request):
    email = payload.email.lower().strip()
    ip = _client_ip(request)
    if await _auth_attempt_count("forgot_password", email, ip, 60) >= 5:
        return {"ok": True, "message": "If an account exists, a reset link has been sent."}
    await _record_auth_attempt("forgot_password", email, ip)
    user = await db.users.find_one({"email": email})
    # Always return success to avoid email enumeration
    if user and user.get("password_hash"):
        token = secrets.token_urlsafe(32)
        expires_at = datetime.now(timezone.utc) + timedelta(hours=1)
        # Store only the hash: a DB leak must not yield usable reset links.
        await db.password_reset_tokens.insert_one({
            "token_hash": hashlib.sha256(token.encode()).hexdigest(),
            "user_id": user["user_id"],
            "email": email,
            "expires_at": expires_at.isoformat(),
            "used": False,
            "created_at": datetime.now(timezone.utc).isoformat(),
        })
        # Fixed origin only: never build reset links from request headers
        # (host-header injection would send victims to an attacker's site).
        # Never log the link/token.
        origin = os.environ.get("APP_BASE_URL", "https://hedesk.help").rstrip("/")
        # Fragment, not query string: fragments are never sent to servers or
        # captured in analytics page URLs / Referer headers. The reset page
        # must read location.hash (keeping ?token= as a legacy fallback).
        reset_link = f"{origin}/reset-password#token={token}"

        html = f"""
        <div style="font-family: Arial, sans-serif; max-width: 560px; margin: 0 auto;">
          <h2 style="color: #0F172A;">Reset your hedesk password</h2>
          <p style="color: #475569;">Hi {_html_lib.escape(str(user.get('name') or 'there'))},</p>
          <p style="color: #475569;">We received a request to reset your password. Click the button below to choose a new one. This link expires in 1 hour.</p>
          <p style="margin: 32px 0;">
            <a href="{reset_link}" style="background: #2563EB; color: white; padding: 12px 24px; text-decoration: none; border-radius: 8px; font-weight: 600;">Reset password</a>
          </p>
          <p style="color: #94A3B8; font-size: 13px;">If the button doesn't work, copy this link: <br/><a href="{reset_link}">{reset_link}</a></p>
          <p style="color: #94A3B8; font-size: 13px;">If you didn't request this, you can safely ignore this email.</p>
          <hr style="border: 0; border-top: 1px solid #E2E8F0; margin: 32px 0;"/>
          <p style="color: #94A3B8; font-size: 12px;">hedesk &middot; Patient Manager for Indian Clinics</p>
        </div>
        """
        await send_email(email, "Reset your hedesk password", html)

    return {"ok": True, "message": "If an account exists, a reset link has been sent."}

@api_router.post("/auth/reset-password")
async def reset_password(payload: ResetPasswordRequest):
    if len(payload.new_password) < 8:
        raise HTTPException(status_code=400, detail="Password must be at least 8 characters")
    token_hash = hashlib.sha256(payload.token.encode()).hexdigest()
    # token_hash is current; plain "token" fallback covers links issued
    # before this change (they expire within 1 hour anyway). Claim atomically
    # (used False->True in one operation) so a link cannot be replayed by
    # two concurrent requests.
    record = await db.password_reset_tokens.find_one_and_update(
        {"used": False, "$or": [{"token_hash": token_hash}, {"token": payload.token}]},
        {"$set": {"used": True, "used_at": datetime.now(timezone.utc).isoformat()}},
        projection={"_id": 0})
    if not record:
        raise HTTPException(status_code=400, detail="Invalid or expired reset link")
    expires_at = record["expires_at"]
    if isinstance(expires_at, str):
        expires_at = datetime.fromisoformat(expires_at)
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=timezone.utc)
    if expires_at < datetime.now(timezone.utc):
        raise HTTPException(status_code=400, detail="Reset link has expired")

    new_hash = await hash_password_async(payload.new_password)
    await db.users.update_one(
        {"user_id": record["user_id"]},
        {"$set": {"password_hash": new_hash}},
    )
    # Revoke every existing session (JWTs via token_version, Google sessions
    # deleted) and invalidate any other outstanding reset links.
    await bump_token_version(record["user_id"])
    await db.password_reset_tokens.update_many(
        {"user_id": record["user_id"], "used": False},
        {"$set": {"used": True, "used_at": datetime.now(timezone.utc).isoformat()}},
    )
    return {"ok": True, "message": "Password updated successfully."}



# ----------------------- Email verification -----------------------
# Soft verification: account works immediately (trial conversion first);
# email_verified flips when the link is clicked. Tokens hashed, 24h expiry.
async def _send_verification_email(user_id: str, email: str, name: str):
    token = secrets.token_urlsafe(32)
    await db.email_verification_tokens.insert_one({
        "token_hash": hashlib.sha256(token.encode()).hexdigest(),
        "user_id": user_id, "email": email, "used": False,
        "expires_at": (datetime.now(timezone.utc) + timedelta(hours=24)).isoformat(),
        "created_at": datetime.now(timezone.utc).isoformat(),
    })
    origin = os.environ.get("APP_BASE_URL", "https://hedesk.help").rstrip("/")
    # Fragment token (see reset link): never in server logs/analytics/Referer.
    # The verify page must read location.hash (?token= legacy fallback).
    link = f"{origin}/verify-email#token={token}"
    html = f"""<div style="font-family: Arial, sans-serif; max-width: 560px; margin: 0 auto;">
      <h2 style="color:#0F172A;">Verify your HeDesk email</h2>
      <p style="color:#475569;">Hi {_html_lib.escape(str(name or 'there'))}, welcome to HeDesk. Confirm this email so trial and billing updates reach you. Link expires in 24 hours.</p>
      <p style="margin:32px 0;"><a href="{link}" style="background:#2563EB;color:white;padding:12px 24px;text-decoration:none;border-radius:8px;font-weight:600;">Verify email</a></p>
      <p style="color:#94A3B8;font-size:13px;">If you didn't sign up, ignore this email.</p></div>"""
    await send_email(email, "Verify your HeDesk email", html)

class VerifyEmailRequest(BaseModel):
    token: str

@api_router.post("/auth/verify-email")
async def verify_email(payload: VerifyEmailRequest):
    token_hash = hashlib.sha256(payload.token.encode()).hexdigest()
    record = await db.email_verification_tokens.find_one_and_update(
        {"token_hash": token_hash, "used": False},
        {"$set": {"used": True, "used_at": datetime.now(timezone.utc).isoformat()}},
        projection={"_id": 0})
    if not record:
        raise HTTPException(status_code=400, detail="Invalid or already-used verification link")
    expires_at = record["expires_at"]
    if isinstance(expires_at, str):
        expires_at = datetime.fromisoformat(expires_at)
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=timezone.utc)
    if expires_at < datetime.now(timezone.utc):
        raise HTTPException(status_code=400, detail="Verification link expired. Sign in and resend.")
    await db.users.update_one({"user_id": record["user_id"]},
        {"$set": {"email_verified": True, "email_verified_at": datetime.now(timezone.utc).isoformat()}})
    return {"ok": True, "message": "Email verified."}

@api_router.post("/auth/resend-verification")
async def resend_verification(request: Request, user: dict = Depends(get_current_user)):
    if user.get("email_verified"):
        return {"ok": True, "message": "Email already verified."}
    ip = _client_ip(request)
    if await _auth_attempt_count("resend_verification", user["email"], ip, 60) >= 3:
        raise HTTPException(status_code=429, detail="Too many verification emails. Try again in an hour.")
    await _record_auth_attempt("resend_verification", user["email"], ip)
    await _send_verification_email(user["user_id"], user["email"], user.get("name", ""))
    return {"ok": True, "message": "Verification email sent."}
