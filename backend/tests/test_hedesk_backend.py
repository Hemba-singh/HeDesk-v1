"""hedesk backend API tests covering auth, patients, visits, appointments, invoices, dashboard, billing, file upload."""
import os
import io
import uuid
from datetime import datetime, timezone, timedelta

import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL", "https://clinic-dashboard-83.preview.emergentagent.com").rstrip("/")
API = f"{BASE_URL}/api"

DEMO_EMAIL = "doctor@demo.com"
DEMO_PASSWORD = "demo123"


@pytest.fixture(scope="session")
def auth_session():
    """Login as demo doctor and return a session with cookies."""
    s = requests.Session()
    r = s.post(f"{API}/auth/login", json={"email": DEMO_EMAIL, "password": DEMO_PASSWORD}, timeout=30)
    assert r.status_code == 200, f"Login failed: {r.status_code} {r.text}"
    return s


@pytest.fixture(scope="session")
def demo_user(auth_session):
    r = auth_session.get(f"{API}/auth/me", timeout=30)
    assert r.status_code == 200
    return r.json()


# ---- Health ----
class TestHealth:
    def test_root(self):
        r = requests.get(f"{API}/", timeout=30)
        assert r.status_code == 200
        data = r.json()
        assert data.get("ok") is True
        assert data.get("app") == "hedesk"


# ---- Auth ----
class TestAuth:
    def test_login_success_sets_cookie(self):
        s = requests.Session()
        r = s.post(f"{API}/auth/login", json={"email": DEMO_EMAIL, "password": DEMO_PASSWORD}, timeout=30)
        assert r.status_code == 200
        data = r.json()
        assert data["email"] == DEMO_EMAIL
        assert data["clinic_id"] == "clinic_demo"
        assert "access_token" in s.cookies.get_dict()

    def test_login_invalid(self):
        r = requests.post(f"{API}/auth/login", json={"email": DEMO_EMAIL, "password": "wrong"}, timeout=30)
        assert r.status_code == 401

    def test_me_unauth(self):
        r = requests.get(f"{API}/auth/me", timeout=30)
        assert r.status_code == 401

    def test_me_authed(self, auth_session):
        r = auth_session.get(f"{API}/auth/me", timeout=30)
        assert r.status_code == 200
        d = r.json()
        assert d["email"] == DEMO_EMAIL
        assert "password_hash" not in d
        assert d["clinic_id"] == "clinic_demo"

    def test_signup_and_isolation(self):
        s = requests.Session()
        email = f"TEST_user_{uuid.uuid4().hex[:8]}@demo.com"
        r = s.post(f"{API}/auth/signup", json={
            "email": email, "password": "Pass1234", "name": "Test User", "clinic_name": "TEST Clinic"
        }, timeout=30)
        assert r.status_code == 200, r.text
        data = r.json()
        assert data["email"] == email.lower()
        assert data["clinic_id"].startswith("clinic_")
        # Verify auth via cookie
        me = s.get(f"{API}/auth/me", timeout=30)
        assert me.status_code == 200

        # Multi-tenant isolation: new user should see 0 patients (different clinic)
        pl = s.get(f"{API}/patients", timeout=30)
        assert pl.status_code == 200
        body = pl.json()
        items = body["items"] if isinstance(body, dict) else body
        assert len(items) == 0

    def test_signup_duplicate_email(self):
        r = requests.post(f"{API}/auth/signup", json={
            "email": DEMO_EMAIL, "password": "Pass1234", "name": "X", "clinic_name": "X"
        }, timeout=30)
        assert r.status_code == 400

    def test_logout_clears_cookie(self):
        s = requests.Session()
        s.post(f"{API}/auth/login", json={"email": DEMO_EMAIL, "password": DEMO_PASSWORD}, timeout=30)
        r = s.post(f"{API}/auth/logout", timeout=30)
        assert r.status_code == 200
        # access_token cookie should be gone or empty
        ck = s.cookies.get("access_token")
        assert not ck


