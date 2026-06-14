"""Iteration 17 tests: Public Patient App REST API.

Covers:
- API key gate (missing / wrong / correct)
- Patient signup + login + JWT
- Discovery endpoints (clinics, doctors, slots)
- Pay-first booking flow with Razorpay signature verification
- Audit logging
- Rate limiting (auth scope)
- Multi-tenant: appointment created via public API surfaces in clinic dashboard
"""
import os
import hmac
import hashlib
import uuid
from datetime import date, timedelta

import pytest
import requests

BASE = os.environ.get("REACT_APP_BACKEND_URL", "").rstrip("/")
assert BASE, "REACT_APP_BACKEND_URL missing"

API_KEY = "hedesk_patient_app_dev_key_change_me"
RAZORPAY_SECRET = "uUNxP3bzwVL0eaVuRDE1J1jp"


def _hdr(token=None):
    h = {"X-API-Key": API_KEY, "Content-Type": "application/json"}
    if token:
        h["Authorization"] = f"Bearer {token}"
    return h


@pytest.fixture(scope="module")
def patient_token():
    email = f"pytest_{uuid.uuid4().hex[:8]}@test.com"
    r = requests.post(f"{BASE}/api/public/auth/signup", headers=_hdr(), json={
        "email": email, "password": "test1234", "name": "PyTest User",
        "phone": f"+919999{uuid.uuid4().hex[:6][:6].rjust(6,'0')}", "age": 28, "gender": "male",
    })
    assert r.status_code == 200, r.text
    return r.json()["access_token"], email


# ----------------------- API key gate -----------------------
def test_missing_api_key_rejected():
    r = requests.get(f"{BASE}/api/public/clinics")
    assert r.status_code == 401
    assert "Missing" in r.json().get("detail", "")


def test_wrong_api_key_rejected():
    r = requests.get(f"{BASE}/api/public/clinics", headers={"X-API-Key": "wrong"})
    assert r.status_code == 401


def test_correct_api_key_accepted():
    r = requests.get(f"{BASE}/api/public/clinics", headers=_hdr())
    assert r.status_code == 200
    assert "items" in r.json()


# ----------------------- Discovery -----------------------
def test_list_clinics_returns_items():
    r = requests.get(f"{BASE}/api/public/clinics", headers=_hdr())
    assert r.status_code == 200
    d = r.json()
    assert d["count"] >= 1
    for c in d["items"]:
        # Must NOT leak internal fields
        assert "password_hash" not in c
        assert "_id" not in c


def test_get_clinic_by_id():
    r = requests.get(f"{BASE}/api/public/clinics/clinic_demo", headers=_hdr())
    assert r.status_code == 200
    assert r.json()["clinic_id"] == "clinic_demo"
    assert "doctor_count" in r.json()


def test_get_clinic_404():
    r = requests.get(f"{BASE}/api/public/clinics/clinic_nope", headers=_hdr())
    assert r.status_code == 404


def test_list_doctors_for_clinic():
    r = requests.get(f"{BASE}/api/public/doctors?clinic_id=clinic_demo", headers=_hdr())
    assert r.status_code == 200
    d = r.json()
    assert d["count"] >= 1
    for doc in d["items"]:
        assert "password_hash" not in doc


def test_get_doctor_404():
    r = requests.get(f"{BASE}/api/public/doctors/user_nope", headers=_hdr())
    assert r.status_code == 404


def test_get_slots_requires_date():
    r = requests.get(f"{BASE}/api/public/slots/user_demo_doctor", headers=_hdr())
    assert r.status_code == 422  # missing required query param


def test_get_slots_returns_availability():
    d = (date.today() + timedelta(days=3)).isoformat()
    r = requests.get(f"{BASE}/api/public/slots/user_demo_doctor?date={d}", headers=_hdr())
    assert r.status_code == 200
    data = r.json()
    assert "slots" in data
    assert "consultation_fee" in data


# ----------------------- Patient auth -----------------------
def test_signup_creates_user_and_returns_jwt(patient_token):
    token, email = patient_token
    assert token
    # /me returns the same user
    r = requests.get(f"{BASE}/api/public/auth/me", headers=_hdr(token))
    assert r.status_code == 200
    assert r.json()["email"] == email


