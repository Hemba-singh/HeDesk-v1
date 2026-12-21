"""Clinic microsite full landing page: editable content, gallery, SEO."""
import pathlib
import sys
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))


def read(rel):
    return (ROOT / rel).read_text()


class SanitizeMicrosite(unittest.TestCase):
    def test_bounds_and_safety(self):
        # Importing core needs env/deps; extract the pure function instead.
        src = read("backend/core.py")
        start = src.index("_MICROSITE_DAYS")
        end = src.index("class ClinicSettingsUpdate")
        ns = {"re": __import__("re")}
        exec(src[start:end], ns)
        out = ns["sanitize_microsite"]({
            "hero_title": "  Care  ",
            "email": "not-an-email",
            "whatsapp": "+91 98765-43210",
            "services": [{"title": "RCT", "description": "x", "price_label": "₹1"},
                         {"title": ""}] * 30,
            "testimonials": [{"name": "A", "text": "Great", "rating": 9},
                             {"name": "", "text": "x"}],
            "gallery_file_ids": ["abc12345", "abc12345", "../evil", "ok_id-99"],
            "timings": {"monday": "9-8", "funday": "x"},
            "map_url": "javascript:alert(1)",
            "instagram_url": "https://instagram.com/clinic",
            "show_gallery": False,
        })
        self.assertEqual(out["hero_title"], "Care")
        self.assertEqual(out["email"], "")
        self.assertEqual(out["whatsapp"], "+919876543210")
        self.assertLessEqual(len(out["services"]), 24)
        self.assertEqual(out["testimonials"][0]["rating"], 5)
        self.assertEqual(out["gallery_file_ids"], ["abc12345", "ok_id-99"])
        self.assertEqual(out["timings"], {"monday": "9-8"})
        self.assertEqual(out["map_url"], "")
        self.assertTrue(out["instagram_url"].startswith("https://"))
        self.assertFalse(out["show_gallery"])
        self.assertTrue(out["show_services"])


class Wiring(unittest.TestCase):
    def test_backend(self):
        core = read("backend/core.py")
        self.assertIn("class MicrositeSettings", core)
        self.assertIn("microsite: Optional[MicrositeSettings]", core)
        clinic = read("backend/routes/clinic.py")
        self.assertIn('"/clinic/microsite/gallery"', clinic)
        self.assertIn("sanitize_microsite(updates[\"microsite\"])", clinic)
        micro = read("backend/routes/microsite.py")
        self.assertIn('"microsite": sanitize_microsite', micro)
        self.assertIn("_derived_timings", micro)
        self.assertIn('"specialty": 1', micro)
        seed = read("backend/routes/seed.py")
        self.assertIn('"microsite_gallery"', seed)
        self.assertIn("microsite.gallery_file_ids", seed)

    def test_frontend_landing_sections(self):
        home = read("frontend/src/pages/microsite/MicrositeHome.jsx")
        for marker in ('id="services"', 'id="doctors"', 'id="gallery"',
                       'id="testimonials"', 'id="visit"', "whatsappLink",
                       "mapEmbedUrl", "TimingsList", "/book"):
            self.assertIn(marker, home)
        layout = read("frontend/src/pages/microsite/MicrositeLayout.jsx")
        for marker in ("og:title", "canonical", "MedicalClinic", "seo_title"):
            self.assertIn(marker, layout)
        editor = read("frontend/src/components/MicrositeEditor.jsx")
        for marker in ("hero_title", "services", "testimonials", "timings",
                       "gallery", "seo_description", "show_map"):
            self.assertIn(marker, editor)
        settings = read("frontend/src/pages/Settings.jsx")
        self.assertIn("MicrositeEditor", settings)


if __name__ == "__main__":
    unittest.main()
