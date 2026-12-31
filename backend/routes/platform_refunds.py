"""Control panel — subscription payments and refunds (full / partial, gateway-backed)."""
from core import *  # noqa: F403
from routes.platform_admin import (
    padmin_router,
    get_platform_admin,
    log_admin_action,
    send_owner_alert,
    RefundRequest,
)

from datetime import datetime, timezone, timedelta
from fastapi import HTTPException, Depends, Request, Query
from typing import Optional
import uuid
import asyncio
import hmac
import hashlib
import razorpay
import re
from pymongo import ReturnDocument
from pymongo.errors import DuplicateKeyError

# Refund status vocabulary used identically on every screen
REFUND_OPEN = ("processing", "pending")
REFUND_COUNTED = ("processing", "pending", "completed")
REFUND_TERMINAL = ("completed", "failed")


def _iso(dt: datetime) -> str:
    return dt.isoformat()


async def _reserve_refund(session_id: str, amount: float, amount_paid: float) -> bool:
    """Atomically reserve `amount` against the payment (High 13).

    The check-then-insert in the handler let two concurrent refunds both
    pass the balance check. Instead the payment row carries a
    refund_reserved_amount counter and reservation is ONE conditional
    $inc: it only applies while reserved + amount <= amount paid, so
    concurrent requests serialise on that document. Legacy payments
    (no counter yet) are seeded once from the counted refunds; the
    conditional $inc still decides between racing seeders. A crash
    between reserve and insert leaks the reservation (fail-closed:
    blocks further refunds rather than double-paying)."""
    already = await _refunded_amount(session_id)
    await db.payment_transactions.update_one(
        {"session_id": session_id, "refund_reserved_amount": {"$exists": False}},
        {"$set": {"refund_reserved_amount": already}},
    )
    claimed = await db.payment_transactions.find_one_and_update(
        {"session_id": session_id, "payment_status": "paid",
         "$expr": {"$lte": [
             {"$add": [{"$ifNull": ["$refund_reserved_amount", 0]}, amount]},
             amount_paid + 0.005]}},  # float tolerance, amounts are 2dp
        {"$inc": {"refund_reserved_amount": amount}},
        return_document=ReturnDocument.AFTER,
    )
    return claimed is not None


async def _release_refund_reservation(session_id: str, amount: float) -> None:
    """Give a reservation back. Call ONLY on a guarded transition into
    failed (or a duplicate-insert rollback) so it can never run twice
    for the same refund and free balance a completed refund consumed."""
    await db.payment_transactions.update_one(
        {"session_id": session_id},
        {"$inc": {"refund_reserved_amount": -amount}},
    )


async def _refunded_amount(session_id: str) -> float:
    rows = await db.subscription_refunds.aggregate([
        {"$match": {"payment_session_id": session_id, "status": {"$in": list(REFUND_COUNTED)}}},
        {"$group": {"_id": None, "total": {"$sum": "$amount"}}},
    ]).to_list(1)
    return float(rows[0]["total"]) if rows else 0.0


# ----------------------- Payments -----------------------
@padmin_router.get("/payments")
async def padmin_payments(
    clinic_id: Optional[str] = Query(None),
    status: Optional[str] = Query(None, description="paid | failed | initiated | expired"),
    provider: Optional[str] = Query(None),
    q: Optional[str] = Query(None),
    skip: int = Query(0, ge=0),
    limit: int = Query(100, ge=1, le=500),
    admin: dict = Depends(get_platform_admin),
):
    query: dict = {}
    if clinic_id:
        query["clinic_id"] = clinic_id
    if status:
        query["payment_status"] = status
    if provider:
        query["provider"] = provider
    if q:
        rx = {"$regex": re.escape(q.strip()), "$options": "i"}
        query["$or"] = [{"session_id": rx}, {"payment_id": rx}, {"user_email": rx},
                        {"transaction_reference": rx}, {"clinic_id": rx}]
    total = await db.payment_transactions.count_documents(query)
    items = await db.payment_transactions.find(query, {"_id": 0}).sort("created_at", -1)\
        .skip(skip).limit(limit).to_list(limit)
    clinic_ids = list({i.get("clinic_id") for i in items if i.get("clinic_id")})
    names = {c["clinic_id"]: c.get("name") for c in await db.clinics.find(
        {"clinic_id": {"$in": clinic_ids}}, {"_id": 0, "clinic_id": 1, "name": 1}).to_list(len(clinic_ids) + 1)}
    session_ids = [i.get("session_id") for i in items]
    refund_rows = await db.subscription_refunds.aggregate([
        {"$match": {"payment_session_id": {"$in": session_ids}, "status": {"$in": list(REFUND_COUNTED)}}},
        {"$group": {"_id": "$payment_session_id", "total": {"$sum": "$amount"}}},
    ]).to_list(len(session_ids) + 1)
    refunded = {r["_id"]: float(r["total"]) for r in refund_rows}
    for i in items:
        amount = float(i.get("amount", 0) or 0)
        i["clinic_name"] = names.get(i.get("clinic_id"))
        i["refunded_amount"] = round(refunded.get(i.get("session_id"), 0.0), 2)
        i["refundable_amount"] = round(max(0.0, amount - i["refunded_amount"]), 2)
        i["refundable"] = bool(i.get("payment_status") == "paid" and i["refundable_amount"] > 0)
    return {"items": items, "total": total, "skip": skip, "limit": limit}


