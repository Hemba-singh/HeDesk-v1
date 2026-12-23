import React, { useEffect, useMemo, useState } from "react";
import { api, formatApiErrorDetail, formatINR } from "../../lib/api";
import {
  Dialog, DialogContent, DialogHeader, DialogTitle, DialogDescription, DialogFooter,
} from "../ui/dialog";
import { Button } from "../ui/button";
import { Input } from "../ui/input";
import { Label } from "../ui/label";
import { Badge } from "../ui/badge";
import {
  Select, SelectContent, SelectItem, SelectTrigger, SelectValue,
} from "../ui/select";
import { Loader2, PackageCheck, AlertTriangle, Receipt, Ban } from "lucide-react";
import { toast } from "sonner";

/**
 * Reception dispensing screen for one prescription.
 * Quantities default to what the doctor asked for, capped by live stock.
 * Stock only leaves when this dialog is confirmed — and only once.
 */
export default function DispenseDialog({ open, onOpenChange, prescription, branchId, onDone }) {
  const [quantities, setQuantities] = useState({});
  const [billing, setBilling] = useState("new_invoice");
  const [invoiceId, setInvoiceId] = useState("");
  const [openInvoices, setOpenInvoices] = useState([]);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState("");

  const items = prescription?.items || [];
  const idemKey = useMemo(
    () => `dsp_${Date.now()}_${Math.random().toString(36).slice(2, 10)}`,
    [open, prescription?.prescription_id] // eslint-disable-line react-hooks/exhaustive-deps
  );

  useEffect(() => {
    if (!open || !prescription) return;
    const init = {};
    items.forEach((it) => {
      if (!it.medicine_id) return;
      const remaining = it.remaining_quantity != null
        ? Number(it.remaining_quantity)
        : Number(it.requested_quantity || 0);
      const stock = Number(it.available_stock || 0);
      init[it.medicine_id] = String(Math.max(0, Math.min(remaining || 0, stock)));
    });
    setQuantities(init);
    setBilling("new_invoice");
    setInvoiceId("");
    setError("");
    (async () => {
      try {
        const { data } = await api.get("/invoices", { params: { patient_id: prescription.patient_id, limit: 10 } });
        const list = (data.items || data || []).filter(
          (i) => ["unpaid", "partial", "draft"].includes(i.status)
        );
        setOpenInvoices(list);
      } catch (e) {
        setOpenInvoices([]);
      }
    })();
  }, [open, prescription?.prescription_id]); // eslint-disable-line react-hooks/exhaustive-deps

  const total = items.reduce((sum, it) => {
    const q = Number(quantities[it.medicine_id] || 0);
    return sum + q * Number(it.mrp || 0);
  }, 0);
  const dispensedCount = items.filter((it) => Number(quantities[it.medicine_id] || 0) > 0).length;
  const remainingOf = (it) =>
    it.remaining_quantity != null ? Number(it.remaining_quantity) : Number(it.requested_quantity || 0);
  const isPartial = items.some(
    (it) => it.medicine_id && Number(quantities[it.medicine_id] || 0) < remainingOf(it)
  );

  const submit = async () => {
    const payloadItems = Object.entries(quantities)
      .map(([medicine_id, q]) => ({ medicine_id, quantity: Number(q || 0) }))
      .filter((i) => i.quantity > 0);
    if (payloadItems.length === 0) { setError("Enter at least one quantity to dispense"); return; }
    if (billing === "append_invoice" && !invoiceId) { setError("Pick the bill to add these medicines to"); return; }

    setSubmitting(true);
    setError("");
    try {
      const { data: disp } = await api.post("/pharmacy/dispensations", {
        prescription_id: prescription.prescription_id,
      });
      const { data } = await api.post(`/pharmacy/dispensations/${disp.dispensation_id}/confirm`, {
        branch_id: branchId || null,
        items: payloadItems,
        billing,
        invoice_id: billing === "append_invoice" ? invoiceId : null,
        idempotency_key: idemKey,
      });
      toast.success(
        data.status === "dispensed"
          ? `Dispensed to ${prescription.patient_name}`
          : `Partially dispensed to ${prescription.patient_name}`
      );
      onOpenChange(false);
      onDone && onDone(data);
    } catch (e) {
      setError(formatApiErrorDetail(e.response?.data?.detail) || "Dispensing failed");
    } finally {
      setSubmitting(false);
    }
  };

  if (!prescription) return null;

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="sm:max-w-3xl max-h-[90vh] overflow-y-auto" data-testid="dispense-dialog">
        <DialogHeader>
          <DialogTitle className="flex items-center gap-2" style={{ fontFamily: "Manrope" }}>
            <PackageCheck className="w-5 h-5 text-emerald-600" /> Dispense medicines
          </DialogTitle>
          <DialogDescription>
            {prescription.patient_name} · prescribed by {prescription.doctor_name} · {prescription.date}
          </DialogDescription>
        </DialogHeader>

        <div className="space-y-4">
          <div className="border border-slate-200 rounded-lg overflow-hidden">
            <div className="grid grid-cols-[1.8fr_0.8fr_0.9fr_0.9fr] gap-2 px-3 py-2 bg-slate-50 text-xs font-semibold text-slate-500 uppercase tracking-wider">
              <div>Medicine</div>
              <div>Remaining</div>
              <div>In stock</div>
              <div>Dispense</div>
            </div>
            {items.map((it, i) => (
              <div
                key={`${it.medicine_id || it.name}-${i}`}
                className="grid grid-cols-[1.8fr_0.8fr_0.9fr_0.9fr] gap-2 px-3 py-2.5 border-t border-slate-100 items-center"
                data-testid={`dispense-row-${i}`}
              >
                <div className="min-w-0">
                  <div className="text-sm font-medium text-slate-900 truncate">{it.name}</div>
                  <div className="text-xs text-slate-400 truncate">
                    {[it.dosage, it.frequency, it.duration].filter(Boolean).join(" · ")}
                  </div>
                  {!it.in_catalogue && (
                    <Badge variant="outline" className="mt-1 bg-amber-50 border-amber-200 text-amber-700 text-[10px]">
                      Not in catalogue — add it to dispense
                    </Badge>
                  )}
                </div>
                <div className="text-sm text-slate-600">
                  {it.remaining_quantity != null ? (
                    <>
                      <span className={remainingOf(it) > 0 ? "" : "text-slate-400"}>{remainingOf(it)}</span>
                      <span className="block text-xs text-slate-400">
                        of {it.requested_quantity || 0}
                        {Number(it.dispensed_quantity) > 0 ? ` · ${it.dispensed_quantity} given` : ""}
                      </span>
                    </>
                  ) : (
                    it.requested_quantity || "—"
                  )}
                </div>
                <div className="text-sm">
                  {it.in_catalogue ? (
                    <span className={Number(it.available_stock) > 0 ? "text-emerald-700" : "text-rose-600"}>
                      {it.available_stock} {it.unit || ""}
                    </span>
                  ) : (
                    <span className="text-slate-400">—</span>
                  )}
                </div>
                <div>
                  <Input
                    type="number"
                    min="0"
                    max={Math.min(Number(it.available_stock || 0), remainingOf(it) || Number(it.available_stock || 0))}
                    step="1"
                    disabled={!it.in_catalogue || remainingOf(it) <= 0}
                    value={quantities[it.medicine_id] ?? ""}
                    onChange={(e) => setQuantities((q) => ({ ...q, [it.medicine_id]: e.target.value }))}
                    className="h-9"
                    data-testid={`dispense-qty-${i}`}
                  />
                </div>
              </div>
            ))}
          </div>

          <div className="grid sm:grid-cols-2 gap-4">
            <div>
              <Label className="text-xs">Billing</Label>
              <Select value={billing} onValueChange={setBilling}>
                <SelectTrigger className="mt-1.5 h-10" data-testid="dispense-billing-mode">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  <SelectItem value="new_invoice">Separate pharmacy bill</SelectItem>
                  <SelectItem value="append_invoice" disabled={openInvoices.length === 0}>
                    Add to an open bill{openInvoices.length === 0 ? " (none)" : ""}
                  </SelectItem>
                  <SelectItem value="no_bill">No bill (free / already paid)</SelectItem>
                </SelectContent>
              </Select>
            </div>
            {billing === "append_invoice" && (
              <div>
                <Label className="text-xs">Which bill?</Label>
                <Select value={invoiceId} onValueChange={setInvoiceId}>
                  <SelectTrigger className="mt-1.5 h-10" data-testid="dispense-invoice-select">
                    <SelectValue placeholder="Select an open bill" />
                  </SelectTrigger>
                  <SelectContent>
                    {openInvoices.map((inv) => (
                      <SelectItem key={inv.invoice_id} value={inv.invoice_id}>
                        {formatINR(inv.total || inv.amount)} · {inv.status} · {(inv.created_at || "").slice(0, 10)}
                      </SelectItem>
                    ))}
                  </SelectContent>
                </Select>
              </div>
            )}
          </div>

          <div className="flex items-center justify-between gap-3 p-3 rounded-lg bg-slate-50 border border-slate-200 flex-wrap">
            <div className="text-sm text-slate-600">
              {dispensedCount} item{dispensedCount === 1 ? "" : "s"}
              {isPartial && (
                <Badge variant="outline" className="ml-2 bg-amber-50 border-amber-200 text-amber-700">
                  Partial dispensing
                </Badge>
              )}
            </div>
            <div className="text-right">
              <div className="text-xs text-slate-500">Medicine total (MRP, GST incl.)</div>
              <div className="text-xl font-bold text-slate-900" style={{ fontFamily: "Manrope" }} data-testid="dispense-total">
                {formatINR(total)}
              </div>
            </div>
          </div>

          {error && (
            <div className="flex items-start gap-2 p-3 rounded-lg bg-red-50 border border-red-200 text-red-700 text-sm" data-testid="dispense-error">
              <AlertTriangle className="w-4 h-4 mt-0.5 flex-shrink-0" /> {error}
            </div>
          )}
        </div>

        <DialogFooter className="gap-2">
          <Button variant="outline" onClick={() => onOpenChange(false)} data-testid="dispense-cancel-btn">
            <Ban className="w-4 h-4 mr-2" /> Cancel
          </Button>
          <Button
            onClick={submit}
            disabled={submitting}
            className="bg-emerald-600 hover:bg-emerald-700"
            data-testid="dispense-confirm-btn"
          >
            {submitting ? <Loader2 className="w-4 h-4 mr-2 animate-spin" /> : <Receipt className="w-4 h-4 mr-2" />}
            Confirm dispensing
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
