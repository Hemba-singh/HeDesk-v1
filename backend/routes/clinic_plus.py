"""Clinic P0+P1 backend: branches, follow-ups/recall, treatment plans/packages,
patient typeahead, EMR specialty templates, doctor context, doctor profile.

Design notes
------------
* Tenant boundary is always `clinic_id` (one clinic account = one organisation).
  Patients are shared across branches: they carry no branch_id. Appointments,
  queue entries (same collection), invoices, follow-ups and treatment plans
  carry `branch_id`.
* The first/default ("main") branch is created lazily from the clinic profile
  the first time branches are listed or a branch_id has to be resolved, so
  existing single-branch clinics need no migration. Records created before
  this module have no branch_id; branch filters treat a missing branch_id as
  belonging to the default branch (see `branch_filter_query`).
* Creating a 2nd+ active branch is gated on the `branches` plan feature
  (Pro / Hospital / active trial). Basic clinics keep exactly one branch.
* Follow-ups are auto-created when a visit/prescription is saved with a
  `follow_up_date` (see routes/patients.py, routes/prescriptions.py) and can
  also be created manually. WhatsApp recall reuses routes/whatsapp.send_text,
  so quota / opt-out / dedup / feature-switch rules all apply.
* Treatment plans store sessions, instalments and payments inline and derive
  paid/balance/instalment status on every write (`_plan_recompute`), so the
  stored document is always self-consistent for list screens.
"""
from core import *  # noqa: F401,F403 - db, api_router, auth/RBAC/entitlement helpers
from datetime import datetime, timezone, timedelta, date
from fastapi import HTTPException, Depends, Query
from typing import Optional, List, Literal
from pydantic import BaseModel, Field
import re
import uuid

# --------------------------------------------------------------------------
# Small shared helpers (also imported by patients/prescriptions/appointments/
# queue/billing route modules)
# --------------------------------------------------------------------------

FRONT_DESK_ROLES = ("admin", "doctor", "receptionist", "super_admin")
CLINICAL_ROLES = ("admin", "doctor", "super_admin")


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _today() -> date:
    # Matches core._today_iso_bounds (UTC date) used by the queue engine.
    return datetime.now(timezone.utc).date()


def _parse_date(value) -> Optional[date]:
    if not value:
        return None
    if isinstance(value, date) and not isinstance(value, datetime):
        return value
    try:
        return date.fromisoformat(str(value)[:10])
    except (ValueError, TypeError):
        return None


def _require_roles(user: dict, roles, detail="Insufficient permissions"):
    if user.get("role") not in roles:
        raise HTTPException(status_code=403, detail=detail)
    return user


def _require_clinic(user: dict) -> str:
    if not user.get("clinic_id") or user["clinic_id"] == "super":
        raise HTTPException(status_code=400, detail="Super admin has no clinic")
    return user["clinic_id"]


def normalize_vitals(vitals) -> Optional[dict]:
    """Accept a Vitals model/dict, drop empty fields, derive BMI when possible."""
    if vitals is None:
        return None
    data = vitals.model_dump() if hasattr(vitals, "model_dump") else dict(vitals)
    data = {k: v for k, v in data.items() if v is not None and v != ""}
    if data.get("bmi") is None and data.get("weight_kg") and data.get("height_cm"):
        try:
            h_m = float(data["height_cm"]) / 100.0
            if h_m > 0:
                data["bmi"] = round(float(data["weight_kg"]) / (h_m * h_m), 1)
        except (TypeError, ValueError, ZeroDivisionError):
            pass
    return data or None


# --------------------------------------------------------------------------
# Branches
# --------------------------------------------------------------------------

async def ensure_default_branch(clinic_id: str) -> dict:
    """Return the clinic's default branch, creating it lazily from the clinic
    profile on first use. Idempotent; safe for pre-branch clinics."""
    existing = await db.branches.find_one(
        {"clinic_id": clinic_id, "is_default": True}, {"_id": 0})
    if existing:
        return existing
    # A clinic may already have branches but none flagged default (manual data).
    any_branch = await db.branches.find_one(
        {"clinic_id": clinic_id}, {"_id": 0}, sort=[("created_at", 1)])
    if any_branch:
        await db.branches.update_one(
            {"branch_id": any_branch["branch_id"], "clinic_id": clinic_id},
            {"$set": {"is_default": True}})
        any_branch["is_default"] = True
        return any_branch
    clinic = await db.clinics.find_one({"clinic_id": clinic_id}, {"_id": 0}) or {}
    doc = {
        "branch_id": f"br_{uuid.uuid4().hex[:12]}",
        "clinic_id": clinic_id,
        "name": clinic.get("name") or "Main branch",
        "code": "MAIN",
        "address": clinic.get("address") or "",
        "phone": clinic.get("phone") or "",
        "email": clinic.get("email") or "",
        "is_default": True,
        "is_active": True,
        "created_at": _now_iso(),
        "updated_at": _now_iso(),
    }
    # Upsert keyed on (clinic_id, is_default) so concurrent first requests
    # converge on one default branch instead of creating two.
    await db.branches.update_one(
        {"clinic_id": clinic_id, "is_default": True},
        {"$setOnInsert": doc}, upsert=True)
    return await db.branches.find_one(
        {"clinic_id": clinic_id, "is_default": True}, {"_id": 0}) or doc


async def resolve_branch_id(clinic_id: str, branch_id: Optional[str]) -> str:
    """Validate a client-supplied branch_id, or fall back to the default
    branch. Raises 400 for an unknown/inactive branch of this clinic."""
    if branch_id:
        branch = await db.branches.find_one(
            {"branch_id": branch_id, "clinic_id": clinic_id}, {"_id": 0})
        if not branch:
            raise HTTPException(status_code=400, detail="Branch not found for this clinic")
        if branch.get("is_active") is False:
            raise HTTPException(status_code=400, detail="This branch is inactive")
        return branch_id
    default = await ensure_default_branch(clinic_id)
    return default["branch_id"]


async def branch_filter_query(clinic_id: str, branch_id: Optional[str]) -> dict:
    """Mongo fragment for a branch filter. Legacy records without branch_id
    belong to the default branch, so filtering by the default branch also
    matches missing/None branch_id."""
    if not branch_id:
        return {}
    default = await ensure_default_branch(clinic_id)
    if branch_id == default["branch_id"]:
        return {"$or": [{"branch_id": branch_id},
                        {"branch_id": {"$exists": False}},
                        {"branch_id": None}]}
    return {"branch_id": branch_id}


class BranchCreate(BaseModel):
    name: str
    code: Optional[str] = ""
    address: Optional[str] = ""
    phone: Optional[str] = ""
    email: Optional[str] = ""


class BranchUpdate(BaseModel):
    name: Optional[str] = None
    code: Optional[str] = None
    address: Optional[str] = None
    phone: Optional[str] = None
    email: Optional[str] = None
    is_active: Optional[bool] = None
    is_default: Optional[bool] = None


@api_router.get("/branches")
async def list_branches(user: dict = Depends(get_current_user)):
    clinic_id = _require_clinic(user)
    await ensure_default_branch(clinic_id)
    items = await db.branches.find(
        {"clinic_id": clinic_id}, {"_id": 0}).sort("created_at", 1).to_list(200)
    ent = await get_clinic_entitlements(clinic_id)
    return {
        "items": items,
        "multi_branch_enabled": bool(ent["features"].get("branches")),
        "plan": ent["plan"],
    }


