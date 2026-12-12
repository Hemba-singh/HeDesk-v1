"""Pharmacy & inventory tests (iteration 23).

Validates the business rules from the brief:
  * stock only moves on dispensing confirmation
  * FEFO allocation (nearest expiry consumed first, expired batches never used)
  * insufficient stock is refused and never produces negative stock
  * partial dispensing deducts only what was handed over
  * duplicate dispensing is impossible (atomic status claim + idempotency key)
  * concurrent dispensing of the same prescription: exactly one wins
  * returns put stock back and are capped by what was dispensed
  * immutable ledger records every movement
  * payment status and dispensing status are independent
"""
import os
import uuid
import pytest
import requests
from datetime import datetime, timedelta, timezone
from concurrent.futures import ThreadPoolExecutor

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL", "https://clinic-dashboard-83.preview.emergentagent.com").rstrip("/")
API = f"{BASE_URL}/api"

DOCTOR = {"email": "doctor@demo.com", "password": "demo123"}
RECEPT = {"email": "receptionist@demo.com", "password": "demo123"}


def _login(creds):
    s = requests.Session()
    r = s.post(f"{API}/auth/login", json=creds, timeout=30)
    assert r.status_code == 200, r.text
    return s, r.json()


def _future(days):
    return (datetime.now(timezone.utc) + timedelta(days=days)).strftime("%Y-%m-%d")


@pytest.fixture(scope="module")
def doc():
    return _login(DOCTOR)


@pytest.fixture(scope="module")
def rec():
    return _login(RECEPT)


@pytest.fixture(scope="module")
def patient(doc):
    sess, _ = doc
    r = sess.post(f"{API}/patients", json={
        "name": f"TEST_Pharm_{uuid.uuid4().hex[:6]}", "age": 41, "gender": "female",
        "phone": f"+9198{uuid.uuid4().int % 100000000:08d}",
    }, timeout=30)
    assert r.status_code == 200, r.text
    return r.json()


def _new_medicine(sess, **over):
    body = {
        "name": f"TESTMED_{uuid.uuid4().hex[:8]}",
        "form": "tablet", "strength": "500 mg", "unit": "strip",
        "gst_pct": 12, "reorder_level": 5, "default_mrp": 50,
        **over,
    }
    r = sess.post(f"{API}/pharmacy/medicines", json=body, timeout=30)
    assert r.status_code == 200, r.text
    return r.json()


def _receive(sess, medicine_id, qty, expiry_days, mrp=50, cost=30, batch_no=None):
    r = sess.post(f"{API}/pharmacy/purchases", json={
        "invoice_number": f"TEST-{uuid.uuid4().hex[:6]}",
        "items": [{
            "medicine_id": medicine_id,
            "batch_number": batch_no or f"B{uuid.uuid4().hex[:5].upper()}",
            "expiry_date": _future(expiry_days),
            "quantity": qty, "cost_price": cost, "mrp": mrp,
        }],
    }, timeout=30)
    assert r.status_code == 200, r.text
    return r.json()


def _prescribe(sess, patient_id, meds):
    r = sess.post(f"{API}/prescriptions", json={
        "patient_id": patient_id,
        "diagnosis": "TEST_iter23",
        "medicines": meds,
    }, timeout=30)
    assert r.status_code == 200, r.text
    return r.json()


def _stock(sess, medicine_id):
    r = sess.get(f"{API}/pharmacy/medicines", params={"q": "TESTMED", "limit": 200}, timeout=30)
    assert r.status_code == 200
    for m in r.json()["items"]:
        if m["medicine_id"] == medicine_id:
            return m["stock"]
    return 0


# ----------------------- catalogue + receiving -----------------------

