"""Phase 5: Team Management + RBAC + Pricing regression tests."""
import os
import uuid
import pytest
import requests

BASE_URL = os.environ.get('REACT_APP_BACKEND_URL', 'http://localhost:8001').rstrip('/')
API = f"{BASE_URL}/api"

DOCTOR = {"email": "doctor@demo.com", "password": "demo123"}
RECEP = {"email": "receptionist@demo.com", "password": "demo123"}
SUPER = {"email": "superadmin@hedesk.com", "password": "admin123"}


def _login(creds):
    s = requests.Session()
    r = s.post(f"{API}/auth/login", json=creds, timeout=30)
    assert r.status_code == 200, f"login failed for {creds['email']}: {r.status_code} {r.text}"
    return s, r.json()


@pytest.fixture(scope="module")
def doctor_session():
    s, u = _login(DOCTOR)
    return s, u


@pytest.fixture(scope="module")
def recep_session():
    s, u = _login(RECEP)
    return s, u


# -------- Subscription pricing --------
def test_subscription_plans_pricing():
    r = requests.get(f"{API}/subscription/plans", timeout=15)
    assert r.status_code == 200
    plans = {p["plan_id"]: p for p in r.json()}
    assert plans["basic"]["amount"] == 699.0
    assert plans["pro"]["amount"] == 899.0
    assert plans["basic"]["currency"] == "inr"
    assert plans["pro"]["currency"] == "inr"


# -------- Team RBAC --------
def test_team_list_doctor_ok(doctor_session):
    s, _ = doctor_session
    r = s.get(f"{API}/team/members", timeout=15)
    assert r.status_code == 200
    data = r.json()
    assert isinstance(data, list)
    emails = [m["email"] for m in data]
    assert "doctor@demo.com" in emails
    assert "receptionist@demo.com" in emails
    # no password hashes leaked
    for m in data:
        assert "password_hash" not in m


def test_team_list_receptionist_403(recep_session):
    s, _ = recep_session
    r = s.get(f"{API}/team/members", timeout=15)
    assert r.status_code == 403


# -------- Team CRUD --------
@pytest.fixture(scope="module")
def created_member(doctor_session):
    s, _ = doctor_session
    email = f"test_team_{uuid.uuid4().hex[:8]}@example.com"
    r = s.post(f"{API}/team/members", json={
        "email": email, "password": "secret123", "name": "TEST Member", "role": "receptionist"
    }, timeout=15)
    assert r.status_code == 200, r.text
    m = r.json()
    yield m, email
    # cleanup
    try:
        s.delete(f"{API}/team/members/{m['user_id']}", timeout=15)
    except Exception:
        pass


def test_team_create_member(created_member):
    m, email = created_member
    assert m["email"] == email
    assert m["role"] == "receptionist"
    assert m["name"] == "TEST Member"
    assert "user_id" in m
    assert "password_hash" not in m


def test_team_create_duplicate_email_rejected(doctor_session, created_member):
    s, _ = doctor_session
    _, email = created_member
    r = s.post(f"{API}/team/members", json={
        "email": email, "password": "secret123", "name": "Dup", "role": "doctor"
    }, timeout=15)
    assert r.status_code == 400


def test_team_create_short_password_rejected(doctor_session):
    s, _ = doctor_session
    email = f"test_short_{uuid.uuid4().hex[:6]}@example.com"
    r = s.post(f"{API}/team/members", json={
        "email": email, "password": "abc", "name": "Short", "role": "doctor"
    }, timeout=15)
    assert r.status_code == 400


def test_team_update_member(doctor_session, created_member):
    s, _ = doctor_session
    m, _ = created_member
    r = s.put(f"{API}/team/members/{m['user_id']}", json={"name": "TEST Renamed", "role": "doctor"}, timeout=15)
    assert r.status_code == 200, r.text
    updated = r.json()
    assert updated["name"] == "TEST Renamed"
    assert updated["role"] == "doctor"
    # verify persistence via GET list
    listing = s.get(f"{API}/team/members", timeout=15).json()
    found = next((x for x in listing if x["user_id"] == m["user_id"]), None)
    assert found and found["name"] == "TEST Renamed"


