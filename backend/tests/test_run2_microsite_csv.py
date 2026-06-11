"""
Run 2 Branding Suite tests:
- Public microsite endpoints (/api/public/clinic/{slug}/*)
- Public booking
- /clinic/slug uniqueness & validation
- Patient CSV import preview + commit
- Multi-tenant isolation regression
"""
import os
import io
import uuid
import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL") or "https://clinic-dashboard-83.preview.emergentagent.com"
BASE_URL = BASE_URL.rstrip("/")
API = f"{BASE_URL}/api"

DOCTOR = {"email": "doctor@demo.com", "password": "demo123"}
RECEP = {"email": "receptionist@demo.com", "password": "demo123"}


def _login(creds):
    s = requests.Session()
    r = s.post(f"{API}/auth/login", json=creds, timeout=20)
    assert r.status_code == 200, f"Login failed for {creds['email']}: {r.status_code} {r.text}"
    return s, r.json()


@pytest.fixture(scope="session")
def doctor_session():
    s, me = _login(DOCTOR)
    return s, me


@pytest.fixture(scope="session")
def recep_session():
    s, me = _login(RECEP)
    return s, me


@pytest.fixture(scope="session")
def demo_slug(doctor_session):
    s, _ = doctor_session
    r = s.get(f"{API}/clinic/settings", timeout=15)
    assert r.status_code == 200
    j = r.json()
    slug = j.get("slug")
    assert slug, f"Demo clinic missing slug after backfill: {j}"
    return slug


# ---------- Public clinic profile ----------
class TestPublicMicrosite:
    def test_public_profile_returns_basic_fields(self, demo_slug):
        r = requests.get(f"{API}/public/clinic/{demo_slug}", timeout=15)
        assert r.status_code == 200, r.text
        j = r.json()
        assert j.get("name")
        # status, slug fields expected
        assert "status" in j
        assert j.get("slug") == demo_slug
        # No PII like owner_id should not leak email
        assert "email" not in j

    def test_public_profile_unknown_slug_404(self):
        r = requests.get(f"{API}/public/clinic/this-does-not-exist-{uuid.uuid4().hex[:6]}", timeout=15)
        assert r.status_code == 404

    def test_public_doctors_list(self, demo_slug):
        r = requests.get(f"{API}/public/clinic/{demo_slug}/doctors", timeout=15)
        assert r.status_code == 200
        docs = r.json()
        assert isinstance(docs, list)
        assert len(docs) >= 1
        for d in docs:
            assert "user_id" in d and "name" in d and "role" in d
            assert d["role"] in ("admin", "doctor")
            # No PII
            assert "email" not in d
            assert "password_hash" not in d

    def test_public_slots_grid(self, demo_slug):
        # pick first doctor
        r = requests.get(f"{API}/public/clinic/{demo_slug}/doctors", timeout=15)
        doctor_id = r.json()[0]["user_id"]
        # use next monday to get an open day reliably
        from datetime import datetime, timedelta, timezone
        d = datetime.now(timezone.utc).date()
        # advance to next monday
        while d.weekday() != 0:
            d = d + timedelta(days=1)
        date_str = d.isoformat()
        r = requests.get(f"{API}/public/clinic/{demo_slug}/slots", params={"doctor_id": doctor_id, "date": date_str}, timeout=15)
        assert r.status_code == 200, r.text
        j = r.json()
        assert "slots" in j
        assert isinstance(j["slots"], list)
        # Each slot has 'time' and 'available'
        if j["slots"]:
            assert "time" in j["slots"][0]
            assert "available" in j["slots"][0]


