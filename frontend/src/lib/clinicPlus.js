import { api } from "./api";

/**
 * Clinic-plus API helpers (doctor one-screen, templates, follow-ups,
 * packages, dues). The backend is being built in parallel, so every
 * reader here normalises a few plausible field names and every caller
 * treats 404 as "not available yet" instead of an error.
 */

export const isMissing = (e) => e?.response?.status === 404;

const asList = (data, keys = []) => {
  if (Array.isArray(data)) return data;
  if (!data || typeof data !== "object") return [];
  for (const k of keys) if (Array.isArray(data[k])) return data[k];
  for (const k of ["items", "results", "data"]) if (Array.isArray(data[k])) return data[k];
  return [];
};

const first = (...vals) => vals.find((v) => v !== undefined && v !== null && v !== "");

export function fmtDate(value) {
  if (!value) return "";
  const d = new Date(value);
  if (Number.isNaN(d.getTime())) return String(value).slice(0, 10);
  return d.toLocaleDateString("en-IN", { day: "numeric", month: "short", year: "numeric" });
}

export function vitalsText(vitals) {
  if (!vitals) return "";
  if (typeof vitals === "string") return vitals;
  const parts = [];
  const bp = first(vitals.bp, vitals.blood_pressure, vitals.bp_systolic ? `${vitals.bp_systolic}/${vitals.bp_diastolic || ""}` : null);
  if (bp) parts.push(`BP ${bp}`);
  const pulse = first(vitals.pulse, vitals.heart_rate);
  if (pulse) parts.push(`Pulse ${pulse}`);
  const temp = first(vitals.temperature, vitals.temp, vitals.temperature_f);
  if (temp) parts.push(`Temp ${temp}`);
  const spo2 = first(vitals.spo2, vitals.oxygen);
  if (spo2) parts.push(`SpO2 ${spo2}`);
  const weight = first(vitals.weight, vitals.weight_kg);
  if (weight) parts.push(`Wt ${weight} kg`);
  const height = first(vitals.height, vitals.height_cm);
  if (height) parts.push(`Ht ${height} cm`);
  return parts.join(" · ");
}

/** Normalise GET /clinic-plus/doctor-context/{patient_id}. Returns null on 404. */
export async function fetchDoctorContext(patientId) {
  if (!patientId) return null;
  try {
    const { data } = await api.get(`/patients/${patientId}/doctor-context`);
    const p = data?.patient || {};
    const lastVisit = first(data?.last_visit, data?.previous_visit, null);
    const lastRx = first(data?.last_prescription, data?.last_rx, data?.previous_prescription, null);
    const duesRaw = first(
      data?.dues, data?.due_amount, data?.outstanding, data?.outstanding_amount,
      data?.balance_due, p.dues, p.outstanding
    );
    const dues = typeof duesRaw === "object" && duesRaw !== null
      ? Number(first(duesRaw.total_balance, duesRaw.amount, duesRaw.total, duesRaw.balance, 0))
      : Number(duesRaw || 0);
    const allergies = first(data?.allergies, data?.allergy, p.allergies, p.allergy, "");
    return {
      raw: data,
      name: first(p.name, data?.patient_name, data?.name, ""),
      phone: first(p.phone, data?.patient_phone, data?.phone, ""),
      age: first(p.age, data?.age, ""),
      sex: first(p.sex, p.gender, data?.sex, data?.gender, ""),
      allergies: Array.isArray(allergies) ? allergies.join(", ") : allergies,
      vitals: first(data?.last_vitals, data?.vitals, data?.latest_vitals, p.vitals, null),
      lastVisit: lastVisit
        ? {
            date: first(lastVisit.date, lastVisit.visit_date, lastVisit.created_at, ""),
            label: first(lastVisit.diagnosis, lastVisit.reason, lastVisit.complaints, lastVisit.notes, ""),
          }
        : null,
      lastRx: lastRx
        ? {
            ...lastRx,
            date: first(lastRx.date, lastRx.created_at, ""),
            diagnosis: lastRx.diagnosis || "",
            medicines: Array.isArray(lastRx.medicines) ? lastRx.medicines : [],
          }
        : null,
      dues: Number.isFinite(dues) ? dues : 0,
    };
  } catch (e) {
    if (isMissing(e)) return null;
    throw e;
  }
}

/** Normalise GET /clinic-plus/templates. Returns [] on 404. */
export async function fetchTemplates() {
  try {
    const { data } = await api.get("/emr/templates");
    return asList(data, ["templates"]).map((t, i) => ({
      id: String(first(t.id, t.template_id, t.name, t.title, i)),
      name: first(t.label, t.name, t.title, "Template"),
      specialty: first(t.specialty, t.category, ""),
      diagnosis: t.diagnosis || t.diagnoses?.[0]?.label || "",
      complaints: Array.isArray(t.complaints) ? t.complaints.join(", ") : first(t.complaints, t.symptoms, ""),
      examination: Array.isArray(t.examination) ? t.examination.join(", ") : first(t.examination, t.exam, t.findings, ""),
      investigations: Array.isArray(t.investigations) ? t.investigations.join(", ") : first(t.investigations, t.tests, ""),
      advice: Array.isArray(t.advice) ? t.advice.join(". ") : first(t.advice, t.instructions, ""),
      notes: first(t.notes, t.text, t.body, ""),
      medicines: Array.isArray(t.medicines) ? t.medicines : [],
    }));
  } catch (e) {
    if (isMissing(e)) return [];
    throw e;
  }
}

