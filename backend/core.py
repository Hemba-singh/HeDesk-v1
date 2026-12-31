from dotenv import load_dotenv
from pathlib import Path

ROOT_DIR = Path(__file__).parent
load_dotenv(ROOT_DIR / '.env')

import os
import logging
import uuid
import secrets
import asyncio
import hmac
import hashlib
import io
import csv
import re
import jwt
import bcrypt
import requests
import resend
import razorpay
from datetime import datetime, timezone, timedelta
from typing import List, Optional, Literal

from fastapi import FastAPI, APIRouter, HTTPException, Depends, Request, Response, UploadFile, File, Header, Query
from fastapi.responses import Response as FastResponse, StreamingResponse
from starlette.middleware.cors import CORSMiddleware
from motor.motor_asyncio import AsyncIOMotorClient
from pydantic import BaseModel, Field, EmailStr, field_validator

from emergentintegrations.payments.stripe.checkout import (
    StripeCheckout,
    CheckoutSessionRequest,
)

# Canonical appointment date_time: naive IST wall time for every booking
# surface (staff UTC ISO and public/microsite inputs alike), with read-time
# parsing of legacy UTC/offset rows. See appointment_time.py.
from appointment_time import (
    IST,
    parse_appointment_datetime,
    canonical_appointment_datetime,
    normalize_stored_date_time,
    normalize_appointment_doc,
    now_ist_naive,
    appointment_window_bounds,
    conflict_candidate_query,
    find_appointment_conflict,
    booked_slots,
)

logger = logging.getLogger(__name__)
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')

# ----------------------- Config -----------------------
# Fail closed on environment: unset means production (docs off, secret
# warnings on). Local/preview runs that want /docs set APP_ENV=development.
APP_ENV = (os.environ.get('APP_ENV') or os.environ.get('ENVIRONMENT')
           or os.environ.get('ENV') or 'production').strip().lower()
IS_PRODUCTION = APP_ENV in ('prod', 'production')

# X-Forwarded-For is client-spoofable unless a trusted proxy in front of us
# strips/overwrites it (or appends the real peer). Only honour it when the
# operator opts in with TRUST_PROXY: "true" (proxy overwrites XFF; take the
# first entry) or a hop count like "1" (proxy appends; take that many entries
# from the right, so a spoofed leftmost value is ignored). Default: socket
# peer only. NOTE: behind a proxy with TRUST_PROXY unset, every client shares
# the proxy IP for rate limits — set TRUST_PROXY in that deployment.
_trust_proxy_raw = os.environ.get('TRUST_PROXY', '').strip().lower()
_TRUST_PROXY_HOPS = int(_trust_proxy_raw) if _trust_proxy_raw.isdigit() else 0
TRUST_PROXY = _trust_proxy_raw in ('true', 'yes', 'on') or _TRUST_PROXY_HOPS > 0


def client_ip(request: Request) -> str:
    """Rate-limit identity. Never trust XFF unless TRUST_PROXY is set."""
    if TRUST_PROXY:
        fwd = [p.strip() for p in request.headers.get('x-forwarded-for', '').split(',') if p.strip()]
        if fwd:
            if _TRUST_PROXY_HOPS:
                return fwd[-min(_TRUST_PROXY_HOPS, len(fwd))]
            return fwd[0]
    return request.client.host if request.client else 'unknown'


mongo_url = os.environ['MONGO_URL']
client = AsyncIOMotorClient(mongo_url, maxPoolSize=int(os.environ.get('MONGO_MAX_POOL','50')), minPoolSize=5, serverSelectionTimeoutMS=5000, connectTimeoutMS=5000, socketTimeoutMS=20000, retryWrites=True)
db = client[os.environ['DB_NAME']]

JWT_SECRET = os.environ['JWT_SECRET']
JWT_ALGORITHM = "HS256"
EMERGENT_LLM_KEY = os.environ.get('EMERGENT_LLM_KEY', '')
APP_NAME = os.environ.get('APP_NAME', 'hedesk')
STRIPE_API_KEY = os.environ.get('STRIPE_API_KEY', '')
RESEND_API_KEY = os.environ.get('RESEND_API_KEY', '')
SENDER_EMAIL = os.environ.get('SENDER_EMAIL', 'hello@hedesk.help')
SENDER_NAME = os.environ.get('SENDER_NAME', 'HeDesk')
REPLY_TO_EMAIL = os.environ.get('REPLY_TO_EMAIL', 'support@hedesk.help')
APP_BASE_URL = os.environ.get('APP_BASE_URL', 'https://hedesk.help').rstrip('/')
RAZORPAY_KEY_ID = os.environ.get('RAZORPAY_KEY_ID', '')
RAZORPAY_KEY_SECRET = os.environ.get('RAZORPAY_KEY_SECRET', '')
MSG91_AUTH_KEY = os.environ.get('MSG91_AUTH_KEY', '')
WASENDER_API_KEY = os.environ.get('WASENDER_API_KEY', '')
WASENDER_BASE_URL = os.environ.get('WASENDER_BASE_URL', 'https://wasenderapi.com/api')
MSG91_TEMPLATE_ID = os.environ.get('MSG91_TEMPLATE_ID', '')
MSG91_SENDER_ID = os.environ.get('MSG91_SENDER_ID', '')
PATIENT_APP_API_KEY = os.environ.get('PATIENT_APP_API_KEY', '')
# Patient tokens must not share the staff JWT secret (cross-type confusion).
# Preferred: a distinct PATIENT_JWT_SECRET in the environment. Fallback keeps
# the legacy derived value so existing patient sessions are NOT invalidated
# by this change, but it is derived from JWT_SECRET, so a JWT_SECRET leak
# compromises patient tokens too — set a distinct secret (doing so logs
# patient-app users out once) and rotate. Warn loudly instead of failing
# closed, which would break the patient API in prod if the env var is absent.
_patient_secret_env = os.environ.get('PATIENT_JWT_SECRET', '')
if _patient_secret_env and _patient_secret_env != JWT_SECRET:
    PATIENT_JWT_SECRET = _patient_secret_env
else:
    PATIENT_JWT_SECRET = JWT_SECRET + '_patient'
    logger.warning(
        'PATIENT_JWT_SECRET %s; using value derived from JWT_SECRET. '
        'Set a distinct PATIENT_JWT_SECRET in production.',
        'is identical to JWT_SECRET' if _patient_secret_env else 'is not set')
if len(JWT_SECRET) < 32:
    logger.warning('JWT_SECRET is shorter than 32 characters; use a long random secret.')
if not TRUST_PROXY:
    logger.warning('TRUST_PROXY is not set: X-Forwarded-For is ignored and rate '
                   'limits use the socket peer IP. Set TRUST_PROXY only behind a '
                   'proxy that strips/appends X-Forwarded-For itself.')

if RESEND_API_KEY:
    resend.api_key = RESEND_API_KEY


def _sender_address() -> str:
    raw = (SENDER_EMAIL or 'hello@hedesk.help').strip()
    if '<' in raw and '>' in raw:
        return raw
    name = (SENDER_NAME or 'HeDesk').strip()
    return f"{name} <{raw}>" if name else raw


def _send_email_sync(to_email: str, subject: str, html: str = None,
                     text: str = None, reply_to: str = None):
    if not RESEND_API_KEY:
        logger.warning("[EMAIL STUB] No Resend key. Would send to %s: %s", to_email, subject)
        return None
    params = {"from": _sender_address(), "to": [to_email], "subject": subject,
              "reply_to": reply_to or REPLY_TO_EMAIL}
    if html:
        params["html"] = html
    if text:
        params["text"] = text
    if not html and not text:
        params["text"] = subject
    try:
        return resend.Emails.send(params)
    except Exception as e:
        logger.error(f"Resend send failed to {to_email}: {e}")
        return None


async def send_email(to_email: str, subject: str, html: str = None,
                     text: str = None, reply_to: str = None):
    return await asyncio.to_thread(
        _send_email_sync, to_email, subject, html, text, reply_to)

razorpay_client = None
if RAZORPAY_KEY_ID and RAZORPAY_KEY_SECRET:
    razorpay_client = razorpay.Client(auth=(RAZORPAY_KEY_ID, RAZORPAY_KEY_SECRET))

# Subscription plans (server-side defined; never trust frontend amounts).
# Annual plans are billing periods: they map to the same entitlement tier
# ("basic" / "pro") stored on clinic.plan, with a 12-month plan_expires_at.
PLANS = {
    "basic": {"name": "Basic", "amount": 699.0, "currency": "inr", "tier": "basic", "months": 1},
    "pro": {"name": "Pro", "amount": 899.0, "currency": "inr", "tier": "pro", "months": 1},
    "basic_annual": {"name": "Basic Annual", "amount": 6990.0, "currency": "inr", "tier": "basic", "months": 12},
    "pro_annual": {"name": "Pro Annual", "amount": 8990.0, "currency": "inr", "tier": "pro", "months": 12},
    "hospital": {"name": "Hospital", "amount": 1399.0, "currency": "inr", "tier": "hospital", "months": 1},
    "hospital_annual": {"name": "Hospital Annual", "amount": 13990.0, "currency": "inr", "tier": "hospital", "months": 12},
}

