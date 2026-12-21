"""Static tests for clinic P0+P1 backend (branches, follow-ups, treatment
plans, EMR depth, typeahead, RBAC).

These run without a server/DB/FastAPI: they parse the sources with `ast`,
assert route registration + dependency wiring, and execute the pure helper
functions extracted from clinic_plus.py. Live API tests belong with the
existing integration suite once deployed to a test environment.
"""
import ast
import re
import unittest
import uuid
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]


def read(rel):
    return (BACKEND / rel).read_text()


def routes_in(rel):
    """{(method, path): function_name} from @api_router.<method>("<path>")."""
    tree = ast.parse(read(rel))
    out = {}
    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        for dec in node.decorator_list:
            if (isinstance(dec, ast.Call) and isinstance(dec.func, ast.Attribute)
                    and isinstance(dec.func.value, ast.Name)
                    and dec.func.value.id == "api_router" and dec.args
                    and isinstance(dec.args[0], ast.Constant)):
                out[(dec.func.attr, dec.args[0].value)] = node.name
    return out


def extract_functions(rel, names, extra_globals=None):
    """Exec selected top-level functions from a module without importing it."""
    tree = ast.parse(read(rel))
    wanted = [n for n in tree.body
              if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
              and n.name in names]
    assert {n.name for n in wanted} == set(names), \
        f"missing functions in {rel}: {set(names) - {n.name for n in wanted}}"
    # Strip decorators (route registration) — pure logic only.
    for n in wanted:
        n.decorator_list = []
    # Annotations like `-> Optional[dict]` are evaluated at def time.
    from typing import Optional, List, Literal
    ns = {"date": date, "datetime": datetime, "timedelta": timedelta,
          "timezone": timezone, "uuid": uuid, "re": re,
          "Optional": Optional, "List": List, "Literal": Literal}
    ns.update(extra_globals or {})
    exec(compile(ast.Module(body=wanted, type_ignores=[]), rel, "exec"), ns)
    return ns


