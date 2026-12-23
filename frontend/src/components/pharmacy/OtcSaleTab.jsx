import React, { useCallback, useEffect, useRef, useState } from "react";
import { api, formatApiErrorDetail, formatINR } from "../../lib/api";
import { Button } from "../ui/button";
import { Input } from "../ui/input";
import { Label } from "../ui/label";
import {
  Select, SelectContent, SelectItem, SelectTrigger, SelectValue,
} from "../ui/select";
import { Loader2, ShoppingCart, Trash2 } from "lucide-react";
import { toast } from "sonner";
import MedicineAutocomplete from "./MedicineAutocomplete";

/**
 * OTC quick sale — counter sale without a prescription.
 * Schedule H/H1/X medicines are refused by the server. Loose quantity
 * (e.g. 6 tablets from a strip of 10) is priced per loose unit.
 */
export default function OtcSaleTab({ branchId, onStockChanged }) {
  const [lines, setLines] = useState([]);
  const [search, setSearch] = useState("");
  const [patientName, setPatientName] = useState("");
  const [patientPhone, setPatientPhone] = useState("");
  const [method, setMethod] = useState("cash");
  const [paidNow, setPaidNow] = useState(true);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState("");
  const [recent, setRecent] = useState([]);
  const idemRef = useRef(null);

  const loadRecent = useCallback(async () => {
    try {
      const { data } = await api.get("/pharmacy/otc-sales", {
        params: { limit: 10, branch_id: branchId || undefined },
      });
      setRecent(data.items || []);
    } catch (e) {
      setRecent([]);
    }
  }, [branchId]);

  useEffect(() => { loadRecent(); }, [loadRecent]);

  const addMedicine = (m) => {
    setSearch("");
    setError("");
    if (m.rx_required || ["H", "H1", "X"].includes(String(m.schedule || "").toUpperCase())) {
      setError(`${m.name} is prescription-only — dispense it from the Dispensing tab.`);
      return;
    }
    setLines((prev) => {
      const found = prev.find((l) => l.medicine_id === m.medicine_id);
      if (found) {
        return prev.map((l) => (l.medicine_id === m.medicine_id
          ? { ...l, quantity: Number(l.quantity || 0) + 1 } : l));
      }
      return [...prev, {
        medicine_id: m.medicine_id, name: m.name, strength: m.strength,
        unit: m.unit || "unit", loose_unit: m.loose_unit || "tablet",
        pack_size: Number(m.pack_size || 1), mrp: Number(m.current_mrp || m.default_mrp || 0),
        stock: Number(m.stock || 0), quantity: 1,
        quantity_unit: Number(m.pack_size || 1) > 1 ? "loose" : "pack",
      }];
    });
  };

  const setLine = (id, key, val) =>
    setLines((prev) => prev.map((l) => (l.medicine_id === id ? { ...l, [key]: val } : l)));

  const lineAmount = (l) => {
    const packQty = l.quantity_unit === "loose" && l.pack_size > 1
      ? Number(l.quantity || 0) / l.pack_size : Number(l.quantity || 0);
    return packQty * l.mrp;
  };
  const total = lines.reduce((s, l) => s + lineAmount(l), 0);

  const submit = async () => {
    const items = lines
      .filter((l) => Number(l.quantity) > 0)
      .map((l) => ({ medicine_id: l.medicine_id, quantity: Number(l.quantity), quantity_unit: l.quantity_unit }));
    if (!items.length) { setError("Add at least one medicine"); return; }
    if (!idemRef.current) idemRef.current = `otc-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`;
    setSubmitting(true);
    setError("");
    try {
      const { data } = await api.post("/pharmacy/otc-sales", {
        branch_id: branchId || null,
        patient_name: patientName, patient_phone: patientPhone,
        items, billing: "new_invoice",
        payment_amount: paidNow ? total : 0, payment_method: method,
        idempotency_key: idemRef.current,
      });
      toast.success(`Sold · ${formatINR(data.total)}${data.invoice ? ` · bill ${data.invoice.status}` : ""}`);
      setLines([]); setPatientName(""); setPatientPhone("");
      idemRef.current = null;
      loadRecent();
      onStockChanged && onStockChanged();
    } catch (e) {
      setError(formatApiErrorDetail(e.response?.data?.detail) || "Sale failed");
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="grid lg:grid-cols-3 gap-6" data-testid="otc-sale-tab">
      <div className="lg:col-span-2 space-y-4">
        <div>
          <Label className="text-xs">Search medicine</Label>
          <div className="mt-1.5">
            <MedicineAutocomplete value={search} onChange={setSearch} onPick={addMedicine} index="otc" />
          </div>
          <p className="text-xs text-slate-400 mt-1">
            Counter sale, no prescription needed. Schedule H medicines are blocked here.
          </p>
        </div>

        {lines.length === 0 ? (
          <div className="p-8 text-center text-sm text-slate-400 border border-dashed border-slate-200 rounded-xl">
            Search and add medicines to start a sale.
          </div>
        ) : (
          <div className="space-y-2">
            {lines.map((l) => (
              <div key={l.medicine_id} className="flex flex-wrap items-center gap-3 p-3 bg-white border border-slate-200 rounded-xl">
                <div className="min-w-[10rem] flex-1">
                  <div className="text-sm font-medium text-slate-900">
                    {l.name} {l.strength ? <span className="text-slate-400">· {l.strength}</span> : null}
                  </div>
                  <div className="text-xs text-slate-400">
                    {formatINR(l.mrp)}/{l.unit}
                    {l.pack_size > 1 ? ` · ${l.pack_size} ${l.loose_unit}s/${l.unit} · ${formatINR(l.mrp / l.pack_size)}/${l.loose_unit}` : ""}
                    {` · ${l.stock} ${l.unit} in stock`}
                  </div>
                </div>
                <Input type="number" min="0" step="any" value={l.quantity}
                  onChange={(e) => setLine(l.medicine_id, "quantity", e.target.value)}
                  className="w-24 h-10" data-testid={`otc-qty-${l.medicine_id}`} />
                {l.pack_size > 1 ? (
                  <Select value={l.quantity_unit} onValueChange={(v) => setLine(l.medicine_id, "quantity_unit", v)}>
                    <SelectTrigger className="w-32 h-10" data-testid={`otc-unit-${l.medicine_id}`}><SelectValue /></SelectTrigger>
                    <SelectContent>
                      <SelectItem value="loose">{l.loose_unit}s (loose)</SelectItem>
                      <SelectItem value="pack">{l.unit} (full)</SelectItem>
                    </SelectContent>
                  </Select>
                ) : (
                  <span className="text-sm text-slate-500 w-32 capitalize">{l.unit}</span>
                )}
                <div className="w-24 text-right font-semibold text-slate-900">{formatINR(lineAmount(l))}</div>
                <button type="button" aria-label="Remove"
                  onClick={() => setLines((p) => p.filter((x) => x.medicine_id !== l.medicine_id))}
                  className="text-slate-300 hover:text-rose-500">
                  <Trash2 className="w-4 h-4" />
                </button>
              </div>
            ))}
          </div>
        )}

        {error && (
          <div className="p-3 rounded-lg bg-red-50 border border-red-200 text-red-700 text-sm" data-testid="otc-error">
            {error}
          </div>
        )}
      </div>

      <div className="space-y-4">
        <div className="p-4 bg-white border border-slate-200 rounded-xl space-y-3">
          <div>
            <Label className="text-xs">Customer name (optional)</Label>
            <Input value={patientName} onChange={(e) => setPatientName(e.target.value)}
              placeholder="Walk-in" className="mt-1.5 h-10" data-testid="otc-patient-name" />
          </div>
          <div>
            <Label className="text-xs">Phone (optional)</Label>
            <Input value={patientPhone} onChange={(e) => setPatientPhone(e.target.value)}
              className="mt-1.5 h-10" data-testid="otc-patient-phone" />
          </div>
          <div className="flex items-center justify-between">
            <Label className="text-xs">Paid now</Label>
            <input type="checkbox" checked={paidNow} onChange={(e) => setPaidNow(e.target.checked)}
              data-testid="otc-paid-now" />
          </div>
          {paidNow && (
            <Select value={method} onValueChange={setMethod}>
              <SelectTrigger className="h-10" data-testid="otc-method"><SelectValue /></SelectTrigger>
              <SelectContent>
                <SelectItem value="cash">Cash</SelectItem>
                <SelectItem value="upi">UPI</SelectItem>
                <SelectItem value="card">Card</SelectItem>
              </SelectContent>
            </Select>
          )}
          <div className="flex items-center justify-between pt-2 border-t border-slate-100">
            <span className="text-sm text-slate-500">Total</span>
            <span className="text-xl font-bold text-slate-900">{formatINR(total)}</span>
          </div>
          <Button onClick={submit} disabled={submitting || !lines.length}
            className="w-full bg-blue-600 hover:bg-blue-700" data-testid="otc-sell-btn">
            {submitting ? <Loader2 className="w-4 h-4 animate-spin" />
              : <><ShoppingCart className="w-4 h-4 mr-2" /> Sell &amp; bill</>}
          </Button>
        </div>

        {recent.length > 0 && (
          <div className="p-4 bg-white border border-slate-200 rounded-xl">
            <div className="text-xs uppercase tracking-wide font-semibold text-slate-400 mb-2">Recent counter sales</div>
            <div className="space-y-2">
              {recent.map((s) => (
                <div key={s.sale_id} className="flex items-center justify-between text-sm">
                  <span className="text-slate-600 truncate">
                    {s.patient_name} · {(s.items || []).map((i) => i.name).join(", ")}
                  </span>
                  <span className="font-medium text-slate-900">{formatINR(s.total)}</span>
                </div>
              ))}
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
