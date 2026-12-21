"""
Document Templates module — clinic-uploaded DOCX templates with Jinja-style placeholders.

Supports any doc_type as a string (prescription, invoice, receipt, certificate, referral, …).
One template per (clinic_id, doc_type) can be marked as default → automatically used by the
built-in PDF/DOCX endpoints (e.g. /api/prescriptions/{id}/pdf) when set.

Storage: original .docx is stored in object storage (same backend used for clinic logos);
metadata + placeholder list live in MongoDB collection `document_templates`.
"""
from core import *
from fastapi import HTTPException, Depends, UploadFile, File, Form, Query
from fastapi.responses import StreamingResponse, Response as FastResponse
import os, uuid, io, re, subprocess, asyncio, tempfile, zipfile, shutil, base64
from datetime import datetime, timezone
from typing import Optional, List, Dict, Any
from pydantic import BaseModel
import xml.etree.ElementTree as ET

# --- docxtpl import is heavy — keep lazy if possible, but module import is fine here.
from docxtpl import DocxTemplate
from jinja2 import Environment
from jinja2.sandbox import SandboxedEnvironment

# Known doc types we surface as suggestions in the UI; system accepts any non-empty string.
KNOWN_DOC_TYPES = [
    {"key": "prescription", "label": "Prescription"},
    {"key": "invoice",      "label": "Invoice / Receipt"},
    {"key": "receipt",      "label": "Payment Receipt"},
    {"key": "certificate",  "label": "Medical Certificate"},
    {"key": "referral",     "label": "Referral Letter"},
    {"key": "other",        "label": "Other"},
]

# Doc types whose built-in PDF endpoints will be overridden when a custom default exists.
OVERRIDABLE_DOC_TYPES = {"prescription", "invoice", "receipt"}

WORD_NS = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
JINJA_VAR_RE = re.compile(r"{{\s*([^}]+?)\s*}}")
JINJA_BLOCK_RE = re.compile(r"{%\s*([^%]+?)\s*%}")
SOFFICE_BIN = os.environ.get("SOFFICE_BIN", "soffice")
MAX_TEMPLATE_BYTES = 5 * 1024 * 1024  # 5 MB compressed upload cap
# Zip-bomb / parser-DoS limits for the DOCX archive itself (High 14).
MAX_DOCX_ENTRIES = 500
MAX_DOCX_UNCOMPRESSED_BYTES = 25 * 1024 * 1024
MAX_DOCX_MEMBER_BYTES = 15 * 1024 * 1024
MAX_DOCX_XML_BYTES = 5 * 1024 * 1024
MAX_DOCX_COMPRESSION_RATIO = 100  # per large member + whole archive


# ----------------------- Helpers -----------------------
def _slug_doc_type(s: str) -> str:
    s = (s or "").strip().lower()
    s = re.sub(r"[^a-z0-9_-]+", "-", s)
    s = re.sub(r"-+", "-", s).strip("-")
    return s[:32] or "other"


def _scan_xml_for_jinja(xml_bytes: bytes, placeholders: set, blocks: set):
    """Walk <w:t> nodes in a DOCX XML part and harvest Jinja tokens.
    Tokens may be split across runs — concatenate text nodes within a paragraph as a heuristic."""
    try:
        root = ET.fromstring(xml_bytes)
    except ET.ParseError:
        return
    # Concatenate per paragraph to catch tokens split across runs.
    for p in root.iter(WORD_NS + "p"):
        chunks = []
        for t in p.iter(WORD_NS + "t"):
            if t.text:
                chunks.append(t.text)
        joined = "".join(chunks)
        for m in JINJA_VAR_RE.finditer(joined):
            placeholders.add(m.group(1).strip())
        for m in JINJA_BLOCK_RE.finditer(joined):
            blocks.add(m.group(1).strip())


def _read_zip_member_capped(zf: zipfile.ZipFile, info: zipfile.ZipInfo, cap: int) -> bytes:
    """Read one member streaming, aborting past cap (never trust header sizes)."""
    chunks, total = [], 0
    with zf.open(info) as fh:
        while True:
            chunk = fh.read(64 * 1024)
            if not chunk:
                break
            total += len(chunk)
            if total > cap:
                raise HTTPException(status_code=413, detail="Template document part too large")
            chunks.append(chunk)
    return b"".join(chunks)