# Feature entitlements per tier. Active trials get pro-tier access for the
# trial window; after it lapses the clinic drops to read-only grace.
PLAN_FEATURES = {
    "basic": {
        "sms_reminders": False,
        "revenue_analytics": False,
        "prescription_uploads": False,
        "doctor_accounts": 1,
        "hospital": False,
        "branches": False,  # single branch on Basic
        "pharmacy": False, "packages": False, "recall": False,
        "custom_microsite": False, "microsite_builder": True,
        "patient_app": False, "whatsapp_daily_quota": 200,
    },
    "pro": {
        "sms_reminders": True,
        "revenue_analytics": True,
        "prescription_uploads": True,
        "doctor_accounts": None,  # unlimited
        "hospital": False,
        "branches": True,  # Pro = all branches, one price
        "pharmacy": True, "packages": True, "recall": True,
        "custom_microsite": True, "microsite_builder": True,
        "patient_app": True,  # flag only; patient app launches later on Pro
        "whatsapp_daily_quota": 500,
    },
    "hospital": {
        "sms_reminders": True,
        "revenue_analytics": True,
        "prescription_uploads": True,
        "doctor_accounts": None,
        "hospital": True,
        "branches": True,
        "pharmacy": True, "packages": True, "recall": True,
        "custom_microsite": True, "microsite_builder": True,
        "patient_app": True, "whatsapp_daily_quota": 1000,
    },
}

TRIAL_DAYS = 14
PLAN_RANK = {"expired": 0, "basic": 1, "trial": 2, "pro": 2, "hospital": 3}
STORAGE_URL = "https://integrations.emergentagent.com/objstore/api/v1/storage"
# Storage backend selection: "auto" (objstore first, local disk fallback),
# "local" (disk only), or "objstore" (objstore only). Local disk is the safety
# net so uploads keep working on hosts where the objstore is unreachable.
STORAGE_BACKEND = os.environ.get('STORAGE_BACKEND', 'auto').strip().lower()
LOCAL_STORAGE_DIR = Path(os.environ.get('LOCAL_STORAGE_DIR', str(ROOT_DIR / 'uploads')))

# No interactive docs / OpenAPI schema in production (route + model map for
# attackers). APP_ENV=development re-enables them locally.
app = FastAPI(
    title="hedesk API",
    docs_url=None if IS_PRODUCTION else "/docs",
    redoc_url=None if IS_PRODUCTION else "/redoc",
    openapi_url=None if IS_PRODUCTION else "/openapi.json",
)
api_router = APIRouter(prefix="/api")

# ----------------------- Storage helpers -----------------------
storage_key = None

def init_storage():
    global storage_key
    if storage_key:
        return storage_key
    try:
        resp = requests.post(f"{STORAGE_URL}/init", json={"emergent_key": EMERGENT_LLM_KEY}, timeout=30)
        resp.raise_for_status()
        storage_key = resp.json()["storage_key"]
        logger.info("Object storage initialized")
        return storage_key
    except Exception as e:
        logger.error(f"Storage init failed: {e}")
        return None

def _local_path(path: str) -> Path:
    safe = path.replace("\\", "/").lstrip("/")
    # Reject traversal: every segment must survive normalization inside the root.
    target = (LOCAL_STORAGE_DIR / safe).resolve()
    if not str(target).startswith(str(LOCAL_STORAGE_DIR.resolve()) + os.sep):
        raise HTTPException(status_code=400, detail="Invalid storage path")
    return target

def _put_local(path: str, data: bytes):
    target = _local_path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(data)

def _get_local(path: str):
    target = _local_path(path)
    if target.is_file():
        return target.read_bytes()
    return None

# Durable blob mirror in MongoDB: Emergent local disk is wiped on
# redeploy and the objstore needs EMERGENT_LLM_KEY, either of which made
# uploaded templates/letterheads vanish ("Storage not available" on
# preview/download). Every put is mirrored to Mongo (same DB as the
# records pointing at it) and every get checks Mongo before objstore,
# so uploads survive redeploys with no extra env vars.
_BLOB_MAX_BYTES = 15 * 1024 * 1024
_sync_db = None

def _blob_collection():
    global _sync_db
    if _sync_db is None:
        from pymongo import MongoClient
        _sync_db = MongoClient(mongo_url, serverSelectionTimeoutMS=5000,
                               connectTimeoutMS=5000, socketTimeoutMS=20000,
                               retryWrites=True)[os.environ['DB_NAME']]
    return _sync_db.file_blobs

def _put_blob(path: str, data: bytes, content_type: str) -> bool:
    if len(data) > _BLOB_MAX_BYTES:
        return False
    try:
        from bson.binary import Binary
        _blob_collection().update_one(
            {"path": path},
            {"$set": {"path": path, "data": Binary(data),
                      "content_type": content_type, "size": len(data),
                      "updated_at": datetime.now(timezone.utc).isoformat()}},
            upsert=True)
        return True
    except Exception as e:
        logger.error(f"Mongo blob mirror put failed for {path}: {e}")
        return False

def _get_blob(path: str):
    try:
        doc = _blob_collection().find_one({"path": path}, {"_id": 0, "data": 1, "content_type": 1})
        if doc and doc.get("data") is not None:
            return bytes(doc["data"]), doc.get("content_type") or _guess_content_type(path)
    except Exception as e:
        logger.error(f"Mongo blob mirror get failed for {path}: {e}")
    return None

def put_object(path: str, data: bytes, content_type: str) -> dict:
    mirrored = _put_blob(path, data, content_type)
    if STORAGE_BACKEND != "local":
        key = init_storage()
        if key:
            try:
                resp = requests.put(
                    f"{STORAGE_URL}/objects/{path}",
                    headers={"X-Storage-Key": key, "Content-Type": content_type},
                    data=data, timeout=120
                )
                resp.raise_for_status()
                return resp.json()
            except Exception as e:
                if STORAGE_BACKEND == "objstore" and not mirrored:
                    raise HTTPException(status_code=500, detail=f"Storage upload failed: {e}")
                logger.error(f"Objstore put failed, using durable fallback: {e}")
        elif STORAGE_BACKEND == "objstore" and not mirrored:
            raise HTTPException(status_code=500, detail="Storage not available")
    try:
        _put_local(path, data)
        return {"ok": True, "backend": "local+mongo" if mirrored else "local", "path": path}
    except HTTPException:
        if mirrored:
            return {"ok": True, "backend": "mongo", "path": path}
        raise
    except Exception as e:
        if mirrored:
            return {"ok": True, "backend": "mongo", "path": path}
        raise HTTPException(status_code=500, detail=f"Storage not available: {e}")

def get_object(path: str):
    # Local first, then the durable Mongo mirror, then objstore
    # (backfilling the mirror so the next read never depends on it).
    try:
        local = _get_local(path)
    except HTTPException:
        raise
    except Exception:
        local = None
    if local is not None:
        return local, _guess_content_type(path)
    blob = _get_blob(path)
    if blob is not None:
        return blob
    if STORAGE_BACKEND != "local":
        key = init_storage()
        if key:
            try:
                resp = requests.get(
                    f"{STORAGE_URL}/objects/{path}",
                    headers={"X-Storage-Key": key}, timeout=60
                )
                resp.raise_for_status()
                ctype = resp.headers.get("Content-Type", "application/octet-stream")
                _put_blob(path, resp.content, ctype)
                return resp.content, ctype
            except Exception as e:
                logger.error(f"Objstore get failed for {path}: {e}")
    raise HTTPException(
        status_code=404,
        detail="File not found in storage — it may have been uploaded before "
               "durable storage was enabled. Please re-upload the file.")

_CONTENT_TYPE_BY_EXT = {
    ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
    ".webp": "image/webp", ".svg": "image/svg+xml", ".gif": "image/gif",
    ".pdf": "application/pdf", ".txt": "text/plain",
}

def _guess_content_type(path: str) -> str:
    return _CONTENT_TYPE_BY_EXT.get(Path(path).suffix.lower(), "application/octet-stream")

# ----------------------- Auth helpers -----------------------
def hash_password(password: str) -> str:
    salt = bcrypt.gensalt()
    return bcrypt.hashpw(password.encode("utf-8"), salt).decode("utf-8")

def verify_password(plain: str, hashed: str) -> bool:
    return bcrypt.checkpw(plain.encode("utf-8"), hashed.encode("utf-8"))

async def hash_password_async(password: str) -> str:
    return await asyncio.to_thread(hash_password, password)

async def verify_password_async(plain: str, hashed: str) -> bool:
    return await asyncio.to_thread(verify_password, plain, hashed)

def user_token_version(user: dict) -> int:
    """Session-revocation counter. Legacy users/tokens have no field = 0, so
    existing sessions survive this deploy; bumping it (password reset/change)
    invalidates every previously issued access token and Google session."""
    try:
        return int((user or {}).get("token_version") or 0)
    except (TypeError, ValueError):
        return 0


async def bump_token_version(user_id: str) -> None:
    """Revoke all sessions for a user: JWTs carry the old tv and Google
    session rows are deleted. Call on password reset/change and on any
    suspected compromise. (Plain logout does not bump: other devices the
    user is legitimately signed in on stay signed in.)"""
    await db.users.update_one({"user_id": user_id}, {"$inc": {"token_version": 1}})
    await db.user_sessions.delete_many({"user_id": user_id})


def create_access_token(user_id: str, email: str, token_version: int = 0) -> str:
    now = datetime.now(timezone.utc)
    payload = {
        "sub": user_id,
        "email": email,
        "iat": now,
        "exp": now + timedelta(hours=12),
        "type": "access",
        "tv": int(token_version or 0),
        "jti": secrets.token_urlsafe(16),
    }
    return jwt.encode(payload, JWT_SECRET, algorithm=JWT_ALGORITHM)

