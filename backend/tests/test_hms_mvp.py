"""Static guards for HMS MVP modules (no DB/env needed).

Covers hemba's HMS list MVP slice: UHID/front office, OPD, IPD/nursing/
emergency/OT, lab/radiology results, inventory, billing GST/split/refunds,
insurance workflow, MIS, RBAC/audit, WhatsApp hooks.
"""
import ast
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HOSPITAL = (ROOT / "routes" / "hospital.py").read_text()
CORE = (ROOT / "core.py").read_text()
PATIENTS = (ROOT / "routes" / "patients.py").read_text()


def test_hms_files_parse():
    for src in (HOSPITAL, CORE, PATIENTS):
        ast.parse(src)


def test_uhid_and_duplicate_prevention():
    assert "next_uhid" in PATIENTS and "UHID-" in PATIENTS
    assert "Patient already registered" in PATIENTS
    assert '"uhid"' in PATIENTS  # search by UHID
    assert "abha_id" in CORE and "attendant_name" in CORE
    assert "/hospital/registrations" in HOSPITAL
    assert "/hospital/patients/backfill-uhid" in HOSPITAL
    assert "/hospital/patients/{patient_id}/emr" in HOSPITAL


def test_front_office_opd_modules():
    for path in ["/hospital/tokens", "/hospital/departments", "/hospital/tariffs",
                 "/hospital/packages", "/hospital/opd/vitals",
                 "/hospital/opd/consultations"]:
        assert path in HOSPITAL, path
    # consultation routes orders + e-prescription
    assert "hospital_lab_orders" in HOSPITAL and "prescriptions" in HOSPITAL


def test_clinical_workflows():
    for path in ["/hospital/nursing/mar", "/hospital/nursing/handovers",
                 "/hospital/nursing/fluid", "/hospital/nursing/rounds",
                 "/hospital/emergency/{triage_id}/admit",
                 "/hospital/ot/bookings/{ot_id}",
                 "/hospital/lab/orders/{order_id}",
                 "/hospital/radiology/orders/{order_id}"]:
        assert path in HOSPITAL, path
    assert "abnormal" in HOSPITAL  # lab normal-range flagging
    assert "mlc" in HOSPITAL  # medico-legal case flag


def test_inventory_modules():
    for path in ["/hospital/inventory/items", "/hospital/inventory/stock",
                 "/hospital/inventory/issue", "/hospital/inventory/indents",
                 "/hospital/inventory/purchase-orders",
                 "/hospital/inventory/purchase-orders/{po_id}/grn",
                 "/hospital/inventory/alerts"]:
        assert path in HOSPITAL, path
    assert "FEFO" in HOSPITAL


def test_billing_insurance_mis():
    for path in ["/hospital/admissions/{admission_id}/payments",
                 "/hospital/admissions/{admission_id}/discount",
                 "/hospital/admissions/{admission_id}/refunds",
                 "/hospital/admissions/{admission_id}/finalize-bill",
                 "/hospital/admissions/{admission_id}/apply-package",
                 "/hospital/insurance/claims/{claim_id}", "/hospital/mis"]:
        assert path in HOSPITAL, path
    assert "gst_total" in HOSPITAL and "hospital_ipd" in HOSPITAL
    for key in ["bed_occupancy", "alos_days", "lab_tat_hours", "payer_mix", "dues_total"]:
        assert key in HOSPITAL, key


def test_rbac_audit_whatsapp():
    for role in ["nurse", "pharmacist", "lab_tech", "accountant"]:
        assert role in CORE and role in HOSPITAL, role
    assert "MODULE_ROLES" in HOSPITAL and "require_module" in HOSPITAL
    assert "/hospital/permissions" in HOSPITAL and "/hospital/audit" in HOSPITAL
    assert HOSPITAL.count("log_audit") >= 25
    assert "/hospital/whatsapp/notify" in HOSPITAL
    assert "hospital_notifications" in HOSPITAL  # queued when not configured


def test_no_duplicate_hospital_routes():
    routes = re.findall(r'@api_router\.(get|post|put|patch|delete)\("([^"]+)"', HOSPITAL)
    assert len(routes) == len(set(routes)), "duplicate hospital route registered"
    assert len(routes) >= 60
