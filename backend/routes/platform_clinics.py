"""Control panel — business dashboard, clinics, clinic actions, activity log, exports."""
from core import *  # noqa: F403
from routes.platform_admin import (
    padmin_router,
    get_platform_admin,
    log_admin_action,
    send_owner_alert,
    PlanChange,
    TrialExtend,
    ManualPayment,
    FeatureSwitches,
    ClinicNote,
    ReasonBody,
    AlertRecipients,
    ReferralPayout,
)

from datetime import datetime, timezone, timedelta
from fastapi import HTTPException, Depends, Request, Query
from fastapi.responses import StreamingResponse
from typing import Optional
import io
import re
import csv
import uuid
import asyncio

TRIAL_DAYS = 14


# ----------------------- Helpers -----------------------
def _iso(dt: datetime) -> str:
    return dt.isoformat()


def _parse(value) -> Optional[datetime]:
    if not value:
        return None
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    try:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def _month_bounds(offset: int = 0):
    """UTC month window. offset 0 = this month, -1 = last month."""
    now = datetime.now(timezone.utc)
    year, month = now.year, now.month + offset
    while month <= 0:
        month += 12
        year -= 1
    while month > 12:
        month -= 12
        year += 1
    start = datetime(year, month, 1, tzinfo=timezone.utc)
    end = datetime(year + (month == 12), (month % 12) + 1, 1, tzinfo=timezone.utc)
    return start, end


def trial_ends_at(clinic: dict) -> Optional[datetime]:
    if clinic.get("plan") != "trial":
        return None
    explicit = _parse(clinic.get("plan_expires_at"))
    if explicit:
        return explicit
    created = _parse(clinic.get("created_at"))
    return created + timedelta(days=TRIAL_DAYS) if created else None


def clinic_state(clinic: dict) -> str:
    """One label used identically on every screen."""
    if clinic.get("suspended"):
        return "suspended"
    plan = clinic.get("plan", "trial")
    now = datetime.now(timezone.utc)
    if plan == "cancelled":
        return "cancelled"
    if plan == "trial":
        ends = trial_ends_at(clinic)
        if ends and ends < now:
            return "expired"
        if ends and ends < now + timedelta(days=7):
            return "expiring"
        return "trial"
    expires = _parse(clinic.get("plan_expires_at"))
    if expires and expires < now:
        return "expired"
    if expires and expires < now + timedelta(days=7):
        return "expiring"
    return "active"


async def _counts_by_clinic(collection, clinic_ids: list) -> dict:
    rows = await collection.aggregate([
        {"$match": {"clinic_id": {"$in": clinic_ids}}},
        {"$group": {"_id": "$clinic_id", "n": {"$sum": 1}}},
    ]).to_list(len(clinic_ids) + 1)
    return {r["_id"]: r["n"] for r in rows}


async def _last_activity(clinic_ids: list) -> dict:
    rows = await db.appointments.aggregate([
        {"$match": {"clinic_id": {"$in": clinic_ids}}},
        {"$group": {"_id": "$clinic_id", "last": {"$max": "$created_at"}}},
    ]).to_list(len(clinic_ids) + 1)
    return {r["_id"]: r["last"] for r in rows}


async def _payment_health(clinic_ids: list) -> dict:
    rows = await db.payment_transactions.aggregate([
        {"$match": {"clinic_id": {"$in": clinic_ids}}},
        {"$group": {
            "_id": "$clinic_id",
            "paid": {"$sum": {"$cond": [{"$eq": ["$payment_status", "paid"]}, 1, 0]}},
            "paid_amount": {"$sum": {"$cond": [{"$eq": ["$payment_status", "paid"]}, "$amount", 0]}},
            "failed": {"$sum": {"$cond": [{"$in": ["$payment_status", ["failed", "expired"]]}, 1, 0]}},
            "last_paid_at": {"$max": {"$cond": [{"$eq": ["$payment_status", "paid"]}, "$created_at", None]}},
        }},
    ]).to_list(len(clinic_ids) + 1)
    return {r["_id"]: r for r in rows}


PAID_PLANS = ("basic", "pro", "hospital")
MONTHLY_PRICE = {"basic": 699.0, "pro": 899.0, "hospital": 1399.0}


def _account_type(clinic: dict) -> str:
    return clinic.get("account_type") if clinic.get("account_type") in ("clinic", "hospital") else "clinic"


def _days_left(ends: Optional[datetime]) -> Optional[int]:
    if not ends:
        return None
    return (ends - datetime.now(timezone.utc)).days


async def _latest_paid_plan(clinic_ids: list) -> dict:
    """Most recent paid plan_id per clinic (for MRR annual/monthly split)."""
    if not clinic_ids:
        return {}
    rows = await db.payment_transactions.find(
        {"clinic_id": {"$in": clinic_ids}, "payment_status": "paid"},
        {"_id": 0, "clinic_id": 1, "plan_id": 1, "amount": 1, "created_at": 1},
    ).sort("created_at", -1).to_list(10000)
    latest = {}
    for r in rows:
        latest.setdefault(r["clinic_id"], r)
    return latest