def set_auth_cookie(response: Response, token: str, max_age: int = 12 * 60 * 60):
    response.set_cookie(
        key="access_token",
        value=token,
        httponly=True,
        secure=True,
        samesite="none",
        max_age=max_age,
        path="/",
    )

def clear_auth_cookies(response: Response):
    response.delete_cookie("access_token", path="/")
    response.delete_cookie("session_token", path="/")

SUSPENDED_MESSAGE = (
    "This clinic account has been suspended by HeDesk. "
    "Your data is safe. Please contact support@hedesk.help to restore access."
)


async def assert_clinic_active(user: dict) -> dict:
    """Block staff of a suspended clinic. Data is untouched — only access stops."""
    clinic_id = user.get("clinic_id")
    if user.get("role") == "super_admin" or not clinic_id or clinic_id == "super":
        return user
    clinic = await db.clinics.find_one(
        {"clinic_id": clinic_id}, {"_id": 0, "suspended": 1, "suspension_reason": 1}
    )
    if not clinic:
        # Orphaned owner repair (live issue 2026-12-21): legacy/manual
        # accounts (e.g. an internal hospital login converted before
        # hospital signup existed) can carry account_type + clinic_id on
        # the user doc with no matching clinics doc. The fail-closed 403
        # below locked such an owner out of every endpoint while login
        # still succeeded, which looked like session loss. There is no
        # clinic-delete route (platform admin only suspends), so a missing
        # doc is a data inconsistency, not a deletion to resurrect: heal
        # it once, owner-like roles only, with a trial anchored to the
        # account's own created_at (extended once to now+TRIAL_DAYS only
        # if that anchor is already past, so the dashboard can load; the
        # healed doc then exists and this can never repeat). Staff roles
        # still fail closed below.
        if (user.get("role") in ("admin", "doctor")
                and user.get("account_type") in ("clinic", "hospital")):
            now = datetime.now(timezone.utc)
            created = None
            try:
                created = datetime.fromisoformat(
                    str(user.get("created_at")).replace("Z", "+00:00"))
                if created.tzinfo is None:
                    created = created.replace(tzinfo=timezone.utc)
            except (TypeError, ValueError):
                created = None
            trial_end = (created + timedelta(days=TRIAL_DAYS)) if created else None
            extended = trial_end is None or trial_end < now
            if extended:
                trial_end = now + timedelta(days=TRIAL_DAYS)
            healed = {
                "clinic_id": clinic_id,
                "name": user.get("clinic_name") or user.get("name") or "HeDesk account",
                "slug": await _unique_slug(user.get("clinic_name") or user.get("name") or "clinic"),
                "owner_id": user.get("user_id"),
                "account_type": user["account_type"],
                "intended_plan": "hospital" if user["account_type"] == "hospital" else "pro",
                "phone": user.get("phone") or "",
                "plan": "trial",
                "trial_expires_at": trial_end.isoformat(),
                "status": "open",
                "created_at": (created or now).isoformat(),
                "healed_missing_clinic": True,
                "healed_at": now.isoformat(),
                "healed_trial_extended": extended,
            }
            await db.clinics.update_one(
                {"clinic_id": clinic_id}, {"$setOnInsert": healed}, upsert=True)
            try:
                _ent_cache.pop(clinic_id, None)
            except NameError:
                pass
            logger.warning(
                "Healed missing clinic doc for clinic_id=%s user=%s account_type=%s",
                clinic_id, user.get("user_id"), user["account_type"])
            return user
        # Fail closed: a staff account pointing at a deleted/never-created
        # clinic must not keep working (entitlements already treat a missing
        # clinic as expired/read-only).
        raise HTTPException(status_code=403, detail="Clinic account not found. Please contact support@hedesk.help.")
    if clinic.get("suspended"):
        reason = clinic.get("suspension_reason")
        detail = SUSPENDED_MESSAGE + (f" Reason: {reason}" if reason else "")
        raise HTTPException(status_code=403, detail=detail)
    return user


async def get_current_user(request: Request) -> dict:
    # Try JWT access_token cookie first
    token = request.cookies.get("access_token")
    if token:
        try:
            payload = jwt.decode(token, JWT_SECRET, algorithms=[JWT_ALGORITHM])
            if payload.get("type") == "access":
                user = await db.users.find_one({"user_id": payload["sub"]}, {"_id": 0, "password_hash": 0})
                if user:
                    # Revocation: token tv must match the user's current
                    # token_version (legacy tokens/users both default to 0).
                    # Raise rather than fall through to the Google session
                    # cookie, which must not resurrect a revoked session.
                    try:
                        token_tv = int(payload.get("tv") or 0)
                    except (TypeError, ValueError):
                        token_tv = -1
                    if token_tv != user_token_version(user):
                        raise HTTPException(status_code=401, detail="Session revoked. Please sign in again.")
                    return await assert_clinic_active(user)
            elif payload.get("type") == "impersonation":
                # Support login-as: JWT alone is never enough. A live,
                # revocable server session must match admin+target+clinic,
                # and the session hard-expires in <=30 minutes.
                session = await db.impersonation_sessions.find_one(
                    {"session_id": payload.get("sid")}, {"_id": 0})
                now = datetime.now(timezone.utc)
                expires = None
                if session:
                    try:
                        expires = datetime.fromisoformat(str(session.get("expires_at")).replace("Z", "+00:00"))
                        if expires.tzinfo is None:
                            expires = expires.replace(tzinfo=timezone.utc)
                    except ValueError:
                        expires = None
                if (not session or session.get("revoked") or not expires or expires <= now
                        or session.get("admin_id") != payload.get("admin_id")
                        or session.get("target_user_id") != payload.get("sub")
                        or session.get("clinic_id") != payload.get("clinic_id")):
                    raise HTTPException(status_code=401, detail="Impersonation session ended. Please sign in again.")
                user = await db.users.find_one({"user_id": payload["sub"]}, {"_id": 0, "password_hash": 0})
                if not user or user.get("clinic_id") != session["clinic_id"] or user.get("role") == "super_admin":
                    raise HTTPException(status_code=401, detail="Impersonation session ended. Please sign in again.")
                path = request.url.path.lower()
                # Never let a support session change credentials, take
                # payment, or manage the team — even in full mode.
                if any(s in path for s in ("password", "checkout", "razorpay", "stripe",
                                            "/auth/signup", "/auth/forgot", "/team")):
                    raise HTTPException(status_code=403, detail="This action is blocked during an impersonation session.")
                if (session.get("mode") != "full" and request.method.upper() not in ("GET", "HEAD", "OPTIONS")
                        and not path.endswith(("/auth/impersonation/end", "/auth/logout"))):
                    raise HTTPException(status_code=403, detail="Read-only impersonation session: changes are blocked. Start a full session from the control panel if a fix is needed.")
                user["impersonation"] = {
                    "session_id": session["session_id"],
                    "admin_email": session.get("admin_email"),
                    "mode": session.get("mode", "read_only"),
                    "clinic_id": session["clinic_id"],
                    "clinic_name": session.get("clinic_name"),
                    "expires_at": session["expires_at"],
                }
                # Admin may inspect a suspended clinic to diagnose it;
                # suspension still blocks the clinic's own staff above.
                return user
            elif payload.get("type"):
                # padmin / other token types are never clinic credentials.
                raise HTTPException(status_code=401, detail="Not authenticated")
        except HTTPException:
            raise
        except jwt.PyJWTError:
            pass

    # Try Emergent Google session_token cookie
    session_token = request.cookies.get("session_token")
    if not session_token:
        auth_header = request.headers.get("Authorization", "")
        if auth_header.startswith("Bearer "):
            session_token = auth_header[7:]

    if session_token:
        # Sessions are stored hashed (a DB leak must not yield live session
        # cookies); the plaintext fallback only covers rows issued before
        # this change, which expire within 7 days.
        session_hash = hashlib.sha256(session_token.encode()).hexdigest()
        session_doc = await db.user_sessions.find_one(
            {"$or": [{"session_token_hash": session_hash},
                     {"session_token": session_token}]}, {"_id": 0})
        if session_doc:
            try:
                expires_at = session_doc["expires_at"]
                if isinstance(expires_at, str):
                    expires_at = datetime.fromisoformat(expires_at)
                if expires_at.tzinfo is None:
                    expires_at = expires_at.replace(tzinfo=timezone.utc)
            except (KeyError, TypeError, ValueError):
                expires_at = None
            if expires_at and expires_at >= datetime.now(timezone.utc):
                user = await db.users.find_one({"user_id": session_doc["user_id"]}, {"_id": 0, "password_hash": 0})
                if user:
                    try:
                        session_tv = int(session_doc.get("token_version") or 0)
                    except (TypeError, ValueError):
                        session_tv = -1
                    if session_tv != user_token_version(user):
                        raise HTTPException(status_code=401, detail="Session revoked. Please sign in again.")
                    return await assert_clinic_active(user)

    raise HTTPException(status_code=401, detail="Not authenticated")

# ----------------------- Models -----------------------
class SignupRequest(BaseModel):
    email: EmailStr
    password: str
    name: str
    clinic_name: str
    account_type: Literal["clinic", "hospital"] = "clinic"
    referral_code: str = ""  # optional ?ref= code, stored on the clinic
    phone: str = ""  # required at signup (validated in route); WhatsApp contact
    role: Literal["admin", "doctor", "receptionist"] = "admin"

class LoginRequest(BaseModel):
    email: EmailStr
    password: str

