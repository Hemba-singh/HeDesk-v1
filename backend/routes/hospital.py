"""Hospital (IPD) management — Phase 1 core + Phase 2/3 clinical/admin slices.

Beds/wards, admissions/transfer/discharge, IPD billing/deposits, discharge
summary, nursing notes/vitals, emergency triage, OT bookings, lab/radiology
orders, insurance pre-auth/claims. Tenant-scoped by clinic_id. Access:
Hospital plan (₹1,399/mo, ₹13,990/yr) or per-clinic features.hospital_enabled
(pilot switch), plus role checks. Clinic features are unaffected.
"""
from core import *
from fastapi import HTTPException, Depends, Query
from pydantic import BaseModel, Field
from typing import Optional, List, Literal
from datetime import datetime, timezone
import uuid

def _now(): return datetime.now(timezone.utc).isoformat()
def _id(p): return f"{p}_{uuid.uuid4().hex[:12]}"

async def require_hospital(user: dict = Depends(get_current_user)):
    if user.get("role") not in ("admin","doctor","receptionist","super_admin"):
        raise HTTPException(403, "Insufficient permissions")
    if user.get("clinic_id") == "super":
        raise HTTPException(400, "Super admin has no clinic")
    ent = await get_clinic_entitlements(user["clinic_id"])
    clinic = await db.clinics.find_one({"clinic_id": user["clinic_id"]}, {"_id":0,"features":1})
    pilot = bool(((clinic or {}).get("features") or {}).get("hospital_enabled"))
    # Feature-based gate: paid Hospital plan AND hospital-account 14-day
    # trial (trial tier = hospital features) both pass; clinic trial (Pro
    # features, hospital=False) and expired/read-only accounts do not.
    if not (ent.get("features") or {}).get("hospital") and not pilot:
        raise HTTPException(402, "Hospital management requires the Hospital plan (₹1,399/mo or ₹13,990/yr).")
    return user

async def require_hospital_admin(user: dict = Depends(require_hospital)):
    if user.get("role") not in ("admin","doctor","super_admin"):
        raise HTTPException(403, "Admin or doctor access required")
    return user

class WardIn(BaseModel):
    name: str; floor: Optional[str]=""; department: Optional[str]=""
class BedIn(BaseModel):
    ward_id: str; label: str; bed_type: str="general"; daily_rate: float=0
class BedStatusIn(BaseModel):
    status: Literal["available","occupied","cleaning","maintenance","blocked"]
class AdmissionIn(BaseModel):
    patient_id: str; bed_id: str; consultant: Optional[str]=""; department: Optional[str]=""
    admission_type: Literal["elective","emergency","transfer_in","direct"]="direct"
    diagnosis: Optional[str]=""; deposit: float=0
class TransferIn(BaseModel):
    bed_id: str; reason: Optional[str]=""
class DischargeIn(BaseModel):
    discharge_type: Literal["discharge","death","lama","referral"]="discharge"
    summary: Optional[str]=""; follow_up: Optional[str]=""
class BillItemIn(BaseModel):
    description: str; category: str="service"; quantity: float=1; unit_price: float=0
class DepositIn(BaseModel):
    amount: float; mode: str="cash"; note: Optional[str]=""
class NoteIn(BaseModel):
    admission_id: str; note: str; vitals: Optional[dict]=None
class TriageIn(BaseModel):
    patient_name: str; phone: Optional[str]=""; triage: Literal["red","yellow","green"]
    complaint: Optional[str]=""; vitals: Optional[dict]=None
class OTIn(BaseModel):
    admission_id: Optional[str]=None; patient_name: str; procedure: str
    surgeon: Optional[str]=""; scheduled_at: str; ot_room: Optional[str]=""
class OrderIn(BaseModel):
    admission_id: Optional[str]=None; patient_id: Optional[str]=None
    test_name: str; priority: Literal["routine","urgent","stat"]="routine"; notes: Optional[str]=""
class OrderResultIn(BaseModel):
    result: str; status: Literal["completed","critical","cancelled"]="completed"
class ClaimIn(BaseModel):
    admission_id: str; insurer: str; policy_number: Optional[str]=""
    preauth_amount: float=0; status: str="preauth_requested"

async def _get(coll, key, val, clinic_id):
    doc = await db[coll].find_one({key: val, "clinic_id": clinic_id}, {"_id":0})
    if not doc: raise HTTPException(404, "Not found")
    return doc

