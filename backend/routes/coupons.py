"""Coupon codes for HeDesk subscription checkout.

Server-side only amounts: the frontend previews via /coupons/validate, but
order creation re-validates and computes the payable amount itself.

Lifecycle: reserved (30 min, at order creation) -> redeemed (on payment
activation, exactly once) or released (payment failed / reservation
expired). A refund marks the redemption refunded but never frees the slot.

Slot safety: the coupon's held_count is incremented with a conditional
atomic update (held < max_redemptions), and a per-clinic slot document
with a unique _id prevents the same clinic holding two reservations.
"""
from core import *  # noqa: F403
from routes.platform_admin import padmin_router, get_platform_admin, log_admin_action

from datetime import datetime, timezone, timedelta
from fastapi import HTTPException, Depends, Request
from typing import Optional, List, Literal
from pydantic import BaseModel, Field
import re
import uuid
from pymongo.errors import DuplicateKeyError

GENERIC_ERROR = "This code is not valid for this plan"
RESERVATION_MINUTES = 30
ANNUAL_PLAN_IDS = ["basic_annual", "pro_annual", "hospital_annual"]


# ----------------------- Pure helpers (unit-tested) -----------------------
def normalize_code(code: Optional[str]) -> str:
    return re.sub(r"\s+", "", (code or "")).upper()


def compute_discount(coupon: dict, list_amount: float) -> dict:
    """Discount/payable for a percent|flat coupon. Payable never below ₹1."""
    list_amount = round(float(list_amount), 2)
    ctype = coupon.get("type")
    value = float(coupon.get("value") or 0)
    if ctype == "percent":
        discount = list_amount * min(max(value, 0), 100) / 100.0
    elif ctype == "flat":
        discount = max(value, 0)
    else:
        discount = 0.0
    cap = coupon.get("max_discount")
    if cap:
        discount = min(discount, float(cap))
    discount = round(min(discount, max(list_amount - 1.0, 0.0)), 2)
    payable = round(list_amount - discount, 2)
    return {"list_amount": list_amount, "discount": discount, "payable": payable}


def _parse_dt(value):
    if value is None:
        return None
    dt = datetime.fromisoformat(value) if isinstance(value, str) else value
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


def coupon_eligibility_error(coupon, plan_id, now=None, clinic_held=0,
                             total_held=0, has_paid_before=False):
    """Return a reason string if the coupon cannot be used, else None.

    Callers must surface only GENERIC_ERROR to clinics (no oracle for
    guessing which check failed); the reason is for logs/tests.
    """
    now = now or datetime.now(timezone.utc)
    if not coupon:
        return "not_found"
    if not coupon.get("active", True):
        return "inactive"
    starts = _parse_dt(coupon.get("starts_at"))
    if starts and now < starts:
        return "not_started"
    expires = _parse_dt(coupon.get("expires_at"))
    if expires and now > expires:
        return "expired"
    plan_ids = coupon.get("plan_ids") or []
    if plan_ids and plan_id not in plan_ids:
        return "wrong_plan"
    if coupon.get("first_payment_only") and has_paid_before:
        return "not_first_payment"
    max_total = coupon.get("max_redemptions")
    if max_total and total_held >= int(max_total):
        return "exhausted"
    max_per_clinic = int(coupon.get("max_per_clinic") or 1)
    if clinic_held >= max_per_clinic:
        return "per_clinic_limit"
    return None


def newyear20_seed() -> dict:
    """Launch coupon: 20% off annual plans, first 10 clinics, till 7 Jan 2027 IST."""
    return {
        "code": "NEWYEAR20",
        "description": "New Year 2027 launch: 20% off annual plans, first 10 clinics",
        "source": "newyear2027",
        "type": "percent",
        "value": 20,
        "plan_ids": list(ANNUAL_PLAN_IDS),
        "first_payment_only": True,
        "starts_at": "2026-12-31T00:00:00+05:30",
        "expires_at": "2027-01-07T23:59:59+05:30",
        "max_redemptions": 10,
        "max_per_clinic": 1,
        "max_discount": None,
        "active": True,
        "held_count": 0,
        "created_by": "seed",
        "created_at": datetime.now(timezone.utc).isoformat(),
    }


