"""Queue engine v2 — one queue, two views (Reception + Doctor).

Design notes
------------
* Queue entries live on the existing `appointments` collection (no duplicate system).
  A queue entry = an appointment document that has a `queue_status`.
* Canonical lifecycle: waiting → called → in_consultation → completed,
  plus `skipped` (recallable) and `cancelled`. Legacy values (`in_progress`, `done`)
  are still accepted and are mapped on read/write — see core.normalize_queue_status.
* Every transition is a single atomic `find_one_and_update` guarded by the allowed
  source statuses, so two users clicking CALL NEXT can never grab the same patient.
* Consultation completion is purely clinical: it never touches invoice or payment state.
  Billing is derived separately (`billing_pending` on the board).
* Realtime: every mutation bumps `db.queue_versions[clinic_id].version`; `/api/queue/stream`
  is an SSE endpoint that pushes a fresh board whenever that counter changes.
"""
from core import *
from datetime import datetime, timezone
from fastapi import HTTPException, Depends, Query, Request
from fastapi.responses import StreamingResponse
from pymongo import ReturnDocument
from typing import Optional, List
import asyncio
import json
import uuid


# ----------------------- helpers -----------------------

async def _entry(clinic_id: str, appointment_id: str) -> dict:
    doc = await db.appointments.find_one(
        {"appointment_id": appointment_id, "clinic_id": clinic_id}, {"_id": 0}
    )
    if not doc:
        raise HTTPException(status_code=404, detail="Queue entry not found")
    return doc


async def _transition(
    user: dict,
    appointment_id: str,
    allowed_from: List[str],
    updates: dict,
    action: str,
    meta: Optional[dict] = None,
) -> dict:
    """Atomically move a queue entry between statuses.

    Returns the updated document. Raises 409 when the entry is no longer in one of
    `allowed_from` (i.e. another user already acted on it)."""
    clinic_id = user["clinic_id"]
    updated = await db.appointments.find_one_and_update(
        {
            "appointment_id": appointment_id,
            "clinic_id": clinic_id,
            "queue_status": {"$in": allowed_from},
        },
        {"$set": {**updates, "queue_updated_at": datetime.now(timezone.utc).isoformat()}},
        projection={"_id": 0},
        return_document=ReturnDocument.AFTER,
    )
    if not updated:
        current = await _entry(clinic_id, appointment_id)
        raise HTTPException(
            status_code=409,
            detail=f"Patient is already '{current.get('queue_status')}' — action not allowed. Refresh the queue.",
        )
    await bump_queue_version(clinic_id)
    await log_audit(user, action, "queue_entry", appointment_id, {
        "patient_id": updated.get("patient_id"),
        "doctor_id": updated.get("doctor_id"),
        "queue_status": updated.get("queue_status"),
        **(meta or {}),
    })
    return updated


async def _billing_state(clinic_id: str, entries: List[dict]) -> dict:
    """Map appointment_id → invoice summary for today's completed consultations."""
    visit_ids = [e.get("visit_id") for e in entries if e.get("visit_id")]
    apt_ids = [e["appointment_id"] for e in entries]
    invoices = await db.invoices.find(
        {
            "clinic_id": clinic_id,
            "status": {"$ne": "cancelled"},
            "$or": [
                {"appointment_id": {"$in": apt_ids}},
                {"visit_id": {"$in": visit_ids}} if visit_ids else {"appointment_id": {"$in": apt_ids}},
            ],
        },
        {"_id": 0, "invoice_id": 1, "appointment_id": 1, "visit_id": 1, "status": 1,
         "total": 1, "amount": 1, "paid_amount": 1, "balance_due": 1},
    ).to_list(500)
    by_apt = {}
    for inv in invoices:
        key = inv.get("appointment_id")
        if not key and inv.get("visit_id"):
            key = next((e["appointment_id"] for e in entries if e.get("visit_id") == inv["visit_id"]), None)
        if not key:
            continue
        prev = by_apt.get(key)
        # Prefer the unsettled invoice so the board surfaces what still needs collecting
        if prev is None or (prev.get("status") == "paid" and inv.get("status") != "paid"):
            by_apt[key] = inv
    return by_apt


