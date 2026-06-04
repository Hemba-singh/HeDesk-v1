"""hedesk Phase 3 backend tests:
SMS Pro gate, Clinic settings + logo, Public file fetch,
Patient Aadhar field, Invoice share + PDF, Razorpay order/verify.
"""
import io
import os
import uuid
from datetime import datetime, timezone

import pytest
import requests

BASE_URL = os.environ["REACT_APP_BACKEND_URL"].rstrip("/")
API = f"{BASE_URL}/api"

SUPER = ("superadmin@hedesk.com", "admin123")
DOC = ("doctor@demo.com", "demo123")
RECEP = ("receptionist@demo.com", "demo123")


def _login(email, password):
    s = requests.Session()
    r = s.post(f"{API}/auth/login", json={"email": email, "password": password}, timeout=30)
    assert r.status_code == 200, f"login failed for {email}: {r.status_code} {r.text}"
    return s, r.json()


@pytest.fixture(scope="session")
def doctor_session():
    s, _ = _login(*DOC)
    return s


@pytest.fixture(scope="session")
def receptionist_session():
    s, _ = _login(*RECEP)
    return s


@pytest.fixture(scope="session")
def super_session():
    s, _ = _login(*SUPER)
    return s


# ===================== SMS Pro gate =====================
class TestSmsProGate:
    def test_sms_reminder_pro_doctor_succeeds(self, doctor_session):
        # Demo clinic is on PRO plan -> should get 200
        # Need a real appointment id
        appts = doctor_session.get(f"{API}/appointments", timeout=30).json()
        assert isinstance(appts, list) and len(appts) > 0, "no demo appointments"
        appt_id = appts[0]["appointment_id"]
        r = doctor_session.post(
            f"{API}/appointments/sms-reminder",
            json={"appointment_id": appt_id},
            timeout=30,
        )
        assert r.status_code == 200, f"expected 200 on pro clinic, got {r.status_code} {r.text}"
        d = r.json()
        assert d.get("ok") is True or "sent" in d or "status" in d or d != {}

    def test_sms_reminder_402_when_clinic_basic(self, super_session, doctor_session):
        """Downgrade demo clinic to basic, expect 402, then restore to pro."""
        # downgrade
        rd = super_session.put(
            f"{API}/admin/clinics/clinic_demo/plan", params={"plan": "basic"}, timeout=30
        )
        assert rd.status_code == 200
        try:
            appts = doctor_session.get(f"{API}/appointments", timeout=30).json()
            appt_id = appts[0]["appointment_id"]
            r = doctor_session.post(
                f"{API}/appointments/sms-reminder",
                json={"appointment_id": appt_id},
                timeout=30,
            )
            assert r.status_code == 402, f"expected 402, got {r.status_code} {r.text}"
            assert "pro" in r.text.lower()
        finally:
            # always restore
            super_session.put(
                f"{API}/admin/clinics/clinic_demo/plan", params={"plan": "pro"}, timeout=30
            )


# ===================== Clinic Settings =====================
class TestClinicSettings:
    def test_get_clinic_settings_doctor(self, doctor_session):
        r = doctor_session.get(f"{API}/clinic/settings", timeout=30)
        assert r.status_code == 200
        d = r.json()
        for k in ("clinic_id", "name", "current_plan"):
            assert k in d
        assert d["clinic_id"] == "clinic_demo"
        assert d["current_plan"] in ("pro", "trial", "basic", "expired", "cancelled", "platform")

    def test_update_clinic_settings_doctor(self, doctor_session):
        original = doctor_session.get(f"{API}/clinic/settings", timeout=30).json()
        new_name = original.get("name", "Sunrise Clinic Mumbai")
        payload = {
            "name": new_name,
            "address": "12 Marine Drive, Mumbai 400001",
            "phone": "+91-9999900000",
            "gstin": "27AABCU9603R1ZX",
            "license_number": "MH-DOC-12345",
            "default_consultation_fee": 600.0,
        }
        r = doctor_session.put(f"{API}/clinic/settings", json=payload, timeout=30)
        assert r.status_code == 200, r.text
        # verify persisted
        g = doctor_session.get(f"{API}/clinic/settings", timeout=30).json()
        assert g["address"] == payload["address"]
        assert g["phone"] == payload["phone"]
        assert g["gstin"] == payload["gstin"]
        assert g["license_number"] == payload["license_number"]
        assert float(g["default_consultation_fee"]) == 600.0

    def test_update_clinic_settings_receptionist_forbidden(self, receptionist_session):
        r = receptionist_session.put(
            f"{API}/clinic/settings",
            json={"name": "HACK"},
            timeout=30,
        )
        assert r.status_code == 403

    def test_logo_upload_and_public_fetch(self, doctor_session):
        # 1x1 PNG
        png_bytes = (
            b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
            b"\x08\x06\x00\x00\x00\x1f\x15\xc4\x89\x00\x00\x00\rIDATx\x9cc\xf8\xff"
            b"\xff?\x00\x05\xfe\x02\xfe\xa3\x9d\xb6\x9b\x00\x00\x00\x00IEND\xaeB`\x82"
        )
        files = {"file": ("logo.png", io.BytesIO(png_bytes), "image/png")}
        r = doctor_session.post(f"{API}/clinic/logo", files=files, timeout=30)
        assert r.status_code == 200, r.text
        file_id = r.json().get("file_id")
        assert file_id

        # verify clinic has logo_file_id
        cs = doctor_session.get(f"{API}/clinic/settings", timeout=30).json()
        assert cs.get("logo_file_id") == file_id

        # public fetch (no auth)
        rp = requests.get(f"{API}/public/files/{file_id}", timeout=30)
        assert rp.status_code == 200
        assert rp.headers.get("content-type", "").startswith("image/")
        # store file id on class for the prescription test reuse
        TestClinicSettings.LOGO_ID = file_id

    def test_public_files_unknown_404(self):
        r = requests.get(f"{API}/public/files/{uuid.uuid4().hex}", timeout=30)
        assert r.status_code == 404


