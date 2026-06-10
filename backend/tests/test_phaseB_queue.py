"""Phase B — Queue management backend tests.
Covers: GET /api/queue/today, POST /api/appointments/walk-in (queue_status regression),
PUT /api/appointments/{id}/check-in, PUT /api/appointments/{id}/queue-status,
POST /api/queue/call-next, multi-tenant clinic isolation, and Phase A regression smoke.
"""
import os
import uuid
import pytest
import requests
from datetime import datetime, timezone, timedelta

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL", "https://clinic-dashboard-83.preview.emergentagent.com").rstrip("/")
API = f"{BASE_URL}/api"

DOCTOR = {"email": "doctor@demo.com", "password": "demo123"}
RECEPT = {"email": "receptionist@demo.com", "password": "demo123"}
PATIENT_ID = "pat_6d98a4c60961"


def _login(creds):
    s = requests.Session()
    r = s.post(f"{API}/auth/login", json=creds, timeout=20)
    assert r.status_code == 200, f"login failed: {r.status_code} {r.text}"
    return s, r.json()


@pytest.fixture(scope="module")
def doctor_session():
    s, u = _login(DOCTOR)
    return s, u


@pytest.fixture(scope="module")
def recept_session():
    s, u = _login(RECEPT)
    return s, u


@pytest.fixture(scope="module")
def second_clinic_session():
    s = requests.Session()
    email = f"phaseB_{uuid.uuid4().hex[:8]}@example.com"
    payload = {
        "email": email,
        "password": "demo123",
        "name": "Other Clinic Admin",
        "clinic_name": f"OtherClinicB_{uuid.uuid4().hex[:6]}",
        "role": "admin",
    }
    r = s.post(f"{API}/auth/signup", json=payload, timeout=20)
    assert r.status_code == 200, f"signup failed: {r.status_code} {r.text}"
    return s, r.json()


# Helper to cleanup
created_apts = []


def _create_walkin(sess, doctor_id):
    r = sess.post(f"{API}/appointments/walk-in", json={
        "patient_id": PATIENT_ID,
        "doctor_id": doctor_id,
        "reason": "TEST_phaseB walk-in",
    }, timeout=20)
    assert r.status_code == 200, f"walk-in failed: {r.status_code} {r.text}"
    data = r.json()
    created_apts.append((sess, data["appointment_id"]))
    return data


# ----------------------- Tests -----------------------

class TestWalkInRegression:
    def test_walk_in_sets_queue_status_waiting(self, doctor_session):
        sess, user = doctor_session
        data = _create_walkin(sess, user["user_id"])
        assert data["queue_status"] == "waiting"
        assert data["type"] == "walk_in"
        assert isinstance(data.get("queue_number"), int) and data["queue_number"] >= 1


class TestQueueToday:
    def test_queue_today_returns_structure(self, doctor_session):
        sess, user = doctor_session
        # Ensure at least one walk-in
        _create_walkin(sess, user["user_id"])
        r = sess.get(f"{API}/queue/today", params={"doctor_id": user["user_id"]}, timeout=20)
        assert r.status_code == 200
        d = r.json()
        for k in ("now_serving", "waiting", "skipped", "done", "counts"):
            assert k in d, f"missing key {k}"
        for k in ("waiting", "in_progress", "skipped", "done"):
            assert k in d["counts"]
        assert isinstance(d["waiting"], list)
        assert d["counts"]["waiting"] >= 1

    def test_queue_today_cross_clinic_empty(self, second_clinic_session, doctor_session):
        # second clinic must NOT see clinic_demo's queue
        sess2, user2 = second_clinic_session
        _, user_demo = doctor_session
        # query by clinic_demo's doctor_id; second_clinic user should not see it
        r = sess2.get(f"{API}/queue/today", params={"doctor_id": user_demo["user_id"]}, timeout=20)
        assert r.status_code == 200
        d = r.json()
        assert d["counts"]["waiting"] == 0
        assert d["counts"]["in_progress"] == 0
        assert d["now_serving"] is None


class TestCheckIn:
    _offset = 0

    def _create_scheduled(self, sess, doctor_id):
        # Use a unique future date_time per call to avoid collision
        TestCheckIn._offset += 1
        future_dt = (datetime.now(timezone.utc) + timedelta(hours=2, minutes=TestCheckIn._offset * 17)).replace(microsecond=0).strftime("%Y-%m-%dT%H:%M:%S")
        r = sess.post(f"{API}/appointments", json={
            "patient_id": PATIENT_ID,
            "doctor_id": doctor_id,
            "date_time": future_dt,
            "duration_minutes": 15,
            "reason": "TEST_phaseB scheduled",
        }, timeout=20)
        assert r.status_code in (200, 201), f"create scheduled failed: {r.status_code} {r.text}"
        data = r.json()
        created_apts.append((sess, data["appointment_id"]))
        return data

    def test_check_in_sets_waiting(self, doctor_session):
        sess, user = doctor_session
        apt = self._create_scheduled(sess, user["user_id"])
        r = sess.put(f"{API}/appointments/{apt['appointment_id']}/check-in", timeout=20)
        assert r.status_code == 200, f"check-in failed: {r.status_code} {r.text}"
        d = r.json()
        assert d["queue_status"] == "waiting"
        assert "checked_in_at" in d

    def test_check_in_400_when_not_scheduled(self, doctor_session):
        sess, user = doctor_session
        apt = self._create_scheduled(sess, user["user_id"])
        # change status to cancelled via proper endpoint
        sr = sess.put(f"{API}/appointments/{apt['appointment_id']}/status",
                      json={"status": "cancelled"}, timeout=20)
        assert sr.status_code == 200, f"status update failed: {sr.status_code} {sr.text}"
        r = sess.put(f"{API}/appointments/{apt['appointment_id']}/check-in", timeout=20)
        assert r.status_code == 400, f"expected 400, got {r.status_code} {r.text}"

    def test_check_in_404_cross_clinic(self, doctor_session, second_clinic_session):
        sess, user = doctor_session
        apt = self._create_scheduled(sess, user["user_id"])
        sess2, _ = second_clinic_session
        r = sess2.put(f"{API}/appointments/{apt['appointment_id']}/check-in", timeout=20)
        assert r.status_code == 404


