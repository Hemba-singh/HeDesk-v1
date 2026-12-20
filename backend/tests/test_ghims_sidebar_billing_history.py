"""Static checks: GHIMS-style grouped sidebar + billing history (no patient data copied)."""
import pathlib
ROOT = pathlib.Path(__file__).resolve().parents[2]
LAYOUT = (ROOT / "frontend/src/components/AppLayout.jsx").read_text()
HOSP = (ROOT / "frontend/src/pages/hospital/Hospital.jsx").read_text()

def test_sidebar_groups():
    for label in ["Patient", "OPD", "IPD", "Billing", "OT", "Report", "HR",
                  "Hospital Account", "Service Master", "Hospital Setting"]:
        assert f'label: "{label}"' in LAYOUT, label
    assert "HOSPITAL_GROUPS" in LAYOUT and "aria-expanded" in LAYOUT
    for sub in ["OPD Ticket & Services Billing", "Lab & Radio Billing",
                "Bill Due Collection", "Discount Request", "Advance Deposit",
                "EMG Final Billing", "IP Final Billing", "Billing History"]:
        assert sub in LAYOUT, sub
    # BoardUI style kept: white sidebar, slate/blue selected ring, no GHIMS gradient
    assert "shadow-nav-selected" in LAYOUT and "bg-white" in LAYOUT

def test_billing_history_table():
    assert "function BillingHistory" in HOSP
    for txt in ["Billing History", "record(s) found", "Totals (", "window.print",
                "Date from", "Referral type", "Collected by"]:
        assert txt in HOSP, txt
    assert 'bill=history' in LAYOUT and '"history", "Billing History"' in HOSP

if __name__ == "__main__":
    test_sidebar_groups(); test_billing_history_table(); print("ok")
