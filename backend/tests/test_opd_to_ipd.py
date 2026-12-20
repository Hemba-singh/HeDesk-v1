from pathlib import Path
S=Path(__file__).resolve().parents[2]/"frontend/src/pages/hospital/Hospital.jsx"
def test_opd_admit():
    t=S.read_text()
    assert "Admit to IPD" in t and "admitToIpd" in t
    assert 'post("/hospital/admissions"' in t
    assert "availableBeds" in t and "lastDiagnosis" in t