class TestQueueStatusUpdate:
    def test_queue_status_done_sets_completed(self, doctor_session):
        sess, user = doctor_session
        walkin = _create_walkin(sess, user["user_id"])
        r = sess.put(f"{API}/appointments/{walkin['appointment_id']}/queue-status",
                     json={"queue_status": "done"}, timeout=20)
        assert r.status_code == 200, f"{r.status_code} {r.text}"
        d = r.json()
        assert d["queue_status"] == "done"
        assert d["status"] == "completed"
        assert "completed_at" in d

    def test_queue_status_in_progress_sets_serving_started(self, doctor_session):
        sess, user = doctor_session
        walkin = _create_walkin(sess, user["user_id"])
        r = sess.put(f"{API}/appointments/{walkin['appointment_id']}/queue-status",
                     json={"queue_status": "in_progress"}, timeout=20)
        assert r.status_code == 200
        d = r.json()
        assert d["queue_status"] == "in_progress"
        assert "serving_started_at" in d
        # reset to done for cleanup
        sess.put(f"{API}/appointments/{walkin['appointment_id']}/queue-status",
                 json={"queue_status": "done"}, timeout=20)

    def test_queue_status_invalid_value(self, doctor_session):
        sess, user = doctor_session
        walkin = _create_walkin(sess, user["user_id"])
        r = sess.put(f"{API}/appointments/{walkin['appointment_id']}/queue-status",
                     json={"queue_status": "bogus"}, timeout=20)
        assert r.status_code in (400, 422)


class TestCallNext:
    def test_call_next_promotes_waiting_to_in_progress(self, doctor_session):
        sess, user = doctor_session
        # ensure clean queue by marking any in_progress as done first
        q = sess.get(f"{API}/queue/today", params={"doctor_id": user["user_id"]}, timeout=20).json()
        if q.get("now_serving"):
            sess.put(f"{API}/appointments/{q['now_serving']['appointment_id']}/queue-status",
                     json={"queue_status": "done"}, timeout=20)
        # also mark all current waiting as done so we start clean
        for w in sess.get(f"{API}/queue/today", params={"doctor_id": user["user_id"]}, timeout=20).json().get("waiting", []):
            sess.put(f"{API}/appointments/{w['appointment_id']}/queue-status",
                     json={"queue_status": "done"}, timeout=20)

        # create 2 walk-ins
        w1 = _create_walkin(sess, user["user_id"])
        w2 = _create_walkin(sess, user["user_id"])

        r = sess.post(f"{API}/queue/call-next", params={"doctor_id": user["user_id"]}, timeout=20)
        assert r.status_code == 200, f"{r.status_code} {r.text}"
        d = r.json()
        assert d["now_serving"] is not None
        assert d["now_serving"]["queue_status"] == "in_progress"
        # The one with lower queue_number (w1) should be served first
        assert d["now_serving"]["appointment_id"] == w1["appointment_id"]

        # call-next again — moves w1 to done, promotes w2
        r2 = sess.post(f"{API}/queue/call-next", params={"doctor_id": user["user_id"]}, timeout=20)
        assert r2.status_code == 200
        d2 = r2.json()
        assert d2["now_serving"]["appointment_id"] == w2["appointment_id"]
        assert d2["previous_done"]["appointment_id"] == w1["appointment_id"]

        # call-next when empty — finishes w2, returns null now_serving
        r3 = sess.post(f"{API}/queue/call-next", params={"doctor_id": user["user_id"]}, timeout=20)
        assert r3.status_code == 200
        d3 = r3.json()
        assert d3["now_serving"] is None
        assert d3["previous_done"]["appointment_id"] == w2["appointment_id"]


class TestPhaseARegression:
    def test_doctors_endpoint(self, doctor_session):
        sess, _ = doctor_session
        r = sess.get(f"{API}/doctors", timeout=20)
        assert r.status_code == 200
        assert isinstance(r.json(), list)

    def test_schedules_endpoint(self, doctor_session):
        sess, user = doctor_session
        r = sess.get(f"{API}/schedules/{user['user_id']}", timeout=20)
        assert r.status_code == 200

    def test_slots_endpoint(self, doctor_session):
        sess, user = doctor_session
        # use a Monday in next 7 days
        today = datetime.now(timezone.utc).date()
        for i in range(7):
            d = today + timedelta(days=i)
            if d.weekday() == 0:
                date = d.isoformat()
                break
        r = sess.get(f"{API}/slots", params={"doctor_id": user["user_id"], "date": date}, timeout=20)
        assert r.status_code == 200

    def test_reports_endpoint(self, doctor_session):
        sess, _ = doctor_session
        r = sess.get(f"{API}/reports/doctors", timeout=20)
        assert r.status_code == 200


def teardown_module(module):
    for sess, apt_id in created_apts:
        try:
            sess.delete(f"{API}/appointments/{apt_id}", timeout=10)
        except Exception:
            pass
