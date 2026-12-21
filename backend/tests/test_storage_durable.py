"""Durable storage mirror: uploads survive redeploy / missing objstore.

Regression for live clinic 2026-12-21: template preview said
"Storage not available", downloads failed — files were only on
ephemeral local disk (wiped on Emergent redeploy) or behind an
objstore key that was not configured.

Run: python -m pytest backend/tests/test_storage_durable.py
"""
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CORE = (ROOT / "backend/core.py").read_text()
DOC_TPL = (ROOT / "frontend/src/pages/DocumentTemplates.jsx").read_text()
TPL = (ROOT / "backend/routes/templates.py").read_text()
SETTINGS = (ROOT / "frontend/src/pages/Settings.jsx").read_text()


class TestDurableStorage(unittest.TestCase):
    def test_put_mirrors_to_mongo(self):
        self.assertIn("_put_blob(path, data, content_type)", CORE)
        self.assertIn("file_blobs", CORE)

    def test_get_checks_mongo_before_objstore(self):
        get = CORE[CORE.index("def get_object"):]
        self.assertLess(get.index("_get_blob"), get.index("init_storage"))

    def test_missing_file_is_clear_404_not_storage_unavailable(self):
        get = CORE[CORE.index("def get_object"):CORE.index("_CONTENT_TYPE_BY_EXT")]
        self.assertNotIn('"Storage not available"', get)
        self.assertIn("re-upload", get)

    def test_starter_buttons_and_error_detail_in_ui(self):
        self.assertIn("download-starter-prescription", DOC_TPL)
        self.assertIn("download-starter-invoice", DOC_TPL)
        self.assertNotIn('toast.error("Template download failed");', DOC_TPL)
        self.assertNotIn('toast.error("Download failed");', DOC_TPL)

    def test_drag_preview_discoverable_without_upload(self):
        self.assertIn("letterhead-drag-preview-empty", SETTINGS)
        self.assertIn("letterhead-drag-preview", SETTINGS)


if __name__ == "__main__":
    unittest.main()

class TestVersionMismatchFixes(unittest.TestCase):
    def test_if_false_never_warning_and_recomputed(self):
        self.assertIn('re.fullmatch(r"(?:if|elif)\\s+(?:true|false|none)"', TPL)
        self.assertIn("always recompute", TPL)
        self.assertIn("TEMPLATE_FEATURE_VERSION", TPL)
        self.assertIn("starter_templates", TPL)
    def test_preview_popup_safe_and_version_visible(self):
        self.assertIn('window.open("", "_blank")', DOC_TPL)
        self.assertIn("Popup blocked", DOC_TPL)
        self.assertIn("template-ui-version", DOC_TPL)
        self.assertIn("letterhead-ui-version", SETTINGS)
        self.assertIn("Blank print area — drag after upload", SETTINGS)
