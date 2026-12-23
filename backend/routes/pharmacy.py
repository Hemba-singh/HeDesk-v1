"""Pharmacy & inventory module.

Data model (MongoDB, clinic_id-isolated on every query):
  clinic_medicines              catalogue: name, form, strength, gst_pct, reorder_level
  medicine_batches             stock units: batch_number, expiry_date, qty_available, cost_price, mrp
  pharmacy_suppliers           who we buy from
  pharmacy_purchases           stock receiving (items embedded; each item creates a batch)
  pharmacy_dispensations       prescription → dispensing record (items + batch allocations)
  pharmacy_inventory_transactions  immutable ledger of every stock movement
  pharmacy_returns             medicine taken back into stock
  pharmacy_otc_sales           counter sale without a prescription (Schedule H blocked)

Branch stock: batches/purchases/dispensations/OTC sales carry `branch_id`.
Legacy rows without one belong to the default branch (same rule as
clinic_plus.branch_filter_query); reads without branch_id see all branches,
writes resolve to the default branch. FEFO never crosses branches.
Loose quantity: stock stays in packs (`unit`, e.g. strip); a medicine with
pack_size=10 sells loose tablets as qty/10 of a pack at MRP/10 each, so
existing stock/prices need no migration.

Safety guarantees (the Mongo equivalent of the requested RPC/RLS behaviour):
  * stock only ever leaves on `confirm`, never on prescribing or billing
  * FEFO allocation: the batch with the nearest expiry is consumed first
  * every deduction is a conditional update `{qty_available: {$gte: n}}` so stock can
    never go negative, even with two users dispensing at the same time
  * a dispensation is moved pending → processing atomically before any deduction,
    so the same prescription can never be dispensed twice
  * partial allocation failures are rolled back with compensating increments
  * payment status (invoice) and dispensing status are independent
MRP is treated as GST-inclusive (standard Indian pharmacy practice); the GST split is
stored on the dispensation for reporting.
"""
from core import *
from datetime import datetime, timezone, timedelta, date
from fastapi import HTTPException, Depends, Query, UploadFile, File, Form
from fastapi.responses import Response
from pydantic import BaseModel, Field
from pymongo import ReturnDocument
from typing import Optional, List, Literal
import uuid
import csv
import io
import re
import hashlib
import calendar

MEDICINE_FORMS = ["tablet", "capsule", "syrup", "injection", "ointment", "drops", "sachet", "other"]


# ----------------------- models -----------------------

class MedicineCreate(BaseModel):
    name: str
    generic_name: Optional[str] = ""
    form: Literal["tablet", "capsule", "syrup", "injection", "ointment", "drops", "sachet", "other"] = "tablet"
    strength: Optional[str] = ""          # e.g. "500 mg"
    unit: Optional[str] = "unit"          # strip / bottle / vial / tablet
    manufacturer: Optional[str] = ""
    hsn_code: Optional[str] = ""
    gst_pct: float = 12
    reorder_level: float = 10
    default_mrp: Optional[float] = None
    notes: Optional[str] = ""
    pack_size: float = Field(default=1, gt=0)   # loose units per pack (strip of 10 → 10)
    loose_unit: Optional[str] = ""              # tablet / capsule / ml …
    schedule: Optional[str] = ""                # "" | H | H1 | X
    rx_required: bool = False                   # True blocks OTC counter sale


class MedicineUpdate(BaseModel):
    name: Optional[str] = None
    generic_name: Optional[str] = None
    form: Optional[str] = None
    strength: Optional[str] = None
    unit: Optional[str] = None
    manufacturer: Optional[str] = None
    hsn_code: Optional[str] = None
    gst_pct: Optional[float] = None
    reorder_level: Optional[float] = None
    default_mrp: Optional[float] = None
    notes: Optional[str] = None
    is_active: Optional[bool] = None
    pack_size: Optional[float] = Field(default=None, gt=0)
    loose_unit: Optional[str] = None
    schedule: Optional[str] = None
    rx_required: Optional[bool] = None


class SupplierCreate(BaseModel):
    name: str
    phone: Optional[str] = ""
    email: Optional[str] = ""
    gstin: Optional[str] = ""
    address: Optional[str] = ""
    notes: Optional[str] = ""


class PurchaseItem(BaseModel):
    medicine_id: str
    batch_number: str
    expiry_date: str                      # YYYY-MM-DD
    quantity: float = Field(gt=0)
    cost_price: float = 0                 # per unit, what the clinic paid
    mrp: float = Field(gt=0)              # per unit selling price (GST inclusive)


class PurchaseCreate(BaseModel):
    branch_id: Optional[str] = None
    supplier_id: Optional[str] = None
    invoice_number: Optional[str] = ""
    purchase_date: Optional[str] = None
    items: List[PurchaseItem]
    notes: Optional[str] = ""


class DispensationCreate(BaseModel):
    prescription_id: str


class DispenseItemInput(BaseModel):
    medicine_id: str
    quantity: float = Field(ge=0)         # what is actually handed over (0 = not dispensed)
    quantity_unit: Literal["pack", "loose"] = "pack"


class DispenseConfirm(BaseModel):
    branch_id: Optional[str] = None
    items: List[DispenseItemInput]
    billing: Literal["new_invoice", "append_invoice", "no_bill"] = "new_invoice"
    invoice_id: Optional[str] = None      # required when billing == append_invoice
    idempotency_key: Optional[str] = None
    notes: Optional[str] = ""


class ReturnItemInput(BaseModel):
    medicine_id: str
    batch_id: str
    quantity: float = Field(gt=0)


class ReturnCreate(BaseModel):
    dispensation_id: Optional[str] = None
    items: List[ReturnItemInput]
    reason: Optional[str] = ""
    refund_amount: Optional[float] = 0


class OtcItemInput(BaseModel):
    medicine_id: str
    quantity: float = Field(gt=0)
    quantity_unit: Literal["pack", "loose"] = "pack"


class OtcSaleCreate(BaseModel):
    branch_id: Optional[str] = None
    patient_id: Optional[str] = None
    patient_name: Optional[str] = ""
    patient_phone: Optional[str] = ""
    items: List[OtcItemInput]
    billing: Literal["new_invoice", "no_bill"] = "new_invoice"
    payment_amount: float = Field(default=0, ge=0)
    payment_method: Optional[str] = "cash"   # cash | upi | card
    idempotency_key: Optional[str] = None
    notes: Optional[str] = ""


class StockTransfer(BaseModel):
    batch_id: str
    to_branch_id: str
    quantity: float = Field(gt=0)            # in packs (the stock unit)
    notes: Optional[str] = ""


class StockAdjustment(BaseModel):
    batch_id: str
    quantity: float                        # signed: negative = write-off
    reason: str


# ----------------------- helpers -----------------------

def _today() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def _pack_size(med: dict) -> float:
    try:
        return max(float(med.get("pack_size") or 1), 0.001)
    except (TypeError, ValueError):
        return 1.0


def _to_pack_qty(med: dict, quantity: float, quantity_unit: str) -> float:
    """Convert a sold quantity to packs (the stock unit). Loose 6 of a
    strip-of-10 is 0.6 packs, priced at 0.6 × pack MRP by allocation."""
    if quantity_unit == "loose":
        ps = _pack_size(med)
        if ps <= 1:
            raise HTTPException(status_code=400,
                detail=f"{med.get('name')}: set pack size (loose units per {med.get('unit') or 'pack'}) before selling loose")
        return round(float(quantity) / ps, 4)
    return float(quantity)


async def _resolve_branch(clinic_id: str, branch_id: Optional[str]) -> str:
    from routes.clinic_plus import resolve_branch_id
    return await resolve_branch_id(clinic_id, branch_id)


async def _branch_fragment(clinic_id: str, branch_id: Optional[str]) -> dict:
    """{} = all branches; otherwise a fragment where legacy rows without
    branch_id count as the default branch."""
    if not branch_id:
        return {}
    from routes.clinic_plus import branch_filter_query
    return await branch_filter_query(clinic_id, branch_id)


def _with_branch(base: dict, fragment: dict) -> dict:
    return {"$and": [base, fragment]} if fragment else base


async def _ledger(user: dict, *, medicine_id: str, batch_id: Optional[str], txn_type: str,
                  qty_delta: float, ref_type: str, ref_id: str, balance_after: Optional[float] = None,
                  meta: Optional[dict] = None, branch_id: Optional[str] = None):
    """Append an immutable inventory transaction. Never updated, never deleted."""
    await db.pharmacy_inventory_transactions.insert_one({
        "txn_id": f"ptx_{uuid.uuid4().hex[:12]}",
        "clinic_id": user["clinic_id"],
        "branch_id": branch_id,
        "medicine_id": medicine_id,
        "batch_id": batch_id,
        "type": txn_type,                  # purchase_in | dispense_out | return_in | adjustment
        "qty_delta": float(qty_delta),
        "balance_after": balance_after,
        "ref_type": ref_type,
        "ref_id": ref_id,
        "created_by": user.get("user_id"),
        "created_by_name": user.get("name"),
        "created_at": datetime.now(timezone.utc).isoformat(),
        "meta": meta or {},
    })


async def _medicine(clinic_id: str, medicine_id: str) -> dict:
    med = await db.clinic_medicines.find_one(
        {"medicine_id": medicine_id, "clinic_id": clinic_id}, {"_id": 0}
    )
    if not med:
        raise HTTPException(status_code=404, detail="Medicine not found")
    return med


async def _stock_map(clinic_id: str, medicine_ids: List[str], branch_id: Optional[str] = None) -> dict:
    """medicine_id → {stock, batches, nearest_expiry, mrp} from live batch rows.
    branch_id=None aggregates every branch (legacy behaviour)."""
    if not medicine_ids:
        return {}
    match = _with_branch(
        {"clinic_id": clinic_id, "medicine_id": {"$in": medicine_ids}, "qty_available": {"$gt": 0}},
        await _branch_fragment(clinic_id, branch_id))
    pipeline = [
        {"$match": match},
        {"$sort": {"expiry_date": 1}},
        {"$group": {
            "_id": "$medicine_id",
            "stock": {"$sum": "$qty_available"},
            "batches": {"$sum": 1},
            "nearest_expiry": {"$first": "$expiry_date"},
            "mrp": {"$first": "$mrp"},
        }},
    ]
    rows = await db.medicine_batches.aggregate(pipeline).to_list(1000)
    return {
        r["_id"]: {
            "stock": float(r["stock"]),
            "batches": r["batches"],
            "nearest_expiry": r["nearest_expiry"],
            "mrp": float(r["mrp"] or 0),
        }
        for r in rows
    }


async def _allocate_fefo(clinic_id: str, medicine_id: str, quantity: float,
                         branch_id: Optional[str] = None):
    """Consume `quantity` units, nearest expiry first.

    Returns (allocations, allocated_qty). Each conditional update guarantees stock
    never goes negative; concurrent dispensers simply fall through to the next batch.
    Expired batches are never allocated.
    """
    allocations = []
    remaining = float(quantity)
    today = _today()
    batches = await db.medicine_batches.find(
        _with_branch({"clinic_id": clinic_id, "medicine_id": medicine_id, "qty_available": {"$gt": 0},
                      "expiry_date": {"$gte": today}},
                     await _branch_fragment(clinic_id, branch_id)),
        {"_id": 0},
    ).sort("expiry_date", 1).to_list(200)

    for b in batches:
        if remaining <= 0:
            break
        take = min(remaining, float(b["qty_available"]))
        if take <= 0:
            continue
        updated = await db.medicine_batches.find_one_and_update(
            {"batch_id": b["batch_id"], "clinic_id": clinic_id, "qty_available": {"$gte": take}},
            {"$inc": {"qty_available": -take}},
            projection={"_id": 0},
            return_document=ReturnDocument.AFTER,
        )
        if not updated:
            continue  # someone else took it — try the next batch
        allocations.append({
            "batch_id": b["batch_id"],
            "batch_number": b.get("batch_number"),
            "expiry_date": b.get("expiry_date"),
            "qty": take,
            "mrp": float(b.get("mrp") or 0),
            "cost_price": float(b.get("cost_price") or 0),
            "balance_after": float(updated["qty_available"]),
            "branch_id": b.get("branch_id"),
        })
        remaining -= take

    return allocations, round(float(quantity) - remaining, 3)


