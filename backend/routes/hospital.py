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
from pydantic import BaseModel, Field, field_validator
from typing import Optional, List, Literal
from datetime import datetime, timezone, timedelta
import uuid, re, secrets

def _now(): return datetime.now(timezone.utc).isoformat()
def _local_today(settings=None):
    tz_name=((settings or {}).get("timings") or {}).get("timezone") or "Asia/Kolkata"
    try:
        from zoneinfo import ZoneInfo
        return datetime.now(ZoneInfo(tz_name)).date().isoformat()
    except Exception:
        return datetime.now(timezone.utc).date().isoformat()
def _id(p): return f"{p}_{uuid.uuid4().hex[:12]}"

HOSPITAL_ROLES = ("admin","doctor","receptionist","nurse","pharmacist","lab_tech","accountant","super_admin")
# Simple names staff use -> stored role. "reception" and "lab" are accepted
# everywhere a role is read, so either spelling works.
ROLE_ALIASES = {"reception": "receptionist", "lab": "lab_tech"}
ROLE_LABELS = {"admin": "Admin", "doctor": "Doctor", "receptionist": "Reception",
               "nurse": "Nurse", "pharmacist": "Pharmacist", "lab_tech": "Lab",
               "accountant": "Accountant", "super_admin": "Super admin"}
def normalize_role(role):
    return ROLE_ALIASES.get(str(role or "").strip().lower(), role)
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
    # Settings WRITE is admin-only (roles/UPI/discount threshold live
    # there); doctors keep read access via MODULE_READ_ROLES below.
    "settings": ("admin",),
}

# Module -> roles allowed to READ (view lists/records). Wider than write
# where front desk / nursing need to see status, but money (billing,
# insurance, reports, audit) and clinical notes stay scoped. A role granted
# write access in Settings > Roles can always read that module too.
MODULE_READ_ROLES = {
    "front_office": ("admin","doctor","receptionist","nurse","accountant"),
    "opd": ("admin","doctor","nurse","receptionist"),
    "ipd": ("admin","doctor","receptionist","nurse","accountant"),
    "nursing": ("admin","doctor","nurse"),
    "emergency": ("admin","doctor","receptionist","nurse"),
    "ot": ("admin","doctor","nurse","receptionist"),
    "lab": ("admin","doctor","lab_tech","nurse","receptionist"),
    "radiology": ("admin","doctor","lab_tech","nurse","receptionist"),
    "pharmacy": ("admin","doctor","pharmacist","nurse","receptionist"),
    "inventory": ("admin","doctor","pharmacist","receptionist","accountant","lab_tech","nurse"),
    "billing": ("admin","doctor","receptionist","accountant"),
    "insurance": ("admin","doctor","receptionist","accountant"),
    "mis": ("admin","doctor","accountant"),
    "audit": ("admin","doctor","accountant"),
    "settings": ("admin","doctor"),
}

def require_module_read(module: str):
    async def _guard(user: dict = Depends(require_hospital)):
        settings = await _hospital_settings(user["clinic_id"])
        if module == "settings":
            # Stored role matrix must never widen settings access.
            roles = ("admin", "doctor", "super_admin")
        else:
            write_roles = (settings.get("roles") or {}).get("module_roles", {}).get(module, MODULE_ROLES[module])
            roles = tuple(MODULE_READ_ROLES[module]) + tuple(write_roles) + ("admin", "super_admin")
        if normalize_role(user.get("role")) not in roles:
            raise HTTPException(403, f"Your role cannot access {module.replace('_',' ')}")
        return user
    return _guard

def require_module(module: str):
    async def _guard(user: dict = Depends(require_hospital)):
        # Hospital-configured role matrix (Settings > Roles) overrides the
        # defaults; admin/super_admin always pass so nobody can lock the
        # hospital out of its own system.
        settings = await _hospital_settings(user["clinic_id"])
        if module == "settings":
            # Admin-only write, ignoring any stored matrix that granted
            # settings to doctor/other roles before this fix.
            roles = ("admin", "super_admin")
        else:
            roles = (settings.get("roles") or {}).get("module_roles", {}).get(module, MODULE_ROLES[module])
        if normalize_role(user.get("role")) not in tuple(roles) + ("admin", "super_admin"):
            raise HTTPException(403, f"Your role cannot access {module.replace('_',' ')}")
        return user
    return _guard

async def require_hospital(user: dict = Depends(get_current_user)):
    user["role"] = normalize_role(user.get("role"))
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

# ---- Hospital settings / setup (profile, records, masters configuration) ----
# Stored on the clinic document as `hospital_settings` (tenant = clinic_id).
# Profile fields mirror onto the clinic doc so invoices, the public page and
# the generic clinic Settings screen stay in sync. Everything below has a
# safe default, so a brand-new hospital works before setup is finished.
DEFAULT_HOSPITAL_SETTINGS = {
    "profile": {"name": "", "legal_name": "", "address": "", "city": "", "state": "",
                "pincode": "", "phone": "", "emergency_phone": "", "email": "",
                "website": "", "tagline": "", "license_number": "",
                "registration_number": "", "nabh_number": "", "bed_strength": None,
                "logo_file_id": "", "primary_color": ""},
    "registration": {"uhid_prefix": "UHID", "uhid_padding": 6,
                     "require_phone": True, "require_abha": False,
                     "default_department": "OPD", "token_reset_daily": True},
    "timings": {"timezone": "Asia/Kolkata", "opd_days": ["Mon","Tue","Wed","Thu","Fri","Sat"],
                "opd_start": "09:00", "opd_end": "20:00", "emergency_24x7": True,
                "visiting_hours": "16:00-18:00", "lab_hours": "07:00-21:00",
                "pharmacy_hours": "08:00-22:00", "holidays": []},
    "billing": {"invoice_prefix": "INV", "invoice_padding": 6,
                "default_gst_pct": 0, "discount_approval_pct": 10,
                "payment_modes": ["cash", "upi", "card", "bank_transfer", "insurance"],
                "upi_vpa": "", "upi_payee_name": "", "invoice_footer": "",
                "invoice_terms": "", "round_off": True},
    "tax": {"gstin": "", "pan": "", "state_code": "", "place_of_supply": ""},
    "pharmacy": {"default_gst_pct": 12, "low_stock_days": 30,
                 "expiry_alert_days": 90, "allow_substitute": False},
    "whatsapp": {"enabled": True, "sender_name": "", "opt_in_required": True,
                 "templates": {
                     "token": "Your token number is {token} for {department}. Please wait for your turn.",
                     "report_ready": "Your report is ready. Please collect it from {hospital} or ask us to share it here.",
                     "bill_due": "Your hospital bill is ready. Please visit the billing desk for payment.",
                     "discharge": "You have been discharged from {hospital}. Please follow the discharge summary and follow-up advice.",
                     "appointment": "Your appointment at {hospital} is confirmed."}},
    "roles": {"module_roles": {m: list(r) for m, r in MODULE_ROLES.items()}},
    "setup_completed": False,
}

