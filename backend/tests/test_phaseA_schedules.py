"""Phase A — Doctor Appointment Management backend tests.
Covers: /api/doctors, /api/schedules/*, /api/slots, /api/appointments/walk-in,
/api/appointments/{id}/reschedule, /api/reports/doctors, plus multi-tenant isolation.
"""
import os
import time
import uuid
import pytest
import requests
from datetime import datetime, timezone, timedelta

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL", "https://clinic-dashboard-83.preview.emergentagent.com").rstrip("/")
API = f"{BASE_URL}/api"

DOCTOR = {"email": "doctor@demo.com", "password": "demo123"}
RECEPT = {"email": "receptionist@demo.com", "password": "demo123"}


def _login(creds):
    s = requests.Session()
    r = s.post(f"{API}/auth/login", json=creds, timeout=20)
    assert r.status_code == 200, f"login failed: {r.status_code} {r.text}"
    return s, r.json()


@pytest.fixture(scope="module")
def doctor_session():
    s, u = _login(DOCTOR)
    yield s, u


@pytest.fixture(scope="module")
def recept_session():
    s, u = _login(RECEPT)
    yield s, u


@pytest.fixture(scope="module")
def second_clinic_session():
    """Sign up a fresh clinic for multi-tenant isolation tests."""
    s = requests.Session()
    email = f"phaseA_{uuid.uuid4().hex[:8]}@example.com"
    payload = {
        "email": email,
        "password": "demo123",
        "name": "Other Clinic Admin",
        "clinic_name": f"OtherClinic_{uuid.uuid4().hex[:6]}",
        "role": "admin",
    }
    r = s.post(f"{API}/auth/signup", json=payload, timeout=20)
    assert r.status_code == 200, r.text
    yield s, r.json()


# ---------- /api/doctors ----------
class TestDoctors:
    def test_list_doctors_returns_clinic_only(self, doctor_session):
        s, _ = doctor_session
        r = s.get(f"{API}/doctors")
        assert r.status_code == 200
        docs = r.json()
        assert isinstance(docs, list) and len(docs) >= 1
        roles = {d["role"] for d in docs}
        assert roles.issubset({"admin", "doctor"})
        clinic_ids = {d["clinic_id"] for d in docs}
        assert clinic_ids == {"clinic_demo"}
        # demo doctor must be present
        assert any(d["user_id"] == "user_demo_doctor" for d in docs)

    def test_second_clinic_cannot_see_demo_doctors(self, second_clinic_session):
        s, u = second_clinic_session
        r = s.get(f"{API}/doctors")
        assert r.status_code == 200
        for d in r.json():
            assert d["clinic_id"] == u["clinic_id"]
        # demo doctor must not appear
        assert not any(d["user_id"] == "user_demo_doctor" for d in r.json())


# ---------- /api/schedules ----------
class TestSchedules:
    def test_get_default_schedule(self, doctor_session):
        s, _ = doctor_session
        r = s.get(f"{API}/schedules/user_demo_doctor")
        assert r.status_code == 200
        body = r.json()
        assert body["doctor_id"] == "user_demo_doctor"
        assert body["clinic_id"] == "clinic_demo"
        assert body["slot_duration_minutes"] in (5,10,15,20,30,45,60)
        assert "mon" in body["weekly_hours"]
        assert isinstance(body.get("leaves", []), list)

    def test_get_schedule_other_clinic_404(self, second_clinic_session):
        s, _ = second_clinic_session
        r = s.get(f"{API}/schedules/user_demo_doctor")
        assert r.status_code == 404

    def test_put_schedule_invalid_duration(self, doctor_session):
        s, _ = doctor_session
        r = s.put(f"{API}/schedules/user_demo_doctor", json={"slot_duration_minutes": 7})
        assert r.status_code == 400

    def test_put_schedule_invalid_hhmm(self, doctor_session):
        s, _ = doctor_session
        r = s.put(f"{API}/schedules/user_demo_doctor", json={
            "weekly_hours": {"mon": [{"start": "25:00", "end": "26:00"}]}
        })
        assert r.status_code == 400

    def test_put_schedule_doctor_other_403(self, doctor_session, second_clinic_session):
        """Doctor of demo clinic should NOT edit a doctor in another clinic — gets 404 (not found in their clinic)."""
        s, _ = doctor_session
        _, u2 = second_clinic_session
        r = s.put(f"{API}/schedules/{u2['user_id']}", json={"slot_duration_minutes": 30})
        # The doctor isn't in clinic_demo -> 404
        assert r.status_code == 404

    def test_put_schedule_upsert_ok(self, doctor_session):
        s, _ = doctor_session
        payload = {
            "slot_duration_minutes": 20,
            "weekly_hours": {
                "mon": [{"start": "09:00", "end": "12:00"}],
                "tue": [{"start": "10:00", "end": "13:00"}],
                "wed": [{"start": "09:00", "end": "12:00"}],
                "thu": [{"start": "09:00", "end": "12:00"}],
                "fri": [{"start": "09:00", "end": "12:00"}],
                "sat": [],
                "sun": [],
            },
            "leaves": [],
        }
        r = s.put(f"{API}/schedules/user_demo_doctor", json=payload)
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["slot_duration_minutes"] == 20
        assert body["weekly_hours"]["mon"][0]["start"] == "09:00"
        # GET-verify persistence
        r2 = s.get(f"{API}/schedules/user_demo_doctor")
        assert r2.status_code == 200
        assert r2.json()["slot_duration_minutes"] == 20

    def test_receptionist_cannot_put_schedule(self, recept_session):
        s, _ = recept_session
        r = s.put(f"{API}/schedules/user_demo_doctor", json={"slot_duration_minutes": 30})
        assert r.status_code == 403


