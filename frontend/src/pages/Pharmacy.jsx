import React, { useCallback, useEffect, useState } from "react";
import { api } from "../lib/api";
import { Badge } from "../components/ui/badge";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "../components/ui/tabs";
import { Pill, PackageCheck, Boxes, Truck, BarChart3, AlertTriangle } from "lucide-react";
import DispensingTab from "../components/pharmacy/DispensingTab";
import InventoryTab from "../components/pharmacy/InventoryTab";
import PurchasesTab from "../components/pharmacy/PurchasesTab";
import ReportsTab from "../components/pharmacy/ReportsTab";

/**
 * Pharmacy & inventory.
 * Dispensing (reception worklist) · Inventory (catalogue + batches) ·
 * Purchases (receiving, returns, ledger) · Reports (value, movers, alerts).
 */
export default function Pharmacy() {
  const [tab, setTab] = useState("dispensing");
  const [refreshKey, setRefreshKey] = useState(0);
  const [alertCount, setAlertCount] = useState(0);

  const loadAlerts = useCallback(async () => {
    try {
      const { data } = await api.get("/pharmacy/alerts", { params: { expiry_days: 90 } });
      setAlertCount((data.counts?.low_stock || 0) + (data.counts?.expiring_soon || 0) + (data.counts?.expired || 0));
    } catch (e) {
      setAlertCount(0);
    }
  }, []);

  useEffect(() => { loadAlerts(); }, [loadAlerts, refreshKey]);

  const bump = () => setRefreshKey((k) => k + 1);

  return (
    <div className="p-4 sm:p-6 lg:p-10 max-w-7xl mx-auto fade-in" data-testid="pharmacy-page">
      <div className="flex items-start justify-between flex-wrap gap-4 mb-6 lg:mb-8">
        <div>
          <div className="text-xs uppercase tracking-[0.2em] font-semibold text-blue-600 mb-2 flex items-center gap-2">
            <Pill className="w-3.5 h-3.5" /> Pharmacy
          </div>
          <h1 className="text-3xl lg:text-4xl font-bold text-slate-900" style={{ fontFamily: "Manrope" }}>
            Medicines &amp; stock
          </h1>
          <p className="text-sm text-slate-500 mt-1">
            Dispense against prescriptions, track batches by expiry and keep stock accurate automatically.
          </p>
        </div>
        {alertCount > 0 && (
          <button
            type="button"
            onClick={() => setTab("reports")}
            className="flex items-center gap-2 px-3 py-2 rounded-lg bg-amber-50 border border-amber-200 text-amber-800 text-sm font-medium hover:bg-amber-100 transition-colors"
            data-testid="pharmacy-alert-chip"
          >
            <AlertTriangle className="w-4 h-4" />
            {alertCount} stock alert{alertCount === 1 ? "" : "s"}
          </button>
        )}
      </div>

      <Tabs value={tab} onValueChange={setTab}>
        <TabsList className="mb-6 flex-wrap h-auto" data-testid="pharmacy-tabs">
          <TabsTrigger value="dispensing" data-testid="tab-dispensing">
            <PackageCheck className="w-4 h-4 mr-2" /> Dispensing
          </TabsTrigger>
          <TabsTrigger value="inventory" data-testid="tab-inventory">
            <Boxes className="w-4 h-4 mr-2" /> Inventory
          </TabsTrigger>
          <TabsTrigger value="purchases" data-testid="tab-purchases">
            <Truck className="w-4 h-4 mr-2" /> Purchases
          </TabsTrigger>
          <TabsTrigger value="reports" data-testid="tab-reports">
            <BarChart3 className="w-4 h-4 mr-2" /> Reports
            {alertCount > 0 && (
              <Badge variant="outline" className="ml-2 bg-amber-50 border-amber-200 text-amber-700 text-[10px]">
                {alertCount}
              </Badge>
            )}
          </TabsTrigger>
        </TabsList>

        <TabsContent value="dispensing">
          <DispensingTab onStockChanged={bump} />
        </TabsContent>
        <TabsContent value="inventory">
          <InventoryTab refreshKey={refreshKey} onStockChanged={bump} />
        </TabsContent>
        <TabsContent value="purchases">
          <PurchasesTab refreshKey={refreshKey} />
        </TabsContent>
        <TabsContent value="reports">
          <ReportsTab refreshKey={refreshKey} />
        </TabsContent>
      </Tabs>
    </div>
  );
}
