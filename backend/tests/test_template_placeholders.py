"""Document-upload placeholder fixes: styles, split runs, unknowns, aliases.

Run: PYTHONPATH=backend python -m pytest backend/tests/test_template_placeholders.py
Stubs core/fastapi so no DB/server is needed; docxtpl/jinja2/python-docx are
in backend/requirements.txt.
"""
import io
import sys
import types
import unittest
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))


def _stub_modules():
    core = types.ModuleType("core")
    core.__all__ = ["api_router", "db", "get_current_user",
                    "require_admin_or_doctor", "put_object", "get_object",
                    "APP_NAME"]

    class _Router:
        def _dec(self, *a, **k):
            return lambda fn: fn
        get = post = put = delete = _dec

    core.api_router = _Router()
    core.db = None
    core.get_current_user = lambda: None
    core.require_admin_or_doctor = lambda: None
    core.put_object = core.get_object = lambda *a, **k: None
    core.APP_NAME = "hedesk"
    sys.modules.setdefault("core", core)

    fastapi = types.ModuleType("fastapi")

    class HTTPException(Exception):
        def __init__(self, status_code=400, detail=""):
            self.status_code, self.detail = status_code, detail
            super().__init__(detail)

    fastapi.HTTPException = HTTPException
    fastapi.Depends = lambda fn=None: fn
    fastapi.UploadFile = object
    fastapi.File = fastapi.Form = fastapi.Query = lambda *a, **k: None
    responses = types.ModuleType("fastapi.responses")
    responses.StreamingResponse = object
    responses.Response = object
    fastapi.responses = responses
    sys.modules.setdefault("fastapi", fastapi)
    sys.modules.setdefault("fastapi.responses", responses)

    pydantic = types.ModuleType("pydantic")
    pydantic.BaseModel = object
    sys.modules.setdefault("pydantic", pydantic)


_stub_modules()
try:
    from routes import templates as tpl
    from docx import Document
    HAVE_DEPS = True
except Exception:  # docxtpl/jinja2 not installed in this env
    HAVE_DEPS = False


def _docx(paragraphs, header=None, footer=None):
    d = Document()
    for chunks in paragraphs:
        p = d.add_paragraph()
        for c in (chunks if isinstance(chunks, list) else [chunks]):
            p.add_run(c)
    if header:
        d.sections[0].header.paragraphs[0].text = header
    if footer:
        d.sections[0].footer.paragraphs[0].text = footer
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


def _rendered_text(data, ctx):
    out = tpl._render_docx_bytes(data, ctx)
    d = Document(io.BytesIO(out))
    texts = [p.text for p in d.paragraphs]
    texts.append(d.sections[0].header.paragraphs[0].text)
    texts.append(d.sections[0].footer.paragraphs[0].text)
    return "\n".join(texts)


CTX = None  # built in setUp from the real sample context


@unittest.skipUnless(HAVE_DEPS, "docxtpl/python-docx not installed")
class PlaceholderStyles(unittest.TestCase):
    def setUp(self):
        self.ctx = tpl._sample_context_for("prescription")

    def test_all_styles_render(self):
        data = _docx([
            "{{ patient.name }}",
            "{patient.name}",
            "{patient_name}",
            "{{patient_name}}",
            "[patient.name]",
            "{{ Patient.Name }}",
            "{{ clinic_name }} / {clinic.phone}",
            "Literal {unknown_thing} and [Name] stay",
        ], header="{clinic_name}", footer="{{ today }}")
        text = _rendered_text(data, self.ctx)
        self.assertEqual(text.count("Asha Patel"), 6, text)
        self.assertIn("Sample Clinic", text)
        self.assertIn("{unknown_thing}", text)
        self.assertIn("[Name]", text)

    def test_split_across_runs(self):
        data = _docx([["Hello {pat", "ient_na", "me} age {{ pat", "ient.age }}"]])
        text = _rendered_text(data, self.ctx)
        self.assertIn("Hello Asha Patel age 34", text)

    def test_unknown_placeholder_blanks_not_crashes(self):
        data = _docx(["A {{ nosuch.name }} B {{ patient.foo }} C"])
        text = _rendered_text(data, self.ctx)
        self.assertIn("A  B  C", text)

    def test_extraction_counts_normalised_styles(self):
        data = _docx(["{patient_name} {{ clinic.name }} [doctor.name]"],
                     header="{clinic_name}")
        info = tpl.extract_placeholders_from_docx_bytes(data)
        self.assertIn("patient.name", info["placeholders"])
        self.assertIn("clinic.name", info["placeholders"])
        self.assertIn("doctor.name", info["placeholders"])

    def test_warnings_unknown_and_none(self):
        info = tpl.extract_placeholders_from_docx_bytes(
            _docx(["{{ patient.nme }} {{ patient.name }}"]))
        w = tpl.placeholder_warnings(info)
        self.assertEqual(w["unknown_placeholders"], ["patient.nme"])
        self.assertTrue(w["placeholder_warnings"])

        info = tpl.extract_placeholders_from_docx_bytes(
            _docx(["Plain letterhead, no tags"]))
        w = tpl.placeholder_warnings(info)
        self.assertIn("No placeholders detected", w["placeholder_warnings"][0])

        # Loop variables are not unknown.
        info = tpl.extract_placeholders_from_docx_bytes(_docx(
            ["{% for m in prescription.medicines %}{{ m.name }}{% endfor %}"]))
        self.assertEqual(tpl.placeholder_warnings(info)["unknown_placeholders"], [])

    def test_context_aliases_and_fields(self):
        rx = self.ctx
        for key in ("patient_name", "clinic_name", "doctor_name",
                    "doctor_reg_no", "medicines_text", "complaints",
                    "vitals_text", "date"):
            self.assertTrue(rx.get(key), key)
        self.assertEqual(rx["doctor"]["reg_no"], "MMC-12345")
        inv = tpl._sample_context_for("invoice")
        self.assertEqual(inv["invoice"]["balance_due_inr"], "₹0")
        self.assertEqual(inv["balance_due"], 0)
        self.assertEqual(inv["invoice_number"], "SAMPLE1234")

    def test_invoice_and_prescription_placeholders_render(self):
        inv_ctx = tpl._sample_context_for("invoice")
        text = _rendered_text(
            _docx(["{{ invoice.number }} {{ invoice.balance_due_inr }} "
                   "{% for i in invoice.items %}{{ i.description }}:{{ i.amount }};{% endfor %}"]),
            inv_ctx)
        self.assertIn("SAMPLE1234 ₹0 Consultation:500;Dressing:100;", text)


class FrontendWarnings(unittest.TestCase):
    def test_ui_surfaces_warnings(self):
        src = (BACKEND.parent / "frontend/src/pages/DocumentTemplates.jsx").read_text()
        self.assertIn("placeholder_warnings", src)
        self.assertIn("toast.warning", src)
        self.assertIn("invoice.balance_due_inr", src)


if __name__ == "__main__":
    unittest.main()
