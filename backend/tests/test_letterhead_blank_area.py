"""Blank-area auto-fit + drag preview + print-inside-margins tests.

Covers: image/PDF letterhead detection ignoring a faint centre
watermark, upload/detect endpoints, Settings drag handles, and
invoice/prescription continuation pages staying inside the margins.
"""
import io
import logging
import re
import sys
import unittest
from pathlib import Path
from typing import Optional

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))


def read(rel):
    return (ROOT / rel).read_text()


def _letterhead_image_bytes():
    """A4-ish sheet: strong header band, faint watermark, footer band."""
    from PIL import Image, ImageDraw

    img = Image.new("RGB", (840, 1188), "white")
    d = ImageDraw.Draw(img)
    d.rectangle([0, 0, 840, 150], fill=(20, 60, 140))       # header ~37mm
    d.rectangle([0, 150, 840, 158], fill=(200, 30, 30))     # red rule
    d.ellipse([220, 420, 620, 820], fill=(232, 238, 245))   # faint watermark
    d.rectangle([0, 1128, 840, 1188], fill=(20, 60, 140))   # footer ~15mm
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return buf.getvalue()


def _pdf_helpers():
    src = read("backend/routes/billing.py")
    src = src[src.index("def _wrap_pdf_text"):
              src.index('@api_router.get("/clinic/letterhead/preview")')]
    g = {"re": re, "io": io, "Optional": Optional,
         "logger": logging.getLogger("test")}
    # _theme_for etc. live above _wrap_pdf_text; include them too.
    head = read("backend/routes/billing.py")
    head = head[head.index("def _letterhead_enabled"):head.index("def _wrap_pdf_text")]
    exec(head + src, g)
    return g


CLINIC = {"name": "Test Clinic", "letterhead_enabled": True,
          "letterhead_margin_top_mm": 42, "letterhead_margin_bottom_mm": 18,
          "letterhead_margin_left_mm": 15, "letterhead_margin_right_mm": 15}
PATIENT = {"name": "Sample Patient", "age": 32, "gender": "female",
           "phone": "9876543210"}


class Detection(unittest.TestCase):
    def test_image_header_footer_watermark(self):
        try:
            import PIL  # noqa
        except ImportError:
            self.skipTest("Pillow not installed")
        from letterhead_detect import detect_letterhead_margins

        result = detect_letterhead_margins(_letterhead_image_bytes(), "image/png")
        self.assertIsNotNone(result)
        m = result["margins"]
        # Header+rule ends ~39.5mm; +pad, and watermark must not push it.
        self.assertGreaterEqual(m["top"], 38)
        self.assertLessEqual(m["top"], 46)
        self.assertGreaterEqual(m["bottom"], 15)
        self.assertLessEqual(m["bottom"], 22)
        self.assertEqual(result["confidence"], "high")

    def test_pdf_geometry_ignores_centre_watermark(self):
        try:
            import reportlab  # noqa
            import pypdf  # noqa
            import PIL  # noqa
        except ImportError:
            self.skipTest("reportlab/pypdf/Pillow not installed")
        from reportlab.lib.pagesizes import A4
        from reportlab.lib.units import mm
        from reportlab.lib.utils import ImageReader
        from reportlab.pdfgen import canvas
        from letterhead_detect import detect_letterhead_margins

        buf = io.BytesIO()
        c = canvas.Canvas(buf, pagesize=A4)
        # Watermark image in the centre (touches neither edge).
        c.drawImage(ImageReader(io.BytesIO(_letterhead_image_bytes())),
                    60, 250, width=475, height=340)
        # Header band image hugging the top, footer text at the bottom.
        c.setFillColorRGB(0.08, 0.24, 0.55)
        c.rect(0, A4[1] - 38 * mm, A4[0], 38 * mm, fill=1, stroke=0)
        c.setFillColorRGB(0, 0, 0)
        c.setFont("Helvetica", 9)
        c.drawCentredString(A4[0] / 2, 12 * mm, "Clinic footer line")
        c.showPage()
        c.save()
        result = detect_letterhead_margins(buf.getvalue(), "application/pdf")
        self.assertIsNotNone(result)
        self.assertGreaterEqual(result["margins"]["top"], 38)
        self.assertLessEqual(result["margins"]["top"], 46)
        self.assertGreaterEqual(result["margins"]["bottom"], 12)
        self.assertLessEqual(result["margins"]["bottom"], 22)

    def test_blank_and_garbage_return_none(self):
        from letterhead_detect import detect_letterhead_margins

        self.assertIsNone(detect_letterhead_margins(b"not a file"))
        self.assertIsNone(detect_letterhead_margins(b""))


