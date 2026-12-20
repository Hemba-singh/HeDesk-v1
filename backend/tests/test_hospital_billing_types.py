"""Static guards: separate OPD / lab-radio / emergency billing types,
discount requests, advance deposits, referral/runner shares, and the
registration-clarity fields (no DB/env needed, source assertions only).
Run directly: python3 backend/tests/test_hospital_billing_types.py
"""
import ast
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
H = (ROOT / "routes" / "hospital.py").read_text()


def test_hospital_py_parses_and_no_duplicate_routes():
    ast.parse(H)
    routes = re.findall(r'@api_router\.(get|post|put|patch|delete)\("([^"]+)"', H)
    assert len(routes) == len(set(routes)), "duplicate hospital route registered"


def test_registration_clarity_fields():
    for field in ("dob", "blood_group", "address", "city", "referral_type",
                  "referral_name", "issue_token"):
        assert field in H, field
    assert 'Literal["self","doctor","asha","runner","other"]' in H
    assert "issue_token:bool=True" in H
    # validation: age 0-130, phone 7-15 digits with optional +
    assert "0 <= body.age <= 130" in H
    assert r"\+?\d{7,15}" in H
    # token optional; WhatsApp token message only inside the token branch
    assert "if body.issue_token:" in H
    assert '"is_new_patient":is_new_patient' in H
    assert '"duplicate_reused":duplicate_reused' in H
    assert "duplicate_reused=True" in H and "is_new_patient=True" in H
    # existing response keys kept
    assert '{"patient":patient,"token":token' in H


def test_standalone_bill_models_and_routes():
    for cls in ("class HospitalBillItemIn", "class HospitalBillIn",
                "class DiscountRequestIn", "class AdvanceDepositIn"):
        assert cls in H, cls
    assert 'bill_type: Literal["opd","lab_radio","emergency"]' in H
    assert "min_length=1" in H  # at least one bill item
    for path in ("/hospital/billing/bills",
                 "/hospital/billing/bills/{bill_id}",
                 "/hospital/billing/bills/{bill_id}/payments",
                 "/hospital/billing/bills/{bill_id}/finalize",
                 "/hospital/billing/lab-radio/unbilled",
                 "/hospital/billing/dues",
                 "/hospital/billing/summary",
                 "/hospital/billing/discount-requests",
                 "/hospital/billing/discount-requests/{request_id}",
                 "/hospital/billing/advance-deposits",
                 "/hospital/billing/shares"):
        assert path in H, path
    assert "hospital_bills" in H
    # bill numbers per type via counter
    assert '"opd":"OPD","lab_radio":"LAB","emergency":"EMG"' in H
    assert '_next_counter(cid,f"bill_{body.bill_type}")' in H
    # every billing-types endpoint is billing-module guarded
    section = H[H.index("Separate billing types"):H.index("# ---- Insurance")]
    assert section.count('require_module("billing")') >= 13


def test_bill_computation_and_double_billing_guard():
    assert "def _standalone_bill_totals" in H
    assert "Give discount amount or percent, not both" in H
    assert "referral_share_amount" in H and "runner_share_amount" in H
    assert '"paid" if balance<=0' in H  # zero-total bill is paid
    # lab/radio orders: tenant-scoped lookup, already-billed -> 409, atomic claim
    assert "double-billing blocked" in H
    assert H.count("double-billing blocked") >= 2
    assert '"billed_bill_id":bill_id' in H and '"billed_at":billed_at' in H
    assert "hospital_lab_orders" in H and "hospital_radiology_orders" in H
    # tariff master pricing + inactive tariff 409
    assert "Tariff is deactivated" in H
    # overpayment blocked on due collection
    assert "Payment cannot exceed the balance due" in H
    # finalize: invoice per type, share token never returned
    assert 'f"hospital_{bill[' in H or "hospital_{bill['bill_type']}" in H
    assert 'k!="share_token"' in H
    assert "Bill already finalized" in H


def test_discount_requests_approval_flow():
    assert "hospital_discount_requests" in H
    assert "Give exactly one of bill_id or admission_id" in H
    assert '"status":"pending"' in H
    # only admin/doctor/super_admin may approve
    assert 'user.get("role") not in ("admin","doctor","super_admin")' in H
    assert "Discount approval needs admin/doctor" in H
    # approved discount applies to standalone bill and IP admission alike,
    # finalized bills stay locked (request remains pending)
    assert "discount cannot change" in H
    assert "_recompute_standalone_bill(bill)" in H
    assert "hospital.discount_request" in H
    assert "hospital.discount_request_review" in H


def test_advance_deposits_and_shares():
    assert "hospital_advance_deposits" in H
    assert '"kind":"ip"' in H and '"kind":"advance"' in H
    assert '"status":"held"' in H
    # IP advance reuses the existing IPD deposits collection
    assert "db.hospital_deposits.insert_one" in H
    # shares aggregate referral + runner, positive amounts only
    assert '"referral","referral_name","referral_share_amount"' in H
    assert '"runner","runner_name","runner_share_amount"' in H
    assert "amount<=0" in H


def test_mis_and_journey_include_standalone_bills():
    assert "standalone_payments" in H and "advance_deposits" in H
    assert "deposits+payments+standalone_payments+advance_deposits" in H
    assert "dues+=sum(max(0,float(b.get(\"balance\")" in H
    # journey: standalone bills only for billing roles, timeline invoice events
    assert 'standalone_bills = await rows("hospital_bills") if can_bill else []' in H
    assert '"standalone_bills": standalone_bills' in H


if __name__ == "__main__":
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print(f"ok {name}")
    print("all hospital billing-types checks passed")