@api_router.post("/branches")
async def create_branch(payload: BranchCreate, user: dict = Depends(require_admin_or_doctor)):
    clinic_id = _require_clinic(user)
    await require_write_access(clinic_id)
    await ensure_default_branch(clinic_id)
    active_count = await db.branches.count_documents(
        {"clinic_id": clinic_id, "is_active": {"$ne": False}})
    if active_count >= 1:
        # 2nd+ branch is the Pro "all branches" entitlement (trial = Pro).
        await require_plan_feature(clinic_id, "branches")
    name = (payload.name or "").strip()
    if not name:
        raise HTTPException(status_code=400, detail="Branch name is required")
    doc = {
        "branch_id": f"br_{uuid.uuid4().hex[:12]}",
        "clinic_id": clinic_id,
        "name": name,
        "code": (payload.code or "").strip().upper()[:12],
        "address": payload.address or "",
        "phone": payload.phone or "",
        "email": payload.email or "",
        "is_default": False,
        "is_active": True,
        "created_at": _now_iso(),
        "updated_at": _now_iso(),
    }
    await db.branches.insert_one(doc)
    doc.pop("_id", None)
    await log_audit(user, "branch.create", "branch", doc["branch_id"], {"name": name})
    return doc


@api_router.put("/branches/{branch_id}")
async def update_branch(branch_id: str, payload: BranchUpdate,
                        user: dict = Depends(require_admin_or_doctor)):
    clinic_id = _require_clinic(user)
    branch = await db.branches.find_one(
        {"branch_id": branch_id, "clinic_id": clinic_id}, {"_id": 0})
    if not branch:
        raise HTTPException(status_code=404, detail="Branch not found")
    updates = {k: v for k, v in payload.model_dump().items() if v is not None}
    if not updates:
        raise HTTPException(status_code=400, detail="No fields to update")
    if updates.get("is_active") is False and branch.get("is_default"):
        raise HTTPException(status_code=400,
                            detail="Make another branch the default before deactivating this one")
    if updates.get("is_active") is True and branch.get("is_active") is False:
        active_count = await db.branches.count_documents(
            {"clinic_id": clinic_id, "is_active": {"$ne": False}})
        if active_count >= 1:
            await require_plan_feature(clinic_id, "branches")
    make_default = updates.pop("is_default", None)
    if make_default:
        await db.branches.update_many(
            {"clinic_id": clinic_id}, {"$set": {"is_default": False}})
        updates["is_default"] = True
        updates["is_active"] = True
    updates["updated_at"] = _now_iso()
    await db.branches.update_one(
        {"branch_id": branch_id, "clinic_id": clinic_id}, {"$set": updates})
    await log_audit(user, "branch.update", "branch", branch_id,
                    {"fields": sorted(updates.keys())})
    return await db.branches.find_one(
        {"branch_id": branch_id, "clinic_id": clinic_id}, {"_id": 0})


@api_router.delete("/branches/{branch_id}")
async def delete_branch(branch_id: str, user: dict = Depends(require_admin_or_doctor)):
    """Soft-delete (deactivate). History keeps its branch_id; patients are
    shared so nothing else moves."""
    clinic_id = _require_clinic(user)
    branch = await db.branches.find_one(
        {"branch_id": branch_id, "clinic_id": clinic_id}, {"_id": 0})
    if not branch:
        raise HTTPException(status_code=404, detail="Branch not found")
    if branch.get("is_default"):
        raise HTTPException(status_code=400,
                            detail="The default branch cannot be deleted; make another branch default first")
    await db.branches.update_one(
        {"branch_id": branch_id, "clinic_id": clinic_id},
        {"$set": {"is_active": False, "updated_at": _now_iso()}})
    await log_audit(user, "branch.deactivate", "branch", branch_id, {})
    return {"ok": True, "branch_id": branch_id, "is_active": False}

# --------------------------------------------------------------------------
# Follow-ups / recall
# --------------------------------------------------------------------------

FOLLOWUP_STATUSES = ("pending", "done", "no_show", "cancelled")


async def maybe_create_followup(user: dict, patient: dict, due_date,
                                reason: str = "", source: str = "manual",
                                source_id: Optional[str] = None,
                                doctor_id: Optional[str] = None,
                                branch_id: Optional[str] = None) -> Optional[dict]:
    """Create a pending follow-up unless one already exists for the same
    patient + due date. Never raises — a recall must not break saving a
    visit/prescription."""
    try:
        due = _parse_date(due_date)
        if not due or not patient or not user.get("clinic_id"):
            return None
        clinic_id = user["clinic_id"]
        existing = await db.followups.find_one({
            "clinic_id": clinic_id,
            "patient_id": patient["patient_id"],
            "due_date": due.isoformat(),
            "status": "pending",
        }, {"_id": 0})
        if existing:
            return existing
        doc = {
            "followup_id": f"fu_{uuid.uuid4().hex[:12]}",
            "clinic_id": clinic_id,
            "patient_id": patient["patient_id"],
            "patient_name": patient.get("name") or "",
            "patient_phone": patient.get("phone") or "",
            "doctor_id": doctor_id or user.get("user_id"),
            "doctor_name": user.get("name") or "",
            "branch_id": branch_id,
            "due_date": due.isoformat(),
            "reason": (reason or "").strip(),
            "notes": "",
            "status": "pending",
            "source": source,
            "source_id": source_id,
            "appointment_id": None,
            "last_reminded_at": None,
            "reminder_count": 0,
            "completed_at": None,
            "created_by": user.get("user_id"),
            "created_at": _now_iso(),
            "updated_at": _now_iso(),
        }
        await db.followups.insert_one(doc)
        doc.pop("_id", None)
        return doc
    except Exception as e:  # pragma: no cover - best effort
        logger.warning(f"follow-up auto-create failed: {e}")
        return None


class FollowUpCreate(BaseModel):
    patient_id: str
    due_date: str  # YYYY-MM-DD
    reason: Optional[str] = ""
    notes: Optional[str] = ""
    doctor_id: Optional[str] = None
    branch_id: Optional[str] = None


class FollowUpUpdate(BaseModel):
    due_date: Optional[str] = None
    reason: Optional[str] = None
    notes: Optional[str] = None
    doctor_id: Optional[str] = None
    branch_id: Optional[str] = None
    status: Optional[Literal["pending", "done", "no_show", "cancelled"]] = None


class FollowUpDone(BaseModel):
    notes: Optional[str] = ""


class FollowUpNoShow(BaseModel):
    rebook_date: Optional[str] = None  # YYYY-MM-DD; default today + 3 days
    reason: Optional[str] = None


class FollowUpWhatsApp(BaseModel):
    message: Optional[str] = None  # default recall text when omitted


def _followup_bucket(doc: dict, today: date) -> str:
    due = _parse_date(doc.get("due_date"))
    if not due:
        return "upcoming"
    if due < today:
        return "overdue"
    if due == today:
        return "due_today"
    return "upcoming"


