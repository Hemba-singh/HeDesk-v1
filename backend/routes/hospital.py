"""Hospital Management System (HMS) — MVP for 10-50 bed hospitals/nursing homes.

One UHID flows through every module: front office registration + tokens,
OPD vitals/consultation/e-prescription/orders, IPD beds/ADT/nursing/emergency/
OT, lab + radiology worklists with results, pharmacy (routes/pharmacy.py),
central inventory, consolidated billing (deposits, split payments, GST,
discounts, refunds), TPA/insurance claims, MIS, RBAC + audit, WhatsApp hooks.
Tenant-scoped by clinic_id. Access: Hospital plan (₹1,399/mo, ₹13,990/yr) or
per-clinic features.hospital_enabled (pilot switch), plus role checks.
Clinic accounts/features are unaffected. V2 gaps: ABDM/ABHA verification,
PACS/analyzer integration, blood bank, diet/kitchen, HRMS/payroll, NABH.
"""
from core import *
from fastapi import HTTPException, Depends, Query
from pydantic import BaseModel, Field
from typing import Optional, List, Literal
from datetime import datetime, timezone, timedelta
import uuid, re, secrets

def _now(): return datetime.now(timezone.utc).isoformat()
def _id(p): return f"{p}_{uuid.uuid4().hex[:12]}"

HOSPITAL_ROLES = ("admin","doctor","receptionist","nurse","pharmacist","lab_tech","accountant","super_admin")
# Module -> roles allowed to write. Admin/doctor can do everything clinical;
# front desk, nursing, lab, pharmacy and accounts are scoped to their module.
MODULE_ROLES = {
    "front_office": ("admin","doctor","receptionist","nurse"),
    "opd": ("admin","doctor","nurse"),
    "ipd": ("admin","doctor","receptionist","nurse"),
    "nursing": ("admin","doctor","nurse"),
    "emergency": ("admin","doctor","receptionist","nurse"),
    "ot": ("admin","doctor","nurse"),
    "lab": ("admin","doctor","lab_tech"),
    "radiology": ("admin","doctor","lab_tech"),
    "pharmacy": ("admin","doctor","pharmacist","receptionist"),
    "inventory": ("admin","doctor","pharmacist","receptionist","accountant"),
    "billing": ("admin","doctor","receptionist","accountant"),
    "insurance": ("admin","doctor","receptionist","accountant"),
    "mis": ("admin","doctor","accountant"),
    "audit": ("admin","doctor","accountant"),
}

def require_module(module: str):
    async def _guard(user: dict = Depends(require_hospital)):
        if user.get("role") not in MODULE_ROLES[module] + ("super_admin",):
            raise HTTPException(403, f"Your role cannot access {module.replace('_',' ')}")
        return user
    return _guard

async def require_hospital(user: dict = Depends(get_current_user)):
    if user.get("role") not in HOSPITAL_ROLES:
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
    gst_pct: float=0; tariff_id: Optional[str]=None; department: Optional[str]=""
class DepositIn(BaseModel):
    amount: float; mode: str="cash"; note: Optional[str]=""
class NoteIn(BaseModel):
    admission_id: str; note: str; vitals: Optional[dict]=None
class TriageIn(BaseModel):
    patient_name: str; phone: Optional[str]=""; triage: Literal["red","yellow","green"]
    complaint: Optional[str]=""; vitals: Optional[dict]=None
    mlc: bool=False; unknown_patient: bool=False; patient_id: Optional[str]=None
class OTIn(BaseModel):
    admission_id: Optional[str]=None; patient_name: str; procedure: str
    surgeon: Optional[str]=""; scheduled_at: str; ot_room: Optional[str]=""
    anesthetist: Optional[str]=""; team: List[str]=[]
class OrderIn(BaseModel):
    admission_id: Optional[str]=None; patient_id: Optional[str]=None
    test_name: str; priority: Literal["routine","urgent","stat"]="routine"; notes: Optional[str]=""
    modality: Optional[str]=""  # radiology: X-ray/CT/MRI/Ultrasound
    department: Optional[str]=""
class OrderResultIn(BaseModel):
    result: str; status: Literal["completed","critical","cancelled"]="completed"
class ClaimIn(BaseModel):
    admission_id: str; insurer: str; policy_number: Optional[str]=""
    preauth_amount: float=0; status: str="preauth_requested"
    tpa_name: Optional[str]=""; package_name: Optional[str]=""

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
    await db.hospital_wards.insert_one(dict(doc)); await log_audit(user,"hospital.ward","ward",doc["ward_id"],{"name":doc["name"]}); return doc

@api_router.get("/hospital/wards")
async def list_wards(user: dict = Depends(require_hospital)):
    items=await db.hospital_wards.find({"clinic_id":user["clinic_id"]},{"_id":0}).to_list(200)
    return {"items":items}

@api_router.post("/hospital/beds")
async def create_bed(body: BedIn, user: dict = Depends(require_hospital_admin)):
    await _get("hospital_wards","ward_id",body.ward_id,user["clinic_id"])
    doc={"bed_id":_id("bed"),"clinic_id":user["clinic_id"],**body.dict(),
         "status":"available","current_admission_id":None,"created_at":_now()}
    await db.hospital_beds.insert_one(dict(doc)); await log_audit(user,"hospital.bed","bed",doc["bed_id"],{"label":doc["label"]}); return doc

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
    patient=await db.patients.find_one({"patient_id":body.patient_id,"clinic_id":cid},{"_id":0,"name":1,"phone":1,"uhid":1})
    if not patient: raise HTTPException(404,"Patient not found")
    doc={"admission_id":_id("adm"),"clinic_id":cid,**body.dict(),"patient_name":patient.get("name",""),
         "uhid":patient.get("uhid"),"status":"admitted","admitted_at":_now(),"discharged_at":None,"created_by":user.get("user_id")}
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
    await log_audit(user,"hospital.transfer","admission",admission_id,{"to_bed_id":body.bed_id})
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
    """Consolidated IPD bill: bed charges (auto daily posting by length of
    stay) + department items + GST - approved discount; paid = deposits +
    split payments - refunds. Balance is what the family still owes."""
    adm=await _get("hospital_admissions","admission_id",admission_id,cid)
    bed=await db.hospital_beds.find_one({"bed_id":adm["bed_id"],"clinic_id":cid},{"_id":0}) or {}
    try:
        start=datetime.fromisoformat(adm["admitted_at"]); end=datetime.fromisoformat(adm["discharged_at"]) if adm.get("discharged_at") else datetime.now(timezone.utc)
        days=max(1,(end-start).days+ (1 if (end-start).seconds>0 else 0))
    except Exception: days=1
    bed_charge=days*float(bed.get("daily_rate") or 0)
    items=await db.hospital_bill_items.find({"clinic_id":cid,"admission_id":admission_id},{"_id":0}).to_list(500)
    for i in items:
        i["amount"]=round(i["quantity"]*i["unit_price"],2)
        i["gst_amount"]=round(i["amount"]*float(i.get("gst_pct") or 0)/100,2)
    items_total=sum(i["amount"] for i in items)
    gst_total=sum(i["gst_amount"] for i in items)
    subtotal=bed_charge+items_total
    if adm.get("discount_percent"):
        discount=round(subtotal*float(adm["discount_percent"])/100,2)
    else:
        discount=float(adm.get("discount_amount") or 0)
    total=round(subtotal+gst_total-discount,2)
    deposits=await db.hospital_deposits.find({"clinic_id":cid,"admission_id":admission_id},{"_id":0}).to_list(200)
    payments=await db.hospital_payments.find({"clinic_id":cid,"admission_id":admission_id},{"_id":0}).to_list(200)
    refunds=await db.hospital_refunds.find({"clinic_id":cid,"admission_id":admission_id},{"_id":0}).to_list(200)
    paid=round(sum(d["amount"] for d in deposits)+sum(x["amount"] for x in payments)-sum(r["amount"] for r in refunds),2)
    return {"admission_id":admission_id,"patient_name":adm.get("patient_name"),"uhid":adm.get("uhid"),
            "days":days,"bed_charge":bed_charge,"items":items,"items_total":items_total,
            "subtotal":subtotal,"gst_total":round(gst_total,2),"discount":discount,
            "discount_reason":adm.get("discount_reason"),"total":total,
            "deposits":deposits,"payments":payments,"refunds":refunds,
            "paid":paid,"balance":round(total-paid,2),
            "finalized_invoice_id":adm.get("bill_finalized_invoice_id")}