class Vitals(BaseModel):
    bp_systolic: Optional[float] = None
    bp_diastolic: Optional[float] = None
    pulse: Optional[float] = None            # bpm
    temperature_f: Optional[float] = None
    spo2: Optional[float] = None             # %
    respiratory_rate: Optional[float] = None
    weight_kg: Optional[float] = None
    height_cm: Optional[float] = None
    bmi: Optional[float] = None              # derived server-side when omitted
    pain_score: Optional[float] = None       # 0-10
    blood_sugar: Optional[float] = None      # mg/dL


class AttachmentRef(BaseModel):
    file_id: Optional[str] = None
    url: Optional[str] = None
    name: Optional[str] = ""
    kind: Optional[str] = ""  # report / photo / scan / other



# ----------------------- Aadhaar (patient ID) -----------------------
# Full number is Fernet-encrypted at rest (aadhar_enc) + HMAC hash/last4 for
# search; aadhar_number in the DB holds only the masked form. Authorized
# staff (admin/doctor/receptionist/nurse) see the full number in the patient
# record and entry/edit forms via reveal_patient_aadhaar; lists, search
# results, documents and logs never carry it. Set AADHAAR_ENCRYPTION_KEY
# (Fernet key) in production so JWT_SECRET rotation cannot orphan records;
# otherwise the key is derived from AADHAAR_HASH_SECRET / JWT_SECRET.
_AADHAAR_KEY = hashlib.sha256(
    ("hedesk-aadhaar-v1:" + (os.environ.get("AADHAAR_HASH_SECRET") or JWT_SECRET)).encode()
).digest()

def normalize_aadhaar(value):
    """Return 12 digits, "" for empty, or None for a masked placeholder.
    Raises ValueError for anything else (caller turns it into a 400/422)."""
    if value is None:
        return ""
    text = str(value).strip()
    if not text:
        return ""
    if "x" in text.lower():
        return None  # masked value echoed back from an edit form = no change
    digits = re.sub(r"[\s-]", "", text)
    if not re.fullmatch(r"\d{12}", digits):
        raise ValueError("Aadhaar must be 12 digits")
    return digits

def aadhaar_hash(digits: str) -> str:
    return hmac.new(_AADHAAR_KEY, digits.encode(), hashlib.sha256).hexdigest()

def masked_aadhaar(last4: str) -> str:
    return f"XXXX XXXX {last4}" if last4 else ""

def _aadhaar_fernet():
    from cryptography.fernet import Fernet
    import base64
    env_key = os.environ.get("AADHAAR_ENCRYPTION_KEY", "").strip()
    if env_key:
        return Fernet(env_key.encode())
    derived = hashlib.sha256(b"hedesk-aadhaar-enc-v1:" + _AADHAAR_KEY).digest()
    return Fernet(base64.urlsafe_b64encode(derived))

def aadhaar_storage_fields(value) -> dict:
    """DB fields for a submitted Aadhaar. {} = leave existing value alone
    (masked placeholder); empty string clears it."""
    digits = normalize_aadhaar(value)
    if digits is None:
        return {}
    if not digits:
        return {"aadhar_number": "", "aadhar_hash": "", "aadhar_last4": "",
                "aadhar_enc": ""}
    return {"aadhar_number": masked_aadhaar(digits[-4:]),
            "aadhar_hash": aadhaar_hash(digits), "aadhar_last4": digits[-4:],
            "aadhar_enc": _aadhaar_fernet().encrypt(digits.encode()).decode()}

AADHAAR_VIEW_ROLES = ("admin", "doctor", "receptionist", "reception",
                      "nurse", "super_admin")

def can_view_aadhaar(user) -> bool:
    return str((user or {}).get("role") or "").strip().lower() in AADHAAR_VIEW_ROLES

def reveal_patient_aadhaar(doc, user=None):
    """Patient record/entry view: full Aadhaar for authorized staff only;
    everyone else gets the masked form. Hash/enc never leave the API."""
    if not isinstance(doc, dict):
        return doc
    if user is not None and not can_view_aadhaar(user):
        return mask_patient_aadhaar(doc)
    enc = doc.pop("aadhar_enc", None)
    doc.pop("aadhar_hash", None)
    full = ""
    if enc:
        try:
            full = _aadhaar_fernet().decrypt(str(enc).encode()).decode()
        except Exception:
            full = ""  # key rotated/unreadable -> fall back to masked
    if not full:  # legacy plaintext row
        digits = re.sub(r"\D", "", str(doc.get("aadhar_number") or ""))
        full = digits if len(digits) == 12 else ""
    if full:
        doc["aadhar_number"] = full
        doc["aadhar_last4"] = full[-4:]
    else:
        mask_patient_aadhaar(doc)
    return doc

def mask_patient_aadhaar(doc):
    """Strip hash + hide any legacy plaintext before a patient doc leaves
    the API. Mutates and returns the dict (None-safe)."""
    if not isinstance(doc, dict):
        return doc
    doc.pop("aadhar_hash", None)
    doc.pop("aadhar_enc", None)
    last4 = str(doc.get("aadhar_last4") or "")
    raw = str(doc.get("aadhar_number") or "")
    if not last4:
        digits = re.sub(r"\D", "", raw)
        last4 = digits[-4:] if len(digits) >= 4 else ""
    doc["aadhar_last4"] = last4
    doc["aadhar_number"] = masked_aadhaar(last4)
    return doc

def aadhaar_search_clauses(q: str) -> list:
    """Mongo $or clauses to find a patient by full Aadhaar (hashed, plus
    legacy plaintext rows) or by its last 4 digits. Never logs the number."""
    text = str(q or "").strip()
    digits = re.sub(r"[\s-]", "", text)
    if re.fullmatch(r"\d{12}", digits):
        return [{"aadhar_hash": aadhaar_hash(digits)},
                {"aadhar_number": digits},
                {"aadhar_number": f"{digits[:4]} {digits[4:8]} {digits[8:]}"}]
    if re.fullmatch(r"\d{4}", digits):
        return [{"aadhar_last4": digits},
                {"aadhar_number": {"$regex": digits + "$"}}]
    return []

class PatientCreate(BaseModel):
    name: str
    age: int
    gender: Literal["male", "female", "other"]
    phone: str
    address: Optional[str] = ""
    blood_group: Optional[str] = ""
    aadhar_number: Optional[str] = ""
    abha_id: Optional[str] = ""          # ABHA / ABDM health ID (stored, verification is V2)
    attendant_name: Optional[str] = ""
    attendant_phone: Optional[str] = ""
    emergency_contact: Optional[str] = ""
    allergies: Optional[str] = ""
    problem_list: Optional[List[str]] = []   # chronic problems, e.g. ["Diabetes", "Hypertension"]
    date_of_birth: Optional[str] = ""        # YYYY-MM-DD (age stays the display field)
    registration_type: Optional[Literal["walk_in", "appointment", "emergency"]] = "walk_in"

    @field_validator("aadhar_number")
    @classmethod
    def _check_aadhaar(cls, v):
        digits = normalize_aadhaar(v)  # raises ValueError -> 422
        return v if digits is None else digits

class PatientUpdate(BaseModel):
    name: Optional[str] = None
    age: Optional[int] = None
    gender: Optional[str] = None
    phone: Optional[str] = None
    address: Optional[str] = None
    blood_group: Optional[str] = None
    aadhar_number: Optional[str] = None
    abha_id: Optional[str] = None
    attendant_name: Optional[str] = None
    attendant_phone: Optional[str] = None
    emergency_contact: Optional[str] = None
    allergies: Optional[str] = None
    problem_list: Optional[List[str]] = None
    date_of_birth: Optional[str] = None

    @field_validator("aadhar_number")
    @classmethod
    def _check_aadhaar(cls, v):
        if v is None:
            return v
        digits = normalize_aadhaar(v)
        return v if digits is None else digits

class VisitCreate(BaseModel):
    patient_id: str
    symptoms: str = ""                       # chief complaints
    diagnosis: str = ""
    prescription: str = ""
    fee: float = 500.0
    prescription_image_path: Optional[str] = None
    # EMR depth (all optional, backward compatible)
    appointment_id: Optional[str] = None
    branch_id: Optional[str] = None
    vitals: Optional[Vitals] = None
    history: Optional[str] = ""
    examination: Optional[str] = ""
    icd10_code: Optional[str] = None
    icd10_label: Optional[str] = None
    investigations: Optional[List[str]] = []
    advice: Optional[str] = ""
    follow_up_date: Optional[str] = None     # YYYY-MM-DD -> auto follow-up
    follow_up_reason: Optional[str] = ""
    attachments: Optional[List[AttachmentRef]] = []

class AppointmentCreate(BaseModel):
    patient_id: str
    doctor_id: Optional[str] = None
    date_time: str  # ISO format
    duration_minutes: int = 30
    reason: str = ""
    type: Literal["scheduled", "walk_in"] = "scheduled"
    branch_id: Optional[str] = None

class WalkInCreate(BaseModel):
    patient_id: str
    doctor_id: Optional[str] = None
    reason: str = ""
    branch_id: Optional[str] = None

class QueueStatusUpdate(BaseModel):
    # Accepts both the legacy vocabulary and the canonical lifecycle values.
    queue_status: Literal[
        "waiting", "in_progress", "done", "skipped",
        "called", "in_consultation", "completed", "cancelled",
    ]


class QueueAssignDoctor(BaseModel):
    doctor_id: str


class QueuePriorityUpdate(BaseModel):
    priority: bool = True
    reason: Optional[str] = None


class QueueReorder(BaseModel):
    appointment_ids: List[str]


class QueueCheckIn(BaseModel):
    patient_id: str
    doctor_id: Optional[str] = None
    reason: Optional[str] = ""
    priority: bool = False
    branch_id: Optional[str] = None

