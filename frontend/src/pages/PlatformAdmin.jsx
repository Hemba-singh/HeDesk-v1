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

  const loadDashboard = async () => {
    const { data } = await padminApi.get("/padmin/dashboard");
    setDashboard(data);
  };
  const loadClinics = async (q = "") => {
    const { data } = await padminApi.get("/padmin/clinics", { params: { q, limit: 100 } });
    setClinics(data.items || []);
  };
  const loadRefunds = async () => {
    const { data } = await padminApi.get("/padmin/refunds", { params: { limit: 200 } });
    setRefunds(data.items || []);
  };
  const loadActivity = async () => {
    const { data } = await padminApi.get("/padmin/activity", { params: { limit: 200 } });
    setActivity(data.items || []);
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
      : tab === "clinics" ? loadClinics(search)
      : tab === "refunds" ? loadRefunds()
      : tab === "activity" ? loadActivity()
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
    const timer = setTimeout(() => loadClinics(search), 250);
    // Search is debounced separately from the initial tab load.
    // eslint-disable-next-line react-hooks/exhaustive-deps
    return () => clearTimeout(timer);
  }, [search]);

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
    if (["suspend", "restore", "plan", "trial"].includes(path) && reason.trim().length < 3) {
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
        plan_id: clinic.clinic.plan === "cancelled" ? "basic" : null,
        extend_days: 30,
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
    ["clinics", Building2, "Clinics"],
    ["refunds", CircleDollarSign, "Refunds"],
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
                  ["Clinics", dashboard.clinics.total],
                  ["Active", dashboard.clinics.active],
                  ["Trial expiring", dashboard.trials_expiring_count],
                  ["Revenue", formatINR(dashboard.revenue.this_month)],
                ].map(([label, value]) => (
                  <button key={label} onClick={() => setTab("clinics")} className="rounded-lg border border-slate-800 bg-[#11141b] p-5 text-left hover:border-slate-700">
                    <div className="text-xs uppercase tracking-wider text-slate-500">{label}</div><div className="mt-2 text-2xl font-bold">{value}</div>
                  </button>
                ))}
              </div>
              <div className="mt-6 grid gap-4 lg:grid-cols-2">
                <Metric label="Refunded this month" value={formatINR(dashboard.refunds_this_month.amount)} count={dashboard.refunds_this_month.count} onClick={() => setTab("refunds")} />
                <Metric label="Failed payments · 30d" value={dashboard.failed_payments_30d} count="matching payments" onClick={() => setTab("refunds")} />
              </div>
              <Section title="Trials expiring in 7 days">
                {dashboard.trials_expiring.map((c) => (
                  <Row key={c.clinic_id} title={c.name} subtitle={`${c.days_left} days left`} onClick={() => openClinic(c.clinic_id)}>
                    <Status value="expiring" /><ChevronRight size={16} className="text-slate-600" />
                  </Row>
                ))}
              </Section>
            </>
          )}

          {tab === "clinics" && (
            <>
              <div className="mb-5 flex gap-2">
                <div className="relative flex-1 max-w-xl"><Search className="absolute left-3 top-2.5 text-slate-500" size={16} /><input data-testid="padmin-clinic-search" value={search} onChange={(e) => setSearch(e.target.value)} placeholder="Search clinic, owner, staff or phone…" className="w-full rounded-md border border-slate-800 bg-[#11141b] py-2 pl-9 pr-3 text-sm outline-none focus:border-blue-500" /></div>
                <a href="/api/padmin/export/clinics.csv" className="rounded-md border border-slate-700 px-3 py-2 text-sm text-slate-400 hover:bg-slate-800">Export CSV</a>
              </div>
              <div className="overflow-x-auto rounded-lg border border-slate-800">
                <table className="w-full min-w-[760px] text-sm"><thead className="bg-[#11141b] text-left text-xs uppercase text-slate-500"><tr><th className="p-3">Clinic</th><th className="p-3">Plan</th><th className="p-3">State</th><th className="p-3">Staff</th><th className="p-3">Patients</th><th className="p-3">Payment health</th><th></th></tr></thead>
                  <tbody>{clinics.map((c) => <tr key={c.clinic_id} className="border-t border-slate-800 hover:bg-slate-800/30"><td className="p-3"><b>{c.name}</b><div className="text-xs text-slate-500">{c.owner_email || c.slug}</div></td><td className="p-3 capitalize">{c.plan}</td><td className="p-3"><Status value={c.state} /></td><td className="p-3">{c.staff_count}</td><td className="p-3">{c.patient_count}</td><td className="p-3">{c.failed_payments ? <span className="text-red-300">{c.failed_payments} failed</span> : "Good"}</td><td className="p-3"><button onClick={() => openClinic(c.clinic_id)} className="text-blue-400">Open</button></td></tr>)}</tbody>
                </table>
              </div>
            </>
          )}

          {tab === "clinic" && clinic && (
            <div className="grid gap-5 lg:grid-cols-[1fr_360px]">
              <div className="space-y-5">
                <Section title="Clinic profile">
                  <div className="grid grid-cols-2 gap-4 p-4 text-sm"><Info label="Owner" value={clinic.clinic.owner_email} /><Info label="Phone" value={clinic.clinic.phone} /><Info label="Plan" value={clinic.clinic.plan} /><Info label="Expires" value={fmtDate(clinic.clinic.expires_at)} /></div>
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
                    <div className="grid grid-cols-2 gap-2">
                      <button onClick={() => clinicAction("plan", { plan: "basic", days: 30 })} className="rounded border border-slate-700 py-2 text-sm hover:bg-slate-800">Set Basic</button>
                      <button onClick={() => clinicAction("plan", { plan: "pro", days: 30 })} className="rounded border border-slate-700 py-2 text-sm hover:bg-slate-800">Set Pro</button>
                      <button onClick={() => clinicAction("extend-trial", { days: 14 })} className="rounded border border-slate-700 py-2 text-sm hover:bg-slate-800">Extend trial 14d</button>
                      {clinic.clinic.suspended
                        ? <button onClick={() => clinicAction("restore")} className="rounded border border-emerald-700 py-2 text-sm text-emerald-300">Restore</button>
                        : <button onClick={() => clinicAction("suspend")} className="rounded border border-red-800 py-2 text-sm text-red-300">Suspend</button>}
                    </div>
                    <div className="grid grid-cols-[1fr_1fr] gap-2 border-t border-slate-800 pt-3">
                      <input value={manualAmount} onChange={(e) => setManualAmount(e.target.value)} type="number" min="1" placeholder="Amount ₹" className="rounded-md border border-slate-700 bg-[#090b10] px-3 py-2 text-sm" />
                      <input value={manualReference} onChange={(e) => setManualReference(e.target.value)} placeholder="Reference" className="rounded-md border border-slate-700 bg-[#090b10] px-3 py-2 text-sm" />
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

          {tab === "refunds" && (
            <>
              <div className="mb-4 flex justify-end"><a href="/api/padmin/export/refunds.csv" className="rounded-md border border-slate-700 px-3 py-2 text-sm text-slate-400">Export CSV</a></div>
              <Section title="Subscription refunds">
                {refunds.map((r) => <Row key={r.refund_id} title={`${r.clinic_name || r.clinic_id} · ${formatINR(r.amount)}`} subtitle={`${r.reason} · ${r.admin_email} · ${fmtDate(r.created_at)}`}><Status value={r.status} /></Row>)}
              </Section>
            </>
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
