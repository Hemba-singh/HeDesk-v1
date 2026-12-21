"""Auto-generated from server.py refactor — DO NOT manually copy code from server_old.py."""
from core import *
from datetime import datetime, timezone, timedelta
from fastapi import HTTPException, Depends, Request, Response, UploadFile, File, Query
from fastapi.responses import StreamingResponse, Response as FastResponse
import os, uuid, io, csv, re, hmac, hashlib, secrets, asyncio, jwt, bcrypt, requests, resend, razorpay
from typing import Optional, List
from pydantic import BaseModel

# ----------------------- Invoices -----------------------
@api_router.get("/invoices")
async def list_invoices(
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=200),
    patient_id: Optional[str] = None,
    status: Optional[str] = None,
    branch_id: Optional[str] = None,
    user: dict = Depends(require_billing_access),
):
    query = clinic_filter(user)
    if patient_id:
        query["patient_id"] = patient_id
    if status:
        query["status"] = _canonical_invoice_status(status)
    if branch_id:
        from routes.clinic_plus import branch_filter_query
        query.update(await branch_filter_query(user["clinic_id"], branch_id))
    total = await db.invoices.count_documents(query)
    invoices = await (
        db.invoices.find(query, {"_id": 0})
        .sort("created_at", -1)
        .skip(skip)
        .limit(limit)
        .to_list(limit)
    )
    return {"items": invoices, "total": total, "skip": skip, "limit": limit}

@api_router.post("/invoices/{invoice_id}/duplicate")
async def duplicate_invoice(invoice_id: str, user: dict = Depends(require_billing_access)):
    """Create a new draft (unpaid) invoice cloned from an existing one. Used by the
    Billing 'Duplicate' Quick Action for repeat consultations / recurring charges."""
    src = await db.invoices.find_one(
        {"invoice_id": invoice_id, "clinic_id": user["clinic_id"]},
        {"_id": 0},
    )
    if not src:
        raise HTTPException(status_code=404, detail="Invoice not found")
    new_id = f"inv_{uuid.uuid4().hex[:12]}"
    now_iso = datetime.now(timezone.utc).isoformat()
    new_doc = {
        "invoice_id": new_id,
        "visit_id": None,  # not tied to original visit
        "patient_id": src.get("patient_id"),
        "patient_name": src.get("patient_name"),
        "clinic_id": user["clinic_id"],
        "amount": src.get("amount", 0),
        "status": "unpaid",
        "share_token": secrets.token_urlsafe(16),
        "duplicated_from": invoice_id,
        "created_at": now_iso,
    }
    await db.invoices.insert_one(new_doc)
    new_doc.pop("_id", None)
    return new_doc

@api_router.put("/invoices/{invoice_id}/status")
async def update_invoice_status(
    invoice_id: str,
    payload: InvoiceUpdate,
    user: dict = Depends(require_billing_access),
):
    inv = await db.invoices.find_one({"invoice_id": invoice_id, "clinic_id": user["clinic_id"]}, {"_id": 0})
    if not inv:
        raise HTTPException(status_code=404, detail="Invoice not found")

    target = _canonical_invoice_status(payload.status)
    if inv.get("status") == "cancelled" and target != "cancelled":
        raise HTTPException(status_code=400, detail="Invoice is cancelled — create a new invoice instead")

    update_doc = {"status": target}
    settle_entry = None
    if target == "cancelled":
        if float(inv.get("paid_amount") or 0) > 0:
            raise HTTPException(status_code=400, detail="Invoice already has payments — cannot cancel")
        update_doc.update({
            "cancelled_at": datetime.now(timezone.utc).isoformat(),
            "cancelled_by": user.get("user_id"),
            "cancel_reason": payload.cancel_reason,
            "balance_due": 0,
        })
    elif target == "paid":
        now_iso = datetime.now(timezone.utc).isoformat()
        update_doc["paid_at"] = now_iso
        if payload.payment_method:
            update_doc["payment_method"] = payload.payment_method
        # Settle balance with a single payment entry covering the remaining balance.
        balance = float(inv.get("balance_due", inv.get("amount", 0)))
        if balance > 0:
            method = payload.payment_method or "cash"
            settle_entry = {
                "method": method if method != "mixed" else "cash",
                "amount": balance,
                "paid_at": now_iso,
                "received_by": user.get("user_id"),
            }
            update_doc["payments"] = list(inv.get("payments") or []) + [settle_entry]
            update_doc["paid_amount"] = round(float(inv.get("paid_amount") or 0) + balance, 2)
            update_doc["balance_due"] = 0
        if not inv.get("token_number"):
            update_doc["token_number"] = await _next_token_number(user["clinic_id"])
            update_doc["token_date"] = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    elif target in ("unpaid", "draft"):
        # Clearing paid state — drop payments + token (rarely used; mostly for corrections)
        update_doc["payments"] = []
        update_doc["paid_amount"] = 0
        update_doc["balance_due"] = float(inv.get("total", inv.get("amount", 0)))
        update_doc["paid_at"] = None
    await db.invoices.update_one(
        {"invoice_id": invoice_id, "clinic_id": user["clinic_id"]},
        {"$set": update_doc},
    )
    if settle_entry:
        await _record_payment_ledger(user, inv, settle_entry)
    await log_audit(user, f"billing.invoice_{target}", "invoice", invoice_id, {
        "patient_id": inv.get("patient_id"), "payment_method": payload.payment_method,
    })
    if inv.get("appointment_id") or inv.get("visit_id"):
        await bump_queue_version(user["clinic_id"])
    inv = await db.invoices.find_one({"invoice_id": invoice_id}, {"_id": 0})
    return inv


class InvoicePaymentRecord(BaseModel):
    method: Literal["cash", "upi", "card", "bank_transfer", "other"]
    amount: float
    ref: Optional[str] = None
    transaction_reference: Optional[str] = None  # UTR / txn id (alias of `ref`)
    client_payment_id: Optional[str] = None      # idempotency key — blocks duplicate rows


PARTIAL_STATUSES = ("partial", "partially_paid")


def _canonical_invoice_status(status: Optional[str]) -> Optional[str]:
    """`partially_paid` (spec vocabulary) and `partial` (stored value) are the same state."""
    if status == "partially_paid":
        return "partial"
    return status


async def _record_payment_ledger(user: dict, invoice: dict, entry: dict) -> str:
    """Append to the `payments` ledger — the source of truth for money received.
    Fields per spec: invoice_id, amount, payment_method, transaction_reference, paid_at, received_by."""
    payment_id = f"pay_{uuid.uuid4().hex[:12]}"
    await db.payments.insert_one({
        "payment_id": payment_id,
        "clinic_id": user["clinic_id"],
        "invoice_id": invoice["invoice_id"],
        "visit_id": invoice.get("visit_id"),
        "patient_id": invoice.get("patient_id"),
        "amount": float(entry["amount"]),
        "payment_method": entry["method"],
        "transaction_reference": entry.get("ref"),
        "paid_at": entry["paid_at"],
        "received_by": user.get("user_id"),
        "received_by_name": user.get("name"),
        "client_payment_id": entry.get("client_payment_id"),
        "created_at": datetime.now(timezone.utc).isoformat(),
    })
    await log_audit(user, "billing.payment_recorded", "payment", payment_id, {
        "invoice_id": invoice["invoice_id"],
        "amount": float(entry["amount"]),
        "payment_method": entry["method"],
        "transaction_reference": entry.get("ref"),
    })
    return payment_id


