import React, { createContext, useContext, useEffect, useState, useCallback } from "react";
import { api } from "../lib/api";
import { useAuth } from "./AuthContext";

const EntitlementsContext = createContext(null);

const DEFAULT_ENTITLEMENTS = {
  plan: "trial",
  features: {
    sms_reminders: true,
    revenue_analytics: true,
    prescription_uploads: true,
    doctor_accounts: null, pharmacy:true, packages:true, recall:true, custom_microsite:true, patient_app:true, whatsapp_daily_quota:500,
  },
  read_only: false,
  trial_expires_at: null,
  plan_expires_at: null,
  days_left: null,
  plans: [],
};

export function EntitlementsProvider({ children }) {
  const { user } = useAuth();
  const [entitlements, setEntitlements] = useState(null);
  const [loading, setLoading] = useState(true);

  const refresh = useCallback(async () => {
    if (!user || user.clinic_id === "super") {
      setEntitlements(null);
      setLoading(false);
      return;
    }
    try {
      const { data } = await api.get("/subscription/entitlements");
      setEntitlements(data);
    } catch (e) {
      // Fail open: never block the app because the endpoint hiccups
      setEntitlements(DEFAULT_ENTITLEMENTS);
    } finally {
      setLoading(false);
    }
  }, [user]);

  useEffect(() => {
    refresh();
  }, [refresh]);

  const hasFeature = useCallback(
    (feature) => {
      if (!entitlements) return true; // fail open while loading
      const v = entitlements.features?.[feature];
      return v === true || v == null || v > 0;
    },
    [entitlements]
  );

  return (
    <EntitlementsContext.Provider value={{ entitlements, loading, refresh, hasFeature }}>
      {children}
    </EntitlementsContext.Provider>
  );
}

export const useEntitlements = () => useContext(EntitlementsContext);
