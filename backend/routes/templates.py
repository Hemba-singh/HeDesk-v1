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
from jinja2 import ChainableUndefined, Environment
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


# ----------------------- Placeholder normalisation / validation -----------------------
# Clinics write placeholders in several styles in Word: {{ patient.name }},
# {patient.name}, {patient_name}, {{patient_name}}, [patient.name],
# {{ Patient.Name }}. Only the first rendered before; the rest printed
# literally or blank, which looked like "upload placeholders not working".
# Normalise every known style to canonical {{ root.attr }} on upload AND on
# render (so already-uploaded templates are fixed without re-uploading),
# provide flat aliases in the context, and warn at upload about unknown
# placeholders instead of silently printing blanks.
KNOWN_PLACEHOLDER_ATTRS = {
    "clinic": {"name", "address", "phone", "email", "website", "gstin",
               "license_number", "registration_number", "reg_no", "tagline",
               "primary_color", "secondary_color", "letterhead_header_text",
               "letterhead_footer_text", "document_page_size", "upi_vpa"},
    "patient": {"name", "age", "gender", "sex", "phone", "email", "address",
                "aadhar_number", "id", "patient_id"},
    "doctor": {"name", "email", "qualification", "qualifications",
               "specialization", "specialty", "reg_no", "registration_number",
               "signature"},
    "prescription": {"id", "date", "diagnosis", "notes", "complaints",
                     "history", "examination", "vitals", "vitals_text",
                     "investigations", "investigations_text", "advice",
                     "icd10_code", "icd10_label", "medicines",
                     "medicines_text", "follow_up_date", "follow_up_reason"},
    "invoice": {"id", "number", "date", "status", "payment_method", "amount",
                "amount_inr", "total", "total_inr", "subtotal", "subtotal_inr",
                "discount_amount", "tax_amount", "tax_pct", "paid_amount",
                "paid_inr", "balance_due", "balance_due_inr", "items"},
    "appointment": {"date", "time", "doctor_name"},
    "certificate": {"purpose", "from_date", "to_date", "remarks"},
    "visit": None,  # free-form visit dict — allow any attribute
}
FLAT_PLACEHOLDER_ALIASES = {
    "patient_name": "patient.name", "patient_age": "patient.age",
    "patient_gender": "patient.gender", "patient_sex": "patient.gender",
    "patient_phone": "patient.phone", "patient_email": "patient.email",
    "patient_address": "patient.address",
    "clinic_name": "clinic.name", "clinic_address": "clinic.address",
    "clinic_phone": "clinic.phone", "clinic_email": "clinic.email",
    "clinic_gstin": "clinic.gstin",
    "doctor_name": "doctor.name", "doctor_email": "doctor.email",
    "doctor_reg_no": "doctor.reg_no", "doctor_specialty": "doctor.specialty",
    "doctor_qualification": "doctor.qualification",
    "invoice_number": "invoice.number", "invoice_date": "invoice.date",
    "invoice_amount": "invoice.amount", "amount_inr": "invoice.amount_inr",
    "balance_due": "invoice.balance_due", "paid_amount": "invoice.paid_amount",
    "medicines_text": "prescription.medicines_text",
    "prescription_date": "prescription.date",
}
TOP_LEVEL_PLACEHOLDERS = {
    "today", "date", "diagnosis", "notes", "complaints", "history",
    "examination", "advice", "investigations_text", "vitals_text",
    "follow_up_date", "amount", "total",
} | set(FLAT_PLACEHOLDER_ALIASES)

_PATH_RE = r"[A-Za-z_][A-Za-z0-9_]*(?:\s*\.\s*[A-Za-z_][A-Za-z0-9_]*)*"
_SINGLE_BRACE_RE = re.compile(r"(?<!\{)(?<!\%)\{\s*(" + _PATH_RE + r")\s*\}(?!\})")
_BRACKET_RE = re.compile(r"\[\s*(" + _PATH_RE + r")\s*\]")
_DOUBLE_BRACE_PATH_RE = re.compile(
    r"\{\{\s*(" + _PATH_RE + r")(\s*(?:\|[^}]*)?)\}\}")