# ---------- Slug update ----------
class TestClinicSlug:
    def test_settings_backfills_slug(self, doctor_session):
        s, _ = doctor_session
        r = s.get(f"{API}/clinic/settings", timeout=15)
        assert r.status_code == 200
        assert r.json().get("slug")

    def test_receptionist_cannot_set_slug(self, recep_session):
        s, _ = recep_session
        r = s.put(f"{API}/clinic/slug", json={"slug": "newslugtest"}, timeout=15)
        assert r.status_code == 403, f"Receptionist should get 403, got {r.status_code}"

    def test_slug_min_3_chars(self, doctor_session):
        s, _ = doctor_session
        r = s.put(f"{API}/clinic/slug", json={"slug": "ab"}, timeout=15)
        assert r.status_code == 400

    def test_slug_uniqueness_409(self, doctor_session):
        # Create a second clinic via signup and try to take demo slug
        email = f"test_{uuid.uuid4().hex[:8]}@example.com"
        s2 = requests.Session()
        r = s2.post(f"{API}/auth/signup", json={
            "email": email, "password": "Test1234!", "name": "Tester",
            "clinic_name": f"Tester Clinic {uuid.uuid4().hex[:6]}", "role": "admin",
        }, timeout=20)
        assert r.status_code == 200, r.text
        # Try to take demo's slug
        sd, _ = doctor_session
        demo = sd.get(f"{API}/clinic/settings", timeout=15).json()
        demo_slug = demo["slug"]
        r2 = s2.put(f"{API}/clinic/slug", json={"slug": demo_slug}, timeout=15)
        assert r2.status_code == 409, f"Expected 409 for collision; got {r2.status_code} {r2.text}"

        # And signup creates a fresh non-conflicting slug
        r3 = s2.get(f"{API}/clinic/settings", timeout=15)
        assert r3.status_code == 200
        assert r3.json().get("slug")
        assert r3.json()["slug"] != demo_slug


# ---------- Public booking ----------
class TestPublicBooking:
    def test_book_creates_patient_and_appointment(self, demo_slug, doctor_session):
        sd, _ = doctor_session
        docs = requests.get(f"{API}/public/clinic/{demo_slug}/doctors", timeout=15).json()
        doctor_id = docs[0]["user_id"]
        from datetime import datetime, timedelta, timezone
        d = datetime.now(timezone.utc).date() + timedelta(days=2)
        # use 14:33 - very unlikely to collide with seeded slots
        dt = f"{d.isoformat()}T14:33:00"
        unique_phone = "9" + str(uuid.uuid4().int)[:9]
        payload = {
            "patient_name": f"TEST_Microsite_{uuid.uuid4().hex[:6]}",
            "phone": unique_phone,
            "doctor_id": doctor_id,
            "date_time": dt,
            "reason": "headache",
            "age": 30,
            "gender": "male",
        }
        r = requests.post(f"{API}/public/clinic/{demo_slug}/book", json=payload, timeout=20)
        assert r.status_code == 200, r.text
        j = r.json()
        assert j.get("ok") is True
        assert "appointment" in j
        assert j.get("sms_sent") in (True, False)  # must not throw 500
        apt_id = j["appointment"]["appointment_id"]
        assert j["appointment"].get("source") == "microsite"

        # Appointment shows up in authenticated /appointments
        r2 = sd.get(f"{API}/appointments", params={"start": f"{d.isoformat()}T00:00:00", "end": f"{d.isoformat()}T23:59:59"}, timeout=15)
        assert r2.status_code == 200
        ids = [a["appointment_id"] for a in r2.json()]
        assert apt_id in ids, "Microsite-created appointment must appear in authenticated /appointments"

        # Double-booking same slot returns 409
        payload2 = {**payload, "patient_name": "TEST_Another", "phone": "9" + str(uuid.uuid4().int)[:9]}
        r3 = requests.post(f"{API}/public/clinic/{demo_slug}/book", json=payload2, timeout=20)
        assert r3.status_code == 409, f"Expected 409 collision, got {r3.status_code} {r3.text}"

        # Patient appears in authenticated /patients search by phone last 10
        last10 = unique_phone[-10:]
        r4 = sd.get(f"{API}/patients", params={"q": last10}, timeout=15)
        assert r4.status_code == 200
        items = r4.json().get("items", [])
        assert any(last10 in (p.get("phone","")) for p in items), "Microsite patient must appear in /patients"

        # cleanup
        sd.delete(f"{API}/appointments/{apt_id}", timeout=15)

    def test_book_blocked_when_clinic_closed(self, demo_slug, doctor_session):
        sd, _ = doctor_session
        # set status to closed
        r = sd.put(f"{API}/clinic/status", json={"status": "closed", "status_message": "test", "notify_patients": False}, timeout=15)
        assert r.status_code == 200, r.text
        try:
            docs = requests.get(f"{API}/public/clinic/{demo_slug}/doctors", timeout=15).json()
            doctor_id = docs[0]["user_id"]
            from datetime import datetime, timedelta, timezone
            d = datetime.now(timezone.utc).date() + timedelta(days=3)
            dt = f"{d.isoformat()}T10:00:00"
            r2 = requests.post(f"{API}/public/clinic/{demo_slug}/book", json={
                "patient_name": "TEST_BlockedBook", "phone": "9" + str(uuid.uuid4().int)[:9],
                "doctor_id": doctor_id, "date_time": dt,
            }, timeout=15)
            assert r2.status_code == 409, f"Booking should be blocked when closed, got {r2.status_code}"
            # slots endpoint returns closed:true
            r3 = requests.get(f"{API}/public/clinic/{demo_slug}/slots", params={"doctor_id": doctor_id, "date": d.isoformat()}, timeout=15)
            assert r3.status_code == 200
            j = r3.json()
            assert j.get("closed") is True
            assert j.get("status") == "closed"
        finally:
            sd.put(f"{API}/clinic/status", json={"status": "open", "status_message": "", "notify_patients": False}, timeout=15)


