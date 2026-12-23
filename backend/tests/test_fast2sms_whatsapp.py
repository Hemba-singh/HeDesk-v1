"""Unit tests for Fast2SMS reminder integration (no DB/network).

Run: python3 backend/tests/test_fast2sms_whatsapp.py
"""
import os, sys, types, pathlib, importlib.util, asyncio

os.environ["FAST2SMS_API_KEY"] = "test-key-not-real"
os.environ["FAST2SMS_REMINDER_TEMPLATE_ID"] = "55119"
os.environ["FAST2SMS_PHONE_NUMBER_ID"] = "1234567890"
BACKEND = pathlib.Path(__file__).resolve().parents[1]

core = types.ModuleType("core")
class _Router:
    def get(self, *a, **k): return lambda f: f
    def post(self, *a, **k): return lambda f: f
core.api_router = _Router(); core.db = None
core.logger = types.SimpleNamespace(warning=lambda *a: None)
core.get_current_user = lambda: None
core.__all__ = ["api_router", "db", "logger", "get_current_user"]
sys.modules["core"] = core
routes_pkg = types.ModuleType("routes"); routes_pkg.__path__ = []
wa = types.ModuleType("routes.whatsapp")
wa._normalize_indian_phone = lambda p: "+91" + "".join(c for c in p if c.isdigit())[-10:]
async def _ok(*a, **k): return None
wa._assert_not_opted_out = _ok; wa._assert_send_allowed = _ok
wa.require_whatsapp_sender = lambda: None
wa.send_text = _ok; wa.send_document = _ok
wa._safe_origin = lambda o: o if o.startswith("https://") else ""
wa._wasender_configured = lambda: True
sys.modules["routes"] = routes_pkg; sys.modules["routes.whatsapp"] = wa


# Stub fastapi/httpx if not installed locally (present on Emergent).
for _name in ("fastapi", "httpx", "pydantic"):
    try:
        __import__(_name)
    except ImportError:
        _m = types.ModuleType(_name)
        if _name == "fastapi":
            class HTTPException(Exception):
                def __init__(self, status_code=None, detail=None):
                    self.status_code, self.detail = status_code, detail
            _m.HTTPException = HTTPException
            _m.Depends = lambda f=None: f
            _m.Request = object
        elif _name == "pydantic":
            class BaseModel:
                def __init__(self, **kw):
                    for k, v in kw.items(): setattr(self, k, v)
            _m.BaseModel = BaseModel
        else:
            _m.AsyncClient = object
            class RequestError(Exception): pass
            _m.RequestError = RequestError
        sys.modules[_name] = _m

spec = importlib.util.spec_from_file_location(
    "routes.fast2sms_whatsapp", BACKEND / "routes" / "fast2sms_whatsapp.py")
f = importlib.util.module_from_spec(spec); sys.modules[spec.name] = f
spec.loader.exec_module(f)

passed = 0
def check(name, cond):
    global passed
    assert cond, name; passed += 1; print("ok", name)

# parse_action
check("confirm", f.parse_action("Confirm") == "confirm")
check("reschedule", f.parse_action("Reschedule") == "reschedule")
check("cancel payload", f.parse_action("cancel_apt_abc") == "cancel")
check("junk", f.parse_action("hello doctor") is None)

# extract_webhook shapes
i = f.extract_webhook({"webhook_type": "incoming_message", "from": "9876543210",
                       "body": "Confirm", "udf1": "apt_abc123"})
check("incoming", i["action"] == "confirm" and i["appointment_id"] == "apt_abc123"
      and i["phone_last10"] == "9876543210")
i = f.extract_webhook({"interactive": {"button_reply": {"id": "reschedule", "title": "Reschedule"}},
                       "from": "919876543210", "udf1": "apt_xyz"})
check("button_reply", i["action"] == "reschedule" and i["appointment_id"] == "apt_xyz")
i = f.extract_webhook({"webhook_type": "status_update", "request_id": "W123",
                       "mobile": "9876543210", "status": "delivered", "udf1": "apt_abc123"})
check("status", i["status"] == "delivered" and i["action"] is None)

# template payload: pipe vars, 10-digit number, udf1, env phone_number_id, no key in body
b = f.build_template_payload("55119", "+91 98765 43210",
                             ["Rahul|Sharma", "Elite Dental", "22 Dec 2026", "11:00 AM"], "apt_abc123")
check("payload numbers", b["numbers"] == "9876543210")
check("payload vars", b["variables_values"] == "Rahul Sharma|Elite Dental|22 Dec 2026|11:00 AM")
check("payload udf", b["udf1"] == "apt_abc123" and b["phone_number_id"] == "1234567890")
check("no key in payload", "test-key-not-real" not in str(b))
check("configured from env", f.fast2sms_configured() is True)

