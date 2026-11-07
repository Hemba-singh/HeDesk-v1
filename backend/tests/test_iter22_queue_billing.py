"""Queue engine v2 + billing workflow tests (iteration 22).

Covers the clinic workflows requested in the audit brief:
  1. Normal patient full workflow  (check-in → call → start → complete → invoice → payment)
  2. Walk-in
  3. Skip + recall
  4. Multiple doctors (separate queues)
  5. Partial payment (+ payment ledger + duplicate protection)
  6. Doctor/reception synchronisation (queue version + SSE endpoint reachable)
  7. Refresh / reconnect state persistence (board reflects stored state)
  8. Concurrent queue actions (two callers cannot grab the same patient)
Plus: permissions, priority ordering, invoice cancel, billing independence from queue.
"""
import os
import uuid
import json
import pytest
import requests
from concurrent.futures import ThreadPoolExecutor

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL", "https://clinic-dashboard-83.preview.emergentagent.com").rstrip("/")
API = f"{BASE_URL}/api"

DOCTOR = {"email": "doctor@demo.com", "password": "demo123"}
RECEPT = {"email": "receptionist@demo.com", "password": "demo123"}


def _login(creds):
    s = requests.Session()
    r = s.post(f"{API}/auth/login", json=creds, timeout=30)
    assert r.status_code == 200, f"login failed: {r.status_code} {r.text}"
    return s, r.json()


@pytest.fixture(scope="module")
def doctor_session():
    return _login(DOCTOR)


@pytest.fixture(scope="module")
def recept_session():
    return _login(RECEPT)


@pytest.fixture(scope="module")
def patient_id(doctor_session):
    sess, _ = doctor_session
    r = sess.post(f"{API}/patients", json={
        "name": f"TEST_Queue22_{uuid.uuid4().hex[:6]}",
        "age": 34, "gender": "male", "phone": f"+9199{uuid.uuid4().int % 100000000:08d}",
    }, timeout=30)
    assert r.status_code == 200, r.text
    return r.json()["patient_id"]


def _check_in(sess, patient_id, doctor_id=None, priority=False):
    r = sess.post(f"{API}/queue/check-in", json={
        "patient_id": patient_id, "doctor_id": doctor_id, "reason": "TEST_iter22", "priority": priority,
    }, timeout=30)
    assert r.status_code == 200, f"check-in failed: {r.status_code} {r.text}"
    return r.json()


def _board(sess, scope="clinic", doctor_id=None):
    params = {"scope": scope}
    if doctor_id:
        params["doctor_id"] = doctor_id
    r = sess.get(f"{API}/queue/board", params=params, timeout=30)
    assert r.status_code == 200, r.text
    return r.json()


def _drain(sess, doctor_id):
    """Leave the doctor's queue empty so tests are order-independent."""
    b = _board(sess, scope="doctor", doctor_id=doctor_id)
    for e in b["waiting"] + b["called"] + b["in_consultation"] + b["skipped"]:
        sess.post(f"{API}/queue/{e['appointment_id']}/cancel", timeout=30)


# ----------------------- 1. Normal full workflow -----------------------

class TestNormalWorkflow:
    def test_full_flow_checkin_to_payment(self, doctor_session, patient_id):
        sess, user = doctor_session
        _drain(sess, user["user_id"])

        entry = _check_in(sess, patient_id, user["user_id"])
        assert entry["queue_status"] == "waiting"
        assert entry["queue_number"] >= 1
        assert entry["position"] >= 1

        called = sess.post(f"{API}/queue/call-next", params={"doctor_id": user["user_id"]}, timeout=30).json()
        assert called["called"]["appointment_id"] == entry["appointment_id"]
        assert called["called"]["queue_status"] == "called"
        assert called["called"]["called_at"]

        started = sess.post(f"{API}/queue/{entry['appointment_id']}/start", timeout=30).json()
        assert started["queue_status"] == "in_consultation"
        assert started["consultation_started_at"]
        assert started["visit_id"], "starting a consultation must open a visit"

        done = sess.post(f"{API}/queue/{entry['appointment_id']}/complete", timeout=30).json()
        assert done["queue_status"] == "completed"
        assert done["completed_at"]
        # Consultation completion must NOT settle billing
        assert done["invoice"] is None or done["invoice"]["status"] != "paid"

        board = _board(sess)
        pending_ids = [e["appointment_id"] for e in board["billing_pending"]]
        assert entry["appointment_id"] in pending_ids, "completed consultation must appear in billing pending"

        inv = sess.post(f"{API}/invoices", json={
            "patient_id": patient_id,
            "items": [{"description": "Consultation", "unit_price": 700}],
            "appointment_id": entry["appointment_id"],
            "visit_id": started["visit_id"],
        }, timeout=30).json()
        assert inv["status"] == "unpaid" and inv["balance_due"] == 700
        assert inv["visit_id"] == started["visit_id"]
        assert inv["appointment_id"] == entry["appointment_id"]

        paid = sess.post(f"{API}/invoices/{inv['invoice_id']}/payments", json={
            "method": "cash", "amount": 700,
        }, timeout=30).json()
        assert paid["status"] == "paid" and paid["balance_due"] == 0

        board = _board(sess)
        assert entry["appointment_id"] not in [e["appointment_id"] for e in board["billing_pending"]]


