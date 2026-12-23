"""Custom HTML/CSS/JS microsite mode: bounds + sandboxed render wiring."""
import pathlib
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[2]


def read(rel):
    return (ROOT / rel).read_text()


def sanitize(raw):
    src = read("backend/core.py")
    start = src.index("_MICROSITE_DAYS")
    end = src.index("class ClinicSettingsUpdate")
    ns = {"re": __import__("re")}
    exec(src[start:end], ns)
    return ns["sanitize_microsite"](raw)


class SanitizeCustomCode(unittest.TestCase):
    def test_custom_mode_and_code_preserved_bounded(self):
        out = sanitize({
            "content_mode": "custom",
            "custom_html": "<h1>{{CLINIC_NAME}}</h1>" + "x" * 200000,
            "custom_css": ".a{color:red}" + "y" * 100000,
            "custom_js": "console.log(1)" + "z" * 100000,
        })
        self.assertEqual(out["content_mode"], "custom")
        self.assertEqual(len(out["custom_html"]), 100000)
        self.assertEqual(len(out["custom_css"]), 50000)
        self.assertEqual(len(out["custom_js"]), 50000)

    def test_unknown_mode_defaults_builder_and_non_string_code_dropped(self):
        out = sanitize({"content_mode": "evil", "custom_html": 123,
                        "custom_css": None, "custom_js": ["x"]})
        self.assertEqual(out["content_mode"], "builder")
        self.assertEqual(out["custom_html"], "")
        self.assertEqual(out["custom_css"], "")
        self.assertEqual(out["custom_js"], "")

    def test_model_limits(self):
        core = read("backend/core.py")
        self.assertIn('content_mode: Literal["builder", "custom"]', core)
        self.assertIn('custom_html: str = Field(default="", max_length=100000)', core)
        self.assertIn('custom_css: str = Field(default="", max_length=50000)', core)
        self.assertIn('custom_js: str = Field(default="", max_length=50000)', core)


class SandboxedRender(unittest.TestCase):
    def test_iframe_sandbox_allow_scripts_only(self):
        frame = read("frontend/src/components/CustomMicrositeFrame.jsx")
        self.assertIn('sandbox="allow-scripts"', frame)
        self.assertNotIn("allow-same-origin", frame.replace(
            "no allow-same-origin", "").replace("omits allow-same-origin", ""))
        self.assertNotIn("allow-top-navigation", frame.replace(
            "top-navigation / forms", ""))
        self.assertIn("Content-Security-Policy", frame)
        self.assertIn("default-src 'none'", frame)
        self.assertIn("referrerPolicy=\"no-referrer\"", frame)
        # Closing-tag breakout neutralised; placeholders escaped.
        self.assertIn(r"replace(/<\/script/gi", frame)
        self.assertIn(r"replace(/<\/style/gi", frame)
        self.assertIn("escapeHtml(values[key])", frame)
        for token in ("CLINIC_NAME", "BOOKING_URL", "WHATSAPP_URL"):
            self.assertIn(token, frame)

    def test_editor_toggle_preview_and_home_render(self):
        editor = read("frontend/src/components/MicrositeEditor.jsx")
        for marker in ("microsite-mode-builder", "microsite-mode-custom",
                       "custom_html", "custom_css", "custom_js",
                       "CUSTOM_LIMITS", "CustomMicrositeFrame",
                       "Insert starter template"):
            self.assertIn(marker, editor)
        home = read("frontend/src/pages/microsite/MicrositeHome.jsx")
        self.assertIn('m.content_mode === "custom"', home)
        self.assertIn("CustomMicrositeFrame", home)
        # Custom code must never be injected into the app DOM.
        self.assertNotIn("dangerouslySetInnerHTML", home)
        self.assertNotIn("dangerouslySetInnerHTML", editor)


if __name__ == "__main__":
    unittest.main()