# ---------- CSV Import ----------
def _csv_bytes(rows, header=None):
    header = header or "Name,Phone,Age,Gender,Address,Blood_Group"
    body = header + "\n" + "\n".join(rows)
    return body.encode("utf-8")


class TestCSVImport:
    def test_preview_parses_and_dedupes(self, doctor_session):
        s, _ = doctor_session
        # Seed an existing patient phone
        existing_phone = "9" + str(uuid.uuid4().int)[:9]
        r = s.post(f"{API}/patients", json={
            "name": "TEST_Existing", "age": 25, "gender": "male", "phone": existing_phone, "address": ""
        }, timeout=15)
        assert r.status_code == 200

        rows = [
            f"TEST_CSV_New1,9{uuid.uuid4().int % 1000000000:09d},22,female,,",
            f"TEST_CSV_Dup,{existing_phone},33,male,,",
            "TEST_CSV_BadAge,9999999999,not_a_number,male,,",
            ",1234567890,30,male,,",  # missing name -> error
        ]
        csv_data = _csv_bytes(rows)
        files = {"file": ("test.csv", csv_data, "text/csv")}
        r = s.post(f"{API}/patients/import/preview", files=files, timeout=20)
        assert r.status_code == 200, r.text
        j = r.json()
        assert "summary" in j and "rows" in j
        assert j["summary"]["total"] == 4
        assert j["summary"]["duplicates"] >= 1
        assert j["summary"]["errors"] >= 1

    def test_preview_rejects_large_file(self, doctor_session):
        s, _ = doctor_session
        big = b"a" * (5 * 1024 * 1024 + 100)
        files = {"file": ("big.csv", big, "text/csv")}
        r = s.post(f"{API}/patients/import/preview", files=files, timeout=20)
        assert r.status_code == 413

    def test_commit_skip_duplicates_creates_only_new(self, doctor_session):
        s, _ = doctor_session
        existing_phone = "9" + str(uuid.uuid4().int)[:9]
        r = s.post(f"{API}/patients", json={
            "name": "TEST_ExistingForCommit", "age": 30, "gender": "male", "phone": existing_phone,
        }, timeout=15)
        assert r.status_code == 200
        new_phone1 = "9" + str(uuid.uuid4().int % 10**9).zfill(9)
        new_phone2 = "9" + str(uuid.uuid4().int % 10**9).zfill(9)
        unique_name = f"TEST_CSV_Commit_{uuid.uuid4().hex[:6]}"
        rows = [
            f"{unique_name}_A,{new_phone1},29,female,,",
            f"{unique_name}_B,{new_phone2},31,male,,",
            f"{unique_name}_C,{existing_phone},45,male,,",  # duplicate
        ]
        csv_data = _csv_bytes(rows)
        files = {"file": ("c.csv", csv_data, "text/csv")}
        r = s.post(f"{API}/patients/import?skip_duplicates=true", files=files, timeout=30)
        assert r.status_code == 200, r.text
        j = r.json()
        assert j.get("ok") is True
        assert j["created"] == 2
        assert j["skipped"] == 1

        # New patient appears in list
        r = s.get(f"{API}/patients", params={"q": unique_name + "_A"}, timeout=15)
        items = r.json().get("items", [])
        assert any((unique_name + "_A") in p["name"] for p in items)

    def test_receptionist_cannot_import(self, recep_session):
        s, _ = recep_session
        csv_data = _csv_bytes(["TEST,9999999999,30,male,,"])
        files = {"file": ("c.csv", csv_data, "text/csv")}
        r = s.post(f"{API}/patients/import", files=files, timeout=15)
        assert r.status_code == 403