# ----------------------- DB helpers -----------------------
async def ensure_seed_coupon():
    """Insert NEWYEAR20 once; never reactivates a coupon admin disabled."""
    try:
        await db.coupons.update_one(
            {"code": "NEWYEAR20"},
            {"$setOnInsert": newyear20_seed()},
            upsert=True,
        )
    except DuplicateKeyError:
        pass


async def _release_redemption(redemption: dict, status: str = "released"):
    """Flip a reserved redemption to released/expired exactly once and
    free its total + per-clinic slots. Returns True if this call freed it."""
    moved = await db.coupon_redemptions.update_one(
        {"redemption_id": redemption["redemption_id"], "status": "reserved"},
        {"$set": {"status": status,
                  "updated_at": datetime.now(timezone.utc).isoformat()}},
    )
    if not moved.modified_count:
        return False
    await db.coupons.update_one(
        {"code": redemption["coupon_code"], "held_count": {"$gt": 0}},
        {"$inc": {"held_count": -1}},
    )
    await db.coupon_slots.delete_one({"_id": redemption.get("slot_id")})
    return True


async def sweep_expired_reservations(code: Optional[str] = None):
    now = datetime.now(timezone.utc).isoformat()
    query = {"status": "reserved", "reservation_expires_at": {"$lt": now}}
    if code:
        query["coupon_code"] = code
    stale = await db.coupon_redemptions.find(query, {"_id": 0}).to_list(100)
    for redemption in stale:
        await _release_redemption(redemption, status="expired")


async def _clinic_held_count(code: str, clinic_id: str) -> int:
    return await db.coupon_redemptions.count_documents({
        "coupon_code": code, "clinic_id": clinic_id,
        "status": {"$in": ["reserved", "redeemed", "refunded"]},
    })


async def _has_paid_before(clinic_id: str) -> bool:
    return bool(await db.payment_transactions.count_documents({
        "clinic_id": clinic_id, "payment_status": "paid",
        "provider": {"$in": ["razorpay", "stripe", None]},
        "plan_id": {"$exists": True},
    }))


async def validate_coupon(code: str, plan_id: str, clinic_id: str) -> dict:
    """Preview validation. Raises 400 with the generic error on any failure."""
    code = normalize_code(code)
    plan = PLANS.get(plan_id)
    if not code or not plan:
        raise HTTPException(status_code=400, detail=GENERIC_ERROR)
    await ensure_seed_coupon()
    await sweep_expired_reservations(code)
    coupon = await db.coupons.find_one({"code": code}, {"_id": 0})
    clinic_held = await _clinic_held_count(code, clinic_id) if coupon else 0
    has_paid = await _has_paid_before(clinic_id) if coupon else False
    reason = coupon_eligibility_error(
        coupon, plan_id, clinic_held=clinic_held,
        total_held=int((coupon or {}).get("held_count") or 0),
        has_paid_before=has_paid)
    if reason:
        logger.info(f"Coupon {code} rejected for clinic {clinic_id} plan {plan_id}: {reason}")
        raise HTTPException(status_code=400, detail=GENERIC_ERROR)
    amounts = compute_discount(coupon, plan["amount"])
    return {
        "code": code,
        "type": coupon.get("type"),
        "value": coupon.get("value"),
        "plan_id": plan_id,
        **amounts,
        "plan_ids": coupon.get("plan_ids") or [],
        "trial_days": int(coupon.get("value") or 0) if coupon.get("type") == "trial_days" else 0,
        "expires_at": coupon.get("expires_at"),
    }