@api_router.get("/hospital/admissions/{admission_id}/bill")
async def ipd_bill(admission_id:str, user:dict=Depends(require_hospital)):
    return await _bill(user["clinic_id"],admission_id)

@api_router.post("/hospital/admissions/{admission_id}/bill-items")
async def add_bill_item(admission_id:str, body:BillItemIn, user:dict=Depends(require_module("billing"))):
    await _get("hospital_admissions","admission_id",admission_id,user["clinic_id"])
    data=body.dict()
    if body.tariff_id:  # price/GST come from the tariff master, not the client
        tariff=await _get("hospital_tariffs","tariff_id",body.tariff_id,user["clinic_id"])
        data.update({"description":tariff["name"],"category":tariff.get("category","service"),
                     "unit_price":tariff["price"],"gst_pct":tariff.get("gst_pct",0),
                     "department":tariff.get("department","")})
    doc={"item_id":_id("ipditem"),"clinic_id":user["clinic_id"],"admission_id":admission_id,**data,"created_at":_now()}
    await db.hospital_bill_items.insert_one(dict(doc))
    await log_audit(user,"hospital.bill_item","admission",admission_id,{"description":doc["description"]})
    return doc

@api_router.post("/hospital/admissions/{admission_id}/deposits")
async def add_deposit(admission_id:str, body:DepositIn, user:dict=Depends(require_module("billing"))):
    await _get("hospital_admissions","admission_id",admission_id,user["clinic_id"])
    if body.amount<=0: raise HTTPException(400,"Amount must be positive")
    doc={"deposit_id":_id("dep"),"clinic_id":user["clinic_id"],"admission_id":admission_id,**body.dict(),"created_at":_now()}
    await db.hospital_deposits.insert_one(dict(doc)); await log_audit(user,"hospital.deposit","admission",admission_id,{"amount":body.amount}); return doc

# Phase 2/3 slices: nursing, emergency, OT, lab/radiology, insurance
@api_router.post("/hospital/nursing/notes")
async def nursing_note(body:NoteIn, user:dict=Depends(require_module("nursing"))):
    await _get("hospital_admissions","admission_id",body.admission_id,user["clinic_id"])
    doc={"note_id":_id("note"),"clinic_id":user["clinic_id"],**body.dict(),"created_by":user.get("user_id"),"created_at":_now()}
    await db.hospital_nursing_notes.insert_one(dict(doc)); await log_audit(user,"hospital.nursing_note","admission",body.admission_id,{}); return doc

@api_router.get("/hospital/nursing/notes")
async def list_notes(admission_id:str=Query(...), user:dict=Depends(require_hospital)):
    items=await db.hospital_nursing_notes.find({"clinic_id":user["clinic_id"],"admission_id":admission_id},{"_id":0}).sort("created_at",-1).to_list(200)
    return {"items":items}

@api_router.post("/hospital/emergency/triage")
async def triage(body:TriageIn, user:dict=Depends(require_module("emergency"))):
    doc={"triage_id":_id("er"),"clinic_id":user["clinic_id"],**body.dict(),"status":"waiting","created_at":_now()}
    await db.hospital_emergency.insert_one(dict(doc)); await log_audit(user,"hospital.triage","emergency",doc["triage_id"],{"triage":body.triage,"mlc":body.mlc}); return doc

@api_router.get("/hospital/emergency")
async def list_er(user:dict=Depends(require_hospital)):
    items=await db.hospital_emergency.find({"clinic_id":user["clinic_id"],"status":"waiting"},{"_id":0}).sort("created_at",1).to_list(200)
    return {"items":items}

@api_router.post("/hospital/ot/bookings")
async def ot_book(body:OTIn, user:dict=Depends(require_hospital_admin)):
    doc={"ot_id":_id("ot"),"clinic_id":user["clinic_id"],**body.dict(),"status":"scheduled","created_at":_now()}
    await db.hospital_ot_bookings.insert_one(dict(doc)); await log_audit(user,"hospital.ot_book","ot_booking",doc["ot_id"],{"procedure":body.procedure}); return doc

@api_router.get("/hospital/ot/bookings")
async def ot_list(user:dict=Depends(require_hospital)):
    items=await db.hospital_ot_bookings.find({"clinic_id":user["clinic_id"]},{"_id":0}).sort("scheduled_at",1).to_list(200)
    return {"items":items}

async def _order(coll,prefix,body,user):
    doc={"order_id":_id(prefix),"clinic_id":user["clinic_id"],**body.dict(),"status":"ordered","result":None,"created_at":_now()}
    await db[coll].insert_one(dict(doc)); await log_audit(user,"hospital.order",coll,doc["order_id"],{"test_name":body.test_name}); return doc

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
async def claim(body:ClaimIn, user:dict=Depends(require_module("insurance"))):
    await _get("hospital_admissions","admission_id",body.admission_id,user["clinic_id"])
    doc={"claim_id":_id("claim"),"clinic_id":user["clinic_id"],**body.dict(),"created_at":_now()}
    await db.hospital_insurance_claims.insert_one(dict(doc)); await log_audit(user,"hospital.claim","claim",doc["claim_id"],{"insurer":body.insurer}); return doc
@api_router.get("/hospital/insurance/claims")
async def claims(user:dict=Depends(require_hospital)):
    return {"items":await db.hospital_insurance_claims.find({"clinic_id":user["clinic_id"]},{"_id":0}).sort("created_at",-1).to_list(200)}

# ================= HMS MVP modules =================
# Front office/UHID, OPD, nursing, emergency workflow, OT workflow,
# lab/radiology results, inventory, billing extras, insurance workflow,
# MIS, RBAC/audit, WhatsApp hooks. All tenant-scoped + audit-logged.

async def _next_counter(cid, kind, extra=None):
    from pymongo import ReturnDocument
    q={"clinic_id":cid,"kind":kind}; q.update(extra or {})
    counter=await db.counters.find_one_and_update(q,{"$inc":{"seq":1}},upsert=True,
                                                 return_document=ReturnDocument.AFTER)
    return int((counter or {}).get("seq") or 1)

async def _patient(cid, patient_id):
    p=await db.patients.find_one({"patient_id":patient_id,"clinic_id":cid},{"_id":0})
    if not p: raise HTTPException(404,"Patient not found")
    return p

