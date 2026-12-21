import React, { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { api, formatApiErrorDetail } from "../lib/api";
import { fetchFollowUpsDue, fmtDate } from "../lib/clinicPlus";
import { openWhatsApp } from "../lib/whatsapp";
import PatientSearch from "../components/PatientSearch";
import { Card, CardContent } from "../components/ui/card";
import { Button } from "../components/ui/button";
import { Input } from "../components/ui/input";
import { Label } from "../components/ui/label";
import {
  CalendarClock, CheckCircle2, Loader2, MessageCircle, Plus, RefreshCw, CalendarPlus,
} from "lucide-react";
import { toast } from "sonner";

const SECTIONS = [
  { key: "overdue", title: "Overdue", accent: "text-red-600", border: "border-red-200", chip: "bg-red-50 text-red-700 border-red-200" },
  { key: "today", title: "Due today", accent: "text-amber-600", border: "border-amber-200", chip: "bg-amber-50 text-amber-700 border-amber-200" },
  { key: "upcoming", title: "Upcoming", accent: "text-blue-600", border: "border-slate-200", chip: "bg-blue-50 text-blue-700 border-blue-200" },
];

export default function FollowUps() {
  const [groups, setGroups] = useState(null); // null = endpoint not available yet
  const [loading, setLoading] = useState(true);
  const [busyId, setBusyId] = useState("");
  const [patient, setPatient] = useState(null);
  const [dueDate, setDueDate] = useState("");
  const [reason, setReason] = useState("");
  const [creating, setCreating] = useState(false);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      setGroups(await fetchFollowUpsDue());
    } catch (e) {
      toast.error(formatApiErrorDetail(e.response?.data?.detail) || "Could not load follow-ups");
      setGroups({ overdue: [], today: [], upcoming: [] });
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => { load(); }, [load]);

  const markDone = async (f) => {
    setBusyId(`done-${f.id}`);
    try {
      await api.post(`/followups/${f.id}/done`);
      toast.success(`Follow-up done — ${f.patient_name}`);
      load();
    } catch (e) {
      toast.error(formatApiErrorDetail(e.response?.data?.detail) || "Could not mark done");
    } finally {
      setBusyId("");
    }
  };

  const recall = async (f) => {
    setBusyId(`recall-${f.id}`);
    try {
      await api.post(`/followups/${f.id}/whatsapp`);
      toast.success(`WhatsApp recall sent to ${f.patient_name}`);
    } catch (e) {
      // Auto-send unavailable: fall back to a prefilled wa.me message.
      if (f.phone) {
        openWhatsApp(
          f.phone,
          `Hi ${f.patient_name}, this is a reminder from your clinic — your follow-up was due on ${fmtDate(f.due_date)}. Please book a visit at your convenience. Thank you.`
        );
      } else {
        toast.error(formatApiErrorDetail(e.response?.data?.detail) || "Could not send recall (no phone on record)");
      }
    } finally {
      setBusyId("");
    }
  };

  const create = async (e) => {
    e.preventDefault();
    if (!patient?.patient_id || !dueDate) {
      toast.error("Pick a patient and a due date");
      return;
    }
    setCreating(true);
    try {
      await api.post("/followups", {
        patient_id: patient.patient_id,
        due_date: dueDate,
        reason: reason.trim() || "Follow-up",
      });
      toast.success(`Follow-up set for ${patient.name}`);
      setPatient(null);
      setDueDate("");
      setReason("");
      load();
    } catch (e2) {
      toast.error(
        e2.response?.status === 404
          ? "Follow-ups are not available yet"
          : formatApiErrorDetail(e2.response?.data?.detail) || "Could not create follow-up"
      );
    } finally {
      setCreating(false);
    }
  };

  const total = groups ? groups.overdue.length + groups.today.length + groups.upcoming.length : 0;

  return (
    <div className="p-4 sm:p-6 lg:p-10 max-w-5xl mx-auto fade-in" data-testid="followups-page">
      <div className="flex items-start justify-between flex-wrap gap-4 mb-6">
        <div>
          <div className="text-xs uppercase tracking-[0.2em] font-semibold text-blue-600 mb-2 flex items-center gap-2">
            <CalendarClock className="w-3.5 h-3.5" /> Follow-ups
          </div>
          <h1 className="text-3xl lg:text-4xl font-bold text-slate-900" style={{ fontFamily: "Manrope" }}>
            Who is due back?
          </h1>
          <p className="text-sm text-slate-500 mt-1">
            Recall patients who are due — one tap on WhatsApp, or rebook them straight away.
          </p>
        </div>
        <Button variant="outline" onClick={load} disabled={loading} data-testid="followups-refresh-btn">
          <RefreshCw className={`w-4 h-4 mr-2 ${loading ? "animate-spin" : ""}`} /> Refresh
        </Button>
      </div>

      {/* Add follow-up */}
      <Card className="border-slate-200 mb-6" data-testid="followups-create-card">
        <CardContent className="p-5">
          <h3 className="font-semibold text-slate-900 mb-4 flex items-center gap-2">
            <Plus className="w-4 h-4 text-blue-600" /> Add follow-up
          </h3>
          <form onSubmit={create} className="grid sm:grid-cols-[1.4fr_1fr_1.4fr_auto] gap-3 items-end">
            <div>
              <Label className="text-xs">Patient</Label>
              <div className="mt-1.5">
                <PatientSearch value={patient} onChange={setPatient} testId="followup-patient" />
              </div>
            </div>
            <div>
              <Label className="text-xs">Due date</Label>
              <Input type="date" value={dueDate} onChange={(e) => setDueDate(e.target.value)} className="mt-1.5 h-10" data-testid="followup-due-input" />
            </div>
            <div>
              <Label className="text-xs">Reason</Label>
              <Input value={reason} onChange={(e) => setReason(e.target.value)} placeholder="e.g. Review reports" className="mt-1.5 h-10" data-testid="followup-reason-input" />
            </div>
            <Button type="submit" disabled={creating} className="bg-blue-600 hover:bg-blue-700 h-10" data-testid="followup-create-btn">
              {creating ? <Loader2 className="w-4 h-4 animate-spin" /> : "Add"}
            </Button>
          </form>
        </CardContent>
      </Card>

      {loading && !groups ? (
        <div className="p-10 flex justify-center" data-testid="followups-loading">
          <Loader2 className="w-8 h-8 animate-spin text-blue-600" />
        </div>
      ) : groups === null ? (
        <Card className="border-dashed border-slate-300" data-testid="followups-unavailable">
          <CardContent className="p-10 text-center text-slate-500">
            Follow-ups are not available yet. Once enabled, due and overdue patients will appear here.
          </CardContent>
        </Card>
      ) : total === 0 ? (
        <Card className="border-slate-200" data-testid="followups-empty">
          <CardContent className="p-10 text-center text-slate-500">
            No follow-ups due. Set a follow-up date while prescribing, or add one above.
          </CardContent>
        </Card>
      ) : (
        <div className="space-y-6">
          {SECTIONS.map(({ key, title, accent, border, chip }) => (
            groups[key].length > 0 && (
              <Card key={key} className={border} data-testid={`followups-${key}`}>
                <CardContent className="p-5">
                  <h3 className={`font-semibold flex items-center gap-2 mb-4 ${accent}`}>
                    <CalendarClock className="w-4 h-4" /> {title} ({groups[key].length})
                  </h3>
                  <div className="space-y-2">
                    {groups[key].map((f) => (
                      <div
                        key={f.id}
                        className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 p-3 rounded-lg border border-slate-200"
                        data-testid={`followup-row-${f.id}`}
                      >
                        <div className="min-w-0">
                          <div className="font-medium text-slate-900 truncate">
                            {f.patient_id ? (
                              <Link to={`/patients/${f.patient_id}`} className="hover:text-blue-700">{f.patient_name}</Link>
                            ) : f.patient_name}
                          </div>
                          <div className="flex items-center gap-2 mt-1 flex-wrap text-xs text-slate-500">
                            <span className={`px-2 py-0.5 rounded-full border ${chip}`}>{fmtDate(f.due_date) || "No date"}</span>
                            {f.reason && <span>{f.reason}</span>}
                            {f.phone && <span>{f.phone}</span>}
                          </div>
                        </div>
                        <div className="flex flex-wrap items-center gap-2 flex-shrink-0">
                          <Button
                            size="sm"
                            variant="outline"
                            onClick={() => recall(f)}
                            disabled={!!busyId}
                            data-testid={`followup-recall-${f.id}`}
                          >
                            {busyId === `recall-${f.id}`
                              ? <Loader2 className="w-3.5 h-3.5 mr-1.5 animate-spin" />
                              : <MessageCircle className="w-3.5 h-3.5 mr-1.5 text-emerald-600" />}
                            WhatsApp recall
                          </Button>
                          {f.patient_id && (
                            <Button size="sm" variant="outline" asChild data-testid={`followup-rebook-${f.id}`}>
                              <Link to={`/appointments?patient_id=${encodeURIComponent(f.patient_id)}`}>
                                <CalendarPlus className="w-3.5 h-3.5 mr-1.5 text-blue-600" /> Rebook
                              </Link>
                            </Button>
                          )}
                          <Button
                            size="sm"
                            onClick={() => markDone(f)}
                            disabled={!!busyId}
                            className="bg-emerald-600 hover:bg-emerald-700"
                            data-testid={`followup-done-${f.id}`}
                          >
                            {busyId === `done-${f.id}`
                              ? <Loader2 className="w-3.5 h-3.5 mr-1.5 animate-spin" />
                              : <CheckCircle2 className="w-3.5 h-3.5 mr-1.5" />}
                            Done
                          </Button>
                        </div>
                      </div>
                    ))}
                  </div>
                </CardContent>
              </Card>
            )
          ))}
        </div>
      )}
    </div>
  );
}