# ----------------------- Refunds -----------------------
@padmin_router.get("/refunds")
async def padmin_refunds(
    status: Optional[str] = Query(None),
    clinic_id: Optional[str] = Query(None),
    q: Optional[str] = Query(None),
    skip: int = Query(0, ge=0),
    limit: int = Query(100, ge=1, le=500),
    admin: dict = Depends(get_platform_admin),
):
    query: dict = {}
    if status:
        query["status"] = status
    if clinic_id:
        query["clinic_id"] = clinic_id
    if q:
        rx = {"$regex": re.escape(q.strip()), "$options": "i"}
        query["$or"] = [{"clinic_name": rx}, {"reason": rx}, {"admin_email": rx},
                        {"refund_id": rx}, {"gateway_refund_id": rx}]
    total = await db.subscription_refunds.count_documents(query)
    items = await db.subscription_refunds.find(query, {"_id": 0}).sort("created_at", -1)\
        .skip(skip).limit(limit).to_list(limit)
    return {"items": items, "total": total, "skip": skip, "limit": limit}


@padmin_router.post("/payments/{session_id}/refund")
async def padmin_refund_payment(session_id: str, body: RefundRequest, request: Request,
                                admin: dict = Depends(get_platform_admin)):
    """Refund a subscription payment, in full or in part.

    Duplicate-proof: the refund row is claimed in Mongo (unique idempotency key +
    a refundable-balance check) *before* the gateway is called, so a repeated
    click can never send money twice. A refund never changes the clinic's plan —
    cancelling or shortening a plan stays a separate, deliberate action.
    """
    txn = await db.payment_transactions.find_one({"session_id": session_id}, {"_id": 0})
    if not txn:
        raise HTTPException(status_code=404, detail="Payment not found")
    if txn.get("payment_status") != "paid":
        raise HTTPException(status_code=400, detail="Only a paid payment can be refunded")

    # Idempotent replay: same key returns the original refund untouched,
    # before any balance is reserved again.
    if body.idempotency_key:
        existing = await db.subscription_refunds.find_one(
            {"idempotency_key": body.idempotency_key}, {"_id": 0})
        if existing:
            if existing.get("payment_session_id") != session_id:
                raise HTTPException(status_code=409,
                                    detail="Idempotency key already used for another payment")
            return {"ok": True, "duplicate": True, "refund": existing}

    amount_paid = round(float(txn.get("amount", 0) or 0), 2)
    already = await _refunded_amount(session_id)
    refundable = round(amount_paid - already, 2)
    if refundable <= 0:
        raise HTTPException(status_code=409, detail="This payment has already been fully refunded")
    amount = round(float(body.amount), 2) if body.amount else refundable
    if amount <= 0:
        raise HTTPException(status_code=400, detail="Refund amount must be positive")
    if amount > refundable:
        raise HTTPException(
            status_code=400,
            detail=f"Only ₹{refundable:,.2f} is left to refund on this payment",
        )

    provider = txn.get("provider", "stripe")
    gateway_payment_id = txn.get("payment_id")
    gateway_backed = bool(provider == "razorpay" and gateway_payment_id and razorpay_client)
    mode = "gateway" if gateway_backed else "manual_book"

    clinic = await db.clinics.find_one({"clinic_id": txn.get("clinic_id")}, {"_id": 0, "name": 1})
    now = datetime.now(timezone.utc)
    refund_id = f"ref_{uuid.uuid4().hex[:12]}"
    doc = {
        "refund_id": refund_id,
        "payment_session_id": session_id,
        "payment_id": gateway_payment_id,
        "provider": provider,
        "mode": mode,
        "clinic_id": txn.get("clinic_id"),
        "clinic_name": (clinic or {}).get("name"),
        "amount": amount,
        "currency": txn.get("currency", "inr"),
        "payment_amount": amount_paid,
        "is_partial": amount < amount_paid,
        "reason": body.reason,
        "status": "processing" if gateway_backed else "completed",
        "admin_id": admin.get("user_id"),
        "admin_email": admin.get("email"),
        "idempotency_key": body.idempotency_key or f"{session_id}:{refund_id}",
        "created_at": _iso(now),
    }
    if not gateway_backed:
        doc["completed_at"] = _iso(now)
        doc["note"] = (
            "Recorded for the books only — this payment has no gateway reference, "
            "so the money must be returned outside the app."
        )
    # Atomic reservation BEFORE insert/gateway: this, not the balance
    # check above, is what stops concurrent refunds over-refunding.
    if not await _reserve_refund(session_id, amount, amount_paid):
        raise HTTPException(status_code=409,
                            detail="This payment has already been fully refunded")
    try:
        await db.subscription_refunds.insert_one(dict(doc))
    except DuplicateKeyError:
        await _release_refund_reservation(session_id, amount)
        existing = await db.subscription_refunds.find_one(
            {"idempotency_key": doc["idempotency_key"]}, {"_id": 0})
        return {"ok": True, "duplicate": True, "refund": existing}
    except Exception:
        await _release_refund_reservation(session_id, amount)
        raise

    if gateway_backed:
        try:
            gw = await asyncio.to_thread(
                razorpay_client.payment.refund,
                gateway_payment_id,
                {
                    "amount": int(round(amount * 100)),
                    "speed": "normal",
                    "notes": {"reason": body.reason[:200], "refund_id": refund_id,
                              "clinic_id": txn.get("clinic_id") or ""},
                },
            )
            gw_status = (gw or {}).get("status", "pending")
            status = "completed" if gw_status == "processed" else "pending"
            update = {
                "status": status,
                "gateway_refund_id": (gw or {}).get("id"),
                "gateway_status": gw_status,
                "gateway_response": {k: gw.get(k) for k in ("id", "status", "amount", "speed_processed")
                                     if isinstance(gw, dict) and k in gw},
                "updated_at": _iso(datetime.now(timezone.utc)),
            }
            if status == "completed":
                update["completed_at"] = _iso(datetime.now(timezone.utc))
            # Guarded: only a still-open refund may move; a terminal
            # state already recorded (e.g. by webhook) is never flipped.
            await db.subscription_refunds.update_one(
                {"refund_id": refund_id, "status": {"$in": list(REFUND_OPEN)}},
                {"$set": update})
            doc.update(update)
        except Exception as e:
            message = str(e)[:500]
            logger.error(f"Razorpay refund failed for {gateway_payment_id}: {message}")
            failed = await db.subscription_refunds.update_one(
                {"refund_id": refund_id, "status": {"$in": list(REFUND_OPEN)}},
                {"$set": {"status": "failed", "failure_reason": message,
                          "updated_at": _iso(datetime.now(timezone.utc))}},
            )
            if failed.modified_count:
                await _release_refund_reservation(session_id, amount)
            doc.update({"status": "failed", "failure_reason": message})

    await log_admin_action(
        admin, "payment.refund", request, clinic_id=txn.get("clinic_id"),
        clinic_name=doc["clinic_name"], entity_type="refund", entity_id=refund_id,
        reason=body.reason,
        meta={"amount": amount, "payment_session_id": session_id, "mode": mode,
              "status": doc["status"], "is_partial": doc["is_partial"]},
    )
    if doc["status"] == "completed":
        from routes.notifications import send_refund_email
        await send_refund_email(txn.get("clinic_id"), amount, refund_id)
    await send_owner_alert("Refund issued", [
        f"Clinic: <b>{doc['clinic_name']}</b> ({txn.get('clinic_id')})",
        f"Amount: <b>₹{amount:,.2f}</b> of ₹{amount_paid:,.2f} ({'partial' if doc['is_partial'] else 'full'})",
        f"Status: {doc['status']} · {'gateway' if gateway_backed else 'recorded for the books'}",
        f"By: {admin.get('email')}", f"Reason: {body.reason}",
    ])
    return {"ok": True, "refund": doc}