async def _rollback(clinic_id: str, allocations: List[dict]):
    for a in allocations:
        await db.medicine_batches.update_one(
            {"batch_id": a["batch_id"], "clinic_id": clinic_id},
            {"$inc": {"qty_available": a["qty"]}},
        )


# ----------------------- catalogue -----------------------

@api_router.get("/pharmacy/medicines")
async def list_medicines(
    q: Optional[str] = None,
    low_stock: bool = False,
    include_inactive: bool = False,
    branch_id: Optional[str] = None,
    limit: int = Query(50, le=200),
    user: dict = Depends(require_pharmacy_access),
):
    query = {"clinic_id": user["clinic_id"]}
    if not include_inactive:
        query["is_active"] = {"$ne": False}
    if q:
        query["$or"] = [
            {"name": {"$regex": q, "$options": "i"}},
            {"generic_name": {"$regex": q, "$options": "i"}},
        ]
    meds = await db.clinic_medicines.find(query, {"_id": 0}).sort("name", 1).to_list(limit)
    stock = await _stock_map(user["clinic_id"], [m["medicine_id"] for m in meds], branch_id)
    out = []
    for m in meds:
        s = stock.get(m["medicine_id"], {"stock": 0, "batches": 0, "nearest_expiry": None, "mrp": None})
        m["stock"] = s["stock"]
        m["pack_size"] = _pack_size(m)
        m["loose_stock"] = round(s["stock"] * m["pack_size"], 2) if m["pack_size"] > 1 else s["stock"]
        m["batch_count"] = s["batches"]
        m["nearest_expiry"] = s["nearest_expiry"]
        m["current_mrp"] = s["mrp"] if s["mrp"] else m.get("default_mrp")
        m["is_low_stock"] = s["stock"] <= float(m.get("reorder_level") or 0)
        if low_stock and not m["is_low_stock"]:
            continue
        out.append(m)
    return {"items": out, "count": len(out)}


@api_router.post("/pharmacy/medicines")
async def create_medicine(payload: MedicineCreate, user: dict = Depends(require_pharmacy_access)):
    existing = await db.clinic_medicines.find_one({
        "clinic_id": user["clinic_id"],
        "name": {"$regex": f"^{payload.name.strip()}$", "$options": "i"},
        "strength": payload.strength or "",
    }, {"_id": 0, "medicine_id": 1})
    if existing:
        raise HTTPException(status_code=400, detail="This medicine already exists in the catalogue")
    doc = {
        "medicine_id": f"med_{uuid.uuid4().hex[:12]}",
        "clinic_id": user["clinic_id"],
        **payload.model_dump(),
        "name": payload.name.strip(),
        "is_active": True,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "created_by": user.get("user_id"),
    }
    await db.clinic_medicines.insert_one(doc)
    doc.pop("_id", None)
    await log_audit(user, "pharmacy.medicine_created", "medicine", doc["medicine_id"], {"name": doc["name"]})
    return {**doc, "stock": 0, "batch_count": 0, "is_low_stock": True}


@api_router.put("/pharmacy/medicines/{medicine_id}")
async def update_medicine(medicine_id: str, payload: MedicineUpdate, user: dict = Depends(require_pharmacy_access)):
    await _medicine(user["clinic_id"], medicine_id)
    updates = {k: v for k, v in payload.model_dump().items() if v is not None}
    if updates:
        await db.clinic_medicines.update_one(
            {"medicine_id": medicine_id, "clinic_id": user["clinic_id"]}, {"$set": updates}
        )
        await log_audit(user, "pharmacy.medicine_updated", "medicine", medicine_id, updates)
    return await db.clinic_medicines.find_one({"medicine_id": medicine_id}, {"_id": 0})


@api_router.delete("/pharmacy/medicines/{medicine_id}")
async def deactivate_medicine(medicine_id: str, user: dict = Depends(require_pharmacy_access)):
    """Soft delete — history and ledger rows must stay intact."""
    await _medicine(user["clinic_id"], medicine_id)
    await db.clinic_medicines.update_one(
        {"medicine_id": medicine_id, "clinic_id": user["clinic_id"]}, {"$set": {"is_active": False}}
    )
    await log_audit(user, "pharmacy.medicine_deactivated", "medicine", medicine_id, {})
    return {"ok": True}


@api_router.get("/pharmacy/medicines/{medicine_id}/batches")
async def medicine_batches(medicine_id: str, branch_id: Optional[str] = None,
                           user: dict = Depends(require_pharmacy_access)):
    await _medicine(user["clinic_id"], medicine_id)
    batches = await db.medicine_batches.find(
        _with_branch({"clinic_id": user["clinic_id"], "medicine_id": medicine_id},
                     await _branch_fragment(user["clinic_id"], branch_id)), {"_id": 0}
    ).sort("expiry_date", 1).to_list(200)
    today = _today()
    for b in batches:
        b["is_expired"] = (b.get("expiry_date") or "") < today
    return {"items": batches, "count": len(batches)}


# ----------------------- suppliers -----------------------

@api_router.get("/pharmacy/suppliers")
async def list_suppliers(user: dict = Depends(require_pharmacy_access)):
    items = await db.pharmacy_suppliers.find(
        {"clinic_id": user["clinic_id"], "is_active": {"$ne": False}}, {"_id": 0}
    ).sort("name", 1).to_list(200)
    return {"items": items, "count": len(items)}


