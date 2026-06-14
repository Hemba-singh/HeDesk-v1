"""Iteration 13 tests: POST /api/invoices/{id}/duplicate + billing regression.

Tests cover:
- Duplicate happy path (new id, status=unpaid, share_token, duplicated_from, visit_id=null,
  patient fields preserved)
- 404 when invoice not found
- Multi-tenant: doctor from clinic A cannot duplicate clinic B's invoice (404)
- Regression: GET /invoices, PUT /invoices/{id}/status, GET /invoices/{id}/share,
  GET /billing/summary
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
def existing_invoice(doctor):
    """Use an existing invoice from the demo clinic; create one if list is empty."""
    r = doctor.get(f"{BASE}/api/invoices?limit=5")
    assert r.status_code == 200, r.text
    items = r.json().get("items", [])
    if items:
        return items[0]
    # Create one via a fresh visit -> appointment flow is heavy; instead create patient + visit + invoice
    # Use seed-like flow: create a patient then a visit (which auto-creates invoice in many apps)
    p = doctor.post(
        f"{BASE}/api/patients",
        json={"name": "TEST_DupSrc", "phone": "+919000000099", "gender": "male", "age": 30},
    )
    assert p.status_code in (200, 201), p.text
    pid = p.json()["patient_id"]
    v = doctor.post(
        f"{BASE}/api/visits",
        json={"patient_id": pid, "diagnosis": "Test", "fee": 500},
    )
    assert v.status_code in (200, 201), v.text
    # Re-fetch invoices
    r2 = doctor.get(f"{BASE}/api/invoices?limit=5")
    assert r2.status_code == 200
    items2 = r2.json().get("items", [])
    assert items2, "No invoice found or created"
    return items2[0]


# ---------------- Duplicate endpoint ----------------
class TestDuplicateInvoice:
    def test_duplicate_happy_path(self, doctor, existing_invoice):
        src_id = existing_invoice["invoice_id"]
        r = doctor.post(f"{BASE}/api/invoices/{src_id}/duplicate")
        assert r.status_code == 200, r.text
        data = r.json()
        # (a) different invoice_id
        assert data["invoice_id"] != src_id
        assert data["invoice_id"].startswith("inv_")
        # (b) status unpaid
        assert data["status"] == "unpaid"
        # (c) same patient + amount
        assert data["patient_id"] == existing_invoice["patient_id"]
        assert data["patient_name"] == existing_invoice.get("patient_name")
        assert data["amount"] == existing_invoice["amount"]
        # (d) own share_token (non-empty, different from source if source had one)
        assert data.get("share_token")
        if existing_invoice.get("share_token"):
            assert data["share_token"] != existing_invoice["share_token"]
        # (e) duplicated_from = original
        assert data["duplicated_from"] == src_id
        # (f) visit_id null
        assert data["visit_id"] is None
        # No mongo _id leaked
        assert "_id" not in data

        # Verify persistence via GET /invoices list
        r2 = doctor.get(f"{BASE}/api/invoices?limit=200")
        ids = [i["invoice_id"] for i in r2.json()["items"]]
        assert data["invoice_id"] in ids

    def test_duplicate_404_when_missing(self, doctor):
        fake = f"inv_{uuid.uuid4().hex[:12]}"
        r = doctor.post(f"{BASE}/api/invoices/{fake}/duplicate")
        assert r.status_code == 404, r.text

    def test_duplicate_cross_tenant_isolation(self, doctor, existing_invoice):
        """Create a separate clinic + doctor via signup, then try to duplicate the demo
        clinic's invoice from the other clinic. Should 404 (clinic_filter)."""
        email = f"TEST_iso_{uuid.uuid4().hex[:8]}@example.com"
        s = requests.Session()
        s.headers.update({"Content-Type": "application/json"})
        signup = s.post(
            f"{BASE}/api/auth/signup",
            json={
                "email": email,
                "password": "testpass123",
                "name": "Iso Doctor",
                "clinic_name": f"TEST_IsoClinic_{uuid.uuid4().hex[:6]}",
                "role": "admin",
            },
        )
        if signup.status_code not in (200, 201):
            pytest.skip(f"Could not signup test clinic: {signup.status_code} {signup.text}")
        # Attempt duplication of demo clinic's invoice
        r = s.post(f"{BASE}/api/invoices/{existing_invoice['invoice_id']}/duplicate")
        assert r.status_code == 404, f"expected 404 cross-tenant, got {r.status_code} {r.text}"

    def test_duplicate_requires_auth(self, existing_invoice):
        r = requests.post(f"{BASE}/api/invoices/{existing_invoice['invoice_id']}/duplicate")
        assert r.status_code in (401, 403)

    def test_receptionist_forbidden(self, receptionist, existing_invoice):
        """Receptionists are blocked from billing (require_admin_or_doctor)."""
        r = receptionist.post(
            f"{BASE}/api/invoices/{existing_invoice['invoice_id']}/duplicate"
        )
        assert r.status_code in (401, 403), r.text


# ---------------- Billing regression ----------------
class TestBillingRegression:
    def test_list_invoices(self, doctor):
        r = doctor.get(f"{BASE}/api/invoices?limit=10")
        assert r.status_code == 200
        body = r.json()
        assert "items" in body and isinstance(body["items"], list)
        assert "total" in body

    def test_update_invoice_status(self, doctor, existing_invoice):
        # Duplicate first to get a fresh unpaid invoice to mutate
        dup = doctor.post(
            f"{BASE}/api/invoices/{existing_invoice['invoice_id']}/duplicate"
        ).json()
        target = dup["invoice_id"]
        r = doctor.put(
            f"{BASE}/api/invoices/{target}/status", json={"status": "paid"}
        )
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["status"] == "paid"
        assert body.get("paid_at")

    def test_invoice_share(self, doctor, existing_invoice):
        r = doctor.get(
            f"{BASE}/api/invoices/{existing_invoice['invoice_id']}/share"
        )
        assert r.status_code == 200, r.text
        b = r.json()
        assert b.get("share_token")
        assert b.get("share_path", "").startswith("/invoice/")

    def test_billing_summary(self, doctor):
        r = doctor.get(f"{BASE}/api/billing/summary")
        assert r.status_code == 200, r.text
        b = r.json()
        for k in ("paid_total", "unpaid_total", "invoice_count", "monthly"):
            assert k in b
        assert isinstance(b["monthly"], list)
