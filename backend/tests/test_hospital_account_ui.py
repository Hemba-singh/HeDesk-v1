"""Static guard: hospital accounts must see the hospital platform.

Regression (2026-12-20): hospital signup landed inside the clinic
management UI — login always routed to /dashboard, team members had no
account_type, and the sidebar/branding were clinic-first for everyone.
"""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def read(rel):
    return (ROOT / rel).read_text()


def test_login_routes_hospital_to_hospital_home():
    login = read("frontend/src/pages/Login.jsx")
    assert 'data?.account_type === "hospital"' in login
    assert 'navigate("/hospital")' in login


def test_signup_routes_hospital_to_hospital_home():
    signup = read("frontend/src/pages/Signup.jsx")
    assert 'form.account_type === "hospital" ? "/hospital" : "/dashboard"' in signup


def test_auth_me_and_login_report_account_type_with_org_fallback():
    auth = read("backend/routes/auth.py")
    assert "_account_type_for" in auth
    assert auth.count("await _account_type_for(user)") >= 2  # login + /me


def test_team_members_inherit_account_type():
    clinic = read("backend/routes/clinic.py")
    assert '"account_type": ent.get("account_type")' in clinic


def test_sidebar_is_hospital_first_for_hospital_accounts():
    layout = read("frontend/src/components/AppLayout.jsx")
    assert 'user?.account_type === "hospital"' in layout
    assert "Hospital Dashboard" in layout
    assert "Hospital Manager" in layout
    assert "HeDesk — Hospital Management" in layout
    # Clinic nav unchanged: Hospital item stays as the upsell entry.
    assert '{ to: "/hospital", label: "Hospital"' in layout