@api_router.post("/pharmacy/suppliers")
async def create_supplier(payload: SupplierCreate, user: dict = Depends(require_pharmacy_access)):
    doc = {
        "supplier_id": f"sup_{uuid.uuid4().hex[:12]}",
        "clinic_id": user["clinic_id"],
        **payload.model_dump(),
        "is_active": True,
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    await db.pharmacy_suppliers.insert_one(doc)
    doc.pop("_id", None)
    await log_audit(user, "pharmacy.supplier_created", "supplier", doc["supplier_id"], {"name": doc["name"]})
    return doc


@api_router.delete("/pharmacy/suppliers/{supplier_id}")
async def deactivate_supplier(supplier_id: str, user: dict = Depends(require_pharmacy_access)):
    r = await db.pharmacy_suppliers.update_one(
        {"supplier_id": supplier_id, "clinic_id": user["clinic_id"]}, {"$set": {"is_active": False}}
    )
    if not r.matched_count:
        raise HTTPException(status_code=404, detail="Supplier not found")
    return {"ok": True}


# ----------------------- stock receiving -----------------------

@api_router.post("/pharmacy/purchases")
async def create_purchase(payload: PurchaseCreate, user: dict = Depends(require_pharmacy_access)):
    """Receive stock. Every line creates (or tops up) a batch and writes a ledger row."""
    clinic_id = user["clinic_id"]
    branch_id = await _resolve_branch(clinic_id, payload.branch_id)
    supplier = None
    if payload.supplier_id:
        supplier = await db.pharmacy_suppliers.find_one(
            {"supplier_id": payload.supplier_id, "clinic_id": clinic_id}, {"_id": 0}
        )
        if not supplier:
            raise HTTPException(status_code=404, detail="Supplier not found")

    purchase_id = f"pur_{uuid.uuid4().hex[:12]}"
    now_iso = datetime.now(timezone.utc).isoformat()
    items_out = []
    total_cost = 0.0

    for item in payload.items:
        med = await _medicine(clinic_id, item.medicine_id)
        if item.expiry_date < _today():
            raise HTTPException(status_code=400, detail=f"{med['name']}: expiry date is in the past")
        existing = await db.medicine_batches.find_one(_with_branch({
            "clinic_id": clinic_id, "medicine_id": item.medicine_id,
            "batch_number": item.batch_number, "expiry_date": item.expiry_date,
        }, await _branch_fragment(clinic_id, branch_id)), {"_id": 0})
        if existing:
            batch = await db.medicine_batches.find_one_and_update(
                {"batch_id": existing["batch_id"], "clinic_id": clinic_id},
                {"$inc": {"qty_available": item.quantity, "qty_received": item.quantity},
                 "$set": {"mrp": item.mrp, "cost_price": item.cost_price, "updated_at": now_iso,
                          "branch_id": branch_id}},
                projection={"_id": 0},
                return_document=ReturnDocument.AFTER,
            )
            batch_id = batch["batch_id"]
            balance = float(batch["qty_available"])
        else:
            batch_id = f"bat_{uuid.uuid4().hex[:12]}"
            await db.medicine_batches.insert_one({
                "batch_id": batch_id,
                "clinic_id": clinic_id,
                "branch_id": branch_id,
                "medicine_id": item.medicine_id,
                "medicine_name": med["name"],
                "batch_number": item.batch_number,
                "expiry_date": item.expiry_date,
                "qty_received": item.quantity,
                "qty_available": item.quantity,
                "cost_price": item.cost_price,
                "mrp": item.mrp,
                "supplier_id": payload.supplier_id,
                "supplier_name": (supplier or {}).get("name"),
                "purchase_id": purchase_id,
                "received_at": now_iso,
            })
            balance = float(item.quantity)

        line_total = round(item.quantity * item.cost_price, 2)
        total_cost += line_total
        items_out.append({
            "medicine_id": item.medicine_id,
            "medicine_name": med["name"],
            "batch_id": batch_id,
            "batch_number": item.batch_number,
            "expiry_date": item.expiry_date,
            "quantity": item.quantity,
            "cost_price": item.cost_price,
            "mrp": item.mrp,
            "line_total": line_total,
        })
        await _ledger(user, medicine_id=item.medicine_id, batch_id=batch_id, txn_type="purchase_in",
                      qty_delta=item.quantity, ref_type="purchase", ref_id=purchase_id,
                      balance_after=balance, branch_id=branch_id,
                      meta={"batch_number": item.batch_number})

    doc = {
        "purchase_id": purchase_id,
        "clinic_id": clinic_id,
        "branch_id": branch_id,
        "supplier_id": payload.supplier_id,
        "supplier_name": (supplier or {}).get("name"),
        "invoice_number": payload.invoice_number or "",
        "purchase_date": payload.purchase_date or _today(),
        "items": items_out,
        "total_amount": round(total_cost, 2),
        "notes": payload.notes or "",
        "created_by": user.get("user_id"),
        "created_by_name": user.get("name"),
        "created_at": now_iso,
    }
    await db.pharmacy_purchases.insert_one(doc)
    doc.pop("_id", None)
    await log_audit(user, "pharmacy.stock_received", "purchase", purchase_id, {
        "supplier_id": payload.supplier_id, "lines": len(items_out), "total_amount": doc["total_amount"],
    })
    return doc


@api_router.get("/pharmacy/purchases")
async def list_purchases(limit: int = Query(50, le=200), branch_id: Optional[str] = None,
                         user: dict = Depends(require_pharmacy_access)):
    items = await db.pharmacy_purchases.find(
        _with_branch({"clinic_id": user["clinic_id"]},
                     await _branch_fragment(user["clinic_id"], branch_id)), {"_id": 0}
    ).sort("created_at", -1).to_list(limit)
    return {"items": items, "count": len(items)}


@api_router.post("/pharmacy/stock/adjust")
async def adjust_stock(payload: StockAdjustment, user: dict = Depends(require_pharmacy_access)):
    """Manual correction / expiry write-off. Negative quantities can never go below zero."""
    clinic_id = user["clinic_id"]
    batch = await db.medicine_batches.find_one({"batch_id": payload.batch_id, "clinic_id": clinic_id}, {"_id": 0})
    if not batch:
        raise HTTPException(status_code=404, detail="Batch not found")
    qty = float(payload.quantity)
    if qty == 0:
        raise HTTPException(status_code=400, detail="Quantity cannot be zero")
    cond = {"batch_id": payload.batch_id, "clinic_id": clinic_id}
    if qty < 0:
        cond["qty_available"] = {"$gte": abs(qty)}
    updated = await db.medicine_batches.find_one_and_update(
        cond, {"$inc": {"qty_available": qty}}, projection={"_id": 0}, return_document=ReturnDocument.AFTER
    )
    if not updated:
        raise HTTPException(status_code=400, detail="Not enough stock in this batch")
    await _ledger(user, medicine_id=batch["medicine_id"], batch_id=payload.batch_id, txn_type="adjustment",
                  qty_delta=qty, ref_type="adjustment", ref_id=payload.batch_id,
                  balance_after=float(updated["qty_available"]), branch_id=batch.get("branch_id"),
                  meta={"reason": payload.reason})
    await log_audit(user, "pharmacy.stock_adjusted", "batch", payload.batch_id,
                    {"quantity": qty, "reason": payload.reason})
    return updated


# ----------------------- dispensing -----------------------

async def _match_catalogue(clinic_id: str, med_name: str) -> Optional[dict]:
    """Best-effort match of a free-typed prescription line to a catalogue medicine."""
    if not med_name:
        return None
    base = med_name.strip()
    exact = await db.clinic_medicines.find_one(
        {"clinic_id": clinic_id, "is_active": {"$ne": False},
         "name": {"$regex": f"^{base}$", "$options": "i"}}, {"_id": 0}
    )
    if exact:
        return exact
    return await db.clinic_medicines.find_one(
        {"clinic_id": clinic_id, "is_active": {"$ne": False},
         "name": {"$regex": base.split()[0], "$options": "i"}}, {"_id": 0}
    )


async def _net_dispensed_by_medicine(clinic_id: str, prescription_id: str) -> dict:
    """medicine_id → units already handed over for this prescription (dispensed − returned).

    Used to cap cumulative dispensing: a prescription can never hand over more than
    the doctor prescribed, even across several dispensing sessions.
    """
    dispensations = await db.pharmacy_dispensations.find(
        {"clinic_id": clinic_id, "prescription_id": prescription_id,
         "status": {"$in": ["dispensed", "partially_dispensed", "processing"]}},
        {"_id": 0, "dispensation_id": 1, "items": 1},
    ).to_list(100)
    net = {}
    for d in dispensations:
        for i in (d.get("items") or []):
            mid = i.get("medicine_id")
            if mid:
                net[mid] = net.get(mid, 0) + float(i.get("dispensed_quantity") or 0)
    if dispensations:
        returns = await db.pharmacy_returns.find(
            {"clinic_id": clinic_id, "dispensation_id": {"$in": [d["dispensation_id"] for d in dispensations]}},
            {"_id": 0, "items": 1},
        ).to_list(200)
        for r in returns:
            for i in (r.get("items") or []):
                mid = i.get("medicine_id")
                if mid:
                    net[mid] = net.get(mid, 0) - float(i.get("quantity") or 0)
    return {k: max(v, 0) for k, v in net.items()}


@api_router.get("/pharmacy/prescriptions/pending")
async def pending_prescriptions(
    days: int = Query(2, le=30),
    branch_id: Optional[str] = None,
    user: dict = Depends(require_pharmacy_access),
):
    """Finalized prescriptions that still need dispensing (reception worklist)."""
    clinic_id = user["clinic_id"]
    since = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
    rxs = await db.prescriptions.find(
        {"clinic_id": clinic_id, "created_at": {"$gte": since}}, {"_id": 0}
    ).sort("created_at", -1).to_list(100)

    done = await db.pharmacy_dispensations.find(
        {"clinic_id": clinic_id, "prescription_id": {"$in": [r["prescription_id"] for r in rxs]}},
        {"_id": 0, "prescription_id": 1, "status": 1, "dispensation_id": 1, "invoice_id": 1},
    ).to_list(200)
    by_rx = {d["prescription_id"]: d for d in done}

    out = []
    for rx in rxs:
        disp = by_rx.get(rx["prescription_id"])
        meds = rx.get("medicines") or []
        ids = [m.get("medicine_id") for m in meds if m.get("medicine_id")]
        matched = []
        for m in meds:
            cat = None
            if m.get("medicine_id"):
                cat = await db.clinic_medicines.find_one(
                    {"medicine_id": m["medicine_id"], "clinic_id": clinic_id}, {"_id": 0}
                )
            if not cat:
                cat = await _match_catalogue(clinic_id, m.get("name"))
            if cat:
                ids.append(cat["medicine_id"])
            matched.append({**m, "catalogue": cat})
        stock = await _stock_map(clinic_id, list({i for i in ids if i}), branch_id)
        net_given = await _net_dispensed_by_medicine(clinic_id, rx["prescription_id"])
        items = []
        for m in matched:
            cat = m.pop("catalogue", None)
            s = stock.get((cat or {}).get("medicine_id"), {}) if cat else {}
            prescribed = float(m.get("quantity") or 0)
            given = float(net_given.get((cat or {}).get("medicine_id"), 0)) if cat else 0
            remaining = max(prescribed - given, 0) if prescribed else None
            items.append({
                "name": m.get("name"),
                "dosage": m.get("dosage"),
                "frequency": m.get("frequency"),
                "duration": m.get("duration"),
                "instructions": m.get("instructions"),
                "requested_quantity": m.get("quantity"),
                "dispensed_quantity": given,
                "remaining_quantity": remaining,
                "medicine_id": (cat or {}).get("medicine_id"),
                "in_catalogue": bool(cat),
                "unit": (cat or {}).get("unit"),
                "gst_pct": (cat or {}).get("gst_pct"),
                "mrp": s.get("mrp") or (cat or {}).get("default_mrp"),
                "available_stock": s.get("stock", 0),
                "pack_size": _pack_size(cat) if cat else 1,
                "loose_unit": (cat or {}).get("loose_unit") or "",
                "nearest_expiry": s.get("nearest_expiry"),
            })
        # Off the worklist once nothing is left to hand over. A medicine with no
        # prescribed quantity counts as handled as soon as it has been dispensed once;
        # a returned unit makes the prescription dispensable again.
        catalogue_items = [i for i in items if i["medicine_id"]]
        already_handled = bool(disp and disp.get("status") in ("dispensed", "partially_dispensed"))

        def _outstanding(i):
            if i["remaining_quantity"] is None:
                return not already_handled   # no quantity on the prescription
            return i["remaining_quantity"] > 0

        if catalogue_items and not any(_outstanding(i) for i in catalogue_items):
            continue
        out.append({
            "prescription_id": rx["prescription_id"],
            "patient_id": rx.get("patient_id"),
            "patient_name": rx.get("patient_name"),
            "doctor_name": rx.get("doctor_name"),
            "appointment_id": rx.get("appointment_id"),
            "date": rx.get("date"),
            "created_at": rx.get("created_at"),
            "diagnosis": rx.get("diagnosis"),
            "items": items,
            "dispensation": disp,
        })
    return {"items": out, "count": len(out)}


@api_router.post("/pharmacy/dispensations")
async def create_dispensation(payload: DispensationCreate, user: dict = Depends(require_pharmacy_access)):
    """Open a dispensing record for a prescription (no stock moves yet)."""
    clinic_id = user["clinic_id"]
    rx = await db.prescriptions.find_one(
        {"prescription_id": payload.prescription_id, "clinic_id": clinic_id}, {"_id": 0}
    )
    if not rx:
        raise HTTPException(status_code=404, detail="Prescription not found")
    existing = await db.pharmacy_dispensations.find_one(
        {"clinic_id": clinic_id, "prescription_id": payload.prescription_id,
         "status": {"$in": ["pending", "partially_dispensed"]}}, {"_id": 0}
    )
    if existing:
        return existing

    items = []
    for m in (rx.get("medicines") or []):
        cat = None
        if m.get("medicine_id"):
            cat = await db.clinic_medicines.find_one(
                {"medicine_id": m["medicine_id"], "clinic_id": clinic_id}, {"_id": 0}
            )
        if not cat:
            cat = await _match_catalogue(clinic_id, m.get("name"))
        items.append({
            "medicine_id": (cat or {}).get("medicine_id"),
            "name": m.get("name"),
            "unit": (cat or {}).get("unit", "unit"),
            "gst_pct": (cat or {}).get("gst_pct", 0),
            "prescribed_quantity": float(m.get("quantity") or 0),
            "dispensed_quantity": 0,
            "allocations": [],
            "line_total": 0,
        })
    doc = {
        "dispensation_id": f"dsp_{uuid.uuid4().hex[:12]}",
        "clinic_id": clinic_id,
        "prescription_id": payload.prescription_id,
        "patient_id": rx.get("patient_id"),
        "patient_name": rx.get("patient_name"),
        "doctor_id": rx.get("doctor_id"),
        "doctor_name": rx.get("doctor_name"),
        "appointment_id": rx.get("appointment_id"),
        "status": "pending",                 # pending | partially_dispensed | dispensed | cancelled
        "items": items,
        "subtotal": 0,
        "gst_amount": 0,
        "total": 0,
        "invoice_id": None,
        "created_by": user.get("user_id"),
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    await db.pharmacy_dispensations.insert_one(doc)
    doc.pop("_id", None)
    return doc


@api_router.post("/pharmacy/dispensations/{dispensation_id}/confirm")
async def confirm_dispensation(
    dispensation_id: str,
    payload: DispenseConfirm,
    user: dict = Depends(require_pharmacy_access),
):
    """Hand over the medicine: deduct stock (FEFO), write the ledger and bill it.

    This is the ONLY place stock leaves the clinic. Guarded against double dispensing
    by an atomic pending → processing status move plus an optional idempotency key.
    """
    clinic_id = user["clinic_id"]

    if payload.idempotency_key:
        prior = await db.pharmacy_dispensations.find_one(
            {"clinic_id": clinic_id, "idempotency_key": payload.idempotency_key}, {"_id": 0}
        )
        if prior:
            return prior

    branch_id = await _resolve_branch(clinic_id, payload.branch_id)
    requested = {i.medicine_id: (float(i.quantity), i.quantity_unit)
                 for i in payload.items if i.quantity > 0}
    if not requested:
        raise HTTPException(status_code=400, detail="Nothing to dispense")

    # Atomic claim — a second confirm for the same record gets 409
    claimed = await db.pharmacy_dispensations.find_one_and_update(
        {"dispensation_id": dispensation_id, "clinic_id": clinic_id,
         "status": {"$in": ["pending", "partially_dispensed"]}},
        {"$set": {"status": "processing", "processing_at": datetime.now(timezone.utc).isoformat()}},
        projection={"_id": 0},
        return_document=ReturnDocument.AFTER,
    )
    if not claimed:
        current = await db.pharmacy_dispensations.find_one(
            {"dispensation_id": dispensation_id, "clinic_id": clinic_id}, {"_id": 0}
        )
        if not current:
            raise HTTPException(status_code=404, detail="Dispensation not found")
        raise HTTPException(
            status_code=409,
            detail=f"This prescription is already '{current.get('status')}' — it cannot be dispensed again.",
        )

    all_allocations = []
    items_out = []
    new_charges = []   # only the units handed over in THIS confirm get billed
    subtotal = 0.0
    gst_total = 0.0
    # Cumulative guard: units already handed over for THIS prescription (minus returns).
    # The claimed record's own earlier quantities are included, so re-confirming a
    # partially dispensed record can only ever top up to the prescribed amount.
    net_given = await _net_dispensed_by_medicine(clinic_id, claimed["prescription_id"])
    try:
        for item in claimed["items"]:
            med_id = item.get("medicine_id")
            qty_raw, qty_unit = requested.get(med_id, (0, "pack")) if med_id else (0, "pack")
            prev_qty = float(item.get("dispensed_quantity") or 0)
            prev_allocs = list(item.get("allocations") or [])
            prev_total = float(item.get("line_total") or 0)
            if qty_raw <= 0:
                items_out.append({**item, "dispensed_quantity": prev_qty,
                                  "allocations": prev_allocs, "line_total": prev_total})
                if prev_qty > 0:
                    subtotal += prev_total
                    gst_total += float(item.get("gst_amount") or 0)
                continue
            med = await _medicine(clinic_id, med_id)
            qty = _to_pack_qty(med, qty_raw, qty_unit)   # stock/pricing are per pack
            prescribed = float(item.get("prescribed_quantity") or 0)
            already = float(net_given.get(med_id, 0))
            if prescribed > 0 and already + qty > prescribed + 0.001:
                await _rollback(clinic_id, all_allocations)
                await db.pharmacy_dispensations.update_one(
                    {"dispensation_id": dispensation_id},
                    {"$set": {"status": "partially_dispensed" if already > 0 else "pending"}},
                )
                remaining = max(prescribed - already, 0)
                raise HTTPException(
                    status_code=409,
                    detail=(f"{med['name']}: {already:g} of {prescribed:g} already dispensed — "
                            f"only {remaining:g} left on this prescription"),
                )
            allocations, allocated = await _allocate_fefo(clinic_id, med_id, qty, branch_id)
            all_allocations.extend(allocations)
            if allocated < qty - 0.0001:
                await _rollback(clinic_id, all_allocations)
                await db.pharmacy_dispensations.update_one(
                    {"dispensation_id": dispensation_id},
                    {"$set": {"status": "partially_dispensed" if already > 0 else "pending"}},
                )
                raise HTTPException(
                    status_code=409,
                    detail=f"Only {allocated} of {qty} {med.get('unit') or 'units'} of {med['name']} are in stock",
                )
            line_total = round(prev_total + sum(a["qty"] * a["mrp"] for a in allocations), 2)
            new_amount = round(sum(a["qty"] * a["mrp"] for a in allocations), 2)
            new_charges.append({
                "name": med["name"],
                "unit": med.get("unit", "unit"),
                "quantity": allocated,
                "amount": new_amount,
            })
            gst_pct = float(med.get("gst_pct") or 0)
            # MRP is GST inclusive → split out the tax component for reporting
            gst_amount = round(line_total - (line_total / (1 + gst_pct / 100)), 2) if gst_pct else 0
            subtotal += line_total
            gst_total += gst_amount
            items_out.append({
                **item,
                "medicine_id": med_id,
                "name": med["name"],
                "unit": med.get("unit", "unit"),
                "gst_pct": gst_pct,
                "gst_amount": gst_amount,
                "dispensed_quantity": round(prev_qty + allocated, 3),
                "allocations": prev_allocs + allocations,
                "line_total": line_total,
            })
            for a in allocations:
                await _ledger(user, medicine_id=med_id, batch_id=a["batch_id"], txn_type="dispense_out",
                              qty_delta=-a["qty"], ref_type="dispensation", ref_id=dispensation_id,
                              balance_after=a["balance_after"], branch_id=branch_id,
                              meta={"patient_id": claimed.get("patient_id"), "batch_number": a["batch_number"],
                                    "sold_quantity": qty_raw, "sold_unit": qty_unit})
    except HTTPException:
        raise
    except Exception as e:
        await _rollback(clinic_id, all_allocations)
        await db.pharmacy_dispensations.update_one(
            {"dispensation_id": dispensation_id}, {"$set": {"status": "pending"}}
        )
        raise HTTPException(status_code=500, detail=f"Dispensing failed: {e}")

    total = round(subtotal, 2)                       # cumulative value of this dispensation
    charged_now = round(sum(c["amount"] for c in new_charges), 2)   # value handed over in this confirm
    fully = all(
        (i.get("dispensed_quantity") or 0) >= (i.get("prescribed_quantity") or 0)
        for i in items_out if i.get("medicine_id")
    )
    now_iso = datetime.now(timezone.utc).isoformat()

    # Billing — independent of dispensing status. Only the newly handed-over units are
    # billed, so topping up a partial dispensing never double-charges the patient.
    invoice_id = claimed.get("invoice_id")
    invoice_doc = None
    if payload.billing != "no_bill" and charged_now > 0:
        line_items = [
            {"description": f"{c['name']} ({c['quantity']:g} {c['unit']})",
             "quantity": c["quantity"], "unit_price": round(c["amount"] / c["quantity"], 2)}
            for c in new_charges if c["quantity"] > 0
        ]
        if payload.billing == "append_invoice":
            if not payload.invoice_id:
                raise HTTPException(status_code=400, detail="invoice_id is required to append to an existing bill")
            inv = await db.invoices.find_one(
                {"invoice_id": payload.invoice_id, "clinic_id": clinic_id}, {"_id": 0}
            )
            if not inv:
                raise HTTPException(status_code=404, detail="Invoice not found")
            if inv.get("status") in ("paid", "cancelled"):
                raise HTTPException(status_code=400, detail=f"Invoice is already {inv['status']} — create a separate pharmacy bill")
            merged_items = list(inv.get("items") or []) + line_items
            new_subtotal = round(sum(float(i.get("quantity", 1)) * float(i["unit_price"]) for i in merged_items), 2)
            disc = float((inv.get("discount") or {}).get("amount") or 0)
            tax_amt = float(inv.get("tax_amount") or 0)
            new_total = round(new_subtotal - disc + tax_amt, 2)
            paid = float(inv.get("paid_amount") or 0)
            await db.invoices.update_one(
                {"invoice_id": payload.invoice_id, "clinic_id": clinic_id},
                {"$set": {
                    "items": merged_items,
                    "subtotal": new_subtotal,
                    "amount": new_total,
                    "total": new_total,
                    "balance_due": round(max(new_total - paid, 0), 2),
                    "status": "paid" if paid + 0.01 >= new_total else ("partial" if paid > 0 else "unpaid"),
                    "updated_at": now_iso,
                }},
            )
            invoice_id = payload.invoice_id
            invoice_doc = await db.invoices.find_one({"invoice_id": invoice_id}, {"_id": 0})
        else:
            invoice_id = f"inv_{uuid.uuid4().hex[:12]}"
            invoice_doc = {
                "invoice_id": invoice_id,
                "clinic_id": clinic_id,
                "branch_id": branch_id,
                "patient_id": claimed.get("patient_id"),
                "patient_name": claimed.get("patient_name"),
                "appointment_id": claimed.get("appointment_id"),
                "visit_id": None,
                "source": "pharmacy",
                "dispensation_id": dispensation_id,
                "items": line_items,
                "subtotal": charged_now,
                "discount": None,
                "tax_pct": 0,
                "tax_amount": 0,
                "amount": charged_now,
                "total": charged_now,
                "paid_amount": 0,
                "balance_due": charged_now,
                "payments": [],
                "status": "unpaid",
                "notes": f"Pharmacy · prescription {claimed.get('prescription_id')}",
                "share_token": uuid.uuid4().hex,
                "created_at": now_iso,
                "created_by": user.get("user_id"),
            }
            await db.invoices.insert_one(invoice_doc)
            invoice_doc.pop("_id", None)
        await log_audit(user, "pharmacy.invoice_created", "invoice", invoice_id, {
            "dispensation_id": dispensation_id, "mode": payload.billing, "amount": charged_now,
        })

    final = await db.pharmacy_dispensations.find_one_and_update(
        {"dispensation_id": dispensation_id, "clinic_id": clinic_id},
        {"$set": {
            "status": "dispensed" if fully else "partially_dispensed",
            "items": items_out,
            "subtotal": total,
            "gst_amount": round(gst_total, 2),
            "total": total,
            "invoice_id": invoice_id,
            "branch_id": branch_id,
            "billing_mode": payload.billing,
            "dispensed_by": user.get("user_id"),
            "dispensed_by_name": user.get("name"),
            "dispensed_at": now_iso,
            "notes": payload.notes or claimed.get("notes", ""),
            "idempotency_key": payload.idempotency_key,
        }},
        projection={"_id": 0},
        return_document=ReturnDocument.AFTER,
    )
    await log_audit(user, "pharmacy.dispensed", "dispensation", dispensation_id, {
        "patient_id": claimed.get("patient_id"),
        "items": [{"medicine_id": i.get("medicine_id"), "qty": i.get("dispensed_quantity")} for i in items_out],
        "total": total, "invoice_id": invoice_id, "status": final["status"],
    })
    return {**final, "invoice": invoice_doc}


@api_router.get("/pharmacy/dispensations")
async def list_dispensations(
    status: Optional[str] = None,
    patient_id: Optional[str] = None,
    limit: int = Query(50, le=200),
    user: dict = Depends(require_pharmacy_access),
):
    query = {"clinic_id": user["clinic_id"]}
    if status:
        query["status"] = status
    if patient_id:
        query["patient_id"] = patient_id
    items = await db.pharmacy_dispensations.find(query, {"_id": 0}).sort("created_at", -1).to_list(limit)
    disp_ids = [i["dispensation_id"] for i in items]
    inv_ids = [i["invoice_id"] for i in items if i.get("invoice_id")]
    invoices = await db.invoices.find(
        {"clinic_id": user["clinic_id"],
         "$or": [{"dispensation_id": {"$in": disp_ids}}, {"invoice_id": {"$in": inv_ids}}]},
        {"_id": 0, "invoice_id": 1, "dispensation_id": 1, "status": 1,
         "total": 1, "paid_amount": 1, "balance_due": 1},
    ).to_list(300) if disp_ids else []

    for it in items:
        linked = [
            inv for inv in invoices
            if inv.get("dispensation_id") == it["dispensation_id"] or inv["invoice_id"] == it.get("invoice_id")
        ]
        it["invoices"] = linked
        it["invoice"] = linked[0] if linked else None
        if not linked:
            it["payment_status"] = "no_bill"
        elif all(inv.get("status") == "paid" for inv in linked):
            it["payment_status"] = "paid"
        elif any(inv.get("status") in ("paid", "partial") for inv in linked):
            it["payment_status"] = "partial"
        else:
            it["payment_status"] = "unpaid"
        it["billed_total"] = round(sum(float(inv.get("total") or 0) for inv in linked), 2)
        it["paid_total"] = round(sum(float(inv.get("paid_amount") or 0) for inv in linked), 2)
    return {"items": items, "count": len(items)}


@api_router.post("/pharmacy/dispensations/{dispensation_id}/cancel")
async def cancel_dispensation(dispensation_id: str, user: dict = Depends(require_pharmacy_access)):
    """Cancel a dispensing record that has not handed anything over yet."""
    d = await db.pharmacy_dispensations.find_one_and_update(
        {"dispensation_id": dispensation_id, "clinic_id": user["clinic_id"], "status": "pending"},
        {"$set": {"status": "cancelled", "cancelled_at": datetime.now(timezone.utc).isoformat()}},
        projection={"_id": 0},
        return_document=ReturnDocument.AFTER,
    )
    if not d:
        raise HTTPException(status_code=409, detail="Only a pending dispensation can be cancelled — use a return instead")
    await log_audit(user, "pharmacy.dispensation_cancelled", "dispensation", dispensation_id, {})
    return d



# ----------------------- OTC counter sale + branch transfer -----------------------

@api_router.post("/pharmacy/otc-sales")
async def create_otc_sale(payload: OtcSaleCreate, user: dict = Depends(require_pharmacy_access)):
    """Quick counter sale without a prescription: search → bill → stock out.

    Schedule H/H1/X (or rx_required) medicines are refused — those must go
    through prescription dispensing. Stock leaves FEFO from one branch only,
    atomically per batch, with full rollback if any line is short.
    """
    clinic_id = user["clinic_id"]
    branch_id = await _resolve_branch(clinic_id, payload.branch_id)
    if payload.idempotency_key:
        prior = await db.pharmacy_otc_sales.find_one(
            {"clinic_id": clinic_id, "idempotency_key": payload.idempotency_key}, {"_id": 0})
        if prior:
            return prior
    # Merge duplicate lines (same medicine + unit) before allocating
    merged: dict = {}
    for i in payload.items:
        merged[(i.medicine_id, i.quantity_unit)] = merged.get((i.medicine_id, i.quantity_unit), 0) + float(i.quantity)
    if not merged:
        raise HTTPException(status_code=400, detail="Nothing to sell")

    sale_id = f"otc_{uuid.uuid4().hex[:12]}"
    now_iso = datetime.now(timezone.utc).isoformat()
    all_allocations, items_out = [], []
    total = gst_total = 0.0
    try:
        for (med_id, unit), qty_raw in merged.items():
            med = await _medicine(clinic_id, med_id)
            if med.get("rx_required") or str(med.get("schedule") or "").upper() in ("H", "H1", "X"):
                raise HTTPException(status_code=400, detail=(
                    f"{med['name']} is Schedule {med.get('schedule') or 'H'} / prescription-only — "
                    "dispense it against a prescription, not as an OTC sale"))
            qty = _to_pack_qty(med, qty_raw, unit)
            allocations, allocated = await _allocate_fefo(clinic_id, med_id, qty, branch_id)
            all_allocations.extend(allocations)
            if allocated < qty - 0.0001:
                raise HTTPException(status_code=409, detail=(
                    f"Only {allocated:g} {med.get('unit') or 'units'} of {med['name']} in stock at this branch"))
            amount = round(sum(a["qty"] * a["mrp"] for a in allocations), 2)
            gst_pct = float(med.get("gst_pct") or 0)
            gst_amount = round(amount - amount / (1 + gst_pct / 100), 2) if gst_pct else 0
            total += amount
            gst_total += gst_amount
            items_out.append({
                "medicine_id": med_id, "name": med["name"], "unit": med.get("unit", "unit"),
                "loose_unit": med.get("loose_unit") or "", "pack_size": _pack_size(med),
                "quantity": qty_raw, "quantity_unit": unit, "pack_quantity": qty,
                "allocations": allocations, "amount": amount,
                "gst_pct": gst_pct, "gst_amount": gst_amount,
            })
            for a in allocations:
                await _ledger(user, medicine_id=med_id, batch_id=a["batch_id"], txn_type="otc_out",
                              qty_delta=-a["qty"], ref_type="otc_sale", ref_id=sale_id,
                              balance_after=a["balance_after"], branch_id=branch_id,
                              meta={"batch_number": a["batch_number"],
                                    "sold_quantity": qty_raw, "sold_unit": unit})
    except HTTPException:
        await _rollback(clinic_id, all_allocations)
        raise
    except Exception as e:
        await _rollback(clinic_id, all_allocations)
        raise HTTPException(status_code=500, detail=f"OTC sale failed: {e}")

    total = round(total, 2)
    invoice_doc = None
    invoice_id = None
    if payload.billing != "no_bill" and total > 0:
        paid = round(min(float(payload.payment_amount or 0), total), 2)
        invoice_id = f"inv_{uuid.uuid4().hex[:12]}"
        invoice_doc = {
            "invoice_id": invoice_id, "clinic_id": clinic_id, "branch_id": branch_id,
            "patient_id": payload.patient_id,
            "patient_name": (payload.patient_name or "").strip() or "Walk-in",
            "patient_phone": (payload.patient_phone or "").strip(),
            "appointment_id": None, "visit_id": None, "source": "pharmacy_otc",
            "otc_sale_id": sale_id,
            "items": [{"description": (f"{i['name']} ({i['quantity']:g} "
                                       f"{i['loose_unit'] if i['quantity_unit'] == 'loose' else i['unit']})"),
                       "quantity": i["quantity"],
                       "unit_price": round(i["amount"] / i["quantity"], 2)} for i in items_out],
            "subtotal": total, "discount": None, "tax_pct": 0, "tax_amount": 0,
            "amount": total, "total": total, "paid_amount": paid,
            "balance_due": round(total - paid, 2),
            "payments": ([{"amount": paid, "method": payload.payment_method or "cash",
                           "received_at": now_iso, "received_by": user.get("user_id")}] if paid > 0 else []),
            "status": "paid" if paid + 0.01 >= total else ("partial" if paid > 0 else "unpaid"),
            "notes": "Pharmacy OTC counter sale",
            "share_token": uuid.uuid4().hex,
            "created_at": now_iso, "created_by": user.get("user_id"),
        }
        await db.invoices.insert_one(invoice_doc)
        invoice_doc.pop("_id", None)

    doc = {
        "sale_id": sale_id, "clinic_id": clinic_id, "branch_id": branch_id,
        "patient_id": payload.patient_id,
        "patient_name": (payload.patient_name or "").strip() or "Walk-in",
        "patient_phone": (payload.patient_phone or "").strip(),
        "items": items_out, "total": total, "gst_amount": round(gst_total, 2),
        "invoice_id": invoice_id, "billing_mode": payload.billing,
        "payment_amount": float(payload.payment_amount or 0),
        "payment_method": payload.payment_method or "cash",
        "idempotency_key": payload.idempotency_key,
        "notes": payload.notes or "",
        "sold_by": user.get("user_id"), "sold_by_name": user.get("name"),
        "created_at": now_iso,
    }
    await db.pharmacy_otc_sales.insert_one(doc)
    doc.pop("_id", None)
    await log_audit(user, "pharmacy.otc_sale", "otc_sale", sale_id, {
        "branch_id": branch_id, "total": total, "invoice_id": invoice_id,
        "items": [{"medicine_id": i["medicine_id"], "qty": i["quantity"], "unit": i["quantity_unit"]}
                  for i in items_out]})
    return {**doc, "invoice": invoice_doc}


@api_router.get("/pharmacy/otc-sales")
async def list_otc_sales(limit: int = Query(50, le=200), branch_id: Optional[str] = None,
                         user: dict = Depends(require_pharmacy_access)):
    items = await db.pharmacy_otc_sales.find(
        _with_branch({"clinic_id": user["clinic_id"]},
                     await _branch_fragment(user["clinic_id"], branch_id)), {"_id": 0}
    ).sort("created_at", -1).to_list(limit)
    return {"items": items, "count": len(items)}


@api_router.post("/pharmacy/stock/transfer")
async def transfer_stock(payload: StockTransfer, user: dict = Depends(require_pharmacy_access)):
    """Move packs of one batch to another branch. Source deduction is a
    conditional atomic update; destination tops up the same batch/expiry."""
    clinic_id = user["clinic_id"]
    to_branch = await _resolve_branch(clinic_id, payload.to_branch_id)
    src = await db.medicine_batches.find_one(
        {"batch_id": payload.batch_id, "clinic_id": clinic_id}, {"_id": 0})
    if not src:
        raise HTTPException(status_code=404, detail="Batch not found")
    from_branch = src.get("branch_id") or await _resolve_branch(clinic_id, None)
    if from_branch == to_branch:
        raise HTTPException(status_code=400, detail="Source and destination branch are the same")
    qty = round(float(payload.quantity), 4)
    updated_src = await db.medicine_batches.find_one_and_update(
        {"batch_id": payload.batch_id, "clinic_id": clinic_id, "qty_available": {"$gte": qty}},
        {"$inc": {"qty_available": -qty}, "$set": {"branch_id": from_branch}},
        projection={"_id": 0}, return_document=ReturnDocument.AFTER)
    if not updated_src:
        raise HTTPException(status_code=409, detail="Not enough stock in this batch to transfer")
    now_iso = datetime.now(timezone.utc).isoformat()
    dest = await db.medicine_batches.find_one(
        {"clinic_id": clinic_id, "medicine_id": src["medicine_id"], "branch_id": to_branch,
         "batch_number": src.get("batch_number"), "expiry_date": src.get("expiry_date")}, {"_id": 0})
    if dest:
        dest = await db.medicine_batches.find_one_and_update(
            {"batch_id": dest["batch_id"], "clinic_id": clinic_id},
            {"$inc": {"qty_available": qty, "qty_received": qty}, "$set": {"updated_at": now_iso}},
            projection={"_id": 0}, return_document=ReturnDocument.AFTER)
    else:
        dest = {**src, "batch_id": f"bat_{uuid.uuid4().hex[:12]}", "branch_id": to_branch,
                "qty_received": qty, "qty_available": qty, "received_at": now_iso,
                "transferred_from_batch_id": payload.batch_id}
        dest.pop("_id", None)
        await db.medicine_batches.insert_one(dest)
        dest.pop("_id", None)
    transfer_id = f"trf_{uuid.uuid4().hex[:12]}"
    await _ledger(user, medicine_id=src["medicine_id"], batch_id=payload.batch_id,
                  txn_type="transfer_out", qty_delta=-qty, ref_type="transfer", ref_id=transfer_id,
                  balance_after=float(updated_src["qty_available"]), branch_id=from_branch,
                  meta={"to_branch_id": to_branch, "notes": payload.notes or ""})
    await _ledger(user, medicine_id=src["medicine_id"], batch_id=dest["batch_id"],
                  txn_type="transfer_in", qty_delta=qty, ref_type="transfer", ref_id=transfer_id,
                  balance_after=float(dest["qty_available"]), branch_id=to_branch,
                  meta={"from_branch_id": from_branch, "notes": payload.notes or ""})
    await log_audit(user, "pharmacy.stock_transferred", "batch", payload.batch_id, {
        "to_branch_id": to_branch, "quantity": qty, "transfer_id": transfer_id})
    return {"transfer_id": transfer_id, "from_branch_id": from_branch, "to_branch_id": to_branch,
            "quantity": qty, "source_batch": updated_src, "destination_batch": dest}


# ----------------------- returns -----------------------

@api_router.post("/pharmacy/returns")
async def create_return(payload: ReturnCreate, user: dict = Depends(require_pharmacy_access)):
    """Take medicine back into stock. Quantities are capped by what was dispensed."""
    clinic_id = user["clinic_id"]
    disp = None
    if payload.dispensation_id:
        disp = await db.pharmacy_dispensations.find_one(
            {"dispensation_id": payload.dispensation_id, "clinic_id": clinic_id}, {"_id": 0}
        )
        if not disp:
            raise HTTPException(status_code=404, detail="Dispensation not found")

    return_id = f"ret_{uuid.uuid4().hex[:12]}"
    now_iso = datetime.now(timezone.utc).isoformat()
    rows = []
    # Merge duplicate lines so the same batch can't be returned twice in one request
    merged: dict = {}
    for item in payload.items:
        key = (item.medicine_id, item.batch_id)
        merged[key] = merged.get(key, 0) + float(item.quantity)
    for (medicine_id, batch_id), quantity in merged.items():
        item = ReturnItemInput(medicine_id=medicine_id, batch_id=batch_id, quantity=quantity)
        batch = await db.medicine_batches.find_one(
            {"batch_id": item.batch_id, "clinic_id": clinic_id, "medicine_id": item.medicine_id}, {"_id": 0}
        )
        if not batch:
            raise HTTPException(status_code=404, detail="Batch not found for this medicine")
        if disp:
            dispensed = sum(
                a["qty"] for i in disp["items"] if i.get("medicine_id") == item.medicine_id
                for a in (i.get("allocations") or []) if a["batch_id"] == item.batch_id
            )
            already = await db.pharmacy_returns.aggregate([
                {"$match": {"clinic_id": clinic_id, "dispensation_id": payload.dispensation_id}},
                {"$unwind": "$items"},
                {"$match": {"items.batch_id": item.batch_id, "items.medicine_id": item.medicine_id}},
                {"$group": {"_id": None, "qty": {"$sum": "$items.quantity"}}},
            ]).to_list(1)
            returned = float(already[0]["qty"]) if already else 0
            if item.quantity + returned > dispensed + 0.001:
                raise HTTPException(
                    status_code=400,
                    detail=f"Cannot return {item.quantity} — only {dispensed - returned} were dispensed from this batch",
                )
        updated = await db.medicine_batches.find_one_and_update(
            {"batch_id": item.batch_id, "clinic_id": clinic_id},
            {"$inc": {"qty_available": item.quantity}},
            projection={"_id": 0},
            return_document=ReturnDocument.AFTER,
        )
        rows.append({
            "medicine_id": item.medicine_id,
            "medicine_name": batch.get("medicine_name"),
            "batch_id": item.batch_id,
            "batch_number": batch.get("batch_number"),
            "quantity": item.quantity,
            "mrp": float(batch.get("mrp") or 0),
        })
        await _ledger(user, medicine_id=item.medicine_id, batch_id=item.batch_id, txn_type="return_in",
                      qty_delta=item.quantity, ref_type="return", ref_id=return_id,
                      balance_after=float(updated["qty_available"]), branch_id=batch.get("branch_id"),
                      meta={"reason": payload.reason})

    doc = {
        "return_id": return_id,
        "clinic_id": clinic_id,
        "dispensation_id": payload.dispensation_id,
        "patient_id": (disp or {}).get("patient_id"),
        "patient_name": (disp or {}).get("patient_name"),
        "items": rows,
        "reason": payload.reason or "",
        "refund_amount": float(payload.refund_amount or 0),
        "created_by": user.get("user_id"),
        "created_by_name": user.get("name"),
        "created_at": now_iso,
    }
    await db.pharmacy_returns.insert_one(doc)
    doc.pop("_id", None)
    await log_audit(user, "pharmacy.return_recorded", "return", return_id, {
        "dispensation_id": payload.dispensation_id, "lines": len(rows), "refund_amount": doc["refund_amount"],
    })
    return doc


@api_router.get("/pharmacy/returns")
async def list_returns(limit: int = Query(50, le=200), user: dict = Depends(require_pharmacy_access)):
    items = await db.pharmacy_returns.find(
        {"clinic_id": user["clinic_id"]}, {"_id": 0}
    ).sort("created_at", -1).to_list(limit)
    return {"items": items, "count": len(items)}


# ----------------------- alerts, ledger, reports -----------------------

@api_router.get("/pharmacy/alerts")
async def pharmacy_alerts(expiry_days: int = Query(90, le=365), branch_id: Optional[str] = None,
                          user: dict = Depends(require_pharmacy_access)):
    clinic_id = user["clinic_id"]
    today = _today()
    horizon = (datetime.now(timezone.utc) + timedelta(days=expiry_days)).strftime("%Y-%m-%d")

    meds = await db.clinic_medicines.find(
        {"clinic_id": clinic_id, "is_active": {"$ne": False}}, {"_id": 0}
    ).to_list(500)
    stock = await _stock_map(clinic_id, [m["medicine_id"] for m in meds], branch_id)
    low_stock = []
    for m in meds:
        s = stock.get(m["medicine_id"], {"stock": 0})
        if s["stock"] <= float(m.get("reorder_level") or 0):
            low_stock.append({
                "medicine_id": m["medicine_id"], "name": m["name"], "strength": m.get("strength"),
                "unit": m.get("unit"), "stock": s["stock"], "reorder_level": m.get("reorder_level"),
                "out_of_stock": s["stock"] <= 0,
            })

    bfrag = await _branch_fragment(clinic_id, branch_id)
    expiring = await db.medicine_batches.find(
        _with_branch({"clinic_id": clinic_id, "qty_available": {"$gt": 0},
                      "expiry_date": {"$gte": today, "$lte": horizon}}, bfrag),
        {"_id": 0},
    ).sort("expiry_date", 1).to_list(200)
    expired = await db.medicine_batches.find(
        _with_branch({"clinic_id": clinic_id, "qty_available": {"$gt": 0}, "expiry_date": {"$lt": today}}, bfrag),
        {"_id": 0},
    ).sort("expiry_date", 1).to_list(200)

    return {
        "low_stock": low_stock,
        "expiring_soon": expiring,
        "expired": expired,
        "counts": {
            "low_stock": len(low_stock),
            "out_of_stock": len([m for m in low_stock if m["out_of_stock"]]),
            "expiring_soon": len(expiring),
            "expired": len(expired),
        },
    }


@api_router.get("/pharmacy/transactions")
async def inventory_transactions(
    medicine_id: Optional[str] = None,
    batch_id: Optional[str] = None,
    limit: int = Query(100, le=500),
    user: dict = Depends(require_pharmacy_access),
):
    query = {"clinic_id": user["clinic_id"]}
    if medicine_id:
        query["medicine_id"] = medicine_id
    if batch_id:
        query["batch_id"] = batch_id
    items = await db.pharmacy_inventory_transactions.find(query, {"_id": 0}).sort("created_at", -1).to_list(limit)
    return {"items": items, "count": len(items)}


@api_router.get("/pharmacy/reports/summary")
async def pharmacy_summary(days: int = Query(30, le=365), branch_id: Optional[str] = None,
                           user: dict = Depends(require_pharmacy_access)):
    clinic_id = user["clinic_id"]
    since = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
    bfrag = await _branch_fragment(clinic_id, branch_id)

    stock_value = await db.medicine_batches.aggregate([
        {"$match": _with_branch({"clinic_id": clinic_id, "qty_available": {"$gt": 0}}, bfrag)},
        {"$group": {
            "_id": None,
            "cost_value": {"$sum": {"$multiply": ["$qty_available", {"$ifNull": ["$cost_price", 0]}]}},
            "retail_value": {"$sum": {"$multiply": ["$qty_available", {"$ifNull": ["$mrp", 0]}]}},
            "units": {"$sum": "$qty_available"},
            "batches": {"$sum": 1},
        }},
    ]).to_list(1)
    sv = stock_value[0] if stock_value else {"cost_value": 0, "retail_value": 0, "units": 0, "batches": 0}

    dispensed = await db.pharmacy_dispensations.aggregate([
        {"$match": _with_branch({"clinic_id": clinic_id, "dispensed_at": {"$gte": since},
                    "status": {"$in": ["dispensed", "partially_dispensed"]}}, bfrag)},
        {"$group": {"_id": None, "count": {"$sum": 1}, "revenue": {"$sum": "$total"},
                    "gst": {"$sum": "$gst_amount"}}},
    ]).to_list(1)
    dp = dispensed[0] if dispensed else {"count": 0, "revenue": 0, "gst": 0}

    top = await db.pharmacy_inventory_transactions.aggregate([
        {"$match": _with_branch({"clinic_id": clinic_id, "type": {"$in": ["dispense_out", "otc_out"]},
                                 "created_at": {"$gte": since}}, bfrag)},
        {"$group": {"_id": "$medicine_id", "units": {"$sum": {"$abs": "$qty_delta"}}}},
        {"$sort": {"units": -1}},
        {"$limit": 10},
    ]).to_list(10)
    med_names = {}
    if top:
        meds = await db.clinic_medicines.find(
            {"clinic_id": clinic_id, "medicine_id": {"$in": [t["_id"] for t in top]}},
            {"_id": 0, "medicine_id": 1, "name": 1, "unit": 1},
        ).to_list(20)
        med_names = {m["medicine_id"]: m for m in meds}

    returns = await db.pharmacy_returns.aggregate([
        {"$match": {"clinic_id": clinic_id, "created_at": {"$gte": since}}},
        {"$group": {"_id": None, "count": {"$sum": 1}, "refund": {"$sum": "$refund_amount"}}},
    ]).to_list(1)

    expired_value = await db.medicine_batches.aggregate([
        {"$match": _with_branch({"clinic_id": clinic_id, "qty_available": {"$gt": 0}, "expiry_date": {"$lt": _today()}}, bfrag)},
        {"$group": {"_id": None, "value": {"$sum": {"$multiply": ["$qty_available", {"$ifNull": ["$cost_price", 0]}]}}}},
    ]).to_list(1)

    return {
        "period_days": days,
        "stock": {
            "cost_value": round(float(sv["cost_value"] or 0), 2),
            "retail_value": round(float(sv["retail_value"] or 0), 2),
            "units": float(sv["units"] or 0),
            "batches": sv["batches"],
        },
        "dispensing": {
            "count": dp["count"],
            "revenue": round(float(dp["revenue"] or 0), 2),
            "gst_collected": round(float(dp.get("gst") or 0), 2),
        },
        "returns": {
            "count": (returns[0]["count"] if returns else 0),
            "refund_amount": round(float(returns[0]["refund"] if returns else 0), 2),
        },
        "expiry_risk_value": round(float(expired_value[0]["value"] if expired_value else 0), 2),
        "top_medicines": [
            {"medicine_id": t["_id"],
             "name": med_names.get(t["_id"], {}).get("name", "Unknown"),
             "unit": med_names.get(t["_id"], {}).get("unit", "unit"),
             "units_dispensed": float(t["units"])}
            for t in top
        ],
    }


# ----------------------- bulk stock import (CSV / Excel) -----------------------
# One row = one batch of one medicine received into one branch. Preview is
# read-only; commit re-parses the same file (stateless) and either imports the
# valid rows (mode=partial, default) or nothing at all when any row is invalid
# (mode=atomic). Exact same file (sha256, per clinic+branch) cannot be
# imported twice unless force=true, so a double upload never doubles stock.
# Duplicate rows inside a file (same medicine+batch+expiry) are merged when
# prices agree and flagged as errors when they conflict. An existing batch in
# the branch is topped up, exactly like receiving stock manually.

IMPORT_COLUMNS = [
    "medicine_name", "generic_name", "form", "strength", "unit", "pack_size",
    "loose_unit", "manufacturer", "hsn_code", "gst_pct", "schedule",
    "rx_required", "reorder_level", "batch_number", "expiry_date", "quantity",
    "quantity_unit", "cost_price", "mrp", "supplier_name",
]
IMPORT_REQUIRED = ["medicine_name", "batch_number", "expiry_date", "quantity", "mrp"]
IMPORT_ALIASES = {
    "name": "medicine_name", "medicine": "medicine_name", "item_name": "medicine_name",
    "generic": "generic_name", "qty": "quantity", "stock": "quantity",
    "expiry": "expiry_date", "exp_date": "expiry_date", "batch": "batch_number",
    "batch_no": "batch_number", "cost": "cost_price", "purchase_price": "cost_price",
    "selling_price": "mrp", "gst": "gst_pct", "gst_percent": "gst_pct",
    "packsize": "pack_size", "units_per_pack": "pack_size",
    "qty_unit": "quantity_unit", "supplier": "supplier_name",
}
IMPORT_EXAMPLES = [
    ["Dolo 650", "Paracetamol", "tablet", "650 mg", "strip", 10, "tablet", "", "3004",
     12, "", "no", 10, "DL2401", "2027-06-30", 100, "pack", 22, 30, ""],
    ["Amoxicillin 500", "Amoxicillin", "capsule", "500 mg", "strip", 10, "capsule", "",
     "2941", 12, "H", "yes", 10, "AM118", "2027-03-31", 50, "pack", 85, 110, ""],
]
IMPORT_MAX_BYTES = 5 * 1024 * 1024
IMPORT_MAX_ROWS = 5000


def _import_norm_header(h) -> str:
    key = re.sub(r"[^a-z0-9]+", "_", str(h or "").strip().lower()).strip("_")
    return IMPORT_ALIASES.get(key, key)


def _import_num(value, field, errors, *, required=False, default=None, gt=None, gte=None):
    if value is None or (isinstance(value, str) and not value.strip()):
        if required:
            errors.append(f"Missing '{field}'")
        return default
    try:
        n = float(str(value).replace(",", "").replace("₹", "").strip())
    except (TypeError, ValueError):
        errors.append(f"'{field}' must be a number")
        return default
    if gt is not None and not n > gt:
        errors.append(f"'{field}' must be greater than {gt}")
    if gte is not None and not n >= gte:
        errors.append(f"'{field}' must be at least {gte}")
    return n


def _import_expiry(value, errors):
    """Accept YYYY-MM-DD, DD/MM/YYYY, DD-MM-YYYY, MM/YYYY (→ month end) and
    native Excel dates. Returns ISO date string or None."""
    if value is None or (isinstance(value, str) and not value.strip()):
        errors.append("Missing 'expiry_date'")
        return None
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    text = str(value).strip()
    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%Y/%m/%d", "%d %b %Y", "%d %B %Y"):
        try:
            return datetime.strptime(text, fmt).date().isoformat()
        except ValueError:
            pass
    m = re.fullmatch(r"(\d{1,2})[/-](\d{4})", text)  # MM/YYYY → last day of month
    if m and 1 <= int(m.group(1)) <= 12:
        y, mo = int(m.group(2)), int(m.group(1))
        return date(y, mo, calendar.monthrange(y, mo)[1]).isoformat()
    errors.append("'expiry_date' must be YYYY-MM-DD (or DD/MM/YYYY / MM/YYYY)")
    return None


def _validate_import_row(raw: dict, idx: int, today: str) -> dict:
    """Pure validation/normalisation of one spreadsheet row (row = idx+2 in
    the sheet, after the header). No DB access — safe to unit-test."""
    row = {_import_norm_header(k): v for k, v in raw.items() if k is not None}
    errors, warnings = [], []
    name = str(row.get("medicine_name") or "").strip()
    if not name:
        errors.append("Missing 'medicine_name'")
    batch_number = str(row.get("batch_number") or "").strip()
    if not batch_number:
        errors.append("Missing 'batch_number'")
    expiry = _import_expiry(row.get("expiry_date"), errors)
    if expiry and expiry < today:
        errors.append(f"Expiry {expiry} is in the past — expired stock is not imported")
    form = str(row.get("form") or "tablet").strip().lower() or "tablet"
    if form not in MEDICINE_FORMS:
        errors.append(f"'form' must be one of {', '.join(MEDICINE_FORMS)}")
    schedule = re.sub(r"(?i)^schedule\s*", "", str(row.get("schedule") or "").strip()).upper()
    if schedule in ("-", "NONE", "OTC"):
        schedule = ""
    if schedule not in ("", "H", "H1", "X"):
        errors.append("'schedule' must be blank, H, H1 or X")
    rx_raw = str(row.get("rx_required") or "").strip().lower()
    if rx_raw in ("yes", "y", "true", "1"):
        rx_required = True
    elif rx_raw in ("", "no", "n", "false", "0"):
        rx_required = schedule in ("H", "H1", "X")
    else:
        errors.append("'rx_required' must be yes or no")
        rx_required = False
    quantity = _import_num(row.get("quantity"), "quantity", errors, required=True, gt=0)
    quantity_unit = str(row.get("quantity_unit") or "pack").strip().lower() or "pack"
    if quantity_unit not in ("pack", "loose"):
        errors.append("'quantity_unit' must be pack or loose")
        quantity_unit = "pack"
    pack_size = _import_num(row.get("pack_size"), "pack_size", errors, default=1, gt=0)
    if quantity_unit == "loose" and (pack_size or 1) <= 1:
        errors.append("Loose quantity needs pack_size > 1 (loose units per pack)")
    mrp = _import_num(row.get("mrp"), "mrp", errors, required=True, gt=0)
    cost = _import_num(row.get("cost_price"), "cost_price", errors, default=0, gte=0)
    if mrp and cost and cost > mrp:
        warnings.append("Cost price is higher than MRP")
    gst = _import_num(row.get("gst_pct"), "gst_pct", errors, default=12, gte=0)
    if gst is not None and gst > 28:
        errors.append("'gst_pct' cannot exceed 28")
    reorder = _import_num(row.get("reorder_level"), "reorder_level", errors, default=10, gte=0)
    pack_qty = None
    if quantity:
        pack_qty = round(quantity / pack_size, 4) if quantity_unit == "loose" else float(quantity)
    return {
        "row": idx + 2, "errors": errors, "warnings": warnings,
        "medicine_name": name[:120],
        "generic_name": str(row.get("generic_name") or "").strip()[:120],
        "form": form, "strength": str(row.get("strength") or "").strip()[:60],
        "unit": str(row.get("unit") or "unit").strip()[:30] or "unit",
        "pack_size": pack_size or 1,
        "loose_unit": str(row.get("loose_unit") or "").strip()[:30],
        "manufacturer": str(row.get("manufacturer") or "").strip()[:120],
        "hsn_code": str(row.get("hsn_code") or "").strip()[:20],
        "gst_pct": gst if gst is not None else 12, "schedule": schedule,
        "rx_required": rx_required, "reorder_level": reorder if reorder is not None else 10,
        "batch_number": batch_number[:60], "expiry_date": expiry,
        "quantity": quantity, "quantity_unit": quantity_unit, "pack_qty": pack_qty,
        "cost_price": cost or 0, "mrp": mrp,
        "supplier_name": str(row.get("supplier_name") or "").strip()[:120],
    }


def _dedupe_import_rows(rows: List[dict]) -> List[dict]:
    """Merge in-file duplicates (same medicine+strength+batch+expiry) when
    prices agree; conflicting duplicates become errors. Returns kept rows."""
    seen, kept = {}, []
    for r in rows:
        if r["errors"]:
            kept.append(r)
            continue
        key = (r["medicine_name"].lower(), r["strength"].lower(),
               r["batch_number"].lower(), r["expiry_date"])
        first = seen.get(key)
        if first is None:
            seen[key] = r
            kept.append(r)
        elif first["mrp"] == r["mrp"] and first["cost_price"] == r["cost_price"]:
            first["pack_qty"] = round(first["pack_qty"] + r["pack_qty"], 4)
            first["quantity"] = round((first["quantity"] or 0) + (r["quantity"] or 0), 4) \
                if first["quantity_unit"] == r["quantity_unit"] else first["quantity"]
            first["warnings"].append(f"Row {r['row']} is the same batch — quantities merged")
            first["merged_rows"] = first.get("merged_rows", []) + [r["row"]]
        else:
            r["errors"].append(
                f"Duplicate of row {first['row']} (same batch) with different MRP/cost — fix or remove")
            kept.append(r)
    return kept


def _parse_import_file(filename: str, raw: bytes) -> List[dict]:
    """CSV or .xlsx (first sheet) → list of raw row dicts. Blank rows skipped."""
    name = (filename or "").lower()
    if name.endswith((".xlsx", ".xlsm")) or raw[:2] == b"PK":
        try:
            from openpyxl import load_workbook
        except ImportError:
            raise HTTPException(status_code=500,
                                detail="Excel support is not installed on the server — upload CSV instead")
        try:
            wb = load_workbook(io.BytesIO(raw), read_only=True, data_only=True)
            ws = wb.active
            rows_iter = ws.iter_rows(values_only=True)
            header = next(rows_iter, None)
            if not header or not any(h is not None and str(h).strip() for h in header):
                raise HTTPException(status_code=400, detail="Excel file is empty or missing headers")
            out = []
            for values in rows_iter:
                if values is None or all(v is None or str(v).strip() == "" for v in values):
                    continue
                out.append({h: v for h, v in zip(header, values) if h is not None})
            wb.close()
            return out
        except HTTPException:
            raise
        except Exception:
            raise HTTPException(status_code=400, detail="Could not read this Excel file — save as .xlsx or CSV and retry")
    if name.endswith(".xls"):
        raise HTTPException(status_code=400, detail="Old .xls format is not supported — save as .xlsx or CSV")
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = raw.decode("latin-1", errors="replace")
    reader = csv.DictReader(io.StringIO(text))
    if not reader.fieldnames or not any((h or "").strip() for h in reader.fieldnames):
        raise HTTPException(status_code=400, detail="CSV is empty or missing headers")
    return [r for r in reader
            if any(v is not None and str(v).strip() != "" for v in r.values())]


async def _import_plan(clinic_id: str, branch_id: str, filename: str, raw: bytes):
    """Parse + validate + match against catalogue/batches. Read-only; shared
    by preview and commit so what was previewed is what gets imported."""
    if len(raw) > IMPORT_MAX_BYTES:
        raise HTTPException(status_code=413, detail="File too large (max 5 MB)")
    raw_rows = _parse_import_file(filename, raw)
    if not raw_rows:
        raise HTTPException(status_code=400, detail="No data rows found below the header")
    if len(raw_rows) > IMPORT_MAX_ROWS:
        raise HTTPException(status_code=413,
                            detail=f"Too many rows (max {IMPORT_MAX_ROWS}). Split your file.")
    headers = {_import_norm_header(k) for k in raw_rows[0].keys()}
    missing = [c for c in IMPORT_REQUIRED if c not in headers]
    if missing:
        raise HTTPException(status_code=400,
                            detail=f"Missing required column(s): {', '.join(missing)}. Download the template.")
    rows = _dedupe_import_rows(
        [_validate_import_row(r, i, _today()) for i, r in enumerate(raw_rows)])

    meds = await db.clinic_medicines.find(
        {"clinic_id": clinic_id}, {"_id": 0}).to_list(5000)
    med_by_key = {(m["name"].strip().lower(), (m.get("strength") or "").strip().lower()): m
                  for m in meds}
    bfrag = await _branch_fragment(clinic_id, branch_id)
    for r in rows:
        med = med_by_key.get((r["medicine_name"].lower(), r["strength"].lower()))
        r["medicine_id"] = med["medicine_id"] if med else None
        r["action"] = "error" if r["errors"] else ("match_medicine" if med else "create_medicine")
        r["batch_action"] = None
        if med and not r["errors"]:
            if med.get("is_active") is False:
                r["warnings"].append("Medicine is inactive — it will be reactivated")
            existing = await db.medicine_batches.find_one(_with_branch({
                "clinic_id": clinic_id, "medicine_id": med["medicine_id"],
                "batch_number": r["batch_number"], "expiry_date": r["expiry_date"],
            }, bfrag), {"_id": 0})
            if existing:
                r["batch_action"] = "top_up_existing_batch"
                r["existing_qty"] = float(existing.get("qty_available") or 0)
                if float(existing.get("mrp") or 0) != float(r["mrp"]):
                    r["warnings"].append("Existing batch MRP will be updated to the file MRP")
            else:
                r["batch_action"] = "new_batch"
        elif not r["errors"]:
            r["batch_action"] = "new_batch"
    summary = {
        "total_rows": len(raw_rows), "rows_after_dedupe": len(rows),
        "valid": sum(1 for r in rows if not r["errors"]),
        "errors": sum(1 for r in rows if r["errors"]),
        "warnings": sum(1 for r in rows if r["warnings"]),
        "new_medicines": len({(r["medicine_name"].lower(), r["strength"].lower())
                              for r in rows if not r["errors"] and not r["medicine_id"]}),
        "new_batches": sum(1 for r in rows if r["batch_action"] == "new_batch"),
        "top_ups": sum(1 for r in rows if r["batch_action"] == "top_up_existing_batch"),
        "total_pack_qty": round(sum(r["pack_qty"] or 0 for r in rows if not r["errors"]), 4),
        "total_cost_value": round(sum((r["pack_qty"] or 0) * (r["cost_price"] or 0)
                                      for r in rows if not r["errors"]), 2),
    }
    return rows, summary


@api_router.get("/pharmacy/stock/import/template")
async def pharmacy_import_template(format: str = Query("csv"),
                                   user: dict = Depends(require_pharmacy_access)):
    if format == "xlsx":
        try:
            from openpyxl import Workbook
            from openpyxl.styles import Font, PatternFill
            from openpyxl.utils import get_column_letter
        except ImportError:
            raise HTTPException(status_code=500,
                                detail="Excel support is not installed on the server — download the CSV template")
        wb = Workbook()
        ws = wb.active
        ws.title = "Pharmacy stock"
        ws.append(IMPORT_COLUMNS)
        for ex in IMPORT_EXAMPLES:
            ws.append(ex)
        for col, name in enumerate(IMPORT_COLUMNS, start=1):
            cell = ws.cell(row=1, column=col)
            cell.font = Font(bold=True, color="FFFFFF")
            cell.fill = PatternFill("solid", fgColor="2563EB")
            ws.column_dimensions[get_column_letter(col)].width = max(13, len(name) + 2)
        ws.freeze_panes = "A2"
        help_ws = wb.create_sheet("How to fill")
        for line in [
            "One row = one batch received into the selected branch.",
            "Required: medicine_name, batch_number, expiry_date, quantity, mrp.",
            "quantity is in packs (strips/bottles) unless quantity_unit = loose.",
            "Loose example: quantity 60, quantity_unit loose, pack_size 10 = 6 strips.",
            "expiry_date: YYYY-MM-DD (DD/MM/YYYY and MM/YYYY also accepted).",
            "schedule: blank, H, H1 or X. Schedule H/H1/X cannot be sold OTC.",
            "Delete the two example rows before importing.",
            "Uploading the exact same file twice will not double your stock.",
        ]:
            help_ws.append([line])
        help_ws.column_dimensions["A"].width = 90
        buf = io.BytesIO()
        wb.save(buf)
        return Response(content=buf.getvalue(),
                        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                        headers={"Content-Disposition":
                                 'attachment; filename="hedesk-pharmacy-stock-template.xlsx"'})
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(IMPORT_COLUMNS)
    writer.writerows(IMPORT_EXAMPLES)
    return Response(content=buf.getvalue(), media_type="text/csv",
                    headers={"Content-Disposition":
                             'attachment; filename="hedesk-pharmacy-stock-template.csv"'})


@api_router.post("/pharmacy/stock/import/preview")
async def pharmacy_import_preview(file: UploadFile = File(...),
                                  branch_id: Optional[str] = Form(None),
                                  user: dict = Depends(require_pharmacy_access)):
    clinic_id = user["clinic_id"]
    branch = await _resolve_branch(clinic_id, branch_id)
    raw = await file.read()
    rows, summary = await _import_plan(clinic_id, branch, file.filename or "", raw)
    file_hash = hashlib.sha256(raw).hexdigest()
    prior = await db.pharmacy_stock_imports.find_one(
        {"clinic_id": clinic_id, "branch_id": branch, "file_hash": file_hash,
         "status": "completed"}, {"_id": 0, "import_id": 1, "created_at": 1})
    return {"branch_id": branch, "file_hash": file_hash,
            "duplicate_file": bool(prior),
            "duplicate_of": prior.get("import_id") if prior else None,
            "summary": summary, "rows": rows[:500], "total_rows": len(rows)}


@api_router.post("/pharmacy/stock/import")
async def pharmacy_import_commit(file: UploadFile = File(...),
                                 branch_id: Optional[str] = Form(None),
                                 mode: Literal["partial", "atomic"] = Form("partial"),
                                 force: bool = Form(False),
                                 user: dict = Depends(require_pharmacy_access)):
    clinic_id = user["clinic_id"]
    branch = await _resolve_branch(clinic_id, branch_id)
    raw = await file.read()
    file_hash = hashlib.sha256(raw).hexdigest()
    if not force:
        prior = await db.pharmacy_stock_imports.find_one(
            {"clinic_id": clinic_id, "branch_id": branch, "file_hash": file_hash,
             "status": "completed"}, {"_id": 0, "import_id": 1})
        if prior:
            raise HTTPException(status_code=409, detail=(
                "This exact file was already imported into this branch — stock was "
                "not doubled. Tick 'import again anyway' only if this is a new delivery."))
    rows, summary = await _import_plan(clinic_id, branch, file.filename or "", raw)
    if mode == "atomic" and summary["errors"]:
        return {"ok": False, "mode": mode, "branch_id": branch, "summary": summary,
                "imported": 0, "failed": summary["errors"],
                "detail": "Atomic mode: nothing was imported because some rows have errors.",
                "rows": rows[:500]}
    if not summary["valid"]:
        raise HTTPException(status_code=400, detail="No valid rows to import — fix the errors and retry")

    import_id = f"imp_{uuid.uuid4().hex[:12]}"
    now_iso = datetime.now(timezone.utc).isoformat()
    bfrag = await _branch_fragment(clinic_id, branch)
    med_cache, supplier_cache = {}, {}
    report, imported, failed = [], 0, 0
    # Compensating rollback data for atomic mode write failures.
    created_meds, created_batches, topped_up = [], [], []

    async def _rollback_import():
        for batch_id, qty in topped_up:
            await db.medicine_batches.update_one(
                {"batch_id": batch_id, "clinic_id": clinic_id},
                {"$inc": {"qty_available": -qty, "qty_received": -qty}})
        for batch_id in created_batches:
            await db.medicine_batches.delete_one(
                {"batch_id": batch_id, "clinic_id": clinic_id})
        for med_id in created_meds:
            await db.clinic_medicines.delete_one(
                {"medicine_id": med_id, "clinic_id": clinic_id})

    for r in rows:
        if r["errors"]:
            failed += 1
            report.append({**r, "result": "failed"})
            continue
        try:
            key = (r["medicine_name"].lower(), r["strength"].lower())
            med = med_cache.get(key)
            if med is None and r["medicine_id"]:
                med = await _medicine(clinic_id, r["medicine_id"])
            if med is None:
                med = {
                    "medicine_id": f"med_{uuid.uuid4().hex[:12]}", "clinic_id": clinic_id,
                    "name": r["medicine_name"], "generic_name": r["generic_name"],
                    "form": r["form"], "strength": r["strength"], "unit": r["unit"],
                    "manufacturer": r["manufacturer"], "hsn_code": r["hsn_code"],
                    "gst_pct": r["gst_pct"], "reorder_level": r["reorder_level"],
                    "default_mrp": r["mrp"], "notes": "", "pack_size": r["pack_size"],
                    "loose_unit": r["loose_unit"], "schedule": r["schedule"],
                    "rx_required": r["rx_required"], "is_active": True,
                    "created_at": now_iso, "created_by": user.get("user_id"),
                }
                await db.clinic_medicines.insert_one(dict(med))
                created_meds.append(med["medicine_id"])
            else:
                # Refresh catalogue facts the file explicitly carries; never
                # blank out existing values with empty cells.
                updates = {"is_active": True}
                for field in ("generic_name", "manufacturer", "hsn_code", "loose_unit"):
                    if r[field]:
                        updates[field] = r[field]
                if r["pack_size"] and float(r["pack_size"]) != _pack_size(med):
                    updates["pack_size"] = r["pack_size"]
                if r["schedule"]:
                    updates["schedule"] = r["schedule"]
                    updates["rx_required"] = True
                await db.clinic_medicines.update_one(
                    {"medicine_id": med["medicine_id"], "clinic_id": clinic_id},
                    {"$set": updates})
                med = {**med, **updates}
            med_cache[key] = med

            supplier_id = None
            if r["supplier_name"]:
                skey = r["supplier_name"].lower()
                if skey not in supplier_cache:
                    sup = await db.pharmacy_suppliers.find_one(
                        {"clinic_id": clinic_id,
                         "name": {"$regex": f"^{re.escape(r['supplier_name'])}$", "$options": "i"}},
                        {"_id": 0})
                    if not sup:
                        sup = {"supplier_id": f"sup_{uuid.uuid4().hex[:12]}",
                               "clinic_id": clinic_id, "name": r["supplier_name"],
                               "phone": "", "email": "", "gstin": "", "address": "",
                               "notes": "", "is_active": True, "created_at": now_iso}
                        await db.pharmacy_suppliers.insert_one(dict(sup))
                    supplier_cache[skey] = sup
                supplier_id = supplier_cache[skey]["supplier_id"]

            existing = await db.medicine_batches.find_one(_with_branch({
                "clinic_id": clinic_id, "medicine_id": med["medicine_id"],
                "batch_number": r["batch_number"], "expiry_date": r["expiry_date"],
            }, bfrag), {"_id": 0})
            if existing:
                batch = await db.medicine_batches.find_one_and_update(
                    {"batch_id": existing["batch_id"], "clinic_id": clinic_id},
                    {"$inc": {"qty_available": r["pack_qty"], "qty_received": r["pack_qty"]},
                     "$set": {"mrp": r["mrp"], "cost_price": r["cost_price"],
                              "branch_id": branch, "updated_at": now_iso}},
                    projection={"_id": 0}, return_document=ReturnDocument.AFTER)
                batch_id, balance = batch["batch_id"], float(batch["qty_available"])
                topped_up.append((batch_id, r["pack_qty"]))
                result = "topped_up"
            else:
                batch_id = f"bat_{uuid.uuid4().hex[:12]}"
                await db.medicine_batches.insert_one({
                    "batch_id": batch_id, "clinic_id": clinic_id, "branch_id": branch,
                    "medicine_id": med["medicine_id"], "medicine_name": med["name"],
                    "batch_number": r["batch_number"], "expiry_date": r["expiry_date"],
                    "qty_received": r["pack_qty"], "qty_available": r["pack_qty"],
                    "cost_price": r["cost_price"], "mrp": r["mrp"],
                    "supplier_id": supplier_id, "supplier_name": r["supplier_name"] or None,
                    "purchase_id": None, "import_id": import_id, "received_at": now_iso,
                })
                created_batches.append(batch_id)
                balance, result = float(r["pack_qty"]), "imported"
            await _ledger(user, medicine_id=med["medicine_id"], batch_id=batch_id,
                          txn_type="purchase_in", qty_delta=r["pack_qty"],
                          ref_type="bulk_import", ref_id=import_id,
                          balance_after=balance, branch_id=branch,
                          meta={"batch_number": r["batch_number"], "row": r["row"],
                                "quantity": r["quantity"], "quantity_unit": r["quantity_unit"]})
            imported += 1
            report.append({**r, "medicine_id": med["medicine_id"], "batch_id": batch_id,
                           "result": result, "balance_after": balance})
        except Exception as exc:  # per-row failure: partial keeps going
            failed += 1
            report.append({**r, "result": "failed", "errors": r["errors"] + [str(exc)]})
            if mode == "atomic":
                await _rollback_import()
                return {"ok": False, "mode": mode, "branch_id": branch,
                        "summary": summary, "imported": 0, "failed": failed,
                        "detail": "Atomic mode: a write failed, so the whole import was rolled back.",
                        "rows": report[:500]}

    doc = {"import_id": import_id, "clinic_id": clinic_id, "branch_id": branch,
           "file_name": file.filename or "", "file_hash": file_hash, "mode": mode,
           "status": "completed", "summary": summary, "imported": imported,
           "failed": failed, "created_by": user.get("user_id"),
           "created_by_name": user.get("name"), "created_at": now_iso}
    await db.pharmacy_stock_imports.insert_one(dict(doc))
    await log_audit(user, "pharmacy.stock_bulk_imported", "stock_import", import_id,
                    {"branch_id": branch, "imported": imported, "failed": failed,
                     "mode": mode, "file_name": doc["file_name"]})
    return {"ok": True, "import_id": import_id, "mode": mode, "branch_id": branch,
            "summary": summary, "imported": imported, "failed": failed,
            "rows": report[:500]}
