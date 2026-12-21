"""Static regression tests: clinic audit critical fixes 2026-12-21."""
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
def read(rel): return (ROOT / rel).read_text()

class CriticalFixes(unittest.TestCase):
    def test_webhook_fails_closed(self):
        t = read("backend/routes/fast2sms_whatsapp.py")
        self.assertIn("Webhook secret not configured", t)
        self.assertNotIn("not set: accept", t)
        self.assertIn("sender phone mismatch", t)
        self.assertIn('if apt.get("status") in ("completed", "cancelled"):', t)

    def test_queue_today_ist(self):
        t = read("backend/core.py")
        self.assertIn("datetime.now(IST)", t)

    def test_branch_filter_and(self):
        self.assertIn('"$and": [board_query', read("backend/routes/queue.py"))
        self.assertIn('"$and": [query', read("backend/routes/appointments.py"))

    def test_deleted_patients_filtered(self):
        t = read("backend/routes/patients.py")
        self.assertGreaterEqual(t.count('"is_deleted": {"$ne": True}'), 2)

    def test_whatsapp_links_and_dt(self):
        t = read("backend/routes/whatsapp.py")
        self.assertIn('share_path = f"/invoice/', t)
        self.assertNotIn("/api/invoices/public/", t)
        self.assertEqual(t.count("dt = _appt_dt_text(appt)"), 2)

    def test_upi_collects_balance(self):
        t = read("frontend/src/components/UpiQrDialog.jsx")
        self.assertIn("invoice?.balance_due", t)
        self.assertIn("amount: collectAmount", t)

    def test_landing_counters_final_first(self):
        self.assertIn("useState(to)", read("frontend/src/pages/Landing.jsx"))

    def test_wrong_patient_guards(self):
        self.assertIn("loadSeq", read("frontend/src/pages/PatientDetail.jsx"))
        self.assertIn("setContext(null); // never carry", read("frontend/src/components/PrescriptionDialog.jsx"))
        self.assertNotIn("context?.phone", read("frontend/src/components/queue/DoctorQueueView.jsx"))

if __name__ == "__main__":
    unittest.main()
