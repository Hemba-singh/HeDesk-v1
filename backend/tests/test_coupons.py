"""Coupon system: pure pricing/eligibility logic + wiring (no DB/deps)."""
import ast, pathlib, re
from datetime import datetime, timezone, timedelta
from typing import Optional

ROOT = pathlib.Path(__file__).resolve().parents[2]
COUPONS = (ROOT / "backend/routes/coupons.py").read_text()
BILLING = (ROOT / "backend/routes/billing.py").read_text()
REFUNDS = (ROOT / "backend/routes/platform_refunds.py").read_text()
CORE = (ROOT / "backend/core.py").read_text()
SERVER = (ROOT / "backend/server.py").read_text()

# Exec only the pure helpers from coupons.py (module itself needs Mongo/env).
tree = ast.parse(COUPONS)
wanted = {"normalize_code", "compute_discount", "_parse_dt",
          "coupon_eligibility_error", "newyear20_seed"}
ns = {"re": re, "datetime": datetime, "timezone": timezone,
      "timedelta": timedelta, "Optional": Optional,
      "ANNUAL_PLAN_IDS": ["basic_annual", "pro_annual", "hospital_annual"]}
for node in tree.body:
    if isinstance(node, ast.FunctionDef) and node.name in wanted:
        exec(compile(ast.Module(body=[node], type_ignores=[]), "coupons", "exec"), ns)
normalize_code = ns["normalize_code"]
compute_discount = ns["compute_discount"]
eligibility = ns["coupon_eligibility_error"]
seed = ns["newyear20_seed"]()
NOW = datetime(2027, 1, 3, tzinfo=timezone.utc)


def test_newyear20_economics():
    assert seed["code"] == "NEWYEAR20" and seed["active"] is True
    assert seed["max_redemptions"] == 10 and seed["max_per_clinic"] == 1
    assert seed["plan_ids"] == ["basic_annual", "pro_annual", "hospital_annual"]
    assert seed["expires_at"].startswith("2027-01-07")
    for list_price, payable in ((6990, 5592), (8990, 7192), (13990, 11192)):
        out = compute_discount(seed, list_price)
        assert out["payable"] == payable, out
        assert out["discount"] == list_price - payable


def test_flat_and_caps_and_floor():
    assert compute_discount({"type": "flat", "value": 1000}, 8990)["payable"] == 7990
    capped = compute_discount(
        {"type": "percent", "value": 50, "max_discount": 500}, 8990)
    assert capped["discount"] == 500 and capped["payable"] == 8490
    floor = compute_discount({"type": "percent", "value": 100}, 699)
    assert floor["payable"] == 1.0  # never below ₹1
    assert compute_discount({"type": "trial_days", "value": 14}, 8990)["discount"] == 0


def test_normalize():
    assert normalize_code(" newyear 20 ") == "NEWYEAR20"
    assert normalize_code(None) == ""


def test_eligibility():
    assert eligibility(seed, "pro_annual", now=NOW) is None
    assert eligibility(seed, "pro", now=NOW) == "wrong_plan"          # annual only
    assert eligibility(None, "pro_annual", now=NOW) == "not_found"
    assert eligibility({**seed, "active": False}, "pro_annual", now=NOW) == "inactive"
    after = datetime(2027, 1, 8, tzinfo=timezone.utc)
    assert eligibility(seed, "pro_annual", now=after) == "expired"
    before = datetime(2026, 12, 30, tzinfo=timezone.utc)
    assert eligibility(seed, "pro_annual", now=before) == "not_started"
    assert eligibility(seed, "pro_annual", now=NOW, total_held=10) == "exhausted"
    assert eligibility(seed, "pro_annual", now=NOW, clinic_held=1) == "per_clinic_limit"
    assert eligibility(seed, "pro_annual", now=NOW,
                       has_paid_before=True) == "not_first_payment"


def test_checkout_wiring():
    # Both gateways accept a code, reserve server-side, charge payable.
    assert CORE.count("coupon_code: Optional[str] = None") == 2
    assert BILLING.count("reserve_coupon(payload.coupon_code") == 2
    assert 'notes["coupon_code"] = coupon["code"]' in BILLING
    assert '"coupon_discount": coupon["discount"]' in BILLING
    assert '"list_amount": plan["amount"]' in BILLING
    # Order failure releases the reservation (Stripe + Razorpay).
    assert BILLING.count("release_coupon_reservation(redemption_id=") == 2
    # Activation redeems exactly in the atomic claim path + Stripe paths.
    assert BILLING.count("redeem_coupon_for_order(") == 3


def test_webhook_payable_and_release():
    # Webhook amount check compares against txn.amount = discounted payable.
    assert "coupon-discounted payable" in REFUNDS
    assert 'expected_paise = int(round(float(txn.get("amount")' in REFUNDS
    # Failed payment frees the slot; refund keeps it consumed.
    assert "release_coupon_reservation(order_id=order_id)" in REFUNDS
    assert "mark_coupon_refunded" in REFUNDS


def test_admin_and_seed_and_indexes():
    for route in ('@padmin_router.get("/coupons")',
                  '@padmin_router.post("/coupons")',
                  '@padmin_router.post("/coupons/{code}/disable")',
                  '@api_router.post("/coupons/validate")',
                  '@api_router.post("/coupons/apply-trial")'):
        assert route in COUPONS, route
    # Seed is insert-only: disabling NEWYEAR20 is never undone by reseeding.
    assert '"$setOnInsert": newyear20_seed()' in COUPONS
    # Atomic cap claim + unique per-clinic slot.
    assert COUPONS.count('{"$ifNull": ["$held_count", 0]}') >= 2
    assert "coupon_slots" in COUPONS
    assert "coupons," in SERVER and 'db.coupons.create_index("code", unique=True)' in SERVER
    # Generic error only — no eligibility oracle for clinics.
    assert 'GENERIC_ERROR = "This code is not valid for this plan"' in COUPONS