@api_router.get("/hospital/status")
async def hospital_status(user: dict = Depends(require_hospital)):
    cid=user["clinic_id"]; ent=await get_clinic_entitlements(cid)
    beds=await db.hospital_beds.find({"clinic_id":cid},{"_id":0}).to_list(1000)
    adm=await db.hospital_admissions.count_documents({"clinic_id":cid,"status":"admitted"})
    return {"enabled":True,"plan":ent.get("plan"),"account_type":ent.get("account_type"),"price_monthly":1399,"price_annual":13990,
            "beds_total":len(beds),"beds_available":sum(b["status"]=="available" for b in beds),
            "beds_occupied":sum(b["status"]=="occupied" for b in beds),"admitted":adm}

@api_router.post("/hospital/wards")
async def create_ward(body: WardIn, user: dict = Depends(require_hospital_admin)):
    doc={"ward_id":_id("ward"),"clinic_id":user["clinic_id"],**body.dict(),"created_at":_now()}
    await db.hospital_wards.insert_one(dict(doc)); return doc

@api_router.get("/hospital/wards")
async def list_wards(user: dict = Depends(require_hospital)):
    items=await db.hospital_wards.find({"clinic_id":user["clinic_id"]},{"_id":0}).to_list(200)
    return {"items":items}

@api_router.post("/hospital/beds")
async def create_bed(body: BedIn, user: dict = Depends(require_hospital_admin)):
    await _get("hospital_wards","ward_id",body.ward_id,user["clinic_id"])
    doc={"bed_id":_id("bed"),"clinic_id":user["clinic_id"],**body.dict(),
         "status":"available","current_admission_id":None,"created_at":_now()}
    await db.hospital_beds.insert_one(dict(doc)); return doc

@api_router.get("/hospital/bed-board")
async def bed_board(user: dict = Depends(require_hospital)):
    cid=user["clinic_id"]
    wards=await db.hospital_wards.find({"clinic_id":cid},{"_id":0}).to_list(200)
    beds=await db.hospital_beds.find({"clinic_id":cid},{"_id":0}).to_list(1000)
    return {"wards":wards,"beds":beds,
            "summary":{s:sum(b["status"]==s for b in beds) for s in ("available","occupied","cleaning","maintenance","blocked")}}

@api_router.patch("/hospital/beds/{bed_id}/status")
async def bed_status(bed_id:str, body:BedStatusIn, user:dict=Depends(require_hospital)):
    bed=await _get("hospital_beds","bed_id",bed_id,user["clinic_id"])
    if bed["status"]=="occupied" and body.status=="available" and bed.get("current_admission_id"):
        raise HTTPException(409,"Bed has an active admission; discharge or transfer first")
    await db.hospital_beds.update_one({"bed_id":bed_id},{"$set":{"status":body.status,"updated_at":_now()}})
    return {"ok":True,"bed_id":bed_id,"status":body.status}

@api_router.post("/hospital/admissions")
async def admit(body:AdmissionIn, user:dict=Depends(require_hospital)):
    cid=user["clinic_id"]
    bed=await _get("hospital_beds","bed_id",body.bed_id,cid)
    if bed["status"]!="available": raise HTTPException(409,f"Bed is {bed['status']}")
    patient=await db.patients.find_one({"patient_id":body.patient_id,"clinic_id":cid},{"_id":0,"name":1,"phone":1})
    if not patient: raise HTTPException(404,"Patient not found")
    doc={"admission_id":_id("adm"),"clinic_id":cid,**body.dict(),"patient_name":patient.get("name",""),
         "status":"admitted","admitted_at":_now(),"discharged_at":None,"created_by":user.get("user_id")}
    await db.hospital_admissions.insert_one(dict(doc))
    await db.hospital_beds.update_one({"bed_id":body.bed_id},{"$set":{"status":"occupied","current_admission_id":doc["admission_id"]}})
    if body.deposit>0:
        await db.hospital_deposits.insert_one({"deposit_id":_id("dep"),"clinic_id":cid,
            "admission_id":doc["admission_id"],"amount":body.deposit,"mode":"cash","note":"Admission deposit","created_at":_now()})
    await log_audit(user,"hospital.admit","admission",doc["admission_id"],{"bed_id":body.bed_id})
    return doc

@api_router.get("/hospital/admissions")
async def list_admissions(status:Optional[str]=Query(None), user:dict=Depends(require_hospital)):
    q={"clinic_id":user["clinic_id"]}
    if status: q["status"]=status
    items=await db.hospital_admissions.find(q,{"_id":0}).sort("admitted_at",-1).to_list(500)
    return {"items":items}

