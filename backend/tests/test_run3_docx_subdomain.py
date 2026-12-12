"""
Run 3 — DOCX exports, subdomain microsite routing logic, MSG91 closure affected_count.

Covers:
  - GET /api/invoices/{id}/docx (auth + content + role + cross-clinic)
  - GET /api/prescriptions/{id}/docx (auth + content + role + cross-clinic)
  - DOCX honors clinic primary_color in document.xml
  - PUT /api/clinic/status returns affected_count even when MSG91 unconfigured
  - Regression: auth + clinic settings + slug + microsite + search still work
"""
import io
import os
import re
import zipfile

import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
API = f"{BASE_URL}/api"

DOC = ("doctor@demo.com", "demo123")
RCP = ("receptionist@demo.com", "demo123")
SUP = ("superadmin@hedesk.com", "admin123")

DOCX_MIME = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


def _login(email, password):
    s = requests.Session()
    r = s.post(f"{API}/auth/login", json={"email": email, "password": password}, timeout=15)
    assert r.status_code == 200, f"login failed for {email}: {r.status_code} {r.text}"
    return s


@pytest.fixture(scope="module")
def doctor_session():
    return _login(*DOC)


@pytest.fixture(scope="module")
def receptionist_session():
    return _login(*RCP)


@pytest.fixture(scope="module")
def super_session():
    return _login(*SUP)


@pytest.fixture(scope="module")
def existing_invoice_id(doctor_session):
    r = doctor_session.get(f"{API}/invoices?limit=1", timeout=15)
    assert r.status_code == 200, r.text
    items = r.json() if isinstance(r.json(), list) else r.json().get("items", [])
    if not items:
        pytest.skip("No invoice exists in demo clinic")
    inv = items[0]
    return inv.get("invoice_id") or inv.get("id")


@pytest.fixture(scope="module")
def existing_prescription_id(doctor_session):
    r = doctor_session.get(f"{API}/prescriptions?limit=1", timeout=15)
    assert r.status_code == 200, r.text
    items = r.json() if isinstance(r.json(), list) else r.json().get("items", [])
    if not items:
        pytest.skip("No prescription exists in demo clinic")
    p = items[0]
    return p.get("prescription_id") or p.get("id")


# ---------------- Invoice DOCX ----------------
class TestInvoiceDocx:
    def test_doctor_can_download_invoice_docx(self, doctor_session, existing_invoice_id):
        r = doctor_session.get(f"{API}/invoices/{existing_invoice_id}/docx", timeout=30)
        assert r.status_code == 200, r.text
        assert r.headers.get("content-type", "").startswith(DOCX_MIME)
        body = r.content
        assert body[:2] == b"PK", "DOCX must start with PK zip signature"
        with zipfile.ZipFile(io.BytesIO(body)) as zf:
            names = zf.namelist()
            assert "[Content_Types].xml" in names, "DOCX missing [Content_Types].xml"
            assert "word/document.xml" in names

    def test_receptionist_can_download_invoice_docx(self, receptionist_session, existing_invoice_id):
        """Reception hands the bill to the patient, so it can download it too."""
        r = receptionist_session.get(f"{API}/invoices/{existing_invoice_id}/docx", timeout=15)
        assert r.status_code == 200, f"expected 200 for receptionist, got {r.status_code}"

    def test_cross_clinic_invoice_docx_404(self, super_session, existing_invoice_id):
        # super_admin has clinic_id='super' so the per-clinic filter returns 404
        r = super_session.get(f"{API}/invoices/{existing_invoice_id}/docx", timeout=15)
        assert r.status_code == 404


# ---------------- Prescription DOCX ----------------
class TestPrescriptionDocx:
    def test_doctor_can_download_rx_docx(self, doctor_session, existing_prescription_id):
        r = doctor_session.get(f"{API}/prescriptions/{existing_prescription_id}/docx", timeout=30)
        assert r.status_code == 200, r.text
        assert r.headers.get("content-type", "").startswith(DOCX_MIME)
        body = r.content
        assert body[:2] == b"PK"
        with zipfile.ZipFile(io.BytesIO(body)) as zf:
            assert "[Content_Types].xml" in zf.namelist()
            doc_xml = zf.read("word/document.xml").decode("utf-8", errors="ignore")
        # Verify some medicine or patient details are present
        # Fetch prescription details to compare
        det = doctor_session.get(f"{API}/prescriptions/{existing_prescription_id}", timeout=15)
        if det.status_code == 200:
            data = det.json()
            patient_name = data.get("patient_name") or ""
            meds = data.get("medicines") or []
            if patient_name:
                assert patient_name.split()[0] in doc_xml, "patient name fragment not in document.xml"
            if meds and meds[0].get("name"):
                assert meds[0]["name"][:5] in doc_xml, "first medicine name not in docx"

    def test_receptionist_can_download_rx_docx(self, receptionist_session, existing_prescription_id):
        # uses get_current_user -> any clinic member allowed
        r = receptionist_session.get(f"{API}/prescriptions/{existing_prescription_id}/docx", timeout=30)
        assert r.status_code == 200
        assert r.content[:2] == b"PK"

    def test_cross_clinic_rx_docx_404(self, super_session, existing_prescription_id):
        r = super_session.get(f"{API}/prescriptions/{existing_prescription_id}/docx", timeout=15)
        assert r.status_code == 404


