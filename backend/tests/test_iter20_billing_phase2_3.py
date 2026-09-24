"""Backend tests for Billing v2 Phase 2 + Phase 3.

- /api/services/suggest — patient-scoped and clinic-wide suggestions
- /api/invoices/recent — clinic-wide recents
- /api/billing/draft — GET/PUT/DELETE round-trip
"""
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


def test_invoices_recent(sess):
    r = sess.get(f"{API}/invoices/recent?limit=5", timeout=15)
    assert r.status_code == 200
    d = r.json()
    assert "items" in d and "count" in d
    assert d["count"] <= 5


def test_service_suggest_no_patient(sess):
    r = sess.get(f"{API}/services/suggest?limit=3", timeout=15)
    assert r.status_code == 200
    d = r.json()
    assert d["patient_scoped"] is False
    for s in d["suggestions"]:
        assert "service_id" in s and "name" in s and "reason" in s


def test_service_suggest_with_patient(sess):
    r = sess.get(f"{API}/invoices/recent?limit=1", timeout=15)
    assert r.status_code == 200
    items = r.json().get("items") or []
    if not items:
        pytest.skip("no invoices to derive a patient_id from")
    pid = items[0]["patient_id"]
    r = sess.get(f"{API}/services/suggest?patient_id={pid}&limit=4", timeout=15)
    assert r.status_code == 200
    d = r.json()
    assert d["patient_scoped"] is True
    assert d["count"] >= 0
    for s in d["suggestions"]:
        assert s.get("reason")


def test_billing_draft_roundtrip(sess):
    # Start clean
    sess.delete(f"{API}/billing/draft", timeout=15)
    r = sess.get(f"{API}/billing/draft", timeout=15)
    assert r.status_code == 200
    assert r.json().get("empty") is True

    # Save a draft
    body = {
        "items": [{"description": "Consult", "quantity": 1, "unit_price": 500, "amount": 500}],
        "taxPct": 5,
    }
    r = sess.put(f"{API}/billing/draft", json=body, timeout=15)
    assert r.status_code == 200
    assert r.json()["ok"] is True

    # Read it back
    r = sess.get(f"{API}/billing/draft", timeout=15)
    assert r.status_code == 200
    d = r.json()
    assert d.get("empty") is None
    assert d["items"][0]["description"] == "Consult"
    assert d["taxPct"] == 5

    # Clean up
    r = sess.delete(f"{API}/billing/draft", timeout=15)
    assert r.status_code == 200
    r = sess.get(f"{API}/billing/draft", timeout=15)
    assert r.json().get("empty") is True