async def _whatsapp_notify(user, patient, template, message=None, ref_id=None):
    """WhatsApp hook: send via WaSender when configured; otherwise queue a
    logged notification so nothing is silently lost (front desk can resend)."""
    texts={
        "token":"Your token is ready. Please wait for your turn.",
        "report_ready":"Your report is ready. Please collect it from the hospital or ask us to share it here.",
        "bill_due":"Your hospital bill is ready. Please visit the billing desk for payment.",
        "discharge":"You have been discharged. Please follow the discharge summary and follow-up advice.",
        "appointment":"Your appointment is confirmed.",
    }
    text=message or texts.get(template,"Update from your hospital.")
    name=(patient or {}).get("name") or ""
    uhid=(patient or {}).get("uhid") or ""
    body=f"Hello {name},\n{text}" + (f"\nUHID: {uhid}" if uhid else "")
    doc={"notification_id":_id("wa"),"clinic_id":user["clinic_id"],
         "patient_id":(patient or {}).get("patient_id"),"phone":(patient or {}).get("phone",""),
         "template":template,"message":body,"ref_id":ref_id,"status":"queued","created_at":_now()}
    if doc["phone"]:
        try:
            from routes.whatsapp import send_text
            await send_text(user["clinic_id"],doc["patient_id"],doc["phone"],body,
                            f"hospital_{template}",user.get("user_id"))
            doc["status"]="sent"
        except Exception as e:  # not configured / provider error -> stays queued
            doc["error"]=str(getattr(e,"detail",e))[:200]
    await db.hospital_notifications.insert_one(dict(doc))
    await log_audit(user,"hospital.whatsapp_notify","patient",doc["patient_id"] or "",{"template":template,"status":doc["status"]})
    return doc

@api_router.get("/hospital/permissions")
async def hospital_permissions(user:dict=Depends(require_hospital)):
    return {"role":user.get("role"),"modules":{m:(user.get("role") in roles+("super_admin",))
            for m,roles in MODULE_ROLES.items()},"module_roles":MODULE_ROLES}

@api_router.get("/hospital/audit")
async def hospital_audit(limit:int=Query(100,ge=1,le=500), user:dict=Depends(require_module("audit"))):
    items=await db.audit_logs.find(
        {"clinic_id":user["clinic_id"],"event":{"$regex":"^(hospital\\.|patient\\.register)"}},
        {"_id":0}).sort("created_at",-1).to_list(limit)
    return {"items":items}

class NotifyIn(BaseModel):
    patient_id:str; template:Literal["token","report_ready","bill_due","discharge","appointment"]="appointment"
    message:Optional[str]=None; ref_id:Optional[str]=None

@api_router.post("/hospital/whatsapp/notify")
async def whatsapp_notify(body:NotifyIn, user:dict=Depends(require_module("front_office"))):
    patient=await _patient(user["clinic_id"],body.patient_id)
    return await _whatsapp_notify(user,patient,body.template,body.message,body.ref_id)

@api_router.get("/hospital/whatsapp/notifications")
async def whatsapp_notifications(user:dict=Depends(require_hospital)):
    return {"items":await db.hospital_notifications.find({"clinic_id":user["clinic_id"]},{"_id":0}).sort("created_at",-1).to_list(200)}

# ---- Masters: departments, tariffs, packages ----
class DepartmentIn(BaseModel):
    name:str; code:Optional[str]=""
class TariffIn(BaseModel):
    name:str; category:str="service"; price:float=0; gst_pct:float=0; department:Optional[str]=""
class PackageIn(BaseModel):
    name:str; price:float=0; gst_pct:float=0; items:List[str]=[]; department:Optional[str]=""

async def _master_create(coll,prefix,body,user,event):
    doc={f"{prefix}_id":_id(prefix),"clinic_id":user["clinic_id"],**body.dict(),"created_at":_now()}
    await db[coll].insert_one(dict(doc))
    await log_audit(user,event,prefix,doc[f"{prefix}_id"],{"name":doc.get("name")})
    return doc

@api_router.post("/hospital/departments")
async def create_department(body:DepartmentIn, user:dict=Depends(require_hospital_admin)):
    return await _master_create("hospital_departments","department",body,user,"hospital.department")
@api_router.get("/hospital/departments")
async def list_departments(user:dict=Depends(require_hospital)):
    return {"items":await db.hospital_departments.find({"clinic_id":user["clinic_id"]},{"_id":0}).sort("name",1).to_list(200)}
@api_router.post("/hospital/tariffs")
async def create_tariff(body:TariffIn, user:dict=Depends(require_module("billing"))):
    return await _master_create("hospital_tariffs","tariff",body,user,"hospital.tariff")
@api_router.get("/hospital/tariffs")
async def list_tariffs(user:dict=Depends(require_hospital)):
    return {"items":await db.hospital_tariffs.find({"clinic_id":user["clinic_id"]},{"_id":0}).sort("name",1).to_list(500)}
@api_router.post("/hospital/packages")
async def create_package(body:PackageIn, user:dict=Depends(require_module("billing"))):
    return await _master_create("hospital_packages","package",body,user,"hospital.package")
@api_router.get("/hospital/packages")
async def list_packages(user:dict=Depends(require_hospital)):
    return {"items":await db.hospital_packages.find({"clinic_id":user["clinic_id"]},{"_id":0}).sort("name",1).to_list(200)}

# ---- Front office: registration (UHID) + queue tokens ----
class RegistrationIn(BaseModel):
    patient_id:Optional[str]=None
    name:Optional[str]=None; age:Optional[int]=None; gender:Optional[str]="other"; phone:Optional[str]=""
    abha_id:Optional[str]=""; attendant_name:Optional[str]=""; attendant_phone:Optional[str]=""
    emergency_contact:Optional[str]=""; allergies:Optional[str]=""
    registration_type:Literal["walk_in","appointment","emergency"]="walk_in"
    department:Optional[str]=""; doctor_name:Optional[str]=""; notify_whatsapp:bool=False

@api_router.post("/hospital/registrations")
async def register_patient(body:RegistrationIn, user:dict=Depends(require_module("front_office"))):
    cid=user["clinic_id"]
    if body.patient_id:
        patient=await _patient(cid,body.patient_id)
        if not patient.get("uhid"):
            uhid=f"UHID-{await _next_counter(cid,'uhid'):06d}"
            await db.patients.update_one({"patient_id":patient["patient_id"]},{"$set":{"uhid":uhid}})
            patient["uhid"]=uhid
    else:
        if not body.name or not body.phone:
            raise HTTPException(400,"Name and phone are required for a new registration")
        existing=await db.patients.find_one(
            {"clinic_id":cid,"phone":body.phone,
             "name":{"$regex":f"^{re.escape(body.name.strip())}$","$options":"i"}},{"_id":0})
        if existing:  # reuse the UHID profile, never duplicate
            patient=existing
        else:
            patient={"patient_id":_id("pat"),"uhid":f"UHID-{await _next_counter(cid,'uhid'):06d}",
                     "clinic_id":cid,"name":body.name,"age":body.age or 0,"gender":body.gender or "other",
                     "phone":body.phone,"abha_id":body.abha_id,"attendant_name":body.attendant_name,
                     "attendant_phone":body.attendant_phone,"emergency_contact":body.emergency_contact,
                     "allergies":body.allergies,"registration_type":body.registration_type,
                     "created_at":_now()}
            await db.patients.insert_one(dict(patient))
            await log_audit(user,"patient.register","patient",patient["patient_id"],{"uhid":patient["uhid"],"via":"hospital_front_office"})
    today=datetime.now(timezone.utc).date().isoformat()
    dept=body.department or "OPD"
    seq=await _next_counter(cid,"token",{"date":today,"department":dept})
    token={"token_id":_id("tok"),"clinic_id":cid,"patient_id":patient["patient_id"],
           "patient_name":patient.get("name"),"uhid":patient.get("uhid"),"token_number":seq,
           "department":dept,"doctor_name":body.doctor_name,"registration_type":body.registration_type,
           "status":"waiting","date":today,"created_at":_now(),"called_at":None,"completed_at":None}
    await db.hospital_tokens.insert_one(dict(token))
    await log_audit(user,"hospital.token","token",token["token_id"],{"token_number":seq,"department":dept})
    if body.notify_whatsapp:
        await _whatsapp_notify(user,patient,"token",
            f"Your token number is {seq} for {dept}. Please wait for your turn.",token["token_id"])
    return {"patient":patient,"token":token}

