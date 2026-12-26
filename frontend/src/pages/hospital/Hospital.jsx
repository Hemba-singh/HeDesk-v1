import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { api, API, formatINR, formatApiErrorDetail } from "../../lib/api";
import { Card, CardContent, CardHeader, CardTitle } from "../../components/ui/card";
import { Button } from "../../components/ui/button";
import { Input } from "../../components/ui/input";
import { Badge } from "../../components/ui/badge";
import {
  Activity, AlertTriangle, BarChart3, BedDouble, Boxes, Building2, CheckCircle2,
  ClipboardList, Droplets, FlaskConical, HeartPulse, IndianRupee, LayoutDashboard,
  Loader2, MessageCircle, Pill, Receipt, RefreshCw, Scan, Scissors, ScrollText,
  Search, Settings as SettingsIcon, ShieldCheck, Siren, Stethoscope, Syringe, UserPlus, Users,
  Clock3, Home, Wallet, ChevronDown, Waypoints, ArrowRight, X,
} from "lucide-react";
import { toast } from "sonner";
import QuickNewPatient from "../../components/QuickNewPatient";

/* ------------------------------------------------------------------ helpers */

const errMsg = (e, fallback = "Something went wrong") =>
  formatApiErrorDetail(e?.response?.data?.detail) || fallback;
const itemsOf = (data) =>
  Array.isArray(data) ? data : data?.items || data?.patients || data?.results || [];
const idOf = (o, ...keys) => {
  for (const k of keys) if (o?.[k]) return o[k];
  return o?.id || "";
};
const opt = (v) => (v === "" || v == null ? undefined : v);
const num = (v) => (v === "" || v == null ? undefined : Number(v));
const parseList = (s) =>
  String(s || "").split(/[\n,]/).map((x) => x.trim()).filter(Boolean);
const fmtDT = (v) => (v ? new Date(v).toLocaleString("en-IN") : "—");
const fmtD = (v) => (v ? new Date(v).toLocaleDateString("en-IN") : "—");
const title = (s) => String(s || "").replace(/_/g, " ").replace(/\b\w/g, (c) => c.toUpperCase());

async function settled(promises) {
  const r = await Promise.allSettled(promises);
  const bad = r.find((x) => x.status === "rejected" && ![402, 403].includes(x.reason?.response?.status));
  if (bad) toast.error(errMsg(bad.reason, "Some hospital data could not load"));
  return r.map((x) => (x.status === "fulfilled" ? x.value : null));
}
const getItems = async (url, params) => itemsOf((await api.get(url, { params })).data);
const getData = async (url, params) => (await api.get(url, { params })).data;

async function mutate(method, url, body, msg, reload) {
  try {
    const { data } = await api[method](url, body);
    toast.success(msg);
    if (reload) await reload();
    return data;
  } catch (e) {
    toast.error(errMsg(e, "Failed"));
    return null;
  }
}
const post = (url, body, msg, reload) => mutate("post", url, body, msg, reload);
const put = (url, body, msg, reload) => mutate("put", url, body, msg, reload);
const patch = (url, body, msg, reload) => mutate("patch", url, body, msg, reload);

function useLoad(loader, deps = []) {
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const reload = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const d = await loader();
      setData(d);
      return d;
    } catch (e) {
      setError(errMsg(e, "Could not load"));
      if (e?.response?.status !== 402) toast.error(errMsg(e, "Could not load"));
      return null;
    } finally {
      setLoading(false);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, deps);
  useEffect(() => { reload(); }, [reload]);
  return { data, loading, error, reload, setData };
}

function useFormState(init) {
  const [form, setForm] = useState(init);
  const set = (k) => (v) => setForm((f) => ({ ...f, [k]: v }));
  return [form, set, setForm];
}

function Field({ label, children, className = "" }) {
  return (
    <label className={`block ${className}`}>
      {label && <span className="board-label mb-1.5 block">{label}</span>}
      {children}
    </label>
  );
}
function F({ label, value, onChange, type = "text", placeholder, className, step }) {
  return (
    <Field label={label} className={className}>
      <Input type={type} step={step} placeholder={placeholder || label} value={value ?? ""}
        onChange={(e) => onChange(e.target.value)} />
    </Field>
  );
}
function Sel({ label, value, onChange, options = [], placeholder = "Select", className }) {
  return (
    <Field label={label} className={className}>
      <select className="board-input pr-8" value={value ?? ""}
        onChange={(e) => onChange(e.target.value)}>
        <option value="">{placeholder}</option>
        {options.map((o) => {
          const v = typeof o === "object" ? o.value : o;
          const l = typeof o === "object" ? o.label : title(o);
          return <option key={String(v)} value={v}>{l}</option>;
        })}
      </select>
    </Field>
  );
}
function Area({ label, value, onChange, placeholder, rows = 3, className }) {
  return (
    <Field label={label} className={className}>
      <textarea className="board-input h-auto px-3 py-2.5 leading-relaxed" rows={rows}
        placeholder={placeholder || label} value={value ?? ""} onChange={(e) => onChange(e.target.value)} />
    </Field>
  );
}
function Check({ label, checked, onChange }) {
  return (
    <label className="flex cursor-pointer items-center gap-2 rounded-lg px-2 py-1.5 text-sm text-slate-700 transition-colors hover:bg-slate-50">
      <input type="checkbox" className="h-4 w-4 accent-blue-600" checked={!!checked} onChange={(e) => onChange(e.target.checked)} />
      {label}
    </label>
  );
}
function Panel({ title: t, icon: Icon, children, action, testid, className = "", collapsible = false, defaultOpen = false }) {
  const [open, setOpen] = useState(!collapsible || defaultOpen);
  const toggle = () => { if (collapsible) setOpen((o) => !o); };
  return (
    <Card className={`hospital-panel ${className}`} data-testid={testid}>
      <CardHeader
        className={`flex flex-row items-center justify-between gap-3 border-b border-slate-100 bg-white px-5 pb-3.5 pt-4 ${collapsible ? "cursor-pointer select-none" : ""}`}
        {...(collapsible ? { onClick: toggle, role: "button", tabIndex: 0, "aria-expanded": open,
          onKeyDown: (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); toggle(); } } } : {})}
      >
        <CardTitle className="flex min-w-0 items-center gap-2.5 text-[15px]">
          {Icon && <span className="hospital-icon-chip"><Icon className="h-4 w-4" /></span>}
          <span className="truncate">{t}</span>
        </CardTitle>
        <div className="flex shrink-0 items-center gap-2">
          {action && <div onClick={(e) => e.stopPropagation()}>{action}</div>}
          {collapsible && <ChevronDown className={`h-5 w-5 text-slate-400 transition-transform ${open ? "rotate-180" : ""}`} />}
        </div>
      </CardHeader>
      {open && <CardContent className="space-y-3 px-5 pb-5 pt-4">{children}</CardContent>}
    </Card>
  );
}
const Empty = ({ text = "Nothing here yet." }) => <p className="hospital-empty">{text}</p>;
const Spinner = () => (
  <div className="flex flex-col items-center justify-center gap-3 py-14 text-sm font-medium text-slate-500" role="status">
    <Loader2 className="h-7 w-7 animate-spin text-blue-600" /> Loading…
  </div>
);

const STATUS_CLS = {
  red: "bg-red-50 border-red-300 text-red-700", critical: "bg-red-50 border-red-300 text-red-700",
  denied: "bg-red-50 border-red-300 text-red-700", cancelled: "bg-slate-50 border-slate-300 text-slate-500",
  yellow: "bg-amber-50 border-amber-300 text-amber-700", waiting: "bg-amber-50 border-amber-300 text-amber-700",
  query: "bg-amber-50 border-amber-300 text-amber-700", missed: "bg-amber-50 border-amber-300 text-amber-700",
  green: "bg-emerald-50 border-emerald-300 text-emerald-700", completed: "bg-emerald-50 border-emerald-300 text-emerald-700",
  given: "bg-emerald-50 border-emerald-300 text-emerald-700", settled: "bg-emerald-50 border-emerald-300 text-emerald-700",
  reported: "bg-emerald-50 border-emerald-300 text-emerald-700", available: "bg-emerald-50 border-emerald-300 text-emerald-700",
  occupied: "bg-blue-50 border-blue-300 text-blue-700", admitted: "bg-blue-50 border-blue-300 text-blue-700",
  in_progress: "bg-blue-50 border-blue-300 text-blue-700", in_consultation: "bg-blue-50 border-blue-300 text-blue-700",
};
const StatusBadge = ({ status }) =>
  status ? (
    <Badge variant="outline" className={`font-semibold shadow-none ${STATUS_CLS[status] || "bg-slate-50 border-slate-200 text-slate-600"}`}>
      {title(status)}
    </Badge>
  ) : null;

function Row({ title: t, sub, right, children }) {
  return (
    <div className="hospital-row">
      <div className="min-w-0">
        <div className="text-sm font-semibold text-slate-900">{t}</div>
        {sub && <div className="text-xs text-slate-500 mt-0.5">{sub}</div>}
        {children}
      </div>
      {right && <div className="flex flex-wrap items-center gap-2">{right}</div>}
    </div>
  );
}

function Kpi({ label, value, sub, icon: Icon }) {
  return (
    <Card className="hospital-kpi"><CardContent className="p-5">
      <div className="flex items-start justify-between gap-3">
        <div className="pt-1 text-[11px] font-semibold uppercase tracking-[0.1em] text-slate-500">{label}</div>
        {Icon && <span className="hospital-icon-chip"><Icon className="h-4 w-4" /></span>}
      </div>
      <div className="tnum mt-2 text-[28px] font-bold leading-none tracking-tight text-slate-900">{value}</div>
      {sub && <div className="mt-2 text-xs leading-relaxed text-slate-500">{sub}</div>}
    </CardContent></Card>
  );
}

/** Revenue-style collections: accepts {name: amount} maps or [{name,total}] arrays. */
function amountEntries(value) {
  if (!value) return [];
  if (Array.isArray(value))
    return value.map((x) => ({
      label: x.name || x.label || x.department || x.doctor_name || x.doctor || x.mode || x.payer || x.date || x.day || "—",
      amount: Number(x.amount ?? x.total ?? x.revenue ?? x.collections ?? x.value ?? 0),
    }));
  if (typeof value === "object")
    return Object.entries(value).map(([label, amount]) => ({
      label, amount: Number(typeof amount === "object" ? amount?.total ?? amount?.amount ?? 0 : amount),
    }));
  return [];
}
function AmountList({ value, empty = "No data yet." }) {
  const rows = amountEntries(value).sort((a, b) => b.amount - a.amount);
  if (!rows.length) return <Empty text={empty} />;
  const max = Math.max(...rows.map((r) => r.amount), 1);
  return (
    <div className="space-y-2">
      {rows.map((r) => (
        <div key={r.label}>
          <div className="flex justify-between gap-3 text-sm"><span className="truncate text-slate-600">{title(r.label)}</span><strong className="tnum shrink-0 text-slate-900">{formatINR(r.amount)}</strong></div>
          <div className="h-1.5 bg-slate-100 rounded mt-1">
            <div className="h-1.5 rounded-full bg-gradient-to-r from-blue-500 to-sky-400" style={{ width: `${Math.round((r.amount / max) * 100)}%` }} />
          </div>
        </div>
      ))}
    </div>
  );
}

function PatientPicker({ label = "Patient", value, onChange, placeholder = "Search by name, phone, UHID or ABHA", initialPatient = null }) {
  const [q, setQ] = useState("");
  const [results, setResults] = useState([]);
  const [selected, setSelected] = useState(initialPatient);
  useEffect(() => {
    if (initialPatient?.patient_id && initialPatient.patient_id === value) setSelected(initialPatient);
  }, [initialPatient, value]);
  useEffect(() => {
    if (q.trim().length < 2) { setResults([]); return; }
    const h = setTimeout(() => {
      api.get("/patients", { params: { q: q.trim(), limit: 20 } })
        .then(({ data }) => setResults(itemsOf(data)))
        .catch(() => setResults([]));
    }, 300);
    return () => clearTimeout(h);
  }, [q]);
  return (
    <Field label={label}>
      <div className="relative">
        <Search className="w-4 h-4 absolute left-3 top-3 text-slate-400" />
        <Input className="pl-9" placeholder={placeholder} value={q} onChange={(e) => setQ(e.target.value)} />
      </div>
      {selected && value === selected.patient_id && (
        <div className="mt-2 flex flex-wrap items-center gap-2 rounded-[10px] border border-emerald-100 bg-emerald-50 px-3 py-2 text-xs font-medium text-emerald-700">
          <CheckCircle2 className="w-3.5 h-3.5" />
          {selected.name}{selected.uhid ? ` · UHID ${selected.uhid}` : ""}{selected.phone ? ` · ${selected.phone}` : ""}
          <button type="button" className="text-slate-400 underline" onClick={() => { setSelected(null); onChange("", null); }}>clear</button>
        </div>
      )}
      {results.length > 0 && (
        <div className="relative z-20 mt-1.5 max-h-52 divide-y divide-slate-100 overflow-y-auto rounded-xl border border-slate-200 bg-white shadow-dropdown">
          {results.map((pt) => (
            <button type="button" key={pt.patient_id}
              className="w-full px-3.5 py-2.5 text-left text-sm transition-colors hover:bg-blue-50"
              onClick={() => { setSelected(pt); setResults([]); setQ(""); onChange(pt.patient_id, pt); }}>
              {pt.name}
              <span className="text-xs text-slate-500">
                {pt.uhid ? ` · UHID ${pt.uhid}` : ""}{pt.abha_id ? ` · ABHA ${pt.abha_id}` : ""}{pt.phone ? ` · ${pt.phone}` : ""}
              </span>
            </button>
          ))}
        </div>
      )}
      {q.trim().length >= 2 && !results.length && (
        <p className="text-xs text-slate-500 mt-1">No patient found.</p>
      )}
    </Field>
  );
}

function AdmissionPicker({ label = "Admitted patient", value, onChange, status = "admitted" }) {
  const { data } = useLoad(
    () => getItems("/hospital/admissions", status ? { status } : {}),
    [status]
  );
  const admissions = data || [];
  return (
    <Sel label={label} value={value} onChange={onChange} placeholder="Select admission"
      options={admissions.map((a) => ({
        value: a.admission_id,
        label: `${a.patient_name || "Patient"}${a.diagnosis ? ` · ${a.diagnosis}` : ""}${a.bed_label ? ` · Bed ${a.bed_label}` : ""}`,
      }))} />
  );
}


/* ------------------------------------------------ patient-first flow */
/* One patient, carried everywhere: registration/search sets the context,
   the action screen + sticky context bar move staff to the next module
   with the patient pre-filled — nobody searches twice. Context lives in
   the URL (?patient=&pname=&uhid=&phone=&token=&dept=&doctor=) so tab
   switches, refresh and deep links keep the same patient. */

const PATIENT_PARAM_KEYS = ["patient", "pname", "uhid", "phone", "token", "token_id", "dept", "doctor"];
function patientToParams(ctx) {
  if (!ctx?.patient_id) return {};
  const out = { patient: ctx.patient_id };
  if (ctx.name) out.pname = ctx.name;
  if (ctx.uhid) out.uhid = ctx.uhid;
  if (ctx.phone) out.phone = ctx.phone;
  if (ctx.token_number != null && ctx.token_number !== "") out.token = String(ctx.token_number);
  if (ctx.token_id) out.token_id = ctx.token_id;
  if (ctx.department) out.dept = ctx.department;
  if (ctx.doctor_name) out.doctor = ctx.doctor_name;
  return out;
}
function patientFromParams(params) {
  const patient_id = params.get("patient");
  if (!patient_id) return null;
  return {
    patient_id, name: params.get("pname") || "", uhid: params.get("uhid") || "",
    phone: params.get("phone") || "", token_number: params.get("token") || "",
    token_id: params.get("token_id") || "", department: params.get("dept") || "",
    doctor_name: params.get("doctor") || "",
  };
}

const PATIENT_ACTIONS = [
  { id: "opd", tab: "opd", label: "OPD", sub: "Doctor visit", icon: Stethoscope, cls: "border-blue-200 hover:bg-blue-50" },
  { id: "lab", tab: "lab", label: "Lab", sub: "Order tests", icon: FlaskConical, cls: "border-violet-200 hover:bg-violet-50" },
  { id: "radiology", tab: "radiology", label: "Radiology", sub: "X-ray / CT / MRI / USG", icon: Scan, cls: "border-indigo-200 hover:bg-indigo-50" },
  { id: "admit", tab: "ipd", label: "Admit", sub: "IPD · pick a bed", icon: BedDouble, cls: "border-cyan-200 hover:bg-cyan-50" },
  { id: "emergency", tab: "emergency", label: "Emergency", sub: "Triage now", icon: Siren, cls: "border-red-200 hover:bg-red-50" },
  { id: "billing", tab: "billing", label: "Billing", sub: "OPD / Lab / dues", icon: Receipt, cls: "border-amber-200 hover:bg-amber-50", extra: { bill: "opd" } },
  { id: "patient", tab: "patient", extra: { view: "history" }, label: "Patient record", sub: "Full history", icon: Waypoints, cls: "border-slate-200 hover:bg-slate-50" },
  { id: "done", tab: null, label: "Done", sub: "Next patient", icon: CheckCircle2, cls: "border-emerald-200 hover:bg-emerald-50" },
];

function PatientActionScreen({ patient, go, onDone, heading = "What next?" }) {
  if (!patient?.patient_id) return null;
  return (
    <div data-testid="patient-action-screen">
      <div className="mb-3"><div className="text-base font-bold tracking-tight text-slate-900">{heading}</div><div className="text-xs text-slate-500">Patient details carry into the next step — no re-search.</div></div>
      <div className="grid grid-cols-2 lg:grid-cols-4 gap-2">
        {PATIENT_ACTIONS.map((a) => (
          <button key={a.id} type="button" data-testid={`patient-action-${a.id}`}
            onClick={() => (a.tab ? go(a.tab, a.extra || {}) : onDone && onDone())}
            className={`rounded-2xl border bg-white p-4 text-left shadow-card transition-all hover:-translate-y-0.5 hover:shadow-md focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-500/30 ${a.cls}`}>
            <span className="hospital-icon-chip mb-3"><a.icon className="h-4 w-4" /></span>
            <div className="font-semibold text-sm text-slate-900 flex items-center gap-1">
              {a.label} <ArrowRight className="w-3.5 h-3.5 text-slate-400" />
            </div>
            <div className="text-xs text-slate-500">{a.sub}</div>
          </button>
        ))}
      </div>
    </div>
  );
}

function PatientContextBar({ patient, go, onClear, canTab }) {
  if (!patient?.patient_id) return null;
  const meta = [
    patient.uhid && `UHID ${patient.uhid}`,
    patient.phone,
    patient.token_number !== "" && patient.token_number != null && `Token ${patient.token_number}`,
    patient.department,
    patient.doctor_name && `Dr ${patient.doctor_name}`,
  ].filter(Boolean).join(" · ");
  return (
    <div className="sticky top-2 z-20 mb-5 rounded-2xl border border-blue-200/80 bg-white/95 px-4 py-3.5 shadow-md backdrop-blur"
      data-testid="patient-context-bar">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex min-w-0 items-center gap-3">
          <div className="flex h-11 w-11 shrink-0 items-center justify-center rounded-full bg-gradient-to-br from-blue-600 to-sky-500 text-base font-bold text-white">
            {(patient.name || "P").charAt(0).toUpperCase()}
          </div>
          <div className="min-w-0">
            <div className="text-[11px] font-semibold uppercase tracking-[0.12em] text-blue-700">Current patient</div>
            <div className="truncate text-base font-bold tracking-tight text-slate-900">{patient.name || "Patient"}</div>
            {meta && <div className="truncate text-xs text-slate-500">{meta}</div>}
          </div>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {[["opd","OPD"],["lab","Lab"],["radiology","Radiology"],["ipd","Admit"],["billing","Billing"],["patient","Record"]].filter(([t]) => !canTab || canTab(t)).map(([t,label]) => (
            <Button key={t} size="sm" variant={t==="opd" ? "default" : "outline"}
              data-testid={`patient-go-${t}`} onClick={() => go(t, t==="billing" ? { bill: "opd" } : t==="patient" ? { view: "history" } : {})}>{label}</Button>
          ))}
          <Button size="sm" variant="ghost" onClick={onClear}>Done</Button>
        </div>
      </div>
    </div>
  );
}

const notifyWhatsApp = (patient_id, template, extra = {}) =>
  post("/hospital/whatsapp/notify", { patient_id, template, ...extra }, "WhatsApp notification sent");

/* ------------------------------------------- patient journey + role homes */
/* Staff think patient-wise: one UHID search -> whole story in one timeline.
   Role homes: the queue each role starts their shift with. */

const JOURNEY_KIND = {
  token: { label: "Token", icon: ClipboardList, cls: "bg-blue-50 text-blue-700 border-blue-200" },
  vitals: { label: "Vitals", icon: Activity, cls: "bg-rose-50 text-rose-700 border-rose-200" },
  opd: { label: "OPD", icon: Stethoscope, cls: "bg-blue-50 text-blue-700 border-blue-200" },
  lab: { label: "Lab", icon: FlaskConical, cls: "bg-violet-50 text-violet-700 border-violet-200" },
  radiology: { label: "Radiology", icon: Scan, cls: "bg-indigo-50 text-indigo-700 border-indigo-200" },
  pharmacy: { label: "Pharmacy", icon: Pill, cls: "bg-emerald-50 text-emerald-700 border-emerald-200" },
  admission: { label: "IPD", icon: BedDouble, cls: "bg-cyan-50 text-cyan-700 border-cyan-200" },
  transfer: { label: "IPD", icon: BedDouble, cls: "bg-cyan-50 text-cyan-700 border-cyan-200" },
  discharge: { label: "IPD", icon: BedDouble, cls: "bg-cyan-50 text-cyan-700 border-cyan-200" },
  discharge_summary: { label: "IPD", icon: ScrollText, cls: "bg-cyan-50 text-cyan-700 border-cyan-200" },
  nursing: { label: "Nursing", icon: HeartPulse, cls: "bg-pink-50 text-pink-700 border-pink-200" },
  mar: { label: "Medicine", icon: Syringe, cls: "bg-pink-50 text-pink-700 border-pink-200" },
  round: { label: "Round", icon: Stethoscope, cls: "bg-pink-50 text-pink-700 border-pink-200" },
  emergency: { label: "Emergency", icon: Siren, cls: "bg-red-50 text-red-700 border-red-200" },
  ot: { label: "OT", icon: Scissors, cls: "bg-orange-50 text-orange-700 border-orange-200" },
  invoice: { label: "Billing", icon: Receipt, cls: "bg-amber-50 text-amber-700 border-amber-200" },
  deposit: { label: "Billing", icon: IndianRupee, cls: "bg-amber-50 text-amber-700 border-amber-200" },
  payment: { label: "Billing", icon: IndianRupee, cls: "bg-amber-50 text-amber-700 border-amber-200" },
  refund: { label: "Billing", icon: IndianRupee, cls: "bg-amber-50 text-amber-700 border-amber-200" },
};
const JOURNEY_FILTERS = [
  ["all", "All", null],
  ["opd", "OPD", ["token", "vitals", "opd"]],
  ["diagnostics", "Lab & Radiology", ["lab", "radiology"]],
  ["pharmacy", "Pharmacy", ["pharmacy", "mar"]],
  ["ipd", "IPD & Nursing", ["admission", "transfer", "discharge", "discharge_summary", "nursing", "round", "emergency", "ot"]],
  ["billing", "Billing", ["invoice", "deposit", "payment", "refund"]],
];

function JourneyTab({ go, initialPatientId, onPatient }) {
  const [q, setQ] = useState("");
  const [results, setResults] = useState([]);
  const [patientId, setPatientId] = useState(initialPatientId || "");
  const [filter, setFilter] = useState("all");
  useEffect(() => { if (initialPatientId) setPatientId(initialPatientId); }, [initialPatientId]);
  useEffect(() => {
    if (q.trim().length < 2) { setResults([]); return; }
    const h = setTimeout(() => {
      api.get("/hospital/journey/search", { params: { q: q.trim() } })
        .then(({ data }) => setResults(itemsOf(data)))
        .catch(() => setResults([]));
    }, 300);
    return () => clearTimeout(h);
  }, [q]);
  const { data, loading, reload } = useLoad(
    async () => (patientId ? getData(`/hospital/patients/${patientId}/journey`) : null),
    [patientId]
  );
  const p = data?.patient;
  const open = data?.open_items || {};
  const kinds = JOURNEY_FILTERS.find(([id]) => id === filter)?.[2];
  const timeline = (data?.timeline || []).filter((e) => !kinds || kinds.includes(e.kind));
  return (
    <div className="space-y-4" data-testid="hospital-journey-tab">
      <Panel title="Find patient by UHID, name, phone or ABHA" icon={Waypoints}>
        <div className="relative">
          <Search className="w-4 h-4 absolute left-3 top-3 text-slate-400" />
          <Input className="pl-9" placeholder="e.g. UHID-000001, name, 98765…" value={q}
            onChange={(e) => setQ(e.target.value)} data-testid="journey-search" />
        </div>
        {results.length > 0 && (
          <div className="border rounded-md divide-y max-h-56 overflow-y-auto bg-white">
            {results.map((pt) => (
              <button type="button" key={pt.patient_id}
                className="w-full text-left px-3 py-2 text-sm hover:bg-blue-50"
                onClick={() => { setPatientId(pt.patient_id); setResults([]); setQ(""); if (onPatient) onPatient(pt); }}>
                <span className="font-medium">{pt.name}</span>
                <span className="text-xs text-slate-500">
                  {pt.uhid ? ` · ${pt.uhid}` : ""}{pt.age ? ` · ${pt.age}y` : ""}
                  {pt.gender ? ` · ${title(pt.gender)}` : ""}{pt.phone ? ` · ${pt.phone}` : ""}
                  {pt.abha_id ? ` · ABHA ${pt.abha_id}` : ""}
                </span>
              </button>
            ))}
          </div>
        )}
        {q.trim().length >= 2 && !results.length && (
          <p className="text-xs text-slate-500">No patient found. Register them in Front Office &amp; UHID.</p>
        )}
      </Panel>

      {!patientId && (
        <Empty text="Search a patient above — their full journey (OPD, lab, pharmacy, IPD, bill) opens here in one screen." />
      )}
      {patientId && loading && !data && <Spinner />}
      {p && (
        <>
          <Card><CardContent className="p-4 flex flex-wrap items-start justify-between gap-3">
            <div>
              <div className="text-xl font-bold text-slate-900">{p.name}
                {p.uhid && <span className="ml-2 text-sm font-semibold text-blue-700">{p.uhid}</span>}
              </div>
              <div className="text-sm text-slate-500 mt-0.5">
                {[p.age ? `${p.age} yrs` : "", p.gender ? title(p.gender) : "", p.phone || "",
                  p.abha_id ? `ABHA ${p.abha_id}` : "",
                  p.aadhar_number ? `Aadhaar ${String(p.aadhar_number).replace(/(\d{4})(?=\d)/g, "$1 ")}` : "",
                  p.attendant_name ? `Attendant: ${p.attendant_name}` : ""].filter(Boolean).join(" · ")}
              </div>
              {p.allergies && (
                <div className="text-sm text-red-700 mt-1 flex items-center gap-1">
                  <AlertTriangle className="w-4 h-4" /> Allergy: {p.allergies}
                </div>
              )}
              <div className="mt-2 flex flex-wrap items-center gap-2">
                <StatusBadge status={data.status?.state} />
                <span className="text-sm font-medium">{data.status?.label}</span>
                {data.status?.detail && <span className="text-sm text-slate-500">{data.status.detail}</span>}
                {data.status?.since && <span className="text-xs text-slate-400">since {fmtDT(data.status.since)}</span>}
              </div>
            </div>
            <div className="flex flex-wrap gap-2">
              {[["opd", "OPD"], ["lab", "Lab"], ["radiology", "Radiology"], ["ipd", "Admit / beds"],
                ["emergency", "Emergency"], ["billing", "Billing"]].map(([tab, label]) => (
                <Button key={tab} variant="outline" size="sm" onClick={() => go(tab)}>{label}</Button>
              ))}
              <Button variant="outline" size="sm" onClick={reload}>
                <RefreshCw className="w-4 h-4 mr-1" /> Refresh
              </Button>
            </div>
          </CardContent></Card>

          <div className="grid grid-cols-2 gap-3 lg:grid-cols-4 lg:gap-4">
            <Kpi label="OPD visits" icon={Stethoscope} value={data.counts?.consultations ?? 0}
              sub={`${data.counts?.tokens ?? 0} tokens total`} />
            <Kpi label="Lab / Radiology" icon={FlaskConical}
              value={`${data.counts?.lab ?? 0} / ${data.counts?.radiology ?? 0}`}
              sub={`${(open.lab_pending?.length || 0) + (open.radiology_pending?.length || 0)} pending`} />
            <Kpi label="Admissions" icon={BedDouble} value={data.counts?.admissions ?? 0}
              sub={open.active_admission ? "Currently admitted" : "Not admitted now"} />
            {data.can_see_billing
              ? <Kpi label="Balance due" icon={IndianRupee} value={formatINR(open.balance_due || 0)}
                  sub={`${data.counts?.invoices ?? 0} invoices`} />
              : <Kpi label="Prescriptions" icon={Pill} value={data.counts?.prescriptions ?? 0}
                  sub={`${open.mar_scheduled?.length || 0} medicines scheduled`} />}
          </div>

          {((open.lab_pending?.length || 0) + (open.radiology_pending?.length || 0) +
            (open.mar_scheduled?.length || 0)) > 0 && (
            <Panel title="Open items — still pending for this patient" icon={Clock3}>
              {(open.lab_pending || []).map((o) => (
                <Row key={o.order_id} title={`Lab · ${o.test_name}`} sub={fmtDT(o.created_at)}
                  right={<><StatusBadge status={o.status} />
                    <Button size="sm" variant="outline" onClick={() => go("lab")}>Open lab</Button></>} />
              ))}
              {(open.radiology_pending || []).map((o) => (
                <Row key={o.order_id} title={`Radiology · ${o.test_name}`} sub={fmtDT(o.created_at)}
                  right={<><StatusBadge status={o.status} />
                    <Button size="sm" variant="outline" onClick={() => go("radiology")}>Open radiology</Button></>} />
              ))}
              {(open.mar_scheduled || []).map((m) => (
                <Row key={m.mar_id} title={`Medicine due · ${m.medicine}`}
                  sub={[m.dose, m.route, m.scheduled_at ? fmtDT(m.scheduled_at) : ""].filter(Boolean).join(" · ")}
                  right={<Button size="sm" variant="outline" onClick={() => go("nursing")}>Open nursing</Button>} />
              ))}
            </Panel>
          )}

          {data.can_see_billing && (data.bills || []).length > 0 && (
            <Panel title="Bills (OPD / Lab & Radio / EMG / IPD)" icon={Receipt}>
              {data.bills.map((b) => (
                <Row key={b.bill_id || b.admission_id}
                  title={b.kind === "bill"
                    ? `${title(b.bill_type)} bill ${b.bill_number || ""}`.trim()
                    : `${b.bed_label ? `Bed ${b.bed_label} · ` : ""}${b.days} day(s)`}
                  sub={`Total ${formatINR(b.total)} · Paid ${formatINR(b.paid)} · Balance ${formatINR(b.balance)}`}
                  right={<>
                    <StatusBadge status={b.balance <= 0 ? "completed" : "waiting"} />
                    <Button size="sm" variant="outline" onClick={() => go("billing")}>Open billing</Button>
                  </>} />
              ))}
            </Panel>
          )}

          <Panel title="Patient" icon={Waypoints}>
            <div className="flex flex-wrap gap-1.5">
              {JOURNEY_FILTERS.map(([id, label]) => (
                <button key={id} type="button" onClick={() => setFilter(id)}
                  className={`px-3 py-1.5 rounded-full text-xs font-medium border ${
                    filter === id ? "bg-blue-600 text-white border-blue-600"
                      : "bg-white text-slate-600 border-slate-200 hover:bg-blue-50"}`}>
                  {label}
                </button>
              ))}
            </div>
            {!timeline.length && <Empty text="No events in this view yet." />}
            <div className="relative pl-5">
              <div className="absolute left-[7px] top-2 bottom-2 w-px bg-slate-200" />
              <div className="space-y-3">
                {timeline.map((e, i) => {
                  const meta = JOURNEY_KIND[e.kind] || { label: title(e.kind), icon: ClipboardList, cls: "bg-slate-50 text-slate-600 border-slate-200" };
                  const Icon = meta.icon;
                  return (
                    <div key={`${e.kind}-${e.at}-${i}`} className="relative">
                      <span className={`absolute -left-5 top-2.5 w-[15px] h-[15px] rounded-full border flex items-center justify-center ${meta.cls}`}>
                        <Icon className="w-2.5 h-2.5" />
                      </span>
                      <div className="border rounded-lg p-3 ml-1">
                        <div className="flex flex-wrap items-center justify-between gap-2">
                          <div className="font-medium text-sm text-slate-900">{e.title}</div>
                          <div className="flex items-center gap-2">
                            {e.amount != null && (
                              <span className={`text-sm font-semibold ${e.amount < 0 ? "text-red-600" : "text-emerald-700"}`}>
                                {formatINR(e.amount)}
                              </span>
                            )}
                            <StatusBadge status={e.status} />
                            <span className="text-xs text-slate-400">{fmtDT(e.at)}</span>
                          </div>
                        </div>
                        {e.detail && <div className="text-xs text-slate-500 mt-0.5">{e.detail}</div>}
                        <div className="mt-1 flex items-center gap-2">
                          <Badge variant="outline" className={meta.cls}>{meta.label}</Badge>
                          {e.tab && (
                            <button type="button" className="text-xs text-blue-700 underline"
                              onClick={() => go(e.tab)}>Open {meta.label}</button>
                          )}
                        </div>
                      </div>
                    </div>
                  );
                })}
              </div>
            </div>
          </Panel>
        </>
      )}
    </div>
  );
}

