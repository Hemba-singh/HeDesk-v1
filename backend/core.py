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
from pydantic import BaseModel, Field, EmailStr

from emergentintegrations.payments.stripe.checkout import (
    StripeCheckout,
    CheckoutSessionRequest,
)

# ----------------------- Config -----------------------
mongo_url = os.environ['MONGO_URL']
client = AsyncIOMotorClient(mongo_url)
db = client[os.environ['DB_NAME']]

JWT_SECRET = os.environ['JWT_SECRET']
JWT_ALGORITHM = "HS256"
EMERGENT_LLM_KEY = os.environ.get('EMERGENT_LLM_KEY', '')
APP_NAME = os.environ.get('APP_NAME', 'hedesk')
STRIPE_API_KEY = os.environ.get('STRIPE_API_KEY', '')
RESEND_API_KEY = os.environ.get('RESEND_API_KEY', '')
SENDER_EMAIL = os.environ.get('SENDER_EMAIL', 'onboarding@resend.dev')
RAZORPAY_KEY_ID = os.environ.get('RAZORPAY_KEY_ID', '')
RAZORPAY_KEY_SECRET = os.environ.get('RAZORPAY_KEY_SECRET', '')
MSG91_AUTH_KEY = os.environ.get('MSG91_AUTH_KEY', '')
WASENDER_API_KEY = os.environ.get('WASENDER_API_KEY', '')
WASENDER_BASE_URL = os.environ.get('WASENDER_BASE_URL', 'https://wasenderapi.com/api')
MSG91_TEMPLATE_ID = os.environ.get('MSG91_TEMPLATE_ID', '')
MSG91_SENDER_ID = os.environ.get('MSG91_SENDER_ID', '')
PATIENT_APP_API_KEY = os.environ.get('PATIENT_APP_API_KEY', '')
PATIENT_JWT_SECRET = os.environ.get('PATIENT_JWT_SECRET', JWT_SECRET + '_patient')

if RESEND_API_KEY:
    resend.api_key = RESEND_API_KEY

razorpay_client = None
if RAZORPAY_KEY_ID and RAZORPAY_KEY_SECRET:
    razorpay_client = razorpay.Client(auth=(RAZORPAY_KEY_ID, RAZORPAY_KEY_SECRET))

# Subscription plans (server-side defined; never trust frontend amounts)
PLANS = {
    "basic": {"name": "Basic", "amount": 699.0, "currency": "inr"},
    "pro": {"name": "Pro", "amount": 899.0, "currency": "inr"},
}
STORAGE_URL = "https://integrations.emergentagent.com/objstore/api/v1/storage"

logger = logging.getLogger(__name__)
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')

app = FastAPI(title="hedesk API")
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

def put_object(path: str, data: bytes, content_type: str) -> dict:
    key = init_storage()
    if not key:
        raise HTTPException(status_code=500, detail="Storage not available")
    resp = requests.put(
        f"{STORAGE_URL}/objects/{path}",
        headers={"X-Storage-Key": key, "Content-Type": content_type},
        data=data, timeout=120
    )
    resp.raise_for_status()
    return resp.json()

def get_object(path: str):
    key = init_storage()
    if not key:
        raise HTTPException(status_code=500, detail="Storage not available")
    resp = requests.get(
        f"{STORAGE_URL}/objects/{path}",
        headers={"X-Storage-Key": key}, timeout=60
    )
    resp.raise_for_status()
    return resp.content, resp.headers.get("Content-Type", "application/octet-stream")

# ----------------------- Auth helpers -----------------------
def hash_password(password: str) -> str:
    salt = bcrypt.gensalt()
    return bcrypt.hashpw(password.encode("utf-8"), salt).decode("utf-8")

def verify_password(plain: str, hashed: str) -> bool:
    return bcrypt.checkpw(plain.encode("utf-8"), hashed.encode("utf-8"))

def create_access_token(user_id: str, email: str) -> str:
    payload = {
        "sub": user_id,
        "email": email,
        "exp": datetime.now(timezone.utc) + timedelta(hours=12),
        "type": "access",
    }
    return jwt.encode(payload, JWT_SECRET, algorithm=JWT_ALGORITHM)