@padmin_router.post("/refunds/{refund_id}/sync")
async def padmin_sync_refund(refund_id: str, request: Request,
                             admin: dict = Depends(get_platform_admin)):
    """Ask the gateway where a pending refund stands."""
    refund = await db.subscription_refunds.find_one({"refund_id": refund_id}, {"_id": 0})
    if not refund:
        raise HTTPException(status_code=404, detail="Refund not found")
    if refund.get("status") not in REFUND_OPEN or not refund.get("gateway_refund_id"):
        return {"ok": True, "refund": refund, "synced": False}
    if not razorpay_client:
        raise HTTPException(status_code=503, detail="Razorpay is not configured")
    try:
        gw = await asyncio.to_thread(razorpay_client.refund.fetch, refund["gateway_refund_id"])
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"Gateway lookup failed: {str(e)[:200]}")
    gw_status = (gw or {}).get("status", "pending")
    status = {"processed": "completed", "failed": "failed"}.get(gw_status, "pending")
    update = {"status": status, "gateway_status": gw_status,
              "updated_at": _iso(datetime.now(timezone.utc))}
    if status == "completed":
        update["completed_at"] = _iso(datetime.now(timezone.utc))
    # Terminal-state guard: a completed refund can never flip to failed
    # (which would free its balance for a second refund).
    moved = await db.subscription_refunds.update_one(
        {"refund_id": refund_id, "status": {"$in": list(REFUND_OPEN)}},
        {"$set": update})
    if not moved.modified_count:
        fresh = await db.subscription_refunds.find_one({"refund_id": refund_id}, {"_id": 0})
        return {"ok": True, "refund": fresh, "synced": False}
    if status == "failed":
        await _release_refund_reservation(
            refund["payment_session_id"], float(refund.get("amount") or 0))
    if status == "completed":
        from routes.notifications import send_refund_email
        await send_refund_email(refund.get("clinic_id"), refund.get("amount"),
                                refund.get("refund_id"))
    return {"ok": True, "refund": {**refund, **update}, "synced": True}