const HOME_META = {
  reception: { title: "Dashboard", sub: "Registration, tokens and patient flow — live." },
  nurse: { title: "Dashboard", sub: "Admitted patients, medication due, vitals and handovers." },
  doctor: { title: "Dashboard", sub: "OPD queue, inpatients, diagnostics and emergency." },
  billing: { title: "Dashboard", sub: "Dues, deposits, collections and insurance claims." },
  pharmacy: { title: "Dashboard", sub: "Today's prescriptions waiting to dispense." },
  lab: { title: "Dashboard", sub: "Pending laboratory and radiology worklists." },
};

function RoleHomeTab({ go, onQuickNew, canTab }) {
  const { data, loading, error, reload } = useLoad(() => getData("/hospital/home"));
  if (loading && !data) return <Spinner />;
  if (!data) return (
    <div className="space-y-3 py-6">
      <Empty text={error || "Could not load Dashboard."} />
      <Button size="sm" variant="outline" onClick={reload}>Retry</Button>
    </div>
  );
  const home = data.home || "doctor";
  const meta = HOME_META[home] || HOME_META.doctor;
  const c = data.counts || {};
  const journey = (patientId) => patientId && go("patient", { patient: patientId, view: "history" });
  const tokenRow = (t, actions) => (
    <Row key={t.token_id}
      title={`Token ${t.token_number} · ${t.patient_name || "Patient"}`}
      sub={[t.uhid || "", t.department || "OPD", t.doctor_name || "",
            t.wait_minutes != null ? `waiting ${t.wait_minutes} min` : ""].filter(Boolean).join(" · ")}
      right={<>
        <StatusBadge status={t.status} />
        {t.patient_id && <Button size="sm" variant="outline" onClick={() => journey(t.patient_id)}>Timeline</Button>}
        {actions}
      </>} />
  );
  const admissionRow = (a, extra) => (
    <Row key={a.admission_id}
      title={`${a.patient_name || "Patient"}${a.bed_label ? ` · Bed ${a.bed_label}` : ""}`}
      sub={[a.uhid || "", a.department || "", a.diagnosis || "", a.consultant || "",
            `admitted ${fmtD(a.admitted_at)}`].filter(Boolean).join(" · ")}
      right={<>
        {extra}
        {a.patient_id && <Button size="sm" variant="outline" onClick={() => journey(a.patient_id)}>Timeline</Button>}
      </>} />
  );
  const emergencyPanel = (
    <Panel title={`Emergency waiting (${c.emergency_waiting || 0})`} icon={Siren}
      action={<Button size="sm" variant="outline" onClick={() => go("emergency")}>Open emergency</Button>}>
      {!(data.emergency || []).length && <Empty text="No emergency cases waiting." />}
      {(data.emergency || []).slice(0, 8).map((e) => (
        <Row key={e.triage_id} title={`${e.patient_name || "Unknown"} · ${title(e.triage)} triage`}
          sub={[e.complaint || "", e.mlc ? "MLC" : "", fmtDT(e.created_at)].filter(Boolean).join(" · ")}
          right={<StatusBadge status={e.triage} />} />
      ))}
    </Panel>
  );
  const admissionsPanel = (titleText) => (
    <Panel title={`${titleText} (${c.admitted || 0})`} icon={BedDouble}
      action={<Button size="sm" variant="outline" onClick={() => go("ipd")}>Bed board</Button>}>
      {!(data.admissions || []).length && <Empty text="No patients admitted right now." />}
      {(data.admissions || []).slice(0, 10).map((a) => admissionRow(a))}
    </Panel>
  );

  return (
    <div className="space-y-4" data-testid="hospital-role-home">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <div className="text-lg font-bold tracking-tight text-slate-900">Today at a glance</div>
          <div className="text-sm text-slate-500">{meta.sub} · {fmtD(data.date)}</div>
        </div>
        <Button variant="outline" size="sm" onClick={reload}>
          <RefreshCw className="w-4 h-4 mr-1" /> Refresh
        </Button>
      </div>

      {home === "reception" && (
        <>
          <div className="grid grid-cols-2 gap-3 lg:grid-cols-4 lg:gap-4">
            <Kpi label="Tokens waiting" icon={ClipboardList} value={c.tokens_waiting || 0}
              sub={`${c.tokens_in_consultation || 0} in consultation · ${c.tokens_completed || 0} done`} />
            <Kpi label="Emergency waiting" icon={Siren} value={c.emergency_waiting || 0}
              sub={`${c.emergency_red || 0} red triage`} />
            <Kpi label="Beds available" icon={BedDouble} value={c.beds_available || 0}
              sub={`${c.admitted || 0} admitted / ${data.beds_total || 0} beds`} />
            <Kpi label="Prescriptions today" icon={Pill} value={c.prescriptions_today || 0}
              sub="Send patients to pharmacy" />
          </div>
          <div className="flex flex-wrap gap-2">
            <Button onClick={() => go("patient", { clearPatient: true, view: "new" })}><UserPlus className="w-4 h-4 mr-1" /> Register + token</Button>
            <Button variant="outline" onClick={() => go("patient", { view: "history" })}><Waypoints className="w-4 h-4 mr-1" /> Patient</Button>
            <Button variant="outline" onClick={() => go("emergency")}>Emergency triage</Button>
            <Button variant="outline" onClick={() => go("billing")}>Billing</Button>
          </div>
          <Panel title="Today's token queue" icon={ClipboardList}>
            {!(data.tokens || []).length && <Empty text="No tokens yet today. Register the first patient." />}
            {(data.tokens || []).filter((t) => !["completed", "cancelled"].includes(t.status)).slice(0, 15).map((t) =>
              tokenRow(t, <>
                {t.status === "waiting" && (
                  <Button size="sm" onClick={() => patch(`/hospital/tokens/${t.token_id}`,
                    { status: "called" }, "Patient called", reload)}>Call</Button>)}
                {["called", "in_consultation"].includes(t.status) && (
                  <Button size="sm" variant="outline" onClick={() => patch(`/hospital/tokens/${t.token_id}`,
                    { status: "completed" }, "Token completed", reload)}>Done</Button>)}
              </>))}
          </Panel>
          <div className="grid items-start gap-5 lg:grid-cols-2">{emergencyPanel}{admissionsPanel("Admitted now")}</div>
        </>
      )}

      {home === "nurse" && (
        <>
          <div className="grid grid-cols-2 gap-3 lg:grid-cols-4 lg:gap-4">
            <Kpi label="Admitted patients" icon={BedDouble} value={c.admitted || 0}
              sub={`${c.beds_available || 0} beds available`} />
            <Kpi label="Medicines due" icon={Syringe} value={c.mar_due || 0} sub="Scheduled, not given yet" />
            <Kpi label="Emergency waiting" icon={Siren} value={c.emergency_waiting || 0}
              sub={`${c.emergency_red || 0} red triage`} />
            <Kpi label="OPD waiting" icon={ClipboardList} value={c.tokens_waiting || 0}
              sub="Vitals before consultation" />
          </div>
          <div className="flex flex-wrap gap-2">
            <Button onClick={() => go("nursing")}><HeartPulse className="w-4 h-4 mr-1" /> Nursing</Button>
            <Button variant="outline" onClick={() => go("opd")}>Record vitals (OPD)</Button>
            <Button variant="outline" onClick={() => go("patient", { view: "history" })}>Patient</Button>
          </div>
          <Panel title="Medicines due (MAR)" icon={Syringe}>
            {!(data.mar_due || []).length && <Empty text="No medicines scheduled right now." />}
            {(data.mar_due || []).slice(0, 12).map((m) => (
              <Row key={m.mar_id} title={`${m.medicine} · ${m.patient_name || ""}`}
                sub={[m.dose || "", m.route || "",
                      m.scheduled_at ? fmtDT(m.scheduled_at) : ""].filter(Boolean).join(" · ")}
                right={<>
                  <Button size="sm" onClick={() => patch(`/hospital/nursing/mar/${m.mar_id}`,
                    { status: "given" }, "Medicine given", reload)}>Given</Button>
                  <Button size="sm" variant="outline" onClick={() => patch(`/hospital/nursing/mar/${m.mar_id}`,
                    { status: "missed" }, "Marked missed", reload)}>Missed</Button>
                </>} />
            ))}
          </Panel>
          <div className="grid items-start gap-5 lg:grid-cols-2">
            {admissionsPanel("My ward patients")}
            <Panel title="Latest shift handovers" icon={ScrollText}
              action={<Button size="sm" variant="outline" onClick={() => go("nursing")}>Open nursing</Button>}>
              {!(data.handovers || []).length && <Empty text="No handovers recorded yet." />}
              {(data.handovers || []).map((h) => (
                <Row key={h.handover_id} title={`${title(h.shift)} shift handover`}
                  sub={`${h.notes || ""} · ${fmtDT(h.created_at)}`} />
              ))}
            </Panel>
          </div>
          {emergencyPanel}
        </>
      )}

      {home === "doctor" && (
        <>
          <div className="grid grid-cols-2 gap-3 lg:grid-cols-4 lg:gap-4">
            <Kpi label="OPD waiting" icon={ClipboardList} value={c.tokens_waiting || 0}
              sub={`${c.tokens_in_consultation || 0} in consultation · ${c.tokens_completed || 0} done`} />
            <Kpi label="Admitted (rounds)" icon={BedDouble} value={c.admitted || 0}
              sub={`${c.beds_available || 0} beds available`} />
            <Kpi label="Emergency waiting" icon={Siren} value={c.emergency_waiting || 0}
              sub={`${c.emergency_red || 0} red triage`} />
            <Kpi label="Reports ready today" icon={FlaskConical}
              value={(data.lab_reported_today || []).length}
              sub={`${c.lab_pending || 0} lab · ${c.radiology_pending || 0} radiology pending`} />
          </div>
          <div className="flex flex-wrap gap-2">
            <Button onClick={() => go("opd")}><Stethoscope className="w-4 h-4 mr-1" /> Start OPD</Button>
            <Button variant="outline" onClick={() => go("patient", { view: "history" })}>Patient</Button>
            <Button variant="outline" onClick={() => go("ot")}>OT list</Button>
                      </div>
          <div className="grid items-start gap-5 lg:grid-cols-2">
            <Panel title="OPD queue today" icon={ClipboardList}>
              {!(data.tokens || []).filter((t) => !["completed", "cancelled"].includes(t.status)).length &&
                <Empty text="OPD queue is clear." />}
              {(data.tokens || []).filter((t) => !["completed", "cancelled"].includes(t.status)).slice(0, 12).map((t) =>
                tokenRow(t, t.status === "waiting" || t.status === "called" ? (
                  <Button size="sm" onClick={() => go("opd", { patient: t.patient_id, pname: t.patient_name || "", uhid: t.uhid || "", token: String(t.token_number ?? ""), token_id: t.token_id || "", dept: t.department || "", doctor: t.doctor_name || "" })}>Consult</Button>) : null))}
            </Panel>
            {admissionsPanel("Rounds — admitted patients")}
          </div>
          <div className="grid items-start gap-5 lg:grid-cols-2">
            <Panel title="Lab reports ready today" icon={FlaskConical}
              action={<Button size="sm" variant="outline" onClick={() => go("lab")}>Open lab</Button>}>
              {!(data.lab_reported_today || []).length && <Empty text="No reports completed today yet." />}
              {(data.lab_reported_today || []).slice(0, 8).map((o) => (
                <Row key={o.order_id} title={`${o.test_name} · ${o.patient_name || ""}`}
                  sub={o.result || fmtDT(o.created_at)}
                  right={<>
                    <StatusBadge status={o.status} />
                    {o.patient_id && <Button size="sm" variant="outline" onClick={() => journey(o.patient_id)}>Timeline</Button>}
                  </>} />
              ))}
            </Panel>
            {emergencyPanel}
          </div>
          {(data.ot_today || []).length > 0 && (
            <Panel title="OT scheduled" icon={Scissors}
              action={<Button size="sm" variant="outline" onClick={() => go("ot")}>Open OT</Button>}>
              {(data.ot_today || []).slice(0, 8).map((o) => (
                <Row key={o.ot_id} title={`${o.procedure} · ${o.patient_name || ""}`}
                  sub={[o.surgeon || "", o.ot_room || "", fmtDT(o.scheduled_at)].filter(Boolean).join(" · ")}
                  right={<StatusBadge status={o.status} />} />
              ))}
            </Panel>
          )}
        </>
      )}

      {home === "billing" && (
        <>
          <div className="grid grid-cols-2 gap-3 lg:grid-cols-4 lg:gap-4">
            <Kpi label="Collections today" icon={IndianRupee}
              value={formatINR(data.collections_today?.total || 0)}
              sub={`${data.collections_today?.receipts || 0} receipts`} />
            <Kpi label="Total dues (admitted)" icon={Wallet} value={formatINR(data.dues_total || 0)}
              sub={`${(data.dues || []).length} patients with balance`} />
            <Kpi label="Admitted now" icon={BedDouble} value={c.admitted || 0}
              sub={`${c.beds_available || 0} beds available`} />
            <Kpi label="Insurance claims open" icon={ShieldCheck} value={(data.claims_open || []).length}
              sub="Pre-auth / query / submitted" />
          </div>
          <div className="flex flex-wrap gap-2">
            <Button onClick={() => go("billing")}><Receipt className="w-4 h-4 mr-1" /> Open billing</Button>
            <Button variant="outline" onClick={() => go("insurance")}>Insurance / TPA</Button>
            <Button variant="outline" onClick={() => go("patient", { view: "history" })}>Patient</Button>
            <Button variant="outline" onClick={() => go("mis")}>MIS reports</Button>
          </div>
          <Panel title="Dues — admitted patients with balance" icon={Wallet}>
            {!(data.dues || []).length && <Empty text="No dues. Every admitted bill is covered." />}
            {(data.dues || []).map((d) => (
              <Row key={d.admission_id}
                title={`${d.patient_name || "Patient"}${d.bed_label ? ` · Bed ${d.bed_label}` : ""}`}
                sub={[d.uhid || "", `${d.days} day(s)`,
                      `Total ${formatINR(d.total)} · Paid ${formatINR(d.paid)}`].filter(Boolean).join(" · ")}
                right={<>
                  <span className="font-semibold text-red-600">{formatINR(d.balance)} due</span>
                  {d.patient_id && <Button size="sm" variant="outline" onClick={() => journey(d.patient_id)}>Timeline</Button>}
                  <Button size="sm" onClick={() => go("billing", { bill: "dues", patient: d.patient_id || "", pname: d.patient_name || "", uhid: d.uhid || "" })}>Collect</Button>
                </>} />
            ))}
          </Panel>
          <div className="grid items-start gap-5 lg:grid-cols-2">
            <Panel title="Collections today by mode" icon={IndianRupee}>
              <AmountList value={data.collections_today?.by_mode} empty="No collections today yet." />
            </Panel>
            <Panel title="Insurance claims needing action" icon={ShieldCheck}
              action={<Button size="sm" variant="outline" onClick={() => go("insurance")}>Open insurance</Button>}>
              {!(data.claims_open || []).length && <Empty text="No open claims." />}
              {(data.claims_open || []).slice(0, 8).map((cl) => (
                <Row key={cl.claim_id} title={`${cl.patient_name || "Patient"} · ${cl.insurer || ""}`}
                  sub={fmtDT(cl.created_at)} right={<StatusBadge status={cl.status} />} />
              ))}
            </Panel>
          </div>
        </>
      )}

      {home === "pharmacy" && (
        <>
          <div className="grid grid-cols-2 lg:grid-cols-3 gap-3">
            <Kpi label="Prescriptions today" icon={Pill} value={c.prescriptions_today || 0} />
            <Kpi label="Admitted patients" icon={BedDouble} value={c.admitted || 0} />
            <Kpi label="Medicines due (MAR)" icon={Syringe} value={c.mar_due || 0} />
          </div>
          <div className="flex flex-wrap gap-2">
            <Link to="/pharmacy"><Button><Pill className="w-4 h-4 mr-1" /> Open pharmacy</Button></Link>
            <Button variant="outline" onClick={() => go("inventory")}>Inventory</Button>
            <Button variant="outline" onClick={() => go("patient", { view: "history" })}>Patient</Button>
          </div>
          <Panel title="Today's prescriptions" icon={Pill}>
            {!(data.prescriptions_today || []).length && <Empty text="No prescriptions today yet." />}
            {(data.prescriptions_today || []).slice(0, 12).map((rx) => (
              <Row key={rx.prescription_id} title={rx.patient_name || "Patient"}
                sub={[(rx.medicines || []).map((m) => m.name).filter(Boolean).join(", "),
                      rx.doctor_name || "", fmtDT(rx.created_at)].filter(Boolean).join(" · ")}
                right={rx.patient_id
                  ? <Button size="sm" variant="outline" onClick={() => journey(rx.patient_id)}>Timeline</Button>
                  : null} />
            ))}
          </Panel>
        </>
      )}

      {home === "lab" && (
        <>
          <div className="grid grid-cols-2 lg:grid-cols-3 gap-3">
            <Kpi label="Lab pending" icon={FlaskConical} value={c.lab_pending || 0} />
            <Kpi label="Radiology pending" icon={Scan} value={c.radiology_pending || 0} />
            <Kpi label="Reports done today" icon={CheckCircle2}
              value={(data.lab_reported_today || []).length} />
          </div>
          <div className="flex flex-wrap gap-2">
            <Button onClick={() => go("lab")}><FlaskConical className="w-4 h-4 mr-1" /> Lab worklist</Button>
            <Button variant="outline" onClick={() => go("radiology")}>Radiology</Button>
            <Button variant="outline" onClick={() => go("patient", { view: "history" })}>Patient</Button>
          </div>
          <div className="grid items-start gap-5 lg:grid-cols-2">
            <Panel title="Lab pending" icon={FlaskConical}>
              {!(data.lab_pending || []).length && <Empty text="Lab worklist is clear." />}
              {(data.lab_pending || []).slice(0, 12).map((o) => (
                <Row key={o.order_id} title={`${o.test_name} · ${o.patient_name || ""}`}
                  sub={fmtDT(o.created_at)}
                  right={<>
                    <StatusBadge status={o.status} />
                    {o.patient_id && <Button size="sm" variant="outline" onClick={() => journey(o.patient_id)}>Timeline</Button>}
                  </>} />
              ))}
            </Panel>
            <Panel title="Radiology pending" icon={Scan}>
              {!(data.radiology_pending || []).length && <Empty text="Radiology worklist is clear." />}
              {(data.radiology_pending || []).slice(0, 12).map((o) => (
                <Row key={o.order_id} title={`${o.test_name} · ${o.patient_name || ""}`}
                  sub={[o.modality || "", fmtDT(o.created_at)].filter(Boolean).join(" · ")}
                  right={<>
                    <StatusBadge status={o.status} />
                    {o.patient_id && <Button size="sm" variant="outline" onClick={() => journey(o.patient_id)}>Timeline</Button>}
                  </>} />
              ))}
            </Panel>
          </div>
        </>
      )}
      <Panel title="Start here" icon={LayoutDashboard}>
        <div className="grid grid-cols-2 lg:grid-cols-4 gap-2">
          {onQuickNew && (
            <Button className="h-12 text-base" data-testid="dashboard-new-patient" onClick={onQuickNew}>New patient</Button>
          )}
          <Button variant="outline" className="h-12 text-base" onClick={() => go("patient", { view: "find" })}>Find patient</Button>
          {[["opd", "OPD"], ["emergency", "Emergency"], ["ipd", "Admit"],
            ["billing", "Billing"], ["lab", "Lab"], ["pharmacy", "Pharmacy"]]
            .filter(([id]) => !canTab || canTab(id))
            .map(([id, label]) => (
              <Button key={id} variant="outline" className="h-12 text-base" onClick={() => go(id)}>{label}</Button>
            ))}
        </div>
      </Panel>
    </div>
  );
}

/* -------------------------------------------------------------- front office */

function FrontOfficeTab({ go, onPatient, onDone }) {
  const [mode, setMode] = useState("new"); // new | existing
  const [form, set, setForm] = useFormState({
    patient_id: "", name: "", age: "", gender: "", phone: "", dob: "", blood_group: "",
    address: "", city: "", abha_id: "", aadhar_number: "", attendant_name: "", attendant_phone: "",
    emergency_contact: "", referral_type: "self", referral_name: "",
    registration_type: "walk_in", department: "", doctor_name: "",
    issue_token: true, notify_whatsapp: true,
  });
  const [dept, setDept] = useFormState({ name: "", code: "" });
  const [tokenStatus, setTokenStatus] = useState("");
  const [result, setResult] = useState(null);
  const [emr, setEmr] = useState(null);
  const [emrLoading, setEmrLoading] = useState(false);

  const { data, loading, reload } = useLoad(async () => {
    const [tokens, departments] = await settled([
      getItems("/hospital/tokens", tokenStatus ? { status: tokenStatus } : {}),
      getItems("/hospital/departments"),
    ]);
    return { tokens: tokens || [], departments: departments || [] };
  }, [tokenStatus]);

  const register = async () => {
    const _aad = String(form.aadhar_number || "").replace(/\D/g, "");
    if (mode === "new" && _aad && _aad.length !== 12) {
      toast.error("Aadhaar must be 12 digits"); return;
    }
    const body = {
      registration_type: form.registration_type, department: opt(form.department),
      doctor_name: opt(form.doctor_name), issue_token: !!form.issue_token,
      notify_whatsapp: !!form.issue_token && !!form.notify_whatsapp,
      attendant_name: opt(form.attendant_name), attendant_phone: opt(form.attendant_phone),
      emergency_contact: opt(form.emergency_contact),
      referral_type: form.referral_type, referral_name: opt(form.referral_name),
      ...(mode === "existing"
        ? { patient_id: form.patient_id }
        : {
            name: form.name.trim(), phone: opt(form.phone), age: num(form.age),
            gender: opt(form.gender), dob: opt(form.dob), blood_group: opt(form.blood_group),
            address: opt(form.address), city: opt(form.city), abha_id: opt(form.abha_id),
            aadhar_number: opt(String(form.aadhar_number || "").replace(/\D/g, "")),
          }),
    };
    const data2 = await post("/hospital/registrations", body,
      form.issue_token ? "Patient registered & token issued" : "Patient registered", reload);
    if (data2) {
      setResult(data2);
      if (onPatient && data2.patient) {
        onPatient(data2.patient, {
          token_number: data2.token?.token_number, token_id: data2.token?.token_id,
          department: data2.token?.department || form.department,
          doctor_name: data2.token?.doctor_name || form.doctor_name,
        });
      }
      setForm((f) => ({ ...f, patient_id: "", name: "", phone: "", abha_id: "", aadhar_number: "" }));
    }
  };
  const openEmr = async (patient_id) => {
    if (!patient_id) return;
    setEmrLoading(true);
    try {
      setEmr(await getData(`/hospital/patients/${patient_id}/emr`));
    } catch (e) {
      toast.error(errMsg(e, "Could not load patient record"));
    } finally { setEmrLoading(false); }
  };
  const tokenAction = (t, status) =>
    patch(`/hospital/tokens/${idOf(t, "token_id")}`, { status }, `Token ${title(status)}`, reload);

  const submitLabel = form.issue_token ? "Register & get token" : "Register patient";
  const resultPatientId = result?.patient?.patient_id || result?.patient_id;
  const stepCls = "text-xs font-semibold uppercase tracking-wide text-blue-700 pt-2";

  return (
    <div className="space-y-4" data-testid="hospital-front-office-tab">
      <div className="grid items-start gap-5 lg:grid-cols-2">
        <Panel title="Registration" icon={UserPlus}>
          <div className="grid grid-cols-2 gap-2" role="group" aria-label="Patient type">
            {[["new", "New patient", "First visit — create UHID"],
              ["existing", "Existing patient", "Already has a UHID"]].map(([id, label, sub]) => (
              <button key={id} type="button" data-testid={`register-mode-${id}`}
                onClick={() => { setMode(id); setResult(null); }}
                className={`rounded-lg border p-3 text-left transition-colors ${
                  mode === id ? "border-blue-600 bg-blue-600 text-white" : "border-slate-200 bg-white hover:bg-blue-50"}`}>
                <div className="font-semibold">{label}</div>
                <div className={`text-xs ${mode === id ? "text-blue-100" : "text-slate-500"}`}>{sub}</div>
              </button>
            ))}
          </div>

          <div className={stepCls}>Step 1 · Patient details</div>
          {mode === "existing" ? (
            <>
              <PatientPicker label="Find existing patient"
                placeholder="Search by UHID, name or phone"
                value={form.patient_id}
                onChange={(id, pt) => { set("patient_id")(id); if (onPatient) onPatient(pt || null); }} />
              <p className="text-xs text-slate-500">
                Type the UHID, name or phone number, then tap the patient. No match? Switch to
                “New patient” above.
              </p>
            </>
          ) : (
            <div className="grid grid-cols-2 gap-2">
              <F label="Full name *" value={form.name} onChange={set("name")} />
              <F label="Phone" value={form.phone} onChange={set("phone")} />
              <F label="Age" type="number" value={form.age} onChange={set("age")} />
              <Sel label="Gender" value={form.gender} onChange={set("gender")}
                options={["male", "female", "other"]} />
            </div>
          )}
          <details className="rounded-lg border border-slate-200 bg-white px-3 py-2">
            <summary className="text-sm font-medium text-slate-600 cursor-pointer">More details (optional)</summary>
            <div className="grid grid-cols-2 gap-2 pt-3">
              {mode === "new" && (<>
              <F label="Date of birth" type="date" value={form.dob} onChange={set("dob")} />
              <Sel label="Blood group" value={form.blood_group} onChange={set("blood_group")}
                options={["A+", "A-", "B+", "B-", "AB+", "AB-", "O+", "O-"]} />
              <F label="Address" value={form.address} onChange={set("address")} />
              <F label="City" value={form.city} onChange={set("city")} />
              <F label="ABHA ID" value={form.abha_id} onChange={set("abha_id")} />
              <F label="Aadhaar number (optional)" value={form.aadhar_number}
                onChange={(v) => set("aadhar_number")(String(v).replace(/\D/g, "").slice(0, 12).replace(/(\d{4})(?=\d)/g, "$1 "))}
                placeholder="1234 5678 9012" />
              </>)}
            <F label="Attendant name" value={form.attendant_name} onChange={set("attendant_name")} />
            <F label="Attendant phone" value={form.attendant_phone} onChange={set("attendant_phone")} />
            <F label="Emergency contact" value={form.emergency_contact} onChange={set("emergency_contact")} />
            <Sel label="Referred by" value={form.referral_type} onChange={set("referral_type")}
              options={[{ value: "self", label: "Self / walk-in" }, { value: "doctor", label: "Doctor" },
                { value: "asha", label: "ASHA worker" }, { value: "runner", label: "Runner" },
                { value: "other", label: "Other" }]} />
            {form.referral_type !== "self" && (
              <F label="Referral name" value={form.referral_name} onChange={set("referral_name")}
                className="col-span-2" />
            )}
            </div>
          </details>

          <div className={stepCls}>Step 2 · Visit &amp; token</div>
          <div className="grid grid-cols-2 gap-2">
            <Sel label="Registration type" value={form.registration_type} onChange={set("registration_type")}
              options={["walk_in", "appointment", "emergency"]} />
            {(data?.departments || []).length ? (
              <Sel label="Department" value={form.department} onChange={set("department")}
                options={(data.departments).filter((d) => d.is_active !== false).map((d) => ({ value: d.name, label: d.code ? `${d.name} (${d.code})` : d.name }))} />
            ) : (
              <F label="Department" value={form.department} onChange={set("department")} />
            )}
            <F label="Doctor" value={form.doctor_name} onChange={set("doctor_name")} className="col-span-2" />
          </div>
          <Check label="Give OPD token"
            checked={form.issue_token} onChange={set("issue_token")} />
          {form.issue_token && (
            <Check label="Send token on WhatsApp" checked={form.notify_whatsapp} onChange={set("notify_whatsapp")} />
          )}
          <Button className="w-full" data-testid="register-submit"
            disabled={mode === "existing" ? !form.patient_id : !form.name.trim()} onClick={register}>
            {submitLabel}
          </Button>

          {result && (
            <div className="border border-emerald-200 bg-emerald-50 rounded-lg p-3 text-sm space-y-2"
              data-testid="registration-result">
              <div className={stepCls}>Step 3 · Done</div>
              <div className="font-semibold">
                {result.duplicate_reused
                  ? "Existing patient found — same UHID reused (no duplicate created)"
                  : result.is_new_patient
                    ? "New patient created"
                    : "Existing patient found"}
                {result.patient?.name ? ` · ${result.patient.name}` : ""}
              </div>
              {result.patient?.uhid && (
                <div className="text-2xl font-bold text-blue-700">UHID {result.patient.uhid}</div>
              )}
              {result.patient?.aadhar_number && (
                <div className="text-slate-600">Aadhaar {String(result.patient.aadhar_number).replace(/(\d{4})(?=\d)/g, "$1 ")}</div>
              )}
              <div className="text-slate-600">
                {result.token
                  ? <>Token <strong>{result.token.token_number ?? result.token.token ?? ""}</strong>
                      {result.token.department ? ` · ${result.token.department}` : ""}
                      {result.token.doctor_name ? ` · ${result.token.doctor_name}` : ""}</>
                  : "No token issued — registered only."}
              </div>
              <PatientActionScreen
                patient={{ ...(result.patient || {}), patient_id: resultPatientId,
                  token_number: result.token?.token_number, department: result.token?.department }}
                go={go} onDone={() => { setResult(null); if (onDone) onDone(); }} />
            </div>
          )}
          <div className="flex flex-wrap gap-2 pt-1">
            <Button variant="outline" size="sm"
              onClick={() => post("/hospital/patients/backfill-uhid", {}, "UHIDs generated for existing patients", reload)}>
              Generate UHIDs for old patients
            </Button>
          </div>
        </Panel>

        <Panel title="Token queue" icon={ClipboardList}
          action={<Button variant="ghost" size="sm" onClick={reload}><RefreshCw className="w-4 h-4" /></Button>}>
          <Sel label="Filter by status" value={tokenStatus} onChange={setTokenStatus} placeholder="All statuses"
            options={["waiting", "called", "in_consultation", "completed", "skipped", "cancelled"]} />
          {loading && !data ? <Spinner /> : !(data?.tokens || []).length ? (
            <Empty text="No tokens in queue. Register a patient to issue the first token." />
          ) : (
            <div className="space-y-2 max-h-[520px] overflow-y-auto">
              {data.tokens.map((t) => (
                <Row key={idOf(t, "token_id")}
                  title={`Token ${t.token_number ?? t.token ?? ""} · ${t.patient_name || t.name || "Patient"}`}
                  sub={[t.uhid && `UHID ${t.uhid}`, t.department, t.doctor_name, fmtDT(t.created_at)].filter(Boolean).join(" · ")}
                  right={<>
                    <StatusBadge status={t.status} />
                    {t.status === "waiting" && <Button size="sm" onClick={() => tokenAction(t, "called")}>Call</Button>}
                    {t.status === "called" && <Button size="sm" onClick={() => tokenAction(t, "in_consultation")}>Start consult</Button>}
                    {t.status === "in_consultation" && <Button size="sm" onClick={() => tokenAction(t, "completed")}>Complete</Button>}
                    {["waiting", "called"].includes(t.status) && (
                      <Button size="sm" variant="outline" onClick={() => tokenAction(t, "skipped")}>Skip</Button>
                    )}
                    {t.patient_id && (
                      <Button size="sm" variant="outline"
                        onClick={() => go("opd", { patient: t.patient_id, pname: t.patient_name || "", uhid: t.uhid || "",
                          token: t.token_number ?? "", token_id: t.token_id || "",
                          dept: t.department || "", doctor: t.doctor_name || "" })}>
                        OPD →
                      </Button>
                    )}
                    {t.patient_id && (
                      <Button size="sm" variant="ghost" title="WhatsApp token"
                        onClick={() => notifyWhatsApp(t.patient_id, "token", { token: String(t.token_number ?? ""), department: t.department || "" })}>
                        <MessageCircle className="w-4 h-4" />
                      </Button>
                    )}
                  </>} />
              ))}
            </div>
          )}
        </Panel>
      </div>

      <div className="grid items-start gap-5 lg:grid-cols-2">
        <Panel title="Patient record (EMR)" icon={ClipboardList}>
          <PatientPicker label="Search patient" value={emr?.patient?.patient_id || ""}
            onChange={(id) => openEmr(id)} />
          {emrLoading && <Spinner />}
          {emr?.patient && (
            <div className="space-y-3 text-sm">
              <div className="font-semibold">
                {emr.patient.name}
                <span className="text-slate-500 font-normal">
                  {emr.patient.uhid ? ` · UHID ${emr.patient.uhid}` : ""}
                  {emr.patient.abha_id ? ` · ABHA ${emr.patient.abha_id}` : ""}
                  {emr.patient.aadhar_number ? ` · Aadhaar ${String(emr.patient.aadhar_number).replace(/(\d{4})(?=\d)/g, "$1 ")}` : ""}
                  {emr.patient.phone ? ` · ${emr.patient.phone}` : ""}
                </span>
              </div>
              {[["Visits", emr.visits, (v) => v.diagnosis || v.chief_complaints || v.department],
                ["Prescriptions", emr.prescriptions, (v) => v.diagnosis || (v.items || []).map((i) => i.name).join(", ")],
                ["Admissions", emr.admissions, (v) => v.diagnosis || v.status],
                ["Lab orders", emr.lab_orders, (v) => `${v.test_name || "Test"} · ${title(v.status)}`],
                ["Radiology", emr.radiology_orders, (v) => `${v.modality || ""} ${v.test_name || ""} · ${title(v.status)}`],
                ["Invoices", emr.invoices, (v) => formatINR(v.total ?? v.amount ?? 0)],
              ].map(([label, list, describe]) => (
                <div key={label}>
                  <div className="text-xs font-semibold uppercase tracking-wide text-slate-500">
                    {label} ({(list || []).length})
                  </div>
                  {(list || []).slice(0, 5).map((v, i) => (
                    <div key={i} className="flex justify-between border-t py-1.5">
                      <span>{describe(v) || "—"}</span>
                      <span className="text-xs text-slate-400">{fmtD(v.created_at || v.admitted_at || v.date)}</span>
                    </div>
                  ))}
                  {!(list || []).length && <div className="text-xs text-slate-400 py-1">None</div>}
                </div>
              ))}
            </div>
          )}
        </Panel>

        <Panel title="Departments" icon={Building2}>
          <div className="flex gap-2">
            <F label="Department name" value={dept.name} onChange={setDept("name")} className="flex-1" />
            <F label="Code" value={dept.code} onChange={setDept("code")} className="w-28" />
            <div className="pt-5">
              <Button disabled={!dept.name.trim()}
                onClick={async () => {
                  const r = await post("/hospital/departments", { name: dept.name, code: opt(dept.code) }, "Department added", reload);
                  if (r) setDept("name")("");
                }}>Add</Button>
            </div>
          </div>
          {(data?.departments || []).length ? (
            <div className="flex flex-wrap gap-2">
              {data.departments.map((d) => (
                <Badge key={idOf(d, "department_id")} variant="outline">
                  {d.name}{d.code ? ` · ${d.code}` : ""}
                </Badge>
              ))}
            </div>
          ) : <Empty text="No departments yet — add OPD, Emergency, ICU etc." />}
        </Panel>
      </div>
    </div>
  );
}

