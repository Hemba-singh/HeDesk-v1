"""HeDesk backend entry point.

Thin bootstrap (~95 lines): mounts the shared `api_router` from `core.py`,
attaches CORS middleware, registers /api/health + root + /api/system/integrations,
and runs lifecycle hooks (Mongo indexes + slug backfill).

All API routes, models, helpers, and document generators live in:
- `core.py` (~497 lines: FastAPI app + Mongo client + Pydantic models + auth
  deps + slug/MSG91/schedule helpers + auto-export `__all__`)
- `routes/{auth,patients,prescriptions,appointments,billing,clinic,microsite,admin,seed}.py`
  Each route module does `from core import *` and registers its decorated
  handlers on the shared `api_router` instance.

Refactor history: server.py was 3360 lines pre-refactor. See `server_old.py`
(retained as rollback reference) and PRD.md for the migration log.
"""
from core import app, api_router, PLAN_UPGRADE_DETAIL, db, client, logger, datetime, timezone, timedelta, _ensure_clinic_slug, get_clinic_plan, get_current_user, get_clinic_entitlements, TRIAL_READ_ONLY_DETAIL, TRIAL_DAYS, MSG91_AUTH_KEY, MSG91_TEMPLATE_ID, RAZORPAY_KEY_ID, RAZORPAY_KEY_SECRET, STRIPE_API_KEY, RESEND_API_KEY, EMERGENT_LLM_KEY, PATIENT_APP_API_KEY, WASENDER_API_KEY, client_ip, APP_ENV, IS_PRODUCTION, TRUST_PROXY
from fastapi import HTTPException, Depends
from fastapi.responses import JSONResponse
from starlette.middleware.cors import CORSMiddleware
import asyncio
import shutil
import os

# Side-effect imports register decorated route handlers on api_router
from routes import (
    auth,           # /auth/* + /password reset
    clinic_plus,    # /branches, /followups, /treatment-plans, /patients/search,
                    # /emr/templates, doctor-context — MUST precede patients so
                    # /patients/search is not captured by /patients/{patient_id}
    patients,       # /patients/*, /visits/*, /patients/import/*
    prescriptions,  # /prescriptions/*
    appointments,   # /appointments/*, /schedules/*, /slots, /queue/*, /reports/*
    billing,        # /invoices/*, /subscription/*, /payments/*, PDF/DOCX exports
    clinic,         # /clinic/* (settings, status, slug, banner, logo), /team/*, /search
    admin,          # /admin/* + /dashboard/summary
    microsite,      # /public/clinic/{slug}/*
    seed,           # demo seed (startup-only) + /upload, /public/files/*
    public_api,     # /public/clinics, /public/doctors, /public/slots, /public/book-appointment, /public/auth/*
    templates,      # /templates/* — clinic-uploaded DOCX templates + render/preview
    services,       # /services/* — clinic services catalog + favorites/recents
    billing_v2,     # /services/suggest, /invoices/recent, /billing/draft — Phase 2+3
    queue,          # /queue/board, /queue/stream (SSE), /queue/{id}/{call,start,skip,recall,complete,cancel}
    pharmacy,       # /pharmacy/* — medicines, batches, suppliers, purchases, dispensing, returns
    whatsapp,       # /whatsapp/* — WaSender WhatsApp auto-send
    fast2sms_whatsapp,  # Fast2SMS template reminders + /webhook/fast2sms-whatsapp
    platform_admin,    # /api/padmin/auth/* — control panel session (adm.hedesk.help only)
    platform_clinics,  # /api/padmin/{dashboard,clinics,activity,export}
    platform_refunds,  # /api/padmin/{payments,refunds} + /api/webhook/razorpay
    platform_ops,   # /api/padmin/{impersonate,broadcasts,health-alerts} + /broadcast/opt-out
    hospital,       # /hospital/* — IPD beds/admissions/billing/discharge + clinical slices
    coupons,        # /coupons/* + /api/padmin/coupons
)
from routes.platform_admin import padmin_router

# Health check
@app.get("/api/health")
async def health():
    return {"ok": True, "service": "hedesk", "ts": datetime.now(timezone.utc).isoformat()}

