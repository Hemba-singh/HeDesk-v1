"""Static regression checks: patient-first flow (action screen + context)."""
import pathlib
ROOT = pathlib.Path(__file__).resolve().parents[2]
FE = (ROOT / "frontend/src/pages/hospital/Hospital.jsx").read_text()
H = (ROOT / "backend/routes/hospital.py").read_text()

def test_action_screen_covers_every_next_step():
    assert "function PatientActionScreen" in FE
    for action in ('id: "opd"', 'id: "lab"', 'id: "radiology"', 'id: "admit"',
                   'id: "emergency"', 'id: "billing"', 'id: "journey"', 'id: "done"'):
        assert action in FE, action
    assert 'data-testid="patient-action-screen"' in FE
    # shown after registration (new or existing), not just small buttons
    assert "What next for this patient?" in FE

def test_patient_context_bar_and_url_carry():
    assert "function PatientContextBar" in FE
    assert 'data-testid="patient-context-bar"' in FE
    assert 'data-testid="patient-next-step"' in FE
    for key in ('"patient"', '"pname"', '"uhid"', '"phone"', '"token"', '"dept"', '"doctor"'):
        assert key in FE, key
    # go() carries the patient across tabs; Done/Change clears it
    assert "Carry the current patient into the next module" in FE
    assert "clearPatient" in FE
    # switching patient drops stale identity details
    assert "drop the" in FE and "old patient's name/UHID/token" in FE

def test_modules_open_prefilled_no_research():
    # OPD / IPD / Lab / Radiology / Emergency / Billing start from context
    assert "patientContext?.patient_id || \"\"" in FE
    assert "initialPatient={patientContext}" in FE
    assert "department: patientContext?.department" in FE
    assert "consultant: patientContext?.doctor_name" in FE
    assert "patient_name: patientContext?.name" in FE
    # emergency triage links the registered patient, backend validates it
    assert "patient_id: opt(patientContext?.patient_id)" in FE
    assert "if body.patient_id: await _patient" in H
    # billing sections prefilled + dues filtered to the current patient
    assert "token_id: patientContext?.token_id" in FE
    assert "d.patient_id === patientContext.patient_id" in FE
    assert 'initialSection={searchParams.get("bill")' in FE

def test_entry_points_set_context():
    # registration result, existing-patient search, journey search,
    # token queue Next step, role-home Consult/Collect
    assert "onPatient(data2.patient" in FE
    assert "if (onPatient) onPatient(pt)" in FE
    assert "Next step\n                      </Button>" in FE or ">Next step" in FE
    assert 'go("opd", { patient: t.patient_id' in FE
    assert 'go("billing", { bill: "dues", patient: d.patient_id' in FE
    # picker shows the carried patient without a fresh search
    assert "initialPatient.patient_id === value" in FE

if __name__ == "__main__":
    for name, fn in sorted(globals().items()):
        if name.startswith("test_"):
            fn(); print("PASS", name)