/* ---------------------------------------------------------------------- OPD */

function OpdTab({ go, patientContext, onPatient }) {
  const [patientId, setPatientId] = useState(patientContext?.patient_id || "");
  const [savedConsult, setSavedConsult] = useState(false);
  const [showAdmit, setShowAdmit] = useState(false);
  const [admitBed, setAdmitBed] = useState("");
  const [admitDeposit, setAdmitDeposit] = useState("");
  const [lastDiagnosis, setLastDiagnosis] = useState("");
  const [vitals, setVitals] = useFormState({
    bp_systolic: "", bp_diastolic: "", pulse: "", temperature_f: "", spo2: "",
    weight_kg: "", height_cm: "", respiratory_rate: "", notes: "",
  });
  const [consult, setConsult, setConsultForm] = useFormState({
    department: patientContext?.department || "", chief_complaints: "", diagnosis: "", diagnosis_code: "", notes: "",
    lab_tests: "", radiology_tests: "", medicines: "", follow_up_date: "",
  });
  const { data, loading, reload } = useLoad(async () => {
    const [v, c, departments, board] = await settled([
      getItems("/hospital/opd/vitals", patientId ? { patient_id: patientId } : {}),
      getItems("/hospital/opd/consultations", patientId ? { patient_id: patientId } : {}),
      getItems("/hospital/departments"),
      getData("/hospital/bed-board"),
    ]);
    return { vitals: v || [], consultations: c || [], departments: departments || [], board: board || { wards: [], beds: [] } };
  }, [patientId]);

  const bmi = vitals.weight_kg && vitals.height_cm
    ? (Number(vitals.weight_kg) / Math.pow(Number(vitals.height_cm) / 100, 2)).toFixed(1) : null;

  const saveVitals = async () => {
    const body = { patient_id: patientId, notes: opt(vitals.notes) };
    ["bp_systolic", "bp_diastolic", "pulse", "temperature_f", "spo2", "weight_kg", "height_cm", "respiratory_rate"]
      .forEach((k) => { body[k] = num(vitals[k]); });
    await post("/hospital/opd/vitals", body, "Vitals recorded", reload);
  };
  const saveConsult = async () => {
    const medicines = String(consult.medicines || "").split("\n").map((l) => l.trim()).filter(Boolean)
      .map((line) => {
        const [name, dosage, frequency, duration] = line.split("|").map((x) => (x || "").trim());
        return { name, dosage: opt(dosage), frequency: opt(frequency), duration: opt(duration) };
      });
    const r = await post("/hospital/opd/consultations", {
      patient_id: patientId, department: opt(consult.department),
      chief_complaints: opt(consult.chief_complaints), diagnosis: opt(consult.diagnosis),
      diagnosis_code: opt(consult.diagnosis_code), notes: opt(consult.notes),
      lab_tests: parseList(consult.lab_tests), radiology_tests: parseList(consult.radiology_tests),
      medicines, follow_up_date: opt(consult.follow_up_date),
    }, "Consultation saved — lab/radiology orders & e-prescription created", reload);
    if (r) { setSavedConsult(true); setLastDiagnosis(consult.diagnosis || ""); setConsultForm((f) => ({ ...f, chief_complaints: "", diagnosis: "", notes: "", lab_tests: "", radiology_tests: "", medicines: "" })); }
  };

  const availableBeds = (data?.board?.beds || []).filter((b) => b.status === "available" && b.is_active !== false);
  const wardNameOf = (id) => (data?.board?.wards || []).find((w) => w.ward_id === id)?.name;
  const admitToIpd = async () => {
    const r = await post("/hospital/admissions", {
      patient_id: patientId, bed_id: admitBed,
      diagnosis: opt(consult.diagnosis || lastDiagnosis), department: opt(consult.department),
      consultant: opt(patientContext?.doctor_name), deposit: Number(admitDeposit || 0),
    }, "Admitted to IPD", reload);
    if (r) { setShowAdmit(false); go("ipd"); }
  };

  return (
    <div className="space-y-4" data-testid="hospital-opd-tab">
      <Panel title="OPD patient" icon={Stethoscope}>
        <PatientPicker value={patientId} initialPatient={patientContext}
          onChange={(id, pt) => { setPatientId(id); if (onPatient) onPatient(pt || null); }} />
        {!patientId && <p className="text-xs text-slate-500">Pick a patient (register at Front Office first if new), then record vitals and consultation.</p>}
        {savedConsult && patientId && (
          <div className="border border-emerald-200 bg-emerald-50 rounded-lg p-3">
            <PatientActionScreen patient={patientContext?.patient_id === patientId ? patientContext : { patient_id: patientId }}
              heading="Consultation saved — what next?" go={go}
              onDone={() => { setSavedConsult(false); setPatientId(""); if (onPatient) onPatient(null); go("patient", { clearPatient: true, view: "new" }); }} />
          </div>
        )}
      </Panel>
      <div className="grid items-start gap-5 lg:grid-cols-2">
        <Panel title="Vitals" icon={Activity}>
          <div className="grid grid-cols-3 gap-2">
            <F label="BP systolic" type="number" value={vitals.bp_systolic} onChange={setVitals("bp_systolic")} />
            <F label="BP diastolic" type="number" value={vitals.bp_diastolic} onChange={setVitals("bp_diastolic")} />
            <F label="Pulse /min" type="number" value={vitals.pulse} onChange={setVitals("pulse")} />
            <F label="Temp °F" type="number" step="0.1" value={vitals.temperature_f} onChange={setVitals("temperature_f")} />
            <F label="SpO2 %" type="number" value={vitals.spo2} onChange={setVitals("spo2")} />
            <F label="Resp. rate" type="number" value={vitals.respiratory_rate} onChange={setVitals("respiratory_rate")} />
            <F label="Weight kg" type="number" step="0.1" value={vitals.weight_kg} onChange={setVitals("weight_kg")} />
            <F label="Height cm" type="number" value={vitals.height_cm} onChange={setVitals("height_cm")} />
            <Field label="BMI"><div className="h-10 flex items-center font-semibold">{bmi || "—"}</div></Field>
          </div>
          <F label="Notes" value={vitals.notes} onChange={setVitals("notes")} />
          <Button disabled={!patientId} onClick={saveVitals}>Record vitals</Button>
          {loading && !data ? <Spinner /> : (data?.vitals || []).slice(0, 5).map((v, i) => (
            <Row key={idOf(v, "vitals_id") || i}
              title={v.patient_name || "Vitals"}
              sub={[v.bp_systolic && `BP ${v.bp_systolic}/${v.bp_diastolic || "—"}`,
                v.pulse && `Pulse ${v.pulse}`, v.temperature_f && `${v.temperature_f}°F`,
                v.spo2 && `SpO2 ${v.spo2}%`, fmtDT(v.created_at)].filter(Boolean).join(" · ")} />
          ))}
          {data && !data.vitals.length && <Empty text="No vitals recorded yet." />}
        </Panel>

        <Panel title="Consultation" icon={ClipboardList}>
          {(data?.departments || []).length ? (
            <Sel label="Department" value={consult.department} onChange={setConsult("department")}
              options={data.departments.filter((d) => d.is_active !== false).map((d) => ({ value: d.name, label: d.name }))} />
          ) : <F label="Department" value={consult.department} onChange={setConsult("department")} />}
          <Area label="Chief complaints" rows={2} value={consult.chief_complaints} onChange={setConsult("chief_complaints")} />
          <div className="grid grid-cols-3 gap-2">
            <F label="Diagnosis" value={consult.diagnosis} onChange={setConsult("diagnosis")} className="col-span-2" />
            <F label="ICD code" value={consult.diagnosis_code} onChange={setConsult("diagnosis_code")} />
          </div>
          <Area label="Clinical notes" rows={2} value={consult.notes} onChange={setConsult("notes")} />
          <div className="grid grid-cols-2 gap-2">
            <F label="Lab tests (comma separated)" value={consult.lab_tests} onChange={setConsult("lab_tests")} placeholder="CBC, LFT" />
            <F label="Radiology (comma separated)" value={consult.radiology_tests} onChange={setConsult("radiology_tests")} placeholder="Chest X-ray" />
          </div>
          <Area label="Medicines — one per line: name | dosage | frequency | duration" rows={3}
            value={consult.medicines} onChange={setConsult("medicines")}
            placeholder={"Paracetamol 500mg | 1 tab | BD | 5 days"} />
          <F label="Follow-up date" type="date" value={consult.follow_up_date} onChange={setConsult("follow_up_date")} />
          <Button className="w-full" disabled={!patientId} onClick={saveConsult}>
            Save consultation &amp; create orders
          </Button>
          <Button className="w-full" variant="outline" disabled={!patientId}
            onClick={() => setShowAdmit((x) => !x)}>
            <BedDouble className="w-4 h-4 mr-1" /> Admit to IPD →
          </Button>
          {showAdmit && patientId && (
            <div className="border border-cyan-200 bg-cyan-50 rounded-lg p-3 space-y-2">
              <p className="text-sm font-semibold">Admit this patient to IPD</p>
              <p className="text-xs text-slate-500">
                Patient, diagnosis{consult.diagnosis || lastDiagnosis ? ` (${consult.diagnosis || lastDiagnosis})` : ""} and department carry over — just pick a bed.
              </p>
              <Sel label="Available bed" value={admitBed} onChange={setAdmitBed}
                placeholder={availableBeds.length ? "Select available bed" : "No beds available"}
                options={availableBeds.map((b) => ({
                  value: b.bed_id,
                  label: `${b.label}${wardNameOf(b.ward_id) ? ` · ${wardNameOf(b.ward_id)}` : ""} · ${formatINR(b.daily_rate)}/day`,
                }))} />
              <F label="Deposit ₹ (optional)" type="number" value={admitDeposit} onChange={setAdmitDeposit} />
              <Button className="w-full" disabled={!admitBed} onClick={admitToIpd}>
                Admit now
              </Button>
            </div>
          )}
        </Panel>
      </div>
      <Panel title="Recent consultations" icon={Stethoscope}>
        {loading && !data ? <Spinner /> : !(data?.consultations || []).length ? (
          <Empty text="No consultations yet." />
        ) : data.consultations.slice(0, 15).map((c, i) => (
          <Row key={idOf(c, "consultation_id") || i}
            title={`${c.patient_name || "Patient"}${c.diagnosis ? ` · ${c.diagnosis}` : ""}`}
            sub={[c.department, c.chief_complaints, c.follow_up_date && `Follow-up ${fmtD(c.follow_up_date)}`,
              fmtDT(c.created_at)].filter(Boolean).join(" · ")} />
        ))}
      </Panel>
    </div>
  );
}

/* --------------------------------------------------------- IPD bill (shared) */

function BillPanel({ admissionId, patientId, onChanged }) {
  const [bill, setBill] = useState(null);
  const [loading, setLoading] = useState(false);
  const [item, setItem, setItemForm] = useFormState({
    description: "", category: "", quantity: "1", unit_price: "", gst_pct: "", tariff_id: "",
  });
  const [deposit, setDeposit] = useFormState({ amount: "", mode: "cash" });
  const [payRows, setPayRows] = useState([{ mode: "cash", amount: "", ref: "" }]);
  const [discount, setDiscount] = useFormState({ amount: "", percent: "", reason: "" });
  const [refund, setRefund] = useFormState({ amount: "", mode: "cash", reason: "" });
  const { data: tariffs } = useLoad(() => getItems("/hospital/tariffs"));
  const { data: packages } = useLoad(() => getItems("/hospital/packages"));
  const [packageId, setPackageId] = useState("");

  const loadBill = useCallback(async () => {
    if (!admissionId) { setBill(null); return; }
    setLoading(true);
    try {
      const data = await getData(`/hospital/admissions/${admissionId}/bill`);
      setBill({ ...data, admission_id: data.admission_id || admissionId });
    } catch (e) {
      toast.error(errMsg(e, "Could not load bill"));
    } finally { setLoading(false); }
  }, [admissionId]);
  useEffect(() => { loadBill(); }, [loadBill]);
  const refresh = async () => { await loadBill(); if (onChanged) onChanged(); };

  if (!admissionId) return <Empty text="Select an admission to view its IPD bill." />;
  if (loading && !bill) return <Spinner />;
  if (!bill) return <Empty text="Bill unavailable." />;

  const pickTariff = (tariff_id) => {
    const t = (tariffs || []).find((x) => idOf(x, "tariff_id") === tariff_id);
    setItemForm((f) => ({
      ...f, tariff_id,
      description: t?.name || f.description,
      unit_price: t?.price ?? f.unit_price,
      gst_pct: t?.gst_pct ?? f.gst_pct,
      category: t?.category || f.category,
    }));
  };
  const payTotal = payRows.reduce((s, r) => s + Number(r.amount || 0), 0);

  return (
    <div className="space-y-4" data-testid="ipd-bill-panel">
      <div className="grid grid-cols-2 sm:grid-cols-4 gap-3 text-sm">
        {[["Days", bill.days ?? "—"], ["Bed charge", formatINR(bill.bed_charge)],
          ["Items", formatINR(bill.items_total)], ["GST", formatINR(bill.gst_total)],
          ["Discount", formatINR(bill.discount)], ["Total", formatINR(bill.total)],
          ["Paid (deposits + payments)", formatINR(bill.paid)],
          ["Refunds", formatINR(Array.isArray(bill.refunds)
            ? bill.refunds.reduce((s, r) => s + Number(r.amount || 0), 0) : bill.refunds || 0)],
        ].map(([label, value]) => (
          <div key={label}><div className="text-xs text-slate-500">{label}</div><strong>{value}</strong></div>
        ))}
        <div>
          <div className="text-xs text-slate-500">Balance due</div>
          <strong className={bill.balance > 0 ? "text-red-600" : "text-emerald-700"}>{formatINR(bill.balance)}</strong>
          {bill.refund_due > 0 && <div className="text-xs text-amber-700">Refund due {formatINR(bill.refund_due)}</div>}
        </div>
      </div>
      {(bill.bed_segments || []).length > 0 && (
        <div className="text-xs text-slate-500 space-y-1">
          {bill.bed_segments.map((seg, i) => (
            <div key={i} className="flex justify-between border-t pt-1.5">
              <span>Bed {seg.bed_label || ""} · {seg.days} day(s) × {formatINR(seg.daily_rate)}</span>
              <span>{formatINR(seg.amount)}</span>
            </div>
          ))}
        </div>
      )}

      {(bill.items || []).map((i, idx) => (
        <div key={i.item_id || idx} className="flex justify-between text-sm border-t pt-2">
          <span>{i.description} × {i.quantity}{i.gst_pct ? ` · GST ${i.gst_pct}%` : ""}</span>
          <span>{formatINR(Number(i.quantity || 1) * Number(i.unit_price || 0))}</span>
        </div>
      ))}
      {[...(bill.deposits || []).map((d) => ({ ...d, kind: "Deposit" })),
        ...(bill.payments || []).map((p) => ({ ...p, kind: "Payment" })),
        ...(Array.isArray(bill.refunds) ? bill.refunds.map((r) => ({ ...r, kind: "Refund" })) : []),
      ].map((p, idx) => (
        <div key={idx} className="flex justify-between text-xs text-slate-500 border-t pt-1.5">
          <span>{p.kind} · {title(p.mode || "cash")}{p.ref ? ` · ${p.ref}` : ""} · {fmtDT(p.created_at)}</span>
          <span>{formatINR(p.amount)}</span>
        </div>
      ))}

      <div className="border-t pt-3 space-y-2">
        <div className="text-sm font-semibold">Add charge</div>
        {(tariffs || []).length > 0 && (
          <Sel label="From tariff (optional)" value={item.tariff_id} onChange={pickTariff}
            placeholder="Select tariff item"
            options={tariffs.filter((t) => t.is_active !== false).map((t) => ({
              value: idOf(t, "tariff_id"),
              label: `${t.name} · ${formatINR(t.price)}${t.category ? ` · ${t.category}` : ""}`,
            }))} />
        )}
        <div className="grid grid-cols-2 sm:grid-cols-5 gap-2">
          <F label="Description" value={item.description} onChange={setItem("description")} className="sm:col-span-2" />
          <F label="Category" value={item.category} onChange={setItem("category")} />
          <F label="Qty" type="number" value={item.quantity} onChange={setItem("quantity")} />
          <F label="₹ price" type="number" value={item.unit_price} onChange={setItem("unit_price")} />
          <F label="GST %" type="number" value={item.gst_pct} onChange={setItem("gst_pct")} />
        </div>
        {(packages || []).filter((x) => x.is_active !== false).length > 0 && (
          <div className="flex gap-2 items-end">
            <Sel label="Apply package" value={packageId} onChange={setPackageId} className="flex-1"
              placeholder="Select package"
              options={(packages || []).filter((x) => x.is_active !== false).map((x) => ({
                value: idOf(x, "package_id"), label: `${x.name} · ${formatINR(x.price)}`,
              }))} />
            <Button size="sm" variant="outline" disabled={!packageId}
              onClick={async () => {
                const r = await post(`/hospital/admissions/${admissionId}/apply-package?package_id=${encodeURIComponent(packageId)}`, {}, "Package applied", refresh);
                if (r) setPackageId("");
              }}>Apply</Button>
          </div>
        )}
        <Button size="sm" disabled={!item.description.trim()}
          onClick={async () => {
            const r = await post(`/hospital/admissions/${admissionId}/bill-items`, {
              description: item.description, category: opt(item.category),
              quantity: Number(item.quantity || 1), unit_price: Number(item.unit_price || 0),
              gst_pct: num(item.gst_pct), tariff_id: opt(item.tariff_id),
            }, "Item added", refresh);
            if (r) setItemForm({ description: "", category: "", quantity: "1", unit_price: "", gst_pct: "", tariff_id: "" });
          }}>Add item</Button>
      </div>

      <div className="grid md:grid-cols-2 gap-4 border-t pt-3">
        <div className="space-y-2">
          <div className="text-sm font-semibold">Deposit</div>
          <div className="flex gap-2">
            <F label="Amount ₹" type="number" value={deposit.amount} onChange={setDeposit("amount")} className="flex-1" />
            <Sel label="Mode" value={deposit.mode} onChange={setDeposit("mode")}
              options={["cash", "upi", "card", "bank_transfer"]} className="w-36" />
          </div>
          <Button size="sm" variant="outline" disabled={!Number(deposit.amount)}
            onClick={() => post(`/hospital/admissions/${admissionId}/deposits`,
              { amount: Number(deposit.amount), mode: deposit.mode }, "Deposit recorded", refresh)}>
            Record deposit
          </Button>
        </div>
        <div className="space-y-2">
          <div className="text-sm font-semibold">Collect payment (split allowed)</div>
          {payRows.map((row, i) => (
            <div key={i} className="flex gap-2">
              <Sel label={i === 0 ? "Mode" : ""} value={row.mode} className="w-36"
                onChange={(v) => setPayRows((rows) => rows.map((r, j) => (j === i ? { ...r, mode: v } : r)))}
                options={["cash", "upi", "card", "bank_transfer", "insurance"]} />
              <F label={i === 0 ? "Amount ₹" : ""} type="number" value={row.amount} className="flex-1"
                onChange={(v) => setPayRows((rows) => rows.map((r, j) => (j === i ? { ...r, amount: v } : r)))} />
              <F label={i === 0 ? "Ref" : ""} value={row.ref} className="w-28"
                onChange={(v) => setPayRows((rows) => rows.map((r, j) => (j === i ? { ...r, ref: v } : r)))} />
            </div>
          ))}
          <div className="flex gap-2">
            <Button size="sm" variant="ghost"
              onClick={() => setPayRows((rows) => [...rows, { mode: "upi", amount: "", ref: "" }])}>
              + Split row
            </Button>
            <Button size="sm" disabled={!payTotal}
              onClick={() => post(`/hospital/admissions/${admissionId}/payments`, {
                payments: payRows.filter((r) => Number(r.amount) > 0)
                  .map((r) => ({ mode: r.mode, amount: Number(r.amount), ref: opt(r.ref) })),
              }, `Payment of ${formatINR(payTotal)} recorded`, refresh)}>
              Collect {payTotal ? formatINR(payTotal) : ""}
            </Button>
          </div>
        </div>
        <div className="space-y-2">
          <div className="text-sm font-semibold">Discount</div>
          <div className="flex gap-2">
            <F label="Amount ₹" type="number" value={discount.amount} onChange={setDiscount("amount")} />
            <F label="or %" type="number" value={discount.percent} onChange={setDiscount("percent")} />
            <F label="Reason" value={discount.reason} onChange={setDiscount("reason")} className="flex-1" />
          </div>
          <Button size="sm" variant="outline" disabled={!Number(discount.amount) && !Number(discount.percent)}
            onClick={() => post(`/hospital/admissions/${admissionId}/discount`, {
              amount: num(discount.amount), percent: num(discount.percent), reason: opt(discount.reason),
            }, "Discount applied", refresh)}>Apply discount</Button>
        </div>
        <div className="space-y-2">
          <div className="text-sm font-semibold">Refund</div>
          <div className="flex gap-2">
            <F label="Amount ₹" type="number" value={refund.amount} onChange={setRefund("amount")} />
            <Sel label="Mode" value={refund.mode} onChange={setRefund("mode")}
              options={["cash", "upi", "card", "bank_transfer"]} className="w-36" />
            <F label="Reason" value={refund.reason} onChange={setRefund("reason")} className="flex-1" />
          </div>
          <Button size="sm" variant="outline" disabled={!Number(refund.amount)}
            onClick={() => post(`/hospital/admissions/${admissionId}/refunds`, {
              amount: Number(refund.amount), mode: refund.mode, reason: opt(refund.reason),
            }, "Refund recorded", refresh)}>Record refund</Button>
        </div>
      </div>

      <div className="flex flex-wrap gap-2 border-t pt-3">
        <Button size="sm" onClick={async () => {
          const r = await post(`/hospital/admissions/${admissionId}/finalize-bill`, {}, "Bill finalised", refresh);
          const inv = r?.invoice;
          if (inv) toast.success(`Invoice ${inv.invoice_number || inv.number || inv.invoice_id || ""} generated`.trim());
        }}>
          Finalise bill
        </Button>
        {(patientId || bill.patient_id) && (
          <Button size="sm" variant="outline"
            onClick={() => notifyWhatsApp(patientId || bill.patient_id, "bill_due")}>
            <MessageCircle className="w-4 h-4 mr-1" /> WhatsApp bill due
          </Button>
        )}
        <Button size="sm" variant="ghost" onClick={loadBill}><RefreshCw className="w-4 h-4 mr-1" /> Reload bill</Button>
      </div>
    </div>
  );
}

/* ---------------------------------------------------------------------- IPD */

