import React, { useCallback, useEffect, useState } from "react";
import { api, formatApiErrorDetail, formatINR } from "../../lib/api";
import { Card, CardContent } from "../ui/card";
import { Button } from "../ui/button";
import { Badge } from "../ui/badge";
import {
  PackageCheck, Loader2, Undo2, FileText, Stethoscope, AlertTriangle, CheckCircle2,
} from "lucide-react";
import { toast } from "sonner";
import DispenseDialog from "./DispenseDialog";
import ReturnDialog from "./ReturnDialog";

const PAYMENT_BADGE = {
  paid: "bg-emerald-50 border-emerald-200 text-emerald-700",
  partial: "bg-amber-50 border-amber-200 text-amber-700",
  unpaid: "bg-rose-50 border-rose-200 text-rose-700",
  no_bill: "bg-slate-50 border-slate-200 text-slate-500",
};

/** Reception worklist: prescriptions waiting to be handed over + today's dispensing history. */
export default function DispensingTab({ branchId, onStockChanged }) {
  const [pending, setPending] = useState([]);
  const [history, setHistory] = useState([]);
  const [loading, setLoading] = useState(true);
  const [dispenseFor, setDispenseFor] = useState(null);
  const [returnFor, setReturnFor] = useState(null);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const [p, h] = await Promise.allSettled([
        api.get("/pharmacy/prescriptions/pending", { params: { days: 3, branch_id: branchId || undefined } }),
        api.get("/pharmacy/dispensations", { params: { limit: 20 } }),
      ]);
      if (p.status === "fulfilled") {
        setPending(p.value.data?.items || []);
      } else {
        const detail = p.reason?.response?.data?.detail;
        toast.error(detail ? formatApiErrorDetail(detail) : "Could not load prescriptions to dispense");
      }
      if (h.status === "fulfilled") {
        setHistory(h.value.data?.items || []);
      } else {
        const detail = h.reason?.response?.data?.detail;
        toast.error(detail ? formatApiErrorDetail(detail) : "Could not load recent dispensing");
      }
    } finally {
      setLoading(false);
    }
  }, [branchId]);

  useEffect(() => { load(); }, [load]);

  if (loading) {
    return (
      <div className="py-16 flex justify-center" data-testid="dispensing-loading">
        <Loader2 className="w-7 h-7 animate-spin text-blue-600" />
      </div>
    );
  }

  return (
    <div className="space-y-6" data-testid="dispensing-tab">
      <Card className="border-slate-200">
        <CardContent className="p-5">
          <h3 className="font-semibold text-slate-900 flex items-center gap-2 mb-4">
            <Stethoscope className="w-4 h-4 text-blue-600" /> Prescriptions to dispense ({pending.length})
          </h3>

          {pending.length === 0 ? (
            <div className="text-center py-10 text-sm text-slate-400 italic" data-testid="dispensing-empty">
              No prescriptions waiting — new ones appear here as doctors finalize them
            </div>
          ) : (
            <div className="space-y-3">
              {pending.map((rx) => {
                const rxItems = rx.items || [];
                const shortages = rxItems.filter(
                  (i) => i.in_catalogue && Number(i.available_stock || 0) < Number(i.requested_quantity || 0)
                );
                const missing = rxItems.filter((i) => !i.in_catalogue);
                return (
                  <div
                    key={rx.prescription_id}
                    className="p-4 rounded-lg border border-slate-200 hover:border-blue-300 transition-colors"
                    data-testid={`pending-rx-${rx.prescription_id}`}
                  >
                    <div className="flex items-start justify-between gap-4 flex-wrap">
                      <div className="min-w-0">
                        <div className="font-semibold text-slate-900">{rx.patient_name}</div>
                        <div className="text-xs text-slate-400 mt-0.5">
                          {rx.doctor_name} · {rx.date} {rx.diagnosis ? `· ${rx.diagnosis}` : ""}
                        </div>
                        <div className="flex flex-wrap gap-1.5 mt-2">
                          {rxItems.map((i, idx) => (
                            <Badge
                              key={idx}
                              variant="outline"
                              className={
                                !i.in_catalogue
                                  ? "bg-slate-50 border-slate-200 text-slate-500"
                                  : Number(i.available_stock) >= Number(i.requested_quantity || 0)
                                  ? "bg-emerald-50 border-emerald-200 text-emerald-700"
                                  : "bg-amber-50 border-amber-200 text-amber-700"
                              }
                            >
                              {i.name}
                              {i.requested_quantity ? ` ×${i.requested_quantity}` : ""}
                            </Badge>
                          ))}
                        </div>
                        {(shortages.length > 0 || missing.length > 0) && (
                          <div className="flex items-center gap-1.5 mt-2 text-xs text-amber-700">
                            <AlertTriangle className="w-3.5 h-3.5" />
                            {shortages.length > 0 && `${shortages.length} short on stock`}
                            {shortages.length > 0 && missing.length > 0 && " · "}
                            {missing.length > 0 && `${missing.length} not in catalogue`}
                          </div>
                        )}
                      </div>
                      <div className="flex items-center gap-2 flex-shrink-0">
                        {rx.dispensation?.status === "partially_dispensed" && (
                          <Badge variant="outline" className="bg-amber-50 border-amber-200 text-amber-700">
                            Partially dispensed
                          </Badge>
                        )}
                        <Button
                          size="sm"
                          className="bg-emerald-600 hover:bg-emerald-700"
                          onClick={() => setDispenseFor(rx)}
                          data-testid={`dispense-btn-${rx.prescription_id}`}
                        >
                          <PackageCheck className="w-4 h-4 mr-1.5" />
                          {rx.dispensation?.status === "partially_dispensed" ? "Complete remaining" : "Dispense"}
                        </Button>
                      </div>
                    </div>
                  </div>
                );
              })}
            </div>
          )}
        </CardContent>
      </Card>

      <Card className="border-slate-200">
        <CardContent className="p-5">
          <h3 className="font-semibold text-slate-900 flex items-center gap-2 mb-4">
            <FileText className="w-4 h-4 text-slate-500" /> Recent dispensing
          </h3>
          {history.length === 0 ? (
            <div className="text-center py-8 text-sm text-slate-400 italic">Nothing dispensed yet</div>
          ) : (
            <div className="space-y-2">
              {history.map((d) => (
                <div
                  key={d.dispensation_id}
                  className="flex items-center justify-between gap-3 p-3 rounded-lg bg-slate-50 flex-wrap"
                  data-testid={`dispensation-row-${d.dispensation_id}`}
                >
                  <div className="min-w-0">
                    <div className="text-sm font-medium text-slate-900 truncate">{d.patient_name}</div>
                    <div className="text-xs text-slate-400">
                      {(d.dispensed_at || d.created_at || "").slice(0, 16).replace("T", " ")} ·{" "}
                      {(d.items || []).filter((i) => i.dispensed_quantity > 0).length} item(s) · {formatINR(d.total)}
                    </div>
                  </div>
                  <div className="flex items-center gap-2 flex-shrink-0">
                    <Badge variant="outline" className={
                      d.status === "dispensed"
                        ? "bg-emerald-50 border-emerald-200 text-emerald-700"
                        : d.status === "partially_dispensed"
                        ? "bg-amber-50 border-amber-200 text-amber-700"
                        : "bg-slate-100 border-slate-200 text-slate-500"
                    }>
                      {d.status === "dispensed" ? <CheckCircle2 className="w-3 h-3 mr-1" /> : null}
                      {(d.status || "").replace("_", " ")}
                    </Badge>
                    <Badge variant="outline" className={PAYMENT_BADGE[d.payment_status] || PAYMENT_BADGE.no_bill}>
                      {d.payment_status === "no_bill" ? "no bill" : d.payment_status}
                    </Badge>
                    {["dispensed", "partially_dispensed"].includes(d.status) && (
                      <Button size="sm" variant="outline" className="h-7 text-xs"
                        onClick={() => setReturnFor(d)} data-testid={`return-btn-${d.dispensation_id}`}>
                        <Undo2 className="w-3 h-3 mr-1" /> Return
                      </Button>
                    )}
                  </div>
                </div>
              ))}
            </div>
          )}
        </CardContent>
      </Card>

      <DispenseDialog
        open={!!dispenseFor}
        onOpenChange={(v) => !v && setDispenseFor(null)}
        prescription={dispenseFor}
        branchId={branchId}
        onDone={() => { setDispenseFor(null); load(); onStockChanged && onStockChanged(); }}
      />
      <ReturnDialog
        open={!!returnFor}
        onOpenChange={(v) => !v && setReturnFor(null)}
        dispensation={returnFor}
        onDone={() => { setReturnFor(null); load(); onStockChanged && onStockChanged(); }}
      />
    </div>
  );
}