# ----------------------- Razorpay webhook -----------------------
@api_router.post("/webhook/razorpay")
async def razorpay_webhook(request: Request):
    """Razorpay webhook: payment activation + refund confirmations.

    - payment.captured / order.paid: activate the clinic's plan even if
      the browser never called /payments/razorpay/verify (reconciliation).
      Idempotent via claim_and_activate_razorpay's atomic flip.
    - payment.failed: mark the transaction failed (unless already paid).
    - refund.processed / refund.failed: flip a pending refund's state.

    Fails closed: without RAZORPAY_WEBHOOK_SECRET set, nothing is trusted.
    Set the same secret in Razorpay Dashboard -> Webhooks, pointing at
    https://hedesk.help/api/webhook/razorpay with events payment.captured,
    order.paid, payment.failed, refund.processed, refund.failed.
    """
    import os
    secret = os.environ.get("RAZORPAY_WEBHOOK_SECRET", "")
    body = await request.body()
    if not secret:
        logger.error("Razorpay webhook rejected: RAZORPAY_WEBHOOK_SECRET not set")
        raise HTTPException(status_code=503, detail="Webhook not configured")
    signature = request.headers.get("X-Razorpay-Signature", "")
    expected = hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    if not signature or not hmac.compare_digest(expected, signature):
        raise HTTPException(status_code=400, detail="Invalid signature")
    try:
        payload = await request.json()
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid payload")
    event = payload.get("event", "")
    entities = payload.get("payload") or {}

    # Record each (event, entity id) once for audit/replay visibility.
    entity_id = ""
    for kind in ("payment", "order", "refund"):
        entity_id = ((entities.get(kind) or {}).get("entity") or {}).get("id") or entity_id
    if event and entity_id:
        try:
            await db.webhook_events.insert_one({
                "event_key": f"razorpay:{event}:{entity_id}",
                "provider": "razorpay", "event": event, "entity_id": entity_id,
                "created_at": _iso(datetime.now(timezone.utc)),
            })
        except DuplicateKeyError:
            pass  # replay of an already-recorded event; handlers are idempotent

    if event in ("payment.captured", "order.paid"):
        payment = ((entities.get("payment") or {}).get("entity")) or {}
        order = ((entities.get("order") or {}).get("entity")) or {}
        order_id = payment.get("order_id") or order.get("id")
        payment_id = payment.get("id") or ""
        if not order_id:
            return {"received": True, "ignored": True}
        txn = await db.payment_transactions.find_one({"session_id": order_id}, {"_id": 0})
        if not txn:
            # Patient-app / payment-link orders are not subscription txns.
            logger.info(f"Razorpay webhook {event}: no subscription txn for order {order_id}")
            return {"received": True, "ignored": True}
        # Amount must match the payable we sold (txn.amount is the
        # coupon-discounted payable when a coupon applied, list price in
        # txn.list_amount); never activate on mismatch.
        amount_paise = payment.get("amount") or order.get("amount")
        expected_paise = int(round(float(txn.get("amount") or 0) * 100))
        if amount_paise is not None and expected_paise and int(amount_paise) != expected_paise:
            logger.error(
                f"Razorpay webhook amount mismatch order {order_id}: "
                f"got {amount_paise}, expected {expected_paise}; not activating")
            await db.payment_transactions.update_one(
                {"session_id": order_id, "payment_status": {"$ne": "paid"}},
                {"$set": {"payment_status": "amount_mismatch",
                          "updated_at": _iso(datetime.now(timezone.utc))}})
            return {"received": True, "ignored": True, "reason": "amount_mismatch"}
        if txn.get("provider") == "razorpay_invoice":
            from routes.billing import claim_invoice_razorpay_payment
            await claim_invoice_razorpay_payment(order_id, payment_id, source="webhook")
        else:
            from routes.billing import claim_and_activate_razorpay
            await claim_and_activate_razorpay(order_id, payment_id, source="webhook")
        return {"received": True, "event": event}

    if event == "payment.failed":
        payment = ((entities.get("payment") or {}).get("entity")) or {}
        order_id = payment.get("order_id")
        if order_id:
            failed_txn = await db.payment_transactions.find_one(
                {"session_id": order_id}, {"_id": 0})
            result = await db.payment_transactions.update_one(
                {"session_id": order_id, "payment_status": {"$nin": ["paid", "failed"]}},
                {"$set": {"payment_status": "failed", "status": "failed",
                          "failure_reason": payment.get("error_description") or "Payment failed",
                          "updated_at": _iso(datetime.now(timezone.utc))}})
            if result.modified_count and failed_txn and failed_txn.get("coupon_code"):
                from routes.coupons import release_coupon_reservation
                await release_coupon_reservation(order_id=order_id)
            if result.modified_count and failed_txn and failed_txn.get("provider") != "razorpay_invoice":
                from routes.notifications import send_payment_failed_email
                await send_payment_failed_email(
                    failed_txn.get("clinic_id"), failed_txn.get("plan_id"),
                    amount=failed_txn.get("amount"),
                    payment_ref=payment.get("id") or order_id,
                    reason=payment.get("error_description"))
        return {"received": True, "event": event}

    entity = ((entities.get("refund") or {}).get("entity")) or {}
    gateway_refund_id = entity.get("id")
    if not event.startswith("refund.") or not gateway_refund_id:
        return {"received": True, "ignored": True}

    # Only processed/failed move a refund, and only from an open state:
    # out-of-order delivery (failed after processed) must not flip a
    # completed refund to failed and free its balance (High 13).
    status = {"refund.processed": "completed", "refund.failed": "failed"}.get(event)
    if not status:
        return {"received": True, "ignored": True}
    update = {"status": status, "gateway_status": entity.get("status"),
              "updated_at": _iso(datetime.now(timezone.utc))}
    if status == "completed":
        update["completed_at"] = _iso(datetime.now(timezone.utc))
    if status == "failed":
        update["failure_reason"] = (entity.get("notes") or {}).get("reason") or "Gateway reported failure"
    refund = await db.subscription_refunds.find_one(
        {"gateway_refund_id": gateway_refund_id}, {"_id": 0})
    result = await db.subscription_refunds.update_one(
        {"gateway_refund_id": gateway_refund_id,
         "status": {"$in": list(REFUND_OPEN)}},
        {"$set": update},
    )
    if status == "failed" and result.modified_count and refund:
        await _release_refund_reservation(
            refund["payment_session_id"], float(refund.get("amount") or 0))
    if status == "completed" and result.modified_count and refund:
        # Coupon slot stays consumed after refund; report status only.
        from routes.coupons import mark_coupon_refunded
        await mark_coupon_refunded(refund.get("payment_session_id"))
        from routes.notifications import send_refund_email
        await send_refund_email(refund.get("clinic_id"), refund.get("amount"),
                                refund.get("refund_id"))
    return {"received": True, "matched": result.matched_count}