export function normaliseFollowUp(f) {
  return {
    ...f,
    id: first(f.id, f.followup_id, f.follow_up_id),
    patient_id: f.patient_id,
    patient_name: first(f.patient_name, f.patient?.name, f.name, "Patient"),
    phone: first(f.phone, f.patient_phone, f.patient?.phone, ""),
    due_date: first(f.due_date, f.follow_up_date, f.date, f.scheduled_for, ""),
    reason: first(f.reason, f.notes, f.note, ""),
    status: f.status || "pending",
  };
}

/**
 * GET /clinic-plus/followups/due — accepts either
 * { overdue: [], today: [], upcoming: [] } or a flat list grouped here
 * by due date. Returns null on 404.
 */
export async function fetchFollowUpsDue() {
  try {
    const { data } = await api.get("/followups/due");
    if (data && !Array.isArray(data) && (data.overdue || data.due_today || data.today || data.upcoming)) {
      return {
        overdue: asList(data.overdue).map(normaliseFollowUp),
        today: asList(data.due_today || data.today).map(normaliseFollowUp),
        upcoming: asList(data.upcoming).map(normaliseFollowUp),
      };
    }
    const all = asList(data, ["followups", "follow_ups", "due"])
      .map(normaliseFollowUp)
      .filter((f) => !["done", "completed", "cancelled"].includes(String(f.status).toLowerCase()));
    const todayStr = new Date().toLocaleDateString("en-CA"); // YYYY-MM-DD local
    const day = (f) => String(f.due_date || "").slice(0, 10);
    return {
      overdue: all.filter((f) => day(f) && day(f) < todayStr),
      today: all.filter((f) => day(f) === todayStr),
      upcoming: all.filter((f) => !day(f) || day(f) > todayStr),
    };
  } catch (e) {
    if (isMissing(e)) return null;
    throw e;
  }
}

export function normalisePackage(pkg) {
  const totalSessions = Number(first(pkg.sessions_total, pkg.total_sessions, pkg.session_count, 0)) || 0;
  const sessionsDone = Number(first(pkg.sessions_done, pkg.completed_sessions, pkg.sessions_completed, pkg.done_sessions, 0)) || 0;
  const totalAmount = Number(first(pkg.total_amount, pkg.total, pkg.amount, pkg.price, 0)) || 0;
  const paidAmount = Number(first(pkg.paid_total, pkg.paid_amount, pkg.amount_paid, pkg.advance_paid, pkg.advance, pkg.paid, 0)) || 0;
  const balanceRaw = first(pkg.balance, pkg.balance_due, pkg.due_amount);
  return {
    ...pkg,
    id: first(pkg.id, pkg.plan_id, pkg.package_id),
    patient_id: pkg.patient_id,
    patient_name: first(pkg.patient_name, pkg.patient?.name, "Patient"),
    phone: first(pkg.phone, pkg.patient_phone, pkg.patient?.phone, ""),
    name: first(pkg.name, pkg.plan_name, pkg.title, "Package"),
    total_sessions: totalSessions,
    sessions_done: sessionsDone,
    total_amount: totalAmount,
    paid_amount: paidAmount,
    balance: balanceRaw != null ? Number(balanceRaw) || 0 : Math.max(totalAmount - paidAmount, 0),
    status: pkg.status || "",
  };
}

/** GET /clinic-plus/packages. Returns null on 404. */
export async function fetchPackages() {
  try {
    const { data } = await api.get("/treatment-plans");
    return asList(data, ["packages", "plans"]).map(normalisePackage);
  } catch (e) {
    if (isMissing(e)) return null;
    throw e;
  }
}

/**
 * GET /clinic-plus/dues-ageing — normalises bucket lists, { buckets: [...] },
 * { buckets: { "0-30": 1200 } } and flat { current, days_30, ... } shapes
 * into [{ label, amount, count }]. Returns null on 404.
 */
export async function fetchDuesAgeing() {
  try {
    const { data } = await api.get("/treatment-plans/dues-ageing");
    const rows = [];
    const push = (label, v) => {
      if (v == null) return;
      if (typeof v === "object") {
        rows.push({
          label: String(first(v.label, v.bucket, v.range, label)),
          amount: Number(first(v.amount, v.total, v.balance, 0)) || 0,
          count: first(v.count, v.patients, v.invoices, null),
        });
      } else {
        rows.push({ label: String(label), amount: Number(v) || 0, count: null });
      }
    };
    const buckets = data?.treatment_plans?.buckets ?? data?.buckets ?? data?.ageing ?? data;
    if (Array.isArray(buckets)) buckets.forEach((b, i) => push(`Bucket ${i + 1}`, b));
    else if (buckets && typeof buckets === "object") {
      Object.entries(buckets).forEach(([k, v]) => {
        if (k === "total" || k === "total_due") return;
        push(k.replace(/_/g, " "), v);
      });
    }
    const total = first(data?.total_balance, data?.total, data?.total_due, null);
    return { rows, total: total != null ? Number(total) || 0 : rows.reduce((s, r) => s + r.amount, 0) };
  } catch (e) {
    if (isMissing(e)) return null;
    throw e;
  }
}