function IpdTab({ patientContext, onPatient }) {
  const [wardName, setWardName] = useState("");
  const [bed, setBed] = useFormState({ ward_id: "", label: "", daily_rate: "" });
  const [admit, setAdmit, setAdmitForm] = useFormState({
    patient_id: patientContext?.patient_id || "", bed_id: "", diagnosis: "",
    department: patientContext?.department || "", consultant: patientContext?.doctor_name || "", deposit: "",
  });
  const [billFor, setBillFor] = useState(null); // admission object
  const [summary, setSummary] = useState("");
  const [dischargeType, setDischargeType] = useState("discharge");

  const { data, loading, reload } = useLoad(async () => {
    const [board, admissions] = await settled([
      getData("/hospital/bed-board"),
      getItems("/hospital/admissions", { status: "admitted" }),
    ]);
    return {
      board: board || { wards: [], beds: [], summary: {} },
      admissions: admissions || [],
    };
  });
  if (loading && !data) return <Spinner />;
  const board = data?.board || { wards: [], beds: [], summary: {} };
  const admissions = data?.admissions || [];
  const available = board.beds.filter((b) => b.status === "available" && b.is_active !== false);
  const wardNameOf = (id) => board.wards.find((w) => w.ward_id === id)?.name;

  const steps = [
    { label: "Add your first ward", done: board.wards.length > 0 },
    { label: "Add beds with daily rate", done: board.beds.length > 0 },
    { label: "Admit your first patient", done: admissions.length > 0 },
    { label: "Take a deposit / open IPD bill", done: !!billFor },
    { label: "Discharge with summary", done: false },
  ];
  const doneCount = steps.filter((x) => x.done).length;

  return (
    <div className="space-y-4" data-testid="hospital-ipd-tab">
      <p className="text-sm text-slate-500">
        {board.summary.available || 0} available · {board.summary.occupied || 0} occupied · {admissions.length} admitted
      </p>
      {doneCount < 3 && (
        <Card className="border-blue-200" data-testid="hospital-onboarding-checklist">
          <CardHeader className="pb-2"><CardTitle className="text-base">Hospital setup · {doneCount}/{steps.length} done</CardTitle></CardHeader>
          <CardContent className="space-y-1.5">
            {steps.map((x) => (
              <div key={x.label} className="flex items-center gap-2 text-sm">
                <span className={x.done ? "text-emerald-600" : "text-slate-400"}>{x.done ? "✓" : "○"}</span>
                <span className={x.done ? "line-through text-slate-400" : "text-slate-700"}>{x.label}</span>
              </div>
            ))}
            <Button variant="outline" size="sm" className="mt-2" data-testid="hospital-replay-tour"
              onClick={() => window.dispatchEvent(new CustomEvent("hedesk:start-tour"))}>
              Take the 1-minute tour
            </Button>
          </CardContent>
        </Card>
      )}

      <div className="grid md:grid-cols-3 gap-4">
        <div data-tour="tour-ward">
          <Panel title="Add ward" icon={Building2}>
            <div className="flex gap-2">
              <Input placeholder="Ward name" value={wardName} onChange={(e) => setWardName(e.target.value)} />
              <Button disabled={!wardName.trim()}
                onClick={async () => {
                  const r = await post("/hospital/wards", { name: wardName }, "Ward added", reload);
                  if (r) setWardName("");
                }}>Add</Button>
            </div>
          </Panel>
        </div>
        <div data-tour="tour-bed">
          <Panel title="Add bed" icon={BedDouble}>
            <Sel label="Ward" value={bed.ward_id} onChange={setBed("ward_id")} placeholder="Select ward"
              options={board.wards.map((w) => ({ value: w.ward_id, label: w.name }))} />
            <div className="flex gap-2">
              <F label="Bed label" value={bed.label} onChange={setBed("label")} className="flex-1" />
              <F label="₹/day" type="number" value={bed.daily_rate} onChange={setBed("daily_rate")} className="w-28" />
            </div>
            <Button disabled={!bed.ward_id || !bed.label.trim()}
              onClick={() => post("/hospital/beds",
                { ward_id: bed.ward_id, label: bed.label, daily_rate: Number(bed.daily_rate || 0) },
                "Bed added", reload)}>Add bed</Button>
          </Panel>
        </div>
        <div data-tour="tour-admit">
          <Panel title="Admit patient" icon={UserPlus}>
            <PatientPicker value={admit.patient_id} initialPatient={patientContext}
              onChange={(id, pt) => { setAdmit("patient_id")(id); if (onPatient) onPatient(pt || null); }} />
            <Sel label="Available bed" value={admit.bed_id} onChange={setAdmit("bed_id")}
              placeholder="Select available bed"
              options={available.map((b) => ({
                value: b.bed_id,
                label: `${b.label}${wardNameOf(b.ward_id) ? ` · ${wardNameOf(b.ward_id)}` : ""} · ${formatINR(b.daily_rate)}/day`,
              }))} />
            <div className="grid grid-cols-2 gap-2">
              <F label="Diagnosis" value={admit.diagnosis} onChange={setAdmit("diagnosis")} />
              <F label="Department" value={admit.department} onChange={setAdmit("department")} />
              <F label="Consultant" value={admit.consultant} onChange={setAdmit("consultant")} />
              <F label="Deposit ₹" type="number" value={admit.deposit} onChange={setAdmit("deposit")} />
            </div>
            <Button className="w-full" disabled={!admit.patient_id || !admit.bed_id}
              onClick={async () => {
                const r = await post("/hospital/admissions", {
                  patient_id: admit.patient_id, bed_id: admit.bed_id,
                  diagnosis: opt(admit.diagnosis), department: opt(admit.department),
                  consultant: opt(admit.consultant), deposit: Number(admit.deposit || 0),
                }, "Patient admitted", reload);
                if (r) setAdmitForm({ patient_id: "", bed_id: "", diagnosis: "", department: "", consultant: "", deposit: "" });
              }}>Admit</Button>
          </Panel>
        </div>
      </div>

      <Panel title="Bed board" icon={BedDouble}>
        {board.beds.length ? (
          <div className="grid grid-cols-2 sm:grid-cols-4 lg:grid-cols-6 gap-3">
            {board.beds.map((b) => (
              <div key={b.bed_id}
                className={`border rounded-lg p-3 ${b.status === "available" ? "border-emerald-200" : b.status === "occupied" ? "border-blue-300" : "border-amber-200"}`}>
                <div className="font-semibold text-sm">{b.label}</div>
                <div className="text-xs text-slate-500">
                  {[wardNameOf(b.ward_id), b.bed_type, `${formatINR(b.daily_rate)}/day`].filter(Boolean).join(" · ")}
                </div>
                {b.patient_name && <div className="text-xs mt-1">{b.patient_name}</div>}
                <div className="mt-2"><StatusBadge status={b.status} /></div>
                {b.is_active === false && <div className="text-xs text-slate-400 mt-1">Inactive</div>}
                {["cleaning", "maintenance", "blocked"].includes(b.status) && b.is_active !== false && (
                  <Button size="sm" variant="outline" className="mt-2"
                    onClick={() => patch(`/hospital/beds/${b.bed_id}/status`, { status: "available" }, "Bed marked available", reload)}>
                    Mark available
                  </Button>
                )}
              </div>
            ))}
          </div>
        ) : <Empty text="No beds yet — add a ward, then beds." />}
      </Panel>

      <Panel title="Currently admitted" icon={Users}>
        <div data-tour="tour-admissions" className="space-y-2">
          {admissions.map((a) => (
            <Row key={a.admission_id}
              title={a.patient_name || "Patient"}
              sub={[a.diagnosis, a.department, a.consultant && `Dr ${a.consultant}`,
                a.bed_label && `Bed ${a.bed_label}`, `admitted ${fmtDT(a.admitted_at)}`].filter(Boolean).join(" · ")}
              right={<>
                <Button size="sm" variant="outline" onClick={() => setBillFor(a)}>IPD bill</Button>
                <select className="border rounded-md h-9 px-2 text-sm bg-white" defaultValue=""
                  onChange={(e) => {
                    if (e.target.value)
                      post(`/hospital/admissions/${a.admission_id}/transfer`, { bed_id: e.target.value }, "Transferred", reload);
                  }}>
                  <option value="">Transfer to…</option>
                  {available.map((b) => <option key={b.bed_id} value={b.bed_id}>{b.label}</option>)}
                </select>
                <Button size="sm" variant="outline"
                  onClick={async () => {
                    const r = await post(`/hospital/admissions/${a.admission_id}/discharge`,
                      { discharge_type: dischargeType, summary }, "Discharged", reload);
                    if (r && a.patient_id) notifyWhatsApp(a.patient_id, "discharge");
                  }}>Discharge</Button>
              </>} />
          ))}
          {!admissions.length && <Empty text="No active admissions." />}
        </div>
        {admissions.length > 0 && (
          <div className="grid sm:grid-cols-3 gap-2">
            <Sel label="Discharge type" value={dischargeType} onChange={setDischargeType}
              options={["discharge", "lama", "referral", "death"]} />
            <F label="Discharge summary (used when you tap Discharge)" value={summary}
              onChange={setSummary} className="sm:col-span-2" />
          </div>
        )}
      </Panel>

      {billFor && (
        <Panel title={`IPD bill · ${billFor.patient_name || ""}`} icon={Receipt}
          action={<Button variant="ghost" size="sm" onClick={() => setBillFor(null)}>Close</Button>}>
          <BillPanel admissionId={billFor.admission_id} patientId={billFor.patient_id} onChanged={reload} />
        </Panel>
      )}
    </div>
  );
}

/* ------------------------------------------------------------------ nursing */

function NursingTab() {
  const [admissionId, setAdmissionId] = useState("");
  const [note, setNote] = useFormState({ note: "", bp: "", pulse: "", spo2: "", temperature_f: "" });
  const [mar, setMar] = useFormState({ medicine: "", dose: "", route: "oral", scheduled_at: "", notes: "" });
  const [fluid, setFluid] = useFormState({ intake_ml: "", output_ml: "", notes: "" });
  const [round, setRound] = useFormState({ doctor_name: "", notes: "", plan: "" });
  const [handover, setHandover] = useFormState({ ward_id: "", shift: "morning", patient_count: "", notes: "" });

  const { data, loading, reload } = useLoad(async () => {
    const [notes, mars, handovers, fluids, rounds, board] = await settled([
      getItems("/hospital/nursing/notes"), getItems("/hospital/nursing/mar"),
      getItems("/hospital/nursing/handovers"), getItems("/hospital/nursing/fluid"),
      getItems("/hospital/nursing/rounds"), getData("/hospital/bed-board"),
    ]);
    return {
      notes: notes || [], mar: mars || [], handovers: handovers || [],
      fluid: fluids || [], rounds: rounds || [], wards: board?.wards || [],
    };
  });
  const mine = (list) => (admissionId ? list.filter((x) => !x.admission_id || x.admission_id === admissionId) : list);
  const needAdmission = !admissionId;

  return (
    <div className="space-y-4" data-testid="hospital-nursing-tab">
      <Panel title="Nursing station" icon={HeartPulse}>
        <AdmissionPicker value={admissionId} onChange={setAdmissionId} />
        {needAdmission && <p className="text-xs text-slate-500">Select an admitted patient for notes, MAR, fluids and rounds. Shift handover works without one.</p>}
      </Panel>
      {loading && !data ? <Spinner /> : (
        <div className="grid items-start gap-5 lg:grid-cols-2">
          <Panel title="Nursing notes & vitals" icon={ClipboardList}>
            <Area label="Note" rows={2} value={note.note} onChange={setNote("note")} />
            <div className="grid grid-cols-4 gap-2">
              <F label="BP" value={note.bp} onChange={setNote("bp")} placeholder="120/80" />
              <F label="Pulse" type="number" value={note.pulse} onChange={setNote("pulse")} />
              <F label="SpO2 %" type="number" value={note.spo2} onChange={setNote("spo2")} />
              <F label="Temp °F" type="number" step="0.1" value={note.temperature_f} onChange={setNote("temperature_f")} />
            </div>
            <Button size="sm" disabled={needAdmission || !note.note.trim()}
              onClick={() => post("/hospital/nursing/notes", {
                admission_id: admissionId, note: note.note,
                vitals: { bp: opt(note.bp), pulse: num(note.pulse), spo2: num(note.spo2), temperature_f: num(note.temperature_f) },
              }, "Nursing note saved", reload)}>Save note</Button>
            {mine(data?.notes || []).slice(0, 8).map((n, i) => (
              <Row key={idOf(n, "note_id") || i} title={n.patient_name || n.note}
                sub={[n.patient_name ? n.note : null,
                  n.vitals && Object.entries(n.vitals).filter(([, v]) => v != null && v !== "")
                    .map(([k, v]) => `${title(k)} ${v}`).join(" · "),
                  fmtDT(n.created_at)].filter(Boolean).join(" · ")} />
            ))}
            {data && !mine(data.notes).length && <Empty text="No nursing notes yet." />}
          </Panel>

          <Panel title="Medication administration (MAR)" icon={Syringe}>
            <div className="grid grid-cols-2 gap-2">
              <F label="Medicine" value={mar.medicine} onChange={setMar("medicine")} />
              <F label="Dose" value={mar.dose} onChange={setMar("dose")} placeholder="500mg" />
              <Sel label="Route" value={mar.route} onChange={setMar("route")}
                options={["oral", "iv", "im", "sc", "inhalation", "topical", "other"]} />
              <F label="Scheduled at" type="datetime-local" value={mar.scheduled_at} onChange={setMar("scheduled_at")} />
            </div>
            <Button size="sm" disabled={needAdmission || !mar.medicine.trim()}
              onClick={() => post("/hospital/nursing/mar", {
                admission_id: admissionId, medicine: mar.medicine, dose: opt(mar.dose),
                route: mar.route, scheduled_at: opt(mar.scheduled_at), status: "scheduled",
                notes: opt(mar.notes),
              }, "Medicine scheduled", reload)}>Schedule medicine</Button>
            {mine(data?.mar || []).slice(0, 10).map((m, i) => (
              <Row key={idOf(m, "mar_id") || i}
                title={`${m.medicine}${m.dose ? ` ${m.dose}` : ""}${m.patient_name ? ` · ${m.patient_name}` : ""}`}
                sub={[m.route && title(m.route), m.scheduled_at && fmtDT(m.scheduled_at)].filter(Boolean).join(" · ")}
                right={<>
                  <StatusBadge status={m.status} />
                  {m.status === "scheduled" && <>
                    <Button size="sm" onClick={() => patch(`/hospital/nursing/mar/${idOf(m, "mar_id")}`, { status: "given" }, "Marked given", reload)}>Given</Button>
                    <Button size="sm" variant="outline" onClick={() => patch(`/hospital/nursing/mar/${idOf(m, "mar_id")}`, { status: "missed" }, "Marked missed", reload)}>Missed</Button>
                  </>}
                </>} />
            ))}
            {data && !mine(data.mar).length && <Empty text="No medicines scheduled." />}
          </Panel>

          <Panel title="Fluid balance" icon={Droplets}>
            <div className="grid grid-cols-2 gap-2">
              <F label="Intake ml" type="number" value={fluid.intake_ml} onChange={setFluid("intake_ml")} />
              <F label="Output ml" type="number" value={fluid.output_ml} onChange={setFluid("output_ml")} />
            </div>
            <F label="Notes" value={fluid.notes} onChange={setFluid("notes")} />
            <Button size="sm" disabled={needAdmission}
              onClick={() => post("/hospital/nursing/fluid", {
                admission_id: admissionId, intake_ml: num(fluid.intake_ml),
                output_ml: num(fluid.output_ml), notes: opt(fluid.notes),
              }, "Fluid chart updated", reload)}>Record fluids</Button>
            {mine(data?.fluid || []).slice(0, 8).map((f, i) => (
              <Row key={idOf(f, "fluid_id") || i}
                title={`In ${f.intake_ml ?? 0} ml · Out ${f.output_ml ?? 0} ml · Balance ${Number(f.intake_ml || 0) - Number(f.output_ml || 0)} ml`}
                sub={[f.patient_name, f.notes, fmtDT(f.created_at)].filter(Boolean).join(" · ")} />
            ))}
            {data && !mine(data.fluid).length && <Empty text="No fluid entries yet." />}
          </Panel>

          <Panel title="Doctor rounds" icon={Stethoscope}>
            <F label="Doctor" value={round.doctor_name} onChange={setRound("doctor_name")} />
            <Area label="Round notes" rows={2} value={round.notes} onChange={setRound("notes")} />
            <F label="Plan" value={round.plan} onChange={setRound("plan")} />
            <Button size="sm" disabled={needAdmission || !String(round.notes || "").trim()}
              onClick={() => post("/hospital/nursing/rounds", {
                admission_id: admissionId, doctor_name: opt(round.doctor_name),
                notes: opt(round.notes), plan: opt(round.plan),
              }, "Round recorded", reload)}>Record round</Button>
            {mine(data?.rounds || []).slice(0, 8).map((r, i) => (
              <Row key={idOf(r, "round_id") || i}
                title={`${r.doctor_name ? `Dr ${r.doctor_name}` : "Round"}${r.patient_name ? ` · ${r.patient_name}` : ""}`}
                sub={[r.notes, r.plan && `Plan: ${r.plan}`, fmtDT(r.created_at)].filter(Boolean).join(" · ")} />
            ))}
            {data && !mine(data.rounds).length && <Empty text="No rounds recorded." />}
          </Panel>

          <Panel title="Shift handover" icon={Users} className="lg:col-span-2">
            <div className="grid sm:grid-cols-4 gap-2">
              <Sel label="Ward" value={handover.ward_id} onChange={setHandover("ward_id")} placeholder="Select ward"
                options={(data?.wards || []).map((w) => ({ value: w.ward_id, label: w.name }))} />
              <Sel label="Shift" value={handover.shift} onChange={setHandover("shift")}
                options={["morning", "evening", "night"]} />
              <F label="Patient count" type="number" value={handover.patient_count} onChange={setHandover("patient_count")} />
              <F label="Handover notes" value={handover.notes} onChange={setHandover("notes")} />
            </div>
            <Button size="sm" disabled={!String(handover.notes || "").trim()}
              onClick={() => post("/hospital/nursing/handovers", {
                ward_id: opt(handover.ward_id), shift: handover.shift,
                patient_count: num(handover.patient_count), notes: opt(handover.notes),
              }, "Handover saved", reload)}>Save handover</Button>
            {(data?.handovers || []).slice(0, 8).map((h, i) => (
              <Row key={idOf(h, "handover_id") || i}
                title={`${title(h.shift || "shift")} shift${h.ward_name ? ` · ${h.ward_name}` : ""}`}
                sub={[h.patient_count != null && `${h.patient_count} patients`, h.notes, fmtDT(h.created_at)]
                  .filter(Boolean).join(" · ")} />
            ))}
            {data && !data.handovers.length && <Empty text="No handovers yet." />}
          </Panel>
        </div>
      )}
    </div>
  );
}

/* ---------------------------------------------------------------- emergency */

function EmergencyTab({ patientContext }) {
  const [form, set, setForm] = useFormState({
    patient_name: patientContext?.name || "", phone: patientContext?.phone || "", triage: "yellow", complaint: "", vitals: "",
    mlc: false, unknown_patient: false,
  });
  const [admitFor, setAdmitFor] = useState(null);
  const [admit, setAdmit] = useFormState({ bed_id: "", consultant: "", department: "", diagnosis: "", deposit: "" });

  const { data, loading, reload } = useLoad(async () => {
    const [cases, board] = await settled([getItems("/hospital/emergency"), getData("/hospital/bed-board")]);
    return { cases: cases || [], beds: (board?.beds || []).filter((b) => b.status === "available") };
  });

  return (
    <div className="space-y-4" data-testid="hospital-emergency-tab">
      <div className="grid lg:grid-cols-5 gap-4">
        <Panel title="Emergency triage" icon={Siren} className="lg:col-span-2">
          <div className="grid grid-cols-3 gap-2">
            {[["red", "Red · critical", "bg-red-600"], ["yellow", "Yellow · urgent", "bg-amber-500"],
              ["green", "Green · stable", "bg-emerald-600"]].map(([v, label, cls]) => (
              <button key={v} type="button" onClick={() => set("triage")(v)}
                className={`rounded-lg py-2 text-sm font-semibold text-white ${cls} ${form.triage === v ? "ring-2 ring-offset-2 ring-slate-700" : "opacity-60"}`}>
                {label}
              </button>
            ))}
          </div>
          <F label="Patient name" value={form.patient_name} onChange={set("patient_name")}
            placeholder={form.unknown_patient ? "Unknown" : "Patient name"} />
          <F label="Phone" value={form.phone} onChange={set("phone")} />
          <Area label="Complaint" rows={2} value={form.complaint} onChange={set("complaint")} />
          <F label="Vitals" value={form.vitals} onChange={set("vitals")} placeholder="BP, pulse, SpO2…" />
          <div className="flex gap-4">
            <Check label="MLC case" checked={form.mlc} onChange={set("mlc")} />
            <Check label="Unknown patient" checked={form.unknown_patient} onChange={set("unknown_patient")} />
          </div>
          <Button className="w-full bg-red-600 hover:bg-red-700"
            disabled={!form.unknown_patient && !form.patient_name.trim()}
            onClick={async () => {
              const r = await post("/hospital/emergency/triage", {
                patient_id: opt(patientContext?.patient_id),
                patient_name: form.unknown_patient ? opt(form.patient_name) || "Unknown" : form.patient_name,
                phone: opt(form.phone), triage: form.triage, complaint: opt(form.complaint),
                vitals: form.vitals.trim() ? { note: form.vitals.trim() } : undefined, mlc: !!form.mlc, unknown_patient: !!form.unknown_patient,
              }, "Emergency case registered", reload);
              if (r) setForm((f) => ({ ...f, patient_name: "", phone: "", complaint: "", vitals: "", mlc: false, unknown_patient: false }));
            }}>Register emergency</Button>
        </Panel>

        <Panel title="Emergency cases" icon={Activity} className="lg:col-span-3"
          action={<Button variant="ghost" size="sm" onClick={reload}><RefreshCw className="w-4 h-4" /></Button>}>
          {loading && !data ? <Spinner /> : !(data?.cases || []).length ? (
            <Empty text="No emergency cases." />
          ) : (
            <div className="space-y-2 max-h-[640px] overflow-y-auto">
              {data.cases.map((c) => {
                const cid = idOf(c, "triage_id", "emergency_id", "case_id");
                return (
                  <div key={cid}>
                    <Row title={`${c.patient_name || "Unknown"}${c.mlc ? " · MLC" : ""}`}
                      sub={[c.complaint, c.phone, typeof c.vitals === "string" ? c.vitals : c.vitals?.note, fmtDT(c.created_at)]
                        .filter(Boolean).join(" · ")}
                      right={<>
                        <StatusBadge status={c.triage} />
                        <StatusBadge status={c.status || "waiting"} />
                        <select className="border rounded-md h-9 px-2 text-sm bg-white" value=""
                          onChange={(e) => {
                            if (e.target.value)
                              patch(`/hospital/emergency/${cid}`, { status: e.target.value }, "Case updated", reload);
                          }}>
                          <option value="">Update status…</option>
                          {["waiting", "stabilising", "admitted", "discharged", "referred", "deceased"]
                            .map((s) => <option key={s} value={s}>{title(s)}</option>)}
                        </select>
                        {!["admitted", "discharged", "referred", "deceased"].includes(c.status) && (
                          <Button size="sm" variant="outline"
                            onClick={() => setAdmitFor(admitFor === cid ? null : cid)}>Admit</Button>
                        )}
                      </>} />
                    {admitFor === cid && (
                      <div className="border border-blue-200 rounded-lg p-3 mt-1 space-y-2 bg-blue-50/40">
                        <div className="grid sm:grid-cols-2 gap-2">
                          <Sel label="Bed" value={admit.bed_id} onChange={setAdmit("bed_id")} placeholder="Select available bed"
                            options={(data.beds || []).map((b) => ({ value: b.bed_id, label: `${b.label} · ${formatINR(b.daily_rate)}/day` }))} />
                          <F label="Consultant" value={admit.consultant} onChange={setAdmit("consultant")} />
                          <F label="Department" value={admit.department} onChange={setAdmit("department")} />
                          <F label="Diagnosis" value={admit.diagnosis} onChange={setAdmit("diagnosis")} />
                          <F label="Deposit ₹" type="number" value={admit.deposit} onChange={setAdmit("deposit")} />
                        </div>
                        <Button size="sm" disabled={!admit.bed_id}
                          onClick={async () => {
                            const r = await post(`/hospital/emergency/${cid}/admit`, {
                              bed_id: admit.bed_id, consultant: opt(admit.consultant),
                              department: opt(admit.department), diagnosis: opt(admit.diagnosis),
                              deposit: Number(admit.deposit || 0),
                            }, "Patient admitted from emergency", reload);
                            if (r) setAdmitFor(null);
                          }}>Admit to bed</Button>
                      </div>
                    )}
                  </div>
                );
              })}
            </div>
          )}
        </Panel>
      </div>
    </div>
  );
}

/* ----------------------------------------------------------------------- OT */

function OtTab() {
  const [form, set, setForm] = useFormState({
    patient_name: "", admission_id: "", procedure: "", surgeon: "", anesthetist: "",
    scheduled_at: "", ot_room: "", team: "",
  });
  const [selected, setSelected] = useState(null);
  const [update, setUpdate] = useFormState({
    status: "", anesthesia_notes: "", intraop_notes: "", implants: "", consumables: "",
  });
  const [checklist, setChecklist] = useState({ consent: false, site_marked: false, antibiotic: false, counts_correct: false });

  const { data, loading, reload } = useLoad(() => getItems("/hospital/ot/bookings"));
  const bookings = data || [];

  const openUpdate = (b) => {
    setSelected(b);
    setUpdate("status")(b.status || "scheduled");
    setUpdate("anesthesia_notes")(b.anesthesia_notes || "");
    setUpdate("intraop_notes")(b.intraop_notes || "");
    setUpdate("implants")((b.implants || []).join(", "));
    setUpdate("consumables")((b.consumables || []).join(", "));
    setChecklist({
      consent: !!b.checklist?.consent, site_marked: !!b.checklist?.site_marked,
      antibiotic: !!b.checklist?.antibiotic, counts_correct: !!b.checklist?.counts_correct,
    });
  };

  return (
    <div className="space-y-4" data-testid="hospital-ot-tab">
      <div className="grid items-start gap-5 lg:grid-cols-2">
        <Panel title="Book operation theatre" icon={Scissors}>
          <AdmissionPicker label="Admitted patient (optional)" value={form.admission_id}
            onChange={set("admission_id")} />
          <F label="Patient name" value={form.patient_name} onChange={set("patient_name")} />
          <F label="Procedure" value={form.procedure} onChange={set("procedure")} placeholder="e.g. LSCS, Appendicectomy" />
          <div className="grid grid-cols-2 gap-2">
            <F label="Surgeon" value={form.surgeon} onChange={set("surgeon")} />
            <F label="Anesthetist" value={form.anesthetist} onChange={set("anesthetist")} />
            <F label="Scheduled at" type="datetime-local" value={form.scheduled_at} onChange={set("scheduled_at")} />
            <F label="OT room" value={form.ot_room} onChange={set("ot_room")} placeholder="OT-1" />
          </div>
          <F label="Team (comma separated)" value={form.team} onChange={set("team")} />
          <Button className="w-full" disabled={!form.procedure.trim() || !form.patient_name.trim() || !form.scheduled_at}
            onClick={async () => {
              const r = await post("/hospital/ot/bookings", {
                patient_name: opt(form.patient_name), admission_id: opt(form.admission_id),
                procedure: form.procedure, surgeon: opt(form.surgeon),
                anesthetist: opt(form.anesthetist), scheduled_at: opt(form.scheduled_at),
                ot_room: opt(form.ot_room), team: parseList(form.team),
              }, "OT booked", reload);
              if (r) setForm((f) => ({ ...f, patient_name: "", procedure: "", team: "" }));
            }}>Book OT</Button>
        </Panel>

        <Panel title="OT schedule" icon={Scissors}
          action={<Button variant="ghost" size="sm" onClick={reload}><RefreshCw className="w-4 h-4" /></Button>}>
          {loading && !data ? <Spinner /> : !bookings.length ? (
            <Empty text="No OT bookings yet." />
          ) : (
            <div className="space-y-2 max-h-[560px] overflow-y-auto">
              {bookings.map((b) => (
                <Row key={idOf(b, "ot_id", "booking_id")}
                  title={`${b.procedure || "Procedure"} · ${b.patient_name || "Patient"}`}
                  sub={[b.surgeon && `Surgeon ${b.surgeon}`, b.anesthetist && `Anesthetist ${b.anesthetist}`,
                    b.ot_room, b.scheduled_at && fmtDT(b.scheduled_at)].filter(Boolean).join(" · ")}
                  right={<>
                    <StatusBadge status={b.status || "scheduled"} />
                    <Button size="sm" variant="outline" onClick={() => openUpdate(b)}>Update</Button>
                  </>} />
              ))}
            </div>
          )}
        </Panel>
      </div>

      {selected && (
        <Panel title={`OT record · ${selected.procedure || ""} · ${selected.patient_name || ""}`} icon={ClipboardList}
          action={<Button variant="ghost" size="sm" onClick={() => setSelected(null)}>Close</Button>}>
          <div className="grid sm:grid-cols-2 gap-3">
            <Sel label="Status" value={update.status} onChange={setUpdate("status")}
              options={["scheduled", "in_progress", "completed", "cancelled"]} />
            <div>
              <div className="text-xs font-medium text-slate-500 mb-1">Safety checklist</div>
              <div className="grid grid-cols-2">
                {[["consent", "Consent taken"], ["site_marked", "Site marked"],
                  ["antibiotic", "Antibiotic given"], ["counts_correct", "Counts correct"]].map(([k, label]) => (
                  <Check key={k} label={label} checked={checklist[k]}
                    onChange={(v) => setChecklist((c) => ({ ...c, [k]: v }))} />
                ))}
              </div>
            </div>
            <Area label="Anesthesia notes" rows={2} value={update.anesthesia_notes} onChange={setUpdate("anesthesia_notes")} />
            <Area label="Intra-op notes" rows={2} value={update.intraop_notes} onChange={setUpdate("intraop_notes")} />
            <F label="Implants (comma separated)" value={update.implants} onChange={setUpdate("implants")} />
            <F label="Consumables (comma separated)" value={update.consumables} onChange={setUpdate("consumables")} />
          </div>
          <Button size="sm"
            onClick={async () => {
              const r = await patch(`/hospital/ot/bookings/${idOf(selected, "ot_id", "booking_id")}`, {
                status: opt(update.status), anesthesia_notes: opt(update.anesthesia_notes),
                intraop_notes: opt(update.intraop_notes),
                implants: parseList(update.implants), consumables: parseList(update.consumables),
                checklist,
              }, "OT record updated", reload);
              if (r) setSelected(null);
            }}>Save OT record</Button>
        </Panel>
      )}
    </div>
  );
}

/* --------------------------------------------------------- lab & radiology */

