"""
Run 1 — Branding Suite Backend Tests
Covers: clinic/settings, clinic/banner, clinic/status, /search, prescription PDF, invoice PDF (themes)
"""
import os
import io
import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL", "").rstrip("/")
assert BASE_URL, "REACT_APP_BACKEND_URL must be set"

DOCTOR = {"email": "doctor@demo.com", "password": "demo123"}
RECEPTIONIST = {"email": "receptionist@demo.com", "password": "demo123"}
PRESC_PATIENT = "pat_6d98a4c60961"


def _login(creds):
    s = requests.Session()
    r = s.post(f"{BASE_URL}/api/auth/login", json=creds, timeout=15)
    assert r.status_code == 200, f"Login failed for {creds['email']}: {r.status_code} {r.text}"
    return s


@pytest.fixture(scope="module")
def doctor_session():
    return _login(DOCTOR)


@pytest.fixture(scope="module")
def receptionist_session():
    return _login(RECEPTIONIST)


@pytest.fixture(scope="module", autouse=True)
def _reset_status_after_module():
    yield
    # Reset clinic status back to open after tests
    try:
        s = _login(DOCTOR)
        s.put(f"{BASE_URL}/api/clinic/status", json={"status": "open"}, timeout=10)
    except Exception:
        pass


# ------------------ clinic/settings ------------------
class TestClinicSettings:
    def test_get_settings_ok(self, doctor_session):
        r = doctor_session.get(f"{BASE_URL}/api/clinic/settings")
        assert r.status_code == 200
        data = r.json()
        assert data.get("clinic_id") == "clinic_demo"

    def test_put_valid_branding(self, doctor_session):
        payload = {
            "primary_color": "#16A34A",
            "tagline": "Care that listens",
            "pdf_theme": "modern",
        }
        r = doctor_session.put(f"{BASE_URL}/api/clinic/settings", json=payload)
        assert r.status_code == 200, r.text
        data = r.json()
        assert data["primary_color"] == "#16A34A"
        assert data["tagline"] == "Care that listens"
        assert data["pdf_theme"] == "modern"

        # Persistence check via GET
        g = doctor_session.get(f"{BASE_URL}/api/clinic/settings").json()
        assert g["primary_color"] == "#16A34A"
        assert g["pdf_theme"] == "modern"

    def test_put_invalid_theme_returns_422(self, doctor_session):
        r = doctor_session.put(f"{BASE_URL}/api/clinic/settings", json={"pdf_theme": "neon"})
        assert r.status_code == 422, r.text


# ------------------ clinic/banner ------------------
def _png_bytes(size_bytes=2048):
    # Minimal valid PNG header + padding
    header = bytes.fromhex("89504E470D0A1A0A0000000D49484452000000010000000108060000001F15C4890000000A49444154789C6300010000000500010D0A2DB40000000049454E44AE426082")
    if size_bytes > len(header):
        return header + b"\0" * (size_bytes - len(header))
    return header


class TestClinicBanner:
    def test_upload_png_ok(self, doctor_session):
        files = {"file": ("banner.png", _png_bytes(3000), "image/png")}
        r = doctor_session.post(f"{BASE_URL}/api/clinic/banner", files=files)
        assert r.status_code == 200, r.text
        assert "file_id" in r.json()

    def test_reject_pdf_400(self, doctor_session):
        files = {"file": ("doc.pdf", b"%PDF-1.4\n%%EOF", "application/pdf")}
        r = doctor_session.post(f"{BASE_URL}/api/clinic/banner", files=files)
        assert r.status_code == 400, r.text

    def test_reject_oversize_413(self, doctor_session):
        big = _png_bytes(11 * 1024 * 1024)  # 11MB
        files = {"file": ("big.png", big, "image/png")}
        r = doctor_session.post(f"{BASE_URL}/api/clinic/banner", files=files)
        assert r.status_code == 413, f"Expected 413, got {r.status_code}"