async def reserve_coupon(code: str, plan_id: str, user: dict) -> dict:
    """Validate + atomically hold a slot for checkout. Returns preview +
    redemption_id. Caller must release_coupon_reservation on order failure
    and attach_coupon_order once the gateway order exists."""
    preview = await validate_coupon(code, plan_id, user["clinic_id"])
    if preview["type"] == "trial_days":
        raise HTTPException(status_code=400, detail=GENERIC_ERROR)
    code = preview["code"]
    coupon = await db.coupons.find_one({"code": code}, {"_id": 0})
    max_total = coupon.get("max_redemptions")
    # Atomic total-slot claim: only increments while under the cap.
    query = {"code": code, "active": True}
    if max_total:
        query["$expr"] = {"$lt": [{"$ifNull": ["$held_count", 0]}, int(max_total)]}
    claimed = await db.coupons.find_one_and_update(
        query, {"$inc": {"held_count": 1}})
    if not claimed:
        raise HTTPException(status_code=400, detail=GENERIC_ERROR)
    # Per-clinic slot claim via unique _id.
    max_per_clinic = int(coupon.get("max_per_clinic") or 1)
    slot_id = None
    for i in range(max_per_clinic):
        candidate = f"{code}:{user['clinic_id']}:{i}"
        try:
            await db.coupon_slots.insert_one({
                "_id": candidate, "coupon_code": code,
                "clinic_id": user["clinic_id"],
                "created_at": datetime.now(timezone.utc).isoformat(),
            })
            slot_id = candidate
            break
        except DuplicateKeyError:
            continue
    if not slot_id:
        await db.coupons.update_one(
            {"code": code, "held_count": {"$gt": 0}}, {"$inc": {"held_count": -1}})
        raise HTTPException(status_code=400, detail=GENERIC_ERROR)
    now = datetime.now(timezone.utc)
    redemption = {
        "redemption_id": f"cr_{uuid.uuid4().hex[:16]}",
        "coupon_code": code,
        "clinic_id": user["clinic_id"],
        "user_id": user["user_id"],
        "plan_id": plan_id,
        "list_amount": preview["list_amount"],
        "discount": preview["discount"],
        "payable": preview["payable"],
        "order_id": None,
        "slot_id": slot_id,
        "status": "reserved",
        "reservation_expires_at": (now + timedelta(minutes=RESERVATION_MINUTES)).isoformat(),
        "created_at": now.isoformat(),
        "updated_at": now.isoformat(),
    }
    try:
        await db.coupon_redemptions.insert_one(dict(redemption))
    except Exception:
        await db.coupon_slots.delete_one({"_id": slot_id})
        await db.coupons.update_one(
            {"code": code, "held_count": {"$gt": 0}}, {"$inc": {"held_count": -1}})
        raise
    return {**preview, "redemption_id": redemption["redemption_id"]}


async def attach_coupon_order(redemption_id: str, order_id: str):
    await db.coupon_redemptions.update_one(
        {"redemption_id": redemption_id, "status": "reserved"},
        {"$set": {"order_id": order_id,
                  "updated_at": datetime.now(timezone.utc).isoformat()}},
    )


async def release_coupon_reservation(redemption_id: Optional[str] = None,
                                     order_id: Optional[str] = None):
    query = {"status": "reserved"}
    if redemption_id:
        query["redemption_id"] = redemption_id
    elif order_id:
        query["order_id"] = order_id
    else:
        return
    redemption = await db.coupon_redemptions.find_one(query, {"_id": 0})
    if redemption:
        await _release_redemption(redemption)


async def redeem_coupon_for_order(order_id: str):
    """Mark the order's reserved coupon redeemed exactly once. The slot
    stays held (consumed) — duplicate verify/webhook calls are no-ops."""
    await db.coupon_redemptions.update_one(
        {"order_id": order_id, "status": "reserved"},
        {"$set": {"status": "redeemed",
                  "redeemed_at": datetime.now(timezone.utc).isoformat(),
                  "updated_at": datetime.now(timezone.utc).isoformat()}},
    )


async def mark_coupon_refunded(order_id: str):
    """Refund keeps the slot consumed; only the report status changes."""
    await db.coupon_redemptions.update_one(
        {"order_id": order_id, "status": "redeemed"},
        {"$set": {"status": "refunded",
                  "updated_at": datetime.now(timezone.utc).isoformat()}},
    )


# ----------------------- Clinic endpoints -----------------------
class CouponValidateRequest(BaseModel):
    code: str
    plan_id: Literal["basic", "pro", "basic_annual", "pro_annual",
                     "hospital", "hospital_annual"]


@api_router.post("/coupons/validate")
async def coupons_validate(payload: CouponValidateRequest,
                           user: dict = Depends(require_admin_or_doctor)):
    return await validate_coupon(payload.code, payload.plan_id, user["clinic_id"])


class CouponApplyTrialRequest(BaseModel):
    code: str