# Root + system integrations status (preserved from pre-refactor server)
@api_router.get("/")
async def root():
    return {"app": "hedesk", "ok": True}

@api_router.get("/system/integrations")
async def system_integrations(user: dict = Depends(get_current_user)):
    return {
        "msg91": {
            "configured": bool(MSG91_AUTH_KEY and MSG91_TEMPLATE_ID),
            "has_auth_key": bool(MSG91_AUTH_KEY),
            "has_template_id": bool(MSG91_TEMPLATE_ID),
            "note": "MSG91 requires server IP whitelisting in your account.",
        },
        "razorpay": {"configured": bool(RAZORPAY_KEY_ID and RAZORPAY_KEY_SECRET)},
        "stripe": {"configured": bool(STRIPE_API_KEY)},
        "resend": {"configured": bool(RESEND_API_KEY),
                   "sender": "hello@hedesk.help", "reply_to": "support@hedesk.help"},
        "object_storage": {"configured": bool(EMERGENT_LLM_KEY)},
        "patient_app_api": {"configured": bool(PATIENT_APP_API_KEY)},
        "whatsapp_fast2sms": {
            "configured": bool(os.environ.get("FAST2SMS_API_KEY")),  # template ids default in code
            "provider": "fast2sms",
            "note": "Fast2SMS official WhatsApp API — reminder buttons/webhook. Without its key, reminders/invoice/prescription fall back to WaSender (reminders then MSG91 SMS).",
        },
        "whatsapp": {
            "configured": bool(WASENDER_API_KEY),
            "provider": "wasender",
            "note": "WaSender WhatsApp API — auto-send prescriptions, invoices, reminders, tokens.",
        },
        "pdf_conversion": {
            "configured": bool(shutil.which(os.environ.get("SOFFICE_BIN", "soffice"))),
            "note": "LibreOffice is required to convert custom .docx templates to PDF. Auto-installs in background on first boot.",
        },
    }

# Mount routes
app.include_router(api_router)
# Control panel API — its own router; every route 404s off an admin host
app.include_router(padmin_router)

# CORS: credentialed requests only from HeDesk's own origins.
# Override for preview/staging via CORS_ALLOWED_ORIGINS (comma-separated
# exact origins) or CORS_ALLOW_ORIGIN_REGEX. Never use ".*" with
# allow_credentials=True: any site could then call the API with a
# logged-in user's cookies.
_cors_origins = [o.strip() for o in os.environ.get(
    "CORS_ALLOWED_ORIGINS",
    "https://hedesk.help,https://www.hedesk.help,https://adm.hedesk.help",
).split(",") if o.strip()]
_cors_regex = os.environ.get(
    "CORS_ALLOW_ORIGIN_REGEX",
    r"https://([a-z0-9-]+\.)?hedesk\.help|http://(localhost|127\.0\.0\.1)(:\d+)?",
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=_cors_origins,
    allow_origin_regex=_cors_regex,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "X-Api-Key", "X-Session-ID", "X-Padmin-Token"],
)

# ----------------------- Read-only grace middleware -----------------------
# Lapsed-trial / lapsed-paid clinics keep view access but cannot write.
# Enforced once here instead of decorating ~40 mutating endpoints.
# Exemptions let an expired clinic log in/out and PAY (so it can upgrade):
_MUTATING = {"POST", "PUT", "PATCH", "DELETE"}
_WRITE_EXEMPT_PREFIXES = (
    "/api/auth/",              # login/logout/password reset
    "/api/public/",            # patient-facing booking + public pages
    "/api/payments/",          # checkout + payment verification (upgrade path)
    "/api/webhook/",           # Stripe/Razorpay callbacks
    "/api/upload",             # generic file upload used by signup/payment flows
    "/api/padmin",             # platform control panel (own auth)
)
_WRITE_EXEMPT_PATHS = {"/api/subscription/status", "/api/subscription/entitlements"}