@api_router.post("/hospital/admissions/{admission_id}/transfer")
async def transfer(admission_id:str, body:TransferIn, user:dict=Depends(require_hospital)):
    cid=user["clinic_id"]; adm=await _get("hospital_admissions","admission_id",admission_id,cid)
    if adm["status"]!="admitted": raise HTTPException(409,"Admission is not active")
    new=await _get("hospital_beds","bed_id",body.bed_id,cid)
    if new["status"]!="available": raise HTTPException(409,f"Bed is {new['status']}")
    await db.hospital_beds.update_one({"bed_id":adm["bed_id"]},{"$set":{"status":"cleaning","current_admission_id":None}})
    await db.hospital_beds.update_one({"bed_id":body.bed_id},{"$set":{"status":"occupied","current_admission_id":admission_id}})
    await db.hospital_transfers.insert_one({"transfer_id":_id("trf"),"clinic_id":cid,"admission_id":admission_id,
        "from_bed_id":adm["bed_id"],"to_bed_id":body.bed_id,"reason":body.reason,"created_at":_now()})
    await db.hospital_admissions.update_one({"admission_id":admission_id},{"$set":{"bed_id":body.bed_id}})
    return {"ok":True,"admission_id":admission_id,"bed_id":body.bed_id}

@api_router.post("/hospital/admissions/{admission_id}/discharge")
async def discharge(admission_id:str, body:DischargeIn, user:dict=Depends(require_hospital_admin)):
    cid=user["clinic_id"]; adm=await _get("hospital_admissions","admission_id",admission_id,cid)
    if adm["status"]!="admitted": raise HTTPException(409,"Admission is not active")
    summary={"summary_id":_id("dsum"),"clinic_id":cid,"admission_id":admission_id,
             "patient_name":adm.get("patient_name"),"diagnosis":adm.get("diagnosis"),
             "discharge_type":body.discharge_type,"summary":body.summary,"follow_up":body.follow_up,
             "admitted_at":adm.get("admitted_at"),"discharged_at":_now()}
    await db.hospital_discharge_summaries.insert_one(dict(summary))
    await db.hospital_admissions.update_one({"admission_id":admission_id},
        {"$set":{"status":body.discharge_type,"discharged_at":summary["discharged_at"]}})
    await db.hospital_beds.update_one({"bed_id":adm["bed_id"]},{"$set":{"status":"cleaning","current_admission_id":None}})
    await log_audit(user,"hospital.discharge","admission",admission_id,{"type":body.discharge_type})
    return {"ok":True,"discharge_summary":summary,"bill":await _bill(cid,admission_id)}

async def _bill(cid, admission_id):
    adm=await _get("hospital_admissions","admission_id",admission_id,cid)
    bed=await db.hospital_beds.find_one({"bed_id":adm["bed_id"],"clinic_id":cid},{"_id":0}) or {}
    try:
        start=datetime.fromisoformat(adm["admitted_at"]); end=datetime.fromisoformat(adm["discharged_at"]) if adm.get("discharged_at") else datetime.now(timezone.utc)
        days=max(1,(end-start).days+ (1 if (end-start).seconds>0 else 0))
    except Exception: days=1
    bed_charge=days*float(bed.get("daily_rate") or 0)
    items=await db.hospital_bill_items.find({"clinic_id":cid,"admission_id":admission_id},{"_id":0}).to_list(500)
    items_total=sum(i["quantity"]*i["unit_price"] for i in items)
    deposits=await db.hospital_deposits.find({"clinic_id":cid,"admission_id":admission_id},{"_id":0}).to_list(200)
    paid=sum(d["amount"] for d in deposits); total=bed_charge+items_total
    return {"admission_id":admission_id,"days":days,"bed_charge":bed_charge,"items":items,
            "items_total":items_total,"total":total,"deposits":deposits,"paid":paid,"balance":total-paid}

@api_router.get("/hospital/admissions/{admission_id}/bill")
async def ipd_bill(admission_id:str, user:dict=Depends(require_hospital)):
    return await _bill(user["clinic_id"],admission_id)

@api_router.post("/hospital/admissions/{admission_id}/bill-items")
async def add_bill_item(admission_id:str, body:BillItemIn, user:dict=Depends(require_hospital)):
    await _get("hospital_admissions","admission_id",admission_id,user["clinic_id"])
    doc={"item_id":_id("ipditem"),"clinic_id":user["clinic_id"],"admission_id":admission_id,**body.dict(),"created_at":_now()}
    await db.hospital_bill_items.insert_one(dict(doc)); return doc