def _deep_merge(base, override):
    out = {k: (dict(v) if isinstance(v, dict) else list(v) if isinstance(v, list) else v)
           for k, v in base.items()}
    for k, v in (override or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _deep_merge(out[k], v)
        elif v is not None:
            out[k] = v
    return out

async def _hospital_settings(cid):
    clinic = await db.clinics.find_one({"clinic_id": cid}, {"_id": 0}) or {}
    settings = _deep_merge(DEFAULT_HOSPITAL_SETTINGS, clinic.get("hospital_settings") or {})
    # Profile falls back to the clinic record created at signup.
    for key in ("name", "address", "phone", "license_number", "tagline", "logo_file_id", "primary_color"):
        if not settings["profile"].get(key) and clinic.get(key):
            settings["profile"][key] = clinic[key]
    if not settings["tax"].get("gstin") and clinic.get("gstin"):
        settings["tax"]["gstin"] = clinic["gstin"]
    if not settings["billing"].get("upi_vpa") and clinic.get("upi_vpa"):
        settings["billing"]["upi_vpa"] = clinic["upi_vpa"]
        settings["billing"]["upi_payee_name"] = clinic.get("upi_payee_name", "")
    return settings

def _validate_settings(settings):
    reg, bill, tax, tim = (settings["registration"], settings["billing"],
                           settings["tax"], settings["timings"])
    if not re.fullmatch(r"[A-Za-z0-9-]{1,12}", str(reg.get("uhid_prefix") or "")):
        raise HTTPException(400, "UHID prefix must be 1-12 letters/numbers/hyphens")
    try: uhid_padding=int(reg.get("uhid_padding"))
    except (TypeError,ValueError): raise HTTPException(400, "UHID number length must be 4-10 digits")
    if not (4 <= uhid_padding <= 10):
        raise HTTPException(400, "UHID number length must be 4-10 digits")
    if not re.fullmatch(r"[A-Za-z0-9/-]{1,12}", str(bill.get("invoice_prefix") or "")):
        raise HTTPException(400, "Invoice prefix must be 1-12 letters/numbers")
    try: invoice_padding=int(bill.get("invoice_padding"))
    except (TypeError,ValueError): raise HTTPException(400, "Invoice number length must be 4-10 digits")
    if not (4 <= invoice_padding <= 10):
        raise HTTPException(400, "Invoice number length must be 4-10 digits")
    for label, val in (("Default GST", bill.get("default_gst_pct")),
                       ("Pharmacy GST", settings["pharmacy"].get("default_gst_pct"))):
        try: val_f=float(val) if val is not None else None
        except (TypeError,ValueError): raise HTTPException(400, f"{label} must be between 0 and 28%")
        if val_f is not None and not (0 <= val_f <= 28):
            raise HTTPException(400, f"{label} must be between 0 and 28%")
    try: discount_pct=float(bill.get("discount_approval_pct"))
    except (TypeError,ValueError): raise HTTPException(400, "Discount approval threshold must be 0-100%")
    if not (0 <= discount_pct <= 100):
        raise HTTPException(400, "Discount approval threshold must be 0-100%")
    gstin = str(tax.get("gstin") or "").strip().upper()
    if gstin and not re.fullmatch(r"[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][0-9A-Z]Z[0-9A-Z]", gstin):
        raise HTTPException(400, "GSTIN format looks wrong (15 characters, e.g. 14ABCDE1234F1Z5)")
    tax["gstin"] = gstin
    for key in ("opd_start", "opd_end"):
        if tim.get(key) and not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", str(tim[key])):
            raise HTTPException(400, f"{key.replace('_',' ')} must be HH:MM")
    templates=(settings.get("whatsapp") or {}).get("templates") or {}
    if not isinstance(templates, dict) or any(not isinstance(v,str) for v in templates.values()):
        raise HTTPException(400, "WhatsApp templates must be text")
    valid_roles = set(HOSPITAL_ROLES)
    module_roles=(settings.get("roles") or {}).get("module_roles") or {}
    if not isinstance(module_roles, dict):
        raise HTTPException(400, "Role settings must be an object")
    for module, roles in module_roles.items():
        if not isinstance(roles, list):
            raise HTTPException(400, f"Roles for {module} must be a list")
        if module not in MODULE_ROLES:
            raise HTTPException(400, f"Unknown module in role settings: {module}")
        roles[:] = [normalize_role(r) for r in roles]
        bad = [r for r in roles if r not in valid_roles]
        if bad:
            raise HTTPException(400, f"Unknown role(s) for {module}: {', '.join(bad)}")
        if "admin" not in roles:
            roles.append("admin")  # never lock the hospital admin out
        if module == "settings":
            roles[:] = ["admin"]  # settings write is admin-only, always
    return settings

async def _format_uhid(cid, seq):
    reg = (await _hospital_settings(cid))["registration"]
    return f"{reg['uhid_prefix']}-{int(seq):0{int(reg['uhid_padding'])}d}"


class WardIn(BaseModel):
    name: str; floor: Optional[str]=""; department: Optional[str]=""
    code: Optional[str]=""; is_active: bool=True
class WardUpdate(BaseModel):
    name: Optional[str]=None; floor: Optional[str]=None; department: Optional[str]=None
    code: Optional[str]=None; is_active: Optional[bool]=None
class BedIn(BaseModel):
    ward_id: str; label: str; bed_type: str="general"; daily_rate: float=Field(0, ge=0)
    is_active: bool=True
class BedUpdate(BaseModel):
    ward_id: Optional[str]=None; label: Optional[str]=None; bed_type: Optional[str]=None
    daily_rate: Optional[float]=Field(None, ge=0); is_active: Optional[bool]=None
class BedStatusIn(BaseModel):
    status: Literal["available","occupied","cleaning","maintenance","blocked"]
class AdmissionIn(BaseModel):
    patient_id: str; bed_id: str; consultant: Optional[str]=""; department: Optional[str]=""
    admission_type: Literal["elective","emergency","transfer_in","direct"]="direct"
    diagnosis: Optional[str]=""; deposit: float=Field(0, ge=0)
class TransferIn(BaseModel):
    bed_id: str; reason: Optional[str]=""
class DischargeIn(BaseModel):
    discharge_type: Literal["discharge","death","lama","referral"]="discharge"
    summary: Optional[str]=""; follow_up: Optional[str]=""
class BillItemIn(BaseModel):
    description: str; category: str="service"; quantity: float=Field(1, gt=0); unit_price: float=Field(0, ge=0)
    gst_pct: Optional[float]=Field(None, ge=0, le=28); tariff_id: Optional[str]=None; department: Optional[str]=""
class DepositIn(BaseModel):
    amount: float=Field(..., gt=0); mode: str="cash"; note: Optional[str]=""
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
    test_name: str; catalog_id: Optional[str]=None
    priority: Literal["routine","urgent","stat"]="routine"; notes: Optional[str]=""
    modality: Optional[str]=""  # radiology: X-ray/CT/MRI/Ultrasound
    department: Optional[str]=""
class OrderResultIn(BaseModel):
    result: str; status: Literal["completed","critical","cancelled"]="completed"
class ClaimIn(BaseModel):
    admission_id: str; insurer: str; policy_number: Optional[str]=""
    preauth_amount: float=Field(0, ge=0); status: str="preauth_requested"
    tpa_name: Optional[str]=""; package_name: Optional[str]=""

async def _get(coll, key, val, clinic_id):
    doc = await db[coll].find_one({key: val, "clinic_id": clinic_id}, {"_id":0})
    if not doc: raise HTTPException(404, "Not found")
    return doc

@api_router.get("/hospital/status")
async def hospital_status(user: dict = Depends(require_hospital)):
    cid=user["clinic_id"]; ent=await get_clinic_entitlements(cid)
    beds=await db.hospital_beds.find({"clinic_id":cid},{"_id":0,"status":1}).to_list(1000)
    adm=await db.hospital_admissions.count_documents({"clinic_id":cid,"status":"admitted"})
    return {"enabled":True,"plan":ent.get("plan"),"account_type":ent.get("account_type"),"price_monthly":1399,"price_annual":13990,
            "beds_total":len(beds),"beds_available":sum(b["status"]=="available" for b in beds),
            "beds_occupied":sum(b["status"]=="occupied" for b in beds),"admitted":adm}

@api_router.post("/hospital/wards")
async def create_ward(body: WardIn, user: dict = Depends(require_module("settings"))):
    doc={"ward_id":_id("ward"),"clinic_id":user["clinic_id"],**body.dict(),"created_at":_now()}
    await db.hospital_wards.insert_one(dict(doc)); await log_audit(user,"hospital.ward","ward",doc["ward_id"],{"name":doc["name"]}); return doc

@api_router.get("/hospital/wards")
async def list_wards(user: dict = Depends(require_module_read("ipd"))):
    items=await db.hospital_wards.find({"clinic_id":user["clinic_id"]},{"_id":0}).to_list(200)
    return {"items":items}

@api_router.post("/hospital/beds")
async def create_bed(body: BedIn, user: dict = Depends(require_module("settings"))):
    await _get("hospital_wards","ward_id",body.ward_id,user["clinic_id"])
    doc={"bed_id":_id("bed"),"clinic_id":user["clinic_id"],**body.dict(),
         "status":"available","current_admission_id":None,"created_at":_now()}
    await db.hospital_beds.insert_one(dict(doc)); await log_audit(user,"hospital.bed","bed",doc["bed_id"],{"label":doc["label"]}); return doc

@api_router.get("/hospital/bed-board")
async def bed_board(user: dict = Depends(require_module_read("ipd"))):
    cid=user["clinic_id"]
    wards=await db.hospital_wards.find({"clinic_id":cid},{"_id":0}).to_list(200)
    beds=await db.hospital_beds.find({"clinic_id":cid},{"_id":0,"status":1}).to_list(1000)
    admitted=await db.hospital_admissions.find(
        {"clinic_id":cid,"status":"admitted"},{"_id":0,"admission_id":1,"patient_name":1}).to_list(1000)
    by_adm={a["admission_id"]:a.get("patient_name") for a in admitted}
    for b in beds:
        b["patient_name"]=by_adm.get(b.get("current_admission_id"))
    active=[b for b in beds if b.get("is_active") is not False]
    return {"wards":wards,"beds":beds,
            "summary":{s:sum(b["status"]==s for b in active) for s in ("available","occupied","cleaning","maintenance","blocked")}}

@api_router.patch("/hospital/wards/{ward_id}")
async def update_ward(ward_id:str, body:WardUpdate, user:dict=Depends(require_module("settings"))):
    await _get("hospital_wards","ward_id",ward_id,user["clinic_id"])
    updates={k:v for k,v in body.dict().items() if v is not None}; updates["updated_at"]=_now()
    if body.is_active is False:
        occupied=await db.hospital_beds.count_documents(
            {"clinic_id":user["clinic_id"],"ward_id":ward_id,"status":"occupied"})
        if occupied: raise HTTPException(409,"Ward has occupied beds; discharge/transfer first")
    await db.hospital_wards.update_one({"ward_id":ward_id}, {"$set":updates})
    await log_audit(user,"hospital.ward_update","ward",ward_id,updates)
    return await _get("hospital_wards","ward_id",ward_id,user["clinic_id"])

@api_router.patch("/hospital/beds/{bed_id}")
async def update_bed(bed_id:str, body:BedUpdate, user:dict=Depends(require_module("settings"))):
    bed=await _get("hospital_beds","bed_id",bed_id,user["clinic_id"])
    if body.ward_id:
        await _get("hospital_wards","ward_id",body.ward_id,user["clinic_id"])
    if body.is_active is False and bed.get("status")=="occupied":
        raise HTTPException(409,"Bed is occupied; discharge/transfer before deactivating")
    updates={k:v for k,v in body.dict().items() if v is not None}; updates["updated_at"]=_now()
    await db.hospital_beds.update_one({"bed_id":bed_id}, {"$set":updates})
    await log_audit(user,"hospital.bed_update","bed",bed_id,updates)
    return await _get("hospital_beds","bed_id",bed_id,user["clinic_id"])

@api_router.patch("/hospital/beds/{bed_id}/status")
async def bed_status(bed_id:str, body:BedStatusIn, user:dict=Depends(require_module("ipd"))):
    bed=await _get("hospital_beds","bed_id",bed_id,user["clinic_id"])
    if bed.get("current_admission_id") and body.status!="occupied":
        raise HTTPException(409,"Bed has an active admission; discharge or transfer first")
    await db.hospital_beds.update_one({"bed_id":bed_id},{"$set":{"status":body.status,"updated_at":_now()}})
    return {"ok":True,"bed_id":bed_id,"status":body.status}

@api_router.post("/hospital/admissions")
async def admit(body:AdmissionIn, user:dict=Depends(require_module("ipd"))):
    cid=user["clinic_id"]
    bed=await _get("hospital_beds","bed_id",body.bed_id,cid)
    if bed.get("is_active") is False: raise HTTPException(409,"Bed is deactivated in Hospital Settings")
    ward=await db.hospital_wards.find_one({"ward_id":bed.get("ward_id"),"clinic_id":cid},{"_id":0,"is_active":1})
    if ward and ward.get("is_active") is False: raise HTTPException(409,"Ward is deactivated in Hospital Settings")
    if bed["status"]!="available": raise HTTPException(409,f"Bed is {bed['status']}")
    patient=await db.patients.find_one({"patient_id":body.patient_id,"clinic_id":cid},{"_id":0,"name":1,"phone":1,"uhid":1})
    if not patient: raise HTTPException(404,"Patient not found")
    doc={"admission_id":_id("adm"),"clinic_id":cid,**body.dict(),"patient_name":patient.get("name",""),
         "uhid":patient.get("uhid"),"status":"admitted","admitted_at":_now(),"discharged_at":None,"created_by":user.get("user_id"),
         "bed_segments":[{"bed_id":body.bed_id,"bed_label":bed.get("label"),"daily_rate":float(bed.get("daily_rate") or 0),"from_at":_now(),"to_at":None}]}
    # Atomic bed claim: concurrent admits cannot double-book the same bed.
    claimed=await db.hospital_beds.update_one(
        {"bed_id":body.bed_id,"clinic_id":cid,"status":"available"},
        {"$set":{"status":"occupied","current_admission_id":doc["admission_id"]}})
    if not claimed.modified_count:
        raise HTTPException(409,"Bed was just taken; refresh the bed board")
    await db.hospital_admissions.insert_one(dict(doc))
    if body.deposit>0:
        await db.hospital_deposits.insert_one({"deposit_id":_id("dep"),"clinic_id":cid,
            "admission_id":doc["admission_id"],"amount":body.deposit,"mode":"cash","note":"Admission deposit","created_at":_now()})
    await log_audit(user,"hospital.admit","admission",doc["admission_id"],{"bed_id":body.bed_id})
    return doc

@api_router.get("/hospital/admissions")
async def list_admissions(status:Optional[str]=Query(None), user:dict=Depends(require_module_read("ipd"))):
    q={"clinic_id":user["clinic_id"]}
    if status: q["status"]=status
    items=await db.hospital_admissions.find(q,{"_id":0}).sort("admitted_at",-1).to_list(500)
    beds=await db.hospital_beds.find({"clinic_id":user["clinic_id"]},{"_id":0,"bed_id":1,"label":1}).to_list(1000)
    labels={b["bed_id"]:b.get("label") for b in beds}
    for a in items: a["bed_label"]=labels.get(a.get("bed_id"))
    return {"items":items}

@api_router.post("/hospital/admissions/{admission_id}/transfer")
async def transfer(admission_id:str, body:TransferIn, user:dict=Depends(require_module("ipd"))):
    cid=user["clinic_id"]; adm=await _get("hospital_admissions","admission_id",admission_id,cid)
    if adm["status"]!="admitted": raise HTTPException(409,"Admission is not active")
    new=await _get("hospital_beds","bed_id",body.bed_id,cid)
    if new.get("is_active") is False: raise HTTPException(409,"Bed is deactivated in Hospital Settings")
    if new["status"]!="available": raise HTTPException(409,f"Bed is {new['status']}")
    claimed=await db.hospital_beds.update_one(
        {"bed_id":body.bed_id,"clinic_id":cid,"status":"available"},
        {"$set":{"status":"occupied","current_admission_id":admission_id}})
    if not claimed.modified_count:
        raise HTTPException(409,"Bed was just taken; refresh the bed board")
    await db.hospital_beds.update_one({"bed_id":adm["bed_id"],"clinic_id":cid},{"$set":{"status":"cleaning","current_admission_id":None}})
    await db.hospital_transfers.insert_one({"transfer_id":_id("trf"),"clinic_id":cid,"admission_id":admission_id,
        "from_bed_id":adm["bed_id"],"to_bed_id":body.bed_id,"reason":body.reason,"created_at":_now()})
    now=_now(); segments=list(adm.get("bed_segments") or [])
    if segments and not segments[-1].get("to_at"): segments[-1]={**segments[-1],"to_at":now}
    elif not segments:
        old=await db.hospital_beds.find_one({"bed_id":adm["bed_id"],"clinic_id":cid},{"_id":0}) or {}
        segments=[{"bed_id":adm["bed_id"],"bed_label":old.get("label"),"daily_rate":float(old.get("daily_rate") or 0),"from_at":adm.get("admitted_at"),"to_at":now}]
    segments.append({"bed_id":body.bed_id,"bed_label":new.get("label"),"daily_rate":float(new.get("daily_rate") or 0),"from_at":now,"to_at":None})
    await db.hospital_admissions.update_one({"admission_id":admission_id,"clinic_id":cid},{"$set":{"bed_id":body.bed_id,"bed_segments":segments}})
    await log_audit(user,"hospital.transfer","admission",admission_id,{"to_bed_id":body.bed_id})
    return {"ok":True,"admission_id":admission_id,"bed_id":body.bed_id}

@api_router.post("/hospital/admissions/{admission_id}/discharge")
async def discharge(admission_id:str, body:DischargeIn, user:dict=Depends(require_module("ipd"))):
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
    bed_segments=[]
    for seg in adm.get("bed_segments") or []:
        try:
            seg_start=datetime.fromisoformat(seg["from_at"])
            seg_end=datetime.fromisoformat(seg["to_at"]) if seg.get("to_at") else (datetime.fromisoformat(adm["discharged_at"]) if adm.get("discharged_at") else datetime.now(timezone.utc))
            seg_days=max(1,(seg_end-seg_start).days+(1 if (seg_end-seg_start).seconds>0 else 0))
        except Exception: seg_days=1
        rate=float(seg.get("daily_rate") or 0)
        bed_segments.append({**seg,"days":seg_days,"amount":round(seg_days*rate,2)})
    if bed_segments:
        days=sum(x["days"] for x in bed_segments); bed_charge=round(sum(x["amount"] for x in bed_segments),2)
    else:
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
    discount=round(min(discount,subtotal+gst_total),2)
    total=round(max(0,subtotal+gst_total-discount),2)
    deposits=await db.hospital_deposits.find({"clinic_id":cid,"admission_id":admission_id},{"_id":0}).to_list(200)
    payments=await db.hospital_payments.find({"clinic_id":cid,"admission_id":admission_id},{"_id":0}).to_list(200)
    refunds=await db.hospital_refunds.find({"clinic_id":cid,"admission_id":admission_id},{"_id":0}).to_list(200)
    paid=round(sum(d["amount"] for d in deposits)+sum(x["amount"] for x in payments)-sum(r["amount"] for r in refunds),2)
    return {"admission_id":admission_id,"patient_id":adm.get("patient_id"),"patient_name":adm.get("patient_name"),"uhid":adm.get("uhid"),"bed_label":bed.get("label"),
            "days":days,"bed_charge":bed_charge,"items":items,"items_total":items_total,
            "subtotal":subtotal,"gst_total":round(gst_total,2),"discount":discount,
            "discount_reason":adm.get("discount_reason"),"total":total,
            "deposits":deposits,"payments":payments,"refunds":refunds,
            "paid":paid,"balance":round(max(0,total-paid),2),
            "refund_due":round(max(0,paid-total),2),"bed_segments":bed_segments,
            "finalized_invoice_id":adm.get("bill_finalized_invoice_id")}

@api_router.get("/hospital/admissions/{admission_id}/bill")
async def ipd_bill(admission_id:str, user:dict=Depends(require_module("billing"))):
    return await _bill(user["clinic_id"],admission_id)

@api_router.post("/hospital/admissions/{admission_id}/bill-items")
async def add_bill_item(admission_id:str, body:BillItemIn, user:dict=Depends(require_module("billing"))):
    adm_doc=await _get("hospital_admissions","admission_id",admission_id,user["clinic_id"])
    if adm_doc.get("bill_finalized_invoice_id"):
        raise HTTPException(409,"Bill already finalized; items cannot change")
    data=body.dict()
    if data.get("gst_pct") is None:  # fall back to Hospital Settings default GST
        data["gst_pct"]=(await _hospital_settings(user["clinic_id"]))["billing"]["default_gst_pct"]
    if body.tariff_id:  # price/GST come from the tariff master, not the client
        tariff=await _get("hospital_tariffs","tariff_id",body.tariff_id,user["clinic_id"])
        if tariff.get("is_active") is False:
            raise HTTPException(409,"Tariff is deactivated in Hospital Settings")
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
    adm_doc=await _get("hospital_admissions","admission_id",body.admission_id,user["clinic_id"])
    doc={"note_id":_id("note"),"clinic_id":user["clinic_id"],**body.dict(),
         "patient_name":adm_doc.get("patient_name"),"created_by":user.get("user_id"),"created_at":_now()}
    await db.hospital_nursing_notes.insert_one(dict(doc)); await log_audit(user,"hospital.nursing_note","admission",body.admission_id,{}); return doc

@api_router.get("/hospital/nursing/notes")
async def list_notes(admission_id:Optional[str]=Query(None), user:dict=Depends(require_module_read("nursing"))):
    q={"clinic_id":user["clinic_id"]}
    if admission_id: q["admission_id"]=admission_id
    items=await db.hospital_nursing_notes.find(q,{"_id":0}).sort("created_at",-1).to_list(200)
    return {"items":items}

@api_router.post("/hospital/emergency/triage")
async def triage(body:TriageIn, user:dict=Depends(require_module("emergency"))):
    if body.patient_id: await _patient(user["clinic_id"],body.patient_id)
    doc={"triage_id":_id("er"),"clinic_id":user["clinic_id"],**body.dict(),"status":"waiting","created_at":_now()}
    await db.hospital_emergency.insert_one(dict(doc)); await log_audit(user,"hospital.triage","emergency",doc["triage_id"],{"triage":body.triage,"mlc":body.mlc}); return doc

@api_router.get("/hospital/emergency")
async def list_er(status:Optional[str]=Query(None), user:dict=Depends(require_module_read("emergency"))):
    q={"clinic_id":user["clinic_id"],
       "status":status if status else {"$in":["waiting","stabilising"]}}
    items=await db.hospital_emergency.find(q,{"_id":0}).sort("created_at",1).to_list(200)
    return {"items":items}

@api_router.post("/hospital/ot/bookings")
async def ot_book(body:OTIn, user:dict=Depends(require_module("ot"))):
    if body.admission_id:
        await _get("hospital_admissions","admission_id",body.admission_id,user["clinic_id"])
    doc={"ot_id":_id("ot"),"clinic_id":user["clinic_id"],**body.dict(),"status":"scheduled","created_at":_now()}
    await db.hospital_ot_bookings.insert_one(dict(doc)); await log_audit(user,"hospital.ot_book","ot_booking",doc["ot_id"],{"procedure":body.procedure}); return doc

@api_router.get("/hospital/ot/bookings")
async def ot_list(user:dict=Depends(require_module_read("ot"))):
    items=await db.hospital_ot_bookings.find({"clinic_id":user["clinic_id"]},{"_id":0}).sort("scheduled_at",1).to_list(200)
    return {"items":items}

async def _order(coll,prefix,body,user):
    data=body.dict(); catalog=None
    if data.get("patient_id"): await _patient(user["clinic_id"],data["patient_id"])
    if data.get("admission_id"):
        await _get("hospital_admissions","admission_id",data["admission_id"],user["clinic_id"])
    catalog_coll="hospital_lab_tests" if prefix=="lab" else "hospital_radiology_services"
    key="lab_test_id" if prefix=="lab" else "radiology_service_id"
    if data.get("catalog_id"):
        catalog=await _get(catalog_coll,key,data["catalog_id"],user["clinic_id"])
    else:  # match by name so OPD free-text orders pick up catalog pricing
        catalog=await db[catalog_coll].find_one(
            {"clinic_id":user["clinic_id"],
             "name":{"$regex":f"^{re.escape(str(data.get('test_name') or '').strip())}$","$options":"i"}},{"_id":0})
    if catalog:
        if catalog.get("is_active") is False:
            raise HTTPException(409,"This test/service is deactivated in Hospital Settings")
        data.update({"test_name":catalog["name"],"catalog_id":catalog.get(key),
                     "price":catalog.get("price",0),"gst_pct":catalog.get("gst_pct",0),
                     "department":data.get("department") or catalog.get("department",""),
                     "modality":data.get("modality") or catalog.get("modality","")})
    patient_name=""
    if data.get("patient_id"):
        pat=await db.patients.find_one({"patient_id":data["patient_id"],"clinic_id":user["clinic_id"]},{"_id":0,"name":1})
        patient_name=(pat or {}).get("name","")
    elif data.get("admission_id"):
        adm_doc=await db.hospital_admissions.find_one({"admission_id":data["admission_id"],"clinic_id":user["clinic_id"]},{"_id":0,"patient_name":1,"patient_id":1})
        patient_name=(adm_doc or {}).get("patient_name","")
        if adm_doc and not data.get("patient_id"): data["patient_id"]=adm_doc.get("patient_id")
    doc={"order_id":_id(prefix),"clinic_id":user["clinic_id"],**data,"patient_name":patient_name,"status":"ordered","result":None,"created_at":_now()}
    await db[coll].insert_one(dict(doc)); await log_audit(user,"hospital.order",coll,doc["order_id"],{"test_name":body.test_name}); return doc

@api_router.post("/hospital/lab/orders")
async def lab_order(body:OrderIn, user:dict=Depends(require_module("lab"))):
    return await _order("hospital_lab_orders","lab",body,user)
@api_router.post("/hospital/radiology/orders")
async def rad_order(body:OrderIn, user:dict=Depends(require_module("radiology"))):
    return await _order("hospital_radiology_orders","rad",body,user)
@api_router.get("/hospital/lab/orders")
async def lab_list(status:Optional[str]=Query(None), user:dict=Depends(require_module_read("lab"))):
    q={"clinic_id":user["clinic_id"]}
    if status: q["status"]=status
    return {"items":await db.hospital_lab_orders.find(q,{"_id":0}).sort("created_at",-1).to_list(200)}
@api_router.get("/hospital/radiology/orders")
async def rad_list(status:Optional[str]=Query(None), user:dict=Depends(require_module_read("radiology"))):
    q={"clinic_id":user["clinic_id"]}
    if status: q["status"]=status
    return {"items":await db.hospital_radiology_orders.find(q,{"_id":0}).sort("created_at",-1).to_list(200)}

@api_router.post("/hospital/insurance/claims")
async def claim(body:ClaimIn, user:dict=Depends(require_module("insurance"))):
    adm_doc=await _get("hospital_admissions","admission_id",body.admission_id,user["clinic_id"])
    doc={"claim_id":_id("claim"),"clinic_id":user["clinic_id"],**body.dict(),
         "patient_id":adm_doc.get("patient_id"),"patient_name":adm_doc.get("patient_name"),"created_at":_now()}
    await db.hospital_insurance_claims.insert_one(dict(doc)); await log_audit(user,"hospital.claim","claim",doc["claim_id"],{"insurer":body.insurer}); return doc
@api_router.get("/hospital/insurance/claims")
async def claims(user:dict=Depends(require_module_read("insurance"))):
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
    settings=await _hospital_settings(user["clinic_id"])
    wa=settings.get("whatsapp") or {}
    texts=(wa.get("templates") or {})
    text=message or texts.get(template,"Update from your hospital.")
    name=(patient or {}).get("name") or ""
    uhid=(patient or {}).get("uhid") or ""
    # Templates configured in Hospital Settings support placeholders.
    ctx=(patient or {}).get("_wa_context") or {}
    for key, val in (("{name}",name),("{uhid}",uhid),
                     ("{hospital}",settings["profile"].get("name") or "your hospital"),
                     ("{token}",ctx.get("token","")),("{department}",ctx.get("department",""))):
        text=str(text).replace(key,str(val))
    body=f"Hello {name},\n{text}" + (f"\nUHID: {uhid}" if uhid and "{uhid}" not in str(message or texts.get(template,"")) else "")
    doc={"notification_id":_id("wa"),"clinic_id":user["clinic_id"],
         "patient_id":(patient or {}).get("patient_id"),"phone":(patient or {}).get("phone",""),
         "template":template,"message":body,"ref_id":ref_id,"status":"queued","created_at":_now()}
    if wa.get("enabled") is False:
        doc["status"]="skipped_disabled"
    elif wa.get("opt_in_required") and (patient or {}).get("whatsapp_opt_in") is False:
        doc["status"]="skipped_no_opt_in"
    elif doc["phone"]:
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
    settings=await _hospital_settings(user["clinic_id"])
    module_roles={m:list(settings["roles"]["module_roles"].get(m, roles))
                  for m,roles in MODULE_ROLES.items()}
    module_roles["settings"]=["admin"]  # write is admin-only regardless of stored matrix
    role = normalize_role(user.get("role"))
    return {"role":role, "role_label":ROLE_LABELS.get(role, role),
            "roles":[{"id":r,"label":ROLE_LABELS[r]} for r in HOSPITAL_ROLES if r != "super_admin"],
            "modules":{m:(role in tuple(roles)+("admin","super_admin"))
                       for m,roles in module_roles.items()},
            "read_modules":{m:(role in tuple(MODULE_READ_ROLES[m])+tuple(module_roles[m])+("admin","super_admin"))
                            for m in MODULE_ROLES},
            "module_roles":module_roles,
            "module_read_roles":{m:list(r) for m,r in MODULE_READ_ROLES.items()}}

@api_router.get("/hospital/audit")
async def hospital_audit(limit:int=Query(100,ge=1,le=500), user:dict=Depends(require_module("audit"))):
    items=await db.audit_logs.find(
        {"clinic_id":user["clinic_id"],"event":{"$regex":"^(hospital\\.|patient\\.register)"}},
        {"_id":0}).sort("created_at",-1).to_list(limit)
    return {"items":items}

class NotifyIn(BaseModel):
    patient_id:str; template:Literal["token","report_ready","bill_due","discharge","appointment"]="appointment"
    message:Optional[str]=None; ref_id:Optional[str]=None
    token:Optional[str]=None; department:Optional[str]=None

@api_router.post("/hospital/whatsapp/notify")
async def whatsapp_notify(body:NotifyIn, user:dict=Depends(require_module("front_office"))):
    patient=await _patient(user["clinic_id"],body.patient_id)
    patient["_wa_context"]={"token":body.token or "","department":body.department or ""}
    return await _whatsapp_notify(user,patient,body.template,body.message,body.ref_id)

@api_router.get("/hospital/whatsapp/notifications")
async def whatsapp_notifications(user:dict=Depends(require_module("front_office"))):
    return {"items":await db.hospital_notifications.find({"clinic_id":user["clinic_id"]},{"_id":0}).sort("created_at",-1).to_list(200)}

# ---- Masters: departments, doctors, tariffs, packages, lab/radiology catalogs ----
# Configured from Hospital Settings. Records are deactivated (is_active=False),
# never hard-deleted, so old bills/reports keep their references.
class DepartmentIn(BaseModel):
    name:str; code:Optional[str]=""; description:Optional[str]=""; is_active:bool=True
class DepartmentUpdate(BaseModel):
    name:Optional[str]=None; code:Optional[str]=None
    description:Optional[str]=None; is_active:Optional[bool]=None
class DoctorIn(BaseModel):
    name:str; department:Optional[str]=""; qualification:Optional[str]=""
    registration_number: Optional[str]=""; consultation_fee: float=Field(0, ge=0)
    phone:Optional[str]=""; email:Optional[str]=""; timings:Optional[str]=""
    user_id:Optional[str]=None; is_active:bool=True
class DoctorUpdate(BaseModel):
    name:Optional[str]=None; department:Optional[str]=None; qualification:Optional[str]=None
    registration_number:Optional[str]=None; consultation_fee: Optional[float]=Field(None, ge=0)
    phone:Optional[str]=None; email:Optional[str]=None; timings:Optional[str]=None
    user_id:Optional[str]=None; is_active:Optional[bool]=None
class TariffIn(BaseModel):
    name: str; category: str="service"; price: float=Field(0, ge=0); gst_pct: float=Field(0, ge=0, le=28)
    department:Optional[str]=""; code:Optional[str]=""; is_active:bool=True
class TariffUpdate(BaseModel):
    name:Optional[str]=None; category:Optional[str]=None; price:Optional[float]=None
    gst_pct:Optional[float]=None; department:Optional[str]=None
    code:Optional[str]=None; is_active:Optional[bool]=None
class PackageIn(BaseModel):
    name: str; price: float=Field(0, ge=0); gst_pct: float=Field(0, ge=0, le=28); items: List[str]=[]
    department:Optional[str]=""; code:Optional[str]=""; is_active:bool=True
class PackageUpdate(BaseModel):
    name:Optional[str]=None; price: Optional[float]=Field(None, ge=0); gst_pct: Optional[float]=Field(None, ge=0, le=28)
    items:Optional[List[str]]=None; department:Optional[str]=None
    code:Optional[str]=None; is_active:Optional[bool]=None
class LabTestIn(BaseModel):
    name: str; code: Optional[str]=""; price: float=Field(0, ge=0); gst_pct: float=Field(0, ge=0, le=28)
    department: Optional[str]="Laboratory"; sample_type:Optional[str]=""
    normal_range:Optional[str]=""; turnaround_hours:Optional[float]=None; is_active:bool=True
class LabTestUpdate(BaseModel):
    name:Optional[str]=None; code:Optional[str]=None; price:Optional[float]=None
    gst_pct:Optional[float]=None; department:Optional[str]=None
    sample_type:Optional[str]=None; normal_range:Optional[str]=None
    turnaround_hours:Optional[float]=None; is_active:Optional[bool]=None
class RadiologyServiceIn(BaseModel):
    name: str; code: Optional[str]=""; modality: str="X-ray"; price: float=Field(0, ge=0); gst_pct: float=Field(0, ge=0, le=28)
    department:Optional[str]="Radiology"; preparation:Optional[str]=""; is_active:bool=True
class RadiologyServiceUpdate(BaseModel):
    name:Optional[str]=None; code:Optional[str]=None; modality:Optional[str]=None
    price: Optional[float]=Field(None, ge=0); gst_pct: Optional[float]=Field(None, ge=0, le=28); department:Optional[str]=None
    preparation:Optional[str]=None; is_active:Optional[bool]=None

async def _master_create(coll,prefix,body,user,event):
    name=str(getattr(body,"name","") or "").strip()
    if name:
        exists=await db[coll].find_one(
            {"clinic_id":user["clinic_id"],
             "name":{"$regex":f"^{re.escape(name)}$","$options":"i"}},{"_id":0,"name":1})
        if exists: raise HTTPException(409,f"{name} already exists; edit it instead")
    doc={f"{prefix}_id":_id(prefix),"clinic_id":user["clinic_id"],**body.dict(),
         "created_at":_now(),"updated_at":_now()}
    await db[coll].insert_one(dict(doc))
    await log_audit(user,event,prefix,doc[f"{prefix}_id"],{"name":doc.get("name")})
    return doc

async def _master_list(coll,user,active_only=False,limit=500):
    q={"clinic_id":user["clinic_id"]}
    if active_only: q["is_active"]={"$ne":False}
    return {"items":await db[coll].find(q,{"_id":0}).sort("name",1).to_list(limit)}

async def _master_update(coll,prefix,item_id,body,user,event):
    await _get(coll,f"{prefix}_id",item_id,user["clinic_id"])
    updates={k:v for k,v in body.dict().items() if v is not None}
    if not updates: raise HTTPException(400,"No fields to update")
    updates["updated_at"]=_now()
    await db[coll].update_one({f"{prefix}_id":item_id,"clinic_id":user["clinic_id"]},
                              {"$set":updates})
    await log_audit(user,event,prefix,item_id,updates)
    return await _get(coll,f"{prefix}_id",item_id,user["clinic_id"])

@api_router.post("/hospital/departments")
async def create_department(body:DepartmentIn, user:dict=Depends(require_module("settings"))):
    return await _master_create("hospital_departments","department",body,user,"hospital.department")
@api_router.get("/hospital/departments")
async def list_departments(active_only:bool=False, user:dict=Depends(require_hospital)):
    return await _master_list("hospital_departments",user,active_only,200)
@api_router.patch("/hospital/departments/{department_id}")
async def update_department(department_id:str, body:DepartmentUpdate, user:dict=Depends(require_module("settings"))):
    return await _master_update("hospital_departments","department",department_id,body,user,"hospital.department_update")

@api_router.post("/hospital/doctors")
async def create_hospital_doctor(body:DoctorIn, user:dict=Depends(require_module("settings"))):
    return await _master_create("hospital_doctors","doctor",body,user,"hospital.doctor")
@api_router.get("/hospital/doctors")
async def list_hospital_doctors(active_only:bool=False, user:dict=Depends(require_hospital)):
    return await _master_list("hospital_doctors",user,active_only,500)
@api_router.patch("/hospital/doctors/{doctor_id}")
async def update_hospital_doctor(doctor_id:str, body:DoctorUpdate, user:dict=Depends(require_module("settings"))):
    return await _master_update("hospital_doctors","doctor",doctor_id,body,user,"hospital.doctor_update")

@api_router.post("/hospital/tariffs")
async def create_tariff(body:TariffIn, user:dict=Depends(require_module("settings"))):
    return await _master_create("hospital_tariffs","tariff",body,user,"hospital.tariff")
@api_router.get("/hospital/tariffs")
async def list_tariffs(active_only:bool=False, user:dict=Depends(require_hospital)):
    return await _master_list("hospital_tariffs",user,active_only,500)
@api_router.patch("/hospital/tariffs/{tariff_id}")
async def update_tariff(tariff_id:str, body:TariffUpdate, user:dict=Depends(require_module("settings"))):
    return await _master_update("hospital_tariffs","tariff",tariff_id,body,user,"hospital.tariff_update")

@api_router.post("/hospital/packages")
async def create_package(body:PackageIn, user:dict=Depends(require_module("settings"))):
    return await _master_create("hospital_packages","package",body,user,"hospital.package")
@api_router.get("/hospital/packages")
async def list_packages(active_only:bool=False, user:dict=Depends(require_hospital)):
    return await _master_list("hospital_packages",user,active_only,200)
@api_router.patch("/hospital/packages/{package_id}")
async def update_package(package_id:str, body:PackageUpdate, user:dict=Depends(require_module("settings"))):
    return await _master_update("hospital_packages","package",package_id,body,user,"hospital.package_update")

@api_router.post("/hospital/lab/tests")
async def create_lab_test(body:LabTestIn, user:dict=Depends(require_module("lab"))):
    return await _master_create("hospital_lab_tests","lab_test",body,user,"hospital.lab_test")
@api_router.get("/hospital/lab/tests")
async def list_lab_tests(active_only:bool=False, user:dict=Depends(require_hospital)):
    return await _master_list("hospital_lab_tests",user,active_only,500)
@api_router.patch("/hospital/lab/tests/{lab_test_id}")
async def update_lab_test(lab_test_id:str, body:LabTestUpdate, user:dict=Depends(require_module("lab"))):
    return await _master_update("hospital_lab_tests","lab_test",lab_test_id,body,user,"hospital.lab_test_update")

@api_router.post("/hospital/radiology/services")
async def create_radiology_service(body:RadiologyServiceIn, user:dict=Depends(require_module("radiology"))):
    return await _master_create("hospital_radiology_services","radiology_service",body,user,"hospital.radiology_service")
@api_router.get("/hospital/radiology/services")
async def list_radiology_services(active_only:bool=False, user:dict=Depends(require_hospital)):
    return await _master_list("hospital_radiology_services",user,active_only,500)
@api_router.patch("/hospital/radiology/services/{radiology_service_id}")
async def update_radiology_service(radiology_service_id:str, body:RadiologyServiceUpdate, user:dict=Depends(require_module("radiology"))):
    return await _master_update("hospital_radiology_services","radiology_service",radiology_service_id,body,user,"hospital.radiology_service_update")

# ---- Hospital Settings endpoints + first-run setup ----
class HospitalSettingsUpdate(BaseModel):
    profile:Optional[dict]=None; registration:Optional[dict]=None
    timings:Optional[dict]=None; billing:Optional[dict]=None; tax:Optional[dict]=None
    pharmacy:Optional[dict]=None; whatsapp:Optional[dict]=None; roles:Optional[dict]=None
    setup_completed:Optional[bool]=None

async def _setup_checklist(cid, settings):
    async def count(coll, q=None):
        return await db[coll].count_documents({"clinic_id":cid,**(q or {})})
    checks=[
        ("profile","Hospital profile (name, address, phone)",
         bool(settings["profile"].get("name") and settings["profile"].get("phone"))),
        ("tax","GSTIN / tax details", bool(settings["tax"].get("gstin"))),
        ("departments","Departments", await count("hospital_departments",{"is_active":{"$ne":False}})>0),
        ("doctors","Doctors / consultants",
         await count("hospital_doctors",{"is_active":{"$ne":False}})>0
         or await db.users.count_documents({"clinic_id":cid,"role":"doctor"})>0),
        ("wards_beds","Wards & beds", await count("hospital_beds")>0),
        ("tariffs","Tariffs / charges", await count("hospital_tariffs",{"is_active":{"$ne":False}})>0),
        ("lab","Lab test catalog", await count("hospital_lab_tests",{"is_active":{"$ne":False}})>0),
        ("radiology","Radiology services", await count("hospital_radiology_services",{"is_active":{"$ne":False}})>0),
        ("pharmacy","Pharmacy medicines", await count("clinic_medicines")>0),
        ("team","Team & roles", await db.users.count_documents({"clinic_id":cid})>1),
    ]
    items=[{"key":k,"label":label,"done":bool(done)} for k,label,done in checks]
    return {"items":items,"done":sum(i["done"] for i in items),"total":len(items)}

@api_router.get("/hospital/settings")
async def get_hospital_settings(user:dict=Depends(require_module_read("settings"))):
    cid=user["clinic_id"]; settings=await _hospital_settings(cid)
    counts={}
    for key,coll in (("departments","hospital_departments"),("doctors","hospital_doctors"),
                     ("wards","hospital_wards"),("beds","hospital_beds"),
                     ("tariffs","hospital_tariffs"),("packages","hospital_packages"),
                     ("lab_tests","hospital_lab_tests"),
                     ("radiology_services","hospital_radiology_services"),
                     ("medicines","clinic_medicines")):
        counts[key]=await db[coll].count_documents({"clinic_id":cid})
    return {"settings":settings,"counts":counts,
            "setup":await _setup_checklist(cid,settings),
            "roles":list(HOSPITAL_ROLES),"modules":list(MODULE_ROLES.keys())}

@api_router.put("/hospital/settings")
async def update_hospital_settings(body:HospitalSettingsUpdate, user:dict=Depends(require_module("settings"))):
    cid=user["clinic_id"]
    current=await _hospital_settings(cid)
    incoming={k:v for k,v in body.dict().items() if v is not None}
    if not incoming: raise HTTPException(400,"No settings to update")
    merged=_validate_settings(_deep_merge(current,incoming))
    updates={"hospital_settings":merged}
    # Mirror profile/tax/UPI onto the clinic doc (invoices + generic settings).
    profile=merged["profile"]
    # Mirror submitted sections even when cleared, else stale clinic-doc
    # values resurrect on next settings load via the fallback in
    # _hospital_settings.
    if "profile" in incoming:
        for key in ("name","address","phone","license_number","tagline","logo_file_id","primary_color"):
            updates[key]=profile.get(key) or ""
    if "tax" in incoming: updates["gstin"]=merged["tax"].get("gstin") or ""
    if "billing" in incoming:
        updates["upi_vpa"]=merged["billing"].get("upi_vpa") or ""
        updates["upi_payee_name"]=merged["billing"].get("upi_payee_name","") or ""
    await db.clinics.update_one({"clinic_id":cid},{"$set":updates})
    await log_audit(user,"hospital.settings_update","hospital_settings",cid,
                    {"sections":sorted(incoming.keys())})
    return {"settings":merged,"setup":await _setup_checklist(cid,merged)}

@api_router.post("/hospital/settings/setup-defaults")
async def hospital_setup_defaults(user:dict=Depends(require_module("settings"))):
    """One-click first-run setup: standard departments + lab/radiology
    catalogs. Idempotent (skips names that already exist); prices stay 0
    for the hospital to fill in — we never invent their charges."""
    cid=user["clinic_id"]; created={"departments":0,"lab_tests":0,"radiology_services":0}
    departments=[("OPD","OPD"),("Emergency","ER"),("General Medicine","GM"),
                 ("General Surgery","GS"),("Paediatrics","PED"),("Obstetrics & Gynaecology","OBG"),
                 ("Orthopaedics","ORTHO"),("Laboratory","LAB"),("Radiology","RAD"),
                 ("Pharmacy","PHARM"),("ICU","ICU"),("Operation Theatre","OT")]
    lab_tests=[("Complete Blood Count (CBC)","CBC","Blood"),("Blood Sugar Fasting","FBS","Blood"),
               ("HbA1c","HBA1C","Blood"),("Lipid Profile","LIPID","Blood"),
               ("Liver Function Test (LFT)","LFT","Blood"),("Kidney Function Test (KFT)","KFT","Blood"),
               ("Thyroid Profile (T3/T4/TSH)","TFT","Blood"),("Urine Routine","URINE","Urine"),
               ("Widal Test","WIDAL","Blood"),("Dengue NS1","DENGUE","Blood"),
               ("Malaria Parasite (MP)","MP","Blood"),("ECG","ECG","")]
    radiology=[("X-Ray Chest PA","XR-CHEST","X-ray"),("Ultrasound Abdomen","USG-ABD","Ultrasound"),
               ("Ultrasound Pelvis","USG-PEL","Ultrasound"),("CT Head","CT-HEAD","CT"),
               ("MRI Brain","MRI-BRAIN","MRI")]
    async def seed(coll,prefix,rows,make):
        n=0
        for row in rows:
            doc=make(row)
            exists=await db[coll].find_one({"clinic_id":cid,"name":doc["name"]},{"_id":0})
            if exists:
                if exists.get("is_active") is False:
                    await db[coll].update_one({f"{prefix}_id":exists[f"{prefix}_id"],"clinic_id":cid},
                                              {"$set":{"is_active":True,"updated_at":_now()}})
                    n+=1
                continue
            doc.update({f"{prefix}_id":_id(prefix),"clinic_id":cid,"is_active":True,
                        "created_at":_now(),"updated_at":_now()})
            await db[coll].insert_one(dict(doc)); n+=1
        return n
    created["departments"]=await seed("hospital_departments","department",departments,
        lambda r:{"name":r[0],"code":r[1],"description":""})
    created["lab_tests"]=await seed("hospital_lab_tests","lab_test",lab_tests,
        lambda r:{"name":r[0],"code":r[1],"sample_type":r[2],"price":0,"gst_pct":0,
                  "department":"Laboratory","normal_range":"","turnaround_hours":None})
    created["radiology_services"]=await seed("hospital_radiology_services","radiology_service",radiology,
        lambda r:{"name":r[0],"code":r[1],"modality":r[2],"price":0,"gst_pct":0,
                  "department":"Radiology","preparation":""})
    await log_audit(user,"hospital.setup_defaults","hospital_settings",cid,created)
    settings=await _hospital_settings(cid)
    return {"ok":True,"created":created,"setup":await _setup_checklist(cid,settings)}

# ---- Front office: registration (UHID) + queue tokens ----
class RegistrationIn(BaseModel):
    patient_id:Optional[str]=None
    name:Optional[str]=None; age:Optional[int]=None; gender:Optional[str]="other"; phone:Optional[str]=""
    abha_id:Optional[str]=""; aadhar_number:Optional[str]=""
    attendant_name:Optional[str]=""; attendant_phone:Optional[str]=""
    emergency_contact:Optional[str]=""; allergies:Optional[str]=""
    dob:Optional[str]=None; blood_group:Optional[str]=None
    address:Optional[str]=None; city:Optional[str]=None
    referral_type:Optional[Literal["self","doctor","asha","runner","other"]]=None
    referral_name:Optional[str]=None; issue_token:bool=True
    registration_type:Literal["walk_in","appointment","emergency"]="walk_in"
    department:Optional[str]=""; doctor_name:Optional[str]=""; notify_whatsapp:bool=False
    @field_validator("aadhar_number")
    @classmethod
    def _check_aadhaar(cls, v):
        digits=normalize_aadhaar(v)
        return v if digits is None else digits

@api_router.post("/hospital/registrations")
async def register_patient(body:RegistrationIn, user:dict=Depends(require_module("front_office"))):
    cid=user["clinic_id"]
    if body.age is not None and not (0 <= body.age <= 130):
        raise HTTPException(400,"Age must be between 0 and 130")
    if body.phone and not re.fullmatch(r"\+?\d{7,15}", re.sub(r"[\s-]", "", str(body.phone))):
        raise HTTPException(400,"Phone must be 7-15 digits (optional leading +)")
    is_new_patient=False; duplicate_reused=False
    reg_settings=(await _hospital_settings(cid))["registration"]
    if body.patient_id:
        patient=await _patient(cid,body.patient_id)
        updates={}
        if not patient.get("uhid"):
            updates["uhid"]=await _format_uhid(cid,await _next_counter(cid,"uhid"))
        for key in ("attendant_name","attendant_phone","emergency_contact","allergies","abha_id",
                    "name","phone","dob","blood_group","address","city","referral_type","referral_name"):
            if getattr(body,key): updates[key]=getattr(body,key)
        if body.aadhar_number: updates.update(aadhaar_storage_fields(body.aadhar_number))
        if body.age is not None: updates["age"]=body.age
        if updates:
            await db.patients.update_one({"patient_id":patient["patient_id"],"clinic_id":cid},{"$set":updates})
            patient.update(updates)
    else:
        if not body.name:
            raise HTTPException(400,"Name is required for a new registration")
        if reg_settings.get("require_phone",True) and not body.phone:
            raise HTTPException(400,"Phone is required (Hospital Settings > Registration)")
        if reg_settings.get("require_abha") and not body.abha_id:
            raise HTTPException(400,"ABHA ID is required (Hospital Settings > Registration)")
        existing=None
        if body.aadhar_number:
            _clauses=aadhaar_search_clauses(body.aadhar_number)
            if _clauses:
                existing=await db.patients.find_one(
                    {"clinic_id":cid,"$or":_clauses},{"_id":0})
        if not existing and body.abha_id:
            existing=await db.patients.find_one(
                {"clinic_id":cid,"abha_id":body.abha_id},{"_id":0})
        if not existing and body.phone:
            existing=await db.patients.find_one(
                {"clinic_id":cid,"phone":body.phone,
                 "name":{"$regex":f"^{re.escape(body.name.strip())}$","$options":"i"}},{"_id":0})
        if existing:  # reuse the UHID profile, never duplicate
            patient=existing; duplicate_reused=True
            updates={}
            if not patient.get("uhid"):
                updates["uhid"]=await _format_uhid(cid,await _next_counter(cid,"uhid"))
            for key in ("attendant_name","attendant_phone","emergency_contact","allergies","abha_id",
                        "dob","blood_group","address","city","referral_type","referral_name"):
                if getattr(body,key): updates[key]=getattr(body,key)
            if body.aadhar_number: updates.update(aadhaar_storage_fields(body.aadhar_number))
            if body.age is not None: updates["age"]=body.age
            if updates:
                await db.patients.update_one({"patient_id":patient["patient_id"],"clinic_id":cid},
                                             {"$set":updates})
                patient.update(updates)
        else:
            patient={"patient_id":_id("pat"),"uhid":await _format_uhid(cid,await _next_counter(cid,"uhid")),
                     "clinic_id":cid,"name":body.name,"age":body.age or 0,"gender":body.gender or "other",
                     "phone":body.phone,"abha_id":body.abha_id,"attendant_name":body.attendant_name,
                     "attendant_phone":body.attendant_phone,"emergency_contact":body.emergency_contact,
                     "allergies":body.allergies,"registration_type":body.registration_type,
                     "dob":body.dob,"blood_group":body.blood_group,"address":body.address,
                     "city":body.city,"referral_type":body.referral_type or "self",
                     "referral_name":body.referral_name,"created_at":_now(),
                     **aadhaar_storage_fields(body.aadhar_number or "")}
            is_new_patient=True
            await db.patients.insert_one(dict(patient))
            await log_audit(user,"patient.register","patient",patient["patient_id"],{"uhid":patient["uhid"],"via":"hospital_front_office"})
    token=None
    if body.issue_token:
        today=_local_today(await _hospital_settings(cid))
        dept=body.department or reg_settings.get("default_department") or "OPD"
        seq=await _next_counter(cid,"token",{"date":today,"department":dept})
        token={"token_id":_id("tok"),"clinic_id":cid,"patient_id":patient["patient_id"],
               "patient_name":patient.get("name"),"uhid":patient.get("uhid"),"token_number":seq,
               "department":dept,"doctor_name":body.doctor_name,"registration_type":body.registration_type,
               "status":"waiting","date":today,"created_at":_now(),"called_at":None,"completed_at":None}
        await db.hospital_tokens.insert_one(dict(token))
        await log_audit(user,"hospital.token","token",token["token_id"],{"token_number":seq,"department":dept})
        if body.notify_whatsapp:
            _tpl=(await _hospital_settings(cid))["whatsapp"]["templates"]["token"] \
                .replace("{token}",str(seq)).replace("{department}",dept)
            await _whatsapp_notify(user,patient,"token",_tpl,token["token_id"])
    return {"patient":reveal_patient_aadhaar(dict(patient),user),"token":token,"is_new_patient":is_new_patient,"duplicate_reused":duplicate_reused}

@api_router.get("/hospital/tokens")
async def list_tokens(status:Optional[str]=Query(None), user:dict=Depends(require_module_read("front_office"))):
    q={"clinic_id":user["clinic_id"],
       "date":_local_today(await _hospital_settings(user["clinic_id"]))}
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
async def backfill_uhid(user:dict=Depends(require_module("settings"))):
    cid=user["clinic_id"]
    missing=await db.patients.find({"clinic_id":cid,"$or":[{"uhid":{"$exists":False}},{"uhid":None},{"uhid":""}]},
                                   {"_id":0,"patient_id":1}).sort("created_at",1).to_list(5000)
    for p in missing:
        await db.patients.update_one({"patient_id":p["patient_id"]},
            {"$set":{"uhid":await _format_uhid(cid,await _next_counter(cid,"uhid"))}})
    await log_audit(user,"hospital.uhid_backfill","patient","",{"count":len(missing)})
    return {"ok":True,"assigned":len(missing)}

@api_router.get("/hospital/patients/{patient_id}/emr")
async def patient_emr(patient_id:str, user:dict=Depends(require_module_read("opd"))):
    """Longitudinal EMR timeline for one UHID across every department."""
    cid=user["clinic_id"]; patient=await _patient(cid,patient_id)
    async def rows(coll,sort="created_at"):
        return await db[coll].find({"clinic_id":cid,"patient_id":patient_id},{"_id":0}).sort(sort,-1).to_list(200)
    admissions=await rows("hospital_admissions","admitted_at")
    adm_ids=[a["admission_id"] for a in admissions]
    nursing=await db.hospital_nursing_notes.find(
        {"clinic_id":cid,"admission_id":{"$in":adm_ids}},{"_id":0}).sort("created_at",-1).to_list(200) if adm_ids else []
    prescriptions=await rows("prescriptions"); invoices=await rows("invoices")
    for row in prescriptions+invoices: row.pop("share_token",None)
    return {"patient":reveal_patient_aadhaar(dict(patient),user),"visits":await rows("visits"),"prescriptions":prescriptions,
            "admissions":admissions,"lab_orders":await rows("hospital_lab_orders"),
            "radiology_orders":await rows("hospital_radiology_orders"),
            "vitals":await rows("hospital_vitals"),"consultations":await rows("hospital_consultations"),
            "nursing_notes":nursing,"invoices":invoices}

# ---- OPD: vitals + consultation (diagnosis, eRx, lab/rad orders) ----
class VitalsIn(BaseModel):
    patient_id:str; admission_id:Optional[str]=None
    bp_systolic:Optional[float]=None; bp_diastolic:Optional[float]=None; pulse:Optional[float]=None
    temperature_f:Optional[float]=None; spo2:Optional[float]=None; weight_kg:Optional[float]=None
    height_cm:Optional[float]=None; respiratory_rate:Optional[float]=None; notes:Optional[str]=""

@api_router.post("/hospital/opd/vitals")
async def record_vitals(body:VitalsIn, user:dict=Depends(require_module("opd"))):
    patient=await _patient(user["clinic_id"],body.patient_id)
    if body.admission_id:
        await _get("hospital_admissions","admission_id",body.admission_id,user["clinic_id"])
    doc={"vitals_id":_id("vit"),"clinic_id":user["clinic_id"],"uhid":patient.get("uhid"),"patient_name":patient.get("name"),
         **body.dict(),"recorded_by":user.get("user_id"),"created_at":_now()}
    if body.weight_kg and body.height_cm:
        doc["bmi"]=round(body.weight_kg/((body.height_cm/100)**2),1)
    await db.hospital_vitals.insert_one(dict(doc))
    await log_audit(user,"hospital.vitals","patient",body.patient_id,{})
    return doc

@api_router.get("/hospital/opd/vitals")
async def list_vitals(patient_id:Optional[str]=Query(None), user:dict=Depends(require_module_read("opd"))):
    q={"clinic_id":user["clinic_id"]}
    if patient_id: q["patient_id"]=patient_id
    return {"items":await db.hospital_vitals.find(q,{"_id":0}).sort("created_at",-1).to_list(100)}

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
    async def _catalog(coll,test):
        return await db[coll].find_one(
            {"clinic_id":cid,"is_active":{"$ne":False},
             "name":{"$regex":f"^{re.escape(str(test).strip())}$","$options":"i"}},{"_id":0}) or {}
    for test in body.lab_tests:
        cat=await _catalog("hospital_lab_tests",test)
        o={"order_id":_id("lab"),"clinic_id":cid,"patient_id":body.patient_id,"admission_id":None,
           "test_name":cat.get("name",test),"catalog_id":cat.get("lab_test_id"),"patient_name":patient.get("name"),
           "price":cat.get("price",0),"gst_pct":cat.get("gst_pct",0),
           "priority":"routine","notes":"","modality":"",
           "department":body.department or cat.get("department","Laboratory"),
           "status":"ordered","result":None,"consultation_id":doc["consultation_id"],"created_at":_now()}
        await db.hospital_lab_orders.insert_one(dict(o)); lab_ids.append(o["order_id"])
    for test in body.radiology_tests:
        cat=await _catalog("hospital_radiology_services",test)
        o={"order_id":_id("rad"),"clinic_id":cid,"patient_id":body.patient_id,"admission_id":None,
           "test_name":cat.get("name",test),"catalog_id":cat.get("radiology_service_id"),"patient_name":patient.get("name"),
           "price":cat.get("price",0),"gst_pct":cat.get("gst_pct",0),
           "priority":"routine","notes":"","modality":cat.get("modality",""),
           "department":body.department or cat.get("department","Radiology"),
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
async def list_consultations(patient_id:Optional[str]=Query(None), user:dict=Depends(require_module_read("opd"))):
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
    patient_name=""
    if check_admission and getattr(body,"admission_id",None):
        adm_doc=await _get("hospital_admissions","admission_id",body.admission_id,user["clinic_id"])
        patient_name=adm_doc.get("patient_name","")
    doc={f"{prefix}_id":_id(prefix),"clinic_id":user["clinic_id"],**body.dict(),"patient_name":patient_name,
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
async def list_mar(admission_id:Optional[str]=Query(None), user:dict=Depends(require_module_read("nursing"))):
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
async def list_handovers(user:dict=Depends(require_module_read("nursing"))):
    return await _nursing_list("hospital_handovers",None,user)
@api_router.post("/hospital/nursing/fluid")
async def create_fluid(body:FluidIn, user:dict=Depends(require_module("nursing"))):
    doc=await _nursing_create("hospital_fluid","fluid",body,user,"hospital.fluid")
    doc["balance_ml"]=body.intake_ml-body.output_ml
    await db.hospital_fluid.update_one({"fluid_id":doc["fluid_id"]},{"$set":{"balance_ml":doc["balance_ml"]}})
    return doc
@api_router.get("/hospital/nursing/fluid")
async def list_fluid(admission_id:Optional[str]=Query(None), user:dict=Depends(require_module_read("nursing"))):
    return await _nursing_list("hospital_fluid",admission_id,user)
@api_router.post("/hospital/nursing/rounds")
async def create_round(body:RoundIn, user:dict=Depends(require_module("nursing"))):
    return await _nursing_create("hospital_rounds","round",body,user,"hospital.round")
@api_router.get("/hospital/nursing/rounds")
async def list_rounds(admission_id:Optional[str]=Query(None), user:dict=Depends(require_module_read("nursing"))):
    return await _nursing_list("hospital_rounds",admission_id,user)

# ---- Emergency workflow: triage -> stabilise -> admit/discharge/refer ----
class EmergencyUpdate(BaseModel):
    status:Literal["waiting","stabilising","admitted","discharged","referred","deceased"]
    notes:Optional[str]=None
class EmergencyAdmitIn(BaseModel):
    bed_id:str; consultant:Optional[str]=""; department:Optional[str]="Emergency"
    diagnosis: Optional[str]=""; deposit: float=Field(0, ge=0)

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
    if er.get("status") in ("admitted","discharged","referred","deceased"):
        raise HTTPException(409,f"Emergency case already {er.get('status')}")
    patient_id=er.get("patient_id")
    if not patient_id:  # fast-track registration for unknown/unregistered patient
        patient_id=_id("pat")
        await db.patients.insert_one({
            "patient_id":patient_id,"uhid":await _format_uhid(cid,await _next_counter(cid,"uhid")),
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
    if order.get("status") in ("completed","critical","cancelled") and body.status not in (None,order.get("status")):
        raise HTTPException(409,"Lab order already final; result cannot change")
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
    if order.get("status") in ("reported","cancelled") and body.status not in (None,order.get("status")):
        raise HTTPException(409,"Radiology order already final; report cannot change")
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
    quantity: float=Field(..., gt=0); store: str="central"
class IssueIn(BaseModel):
    item_id: str; quantity: float=Field(..., gt=0); department: str; store: str="central"
class IndentIn(BaseModel):
    department: str; item_id: str; quantity: float=Field(..., gt=0); status: str="requested"
class POItem(BaseModel):
    item_id: str; quantity: float=Field(..., gt=0); unit_price: float=Field(0, ge=0)
class PurchaseOrderIn(BaseModel):
    supplier:str; items:List[POItem]=[]; status:str="ordered"
class GrnItem(BaseModel):
    item_id:str; batch:Optional[str]=""; expiry_date: Optional[str]=None; quantity: float=Field(..., gt=0); store: str="central"
class GrnIn(BaseModel):
    received:List[GrnItem]=[]

@api_router.post("/hospital/inventory/items")
async def create_inventory_item(body:InventoryItemIn, user:dict=Depends(require_module("inventory"))):
    return await _master_create("hospital_inventory_items","item",body,user,"hospital.inventory_item")
@api_router.get("/hospital/inventory/items")
async def list_inventory_items(user:dict=Depends(require_module_read("inventory"))):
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
async def list_stock(user:dict=Depends(require_module_read("inventory"))):
    return {"items":await db.hospital_stock.find({"clinic_id":user["clinic_id"]},{"_id":0}).sort("expiry_date",1).to_list(2000)}

@api_router.post("/hospital/inventory/issue")
async def issue_stock(body:IssueIn, user:dict=Depends(require_module("inventory"))):
    """Issue to a department/ward/OT sub-store, FEFO (earliest expiry first)."""
    cid=user["clinic_id"]
    await _get("hospital_inventory_items","item_id",body.item_id,cid)
    if body.quantity<=0: raise HTTPException(400,"Quantity must be positive")
    today=datetime.now(timezone.utc).date().isoformat()
    batches=await db.hospital_stock.find(
        {"clinic_id":cid,"item_id":body.item_id,"store":body.store,"quantity":{"$gt":0},
         "$or":[{"expiry_date":None},{"expiry_date":{"$gte":today}}]},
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
async def list_indents(user:dict=Depends(require_module_read("inventory"))):
    return {"items":await db.hospital_indents.find({"clinic_id":user["clinic_id"]},{"_id":0}).sort("created_at",-1).to_list(200)}

@api_router.post("/hospital/inventory/purchase-orders")
async def create_po(body:PurchaseOrderIn, user:dict=Depends(require_module("inventory"))):
    doc={"po_id":_id("po"),"clinic_id":user["clinic_id"],**body.dict(),
         "total":sum(i.quantity*i.unit_price for i in body.items),"created_at":_now()}
    await db.hospital_purchase_orders.insert_one(dict(doc))
    await log_audit(user,"hospital.purchase_order","purchase_order",doc["po_id"],{"supplier":body.supplier})
    return doc
@api_router.get("/hospital/inventory/purchase-orders")
async def list_pos(user:dict=Depends(require_module_read("inventory"))):
    return {"items":await db.hospital_purchase_orders.find({"clinic_id":user["clinic_id"]},{"_id":0}).sort("created_at",-1).to_list(200)}

@api_router.post("/hospital/inventory/purchase-orders/{po_id}/grn")
async def receive_grn(po_id:str, body:GrnIn, user:dict=Depends(require_module("inventory"))):
    cid=user["clinic_id"]
    po=await _get("hospital_purchase_orders","po_id",po_id,cid)
    if po.get("status")=="received":
        raise HTTPException(409,"Purchase order already received (GRN done)")
    received=[]
    for r in body.received:
        await _get("hospital_inventory_items","item_id",r.item_id,cid)
        doc={"stock_id":_id("stk"),"clinic_id":cid,**r.dict(),"po_id":po_id,"created_at":_now()}
        await db.hospital_stock.insert_one(dict(doc)); received.append(doc)
    await db.hospital_purchase_orders.update_one({"po_id":po_id},{"$set":{"status":"received","grn_at":_now()}})
    await log_audit(user,"hospital.grn","purchase_order",po_id,{"lines":len(received)})
    return {"ok":True,"po_id":po_id,"received":received}

@api_router.get("/hospital/inventory/alerts")
async def inventory_alerts(user:dict=Depends(require_module_read("inventory"))):
    cid=user["clinic_id"]
    items=(await list_inventory_items(user))["items"]
    expiry_days=int((await _hospital_settings(cid))["pharmacy"].get("expiry_alert_days") or 90)
    soon=(datetime.now(timezone.utc)+timedelta(days=expiry_days)).date().isoformat()
    stock=await db.hospital_stock.find({"clinic_id":cid,"quantity":{"$gt":0}},{"_id":0}).to_list(2000)
    expiring=[s for s in stock if s.get("expiry_date") and s["expiry_date"]<=soon]
    return {"low_stock":[i for i in items if i["low_stock"]],"expiring":expiring}

# ---- Billing extras: split payments, discount approval, refunds, finalize ----
class SplitPayment(BaseModel):
    mode: Literal["cash","upi","card","bank_transfer","insurance"]; amount: float=Field(..., gt=0); ref: Optional[str]=""
class SplitPaymentsIn(BaseModel):
    payments:List[SplitPayment]
class DiscountIn(BaseModel):
    amount: Optional[float]=Field(None, ge=0); percent: Optional[float]=Field(None, ge=0, le=100); reason: str=""
class RefundIn(BaseModel):
    amount: float=Field(..., gt=0); mode: str="cash"; reason: str=""

@api_router.post("/hospital/admissions/{admission_id}/payments")
async def add_split_payments(admission_id:str, body:SplitPaymentsIn, user:dict=Depends(require_module("billing"))):
    await _get("hospital_admissions","admission_id",admission_id,user["clinic_id"])
    if not body.payments: raise HTTPException(400,"At least one payment is required")
    docs=[]
    for p in body.payments:
        doc={"payment_id":_id("pay"),"clinic_id":user["clinic_id"],"admission_id":admission_id,
             **p.dict(),"created_by":user.get("user_id"),"created_at":_now()}
        await db.hospital_payments.insert_one(dict(doc)); docs.append(doc)
    await log_audit(user,"hospital.payment","admission",admission_id,
                    {"total":sum(d["amount"] for d in docs),"modes":[d["mode"] for d in docs]})
    return {"ok":True,"payments":docs,"bill":await _bill(user["clinic_id"],admission_id)}

@api_router.post("/hospital/admissions/{admission_id}/discount")
async def set_discount(admission_id:str, body:DiscountIn, user:dict=Depends(require_module("billing"))):
    if not body.amount and not body.percent:
        raise HTTPException(400,"Give discount amount or percent")
    if body.amount and body.percent:
        raise HTTPException(400,"Give discount amount or percent, not both")
    adm_doc=await _get("hospital_admissions","admission_id",admission_id,user["clinic_id"])
    if adm_doc.get("bill_finalized_invoice_id"):
        raise HTTPException(409,"Bill already finalized; discount cannot change")
    # Approval-based discount: above the Hospital Settings threshold needs
    # admin/doctor, not front desk/accounts alone.
    bill=await _bill(user["clinic_id"],admission_id)
    if body.amount and body.amount>bill["subtotal"]+bill["gst_total"]:
        raise HTTPException(400,"Discount cannot exceed the bill total")
    new_discount=round(bill["subtotal"]*body.percent/100,2) if body.percent else float(body.amount or 0)
    if bill["subtotal"]+bill["gst_total"]-new_discount < bill["paid"]-0.01:
        raise HTTPException(400,"Discount would make total less than already paid; refund first")
    pct=body.percent or (100*body.amount/bill["subtotal"] if bill["subtotal"] else 0)
    threshold=float((await _hospital_settings(user["clinic_id"]))["billing"]["discount_approval_pct"])
    if pct>threshold and user.get("role") not in ("admin","doctor","super_admin"):
        raise HTTPException(403,f"Discount above {threshold:g}% needs admin/doctor approval")
    updates={"discount_amount":body.amount or 0,"discount_percent":body.percent or 0,
             "discount_reason":body.reason,"discount_approved_by":user.get("user_id")}
    await db.hospital_admissions.update_one({"admission_id":admission_id},{"$set":updates})
    await log_audit(user,"hospital.discount","admission",admission_id,updates)
    return {"ok":True,"bill":await _bill(user["clinic_id"],admission_id)}

@api_router.post("/hospital/admissions/{admission_id}/refunds")
async def add_refund(admission_id:str, body:RefundIn, user:dict=Depends(require_module("billing"))):
    await _get("hospital_admissions","admission_id",admission_id,user["clinic_id"])
    bill=await _bill(user["clinic_id"],admission_id)
    if body.amount>max(0,bill["paid"]):
        raise HTTPException(400,"Refund cannot exceed amount paid")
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
    settings=await _hospital_settings(cid)
    bill_cfg=settings["billing"]
    invoice_number=(f"{bill_cfg['invoice_prefix']}-"
                    f"{await _next_counter(cid,'invoice'):0{int(bill_cfg['invoice_padding'])}d}")
    invoice={"invoice_id":_id("inv"),"invoice_number":invoice_number,
             "hospital_name":settings["profile"].get("name",""),
             "hospital_address":settings["profile"].get("address",""),
             "invoice_footer":bill_cfg.get("invoice_footer",""),
             "invoice_terms":bill_cfg.get("invoice_terms",""),
             "clinic_id":cid,"patient_id":adm.get("patient_id"),
             "patient_name":adm.get("patient_name"),"uhid":adm.get("uhid"),"admission_id":admission_id,
             "source":"hospital_ipd","amount":bill["total"],"subtotal":bill["subtotal"],
             "gst_total":bill["gst_total"],"discount":bill["discount"],"gstin":settings["tax"].get("gstin",""),
             "items":[{"description":f"Bed charges ({bill['days']} days)","quantity":bill["days"],
                       "unit_price":bill["bed_charge"]/bill["days"] if bill["days"] else 0,"amount":bill["bed_charge"]}]
                     +[{"description":i["description"],"quantity":i["quantity"],"unit_price":i["unit_price"],
                        "amount":i["amount"],"gst_pct":i.get("gst_pct",0)} for i in bill["items"]],
             "payments":[{"method":d.get("mode","cash"),"amount":d["amount"]} for d in bill["deposits"]]
                     +[{"method":p["mode"],"amount":p["amount"]} for p in bill["payments"]],
             "total":bill["total"],"paid_amount":bill["paid"],"balance_due":bill["balance"],
             "status":"paid" if bill["balance"]<=0 else ("partial" if bill["paid"]>0 else "unpaid"),
             "share_token":secrets.token_urlsafe(16),"created_at":_now()}
    claimed=await db.hospital_admissions.update_one(
        {"admission_id":admission_id,"clinic_id":cid,
         "$or":[{"bill_finalized_invoice_id":None},{"bill_finalized_invoice_id":{"$exists":False}}]},
        {"$set":{"bill_finalized_invoice_id":invoice["invoice_id"]}})
    if not claimed.modified_count:
        raise HTTPException(409,"Bill already finalized")
    await db.invoices.insert_one(dict(invoice))
    await log_audit(user,"hospital.bill_finalize","admission",admission_id,
                    {"invoice_id":invoice["invoice_id"],"total":bill["total"]})
    return {"ok":True,"invoice":invoice,"bill":bill}

@api_router.post("/hospital/admissions/{admission_id}/apply-package")
async def apply_package(admission_id:str, package_id:str=Query(...), user:dict=Depends(require_module("billing"))):
    adm_doc=await _get("hospital_admissions","admission_id",admission_id,user["clinic_id"])
    if adm_doc.get("bill_finalized_invoice_id"):
        raise HTTPException(409,"Bill already finalized; packages cannot change")
    package=await _get("hospital_packages","package_id",package_id,user["clinic_id"])
    if package.get("is_active") is False:
        raise HTTPException(409,"Package is deactivated in Hospital Settings")
    doc={"item_id":_id("ipditem"),"clinic_id":user["clinic_id"],"admission_id":admission_id,
         "description":f"Package: {package['name']}","category":"package","quantity":1,
         "unit_price":package["price"],"gst_pct":package.get("gst_pct",0),
         "department":package.get("department",""),"created_at":_now()}
    await db.hospital_bill_items.insert_one(dict(doc))
    await log_audit(user,"hospital.package_apply","admission",admission_id,{"package":package["name"]})
    return {"ok":True,"item":doc,"bill":await _bill(user["clinic_id"],admission_id)}

# ---- Separate billing types (GHIMS-style): OPD / lab-radiology / emergency ----
# Standalone bills live in hospital_bills; the IP final bill stays the
# existing admission bill above. Discount requests, advance deposits and
# referral/runner shares hang off these bills (and IP admissions where noted).
class HospitalBillItemIn(BaseModel):
    description: str; category: str="service"
    quantity: float=Field(1, gt=0); unit_price: float=Field(0, ge=0)
    gst_pct: Optional[float]=Field(None, ge=0, le=28)
    tariff_id: Optional[str]=None; order_id: Optional[str]=None
    order_type: Optional[Literal["lab","radiology"]]=None
class HospitalBillIn(BaseModel):
    bill_type: Literal["opd","lab_radio","emergency"]
    patient_id: Optional[str]=None; patient_name: Optional[str]=None
    items: List[HospitalBillItemIn]=Field(..., min_length=1)
    department: Optional[str]=""; doctor_name: Optional[str]=""
    token_id: Optional[str]=None; triage_id: Optional[str]=None
    admission_id: Optional[str]=None
    referral_type: Optional[Literal["self","doctor","asha","runner","other"]]="self"
    referral_name: Optional[str]=""; referral_share_pct: float=Field(0, ge=0, le=100)
    runner_name: Optional[str]=""; runner_share_pct: float=Field(0, ge=0, le=100)
    discount_amount: Optional[float]=Field(None, ge=0)
    discount_percent: Optional[float]=Field(None, ge=0, le=100)
    discount_reason: Optional[str]=""; payments: List[SplitPayment]=[]
class DiscountRequestIn(BaseModel):
    bill_id: Optional[str]=None; admission_id: Optional[str]=None
    amount: Optional[float]=Field(None, ge=0)
    percent: Optional[float]=Field(None, ge=0, le=100); reason: Optional[str]=""
class DiscountRequestReviewIn(BaseModel):
    status: Literal["approved","rejected"]; note: Optional[str]=""
class AdvanceDepositIn(BaseModel):
    patient_id: Optional[str]=None; admission_id: Optional[str]=None
    amount: float=Field(..., gt=0); mode: str="cash"; note: Optional[str]=""

def _standalone_bill_totals(items, discount_amount, discount_percent, payments,
                            referral_share_pct=0, runner_share_pct=0):
    """Recompute a standalone bill's money fields from its items/payments.
    Discount is amount xor percent, capped at the gross total; referral and
    runner shares are a percent of the total after discount."""
    if (discount_amount or 0) > 0 and (discount_percent or 0) > 0:
        raise HTTPException(400, "Give discount amount or percent, not both")
    for i in items:
        i["amount"]=round(float(i.get("quantity") or 0)*float(i.get("unit_price") or 0),2)
        i["gst_amount"]=round(i["amount"]*float(i.get("gst_pct") or 0)/100,2)
    subtotal=round(sum(i["amount"] for i in items),2)
    gst_total=round(sum(i["gst_amount"] for i in items),2)
    gross=round(subtotal+gst_total,2)
    if discount_percent:
        discount=round(gross*float(discount_percent)/100,2)
    else:
        discount=round(float(discount_amount or 0),2)
    discount=min(discount,gross)
    total=round(gross-discount,2)
    paid=round(sum(float(p.get("amount") or 0) for p in payments),2)
    balance=round(max(0,total-paid),2)
    status="paid" if balance<=0 else ("partial" if paid>0 else "unpaid")
    return {"subtotal":subtotal,"gst_total":gst_total,"discount":discount,
            "total":total,"paid":paid,"balance":balance,"refund_due":round(max(0,paid-total),2),"status":status,
            "referral_share_amount":round(total*float(referral_share_pct or 0)/100,2),
            "runner_share_amount":round(total*float(runner_share_pct or 0)/100,2)}

def _recompute_standalone_bill(bill):
    bill.update(_standalone_bill_totals(
        bill.get("items") or [], bill.get("discount_amount"),
        bill.get("discount_percent"), bill.get("payments") or [],
        bill.get("referral_share_pct"), bill.get("runner_share_pct")))
    return bill

def _payment_docs(payments, user):
    return [{"payment_id":_id("pay"),**p.dict(),"created_at":_now(),
             "created_by":user.get("user_id")} for p in payments]

@api_router.post("/hospital/billing/bills")
async def create_hospital_bill(body:HospitalBillIn, user:dict=Depends(require_module("billing"))):
    cid=user["clinic_id"]
    if not body.patient_id and not (body.patient_name or "").strip():
        raise HTTPException(400,"patient_id or patient_name is required")
    patient=await _patient(cid,body.patient_id) if body.patient_id else None
    if body.token_id: await _get("hospital_tokens","token_id",body.token_id,cid)
    if body.triage_id: await _get("hospital_emergency","triage_id",body.triage_id,cid)
    if body.admission_id: await _get("hospital_admissions","admission_id",body.admission_id,cid)
    default_gst=(await _hospital_settings(cid))["billing"]["default_gst_pct"]
    items=[]; linked_orders=[]; seen_orders=set()
    for raw in body.items:
        item=raw.dict(); order=None; order_coll=None
        if raw.tariff_id:  # price/GST/description from the tariff master
            tariff=await _get("hospital_tariffs","tariff_id",raw.tariff_id,cid)
            if tariff.get("is_active") is False:
                raise HTTPException(409,"Tariff is deactivated in Hospital Settings")
            item.update({"description":tariff["name"],
                         "category":tariff.get("category","service"),
                         "unit_price":tariff["price"],"gst_pct":tariff.get("gst_pct",0)})
        if raw.order_id:
            if raw.order_id in seen_orders:
                raise HTTPException(409,"Same lab/radiology order listed twice on one bill")
            seen_orders.add(raw.order_id)
            colls=([("hospital_lab_orders","lab")] if raw.order_type=="lab"
                   else [("hospital_radiology_orders","radiology")] if raw.order_type=="radiology"
                   else [("hospital_lab_orders","lab"),("hospital_radiology_orders","radiology")])
            for coll,otype in colls:
                order=await db[coll].find_one(
                    {"order_id":raw.order_id,"clinic_id":cid},{"_id":0})
                if order:
                    order_coll=coll; item["order_type"]=otype; break
            if not order:
                raise HTTPException(404,"Lab/radiology order not found")
            if order.get("billed_bill_id"):
                raise HTTPException(409,"Order already billed on another bill (double-billing blocked)")
            linked_orders.append((order_coll,raw.order_id))
            if not item.get("unit_price"):  # 0 = take the order/catalog price
                item["unit_price"]=float(order.get("price") or 0)
            if item.get("gst_pct") is None:
                item["gst_pct"]=order.get("gst_pct",0)
            if item.get("category") in (None,"","service"):
                item["category"]=item["order_type"]
            if not (item.get("description") or "").strip():
                item["description"]=order.get("test_name") or "Investigation"
        if item.get("gst_pct") is None:
            item["gst_pct"]=default_gst
        items.append(item)
    payments=_payment_docs(body.payments,user)
    totals=_standalone_bill_totals(items,body.discount_amount,body.discount_percent,
                                   payments,body.referral_share_pct,body.runner_share_pct)
    # Same approval rule as IPD discounts: a standalone bill must not
    # bypass it with a >threshold discount (or referral/runner share,
    # which is money out the same way). Non-approvers use the
    # discount-request flow; admin/doctor may apply directly.
    if user.get("role") not in ("admin","doctor","super_admin"):
        threshold=float((await _hospital_settings(cid))["billing"]["discount_approval_pct"])
        gross=totals["subtotal"]+totals["gst_total"]
        discount_pct=(100*totals["discount"]/gross) if gross else 0
        share_pct=float(body.referral_share_pct or 0)+float(body.runner_share_pct or 0)
        if discount_pct>threshold or share_pct>threshold:
            raise HTTPException(403,f"Discount/share above {threshold:g}% needs admin/doctor approval — raise a discount request")
    if totals["paid"]>totals["total"]+0.01:
        raise HTTPException(400,"Payments cannot exceed the bill total")
    bill_id=_id("hbill"); billed_at=_now(); claimed=[]
    for coll,order_id in linked_orders:  # atomic claim: no double-billing race
        res=await db[coll].update_one(
            {"order_id":order_id,"clinic_id":cid,
             "$or":[{"billed_bill_id":{"$exists":False}},{"billed_bill_id":None},
                    {"billed_bill_id":""}]},
            {"$set":{"billed_bill_id":bill_id,"billed_at":billed_at}})
        if not res.modified_count:
            for c,o in claimed:
                await db[c].update_one({"order_id":o,"clinic_id":cid},
                                       {"$set":{"billed_bill_id":None,"billed_at":None}})
            raise HTTPException(409,"Order already billed on another bill (double-billing blocked)")
        claimed.append((coll,order_id))
    prefix={"opd":"OPD","lab_radio":"LAB","emergency":"EMG"}[body.bill_type]
    seq=await _next_counter(cid,f"bill_{body.bill_type}")
    doc={"bill_id":bill_id,"clinic_id":cid,"bill_type":body.bill_type,
         "bill_number":f"{prefix}-{seq:06d}",
         "patient_id":body.patient_id,
         "patient_name":(patient or {}).get("name") or body.patient_name,
         "uhid":(patient or {}).get("uhid"),
         "department":body.department,"doctor_name":body.doctor_name,
         "token_id":body.token_id,"triage_id":body.triage_id,
         "admission_id":body.admission_id,
         "referral_type":body.referral_type,"referral_name":body.referral_name,
         "referral_share_pct":body.referral_share_pct,
         "runner_name":body.runner_name,"runner_share_pct":body.runner_share_pct,
         "discount_amount":body.discount_amount,"discount_percent":body.discount_percent,
         "discount_reason":body.discount_reason,
         "items":items,"payments":payments,**totals,
         "finalized":False,"finalized_invoice_id":None,"invoice_number":None,
         "finalized_at":None,"created_by":user.get("user_id"),
         "created_at":_now(),"updated_at":_now()}
    await db.hospital_bills.insert_one(dict(doc))
    await log_audit(user,"hospital.bill_create","hospital_bill",bill_id,
                    {"bill_type":body.bill_type,"bill_number":doc["bill_number"],
                     "total":doc["total"],"status":doc["status"]})
    return doc

@api_router.get("/hospital/billing/bills")
async def list_hospital_bills(bill_type:Optional[str]=Query(None),
                              status:Optional[str]=Query(None),
                              patient_id:Optional[str]=Query(None),
                              user:dict=Depends(require_module("billing"))):
    q={"clinic_id":user["clinic_id"]}
    if bill_type: q["bill_type"]=bill_type
    if status: q["status"]=status
    if patient_id: q["patient_id"]=patient_id
    items=await db.hospital_bills.find(q,{"_id":0}).sort("created_at",-1).to_list(200)
    return {"items":items}

@api_router.get("/hospital/billing/bills/{bill_id}")
async def get_hospital_bill(bill_id:str, user:dict=Depends(require_module("billing"))):
    return await _get("hospital_bills","bill_id",bill_id,user["clinic_id"])

@api_router.post("/hospital/billing/bills/{bill_id}/payments")
async def add_hospital_bill_payments(bill_id:str, body:SplitPaymentsIn,
                                     user:dict=Depends(require_module("billing"))):
    cid=user["clinic_id"]
    if not body.payments: raise HTTPException(400,"At least one payment is required")
    bill=await _get("hospital_bills","bill_id",bill_id,cid)
    incoming=round(sum(p.amount for p in body.payments),2)
    # Collecting a due after finalize is allowed; overpaying never is.
    if incoming>max(0,float(bill.get("balance") or 0))+0.01:
        raise HTTPException(400,"Payment cannot exceed the balance due")
    bill["payments"]=(bill.get("payments") or [])+_payment_docs(body.payments,user)
    _recompute_standalone_bill(bill); bill["updated_at"]=_now()
    await db.hospital_bills.update_one({"bill_id":bill_id,"clinic_id":cid},{"$set":bill})
    if bill.get("finalized_invoice_id"):
        await db.invoices.update_one({"invoice_id":bill["finalized_invoice_id"],"clinic_id":cid},
            {"$set":{"paid_amount":bill["paid"],"balance_due":bill["balance"],"status":bill["status"],
                     "payments":[{"method":p.get("mode","cash"),"amount":p["amount"]} for p in bill.get("payments") or []]}})
    await log_audit(user,"hospital.bill_payment","hospital_bill",bill_id,
                    {"total":incoming,"balance":bill["balance"],"status":bill["status"]})
    return bill

@api_router.post("/hospital/billing/bills/{bill_id}/finalize")
async def finalize_hospital_bill(bill_id:str, user:dict=Depends(require_module("billing"))):
    cid=user["clinic_id"]; bill=await _get("hospital_bills","bill_id",bill_id,cid)
    if bill.get("finalized") or bill.get("finalized_invoice_id"):
        raise HTTPException(409,"Bill already finalized")
    settings=await _hospital_settings(cid); bill_cfg=settings["billing"]
    invoice_number=(f"{bill_cfg['invoice_prefix']}-{bill['bill_type'].upper()}-"
                    f"{await _next_counter(cid,'invoice'):0{int(bill_cfg['invoice_padding'])}d}")
    invoice={"invoice_id":_id("inv"),"invoice_number":invoice_number,
             "hospital_name":settings["profile"].get("name",""),
             "hospital_address":settings["profile"].get("address",""),
             "invoice_footer":bill_cfg.get("invoice_footer",""),
             "invoice_terms":bill_cfg.get("invoice_terms",""),
             "clinic_id":cid,"patient_id":bill.get("patient_id"),
             "patient_name":bill.get("patient_name"),"uhid":bill.get("uhid"),
             "source":f"hospital_{bill['bill_type']}","bill_id":bill_id,
             "bill_type":bill["bill_type"],"bill_number":bill.get("bill_number"),
             "admission_id":bill.get("admission_id"),
             "amount":bill["total"],"subtotal":bill["subtotal"],
             "gst_total":bill["gst_total"],"discount":bill["discount"],
             "gstin":settings["tax"].get("gstin",""),
             "items":[{"description":i["description"],"quantity":i["quantity"],
                       "unit_price":i["unit_price"],"amount":i.get("amount"),
                       "gst_pct":i.get("gst_pct",0)} for i in bill.get("items") or []],
             "payments":[{"method":p.get("mode","cash"),"amount":p["amount"]}
                         for p in bill.get("payments") or []],
             "total":bill["total"],"paid_amount":bill.get("paid",0),"balance_due":max(0,float(bill.get("balance") or 0)),
             "status":bill["status"],"share_token":secrets.token_urlsafe(16),
             "created_at":_now()}
    claimed=await db.hospital_bills.update_one(
        {"bill_id":bill_id,"clinic_id":cid,"finalized":{"$ne":True}},
        {"$set":{"finalized":True,"finalized_invoice_id":invoice["invoice_id"],
                 "invoice_number":invoice_number,"finalized_at":_now(),
                 "updated_at":_now()}})
    if not claimed.modified_count:
        raise HTTPException(409,"Bill already finalized")
    await db.invoices.insert_one(dict(invoice))
    await log_audit(user,"hospital.bill_finalize","hospital_bill",bill_id,
                    {"invoice_id":invoice["invoice_id"],"total":bill["total"]})
    public_invoice={k:v for k,v in invoice.items() if k!="share_token"}
    return {"ok":True,"invoice":public_invoice,
            "bill":await _get("hospital_bills","bill_id",bill_id,cid)}

@api_router.get("/hospital/billing/lab-radio/unbilled")
async def unbilled_lab_radio(patient_id:Optional[str]=Query(None),
                             user:dict=Depends(require_module("billing"))):
    cid=user["clinic_id"]; items=[]
    for coll,otype in (("hospital_lab_orders","lab"),
                       ("hospital_radiology_orders","radiology")):
        q={"clinic_id":cid}
        if patient_id: q["patient_id"]=patient_id
        rows=await db[coll].find(q,{"_id":0}).sort("created_at",-1).to_list(200)
        for o in rows:
            if o.get("billed_bill_id"): continue
            items.append({"order_id":o.get("order_id"),"order_type":otype,
                          "patient_id":o.get("patient_id"),
                          "patient_name":o.get("patient_name"),
                          "test_name":o.get("test_name"),"price":o.get("price",0),
                          "gst_pct":o.get("gst_pct",0),"status":o.get("status"),
                          "department":o.get("department"),"modality":o.get("modality"),
                          "admission_id":o.get("admission_id"),
                          "created_at":o.get("created_at")})
    items.sort(key=lambda x:x.get("created_at") or "",reverse=True)
    return {"items":items[:200]}

@api_router.get("/hospital/billing/dues")
async def billing_dues(user:dict=Depends(require_module("billing"))):
    cid=user["clinic_id"]; items=[]
    bills=await db.hospital_bills.find(
        {"clinic_id":cid,"balance":{"$gt":0}},{"_id":0}).sort("created_at",-1).to_list(500)
    for b in bills:
        items.append({"kind":"bill","bill_id":b["bill_id"],"bill_type":b["bill_type"],
                      "bill_number":b.get("bill_number"),"patient_id":b.get("patient_id"),
                      "patient_name":b.get("patient_name"),"uhid":b.get("uhid"),
                      "total":b.get("total"),"paid":b.get("paid"),
                      "balance":b.get("balance"),"status":b.get("status"),
                      "finalized":bool(b.get("finalized")),
                      "created_at":b.get("created_at")})
    admissions=await db.hospital_admissions.find(
        {"clinic_id":cid},{"_id":0}).sort("admitted_at",-1).to_list(500)
    for a in admissions:
        try: ip=await _bill(cid,a["admission_id"])
        except Exception: continue
        if (ip.get("balance") or 0)>0:
            items.append({"kind":"ip","admission_id":a["admission_id"],"bill_type":"ip",
                          "patient_id":a.get("patient_id"),
                          "patient_name":a.get("patient_name"),"uhid":a.get("uhid"),
                          "total":ip["total"],"paid":ip["paid"],"balance":ip["balance"],
                          "status":a.get("status"),"created_at":a.get("admitted_at")})
    items.sort(key=lambda x:x.get("balance") or 0,reverse=True)
    return {"items":items,
            "total_due":round(sum(i.get("balance") or 0 for i in items),2)}

@api_router.get("/hospital/billing/summary")
async def billing_summary(user:dict=Depends(require_module("billing"))):
    cid=user["clinic_id"]
    bills=await db.hospital_bills.find({"clinic_id":cid},{"_id":0}).to_list(2000)
    by_type={t:{"count":0,"total":0.0,"paid":0.0,"due":0.0}
             for t in ("opd","lab_radio","emergency")}
    for b in bills:
        row=by_type.get(b.get("bill_type"))
        if not row: continue
        row["count"]+=1; row["total"]+=float(b.get("total") or 0)
        row["paid"]+=float(b.get("paid") or 0)
        row["due"]+=max(0,float(b.get("balance") or 0))
    for row in by_type.values():
        for k in ("total","paid","due"): row[k]=round(row[k],2)
    admissions=await db.hospital_admissions.find(
        {"clinic_id":cid},{"_id":0}).sort("admitted_at",-1).to_list(500)
    ip_due=0.0
    for a in admissions:
        try: ip_due+=max(0,(await _bill(cid,a["admission_id"]))["balance"])
        except Exception: pass
    by_type["ip"]={"count":await db.hospital_admissions.count_documents({"clinic_id":cid}),
                   "due":round(ip_due,2)}
    advances=await db.hospital_advance_deposits.find(
        {"clinic_id":cid,"status":"held"},{"_id":0}).to_list(2000)
    return {"by_type":by_type,
            "discount_requests_pending":await db.hospital_discount_requests.count_documents(
                {"clinic_id":cid,"status":"pending"}),
            "advance_deposits_total":round(
                sum(float(d.get("remaining_amount",d.get("amount") or 0)) for d in advances),2)}

@api_router.post("/hospital/billing/discount-requests")
async def create_discount_request(body:DiscountRequestIn,
                                  user:dict=Depends(require_module("billing"))):
    cid=user["clinic_id"]
    if bool(body.bill_id)==bool(body.admission_id):
        raise HTTPException(400,"Give exactly one of bill_id or admission_id")
    if bool(body.amount)==bool(body.percent):
        raise HTTPException(400,"Give discount amount or percent, not both")
    if body.bill_id: await _get("hospital_bills","bill_id",body.bill_id,cid)
    if body.admission_id: await _get("hospital_admissions","admission_id",body.admission_id,cid)
    doc={"request_id":_id("discreq"),"clinic_id":cid,"bill_id":body.bill_id,
         "admission_id":body.admission_id,"amount":body.amount,"percent":body.percent,
         "reason":body.reason,"status":"pending","requested_by":user.get("user_id"),
         "requested_at":_now(),"created_at":_now(),"reviewed_by":None,
         "reviewed_at":None,"note":""}
    await db.hospital_discount_requests.insert_one(dict(doc))
    await log_audit(user,"hospital.discount_request","discount_request",doc["request_id"],
                    {"bill_id":body.bill_id,"admission_id":body.admission_id,
                     "amount":body.amount,"percent":body.percent})
    return doc

@api_router.get("/hospital/billing/discount-requests")
async def list_discount_requests(status:Optional[str]=Query(None),
                                 user:dict=Depends(require_module("billing"))):
    q={"clinic_id":user["clinic_id"]}
    if status: q["status"]=status
    items=await db.hospital_discount_requests.find(q,{"_id":0}).sort("created_at",-1).to_list(200)
    return {"items":items}

@api_router.patch("/hospital/billing/discount-requests/{request_id}")
async def review_discount_request(request_id:str, body:DiscountRequestReviewIn,
                                  user:dict=Depends(require_module("billing"))):
    if user.get("role") not in ("admin","doctor","super_admin"):
        raise HTTPException(403,"Discount approval needs admin/doctor")
    cid=user["clinic_id"]
    req=await _get("hospital_discount_requests","request_id",request_id,cid)
    if req.get("status")!="pending":
        raise HTTPException(409,"Discount request already reviewed")
    applied_bill=None
    if body.status=="approved":
        # Approved by admin/doctor, so the settings threshold is bypassed;
        # finalized bills still cannot change (request stays pending).
        if req.get("bill_id"):
            bill=await _get("hospital_bills","bill_id",req["bill_id"],cid)
            if bill.get("finalized") or bill.get("finalized_invoice_id"):
                raise HTTPException(409,"Bill already finalized; discount cannot change")
            gross=round(float(bill.get("subtotal") or 0)+float(bill.get("gst_total") or 0),2)
            if req.get("amount") and float(req["amount"])>gross:
                raise HTTPException(400,"Discount cannot exceed the bill total")
            new_disc=round(gross*float(req["percent"])/100,2) if req.get("percent") else float(req.get("amount") or 0)
            if gross-new_disc < float(bill.get("paid") or 0)-0.01:
                raise HTTPException(400,"Discount would make total less than already paid; refund first")
            bill["discount_amount"]=req.get("amount")
            bill["discount_percent"]=req.get("percent")
            bill["discount_reason"]=req.get("reason") or bill.get("discount_reason")
            _recompute_standalone_bill(bill); bill["updated_at"]=_now()
            await db.hospital_bills.update_one(
                {"bill_id":bill["bill_id"],"clinic_id":cid},{"$set":bill})
            applied_bill=bill
        else:
            adm=await _get("hospital_admissions","admission_id",req["admission_id"],cid)
            if adm.get("bill_finalized_invoice_id"):
                raise HTTPException(409,"Bill already finalized; discount cannot change")
            ip=await _bill(cid,req["admission_id"])
            if req.get("amount") and float(req["amount"])>ip["subtotal"]+ip["gst_total"]:
                raise HTTPException(400,"Discount cannot exceed the bill total")
            new_disc=round(ip["subtotal"]*float(req["percent"])/100,2) if req.get("percent") else float(req.get("amount") or 0)
            if ip["subtotal"]+ip["gst_total"]-new_disc < ip["paid"]-0.01:
                raise HTTPException(400,"Discount would make total less than already paid; refund first")
            await db.hospital_admissions.update_one(
                {"admission_id":req["admission_id"],"clinic_id":cid},
                {"$set":{"discount_amount":req.get("amount") or 0,
                         "discount_percent":req.get("percent") or 0,
                         "discount_reason":req.get("reason") or "",
                         "discount_approved_by":user.get("user_id")}})
            applied_bill=await _bill(cid,req["admission_id"])
    updates={"status":body.status,"note":body.note or "",
             "reviewed_by":user.get("user_id"),"reviewed_at":_now()}
    await db.hospital_discount_requests.update_one(
        {"request_id":request_id,"clinic_id":cid},{"$set":updates})
    req.update(updates)
    await log_audit(user,"hospital.discount_request_review","discount_request",request_id,
                    {"status":body.status,"bill_id":req.get("bill_id"),
                     "admission_id":req.get("admission_id")})
    return {"ok":True,"request":req,"bill":applied_bill}

@api_router.post("/hospital/billing/advance-deposits")
async def create_advance_deposit(body:AdvanceDepositIn,
                                 user:dict=Depends(require_module("billing"))):
    cid=user["clinic_id"]
    if body.admission_id:  # IP advance = existing IPD deposit flow
        adm=await _get("hospital_admissions","admission_id",body.admission_id,cid)
        if body.patient_id and body.patient_id!=adm.get("patient_id"):
            raise HTTPException(400,"patient_id does not match the admission")
        doc={"deposit_id":_id("dep"),"clinic_id":cid,"admission_id":body.admission_id,
             "patient_id":adm.get("patient_id"),"patient_name":adm.get("patient_name"),
             "uhid":adm.get("uhid"),"amount":body.amount,"mode":body.mode,
             "note":body.note,"created_by":user.get("user_id"),"created_at":_now()}
        await db.hospital_deposits.insert_one(dict(doc))
        await log_audit(user,"hospital.advance_deposit","admission",body.admission_id,
                        {"amount":body.amount,"kind":"ip"})
        return {"kind":"ip","deposit":doc}
    if not body.patient_id:
        raise HTTPException(400,"patient_id or admission_id is required")
    patient=await _patient(cid,body.patient_id)
    doc={"deposit_id":_id("adv"),"clinic_id":cid,"patient_id":body.patient_id,
         "patient_name":patient.get("name"),"uhid":patient.get("uhid"),
         "amount":body.amount,"mode":body.mode,"note":body.note,"status":"held",
         "created_by":user.get("user_id"),"created_at":_now()}
    await db.hospital_advance_deposits.insert_one(dict(doc))
    await log_audit(user,"hospital.advance_deposit","patient",body.patient_id,
                    {"amount":body.amount,"kind":"advance"})
    return {"kind":"advance","deposit":doc}

@api_router.get("/hospital/billing/advance-deposits")
async def list_advance_deposits(patient_id:Optional[str]=Query(None),
                                user:dict=Depends(require_module("billing"))):
    q={"clinic_id":user["clinic_id"]}
    if patient_id: q["patient_id"]=patient_id
    items=await db.hospital_advance_deposits.find(q,{"_id":0}).sort("created_at",-1).to_list(200)
    return {"items":items}

class AdvanceApplyIn(BaseModel):
    bill_id: Optional[str]=None; admission_id: Optional[str]=None
    amount: Optional[float]=Field(None, gt=0)

@api_router.post("/hospital/billing/advance-deposits/{deposit_id}/apply")
async def apply_advance_deposit(deposit_id:str, body:AdvanceApplyIn,
                                user:dict=Depends(require_module("billing"))):
    """Apply held advance to a due bill / IP admission. Partial allowed;
    remainder stays held. Atomic claim prevents double-apply."""
    cid=user["clinic_id"]
    if bool(body.bill_id)==bool(body.admission_id):
        raise HTTPException(400,"Give exactly one of bill_id or admission_id")
    dep=await _get("hospital_advance_deposits","deposit_id",deposit_id,cid)
    if dep.get("status") not in ("held","partially_applied"):
        raise HTTPException(409,"Advance already applied")
    remaining=round(float(dep.get("remaining_amount",dep.get("amount") or 0)),2)
    if remaining<=0: raise HTTPException(409,"No advance balance left")
    if body.bill_id:
        bill=await _get("hospital_bills","bill_id",body.bill_id,cid)
        if bill.get("patient_id") and dep.get("patient_id")!=bill.get("patient_id"):
            raise HTTPException(400,"Advance belongs to another patient")
        due=max(0,float(bill.get("balance") or 0))
    else:
        adm=await _get("hospital_admissions","admission_id",body.admission_id,cid)
        if dep.get("patient_id")!=adm.get("patient_id"):
            raise HTTPException(400,"Advance belongs to another patient")
        due=(await _bill(cid,body.admission_id))["balance"]
    if due<=0: raise HTTPException(409,"No balance due to apply advance to")
    amount=round(min(body.amount or remaining,remaining,due),2)
    if body.amount and body.amount>min(remaining,due)+0.01:
        raise HTTPException(400,"Amount exceeds advance balance or bill due")
    new_remaining=round(remaining-amount,2)
    claimed=await db.hospital_advance_deposits.update_one(
        {"deposit_id":deposit_id,"clinic_id":cid,"status":dep.get("status"),
         "$or":[{"remaining_amount":remaining},{"remaining_amount":{"$exists":False}}]},
        {"$set":{"remaining_amount":new_remaining,
                 "status":"held" if new_remaining>0 else "applied",
                 "applied_to":body.bill_id or body.admission_id,"updated_at":_now()},
         "$push":{"applications":{"amount":amount,"bill_id":body.bill_id,
                                  "admission_id":body.admission_id,"applied_at":_now(),
                                  "applied_by":user.get("user_id")}}})
    if not claimed.modified_count: raise HTTPException(409,"Advance changed; refresh and retry")
    if body.bill_id:
        bill["payments"]=(bill.get("payments") or [])+[{"payment_id":_id("pay"),"mode":"advance",
            "amount":amount,"ref":deposit_id,"created_at":_now(),"created_by":user.get("user_id")}]
        _recompute_standalone_bill(bill); bill["updated_at"]=_now()
        await db.hospital_bills.update_one({"bill_id":body.bill_id,"clinic_id":cid},{"$set":bill})
        if bill.get("finalized_invoice_id"):
            await db.invoices.update_one({"invoice_id":bill["finalized_invoice_id"],"clinic_id":cid},
                {"$set":{"paid_amount":bill["paid"],"balance_due":bill["balance"],"status":bill["status"]}})
        result={"bill":bill}
    else:
        await db.hospital_deposits.insert_one({"deposit_id":_id("dep"),"clinic_id":cid,
            "admission_id":body.admission_id,"patient_id":dep.get("patient_id"),
            "amount":amount,"mode":"advance","note":f"Advance applied ({deposit_id})",
            "created_by":user.get("user_id"),"created_at":_now()})
        result={"bill":await _bill(cid,body.admission_id)}
    await log_audit(user,"hospital.advance_apply","advance_deposit",deposit_id,
                    {"amount":amount,"bill_id":body.bill_id,"admission_id":body.admission_id})
    return {"ok":True,"applied":amount,"remaining":new_remaining,**result}

@api_router.get("/hospital/billing/shares")
async def billing_shares(user:dict=Depends(require_module("billing"))):
    bills=await db.hospital_bills.find(
        {"clinic_id":user["clinic_id"]},{"_id":0}).to_list(2000)
    agg={}
    for b in bills:
        for kind,name_key,amount_key in (
                ("referral","referral_name","referral_share_amount"),
                ("runner","runner_name","runner_share_amount")):
            name=(b.get(name_key) or "").strip(); amount=float(b.get(amount_key) or 0)
            if not name or amount<=0: continue
            row=agg.setdefault((kind,name),{"name":name,"kind":kind,"bills":0,"amount":0.0})
            row["bills"]+=1; row["amount"]=round(row["amount"]+amount,2)
    items=sorted(agg.values(),key=lambda r:r["amount"],reverse=True)
    return {"items":items,"total":round(sum(r["amount"] for r in items),2)}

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
    deposits=await db.hospital_deposits.find({"clinic_id":cid,"created_at":{"$gte":since}},{"_id":0}).to_list(5000)
    payments=await db.hospital_payments.find({"clinic_id":cid,"created_at":{"$gte":since}},{"_id":0}).to_list(5000)
    refunds=await db.hospital_refunds.find({"clinic_id":cid,"created_at":{"$gte":since}},{"_id":0}).to_list(5000)
    # Standalone OPD/lab/emergency bills: embedded payments are collections
    # too (IP deposits/payments above are separate, so no double counting).
    standalone_bills=await db.hospital_bills.find({"clinic_id":cid},{"_id":0,"payments":1,"balance":1}).to_list(5000)
    standalone_payments=recent([pay for b in standalone_bills
                                for pay in (b.get("payments") or [])])
    advance_deposits=await db.hospital_advance_deposits.find(
        {"clinic_id":cid,"created_at":{"$gte":since}},{"_id":0}).to_list(5000)
    by_mode={}; by_day={}
    for r in deposits+payments+standalone_payments+advance_deposits:
        by_mode[r.get("mode","cash")]=by_mode.get(r.get("mode","cash"),0)+r["amount"]
        day=(r.get("created_at") or "")[:10]; by_day[day]=by_day.get(day,0)+r["amount"]
    collections_total=sum(by_mode.values())-sum(r["amount"] for r in refunds)
    items=await db.hospital_bill_items.find({"clinic_id":cid,"created_at":{"$gte":since}},{"_id":0}).to_list(5000)
    dept_revenue={}
    for i in items:
        key=i.get("department") or i.get("category") or "service"
        dept_revenue[key]=dept_revenue.get(key,0)+i["quantity"]*i["unit_price"]
    admissions=await db.hospital_admissions.find({"clinic_id":cid},{"_id":0,"admission_id":1,"consultant":1,"status":1,"admitted_at":1,"discharged_at":1}).to_list(5000)
    doctor_revenue={}
    for a in admissions:
        if a.get("consultant"):
            doctor_revenue[a["consultant"]]=doctor_revenue.get(a["consultant"],0)+1
    beds=await db.hospital_beds.find({"clinic_id":cid},{"_id":0,"status":1}).to_list(1000)
    occupied=sum(b["status"]=="occupied" for b in beds)
    stays=[]
    for a in admissions:
        if a.get("discharged_at") and a.get("admitted_at"):
            try: stays.append(max(0,(datetime.fromisoformat(a["discharged_at"])-datetime.fromisoformat(a["admitted_at"])).total_seconds()/86400))
            except Exception: pass
    lab=await db.hospital_lab_orders.find({"clinic_id":cid,"created_at":{"$gte":since}},{"_id":0}).to_list(5000)
    tats=[]
    for o in lab:
        if o.get("reported_at") and o.get("created_at"):
            try: tats.append((datetime.fromisoformat(o["reported_at"])-datetime.fromisoformat(o["created_at"])).total_seconds()/3600)
            except Exception: pass
    claims_rows=await db.hospital_insurance_claims.find({"clinic_id":cid},{"_id":0,"preauth_amount":1,"settled_amount":1}).to_list(2000)
    payer_mix={"insurance_claims":len(claims_rows),
               "preauth_amount":sum(c.get("preauth_amount") or 0 for c in claims_rows),
               "settled_amount":sum(c.get("settled_amount") or 0 for c in claims_rows),
               "by_mode":by_mode}
    dues=0.0
    for a in admissions:
        if a.get("status")=="admitted":
            dues+=max(0,(await _bill(cid,a["admission_id"]))["balance"])
    dues+=sum(max(0,float(b.get("balance") or 0)) for b in standalone_bills)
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
            {"clinic_id":cid,"date":_local_today(await _hospital_settings(cid))}),
        "emergency_waiting":await db.hospital_emergency.count_documents({"clinic_id":cid,"status":"waiting"}),
    }

# ---- Patient Journey (one UHID, every department) + role home screens ----
# Staff think patient-wise, not module-wise: search one UHID and see the whole
# story (token -> OPD -> lab/radiology -> pharmacy -> IPD -> bill -> discharge)
# as a single timeline, plus a home screen shaped to the signed-in role
# (reception / nurse / doctor / billing, pharmacist & lab too). Read-only and
# tenant-scoped; money details follow the billing module role matrix, so a
# nurse/lab/pharmacist journey never leaks bill amounts.

ROLE_HOME = {"receptionist": "reception", "nurse": "nurse", "doctor": "doctor",
             "admin": "doctor", "super_admin": "doctor", "accountant": "billing",
             "pharmacist": "pharmacy", "lab_tech": "lab"}

async def _can_see_billing(user):
    settings = await _hospital_settings(user["clinic_id"])
    roles = (settings.get("roles") or {}).get("module_roles", {}).get(
        "billing", MODULE_ROLES["billing"])
    return user.get("role") in tuple(roles) + ("admin", "super_admin")

async def _readable_modules(user):
    """Modules this role may READ, per read matrix + stored write grants
    (settings capped). Journey/home gate each data class on this, so e.g.
    lab/accountant/pharmacist no longer receive the full clinical
    journey just because money was hidden (High 7)."""
    settings = await _hospital_settings(user["clinic_id"])
    matrix = (settings.get("roles") or {}).get("module_roles") or {}
    role = normalize_role(user.get("role"))
    out = set()
    for module, read_roles in MODULE_READ_ROLES.items():
        if module == "settings":
            roles = ("admin", "doctor", "super_admin")
        else:
            roles = tuple(read_roles) + tuple(matrix.get(module, MODULE_ROLES[module])) + ("admin", "super_admin")
        if role in roles:
            out.add(module)
    return out

@api_router.get("/hospital/journey/search")
async def journey_search(q: str = Query("", min_length=1),
                         user: dict = Depends(require_hospital)):
    """Find a patient by UHID, name, phone or ABHA for the journey screen."""
    term = re.escape(q.strip())
    if not term:
        return {"items": []}
    rx = {"$regex": term, "$options": "i"}
    items = await db.patients.find(
        {"clinic_id": user["clinic_id"], "deleted_at": {"$exists": False},
         "$or": [{"uhid": rx}, {"name": rx}, {"phone": rx}, {"abha_id": rx}]
                + aadhaar_search_clauses(q)},
        {"_id": 0, "patient_id": 1, "uhid": 1, "name": 1, "age": 1, "gender": 1,
         "phone": 1, "abha_id": 1, "allergies": 1, "created_at": 1,
         "aadhar_number": 1, "aadhar_last4": 1},
    ).sort("created_at", -1).to_list(20)
    readable = await _readable_modules(user)
    for item in items:
        mask_patient_aadhaar(item)
    if not ({"opd", "front_office"} & readable):
        for item in items:
            item.pop("allergies", None); item.pop("abha_id", None)
            item.pop("aadhar_number", None); item.pop("aadhar_last4", None)
    return {"items": items}

@api_router.get("/hospital/patients/{patient_id}/journey")
async def patient_journey(patient_id: str, user: dict = Depends(require_hospital)):
    """One-screen patient journey: current status, open items, bills and a
    unified timeline across OPD, diagnostics, pharmacy, IPD and billing."""
    cid = user["clinic_id"]; patient = await _patient(cid, patient_id)
    can_bill = await _can_see_billing(user)
    readable = await _readable_modules(user)
    can_clinical = bool({"opd", "nursing"} & readable)
    if not ({"opd", "front_office"} & readable):
        for key in ("allergies", "abha_id", "aadhar_number", "aadhar_last4",
                    "aadhar_hash", "aadhar_enc", "address", "email"):
            patient.pop(key, None)

    async def rows(coll, query=None, sort="created_at", limit=200):
        q = {"clinic_id": cid, "patient_id": patient_id}
        q.update(query or {})
        return await db[coll].find(q, {"_id": 0}).sort(sort, -1).to_list(limit)

    tokens = await rows("hospital_tokens") if "front_office" in readable else []
    vitals = await rows("hospital_vitals") if "opd" in readable else []
    consultations = await rows("hospital_consultations") if "opd" in readable else []
    lab = await rows("hospital_lab_orders") if "lab" in readable else []
    radiology = await rows("hospital_radiology_orders") if "radiology" in readable else []
    prescriptions = await rows("prescriptions") if ({"opd", "pharmacy"} & readable) else []
    for rx in prescriptions:
        rx.pop("share_token", None)
    admissions = await rows("hospital_admissions", sort="admitted_at") if "ipd" in readable else []
    if not can_clinical:
        for a in admissions:
            a.pop("diagnosis", None)
    if not can_bill:
        for a in admissions:
            for key in ("discount_amount", "discount_percent", "discount_reason"):
                a.pop(key, None)
    emergency = await rows("hospital_emergency") if "emergency" in readable else []
    invoices = await rows("invoices") if can_bill else []
    for inv in invoices:
        inv.pop("share_token", None)
    adm_ids = [a["admission_id"] for a in admissions]

    async def adm_rows(coll):
        if not adm_ids:
            return []
        return await db[coll].find(
            {"clinic_id": cid, "admission_id": {"$in": adm_ids}}, {"_id": 0}
        ).sort("created_at", -1).to_list(200)

    nursing = await adm_rows("hospital_nursing_notes") if "nursing" in readable else []
    mar = await adm_rows("hospital_mar") if "nursing" in readable else []
    rounds = await adm_rows("hospital_rounds") if "nursing" in readable else []
    ot = await adm_rows("hospital_ot_bookings") if "ot" in readable else []
    discharges = await adm_rows("hospital_discharge_summaries") if can_clinical else []
    transfers = await adm_rows("hospital_transfers") if "ipd" in readable else []

    beds = await db.hospital_beds.find(
        {"clinic_id": cid}, {"_id": 0, "bed_id": 1, "label": 1}).to_list(1000)
    bed_labels = {b["bed_id"]: b.get("label") for b in beds}
    for a in admissions:
        a["bed_label"] = bed_labels.get(a.get("bed_id"))

    bills = []
    standalone_bills = await rows("hospital_bills") if can_bill else []
    if can_bill:
        for a in admissions[:10]:
            try:
                bills.append(await _bill(cid, a["admission_id"]))
            except Exception:
                pass
        for b in standalone_bills:
            b["kind"] = "bill"
            bills.append(b)

    active_admission = next((a for a in admissions if a.get("status") == "admitted"), None)
    today = _local_today(await _hospital_settings(cid))
    todays_token = next((t for t in tokens if t.get("date") == today
                         and t.get("status") in ("waiting", "called", "in_consultation")), None)
    active_er = next((e for e in emergency
                      if e.get("status") in ("waiting", "stabilising")), None)
    if active_admission:
        status = {"state": "admitted", "label": "Admitted (IPD)",
                  "detail": " · ".join(x for x in [
                      f"Bed {active_admission['bed_label']}" if active_admission.get("bed_label") else "",
                      active_admission.get("department") or "",
                      active_admission.get("diagnosis") or ""] if x),
                  "since": active_admission.get("admitted_at")}
    elif active_er:
        status = {"state": "emergency", "label": "In Emergency",
                  "detail": f"{(active_er.get('triage') or '').title()} triage"
                            + (f" · {active_er['complaint']}" if active_er.get("complaint") else ""),
                  "since": active_er.get("created_at")}
    elif todays_token:
        status = {"state": "opd_queue", "label": "In OPD queue today",
                  "detail": f"Token {todays_token.get('token_number')} · "
                            f"{todays_token.get('department') or 'OPD'} · "
                            f"{todays_token.get('status', '').replace('_', ' ')}",
                  "since": todays_token.get("created_at")}
    else:
        status = {"state": "outpatient", "label": "Outpatient (not in hospital now)",
                  "detail": "", "since": None}

    def ev(kind, at, title_, detail="", state=None, tab=None, amount=None):
        e = {"kind": kind, "at": at, "title": title_, "detail": detail,
             "status": state, "tab": tab}
        if amount is not None:
            e["amount"] = amount
        return e

    timeline = []
    for t in tokens:
        timeline.append(ev("token", t.get("created_at"),
                           f"Token {t.get('token_number')} · {t.get('department') or 'OPD'}",
                           t.get("doctor_name") or "", t.get("status"), "front-office"))
    for v in vitals:
        bits = [f"BP {v['bp_systolic']:.0f}/{v['bp_diastolic']:.0f}"
                if v.get("bp_systolic") and v.get("bp_diastolic") else "",
                f"Pulse {v['pulse']:.0f}" if v.get("pulse") else "",
                f"SpO2 {v['spo2']:.0f}%" if v.get("spo2") else "",
                f"Temp {v['temperature_f']}°F" if v.get("temperature_f") else ""]
        timeline.append(ev("vitals", v.get("created_at"), "Vitals recorded",
                           " · ".join(b for b in bits if b), None, "opd"))
    for c in consultations:
        timeline.append(ev("opd", c.get("created_at"),
                           f"OPD consultation · {c.get('department') or 'OPD'}",
                           " · ".join(x for x in [c.get("diagnosis") or "",
                                                   c.get("chief_complaints") or "",
                                                   c.get("doctor_name") or ""] if x),
                           None, "opd"))
    for o in lab:
        timeline.append(ev("lab", o.get("created_at"), f"Lab · {o.get('test_name') or 'Test'}",
                           o.get("result") or "", o.get("status"), "lab"))
    for o in radiology:
        timeline.append(ev("radiology", o.get("created_at"),
                           f"Radiology · {o.get('test_name') or 'Imaging'}",
                           o.get("report") or o.get("result") or "", o.get("status"), "radiology"))
    for rx in prescriptions:
        meds = ", ".join(m.get("name", "") for m in (rx.get("medicines") or []) if m.get("name"))
        timeline.append(ev("pharmacy", rx.get("created_at"), "Prescription (pharmacy)",
                           meds or rx.get("diagnosis") or "", None, "pharmacy"))
    for a in admissions:
        timeline.append(ev("admission", a.get("admitted_at"),
                           f"Admitted · {a.get('department') or 'IPD'}",
                           " · ".join(x for x in [
                               f"Bed {a['bed_label']}" if a.get("bed_label") else "",
                               a.get("diagnosis") or "", a.get("consultant") or ""] if x),
                           a.get("status"), "ipd"))
        if a.get("discharged_at"):
            timeline.append(ev("discharge", a["discharged_at"], "Discharged",
                               a.get("status") or "", a.get("status"), "ipd"))
    for tr in transfers:
        timeline.append(ev("transfer", tr.get("created_at"), "Bed transfer",
                           f"{bed_labels.get(tr.get('from_bed_id')) or '—'} → "
                           f"{bed_labels.get(tr.get('to_bed_id')) or '—'}"
                           + (f" · {tr['reason']}" if tr.get("reason") else ""), None, "ipd"))
    for n in nursing:
        timeline.append(ev("nursing", n.get("created_at"), "Nursing note",
                           n.get("notes") or n.get("note") or "", None, "nursing"))
    for m in mar:
        timeline.append(ev("mar", m.get("given_at") or m.get("scheduled_at") or m.get("created_at"),
                           f"Medicine · {m.get('medicine') or ''}",
                           " ".join(x for x in [m.get("dose") or "", m.get("route") or ""] if x),
                           m.get("status"), "nursing"))
    for r in rounds:
        timeline.append(ev("round", r.get("created_at"), "Doctor round",
                           " · ".join(x for x in [r.get("notes") or "", r.get("plan") or "",
                                                   r.get("doctor_name") or ""] if x),
                           None, "nursing"))
    for e in emergency:
        timeline.append(ev("emergency", e.get("created_at"),
                           f"Emergency · {(e.get('triage') or '').title()} triage",
                           e.get("complaint") or "", e.get("status"), "emergency"))
    for o in ot:
        timeline.append(ev("ot", o.get("scheduled_at") or o.get("created_at"),
                           f"OT · {o.get('procedure') or 'Surgery'}",
                           " · ".join(x for x in [o.get("surgeon") or "",
                                                   o.get("ot_room") or ""] if x),
                           o.get("status"), "ot"))
    for d in discharges:
        timeline.append(ev("discharge_summary", d.get("discharged_at") or d.get("created_at"),
                           "Discharge summary", d.get("summary") or "", None, "ipd"))
    if can_bill:
        for inv in invoices:
            timeline.append(ev("invoice", inv.get("created_at"),
                               f"Invoice {inv.get('invoice_number') or ''}".strip(),
                               inv.get("source") or "", inv.get("status"), "billing",
                               amount=inv.get("amount")))
        for b in bills:
            for dep in b.get("deposits") or []:
                timeline.append(ev("deposit", dep.get("created_at"), "Deposit received",
                                   dep.get("mode") or "", None, "billing",
                                   amount=dep.get("amount")))
            for p in b.get("payments") or []:
                timeline.append(ev("payment", p.get("created_at"), "Payment received",
                                   p.get("mode") or "", None, "billing",
                                   amount=p.get("amount")))
            for r in b.get("refunds") or []:
                timeline.append(ev("refund", r.get("created_at"), "Refund",
                                   r.get("mode") or r.get("reason") or "", None, "billing",
                                   amount=-(r.get("amount") or 0)))
        for b in standalone_bills:
            # Finalized bills already appear above as their invoice.
            if not b.get("finalized_invoice_id"):
                timeline.append(ev("invoice", b.get("created_at"),
                                   f"{(b.get('bill_type') or '').replace('_', '/').upper()} bill {b.get('bill_number') or ''}".strip(),
                                   b.get("department") or b.get("doctor_name") or "",
                                   b.get("status"), "billing", amount=b.get("total")))
            for pay in b.get("payments") or []:
                timeline.append(ev("payment", pay.get("created_at"), "Payment received",
                                   pay.get("mode") or "", None, "billing",
                                   amount=pay.get("amount")))
    timeline = [e for e in timeline if e["at"]]
    timeline.sort(key=lambda e: e["at"], reverse=True)

    open_items = {
        "lab_pending": [o for o in lab if o.get("status") in
                        ("ordered", "sample_collected", "processing")],
        "radiology_pending": [o for o in radiology if o.get("status") in
                              ("ordered", "scheduled", "done")],
        "mar_scheduled": [m for m in mar if m.get("status") == "scheduled"],
        "active_admission": active_admission,
        "todays_token": todays_token,
        "balance_due": round(sum(max(0, b.get("balance") or 0) for b in bills), 2)
                       if can_bill else None,
    }
    return {"patient": reveal_patient_aadhaar(dict(patient), user), "status": status, "can_see_billing": can_bill,
            "open_items": open_items, "bills": bills,
            "standalone_bills": standalone_bills, "invoices": invoices,
            "timeline": timeline[:200],
            "counts": {"tokens": len(tokens), "consultations": len(consultations),
                       "lab": len(lab), "radiology": len(radiology),
                       "prescriptions": len(prescriptions),
                       "admissions": len(admissions), "invoices": len(invoices),
                       "standalone_bills": len(standalone_bills)}}

@api_router.get("/hospital/home")
async def hospital_home(user: dict = Depends(require_hospital)):
    """Role home screen data: the queue each role starts their shift with."""
    cid = user["clinic_id"]; role = user.get("role")
    readable = await _readable_modules(user)
    settings = await _hospital_settings(cid)
    today = _local_today(settings)
    try:
        from zoneinfo import ZoneInfo
        tz = ZoneInfo((settings.get("timings") or {}).get("timezone") or "Asia/Kolkata")
        day_start = datetime.now(tz).replace(hour=0, minute=0, second=0,
                                             microsecond=0).astimezone(timezone.utc).isoformat()
    except Exception:
        day_start = today + "T00:00:00+00:00"

    async def items(coll, q, sort="created_at", direction=1, limit=50):
        return await db[coll].find(q, {"_id": 0}).sort(sort, direction).to_list(limit)

    tokens = await items("hospital_tokens", {"clinic_id": cid, "date": today},
                         "token_number", 1, 200) if "front_office" in readable else []
    now = datetime.now(timezone.utc)
    for t in tokens:
        try:
            t["wait_minutes"] = max(0, int((now - datetime.fromisoformat(
                t["created_at"])).total_seconds() // 60))
        except Exception:
            t["wait_minutes"] = None
    emergency = await items("hospital_emergency",
                            {"clinic_id": cid, "status": {"$in": ["waiting", "stabilising"]}},
                            "created_at", 1, 50) if "emergency" in readable else []
    admissions = await items("hospital_admissions",
                             {"clinic_id": cid, "status": "admitted"}, "admitted_at", 1, 200) if "ipd" in readable else []
    if not ({"opd", "nursing"} & readable):
        for a in admissions:
            a.pop("diagnosis", None)
    beds = await items("hospital_beds", {"clinic_id": cid}, "label", 1, 1000)
    bed_labels = {b["bed_id"]: b.get("label") for b in beds}
    for a in admissions:
        a["bed_label"] = bed_labels.get(a.get("bed_id"))
    bed_summary = {}
    for b in beds:
        if b.get("is_active") is False:
            continue
        bed_summary[b.get("status") or "unknown"] = bed_summary.get(b.get("status") or "unknown", 0) + 1

    lab_pending = await items("hospital_lab_orders",
                              {"clinic_id": cid, "status": {"$in":
                               ["ordered", "sample_collected", "processing"]}},
                              "created_at", 1, 50) if "lab" in readable else []
    lab_reported = await items("hospital_lab_orders",
                               {"clinic_id": cid, "status": {"$in": ["completed", "critical"]},
                                "created_at": {"$gte": day_start}}, "created_at", -1, 20) if "lab" in readable else []
    rad_pending = await items("hospital_radiology_orders",
                              {"clinic_id": cid, "status": {"$in":
                               ["ordered", "scheduled", "done"]}}, "created_at", 1, 50) if "radiology" in readable else []
    mar_due = await items("hospital_mar", {"clinic_id": cid, "status": "scheduled"},
                          "scheduled_at", 1, 50) if "nursing" in readable else []
    handovers = await items("hospital_handovers", {"clinic_id": cid}, "created_at", -1, 5) if "nursing" in readable else []
    ot_today = [o for o in (await items("hospital_ot_bookings",
                                       {"clinic_id": cid, "status": {"$in":
                                        ["scheduled", "in_progress"]}}, "scheduled_at", 1, 50) if "ot" in readable else [])
                if (o.get("scheduled_at") or "")[:10] <= today]
    rx_recent = await items("prescriptions",
                            {"clinic_id": cid, "created_at": {"$gte": day_start}},
                            "created_at", -1, 50) if ({"opd", "pharmacy"} & readable) else []
    for rx in rx_recent:
        rx.pop("share_token", None)

    can_bill = await _can_see_billing(user)
    dues, collections_today, claims_open = [], None, []
    if can_bill:
        for a in admissions:
            try:
                bill = await _bill(cid, a["admission_id"])
            except Exception:
                continue
            if (bill.get("balance") or 0) > 0:
                dues.append({"admission_id": a["admission_id"],
                             "patient_id": a.get("patient_id"),
                             "patient_name": a.get("patient_name"), "uhid": a.get("uhid"),
                             "bed_label": a.get("bed_label"), "total": bill["total"],
                             "paid": bill["paid"], "balance": bill["balance"],
                             "days": bill["days"]})
        dues.sort(key=lambda d: d["balance"], reverse=True)
        deposits = await items("hospital_deposits",
                               {"clinic_id": cid, "created_at": {"$gte": day_start}},
                               "created_at", -1, 500)
        payments = await items("hospital_payments",
                               {"clinic_id": cid, "created_at": {"$gte": day_start}},
                               "created_at", -1, 500)
        refunds = await items("hospital_refunds",
                              {"clinic_id": cid, "created_at": {"$gte": day_start}},
                              "created_at", -1, 500)
        by_mode = {}
        for r in deposits + payments:
            by_mode[r.get("mode") or "cash"] = by_mode.get(r.get("mode") or "cash", 0) + (r.get("amount") or 0)
        collections_today = {
            "total": round(sum(by_mode.values()) - sum(r.get("amount") or 0 for r in refunds), 2),
            "by_mode": by_mode, "receipts": len(deposits) + len(payments)}
        claims_open = await items("hospital_insurance_claims",
                                  {"clinic_id": cid, "status": {"$in":
                                   ["preauth_requested", "query", "submitted"]}},
                                  "created_at", 1, 50)

    return {"role": role, "home": ROLE_HOME.get(role, "doctor"), "date": today,
            "can_see_billing": can_bill,
            "tokens": tokens, "emergency": emergency, "admissions": admissions,
            "bed_summary": bed_summary, "beds_total": sum(bed_summary.values()),
            "lab_pending": lab_pending, "lab_reported_today": lab_reported,
            "radiology_pending": rad_pending, "mar_due": mar_due,
            "handovers": handovers, "ot_today": ot_today,
            "prescriptions_today": rx_recent,
            "dues": dues[:20], "dues_total": round(sum(d["balance"] for d in dues), 2),
            "collections_today": collections_today, "claims_open": claims_open,
            "counts": {
                "tokens_waiting": sum(t.get("status") == "waiting" for t in tokens),
                "tokens_in_consultation": sum(t.get("status") == "in_consultation" for t in tokens),
                "tokens_completed": sum(t.get("status") == "completed" for t in tokens),
                "emergency_waiting": len(emergency),
                "emergency_red": sum(e.get("triage") == "red" for e in emergency),
                "admitted": len(admissions),
                "beds_available": bed_summary.get("available", 0),
                "lab_pending": len(lab_pending), "radiology_pending": len(rad_pending),
                "mar_due": len(mar_due), "prescriptions_today": len(rx_recent)}}