_BLOCK_PATH_RE = re.compile(
    r"(\{%\s*(?:for\s+[A-Za-z_]\w*\s+in|if|elif)\s+)(" + _PATH_RE + r")")


def _canonical_placeholder_path(path: str):
    """Return canonical root.attr for a known placeholder path, else None."""
    p = re.sub(r"\s+", "", (path or "")).lower()
    if p in FLAT_PLACEHOLDER_ALIASES:
        return FLAT_PLACEHOLDER_ALIASES[p]
    if p in TOP_LEVEL_PLACEHOLDERS:
        return p
    root, _, attr = p.partition(".")
    if root in KNOWN_PLACEHOLDER_ATTRS and attr:
        return p
    return None


def _normalize_placeholder_text(text: str) -> str:
    if not text or ("{" not in text and "[" not in text):
        return text
    # Word autocorrect / copy-paste artefacts inside placeholders.
    text = (text.replace("｛", "{").replace("｝", "}")
            .replace("\u200b", "").replace("\ufeff", "")
            .replace("\u00a0", " "))

    def _double(m):
        canon = _canonical_placeholder_path(m.group(1))
        return "{{ " + canon + m.group(2) + " }}" if canon else m.group(0)

    def _single(m):
        canon = _canonical_placeholder_path(m.group(1))
        return "{{ " + canon + " }}" if canon else m.group(0)

    def _block(m):
        canon = _canonical_placeholder_path(m.group(2))
        return m.group(1) + canon if canon else m.group(0)

    text = _DOUBLE_BRACE_PATH_RE.sub(_double, text)
    text = _BLOCK_PATH_RE.sub(_block, text)
    text = _SINGLE_BRACE_RE.sub(_single, text)
    # [patient.name] only for dotted known paths — plain [Name] is normal text.
    text = _BRACKET_RE.sub(
        lambda m: _single(m) if "." in m.group(1) else m.group(0), text)
    return text


def _normalize_docx_placeholders(data: bytes) -> bytes:
    """Rewrite known placeholder styles inside a DOCX to {{ root.attr }}.

    Handles placeholders split across Word runs (spell-check/formatting):
    per-node replacement first; if a placeholder only exists in the joined
    paragraph text, merge that paragraph into its first run. Paragraphs
    without placeholders are untouched, so formatting elsewhere is kept.
    """
    _validate_docx_archive(data)
    try:
        from lxml import etree
    except Exception:
        return data
    part_re = re.compile(
        r"word/(document|header\d*|footer\d*|footnotes|endnotes|comments)\.xml$")
    changed_parts = {}
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        infos = zf.infolist()
        for info in infos:
            if not part_re.match(info.filename):
                continue
            raw = _read_zip_member_capped(zf, info, MAX_DOCX_XML_BYTES)
            try:
                root = etree.fromstring(raw)
            except Exception:
                continue
            changed = False
            for p in root.iter(WORD_NS + "p"):
                nodes = [t for t in p.iter(WORD_NS + "t")]
                if not nodes:
                    continue
                for t in nodes:
                    if t.text:
                        new = _normalize_placeholder_text(t.text)
                        if new != t.text:
                            t.text = new
                            changed = True
                joined = "".join(t.text or "" for t in nodes)
                normalized = _normalize_placeholder_text(joined)
                if normalized != joined:
                    # Placeholder split across runs: merge paragraph text
                    # into the first run (keeps its formatting).
                    nodes[0].text = normalized
                    for t in nodes[1:]:
                        t.text = ""
                    changed = True
                for t in nodes:
                    if t.text and (t.text[0] == " " or t.text[-1] == " "):
                        t.set("{http://www.w3.org/XML/1998/namespace}space",
                              "preserve")
            if changed:
                changed_parts[info.filename] = etree.tostring(
                    root, xml_declaration=True, encoding="UTF-8",
                    standalone=True)
    if not changed_parts:
        return data
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(data)) as zin, \
            zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zout:
        for info in zin.infolist():
            payload = changed_parts.get(info.filename)
            if payload is None:
                payload = zin.read(info.filename)
            zi = zipfile.ZipInfo(info.filename, date_time=info.date_time)
            zi.compress_type = zipfile.ZIP_DEFLATED
            zi.external_attr = info.external_attr
            zout.writestr(zi, payload)
    return out.getvalue()


