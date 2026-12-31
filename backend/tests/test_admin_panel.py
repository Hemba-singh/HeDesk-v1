"""Static guards: admin panel clinics/hospitals, MRR/funnel, referrals, security."""
import pathlib
ROOT = pathlib.Path(__file__).resolve().parents[2]
def read(p): return (ROOT/p).read_text()

def test_admin_secure_only():
    t = read("backend/routes/platform_admin.py")
    assert 'role": "super_admin"' in t and "get_platform_admin" in t
    c = read("backend/routes/platform_clinics.py")
    # every padmin route depends on platform admin auth
    assert c.count("Depends(get_platform_admin)") >= 15

def test_hospital_plan_actions():
    assert '"hospital"' in read("backend/routes/platform_admin.py").split("class PlanChange")[1].split("class ")[0]
    assert "hospital_annual" in read("backend/routes/platform_admin.py")
    assert 'update["account_type"] = "hospital"' in read("backend/routes/platform_clinics.py")

def test_dashboard_mrr_funnel_referrals():
    t = read("backend/routes/platform_clinics.py")
    for key in ['"mrr"', '"arr"', '"funnel"', '"by_account_type"', '"paid_active"', '"/referrals"']:
        assert key in t, key
    assert "_referral_payout_due" in t and "1000.0" in t and "300.0" in t

def test_clinics_filter_and_contact():
    t = read("backend/routes/platform_clinics.py")
    assert "account_type: Optional[str]" in t
    for key in ["contact_email", "contact_phone", "days_left", "is_paid"]:
        assert key in t, key

def test_referral_capture_signup():
    assert "referral_code" in read("backend/core.py").split("class SignupRequest")[1].split("class ")[0]
    assert '"referral_code": referral_code or None' in read("backend/routes/auth.py")
    assert 'get("ref")' in read("frontend/src/pages/Signup.jsx")

def test_dashboard_recent_coupons_expiring():
    t = read("backend/routes/platform_clinics.py")
    for key in ['"recent_signups"', '"recent_payments"', '"coupons"', '"plans_expiring"',
                "discount_given", "coupon_redemptions"]:
        assert key in t, key
    f = read("frontend/src/pages/PlatformAdmin.jsx")
    for s in ["Recent signups", "Recent payments", "Paid plans expiring in 14 days",
              'setStateFilter("expiring")', 'setTypeFilter("hospital")']:
        assert s in f, s

def test_frontend_panel():
    t = read("frontend/src/pages/PlatformAdmin.jsx")
    for s in ["Clinics & Hospitals", "MRR", "Funnel", "Referrals", "Hospital ₹1,399/mo",
              "Extend trial", "Disable account", "Enable account", "Mark payout paid"]:
        assert s in t, s