class RescheduleRequest(BaseModel):
    date_time: str
    doctor_id: Optional[str] = None
    duration_minutes: Optional[int] = None

class WeeklyHourBlock(BaseModel):
    start: str  # "HH:MM"
    end: str    # "HH:MM"

class DoctorScheduleUpdate(BaseModel):
    slot_duration_minutes: Optional[int] = None
    weekly_hours: Optional[dict] = None  # {mon: [{start,end},...], ...}
    leaves: Optional[List[str]] = None    # ["YYYY-MM-DD", ...]

class AppointmentStatusUpdate(BaseModel):
    status: Literal["scheduled", "completed", "cancelled", "no_show"]

class InvoiceUpdate(BaseModel):
    status: Literal["draft", "paid", "unpaid", "partial", "partially_paid", "cancelled"]
    payment_method: Optional[Literal["cash", "upi", "card", "bank_transfer", "mixed"]] = None
    cancel_reason: Optional[str] = None

class InvoiceLineItem(BaseModel):
    description: str
    quantity: Optional[float] = 1
    unit_price: float
    amount: Optional[float] = None  # if omitted = quantity * unit_price
    service_id: Optional[str] = None

class InvoiceDiscount(BaseModel):
    kind: Literal["amount", "percent"] = "amount"
    value: float = 0

class InvoicePayment(BaseModel):
    method: Literal["cash", "upi", "card", "bank_transfer", "other"]
    amount: float
    ref: Optional[str] = None  # txn ref/last4/UTR
    paid_at: Optional[str] = None  # ISO; defaults to now

class InvoiceCreate(BaseModel):
    patient_id: str
    amount: Optional[float] = None  # legacy flat amount; ignored if `items` provided
    items: Optional[List[InvoiceLineItem]] = None
    discount: Optional[InvoiceDiscount] = None
    tax_pct: Optional[float] = 0
    payments: Optional[List[InvoicePayment]] = None
    payment_method: Optional[Literal["cash", "upi", "card", "bank_transfer", "other", "mixed"]] = None
    status: Optional[Literal["draft", "paid", "unpaid", "partial", "partially_paid"]] = "unpaid"
    notes: Optional[str] = None
    # Links back to the encounter this invoice belongs to (Patient → Visit → Invoice → Payments)
    visit_id: Optional[str] = None
    appointment_id: Optional[str] = None
    branch_id: Optional[str] = None

class ServiceCreate(BaseModel):
    name: str
    default_price: float
    category: Optional[str] = None
    tax_pct: Optional[float] = 0
    code: Optional[str] = None

class ServiceUpdate(BaseModel):
    name: Optional[str] = None
    default_price: Optional[float] = None
    category: Optional[str] = None
    tax_pct: Optional[float] = None
    code: Optional[str] = None
    is_active: Optional[bool] = None

class SMSReminderRequest(BaseModel):
    appointment_id: str

class ForgotPasswordRequest(BaseModel):
    email: EmailStr

class ResetPasswordRequest(BaseModel):
    token: str
    new_password: str

class CheckoutRequest(BaseModel):
    plan_id: Literal["basic", "pro", "basic_annual", "pro_annual", "hospital", "hospital_annual"]
    origin_url: str
    coupon_code: Optional[str] = None

class TeamMemberCreate(BaseModel):
    email: EmailStr
    password: str
    name: str
    # Hospital RBAC roles included; module access enforced in routes/hospital.py
    role: Literal["admin", "doctor", "receptionist", "nurse", "pharmacist", "lab_tech", "accountant"]
    specialty: Optional[str] = None
    reg_no: Optional[str] = None          # medical council registration no.
    qualifications: Optional[str] = None
    signature: Optional[str] = None
    # Doctor profile (role=doctor): shown in appointments/queue/prescription/microsite
    phone: Optional[str] = None
    consultation_fee: Optional[float] = Field(None, ge=0, le=100000)
    consultation_days: Optional[List[str]] = None   # mon..sun
    consultation_start: Optional[str] = None        # HH:MM
    consultation_end: Optional[str] = None          # HH:MM
    slot_duration_minutes: Optional[int] = None

class MicrositeService(BaseModel):
    title: str = ""
    description: str = ""
    price_label: str = ""

class MicrositeTestimonial(BaseModel):
    name: str = ""
    text: str = ""
    rating: int = 5

class MicrositeSettings(BaseModel):
    """Editable full landing-page content for each clinic microsite."""
    hero_title: str = ""
    hero_subtitle: str = ""
    about: str = ""
    email: str = ""
    whatsapp: str = ""
    services: List[MicrositeService] = []
    testimonials: List[MicrositeTestimonial] = []
    gallery_file_ids: List[str] = []
    timings: dict = {}
    map_url: str = ""
    instagram_url: str = ""
    facebook_url: str = ""
    seo_title: str = ""
    seo_description: str = ""
    # Builder = HeDesk sections. Custom = clinic HTML/CSS/JS rendered only
    # inside a sandboxed iframe (allow-scripts, opaque origin) on the
    # microsite home page; never injected into the HeDesk app DOM.
    content_mode: Literal["builder", "custom"] = "builder"
    custom_html: str = Field(default="", max_length=100000)
    custom_css: str = Field(default="", max_length=50000)
    custom_js: str = Field(default="", max_length=50000)
    show_services: bool = True
    show_doctors: bool = True
    show_gallery: bool = True
    show_testimonials: bool = True
    show_timings: bool = True
    show_map: bool = True

_MICROSITE_DAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")

def _microsite_url(value) -> str:
    value = str(value or "").strip()[:500]
    return value if value.lower().startswith(("https://", "http://")) else ""

def sanitize_microsite(raw) -> dict:
    """Public-safe, bounded microsite content (also used on save)."""
    raw = raw.model_dump() if hasattr(raw, "model_dump") else (raw or {})
    if not isinstance(raw, dict):
        raw = {}
    def text(key, cap):
        return str(raw.get(key) or "").strip()[:cap]
    services = []
    for item in (raw.get("services") or [])[:24]:
        if not isinstance(item, dict):
            continue
        title = str(item.get("title") or "").strip()[:100]
        if title:
            services.append({
                "title": title,
                "description": str(item.get("description") or "").strip()[:400],
                "price_label": str(item.get("price_label") or "").strip()[:60],
            })
    testimonials = []
    for item in (raw.get("testimonials") or [])[:24]:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name") or "").strip()[:80]
        body = str(item.get("text") or "").strip()[:600]
        if name and body:
            try:
                rating = int(item.get("rating") or 5)
            except (TypeError, ValueError):
                rating = 5
            testimonials.append({"name": name, "text": body,
                                 "rating": max(1, min(5, rating))})
    gallery = []
    for fid in (raw.get("gallery_file_ids") or [])[:12]:
        fid = str(fid or "").strip()
        if re.fullmatch(r"[A-Za-z0-9_-]{8,80}", fid) and fid not in gallery:
            gallery.append(fid)
    raw_timings = raw.get("timings") if isinstance(raw.get("timings"), dict) else {}
    timings = {day: str(raw_timings.get(day) or "").strip()[:80]
               for day in _MICROSITE_DAYS if str(raw_timings.get(day) or "").strip()}
    email = text("email", 160)
    if email and not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email):
        email = ""
    def code(key, cap):
        # Preserve formatting; only bound size. Safety comes from the
        # sandboxed iframe + CSP at render time, not from stripping code.
        value = raw.get(key)
        return value[:cap] if isinstance(value, str) else ""
    return {
        "hero_title": text("hero_title", 140),
        "hero_subtitle": text("hero_subtitle", 400),
        "about": text("about", 3000),
        "email": email,
        "whatsapp": re.sub(r"[^0-9+]", "", text("whatsapp", 20))[:16],
        "services": services,
        "testimonials": testimonials,
        "gallery_file_ids": gallery,
        "timings": timings,
        "map_url": _microsite_url(raw.get("map_url")),
        "instagram_url": _microsite_url(raw.get("instagram_url")),
        "facebook_url": _microsite_url(raw.get("facebook_url")),
        "seo_title": text("seo_title", 120),
        "seo_description": text("seo_description", 320),
        "show_services": raw.get("show_services") is not False,
        "show_doctors": raw.get("show_doctors") is not False,
        "show_gallery": raw.get("show_gallery") is not False,
        "show_testimonials": raw.get("show_testimonials") is not False,
        "show_timings": raw.get("show_timings") is not False,
        "show_map": raw.get("show_map") is not False,
        "content_mode": "custom" if raw.get("content_mode") == "custom" else "builder",
        "custom_html": code("custom_html", 100000),
        "custom_css": code("custom_css", 50000),
        "custom_js": code("custom_js", 50000),
    }