function LabTab({ go, patientContext, onPatient }) {
  const [form, set] = useFormState({ patient_id: patientContext?.patient_id || "", admission_id: "", test_name: "", priority: "routine", notes: "" });
  const [ordered, setOrdered] = useState(false);
  const [statusFilter, setStatusFilter] = useState("");
  const [selected, setSelected] = useState(null);
  const [result, setResult] = useFormState({ status: "completed", result: "", parameters: "", signed_off_by: "", notify_whatsapp: true });

  const { data, loading, reload } = useLoad(
    () => getItems("/hospital/lab/orders", statusFilter ? { status: statusFilter } : {}),
    [statusFilter]
  );
  const orders = data || [];

  return (
    <div className="space-y-4" data-testid="hospital-lab-tab">
      <div className="grid items-start gap-5 lg:grid-cols-2">
        <Panel title="Order lab test" icon={FlaskConical}>
          <PatientPicker value={form.patient_id} initialPatient={patientContext}
            onChange={(id, pt) => { set("patient_id")(id); if (onPatient) onPatient(pt || null); }} />
          <AdmissionPicker label="Admission (if IPD, optional)" value={form.admission_id} onChange={set("admission_id")} />
          <F label="Test name" value={form.test_name} onChange={set("test_name")} placeholder="e.g. CBC, HbA1c, LFT" />
          <Sel label="Priority" value={form.priority} onChange={set("priority")} options={["routine", "urgent", "stat"]} />
          <F label="Notes" value={form.notes} onChange={set("notes")} />
          <Button className="w-full" disabled={!form.test_name.trim() || (!form.patient_id && !form.admission_id)}
            onClick={async () => {
              const r = await post("/hospital/lab/orders", {
                patient_id: opt(form.patient_id), admission_id: opt(form.admission_id),
                test_name: form.test_name, priority: form.priority, notes: opt(form.notes),
              }, "Lab test ordered", reload);
              if (r) setOrdered(true);
            }}>Order test</Button>
          {ordered && form.patient_id && (
            <div className="flex flex-wrap gap-2">
              <Button size="sm" variant="outline" onClick={() => go("billing", { bill: "lab_radio" })}>Lab billing</Button>
              <Button size="sm" variant="outline" onClick={() => go("patient", { view: "history" })}>Patient</Button>
              <Button size="sm" variant="ghost" onClick={() => setOrdered(false)}>Order another</Button>
            </div>
          )}
        </Panel>

        <Panel title="Lab orders" icon={FlaskConical}
          action={<Button variant="ghost" size="sm" onClick={reload}><RefreshCw className="w-4 h-4" /></Button>}>
          <Sel label="Filter by status" value={statusFilter} onChange={setStatusFilter} placeholder="All statuses"
            options={["ordered", "sample_collected", "processing", "completed", "critical", "cancelled"]} />
          {loading && !data ? <Spinner /> : !orders.length ? (
            <Empty text="No lab orders." />
          ) : (
            <div className="space-y-2 max-h-[560px] overflow-y-auto">
              {orders.map((o) => (
                <Row key={idOf(o, "order_id", "lab_order_id")}
                  title={`${o.test_name || "Test"} · ${o.patient_name || "Patient"}`}
                  sub={[o.priority && title(o.priority), o.result, fmtDT(o.created_at)].filter(Boolean).join(" · ")}
                  right={<>
                    <StatusBadge status={o.status || "ordered"} />
                    <Button size="sm" variant="outline" onClick={() => setSelected(o)}>Result</Button>
                    {o.patient_id && ["completed", "critical"].includes(o.status) && (
                      <Button size="sm" variant="ghost" title="WhatsApp report ready"
                        onClick={() => notifyWhatsApp(o.patient_id, "report_ready")}>
                        <MessageCircle className="w-4 h-4" />
                      </Button>
                    )}
                  </>}>
                  {(o.parameters || []).length > 0 && (
                    <div className="mt-1.5 space-y-0.5">
                      {o.parameters.map((p, i) => {
                        const abnormal = (p.ref_low != null && Number(p.value) < Number(p.ref_low)) ||
                          (p.ref_high != null && Number(p.value) > Number(p.ref_high));
                        return (
                          <div key={i} className={`text-xs ${abnormal ? "text-red-600 font-semibold" : "text-slate-600"}`}>
                            {p.name}: {p.value} {p.unit || ""}
                            {(p.ref_low != null || p.ref_high != null) && ` (ref ${p.ref_low ?? "—"}–${p.ref_high ?? "—"})`}
                          </div>
                        );
                      })}
                    </div>
                  )}
                </Row>
              ))}
            </div>
          )}
        </Panel>
      </div>

      {selected && (
        <Panel title={`Lab result · ${selected.test_name || ""} · ${selected.patient_name || ""}`} icon={ClipboardList}
          action={<Button variant="ghost" size="sm" onClick={() => setSelected(null)}>Close</Button>}>
          <div className="grid sm:grid-cols-2 gap-3">
            <Sel label="Status" value={result.status} onChange={setResult("status")}
              options={["ordered", "sample_collected", "processing", "completed", "critical", "cancelled"]} />
            <F label="Signed off by" value={result.signed_off_by} onChange={setResult("signed_off_by")} />
            <Area label="Result summary" rows={2} value={result.result} onChange={setResult("result")} />
            <Area label="Parameters — one per line: name | value | unit | ref low | ref high" rows={3}
              value={result.parameters} onChange={setResult("parameters")}
              placeholder={"Hemoglobin | 11.2 | g/dL | 13 | 17"} />
          </div>
          <Check label="Notify patient on WhatsApp when report is ready"
            checked={result.notify_whatsapp} onChange={setResult("notify_whatsapp")} />
          <div className="flex flex-wrap gap-2">
            {["sample_collected", "processing"].map((s) => (
              <Button key={s} size="sm" variant="outline"
                onClick={() => patch(`/hospital/lab/orders/${idOf(selected, "order_id", "lab_order_id")}`,
                  { status: s }, `Marked ${title(s)}`, reload)}>{title(s)}</Button>
            ))}
            <Button size="sm"
              onClick={async () => {
                const parameters = String(result.parameters || "").split("\n").map((l) => l.trim()).filter(Boolean)
                  .map((line) => {
                    const [name, value, unit, ref_low, ref_high] = line.split("|").map((x) => (x || "").trim());
                    return { name, value: opt(value), unit: opt(unit), ref_low: num(ref_low), ref_high: num(ref_high) };
                  });
                const r = await patch(`/hospital/lab/orders/${idOf(selected, "order_id", "lab_order_id")}`, {
                  status: result.status, result: opt(result.result), parameters,
                  signed_off_by: opt(result.signed_off_by), notify_whatsapp: !!result.notify_whatsapp,
                }, "Lab result saved", reload);
                if (r) setSelected(null);
              }}>Save result</Button>
          </div>
        </Panel>
      )}
    </div>
  );
}

function RadiologyTab({ go, patientContext, onPatient }) {
  const [form, set] = useFormState({
    patient_id: patientContext?.patient_id || "", admission_id: "", modality: "X-ray", test_name: "", priority: "routine", notes: "",
  });
  const [statusFilter, setStatusFilter] = useState("");
  const [selected, setSelected] = useState(null);
  const [report, setReport] = useFormState({ status: "reported", report: "", signed_off_by: "", notify_whatsapp: true });

  const { data, loading, reload } = useLoad(
    () => getItems("/hospital/radiology/orders", statusFilter ? { status: statusFilter } : {}),
    [statusFilter]
  );
  const orders = data || [];

  return (
    <div className="space-y-4" data-testid="hospital-radiology-tab">
      <div className="grid items-start gap-5 lg:grid-cols-2">
        <Panel title="Order imaging" icon={Scan}>
          <PatientPicker value={form.patient_id} initialPatient={patientContext}
            onChange={(id, pt) => { set("patient_id")(id); if (onPatient) onPatient(pt || null); }} />
          <AdmissionPicker label="Admission (if IPD, optional)" value={form.admission_id} onChange={set("admission_id")} />
          <div className="grid grid-cols-2 gap-2">
            <Sel label="Modality" value={form.modality} onChange={set("modality")}
              options={["X-ray", "CT", "MRI", "Ultrasound", "Other"]} />
            <Sel label="Priority" value={form.priority} onChange={set("priority")} options={["routine", "urgent", "stat"]} />
          </div>
          <F label="Study / test name" value={form.test_name} onChange={set("test_name")} placeholder="e.g. Chest PA, CT Head" />
          <F label="Notes" value={form.notes} onChange={set("notes")} />
          <Button className="w-full" disabled={!form.test_name.trim() || (!form.patient_id && !form.admission_id)}
            onClick={() => post("/hospital/radiology/orders", {
              patient_id: opt(form.patient_id), admission_id: opt(form.admission_id),
              modality: form.modality, test_name: form.test_name,
              priority: form.priority, notes: opt(form.notes),
            }, "Imaging ordered", reload)}>Order imaging</Button>
        </Panel>

        <Panel title="Radiology orders" icon={Scan}
          action={<Button variant="ghost" size="sm" onClick={reload}><RefreshCw className="w-4 h-4" /></Button>}>
          <Sel label="Filter by status" value={statusFilter} onChange={setStatusFilter} placeholder="All statuses"
            options={["ordered", "scheduled", "done", "reported", "cancelled"]} />
          {loading && !data ? <Spinner /> : !orders.length ? (
            <Empty text="No radiology orders." />
          ) : (
            <div className="space-y-2 max-h-[560px] overflow-y-auto">
              {orders.map((o) => (
                <Row key={idOf(o, "order_id", "radiology_order_id")}
                  title={`${o.modality || ""} ${o.test_name || ""} · ${o.patient_name || "Patient"}`}
                  sub={[o.report, fmtDT(o.created_at)].filter(Boolean).join(" · ")}
                  right={<>
                    <StatusBadge status={o.status || "scheduled"} />
                    <Button size="sm" variant="outline" onClick={() => setSelected(o)}>Report</Button>
                    {o.patient_id && o.status === "reported" && (
                      <Button size="sm" variant="ghost" title="WhatsApp report ready"
                        onClick={() => notifyWhatsApp(o.patient_id, "report_ready")}>
                        <MessageCircle className="w-4 h-4" />
                      </Button>
                    )}
                  </>} />
              ))}
            </div>
          )}
        </Panel>
      </div>

      {selected && (
        <Panel title={`Report · ${selected.modality || ""} ${selected.test_name || ""}`} icon={ClipboardList}
          action={<Button variant="ghost" size="sm" onClick={() => setSelected(null)}>Close</Button>}>
          <div className="grid sm:grid-cols-2 gap-3">
            <Sel label="Status" value={report.status} onChange={setReport("status")}
              options={["ordered", "scheduled", "done", "reported", "cancelled"]} />
            <F label="Signed off by (radiologist)" value={report.signed_off_by} onChange={setReport("signed_off_by")} />
          </div>
          <Area label="Report" rows={4} value={report.report} onChange={setReport("report")} />
          <Check label="Notify patient on WhatsApp when report is ready"
            checked={report.notify_whatsapp} onChange={setReport("notify_whatsapp")} />
          <Button size="sm"
            onClick={async () => {
              const r = await patch(`/hospital/radiology/orders/${idOf(selected, "order_id", "radiology_order_id")}`, {
                status: report.status, report: opt(report.report),
                signed_off_by: opt(report.signed_off_by), notify_whatsapp: !!report.notify_whatsapp,
              }, "Radiology report saved", reload);
              if (r) setSelected(null);
            }}>Save report</Button>
        </Panel>
      )}
    </div>
  );
}

/* ----------------------------------------------------------------- pharmacy */

function PharmacyTab() {
  const { data, loading, reload } = useLoad(() =>
    getItems("/pharmacy/prescriptions/pending", { days: 3 }));
  const pending = data || [];
  return (
    <div className="space-y-4" data-testid="hospital-pharmacy-tab">
      <Panel title="Pharmacy" icon={Pill}
        action={<Button variant="ghost" size="sm" onClick={reload}><RefreshCw className="w-4 h-4" /></Button>}>
        <p className="text-sm text-slate-600">
          {pending.length} prescription{pending.length === 1 ? "" : "s"} waiting to be dispensed.
          Stock, dispensing and pharmacy billing live in the Pharmacy module.
        </p>
        <Link to="/pharmacy">
          <Button><Pill className="w-4 h-4 mr-1" /> Open Pharmacy</Button>
        </Link>
      </Panel>
      <Panel title="Pending prescriptions" icon={ClipboardList}>
        {loading && !data ? <Spinner /> : !pending.length ? (
          <Empty text="No prescriptions waiting — OPD e-prescriptions appear here." />
        ) : pending.map((rx, i) => (
          <Row key={rx.prescription_id || i}
            title={rx.patient_name || "Patient"}
            sub={[rx.doctor_name, rx.date, rx.diagnosis].filter(Boolean).join(" · ")}
            right={<Link to="/pharmacy"><Button size="sm" variant="outline">Dispense</Button></Link>}>
            <div className="flex flex-wrap gap-1.5 mt-1.5">
              {(rx.items || []).map((it, idx) => (
                <Badge key={idx} variant="outline">
                  {it.name}{it.requested_quantity ? ` ×${it.requested_quantity}` : ""}
                </Badge>
              ))}
            </div>
          </Row>
        ))}
      </Panel>
    </div>
  );
}

/* ---------------------------------------------------------------- inventory */

function InventoryTab() {
  const [item, setItem] = useFormState({ name: "", category: "", unit: "units", reorder_level: "" });
  const [stock, setStock] = useFormState({ item_id: "", batch: "", expiry_date: "", quantity: "", store: "central" });
  const [issue, setIssue] = useFormState({ item_id: "", quantity: "", department: "", store: "central" });
  const [indent, setIndent] = useFormState({ department: "", item_id: "", quantity: "", status: "requested" });
  const [po, setPo] = useFormState({ supplier: "", status: "ordered" });
  const [poRows, setPoRows] = useState([{ item_id: "", quantity: "", unit_price: "" }]);
  const [grn, setGrn] = useFormState({ po_id: "", item_id: "", batch: "", expiry_date: "", quantity: "", store: "central" });

  const { data, loading, reload } = useLoad(async () => {
    const [items, stockRows, indents, pos, alerts] = await settled([
      getItems("/hospital/inventory/items"), getItems("/hospital/inventory/stock"),
      getItems("/hospital/inventory/indents"), getItems("/hospital/inventory/purchase-orders"),
      getData("/hospital/inventory/alerts"),
    ]);
    return {
      items: items || [], stock: stockRows || [], indents: indents || [],
      pos: pos || [], alerts: alerts || { low_stock: [], expiring: [] },
    };
  });
  const items = data?.items || [];
  const itemOptions = items.map((i) => ({ value: idOf(i, "item_id"), label: i.name }));
  const itemName = (id) => items.find((i) => idOf(i, "item_id") === id)?.name || "";

  return (
    <div className="space-y-4" data-testid="hospital-inventory-tab">
      {((data?.alerts?.low_stock || []).length > 0 || (data?.alerts?.expiring || []).length > 0) && (
        <Card className="border-amber-200 bg-amber-50/50">
          <CardContent className="p-4 space-y-1 text-sm">
            <div className="font-semibold flex items-center gap-2">
              <AlertTriangle className="w-4 h-4 text-amber-600" /> Inventory alerts
            </div>
            {(data.alerts.low_stock || []).map((a, i) => (
              <div key={`low-${i}`}>Low stock: {a.name || a.item_name} — {a.stock_qty ?? a.quantity ?? a.total_stock ?? 0} left
                {a.reorder_level != null ? ` (reorder at ${a.reorder_level})` : ""}</div>
            ))}
            {(data.alerts.expiring || []).map((a, i) => (
              <div key={`exp-${i}`}>Expiring: {a.name || a.item_name} batch {a.batch || "—"} on {fmtD(a.expiry_date)}</div>
            ))}
          </CardContent>
        </Card>
      )}
      {loading && !data ? <Spinner /> : (
        <div className="grid items-start gap-5 lg:grid-cols-2">
          <Panel title="Items" icon={Boxes}>
            <div className="grid grid-cols-2 gap-2">
              <F label="Item name" value={item.name} onChange={setItem("name")} />
              <F label="Category" value={item.category} onChange={setItem("category")} placeholder="Consumable / Drug / Linen" />
              <F label="Unit" value={item.unit} onChange={setItem("unit")} />
              <F label="Reorder level" type="number" value={item.reorder_level} onChange={setItem("reorder_level")} />
            </div>
            <Button size="sm" disabled={!item.name.trim()}
              onClick={() => post("/hospital/inventory/items", {
                name: item.name, category: opt(item.category), unit: opt(item.unit),
                reorder_level: num(item.reorder_level),
              }, "Item added", reload)}>Add item</Button>
            {!items.length ? <Empty text="No inventory items yet." /> : items.slice(0, 20).map((i) => (
              <Row key={idOf(i, "item_id")} title={i.name}
                sub={[i.category, i.unit, i.reorder_level != null && `reorder at ${i.reorder_level}`]
                  .filter(Boolean).join(" · ")}
                right={(i.stock_qty ?? i.total_stock ?? i.stock ?? i.quantity) != null
                  ? <Badge variant="outline">{i.stock_qty ?? i.total_stock ?? i.stock ?? i.quantity} in stock</Badge> : null} />
            ))}
          </Panel>

          <Panel title="Stock (batch & expiry)" icon={Boxes}>
            <Sel label="Item" value={stock.item_id} onChange={setStock("item_id")} options={itemOptions} placeholder="Select item" />
            <div className="grid grid-cols-2 gap-2">
              <F label="Batch" value={stock.batch} onChange={setStock("batch")} />
              <F label="Expiry date" type="date" value={stock.expiry_date} onChange={setStock("expiry_date")} />
              <F label="Quantity" type="number" value={stock.quantity} onChange={setStock("quantity")} />
              <F label="Store" value={stock.store} onChange={setStock("store")} />
            </div>
            <Button size="sm" disabled={!stock.item_id || !Number(stock.quantity)}
              onClick={() => post("/hospital/inventory/stock", {
                item_id: stock.item_id, batch: opt(stock.batch), expiry_date: opt(stock.expiry_date),
                quantity: Number(stock.quantity), store: opt(stock.store),
              }, "Stock added", reload)}>Add stock</Button>
            {!(data?.stock || []).length ? <Empty text="No stock entries." /> :
              data.stock.slice(0, 15).map((s, i) => (
                <Row key={idOf(s, "stock_id") || i}
                  title={`${s.item_name || s.name || itemName(s.item_id) || "Item"} · ${s.quantity ?? 0}`}
                  sub={[s.batch && `Batch ${s.batch}`, s.expiry_date && `expires ${fmtD(s.expiry_date)}`, s.store]
                    .filter(Boolean).join(" · ")} />
              ))}
          </Panel>

          <Panel title="Issue to department" icon={ClipboardList}>
            <Sel label="Item" value={issue.item_id} onChange={setIssue("item_id")} options={itemOptions} placeholder="Select item" />
            <div className="grid grid-cols-3 gap-2">
              <F label="Quantity" type="number" value={issue.quantity} onChange={setIssue("quantity")} />
              <F label="Department" value={issue.department} onChange={setIssue("department")} />
              <F label="Store" value={issue.store} onChange={setIssue("store")} />
            </div>
            <Button size="sm" disabled={!issue.item_id || !Number(issue.quantity)}
              onClick={() => post("/hospital/inventory/issue", {
                item_id: issue.item_id, quantity: Number(issue.quantity),
                department: opt(issue.department), store: opt(issue.store),
              }, "Stock issued", reload)}>Issue stock</Button>
            <div className="border-t pt-3 space-y-2">
              <div className="text-sm font-semibold">Indent request</div>
              <Sel label="Item" value={indent.item_id} onChange={setIndent("item_id")} options={itemOptions} placeholder="Select item" />
              <div className="grid grid-cols-3 gap-2">
                <F label="Department" value={indent.department} onChange={setIndent("department")} />
                <F label="Quantity" type="number" value={indent.quantity} onChange={setIndent("quantity")} />
                <Sel label="Status" value={indent.status} onChange={setIndent("status")}
                  options={["pending", "approved", "issued", "rejected"]} />
              </div>
              <Button size="sm" variant="outline" disabled={!indent.item_id || !Number(indent.quantity)}
                onClick={() => post("/hospital/inventory/indents", {
                  department: opt(indent.department), item_id: indent.item_id,
                  quantity: Number(indent.quantity), status: indent.status,
                }, "Indent raised", reload)}>Raise indent</Button>
              {(data?.indents || []).slice(0, 8).map((x, i) => (
                <Row key={idOf(x, "indent_id") || i}
                  title={`${x.item_name || itemName(x.item_id) || "Item"} × ${x.quantity ?? ""}`}
                  sub={x.department}
                  right={<StatusBadge status={x.status} />} />
              ))}
            </div>
          </Panel>

          <Panel title="Purchase orders & GRN" icon={Receipt}>
            <F label="Supplier" value={po.supplier} onChange={setPo("supplier")} />
            {poRows.map((row, i) => (
              <div key={i} className="grid grid-cols-3 gap-2">
                <Sel label={i === 0 ? "Item" : ""} value={row.item_id} options={itemOptions} placeholder="Select item"
                  onChange={(v) => setPoRows((rows) => rows.map((r, j) => (j === i ? { ...r, item_id: v } : r)))} />
                <F label={i === 0 ? "Qty" : ""} type="number" value={row.quantity}
                  onChange={(v) => setPoRows((rows) => rows.map((r, j) => (j === i ? { ...r, quantity: v } : r)))} />
                <F label={i === 0 ? "₹ unit price" : ""} type="number" value={row.unit_price}
                  onChange={(v) => setPoRows((rows) => rows.map((r, j) => (j === i ? { ...r, unit_price: v } : r)))} />
              </div>
            ))}
            <div className="flex gap-2">
              <Button size="sm" variant="ghost"
                onClick={() => setPoRows((rows) => [...rows, { item_id: "", quantity: "", unit_price: "" }])}>
                + Item row
              </Button>
              <Button size="sm" disabled={!po.supplier.trim() || !poRows.some((r) => r.item_id)}
                onClick={() => post("/hospital/inventory/purchase-orders", {
                  supplier: po.supplier, status: po.status,
                  items: poRows.filter((r) => r.item_id).map((r) => ({
                    item_id: r.item_id, quantity: Number(r.quantity || 0), unit_price: Number(r.unit_price || 0),
                  })),
                }, "Purchase order created", reload)}>Create PO</Button>
            </div>
            {(data?.pos || []).slice(0, 10).map((p, i) => (
              <Row key={idOf(p, "po_id", "purchase_order_id") || i}
                title={p.supplier || "Supplier"}
                sub={[(p.items || []).map((x) => `${x.item_name || itemName(x.item_id) || "Item"} ×${x.quantity}`).join(", "),
                  fmtD(p.created_at)].filter(Boolean).join(" · ")}
                right={<StatusBadge status={p.status} />} />
            ))}
            {data && !data.pos.length && <Empty text="No purchase orders yet." />}
            <div className="border-t pt-3 space-y-2">
              <div className="text-sm font-semibold">Receive goods (GRN)</div>
              <Sel label="Purchase order" value={grn.po_id} onChange={setGrn("po_id")} placeholder="Select PO"
                options={(data?.pos || []).map((p) => ({
                  value: idOf(p, "po_id", "purchase_order_id"),
                  label: `${p.supplier || "Supplier"} · ${fmtD(p.created_at)}`,
                }))} />
              <Sel label="Item received" value={grn.item_id} onChange={setGrn("item_id")} options={itemOptions} placeholder="Select item" />
              <div className="grid grid-cols-2 gap-2">
                <F label="Batch" value={grn.batch} onChange={setGrn("batch")} />
                <F label="Expiry date" type="date" value={grn.expiry_date} onChange={setGrn("expiry_date")} />
                <F label="Quantity" type="number" value={grn.quantity} onChange={setGrn("quantity")} />
                <F label="Store" value={grn.store} onChange={setGrn("store")} />
              </div>
              <Button size="sm" variant="outline" disabled={!grn.po_id || !grn.item_id || !Number(grn.quantity)}
                onClick={() => post(`/hospital/inventory/purchase-orders/${grn.po_id}/grn`, {
                  received: [{
                    item_id: grn.item_id, batch: opt(grn.batch), expiry_date: opt(grn.expiry_date),
                    quantity: Number(grn.quantity), store: opt(grn.store),
                  }],
                }, "Goods received into stock", reload)}>Record GRN</Button>
            </div>
          </Panel>
        </div>
      )}
    </div>
  );
}

/* ---------------------------------------------------- billing & insurance */
/* GHIMS-style separate billing counters: OPD ticket & services, lab & radio,
   dues, discount requests, advance deposits, EMG final, IP final, shares. */

const PAY_MODES = ["cash", "upi", "card", "bank_transfer", "cheque", "insurance"];
const BILL_REFERRAL_TYPES = [
  { value: "self", label: "Self / walk-in" }, { value: "doctor", label: "Doctor" },
  { value: "asha", label: "ASHA worker" }, { value: "runner", label: "Runner" },
  { value: "other", label: "Other" },
];
const blankPayRow = () => ({ mode: "cash", amount: "", ref: "" });
const cleanPayments = (rows) => (rows || [])
  .filter((r) => Number(r.amount) > 0)
  .map((r) => ({ mode: r.mode || "cash", amount: Number(r.amount), ref: opt(r.ref) }));

function billTotals(items, discountAmount, discountPercent) {
  const subtotal = (items || []).reduce(
    (s, i) => s + Number(i.quantity || 0) * Number(i.unit_price || 0), 0);
  const gst = (items || []).reduce(
    (s, i) => s + Number(i.quantity || 0) * Number(i.unit_price || 0) * Number(i.gst_pct || 0) / 100, 0);
  const discount = Number(discountAmount) > 0
    ? Number(discountAmount)
    : (subtotal + gst) * Number(discountPercent || 0) / 100;
  return { subtotal, gst, discount, total: Math.max(0, subtotal + gst - discount) };
}

function PaymentRows({ rows, setRows, label = "Payment (optional — leave blank to keep due)" }) {
  const upd = (i, k) => (v) => setRows((rs) => rs.map((r, j) => (j === i ? { ...r, [k]: v } : r)));
  return (
    <div className="space-y-2">
      <div className="text-xs font-medium text-slate-500">{label}</div>
      {rows.map((r, i) => (
        <div key={i} className="grid grid-cols-3 gap-2">
          <Sel label={i === 0 ? "Mode" : ""} value={r.mode} onChange={upd(i, "mode")} options={PAY_MODES} />
          <F label={i === 0 ? "Amount ₹" : ""} type="number" value={r.amount} onChange={upd(i, "amount")} />
          <div className="flex items-end gap-1">
            <F label={i === 0 ? "Ref / UTR" : ""} value={r.ref} onChange={upd(i, "ref")} className="flex-1" />
            {rows.length > 1 && (
              <Button size="sm" variant="ghost" title="Remove payment row"
                onClick={() => setRows((rs) => rs.filter((_, j) => j !== i))}>✕</Button>
            )}
          </div>
        </div>
      ))}
      <Button size="sm" variant="ghost" onClick={() => setRows((rs) => [...rs, blankPayRow()])}>
        + Split payment
      </Button>
    </div>
  );
}

function BillCard({ bill: initialBill, onChanged, finaliseLabel = "Finalise bill" }) {
  const [bill, setBill] = useState(initialBill);
  const [collect, setCollect] = useFormState({ amount: "", mode: "cash", ref: "" });
  useEffect(() => { setBill(initialBill); }, [initialBill]);
  if (!bill) return null;
  const billId = idOf(bill, "bill_id");
  const balance = Number(bill.balance || 0);
  const finalised = !!(bill.finalized_invoice_id || bill.invoice_number);
  const apply = (data) => {
    const next = data?.bill || (data?.bill_id ? data : null);
    if (next) setBill(next);
    if (onChanged) onChanged();
  };
  return (
    <div className="border rounded-lg p-3 space-y-2 text-sm" data-testid={`bill-${billId}`}>
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div>
          <div className="font-semibold">
            {bill.bill_number || "Bill"} · {bill.patient_name || "Patient"}
            {bill.uhid ? <span className="text-blue-700"> · UHID {bill.uhid}</span> : null}
          </div>
          <div className="text-xs text-slate-500">
            {[title(bill.bill_type), bill.department, bill.doctor_name, fmtDT(bill.created_at)]
              .filter(Boolean).join(" · ")}
            {bill.invoice_number ? ` · Invoice ${bill.invoice_number}` : ""}
          </div>
        </div>
        <StatusBadge status={bill.status} />
      </div>
      {(bill.items || []).map((i, idx) => (
        <div key={idx} className="flex justify-between border-t pt-1.5">
          <span>{i.description} × {i.quantity}{i.gst_pct ? ` · GST ${i.gst_pct}%` : ""}</span>
          <span>{formatINR(Number(i.quantity || 1) * Number(i.unit_price || 0))}</span>
        </div>
      ))}
      <div className="flex flex-wrap gap-x-4 gap-y-1 border-t pt-2">
        <span>Subtotal <strong>{formatINR(bill.subtotal)}</strong></span>
        <span>GST <strong>{formatINR(bill.gst_total)}</strong></span>
        <span>Discount <strong>{formatINR(bill.discount)}</strong></span>
        <span>Total <strong>{formatINR(bill.total)}</strong></span>
        <span>Paid <strong>{formatINR(bill.paid)}</strong></span>
        <span>Balance <strong className={balance > 0 ? "text-red-600" : "text-emerald-700"}>
          {formatINR(balance)}</strong></span>
        {Number(bill.referral_share_amount) > 0 && (
          <span>Referral share <strong>{formatINR(bill.referral_share_amount)}</strong></span>)}
        {Number(bill.runner_share_amount) > 0 && (
          <span>Runner share <strong>{formatINR(bill.runner_share_amount)}</strong></span>)}
      </div>
      <div className="flex flex-wrap items-end gap-2">
        {balance > 0 && (
          <>
            <F label="Collect ₹" type="number" value={collect.amount}
              onChange={setCollect("amount")} className="w-28" />
            <Sel label="Mode" value={collect.mode} onChange={setCollect("mode")}
              options={PAY_MODES} className="w-36" />
            <Button size="sm" disabled={!Number(collect.amount)}
              onClick={async () => apply(await post(
                `/hospital/billing/bills/${billId}/payments`,
                { payments: cleanPayments([collect]) }, "Payment collected"))}>
              Collect due
            </Button>
          </>
        )}
        {!finalised && (
          <Button size="sm" variant="outline"
            onClick={async () => apply(await post(
              `/hospital/billing/bills/${billId}/finalize`, {}, "Bill finalised — invoice created"))}>
            {finaliseLabel}
          </Button>
        )}
        {finalised && <span className="text-xs text-emerald-700 pb-2">Finalised ✓</span>}
      </div>
    </div>
  );
}

function RecentBills({ billType, refreshKey, onChanged, finaliseLabel }) {
  const { data, loading, reload } = useLoad(
    () => getItems("/hospital/billing/bills", { bill_type: billType }),
    [billType, refreshKey]);
  const changed = () => { reload(); if (onChanged) onChanged(); };
  return (
    <Panel title={`Recent ${title(billType)} bills`} icon={Receipt}
      action={<Button variant="ghost" size="sm" onClick={reload}><RefreshCw className="w-4 h-4" /></Button>}>
      {loading && !data ? <Spinner /> : !(data || []).length ? (
        <Empty text="No bills of this type yet." />
      ) : (
        <div className="space-y-2 max-h-[560px] overflow-y-auto">
          {data.slice(0, 15).map((b) => (
            <BillCard key={idOf(b, "bill_id")} bill={b} onChanged={changed}
              finaliseLabel={finaliseLabel} />
          ))}
        </div>
      )}
    </Panel>
  );
}

