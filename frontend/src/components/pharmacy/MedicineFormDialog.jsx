import React, { useEffect, useState } from "react";
import { api, formatApiErrorDetail } from "../../lib/api";
import {
  Dialog, DialogContent, DialogHeader, DialogTitle, DialogDescription, DialogFooter,
} from "../ui/dialog";
import { Button } from "../ui/button";
import { Input } from "../ui/input";
import { Label } from "../ui/label";
import {
  Select, SelectContent, SelectItem, SelectTrigger, SelectValue,
} from "../ui/select";
import { Loader2, Pill } from "lucide-react";
import { toast } from "sonner";

const FORMS = ["tablet", "capsule", "syrup", "injection", "ointment", "drops", "sachet", "other"];
const UNITS = ["strip", "tablet", "bottle", "vial", "tube", "sachet", "unit"];

const blank = {
  name: "", generic_name: "", form: "tablet", strength: "", unit: "strip",
  manufacturer: "", hsn_code: "", gst_pct: "12", reorder_level: "10", default_mrp: "",
  pack_size: "1", loose_unit: "tablet", schedule: "",
};

/** Add or edit a catalogue medicine. */
export default function MedicineFormDialog({ open, onOpenChange, medicine, onSaved }) {
  const isEdit = !!medicine;
  const [form, setForm] = useState(blank);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    if (!open) return;
    setError("");
    setForm(medicine ? {
      name: medicine.name || "",
      generic_name: medicine.generic_name || "",
      form: medicine.form || "tablet",
      strength: medicine.strength || "",
      unit: medicine.unit || "strip",
      manufacturer: medicine.manufacturer || "",
      hsn_code: medicine.hsn_code || "",
      gst_pct: String(medicine.gst_pct ?? 12),
      reorder_level: String(medicine.reorder_level ?? 10),
      default_mrp: medicine.default_mrp != null ? String(medicine.default_mrp) : "",
      pack_size: String(medicine.pack_size ?? 1),
      loose_unit: medicine.loose_unit || "tablet",
      schedule: medicine.schedule || "",
    } : blank);
  }, [open, medicine]);

  const set = (k, v) => setForm((f) => ({ ...f, [k]: v }));

  const submit = async (e) => {
    e.preventDefault();
    if (!form.name.trim()) { setError("Medicine name is required"); return; }
    setSubmitting(true);
    setError("");
    const body = {
      ...form,
      gst_pct: Number(form.gst_pct || 0),
      reorder_level: Number(form.reorder_level || 0),
      default_mrp: form.default_mrp === "" ? null : Number(form.default_mrp),
      pack_size: Math.max(Number(form.pack_size || 1), 1),
      rx_required: ["H", "H1", "X"].includes(form.schedule),
    };
    try {
      const { data } = isEdit
        ? await api.put(`/pharmacy/medicines/${medicine.medicine_id}`, body)
        : await api.post("/pharmacy/medicines", body);
      toast.success(isEdit ? "Medicine updated" : `${data.name} added to the catalogue`);
      onOpenChange(false);
      onSaved && onSaved(data);
    } catch (e2) {
      setError(formatApiErrorDetail(e2.response?.data?.detail) || "Save failed");
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="sm:max-w-2xl max-h-[90vh] overflow-y-auto" data-testid="medicine-form-dialog">
        <DialogHeader>
          <DialogTitle className="flex items-center gap-2" style={{ fontFamily: "Manrope" }}>
            <Pill className="w-5 h-5 text-blue-600" /> {isEdit ? "Edit medicine" : "Add medicine"}
          </DialogTitle>
          <DialogDescription>Stock is added separately under “Receive stock”.</DialogDescription>
        </DialogHeader>

        <form onSubmit={submit} className="space-y-4">
          <div className="grid sm:grid-cols-2 gap-3">
            <div>
              <Label className="text-xs">Brand name *</Label>
              <Input value={form.name} onChange={(e) => set("name", e.target.value)}
                placeholder="e.g. Dolo 650" className="mt-1.5 h-10" data-testid="medicine-name-input" />
            </div>
            <div>
              <Label className="text-xs">Generic / salt</Label>
              <Input value={form.generic_name} onChange={(e) => set("generic_name", e.target.value)}
                placeholder="e.g. Paracetamol" className="mt-1.5 h-10" data-testid="medicine-generic-input" />
            </div>
            <div>
              <Label className="text-xs">Form</Label>
              <Select value={form.form} onValueChange={(v) => set("form", v)}>
                <SelectTrigger className="mt-1.5 h-10" data-testid="medicine-form-select"><SelectValue /></SelectTrigger>
                <SelectContent>
                  {FORMS.map((f) => <SelectItem key={f} value={f} className="capitalize">{f}</SelectItem>)}
                </SelectContent>
              </Select>
            </div>
            <div>
              <Label className="text-xs">Strength</Label>
              <Input value={form.strength} onChange={(e) => set("strength", e.target.value)}
                placeholder="e.g. 650 mg" className="mt-1.5 h-10" data-testid="medicine-strength-input" />
            </div>
            <div>
              <Label className="text-xs">Sold as</Label>
              <Select value={form.unit} onValueChange={(v) => set("unit", v)}>
                <SelectTrigger className="mt-1.5 h-10" data-testid="medicine-unit-select"><SelectValue /></SelectTrigger>
                <SelectContent>
                  {UNITS.map((u) => <SelectItem key={u} value={u} className="capitalize">{u}</SelectItem>)}
                </SelectContent>
              </Select>
            </div>
            <div>
              <Label className="text-xs">Manufacturer</Label>
              <Input value={form.manufacturer} onChange={(e) => set("manufacturer", e.target.value)}
                className="mt-1.5 h-10" data-testid="medicine-manufacturer-input" />
            </div>
            <div>
              <Label className="text-xs">GST %</Label>
              <Input type="number" min="0" max="28" value={form.gst_pct}
                onChange={(e) => set("gst_pct", e.target.value)} className="mt-1.5 h-10" data-testid="medicine-gst-input" />
            </div>
            <div>
              <Label className="text-xs">Reorder level</Label>
              <Input type="number" min="0" value={form.reorder_level}
                onChange={(e) => set("reorder_level", e.target.value)} className="mt-1.5 h-10"
                data-testid="medicine-reorder-input" />
            </div>
            <div>
              <Label className="text-xs">Default MRP (optional)</Label>
              <Input type="number" min="0" step="0.5" value={form.default_mrp}
                onChange={(e) => set("default_mrp", e.target.value)} className="mt-1.5 h-10"
                placeholder="used until a batch sets its own price" data-testid="medicine-mrp-input" />
            </div>
            <div>
              <Label className="text-xs">Loose units per pack</Label>
              <Input type="number" min="1" step="1" value={form.pack_size}
                onChange={(e) => set("pack_size", e.target.value)} className="mt-1.5 h-10"
                placeholder="e.g. 10 for a strip of 10" data-testid="medicine-pack-size-input" />
            </div>
            <div>
              <Label className="text-xs">Loose unit</Label>
              <Select value={form.loose_unit} onValueChange={(v) => set("loose_unit", v)}>
                <SelectTrigger className="mt-1.5 h-10" data-testid="medicine-loose-unit-select"><SelectValue /></SelectTrigger>
                <SelectContent>
                  {["tablet", "capsule", "ml", "sachet", "unit"].map((u) => (
                    <SelectItem key={u} value={u} className="capitalize">{u}</SelectItem>))}
                </SelectContent>
              </Select>
            </div>
            <div>
              <Label className="text-xs">Schedule</Label>
              <Select value={form.schedule || "none"} onValueChange={(v) => set("schedule", v === "none" ? "" : v)}>
                <SelectTrigger className="mt-1.5 h-10" data-testid="medicine-schedule-select"><SelectValue /></SelectTrigger>
                <SelectContent>
                  <SelectItem value="none">None (OTC allowed)</SelectItem>
                  <SelectItem value="H">Schedule H — prescription only</SelectItem>
                  <SelectItem value="H1">Schedule H1 — prescription only</SelectItem>
                  <SelectItem value="X">Schedule X — prescription only</SelectItem>
                </SelectContent>
              </Select>
            </div>
            <div>
              <Label className="text-xs">HSN code</Label>
              <Input value={form.hsn_code} onChange={(e) => set("hsn_code", e.target.value)}
                className="mt-1.5 h-10" data-testid="medicine-hsn-input" />
            </div>
          </div>

          {error && (
            <div className="p-3 rounded-lg bg-red-50 border border-red-200 text-red-700 text-sm" data-testid="medicine-form-error">
              {error}
            </div>
          )}

          <DialogFooter>
            <Button type="button" variant="outline" onClick={() => onOpenChange(false)}>Cancel</Button>
            <Button type="submit" disabled={submitting} className="bg-blue-600 hover:bg-blue-700" data-testid="medicine-save-btn">
              {submitting ? <Loader2 className="w-4 h-4 animate-spin" /> : (isEdit ? "Save changes" : "Add medicine")}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