# ---------------- Primary color honoring ----------------
class TestDocxPrimaryColor:
    def test_invoice_docx_uses_clinic_primary_color(self, doctor_session, existing_invoice_id):
        # 1. Set unique primary color
        unique_hex = "#A1B2C3"
        r = doctor_session.put(
            f"{API}/clinic/settings",
            json={"primary_color": unique_hex},
            timeout=15,
        )
        assert r.status_code == 200, r.text

        # 2. Download DOCX & inspect document.xml for w:color = "A1B2C3"
        r = doctor_session.get(f"{API}/invoices/{existing_invoice_id}/docx", timeout=30)
        assert r.status_code == 200
        with zipfile.ZipFile(io.BytesIO(r.content)) as zf:
            doc_xml = zf.read("word/document.xml").decode("utf-8", errors="ignore")
        # python-docx writes color as <w:color w:val="A1B2C3"/>
        assert re.search(r'w:color[^>]*w:val="A1B2C3"', doc_xml, re.IGNORECASE), \
            "DOCX document.xml does not contain primary color A1B2C3"

    def test_rx_docx_uses_clinic_primary_color(self, doctor_session, existing_prescription_id):
        unique_hex = "#7E22CE"
        r = doctor_session.put(
            f"{API}/clinic/settings",
            json={"primary_color": unique_hex},
            timeout=15,
        )
        assert r.status_code == 200
        r = doctor_session.get(f"{API}/prescriptions/{existing_prescription_id}/docx", timeout=30)
        assert r.status_code == 200
        with zipfile.ZipFile(io.BytesIO(r.content)) as zf:
            doc_xml = zf.read("word/document.xml").decode("utf-8", errors="ignore")
        assert re.search(r'w:color[^>]*w:val="7E22CE"', doc_xml, re.IGNORECASE), \
            "Rx DOCX missing custom primary color"


# ---------------- Clinic status affected_count ----------------
class TestClinicStatusAffectedCount:
    def test_status_open_returns_affected_count_zero(self, doctor_session):
        r = doctor_session.put(
            f"{API}/clinic/status",
            json={"status": "open", "notify_patients": False},
            timeout=15,
        )
        assert r.status_code == 200, r.text
        data = r.json()
        assert "affected_count" in data, "affected_count missing on open"
        assert data["affected_count"] == 0

    def test_status_closed_notify_patients_returns_affected_count(self, doctor_session):
        # MSG91 expected unconfigured -> warning + affected_count + notified:0
        r = doctor_session.put(
            f"{API}/clinic/status",
            json={"status": "closed", "notify_patients": True, "status_message": "TEST closure"},
            timeout=15,
        )
        assert r.status_code == 200, r.text
        data = r.json()
        assert "affected_count" in data, "affected_count missing in success path"
        assert isinstance(data["affected_count"], int)
        assert data.get("notified") == 0
        # Warning may or may not be present depending on MSG91 configuration
        if "warning" in data:
            assert "MSG91" in data["warning"]
        # restore to open
        doctor_session.put(f"{API}/clinic/status",
                           json={"status": "open", "notify_patients": False}, timeout=15)


# ---------------- Regression smoke ----------------
class TestRegression:
    def test_me(self, doctor_session):
        r = doctor_session.get(f"{API}/auth/me", timeout=10)
        assert r.status_code == 200
        assert r.json().get("role") == "doctor"

    def test_microsite_public(self):
        r = requests.get(f"{API}/public/clinic/sanathoi", timeout=15)
        assert r.status_code == 200, r.text
        data = r.json()
        assert data.get("slug") == "sanathoi"

    def test_search(self, doctor_session):
        r = doctor_session.get(f"{API}/search?q=a", timeout=15)
        assert r.status_code == 200

    def test_invoice_pdf_still_works(self, doctor_session, existing_invoice_id):
        r = doctor_session.get(f"{API}/invoices/{existing_invoice_id}/pdf", timeout=30)
        assert r.status_code == 200
        assert r.content[:4] == b"%PDF"

    def test_rx_pdf_still_works(self, doctor_session, existing_prescription_id):
        r = doctor_session.get(f"{API}/prescriptions/{existing_prescription_id}/pdf", timeout=30)
        assert r.status_code == 200
        assert r.content[:4] == b"%PDF"