# ---- Patients ----
class TestPatients:
    def test_list_patients_seeded(self, auth_session):
        r = auth_session.get(f"{API}/patients", timeout=30)
        assert r.status_code == 200
        body = r.json()
        # New shape: {items, total, skip, limit}
        assert isinstance(body, dict) and "items" in body and "total" in body
        assert body["skip"] == 0 and body["limit"] == 50
        patients = body["items"]
        assert body["total"] >= 5
        # Search inside total dataset across pagination - just check current page contains names from seed
        names = [p["name"] for p in patients]
        # Rahul Sharma may not be in first 50 results if many TEST patients exist; verify via search instead
        assert len(patients) >= 1

    def test_search_patients(self, auth_session):
        r = auth_session.get(f"{API}/patients", params={"q": "Rahul"}, timeout=30)
        assert r.status_code == 200
        body = r.json()
        results = body["items"] if isinstance(body, dict) else body
        assert len(results) >= 1
        assert any("Rahul" in p["name"] for p in results)

    def test_pagination_patients(self, auth_session):
        # Skip=0, limit=2
        r = auth_session.get(f"{API}/patients", params={"skip": 0, "limit": 2}, timeout=30)
        assert r.status_code == 200
        b1 = r.json()
        assert b1["skip"] == 0 and b1["limit"] == 2
        assert len(b1["items"]) <= 2
        # Skip=2, limit=10
        r2 = auth_session.get(f"{API}/patients", params={"skip": 2, "limit": 10}, timeout=30)
        assert r2.status_code == 200
        b2 = r2.json()
        assert b2["skip"] == 2 and b2["limit"] == 10
        # ensure non-overlap when both pages have rows
        if b1["items"] and b2["items"]:
            ids1 = {p["patient_id"] for p in b1["items"]}
            ids2 = {p["patient_id"] for p in b2["items"]}
            assert ids1.isdisjoint(ids2)

    def test_create_get_update_patient(self, auth_session):
        # Create
        payload = {"name": "TEST_Patient_X", "age": 30, "gender": "male", "phone": "+91 90000 00001"}
        r = auth_session.post(f"{API}/patients", json=payload, timeout=30)
        assert r.status_code == 200, r.text
        created = r.json()
        pid = created["patient_id"]
        assert created["name"] == "TEST_Patient_X"
        assert created["clinic_id"] == "clinic_demo"

        # Get
        g = auth_session.get(f"{API}/patients/{pid}", timeout=30)
        assert g.status_code == 200
        assert g.json()["patient"]["name"] == "TEST_Patient_X"
        assert isinstance(g.json()["visits"], list)

        # Update
        u = auth_session.put(f"{API}/patients/{pid}", json={"name": "TEST_Patient_X_Upd"}, timeout=30)
        assert u.status_code == 200
        assert u.json()["name"] == "TEST_Patient_X_Upd"

        # Cleanup
        d = auth_session.delete(f"{API}/patients/{pid}", timeout=30)
        assert d.status_code == 200


# ---- Visits ----
class TestVisits:
    def test_create_visit_creates_invoice(self, auth_session):
        # Pick first patient
        patients = auth_session.get(f"{API}/patients", timeout=30).json()["items"]
        pid = patients[0]["patient_id"]
        before = auth_session.get(f"{API}/invoices", timeout=30).json()
        before_count = before["total"]
        r = auth_session.post(f"{API}/visits", json={
            "patient_id": pid, "symptoms": "fever", "diagnosis": "viral", "prescription": "rest", "fee": 750
        }, timeout=30)
        assert r.status_code == 200, r.text
        v = r.json()
        assert v["fee"] == 750
        assert v["patient_id"] == pid

        after = auth_session.get(f"{API}/invoices", timeout=30).json()
        assert after["total"] == before_count + 1
        # Find the new invoice across paginated items
        items = after["items"]
        new_inv = [i for i in items if i.get("visit_id") == v["visit_id"]]
        if not new_inv:
            new_inv = [i for i in items if i.get("patient_id") == pid and i.get("amount") == 750 and i.get("status") == "unpaid"]
        assert len(new_inv) >= 1
        assert new_inv[0]["status"] == "unpaid"
        assert new_inv[0]["amount"] == 750

    def test_create_visit_invalid_patient(self, auth_session):
        r = auth_session.post(f"{API}/visits", json={
            "patient_id": "pat_nonexistent", "symptoms": "x", "diagnosis": "y", "prescription": "z", "fee": 100
        }, timeout=30)
        assert r.status_code == 404


# ---- Appointments ----
class TestAppointments:
    def test_list_appointments_today(self, auth_session):
        today = datetime.now(timezone.utc).date()
        start = datetime.combine(today, datetime.min.time(), tzinfo=timezone.utc).isoformat()
        end = datetime.combine(today, datetime.max.time(), tzinfo=timezone.utc).isoformat()
        r = auth_session.get(f"{API}/appointments", params={"start": start, "end": end}, timeout=30)
        assert r.status_code == 200
        appts = r.json()
        assert len(appts) >= 3

    def test_create_appointment_and_conflict(self, auth_session):
        patients = auth_session.get(f"{API}/patients", timeout=30).json()["items"]
        pid = patients[0]["patient_id"]
        # Use far-future date to avoid conflicts with seed
        future = (datetime.now(timezone.utc) + timedelta(days=30)).replace(microsecond=0).isoformat()
        payload = {"patient_id": pid, "date_time": future, "duration_minutes": 30, "reason": "TEST consult"}

        r = auth_session.post(f"{API}/appointments", json=payload, timeout=30)
        assert r.status_code == 200, r.text
        apt = r.json()
        assert apt["status"] == "scheduled"
        apt_id = apt["appointment_id"]

        # Conflict
        r2 = auth_session.post(f"{API}/appointments", json=payload, timeout=30)
        assert r2.status_code == 409

        # Update status
        u = auth_session.put(f"{API}/appointments/{apt_id}/status", json={"status": "completed"}, timeout=30)
        assert u.status_code == 200
        assert u.json()["status"] == "completed"

        # SMS reminder (stub)
        sms = auth_session.post(f"{API}/appointments/sms-reminder", json={"appointment_id": apt_id}, timeout=30)
        assert sms.status_code == 200
        body = sms.json()
        assert body["ok"] is True
        assert "Twilio" in body["message"] or "pending" in body["message"].lower()

        # Cleanup
        auth_session.delete(f"{API}/appointments/{apt_id}", timeout=30)