def _validate_docx_archive(data: bytes) -> None:
    """Reject zip bombs, macros/OLE/ActiveX and external relationships.

    External hyperlink rels are the one legitimate external reference in a
    clinic template; every other external rel (attached template, external
    image/OLE/sub-document, ...) can make LibreOffice fetch a URL or local
    file (SSRF / file disclosure), so it is rejected. Run on upload AND
    before every render/convert, so templates stored before this check
    cannot reach docxtpl/LibreOffice either."""
    try:
        zf = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile:
        raise HTTPException(status_code=400, detail="Uploaded file is not a valid .docx archive")
    with zf:
        infos = zf.infolist()
        if len(infos) > MAX_DOCX_ENTRIES:
            raise HTTPException(status_code=413, detail="Template has too many parts")
        names = [i.filename for i in infos]
        if "[Content_Types].xml" not in names or "word/document.xml" not in names:
            raise HTTPException(status_code=400, detail="Uploaded file is not a valid .docx archive")
        total_uncompressed = 0
        for info in infos:
            name = info.filename
            lowered = name.lower()
            if name.startswith(("/", "\\")) or ".." in name.split("/"):
                raise HTTPException(status_code=400, detail="Template contains an unsafe path")
            if info.flag_bits & 0x1:
                raise HTTPException(status_code=400, detail="Encrypted templates are not supported")
            if (lowered.endswith("vbaproject.bin") or "/embeddings/" in lowered
                    or "/activex/" in lowered or lowered.startswith("word/vba")):
                raise HTTPException(status_code=400, detail="Templates with macros or embedded objects are not supported")
            if info.file_size > MAX_DOCX_MEMBER_BYTES:
                raise HTTPException(status_code=413, detail="Template part too large")
            total_uncompressed += info.file_size
            if total_uncompressed > MAX_DOCX_UNCOMPRESSED_BYTES:
                raise HTTPException(status_code=413, detail="Template expands to too large a document")
            if info.file_size > 1024 * 1024 and \
                    info.file_size / max(info.compress_size, 1) > MAX_DOCX_COMPRESSION_RATIO:
                raise HTTPException(status_code=413, detail="Template compression ratio too high")
        if len(data) and total_uncompressed / max(len(data), 1) > MAX_DOCX_COMPRESSION_RATIO \
                and total_uncompressed > 1024 * 1024:
            raise HTTPException(status_code=413, detail="Template compression ratio too high")
        for info in infos:
            lowered = info.filename.lower()
            if lowered == "[content_types].xml":
                ct = _read_zip_member_capped(zf, info, MAX_DOCX_XML_BYTES).lower()
                if b"macroenabled" in ct or b"vbaproject" in ct:
                    raise HTTPException(status_code=400, detail="Macro-enabled templates are not supported")
            elif lowered.endswith(".rels"):
                raw = _read_zip_member_capped(zf, info, MAX_DOCX_XML_BYTES)
                try:
                    root = ET.fromstring(raw)
                except ET.ParseError:
                    raise HTTPException(status_code=400, detail="Template has invalid relationships")
                for rel in root.iter():
                    if not rel.tag.endswith("}Relationship"):
                        continue
                    target = rel.get("Target") or ""
                    if target.lower().startswith(("file:", "\\")):
                        raise HTTPException(status_code=400, detail="Template references a local file")
                    if (rel.get("TargetMode") or "").lower() == "external" and \
                            not (rel.get("Type") or "").endswith("/hyperlink"):
                        raise HTTPException(status_code=400, detail="Template references external content")


