import React, { useEffect, useState } from "react";
import { api, formatApiErrorDetail } from "../lib/api";
import { Button } from "../components/ui/button";
import { Input } from "../components/ui/input";
import { Label } from "../components/ui/label";
import { Textarea } from "../components/ui/textarea";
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
import { Plus, Trash2, Loader2, Pill, Star, RotateCcw, MessageCircle, Printer } from "lucide-react";
import { toast } from "sonner";
import MedicineAutocomplete from "./pharmacy/MedicineAutocomplete";
import { fetchDoctorContext, fetchTemplates, vitalsText } from "../lib/clinicPlus";
import { queueAction } from "../lib/queueApi";
import { wa, openWhatsApp } from "../lib/whatsapp";

const BACKEND_URL = process.env.REACT_APP_BACKEND_URL || "";

const FREQUENCY_OPTIONS = [
  "1-0-0", "0-1-0", "0-0-1",
  "1-0-1", "1-1-0", "0-1-1",
  "1-1-1", "SOS",
];

const INSTRUCTION_OPTIONS = [
  "After food",
  "Before food",
  "With water",
  "At bedtime",
  "On empty stomach",
];

const FAVOURITES_KEY = "hedesk.rx.favourites.v1";

function blankRow() {
  return {
    name: "", dosage: "", frequency: "1-0-1", duration: "5 days",
    instructions: "After food", medicine_id: null, quantity: "",
  };
}

function normaliseRow(m) {
  return {
    ...blankRow(),
    ...m,
    name: m?.name || "",
    quantity: m?.quantity ?? "",
  };
}

function loadFavourites() {
  try {
    const list = JSON.parse(localStorage.getItem(FAVOURITES_KEY) || "[]");
    return Array.isArray(list) ? list.filter((m) => m?.name) : [];
  } catch (e) {
    return [];
  }
}

const escapeHtml = (value) =>
  String(value ?? "").replace(/[&<>"']/g, (c) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
  }[c]));

/**
 * Prescription form. Optional chained finish when appointmentId is passed
 * (doctor queue): Save & Complete & WhatsApp / Print completes the queue
 * entry after saving. Without it the same buttons just save + send/print.
 */