def _mrr_for(clinic: dict, latest_paid: Optional[dict]) -> float:
    """Monthly-equivalent revenue for an active paid clinic/hospital."""
    if clinic.get("plan") not in PAID_PLANS or clinic_state(clinic) not in ("active", "expiring"):
        return 0.0
    plan_id = (latest_paid or {}).get("plan_id")
    if plan_id in PLANS:
        return PLANS[plan_id]["amount"] / PLANS[plan_id]["months"]
    return MONTHLY_PRICE.get(clinic["plan"], 0.0)


def _referral_payout_due(clinic: dict, payments: list) -> float:
    """₹1,000 if referred clinic paid annual; ₹300 after 3rd monthly payment."""
    paid = [x for x in payments if x.get("payment_status") == "paid"]
    if any(str(x.get("plan_id") or "").endswith("_annual") for x in paid):
        return 1000.0
    monthly = [x for x in paid if x.get("plan_id") in PAID_PLANS]
    return 300.0 if len(monthly) >= 3 else 0.0


async def _get_clinic_or_404(clinic_id: str) -> dict:
    clinic = await db.clinics.find_one({"clinic_id": clinic_id}, {"_id": 0})
    if not clinic:
        raise HTTPException(status_code=404, detail="Clinic not found")
    return clinic