# ---------- /api/slots ----------
class TestSlots:
    def _next_weekday(self, weekday):  # 0=Mon
        today = datetime.now(timezone.utc).date()
        diff = (weekday - today.weekday()) % 7 or 7
        return today + timedelta(days=diff)

    def test_slots_for_monday(self, doctor_session):
        s, _ = doctor_session
        # After test_put_schedule_upsert_ok mon = 09:00-12:00 @ 20min = 9 slots
        mon = self._next_weekday(0)
        r = s.get(f"{API}/slots", params={"doctor_id": "user_demo_doctor", "date": mon.isoformat()})
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["on_leave"] is False
        assert isinstance(body["slots"], list) and len(body["slots"]) > 0
        # first slot starts at 09:00 and is available
        assert body["slots"][0]["time"] == "09:00"
        assert body["slots"][0]["available"] is True

    def test_slots_sunday_empty(self, doctor_session):
        s, _ = doctor_session
        sun = self._next_weekday(6)
        r = s.get(f"{API}/slots", params={"doctor_id": "user_demo_doctor", "date": sun.isoformat()})
        assert r.status_code == 200
        body = r.json()
        assert body["slots"] == []
        assert body["on_leave"] is False

    def test_slots_leave_day(self, doctor_session):
        s, _ = doctor_session
        leave_day = (datetime.now(timezone.utc).date() + timedelta(days=30)).isoformat()
        # add leave
        r1 = s.put(f"{API}/schedules/user_demo_doctor", json={"leaves": [leave_day]})
        assert r1.status_code == 200
        r2 = s.get(f"{API}/slots", params={"doctor_id": "user_demo_doctor", "date": leave_day})
        assert r2.status_code == 200
        body = r2.json()
        assert body["on_leave"] is True
        assert body["slots"] == []
        # cleanup
        s.put(f"{API}/schedules/user_demo_doctor", json={"leaves": []})

    def test_slots_other_clinic_doctor_404(self, second_clinic_session):
        s, _ = second_clinic_session
        d = (datetime.now(timezone.utc).date() + timedelta(days=2)).isoformat()
        r = s.get(f"{API}/slots", params={"doctor_id": "user_demo_doctor", "date": d})
        assert r.status_code == 404

    def test_slots_invalid_date_400(self, doctor_session):
        s, _ = doctor_session
        r = s.get(f"{API}/slots", params={"doctor_id": "user_demo_doctor", "date": "bad-date"})
        assert r.status_code == 400


# ---------- /api/appointments/walk-in ----------
class TestWalkIn:
    def test_walkin_queue_increment(self, doctor_session):
        s, _ = doctor_session
        # find a patient
        pr = s.get(f"{API}/patients", params={"limit": 5})
        assert pr.status_code == 200
        pats = pr.json()["items"]
        assert len(pats) >= 2
        # Use a unique pseudo-doctor scenario: create two walk-ins for demo doctor today
        # NOTE: queue increments per (clinic, doctor, date) — may already have walk-ins from prior runs
        r1 = s.post(f"{API}/appointments/walk-in", json={
            "patient_id": pats[0]["patient_id"], "reason": "TEST walkin #1"
        })
        assert r1.status_code == 200, r1.text
        a1 = r1.json()
        assert a1["type"] == "walk_in"
        assert a1["queue_number"] >= 1
        assert "appointment_id" in a1

        r2 = s.post(f"{API}/appointments/walk-in", json={
            "patient_id": pats[1]["patient_id"], "reason": "TEST walkin #2"
        })
        assert r2.status_code == 200
        a2 = r2.json()
        assert a2["queue_number"] == a1["queue_number"] + 1

        # cleanup
        for a in (a1, a2):
            s.delete(f"{API}/appointments/{a['appointment_id']}")

    def test_walkin_unknown_patient_404(self, doctor_session):
        s, _ = doctor_session
        r = s.post(f"{API}/appointments/walk-in", json={"patient_id": "pat_doesnotexist", "reason": "x"})
        assert r.status_code == 404


