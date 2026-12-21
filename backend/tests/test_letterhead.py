"""Letterhead for invoice/bill/prescription: static + PDF generation tests."""
import io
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
    """Exec only the letterhead/PDF section of billing.py (no DB imports)."""
    src = read("backend/routes/billing.py")
    src = src[src.index("def _theme_for"):src.index('@api_router.get("/clinic/letterhead/preview")')]
    g = {"re": re, "io": io, "Optional": Optional}
    exec(src, g)
    return g


class LetterheadStatic(unittest.TestCase):
    def test_model_fields(self):
        t = read("backend/core.py")
        for f in ("secondary_color", "letterhead_header_file_id",
                  "letterhead_footer_file_id", "signature_file_id",
                  "letterhead_header_text", "letterhead_footer_text",
                  'document_page_size: Optional[Literal["A4", "A5"]]',
                  "letterhead_enabled"):
            self.assertIn(f, t)

    def test_upload_remove_endpoints_and_validation(self):
        t = read("backend/routes/clinic.py")
        self.assertIn('@api_router.post("/clinic/letterhead/{asset}")', t)
        self.assertIn('@api_router.delete("/clinic/letterhead/{asset}")', t)
        self.assertIn('"header": ("letterhead_header"', t)
        self.assertIn('"signature": ("signature"', t)
        # pointer ownership + hex color validation
        self.assertIn('("signature_file_id", "signature")', t)
        self.assertIn("must be a hex color", t)

    def test_public_files_only_when_referenced(self):
        t = read("backend/routes/seed.py")
        self.assertIn('"letterhead_header": "letterhead_header_file_id"', t)
        self.assertIn('"signature": "signature_file_id"', t)
        self.assertIn("kind_field[kind]: file_id", t)

    def test_pdfs_load_letterhead_everywhere(self):
        b = read("backend/routes/billing.py")
        self.assertGreaterEqual(b.count("images = await _load_letterhead_images(clinic)"), 3)
        self.assertIn('@api_router.get("/clinic/letterhead/preview")', b)
        p = read("backend/routes/prescriptions.py")
        self.assertEqual(p.count("images = await _load_letterhead_images(clinic)"), 2)

    def test_settings_ui(self):
        t = read("frontend/src/pages/Settings.jsx")
        for tid in ("letterhead-card", "letterhead-${asset}-upload-btn",
                    "letterhead-${asset}-remove-btn",
                    "letterhead-live-preview", "letterhead-preview-pdf-btn",
                    "letterhead-pagesize-${size}", "letterhead-secondary-color"):
            self.assertIn(tid, t)

    def test_print_views(self):
        rx = read("frontend/src/components/PrescriptionView.jsx")
        self.assertIn("letterhead_header_file_id", rx)
        self.assertIn("@page { size: ${pageSize}", rx)
        inv = read("frontend/src/pages/PublicInvoice.jsx")
        self.assertIn("letterhead_header_file_id", inv)
        self.assertIn("signature_file_id", inv)


class LetterheadPdf(unittest.TestCase):
    def test_invoice_and_rx_a4_a5_with_images(self):
        try:
            import reportlab  # noqa: F401
        except ImportError:
            self.skipTest("reportlab not installed")
        g = _pdf_helpers()
        clinic = {"name": "Test Clinic", "address": "Imphal", "phone": "123",
                  "primary_color": "#2563EB", "secondary_color": "#F59E0B",
                  "letterhead_footer_text": "Open Mon-Sat"}
        imgs = {"header": _png(800, 120, (37, 99, 235)),
                "footer": _png(800, 60, (245, 158, 11)),
                "signature": _png(200, 60, (0, 0, 0)),
                "logo": _png(80, 80, (16, 185, 129))}
        inv = {"invoice_id": "inv_1234567890", "amount": 600, "status": "unpaid",
               "balance_due": 200, "created_at": "2026-12-21",
               "items": [{"description": "Consult", "amount": 600}]}
        rx = {"date": "2026-12-21", "diagnosis": "Fever",
              "medicines": [{"name": "Para", "dosage": "1", "frequency": "BD",
                             "duration": "5d", "instructions": "food"}],
              "doctor_name": "A"}
        expected = {"A4": b"595.2756 841.8898", "A5": b"419.5276 595.2756"}
        for size, box in expected.items():
            for pdf in (g["_generate_invoice_pdf_bytes"](inv, clinic, {"name": "P"}, None, imgs, size),
                        g["_generate_prescription_pdf_bytes"](rx, clinic, {"name": "P"}, {"name": "A"}, imgs, size),
                        g["_generate_invoice_pdf_bytes"](inv, clinic, {"name": "P"}, None, {}, size)):
                self.assertTrue(pdf.startswith(b"%PDF"))
                self.assertIn(box, pdf)


if __name__ == "__main__":
    unittest.main()