# General staff API rate limit: 300 req/min per IP (auth/public have stricter
# own limits). In-memory per process; resets on restart. SSE/health exempt.
import time as _time
_rl_hits = {}
@app.middleware("http")
async def staff_rate_limit_middleware(request, call_next):
    path = request.url.path
    if path.startswith("/api/") and path not in ("/api/health",) and "/stream" not in path:
        # client_ip honours X-Forwarded-For only when TRUST_PROXY is set;
        # a spoofed header must not mint a fresh rate-limit bucket.
        ip = client_ip(request)
        now = _time.monotonic(); window = now - 60
        hits = [t for t in _rl_hits.get(ip, []) if t > window]
        if len(hits) >= int(os.environ.get("STAFF_RATE_LIMIT_PER_MIN", "300")):
            return JSONResponse(status_code=429, content={"detail": "Too many requests, slow down."})
        hits.append(now); _rl_hits[ip] = hits
        if len(_rl_hits) > 5000: _rl_hits.clear()
    return await call_next(request)

_FEATURE_PATHS = (("/api/pharmacy", "pharmacy"), ("/api/treatment-plans", "packages"),
                  ("/api/followups", "recall"), ("/api/reports/", "revenue_analytics"))
@app.middleware("http")
async def read_only_grace_middleware(request, call_next):
    if request.url.path.startswith("/api/") and not request.url.path.startswith(_WRITE_EXEMPT_PREFIXES):
        feat = next((f for pre,f in _FEATURE_PATHS if request.url.path.startswith(pre)), None)
        if feat:
            try: user = await get_current_user(request)
            except HTTPException: user = None
            if user and user.get("clinic_id") not in (None, "super"):
                ent = await get_clinic_entitlements(user["clinic_id"])
                if ent["read_only"]:
                    return JSONResponse(status_code=402, content={"detail": TRIAL_READ_ONLY_DETAIL})
                if not ent["features"].get(feat):
                    return JSONResponse(status_code=402, content={"detail": PLAN_UPGRADE_DETAIL[feat]})
    if request.method in _MUTATING and request.url.path.startswith("/api/"):
        path = request.url.path
        if path not in _WRITE_EXEMPT_PATHS and not path.startswith(_WRITE_EXEMPT_PREFIXES):
            user = None
            try:
                user = await get_current_user(request)
            except HTTPException:
                pass  # unauthenticated: let the route's own auth dependency 401
            if user and user.get("clinic_id") and user["clinic_id"] != "super":
                ent = await get_clinic_entitlements(user["clinic_id"])
                if ent["read_only"]:
                    return JSONResponse(status_code=402, content={"detail": TRIAL_READ_ONLY_DETAIL})
    return await call_next(request)


# ----------------------- Security headers -----------------------
# Added last so it is the outermost user middleware: headers land on every
# response, including CORS preflights, 402 read-only and 429 rate-limit ones.
# (Interactive docs are disabled in production in core.py; APP_ENV=development
# re-enables them, and the CSP below is scoped to /api/ so dev docs still load.)
@app.middleware("http")
async def security_headers_middleware(request, call_next):
    response = await call_next(request)
    headers = response.headers
    headers.setdefault("X-Content-Type-Options", "nosniff")
    if not request.url.path.startswith("/api/public/"):
        # Public files (logos/PDFs) may legitimately be embedded; everything
        # else must never be framed (clickjacking on authenticated API).
        headers.setdefault("X-Frame-Options", "DENY")
    # no-referrer: token-bearing pages/links must not leak via Referer.
    headers.setdefault("Referrer-Policy", "no-referrer")
    headers.setdefault(
        "Permissions-Policy",
        "camera=(), microphone=(), geolocation=(), payment=(), usb=()",
    )
    if (request.url.path.startswith("/api/")
            and headers.get("content-type", "").startswith("application/json")):
        # JSON is never a document to render/frame. Scoped to JSON so inline
        # PDF/image file responses keep working (their own route sets CSP).
        headers.setdefault(
            "Content-Security-Policy",
            "default-src 'none'; frame-ancestors 'none'; base-uri 'none'; sandbox",
        )
    if request.url.path.startswith(("/api/auth/", "/api/padmin")):
        headers["Cache-Control"] = "no-store"
    if IS_PRODUCTION:
        headers.setdefault(
            "Strict-Transport-Security", "max-age=31536000; includeSubDomains")
    if "server" in headers:
        del headers["server"]
    return response


