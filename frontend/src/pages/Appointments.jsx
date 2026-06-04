import React, { useEffect, useState } from "react";
import { api } from "../lib/api";
import { Card, CardContent } from "../components/ui/card";
import { Button } from "../components/ui/button";
import { Input } from "../components/ui/input";
import { Label } from "../components/ui/label";
import { Badge } from "../components/ui/badge";
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
  DialogFooter,
} from "../components/ui/dialog";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "../components/ui/select";
import {
  Calendar as CalendarIcon,
  Plus,
  Loader2,
  Trash2,
  Bell,
  CheckCircle2,
  XCircle,
  AlertCircle,
  ChevronLeft,
  ChevronRight,
} from "lucide-react";
import { toast } from "sonner";
import { formatApiErrorDetail } from "../lib/api";

const statusColors = {
  scheduled: "bg-blue-50 text-blue-700 border-blue-200",
  completed: "bg-emerald-50 text-emerald-700 border-emerald-200",
  cancelled: "bg-red-50 text-red-700 border-red-200",
  no_show: "bg-amber-50 text-amber-700 border-amber-200",
};

function startOfDay(d) { const x = new Date(d); x.setHours(0,0,0,0); return x; }
function endOfDay(d) { const x = new Date(d); x.setHours(23,59,59,999); return x; }
function fmtDate(d) { return d.toISOString().slice(0,10); }
function fmtTime(iso) {
  return new Date(iso).toLocaleTimeString("en-IN", { hour: "2-digit", minute: "2-digit", hour12: true });
}
function dayLabel(d) {
  return d.toLocaleDateString("en-IN", { weekday: "short", day: "numeric", month: "short" });
}