# ------------------ Invoice PDF themes ------------------
class TestInvoicePDFThemes:
    @pytest.fixture(scope="class")
    def invoice_id(self, doctor_session):
        # Find an existing invoice OR create one
        r = doctor_session.get(f"{BASE_URL}/api/invoices")
        if r.status_code == 200:
            data = r.json()
            invs = data.get("items") if isinstance(data, dict) else data
            if invs:
                return invs[0]["invoice_id"]
        pytest.skip("No invoice available to test PDF")

    @pytest.mark.parametrize("theme", ["classic", "modern", "bold"])
    def test_pdf_returns_pdf_bytes_per_theme(self, doctor_session, invoice_id, theme):
        # Set theme
        doctor_session.put(f"{BASE_URL}/api/clinic/settings", json={"pdf_theme": theme, "primary_color": "#2563EB"})
        r = doctor_session.get(f"{BASE_URL}/api/invoices/{invoice_id}/pdf")
        assert r.status_code == 200, r.text
        assert r.content[:4] == b"%PDF", f"Not a PDF for theme {theme}"
        assert len(r.content) > 500


# ------------------ Prescription PDF ------------------
class TestPrescriptionPDF:
    @pytest.fixture(scope="class")
    def prescription_id(self, doctor_session):
        # Find existing prescription for the seed patient, else create one
        r = doctor_session.get(f"{BASE_URL}/api/prescriptions", params={"patient_id": PRESC_PATIENT})
        if r.status_code == 200 and r.json():
            return r.json()[0]["prescription_id"]
        # Create one
        c = doctor_session.post(f"{BASE_URL}/api/prescriptions", json={
            "patient_id": PRESC_PATIENT,
            "diagnosis": "TEST_Branding Run1",
            "medicines": [{"name": "Paracetamol", "dosage": "500mg", "frequency": "BD", "duration": "3 days"}],
            "notes": "TEST_seed",
        })
        assert c.status_code in (200, 201), c.text
        return c.json()["prescription_id"]

    def test_pdf_returns_pdf_bytes(self, doctor_session, prescription_id):
        r = doctor_session.get(f"{BASE_URL}/api/prescriptions/{prescription_id}/pdf")
        assert r.status_code == 200, r.text
        assert r.content[:4] == b"%PDF"
        assert len(r.content) > 500

    def test_cross_clinic_404(self, prescription_id):
        # Sign up a new clinic and try to download
        import uuid
        email = f"run1_other_{uuid.uuid4().hex[:6]}@example.com"
        s = requests.Session()
        r = s.post(f"{BASE_URL}/api/auth/signup", json={
            "email": email, "password": "TestPass123",
            "name": "Run1 Tester", "clinic_name": f"Run1Clinic_{uuid.uuid4().hex[:4]}",
            "role": "admin",
        })
        assert r.status_code in (200, 201), r.text
        r = s.get(f"{BASE_URL}/api/prescriptions/{prescription_id}/pdf")
        assert r.status_code == 404


# ------------------ Search ------------------
class TestSearch:
    def test_empty_q_rejected(self, doctor_session):
        r = doctor_session.get(f"{BASE_URL}/api/search", params={"q": ""})
        assert r.status_code in (400, 422)

    def test_search_returns_seven_groups(self, doctor_session):
        r = doctor_session.get(f"{BASE_URL}/api/search", params={"q": "a"})
        assert r.status_code == 200, r.text
        data = r.json()
        assert "results" in data and "counts" in data
        keys = {"patients", "doctors", "staff", "appointments", "prescriptions", "invoices", "payments"}
        assert set(data["results"].keys()) == keys
        assert set(data["counts"].keys()) == keys

    def test_case_insensitive(self, doctor_session):
        lower = doctor_session.get(f"{BASE_URL}/api/search", params={"q": "anjali"}).json()
        upper = doctor_session.get(f"{BASE_URL}/api/search", params={"q": "ANJALI"}).json()
        assert lower["counts"] == upper["counts"]

    def test_regex_escape(self, doctor_session):
        # ".*" must not match everything
        r = doctor_session.get(f"{BASE_URL}/api/search", params={"q": ".*"})
        assert r.status_code == 200
        data = r.json()
        total = sum(data["counts"].values())
        # Should be 0 or near-zero — unless someone literally has ".*" in their name
        assert total < 5, f"Regex not escaped — got {total} hits for '.*'"

    def test_cross_clinic_isolation(self, doctor_session):
        # Get a patient name from clinic_demo
        pats_resp = doctor_session.get(f"{BASE_URL}/api/patients").json()
        pats = pats_resp.get("items") if isinstance(pats_resp, dict) else pats_resp
        if not pats:
            pytest.skip("No patients in clinic_demo")
        # Pick a non-TEST_ patient if possible for stable matching
        target_name = next((p["name"] for p in pats if not p["name"].startswith("TEST_")), pats[0]["name"])
        # Verify own clinic finds them
        r1 = doctor_session.get(f"{BASE_URL}/api/search", params={"q": target_name[:6]})
        assert r1.status_code == 200
        assert r1.json()["counts"]["patients"] >= 1

        # Sign up to fresh clinic
        import uuid
        email = f"run1_iso_{uuid.uuid4().hex[:6]}@example.com"
        s = requests.Session()
        r = s.post(f"{BASE_URL}/api/auth/signup", json={
            "email": email, "password": "TestPass123",
            "name": "Iso Tester", "clinic_name": f"IsoClinic_{uuid.uuid4().hex[:4]}",
            "role": "admin",
        })
        assert r.status_code in (200, 201)
        r2 = s.get(f"{BASE_URL}/api/search", params={"q": target_name[:6]})
        assert r2.status_code == 200
        # The new clinic should not find the patient
        names = [p.get("name", "") for p in r2.json()["results"]["patients"]]
        assert target_name not in names, f"Cross-clinic leak: {target_name} found in new clinic"


