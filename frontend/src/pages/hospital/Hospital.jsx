import React, { useCallback, useEffect, useState } from "react";
import { api, formatINR, formatApiErrorDetail } from "../../lib/api";
import { Card, CardContent, CardHeader, CardTitle } from "../../components/ui/card";
import { Button } from "../../components/ui/button";
import { Input } from "../../components/ui/input";
import { Badge } from "../../components/ui/badge";
import { Building2, BedDouble, Loader2 } from "lucide-react";
import { toast } from "sonner";

export default function Hospital() {
  const [board, setBoard] = useState({ wards: [], beds: [], summary: {} });
  const [admissions, setAdmissions] = useState([]);
  const [locked, setLocked] = useState(false);
  const [loading, setLoading] = useState(true);
  const [wardName, setWardName] = useState("");
  const [bedLabel, setBedLabel] = useState("");
  const [bedRate, setBedRate] = useState("");
  const [admit, setAdmit] = useState({ patient_id: "", bed_id: "", diagnosis: "", deposit: "" });
  const [wardId, setWardId] = useState("");
  const [patientQ, setPatientQ] = useState("");
  const [patients, setPatients] = useState([]);
  const [bill, setBill] = useState(null); // {admission_id, ...bill}
  const [item, setItem] = useState({ description: "", quantity: "1", unit_price: "" });
  const [depositAmt, setDepositAmt] = useState("");
  const [summary, setSummary] = useState("");

  const load = useCallback(async () => {
    try {
      const [b, a] = await Promise.all([api.get("/hospital/bed-board"), api.get("/hospital/admissions", { params: { status: "admitted" } })]);
      setBoard(b.data); setAdmissions(a.data.items || []); setLocked(false);
    } catch (e) {
      if (e?.response?.status === 402) setLocked(true);
      else toast.error(formatApiErrorDetail(e?.response?.data?.detail) || "Could not load hospital");
    } finally { setLoading(false); }
  }, []);
  useEffect(() => { load(); }, [load]);
  useEffect(() => {
    if (patientQ.trim().length < 2) { setPatients([]); return; }
    const h = setTimeout(() => {
      api.get("/patients", { params: { q: patientQ.trim(), limit: 20 } })
        .then(({ data }) => setPatients(data.items || data.patients || (Array.isArray(data) ? data : [])))
        .catch(() => setPatients([]));
    }, 300);
    return () => clearTimeout(h);
  }, [patientQ]);
  const viewBill = async (admission_id) => {
    try { const { data } = await api.get(`/hospital/admissions/${admission_id}/bill`); setBill(data); }
    catch (e) { toast.error(formatApiErrorDetail(e?.response?.data?.detail) || "Could not load bill"); }
  };

  const post = async (url, body, msg) => {
    try { await api.post(url, body); toast.success(msg); load(); }
    catch (e) { toast.error(formatApiErrorDetail(e?.response?.data?.detail) || "Failed"); }
  };

  if (loading) return <div className="flex justify-center py-16"><Loader2 className="w-8 h-8 animate-spin text-blue-600" /></div>;
  if (locked) return (
    <div className="p-6 lg:p-10 max-w-3xl mx-auto" data-testid="hospital-locked">
      <h1 className="text-3xl font-bold mb-3">Hospital management</h1>
      <p className="text-slate-600 mb-6">Beds, admissions, IPD billing, discharge, nursing, OT, lab and insurance — at clinic price.</p>
      <Card><CardContent className="p-8">
        <div className="text-4xl font-bold">₹1,399<span className="text-base text-slate-500">/month</span></div>
        <div className="text-emerald-700 text-sm mt-2">Annual ₹13,990 — pay for 10 months, get 12.</div>
        <Button className="mt-6" onClick={() => (window.location.href = "/billing/upgrade")}>Upgrade to Hospital</Button>
      </CardContent></Card>
    </div>
  );

  const available = board.beds.filter((b) => b.status === "available");
  return (
    <div className="p-4 sm:p-6 lg:p-10 max-w-7xl mx-auto fade-in" data-testid="hospital-page">
      <div className="mb-6">
        <div className="text-xs uppercase tracking-[0.2em] font-semibold text-blue-600 mb-2 flex items-center gap-2"><Building2 className="w-3.5 h-3.5" /> Hospital</div>
        <h1 className="text-3xl lg:text-4xl font-bold text-slate-900" style={{ fontFamily: "Manrope" }}>Beds & admissions</h1>
        <p className="text-sm text-slate-500 mt-1">{board.summary.available || 0} available · {board.summary.occupied || 0} occupied · {admissions.length} admitted</p>
      </div>

      {(() => {
        const steps = [
          { label: "Add your first ward", done: board.wards.length > 0 },
          { label: "Add beds with daily rate", done: board.beds.length > 0 },
          { label: "Admit your first patient", done: admissions.length > 0 },
          { label: "Take a deposit / open IPD bill", done: !!bill },
          { label: "Discharge with summary", done: false },
        ];
        const doneCount = steps.filter((x) => x.done).length;
        if (doneCount >= 3) return null;
        return (
          <Card className="mb-6 border-blue-200" data-testid="hospital-onboarding-checklist">
            <CardHeader className="pb-2"><CardTitle className="text-base">Hospital setup · {doneCount}/{steps.length} done</CardTitle></CardHeader>
            <CardContent className="space-y-1.5">
              {steps.map((x) => (
                <div key={x.label} className="flex items-center gap-2 text-sm">
                  <span className={x.done ? "text-emerald-600" : "text-slate-400"}>{x.done ? "✓" : "○"}</span>
                  <span className={x.done ? "line-through text-slate-400" : "text-slate-700"}>{x.label}</span>
                </div>
              ))}
              <Button variant="outline" size="sm" className="mt-2" data-testid="hospital-replay-tour"
                onClick={() => window.dispatchEvent(new CustomEvent("hedesk:start-tour"))}>
                Take the 1-minute tour
              </Button>
            </CardContent>
          </Card>
        );
      })()}

      <div className="grid md:grid-cols-3 gap-4 mb-6">
        <Card data-tour="tour-ward"><CardHeader><CardTitle className="text-base">Add ward</CardTitle></CardHeader><CardContent className="flex gap-2">
          <Input placeholder="Ward name" value={wardName} onChange={(e) => setWardName(e.target.value)} />
          <Button onClick={() => post("/hospital/wards", { name: wardName }, "Ward added")}>Add</Button>
        </CardContent></Card>
        <Card data-tour="tour-bed"><CardHeader><CardTitle className="text-base">Add bed</CardTitle></CardHeader><CardContent className="space-y-2">
          <select className="w-full border rounded-md h-10 px-2" value={wardId} onChange={(e) => setWardId(e.target.value)}>
            <option value="">Select ward</option>
            {board.wards.map((w) => <option key={w.ward_id} value={w.ward_id}>{w.name}</option>)}
          </select><div className="flex gap-2">
          <Input placeholder="Bed label" value={bedLabel} onChange={(e) => setBedLabel(e.target.value)} />
          <Input placeholder="₹/day" type="number" value={bedRate} onChange={(e) => setBedRate(e.target.value)} />
          <Button disabled={!wardId || !bedLabel} onClick={() => post("/hospital/beds", { ward_id: wardId, label: bedLabel, daily_rate: Number(bedRate || 0) }, "Bed added")}>Add</Button>
          </div></CardContent></Card>
        <Card data-tour="tour-admit"><CardHeader><CardTitle className="text-base">Admit patient</CardTitle></CardHeader><CardContent className="space-y-2">
          <Input placeholder="Search patient by name or phone" value={patientQ} onChange={(e) => setPatientQ(e.target.value)} />
          {patients.length > 0 && (
            <select className="w-full border rounded-md h-10 px-2" value={admit.patient_id} onChange={(e) => setAdmit({ ...admit, patient_id: e.target.value })}>
              <option value="">Select patient</option>
              {patients.map((pt) => <option key={pt.patient_id} value={pt.patient_id}>{pt.name}{pt.phone ? ` · ${pt.phone}` : ""}</option>)}
            </select>
          )}
          {patientQ.trim().length >= 2 && !patients.length && <p className="text-xs text-slate-500">No patient found — add them in Patients first, then admit.</p>}
          <select className="w-full border rounded-md h-10 px-2" value={admit.bed_id} onChange={(e) => setAdmit({ ...admit, bed_id: e.target.value })}>
            <option value="">Select available bed</option>
            {available.map((b) => <option key={b.bed_id} value={b.bed_id}>{b.label} · {formatINR(b.daily_rate)}/day</option>)}
          </select>
          <Input placeholder="Diagnosis" value={admit.diagnosis} onChange={(e) => setAdmit({ ...admit, diagnosis: e.target.value })} />
          <Input placeholder="Admission deposit ₹ (optional)" type="number" value={admit.deposit} onChange={(e) => setAdmit({ ...admit, deposit: e.target.value })} />
          <Button className="w-full" disabled={!admit.patient_id || !admit.bed_id} onClick={() => post("/hospital/admissions", { ...admit, deposit: Number(admit.deposit || 0) }, "Patient admitted")}>Admit</Button>
        </CardContent></Card>
      </div>

      <h2 className="font-semibold mb-3 flex items-center gap-2"><BedDouble className="w-4 h-4" /> Bed board</h2>
      <div className="grid grid-cols-2 sm:grid-cols-4 lg:grid-cols-6 gap-3 mb-8">
        {board.beds.map((b) => (
          <Card key={b.bed_id} className={b.status === "available" ? "border-emerald-200" : b.status === "occupied" ? "border-blue-300" : "border-amber-200"}>
            <CardContent className="p-4"><div className="font-semibold">{b.label}</div>
              <div className="text-xs text-slate-500">{b.bed_type} · {formatINR(b.daily_rate)}/day</div>
              <Badge variant="outline" className="mt-2">{b.status}</Badge></CardContent>
          </Card>
        ))}
        {!board.beds.length && <p className="text-sm text-slate-500">No beds yet — add a ward, then beds.</p>}
      </div>

      <h2 className="font-semibold mb-3" data-tour="tour-admissions">Currently admitted</h2>
      <div className="space-y-2">
        {admissions.map((a) => (
          <Card key={a.admission_id}><CardContent className="p-4 flex flex-wrap items-center justify-between gap-3">
            <div><div className="font-semibold">{a.patient_name}</div>
              <div className="text-xs text-slate-500">{a.diagnosis || "—"} · {a.department || ""} · admitted {new Date(a.admitted_at).toLocaleString()}</div></div>
            <div className="flex flex-wrap gap-2 items-center">
              <Button variant="outline" onClick={() => viewBill(a.admission_id)}>IPD bill</Button>
              <select className="border rounded-md h-9 px-2 text-sm" defaultValue="" onChange={(e) => { if (e.target.value) post(`/hospital/admissions/${a.admission_id}/transfer`, { bed_id: e.target.value }, "Transferred"); }}>
                <option value="">Transfer to…</option>
                {available.map((b) => <option key={b.bed_id} value={b.bed_id}>{b.label}</option>)}
              </select>
              <Button variant="outline" onClick={() => post(`/hospital/admissions/${a.admission_id}/discharge`, { discharge_type: "discharge", summary }, "Discharged")}>Discharge</Button>
            </div>
          </CardContent></Card>
        ))}
        {!admissions.length && <p className="text-sm text-slate-500">No active admissions.</p>}
      </div>
      {admissions.length > 0 && (
        <div className="mt-4"><Input placeholder="Discharge summary (used when you tap Discharge)" value={summary} onChange={(e) => setSummary(e.target.value)} /></div>
      )}
      {bill && (
        <Card className="mt-6" data-testid="ipd-bill-panel"><CardHeader><CardTitle className="text-base">IPD bill</CardTitle></CardHeader><CardContent className="space-y-3">
          <div className="grid grid-cols-2 sm:grid-cols-4 gap-3 text-sm">
            <div>Days<br /><strong>{bill.days}</strong></div>
            <div>Bed charge<br /><strong>{formatINR(bill.bed_charge)}</strong></div>
            <div>Items<br /><strong>{formatINR(bill.items_total)}</strong></div>
            <div>Total<br /><strong>{formatINR(bill.total)}</strong></div>
            <div>Deposits paid<br /><strong>{formatINR(bill.paid)}</strong></div>
            <div>Balance due<br /><strong className={bill.balance > 0 ? "text-red-600" : "text-emerald-700"}>{formatINR(bill.balance)}</strong></div>
          </div>
          {(bill.items || []).map((i) => <div key={i.item_id} className="flex justify-between text-sm border-t pt-2"><span>{i.description} × {i.quantity}</span><span>{formatINR(i.quantity * i.unit_price)}</span></div>)}
          <div className="flex flex-wrap gap-2">
            <Input className="flex-1 min-w-[160px]" placeholder="Add item e.g. OT charges" value={item.description} onChange={(e) => setItem({ ...item, description: e.target.value })} />
            <Input className="w-20" type="number" placeholder="Qty" value={item.quantity} onChange={(e) => setItem({ ...item, quantity: e.target.value })} />
            <Input className="w-28" type="number" placeholder="₹ price" value={item.unit_price} onChange={(e) => setItem({ ...item, unit_price: e.target.value })} />
            <Button disabled={!item.description} onClick={async () => { await post(`/hospital/admissions/${bill.admission_id}/bill-items`, { description: item.description, quantity: Number(item.quantity || 1), unit_price: Number(item.unit_price || 0) }, "Item added"); viewBill(bill.admission_id); }}>Add item</Button>
          </div>
          <div className="flex flex-wrap gap-2">
            <Input className="w-40" type="number" placeholder="Deposit ₹" value={depositAmt} onChange={(e) => setDepositAmt(e.target.value)} />
            <Button variant="outline" disabled={!Number(depositAmt)} onClick={async () => { await post(`/hospital/admissions/${bill.admission_id}/deposits`, { amount: Number(depositAmt), mode: "cash" }, "Deposit recorded"); setDepositAmt(""); viewBill(bill.admission_id); }}>Record deposit</Button>
            <Button variant="ghost" onClick={() => setBill(null)}>Close bill</Button>
          </div>
        </CardContent></Card>
      )}
    </div>
  );
}
