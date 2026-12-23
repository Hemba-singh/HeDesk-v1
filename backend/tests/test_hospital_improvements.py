"""Hospital improvement slice guards (static, no DB)."""
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]
H=(ROOT/"backend/routes/hospital.py").read_text()
UI=(ROOT/"frontend/src/pages/hospital/Hospital.jsx").read_text()
NAV=(ROOT/"frontend/src/components/AppLayout.jsx").read_text()

def test_advance_apply():
    assert '/hospital/billing/advance-deposits/{deposit_id}/apply' in H
    assert 'remaining_amount' in H and 'Advance belongs to another patient' in H
    assert 'Apply to due' in UI
def test_package_apply_ui():
    assert 'apply-package?package_id=' in UI and 'Apply package' in UI
def test_discount_and_refund_due():
    assert H.count('Discount would make total less than already paid')>=3
    assert '"refund_due"' in H and 'Refund due' in UI
    assert 'balance=round(max(0,total-paid),2)' in H
def test_invoice_snapshot_sync():
    assert H.count('"paid_amount"')>=3 and H.count('"balance_due"')>=3
    assert 'finalized_invoice_id' in H
def test_bed_history():
    assert 'bed_segments' in H and 'Bed {seg.bed_label' in UI
def test_sidebar_aliases():
    assert 'reception: "receptionist"' in NAV and 'lab: "lab_tech"' in NAV
    assert 'super_admin' in NAV
if __name__=="__main__":
    for n,f in list(globals().items()):
        if n.startswith("test_"): f(); print("ok",n)
