import React, { useEffect, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { api, formatApiErrorDetail } from "../lib/api";
import { Button } from "../components/ui/button";
import { Loader2, CheckCircle2, XCircle } from "lucide-react";

export default function VerifyEmail() {
  const [params] = useSearchParams();
  const [state, setState] = useState("loading");
  const [msg, setMsg] = useState("");
  useEffect(() => {
    const token = params.get("token") || new URLSearchParams(window.location.hash.replace(/^#/, "")).get("token");
    if (!token) { setState("error"); setMsg("Missing verification token."); return; }
    api.post("/auth/verify-email", { token })
      .then(() => setState("ok"))
      .catch((e) => { setState("error"); setMsg(formatApiErrorDetail(e.response?.data?.detail) || "Verification failed."); });
  }, [params]);
  return (
    <div className="min-h-screen flex items-center justify-center bg-gradient-to-br from-blue-50 via-white to-sky-50 px-4">
      <div className="bg-white rounded-2xl border border-slate-200 shadow-sm p-8 max-w-md w-full text-center" data-testid="verify-email-page">
        {state === "loading" && <><Loader2 className="w-8 h-8 animate-spin text-blue-600 mx-auto mb-3" /><p>Verifying your email…</p></>}
        {state === "ok" && <><CheckCircle2 className="w-10 h-10 text-emerald-600 mx-auto mb-3" /><h1 className="text-xl font-bold mb-2">Email verified</h1><p className="text-sm text-slate-600 mb-5">Trial and billing updates will reach you.</p><Link to="/dashboard"><Button>Go to dashboard</Button></Link></>}
        {state === "error" && <><XCircle className="w-10 h-10 text-red-500 mx-auto mb-3" /><h1 className="text-xl font-bold mb-2">Could not verify</h1><p className="text-sm text-slate-600 mb-5">{msg} Sign in and use “Resend verification” on your dashboard.</p><Link to="/login"><Button>Sign in</Button></Link></>}
      </div>
    </div>
  );
}