@api_router.post("/followups")
async def create_followup(payload: FollowUpCreate, user: dict = Depends(get_current_user)):
    _require_roles(user, FRONT_DESK_ROLES + ("nurse",))
    clinic_id = _require_clinic(user)
    await require_write_access(clinic_id)
    patient = await db.patients.find_one(
        {"patient_id": payload.patient_id, "clinic_id": clinic_id}, {"_id": 0})
    if not patient:
        raise HTTPException(status_code=404, detail="Patient not found")
    due = _parse_date(payload.due_date)
    if not due:
        raise HTTPException(status_code=400, detail="due_date must be YYYY-MM-DD")
    branch_id = await resolve_branch_id(clinic_id, payload.branch_id)
    doc = await maybe_create_followup(
        user, patient, due, reason=payload.reason or "", source="manual",
        doctor_id=payload.doctor_id, branch_id=branch_id)
    if doc is None:
        raise HTTPException(status_code=500, detail="Could not create follow-up")
    if payload.notes:
        await db.followups.update_one(
            {"followup_id": doc["followup_id"], "clinic_id": clinic_id},
            {"$set": {"notes": payload.notes}})
        doc["notes"] = payload.notes
    return doc


@api_router.get("/followups/due")
async def followups_due(days: int = Query(7, ge=0, le=90),
                        branch_id: Optional[str] = None,
                        doctor_id: Optional[str] = None,
                        user: dict = Depends(get_current_user)):
    """Recall worklist: overdue + due today + upcoming (next `days` days)."""
    clinic_id = _require_clinic(user)
    today = _today()
    horizon = (today + timedelta(days=days)).isoformat()
    query = {"clinic_id": clinic_id, "status": "pending",
             "due_date": {"$lte": horizon}}
    if doctor_id:
        query["doctor_id"] = doctor_id
    query.update(await branch_filter_query(clinic_id, branch_id))
    items = await db.followups.find(query, {"_id": 0}).sort("due_date", 1).to_list(1000)
    grouped = {"overdue": [], "due_today": [], "upcoming": []}
    for item in items:
        item["bucket"] = _followup_bucket(item, today)
        due = _parse_date(item.get("due_date"))
        item["days_overdue"] = max((today - due).days, 0) if due else 0
        grouped[item["bucket"]].append(item)
    return {
        "today": today.isoformat(),
        "overdue": grouped["overdue"],
        "due_today": grouped["due_today"],
        "upcoming": grouped["upcoming"],
        "counts": {k: len(v) for k, v in grouped.items()},
    }


@api_router.get("/followups")
async def list_followups(status: Optional[str] = None,
                         patient_id: Optional[str] = None,
                         doctor_id: Optional[str] = None,
                         branch_id: Optional[str] = None,
                         due_from: Optional[str] = None,
                         due_to: Optional[str] = None,
                         limit: int = Query(200, ge=1, le=1000),
                         user: dict = Depends(get_current_user)):
    clinic_id = _require_clinic(user)
    query = {"clinic_id": clinic_id}
    if status:
        if status not in FOLLOWUP_STATUSES:
            raise HTTPException(status_code=400, detail=f"status must be one of {FOLLOWUP_STATUSES}")
        query["status"] = status
    if patient_id:
        query["patient_id"] = patient_id
    if doctor_id:
        query["doctor_id"] = doctor_id
    if due_from or due_to:
        rng = {}
        if due_from:
            rng["$gte"] = due_from[:10]
        if due_to:
            rng["$lte"] = due_to[:10]
        query["due_date"] = rng
    query.update(await branch_filter_query(clinic_id, branch_id))
    items = await db.followups.find(query, {"_id": 0}).sort("due_date", 1).to_list(limit)
    return {"items": items, "total": len(items)}


async def _get_followup(clinic_id: str, followup_id: str) -> dict:
    doc = await db.followups.find_one(
        {"followup_id": followup_id, "clinic_id": clinic_id}, {"_id": 0})
    if not doc:
        raise HTTPException(status_code=404, detail="Follow-up not found")
    return doc


@api_router.put("/followups/{followup_id}")
async def update_followup(followup_id: str, payload: FollowUpUpdate,
                          user: dict = Depends(get_current_user)):
    _require_roles(user, FRONT_DESK_ROLES + ("nurse",))
    clinic_id = _require_clinic(user)
    await _get_followup(clinic_id, followup_id)
    updates = {k: v for k, v in payload.model_dump().items() if v is not None}
    if "due_date" in updates:
        due = _parse_date(updates["due_date"])
        if not due:
            raise HTTPException(status_code=400, detail="due_date must be YYYY-MM-DD")
        updates["due_date"] = due.isoformat()
    if "branch_id" in updates:
        updates["branch_id"] = await resolve_branch_id(clinic_id, updates["branch_id"])
    if updates.get("status") == "done":
        updates["completed_at"] = _now_iso()
    if not updates:
        raise HTTPException(status_code=400, detail="No fields to update")
    updates["updated_at"] = _now_iso()
    await db.followups.update_one(
        {"followup_id": followup_id, "clinic_id": clinic_id}, {"$set": updates})
    return await _get_followup(clinic_id, followup_id)


@api_router.post("/followups/{followup_id}/done")
async def followup_done(followup_id: str, payload: FollowUpDone = FollowUpDone(),
                        user: dict = Depends(get_current_user)):
    _require_roles(user, FRONT_DESK_ROLES + ("nurse",))
    clinic_id = _require_clinic(user)
    await _get_followup(clinic_id, followup_id)
    updates = {"status": "done", "completed_at": _now_iso(), "updated_at": _now_iso()}
    if payload.notes:
        updates["notes"] = payload.notes
    await db.followups.update_one(
        {"followup_id": followup_id, "clinic_id": clinic_id}, {"$set": updates})
    return await _get_followup(clinic_id, followup_id)


@api_router.post("/followups/{followup_id}/no-show")
async def followup_no_show(followup_id: str, payload: FollowUpNoShow = FollowUpNoShow(),
                           user: dict = Depends(get_current_user)):
    """Mark no-show and immediately rebook a fresh pending follow-up
    (default +3 days) so the patient stays in the recall loop."""
    _require_roles(user, FRONT_DESK_ROLES + ("nurse",))
    clinic_id = _require_clinic(user)
    doc = await _get_followup(clinic_id, followup_id)
    await db.followups.update_one(
        {"followup_id": followup_id, "clinic_id": clinic_id},
        {"$set": {"status": "no_show", "updated_at": _now_iso()}})
    rebook_due = _parse_date(payload.rebook_date) or (_today() + timedelta(days=3))
    patient = await db.patients.find_one(
        {"patient_id": doc["patient_id"], "clinic_id": clinic_id}, {"_id": 0}) or {
        "patient_id": doc["patient_id"], "name": doc.get("patient_name"),
        "phone": doc.get("patient_phone")}
    rebooked = await maybe_create_followup(
        user, patient, rebook_due,
        reason=payload.reason or doc.get("reason") or "Follow-up (rebooked after no-show)",
        source="no_show_rebook", source_id=followup_id,
        doctor_id=doc.get("doctor_id"), branch_id=doc.get("branch_id"))
    return {"followup": await _get_followup(clinic_id, followup_id),
            "rebooked": rebooked}


