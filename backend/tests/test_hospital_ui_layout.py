"""Hospital BoardUI layout guards (static, no DB)."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
UI = (ROOT / "frontend/src/pages/hospital/Hospital.jsx").read_text()
NAV = (ROOT / "frontend/src/components/AppLayout.jsx").read_text()
CSS = (ROOT / "frontend/src/index.css").read_text()


def test_grouped_hospital_sidebar():
    for group in ("Main", "Patient flow", "Clinical", "Operations", "Admin"):
        assert f'group: "{group}"' in NAV
    assert "item.group !== navItems[index - 1]?.group" in NAV
    # Necessary-first order is unchanged.
    assert NAV.index('label: "Dashboard"') < NAV.index('label: "Patient"') < NAV.index('label: "OPD"')


def test_hospital_header_and_tabbar():
    assert "hospital-tabbar" in UI and "hospital-tab-active" in UI
    assert 'role="tablist"' in UI and "aria-selected" in UI
    assert "active?.desc" in UI
    assert UI.count('desc: "') >= 16  # every hospital tab explains itself
    assert UI.count('data-testid="hospital-search-patient"') == 1


def test_boardui_surfaces():
    for cls in ("hospital-panel", "hospital-kpi", "hospital-row",
                "hospital-empty", "hospital-icon-chip", "hospital-eyebrow"):
        assert f".{cls}" in CSS
        assert cls in UI
    assert "board-input" in UI and "board-label" in UI


def test_patient_flow_polish():
    assert "Today at a glance" in UI  # no duplicate Dashboard heading
    assert "Current patient" in UI and "shadow-md backdrop-blur" in UI
    assert "no re-search" in UI


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
