import React, { useCallback, useEffect, useState } from "react";
import { api, formatApiErrorDetail } from "../lib/api";
import { useAuth } from "../contexts/AuthContext";
import { Card, CardContent } from "../components/ui/card";
import { Button } from "../components/ui/button";
import { Badge } from "../components/ui/badge";
import {
  Select, SelectContent, SelectItem, SelectTrigger, SelectValue,
} from "../components/ui/select";
import {
  ListOrdered, PhoneCall, CheckCircle2, SkipForward, Clock,
  Loader2, RefreshCw, Hash, UserCheck, PlayCircle,
} from "lucide-react";
import { toast } from "sonner";

function fmtTime(iso) {
  if (!iso) return "";
  return new Date(iso).toLocaleTimeString("en-IN", { hour: "2-digit", minute: "2-digit", hour12: true });
}

function TokenBadge({ apt }) {
  if (apt?.type === "walk_in") {
    return (
      <Badge variant="outline" className="bg-purple-50 border-purple-200 text-purple-700 gap-1" data-testid={`walkin-badge-${apt.appointment_id}`}>
        <Hash className="w-3 h-3" /> Walk-in #{apt.queue_number}
      </Badge>
    );
  }
  return (
    <Badge variant="outline" className="bg-blue-50 border-blue-200 text-blue-700 gap-1" data-testid={`scheduled-badge-${apt.appointment_id}`}>
      <Clock className="w-3 h-3" /> {fmtTime(apt.date_time)}
    </Badge>
  );
}

