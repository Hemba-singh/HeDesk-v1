"""Auto-generated from server.py refactor — DO NOT manually copy code from server_old.py."""
from core import *
from datetime import datetime, timezone, timedelta
from fastapi import HTTPException, Depends, Request, Response, UploadFile, File, Query
from fastapi.responses import StreamingResponse, Response as FastResponse
import os, uuid, io, csv, re, hmac, hashlib, secrets, asyncio, jwt, bcrypt, requests, resend, razorpay
from typing import Optional, List
from pydantic import BaseModel

# ----------------------- Appointments -----------------------
@api_router.post("/appointments")
async def create_appointment(payload: AppointmentCreate, user: dict = Depends(require_front_desk)):
    p = await db.patients.find_one({"patient_id": payload.patient_id, "clinic_id": user["clinic_id"]}, {"_id": 0})
    if not p:
        raise HTTPException(status_code=404, detail="Patient not found")

    doctor_id = payload.doctor_id or user["user_id"]
    # Canonicalise staff input (dashboard sends UTC ISO) to naive IST wall
    # time — the same stored form microsite/public bookings use — and check
    # overlap against parsed instants so legacy UTC-stored rows also block.
    try:
        canonical_dt = canonical_appointment_datetime(payload.date_time)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    candidates = await db.appointments.find(
        conflict_candidate_query(user["clinic_id"], doctor_id, canonical_dt),
        {"_id": 0},
    ).to_list(1000)
    if find_appointment_conflict(candidates, canonical_dt, payload.duration_minutes):
        raise HTTPException(status_code=409, detail="This time slot is already booked")

    doctor = await db.users.find_one({"user_id": doctor_id}, {"_id": 0, "password_hash": 0})
    from routes.clinic_plus import resolve_branch_id
    branch_id = await resolve_branch_id(user["clinic_id"], payload.branch_id)
    appointment_id = f"apt_{uuid.uuid4().hex[:12]}"
    doc = {
        "appointment_id": appointment_id,
        "clinic_id": user["clinic_id"],
        "patient_id": payload.patient_id,
        "patient_name": p["name"],
        "patient_phone": p.get("phone", ""),
        "doctor_id": doctor_id,
        "doctor_name": doctor["name"] if doctor else user["name"],
        "date_time": canonical_dt,
        "duration_minutes": payload.duration_minutes,
        "reason": payload.reason,
        "status": "scheduled",
        "type": payload.type,
        "branch_id": branch_id,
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
    branch_id: Optional[str] = None,
    user: dict = Depends(get_current_user),
):
    query = clinic_filter(user)
    start_dt = end_dt = None
    if start and end:
        # Bounds may be UTC ISO (dashboard) or naive IST; compare parsed
        # IST instants. Widen the DB window so legacy UTC-stored rows whose
        # calendar date differs from their IST date are still fetched.
        start_dt = parse_appointment_datetime(start)
        end_dt = parse_appointment_datetime(end)
        if start_dt is None or end_dt is None:
            raise HTTPException(status_code=400, detail="start/end must be ISO format")
        window_start, _ = appointment_window_bounds(start_dt.strftime("%Y-%m-%dT%H:%M:%S"))
        _, window_end = appointment_window_bounds(end_dt.strftime("%Y-%m-%dT%H:%M:%S"))
        query["date_time"] = {"$gte": window_start, "$lte": window_end}
    if doctor_id:
        query["doctor_id"] = doctor_id
    if branch_id:
        from routes.clinic_plus import branch_filter_query
        query.update(await branch_filter_query(user["clinic_id"], branch_id))
    appointments = await db.appointments.find(query, {"_id": 0}).to_list(1000)
    if start_dt is not None:
        appointments = [
            a for a in appointments
            if (dt := parse_appointment_datetime(a.get("date_time"))) is not None
            and start_dt <= dt <= end_dt
        ]
    appointments.sort(key=lambda a: parse_appointment_datetime(a.get("date_time")) or datetime.max)
    return [normalize_appointment_doc(a) for a in appointments]

