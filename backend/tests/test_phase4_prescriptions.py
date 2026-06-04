"""Phase 4 Prescription endpoint tests."""
import os
import time
import pytest
import requests

def _read_frontend_env():
    try:
        with open("/app/frontend/.env") as f:
            for line in f:
                if line.startswith("REACT_APP_BACKEND_URL="):
                    return line.split("=", 1)[1].strip()
    except Exception:
        return None
    return None


BASE = (os.environ.get("REACT_APP_BACKEND_URL") or _read_frontend_env()).rstrip("/")
API = f"{BASE}/api"

DOC = ("doctor@demo.com", "demo123")
RECEP = ("receptionist@demo.com", "demo123")


def _login(email, password):
    s = requests.Session()
    r = s.post(f"{API}/auth/login", json={"email": email, "password": password}, timeout=30)
    assert r.status_code == 200, f"login failed {email}: {r.status_code} {r.text}"
    return s


@pytest.fixture(scope="session")
def doc_s():
    return _login(*DOC)


@pytest.fixture(scope="session")
def recep_s():
    return _login(*RECEP)


@pytest.fixture(scope="session")
def patient_id(doc_s):
    # Use an existing or create a fresh patient
    pl = doc_s.get(f"{API}/patients", timeout=30).json()
    items = pl.get("items") if isinstance(pl, dict) else pl
    if items:
        return items[0]["patient_id"]
    r = doc_s.post(f"{API}/patients", json={
        "name": "TEST Rx Patient", "age": 35, "gender": "M", "phone": "9000000001"
    }, timeout=30)
    assert r.status_code == 200, r.text
    return r.json()["patient_id"]


