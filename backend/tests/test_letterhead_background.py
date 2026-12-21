"""Full-page own-letterhead background (PDF/image) overlay tests."""
import io
import logging
import re
import struct
import unittest
import zlib
from pathlib import Path
from typing import Optional

ROOT = Path(__file__).resolve().parents[2]


def read(rel):
    return (ROOT / rel).read_text()


def _png(w, h, rgb):
    raw = b"".join(b"\x00" + bytes(rgb) * w for _ in range(h))

    def chunk(t, d):
        return struct.pack(">I", len(d)) + t + d + struct.pack(
            ">I", zlib.crc32(t + d) & 0xFFFFFFFF)

    return (b"\x89PNG\r\n\x1a\n"
            + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))


def _pdf_helpers():
    src = read("backend/routes/billing.py")
    src = src[src.index("def _letterhead_enabled"):src.index('@api_router.get("/clinic/letterhead/preview")')]
    g = {"re": re, "io": io, "Optional": Optional,
         "logger": logging.getLogger("test")}
    exec(src, g)
    return g


def _letterhead_pdf(g):
    """A minimal A4 letterhead sheet PDF (header text) via reportlab."""
    from reportlab.pdfgen import canvas
    from reportlab.lib.pagesizes import A4
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    c.setFont("Helvetica-Bold", 20)
    c.drawString(40, A4[1] - 50, "O.B.S. HOSPITAL LETTERHEAD")
    c.showPage(); c.save()
    return buf.getvalue()


CLINIC = {"name": "O.B.S. Hospital", "letterhead_enabled": True}
PATIENT = {"name": "Sample Patient", "age": 32, "gender": "female",
           "phone": "9876543210"}
PRESC = {"date": "2026-12-21", "diagnosis": "Sample diagnosis",
         "medicines": [{"name": "Paracetamol 500mg", "dosage": "1 tablet",
                        "frequency": "Twice daily", "duration": "5 days",
                        "instructions": "After food"}],
         "doctor_name": "Test"}
INVOICE = {"invoice_id": "inv_sample1234", "amount": 600, "status": "paid",
           "created_at": "2026-12-21",
           "items": [{"description": "Consultation", "amount": 600}]}


class BackgroundStatic(unittest.TestCase):
    def test_model_and_upload(self):
        core = read("backend/core.py")
        for f in ("letterhead_background_file_id", "letterhead_margin_top_mm",
                  "letterhead_margin_bottom_mm", "letterhead_margin_left_mm",
                  "letterhead_margin_right_mm"):
            self.assertIn(f, core)
        clinic = read("backend/routes/clinic.py")
        self.assertIn('"background": ("letterhead_background"', clinic)
        self.assertIn('data.startswith(b"%PDF-")', clinic)
        self.assertIn("must be between", clinic)  # margin validation
        self.assertIn('("letterhead_background_file_id", "letterhead_background")', clinic)

    def test_public_only_when_referenced_and_dependency(self):
        seed = read("backend/routes/seed.py")
        self.assertIn('"letterhead_background": "letterhead_background_file_id"', seed)
        self.assertIn("pypdf", read("backend/requirements.txt"))

    def test_frontend_clinic_and_hospital(self):
        settings = read("frontend/src/pages/Settings.jsx")
        self.assertIn("letterhead-background-upload-btn", settings)
        self.assertIn("letterhead_margin_top_mm", settings)
        hospital = read("frontend/src/pages/hospital/Hospital.jsx")
        self.assertIn("hospital-letterhead-upload-btn", hospital)
        self.assertIn("/clinic/letterhead/background", hospital)


class NoHeaderPlaceholders(unittest.TestCase):
    def test_cheatsheet_patient_required_only(self):
        t = read("frontend/src/pages/DocumentTemplates.jsx")
        cheatsheet = t[t.index("PLACEHOLDER_CHEATSHEET"):t.index("export default")]
        self.assertNotIn("clinic.", cheatsheet)
        self.assertIn("{{ patient.name }}", cheatsheet)
        self.assertIn("no clinic header", t.lower())

    def test_clinic_header_warning_only_with_own_letterhead(self):
        src = read("backend/routes/templates.py")
        src = src[src.index("KNOWN_PLACEHOLDER_ATTRS"):src.index("def _read_zip_member_capped")]
        g = {"re": re}
        exec("from typing import Dict, List\n" + src, g)
        info = {"placeholders": ["clinic.name", "patient.name"], "blocks": []}
        w = g["placeholder_warnings"](info, has_own_letterhead=True)
        self.assertTrue(any("letterhead already has" in x
                            for x in w["placeholder_warnings"]))
        w2 = g["placeholder_warnings"](info, has_own_letterhead=False)
        self.assertFalse(any("letterhead already has" in x
                             for x in w2["placeholder_warnings"]))
        info2 = {"placeholders": ["patient.name", "doctor.name"], "blocks": []}
        w3 = g["placeholder_warnings"](info2, has_own_letterhead=True)
        self.assertEqual(w3["placeholder_warnings"], [])