@api_router.put("/appointments/{appointment_id}/status")
async def update_appointment_status(
    appointment_id: str,
    payload: AppointmentStatusUpdate,
    user: dict = Depends(require_roles("admin", "doctor", "receptionist", "nurse", "super_admin")),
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
async def delete_appointment(appointment_id: str, user: dict = Depends(require_admin_or_doctor)):
    # RBAC: receptionist can cancel via status, but cannot hard-delete.
    res = await db.appointments.delete_one({"appointment_id": appointment_id, "clinic_id": user["clinic_id"]})
    if res.deleted_count == 0:
        raise HTTPException(status_code=404, detail="Appointment not found")
    await log_audit(user, "appointment.delete", "appointment", appointment_id, {})
    return {"ok": True}


# ----------------------- Doctors / Schedules / Slots -----------------------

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

    # Fetch scheduled appointments near that IST date (window covers legacy
    # UTC-stored rows) and block slots by parsed-instant overlap, not by
    # slicing the stored string's HH:MM.
    appts = await db.appointments.find(
        conflict_candidate_query(user["clinic_id"], doctor_id, f"{date}T12:00:00"),
        {"_id": 0},
    ).to_list(1000)
    booked = booked_slots(appts, date, candidates, slot_dur)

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
async def create_walk_in(payload: WalkInCreate, user: dict = Depends(require_front_desk)):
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

    # Clinic-local (IST) queue date, matching _today_iso_bounds / queue board.
    day_start, day_end, today = _today_iso_bounds()
    # Count today's walk-ins for this doctor to assign queue number
    existing_count = await db.appointments.count_documents({
        "clinic_id": user["clinic_id"],
        "doctor_id": doctor_id,
        "type": "walk_in",
        "$or": [
            {"queue_date": today},
            {"queue_date": {"$exists": False},
             "date_time": {"$gte": day_start, "$lte": day_end}},
        ],
    })
    queue_number = existing_count + 1

    from routes.clinic_plus import resolve_branch_id
    branch_id = await resolve_branch_id(user["clinic_id"], payload.branch_id)
    now_iso = datetime.now(timezone.utc).isoformat()
    appointment_id = f"apt_{uuid.uuid4().hex[:12]}"
    doc = {
        "appointment_id": appointment_id,
        "clinic_id": user["clinic_id"],
        "branch_id": branch_id,
        "patient_id": payload.patient_id,
        "patient_name": p["name"],
        "patient_phone": p.get("phone", ""),
        "doctor_id": doctor_id,
        "doctor_name": doctor.get("name") or user["name"],
        # Canonical naive IST wall time, like every other appointment start.
        "date_time": now_ist_naive().strftime("%Y-%m-%dT%H:%M:%S"),
        "duration_minutes": 15,
        "reason": payload.reason,
        "status": "scheduled",
        "type": "walk_in",
        "queue_number": queue_number,
        "queue_status": "waiting",
        "queue_date": today,
        "priority": False,
        "position": await next_queue_position(user["clinic_id"]),
        "checked_in_at": now_iso,
        "checked_in_by": user["user_id"],
        "created_at": now_iso,
    }
    await db.appointments.insert_one(doc)
    doc.pop("_id", None)
    await bump_queue_version(user["clinic_id"])
    await log_audit(user, "queue.check_in", "queue_entry", appointment_id, {
        "patient_id": payload.patient_id, "doctor_id": doctor_id,
        "token_number": queue_number, "source": "walk_in",
    })
    return doc

@api_router.put("/appointments/{appointment_id}/reschedule")
async def reschedule_appointment(
    appointment_id: str,
    payload: RescheduleRequest,
    user: dict = Depends(require_front_desk),
):
    apt = await db.appointments.find_one(
        {"appointment_id": appointment_id, "clinic_id": user["clinic_id"]}, {"_id": 0}
    )
    if not apt:
        raise HTTPException(status_code=404, detail="Appointment not found")
    if apt.get("type") == "walk_in":
        raise HTTPException(status_code=400, detail="Walk-in appointments cannot be rescheduled")

    new_doctor_id = payload.doctor_id or apt["doctor_id"]
    try:
        canonical_dt = canonical_appointment_datetime(payload.date_time)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    # Collision check (skip self) on parsed IST instants, so public/microsite
    # bookings and legacy UTC-stored rows block the slot too.
    candidates = await db.appointments.find(
        conflict_candidate_query(user["clinic_id"], new_doctor_id, canonical_dt),
        {"_id": 0},
    ).to_list(1000)
    duration = payload.duration_minutes or apt.get("duration_minutes") or 30
    if find_appointment_conflict(candidates, canonical_dt, duration,
                                 exclude_appointment_id=appointment_id):
        raise HTTPException(status_code=409, detail="This time slot is already booked")

    update = {
        "date_time": canonical_dt,
        "doctor_id": new_doctor_id,
        "rescheduled_from": normalize_stored_date_time(
            apt.get("rescheduled_from") or apt["date_time"]),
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

@api_router.get("/queue/today")
async def get_today_queue(
    doctor_id: Optional[str] = None,
    branch_id: Optional[str] = None,
    user: dict = Depends(get_current_user),
):
    """Legacy queue read API (kept for older clients / the patient app).
    The live clinic board is `GET /api/queue/board` (see routes/queue.py)."""
    if user["clinic_id"] == "super":
        raise HTTPException(status_code=400, detail="Super admin has no clinic")
    query = queue_today_query(user["clinic_id"], doctor_id)
    if branch_id:
        from routes.clinic_plus import branch_filter_query
        query = {"$and": [query, await branch_filter_query(user["clinic_id"], branch_id)]}

    appts = await db.appointments.find(query, {"_id": 0}).to_list(500)
    for a in appts:
        a["queue_status"] = normalize_queue_status(a.get("queue_status"))

    # Order: active first, then waiting (priority/position aware), then skipped, then completed
    def sort_key(a):
        st = a.get("queue_status", "waiting")
        rank = {"in_consultation": 0, "called": 1, "waiting": 2, "skipped": 3, "completed": 4}.get(st, 5)
        return (rank, queue_sort_key(a))
    appts.sort(key=sort_key)

    now_serving = next((a for a in appts if a.get("queue_status") == "in_consultation"), None)
    if not now_serving:
        now_serving = next((a for a in appts if a.get("queue_status") == "called"), None)
    waiting = [a for a in appts if a.get("queue_status") == "waiting"]
    skipped = [a for a in appts if a.get("queue_status") == "skipped"]
    done = [a for a in appts if a.get("queue_status") == "completed"]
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
async def check_in_appointment(appointment_id: str, user: dict = Depends(require_front_desk)):
    """Mark a scheduled appointment as checked-in (joins the queue as 'waiting')."""
    apt = await db.appointments.find_one(
        {"appointment_id": appointment_id, "clinic_id": user["clinic_id"]}, {"_id": 0}
    )
    if not apt:
        raise HTTPException(status_code=404, detail="Appointment not found")
    if apt.get("status") != "scheduled":
        raise HTTPException(status_code=400, detail="Only scheduled appointments can be checked in")
    now_iso = datetime.now(timezone.utc).isoformat()
    _s, _e, today = _today_iso_bounds()
    await db.appointments.update_one(
        {"appointment_id": appointment_id, "clinic_id": user["clinic_id"]},
        {"$set": {
            "queue_status": "waiting",
            "queue_date": today,
            "position": apt.get("position") or await next_queue_position(user["clinic_id"]),
            "priority": bool(apt.get("priority")),
            "checked_in_at": now_iso,
            "checked_in_by": user["user_id"],
            "queue_updated_at": now_iso,
        }},
    )
    await bump_queue_version(user["clinic_id"])
    await log_audit(user, "queue.check_in", "queue_entry", appointment_id, {
        "patient_id": apt.get("patient_id"), "doctor_id": apt.get("doctor_id"), "source": "appointment",
    })
    return await db.appointments.find_one({"appointment_id": appointment_id}, {"_id": 0})

@api_router.put("/appointments/{appointment_id}/queue-status")
async def set_queue_status(
    appointment_id: str,
    payload: QueueStatusUpdate,
    user: dict = Depends(require_front_desk),
):
    """Legacy direct status setter. Stores the canonical status but answers in the
    legacy vocabulary so existing clients keep working. Prefer the explicit
    /api/queue/{id}/{action} endpoints — they are concurrency-safe and audited."""
    apt = await db.appointments.find_one(
        {"appointment_id": appointment_id, "clinic_id": user["clinic_id"]}, {"_id": 0}
    )
    if not apt:
        raise HTTPException(status_code=404, detail="Appointment not found")
    canonical = normalize_queue_status(payload.queue_status)
    now_iso = datetime.now(timezone.utc).isoformat()
    updates = {"queue_status": canonical, "queue_updated_at": now_iso}
    if canonical == "completed":
        updates["status"] = "completed"
        updates["completed_at"] = now_iso
    elif canonical == "in_consultation":
        updates["serving_started_at"] = now_iso
        updates["consultation_started_at"] = now_iso
    elif canonical == "called":
        updates["called_at"] = now_iso
    elif canonical == "skipped":
        updates["skipped_at"] = now_iso
    elif canonical == "cancelled":
        updates["cancelled_at"] = now_iso
        updates["status"] = "cancelled"
    await db.appointments.update_one(
        {"appointment_id": appointment_id, "clinic_id": user["clinic_id"]},
        {"$set": updates},
    )
    await bump_queue_version(user["clinic_id"])
    await log_audit(user, f"queue.set_status.{canonical}", "queue_entry", appointment_id, {
        "patient_id": apt.get("patient_id"),
    })
    fresh = await db.appointments.find_one({"appointment_id": appointment_id}, {"_id": 0})
    fresh["queue_status"] = legacy_queue_status(fresh.get("queue_status"))
    return fresh

@api_router.post("/queue/call-next-legacy")
async def call_next_in_queue(
    doctor_id: str = Query(...),
    user: dict = Depends(get_current_user),
):
    """DEPRECATED legacy behaviour: completes the current consultation and promotes
    the next waiting patient in one click. Superseded by POST /api/queue/call-next
    (which never auto-completes) — kept only so older clients don't break."""
    if user["clinic_id"] == "super":
        raise HTTPException(status_code=400, detail="Super admin has no clinic")
    now_iso = datetime.now(timezone.utc).isoformat()

    # 1) Finish current consultation (if any)
    current = await db.appointments.find_one({
        **queue_today_query(user["clinic_id"], doctor_id),
        "queue_status": {"$in": ["in_consultation", "called"]},
    }, {"_id": 0})
    if current:
        await db.appointments.update_one(
            {"appointment_id": current["appointment_id"]},
            {"$set": {"queue_status": "completed", "status": "completed", "completed_at": now_iso}},
        )
        current["queue_status"] = legacy_queue_status(current.get("queue_status"))

    # 2) Promote the next waiting patient (priority/position aware)
    waiting = await db.appointments.find({
        **queue_today_query(user["clinic_id"], doctor_id),
        "queue_status": "waiting",
    }, {"_id": 0}).to_list(500)
    await bump_queue_version(user["clinic_id"])
    if not waiting:
        return {"now_serving": None, "previous_done": current}

    waiting.sort(key=queue_sort_key)
    nxt = waiting[0]
    await db.appointments.update_one(
        {"appointment_id": nxt["appointment_id"]},
        {"$set": {
            "queue_status": "in_consultation",
            "serving_started_at": now_iso,
            "consultation_started_at": now_iso,
        }},
    )
    nxt = await db.appointments.find_one({"appointment_id": nxt["appointment_id"]}, {"_id": 0})
    nxt["queue_status"] = legacy_queue_status(nxt.get("queue_status"))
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
    await require_plan_feature(user["clinic_id"], "revenue_analytics")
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



@api_router.post("/appointments/sms-reminder")
async def send_sms_reminder(payload: SMSReminderRequest, user: dict = Depends(require_front_desk)):
    apt = await db.appointments.find_one({"appointment_id": payload.appointment_id, "clinic_id": user["clinic_id"]}, {"_id": 0})
    if not apt:
        raise HTTPException(status_code=404, detail="Appointment not found")

    # Pro-plan gate: SMS reminders are a Pro feature
    ent = await require_plan_feature(user["clinic_id"], "sms_reminders")

    # Build template variables. Receptionist/clinic must define matching DLT template.
    clinic = await db.clinics.find_one({"clinic_id": user["clinic_id"]}, {"_id": 0}) or {}
    apt_dt = apt.get("date_time", "")
    # Parse to IST wall time (legacy rows may be UTC ISO) before formatting.
    dt = parse_appointment_datetime(apt_dt)
    time_str = dt.strftime("%I:%M %p, %d %b") if dt else apt_dt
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
        "plan": ent.get("plan", ""),
    }