@api_router.post("/coupons/apply-trial")
async def coupons_apply_trial(payload: CouponApplyTrialRequest,
                               user: dict = Depends(require_admin_or_doctor)):
    """Redeem a trial_days coupon: extend the clinic trial, no payment."""
    code = normalize_code(payload.code)
    await ensure_seed_coupon()
    await sweep_expired_reservations(code)
    coupon = await db.coupons.find_one({"code": code}, {"_id": 0})
    clinic = await db.clinics.find_one({"clinic_id": user["clinic_id"]}, {"_id": 0})
    if not clinic or clinic.get("plan") in ("basic", "pro", "hospital"):
        raise HTTPException(status_code=400, detail=GENERIC_ERROR)
    # Trial coupons are plan-agnostic: validate against any annual plan id
    # only for window/limits, then require the trial type explicitly.
    reason = coupon_eligibility_error(
        coupon, (coupon or {}).get("plan_ids", [None])[0] if coupon and coupon.get("plan_ids") else "pro_annual",
        clinic_held=await _clinic_held_count(code, user["clinic_id"]) if coupon else 0,
        total_held=int((coupon or {}).get("held_count") or 0),
        has_paid_before=await _has_paid_before(user["clinic_id"]) if coupon else False)
    if reason or not coupon or coupon.get("type") != "trial_days":
        raise HTTPException(status_code=400, detail=GENERIC_ERROR)
    # Hold the slot permanently (redeemed immediately).
    reservation = await _hold_slot(coupon, user, plan_id=None,
                                   list_amount=0, discount=0, payable=0)
    days = int(coupon.get("value") or 0)
    now = datetime.now(timezone.utc)
    current = _parse_dt(clinic.get("trial_expires_at"))
    base = current if current and current > now else now
    new_expiry = base + timedelta(days=days)
    await db.clinics.update_one(
        {"clinic_id": user["clinic_id"]},
        {"$set": {"plan": "trial", "trial_expires_at": new_expiry.isoformat()}},
    )
    await db.coupon_redemptions.update_one(
        {"redemption_id": reservation["redemption_id"]},
        {"$set": {"status": "redeemed", "redeemed_at": now.isoformat(),
                  "updated_at": now.isoformat()}},
    )
    invalidate_entitlements(user["clinic_id"])
    return {"ok": True, "code": code, "trial_days_added": days,
            "trial_expires_at": new_expiry.isoformat()}


async def _hold_slot(coupon: dict, user: dict, plan_id, list_amount,
                     discount, payable) -> dict:
    """Atomic total + per-clinic slot claim shared by trial redemption."""
    code = coupon["code"]
    max_total = coupon.get("max_redemptions")
    query = {"code": code, "active": True}
    if max_total:
        query["$expr"] = {"$lt": [{"$ifNull": ["$held_count", 0]}, int(max_total)]}
    if not await db.coupons.find_one_and_update(query, {"$inc": {"held_count": 1}}):
        raise HTTPException(status_code=400, detail=GENERIC_ERROR)
    slot_id = None
    for i in range(int(coupon.get("max_per_clinic") or 1)):
        candidate = f"{code}:{user['clinic_id']}:{i}"
        try:
            await db.coupon_slots.insert_one({
                "_id": candidate, "coupon_code": code,
                "clinic_id": user["clinic_id"],
                "created_at": datetime.now(timezone.utc).isoformat()})
            slot_id = candidate
            break
        except DuplicateKeyError:
            continue
    if not slot_id:
        await db.coupons.update_one(
            {"code": code, "held_count": {"$gt": 0}}, {"$inc": {"held_count": -1}})
        raise HTTPException(status_code=400, detail=GENERIC_ERROR)
    now = datetime.now(timezone.utc)
    redemption = {
        "redemption_id": f"cr_{uuid.uuid4().hex[:16]}",
        "coupon_code": code, "clinic_id": user["clinic_id"],
        "user_id": user["user_id"], "plan_id": plan_id,
        "list_amount": list_amount, "discount": discount, "payable": payable,
        "order_id": None, "slot_id": slot_id, "status": "reserved",
        "reservation_expires_at": (now + timedelta(minutes=RESERVATION_MINUTES)).isoformat(),
        "created_at": now.isoformat(), "updated_at": now.isoformat(),
    }
    await db.coupon_redemptions.insert_one(dict(redemption))
    return redemption


# ----------------------- Platform admin endpoints -----------------------
class CouponCreateRequest(BaseModel):
    code: str
    type: Literal["percent", "flat", "trial_days"] = "percent"
    value: float = Field(gt=0)
    description: Optional[str] = ""
    source: Optional[str] = ""
    plan_ids: List[str] = []
    first_payment_only: bool = False
    starts_at: Optional[str] = None
    expires_at: Optional[str] = None
    max_redemptions: Optional[int] = Field(default=None, ge=1)
    max_per_clinic: int = Field(default=1, ge=1, le=20)
    max_discount: Optional[float] = Field(default=None, gt=0)
    active: bool = True


