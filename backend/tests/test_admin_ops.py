"""Static guards: impersonation, broadcasts, health alerts."""
import pathlib
ROOT = pathlib.Path(__file__).resolve().parents[2]
def read(p): return (ROOT / p).read_text()

def test_impersonation_secure_time_limited_audit():
    ops = read("backend/routes/platform_ops.py")
    assert '"/clinics/{clinic_id}/impersonate"' in ops
    assert "Depends(get_platform_admin)" in ops
    assert "le=30" in ops and 'mode: Literal["read_only", "full"] = "read_only"' in ops
    assert "clinic.impersonate.start" in ops and "impersonation_sessions" in ops
    assert "Cannot impersonate a super admin" in ops
    core = read("backend/core.py")
    # JWT alone is not enough: live revocable server session + read-only block
    assert 'payload.get("type") == "impersonation"' in core
    assert "impersonation_sessions.find_one" in core
    assert "Read-only impersonation session" in core
    for blocked in ("password", "checkout", "razorpay"):
        assert blocked in core.split('payload.get("type") == "impersonation"')[1]
    auth = read("backend/routes/auth.py")
    assert "/auth/impersonation/end" in auth and "clinic.impersonate.end" in auth
    ui = read("frontend/src/components/AppLayout.jsx")
    assert "Support session" in ui and "End session" in ui
    admin_ui = read("frontend/src/pages/PlatformAdmin.jsx")
    assert "Login as clinic" in admin_ui

def test_broadcast_draft_confirm_optout_no_spam():
    ops = read("backend/routes/platform_ops.py")
    for s in ['"/broadcasts/preview"', '"/broadcasts"', '"/broadcasts/{broadcast_id}/confirm"',
              '"/broadcasts/{broadcast_id}/send"', '"/broadcasts/{broadcast_id}/cancel"',
              '"status": "draft"', "confirm=true", "MAX_BROADCAST_RECIPIENTS = 500",
              "BROADCAST_COOLDOWN_HOURS", "broadcast_optouts", "broadcast_optout",
              "find_one_and_update", "opted_out_or_suspended_at_send"]:
        assert s in ops, s
    for seg in ("trial_expiring", "paid", "hospitals"):
        assert seg in ops
    # drafts never send
    assert "Confirm the draft first; drafts never send." in ops
    ui = read("frontend/src/pages/PlatformAdmin.jsx")
    for s in ["Preview recipients", "Save draft", "Confirm & queue", "Send batch 25"]:
        assert s in ui, s

def test_health_alerts():
    ops = read("backend/routes/platform_ops.py")
    for s in ['"/health-alerts"', "no_login", "no_patient", "payment_failed",
              "trial_ending", "health_alert_acks", "snooze_days",
              '"/health-alerts/digest"']:
        assert s in ops, s
    auth = read("backend/routes/auth.py")
    assert auth.count("last_login_at") >= 3  # signup, login, google
    ui = read("frontend/src/pages/PlatformAdmin.jsx")
    assert "Health alerts" in ui and "Snooze 7d" in ui

def test_registered_and_indexes():
    server = read("backend/server.py")
    assert "platform_ops" in server
    for coll in ("impersonation_sessions", "broadcasts", "broadcast_recipients",
                 "broadcast_optouts", "health_alert_acks"):
        assert f"db.{coll}.create_index" in server, coll