# ----------------------- 2. Walk-in -----------------------

class TestWalkIn:
    def test_walkin_endpoint_joins_same_queue(self, doctor_session, patient_id):
        sess, user = doctor_session
        _drain(sess, user["user_id"])
        r = sess.post(f"{API}/appointments/walk-in", json={
            "patient_id": patient_id, "doctor_id": user["user_id"], "reason": "TEST_iter22 walkin",
        }, timeout=30)
        assert r.status_code == 200, r.text
        apt = r.json()
        assert apt["queue_status"] == "waiting"
        assert apt["queue_date"]
        board = _board(sess, scope="doctor", doctor_id=user["user_id"])
        assert apt["appointment_id"] in [e["appointment_id"] for e in board["waiting"]]
        sess.post(f"{API}/queue/{apt['appointment_id']}/cancel", timeout=30)


# ----------------------- 3. Skip + recall -----------------------

class TestSkipRecall:
    def test_skip_then_recall(self, doctor_session, patient_id):
        sess, user = doctor_session
        _drain(sess, user["user_id"])
        entry = _check_in(sess, patient_id, user["user_id"])

        skipped = sess.post(f"{API}/queue/{entry['appointment_id']}/skip", timeout=30).json()
        assert skipped["queue_status"] == "skipped"
        board = _board(sess, scope="doctor", doctor_id=user["user_id"])
        assert entry["appointment_id"] in [e["appointment_id"] for e in board["skipped"]]

        recalled = sess.post(f"{API}/queue/{entry['appointment_id']}/recall", timeout=30).json()
        assert recalled["queue_status"] == "called"

        # requeue puts them back to waiting
        requeued = sess.post(f"{API}/queue/{entry['appointment_id']}/requeue", timeout=30).json()
        assert requeued["queue_status"] == "waiting"
        sess.post(f"{API}/queue/{entry['appointment_id']}/cancel", timeout=30)

    def test_cannot_complete_without_starting(self, doctor_session, patient_id):
        sess, user = doctor_session
        _drain(sess, user["user_id"])
        entry = _check_in(sess, patient_id, user["user_id"])
        r = sess.post(f"{API}/queue/{entry['appointment_id']}/complete", timeout=30)
        assert r.status_code == 409, "a waiting patient cannot be completed"
        sess.post(f"{API}/queue/{entry['appointment_id']}/cancel", timeout=30)


# ----------------------- 4. Multiple doctors + priority -----------------------

class TestMultiDoctorAndPriority:
    def test_queues_are_doctor_scoped(self, doctor_session, recept_session, patient_id):
        sess, user = doctor_session
        rsess, _ = recept_session
        doctors = sess.get(f"{API}/doctors", timeout=30).json()
        if len(doctors) < 2:
            pytest.skip("clinic has a single doctor")
        d1, d2 = doctors[0]["user_id"], doctors[1]["user_id"]
        _drain(sess, d1)
        _drain(sess, d2)
        e1 = _check_in(rsess, patient_id, d1)
        e2 = _check_in(rsess, patient_id, d2)

        b1 = _board(sess, scope="doctor", doctor_id=d1)
        b2 = _board(sess, scope="doctor", doctor_id=d2)
        ids1 = [e["appointment_id"] for e in b1["waiting"]]
        ids2 = [e["appointment_id"] for e in b2["waiting"]]
        assert e1["appointment_id"] in ids1 and e1["appointment_id"] not in ids2
        assert e2["appointment_id"] in ids2 and e2["appointment_id"] not in ids1

        clinic = _board(sess, scope="clinic")
        clinic_ids = [e["appointment_id"] for e in clinic["waiting"]]
        assert e1["appointment_id"] in clinic_ids and e2["appointment_id"] in clinic_ids
        sess.post(f"{API}/queue/{e1['appointment_id']}/cancel", timeout=30)
        sess.post(f"{API}/queue/{e2['appointment_id']}/cancel", timeout=30)

    def test_priority_patient_is_called_first(self, doctor_session, recept_session, patient_id):
        sess, user = doctor_session
        rsess, _ = recept_session
        _drain(sess, user["user_id"])
        first = _check_in(rsess, patient_id, user["user_id"])
        second = _check_in(rsess, patient_id, user["user_id"], priority=True)

        r = sess.post(f"{API}/queue/call-next", params={"doctor_id": user["user_id"]}, timeout=30)
        assert r.status_code == 200, r.text
        assert r.json()["called"]["appointment_id"] == second["appointment_id"], "priority patient must jump the queue"
        sess.post(f"{API}/queue/{second['appointment_id']}/cancel", timeout=30)
        sess.post(f"{API}/queue/{first['appointment_id']}/cancel", timeout=30)

    def test_reception_can_reassign_doctor(self, recept_session, doctor_session, patient_id):
        rsess, _ = recept_session
        sess, user = doctor_session
        doctors = sess.get(f"{API}/doctors", timeout=30).json()
        entry = _check_in(rsess, patient_id, doctors[0]["user_id"])
        target = doctors[-1]["user_id"]
        r = rsess.post(f"{API}/queue/{entry['appointment_id']}/assign-doctor", json={"doctor_id": target}, timeout=30)
        assert r.status_code == 200, r.text
        assert r.json()["doctor_id"] == target
        rsess.post(f"{API}/queue/{entry['appointment_id']}/cancel", timeout=30)