@api_router.post("/invoices/{invoice_id}/payments")
async def record_payment(invoice_id: str, payload: InvoicePaymentRecord, user: dict = Depends(require_billing_access)):
    """Record a (partial) payment. Updates balance_due, payments[], paid_amount, status
    and appends to the `payments` ledger. Independent of queue/consultation status."""
    inv = await db.invoices.find_one({"invoice_id": invoice_id, "clinic_id": user["clinic_id"]}, {"_id": 0})
    if not inv:
        raise HTTPException(status_code=404, detail="Invoice not found")
    if inv.get("status") == "cancelled":
        raise HTTPException(status_code=400, detail="Invoice is cancelled — cannot take payment")
    if payload.amount <= 0:
        raise HTTPException(status_code=400, detail="Amount must be > 0")

    # Idempotency: the same client_payment_id can never create two ledger rows
    if payload.client_payment_id:
        dup = await db.payments.find_one(
            {"clinic_id": user["clinic_id"], "client_payment_id": payload.client_payment_id}, {"_id": 0}
        )
        if dup:
            return await db.invoices.find_one({"invoice_id": invoice_id}, {"_id": 0})

    now_iso = datetime.now(timezone.utc).isoformat()
    total = float(inv.get("total", inv.get("amount", 0)))
    paid = float(inv.get("paid_amount", 0))
    balance = round(max(total - paid, 0), 2)
    if payload.amount > balance + 0.01:
        raise HTTPException(
            status_code=400,
            detail=f"Amount exceeds balance due ({balance}). Adjust the amount or edit the invoice.",
        )
    ref = payload.transaction_reference or payload.ref
    new_paid = round(paid + payload.amount, 2)
    new_balance = round(max(total - new_paid, 0), 2)
    entry = {
        "method": payload.method,
        "amount": float(payload.amount),
        "ref": ref,
        "paid_at": now_iso,
        "received_by": user.get("user_id"),
        "client_payment_id": payload.client_payment_id,
    }
    new_payments = list(inv.get("payments") or []) + [entry]
    methods = list({p["method"] for p in new_payments})
    headline_method = "mixed" if len(methods) > 1 else methods[0]
    status = "paid" if new_paid + 0.01 >= total else "partial"
    update_doc = {
        "payments": new_payments,
        "paid_amount": new_paid,
        "balance_due": new_balance,
        "payment_method": headline_method,
        "status": status,
        "paid_at": now_iso if status in ("paid", "partial") else inv.get("paid_at"),
    }
    if not inv.get("token_number") and status in ("paid", "partial"):
        update_doc["token_number"] = await _next_token_number(user["clinic_id"])
        update_doc["token_date"] = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    await db.invoices.update_one({"invoice_id": invoice_id, "clinic_id": user["clinic_id"]}, {"$set": update_doc})
    await _record_payment_ledger(user, inv, entry)
    if inv.get("appointment_id") or inv.get("visit_id"):
        # Reception boards show billing state next to the queue entry
        await bump_queue_version(user["clinic_id"])
    fresh = await db.invoices.find_one({"invoice_id": invoice_id}, {"_id": 0})
    return fresh


@api_router.get("/invoices/{invoice_id}/payments")
async def list_invoice_payments(invoice_id: str, user: dict = Depends(require_billing_access)):
    """Payment ledger for an invoice (amount, method, UTR/reference, who collected it)."""
    inv = await db.invoices.find_one(
        {"invoice_id": invoice_id, "clinic_id": user["clinic_id"]}, {"_id": 0, "invoice_id": 1}
    )
    if not inv:
        raise HTTPException(status_code=404, detail="Invoice not found")
    rows = await db.payments.find(
        {"clinic_id": user["clinic_id"], "invoice_id": invoice_id}, {"_id": 0}
    ).sort("paid_at", 1).to_list(200)
    return {"invoice_id": invoice_id, "payments": rows, "count": len(rows)}


@api_router.post("/invoices/{invoice_id}/cancel")
async def cancel_invoice(invoice_id: str, user: dict = Depends(require_billing_access)):
    """Cancel an invoice. Refused once money has been received (issue a refund/credit
    note instead) so the payment ledger always reconciles."""
    inv = await db.invoices.find_one({"invoice_id": invoice_id, "clinic_id": user["clinic_id"]}, {"_id": 0})
    if not inv:
        raise HTTPException(status_code=404, detail="Invoice not found")
    if float(inv.get("paid_amount") or 0) > 0:
        raise HTTPException(status_code=400, detail="Invoice already has payments — cannot cancel")
    if inv.get("status") == "cancelled":
        return inv
    await db.invoices.update_one(
        {"invoice_id": invoice_id, "clinic_id": user["clinic_id"]},
        {"$set": {
            "status": "cancelled",
            "cancelled_at": datetime.now(timezone.utc).isoformat(),
            "cancelled_by": user.get("user_id"),
            "balance_due": 0,
        }},
    )
    await log_audit(user, "billing.invoice_cancelled", "invoice", invoice_id, {
        "patient_id": inv.get("patient_id"), "total": inv.get("total", inv.get("amount")),
    })
    if inv.get("appointment_id") or inv.get("visit_id"):
        await bump_queue_version(user["clinic_id"])
    return await db.invoices.find_one({"invoice_id": invoice_id}, {"_id": 0})


def _compute_invoice_totals(items, discount, tax_pct):
    """Compute subtotal → discount → tax → total. Returns (subtotal, discount_amount, tax_amount, total, normalized_items)."""
    normalized = []
    subtotal = 0.0
    for it in items or []:
        qty = float(it.get("quantity") or 1)
        unit = float(it.get("unit_price") or 0)
        amt = it.get("amount")
        amt = float(amt) if amt is not None else round(qty * unit, 2)
        subtotal += amt
        normalized.append({
            "description": (it.get("description") or "").strip()[:120] or "Service",
            "quantity": qty,
            "unit_price": unit,
            "amount": amt,
            "service_id": it.get("service_id"),
        })
    subtotal = round(subtotal, 2)
    disc_amount = 0.0
    if discount:
        kind = discount.get("kind", "amount")
        val = float(discount.get("value") or 0)
        if val > 0:
            if kind == "percent":
                disc_amount = round(subtotal * (val / 100.0), 2)
            else:
                disc_amount = round(min(val, subtotal), 2)
    taxable = max(subtotal - disc_amount, 0)
    tax_amount = round(taxable * (float(tax_pct or 0) / 100.0), 2) if tax_pct else 0.0
    total = round(taxable + tax_amount, 2)
    return subtotal, disc_amount, tax_amount, total, normalized