@api_router.post("/followups/{followup_id}/whatsapp")
async def followup_whatsapp(followup_id: str, payload: FollowUpWhatsApp = FollowUpWhatsApp(),
                            user: dict = Depends(get_current_user)):
    """Send a WhatsApp recall via the existing WaSender infra (quota, opt-out,
    dedup and the whatsapp module switch are enforced inside send_text)."""
    _require_roles(user, FRONT_DESK_ROLES,
                   detail="Your role cannot send WhatsApp messages")
    clinic_id = _require_clinic(user)
    doc = await _get_followup(clinic_id, followup_id)
    phone = doc.get("patient_phone") or ""
    clinic = await db.clinics.find_one({"clinic_id": clinic_id}, {"_id": 0, "name": 1}) or {}
    clinic_name = clinic.get("name") or "our clinic"
    first_name = (doc.get("patient_name") or "").split(" ")[0]
    due = _parse_date(doc.get("due_date"))
    due_label = due.strftime("%d %b %Y") if due else doc.get("due_date")
    message = (payload.message or "").strip() or (
        f"Hi {first_name}, this is {clinic_name}. Your follow-up visit is due "
        f"on {due_label}. Please reply to book your appointment. Thank you!")
    digits = re.sub(r"\D+", "", phone)
    wa_link = f"https://wa.me/{digits}?text=" + re.sub(r" ", "%20", message) if digits else None
    from routes.whatsapp import send_text, _wasender_configured
    if not _wasender_configured():
        raise HTTPException(status_code=503, detail={
            "message": "WhatsApp auto-send is not configured; use the tap-to-send link.",
            "wa_link": wa_link})
    result = await send_text(
        clinic_id=clinic_id, patient_id=doc.get("patient_id"), phone=phone,
        text=message, msg_type="followup_recall", sent_by=user.get("user_id"))
    await db.followups.update_one(
        {"followup_id": followup_id, "clinic_id": clinic_id},
        {"$set": {"last_reminded_at": _now_iso(), "updated_at": _now_iso()},
         "$inc": {"reminder_count": 1}})
    await log_audit(user, "followup.whatsapp_recall", "followup", followup_id, {})
    return {"ok": True, "wa_link": wa_link, "result": result,
            "followup": await _get_followup(clinic_id, followup_id)}


@api_router.delete("/followups/{followup_id}")
async def delete_followup(followup_id: str, user: dict = Depends(require_admin_or_doctor)):
    clinic_id = _require_clinic(user)
    await _get_followup(clinic_id, followup_id)
    await db.followups.update_one(
        {"followup_id": followup_id, "clinic_id": clinic_id},
        {"$set": {"status": "cancelled", "updated_at": _now_iso()}})
    return {"ok": True, "followup_id": followup_id, "status": "cancelled"}

# --------------------------------------------------------------------------
# Treatment plans / packages / instalments / dues
# --------------------------------------------------------------------------

class InstalmentIn(BaseModel):
    label: Optional[str] = ""
    amount: float
    due_date: Optional[str] = None  # YYYY-MM-DD


class TreatmentPlanCreate(BaseModel):
    patient_id: str
    title: str
    category: Optional[str] = ""        # e.g. dental / derma / physio
    estimate_total: float
    discount: Optional[float] = 0
    sessions_total: Optional[int] = 0
    instalments: Optional[List[InstalmentIn]] = None
    advance_amount: Optional[float] = 0  # recorded as first payment if > 0
    advance_method: Optional[Literal["cash", "upi", "card", "bank_transfer", "other"]] = "cash"
    doctor_id: Optional[str] = None
    branch_id: Optional[str] = None
    start_date: Optional[str] = None
    expected_end_date: Optional[str] = None
    notes: Optional[str] = ""


class TreatmentPlanUpdate(BaseModel):
    title: Optional[str] = None
    category: Optional[str] = None
    estimate_total: Optional[float] = None
    discount: Optional[float] = None
    sessions_total: Optional[int] = None
    instalments: Optional[List[InstalmentIn]] = None
    expected_end_date: Optional[str] = None
    notes: Optional[str] = None
    status: Optional[Literal["active", "completed", "cancelled"]] = None


class PlanSessionIn(BaseModel):
    date: Optional[str] = None  # YYYY-MM-DD, default today
    notes: Optional[str] = ""


class PlanPaymentIn(BaseModel):
    amount: float
    method: Literal["cash", "upi", "card", "bank_transfer", "other"] = "cash"
    ref: Optional[str] = None
    paid_at: Optional[str] = None
    is_advance: bool = False


def _money(value) -> float:
    return round(float(value or 0), 2)


def _plan_recompute(plan: dict) -> dict:
    """Derive paid/balance/session + instalment status in place."""
    total = _money(max(_money(plan.get("estimate_total")) - _money(plan.get("discount")), 0))
    plan["total_amount"] = total
    payments = plan.get("payments") or []
    paid = _money(sum(_money(p.get("amount")) for p in payments))
    plan["paid_total"] = paid
    plan["advance_amount"] = _money(sum(
        _money(p.get("amount")) for p in payments if p.get("is_advance")))
    plan["balance"] = _money(max(total - paid, 0))
    plan["sessions_done"] = len(plan.get("sessions") or [])
    # Allocate payments FIFO across instalments (earliest due first) so each
    # instalment shows paid/partial/overdue without manual matching.
    instalments = sorted(plan.get("instalments") or [],
                         key=lambda i: (i.get("due_date") or "9999-12-31"))
    remaining = paid
    today = _today()
    for inst in instalments:
        amount = _money(inst.get("amount"))
        allocated = _money(min(amount, max(remaining, 0)))
        remaining = _money(remaining - allocated)
        inst["paid_amount"] = allocated
        inst["balance"] = _money(max(amount - allocated, 0))
        due = _parse_date(inst.get("due_date"))
        if inst["balance"] <= 0:
            inst["status"] = "paid"
        elif due and due < today:
            inst["status"] = "overdue"
        elif allocated > 0:
            inst["status"] = "partial"
        else:
            inst["status"] = "pending"
    plan["instalments"] = instalments
    if plan.get("status") not in ("cancelled",):
        sessions_total = int(plan.get("sessions_total") or 0)
        sessions_done = plan["sessions_done"]
        if plan["balance"] <= 0 and (sessions_total == 0 or sessions_done >= sessions_total) \
                and total > 0:
            plan["status"] = "completed"
        else:  # manual "completed" is respected even with a balance
            plan["status"] = plan.get("status") or "active"
    return plan


def _instalment_docs(items) -> list:
    docs = []
    for i, item in enumerate(items or []):
        data = item.model_dump() if hasattr(item, "model_dump") else dict(item)
        docs.append({
            "instalment_id": data.get("instalment_id") or f"ins_{uuid.uuid4().hex[:10]}",
            "label": data.get("label") or f"Instalment {i + 1}",
            "amount": _money(data.get("amount")),
            "due_date": (_parse_date(data.get("due_date")).isoformat()
                         if _parse_date(data.get("due_date")) else None),
            "paid_amount": 0,
            "balance": _money(data.get("amount")),
            "status": "pending",
        })
    return docs