# ----------------------- Dashboard -----------------------
@padmin_router.get("/dashboard")
async def padmin_dashboard(admin: dict = Depends(get_platform_admin)):
    now = datetime.now(timezone.utc)
    clinics = await db.clinics.find(
        {}, {"_id": 0, "clinic_id": 1, "name": 1, "plan": 1, "plan_expires_at": 1,
             "created_at": 1, "suspended": 1, "account_type": 1, "referral_code": 1,
             "referral_payout_status": 1}
    ).to_list(5000)

    states = {"active": 0, "trial": 0, "expiring": 0, "expired": 0, "suspended": 0, "cancelled": 0}
    expiring_soon = []
    for c in clinics:
        state = clinic_state(c)
        states[state] = states.get(state, 0) + 1
        ends = trial_ends_at(c) or _parse(c.get("plan_expires_at"))
        if c.get("plan") == "trial" and ends and now <= ends <= now + timedelta(days=7):
            expiring_soon.append({
                "clinic_id": c["clinic_id"], "name": c.get("name"),
                "ends_at": _iso(ends), "days_left": max(0, (ends - now).days),
            })
    expiring_soon.sort(key=lambda r: r["ends_at"])

    this_start, this_end = _month_bounds(0)
    last_start, last_end = _month_bounds(-1)

    async def _revenue(start, end):
        rows = await db.payment_transactions.aggregate([
            {"$match": {"payment_status": "paid",
                        "created_at": {"$gte": _iso(start), "$lt": _iso(end)}}},
            {"$group": {"_id": None, "total": {"$sum": "$amount"}, "n": {"$sum": 1}}},
        ]).to_list(1)
        return (rows[0]["total"] if rows else 0.0), (rows[0]["n"] if rows else 0)

    async def _refunds(start, end):
        rows = await db.subscription_refunds.aggregate([
            {"$match": {"status": {"$in": ["pending", "completed"]},
                        "created_at": {"$gte": _iso(start), "$lt": _iso(end)}}},
            {"$group": {"_id": None, "total": {"$sum": "$amount"}, "n": {"$sum": 1}}},
        ]).to_list(1)
        return (rows[0]["total"] if rows else 0.0), (rows[0]["n"] if rows else 0)

    (rev_now, rev_now_n), (rev_prev, rev_prev_n), (ref_now, ref_now_n) = await asyncio.gather(
        _revenue(this_start, this_end), _revenue(last_start, last_end), _refunds(this_start, this_end)
    )
    signups_30d, failed_payments = await asyncio.gather(
        db.clinics.count_documents({"created_at": {"$gte": _iso(now - timedelta(days=30))}}),
        db.payment_transactions.count_documents({
            "payment_status": {"$in": ["failed", "expired"]},
            "created_at": {"$gte": _iso(now - timedelta(days=30))},
        }),
    )

    # Account-type / plan split, MRR, funnel, referrals
    by_type = {"clinic": 0, "hospital": 0}
    by_plan: dict = {}
    for c in clinics:
        by_type[_account_type(c)] += 1
        by_plan[c.get("plan", "trial")] = by_plan.get(c.get("plan", "trial"), 0) + 1
    paid_ids = [c["clinic_id"] for c in clinics if c.get("plan") in PAID_PLANS]
    latest_paid = await _latest_paid_plan(paid_ids)
    mrr = round(sum(_mrr_for(c, latest_paid.get(c["clinic_id"])) for c in clinics), 2)
    paid_active = sum(1 for c in clinics
                      if c.get("plan") in PAID_PLANS and clinic_state(c) in ("active", "expiring"))
    activated_ids = set()
    for coll in (db.patients, db.appointments):
        activated_ids.update(await coll.distinct("clinic_id"))
    ever_paid_ids = set(await db.payment_transactions.distinct(
        "clinic_id", {"payment_status": "paid"}))
    total_signups = len(clinics)
    funnel = {
        "signups": total_signups,
        "activated": len([c for c in clinics if c["clinic_id"] in activated_ids]),
        "paid": len([c for c in clinics if c["clinic_id"] in ever_paid_ids]),
    }
    funnel["activation_pct"] = round(funnel["activated"] / total_signups * 100, 1) if total_signups else 0
    funnel["paid_pct"] = round(funnel["paid"] / total_signups * 100, 1) if total_signups else 0
    referred = [c for c in clinics if c.get("referral_code")]
    referrals = {
        "referred_signups": len(referred),
        "referred_paid": len([c for c in referred if c["clinic_id"] in ever_paid_ids]),
        "payout_pending": len([c for c in referred
                               if (c.get("referral_payout_status") or "pending") == "pending"]),
    }

    # Recent signups/payments, coupon summary, paid plans ending soon
    name_by_id = {c["clinic_id"]: c.get("name") for c in clinics}
    recent_signups = sorted(clinics, key=lambda c: c.get("created_at") or "", reverse=True)[:8]
    recent_payments = await db.payment_transactions.find(
        {}, {"_id": 0, "clinic_id": 1, "amount": 1, "payment_status": 1,
             "created_at": 1, "plan_id": 1, "coupon_code": 1, "provider": 1}
    ).sort("created_at", -1).limit(8).to_list(8)
    for p in recent_payments:
        p["clinic_name"] = name_by_id.get(p.get("clinic_id"))
    coupon_rows = await db.coupons.find({}, {"_id": 0}).to_list(200) \
        if "coupons" in await db.list_collection_names() else []
    redeemed = await db.coupon_redemptions.aggregate([
        {"$match": {"status": "redeemed"}},
        {"$group": {"_id": None, "n": {"$sum": 1}, "discount": {"$sum": "$discount"}}},
    ]).to_list(1) if coupon_rows else []
    coupons_summary = {
        "active": sum(1 for c in coupon_rows if c.get("active")),
        "total": len(coupon_rows),
        "redeemed": redeemed[0]["n"] if redeemed else 0,
        "discount_given": round(redeemed[0]["discount"], 2) if redeemed else 0,
        "top": sorted(
            [{"code": c.get("code"), "used": int(c.get("held_count") or 0),
              "max": c.get("max_redemptions"), "active": bool(c.get("active"))}
             for c in coupon_rows], key=lambda r: -r["used"])[:5],
    }
    plans_expiring = []
    for c in clinics:
        ends = _parse(c.get("plan_expires_at"))
        if c.get("plan") in PAID_PLANS and ends and now <= ends <= now + timedelta(days=14):
            plans_expiring.append({"clinic_id": c["clinic_id"], "name": c.get("name"),
                                   "plan": c.get("plan"), "ends_at": _iso(ends),
                                   "days_left": max(0, (ends - now).days)})
    plans_expiring.sort(key=lambda r: r["ends_at"])

    return {
        "recent_signups": [{"clinic_id": c["clinic_id"], "name": c.get("name"),
                            "plan": c.get("plan"), "account_type": _account_type(c),
                            "created_at": c.get("created_at")} for c in recent_signups],
        "recent_payments": recent_payments,
        "coupons": coupons_summary,
        "plans_expiring": plans_expiring[:25],
        "plans_expiring_count": len(plans_expiring),
        "clinics": {**states, "total": len(clinics)},
        "by_account_type": by_type,
        "by_plan": by_plan,
        "paid_active": paid_active,
        "mrr": mrr,
        "arr": round(mrr * 12, 2),
        "funnel": funnel,
        "referrals": referrals,
        "revenue": {
            "this_month": round(rev_now, 2), "this_month_count": rev_now_n,
            "last_month": round(rev_prev, 2), "last_month_count": rev_prev_n,
            "delta_pct": round(((rev_now - rev_prev) / rev_prev * 100), 1) if rev_prev else None,
        },
        "refunds_this_month": {"amount": round(ref_now, 2), "count": ref_now_n},
        "signups_30d": signups_30d,
        "failed_payments_30d": failed_payments,
        "trials_expiring": expiring_soon[:25],
        "trials_expiring_count": len(expiring_soon),
        "generated_at": _iso(now),
    }