async def _next_token_number(clinic_id: str) -> int:
    """Sequential payment token per clinic per day. Used as 'token' shown to patient after payment."""
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    res = await db.token_counters.find_one_and_update(
        {"clinic_id": clinic_id, "date": today},
        {"$inc": {"counter": 1}},
        upsert=True,
        return_document=True,
    )
    # motor returns the updated doc when return_document=True (ReturnDocument.AFTER not imported, but upsert path
    # still yields a dict in v3+). Fallback for older drivers:
    if not res or "counter" not in res:
        res = await db.token_counters.find_one({"clinic_id": clinic_id, "date": today})
    return int(res.get("counter") or 1)


@api_router.post("/invoices")
async def create_invoice(payload: InvoiceCreate, user: dict = Depends(require_billing_access)):
    """Create a standalone invoice. Supports both legacy flat-amount payloads and the
    new rich shape (items + discount + tax + payments) used by the Billing v2 UI.
    Auto-generates a `token_number` on full or partial payment."""
    patient = await db.patients.find_one(
        {"patient_id": payload.patient_id, "clinic_id": user["clinic_id"]},
        {"_id": 0},
    )
    if not patient:
        raise HTTPException(status_code=404, detail="Patient not found")

    # Build items (rich) or synthesize from legacy `amount`.
    items_raw = [it.model_dump() for it in (payload.items or [])]
    if not items_raw:
        if payload.amount is None or payload.amount < 0:
            raise HTTPException(status_code=400, detail="Provide either `items` or a non-negative `amount`")
        items_raw = [{
            "description": "Consultation",
            "quantity": 1,
            "unit_price": float(payload.amount),
            "amount": float(payload.amount),
        }]

    discount = payload.discount.model_dump() if payload.discount else None
    tax_pct = float(payload.tax_pct or 0)
    subtotal, disc_amount, tax_amount, total, normalized_items = _compute_invoice_totals(items_raw, discount, tax_pct)

    # Payments
    payments = []
    if payload.payments:
        for p in payload.payments:
            p_dict = p.model_dump()
            p_dict["amount"] = float(p_dict["amount"])
            if not p_dict.get("paid_at"):
                p_dict["paid_at"] = datetime.now(timezone.utc).isoformat()
            payments.append(p_dict)
    paid_sum = round(sum(p["amount"] for p in payments), 2)

    # Determine status + headline payment_method
    if payments:
        if paid_sum + 0.01 >= total:
            status = "paid"
        else:
            status = "partial"
        methods = list({p["method"] for p in payments})
        headline_method = "mixed" if len(methods) > 1 else methods[0]
    else:
        status = _canonical_invoice_status(payload.status) or "unpaid"
        headline_method = payload.payment_method
        if status == "paid" and headline_method and total > 0:
            # Legacy compat: single-method, full-paid via payment_method
            payments.append({
                "method": headline_method if headline_method != "mixed" else "cash",
                "amount": total,
                "paid_at": datetime.now(timezone.utc).isoformat(),
            })
            paid_sum = total

    now_iso = datetime.now(timezone.utc).isoformat()
    invoice_id = f"inv_{uuid.uuid4().hex[:12]}"

    # Link the invoice to the encounter it belongs to: Patient → Visit → Invoice → Payments
    visit_id = payload.visit_id
    appointment_id = payload.appointment_id
    if appointment_id and not visit_id:
        apt = await db.appointments.find_one(
            {"appointment_id": appointment_id, "clinic_id": user["clinic_id"]}, {"_id": 0, "visit_id": 1}
        )
        visit_id = (apt or {}).get("visit_id")

    from routes.clinic_plus import resolve_branch_id
    branch_id = await resolve_branch_id(user["clinic_id"], payload.branch_id)
    doc = {
        "invoice_id": invoice_id,
        "visit_id": visit_id,
        "appointment_id": appointment_id,
        "patient_id": payload.patient_id,
        "patient_name": patient["name"],
        "clinic_id": user["clinic_id"],
        "branch_id": branch_id,
        "items": normalized_items,
        "subtotal": subtotal,
        "discount": {"kind": (discount or {}).get("kind", "amount"), "value": (discount or {}).get("value", 0), "amount": disc_amount} if disc_amount > 0 else None,
        "tax_pct": tax_pct if tax_pct else 0,
        "tax_amount": tax_amount,
        "amount": total,  # keep legacy `amount` = grand total
        "total": total,
        "balance_due": round(max(total - paid_sum, 0), 2),
        "paid_amount": paid_sum,
        "payments": payments,
        "status": status,
        "share_token": secrets.token_urlsafe(16),
        "created_at": now_iso,
        "created_by": user.get("user_id"),
    }
    if headline_method:
        doc["payment_method"] = headline_method
    if status in ("paid", "partial"):
        doc["paid_at"] = now_iso
        # Token issued whenever money was received (full or partial).
        doc["token_number"] = await _next_token_number(user["clinic_id"])
        doc["token_date"] = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    if payload.notes:
        doc["notes"] = payload.notes

    await db.invoices.insert_one(doc)
    doc.pop("_id", None)

    # Ledger rows for any money collected up-front
    for p in payments:
        await _record_payment_ledger(user, doc, {
            "method": p["method"],
            "amount": p["amount"],
            "ref": p.get("ref"),
            "paid_at": p.get("paid_at") or now_iso,
        })
    await log_audit(user, "billing.invoice_created", "invoice", invoice_id, {
        "patient_id": payload.patient_id, "total": total, "status": status,
        "visit_id": visit_id, "appointment_id": appointment_id,
    })
    if appointment_id:
        await db.appointments.update_one(
            {"appointment_id": appointment_id, "clinic_id": user["clinic_id"]},
            {"$set": {"invoice_id": invoice_id}},
        )
        await bump_queue_version(user["clinic_id"])

    # Bump service usage counters for "Recent" list
    try:
        from routes.services import bump_service_usage
        await bump_service_usage(user["clinic_id"], [i["service_id"] for i in normalized_items if i.get("service_id")])
    except Exception:
        pass

    return doc

@api_router.get("/billing/summary")
async def billing_summary(user: dict = Depends(require_plan("revenue_analytics"))):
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


# ----------------------- Subscription / Stripe -----------------------
def _add_calendar_months(dt, months: int):
    """Add calendar months (annual = 12 months / 365-366 days, not 360)."""
    import calendar as _calendar
    month_index = dt.month - 1 + months
    year = dt.year + month_index // 12
    month = month_index % 12 + 1
    day = min(dt.day, _calendar.monthrange(year, month)[1])
    return dt.replace(year=year, month=month, day=day)


async def activate_paid_plan(clinic_id: str, plan_id: str):
    """Store the plan's tier on clinic.plan and extend expiry by the plan's months.

    Renewals extend from the later of now or the current expiry, so paying
    before the current period ends never loses remaining days.
    """
    plan = PLANS.get(plan_id)
    if not plan:
        logger.error(f"activate_paid_plan: unknown plan_id {plan_id!r} for clinic {clinic_id}")
        return
    now = datetime.now(timezone.utc)
    # NOTE: "plan" must be projected too, otherwise the renewal-stacking
    # check below always sees plan=None and remaining days are lost.
    clinic = await db.clinics.find_one({"clinic_id": clinic_id}, {"plan": 1, "plan_expires_at": 1})
    base = now
    if clinic and clinic.get("plan_expires_at"):
        dt = clinic["plan_expires_at"]
        if isinstance(dt, str):
            dt = datetime.fromisoformat(dt)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        if dt > now and clinic.get("plan") == plan["tier"]:
            base = dt
    new_expiry = _add_calendar_months(base, plan["months"])
    await db.clinics.update_one(
        {"clinic_id": clinic_id},
        {"$set": {"plan": plan["tier"], "plan_expires_at": new_expiry.isoformat()}},
    )
    logger.info(f"Clinic {clinic_id} activated {plan_id} (tier={plan['tier']}, expires {new_expiry.isoformat()})")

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

