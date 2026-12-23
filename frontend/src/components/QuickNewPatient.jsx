import React, { useEffect, useRef, useState } from "react";
import { AlertTriangle, ArrowRight, CheckCircle2, Loader2, UserPlus, X } from "lucide-react";
import { toast } from "sonner";
import { api, formatApiErrorDetail } from "../lib/api";
import { aadhaarDigits, aadhaarError, formatAadhaarInput, displayAadhaar } from "../lib/aadhaar";
import { Button } from "./ui/button";
import { Input } from "./ui/input";

/* Fast New Patient entry from a dashboard — no page change.
   mode="hospital": POST /hospital/registrations (UHID + optional OPD token,
     backend reuses the existing profile on phone+name / ABHA match).
   mode="clinic":   POST /patients (backend 409s on phone+name duplicate).
   Duplicate pre-check: typing a full phone searches existing patients and
   offers "Use existing" instead of creating a second profile.
   After save, "What next?" actions are supplied by the parent via `actions`
   ([{id,label,sub}]) and reported through onNext(actionId, patient, meta). */

const digits = (s) => String(s || "").replace(/\D/g, "").replace(/^91(?=\d{10}$)/, "");
const itemsOf = (data) =>
  Array.isArray(data) ? data : data?.items || data?.patients || data?.results || [];