# ----------------------- Clinics -----------------------
@padmin_router.get("/clinics")
async def padmin_clinics(
    q: Optional[str] = Query(None, description="name, slug, owner email or any staff email/phone"),
    state: Optional[str] = Query(None),
    plan: Optional[str] = Query(None),
    account_type: Optional[str] = Query(None),
    sort: str = Query("created_at"),
    direction: int = Query(-1),
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=500),
    admin: dict = Depends(get_platform_admin),
):
    query: dict = {}
    if plan:
        query["plan"] = plan
    if account_type in ("clinic", "hospital"):
        # Legacy clinics predate account_type and count as clinics
        query["account_type"] = account_type if account_type == "hospital" else {"$in": ["clinic", None]}
    if q:
        needle = q.strip()
        rx = {"$regex": re.escape(needle), "$options": "i"}
        staff = await db.users.find(
            {"$or": [{"email": rx}, {"phone": rx}, {"name": rx}]}, {"_id": 0, "clinic_id": 1}
        ).limit(500).to_list(500)
        clinic_ids = list({s["clinic_id"] for s in staff if s.get("clinic_id")})
        query["$or"] = [{"name": rx}, {"slug": rx}, {"phone": rx}, {"email": rx},
                        {"referral_code": rx}, {"clinic_id": {"$in": clinic_ids}}]

    rows = await db.clinics.find(query, {"_id": 0}).sort(sort, direction).to_list(5000)
    # `state` is derived (plan + expiry + suspension), so filter after loading
    if state:
        rows = [c for c in rows if clinic_state(c) == state]
    total = len(rows)
    page = rows[skip: skip + limit]
    if not page:
        return {"items": [], "total": total, "skip": skip, "limit": limit}

    ids = [c["clinic_id"] for c in page]
    staff_counts, patient_counts, appt_counts, last_act, health = await asyncio.gather(
        _counts_by_clinic(db.users, ids),
        _counts_by_clinic(db.patients, ids),
        _counts_by_clinic(db.appointments, ids),
        _last_activity(ids),
        _payment_health(ids),
    )
    owners = {
        u["user_id"]: u
        for u in await db.users.find(
            {"user_id": {"$in": [c.get("owner_id") for c in page if c.get("owner_id")]}},
            {"_id": 0, "user_id": 1, "email": 1, "name": 1, "phone": 1},
        ).to_list(len(page))
    }
    for c in page:
        cid = c["clinic_id"]
        owner = owners.get(c.get("owner_id")) or {}
        ends = trial_ends_at(c) or _parse(c.get("plan_expires_at"))
        h = health.get(cid, {})
        c.update({
            "state": clinic_state(c),
            "account_type": _account_type(c),
            "owner_email": owner.get("email"),
            "owner_name": owner.get("name"),
            "owner_phone": owner.get("phone"),
            "contact_email": c.get("email") or owner.get("email"),
            "contact_phone": c.get("phone") or owner.get("phone"),
            "days_left": _days_left(ends),
            "is_paid": c.get("plan") in PAID_PLANS and clinic_state(c) in ("active", "expiring"),
            "staff_count": staff_counts.get(cid, 0),
            "patient_count": patient_counts.get(cid, 0),
            "appointment_count": appt_counts.get(cid, 0),
            "last_activity_at": last_act.get(cid),
            "expires_at": _iso(ends) if ends else None,
            "paid_total": round(h.get("paid_amount", 0) or 0, 2),
            "failed_payments": h.get("failed", 0),
            "last_paid_at": h.get("last_paid_at"),
        })
    return {"items": page, "total": total, "skip": skip, "limit": limit}


@padmin_router.get("/clinics/{clinic_id}")
async def padmin_clinic_detail(clinic_id: str, admin: dict = Depends(get_platform_admin)):
    clinic = await _get_clinic_or_404(clinic_id)
    staff, patients_n, appts_n, invoices_n, payments, refunds, notes, features = await asyncio.gather(
        db.users.find({"clinic_id": clinic_id}, {"_id": 0, "password_hash": 0})
          .sort("created_at", 1).to_list(200),
        db.patients.count_documents({"clinic_id": clinic_id}),
        db.appointments.count_documents({"clinic_id": clinic_id}),
        db.invoices.count_documents({"clinic_id": clinic_id}),
        db.payment_transactions.find({"clinic_id": clinic_id}, {"_id": 0})
          .sort("created_at", -1).to_list(200),
        db.subscription_refunds.find({"clinic_id": clinic_id}, {"_id": 0})
          .sort("created_at", -1).to_list(200),
        db.clinic_notes.find({"clinic_id": clinic_id}, {"_id": 0}).sort("created_at", -1).to_list(100),
        get_clinic_features(clinic_id),
    )
    medicines_n = await db.clinic_medicines.count_documents({"clinic_id": clinic_id})
    refunded_by_payment: dict = {}
    for r in refunds:
        if r.get("status") in ("processing", "pending", "completed"):
            key = r.get("payment_session_id") or r.get("payment_id")
            refunded_by_payment[key] = refunded_by_payment.get(key, 0) + float(r.get("amount", 0))
    for p in payments:
        refunded = refunded_by_payment.get(p.get("session_id"), 0)
        p["refunded_amount"] = round(refunded, 2)
        p["refundable_amount"] = round(max(0.0, float(p.get("amount", 0)) - refunded), 2)
    ends = trial_ends_at(clinic) or _parse(clinic.get("plan_expires_at"))
    owner = next((s for s in staff if s.get("user_id") == clinic.get("owner_id")), staff[0] if staff else {})
    return {
        "clinic": {**clinic, "state": clinic_state(clinic),
                   "account_type": _account_type(clinic),
                   "owner_email": owner.get("email"), "owner_name": owner.get("name"),
                   "owner_phone": owner.get("phone"),
                   "contact_email": clinic.get("email") or owner.get("email"),
                   "contact_phone": clinic.get("phone") or owner.get("phone"),
                   "days_left": _days_left(ends),
                   "referral_payout_due": _referral_payout_due(clinic, payments) if clinic.get("referral_code") else 0,
                   "expires_at": _iso(ends) if ends else None},
        "staff": staff,
        "features": features,
        "usage": {
            "staff": len(staff), "patients": patients_n, "appointments": appts_n,
            "invoices": invoices_n, "medicines": medicines_n,
        },
        "payments": payments,
        "refunds": refunds,
        "notes": notes,
    }


