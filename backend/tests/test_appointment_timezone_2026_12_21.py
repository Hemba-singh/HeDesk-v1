"""Appointment timezone canonicalisation tests (2026-12-21).

Bug: staff dashboard sends UTC ISO (Date.toISOString) and the staff booking
path stored it raw ("2026-12-22T04:30:00.000Z" for a 10:00 IST slot), while
microsite/public bookings stored naive IST wall time
("2026-12-22T10:00:00"). Exact/prefix/[11:16]-slice slot checks therefore
never matched across surfaces -> the same slot looked free on the other
surface and double-booked.

Canonical stored form is naive IST wall time; comparisons parse both sides
so legacy UTC-stored rows still block their slot (no migration needed).
"""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))

from appointment_time import (  # noqa: E402
    booked_slots,
    canonical_appointment_datetime,
    conflict_candidate_query,
    find_appointment_conflict,
    normalize_stored_date_time,
    parse_appointment_datetime,
)


def apt(date_time, duration=30, **extra):
    doc = {
        "appointment_id": extra.pop("appointment_id", "apt_x"),
        "date_time": date_time,
        "duration_minutes": duration,
        "status": "scheduled",
        "type": "scheduled",
    }
    doc.update(extra)
    return doc


class Canonicalisation(unittest.TestCase):
    def test_staff_utc_iso_becomes_ist_wall_time(self):
        # Staff picks 10:00 IST in the dashboard -> toISOString() in UTC.
        self.assertEqual(
            canonical_appointment_datetime("2026-12-22T04:30:00.000Z"),
            "2026-12-22T10:00:00",
        )

    def test_public_naive_ist_unchanged(self):
        self.assertEqual(
            canonical_appointment_datetime("2026-12-22T10:00:00"),
            "2026-12-22T10:00:00",
        )

    def test_offset_spellings_agree(self):
        self.assertEqual(
            canonical_appointment_datetime("2026-12-22T10:00:00+05:30"),
            canonical_appointment_datetime("2026-12-22T04:30:00+00:00"),
        )

    def test_invalid_and_subminute_rejected(self):
        with self.assertRaises(ValueError):
            canonical_appointment_datetime("not-a-date")
        with self.assertRaises(ValueError):
            canonical_appointment_datetime("2026-12-22T10:00:30")


