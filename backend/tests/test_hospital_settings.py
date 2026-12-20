"""Static guards for Hospital Settings / setup (no DB/env needed)."""
import ast, re
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
H = (ROOT / "routes" / "hospital.py").read_text()
P = (ROOT / "routes" / "patients.py").read_text()
FE = (ROOT.parents[0] / "frontend/src/pages/hospital/Hospital.jsx").read_text()
LAYOUT = (ROOT.parents[0] / "frontend/src/components/AppLayout.jsx").read_text()

def test_parse():
    ast.parse(H); ast.parse(P)

def test_settings_endpoints_and_sections():
    for path in ["/hospital/settings", "/hospital/settings/setup-defaults"]:
        assert path in H, path
    for section in ["profile","registration","timings","billing","tax",
                    "pharmacy","whatsapp","roles"]:
        assert f'"{section}"' in H, section
    assert "DEFAULT_HOSPITAL_SETTINGS" in H and "_validate_settings" in H
    assert "_setup_checklist" in H

def test_masters_crud():
    for path in ["/hospital/departments/{department_id}", "/hospital/doctors",
                 "/hospital/doctors/{doctor_id}", "/hospital/tariffs/{tariff_id}",
                 "/hospital/packages/{package_id}", "/hospital/lab/tests",
                 "/hospital/lab/tests/{lab_test_id}", "/hospital/radiology/services",
                 "/hospital/radiology/services/{radiology_service_id}",
                 "/hospital/wards/{ward_id}", "/hospital/beds/{bed_id}"]:
        assert path in H, path
    assert "is_active" in H  # deactivate, never hard-delete masters

def test_settings_wired_into_flows():
    assert "_format_uhid" in H and "uhid_prefix" in P       # UHID prefix/padding
    assert "invoice_number" in H and "invoice_prefix" in H  # invoice numbering
    assert "discount_approval_pct" in H                     # discount threshold
    assert "default_gst_pct" in H                           # default GST
    assert "templates" in H and "skipped_disabled" in H     # WhatsApp templates/toggle
    assert "module_roles" in H                              # configurable RBAC
    assert "hospital_lab_tests" in H and "catalog_id" in H  # catalog-priced orders

def test_frontend_settings_tab():
    assert "function SettingsTab" in FE and "function MasterManager" in FE
    assert 'id: "settings", label: "Hospital Settings"' in FE
    assert "/hospital?tab=settings" in LAYOUT
    for label in ["Hospital profile","Registration & UHID","Timings",
                  "Billing, tax & invoice","WhatsApp messages",
                  "Roles & module access","Departments","Doctors","Wards","Beds",
                  "Tariffs","Packages","Lab tests","Radiology services"]:
        assert label in FE, label

def test_no_duplicate_routes():
    routes = re.findall(r'@api_router\.(get|post|put|patch|delete)\("([^"]+)"', H)
    assert len(routes) == len(set(routes))
    assert len(routes) >= 85
