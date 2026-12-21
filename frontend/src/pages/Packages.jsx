import React, { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { api, formatApiErrorDetail, formatINR } from "../lib/api";
import { fetchPackages, fetchDuesAgeing } from "../lib/clinicPlus";
import PatientSearch from "../components/PatientSearch";
import { Card, CardContent } from "../components/ui/card";
import { Button } from "../components/ui/button";
import { Input } from "../components/ui/input";
import { Label } from "../components/ui/label";
import { Badge } from "../components/ui/badge";
import {
  Package, Plus, Loader2, RefreshCw, CheckCircle2, IndianRupee, Wallet,
} from "lucide-react";
import { toast } from "sonner";

export default function Packages() {
  const [packages, setPackages] = useState(null); // null = endpoint not available yet
  const [ageing, setAgeing] = useState(null);
  const [loading, setLoading] = useState(true);
  const [busyId, setBusyId] = useState("");
  const [payAmounts, setPayAmounts] = useState({});

  const [patient, setPatient] = useState(null);
  const [name, setName] = useState("");
  const [sessions, setSessions] = useState("");
  const [total, setTotal] = useState("");
  const [advance, setAdvance] = useState("");
  const [creating, setCreating] = useState(false);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const [pkgs, dues] = await Promise.all([
        fetchPackages().catch(() => []),
        fetchDuesAgeing().catch(() => null),
      ]);
      setPackages(pkgs);
      setAgeing(dues);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => { load(); }, [load]);

  const create = async (e) => {
    e.preventDefault();
    if (!patient?.patient_id || !name.trim() || !sessions || !total) {
      toast.error("Pick a patient and fill plan name, sessions and total");
      return;
    }
    setCreating(true);
    try {
      await api.post("/treatment-plans", {
        patient_id: patient.patient_id,
        title: name.trim(),
        sessions_total: Number(sessions),
        estimate_total: Number(total),
        advance_amount: Number(advance) || 0,
      });
      toast.success(`Package created for ${patient.name}`);
      setPatient(null);
      setName("");
      setSessions("");
      setTotal("");
      setAdvance("");
      load();
    } catch (e2) {
      toast.error(
        e2.response?.status === 404
          ? "Packages are not available yet"
          : formatApiErrorDetail(e2.response?.data?.detail) || "Could not create package"
      );
    } finally {
      setCreating(false);
    }
  };

  const recordSession = async (pkg) => {
    setBusyId(`session-${pkg.id}`);
    try {
      await api.post(`/treatment-plans/${pkg.id}/sessions`, {});
      toast.success(`Session recorded — ${pkg.patient_name}`);
      load();
    } catch (e) {
      toast.error(formatApiErrorDetail(e.response?.data?.detail) || "Could not record session");
    } finally {
      setBusyId("");
    }
  };

  const recordPayment = async (pkg) => {
    const amount = Number(payAmounts[pkg.id]);
    if (!amount || amount <= 0) {
      toast.error("Enter a payment amount");
      return;
    }
    setBusyId(`payment-${pkg.id}`);
    try {
      await api.post(`/treatment-plans/${pkg.id}/payments`, { amount, method: "cash" });
      toast.success(`${formatINR(amount)} recorded — ${pkg.patient_name}`);
      setPayAmounts((prev) => ({ ...prev, [pkg.id]: "" }));
      load();
    } catch (e) {
      toast.error(formatApiErrorDetail(e.response?.data?.detail) || "Could not record payment");
    } finally {
      setBusyId("");
    }
  };

  return (
    <div className="p-4 sm:p-6 lg:p-10 max-w-5xl mx-auto fade-in" data-testid="packages-page">
      <div className="flex items-start justify-between flex-wrap gap-4 mb-6">
        <div>
          <div className="text-xs uppercase tracking-[0.2em] font-semibold text-blue-600 mb-2 flex items-center gap-2">
            <Package className="w-3.5 h-3.5" /> Packages
          </div>
          <h1 className="text-3xl lg:text-4xl font-bold text-slate-900" style={{ fontFamily: "Manrope" }}>
            Treatment packages
          </h1>
          <p className="text-sm text-slate-500 mt-1">
            Session plans with advances and balances — dental, skin, physio and more.
          </p>
        </div>
        <Button variant="outline" onClick={load} disabled={loading} data-testid="packages-refresh-btn">
          <RefreshCw className={`w-4 h-4 mr-2 ${loading ? "animate-spin" : ""}`} /> Refresh
        </Button>
      </div>

      {/* Dues ageing summary */}
      {ageing && ageing.rows.length > 0 && (
        <Card className="border-slate-200 mb-6" data-testid="dues-ageing-card">
          <CardContent className="p-5">
            <h3 className="font-semibold text-slate-900 mb-4 flex items-center gap-2">
              <Wallet className="w-4 h-4 text-blue-600" /> Dues ageing
              <span className="text-sm font-normal text-slate-500">· total {formatINR(ageing.total)}</span>
            </h3>
            <div className="grid grid-cols-2 lg:grid-cols-4 gap-3">
              {ageing.rows.map((row, i) => (
                <div key={`${row.label}-${i}`} className="rounded-lg border border-slate-200 bg-slate-50/60 px-3 py-2">
                  <div className="text-[10px] uppercase tracking-wider text-slate-400 font-semibold capitalize">{row.label}</div>
                  <div className="text-lg font-bold text-slate-900 mt-0.5">{formatINR(row.amount)}</div>
                  {row.count != null && <div className="text-xs text-slate-500">{row.count} patient(s)</div>}
                </div>
              ))}
            </div>
          </CardContent>
        </Card>
      )}

      {/* Create package */}
      <Card className="border-slate-200 mb-6" data-testid="packages-create-card">
        <CardContent className="p-5">
          <h3 className="font-semibold text-slate-900 mb-4 flex items-center gap-2">
            <Plus className="w-4 h-4 text-blue-600" /> New package
          </h3>
          <form onSubmit={create} className="grid sm:grid-cols-2 lg:grid-cols-[1.4fr_1.4fr_0.8fr_1fr_1fr_auto] gap-3 items-end">
            <div>
              <Label className="text-xs">Patient</Label>
              <div className="mt-1.5">
                <PatientSearch value={patient} onChange={setPatient} testId="package-patient" />
              </div>
            </div>
            <div>
              <Label className="text-xs">Plan name</Label>
              <Input value={name} onChange={(e) => setName(e.target.value)} placeholder="e.g. Root canal + crown" className="mt-1.5 h-10" data-testid="package-name-input" />
            </div>
            <div>
              <Label className="text-xs">Sessions</Label>
              <Input type="number" min="1" step="1" value={sessions} onChange={(e) => setSessions(e.target.value)} placeholder="6" className="mt-1.5 h-10" data-testid="package-sessions-input" />
            </div>
            <div>
              <Label className="text-xs">Total (₹)</Label>
              <Input type="number" min="0" step="any" value={total} onChange={(e) => setTotal(e.target.value)} placeholder="15000" className="mt-1.5 h-10" data-testid="package-total-input" />
            </div>
            <div>
              <Label className="text-xs">Advance (₹)</Label>
              <Input type="number" min="0" step="any" value={advance} onChange={(e) => setAdvance(e.target.value)} placeholder="5000" className="mt-1.5 h-10" data-testid="package-advance-input" />
            </div>
            <Button type="submit" disabled={creating} className="bg-blue-600 hover:bg-blue-700 h-10" data-testid="package-create-btn">
              {creating ? <Loader2 className="w-4 h-4 animate-spin" /> : "Create"}
            </Button>
          </form>
        </CardContent>
      </Card>

      {loading && packages === null ? (
        <div className="p-10 flex justify-center" data-testid="packages-loading">
          <Loader2 className="w-8 h-8 animate-spin text-blue-600" />
        </div>
      ) : packages === null ? (
        <Card className="border-dashed border-slate-300" data-testid="packages-unavailable">
          <CardContent className="p-10 text-center text-slate-500">
            Packages are not available yet. Once enabled, session plans and balances will appear here.
          </CardContent>
        </Card>
      ) : packages.length === 0 ? (
        <Card className="border-slate-200" data-testid="packages-empty">
          <CardContent className="p-10 text-center text-slate-500">
            No packages yet. Create the first session plan above.
          </CardContent>
        </Card>
      ) : (
        <div className="space-y-3">
          {packages.map((pkg) => {
            const pct = pkg.total_sessions > 0
              ? Math.min(100, Math.round((pkg.sessions_done / pkg.total_sessions) * 100))
              : 0;
            const complete = pkg.total_sessions > 0 && pkg.sessions_done >= pkg.total_sessions;
            return (
              <Card key={pkg.id} className="border-slate-200" data-testid={`package-row-${pkg.id}`}>
                <CardContent className="p-5">
                  <div className="flex flex-col lg:flex-row lg:items-center justify-between gap-4">
                    <div className="min-w-0 flex-1">
                      <div className="flex items-center gap-2 flex-wrap">
                        <span className="font-semibold text-slate-900">{pkg.name}</span>
                        {complete
                          ? <Badge variant="outline" className="bg-emerald-50 text-emerald-700 border-emerald-200">Completed</Badge>
                          : pkg.balance > 0
                            ? <Badge variant="outline" className="bg-amber-50 text-amber-700 border-amber-200">Balance due</Badge>
                            : <Badge variant="outline" className="bg-blue-50 text-blue-700 border-blue-200">Paid</Badge>}
                      </div>
                      <div className="text-sm text-slate-500 mt-0.5">
                        {pkg.patient_id ? (
                          <Link to={`/patients/${pkg.patient_id}`} className="hover:text-blue-700 font-medium text-slate-700">{pkg.patient_name}</Link>
                        ) : pkg.patient_name}
                        {pkg.phone ? ` · ${pkg.phone}` : ""}
                      </div>
                      <div className="mt-3 max-w-md">
                        <div className="flex items-center justify-between text-xs text-slate-500 mb-1">
                          <span>Sessions {pkg.sessions_done}/{pkg.total_sessions}</span>
                          <span>
                            Paid {formatINR(pkg.paid_amount)} of {formatINR(pkg.total_amount)}
                            {pkg.balance > 0 && <span className="text-red-600 font-semibold"> · balance {formatINR(pkg.balance)}</span>}
                          </span>
                        </div>
                        <div className="h-2 rounded-full bg-slate-100 overflow-hidden">
                          <div className="h-full bg-blue-600 rounded-full transition-all" style={{ width: `${pct}%` }} />
                        </div>
                      </div>
                    </div>

                    <div className="flex flex-wrap items-center gap-2 flex-shrink-0">
                      <Button
                        size="sm"
                        variant="outline"
                        onClick={() => recordSession(pkg)}
                        disabled={!!busyId || complete}
                        data-testid={`package-session-${pkg.id}`}
                      >
                        {busyId === `session-${pkg.id}`
                          ? <Loader2 className="w-3.5 h-3.5 mr-1.5 animate-spin" />
                          : <CheckCircle2 className="w-3.5 h-3.5 mr-1.5 text-emerald-600" />}
                        Record session
                      </Button>
                      <div className="flex items-center gap-1.5">
                        <Input
                          type="number"
                          min="0"
                          step="any"
                          value={payAmounts[pkg.id] || ""}
                          onChange={(e) => setPayAmounts((prev) => ({ ...prev, [pkg.id]: e.target.value }))}
                          placeholder="₹ amount"
                          className="h-9 w-28"
                          data-testid={`package-payment-input-${pkg.id}`}
                        />
                        <Button
                          size="sm"
                          onClick={() => recordPayment(pkg)}
                          disabled={!!busyId}
                          className="bg-blue-600 hover:bg-blue-700"
                          data-testid={`package-payment-${pkg.id}`}
                        >
                          {busyId === `payment-${pkg.id}`
                            ? <Loader2 className="w-3.5 h-3.5 mr-1.5 animate-spin" />
                            : <IndianRupee className="w-3.5 h-3.5 mr-1.5" />}
                          Record payment
                        </Button>
                      </div>
                    </div>
                  </div>
                </CardContent>
              </Card>
            );
          })}
        </div>
      )}
    </div>
  );
}