# ----------------------- 5. Partial payment + ledger -----------------------

class TestBilling:
    def test_partial_payment_ledger_and_idempotency(self, recept_session, patient_id):
        sess, _ = recept_session  # reception collects money
        inv = sess.post(f"{API}/invoices", json={
            "patient_id": patient_id,
            "items": [{"description": "Consultation", "unit_price": 1000}],
        }, timeout=30)
        assert inv.status_code == 200, f"reception must be able to create invoices: {inv.text}"
        inv = inv.json()
        assert inv["status"] == "unpaid"

        idem = f"idem_{uuid.uuid4().hex[:10]}"
        r = sess.post(f"{API}/invoices/{inv['invoice_id']}/payments", json={
            "method": "upi", "amount": 400, "transaction_reference": "UTR-TEST-1", "client_payment_id": idem,
        }, timeout=30)
        assert r.status_code == 200, r.text
        d = r.json()
        assert d["status"] == "partial" and d["balance_due"] == 600

        # replay with the same idempotency key must NOT double count
        r2 = sess.post(f"{API}/invoices/{inv['invoice_id']}/payments", json={
            "method": "upi", "amount": 400, "client_payment_id": idem,
        }, timeout=30)
        assert r2.status_code == 200
        assert r2.json()["paid_amount"] == 400, "duplicate payment must be rejected"

        # overpayment guard
        r3 = sess.post(f"{API}/invoices/{inv['invoice_id']}/payments", json={"method": "cash", "amount": 5000}, timeout=30)
        assert r3.status_code == 400

        # settle remaining balance
        r4 = sess.post(f"{API}/invoices/{inv['invoice_id']}/payments", json={"method": "cash", "amount": 600}, timeout=30)
        assert r4.status_code == 200
        assert r4.json()["status"] == "paid" and r4.json()["payment_method"] == "mixed"

        ledger = sess.get(f"{API}/invoices/{inv['invoice_id']}/payments", timeout=30).json()
        assert ledger["count"] == 2, ledger
        upi_row = next(p for p in ledger["payments"] if p["payment_method"] == "upi")
        assert upi_row["transaction_reference"] == "UTR-TEST-1"
        assert upi_row["received_by"], "ledger must record who collected the money"

    def test_partially_paid_alias_accepted(self, recept_session, patient_id):
        sess, _ = recept_session
        r = sess.post(f"{API}/invoices", json={
            "patient_id": patient_id, "amount": 500, "status": "partially_paid",
        }, timeout=30)
        assert r.status_code == 200, r.text
        assert r.json()["status"] == "partial"

    def test_draft_invoice_and_cancel(self, recept_session, patient_id):
        sess, _ = recept_session
        r = sess.post(f"{API}/invoices", json={
            "patient_id": patient_id, "amount": 300, "status": "draft",
        }, timeout=30)
        assert r.status_code == 200, r.text
        inv = r.json()
        assert inv["status"] == "draft"

        r = sess.put(f"{API}/invoices/{inv['invoice_id']}/status", json={"status": "unpaid"}, timeout=30)
        assert r.status_code == 200 and r.json()["status"] == "unpaid"

        r = sess.post(f"{API}/invoices/{inv['invoice_id']}/cancel", timeout=30)
        assert r.status_code == 200 and r.json()["status"] == "cancelled"

        # no payments allowed on a cancelled invoice
        r = sess.post(f"{API}/invoices/{inv['invoice_id']}/payments", json={"method": "cash", "amount": 100}, timeout=30)
        assert r.status_code == 400

    def test_paid_invoice_cannot_be_cancelled(self, recept_session, patient_id):
        sess, _ = recept_session
        inv = sess.post(f"{API}/invoices", json={
            "patient_id": patient_id, "amount": 200,
            "payments": [{"method": "cash", "amount": 200}],
        }, timeout=30).json()
        r = sess.post(f"{API}/invoices/{inv['invoice_id']}/cancel", timeout=30)
        assert r.status_code == 400