async def _save_plan(plan: dict) -> dict:
    _plan_recompute(plan)
    plan["updated_at"] = _now_iso()
    await db.treatment_plans.update_one(
        {"plan_id": plan["plan_id"], "clinic_id": plan["clinic_id"]},
        {"$set": {k: v for k, v in plan.items() if k != "_id"}})
    return plan


async def _get_plan(clinic_id: str, plan_id: str) -> dict:
    plan = await db.treatment_plans.find_one(
        {"plan_id": plan_id, "clinic_id": clinic_id}, {"_id": 0})
    if not plan:
        raise HTTPException(status_code=404, detail="Treatment plan not found")
    return _plan_recompute(plan)


@api_router.post("/treatment-plans")
async def create_treatment_plan(payload: TreatmentPlanCreate,
                                user: dict = Depends(get_current_user)):
    _require_roles(user, FRONT_DESK_ROLES)
    clinic_id = _require_clinic(user)
    await require_write_access(clinic_id)
    patient = await db.patients.find_one(
        {"patient_id": payload.patient_id, "clinic_id": clinic_id}, {"_id": 0})
    if not patient:
        raise HTTPException(status_code=404, detail="Patient not found")
    if not (payload.title or "").strip():
        raise HTTPException(status_code=400, detail="Plan title is required")
    if payload.estimate_total is None or float(payload.estimate_total) < 0:
        raise HTTPException(status_code=400, detail="estimate_total must be >= 0")
    branch_id = await resolve_branch_id(clinic_id, payload.branch_id)
    payments = []
    if payload.advance_amount and float(payload.advance_amount) > 0:
        payments.append({
            "payment_id": f"pay_{uuid.uuid4().hex[:12]}",
            "amount": _money(payload.advance_amount),
            "method": payload.advance_method or "cash",
            "ref": None, "paid_at": _now_iso(), "is_advance": True,
            "recorded_by": user.get("user_id"),
        })
    plan = {
        "plan_id": f"tpl_{uuid.uuid4().hex[:12]}",
        "clinic_id": clinic_id,
        "patient_id": payload.patient_id,
        "patient_name": patient.get("name") or "",
        "patient_phone": patient.get("phone") or "",
        "doctor_id": payload.doctor_id or user.get("user_id"),
        "doctor_name": user.get("name") or "",
        "branch_id": branch_id,
        "title": payload.title.strip(),
        "category": payload.category or "",
        "estimate_total": _money(payload.estimate_total),
        "discount": _money(payload.discount),
        "sessions_total": int(payload.sessions_total or 0),
        "sessions_done": 0,
        "sessions": [],
        "instalments": _instalment_docs(payload.instalments),
        "payments": payments,
        "status": "active",
        "start_date": payload.start_date or _today().isoformat(),
        "expected_end_date": payload.expected_end_date,
        "notes": payload.notes or "",
        "created_by": user.get("user_id"),
        "created_at": _now_iso(),
        "updated_at": _now_iso(),
    }
    _plan_recompute(plan)
    await db.treatment_plans.insert_one(plan)
    plan.pop("_id", None)
    await log_audit(user, "treatment_plan.create", "treatment_plan", plan["plan_id"],
                    {"patient_id": payload.patient_id, "total": plan["total_amount"]})
    return plan


@api_router.get("/treatment-plans/dues-ageing")
async def dues_ageing(branch_id: Optional[str] = None,
                      user: dict = Depends(require_billing_access)):
    """Outstanding dues aged by oldest unpaid instalment (plans) and by
    invoice age (invoices). Buckets: current (not yet due / <=0 days),
    1_30, 31_60, 61_90, 90_plus days overdue."""
    clinic_id = _require_clinic(user)
    today = _today()
    bucket_names = ("current", "1_30", "31_60", "61_90", "90_plus")

    def bucket_for(days_overdue: int) -> str:
        if days_overdue <= 0:
            return "current"
        if days_overdue <= 30:
            return "1_30"
        if days_overdue <= 60:
            return "31_60"
        if days_overdue <= 90:
            return "61_90"
        return "90_plus"

    plan_query = {"clinic_id": clinic_id, "status": {"$ne": "cancelled"}}
    plan_query.update(await branch_filter_query(clinic_id, branch_id))
    plans = await db.treatment_plans.find(plan_query, {"_id": 0}).to_list(1000)
    plan_buckets = {b: {"amount": 0.0, "count": 0} for b in bucket_names}
    plan_items = []
    for plan in plans:
        _plan_recompute(plan)
        if plan["balance"] <= 0:
            continue
        overdue_dues = [_parse_date(i.get("due_date")) for i in plan["instalments"]
                        if i.get("balance", 0) > 0 and _parse_date(i.get("due_date"))]
        oldest = min(overdue_dues) if overdue_dues else _parse_date(plan.get("created_at"))
        days = (today - oldest).days if oldest else 0
        bucket = bucket_for(days)
        plan_buckets[bucket]["amount"] = _money(plan_buckets[bucket]["amount"] + plan["balance"])
        plan_buckets[bucket]["count"] += 1
        plan_items.append({
            "plan_id": plan["plan_id"], "patient_id": plan.get("patient_id"),
            "patient_name": plan.get("patient_name"),
            "patient_phone": plan.get("patient_phone"),
            "title": plan.get("title"), "balance": plan["balance"],
            "paid_total": plan["paid_total"], "total_amount": plan["total_amount"],
            "oldest_due_date": oldest.isoformat() if oldest else None,
            "days_overdue": max(days, 0), "bucket": bucket,
            "branch_id": plan.get("branch_id"),
        })
    plan_items.sort(key=lambda x: -x["days_overdue"])

    inv_query = {"clinic_id": clinic_id, "status": {"$nin": ["paid", "cancelled", "draft"]},
                 "balance_due": {"$gt": 0}}
    inv_query.update(await branch_filter_query(clinic_id, branch_id))
    invoices = await db.invoices.find(inv_query, {"_id": 0}).to_list(2000)
    inv_buckets = {b: {"amount": 0.0, "count": 0} for b in bucket_names}
    for inv in invoices:
        created = _parse_date(inv.get("created_at"))
        days = (today - created).days if created else 0
        bucket = bucket_for(days)
        inv_buckets[bucket]["amount"] = _money(
            inv_buckets[bucket]["amount"] + _money(inv.get("balance_due")))
        inv_buckets[bucket]["count"] += 1

    return {
        "today": today.isoformat(),
        "treatment_plans": {
            "buckets": plan_buckets,
            "total_balance": _money(sum(b["amount"] for b in plan_buckets.values())),
            "items": plan_items,
        },
        "invoices": {
            "buckets": inv_buckets,
            "total_balance": _money(sum(b["amount"] for b in inv_buckets.values())),
        },
        "total_balance": _money(
            sum(b["amount"] for b in plan_buckets.values())
            + sum(b["amount"] for b in inv_buckets.values())),
    }


@api_router.get("/treatment-plans")
async def list_treatment_plans(patient_id: Optional[str] = None,
                               status: Optional[str] = None,
                               branch_id: Optional[str] = None,
                               limit: int = Query(200, ge=1, le=1000),
                               user: dict = Depends(get_current_user)):
    clinic_id = _require_clinic(user)
    query = {"clinic_id": clinic_id}
    if patient_id:
        query["patient_id"] = patient_id
    if status:
        query["status"] = status
    query.update(await branch_filter_query(clinic_id, branch_id))
    items = await db.treatment_plans.find(query, {"_id": 0}) \
        .sort("created_at", -1).to_list(limit)
    for item in items:
        _plan_recompute(item)
    return {"items": items, "total": len(items)}


