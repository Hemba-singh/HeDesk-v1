"""Customer email notifications: trial + billing (Resend).

Sender is HeDesk <hello@hedesk.help> with reply-to support@hedesk.help
(core.send_email). Every automatic email claims a unique marker in
email_notifications BEFORE sending, so restarts, multiple workers and
verify/webhook races cannot duplicate it. A failed send releases the
marker so the next daily pass can retry.
"""
from core import *  # noqa: F403
from datetime import datetime, timezone, timedelta
import html as _html
import math
from pymongo.errors import DuplicateKeyError

TRIAL_EMAIL_DAYS = (4, 1, 0)
RENEWAL_EMAIL_DAYS = (7, 1, 0)
EXPIRED_EMAIL_WINDOW_DAYS = 7


def _parse_dt(value):
    if not value:
        return None
    if isinstance(value, datetime):
        dt = value
    else:
        try:
            dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        except ValueError:
            return None
    return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt


def days_left(expiry, now=None):
    """Ceil whole days until expiry; 0 on expiry day, negative after."""
    dt = _parse_dt(expiry)
    if not dt:
        return None
    now = now or datetime.now(timezone.utc)
    seconds = (dt - now).total_seconds()
    if seconds > 0:
        return math.ceil(seconds / 86400)
    if seconds > -86400:
        return 0
    return -math.ceil(abs(seconds) / 86400)


def _fmt_date(value):
    dt = _parse_dt(value)
    return dt.strftime("%d %b %Y") if dt else ""


def _fmt_amount(amount):
    try:
        return f"₹{float(amount):,.2f}"
    except (TypeError, ValueError):
        return ""


def _org_label(clinic):
    return "hospital" if (clinic or {}).get("account_type") == "hospital" else "clinic"


def _plan_label(clinic, plan_id=None):
    if plan_id and plan_id in PLANS:
        return PLANS[plan_id]["name"]
    plan = (clinic or {}).get("plan") or ""
    return {"basic": "Basic", "pro": "Pro", "hospital": "Hospital",
            "trial": "Free trial"}.get(plan, plan.title() or "HeDesk")


async def _recipient(clinic):
    owner_id = (clinic or {}).get("owner_id")
    if owner_id:
        user = await db.users.find_one({"user_id": owner_id}, {"_id": 0, "email": 1, "name": 1})
        if user and user.get("email"):
            return user
    return await db.users.find_one(
        {"clinic_id": clinic.get("clinic_id"), "role": {"$in": ["admin", "doctor"]}},
        {"_id": 0, "email": 1, "name": 1}, sort=[("created_at", 1)])


def _render(clinic, recipient, heading, lines, cta_label, cta_url):
    name = _html.escape(str((recipient or {}).get("name") or "there"))
    org = _html.escape(str((clinic or {}).get("name") or "your clinic"))
    body = "".join(
        f'<p style="color:#475569;">{_html.escape(str(line))}</p>' for line in lines if line)
    text_lines = [f"Hi {(recipient or {}).get('name') or 'there'},", ""] + list(lines) + [
        "", f"{cta_label}: {cta_url}", "", "— HeDesk (support@hedesk.help)"]
    html = f"""<div style="font-family:Arial,sans-serif;max-width:560px;margin:0 auto;">
      <h2 style="color:#0F172A;">{_html.escape(heading)}</h2>
      <p style="color:#475569;">Hi {name},</p>{body}
      <p style="margin:32px 0;"><a href="{cta_url}" style="background:#2563EB;color:white;padding:12px 24px;text-decoration:none;border-radius:8px;font-weight:600;">{_html.escape(cta_label)}</a></p>
      <hr style="border:0;border-top:1px solid #E2E8F0;margin:32px 0;"/>
      <p style="color:#94A3B8;font-size:12px;">HeDesk · {org} · Reply to this email for support.</p></div>"""
    return html, "\n".join(text_lines)


