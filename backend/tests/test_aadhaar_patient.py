"""Aadhaar on patient entry: optional, 12-digit, encrypted storage +
hash/last4 search, full display for authorized staff in record/entry,
masked in lists/search/documents, never logged. Static guards + helper
unit tests (helpers exec'd from core.py; Fernet stubbed, real one is in
backend/requirements.txt)."""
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


def _stub_fernet():
    import base64
    import sys
    import types

    class FakeFernet:
        def __init__(self, key):
            self.key = key if isinstance(key, bytes) else str(key).encode()

        def encrypt(self, data):
            return base64.urlsafe_b64encode(
                bytes(b ^ self.key[i % len(self.key)] for i, b in enumerate(data)))

        def decrypt(self, token):
            raw = base64.urlsafe_b64decode(token)
            return bytes(b ^ self.key[i % len(self.key)] for i, b in enumerate(raw))

    mod = types.ModuleType("cryptography")
    sub = types.ModuleType("cryptography.fernet")
    sub.Fernet = FakeFernet
    mod.fernet = sub
    sys.modules.setdefault("cryptography", mod)
    sys.modules.setdefault("cryptography.fernet", sub)


def _helpers():
    _stub_fernet()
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


def test_storage_encrypted_not_plaintext():
    fields = H["aadhaar_storage_fields"](FULL)
    assert fields["aadhar_number"] == "XXXX XXXX 0123"  # DB column stays masked
    assert fields["aadhar_last4"] == "0123"
    assert fields["aadhar_hash"] and fields["aadhar_enc"]
    assert FULL not in str(fields.values())
    assert H["aadhaar_storage_fields"]("")["aadhar_enc"] == ""
    assert H["aadhaar_storage_fields"]("XXXX XXXX 0123") == {}


def test_reveal_full_only_for_authorized_staff():
    doc = {"name": "A", **H["aadhaar_storage_fields"](FULL)}
    for role in ("admin", "doctor", "receptionist", "nurse", "super_admin"):
        out = H["reveal_patient_aadhaar"](dict(doc), {"role": role})
        assert out["aadhar_number"] == FULL, role
        assert "aadhar_enc" not in out and "aadhar_hash" not in out
    for role in ("pharmacist", "lab_tech", "accountant", None):
        out = H["reveal_patient_aadhaar"](dict(doc), {"role": role})
        assert out["aadhar_number"] == "XXXX XXXX 0123", role
    # Legacy plaintext row reveals to authorized staff too.
    legacy = H["reveal_patient_aadhaar"]({"aadhar_number": FULL}, {"role": "doctor"})
    assert legacy["aadhar_number"] == FULL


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
    assert "reveal_patient_aadhaar(p, user)" in PATIENTS  # record: full for staff
    assert "mask_patient_aadhaar(_p)" in PATIENTS  # list stays masked
    assert "aadhaar_search_clauses(q)" in PATIENTS
    assert "aadhar_number:Optional[str]" in HOSPITAL
    assert "aadhaar_storage_fields(body.aadhar_number" in HOSPITAL
    assert "reveal_patient_aadhaar(dict(patient),user)" in HOSPITAL
    assert "mask_patient_aadhaar(item)" in HOSPITAL  # journey search stays masked
    assert "aadhaar_search_clauses(q)" in HOSPITAL  # journey search
    # Audit logs never include the number.
    assert "aadhar" not in PATIENTS.split("log_audit")[1].split(")")[0]


def test_frontend_forms_and_masked_display():
    assert 'data-testid="quick-patient-aadhaar"' in QUICK
    assert "aadhar_number: aadhaarDigits(form.aadhar_number)" in QUICK
    assert "Aadhaar number (optional)" in HOSP_UI
    assert "displayAadhaar(initial)" in CLINIC_UI
    assert "formatAadhaarInput(initial.aadhar_number" in CLINIC_UI  # edit prefill full
    assert "patient-aadhaar" in DETAIL and "displayAadhaar(patient)" in DETAIL
    assert "displayAadhaar(patient)" in QUICK  # entry result shows full


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