export default function Appointments() {
  const [view, setView] = useState("day"); // "day" | "week"
  const [anchor, setAnchor] = useState(new Date());
  const [appointments, setAppointments] = useState([]);
  const [patients, setPatients] = useState([]);
  const [loading, setLoading] = useState(false);
  const [open, setOpen] = useState(false);

  const load = async () => {
    setLoading(true);
    try {
      let start, end;
      if (view === "day") {
        start = startOfDay(anchor);
        end = endOfDay(anchor);
      } else {
        const day = anchor.getDay();
        const weekStart = new Date(anchor);
        weekStart.setDate(anchor.getDate() - day);
        start = startOfDay(weekStart);
        const weekEnd = new Date(weekStart);
        weekEnd.setDate(weekStart.getDate() + 6);
        end = endOfDay(weekEnd);
      }
      const { data } = await api.get("/appointments", {
        params: { start: start.toISOString(), end: end.toISOString() },
      });
      setAppointments(data);
    } catch (e) {
      toast.error("Failed to load appointments");
    } finally {
      setLoading(false);
    }
  };

  const loadPatients = async () => {
    try {
      const { data } = await api.get("/patients", { params: { limit: 200 } });
      setPatients(data.items || data);
    } catch (e) {
      console.error(e);
    }
  };

  useEffect(() => { load(); /* eslint-disable-next-line */ }, [anchor, view]);
  useEffect(() => { loadPatients(); }, []);

  const updateStatus = async (id, status) => {
    try {
      await api.put(`/appointments/${id}/status`, { status });
      toast.success(`Marked as ${status.replace("_", " ")}`);
      load();
    } catch (e) {
      toast.error("Failed to update");
    }
  };

  const deleteAppointment = async (id) => {
    if (!confirm("Delete this appointment?")) return;
    try {
      await api.delete(`/appointments/${id}`);
      toast.success("Deleted");
      load();
    } catch (e) {
      toast.error("Failed to delete");
    }
  };

  const sendReminder = async (id) => {
    try {
      const { data } = await api.post("/appointments/sms-reminder", { appointment_id: id });
      toast.success(data.message || "SMS reminder sent");
    } catch (e) {
      const status = e.response?.status;
      const detail = e.response?.data?.detail;
      if (status === 402) {
        toast.error("SMS reminders require the Pro plan", {
          action: { label: "Upgrade", onClick: () => window.location.assign("/billing/upgrade") },
        });
      } else if (status === 503) {
        toast.error(typeof detail === "string" ? detail : "MSG91 not configured");
      } else {
        toast.error(typeof detail === "string" ? detail : "Failed");
      }
    }
  };

  const navigate = (dir) => {
    const d = new Date(anchor);
    d.setDate(d.getDate() + (view === "day" ? dir : dir * 7));
    setAnchor(d);
  };

  const groupedByDay = appointments.reduce((acc, a) => {
    const k = a.date_time.slice(0, 10);
    (acc[k] = acc[k] || []).push(a);
    return acc;
  }, {});

  const days = view === "week"
    ? Array.from({ length: 7 }).map((_, i) => {
        const day = anchor.getDay();
        const start = new Date(anchor);
        start.setDate(anchor.getDate() - day + i);
        return start;
      })
    : [anchor];

  return (
    <div className="p-6 lg:p-10 max-w-7xl mx-auto fade-in" data-testid="appointments-page">
      <div className="flex items-start justify-between mb-8 flex-wrap gap-4">
        <div>
          <div className="text-xs uppercase tracking-[0.2em] font-semibold text-blue-600 mb-2">
            Schedule
          </div>
          <h1 className="text-3xl lg:text-4xl font-bold text-slate-900" style={{ fontFamily: "Manrope" }}>
            Appointments
          </h1>
        </div>
        <Button
          onClick={() => setOpen(true)}
          className="bg-blue-600 hover:bg-blue-700"
          data-testid="new-appointment-btn"
        >
          <Plus className="w-4 h-4 mr-2" /> New appointment
        </Button>
      </div>

      {/* Toolbar */}
      <div className="flex items-center justify-between mb-6 flex-wrap gap-3">
        <div className="flex items-center gap-2">
          <Button variant="outline" size="icon" onClick={() => navigate(-1)} data-testid="prev-btn">
            <ChevronLeft className="w-4 h-4" />
          </Button>
          <Button variant="outline" onClick={() => setAnchor(new Date())} data-testid="today-btn">
            Today
          </Button>
          <Button variant="outline" size="icon" onClick={() => navigate(1)} data-testid="next-btn">
            <ChevronRight className="w-4 h-4" />
          </Button>
          <div className="ml-3 text-sm font-medium text-slate-700">
            {view === "day"
              ? anchor.toLocaleDateString("en-IN", { weekday: "long", day: "numeric", month: "long", year: "numeric" })
              : `Week of ${days[0].toLocaleDateString("en-IN", { day: "numeric", month: "short" })}`}
          </div>
        </div>
        <div className="inline-flex rounded-lg bg-slate-100 p-1">
          <button
            onClick={() => setView("day")}
            className={`px-3 py-1.5 text-sm rounded-md transition-colors ${view === "day" ? "bg-white shadow-sm text-slate-900" : "text-slate-600"}`}
            data-testid="view-day-btn"
          >
            Day
          </button>
          <button
            onClick={() => setView("week")}
            className={`px-3 py-1.5 text-sm rounded-md transition-colors ${view === "week" ? "bg-white shadow-sm text-slate-900" : "text-slate-600"}`}
            data-testid="view-week-btn"
          >
            Week
          </button>
        </div>
      </div>

      {loading ? (
        <div className="flex justify-center py-20">
          <Loader2 className="w-8 h-8 animate-spin text-blue-600" />
        </div>
      ) : (
        <div className={`grid gap-4 ${view === "week" ? "grid-cols-1 lg:grid-cols-7" : "grid-cols-1"}`}>
          {days.map((d) => {
            const key = fmtDate(d);
            const list = groupedByDay[key] || [];
            return (
              <div key={key} className="space-y-3">
                {view === "week" && (
                  <div className="text-xs font-semibold text-slate-500 uppercase tracking-wider">
                    {dayLabel(d)}
                  </div>
                )}
                {list.length === 0 ? (
                  <Card className="border-dashed border-slate-300 bg-slate-50/40">
                    <CardContent className="p-6 text-center text-slate-400 text-sm">
                      No appointments
                    </CardContent>
                  </Card>
                ) : (
                  list.map((a) => (
                    <Card key={a.appointment_id} className="border-slate-200" data-testid={`appt-card-${a.appointment_id}`}>
                      <CardContent className="p-4">
                        <div className="flex items-start justify-between gap-3 mb-2">
                          <div className="flex-1 min-w-0">
                            <div className="flex items-center gap-2 flex-wrap">
                              <span className="font-semibold text-slate-900">{fmtTime(a.date_time)}</span>
                              <Badge variant="outline" className={statusColors[a.status]}>
                                {a.status.replace("_", " ")}
                              </Badge>
                            </div>
                            <div className="mt-1 font-medium text-slate-900">{a.patient_name}</div>
                            <div className="text-xs text-slate-500 mt-0.5">{a.reason || "Consultation"}</div>
                            <div className="text-xs text-slate-400 mt-0.5">{a.patient_phone}</div>
                          </div>
                          <Button variant="ghost" size="icon" onClick={() => deleteAppointment(a.appointment_id)} data-testid={`delete-appt-${a.appointment_id}`}>
                            <Trash2 className="w-4 h-4 text-slate-400 hover:text-red-600" />
                          </Button>
                        </div>
                        <div className="flex flex-wrap gap-2 mt-3 pt-3 border-t border-slate-100">
                          <Button size="sm" variant="outline" onClick={() => updateStatus(a.appointment_id, "completed")} className="h-7 text-xs" data-testid={`status-completed-${a.appointment_id}`}>
                            <CheckCircle2 className="w-3 h-3 mr-1" /> Done
                          </Button>
                          <Button size="sm" variant="outline" onClick={() => updateStatus(a.appointment_id, "cancelled")} className="h-7 text-xs" data-testid={`status-cancelled-${a.appointment_id}`}>
                            <XCircle className="w-3 h-3 mr-1" /> Cancel
                          </Button>
                          <Button size="sm" variant="outline" onClick={() => updateStatus(a.appointment_id, "no_show")} className="h-7 text-xs" data-testid={`status-noshow-${a.appointment_id}`}>
                            <AlertCircle className="w-3 h-3 mr-1" /> No-show
                          </Button>
                          <Button size="sm" variant="outline" onClick={() => sendReminder(a.appointment_id)} className="h-7 text-xs" data-testid={`reminder-${a.appointment_id}`}>
                            <Bell className="w-3 h-3 mr-1" /> SMS
                          </Button>
                        </div>
                      </CardContent>
                    </Card>
                  ))
                )}
              </div>
            );
          })}
        </div>
      )}

      <BookAppointmentDialog
        open={open}
        onOpenChange={setOpen}
        patients={patients}
        onCreated={() => { load(); }}
      />
    </div>
  );
}