export default function PrescriptionDialog({
  open, onOpenChange, patientId, patientName, patientPhone,
  appointmentId, doctorName, onSaved, initial,
}) {
  const isEdit = !!initial;
  const [diagnosis, setDiagnosis] = useState("");
  const [date, setDate] = useState(new Date().toISOString().slice(0, 10));
  const [medicines, setMedicines] = useState([blankRow()]);
  const [notes, setNotes] = useState("");
  // Clinical fields (EMR depth)
  const [complaints, setComplaints] = useState("");
  const [vitals, setVitals] = useState({ bp: "", pulse: "", temperature: "", spo2: "", weight: "" });
  const [examination, setExamination] = useState("");
  const [icd10, setIcd10] = useState("");
  const [investigations, setInvestigations] = useState("");
  const [advice, setAdvice] = useState("");
  const [followUpDate, setFollowUpDate] = useState("");
  // Helpers
  const [context, setContext] = useState(null);
  const [templates, setTemplates] = useState([]);
  const [favourites, setFavourites] = useState(loadFavourites);
  const [templatePick, setTemplatePick] = useState("");
  const [submitting, setSubmitting] = useState("");
  const [error, setError] = useState("");

  useEffect(() => {
    if (!open) return;
    setContext(null); // never carry previous patient's last Rx/phone over
    if (initial) {
      setDiagnosis(initial.diagnosis || "");
      setDate(initial.date || new Date().toISOString().slice(0, 10));
      setMedicines(initial.medicines?.length ? initial.medicines.map(normaliseRow) : [blankRow()]);
      setNotes(initial.notes || "");
      setComplaints(initial.complaints || "");
      setVitals({ bp: "", pulse: "", temperature: "", spo2: "", weight: "", ...(initial.vitals || {}) });
      setExamination(initial.examination || initial.exam || "");
      setIcd10(initial.icd10 || initial.icd_10 || "");
      setInvestigations(initial.investigations || "");
      setAdvice(initial.advice || "");
      setFollowUpDate(initial.follow_up_date || "");
    } else {
      setDiagnosis("");
      setDate(new Date().toISOString().slice(0, 10));
      setMedicines([blankRow()]);
      setNotes("");
      setComplaints("");
      setVitals({ bp: "", pulse: "", temperature: "", spo2: "", weight: "" });
      setExamination("");
      setIcd10("");
      setInvestigations("");
      setAdvice("");
      setFollowUpDate("");
    }
    setError("");
    setFavourites(loadFavourites());
    // Repeat-last-Rx source + specialty templates; both hide on 404.
    let cancelled = false;
    if (patientId && !initial) {
      fetchDoctorContext(patientId)
        .then((ctx) => { if (!cancelled) setContext(ctx); })
        .catch(() => { if (!cancelled) setContext(null); });
    } else {
      setContext(null);
    }
    fetchTemplates()
      .then((list) => { if (!cancelled) setTemplates(list); })
      .catch(() => { if (!cancelled) setTemplates([]); });
    return () => { cancelled = true; };
  }, [open, initial, patientId]);

  const updateRow = (i, key, val) => {
    setMedicines((prev) => prev.map((row, idx) => (idx === i ? { ...row, [key]: val } : row)));
  };

  const addRow = (row) => setMedicines((prev) => {
    const clean = prev.filter((m) => m.name?.trim());
    return [...clean, row ? normaliseRow(row) : blankRow()];
  });
  const removeRow = (i) => setMedicines((prev) => (prev.length > 1 ? prev.filter((_, idx) => idx !== i) : prev));

  const isFavourite = (row) =>
    !!row.name?.trim() && favourites.some((f) => f.name.toLowerCase() === row.name.trim().toLowerCase());

  const toggleFavourite = (row) => {
    if (!row.name?.trim()) return;
    setFavourites((prev) => {
      const next = isFavourite(row)
        ? prev.filter((f) => f.name.toLowerCase() !== row.name.trim().toLowerCase())
        : [...prev, { ...row, quantity: row.quantity ?? "" }];
      try { localStorage.setItem(FAVOURITES_KEY, JSON.stringify(next)); } catch (e) { /* private mode */ }
      return next;
    });
  };

  const repeatLastRx = () => {
    const last = context?.lastRx;
    if (!last?.medicines?.length) return;
    setMedicines(last.medicines.map(normaliseRow));
    if (last.diagnosis && !diagnosis) setDiagnosis(last.diagnosis);
    toast.success("Last prescription loaded — check before saving");
  };

  const appendText = (setter, value) => {
    if (!value) return;
    setter((prev) => (prev?.trim() ? `${prev.trim()}\n${value}` : value));
  };

  const applyTemplate = (templateId) => {
    const t = templates.find((x) => x.id === templateId);
    if (!t) return;
    if (t.diagnosis && !diagnosis) setDiagnosis(t.diagnosis);
    appendText(setComplaints, t.complaints);
    appendText(setExamination, t.examination);
    appendText(setInvestigations, t.investigations);
    appendText(setAdvice, t.advice);
    appendText(setNotes, t.notes);
    if (t.medicines?.length) {
      setMedicines((prev) => {
        const current = prev.filter((m) => m.name?.trim());
        const rows = t.medicines.map(normaliseRow);
        return current.length ? [...current, ...rows] : rows;
      });
    }
    toast.success(`${t.name} template applied`);
  };

  const clinicalSummary = () => {
    const lines = [];
    if (complaints.trim()) lines.push(`Complaints: ${complaints.trim()}`);
    const v = vitalsText(vitals);
    if (v) lines.push(`Vitals: ${v}`);
    if (examination.trim()) lines.push(`Examination: ${examination.trim()}`);
    if (icd10.trim()) lines.push(`ICD-10: ${icd10.trim()}`);
    if (investigations.trim()) lines.push(`Investigations: ${investigations.trim()}`);
    if (advice.trim()) lines.push(`Advice: ${advice.trim()}`);
    if (followUpDate) lines.push(`Follow-up: ${followUpDate}`);
    return lines.join("\n");
  };

  const savePrescription = async (cleanMeds) => {
    const clinical = {
      complaints: complaints.trim(),
      vitals: { pulse: Number(vitals.pulse)||null, temperature_f: Number(vitals.temperature)||null, spo2: Number(vitals.spo2)||null, weight_kg: Number(vitals.weight)||null, bp_systolic: Number(String(vitals.bp).split("/")[0])||null, bp_diastolic: Number(String(vitals.bp).split("/")[1])||null },
      examination: examination.trim(),
      icd10_code: icd10.trim(),
      investigations: investigations.split(",").map(s=>s.trim()).filter(Boolean),
      advice: advice.trim(),
      follow_up_date: followUpDate || null,
    };
    const base = { diagnosis, date, medicines: cleanMeds, notes };
    const send = (payload) => (isEdit
      ? api.put(`/prescriptions/${initial.prescription_id}`, payload)
      : api.post("/prescriptions", { patient_id: patientId, ...payload }));
    try {
      const { data } = await send({ ...base, ...clinical });
      return data;
    } catch (e) {
      // Older backend may reject unknown clinical fields (422). Retry once
      // with the original shape, folding the clinical summary into notes
      // so nothing the doctor typed is lost.
      if (e.response?.status !== 422) throw e;
      const summary = clinicalSummary();
      const mergedNotes = [notes.trim(), summary].filter(Boolean).join("\n");
      const { data } = await send({ ...base, notes: mergedNotes });
      return data;
    }
  };

  const createFollowUp = async (saved) => {
    if (!followUpDate || isEdit || !patientId) return false;
    try {
      await api.post("/followups", {
        patient_id: patientId,
        due_date: followUpDate,
        reason: diagnosis ? `Follow-up — ${diagnosis}` : "Follow-up",
        prescription_id: saved?.prescription_id || null,
      });
      toast.success(`Follow-up set for ${followUpDate}`);
      return true;
    } catch (e) {
      if (e.response?.status !== 404) {
        toast.warning("Prescription saved, but follow-up could not be created");
      }
      return false;
    }
  };

  const rxText = (saved, cleanMeds) => {
    const lines = [`*Prescription*`, `Patient: ${patientName || saved?.patient_name || ""}`, `Date: ${date}`, `Doctor: ${doctorName || ""}`];
    if (diagnosis) lines.push(`Diagnosis: ${diagnosis}`);
    lines.push("", "*Medicines:*");
    cleanMeds.forEach((m, i) => {
      const parts = [`${i + 1}. ${m.name}`];
      if (m.dosage) parts.push(m.dosage);
      if (m.frequency) parts.push(m.frequency);
      if (m.duration) parts.push(`for ${m.duration}`);
      if (m.instructions) parts.push(`(${m.instructions})`);
      lines.push(parts.join(" — "));
    });
    if (advice.trim()) lines.push("", `Advice: ${advice.trim()}`);
    if (followUpDate) lines.push(`Follow-up: ${followUpDate}`);
    if (notes.trim()) lines.push("", `Notes: ${notes.trim()}`);
    return lines.join("\n");
  };

  const printRx = async (saved, cleanMeds, printWindow) => {
    let clinic = null;
    try {
      const { data } = await api.get("/clinic/settings");
      clinic = data;
    } catch (e) { /* print with basics */ }
    const w = printWindow || window.open("", "_blank", "width=900,height=1000");
    if (!w) {
      toast.error("Allow pop-ups to print — prescription is saved, print it from the patient page");
      return;
    }
    const rows = cleanMeds.map((m, i) => `<tr>
      <td>${i + 1}</td><td><strong>${escapeHtml(m.name)}</strong></td>
      <td>${escapeHtml(m.dosage || "—")}</td><td>${escapeHtml(m.frequency || "—")}</td>
      <td>${escapeHtml(m.duration || "—")}</td><td>${escapeHtml(m.instructions || "—")}</td></tr>`).join("");
    const section = (title, body) => (body ? `<h2>${title}</h2><div>${escapeHtml(body).replace(/\n/g, "<br/>")}</div>` : "");
    const signature = clinic?.signature || doctorName || "";
    // Uploaded letterhead only; no auto-generated clinic header/design.
    const lh = clinic?.letterhead_enabled !== false;
    const fileUrl = (id) => (id ? `${BACKEND_URL}/api/public/files/${encodeURIComponent(id)}` : null);
    const bgImg = lh && clinic?.letterhead_background_content_type !== "application/pdf"
      ? fileUrl(clinic?.letterhead_background_file_id) : null;
    const headerImg = lh && !bgImg ? fileUrl(clinic?.letterhead_header_file_id) : null;
    const footerImg = lh && !bgImg ? fileUrl(clinic?.letterhead_footer_file_id) : null;
    const signatureImg = lh ? fileUrl(clinic?.signature_file_id) : null;
    const pageSize = clinic?.document_page_size === "A5" ? "A5" : "A4";
    const bgStyle = bgImg ? `position:relative;min-height:297mm;padding:${clinic?.letterhead_margin_top_mm ?? 42}mm ${clinic?.letterhead_margin_right_mm ?? 15}mm ${clinic?.letterhead_margin_bottom_mm ?? 18}mm ${clinic?.letterhead_margin_left_mm ?? 15}mm;` : "";
    w.document.write(`<!doctype html><html><head><title>Prescription - ${escapeHtml(patientName || saved?.patient_name || "")}</title>
      <style>
        body { font-family: Inter, -apple-system, system-ui, sans-serif; margin: 24px; color: #0f172a; font-size: 13px; }
        h1 { margin: 0 0 4px; font-size: 24px; }
        h2 { margin: 16px 0 6px; font-size: 12px; text-transform: uppercase; letter-spacing: .05em; color: #64748b; }
        .header { border-bottom: 1px solid #cbd5e1; padding-bottom: 12px; margin-bottom: 16px; }
        .info { font-size: 12px; color: #475569; line-height: 1.5; }
        table { width: 100%; border-collapse: collapse; margin-top: 8px; }
        th { text-align: left; background: #f1f5f9; padding: 8px 10px; font-size: 11px; text-transform: uppercase; color: #475569; }
        td { padding: 10px; border-bottom: 1px solid #e2e8f0; vertical-align: top; }
        .notes { margin-top: 16px; padding: 12px; background: #f8fafc; border-left: 3px solid #cbd5e1; }
        .signature { margin-top: 48px; text-align: right; color: #475569; white-space: pre-line; }
        .signature .line { border-top: 1px solid #cbd5e1; width: 220px; margin-left: auto; padding-top: 4px; }
        @page { size: ${pageSize}; margin: ${bgImg ? "0" : "12mm"}; }
        @media print { body { margin: 0; } }
      </style></head><body>
      <div style="${bgStyle}">
      ${bgImg ? `<img src="${escapeHtml(bgImg)}" alt="" style="position:absolute;inset:0;width:100%;height:100%;object-fit:fill;z-index:0" />` : ""}
      <div style="${bgImg ? "position:relative;z-index:1" : ""}">
      ${headerImg ? `<div style="margin-bottom:14px"><img src="${escapeHtml(headerImg)}" alt="Clinic letterhead" style="width:100%;max-height:110px;object-fit:contain" /></div>` : `<div style="font-family:'Times New Roman',serif;font-size:32px;font-weight:700;margin-bottom:14px">℞</div>`}
      <div><strong>Patient:</strong> ${escapeHtml(patientName || saved?.patient_name || "")}
        &nbsp; <strong>Date:</strong> ${escapeHtml(date)}
        &nbsp; <strong>Doctor:</strong> ${escapeHtml(doctorName || "")}</div>
      ${section("Complaints", complaints.trim())}
      ${section("Vitals", vitalsText(vitals))}
      ${section("Examination", examination.trim())}
      ${section("Diagnosis", [diagnosis, icd10.trim() ? `(ICD-10 ${icd10.trim()})` : ""].filter(Boolean).join(" "))}
      <h2>Medicines</h2>
      <table><thead><tr><th>#</th><th>Medicine</th><th>Dosage</th><th>Freq.</th><th>Duration</th><th>Instructions</th></tr></thead>
      <tbody>${rows}</tbody></table>
      ${section("Investigations", investigations.trim())}
      ${section("Advice", advice.trim())}
      ${followUpDate ? section("Follow-up", followUpDate) : ""}
      ${notes.trim() ? `<div class="notes"><strong>Notes:</strong> ${escapeHtml(notes.trim()).replace(/\n/g, "<br/>")}</div>` : ""}
      <div class="signature">${signatureImg ? `<img src="${escapeHtml(signatureImg)}" alt="Doctor signature" style="height:52px;object-fit:contain" />` : ""}<div class="line">${escapeHtml(signature)}</div></div>
      ${footerImg ? `<img src="${escapeHtml(footerImg)}" alt="Clinic letterhead footer" style="width:100%;max-height:80px;object-fit:contain;margin-top:24px" />` : ""}
      </div></div>
      </body></html>`);
    w.document.close();
    setTimeout(() => { w.focus(); w.print(); }, 250);
  };

  // action: "save" | "whatsapp" | "print"
  const handleFinish = async (action) => {
    setError("");
    const cleanMeds = medicines
      .filter((m) => m.name?.trim())
      .map((m) => ({ ...m, quantity: m.quantity === "" || m.quantity == null ? null : Number(m.quantity) }));
    if (cleanMeds.length === 0) {
      setError("Add at least one medicine.");
      return;
    }
    setSubmitting(action);
    // Open the print window inside the click gesture so pop-up blockers
    // do not eat it after the async save.
    const printWindow = action === "print" ? window.open("", "_blank", "width=900,height=1000") : null;
    try {
      const saved = await savePrescription(cleanMeds);
      toast.success(isEdit ? "Prescription updated" : "Prescription saved");
      const followUpCreated = await createFollowUp(saved);

      if (action !== "save" && appointmentId && !isEdit) {
        const res = await queueAction(appointmentId, "complete");
        if (res.ok) toast.success("Consultation completed · sent to billing");
        else toast.warning("Prescription saved, but consultation was not completed");
      }

      if (action === "whatsapp") {
        let sent = false;
        if (saved?.prescription_id) {
          try {
            await wa.sendPrescription(saved.prescription_id);
            sent = true;
          } catch (e) { /* fall back to wa.me below */ }
        }
        if (!sent) openWhatsApp(patientPhone || context?.phone, rxText(saved, cleanMeds));
      } else if (action === "print") {
        await printRx(saved, cleanMeds, printWindow);
      }

      onOpenChange(false);
      onSaved && onSaved(saved, { isEdit, action, followUpCreated });
    } catch (e2) {
      if (printWindow) printWindow.close();
      setError(formatApiErrorDetail(e2.response?.data?.detail) || "Save failed");
    } finally {
      setSubmitting("");
    }
  };

  const busy = !!submitting;
  const chainLabel = appointmentId && !isEdit ? "Save & complete" : "Save";

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent data-testid="prescription-dialog" className="sm:max-w-3xl max-h-[90vh] overflow-y-auto">
        <DialogHeader>
          <DialogTitle className="flex items-center gap-2" style={{ fontFamily: "Manrope" }}>
            <Pill className="w-5 h-5 text-blue-600" />
            {isEdit ? "Edit prescription" : "New prescription"}
            {patientName ? <span className="text-sm font-normal text-slate-500">— {patientName}</span> : null}
          </DialogTitle>
        </DialogHeader>

        <form onSubmit={(e) => { e.preventDefault(); handleFinish("save"); }} className="space-y-4">
          <div className="grid sm:grid-cols-2 gap-3">
            <div>
              <Label className="text-xs">Doctor</Label>
              <Input value={doctorName || ""} disabled className="mt-1.5 h-10 bg-slate-50" data-testid="rx-doctor-input" />
            </div>
            <div>
              <Label className="text-xs">Date</Label>
              <Input type="date" value={date} onChange={(e) => setDate(e.target.value)} className="mt-1.5 h-10" data-testid="rx-date-input" />
            </div>
          </div>

          {(context?.lastRx?.medicines?.length > 0 || templates.length > 0) && (
            <div className="flex flex-wrap items-center gap-2">
              {context?.lastRx?.medicines?.length > 0 && (
                <Button type="button" variant="outline" size="sm" onClick={repeatLastRx} data-testid="rx-repeat-last-btn">
                  <RotateCcw className="w-3.5 h-3.5 mr-1.5 text-blue-600" /> Repeat last Rx
                </Button>
              )}
              {templates.length > 0 && (
                <Select value={templatePick} onValueChange={(v) => { applyTemplate(v); setTemplatePick(""); }}>
                  <SelectTrigger className="w-56 h-9" data-testid="rx-template-select">
                    <SelectValue placeholder="Specialty template" />
                  </SelectTrigger>
                  <SelectContent>
                    {templates.map((t) => (
                      <SelectItem key={t.id} value={t.id}>
                        {t.specialty ? `${t.specialty} — ${t.name}` : t.name}
                      </SelectItem>
                    ))}
                  </SelectContent>
                </Select>
              )}
            </div>
          )}

          <div className="grid sm:grid-cols-2 gap-3">
            <div>
              <Label className="text-xs">Complaints</Label>
              <Textarea value={complaints} onChange={(e) => setComplaints(e.target.value)} rows={2}
                placeholder="e.g. Fever 2 days, cough" className="mt-1.5" data-testid="rx-complaints-input" />
            </div>
            <div>
              <Label className="text-xs">Examination</Label>
              <Textarea value={examination} onChange={(e) => setExamination(e.target.value)} rows={2}
                placeholder="e.g. Throat congested, chest clear" className="mt-1.5" data-testid="rx-exam-input" />
            </div>
          </div>

          <div>
            <Label className="text-xs uppercase tracking-wider text-slate-500">Vitals</Label>
            <div className="grid grid-cols-3 sm:grid-cols-5 gap-2 mt-1.5">
              {[
                ["bp", "BP", "120/80"],
                ["pulse", "Pulse", "72"],
                ["temperature", "Temp", "98.6°F"],
                ["spo2", "SpO2", "98%"],
                ["weight", "Weight kg", "60"],
              ].map(([key, label, ph]) => (
                <div key={key}>
                  <Label className="text-[11px] text-slate-400">{label}</Label>
                  <Input value={vitals[key]} onChange={(e) => setVitals((v) => ({ ...v, [key]: e.target.value }))}
                    placeholder={ph} className="mt-1 h-9" data-testid={`rx-vital-${key}`} />
                </div>
              ))}
            </div>
          </div>

          <div className="grid sm:grid-cols-[1fr_140px] gap-3">
            <div>
              <Label className="text-xs">Diagnosis</Label>
              <Input
                value={diagnosis}
                onChange={(e) => setDiagnosis(e.target.value)}
                placeholder="e.g. Viral fever, hypertension"
                className="mt-1.5 h-10"
                data-testid="rx-diagnosis-input"
              />
            </div>
            <div>
              <Label className="text-xs">ICD-10</Label>
              <Input value={icd10} onChange={(e) => setIcd10(e.target.value)} placeholder="e.g. J06.9"
                className="mt-1.5 h-10 uppercase" data-testid="rx-icd10-input" />
            </div>
          </div>

          <div>
            <div className="flex items-center justify-between mb-2">
              <Label className="text-xs uppercase tracking-wider text-slate-500">Medicines</Label>
              <Button type="button" variant="ghost" size="sm" onClick={() => addRow()} className="h-7 text-xs" data-testid="rx-add-medicine-btn">
                <Plus className="w-3 h-3 mr-1" /> Add row
              </Button>
            </div>

            {favourites.length > 0 && (
              <div className="flex flex-wrap gap-1.5 mb-2" data-testid="rx-favourites">
                <span className="text-[11px] uppercase tracking-wider text-slate-400 font-semibold self-center">Favourites</span>
                {favourites.map((f, i) => (
                  <button
                    key={`${f.name}-${i}`}
                    type="button"
                    onClick={() => addRow(f)}
                    className="px-2.5 py-1 rounded-full text-xs border border-amber-200 bg-amber-50 text-amber-800 hover:border-amber-400"
                    data-testid={`rx-favourite-${i}`}
                  >
                    <Star className="w-3 h-3 inline mr-1 fill-amber-400 text-amber-400" />
                    {f.name}{f.dosage ? ` ${f.dosage}` : ""}
                  </button>
                ))}
              </div>
            )}

            <div className="border border-slate-200 rounded-lg overflow-x-auto">
              <div className="min-w-[640px]">
                <div className="grid grid-cols-[minmax(120px,1.6fr)_minmax(80px,0.85fr)_minmax(90px,0.85fr)_minmax(80px,0.85fr)_minmax(64px,0.6fr)_minmax(100px,1fr)_64px] gap-2 px-3 py-2 bg-slate-50 text-xs font-semibold text-slate-500 uppercase tracking-wider">
                  <div>Medicine</div>
                  <div>Dosage</div>
                  <div>Frequency</div>
                  <div>Duration</div>
                  <div>Qty</div>
                  <div>Instructions</div>
                  <div />
                </div>
                {medicines.map((m, i) => (
                  <div
                    key={i}
                    className="grid grid-cols-[minmax(120px,1.6fr)_minmax(80px,0.85fr)_minmax(90px,0.85fr)_minmax(80px,0.85fr)_minmax(64px,0.6fr)_minmax(100px,1fr)_64px] gap-2 px-3 py-2 border-t border-slate-100 items-center"
                    data-testid={`rx-row-${i}`}
                  >
                    <MedicineAutocomplete
                      index={i}
                      value={m.name}
                      onChange={(val) => setMedicines((prev) => prev.map((row, idx) => (
                        idx === i ? { ...row, name: val, medicine_id: null } : row
                      )))}
                      onPick={(med) => setMedicines((prev) => prev.map((row, idx) => (
                        idx === i
                          ? {
                              ...row,
                              name: med.name,
                              dosage: row.dosage || med.strength || "",
                              medicine_id: med.medicine_id,
                              quantity: row.quantity || 1,
                            }
                          : row
                      )))}
                    />
                    <Input
                      value={m.dosage}
                      onChange={(e) => updateRow(i, "dosage", e.target.value)}
                      placeholder="500mg"
                      className="h-9"
                      data-testid={`rx-dosage-${i}`}
                    />
                    <Select value={m.frequency} onValueChange={(v) => updateRow(i, "frequency", v)}>
                      <SelectTrigger className="h-9" data-testid={`rx-frequency-${i}`}>
                        <SelectValue />
                      </SelectTrigger>
                      <SelectContent>
                        {FREQUENCY_OPTIONS.map((f) => (
                          <SelectItem key={f} value={f}>{f}</SelectItem>
                        ))}
                      </SelectContent>
                    </Select>
                    <Input
                      value={m.duration}
                      onChange={(e) => updateRow(i, "duration", e.target.value)}
                      placeholder="5 days"
                      className="h-9"
                      data-testid={`rx-duration-${i}`}
                    />
                    <Input
                      type="number"
                      min="0"
                      step="1"
                      value={m.quantity ?? ""}
                      onChange={(e) => updateRow(i, "quantity", e.target.value)}
                      placeholder="0"
                      className="h-9"
                      title="Units to dispense at the pharmacy"
                      data-testid={`rx-quantity-${i}`}
                    />
                    <Input
                      value={m.instructions}
                      onChange={(e) => updateRow(i, "instructions", e.target.value)}
                      list={`rx-instr-${i}`}
                      placeholder="After food"
                      className="h-9"
                      data-testid={`rx-instructions-${i}`}
                    />
                    <datalist id={`rx-instr-${i}`}>
                      {INSTRUCTION_OPTIONS.map((opt) => <option key={opt} value={opt} />)}
                    </datalist>
                    <div className="flex items-center">
                      <Button
                        type="button"
                        variant="ghost"
                        size="icon"
                        onClick={() => toggleFavourite(m)}
                        disabled={!m.name?.trim()}
                        className="h-9 w-8"
                        title={isFavourite(m) ? "Remove from favourites" : "Save as favourite"}
                        data-testid={`rx-favourite-toggle-${i}`}
                      >
                        <Star className={`w-4 h-4 ${isFavourite(m) ? "fill-amber-400 text-amber-400" : "text-slate-300 hover:text-amber-400"}`} />
                      </Button>
                      <Button
                        type="button"
                        variant="ghost"
                        size="icon"
                        onClick={() => removeRow(i)}
                        disabled={medicines.length === 1}
                        className="h-9 w-8"
                        data-testid={`rx-remove-${i}`}
                      >
                        <Trash2 className="w-4 h-4 text-slate-400 hover:text-red-600" />
                      </Button>
                    </div>
                  </div>
                ))}
              </div>
            </div>
          </div>

          <div className="grid sm:grid-cols-2 gap-3">
            <div>
              <Label className="text-xs">Investigations</Label>
              <Textarea value={investigations} onChange={(e) => setInvestigations(e.target.value)} rows={2}
                placeholder="e.g. CBC, FBS, X-ray chest" className="mt-1.5" data-testid="rx-investigations-input" />
            </div>
            <div>
              <Label className="text-xs">Advice</Label>
              <Textarea value={advice} onChange={(e) => setAdvice(e.target.value)} rows={2}
                placeholder="e.g. Rest, plenty of fluids" className="mt-1.5" data-testid="rx-advice-input" />
            </div>
          </div>

          <div className="grid sm:grid-cols-2 gap-3">
            <div>
              <Label className="text-xs">Follow-up date</Label>
              <Input type="date" value={followUpDate} onChange={(e) => setFollowUpDate(e.target.value)}
                className="mt-1.5 h-10" data-testid="rx-followup-date-input" />
              <p className="text-xs text-slate-400 mt-1">Creates a follow-up reminder for this patient.</p>
            </div>
            <div>
              <Label className="text-xs">Additional notes (optional)</Label>
              <Textarea
                value={notes}
                onChange={(e) => setNotes(e.target.value)}
                rows={2}
                placeholder="Anything else..."
                className="mt-1.5"
                data-testid="rx-notes-input"
              />
            </div>
          </div>

          {error && (
            <div className="p-3 rounded-lg bg-red-50 border border-red-200 text-red-700 text-sm" data-testid="rx-error">
              {error}
            </div>
          )}

          <DialogFooter className="flex-wrap gap-2 sm:gap-2">
            <Button type="button" variant="outline" onClick={() => onOpenChange(false)} disabled={busy}>Cancel</Button>
            <Button
              type="button"
              variant="outline"
              onClick={() => handleFinish("print")}
              disabled={busy}
              data-testid="rx-save-print-btn"
            >
              {submitting === "print" ? <Loader2 className="w-4 h-4 animate-spin mr-2" /> : <Printer className="w-4 h-4 mr-2" />}
              {chainLabel} &amp; Print
            </Button>
            <Button
              type="button"
              onClick={() => handleFinish("whatsapp")}
              disabled={busy}
              className="bg-emerald-600 hover:bg-emerald-700"
              data-testid="rx-save-whatsapp-btn"
            >
              {submitting === "whatsapp" ? <Loader2 className="w-4 h-4 animate-spin mr-2" /> : <MessageCircle className="w-4 h-4 mr-2" />}
              {chainLabel} &amp; WhatsApp
            </Button>
            <Button type="submit" disabled={busy} className="bg-blue-600 hover:bg-blue-700" data-testid="rx-submit-btn">
              {submitting === "save" ? <Loader2 className="w-4 h-4 animate-spin" /> : (isEdit ? "Save changes" : "Save prescription")}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
