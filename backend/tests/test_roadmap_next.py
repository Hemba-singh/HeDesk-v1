"""Static guards: hospital trial gate, phone signup, email verification, landing honesty."""
import pathlib
ROOT = pathlib.Path(__file__).resolve().parents[2]
def read(p): return (ROOT/p).read_text()

def test_hospital_gate_feature_based():
    t = read("backend/routes/hospital.py")
    assert 'ent.get("features")' in t and '"hospital"' in t
    assert 'ent.get("plan") != "hospital"' not in t  # trial hospitals were locked out

def test_signup_phone_required():
    t = read("backend/routes/auth.py")
    assert "10-digit mobile" in t and '"phone": phone' in t
    assert "phone" in read("backend/core.py").split("class SignupRequest")[1].split("class ")[0]

def test_email_verification_hashed():
    t = read("backend/routes/auth.py")
    assert "/auth/verify-email" in t and "/auth/resend-verification" in t
    assert "email_verification_tokens" in t and "token_hash" in t
    assert '"email_verified": False' in t and '"email_verified": True' in t  # google

def test_landing_no_unverified_claims():
    t = read("frontend/src/pages/Landing.jsx")
    for bad in ["80+ clinics", "80+ practices", "value: 800", "no-show reduction"]:
        assert bad not in t, bad
    assert "₹1,399" in t and "14-day" in t
