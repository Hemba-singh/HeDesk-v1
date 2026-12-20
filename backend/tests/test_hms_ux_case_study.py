import pathlib
ROOT = pathlib.Path(__file__).resolve().parents[2]
H = (ROOT / "frontend/src/pages/hospital/Hospital.jsx").read_text()
DOC = (ROOT / "docs/HMS_UX_CASE_STUDY.md").read_text()

def test_ctrl_k_palette():
    assert "patient-palette" in H and '"k"' in H and "Escape" in H

def test_recent_patients():
    assert "recent-patients" in H and "hedesk_recent_patients" in H

def test_flow_stepper_and_shortcuts():
    assert "patient-flow-stepper" in H and "Alt+1" in DOC or "altKey" in H

def test_doc_sources():
    assert "pubmed.ncbi.nlm.nih.gov/29982549" in DOC
    assert "reference only" in DOC