@api_router.post("/hospital/admissions/{admission_id}/deposits")
async def add_deposit(admission_id:str, body:DepositIn, user:dict=Depends(require_hospital)):
    await _get("hospital_admissions","admission_id",admission_id,user["clinic_id"])
    if body.amount<=0: raise HTTPException(400,"Amount must be positive")
    doc={"deposit_id":_id("dep"),"clinic_id":user["clinic_id"],"admission_id":admission_id,**body.dict(),"created_at":_now()}
    await db.hospital_deposits.insert_one(dict(doc)); return doc

# Phase 2/3 slices: nursing, emergency, OT, lab/radiology, insurance
@api_router.post("/hospital/nursing/notes")
async def nursing_note(body:NoteIn, user:dict=Depends(require_hospital)):
    await _get("hospital_admissions","admission_id",body.admission_id,user["clinic_id"])
    doc={"note_id":_id("note"),"clinic_id":user["clinic_id"],**body.dict(),"created_by":user.get("user_id"),"created_at":_now()}
    await db.hospital_nursing_notes.insert_one(dict(doc)); return doc

@api_router.get("/hospital/nursing/notes")
async def list_notes(admission_id:str=Query(...), user:dict=Depends(require_hospital)):
    items=await db.hospital_nursing_notes.find({"clinic_id":user["clinic_id"],"admission_id":admission_id},{"_id":0}).sort("created_at",-1).to_list(200)
    return {"items":items}

@api_router.post("/hospital/emergency/triage")
async def triage(body:TriageIn, user:dict=Depends(require_hospital)):
    doc={"triage_id":_id("er"),"clinic_id":user["clinic_id"],**body.dict(),"status":"waiting","created_at":_now()}
    await db.hospital_emergency.insert_one(dict(doc)); return doc

@api_router.get("/hospital/emergency")
async def list_er(user:dict=Depends(require_hospital)):
    items=await db.hospital_emergency.find({"clinic_id":user["clinic_id"],"status":"waiting"},{"_id":0}).sort("created_at",1).to_list(200)
    return {"items":items}

@api_router.post("/hospital/ot/bookings")
async def ot_book(body:OTIn, user:dict=Depends(require_hospital_admin)):
    doc={"ot_id":_id("ot"),"clinic_id":user["clinic_id"],**body.dict(),"status":"scheduled","created_at":_now()}
    await db.hospital_ot_bookings.insert_one(dict(doc)); return doc

@api_router.get("/hospital/ot/bookings")
async def ot_list(user:dict=Depends(require_hospital)):
    items=await db.hospital_ot_bookings.find({"clinic_id":user["clinic_id"]},{"_id":0}).sort("scheduled_at",1).to_list(200)
    return {"items":items}

async def _order(coll,prefix,body,user):
    doc={"order_id":_id(prefix),"clinic_id":user["clinic_id"],**body.dict(),"status":"ordered","result":None,"created_at":_now()}
    await db[coll].insert_one(dict(doc)); return doc

@api_router.post("/hospital/lab/orders")
async def lab_order(body:OrderIn, user:dict=Depends(require_hospital)):
    return await _order("hospital_lab_orders","lab",body,user)
@api_router.post("/hospital/radiology/orders")
async def rad_order(body:OrderIn, user:dict=Depends(require_hospital)):
    return await _order("hospital_radiology_orders","rad",body,user)
@api_router.get("/hospital/lab/orders")
async def lab_list(user:dict=Depends(require_hospital)):
    return {"items":await db.hospital_lab_orders.find({"clinic_id":user["clinic_id"]},{"_id":0}).sort("created_at",-1).to_list(200)}
@api_router.get("/hospital/radiology/orders")
async def rad_list(user:dict=Depends(require_hospital)):
    return {"items":await db.hospital_radiology_orders.find({"clinic_id":user["clinic_id"]},{"_id":0}).sort("created_at",-1).to_list(200)}

@api_router.post("/hospital/insurance/claims")
async def claim(body:ClaimIn, user:dict=Depends(require_hospital)):
    await _get("hospital_admissions","admission_id",body.admission_id,user["clinic_id"])
    doc={"claim_id":_id("claim"),"clinic_id":user["clinic_id"],**body.dict(),"created_at":_now()}
    await db.hospital_insurance_claims.insert_one(dict(doc)); return doc
@api_router.get("/hospital/insurance/claims")
async def claims(user:dict=Depends(require_hospital)):
    return {"items":await db.hospital_insurance_claims.find({"clinic_id":user["clinic_id"]},{"_id":0}).sort("created_at",-1).to_list(200)}
