"""Clinic vs hospital team roles separate (static, no DB)."""
import ast, pathlib
ROOT=pathlib.Path(__file__).resolve().parents[2]
CORE=(ROOT/"backend/core.py").read_text(); tree=ast.parse(CORE)
vals={}
for n in tree.body:
    if isinstance(n,ast.Assign) and getattr(n.targets[0],"id","") in ("CLINIC_ROLES","HOSPITAL_ROLES"):
        vals[n.targets[0].id]=ast.literal_eval(n.value)
def test_roles_separate():
    assert vals["CLINIC_ROLES"]==("admin","doctor","receptionist","pharmacist","accountant")
    assert "nurse" not in vals["CLINIC_ROLES"] and "lab_tech" not in vals["CLINIC_ROLES"]
    assert set(vals["HOSPITAL_ROLES"])=={"admin","doctor","receptionist","nurse","pharmacist","lab_tech","accountant"}
    assert "def validate_team_role" in CORE and "hospital system only" in CORE
def test_backend_and_ui_enforce():
    clinic=(ROOT/"backend/routes/clinic.py").read_text()
    assert clinic.count("validate_team_role(")>=2  # create + role change
    team=(ROOT/"frontend/src/pages/Team.jsx").read_text()
    assert "CLINIC_ROLE_OPTIONS" in team and "HOSPITAL_ROLE_OPTIONS" in team
    assert 'account_type === "hospital" ? HOSPITAL_ROLE_OPTIONS : CLINIC_ROLE_OPTIONS' in team
    clinic_block=team.split("CLINIC_ROLE_OPTIONS = [")[1].split("];")[0]
    assert "nurse" not in clinic_block and "lab_tech" not in clinic_block
