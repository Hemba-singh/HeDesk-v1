"""Hospital nav + dashboard guards (static, no DB).

One canonical nav order everywhere: grouped sidebar (desktop) and the
mobile tab bar must list modules identically. Home is ONE role-aware
dashboard; 30-day MIS numbers live in Reports, not stacked under home.
"""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
UI = (ROOT / "frontend/src/pages/hospital/Hospital.jsx").read_text()
NAV = (ROOT / "frontend/src/components/AppLayout.jsx").read_text()

CANONICAL = ["home", "patient", "opd", "emergency", "ipd", "billing", "lab",
             "radiology", "pharmacy", "nursing", "ot", "inventory",
             "insurance", "mis", "audit", "settings"]


def _tabs_order():
    block = UI.split("const TABS = [", 1)[1].split("];", 1)[0]
    return re.findall(r'\{ id: "(\w+)"', block)


def _sidebar_order():
    block = NAV.split("const HOSPITAL_NAV = [", 1)[1].split("];", 1)[0]
    # Team is its own route (/team), not a hospital tab.
    return [t for t in re.findall(r"/hospital\?tab=(\w+)", block)]


def test_one_nav_order_sidebar_equals_tabs():
    assert _tabs_order() == CANONICAL
    assert _sidebar_order() == CANONICAL


def test_tabbar_mobile_only_sidebar_desktop():
    assert 'className="hospital-tabbar mb-4 md:hidden"' in UI
    assert 'className="hidden md:block">{Sidebar}' in NAV


def test_role_fast_tabs_render_in_canonical_order():
    assert "const ROLE_FAST_TABS = {" in UI
    for role, own in (("nurse", "nursing"), ("pharmacist", "pharmacy"),
                      ("lab_tech", "lab"), ("accountant", "billing")):
        line = re.search(rf'{role}: \[([^\]]+)\]', UI).group(1)
        assert f'"{own}"' in line, role
    # Selection by role, rendering from visibleTabs (canonical TABS order).
    assert "ROLE_FAST_TABS[perms?.role] || DEFAULT_FAST_TABS" in UI
    assert "visibleTabs.filter((t) => FAST.includes(t.id))" in UI


def test_single_role_aware_dashboard():
    assert "function DashboardTab" not in UI
    assert "hospital-dashboard-tab" not in UI
    assert UI.count("<RoleHomeTab") == 1
    assert 'data-testid="hospital-role-home"' in UI
    # One Refresh on home (the role dashboard's), 30d MIS stays in Reports.
    home = UI.split("function RoleHomeTab", 1)[1].split("function FrontOfficeTab", 1)[0]
    assert home.count("> Refresh") == 1
    assert "Collections (30d)" not in home
    assert 'data-testid="dashboard-new-patient"' in home  # Start here kept


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