class TestCatalogue:
    def test_create_and_duplicate_guard(self, doc):
        sess, _ = doc
        med = _new_medicine(sess)
        assert med["stock"] == 0 and med["is_low_stock"] is True
        dup = sess.post(f"{API}/pharmacy/medicines", json={
            "name": med["name"], "strength": med["strength"], "form": "tablet",
        }, timeout=30)
        assert dup.status_code == 400

    def test_receiving_creates_batch_and_ledger(self, doc):
        sess, _ = doc
        med = _new_medicine(sess)
        _receive(sess, med["medicine_id"], 20, 300)
        assert _stock(sess, med["medicine_id"]) == 20

        batches = sess.get(f"{API}/pharmacy/medicines/{med['medicine_id']}/batches", timeout=30).json()
        assert batches["count"] == 1 and batches["items"][0]["qty_available"] == 20

        txns = sess.get(f"{API}/pharmacy/transactions", params={"medicine_id": med["medicine_id"]}, timeout=30).json()
        assert txns["count"] == 1
        assert txns["items"][0]["type"] == "purchase_in" and txns["items"][0]["qty_delta"] == 20

    def test_expired_batch_rejected_on_receiving(self, doc):
        sess, _ = doc
        med = _new_medicine(sess)
        r = sess.post(f"{API}/pharmacy/purchases", json={
            "items": [{"medicine_id": med["medicine_id"], "batch_number": "OLD1",
                       "expiry_date": "2020-01-01", "quantity": 5, "cost_price": 1, "mrp": 2}],
        }, timeout=30)
        assert r.status_code == 400

    def test_supplier_crud(self, doc):
        sess, _ = doc
        r = sess.post(f"{API}/pharmacy/suppliers", json={"name": f"TESTSUP_{uuid.uuid4().hex[:5]}", "phone": "+919000000000"}, timeout=30)
        assert r.status_code == 200
        sup = r.json()
        listed = sess.get(f"{API}/pharmacy/suppliers", timeout=30).json()
        assert any(s["supplier_id"] == sup["supplier_id"] for s in listed["items"])
        assert sess.delete(f"{API}/pharmacy/suppliers/{sup['supplier_id']}", timeout=30).status_code == 200


# ----------------------- dispensing -----------------------

