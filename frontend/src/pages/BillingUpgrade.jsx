import React, { useEffect, useState } from "react";
import { useSearchParams, useNavigate } from "react-router-dom";
import { api, formatINR, formatApiErrorDetail } from "../lib/api";
import { useAuth } from "../contexts/AuthContext";
import { useEntitlements } from "../contexts/EntitlementsContext";
import { Card, CardContent, CardHeader, CardTitle } from "../components/ui/card";
import { Button } from "../components/ui/button";
import { Badge } from "../components/ui/badge";
import {
  CheckCircle2,
  Loader2,
  Crown,
  Sparkles,
  AlertCircle,
  Clock,
} from "lucide-react";
import { toast } from "sonner";

const PLAN_FEATURES = {
  basic: ["1 branch, 1 doctor","Appointments, queue & patients","Billing, UPI invoice & letterhead prescription","Microsite builder + web booking","WhatsApp 200/day"],
  hospital: [
    "Everything in Pro",
    "IPD beds & ward board",
    "Admissions, transfer & discharge",
    "IPD billing & deposits",
    "Nursing, OT, lab & insurance",
  ],
  pro: ["Everything in Basic — all branches","Multiple doctors","Pharmacy, packages & recall","Custom HTML/CSS/JS microsite","Revenue analytics & Rx uploads","WhatsApp 500/day","Patient booking app (coming soon)"],
};