function BookAppointmentDialog({ open, onOpenChange, patients, onCreated }) {
  const [form, setForm] = useState({
    patient_id: "",
    date: "",
    time: "",
    duration_minutes: 30,
    reason: "",
  });
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    if (open) {
      const t = new Date();
      t.setMinutes(0, 0, 0);
      t.setHours(t.getHours() + 1);
      setForm({
        patient_id: patients[0]?.patient_id || "",
        date: t.toISOString().slice(0, 10),
        time: t.toTimeString().slice(0, 5),
        duration_minutes: 30,
        reason: "",
      });
      setError("");
    }
  }, [open, patients]);

  const handleSubmit = async (e) => {
    e.preventDefault();
    setError("");
    setSubmitting(true);
    try {
      const dt = new Date(`${form.date}T${form.time}:00`);
      await api.post("/appointments", {
        patient_id: form.patient_id,
        date_time: dt.toISOString(),
        duration_minutes: parseInt(form.duration_minutes),
        reason: form.reason,
      });
      toast.success("Appointment booked");
      onOpenChange(false);
      onCreated();
    } catch (e) {
      const msg = formatApiErrorDetail(e.response?.data?.detail) || "Failed";
      setError(msg);
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent data-testid="book-appointment-dialog">
        <DialogHeader>
          <DialogTitle style={{ fontFamily: "Manrope" }}>Book new appointment</DialogTitle>
        </DialogHeader>
        <form onSubmit={handleSubmit} className="space-y-4">
          <div>
            <Label>Patient</Label>
            <Select value={form.patient_id} onValueChange={(v) => setForm({ ...form, patient_id: v })}>
              <SelectTrigger data-testid="appt-patient-select" className="mt-1.5">
                <SelectValue placeholder="Select patient" />
              </SelectTrigger>
              <SelectContent>
                {patients.map((p) => (
                  <SelectItem key={p.patient_id} value={p.patient_id}>
                    {p.name} · {p.phone}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </div>
          <div className="grid grid-cols-2 gap-3">
            <div>
              <Label htmlFor="apt-date">Date</Label>
              <Input id="apt-date" type="date" value={form.date} onChange={(e) => setForm({ ...form, date: e.target.value })} required data-testid="appt-date-input" className="mt-1.5" />
            </div>
            <div>
              <Label htmlFor="apt-time">Time</Label>
              <Input id="apt-time" type="time" value={form.time} onChange={(e) => setForm({ ...form, time: e.target.value })} required data-testid="appt-time-input" className="mt-1.5" />
            </div>
          </div>
          <div>
            <Label htmlFor="apt-reason">Reason (optional)</Label>
            <Input id="apt-reason" value={form.reason} onChange={(e) => setForm({ ...form, reason: e.target.value })} placeholder="e.g. General checkup" data-testid="appt-reason-input" className="mt-1.5" />
          </div>
          {error && (
            <div className="p-3 rounded-lg bg-red-50 border border-red-200 text-red-700 text-sm" data-testid="appt-error">
              {error}
            </div>
          )}
          <DialogFooter>
            <Button type="button" variant="outline" onClick={() => onOpenChange(false)}>Cancel</Button>
            <Button type="submit" disabled={submitting || !form.patient_id} className="bg-blue-600 hover:bg-blue-700" data-testid="appt-submit-btn">
              {submitting ? <Loader2 className="w-4 h-4 animate-spin" /> : "Book appointment"}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
