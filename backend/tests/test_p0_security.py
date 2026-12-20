"""Static P0 guards (2026-12-20): security, trial reminders, Razorpay webhook.

These read source files only — no DB, no server, no secrets — so they can
run anywhere:  python -m pytest backend/tests/test_p0_security.py
"""
import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parents[2]


def read(rel):
    return (ROOT / rel).read_text(encoding="utf-8")


def test_cors_not_wildcard_with_credentials():
    s = read("backend/server.py")
    assert 'allow_origin_regex=".*"' not in s
    assert "hedesk" in s and "CORS_ALLOWED_ORIGINS" in s


def test_trial_reminders_keyed_by_days_left_and_correct_domain():
    s = read("backend/server.py")
    assert "_TRIAL_REMINDER_DAYS = (4, 1, 0)" in s
    assert "hedesk.in/upgrade" not in s
    assert "https://hedesk.help/billing/upgrade" in s


def test_seed_gated_and_no_known_passwords():
    s = read("backend/routes/seed.py")
    assert "SEED_DEMO_DATA" in s
    assert "demo123" not in s and "admin123" not in s
    login = read("frontend/src/pages/Login.jsx")
    assert "demo123" not in login and "doctor@demo.com" not in login


def test_posthog_recording_disabled_and_masked():
    s = read("frontend/public/index.html")
    assert "disable_session_recording: true" in s
    assert "maskAllInputs: true" in s
    assert "autocapture: false" in s


def test_auth_rate_limit_and_hashed_reset_token():
    s = read("backend/routes/auth.py")
    assert "login_failed" in s and "429" in s
    assert "token_hash" in s
    assert "APP_BASE_URL" in s
    # reset link must never be logged
    assert not re.search(r"logger\.\w+\([^)]*reset_link", s)


def test_razorpay_webhook_fails_closed_and_activates():
    s = read("backend/routes/platform_refunds.py")
    assert "RAZORPAY_WEBHOOK_SECRET not set" in s
    assert "payment.captured" in s and "order.paid" in s
    assert "claim_and_activate_razorpay" in s
    b = read("backend/routes/billing.py")
    assert "find_one_and_update" in b  # atomic claim, no double activation
    assert "_add_calendar_months" in b  # annual is 12 months, not 360 days
    assert '"plan": 1, "plan_expires_at": 1' in b  # renewal stacking fix