def _placeholder_is_known(expr: str, loop_vars: set) -> bool:
    """True if a Jinja expression's primary path is a known placeholder."""
    expr = (expr or "").strip()
    # Drop filters / string literals so only the value path is judged.
    expr = re.sub(r"'[^']*'|\"[^\"]*\"", " ", expr)
    m = re.search(_PATH_RE, expr)
    if not m:
        return True  # literal/number expression — nothing to fill
    path = re.sub(r"\s+", "", m.group(0)).lower()
    if path in ("true", "false", "none"):
        return True  # Jinja literal, e.g. {% if false %} optional blocks
    root, _, attr = path.partition(".")
    if root in loop_vars:
        return True
    if path in TOP_LEVEL_PLACEHOLDERS or path in FLAT_PLACEHOLDER_ALIASES:
        return True
    if root in KNOWN_PLACEHOLDER_ATTRS:
        allowed = KNOWN_PLACEHOLDER_ATTRS[root]
        return allowed is None or attr.split(".")[0] in allowed
    return False


TEMPLATE_FEATURE_VERSION = "2026-12-21.2"

CLINIC_HEADER_PLACEHOLDERS = {
    "clinic.name", "clinic.address", "clinic.phone", "clinic.email",
    "clinic.gstin", "clinic.website", "clinic.license_number",
    "clinic.registration_number", "clinic.reg_no", "clinic.tagline",
    "clinic_name", "clinic_address", "clinic_phone", "clinic_email",
    "clinic_gstin",
}

def placeholder_warnings(info: Dict[str, List[str]],
                         has_own_letterhead: bool = False) -> Dict[str, List[str]]:
    """Unknown-placeholder detection for upload feedback."""
    loop_vars = set()
    for block in info.get("blocks", []):
        m = re.match(r"for\s+([A-Za-z_]\w*)\s+in\s+(.+)", block)
        if m:
            loop_vars.add(m.group(1).lower())
    unknown = []
    for expr in info.get("placeholders", []):
        e = (expr or "").strip()
        if e.lower() in ("true", "false", "none"):
            continue
        if e and not _placeholder_is_known(e, loop_vars) and e not in unknown:
            unknown.append(e)
    for block in info.get("blocks", []):
        b = (block or "").strip()
        if re.fullmatch(r"(?:if|elif)\s+(?:true|false|none)", b, re.I):
            continue  # {% if false %} optional block is never a warning
        m = re.match(r"(?:for\s+[A-Za-z_]\w*\s+in|if|elif)\s+(.+)", b)
        if m and not _placeholder_is_known(m.group(1), loop_vars) and b not in unknown:
            unknown.append(b)
    warnings = []
    if not info.get("placeholders") and not info.get("blocks"):
        warnings.append(
            "No placeholders detected — this document will print exactly as "
            "uploaded, with no patient/clinic data filled in. Add tags like "
            "{{ patient.name }} (see Placeholder guide).")
    if has_own_letterhead:
        header_tags = [e for e in info.get("placeholders", [])
                       if re.sub(r"\s+", "", e).lower() in CLINIC_HEADER_PLACEHOLDERS]
        if header_tags:
            warnings.append(
                "Clinic header placeholder(s) found: "
                + ", ".join("{{ " + e + " }}" for e in header_tags[:8])
                + ". Your own letterhead already has the clinic header — "
                "remove these and keep only patient/required details "
                "(patient, doctor, medicines/items, amounts) so the header "
                "does not print twice.")
    if unknown:
        warnings.append(
            "Unknown placeholder(s) will print blank: "
            + ", ".join(u if u.startswith(("if ", "elif ", "for ")) else "{{ " + u + " }}" for u in unknown[:8])
            + ". Check spelling against the Placeholder guide.")
    return {"unknown_placeholders": unknown, "placeholder_warnings": warnings}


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
    # Count single-brace/flat/case-variant placeholders too, exactly as
    # they will be rendered after normalisation.
    data = _normalize_docx_placeholders(data)
    placeholders: set = set()
    blocks: set = set()
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            for info in zf.infolist():
                name = info.filename
                # main body, headers, footers, footnotes/endnotes/comments
                if re.match(r"word/(document|header\d*|footer\d*|footnotes|endnotes|comments)\.xml$", name):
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
    # ChainableUndefined: an unknown/misspelled placeholder prints blank
    # instead of failing the whole document (upload warns about unknowns).
    env = SandboxedEnvironment(autoescape=False, undefined=ChainableUndefined)
    return env