def _validate_coupon_payload(payload: CouponCreateRequest) -> str:
    code = normalize_code(payload.code)
    if not re.fullmatch(r"[A-Z0-9][A-Z0-9_-]{2,39}", code):
        raise HTTPException(status_code=400,
                            detail="Code must be 3-40 letters/numbers/-/_")
    if payload.type == "percent" and payload.value > 90:
        raise HTTPException(status_code=400, detail="Percent must be 1-90")
    if payload.type == "trial_days" and (payload.value != int(payload.value)
                                         or payload.value > 90):
        raise HTTPException(status_code=400, detail="Trial days must be 1-90")
    unknown = [p for p in payload.plan_ids if p not in PLANS]
    if unknown:
        raise HTTPException(status_code=400, detail=f"Unknown plan_ids: {unknown}")
    for field in ("starts_at", "expires_at"):
        value = getattr(payload, field)
        if value:
            try:
                _parse_dt(value)
            except ValueError:
                raise HTTPException(status_code=400, detail=f"{field} must be ISO date/time")
    if payload.starts_at and payload.expires_at and \
            _parse_dt(payload.starts_at) >= _parse_dt(payload.expires_at):
        raise HTTPException(status_code=400, detail="expires_at must be after starts_at")
    return code


@padmin_router.get("/coupons")
async def padmin_list_coupons(admin: dict = Depends(get_platform_admin)):
    await ensure_seed_coupon()
    await sweep_expired_reservations()
    coupons = await db.coupons.find({}, {"_id": 0}).sort("created_at", -1).to_list(200)
    for coupon in coupons:
        rows = await db.coupon_redemptions.find(
            {"coupon_code": coupon["code"]}, {"_id": 0}) \
            .sort("created_at", -1).to_list(200)
        coupon["redemptions"] = rows
        coupon["redeemed_count"] = sum(1 for r in rows if r["status"] in ("redeemed", "refunded"))
        coupon["discount_given"] = round(sum(
            float(r.get("discount") or 0) for r in rows
            if r["status"] in ("redeemed", "refunded")), 2)
        coupon["collected"] = round(sum(
            float(r.get("payable") or 0) for r in rows
            if r["status"] in ("redeemed", "refunded")), 2)
    return {"items": coupons}


@padmin_router.post("/coupons")
async def padmin_create_coupon(payload: CouponCreateRequest, request: Request,
                               admin: dict = Depends(get_platform_admin)):
    code = _validate_coupon_payload(payload)
    doc = {
        **payload.model_dump(),
        "code": code,
        "held_count": 0,
        "created_by": admin.get("email"),
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    try:
        await db.coupons.insert_one(dict(doc))
    except DuplicateKeyError:
        raise HTTPException(status_code=409, detail="A coupon with this code already exists")
    await log_admin_action(admin, "coupon.create", request,
                           entity_type="coupon", entity_id=code,
                           meta={"type": payload.type, "value": payload.value,
                                 "plan_ids": payload.plan_ids,
                                 "max_redemptions": payload.max_redemptions})
    return {"ok": True, "coupon": doc}


@padmin_router.post("/coupons/{code}/disable")
async def padmin_disable_coupon(code: str, request: Request,
                                admin: dict = Depends(get_platform_admin)):
    code = normalize_code(code)
    result = await db.coupons.update_one({"code": code}, {"$set": {"active": False}})
    if not result.matched_count:
        raise HTTPException(status_code=404, detail="Coupon not found")
    await log_admin_action(admin, "coupon.disable", request,
                           entity_type="coupon", entity_id=code)
    return {"ok": True, "code": code, "active": False}


@padmin_router.post("/coupons/{code}/enable")
async def padmin_enable_coupon(code: str, request: Request,
                               admin: dict = Depends(get_platform_admin)):
    code = normalize_code(code)
    result = await db.coupons.update_one({"code": code}, {"$set": {"active": True}})
    if not result.matched_count:
        raise HTTPException(status_code=404, detail="Coupon not found")
    await log_admin_action(admin, "coupon.enable", request,
                           entity_type="coupon", entity_id=code)
    return {"ok": True, "code": code, "active": True}