async def send_customer_email(clinic_id, kind, dedupe_key, subject,
                              heading, lines, cta_label="Open HeDesk",
                              cta_path="/billing/upgrade"):
    """Idempotent customer email. Never raises into payment/signup flows."""
    try:
        clinic = await db.clinics.find_one({"clinic_id": clinic_id}, {"_id": 0})
        if not clinic:
            return False
        recipient = await _recipient(clinic)
        if not recipient or not recipient.get("email"):
            logger.warning("Email %s skipped for %s: no owner email", kind, clinic_id)
            return False
        key = f"{kind}:{clinic_id}:{dedupe_key}"
        try:
            await db.email_notifications.insert_one({
                "notification_key": key, "kind": kind, "clinic_id": clinic_id,
                "to_email": recipient["email"], "subject": subject,
                "status": "sending",
                "created_at": datetime.now(timezone.utc).isoformat(),
            })
        except DuplicateKeyError:
            return False  # already sent / in flight
        url = f"{APP_BASE_URL}{cta_path}"
        html, text = _render(clinic, recipient, heading, lines, cta_label, url)
        result = await send_email(recipient["email"], subject, html=html, text=text)
        if not result:
            # Release marker: no Resend key / send failure must retry later,
            # not silently mark the customer as notified.
            await db.email_notifications.delete_one({"notification_key": key})
            return False
        await db.email_notifications.update_one(
            {"notification_key": key},
            {"$set": {"status": "sent",
                      "sent_at": datetime.now(timezone.utc).isoformat()}})
        logger.info("Email %s sent to clinic %s", kind, clinic_id)
        return True
    except Exception as e:
        logger.warning("Customer email %s failed for %s: %s", kind, clinic_id, e)
        return False


async def send_welcome_email(clinic_id):
    clinic = await db.clinics.find_one({"clinic_id": clinic_id}, {"_id": 0})
    if not clinic:
        return False
    label = _org_label(clinic)
    return await send_customer_email(
        clinic_id, "welcome", clinic.get("created_at") or "signup",
        "Welcome to HeDesk — your 14-day free trial has started",
        "Welcome to HeDesk",
        [f"Your {label} {clinic.get('name') or ''} is ready on HeDesk.",
         f"Your 14-day free trial runs until {_fmt_date(clinic.get('trial_expires_at'))}.",
         "Add patients, appointments and billing — and verify your email so trial and billing updates reach you."],
        cta_label="Open your dashboard", cta_path="/dashboard")


async def send_payment_success_email(clinic_id, plan_id, amount=None,
                                     payment_ref=None, expires_at=None):
    clinic = await db.clinics.find_one({"clinic_id": clinic_id}, {"_id": 0}) or {}
    plan = _plan_label(clinic, plan_id)
    lines = [f"Payment received for {clinic.get('name') or 'your clinic'}.",
             f"Plan: {plan}." + (f" Amount: {_fmt_amount(amount)}." if amount else "")]
    if expires_at or clinic.get("plan_expires_at"):
        lines.append(f"Your plan is active until {_fmt_date(expires_at or clinic.get('plan_expires_at'))}.")
    if payment_ref:
        lines.append(f"Payment reference: {payment_ref}.")
    return await send_customer_email(
        clinic_id, "payment_success", payment_ref or f"{plan_id}:{expires_at}",
        f"HeDesk payment received — {plan} plan active",
        "Payment received", lines,
        cta_label="View billing", cta_path="/billing/upgrade")


async def send_payment_failed_email(clinic_id, plan_id=None, amount=None,
                                    payment_ref=None, reason=None):
    clinic = await db.clinics.find_one({"clinic_id": clinic_id}, {"_id": 0}) or {}
    lines = [f"A HeDesk payment for {clinic.get('name') or 'your clinic'} did not go through.",
             "No amount was charged for this attempt. You can retry from Billing."]
    if amount:
        lines.append(f"Amount attempted: {_fmt_amount(amount)}.")
    if reason:
        lines.append(f"Reason: {str(reason)[:200]}")
    return await send_customer_email(
        clinic_id, "payment_failed", payment_ref or "failed",
        "HeDesk payment failed — please retry",
        "Payment failed", lines,
        cta_label="Retry payment", cta_path="/billing/upgrade")


