"""Aadhaar on patient entry: optional, 12-digit, hash+last4 storage,
masked display, search by full/last4. Static guards + helper unit tests
(helpers exec'd from core.py so no DB/deps needed)."""
import hashlib
import hmac
import os
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CORE = (ROOT / "backend/core.py").read_text()
PATIENTS = (ROOT / "backend/routes/patients.py").read_text()
HOSPITAL = (ROOT / "backend/routes/hospital.py").read_text()
QUICK = (ROOT / "frontend/src/components/QuickNewPatient.jsx").read_text()
HOSP_UI = (ROOT / "frontend/src/pages/hospital/Hospital.jsx").read_text()
CLINIC_UI = (ROOT / "frontend/src/pages/Patients.jsx").read_text()
DETAIL = (ROOT / "frontend/src/pages/PatientDetail.jsx").read_text()


def _helpers():
    start = CORE.index("# ----------------------- Aadhaar")
    end = CORE.index("class PatientCreate")
    ns = {"hashlib": hashlib, "hmac": hmac, "os": os, "re": re,
          "JWT_SECRET": "test-secret"}
    exec(CORE[start:end], ns)
    return ns


H = _helpers()
FULL = "234567890123"


def test_normalize_and_validate():
    assert H["normalize_aadhaar"]("") == ""
    assert H["normalize_aadhaar"](None) == ""
    assert H["normalize_aadhaar"]("2345 6789 0123") == FULL
    assert H["normalize_aadhaar"]("2345-6789-0123") == FULL
    assert H["normalize_aadhaar"]("XXXX XXXX 0123") is None  # masked = no change
    for bad in ("123", "2345678901234", "abcdefghijkl"):
        try:
            H["normalize_aadhaar"](bad)
            raise AssertionError(bad)
        except ValueError:
            pass


def test_storage_is_hash_and_last4_only():
    fields = H["aadhaar_storage_fields"](FULL)
    assert fields["aadhar_number"] == "XXXX XXXX 0123"
    assert fields["aadhar_last4"] == "0123"
    assert fields["aadhar_hash"] and FULL not in str(fields.values())
    assert H["aadhaar_storage_fields"]("")["aadhar_hash"] == ""
    assert H["aadhaar_storage_fields"]("XXXX XXXX 0123") == {}


def test_masking_hides_legacy_plaintext_and_hash():
    doc = H["mask_patient_aadhaar"]({"aadhar_number": FULL, "aadhar_hash": "x"})
    assert doc == {"aadhar_last4": "0123", "aadhar_number": "XXXX XXXX 0123"}
    assert H["mask_patient_aadhaar"]({"name": "A"})["aadhar_number"] == ""


def test_search_clauses_full_and_last4():
    full = H["aadhaar_search_clauses"](FULL)
    assert {"aadhar_hash": H["aadhaar_hash"](FULL)} in full
    assert {"aadhar_number": FULL} in full  # legacy plaintext rows
    last4 = H["aadhaar_search_clauses"]("0123")
    assert {"aadhar_last4": "0123"} in last4
    assert H["aadhaar_search_clauses"]("Priya") == []


def test_backend_wiring():
    # Create/update/import/registration store hash fields, never raw payload.
    assert "aadhaar_storage_fields(payload.aadhar_number)" in PATIENTS
    assert "mask_patient_aadhaar" in PATIENTS and "aadhaar_search_clauses(q)" in PATIENTS
    assert "aadhar_number:Optional[str]" in HOSPITAL
    assert "aadhaar_storage_fields(body.aadhar_number" in HOSPITAL
    assert "mask_patient_aadhaar(dict(patient))" in HOSPITAL
    assert "aadhaar_search_clauses(q)" in HOSPITAL  # journey search
    # Audit logs never include the number.
    assert "aadhar" not in PATIENTS.split("log_audit")[1].split(")")[0]


def test_frontend_forms_and_masked_display():
    assert 'data-testid="quick-patient-aadhaar"' in QUICK
    assert "aadhar_number: aadhaarDigits(form.aadhar_number)" in QUICK
    assert "Aadhaar number (optional)" in HOSP_UI
    assert "maskedAadhaar(initial)" in CLINIC_UI  # edit placeholder, blank = keep
    assert "patient-aadhaar-masked" in DETAIL
    # Full number is never rendered from a patient doc in these screens.
    assert "{patient.aadhar_number}" not in DETAIL
    assert "{p.aadhar_number}" not in CLINIC_UI


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
