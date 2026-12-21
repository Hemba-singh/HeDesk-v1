"""Canonical appointment date_time handling (clinic timezone: Asia/Kolkata).

One stored representation for every appointment start, regardless of which
surface created it (staff dashboard, microsite, patient-app public API):

    naive IST wall time, "YYYY-MM-DDTHH:MM:SS"   e.g. "2026-12-22T10:00:00"

This is the representation the microsite/public booking paths and the slot
grids already used (schedule blocks are IST wall-clock HH:MM). The staff
dashboard sends UTC ISO strings (``Date.toISOString()``); those must be
converted to IST wall time before storage/comparison, otherwise a staff
booking for 10:00 IST is stored as "...T04:30:00.000Z" and every exact /
prefix / [11:16]-slice slot check on the public side sees 04:30 and reports
the 10:00 slot as free (double-booking), and vice versa.

Legacy rows already stored as UTC/offset ISO strings are handled at read
time: every comparison below parses the stored value first (aware values
are converted to IST, naive values are taken as IST wall time), so old
staff bookings still block their slot without a data migration. New writes
are always canonical, so the legacy forms age out naturally.

Pure stdlib module (no FastAPI/Mongo imports) so it is unit-testable
without the backend dependency stack.
"""
from datetime import datetime, timedelta, timezone

IST = timezone(timedelta(hours=5, minutes=30))
CANONICAL_FORMAT = "%Y-%m-%dT%H:%M:%S"
DEFAULT_DURATION_MINUTES = 30


def parse_appointment_datetime(raw):
    """Parse any accepted/stored appointment datetime to naive IST wall time.

    Aware values (``...Z``, ``...+05:30``, ...) are converted to IST; naive
    values are already IST wall time. Returns None for unparseable input.
    """
    if isinstance(raw, datetime):
        dt = raw
    elif isinstance(raw, str) and raw.strip():
        try:
            dt = datetime.fromisoformat(raw.strip().replace("Z", "+00:00"))
        except ValueError:
            return None
    else:
        return None
    if dt.tzinfo is not None:
        dt = dt.astimezone(IST).replace(tzinfo=None)
    return dt


def format_canonical(dt):
    """Format a naive IST datetime as the canonical stored string."""
    return dt.strftime(CANONICAL_FORMAT)


def canonical_appointment_datetime(raw):
    """Canonical stored string for a client-supplied booking datetime.

    Raises ValueError with a client-safe message on invalid input. Booking
    starts must be on a whole minute (same rule the public paths enforced).
    """
    dt = parse_appointment_datetime(raw)
    if dt is None:
        raise ValueError("date_time must be ISO format")
    if dt.second or dt.microsecond:
        raise ValueError("date_time must be on a whole minute")
    return format_canonical(dt)


def normalize_stored_date_time(raw):
    """Read-time normalisation: canonical string for a stored value, or the
    original value unchanged if it cannot be parsed (never invent a time)."""
    dt = parse_appointment_datetime(raw)
    return format_canonical(dt) if dt is not None else raw


def normalize_appointment_doc(doc):
    """Copy of an appointment doc with date_time in canonical form, so API
    consumers grouping/slicing by date see the IST wall-clock day even for
    legacy UTC-stored rows."""
    if isinstance(doc, dict) and doc.get("date_time"):
        doc = dict(doc)
        doc["date_time"] = normalize_stored_date_time(doc["date_time"])
    return doc


def now_ist_naive():
    return datetime.now(IST).replace(tzinfo=None)


def appointment_window_bounds(canonical_dt, days=2):
    """String range covering every stored spelling of instants near
    ``canonical_dt``.

    Legacy rows may carry the UTC (or another offset) calendar date, which
    differs from the IST date by at most one day; a +/-2 day lexicographic
    window on the ISO date prefix therefore captures canonical and legacy
    rows alike. Callers must still parse-and-compare in Python — the window
    is only a coarse DB pre-filter.
    """
    dt = parse_appointment_datetime(canonical_dt)
    if dt is None:
        raise ValueError("date_time must be ISO format")
    start = (dt - timedelta(days=days)).strftime("%Y-%m-%dT00:00:00")
    end = (dt + timedelta(days=days)).strftime("%Y-%m-%dT23:59:59.999999")
    return start, end


def conflict_candidate_query(clinic_id, doctor_id, canonical_dt):
    """Mongo query for scheduled appointments that could conflict with a
    booking at ``canonical_dt`` (canonical + legacy spellings).

    Walk-ins are excluded: they join the queue at arrival time and the slot
    grids already advertise slots as available regardless of walk-ins.
    """
    start, end = appointment_window_bounds(canonical_dt)
    return {
        "clinic_id": clinic_id,
        "doctor_id": doctor_id,
        "date_time": {"$gte": start, "$lte": end},
        "status": "scheduled",
        "type": {"$ne": "walk_in"},
    }


def _duration_minutes(doc, default=DEFAULT_DURATION_MINUTES):
    try:
        value = int(doc.get("duration_minutes") or default)
    except (TypeError, ValueError):
        return default
    return max(1, min(value, 12 * 60))


def _overlaps(start_a, duration_a, start_b, duration_b):
    """Half-open interval overlap: adjacent slots (end == start) are free."""
    return (
        start_a < start_b + timedelta(minutes=duration_b)
        and start_b < start_a + timedelta(minutes=duration_a)
    )


def find_appointment_conflict(candidates, start, duration_minutes=DEFAULT_DURATION_MINUTES,
                              exclude_appointment_id=None):
    """First candidate appointment overlapping [start, start+duration), or None.

    ``start`` may be any accepted spelling; candidate ``date_time`` values
    may be canonical or legacy UTC/offset strings — both sides are parsed
    to IST wall time before comparing.
    """
    new_start = parse_appointment_datetime(start)
    if new_start is None:
        raise ValueError("date_time must be ISO format")
    try:
        new_duration = max(1, min(int(duration_minutes or DEFAULT_DURATION_MINUTES), 12 * 60))
    except (TypeError, ValueError):
        new_duration = DEFAULT_DURATION_MINUTES
    for doc in candidates or []:
        if not isinstance(doc, dict):
            continue
        if exclude_appointment_id and doc.get("appointment_id") == exclude_appointment_id:
            continue
        if doc.get("type") == "walk_in":
            continue
        existing_start = parse_appointment_datetime(doc.get("date_time"))
        if existing_start is None:
            continue
        if _overlaps(new_start, new_duration, existing_start, _duration_minutes(doc)):
            return doc
    return None


def booked_slots(candidates, date_str, candidate_times, slot_duration_minutes):
    """Map candidate slot "HH:MM" on ``date_str`` (IST) -> blocking appointment.

    A slot is blocked when an existing appointment (canonical or legacy
    spelling) overlaps [slot, slot + slot_duration). Adjacent appointments
    do not block.
    """
    try:
        slot_duration = max(1, int(slot_duration_minutes or DEFAULT_DURATION_MINUTES))
    except (TypeError, ValueError):
        slot_duration = DEFAULT_DURATION_MINUTES
    parsed = []
    for doc in candidates or []:
        if not isinstance(doc, dict) or doc.get("type") == "walk_in":
            continue
        start = parse_appointment_datetime(doc.get("date_time"))
        if start is not None:
            parsed.append((start, _duration_minutes(doc), doc))
    booked = {}
    for hhmm in candidate_times or []:
        slot_start = parse_appointment_datetime(f"{date_str}T{hhmm}:00")
        if slot_start is None:
            continue
        for start, duration, doc in parsed:
            if _overlaps(slot_start, slot_duration, start, duration):
                booked[hhmm] = doc
                break
    return booked
