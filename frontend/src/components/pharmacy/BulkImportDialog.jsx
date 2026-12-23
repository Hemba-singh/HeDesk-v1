import React, { useEffect, useRef, useState } from "react";
import { api, formatApiErrorDetail, formatINR } from "../../lib/api";
import {
  Dialog, DialogContent, DialogHeader, DialogTitle, DialogDescription, DialogFooter,
} from "../ui/dialog";
import { Button } from "../ui/button";
import { Badge } from "../ui/badge";
import { Download, FileSpreadsheet, Loader2, Upload, AlertTriangle, CheckCircle2 } from "lucide-react";
import { toast } from "sonner";

/**
 * Bulk stock import — CSV / Excel, one row per batch, into the selected
 * branch. Preview first (nothing is written), then import valid rows
 * (partial) or all-or-nothing (atomic). The same file cannot be imported
 * twice into a branch unless "import again anyway" is ticked.
 */
export default function BulkImportDialog({ branchId, open, onOpenChange, onSaved }) {
  const [file, setFile] = useState(null);
  const [preview, setPreview] = useState(null);
  const [result, setResult] = useState(null);
  const [mode, setMode] = useState("partial");
  const [force, setForce] = useState(false);
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  const inputRef = useRef(null);

  useEffect(() => {
    if (!open) return;
    setFile(null); setPreview(null); setResult(null);
    setMode("partial"); setForce(false); setError(""); setBusy("");
  }, [open]);

  const downloadTemplate = async (format) => {
    try {
      const { data } = await api.get("/pharmacy/stock/import/template", {
        params: { format }, responseType: "blob",
      });
      const url = URL.createObjectURL(data);
      const a = document.createElement("a");
      a.href = url;
      a.download = `hedesk-pharmacy-stock-template.${format}`;
      a.click();
      URL.revokeObjectURL(url);
    } catch (e) {
      toast.error(formatApiErrorDetail(e.response?.data?.detail) || "Could not download template");
    }
  };

  const formData = () => {
    const fd = new FormData();
    fd.append("file", file);
    if (branchId) fd.append("branch_id", branchId);
    return fd;
  };

  const doPreview = async (picked) => {
    setBusy("preview"); setError(""); setPreview(null); setResult(null);
    try {
      const fd = new FormData();
      fd.append("file", picked);
      if (branchId) fd.append("branch_id", branchId);
      const { data } = await api.post("/pharmacy/stock/import/preview", fd);
      setPreview(data);
    } catch (e) {
      setError(formatApiErrorDetail(e.response?.data?.detail) || "Could not read this file");
    } finally { setBusy(""); }
  };

  const onPick = (e) => {
    const picked = e.target.files?.[0];
    if (!picked) return;
    setFile(picked);
    doPreview(picked);
  };

  const doImport = async () => {
    if (!file || !preview) return;
    setBusy("import"); setError("");
    try {
      const fd = formData();
      fd.append("mode", mode);
      fd.append("force", force ? "true" : "false");
      const { data } = await api.post("/pharmacy/stock/import", fd);
      setResult(data);
      if (data.ok) {
        toast.success(`Imported ${data.imported} batch row(s)${data.failed ? `, ${data.failed} failed` : ""}`);
        onSaved && onSaved();
      } else {
        setError(data.detail || "Nothing was imported");
      }
    } catch (e) {
      setError(formatApiErrorDetail(e.response?.data?.detail) || "Import failed");
    } finally { setBusy(""); }
  };

  const rows = result?.rows || preview?.rows || [];
  const summary = result?.summary || preview?.summary;

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-w-3xl max-h-[90vh] overflow-y-auto" data-testid="bulk-import-dialog">
        <DialogHeader>
          <DialogTitle className="flex items-center gap-2">
            <FileSpreadsheet className="w-5 h-5 text-blue-600" /> Bulk import stock
          </DialogTitle>
          <DialogDescription>
            One row per batch, imported into the selected branch. Download the template,
            fill it, upload, check the preview — nothing is saved until you import.
          </DialogDescription>
        </DialogHeader>

        <div className="space-y-4">
          <div className="flex flex-wrap gap-2">
            <Button type="button" variant="outline" onClick={() => downloadTemplate("xlsx")}
              data-testid="import-template-xlsx">
              <Download className="w-4 h-4 mr-2" /> Excel template
            </Button>
            <Button type="button" variant="outline" onClick={() => downloadTemplate("csv")}
              data-testid="import-template-csv">
              <Download className="w-4 h-4 mr-2" /> CSV template
            </Button>
            <Button type="button" className="bg-blue-600 hover:bg-blue-700"
              onClick={() => inputRef.current?.click()} disabled={busy === "preview"}
              data-testid="import-pick-file">
              {busy === "preview"
                ? <Loader2 className="w-4 h-4 mr-2 animate-spin" />
                : <Upload className="w-4 h-4 mr-2" />}
              {file ? file.name : "Upload CSV / Excel"}
            </Button>
            <input ref={inputRef} type="file" accept=".csv,.xlsx,.xlsm" className="hidden"
              onChange={onPick} data-testid="import-file-input" />
          </div>

          {error && (
            <div className="flex gap-2 rounded-lg bg-rose-50 border border-rose-200 text-rose-800 text-sm px-3 py-2"
              data-testid="import-error">
              <AlertTriangle className="w-4 h-4 mt-0.5 flex-shrink-0" /> {error}
            </div>
          )}

          {preview?.duplicate_file && !result && (
            <label className="flex items-start gap-2 rounded-lg bg-amber-50 border border-amber-200 text-amber-900 text-sm px-3 py-2">
              <input type="checkbox" checked={force} onChange={(e) => setForce(e.target.checked)}
                className="mt-0.5" data-testid="import-force" />
              <span>
                This exact file was already imported into this branch, so importing again
                would double stock. Tick only if this is genuinely a new delivery.
              </span>
            </label>
          )}

          {summary && (
            <div className="grid grid-cols-2 sm:grid-cols-4 gap-2 text-sm" data-testid="import-summary">
              {[
                ["Rows", summary.total_rows],
                ["Valid", summary.valid],
                ["Errors", summary.errors],
                ["New medicines", summary.new_medicines],
                ["New batches", summary.new_batches],
                ["Top-ups", summary.top_ups],
                ["Total packs", summary.total_pack_qty],
                ["Cost value", formatINR(summary.total_cost_value)],
              ].map(([label, value]) => (
                <div key={label} className="rounded-lg border border-slate-200 bg-slate-50 px-3 py-2">
                  <div className="text-[11px] uppercase tracking-wide text-slate-500">{label}</div>
                  <div className="font-semibold text-slate-900">{value}</div>
                </div>
              ))}
            </div>
          )}

          {rows.length > 0 && (
            <div className="rounded-lg border border-slate-200 overflow-hidden">
              <div className="max-h-64 overflow-y-auto divide-y divide-slate-100">
                {rows.map((r) => (
                  <div key={r.row} className="px-3 py-2 text-sm flex flex-wrap items-center gap-x-3 gap-y-1"
                    data-testid={`import-row-${r.row}`}>
                    <span className="text-slate-400 w-12">Row {r.row}</span>
                    <span className="font-medium text-slate-900">
                      {r.medicine_name}{r.strength ? ` · ${r.strength}` : ""}
                    </span>
                    <span className="text-slate-500">
                      {r.batch_number} · exp {r.expiry_date || "—"} · {r.pack_qty ?? "—"} pack(s)
                      {r.quantity_unit === "loose" ? ` (${r.quantity} loose)` : ""} · MRP {formatINR(r.mrp || 0)}
                    </span>
                    {r.result ? (
                      <Badge variant="outline" className={r.result === "failed"
                        ? "bg-rose-50 border-rose-200 text-rose-700"
                        : "bg-emerald-50 border-emerald-200 text-emerald-700"}>
                        {r.result.replace("_", " ")}
                      </Badge>
                    ) : r.errors?.length ? (
                      <Badge variant="outline" className="bg-rose-50 border-rose-200 text-rose-700">error</Badge>
                    ) : (
                      <Badge variant="outline" className="bg-slate-50 border-slate-200 text-slate-600">
                        {r.action === "create_medicine" ? "new medicine" : "matched"}
                        {r.batch_action === "top_up_existing_batch" ? " · top-up" : ""}
                      </Badge>
                    )}
                    {(r.errors || []).map((e) => (
                      <span key={e} className="w-full text-xs text-rose-700 pl-12">{e}</span>
                    ))}
                    {(r.warnings || []).map((w) => (
                      <span key={w} className="w-full text-xs text-amber-700 pl-12">{w}</span>
                    ))}
                  </div>
                ))}
              </div>
            </div>
          )}

          {preview && !result && (
            <div className="flex flex-wrap items-center gap-4 text-sm">
              <label className="flex items-center gap-2">
                <input type="radio" name="import-mode" checked={mode === "partial"}
                  onChange={() => setMode("partial")} data-testid="import-mode-partial" />
                Import valid rows, skip errors
              </label>
              <label className="flex items-center gap-2">
                <input type="radio" name="import-mode" checked={mode === "atomic"}
                  onChange={() => setMode("atomic")} data-testid="import-mode-atomic" />
                All or nothing
              </label>
            </div>
          )}

          {result?.ok && (
            <div className="flex gap-2 rounded-lg bg-emerald-50 border border-emerald-200 text-emerald-800 text-sm px-3 py-2"
              data-testid="import-result">
              <CheckCircle2 className="w-4 h-4 mt-0.5 flex-shrink-0" />
              Imported {result.imported} row(s){result.failed ? `, ${result.failed} failed` : ""} into this branch.
            </div>
          )}
        </div>

        <DialogFooter>
          <Button type="button" variant="outline" onClick={() => onOpenChange(false)}>Close</Button>
          {preview && !result?.ok && (
            <Button type="button" className="bg-blue-600 hover:bg-blue-700" onClick={doImport}
              disabled={busy === "import" || !summary?.valid || (preview.duplicate_file && !force)}
              data-testid="import-submit">
              {busy === "import" && <Loader2 className="w-4 h-4 mr-2 animate-spin" />}
              Import {summary?.valid || 0} valid row(s)
            </Button>
          )}
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
