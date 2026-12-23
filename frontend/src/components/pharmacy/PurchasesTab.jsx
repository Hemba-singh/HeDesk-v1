import React, { useCallback, useEffect, useState } from "react";
import { api, formatApiErrorDetail, formatINR } from "../../lib/api";
import { Card, CardContent } from "../ui/card";
import { Badge } from "../ui/badge";
import { Loader2, Truck, Undo2, ScrollText } from "lucide-react";
import { toast } from "sonner";

/** Purchase history, returns and the immutable stock ledger. */
export default function PurchasesTab({ branchId, refreshKey }) {
  const [purchases, setPurchases] = useState([]);
  const [returns, setReturns] = useState([]);
  const [ledger, setLedger] = useState([]);
  const [loading, setLoading] = useState(true);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const [p, r, t] = await Promise.allSettled([
        api.get("/pharmacy/purchases", { params: { limit: 20, branch_id: branchId || undefined } }),
        api.get("/pharmacy/returns", { params: { limit: 20 } }),
        api.get("/pharmacy/transactions", { params: { limit: 40 } }),
      ]);
      const sections = [
        [p, setPurchases, "Could not load purchases"],
        [r, setReturns, "Could not load returns"],
        [t, setLedger, "Could not load stock ledger"],
      ];
      sections.forEach(([result, setItems, fallback]) => {
        if (result.status === "fulfilled") {
          setItems(result.value.data?.items || []);
        } else {
          const detail = result.reason?.response?.data?.detail;
          toast.error(detail ? formatApiErrorDetail(detail) : fallback);
        }
      });
    } finally {
      setLoading(false);
    }
  }, [branchId]);

  useEffect(() => { load(); }, [load, refreshKey]);

  if (loading) {
    return <div className="py-16 flex justify-center"><Loader2 className="w-7 h-7 animate-spin text-blue-600" /></div>;
  }

  const LEDGER_STYLE = {
    purchase_in: "bg-emerald-50 border-emerald-200 text-emerald-700",
    dispense_out: "bg-blue-50 border-blue-200 text-blue-700",
    return_in: "bg-amber-50 border-amber-200 text-amber-700",
    adjustment: "bg-slate-100 border-slate-200 text-slate-600",
  };

  return (
    <div className="space-y-6" data-testid="purchases-tab">
      <Card className="border-slate-200">
        <CardContent className="p-5">
          <h3 className="font-semibold text-slate-900 flex items-center gap-2 mb-4">
            <Truck className="w-4 h-4 text-emerald-600" /> Stock received ({purchases.length})
          </h3>
          {purchases.length === 0 ? (
            <div className="text-center py-8 text-sm text-slate-400 italic" data-testid="purchases-empty">
              No purchases recorded yet
            </div>
          ) : (
            <div className="space-y-2">
              {purchases.map((p) => (
                <div key={p.purchase_id} className="p-3 rounded-lg border border-slate-200" data-testid={`purchase-row-${p.purchase_id}`}>
                  <div className="flex items-center justify-between gap-3 flex-wrap">
                    <div className="min-w-0">
                      <div className="text-sm font-medium text-slate-900">
                        {p.supplier_name || "Unknown supplier"}
                        {p.invoice_number ? <span className="text-slate-400"> · {p.invoice_number}</span> : null}
                      </div>
                      <div className="text-xs text-slate-400">{p.purchase_date} · {(p.items || []).length} batch(es)</div>
                    </div>
                    <div className="text-sm font-semibold text-slate-900">{formatINR(p.total_amount)}</div>
                  </div>
                  <div className="flex flex-wrap gap-1.5 mt-2">
                    {(p.items || []).map((i, idx) => (
                      <Badge key={idx} variant="outline" className="bg-slate-50 border-slate-200 text-slate-600 text-[11px]">
                        {i.medicine_name} ×{i.quantity} · exp {i.expiry_date}
                      </Badge>
                    ))}
                  </div>
                </div>
              ))}
            </div>
          )}
        </CardContent>
      </Card>

      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        <Card className="border-slate-200">
          <CardContent className="p-5">
            <h3 className="font-semibold text-slate-900 flex items-center gap-2 mb-4">
              <Undo2 className="w-4 h-4 text-amber-600" /> Returns ({returns.length})
            </h3>
            {returns.length === 0 ? (
              <div className="text-center py-6 text-sm text-slate-400 italic">No returns</div>
            ) : (
              <div className="space-y-2">
                {returns.map((r) => (
                  <div key={r.return_id} className="p-2.5 rounded-lg bg-amber-50/50" data-testid={`return-row-${r.return_id}`}>
                    <div className="flex items-center justify-between gap-2 flex-wrap">
                      <div className="text-sm font-medium text-slate-800">{r.patient_name || "Walk-in"}</div>
                      <div className="text-xs text-slate-500">{formatINR(r.refund_amount)} refunded</div>
                    </div>
                    <div className="text-xs text-slate-400 mt-0.5">
                      {(r.items || []).map((i) => `${i.medicine_name} ×${i.quantity}`).join(", ")}
                      {r.reason ? ` · ${r.reason}` : ""}
                    </div>
                  </div>
                ))}
              </div>
            )}
          </CardContent>
        </Card>

        <Card className="border-slate-200">
          <CardContent className="p-5">
            <h3 className="font-semibold text-slate-900 flex items-center gap-2 mb-4">
              <ScrollText className="w-4 h-4 text-slate-500" /> Stock ledger
            </h3>
            {ledger.length === 0 ? (
              <div className="text-center py-6 text-sm text-slate-400 italic">No movements yet</div>
            ) : (
              <div className="space-y-1.5 max-h-96 overflow-auto" data-testid="stock-ledger">
                {ledger.map((t) => (
                  <div key={t.txn_id} className="flex items-center justify-between gap-2 p-2 rounded-md hover:bg-slate-50">
                    <div className="min-w-0">
                      <Badge variant="outline" className={`${LEDGER_STYLE[t.type] || LEDGER_STYLE.adjustment} text-[10px]`}>
                        {(t.type || "").replace("_", " ")}
                      </Badge>
                      <span className="block text-xs text-slate-400 mt-0.5">
                        {(t.created_at || "").slice(0, 16).replace("T", " ")} · {t.created_by_name || ""}
                      </span>
                    </div>
                    <div className={`text-sm font-semibold flex-shrink-0 ${t.qty_delta >= 0 ? "text-emerald-600" : "text-rose-600"}`}>
                      {t.qty_delta > 0 ? "+" : ""}{t.qty_delta}
                    </div>
                  </div>
                ))}
              </div>
            )}
          </CardContent>
        </Card>
      </div>
    </div>
  );
}