class CrossSurfaceConflicts(unittest.TestCase):
    def test_a_staff_booked_slot_blocks_public(self):
        # New staff booking: stored canonical after the fix.
        staff = apt(canonical_appointment_datetime("2026-12-22T04:30:00.000Z"))
        public_start = canonical_appointment_datetime("2026-12-22T10:00:00")
        self.assertIsNotNone(find_appointment_conflict([staff], public_start, 30))
        # Legacy staff booking stored raw UTC before the fix must also block.
        legacy_staff = apt("2026-12-22T04:30:00.000Z")
        self.assertIsNotNone(find_appointment_conflict([legacy_staff], public_start, 30))
        # ...and the public slot grid must show 10:00 as booked, not 04:30.
        booked = booked_slots([legacy_staff], "2026-12-22",
                              ["09:30", "10:00", "10:30"], 30)
        self.assertEqual(set(booked), {"10:00"})

    def test_b_public_booked_slot_blocks_staff(self):
        public = apt("2026-12-22T10:00:00")  # microsite/public stored form
        staff_start = canonical_appointment_datetime("2026-12-22T04:30:00.000Z")
        self.assertIsNotNone(find_appointment_conflict([public], staff_start, 30))
        booked = booked_slots([public], "2026-12-22",
                              ["09:30", "10:00", "10:30"], 30)
        self.assertEqual(set(booked), {"10:00"})

    def test_c_adjacent_slots_still_bookable(self):
        existing = apt("2026-12-22T10:00:00", duration=30)
        # Immediately after and immediately before: no overlap.
        self.assertIsNone(find_appointment_conflict(
            [existing], "2026-12-22T10:30:00", 30))
        self.assertIsNone(find_appointment_conflict(
            [existing], "2026-12-22T09:30:00", 30))
        # Overlapping starts inside the booked interval do conflict.
        self.assertIsNotNone(find_appointment_conflict(
            [existing], "2026-12-22T10:15:00", 30))
        self.assertIsNotNone(find_appointment_conflict(
            [existing], "2026-12-22T09:45:00", 30))
        booked = booked_slots([existing], "2026-12-22",
                              ["09:30", "10:00", "10:30"], 30)
        self.assertEqual(set(booked), {"10:00"})

    def test_d_ist_date_boundary_not_shifted(self):
        # 00:30 IST on 22 Dec is 19:00 UTC on 21 Dec.
        canonical = canonical_appointment_datetime("2026-12-21T19:00:00.000Z")
        self.assertEqual(canonical, "2026-12-22T00:30:00")
        legacy = apt("2026-12-21T19:00:00.000Z")
        self.assertEqual(
            set(booked_slots([legacy], "2026-12-22", ["00:00", "00:30"], 30)),
            {"00:30"},
        )
        self.assertEqual(
            set(booked_slots([legacy], "2026-12-21", ["19:00", "23:30"], 30)),
            set(),
        )
        # Candidate window must fetch the legacy row (UTC date = day before).
        q = conflict_candidate_query("clinic_1", "doc_1", canonical)
        self.assertLessEqual(q["date_time"]["$gte"], "2026-12-21T19:00:00.000Z")
        self.assertGreaterEqual(q["date_time"]["$lte"], "2026-12-21T19:00:00.000Z")

    def test_walk_ins_and_self_do_not_block(self):
        walk_in = apt("2026-12-22T10:00:00", type="walk_in")
        self.assertIsNone(find_appointment_conflict(
            [walk_in], "2026-12-22T10:00:00", 30))
        own = apt("2026-12-22T10:00:00", appointment_id="apt_self")
        self.assertIsNone(find_appointment_conflict(
            [own], "2026-12-22T10:00:00", 30,
            exclude_appointment_id="apt_self"))

    def test_legacy_normalisation_for_display(self):
        self.assertEqual(normalize_stored_date_time("2026-12-22T04:30:00.000Z"),
                         "2026-12-22T10:00:00")
        self.assertEqual(normalize_stored_date_time("garbage"), "garbage")
        self.assertIsNone(parse_appointment_datetime("garbage"))


class Wiring(unittest.TestCase):
    """Every booking/slot surface must use the shared canonical helpers."""

    def read(self, rel):
        return (ROOT / rel).read_text()

    def test_staff_create_and_reschedule_canonicalise(self):
        t = self.read("backend/routes/appointments.py")
        self.assertEqual(t.count("canonical_appointment_datetime(payload.date_time)"), 2)
        self.assertNotIn('"date_time": payload.date_time', t)
        self.assertIn("find_appointment_conflict(candidates, canonical_dt", t)
        self.assertIn("booked_slots(appts, date, candidates, slot_dur)", t)

    def test_public_and_microsite_use_shared_conflict_check(self):
        for rel in ("backend/routes/microsite.py", "backend/routes/public_api.py"):
            t = self.read(rel)
            self.assertIn("canonical_appointment_datetime(raw)", t, rel)
            self.assertIn("find_appointment_conflict(candidates, canonical_dt", t, rel)
            self.assertIn("booked_slots(appts, date, candidates, slot_dur)", t, rel)
            self.assertNotIn('a["date_time"][11:16]', t, rel)

    def test_walk_in_and_seed_store_canonical_ist(self):
        for rel in ("backend/routes/appointments.py", "backend/routes/queue.py"):
            self.assertIn("now_ist_naive().strftime", self.read(rel), rel)
        self.assertNotIn('"date_time": now_iso', self.read("backend/routes/queue.py"))
        self.assertIn("timedelta(hours=5, minutes=30)).date()",
                      self.read("backend/routes/seed.py"))

    def test_core_reexports_helpers(self):
        t = self.read("backend/core.py")
        self.assertIn("from appointment_time import", t)


if __name__ == "__main__":
    unittest.main()