# source guards: env key, no hardcoded authorization value, webhook route present
src = (BACKEND / "routes" / "fast2sms_whatsapp.py").read_text()
check("env key", 'FAST2SMS_API_KEY' in src and '_env("FAST2SMS_API_KEY")' in src)
check("webhook route", '/webhook/fast2sms-whatsapp' in src)
check("send route", '/whatsapp/reminders/{appointment_id}/send' in src)
server = (BACKEND / "server.py").read_text()
check("registered", "fast2sms_whatsapp" in server)

# apply_patient_action against a fake DB
class FakeColl:
    def __init__(self): self.docs = []; self.updates = []
    async def update_one(self, q, u): self.updates.append((q, u))
    async def find_one(self, q, p=None): return None
    async def insert_one(self, d): self.docs.append(d)
fake = types.SimpleNamespace(appointments=FakeColl(), followups=FakeColl())
f.db = fake
apt = {"appointment_id": "apt_1", "clinic_id": "c1", "patient_id": "p1",
       "patient_name": "Rahul", "patient_phone": "9876543210", "doctor_id": "d1"}
u = asyncio.run(f.apply_patient_action(apt, "confirm"))
check("confirm keeps slot", u["confirmation_status"] == "confirmed" and "status" not in u)
u = asyncio.run(f.apply_patient_action(apt, "cancel"))
check("cancel frees slot", u["status"] == "cancelled")
u = asyncio.run(f.apply_patient_action(apt, "reschedule"))
check("reschedule task", u["confirmation_status"] == "reschedule_requested"
      and len(fake.followups.docs) == 1)


# invoice_payment 56252 button; prescription_pdf 56255 document header
# (PDF attached via media_url), 56253 link-button fallback while pending
for _k in ("FAST2SMS_INVOICE_TEMPLATE_ID", "FAST2SMS_PRESCRIPTION_TEMPLATE_ID",
           "FAST2SMS_PRESCRIPTION_LINK_TEMPLATE_ID"):
    os.environ.pop(_k, None)
check("invoice default id", f.invoice_template_id() == "56252")
check("rx default id", f.prescription_template_id() == "56255")
check("rx link fallback id", f.prescription_link_template_id() == "56253")
os.environ["FAST2SMS_INVOICE_TEMPLATE_ID"] = "99999"
check("invoice env override", f.invoice_template_id() == "99999")
os.environ["FAST2SMS_INVOICE_TEMPLATE_ID"] = "off"
check("invoice env disable", f.invoice_template_id() == "")
os.environ.pop("FAST2SMS_INVOICE_TEMPLATE_ID", None)

iv = f.invoice_template_variables("Priya", "Elite Dental Clinic", 1500.5, "SECRETTOKEN")
check("invoice vars patient/clinic/amount/suffix",
      iv == ["Priya", "Elite Dental Clinic", "1,500.5", "SECRETTOKEN"])
pv = f.prescription_template_variables("Priya", "City Hospital", "2026-12-23")
check("rx vars patient/clinic/date", pv == ["Priya", "City Hospital", "23 Dec 2026"])
lv = f.prescription_link_template_variables("Priya", "City Hospital", "2026-12-23", "SECRETTOKEN")
check("rx link vars +suffix", lv == [*pv, "SECRETTOKEN"])
check("rx date fallback", f._fmt_date_only("2026-12-23T10:00:00") == "23 Dec 2026")

# Payloads exactly as Fast2SMS expects: pipe vars, suffix last, NO media
b = f.build_template_payload(f.invoice_template_id(), "9876543210", iv,
                             "inv_abc", udf2="invoice_payment")
check("invoice payload id", b["message_id"] == "56252")
check("invoice payload vars", b["variables_values"] == "Priya|Elite Dental Clinic|1,500.5|SECRETTOKEN")
check("invoice no media", "media_url" not in b and "document_filename" not in b)
pdf_url = "https://hedesk.help/api/public/prescription/SECRETTOKEN/pdf"
b = f.build_template_payload(f.prescription_template_id(), "9876543210", pv,
                             "rx_abc", udf2="prescription_pdf",
                             media_url=pdf_url,
                             document_filename="Prescription-rx_abc.pdf")
check("rx payload id", b["message_id"] == "56255")
check("rx payload vars", b["variables_values"] == "Priya|City Hospital|23 Dec 2026")
check("rx pdf attached", b["media_url"] == pdf_url
      and b["document_filename"] == "Prescription-rx_abc.pdf")
check("udf2 type", b["udf2"] == "prescription_pdf")
red = f._redact_payload(b)
check("token not logged", "SECRETTOKEN" not in str(red))
lb = f.build_template_payload(f.prescription_link_template_id(), "9876543210", lv,
                              "rx_abc", udf2="prescription_ready")
check("rx link payload", lb["message_id"] == "56253" and "media_url" not in lb
      and lb["variables_values"].endswith("|SECRETTOKEN"))