def extract_placeholders_from_docx_bytes(data: bytes) -> Dict[str, List[str]]:
    """Return {placeholders: [...], blocks: [...]} found in document.xml + headers/footers."""
    _validate_docx_archive(data)
    placeholders: set = set()
    blocks: set = set()
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            for info in zf.infolist():
                name = info.filename
                # main body, headers, footers
                if name == "word/document.xml" or re.match(r"word/(header|footer)\d*\.xml$", name):
                    _scan_xml_for_jinja(
                        _read_zip_member_capped(zf, info, MAX_DOCX_XML_BYTES),
                        placeholders, blocks)
    except zipfile.BadZipFile:
        raise HTTPException(status_code=400, detail="Uploaded file is not a valid .docx archive")
    return {
        "placeholders": sorted(placeholders),
        "blocks": sorted(blocks),
    }


def _new_sandboxed_env() -> Environment:
    """Sandbox the Jinja env to harden against template-injection from uploaded templates."""
    env = SandboxedEnvironment(autoescape=False)  # docxtpl handles XML escaping internally
    return env


def _render_docx_bytes(template_bytes: bytes, context: Dict[str, Any]) -> bytes:
    """Render a docxtpl template (provided as bytes) against the given context and return DOCX bytes."""
    _validate_docx_archive(template_bytes)
    with tempfile.NamedTemporaryFile(suffix=".docx", delete=False) as tmp_in:
        tmp_in.write(template_bytes)
        tmp_in_path = tmp_in.name
    try:
        doc = DocxTemplate(tmp_in_path)
        try:
            doc.render(context, jinja_env=_new_sandboxed_env())
        except Exception as e:
            raise HTTPException(status_code=400, detail=f"Template render failed: {e}")
        out = io.BytesIO()
        doc.save(out)
        out.seek(0)
        return out.read()
    finally:
        try:
            os.unlink(tmp_in_path)
        except OSError:
            pass


def _convert_docx_to_pdf(docx_bytes: bytes, timeout_s: int = 60) -> bytes:
    """Convert DOCX -> PDF using headless LibreOffice. Returns PDF bytes.
    Raises 503 if LibreOffice is not installed (callers may catch and fall back to DOCX)."""
    _validate_docx_archive(docx_bytes)
    if not shutil.which(SOFFICE_BIN):
        raise HTTPException(
            status_code=503,
            detail="PDF conversion temporarily unavailable (LibreOffice is being installed in the background — try again in ~1 minute, or download the DOCX in the meantime)",
        )
    workdir = tempfile.mkdtemp(prefix="docx2pdf_")
    docx_path = os.path.join(workdir, "doc.docx")
    try:
        with open(docx_path, "wb") as f:
            f.write(docx_bytes)
        # -env:UserInstallation isolates the per-process LO profile (avoids "another LO is running" errors)
        user_install = f"-env:UserInstallation=file://{workdir}/lo_profile"
        cmd = [
            SOFFICE_BIN,
            "--headless", "--norestore", "--nologo",
            user_install,
            "--convert-to", "pdf",
            "--outdir", workdir,
            docx_path,
        ]
        try:
            # Minimal env: no app secrets/config leak into the parser process.
            proc = subprocess.run(cmd, capture_output=True, timeout=timeout_s,
                                  env={"PATH": os.environ.get("PATH", "/usr/bin:/bin"),
                                       "HOME": workdir, "TMPDIR": workdir})
        except subprocess.TimeoutExpired:
            raise HTTPException(status_code=504, detail="PDF conversion timed out")
        if proc.returncode != 0:
            raise HTTPException(status_code=500, detail=f"PDF conversion failed: {proc.stderr.decode('utf-8', 'ignore')[:300]}")
        pdf_path = os.path.join(workdir, "doc.pdf")
        if not os.path.exists(pdf_path):
            raise HTTPException(status_code=500, detail="PDF conversion produced no output")
        with open(pdf_path, "rb") as f:
            return f.read()
    finally:
        shutil.rmtree(workdir, ignore_errors=True)


# ----------------------- Context builders -----------------------
def _clinic_ctx(clinic: dict) -> Dict[str, Any]:
    if not clinic:
        return {}
    return {
        "name": clinic.get("name", ""),
        "address": clinic.get("address", ""),
        "phone": clinic.get("phone", ""),
        "gstin": clinic.get("gstin", ""),
        "license_number": clinic.get("license_number", ""),
        "tagline": clinic.get("tagline", ""),
        "primary_color": clinic.get("primary_color", "#2563EB"),
        "secondary_color": clinic.get("secondary_color", ""),
        "letterhead_header_text": clinic.get("letterhead_header_text", ""),
        "letterhead_footer_text": clinic.get("letterhead_footer_text", ""),
        "document_page_size": clinic.get("document_page_size", "A4"),
        "upi_vpa": clinic.get("upi_vpa", ""),
    }