def _shape(entry: dict, invoice: Optional[dict] = None) -> dict:
    """Public shape of a queue entry (keeps appointment fields, adds queue metadata)."""
    total = float((invoice or {}).get("total", (invoice or {}).get("amount", 0)) or 0)
    paid = float((invoice or {}).get("paid_amount", 0) or 0)
    return {
        "appointment_id": entry["appointment_id"],
        "clinic_id": entry["clinic_id"],
        "branch_id": entry.get("branch_id"),
        "visit_id": entry.get("visit_id"),
        "patient_id": entry.get("patient_id"),
        "patient_name": entry.get("patient_name"),
        "patient_phone": entry.get("patient_phone"),
        "doctor_id": entry.get("doctor_id"),
        "doctor_name": entry.get("doctor_name"),
        "token_number": entry.get("queue_number"),
        "queue_number": entry.get("queue_number"),
        "queue_date": entry.get("queue_date"),
        "queue_status": entry.get("queue_status"),
        "priority": bool(entry.get("priority")),
        "position": entry.get("position"),
        "type": entry.get("type"),
        "reason": entry.get("reason"),
        "date_time": entry.get("date_time"),
        "checked_in_at": entry.get("checked_in_at"),
        "called_at": entry.get("called_at"),
        "consultation_started_at": entry.get("consultation_started_at"),
        "completed_at": entry.get("completed_at"),
        "skipped_at": entry.get("skipped_at"),
        "cancelled_at": entry.get("cancelled_at"),
        "invoice": {
            "invoice_id": invoice.get("invoice_id"),
            "status": invoice.get("status"),
            "total": total,
            "paid_amount": paid,
            "balance_due": float(invoice.get("balance_due", max(total - paid, 0)) or 0),
        } if invoice else None,
    }


# ----------------------- board -----------------------

@api_router.get("/queue/board")
async def queue_board(
    doctor_id: Optional[str] = None,
    scope: str = Query("doctor", pattern="^(doctor|clinic)$"),
    branch_id: Optional[str] = None,
    user: dict = Depends(get_current_user),
):
    """Single source of truth for both views.

    * `scope=doctor` (+doctor_id) → that doctor's queue (doctor view)
    * `scope=clinic` → every doctor's entries for today (reception view)
    """
    if user["clinic_id"] == "super":
        raise HTTPException(status_code=400, detail="Super admin has no clinic")
    clinic_id = user["clinic_id"]
    effective_doctor = doctor_id if scope == "doctor" else None
    if scope == "doctor" and not effective_doctor and user.get("role") == "doctor":
        effective_doctor = user["user_id"]

    board_query = queue_today_query(clinic_id, effective_doctor)
    if branch_id:
        from routes.clinic_plus import branch_filter_query
        board_query = {"$and": [board_query, await branch_filter_query(clinic_id, branch_id)]}
    entries = await db.appointments.find(board_query, {"_id": 0}).to_list(500)
    for e in entries:
        e["queue_status"] = normalize_queue_status(e.get("queue_status"))
    entries.sort(key=queue_sort_key)

    inv_by_apt = await _billing_state(clinic_id, entries)
    shaped = [_shape(e, inv_by_apt.get(e["appointment_id"])) for e in entries]

    def by_status(*statuses):
        return [s for s in shaped if s["queue_status"] in statuses]

    completed = by_status("completed")
    billing_pending = [
        s for s in completed
        if not s["invoice"] or s["invoice"]["status"] in ("draft", "unpaid", "partial", "partially_paid")
    ]
    in_consultation = by_status("in_consultation")
    called = by_status("called")
    return {
        "scope": scope,
        "branch_id": branch_id,
        "doctor_id": effective_doctor,
        "queue_date": _today_iso_bounds()[2],
        "version": await get_queue_version(clinic_id),
        "current": (in_consultation[0] if in_consultation else (called[0] if called else None)),
        "waiting": by_status("waiting"),
        "called": called,
        "in_consultation": in_consultation,
        "completed": completed,
        "skipped": by_status("skipped"),
        "cancelled": by_status("cancelled"),
        "billing_pending": billing_pending,
        "counts": {
            "waiting": len(by_status("waiting")),
            "called": len(called),
            "in_consultation": len(in_consultation),
            "completed": len(completed),
            "skipped": len(by_status("skipped")),
            "cancelled": len(by_status("cancelled")),
            "billing_pending": len(billing_pending),
        },
    }


@api_router.get("/queue/version")
async def queue_version(user: dict = Depends(get_current_user)):
    """Cheap polling fallback when SSE is unavailable (proxy buffering etc.)."""
    return {"version": await get_queue_version(user["clinic_id"])}


