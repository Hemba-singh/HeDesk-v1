"""Demo login reset + letterhead-not-working fixes (2026-12-21).

Seed tests exec seed_demo() against a fake DB (no Mongo, no real
passwords — env values here are test-only). Letterhead tests are static
plus PDF-fallback generation when reportlab is available.
"""
import asyncio
import io
import os
import re
import unittest
from pathlib import Path
from typing import Optional
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]


def read(rel):
    return (ROOT / rel).read_text()


class _Res:
    matched_count = 1
    modified_count = 1


class _Coll:
    def __init__(self, store):
        self.store = store  # list of dicts

    def _match(self, doc, q):
        for k, v in q.items():
            if isinstance(v, dict) and "$in" in v:
                if doc.get(k) not in v["$in"]:
                    return False
            elif doc.get(k) != v:
                return False
        return True

    async def find_one(self, q, proj=None):
        for d in self.store:
            if self._match(d, q):
                return dict(d)
        return None

    async def update_one(self, q, update, upsert=False):
        for d in self.store:
            if self._match(d, q):
                for k, v in update.get("$set", {}).items():
                    d[k] = v
                for k, v in update.get("$inc", {}).items():
                    d[k] = d.get(k, 0) + v
                return _Res()
        if upsert:
            d = dict(update.get("$setOnInsert", {}))
            d.update(update.get("$set", {}))
            for k, v in update.get("$inc", {}).items():
                d[k] = d.get(k, 0) + v
            self.store.append(d)
        return _Res()

    def find(self, q, proj=None):
        rows = [dict(d) for d in self.store if self._match(d, q)]
        coll = self

        class _Cursor:
            def limit(self, n):
                self.n = n
                return self

            async def to_list(self, n):
                return rows[:n]

        return _Cursor()

    async def insert_one(self, doc):
        self.store.append(dict(doc))
        return _Res()

    async def delete_many(self, q):
        self.store[:] = [d for d in self.store if not self._match(d, q)]
        return _Res()


class _DB:
    def __init__(self):
        self.users, self.clinics, self.patients = [], [], []
        self.auth_attempts, self.appointments = [], []
        for name in ("users", "clinics", "patients", "auth_attempts", "appointments"):
            setattr(self, name, _Coll(getattr(self, name)))


def _seed_fn(db):
    src = read("backend/routes/seed.py")
    src = src[src.index("async def _seed_today_demo_appointments"):
              src.index("# ----------------------- File Upload")]
    import datetime as _dt
    import logging
    import uuid

    async def fake_hash(pw):
        return "hash:" + pw[::-1]

    g = {"db": db, "os": os, "uuid": uuid, "logger": logging.getLogger("t"),
         "datetime": _dt.datetime, "timezone": _dt.timezone,
         "timedelta": _dt.timedelta, "hash_password_async": fake_hash}
    exec(src, g)
    return g["seed_demo"]


ENV = {"SEED_DEMO_DATA": "1", "SEED_DEMO_PASSWORD": "test-only-strong-pw",
       "SEED_DEMO_VERSION": "2026-12-21"}