# ---------- /api/appointments (regression + filter + reschedule) ----------
class TestAppointmentsAndReschedule:
    def test_create_default_type_scheduled(self, doctor_session):
        s, _ = doctor_session
        pr = s.get(f"{API}/patients", params={"limit": 1})
        pat = pr.json()["items"][0]
        future = (datetime.now(timezone.utc) + timedelta(days=7)).replace(hour=10, minute=0, second=0, microsecond=0)
        r = s.post(f"{API}/appointments", json={
            "patient_id": pat["patient_id"],
            "date_time": future.isoformat(),
            "duration_minutes": 30,
            "reason": "TEST regression",
        })
        assert r.status_code == 200, r.text
        apt = r.json()
        assert apt["type"] == "scheduled"
        assert apt["status"] == "scheduled"
        self._created_id = apt["appointment_id"]
        self._created_dt = future.isoformat()
        self._created_pat = pat["patient_id"]
        # store on class for later tests
        TestAppointmentsAndReschedule.shared = {
            "id": apt["appointment_id"], "dt": future.isoformat(),
            "patient_id": pat["patient_id"],
        }

    def test_list_with_doctor_filter(self, doctor_session):
        s, _ = doctor_session
        r = s.get(f"{API}/appointments", params={"doctor_id": "user_demo_doctor"})
        assert r.status_code == 200
        for a in r.json():
            assert a["doctor_id"] == "user_demo_doctor"

    def test_reschedule_collision_409(self, doctor_session):
        s, _ = doctor_session
        # create a second appt that collides with TestCreate's slot
        shared = TestAppointmentsAndReschedule.shared
        # First book a different slot to reschedule INTO shared slot
        new_dt = (datetime.now(timezone.utc) + timedelta(days=8)).replace(hour=11, minute=0, second=0, microsecond=0).isoformat()
        r1 = s.post(f"{API}/appointments", json={
            "patient_id": shared["patient_id"], "date_time": new_dt, "reason": "TEST coll"
        })
        assert r1.status_code == 200
        second_id = r1.json()["appointment_id"]
        # Try to reschedule into the original (already booked) datetime — must 409
        r2 = s.put(f"{API}/appointments/{second_id}/reschedule", json={
            "date_time": shared["dt"], "doctor_id": "user_demo_doctor"
        })
        assert r2.status_code == 409, r2.text
        # cleanup
        s.delete(f"{API}/appointments/{second_id}")

    def test_reschedule_success_sets_rescheduled_from(self, doctor_session):
        s, _ = doctor_session
        shared = TestAppointmentsAndReschedule.shared
        new_dt = (datetime.now(timezone.utc) + timedelta(days=9)).replace(hour=14, minute=0, second=0, microsecond=0).isoformat()
        r = s.put(f"{API}/appointments/{shared['id']}/reschedule", json={
            "date_time": new_dt, "doctor_id": "user_demo_doctor"
        })
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["date_time"] == new_dt
        assert body.get("rescheduled_from") == shared["dt"]
        # cleanup
        s.delete(f"{API}/appointments/{shared['id']}")

    def test_clinic_cross_appointment_404(self, doctor_session, second_clinic_session):
        s1, _ = doctor_session
        s2, _ = second_clinic_session
        # second clinic cannot see/cancel demo appts
        r = s2.put(f"{API}/appointments/apt_nonexistent/status", json={"status": "completed"})
        assert r.status_code == 404


# ---------- /api/reports/doctors ----------
class TestReports:
    def test_reports_for_doctor_admin(self, doctor_session):
        s, _ = doctor_session
        r = s.get(f"{API}/reports/doctors")
        assert r.status_code == 200
        data = r.json()
        assert isinstance(data, list)
        # demo doctor should be present
        assert any(d.get("doctor_id") == "user_demo_doctor" for d in data)
        for d in data:
            for k in ("total", "completed", "cancelled", "no_show", "scheduled", "walk_ins"):
                assert k in d
                assert isinstance(d[k], int)

    def test_reports_403_for_receptionist(self, recept_session):
        s, _ = recept_session
        r = s.get(f"{API}/reports/doctors")
        assert r.status_code == 403

    def test_reports_isolated_to_clinic(self, second_clinic_session):
        s, _ = second_clinic_session
        r = s.get(f"{API}/reports/doctors")
        assert r.status_code == 200
        # No clinic_demo doctor should leak
        for d in r.json():
            assert d.get("doctor_id") != "user_demo_doctor"