@api_router.get("/queue/stream")
async def queue_stream(
    request: Request,
    doctor_id: Optional[str] = None,
    scope: str = Query("doctor", pattern="^(doctor|clinic)$"),
    branch_id: Optional[str] = None,
    user: dict = Depends(get_current_user),
):
    """Server-Sent Events stream — pushes the full board whenever the clinic's queue
    revision changes, plus a heartbeat so proxies keep the connection open."""
    clinic_id = user["clinic_id"]
    if clinic_id == "super":
        raise HTTPException(status_code=400, detail="Super admin has no clinic")

    async def event_gen():
        last_version = -1
        ticks = 0
        # Streams are capped so proxy/app restarts are never blocked by an open
        # connection; the browser's EventSource reconnects automatically.
        max_ticks = int(120 / 1.5)
        try:
            yield "retry: 3000\n\n"
            while ticks < max_ticks:
                if await request.is_disconnected():
                    break
                version = await get_queue_version(clinic_id)
                if version != last_version:
                    last_version = version
                    board = await queue_board(doctor_id=doctor_id, scope=scope, branch_id=branch_id, user=user)
                    yield f"event: board\ndata: {json.dumps(board, default=str)}\n\n"
                elif ticks % 10 == 0:
                    yield f": ping {datetime.now(timezone.utc).isoformat()}\n\n"
                ticks += 1
                await asyncio.sleep(1.5)
        except asyncio.CancelledError:  # client went away
            return

    return StreamingResponse(
        event_gen(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache, no-transform",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


# ----------------------- reception: preparation -----------------------

@api_router.post("/queue/check-in")
async def queue_check_in(payload: QueueCheckIn, user: dict = Depends(require_front_desk)):
    """Reception check-in — creates a walk-in queue entry with a token.

    Works for both clinic workflows: register → queue → doctor → billing, and
    register → billing → queue → doctor (billing is independent of the queue)."""
    clinic_id = user["clinic_id"]
    if clinic_id == "super":
        raise HTTPException(status_code=400, detail="Super admin has no clinic")
    patient = await db.patients.find_one({"patient_id": payload.patient_id, "clinic_id": clinic_id}, {"_id": 0})
    if not patient:
        raise HTTPException(status_code=404, detail="Patient not found")

    doctor_id = payload.doctor_id or (user["user_id"] if user.get("role") == "doctor" else None)
    if not doctor_id:
        first_doc = await db.users.find_one({"clinic_id": clinic_id, "role": {"$in": ["doctor", "admin"]}}, {"_id": 0})
        doctor_id = (first_doc or {}).get("user_id")
    doctor = await db.users.find_one({"user_id": doctor_id, "clinic_id": clinic_id}, {"_id": 0, "password_hash": 0})
    if not doctor:
        raise HTTPException(status_code=404, detail="Doctor not found")

    _start, _end, today = _today_iso_bounds()
    token = await db.queue_token_counters.find_one_and_update(
        {"clinic_id": clinic_id, "doctor_id": doctor_id, "date": today},
        {"$inc": {"counter": 1}},
        upsert=True,
        return_document=ReturnDocument.AFTER,
    )
    token_number = int((token or {}).get("counter") or 1)

    from routes.clinic_plus import resolve_branch_id
    branch_id = await resolve_branch_id(clinic_id, payload.branch_id)
    now_iso = datetime.now(timezone.utc).isoformat()
    doc = {
        "appointment_id": f"apt_{uuid.uuid4().hex[:12]}",
        "clinic_id": clinic_id,
        "branch_id": branch_id,
        "patient_id": payload.patient_id,
        "patient_name": patient["name"],
        "patient_phone": patient.get("phone", ""),
        "doctor_id": doctor_id,
        "doctor_name": doctor.get("name"),
        # Canonical naive IST wall time, like every other appointment start.
        "date_time": now_ist_naive().strftime("%Y-%m-%dT%H:%M:%S"),
        "duration_minutes": 15,
        "reason": payload.reason or "",
        "status": "scheduled",
        "type": "walk_in",
        "queue_number": token_number,
        "queue_status": "waiting",
        "queue_date": today,
        "priority": bool(payload.priority),
        "position": await next_queue_position(clinic_id),
        "checked_in_at": now_iso,
        "checked_in_by": user["user_id"],
        "created_at": now_iso,
    }
    await db.appointments.insert_one(doc)
    doc.pop("_id", None)
    await bump_queue_version(clinic_id)
    await log_audit(user, "queue.check_in", "queue_entry", doc["appointment_id"], {
        "patient_id": payload.patient_id, "doctor_id": doctor_id, "token_number": token_number,
        "priority": bool(payload.priority),
    })
    return _shape(doc)


@api_router.post("/queue/{appointment_id}/assign-doctor")
async def queue_assign_doctor(
    appointment_id: str,
    payload: QueueAssignDoctor,
    user: dict = Depends(require_queue_manage),
):
    """Fix a wrong doctor assignment / move a patient to an available doctor."""
    doctor = await db.users.find_one(
        {"user_id": payload.doctor_id, "clinic_id": user["clinic_id"]}, {"_id": 0, "password_hash": 0}
    )
    if not doctor:
        raise HTTPException(status_code=404, detail="Doctor not found")
    updated = await _transition(
        user, appointment_id,
        allowed_from=["waiting", "called", "skipped"],
        updates={"doctor_id": payload.doctor_id, "doctor_name": doctor.get("name")},
        action="queue.assign_doctor",
        meta={"new_doctor_id": payload.doctor_id},
    )
    return _shape(updated)


@api_router.post("/queue/{appointment_id}/priority")
async def queue_set_priority(
    appointment_id: str,
    payload: QueuePriorityUpdate,
    user: dict = Depends(require_queue_manage),
):
    """Authorized priority flag (emergency / elderly / infant)."""
    updated = await _transition(
        user, appointment_id,
        allowed_from=["waiting", "called", "skipped"],
        updates={"priority": bool(payload.priority), "priority_reason": payload.reason},
        action="queue.set_priority",
        meta={"priority": bool(payload.priority), "reason": payload.reason},
    )
    return _shape(updated)


@api_router.post("/queue/reorder")
async def queue_reorder(payload: QueueReorder, user: dict = Depends(require_queue_manage)):
    """Authorized reordering — positions are rewritten in the given order."""
    clinic_id = user["clinic_id"]
    for idx, apt_id in enumerate(payload.appointment_ids, start=1):
        await db.appointments.update_one(
            {"appointment_id": apt_id, "clinic_id": clinic_id},
            {"$set": {"position": idx, "queue_updated_at": datetime.now(timezone.utc).isoformat()}},
        )
    await bump_queue_version(clinic_id)
    await log_audit(user, "queue.reorder", "queue", clinic_id, {"order": payload.appointment_ids})
    return {"ok": True, "count": len(payload.appointment_ids)}


# ----------------------- doctor: consultation flow -----------------------

@api_router.post("/queue/call-next")
async def queue_call_next(
    doctor_id: Optional[str] = None,
    user: dict = Depends(require_queue_control),
):
    """Call the next patient. Does NOT complete the current consultation —
    COMPLETE CONSULTATION is an explicit, separate action."""
    clinic_id = user["clinic_id"]
    if clinic_id == "super":
        raise HTTPException(status_code=400, detail="Super admin has no clinic")
    target_doctor = doctor_id or user["user_id"]

    already_called = await db.appointments.find_one(
        {**queue_today_query(clinic_id, target_doctor), "queue_status": {"$in": ["called", "in_progress"]}},
        {"_id": 0, "appointment_id": 1, "patient_name": 1, "queue_status": 1},
    )
    if already_called and normalize_queue_status(already_called.get("queue_status")) == "called":
        raise HTTPException(
            status_code=409,
            detail=f"{already_called.get('patient_name')} is already called — start or skip them first.",
        )

    waiting = await db.appointments.find(
        {**queue_today_query(clinic_id, target_doctor), "queue_status": "waiting"}, {"_id": 0}
    ).to_list(500)
    waiting.sort(key=queue_sort_key)
    now_iso = datetime.now(timezone.utc).isoformat()

    for candidate in waiting:
        claimed = await db.appointments.find_one_and_update(
            {
                "appointment_id": candidate["appointment_id"],
                "clinic_id": clinic_id,
                "queue_status": "waiting",  # concurrency guard: only one caller wins
            },
            {"$set": {
                "queue_status": "called",
                "called_at": now_iso,
                "called_by": user["user_id"],
                "queue_updated_at": now_iso,
            }},
            projection={"_id": 0},
            return_document=ReturnDocument.AFTER,
        )
        if claimed:
            await bump_queue_version(clinic_id)
            await log_audit(user, "queue.call_next", "queue_entry", claimed["appointment_id"], {
                "patient_id": claimed.get("patient_id"), "doctor_id": target_doctor,
            })
            return {"called": _shape(claimed), "queue_empty": False}

    return {"called": None, "queue_empty": True}


@api_router.post("/queue/{appointment_id}/call")
async def queue_call(appointment_id: str, user: dict = Depends(require_queue_control)):
    """Call a specific patient out of order (or re-announce a called patient)."""
    updated = await _transition(
        user, appointment_id,
        allowed_from=["waiting", "skipped", "called"],
        updates={
            "queue_status": "called",
            "called_at": datetime.now(timezone.utc).isoformat(),
            "called_by": user["user_id"],
        },
        action="queue.call",
    )
    return _shape(updated)


@api_router.post("/queue/{appointment_id}/start")
async def queue_start_consultation(appointment_id: str, user: dict = Depends(require_queue_control)):
    """called → in_consultation. Opens (or reuses) the visit for this encounter."""
    clinic_id = user["clinic_id"]
    entry = await _entry(clinic_id, appointment_id)
    now_iso = datetime.now(timezone.utc).isoformat()

    visit_id = entry.get("visit_id")
    if not visit_id:
        visit_id = f"vis_{uuid.uuid4().hex[:12]}"
        await db.visits.insert_one({
            "visit_id": visit_id,
            "clinic_id": clinic_id,
            "appointment_id": appointment_id,
            "patient_id": entry.get("patient_id"),
            "patient_name": entry.get("patient_name"),
            "doctor_id": entry.get("doctor_id"),
            "doctor_name": entry.get("doctor_name"),
            "symptoms": entry.get("reason") or "",
            "diagnosis": "",
            "prescription": "",
            "fee": 0,
            "status": "open",
            "started_at": now_iso,
            "created_at": now_iso,
        })

    updated = await _transition(
        user, appointment_id,
        allowed_from=["called", "waiting"],
        updates={
            "queue_status": "in_consultation",
            "consultation_started_at": now_iso,
            "serving_started_at": now_iso,  # legacy field kept in sync
            "visit_id": visit_id,
        },
        action="queue.start_consultation",
        meta={"visit_id": visit_id},
    )
    return _shape(updated)


@api_router.post("/queue/{appointment_id}/complete")
async def queue_complete_consultation(appointment_id: str, user: dict = Depends(require_queue_control)):
    """in_consultation → completed.

    Clinical completion only: the invoice/payment state is deliberately untouched,
    the patient simply moves to the reception 'billing pending' list."""
    now_iso = datetime.now(timezone.utc).isoformat()
    updated = await _transition(
        user, appointment_id,
        allowed_from=["in_consultation", "called"],
        updates={
            "queue_status": "completed",
            "completed_at": now_iso,
            "status": "completed",  # appointment lifecycle (analytics)
        },
        action="queue.complete_consultation",
    )
    if updated.get("visit_id"):
        await db.visits.update_one(
            {"visit_id": updated["visit_id"], "clinic_id": user["clinic_id"]},
            {"$set": {"status": "consultation_done", "consultation_completed_at": now_iso}},
        )
    inv_map = await _billing_state(user["clinic_id"], [updated])
    return _shape(updated, inv_map.get(appointment_id))


@api_router.post("/queue/{appointment_id}/skip")
async def queue_skip(appointment_id: str, user: dict = Depends(require_queue_control)):
    """Patient not present — stays in the system and can be recalled."""
    updated = await _transition(
        user, appointment_id,
        allowed_from=["waiting", "called"],
        updates={"queue_status": "skipped", "skipped_at": datetime.now(timezone.utc).isoformat()},
        action="queue.skip",
    )
    return _shape(updated)


@api_router.post("/queue/{appointment_id}/recall")
async def queue_recall(appointment_id: str, user: dict = Depends(require_queue_control)):
    """Bring a skipped patient back — they are called immediately."""
    updated = await _transition(
        user, appointment_id,
        allowed_from=["skipped", "waiting"],
        updates={
            "queue_status": "called",
            "called_at": datetime.now(timezone.utc).isoformat(),
            "called_by": user["user_id"],
            "recalled_at": datetime.now(timezone.utc).isoformat(),
        },
        action="queue.recall",
    )
    return _shape(updated)


@api_router.post("/queue/{appointment_id}/requeue")
async def queue_requeue(appointment_id: str, user: dict = Depends(require_front_desk)):
    """Send a skipped/called patient back to the waiting list (reception-friendly)."""
    updated = await _transition(
        user, appointment_id,
        allowed_from=["skipped", "called"],
        updates={"queue_status": "waiting", "position": await next_queue_position(user["clinic_id"])},
        action="queue.requeue",
    )
    return _shape(updated)


@api_router.post("/queue/{appointment_id}/cancel")
async def queue_cancel(appointment_id: str, user: dict = Depends(require_front_desk)):
    """Patient left / appointment cancelled. Terminal, but the record is preserved."""
    updated = await _transition(
        user, appointment_id,
        allowed_from=["waiting", "called", "in_consultation", "skipped"],
        updates={
            "queue_status": "cancelled",
            "cancelled_at": datetime.now(timezone.utc).isoformat(),
            "status": "cancelled",
        },
        action="queue.cancel",
    )
    return _shape(updated)