class WiringStatic(unittest.TestCase):
    def test_upload_and_detect_endpoints(self):
        clinic = read("backend/routes/clinic.py")
        self.assertIn("detect_letterhead_margins", clinic)
        self.assertIn('"detected_margins"', clinic)
        self.assertIn('@api_router.post("/clinic/letterhead/background/detect")', clinic)
        self.assertIn('@api_router.get("/clinic/letterhead/background/file")', clinic)

    def test_settings_drag_preview(self):
        settings = read("frontend/src/pages/Settings.jsx")
        for tid in ("letterhead-drag-preview", "letterhead-autofit-btn",
                    "letterhead-handle-top", "letterhead-handle-bottom",
                    "letterhead-handle-left", "letterhead-handle-right",
                    "letterhead-reset-margins-btn"):
            self.assertIn(tid, settings)
        self.assertIn("letterhead-handle-${edge}", settings)  # corner handles
        self.assertIn("startLetterheadDrag", settings)
        self.assertIn("letterheadHandleKey", settings)
        self.assertIn("/clinic/letterhead/background/detect", settings)
        self.assertIn("data.detected_margins", settings)


class PrintInsideBlankArea(unittest.TestCase):
    def setUp(self):
        try:
            import reportlab  # noqa
            import pypdf  # noqa
        except ImportError:
            self.skipTest("reportlab/pypdf not installed")
        self.g = _pdf_helpers()

    def _pages_text(self, pdf):
        from pypdf import PdfReader

        return [(p.extract_text() or "") for p in PdfReader(io.BytesIO(pdf)).pages]

    def _letterhead_pdf(self):
        from reportlab.lib.pagesizes import A4
        from reportlab.pdfgen import canvas

        buf = io.BytesIO()
        c = canvas.Canvas(buf, pagesize=A4)
        c.setFont("Helvetica-Bold", 16)
        c.drawString(40, A4[1] - 45, "CLINIC LETTERHEAD HEADER")
        c.setFont("Helvetica", 9)
        c.drawCentredString(A4[0] / 2, 28, "Clinic footer")
        c.showPage()
        c.save()
        return buf.getvalue()

    def test_long_invoice_continues_inside_margins(self):
        items = [{"description": f"Service item {i:02d}", "amount": 100 + i}
                 for i in range(1, 41)]
        inv = {"invoice_id": "inv_long123456", "amount": 5000, "status": "paid",
               "created_at": "2026-12-21", "items": items}
        pdf = self.g["_generate_invoice_pdf_bytes"](
            inv, CLINIC, PATIENT, None,
            {"background": self._letterhead_pdf()}, "A4")
        pages = self._pages_text(pdf)
        self.assertGreaterEqual(len(pages), 2)
        joined = "\n".join(pages)
        for i in (1, 20, 40):  # nothing truncated at 14 items any more
            self.assertIn(f"Service item {i:02d}", joined)
        self.assertIn("Total", joined)
        for page in pages:  # letterhead repeats on continuation pages
            self.assertIn("CLINIC LETTERHEAD HEADER", page)

    def test_long_prescription_continues_inside_margins(self):
        meds = [{"name": f"Medicine {i:02d} 500mg", "dosage": "1 tablet",
                 "frequency": "Twice daily", "duration": "5 days",
                 "instructions": "After food"} for i in range(1, 36)]
        presc = {"date": "2026-12-21", "diagnosis": "Sample diagnosis",
                 "complaints": "Fever and cough", "medicines": meds,
                 "advice": "Rest and fluids", "doctor_name": "Test"}
        pdf = self.g["_generate_prescription_pdf_bytes"](
            presc, CLINIC, PATIENT, {"name": "Test"},
            {"background": self._letterhead_pdf()}, "A4")
        pages = self._pages_text(pdf)
        self.assertGreaterEqual(len(pages), 2)
        joined = "\n".join(pages)
        for i in (1, 18, 35):  # nothing truncated at 18 medicines
            self.assertIn(f"Medicine {i:02d}", joined)
        self.assertIn("Complaints", joined)
        self.assertIn("Advice", joined)
        for page in pages:
            self.assertIn("CLINIC LETTERHEAD HEADER", page)

    def test_content_stays_below_top_margin(self):
        # Every generated text run (except the letterhead's own header)
        # must start at/below the 42mm top margin.
        from pypdf import PdfReader

        presc = {"date": "2026-12-21", "diagnosis": "Sample",
                 "medicines": [{"name": "Paracetamol", "dosage": "1",
                                "frequency": "BD", "duration": "5 days"}],
                 "doctor_name": "Test"}
        pdf = self.g["_generate_prescription_pdf_bytes"](
            presc, CLINIC, PATIENT, {"name": "Test"},
            {"background": self._letterhead_pdf()}, "A4")
        page = PdfReader(io.BytesIO(pdf)).pages[0]
        ys = []

        def visitor(text, cm, tm, _font, _size):
            if text and text.strip() and "LETTERHEAD" not in text \
                    and "Clinic footer" not in text:
                ys.append(tm[5])

        page.extract_text(visitor_text=visitor)
        self.assertTrue(ys)
        top_limit = float(page.mediabox.height) - 42 * 72 / 25.4 + 6
        self.assertLessEqual(max(ys), top_limit)


if __name__ == "__main__":
    unittest.main()
