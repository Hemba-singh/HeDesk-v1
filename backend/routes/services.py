"""
Clinic services catalog + per-user favorites/recents.

Backs the Billing module's Quick Service selector. Each clinic has its own catalog;
users can favorite items for one-tap access. `usage_count` + `last_used_at` are bumped
on each invoice that uses the service, so "Recent" is data-driven.
"""
from core import *
from fastapi import HTTPException, Depends, Query
from datetime import datetime, timezone
from typing import Optional, List, Dict, Any
import uuid

# Default seed when a clinic has no services yet (called lazily from list endpoint).
DEFAULT_SEED_SERVICES = [
    {"name": "Consultation",       "default_price": 500, "category": "Consult"},
    {"name": "Follow-up visit",    "default_price": 300, "category": "Consult"},
    {"name": "Dressing",           "default_price": 200, "category": "Procedure"},
    {"name": "Injection",          "default_price": 150, "category": "Procedure"},
    {"name": "Nebulization",       "default_price": 250, "category": "Procedure"},
    {"name": "Suture removal",     "default_price": 250, "category": "Procedure"},
    {"name": "ECG",                "default_price": 400, "category": "Diagnostic"},
    {"name": "Blood test (panel)", "default_price": 600, "category": "Diagnostic"},
    {"name": "X-ray referral",     "default_price": 100, "category": "Referral"},
    {"name": "Vaccination",        "default_price": 800, "category": "Procedure"},
]


async def _seed_if_empty(clinic_id: str):
    count = await db.clinic_services.count_documents({"clinic_id": clinic_id, "is_deleted": {"$ne": True}})
    if count > 0:
        return
    now = datetime.now(timezone.utc).isoformat()
    seed_docs = []
    for s in DEFAULT_SEED_SERVICES:
        seed_docs.append({
            "service_id": f"svc_{uuid.uuid4().hex[:12]}",
            "clinic_id": clinic_id,
            "name": s["name"],
            "default_price": float(s["default_price"]),
            "category": s.get("category", ""),
            "tax_pct": 0,
            "code": "",
            "is_active": True,
            "is_deleted": False,
            "usage_count": 0,
            "last_used_at": None,
            "created_at": now,
            "updated_at": now,
        })
    if seed_docs:
        await db.clinic_services.insert_many(seed_docs)


# ----------------------- List / search -----------------------
@api_router.get("/services")
async def list_services(
    q: Optional[str] = Query(None, min_length=1, max_length=80),
    category: Optional[str] = Query(None),
    limit: int = Query(200, ge=1, le=500),
    user: dict = Depends(get_current_user),
):
    if user["clinic_id"] == "super":
        raise HTTPException(status_code=400, detail="Super admin has no clinic")
    await _seed_if_empty(user["clinic_id"])

    query: Dict[str, Any] = {"clinic_id": user["clinic_id"], "is_deleted": {"$ne": True}, "is_active": {"$ne": False}}
    if category:
        query["category"] = category
    if q:
        rx = {"$regex": re.escape(q), "$options": "i"} if False else q
        # mongo regex
        import re as _re
        query["$or"] = [
            {"name": {"$regex": _re.escape(q), "$options": "i"}},
            {"code": {"$regex": _re.escape(q), "$options": "i"}},
        ]
    items = await db.clinic_services.find(query, {"_id": 0}).sort([("usage_count", -1), ("name", 1)]).limit(limit).to_list(limit)
    return {"items": items, "count": len(items)}


# Need re module
import re


# ----------------------- Recents + Favorites -----------------------
@api_router.get("/services/recent")
async def recent_and_favorites(user: dict = Depends(get_current_user)):
    if user["clinic_id"] == "super":
        raise HTTPException(status_code=400, detail="Super admin has no clinic")
    await _seed_if_empty(user["clinic_id"])

    fav_ids = (user.get("favorite_service_ids") or [])[:30]
    # Favorites (preserve order from user.favorite_service_ids)
    fav_docs = []
    if fav_ids:
        cursor = db.clinic_services.find(
            {"service_id": {"$in": fav_ids}, "clinic_id": user["clinic_id"], "is_deleted": {"$ne": True}},
            {"_id": 0},
        )
        by_id = {d["service_id"]: d async for d in cursor}
        for sid in fav_ids:
            if sid in by_id:
                fav_docs.append(by_id[sid])

    # Recents by usage_count + last_used_at
    recent = await db.clinic_services.find(
        {"clinic_id": user["clinic_id"], "is_deleted": {"$ne": True}, "is_active": {"$ne": False}, "usage_count": {"$gt": 0}},
        {"_id": 0},
    ).sort([("last_used_at", -1), ("usage_count", -1)]).limit(8).to_list(8)

    return {"favorites": fav_docs, "recent": recent}