class TestPrescriptionsCRUD:
    rx_id = None
    share_token = None

    def test_create_prescription_success(self, doc_s, patient_id):
        payload = {
            "patient_id": patient_id,
            "diagnosis": "TEST Viral fever",
            "medicines": [
                {"name": "Paracetamol", "dosage": "500mg", "frequency": "1-0-1", "duration": "5 days", "instructions": "After food"},
                {"name": "Cetirizine", "dosage": "10mg", "frequency": "0-0-1", "duration": "3 days", "instructions": "At bedtime"},
            ],
            "notes": "Drink fluids",
        }
        r = doc_s.post(f"{API}/prescriptions", json=payload, timeout=30)
        assert r.status_code == 200, r.text
        d = r.json()
        for k in ["prescription_id", "doctor_id", "doctor_name", "date", "share_token", "created_at", "clinic_id", "patient_id", "medicines"]:
            assert k in d, f"missing {k}"
        assert d["patient_id"] == patient_id
        assert len(d["medicines"]) == 2
        assert d["medicines"][0]["name"] == "Paracetamol"
        TestPrescriptionsCRUD.rx_id = d["prescription_id"]
        TestPrescriptionsCRUD.share_token = d["share_token"]

    def test_create_prescription_invalid_patient_404(self, doc_s):
        r = doc_s.post(f"{API}/prescriptions", json={
            "patient_id": "pat_does_not_exist",
            "diagnosis": "x",
            "medicines": [{"name": "X", "dosage": "1", "frequency": "1-0-1", "duration": "1d", "instructions": ""}],
        }, timeout=30)
        assert r.status_code == 404

    def test_create_prescription_invalid_appointment_404(self, doc_s, patient_id):
        r = doc_s.post(f"{API}/prescriptions", json={
            "patient_id": patient_id,
            "appointment_id": "apt_does_not_exist",
            "diagnosis": "x",
            "medicines": [{"name": "X", "dosage": "1", "frequency": "1-0-1", "duration": "1d", "instructions": ""}],
        }, timeout=30)
        assert r.status_code == 404

    def test_list_prescriptions_filtered_by_patient(self, doc_s, patient_id):
        r = doc_s.get(f"{API}/prescriptions", params={"patient_id": patient_id}, timeout=30)
        assert r.status_code == 200, r.text
        items = r.json()
        assert isinstance(items, list)
        assert len(items) >= 1
        for it in items:
            assert it["patient_id"] == patient_id
        # sorted desc by created_at
        if len(items) >= 2:
            assert items[0]["created_at"] >= items[1]["created_at"]

    def test_get_prescription_by_id(self, doc_s):
        assert TestPrescriptionsCRUD.rx_id
        r = doc_s.get(f"{API}/prescriptions/{TestPrescriptionsCRUD.rx_id}", timeout=30)
        assert r.status_code == 200
        d = r.json()
        assert d["prescription_id"] == TestPrescriptionsCRUD.rx_id
        assert d["diagnosis"] == "TEST Viral fever"

    def test_patient_detail_includes_prescriptions(self, doc_s, patient_id):
        r = doc_s.get(f"{API}/patients/{patient_id}", timeout=30)
        assert r.status_code == 200
        d = r.json()
        assert "prescriptions" in d
        assert "visits" in d
        ids = [p["prescription_id"] for p in d["prescriptions"]]
        assert TestPrescriptionsCRUD.rx_id in ids

    def test_update_prescription_doctor(self, doc_s):
        rid = TestPrescriptionsCRUD.rx_id
        assert rid
        r = doc_s.put(f"{API}/prescriptions/{rid}", json={
            "diagnosis": "TEST Updated diagnosis",
            "notes": "Updated notes",
        }, timeout=30)
        assert r.status_code == 200, r.text
        d = r.json()
        assert d["diagnosis"] == "TEST Updated diagnosis"
        assert d["notes"] == "Updated notes"
        # GET verify
        g = doc_s.get(f"{API}/prescriptions/{rid}", timeout=30).json()
        assert g["diagnosis"] == "TEST Updated diagnosis"

    def test_update_prescription_medicines(self, doc_s):
        rid = TestPrescriptionsCRUD.rx_id
        new_meds = [{"name": "Ibuprofen", "dosage": "400mg", "frequency": "1-1-1", "duration": "2 days", "instructions": "After food"}]
        r = doc_s.put(f"{API}/prescriptions/{rid}", json={"medicines": new_meds}, timeout=30)
        assert r.status_code == 200, r.text
        assert len(r.json()["medicines"]) == 1
        assert r.json()["medicines"][0]["name"] == "Ibuprofen"

    def test_public_prescription_no_auth(self):
        token = TestPrescriptionsCRUD.share_token
        assert token
        # use a fresh requests (no auth)
        r = requests.get(f"{API}/public/prescription/{token}", timeout=30)
        assert r.status_code == 200, r.text
        d = r.json()
        assert "prescription" in d and "clinic" in d
        assert d["prescription"]["prescription_id"] == TestPrescriptionsCRUD.rx_id
        for k in ["name", "address", "phone", "license_number"]:
            assert k in d["clinic"]

    def test_public_prescription_invalid_token_404(self):
        r = requests.get(f"{API}/public/prescription/notarealtoken123", timeout=30)
        assert r.status_code == 404

    def test_delete_receptionist_forbidden(self, recep_s):
        rid = TestPrescriptionsCRUD.rx_id
        r = recep_s.delete(f"{API}/prescriptions/{rid}", timeout=30)
        assert r.status_code == 403, f"expected 403, got {r.status_code} {r.text}"

    def test_delete_doctor_allowed(self, doc_s):
        rid = TestPrescriptionsCRUD.rx_id
        r = doc_s.delete(f"{API}/prescriptions/{rid}", timeout=30)
        assert r.status_code == 200, r.text
        # GET 404
        g = doc_s.get(f"{API}/prescriptions/{rid}", timeout=30)
        assert g.status_code == 404


class TestMultiTenantIsolation:
    """Indirect check — receptionist (different role, same clinic) can list but not delete.
    Cross-clinic isolation enforced via clinic_filter in every endpoint."""

    def test_receptionist_can_list_same_clinic(self, recep_s, patient_id):
        # Create a fresh rx as doctor first
        sdoc = _login(*DOC)
        r = sdoc.post(f"{API}/prescriptions", json={
            "patient_id": patient_id,
            "diagnosis": "TEST tenant",
            "medicines": [{"name": "X", "dosage": "1", "frequency": "1-0-1", "duration": "1d", "instructions": ""}],
        }, timeout=30)
        assert r.status_code == 200
        rid = r.json()["prescription_id"]
        # Receptionist (same clinic) should see it
        r2 = recep_s.get(f"{API}/prescriptions", params={"patient_id": patient_id}, timeout=30)
        assert r2.status_code == 200
        ids = [p["prescription_id"] for p in r2.json()]
        assert rid in ids
        # cleanup
        sdoc.delete(f"{API}/prescriptions/{rid}", timeout=30)
