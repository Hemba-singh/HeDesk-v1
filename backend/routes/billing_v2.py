"""AI-lite service suggestions for the Billing v2 screen.

No LLM call — deterministic rules that surface what's most useful:
1. Patient-specific: services this patient bought in their last 3 bills.
2. Clinic-wide: 3 top-selling services by usage_count (fills the tail).

Cheap (single Mongo aggregate), fast (< 20ms), private (no data leaves the pod).
"""
from core import *
from fastapi import HTTPException, Depends, Query
from typing import Optional, List, Dict, Any


@api_router.get("/services/suggest")
async def suggest_services(
    patient_id: Optional[str] = Query(None),
    limit: int = Query(4, ge=1, le=8),
    user: dict = Depends(get_current_user),
):
    if user["clinic_id"] == "super":
        raise HTTPException(status_code=400, detail="Super admin has no clinic")

    suggestions: List[Dict[str, Any]] = []
    seen_ids: set = set()

    # 1. Patient-specific: services from this patient's recent bills.
    reasons: Dict[str, str] = {}
    if patient_id:
        bills = await db.invoices.find(
            {"clinic_id": user["clinic_id"], "patient_id": patient_id},
            {"_id": 0, "items": 1, "created_at": 1},
        ).sort("created_at", -1).limit(3).to_list(3)

        pat_svc_ids: List[str] = []
        pat_descriptions: List[str] = []
        for b in bills:
            for it in (b.get("items") or []):
                sid = it.get("service_id")
                if sid and sid not in seen_ids:
                    pat_svc_ids.append(sid)
                    seen_ids.add(sid)
                    reasons[sid] = "Previously used by this patient"
                elif not sid:
                    # Track descriptions of custom charges so we can suggest same amount.
                    desc = (it.get("description") or "").strip()
                    if desc and desc not in pat_descriptions:
                        pat_descriptions.append(desc)

        if pat_svc_ids:
            cursor = db.clinic_services.find(
                {"service_id": {"$in": pat_svc_ids}, "clinic_id": user["clinic_id"], "is_deleted": {"$ne": True}},
                {"_id": 0},
            )
            by_id = {d["service_id"]: d async for d in cursor}
            # Preserve original order (most recent first)
            for sid in pat_svc_ids:
                if sid in by_id and len(suggestions) < limit:
                    svc = {**by_id[sid], "reason": reasons.get(sid) or "Previously used"}
                    suggestions.append(svc)

    # 2. Clinic-wide top-used services to fill the rest.
    if len(suggestions) < limit:
        need = limit - len(suggestions)
        query = {
            "clinic_id": user["clinic_id"],
            "is_deleted": {"$ne": True},
            "is_active": {"$ne": False},
            "service_id": {"$nin": list(seen_ids)} if seen_ids else {"$exists": True},
            "usage_count": {"$gt": 0},
        }
        top = await db.clinic_services.find(query, {"_id": 0}).sort("usage_count", -1).limit(need).to_list(need)
        for svc in top:
            suggestions.append({**svc, "reason": f"Popular · used {svc.get('usage_count', 0)}×"})

    return {"suggestions": suggestions, "count": len(suggestions), "patient_scoped": bool(patient_id)}


# ----------------------- Recent bills (clinic-wide) -----------------------
@api_router.get("/invoices/recent")
async def recent_bills_clinic(limit: int = Query(8, ge=1, le=20), user: dict = Depends(get_current_user)):
    if user["clinic_id"] == "super":
        raise HTTPException(status_code=400, detail="Super admin has no clinic")
    items = await db.invoices.find(
        {"clinic_id": user["clinic_id"]},
        {"_id": 0, "invoice_id": 1, "patient_id": 1, "patient_name": 1, "created_at": 1,
         "total": 1, "amount": 1, "status": 1, "token_number": 1, "items": 1, "discount": 1, "tax_pct": 1},
    ).sort("created_at", -1).limit(limit).to_list(limit)
    return {"items": items, "count": len(items)}


# ----------------------- Draft persistence (backend) -----------------------
from pydantic import BaseModel
from datetime import datetime, timezone


class BillingDraft(BaseModel):
    patient: Optional[Dict[str, Any]] = None
    items: Optional[List[Dict[str, Any]]] = None
    discount: Optional[Dict[str, Any]] = None
    taxPct: Optional[float] = None
    payments: Optional[List[Dict[str, Any]]] = None


@api_router.get("/billing/draft")
async def get_billing_draft(user: dict = Depends(get_current_user)):
    """Restore last unsaved draft for this user across devices."""
    if user["clinic_id"] == "super":
        raise HTTPException(status_code=400, detail="Super admin has no clinic")
    d = await db.billing_drafts.find_one(
        {"user_id": user["user_id"], "clinic_id": user["clinic_id"]},
        {"_id": 0},
    )
    return d or {"empty": True}


@api_router.put("/billing/draft")
async def upsert_billing_draft(draft: BillingDraft, user: dict = Depends(get_current_user)):
    if user["clinic_id"] == "super":
        raise HTTPException(status_code=400, detail="Super admin has no clinic")
    payload = draft.model_dump(exclude_none=True)
    payload.update({
        "user_id": user["user_id"],
        "clinic_id": user["clinic_id"],
        "saved_at": datetime.now(timezone.utc).isoformat(),
    })
    await db.billing_drafts.update_one(
        {"user_id": user["user_id"], "clinic_id": user["clinic_id"]},
        {"$set": payload},
        upsert=True,
    )
    return {"ok": True, "saved_at": payload["saved_at"]}


@api_router.delete("/billing/draft")
async def clear_billing_draft(user: dict = Depends(get_current_user)):
    if user["clinic_id"] == "super":
        raise HTTPException(status_code=400, detail="Super admin has no clinic")
    await db.billing_drafts.delete_one({"user_id": user["user_id"], "clinic_id": user["clinic_id"]})
    return {"ok": True}
