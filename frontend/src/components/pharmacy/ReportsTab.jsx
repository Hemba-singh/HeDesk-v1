import React, { useCallback, useEffect, useState } from "react";
import { api, formatINR } from "../../lib/api";
import { Card, CardContent } from "../ui/card";
import { Badge } from "../ui/badge";
import { Loader2, TrendingUp, Boxes, Undo2, CalendarX, IndianRupee } from "lucide-react";

/** Inventory analytics + alerts. */
export default function ReportsTab({ refreshKey }) {
  const [summary, setSummary] = useState(null);
  const [alerts, setAlerts] = useState(null);
  const [loading, setLoading] = useState(true);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const [s, a] = await Promise.all([
        api.get("/pharmacy/reports/summary", { params: { days: 30 } }),
        api.get("/pharmacy/alerts", { params: { expiry_days: 90 } }),
      ]);
      setSummary(s.data);
      setAlerts(a.data);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => { load(); }, [load, refreshKey]);

  if (loading || !summary) {
    return <div className="py-16 flex justify-center"><Loader2 className="w-7 h-7 animate-spin text-blue-600" /></div>;
  }

  const cards = [
    { label: "Stock value (cost)", value: formatINR(summary.stock.cost_value), icon: Boxes, tone: "text-blue-700", tid: "report-stock-cost" },
    { label: "Stock value (retail)", value: formatINR(summary.stock.retail_value), icon: IndianRupee, tone: "text-emerald-700", tid: "report-stock-retail" },
    { label: "Pharmacy sales · 30d", value: formatINR(summary.dispensing.revenue), icon: TrendingUp, tone: "text-violet-700", tid: "report-revenue" },
    { label: "Expiry risk", value: formatINR(summary.expiry_risk_value), icon: CalendarX, tone: "text-rose-700", tid: "report-expiry-risk" },
  ];

  return (
    <div className="space-y-6" data-testid="reports-tab">
      <div className="grid grid-cols-2 lg:grid-cols-4 gap-3">
        {cards.map((c) => (
          <Card key={c.label} className="border-slate-200">
            <CardContent className="p-4">
              <div className="flex items-center gap-2 text-xs uppercase tracking-wide text-slate-500">
                <c.icon className="w-3.5 h-3.5" /> {c.label}
              </div>
              <div className={`text-xl lg:text-2xl font-bold mt-1.5 ${c.tone}`} style={{ fontFamily: "Manrope" }} data-testid={c.tid}>
                {c.value}
              </div>
            </CardContent>
          </Card>
        ))}
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        <Card className="border-slate-200">
          <CardContent className="p-5">
            <h3 className="font-semibold text-slate-900 flex items-center gap-2 mb-4">
              <TrendingUp className="w-4 h-4 text-violet-600" /> Top medicines · 30 days
            </h3>
            {summary.top_medicines.length === 0 ? (
              <div className="text-center py-8 text-sm text-slate-400 italic">Nothing dispensed in this period</div>
            ) : (
              <div className="space-y-2" data-testid="top-medicines">
                {summary.top_medicines.map((m, i) => (
                  <div key={m.medicine_id} className="flex items-center justify-between gap-3 p-2.5 rounded-lg bg-slate-50">
                    <div className="flex items-center gap-3 min-w-0">
                      <span className="w-6 h-6 rounded-full bg-violet-50 text-violet-700 text-xs font-bold flex items-center justify-center flex-shrink-0">
                        {i + 1}
                      </span>
                      <span className="text-sm font-medium text-slate-800 truncate">{m.name}</span>
                    </div>
                    <span className="text-sm text-slate-600 flex-shrink-0">{m.units_dispensed} {m.unit}</span>
                  </div>
                ))}
              </div>
            )}
            <div className="mt-4 pt-4 border-t border-slate-100 grid grid-cols-3 gap-2 text-center">
              <div>
                <div className="text-xs text-slate-500">Dispensed</div>
                <div className="text-lg font-semibold text-slate-900" data-testid="report-dispensed-count">{summary.dispensing.count}</div>
              </div>
              <div>
                <div className="text-xs text-slate-500">GST collected</div>
                <div className="text-lg font-semibold text-slate-900">{formatINR(summary.dispensing.gst_collected)}</div>
              </div>
              <div>
                <div className="text-xs text-slate-500">Returns</div>
                <div className="text-lg font-semibold text-slate-900">{summary.returns.count}</div>
              </div>
            </div>
          </CardContent>
        </Card>

        <Card className="border-amber-200">
          <CardContent className="p-5">
            <h3 className="font-semibold text-slate-900 flex items-center gap-2 mb-4">
              <CalendarX className="w-4 h-4 text-amber-600" /> Alerts
            </h3>

            <div className="space-y-4">
              <div>
                <div className="text-xs uppercase tracking-wide text-slate-500 font-semibold mb-2">
                  Low / out of stock ({alerts?.counts?.low_stock || 0})
                </div>
                {(alerts?.low_stock || []).length === 0 ? (
                  <div className="text-sm text-slate-400 italic">Everything is above its reorder level</div>
                ) : (
                  <div className="space-y-1.5 max-h-44 overflow-auto" data-testid="low-stock-list">
                    {alerts.low_stock.map((m) => (
                      <div key={m.medicine_id} className="flex items-center justify-between gap-2 p-2 rounded-md bg-slate-50"
                        data-testid={`low-stock-${m.medicine_id}`}>
                        <span className="text-sm text-slate-700 truncate">{m.name} {m.strength ? `· ${m.strength}` : ""}</span>
                        <Badge variant="outline" className={m.out_of_stock
                          ? "bg-rose-50 border-rose-200 text-rose-700"
                          : "bg-amber-50 border-amber-200 text-amber-700"}>
                          {m.stock} / {m.reorder_level}
                        </Badge>
                      </div>
                    ))}
                  </div>
                )}
              </div>

              <div>
                <div className="text-xs uppercase tracking-wide text-slate-500 font-semibold mb-2">
                  Expiring within 90 days ({alerts?.counts?.expiring_soon || 0})
                  {alerts?.counts?.expired ? ` · ${alerts.counts.expired} expired` : ""}
                </div>
                {[...(alerts?.expired || []), ...(alerts?.expiring_soon || [])].length === 0 ? (
                  <div className="text-sm text-slate-400 italic">No batches nearing expiry</div>
                ) : (
                  <div className="space-y-1.5 max-h-44 overflow-auto" data-testid="expiry-list">
                    {[...(alerts?.expired || []), ...(alerts?.expiring_soon || [])].map((b) => (
                      <div key={b.batch_id} className="flex items-center justify-between gap-2 p-2 rounded-md bg-slate-50">
                        <span className="text-sm text-slate-700 truncate">
                          {b.medicine_name} <span className="text-slate-400">· {b.batch_number}</span>
                        </span>
                        <Badge variant="outline" className={(alerts?.expired || []).some((e) => e.batch_id === b.batch_id)
                          ? "bg-rose-50 border-rose-200 text-rose-700"
                          : "bg-amber-50 border-amber-200 text-amber-700"}>
                          {b.expiry_date} · {b.qty_available}
                        </Badge>
                      </div>
                    ))}
                  </div>
                )}
              </div>
            </div>
          </CardContent>
        </Card>
      </div>
    </div>
  );
}
