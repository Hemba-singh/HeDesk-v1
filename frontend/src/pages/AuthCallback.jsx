import React, { useEffect, useRef } from "react";
import { useNavigate } from "react-router-dom";
import { api } from "../lib/api";
import { useAuth } from "../contexts/AuthContext";
import { Loader2 } from "lucide-react";

export default function AuthCallback() {
  const navigate = useNavigate();
  const { setUser } = useAuth();
  const hasProcessed = useRef(false);

  useEffect(() => {
    if (hasProcessed.current) return;
    hasProcessed.current = true;

    const hash = window.location.hash;
    const match = hash.match(/session_id=([^&]+)/);
    if (!match) {
      navigate("/login");
      return;
    }
    const session_id = match[1];

    (async () => {
      try {
        const account_type = localStorage.getItem("hedesk_account_type") === "hospital" ? "hospital" : "clinic";
        const phone = localStorage.getItem("hedesk_phone") || "";
        const referral_code = localStorage.getItem("hedesk_referral_code") || "";
        const { data } = await api.post("/auth/google/session", { session_id, account_type, phone, referral_code });
        localStorage.removeItem("hedesk_account_type");
        localStorage.removeItem("hedesk_phone");
        localStorage.removeItem("hedesk_referral_code");
        setUser(data);
        // Clear hash and go to dashboard
        window.history.replaceState(null, "", window.location.pathname);
        navigate(data.account_type === "hospital" ? "/hospital" : "/dashboard");
      } catch (e) {
        console.error("OAuth exchange failed", e);
        navigate("/login");
      }
    })();
  }, [navigate, setUser]);

  return (
    <div className="min-h-screen flex items-center justify-center" data-testid="auth-callback">
      <div className="text-center">
        <Loader2 className="w-8 h-8 animate-spin text-blue-600 mx-auto mb-3" />
        <p className="text-slate-600">Signing you in...</p>
      </div>
    </div>
  );
}