class TestDispensing:
    def test_fefo_allocation_and_stock_deduction(self, doc, rec, patient):
        dsess, _ = doc
        rsess, _ = rec
        med = _new_medicine(dsess, unit="strip")
        _receive(dsess, med["medicine_id"], 5, 400, batch_no="FAR")    # far expiry
        _receive(dsess, med["medicine_id"], 5, 30, batch_no="NEAR")    # near expiry → used first

        rx = _prescribe(dsess, patient["patient_id"], [
            {"name": med["name"], "dosage": "1-0-1", "duration": "5 days",
             "medicine_id": med["medicine_id"], "quantity": 7},
        ])

        # prescribing must not touch stock
        assert _stock(dsess, med["medicine_id"]) == 10

        disp = rsess.post(f"{API}/pharmacy/dispensations", json={"prescription_id": rx["prescription_id"]}, timeout=30)
        assert disp.status_code == 200, disp.text
        disp = disp.json()
        assert disp["status"] == "pending"
        assert _stock(dsess, med["medicine_id"]) == 10, "opening a dispensation must not deduct stock"

        r = rsess.post(f"{API}/pharmacy/dispensations/{disp['dispensation_id']}/confirm", json={
            "items": [{"medicine_id": med["medicine_id"], "quantity": 7}],
            "billing": "new_invoice",
            "idempotency_key": f"idem_{uuid.uuid4().hex[:10]}",
        }, timeout=30)
        assert r.status_code == 200, r.text
        d = r.json()
        assert d["status"] == "dispensed"
        line = next(i for i in d["items"] if i["medicine_id"] == med["medicine_id"])
        assert line["dispensed_quantity"] == 7
        allocs = line["allocations"]
        assert allocs[0]["batch_number"] == "NEAR" and allocs[0]["qty"] == 5, "FEFO: nearest expiry first"
        assert allocs[1]["batch_number"] == "FAR" and allocs[1]["qty"] == 2
        assert _stock(dsess, med["medicine_id"]) == 3

        # billing is created but unpaid — payment is independent of dispensing
        assert d["invoice"]["status"] == "unpaid"
        assert d["invoice"]["total"] == 350  # 7 strips x 50 MRP
        assert d["gst_amount"] > 0, "GST split must be recorded"

        ledger = rsess.get(f"{API}/pharmacy/transactions", params={"medicine_id": med["medicine_id"]}, timeout=30).json()
        outs = [t for t in ledger["items"] if t["type"] == "dispense_out"]
        assert len(outs) == 2 and sum(abs(t["qty_delta"]) for t in outs) == 7

    def test_insufficient_stock_is_refused(self, doc, rec, patient):
        dsess, _ = doc
        rsess, _ = rec
        med = _new_medicine(dsess)
        _receive(dsess, med["medicine_id"], 3, 200)
        rx = _prescribe(dsess, patient["patient_id"], [
            {"name": med["name"], "medicine_id": med["medicine_id"], "quantity": 10},
        ])
        disp = rsess.post(f"{API}/pharmacy/dispensations", json={"prescription_id": rx["prescription_id"]}, timeout=30).json()
        r = rsess.post(f"{API}/pharmacy/dispensations/{disp['dispensation_id']}/confirm", json={
            "items": [{"medicine_id": med["medicine_id"], "quantity": 10}], "billing": "no_bill",
        }, timeout=30)
        assert r.status_code == 409, r.text
        assert _stock(dsess, med["medicine_id"]) == 3, "failed dispensing must not change stock"
        # record is still usable afterwards
        again = rsess.get(f"{API}/pharmacy/dispensations", params={"status": "pending"}, timeout=30).json()
        assert any(d["dispensation_id"] == disp["dispensation_id"] for d in again["items"])

    def test_partial_dispensing(self, doc, rec, patient):
        dsess, _ = doc
        rsess, _ = rec
        med = _new_medicine(dsess)
        _receive(dsess, med["medicine_id"], 10, 150)
        rx = _prescribe(dsess, patient["patient_id"], [
            {"name": med["name"], "medicine_id": med["medicine_id"], "quantity": 10},
        ])
        disp = rsess.post(f"{API}/pharmacy/dispensations", json={"prescription_id": rx["prescription_id"]}, timeout=30).json()
        r = rsess.post(f"{API}/pharmacy/dispensations/{disp['dispensation_id']}/confirm", json={
            "items": [{"medicine_id": med["medicine_id"], "quantity": 4}], "billing": "new_invoice",
        }, timeout=30)
        assert r.status_code == 200, r.text
        d = r.json()
        assert d["status"] == "partially_dispensed"
        assert _stock(dsess, med["medicine_id"]) == 6, "only what was handed over is deducted"
        assert d["invoice"]["total"] == 200

    def test_partial_then_topup_caps_at_prescribed(self, doc, rec, patient):
        """Regression: a second dispensing session must never exceed the prescribed total."""
        dsess, _ = doc
        rsess, _ = rec
        med = _new_medicine(dsess)
        _receive(dsess, med["medicine_id"], 20, 200, mrp=40)
        rx = _prescribe(dsess, patient["patient_id"], [
            {"name": med["name"], "medicine_id": med["medicine_id"], "quantity": 2},
        ])

        # hand over 1 of 2
        disp = rsess.post(f"{API}/pharmacy/dispensations", json={"prescription_id": rx["prescription_id"]}, timeout=30).json()
        r = rsess.post(f"{API}/pharmacy/dispensations/{disp['dispensation_id']}/confirm", json={
            "items": [{"medicine_id": med["medicine_id"], "quantity": 1}], "billing": "new_invoice",
        }, timeout=30)
        assert r.status_code == 200 and r.json()["status"] == "partially_dispensed"
        assert _stock(dsess, med["medicine_id"]) == 19
        first_invoice = r.json()["invoice"]
        assert first_invoice["total"] == 40

        # worklist must now show only 1 remaining
        wl = rsess.get(f"{API}/pharmacy/prescriptions/pending", timeout=30).json()
        row = next(w for w in wl["items"] if w["prescription_id"] == rx["prescription_id"])
        item = next(i for i in row["items"] if i["medicine_id"] == med["medicine_id"])
        assert item["dispensed_quantity"] == 1
        assert item["remaining_quantity"] == 1

        # asking for the full 2 again must be refused
        disp2 = rsess.post(f"{API}/pharmacy/dispensations", json={"prescription_id": rx["prescription_id"]}, timeout=30).json()
        assert disp2["dispensation_id"] == disp["dispensation_id"], "the open record is reused, not duplicated"
        over = rsess.post(f"{API}/pharmacy/dispensations/{disp2['dispensation_id']}/confirm", json={
            "items": [{"medicine_id": med["medicine_id"], "quantity": 2}], "billing": "no_bill",
        }, timeout=30)
        assert over.status_code == 409, over.text
        assert "already dispensed" in over.text
        assert _stock(dsess, med["medicine_id"]) == 19, "refused top-up must not touch stock"

        # topping up the remaining 1 completes it and bills only the new unit
        top = rsess.post(f"{API}/pharmacy/dispensations/{disp2['dispensation_id']}/confirm", json={
            "items": [{"medicine_id": med["medicine_id"], "quantity": 1}], "billing": "new_invoice",
        }, timeout=30)
        assert top.status_code == 200, top.text
        d = top.json()
        assert d["status"] == "dispensed"
        assert d["items"][0]["dispensed_quantity"] == 2
        assert d["invoice"]["total"] == 40, "only the newly handed-over unit is billed"
        assert _stock(dsess, med["medicine_id"]) == 18

        # fully dispensed → off the worklist
        wl2 = rsess.get(f"{API}/pharmacy/prescriptions/pending", timeout=30).json()
        assert not any(w["prescription_id"] == rx["prescription_id"] for w in wl2["items"])

    def test_returned_units_can_be_dispensed_again(self, doc, rec, patient):
        dsess, _ = doc
        rsess, _ = rec
        med = _new_medicine(dsess)
        _receive(dsess, med["medicine_id"], 10, 200)
        rx = _prescribe(dsess, patient["patient_id"], [
            {"name": med["name"], "medicine_id": med["medicine_id"], "quantity": 2},
        ])
        disp = rsess.post(f"{API}/pharmacy/dispensations", json={"prescription_id": rx["prescription_id"]}, timeout=30).json()
        confirmed = rsess.post(f"{API}/pharmacy/dispensations/{disp['dispensation_id']}/confirm", json={
            "items": [{"medicine_id": med["medicine_id"], "quantity": 2}], "billing": "no_bill",
        }, timeout=30).json()
        batch_id = confirmed["items"][0]["allocations"][0]["batch_id"]
        rsess.post(f"{API}/pharmacy/returns", json={
            "dispensation_id": disp["dispensation_id"],
            "items": [{"medicine_id": med["medicine_id"], "batch_id": batch_id, "quantity": 1}],
            "reason": "TEST wrong strength",
        }, timeout=30)
        wl = rsess.get(f"{API}/pharmacy/prescriptions/pending", timeout=30).json()
        row = next((w for w in wl["items"] if w["prescription_id"] == rx["prescription_id"]), None)
        assert row, "a returned unit makes the prescription dispensable again"
        item = next(i for i in row["items"] if i["medicine_id"] == med["medicine_id"])
        assert item["remaining_quantity"] == 1

    def test_duplicate_dispensing_blocked(self, doc, rec, patient):
        dsess, _ = doc
        rsess, _ = rec
        med = _new_medicine(dsess)
        _receive(dsess, med["medicine_id"], 10, 150)
        rx = _prescribe(dsess, patient["patient_id"], [
            {"name": med["name"], "medicine_id": med["medicine_id"], "quantity": 2},
        ])
        disp = rsess.post(f"{API}/pharmacy/dispensations", json={"prescription_id": rx["prescription_id"]}, timeout=30).json()
        body = {"items": [{"medicine_id": med["medicine_id"], "quantity": 2}], "billing": "no_bill"}

        first = rsess.post(f"{API}/pharmacy/dispensations/{disp['dispensation_id']}/confirm", json=body, timeout=30)
        assert first.status_code == 200 and first.json()["status"] == "dispensed"
        second = rsess.post(f"{API}/pharmacy/dispensations/{disp['dispensation_id']}/confirm", json=body, timeout=30)
        assert second.status_code == 409, "a dispensed prescription cannot be dispensed again"
        assert _stock(dsess, med["medicine_id"]) == 8

    def test_idempotency_key_replay(self, doc, rec, patient):
        dsess, _ = doc
        rsess, _ = rec
        med = _new_medicine(dsess)
        _receive(dsess, med["medicine_id"], 10, 150)
        rx = _prescribe(dsess, patient["patient_id"], [
            {"name": med["name"], "medicine_id": med["medicine_id"], "quantity": 3},
        ])
        disp = rsess.post(f"{API}/pharmacy/dispensations", json={"prescription_id": rx["prescription_id"]}, timeout=30).json()
        key = f"idem_{uuid.uuid4().hex[:10]}"
        body = {"items": [{"medicine_id": med["medicine_id"], "quantity": 3}], "billing": "no_bill", "idempotency_key": key}
        r1 = rsess.post(f"{API}/pharmacy/dispensations/{disp['dispensation_id']}/confirm", json=body, timeout=30)
        assert r1.status_code == 200
        r2 = rsess.post(f"{API}/pharmacy/dispensations/{disp['dispensation_id']}/confirm", json=body, timeout=30)
        assert r2.status_code == 200, "replay with the same key returns the original result"
        assert _stock(dsess, med["medicine_id"]) == 7, "replay must not deduct twice"

    def test_concurrent_confirm_only_one_wins(self, doc, rec, patient):
        dsess, _ = doc
        rsess, _ = rec
        med = _new_medicine(dsess)
        _receive(dsess, med["medicine_id"], 10, 150)
        rx = _prescribe(dsess, patient["patient_id"], [
            {"name": med["name"], "medicine_id": med["medicine_id"], "quantity": 4},
        ])
        disp = rsess.post(f"{API}/pharmacy/dispensations", json={"prescription_id": rx["prescription_id"]}, timeout=30).json()
        body = {"items": [{"medicine_id": med["medicine_id"], "quantity": 4}], "billing": "no_bill"}
        s1, _ = _login(RECEPT)
        s2, _ = _login(RECEPT)

        def fire(s):
            return s.post(f"{API}/pharmacy/dispensations/{disp['dispensation_id']}/confirm", json=body, timeout=30)

        with ThreadPoolExecutor(max_workers=2) as ex:
            r1, r2 = list(ex.map(fire, [s1, s2]))
        assert sorted([r1.status_code, r2.status_code]) == [200, 409]
        assert _stock(dsess, med["medicine_id"]) == 6, "stock must be deducted exactly once"

    def test_append_to_existing_invoice(self, doc, rec, patient):
        dsess, _ = doc
        rsess, _ = rec
        med = _new_medicine(dsess)
        _receive(dsess, med["medicine_id"], 10, 150, mrp=100)
        inv = rsess.post(f"{API}/invoices", json={
            "patient_id": patient["patient_id"],
            "items": [{"description": "Consultation", "unit_price": 500}],
        }, timeout=30).json()
        rx = _prescribe(dsess, patient["patient_id"], [
            {"name": med["name"], "medicine_id": med["medicine_id"], "quantity": 2},
        ])
        disp = rsess.post(f"{API}/pharmacy/dispensations", json={"prescription_id": rx["prescription_id"]}, timeout=30).json()
        r = rsess.post(f"{API}/pharmacy/dispensations/{disp['dispensation_id']}/confirm", json={
            "items": [{"medicine_id": med["medicine_id"], "quantity": 2}],
            "billing": "append_invoice", "invoice_id": inv["invoice_id"],
        }, timeout=30)
        assert r.status_code == 200, r.text
        merged = r.json()["invoice"]
        assert merged["invoice_id"] == inv["invoice_id"]
        assert merged["total"] == 700, "consultation 500 + 2 x 100 medicine"
        assert merged["status"] == "unpaid"

    def test_no_bill_mode(self, doc, rec, patient):
        dsess, _ = doc
        rsess, _ = rec
        med = _new_medicine(dsess)
        _receive(dsess, med["medicine_id"], 5, 150)
        rx = _prescribe(dsess, patient["patient_id"], [
            {"name": med["name"], "medicine_id": med["medicine_id"], "quantity": 1},
        ])
        disp = rsess.post(f"{API}/pharmacy/dispensations", json={"prescription_id": rx["prescription_id"]}, timeout=30).json()
        r = rsess.post(f"{API}/pharmacy/dispensations/{disp['dispensation_id']}/confirm", json={
            "items": [{"medicine_id": med["medicine_id"], "quantity": 1}], "billing": "no_bill",
        }, timeout=30)
        assert r.status_code == 200
        assert r.json()["invoice_id"] is None
        assert _stock(dsess, med["medicine_id"]) == 4, "dispensing works without a bill"


