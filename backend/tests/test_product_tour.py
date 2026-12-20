"""Static guards for product tour + onboarding checklist fixes."""
import pathlib

ROOT = pathlib.Path(__file__).resolve().parents[2]


def read(p):
    return (ROOT / p).read_text()


def test_tour_component_steps():
    s = read("frontend/src/components/ProductTour.jsx")
    for title in ["Add a patient", "Book an appointment", "Run today's queue",
                  "Bill in minutes", "WhatsApp reminders",
                  "Add a ward", "Add beds", "Admit a patient",
                  "Deposit & IPD bill", "Discharge"]:
        assert title in s
    assert "Skip tour" in s and "tour-finish" in s and "ArrowRight" in s


def test_first_login_and_replay():
    s = read("frontend/src/components/AppLayout.jsx")
    assert "user.tour_seen === false" in s
    assert "hedesk:start-tour" in s and "help-replay-tour" in s
    assert 'api.post("/auth/tour-seen")' in s
    assert "title=" in s  # tooltips on icon buttons


def test_tour_seen_backend():
    s = read("backend/routes/auth.py")
    assert s.count('"tour_seen": False') >= 2  # email + google signup
    assert '"/auth/tour-seen"' in s
    assert 'user.get("tour_seen", True)' in s  # existing users not nagged


def test_checklist_real_detection():
    s = read("backend/routes/admin.py")
    for key in ['"patient"', '"appointment"', '"bill"', '"timings"', '"booking_link"']:
        assert key in s
    assert "doctor_schedules" in s and "booking_link_shared_at" in s
    d = read("frontend/src/pages/Dashboard.jsx")
    assert "data.onboarding" in d and "done: false" not in d.split("onboarding-checklist")[0].split("const steps")[-1]
    h = read("frontend/src/pages/hospital/Hospital.jsx")
    assert "hospital-onboarding-checklist" in h and 'data-tour="tour-ward"' in h
