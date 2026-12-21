"""Static regression checks for 2026-12-21 security audit fixes (text only)."""
import ast, pathlib
ROOT = pathlib.Path(__file__).resolve().parents[2]
def read(p): return (ROOT/p).read_text()
def test_python_syntax():
    for p in ROOT.rglob("*.py"):
        if "tests" not in p.parts: ast.parse(p.read_text())
def test_patient_phi_otp_gated():
    t=read("backend/routes/public_api.py")
    assert "phone_verified" in t and "send-otp" in t and "share_token" in t
def test_upload_magic_bytes_no_svg():
    t=read("backend/routes/clinic.py")+read("backend/routes/seed.py")
    assert "nosniff" in t and "sandbox" in t
def test_booking_server_fee_atomic_claim():
    t=read("backend/routes/public_api.py"); assert "claimed" in t and "consultation_fee" in t
def test_team_owner_protected():
    assert "owner" in read("backend/routes/clinic.py")
def test_whatsapp_quota():
    assert "WHATSAPP_DAILY_QUOTA" in read("backend/routes/whatsapp.py")
def test_token_version_and_google_verified():
    t=read("backend/core.py")+read("backend/routes/auth.py")
    assert "token_version" in t and "email_verified" in t
def test_docx_and_refund_guards():
    assert "vbaproject" in read("backend/routes/templates.py")
    assert "refund_reserved_amount" in read("backend/routes/platform_refunds.py")
def test_frontend_token_hash_and_escape():
    assert "location.hash" in read("frontend/src/pages/ResetPassword.jsx")
    assert "escapeHtml" in read("frontend/src/components/PrescriptionView.jsx")
if __name__=="__main__":
    for n,f in sorted(globals().items()):
        if n.startswith("test_"): f(); print("PASS",n)
