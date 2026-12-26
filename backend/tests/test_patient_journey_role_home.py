"""Static regression checks: patient journey + role home screens."""
import pathlib
ROOT = pathlib.Path(__file__).resolve().parents[2]
H = (ROOT / "backend/routes/hospital.py").read_text()
FE = (ROOT / "frontend/src/pages/hospital/Hospital.jsx").read_text()
LAYOUT = (ROOT / "frontend/src/components/AppLayout.jsx").read_text()

def test_journey_endpoints_exist_and_tenant_scoped():
    assert '@api_router.get("/hospital/journey/search")' in H
    assert '@api_router.get("/hospital/patients/{patient_id}/journey")' in H
    assert '@api_router.get("/hospital/home")' in H
    # search covers UHID/name/phone/ABHA, escaped, excludes soft-deleted
    assert 're.escape(q.strip())' in H
    assert '"deleted_at": {"$exists": False}' in H
    for field in ('"uhid": rx', '"name": rx', '"phone": rx', '"abha_id": rx'):
        assert field in H

def test_journey_timeline_covers_every_department():
    for kind in ('"token"', '"vitals"', '"opd"', '"lab"', '"radiology"',
                 '"pharmacy"', '"admission"', '"nursing"', '"mar"', '"round"',
                 '"emergency"', '"ot"', '"invoice"', '"deposit"', '"payment"'):
        assert f'ev({kind}' in H, kind
    assert 'timeline.sort(key=lambda e: e["at"], reverse=True)' in H
    # share tokens never leak through the journey
    assert H.count('pop("share_token", None)') >= 2

def test_journey_billing_follows_role_matrix():
    assert "async def _can_see_billing(user)" in H
    assert 'invoices = await rows("invoices") if can_bill else []' in H
    assert '"can_see_billing": can_bill' in H
    assert '"balance_due": round(sum(max(0, b.get("balance") or 0) for b in bills), 2)' in H

def test_role_home_mapping():
    assert '"receptionist": "reception"' in H
    assert '"nurse": "nurse"' in H
    assert '"doctor": "doctor"' in H
    assert '"accountant": "billing"' in H
    assert '"pharmacist": "pharmacy"' in H
    assert '"lab_tech": "lab"' in H
    # dues/collections only computed for billing roles
    assert "dues, collections_today, claims_open = [], None, []" in H

def test_frontend_journey_and_home_tabs():
    assert 'id: "home", label: "My Home"' in FE
    assert 'id: "journey", label: "Patient Journey"' in FE
    assert "function JourneyTab({ go, initialPatientId, onPatient })" in FE
    assert "function RoleHomeTab({ go, onQuickNew, canTab })" in FE
    assert 'data-testid="hospital-journey-tab"' in FE
    assert 'data-testid="hospital-role-home"' in FE
    assert "/hospital/journey/search" in FE
    assert "/journey`)" in FE or "/journey`" in FE
    assert 'getData("/hospital/home")' in FE
    # hospital lands on role home by default, deep-link patient supported
    assert 'searchParams.get("tab") || "home"' in FE
    assert 'initialPatientId={searchParams.get("patient") || ""}' in FE
    # role homes for the four asked roles (+ pharmacy/lab)
    for home in ('home === "reception"', 'home === "nurse"', 'home === "doctor"',
                 'home === "billing"', 'home === "pharmacy"', 'home === "lab"'):
        assert home in FE, home

def test_sidebar_links_and_active_default():
    assert "nav-hospital-home" in LAYOUT
    assert "nav-hospital-journey" in LAYOUT
    assert 'get("tab") || "home"' in LAYOUT

def test_no_duplicate_hospital_routes():
    import re
    routes = re.findall(r'@api_router\.(get|post|patch|put|delete)\("([^"]+)"\)', H)
    assert len(routes) == len(set(routes)), "duplicate hospital route"