# ---- Invoices & Billing ----
class TestInvoices:
    def test_list_invoices(self, auth_session):
        r = auth_session.get(f"{API}/invoices", timeout=30)
        assert r.status_code == 200
        body = r.json()
        assert isinstance(body, dict) and "items" in body and "total" in body
        assert body["skip"] == 0 and body["limit"] == 50
        assert isinstance(body["items"], list)

    def test_pagination_invoices(self, auth_session):
        r = auth_session.get(f"{API}/invoices", params={"skip": 0, "limit": 2}, timeout=30)
        assert r.status_code == 200
        b1 = r.json()
        assert b1["skip"] == 0 and b1["limit"] == 2 and len(b1["items"]) <= 2
        r2 = auth_session.get(f"{API}/invoices", params={"skip": 2, "limit": 10}, timeout=30)
        assert r2.status_code == 200
        b2 = r2.json()
        assert b2["skip"] == 2 and b2["limit"] == 10
        if b1["items"] and b2["items"]:
            ids1 = {i["invoice_id"] for i in b1["items"]}
            ids2 = {i["invoice_id"] for i in b2["items"]}
            assert ids1.isdisjoint(ids2)

    def test_toggle_invoice_status(self, auth_session):
        invoices = auth_session.get(f"{API}/invoices", params={"limit": 200}, timeout=30).json()["items"]
        unpaid = next((i for i in invoices if i["status"] == "unpaid"), None)
        if not unpaid:
            pytest.skip("No unpaid invoices")
        iid = unpaid["invoice_id"]
        r = auth_session.put(f"{API}/invoices/{iid}/status", json={"status": "paid"}, timeout=30)
        assert r.status_code == 200
        assert r.json()["status"] == "paid"
        assert r.json().get("paid_at")
        # Toggle back
        r2 = auth_session.put(f"{API}/invoices/{iid}/status", json={"status": "unpaid"}, timeout=30)
        assert r2.status_code == 200
        assert r2.json()["status"] == "unpaid"

    def test_billing_summary(self, auth_session):
        r = auth_session.get(f"{API}/billing/summary", timeout=30)
        assert r.status_code == 200
        d = r.json()
        for k in ("paid_total", "unpaid_total", "monthly", "invoice_count"):
            assert k in d
        # numeric checks
        assert isinstance(d["paid_total"], (int, float))
        assert isinstance(d["unpaid_total"], (int, float))
        assert isinstance(d["invoice_count"], int)
        assert isinstance(d["monthly"], list)
        # monthly sorted ascending by month string
        months = [m["month"] for m in d["monthly"]]
        assert months == sorted(months)
        for m in d["monthly"]:
            assert isinstance(m["revenue"], (int, float))


# ---- Dashboard ----
class TestDashboard:
    def test_dashboard_summary(self, auth_session):
        r = auth_session.get(f"{API}/dashboard/summary", timeout=30)
        assert r.status_code == 200
        d = r.json()
        for k in ("today_appointments_count", "total_patients", "recent_patients", "upcoming_appointments", "revenue_total"):
            assert k in d
        assert d["total_patients"] >= 5
        assert d["today_appointments_count"] >= 3
        assert isinstance(d["recent_patients"], list)
        # revenue_total must be numeric (aggregation result)
        assert isinstance(d["revenue_total"], (int, float))


# ---- File Upload ----
class TestFileUpload:
    def test_upload_and_get_prescription(self, auth_session):
        content = b"\x89PNG\r\n\x1a\nfakeimage_test_hedesk"
        files = {"file": ("test.png", io.BytesIO(content), "image/png")}
        r = auth_session.post(f"{API}/upload/prescription", files=files, timeout=60)
        assert r.status_code == 200, r.text
        d = r.json()
        assert "file_id" in d
        fid = d["file_id"]

        # Get file
        g = auth_session.get(f"{API}/files/{fid}", timeout=60)
        assert g.status_code == 200
        assert g.content == content

        # Unauth access denied
        ua = requests.get(f"{API}/files/{fid}", timeout=30)
        assert ua.status_code == 401


# ---- Multi-tenant isolation ----
class TestMultiTenant:
    def test_other_clinic_cannot_access(self, auth_session):
        # Create a fresh user (different clinic) & try to fetch demo's patient
        s2 = requests.Session()
        email = f"TEST_iso_{uuid.uuid4().hex[:6]}@demo.com"
        s2.post(f"{API}/auth/signup", json={
            "email": email, "password": "Pass1234", "name": "Iso", "clinic_name": "Iso Clinic"
        }, timeout=30)
        # Get a demo patient id
        demo_body = auth_session.get(f"{API}/patients", timeout=30).json()
        demo_patients = demo_body["items"] if isinstance(demo_body, dict) else demo_body
        pid = demo_patients[0]["patient_id"]
        # Other clinic should 404
        r = s2.get(f"{API}/patients/{pid}", timeout=30)
        assert r.status_code == 404