class ClinicSettingsUpdate(BaseModel):
    name: Optional[str] = None
    address: Optional[str] = None
    phone: Optional[str] = None
    gstin: Optional[str] = None
    license_number: Optional[str] = None
    default_consultation_fee: Optional[float] = None
    logo_file_id: Optional[str] = None
    banner_file_id: Optional[str] = None
    primary_color: Optional[str] = None  # hex string like "#2563EB"
    # Letterhead for invoice/bill/prescription documents
    secondary_color: Optional[str] = None
    letterhead_header_file_id: Optional[str] = None
    letterhead_footer_file_id: Optional[str] = None
    # Full-page own letterhead (PDF or image) used as page background;
    # prescription/invoice content is overlaid inside these margins (mm).
    letterhead_background_file_id: Optional[str] = None
    letterhead_margin_top_mm: Optional[float] = None
    letterhead_margin_bottom_mm: Optional[float] = None
    letterhead_margin_left_mm: Optional[float] = None
    letterhead_margin_right_mm: Optional[float] = None
    signature_file_id: Optional[str] = None
    letterhead_header_text: Optional[str] = None
    letterhead_footer_text: Optional[str] = None
    document_page_size: Optional[Literal["A4", "A5"]] = None
    letterhead_enabled: Optional[bool] = None
    tagline: Optional[str] = None
    pdf_theme: Optional[Literal["classic", "modern", "bold"]] = None
    upi_vpa: Optional[str] = None  # e.g. "clinic@upi"
    upi_payee_name: Optional[str] = None  # human-friendly payee name shown in UPI apps
    # Clinic-level doctor defaults for prescriptions (per-doctor fields on the
    # user record take precedence when set)
    doctor_reg_no: Optional[str] = None
    doctor_specialty: Optional[str] = None
    doctor_qualifications: Optional[str] = None
    doctor_signature: Optional[str] = None
    microsite: Optional[MicrositeSettings] = None

class ClinicStatusUpdate(BaseModel):
    status: Literal["open", "closed", "holiday", "emergency"]
    status_message: Optional[str] = ""
    status_until: Optional[str] = None  # ISO date string
    notify_patients: bool = False

class PublicBookingRequest(BaseModel):
    patient_name: str
    phone: str
    doctor_id: str
    date_time: str  # ISO
    reason: Optional[str] = ""
    age: Optional[int] = None
    gender: Optional[Literal["male", "female", "other"]] = None

class ClinicSlugUpdate(BaseModel):
    slug: str

class RazorpayOrderRequest(BaseModel):
    plan_id: Literal["basic", "pro", "basic_annual", "pro_annual", "hospital", "hospital_annual"]
    coupon_code: Optional[str] = None

class RazorpayVerifyRequest(BaseModel):
    razorpay_order_id: str
    razorpay_payment_id: str
    razorpay_signature: str

class PrescriptionMedicine(BaseModel):
    name: str
    dosage: Optional[str] = ""
    frequency: Optional[str] = ""
    duration: Optional[str] = ""
    instructions: Optional[str] = ""
    # Pharmacy link — set when the doctor picked the medicine from the clinic catalogue
    medicine_id: Optional[str] = None
    quantity: Optional[float] = None  # units to dispense (strips/bottles/tablets)

class PrescriptionCreate(BaseModel):
    patient_id: str
    appointment_id: Optional[str] = None
    date: Optional[str] = None  # ISO date string; defaults to today
    diagnosis: str = ""
    medicines: List[PrescriptionMedicine] = []
    notes: Optional[str] = ""
    # EMR depth (all optional, backward compatible)
    branch_id: Optional[str] = None
    complaints: Optional[str] = ""
    vitals: Optional[Vitals] = None
    history: Optional[str] = ""
    examination: Optional[str] = ""
    icd10_code: Optional[str] = None
    icd10_label: Optional[str] = None
    investigations: Optional[List[str]] = []
    advice: Optional[str] = ""
    follow_up_date: Optional[str] = None     # YYYY-MM-DD -> auto follow-up
    follow_up_reason: Optional[str] = ""
    attachments: Optional[List[AttachmentRef]] = []

class PrescriptionUpdate(BaseModel):
    diagnosis: Optional[str] = None
    medicines: Optional[List[PrescriptionMedicine]] = None
    notes: Optional[str] = None
    date: Optional[str] = None
    complaints: Optional[str] = None
    vitals: Optional[Vitals] = None
    history: Optional[str] = None
    examination: Optional[str] = None
    icd10_code: Optional[str] = None
    icd10_label: Optional[str] = None
    investigations: Optional[List[str]] = None
    advice: Optional[str] = None
    follow_up_date: Optional[str] = None
    follow_up_reason: Optional[str] = None
    attachments: Optional[List[AttachmentRef]] = None

# ----------------------- RBAC Helpers -----------------------
async def require_super_admin(user: dict = Depends(get_current_user)):
    if user.get("role") != "super_admin":
        raise HTTPException(status_code=403, detail="Super admin access required")
    return user

async def require_admin_or_doctor(user: dict = Depends(get_current_user)):
    if user.get("role") not in ("admin", "doctor", "super_admin"):
        raise HTTPException(status_code=403, detail="Insufficient permissions")
    return user

async def require_billing_access(user: dict = Depends(get_current_user)):
    """Invoices + payment collection. Reception collects money at the front desk,
    so receptionists are included alongside admin/doctor."""
    if user.get("role") not in ("admin", "doctor", "receptionist", "accountant", "super_admin"):
        raise HTTPException(status_code=403, detail="Insufficient permissions")
    return user

async def require_queue_control(user: dict = Depends(get_current_user)):
    """CALL NEXT / START / SKIP / RECALL / COMPLETE — the doctor drives the queue."""
    if user.get("role") not in ("doctor", "admin", "super_admin"):
        raise HTTPException(status_code=403, detail="Only the doctor or an admin can control the queue")
    return user

async def require_queue_manage(user: dict = Depends(get_current_user)):
    """Queue preparation — check-in, doctor assignment, priority, reordering."""
    if user.get("role") not in ("admin", "receptionist", "super_admin"):
        raise HTTPException(status_code=403, detail="Only reception or an admin can manage queue order")
    return user

async def require_pharmacy_access(user: dict = Depends(get_current_user)):
    """Pharmacy catalogue, stock receiving and dispensing."""
    if user.get("role") not in ("admin", "doctor", "receptionist", "pharmacist", "super_admin"):
        raise HTTPException(status_code=403, detail="Insufficient permissions")
    await assert_feature_enabled(user.get("clinic_id"), "pharmacy")
    return user


def require_roles(*roles, detail="Insufficient permissions"):
    """Dependency factory: only the named roles (super_admin always allowed
    only when explicitly listed)."""
    async def _guard(user: dict = Depends(get_current_user)):
        if user.get("role") not in roles:
            raise HTTPException(status_code=403, detail=detail)
        return user
    return _guard


# Clinical writes (prescriptions, visits): doctor/admin only. Reception,
# nurse, pharmacist, accountant and lab roles must not create clinical records.
require_clinical_write = require_roles(
    "admin", "doctor", "super_admin",
    detail="Only a doctor or admin can create clinical records")

# Front-desk operations (bookings, check-in, follow-ups): reception included,
# pharmacist/accountant/lab excluded.
require_front_desk = require_roles(
    "admin", "doctor", "receptionist", "super_admin",
    detail="Insufficient permissions")


# ----------------------- Per-clinic module switches -----------------------
# Switched from the platform control panel (adm.hedesk.help). Plan defaults are
# all-on so an existing clinic never silently loses a module; the panel can turn
# any module off for one clinic, or back on again.
PLATFORM_FEATURES = ("pharmacy", "whatsapp", "templates", "microsite", "patient_app")
FEATURE_LABELS = {
    "pharmacy": "Pharmacy & inventory",
    "whatsapp": "WhatsApp messaging",
    "templates": "Document templates",
    "microsite": "Public microsite",
    "patient_app": "Patient app",
}


async def get_clinic_features(clinic_id: Optional[str]) -> dict:
    base = {f: True for f in PLATFORM_FEATURES}
    if clinic_id == "super":
        return base
    if not clinic_id:
        # Fail closed: no clinic = no modules (was all-on).
        return {f: False for f in PLATFORM_FEATURES}
    clinic = await db.clinics.find_one({"clinic_id": clinic_id}, {"_id": 0, "features": 1})
    if not clinic:
        return {f: False for f in PLATFORM_FEATURES}
    for key, value in (clinic.get("features") or {}).items():
        if key in base and isinstance(value, bool):
            base[key] = value
    return base


async def assert_feature_enabled(clinic_id: Optional[str], feature: str):
    features = await get_clinic_features(clinic_id)
    if not features.get(feature, False):
        raise HTTPException(
            status_code=403,
            detail=f"{FEATURE_LABELS.get(feature, feature)} is switched off for this clinic.",
        )


def require_feature(feature: str, base_dep=None):
    """Dependency factory: role check (optional) + per-clinic module switch."""
    dep = base_dep or get_current_user

    async def _guard(user: dict = Depends(dep)):
        await assert_feature_enabled(user.get("clinic_id"), feature)
        return user

    return _guard


# ----------------------- Subscription entitlements -----------------------
TRIAL_READ_ONLY_DETAIL = (
    "Your 14-day free trial has ended. Your data is safe — upgrade to Basic or Pro "
    "to continue adding appointments, invoices and patient records."
)

PLAN_UPGRADE_DETAIL = {
    "sms_reminders": "SMS appointment reminders require the Pro plan (₹899/mo).",
    "revenue_analytics": "Revenue analytics require the Pro plan (₹899/mo).",
    "prescription_uploads": "Prescription image uploads require the Pro plan (₹899/mo).",
    "doctor_accounts": "Additional doctor accounts require the Pro plan (₹899/mo).",
    "hospital": "Hospital management requires the Hospital plan (₹1,399/mo or ₹13,990/yr).",
    "branches": "Multiple branches require the Pro plan (₹899/mo, all branches included).",
    "pharmacy": "Pharmacy requires the Pro plan (₹899/mo).",
    "packages": "Treatment packages require the Pro plan (₹899/mo).",
    "recall": "Follow-up recall requires the Pro plan (₹899/mo).",
    "custom_microsite": "Custom HTML/CSS/JS microsite requires the Pro plan (₹899/mo).",
    "patient_app": "Patient booking app is a Pro feature (coming soon).",
}