async def send_refund_email(clinic_id, amount, refund_id):
    clinic = await db.clinics.find_one({"clinic_id": clinic_id}, {"_id": 0}) or {}
    return await send_customer_email(
        clinic_id, "refund", refund_id,
        "HeDesk refund processed",
        "Refund processed",
        [f"A refund of {_fmt_amount(amount)} for {clinic.get('name') or 'your clinic'} has been processed.",
         "It should reach your original payment method within your bank's usual timeline.",
         f"Refund reference: {refund_id}."],
        cta_label="View billing", cta_path="/billing/upgrade")


async def send_trial_billing_email_pass(now=None):
    """Daily pass: trial 4/1/0 + expired, paid renewal 7/1/0 + expired."""
    now = now or datetime.now(timezone.utc)
    sent = 0
    clinics = await db.clinics.find(
        {"plan": {"$in": ["trial", "basic", "pro", "hospital"]}}, {"_id": 0}
    ).to_list(2000)
    for clinic in clinics:
        clinic_id = clinic.get("clinic_id")
        if not clinic_id or clinic.get("suspended"):
            continue
        plan = clinic.get("plan")
        if plan == "trial":
            expiry = clinic.get("trial_expires_at")
            if not expiry and clinic.get("created_at"):
                created = _parse_dt(clinic["created_at"])
                expiry = (created + timedelta(days=TRIAL_DAYS)).isoformat() if created else None
            left = days_left(expiry, now)
            if left in TRIAL_EMAIL_DAYS:
                when = {4: "ends in 4 days", 1: "ends tomorrow", 0: "ends today"}[left]
                sent += await send_customer_email(
                    clinic_id, "trial_reminder", f"{expiry}:{left}",
                    f"Your HeDesk free trial {when}",
                    "Your free trial is ending",
                    [f"Your HeDesk free trial for {clinic.get('name') or 'your clinic'} {when} ({_fmt_date(expiry)}).",
                     "Your patients, appointments and invoices stay saved. Upgrade to keep adding records."],
                    cta_label="Upgrade now")
            elif left is not None and -EXPIRED_EMAIL_WINDOW_DAYS <= left < 0:
                sent += await send_customer_email(
                    clinic_id, "trial_expired", str(expiry),
                    "Your HeDesk free trial has ended",
                    "Your free trial has ended",
                    [f"Your HeDesk free trial for {clinic.get('name') or 'your clinic'} ended on {_fmt_date(expiry)}.",
                     "Your account is read-only and your data is safe. Upgrade to continue."],
                    cta_label="Upgrade now")
        else:
            expiry = clinic.get("plan_expires_at")
            left = days_left(expiry, now)
            label = _plan_label(clinic)
            if left in RENEWAL_EMAIL_DAYS:
                when = {7: "renews in 7 days", 1: "renews tomorrow", 0: "renews today"}[left]
                sent += await send_customer_email(
                    clinic_id, "renewal_reminder", f"{expiry}:{left}",
                    f"Your HeDesk {label} plan {when}",
                    "Plan renewal reminder",
                    [f"Your HeDesk {label} plan for {clinic.get('name') or 'your clinic'} {when} ({_fmt_date(expiry)}).",
                     "Renew from Billing to avoid read-only mode."],
                    cta_label="Renew now")
            elif left is not None and -EXPIRED_EMAIL_WINDOW_DAYS <= left < 0:
                sent += await send_customer_email(
                    clinic_id, "plan_expired", str(expiry),
                    f"Your HeDesk {label} plan has expired",
                    "Your plan has expired",
                    [f"Your HeDesk {label} plan for {clinic.get('name') or 'your clinic'} expired on {_fmt_date(expiry)}.",
                     "Your account is read-only and your data is safe. Renew to continue."],
                    cta_label="Renew now")
    return sent