class TestClinicPlusRoutes(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.routes = routes_in("routes/clinic_plus.py")

    def test_branch_routes(self):
        for key in [("get", "/branches"), ("post", "/branches"),
                    ("put", "/branches/{branch_id}"),
                    ("delete", "/branches/{branch_id}")]:
            self.assertIn(key, self.routes)

    def test_followup_routes(self):
        for key in [("post", "/followups"), ("get", "/followups"),
                    ("get", "/followups/due"), ("put", "/followups/{followup_id}"),
                    ("post", "/followups/{followup_id}/done"),
                    ("post", "/followups/{followup_id}/no-show"),
                    ("post", "/followups/{followup_id}/whatsapp"),
                    ("delete", "/followups/{followup_id}")]:
            self.assertIn(key, self.routes)

    def test_due_route_registered_before_id_route(self):
        src = read("routes/clinic_plus.py")
        self.assertLess(src.index('"/followups/due"'),
                        src.index('"/followups/{followup_id}"'))
        self.assertLess(src.index('"/treatment-plans/dues-ageing"'),
                        src.index('"/treatment-plans/{plan_id}"'))

    def test_treatment_plan_routes(self):
        for key in [("post", "/treatment-plans"), ("get", "/treatment-plans"),
                    ("get", "/treatment-plans/dues-ageing"),
                    ("get", "/treatment-plans/{plan_id}"),
                    ("put", "/treatment-plans/{plan_id}"),
                    ("post", "/treatment-plans/{plan_id}/sessions"),
                    ("post", "/treatment-plans/{plan_id}/payments"),
                    ("delete", "/treatment-plans/{plan_id}")]:
            self.assertIn(key, self.routes)

    def test_typeahead_templates_context_profile_routes(self):
        for key in [("get", "/patients/search"), ("get", "/patients/typeahead"),
                    ("get", "/emr/templates"), ("get", "/emr/templates/{specialty}"),
                    ("put", "/doctor/profile"),
                    ("put", "/patients/{patient_id}/problem-list"),
                    ("get", "/patients/{patient_id}/doctor-context"),
                    ("get", "/doctor/context/{patient_id}")]:
            self.assertIn(key, self.routes)

    def test_server_registers_clinic_plus_before_patients(self):
        src = read("server.py")
        self.assertIn("clinic_plus", src)
        # /patients/search must not be captured by /patients/{patient_id}
        imports = src[src.index("from routes import ("):]
        self.assertLess(imports.index("clinic_plus,"), imports.index("patients,"))

    def test_server_indexes(self):
        src = read("server.py")
        for coll in ("db.branches", "db.followups", "db.treatment_plans"):
            self.assertIn(coll, src)

    def test_branch_gating_uses_plan_feature(self):
        src = read("routes/clinic_plus.py")
        self.assertIn('require_plan_feature(clinic_id, "branches")', src)
        core = read("core.py")
        self.assertIn('"branches": False', core)   # basic
        self.assertGreaterEqual(core.count('"branches": True'), 2)  # pro+hospital

    def test_whatsapp_recall_reuses_send_text(self):
        src = read("routes/clinic_plus.py")
        self.assertIn("from routes.whatsapp import send_text", src)
        self.assertIn('msg_type="followup_recall"', src)


class TestCoreModels(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.core = read("core.py")

    def test_emr_fields_on_visit_and_prescription(self):
        for field in ("vitals", "history", "examination", "icd10_code",
                      "investigations", "advice", "follow_up_date",
                      "attachments", "branch_id"):
            self.assertGreaterEqual(self.core.count(field), 2, field)

    def test_problem_list_and_doctor_fields(self):
        for field in ("problem_list", "reg_no", "specialty", "qualifications",
                      "signature", "doctor_reg_no", "doctor_specialty"):
            self.assertIn(field, self.core)

    def test_rbac_helpers(self):
        self.assertIn("require_clinical_write", self.core)
        self.assertIn("require_front_desk", self.core)
        self.assertIn("def require_roles", self.core)


class TestRbacWiring(unittest.TestCase):
    def test_receptionist_cannot_create_rx_or_visit(self):
        self.assertIn("Depends(require_clinical_write)",
                      read("routes/prescriptions.py"))
        self.assertIn("Depends(require_clinical_write)",
                      read("routes/patients.py"))

    def test_receptionist_cannot_delete_appointment(self):
        src = read("routes/appointments.py")
        start = src.index("async def delete_appointment")
        delete_fn = src[start:start + 200]
        self.assertIn("require_admin_or_doctor", delete_fn)

    def test_front_desk_on_booking_and_checkin(self):
        self.assertGreaterEqual(
            read("routes/appointments.py").count("Depends(require_front_desk)"), 4)
        self.assertGreaterEqual(
            read("routes/queue.py").count("Depends(require_front_desk)"), 3)

    def test_branch_id_stored_on_clinical_and_billing_docs(self):
        for rel in ("routes/appointments.py", "routes/queue.py",
                    "routes/billing.py", "routes/prescriptions.py",
                    "routes/patients.py"):
            self.assertIn("resolve_branch_id", read(rel), rel)
            self.assertIn('"branch_id"', read(rel), rel)

    def test_branch_filter_params(self):
        for rel in ("routes/appointments.py", "routes/queue.py",
                    "routes/billing.py"):
            self.assertIn("branch_filter_query", read(rel), rel)

    def test_followup_hook_on_visit_and_rx(self):
        for rel in ("routes/prescriptions.py", "routes/patients.py"):
            self.assertIn("maybe_create_followup", read(rel), rel)


class TestPlanLogic(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ns = extract_functions(
            "routes/clinic_plus.py",
            ["_money", "_parse_date", "_today", "_plan_recompute",
             "_instalment_docs", "_followup_bucket", "normalize_vitals"])

    def test_instalment_fifo_allocation_and_overdue(self):
        today = self.ns["_today"]()
        plan = {
            "estimate_total": 30000, "discount": 0, "sessions_total": 6,
            "sessions": [{}], "status": "active",
            "instalments": [
                {"instalment_id": "a", "label": "Advance", "amount": 10000,
                 "due_date": (today - timedelta(days=40)).isoformat()},
                {"instalment_id": "b", "label": "Mid", "amount": 10000,
                 "due_date": (today - timedelta(days=5)).isoformat()},
                {"instalment_id": "c", "label": "Final", "amount": 10000,
                 "due_date": (today + timedelta(days=25)).isoformat()},
            ],
            "payments": [{"amount": 15000, "is_advance": True}],
        }
        out = self.ns["_plan_recompute"](plan)
        self.assertEqual(out["total_amount"], 30000)
        self.assertEqual(out["paid_total"], 15000)
        self.assertEqual(out["advance_amount"], 15000)
        self.assertEqual(out["balance"], 15000)
        self.assertEqual(out["sessions_done"], 1)
        statuses = {i["instalment_id"]: i["status"] for i in out["instalments"]}
        self.assertEqual(statuses, {"a": "paid", "b": "overdue", "c": "pending"})
        self.assertEqual(out["status"], "active")

    def test_plan_auto_completes_when_paid_and_sessions_done(self):
        plan = {"estimate_total": 5000, "discount": 500, "sessions_total": 2,
                "sessions": [{}, {}], "status": "active", "instalments": [],
                "payments": [{"amount": 4500, "is_advance": False}]}
        out = self.ns["_plan_recompute"](plan)
        self.assertEqual(out["balance"], 0)
        self.assertEqual(out["status"], "completed")

    def test_cancelled_plan_stays_cancelled(self):
        plan = {"estimate_total": 100, "discount": 0, "sessions_total": 0,
                "sessions": [], "status": "cancelled", "instalments": [],
                "payments": [{"amount": 100}]}
        self.assertEqual(self.ns["_plan_recompute"](plan)["status"], "cancelled")

    def test_followup_buckets(self):
        today = date(2026, 12, 21)
        bucket = self.ns["_followup_bucket"]
        self.assertEqual(bucket({"due_date": "2026-12-20"}, today), "overdue")
        self.assertEqual(bucket({"due_date": "2026-12-21"}, today), "due_today")
        self.assertEqual(bucket({"due_date": "2026-12-28"}, today), "upcoming")

    def test_vitals_bmi_derived_and_empties_dropped(self):
        out = self.ns["normalize_vitals"](
            {"weight_kg": 70, "height_cm": 175, "pulse": None, "spo2": 98})
        self.assertEqual(out["bmi"], 22.9)
        self.assertNotIn("pulse", out)
        self.assertIsNone(self.ns["normalize_vitals"](None))


class TestSpecialtyTemplates(unittest.TestCase):
    def test_all_specialties_present_with_icd10(self):
        src = read("routes/clinic_plus.py")
        tree = ast.parse(src)
        templates = None
        for node in tree.body:
            if isinstance(node, ast.Assign) and node.targets[0].id == "SPECIALTY_TEMPLATES":
                templates = ast.literal_eval(node.value)
        self.assertIsNotNone(templates)
        for key in ("dental", "derma", "physio", "gynae", "paeds", "general"):
            self.assertIn(key, templates)
            tpl = templates[key]
            for field in ("complaints", "history_prompts", "examination",
                          "diagnoses", "investigations", "advice",
                          "follow_up_days"):
                self.assertIn(field, tpl, f"{key}.{field}")
            for dx in tpl["diagnoses"]:
                self.assertRegex(dx["icd10"], r"^[A-Z]\d{2}")


if __name__ == "__main__":
    unittest.main()
