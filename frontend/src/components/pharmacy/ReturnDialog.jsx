import React, { useEffect, useState } from "react";
import { api, formatApiErrorDetail } from "../../lib/api";
import {
  Dialog, DialogContent, DialogHeader, DialogTitle, DialogDescription, DialogFooter,
} from "../ui/dialog";
import { Button } from "../ui/button";
import { Input } from "../ui/input";
import { Label } from "../ui/label";
import { Loader2, Undo2 } from "lucide-react";
import { toast } from "sonner";

/**
 * Medicine return — puts units back into the exact batch they came from.
 * Quantities are capped server-side by what was actually dispensed.
 */
export default function ReturnDialog({ open, onOpenChange, dispensation, onDone }) {
  const [quantities, setQuantities] = useState({});
  const [reason, setReason] = useState("");
  const [refund, setRefund] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState("");

  const rows = Object.values(
    (dispensation?.items || []).reduce((acc, item) => {
      (item.allocations || []).forEach((a) => {
        const key = `${item.medicine_id}:${a.batch_id}`;
        if (!acc[key]) {
          acc[key] = {
            key,
            medicine_id: item.medicine_id,
            name: item.name,
            batch_id: a.batch_id,
            batch_number: a.batch_number,
            expiry_date: a.expiry_date,
            dispensed: 0,
            mrp: a.mrp,
          };
        }
        // the same batch can be hit by several dispensing sessions — show one row
        acc[key].dispensed += Number(a.qty || 0);
      });
      return acc;
    }, {})
  );

  useEffect(() => {
    if (!open) return;
    setQuantities({});
    setReason("");
    setRefund("");
    setError("");
  }, [open]);

  const submit = async (e) => {
    e.preventDefault();
    const items = rows
      .filter((r) => Number(quantities[r.key] || 0) > 0)
      .map((r) => ({ medicine_id: r.medicine_id, batch_id: r.batch_id, quantity: Number(quantities[r.key]) }));
    if (items.length === 0) { setError("Enter the quantity being returned"); return; }
    setSubmitting(true);
    setError("");
    try {
      await api.post("/pharmacy/returns", {
        dispensation_id: dispensation.dispensation_id,
        items,
        reason,
        refund_amount: Number(refund || 0),
      });
      toast.success("Return recorded · stock restored");
      onOpenChange(false);
      onDone && onDone();
    } catch (e2) {
      setError(formatApiErrorDetail(e2.response?.data?.detail) || "Could not record the return");
    } finally {
      setSubmitting(false);
    }
  };

  if (!dispensation) return null;

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="sm:max-w-2xl" data-testid="return-dialog">
        <DialogHeader>
          <DialogTitle className="flex items-center gap-2" style={{ fontFamily: "Manrope" }}>
            <Undo2 className="w-5 h-5 text-amber-600" /> Medicine return
          </DialogTitle>
          <DialogDescription>
            {dispensation.patient_name} · dispensed {(dispensation.dispensed_at || "").slice(0, 10)}
          </DialogDescription>
        </DialogHeader>

        <form onSubmit={submit} className="space-y-4">
          <div className="border border-slate-200 rounded-lg overflow-hidden">
            <div className="grid grid-cols-[1.6fr_1fr_0.8fr_0.9fr] gap-2 px-3 py-2 bg-slate-50 text-xs font-semibold text-slate-500 uppercase tracking-wider">
              <div>Medicine</div>
              <div>Batch</div>
              <div>Given</div>
              <div>Return</div>
            </div>
            {rows.map((r, i) => (
              <div key={r.key} className="grid grid-cols-[1.6fr_1fr_0.8fr_0.9fr] gap-2 px-3 py-2.5 border-t border-slate-100 items-center"
                data-testid={`return-row-${i}`}>
                <div className="text-sm font-medium text-slate-900 truncate">{r.name}</div>
                <div className="text-xs text-slate-500">
                  {r.batch_number}
                  <span className="block text-slate-400">exp {r.expiry_date}</span>
                </div>
                <div className="text-sm text-slate-600">{r.dispensed}</div>
                <Input type="number" min="0" max={r.dispensed} step="1"
                  value={quantities[r.key] ?? ""}
                  onChange={(e) => setQuantities((q) => ({ ...q, [r.key]: e.target.value }))}
                  className="h-9" data-testid={`return-qty-${i}`} />
              </div>
            ))}
            {rows.length === 0 && (
              <div className="px-3 py-6 text-center text-sm text-slate-400 italic">Nothing was dispensed from this record</div>
            )}
          </div>

          <div className="grid sm:grid-cols-2 gap-3">
            <div>
              <Label className="text-xs">Reason</Label>
              <Input value={reason} onChange={(e) => setReason(e.target.value)}
                placeholder="e.g. patient reaction, wrong strength" className="mt-1.5 h-10" data-testid="return-reason-input" />
            </div>
            <div>
              <Label className="text-xs">Refund amount (optional)</Label>
              <Input type="number" min="0" step="1" value={refund} onChange={(e) => setRefund(e.target.value)}
                className="mt-1.5 h-10" data-testid="return-refund-input" />
            </div>
          </div>

          {error && (
            <div className="p-3 rounded-lg bg-red-50 border border-red-200 text-red-700 text-sm" data-testid="return-error">
              {error}
            </div>
          )}

          <DialogFooter>
            <Button type="button" variant="outline" onClick={() => onOpenChange(false)}>Cancel</Button>
            <Button type="submit" disabled={submitting || rows.length === 0}
              className="bg-amber-600 hover:bg-amber-700" data-testid="return-submit-btn">
              {submitting ? <Loader2 className="w-4 h-4 animate-spin" /> : "Record return"}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
