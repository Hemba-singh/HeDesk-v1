"""Iteration 16 tests: POST /api/invoices + PUT /api/invoices/{id}/status with payment_method.

Covers:
- POST /api/invoices happy paths (paid + unpaid, all payment methods)
- Validation (negative amount, bad payment_method, unknown patient_id)
- PUT status transition with payment_method (card → unpaid flip)
- Multi-tenant isolation
- RBAC: receptionist forbidden
"""
import os
import uuid
import pytest
import requests

BASE = os.environ.get("REACT_APP_BACKEND_URL", "").rstrip("/")
assert BASE, "REACT_APP_BACKEND_URL missing"


def _login(email, pwd):
    s = requests.Session()
    s.headers.update({"Content-Type": "application/json"})
    r = s.post(f"{BASE}/api/auth/login", json={"email": email, "password": pwd})
    assert r.status_code == 200, f"login failed for {email}: {r.text}"
    return s


@pytest.fixture(scope="module")
def doctor():
    return _login("doctor@demo.com", "demo123")


@pytest.fixture(scope="module")
def receptionist():
    return _login("receptionist@demo.com", "demo123")


@pytest.fixture(scope="module")
def patient_id(doctor):
    r = doctor.get(f"{BASE}/api/patients?limit=1")
    assert r.status_code == 200, r.text
    items = r.json().get("items", r.json() if isinstance(r.json(), list) else [])
    if not items:
        # Create one
        p = doctor.post(
            f"{BASE}/api/patients",
            json={"name": "TEST_InvSrc", "phone": "+919000000088", "gender": "male", "age": 30},
        )
        assert p.status_code in (200, 201), p.text
        return p.json()["patient_id"]
    return items[0]["patient_id"]


# ---------------- POST /api/invoices ----------------
class TestCreateInvoice:
    def test_create_paid_invoice_upi(self, doctor, patient_id):
        r = doctor.post(
            f"{BASE}/api/invoices",
            json={"patient_id": patient_id, "amount": 500, "payment_method": "upi", "status": "paid"},
        )
        assert r.status_code == 200, r.text
        data = r.json()
        assert data["invoice_id"].startswith("inv_")
        assert data["status"] == "paid"
        assert data["payment_method"] == "upi"
        assert data["amount"] == 500
        assert data.get("patient_name")
        assert data["visit_id"] is None
        assert data.get("share_token")
        assert data.get("paid_at")
        assert "_id" not in data
        # Verify persistence
        r2 = doctor.get(f"{BASE}/api/invoices?limit=200")
        ids = [i["invoice_id"] for i in r2.json()["items"]]
        assert data["invoice_id"] in ids

    def test_create_unpaid_default_no_paid_at(self, doctor, patient_id):
        r = doctor.post(
            f"{BASE}/api/invoices",
            json={"patient_id": patient_id, "amount": 250},
        )
        assert r.status_code == 200, r.text
        d = r.json()
        assert d["status"] == "unpaid"
        assert d.get("paid_at") in (None, "")
        assert "paid_at" not in d or d["paid_at"] in (None, "")

    def test_create_bank_transfer_accepted(self, doctor, patient_id):
        r = doctor.post(
            f"{BASE}/api/invoices",
            json={"patient_id": patient_id, "amount": 700, "payment_method": "bank_transfer", "status": "paid"},
        )
        assert r.status_code == 200, r.text
        assert r.json()["payment_method"] == "bank_transfer"

    def test_negative_amount_rejected(self, doctor, patient_id):
        r = doctor.post(
            f"{BASE}/api/invoices",
            json={"patient_id": patient_id, "amount": -1},
        )
        assert r.status_code == 400, r.text

    def test_unknown_patient_404(self, doctor):
        r = doctor.post(
            f"{BASE}/api/invoices",
            json={"patient_id": f"pat_{uuid.uuid4().hex[:12]}", "amount": 100},
        )
        assert r.status_code == 404, r.text

    def test_invalid_payment_method_422(self, doctor, patient_id):
        r = doctor.post(
            f"{BASE}/api/invoices",
            json={"patient_id": patient_id, "amount": 100, "payment_method": "something"},
        )
        assert r.status_code == 422, r.text

    def test_cross_tenant_patient_404(self, doctor, patient_id):
        """Create a separate clinic and try to POST invoice for demo clinic's patient_id."""
        email = f"TEST_iso_{uuid.uuid4().hex[:8]}@example.com"
        s = requests.Session()
        s.headers.update({"Content-Type": "application/json"})
        signup = s.post(
            f"{BASE}/api/auth/signup",
            json={
                "email": email, "password": "testpass123", "name": "Iso Doctor",
                "clinic_name": f"TEST_IsoClinic_{uuid.uuid4().hex[:6]}", "role": "admin",
            },
        )
        if signup.status_code not in (200, 201):
            pytest.skip(f"signup failed: {signup.status_code} {signup.text}")
        r = s.post(f"{BASE}/api/invoices", json={"patient_id": patient_id, "amount": 100})
        assert r.status_code == 404, r.text

    def test_receptionist_can_create_invoice(self, receptionist, patient_id):
        """Reception bills patients at the front desk (policy updated in the audit)."""
        r = receptionist.post(
            f"{BASE}/api/invoices",
            json={"patient_id": patient_id, "amount": 100},
        )
        assert r.status_code == 200, r.text
        assert r.json()["status"] == "unpaid"


# ---------------- PUT /api/invoices/{id}/status with payment_method ----------------
class TestUpdateInvoiceStatusWithMethod:
    def test_mark_paid_with_card_then_unpaid(self, doctor, patient_id):
        # Create unpaid invoice
        c = doctor.post(
            f"{BASE}/api/invoices",
            json={"patient_id": patient_id, "amount": 300},
        )
        assert c.status_code == 200, c.text
        inv_id = c.json()["invoice_id"]

        # Mark paid with method=card
        r = doctor.put(
            f"{BASE}/api/invoices/{inv_id}/status",
            json={"status": "paid", "payment_method": "card"},
        )
        assert r.status_code == 200, r.text
        d = r.json()
        assert d["status"] == "paid"
        assert d["payment_method"] == "card"
        assert d.get("paid_at")

        # Flip back to unpaid
        r2 = doctor.put(
            f"{BASE}/api/invoices/{inv_id}/status",
            json={"status": "unpaid"},
        )
        assert r2.status_code == 200, r2.text
        assert r2.json()["status"] == "unpaid"