export default function Queue() {
  const { user } = useAuth();
  const [doctors, setDoctors] = useState([]);
  const [doctorId, setDoctorId] = useState("");
  const [queue, setQueue] = useState(null);
  const [loading, setLoading] = useState(true);
  const [acting, setActing] = useState(false);

  useEffect(() => {
    (async () => {
      try {
        const { data } = await api.get("/doctors");
        setDoctors(data);
        const initial = user?.role === "doctor"
          ? user.user_id
          : data[0]?.user_id || "";
        setDoctorId(initial);
      } catch (e) {
        toast.error("Failed to load doctors");
      }
    })();
  }, [user]);

  const load = useCallback(async () => {
    if (!doctorId) return;
    setLoading(true);
    try {
      const { data } = await api.get("/queue/today", { params: { doctor_id: doctorId } });
      setQueue(data);
    } catch (e) {
      toast.error("Failed to load queue");
    } finally {
      setLoading(false);
    }
  }, [doctorId]);

  useEffect(() => { load(); }, [load]);

  // Auto-refresh every 15s
  useEffect(() => {
    if (!doctorId) return;
    const t = setInterval(load, 15000);
    return () => clearInterval(t);
  }, [doctorId, load]);

  const callNext = async () => {
    setActing(true);
    try {
      const { data } = await api.post("/queue/call-next", null, { params: { doctor_id: doctorId } });
      if (data.now_serving) {
        toast.success(`Now serving: ${data.now_serving.patient_name}`);
      } else {
        toast.message("Queue empty");
      }
      load();
    } catch (e) {
      toast.error(formatApiErrorDetail(e.response?.data?.detail) || "Failed");
    } finally {
      setActing(false);
    }
  };

  const setStatus = async (id, qs) => {
    try {
      await api.put(`/appointments/${id}/queue-status`, { queue_status: qs });
      load();
    } catch (e) {
      toast.error(formatApiErrorDetail(e.response?.data?.detail) || "Failed");
    }
  };

  if (loading && !queue) {
    return <div className="p-10 flex justify-center"><Loader2 className="w-8 h-8 animate-spin text-blue-600" /></div>;
  }

  const nowServing = queue?.now_serving;
  const waiting = queue?.waiting || [];
  const done = queue?.done || [];
  const skipped = queue?.skipped || [];

  return (
    <div className="p-6 lg:p-10 max-w-7xl mx-auto fade-in" data-testid="queue-page">
      <div className="flex items-start justify-between flex-wrap gap-4 mb-8">
        <div>
          <div className="text-xs uppercase tracking-[0.2em] font-semibold text-blue-600 mb-2">Live</div>
          <h1 className="text-3xl lg:text-4xl font-bold text-slate-900" style={{ fontFamily: "Manrope" }}>
            Today&apos;s queue
          </h1>
          <p className="text-sm text-slate-500 mt-1">Live token board. Refreshes every 15 seconds.</p>
        </div>
        <div className="flex items-center gap-2 flex-wrap">
          {doctors.length > 1 && (
            <Select value={doctorId} onValueChange={setDoctorId}>
              <SelectTrigger className="w-56 h-10" data-testid="queue-doctor-select">
                <SelectValue placeholder="Doctor" />
              </SelectTrigger>
              <SelectContent>
                {doctors.map((d) => (<SelectItem key={d.user_id} value={d.user_id}>{d.name}</SelectItem>))}
              </SelectContent>
            </Select>
          )}
          <Button variant="outline" onClick={load} disabled={loading} data-testid="refresh-queue-btn">
            <RefreshCw className={`w-4 h-4 mr-2 ${loading ? "animate-spin" : ""}`} /> Refresh
          </Button>
          <Button
            onClick={callNext}
            disabled={acting || (waiting.length === 0 && !nowServing)}
            className="bg-blue-600 hover:bg-blue-700"
            data-testid="call-next-btn"
          >
            {acting ? <Loader2 className="w-4 h-4 animate-spin mr-2" /> : <PhoneCall className="w-4 h-4 mr-2" />}
            {nowServing ? "Done + Call next" : "Call next"}
          </Button>
        </div>
      </div>

      {/* Now serving card */}
      <Card className={`border-2 mb-8 ${nowServing ? "border-blue-500 bg-gradient-to-br from-blue-50 to-white" : "border-dashed border-slate-300 bg-slate-50/40"}`} data-testid="now-serving-card">
        <CardContent className="p-8">
          <div className="text-xs uppercase tracking-[0.2em] font-semibold text-blue-600 mb-3 flex items-center gap-2">
            <PlayCircle className="w-4 h-4" /> Now serving
          </div>
          {nowServing ? (
            <div className="flex items-center justify-between gap-6 flex-wrap">
              <div>
                <div className="text-4xl lg:text-5xl font-bold text-slate-900 mb-2" style={{ fontFamily: "Manrope" }}>
                  {nowServing.patient_name}
                </div>
                <div className="flex items-center gap-2 flex-wrap">
                  <TokenBadge apt={nowServing} />
                  <span className="text-sm text-slate-600">{nowServing.reason || "Consultation"}</span>
                  <span className="text-sm text-slate-400">· {nowServing.patient_phone}</span>
                </div>
              </div>
              <Button
                size="lg"
                variant="outline"
                onClick={() => setStatus(nowServing.appointment_id, "done")}
                data-testid="mark-done-btn"
              >
                <CheckCircle2 className="w-4 h-4 mr-2 text-emerald-600" /> Mark done
              </Button>
            </div>
          ) : (
            <div className="text-slate-400 italic" data-testid="no-one-serving">
              No patient currently in consultation. Click &ldquo;Call next&rdquo; to begin.
            </div>
          )}
        </CardContent>
      </Card>

      {/* Counts */}
      <div className="grid grid-cols-2 md:grid-cols-4 gap-3 mb-6">
        <Card className="border-slate-200"><CardContent className="p-4">
          <div className="text-xs uppercase tracking-wide text-slate-500">Waiting</div>
          <div className="text-2xl font-bold text-blue-700 mt-1" style={{ fontFamily: "Manrope" }} data-testid="count-waiting">{queue?.counts?.waiting || 0}</div>
        </CardContent></Card>
        <Card className="border-slate-200"><CardContent className="p-4">
          <div className="text-xs uppercase tracking-wide text-slate-500">In consultation</div>
          <div className="text-2xl font-bold text-emerald-700 mt-1" style={{ fontFamily: "Manrope" }} data-testid="count-inprogress">{queue?.counts?.in_progress || 0}</div>
        </CardContent></Card>
        <Card className="border-slate-200"><CardContent className="p-4">
          <div className="text-xs uppercase tracking-wide text-slate-500">Done</div>
          <div className="text-2xl font-bold text-slate-700 mt-1" style={{ fontFamily: "Manrope" }} data-testid="count-done">{queue?.counts?.done || 0}</div>
        </CardContent></Card>
        <Card className="border-slate-200"><CardContent className="p-4">
          <div className="text-xs uppercase tracking-wide text-slate-500">Skipped</div>
          <div className="text-2xl font-bold text-amber-700 mt-1" style={{ fontFamily: "Manrope" }} data-testid="count-skipped">{queue?.counts?.skipped || 0}</div>
        </CardContent></Card>
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        {/* Waiting list */}
        <Card className="border-slate-200" data-testid="waiting-list">
          <CardContent className="p-5">
            <div className="flex items-center justify-between mb-4">
              <h3 className="font-semibold text-slate-900 flex items-center gap-2"><ListOrdered className="w-4 h-4 text-blue-600" /> Waiting ({waiting.length})</h3>
            </div>
            {waiting.length === 0 ? (
              <div className="text-center py-10 text-sm text-slate-400 italic">Queue is empty</div>
            ) : (
              <div className="space-y-2">
                {waiting.map((a, idx) => (
                  <div key={a.appointment_id}
                       className="flex items-center justify-between p-3 rounded-lg border border-slate-200 hover:border-blue-300 transition-colors"
                       data-testid={`waiting-row-${a.appointment_id}`}>
                    <div className="flex items-center gap-3 min-w-0">
                      <div className="w-8 h-8 rounded-full bg-blue-50 text-blue-700 flex items-center justify-center text-sm font-bold flex-shrink-0">{idx + 1}</div>
                      <div className="min-w-0">
                        <div className="font-medium text-slate-900 truncate">{a.patient_name}</div>
                        <div className="flex items-center gap-2 mt-0.5">
                          <TokenBadge apt={a} />
                          <span className="text-xs text-slate-400 truncate">{a.reason || "Consultation"}</span>
                        </div>
                      </div>
                    </div>
                    <Button size="sm" variant="ghost" onClick={() => setStatus(a.appointment_id, "skipped")} data-testid={`skip-${a.appointment_id}`} title="Skip">
                      <SkipForward className="w-4 h-4 text-slate-400 hover:text-amber-600" />
                    </Button>
                  </div>
                ))}
              </div>
            )}
          </CardContent>
        </Card>

        {/* Done + Skipped */}
        <div className="space-y-4">
          <Card className="border-slate-200" data-testid="done-list">
            <CardContent className="p-5">
              <h3 className="font-semibold text-slate-900 flex items-center gap-2 mb-4"><CheckCircle2 className="w-4 h-4 text-emerald-600" /> Completed today ({done.length})</h3>
              {done.length === 0 ? (
                <div className="text-center py-6 text-sm text-slate-400 italic">No completions yet</div>
              ) : (
                <div className="space-y-2 max-h-64 overflow-auto">
                  {done.map((a) => (
                    <div key={a.appointment_id} className="flex items-center justify-between p-2.5 rounded-lg bg-slate-50" data-testid={`done-row-${a.appointment_id}`}>
                      <div className="min-w-0">
                        <div className="text-sm font-medium text-slate-700 truncate">{a.patient_name}</div>
                        <div className="text-xs text-slate-400">{fmtTime(a.completed_at || a.date_time)}</div>
                      </div>
                      <TokenBadge apt={a} />
                    </div>
                  ))}
                </div>
              )}
            </CardContent>
          </Card>

          {skipped.length > 0 && (
            <Card className="border-slate-200" data-testid="skipped-list">
              <CardContent className="p-5">
                <h3 className="font-semibold text-slate-900 flex items-center gap-2 mb-4"><SkipForward className="w-4 h-4 text-amber-600" /> Skipped ({skipped.length})</h3>
                <div className="space-y-2">
                  {skipped.map((a) => (
                    <div key={a.appointment_id} className="flex items-center justify-between p-2.5 rounded-lg bg-amber-50/50" data-testid={`skipped-row-${a.appointment_id}`}>
                      <div className="min-w-0">
                        <div className="text-sm font-medium text-slate-700 truncate">{a.patient_name}</div>
                        <div className="text-xs text-slate-400">{a.reason || "Consultation"}</div>
                      </div>
                      <Button size="sm" variant="outline" onClick={() => setStatus(a.appointment_id, "waiting")} data-testid={`requeue-${a.appointment_id}`} className="h-7 text-xs">
                        <UserCheck className="w-3 h-3 mr-1" /> Re-queue
                      </Button>
                    </div>
                  ))}
                </div>
              </CardContent>
            </Card>
          )}
        </div>
      </div>
    </div>
  );
}
