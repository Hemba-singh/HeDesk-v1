"""Backend tests for UPI QR settings + DOCX Templates (Phase: UPI + DocxTemplates).

Run with:  python -m pytest backend/tests/test_iter18_upi_templates.py -v
These hit the real local backend (preferred) using the env REACT_APP_BACKEND_URL.
"""
import os
import io
import re
import pytest
import requests
from docx import Document

BACKEND_URL = (
    os.environ.get("REACT_APP_BACKEND_URL")
    or "https://clinic-dashboard-83.preview.emergentagent.com"
)
API = f"{BACKEND_URL}/api"

DEMO_EMAIL = "doctor@demo.com"
DEMO_PASSWORD = "demo123"


@pytest.fixture(scope="module")
def sess():
    s = requests.Session()
    r = s.post(f"{API}/auth/login", json={"email": DEMO_EMAIL, "password": DEMO_PASSWORD}, timeout=15)
    assert r.status_code == 200, r.text
    return s


@pytest.fixture(scope="module")
def sample_docx_bytes():
    d = Document()
    d.add_heading("{{ clinic.name }}", level=1)
    d.add_paragraph("Patient: {{ patient.name }} · Age: {{ patient.age }}")
    d.add_paragraph("Diagnosis: {{ diagnosis }}")
    d.add_paragraph("{% for m in prescription.medicines %}- {{ m.name }} · {{ m.dosage }}{% endfor %}")
    d.add_paragraph("Dr. {{ doctor.name }} · {{ today }}")
    buf = io.BytesIO()
    d.save(buf)
    buf.seek(0)
    return buf.read()


# ----------------------- UPI settings -----------------------
def test_upi_settings_persist(sess):
    r = sess.put(
        f"{API}/clinic/settings",
        json={"upi_vpa": "testvpa@hdfcbank", "upi_payee_name": "Test Payee"},
        timeout=15,
    )
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["upi_vpa"] == "testvpa@hdfcbank"
    assert data["upi_payee_name"] == "Test Payee"

    r2 = sess.get(f"{API}/clinic/settings", timeout=15)
    assert r2.status_code == 200
    fresh = r2.json()
    assert fresh["upi_vpa"] == "testvpa@hdfcbank"
    assert fresh["upi_payee_name"] == "Test Payee"


# ----------------------- DOCX Templates -----------------------
def test_template_types_list(sess):
    r = sess.get(f"{API}/templates/types", timeout=15)
    assert r.status_code == 200
    j = r.json()
    keys = [t["key"] for t in j["types"]]
    for must in ("prescription", "invoice", "receipt", "certificate"):
        assert must in keys
    assert "prescription" in j["overridable"]


def test_template_upload_list_preview_render_delete(sess, sample_docx_bytes):
    # Upload
    files = {"file": ("test_rx.docx", sample_docx_bytes,
                      "application/vnd.openxmlformats-officedocument.wordprocessingml.document")}
    data = {"doc_type": "prescription", "name": "Auto Test Rx", "set_default": "true"}
    r = sess.post(f"{API}/templates", files=files, data=data, timeout=30)
    assert r.status_code == 200, r.text
    tpl = r.json()
    assert tpl["doc_type"] == "prescription"
    assert tpl["is_default"] is True
    assert "patient.name" in tpl["placeholders"]
    assert "clinic.name" in tpl["placeholders"]
    assert any("for m in prescription.medicines" in b for b in tpl["blocks"])
    tpl_id = tpl["template_id"]

    try:
        # List filtered
        r = sess.get(f"{API}/templates", params={"doc_type": "prescription"}, timeout=15)
        assert r.status_code == 200
        assert any(it["template_id"] == tpl_id for it in r.json()["items"])

        # Preview DOCX
        r = sess.get(f"{API}/templates/{tpl_id}/preview?format=docx", timeout=30)
        assert r.status_code == 200
        assert len(r.content) > 1000
        # DOCX magic = PK\x03\x04
        assert r.content[:2] == b"PK"

        # Preview PDF (LibreOffice)
        r = sess.get(f"{API}/templates/{tpl_id}/preview?format=pdf", timeout=60)
        assert r.status_code == 200, r.text[:200]
        assert r.content[:5] == b"%PDF-"

        # Update name + un-default
        r = sess.put(f"{API}/templates/{tpl_id}", json={"name": "Auto Test Rx v2", "set_default": False}, timeout=15)
        assert r.status_code == 200
        assert r.json()["name"] == "Auto Test Rx v2"
        assert r.json()["is_default"] is False

        # Re-set as default
        r = sess.put(f"{API}/templates/{tpl_id}", json={"set_default": True}, timeout=15)
        assert r.json()["is_default"] is True

        # Render against any existing prescription if available
        r = sess.get(f"{API}/prescriptions", timeout=15)
        if r.status_code == 200:
            d = r.json()
            items = d if isinstance(d, list) else (d.get("items") or [])
            if items:
                rx_id = items[0]["prescription_id"]
                # Direct render endpoint
                r = sess.post(f"{API}/templates/{tpl_id}/render",
                              json={"prescription_id": rx_id, "format": "docx"}, timeout=30)
                assert r.status_code == 200
                assert r.content[:2] == b"PK"

                # Built-in /prescriptions/{id}/pdf now routes through the custom template
                r = sess.get(f"{API}/prescriptions/{rx_id}/pdf", timeout=60)
                assert r.status_code == 200
                assert r.content[:5] == b"%PDF-"
    finally:
        # Cleanup
        r = sess.delete(f"{API}/templates/{tpl_id}", timeout=15)
        assert r.status_code == 200
        # Verify gone
        r = sess.get(f"{API}/templates/{tpl_id}", timeout=15)
        assert r.status_code == 404


def test_template_upload_rejects_non_docx(sess):
    bad = b"Not a docx file"
    files = {"file": ("a.txt", bad, "text/plain")}
    data = {"doc_type": "prescription"}
    r = sess.post(f"{API}/templates", files=files, data=data, timeout=15)
    assert r.status_code == 400


def test_template_upload_rejects_bad_zip(sess):
    bad_docx = b"not really a zip"
    files = {"file": ("a.docx", bad_docx,
                      "application/vnd.openxmlformats-officedocument.wordprocessingml.document")}
    data = {"doc_type": "prescription"}
    r = sess.post(f"{API}/templates", files=files, data=data, timeout=15)
    assert r.status_code == 400


def test_tenant_isolation_template_404_other_clinic(sess, sample_docx_bytes):
    # Upload a template as doctor@demo.com
    files = {"file": ("isolation.docx", sample_docx_bytes,
                      "application/vnd.openxmlformats-officedocument.wordprocessingml.document")}
    data = {"doc_type": "certificate", "name": "Iso Template"}
    r = sess.post(f"{API}/templates", files=files, data=data, timeout=60)
    assert r.status_code == 200
    tpl_id = r.json()["template_id"]
    try:
        # Login as super_admin — clinic_id is "super" → must get 400 from /templates/{id} since super has no clinic
        s2 = requests.Session()
        r = s2.post(f"{API}/auth/login", json={"email": "superadmin@hedesk.com", "password": "admin123"}, timeout=15)
        if r.status_code == 200:
            r2 = s2.get(f"{API}/templates/{tpl_id}", timeout=10)
            assert r2.status_code in (400, 404), f"super_admin should not access tenant template, got {r2.status_code}"
    finally:
        sess.delete(f"{API}/templates/{tpl_id}", timeout=15)