@api_router.get("/treatment-plans/{plan_id}")
async def get_treatment_plan(plan_id: str, user: dict = Depends(get_current_user)):
    return await _get_plan(_require_clinic(user), plan_id)


@api_router.put("/treatment-plans/{plan_id}")
async def update_treatment_plan(plan_id: str, payload: TreatmentPlanUpdate,
                                user: dict = Depends(get_current_user)):
    _require_roles(user, FRONT_DESK_ROLES + ("accountant",))
    clinic_id = _require_clinic(user)
    plan = await _get_plan(clinic_id, plan_id)
    updates = payload.model_dump(exclude_unset=True)
    if not updates:
        raise HTTPException(status_code=400, detail="No fields to update")
    for key, value in updates.items():
        if key == "instalments":
            plan["instalments"] = _instalment_docs(value)
        elif key in ("estimate_total", "discount"):
            plan[key] = _money(value)
        else:
            plan[key] = value
    return await _save_plan(plan)


@api_router.post("/treatment-plans/{plan_id}/sessions")
async def record_plan_session(plan_id: str, payload: PlanSessionIn = PlanSessionIn(),
                              user: dict = Depends(get_current_user)):
    _require_roles(user, FRONT_DESK_ROLES + ("nurse",))
    clinic_id = _require_clinic(user)
    plan = await _get_plan(clinic_id, plan_id)
    if plan.get("status") == "cancelled":
        raise HTTPException(status_code=400, detail="This plan is cancelled")
    sessions_total = int(plan.get("sessions_total") or 0)
    if sessions_total and len(plan.get("sessions") or []) >= sessions_total:
        raise HTTPException(status_code=400,
                            detail="All sessions in this plan are already recorded")
    session = {
        "session_id": f"ses_{uuid.uuid4().hex[:10]}",
        "session_number": len(plan.get("sessions") or []) + 1,
        "date": (_parse_date(payload.date).isoformat()
                 if _parse_date(payload.date) else _today().isoformat()),
        "notes": payload.notes or "",
        "done_by": user.get("user_id"),
        "done_by_name": user.get("name") or "",
        "created_at": _now_iso(),
    }
    plan.setdefault("sessions", []).append(session)
    saved = await _save_plan(plan)
    await log_audit(user, "treatment_plan.session", "treatment_plan", plan_id,
                    {"session_number": session["session_number"]})
    return saved


@api_router.post("/treatment-plans/{plan_id}/payments")
async def record_plan_payment(plan_id: str, payload: PlanPaymentIn,
                              user: dict = Depends(require_billing_access)):
    clinic_id = _require_clinic(user)
    plan = await _get_plan(clinic_id, plan_id)
    if plan.get("status") == "cancelled":
        raise HTTPException(status_code=400, detail="This plan is cancelled")
    if not payload.amount or float(payload.amount) <= 0:
        raise HTTPException(status_code=400, detail="amount must be > 0")
    payment = {
        "payment_id": f"pay_{uuid.uuid4().hex[:12]}",
        "amount": _money(payload.amount),
        "method": payload.method,
        "ref": payload.ref,
        "paid_at": payload.paid_at or _now_iso(),
        "is_advance": bool(payload.is_advance),
        "recorded_by": user.get("user_id"),
    }
    plan.setdefault("payments", []).append(payment)
    saved = await _save_plan(plan)
    await log_audit(user, "treatment_plan.payment", "treatment_plan", plan_id,
                    {"amount": payment["amount"], "method": payment["method"]})
    return saved


@api_router.delete("/treatment-plans/{plan_id}")
async def cancel_treatment_plan(plan_id: str,
                                user: dict = Depends(require_admin_or_doctor)):
    clinic_id = _require_clinic(user)
    plan = await _get_plan(clinic_id, plan_id)
    plan["status"] = "cancelled"
    await _save_plan(plan)
    return {"ok": True, "plan_id": plan_id, "status": "cancelled"}

# --------------------------------------------------------------------------
# Patient typeahead (registered before /patients/{patient_id} — see server.py
# import order: clinic_plus is imported before patients)
# --------------------------------------------------------------------------

@api_router.get("/patients/search")
@api_router.get("/patients/typeahead")
async def patient_typeahead(q: Optional[str] = None,
                            limit: int = Query(10, ge=1, le=50),
                            user: dict = Depends(get_current_user)):
    """Fast picker search by name / phone / UHID. Regex-escaped, tenant-scoped,
    no 200-patient cap. Empty q returns the most recently registered patients."""
    clinic_id = _require_clinic(user)
    query = {"clinic_id": clinic_id, "is_deleted": {"$ne": True}}
    term = (q or "").strip()
    if term:
        escaped = re.escape(term)
        clauses = [
            {"name": {"$regex": escaped, "$options": "i"}},
            {"phone": {"$regex": escaped, "$options": "i"}},
            {"uhid": {"$regex": escaped, "$options": "i"}},
        ]
        digits = re.sub(r"\D+", "", term)
        if len(digits) >= 3:
            clauses.append({"phone": {"$regex": re.escape(digits)}})
        clauses += aadhaar_search_clauses(term)
        query["$or"] = clauses
    projection = {"_id": 0, "patient_id": 1, "name": 1, "phone": 1, "age": 1,
                  "gender": 1, "uhid": 1, "allergies": 1, "problem_list": 1,
                  "blood_group": 1}
    items = await db.patients.find(query, projection) \
        .sort("name", 1).limit(limit).to_list(limit)
    return {"items": items, "total": len(items)}


# --------------------------------------------------------------------------
# EMR specialty templates (starter content; clinic-editable templates remain
# in routes/templates.py for documents)
# --------------------------------------------------------------------------