# ---------- Multi-tenant isolation ----------
class TestTenantIsolation:
    def test_other_clinic_cannot_see_demo_patients(self, doctor_session):
        # Create new clinic via signup
        email = f"tenant_{uuid.uuid4().hex[:8]}@example.com"
        s2 = requests.Session()
        r = s2.post(f"{API}/auth/signup", json={
            "email": email, "password": "Test1234!", "name": "Tester",
            "clinic_name": f"Other Clinic {uuid.uuid4().hex[:6]}", "role": "admin",
        }, timeout=20)
        assert r.status_code == 200
        # /patients search should be empty (other clinic has no patients yet)
        r = s2.get(f"{API}/patients", params={"q": "demo"}, timeout=15)
        assert r.status_code == 200
        items = r.json().get("items", [])
        # Demo patients should NOT show up
        sd, _ = doctor_session
        demo_patients = sd.get(f"{API}/patients", timeout=15).json().get("items", [])
        demo_ids = {p["patient_id"] for p in demo_patients}
        other_ids = {p["patient_id"] for p in items}
        assert demo_ids.isdisjoint(other_ids), "Clinic B leaked clinic A patients"


# ---------- Regression smoke ----------
class TestRegression:
    def test_auth_me(self, doctor_session):
        s, me = doctor_session
        r = s.get(f"{API}/auth/me", timeout=10)
        assert r.status_code == 200
        assert r.json()["email"] == DOCTOR["email"]

    def test_list_patients(self, doctor_session):
        s, _ = doctor_session
        r = s.get(f"{API}/patients", timeout=15)
        assert r.status_code == 200
        assert "items" in r.json()

    def test_list_appointments(self, doctor_session):
        s, _ = doctor_session
        r = s.get(f"{API}/appointments", timeout=15)
        assert r.status_code == 200

    def test_clinic_settings(self, doctor_session):
        s, _ = doctor_session
        r = s.get(f"{API}/clinic/settings", timeout=15)
        assert r.status_code == 200
        assert r.json().get("slug")

    def test_doctor_slots(self, doctor_session):
        s, me = doctor_session
        from datetime import datetime, timedelta, timezone
        d = (datetime.now(timezone.utc).date() + timedelta(days=1)).isoformat()
        r = s.get(f"{API}/slots", params={"doctor_id": me["user_id"], "date": d}, timeout=15)
        assert r.status_code == 200
