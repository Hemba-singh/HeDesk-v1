from pathlib import Path
ROOT = Path(__file__).resolve().parents[2]
H = (ROOT / "frontend/src/pages/hospital/Hospital.jsx").read_text()
A = (ROOT / "frontend/src/components/AppLayout.jsx").read_text()

def test_one_patient_tab():
    assert '{ id: "patient", label: "Patient"' in H
    assert 'label: "Registration"' not in H.split("const TABS")[1].split("];")[0]
    assert 'tab=patient", label: "Patient"' in A
    assert 'label: "Registration"' not in A
    assert 'label: "Overview"' not in A

def test_patient_views():
    for v in ('"new", "New patient"', '"find", "Find patient"', '"history", "History"'):
        assert v in H
    assert "<FrontOfficeTab" in H and "<JourneyTab" in H
    assert 'rawTabParam === "journey" || rawTabParam === "front-office"' in H  # old links

def test_rbac_registration_inside_patient():
    assert "canRegister" in H and "read_modules.front_office" in H