@app.on_event("startup")
async def on_startup():
    # Config summary (no secret values) so deploy logs show the security posture.
    logger.info("Security config: APP_ENV=%s production=%s trust_proxy=%s docs=%s",
                APP_ENV, IS_PRODUCTION, TRUST_PROXY,
                "disabled" if IS_PRODUCTION else "enabled")
    # Index strategy: fast lookups by clinic_id (multi-tenant boundary)
    try:
        await db.users.create_index("user_id", unique=True)
        await db.users.create_index("email", unique=True)
        await db.clinics.create_index("clinic_id", unique=True)
        await db.clinics.create_index("slug", unique=True, sparse=True)
        await db.patients.create_index([("clinic_id", 1), ("phone", 1)])
        await db.patients.create_index([("clinic_id", 1), ("name", 1)])
        try:
            # Clinic P0+P1: branches / follow-ups / treatment plans
            await db.branches.create_index("branch_id", unique=True)
            await db.branches.create_index([("clinic_id", 1), ("is_active", 1)])
            await db.branches.create_index(
                [("clinic_id", 1), ("is_default", 1)],
                unique=True, partialFilterExpression={"is_default": True})
            await db.followups.create_index("followup_id", unique=True)
            await db.followups.create_index([("clinic_id", 1), ("status", 1), ("due_date", 1)])
            await db.followups.create_index([("clinic_id", 1), ("patient_id", 1), ("due_date", 1)])
            await db.treatment_plans.create_index("plan_id", unique=True)
            await db.treatment_plans.create_index([("clinic_id", 1), ("patient_id", 1)])
            await db.treatment_plans.create_index([("clinic_id", 1), ("status", 1)])
            await db.appointments.create_index([("clinic_id", 1), ("branch_id", 1), ("date_time", 1)])
            await db.invoices.create_index([("clinic_id", 1), ("branch_id", 1), ("created_at", -1)])
        except Exception as _e:
            logger.warning(f"clinic_plus index creation skipped (non-fatal): {_e}")
        await db.appointments.create_index([("clinic_id", 1), ("date_time", 1)])
        await db.appointments.create_index([("clinic_id", 1), ("doctor_id", 1), ("date_time", 1)])
        await db.invoices.create_index([("clinic_id", 1), ("created_at", -1)])
        await db.invoices.create_index("share_token", sparse=True)
        await db.prescriptions.create_index([("clinic_id", 1), ("patient_id", 1)])
        await db.doctor_schedules.create_index([("clinic_id", 1), ("doctor_id", 1)], unique=True)
        await db.password_reset_tokens.create_index("expires_at", expireAfterSeconds=0)
        await db.payment_transactions.create_index("payment_session_id", unique=True, sparse=True)
        await db.patient_app_users.create_index("patient_app_user_id", unique=True)
        await db.patient_app_users.create_index("email", unique=True)
        await db.audit_logs.create_index("created_at")
        await db.audit_logs.create_index([("event", 1), ("created_at", -1)])
        # Queue engine v2 + payment ledger
        await db.appointments.create_index([("clinic_id", 1), ("queue_date", 1), ("queue_status", 1)])
        await db.appointments.create_index([("clinic_id", 1), ("doctor_id", 1), ("queue_date", 1)])
        await db.queue_versions.create_index("clinic_id", unique=True)
        await db.queue_token_counters.create_index([("clinic_id", 1), ("doctor_id", 1), ("date", 1)], unique=True)
        await db.payments.create_index([("clinic_id", 1), ("invoice_id", 1)])
        await db.payments.create_index("payment_id", unique=True)
        # Idempotency: one ledger row per client-supplied payment id
        await db.payments.create_index(
            [("clinic_id", 1), ("client_payment_id", 1)],
            unique=True,
            partialFilterExpression={"client_payment_id": {"$type": "string"}},
        )
        await db.invoices.create_index([("clinic_id", 1), ("appointment_id", 1)], sparse=True)
        await db.invoices.create_index([("clinic_id", 1), ("visit_id", 1)], sparse=True)
        # Pharmacy & inventory
        await db.clinic_medicines.create_index([("clinic_id", 1), ("name", 1)])
        await db.clinic_medicines.create_index("medicine_id", unique=True)
        await db.medicine_batches.create_index("batch_id", unique=True)
        await db.medicine_batches.create_index([("clinic_id", 1), ("medicine_id", 1), ("expiry_date", 1)])
        await db.pharmacy_dispensations.create_index("dispensation_id", unique=True)
        await db.pharmacy_dispensations.create_index([("clinic_id", 1), ("prescription_id", 1)])
        await db.pharmacy_dispensations.create_index(
            [("clinic_id", 1), ("idempotency_key", 1)],
            unique=True,
            partialFilterExpression={"idempotency_key": {"$type": "string"}},
        )
        await db.pharmacy_inventory_transactions.create_index([("clinic_id", 1), ("medicine_id", 1), ("created_at", -1)])
        await db.pharmacy_purchases.create_index([("clinic_id", 1), ("created_at", -1)])
        await db.pharmacy_suppliers.create_index([("clinic_id", 1), ("name", 1)])
        await db.medicine_batches.create_index([("clinic_id", 1), ("branch_id", 1), ("medicine_id", 1), ("expiry_date", 1)])
        await db.pharmacy_otc_sales.create_index("sale_id", unique=True)
        await db.pharmacy_otc_sales.create_index([("clinic_id", 1), ("branch_id", 1), ("created_at", -1)])
        await db.pharmacy_otc_sales.create_index(
            [("clinic_id", 1), ("idempotency_key", 1)], unique=True,
            partialFilterExpression={"idempotency_key": {"$type": "string"}})
        await db.pharmacy_stock_imports.create_index("import_id", unique=True)
        await db.pharmacy_stock_imports.create_index(
            [("clinic_id", 1), ("branch_id", 1), ("file_hash", 1), ("created_at", -1)])
        # Control panel (adm.hedesk.help)
        await db.admin_sessions.create_index("session_id", unique=True)
        await db.admin_sessions.create_index([("admin_id", 1), ("revoked", 1)])
        await db.admin_login_attempts.create_index([("email", 1), ("created_at", -1)])
        await db.admin_login_locks.create_index("email", unique=True)
        await db.admin_audit_logs.create_index("created_at")
        await db.admin_audit_logs.create_index([("clinic_id", 1), ("created_at", -1)])
        await db.admin_audit_logs.create_index([("admin_email", 1), ("created_at", -1)])
        await db.admin_audit_logs.create_index([("action", 1), ("created_at", -1)])
        await db.subscription_refunds.create_index("refund_id", unique=True)
        await db.subscription_refunds.create_index("idempotency_key", unique=True)
        await db.subscription_refunds.create_index([("clinic_id", 1), ("created_at", -1)])
        await db.subscription_refunds.create_index("payment_session_id")
        await db.subscription_refunds.create_index("gateway_refund_id", sparse=True)
        await db.clinic_notes.create_index([("clinic_id", 1), ("created_at", -1)])
        await db.platform_settings.create_index("key", unique=True)
        await db.impersonation_sessions.create_index("session_id", unique=True)
        await db.impersonation_sessions.create_index([("admin_id", 1), ("revoked", 1)])
        await db.impersonation_sessions.create_index([("clinic_id", 1), ("created_at", -1)])
        await db.broadcasts.create_index("broadcast_id", unique=True)
        await db.broadcasts.create_index([("segment", 1), ("channel", 1), ("confirmed_at", -1)])
        await db.broadcast_recipients.create_index("recipient_id", unique=True)
        await db.broadcast_recipients.create_index([("broadcast_id", 1), ("status", 1)])
        await db.broadcast_recipients.create_index(
            [("broadcast_id", 1), ("clinic_id", 1), ("channel", 1)], unique=True)
        await db.broadcast_optouts.create_index([("clinic_id", 1), ("channel", 1)], unique=True)
        await db.health_alert_acks.create_index("alert_key", unique=True)
        await db.users.create_index([("clinic_id", 1), ("last_login_at", -1)])
        await db.webhook_events.create_index("event_key", unique=True)
        await db.email_notifications.create_index("notification_key", unique=True)
        await db.email_notifications.create_index([("clinic_id", 1), ("created_at", -1)])
        await db.auth_attempts.create_index([("scope", 1), ("email", 1), ("created_at", -1)])
        await db.auth_attempts.create_index("expires_at", expireAfterSeconds=0)
        await db.payment_transactions.create_index("session_id")
        await db.coupons.create_index("code", unique=True)
        await db.coupon_redemptions.create_index("redemption_id", unique=True)
        await db.coupon_redemptions.create_index([("coupon_code", 1), ("clinic_id", 1), ("status", 1)])
        await db.coupon_redemptions.create_index("order_id", sparse=True)
        # Hospital IPD
        await db.hospital_beds.create_index([("clinic_id", 1), ("status", 1)])
        await db.hospital_beds.create_index("bed_id", unique=True)
        await db.hospital_admissions.create_index([("clinic_id", 1), ("status", 1), ("admitted_at", -1)])
        await db.hospital_admissions.create_index("admission_id", unique=True)
        await db.hospital_bill_items.create_index([("clinic_id", 1), ("admission_id", 1)])
        await db.hospital_deposits.create_index([("clinic_id", 1), ("admission_id", 1)])
        # Capacity: hospital + lookup indexes (50 clinics + 10 hospitals).
        # Per-index try so one dup-data unique failure cannot skip the rest.
        _cap_indexes = [
            ("patients", [("clinic_id",1),("patient_id",1)], {}),
            ("patients", [("clinic_id",1),("uhid",1)], {"sparse":True}),
            ("patients", [("clinic_id",1),("abha_id",1)], {"sparse":True}),
            ("patients", [("clinic_id",1),("aadhar_hash",1)], {"sparse":True}),
            ("patients", [("clinic_id",1),("aadhar_last4",1)], {"sparse":True}),
            ("invoices", [("invoice_id",1)], {"unique":True,"sparse":True}),
            ("counters", [("clinic_id",1),("key",1)], {}),
        ]
        for _coll in ["hospital_bills","hospital_tokens","hospital_lab_orders",
                      "hospital_radiology_orders","hospital_emergency","hospital_nursing_notes",
                      "hospital_ot_bookings","hospital_stock","hospital_insurance_claims",
                      "hospital_payments","hospital_refunds","hospital_advance_deposits",
                      "hospital_discount_requests","hospital_consultations","hospital_vitals",
                      "hospital_wards","hospital_indents","hospital_purchase_orders",
                      "hospital_notifications","hospital_mar","hospital_fluid",
                      "hospital_transfers","hospital_stock_issues","hospital_inventory_items",
                      "hospital_discharge_summaries","hospital_settings","hospital_masters"]:
            _cap_indexes.append((_coll, [("clinic_id",1),("created_at",-1)], {}))
            _cap_indexes.append((_coll, [("clinic_id",1),("status",1)], {}))
        for _coll,_id in [("hospital_bills","bill_id"),("hospital_tokens","token_id"),
                          ("hospital_lab_orders","order_id"),("hospital_radiology_orders","order_id"),
                          ("hospital_emergency","triage_id"),("hospital_insurance_claims","claim_id"),
                          ("hospital_ot_bookings","ot_id"),("hospital_wards","ward_id"),
                          ("hospital_consultations","consultation_id")]:
            _cap_indexes.append((_coll, [(_id,1)], {"unique":True,"sparse":True}))
        _cap_indexes += [
            ("hospital_tokens", [("clinic_id",1),("date",1),("status",1)], {}),
            ("hospital_bills", [("clinic_id",1),("patient_id",1)], {}),
            ("hospital_lab_orders", [("clinic_id",1),("patient_id",1)], {}),
            ("hospital_admissions", [("clinic_id",1),("patient_id",1)], {}),
            ("hospital_stock", [("clinic_id",1),("item_id",1)], {}),
            ("audit_logs", [("clinic_id",1),("created_at",-1)], {}),
            ("whatsapp_messages", [("clinic_id",1),("sent_at",-1)], {}),
            ("whatsapp_messages", [("clinic_id",1),("dedup_key",1),("sent_at",-1)], {}),
            ("patient_phone_otps", [("patient_app_user_id",1),("created_at",-1)], {}),
            ("patient_phone_otps", [("expires_at",1)], {"expireAfterSeconds":0}),
        ]
        for _coll,_keys,_kw in _cap_indexes:
            try: await db[_coll].create_index(_keys, **_kw)
            except Exception as _e: logger.warning(f"index {_coll}{_keys} skipped: {_e}")
        logger.info("Mongo indexes ensured")
    except Exception as e:
        logger.warning(f"Index creation skipped (non-fatal): {e}")

    # Backfill slugs for legacy clinics (one-shot)
    try:
        async for c in db.clinics.find({"slug": {"$exists": False}}, {"_id": 0, "clinic_id": 1, "name": 1}):
            await _ensure_clinic_slug(c)
    except Exception as e:
        logger.warning(f"Slug backfill skipped: {e}")

    # Queue engine v2 migration (idempotent): map legacy statuses onto the canonical
    # lifecycle and backfill queue_date for existing entries. Existing data is preserved.
    try:
        r1 = await db.appointments.update_many(
            {"queue_status": "in_progress"}, {"$set": {"queue_status": "in_consultation"}}
        )
        r2 = await db.appointments.update_many(
            {"queue_status": "done"}, {"$set": {"queue_status": "completed"}}
        )
        r3 = await db.appointments.update_many(
            {"queue_status": {"$exists": True, "$ne": None}, "queue_date": {"$exists": False},
             "date_time": {"$type": "string"}},
            [{"$set": {"queue_date": {"$substrCP": ["$date_time", 0, 10]}}}],
        )
        if r1.modified_count or r2.modified_count or r3.modified_count:
            logger.info(
                "Queue v2 migration: in_progress→in_consultation=%s, done→completed=%s, queue_date backfilled=%s",
                r1.modified_count, r2.modified_count, r3.modified_count,
            )
    except Exception as e:
        logger.warning(f"Queue v2 migration skipped: {e}")

    # Demo clinic seed/reset: env-gated + versioned, startup-only (no HTTP
    # route). Failure must never block boot.
    try:
        await seed.seed_demo()
    except Exception as e:
        logger.warning(f"seed_demo skipped (non-fatal): {e}")
    # Background install of LibreOffice if missing — required by /api/templates PDF conversion.
    asyncio.create_task(_ensure_libreoffice_installed())
    asyncio.create_task(_trial_reminder_loop())


