import React, { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { Button } from "./ui/button";
import { X } from "lucide-react";

// Lightweight first-login product tour — no tour library.
// Clinic: patient -> appointment -> queue -> bill -> WhatsApp.
// Hospital: ward -> bed -> admit -> deposit/bill -> discharge.
// Auto-starts once for new users (tour_seen=false); Skip/Finish marks
// tour_seen on the server. Replay anytime from Help in the sidebar.
export const CLINIC_STEPS = [
  { route: "/patients", target: "nav-patients", title: "1. Add a patient",
    body: "Start here. Add a patient once — name and mobile number are enough. Next visit, just search their name or number." },
  { route: "/appointments", target: "nav-appointments", title: "2. Book an appointment",
    body: "Book a slot or add a walk-in in seconds. The patient appears in today's queue automatically." },
  { route: "/queue", target: "nav-queue", title: "3. Run today's queue",
    body: "Reception checks patients in, the doctor calls the next one. Everyone sees the same live queue — no shouting names." },
  { route: "/billing", target: "nav-billing", title: "4. Bill in minutes",
    body: "Generate the bill, take cash or UPI, and dues are tracked for you. No register, no end-of-day maths." },
  { route: "/appointments", target: "nav-appointments", title: "5. WhatsApp reminders",
    body: "Send appointment reminders and receipts on WhatsApp so patients remember — and show up. That's it, you're ready!" },
];

export const HOSPITAL_STEPS = [
  { route: "/hospital?tab=ipd", target: "tour-ward", title: "1. Add a ward",
    body: "Create your wards first — General, ICU, Maternity, whatever you run." },
  { route: "/hospital?tab=ipd", target: "tour-bed", title: "2. Add beds",
    body: "Add each bed with its daily rate. The bed board always shows what is free and what is occupied." },
  { route: "/hospital?tab=ipd", target: "tour-admit", title: "3. Admit a patient",
    body: "Search the patient by name or phone, pick a free bed, add the diagnosis. Admission done." },
  { route: "/hospital?tab=ipd", target: "tour-admissions", title: "4. Deposit & IPD bill",
    body: "Take an admission deposit, add charges as they happen, and the IPD bill keeps the balance ready." },
  { route: "/hospital?tab=ipd", target: "tour-admissions", title: "5. Discharge",
    body: "Write the discharge summary and tap Discharge — the bed frees up instantly. That's it, you're ready!" },
];

const STEP_ROLES = {
  "/patients": ["admin", "doctor", "receptionist", "nurse", "lab_tech", "pharmacist"],
  "/appointments": ["admin", "doctor", "receptionist"],
  "/queue": ["admin", "doctor", "receptionist", "nurse"],
  "/billing": ["admin", "doctor", "receptionist", "accountant"],
  "/hospital?tab=ipd": ["admin", "doctor", "receptionist", "nurse", "accountant"],
};

export default function ProductTour({ open, accountType, role, onClose }) {
  const navigate = useNavigate();
  const allSteps = accountType === "hospital" ? HOSPITAL_STEPS : CLINIC_STEPS;
  // Only steps this role can actually open (no RoleGuard bounces).
  const steps = allSteps.filter(
    (st) => !role || (STEP_ROLES[st.route] || []).includes(role));
  const safeSteps = steps.length ? steps : allSteps.slice(0, 1);
  const [i, setI] = useState(0);

  useEffect(() => { if (open) setI(0); }, [open ]);

  useEffect(() => {
    if (!open) return;
    const step = safeSteps[Math.min(i, safeSteps.length - 1)];
    navigate(step.route);
    // Highlight the target (nav item or hospital card) after route renders.
    const t = setTimeout(() => {
      document.querySelectorAll("[data-tour-highlight]").forEach((el) => {
        el.removeAttribute("data-tour-highlight");
        el.style.outline = "";
      });
      const el = document.querySelector(
        `[data-testid="${step.target}"], [data-tour="${step.target}"]`);
      if (el) {
        el.setAttribute("data-tour-highlight", "1");
        el.style.outline = "3px solid #2563eb";
        el.style.outlineOffset = "2px";
        el.scrollIntoView({ block: "nearest", behavior: "smooth" });
      }
    }, 350);
    return () => clearTimeout(t);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, i]);

  useEffect(() => {
    if (!open) return;
    const onKey = (e) => {
      if (e.key === "Escape") onClose();
      if (e.key === "ArrowRight") setI((v) => Math.min(v + 1, safeSteps.length - 1));
      if (e.key === "ArrowLeft") setI((v) => Math.max(v - 1, 0));
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, onClose, safeSteps.length]);

  if (!open) return null;
  const step = safeSteps[Math.min(i, safeSteps.length - 1)];
  const last = i >= safeSteps.length - 1;

  return (
    <div className="fixed inset-x-0 bottom-0 z-50 flex justify-center p-4 pointer-events-none"
         data-testid="product-tour" role="dialog" aria-label="Product tour">
      <div className="pointer-events-auto w-full max-w-md rounded-2xl border border-blue-200 bg-white shadow-2xl p-5">
        <div className="flex items-start justify-between gap-3">
          <div className="text-xs font-semibold uppercase tracking-wider text-blue-600">
            {accountType === "hospital" ? "Hospital tour" : "Clinic tour"} · {Math.min(i + 1, safeSteps.length)} of {safeSteps.length}
          </div>
          <button type="button" onClick={onClose} title="Skip tour" aria-label="Skip tour"
                  className="text-slate-400 hover:text-slate-700" data-testid="tour-skip-x">
            <X className="w-4 h-4" />
          </button>
        </div>
        <h3 className="text-lg font-bold text-slate-900 mt-1">{step.title}</h3>
        <p className="text-sm text-slate-600 mt-1">{step.body}</p>
        <div className="flex items-center gap-1.5 mt-4" aria-hidden="true">
          {safeSteps.map((s, idx) => (
            <span key={s.title} className={`h-1.5 rounded-full ${idx <= i ? "w-6 bg-blue-600" : "w-3 bg-slate-200"}`} />
          ))}
        </div>
        <div className="flex items-center gap-2 mt-4">
          <Button variant="ghost" size="sm" onClick={onClose} data-testid="tour-skip">Skip tour</Button>
          <div className="ml-auto flex gap-2">
            {i > 0 && (
              <Button variant="outline" size="sm" onClick={() => setI(i - 1)} data-testid="tour-back">Back</Button>
            )}
            {last ? (
              <Button size="sm" className="bg-blue-600 hover:bg-blue-700" onClick={onClose} data-testid="tour-finish">
                Start using HeDesk
              </Button>
            ) : (
              <Button size="sm" className="bg-blue-600 hover:bg-blue-700" onClick={() => setI(i + 1)} data-testid="tour-next">
                Next
              </Button>
            )}
          </div>
        </div>
        <p className="text-[11px] text-slate-400 mt-3">Replay anytime: Help &amp; tour in the sidebar.</p>
      </div>
    </div>
  );
}