SPECIALTY_TEMPLATES = {
    "general": {
        "specialty": "general", "label": "General / Family Medicine",
        "complaints": ["Fever", "Cough / cold", "Body pain", "Headache",
                       "Abdominal pain", "Weakness / fatigue"],
        "history_prompts": ["Duration and onset", "Associated symptoms",
                            "Past medical history", "Current medication",
                            "Drug allergy", "Smoking / alcohol"],
        "examination": ["General condition", "Pallor / icterus / oedema",
                        "Chest auscultation", "Abdomen palpation", "Throat / ENT"],
        "diagnoses": [
            {"label": "Viral fever", "icd10": "B34.9"},
            {"label": "Upper respiratory tract infection", "icd10": "J06.9"},
            {"label": "Acute gastroenteritis", "icd10": "K52.9"},
            {"label": "Hypertension", "icd10": "I10"},
            {"label": "Type 2 diabetes mellitus", "icd10": "E11.9"},
            {"label": "Migraine", "icd10": "G43.9"},
        ],
        "investigations": ["CBC", "CRP", "Blood sugar (F/PP)", "HbA1c",
                           "Lipid profile", "Urine routine", "ECG"],
        "advice": ["Take medicines as prescribed", "Drink plenty of fluids",
                   "Review if fever persists beyond 3 days"],
        "follow_up_days": 7,
    },
    "dental": {
        "specialty": "dental", "label": "Dental",
        "complaints": ["Tooth pain", "Sensitivity to hot/cold", "Bleeding gums",
                       "Swelling", "Broken tooth", "Bad breath"],
        "history_prompts": ["Tooth number / quadrant", "Pain: spontaneous or on biting",
                            "Night pain", "Previous RCT / extraction",
                            "Diabetes / bleeding disorder", "Drug allergy"],
        "examination": ["Caries / cavity", "Tenderness on percussion",
                        "Gum condition / calculus", "Mobility grade",
                        "Periapical swelling / sinus", "Occlusion"],
        "diagnoses": [
            {"label": "Dental caries", "icd10": "K02.9"},
            {"label": "Irreversible pulpitis", "icd10": "K04.01"},
            {"label": "Periapical abscess", "icd10": "K04.7"},
            {"label": "Gingivitis", "icd10": "K05.1"},
            {"label": "Periodontitis", "icd10": "K05.3"},
            {"label": "Impacted tooth", "icd10": "K01.1"},
        ],
        "investigations": ["IOPA X-ray", "OPG", "CBCT", "Blood sugar (R)"],
        "advice": ["Warm saline gargle 3 times daily", "Avoid chewing on the treated side",
                   "Brush twice daily, floss once"],
        "procedures": ["Scaling & polishing", "Composite filling", "Root canal treatment",
                       "Crown (PFM / zirconia)", "Extraction", "Implant",
                       "Braces / aligners", "Teeth whitening"],
        "follow_up_days": 7,
    },
    "derma": {
        "specialty": "derma", "label": "Dermatology / Aesthetic",
        "complaints": ["Acne", "Pigmentation / melasma", "Hair fall",
                       "Itching / rash", "Dandruff", "Mole / wart"],
        "history_prompts": ["Duration and spread", "Triggers (sun, cosmetics, food)",
                            "Previous creams / steroids used", "Atopy / asthma",
                            "Pregnancy / lactation", "Drug allergy"],
        "examination": ["Lesion type and distribution", "Fitzpatrick skin type",
                        "Scarring / PIH", "Scalp and hair density",
                        "Nails", "Photo taken (consent)"],
        "diagnoses": [
            {"label": "Acne vulgaris", "icd10": "L70.0"},
            {"label": "Melasma", "icd10": "L81.1"},
            {"label": "Androgenetic alopecia", "icd10": "L64.9"},
            {"label": "Eczema / dermatitis", "icd10": "L30.9"},
            {"label": "Tinea corporis", "icd10": "B35.4"},
            {"label": "Psoriasis", "icd10": "L40.9"},
        ],
        "investigations": ["KOH mount", "Wood's lamp", "Dermoscopy",
                           "Vitamin D / B12", "Ferritin", "TSH"],
        "advice": ["Sunscreen SPF 50 every morning, reapply outdoors",
                   "Avoid home remedies / steroid creams",
                   "Results take 6-8 weeks; complete the course"],
        "procedures": ["Chemical peel", "HydraFacial", "PRP hair / face",
                       "Laser hair reduction", "MNRF", "Botox / fillers",
                       "Skin booster"],
        "follow_up_days": 28,
    },
    "physio": {
        "specialty": "physio", "label": "Physiotherapy",
        "complaints": ["Back pain", "Neck pain", "Knee pain", "Shoulder stiffness",
                       "Post-fracture stiffness", "Sports injury"],
        "history_prompts": ["Onset and mechanism", "Pain score (0-10) and radiation",
                            "Aggravating / relieving factors", "Previous imaging / surgery",
                            "Red flags: numbness, weakness, bladder changes"],
        "examination": ["Posture and gait", "Range of motion (degrees)",
                        "Muscle strength (MRC grade)", "Special tests",
                        "Tenderness / spasm", "Neurological screen"],
        "diagnoses": [
            {"label": "Low back pain", "icd10": "M54.5"},
            {"label": "Cervical spondylosis", "icd10": "M47.8"},
            {"label": "Frozen shoulder", "icd10": "M75.0"},
            {"label": "Knee osteoarthritis", "icd10": "M17.9"},
            {"label": "Sciatica", "icd10": "M54.3"},
            {"label": "Tennis elbow", "icd10": "M77.1"},
        ],
        "investigations": ["X-ray (region)", "MRI (region)", "Vitamin D", "Uric acid"],
        "advice": ["Home exercise programme as taught", "Ice 15 min after sessions if sore",
                   "Avoid heavy lifting / prolonged sitting"],
        "procedures": ["IFT / TENS", "Ultrasound therapy", "Manual therapy",
                       "Dry needling", "Exercise therapy", "Traction",
                       "Kinesio taping"],
        "follow_up_days": 7,
    },
    "gynae": {
        "specialty": "gynae", "label": "Gynaecology / Obstetrics",
        "complaints": ["Irregular periods", "White discharge", "Lower abdominal pain",
                       "Missed period", "Infertility", "Antenatal check-up"],
        "history_prompts": ["LMP and cycle pattern", "Obstetric history (G/P/L/A)",
                            "Contraception", "Past surgery / PCOS / thyroid",
                            "Sexual history where relevant", "Drug allergy"],
        "examination": ["BMI and BP", "Abdominal examination",
                        "Per-speculum examination", "Per-vaginal examination",
                        "Breast examination", "Fundal height / FHS (antenatal)"],
        "diagnoses": [
            {"label": "Polycystic ovarian syndrome", "icd10": "E28.2"},
            {"label": "Dysmenorrhoea", "icd10": "N94.6"},
            {"label": "Vaginal candidiasis", "icd10": "B37.3"},
            {"label": "Uterine fibroid", "icd10": "D25.9"},
            {"label": "Normal pregnancy supervision", "icd10": "Z34.9"},
            {"label": "Anaemia in pregnancy", "icd10": "O99.0"},
        ],
        "investigations": ["Urine pregnancy test", "USG pelvis / obstetric",
                           "CBC", "TSH", "Blood group", "Pap smear", "AMH"],
        "advice": ["Take iron/folic acid as prescribed", "Report bleeding or severe pain immediately",
                   "Next scan / visit on the date given"],
        "follow_up_days": 28,
    },
    "paeds": {
        "specialty": "paeds", "label": "Paediatrics",
        "complaints": ["Fever", "Cough / cold", "Loose stools / vomiting",
                       "Not feeding well", "Rash", "Vaccination due"],
        "history_prompts": ["Age and weight", "Birth history", "Immunisation status",
                            "Feeding history", "Developmental milestones",
                            "Sick contacts / daycare"],
        "examination": ["Weight / height / head circumference", "Hydration",
                        "Chest auscultation", "Ear / throat", "Abdomen",
                        "Developmental screen"],
        "diagnoses": [
            {"label": "Viral fever", "icd10": "B34.9"},
            {"label": "Acute gastroenteritis", "icd10": "K52.9"},
            {"label": "Bronchiolitis", "icd10": "J21.9"},
            {"label": "Otitis media", "icd10": "H66.9"},
            {"label": "Hand, foot and mouth disease", "icd10": "B08.4"},
            {"label": "Iron deficiency anaemia", "icd10": "D50.9"},
        ],
        "investigations": ["CBC", "CRP", "Urine routine", "Stool routine",
                           "Dengue NS1 (if indicated)"],
        "advice": ["Paracetamol dose by weight as prescribed; do not exceed 4 doses/day",
                   "ORS after every loose stool", "Review if not feeding / drowsy / breathing fast"],
        "follow_up_days": 3,
    },
}


