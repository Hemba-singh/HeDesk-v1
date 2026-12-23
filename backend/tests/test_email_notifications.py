"""Static guards: Resend sender + trial/billing customer emails."""
import pathlib

ROOT = pathlib.Path(__file__).resolve().parents[2]


def read(rel):
    return (ROOT / rel).read_text(encoding="utf-8")


def test_sender_is_root_domain_with_reply_to():
    s = read("backend/core.py")
    assert "'hello@hedesk.help'" in s
    assert "'support@hedesk.help'" in s
    assert "onboarding@resend.dev" not in s
    assert '"reply_to"' in s and "def _sender_address" in s
    assert "async def send_email" in s


def test_no_test_sender_anywhere_user_facing():
    for rel in ("backend/routes/auth.py", "backend/routes/public_api.py",
                "frontend/src/pages/ForgotPassword.jsx"):
        assert "onboarding@resend.dev" not in read(rel), rel
    assert "hello@hedesk.help" in read("frontend/src/pages/ForgotPassword.jsx")


def test_notifications_idempotent_and_scheduled():
    s = read("backend/routes/notifications.py")
    assert "email_notifications" in s and "DuplicateKeyError" in s
    assert "TRIAL_EMAIL_DAYS = (4, 1, 0)" in s
    assert "RENEWAL_EMAIL_DAYS = (7, 1, 0)" in s
    for kind in ("welcome", "trial_reminder", "trial_expired",
                 "renewal_reminder", "plan_expired", "payment_success",
                 "payment_failed", "refund"):
        assert kind in s, kind
    server = read("backend/server.py")
    assert "send_trial_billing_email_pass" in server
    assert 'create_index("notification_key", unique=True)' in server


def test_hooks_wired():
    assert "send_welcome_email" in read("backend/routes/auth.py")
    assert "send_payment_success_email" in read("backend/routes/billing.py")
    refunds = read("backend/routes/platform_refunds.py")
    assert "send_payment_failed_email" in refunds
    assert refunds.count("send_refund_email") >= 3