_ent_cache = {}
_ENT_TTL = 45.0
_paid_no_expiry_warned = set()
def invalidate_entitlements(clinic_id):
    _ent_cache.pop(clinic_id, None)
CLINIC_ROLES=("admin","doctor","receptionist","pharmacist","accountant")
HOSPITAL_ROLES=("admin","doctor","receptionist","nurse","pharmacist","lab_tech","accountant")
def allowed_team_roles(account_type):
    return HOSPITAL_ROLES if account_type=="hospital" else CLINIC_ROLES
def validate_team_role(account_type, role):
    """Return error detail or None. Nurse/lab_tech are hospital-only."""
    if role in allowed_team_roles(account_type): return None
    return "That role is available in the hospital system only." if account_type!="hospital" else "That role is not available for hospital accounts."
def allowed_plan_ids(account_type):
    return [k for k,v in PLANS.items() if (v["tier"]=="hospital") == (account_type=="hospital")]
def validate_plan_purchase(account_type, current_plan, plan_id, plan_expires_at=None):
    """Return error detail or None: account-type filter + no downgrade while paid time remains."""
    plan=PLANS.get(plan_id)
    if not plan: return "Invalid plan"
    if plan_id not in allowed_plan_ids(account_type):
        return "Hospital accounts use the Hospital plan." if account_type=="hospital" else "Clinic accounts use Basic or Pro."
    if current_plan in PLAN_RANK and PLAN_RANK[plan["tier"]] < PLAN_RANK[current_plan]:
        exp=plan_expires_at
        if isinstance(exp,str):
            try: exp=datetime.fromisoformat(exp)
            except ValueError: exp=None
        if exp and exp.tzinfo is None: exp=exp.replace(tzinfo=timezone.utc)
        if exp and exp>datetime.now(timezone.utc):
            return "Downgrade blocked while your current plan is active — it would lose paid time. Renew the same plan or contact support."
    return None
async def get_clinic_entitlements(clinic_id: str) -> dict:
    import time as _time
    hit = _ent_cache.get(clinic_id)
    if hit and hit[0] > _time.monotonic():
        out = dict(hit[1]); out["features"] = dict(hit[1]["features"]); return out
    out = await _get_clinic_entitlements_uncached(clinic_id)
    if len(_ent_cache) > 500: _ent_cache.clear()
    _ent_cache[clinic_id] = (_time.monotonic() + _ENT_TTL, out)
    return out

async def _get_clinic_entitlements_uncached(clinic_id: str) -> dict:
    """Full entitlement view for a clinic: plan state + feature flags.

    - trial: pro-tier access while trial_expires_at (or the legacy grace window)
      is in the future; read-only once it lapses.
    - basic/pro: PLAN_FEATURES for the tier until plan_expires_at.
    """
    if clinic_id == "super":
        return {"plan": "pro", "features": dict(PLAN_FEATURES["pro"]), "trial_expires_at": None,
                "plan_expires_at": None, "read_only": False}

    clinic = await db.clinics.find_one(
        {"clinic_id": clinic_id},
        {"_id": 0, "plan": 1, "plan_expires_at": 1, "trial_expires_at": 1, "created_at": 1, "account_type": 1},
    )
    if not clinic:
        # Fail closed (also covers clinic_id=None/unknown): a missing clinic
        # row is expired/read-only, never full Pro.
        return {"plan": "expired", "features": {k: False for k in PLAN_FEATURES["pro"]},
                "trial_expires_at": None, "plan_expires_at": None, "read_only": True,
                "entitlement_warning": "clinic_not_found"}

    now = datetime.now(timezone.utc)
    # No silent trial default: a row with no plan only counts as trial when it
    # actually carries a trial expiry; anything else is unknown -> expired.
    plan = clinic.get("plan") or ("trial" if clinic.get("trial_expires_at") else None)
    expires_at = clinic.get("plan_expires_at")
    trial_expires_at = clinic.get("trial_expires_at")

    def _parse(value):
        if value is None:
            return None
        dt = datetime.fromisoformat(value) if isinstance(value, str) else value
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt

    trial_dt = _parse(trial_expires_at)
    if trial_dt is None and plan == "trial":
        # Grandfathered clinic (pre-trial signup): derive the window from created_at
        # so old clinics keep their current full access until 14 days from now.
        created_dt = _parse(clinic.get("created_at"))
        if created_dt:
            trial_dt = created_dt + timedelta(days=TRIAL_DAYS)

    paid_dt = _parse(expires_at)
    paid_lapsed = plan in ("basic", "pro", "hospital") and paid_dt is not None and paid_dt < now

    trial_active = plan == "trial" and trial_dt is not None and trial_dt >= now
    entitlement_warning = None

    if plan in ("basic", "pro", "hospital") and not paid_lapsed:
        features = dict(PLAN_FEATURES[plan])
        read_only = False
        if paid_dt is None:
            # Grandfathered, deliberately not fail-closed: a paid plan with
            # no plan_expires_at (legacy/manual activation) keeps working so
            # a paying clinic is never cut off by a data gap, but it is
            # flagged + logged once per clinic so it can be backfilled with
            # a real expiry (after which normal lapse rules apply). Trial /
            # unknown / missing-clinic states above/below fail closed.
            entitlement_warning = "paid_plan_missing_expiry"
            if clinic_id not in _paid_no_expiry_warned:
                _paid_no_expiry_warned.add(clinic_id)
                logger.warning("Clinic %s is on paid plan %r with no plan_expires_at; "
                               "grandfathered as active — backfill an expiry.", clinic_id, plan)
    elif trial_active:
        # Hospital signups trial the Hospital tier (₹1,399/mo after trial);
        # clinic signups trial Pro. Legacy accounts default to clinic.
        tier = "hospital" if clinic.get("account_type") == "hospital" else "pro"
        features = dict(PLAN_FEATURES[tier])
        read_only = False
    elif plan == "trial":
        # Trial lapsed: read-only grace. Data stays; writes are blocked by
        # require_write_access on mutating routes.
        features = {k: False for k in PLAN_FEATURES["pro"]}
        read_only = True
        plan = "expired"
    else:  # paid plan lapsed, or unknown/missing plan: fail closed
        features = {k: False for k in PLAN_FEATURES["pro"]}
        read_only = True
        plan = "expired"

    return {
        "account_type": clinic.get("account_type") or "clinic",
        "plan": plan,
        "features": features,
        "trial_expires_at": trial_dt.isoformat() if trial_dt else None,
        "plan_expires_at": paid_dt.isoformat() if paid_dt else None,
        "read_only": read_only,
        "entitlement_warning": entitlement_warning,
    }


async def require_write_access(clinic_id: str):
    """402 when the clinic is in expired/read-only grace mode."""
    ent = await get_clinic_entitlements(clinic_id)
    if ent["read_only"]:
        raise HTTPException(status_code=402, detail=TRIAL_READ_ONLY_DETAIL)
    return ent


async def require_plan_feature(clinic_id: str, feature: str):
    """402 when the clinic's plan does not include the feature."""
    ent = await get_clinic_entitlements(clinic_id)
    if ent["read_only"]:
        raise HTTPException(status_code=402, detail=TRIAL_READ_ONLY_DETAIL)
    if feature not in ent["features"]:
        # Unknown feature name must fail closed, not silently allow.
        raise HTTPException(status_code=402, detail=PLAN_UPGRADE_DETAIL.get(feature, "Upgrade required."))
    allowed = ent["features"][feature]
    if allowed is False:
        raise HTTPException(status_code=402, detail=PLAN_UPGRADE_DETAIL.get(feature, "Upgrade required."))
    # True, an int limit (doctor_accounts — caller enforces count), or None
    # (unlimited doctor_accounts on pro/hospital) all allow.
    return ent


def require_plan(feature: str, base_dep=None):
    """Dependency factory: plan-feature check (402) for staff routes."""
    dep = base_dep or get_current_user

    async def _guard(user: dict = Depends(dep)):
        await require_plan_feature(user.get("clinic_id"), feature)
        return user

    return _guard


# ----------------------- Audit trail -----------------------
async def log_audit(user: dict, action: str, entity_type: str, entity_id: str, meta: Optional[dict] = None):
    """Append a staff action to db.audit_logs (same collection the patient-app API uses).

    Never raises — auditing must not break a clinical workflow.
    """
    try:
        await db.audit_logs.insert_one({
            "audit_id": f"aud_{uuid.uuid4().hex[:12]}",
            "event": action,
            "source": "staff",
            "clinic_id": user.get("clinic_id"),
            "user_id": user.get("user_id"),
            "user_name": user.get("name"),
            "role": user.get("role"),
            "entity_type": entity_type,
            "entity_id": entity_id,
            "meta": meta or {},
            "created_at": datetime.now(timezone.utc).isoformat(),
        })
    except Exception as e:  # pragma: no cover - audit is best-effort
        logger.warning(f"Audit log failed for {action}/{entity_id}: {e}")

# ----------------------- Slug helpers -----------------------
def _slugify(name: str) -> str:
    """Convert clinic name to URL-safe slug."""
    s = (name or "").strip().lower()
    s = re.sub(r"[^a-z0-9\s-]", "", s)
    s = re.sub(r"\s+", "-", s)
    s = re.sub(r"-+", "-", s).strip("-")
    return s[:48] or "clinic"