tok, changed = f._secure_share_token("short")
check("weak token rotated", changed and len(tok) >= 32)
tok2, changed2 = f._secure_share_token(tok)
check("strong token kept", not changed2 and tok2 == tok)
check("balance due", f._invoice_amount_due({"status": "partial", "balance_due": 400}) == 400)
check("paid due zero", f._invoice_amount_due({"status": "paid", "balance_due": 400}) == 0)
check("invoice route", '/whatsapp/fast2sms/invoice/{invoice_id}' in src)
check("rx route", '/whatsapp/fast2sms/prescription/{prescription_id}' in src)
check("pdf media wired", "media_url=pdf_url" in src and "56255" in src)
check("button urls documented", "hedesk.help/invoice/" in src
      and "hedesk.help/prescription/" in src)
check("cancelled env", "FAST2SMS_CANCELLED_TEMPLATE_ID" in src)
fe = (BACKEND.parent / "frontend/src/lib/whatsapp.js").read_text()
check("frontend invoice fast2sms", "/whatsapp/fast2sms/invoice/" in fe)
check("frontend rx fast2sms", "/whatsapp/fast2sms/prescription/" in fe)
app = (BACKEND.parent / "frontend/src/App.js").read_text()
check("prescription landing route", 'path="/prescription/:token"' in app)
rxpage = (BACKEND.parent / "frontend/src/pages/PublicPrescription.jsx").read_text()
check("prescription page pdf", "/public/prescription/${token}/pdf" in rxpage)
rxsrc = (BACKEND / "routes" / "prescriptions.py").read_text()
check("public rx strips token", 'k != "share_token"' in rxsrc)


# --- No new env: template defaults + WaSender/MSG91 reminder fallback ---
for _k in ("FAST2SMS_REMINDER_TEMPLATE_ID", "FAST2SMS_CONFIRMED_TEMPLATE_ID",
           "FAST2SMS_RESCHEDULE_TEMPLATE_ID", "FAST2SMS_CANCELLED_TEMPLATE_ID"):
    os.environ.pop(_k, None)
check("reminder default id", f.reminder_template_id() == "56224")
check("ack default ids", (f.ack_template_id("confirm"), f.ack_template_id("reschedule"),
      f.ack_template_id("cancel")) == ("56248", "56247", "56249"))
check("fast2sms needs only key", f.fast2sms_configured() is True)
check("active provider fast2sms", f.active_whatsapp_provider() == "fast2sms")
os.environ.pop("FAST2SMS_API_KEY", None)
check("active provider wasender fallback", f.active_whatsapp_provider() == "wasender")
check("reminder fallback wired", "_reminder_via_wasender_or_msg91" in src
      and "msg91_sms" in src)
wasrc = (BACKEND / "routes" / "whatsapp.py").read_text()
check("wasender log redacts tokens", "_redact_log_payload" in wasrc
      and "<redacted secure link>" in wasrc)

# Behaviour: no Fast2SMS key -> WaSender text with clinic name, stamped
from datetime import datetime as _dt
f.parse_appointment_datetime = lambda v: _dt(2026, 12, 24, 10, 30)
sent = {}
async def _fake_send_text(cid, pid, phone, text, mtype, sent_by=None):
    sent.update(cid=cid, phone=phone, text=text, type=mtype); return {"success": True}
f.send_text = _fake_send_text
f.db = types.SimpleNamespace(appointments=FakeColl(), followups=FakeColl(),
                             whatsapp_messages=FakeColl())
apt2 = {"appointment_id": "apt_2", "clinic_id": "c1", "patient_id": "p1",
        "patient_name": "Priya", "patient_phone": "9876543210",
        "date_time": "2026-12-24T10:30:00", "doctor_name": "Dr A"}
r = asyncio.run(f.send_appointment_reminder(apt2, "Elite Dental Clinic"))
check("reminder via wasender", r["provider"] == "wasender"
      and "Elite Dental Clinic" in sent["text"] and "24 Dec 2026" in sent["text"])
check("reminder stamped wasender",
      f.db.appointments.updates[-1][1]["$set"]["reminder_provider"] == "wasender")

# WaSender absent -> MSG91 SMS with DLT variables; neither -> 503
f._wasender_configured = lambda: False
f.MSG91_AUTH_KEY = "k"; f.MSG91_TEMPLATE_ID = "t"
f._format_msg91_mobile = lambda ph: "91" + "".join(c for c in ph if c.isdigit())[-10:]
sms = {}
async def _fake_sms(mobile, variables):
    sms.update(mobile=mobile, variables=variables); return {"ok": True}
f.send_msg91_sms = _fake_sms
r = asyncio.run(f.send_appointment_reminder(apt2, "Elite Dental Clinic"))
check("reminder via msg91 sms", r["provider"] == "msg91_sms"
      and sms["mobile"] == "919876543210"
      and sms["variables"]["clinic"] == "Elite Dental Clinic"
      and sms["variables"]["name"] == "Priya")
f.MSG91_AUTH_KEY = ""; f.MSG91_TEMPLATE_ID = ""
try:
    asyncio.run(f.send_appointment_reminder(apt2, "Elite Dental Clinic"))
    check("no provider raises", False)
except Exception as e:
    check("no provider raises 503", getattr(e, "status_code", None) == 503)

print(f"{passed} passed")