export default function BillingUpgrade() {
  const { user } = useAuth();
  const navigate = useNavigate();
  const [params, setParams] = useSearchParams();
  const sessionId = params.get("session_id");
  const cancelled = params.get("cancelled");

  const [plans, setPlans] = useState([]);
  const [status, setStatus] = useState(null);
  const [loadingPlans, setLoadingPlans] = useState(true);
  const [submitting, setSubmitting] = useState(null);
  const [pollState, setPollState] = useState(null); // null | "polling" | "paid" | "expired" | "error"
  const [couponInput, setCouponInput] = useState("");
  const [coupon, setCoupon] = useState(null); // validated preview from server
  const [couponBusy, setCouponBusy] = useState(false);

  const couponPayable = (plan) => {
    if (!coupon || coupon.type === "trial_days") return null;
    if (coupon.plan_ids?.length && !coupon.plan_ids.includes(plan.plan_id)) return null;
    const discount = coupon.type === "percent"
      ? plan.amount * coupon.value / 100
      : coupon.value;
    return Math.max(Math.round(plan.amount - discount), 1);
  };

  const applyCoupon = async () => {
    const code = couponInput.trim().toUpperCase();
    if (!code) return;
    setCouponBusy(true);
    try {
      const probe = plans.find((p) => p.plan_id.endsWith("_annual")) || plans[0];
      const { data } = await api.post("/coupons/validate", { code, plan_id: probe.plan_id });
      if (data.type === "trial_days") {
        const res = await api.post("/coupons/apply-trial", { code });
        toast.success(`${res.data.trial_days_added} trial days added`);
        setCoupon(null); setCouponInput("");
        const sRes = await api.get("/subscription/status");
        setStatus(sRes.data);
        return;
      }
      setCoupon(data);
      toast.success(`Coupon ${data.code} applied`);
    } catch (e) {
      setCoupon(null);
      toast.error(formatApiErrorDetail(e.response?.data?.detail) || "This code is not valid for this plan");
    } finally {
      setCouponBusy(false);
    }
  };
  const { entitlements } = useEntitlements();

  useEffect(() => {
    (async () => {
      try {
        const [pRes, sRes] = await Promise.all([
          api.get("/subscription/entitlements"),
          api.get("/subscription/status"),
        ]);
        setPlans(pRes.data.plans || []);
        setStatus(sRes.data);
      } catch (e) {
        toast.error("Failed to load plans");
      } finally {
        setLoadingPlans(false);
      }
    })();
  }, []);

  // Poll on return from Stripe
  useEffect(() => {
    if (!sessionId) return;
    let attempts = 0;
    let timer;
    const poll = async () => {
      try {
        const { data } = await api.get(`/payments/status/${sessionId}`);
        if (data.payment_status === "paid") {
          setPollState("paid");
          toast.success(`Subscription activated: ${data.plan_id?.toUpperCase()}`);
          // Refresh status
          const sRes = await api.get("/subscription/status");
          setStatus(sRes.data);
          // Clear param
          setTimeout(() => setParams({}), 2000);
          return;
        }
        if (data.status === "expired") {
          setPollState("expired");
          return;
        }
        if (attempts >= 8) {
          setPollState("error");
          return;
        }
        attempts++;
        timer = setTimeout(poll, 2000);
      } catch (e) {
        setPollState("error");
      }
    };
    setPollState("polling");
    poll();
    return () => clearTimeout(timer);
    // eslint-disable-next-line
  }, [sessionId]);

  const handleSubscribe = async (plan_id) => {
    setSubmitting(plan_id);
    try {
      const { data } = await api.post("/payments/checkout", {
        plan_id,
        origin_url: window.location.origin,
        coupon_code: coupon && (!coupon.plan_ids?.length || coupon.plan_ids.includes(plan_id)) ? coupon.code : undefined,
      });
      window.location.href = data.url;
    } catch (e) {
      toast.error(formatApiErrorDetail(e.response?.data?.detail) || "Failed");
      setSubmitting(null);
    }
  };

  const handleRazorpay = async (plan_id) => {
    setSubmitting(`rzp-${plan_id}`);
    try {
      if (!window.Razorpay) {
        await new Promise((resolve, reject) => {
          const existing = document.querySelector('script[data-hedesk-razorpay]');
          if (existing) {
            existing.addEventListener("load", resolve, { once: true });
            existing.addEventListener("error", () => reject(new Error("Razorpay failed to load")), { once: true });
            return;
          }
          const script = document.createElement("script");
          script.src = "https://checkout.razorpay.com/v1/checkout.js";
          script.async = true;
          script.dataset.hedeskRazorpay = "true";
          script.onload = resolve;
          script.onerror = () => reject(new Error("Razorpay failed to load"));
          document.head.appendChild(script);
        });
      }
      const { data } = await api.post("/payments/razorpay/order", {
        plan_id,
        coupon_code: coupon && (!coupon.plan_ids?.length || coupon.plan_ids.includes(plan_id)) ? coupon.code : undefined,
      });
      const options = {
        key: data.key_id,
        amount: data.amount,
        currency: data.currency,
        name: "HeDesk",
        description: `${data.plan_name} subscription (${data.months === 12 ? "12 months" : "1 month"})`,
        order_id: data.order_id,
        prefill: {
          name: data.user_name,
          email: data.user_email,
        },
        theme: { color: "#2563EB" },
        handler: async (response) => {
          try {
            await api.post("/payments/razorpay/verify", {
              razorpay_order_id: response.razorpay_order_id,
              razorpay_payment_id: response.razorpay_payment_id,
              razorpay_signature: response.razorpay_signature,
            });
            toast.success(`Subscription activated: ${plan_id.toUpperCase()}`);
            const sRes = await api.get("/subscription/status");
            setStatus(sRes.data);
          } catch (e2) {
            toast.error("Payment verification failed");
          } finally {
            setSubmitting(null);
          }
        },
        modal: {
          ondismiss: () => setSubmitting(null),
        },
      };
      if (!window.Razorpay) {
        toast.error("Razorpay not loaded — refresh the page");
        setSubmitting(null);
        return;
      }
      const rzp = new window.Razorpay(options);
      rzp.on("payment.failed", () => {
        toast.error("Payment failed");
        setSubmitting(null);
      });
      rzp.open();
    } catch (e) {
      toast.error(formatApiErrorDetail(e.response?.data?.detail) || "Failed to start Razorpay");
      setSubmitting(null);
    }
  };

  return (
    <div className="p-6 lg:p-10 max-w-6xl mx-auto fade-in" data-testid="billing-upgrade-page">
      <div className="mb-8">
        <div className="text-xs uppercase tracking-[0.2em] font-semibold text-blue-600 mb-2">
          Subscription
        </div>
        <h1 className="text-3xl lg:text-4xl font-bold text-slate-900" style={{ fontFamily: "Manrope" }}>
          Plans & billing
        </h1>
        <p className="text-slate-600 mt-1">{user?.account_type === "hospital" ? "Choose the plan that fits your hospital." : "Choose the plan that fits your clinic."}</p>
      </div>

      {/* Polling banner */}
      {pollState === "polling" && (
        <div className="mb-6 p-4 rounded-xl bg-blue-50 border border-blue-200 text-blue-900 text-sm flex items-center gap-3" data-testid="polling-banner">
          <Loader2 className="w-4 h-4 animate-spin" /> Confirming your payment...
        </div>
      )}
      {pollState === "paid" && (
        <div className="mb-6 p-4 rounded-xl bg-emerald-50 border border-emerald-200 text-emerald-900 text-sm flex items-center gap-3" data-testid="paid-banner">
          <CheckCircle2 className="w-4 h-4" /> Payment confirmed. Your subscription is now active.
        </div>
      )}
      {pollState === "error" && (
        <div className="mb-6 p-4 rounded-xl bg-red-50 border border-red-200 text-red-900 text-sm flex items-center gap-3">
          <AlertCircle className="w-4 h-4" /> We couldn't confirm your payment automatically. Refresh in a minute or contact support.
        </div>
      )}
      {cancelled && !sessionId && (
        <div className="mb-6 p-4 rounded-xl bg-amber-50 border border-amber-200 text-amber-900 text-sm">
          Checkout cancelled. You can pick a plan whenever you're ready.
        </div>
      )}

      {/* Trial countdown banner */}
      {entitlements?.plan === "trial" && entitlements?.days_left != null && (
        <div
          className={`mb-6 p-4 rounded-xl border text-sm flex items-center gap-3 ${
            entitlements.days_left <= 3
              ? "bg-red-50 border-red-200 text-red-900"
              : "bg-amber-50 border-amber-200 text-amber-900"
          }`}
          data-testid="trial-banner"
        >
          <Clock className="w-4 h-4 shrink-0" />
          {entitlements.days_left > 0 ? (
            <span>
              <strong>{entitlements.days_left} day{entitlements.days_left === 1 ? "" : "s"}</strong> left in your free trial.
              After that your {user?.account_type === "hospital" ? "hospital" : "clinic"} switches to read-only — pick a plan to keep working.
            </span>
          ) : (
            <span><strong>Your free trial has ended.</strong> Your {user?.account_type === "hospital" ? "hospital" : "clinic"} is read-only — pick a plan to continue.</span>
          )}
        </div>
      )}

      {/* Current plan */}
      {status && (
        <Card className="border-slate-200 mb-8" data-testid="current-plan-card">
          <CardContent className="p-6 flex items-center justify-between flex-wrap gap-4">
            <div>
              <div className="text-xs uppercase font-semibold text-slate-500 tracking-wider">Current plan</div>
              <div className="text-2xl font-bold text-slate-900 mt-1" style={{ fontFamily: "Manrope" }}>
                {status.plan === "trial" ? "Free Trial" : status.plan?.toUpperCase()}
              </div>
              {status.expires_at && (
                <div className="text-sm text-slate-500 mt-1">
                  {status.active ? "Renews" : "Expired"} on {new Date(status.expires_at).toLocaleDateString("en-IN", { day: "numeric", month: "short", year: "numeric" })}
                </div>
              )}
            </div>
            <Badge variant="outline" className={status.active ? "bg-emerald-50 text-emerald-700 border-emerald-200" : "bg-amber-50 text-amber-700 border-amber-200"}>
              {status.active ? "Active" : "Trial"}
            </Badge>
          </CardContent>
        </Card>
      )}

      {/* Coupon */}
      <Card className="border-slate-200 mb-8" data-testid="coupon-card">
        <CardContent className="p-6">
          <div className="text-xs uppercase font-semibold text-slate-500 tracking-wider mb-3">Coupon code</div>
          {coupon ? (
            <div className="flex items-center justify-between flex-wrap gap-3">
              <div className="text-sm text-emerald-700 font-medium">
                {coupon.code} applied — {coupon.type === "percent" ? `${coupon.value}% off` : `${formatINR(coupon.value)} off`}
                {coupon.plan_ids?.length ? " on annual plans" : ""}
              </div>
              <Button variant="outline" size="sm" onClick={() => { setCoupon(null); setCouponInput(""); }}>Remove</Button>
            </div>
          ) : (
            <div className="flex gap-2 max-w-md">
              <input
                value={couponInput}
                onChange={(e) => setCouponInput(e.target.value.toUpperCase())}
                onKeyDown={(e) => e.key === "Enter" && applyCoupon()}
                placeholder="e.g. NEWYEAR20"
                className="flex-1 h-11 rounded-md border border-slate-300 px-3 text-sm uppercase outline-none focus:border-blue-500"
                data-testid="coupon-input"
              />
              <Button onClick={applyCoupon} disabled={couponBusy || !couponInput.trim()} className="h-11" data-testid="coupon-apply-btn">
                {couponBusy ? <Loader2 className="w-4 h-4 animate-spin" /> : "Apply"}
              </Button>
            </div>
          )}
        </CardContent>
      </Card>

      {/* Plans */}
      {loadingPlans ? (
        <div className="flex justify-center py-16"><Loader2 className="w-8 h-8 animate-spin text-blue-600" /></div>
      ) : (
        <div className="space-y-10">
          {[
            { key: "monthly", label: "Monthly plans", months: 1 },
            { key: "annual", label: "Annual plans", months: 12, badge: "2 MONTHS FREE" },
          ].map((group) => {
            const groupPlans = plans
              .filter((p) => (p.months || 1) === group.months)
              // Hospital accounts see the Hospital plan first.
              .sort((a, b) =>
                user?.account_type === "hospital"
                  ? (b.tier === "hospital") - (a.tier === "hospital")
                  : 0
              );
            if (!groupPlans.length) return null;
            return (
              <div key={group.key}>
                <div className="flex items-center gap-3 mb-4">
                  <h2 className="text-lg font-semibold text-slate-900" style={{ fontFamily: "Manrope" }}>
                    {group.label}
                  </h2>
                  {group.badge && (
                    <Badge className="bg-emerald-50 text-emerald-700 border-emerald-200" variant="outline">
                      {group.badge}
                    </Badge>
                  )}
                </div>
                <div className="grid md:grid-cols-2 gap-6">
                  {groupPlans.map((plan) => {
                    const isPro = user?.account_type === "hospital" ? plan.tier === "hospital" : (plan.tier === "pro" || plan.plan_id.startsWith("pro"));
                    const isCurrent = status?.plan === (plan.tier || plan.plan_id.replace("_annual","")) && status?.active;
                    return (
                      <Card
                        key={plan.plan_id}
                        className={`relative border-slate-200 ${isPro ? "border-blue-300 shadow-lg shadow-blue-500/10" : ""}`}
                        data-testid={`plan-card-${plan.plan_id}`}
                      >
                        {isPro && (
                          <div className="absolute -top-3 right-6 bg-amber-400 text-amber-950 text-xs font-bold px-3 py-1 rounded-full">
                            MOST POPULAR
                          </div>
                        )}
                        <CardContent className="p-8">
                          <div className="flex items-center gap-2 mb-2">
                            {isPro ? <Crown className="w-4 h-4 text-amber-500" /> : <Sparkles className="w-4 h-4 text-blue-500" />}
                            <span className="text-sm font-semibold uppercase tracking-wider text-slate-500">{plan.name}</span>
                          </div>
                          <div className="flex items-baseline gap-2 mb-4 flex-wrap">
                            {couponPayable(plan) !== null ? (
                              <>
                                <span className="text-4xl font-bold text-emerald-600" style={{ fontFamily: "Manrope" }}>{formatINR(couponPayable(plan))}</span>
                                <span className="text-lg text-slate-400 line-through">{formatINR(plan.amount)}</span>
                              </>
                            ) : (
                              <span className="text-4xl font-bold text-slate-900" style={{ fontFamily: "Manrope" }}>{formatINR(plan.amount)}</span>
                            )}
                            <span className="text-slate-500 text-sm">{(plan.months || 1) === 12 ? "/year" : "/month"}</span>
                          </div>
                          {couponPayable(plan) !== null && (
                            <div className="text-xs text-emerald-700 mb-3">{coupon.code}: you save {formatINR(plan.amount - couponPayable(plan))}</div>
                          )}
                          {(plan.months || 1) === 12 && (
                            <div className="text-xs text-emerald-700 mb-3">
                              Works out to {formatINR(Math.round(plan.amount / 12))}/month — 2 months free vs monthly.
                            </div>
                          )}

                          <ul className="space-y-2.5 mb-6">
                            {(PLAN_FEATURES[plan.tier || plan.plan_id.replace("_annual", "")] || []).map((f) => (
                              <li key={f} className="flex items-start gap-2 text-sm text-slate-700">
                                <CheckCircle2 className="w-4 h-4 text-emerald-500 mt-0.5 shrink-0" />
                                {f}
                              </li>
                            ))}
                          </ul>

                          {isCurrent ? (
                            <Button disabled className="w-full h-11" variant="outline">
                              Current plan
                            </Button>
                          ) : (
                            <div className="space-y-2">
                              <Button
                                onClick={() => handleRazorpay(plan.plan_id)}
                                disabled={submitting === `rzp-${plan.plan_id}`}
                                className={`w-full h-11 ${isPro ? "bg-blue-600 hover:bg-blue-700" : ""}`}
                                variant={isPro ? "default" : "outline"}
                                data-testid={`razorpay-${plan.plan_id}-btn`}
                              >
                                {submitting === `rzp-${plan.plan_id}` ? (
                                  <Loader2 className="w-4 h-4 animate-spin" />
                                ) : (
                                  <>Pay with Razorpay (UPI / Card)</>
                                )}
                              </Button>
                              <Button
                                onClick={() => handleSubscribe(plan.plan_id)}
                                disabled={submitting === plan.plan_id}
                                variant="ghost"
                                size="sm"
                                className="w-full h-9 text-xs text-slate-500 hover:text-slate-700"
                                data-testid={`subscribe-${plan.plan_id}-btn`}
                              >
                                {submitting === plan.plan_id ? (
                                  <Loader2 className="w-3 h-3 animate-spin" />
                                ) : (
                                  <>or pay with Stripe (international)</>
                                )}
                              </Button>
                            </div>
                          )}
                        </CardContent>
                      </Card>
                    );
                  })}
                </div>
              </div>
            );
          })}
        </div>
      )}

      <p className="text-xs text-slate-400 text-center mt-8">
        Razorpay supports UPI, cards, netbanking, wallets. Stripe handles international cards. One-time payment, no auto-renew.
      </p>
    </div>
  );
}