class DemoSeed(unittest.TestCase):
    def run_seed(self, db, env):
        with patch.dict(os.environ, env, clear=False):
            for k in ("SEED_DEMO_DATA", "SEED_DEMO_PASSWORD", "SEED_DEMO_VERSION"):
                if k not in env:
                    os.environ.pop(k, None)
            asyncio.run(_seed_fn(db)())

    def test_env_off_no_writes(self):
        db = _DB()
        self.run_seed(db, {})
        self.assertEqual(db.users.store, [])
        self.assertEqual(db.clinics.store, [])

    def test_short_password_noop(self):
        db = _DB()
        self.run_seed(db, {**ENV, "SEED_DEMO_PASSWORD": "short"})
        self.assertEqual(db.users.store, [])

    def test_creates_and_resets_then_idempotent(self):
        db = _DB()
        # Stale demo account with old hash, expired/suspended clinic.
        db.users.store.append({"user_id": "user_demo_doctor",
                               "email": "doctor@demo.com", "clinic_id": "clinic_demo",
                               "password_hash": "hash:old", "token_version": 3})
        db.clinics.store.append({"clinic_id": "clinic_demo",
                                 "owner_id": "user_demo_doctor",
                                 "suspended": True, "plan": "trial"})
        db.auth_attempts.store.append({"scope": "login_failed",
                                       "email": "doctor@demo.com"})
        self.run_seed(db, ENV)
        doc = next(u for u in db.users.store if u["email"] == "doctor@demo.com")
        self.assertEqual(doc["password_hash"], "hash:" + ENV["SEED_DEMO_PASSWORD"][::-1])
        self.assertEqual(doc["token_version"], 4)
        self.assertEqual(doc["account_type"], "clinic")
        self.assertTrue(doc["email_verified"])
        clinic = db.clinics.store[0]
        self.assertFalse(clinic["suspended"])
        self.assertEqual(clinic["plan"], "pro")
        self.assertEqual(clinic["account_type"], "clinic")
        self.assertEqual(db.auth_attempts.store, [])
        self.assertEqual(len(db.patients.store), 5)
        # Same version: no password reset, no duplicate patients.
        doc["password_hash"] = "hash:changed-by-user"
        self.run_seed(db, ENV)
        self.assertEqual(doc["password_hash"], "hash:changed-by-user")
        self.assertEqual(len(db.patients.store), 5)
        # New version rotates again.
        self.run_seed(db, {**ENV, "SEED_DEMO_VERSION": "2026-12-22"})
        self.assertNotEqual(doc["password_hash"], "hash:changed-by-user")

    def test_identity_mismatch_aborts(self):
        db = _DB()
        db.users.store.append({"user_id": "user_real", "email": "doctor@demo.com",
                               "clinic_id": "clinic_real", "password_hash": "hash:x"})
        self.run_seed(db, ENV)
        self.assertEqual(db.users.store[0]["password_hash"], "hash:x")
        self.assertEqual(db.clinics.store, [])

    def test_wired_at_startup_no_route_no_superadmin(self):
        server = read("backend/server.py")
        self.assertIn("await seed.seed_demo()", server)
        self.assertNotIn('"/api/seed"', server)
        seed = read("backend/routes/seed.py")
        self.assertNotIn("SEED_SUPER_ADMIN_PASSWORD", seed)
        self.assertNotIn("superadmin@hedesk.com", seed)


class LetterheadFix(unittest.TestCase):
    def test_upload_reenables_and_checks_clinic(self):
        t = read("backend/routes/clinic.py")
        self.assertIn('updates["letterhead_enabled"] = True', t)
        self.assertIn("res.matched_count", t)
        self.assertIn('"default_template_types"', t)

    def test_settings_save_button_and_fallback(self):
        t = read("frontend/src/pages/Settings.jsx")
        self.assertIn("saveLetterhead", t)
        self.assertIn("letterhead-save-btn", t)
        self.assertNotIn("letterhead-template-warning", t)
        self.assertNotIn("delete rest.letterhead_enabled", t)
        self.assertIn('window.open("", "_blank")', t)

    def test_pdf_plain_fallback_and_webp_no_logo(self):
        t = read("backend/routes/billing.py")
        self.assertIn("WebP conversion failed", t)
        self.assertIn("No uploaded letterhead = plain document details", t)
        self.assertNotIn('clinic.get("logo_file_id")', t)
        rx = read("backend/routes/prescriptions.py")
        self.assertNotIn('"letterhead_header_text"', rx)

    def test_undecodable_header_falls_back_to_plain(self):
        try:
            import reportlab  # noqa: F401
        except ImportError:
            self.skipTest("reportlab not installed")
        src = read("backend/routes/billing.py")
        src = src[src.index("def _letterhead_enabled"):
                  src.index('@api_router.get("/clinic/letterhead/preview")')]
        g = {"re": re, "io": io, "Optional": Optional}
        exec(src, g)
        clinic = {"name": "Test Clinic", "letterhead_enabled": True}
        inv = {"invoice_id": "inv_1", "amount": 100, "status": "paid",
               "items": [{"description": "Consult", "amount": 100}]}
        pdf = g["_generate_invoice_pdf_bytes"](
            inv, clinic, {"name": "P"}, None,
            {"header": b"not-an-image", "footer": b"junk"})
        self.assertTrue(pdf.startswith(b"%PDF"))


if __name__ == "__main__":
    unittest.main()