@api_router.post("/services/{service_id}/favorite")
async def toggle_favorite(service_id: str, user: dict = Depends(get_current_user)):
    if user["clinic_id"] == "super":
        raise HTTPException(status_code=400, detail="Super admin has no clinic")
    svc = await db.clinic_services.find_one(
        {"service_id": service_id, "clinic_id": user["clinic_id"], "is_deleted": {"$ne": True}},
        {"_id": 0},
    )
    if not svc:
        raise HTTPException(status_code=404, detail="Service not found")
    favs = list(user.get("favorite_service_ids") or [])
    if service_id in favs:
        favs.remove(service_id)
        action = "removed"
    else:
        favs.insert(0, service_id)
        favs = favs[:30]
        action = "added"
    await db.users.update_one({"user_id": user["user_id"]}, {"$set": {"favorite_service_ids": favs}})
    return {"ok": True, "service_id": service_id, "action": action, "favorite_service_ids": favs}


# ----------------------- CRUD -----------------------
@api_router.post("/services")
async def create_service(payload: ServiceCreate, user: dict = Depends(require_admin_or_doctor)):
    if user["clinic_id"] == "super":
        raise HTTPException(status_code=400, detail="Super admin has no clinic")
    if not payload.name.strip():
        raise HTTPException(status_code=400, detail="Name is required")
    if payload.default_price is None or payload.default_price < 0:
        raise HTTPException(status_code=400, detail="Price must be >= 0")
    now = datetime.now(timezone.utc).isoformat()
    sid = f"svc_{uuid.uuid4().hex[:12]}"
    doc = {
        "service_id": sid,
        "clinic_id": user["clinic_id"],
        "name": payload.name.strip()[:80],
        "default_price": float(payload.default_price),
        "category": (payload.category or "").strip()[:40],
        "tax_pct": float(payload.tax_pct or 0),
        "code": (payload.code or "").strip()[:20],
        "is_active": True,
        "is_deleted": False,
        "usage_count": 0,
        "last_used_at": None,
        "created_at": now,
        "updated_at": now,
    }
    await db.clinic_services.insert_one(doc)
    doc.pop("_id", None)
    return doc


@api_router.put("/services/{service_id}")
async def update_service(service_id: str, payload: ServiceUpdate, user: dict = Depends(require_admin_or_doctor)):
    if user["clinic_id"] == "super":
        raise HTTPException(status_code=400, detail="Super admin has no clinic")
    updates = {k: v for k, v in payload.model_dump().items() if v is not None}
    if not updates:
        raise HTTPException(status_code=400, detail="No fields to update")
    if "name" in updates:
        updates["name"] = updates["name"].strip()[:80] or None
        if not updates["name"]:
            raise HTTPException(status_code=400, detail="Name cannot be empty")
    if "default_price" in updates:
        updates["default_price"] = float(updates["default_price"])
    if "tax_pct" in updates:
        updates["tax_pct"] = float(updates["tax_pct"])
    updates["updated_at"] = datetime.now(timezone.utc).isoformat()
    res = await db.clinic_services.update_one(
        {"service_id": service_id, "clinic_id": user["clinic_id"]},
        {"$set": updates},
    )
    if res.matched_count == 0:
        raise HTTPException(status_code=404, detail="Service not found")
    svc = await db.clinic_services.find_one({"service_id": service_id, "clinic_id": user["clinic_id"]}, {"_id": 0})
    return svc


@api_router.delete("/services/{service_id}")
async def delete_service(service_id: str, user: dict = Depends(require_admin_or_doctor)):
    if user["clinic_id"] == "super":
        raise HTTPException(status_code=400, detail="Super admin has no clinic")
    res = await db.clinic_services.update_one(
        {"service_id": service_id, "clinic_id": user["clinic_id"]},
        {"$set": {"is_deleted": True, "is_active": False, "updated_at": datetime.now(timezone.utc).isoformat()}},
    )
    if res.matched_count == 0:
        raise HTTPException(status_code=404, detail="Service not found")
    return {"ok": True}


# ----------------------- Used by billing.py on invoice create -----------------------
async def bump_service_usage(clinic_id: str, service_ids: List[str]):
    if not service_ids:
        return
    now = datetime.now(timezone.utc).isoformat()
    await db.clinic_services.update_many(
        {"service_id": {"$in": list(set(service_ids))}, "clinic_id": clinic_id},
        {"$inc": {"usage_count": 1}, "$set": {"last_used_at": now}},
    )