@api_router.get("/subscription/entitlements")
async def subscription_entitlements(user: dict = Depends(get_current_user)):
    """Single source of truth for the frontend: current plan state, feature
    flags, and the plans catalog for the upgrade page."""
    ent = await get_clinic_entitlements(user["clinic_id"])
    return {
        **ent,
        "days_left": max(0, (datetime.fromisoformat(ent["trial_expires_at"]) - datetime.now(timezone.utc)).days)
        if ent.get("trial_expires_at") else None,
        "plans": [
            {"plan_id": k, "name": v["name"], "amount": v["amount"], "currency": v["currency"], "months": v["months"]}
            for k, v in PLANS.items()
        ],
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
        await activate_paid_plan(clinic_id, plan_id)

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
                await activate_paid_plan(clinic_id, plan_id)
        return {"received": True}
    except Exception as e:
        logger.error(f"Webhook error: {e}")
        return {"received": False}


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
async def get_invoice_share(invoice_id: str, user: dict = Depends(require_billing_access)):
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
            "logo_file_id": clinic.get("logo_file_id"),
            "letterhead_header_file_id": clinic.get("letterhead_header_file_id"),
            "letterhead_footer_file_id": clinic.get("letterhead_footer_file_id"),
            "signature_file_id": clinic.get("signature_file_id"),
            "primary_color": clinic.get("primary_color"),
            "secondary_color": clinic.get("secondary_color"),
            "letterhead_header_text": clinic.get("letterhead_header_text", ""),
            "letterhead_footer_text": clinic.get("letterhead_footer_text", ""),
            "tagline": clinic.get("tagline", ""),
            "document_page_size": clinic.get("document_page_size", "A4"),
            "letterhead_enabled": clinic.get("letterhead_enabled", True),
            "letterhead_background_file_id": clinic.get("letterhead_background_file_id"),
            "letterhead_margin_top_mm": clinic.get("letterhead_margin_top_mm"),
            "letterhead_margin_bottom_mm": clinic.get("letterhead_margin_bottom_mm"),
            "letterhead_margin_left_mm": clinic.get("letterhead_margin_left_mm"),
            "letterhead_margin_right_mm": clinic.get("letterhead_margin_right_mm"),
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
    if not re.fullmatch(r"#[0-9A-Fa-f]{6}", str(primary)):
        primary = "#2563EB"
    secondary = clinic.get("secondary_color") or ""
    theme = clinic.get("pdf_theme") or "classic"
    if re.fullmatch(r"#[0-9A-Fa-f]{6}", str(secondary)):
        accent = secondary
    elif theme == "modern":
        accent = "#0F172A"
    elif theme == "bold":
        accent = primary
    else:
        accent = "#F1F5F9"
    return primary, accent, theme

def _letterhead_enabled(clinic: dict) -> bool:
    return clinic.get("letterhead_enabled") is not False

def _document_page_size(clinic: dict, override=None):
    from reportlab.lib.pagesizes import A4, A5
    size = str(override or clinic.get("document_page_size") or "A4").upper()
    return A5 if size == "A5" else A4

async def _load_letterhead_images(clinic: dict) -> dict:
    """Fetch this clinic's own letterhead images (logo/header/footer/signature).

    Clinic-scoped file lookup + magic-byte sniff; any failure just omits
    that asset so PDF generation never breaks because of branding.
    """
    fields = {
        "logo": clinic.get("logo_file_id"),
        "header": clinic.get("letterhead_header_file_id"),
        "footer": clinic.get("letterhead_footer_file_id"),
        "background": clinic.get("letterhead_background_file_id"),
        "signature": clinic.get("signature_file_id"),
    }
    images = {}
    for key, file_id in fields.items():
        if not file_id:
            continue
        if key != "logo" and not _letterhead_enabled(clinic):
            continue  # logo is branding, independent of the letterhead toggle
        try:
            rec = await db.files.find_one(
                {"file_id": file_id, "clinic_id": clinic.get("clinic_id"),
                 "is_deleted": False}, {"_id": 0})
            if not rec:
                continue
            data, _ct = await asyncio.to_thread(get_object, rec["storage_path"])
            if key == "background" and data and data.startswith(b"%PDF-"):
                images[key] = data  # full-page letterhead PDF, merged under content
            elif data and (data.startswith(b"\x89PNG\r\n\x1a\n")
                         or data.startswith(b"\xff\xd8\xff")):
                images[key] = data
            elif data and len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
                # ReportLab cannot reliably decode WebP; convert to PNG.
                # On failure omit the asset so the built-in header/footer
                # fallback draws instead of a blank strip.
                try:
                    from PIL import Image
                    buf = io.BytesIO()
                    Image.open(io.BytesIO(data)).convert("RGBA").save(buf, "PNG")
                    images[key] = buf.getvalue()
                except Exception as e:
                    logger.warning(f"Letterhead {key} WebP conversion failed: {e}")
        except Exception as e:
            logger.warning(f"Letterhead {key} image load failed: {e}")
    return images

def _letterhead_background(clinic, images):
    """Full-page own-letterhead bytes (PDF or image), or None."""
    if not _letterhead_enabled(clinic):
        return None
    data = (images or {}).get("background")
    return data or None

def _overlay_margins(clinic, mm, s):
    """Content margins (points) inside a full-page letterhead background.

    Defaults fit a typical printed sheet (header band + watermark, e.g.
    header ~42mm, footer ~18mm); each clinic/hospital can adjust in
    Settings. Scaled with page size so A5 keeps the same proportions."""
    def _mm(field, default):
        try:
            return float(clinic.get(field)) if clinic.get(field) is not None else default
        except (TypeError, ValueError):
            return default
    return {
        "top": _mm("letterhead_margin_top_mm", 42) * mm * s,
        "bottom": _mm("letterhead_margin_bottom_mm", 18) * mm * s,
        "left": _mm("letterhead_margin_left_mm", 15) * mm * s,
        "right": _mm("letterhead_margin_right_mm", 15) * mm * s,
    }

def _draw_background_image(c, data, width, height):
    """Draw a full-page letterhead image stretched to the sheet. False on failure."""
    try:
        from reportlab.lib.utils import ImageReader
        c.drawImage(ImageReader(io.BytesIO(data)), 0, 0, width=width, height=height,
                    preserveAspectRatio=False, mask="auto")
        return True
    except Exception:
        return False

def _merge_pdf_background(content_pdf, background_pdf, width, height):
    """Overlay generated content on page 1 of the clinic's letterhead PDF.

    The letterhead page is scaled to the document page size and repeated
    under every content page. Fail-soft: any error returns the content
    PDF unchanged so printing never breaks because of branding."""
    try:
        from pypdf import PdfReader, PdfWriter, Transformation
        bg_reader = PdfReader(io.BytesIO(background_pdf))
        if not bg_reader.pages:
            return content_pdf
        bg_page = bg_reader.pages[0]
        bw = float(bg_page.mediabox.width) or width
        bh = float(bg_page.mediabox.height) or height
        content_reader = PdfReader(io.BytesIO(content_pdf))
        writer = PdfWriter()
        for content_page in content_reader.pages:
            # Blank writer page first (pypdf >=6 requires writer-owned
            # pages), letterhead scaled to the sheet, content on top.
            page = writer.add_blank_page(width=width, height=height)
            page.merge_transformed_page(
                bg_page, Transformation().scale(width / bw, height / bh))
            page.merge_page(content_page)
        out = io.BytesIO()
        writer.write(out)
        return out.getvalue()
    except Exception as e:
        logger.warning(f"Letterhead PDF background merge failed: {e}")
        return content_pdf

def apply_letterhead_background_to_pdf(pdf_bytes, clinic, images):
    """Print an already-generated PDF (e.g. custom DOCX template with only
    patient/required placeholders, no clinic header) on the clinic's own
    full-page letterhead sheet. Page size comes from the content PDF.
    Fail-soft: returns the input unchanged on any problem."""
    bg = _letterhead_background(clinic, images)
    if not bg or not pdf_bytes:
        return pdf_bytes
    try:
        from pypdf import PdfReader
        page = PdfReader(io.BytesIO(pdf_bytes)).pages[0]
        width = float(page.mediabox.width)
        height = float(page.mediabox.height)
        if bg.startswith(b"%PDF-"):
            return _merge_pdf_background(pdf_bytes, bg, width, height)
        from reportlab.pdfgen import canvas
        buf = io.BytesIO()
        c = canvas.Canvas(buf, pagesize=(width, height))
        if not _draw_background_image(c, bg, width, height):
            return pdf_bytes
        c.showPage(); c.save()
        return _merge_pdf_background(pdf_bytes, buf.getvalue(), width, height)
    except Exception as e:
        logger.warning(f"Letterhead background apply failed: {e}")
        return pdf_bytes

async def with_letterhead_background(pdf_bytes, clinic_id):
    """Async wrapper: load clinic + letterhead, overlay sheet if set."""
    clinic = await db.clinics.find_one({"clinic_id": clinic_id}, {"_id": 0}) or {}
    if not clinic.get("letterhead_background_file_id"):
        return pdf_bytes
    images = await _load_letterhead_images(clinic)
    return await asyncio.to_thread(
        apply_letterhead_background_to_pdf, pdf_bytes, clinic, images)

def _finish_document(c, buf, clinic, images, width, height):
    c.showPage(); c.save(); buf.seek(0)
    pdf = buf.read()
    bg = _letterhead_background(clinic, images)
    if bg and bg.startswith(b"%PDF-"):
        pdf = _merge_pdf_background(pdf, bg, width, height)
    return pdf

def _draw_image_fit(c, data, x, y_top, max_w, max_h, align="left"):
    """Draw image inside box (x, y_top-max_h, max_w, max_h) preserving aspect.
    Returns drawn height (0 on failure)."""
    try:
        from reportlab.lib.utils import ImageReader
        img = ImageReader(io.BytesIO(data))
        iw, ih = img.getSize()
        if not iw or not ih:
            return 0
        scale = min(max_w / iw, max_h / ih)
        w, h = iw * scale, ih * scale
        dx = x if align == "left" else x + (max_w - w) / 2 if align == "center" else x + max_w - w
        c.drawImage(img, dx, y_top - h, width=w, height=h, mask="auto")
        return h
    except Exception:
        return 0

def _draw_letterhead_header(c, clinic, images, width, height, mm, s):
    """Draw clinic letterhead header; return y where document content starts."""
    from reportlab.lib import colors
    primary, accent, theme = _theme_for(clinic)
    margin = 15 * mm * s
    if _letterhead_enabled(clinic) and images.get("header"):
        # Clinic's own printed-letterhead strip, full width. If it cannot
        # be drawn, fall through to the built-in header (never blank).
        drawn = _draw_image_fit(c, images["header"], 0, height, width, 34 * mm * s, "center")
        if not drawn:
            images = {**images, "header": None}
            return _draw_letterhead_header(c, clinic, images, width, height, mm, s)
        y = height - drawn - 4 * mm * s
        c.setStrokeColor(colors.HexColor(primary)); c.setLineWidth(1.2)
        c.line(margin, y, width - margin, y)
        if clinic.get("letterhead_header_text"):
            c.setFillColor(colors.HexColor("#475569")); c.setFont("Helvetica", 8.5 * s + 1)
            c.drawCentredString(width / 2, y - 4.5 * mm * s, str(clinic["letterhead_header_text"])[:110])
            y -= 6 * mm * s
        return y - 6 * mm * s
    # Built-in header: theme band + logo + name/address.
    band_h = (38 if theme == "bold" else 30) * mm * s
    if theme == "modern":
        c.setFillColor(colors.HexColor(primary)); c.rect(0, 0, 8 * mm * s, height, fill=1, stroke=0)
        text_color, sub_color = "#0F172A", "#64748B"
        band_h = 30 * mm * s
    else:
        c.setFillColor(colors.HexColor(primary)); c.rect(0, height - band_h, width, band_h, fill=1, stroke=0)
        c.setFillColor(colors.HexColor(accent)); c.rect(0, height - band_h - 1.6 * mm * s, width, 1.6 * mm * s, fill=1, stroke=0)
        text_color, sub_color = "#FFFFFF", "#FFFFFF"
    x = margin + (6 * mm * s if theme == "modern" else 0)
    if images.get("logo"):
        drawn_w = 20 * mm * s
        if _draw_image_fit(c, images["logo"], x, height - 5 * mm * s, drawn_w, band_h - 9 * mm * s):
            x += drawn_w + 4 * mm * s
    c.setFillColor(colors.HexColor(text_color))
    c.setFont("Helvetica-Bold", (24 if theme != "classic" else 21) * s + 2)
    c.drawString(x, height - 16 * mm * s, str(clinic.get("name") or "Clinic")[:48])
    c.setFont("Helvetica", 9.5 * s + 1); c.setFillColor(colors.HexColor(sub_color))
    line_y = height - 21.5 * mm * s
    sub = (clinic.get("letterhead_header_text") if _letterhead_enabled(clinic) else None) or clinic.get("address") or ""
    if sub:
        c.drawString(x, line_y, str(sub)[:85]); line_y -= 4.5 * mm * s
    parts = []
    if clinic.get("phone"): parts.append(f"Phone: {clinic['phone']}")
    if clinic.get("gstin"): parts.append(f"GSTIN: {clinic['gstin']}")
    if clinic.get("license_number"): parts.append(f"Reg: {clinic['license_number']}")
    if parts and line_y > height - band_h + 3 * mm * s:
        c.drawString(x, line_y, " | ".join(parts)[:95])
    return height - band_h - 10 * mm * s

def _draw_letterhead_footer(c, clinic, images, width, mm, s):
    from reportlab.lib import colors
    primary, accent, _theme = _theme_for(clinic)
    margin = 15 * mm * s
    if _letterhead_enabled(clinic) and images.get("footer"):
        if _draw_image_fit(c, images["footer"], 0, 24 * mm * s, width, 24 * mm * s, "center"):
            return
        # undecodable footer image: fall through to built-in footer
    c.setStrokeColor(colors.HexColor(accent if accent != "#F1F5F9" else primary)); c.setLineWidth(1)
    c.line(margin, 22 * mm * s, width - margin, 22 * mm * s)
    c.setFont("Helvetica", 8.5 * s + 1); c.setFillColor(colors.HexColor("#64748B"))
    left = (clinic.get("letterhead_footer_text") if _letterhead_enabled(clinic) else None) or clinic.get("tagline") or "Thank you for choosing us!"
    c.drawString(margin, 17 * mm * s, str(left)[:80])
    c.drawRightString(width - margin, 17 * mm * s, f"Generated by HeDesk - {clinic.get('name','')}"[:55])
    if clinic.get("license_number"):
        c.drawString(margin, 13 * mm * s, f"License: {clinic['license_number']}")

def _draw_signature(c, clinic, images, width, mm, s, name, label="", base=None, rmargin=None):
    from reportlab.lib import colors
    rmargin = 15 * mm * s if rmargin is None else rmargin
    base = 23 * mm * s if base is None else base
    x = width - rmargin - 50 * mm * s
    if _letterhead_enabled(clinic) and images.get("signature"):
        _draw_image_fit(c, images["signature"], x, base + 25 * mm * s, 45 * mm * s, 16 * mm * s)
    c.setStrokeColor(colors.HexColor("#CBD5E1")); c.line(x, base + 8 * mm * s, width - rmargin, base + 8 * mm * s)
    c.setFont("Helvetica", 9 * s + 1); c.setFillColor(colors.HexColor("#475569"))
    if name: c.drawString(x, base + 4 * mm * s, str(name)[:42])
    if label: c.drawString(x, base + 0.5 * mm * s, str(label)[:48])

def _generate_invoice_pdf_bytes(invoice: dict, clinic: dict, patient: dict, visit: Optional[dict], images: Optional[dict] = None, page_size=None) -> bytes:
    from reportlab.pdfgen import canvas
    from reportlab.lib import colors
    from reportlab.lib.units import mm
    images = images or {}
    primary, accent, theme = _theme_for(clinic)
    pagesize = _document_page_size(clinic, page_size)
    width, height = pagesize
    s = width / 595.27  # scale vs A4 width; A5 layouts shrink proportionally
    margin = rmargin = 15 * mm * s
    buf = io.BytesIO(); c = canvas.Canvas(buf, pagesize=pagesize)
    bg = _letterhead_background(clinic, images)
    if bg:
        # Own full-page letterhead sheet: content overlays inside margins,
        # no built-in header/footer (the sheet already carries them).
        om = _overlay_margins(clinic, mm, s)
        margin, rmargin = om["left"], om["right"]
        if not bg.startswith(b"%PDF-"):
            _draw_background_image(c, bg, width, height)
        y = height - om["top"]
        sig_base = om["bottom"]
    else:
        y = _draw_letterhead_header(c, clinic, images, width, height, mm, s)
        sig_base = None

    c.setFillColor(colors.black); c.setFont("Helvetica-Bold", 17 * s + 2)
    c.drawString(margin, y, "INVOICE")
    status = str(invoice.get("status", "unpaid")).upper()
    c.setFillColor(colors.HexColor("#10B981" if status == "PAID" else "#F59E0B"))
    c.setFont("Helvetica-Bold", 11 * s + 1); c.drawRightString(width - rmargin, y, status)
    c.setFillColor(colors.black); c.setFont("Helvetica", 10 * s + 1)
    y -= 6 * mm * s
    c.drawString(margin, y, f"Invoice #: {str(invoice.get('invoice_id',''))[-12:].upper()}")
    if invoice.get("created_at"):
        c.drawRightString(width - rmargin, y, f"Date: {str(invoice['created_at'])[:10]}")
    y -= 12 * mm * s
    c.setFont("Helvetica-Bold", 11 * s + 1); c.drawString(margin, y, "Bill To")
    c.setFont("Helvetica", 10 * s + 1); y -= 5.5 * mm * s
    c.drawString(margin, y, str(patient.get("name") or invoice.get("patient_name") or "Patient")[:50])
    if patient.get("phone"):
        y -= 5 * mm * s; c.drawString(margin, y, str(patient["phone"]))

    y -= 12 * mm * s
    c.setFillColor(colors.HexColor("#F1F5F9")); c.rect(margin, y - 2 * mm * s, width - margin - rmargin, 8 * mm * s, fill=1, stroke=0)
    c.setFillColor(colors.black); c.setFont("Helvetica-Bold", 10 * s + 1)
    c.drawString(margin + 2 * mm * s, y + 1 * mm * s, "Description")
    c.drawRightString(width - rmargin - 2 * mm * s, y + 1 * mm * s, "Amount (INR)")
    y -= 11 * mm * s; c.setFont("Helvetica", 10 * s + 1)
    items = invoice.get("items") or []
    if items:
        for it in items[:14]:
            desc = str(it.get("description") or it.get("name") or "Service")[:60]
            amt = float(it.get("amount") or it.get("total") or 0)
            c.drawString(margin + 2 * mm * s, y, desc)
            c.drawRightString(width - rmargin - 2 * mm * s, y, f"Rs {amt:.2f}")
            y -= 6.5 * mm * s
    else:
        desc = "Consultation" + (f" - {str(visit['diagnosis'])[:50]}" if visit and visit.get("diagnosis") else "")
        c.drawString(margin + 2 * mm * s, y, desc)
        c.drawRightString(width - rmargin - 2 * mm * s, y, f"Rs {float(invoice.get('amount') or 0):.2f}")
        y -= 6.5 * mm * s
    y -= 8 * mm * s
    c.setStrokeColor(colors.HexColor("#E2E8F0")); c.line(margin, y + 7 * mm * s, width - rmargin, y + 7 * mm * s)
    c.setFont("Helvetica-Bold", 13 * s + 2); c.drawString(margin + 2 * mm * s, y, "Total")
    c.setFillColor(colors.HexColor(primary))
    c.drawRightString(width - rmargin - 2 * mm * s, y, f"Rs {float(invoice.get('amount') or 0):.2f}")
    c.setFillColor(colors.black)
    if invoice.get("balance_due") is not None and status != "PAID":
        y -= 7 * mm * s; c.setFont("Helvetica-Bold", 10 * s + 1)
        c.drawString(margin + 2 * mm * s, y, "Balance due")
        c.drawRightString(width - rmargin - 2 * mm * s, y, f"Rs {float(invoice.get('balance_due') or 0):.2f}")
    _draw_signature(c, clinic, images, width, mm, s, clinic.get("name") or "", "Authorised signatory",
                    base=sig_base, rmargin=rmargin)
    if not bg:
        _draw_letterhead_footer(c, clinic, images, width, mm, s)
    return _finish_document(c, buf, clinic, images, width, height)

def _generate_prescription_pdf_bytes(presc: dict, clinic: dict, patient: dict, doctor: Optional[dict], images: Optional[dict] = None, page_size=None) -> bytes:
    from reportlab.pdfgen import canvas
    from reportlab.lib import colors
    from reportlab.lib.units import mm
    images = images or {}
    primary, accent, theme = _theme_for(clinic)
    pagesize = _document_page_size(clinic, page_size)
    width, height = pagesize
    s = width / 595.27
    margin = rmargin = 15 * mm * s
    buf = io.BytesIO(); c = canvas.Canvas(buf, pagesize=pagesize)
    bg = _letterhead_background(clinic, images)
    if bg:
        om = _overlay_margins(clinic, mm, s)
        margin, rmargin = om["left"], om["right"]
        if not bg.startswith(b"%PDF-"):
            _draw_background_image(c, bg, width, height)
        y = height - om["top"]
        sig_base = om["bottom"]
        content_floor = om["bottom"] + 30 * mm * s
    else:
        y = _draw_letterhead_header(c, clinic, images, width, height, mm, s)
        sig_base = None
        content_floor = 58 * mm * s

    c.setFillColor(colors.HexColor(primary)); c.setFont("Helvetica-Bold", 30 * s + 4)
    c.drawString(margin, y - 6 * mm * s, "Rx")
    c.setFillColor(colors.black); c.setFont("Helvetica-Bold", 11 * s + 1)
    px = margin + 18 * mm * s
    c.drawString(px, y, f"Patient: {patient.get('name') or presc.get('patient_name') or ''}"[:55])
    c.setFont("Helvetica", 10 * s + 1)
    bits = []
    if patient.get("age"): bits.append(f"{patient['age']} yrs")
    if patient.get("gender"): bits.append(str(patient["gender"]).capitalize())
    if patient.get("phone"): bits.append(str(patient["phone"]))
    if bits: c.drawString(px, y - 5.5 * mm * s, " | ".join(bits))
    c.drawRightString(width - rmargin, y, f"Date: {str(presc.get('date') or '')[:10]}")
    y -= 18 * mm * s
    if presc.get("diagnosis"):
        c.setFont("Helvetica-Bold", 11 * s + 1); c.drawString(margin, y, "Diagnosis:")
        c.setFont("Helvetica", 10 * s + 1); c.drawString(margin + 25 * mm * s, y, str(presc["diagnosis"])[:75])
        y -= 9 * mm * s
    # Medicine columns as fractions of printable width (fits A5 too)
    pw = width - margin - rmargin
    cols = [margin + 2 * mm * s, margin + pw * 0.36, margin + pw * 0.55, margin + pw * 0.76]
    c.setFillColor(colors.HexColor("#F1F5F9")); c.rect(margin, y - 2 * mm * s, pw, 8 * mm * s, fill=1, stroke=0)
    c.setFillColor(colors.black); c.setFont("Helvetica-Bold", 9.5 * s + 1)
    for x, label in zip(cols, ("Medicine", "Dosage", "Frequency", "Duration")):
        c.drawString(x, y + 1 * mm * s, label)
    y -= 10 * mm * s; c.setFont("Helvetica", 9.5 * s + 1)
    for med in (presc.get("medicines") or [])[:18]:
        if y < content_floor: break
        c.drawString(cols[0], y, str(med.get("name") or "")[:32])
        c.drawString(cols[1], y, str(med.get("dosage") or "")[:18])
        c.drawString(cols[2], y, str(med.get("frequency") or "")[:16])
        c.drawString(cols[3], y, str(med.get("duration") or "")[:18])
        y -= 6 * mm * s
        if (med.get("instructions") or "").strip():
            c.setFillColor(colors.HexColor("#64748B")); c.setFont("Helvetica-Oblique", 8.5 * s + 1)
            c.drawString(cols[0] + 2 * mm * s, y, f"- {str(med['instructions'])[:85]}")
            c.setFillColor(colors.black); c.setFont("Helvetica", 9.5 * s + 1); y -= 5 * mm * s
    extras = []
    if presc.get("advice"): extras.append(("Advice", presc["advice"]))
    if presc.get("notes"): extras.append(("Notes", presc["notes"]))
    if presc.get("follow_up_date"): extras.append(("Follow-up", presc["follow_up_date"]))
    for label, val in extras:
        if y < content_floor: break
        y -= 3 * mm * s; c.setFont("Helvetica-Bold", 9.5 * s + 1); c.drawString(margin, y, f"{label}:")
        c.setFont("Helvetica", 9.5 * s + 1); c.drawString(margin + 22 * mm * s, y, str(val)[:90]); y -= 5 * mm * s
    sig_name = (doctor or {}).get("name") or presc.get("doctor_name") or "Doctor"
    if not str(sig_name).lower().startswith("dr"): sig_name = f"Dr. {sig_name}"
    sig_label = presc.get("doctor_signature") or (doctor or {}).get("signature") or ""
    reg = presc.get("doctor_reg_no") or (doctor or {}).get("reg_no") or clinic.get("license_number") or ""
    _draw_signature(c, clinic, images, width, mm, s, sig_name,
                    " | ".join(x for x in (str(sig_label), f"Reg: {reg}" if reg else "") if x),
                    base=sig_base, rmargin=rmargin)
    if not bg:
        _draw_letterhead_footer(c, clinic, images, width, mm, s)
    return _finish_document(c, buf, clinic, images, width, height)

@api_router.get("/clinic/letterhead/preview")
async def letterhead_preview(doc: str = Query("invoice"), page_size: str = Query("A4"),
                             user: dict = Depends(require_admin_or_doctor)):
    """Sample invoice/prescription PDF with the clinic's current letterhead."""
    if user["clinic_id"] == "super":
        raise HTTPException(status_code=400, detail="Super admin has no clinic")
    clinic = await db.clinics.find_one({"clinic_id": user["clinic_id"]}, {"_id": 0}) or {}
    images = await _load_letterhead_images(clinic)
    patient = {"name": "Sample Patient", "phone": "98765 43210", "age": 32, "gender": "female"}
    if doc == "prescription":
        presc = {"date": datetime.now(timezone.utc).date().isoformat(), "diagnosis": "Sample diagnosis",
                 "medicines": [{"name": "Paracetamol 500mg", "dosage": "1 tablet",
                                "frequency": "Twice daily", "duration": "5 days",
                                "instructions": "After food"}],
                 "notes": "Sample notes", "doctor_name": user.get("name") or "Doctor"}
        pdf = await asyncio.to_thread(_generate_prescription_pdf_bytes, presc, clinic, patient,
                                      {"name": user.get("name")}, images, page_size)
    else:
        inv = {"invoice_id": "inv_sample1234", "amount": 600, "status": "paid",
               "created_at": datetime.now(timezone.utc).isoformat(),
               "items": [{"description": "Consultation", "amount": 600}]}
        pdf = await asyncio.to_thread(_generate_invoice_pdf_bytes, inv, clinic, patient, None, images, page_size)
    return StreamingResponse(io.BytesIO(pdf), media_type="application/pdf",
                             headers={"Content-Disposition": "inline; filename=letterhead-preview.pdf"})


@api_router.get("/invoices/{invoice_id}/pdf")
async def download_invoice_pdf(invoice_id: str, user: dict = Depends(require_billing_access)):
    inv = await db.invoices.find_one({"invoice_id": invoice_id, "clinic_id": user["clinic_id"]}, {"_id": 0})
    if not inv:
        raise HTTPException(status_code=404, detail="Invoice not found")

    # If clinic has uploaded a custom default invoice template, use it.
    try:
        from routes.templates import get_default_template_for, _load_template_bytes, build_invoice_context, _render_docx_bytes, _convert_docx_to_pdf
        custom = await get_default_template_for(user["clinic_id"], "invoice") or await get_default_template_for(user["clinic_id"], "receipt")
        if custom:
            tpl_bytes = await _load_template_bytes(custom)
            ctx = await build_invoice_context(invoice_id, user["clinic_id"])
            docx_bytes = await asyncio.to_thread(_render_docx_bytes, tpl_bytes, ctx)
            pdf_bytes = await asyncio.to_thread(_convert_docx_to_pdf, docx_bytes)
            pdf_bytes = await with_letterhead_background(pdf_bytes, user["clinic_id"])
            return StreamingResponse(
                io.BytesIO(pdf_bytes),
                media_type="application/pdf",
                headers={"Content-Disposition": f'attachment; filename=invoice-{invoice_id[-8:]}.pdf'},
            )
    except HTTPException as he:
        # 503 = LibreOffice still installing → fall through to built-in ReportLab so users never see a hard error.
        if he.status_code != 503:
            raise
        logger.warning(f"LibreOffice not ready, serving built-in ReportLab PDF for invoice {invoice_id}")
    except Exception as e:
        logger.warning(f"Custom invoice template render failed, falling back to built-in: {e}")

    clinic = await db.clinics.find_one({"clinic_id": inv["clinic_id"]}, {"_id": 0}) or {}
    patient = await db.patients.find_one({"patient_id": inv["patient_id"]}, {"_id": 0}) or {"name": inv.get("patient_name", ""), "phone": ""}
    visit = await db.visits.find_one({"visit_id": inv.get("visit_id", "")}, {"_id": 0}) if inv.get("visit_id") else None
    images = await _load_letterhead_images(clinic)
    pdf_bytes = await asyncio.to_thread(_generate_invoice_pdf_bytes, inv, clinic, patient, visit, images)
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
async def download_invoice_docx(invoice_id: str, user: dict = Depends(require_billing_access)):
    inv = await db.invoices.find_one({"invoice_id": invoice_id, "clinic_id": user["clinic_id"]}, {"_id": 0})
    if not inv:
        raise HTTPException(status_code=404, detail="Invoice not found")
    clinic = await db.clinics.find_one({"clinic_id": inv["clinic_id"]}, {"_id": 0}) or {}
    patient = await db.patients.find_one({"patient_id": inv["patient_id"]}, {"_id": 0}) or {"name": inv.get("patient_name", ""), "phone": ""}
    visit = await db.visits.find_one({"visit_id": inv.get("visit_id", "")}, {"_id": 0}) if inv.get("visit_id") else None
    data = await asyncio.to_thread(_generate_invoice_docx_bytes, inv, clinic, patient, visit)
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
    data = await asyncio.to_thread(_generate_prescription_docx_bytes, presc, clinic, patient, doctor)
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

    # Same clinic-scoped custom template flow as the authed endpoint.
    try:
        from routes.templates import get_default_template_for, _load_template_bytes, build_invoice_context, _render_docx_bytes, _convert_docx_to_pdf
        custom = await get_default_template_for(inv["clinic_id"], "invoice") or await get_default_template_for(inv["clinic_id"], "receipt")
        if custom:
            tpl_bytes = await _load_template_bytes(custom)
            ctx = await build_invoice_context(inv["invoice_id"], inv["clinic_id"])
            docx_bytes = await asyncio.to_thread(_render_docx_bytes, tpl_bytes, ctx)
            pdf_bytes = await asyncio.to_thread(_convert_docx_to_pdf, docx_bytes)
            pdf_bytes = await with_letterhead_background(pdf_bytes, inv["clinic_id"])
            return StreamingResponse(
                io.BytesIO(pdf_bytes),
                media_type="application/pdf",
                headers={"Content-Disposition": f'inline; filename=invoice-{inv["invoice_id"][-8:]}.pdf'},
            )
    except HTTPException as he:
        if he.status_code != 503:
            raise
        logger.warning(f"LibreOffice not ready, serving built-in ReportLab PDF for shared invoice {inv['invoice_id']}")
    except Exception as e:
        logger.warning(f"Custom invoice template render failed, falling back to built-in: {e}")

    clinic = await db.clinics.find_one({"clinic_id": inv["clinic_id"]}, {"_id": 0}) or {}
    patient = await db.patients.find_one({"patient_id": inv["patient_id"]}, {"_id": 0}) or {"name": inv.get("patient_name", ""), "phone": ""}
    visit = await db.visits.find_one({"visit_id": inv.get("visit_id", "")}, {"_id": 0}) if inv.get("visit_id") else None
    images = await _load_letterhead_images(clinic)
    pdf_bytes = await asyncio.to_thread(_generate_invoice_pdf_bytes, inv, clinic, patient, visit, images)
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

    txn = await db.payment_transactions.find_one({"session_id": payload.razorpay_order_id}, {"_id": 0})
    if not txn:
        raise HTTPException(status_code=404, detail="Order not found")
    if txn.get("clinic_id") != user["clinic_id"]:
        raise HTTPException(status_code=403, detail="Order does not belong to this clinic")
    await claim_and_activate_razorpay(payload.razorpay_order_id, payload.razorpay_payment_id, source="verify")
    return {"ok": True, "plan_id": txn.get("plan_id")}


async def claim_and_activate_razorpay(order_id: str, payment_id: str, source: str = "webhook"):
    """Idempotently mark a Razorpay order paid and activate the plan.

    Shared by the browser verify callback and the Razorpay webhook so a
    payment activates exactly once even if the browser closes before
    verify, or both paths race: only the caller that atomically flips
    payment_status to "paid" activates the plan.
    Returns the transaction dict, or None if the order is unknown.
    """
    txn = await db.payment_transactions.find_one({"session_id": order_id}, {"_id": 0})
    if not txn:
        logger.warning(f"Razorpay {source}: unknown order {order_id}")
        return None
    if txn.get("payment_status") == "paid":
        return txn
    claimed = await db.payment_transactions.find_one_and_update(
        {"session_id": order_id, "payment_status": {"$ne": "paid"}},
        {"$set": {
            "status": "complete",
            "payment_status": "paid",
            "payment_id": payment_id,
            "paid_via": source,
            "updated_at": datetime.now(timezone.utc).isoformat(),
        }},
    )
    if not claimed:
        return txn  # another path (verify/webhook) already activated it
    await activate_paid_plan(txn["clinic_id"], txn.get("plan_id"))
    logger.info(f"Razorpay ({source}): clinic {txn['clinic_id']} upgraded to {txn.get('plan_id')}")
    return txn