def _patient_ctx(patient: dict) -> Dict[str, Any]:
    if not patient:
        return {}
    return {
        "name": patient.get("name", ""),
        "age": patient.get("age", ""),
        "gender": patient.get("gender", ""),
        "phone": patient.get("phone", ""),
        "email": patient.get("email", ""),
        "address": patient.get("address", ""),
        "aadhar_number": patient.get("aadhar_number", ""),
    }


def _doctor_ctx(doctor: dict) -> Dict[str, Any]:
    if not doctor:
        return {}
    return {
        "name": doctor.get("name", ""),
        "email": doctor.get("email", ""),
        "qualification": doctor.get("qualification", ""),
        "specialization": doctor.get("specialization", ""),
        "signature": doctor.get("signature", ""),  # placeholder; not yet supported
    }


async def build_prescription_context(prescription_id: str, clinic_id: str) -> Dict[str, Any]:
    presc = await db.prescriptions.find_one({"prescription_id": prescription_id, "clinic_id": clinic_id}, {"_id": 0})
    if not presc:
        raise HTTPException(status_code=404, detail="Prescription not found")
    patient = await db.patients.find_one({"patient_id": presc.get("patient_id"), "clinic_id": clinic_id}, {"_id": 0}) or {}
    clinic = await db.clinics.find_one({"clinic_id": clinic_id}, {"_id": 0}) or {}
    doctor = None
    if presc.get("doctor_id"):
        doctor = await db.users.find_one({"user_id": presc["doctor_id"]}, {"_id": 0, "password_hash": 0})
    medicines = presc.get("medicines") or []
    # Provide a pretty `medicines_text` for templates that want a plain block
    lines = []
    for m in medicines:
        bits = [m.get("name", "")]
        for k in ("dosage", "frequency", "duration"):
            v = m.get(k)
            if v: bits.append(str(v))
        if m.get("instructions"): bits.append(f"({m['instructions']})")
        lines.append(" · ".join(b for b in bits if b))
    return {
        "clinic": _clinic_ctx(clinic),
        "patient": _patient_ctx(patient),
        "doctor": _doctor_ctx(doctor or {}),
        "appointment": {
            "date": (presc.get("date") or presc.get("created_at") or "")[:10],
        },
        "diagnosis": presc.get("diagnosis", ""),
        "notes": presc.get("notes", ""),
        "follow_up_date": (presc.get("follow_up_date") or "")[:10],
        "prescription": {
            "id": presc.get("prescription_id", ""),
            "date": (presc.get("date") or presc.get("created_at") or "")[:10],
            "diagnosis": presc.get("diagnosis", ""),
            "notes": presc.get("notes", ""),
            "medicines": medicines,
            "medicines_text": "\n".join(lines),
        },
        "today": datetime.now(timezone.utc).strftime("%Y-%m-%d"),
    }


async def build_invoice_context(invoice_id: str, clinic_id: str) -> Dict[str, Any]:
    inv = await db.invoices.find_one({"invoice_id": invoice_id, "clinic_id": clinic_id}, {"_id": 0})
    if not inv:
        raise HTTPException(status_code=404, detail="Invoice not found")
    patient = await db.patients.find_one({"patient_id": inv.get("patient_id"), "clinic_id": clinic_id}, {"_id": 0}) or {"name": inv.get("patient_name", ""), "phone": ""}
    clinic = await db.clinics.find_one({"clinic_id": clinic_id}, {"_id": 0}) or {}
    visit = None
    if inv.get("visit_id"):
        visit = await db.visits.find_one({"visit_id": inv["visit_id"]}, {"_id": 0})
    items = inv.get("items") or [{
        "description": inv.get("reason") or "Consultation",
        "amount": inv.get("amount", 0),
    }]
    amount = inv.get("amount", 0)
    return {
        "clinic": _clinic_ctx(clinic),
        "patient": _patient_ctx(patient),
        "invoice": {
            "id": inv.get("invoice_id", ""),
            "number": (inv.get("invoice_id", "") or "")[-12:].upper(),
            "date": (inv.get("created_at") or "")[:10],
            "status": inv.get("status", "unpaid"),
            "payment_method": (inv.get("payment_method") or "").upper(),
            "amount": amount,
            "amount_inr": f"₹{amount:,.0f}",
            "total": amount,
            "items": items,
        },
        "visit": visit or {},
        "today": datetime.now(timezone.utc).strftime("%Y-%m-%d"),
    }


