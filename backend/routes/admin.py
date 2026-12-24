"""Auto-generated from server.py refactor — DO NOT manually copy code from server_old.py."""
from core import *
from datetime import datetime, timezone, timedelta
from fastapi import HTTPException, Depends, Request, Response, UploadFile, File, Query
from fastapi.responses import StreamingResponse, Response as FastResponse
import os, uuid, io, csv, re, hmac, hashlib, secrets, asyncio, jwt, bcrypt, requests, resend, razorpay
from typing import Optional, List
from pydantic import BaseModel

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


# ----------------------- Dashboard -----------------------
@api_router.get("/dashboard/summary")
async def dashboard_summary(user: dict = Depends(get_current_user)):
    # Clinic "today" is India time, not UTC (UTC date is yesterday
    # until 05:30 IST, so early-morning dashboards showed wrong day).
    # Appointment date_time is stored as a naive local ISO string,
    # so compare with naive IST day bounds (same as queue/today).
    ist = timezone(timedelta(hours=5, minutes=30))
    today = datetime.now(ist).date().isoformat()
    start, end = f"{today}T00:00:00", f"{today}T23:59:59.999999"
    cf = clinic_filter(user)

    rev_pipeline = [
        {"$match": {**cf, "status": "paid"}},
        {"$group": {"_id": None, "total": {"$sum": "$amount"}}},
    ]
    # All independent queries in parallel: 9 sequential round-trips
    # made the dashboard feel stuck on slow connections.
    (today_appts, upcoming, total_patients, recent_patients,
     rev_result, clinic, appt_count, bill_count, sched_count) = await asyncio.gather(
        db.appointments.find(
            {"clinic_id": user["clinic_id"],
             "date_time": {"$gte": start, "$lte": end}},
            {"_id": 0}).sort("date_time", 1).to_list(200),
        db.appointments.find(
            {"clinic_id": user["clinic_id"],
             "date_time": {"$gt": end}, "status": "scheduled"},
            {"_id": 0}).sort("date_time", 1).limit(5).to_list(5),
        db.patients.count_documents(cf),
        db.patients.find(cf, {"_id": 0}).sort("created_at", -1).limit(5).to_list(5),
        db.invoices.aggregate(rev_pipeline).to_list(1),
        db.clinics.find_one({"clinic_id": user["clinic_id"]}, {"_id": 0}),
        db.appointments.count_documents(cf),
        db.invoices.count_documents(cf),
        db.doctor_schedules.count_documents(cf),
    )
    clinic = clinic or {}
    return {
        "today_appointments": today_appts,
        "today_appointments_count": len(today_appts),
        "total_patients": total_patients,
        "recent_patients": [mask_patient_aadhaar(_p) for _p in recent_patients],
        "upcoming_appointments": upcoming,
        "revenue_total": (rev_result[0]["total"] if rev_result else 0) if (await get_clinic_entitlements(user["clinic_id"]))["features"].get("revenue_analytics") else None,
        "onboarding": {
            "patient": total_patients > 0,
            "appointment": appt_count > 0,
            "bill": bill_count > 0,
            "timings": sched_count > 0,
            "booking_link": bool(clinic.get("booking_link_shared_at")),
        },
    }