@api_router.get("/emr/templates")
async def list_specialty_templates(specialty: Optional[str] = None,
                                   user: dict = Depends(get_current_user)):
    if specialty:
        key = specialty.strip().lower()
        if key not in SPECIALTY_TEMPLATES:
            raise HTTPException(status_code=404, detail="Unknown specialty template")
        return SPECIALTY_TEMPLATES[key]
    return {"items": list(SPECIALTY_TEMPLATES.values())}


@api_router.get("/emr/templates/{specialty}")
async def get_specialty_template(specialty: str, user: dict = Depends(get_current_user)):
    key = specialty.strip().lower()
    if key not in SPECIALTY_TEMPLATES:
        raise HTTPException(status_code=404, detail="Unknown specialty template")
    return SPECIALTY_TEMPLATES[key]


# --------------------------------------------------------------------------
# Doctor profile (reg no / specialty / signature for medico-legal Rx)
# --------------------------------------------------------------------------

class DoctorProfileUpdate(BaseModel):
    name: Optional[str] = None
    specialty: Optional[str] = None
    reg_no: Optional[str] = None            # medical council registration no.
    qualifications: Optional[str] = None    # e.g. "MBBS, MD (Dermatology)"
    signature: Optional[str] = None         # typed signature / image file id


@api_router.put("/doctor/profile")
async def update_doctor_profile(payload: DoctorProfileUpdate,
                                user: dict = Depends(get_current_user)):
    """Self-service profile update for the signed-in doctor/admin. The same
    fields can be set for any member via PUT /team/members/{id}."""
    _require_roles(user, CLINICAL_ROLES)
    updates = {k: v for k, v in payload.model_dump().items() if v is not None}
    if not updates:
        raise HTTPException(status_code=400, detail="No fields to update")
    await db.users.update_one({"user_id": user["user_id"]}, {"$set": updates})
    member = await db.users.find_one(
        {"user_id": user["user_id"]}, {"_id": 0, "password_hash": 0})
    await log_audit(user, "doctor.profile_update", "user", user["user_id"],
                    {"fields": sorted(updates.keys())})
    return member


# --------------------------------------------------------------------------
# Patient problem list + doctor one-screen context
# --------------------------------------------------------------------------

class ProblemListUpdate(BaseModel):
    problem_list: List[str]


@api_router.put("/patients/{patient_id}/problem-list")
async def update_problem_list(patient_id: str, payload: ProblemListUpdate,
                              user: dict = Depends(get_current_user)):
    _require_roles(user, CLINICAL_ROLES + ("nurse",))
    clinic_id = _require_clinic(user)
    problems = [p.strip() for p in payload.problem_list if p and p.strip()][:50]
    res = await db.patients.update_one(
        {"patient_id": patient_id, "clinic_id": clinic_id},
        {"$set": {"problem_list": problems}})
    if res.matched_count == 0:
        raise HTTPException(status_code=404, detail="Patient not found")
    return {"patient_id": patient_id, "problem_list": problems}


@api_router.get("/patients/{patient_id}/doctor-context")
@api_router.get("/doctor/context/{patient_id}")
async def doctor_context(patient_id: str, user: dict = Depends(get_current_user)):
    """Everything the doctor one-screen needs in one call: demographics,
    allergy, problem list, last vitals, last visit, last Rx (+ repeat data),
    dues and upcoming follow-ups."""
    clinic_id = _require_clinic(user)
    patient = await db.patients.find_one(
        {"patient_id": patient_id, "clinic_id": clinic_id}, {"_id": 0})
    if not patient:
        raise HTTPException(status_code=404, detail="Patient not found")
    # Never leak identity documents into the consult screen payload.
    for field in ("aadhar_number", "aadhar_last4", "aadhar_hash", "aadhar_enc"):
        patient.pop(field, None)

    last_visit = await db.visits.find_one(
        {"patient_id": patient_id, "clinic_id": clinic_id}, {"_id": 0},
        sort=[("created_at", -1)])
    last_rx = await db.prescriptions.find_one(
        {"patient_id": patient_id, "clinic_id": clinic_id}, {"_id": 0},
        sort=[("created_at", -1)])
    visit_count = await db.visits.count_documents(
        {"patient_id": patient_id, "clinic_id": clinic_id})
    rx_count = await db.prescriptions.count_documents(
        {"patient_id": patient_id, "clinic_id": clinic_id})

    unpaid = await db.invoices.find(
        {"patient_id": patient_id, "clinic_id": clinic_id,
         "status": {"$nin": ["paid", "cancelled", "draft"]},
         "balance_due": {"$gt": 0}},
        {"_id": 0, "invoice_id": 1, "total": 1, "amount": 1, "paid_amount": 1,
         "balance_due": 1, "status": 1, "created_at": 1, "branch_id": 1},
    ).sort("created_at", 1).to_list(100)
    invoice_balance = _money(sum(_money(i.get("balance_due")) for i in unpaid))

    plans = await db.treatment_plans.find(
        {"patient_id": patient_id, "clinic_id": clinic_id,
         "status": {"$ne": "cancelled"}}, {"_id": 0}).to_list(100)
    active_plans = []
    plan_balance = 0.0
    for plan in plans:
        _plan_recompute(plan)
        if plan["balance"] > 0 or plan.get("status") == "active":
            active_plans.append(plan)
            plan_balance = _money(plan_balance + plan["balance"])

    upcoming = await db.followups.find(
        {"patient_id": patient_id, "clinic_id": clinic_id, "status": "pending"},
        {"_id": 0}).sort("due_date", 1).to_list(20)

    last_vitals = None
    for source in (last_visit, last_rx):
        if source and source.get("vitals"):
            last_vitals = source["vitals"]
            break

    repeat_rx = None
    if last_rx:
        repeat_rx = {
            "prescription_id": last_rx.get("prescription_id"),
            "date": last_rx.get("date"),
            "diagnosis": last_rx.get("diagnosis") or "",
            "icd10_code": last_rx.get("icd10_code"),
            "medicines": last_rx.get("medicines") or [],
            "notes": last_rx.get("notes") or "",
            "advice": last_rx.get("advice") or "",
            "investigations": last_rx.get("investigations") or [],
        }

    return {
        "patient": patient,
        "age": patient.get("age"),
        "gender": patient.get("gender"),
        "allergies": patient.get("allergies") or "",
        "problem_list": patient.get("problem_list") or [],
        "last_vitals": last_vitals,
        "last_visit": last_visit,
        "last_prescription": last_rx,
        "repeat_rx": repeat_rx,
        "visit_count": visit_count,
        "prescription_count": rx_count,
        "dues": {
            "invoice_balance": invoice_balance,
            "treatment_plan_balance": plan_balance,
            "total_balance": _money(invoice_balance + plan_balance),
            "unpaid_invoices": unpaid,
        },
        "active_treatment_plans": active_plans,
        "upcoming_followups": upcoming,
    }
