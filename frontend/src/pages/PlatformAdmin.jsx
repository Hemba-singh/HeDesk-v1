import React, { useEffect, useMemo, useState } from "react";
import {
  AlertTriangle,
  Building2,
  ChevronRight,
  CircleDollarSign,
  Clock3,
  LayoutDashboard,
  LogOut,
  ReceiptText,
  RefreshCw,
  Search,
  Settings,
  ShieldCheck,
  Users,
  Gift,
  TicketPercent,
  HeartPulse,
  Megaphone,
  Eye,
} from "lucide-react";
import { padminApi, setPadminToken, formatApiErrorDetail, formatINR } from "../lib/api";
import { toast } from "sonner";

const FEATURES = [
  ["pharmacy", "Pharmacy"],
  ["whatsapp", "WhatsApp"],
  ["templates", "Templates"],
  ["microsite", "Microsite"],
  ["patient_app", "Patient app"],
];

const fmtDate = (value) => value
  ? new Date(value).toLocaleString("en-IN", { dateStyle: "medium", timeStyle: "short" })
  : "—";

function Status({ value }) {
  const v = String(value || "unknown").toLowerCase();
  const color =
    ["active", "completed", "paid", "trial"].includes(v) ? "bg-emerald-400/10 text-emerald-300 border-emerald-400/20"
    : ["suspended", "failed", "cancelled", "expired"].includes(v) ? "bg-red-400/10 text-red-300 border-red-400/20"
    : ["pending", "processing", "expiring"].includes(v) ? "bg-amber-400/10 text-amber-300 border-amber-400/20"
    : "bg-slate-400/10 text-slate-300 border-slate-400/20";
  return <span className={`inline-flex rounded border px-2 py-0.5 text-xs font-semibold capitalize ${color}`}>{v}</span>;
}