/** Standalone bill creator reused for OPD ticket/services and EMG final. */
function StandaloneBillCreator({ billType, heading, tariffs, onCreated,
  prefill = {}, allowFreeName = false, finaliseLabel, patientContext = null, onPatient = null }) {
  const [patientId, setPatientId] = useState(prefill.patient_id || "");
  const [form, set] = useFormState({
    patient_name: prefill.patient_name || "", department: prefill.department || "",
    doctor_name: prefill.doctor_name || "", referral_type: prefill.referral_type || "self", referral_name: "", referral_share_pct: "",
    runner_name: "", runner_share_pct: "", discount_amount: "", discount_percent: "",
    discount_reason: "",
  });
  const [items, setItems] = useState([{ description: "", category: "", quantity: "1", unit_price: "", gst_pct: "", tariff_id: "" }]);
  const [payRows, setPayRows] = useState([blankPayRow()]);
  const [created, setCreated] = useState(null);
  const updItem = (i, k) => (v) => setItems((rs) => rs.map((r, j) => (j === i ? { ...r, [k]: v } : r)));
  const addTariff = (tariff_id) => {
    const t = (tariffs || []).find((x) => idOf(x, "tariff_id") === tariff_id);
    if (!t) return;
    setItems((rs) => [...rs.filter((r) => r.description || r.unit_price), {
      description: t.name, category: t.category || "", quantity: "1",
      unit_price: t.price ?? "", gst_pct: t.gst_pct ?? "", tariff_id,
    }]);
  };
  const validItems = items.filter((i) => i.description.trim() && i.unit_price !== "");
  const totals = billTotals(validItems, form.discount_amount, form.discount_percent);
  const paidPreview = cleanPayments(payRows).reduce((s, p) => s + p.amount, 0);
  const canCreate = validItems.length > 0 && (patientId || (allowFreeName && form.patient_name.trim()));

  const create = async () => {
    const bill = await post("/hospital/billing/bills", {
      bill_type: billType, patient_id: opt(patientId),
      patient_name: opt(form.patient_name), department: opt(form.department),
      doctor_name: opt(form.doctor_name), triage_id: opt(prefill.triage_id),
      token_id: opt(prefill.token_id), admission_id: opt(prefill.admission_id),
      referral_type: form.referral_type, referral_name: opt(form.referral_name),
      referral_share_pct: num(form.referral_share_pct),
      runner_name: opt(form.runner_name), runner_share_pct: num(form.runner_share_pct),
      discount_amount: num(form.discount_amount), discount_percent: num(form.discount_percent),
      discount_reason: opt(form.discount_reason),
      items: validItems.map((i) => ({
        description: i.description, category: opt(i.category),
        quantity: Number(i.quantity || 1), unit_price: Number(i.unit_price),
        gst_pct: num(i.gst_pct), tariff_id: opt(i.tariff_id),
      })),
      payments: cleanPayments(payRows),
    }, "Bill created");
    if (bill) {
      setCreated(bill?.bill || bill);
      setItems([{ description: "", category: "", quantity: "1", unit_price: "", gst_pct: "", tariff_id: "" }]);
      setPayRows([blankPayRow()]);
      if (onCreated) onCreated();
    }
  };

  return (
    <Panel title={heading} icon={Receipt}>
      <PatientPicker value={patientId} initialPatient={patientContext}
        onChange={(id, pt) => { setPatientId(id); if (onPatient) onPatient(pt || null); }} />
      {allowFreeName && (
        <F label="Patient name (if not registered / unknown)" value={form.patient_name}
          onChange={set("patient_name")} />
      )}
      <div className="grid grid-cols-2 gap-2">
        <F label="Department" value={form.department} onChange={set("department")} />
        <F label="Doctor" value={form.doctor_name} onChange={set("doctor_name")} />
        <Sel label="Referral type" value={form.referral_type} onChange={set("referral_type")}
          options={BILL_REFERRAL_TYPES} />
        <F label="Referral name" value={form.referral_name} onChange={set("referral_name")} />
        <F label="Referral share %" type="number" value={form.referral_share_pct}
          onChange={set("referral_share_pct")} />
        <F label="Runner name" value={form.runner_name} onChange={set("runner_name")} />
        <F label="Runner share %" type="number" value={form.runner_share_pct}
          onChange={set("runner_share_pct")} />
      </div>

      <div className="border-t pt-3 space-y-2">
        <div className="text-sm font-semibold">Bill items</div>
        {(tariffs || []).length > 0 && (
          <Sel label="Add from tariff" value="" onChange={addTariff} placeholder="Select tariff item to add"
            options={tariffs.filter((t) => t.is_active !== false).map((t) => ({
              value: idOf(t, "tariff_id"),
              label: `${t.name} · ${formatINR(t.price)}${t.category ? ` · ${t.category}` : ""}`,
            }))} />
        )}
        {items.map((i, idx) => (
          <div key={idx} className="grid grid-cols-2 sm:grid-cols-5 gap-2">
            <F label={idx === 0 ? "Description" : ""} value={i.description}
              onChange={updItem(idx, "description")} className="col-span-2 sm:col-span-2" />
            <F label={idx === 0 ? "Qty" : ""} type="number" value={i.quantity} onChange={updItem(idx, "quantity")} />
            <F label={idx === 0 ? "Price ₹" : ""} type="number" value={i.unit_price} onChange={updItem(idx, "unit_price")} />
            <div className="flex items-end gap-1">
              <F label={idx === 0 ? "GST %" : ""} type="number" value={i.gst_pct}
                onChange={updItem(idx, "gst_pct")} className="flex-1" />
              {items.length > 1 && (
                <Button size="sm" variant="ghost" title="Remove item"
                  onClick={() => setItems((rs) => rs.filter((_, j) => j !== idx))}>✕</Button>
              )}
            </div>
          </div>
        ))}
        <Button size="sm" variant="ghost"
          onClick={() => setItems((rs) => [...rs, { description: "", category: "", quantity: "1", unit_price: "", gst_pct: "", tariff_id: "" }])}>
          + Item row
        </Button>
      </div>

      <div className="grid grid-cols-3 gap-2">
        <F label="Discount ₹" type="number" value={form.discount_amount} onChange={set("discount_amount")} />
        <F label="or Discount %" type="number" value={form.discount_percent} onChange={set("discount_percent")} />
        <F label="Discount reason" value={form.discount_reason} onChange={set("discount_reason")} />
      </div>
      <PaymentRows rows={payRows} setRows={setPayRows} />
      <div className="flex flex-wrap gap-x-4 gap-y-1 text-sm border-t pt-2">
        <span>Subtotal <strong>{formatINR(totals.subtotal)}</strong></span>
        <span>GST <strong>{formatINR(totals.gst)}</strong></span>
        <span>Discount <strong>{formatINR(totals.discount)}</strong></span>
        <span>Total <strong>{formatINR(totals.total)}</strong></span>
        <span>Paying now <strong>{formatINR(paidPreview)}</strong></span>
        <span>Balance <strong className={totals.total - paidPreview > 0 ? "text-red-600" : "text-emerald-700"}>
          {formatINR(Math.max(0, totals.total - paidPreview))}</strong></span>
        {Number(form.referral_share_pct) > 0 && (
          <span>Referral share <strong>{formatINR(totals.total * Number(form.referral_share_pct) / 100)}</strong></span>)}
        {Number(form.runner_share_pct) > 0 && (
          <span>Runner share <strong>{formatINR(totals.total * Number(form.runner_share_pct) / 100)}</strong></span>)}
      </div>
      <Button className="w-full" disabled={!canCreate} onClick={create}>
        Create {title(billType)} bill
      </Button>
      {!patientId && !allowFreeName && (
        <p className="text-xs text-slate-500">Select a registered patient first (Front Office if new).</p>
      )}
      {created && <BillCard bill={created} onChanged={onCreated} finaliseLabel={finaliseLabel} />}
    </Panel>
  );
}

function LabRadioBilling({ refreshKey, onChanged, patientContext = null, onPatient = null }) {
  const [patientId, setPatientId] = useState(patientContext?.patient_id || "");
  const [orders, setOrders] = useState(null);
  const [selected, setSelected] = useState({});
  const [payRows, setPayRows] = useState([blankPayRow()]);
  const [created, setCreated] = useState(null);
  const loadOrders = useCallback(async (pid) => {
    try {
      setOrders(await getItems("/hospital/billing/lab-radio/unbilled", pid ? { patient_id: pid } : {}));
    } catch (e) { toast.error(errMsg(e, "Could not load unbilled orders")); setOrders([]); }
  }, []);
  useEffect(() => { loadOrders(patientId); setSelected({}); }, [patientId, loadOrders, refreshKey]);
  const chosen = (orders || []).filter((o) => selected[o.order_id]);
  const totals = billTotals(chosen.map((o) => ({
    quantity: 1, unit_price: o.price || 0, gst_pct: o.gst_pct || 0,
  })), 0, 0);

  return (
    <div className="grid items-start gap-5 lg:grid-cols-2">
      <Panel title="Lab & Radio billing — unbilled orders" icon={FlaskConical}>
        <PatientPicker label="Patient (optional filter)" value={patientId} initialPatient={patientContext}
          onChange={(id, pt) => { setPatientId(id); if (onPatient) onPatient(pt || null); }} />
        {orders === null ? <Spinner /> : !orders.length ? (
          <Empty text="No unbilled lab/radiology orders. Orders appear here once placed in Lab / Radiology." />
        ) : (
          <div className="space-y-1 max-h-80 overflow-y-auto">
            {orders.map((o) => (
              <Check key={o.order_id}
                label={`${o.test_name || "Test"} · ${title(o.order_type)} · ${o.patient_name || ""} · ${formatINR(o.price)}${o.gst_pct ? ` + GST ${o.gst_pct}%` : ""} · ${title(o.status)} · ${fmtD(o.created_at)}`}
                checked={!!selected[o.order_id]}
                onChange={(v) => setSelected((s) => ({ ...s, [o.order_id]: v }))} />
            ))}
          </div>
        )}
        <PaymentRows rows={payRows} setRows={setPayRows} />
        <div className="text-sm border-t pt-2">
          Selected {chosen.length} · Total <strong>{formatINR(totals.total)}</strong>
          <span className="text-slate-500"> (GST {formatINR(totals.gst)})</span>
        </div>
        <Button className="w-full" disabled={!chosen.length}
          onClick={async () => {
            const bill = await post("/hospital/billing/bills", {
              bill_type: "lab_radio", patient_id: opt(patientId),
              items: chosen.map((o) => ({
                description: o.test_name || "Test", category: o.order_type,
                quantity: 1, unit_price: Number(o.price || 0), gst_pct: num(o.gst_pct),
                order_id: o.order_id, order_type: o.order_type,
              })),
              payments: cleanPayments(payRows),
            }, "Lab & Radio bill created");
            if (bill) {
              setCreated(bill?.bill || bill); setSelected({}); setPayRows([blankPayRow()]);
              loadOrders(patientId); if (onChanged) onChanged();
            }
          }}>
          Create Lab &amp; Radio bill
        </Button>
        {created && <BillCard bill={created} onChanged={onChanged} />}
      </Panel>
      <RecentBills billType="lab_radio" refreshKey={refreshKey} onChanged={onChanged} />
    </div>
  );
}

function DuesBilling({ refreshKey, onChanged, patientContext = null }) {
  const { data, loading, reload } = useLoad(
    () => getData("/hospital/billing/dues"), [refreshKey]);
  const [collect, setCollect] = useState({});
  const allItems = data?.items || [];
  const items = patientContext?.patient_id
    ? allItems.filter((d) => d.patient_id === patientContext.patient_id ||
        (patientContext.uhid && d.uhid === patientContext.uhid))
    : allItems;
  const rowKey = (d) => `${d.kind}-${d.bill_id || d.admission_id}`;
  const upd = (d, k) => (v) =>
    setCollect((c) => ({ ...c, [rowKey(d)]: { mode: "cash", amount: "", ...(c[rowKey(d)] || {}), [k]: v } }));
  const refresh = () => { reload(); if (onChanged) onChanged(); };
  return (
    <Panel title="Bill Due Collection" icon={Wallet}
      action={<Button variant="ghost" size="sm" onClick={reload}><RefreshCw className="w-4 h-4" /></Button>}>
      <div className="text-sm">Total due <strong className="text-red-600">
        {formatINR(patientContext?.patient_id ? items.reduce((s, d) => s + Number(d.balance || 0), 0) : (data?.total_due ?? items.reduce((s, d) => s + Number(d.balance || 0), 0)))}</strong>
        <span className="text-slate-500"> · {items.length} open bills
          {patientContext?.patient_id ? ` for ${patientContext.name || "current patient"}` : ""}</span></div>
      {loading && !data ? <Spinner /> : !items.length ? (
        <Empty text={patientContext?.patient_id ? "No dues for this patient." : "No dues — all bills are settled. 🎉"} />
      ) : items.map((d) => {
        const c = collect[rowKey(d)] || { mode: "cash", amount: "" };
        return (
          <Row key={rowKey(d)}
            title={`${d.patient_name || "Patient"}${d.uhid ? ` · UHID ${d.uhid}` : ""}`}
            sub={[title(d.bill_type || d.kind), `Total ${formatINR(d.total)}`,
              `Paid ${formatINR(d.paid)}`, `Due ${formatINR(d.balance)}`, fmtD(d.created_at)]
              .filter(Boolean).join(" · ")}
            right={<>
              <StatusBadge status={d.status} />
              <div className="w-28"><F label="" type="number" placeholder="₹ collect"
                value={c.amount} onChange={upd(d, "amount")} /></div>
              <div className="w-32"><Sel label="" value={c.mode} onChange={upd(d, "mode")}
                options={PAY_MODES} /></div>
              <Button size="sm" disabled={!Number(c.amount)}
                onClick={async () => {
                  const url = d.kind === "ip"
                    ? `/hospital/admissions/${d.admission_id}/payments`
                    : `/hospital/billing/bills/${d.bill_id}/payments`;
                  const r = await post(url, { payments: cleanPayments([c]) }, "Due collected", refresh);
                  if (r) setCollect((x) => ({ ...x, [rowKey(d)]: { mode: "cash", amount: "" } }));
                }}>Collect</Button>
            </>} />
        );
      })}
    </Panel>
  );
}

function DiscountBilling({ refreshKey, onChanged }) {
  const [target, setTarget] = useState("bill"); // bill | admission
  const [form, set] = useFormState({ bill_id: "", admission_id: "", amount: "", percent: "", reason: "" });
  const { data, loading, reload } = useLoad(async () => {
    const [requests, bills] = await settled([
      getItems("/hospital/billing/discount-requests"),
      getItems("/hospital/billing/bills"),
    ]);
    return { requests: requests || [], bills: bills || [] };
  }, [refreshKey]);
  const refresh = () => { reload(); if (onChanged) onChanged(); };
  const decide = (r, status) => patch(
    `/hospital/billing/discount-requests/${idOf(r, "request_id", "discount_request_id")}`,
    { status }, `Discount ${status}`, refresh);
  return (
    <div className="grid items-start gap-5 lg:grid-cols-2">
      <Panel title="Request discount" icon={IndianRupee}>
        <div className="grid grid-cols-2 gap-2">
          {[["bill", "OPD / Lab / EMG bill"], ["admission", "IP admission"]].map(([id, label]) => (
            <button key={id} type="button" onClick={() => setTarget(id)}
              className={`rounded-lg border p-2.5 text-sm font-medium ${
                target === id ? "border-blue-600 bg-blue-600 text-white" : "border-slate-200 hover:bg-blue-50"}`}>
              {label}
            </button>
          ))}
        </div>
        {target === "bill" ? (
          <Sel label="Bill" value={form.bill_id} onChange={set("bill_id")} placeholder="Select recent bill"
            options={(data?.bills || []).map((b) => ({
              value: idOf(b, "bill_id"),
              label: `${b.bill_number || title(b.bill_type)} · ${b.patient_name || "Patient"} · ${formatINR(b.total)} (due ${formatINR(b.balance)})`,
            }))} />
        ) : (
          <AdmissionPicker label="Admission" value={form.admission_id}
            onChange={set("admission_id")} status="" />
        )}
        <div className="grid grid-cols-2 gap-2">
          <F label="Discount ₹" type="number" value={form.amount} onChange={set("amount")} />
          <F label="or Discount %" type="number" value={form.percent} onChange={set("percent")} />
        </div>
        <F label="Reason *" value={form.reason} onChange={set("reason")}
          placeholder="e.g. BPL patient, staff relative" />
        <Button className="w-full"
          disabled={!(target === "bill" ? form.bill_id : form.admission_id)
            || !(Number(form.amount) > 0 || Number(form.percent) > 0) || !form.reason.trim()}
          onClick={() => post("/hospital/billing/discount-requests", {
            bill_id: target === "bill" ? form.bill_id : undefined,
            admission_id: target === "admission" ? form.admission_id : undefined,
            amount: num(form.amount), percent: num(form.percent), reason: form.reason,
          }, "Discount request sent for approval", refresh)}>
          Send discount request
        </Button>
        <p className="text-xs text-slate-500">Only admin/doctor can approve — approval applies the discount to the bill.</p>
      </Panel>
      <Panel title="Discount requests" icon={ClipboardList}
        action={<Button variant="ghost" size="sm" onClick={reload}><RefreshCw className="w-4 h-4" /></Button>}>
        {loading && !data ? <Spinner /> : !(data?.requests || []).length ? (
          <Empty text="No discount requests yet." />
        ) : (
          <div className="space-y-2 max-h-[560px] overflow-y-auto">
            {data.requests.map((r) => (
              <Row key={idOf(r, "request_id", "discount_request_id")}
                title={`${r.patient_name || r.bill_number || "Discount"} · ${
                  r.amount ? formatINR(r.amount) : r.percent ? `${r.percent}%` : ""}`}
                sub={[r.reason, r.requested_by, fmtDT(r.created_at), r.note].filter(Boolean).join(" · ")}
                right={<>
                  <StatusBadge status={r.status} />
                  {(!r.status || r.status === "pending") && <>
                    <Button size="sm" onClick={() => decide(r, "approved")}>Approve</Button>
                    <Button size="sm" variant="outline" onClick={() => decide(r, "rejected")}>Reject</Button>
                  </>}
                </>} />
            ))}
          </div>
        )}
      </Panel>
    </div>
  );
}

function AdvanceBilling({ refreshKey, onChanged, patientContext = null, onPatient = null }) {
  const [target, setTarget] = useState("patient"); // patient | admission
  const [form, set] = useFormState({ patient_id: patientContext?.patient_id || "", admission_id: "", amount: "", mode: "cash", note: "" });
  const { data, loading, reload } = useLoad(
    () => getItems("/hospital/billing/advance-deposits",
      form.patient_id ? { patient_id: form.patient_id } : {}),
    [refreshKey, form.patient_id]);
  const refresh = () => { reload(); if (onChanged) onChanged(); };
  const { data: duesData } = useLoad(() => getData("/hospital/billing/dues"), [refreshKey]);
  const dues = duesData?.items || [];
  return (
    <div className="grid items-start gap-5 lg:grid-cols-2">
      <Panel title="Advance Deposit" icon={Wallet}>
        <div className="grid grid-cols-2 gap-2">
          {[["patient", "For patient"], ["admission", "For admission (IP)"]].map(([id, label]) => (
            <button key={id} type="button" onClick={() => setTarget(id)}
              className={`rounded-lg border p-2.5 text-sm font-medium ${
                target === id ? "border-blue-600 bg-blue-600 text-white" : "border-slate-200 hover:bg-blue-50"}`}>
              {label}
            </button>
          ))}
        </div>
        {target === "patient" ? (
          <PatientPicker value={form.patient_id} initialPatient={patientContext}
            onChange={(id, pt) => { set("patient_id")(id); if (onPatient) onPatient(pt || null); }} />
        ) : (
          <AdmissionPicker value={form.admission_id} onChange={set("admission_id")} status="" />
        )}
        <div className="grid grid-cols-2 gap-2">
          <F label="Amount ₹ *" type="number" value={form.amount} onChange={set("amount")} />
          <Sel label="Mode" value={form.mode} onChange={set("mode")} options={PAY_MODES} />
        </div>
        <F label="Note" value={form.note} onChange={set("note")} placeholder="e.g. Advance for surgery" />
        <Button className="w-full"
          disabled={!Number(form.amount)
            || !(target === "patient" ? form.patient_id : form.admission_id)}
          onClick={async () => {
            const r = await post("/hospital/billing/advance-deposits", {
              patient_id: target === "patient" ? form.patient_id : undefined,
              admission_id: target === "admission" ? form.admission_id : undefined,
              amount: Number(form.amount), mode: form.mode, note: opt(form.note),
            }, "Advance deposit recorded", refresh);
            if (r) { set("amount")(""); set("note")(""); }
          }}>
          Record advance deposit
        </Button>
      </Panel>
      <Panel title="Advance deposits" icon={Receipt}
        action={<Button variant="ghost" size="sm" onClick={reload}><RefreshCw className="w-4 h-4" /></Button>}>
        {loading && !data ? <Spinner /> : !(data || []).length ? (
          <Empty text="No advance deposits yet." />
        ) : (
          <div className="space-y-2 max-h-[560px] overflow-y-auto">
            {data.map((d, i) => {
              const remaining = Number(d.remaining_amount ?? d.amount ?? 0);
              const due = dues.find((x) => x.patient_id && x.patient_id === d.patient_id && x.balance > 0);
              return (
              <Row key={idOf(d, "deposit_id", "advance_deposit_id") || i}
                title={`${d.patient_name || "Patient"} · ${formatINR(d.amount)}${remaining !== Number(d.amount) ? ` · ${formatINR(remaining)} left` : ""}`}
                sub={[title(d.status || "held"), title(d.mode), d.note, fmtDT(d.created_at)].filter(Boolean).join(" · ")}
                right={remaining > 0 && due ? (
                  <Button size="sm" onClick={() => post(
                    `/hospital/billing/advance-deposits/${idOf(d, "deposit_id")}/apply`,
                    due.kind === "ip" ? { admission_id: due.admission_id } : { bill_id: due.bill_id },
                    "Advance applied to bill", refresh)}>
                    Apply to due {formatINR(Math.min(remaining, due.balance))}
                  </Button>
                ) : null} />
              );
            })}
          </div>
        )}
      </Panel>
    </div>
  );
}

function EmergencyBilling({ tariffs, refreshKey, onChanged }) {
  const [selected, setSelected] = useState(null);
  const { data, loading, reload } = useLoad(
    () => getItems("/hospital/emergency"), [refreshKey]);
  const cases = (data || []).filter(
    (c) => !["discharged", "referred", "deceased"].includes(c.status));
  const triageId = selected ? idOf(selected, "triage_id", "emergency_id", "case_id") : "";
  return (
    <div className="space-y-4">
      <Panel title="EMG Final Billing — select emergency case" icon={Siren}
        action={<Button variant="ghost" size="sm" onClick={reload}><RefreshCw className="w-4 h-4" /></Button>}>
        {loading && !data ? <Spinner /> : !cases.length ? (
          <Empty text="No active emergency cases. Triage a patient in Emergency first, or bill below with a free name." />
        ) : (
          <div className="space-y-2 max-h-64 overflow-y-auto">
            {cases.map((c) => {
              const cid = idOf(c, "triage_id", "emergency_id", "case_id");
              return (
                <Row key={cid}
                  title={`${c.patient_name || "Unknown"} · ${title(c.triage)} triage`}
                  sub={[c.complaint, title(c.status), fmtDT(c.created_at)].filter(Boolean).join(" · ")}
                  right={<>
                    <StatusBadge status={c.triage} />
                    <Button size="sm" variant={triageId === cid ? undefined : "outline"}
                      onClick={() => setSelected(c)}>
                      {triageId === cid ? "Selected" : "Bill this case"}
                    </Button>
                  </>} />
              );
            })}
          </div>
        )}
      </Panel>
      <div className="grid items-start gap-5 lg:grid-cols-2">
        <StandaloneBillCreator key={triageId || "emg-free"} billType="emergency"
          heading={selected ? `EMG bill · ${selected.patient_name || "Unknown"}` : "EMG bill (free name)"}
          tariffs={tariffs} onCreated={onChanged} allowFreeName finaliseLabel="EMG finalise"
          prefill={{ patient_name: selected?.patient_name || "", triage_id: triageId,
            department: "Emergency", patient_id: selected?.patient_id || "" }} />
        <RecentBills billType="emergency" refreshKey={refreshKey} onChanged={onChanged}
          finaliseLabel="EMG finalise" />
      </div>
    </div>
  );
}

function SharesBilling({ refreshKey }) {
  const { data, loading, reload } = useLoad(
    () => getData("/hospital/billing/shares"), [refreshKey]);
  const items = data?.items || [];
  const group = (kind) => items.filter((s) => s.kind === kind);
  const sum = (rows) => rows.reduce((s, r) => s + Number(r.amount || 0), 0);
  return (
    <Panel title="Referral & Runner Share" icon={Users}
      action={<Button variant="ghost" size="sm" onClick={reload}><RefreshCw className="w-4 h-4" /></Button>}>
      {loading && !data ? <Spinner /> : !items.length ? (
        <Empty text="No referral/runner shares yet — add share % while creating OPD/EMG bills." />
      ) : (
        <>
          {[["referral", "Referral share"], ["runner", "Runner share"]].map(([kind, label]) => (
            <div key={kind} className="space-y-2">
              <div className="flex justify-between text-sm font-semibold border-t pt-2">
                <span>{label}</span><span>{formatINR(sum(group(kind)))}</span>
              </div>
              {!group(kind).length ? <Empty text={`No ${kind} shares.`} /> :
                group(kind).map((s, i) => (
                  <Row key={`${kind}-${s.name}-${i}`} title={s.name || "—"}
                    sub={`${s.bills ?? 0} bills`}
                    right={<strong className="text-sm">{formatINR(s.amount)}</strong>} />
                ))}
            </div>
          ))}
          <div className="flex justify-between border-t pt-2 font-semibold">
            <span>Total shares payable</span>
            <span>{formatINR(data?.total ?? sum(items))}</span>
          </div>
        </>
      )}
    </Panel>
  );
}

// Front desk daily work first; occasional/admin sections under
// "More billing" so the daily menu stays short.
const BILLING_DAILY_SECTIONS = [
  ["opd", "OPD Ticket & Services", Stethoscope],
  ["lab_radio", "Lab & Radio", FlaskConical],
  ["dues", "Bill Due Collection", Wallet],
  ["advance", "Advance Deposit", Wallet],
  ["emergency", "EMG Final Billing", Siren],
  ["ip", "IP Final Billing", BedDouble],
];
const BILLING_MORE_SECTIONS = [
  ["discount", "Discount Requests", IndianRupee],
  ["shares", "Referral & Runner Share", Users],
  ["masters", "Tariffs & Packages", ClipboardList],
];
const BILLING_SECTIONS = [...BILLING_DAILY_SECTIONS, ...BILLING_MORE_SECTIONS];

