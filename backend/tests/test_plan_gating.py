"""Plan gating agreed 2026-12-24 (static, no DB/deps)."""
import ast, pathlib
ROOT=pathlib.Path(__file__).resolve().parents[2]
CORE=(ROOT/"backend/core.py").read_text()
tree=ast.parse(CORE)
PLAN_FEATURES=None
for n in tree.body:
    if isinstance(n,ast.Assign) and getattr(n.targets[0],"id","")=="PLAN_FEATURES":
        PLAN_FEATURES=ast.literal_eval(n.value)
assert PLAN_FEATURES

def test_basic():
    f=PLAN_FEATURES["basic"]
    assert f["branches"] is False and f["doctor_accounts"]==1
    assert f["microsite_builder"] is True and f["whatsapp_daily_quota"]==200
    for k in ("pharmacy","packages","recall","custom_microsite","revenue_analytics","prescription_uploads","patient_app","hospital"):
        assert f[k] is False,k

def test_pro_hospital():
    for tier,q in (("pro",500),("hospital",1000)):
        f=PLAN_FEATURES[tier]
        assert f["branches"] and f["doctor_accounts"] is None and f["whatsapp_daily_quota"]==q
        for k in ("pharmacy","packages","recall","custom_microsite","patient_app"):
            assert f[k] is True
    assert PLAN_FEATURES["pro"]["hospital"] is False and PLAN_FEATURES["hospital"]["hospital"] is True

def test_guards_and_enforcement():
    assert "def validate_plan_purchase" in CORE and "Downgrade blocked" in CORE
    assert "def allowed_plan_ids" in CORE and "def invalidate_entitlements" in CORE
    server=(ROOT/"backend/server.py").read_text()
    for p in ("/api/pharmacy","/api/treatment-plans","/api/followups","/api/reports/"):
        assert p in server
    assert "read_only" in server and "402" in server
    assert 'require_plan_feature(user["clinic_id"], "custom_microsite")' in (ROOT/"backend/routes/clinic.py").read_text()
    billing=(ROOT/"backend/routes/billing.py").read_text()
    assert "invalidate_entitlements(clinic_id)" in billing and billing.count("_guard_plan_purchase(user")>=2
    app=(ROOT/"frontend/src/App.js").read_text()
    for feat in ("pharmacy","packages","recall","revenue_analytics"):
        assert f'LockedFeature feature="{feat}"' in app
    assert "app.hedesk.help/dashboard" not in (ROOT/"frontend/src/pages/Landing.jsx").read_text()
