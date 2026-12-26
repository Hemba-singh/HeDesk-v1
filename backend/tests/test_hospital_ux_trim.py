"""Hospital UX trim guards (static, no DB).

Billing menu: daily front-desk sections first, Discount/Shares/Tariffs
+ Insurance under "More billing". Flow stepper derives its current step
from the open tab and navigates. Header is compact. Settings has a
left sub-nav (Setup / Billing & letterhead / Roles / Masters) instead
of one long page.
"""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
UI = (ROOT / "frontend/src/pages/hospital/Hospital.jsx").read_text()


def _ids(const):
    block = UI.split(f"const {const} = [", 1)[1].split("];", 1)[0]
    return re.findall(r'\["(\w+)",', block)


def test_billing_daily_first_more_behind_toggle():
    assert _ids("BILLING_DAILY_SECTIONS") == [
        "opd", "lab_radio", "dues", "advance", "emergency", "ip"]
    assert _ids("BILLING_MORE_SECTIONS") == ["discount", "shares", "masters"]
    assert 'data-testid="billing-more-toggle"' in UI
    billing = UI.split("function BillingTab", 1)[1].split("function InsuranceTab", 1)[0]
    assert "const [showMoreBilling, setShowMoreBilling]" in billing
    assert "More billing" in UI
    # Deep link to a More section opens the group; sections still render.
    assert "BILLING_MORE_SECTIONS.some(([id]) => id === initialSection)" in UI
    for sec in ("discount", "shares", "masters"):
        assert f'section === "{sec}"' in UI
    # Insurance link lives inside the More group, not the daily menu.
    more = UI.split('data-testid="billing-more-toggle"', 1)[1]
    assert 'data-testid="billing-section-insurance"' in more


def test_flow_stepper_real_state_and_navigates():
    assert "const FLOW_STEPS = [" in UI
    assert "const flowStepForTab = (id) =>" in UI
    assert "const currentStep = flowStepForTab(tab);" in UI
    assert 'aria-current={isCurrent ? "step" : undefined}' in UI
    assert "const isDone = currentStep > i;" in UI
    # Decorative always-step-1 highlight is gone.
    assert 'i === 0 ? "bg-blue-600 text-white" : "bg-slate-100"' not in UI
    # Steps navigate; Done clears the patient; RBAC-denied steps disabled.
    assert "clearPatient())" in UI
    assert "disabled={denied}" in UI
    for tabs in ('tabs: ["opd", "emergency"]', 'tabs: ["ipd", "billing", "insurance"]'):
        assert tabs in UI


def test_header_compact():
    assert 'data-testid="hospital-header"' in UI
    head = UI.split('data-testid="hospital-header"', 1)[1].split(
        'data-testid="hospital-tabs"', 1)[0]
    assert "text-xl font-bold" in head
    assert "text-[28px]" not in head and "lg:text-[32px]" not in head
    assert "h-11 px-5 text-base" not in head  # New patient shrunk
    assert 'data-testid="hospital-new-patient"' in head
    assert 'data-testid="hospital-search-patient"' in head


def test_settings_subnav_groups():
    assert _ids("SETTINGS_SECTIONS") == ["setup", "billing", "roles", "masters"]
    assert 'data-testid="settings-menu"' in UI
    for sec in ("setup", "billing", "roles", "masters"):
        assert f'settingsSection === "{sec}"' in UI
    # Setup first/open preserved; masters collapsible, not one long page.
    assert "Hospital setup ·" in UI and "collapsible defaultOpen" in UI
    assert "<Panel title={t} icon={icon} collapsible>" in UI
    # Every settings panel still present exactly once.
    for title in ("Hospital profile", "Registration & UHID", "Timings",
                  "Billing, tax & invoice", "WhatsApp messages",
                  "Pharmacy settings", "Roles & module access"):
        assert UI.count(f'title="{title}"') == 1, title
    for master in ("Departments", "Doctors", "Wards", "Beds", "Tariffs",
                   "Packages", "Lab tests", "Radiology services"):
        assert UI.count(f'<MasterManager title="{master}"') == 1, master


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
