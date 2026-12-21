"""Static regression checks for 2026-12-21 live issues: orphaned hospital
owner (Clinic account not found / dashboard Could not load / session
loss) and dim homepage. Text-only, like the other audit tests."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

def read(p):
    return (ROOT / p).read_text()

def test_orphan_owner_self_heal_owner_roles_only():
    t = read("backend/core.py")
    assert "healed_missing_clinic" in t
    assert 'user.get("role") in ("admin", "doctor")' in t
    assert '"$setOnInsert": healed' in t
    # staff still fail closed
    assert "Clinic account not found" in t

def test_login_checks_org_before_minting_session():
    t = read("backend/routes/auth.py")
    assert t.index("await assert_clinic_active(user)") < t.index("set_auth_cookie(response, token)\n\n    return {\n        \"user_id\": user[\"user_id\"]")

def test_auth_context_only_401_clears_user():
    t = read("frontend/src/contexts/AuthContext.jsx")
    assert "e?.response?.status === 401" in t

def test_hospital_dashboard_error_retry():
    t = read("frontend/src/pages/hospital/Hospital.jsx")
    assert "const { data, loading, error, reload }" in t
    assert "Retry</Button>" in t

def test_homepage_never_dim():
    t = read("frontend/src/pages/Landing.jsx")
    assert "whileInView={{ opacity" not in t
    assert 'isolation:"isolate"' in t
    assert 'name="color-scheme" content="light"' in read("frontend/public/index.html")
