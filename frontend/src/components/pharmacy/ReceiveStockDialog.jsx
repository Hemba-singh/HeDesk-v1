import React, { useEffect, useState } from "react";
import { api, formatApiErrorDetail, formatINR } from "../../lib/api";
import {
  Dialog, DialogContent, DialogHeader, DialogTitle, DialogDescription, DialogFooter,
} from "../ui/dialog";
import { Button } from "../ui/button";
import { Input } from "../ui/input";
import { Label } from "../ui/label";
import {
  Select, SelectContent, SelectItem, SelectTrigger, SelectValue,
} from "../ui/select";
import { Loader2, PackagePlus, Plus, Trash2 } from "lucide-react";
import { toast } from "sonner";
import MedicineAutocomplete from "./MedicineAutocomplete";

const blankLine = () => ({
  medicine_id: "", name: "", batch_number: "", expiry_date: "", quantity: "", cost_price: "", mrp: "",
});

/** Stock receiving — each line creates (or tops up) a batch with its own expiry and price. */
export default function ReceiveStockDialog({ branchId, open, onOpenChange, onSaved }) {
  const [supplierId, setSupplierId] = useState("");
  const [suppliers, setSuppliers] = useState([]);
  const [newSupplier, setNewSupplier] = useState("");
  const [invoiceNumber, setInvoiceNumber] = useState("");
  const [lines, setLines] = useState([blankLine()]);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    if (!open) return;
    setLines([blankLine()]);
    setInvoiceNumber("");
    setNewSupplier("");
    setError("");
    (async () => {
      try {
        const { data } = await api.get("/pharmacy/suppliers");
        setSuppliers(data.items || []);
      } catch (e) {
        setSuppliers([]);
      }
    })();
  }, [open]);

  const setLine = (i, key, val) =>
    setLines((prev) => prev.map((l, idx) => (idx === i ? { ...l, [key]: val } : l)));

  const addSupplier = async () => {
    if (!newSupplier.trim()) return;
    try {
      const { data } = await api.post("/pharmacy/suppliers", { name: newSupplier.trim() });
      setSuppliers((s) => [...s, data]);
      setSupplierId(data.supplier_id);
      setNewSupplier("");
      toast.success("Supplier added");
    } catch (e) {
      toast.error(formatApiErrorDetail(e.response?.data?.detail) || "Could not add supplier");
    }
  };

  const total = lines.reduce((s, l) => s + Number(l.quantity || 0) * Number(l.cost_price || 0), 0);

  const submit = async (e) => {
    e.preventDefault();
    const items = lines
      .filter((l) => l.medicine_id && Number(l.quantity) > 0)
      .map((l) => ({
        medicine_id: l.medicine_id,
        batch_number: l.batch_number || "NA",
        expiry_date: l.expiry_date,
        quantity: Number(l.quantity),
        cost_price: Number(l.cost_price || 0),
        mrp: Number(l.mrp || 0),
      }));
    if (items.length === 0) { setError("Pick a medicine from the catalogue and enter a quantity"); return; }
    if (items.some((i) => !i.expiry_date)) { setError("Every batch needs an expiry date"); return; }
    if (items.some((i) => !(i.mrp > 0))) { setError("Every batch needs a selling price (MRP)"); return; }

    setSubmitting(true);
    setError("");
    try {
      const { data } = await api.post("/pharmacy/purchases", {
        branch_id: branchId || null,
        supplier_id: supplierId || null,
        invoice_number: invoiceNumber,
        items,
      });
      toast.success(`Stock received · ${items.length} batch${items.length === 1 ? "" : "es"}`);
      onOpenChange(false);
      onSaved && onSaved(data);
    } catch (e2) {
      setError(formatApiErrorDetail(e2.response?.data?.detail) || "Could not receive stock");
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="sm:max-w-4xl max-h-[90vh] overflow-y-auto" data-testid="receive-stock-dialog">
        <DialogHeader>
          <DialogTitle className="flex items-center gap-2" style={{ fontFamily: "Manrope" }}>
            <PackagePlus className="w-5 h-5 text-emerald-600" /> Receive stock
          </DialogTitle>
          <DialogDescription>Record a purchase — batches and expiry dates are created from these lines.</DialogDescription>
        </DialogHeader>

        <form onSubmit={submit} className="space-y-4">
          <div className="grid sm:grid-cols-3 gap-3">
            <div>
              <Label className="text-xs">Supplier</Label>
              <Select value={supplierId} onValueChange={setSupplierId}>
                <SelectTrigger className="mt-1.5 h-10" data-testid="receive-supplier-select">
                  <SelectValue placeholder="Optional" />
                </SelectTrigger>
                <SelectContent>
                  {suppliers.map((s) => (
                    <SelectItem key={s.supplier_id} value={s.supplier_id}>{s.name}</SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </div>
            <div>
              <Label className="text-xs">New supplier</Label>
              <div className="flex gap-2 mt-1.5">
                <Input value={newSupplier} onChange={(e) => setNewSupplier(e.target.value)}
                  placeholder="Name" className="h-10" data-testid="receive-new-supplier-input" />
                <Button type="button" variant="outline" onClick={addSupplier} className="h-10" data-testid="receive-add-supplier-btn">
                  <Plus className="w-4 h-4" />
                </Button>
              </div>
            </div>
            <div>
              <Label className="text-xs">Purchase bill no.</Label>
              <Input value={invoiceNumber} onChange={(e) => setInvoiceNumber(e.target.value)}
                className="mt-1.5 h-10" data-testid="receive-invoice-input" />
            </div>
          </div>

          <div className="border border-slate-200 rounded-lg overflow-hidden">
            <div className="grid grid-cols-[1.6fr_0.9fr_1fr_0.7fr_0.8fr_0.8fr_36px] gap-2 px-3 py-2 bg-slate-50 text-xs font-semibold text-slate-500 uppercase tracking-wider">
              <div>Medicine</div>
              <div>Batch</div>
              <div>Expiry</div>
              <div>Qty</div>
              <div>Cost</div>
              <div>MRP</div>
              <div />
            </div>
            {lines.map((l, i) => (
              <div key={i}
                className="grid grid-cols-[1.6fr_0.9fr_1fr_0.7fr_0.8fr_0.8fr_36px] gap-2 px-3 py-2 border-t border-slate-100 items-center"
                data-testid={`receive-row-${i}`}>
                <MedicineAutocomplete
                  index={`recv-${i}`}
                  value={l.name}
                  onChange={(val) => setLines((prev) => prev.map((row, idx) => (
                    idx === i ? { ...row, name: val, medicine_id: "" } : row
                  )))}
                  onPick={(med) => setLines((prev) => prev.map((row, idx) => (
                    idx === i
                      ? { ...row, name: med.name, medicine_id: med.medicine_id, mrp: row.mrp || med.current_mrp || med.default_mrp || "" }
                      : row
                  )))}
                />
                <Input value={l.batch_number} onChange={(e) => setLine(i, "batch_number", e.target.value)}
                  placeholder="B1234" className="h-9" data-testid={`receive-batch-${i}`} />
                <Input type="date" value={l.expiry_date} onChange={(e) => setLine(i, "expiry_date", e.target.value)}
                  className="h-9" data-testid={`receive-expiry-${i}`} />
                <Input type="number" min="1" value={l.quantity} onChange={(e) => setLine(i, "quantity", e.target.value)}
                  className="h-9" data-testid={`receive-qty-${i}`} />
                <Input type="number" min="0" step="0.5" value={l.cost_price}
                  onChange={(e) => setLine(i, "cost_price", e.target.value)} className="h-9" data-testid={`receive-cost-${i}`} />
                <Input type="number" min="0" step="0.5" value={l.mrp}
                  onChange={(e) => setLine(i, "mrp", e.target.value)} className="h-9" data-testid={`receive-mrp-${i}`} />
                <Button type="button" variant="ghost" size="icon" className="h-9 w-9"
                  disabled={lines.length === 1}
                  onClick={() => setLines((prev) => prev.filter((_, idx) => idx !== i))}
                  data-testid={`receive-remove-${i}`}>
                  <Trash2 className="w-4 h-4 text-slate-400 hover:text-red-600" />
                </Button>
              </div>
            ))}
          </div>

          <div className="flex items-center justify-between gap-3 flex-wrap">
            <Button type="button" variant="ghost" size="sm" onClick={() => setLines((p) => [...p, blankLine()])}
              data-testid="receive-add-line-btn">
              <Plus className="w-3.5 h-3.5 mr-1" /> Add line
            </Button>
            <div className="text-sm text-slate-600">
              Purchase cost: <span className="font-semibold text-slate-900" data-testid="receive-total">{formatINR(total)}</span>
            </div>
          </div>

          {error && (
            <div className="p-3 rounded-lg bg-red-50 border border-red-200 text-red-700 text-sm" data-testid="receive-error">
              {error}
            </div>
          )}

          <DialogFooter>
            <Button type="button" variant="outline" onClick={() => onOpenChange(false)}>Cancel</Button>
            <Button type="submit" disabled={submitting} className="bg-emerald-600 hover:bg-emerald-700" data-testid="receive-submit-btn">
              {submitting ? <Loader2 className="w-4 h-4 animate-spin" /> : "Receive stock"}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