export default function QuickNewPatient({ open, mode = "clinic", onClose, onSaved, onNext, actions = [] }) {
  const [form, setForm] = useState({ name: "", phone: "", age: "", gender: "", aadhar_number: "", issue_token: true });
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const [dup, setDup] = useState(null); // existing patient with same phone
  const [result, setResult] = useState(null); // {patient, token, duplicate_reused, is_new_patient}
  const nameRef = useRef(null);
  const set = (k) => (e) => setForm((f) => ({ ...f, [k]: e.target.value }));

  const reset = () => {
    setForm({ name: "", phone: "", age: "", gender: "", aadhar_number: "", issue_token: true });
    setError(""); setDup(null); setResult(null); setSaving(false);
  };
  const close = () => { reset(); onClose && onClose(); };

  useEffect(() => {
    if (open) { reset(); setTimeout(() => nameRef.current?.focus(), 60); }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open ]);
  useEffect(() => {
    if (!open) return;
    const onKey = (e) => { if (e.key === "Escape") close(); };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open ]);

  // Duplicate pre-check on full phone number.
  useEffect(() => {
    const d = digits(form.phone);
    if (!open || result || d.length < 10) { setDup(null); return; }
    const h = setTimeout(() => {
      api.get("/patients", { params: { q: d, limit: 8 } })
        .then(({ data }) => {
          const hit = itemsOf(data).find((p) => digits(p.phone) === d);
          setDup(hit || null);
        })
        .catch(() => setDup(null));
    }, 350);
    return () => clearTimeout(h);
  }, [form.phone, open, result]);

  if (!open) return null;

  const finish = (res) => {
    setResult(res);
    if (onSaved && res.patient) onSaved(res.patient, res);
  };

  const save = async (existing) => {
    setError("");
    if (!existing && !form.name.trim()) { setError("Enter patient name"); nameRef.current?.focus(); return; }
    if (!existing && mode === "clinic" && (!form.age || !form.gender || digits(form.phone).length < 10)) {
      setError("Clinic patient needs phone, age and sex"); return;
    }
    if (!existing && aadhaarError(form.aadhar_number)) { setError(aadhaarError(form.aadhar_number)); return; }
    setSaving(true);
    try {
      if (mode === "hospital") {
        const body = existing
          ? { patient_id: existing.patient_id, issue_token: !!form.issue_token, registration_type: "walk_in" }
          : {
              name: form.name.trim(), phone: form.phone.trim() || undefined,
              age: form.age === "" ? undefined : Number(form.age),
              gender: form.gender || undefined,
              aadhar_number: aadhaarDigits(form.aadhar_number) || undefined,
              issue_token: !!form.issue_token, registration_type: "walk_in",
            };
        const { data } = await api.post("/hospital/registrations", body);
        toast.success(data.duplicate_reused ? "Existing patient — same UHID reused"
          : data.token ? "Patient added & token issued" : "Patient added");
        finish(data);
      } else if (existing) {
        finish({ patient: existing, token: null, duplicate_reused: true, is_new_patient: false });
      } else {
        const { data } = await api.post("/patients", {
          name: form.name.trim(), phone: form.phone.trim(),
          age: Number(form.age), gender: form.gender,
          aadhar_number: aadhaarDigits(form.aadhar_number),
        });
        toast.success("Patient added");
        finish({ patient: data, token: null, duplicate_reused: false, is_new_patient: true });
      }
    } catch (e) {
      const detail = e?.response?.data?.detail;
      if (e?.response?.status === 409 && detail?.patient_id) {
        // Backend duplicate guard — offer the existing profile.
        setDup({ patient_id: detail.patient_id, uhid: detail.uhid, name: detail.name, phone: form.phone });
        setError("Patient already registered with this phone + name. Use existing below.");
      } else {
        setError(formatApiErrorDetail(detail) || e.message || "Could not save patient");
      }
    } finally { setSaving(false); }
  };

  const patient = result?.patient;
  return (
    <div className="fixed inset-0 z-50 flex items-start justify-center overflow-y-auto bg-slate-900/45 p-4 backdrop-blur-[2px]"
      onClick={close} data-testid="quick-new-patient-modal" role="dialog" aria-modal="true" aria-label="New patient">
      <div className="mt-10 w-full max-w-lg overflow-hidden rounded-3xl border border-slate-200 bg-white shadow-xl"
        onClick={(e) => e.stopPropagation()}>
        <div className="flex items-center justify-between border-b border-slate-100 px-6 py-4">
          <div className="flex items-center gap-3">
            <span className="flex h-10 w-10 items-center justify-center rounded-2xl bg-blue-600 text-white">
              <UserPlus className="h-5 w-5" />
            </span>
            <div>
              <div className="text-base font-bold tracking-tight text-slate-900">New patient</div>
              <div className="text-xs text-slate-500">Fast entry — name, phone, age, sex. Done in seconds.</div>
            </div>
          </div>
          <button type="button" onClick={close} aria-label="Close"
            className="rounded-full p-2 text-slate-400 transition-colors hover:bg-slate-100 hover:text-slate-700">
            <X className="h-5 w-5" />
          </button>
        </div>

        {!result ? (
          <form className="space-y-4 px-6 py-5" onSubmit={(e) => { e.preventDefault(); save(null); }}>
            <label className="block">
              <span className="board-label mb-1.5 block">Full name *</span>
              <Input ref={nameRef} value={form.name} onChange={set("name")} placeholder="e.g. Priya Devi"
                data-testid="quick-patient-name" autoComplete="off" />
            </label>
            <div className="grid grid-cols-2 gap-3">
              <label className="block col-span-2 sm:col-span-1">
                <span className="board-label mb-1.5 block">Phone{mode === "clinic" ? " *" : ""}</span>
                <Input value={form.phone} onChange={set("phone")} placeholder="10-digit mobile"
                  inputMode="tel" data-testid="quick-patient-phone" autoComplete="off" />
              </label>
              <div className="grid grid-cols-2 gap-3 col-span-2 sm:col-span-1">
                <label className="block">
                  <span className="board-label mb-1.5 block">Age{mode === "clinic" ? " *" : ""}</span>
                  <Input type="number" min="0" max="130" value={form.age} onChange={set("age")}
                    placeholder="Age" data-testid="quick-patient-age" />
                </label>
                <label className="block">
                  <span className="board-label mb-1.5 block">Sex{mode === "clinic" ? " *" : ""}</span>
                  <select className="board-input pr-8" value={form.gender} onChange={set("gender")}
                    data-testid="quick-patient-gender">
                    <option value="">Select</option>
                    <option value="male">Male</option>
                    <option value="female">Female</option>
                    <option value="other">Other</option>
                  </select>
                </label>
              </div>
            </div>

            <label className="block">
              <span className="board-label mb-1.5 block">Aadhaar number <span className="font-normal text-slate-400">(optional)</span></span>
              <Input value={form.aadhar_number} inputMode="numeric" autoComplete="off"
                onChange={(e) => setForm((f) => ({ ...f, aadhar_number: formatAadhaarInput(e.target.value) }))}
                placeholder="1234 5678 9012" data-testid="quick-patient-aadhaar" />
              <span className="mt-1 block text-xs text-slate-400">Stored securely; full number shown to authorized staff only.</span>
            </label>
            {dup && (
              <div className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-amber-200 bg-amber-50 px-4 py-3"
                data-testid="quick-patient-duplicate">
                <div className="flex items-start gap-2 text-sm text-amber-900">
                  <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />
                  <span>
                    <strong>{dup.name || "Patient"}</strong> already registered with this phone
                    {dup.uhid ? <> · UHID <strong>{dup.uhid}</strong></> : null}. Avoid a duplicate profile.
                  </span>
                </div>
                <Button type="button" size="sm" variant="outline" disabled={saving}
                  onClick={() => save(dup)} data-testid="quick-patient-use-existing">
                  Use existing
                </Button>
              </div>
            )}
            {mode === "hospital" && (
              <label className="flex cursor-pointer items-center gap-2.5 text-sm font-medium text-slate-700">
                <input type="checkbox" className="h-4 w-4 rounded border-slate-300 accent-blue-600"
                  checked={form.issue_token}
                  onChange={(e) => setForm((f) => ({ ...f, issue_token: e.target.checked }))}
                  data-testid="quick-patient-token" />
                Give OPD token now
              </label>
            )}
            {error && <p className="text-sm font-medium text-red-600" data-testid="quick-patient-error">{error}</p>}
            <div className="flex gap-2 pt-1">
              <Button type="submit" className="h-12 flex-1 text-base" disabled={saving || !form.name.trim()}
                data-testid="quick-patient-save">
                {saving ? <Loader2 className="mr-2 h-4 w-4 animate-spin" /> : <UserPlus className="mr-2 h-4 w-4" />}
                {mode === "hospital" && form.issue_token ? "Save & get token" : "Save patient"}
              </Button>
              <Button type="button" variant="outline" className="h-12" onClick={close}>Cancel</Button>
            </div>
            <p className="text-center text-xs text-slate-400">Press Enter to save · Esc to close</p>
          </form>
        ) : (
          <div className="space-y-4 px-6 py-5" data-testid="quick-patient-result">
            <div className="rounded-2xl border border-emerald-200 bg-emerald-50 px-4 py-3.5">
              <div className="flex items-center gap-2 font-semibold text-emerald-900">
                <CheckCircle2 className="h-5 w-5 text-emerald-600" />
                {result.duplicate_reused ? "Existing patient — same UHID reused" : "Patient added"}
                {patient?.name ? ` · ${patient.name}` : ""}
              </div>
              <div className="mt-1 flex flex-wrap gap-x-4 gap-y-1 text-sm text-emerald-800">
                {patient?.uhid && <span>UHID <strong className="text-base">{patient.uhid}</strong></span>}
                {result.token && (
                  <span>Token <strong className="text-base">{result.token.token_number ?? result.token.token}</strong>
                    {result.token.department ? ` · ${result.token.department}` : ""}</span>
                )}
                {patient?.phone && <span>{patient.phone}</span>}
                {displayAadhaar(patient) && <span>Aadhaar {displayAadhaar(patient)}</span>}
              </div>
            </div>
            <div>
              <div className="text-base font-bold tracking-tight text-slate-900">What next?</div>
              <div className="text-xs text-slate-500">Patient carries into the next step — no re-search.</div>
            </div>
            <div className="grid grid-cols-2 gap-2">
              {actions.map((a) => (
                <button key={a.id} type="button" data-testid={`quick-patient-next-${a.id}`}
                  onClick={() => { close(); onNext && onNext(a.id, patient, result); }}
                  className="rounded-2xl border border-slate-200 bg-white p-4 text-left shadow-card transition-all hover:-translate-y-0.5 hover:border-blue-200 hover:bg-blue-50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-500/30">
                  <div className="flex items-center gap-1 text-sm font-semibold text-slate-900">
                    {a.label} <ArrowRight className="h-3.5 w-3.5 text-slate-400" />
                  </div>
                  {a.sub && <div className="text-xs text-slate-500">{a.sub}</div>}
                </button>
              ))}
              <button type="button" data-testid="quick-patient-next-another"
                onClick={reset}
                className="rounded-2xl border border-emerald-200 bg-white p-4 text-left shadow-card transition-all hover:-translate-y-0.5 hover:bg-emerald-50">
                <div className="text-sm font-semibold text-slate-900">Add another</div>
                <div className="text-xs text-slate-500">Next patient, same screen</div>
              </button>
              <button type="button" data-testid="quick-patient-next-done"
                onClick={close}
                className="rounded-2xl border border-slate-200 bg-white p-4 text-left shadow-card transition-all hover:-translate-y-0.5 hover:bg-slate-50">
                <div className="text-sm font-semibold text-slate-900">Done</div>
                <div className="text-xs text-slate-500">Back to dashboard</div>
              </button>
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