class _AttrDict(dict):
    """Dict whose keys win over methods in Jinja attribute lookup.

    Without this, {{ invoice.items }} resolves to the dict.items *method*
    (Jinja tries getattr before getitem) and item loops fail with
    "'builtin_function_or_method' object is not iterable"."""

    def __getattribute__(self, name):
        if not name.startswith("_"):
            try:
                return dict.__getitem__(self, name)
            except KeyError:
                pass
        return super().__getattribute__(name)


def _wrap_context(value):
    if isinstance(value, dict):
        return _AttrDict({k: _wrap_context(v) for k, v in value.items()})
    if isinstance(value, list):
        return [_wrap_context(v) for v in value]
    return value


def _render_docx_bytes(template_bytes: bytes, context: Dict[str, Any]) -> bytes:
    """Render a docxtpl template (provided as bytes) against the given context and return DOCX bytes."""
    # Fix placeholder styles in already-uploaded templates too.
    template_bytes = _normalize_docx_placeholders(template_bytes)
    _validate_docx_archive(template_bytes)
    with tempfile.NamedTemporaryFile(suffix=".docx", delete=False) as tmp_in:
        tmp_in.write(template_bytes)
        tmp_in_path = tmp_in.name
    try:
        doc = DocxTemplate(tmp_in_path)
        try:
            doc.render(_wrap_context(context), jinja_env=_new_sandboxed_env())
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
        "email": clinic.get("email", ""),
        "website": clinic.get("website", ""),
        "gstin": clinic.get("gstin", ""),
        "license_number": clinic.get("license_number", ""),
        "registration_number": clinic.get("license_number", ""),
        "reg_no": clinic.get("license_number", ""),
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
        "sex": patient.get("gender", ""),
        "phone": patient.get("phone", ""),
        "email": patient.get("email", ""),
        "address": patient.get("address", ""),
        # Documents only ever print the masked Aadhaar.
        "aadhar_number": mask_patient_aadhaar(dict(patient)).get("aadhar_number", ""),
        "id": patient.get("patient_id", ""),
        "patient_id": patient.get("patient_id", ""),
    }


def _doctor_ctx(doctor: dict) -> Dict[str, Any]:
    if not doctor:
        return {}
    return {
        "name": doctor.get("name", ""),
        "email": doctor.get("email", ""),
        "qualification": doctor.get("qualification") or doctor.get("qualifications", ""),
        "qualifications": doctor.get("qualifications") or doctor.get("qualification", ""),
        "specialization": doctor.get("specialization") or doctor.get("specialty", ""),
        "specialty": doctor.get("specialty") or doctor.get("specialization", ""),
        "reg_no": doctor.get("reg_no", ""),
        "registration_number": doctor.get("reg_no", ""),
        "signature": doctor.get("signature", ""),
    }