def set_auth_cookie(response: Response, token: str):
    response.set_cookie(
        key="access_token",
        value=token,
        httponly=True,
        secure=True,
        samesite="none",
        max_age=12 * 60 * 60,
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
    if clinic and clinic.get("suspended"):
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
                    return await assert_clinic_active(user)
        except jwt.PyJWTError:
            pass

    # Try Emergent Google session_token cookie
    session_token = request.cookies.get("session_token")
    if not session_token:
        auth_header = request.headers.get("Authorization", "")
        if auth_header.startswith("Bearer "):
            session_token = auth_header[7:]

    if session_token:
        session_doc = await db.user_sessions.find_one({"session_token": session_token}, {"_id": 0})
        if session_doc:
            expires_at = session_doc["expires_at"]
            if isinstance(expires_at, str):
                expires_at = datetime.fromisoformat(expires_at)
            if expires_at.tzinfo is None:
                expires_at = expires_at.replace(tzinfo=timezone.utc)
            if expires_at >= datetime.now(timezone.utc):
                user = await db.users.find_one({"user_id": session_doc["user_id"]}, {"_id": 0, "password_hash": 0})
                if user:
                    return await assert_clinic_active(user)

    raise HTTPException(status_code=401, detail="Not authenticated")

# ----------------------- Models -----------------------
class SignupRequest(BaseModel):
    email: EmailStr
    password: str
    name: str
    clinic_name: str
    role: Literal["admin", "doctor", "receptionist"] = "admin"

class LoginRequest(BaseModel):
    email: EmailStr
    password: str

class PatientCreate(BaseModel):
    name: str
    age: int
    gender: Literal["male", "female", "other"]
    phone: str
    address: Optional[str] = ""
    blood_group: Optional[str] = ""
    aadhar_number: Optional[str] = ""

class PatientUpdate(BaseModel):
    name: Optional[str] = None
    age: Optional[int] = None
    gender: Optional[str] = None
    phone: Optional[str] = None
    address: Optional[str] = None
    blood_group: Optional[str] = None
    aadhar_number: Optional[str] = None

class VisitCreate(BaseModel):
    patient_id: str
    symptoms: str = ""
    diagnosis: str = ""
    prescription: str = ""
    fee: float = 500.0
    prescription_image_path: Optional[str] = None

class AppointmentCreate(BaseModel):
    patient_id: str
    doctor_id: Optional[str] = None
    date_time: str  # ISO format
    duration_minutes: int = 30
    reason: str = ""
    type: Literal["scheduled", "walk_in"] = "scheduled"

class WalkInCreate(BaseModel):
    patient_id: str
    doctor_id: Optional[str] = None
    reason: str = ""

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
    plan_id: Literal["basic", "pro"]
    origin_url: str

class TeamMemberCreate(BaseModel):
    email: EmailStr
    password: str
    name: str
    role: Literal["admin", "doctor", "receptionist"]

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
    tagline: Optional[str] = None
    pdf_theme: Optional[Literal["classic", "modern", "bold"]] = None
    upi_vpa: Optional[str] = None  # e.g. "clinic@upi"
    upi_payee_name: Optional[str] = None  # human-friendly payee name shown in UPI apps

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
    plan_id: Literal["basic", "pro"]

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

class PrescriptionUpdate(BaseModel):
    diagnosis: Optional[str] = None
    medicines: Optional[List[PrescriptionMedicine]] = None
    notes: Optional[str] = None
    date: Optional[str] = None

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
    if user.get("role") not in ("admin", "doctor", "receptionist", "super_admin"):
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
    if user.get("role") not in ("admin", "doctor", "receptionist", "super_admin"):
        raise HTTPException(status_code=403, detail="Insufficient permissions")
    await assert_feature_enabled(user.get("clinic_id"), "pharmacy")
    return user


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
    if not clinic_id or clinic_id == "super":
        return base
    clinic = await db.clinics.find_one({"clinic_id": clinic_id}, {"_id": 0, "features": 1})
    for key, value in ((clinic or {}).get("features") or {}).items():
        if key in base and isinstance(value, bool):
            base[key] = value
    return base


async def assert_feature_enabled(clinic_id: Optional[str], feature: str):
    features = await get_clinic_features(clinic_id)
    if not features.get(feature, True):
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
    clinic = await db.clinics.find_one({"clinic_id": clinic_id}, {"_id": 0})
    if not clinic:
        return "trial"
    plan = clinic.get("plan", "trial")
    expires_at = clinic.get("plan_expires_at")
    if expires_at and plan in ("basic", "pro"):
        dt = datetime.fromisoformat(expires_at) if isinstance(expires_at, str) else expires_at
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        if dt < datetime.now(timezone.utc):
            return "expired"
    return plan


# ----------------------- Clinic filter helper -----------------------
# ----------------------- Helper -----------------------
def clinic_filter(user: dict) -> dict:
    return {"clinic_id": user["clinic_id"]}


# ----------------------- Late-defined model (was inside route module) -----------------------
class TeamMemberUpdate(BaseModel):
    name: Optional[str] = None
    role: Optional[Literal["admin", "doctor", "receptionist"]] = None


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
def _today_iso_bounds():
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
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
