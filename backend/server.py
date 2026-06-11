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
MSG91_TEMPLATE_ID = os.environ.get('MSG91_TEMPLATE_ID', '')
MSG91_SENDER_ID = os.environ.get('MSG91_SENDER_ID', '')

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

async def get_current_user(request: Request) -> dict:
    # Try JWT access_token cookie first
    token = request.cookies.get("access_token")
    if token:
        try:
            payload = jwt.decode(token, JWT_SECRET, algorithms=[JWT_ALGORITHM])
            user = await db.users.find_one({"user_id": payload["sub"]}, {"_id": 0, "password_hash": 0})
            if user:
                return user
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
                    return user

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
    queue_status: Literal["waiting", "in_progress", "done", "skipped"]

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
    status: Literal["paid", "unpaid"]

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

# ----------------------- Auth Routes -----------------------
@api_router.post("/auth/signup")
async def signup(payload: SignupRequest, response: Response):
    email = payload.email.lower().strip()
    existing = await db.users.find_one({"email": email})
    if existing:
        raise HTTPException(status_code=400, detail="Email already registered")

    clinic_id = f"clinic_{uuid.uuid4().hex[:12]}"
    user_id = f"user_{uuid.uuid4().hex[:12]}"
    now_iso = datetime.now(timezone.utc).isoformat()
    slug = await _unique_slug(payload.clinic_name)

    await db.clinics.insert_one({
        "clinic_id": clinic_id,
        "name": payload.clinic_name,
        "slug": slug,
        "owner_id": user_id,
        "plan": "trial",
        "status": "open",
        "created_at": now_iso,
    })

    await db.users.insert_one({
        "user_id": user_id,
        "email": email,
        "password_hash": hash_password(payload.password),
        "name": payload.name,
        "role": payload.role,
        "clinic_id": clinic_id,
        "provider": "email",
        "created_at": now_iso,
    })

    token = create_access_token(user_id, email)
    set_auth_cookie(response, token)

    return {
        "user_id": user_id,
        "email": email,
        "name": payload.name,
        "role": payload.role,
        "clinic_id": clinic_id,
    }

@api_router.post("/auth/login")
async def login(payload: LoginRequest, response: Response):
    email = payload.email.lower().strip()
    user = await db.users.find_one({"email": email})
    if not user or not user.get("password_hash"):
        raise HTTPException(status_code=401, detail="Invalid email or password")
    if not verify_password(payload.password, user["password_hash"]):
        raise HTTPException(status_code=401, detail="Invalid email or password")

    token = create_access_token(user["user_id"], email)
    set_auth_cookie(response, token)

    return {
        "user_id": user["user_id"],
        "email": user["email"],
        "name": user["name"],
        "role": user["role"],
        "clinic_id": user["clinic_id"],
    }

@api_router.post("/auth/logout")
async def logout(response: Response, request: Request):
    session_token = request.cookies.get("session_token")
    if session_token:
        await db.user_sessions.delete_one({"session_token": session_token})
    clear_auth_cookies(response)
    return {"ok": True}

@api_router.get("/auth/me")
async def me(user: dict = Depends(get_current_user)):
    return user

@api_router.post("/auth/google/session")
async def google_session(request: Request, response: Response):
    body = await request.json()
    session_id = body.get("session_id")
    if not session_id:
        raise HTTPException(status_code=400, detail="Missing session_id")
    try:
        resp = requests.get(
            "https://demobackend.emergentagent.com/auth/v1/env/oauth/session-data",
            headers={"X-Session-ID": session_id},
            timeout=15,
        )
        resp.raise_for_status()
        data = resp.json()
    except Exception as e:
        logger.error(f"Google session-data failed: {e}")
        raise HTTPException(status_code=400, detail="Google authentication failed")

    email = data["email"].lower()
    name = data.get("name", email.split("@")[0])
    picture = data.get("picture", "")
    session_token = data["session_token"]

    existing = await db.users.find_one({"email": email})
    if existing:
        user_id = existing["user_id"]
        clinic_id = existing["clinic_id"]
    else:
        user_id = f"user_{uuid.uuid4().hex[:12]}"
        clinic_id = f"clinic_{uuid.uuid4().hex[:12]}"
        now_iso = datetime.now(timezone.utc).isoformat()
        await db.clinics.insert_one({
            "clinic_id": clinic_id,
            "name": f"{name}'s Clinic",
            "owner_id": user_id,
            "plan": "trial",
            "created_at": now_iso,
        })
        await db.users.insert_one({
            "user_id": user_id,
            "email": email,
            "name": name,
            "picture": picture,
            "role": "admin",
            "clinic_id": clinic_id,
            "provider": "google",
            "created_at": now_iso,
        })

    expires_at = datetime.now(timezone.utc) + timedelta(days=7)
    await db.user_sessions.insert_one({
        "user_id": user_id,
        "session_token": session_token,
        "expires_at": expires_at.isoformat(),
        "created_at": datetime.now(timezone.utc).isoformat(),
    })

    response.set_cookie(
        key="session_token",
        value=session_token,
        httponly=True,
        secure=True,
        samesite="none",
        max_age=7 * 24 * 60 * 60,
        path="/",
    )
    return {"user_id": user_id, "email": email, "name": name, "clinic_id": clinic_id}

# ----------------------- Helper -----------------------
def clinic_filter(user: dict) -> dict:
    return {"clinic_id": user["clinic_id"]}

# ----------------------- Patients -----------------------
@api_router.post("/patients")
async def create_patient(payload: PatientCreate, user: dict = Depends(get_current_user)):
    patient_id = f"pat_{uuid.uuid4().hex[:12]}"
    doc = {
        "patient_id": patient_id,
        "clinic_id": user["clinic_id"],
        **payload.model_dump(),
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    await db.patients.insert_one(doc)
    doc.pop("_id", None)
    return doc

@api_router.get("/patients")
async def list_patients(
    q: Optional[str] = None,
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=200),
    user: dict = Depends(get_current_user),
):
    query = clinic_filter(user)
    if q:
        query["$or"] = [
            {"name": {"$regex": q, "$options": "i"}},
            {"phone": {"$regex": q, "$options": "i"}},
        ]
    total = await db.patients.count_documents(query)
    patients = await (
        db.patients.find(query, {"_id": 0})
        .sort("created_at", -1)
        .skip(skip)
        .limit(limit)
        .to_list(limit)
    )
    return {"items": patients, "total": total, "skip": skip, "limit": limit}

@api_router.get("/patients/{patient_id}")
async def get_patient(patient_id: str, user: dict = Depends(get_current_user)):
    p = await db.patients.find_one({"patient_id": patient_id, "clinic_id": user["clinic_id"]}, {"_id": 0})
    if not p:
        raise HTTPException(status_code=404, detail="Patient not found")
    visits = await db.visits.find({"patient_id": patient_id, "clinic_id": user["clinic_id"]}, {"_id": 0}).sort("created_at", -1).to_list(200)
    prescriptions = await db.prescriptions.find(
        {"patient_id": patient_id, "clinic_id": user["clinic_id"]}, {"_id": 0}
    ).sort("created_at", -1).to_list(200)
    return {"patient": p, "visits": visits, "prescriptions": prescriptions}

@api_router.put("/patients/{patient_id}")
async def update_patient(patient_id: str, payload: PatientUpdate, user: dict = Depends(get_current_user)):
    updates = {k: v for k, v in payload.model_dump().items() if v is not None}
    res = await db.patients.update_one(
        {"patient_id": patient_id, "clinic_id": user["clinic_id"]},
        {"$set": updates}
    )
    if res.matched_count == 0:
        raise HTTPException(status_code=404, detail="Patient not found")
    p = await db.patients.find_one({"patient_id": patient_id}, {"_id": 0})
    return p

@api_router.delete("/patients/{patient_id}")
async def delete_patient(patient_id: str, user: dict = Depends(get_current_user)):
    await db.patients.delete_one({"patient_id": patient_id, "clinic_id": user["clinic_id"]})
    return {"ok": True}

# ----------------------- Visits -----------------------
@api_router.post("/visits")
async def create_visit(payload: VisitCreate, user: dict = Depends(get_current_user)):
    p = await db.patients.find_one({"patient_id": payload.patient_id, "clinic_id": user["clinic_id"]}, {"_id": 0})
    if not p:
        raise HTTPException(status_code=404, detail="Patient not found")
    visit_id = f"vis_{uuid.uuid4().hex[:12]}"
    invoice_id = f"inv_{uuid.uuid4().hex[:12]}"
    now_iso = datetime.now(timezone.utc).isoformat()
    doc = {
        "visit_id": visit_id,
        "patient_id": payload.patient_id,
        "patient_name": p["name"],
        "clinic_id": user["clinic_id"],
        "doctor_id": user["user_id"],
        "doctor_name": user["name"],
        "symptoms": payload.symptoms,
        "diagnosis": payload.diagnosis,
        "prescription": payload.prescription,
        "prescription_image_path": payload.prescription_image_path,
        "fee": payload.fee,
        "created_at": now_iso,
    }
    await db.visits.insert_one(doc)
    # Auto-create invoice with public share token
    await db.invoices.insert_one({
        "invoice_id": invoice_id,
        "visit_id": visit_id,
        "patient_id": payload.patient_id,
        "patient_name": p["name"],
        "clinic_id": user["clinic_id"],
        "amount": payload.fee,
        "status": "unpaid",
        "share_token": secrets.token_urlsafe(16),
        "created_at": now_iso,
    })
    doc.pop("_id", None)
    return doc

# ----------------------- Prescriptions -----------------------
@api_router.post("/prescriptions")
async def create_prescription(payload: PrescriptionCreate, user: dict = Depends(get_current_user)):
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
        "share_token": secrets.token_urlsafe(16),
        "created_at": now.isoformat(),
    }
    await db.prescriptions.insert_one(doc)
    doc.pop("_id", None)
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
    if not updates:
        raise HTTPException(status_code=400, detail="No fields to update")
    res = await db.prescriptions.update_one(
        {"prescription_id": prescription_id, "clinic_id": user["clinic_id"]},
        {"$set": updates},
    )
    if res.matched_count == 0:
        raise HTTPException(status_code=404, detail="Prescription not found")
    rx = await db.prescriptions.find_one({"prescription_id": prescription_id}, {"_id": 0})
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
        },
    }

