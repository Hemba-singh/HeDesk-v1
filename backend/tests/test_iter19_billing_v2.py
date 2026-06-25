"""Backend tests for Billing v2 — Phase 1 (services catalog + rich invoices + token + partial)."""
import os
import pytest
import requests

BACKEND_URL = os.environ.get("REACT_APP_BACKEND_URL") or "https://clinic-dashboard-83.preview.emergentagent.com"
API = f"{BACKEND_URL}/api"


@pytest.fixture(scope="module")
def sess():
    s = requests.Session()
    r = s.post(f"{API}/auth/login", json={"email": "doctor@demo.com", "password": "demo123"}, timeout=15)
    assert r.status_code == 200
    return s


@pytest.fixture(scope="module")
def patient_id(sess):
    r = sess.get(f"{API}/patients?limit=1", timeout=15)
    assert r.status_code == 200
    d = r.json()
    items = d if isinstance(d, list) else (d.get("items") or [])
    assert items, "No patients in demo data"
    return items[0]["patient_id"]


# ----------------------- Services -----------------------
def test_services_auto_seed(sess):
    r = sess.get(f"{API}/services", timeout=15)
    assert r.status_code == 200
    d = r.json()
    # auto-seeded ≥ 10 defaults
    assert d["count"] >= 10
    names = {s["name"] for s in d["items"]}
    assert "Consultation" in names
    assert "Dressing" in names


def test_services_recent_endpoint(sess):
    r = sess.get(f"{API}/services/recent", timeout=15)
    assert r.status_code == 200
    j = r.json()
    assert "favorites" in j and "recent" in j


def test_service_create_update_favorite_delete(sess):
    # create
    r = sess.post(f"{API}/services", json={"name": "Auto Test Svc", "default_price": 999, "category": "Test"}, timeout=15)
    assert r.status_code == 200
    sid = r.json()["service_id"]
    try:
        # update
        r = sess.put(f"{API}/services/{sid}", json={"default_price": 1099, "name": "Auto Test Svc v2"}, timeout=15)
        assert r.status_code == 200
        assert r.json()["default_price"] == 1099
        assert r.json()["name"] == "Auto Test Svc v2"
        # favorite toggle
        r = sess.post(f"{API}/services/{sid}/favorite", timeout=15)
        assert r.status_code == 200
        assert r.json()["action"] == "added"
        r = sess.post(f"{API}/services/{sid}/favorite", timeout=15)
        assert r.json()["action"] == "removed"
    finally:
        r = sess.delete(f"{API}/services/{sid}", timeout=15)
        assert r.status_code == 200


# ----------------------- Rich invoices + token -----------------------
def test_invoice_with_items_discount_tax_and_mixed_payment(sess, patient_id):
    body = {
        "patient_id": patient_id,
        "items": [
            {"description": "Consultation", "quantity": 1, "unit_price": 500},
            {"description": "Dressing", "quantity": 2, "unit_price": 150},
        ],
        "discount": {"kind": "percent", "value": 10},
        "tax_pct": 18,
        "payments": [
            {"method": "cash", "amount": 300},
            {"method": "upi", "amount": 500},
        ],
    }
    r = sess.post(f"{API}/invoices", json=body, timeout=15)
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["subtotal"] == 800
    assert d["discount"]["amount"] == 80
    assert d["tax_amount"] == 129.6
    assert d["total"] == 849.6
    assert d["paid_amount"] == 800
    assert round(d["balance_due"], 2) == 49.6
    assert d["status"] == "partial"
    assert d["payment_method"] == "mixed"
    assert d.get("token_number"), "token must be issued on payment"
    assert len(d["payments"]) == 2


def test_invoice_full_payment_single_method_token_issued(sess, patient_id):
    body = {
        "patient_id": patient_id,
        "items": [{"description": "Consultation", "unit_price": 500}],
        "payments": [{"method": "cash", "amount": 500}],
    }
    r = sess.post(f"{API}/invoices", json=body, timeout=15)
    assert r.status_code == 200
    d = r.json()
    assert d["status"] == "paid"
    assert d["balance_due"] == 0
    assert d["payment_method"] == "cash"
    assert d.get("token_number")


def test_invoice_partial_settle_via_payments_endpoint(sess, patient_id):
    # Create partial
    r = sess.post(f"{API}/invoices", json={
        "patient_id": patient_id,
        "items": [{"description": "Consultation", "unit_price": 1000}],
        "payments": [{"method": "cash", "amount": 400}],
    }, timeout=15)
    assert r.status_code == 200
    inv = r.json()
    assert inv["status"] == "partial"
    assert inv["balance_due"] == 600
    initial_token = inv.get("token_number")
    assert initial_token

    # Settle balance with another payment
    r = sess.post(f"{API}/invoices/{inv['invoice_id']}/payments", json={"method": "upi", "amount": 600}, timeout=15)
    assert r.status_code == 200
    d = r.json()
    assert d["status"] == "paid"
    assert d["balance_due"] == 0
    assert d["paid_amount"] == 1000
    assert d["payment_method"] == "mixed"
    assert d["token_number"] == initial_token  # token must be stable


def test_invoice_legacy_amount_still_works(sess, patient_id):
    """Backwards-compat: existing flat-amount payload still creates an invoice."""
    r = sess.post(f"{API}/invoices", json={
        "patient_id": patient_id, "amount": 500, "status": "paid", "payment_method": "card",
    }, timeout=15)
    assert r.status_code == 200
    d = r.json()
    assert d["amount"] == 500 and d["total"] == 500
    assert d["status"] == "paid"
    assert d["payment_method"] == "card"
    assert d.get("token_number")