# ----------------------- Clinic actions -----------------------
@padmin_router.put("/clinics/{clinic_id}/plan")
async def padmin_change_plan(clinic_id: str, body: PlanChange, request: Request,
                             admin: dict = Depends(get_platform_admin)):
    clinic = await _get_clinic_or_404(clinic_id)
    rank = {"cancelled": 0, "trial": 1, "basic": 2, "pro": 3, "hospital": 4}
    old_plan = clinic.get("plan", "trial")
    now = datetime.now(timezone.utc)
    update = {"plan": body.plan}
    if body.plan in PAID_PLANS:
        update["plan_expires_at"] = _iso(now + timedelta(days=body.days or 30))
        if body.plan == "hospital":
            update["account_type"] = "hospital"
            update["intended_plan"] = "hospital"
    elif body.plan == "cancelled":
        update["plan_expires_at"] = _iso(now)
    elif body.plan == "trial":
        update["plan_expires_at"] = _iso(now + timedelta(days=body.days or TRIAL_DAYS))
    await db.clinics.update_one({"clinic_id": clinic_id}, {"$set": update})
    await log_admin_action(admin, "clinic.plan.change", request, clinic_id=clinic_id,
                           clinic_name=clinic.get("name"), reason=body.reason,
                           meta={"from": old_plan, "to": body.plan, "expires_at": update.get("plan_expires_at")})
    if rank.get(body.plan, 1) < rank.get(old_plan, 1):
        await send_owner_alert("Plan downgraded", [
            f"Clinic: <b>{clinic.get('name')}</b> ({clinic_id})",
            f"Plan: {old_plan} → <b>{body.plan}</b>",
            f"By: {admin.get('email')}", f"Reason: {body.reason}",
        ])
    return {"ok": True, "plan": body.plan, "expires_at": update.get("plan_expires_at")}


@padmin_router.post("/clinics/{clinic_id}/extend-trial")
async def padmin_extend_trial(clinic_id: str, body: TrialExtend, request: Request,
                              admin: dict = Depends(get_platform_admin)):
    clinic = await _get_clinic_or_404(clinic_id)
    now = datetime.now(timezone.utc)
    base = trial_ends_at(clinic) or _parse(clinic.get("plan_expires_at")) or now
    if base < now:
        base = now
    new_end = base + timedelta(days=body.days)
    await db.clinics.update_one(
        {"clinic_id": clinic_id},
        {"$set": {"plan": "trial", "plan_expires_at": _iso(new_end)}},
    )
    await log_admin_action(admin, "clinic.trial.extend", request, clinic_id=clinic_id,
                           clinic_name=clinic.get("name"), reason=body.reason,
                           meta={"days": body.days, "new_end": _iso(new_end)})
    return {"ok": True, "expires_at": _iso(new_end), "days": body.days}


