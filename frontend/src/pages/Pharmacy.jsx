import React, { useCallback, useEffect, useState } from "react";
import { api } from "../lib/api";
import { Badge } from "../components/ui/badge";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "../components/ui/tabs";
import { Pill, PackageCheck, Boxes, Truck, BarChart3, AlertTriangle, ShoppingCart } from "lucide-react";
import DispensingTab from "../components/pharmacy/DispensingTab";
import InventoryTab from "../components/pharmacy/InventoryTab";
import PurchasesTab from "../components/pharmacy/PurchasesTab";
import ReportsTab from "../components/pharmacy/ReportsTab";
import OtcSaleTab from "../components/pharmacy/OtcSaleTab";

/**
 * Pharmacy & inventory.
 * Dispensing (reception worklist) · Inventory (catalogue + batches) ·
 * Purchases (receiving, returns, ledger) · Reports (value, movers, alerts).
 */
export default function Pharmacy() {
  const [tab, setTab] = useState("dispensing");
  const [refreshKey, setRefreshKey] = useState(0);
  const [alertCount, setAlertCount] = useState(0);
  const [branches, setBranches] = useState([]);
  const [branchId, setBranchId] = useState("");

  useEffect(() => {
    (async () => {
      try {
        const { data } = await api.get("/branches");
        const items = (data.items || []).filter((b) => b.is_active !== false);
        setBranches(items);
        const def = items.find((b) => b.is_default) || items[0];
        if (def) setBranchId(def.branch_id);
      } catch (e) { setBranches([]); }
    })();
  }, []);

  const loadAlerts = useCallback(async () => {
    try {
      const { data } = await api.get("/pharmacy/alerts", { params: { expiry_days: 90, branch_id: branchId || undefined } });
      setAlertCount((data.counts?.low_stock || 0) + (data.counts?.expiring_soon || 0) + (data.counts?.expired || 0));
    } catch (e) {
      setAlertCount(0);
    }
  }, []);

  useEffect(() => { loadAlerts(); }, [loadAlerts, refreshKey]);
  useEffect(() => { loadAlerts(); }, [branchId]); // eslint-disable-line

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
        {branches.length > 1 && (
          <select value={branchId} onChange={(e) => setBranchId(e.target.value)}
            className="h-10 px-3 rounded-lg border border-slate-200 bg-white text-sm"
            data-testid="pharmacy-branch-select" aria-label="Branch">
            {branches.map((b) => (
              <option key={b.branch_id} value={b.branch_id}>{b.name}{b.is_default ? " (main)" : ""}</option>
            ))}
          </select>
        )}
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
          <TabsTrigger value="otc" data-testid="tab-otc">
            <ShoppingCart className="w-4 h-4 mr-2" /> Counter sale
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
          <DispensingTab branchId={branchId} onStockChanged={bump} />
        </TabsContent>
        <TabsContent value="otc">
          <OtcSaleTab branchId={branchId} onStockChanged={bump} />
        </TabsContent>
        <TabsContent value="inventory">
          <InventoryTab branchId={branchId} refreshKey={refreshKey} onStockChanged={bump} />
        </TabsContent>
        <TabsContent value="purchases">
          <PurchasesTab branchId={branchId} refreshKey={refreshKey} />
        </TabsContent>
        <TabsContent value="reports">
          <ReportsTab branchId={branchId} refreshKey={refreshKey} />
        </TabsContent>
      </Tabs>
    </div>
  );
}