# Keyed by DAYS LEFT in the trial (not trial day number): remind with
# 4 days left, 1 day left, and on the day it ends.
_TRIAL_REMINDER_DAYS = (4, 1, 0)

_TRIAL_REMINDER_TEXTS = {
    4: "Hi {name}, your HeDesk free trial ends in 4 days. Everything you've built — patients, appointments, invoices — stays saved. Upgrade anytime from Billing to keep going: https://hedesk.help/billing/upgrade",
    1: "Hi {name}, your HeDesk free trial ends tomorrow. Upgrade to Basic (₹699/mo) or Pro (₹899/mo) to keep adding appointments and invoices — your data is safe either way: https://hedesk.help/billing/upgrade",
    0: "Hi {name}, your HeDesk free trial has ended. Your clinic is now in read-only mode — nothing is lost. Upgrade to continue: https://hedesk.help/billing/upgrade",
}


async def _trial_reminder_loop():
    """Daily check: WhatsApp the clinic owner with 4, 1 and 0 trial days left."""
    while True:
        try:
            await _send_trial_reminders()
        except Exception as e:
            logger.warning(f"Trial reminder pass failed: {e}")
        await asyncio.sleep(86400)


async def _send_trial_reminders():
    # Email pass first: independent of WhatsApp configuration.
    try:
        from routes.notifications import send_trial_billing_email_pass
        await send_trial_billing_email_pass()
    except Exception as e:
        logger.warning(f"Trial/billing email pass failed: {e}")
    from routes.whatsapp import send_text, _wasender_configured

    if not _wasender_configured():
        logger.info("Trial WhatsApp reminders skipped: WASENDER_API_KEY not set")
        return

    now = datetime.now(timezone.utc)
    clinics = await db.clinics.find({"plan": "trial"}).to_list(500)
    for clinic in clinics:
        clinic_id = clinic.get("clinic_id")
        trial_expires_at = clinic.get("trial_expires_at")
        if not trial_expires_at:
            # Grandfathered trial: derive window from created_at
            created_at = clinic.get("created_at")
            if not created_at:
                continue
            try:
                created_dt = datetime.fromisoformat(created_at)
            except (TypeError, ValueError):
                continue
            if created_dt.tzinfo is None:
                created_dt = created_dt.replace(tzinfo=timezone.utc)
            trial_dt = created_dt + timedelta(days=TRIAL_DAYS)
        else:
            try:
                trial_dt = datetime.fromisoformat(trial_expires_at)
            except (TypeError, ValueError):
                continue
            if trial_dt.tzinfo is None:
                trial_dt = trial_dt.replace(tzinfo=timezone.utc)

        seconds_left = (trial_dt - now).total_seconds()
        if seconds_left > 0:
            days_left = -(-int(seconds_left) // 86400)  # ceil to whole days
        elif seconds_left > -86400:
            days_left = 0  # ended within the last day
        else:
            continue  # long-expired trial: no reminder
        if days_left not in _TRIAL_REMINDER_DAYS:
            continue

        phone = clinic.get("phone")
        if not phone:
            logger.info(f"Trial reminder skipped for {clinic_id}: no clinic phone set")
            continue

        sent = clinic.get("trial_reminders_sent") or []
        if days_left in sent:
            continue

        name = (clinic.get("name") or "Doctor").split(" ")[0]
        try:
            await send_text(clinic_id, None, phone, _TRIAL_REMINDER_TEXTS[days_left].format(name=name), "trial_reminder")
            await db.clinics.update_one({"clinic_id": clinic_id}, {"$addToSet": {"trial_reminders_sent": days_left}})
            logger.info(f"Trial reminder ({days_left} days left) sent to clinic {clinic_id}")
        except Exception as e:
            logger.warning(f"Trial reminder send failed for {clinic_id}: {e}")


async def _ensure_libreoffice_installed():
    soffice_bin = os.environ.get("SOFFICE_BIN", "soffice")
    if shutil.which(soffice_bin):
        logger.info("LibreOffice already present (%s) — DOCX→PDF conversion ready", shutil.which(soffice_bin))
        return
    if os.environ.get("DISABLE_LIBREOFFICE_AUTOINSTALL") == "1":
        logger.warning("LibreOffice missing and DISABLE_LIBREOFFICE_AUTOINSTALL=1 — skipping auto-install. Custom template PDFs will fall back to ReportLab.")
        return
    # Lockfile guard so concurrent boots (e.g. supervisor restart during install) don't race
    # on the dpkg frontend lock and cascade-fail all package extractions.
    lock_path = "/tmp/hedesk-lo-install.lock"
    try:
        # O_EXCL creates atomically; fails immediately if another process is already installing.
        fd = os.open(lock_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)
    except FileExistsError:
        logger.info("LibreOffice install already in progress by another process — waiting for it to finish.")
        # Poll for soffice to appear (up to ~5 minutes).
        for _ in range(60):
            await asyncio.sleep(5)
            if shutil.which(soffice_bin):
                logger.info("LibreOffice became available from concurrent install.")
                return
        logger.warning("LibreOffice concurrent install did not complete in 5 minutes; giving up.")
        return
    try:
        os.write(fd, str(os.getpid()).encode())
        os.close(fd)
        logger.info("LibreOffice not found — auto-installing in background (one-shot)…")
        env = {**os.environ, "DEBIAN_FRONTEND": "noninteractive"}
        proc = await asyncio.create_subprocess_shell(
            "apt-get update -y >/tmp/lo-install.log 2>&1 && "
            "apt-get install -y --no-install-recommends libreoffice-core libreoffice-writer >>/tmp/lo-install.log 2>&1",
            env=env,
        )
        await proc.communicate()
        if proc.returncode == 0 and shutil.which(soffice_bin):
            logger.info("LibreOffice installed successfully — DOCX→PDF conversion now active")
        else:
            logger.warning(
                "LibreOffice auto-install exit=%s. Custom template PDFs will fall back to built-in ReportLab. See /tmp/lo-install.log",
                proc.returncode,
            )
    except Exception as e:
        logger.warning("LibreOffice auto-install raised %s — falling back to built-in ReportLab for custom templates", e)
    finally:
        try:
            os.unlink(lock_path)
        except OSError:
            pass


@app.on_event("shutdown")
async def on_shutdown():
    client.close()