@padmin_router.post("/clinics/{clinic_id}/manual-payment")
async def padmin_manual_payment(clinic_id: str, body: ManualPayment, request: Request,
                                admin: dict = Depends(get_platform_admin)):
    """Record money received outside the gateway (bank transfer, cash, cheque)."""
    clinic = await _get_clinic_or_404(clinic_id)
    now = datetime.now(timezone.utc)
    session_id = f"manual_{uuid.uuid4().hex[:16]}"
    txn = {
        "session_id": session_id,
        "provider": "manual",
        "clinic_id": clinic_id,
        "clinic_name": clinic.get("name"),
        "plan_id": body.plan_id,
        "amount": round(body.amount, 2),
        "currency": "inr",
        "payment_status": "paid",
        "status": "complete",
        "payment_method": body.method,
        "transaction_reference": body.reference,
        "note": body.note,
        "recorded_by": admin.get("email"),
        "recorded_by_id": admin.get("user_id"),
        "created_at": _iso(now),
    }
    await db.payment_transactions.insert_one(txn)
    update = {}
    if body.plan_id:
        update["plan"] = PLANS[body.plan_id]["tier"] if body.plan_id in PLANS else body.plan_id
        if update["plan"] == "hospital":
            update["account_type"] = "hospital"
            update["intended_plan"] = "hospital"
    if body.extend_days:
        base = _parse(clinic.get("plan_expires_at")) or now
        if base < now:
            base = now
        update["plan_expires_at"] = _iso(base + timedelta(days=body.extend_days))
    if update:
        await db.clinics.update_one({"clinic_id": clinic_id}, {"$set": update})
    await log_admin_action(admin, "clinic.payment.manual", request, clinic_id=clinic_id,
                           clinic_name=clinic.get("name"), entity_type="payment",
                           entity_id=session_id, reason=body.note,
                           meta={"amount": body.amount, "method": body.method,
                                 "reference": body.reference, **update})
    return {"ok": True, "session_id": session_id, **update}


@padmin_router.post("/clinics/{clinic_id}/suspend")
async def padmin_suspend(clinic_id: str, body: ReasonBody, request: Request,
                         admin: dict = Depends(get_platform_admin)):
    clinic = await _get_clinic_or_404(clinic_id)
    now = datetime.now(timezone.utc)
    await db.clinics.update_one({"clinic_id": clinic_id}, {"$set": {
        "suspended": True, "suspension_reason": body.reason,
        "suspended_at": _iso(now), "suspended_by": admin.get("email"),
    }})
    await log_admin_action(admin, "clinic.suspend", request, clinic_id=clinic_id,
                           clinic_name=clinic.get("name"), reason=body.reason)
    await send_owner_alert("Clinic suspended", [
        f"Clinic: <b>{clinic.get('name')}</b> ({clinic_id})",
        f"By: {admin.get('email')}", f"Reason: {body.reason}",
        "Staff sign-in is blocked immediately. No data was deleted.",
    ])
    return {"ok": True, "suspended": True}


@padmin_router.post("/clinics/{clinic_id}/restore")
async def padmin_restore(clinic_id: str, body: ReasonBody, request: Request,
                         admin: dict = Depends(get_platform_admin)):
    clinic = await _get_clinic_or_404(clinic_id)
    await db.clinics.update_one({"clinic_id": clinic_id}, {"$set": {
        "suspended": False, "restored_at": _iso(datetime.now(timezone.utc)),
        "restored_by": admin.get("email"),
    }, "$unset": {"suspension_reason": ""}})
    await log_admin_action(admin, "clinic.restore", request, clinic_id=clinic_id,
                           clinic_name=clinic.get("name"), reason=body.reason)
    return {"ok": True, "suspended": False}


@padmin_router.put("/clinics/{clinic_id}/features")
async def padmin_set_features(clinic_id: str, body: FeatureSwitches, request: Request,
                              admin: dict = Depends(get_platform_admin)):
    clinic = await _get_clinic_or_404(clinic_id)
    changes = {k: v for k, v in body.model_dump().items() if v is not None}
    if not changes:
        raise HTTPException(status_code=400, detail="No switches supplied")
    await db.clinics.update_one(
        {"clinic_id": clinic_id},
        {"$set": {f"features.{k}": v for k, v in changes.items()}},
    )
    await log_admin_action(admin, "clinic.features.update", request, clinic_id=clinic_id,
                           clinic_name=clinic.get("name"), meta=changes)
    return {"ok": True, "features": await get_clinic_features(clinic_id)}


@padmin_router.post("/clinics/{clinic_id}/notes")
async def padmin_add_note(clinic_id: str, body: ClinicNote, request: Request,
                          admin: dict = Depends(get_platform_admin)):
    clinic = await _get_clinic_or_404(clinic_id)
    note = {
        "note_id": f"note_{uuid.uuid4().hex[:12]}",
        "clinic_id": clinic_id,
        "note": body.note,
        "admin_email": admin.get("email"),
        "admin_name": admin.get("name"),
        "created_at": _iso(datetime.now(timezone.utc)),
    }
    await db.clinic_notes.insert_one(dict(note))
    await log_admin_action(admin, "clinic.note.add", request, clinic_id=clinic_id,
                           clinic_name=clinic.get("name"), entity_type="note",
                           entity_id=note["note_id"], meta={"preview": body.note[:120]})
    return note



