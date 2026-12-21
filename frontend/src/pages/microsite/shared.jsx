import React from "react";
import { Star } from "lucide-react";

export const BACKEND_URL = process.env.REACT_APP_BACKEND_URL || "";
export const fileUrl = (id) => (id ? `${BACKEND_URL}/api/public/files/${id}` : "");
export const DAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"];
export const dayLabel = (d) => d[0].toUpperCase() + d.slice(1);

export function shade(hex, pct) {
  try {
    const n = parseInt(hex.slice(1), 16);
    const clamp = (v) => Math.max(0, Math.min(255, Math.round(v)));
    const r = clamp(((n >> 16) & 255) + 255 * pct);
    const g = clamp(((n >> 8) & 255) + 255 * pct);
    const b = clamp((n & 255) + 255 * pct);
    return `#${((1 << 24) + (r << 16) + (g << 8) + b).toString(16).slice(1)}`;
  } catch { return hex; }
}

export function SectionHead({ eyebrow, title, sub, primary }) {
  return (
    <div className="mb-8">
      <div className="text-xs uppercase tracking-widest font-bold mb-2" style={{ color: primary }}>{eyebrow}</div>
      <h2 className="text-2xl sm:text-3xl font-bold text-slate-900" style={{ fontFamily: "Manrope" }}>{title}</h2>
      {sub && <p className="text-slate-500 mt-2 max-w-2xl">{sub}</p>}
    </div>
  );
}

export function Stars({ rating, primary }) {
  return (
    <div className="flex gap-0.5" aria-label={`${rating} out of 5 stars`}>
      {[1, 2, 3, 4, 5].map((i) => (
        <Star key={i} className="w-4 h-4" style={{ color: primary, fill: i <= rating ? primary : "transparent" }} />
      ))}
    </div>
  );
}

export function TimingsList({ timings }) {
  const today = DAYS[(new Date().getDay() + 6) % 7];
  return (
    <ul className="divide-y divide-slate-100">
      {DAYS.map((day) => (
        <li key={day} className={`flex justify-between py-2 text-sm ${day === today ? "font-semibold text-slate-900" : "text-slate-600"}`}>
          <span>{dayLabel(day)}{day === today ? " · Today" : ""}</span>
          <span>{timings?.[day] || "Closed"}</span>
        </li>
      ))}
    </ul>
  );
}

export function mapEmbedUrl(clinic) {
  const m = clinic.microsite || {};
  if (m.map_url && /google\.[^/]+\/maps\/embed|maps\.google\.[^/]+\/maps/.test(m.map_url)) return m.map_url;
  const q = encodeURIComponent(m.map_url || clinic.address || clinic.name || "");
  return q ? `https://maps.google.com/maps?q=${q}&output=embed` : "";
}

export function whatsappLink(clinic) {
  const raw = (clinic.microsite?.whatsapp || clinic.phone || "").replace(/[^0-9]/g, "");
  if (!raw) return "";
  const number = raw.length === 10 ? `91${raw}` : raw;
  return `https://wa.me/${number}?text=${encodeURIComponent(`Hi ${clinic.name}, I would like to book an appointment.`)}`;
}

export const DEFAULT_SERVICES = [
  { title: "General consultation", description: "Routine check-ups, diagnosis and treatment plans.", price_label: "" },
  { title: "Health monitoring", description: "Vitals, lab follow-ups and chronic-condition management.", price_label: "" },
  { title: "Follow-up visits", description: "Continuity of care for ongoing treatment plans.", price_label: "" },
];