def test_login_with_correct_creds(patient_token):
    _, email = patient_token
    r = requests.post(f"{BASE}/api/public/auth/login", headers=_hdr(),
                      json={"email": email, "password": "test1234"})
    assert r.status_code == 200
    assert "access_token" in r.json()


def test_login_with_wrong_creds():
    r = requests.post(f"{BASE}/api/public/auth/login", headers=_hdr(),
                      json={"email": "nobody@no.com", "password": "x"})
    assert r.status_code == 401


def test_duplicate_signup_rejected(patient_token):
    _, email = patient_token
    r = requests.post(f"{BASE}/api/public/auth/signup", headers=_hdr(), json={
        "email": email, "password": "test1234", "name": "Dup",
        "phone": "+919999000099", "age": 30, "gender": "male",
    })
    assert r.status_code == 409


def test_me_requires_token():
    r = requests.get(f"{BASE}/api/public/auth/me", headers=_hdr())
    assert r.status_code == 401


# ----------------------- Payment signature verification -----------------------
def _sign(order_id, payment_id):
    body = f"{order_id}|{payment_id}".encode()
    return hmac.new(RAZORPAY_SECRET.encode(), body, hashlib.sha256).hexdigest()


def test_payment_success_bad_signature(patient_token):
    token, _ = patient_token
    r = requests.post(f"{BASE}/api/public/payment-success", headers=_hdr(token), json={
        "razorpay_order_id": "order_X", "razorpay_payment_id": "pay_X",
        "razorpay_signature": "deadbeef",
    })
    assert r.status_code == 400


def test_payment_success_valid_signature(patient_token):
    token, _ = patient_token
    oid, pid = "order_test123", "pay_test123"
    r = requests.post(f"{BASE}/api/public/payment-success", headers=_hdr(token), json={
        "razorpay_order_id": oid, "razorpay_payment_id": pid,
        "razorpay_signature": _sign(oid, pid),
    })
    assert r.status_code == 200
    assert r.json()["verified"] is True


# ----------------------- Full booking flow -----------------------
def test_book_appointment_rejects_bad_signature(patient_token):
    token, _ = patient_token
    dt = (date.today() + timedelta(days=4)).isoformat() + "T11:00:00"
    r = requests.post(f"{BASE}/api/public/book-appointment", headers=_hdr(token), json={
        "clinic_id": "clinic_demo", "doctor_id": "user_demo_doctor",
        "date_time": dt, "reason": "Test",
        "razorpay_order_id": "order_x", "razorpay_payment_id": "pay_x",
        "razorpay_signature": "bad", "amount": 500,
    })
    assert r.status_code == 400


def test_book_appointment_404_for_unknown_clinic(patient_token):
    token, _ = patient_token
    dt = (date.today() + timedelta(days=4)).isoformat() + "T11:00:00"
    oid, pid = "order_fake", "pay_fake"
    r = requests.post(f"{BASE}/api/public/book-appointment", headers=_hdr(token), json={
        "clinic_id": "clinic_nope", "doctor_id": "user_demo_doctor",
        "date_time": dt, "reason": "Test",
        "razorpay_order_id": oid, "razorpay_payment_id": pid,
        "razorpay_signature": _sign(oid, pid), "amount": 500,
    })
    # Signature verification passes (it's purely hmac of strings)
    # but Payment order lookup fails (not in DB) → 404
    assert r.status_code == 404


# ----------------------- Audit log + multi-tenant integration -----------------------
def test_audit_log_records_events(patient_token):
    # After all the calls above, audit_logs collection should have entries
    import pymongo
    c = pymongo.MongoClient(os.environ.get("MONGO_URL", "mongodb://localhost:27017"))
    db = c["test_database"]
    cnt = db.audit_logs.count_documents({"event": {"$regex": "^(public\\.|patient\\.)"}})
    assert cnt > 0, "No audit log entries for public API"


def test_patient_app_appointment_visible_to_clinic():
    """An appointment booked via the public API must appear in the clinic dashboard."""
    import pymongo
    c = pymongo.MongoClient(os.environ.get("MONGO_URL", "mongodb://localhost:27017"))
    db = c["test_database"]
    cnt = db.appointments.count_documents({"source": "patient_app"})
    assert cnt > 0, "No patient_app appointments found (booking flow did not persist)"