def _add_flat_aliases(ctx: Dict[str, Any]) -> Dict[str, Any]:
    """Flat {{ patient_name }}-style aliases for every context."""
    for flat, dotted in FLAT_PLACEHOLDER_ALIASES.items():
        root, _, attr = dotted.partition(".")
        value = (ctx.get(root) or {}).get(attr, "") if isinstance(ctx.get(root), dict) else ""
        ctx.setdefault(flat, value)
    # Generic names clinics commonly use.
    ctx.setdefault("date", (ctx.get("prescription") or ctx.get("invoice") or {}).get("date")
                   or ctx.get("today", ""))
    ctx.setdefault("amount", (ctx.get("invoice") or {}).get("amount", ""))
    ctx.setdefault("total", (ctx.get("invoice") or {}).get("total", ""))
    return ctx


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
    # Doctor identity: user record, falling back to the snapshot stored on
    # the prescription (reg no / specialty / qualifications / signature).
    doctor = dict(doctor or {})
    doctor.setdefault("name", presc.get("doctor_name", ""))
    doctor["reg_no"] = doctor.get("reg_no") or presc.get("doctor_reg_no", "")
    doctor["specialty"] = doctor.get("specialty") or presc.get("doctor_specialty", "")
    doctor["qualifications"] = (doctor.get("qualifications")
                                or presc.get("doctor_qualifications", ""))
    doctor["signature"] = doctor.get("signature") or presc.get("doctor_signature", "")
    vitals = presc.get("vitals") or {}
    vitals_text = " · ".join(f"{k}: {v}" for k, v in vitals.items() if v not in (None, ""))
    investigations = presc.get("investigations") or []
    rx = {
        "id": presc.get("prescription_id", ""),
        "date": (presc.get("date") or presc.get("created_at") or "")[:10],
        "diagnosis": presc.get("diagnosis", ""),
        "notes": presc.get("notes", ""),
        "complaints": presc.get("complaints", ""),
        "history": presc.get("history", ""),
        "examination": presc.get("examination", ""),
        "vitals": vitals,
        "vitals_text": vitals_text,
        "investigations": investigations,
        "investigations_text": ", ".join(str(i) for i in investigations),
        "advice": presc.get("advice", ""),
        "icd10_code": presc.get("icd10_code", ""),
        "icd10_label": presc.get("icd10_label", ""),
        "medicines": medicines,
        "medicines_text": "\n".join(lines),
        "follow_up_date": (presc.get("follow_up_date") or "")[:10],
        "follow_up_reason": presc.get("follow_up_reason", ""),
    }
    return _add_flat_aliases({
        "clinic": _clinic_ctx(clinic),
        "patient": _patient_ctx(patient),
        "doctor": _doctor_ctx(doctor),
        "appointment": {"date": rx["date"], "time": "", "doctor_name": doctor.get("name", "")},
        "diagnosis": rx["diagnosis"],
        "notes": rx["notes"],
        "complaints": rx["complaints"],
        "history": rx["history"],
        "examination": rx["examination"],
        "advice": rx["advice"],
        "vitals_text": vitals_text,
        "investigations_text": rx["investigations_text"],
        "follow_up_date": rx["follow_up_date"],
        "prescription": rx,
        "today": datetime.now(timezone.utc).strftime("%Y-%m-%d"),
    })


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
    amount = float(inv.get("total", inv.get("amount", 0)) or 0)
    paid = float(inv.get("paid_amount") or 0)
    balance = inv.get("balance_due")
    balance = float(balance) if balance is not None else max(amount - paid, 0)
    discount = inv.get("discount") or {}
    discount_amount = float(discount.get("amount") or 0) if isinstance(discount, dict) else 0
    norm_items = [{
        "description": i.get("description") or i.get("name", ""),
        "name": i.get("name") or i.get("description", ""),
        "qty": i.get("qty", i.get("quantity", 1)),
        "quantity": i.get("quantity", i.get("qty", 1)),
        "rate": i.get("rate", i.get("price", i.get("amount", 0))),
        "price": i.get("price", i.get("rate", i.get("amount", 0))),
        "amount": i.get("amount", 0),
    } for i in items if isinstance(i, dict)]
    return _add_flat_aliases({
        "clinic": _clinic_ctx(clinic),
        "patient": _patient_ctx(patient),
        "doctor": _doctor_ctx({}),
        "invoice": {
            "id": inv.get("invoice_id", ""),
            "number": (inv.get("invoice_id", "") or "")[-12:].upper(),
            "date": (inv.get("created_at") or "")[:10],
            "status": inv.get("status", "unpaid"),
            "payment_method": (inv.get("payment_method") or "").upper(),
            "amount": amount,
            "amount_inr": f"₹{amount:,.0f}",
            "total": amount,
            "total_inr": f"₹{amount:,.0f}",
            "subtotal": float(inv.get("subtotal", amount) or 0),
            "subtotal_inr": f"₹{float(inv.get('subtotal', amount) or 0):,.0f}",
            "discount_amount": discount_amount,
            "tax_amount": float(inv.get("tax_amount") or 0),
            "tax_pct": inv.get("tax_pct", 0),
            "paid_amount": paid,
            "paid_inr": f"₹{paid:,.0f}",
            "balance_due": balance,
            "balance_due_inr": f"₹{balance:,.0f}",
            "items": norm_items,
        },
        "visit": visit or {},
        "today": datetime.now(timezone.utc).strftime("%Y-%m-%d"),
    })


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
        "secondary_color": "#0EA5E9",
        "email": "hello@sampleclinic.com",
        "website": "sampleclinic.com",
        "registration_number": "MH-DOC-12345",
        "reg_no": "MH-DOC-12345",
        "letterhead_header_text": "",
        "letterhead_footer_text": "",
        "document_page_size": "A4",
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
        "sex": "female",
        "id": "pat_sample",
        "patient_id": "pat_sample",
    }
    doctor = {
        "name": "Dr. Anjali Mehta",
        "email": "doctor@sampleclinic.com",
        "qualification": "MBBS, MD (Medicine)",
        "specialization": "General Physician",
        "specialty": "General Physician",
        "qualifications": "MBBS, MD (Medicine)",
        "reg_no": "MMC-12345",
        "registration_number": "MMC-12345",
        "signature": "",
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
            "total_inr": "₹600",
            "subtotal": 600,
            "subtotal_inr": "₹600",
            "discount_amount": 0,
            "tax_amount": 0,
            "tax_pct": 0,
            "paid_amount": 600,
            "paid_inr": "₹600",
            "balance_due": 0,
            "balance_due_inr": "₹0",
            "items": [
                {"description": "Consultation", "name": "Consultation", "qty": 1, "quantity": 1, "rate": 500, "price": 500, "amount": 500},
                {"description": "Dressing", "name": "Dressing", "qty": 1, "quantity": 1, "rate": 100, "price": 100, "amount": 100},
            ],
        }
    if doc_type == "prescription":
        base["appointment"] = {"date": base["today"]}
        base["complaints"] = "Fever and sore throat for 2 days"
        base["history"] = ""
        base["examination"] = "Throat congested, chest clear"
        base["advice"] = "Plenty of fluids, rest 2 days."
        base["vitals_text"] = "temp: 100.4F · pulse: 88"
        base["investigations_text"] = "CBC"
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
            "complaints": base["complaints"],
            "history": "",
            "examination": base["examination"],
            "vitals": {"temp": "100.4F", "pulse": "88"},
            "vitals_text": base["vitals_text"],
            "investigations": ["CBC"],
            "investigations_text": "CBC",
            "advice": base["advice"],
            "icd10_code": "J02.9",
            "icd10_label": "Acute pharyngitis",
            "follow_up_date": base["today"],
            "follow_up_reason": "",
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
    return _add_flat_aliases(base)