def _sample_context_for(doc_type: str) -> Dict[str, Any]:
    """Sample data for the Preview button — purely fictional."""
    clinic = {
        "name": "Sample Clinic",
        "address": "12 Marine Drive, Mumbai 400001",
        "phone": "+91 98765 43210",
        "gstin": "27AABCU9603R1ZX",
        "license_number": "MH-DOC-12345",
        "tagline": "Quality care, close to home.",
        "primary_color": "#2563EB",
        "upi_vpa": "sampleclinic@upi",
    }
    patient = {
        "name": "Asha Patel",
        "age": 34,
        "gender": "female",
        "phone": "+91 91234 56789",
        "email": "asha@example.com",
        "address": "Andheri East, Mumbai 400069",
        "aadhar_number": "1234-5678-9012",
    }
    doctor = {
        "name": "Dr. Anjali Mehta",
        "email": "doctor@sampleclinic.com",
        "qualification": "MBBS, MD (Medicine)",
        "specialization": "General Physician",
    }
    medicines = [
        {"name": "Amoxicillin 500mg", "dosage": "1 tab", "frequency": "TID", "duration": "5 days", "instructions": "After food"},
        {"name": "Paracetamol 650mg", "dosage": "1 tab", "frequency": "SOS",  "duration": "as needed", "instructions": "If fever > 100°F"},
        {"name": "Vit C 500mg",       "dosage": "1 tab", "frequency": "OD",  "duration": "10 days",    "instructions": ""},
    ]
    base = {
        "clinic": clinic,
        "patient": patient,
        "doctor": doctor,
        "today": datetime.now(timezone.utc).strftime("%Y-%m-%d"),
    }
    if doc_type in ("invoice", "receipt"):
        base["invoice"] = {
            "id": "inv_sample123456",
            "number": "SAMPLE1234",
            "date": base["today"],
            "status": "paid",
            "payment_method": "UPI",
            "amount": 600,
            "amount_inr": "₹600",
            "total": 600,
            "items": [
                {"description": "Consultation", "amount": 500},
                {"description": "Dressing",     "amount": 100},
            ],
        }
    if doc_type == "prescription":
        base["appointment"] = {"date": base["today"]}
        base["diagnosis"] = "Acute pharyngitis"
        base["notes"] = "Plenty of fluids, rest 2 days. Return if no improvement in 5 days."
        base["follow_up_date"] = base["today"]
        lines = [
            f"{m['name']} · {m['dosage']} · {m['frequency']} · {m['duration']}"
            + (f" ({m['instructions']})" if m.get('instructions') else '')
            for m in medicines
        ]
        base["prescription"] = {
            "id": "rx_sample123456",
            "date": base["today"],
            "diagnosis": base["diagnosis"],
            "notes": base["notes"],
            "medicines": medicines,
            "medicines_text": "\n".join(lines),
        }
    if doc_type == "certificate":
        base["certificate"] = {
            "purpose": "Fitness to attend work",
            "from_date": base["today"],
            "to_date": base["today"],
            "remarks": "Patient is medically fit.",
        }
    return base


# ----------------------- Storage helpers -----------------------
def _template_storage_path(clinic_id: str, file_id: str) -> str:
    return f"{APP_NAME}/templates/{clinic_id}/{file_id}.docx"


async def _load_template_bytes(tpl: dict) -> bytes:
    storage_path = tpl.get("storage_path")
    if not storage_path:
        raise HTTPException(status_code=404, detail="Template file missing")
    data, _ct = get_object(storage_path)
    return data