# ===================== Patient Aadhar =====================
class TestPatientAadhar:
    def test_create_patient_with_aadhar(self, doctor_session):
        payload = {
            "name": f"TEST_AadharPatient_{uuid.uuid4().hex[:6]}",
            "phone": "+919999988888",
            "gender": "male",
            "age": 30,
            "aadhar_number": "123456789012",
        }
        r = doctor_session.post(f"{API}/patients", json=payload, timeout=30)
        assert r.status_code in (200, 201), r.text
        p = r.json()
        assert p.get("aadhar_number") == "123456789012"
        pid = p["patient_id"]
        # fetch and confirm persistence (endpoint returns {patient, visits})
        g = doctor_session.get(f"{API}/patients/{pid}", timeout=30)
        assert g.status_code == 200
        gjson = g.json()
        patient_obj = gjson.get("patient", gjson)
        assert patient_obj.get("aadhar_number") == "123456789012"

        # PUT update
        u = doctor_session.put(
            f"{API}/patients/{pid}",
            json={"aadhar_number": "111122223333"},
            timeout=30,
        )
        assert u.status_code == 200
        assert u.json().get("aadhar_number") == "111122223333"


# ===================== Invoice share & PDF =====================
class TestInvoiceShareAndPdf:
    def _get_or_create_invoice(self, doctor_session):
        invs_body = doctor_session.get(f"{API}/invoices", timeout=30).json()
        invs = invs_body["items"] if isinstance(invs_body, dict) else invs_body
        assert isinstance(invs, list)
        if invs:
            return invs[0]["invoice_id"]
        # create one - need patient + visit
        patients_body = doctor_session.get(f"{API}/patients", timeout=30).json()
        patients = patients_body["items"] if isinstance(patients_body, dict) else patients_body
        assert patients, "no patients to create invoice"
        pid = patients[0]["patient_id"]
        # create visit
        v = doctor_session.post(
            f"{API}/visits",
            json={"patient_id": pid, "diagnosis": "Test", "fee": 500},
            timeout=30,
        )
        assert v.status_code in (200, 201)
        vid = v.json()["visit_id"]
        inv = doctor_session.post(
            f"{API}/invoices",
            json={"visit_id": vid, "patient_id": pid, "amount": 500, "tax": 0},
            timeout=30,
        )
        assert inv.status_code in (200, 201), inv.text
        return inv.json()["invoice_id"]

    def test_invoice_share_admin_only(self, doctor_session, receptionist_session):
        inv_id = self._get_or_create_invoice(doctor_session)
        # doctor allowed
        r = doctor_session.get(f"{API}/invoices/{inv_id}/share", timeout=30)
        assert r.status_code == 200, r.text
        d = r.json()
        assert "share_token" in d and "share_path" in d
        assert d["share_path"].startswith("/invoice/")
        # receptionist blocked from invoices in general (Phase 2 confirmed 403 on /invoices)
        rr = receptionist_session.get(f"{API}/invoices/{inv_id}/share", timeout=30)
        assert rr.status_code == 403

        # Public invoice access (no auth)
        token = d["share_token"]
        rp = requests.get(f"{API}/public/invoice/{token}", timeout=30)
        assert rp.status_code == 200
        body = rp.json()
        assert "invoice" in body or "invoice_id" in body
        # accept both shapes
        if "clinic" in body:
            assert body["clinic"]
        if "patient" in body:
            assert body["patient"]

    def test_invoice_pdf_authenticated(self, doctor_session):
        inv_id = self._get_or_create_invoice(doctor_session)
        r = doctor_session.get(f"{API}/invoices/{inv_id}/pdf", timeout=60)
        assert r.status_code == 200, r.text[:200]
        assert r.headers.get("content-type", "").startswith("application/pdf")
        assert r.content[:4] == b"%PDF", f"first 4 bytes: {r.content[:4]!r}"

    def test_public_invoice_pdf_no_auth(self, doctor_session):
        inv_id = self._get_or_create_invoice(doctor_session)
        sh = doctor_session.get(f"{API}/invoices/{inv_id}/share", timeout=30).json()
        token = sh["share_token"]
        # No-auth fetch
        rp = requests.get(f"{API}/public/invoice/{token}/pdf", timeout=60)
        assert rp.status_code == 200, rp.text[:200]
        assert rp.headers.get("content-type", "").startswith("application/pdf")
        assert rp.content[:4] == b"%PDF"

    def test_public_invoice_unknown_token_404(self):
        r = requests.get(f"{API}/public/invoice/totallyfaketoken_xyz", timeout=30)
        assert r.status_code == 404
        rp = requests.get(f"{API}/public/invoice/totallyfaketoken_xyz/pdf", timeout=30)
        assert rp.status_code == 404