# ----------------------- Downloadable starter templates -----------------------
# Ready-made DOCX a clinic can download, restyle in Word/LibreOffice and
# upload back — every placeholder is already correct, so no placeholder
# errors. Header/footer are intentionally BLANK and the top margin clears
# the clinic's own uploaded letterhead sheet (Settings -> Letterhead);
# only patient/required placeholders are used, never clinic header tags.
STARTER_TEMPLATE_TYPES = ("prescription", "invoice")


def _build_starter_template_docx(doc_type: str) -> bytes:
    """Generate the starter .docx for prescription/invoice (A4, blank
    header/footer, 42/18/15/15mm margins, all cheatsheet placeholders)."""
    if doc_type not in STARTER_TEMPLATE_TYPES:
        raise HTTPException(status_code=404, detail="No starter template for this type")
    from docx import Document
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.oxml.ns import qn
    from docx.oxml import OxmlElement
    from docx.shared import Mm, Pt, RGBColor

    doc = Document()
    section = doc.sections[0]
    section.page_width, section.page_height = Mm(210), Mm(297)  # A4
    section.top_margin, section.bottom_margin = Mm(42), Mm(18)
    section.left_margin = section.right_margin = Mm(15)
    section.different_first_page_header_footer = False
    for part in (section.header, section.footer):  # blank header/footer
        part.is_linked_to_previous = False
        for p in part.paragraphs:
            p.text = ""
    normal = doc.styles["Normal"]
    normal.font.name = "Calibri"
    normal.font.size = Pt(11)
    normal.font.color.rgb = RGBColor(0x1E, 0x29, 0x3B)
    normal.paragraph_format.space_after = Pt(6)
    doc.core_properties.title = f"HeDesk {doc_type} starter template"
    doc.core_properties.comments = (
        "Blank header/footer on purpose: prints on your uploaded letterhead "
        "sheet. Edit the design, keep the {{ placeholders }}, upload back "
        "in Document Templates.")

    def para(text="", size=11, bold=False, align=None, space_after=6, color=None):
        p = doc.add_paragraph()
        p.paragraph_format.space_after = Pt(space_after)
        if align is not None:
            p.alignment = align
        if text:
            run = p.add_run(text)
            run.font.size, run.bold = Pt(size), bold
            if color:
                run.font.color.rgb = color
        return p

    def shade(cell, hex_color):
        tc_pr = cell._tc.get_or_add_tcPr()
        shd = OxmlElement("w:shd")
        shd.set(qn("w:fill"), hex_color)
        tc_pr.append(shd)

    def table(rows, header_row=False):
        t = doc.add_table(rows=0, cols=len(rows[0]))
        t.style = "Table Grid"
        for r_idx, row in enumerate(rows):
            cells = t.add_row().cells
            for c_idx, text in enumerate(row):
                cells[c_idx].text = ""
                p = cells[c_idx].paragraphs[0]
                p.paragraph_format.space_after = Pt(2)
                run = p.add_run(text)
                run.font.size = Pt(10.5)
                if header_row and r_idx == 0:
                    run.bold = True
                    shade(cells[c_idx], "EFF6FF")
                elif c_idx % 2 == 0 and len(row) > 2:
                    run.bold = True
                    shade(cells[c_idx], "F8FAFC")
        para("", space_after=2)
        return t

    blue = RGBColor(0x25, 0x63, 0xEB)
    if doc_type == "prescription":
        para("PRESCRIPTION", size=16, bold=True,
             align=WD_ALIGN_PARAGRAPH.CENTER, color=blue, space_after=12)
        table([
            ["Patient", "{{ patient.name }}", "Date", "{{ today }}"],
            ["Age / Gender", "{{ patient.age }} / {{ patient.gender }}",
             "Phone", "{{ patient.phone }}"],
            ["Doctor", "{{ doctor.name }}", "Reg. No.", "{{ doctor.reg_no }}"],
        ])
        para("Diagnosis: {{ diagnosis }}")
        para("Complaints: {{ complaints }}")
        para("Vitals: {{ vitals_text }}")
        para("℞", size=18, bold=True, color=blue, space_after=4)
        table([
            ["Medicine", "Dosage", "Frequency", "Duration"],
            ["{% for m in prescription.medicines %}{{ m.name }}",
             "{{ m.dosage }}", "{{ m.frequency }}", "{{ m.duration }}{% endfor %}"],
        ], header_row=True)
        # Plain-text alternative to the table above: kept in the file so the
        # placeholder is available, but not printed twice. To use it instead,
        # delete the table and remove the if/endif tags around this line.
        para("{% if false %}{{ prescription.medicines_text }}{% endif %}",
             size=1, space_after=2)
        para("Advice: {{ advice }}")
        para("Follow-up: {{ follow_up_date }}")
        para("", space_after=18)
        para("{{ doctor.name }}", bold=True, align=WD_ALIGN_PARAGRAPH.RIGHT, space_after=2)
        para("Reg. No. {{ doctor.reg_no }}", align=WD_ALIGN_PARAGRAPH.RIGHT)
    else:
        para("INVOICE", size=16, bold=True,
             align=WD_ALIGN_PARAGRAPH.CENTER, color=blue, space_after=12)
        para("Invoice No: {{ invoice.number }}    Date: {{ today }}    "
             "Status: {{ invoice.status }}")
        para("Bill To", bold=True, space_after=2)
        para("{{ patient.name }}", space_after=2)
        para("Age / Gender: {{ patient.age }} / {{ patient.gender }}", space_after=2)
        para("Phone: {{ patient.phone }}")
        table([
            ["Description", "Amount"],
            ["{% for i in invoice.items %}{{ i.description }}", "{{ i.amount }}{% endfor %}"],
        ], header_row=True)
        table([
            ["Total", "{{ invoice.amount_inr }}"],
            ["Paid", "{{ invoice.paid_inr }}"],
            ["Balance due", "{{ invoice.balance_due_inr }}"],
            ["Payment method", "{{ invoice.payment_method }}"],
        ])
        para("Doctor: {{ doctor.name }} (Reg. No. {{ doctor.reg_no }})")
        para("", space_after=18)
        para("Authorised signatory", align=WD_ALIGN_PARAGRAPH.RIGHT)

    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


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
    return {"types": KNOWN_DOC_TYPES + extras, "overridable": sorted(list(OVERRIDABLE_DOC_TYPES)), "feature_version": TEMPLATE_FEATURE_VERSION, "features": {"starter_templates": True, "letterhead_drag_preview": True, "durable_template_storage": True}}