@api_router.get("/hospital/tokens")
async def list_tokens(status:Optional[str]=Query(None), user:dict=Depends(require_hospital)):
    q={"clinic_id":user["clinic_id"],"date":datetime.now(timezone.utc).date().isoformat()}
    if status: q["status"]=status
    items=await db.hospital_tokens.find(q,{"_id":0}).sort("token_number",1).to_list(500)
    now=datetime.now(timezone.utc)
    for t in items:
        try: t["wait_minutes"]=max(0,int((now-datetime.fromisoformat(t["created_at"])).total_seconds()//60))
        except Exception: t["wait_minutes"]=None
    return {"items":items}

class TokenUpdate(BaseModel):
    status:Literal["waiting","called","in_consultation","completed","skipped","cancelled"]

@api_router.patch("/hospital/tokens/{token_id}")
async def update_token(token_id:str, body:TokenUpdate, user:dict=Depends(require_module("front_office"))):
    await _get("hospital_tokens","token_id",token_id,user["clinic_id"])
    updates={"status":body.status}
    if body.status=="called": updates["called_at"]=_now()
    if body.status in ("completed","cancelled"): updates["completed_at"]=_now()
    await db.hospital_tokens.update_one({"token_id":token_id},{"$set":updates})
    await log_audit(user,"hospital.token_status","token",token_id,updates)
    return {"ok":True,"token_id":token_id,**updates}

@api_router.post("/hospital/patients/backfill-uhid")
async def backfill_uhid(user:dict=Depends(require_hospital_admin)):
    cid=user["clinic_id"]
    missing=await db.patients.find({"clinic_id":cid,"$or":[{"uhid":{"$exists":False}},{"uhid":None},{"uhid":""}]},
                                   {"_id":0,"patient_id":1}).sort("created_at",1).to_list(5000)
    for p in missing:
        await db.patients.update_one({"patient_id":p["patient_id"]},
            {"$set":{"uhid":f"UHID-{await _next_counter(cid,'uhid'):06d}"}})
    await log_audit(user,"hospital.uhid_backfill","patient","",{"count":len(missing)})
    return {"ok":True,"assigned":len(missing)}

@api_router.get("/hospital/patients/{patient_id}/emr")
async def patient_emr(patient_id:str, user:dict=Depends(require_hospital)):
    """Longitudinal EMR timeline for one UHID across every department."""
    cid=user["clinic_id"]; patient=await _patient(cid,patient_id)
    async def rows(coll,sort="created_at"):
        return await db[coll].find({"clinic_id":cid,"patient_id":patient_id},{"_id":0}).sort(sort,-1).to_list(200)
    admissions=await rows("hospital_admissions","admitted_at")
    adm_ids=[a["admission_id"] for a in admissions]
    nursing=await db.hospital_nursing_notes.find(
        {"clinic_id":cid,"admission_id":{"$in":adm_ids}},{"_id":0}).sort("created_at",-1).to_list(200) if adm_ids else []
    return {"patient":patient,"visits":await rows("visits"),"prescriptions":await rows("prescriptions"),
            "admissions":admissions,"lab_orders":await rows("hospital_lab_orders"),
            "radiology_orders":await rows("hospital_radiology_orders"),
            "vitals":await rows("hospital_vitals"),"consultations":await rows("hospital_consultations"),
            "nursing_notes":nursing,"invoices":await rows("invoices")}

# ---- OPD: vitals + consultation (diagnosis, eRx, lab/rad orders) ----
class VitalsIn(BaseModel):
    patient_id:str; admission_id:Optional[str]=None
    bp_systolic:Optional[float]=None; bp_diastolic:Optional[float]=None; pulse:Optional[float]=None
    temperature_f:Optional[float]=None; spo2:Optional[float]=None; weight_kg:Optional[float]=None
    height_cm:Optional[float]=None; respiratory_rate:Optional[float]=None; notes:Optional[str]=""

@api_router.post("/hospital/opd/vitals")
async def record_vitals(body:VitalsIn, user:dict=Depends(require_module("opd"))):
    patient=await _patient(user["clinic_id"],body.patient_id)
    doc={"vitals_id":_id("vit"),"clinic_id":user["clinic_id"],"uhid":patient.get("uhid"),
         **body.dict(),"recorded_by":user.get("user_id"),"created_at":_now()}
    if body.weight_kg and body.height_cm:
        doc["bmi"]=round(body.weight_kg/((body.height_cm/100)**2),1)
    await db.hospital_vitals.insert_one(dict(doc))
    await log_audit(user,"hospital.vitals","patient",body.patient_id,{})
    return doc

@api_router.get("/hospital/opd/vitals")
async def list_vitals(patient_id:str=Query(...), user:dict=Depends(require_hospital)):
    return {"items":await db.hospital_vitals.find(
        {"clinic_id":user["clinic_id"],"patient_id":patient_id},{"_id":0}).sort("created_at",-1).to_list(100)}

class MedicineIn(BaseModel):
    name:str; dosage:Optional[str]=""; frequency:Optional[str]=""; duration:Optional[str]=""; instructions:Optional[str]=""
class ConsultationIn(BaseModel):
    patient_id:str; department:Optional[str]=""; chief_complaints:Optional[str]=""
    diagnosis:Optional[str]=""; diagnosis_code:Optional[str]=""; notes:Optional[str]=""
    lab_tests:List[str]=[]; radiology_tests:List[str]=[]; medicines:List[MedicineIn]=[]
    follow_up_date:Optional[str]=None

@api_router.post("/hospital/opd/consultations")
async def create_consultation(body:ConsultationIn, user:dict=Depends(require_module("opd"))):
    cid=user["clinic_id"]; patient=await _patient(cid,body.patient_id)
    doc={"consultation_id":_id("opd"),"clinic_id":cid,"uhid":patient.get("uhid"),
         "patient_name":patient.get("name"),"doctor_id":user.get("user_id"),"doctor_name":user.get("name"),
         **body.dict(),"created_at":_now()}
    await db.hospital_consultations.insert_one(dict(doc))
    # One-click orders routed to diagnostics + e-prescription to pharmacy queue
    lab_ids=[]; rad_ids=[]
    for test in body.lab_tests:
        o={"order_id":_id("lab"),"clinic_id":cid,"patient_id":body.patient_id,"admission_id":None,
           "test_name":test,"priority":"routine","notes":"","modality":"","department":body.department,
           "status":"ordered","result":None,"consultation_id":doc["consultation_id"],"created_at":_now()}
        await db.hospital_lab_orders.insert_one(dict(o)); lab_ids.append(o["order_id"])
    for test in body.radiology_tests:
        o={"order_id":_id("rad"),"clinic_id":cid,"patient_id":body.patient_id,"admission_id":None,
           "test_name":test,"priority":"routine","notes":"","modality":"","department":body.department,
           "status":"ordered","result":None,"consultation_id":doc["consultation_id"],"created_at":_now()}
        await db.hospital_radiology_orders.insert_one(dict(o)); rad_ids.append(o["order_id"])
    prescription_id=None
    if body.medicines:
        prescription_id=_id("rx")
        await db.prescriptions.insert_one({
            "prescription_id":prescription_id,"clinic_id":cid,"patient_id":body.patient_id,
            "patient_name":patient.get("name"),"doctor_id":user.get("user_id"),"doctor_name":user.get("name"),
            "diagnosis":body.diagnosis,"medicines":[m.dict() for m in body.medicines],
            "notes":body.notes,"share_token":secrets.token_urlsafe(16),
            "consultation_id":doc["consultation_id"],"created_at":_now()})
    await log_audit(user,"hospital.consultation","patient",body.patient_id,
                    {"lab_orders":len(lab_ids),"radiology_orders":len(rad_ids),"prescription":bool(prescription_id)})
    return {**doc,"lab_order_ids":lab_ids,"radiology_order_ids":rad_ids,"prescription_id":prescription_id}

@api_router.get("/hospital/opd/consultations")
async def list_consultations(patient_id:Optional[str]=Query(None), user:dict=Depends(require_hospital)):
    q={"clinic_id":user["clinic_id"]}
    if patient_id: q["patient_id"]=patient_id
    return {"items":await db.hospital_consultations.find(q,{"_id":0}).sort("created_at",-1).to_list(200)}

# ---- Nursing: MAR, handover, fluid chart, doctor rounds ----
class MarIn(BaseModel):
    admission_id:str; medicine:str; dose:Optional[str]=""; route:Optional[str]="oral"
    scheduled_at:Optional[str]=None; status:Literal["scheduled","given","missed"]="scheduled"; notes:Optional[str]=""
class MarUpdate(BaseModel):
    status:Literal["scheduled","given","missed"]; notes:Optional[str]=None
class HandoverIn(BaseModel):
    ward_id:Optional[str]=""; shift:str="day"; notes:str; patient_count:Optional[int]=None
class FluidIn(BaseModel):
    admission_id:str; intake_ml:float=0; output_ml:float=0; notes:Optional[str]=""
class RoundIn(BaseModel):
    admission_id:str; doctor_name:Optional[str]=""; notes:str; plan:Optional[str]=""

async def _nursing_create(coll,prefix,body,user,event,check_admission=True):
    if check_admission and getattr(body,"admission_id",None):
        await _get("hospital_admissions","admission_id",body.admission_id,user["clinic_id"])
    doc={f"{prefix}_id":_id(prefix),"clinic_id":user["clinic_id"],**body.dict(),
         "created_by":user.get("user_id"),"created_at":_now()}
    await db[coll].insert_one(dict(doc))
    await log_audit(user,event,"admission",getattr(body,"admission_id","") or "",{})
    return doc

async def _nursing_list(coll,admission_id,user):
    q={"clinic_id":user["clinic_id"]}
    if admission_id: q["admission_id"]=admission_id
    return {"items":await db[coll].find(q,{"_id":0}).sort("created_at",-1).to_list(200)}

@api_router.post("/hospital/nursing/mar")
async def create_mar(body:MarIn, user:dict=Depends(require_module("nursing"))):
    return await _nursing_create("hospital_mar","mar",body,user,"hospital.mar")
@api_router.get("/hospital/nursing/mar")
async def list_mar(admission_id:Optional[str]=Query(None), user:dict=Depends(require_hospital)):
    return await _nursing_list("hospital_mar",admission_id,user)
@api_router.patch("/hospital/nursing/mar/{mar_id}")
async def update_mar(mar_id:str, body:MarUpdate, user:dict=Depends(require_module("nursing"))):
    await _get("hospital_mar","mar_id",mar_id,user["clinic_id"])
    updates={k:v for k,v in body.dict().items() if v is not None}
    if body.status=="given": updates["given_at"]=_now(); updates["given_by"]=user.get("user_id")
    await db.hospital_mar.update_one({"mar_id":mar_id},{"$set":updates})
    await log_audit(user,"hospital.mar_status","mar",mar_id,updates)
    return {"ok":True,"mar_id":mar_id,**updates}
@api_router.post("/hospital/nursing/handovers")
async def create_handover(body:HandoverIn, user:dict=Depends(require_module("nursing"))):
    return await _nursing_create("hospital_handovers","handover",body,user,"hospital.handover",False)
@api_router.get("/hospital/nursing/handovers")
async def list_handovers(user:dict=Depends(require_hospital)):
    return await _nursing_list("hospital_handovers",None,user)
@api_router.post("/hospital/nursing/fluid")
async def create_fluid(body:FluidIn, user:dict=Depends(require_module("nursing"))):
    doc=await _nursing_create("hospital_fluid","fluid",body,user,"hospital.fluid")
    doc["balance_ml"]=body.intake_ml-body.output_ml
    await db.hospital_fluid.update_one({"fluid_id":doc["fluid_id"]},{"$set":{"balance_ml":doc["balance_ml"]}})
    return doc
@api_router.get("/hospital/nursing/fluid")
async def list_fluid(admission_id:Optional[str]=Query(None), user:dict=Depends(require_hospital)):
    return await _nursing_list("hospital_fluid",admission_id,user)
@api_router.post("/hospital/nursing/rounds")
async def create_round(body:RoundIn, user:dict=Depends(require_module("nursing"))):
    return await _nursing_create("hospital_rounds","round",body,user,"hospital.round")
@api_router.get("/hospital/nursing/rounds")
async def list_rounds(admission_id:Optional[str]=Query(None), user:dict=Depends(require_hospital)):
    return await _nursing_list("hospital_rounds",admission_id,user)

# ---- Emergency workflow: triage -> stabilise -> admit/discharge/refer ----
class EmergencyUpdate(BaseModel):
    status:Literal["waiting","stabilising","admitted","discharged","referred","deceased"]
    notes:Optional[str]=None
class EmergencyAdmitIn(BaseModel):
    bed_id:str; consultant:Optional[str]=""; department:Optional[str]="Emergency"
    diagnosis:Optional[str]=""; deposit:float=0

@api_router.patch("/hospital/emergency/{triage_id}")
async def update_emergency(triage_id:str, body:EmergencyUpdate, user:dict=Depends(require_module("emergency"))):
    await _get("hospital_emergency","triage_id",triage_id,user["clinic_id"])
    updates={k:v for k,v in body.dict().items() if v is not None}; updates["updated_at"]=_now()
    await db.hospital_emergency.update_one({"triage_id":triage_id},{"$set":updates})
    await log_audit(user,"hospital.emergency_status","emergency",triage_id,updates)
    return {"ok":True,"triage_id":triage_id,**updates}

@api_router.post("/hospital/emergency/{triage_id}/admit")
async def emergency_admit(triage_id:str, body:EmergencyAdmitIn, user:dict=Depends(require_module("emergency"))):
    cid=user["clinic_id"]
    er=await _get("hospital_emergency","triage_id",triage_id,cid)
    patient_id=er.get("patient_id")
    if not patient_id:  # fast-track registration for unknown/unregistered patient
        patient_id=_id("pat")
        await db.patients.insert_one({
            "patient_id":patient_id,"uhid":f"UHID-{await _next_counter(cid,'uhid'):06d}",
            "clinic_id":cid,"name":er.get("patient_name") or "Unknown","age":0,"gender":"other",
            "phone":er.get("phone",""),"registration_type":"emergency","created_at":_now()})
    admission=await admit(AdmissionIn(patient_id=patient_id,bed_id=body.bed_id,
        consultant=body.consultant,department=body.department,admission_type="emergency",
        diagnosis=body.diagnosis or er.get("complaint",""),deposit=body.deposit),user)
    await db.hospital_emergency.update_one({"triage_id":triage_id},
        {"$set":{"status":"admitted","patient_id":patient_id,"admission_id":admission["admission_id"]}})
    await log_audit(user,"hospital.emergency_admit","emergency",triage_id,{"admission_id":admission["admission_id"]})
    return {"ok":True,"admission":admission}

# ---- OT workflow: checklist, anesthesia, intraop, implants/consumables ----
class OTUpdate(BaseModel):
    status:Optional[Literal["scheduled","in_progress","completed","cancelled"]]=None
    anesthesia_notes:Optional[str]=None; intraop_notes:Optional[str]=None
    implants:Optional[List[str]]=None; consumables:Optional[List[str]]=None
    checklist:Optional[dict]=None; surgeon:Optional[str]=None; anesthetist:Optional[str]=None
    team:Optional[List[str]]=None; ot_room:Optional[str]=None; scheduled_at:Optional[str]=None

@api_router.patch("/hospital/ot/bookings/{ot_id}")
async def update_ot(ot_id:str, body:OTUpdate, user:dict=Depends(require_module("ot"))):
    await _get("hospital_ot_bookings","ot_id",ot_id,user["clinic_id"])
    updates={k:v for k,v in body.dict().items() if v is not None}; updates["updated_at"]=_now()
    if body.status=="completed": updates["completed_at"]=_now()
    await db.hospital_ot_bookings.update_one({"ot_id":ot_id},{"$set":updates})
    await log_audit(user,"hospital.ot_update","ot_booking",ot_id,{"status":body.status})
    return {"ok":True,"ot_id":ot_id,**updates}

# ---- Lab / radiology worklists: sample -> result -> sign-off -> release ----
class LabParameter(BaseModel):
    name:str; value:Optional[str]=""; unit:Optional[str]=""
    ref_low:Optional[float]=None; ref_high:Optional[float]=None
class LabUpdate(BaseModel):
    status:Optional[Literal["ordered","sample_collected","processing","completed","critical","cancelled"]]=None
    result:Optional[str]=None; parameters:Optional[List[LabParameter]]=None
    signed_off_by:Optional[str]=None; notify_whatsapp:bool=False
class RadiologyUpdate(BaseModel):
    status:Optional[Literal["ordered","scheduled","done","reported","cancelled"]]=None
    report:Optional[str]=None; result:Optional[str]=None; modality:Optional[str]=None
    signed_off_by:Optional[str]=None; notify_whatsapp:bool=False

def _flag_parameters(params):
    out=[]
    for p in params or []:
        d=p.dict() if hasattr(p,"dict") else dict(p); d["abnormal"]=False
        try:
            v=float(d.get("value"))
            if d.get("ref_low") is not None and v<d["ref_low"]: d["abnormal"]=True
            if d.get("ref_high") is not None and v>d["ref_high"]: d["abnormal"]=True
        except (TypeError,ValueError): pass
        out.append(d)
    return out

@api_router.patch("/hospital/lab/orders/{order_id}")
async def update_lab_order(order_id:str, body:LabUpdate, user:dict=Depends(require_module("lab"))):
    order=await _get("hospital_lab_orders","order_id",order_id,user["clinic_id"])
    updates={k:v for k,v in body.dict().items() if v is not None and k!="notify_whatsapp"}
    if body.parameters is not None: updates["parameters"]=_flag_parameters(body.parameters)
    if body.status in ("completed","critical"):
        updates["reported_at"]=_now()
        if any(p["abnormal"] for p in updates.get("parameters",[])) and body.status=="completed":
            updates["status"]="critical"
    updates["updated_at"]=_now()
    await db.hospital_lab_orders.update_one({"order_id":order_id},{"$set":updates})
    await log_audit(user,"hospital.lab_result","lab_order",order_id,{"status":updates.get("status")})
    if body.notify_whatsapp and updates.get("status") in ("completed","critical") and order.get("patient_id"):
        patient=await db.patients.find_one({"patient_id":order["patient_id"],"clinic_id":user["clinic_id"]},{"_id":0})
        if patient: await _whatsapp_notify(user,patient,"report_ready",
            f"Your lab report ({order.get('test_name')}) is ready.",order_id)
    return {"ok":True,"order_id":order_id,**updates}

@api_router.patch("/hospital/radiology/orders/{order_id}")
async def update_radiology_order(order_id:str, body:RadiologyUpdate, user:dict=Depends(require_module("radiology"))):
    order=await _get("hospital_radiology_orders","order_id",order_id,user["clinic_id"])
    updates={k:v for k,v in body.dict().items() if v is not None and k!="notify_whatsapp"}
    if body.status=="reported": updates["reported_at"]=_now()
    updates["updated_at"]=_now()
    await db.hospital_radiology_orders.update_one({"order_id":order_id},{"$set":updates})
    await log_audit(user,"hospital.radiology_report","radiology_order",order_id,{"status":body.status})
    if body.notify_whatsapp and body.status=="reported" and order.get("patient_id"):
        patient=await db.patients.find_one({"patient_id":order["patient_id"],"clinic_id":user["clinic_id"]},{"_id":0})
        if patient: await _whatsapp_notify(user,patient,"report_ready",
            f"Your imaging report ({order.get('test_name')}) is ready.",order_id)
    return {"ok":True,"order_id":order_id,**updates}

# ---- Central inventory & stores (pharmacy stock lives in routes/pharmacy.py) ----
class InventoryItemIn(BaseModel):
    name:str; category:str="consumable"; unit:str="pcs"; reorder_level:float=0
class StockIn(BaseModel):
    item_id:str; batch:Optional[str]=""; expiry_date:Optional[str]=None
    quantity:float; store:str="central"
class IssueIn(BaseModel):
    item_id:str; quantity:float; department:str; store:str="central"
class IndentIn(BaseModel):
    department:str; item_id:str; quantity:float; status:str="requested"
class POItem(BaseModel):
    item_id:str; quantity:float; unit_price:float=0
class PurchaseOrderIn(BaseModel):
    supplier:str; items:List[POItem]=[]; status:str="ordered"
class GrnItem(BaseModel):
    item_id:str; batch:Optional[str]=""; expiry_date:Optional[str]=None; quantity:float; store:str="central"
class GrnIn(BaseModel):
    received:List[GrnItem]=[]

@api_router.post("/hospital/inventory/items")
async def create_inventory_item(body:InventoryItemIn, user:dict=Depends(require_module("inventory"))):
    return await _master_create("hospital_inventory_items","item",body,user,"hospital.inventory_item")
@api_router.get("/hospital/inventory/items")
async def list_inventory_items(user:dict=Depends(require_hospital)):
    items=await db.hospital_inventory_items.find({"clinic_id":user["clinic_id"]},{"_id":0}).sort("name",1).to_list(500)
    stock=await db.hospital_stock.find({"clinic_id":user["clinic_id"]},{"_id":0}).to_list(2000)
    for i in items:
        i["stock_qty"]=sum(s["quantity"] for s in stock if s["item_id"]==i["item_id"])
        i["low_stock"]=i["stock_qty"]<=float(i.get("reorder_level") or 0)
    return {"items":items}

@api_router.post("/hospital/inventory/stock")
async def add_stock(body:StockIn, user:dict=Depends(require_module("inventory"))):
    await _get("hospital_inventory_items","item_id",body.item_id,user["clinic_id"])
    if body.quantity<=0: raise HTTPException(400,"Quantity must be positive")
    doc={"stock_id":_id("stk"),"clinic_id":user["clinic_id"],**body.dict(),"created_at":_now()}
    await db.hospital_stock.insert_one(dict(doc))
    await log_audit(user,"hospital.stock_in","inventory_item",body.item_id,{"quantity":body.quantity,"store":body.store})
    return doc
@api_router.get("/hospital/inventory/stock")
async def list_stock(user:dict=Depends(require_hospital)):
    return {"items":await db.hospital_stock.find({"clinic_id":user["clinic_id"]},{"_id":0}).sort("expiry_date",1).to_list(2000)}

@api_router.post("/hospital/inventory/issue")
async def issue_stock(body:IssueIn, user:dict=Depends(require_module("inventory"))):
    """Issue to a department/ward/OT sub-store, FEFO (earliest expiry first)."""
    cid=user["clinic_id"]
    await _get("hospital_inventory_items","item_id",body.item_id,cid)
    if body.quantity<=0: raise HTTPException(400,"Quantity must be positive")
    batches=await db.hospital_stock.find(
        {"clinic_id":cid,"item_id":body.item_id,"store":body.store,"quantity":{"$gt":0}},
        {"_id":0}).sort("expiry_date",1).to_list(500)
    if sum(b["quantity"] for b in batches)<body.quantity:
        raise HTTPException(409,"Insufficient stock in this store")
    remaining=body.quantity
    for b in batches:
        if remaining<=0: break
        take=min(b["quantity"],remaining)
        await db.hospital_stock.update_one({"stock_id":b["stock_id"]},{"$inc":{"quantity":-take}})
        remaining-=take
    doc={"issue_id":_id("iss"),"clinic_id":cid,**body.dict(),"created_by":user.get("user_id"),"created_at":_now()}
    await db.hospital_stock_issues.insert_one(dict(doc))
    await log_audit(user,"hospital.stock_issue","inventory_item",body.item_id,
                    {"quantity":body.quantity,"department":body.department})
    return doc

@api_router.post("/hospital/inventory/indents")
async def create_indent(body:IndentIn, user:dict=Depends(require_module("inventory"))):
    await _get("hospital_inventory_items","item_id",body.item_id,user["clinic_id"])
    doc={"indent_id":_id("ind"),"clinic_id":user["clinic_id"],**body.dict(),
         "created_by":user.get("user_id"),"created_at":_now()}
    await db.hospital_indents.insert_one(dict(doc))
    await log_audit(user,"hospital.indent","indent",doc["indent_id"],{"department":body.department})
    return doc
@api_router.get("/hospital/inventory/indents")
async def list_indents(user:dict=Depends(require_hospital)):
    return {"items":await db.hospital_indents.find({"clinic_id":user["clinic_id"]},{"_id":0}).sort("created_at",-1).to_list(200)}

@api_router.post("/hospital/inventory/purchase-orders")
async def create_po(body:PurchaseOrderIn, user:dict=Depends(require_module("inventory"))):
    doc={"po_id":_id("po"),"clinic_id":user["clinic_id"],**body.dict(),
         "total":sum(i.quantity*i.unit_price for i in body.items),"created_at":_now()}
    await db.hospital_purchase_orders.insert_one(dict(doc))
    await log_audit(user,"hospital.purchase_order","purchase_order",doc["po_id"],{"supplier":body.supplier})
    return doc
@api_router.get("/hospital/inventory/purchase-orders")
async def list_pos(user:dict=Depends(require_hospital)):
    return {"items":await db.hospital_purchase_orders.find({"clinic_id":user["clinic_id"]},{"_id":0}).sort("created_at",-1).to_list(200)}

@api_router.post("/hospital/inventory/purchase-orders/{po_id}/grn")
async def receive_grn(po_id:str, body:GrnIn, user:dict=Depends(require_module("inventory"))):
    cid=user["clinic_id"]
    await _get("hospital_purchase_orders","po_id",po_id,cid)
    received=[]
    for r in body.received:
        doc={"stock_id":_id("stk"),"clinic_id":cid,**r.dict(),"po_id":po_id,"created_at":_now()}
        await db.hospital_stock.insert_one(dict(doc)); received.append(doc)
    await db.hospital_purchase_orders.update_one({"po_id":po_id},{"$set":{"status":"received","grn_at":_now()}})
    await log_audit(user,"hospital.grn","purchase_order",po_id,{"lines":len(received)})
    return {"ok":True,"po_id":po_id,"received":received}

@api_router.get("/hospital/inventory/alerts")
async def inventory_alerts(user:dict=Depends(require_hospital)):
    cid=user["clinic_id"]
    items=(await list_inventory_items(user))["items"]
    soon=(datetime.now(timezone.utc)+timedelta(days=90)).date().isoformat()
    stock=await db.hospital_stock.find({"clinic_id":cid,"quantity":{"$gt":0}},{"_id":0}).to_list(2000)
    expiring=[s for s in stock if s.get("expiry_date") and s["expiry_date"]<=soon]
    return {"low_stock":[i for i in items if i["low_stock"]],"expiring":expiring}

# ---- Billing extras: split payments, discount approval, refunds, finalize ----
class SplitPayment(BaseModel):
    mode:Literal["cash","upi","card","bank_transfer","insurance"]; amount:float; ref:Optional[str]=""
class SplitPaymentsIn(BaseModel):
    payments:List[SplitPayment]
class DiscountIn(BaseModel):
    amount:Optional[float]=None; percent:Optional[float]=None; reason:str=""
class RefundIn(BaseModel):
    amount:float; mode:str="cash"; reason:str=""

@api_router.post("/hospital/admissions/{admission_id}/payments")
async def add_split_payments(admission_id:str, body:SplitPaymentsIn, user:dict=Depends(require_module("billing"))):
    await _get("hospital_admissions","admission_id",admission_id,user["clinic_id"])
    docs=[]
    for p in body.payments:
        if p.amount<=0: raise HTTPException(400,"Payment amount must be positive")
        doc={"payment_id":_id("pay"),"clinic_id":user["clinic_id"],"admission_id":admission_id,
             **p.dict(),"created_by":user.get("user_id"),"created_at":_now()}
        await db.hospital_payments.insert_one(dict(doc)); docs.append(doc)
    await log_audit(user,"hospital.payment","admission",admission_id,
                    {"total":sum(d["amount"] for d in docs),"modes":[d["mode"] for d in docs]})
    return {"ok":True,"payments":docs,"bill":await _bill(user["clinic_id"],admission_id)}

@api_router.post("/hospital/admissions/{admission_id}/discount")
async def set_discount(admission_id:str, body:DiscountIn, user:dict=Depends(require_module("billing"))):
    await _get("hospital_admissions","admission_id",admission_id,user["clinic_id"])
    if not body.amount and not body.percent:
        raise HTTPException(400,"Give discount amount or percent")
    # Approval-based discount: >10% needs admin/doctor, not front desk/accounts alone
    bill=await _bill(user["clinic_id"],admission_id)
    pct=body.percent or (100*body.amount/bill["subtotal"] if bill["subtotal"] else 0)
    if pct>10 and user.get("role") not in ("admin","doctor","super_admin"):
        raise HTTPException(403,"Discount above 10% needs admin/doctor approval")
    updates={"discount_amount":body.amount or 0,"discount_percent":body.percent or 0,
             "discount_reason":body.reason,"discount_approved_by":user.get("user_id")}
    await db.hospital_admissions.update_one({"admission_id":admission_id},{"$set":updates})
    await log_audit(user,"hospital.discount","admission",admission_id,updates)
    return {"ok":True,"bill":await _bill(user["clinic_id"],admission_id)}

@api_router.post("/hospital/admissions/{admission_id}/refunds")
async def add_refund(admission_id:str, body:RefundIn, user:dict=Depends(require_module("billing"))):
    await _get("hospital_admissions","admission_id",admission_id,user["clinic_id"])
    if body.amount<=0: raise HTTPException(400,"Refund amount must be positive")
    doc={"refund_id":_id("ref"),"clinic_id":user["clinic_id"],"admission_id":admission_id,
         **body.dict(),"created_by":user.get("user_id"),"created_at":_now()}
    await db.hospital_refunds.insert_one(dict(doc))
    await log_audit(user,"hospital.refund","admission",admission_id,{"amount":body.amount})
    return {"ok":True,"refund":doc,"bill":await _bill(user["clinic_id"],admission_id)}

@api_router.post("/hospital/admissions/{admission_id}/finalize-bill")
async def finalize_bill(admission_id:str, user:dict=Depends(require_module("billing"))):
    """Freeze the IPD bill into a GST invoice (shared invoices collection, so
    it appears in Billing/reports and can be shared on WhatsApp)."""
    cid=user["clinic_id"]; adm=await _get("hospital_admissions","admission_id",admission_id,cid)
    if adm.get("bill_finalized_invoice_id"):
        raise HTTPException(409,"Bill already finalized")
    bill=await _bill(cid,admission_id)
    clinic=await db.clinics.find_one({"clinic_id":cid},{"_id":0,"gstin":1,"name":1}) or {}
    invoice={"invoice_id":_id("inv"),"clinic_id":cid,"patient_id":adm.get("patient_id"),
             "patient_name":adm.get("patient_name"),"uhid":adm.get("uhid"),"admission_id":admission_id,
             "source":"hospital_ipd","amount":bill["total"],"subtotal":bill["subtotal"],
             "gst_total":bill["gst_total"],"discount":bill["discount"],"gstin":clinic.get("gstin",""),
             "items":[{"description":f"Bed charges ({bill['days']} days)","quantity":bill["days"],
                       "unit_price":bill["bed_charge"]/bill["days"] if bill["days"] else 0,"amount":bill["bed_charge"]}]
                     +[{"description":i["description"],"quantity":i["quantity"],"unit_price":i["unit_price"],
                        "amount":i["amount"],"gst_pct":i.get("gst_pct",0)} for i in bill["items"]],
             "payments":[{"method":p["mode"],"amount":p["amount"]} for p in bill["payments"]],
             "status":"paid" if bill["balance"]<=0 else ("partial" if bill["paid"]>0 else "unpaid"),
             "share_token":secrets.token_urlsafe(16),"created_at":_now()}
    await db.invoices.insert_one(dict(invoice))
    await db.hospital_admissions.update_one({"admission_id":admission_id},
        {"$set":{"bill_finalized_invoice_id":invoice["invoice_id"]}})
    await log_audit(user,"hospital.bill_finalize","admission",admission_id,
                    {"invoice_id":invoice["invoice_id"],"total":bill["total"]})
    return {"ok":True,"invoice":invoice,"bill":bill}

@api_router.post("/hospital/admissions/{admission_id}/apply-package")
async def apply_package(admission_id:str, package_id:str=Query(...), user:dict=Depends(require_module("billing"))):
    await _get("hospital_admissions","admission_id",admission_id,user["clinic_id"])
    package=await _get("hospital_packages","package_id",package_id,user["clinic_id"])
    doc={"item_id":_id("ipditem"),"clinic_id":user["clinic_id"],"admission_id":admission_id,
         "description":f"Package: {package['name']}","category":"package","quantity":1,
         "unit_price":package["price"],"gst_pct":package.get("gst_pct",0),
         "department":package.get("department",""),"created_at":_now()}
    await db.hospital_bill_items.insert_one(dict(doc))
    await log_audit(user,"hospital.package_apply","admission",admission_id,{"package":package["name"]})
    return {"ok":True,"item":doc,"bill":await _bill(user["clinic_id"],admission_id)}

# ---- Insurance / TPA workflow ----
class ClaimUpdate(BaseModel):
    status:Optional[Literal["preauth_requested","preauth_approved","query","denied","submitted","settled"]]=None
    approved_amount:Optional[float]=None; settled_amount:Optional[float]=None
    preauth_amount:Optional[float]=None; notes:Optional[str]=None

@api_router.patch("/hospital/insurance/claims/{claim_id}")
async def update_claim(claim_id:str, body:ClaimUpdate, user:dict=Depends(require_module("insurance"))):
    await _get("hospital_insurance_claims","claim_id",claim_id,user["clinic_id"])
    updates={k:v for k,v in body.dict().items() if v is not None}; updates["updated_at"]=_now()
    await db.hospital_insurance_claims.update_one({"claim_id":claim_id},{"$set":updates})
    await log_audit(user,"hospital.claim_update","claim",claim_id,updates)
    return {"ok":True,"claim_id":claim_id,**updates}

# ---- MIS & analytics ----
@api_router.get("/hospital/mis")
async def hospital_mis(days:int=Query(30,ge=1,le=365), user:dict=Depends(require_module("mis"))):
    cid=user["clinic_id"]; since=(datetime.now(timezone.utc)-timedelta(days=days)).isoformat()
    def recent(rows): return [r for r in rows if (r.get("created_at") or "")>=since]
    deposits=recent(await db.hospital_deposits.find({"clinic_id":cid},{"_id":0}).to_list(5000))
    payments=recent(await db.hospital_payments.find({"clinic_id":cid},{"_id":0}).to_list(5000))
    refunds=recent(await db.hospital_refunds.find({"clinic_id":cid},{"_id":0}).to_list(5000))
    by_mode={}; by_day={}
    for r in deposits+payments:
        by_mode[r.get("mode","cash")]=by_mode.get(r.get("mode","cash"),0)+r["amount"]
        day=(r.get("created_at") or "")[:10]; by_day[day]=by_day.get(day,0)+r["amount"]
    collections_total=sum(by_mode.values())-sum(r["amount"] for r in refunds)
    items=recent(await db.hospital_bill_items.find({"clinic_id":cid},{"_id":0}).to_list(5000))
    dept_revenue={}
    for i in items:
        key=i.get("department") or i.get("category") or "service"
        dept_revenue[key]=dept_revenue.get(key,0)+i["quantity"]*i["unit_price"]
    admissions=await db.hospital_admissions.find({"clinic_id":cid},{"_id":0}).to_list(5000)
    doctor_revenue={}
    for a in admissions:
        if a.get("consultant"):
            doctor_revenue[a["consultant"]]=doctor_revenue.get(a["consultant"],0)+1
    beds=await db.hospital_beds.find({"clinic_id":cid},{"_id":0}).to_list(1000)
    occupied=sum(b["status"]=="occupied" for b in beds)
    stays=[]
    for a in admissions:
        if a.get("discharged_at") and a.get("admitted_at"):
            try: stays.append(max(0,(datetime.fromisoformat(a["discharged_at"])-datetime.fromisoformat(a["admitted_at"])).total_seconds()/86400))
            except Exception: pass
    lab=recent(await db.hospital_lab_orders.find({"clinic_id":cid},{"_id":0}).to_list(5000))
    tats=[]
    for o in lab:
        if o.get("reported_at") and o.get("created_at"):
            try: tats.append((datetime.fromisoformat(o["reported_at"])-datetime.fromisoformat(o["created_at"])).total_seconds()/3600)
            except Exception: pass
    claims_rows=await db.hospital_insurance_claims.find({"clinic_id":cid},{"_id":0}).to_list(2000)
    payer_mix={"insurance_claims":len(claims_rows),
               "preauth_amount":sum(c.get("preauth_amount") or 0 for c in claims_rows),
               "settled_amount":sum(c.get("settled_amount") or 0 for c in claims_rows),
               "by_mode":by_mode}
    dues=0.0
    for a in admissions:
        if a.get("status")=="admitted":
            dues+=max(0,(await _bill(cid,a["admission_id"]))["balance"])
    return {
        "days":days,
        "collections":{"total":round(collections_total,2),"by_mode":by_mode,
                       "by_day":dict(sorted(by_day.items()))},
        "department_revenue":dept_revenue,"doctor_admissions":doctor_revenue,
        "bed_occupancy":{"total":len(beds),"occupied":occupied,
                         "rate_pct":round(100*occupied/len(beds),1) if beds else 0},
        "alos_days":round(sum(stays)/len(stays),2) if stays else None,
        "lab_tat_hours":round(sum(tats)/len(tats),2) if tats else None,
        "payer_mix":payer_mix,"dues_total":round(dues,2),
        "admissions":len([a for a in admissions if (a.get("admitted_at") or "")>=since]),
        "discharges":len([a for a in admissions if (a.get("discharged_at") or "")>=since]),
        "opd_visits":await db.hospital_consultations.count_documents({"clinic_id":cid,"created_at":{"$gte":since}}),
        "tokens_today":await db.hospital_tokens.count_documents(
            {"clinic_id":cid,"date":datetime.now(timezone.utc).date().isoformat()}),
        "emergency_waiting":await db.hospital_emergency.count_documents({"clinic_id":cid,"status":"waiting"}),
    }