function BillingTab({ go, patientContext, onPatient, initialSection = "opd" }) {
  const [section, setSection] = useState(
    BILLING_SECTIONS.some(([id]) => id === initialSection) ? initialSection : "opd");
  useEffect(() => {
    if (BILLING_SECTIONS.some(([id]) => id === initialSection)) {
      setSection(initialSection);
      if (BILLING_MORE_SECTIONS.some(([id]) => id === initialSection)) setShowMoreBilling(true);
    }
  }, [initialSection]);
  const [showMoreBilling, setShowMoreBilling] = useState(
    BILLING_MORE_SECTIONS.some(([id]) => id === initialSection));
  const [admissionId, setAdmissionId] = useState("");
  const [refreshKey, setRefreshKey] = useState(0);
  const [tariff, setTariff] = useFormState({ name: "", category: "", price: "", gst_pct: "", department: "" });
  const [pkg, setPkg] = useFormState({ name: "", price: "", gst_pct: "", items: "" });
  const { data, loading, reload } = useLoad(async () => {
    const [tariffs, packages, summary] = await settled([
      getItems("/hospital/tariffs"), getItems("/hospital/packages"),
      getData("/hospital/billing/summary"),
    ]);
    return { tariffs: tariffs || [], packages: packages || [], summary };
  });
  const bump = useCallback(() => { setRefreshKey((k) => k + 1); reload(); }, [reload]);
  const by = data?.summary?.by_type || {};
  const dueOf = (k) => formatINR(by[k]?.due || 0);

  return (
    <div className="space-y-4" data-testid="hospital-billing-tab">
      <div className="grid grid-cols-2 lg:grid-cols-5 gap-3">
        <Kpi label="OPD due" icon={Stethoscope} value={dueOf("opd")}
          sub={by.opd ? `${by.opd.count || 0} bills · paid ${formatINR(by.opd.paid || 0)}` : undefined} />
        <Kpi label="Lab & Radio due" icon={FlaskConical} value={dueOf("lab_radio")}
          sub={by.lab_radio ? `${by.lab_radio.count || 0} bills · paid ${formatINR(by.lab_radio.paid || 0)}` : undefined} />
        <Kpi label="EMG due" icon={Siren} value={dueOf("emergency")}
          sub={by.emergency ? `${by.emergency.count || 0} bills · paid ${formatINR(by.emergency.paid || 0)}` : undefined} />
        <Kpi label="IP due" icon={BedDouble} value={dueOf("ip")}
          sub={by.ip ? `${by.ip.count || 0} admissions` : undefined} />
        <Kpi label="Pending discounts" icon={IndianRupee}
          value={data?.summary?.discount_requests_pending ?? 0}
          sub={`Advance deposits ${formatINR(data?.summary?.advance_deposits_total || 0)}`} />
      </div>

      <div className="grid lg:grid-cols-[240px_1fr] gap-4 items-start">
        <nav className="flex lg:flex-col flex-wrap gap-1.5" data-testid="billing-menu"
          aria-label="Billing sections">
          {BILLING_DAILY_SECTIONS.map(([id, label, Icon]) => (
            <button key={id} type="button" data-testid={`billing-section-${id}`}
              onClick={() => setSection(id)} aria-current={section === id || undefined}
              className={`flex items-center gap-2 whitespace-nowrap px-3 py-2.5 rounded-lg text-sm font-medium text-left transition-colors ${
                section === id ? "bg-blue-600 text-white"
                  : "bg-white border border-slate-200 text-slate-600 hover:bg-blue-50 hover:text-blue-700"}`}>
              <Icon className="w-4 h-4 shrink-0" /> {label}
            </button>
          ))}
          <button type="button" data-testid="billing-more-toggle"
            aria-expanded={showMoreBilling}
            onClick={() => setShowMoreBilling((v) => !v)}
            className="flex items-center gap-2 whitespace-nowrap px-3 py-2.5 rounded-lg text-sm font-medium text-left bg-slate-50 border border-dashed border-slate-300 text-slate-500 hover:bg-blue-50 hover:text-blue-700">
            <ChevronDown className={`w-4 h-4 shrink-0 transition-transform ${showMoreBilling ? "rotate-180" : ""}`} />
            {showMoreBilling ? "Less billing" : "More billing"}
          </button>
          {showMoreBilling && BILLING_MORE_SECTIONS.map(([id, label, Icon]) => (
            <button key={id} type="button" data-testid={`billing-section-${id}`}
              onClick={() => setSection(id)} aria-current={section === id || undefined}
              className={`flex items-center gap-2 whitespace-nowrap px-3 py-2.5 rounded-lg text-sm font-medium text-left transition-colors ${
                section === id ? "bg-blue-600 text-white"
                  : "bg-white border border-slate-200 text-slate-600 hover:bg-blue-50 hover:text-blue-700"}`}>
              <Icon className="w-4 h-4 shrink-0" /> {label}
            </button>
          ))}
          {showMoreBilling && (
            <button type="button" onClick={() => go("insurance")} data-testid="billing-section-insurance"
              className="flex items-center gap-2 whitespace-nowrap px-3 py-2.5 rounded-lg text-sm font-medium bg-white border border-slate-200 text-slate-600 hover:bg-blue-50 hover:text-blue-700">
              <ShieldCheck className="w-4 h-4 shrink-0" /> Insurance claims
            </button>
          )}
        </nav>

        <div className="min-w-0">
          {section === "opd" && (
            <div className="grid xl:grid-cols-2 gap-4">
              <StandaloneBillCreator billType="opd" heading="OPD Ticket & Services Billing"
                tariffs={data?.tariffs} onCreated={bump}
                patientContext={patientContext} onPatient={onPatient}
                prefill={{ patient_id: patientContext?.patient_id || "",
                  patient_name: patientContext?.name || "",
                  department: patientContext?.department || "",
                  doctor_name: patientContext?.doctor_name || "",
                  token_id: patientContext?.token_id || "" }} />
              <RecentBills billType="opd" refreshKey={refreshKey} onChanged={bump} />
            </div>
          )}
          {section === "lab_radio" && (
            <LabRadioBilling refreshKey={refreshKey} onChanged={bump}
              patientContext={patientContext} onPatient={onPatient} />
          )}
          {section === "dues" && <DuesBilling refreshKey={refreshKey} onChanged={bump} patientContext={patientContext} />}
          {section === "discount" && <DiscountBilling refreshKey={refreshKey} onChanged={bump} />}
          {section === "advance" && <AdvanceBilling refreshKey={refreshKey} onChanged={bump} patientContext={patientContext} onPatient={onPatient} />}
          {section === "emergency" && (
            <EmergencyBilling tariffs={data?.tariffs} refreshKey={refreshKey} onChanged={bump} />
          )}
          {section === "ip" && (
            <Panel title="IP Final Billing — deposits, payments, discount, refund, finalise" icon={Receipt}>
              <AdmissionPicker label="Admission (admitted or discharged)" value={admissionId}
                onChange={setAdmissionId} status="" />
              <BillPanel admissionId={admissionId} onChanged={bump} />
            </Panel>
          )}
          {section === "shares" && <SharesBilling refreshKey={refreshKey} />}
          {section === "masters" && (
            <div className="grid items-start gap-5 lg:grid-cols-2">
              <Panel title="Tariff master" icon={ClipboardList}>
                <div className="grid grid-cols-2 gap-2">
                  <F label="Service / item name" value={tariff.name} onChange={setTariff("name")} />
                  <F label="Category" value={tariff.category} onChange={setTariff("category")} placeholder="Room / OT / Lab…" />
                  <F label="Price ₹" type="number" value={tariff.price} onChange={setTariff("price")} />
                  <F label="GST %" type="number" value={tariff.gst_pct} onChange={setTariff("gst_pct")} />
                  <F label="Department" value={tariff.department} onChange={setTariff("department")} />
                </div>
                <Button size="sm" disabled={!tariff.name.trim() || tariff.price === ""}
                  onClick={() => post("/hospital/tariffs", {
                    name: tariff.name, category: opt(tariff.category), price: Number(tariff.price),
                    gst_pct: num(tariff.gst_pct), department: opt(tariff.department),
                  }, "Tariff added", reload)}>Add tariff</Button>
                {loading && !data ? <Spinner /> : !(data?.tariffs || []).length ? (
                  <Empty text="No tariffs yet — add OPD ticket, room, OT, lab and procedure charges." />
                ) : (
                  <div className="max-h-80 overflow-y-auto space-y-2">
                    {data.tariffs.map((t) => (
                      <Row key={idOf(t, "tariff_id")} title={t.name}
                        sub={[t.category, t.department, t.gst_pct ? `GST ${t.gst_pct}%` : null].filter(Boolean).join(" · ")}
                        right={<strong className="text-sm">{formatINR(t.price)}</strong>} />
                    ))}
                  </div>
                )}
              </Panel>
              <Panel title="Packages" icon={Boxes}>
                <div className="grid grid-cols-2 gap-2">
                  <F label="Package name" value={pkg.name} onChange={setPkg("name")} placeholder="e.g. Normal delivery package" />
                  <F label="Price ₹" type="number" value={pkg.price} onChange={setPkg("price")} />
                  <F label="GST %" type="number" value={pkg.gst_pct} onChange={setPkg("gst_pct")} />
                </div>
                <Area label="Included items (comma separated)" rows={2} value={pkg.items} onChange={setPkg("items")}
                  placeholder="Room 2 days, OT, anesthesia, medicines" />
                <Button size="sm" disabled={!pkg.name.trim() || pkg.price === ""}
                  onClick={() => post("/hospital/packages", {
                    name: pkg.name, price: Number(pkg.price), gst_pct: num(pkg.gst_pct),
                    items: parseList(pkg.items),
                  }, "Package added", reload)}>Add package</Button>
                {loading && !data ? <Spinner /> : !(data?.packages || []).length ? (
                  <Empty text="No packages yet." />
                ) : data.packages.map((p) => (
                  <Row key={idOf(p, "package_id")} title={p.name}
                    sub={(p.items || []).map((i) => (typeof i === "string" ? i : i.name || i.description)).filter(Boolean).join(", ")}
                    right={<strong className="text-sm">{formatINR(p.price)}</strong>} />
                ))}
              </Panel>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}


function InsuranceTab() {
  const [form, set] = useFormState({
    admission_id: "", insurer: "", policy_number: "", preauth_amount: "", status: "preauth_requested",
  });
  const [selected, setSelected] = useState(null);
  const [update, setUpdate] = useFormState({ status: "", approved_amount: "", settled_amount: "", notes: "" });

  const { data, loading, reload } = useLoad(async () => {
    const [claims, mis] = await settled([
      getItems("/hospital/insurance/claims"), getData("/hospital/mis", { days: 30 }),
    ]);
    return { claims: claims || [], mis };
  });
  const claims = data?.claims || [];

  return (
    <div className="space-y-4" data-testid="hospital-insurance-tab">
      <div className="grid items-start gap-5 lg:grid-cols-2">
        <Panel title="New insurance / TPA claim" icon={ShieldCheck}>
          <AdmissionPicker label="Admission" value={form.admission_id} onChange={set("admission_id")} status="" />
          <F label="Insurer / TPA" value={form.insurer} onChange={set("insurer")} />
          <F label="Policy number" value={form.policy_number} onChange={set("policy_number")} />
          <div className="grid grid-cols-2 gap-2">
            <F label="Pre-auth amount ₹" type="number" value={form.preauth_amount} onChange={set("preauth_amount")} />
            <Sel label="Status" value={form.status} onChange={set("status")}
              options={["preauth_requested", "preauth_approved", "query", "denied", "submitted", "settled"]} />
          </div>
          <Button className="w-full" disabled={!form.admission_id || !form.insurer.trim()}
            onClick={() => post("/hospital/insurance/claims", {
              admission_id: form.admission_id, insurer: form.insurer,
              policy_number: opt(form.policy_number), preauth_amount: num(form.preauth_amount),
              status: form.status,
            }, "Claim created", reload)}>Create claim</Button>
          <div className="border-t pt-3">
            <div className="text-sm font-semibold mb-2">Payer mix (30 days)</div>
            <AmountList value={data?.mis?.payer_mix?.by_mode} empty="No payer data yet." />
          </div>
        </Panel>

        <Panel title="Claims" icon={ShieldCheck}
          action={<Button variant="ghost" size="sm" onClick={reload}><RefreshCw className="w-4 h-4" /></Button>}>
          {loading && !data ? <Spinner /> : !claims.length ? (
            <Empty text="No insurance claims yet." />
          ) : (
            <div className="space-y-2 max-h-[560px] overflow-y-auto">
              {claims.map((c) => (
                <Row key={idOf(c, "claim_id")}
                  title={`${c.insurer || "Insurer"}${c.patient_name ? ` · ${c.patient_name}` : ""}`}
                  sub={[c.policy_number && `Policy ${c.policy_number}`,
                    c.preauth_amount != null && `Pre-auth ${formatINR(c.preauth_amount)}`,
                    c.approved_amount != null && `Approved ${formatINR(c.approved_amount)}`,
                    c.settled_amount != null && `Settled ${formatINR(c.settled_amount)}`,
                    fmtD(c.created_at)].filter(Boolean).join(" · ")}
                  right={<>
                    <StatusBadge status={c.status} />
                    <Button size="sm" variant="outline"
                      onClick={() => { setSelected(c); setUpdate("status")(c.status || ""); }}>Update</Button>
                  </>} />
              ))}
            </div>
          )}
        </Panel>
      </div>

      {selected && (
        <Panel title={`Claim · ${selected.insurer || ""}`} icon={ClipboardList}
          action={<Button variant="ghost" size="sm" onClick={() => setSelected(null)}>Close</Button>}>
          <div className="grid sm:grid-cols-4 gap-2">
            <Sel label="Status" value={update.status} onChange={setUpdate("status")}
              options={["preauth_requested", "preauth_approved", "query", "denied", "submitted", "settled"]} />
            <F label="Approved ₹" type="number" value={update.approved_amount} onChange={setUpdate("approved_amount")} />
            <F label="Settled ₹" type="number" value={update.settled_amount} onChange={setUpdate("settled_amount")} />
            <F label="Notes" value={update.notes} onChange={setUpdate("notes")} />
          </div>
          <Button size="sm"
            onClick={async () => {
              const r = await patch(`/hospital/insurance/claims/${idOf(selected, "claim_id")}`, {
                status: opt(update.status), approved_amount: num(update.approved_amount),
                settled_amount: num(update.settled_amount), notes: opt(update.notes),
              }, "Claim updated", reload);
              if (r) setSelected(null);
            }}>Save claim update</Button>
        </Panel>
      )}
    </div>
  );
}

/* ---------------------------------------------------------------------- MIS */

function MisTab() {
  const [days, setDays] = useState("30");
  const { data: mis, loading, reload } = useLoad(
    () => getData("/hospital/mis", { days: Number(days) }), [days]);
  if (loading && !mis) return <Spinner />;
  const m = mis || {};
  const occ = m.bed_occupancy || {};
  return (
    <div className="space-y-4" data-testid="hospital-mis-tab">
      <div className="flex flex-wrap items-end gap-2">
        <Sel label="Period" value={days} onChange={setDays} className="w-40"
          options={[{ value: "7", label: "Last 7 days" }, { value: "30", label: "Last 30 days" },
            { value: "90", label: "Last 90 days" }]} />
        <Button variant="outline" size="sm" onClick={reload}><RefreshCw className="w-4 h-4 mr-1" /> Refresh</Button>
      </div>
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4 lg:gap-4">
        <Kpi label="Collections" icon={IndianRupee} value={formatINR(m.collections?.total || 0)}
          sub={`Dues ${formatINR(m.dues_total || 0)}`} />
        <Kpi label="Bed occupancy" icon={BedDouble}
          value={occ.rate_pct != null ? `${occ.rate_pct}%` : `${occ.occupied ?? 0}/${occ.total ?? 0}`}
          sub={`${occ.occupied ?? 0} of ${occ.total ?? 0} beds`} />
        <Kpi label="Avg length of stay" icon={Users} value={m.alos_days != null ? `${m.alos_days} days` : "—"}
          sub={`${m.admissions ?? 0} admissions · ${m.discharges ?? 0} discharges`} />
        <Kpi label="Lab turnaround" icon={FlaskConical}
          value={m.lab_tat_hours != null ? `${m.lab_tat_hours} hrs` : "—"}
          sub={`${m.opd_visits ?? 0} OPD visits · ${m.tokens_today ?? 0} tokens today`} />
        <Kpi label="Emergency waiting" icon={Siren} value={m.emergency_waiting ?? 0} />
      </div>
      <div className="grid items-start gap-5 lg:grid-cols-2">
        <Panel title="Collections by mode" icon={Receipt}>
          <AmountList value={m.collections?.by_mode} />
        </Panel>
        <Panel title="Collections by day" icon={BarChart3}>
          <AmountList value={m.collections?.by_day} />
        </Panel>
        <Panel title="Department revenue" icon={Building2}>
          <AmountList value={m.department_revenue} />
        </Panel>
        <Panel title="Doctor admissions" icon={Stethoscope}>
          {amountEntries(m.doctor_admissions).length ? (
            <div className="space-y-1.5">
              {amountEntries(m.doctor_admissions).sort((a, b) => b.amount - a.amount).map((r) => (
                <div key={r.label} className="flex justify-between text-sm border-t pt-1.5">
                  <span>{r.label}</span><strong>{r.amount} admissions</strong>
                </div>
              ))}
            </div>
          ) : <Empty text="No doctor admissions in this period." />}
        </Panel>
        <Panel title="Payer mix" icon={ShieldCheck}>
          <AmountList value={m.payer_mix?.by_mode} />
        </Panel>
      </div>
    </div>
  );
}

/* -------------------------------------------------------------------- audit */

function AuditTab() {
  const { data, loading, reload } = useLoad(async () => {
    const [audit, permissions] = await settled([
      getItems("/hospital/audit"), getData("/hospital/permissions"),
    ]);
    return { audit: audit || [], permissions };
  });
  const permRows = useMemo(() => {
    const p = data?.permissions;
    if (!p) return [];
    if (p.module_roles)
      return Object.entries(p.module_roles).map(([module, roles]) => ({
        role: title(module), perms: (roles || []).map(title).join(", "),
      }));
    const list = itemsOf(p).length ? itemsOf(p) : p.permissions || p.roles || null;
    if (Array.isArray(list))
      return list.map((x) => ({
        role: x.role || x.name || "—",
        perms: Array.isArray(x.permissions) ? x.permissions.join(", ") : x.permissions || x.access || "",
      }));
    if (typeof p === "object")
      return Object.entries(p).map(([role, perms]) => ({
        role, perms: Array.isArray(perms) ? perms.join(", ") : String(perms),
      }));
    return [];
  }, [data]);

  return (
    <div className="space-y-4" data-testid="hospital-audit-tab">
      <div className="grid lg:grid-cols-3 gap-4">
        <Panel title="Audit trail" icon={ScrollText} className="lg:col-span-2"
          action={<Button variant="ghost" size="sm" onClick={reload}><RefreshCw className="w-4 h-4" /></Button>}>
          {loading && !data ? <Spinner /> : !(data?.audit || []).length ? (
            <Empty text="No audit entries yet." />
          ) : (
            <div className="space-y-2 max-h-[640px] overflow-y-auto">
              {data.audit.map((a, i) => (
                <Row key={idOf(a, "audit_id", "log_id") || i}
                  title={title(a.action || a.event || "Activity")}
                  sub={[a.user_name || a.actor || a.email || a.role,
                    a.entity || a.resource || a.entity_type,
                    a.details && typeof a.details === "string" ? a.details : null,
                    fmtDT(a.created_at || a.timestamp)].filter(Boolean).join(" · ")} />
              ))}
            </div>
          )}
        </Panel>
        <Panel title="Role permissions" icon={ShieldCheck}>
          {!permRows.length ? <Empty text="Permission matrix unavailable." /> : permRows.map((r) => (
            <Row key={r.role} title={title(r.role)} sub={r.perms} />
          ))}
        </Panel>
      </div>
    </div>
  );
}

/* ------------------------------------------------------- hospital settings */

function MasterManager({ title: t, icon, endpoint, idKey, fields, items, reload, emptyText }) {
  const blank = Object.fromEntries(fields.map((f) => [f.k, f.default ?? ""]));
  const [form, setFormState] = useState(blank);
  const [editing, setEditing] = useState(null);
  const set = (k) => (v) => setFormState((f) => ({ ...f, [k]: v }));
  const payload = () => {
    const out = {};
    fields.forEach((f) => {
      const v = form[f.k];
      if (f.type === "number") out[f.k] = v === "" || v == null ? (f.optional ? undefined : 0) : Number(v);
      else if (f.type === "list") out[f.k] = parseList(v);
      else if (!editing && (v === "" || v == null)) out[f.k] = undefined; // keep backend defaults
      else out[f.k] = v ?? "";
    });
    return out;
  };
  const save = async () => {
    const r = editing
      ? await patch(`${endpoint}/${editing}`, payload(), `${t} updated`, reload)
      : await post(endpoint, payload(), `${t} added`, reload);
    if (r) { setFormState(blank); setEditing(null); }
  };
  const startEdit = (item) => {
    setEditing(item[idKey]);
    setFormState(Object.fromEntries(fields.map((f) => [
      f.k, f.type === "list" ? (item[f.k] || []).join(", ") : item[f.k] ?? "",
    ])));
  };
  return (
    <Panel title={t} icon={icon} collapsible>
      <div className="grid sm:grid-cols-2 gap-2">
        {fields.map((f) => f.options ? (
          <Sel key={f.k} label={f.label} value={form[f.k]} onChange={set(f.k)}
            placeholder={`Select ${f.label.toLowerCase()}`}
            options={typeof f.options === "function" ? f.options() : f.options} />
        ) : (
          <F key={f.k} label={f.label} type={f.type === "number" ? "number" : "text"}
            value={form[f.k]} onChange={set(f.k)} placeholder={f.placeholder} />
        ))}
      </div>
      <div className="flex gap-2">
        <Button size="sm" disabled={!String(form[fields[0].k] || "").trim()
          || fields.some((f) => f.required && !String(form[f.k] || "").trim())} onClick={save}>
          {editing ? "Save changes" : `Add ${t.replace(/s$/, "").toLowerCase()}`}
        </Button>
        {editing && (
          <Button size="sm" variant="outline"
            onClick={() => { setEditing(null); setFormState(blank); }}>Cancel edit</Button>
        )}
      </div>
      {!(items || []).length ? <Empty text={emptyText || `No ${t.toLowerCase()} yet.`} /> : (
        <div className="space-y-2 max-h-72 overflow-y-auto">
          {items.map((item) => (
            <Row key={item[idKey]}
              title={`${item.name || item.label || "—"}${item.is_active === false ? " (inactive)" : ""}`}
              sub={fields.slice(1).map((f) => item[f.k]).filter((v) => v !== "" && v != null)
                .map((v) => (Array.isArray(v) ? v.join(", ") : String(v))).join(" · ")}
              right={<>
                <Button size="sm" variant="outline" onClick={() => startEdit(item)}>Edit</Button>
                <Button size="sm" variant="ghost"
                  onClick={() => patch(`${endpoint}/${item[idKey]}`,
                    { is_active: item.is_active === false },
                    item.is_active === false ? "Reactivated" : "Deactivated", reload)}>
                  {item.is_active === false ? "Reactivate" : "Deactivate"}
                </Button>
              </>} />
          ))}
        </div>
      )}
    </Panel>
  );
}

/* Own full-page letterhead sheet (PDF/image) for prescription & invoice print.
   Same org record + endpoints as clinic Settings; content overlays in margins. */
function LetterheadPanel() {
  const [bgId, setBgId] = useState(null);
  const [bgIsPdf, setBgIsPdf] = useState(false);
  const [enabled, setEnabled] = useState(true);
  const [margins, setMargins] = useState({ top: 42, bottom: 18, left: 15, right: 15 });
  const fileRef = useRef(null);
  useEffect(() => {
    api.get("/clinic/settings").then(({ data }) => {
      setBgId(data.letterhead_background_file_id || null);
      setBgIsPdf(data.letterhead_background_content_type === "application/pdf");
      setEnabled(data.letterhead_enabled !== false);
      setMargins({
        top: data.letterhead_margin_top_mm ?? 42,
        bottom: data.letterhead_margin_bottom_mm ?? 18,
        left: data.letterhead_margin_left_mm ?? 15,
        right: data.letterhead_margin_right_mm ?? 15,
      });
    }).catch(() => {});
  }, []);
  const upload = async (e) => {
    const file = e.target.files?.[0];
    e.target.value = "";
    if (!file) return;
    const fd = new FormData();
    fd.append("file", file);
    try {
      const { data } = await api.post("/clinic/letterhead/background", fd,
        { headers: { "Content-Type": "multipart/form-data" } });
      setBgId(data.file_id);
      setBgIsPdf(data.content_type === "application/pdf");
      setEnabled(true);
      toast.success("Letterhead uploaded — prescription & invoice will print on it");
    } catch (err) { toast.error(errMsg(err, "Upload failed")); }
  };
  const remove = async () => {
    try {
      await api.delete("/clinic/letterhead/background");
      setBgId(null); setBgIsPdf(false);
      toast.success("Letterhead removed");
    } catch (err) { toast.error(errMsg(err, "Remove failed")); }
  };
  const save = async () => {
    const r = await put("/clinic/settings", {
      letterhead_enabled: enabled,
      letterhead_margin_top_mm: Number(margins.top),
      letterhead_margin_bottom_mm: Number(margins.bottom),
      letterhead_margin_left_mm: Number(margins.left),
      letterhead_margin_right_mm: Number(margins.right),
    }, "Letterhead saved");
    return !!r;
  };
  const preview = async (doc) => {
    const win = window.open("", "_blank");
    if (!(await save())) { if (win) win.close(); return; }
    try {
      const res = await fetch(`${API}/clinic/letterhead/preview?doc=${doc}&page_size=A4`,
        { credentials: "include" });
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const url = URL.createObjectURL(await res.blob());
      if (win) win.location = url; else window.open(url, "_blank");
      setTimeout(() => URL.revokeObjectURL(url), 60000);
    } catch (err) {
      if (win) win.close();
      toast.error(`Preview failed: ${err.message}`);
    }
  };
  return (
    <Panel title="Letterhead — prescription & invoice print" icon={Receipt} testid="hospital-letterhead-panel" collapsible>
      <p className="text-xs text-slate-500">
        Upload your hospital letterhead as a 1-page PDF or full-page PNG/JPG.
        Prescription and invoice content prints on top of it, inside the margins.
      </p>
      <div className="flex items-start gap-4 flex-wrap">
        <div className="w-28 rounded-lg border-2 border-dashed border-slate-200 bg-white flex items-center justify-center overflow-hidden"
          style={{ aspectRatio: "210 / 297" }}>
          {bgId && !bgIsPdf ? (
            <img src={`${API}/public/files/${bgId}`} alt="Letterhead sheet"
              className="w-full h-full object-contain" data-testid="hospital-letterhead-preview" />
          ) : bgId ? (
            <span className="text-xs text-slate-500 text-center px-2">PDF letterhead uploaded</span>
          ) : (
            <span className="text-xs text-slate-400">No letterhead</span>
          )}
        </div>
        <div className="flex-1 min-w-[220px] space-y-2">
          <input ref={fileRef} type="file" accept="application/pdf,image/png,image/jpeg,image/webp"
            onChange={upload} className="hidden" data-testid="hospital-letterhead-input" />
          <div className="flex gap-2 flex-wrap">
            <Button size="sm" variant="outline" onClick={() => fileRef.current?.click()}
              data-testid="hospital-letterhead-upload-btn">
              {bgId ? "Replace letterhead" : "Upload letterhead PDF / image"}
            </Button>
            {bgId && (
              <Button size="sm" variant="ghost" className="text-red-600" onClick={remove}>Remove</Button>
            )}
          </div>
          <Check label="Use letterhead on documents" checked={enabled} onChange={setEnabled} />
          <div className="grid grid-cols-4 gap-2">
            {[["top", "Top mm"], ["bottom", "Bottom mm"], ["left", "Left mm"], ["right", "Right mm"]].map(([k, label]) => (
              <F key={k} label={label} type="number" value={margins[k]}
                onChange={(v) => setMargins((m) => ({ ...m, [k]: v }))} />
            ))}
          </div>
          <p className="text-xs text-slate-400">
            Increase Top if content overlaps your header. Save, then preview.
          </p>
          <div className="flex gap-2 flex-wrap">
            <Button size="sm" onClick={save}>Save letterhead</Button>
            <Button size="sm" variant="outline" onClick={() => preview("prescription")}>Preview prescription</Button>
            <Button size="sm" variant="outline" onClick={() => preview("invoice")}>Preview invoice</Button>
          </div>
        </div>
      </div>
    </Panel>
  );
}

const SETTINGS_SECTIONS = [
  ["setup", "Setup & profile", Building2],
  ["billing", "Billing & letterhead", Receipt],
  ["roles", "Roles & access", ShieldCheck],
  ["masters", "Masters", ClipboardList],
];

function SettingsTab() {
  const [settingsSection, setSettingsSection] = useState("setup");
  const { data, loading, reload } = useLoad(async () => {
    const [settings, departments, doctors, board, tariffs, packages, labTests, radServices] =
      await settled([
        getData("/hospital/settings"),
        getItems("/hospital/departments"),
        getItems("/hospital/doctors"),
        getData("/hospital/bed-board"),
        getItems("/hospital/tariffs"),
        getItems("/hospital/packages"),
        getItems("/hospital/lab/tests"),
        getItems("/hospital/radiology/services"),
      ]);
    return {
      settings: settings?.settings || null, setup: settings?.setup, counts: settings?.counts || {},
      roles: settings?.roles || [], modules: settings?.modules || [],
      departments: departments || [], doctors: doctors || [],
      board: board || { wards: [], beds: [] },
      tariffs: tariffs || [], packages: packages || [],
      labTests: labTests || [], radServices: radServices || [],
    };
  });
  const [form, setForm] = useState(null);
  useEffect(() => { if (data?.settings && !form) setForm(data.settings); }, [data, form]);
  if (loading && !data) return <Spinner />;
  if (!data?.settings) return (
    <div className="space-y-3">
      <Empty text="Hospital settings could not load." />
      <Button size="sm" variant="outline" onClick={reload}>Retry</Button>
    </div>
  );
  if (!form) return <Spinner />;

  const sec = (name) => form[name] || {};
  const setSec = (name, k) => (v) =>
    setForm((f) => ({ ...f, [name]: { ...(f[name] || {}), [k]: v } }));
  const save = async (name, extra) => {
    const r = await put("/hospital/settings",
      { [name]: { ...sec(name), ...(extra || {}) } }, "Hospital settings saved", reload);
    // Merge only the saved section so unsaved edits elsewhere survive.
    if (r?.settings?.[name]) setForm((f) => ({ ...f, [name]: r.settings[name] }));
    return r;
  };
  const setup = data.setup || { items: [], done: 0, total: 0 };
  const wardOptions = () => data.board.wards
    .filter((w) => w.is_active !== false)
    .map((w) => ({ value: w.ward_id, label: w.name }));
  const deptOptions = () => data.departments
    .filter((d) => d.is_active !== false).map((d) => d.name);

  return (
    <div className="grid lg:grid-cols-[220px_1fr] gap-4 items-start" data-testid="hospital-settings-tab">
      <nav className="flex lg:flex-col flex-wrap gap-1.5 lg:sticky lg:top-4" data-testid="settings-menu"
        aria-label="Settings sections">
        {SETTINGS_SECTIONS.map(([id, label, Icon]) => (
          <button key={id} type="button" data-testid={`settings-section-${id}`}
            onClick={() => setSettingsSection(id)}
            aria-current={settingsSection === id || undefined}
            className={`flex items-center gap-2 whitespace-nowrap px-3 py-2.5 rounded-lg text-sm font-medium text-left transition-colors ${
              settingsSection === id ? "bg-blue-600 text-white"
                : "bg-white border border-slate-200 text-slate-600 hover:bg-blue-50 hover:text-blue-700"}`}>
            <Icon className="w-4 h-4 shrink-0" /> {label}
          </button>
        ))}
      </nav>
      <div className="min-w-0 space-y-4">
      {settingsSection === "setup" && (<>
      <Panel title={`Hospital setup · ${setup.done}/${setup.total} done`} icon={SettingsIcon} collapsible defaultOpen
        action={<Button size="sm" variant="outline" onClick={async () => {
          await post("/hospital/settings/setup-defaults", {},
            "Standard departments, lab tests and radiology services added", reload);
        }}>Add standard departments & catalogs</Button>}>
        <div className="grid sm:grid-cols-2 gap-1.5">
          {setup.items.map((i) => (
            <div key={i.key} className="flex items-center gap-2 text-sm">
              <span className={i.done ? "text-emerald-600" : "text-slate-400"}>{i.done ? "✓" : "○"}</span>
              <span className={i.done ? "line-through text-slate-400" : "text-slate-700"}>{i.label}</span>
            </div>
          ))}
        </div>
        <p className="text-xs text-slate-500">
          Configure everything once here — profile, UHID, departments, doctors, wards/beds,
          tariffs, lab/radiology catalogs, tax/invoice, timings, WhatsApp and roles.
          Records are deactivated, never deleted, so old bills stay correct.
        </p>
      </Panel>

      <div className="grid items-start gap-5 lg:grid-cols-2">
        <Panel title="Hospital profile" icon={Building2} collapsible defaultOpen>
          <div className="grid sm:grid-cols-2 gap-2">
            {[["name", "Hospital name"], ["legal_name", "Legal name"], ["phone", "Phone"],
              ["emergency_phone", "Emergency phone"], ["email", "Email"], ["website", "Website"],
              ["city", "City"], ["state", "State"], ["pincode", "PIN code"],
              ["license_number", "License number"], ["registration_number", "Registration number"],
              ["nabh_number", "NABH number"], ["tagline", "Tagline"]].map(([k, label]) => (
              <F key={k} label={label} value={sec("profile")[k]} onChange={setSec("profile", k)} />
            ))}
            <F label="Bed strength" type="number" value={sec("profile").bed_strength ?? ""}
              onChange={(v) => setSec("profile", "bed_strength")(v === "" ? null : Number(v))} />
          </div>
          <Area label="Address" value={sec("profile").address} onChange={setSec("profile", "address")} rows={2} />
          <Button size="sm" onClick={() => save("profile")}>Save profile</Button>
        </Panel>

        <Panel title="Registration & UHID" icon={UserPlus} collapsible>
          <div className="grid sm:grid-cols-2 gap-2">
            <F label="UHID prefix (e.g. UHID, CITYH)" value={sec("registration").uhid_prefix}
              onChange={setSec("registration", "uhid_prefix")} />
            <F label="UHID number length" type="number" value={sec("registration").uhid_padding}
              onChange={(v) => setSec("registration", "uhid_padding")(Number(v))} />
            <Sel label="Default department" value={sec("registration").default_department}
              onChange={setSec("registration", "default_department")}
              options={deptOptions().length ? deptOptions() : ["OPD", "Emergency"]} />
          </div>
          <p className="text-xs text-slate-500">
            New patients get {sec("registration").uhid_prefix || "UHID"}-
            {"0".repeat(Math.max(0, (sec("registration").uhid_padding || 6) - 1))}1 onwards.
            Existing UHIDs never change.
          </p>
          <Check label="Phone required at registration" checked={sec("registration").require_phone}
            onChange={setSec("registration", "require_phone")} />
          <Check label="ABHA ID required at registration" checked={sec("registration").require_abha}
            onChange={setSec("registration", "require_abha")} />
          <Button size="sm" onClick={() => save("registration")}>Save registration</Button>
        </Panel>

        <Panel title="Timings" icon={Clock3} collapsible>
          <div className="grid sm:grid-cols-2 gap-2">
            <F label="OPD days (comma separated)"
              value={(sec("timings").opd_days || []).join(", ")}
              onChange={(v) => setSec("timings", "opd_days")(parseList(v))} />
            <F label="Timezone" value={sec("timings").timezone} onChange={setSec("timings", "timezone")} />
            <F label="OPD start (HH:MM)" value={sec("timings").opd_start} onChange={setSec("timings", "opd_start")} />
            <F label="OPD end (HH:MM)" value={sec("timings").opd_end} onChange={setSec("timings", "opd_end")} />
            <F label="Visiting hours" value={sec("timings").visiting_hours} onChange={setSec("timings", "visiting_hours")} />
            <F label="Lab hours" value={sec("timings").lab_hours} onChange={setSec("timings", "lab_hours")} />
            <F label="Pharmacy hours" value={sec("timings").pharmacy_hours} onChange={setSec("timings", "pharmacy_hours")} />
          </div>
          <Check label="Emergency open 24×7" checked={sec("timings").emergency_24x7}
            onChange={setSec("timings", "emergency_24x7")} />
          <Button size="sm" onClick={() => save("timings")}>Save timings</Button>
        </Panel>
      </div>
      </>)}
      {settingsSection === "billing" && (
      <div className="grid items-start gap-5 lg:grid-cols-2">
        <Panel title="Billing, tax & invoice" icon={Receipt} collapsible defaultOpen>
          <div className="grid sm:grid-cols-2 gap-2">
            <F label="GSTIN" value={sec("tax").gstin} onChange={setSec("tax", "gstin")} />
            <F label="PAN" value={sec("tax").pan} onChange={setSec("tax", "pan")} />
            <F label="State code" value={sec("tax").state_code} onChange={setSec("tax", "state_code")} />
            <F label="Place of supply" value={sec("tax").place_of_supply} onChange={setSec("tax", "place_of_supply")} />
            <F label="Invoice prefix" value={sec("billing").invoice_prefix} onChange={setSec("billing", "invoice_prefix")} />
            <F label="Invoice number length" type="number" value={sec("billing").invoice_padding}
              onChange={(v) => setSec("billing", "invoice_padding")(Number(v))} />
            <F label="Default GST %" type="number" value={sec("billing").default_gst_pct}
              onChange={(v) => setSec("billing", "default_gst_pct")(Number(v))} />
            <F label="Discount approval above %" type="number" value={sec("billing").discount_approval_pct}
              onChange={(v) => setSec("billing", "discount_approval_pct")(Number(v))} />
            <F label="UPI ID (VPA)" value={sec("billing").upi_vpa} onChange={setSec("billing", "upi_vpa")} />
            <F label="UPI payee name" value={sec("billing").upi_payee_name} onChange={setSec("billing", "upi_payee_name")} />
          </div>
          <Area label="Invoice footer" value={sec("billing").invoice_footer}
            onChange={setSec("billing", "invoice_footer")} rows={2} />
          <Area label="Invoice terms" value={sec("billing").invoice_terms}
            onChange={setSec("billing", "invoice_terms")} rows={2} />
          <div className="flex gap-2">
            <Button size="sm" onClick={async () => { await save("tax"); await save("billing"); }}>
              Save billing & tax
            </Button>
          </div>
        </Panel>

        <LetterheadPanel />

        <Panel title="WhatsApp messages" icon={MessageCircle} collapsible>
          <Check label="WhatsApp notifications enabled" checked={sec("whatsapp").enabled}
            onChange={setSec("whatsapp", "enabled")} />
          <Check label="Patient opt-in required" checked={sec("whatsapp").opt_in_required}
            onChange={setSec("whatsapp", "opt_in_required")} />
          <F label="Sender name" value={sec("whatsapp").sender_name} onChange={setSec("whatsapp", "sender_name")} />
          {Object.entries(sec("whatsapp").templates || {}).map(([k, v]) => (
            <Area key={k} label={`${title(k)} template`} value={v} rows={2}
              onChange={(val) => setForm((f) => ({
                ...f, whatsapp: { ...f.whatsapp, templates: { ...f.whatsapp.templates, [k]: val } },
              }))} />
          ))}
          <p className="text-xs text-slate-500">
            Placeholders: {"{name}"}, {"{uhid}"}, {"{hospital}"}, {"{token}"}, {"{department}"}.
          </p>
          <Button size="sm" onClick={() => save("whatsapp")}>Save WhatsApp</Button>
        </Panel>

        <Panel title="Pharmacy settings" icon={Pill} collapsible>
          <p className="text-sm text-slate-600">
            {data.counts.medicines || 0} medicines in catalog. Stock, batches, suppliers and
            dispensing are managed in the Pharmacy module.
          </p>
          <div className="grid sm:grid-cols-2 gap-2">
            <F label="Default medicine GST %" type="number" value={sec("pharmacy").default_gst_pct}
              onChange={(v) => setSec("pharmacy", "default_gst_pct")(Number(v))} />
            <F label="Expiry alert (days)" type="number" value={sec("pharmacy").expiry_alert_days}
              onChange={(v) => setSec("pharmacy", "expiry_alert_days")(Number(v))} />
          </div>
          <Check label="Allow generic substitute" checked={sec("pharmacy").allow_substitute}
            onChange={setSec("pharmacy", "allow_substitute")} />
          <div className="flex gap-2">
            <Button size="sm" onClick={() => save("pharmacy")}>Save pharmacy settings</Button>
            <Link to="/pharmacy"><Button size="sm" variant="outline">Open Pharmacy</Button></Link>
          </div>
        </Panel>
      </div>
      )}
      {settingsSection === "roles" && (
      <Panel title="Roles & module access" icon={ShieldCheck} collapsible defaultOpen>
        <p className="text-xs text-slate-500">
          Tick which roles can write in each module. Admin always keeps access.
          Team members and their roles are managed in Team.
        </p>
        <div className="overflow-x-auto">
          <table className="text-sm w-full">
            <thead>
              <tr className="text-left text-slate-500">
                <th className="py-1 pr-3">Module</th>
                {(data.roles || []).filter((r) => r !== "super_admin").map((r) => (
                  <th key={r} className="py-1 px-2 font-medium">{title(r)}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {(data.modules || []).map((m) => {
                const allowed = sec("roles").module_roles?.[m] || [];
                return (
                  <tr key={m} className="border-t">
                    <td className="py-1.5 pr-3 font-medium">{title(m)}</td>
                    {(data.roles || []).filter((r) => r !== "super_admin").map((r) => (
                      <td key={r} className="py-1.5 px-2">
                        <input type="checkbox" className="h-4 w-4"
                          checked={r === "admin" || allowed.includes(r)}
                          disabled={r === "admin"}
                          onChange={(e) => {
                            const next = e.target.checked
                              ? [...allowed, r] : allowed.filter((x) => x !== r);
                            setForm((f) => ({
                              ...f,
                              roles: { module_roles: { ...f.roles.module_roles, [m]: next } },
                            }));
                          }} />
                      </td>
                    ))}
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
        <Button size="sm" onClick={() => save("roles")}>Save roles</Button>
      </Panel>
      )}
      {settingsSection === "masters" && (
      <div className="grid items-start gap-5 lg:grid-cols-2">
        <MasterManager title="Departments" icon={Building2} endpoint="/hospital/departments"
          idKey="department_id" items={data.departments} reload={reload}
          fields={[{ k: "name", label: "Department name" }, { k: "code", label: "Code" },
                   { k: "description", label: "Description" }]} />
        <MasterManager title="Doctors" icon={Stethoscope} endpoint="/hospital/doctors"
          idKey="doctor_id" items={data.doctors} reload={reload}
          emptyText="No doctors yet — add consultants (login accounts are created in Team)."
          fields={[{ k: "name", label: "Doctor name" },
                   { k: "department", label: "Department", options: deptOptions },
                   { k: "qualification", label: "Qualification" },
                   { k: "registration_number", label: "Medical registration no." },
                   { k: "consultation_fee", label: "Consultation fee ₹", type: "number" },
                   { k: "timings", label: "Timings", placeholder: "Mon-Sat 10am-2pm" },
                   { k: "phone", label: "Phone" }, { k: "email", label: "Email" }]} />
        <MasterManager title="Wards" icon={BedDouble} endpoint="/hospital/wards"
          idKey="ward_id" items={data.board.wards} reload={reload}
          fields={[{ k: "name", label: "Ward name" }, { k: "code", label: "Code" },
                   { k: "floor", label: "Floor" },
                   { k: "department", label: "Department", options: deptOptions }]} />
        <MasterManager title="Beds" icon={BedDouble} endpoint="/hospital/beds"
          idKey="bed_id" items={data.board.beds} reload={reload}
          fields={[{ k: "label", label: "Bed label" },
                   { k: "ward_id", label: "Ward *", options: wardOptions, required: true },
                   { k: "bed_type", label: "Bed type", default: "general",
                     options: ["general", "semi_private", "private", "icu", "hdu", "nicu", "emergency", "isolation"] },
                   { k: "daily_rate", label: "Daily rate ₹", type: "number" }]} />
        <MasterManager title="Tariffs" icon={Receipt} endpoint="/hospital/tariffs"
          idKey="tariff_id" items={data.tariffs} reload={reload}
          emptyText="No tariffs yet — add room, OT, procedure and service charges."
          fields={[{ k: "name", label: "Service / item name" }, { k: "code", label: "Code" },
                   { k: "category", label: "Category", placeholder: "Room / OT / Nursing…", default: "service" },
                   { k: "department", label: "Department", options: deptOptions },
                   { k: "price", label: "Price ₹", type: "number" },
                   { k: "gst_pct", label: "GST %", type: "number" }]} />
        <MasterManager title="Packages" icon={ClipboardList} endpoint="/hospital/packages"
          idKey="package_id" items={data.packages} reload={reload}
          fields={[{ k: "name", label: "Package name" }, { k: "code", label: "Code" },
                   { k: "department", label: "Department", options: deptOptions },
                   { k: "price", label: "Package price ₹", type: "number" },
                   { k: "gst_pct", label: "GST %", type: "number" },
                   { k: "items", label: "Included items (comma separated)", type: "list" }]} />
        <MasterManager title="Lab tests" icon={FlaskConical} endpoint="/hospital/lab/tests"
          idKey="lab_test_id" items={data.labTests} reload={reload}
          fields={[{ k: "name", label: "Test name" }, { k: "code", label: "Code" },
                   { k: "sample_type", label: "Sample type" },
                   { k: "normal_range", label: "Normal range" },
                   { k: "price", label: "Price ₹", type: "number" },
                   { k: "gst_pct", label: "GST %", type: "number" },
                   { k: "turnaround_hours", label: "Turnaround (hours)", type: "number", optional: true }]} />
        <MasterManager title="Radiology services" icon={Scan} endpoint="/hospital/radiology/services"
          idKey="radiology_service_id" items={data.radServices} reload={reload}
          fields={[{ k: "name", label: "Service name" }, { k: "code", label: "Code" },
                   { k: "modality", label: "Modality", default: "X-ray",
                     options: ["X-ray", "Ultrasound", "CT", "MRI", "Mammography", "ECG", "Other"] },
                   { k: "preparation", label: "Patient preparation" },
                   { k: "price", label: "Price ₹", type: "number" },
                   { k: "gst_pct", label: "GST %", type: "number" }]} />
      </div>
      )}
      </div>
    </div>
  );
}

/* --------------------------------------------------------------------- main */

// Canonical hospital nav order — identical to the grouped sidebar in
// AppLayout.jsx (HOSPITAL_NAV, minus Team which is its own route).
// Desktop uses the sidebar only; the in-page tab bar is mobile-only and
// renders fast/more tabs in this same order, so muscle memory transfers.
const TABS = [
  { id: "home", label: "Dashboard", icon: Home, desc: "Live queues, beds, emergency and today’s work — by role." },
  { id: "patient", label: "Patient", icon: Users, desc: "Register, find and open the full patient record." },
  { id: "opd", label: "OPD", icon: Stethoscope, desc: "Tokens, vitals, consultation and prescription." },
  { id: "emergency", label: "Emergency", icon: Siren, desc: "Fast triage, stabilise, admit or refer." },
  { id: "ipd", label: "IPD", icon: BedDouble, desc: "Admissions, bed board, transfer and discharge." },
  { id: "billing", label: "Billing", icon: Receipt, desc: "OPD, lab, IPD final, dues and deposits." },
  { id: "lab", label: "Lab", icon: FlaskConical, desc: "Orders, sample status and reports." },
  { id: "radiology", label: "Radiology", icon: Scan, desc: "Imaging orders and reports." },
  { id: "pharmacy", label: "Pharmacy", icon: Pill, desc: "Prescriptions waiting and dispensing." },
  { id: "nursing", label: "Nursing", icon: HeartPulse, desc: "Vitals, medicines due, rounds and handovers." },
  { id: "ot", label: "OT", icon: Scissors, desc: "Operation list, team, status and notes." },
  { id: "inventory", label: "Inventory", icon: Boxes, desc: "Stock, indents, purchase and issue." },
  { id: "insurance", label: "Insurance", icon: ShieldCheck, desc: "Pre-auth, claims, queries and settlement." },
  { id: "mis", label: "Reports", icon: BarChart3, desc: "Collections, occupancy and hospital reports." },
  { id: "audit", label: "Audit", icon: ScrollText, desc: "Who changed what, and when." },
  { id: "settings", label: "Settings", icon: SettingsIcon, desc: "Hospital profile, masters, roles and letterhead." },
];

// Mobile fast tabs by role: each role's daily modules first, the rest
// under More. Selection only — rendering always follows TABS order above.
const ROLE_FAST_TABS = {
  admin: ["home", "patient", "opd", "emergency", "billing"],
  doctor: ["home", "patient", "opd", "emergency", "ipd"],
  receptionist: ["home", "patient", "opd", "emergency", "billing"],
  nurse: ["home", "patient", "emergency", "ipd", "nursing"],
  pharmacist: ["home", "patient", "pharmacy", "inventory"],
  lab_tech: ["home", "patient", "lab", "radiology"],
  accountant: ["home", "patient", "billing", "insurance", "mis"],
};
const DEFAULT_FAST_TABS = ROLE_FAST_TABS.admin;

// Patient flow stepper: current step is derived from the open tab, earlier
// steps show as done, and each step navigates (Done clears the patient).
const FLOW_STEPS = [
  { label: "Patient", tab: "patient", tabs: ["home", "patient"] },
  { label: "OPD / Emergency", tab: "opd", tabs: ["opd", "emergency"] },
  { label: "Lab · Pharmacy", tab: "lab", tabs: ["lab", "radiology", "pharmacy", "nursing", "ot", "inventory"] },
  { label: "Admit / Billing", tab: "billing", tabs: ["ipd", "billing", "insurance"] },
  { label: "Done", tab: null, tabs: [] },
];
const flowStepForTab = (id) => FLOW_STEPS.findIndex((st) => st.tabs.includes(id));

// Tab -> RBAC module (backend /hospital/permissions read_modules).
// Dashboard + Patient are for every hospital role; money/clinical tabs hide
// for roles without access. Backend still enforces every API call.
const TAB_MODULE = {
  opd: "opd", ipd: "ipd", nursing: "nursing",
  emergency: "emergency", ot: "ot", lab: "lab", radiology: "radiology",
  pharmacy: "pharmacy", inventory: "inventory", billing: "billing",
  insurance: "insurance", mis: "mis", audit: "audit", settings: "settings",
};

export default function Hospital() {
  const [searchParams, setSearchParams] = useSearchParams();
  const rawTabParam = searchParams.get("tab") || "home";
  // Overview merged into Dashboard; Registration + Patient history merged
  // into one Patient tab (old ?tab=journey / ?tab=front-office links keep working).
  const tabParam = rawTabParam === "dashboard" ? "home"
    : (rawTabParam === "journey" || rawTabParam === "front-office") ? "patient" : rawTabParam;
  const patientView = searchParams.get("view")
    || (rawTabParam === "front-office" ? "new" : searchParams.get("patient") ? "history" : "find");
  const tab = TABS.some((t) => t.id === tabParam) ? tabParam : "home";
  const [locked, setLocked] = useState(false);
  const [perms, setPerms] = useState(null); // null = not loaded yet
  const [checking, setChecking] = useState(true);
  const [enriched, setEnriched] = useState(null);
  const [showMore, setShowMore] = useState(false);
  const [paletteOpen, setPaletteOpen] = useState(false);
  const [quickNewOpen, setQuickNewOpen] = useState(false);
  const [paletteQ, setPaletteQ] = useState("");
  const [paletteResults, setPaletteResults] = useState([]);
  const [recentPatients, setRecentPatients] = useState(() => {
    try { return JSON.parse(localStorage.getItem("hedesk_recent_patients") || "[]"); } catch { return []; }
  });

  const urlPatient = patientFromParams(searchParams);
  const patientContext = urlPatient
    ? { ...urlPatient, ...(enriched?.patient_id === urlPatient.patient_id ? enriched : {}) }
    : null;

  // Enrich name/UHID/phone when arriving with only a patient id (deep link,
  // role-home Journey/Consult buttons) so the context bar is never blank.
  useEffect(() => {
    if (!urlPatient?.patient_id || urlPatient.name) return;
    let alive = true;
    api.get(`/patients/${urlPatient.patient_id}`)
      .then(({ data }) => {
        const pt = data?.patient || data;
        if (alive && pt?.patient_id) {
          setEnriched({ patient_id: pt.patient_id, name: pt.name || "",
            uhid: pt.uhid || urlPatient.uhid, phone: pt.phone || urlPatient.phone });
        }
      })
      .catch(() => {});
    return () => { alive = false; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [urlPatient?.patient_id, urlPatient?.name]);

  const go = useCallback((id, extra = {}) => {
    const { clearPatient, ...rest } = extra;
    const params = { tab: id };
    if (!clearPatient) {
      // Carry the current patient into the next module — no re-search.
      PATIENT_PARAM_KEYS.forEach((k) => {
        const v = searchParams.get(k);
        if (v) params[k] = v;
      });
      // Switching to a different patient without identity details: drop the
      // old patient's name/UHID/token so nothing stale is shown.
      if (rest.patient && rest.patient !== searchParams.get("patient") && !rest.pname) {
        ["pname", "uhid", "phone", "token", "token_id", "dept", "doctor"]
          .forEach((k) => delete params[k]);
      }
      if (rest.patient === "") PATIENT_PARAM_KEYS.forEach((k) => delete params[k]);
    }
    Object.entries(rest).forEach(([k, v]) => {
      if (v === "" || v == null) delete params[k]; else params[k] = v;
    });
    setSearchParams(params);
  }, [searchParams, setSearchParams]);

  const setPatientContext = useCallback((pt, extra = {}) => {
    const params = { tab };
    const bill = searchParams.get("bill");
    if (bill) params.bill = bill;
    if (pt?.patient_id) {
      Object.assign(params, patientToParams({ ...pt, ...extra }));
      // Recent patients: one tap back to last patients, no re-search.
      setRecentPatients((prev) => {
        const next = [{ patient_id: pt.patient_id, name: pt.name || "", uhid: pt.uhid || "", phone: pt.phone || "" },
          ...prev.filter((r) => r.patient_id !== pt.patient_id)].slice(0, 6);
        try { localStorage.setItem("hedesk_recent_patients", JSON.stringify(next)); } catch {}
        return next;
      });
    }
    setSearchParams(params);
  }, [tab, searchParams, setSearchParams]);
  const clearPatient = useCallback(() => {
    setEnriched(null);
    go("patient", { clearPatient: true, view: "new" });
  }, [go]);

  // Keyboard-first (case-study: power users 40% faster): Ctrl/Cmd+K opens
  // patient search from anywhere; Alt+1..5 jumps Dashboard/Patient/OPD/
  // Billing/Emergency. Ignored while typing, except Ctrl+K / Esc.
  useEffect(() => {
    const onKey = (e) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") {
        e.preventDefault(); setPaletteOpen((v) => !v); return;
      }
      if (e.key === "Escape") { setPaletteOpen(false); return; }
      const tag = (e.target?.tagName || "").toLowerCase();
      if (tag === "input" || tag === "textarea" || tag === "select" || e.target?.isContentEditable) return;
      if (e.altKey && ["1", "2", "3", "4", "5"].includes(e.key)) {
        e.preventDefault();
        go(["home", "patient", "opd", "emergency", "ipd"][Number(e.key) - 1]);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [go]);
  useEffect(() => {
    if (!paletteOpen || paletteQ.trim().length < 2) { setPaletteResults([]); return; }
    const h = setTimeout(() => {
      api.get("/patients", { params: { q: paletteQ.trim(), limit: 8 } })
        .then(({ data }) => setPaletteResults(itemsOf(data)))
        .catch(() => setPaletteResults([]));
    }, 250);
    return () => clearTimeout(h);
  }, [paletteOpen, paletteQ]);

  useEffect(() => {
    let alive = true;
    api.get("/hospital/permissions").then(({ data }) => { if (alive) setPerms(data); }).catch(() => {});
    api.get("/hospital/status")
      .then(() => { if (alive) setLocked(false); })
      .catch((e) => {
        // 402 = hospital plan not active -> upsell. Other errors: still show
        // the hub; each tab surfaces its own load error.
        if (alive && e?.response?.status === 402) setLocked(true);
      })
      .finally(() => { if (alive) setChecking(false); });
    return () => { alive = false; };
  }, []);

  if (checking) return <Spinner />;
  if (locked) return (
    <div className="p-6 lg:p-10 max-w-3xl mx-auto" data-testid="hospital-locked">
      <h1 className="text-3xl font-bold mb-3">Hospital management</h1>
      <p className="text-slate-600 mb-6">Beds, admissions, IPD billing, discharge, nursing, OT, lab and insurance — at clinic price.</p>
      <Card><CardContent className="p-8">
        <div className="text-4xl font-bold">₹1,399<span className="text-base text-slate-500">/month</span></div>
        <div className="text-emerald-700 text-sm mt-2">Annual ₹13,990 — pay for 10 months, get 12.</div>
        <Button className="mt-6" onClick={() => (window.location.href = "/billing/upgrade")}>Upgrade to Hospital</Button>
      </CardContent></Card>
    </div>
  );

  const canTab = (id) => {
    const mod = TAB_MODULE[id];
    if (!mod || !perms?.read_modules) return true; // home/patient, or perms not loaded (backend enforces)
    return !!perms.read_modules[mod];
  };
  const canRegister = !perms?.read_modules || !!perms.read_modules.front_office;
  const visibleTabs = TABS.filter((t) => canTab(t.id));
  const tabDenied = !canTab(tab);
  const active = TABS.find((t) => t.id === tab);
  const FAST = ROLE_FAST_TABS[perms?.role] || DEFAULT_FAST_TABS;
  const fastTabs = visibleTabs.filter((t) => FAST.includes(t.id));
  const moreTabs = visibleTabs.filter((t) => !FAST.includes(t.id));
  return (
    <div className="hospital-page mx-auto max-w-[1440px] p-4 fade-in sm:p-6 lg:p-8" data-testid="hospital-page">
      <div className="mb-4 flex flex-wrap items-center justify-between gap-3" data-testid="hospital-header">
        <div className="flex min-w-0 items-baseline gap-2.5">
          <span className="hospital-eyebrow shrink-0">
            <Building2 className="h-3.5 w-3.5" /> Hospital
          </span>
          <h1 className="truncate text-xl font-bold leading-tight tracking-tight text-slate-900">
            {active?.label || "Hospital"}
          </h1>
          {active?.desc && <p className="hidden max-w-md truncate text-[13px] text-slate-500 xl:block" title={active.desc}>{active.desc}</p>}
        </div>
        <div className="flex w-full flex-wrap items-center gap-2 sm:w-auto">
        {canRegister && (
          <Button className="h-9 px-4 shadow-sm" data-testid="hospital-new-patient"
            onClick={() => setQuickNewOpen(true)}>
            <UserPlus className="mr-1.5 h-4 w-4" /> New patient
          </Button>
        )}
        <button type="button" onClick={() => setPaletteOpen(true)} data-testid="hospital-search-patient"
          className="flex w-full items-center gap-2 rounded-lg border border-slate-200 bg-white px-3 py-2 text-sm text-slate-500 shadow-card transition-colors hover:border-blue-200 hover:bg-blue-50/50 sm:w-[300px]">
          <Search className="h-4 w-4 shrink-0 text-slate-400" />
          <span className="flex-1 truncate text-left">Search patient — name, phone, UHID</span>
          <kbd className="shrink-0 rounded-md border border-slate-200 bg-slate-50 px-1.5 py-0.5 text-[11px] font-medium text-slate-500">Ctrl K</kbd>
        </button>
        </div>
      </div>
      <div className="hospital-tabbar mb-4 md:hidden" data-testid="hospital-tabs" role="tablist" aria-label="Hospital sections">
        {fastTabs.map((t) => (
          <button key={t.id} type="button" onClick={() => go(t.id)} data-testid={`hospital-tab-${t.id}`}
            role="tab" aria-selected={tab === t.id}
            className={`hospital-tab ${tab === t.id ? "hospital-tab-active" : ""}`}>
            <t.icon className="w-4 h-4" /> {t.label}
          </button>
        ))}
        <button type="button" onClick={() => setShowMore((v) => !v)} data-testid="hospital-tab-more"
          aria-expanded={showMore}
          className="hospital-tab">
          {showMore ? "Less" : "More"} ▾
        </button>
        {(showMore || moreTabs.some((t) => t.id === tab)) && moreTabs.map((t) => (
          <button key={t.id} type="button" onClick={() => go(t.id)} data-testid={`hospital-tab-${t.id}`}
            role="tab" aria-selected={tab === t.id}
            className={`hospital-tab ${tab === t.id ? "hospital-tab-active" : ""}`}>
            <t.icon className="w-4 h-4" /> {t.label}
          </button>
        ))}
      </div>
      {!patientContext && recentPatients.length > 0 && (
        <div className="mb-4 flex flex-wrap items-center gap-1.5" data-testid="recent-patients">
          <span className="text-xs font-semibold uppercase tracking-wide text-slate-400">Recent</span>
          {recentPatients.map((r) => (
            <button key={r.patient_id} type="button"
              onClick={() => go("patient", { view: "history", ...patientToParams(r) })}
              className="rounded-full border border-slate-200 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 shadow-card transition-colors hover:border-blue-200 hover:bg-blue-50">
              {r.name || "Patient"}{r.uhid ? ` · ${r.uhid}` : ""}
            </button>
          ))}
        </div>
      )}
      {patientContext && (() => {
        const currentStep = flowStepForTab(tab);
        return (
        <div className="mb-3 flex flex-wrap items-center gap-1 text-xs font-medium text-slate-500" data-testid="patient-flow-stepper">
          {FLOW_STEPS.map((step, i) => {
            const isCurrent = i === currentStep;
            const isDone = currentStep > i;
            const denied = step.tab ? !canTab(step.tab) : false;
            return (
            <span key={step.label} className="flex items-center gap-1">
              <button type="button" disabled={denied} data-testid={`flow-step-${i}`}
                aria-current={isCurrent ? "step" : undefined}
                onClick={() => (step.tab
                  ? go(step.tab, step.tab === "billing" ? { bill: "opd" } : step.tab === "patient" ? { view: "history" } : {})
                  : clearPatient())}
                className={`flex items-center gap-1 rounded-full px-2.5 py-1 transition-colors disabled:opacity-40 ${
                  isCurrent ? "bg-blue-600 text-white"
                    : isDone ? "bg-emerald-50 text-emerald-700 hover:bg-emerald-100"
                    : "bg-slate-100 hover:bg-blue-50 hover:text-blue-700"}`}>
                {isDone && <CheckCircle2 className="w-3.5 h-3.5" />}{step.label}
              </button>
              {i < FLOW_STEPS.length - 1 && <ArrowRight className="w-3 h-3 text-slate-300" />}
            </span>
            );
          })}
        </div>
        );
      })()}
      <PatientContextBar patient={patientContext} go={go} onClear={clearPatient} canTab={canTab} />
      {paletteOpen && (
        <div className="fixed inset-0 z-50 bg-slate-900/40 p-4 backdrop-blur-[2px]" onClick={() => setPaletteOpen(false)} data-testid="patient-palette">
          <div className="mx-auto mt-16 max-w-xl overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-lg" onClick={(e) => e.stopPropagation()}>
            <div className="flex items-center gap-2 border-b border-slate-100 px-4 py-3">
              <Search className="w-4 h-4 text-slate-400" />
              <input autoFocus value={paletteQ} onChange={(e) => setPaletteQ(e.target.value)}
                placeholder="Search patient — name, phone, UHID, ABHA"
                className="w-full text-sm outline-none" data-testid="patient-palette-input" />
              <kbd className="rounded border border-slate-200 bg-slate-50 px-1.5 text-xs text-slate-500">Esc</kbd>
            </div>
            <div className="max-h-80 overflow-y-auto p-2">
              {(paletteQ.trim().length >= 2 ? paletteResults : recentPatients).map((pt) => (
                <button key={pt.patient_id} type="button"
                  onClick={() => { setPaletteOpen(false); setPaletteQ(""); go("patient", { view: "history", ...patientToParams(pt) }); }}
                  className="w-full rounded-xl px-3.5 py-3 text-left text-sm transition-colors hover:bg-blue-50">
                  <span className="font-semibold text-slate-900">{pt.name || "Patient"}</span>
                  <span className="text-xs text-slate-500">{pt.uhid ? ` · UHID ${pt.uhid}` : ""}{pt.phone ? ` · ${pt.phone}` : ""}</span>
                </button>
              ))}
              {paletteQ.trim().length >= 2 && !paletteResults.length && (
                <p className="px-3 py-4 text-sm text-slate-500">No patient found. <button type="button" className="font-semibold text-blue-700 underline"
                  onClick={() => { setPaletteOpen(false); go("patient", { view: "new", clearPatient: true }); }}>Register new patient</button></p>
              )}
              {paletteQ.trim().length < 2 && !recentPatients.length && (
                <p className="px-3 py-4 text-sm text-slate-500">Type 2+ letters to search. Recent patients will appear here.</p>
              )}
            </div>
          </div>
        </div>
      )}
      {tabDenied && (
        <Card data-testid="hospital-tab-denied"><CardContent className="p-8 text-center">
          <ShieldCheck className="w-8 h-8 mx-auto mb-3 text-slate-400" />
          <div className="font-semibold text-slate-900">No access to {active?.label}</div>
          <p className="text-sm text-slate-500 mt-1">Your role{perms?.role_label ? ` (${perms.role_label})` : ""} cannot open this section. Ask your admin if you need it.</p>
          <Button className="mt-4" onClick={() => go("home")}>Go to Dashboard</Button>
        </CardContent></Card>
      )}
      {!tabDenied && tab === "home" && <RoleHomeTab go={go} canTab={canTab} onQuickNew={canRegister ? () => setQuickNewOpen(true) : null} />}
      {!tabDenied && tab === "patient" && (
        <div className="space-y-4" data-testid="hospital-patient-tab">
          <div className="flex w-fit max-w-full flex-wrap gap-1 rounded-2xl border border-slate-200/80 bg-white p-1.5 shadow-card" data-testid="patient-views">
            {[["new", "New patient", UserPlus], ["find", "Find patient", Search], ["history", "History", Waypoints]].map(([v, label, Icon]) => (
              <button key={v} type="button" onClick={() => go("patient", { view: v })} data-testid={`patient-view-${v}`}
                aria-pressed={patientView === v}
                className={`hospital-tab ${patientView === v ? "hospital-tab-active" : ""}`}>
                <Icon className="w-4 h-4" /> {label}
              </button>
            ))}
          </div>
          {patientView === "new" && (canRegister
            ? <FrontOfficeTab go={go} onPatient={setPatientContext} onDone={clearPatient} />
            : <Card><CardContent className="p-8 text-center"><div className="font-semibold text-slate-900">No access to registration</div><p className="text-sm text-slate-500 mt-1">Your role cannot register patients. Use Find patient / History.</p></CardContent></Card>)}
          {patientView !== "new" && <JourneyTab go={go} initialPatientId={searchParams.get("patient") || ""} onPatient={setPatientContext} />}
        </div>
      )}
      {!tabDenied && tab === "opd" && <OpdTab go={go} patientContext={patientContext} onPatient={setPatientContext} />}
      {!tabDenied && tab === "ipd" && <IpdTab patientContext={patientContext} onPatient={setPatientContext} />}
      {!tabDenied && tab === "nursing" && <NursingTab />}
      {!tabDenied && tab === "emergency" && <EmergencyTab patientContext={patientContext} />}
      {!tabDenied && tab === "ot" && <OtTab />}
      {!tabDenied && tab === "lab" && <LabTab go={go} patientContext={patientContext} onPatient={setPatientContext} />}
      {!tabDenied && tab === "radiology" && <RadiologyTab go={go} patientContext={patientContext} onPatient={setPatientContext} />}
      {!tabDenied && tab === "pharmacy" && <PharmacyTab />}
      {!tabDenied && tab === "inventory" && <InventoryTab />}
      {!tabDenied && tab === "billing" && <BillingTab go={go} patientContext={patientContext} onPatient={setPatientContext} initialSection={searchParams.get("bill") || "opd"} />}
      {!tabDenied && tab === "insurance" && <InsuranceTab />}
      {!tabDenied && tab === "mis" && <MisTab />}
      {!tabDenied && tab === "audit" && <AuditTab />}
      {!tabDenied && tab === "settings" && <SettingsTab />}
      <QuickNewPatient open={quickNewOpen} mode="hospital" onClose={() => setQuickNewOpen(false)}
        onSaved={(pt, res) => setPatientContext(pt, {
          token_number: res?.token?.token_number, token_id: res?.token?.token_id,
          department: res?.token?.department,
        })}
        actions={[
          { id: "opd", label: "OPD", sub: "Doctor visit" },
          { id: "lab", label: "Lab", sub: "Order tests" },
          { id: "ipd", label: "Admit", sub: "IPD · pick a bed" },
          { id: "emergency", label: "Emergency", sub: "Triage now" },
          { id: "billing", label: "Billing", sub: "OPD / Lab / dues" },
          { id: "record", label: "Patient record", sub: "Full history" },
        ]}
        onNext={(id) => id === "record" ? go("patient", { view: "history" })
          : go(id, id === "billing" ? { bill: "opd" } : {})} />
    </div>
  );
}