# ----------------------- API: downloadable starter templates -----------------------
@api_router.get("/templates/starter/{doc_type}")
async def download_starter_template(doc_type: str, user: dict = Depends(get_current_user)):
    """Ready-made blank-header/footer DOCX with every placeholder correct:
    download, restyle, upload back — no placeholder errors."""
    doc_type = _slug_doc_type(doc_type)
    data = await asyncio.to_thread(_build_starter_template_docx, doc_type)
    filename = f"HeDesk-{doc_type.title()}-Template.docx"
    return FastResponse(
        content=data,
        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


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
    for it in items:  # always recompute: clears stale {% if false %} warnings
        it.update(placeholder_warnings(
            {"placeholders": it.get("placeholders") or [],
             "blocks": it.get("blocks") or []}))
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

    # Validate docx-ness, normalise placeholder styles ({patient_name},
    # [patient.name], {{ Patient.Name }} …) and extract placeholders.
    # The normalised bytes are stored so preview/print match the count.
    data = _normalize_docx_placeholders(data)
    info = extract_placeholders_from_docx_bytes(data)
    clinic = await db.clinics.find_one(
        {"clinic_id": user["clinic_id"]},
        {"_id": 0, "letterhead_background_file_id": 1}) or {}
    warnings = placeholder_warnings(
        info, has_own_letterhead=bool(clinic.get("letterhead_background_file_id")))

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
        "unknown_placeholders": warnings["unknown_placeholders"],
        "placeholder_warnings": warnings["placeholder_warnings"],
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
    tpl.update(placeholder_warnings(
        {"placeholders": tpl.get("placeholders") or [],
         "blocks": tpl.get("blocks") or []}))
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
        from routes.billing import with_letterhead_background
        pdf = await with_letterhead_background(pdf, user["clinic_id"])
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
        from routes.billing import with_letterhead_background
        pdf = await with_letterhead_background(pdf, user["clinic_id"])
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