async def get_default_template_for(clinic_id: str, doc_type: str) -> Optional[dict]:
    """Used by other modules (billing) to decide whether to use a custom template."""
    return await db.document_templates.find_one(
        {"clinic_id": clinic_id, "doc_type": doc_type, "is_default": True, "is_deleted": {"$ne": True}},
        {"_id": 0},
    )


# Expose for billing module to import directly.
__module_renderers__ = {
    "render_docx": _render_docx_bytes,
    "render_pdf_from_docx": _convert_docx_to_pdf,
    "load_template_bytes": _load_template_bytes,
    "get_default_template_for": get_default_template_for,
    "build_prescription_context": build_prescription_context,
    "build_invoice_context": build_invoice_context,
}


# ----------------------- API: types -----------------------
@api_router.get("/templates/types")
async def list_template_types(user: dict = Depends(get_current_user)):
    if user["clinic_id"] == "super":
        raise HTTPException(status_code=400, detail="Super admin has no clinic")
    # Include any custom doc_types already in use by this clinic.
    used = await db.document_templates.distinct("doc_type", {"clinic_id": user["clinic_id"], "is_deleted": {"$ne": True}})
    known_keys = {t["key"] for t in KNOWN_DOC_TYPES}
    extras = [{"key": k, "label": k.replace("-", " ").replace("_", " ").title()} for k in used if k not in known_keys]
    return {"types": KNOWN_DOC_TYPES + extras, "overridable": sorted(list(OVERRIDABLE_DOC_TYPES))}


# ----------------------- API: list -----------------------
@api_router.get("/templates")
async def list_templates(
    doc_type: Optional[str] = Query(None),
    user: dict = Depends(get_current_user),
):
    if user["clinic_id"] == "super":
        raise HTTPException(status_code=400, detail="Super admin has no clinic")
    query: Dict[str, Any] = {"clinic_id": user["clinic_id"], "is_deleted": {"$ne": True}}
    if doc_type:
        query["doc_type"] = _slug_doc_type(doc_type)
    items = await db.document_templates.find(query, {"_id": 0}).sort("created_at", -1).to_list(200)
    return {"items": items, "count": len(items)}


# ----------------------- API: upload -----------------------
@api_router.post("/templates")
async def upload_template(
    file: UploadFile = File(...),
    doc_type: str = Form(...),
    name: Optional[str] = Form(None),
    set_default: bool = Form(False),
    user: dict = Depends(require_admin_or_doctor),
):
    if user["clinic_id"] == "super":
        raise HTTPException(status_code=400, detail="Super admin has no clinic")

    if not (file.filename or "").lower().endswith(".docx"):
        raise HTTPException(status_code=400, detail="Only .docx files are supported")
    # Stream with a hard cap: never read an unbounded upload into RAM
    # before checking its size (High 14).
    if file.size is not None and file.size > MAX_TEMPLATE_BYTES:
        raise HTTPException(status_code=413, detail=f"Template too large (max {MAX_TEMPLATE_BYTES // (1024*1024)} MB)")
    chunks, total = [], 0
    while True:
        chunk = await file.read(64 * 1024)
        if not chunk:
            break
        total += len(chunk)
        if total > MAX_TEMPLATE_BYTES:
            raise HTTPException(status_code=413, detail=f"Template too large (max {MAX_TEMPLATE_BYTES // (1024*1024)} MB)")
        chunks.append(chunk)
    data = b"".join(chunks)
    if not data:
        raise HTTPException(status_code=400, detail="Empty file")

    # Validate docx-ness + extract placeholders
    info = extract_placeholders_from_docx_bytes(data)

    doc_type_n = _slug_doc_type(doc_type)
    if not doc_type_n:
        raise HTTPException(status_code=400, detail="doc_type is required")

    file_id = uuid.uuid4().hex
    storage_path = _template_storage_path(user["clinic_id"], file_id)
    put_object(storage_path, data, "application/vnd.openxmlformats-officedocument.wordprocessingml.document")

    now = datetime.now(timezone.utc).isoformat()
    template_id = f"tpl_{uuid.uuid4().hex[:12]}"
    record = {
        "template_id": template_id,
        "clinic_id": user["clinic_id"],
        "doc_type": doc_type_n,
        "name": (name or file.filename.rsplit(".", 1)[0])[:80],
        "original_filename": file.filename,
        "file_id": file_id,
        "storage_path": storage_path,
        "size": len(data),
        "placeholders": info["placeholders"],
        "blocks": info["blocks"],
        "is_default": False,
        "is_deleted": False,
        "created_at": now,
        "updated_at": now,
        "created_by": user.get("user_id"),
    }
    await db.document_templates.insert_one(record)

    if set_default:
        await _set_default(user["clinic_id"], doc_type_n, template_id)
        record["is_default"] = True

    record.pop("_id", None)
    return record