# ===================== Public file forbids non-logo =====================
class TestPublicFilesSecurity:
    def test_non_logo_file_blocked(self, doctor_session):
        """Insert a non-logo file via DB or attempt to fetch a non-logo path -> 403."""
        from pymongo import MongoClient
        mongo_url = os.environ.get("MONGO_URL")
        db_name = os.environ.get("DB_NAME")
        if not mongo_url or not db_name:
            pytest.skip("MONGO_URL/DB_NAME not available")
        mc = MongoClient(mongo_url)
        db = mc[db_name]
        fid = uuid.uuid4().hex
        db.files.insert_one({
            "file_id": fid,
            "clinic_id": "clinic_demo",
            "storage_path": "hedesk/prescriptions/clinic_demo/somefile.png",
            "content_type": "image/png",
            "is_deleted": False,
            "created_at": datetime.now(timezone.utc).isoformat(),
        })
        try:
            r = requests.get(f"{API}/public/files/{fid}", timeout=30)
            assert r.status_code == 403, f"expected 403 for non-logo, got {r.status_code}"
        finally:
            db.files.delete_one({"file_id": fid})


# ===================== Razorpay =====================
class TestRazorpay:
    def test_create_order_doctor(self, doctor_session):
        r = doctor_session.post(
            f"{API}/payments/razorpay/order",
            json={"plan_id": "basic"},
            timeout=60,
        )
        assert r.status_code == 200, r.text
        d = r.json()
        for k in ("order_id", "amount", "key_id", "plan_name"):
            assert k in d, f"missing {k}"
        assert d["amount"] == 79900  # 799 INR in paise
        assert d["key_id"].startswith("rzp_test_")
        assert d["order_id"].startswith("order_")
        TestRazorpay.LAST_ORDER_ID = d["order_id"]

    def test_create_order_receptionist_forbidden(self, receptionist_session):
        r = receptionist_session.post(
            f"{API}/payments/razorpay/order",
            json={"plan_id": "basic"},
            timeout=30,
        )
        assert r.status_code == 403

    def test_verify_invalid_signature_400(self, doctor_session):
        order_id = getattr(TestRazorpay, "LAST_ORDER_ID", None)
        if not order_id:
            # create one inline
            r = doctor_session.post(
                f"{API}/payments/razorpay/order",
                json={"plan_id": "basic"},
                timeout=60,
            )
            assert r.status_code == 200
            order_id = r.json()["order_id"]
        r = doctor_session.post(
            f"{API}/payments/razorpay/verify",
            json={
                "razorpay_order_id": order_id,
                "razorpay_payment_id": "pay_FAKE_1234567890",
                "razorpay_signature": "deadbeef" * 8,
            },
            timeout=30,
        )
        assert r.status_code == 400, f"expected 400 invalid signature, got {r.status_code} {r.text}"

    def test_verify_invalid_signature_receptionist_forbidden(self, receptionist_session):
        r = receptionist_session.post(
            f"{API}/payments/razorpay/verify",
            json={
                "razorpay_order_id": "order_fake",
                "razorpay_payment_id": "pay_fake",
                "razorpay_signature": "fake",
            },
            timeout=30,
        )
        assert r.status_code == 403