# ------------------ Clinic Status ------------------
class TestClinicStatus:
    def test_receptionist_403(self, receptionist_session):
        r = receptionist_session.put(f"{BASE_URL}/api/clinic/status", json={"status": "closed"})
        assert r.status_code == 403

    def test_set_closed_no_notify(self, doctor_session):
        r = doctor_session.put(f"{BASE_URL}/api/clinic/status", json={
            "status": "closed",
            "status_message": "TEST_lunch",
            "status_until": "2026-12-31",
            "notify_patients": False,
        })
        assert r.status_code == 200, r.text
        data = r.json()
        assert data["status"] == "closed"
        c = data.get("clinic") or {}
        assert c.get("status") == "closed"
        assert c.get("status_message") == "TEST_lunch"
        assert c.get("status_until") == "2026-12-31"
        assert c.get("status_changed_at")
        # notified/failed must be 0 when not notifying
        assert data.get("notified", 0) == 0
        assert data.get("failed", 0) == 0

    def test_open_skips_notify(self, doctor_session):
        r = doctor_session.put(f"{BASE_URL}/api/clinic/status", json={
            "status": "open",
            "notify_patients": True,  # should be ignored for 'open'
        })
        assert r.status_code == 200
        data = r.json()
        assert data["status"] == "open"
        # No warning should appear because notify path is bypassed for 'open'
        assert "warning" not in data or data.get("notified", 0) == 0

    def test_holiday_with_notify_unconfigured_returns_warning(self, doctor_session):
        r = doctor_session.put(f"{BASE_URL}/api/clinic/status", json={
            "status": "holiday",
            "status_message": "TEST_diwali",
            "status_until": "2026-01-15",
            "notify_patients": True,
        })
        assert r.status_code == 200, r.text
        data = r.json()
        # Either MSG91 not configured (warning) or configured (notified/failed shape)
        assert ("warning" in data) or ("notified" in data and "failed" in data)
        # Affected count should be present when warning path
        if "warning" in data:
            assert "affected_count" in data

    def test_invalid_status_422(self, doctor_session):
        r = doctor_session.put(f"{BASE_URL}/api/clinic/status", json={"status": "snowday"})
        assert r.status_code == 422


# ------------------ Regression: Phase A+B ------------------
class TestPhaseRegression:
    def test_doctors(self, doctor_session):
        assert doctor_session.get(f"{BASE_URL}/api/doctors").status_code == 200

    def test_queue_today(self, doctor_session):
        assert doctor_session.get(f"{BASE_URL}/api/queue/today").status_code == 200

    def test_reports_doctors(self, doctor_session):
        assert doctor_session.get(f"{BASE_URL}/api/reports/doctors").status_code == 200

    def test_slots(self, doctor_session):
        # Use any doctor_id
        docs = doctor_session.get(f"{BASE_URL}/api/doctors").json()
        if not docs:
            pytest.skip("No doctors")
        did = docs[0]["user_id"]
        r = doctor_session.get(f"{BASE_URL}/api/slots", params={"doctor_id": did, "date": "2026-02-15"})
        assert r.status_code == 200

    def test_schedules(self, doctor_session):
        docs = doctor_session.get(f"{BASE_URL}/api/doctors").json()
        if not docs:
            pytest.skip("No doctors")
        did = docs[0]["user_id"]
        assert doctor_session.get(f"{BASE_URL}/api/schedules/{did}").status_code == 200