# ----------------------- Referrals -----------------------
@padmin_router.get("/referrals")
async def padmin_referrals(admin: dict = Depends(get_platform_admin)):
    clinics = await db.clinics.find(
        {"referral_code": {"$nin": [None, ""]}}, {"_id": 0}
    ).sort("created_at", -1).to_list(5000)
    items = []
    for c in clinics:
        payments = await db.payment_transactions.find(
            {"clinic_id": c["clinic_id"]}, {"_id": 0, "plan_id": 1, "amount": 1,
                                            "payment_status": 1, "created_at": 1}
        ).sort("created_at", 1).to_list(200)
        owner = await db.users.find_one(
            {"user_id": c.get("owner_id")}, {"_id": 0, "email": 1, "phone": 1, "name": 1}) or {}
        due = _referral_payout_due(c, payments)
        items.append({
            "clinic_id": c["clinic_id"], "name": c.get("name"),
            "account_type": _account_type(c), "plan": c.get("plan"),
            "state": clinic_state(c), "referral_code": c.get("referral_code"),
            "owner_email": owner.get("email"),
            "contact_phone": c.get("phone") or owner.get("phone"),
            "signup_at": c.get("created_at"),
            "paid_payments": len([x for x in payments if x.get("payment_status") == "paid"]),
            "payout_due": due,
            "payout_status": c.get("referral_payout_status") or ("pending" if due else "not_due"),
        })
    by_code: dict = {}
    for i in items:
        row = by_code.setdefault(i["referral_code"],
                                 {"referral_code": i["referral_code"], "signups": 0,
                                  "paid": 0, "payout_due": 0.0})
        row["signups"] += 1
        row["paid"] += 1 if i["paid_payments"] else 0
        if i["payout_status"] == "pending":
            row["payout_due"] += i["payout_due"]
    return {"items": items, "by_code": sorted(by_code.values(), key=lambda r: -r["signups"]),
            "total_payout_due": round(sum(i["payout_due"] for i in items
                                          if i["payout_status"] == "pending"), 2)}


@padmin_router.put("/referrals/{clinic_id}/payout")
async def padmin_referral_payout(clinic_id: str, body: ReferralPayout, request: Request,
                                 admin: dict = Depends(get_platform_admin)):
    clinic = await _get_clinic_or_404(clinic_id)
    await db.clinics.update_one({"clinic_id": clinic_id}, {"$set": {
        "referral_payout_status": body.status,
        "referral_payout_updated_at": _iso(datetime.now(timezone.utc)),
        "referral_payout_updated_by": admin.get("email"),
    }})
    await log_admin_action(admin, "referral.payout.update", request, clinic_id=clinic_id,
                           clinic_name=clinic.get("name"), reason=body.reason,
                           meta={"status": body.status, "referral_code": clinic.get("referral_code")})
    return {"ok": True, "payout_status": body.status}

# ----------------------- Activity log -----------------------
@padmin_router.get("/activity")
async def padmin_activity(
    admin_email: Optional[str] = Query(None),
    clinic_id: Optional[str] = Query(None),
    action: Optional[str] = Query(None),
    date_from: Optional[str] = Query(None),
    date_to: Optional[str] = Query(None),
    q: Optional[str] = Query(None),
    skip: int = Query(0, ge=0),
    limit: int = Query(100, ge=1, le=500),
    admin: dict = Depends(get_platform_admin),
):
    query: dict = {}
    if admin_email:
        query["admin_email"] = admin_email
    if clinic_id:
        query["clinic_id"] = clinic_id
    if action:
        query["action"] = {"$regex": f"^{re.escape(action)}", "$options": "i"}
    if date_from or date_to:
        window = {}
        if date_from:
            window["$gte"] = date_from
        if date_to:
            window["$lte"] = date_to + "T23:59:59"
        query["created_at"] = window
    if q:
        rx = {"$regex": re.escape(q), "$options": "i"}
        query["$or"] = [{"clinic_name": rx}, {"reason": rx}, {"admin_email": rx}, {"entity_id": rx}]
    total = await db.admin_audit_logs.count_documents(query)
    items = await db.admin_audit_logs.find(query, {"_id": 0}).sort("created_at", -1)\
        .skip(skip).limit(limit).to_list(limit)
    actions = await db.admin_audit_logs.distinct("action")
    admins = await db.admin_audit_logs.distinct("admin_email")
    return {"items": items, "total": total, "skip": skip, "limit": limit,
            "actions": sorted(a for a in actions if a), "admins": sorted(a for a in admins if a)}


# ----------------------- Alert recipients -----------------------
@padmin_router.get("/settings/alerts")
async def padmin_get_alerts(admin: dict = Depends(get_platform_admin)):
    doc = await db.platform_settings.find_one({"key": "alert_recipients"}, {"_id": 0})
    owner = await db.users.find_one({"role": "super_admin"}, {"_id": 0, "email": 1})
    return {
        "emails": (doc or {}).get("emails") or [],
        "default_email": (owner or {}).get("email"),
    }