# ----------------------- Appointments -----------------------
@api_router.post("/appointments")
async def create_appointment(payload: AppointmentCreate, user: dict = Depends(get_current_user)):
    p = await db.patients.find_one({"patient_id": payload.patient_id, "clinic_id": user["clinic_id"]}, {"_id": 0})
    if not p:
        raise HTTPException(status_code=404, detail="Patient not found")

    doctor_id = payload.doctor_id or user["user_id"]
    # Prevent double booking on same doctor + exact same time
    existing = await db.appointments.find_one({
        "clinic_id": user["clinic_id"],
        "doctor_id": doctor_id,
        "date_time": payload.date_time,
        "status": {"$in": ["scheduled"]},
    })
    if existing:
        raise HTTPException(status_code=409, detail="This time slot is already booked")

    doctor = await db.users.find_one({"user_id": doctor_id}, {"_id": 0, "password_hash": 0})
    appointment_id = f"apt_{uuid.uuid4().hex[:12]}"
    doc = {
        "appointment_id": appointment_id,
        "clinic_id": user["clinic_id"],
        "patient_id": payload.patient_id,
        "patient_name": p["name"],
        "patient_phone": p.get("phone", ""),
        "doctor_id": doctor_id,
        "doctor_name": doctor["name"] if doctor else user["name"],
        "date_time": payload.date_time,
        "duration_minutes": payload.duration_minutes,
        "reason": payload.reason,
        "status": "scheduled",
        "type": payload.type,
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    await db.appointments.insert_one(doc)
    doc.pop("_id", None)
    return doc

@api_router.get("/appointments")
async def list_appointments(
    start: Optional[str] = None,
    end: Optional[str] = None,
    doctor_id: Optional[str] = None,
    user: dict = Depends(get_current_user),
):
    query = clinic_filter(user)
    if start and end:
        query["date_time"] = {"$gte": start, "$lte": end}
    if doctor_id:
        query["doctor_id"] = doctor_id
    appointments = await db.appointments.find(query, {"_id": 0}).sort("date_time", 1).to_list(1000)
    return appointments

@api_router.put("/appointments/{appointment_id}/status")
async def update_appointment_status(
    appointment_id: str,
    payload: AppointmentStatusUpdate,
    user: dict = Depends(get_current_user),
):
    res = await db.appointments.update_one(
        {"appointment_id": appointment_id, "clinic_id": user["clinic_id"]},
        {"$set": {"status": payload.status}},
    )
    if res.matched_count == 0:
        raise HTTPException(status_code=404, detail="Appointment not found")
    apt = await db.appointments.find_one({"appointment_id": appointment_id}, {"_id": 0})
    return apt

@api_router.delete("/appointments/{appointment_id}")
async def delete_appointment(appointment_id: str, user: dict = Depends(get_current_user)):
    await db.appointments.delete_one({"appointment_id": appointment_id, "clinic_id": user["clinic_id"]})
    return {"ok": True}

# ----------------------- Doctors / Schedules / Slots -----------------------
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

@api_router.get("/doctors")
async def list_doctors(user: dict = Depends(get_current_user)):
    """List all admin/doctor users in the current clinic (for doctor picker)."""
    if user["clinic_id"] == "super":
        raise HTTPException(status_code=400, detail="Super admin has no clinic")
    docs = await db.users.find(
        {"clinic_id": user["clinic_id"], "role": {"$in": ["admin", "doctor"]}},
        {"_id": 0, "password_hash": 0},
    ).sort("name", 1).to_list(200)
    return docs

@api_router.get("/schedules")
async def list_schedules(user: dict = Depends(get_current_user)):
    if user["clinic_id"] == "super":
        raise HTTPException(status_code=400, detail="Super admin has no clinic")
    schedules = await db.doctor_schedules.find(
        {"clinic_id": user["clinic_id"]}, {"_id": 0}
    ).to_list(200)
    return schedules

@api_router.get("/schedules/{doctor_id}")
async def get_schedule(doctor_id: str, user: dict = Depends(get_current_user)):
    if user["clinic_id"] == "super":
        raise HTTPException(status_code=400, detail="Super admin has no clinic")
    # validate doctor belongs to clinic
    doc_user = await db.users.find_one(
        {"user_id": doctor_id, "clinic_id": user["clinic_id"]}, {"_id": 0, "password_hash": 0}
    )
    if not doc_user:
        raise HTTPException(status_code=404, detail="Doctor not found")
    sched = await db.doctor_schedules.find_one(
        {"clinic_id": user["clinic_id"], "doctor_id": doctor_id}, {"_id": 0}
    )
    if not sched:
        sched = _default_schedule(user["clinic_id"], doctor_id)
    return sched

@api_router.put("/schedules/{doctor_id}")
async def upsert_schedule(
    doctor_id: str,
    payload: DoctorScheduleUpdate,
    user: dict = Depends(require_admin_or_doctor),
):
    if user["clinic_id"] == "super":
        raise HTTPException(status_code=400, detail="Super admin has no clinic")
    doc_user = await db.users.find_one(
        {"user_id": doctor_id, "clinic_id": user["clinic_id"]}, {"_id": 0, "password_hash": 0}
    )
    if not doc_user:
        raise HTTPException(status_code=404, detail="Doctor not found")
    # doctors can only edit their own schedule; admin can edit anyone
    if user["role"] == "doctor" and user["user_id"] != doctor_id:
        raise HTTPException(status_code=403, detail="Doctors can only edit their own schedule")

    # validate weekly_hours format
    if payload.weekly_hours is not None:
        for k, blocks in payload.weekly_hours.items():
            if k not in WEEKDAY_KEYS:
                raise HTTPException(status_code=400, detail=f"Invalid weekday key: {k}")
            if not isinstance(blocks, list):
                raise HTTPException(status_code=400, detail=f"weekly_hours[{k}] must be a list")
            for b in blocks:
                if not isinstance(b, dict) or "start" not in b or "end" not in b:
                    raise HTTPException(status_code=400, detail=f"weekly_hours[{k}] block must have start/end")
                # basic HH:MM check
                for fld in ("start", "end"):
                    try:
                        h, m = b[fld].split(":")
                        if not (0 <= int(h) <= 23 and 0 <= int(m) <= 59):
                            raise ValueError()
                    except Exception:
                        raise HTTPException(status_code=400, detail=f"Invalid time '{b[fld]}' in {k}")

    if payload.slot_duration_minutes is not None and payload.slot_duration_minutes not in (5, 10, 15, 20, 30, 45, 60):
        raise HTTPException(status_code=400, detail="slot_duration_minutes must be one of 5/10/15/20/30/45/60")

    updates = {k: v for k, v in payload.model_dump().items() if v is not None}
    updates["updated_at"] = datetime.now(timezone.utc).isoformat()
    await db.doctor_schedules.update_one(
        {"clinic_id": user["clinic_id"], "doctor_id": doctor_id},
        {"$set": updates, "$setOnInsert": {"clinic_id": user["clinic_id"], "doctor_id": doctor_id}},
        upsert=True,
    )
    sched = await db.doctor_schedules.find_one(
        {"clinic_id": user["clinic_id"], "doctor_id": doctor_id}, {"_id": 0}
    )
    return sched

def _hhmm_to_minutes(s: str) -> int:
    h, m = s.split(":")
    return int(h) * 60 + int(m)

def _minutes_to_hhmm(mins: int) -> str:
    return f"{mins // 60:02d}:{mins % 60:02d}"

@api_router.get("/slots")
async def get_slots(
    doctor_id: str = Query(...),
    date: str = Query(..., description="YYYY-MM-DD"),
    user: dict = Depends(get_current_user),
):
    """Return generated slots for a given doctor on a given date."""
    if user["clinic_id"] == "super":
        raise HTTPException(status_code=400, detail="Super admin has no clinic")
    doc_user = await db.users.find_one(
        {"user_id": doctor_id, "clinic_id": user["clinic_id"]}, {"_id": 0, "password_hash": 0}
    )
    if not doc_user:
        raise HTTPException(status_code=404, detail="Doctor not found")
    try:
        target = datetime.strptime(date, "%Y-%m-%d").date()
    except ValueError:
        raise HTTPException(status_code=400, detail="date must be YYYY-MM-DD")

    sched = await db.doctor_schedules.find_one(
        {"clinic_id": user["clinic_id"], "doctor_id": doctor_id}, {"_id": 0}
    ) or _default_schedule(user["clinic_id"], doctor_id)

    # leave day?
    if date in (sched.get("leaves") or []):
        return {"date": date, "doctor_id": doctor_id, "on_leave": True, "slots": []}

    weekday = WEEKDAY_KEYS[target.weekday()]
    blocks = (sched.get("weekly_hours") or {}).get(weekday, [])
    slot_dur = sched.get("slot_duration_minutes", 30)

    # Build candidate slot start times (HH:MM)
    candidates = []
    for b in blocks:
        start_m = _hhmm_to_minutes(b["start"])
        end_m = _hhmm_to_minutes(b["end"])
        cur = start_m
        while cur + slot_dur <= end_m:
            candidates.append(_minutes_to_hhmm(cur))
            cur += slot_dur

    # Fetch existing scheduled appointments for that doctor + date
    day_start = f"{date}T00:00:00"
    day_end = f"{date}T23:59:59"
    appts = await db.appointments.find({
        "clinic_id": user["clinic_id"],
        "doctor_id": doctor_id,
        "date_time": {"$gte": day_start, "$lte": day_end},
        "status": "scheduled",
    }, {"_id": 0}).to_list(500)

    # Map HH:MM → appointment for quick lookup
    booked = {}
    for a in appts:
        try:
            t = a["date_time"][11:16]
            booked[t] = a
        except Exception:
            continue

    slots = []
    for c in candidates:
        a = booked.get(c)
        slots.append({
            "time": c,
            "available": a is None,
            "appointment_id": a["appointment_id"] if a else None,
            "patient_name": a["patient_name"] if a else None,
        })

    return {"date": date, "doctor_id": doctor_id, "slot_duration_minutes": slot_dur, "on_leave": False, "slots": slots}

@api_router.post("/appointments/walk-in")
async def create_walk_in(payload: WalkInCreate, user: dict = Depends(get_current_user)):
    p = await db.patients.find_one(
        {"patient_id": payload.patient_id, "clinic_id": user["clinic_id"]}, {"_id": 0}
    )
    if not p:
        raise HTTPException(status_code=404, detail="Patient not found")
    doctor_id = payload.doctor_id or user["user_id"]
    doctor = await db.users.find_one(
        {"user_id": doctor_id, "clinic_id": user["clinic_id"]}, {"_id": 0, "password_hash": 0}
    )
    if not doctor:
        raise HTTPException(status_code=404, detail="Doctor not found")

    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    # Count today's walk-ins for this doctor to assign queue number
    existing_count = await db.appointments.count_documents({
        "clinic_id": user["clinic_id"],
        "doctor_id": doctor_id,
        "type": "walk_in",
        "date_time": {"$gte": f"{today}T00:00:00", "$lte": f"{today}T23:59:59"},
    })
    queue_number = existing_count + 1

    now_iso = datetime.now(timezone.utc).isoformat()
    appointment_id = f"apt_{uuid.uuid4().hex[:12]}"
    doc = {
        "appointment_id": appointment_id,
        "clinic_id": user["clinic_id"],
        "patient_id": payload.patient_id,
        "patient_name": p["name"],
        "patient_phone": p.get("phone", ""),
        "doctor_id": doctor_id,
        "doctor_name": doctor.get("name") or user["name"],
        "date_time": now_iso,
        "duration_minutes": 15,
        "reason": payload.reason,
        "status": "scheduled",
        "type": "walk_in",
        "queue_number": queue_number,
        "queue_status": "waiting",
        "created_at": now_iso,
    }
    await db.appointments.insert_one(doc)
    doc.pop("_id", None)
    return doc

@api_router.put("/appointments/{appointment_id}/reschedule")
async def reschedule_appointment(
    appointment_id: str,
    payload: RescheduleRequest,
    user: dict = Depends(get_current_user),
):
    apt = await db.appointments.find_one(
        {"appointment_id": appointment_id, "clinic_id": user["clinic_id"]}, {"_id": 0}
    )
    if not apt:
        raise HTTPException(status_code=404, detail="Appointment not found")
    if apt.get("type") == "walk_in":
        raise HTTPException(status_code=400, detail="Walk-in appointments cannot be rescheduled")

    new_doctor_id = payload.doctor_id or apt["doctor_id"]
    # collision check (skip self)
    collision = await db.appointments.find_one({
        "clinic_id": user["clinic_id"],
        "doctor_id": new_doctor_id,
        "date_time": payload.date_time,
        "status": "scheduled",
        "appointment_id": {"$ne": appointment_id},
    })
    if collision:
        raise HTTPException(status_code=409, detail="This time slot is already booked")

    update = {
        "date_time": payload.date_time,
        "doctor_id": new_doctor_id,
        "rescheduled_from": apt.get("rescheduled_from") or apt["date_time"],
        "rescheduled_at": datetime.now(timezone.utc).isoformat(),
    }
    if payload.duration_minutes:
        update["duration_minutes"] = payload.duration_minutes
    if payload.doctor_id and payload.doctor_id != apt["doctor_id"]:
        new_doc = await db.users.find_one({"user_id": new_doctor_id}, {"_id": 0, "password_hash": 0})
        if new_doc:
            update["doctor_name"] = new_doc["name"]
    await db.appointments.update_one(
        {"appointment_id": appointment_id, "clinic_id": user["clinic_id"]},
        {"$set": update},
    )
    updated = await db.appointments.find_one({"appointment_id": appointment_id}, {"_id": 0})
    return updated

# ----------------------- Queue Management -----------------------
def _today_iso_bounds():
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    return f"{today}T00:00:00", f"{today}T23:59:59", today

@api_router.get("/queue/today")
async def get_today_queue(
    doctor_id: Optional[str] = None,
    user: dict = Depends(get_current_user),
):
    """Today's queue for a doctor (or all doctors in clinic if not specified)."""
    if user["clinic_id"] == "super":
        raise HTTPException(status_code=400, detail="Super admin has no clinic")
    start, end, _today = _today_iso_bounds()
    query = {
        "clinic_id": user["clinic_id"],
        "date_time": {"$gte": start, "$lte": end},
        "queue_status": {"$exists": True, "$ne": None},
    }
    if doctor_id:
        query["doctor_id"] = doctor_id

    appts = await db.appointments.find(query, {"_id": 0}).to_list(500)

    # Order: in_progress first, then waiting (by queue_number for walk-ins; by date_time for scheduled),
    # then skipped, then done (newest first)
    def sort_key(a):
        st = a.get("queue_status", "waiting")
        rank = {"in_progress": 0, "waiting": 1, "skipped": 2, "done": 3}.get(st, 4)
        if a.get("type") == "walk_in":
            secondary = (0, a.get("queue_number") or 0)
        else:
            secondary = (1, a.get("date_time") or "")
        return (rank, secondary)
    appts.sort(key=sort_key)

    now_serving = next((a for a in appts if a.get("queue_status") == "in_progress"), None)
    waiting = [a for a in appts if a.get("queue_status") == "waiting"]
    skipped = [a for a in appts if a.get("queue_status") == "skipped"]
    done = [a for a in appts if a.get("queue_status") == "done"]
    return {
        "doctor_id": doctor_id,
        "now_serving": now_serving,
        "waiting": waiting,
        "skipped": skipped,
        "done": done,
        "counts": {
            "waiting": len(waiting),
            "in_progress": 1 if now_serving else 0,
            "skipped": len(skipped),
            "done": len(done),
        },
    }

@api_router.put("/appointments/{appointment_id}/check-in")
async def check_in_appointment(appointment_id: str, user: dict = Depends(get_current_user)):
    """Mark a scheduled appointment as checked-in (joins the queue as 'waiting')."""
    apt = await db.appointments.find_one(
        {"appointment_id": appointment_id, "clinic_id": user["clinic_id"]}, {"_id": 0}
    )
    if not apt:
        raise HTTPException(status_code=404, detail="Appointment not found")
    if apt.get("status") != "scheduled":
        raise HTTPException(status_code=400, detail="Only scheduled appointments can be checked in")
    await db.appointments.update_one(
        {"appointment_id": appointment_id, "clinic_id": user["clinic_id"]},
        {"$set": {"queue_status": "waiting", "checked_in_at": datetime.now(timezone.utc).isoformat()}},
    )
    return await db.appointments.find_one({"appointment_id": appointment_id}, {"_id": 0})

@api_router.put("/appointments/{appointment_id}/queue-status")
async def set_queue_status(
    appointment_id: str,
    payload: QueueStatusUpdate,
    user: dict = Depends(get_current_user),
):
    apt = await db.appointments.find_one(
        {"appointment_id": appointment_id, "clinic_id": user["clinic_id"]}, {"_id": 0}
    )
    if not apt:
        raise HTTPException(status_code=404, detail="Appointment not found")
    updates = {"queue_status": payload.queue_status}
    # When marking 'done', also flip status to 'completed' for analytics consistency
    if payload.queue_status == "done":
        updates["status"] = "completed"
        updates["completed_at"] = datetime.now(timezone.utc).isoformat()
    elif payload.queue_status == "in_progress":
        updates["serving_started_at"] = datetime.now(timezone.utc).isoformat()
    await db.appointments.update_one(
        {"appointment_id": appointment_id, "clinic_id": user["clinic_id"]},
        {"$set": updates},
    )
    return await db.appointments.find_one({"appointment_id": appointment_id}, {"_id": 0})

@api_router.post("/queue/call-next")
async def call_next_in_queue(
    doctor_id: str = Query(...),
    user: dict = Depends(get_current_user),
):
    """Move current in_progress → done, then promote the next 'waiting' → 'in_progress'.
    Returns the new now_serving appointment (or null if queue empty)."""
    if user["clinic_id"] == "super":
        raise HTTPException(status_code=400, detail="Super admin has no clinic")
    start, end, _today = _today_iso_bounds()
    now_iso = datetime.now(timezone.utc).isoformat()

    # 1) Finish current in_progress (if any)
    current = await db.appointments.find_one({
        "clinic_id": user["clinic_id"],
        "doctor_id": doctor_id,
        "date_time": {"$gte": start, "$lte": end},
        "queue_status": "in_progress",
    }, {"_id": 0})
    if current:
        await db.appointments.update_one(
            {"appointment_id": current["appointment_id"]},
            {"$set": {"queue_status": "done", "status": "completed", "completed_at": now_iso}},
        )

    # 2) Find next 'waiting' — walk-ins first by queue_number, else by earliest date_time
    waiting = await db.appointments.find({
        "clinic_id": user["clinic_id"],
        "doctor_id": doctor_id,
        "date_time": {"$gte": start, "$lte": end},
        "queue_status": "waiting",
    }, {"_id": 0}).to_list(500)
    if not waiting:
        return {"now_serving": None, "previous_done": current}

    def sort_key(a):
        if a.get("type") == "walk_in":
            return (0, a.get("queue_number") or 0)
        return (1, a.get("date_time") or "")
    waiting.sort(key=sort_key)
    nxt = waiting[0]
    await db.appointments.update_one(
        {"appointment_id": nxt["appointment_id"]},
        {"$set": {"queue_status": "in_progress", "serving_started_at": now_iso}},
    )
    nxt = await db.appointments.find_one({"appointment_id": nxt["appointment_id"]}, {"_id": 0})
    return {"now_serving": nxt, "previous_done": current}

# ----------------------- Doctor Reports -----------------------
@api_router.get("/reports/doctors")
async def doctor_reports(
    start: Optional[str] = None,
    end: Optional[str] = None,
    user: dict = Depends(require_admin_or_doctor),
):
    """Per-doctor counts: total, completed, cancelled, no_show, walk_ins."""
    if user["clinic_id"] == "super":
        raise HTTPException(status_code=400, detail="Super admin has no clinic")
    match = {"clinic_id": user["clinic_id"]}
    if start and end:
        match["date_time"] = {"$gte": start, "$lte": end}

    pipeline = [
        {"$match": match},
        {"$group": {
            "_id": "$doctor_id",
            "doctor_name": {"$first": "$doctor_name"},
            "total": {"$sum": 1},
            "completed": {"$sum": {"$cond": [{"$eq": ["$status", "completed"]}, 1, 0]}},
            "cancelled": {"$sum": {"$cond": [{"$eq": ["$status", "cancelled"]}, 1, 0]}},
            "no_show": {"$sum": {"$cond": [{"$eq": ["$status", "no_show"]}, 1, 0]}},
            "scheduled": {"$sum": {"$cond": [{"$eq": ["$status", "scheduled"]}, 1, 0]}},
            "walk_ins": {"$sum": {"$cond": [{"$eq": ["$type", "walk_in"]}, 1, 0]}},
        }},
        {"$project": {
            "_id": 0,
            "doctor_id": "$_id",
            "doctor_name": 1, "total": 1, "completed": 1, "cancelled": 1,
            "no_show": 1, "scheduled": 1, "walk_ins": 1,
        }},
        {"$sort": {"total": -1}},
    ]
    return await db.appointments.aggregate(pipeline).to_list(200)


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

@api_router.post("/appointments/sms-reminder")
async def send_sms_reminder(payload: SMSReminderRequest, user: dict = Depends(get_current_user)):
    apt = await db.appointments.find_one({"appointment_id": payload.appointment_id, "clinic_id": user["clinic_id"]}, {"_id": 0})
    if not apt:
        raise HTTPException(status_code=404, detail="Appointment not found")

    # Pro-plan gate: SMS reminders are a Pro feature
    plan = await get_clinic_plan(user["clinic_id"])
    if plan not in ("pro", "trial"):
        raise HTTPException(
            status_code=402,
            detail="SMS reminders require the Pro plan. Upgrade your subscription to enable SMS.",
        )

    # Build template variables. Receptionist/clinic must define matching DLT template.
    clinic = await db.clinics.find_one({"clinic_id": user["clinic_id"]}, {"_id": 0}) or {}
    apt_dt = apt.get("date_time", "")
    try:
        dt = datetime.fromisoformat(apt_dt.replace("Z", "+00:00")) if apt_dt else None
        time_str = dt.strftime("%I:%M %p, %d %b") if dt else apt_dt
    except Exception:
        time_str = apt_dt
    variables = {
        "name": apt.get("patient_name", "Patient"),
        "doctor": apt.get("doctor_name", ""),
        "time": time_str,
        "clinic": clinic.get("name", "Clinic"),
    }
    mobile = _format_msg91_mobile(apt.get("patient_phone", ""))
    if len(mobile) != 12:
        raise HTTPException(status_code=400, detail="Patient phone is not a valid Indian number")

    if not MSG91_AUTH_KEY or not MSG91_TEMPLATE_ID:
        # Configured-but-not-ready path: log + return informative error so admin knows what to fix
        logger.info(
            f"[MSG91 NOT CONFIGURED] Would send to {mobile}: name={variables['name']} "
            f"doctor={variables['doctor']} time={variables['time']} clinic={variables['clinic']}"
        )
        raise HTTPException(
            status_code=503,
            detail=(
                "MSG91 SMS not configured. Add MSG91_AUTH_KEY and a DLT-approved MSG91_TEMPLATE_ID "
                "to backend .env, then restart the backend. Note: MSG91 requires server IP to be "
                "whitelisted in your account."
            ),
        )

    result = await send_msg91_sms(mobile, variables)
    if not result.get("ok"):
        raise HTTPException(status_code=502, detail=result.get("message", "SMS send failed"))
    return {
        "ok": True,
        "message": result.get("message", "SMS reminder sent"),
        "phone": apt.get("patient_phone"),
        "plan": plan,
    }

# ----------------------- Invoices -----------------------
@api_router.get("/invoices")
async def list_invoices(
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=200),
    user: dict = Depends(require_admin_or_doctor),
):
    query = clinic_filter(user)
    total = await db.invoices.count_documents(query)
    invoices = await (
        db.invoices.find(query, {"_id": 0})
        .sort("created_at", -1)
        .skip(skip)
        .limit(limit)
        .to_list(limit)
    )
    return {"items": invoices, "total": total, "skip": skip, "limit": limit}

