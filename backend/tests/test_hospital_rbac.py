"""Static RBAC tests: roles, read/write module matrix, route gating, tab hiding."""
import ast, pathlib, re
ROOT = pathlib.Path(__file__).resolve().parents[2]
H = (ROOT / "backend/routes/hospital.py").read_text()
FE = (ROOT / "frontend/src/pages/hospital/Hospital.jsx").read_text()

def _dict(name):
    m = re.search(name + r" = (\{.*?\n\})", H, re.S)
    return ast.literal_eval(m.group(1))

WRITE = _dict("MODULE_ROLES"); READ = _dict("MODULE_READ_ROLES")
ROLES = {"admin","doctor","receptionist","nurse","pharmacist","lab_tech","accountant"}

def test_all_roles_present():
    for r in ROLES: assert f'"{r}"' in H
    assert '"reception": "receptionist"' in H and '"lab": "lab_tech"' in H

def test_matrix_covers_same_modules_and_valid_roles():
    assert set(WRITE) == set(READ)
    for matrix in (WRITE, READ):
        for mod, roles in matrix.items():
            assert "admin" in roles, mod
            assert set(roles) <= ROLES, (mod, roles)

def test_write_implies_read():
    for mod in WRITE: assert set(WRITE[mod]) <= set(READ[mod]), mod

def test_money_and_clinical_scoping():
    for mod in ("billing","insurance","mis","audit"):
        assert "nurse" not in READ[mod] and "lab_tech" not in READ[mod] and "pharmacist" not in READ[mod]
    assert set(READ["nursing"]) == {"admin","doctor","nurse"}
    assert "accountant" in READ["billing"] and "accountant" not in READ["opd"]
    assert "pharmacist" in WRITE["pharmacy"] and "lab_tech" in WRITE["lab"]
    assert "receptionist" in WRITE["front_office"]

def test_sensitive_gets_gated():
    for fn in ("list_admissions","list_notes","claims","patient_emr","list_consultations","list_pos"):
        assert re.search(r"async def "+fn+r"\(.*?require_module_read\(", H, re.S), fn
    assert "def require_module_read" in H and '"read_modules"' in H

def test_frontend_hides_tabs():
    assert "TAB_MODULE" in FE and "read_modules" in FE and "tabDenied" in FE
    assert 'data-testid="hospital-tab-denied"' in FE
