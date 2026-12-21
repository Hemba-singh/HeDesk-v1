"""Letterhead only: no document-template upload option in clinic UI/print paths."""
import pathlib
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[2]


def read(rel):
    return (ROOT / rel).read_text()


class TestLetterheadOnly(unittest.TestCase):
    def test_settings_has_no_document_upload_card(self):
        s = read("frontend/src/pages/Settings.jsx")
        self.assertNotIn("templates-shortcut-card", s)
        self.assertNotIn("Upload your own .docx", s)
        self.assertIn('data-testid="letterhead-card"', s)
        self.assertIn("v2026-12-21.4", s)

    def test_templates_route_redirects_to_settings(self):
        s = read("frontend/src/App.js")
        self.assertNotIn("DocumentTemplates", s)
        self.assertIn(
            '<Route path="/settings/templates" element={<Navigate to="/settings" replace />} />',
            s,
        )

    def test_print_paths_ignore_custom_templates(self):
        for rel in ("backend/routes/billing.py", "backend/routes/prescriptions.py"):
            self.assertNotIn("get_default_template_for", read(rel), rel)


if __name__ == "__main__":
    unittest.main()
