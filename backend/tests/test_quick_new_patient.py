"""Fast New Patient entry from dashboards (static guards, no DB)."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
QUICK = (ROOT / "frontend/src/components/QuickNewPatient.jsx").read_text()
HOSP = (ROOT / "frontend/src/pages/hospital/Hospital.jsx").read_text()
CLINIC = (ROOT / "frontend/src/pages/Dashboard.jsx").read_text()


def test_quick_modal_fields_and_apis():
    for tid in ("quick-patient-name", "quick-patient-phone", "quick-patient-age",
                "quick-patient-gender", "quick-patient-save"):
        assert tid in QUICK
    assert '"/hospital/registrations"' in QUICK  # UHID + token, backend dedupe
    assert 'api.post("/patients"' in QUICK       # clinic create, backend 409 dedupe
    assert "issue_token" in QUICK and "Give OPD token now" in QUICK


def test_duplicate_precheck_and_use_existing():
    assert 'api.get("/patients"' in QUICK
    assert "quick-patient-duplicate" in QUICK
    assert "quick-patient-use-existing" in QUICK
    assert "409" in QUICK and "same UHID reused" in QUICK


def test_what_next_actions():
    assert "What next?" in QUICK
    assert "quick-patient-next-another" in QUICK
    assert "quick-patient-next-done" in QUICK
    for label in ('label: "OPD"', 'label: "Lab"', 'label: "Admit"',
                  'label: "Emergency"', 'label: "Billing"', 'label: "Patient record"'):
        assert label in HOSP
    for label in ('label: "Book appointment"', 'label: "Walk-in / Queue"',
                  'label: "Billing"', 'label: "Patient record"'):
        assert label in CLINIC


def test_prominent_dashboard_buttons():
    assert 'data-testid="hospital-new-patient"' in HOSP
    assert '"dashboard-new-patient"' in HOSP  # Start here opens modal
    assert "onQuickNew" in HOSP and "canRegister" in HOSP
    assert 'data-testid="dashboard-new-patient"' in CLINIC
    assert 'data-testid="quick-new-patient"' in CLINIC
    # Clinic quick action opens the modal in place, no page change.
    assert "setQuickNewOpen(true)" in CLINIC
    assert "openNewPatient: true" not in CLINIC


def test_patient_carries_forward():
    # Hospital: saved patient becomes current-patient context (token too).
    assert "onSaved={(pt, res) => setPatientContext(pt" in HOSP
    assert "token_number: res?.token?.token_number" in HOSP
    # Clinic: booking/walk-in preselect the new patient.
    assert "patient_id: pt.patient_id" in CLINIC


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