async def _unique_slug(base: str, exclude_clinic_id: Optional[str] = None) -> str:
    """Return a unique slug (append -2, -3 if taken)."""
    base = _slugify(base)
    candidate = base
    i = 1
    while True:
        q = {"slug": candidate}
        if exclude_clinic_id:
            q["clinic_id"] = {"$ne": exclude_clinic_id}
        if await db.clinics.find_one(q, {"_id": 0, "clinic_id": 1}) is None:
            return candidate
        i += 1
        candidate = f"{base}-{i}"
        if i > 999:
            return f"{base}-{uuid.uuid4().hex[:6]}"

async def _ensure_clinic_slug(clinic: dict) -> str:
    if clinic.get("slug"):
        return clinic["slug"]
    slug = await _unique_slug(clinic.get("name") or "clinic")
    await db.clinics.update_one({"clinic_id": clinic["clinic_id"]}, {"$set": {"slug": slug}})
    return slug

async def get_clinic_plan(clinic_id: str) -> str:
    if clinic_id == "super":
        return "pro"
    ent = await get_clinic_entitlements(clinic_id)
    return ent["plan"]


# ----------------------- Clinic filter helper -----------------------
# ----------------------- Helper -----------------------
def clinic_filter(user: dict) -> dict:
    return {"clinic_id": user["clinic_id"]}


# ----------------------- Late-defined model (was inside route module) -----------------------
class TeamMemberUpdate(BaseModel):
    name: Optional[str] = None
    role: Optional[Literal["admin", "doctor", "receptionist", "nurse", "pharmacist", "lab_tech", "accountant"]] = None
    specialty: Optional[str] = None
    reg_no: Optional[str] = None
    qualifications: Optional[str] = None
    signature: Optional[str] = None
    phone: Optional[str] = None
    consultation_fee: Optional[float] = Field(None, ge=0, le=100000)
    consultation_days: Optional[List[str]] = None
    consultation_start: Optional[str] = None
    consultation_end: Optional[str] = None
    slot_duration_minutes: Optional[int] = None


# ----------------------- Shared schedule helpers -----------------------
DEFAULT_WEEKLY_HOURS = {
    "mon": [{"start": "09:00", "end": "13:00"}, {"start": "14:00", "end": "18:00"}],
    "tue": [{"start": "09:00", "end": "13:00"}, {"start": "14:00", "end": "18:00"}],
    "wed": [{"start": "09:00", "end": "13:00"}, {"start": "14:00", "end": "18:00"}],
    "thu": [{"start": "09:00", "end": "13:00"}, {"start": "14:00", "end": "18:00"}],
    "fri": [{"start": "09:00", "end": "13:00"}, {"start": "14:00", "end": "18:00"}],
    "sat": [{"start": "09:00", "end": "13:00"}],
    "sun": [],
}
WEEKDAY_KEYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]

def _default_schedule(clinic_id: str, doctor_id: str) -> dict:
    return {
        "clinic_id": clinic_id,
        "doctor_id": doctor_id,
        "slot_duration_minutes": 30,
        "weekly_hours": DEFAULT_WEEKLY_HOURS,
        "leaves": [],
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }
def _hhmm_to_minutes(s: str) -> int:
    h, m = s.split(":")
    return int(h) * 60 + int(m)

def _minutes_to_hhmm(mins: int) -> str:
    return f"{mins // 60:02d}:{mins % 60:02d}"

# ----------------------- Shared queue helpers -----------------------
# IST is imported from appointment_time (Asia/Kolkata, UTC+05:30).

def _today_iso_bounds():
    # Clinic-local (IST) date: UTC date lags IST 00:00-05:29, which hid
    # early-morning queue entries and reset tokens mid-morning.
    today = datetime.now(IST).strftime("%Y-%m-%d")
    return f"{today}T00:00:00", f"{today}T23:59:59", today


# Canonical queue lifecycle. `in_progress` / `done` are the legacy values still
# present on older appointment documents and in the legacy API surface.
QUEUE_STATUSES = ["waiting", "called", "in_consultation", "completed", "skipped", "cancelled"]
LEGACY_TO_CANONICAL = {"in_progress": "in_consultation", "done": "completed"}
CANONICAL_TO_LEGACY = {
    "waiting": "waiting",
    "called": "waiting",          # legacy clients only knew waiting/in_progress/done/skipped
    "in_consultation": "in_progress",
    "completed": "done",
    "skipped": "skipped",
    "cancelled": "skipped",
}
QUEUE_ACTIVE_STATUSES = ["waiting", "called", "in_consultation"]


def normalize_queue_status(status: Optional[str]) -> Optional[str]:
    """Map any accepted queue status (legacy or canonical) to the canonical value."""
    if not status:
        return status
    return LEGACY_TO_CANONICAL.get(status, status)


def legacy_queue_status(status: Optional[str]) -> Optional[str]:
    """Map a canonical status back to the legacy vocabulary for old API responses."""
    if not status:
        return status
    return CANONICAL_TO_LEGACY.get(status, status)


def queue_today_query(clinic_id: str, doctor_id: Optional[str] = None) -> dict:
    """Match today's queue entries. Handles both new docs (queue_date) and legacy
    docs that only carry date_time."""
    start, end, today = _today_iso_bounds()
    q = {
        "clinic_id": clinic_id,
        "queue_status": {"$exists": True, "$ne": None},
        "$or": [
            {"queue_date": today},
            {"queue_date": {"$exists": False}, "date_time": {"$gte": start, "$lte": end}},
        ],
    }
    if doctor_id:
        q["doctor_id"] = doctor_id
    return q


def queue_sort_key(a: dict):
    """Priority first, then explicit position, then walk-in token / appointment time."""
    priority = 0 if a.get("priority") else 1
    position = a.get("position")
    if position is None:
        position = 10_000 + (a.get("queue_number") or 0)
    if a.get("type") == "walk_in":
        secondary = (0, a.get("queue_number") or 0)
    else:
        secondary = (1, a.get("date_time") or "")
    return (priority, position, secondary)


async def bump_queue_version(clinic_id: str) -> int:
    """Increment the clinic's queue revision. The SSE stream watches this counter so
    every connected reception/doctor screen refreshes the instant anything changes."""
    doc = await db.queue_versions.find_one_and_update(
        {"clinic_id": clinic_id},
        {"$inc": {"version": 1}, "$set": {"updated_at": datetime.now(timezone.utc).isoformat()}},
        upsert=True,
        return_document=True,
    )
    if not doc or "version" not in doc:
        doc = await db.queue_versions.find_one({"clinic_id": clinic_id})
    return int((doc or {}).get("version") or 1)


async def get_queue_version(clinic_id: str) -> int:
    doc = await db.queue_versions.find_one({"clinic_id": clinic_id}, {"_id": 0, "version": 1})
    return int((doc or {}).get("version") or 0)


async def next_queue_position(clinic_id: str) -> int:
    """Next free position for today's queue (1-based)."""
    count = await db.appointments.count_documents(queue_today_query(clinic_id))
    return count + 1


# ----------------------- Shared MSG91 helpers -----------------------
def _format_msg91_mobile(phone: str) -> str:
    """Convert '+91 98765 43210' / '+919876543210' / '9876543210' → '919876543210' (12 digits, no plus)."""
    digits = "".join(ch for ch in (phone or "") if ch.isdigit())
    if digits.startswith("91") and len(digits) == 12:
        return digits
    if len(digits) == 10:
        return "91" + digits
    return digits  # fallback; MSG91 will reject malformed numbers

def _send_msg91_sms_sync(mobile: str, variables: dict) -> dict:
    """Call MSG91 V5 Flow API. Returns {ok, message, raw}."""
    if not (MSG91_AUTH_KEY and MSG91_TEMPLATE_ID):
        return {
            "ok": False,
            "configured": False,
            "message": "MSG91 not configured. Add MSG91_AUTH_KEY and MSG91_TEMPLATE_ID to backend .env to enable real SMS.",
        }
    try:
        resp = requests.post(
            "https://api.msg91.com/api/v5/flow/",
            headers={"authkey": MSG91_AUTH_KEY, "Content-Type": "application/json"},
            json={"template_id": MSG91_TEMPLATE_ID, "mobile": mobile, "country": "91", **variables},
            timeout=15,
        )
        ok = resp.status_code == 200
        try:
            raw = resp.json()
        except ValueError:
            raw = {"text": resp.text}
        msg = "SMS sent successfully via MSG91" if ok else f"MSG91 error: {raw}"
        # MSG91 returns 200 even for some logical errors; check 'type'
        if ok and isinstance(raw, dict) and raw.get("type") == "error":
            ok = False
            msg = f"MSG91 rejected the SMS: {raw.get('message', raw)}"
        return {"ok": ok, "configured": True, "message": msg, "raw": raw}
    except Exception as e:
        logger.error(f"MSG91 send failed: {e}")
        return {"ok": False, "configured": True, "message": f"MSG91 request failed: {e}"}

async def send_msg91_sms(mobile: str, variables: dict) -> dict:
    return await asyncio.to_thread(_send_msg91_sms_sync, mobile, variables)




# Auto re-export everything for "from core import *"
# Python normally skips _underscore names with star-imports — but we have helpers
# like _slugify, _format_msg91_mobile, etc. that route modules need. Rather than
# maintain a manual __all__ list (which the iteration_12 refactor proved is a
# maintenance hazard — see StripeCheckout/CheckoutSessionRequest miss), we
# compute it dynamically: include every name except dunders and modules.
import types as _types
__all__ = [
    _n for _n in dir()
    if not _n.startswith("__")
    and not isinstance(globals().get(_n), _types.ModuleType)
]