export default function PlatformAdmin() {
  const [admin, setAdmin] = useState(null);
  const [booting, setBooting] = useState(true);
  const [login, setLogin] = useState({ email: "", password: "" });
  const [loggingIn, setLoggingIn] = useState(false);
  const [tab, setTab] = useState("dashboard");
  const [dashboard, setDashboard] = useState(null);
  const [clinics, setClinics] = useState([]);
  const [clinic, setClinic] = useState(null);
  const [refunds, setRefunds] = useState([]);
  const [activity, setActivity] = useState([]);
  const [loading, setLoading] = useState(false);
  const [loadError, setLoadError] = useState("");
  const [reloadKey, setReloadKey] = useState(0);
  const [search, setSearch] = useState("");
  const [reason, setReason] = useState("");
  const [manualAmount, setManualAmount] = useState("");
  const [manualReference, setManualReference] = useState("");
  const [note, setNote] = useState("");
  const [sessions, setSessions] = useState([]);
  const [referrals, setReferrals] = useState(null);
  const [coupons, setCoupons] = useState([]);
  const [couponForm, setCouponForm] = useState({ code: "", type: "percent", value: 20, max_redemptions: 10, expires_at: "", annual_only: true, first_payment_only: true });
  const [typeFilter, setTypeFilter] = useState("");
  const [stateFilter, setStateFilter] = useState("");
  const [planFilter, setPlanFilter] = useState("");
  const [manualPlan, setManualPlan] = useState("");
  const [manualDays, setManualDays] = useState(30);
  const [health, setHealth] = useState(null);
  const [broadcasts, setBroadcasts] = useState([]);
  const [bcast, setBcast] = useState({ title: "", channel: "email", segment: "trial_expiring", subject: "", message: "" });
  const [bcastPreview, setBcastPreview] = useState(null);
  const [impMode, setImpMode] = useState("read_only");

  const loadDashboard = async () => {
    const { data } = await padminApi.get("/padmin/dashboard");
    setDashboard(data);
  };
  const loadClinics = async (q = search) => {
    const params = { q, limit: 200 };
    if (typeFilter) params.account_type = typeFilter;
    if (stateFilter) params.state = stateFilter;
    if (planFilter) params.plan = planFilter;
    const { data } = await padminApi.get("/padmin/clinics", { params });
    setClinics(data.items || []);
  };
  const loadReferrals = async () => {
    const { data } = await padminApi.get("/padmin/referrals");
    setReferrals(data);
  };
  const loadRefunds = async () => {
    const { data } = await padminApi.get("/padmin/refunds", { params: { limit: 200 } });
    setRefunds(data.items || []);
  };
  const loadCoupons = async () => {
    const { data } = await padminApi.get("/padmin/coupons");
    setCoupons(data.items || []);
  };
  const createCoupon = async () => {
    try {
      await padminApi.post("/padmin/coupons", {
        code: couponForm.code.trim().toUpperCase(),
        type: couponForm.type,
        value: Number(couponForm.value),
        plan_ids: couponForm.annual_only ? ["basic_annual", "pro_annual", "hospital_annual"] : [],
        first_payment_only: couponForm.first_payment_only,
        max_redemptions: couponForm.max_redemptions ? Number(couponForm.max_redemptions) : null,
        expires_at: couponForm.expires_at ? new Date(couponForm.expires_at).toISOString() : null,
      });
      toast.success("Coupon created");
      setCouponForm({ ...couponForm, code: "" });
      await loadCoupons();
    } catch (e) {
      toast.error(formatApiErrorDetail(e.response?.data?.detail) || "Could not create coupon");
    }
  };
  const toggleCoupon = async (coupon) => {
    try {
      await padminApi.post(`/padmin/coupons/${coupon.code}/${coupon.active ? "disable" : "enable"}`);
      await loadCoupons();
    } catch (e) {
      toast.error(formatApiErrorDetail(e.response?.data?.detail) || "Failed");
    }
  };
  const loadActivity = async () => {
    const { data } = await padminApi.get("/padmin/activity", { params: { limit: 200 } });
    setActivity(data.items || []);
  };
  const loadHealth = async () => {
    const { data } = await padminApi.get("/padmin/health-alerts");
    setHealth(data);
  };
  const loadBroadcasts = async () => {
    const { data } = await padminApi.get("/padmin/broadcasts");
    setBroadcasts(data.items || []);
  };
  const loadSessions = async () => {
    const { data } = await padminApi.get("/padmin/auth/sessions");
    setSessions(data.items || []);
  };

  useEffect(() => {
    (async () => {
      try {
        const { data } = await padminApi.get("/padmin/auth/me");
        setAdmin(data);
      } catch {
        setPadminToken(null);
        setAdmin(null);
      } finally {
        setBooting(false);
      }
    })();
  }, []);

  useEffect(() => {
    if (!admin) return;
    setLoading(true);
    setLoadError("");
    // The table loaders intentionally run whenever the active tab changes.
    const loadTab = tab === "dashboard" ? loadDashboard()
      : tab === "clinics" ? loadClinics()
      : tab === "referrals" ? loadReferrals()
      : tab === "refunds" ? loadRefunds()
      : tab === "coupons" ? loadCoupons()
      : tab === "activity" ? loadActivity()
      : tab === "health" ? loadHealth()
      : tab === "broadcasts" ? loadBroadcasts()
      : tab === "settings" ? loadSessions()
      : Promise.resolve();
    loadTab
      .catch((error) => {
        const message = formatApiErrorDetail(error.response?.data?.detail);
        setLoadError(message);
        if (error.response?.status === 401) {
          setPadminToken(null);
          setAdmin(null);
          toast.error("Your admin session ended. Please sign in again.");
        }
      })
      .finally(() => setLoading(false));
  }, [admin, tab, reloadKey]);

  useEffect(() => {
    if (!admin || tab !== "clinics") return;
    const timer = setTimeout(() => loadClinics(), 250);
    // Search is debounced separately from the initial tab load.
    // eslint-disable-next-line react-hooks/exhaustive-deps
    return () => clearTimeout(timer);
  }, [search, typeFilter, stateFilter, planFilter]);

  const idleRemaining = useMemo(() => admin?.session?.idle_timeout_seconds || 1800, [admin]);

  useEffect(() => {
    if (!admin) return;
    let activityAt = Date.now();
    const mark = () => { activityAt = Date.now(); };
    ["click", "keydown", "mousemove", "touchstart"].forEach((e) => window.addEventListener(e, mark, { passive: true }));
    const timer = setInterval(async () => {
      if (Date.now() - activityAt >= idleRemaining * 1000) return;
      try { await padminApi.get("/padmin/auth/me"); } catch {
        setPadminToken(null);
        setAdmin(null);
        toast.error("Session ended");
      }
    }, 60000);
    return () => {
      ["click", "keydown", "mousemove", "touchstart"].forEach((e) => window.removeEventListener(e, mark));
      clearInterval(timer);
    };
  }, [admin, idleRemaining]);

  const signIn = async (e) => {
    e.preventDefault();
    setLoggingIn(true);
    try {
      const { data } = await padminApi.post("/padmin/auth/login", login);
      setPadminToken(data.token);
      setAdmin(data);
    } catch (e) {
      toast.error(e.response?.data?.detail || "Sign-in failed");
    } finally {
      setLoggingIn(false);
    }
  };

  const logout = async () => {
    try {
      await padminApi.post("/padmin/auth/logout");
    } finally {
      setPadminToken(null);
      setAdmin(null);
    }
  };

  const openClinic = async (id) => {
    setLoading(true);
    try {
      const { data } = await padminApi.get(`/padmin/clinics/${id}`);
      setClinic(data);
      setTab("clinic");
    } catch (e) {
      toast.error(e.response?.data?.detail || "Could not open clinic");
    } finally {
      setLoading(false);
    }
  };

  const clinicAction = async (path, body = {}) => {
    if (!clinic) return;
    if (["suspend", "restore", "plan", "extend-trial"].includes(path) && reason.trim().length < 3) {
      toast.error("A reason is required");
      return;
    }
    setLoading(true);
    try {
      const method = path === "plan" ? "put" : "post";
      const url = path === "plan"
        ? `/padmin/clinics/${clinic.clinic.clinic_id}/plan`
        : `/padmin/clinics/${clinic.clinic.clinic_id}/${path}`;
      await padminApi[method](url, { reason, ...body });
      await openClinic(clinic.clinic.clinic_id);
      setReason("");
      toast.success("Clinic updated");
    } catch (e) {
      toast.error(e.response?.data?.detail || "Action failed");
    } finally {
      setLoading(false);
    }
  };

  const setFeature = async (feature, enabled) => {
    try {
      await padminApi.put(`/padmin/clinics/${clinic.clinic.clinic_id}/features`, { [feature]: enabled });
      await openClinic(clinic.clinic.clinic_id);
      toast.success(`${feature} ${enabled ? "enabled" : "disabled"}`);
    } catch (e) {
      toast.error(e.response?.data?.detail || "Could not update switch");
    }
  };

  const addNote = async () => {
    if (!clinic || note.trim().length < 1) return;
    try {
      await padminApi.post(`/padmin/clinics/${clinic.clinic.clinic_id}/notes`, { note });
      await openClinic(clinic.clinic.clinic_id);
      setNote("");
      toast.success("Note added");
    } catch (e) {
      toast.error(e.response?.data?.detail || "Could not add note");
    }
  };

  const manualPayment = async () => {
    const amount = Number(manualAmount);
    if (!clinic || !Number.isFinite(amount) || amount <= 0) {
      toast.error("Enter a valid payment amount");
      return;
    }
    try {
      await padminApi.post(`/padmin/clinics/${clinic.clinic.clinic_id}/manual-payment`, {
        amount,
        method: "bank_transfer",
        reference: manualReference,
        plan_id: manualPlan || null,
        extend_days: Number(manualDays) || 0,
      });
      await openClinic(clinic.clinic.clinic_id);
      setManualAmount("");
      setManualReference("");
      toast.success("Manual payment recorded");
    } catch (e) {
      toast.error(e.response?.data?.detail || "Could not record payment");
    }
  };

  const refundPayment = async (sessionId) => {
    if (reason.trim().length < 3) {
      toast.error("A refund reason is required");
      return;
    }
    if (!window.confirm("Refund this payment? This action cannot be undone.")) return;
    try {
      await padminApi.post(`/padmin/payments/${sessionId}/refund`, { reason });
      await openClinic(clinic.clinic.clinic_id);
      setReason("");
      toast.success("Refund submitted");
    } catch (e) {
      toast.error(e.response?.data?.detail || "Refund failed");
    }
  };

  const setPayout = async (clinicId, status) => {
    const reasonText = window.prompt(`Reason for marking payout ${status}?`);
    if (!reasonText || reasonText.trim().length < 3) return;
    try {
      await padminApi.put(`/padmin/referrals/${clinicId}/payout`, { status, reason: reasonText });
      await loadReferrals();
      toast.success("Referral payout updated");
    } catch (e) {
      toast.error(e.response?.data?.detail || "Could not update payout");
    }
  };

  const impersonate = async () => {
    if (!clinic) return;
    if (reason.trim().length < 3) { toast.error("A reason is required to log in as this clinic"); return; }
    if (!window.confirm(`Log in as ${clinic.clinic.name} (${impMode === "full" ? "FULL access" : "read-only"}, 15 minutes)? This is audit-logged.`)) return;
    try {
      const { data } = await padminApi.post(`/padmin/clinics/${clinic.clinic.clinic_id}/impersonate`, { reason, mode: impMode, minutes: 15 });
      toast.success(`Impersonating ${data.clinic_name} until ${fmtDate(data.expires_at)}`);
      window.location.href = data.redirect_to || "/dashboard";
    } catch (e) { toast.error(e.response?.data?.detail || "Impersonation failed"); }
  };

  const ackAlert = async (a) => {
    const noteText = window.prompt(`Snooze "${a.type}" for ${a.clinic_name} for 7 days. Note (optional):`);
    if (noteText === null) return;
    try {
      await padminApi.post(`/padmin/health-alerts/${a.clinic_id}/${a.type}/acknowledge`, { note: noteText || null, snooze_days: 7 });
      await loadHealth(); toast.success("Alert snoozed 7 days");
    } catch (e) { toast.error(e.response?.data?.detail || "Could not snooze alert"); }
  };

  const healthDigest = async () => {
    try {
      const { data } = await padminApi.post("/padmin/health-alerts/digest");
      toast.success(`Digest emailed: ${data.summary.total} alerts, ${data.summary.high} high`);
    } catch (e) { toast.error(e.response?.data?.detail || "Digest failed"); }
  };

  const previewBroadcast = async () => {
    try {
      const { data } = await padminApi.post("/padmin/broadcasts/preview", { segment: bcast.segment, channel: bcast.channel });
      setBcastPreview(data);
    } catch (e) { toast.error(e.response?.data?.detail || "Preview failed"); }
  };

  const createBroadcast = async () => {
    if (!bcastPreview) { toast.error("Preview recipients first"); return; }
    if (!window.confirm(`Save DRAFT for ${bcastPreview.eligible} recipients (${bcast.segment} via ${bcast.channel})? Drafts do not send.`)) return;
    try {
      await padminApi.post("/padmin/broadcasts", bcast);
      await loadBroadcasts(); toast.success("Draft saved — confirm it below to queue");
    } catch (e) { toast.error(e.response?.data?.detail || "Could not save draft"); }
  };

  const confirmBroadcast = async (b) => {
    if (!window.confirm(`Queue "${b.title}" to segment ${b.segment} via ${b.channel}? Opted-out clinics are excluded automatically.`)) return;
    try {
      const { data } = await padminApi.post(`/padmin/broadcasts/${b.broadcast_id}/confirm`, { confirm: true });
      toast.success(`Queued ${data.recipients} recipients`);
      await loadBroadcasts();
    } catch (e) {
      const detail = e.response?.data?.detail || "Confirm failed";
      if (e.response?.status === 409 && window.confirm(`${detail} Override cooldown?`)) {
        try {
          const { data } = await padminApi.post(`/padmin/broadcasts/${b.broadcast_id}/confirm`, { confirm: true, force: true });
          toast.success(`Queued ${data.recipients} recipients`); await loadBroadcasts();
        } catch (e2) { toast.error(e2.response?.data?.detail || "Confirm failed"); }
      } else toast.error(detail);
    }
  };

  const sendBroadcast = async (b) => {
    if (!window.confirm(`Send next batch (up to 25) of "${b.title}" now?`)) return;
    try {
      const { data } = await padminApi.post(`/padmin/broadcasts/${b.broadcast_id}/send`, { batch: 25 });
      toast.success(`Sent ${data.sent}, failed ${data.failed}, skipped ${data.skipped} · ${data.status}`);
      await loadBroadcasts();
    } catch (e) { toast.error(e.response?.data?.detail || "Send failed"); }
  };

  const cancelBroadcast = async (b) => {
    const reasonText = window.prompt("Reason for cancelling this broadcast?");
    if (!reasonText || reasonText.trim().length < 3) return;
    try {
      await padminApi.post(`/padmin/broadcasts/${b.broadcast_id}/cancel`, { reason: reasonText });
      await loadBroadcasts(); toast.success("Broadcast cancelled");
    } catch (e) { toast.error(e.response?.data?.detail || "Cancel failed"); }
  };

  const revokeSessions = async () => {
    if (!window.confirm("End this and every other active admin session?")) return;
    try {
      await padminApi.post("/padmin/auth/sessions/revoke-all");
      setAdmin(null);
      setPadminToken(null);
      toast.success("All sessions revoked");
    } catch (e) {
      toast.error(e.response?.data?.detail || "Could not revoke sessions");
    }
  };

  if (booting) {
    return <div className="min-h-screen bg-[#090b10] text-slate-400 flex items-center justify-center">Loading control panel…</div>;
  }

  if (!admin) {
    return (
      <div className="min-h-screen bg-[#090b10] text-slate-100 flex items-center justify-center px-6">
        <form onSubmit={signIn} className="w-full max-w-sm rounded-xl border border-slate-800 bg-[#11141b] p-7 shadow-2xl">
          <div className="mb-8 flex items-center gap-3">
            <div className="grid h-10 w-10 place-items-center rounded-lg bg-blue-500/10 text-blue-400 border border-blue-400/20"><ShieldCheck size={21} /></div>
            <div><div className="font-bold">HeDesk Control</div><div className="text-xs text-slate-500">Platform administration</div></div>
          </div>
          <label className="block text-xs font-semibold uppercase tracking-wider text-slate-500 mb-2">Email</label>
          <input className="mb-4 w-full rounded-md border border-slate-700 bg-[#090b10] px-3 py-2.5 text-sm outline-none focus:border-blue-500" type="email" value={login.email} onChange={(e) => setLogin({ ...login, email: e.target.value })} required />
          <label className="block text-xs font-semibold uppercase tracking-wider text-slate-500 mb-2">Password</label>
          <input className="mb-6 w-full rounded-md border border-slate-700 bg-[#090b10] px-3 py-2.5 text-sm outline-none focus:border-blue-500" type="password" value={login.password} onChange={(e) => setLogin({ ...login, password: e.target.value })} required />
          <button disabled={loggingIn} className="w-full rounded-md bg-blue-600 py-2.5 text-sm font-semibold hover:bg-blue-500 disabled:opacity-60">{loggingIn ? "Signing in…" : "Sign in"}</button>
        </form>
      </div>
    );
  }

  const nav = [
    ["dashboard", LayoutDashboard, "Overview"],
    ["clinics", Building2, "Clinics & Hospitals"],
    ["health", HeartPulse, "Health alerts"],
    ["broadcasts", Megaphone, "Broadcasts"],
    ["referrals", Gift, "Referrals"],
    ["refunds", CircleDollarSign, "Refunds"],
    ["coupons", TicketPercent, "Coupons"],
    ["activity", ReceiptText, "Activity"],
    ["settings", Settings, "Sessions"],
  ];

  return (
    <div className="min-h-screen bg-[#090b10] text-slate-200">
      <aside className="fixed inset-y-0 left-0 z-20 hidden w-56 border-r border-slate-800 bg-[#0d1016] md:flex md:flex-col">
        <div className="flex h-16 items-center gap-2 border-b border-slate-800 px-5">
          <ShieldCheck className="text-blue-400" size={20} /><b className="text-sm">HeDesk Control</b>
        </div>
        <nav className="flex-1 space-y-1 p-3">
          {nav.map(([id, Icon, label]) => (
            <button key={id} onClick={() => { setTab(id); setClinic(null); }} className={`flex w-full items-center gap-3 rounded-md px-3 py-2.5 text-sm ${tab === id ? "bg-blue-500/10 text-blue-300" : "text-slate-400 hover:bg-slate-800/60"}`}>
              <Icon size={17} />{label}
            </button>
          ))}
        </nav>
        <button onClick={logout} className="m-3 flex items-center gap-3 rounded-md px-3 py-2.5 text-sm text-slate-400 hover:bg-red-400/10 hover:text-red-300"><LogOut size={17} />Sign out</button>
      </aside>

      <main className="md:ml-56">
        <header className="sticky top-0 z-10 flex h-16 items-center justify-between border-b border-slate-800 bg-[#090b10]/95 px-5 backdrop-blur">
          <div className="text-sm font-semibold">{tab === "clinic" ? clinic?.clinic?.name : nav.find((n) => n[0] === tab)?.[2]}</div>
          <div className="flex items-center gap-3 text-xs text-slate-500"><Clock3 size={14} />{admin.email}<button onClick={logout} className="md:hidden"><LogOut size={16} /></button></div>
        </header>

        <div className="mx-auto max-w-[1400px] p-5 md:p-8">
          {loading && <div className="mb-4 text-xs text-slate-500">Loading…</div>}
          {loadError && (
            <div role="alert" className="mb-5 flex flex-wrap items-center justify-between gap-3 rounded-lg border border-red-900/70 bg-red-950/30 px-4 py-3 text-sm text-red-200">
              <span>{loadError}</span>
              <button
                onClick={() => setReloadKey((key) => key + 1)}
                className="rounded border border-red-800 px-3 py-1.5 font-medium hover:bg-red-900/30"
              >
                Try again
              </button>
            </div>
          )}

          {tab === "dashboard" && dashboard && (
            <>
              <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
                {[
                  ["Clinics", dashboard.by_account_type?.clinic ?? dashboard.clinics.total, () => { setTypeFilter("clinic"); setStateFilter(""); setPlanFilter(""); setTab("clinics"); }],
                  ["Hospitals", dashboard.by_account_type?.hospital ?? 0, () => { setTypeFilter("hospital"); setStateFilter(""); setPlanFilter(""); setTab("clinics"); }],
                  ["Paid active", dashboard.paid_active ?? dashboard.clinics.active, () => { setTypeFilter(""); setStateFilter("active"); setPlanFilter(""); setTab("clinics"); }],
                  ["Trial", dashboard.clinics.trial, () => { setTypeFilter(""); setStateFilter("trial"); setPlanFilter("trial"); setTab("clinics"); }],
                  ["MRR", formatINR(dashboard.mrr || 0), () => setTab("clinics")],
                  ["ARR", formatINR(dashboard.arr || 0), () => setTab("clinics")],
                  ["Revenue this month", formatINR(dashboard.revenue.this_month), () => setTab("refunds")],
                  ["Trial expiring 7d", dashboard.trials_expiring_count, () => { setStateFilter("expiring"); setPlanFilter("trial"); setTab("clinics"); }],
                ].map(([label, value, go]) => (
                  <button key={label} onClick={go} className="rounded-lg border border-slate-800 bg-[#11141b] p-5 text-left hover:border-slate-700">
                    <div className="text-xs uppercase tracking-wider text-slate-500">{label}</div><div className="mt-2 text-2xl font-bold">{value}</div>
                  </button>
                ))}
              </div>
              <div className="mt-6 grid gap-4 lg:grid-cols-2">
                <Metric label="Refunded this month" value={formatINR(dashboard.refunds_this_month.amount)} count={dashboard.refunds_this_month.count} onClick={() => setTab("refunds")} />
                <Metric label="Failed payments · 30d" value={dashboard.failed_payments_30d} count="matching payments" onClick={() => setTab("refunds")} />
              </div>
              {dashboard.funnel && (
                <Section title="Funnel: signup → activated → paid">
                  <div className="grid grid-cols-3 gap-px bg-slate-800">
                    {[["Signups", dashboard.funnel.signups, ""],
                      ["Activated (patient/appointment)", dashboard.funnel.activated, `${dashboard.funnel.activation_pct}%`],
                      ["Paid ever", dashboard.funnel.paid, `${dashboard.funnel.paid_pct}%`]].map(([label, value, pct]) => (
                      <div key={label} className="bg-[#11141b] p-4"><div className="text-xs text-slate-500">{label}</div><div className="mt-1 text-2xl font-bold">{value} <span className="text-sm text-emerald-300">{pct}</span></div></div>
                    ))}
                  </div>
                  <div className="flex flex-wrap gap-2 p-4 text-xs text-slate-400">
                    {Object.entries(dashboard.by_plan || {}).map(([plan, n]) => <span key={plan} className="rounded border border-slate-700 px-2 py-1 capitalize">{plan}: {n}</span>)}
                    <span className="rounded border border-slate-700 px-2 py-1">Referred signups: {dashboard.referrals?.referred_signups ?? 0}</span>
                    <span className="rounded border border-slate-700 px-2 py-1">Signups 30d: {dashboard.signups_30d}</span>
                  </div>
                </Section>
              )}
              <div className="mt-6 flex flex-wrap gap-2">
                {[["All clinics", () => { setTypeFilter(""); setStateFilter(""); setPlanFilter(""); setTab("clinics"); }],
                  ["Expiring soon", () => { setStateFilter("expiring"); setTab("clinics"); }],
                  ["Coupons", () => setTab("coupons")],
                  ["Refunds", () => setTab("refunds")],
                  ["Broadcast", () => setTab("broadcasts")]].map(([label, go]) => (
                  <button key={label} onClick={go} className="rounded-md border border-slate-700 px-3 py-2 text-sm text-slate-300 hover:bg-slate-800">{label}</button>
                ))}
              </div>
              {dashboard.coupons && (
                <Section title="Coupons">
                  <div className="flex flex-wrap items-center gap-2 p-4 text-sm text-slate-300">
                    <span>{dashboard.coupons.active} active · {dashboard.coupons.redeemed} used · {formatINR(dashboard.coupons.discount_given)} discount given</span>
                    {(dashboard.coupons.top || []).map((c) => (
                      <button key={c.code} onClick={() => setTab("coupons")} className="rounded border border-slate-700 px-2 py-1 text-xs hover:bg-slate-800">{c.code}: {c.used}{c.max ? `/${c.max}` : ""}{c.active ? "" : " (off)"}</button>
                    ))}
                  </div>
                </Section>
              )}
              <div className="grid gap-4 lg:grid-cols-2">
                <Section title="Recent signups">
                  {(dashboard.recent_signups || []).map((c) => (
                    <Row key={c.clinic_id} title={c.name} subtitle={`${c.account_type} · ${c.plan || "trial"} · ${fmtDate(c.created_at)}`} onClick={() => openClinic(c.clinic_id)}>
                      <ChevronRight size={16} className="text-slate-600" />
                    </Row>
                  ))}
                  {!(dashboard.recent_signups || []).length && <div className="p-4 text-sm text-slate-500">No signups yet.</div>}
                </Section>
                <Section title="Recent payments">
                  {(dashboard.recent_payments || []).map((p, i) => (
                    <Row key={i} title={`${formatINR(p.amount)} · ${p.clinic_name || "Clinic"}`} subtitle={`${p.plan_id || ""}${p.coupon_code ? ` · ${p.coupon_code}` : ""} · ${fmtDate(p.created_at)}`} onClick={() => p.clinic_id && openClinic(p.clinic_id)}>
                      <Status value={p.payment_status} />
                    </Row>
                  ))}
                  {!(dashboard.recent_payments || []).length && <div className="p-4 text-sm text-slate-500">No payments yet.</div>}
                </Section>
              </div>
              <Section title="Trials expiring in 7 days">
                {dashboard.trials_expiring.map((c) => (
                  <Row key={c.clinic_id} title={c.name} subtitle={`${c.days_left} days left`} onClick={() => openClinic(c.clinic_id)}>
                    <Status value="expiring" /><ChevronRight size={16} className="text-slate-600" />
                  </Row>
                ))}
                {!dashboard.trials_expiring.length && <div className="p-4 text-sm text-slate-500">No trials expiring this week.</div>}
              </Section>
              {!!(dashboard.plans_expiring || []).length && (
                <Section title="Paid plans expiring in 14 days">
                  {dashboard.plans_expiring.map((c) => (
                    <Row key={c.clinic_id} title={c.name} subtitle={`${c.plan} · ${c.days_left} days left`} onClick={() => openClinic(c.clinic_id)}>
                      <Status value="expiring" /><ChevronRight size={16} className="text-slate-600" />
                    </Row>
                  ))}
                </Section>
              )}
            </>
          )}

          {tab === "clinics" && (
            <>
              <div className="mb-5 flex flex-wrap gap-2">
                <div className="relative flex-1 max-w-xl"><Search className="absolute left-3 top-2.5 text-slate-500" size={16} /><input data-testid="padmin-clinic-search" value={search} onChange={(e) => setSearch(e.target.value)} placeholder="Search clinic, owner, staff or phone…" className="w-full rounded-md border border-slate-800 bg-[#11141b] py-2 pl-9 pr-3 text-sm outline-none focus:border-blue-500" /></div>
                {[["Type", typeFilter, setTypeFilter, [["", "All types"], ["clinic", "Clinic"], ["hospital", "Hospital"]]],
                  ["State", stateFilter, setStateFilter, [["", "All states"], ["trial", "Trial"], ["expiring", "Expiring"], ["active", "Paid active"], ["expired", "Expired"], ["suspended", "Disabled"], ["cancelled", "Cancelled"]]],
                  ["Plan", planFilter, setPlanFilter, [["", "All plans"], ["trial", "Trial"], ["basic", "Basic"], ["pro", "Pro"], ["hospital", "Hospital"], ["cancelled", "Cancelled"]]]].map(([label, value, setter, opts]) => (
                  <select key={label} aria-label={label} value={value} onChange={(e) => setter(e.target.value)} className="rounded-md border border-slate-800 bg-[#11141b] px-3 py-2 text-sm">
                    {opts.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
                  </select>
                ))}
                <a href="/api/padmin/export/clinics.csv" className="rounded-md border border-slate-700 px-3 py-2 text-sm text-slate-400 hover:bg-slate-800">Export CSV</a>
              </div>
              <div className="overflow-x-auto rounded-lg border border-slate-800">
                <table className="w-full min-w-[1080px] text-sm"><thead className="bg-[#11141b] text-left text-xs uppercase text-slate-500"><tr><th className="p-3">Clinic / Hospital</th><th className="p-3">Type</th><th className="p-3">Contact</th><th className="p-3">Plan</th><th className="p-3">State</th><th className="p-3">Signup</th><th className="p-3">Expiry</th><th className="p-3">Paid total</th><th></th></tr></thead>
                  <tbody>{clinics.map((c) => <tr key={c.clinic_id} className="border-t border-slate-800 hover:bg-slate-800/30"><td className="p-3"><b>{c.name}</b><div className="text-xs text-slate-500">{c.slug}{c.referral_code ? ` · ref ${c.referral_code}` : ""}</div></td><td className="p-3 capitalize">{c.account_type || "clinic"}</td><td className="p-3 text-xs">{c.contact_email || "—"}<div className="text-slate-500">{c.contact_phone || ""}</div></td><td className="p-3 capitalize">{c.plan}</td><td className="p-3"><Status value={c.suspended ? "suspended" : c.state} /></td><td className="p-3 text-xs">{fmtDate(c.created_at)}</td><td className="p-3 text-xs">{fmtDate(c.expires_at)}{c.days_left != null ? <div className={c.days_left < 0 ? "text-red-300" : "text-slate-500"}>{c.days_left < 0 ? `${-c.days_left}d ago` : `${c.days_left}d left`}</div> : null}</td><td className="p-3">{formatINR(c.paid_total || 0)}{c.failed_payments ? <div className="text-xs text-red-300">{c.failed_payments} failed</div> : null}</td><td className="p-3"><button onClick={() => openClinic(c.clinic_id)} className="text-blue-400">Open</button></td></tr>)}</tbody>
                </table>
                {!clinics.length && <div className="p-6 text-sm text-slate-500">No clinics or hospitals match these filters.</div>}
              </div>
            </>
          )}

          {tab === "clinic" && clinic && (
            <div className="grid gap-5 lg:grid-cols-[1fr_360px]">
              <div className="space-y-5">
                <Section title="Clinic profile">
                  <div className="grid grid-cols-2 gap-4 p-4 text-sm"><Info label="Type" value={clinic.clinic.account_type} /><Info label="Owner" value={clinic.clinic.owner_name} /><Info label="Email" value={clinic.clinic.contact_email} /><Info label="Phone / WhatsApp" value={clinic.clinic.contact_phone} /><Info label="Plan" value={clinic.clinic.plan} /><Info label="State" value={clinic.clinic.suspended ? "disabled" : clinic.clinic.state} /><Info label="Signup" value={fmtDate(clinic.clinic.created_at)} /><Info label="Expires" value={`${fmtDate(clinic.clinic.expires_at)}${clinic.clinic.days_left != null ? ` (${clinic.clinic.days_left}d)` : ""}`} /><Info label="Referral code" value={clinic.clinic.referral_code} /><Info label="Referral payout due" value={clinic.clinic.referral_code ? formatINR(clinic.clinic.referral_payout_due || 0) : "—"} /></div>
                </Section>
                <Section title="Usage">
                  <div className="grid grid-cols-2 gap-px bg-slate-800 sm:grid-cols-4">{Object.entries(clinic.usage).map(([k,v]) => <div key={k} className="bg-[#11141b] p-4"><div className="text-xs capitalize text-slate-500">{k}</div><div className="mt-1 text-xl font-bold">{v}</div></div>)}</div>
                </Section>
                <Section title="Payments">
                  {clinic.payments.map((p) => (
                    <Row key={p.session_id} title={formatINR(p.amount)} subtitle={`${p.provider || "manual"} · ${fmtDate(p.created_at)} · ${p.transaction_reference || p.payment_id || p.session_id}`}>
                      <Status value={p.payment_status} />
                      {p.payment_status === "paid" && p.refundable_amount > 0 && (
                        <button onClick={() => refundPayment(p.session_id)} className="rounded border border-red-800 px-2 py-1 text-xs text-red-300 hover:bg-red-400/10">Refund</button>
                      )}
                    </Row>
                  ))}
                </Section>
                <Section title="Refunds">
                  {clinic.refunds.map((r) => <Row key={r.refund_id} title={formatINR(r.amount)} subtitle={`${r.reason} · ${r.admin_email}`}><Status value={r.status} /></Row>)}
                </Section>
              </div>
              <div className="space-y-5">
                <Section title="Actions">
                  <div className="space-y-3 p-4">
                    <input value={reason} onChange={(e) => setReason(e.target.value)} placeholder="Reason (required for destructive actions)" className="w-full rounded-md border border-slate-700 bg-[#090b10] px-3 py-2 text-sm" />
                    <div className="grid grid-cols-[1fr_auto] gap-2 rounded-md border border-amber-800/60 bg-amber-400/5 p-2">
                      <select aria-label="Impersonation mode" value={impMode} onChange={(e) => setImpMode(e.target.value)} className="rounded-md border border-slate-700 bg-[#090b10] px-2 py-2 text-sm">
                        <option value="read_only">Read-only (safe)</option>
                        <option value="full">Full access</option>
                      </select>
                      <button onClick={impersonate} className="flex items-center gap-1.5 rounded border border-amber-700 px-3 py-2 text-sm text-amber-300 hover:bg-amber-400/10"><Eye size={15} />Login as clinic · 15m</button>
                      <div className="col-span-2 text-[11px] text-slate-500">Reason above is required. Audit-logged, auto-expires, banner shows in clinic app. Credentials/payment/team blocked.</div>
                    </div>
                    <div className="grid grid-cols-2 gap-2">
                      <button onClick={() => clinicAction("plan", { plan: "basic", days: 30 })} className="rounded border border-slate-700 py-2 text-sm hover:bg-slate-800">Basic ₹699/mo</button>
                      <button onClick={() => clinicAction("plan", { plan: "pro", days: 30 })} className="rounded border border-slate-700 py-2 text-sm hover:bg-slate-800">Pro ₹899/mo</button>
                      <button onClick={() => clinicAction("plan", { plan: "hospital", days: 30 })} className="rounded border border-blue-800 py-2 text-sm text-blue-300 hover:bg-blue-400/10">Hospital ₹1,399/mo</button>
                      <button onClick={() => clinicAction("plan", { plan: clinic.clinic.account_type === "hospital" ? "hospital" : "pro", days: 365 })} className="rounded border border-slate-700 py-2 text-sm hover:bg-slate-800">Annual (365d)</button>
                      <button onClick={() => clinicAction("extend-trial", { days: 7 })} className="rounded border border-slate-700 py-2 text-sm hover:bg-slate-800">Extend trial 7d</button>
                      <button onClick={() => clinicAction("extend-trial", { days: 14 })} className="rounded border border-slate-700 py-2 text-sm hover:bg-slate-800">Extend trial 14d</button>
                      {clinic.clinic.suspended
                        ? <button onClick={() => clinicAction("restore")} className="rounded border border-emerald-700 py-2 text-sm text-emerald-300">Enable account</button>
                        : <button onClick={() => clinicAction("suspend")} className="rounded border border-red-800 py-2 text-sm text-red-300">Disable account</button>}
                    </div>
                    <div className="grid grid-cols-[1fr_1fr] gap-2 border-t border-slate-800 pt-3">
                      <input value={manualAmount} onChange={(e) => setManualAmount(e.target.value)} type="number" min="1" placeholder="Amount ₹" className="rounded-md border border-slate-700 bg-[#090b10] px-3 py-2 text-sm" />
                      <input value={manualReference} onChange={(e) => setManualReference(e.target.value)} placeholder="Reference" className="rounded-md border border-slate-700 bg-[#090b10] px-3 py-2 text-sm" />
                      <select value={manualPlan} onChange={(e) => setManualPlan(e.target.value)} className="rounded-md border border-slate-700 bg-[#090b10] px-3 py-2 text-sm">
                        <option value="">No plan change</option><option value="basic">Basic ₹699</option><option value="pro">Pro ₹899</option><option value="basic_annual">Basic Annual ₹6,990</option><option value="pro_annual">Pro Annual ₹8,990</option><option value="hospital">Hospital ₹1,399</option><option value="hospital_annual">Hospital Annual ₹13,990</option>
                      </select>
                      <select value={manualDays} onChange={(e) => setManualDays(e.target.value)} className="rounded-md border border-slate-700 bg-[#090b10] px-3 py-2 text-sm">
                        <option value={0}>No extension</option><option value={30}>+30 days</option><option value={365}>+365 days</option>
                      </select>
                      <button onClick={manualPayment} className="col-span-2 rounded border border-slate-700 py-2 text-sm hover:bg-slate-800">Mark paid manually</button>
                    </div>
                  </div>
                </Section>
                <Section title="Feature switches">
                  <div className="divide-y divide-slate-800">{FEATURES.map(([key,label]) => (
                    <label key={key} className="flex items-center justify-between px-4 py-3 text-sm"><span>{label}</span><input type="checkbox" checked={clinic.features[key] !== false} onChange={(e) => setFeature(key, e.target.checked)} className="h-4 w-4 accent-blue-500" /></label>
                  ))}</div>
                </Section>
                <Section title="Internal notes">
                  <div className="space-y-2 p-4">
                    <textarea value={note} onChange={(e) => setNote(e.target.value)} placeholder="Add an internal note…" className="min-h-20 w-full rounded-md border border-slate-700 bg-[#090b10] px-3 py-2 text-sm" />
                    <button onClick={addNote} className="w-full rounded border border-slate-700 py-2 text-sm hover:bg-slate-800">Add note</button>
                    {clinic.notes.map((n) => <div key={n.note_id} className="border-t border-slate-800 pt-2 text-xs text-slate-400"><b className="text-slate-300">{n.admin_name || n.admin_email}</b><div>{n.note}</div><div className="mt-1 text-slate-600">{fmtDate(n.created_at)}</div></div>)}
                  </div>
                </Section>
              </div>
            </div>
          )}

          {tab === "health" && health && (
            <>
              <div className="mb-5 grid grid-cols-2 gap-3 lg:grid-cols-4">
                <Metric label="Open alerts" value={health.summary.total} count={`${health.summary.clinics_at_risk} clinics/hospitals at risk`} onClick={() => {}} />
                <Metric label="High severity" value={health.summary.high} count="act today" onClick={() => {}} />
                <Metric label="No login / no patient" value={`${health.summary.by_type.no_login} / ${health.summary.by_type.no_patient}`} count="activation risk" onClick={() => {}} />
                <Metric label="Payment failed / trial ending" value={`${health.summary.by_type.payment_failed} / ${health.summary.by_type.trial_ending}`} count="revenue risk" onClick={() => {}} />
              </div>
              <div className="mb-4 flex justify-end"><button onClick={healthDigest} className="rounded-md border border-slate-700 px-3 py-2 text-sm text-slate-300 hover:bg-slate-800">Email me digest</button></div>
              <Section title="Health alerts">
                {health.items.map((a) => (
                  <Row key={a.alert_id} title={`${a.clinic_name} · ${a.type.replaceAll("_", " ")}`} subtitle={`${a.account_type} · ${a.plan} · ${a.detail} · ${a.suggested_action} · ${a.contact_email || ""} ${a.contact_phone || ""}`}>
                    <Status value={a.severity === "high" ? "failed" : "pending"} />
                    <button onClick={() => openClinic(a.clinic_id)} className="text-sm text-blue-400">Open</button>
                    <button onClick={() => ackAlert(a)} className="rounded border border-slate-700 px-2 py-1 text-xs text-slate-300">Snooze 7d</button>
                  </Row>
                ))}
                {!health.items.length && <div className="p-6 text-sm text-slate-500">No open health alerts. Clinics are logging in, adding patients and paying.</div>}
              </Section>
            </>
          )}

          {tab === "broadcasts" && (
            <>
              <Section title="New broadcast — draft, preview, confirm, then send in batches">
                <div className="grid gap-3 p-4 md:grid-cols-2">
                  <input value={bcast.title} onChange={(e) => setBcast({ ...bcast, title: e.target.value })} placeholder="Title (internal)" className="rounded-md border border-slate-700 bg-[#090b10] px-3 py-2 text-sm" />
                  <div className="grid grid-cols-2 gap-2">
                    <select aria-label="Segment" value={bcast.segment} onChange={(e) => { setBcast({ ...bcast, segment: e.target.value }); setBcastPreview(null); }} className="rounded-md border border-slate-700 bg-[#090b10] px-3 py-2 text-sm">
                      <option value="trial_expiring">Trials expiring 7d</option>
                      <option value="trial">All trials</option>
                      <option value="paid">Paid clinics/hospitals</option>
                      <option value="hospitals">Hospitals</option>
                      <option value="clinics">Clinics</option>
                      <option value="expired">Expired</option>
                      <option value="all_active">All active</option>
                    </select>
                    <select aria-label="Channel" value={bcast.channel} onChange={(e) => { setBcast({ ...bcast, channel: e.target.value }); setBcastPreview(null); }} className="rounded-md border border-slate-700 bg-[#090b10] px-3 py-2 text-sm">
                      <option value="email">Email</option>
                      <option value="whatsapp">WhatsApp</option>
                      <option value="both">Email + WhatsApp</option>
                    </select>
                  </div>
                  <input value={bcast.subject} onChange={(e) => setBcast({ ...bcast, subject: e.target.value })} placeholder="Email subject (required for email)" className="rounded-md border border-slate-700 bg-[#090b10] px-3 py-2 text-sm md:col-span-2" />
                  <textarea value={bcast.message} onChange={(e) => setBcast({ ...bcast, message: e.target.value })} placeholder={"Message. Personalise with {clinic_name}, {owner_name}, {days_left}, {plan}. Unsubscribe link is added automatically."} className="min-h-28 rounded-md border border-slate-700 bg-[#090b10] px-3 py-2 text-sm md:col-span-2" />
                  <div className="flex flex-wrap items-center gap-2 md:col-span-2">
                    <button onClick={previewBroadcast} className="rounded border border-slate-700 px-3 py-2 text-sm hover:bg-slate-800">1 · Preview recipients</button>
                    <button onClick={createBroadcast} className="rounded border border-blue-800 px-3 py-2 text-sm text-blue-300 hover:bg-blue-400/10">2 · Save draft</button>
                    {bcastPreview && <span className="text-xs text-slate-400">{bcastPreview.eligible} eligible ({bcastPreview.by_channel.email} email / {bcastPreview.by_channel.whatsapp} WhatsApp) · {bcastPreview.segment_clinics} in segment · {bcastPreview.opted_out} opted out · {bcastPreview.no_contact} no contact · cap {bcastPreview.cap}</span>}
                  </div>
                  {bcastPreview?.sample?.length > 0 && <div className="text-xs text-slate-500 md:col-span-2">Sample: {bcastPreview.sample.map((s) => `${s.clinic_name} (${s.channel} ${s.to})`).join(" · ")}</div>}
                </div>
              </Section>
              <div className="mt-5">
                <Section title="Broadcasts">
                  {broadcasts.map((b) => (
                    <Row key={b.broadcast_id} title={`${b.title} · ${b.segment} · ${b.channel}`} subtitle={`${fmtDate(b.created_at)} by ${b.created_by || ""} · queued ${b.counts?.queued || 0} · sent ${b.counts?.sent || 0} · failed ${b.counts?.failed || 0} · cancelled ${b.counts?.cancelled || 0}`}>
                      <Status value={b.status} />
                      {b.status === "draft" && <button onClick={() => confirmBroadcast(b)} className="rounded border border-amber-700 px-2 py-1 text-xs text-amber-300">3 · Confirm & queue</button>}
                      {["queued", "sending", "partially_sent", "failed"].includes(b.status) && (b.counts?.queued || 0) > 0 && <button onClick={() => sendBroadcast(b)} className="rounded border border-emerald-700 px-2 py-1 text-xs text-emerald-300">4 · Send batch 25</button>}
                      {!["sent", "cancelled"].includes(b.status) && <button onClick={() => cancelBroadcast(b)} className="rounded border border-red-800 px-2 py-1 text-xs text-red-300">Cancel</button>}
                    </Row>
                  ))}
                  {!broadcasts.length && <div className="p-6 text-sm text-slate-500">No broadcasts yet. Drafts never send until you confirm and press send.</div>}
                </Section>
              </div>
            </>
          )}

          {tab === "referrals" && referrals && (
            <>
              <div className="mb-5 grid grid-cols-2 gap-3 lg:grid-cols-3">
                <Metric label="Referred signups" value={referrals.items.length} count="with ?ref= code" onClick={() => {}} />
                <Metric label="Payout due (pending)" value={formatINR(referrals.total_payout_due)} count="₹1,000 annual / ₹300 after 3 monthly" onClick={() => {}} />
                <Metric label="Referral codes" value={referrals.by_code.length} count={referrals.by_code.map((r) => `${r.referral_code}: ${r.signups}`).join(" · ") || "none yet"} onClick={() => {}} />
              </div>
              <Section title="Referred clinics & hospitals">
                {referrals.items.map((r) => (
                  <Row key={r.clinic_id} title={`${r.name} · ${r.referral_code}`} subtitle={`${r.account_type} · ${r.plan} · ${r.state} · ${r.owner_email || ""} ${r.contact_phone || ""} · signup ${fmtDate(r.signup_at)} · paid payments ${r.paid_payments} · due ${formatINR(r.payout_due)}`}>
                    <Status value={r.payout_status} />
                    <button onClick={() => openClinic(r.clinic_id)} className="text-sm text-blue-400">Open</button>
                    {r.payout_status === "pending" && r.payout_due > 0 && <button onClick={() => setPayout(r.clinic_id, "paid")} className="rounded border border-emerald-700 px-2 py-1 text-xs text-emerald-300">Mark payout paid</button>}
                  </Row>
                ))}
                {!referrals.items.length && <div className="p-6 text-sm text-slate-500">No referred signups yet. Share signup links like hedesk.help/signup?ref=CODE — the code is stored automatically.</div>}
              </Section>
            </>
          )}

          {tab === "refunds" && (
            <>
              <div className="mb-4 flex justify-end"><a href="/api/padmin/export/refunds.csv" className="rounded-md border border-slate-700 px-3 py-2 text-sm text-slate-400">Export CSV</a></div>
              <Section title="Subscription refunds">
                {refunds.map((r) => <Row key={r.refund_id} title={`${r.clinic_name || r.clinic_id} · ${formatINR(r.amount)}`} subtitle={`${r.reason} · ${r.admin_email} · ${fmtDate(r.created_at)}`}><Status value={r.status} /></Row>)}
              </Section>
            </>
          )}

          {tab === "coupons" && (
            <div className="space-y-6">
              <Section title="Create coupon">
                <div className="grid gap-3 p-4 md:grid-cols-4">
                  <input className="rounded-md border border-slate-700 bg-[#090b10] px-3 py-2.5 text-sm uppercase outline-none focus:border-blue-500" placeholder="CODE e.g. WELCOME15" value={couponForm.code} onChange={(e) => setCouponForm({ ...couponForm, code: e.target.value.toUpperCase() })} />
                  <select className="rounded-md border border-slate-700 bg-[#090b10] px-3 py-2.5 text-sm outline-none" value={couponForm.type} onChange={(e) => setCouponForm({ ...couponForm, type: e.target.value })}>
                    <option value="percent">% off</option>
                    <option value="flat">₹ off</option>
                    <option value="trial_days">Trial days</option>
                  </select>
                  <input type="number" min="1" className="rounded-md border border-slate-700 bg-[#090b10] px-3 py-2.5 text-sm outline-none focus:border-blue-500" placeholder="Value" value={couponForm.value} onChange={(e) => setCouponForm({ ...couponForm, value: e.target.value })} />
                  <input type="number" min="1" className="rounded-md border border-slate-700 bg-[#090b10] px-3 py-2.5 text-sm outline-none focus:border-blue-500" placeholder="Max redemptions" value={couponForm.max_redemptions} onChange={(e) => setCouponForm({ ...couponForm, max_redemptions: e.target.value })} />
                  <input type="datetime-local" className="rounded-md border border-slate-700 bg-[#090b10] px-3 py-2.5 text-sm outline-none focus:border-blue-500" value={couponForm.expires_at} onChange={(e) => setCouponForm({ ...couponForm, expires_at: e.target.value })} />
                  <label className="flex items-center gap-2 text-sm text-slate-400"><input type="checkbox" checked={couponForm.annual_only} onChange={(e) => setCouponForm({ ...couponForm, annual_only: e.target.checked })} /> Annual plans only</label>
                  <label className="flex items-center gap-2 text-sm text-slate-400"><input type="checkbox" checked={couponForm.first_payment_only} onChange={(e) => setCouponForm({ ...couponForm, first_payment_only: e.target.checked })} /> First payment only</label>
                  <button onClick={createCoupon} disabled={!couponForm.code.trim()} className="rounded-md bg-blue-600 px-4 py-2.5 text-sm font-semibold hover:bg-blue-500 disabled:opacity-50">Create coupon</button>
                </div>
              </Section>
              <Section title="Coupons">
                {coupons.map((c) => (
                  <Row key={c.code} title={`${c.code} · ${c.type === "percent" ? `${c.value}% off` : c.type === "flat" ? `${formatINR(c.value)} off` : `${c.value} trial days`}`}
                    subtitle={`${c.plan_ids?.length ? c.plan_ids.join(", ") : "all plans"} · redeemed ${c.redeemed_count || 0}/${c.max_redemptions || "∞"} · discount given ${formatINR(c.discount_given || 0)} · collected ${formatINR(c.collected || 0)} · expires ${fmtDate(c.expires_at)}`}>
                    <Status value={c.active ? "active" : "suspended"} />
                    <button onClick={() => toggleCoupon(c)} className="rounded-md border border-slate-700 px-3 py-1.5 text-xs text-slate-300 hover:bg-slate-800">{c.active ? "Disable" : "Enable"}</button>
                  </Row>
                ))}
                {!coupons.length && <div className="p-6 text-sm text-slate-500">No coupons yet.</div>}
              </Section>
            </div>
          )}

          {tab === "activity" && (
            <>
              <div className="mb-4 flex justify-end"><a href="/api/padmin/export/activity.csv" className="rounded-md border border-slate-700 px-3 py-2 text-sm text-slate-400">Export CSV</a></div>
              <Section title="Activity log">
                {activity.map((a) => <Row key={a.log_id} title={a.action} subtitle={`${a.admin_email || "—"} · ${a.clinic_name || a.clinic_id || "Platform"} · ${fmtDate(a.created_at)} · ${a.ip || ""}`}><Status value={a.action?.includes("suspend") ? "suspended" : "logged"} /></Row>)}
              </Section>
            </>
          )}

          {tab === "settings" && (
            <>
              <Section title="Active sessions">
                {sessions.map((s) => (
                  <Row key={s.session_id} title={s.current ? "Current session" : fmtDate(s.created_at)} subtitle={`${s.ip || "Unknown IP"} · ${s.user_agent || "Unknown device"}`}>
                    <Status value={s.revoked ? "ended" : "active"} />
                  </Row>
                ))}
              </Section>
              <button onClick={revokeSessions} className="mt-5 rounded-md border border-red-800 px-4 py-2 text-sm text-red-300 hover:bg-red-400/10">Revoke all sessions</button>
            </>
          )}
        </div>
      </main>
    </div>
  );
}

function Section({ title, children }) {
  return <section className="overflow-hidden rounded-lg border border-slate-800 bg-[#11141b]"><div className="border-b border-slate-800 px-4 py-3 text-sm font-semibold">{title}</div><div>{children}</div></section>;
}
function Row({ title, subtitle, onClick, children }) {
  const content = <><div className="min-w-0"><div className="truncate text-sm font-semibold">{title}</div><div className="mt-0.5 truncate text-xs text-slate-500">{subtitle}</div></div><div className="ml-auto flex items-center gap-3">{children}</div></>;
  return onClick ? <button onClick={onClick} className="flex w-full items-center gap-3 border-b border-slate-800 px-4 py-3 text-left last:border-0 hover:bg-slate-800/30">{content}</button> : <div className="flex items-center gap-3 border-b border-slate-800 px-4 py-3 last:border-0">{content}</div>;
}
function Metric({ label, value, count, onClick }) {
  return <button onClick={onClick} className="rounded-lg border border-slate-800 bg-[#11141b] p-5 text-left"><div className="text-xs uppercase text-slate-500">{label}</div><div className="mt-2 text-2xl font-bold">{value}</div><div className="mt-1 text-xs text-slate-500">{count}</div></button>;
}
function Info({ label, value }) {
  return <div><div className="text-xs uppercase text-slate-500">{label}</div><div className="mt-1 capitalize">{value || "—"}</div></div>;
}