class BackgroundPdf(unittest.TestCase):
    def setUp(self):
        try:
            import reportlab  # noqa
            import pypdf  # noqa
        except ImportError:
            self.skipTest("reportlab/pypdf not installed")
        self.g = _pdf_helpers()

    def _text(self, pdf):
        from pypdf import PdfReader
        reader = PdfReader(io.BytesIO(pdf))
        self.assertEqual(len(reader.pages), 1)
        page = reader.pages[0]
        self.assertAlmostEqual(float(page.mediabox.width), 595.27, delta=2)
        self.assertAlmostEqual(float(page.mediabox.height), 841.89, delta=2)
        return page.extract_text() or ""

    def test_prescription_on_pdf_letterhead(self):
        bg = _letterhead_pdf(self.g)
        pdf = self.g["_generate_prescription_pdf_bytes"](
            PRESC, CLINIC, PATIENT, {"name": "Test"}, {"background": bg}, "A4")
        text = self._text(pdf)
        self.assertIn("O.B.S. HOSPITAL LETTERHEAD", text)
        self.assertIn("Sample Patient", text)
        self.assertIn("Paracetamol", text)

    def test_invoice_on_pdf_letterhead_custom_margins(self):
        bg = _letterhead_pdf(self.g)
        clinic = {**CLINIC, "letterhead_margin_top_mm": 50,
                  "letterhead_margin_left_mm": 20,
                  "letterhead_margin_right_mm": 20,
                  "letterhead_margin_bottom_mm": 25}
        pdf = self.g["_generate_invoice_pdf_bytes"](
            INVOICE, clinic, PATIENT, None, {"background": bg}, "A4")
        text = self._text(pdf)
        self.assertIn("LETTERHEAD", text)
        self.assertIn("INVOICE", text)
        self.assertIn("600", text)

    def test_image_letterhead_and_disabled_toggle(self):
        img = _png(2480, 3508, (255, 240, 240))
        pdf = self.g["_generate_prescription_pdf_bytes"](
            PRESC, CLINIC, PATIENT, {"name": "Test"}, {"background": img}, "A4")
        self.assertIn("Sample Patient", self._text(pdf))
        # Toggle off: background ignored, built-in header returns.
        clinic = {**CLINIC, "letterhead_enabled": False}
        pdf = self.g["_generate_prescription_pdf_bytes"](
            PRESC, clinic, PATIENT, {"name": "Test"},
            {"background": _letterhead_pdf(self.g)}, "A4")
        text = self._text(pdf)
        self.assertNotIn("LETTERHEAD", text)
        self.assertIn("Sample Patient", text)

    def test_bad_background_pdf_fails_soft(self):
        pdf = self.g["_generate_invoice_pdf_bytes"](
            INVOICE, CLINIC, PATIENT, None,
            {"background": b"%PDF-not-a-real-pdf"}, "A4")
        self.assertIn("INVOICE", self._text(pdf))

    def test_apply_background_to_template_pdf(self):
        # DOCX-template style content PDF (patient details only, no header)
        # prints on the own letterhead sheet.
        from reportlab.pdfgen import canvas
        from reportlab.lib.pagesizes import A4
        buf = io.BytesIO()
        c = canvas.Canvas(buf, pagesize=A4)
        c.drawString(40, A4[1] - 140, "Patient: Sample Patient")
        c.showPage(); c.save()
        out = self.g["apply_letterhead_background_to_pdf"](
            buf.getvalue(), CLINIC, {"background": _letterhead_pdf(self.g)})
        text = self._text(out)
        self.assertIn("O.B.S. HOSPITAL LETTERHEAD", text)
        self.assertIn("Patient: Sample Patient", text)
        # Image letterhead also applies; no background = unchanged.
        out2 = self.g["apply_letterhead_background_to_pdf"](
            buf.getvalue(), CLINIC, {"background": _png(2480, 3508, (255, 240, 240))})
        self.assertIn("Patient: Sample Patient", self._text(out2))
        self.assertEqual(
            self.g["apply_letterhead_background_to_pdf"](buf.getvalue(), CLINIC, {}),
            buf.getvalue())

    def test_overlay_margins_defaults(self):
        from reportlab.lib.units import mm
        om = self.g["_overlay_margins"]({}, mm, 1.0)
        self.assertAlmostEqual(om["top"], 42 * mm)
        self.assertAlmostEqual(om["bottom"], 18 * mm)
        self.assertAlmostEqual(om["left"], 15 * mm)


if __name__ == "__main__":
    unittest.main()