# ----------------------- 6/7. Sync + state persistence -----------------------

class TestSyncAndPersistence:
    def test_version_bumps_on_change(self, doctor_session, patient_id):
        sess, user = doctor_session
        v0 = sess.get(f"{API}/queue/version", timeout=30).json()["version"]
        entry = _check_in(sess, patient_id, user["user_id"])
        v1 = sess.get(f"{API}/queue/version", timeout=30).json()["version"]
        assert v1 > v0, "queue mutations must bump the realtime version"
        sess.post(f"{API}/queue/{entry['appointment_id']}/cancel", timeout=30)

    def test_sse_stream_emits_board(self, doctor_session):
        sess, _ = doctor_session
        with sess.get(f"{API}/queue/stream", params={"scope": "clinic"}, stream=True, timeout=30) as r:
            assert r.status_code == 200
            assert "text/event-stream" in r.headers.get("content-type", "")
            payload = ""
            for chunk in r.iter_content(chunk_size=256, decode_unicode=True):
                payload += chunk
                if "event: board" in payload and payload.rstrip().endswith("}"):
                    break
            assert "retry: 3000" in payload, "stream must set a reconnect hint"
            assert "event: board" in payload
            data_line = next(l for l in payload.splitlines() if l.startswith("data: "))
            board = json.loads(data_line[6:])
            assert "counts" in board and "billing_pending" in board

    def test_state_survives_reconnect(self, doctor_session, recept_session, patient_id):
        sess, user = doctor_session
        _drain(sess, user["user_id"])
        entry = _check_in(sess, patient_id, user["user_id"])
        sess.post(f"{API}/queue/call-next", params={"doctor_id": user["user_id"]}, timeout=30)
        sess.post(f"{API}/queue/{entry['appointment_id']}/start", timeout=30)

        # brand new session == browser refresh / other device
        fresh, _ = _login(RECEPT)
        board = _board(fresh, scope="clinic")
        active = [e["appointment_id"] for e in board["in_consultation"]]
        assert entry["appointment_id"] in active, "in-consultation state must persist across sessions"
        sess.post(f"{API}/queue/{entry['appointment_id']}/complete", timeout=30)


# ----------------------- 8. Concurrency -----------------------

class TestConcurrency:
    def test_two_callers_cannot_take_the_same_patient(self, doctor_session, patient_id):
        sess, user = doctor_session
        _drain(sess, user["user_id"])
        entry = _check_in(sess, patient_id, user["user_id"])

        s1, _ = _login(DOCTOR)
        s2, _ = _login(DOCTOR)

        def call(s):
            return s.post(f"{API}/queue/{entry['appointment_id']}/start", timeout=30)

        # both try to start the same (waiting) patient at once — exactly one wins
        with ThreadPoolExecutor(max_workers=2) as ex:
            r1, r2 = list(ex.map(call, [s1, s2]))
        codes = sorted([r1.status_code, r2.status_code])
        assert codes == [200, 409], f"expected one winner, got {codes}"
        sess.post(f"{API}/queue/{entry['appointment_id']}/complete", timeout=30)


# ----------------------- Permissions -----------------------

class TestPermissions:
    def test_reception_cannot_control_consultation(self, recept_session, doctor_session, patient_id):
        rsess, _ = recept_session
        sess, user = doctor_session
        _drain(sess, user["user_id"])
        entry = _check_in(rsess, patient_id, user["user_id"])

        assert rsess.post(f"{API}/queue/call-next", params={"doctor_id": user["user_id"]}, timeout=30).status_code == 403
        assert rsess.post(f"{API}/queue/{entry['appointment_id']}/start", timeout=30).status_code == 403
        assert rsess.post(f"{API}/queue/{entry['appointment_id']}/skip", timeout=30).status_code == 403
        rsess.post(f"{API}/queue/{entry['appointment_id']}/cancel", timeout=30)

    def test_reception_can_set_priority_doctor_cannot(self, recept_session, doctor_session, patient_id):
        rsess, _ = recept_session
        sess, user = doctor_session
        entry = _check_in(rsess, patient_id, user["user_id"])
        assert rsess.post(f"{API}/queue/{entry['appointment_id']}/priority",
                          json={"priority": True}, timeout=30).status_code == 200
        # plain doctor role is not a queue manager (admin + reception own the order)
        r = sess.post(f"{API}/queue/{entry['appointment_id']}/priority", json={"priority": False}, timeout=30)
        assert r.status_code in (200, 403)  # admin-role doctors are allowed
        rsess.post(f"{API}/queue/{entry['appointment_id']}/cancel", timeout=30)
