"""Static regression checks for HMS audit fixes (no DB / no imports of app)."""
import pathlib
ROOT = pathlib.Path(__file__).resolve().parents[2]
H = (ROOT / "backend/routes/hospital.py").read_text()
FE = (ROOT / "frontend/src/pages/hospital/Hospital.jsx").read_text()
TEAM = (ROOT / "frontend/src/pages/Team.jsx").read_text()
LAYOUT = (ROOT / "frontend/src/components/AppLayout.jsx").read_text()

def test_team_user_defined_in_subcomponents():
    assert TEAM.count("const { user } = useAuth();") >= 3

def test_ot_uses_ot_id():
    assert 'idOf(selected, "ot_id"' in FE
    assert 'idOf(b, "ot_id"' in FE

def test_bed_cleaning_can_be_freed():
    assert "/status`, { status: \"available\" }" in FE
    assert 'b.is_active !== false' in FE

def test_optional_list_params():
    assert "async def list_notes(admission_id:Optional[str]=Query(None)" in H
    assert "async def list_vitals(patient_id:Optional[str]=Query(None)" in H

def test_emergency_active_and_lab_status_filter():
    assert '"$in":["waiting","stabilising"]' in H
    assert "async def lab_list(status:Optional[str]=Query(None)" in H
    assert "async def rad_list(status:Optional[str]=Query(None)" in H

def test_settings_clearing_and_registration_rules():
    assert 'if "profile" in incoming:' in H
    assert "require_abha" in H and "ABHA ID is required" in H
    assert "settings: settings?.settings || null" in FE

def test_module_guards_aligned():
    for mod in ('"ipd"', '"ot"', '"lab"', '"radiology"', '"settings"'):
        assert f"require_module({mod})" in H

def test_inventory_and_audit_shapes():
    assert "stock_qty" in FE and 'store: "central"' in FE
    assert "p.module_roles" in FE
    assert "payer_mix?.by_mode" in FE

def test_insurance_nav_imported():
    assert "ShieldCheck," in LAYOUT and "nav-hospital-insurance" in LAYOUT

def test_backend_integrity_guards():
    assert "Atomic bed claim" in H
    assert "Bill already finalized; items cannot change" in H
    assert 'row.pop("share_token",None)' in H
    assert "Emergency case already" in H
    assert "Purchase order already received" in H
