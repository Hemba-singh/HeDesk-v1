import React, { useCallback, useEffect, useState } from "react";
import { api, formatApiErrorDetail, formatINR } from "../../lib/api";
import { Card, CardContent } from "../ui/card";
import { Button } from "../ui/button";
import { Input } from "../ui/input";
import { Badge } from "../ui/badge";
import {
  Search, Plus, Loader2, PackagePlus, Pencil, ChevronDown, ChevronRight, AlertTriangle, Pill, FileSpreadsheet,
} from "lucide-react";
import { toast } from "sonner";
import MedicineFormDialog from "./MedicineFormDialog";
import ReceiveStockDialog from "./ReceiveStockDialog";
import BulkImportDialog from "./BulkImportDialog";

/** Catalogue + live batch stock. */
export default function InventoryTab({ branchId, refreshKey, onStockChanged }) {
  const [items, setItems] = useState([]);
  const [search, setSearch] = useState("");
  const [lowOnly, setLowOnly] = useState(false);
  const [loading, setLoading] = useState(true);
  const [expanded, setExpanded] = useState(null);
  const [batches, setBatches] = useState({});
  const [editing, setEditing] = useState(null);
  const [showForm, setShowForm] = useState(false);
  const [showReceive, setShowReceive] = useState(false);
  const [showImport, setShowImport] = useState(false);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const { data } = await api.get("/pharmacy/medicines", {
        params: { q: search || undefined, low_stock: lowOnly, limit: 200, branch_id: branchId || undefined },
      });
      setItems(data?.items || []);
    } catch (e) {
      const detail = e.response?.data?.detail;
      toast.error(detail ? formatApiErrorDetail(detail) : "Could not load medicines");
    } finally {
      setLoading(false);
    }
  }, [search, lowOnly, branchId]);

  useEffect(() => {
    const t = setTimeout(load, search ? 250 : 0);
    return () => clearTimeout(t);
  }, [load, refreshKey]); // eslint-disable-line react-hooks/exhaustive-deps

  const loadBatches = async (medicineId) => {
    // Clear any previous error marker so the spinner shows while retrying.
    setBatches((b) => {
      const next = { ...b };
      delete next[medicineId];
      return next;
    });
    try {
      const { data } = await api.get(`/pharmacy/medicines/${medicineId}/batches`);
      setBatches((b) => ({ ...b, [medicineId]: data?.items || [] }));
    } catch (e) {
      // Error marker (not undefined) so the row stops spinning and can retry.
      setBatches((b) => ({ ...b, [medicineId]: { error: true } }));
      const detail = e.response?.data?.detail;
      toast.error(detail ? formatApiErrorDetail(detail) : "Could not load batches");
    }
  };

  const toggleBatches = async (medicineId) => {
    if (expanded === medicineId) { setExpanded(null); return; }
    setExpanded(medicineId);
    if (!batches[medicineId] || batches[medicineId].error) {
      loadBatches(medicineId);
    }
  };

  const afterChange = () => {
    setBatches({});
    load();
    onStockChanged && onStockChanged();
  };

  return (
    <div className="space-y-5" data-testid="inventory-tab">
      <div className="flex flex-col lg:flex-row gap-3 lg:items-center justify-between">
        <div className="relative flex-1 max-w-md">
          <Search className="w-4 h-4 absolute left-3 top-1/2 -translate-y-1/2 text-slate-400" />
          <Input
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder="Search medicines…"
            className="pl-9 h-11"
            data-testid="inventory-search"
          />
        </div>
        <div className="flex items-center gap-2 flex-wrap">
          <Button
            variant={lowOnly ? "default" : "outline"}
            onClick={() => setLowOnly((v) => !v)}
            className={lowOnly ? "bg-amber-600 hover:bg-amber-700 h-11" : "h-11"}
            data-testid="inventory-low-filter"
          >
            <AlertTriangle className="w-4 h-4 mr-2" /> Low stock
          </Button>
          <Button variant="outline" className="h-11" onClick={() => setShowImport(true)} data-testid="bulk-import-btn">
            <FileSpreadsheet className="w-4 h-4 mr-2" /> Bulk import
          </Button>
          <Button variant="outline" className="h-11" onClick={() => setShowReceive(true)} data-testid="receive-stock-btn">
            <PackagePlus className="w-4 h-4 mr-2" /> Receive stock
          </Button>
          <Button className="bg-blue-600 hover:bg-blue-700 h-11" onClick={() => { setEditing(null); setShowForm(true); }}
            data-testid="add-medicine-btn">
            <Plus className="w-4 h-4 mr-2" /> Add medicine
          </Button>
        </div>
      </div>

      <Card className="border-slate-200">
        <CardContent className="p-0">
          {loading ? (
            <div className="py-16 flex justify-center"><Loader2 className="w-7 h-7 animate-spin text-blue-600" /></div>
          ) : items.length === 0 ? (
            <div className="py-16 text-center" data-testid="inventory-empty">
              <Pill className="w-10 h-10 text-slate-300 mx-auto mb-3" />
              <p className="text-sm text-slate-500">No medicines yet — add your first one to start tracking stock</p>
            </div>
          ) : (
            <div className="divide-y divide-slate-100">
              <div className="hidden lg:grid grid-cols-[2fr_1fr_0.8fr_0.9fr_1fr_90px] gap-3 px-4 py-2.5 bg-slate-50 text-xs font-semibold text-slate-500 uppercase tracking-wider">
                <div>Medicine</div>
                <div>Form</div>
                <div>Stock</div>
                <div>MRP</div>
                <div>Nearest expiry</div>
                <div />
              </div>
              {items.map((m) => (
                <div key={m.medicine_id} data-testid={`medicine-row-${m.medicine_id}`}>
                  <div className="grid grid-cols-1 lg:grid-cols-[2fr_1fr_0.8fr_0.9fr_1fr_90px] gap-2 lg:gap-3 px-4 py-3 items-center hover:bg-slate-50/60 transition-colors">
                    <button type="button" className="flex items-center gap-2 text-left min-w-0"
                      onClick={() => toggleBatches(m.medicine_id)} data-testid={`medicine-expand-${m.medicine_id}`}>
                      {expanded === m.medicine_id
                        ? <ChevronDown className="w-4 h-4 text-slate-400 flex-shrink-0" />
                        : <ChevronRight className="w-4 h-4 text-slate-400 flex-shrink-0" />}
                      <span className="min-w-0">
                        <span className="block text-sm font-medium text-slate-900 truncate">
                          {m.name} {m.strength ? <span className="text-slate-400">· {m.strength}</span> : null}
                        </span>
                        {m.generic_name && <span className="block text-xs text-slate-400 truncate">{m.generic_name}</span>}
                      </span>
                    </button>
                    <div className="text-sm text-slate-500 capitalize">{m.form}</div>
                    <div>
                      <Badge variant="outline" className={
                        m.stock <= 0
                          ? "bg-rose-50 border-rose-200 text-rose-700"
                          : m.is_low_stock
                          ? "bg-amber-50 border-amber-200 text-amber-700"
                          : "bg-emerald-50 border-emerald-200 text-emerald-700"
                      } data-testid={`medicine-stock-${m.medicine_id}`}>
                        {m.stock} {m.unit || ""}
                      </Badge>
                    </div>
                    <div className="text-sm text-slate-700">{m.current_mrp ? formatINR(m.current_mrp) : "—"}</div>
                    <div className="text-sm text-slate-500">{m.nearest_expiry || "—"}</div>
                    <div className="flex justify-end">
                      <Button size="sm" variant="ghost" className="h-8 w-8 p-0"
                        onClick={() => { setEditing(m); setShowForm(true); }}
                        data-testid={`medicine-edit-${m.medicine_id}`}>
                        <Pencil className="w-3.5 h-3.5 text-slate-400" />
                      </Button>
                    </div>
                  </div>

                  {expanded === m.medicine_id && (
                    <div className="px-4 pb-4 bg-slate-50/60" data-testid={`medicine-batches-${m.medicine_id}`}>
                      {!batches[m.medicine_id] ? (
                        <div className="py-4 flex justify-center"><Loader2 className="w-4 h-4 animate-spin text-slate-400" /></div>
                      ) : batches[m.medicine_id].error ? (
                        <div className="py-3 flex items-center gap-3 text-sm text-slate-500" data-testid={`medicine-batches-error-${m.medicine_id}`}>
                          <span>Could not load batches</span>
                          <Button size="sm" variant="outline" className="h-7 text-xs"
                            onClick={() => loadBatches(m.medicine_id)}>Retry</Button>
                        </div>
                      ) : batches[m.medicine_id].length === 0 ? (
                        <div className="py-3 text-sm text-slate-400 italic">No batches received yet</div>
                      ) : (
                        <div className="rounded-lg border border-slate-200 bg-white overflow-hidden">
                          <div className="grid grid-cols-[1fr_1fr_0.8fr_0.8fr_0.8fr] gap-2 px-3 py-2 text-xs font-semibold text-slate-500 uppercase tracking-wider bg-slate-50">
                            <div>Batch</div><div>Expiry</div><div>Available</div><div>Cost</div><div>MRP</div>
                          </div>
                          {batches[m.medicine_id].map((b) => (
                            <div key={b.batch_id} className="grid grid-cols-[1fr_1fr_0.8fr_0.8fr_0.8fr] gap-2 px-3 py-2 border-t border-slate-100 text-sm items-center">
                              <div className="text-slate-700">{b.batch_number}</div>
                              <div className={b.is_expired ? "text-rose-600 font-medium" : "text-slate-600"}>
                                {b.expiry_date}{b.is_expired ? " · expired" : ""}
                              </div>
                              <div className="text-slate-700">{b.qty_available}</div>
                              <div className="text-slate-500">{formatINR(b.cost_price)}</div>
                              <div className="text-slate-700">{formatINR(b.mrp)}</div>
                            </div>
                          ))}
                        </div>
                      )}
                    </div>
                  )}
                </div>
              ))}
            </div>
          )}
        </CardContent>
      </Card>

      <MedicineFormDialog
        open={showForm}
        onOpenChange={(v) => { setShowForm(v); if (!v) setEditing(null); }}
        medicine={editing}
        onSaved={afterChange}
      />
      <ReceiveStockDialog branchId={branchId} open={showReceive} onOpenChange={setShowReceive} onSaved={afterChange} />
      <BulkImportDialog branchId={branchId} open={showImport} onOpenChange={setShowImport} onSaved={afterChange} />
    </div>
  );
}