def test_team_receptionist_cannot_create(recep_session):
    s, _ = recep_session
    r = s.post(f"{API}/team/members", json={
        "email": "x@x.com", "password": "secret123", "name": "X", "role": "doctor"
    }, timeout=15)
    assert r.status_code == 403


def test_team_remove_self_blocked(doctor_session):
    s, u = doctor_session
    r = s.delete(f"{API}/team/members/{u['user_id']}", timeout=15)
    assert r.status_code == 400


# -------- Multi-tenant isolation --------
def test_team_multi_tenant_isolation(doctor_session):
    """Signup a new clinic; doctor of clinic_demo should NOT see/modify new clinic's users."""
    s_demo, _ = doctor_session
    email = f"tenant_{uuid.uuid4().hex[:8]}@example.com"
    sess = requests.Session()
    r = sess.post(f"{API}/auth/signup", json={
        "email": email, "password": "secret123", "name": "TENANT Owner",
        "clinic_name": "TENANT Clinic B", "role": "admin"
    }, timeout=15)
    assert r.status_code == 200, r.text
    tenant_user = r.json()
    new_user_id = tenant_user["user_id"]

    # Demo doctor should NOT see this user in their /team/members
    demo_list = s_demo.get(f"{API}/team/members", timeout=15).json()
    assert all(m["user_id"] != new_user_id for m in demo_list)

    # Demo doctor should fail to update/delete cross-tenant user
    r2 = s_demo.put(f"{API}/team/members/{new_user_id}", json={"name": "hacked"}, timeout=15)
    assert r2.status_code == 404
    r3 = s_demo.delete(f"{API}/team/members/{new_user_id}", timeout=15)
    assert r3.status_code == 404


# -------- Billing RBAC --------
def test_billing_summary_receptionist_ok(recep_session):
    """Policy change (queue/billing audit): reception collects payments, so it can
    read billing figures for the front desk."""
    s, _ = recep_session
    r = s.get(f"{API}/billing/summary", timeout=15)
    assert r.status_code == 200, r.text


def test_billing_summary_doctor_ok(doctor_session):
    s, _ = doctor_session
    r = s.get(f"{API}/billing/summary", timeout=15)
    assert r.status_code == 200
    body = r.json()
    assert "paid_total" in body and "unpaid_total" in body


def test_invoices_list_receptionist_ok(recep_session):
    s, _ = recep_session
    r = s.get(f"{API}/invoices", timeout=15)
    assert r.status_code == 200, r.text


# -------- Regression: Patients / Appointments / Auth still work --------
def test_auth_me(doctor_session):
    s, _ = doctor_session
    r = s.get(f"{API}/auth/me", timeout=15)
    assert r.status_code == 200
    assert r.json()["email"] == "doctor@demo.com"


def test_patients_list(doctor_session):
    s, _ = doctor_session
    r = s.get(f"{API}/patients", timeout=15)
    assert r.status_code == 200
    body = r.json()
    assert "items" in body and "total" in body


def test_appointments_list(doctor_session):
    s, _ = doctor_session
    r = s.get(f"{API}/appointments", timeout=15)
    assert r.status_code == 200
    assert isinstance(r.json(), list)


def test_dashboard_summary(doctor_session):
    s, _ = doctor_session
    r = s.get(f"{API}/dashboard/summary", timeout=15)
    assert r.status_code == 200
    body = r.json()
    assert "total_patients" in body


# -------- DELETE Team member (last test, uses cleanup) --------
def test_team_delete_member(doctor_session):
    s, _ = doctor_session
    email = f"test_del_{uuid.uuid4().hex[:8]}@example.com"
    r = s.post(f"{API}/team/members", json={
        "email": email, "password": "secret123", "name": "TEST Del", "role": "doctor"
    }, timeout=15)
    assert r.status_code == 200
    uid = r.json()["user_id"]
    r2 = s.delete(f"{API}/team/members/{uid}", timeout=15)
    assert r2.status_code == 200
    # verify gone
    listing = s.get(f"{API}/team/members", timeout=15).json()
    assert all(m["user_id"] != uid for m in listing)
