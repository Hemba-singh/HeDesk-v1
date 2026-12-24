"""Settings collapse/expand: setup first+open, rest closed (static)."""
import pathlib
ROOT=pathlib.Path(__file__).resolve().parents[2]
S=(ROOT/"frontend/src/pages/Settings.jsx").read_text()
H=(ROOT/"frontend/src/pages/hospital/Hospital.jsx").read_text()
def test_clinic_settings():
    assert "useState({ profile: true })" in S  # only setup open
    for k in ("profile","status","doctor","upi","logo","letterhead","branding","microsite"):
        assert f'sectionHeader("{k}")' in S and f'sectionBody("{k}"' in S and f'chevron("{k}")' in S
    # visual order: setup(3) before status..branding, microsite last(11)
    assert 'order-3" data-testid="profile-card"' in S
    assert 'order-11" data-testid="microsite-card"' in S
    assert "{org} setup" in S and 'className="contents"' in S
    assert "aria-expanded" in S
def test_hospital_settings():
    assert "collapsible = false, defaultOpen = false" in H
    assert "collapsible defaultOpen" in H  # hospital setup first, open
    assert H.count("collapsible")>=10
    for t in ("Hospital profile","Registration & UHID","Timings","Billing, tax & invoice",
              "WhatsApp messages","Pharmacy settings","Roles & module access"):
        assert f'title="{t}"' in H