@padmin_router.put("/settings/alerts")
async def padmin_set_alerts(body: AlertRecipients, request: Request,
                            admin: dict = Depends(get_platform_admin)):
    emails = [e.strip().lower() for e in body.emails if e and "@" in e][:10]
    await db.platform_settings.update_one(
        {"key": "alert_recipients"},
        {"$set": {"emails": emails, "updated_at": _iso(datetime.now(timezone.utc)),
                  "updated_by": admin.get("email")}},
        upsert=True,
    )
    await log_admin_action(admin, "settings.alerts.update", request, meta={"emails": emails})
    return {"ok": True, "emails": emails}


# ----------------------- CSV exports -----------------------
def _csv_response(filename: str, header: list, rows: list):
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(header)
    writer.writerows(rows)
    buf.seek(0)
    return StreamingResponse(
        io.BytesIO(buf.getvalue().encode("utf-8")),
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@padmin_router.get("/export/clinics.csv")
async def export_clinics(request: Request, admin: dict = Depends(get_platform_admin)):
    clinics = await db.clinics.find({}, {"_id": 0}).sort("created_at", -1).to_list(5000)
    ids = [c["clinic_id"] for c in clinics]
    staff, patients, health = await asyncio.gather(
        _counts_by_clinic(db.users, ids), _counts_by_clinic(db.patients, ids), _payment_health(ids)
    )
    rows = []
    for c in clinics:
        ends = trial_ends_at(c) or _parse(c.get("plan_expires_at"))
        h = health.get(c["clinic_id"], {})
        rows.append([
            c["clinic_id"], c.get("name"), _account_type(c), c.get("slug"), c.get("plan"),
            clinic_state(c), c.get("phone"), c.get("referral_code"),
            _iso(ends) if ends else "", staff.get(c["clinic_id"], 0), patients.get(c["clinic_id"], 0),
            round(h.get("paid_amount", 0) or 0, 2), h.get("failed", 0), c.get("created_at"),
        ])
    await log_admin_action(admin, "export.clinics", request, meta={"rows": len(rows)})
    return _csv_response("hedesk-clinics.csv",
                         ["clinic_id", "name", "account_type", "slug", "plan", "state", "phone",
                          "referral_code", "expires_at", "staff", "patients", "paid_total",
                          "failed_payments", "created_at"], rows)


@padmin_router.get("/export/payments.csv")
async def export_payments(request: Request, admin: dict = Depends(get_platform_admin)):
    txns = await db.payment_transactions.find({}, {"_id": 0}).sort("created_at", -1).to_list(10000)
    names = {c["clinic_id"]: c.get("name") for c in
             await db.clinics.find({}, {"_id": 0, "clinic_id": 1, "name": 1}).to_list(5000)}
    rows = [[
        t.get("session_id"), t.get("provider", "stripe"), t.get("clinic_id"),
        names.get(t.get("clinic_id"), ""), t.get("plan_id"), t.get("amount"),
        t.get("payment_status"), t.get("payment_id", ""), t.get("transaction_reference", ""),
        t.get("created_at"),
    ] for t in txns]
    await log_admin_action(admin, "export.payments", request, meta={"rows": len(rows)})
    return _csv_response("hedesk-payments.csv",
                         ["session_id", "provider", "clinic_id", "clinic_name", "plan", "amount",
                          "status", "gateway_payment_id", "reference", "created_at"], rows)


@padmin_router.get("/export/refunds.csv")
async def export_refunds(request: Request, admin: dict = Depends(get_platform_admin)):
    refunds = await db.subscription_refunds.find({}, {"_id": 0}).sort("created_at", -1).to_list(10000)
    rows = [[
        r.get("refund_id"), r.get("clinic_id"), r.get("clinic_name"), r.get("amount"),
        r.get("status"), r.get("mode"), r.get("reason"), r.get("admin_email"),
        r.get("gateway_refund_id", ""), r.get("created_at"), r.get("completed_at", ""),
    ] for r in refunds]
    await log_admin_action(admin, "export.refunds", request, meta={"rows": len(rows)})
    return _csv_response("hedesk-refunds.csv",
                         ["refund_id", "clinic_id", "clinic_name", "amount", "status", "mode",
                          "reason", "issued_by", "gateway_refund_id", "created_at", "completed_at"], rows)


@padmin_router.get("/export/activity.csv")
async def export_activity(request: Request, admin: dict = Depends(get_platform_admin)):
    logs = await db.admin_audit_logs.find({}, {"_id": 0}).sort("created_at", -1).to_list(10000)
    rows = [[
        log.get("created_at"), log.get("admin_email"), log.get("action"), log.get("clinic_name"),
        log.get("clinic_id"), log.get("entity_type"), log.get("entity_id"), log.get("reason"),
        log.get("ip"),
    ] for log in logs]
    await log_admin_action(admin, "export.activity", request, meta={"rows": len(rows)})
    return _csv_response("hedesk-activity.csv",
                         ["created_at", "admin", "action", "clinic_name", "clinic_id",
                          "entity_type", "entity_id", "reason", "ip"], rows)