# ----------------------- API: detail -----------------------
@api_router.get("/templates/{template_id}")
async def get_template(template_id: str, user: dict = Depends(get_current_user)):
    if user["clinic_id"] == "super":
        raise HTTPException(status_code=400, detail="Super admin has no clinic")
    tpl = await db.document_templates.find_one(
        {"template_id": template_id, "clinic_id": user["clinic_id"], "is_deleted": {"$ne": True}},
        {"_id": 0},
    )
    if not tpl:
        raise HTTPException(status_code=404, detail="Template not found")
    return tpl


# ----------------------- API: update / set default -----------------------
class TemplateUpdate(BaseModel):
    name: Optional[str] = None
    set_default: Optional[bool] = None


async def _set_default(clinic_id: str, doc_type: str, template_id: str):
    await db.document_templates.update_many(
        {"clinic_id": clinic_id, "doc_type": doc_type},
        {"$set": {"is_default": False, "updated_at": datetime.now(timezone.utc).isoformat()}},
    )
    await db.document_templates.update_one(
        {"clinic_id": clinic_id, "template_id": template_id},
        {"$set": {"is_default": True, "updated_at": datetime.now(timezone.utc).isoformat()}},
    )


@api_router.put("/templates/{template_id}")
async def update_template(template_id: str, payload: TemplateUpdate, user: dict = Depends(require_admin_or_doctor)):
    if user["clinic_id"] == "super":
        raise HTTPException(status_code=400, detail="Super admin has no clinic")
    tpl = await db.document_templates.find_one(
        {"template_id": template_id, "clinic_id": user["clinic_id"], "is_deleted": {"$ne": True}},
        {"_id": 0},
    )
    if not tpl:
        raise HTTPException(status_code=404, detail="Template not found")

    updates: Dict[str, Any] = {}
    if payload.name is not None:
        updates["name"] = payload.name.strip()[:80] or tpl["name"]

    if updates:
        updates["updated_at"] = datetime.now(timezone.utc).isoformat()
        await db.document_templates.update_one({"template_id": template_id}, {"$set": updates})

    if payload.set_default is True:
        await _set_default(user["clinic_id"], tpl["doc_type"], template_id)
    elif payload.set_default is False and tpl.get("is_default"):
        await db.document_templates.update_one(
            {"template_id": template_id},
            {"$set": {"is_default": False, "updated_at": datetime.now(timezone.utc).isoformat()}},
        )

    fresh = await db.document_templates.find_one({"template_id": template_id, "clinic_id": user["clinic_id"]}, {"_id": 0})
    return fresh


# ----------------------- API: delete (soft) -----------------------
@api_router.delete("/templates/{template_id}")
async def delete_template(template_id: str, user: dict = Depends(require_admin_or_doctor)):
    if user["clinic_id"] == "super":
        raise HTTPException(status_code=400, detail="Super admin has no clinic")
    res = await db.document_templates.update_one(
        {"template_id": template_id, "clinic_id": user["clinic_id"]},
        {"$set": {"is_deleted": True, "is_default": False, "updated_at": datetime.now(timezone.utc).isoformat()}},
    )
    if res.matched_count == 0:
        raise HTTPException(status_code=404, detail="Template not found")
    return {"ok": True}


