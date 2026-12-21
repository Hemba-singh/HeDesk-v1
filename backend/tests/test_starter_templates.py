"""Downloadable starter DOCX templates: blank header/footer, all
patient/required placeholders, renders clean, no upload warnings.

Run: PYTHONPATH=backend python -m pytest backend/tests/test_starter_templates.py
"""
import io
import sys
import types
import unittest
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
ROOT = BACKEND.parent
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
except Exception:
    HAVE_DEPS = False

COMMON = {"patient.name", "patient.age", "patient.gender", "patient.phone",
          "doctor.name", "doctor.reg_no", "today"}
EXPECTED = {
    "prescription": COMMON | {
        "diagnosis", "complaints", "vitals_text", "advice", "follow_up_date",
        "prescription.medicines_text"},
    "invoice": COMMON | {
        "invoice.number", "invoice.amount_inr", "invoice.status",
        "invoice.payment_method", "invoice.balance_due_inr", "invoice.paid_inr"},
}


@unittest.skipUnless(HAVE_DEPS, "docxtpl/python-docx not installed")
class StarterTemplateTests(unittest.TestCase):
    def _doc(self, doc_type):
        data = tpl._build_starter_template_docx(doc_type)
        return data, Document(io.BytesIO(data))

    def test_all_placeholders_no_clinic_header_tags(self):
        for doc_type, expected in EXPECTED.items():
            data, _ = self._doc(doc_type)
            info = tpl.extract_placeholders_from_docx_bytes(data)
            self.assertTrue(expected.issubset(set(info["placeholders"])),
                            (doc_type, info))
            self.assertFalse(any(p.startswith("clinic.")
                                 for p in info["placeholders"]))
            self.assertEqual(tpl.placeholder_warnings(info),
                             {"unknown_placeholders": [],
                              "placeholder_warnings": []})

    def test_blank_header_footer_and_margins(self):
        for doc_type in EXPECTED:
            _, d = self._doc(doc_type)
            s = d.sections[0]
            self.assertEqual([p.text for p in s.header.paragraphs], [""])
            self.assertEqual([p.text for p in s.footer.paragraphs], [""])
            self.assertAlmostEqual(s.top_margin.mm, 42, delta=1)
            self.assertAlmostEqual(s.bottom_margin.mm, 18, delta=1)
            self.assertAlmostEqual(s.left_margin.mm, 15, delta=1)
            self.assertAlmostEqual(s.right_margin.mm, 15, delta=1)

    def test_renders_with_sample_data_no_leftovers(self):
        for doc_type in EXPECTED:
            data, _ = self._doc(doc_type)
            out = tpl._render_docx_bytes(data, tpl._sample_context_for(doc_type))
            d = Document(io.BytesIO(out))
            text = "\n".join([p.text for p in d.paragraphs] +
                             [c.text for t in d.tables for r in t.rows
                              for c in r.cells])
            self.assertNotIn("{{", text)
            self.assertNotIn("{%", text)
            self.assertIn("Asha Patel", text)
        # Medicines print once (table), not duplicated via medicines_text.
        data, _ = self._doc("prescription")
        out = tpl._render_docx_bytes(data, tpl._sample_context_for("prescription"))
        d = Document(io.BytesIO(out))
        text = "\n".join([p.text for p in d.paragraphs] +
                         [c.text for t in d.tables for r in t.rows for c in r.cells])
        self.assertEqual(text.count("Amoxicillin 500mg"), 1)

    def test_unknown_type_404(self):
        with self.assertRaises(Exception) as cm:
            tpl._build_starter_template_docx("certificate")
        self.assertEqual(cm.exception.status_code, 404)

    def test_route_and_ui_wired(self):
        backend = (BACKEND / "routes" / "templates.py").read_text()
        self.assertIn('@api_router.get("/templates/starter/{doc_type}")', backend)
        # Starter route must precede /templates/{template_id} or it is shadowed.
        self.assertLess(backend.index("/templates/starter/"),
                        backend.index('@api_router.get("/templates/{template_id}")'))
        ui = (ROOT / "frontend/src/pages/DocumentTemplates.jsx").read_text()
        for marker in ("download-starter-prescription", "download-starter-invoice",
                       "/api/templates/starter/"):
            self.assertIn(marker, ui)


if __name__ == "__main__":
    unittest.main()