@api_router.put("/invoices/{invoice_id}/status")
async def update_invoice_status(
    invoice_id: str,
    payload: InvoiceUpdate,
    user: dict = Depends(require_admin_or_doctor),
):
    update_doc = {"status": payload.status}
    if payload.status == "paid":
        update_doc["paid_at"] = datetime.now(timezone.utc).isoformat()
    res = await db.invoices.update_one(
        {"invoice_id": invoice_id, "clinic_id": user["clinic_id"]},
        {"$set": update_doc},
    )
    if res.matched_count == 0:
        raise HTTPException(status_code=404, detail="Invoice not found")
    inv = await db.invoices.find_one({"invoice_id": invoice_id}, {"_id": 0})
    return inv

@api_router.get("/billing/summary")
async def billing_summary(user: dict = Depends(require_admin_or_doctor)):
    # Single aggregation pipeline replaces fetching all invoices into memory
    clinic_q = clinic_filter(user)
    pipeline = [
        {"$match": clinic_q},
        {"$facet": {
            "totals": [
                {"$group": {
                    "_id": "$status",
                    "amount": {"$sum": "$amount"},
                    "count": {"$sum": 1},
                }},
            ],
            "monthly": [
                {"$match": {"status": "paid"}},
                {"$project": {
                    "amount": 1,
                    "month": {"$substrCP": [{"$ifNull": ["$paid_at", "$created_at"]}, 0, 7]},
                }},
                {"$group": {"_id": "$month", "revenue": {"$sum": "$amount"}}},
                {"$sort": {"_id": 1}},
            ],
            "total_count": [{"$count": "n"}],
        }},
    ]
    result = await db.invoices.aggregate(pipeline).to_list(1)
    facet = result[0] if result else {"totals": [], "monthly": [], "total_count": []}
    paid_total = next((t["amount"] for t in facet["totals"] if t["_id"] == "paid"), 0)
    unpaid_total = next((t["amount"] for t in facet["totals"] if t["_id"] == "unpaid"), 0)
    invoice_count = facet["total_count"][0]["n"] if facet["total_count"] else 0
    monthly = [{"month": m["_id"], "revenue": m["revenue"]} for m in facet["monthly"] if m["_id"]]
    return {
        "paid_total": paid_total,
        "unpaid_total": unpaid_total,
        "invoice_count": invoice_count,
        "monthly": monthly,
    }

# ----------------------- Dashboard -----------------------
@api_router.get("/dashboard/summary")
async def dashboard_summary(user: dict = Depends(get_current_user)):
    today = datetime.now(timezone.utc).date()
    start = datetime.combine(today, datetime.min.time(), tzinfo=timezone.utc).isoformat()
    end = datetime.combine(today, datetime.max.time(), tzinfo=timezone.utc).isoformat()

    today_appts = await db.appointments.find({
        "clinic_id": user["clinic_id"],
        "date_time": {"$gte": start, "$lte": end},
    }, {"_id": 0}).sort("date_time", 1).to_list(200)

    upcoming = await db.appointments.find({
        "clinic_id": user["clinic_id"],
        "date_time": {"$gt": end},
        "status": "scheduled",
    }, {"_id": 0}).sort("date_time", 1).limit(5).to_list(5)

    total_patients = await db.patients.count_documents(clinic_filter(user))
    recent_patients = await db.patients.find(clinic_filter(user), {"_id": 0}).sort("created_at", -1).limit(5).to_list(5)

    # Aggregation: sum paid invoices only (no in-memory scan)
    rev_pipeline = [
        {"$match": {**clinic_filter(user), "status": "paid"}},
        {"$group": {"_id": None, "total": {"$sum": "$amount"}}},
    ]
    rev_result = await db.invoices.aggregate(rev_pipeline).to_list(1)
    paid_total = rev_result[0]["total"] if rev_result else 0

    return {
        "today_appointments": today_appts,
        "today_appointments_count": len(today_appts),
        "total_patients": total_patients,
        "recent_patients": recent_patients,
        "upcoming_appointments": upcoming,
        "revenue_total": paid_total,
    }

# ----------------------- File Upload -----------------------
@api_router.post("/upload/prescription")
async def upload_prescription(file: UploadFile = File(...), user: dict = Depends(get_current_user)):
    ext = file.filename.split(".")[-1].lower() if "." in file.filename else "bin"
    file_id = uuid.uuid4().hex
    path = f"{APP_NAME}/prescriptions/{user['clinic_id']}/{file_id}.{ext}"
    data = await file.read()
    if len(data) > 10 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="File too large (max 10MB)")
    content_type = file.content_type or "application/octet-stream"
    result = put_object(path, data, content_type)
    await db.files.insert_one({
        "file_id": file_id,
        "clinic_id": user["clinic_id"],
        "storage_path": result["path"],
        "original_filename": file.filename,
        "content_type": content_type,
        "size": result.get("size", len(data)),
        "is_deleted": False,
        "created_at": datetime.now(timezone.utc).isoformat(),
    })
    return {"file_id": file_id, "path": result["path"]}

@api_router.get("/files/{file_id}")
async def get_file(file_id: str, request: Request):
    # Allow both cookie and query param auth for img tags
    user = None
    try:
        user = await get_current_user(request)
    except HTTPException:
        pass
    if not user:
        raise HTTPException(status_code=401, detail="Not authenticated")
    rec = await db.files.find_one({"file_id": file_id, "clinic_id": user["clinic_id"], "is_deleted": False}, {"_id": 0})
    if not rec:
        raise HTTPException(status_code=404, detail="File not found")
    data, ct = get_object(rec["storage_path"])
    return FastResponse(content=data, media_type=rec.get("content_type", ct))

@api_router.get("/public/files/{file_id}")
async def get_public_file(file_id: str):
    """Public file fetcher for assets that need to be visible without auth (e.g., clinic logos on public invoice pages)."""
    rec = await db.files.find_one({"file_id": file_id, "is_deleted": False}, {"_id": 0})
    if not rec:
        raise HTTPException(status_code=404, detail="File not found")
    # Only allow logos to be fetched publicly
    if "/logos/" not in rec.get("storage_path", ""):
        raise HTTPException(status_code=403, detail="Not a public asset")
    data, ct = get_object(rec["storage_path"])
    return FastResponse(content=data, media_type=rec.get("content_type", ct))

# ----------------------- Demo Seed -----------------------
async def _seed_today_demo_appointments(clinic_id: str, doctor_id: str, doctor_name: str):
    """Idempotently refresh 3 demo appointments for today so the dashboard always shows a live schedule."""
    today = datetime.now(timezone.utc).date()
    start_iso = datetime.combine(today, datetime.min.time(), tzinfo=timezone.utc).isoformat()
    end_iso = datetime.combine(today, datetime.max.time(), tzinfo=timezone.utc).isoformat()
    # Wipe any previous demo-today appts for this doctor to avoid duplication
    await db.appointments.delete_many({
        "clinic_id": clinic_id,
        "doctor_id": doctor_id,
        "date_time": {"$gte": start_iso, "$lte": end_iso},
    })
    patients = await db.patients.find(
        {"clinic_id": clinic_id}, {"_id": 0, "patient_id": 1, "name": 1, "phone": 1}
    ).limit(3).to_list(3)
    if len(patients) < 3:
        return
    times = [
        datetime.combine(today, datetime.min.time(), tzinfo=timezone.utc).replace(hour=9, minute=30),
        datetime.combine(today, datetime.min.time(), tzinfo=timezone.utc).replace(hour=11, minute=0),
        datetime.combine(today, datetime.min.time(), tzinfo=timezone.utc).replace(hour=15, minute=30),
    ]
    reasons = ["General checkup", "Follow-up consultation", "Fever and cold"]
    now_iso = datetime.now(timezone.utc).isoformat()
    for i, t in enumerate(times):
        p = patients[i]
        await db.appointments.insert_one({
            "appointment_id": f"apt_{uuid.uuid4().hex[:12]}",
            "clinic_id": clinic_id,
            "patient_id": p["patient_id"],
            "patient_name": p["name"],
            "patient_phone": p.get("phone", ""),
            "doctor_id": doctor_id,
            "doctor_name": doctor_name,
            "date_time": t.isoformat(),
            "duration_minutes": 30,
            "reason": reasons[i],
            "status": "scheduled",
            "created_at": now_iso,
        })

