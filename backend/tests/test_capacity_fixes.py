"""Static capacity-fix checks (50 clinics + 10 hospitals audit 2026-12-21)."""
import pathlib
ROOT = pathlib.Path(__file__).resolve().parents[1]
def read(p): return (ROOT / p).read_text()
def test_motor_pool(): assert "maxPoolSize" in read("core.py")
def test_bcrypt_threaded():
    assert "hash_password_async" in read("core.py")
    assert "await verify_password_async" in read("routes/auth.py")
def test_entitlements_cache(): assert "_ENT_TTL" in read("core.py")
def test_hospital_indexes():
    s = read("server.py")
    for c in ["hospital_bills","hospital_lab_orders","hospital_emergency","hospital_tokens"]:
        assert c in s
    assert '"uhid"' in s and "staff_rate_limit_middleware" in s
def test_pdf_threaded():
    assert "asyncio.to_thread(_convert_docx_to_pdf" in read("routes/billing.py")
    assert "asyncio.to_thread(_convert_docx_to_pdf" in read("routes/templates.py")
def test_mis_date_filtered():
    s = read("routes/hospital.py")
    assert 'hospital_deposits.find({"clinic_id":cid,"created_at":{"$gte":since}}' in s