# ----------------------- worklist / returns / alerts -----------------------

class TestWorklistReturnsAlerts:
    def test_pending_worklist_shows_stock(self, doc, rec, patient):
        dsess, _ = doc
        rsess, _ = rec
        med = _new_medicine(dsess)
        _receive(dsess, med["medicine_id"], 8, 200)
        rx = _prescribe(dsess, patient["patient_id"], [
            {"name": med["name"], "medicine_id": med["medicine_id"], "quantity": 2},
        ])
        wl = rsess.get(f"{API}/pharmacy/prescriptions/pending", timeout=30).json()
        row = next((w for w in wl["items"] if w["prescription_id"] == rx["prescription_id"]), None)
        assert row, "finalized prescription must appear on the reception worklist"
        item = row["items"][0]
        assert item["in_catalogue"] is True
        assert item["available_stock"] == 8
        assert item["requested_quantity"] == 2

    def test_return_restores_stock_and_is_capped(self, doc, rec, patient):
        dsess, _ = doc
        rsess, _ = rec
        med = _new_medicine(dsess)
        _receive(dsess, med["medicine_id"], 10, 200)
        rx = _prescribe(dsess, patient["patient_id"], [
            {"name": med["name"], "medicine_id": med["medicine_id"], "quantity": 5},
        ])
        disp = rsess.post(f"{API}/pharmacy/dispensations", json={"prescription_id": rx["prescription_id"]}, timeout=30).json()
        confirmed = rsess.post(f"{API}/pharmacy/dispensations/{disp['dispensation_id']}/confirm", json={
            "items": [{"medicine_id": med["medicine_id"], "quantity": 5}], "billing": "no_bill",
        }, timeout=30).json()
        batch_id = confirmed["items"][0]["allocations"][0]["batch_id"]
        assert _stock(dsess, med["medicine_id"]) == 5

        # cannot return more than dispensed
        over = rsess.post(f"{API}/pharmacy/returns", json={
            "dispensation_id": disp["dispensation_id"],
            "items": [{"medicine_id": med["medicine_id"], "batch_id": batch_id, "quantity": 9}],
            "reason": "TEST over-return",
        }, timeout=30)
        assert over.status_code == 400

        ok = rsess.post(f"{API}/pharmacy/returns", json={
            "dispensation_id": disp["dispensation_id"],
            "items": [{"medicine_id": med["medicine_id"], "batch_id": batch_id, "quantity": 2}],
            "reason": "TEST patient returned", "refund_amount": 100,
        }, timeout=30)
        assert ok.status_code == 200, ok.text
        assert _stock(dsess, med["medicine_id"]) == 7, "returned stock goes back to the same batch"
        txns = rsess.get(f"{API}/pharmacy/transactions", params={"batch_id": batch_id}, timeout=30).json()
        assert any(t["type"] == "return_in" and t["qty_delta"] == 2 for t in txns["items"])

    def test_duplicate_return_lines_are_merged_and_capped(self, doc, rec, patient):
        """Two lines for the same batch in one request must not over-return stock."""
        dsess, _ = doc
        rsess, _ = rec
        med = _new_medicine(dsess)
        _receive(dsess, med["medicine_id"], 10, 200)
        rx = _prescribe(dsess, patient["patient_id"], [
            {"name": med["name"], "medicine_id": med["medicine_id"], "quantity": 2},
        ])
        disp = rsess.post(f"{API}/pharmacy/dispensations", json={"prescription_id": rx["prescription_id"]}, timeout=30).json()
        confirmed = rsess.post(f"{API}/pharmacy/dispensations/{disp['dispensation_id']}/confirm", json={
            "items": [{"medicine_id": med["medicine_id"], "quantity": 2}], "billing": "no_bill",
        }, timeout=30).json()
        batch_id = confirmed["items"][0]["allocations"][0]["batch_id"]
        assert _stock(dsess, med["medicine_id"]) == 8

        over = rsess.post(f"{API}/pharmacy/returns", json={
            "dispensation_id": disp["dispensation_id"],
            "items": [
                {"medicine_id": med["medicine_id"], "batch_id": batch_id, "quantity": 2},
                {"medicine_id": med["medicine_id"], "batch_id": batch_id, "quantity": 2},
            ],
            "reason": "TEST duplicate lines",
        }, timeout=30)
        assert over.status_code == 400, over.text
        assert _stock(dsess, med["medicine_id"]) == 8, "rejected return must not restore stock"

        ok = rsess.post(f"{API}/pharmacy/returns", json={
            "dispensation_id": disp["dispensation_id"],
            "items": [
                {"medicine_id": med["medicine_id"], "batch_id": batch_id, "quantity": 1},
                {"medicine_id": med["medicine_id"], "batch_id": batch_id, "quantity": 1},
            ],
            "reason": "TEST merged lines",
        }, timeout=30)
        assert ok.status_code == 200, ok.text
        assert len(ok.json()["items"]) == 1, "duplicate lines are merged into one ledger row"
        assert ok.json()["items"][0]["quantity"] == 2
        assert _stock(dsess, med["medicine_id"]) == 10

    def test_payment_status_aggregates_across_invoices(self, doc, rec, patient):
        dsess, _ = doc
        rsess, _ = rec
        med = _new_medicine(dsess)
        _receive(dsess, med["medicine_id"], 10, 200, mrp=40)
        rx = _prescribe(dsess, patient["patient_id"], [
            {"name": med["name"], "medicine_id": med["medicine_id"], "quantity": 2},
        ])
        disp = rsess.post(f"{API}/pharmacy/dispensations", json={"prescription_id": rx["prescription_id"]}, timeout=30).json()
        a = rsess.post(f"{API}/pharmacy/dispensations/{disp['dispensation_id']}/confirm", json={
            "items": [{"medicine_id": med["medicine_id"], "quantity": 1}], "billing": "new_invoice",
        }, timeout=30).json()
        b = rsess.post(f"{API}/pharmacy/dispensations/{disp['dispensation_id']}/confirm", json={
            "items": [{"medicine_id": med["medicine_id"], "quantity": 1}], "billing": "new_invoice",
        }, timeout=30).json()
        assert a["invoice"]["invoice_id"] != b["invoice"]["invoice_id"]

        rows = rsess.get(f"{API}/pharmacy/dispensations", params={"limit": 50}, timeout=30).json()["items"]
        row = next(r for r in rows if r["dispensation_id"] == disp["dispensation_id"])
        assert len(row["invoices"]) == 2 and row["payment_status"] == "unpaid"

        # paying one of the two bills → aggregate is 'partial', dispensing untouched
        rsess.post(f"{API}/invoices/{a['invoice']['invoice_id']}/payments",
                   json={"method": "cash", "amount": 40}, timeout=30)
        rows = rsess.get(f"{API}/pharmacy/dispensations", params={"limit": 50}, timeout=30).json()["items"]
        row = next(r for r in rows if r["dispensation_id"] == disp["dispensation_id"])
        assert row["payment_status"] == "partial", row["invoices"]
        assert row["status"] == "dispensed", "payment must not change dispensing status"

        rsess.post(f"{API}/invoices/{b['invoice']['invoice_id']}/payments",
                   json={"method": "upi", "amount": 40}, timeout=30)
        rows = rsess.get(f"{API}/pharmacy/dispensations", params={"limit": 50}, timeout=30).json()["items"]
        row = next(r for r in rows if r["dispensation_id"] == disp["dispensation_id"])
        assert row["payment_status"] == "paid"
        assert row["paid_total"] == 80

    def test_low_stock_and_expiry_alerts(self, doc):
        sess, _ = doc
        med = _new_medicine(sess, reorder_level=10)
        _receive(sess, med["medicine_id"], 4, 20)  # below reorder level + expiring within 90 days
        alerts = sess.get(f"{API}/pharmacy/alerts", timeout=30).json()
        assert any(m["medicine_id"] == med["medicine_id"] for m in alerts["low_stock"])
        assert any(b["medicine_id"] == med["medicine_id"] for b in alerts["expiring_soon"])
        assert alerts["counts"]["low_stock"] >= 1

    def test_stock_adjustment_cannot_go_negative(self, doc):
        sess, _ = doc
        med = _new_medicine(sess)
        _receive(sess, med["medicine_id"], 3, 200)
        batch = sess.get(f"{API}/pharmacy/medicines/{med['medicine_id']}/batches", timeout=30).json()["items"][0]
        bad = sess.post(f"{API}/pharmacy/stock/adjust", json={
            "batch_id": batch["batch_id"], "quantity": -10, "reason": "TEST write-off",
        }, timeout=30)
        assert bad.status_code == 400
        good = sess.post(f"{API}/pharmacy/stock/adjust", json={
            "batch_id": batch["batch_id"], "quantity": -1, "reason": "TEST damaged",
        }, timeout=30)
        assert good.status_code == 200 and good.json()["qty_available"] == 2

    def test_reports_summary(self, doc):
        sess, _ = doc
        r = sess.get(f"{API}/pharmacy/reports/summary", params={"days": 30}, timeout=30)
        assert r.status_code == 200, r.text
        d = r.json()
        assert d["stock"]["retail_value"] >= 0
        assert d["dispensing"]["count"] >= 1
        assert isinstance(d["top_medicines"], list)


class TestPharmacyIsolation:
    def test_requires_authentication(self):
        s = requests.Session()
        assert s.get(f"{API}/pharmacy/medicines", timeout=30).status_code == 401
        assert s.get(f"{API}/pharmacy/alerts", timeout=30).status_code == 401