async def seed_demo():
    now_iso = datetime.now(timezone.utc).isoformat()

    # Clean up any old-brand super admin that may exist from previous seeds
    await db.users.delete_one({"user_id": "user_super_admin", "email": {"$ne": "superadmin@hedesk.com"}})

    # Super admin (always ensure exists / password matches)
    super_admin = await db.users.find_one({"email": "superadmin@hedesk.com"})
    if not super_admin:
        await db.users.insert_one({
            "user_id": "user_super_admin",
            "email": "superadmin@hedesk.com",
            "password_hash": hash_password("admin123"),
            "name": "Platform Admin",
            "role": "super_admin",
            "clinic_id": "super",
            "provider": "email",
            "created_at": now_iso,
        })
    else:
        await db.users.update_one(
            {"email": "superadmin@hedesk.com"},
            {"$set": {"password_hash": hash_password("admin123"), "role": "super_admin"}},
        )

    existing = await db.users.find_one({"email": "doctor@demo.com"})
    if existing:
        await db.users.update_one(
            {"email": "doctor@demo.com"},
            {"$set": {"password_hash": hash_password("demo123")}},
        )
        # Ensure receptionist demo exists too
        recep = await db.users.find_one({"email": "receptionist@demo.com"})
        if not recep:
            await db.users.insert_one({
                "user_id": "user_demo_receptionist",
                "email": "receptionist@demo.com",
                "password_hash": hash_password("demo123"),
                "name": "Sneha Iyer",
                "role": "receptionist",
                "clinic_id": "clinic_demo",
                "provider": "email",
                "created_at": now_iso,
            })
        else:
            await db.users.update_one(
                {"email": "receptionist@demo.com"},
                {"$set": {"password_hash": hash_password("demo123")}},
            )
        # Refresh today's demo appointments so the "Today's schedule" is always populated
        await _seed_today_demo_appointments("clinic_demo", "user_demo_doctor", "Dr. Anjali Mehta")
        return

    clinic_id = "clinic_demo"
    doctor_id = "user_demo_doctor"

    await db.clinics.insert_one({
        "clinic_id": clinic_id,
        "name": "Sunrise Clinic Mumbai",
        "owner_id": doctor_id,
        "plan": "pro",
        "plan_expires_at": (datetime.now(timezone.utc) + timedelta(days=30)).isoformat(),
        "created_at": now_iso,
    })

    await db.users.insert_one({
        "user_id": doctor_id,
        "email": "doctor@demo.com",
        "password_hash": hash_password("demo123"),
        "name": "Dr. Anjali Mehta",
        "role": "doctor",
        "clinic_id": clinic_id,
        "provider": "email",
        "created_at": now_iso,
    })

    await db.users.insert_one({
        "user_id": "user_demo_receptionist",
        "email": "receptionist@demo.com",
        "password_hash": hash_password("demo123"),
        "name": "Sneha Iyer",
        "role": "receptionist",
        "clinic_id": clinic_id,
        "provider": "email",
        "created_at": now_iso,
    })

    sample_patients = [
        {"name": "Rahul Sharma", "age": 34, "gender": "male", "phone": "+91 98765 43210", "address": "Andheri West, Mumbai", "blood_group": "B+"},
        {"name": "Priya Patel", "age": 28, "gender": "female", "phone": "+91 98123 45678", "address": "Bandra East, Mumbai", "blood_group": "O+"},
        {"name": "Arjun Kumar", "age": 45, "gender": "male", "phone": "+91 98222 33445", "address": "Powai, Mumbai", "blood_group": "A+"},
        {"name": "Meera Nair", "age": 52, "gender": "female", "phone": "+91 98445 12389", "address": "Juhu, Mumbai", "blood_group": "AB+"},
        {"name": "Vikram Singh", "age": 41, "gender": "male", "phone": "+91 99887 76654", "address": "Goregaon East, Mumbai", "blood_group": "O-"},
    ]
    patient_ids = []
    for p in sample_patients:
        pid = f"pat_{uuid.uuid4().hex[:12]}"
        patient_ids.append((pid, p["name"], p["phone"]))
        await db.patients.insert_one({
            "patient_id": pid,
            "clinic_id": clinic_id,
            **p,
            "created_at": now_iso,
        })

    # 3 today's appointments
    today = datetime.now(timezone.utc).date()
    times = [
        datetime.combine(today, datetime.min.time(), tzinfo=timezone.utc).replace(hour=9, minute=30),
        datetime.combine(today, datetime.min.time(), tzinfo=timezone.utc).replace(hour=11, minute=0),
        datetime.combine(today, datetime.min.time(), tzinfo=timezone.utc).replace(hour=15, minute=30),
    ]
    reasons = ["General checkup", "Follow-up consultation", "Fever and cold"]
    for i, t in enumerate(times):
        pid, pname, pphone = patient_ids[i]
        await db.appointments.insert_one({
            "appointment_id": f"apt_{uuid.uuid4().hex[:12]}",
            "clinic_id": clinic_id,
            "patient_id": pid,
            "patient_name": pname,
            "patient_phone": pphone,
            "doctor_id": doctor_id,
            "doctor_name": "Dr. Anjali Mehta",
            "date_time": t.isoformat(),
            "duration_minutes": 30,
            "reason": reasons[i],
            "status": "scheduled",
            "created_at": now_iso,
        })

    # Two sample paid invoices for revenue chart
    for i in range(2):
        pid, pname, _ = patient_ids[i]
        await db.invoices.insert_one({
            "invoice_id": f"inv_{uuid.uuid4().hex[:12]}",
            "clinic_id": clinic_id,
            "patient_id": pid,
            "patient_name": pname,
            "amount": 500.0,
            "status": "paid",
            "created_at": now_iso,
            "paid_at": now_iso,
        })

    logger.info("Demo data seeded: doctor@demo.com / demo123, receptionist@demo.com / demo123, superadmin@hedesk.com / admin123")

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
    user = await db.users.find_one({"email": email})
    # Always return success to avoid email enumeration
    if user and user.get("password_hash"):
        token = secrets.token_urlsafe(32)
        expires_at = datetime.now(timezone.utc) + timedelta(hours=1)
        await db.password_reset_tokens.insert_one({
            "token": token,
            "user_id": user["user_id"],
            "email": email,
            "expires_at": expires_at.isoformat(),
            "used": False,
            "created_at": datetime.now(timezone.utc).isoformat(),
        })
        # Build reset link from request origin (sent by frontend)
        origin = request.headers.get("origin") or request.headers.get("referer", "").split("/auth")[0] or ""
        reset_link = f"{origin}/reset-password?token={token}"
        logger.info(f"[Password reset] Link for {email}: {reset_link}")

        html = f"""
        <div style="font-family: Arial, sans-serif; max-width: 560px; margin: 0 auto;">
          <h2 style="color: #0F172A;">Reset your hedesk password</h2>
          <p style="color: #475569;">Hi {user.get('name', 'there')},</p>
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
    if len(payload.new_password) < 6:
        raise HTTPException(status_code=400, detail="Password must be at least 6 characters")
    record = await db.password_reset_tokens.find_one({"token": payload.token, "used": False}, {"_id": 0})
    if not record:
        raise HTTPException(status_code=400, detail="Invalid or expired reset link")
    expires_at = record["expires_at"]
    if isinstance(expires_at, str):
        expires_at = datetime.fromisoformat(expires_at)
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=timezone.utc)
    if expires_at < datetime.now(timezone.utc):
        raise HTTPException(status_code=400, detail="Reset link has expired")

    new_hash = hash_password(payload.new_password)
    await db.users.update_one(
        {"user_id": record["user_id"]},
        {"$set": {"password_hash": new_hash}},
    )
    await db.password_reset_tokens.update_one(
        {"token": payload.token},
        {"$set": {"used": True, "used_at": datetime.now(timezone.utc).isoformat()}},
    )
    return {"ok": True, "message": "Password updated successfully."}

# ----------------------- Subscription / Stripe -----------------------
def _make_stripe(http_request: Request):
    host = str(http_request.base_url).rstrip("/")
    webhook_url = f"{host}/api/webhook/stripe"
    return StripeCheckout(api_key=STRIPE_API_KEY, webhook_url=webhook_url)

@api_router.get("/subscription/plans")
async def list_plans():
    return [
        {"plan_id": k, "name": v["name"], "amount": v["amount"], "currency": v["currency"]}
        for k, v in PLANS.items()
    ]

@api_router.get("/subscription/status")
async def subscription_status(user: dict = Depends(get_current_user)):
    if user["clinic_id"] == "super":
        return {"plan": "platform", "expires_at": None, "active": True}
    clinic = await db.clinics.find_one({"clinic_id": user["clinic_id"]}, {"_id": 0})
    if not clinic:
        raise HTTPException(status_code=404, detail="Clinic not found")
    expires_at = clinic.get("plan_expires_at")
    active = False
    if expires_at:
        dt = datetime.fromisoformat(expires_at) if isinstance(expires_at, str) else expires_at
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        active = dt > datetime.now(timezone.utc)
    return {
        "plan": clinic.get("plan", "trial"),
        "expires_at": expires_at,
        "active": active,
        "clinic_name": clinic.get("name"),
    }

@api_router.post("/payments/checkout")
async def create_checkout(payload: CheckoutRequest, http_request: Request, user: dict = Depends(require_admin_or_doctor)):
    plan = PLANS.get(payload.plan_id)
    if not plan:
        raise HTTPException(status_code=400, detail="Invalid plan")
    stripe_checkout = _make_stripe(http_request)
    origin = payload.origin_url.rstrip("/")
    success_url = f"{origin}/billing/upgrade?session_id={{CHECKOUT_SESSION_ID}}"
    cancel_url = f"{origin}/billing/upgrade?cancelled=1"
    metadata = {
        "user_id": user["user_id"],
        "clinic_id": user["clinic_id"],
        "plan_id": payload.plan_id,
        "email": user["email"],
    }
    req = CheckoutSessionRequest(
        amount=float(plan["amount"]),
        currency=plan["currency"],
        success_url=success_url,
        cancel_url=cancel_url,
        metadata=metadata,
    )
    session = await stripe_checkout.create_checkout_session(req)
    # Persist transaction record (BEFORE redirect)
    await db.payment_transactions.insert_one({
        "session_id": session.session_id,
        "user_id": user["user_id"],
        "user_email": user["email"],
        "clinic_id": user["clinic_id"],
        "plan_id": payload.plan_id,
        "amount": plan["amount"],
        "currency": plan["currency"],
        "metadata": metadata,
        "payment_status": "initiated",
        "status": "pending",
        "created_at": datetime.now(timezone.utc).isoformat(),
    })
    return {"url": session.url, "session_id": session.session_id}

@api_router.get("/payments/status/{session_id}")
async def payment_status(session_id: str, http_request: Request, user: dict = Depends(get_current_user)):
    txn = await db.payment_transactions.find_one({"session_id": session_id}, {"_id": 0})
    if not txn:
        raise HTTPException(status_code=404, detail="Transaction not found")
    # Idempotency: if already paid+activated, return cached
    if txn.get("status") == "complete" and txn.get("payment_status") == "paid":
        return {"status": txn["status"], "payment_status": txn["payment_status"], "plan_id": txn.get("plan_id")}

    stripe_checkout = _make_stripe(http_request)
    try:
        status_resp = await stripe_checkout.get_checkout_status(session_id)
    except Exception as e:
        # Session may not have propagated yet (Stripe ~1-2s delay) — return pending
        logger.info(f"Stripe status poll pending for {session_id}: {e}")
        return {"status": "open", "payment_status": "pending", "plan_id": txn.get("plan_id")}
    new_status = status_resp.status
    new_pay_status = status_resp.payment_status
    update_doc = {
        "status": new_status,
        "payment_status": new_pay_status,
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }
    await db.payment_transactions.update_one({"session_id": session_id}, {"$set": update_doc})

    # On success, activate clinic plan (only once)
    if new_pay_status == "paid" and txn.get("payment_status") != "paid":
        plan_id = txn.get("plan_id")
        clinic_id = txn.get("clinic_id")
        new_expiry = datetime.now(timezone.utc) + timedelta(days=30)
        await db.clinics.update_one(
            {"clinic_id": clinic_id},
            {"$set": {"plan": plan_id, "plan_expires_at": new_expiry.isoformat()}},
        )
        logger.info(f"Clinic {clinic_id} upgraded to {plan_id}")

    return {"status": new_status, "payment_status": new_pay_status, "plan_id": txn.get("plan_id")}

@api_router.post("/webhook/stripe")
async def stripe_webhook(request: Request):
    try:
        body = await request.body()
        signature = request.headers.get("Stripe-Signature", "")
        stripe_checkout = _make_stripe(request)
        webhook_response = await stripe_checkout.handle_webhook(body, signature)
        # Mirror activation logic on webhook
        session_id = webhook_response.session_id
        if webhook_response.payment_status == "paid":
            txn = await db.payment_transactions.find_one({"session_id": session_id}, {"_id": 0})
            if txn and txn.get("payment_status") != "paid":
                await db.payment_transactions.update_one(
                    {"session_id": session_id},
                    {"$set": {"payment_status": "paid", "status": "complete"}},
                )
                clinic_id = txn.get("clinic_id")
                plan_id = txn.get("plan_id")
                new_expiry = datetime.now(timezone.utc) + timedelta(days=30)
                await db.clinics.update_one(
                    {"clinic_id": clinic_id},
                    {"$set": {"plan": plan_id, "plan_expires_at": new_expiry.isoformat()}},
                )
        return {"received": True}
    except Exception as e:
        logger.error(f"Webhook error: {e}")
        return {"received": False}

# ----------------------- Super Admin -----------------------
@api_router.get("/admin/clinics")
async def admin_list_clinics(
    skip: int = Query(0, ge=0),
    limit: int = Query(100, ge=1, le=500),
    user: dict = Depends(require_super_admin),
):
    total = await db.clinics.count_documents({})
    clinics = await (
        db.clinics.find({}, {"_id": 0})
        .sort("created_at", -1)
        .skip(skip)
        .limit(limit)
        .to_list(limit)
    )
    if not clinics:
        return {"items": [], "total": total, "skip": skip, "limit": limit}

    # Bulk-aggregate counts for the page of clinics in 3 queries (instead of N*3)
    clinic_ids = [c["clinic_id"] for c in clinics]

    async def _counts_by_clinic(collection):
        pipeline = [
            {"$match": {"clinic_id": {"$in": clinic_ids}}},
            {"$group": {"_id": "$clinic_id", "n": {"$sum": 1}}},
        ]
        rows = await collection.aggregate(pipeline).to_list(len(clinic_ids))
        return {r["_id"]: r["n"] for r in rows}

    user_counts, patient_counts, appt_counts = await asyncio.gather(
        _counts_by_clinic(db.users),
        _counts_by_clinic(db.patients),
        _counts_by_clinic(db.appointments),
    )
    for c in clinics:
        c["user_count"] = user_counts.get(c["clinic_id"], 0)
        c["patient_count"] = patient_counts.get(c["clinic_id"], 0)
        c["appointment_count"] = appt_counts.get(c["clinic_id"], 0)
    return {"items": clinics, "total": total, "skip": skip, "limit": limit}

@api_router.get("/admin/users")
async def admin_list_users(
    skip: int = Query(0, ge=0),
    limit: int = Query(100, ge=1, le=500),
    user: dict = Depends(require_super_admin),
):
    total = await db.users.count_documents({})
    users = await (
        db.users.find({}, {"_id": 0, "password_hash": 0})
        .sort("created_at", -1)
        .skip(skip)
        .limit(limit)
        .to_list(limit)
    )
    return {"items": users, "total": total, "skip": skip, "limit": limit}

@api_router.get("/admin/transactions")
async def admin_list_transactions(
    skip: int = Query(0, ge=0),
    limit: int = Query(100, ge=1, le=500),
    user: dict = Depends(require_super_admin),
):
    total = await db.payment_transactions.count_documents({})
    txns = await (
        db.payment_transactions.find({}, {"_id": 0})
        .sort("created_at", -1)
        .skip(skip)
        .limit(limit)
        .to_list(limit)
    )
    return {"items": txns, "total": total, "skip": skip, "limit": limit}

@api_router.get("/admin/summary")
async def admin_summary(user: dict = Depends(require_super_admin)):
    clinics_count = await db.clinics.count_documents({})
    users_count = await db.users.count_documents({"role": {"$ne": "super_admin"}})
    patients_count = await db.patients.count_documents({})
    appointments_count = await db.appointments.count_documents({})

    # Sum paid revenue via aggregation (replaces fetching 1000 txns)
    rev_pipeline = [
        {"$match": {"payment_status": "paid"}},
        {"$group": {"_id": None, "total": {"$sum": "$amount"}}},
    ]
    rev = await db.payment_transactions.aggregate(rev_pipeline).to_list(1)
    mrr = rev[0]["total"] if rev else 0

    # Plan distribution via aggregation (replaces fetching 1000 clinic docs)
    plan_pipeline = [
        {"$group": {"_id": {"$ifNull": ["$plan", "trial"]}, "n": {"$sum": 1}}},
    ]
    plan_rows = await db.clinics.aggregate(plan_pipeline).to_list(20)
    by_plan = {r["_id"]: r["n"] for r in plan_rows}
    return {
        "clinics_count": clinics_count,
        "users_count": users_count,
        "patients_count": patients_count,
        "appointments_count": appointments_count,
        "total_revenue": mrr,
        "by_plan": by_plan,
    }

@api_router.put("/admin/clinics/{clinic_id}/plan")
async def admin_update_plan(clinic_id: str, plan: str = Query(...), user: dict = Depends(require_super_admin)):
    if plan not in ["trial", "basic", "pro", "cancelled"]:
        raise HTTPException(status_code=400, detail="Invalid plan")
    update = {"plan": plan}
    if plan in ("basic", "pro"):
        update["plan_expires_at"] = (datetime.now(timezone.utc) + timedelta(days=30)).isoformat()
    elif plan == "cancelled":
        update["plan_expires_at"] = datetime.now(timezone.utc).isoformat()
    await db.clinics.update_one({"clinic_id": clinic_id}, {"$set": update})
    return {"ok": True}

# ----------------------- Team Management (Admin/Doctor) -----------------------
@api_router.get("/team/members")
async def list_team_members(user: dict = Depends(require_admin_or_doctor)):
    members = await db.users.find(
        {"clinic_id": user["clinic_id"]},
        {"_id": 0, "password_hash": 0},
    ).sort("created_at", 1).to_list(500)
    return members

@api_router.post("/team/members")
async def add_team_member(payload: TeamMemberCreate, user: dict = Depends(require_admin_or_doctor)):
    email = payload.email.lower().strip()
    existing = await db.users.find_one({"email": email})
    if existing:
        raise HTTPException(status_code=400, detail="A user with this email already exists")
    if len(payload.password) < 6:
        raise HTTPException(status_code=400, detail="Password must be at least 6 characters")
    new_user_id = f"user_{uuid.uuid4().hex[:12]}"
    await db.users.insert_one({
        "user_id": new_user_id,
        "email": email,
        "password_hash": hash_password(payload.password),
        "name": payload.name,
        "role": payload.role,
        "clinic_id": user["clinic_id"],
        "provider": "email",
        "created_at": datetime.now(timezone.utc).isoformat(),
    })
    member = await db.users.find_one({"user_id": new_user_id}, {"_id": 0, "password_hash": 0})
    return member

class TeamMemberUpdate(BaseModel):
    name: Optional[str] = None
    role: Optional[Literal["admin", "doctor", "receptionist"]] = None

@api_router.put("/team/members/{member_user_id}")
async def update_team_member(member_user_id: str, payload: TeamMemberUpdate, user: dict = Depends(require_admin_or_doctor)):
    target = await db.users.find_one({"user_id": member_user_id, "clinic_id": user["clinic_id"]}, {"_id": 0})
    if not target:
        raise HTTPException(status_code=404, detail="Team member not found")
    if target.get("role") == "super_admin":
        raise HTTPException(status_code=403, detail="Cannot modify super admin")
    updates = {k: v for k, v in payload.model_dump().items() if v is not None}
    if not updates:
        raise HTTPException(status_code=400, detail="No fields to update")
    await db.users.update_one({"user_id": member_user_id}, {"$set": updates})
    member = await db.users.find_one({"user_id": member_user_id}, {"_id": 0, "password_hash": 0})
    return member

@api_router.delete("/team/members/{member_user_id}")
async def remove_team_member(member_user_id: str, user: dict = Depends(require_admin_or_doctor)):
    if member_user_id == user["user_id"]:
        raise HTTPException(status_code=400, detail="You cannot remove yourself")
    target = await db.users.find_one({"user_id": member_user_id, "clinic_id": user["clinic_id"]}, {"_id": 0})
    if not target:
        raise HTTPException(status_code=404, detail="Team member not found")
    if target.get("role") == "super_admin":
        raise HTTPException(status_code=403, detail="Cannot remove super admin")
    await db.users.delete_one({"user_id": member_user_id, "clinic_id": user["clinic_id"]})
    return {"ok": True}

# ----------------------- Clinic Settings -----------------------
@api_router.get("/clinic/settings")
async def get_clinic_settings(user: dict = Depends(get_current_user)):
    if user["clinic_id"] == "super":
        raise HTTPException(status_code=400, detail="Super admin has no clinic")
    clinic = await db.clinics.find_one({"clinic_id": user["clinic_id"]}, {"_id": 0})
    if not clinic:
        raise HTTPException(status_code=404, detail="Clinic not found")
    # Backfill slug for legacy clinics
    if not clinic.get("slug"):
        clinic["slug"] = await _ensure_clinic_slug(clinic)
    plan = await get_clinic_plan(user["clinic_id"])
    return {**clinic, "current_plan": plan}

@api_router.put("/clinic/slug")
async def update_clinic_slug(payload: ClinicSlugUpdate, user: dict = Depends(require_admin_or_doctor)):
    if user["clinic_id"] == "super":
        raise HTTPException(status_code=400, detail="Super admin has no clinic")
    desired = _slugify(payload.slug)
    if len(desired) < 3:
        raise HTTPException(status_code=400, detail="Slug must be at least 3 characters (a-z, 0-9, -)")
    # Check uniqueness excluding self
    existing = await db.clinics.find_one({"slug": desired, "clinic_id": {"$ne": user["clinic_id"]}}, {"_id": 0, "clinic_id": 1})
    if existing:
        raise HTTPException(status_code=409, detail="This slug is already taken")
    await db.clinics.update_one({"clinic_id": user["clinic_id"]}, {"$set": {"slug": desired}})
    return {"slug": desired}

@api_router.put("/clinic/settings")
async def update_clinic_settings(payload: ClinicSettingsUpdate, user: dict = Depends(require_admin_or_doctor)):
    if user["clinic_id"] == "super":
        raise HTTPException(status_code=400, detail="Super admin has no clinic")
    updates = {k: v for k, v in payload.model_dump().items() if v is not None}
    if not updates:
        raise HTTPException(status_code=400, detail="No fields to update")
    await db.clinics.update_one({"clinic_id": user["clinic_id"]}, {"$set": updates})
    clinic = await db.clinics.find_one({"clinic_id": user["clinic_id"]}, {"_id": 0})
    return clinic

@api_router.post("/clinic/logo")
async def upload_clinic_logo(file: UploadFile = File(...), user: dict = Depends(require_admin_or_doctor)):
    if user["clinic_id"] == "super":
        raise HTTPException(status_code=400, detail="Super admin has no clinic")
    ext = file.filename.split(".")[-1].lower() if "." in file.filename else "png"
    if ext not in ("png", "jpg", "jpeg", "webp", "svg"):
        raise HTTPException(status_code=400, detail="Logo must be png/jpg/webp/svg")
    file_id = uuid.uuid4().hex
    path = f"{APP_NAME}/logos/{user['clinic_id']}/{file_id}.{ext}"
    data = await file.read()
    if len(data) > 5 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="Logo too large (max 5MB)")
    content_type = file.content_type or "image/png"
    result = put_object(path, data, content_type)
    await db.files.insert_one({
        "file_id": file_id,
        "clinic_id": user["clinic_id"],
        "storage_path": result["path"],
        "original_filename": file.filename,
        "content_type": content_type,
        "size": result.get("size", len(data)),
        "is_deleted": False,
        "created_at": datetime.now(timezone.utc).isoformat(),
    })
    await db.clinics.update_one(
        {"clinic_id": user["clinic_id"]},
        {"$set": {"logo_file_id": file_id}},
    )
    return {"file_id": file_id}

@api_router.post("/clinic/banner")
async def upload_clinic_banner(file: UploadFile = File(...), user: dict = Depends(require_admin_or_doctor)):
    if user["clinic_id"] == "super":
        raise HTTPException(status_code=400, detail="Super admin has no clinic")
    ext = file.filename.split(".")[-1].lower() if "." in file.filename else "png"
    if ext not in ("png", "jpg", "jpeg", "webp"):
        raise HTTPException(status_code=400, detail="Banner must be png/jpg/webp")
    file_id = uuid.uuid4().hex
    path = f"{APP_NAME}/banners/{user['clinic_id']}/{file_id}.{ext}"
    data = await file.read()
    if len(data) > 10 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="Banner too large (max 10MB)")
    content_type = file.content_type or "image/png"
    result = put_object(path, data, content_type)
    await db.files.insert_one({
        "file_id": file_id,
        "clinic_id": user["clinic_id"],
        "storage_path": result["path"],
        "original_filename": file.filename,
        "content_type": content_type,
        "size": result.get("size", len(data)),
        "is_deleted": False,
        "created_at": datetime.now(timezone.utc).isoformat(),
    })
    await db.clinics.update_one(
        {"clinic_id": user["clinic_id"]},
        {"$set": {"banner_file_id": file_id}},
    )
    return {"file_id": file_id}

# ----------------------- Clinic Status -----------------------
@api_router.put("/clinic/status")
async def update_clinic_status(payload: ClinicStatusUpdate, user: dict = Depends(require_admin_or_doctor)):
    if user["clinic_id"] == "super":
        raise HTTPException(status_code=400, detail="Super admin has no clinic")
    update = {
        "status": payload.status,
        "status_message": payload.status_message or "",
        "status_until": payload.status_until or None,
        "status_changed_at": datetime.now(timezone.utc).isoformat(),
    }
    await db.clinics.update_one({"clinic_id": user["clinic_id"]}, {"$set": update})

    notified = 0
    failed = 0
    affected_count = 0
    if payload.notify_patients and payload.status != "open":
        # Find scheduled appointments in the closure window (today → status_until, or next 7 days)
        start = datetime.now(timezone.utc).strftime("%Y-%m-%dT00:00:00")
        if payload.status_until:
            end = f"{payload.status_until}T23:59:59"
        else:
            end = (datetime.now(timezone.utc) + timedelta(days=7)).strftime("%Y-%m-%dT23:59:59")
        affected = await db.appointments.find({
            "clinic_id": user["clinic_id"],
            "status": "scheduled",
            "date_time": {"$gte": start, "$lte": end},
        }, {"_id": 0}).to_list(1000)
        affected_count = len(affected)

        clinic = await db.clinics.find_one({"clinic_id": user["clinic_id"]}, {"_id": 0}) or {}
        if not (MSG91_AUTH_KEY and MSG91_TEMPLATE_ID):
            clinic = await db.clinics.find_one({"clinic_id": user["clinic_id"]}, {"_id": 0})
            return {"ok": True, "status": payload.status, "clinic": clinic, "affected_count": affected_count,
                    "notified": 0, "failed": 0,
                    "warning": "MSG91 not configured — affected patients NOT notified. Configure MSG91_AUTH_KEY/TEMPLATE_ID in backend .env."}

        for apt in affected:
            mobile = _format_msg91_mobile(apt.get("patient_phone", ""))
            if len(mobile) != 12:
                failed += 1
                continue
            short_msg = payload.status_message or f"Clinic {payload.status} until {payload.status_until or 'further notice'}"
            try:
                _send_msg91_sms_sync(mobile, {
                    "patient_name": apt.get("patient_name", "Patient")[:30],
                    "clinic_name": clinic.get("name", "Clinic")[:30],
                    "message": short_msg[:120],
                })
                notified += 1
            except Exception:
                failed += 1

    clinic = await db.clinics.find_one({"clinic_id": user["clinic_id"]}, {"_id": 0})
    return {"ok": True, "status": payload.status, "clinic": clinic,
            "affected_count": affected_count, "notified": notified, "failed": failed}

# ----------------------- Global Search -----------------------
def _safe_regex(q: str) -> str:
    # Escape mongo regex special chars
    import re as _re
    return _re.escape(q)

@api_router.get("/search")
async def global_search(
    q: str = Query(..., min_length=1),
    limit: int = Query(5, ge=1, le=20),
    user: dict = Depends(get_current_user),
):
    if user["clinic_id"] == "super":
        raise HTTPException(status_code=400, detail="Super admin has no clinic")
    pattern = _safe_regex(q.strip())
    if not pattern:
        return {"q": q, "results": {}}
    rx = {"$regex": pattern, "$options": "i"}
    clinic = {"clinic_id": user["clinic_id"]}

    proj_patient = {"_id": 0, "patient_id": 1, "name": 1, "phone": 1, "age": 1, "gender": 1}
    proj_user = {"_id": 0, "user_id": 1, "name": 1, "email": 1, "role": 1}
    proj_appt = {"_id": 0, "appointment_id": 1, "patient_name": 1, "doctor_name": 1, "date_time": 1, "status": 1, "type": 1}
    proj_presc = {"_id": 0, "prescription_id": 1, "patient_name": 1, "diagnosis": 1, "date": 1}
    proj_inv = {"_id": 0, "invoice_id": 1, "patient_name": 1, "amount": 1, "status": 1, "created_at": 1}
    proj_tx = {"_id": 0, "payment_session_id": 1, "amount": 1, "status": 1, "created_at": 1, "plan_id": 1}

    patients = await db.patients.find({**clinic, "$or": [{"name": rx}, {"phone": rx}, {"aadhar_number": rx}]}, proj_patient).limit(limit).to_list(limit)
    doctors = await db.users.find({**clinic, "role": {"$in": ["admin", "doctor"]}, "$or": [{"name": rx}, {"email": rx}]}, proj_user).limit(limit).to_list(limit)
    staff = await db.users.find({**clinic, "role": "receptionist", "$or": [{"name": rx}, {"email": rx}]}, proj_user).limit(limit).to_list(limit)
    appointments = await db.appointments.find({**clinic, "$or": [{"patient_name": rx}, {"doctor_name": rx}, {"reason": rx}]}, proj_appt).limit(limit).to_list(limit)
    prescriptions = await db.prescriptions.find({**clinic, "$or": [{"patient_name": rx}, {"diagnosis": rx}, {"notes": rx}]}, proj_presc).limit(limit).to_list(limit)
    invoices = await db.invoices.find({**clinic, "$or": [{"patient_name": rx}, {"invoice_id": rx}]}, proj_inv).limit(limit).to_list(limit)
    payments = await db.payment_transactions.find({**clinic, "$or": [{"payment_session_id": rx}, {"plan_id": rx}, {"status": rx}]}, proj_tx).limit(limit).to_list(limit)

    return {
        "q": q,
        "results": {
            "patients": patients,
            "doctors": doctors,
            "staff": staff,
            "appointments": appointments,
            "prescriptions": prescriptions,
            "invoices": invoices,
            "payments": payments,
        },
        "counts": {
            "patients": len(patients),
            "doctors": len(doctors),
            "staff": len(staff),
            "appointments": len(appointments),
            "prescriptions": len(prescriptions),
            "invoices": len(invoices),
            "payments": len(payments),
        },
    }

# ----------------------- Public Microsite -----------------------
def _public_clinic_view(clinic: dict) -> dict:
    """Strip internal fields and return only public-safe clinic data."""
    return {
        "slug": clinic.get("slug"),
        "name": clinic.get("name"),
        "tagline": clinic.get("tagline", ""),
        "address": clinic.get("address", ""),
        "phone": clinic.get("phone", ""),
        "primary_color": clinic.get("primary_color") or "#2563EB",
        "logo_file_id": clinic.get("logo_file_id"),
        "banner_file_id": clinic.get("banner_file_id"),
        "status": clinic.get("status", "open"),
        "status_message": clinic.get("status_message", ""),
        "status_until": clinic.get("status_until"),
    }

async def _get_clinic_by_slug(slug: str) -> dict:
    slug = (slug or "").strip().lower()
    clinic = await db.clinics.find_one({"slug": slug}, {"_id": 0})
    if not clinic:
        raise HTTPException(status_code=404, detail="Clinic not found")
    return clinic

@api_router.get("/public/clinic/{slug}")
async def public_clinic_profile(slug: str):
    clinic = await _get_clinic_by_slug(slug)
    return _public_clinic_view(clinic)

@api_router.get("/public/clinic/{slug}/doctors")
async def public_clinic_doctors(slug: str):
    clinic = await _get_clinic_by_slug(slug)
    docs = await db.users.find(
        {"clinic_id": clinic["clinic_id"], "role": {"$in": ["admin", "doctor"]}},
        {"_id": 0, "user_id": 1, "name": 1, "role": 1},
    ).sort("name", 1).to_list(100)
    return docs

@api_router.get("/public/clinic/{slug}/slots")
async def public_clinic_slots(slug: str, doctor_id: str = Query(...), date: str = Query(..., description="YYYY-MM-DD")):
    clinic = await _get_clinic_by_slug(slug)
    if clinic.get("status") and clinic["status"] != "open":
        return {"date": date, "doctor_id": doctor_id, "on_leave": True, "slots": [],
                "closed": True, "status": clinic["status"], "status_message": clinic.get("status_message", "")}
    # Verify doctor belongs to clinic
    doc_user = await db.users.find_one(
        {"user_id": doctor_id, "clinic_id": clinic["clinic_id"]},
        {"_id": 0, "user_id": 1, "name": 1},
    )
    if not doc_user:
        raise HTTPException(status_code=404, detail="Doctor not found")
    try:
        target = datetime.strptime(date, "%Y-%m-%d").date()
    except ValueError:
        raise HTTPException(status_code=400, detail="date must be YYYY-MM-DD")
    sched = await db.doctor_schedules.find_one(
        {"clinic_id": clinic["clinic_id"], "doctor_id": doctor_id}, {"_id": 0}
    ) or _default_schedule(clinic["clinic_id"], doctor_id)
    if date in (sched.get("leaves") or []):
        return {"date": date, "doctor_id": doctor_id, "on_leave": True, "slots": []}
    weekday = WEEKDAY_KEYS[target.weekday()]
    blocks = (sched.get("weekly_hours") or {}).get(weekday, [])
    slot_dur = sched.get("slot_duration_minutes", 30)
    candidates = []
    for b in blocks:
        start_m = _hhmm_to_minutes(b["start"])
        end_m = _hhmm_to_minutes(b["end"])
        cur = start_m
        while cur + slot_dur <= end_m:
            candidates.append(_minutes_to_hhmm(cur))
            cur += slot_dur
    day_start = f"{date}T00:00:00"
    day_end = f"{date}T23:59:59"
    appts = await db.appointments.find({
        "clinic_id": clinic["clinic_id"],
        "doctor_id": doctor_id,
        "date_time": {"$gte": day_start, "$lte": day_end},
        "status": "scheduled",
        "type": {"$ne": "walk_in"},
    }, {"_id": 0, "date_time": 1}).to_list(500)
    booked_times = {a["date_time"][11:16] for a in appts}
    slots = [{"time": c, "available": c not in booked_times} for c in candidates]
    return {"date": date, "doctor_id": doctor_id, "slot_duration_minutes": slot_dur, "on_leave": False, "slots": slots}

@api_router.post("/public/clinic/{slug}/book")
async def public_clinic_book(slug: str, payload: PublicBookingRequest):
    clinic = await _get_clinic_by_slug(slug)
    if clinic.get("status") and clinic["status"] != "open":
        raise HTTPException(status_code=409, detail=f"Clinic is currently {clinic['status']}. Online booking is paused.")
    # Validate doctor
    doctor = await db.users.find_one(
        {"user_id": payload.doctor_id, "clinic_id": clinic["clinic_id"]},
        {"_id": 0, "user_id": 1, "name": 1, "role": 1},
    )
    if not doctor or doctor.get("role") not in ("admin", "doctor"):
        raise HTTPException(status_code=404, detail="Doctor not found")
    # Normalize phone
    phone_digits = "".join(ch for ch in payload.phone if ch.isdigit())
    if len(phone_digits) < 10:
        raise HTTPException(status_code=400, detail="Valid phone number required")
    phone_canon = "+91" + phone_digits[-10:]
    # Find or create patient
    patient = await db.patients.find_one(
        {"clinic_id": clinic["clinic_id"], "phone": {"$regex": phone_digits[-10:] + "$"}},
        {"_id": 0},
    )
    if not patient:
        patient_id = f"pat_{uuid.uuid4().hex[:12]}"
        patient_doc = {
            "patient_id": patient_id,
            "clinic_id": clinic["clinic_id"],
            "name": payload.patient_name.strip()[:80],
            "phone": phone_canon,
            "age": payload.age,
            "gender": payload.gender or "",
            "address": "",
            "blood_group": "",
            "source": "microsite",
            "created_at": datetime.now(timezone.utc).isoformat(),
        }
        await db.patients.insert_one(patient_doc)
        patient = patient_doc
    # Collision check
    existing = await db.appointments.find_one({
        "clinic_id": clinic["clinic_id"],
        "doctor_id": payload.doctor_id,
        "date_time": payload.date_time,
        "status": "scheduled",
    })
    if existing:
        raise HTTPException(status_code=409, detail="This slot is no longer available")
    appointment_id = f"apt_{uuid.uuid4().hex[:12]}"
    apt = {
        "appointment_id": appointment_id,
        "clinic_id": clinic["clinic_id"],
        "patient_id": patient["patient_id"],
        "patient_name": patient["name"],
        "patient_phone": patient["phone"],
        "doctor_id": payload.doctor_id,
        "doctor_name": doctor["name"],
        "date_time": payload.date_time,
        "duration_minutes": 30,
        "reason": (payload.reason or "")[:200],
        "status": "scheduled",
        "type": "scheduled",
        "source": "microsite",
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    await db.appointments.insert_one(apt)

    # Booking confirmation SMS (best-effort, never blocks)
    sms_sent = False
    sms_error = None
    if MSG91_AUTH_KEY and MSG91_TEMPLATE_ID:
        mobile = _format_msg91_mobile(phone_canon)
        if len(mobile) == 12:
            try:
                dt_label = payload.date_time[:16].replace("T", " ")
                _send_msg91_sms_sync(mobile, {
                    "patient_name": patient["name"][:30],
                    "doctor": doctor["name"][:30],
                    "date_time": dt_label,
                    "clinic_name": clinic.get("name", "Clinic")[:30],
                })
                sms_sent = True
            except Exception as e:
                sms_error = str(e)[:100]

    apt.pop("_id", None)
    return {
        "ok": True,
        "appointment": apt,
        "patient_created": patient.get("source") == "microsite" and not existing,
        "sms_sent": sms_sent,
        "sms_error": sms_error,
    }

# ----------------------- Patient CSV Import -----------------------
def _parse_csv_rows(raw: bytes) -> List[dict]:
    """Parse CSV file bytes. Accepts these columns (case-insensitive, any order):
    name (required), phone (required), age, gender, address, blood_group, aadhar_number"""
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = raw.decode("latin-1", errors="replace")
    reader = csv.DictReader(io.StringIO(text))
    if not reader.fieldnames:
        raise HTTPException(status_code=400, detail="CSV is empty or missing headers")
    # Normalize headers
    norm_map = {h: h.strip().lower().replace(" ", "_") for h in reader.fieldnames}
    rows = []
    for raw_row in reader:
        row = {norm_map.get(k, k): (v.strip() if isinstance(v, str) else v) for k, v in raw_row.items()}
        rows.append(row)
    return rows

def _validate_patient_row(row: dict, idx: int) -> dict:
    out = {"index": idx, "errors": [], "warnings": []}
    name = (row.get("name") or "").strip()
    phone = (row.get("phone") or "").strip()
    if not name:
        out["errors"].append("Missing 'name'")
    if not phone:
        out["errors"].append("Missing 'phone'")
    phone_digits = "".join(ch for ch in phone if ch.isdigit())
    if phone and len(phone_digits) < 10:
        out["errors"].append("Phone must have 10 digits")
    age = row.get("age")
    if age:
        try:
            age = int(str(age).strip())
            if age < 0 or age > 130:
                out["warnings"].append("Age out of range")
        except (ValueError, TypeError):
            out["warnings"].append("Invalid age (ignored)")
            age = None
    gender = (row.get("gender") or "").strip().lower()
    if gender and gender not in ("male", "female", "other", "m", "f", "o"):
        out["warnings"].append("Unknown gender (ignored)")
        gender = ""
    gender = {"m": "male", "f": "female", "o": "other"}.get(gender, gender)
    out.update({
        "name": name[:80],
        "phone": ("+91" + phone_digits[-10:]) if phone_digits else "",
        "phone_digits10": phone_digits[-10:] if phone_digits else "",
        "age": age,
        "gender": gender,
        "address": (row.get("address") or "")[:200],
        "blood_group": (row.get("blood_group") or "")[:5],
        "aadhar_number": "".join(ch for ch in (row.get("aadhar_number") or "") if ch.isdigit())[:12] or None,
    })
    return out

@api_router.post("/patients/import/preview")
async def preview_patient_import(file: UploadFile = File(...), user: dict = Depends(require_admin_or_doctor)):
    if user["clinic_id"] == "super":
        raise HTTPException(status_code=400, detail="Super admin has no clinic")
    raw = await file.read()
    if len(raw) > 5 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="CSV too large (max 5MB)")
    rows = _parse_csv_rows(raw)
    if len(rows) > 5000:
        raise HTTPException(status_code=413, detail="Too many rows (max 5000). Split your file.")
    parsed = [_validate_patient_row(r, i) for i, r in enumerate(rows)]
    # Duplicate check by phone (last-10-digits) within clinic
    phones10 = [p["phone_digits10"] for p in parsed if p.get("phone_digits10")]
    existing = await db.patients.find(
        {"clinic_id": user["clinic_id"], "phone": {"$regex": "(" + "|".join(re.escape(p) for p in phones10) + ")$" if phones10 else "^$"}},
        {"_id": 0, "patient_id": 1, "name": 1, "phone": 1},
    ).to_list(5000) if phones10 else []
    existing_phones = {("".join(ch for ch in e["phone"] if ch.isdigit()))[-10:]: e for e in existing}
    for p in parsed:
        d10 = p.get("phone_digits10")
        if d10 and d10 in existing_phones:
            p["duplicate_of"] = existing_phones[d10]["patient_id"]
            p["duplicate_name"] = existing_phones[d10]["name"]
    summary = {
        "total": len(parsed),
        "valid": sum(1 for p in parsed if not p["errors"]),
        "errors": sum(1 for p in parsed if p["errors"]),
        "duplicates": sum(1 for p in parsed if p.get("duplicate_of")),
    }
    return {"summary": summary, "rows": parsed[:500], "total_rows": len(parsed)}

@api_router.post("/patients/import")
async def commit_patient_import(
    file: UploadFile = File(...),
    skip_duplicates: bool = Query(True),
    user: dict = Depends(require_admin_or_doctor),
):
    if user["clinic_id"] == "super":
        raise HTTPException(status_code=400, detail="Super admin has no clinic")
    raw = await file.read()
    if len(raw) > 5 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="CSV too large (max 5MB)")
    rows = _parse_csv_rows(raw)
    if len(rows) > 5000:
        raise HTTPException(status_code=413, detail="Too many rows (max 5000). Split your file.")

    parsed = [_validate_patient_row(r, i) for i, r in enumerate(rows)]
    phones10 = [p["phone_digits10"] for p in parsed if p.get("phone_digits10")]
    existing = await db.patients.find(
        {"clinic_id": user["clinic_id"], "phone": {"$regex": "(" + "|".join(re.escape(p) for p in phones10) + ")$" if phones10 else "^$"}},
        {"_id": 0, "phone": 1, "patient_id": 1},
    ).to_list(5000) if phones10 else []
    existing_phones = {("".join(ch for ch in e["phone"] if ch.isdigit()))[-10:] for e in existing}

    created = 0
    skipped = 0
    failed = 0
    now_iso = datetime.now(timezone.utc).isoformat()
    docs_to_insert = []
    for p in parsed:
        if p["errors"]:
            failed += 1
            continue
        d10 = p.get("phone_digits10")
        if d10 in existing_phones:
            if skip_duplicates:
                skipped += 1
                continue
            # fall through to insert; rare path
        docs_to_insert.append({
            "patient_id": f"pat_{uuid.uuid4().hex[:12]}",
            "clinic_id": user["clinic_id"],
            "name": p["name"],
            "phone": p["phone"],
            "age": p["age"],
            "gender": p["gender"],
            "address": p["address"],
            "blood_group": p["blood_group"],
            "aadhar_number": p["aadhar_number"],
            "source": "csv_import",
            "created_at": now_iso,
        })
        if d10:
            existing_phones.add(d10)  # prevent dupes-within-file
    if docs_to_insert:
        await db.patients.insert_many(docs_to_insert)
        created = len(docs_to_insert)
    return {"ok": True, "created": created, "skipped": skipped, "failed": failed}

# ----------------------- Invoice Share & PDF -----------------------
async def _ensure_invoice_share_token(invoice_id: str) -> str:
    inv = await db.invoices.find_one({"invoice_id": invoice_id}, {"_id": 0})
    if not inv:
        raise HTTPException(status_code=404, detail="Invoice not found")
    token = inv.get("share_token")
    if not token:
        token = secrets.token_urlsafe(16)
        await db.invoices.update_one(
            {"invoice_id": invoice_id},
            {"$set": {"share_token": token}},
        )
    return token

@api_router.get("/invoices/{invoice_id}/share")
async def get_invoice_share(invoice_id: str, user: dict = Depends(require_admin_or_doctor)):
    inv = await db.invoices.find_one({"invoice_id": invoice_id, "clinic_id": user["clinic_id"]}, {"_id": 0})
    if not inv:
        raise HTTPException(status_code=404, detail="Invoice not found")
    token = await _ensure_invoice_share_token(invoice_id)
    return {"share_token": token, "share_path": f"/invoice/{token}"}

@api_router.get("/public/invoice/{token}")
async def public_invoice(token: str):
    inv = await db.invoices.find_one({"share_token": token}, {"_id": 0})
    if not inv:
        raise HTTPException(status_code=404, detail="Invoice not found")
    clinic = await db.clinics.find_one({"clinic_id": inv["clinic_id"]}, {"_id": 0}) or {}
    visit = None
    if inv.get("visit_id"):
        visit = await db.visits.find_one({"visit_id": inv["visit_id"]}, {"_id": 0})
    patient = await db.patients.find_one({"patient_id": inv["patient_id"]}, {"_id": 0})
    return {
        "invoice": inv,
        "clinic": {
            "name": clinic.get("name", "Clinic"),
            "address": clinic.get("address", ""),
            "phone": clinic.get("phone", ""),
            "gstin": clinic.get("gstin", ""),
            "license_number": clinic.get("license_number", ""),
        },
        "patient": {
            "name": patient.get("name", "") if patient else inv.get("patient_name", ""),
            "phone": patient.get("phone", "") if patient else "",
        },
        "visit": visit,
    }

def _theme_for(clinic: dict):
    """Returns (primary_hex, accent_hex, theme_name) honoring clinic branding."""
    primary = clinic.get("primary_color") or "#2563EB"
    theme = clinic.get("pdf_theme") or "classic"
    # Map themes to a secondary/footer accent
    if theme == "modern":
        accent = "#0F172A"  # deep navy footer
    elif theme == "bold":
        accent = primary   # solid bold band
    else:  # classic
        accent = "#F1F5F9"  # subtle gray
    return primary, accent, theme

def _generate_invoice_pdf_bytes(invoice: dict, clinic: dict, patient: dict, visit: Optional[dict]) -> bytes:
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas
    from reportlab.lib import colors
    from reportlab.lib.units import mm

    primary, accent, theme = _theme_for(clinic)
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    width, height = A4

    # Header band — varies by theme
    if theme == "modern":
        # thin colored strip on the left
        c.setFillColor(colors.HexColor(primary))
        c.rect(0, 0, 8 * mm, height, fill=1, stroke=0)
        c.setFillColor(colors.HexColor("#0F172A"))
        c.setFont("Helvetica-Bold", 24)
        c.drawString(20 * mm, height - 22 * mm, clinic.get("name", "Clinic"))
        c.setFillColor(colors.HexColor("#64748B"))
        c.setFont("Helvetica", 10)
        line_y = height - 28 * mm
    elif theme == "bold":
        c.setFillColor(colors.HexColor(primary))
        c.rect(0, height - 38 * mm, width, 38 * mm, fill=1, stroke=0)
        c.setFillColor(colors.white)
        c.setFont("Helvetica-Bold", 26)
        c.drawString(20 * mm, height - 22 * mm, clinic.get("name", "Clinic"))
        c.setFont("Helvetica", 10)
        line_y = height - 28 * mm
    else:  # classic
        c.setFillColor(colors.HexColor(primary))
        c.rect(0, height - 30 * mm, width, 30 * mm, fill=1, stroke=0)
        c.setFillColor(colors.white)
        c.setFont("Helvetica-Bold", 22)
        c.drawString(20 * mm, height - 18 * mm, clinic.get("name", "Clinic"))
        c.setFont("Helvetica", 10)
        line_y = height - 24 * mm

    if clinic.get("address"):
        c.drawString(20 * mm, line_y, clinic["address"][:80])
        line_y -= 4 * mm
    info_parts = []
    if clinic.get("phone"):
        info_parts.append(f"Phone: {clinic['phone']}")
    if clinic.get("gstin"):
        info_parts.append(f"GSTIN: {clinic['gstin']}")
    if info_parts:
        c.drawString(20 * mm, line_y, " | ".join(info_parts))

    # Invoice title block
    c.setFillColor(colors.black)
    c.setFont("Helvetica-Bold", 18)
    c.drawString(20 * mm, height - 55 * mm, "INVOICE")
    c.setFont("Helvetica", 10)
    c.drawString(20 * mm, height - 61 * mm, f"Invoice #: {invoice['invoice_id'][-12:].upper()}")
    created = invoice.get("created_at", "")
    if created:
        c.drawString(20 * mm, height - 66 * mm, f"Date: {created[:10]}")
    status = invoice.get("status", "unpaid").upper()
    c.setFillColor(colors.HexColor("#10B981" if status == "PAID" else "#F59E0B"))
    c.setFont("Helvetica-Bold", 11)
    c.drawRightString(width - 20 * mm, height - 55 * mm, status)
    c.setFillColor(colors.black)

    # Bill To
    y = height - 85 * mm
    c.setFont("Helvetica-Bold", 11)
    c.drawString(20 * mm, y, "Bill To")
    c.setFont("Helvetica", 10)
    c.drawString(20 * mm, y - 5 * mm, patient.get("name", "Patient"))
    if patient.get("phone"):
        c.drawString(20 * mm, y - 10 * mm, patient["phone"])

    # Items table
    y = height - 115 * mm
    c.setFillColor(colors.HexColor("#F1F5F9"))
    c.rect(20 * mm, y - 2 * mm, width - 40 * mm, 8 * mm, fill=1, stroke=0)
    c.setFillColor(colors.black)
    c.setFont("Helvetica-Bold", 10)
    c.drawString(22 * mm, y + 1 * mm, "Description")
    c.drawRightString(width - 22 * mm, y + 1 * mm, "Amount (INR)")

    y -= 12 * mm
    c.setFont("Helvetica", 10)
    desc = "Consultation"
    if visit and visit.get("diagnosis"):
        desc = f"Consultation - {visit['diagnosis'][:60]}"
    c.drawString(22 * mm, y, desc)
    c.drawRightString(width - 22 * mm, y, f"Rs {invoice['amount']:.2f}")

    # Total
    y -= 18 * mm
    c.setStrokeColor(colors.HexColor("#E2E8F0"))
    c.line(20 * mm, y + 8 * mm, width - 20 * mm, y + 8 * mm)
    c.setFont("Helvetica-Bold", 14)
    c.drawString(22 * mm, y, "Total")
    c.setFillColor(colors.HexColor(primary))
    c.drawRightString(width - 22 * mm, y, f"Rs {invoice['amount']:.2f}")
    c.setFillColor(colors.black)

    # Footer
    c.setFont("Helvetica-Oblique", 9)
    c.setFillColor(colors.HexColor("#94A3B8"))
    c.drawString(20 * mm, 20 * mm, f"Generated by HeDesk - {clinic.get('name', '')}")
    if clinic.get("license_number"):
        c.drawString(20 * mm, 16 * mm, f"License: {clinic['license_number']}")
    if clinic.get("tagline"):
        c.drawRightString(width - 20 * mm, 20 * mm, clinic["tagline"][:60])
    else:
        c.drawRightString(width - 20 * mm, 20 * mm, "Thank you for choosing us!")

    c.showPage()
    c.save()
    buf.seek(0)
    return buf.read()

def _generate_prescription_pdf_bytes(presc: dict, clinic: dict, patient: dict, doctor: Optional[dict]) -> bytes:
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas
    from reportlab.lib import colors
    from reportlab.lib.units import mm

    primary, accent, theme = _theme_for(clinic)
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    width, height = A4

    # Header
    if theme == "modern":
        c.setFillColor(colors.HexColor(primary))
        c.rect(0, 0, 8 * mm, height, fill=1, stroke=0)
        c.setFillColor(colors.HexColor("#0F172A"))
        c.setFont("Helvetica-Bold", 22)
        c.drawString(20 * mm, height - 22 * mm, clinic.get("name", "Clinic"))
    else:
        c.setFillColor(colors.HexColor(primary))
        c.rect(0, height - 30 * mm, width, 30 * mm, fill=1, stroke=0)
        c.setFillColor(colors.white)
        c.setFont("Helvetica-Bold", 22)
        c.drawString(20 * mm, height - 18 * mm, clinic.get("name", "Clinic"))

    c.setFont("Helvetica", 9)
    c.drawString(20 * mm, height - 24 * mm, (clinic.get("address") or "")[:80])

    # Rx symbol
    c.setFillColor(colors.HexColor(primary))
    c.setFont("Helvetica-Bold", 36)
    c.drawString(20 * mm, height - 50 * mm, "Rx")

    # Patient block
    c.setFillColor(colors.black)
    c.setFont("Helvetica-Bold", 11)
    y = height - 60 * mm
    c.drawString(40 * mm, y, f"Patient: {patient.get('name', '')}")
    c.setFont("Helvetica", 10)
    bits = []
    if patient.get("age"):
        bits.append(f"{patient['age']} yrs")
    if patient.get("gender"):
        bits.append(str(patient["gender"]).capitalize())
    if patient.get("phone"):
        bits.append(patient["phone"])
    c.drawString(40 * mm, y - 5 * mm, " | ".join(bits))
    c.drawRightString(width - 20 * mm, y, f"Date: {(presc.get('date') or '')[:10]}")

    # Diagnosis
    y -= 18 * mm
    if presc.get("diagnosis"):
        c.setFont("Helvetica-Bold", 11)
        c.drawString(20 * mm, y, "Diagnosis:")
        c.setFont("Helvetica", 10)
        c.drawString(45 * mm, y, presc["diagnosis"][:80])
        y -= 8 * mm

    # Medicines table
    c.setFillColor(colors.HexColor("#F1F5F9"))
    c.rect(20 * mm, y - 2 * mm, width - 40 * mm, 8 * mm, fill=1, stroke=0)
    c.setFillColor(colors.black)
    c.setFont("Helvetica-Bold", 10)
    c.drawString(22 * mm, y + 1 * mm, "Medicine")
    c.drawString(75 * mm, y + 1 * mm, "Dosage")
    c.drawString(110 * mm, y + 1 * mm, "Frequency")
    c.drawString(150 * mm, y + 1 * mm, "Duration")
    y -= 10 * mm

    c.setFont("Helvetica", 10)
    for med in (presc.get("medicines") or [])[:18]:
        c.drawString(22 * mm, y, (med.get("name") or "")[:35])
        c.drawString(75 * mm, y, (med.get("dosage") or "")[:20])
        c.drawString(110 * mm, y, (med.get("frequency") or "")[:18])
        c.drawString(150 * mm, y, (med.get("duration") or "")[:20])
        y -= 6 * mm
        if (med.get("instructions") or "").strip():
            c.setFillColor(colors.HexColor("#64748B"))
            c.setFont("Helvetica-Oblique", 9)
            c.drawString(24 * mm, y, f"- {med['instructions'][:90]}")
            c.setFillColor(colors.black)
            c.setFont("Helvetica", 10)
            y -= 5 * mm
        if y < 50 * mm:
            break

    # Notes
    if presc.get("notes"):
        y -= 4 * mm
        c.setFont("Helvetica-Bold", 10)
        c.drawString(20 * mm, y, "Notes:")
        c.setFont("Helvetica", 9)
        y -= 5 * mm
        c.drawString(20 * mm, y, (presc["notes"] or "")[:120])

    # Signature
    c.setStrokeColor(colors.HexColor("#CBD5E1"))
    c.line(width - 70 * mm, 35 * mm, width - 20 * mm, 35 * mm)
    c.setFont("Helvetica", 9)
    c.setFillColor(colors.HexColor("#64748B"))
    sig_name = (doctor or {}).get("name") or presc.get("doctor_name") or "Doctor"
    c.drawString(width - 70 * mm, 32 * mm, f"Dr. {sig_name}" if not sig_name.lower().startswith("dr") else sig_name)
    if clinic.get("license_number"):
        c.drawString(width - 70 * mm, 28 * mm, f"License: {clinic['license_number']}")

    # Footer
    c.setFont("Helvetica-Oblique", 9)
    c.drawString(20 * mm, 20 * mm, f"Generated by HeDesk - {clinic.get('name', '')}")
    if clinic.get("tagline"):
        c.drawRightString(width - 20 * mm, 20 * mm, clinic["tagline"][:60])

    c.showPage()
    c.save()
    buf.seek(0)
    return buf.read()

@api_router.get("/prescriptions/{prescription_id}/pdf")
async def download_prescription_pdf(prescription_id: str, user: dict = Depends(get_current_user)):
    presc = await db.prescriptions.find_one({"prescription_id": prescription_id, "clinic_id": user["clinic_id"]}, {"_id": 0})
    if not presc:
        raise HTTPException(status_code=404, detail="Prescription not found")
    patient = await db.patients.find_one({"patient_id": presc.get("patient_id"), "clinic_id": user["clinic_id"]}, {"_id": 0}) or {}
    clinic = await db.clinics.find_one({"clinic_id": user["clinic_id"]}, {"_id": 0}) or {}
    doctor = None
    if presc.get("doctor_id"):
        doctor = await db.users.find_one({"user_id": presc["doctor_id"]}, {"_id": 0, "password_hash": 0})
    pdf_bytes = _generate_prescription_pdf_bytes(presc, clinic, patient, doctor)
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename=rx-{prescription_id[-8:]}.pdf'},
    )

@api_router.get("/invoices/{invoice_id}/pdf")
async def download_invoice_pdf(invoice_id: str, user: dict = Depends(require_admin_or_doctor)):
    inv = await db.invoices.find_one({"invoice_id": invoice_id, "clinic_id": user["clinic_id"]}, {"_id": 0})
    if not inv:
        raise HTTPException(status_code=404, detail="Invoice not found")
    clinic = await db.clinics.find_one({"clinic_id": inv["clinic_id"]}, {"_id": 0}) or {}
    patient = await db.patients.find_one({"patient_id": inv["patient_id"]}, {"_id": 0}) or {"name": inv.get("patient_name", ""), "phone": ""}
    visit = await db.visits.find_one({"visit_id": inv.get("visit_id", "")}, {"_id": 0}) if inv.get("visit_id") else None
    pdf_bytes = _generate_invoice_pdf_bytes(inv, clinic, patient, visit)
    return StreamingResponse(
        io.BytesIO(pdf_bytes),
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename=invoice-{invoice_id[-8:]}.pdf'},
    )

# ----------------------- DOCX Exports -----------------------
def _hex_to_rgb(hex_str: str):
    h = (hex_str or "#2563EB").lstrip("#")
    if len(h) != 6:
        h = "2563EB"
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)

def _generate_invoice_docx_bytes(invoice: dict, clinic: dict, patient: dict, visit: Optional[dict]) -> bytes:
    from docx import Document
    from docx.shared import Pt, RGBColor, Cm
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    primary_hex = clinic.get("primary_color") or "#2563EB"
    r, g, b = _hex_to_rgb(primary_hex)
    doc = Document()
    for sec in doc.sections:
        sec.top_margin = Cm(1.5); sec.bottom_margin = Cm(1.5)
        sec.left_margin = Cm(2); sec.right_margin = Cm(2)

    # Clinic name heading
    title = doc.add_paragraph()
    run = title.add_run(clinic.get("name", "Clinic"))
    run.bold = True; run.font.size = Pt(22)
    run.font.color.rgb = RGBColor(r, g, b)

    if clinic.get("address"):
        p = doc.add_paragraph(); p.add_run(clinic["address"]).font.size = Pt(9)
    meta_bits = []
    if clinic.get("phone"): meta_bits.append(f"Phone: {clinic['phone']}")
    if clinic.get("gstin"): meta_bits.append(f"GSTIN: {clinic['gstin']}")
    if meta_bits:
        p = doc.add_paragraph(); p.add_run(" | ".join(meta_bits)).font.size = Pt(9)

    doc.add_paragraph()

    # Invoice header row
    hdr = doc.add_paragraph()
    hdr_run = hdr.add_run("INVOICE")
    hdr_run.bold = True; hdr_run.font.size = Pt(18)
    info = doc.add_paragraph()
    info.add_run(f"Invoice #: {invoice['invoice_id'][-12:].upper()}\n").font.size = Pt(10)
    if invoice.get("created_at"):
        info.add_run(f"Date: {invoice['created_at'][:10]}\n").font.size = Pt(10)
    status_run = info.add_run(f"Status: {invoice.get('status','unpaid').upper()}")
    status_run.bold = True; status_run.font.size = Pt(11)
    status_run.font.color.rgb = RGBColor(0x10, 0xB9, 0x81) if invoice.get("status") == "paid" else RGBColor(0xF5, 0x9E, 0x0B)

    # Bill to
    doc.add_paragraph()
    p = doc.add_paragraph(); p.add_run("Bill To").bold = True
    doc.add_paragraph(patient.get("name", "Patient"))
    if patient.get("phone"):
        doc.add_paragraph(patient["phone"])

    # Items table
    doc.add_paragraph()
    table = doc.add_table(rows=2, cols=2)
    table.style = "Light Grid"
    hdr_cells = table.rows[0].cells
    hdr_cells[0].text = "Description"
    hdr_cells[1].text = "Amount (INR)"
    for cell in hdr_cells:
        for p in cell.paragraphs:
            for run in p.runs:
                run.bold = True
    desc = "Consultation"
    if visit and visit.get("diagnosis"):
        desc = f"Consultation - {visit['diagnosis'][:80]}"
    row = table.rows[1].cells
    row[0].text = desc
    row[1].text = f"Rs {invoice['amount']:.2f}"

    # Total
    doc.add_paragraph()
    total = doc.add_paragraph()
    tr1 = total.add_run("Total: "); tr1.bold = True; tr1.font.size = Pt(14)
    tr2 = total.add_run(f"Rs {invoice['amount']:.2f}")
    tr2.bold = True; tr2.font.size = Pt(14)
    tr2.font.color.rgb = RGBColor(r, g, b)

    # Footer
    doc.add_paragraph()
    foot = doc.add_paragraph()
    foot_run = foot.add_run(f"Generated by HeDesk - {clinic.get('name', '')}")
    foot_run.italic = True; foot_run.font.size = Pt(9)
    foot_run.font.color.rgb = RGBColor(0x94, 0xA3, 0xB8)
    if clinic.get("license_number"):
        p = doc.add_paragraph(); r2 = p.add_run(f"License: {clinic['license_number']}")
        r2.italic = True; r2.font.size = Pt(9); r2.font.color.rgb = RGBColor(0x94, 0xA3, 0xB8)
    if clinic.get("tagline"):
        p = doc.add_paragraph(); r2 = p.add_run(clinic["tagline"])
        r2.italic = True; r2.font.size = Pt(9); r2.font.color.rgb = RGBColor(0x94, 0xA3, 0xB8)

    buf = io.BytesIO(); doc.save(buf); buf.seek(0); return buf.read()

def _generate_prescription_docx_bytes(presc: dict, clinic: dict, patient: dict, doctor: Optional[dict]) -> bytes:
    from docx import Document
    from docx.shared import Pt, RGBColor, Cm
    primary_hex = clinic.get("primary_color") or "#2563EB"
    r, g, b = _hex_to_rgb(primary_hex)
    doc = Document()
    for sec in doc.sections:
        sec.top_margin = Cm(1.5); sec.bottom_margin = Cm(1.5)
        sec.left_margin = Cm(2); sec.right_margin = Cm(2)

    title = doc.add_paragraph()
    run = title.add_run(clinic.get("name", "Clinic"))
    run.bold = True; run.font.size = Pt(22)
    run.font.color.rgb = RGBColor(r, g, b)
    if clinic.get("address"):
        p = doc.add_paragraph(); p.add_run(clinic["address"]).font.size = Pt(9)
    doc.add_paragraph()

    rx = doc.add_paragraph()
    rx_run = rx.add_run("Rx")
    rx_run.bold = True; rx_run.font.size = Pt(36); rx_run.font.color.rgb = RGBColor(r, g, b)

    # Patient block
    info = doc.add_paragraph()
    info.add_run(f"Patient: {patient.get('name', '')}\n").bold = True
    bits = []
    if patient.get("age"): bits.append(f"{patient['age']} yrs")
    if patient.get("gender"): bits.append(str(patient["gender"]).capitalize())
    if patient.get("phone"): bits.append(patient["phone"])
    info.add_run(" | ".join(bits) + "\n").font.size = Pt(10)
    info.add_run(f"Date: {(presc.get('date') or '')[:10]}").font.size = Pt(10)

    if presc.get("diagnosis"):
        p = doc.add_paragraph()
        p.add_run("Diagnosis: ").bold = True
        p.add_run(presc["diagnosis"])

    # Medicines table
    meds = presc.get("medicines") or []
    if meds:
        doc.add_paragraph()
        table = doc.add_table(rows=1 + len(meds), cols=4)
        table.style = "Light Grid"
        hdr = table.rows[0].cells
        for i, h in enumerate(["Medicine", "Dosage", "Frequency", "Duration"]):
            hdr[i].text = h
            for p in hdr[i].paragraphs:
                for run in p.runs:
                    run.bold = True
        for idx, m in enumerate(meds):
            row = table.rows[idx + 1].cells
            row[0].text = (m.get("name") or "")
            row[1].text = (m.get("dosage") or "")
            row[2].text = (m.get("frequency") or "")
            row[3].text = (m.get("duration") or "")
        # Instructions notes after table
        for m in meds:
            if (m.get("instructions") or "").strip():
                p = doc.add_paragraph()
                r2 = p.add_run(f"- {m.get('name', '')}: {m['instructions']}")
                r2.italic = True; r2.font.size = Pt(9)
                r2.font.color.rgb = RGBColor(0x64, 0x74, 0x8B)

    if presc.get("notes"):
        doc.add_paragraph()
        p = doc.add_paragraph()
        p.add_run("Notes: ").bold = True
        p.add_run(presc["notes"])

    # Signature
    doc.add_paragraph()
    doc.add_paragraph()
    sig = doc.add_paragraph()
    sig_name = (doctor or {}).get("name") or presc.get("doctor_name") or "Doctor"
    sig.add_run("_" * 30 + "\n").font.size = Pt(9)
    sig_run = sig.add_run(f"Dr. {sig_name}" if not sig_name.lower().startswith("dr") else sig_name)
    sig_run.font.size = Pt(10); sig_run.font.color.rgb = RGBColor(0x64, 0x74, 0x8B)
    if clinic.get("license_number"):
        sig.add_run(f"\nLicense: {clinic['license_number']}").font.size = Pt(9)

    buf = io.BytesIO(); doc.save(buf); buf.seek(0); return buf.read()

@api_router.get("/invoices/{invoice_id}/docx")
async def download_invoice_docx(invoice_id: str, user: dict = Depends(require_admin_or_doctor)):
    inv = await db.invoices.find_one({"invoice_id": invoice_id, "clinic_id": user["clinic_id"]}, {"_id": 0})
    if not inv:
        raise HTTPException(status_code=404, detail="Invoice not found")
    clinic = await db.clinics.find_one({"clinic_id": inv["clinic_id"]}, {"_id": 0}) or {}
    patient = await db.patients.find_one({"patient_id": inv["patient_id"]}, {"_id": 0}) or {"name": inv.get("patient_name", ""), "phone": ""}
    visit = await db.visits.find_one({"visit_id": inv.get("visit_id", "")}, {"_id": 0}) if inv.get("visit_id") else None
    data = _generate_invoice_docx_bytes(inv, clinic, patient, visit)
    return StreamingResponse(
        io.BytesIO(data),
        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        headers={"Content-Disposition": f'attachment; filename=invoice-{invoice_id[-8:]}.docx'},
    )

@api_router.get("/prescriptions/{prescription_id}/docx")
async def download_prescription_docx(prescription_id: str, user: dict = Depends(get_current_user)):
    presc = await db.prescriptions.find_one({"prescription_id": prescription_id, "clinic_id": user["clinic_id"]}, {"_id": 0})
    if not presc:
        raise HTTPException(status_code=404, detail="Prescription not found")
    patient = await db.patients.find_one({"patient_id": presc.get("patient_id"), "clinic_id": user["clinic_id"]}, {"_id": 0}) or {}
    clinic = await db.clinics.find_one({"clinic_id": user["clinic_id"]}, {"_id": 0}) or {}
    doctor = None
    if presc.get("doctor_id"):
        doctor = await db.users.find_one({"user_id": presc["doctor_id"]}, {"_id": 0, "password_hash": 0})
    data = _generate_prescription_docx_bytes(presc, clinic, patient, doctor)
    return StreamingResponse(
        io.BytesIO(data),
        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        headers={"Content-Disposition": f'attachment; filename=rx-{prescription_id[-8:]}.docx'},
    )

@api_router.get("/public/invoice/{token}/pdf")
async def public_invoice_pdf(token: str):
    inv = await db.invoices.find_one({"share_token": token}, {"_id": 0})
    if not inv:
        raise HTTPException(status_code=404, detail="Invoice not found")
    clinic = await db.clinics.find_one({"clinic_id": inv["clinic_id"]}, {"_id": 0}) or {}
    patient = await db.patients.find_one({"patient_id": inv["patient_id"]}, {"_id": 0}) or {"name": inv.get("patient_name", ""), "phone": ""}
    visit = await db.visits.find_one({"visit_id": inv.get("visit_id", "")}, {"_id": 0}) if inv.get("visit_id") else None
    pdf_bytes = _generate_invoice_pdf_bytes(inv, clinic, patient, visit)
    return StreamingResponse(
        io.BytesIO(pdf_bytes),
        media_type="application/pdf",
        headers={"Content-Disposition": f'inline; filename=invoice-{inv["invoice_id"][-8:]}.pdf'},
    )

# ----------------------- Razorpay Payments -----------------------
@api_router.post("/payments/razorpay/order")
async def razorpay_create_order(payload: RazorpayOrderRequest, user: dict = Depends(require_admin_or_doctor)):
    if not razorpay_client:
        raise HTTPException(status_code=503, detail="Razorpay not configured")
    plan = PLANS.get(payload.plan_id)
    if not plan:
        raise HTTPException(status_code=400, detail="Invalid plan")
    amount_paise = int(plan["amount"] * 100)
    receipt = f"hd_{user['clinic_id'][:14]}_{uuid.uuid4().hex[:6]}"[:40]
    try:
        order = razorpay_client.order.create({
            "amount": amount_paise,
            "currency": "INR",
            "receipt": receipt,
            "notes": {
                "plan_id": payload.plan_id,
                "clinic_id": user["clinic_id"],
                "user_id": user["user_id"],
            },
        })
    except Exception as e:
        logger.error(f"Razorpay order create failed: {e}")
        raise HTTPException(status_code=500, detail="Could not create Razorpay order")
    await db.payment_transactions.insert_one({
        "session_id": order["id"],
        "provider": "razorpay",
        "user_id": user["user_id"],
        "user_email": user["email"],
        "clinic_id": user["clinic_id"],
        "plan_id": payload.plan_id,
        "amount": plan["amount"],
        "currency": plan["currency"],
        "metadata": {"plan_id": payload.plan_id, "user_id": user["user_id"], "clinic_id": user["clinic_id"]},
        "payment_status": "initiated",
        "status": "pending",
        "created_at": datetime.now(timezone.utc).isoformat(),
    })
    return {
        "order_id": order["id"],
        "amount": amount_paise,
        "currency": "INR",
        "key_id": RAZORPAY_KEY_ID,
        "plan_name": plan["name"],
        "user_email": user["email"],
        "user_name": user["name"],
    }

@api_router.post("/payments/razorpay/verify")
async def razorpay_verify(payload: RazorpayVerifyRequest, user: dict = Depends(require_admin_or_doctor)):
    if not razorpay_client:
        raise HTTPException(status_code=503, detail="Razorpay not configured")
    # Verify signature
    try:
        razorpay_client.utility.verify_payment_signature({
            "razorpay_order_id": payload.razorpay_order_id,
            "razorpay_payment_id": payload.razorpay_payment_id,
            "razorpay_signature": payload.razorpay_signature,
        })
    except Exception as e:
        logger.error(f"Razorpay signature verify failed: {e}")
        raise HTTPException(status_code=400, detail="Invalid payment signature")

    # Activate plan
    txn = await db.payment_transactions.find_one({"session_id": payload.razorpay_order_id}, {"_id": 0})
    if not txn:
        raise HTTPException(status_code=404, detail="Order not found")
    if txn.get("clinic_id") != user["clinic_id"]:
        raise HTTPException(status_code=403, detail="Order does not belong to this clinic")

    if txn.get("payment_status") != "paid":
        plan_id = txn.get("plan_id")
        new_expiry = datetime.now(timezone.utc) + timedelta(days=30)
        await db.clinics.update_one(
            {"clinic_id": user["clinic_id"]},
            {"$set": {"plan": plan_id, "plan_expires_at": new_expiry.isoformat()}},
        )
        await db.payment_transactions.update_one(
            {"session_id": payload.razorpay_order_id},
            {"$set": {
                "status": "complete",
                "payment_status": "paid",
                "payment_id": payload.razorpay_payment_id,
                "updated_at": datetime.now(timezone.utc).isoformat(),
            }},
        )
        logger.info(f"Razorpay: clinic {user['clinic_id']} upgraded to {plan_id}")
    return {"ok": True, "plan_id": txn.get("plan_id")}

# ----------------------- App Lifecycle -----------------------
@app.on_event("startup")
async def startup():
    await db.users.create_index("email", unique=True)
    await db.users.create_index("user_id", unique=True)
    await db.user_sessions.create_index("session_token")
    await db.patients.create_index([("clinic_id", 1), ("created_at", -1)])
    await db.appointments.create_index([("clinic_id", 1), ("date_time", 1)])
    await db.invoices.create_index([("clinic_id", 1), ("created_at", -1)])
    await db.prescriptions.create_index([("clinic_id", 1), ("patient_id", 1), ("created_at", -1)])
    await db.prescriptions.create_index("share_token")
    await db.payment_transactions.create_index("session_id", unique=True)
    await seed_demo()
    init_storage()

@app.on_event("shutdown")
async def shutdown():
    client.close()

# ----------------------- Health -----------------------
@api_router.get("/")
async def root():
    return {"app": "hedesk", "ok": True}

@api_router.get("/system/integrations")
async def system_integrations(user: dict = Depends(get_current_user)):
    return {
        "msg91": {
            "configured": bool(MSG91_AUTH_KEY and MSG91_TEMPLATE_ID),
            "has_auth_key": bool(MSG91_AUTH_KEY),
            "has_template_id": bool(MSG91_TEMPLATE_ID),
            "note": "MSG91 requires server IP whitelisting in your account.",
        },
        "razorpay": {"configured": bool(RAZORPAY_KEY_ID and RAZORPAY_KEY_SECRET)},
        "stripe": {"configured": bool(STRIPE_API_KEY)},
        "resend": {"configured": bool(RESEND_API_KEY)},
        "object_storage": {"configured": bool(EMERGENT_LLM_KEY)},
    }

app.include_router(api_router)

app.add_middleware(
    CORSMiddleware,
    allow_origin_regex=".*",
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