# ----------------------- API: preview (sample render) -----------------------
@api_router.get("/templates/{template_id}/preview")
async def preview_template(template_id: str, format: str = Query("docx"), user: dict = Depends(get_current_user)):
    if user["clinic_id"] == "super":
        raise HTTPException(status_code=400, detail="Super admin has no clinic")
    tpl = await db.document_templates.find_one(
        {"template_id": template_id, "clinic_id": user["clinic_id"], "is_deleted": {"$ne": True}},
        {"_id": 0},
    )
    if not tpl:
        raise HTTPException(status_code=404, detail="Template not found")

    tpl_bytes = await _load_template_bytes(tpl)
    ctx = _sample_context_for(tpl["doc_type"])
    rendered_docx = await asyncio.to_thread(_render_docx_bytes, tpl_bytes, ctx)

    fmt = (format or "docx").lower()
    base_name = re.sub(r"[^A-Za-z0-9_-]+", "-", tpl["name"]) or "preview"
    if fmt == "pdf":
        pdf = await asyncio.to_thread(_convert_docx_to_pdf, rendered_docx)
        return StreamingResponse(io.BytesIO(pdf), media_type="application/pdf",
                                 headers={"Content-Disposition": f'attachment; filename={base_name}-preview.pdf'})
    return StreamingResponse(io.BytesIO(rendered_docx),
                             media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                             headers={"Content-Disposition": f'attachment; filename={base_name}-preview.docx'})


# ----------------------- API: render real entity -----------------------
class RenderRequest(BaseModel):
    prescription_id: Optional[str] = None
    invoice_id: Optional[str] = None
    extra: Optional[Dict[str, Any]] = None
    format: Optional[str] = "docx"  # docx | pdf


@api_router.post("/templates/{template_id}/render")
async def render_template(template_id: str, payload: RenderRequest, user: dict = Depends(get_current_user)):
    if user["clinic_id"] == "super":
        raise HTTPException(status_code=400, detail="Super admin has no clinic")
    tpl = await db.document_templates.find_one(
        {"template_id": template_id, "clinic_id": user["clinic_id"], "is_deleted": {"$ne": True}},
        {"_id": 0},
    )
    if not tpl:
        raise HTTPException(status_code=404, detail="Template not found")

    tpl_bytes = await _load_template_bytes(tpl)

    if payload.prescription_id:
        ctx = await build_prescription_context(payload.prescription_id, user["clinic_id"])
    elif payload.invoice_id:
        ctx = await build_invoice_context(payload.invoice_id, user["clinic_id"])
    else:
        ctx = _sample_context_for(tpl["doc_type"])

    if payload.extra:
        for k, v in payload.extra.items():
            ctx[k] = v

    docx_bytes = await asyncio.to_thread(_render_docx_bytes, tpl_bytes, ctx)
    fmt = (payload.format or "docx").lower()
    base_name = re.sub(r"[^A-Za-z0-9_-]+", "-", tpl["name"]) or "document"
    if fmt == "pdf":
        pdf = await asyncio.to_thread(_convert_docx_to_pdf, docx_bytes)
        return StreamingResponse(io.BytesIO(pdf), media_type="application/pdf",
                                 headers={"Content-Disposition": f'attachment; filename={base_name}.pdf'})
    return StreamingResponse(io.BytesIO(docx_bytes),
                             media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                             headers={"Content-Disposition": f'attachment; filename={base_name}.docx'})


# ----------------------- API: download original template -----------------------
@api_router.get("/templates/{template_id}/download")
async def download_template(template_id: str, user: dict = Depends(get_current_user)):
    if user["clinic_id"] == "super":
        raise HTTPException(status_code=400, detail="Super admin has no clinic")
    tpl = await db.document_templates.find_one(
        {"template_id": template_id, "clinic_id": user["clinic_id"], "is_deleted": {"$ne": True}},
        {"_id": 0},
    )
    if not tpl:
        raise HTTPException(status_code=404, detail="Template not found")
    data = await _load_template_bytes(tpl)
    base_name = re.sub(r"[^A-Za-z0-9_-]+", "-", tpl["name"]) or "template"
    return StreamingResponse(io.BytesIO(data),
                             media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                             headers={"Content-Disposition": f'attachment; filename={base_name}.docx'})
