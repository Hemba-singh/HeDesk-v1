import React from "react";
import { useNavigate } from "react-router-dom";
import { Lock, ArrowRight, Loader2 } from "lucide-react";
import { useEntitlements } from "../contexts/EntitlementsContext";
import { Button } from "./ui/button";

const FEATURE_COPY = {
  sms_reminders: {
    title: "SMS reminders are a Pro feature",
    body: "Automatically remind patients about upcoming appointments over SMS. Available on the Pro plan (₹899/mo).",
  },
  revenue_analytics: {
    title: "Revenue analytics are a Pro feature",
    body: "Track monthly revenue, collections and outstanding dues. Available on the Pro plan (₹899/mo).",
  },
  prescription_uploads: {
    title: "Prescription uploads are a Pro feature",
    body: "Attach scanned prescriptions and images to patient records. Available on the Pro plan (₹899/mo).",
  },
  pharmacy: {title:"Pharmacy is a Pro feature",body:"Stock, OTC sale, loose quantity and bulk import. Available on Pro (₹899/mo)."},
  packages: {title:"Packages are a Pro feature",body:"Treatment plans, sessions and instalments. Available on Pro (₹899/mo)."},
  recall: {title:"Follow-up recall is a Pro feature",body:"Due follow-ups and patient recall. Available on Pro (₹899/mo)."},
  custom_microsite: {title:"Custom microsite code is a Pro feature",body:"Your own HTML/CSS/JS clinic page. Builder stays on Basic. Pro ₹899/mo."},
  patient_app: {title:"Patient booking app — coming on Pro",body:"Patients book from an app on the Pro plan."},
  doctor_accounts: {
    title: "More doctor accounts are a Pro feature",
    body: "Basic includes 1 doctor account. Upgrade to Pro for unlimited doctors.",
  },
};

export default function LockedFeature({ feature, compact = false, children }) {
  const { entitlements, loading, hasFeature } = useEntitlements();
  const navigate = useNavigate();

  if (loading) {
    return (
      <div className={`flex justify-center ${compact ? "py-2" : "py-12"}`}>
        <Loader2 className={`animate-spin text-slate-400 ${compact ? "w-4 h-4" : "w-6 h-6"}`} />
      </div>
    );
  }

  if (hasFeature(feature)) return children;

  const copy = FEATURE_COPY[feature] || {
    title: "This feature is not on your plan",
    body: "Upgrade to unlock it.",
  };

  if (compact) {
    return (
      <div
        className="rounded-lg border border-dashed border-slate-300 bg-slate-50/80 p-3 text-left"
        data-testid={`locked-feature-${feature}`}
      >
        <div className="flex items-center gap-2 text-sm text-slate-700">
          <Lock className="w-4 h-4 text-slate-500 shrink-0" />
          <span className="font-medium">{copy.title}</span>
        </div>
        <p className="text-xs text-slate-600 mt-1">{copy.body}</p>
        <button
          type="button"
          onClick={() => navigate("/billing/upgrade")}
          className="mt-2 text-xs font-semibold text-blue-600 hover:text-blue-700"
          data-testid={`upgrade-cta-${feature}`}
        >
          Upgrade plan <ArrowRight className="w-3 h-3 inline ml-0.5" />
        </button>
      </div>
    );
  }

  return (
    <div
      className="relative rounded-xl border border-dashed border-slate-300 bg-slate-50/80 p-8 text-center"
      data-testid={`locked-feature-${feature}`}
    >
      <div className="mx-auto w-10 h-10 rounded-full bg-slate-200 flex items-center justify-center mb-3">
        <Lock className="w-5 h-5 text-slate-500" />
      </div>
      <h3 className="text-base font-semibold text-slate-900" style={{ fontFamily: "Manrope" }}>
        {copy.title}
      </h3>
      <p className="text-sm text-slate-600 mt-1 max-w-md mx-auto">{copy.body}</p>
      <Button
        onClick={() => navigate("/billing/upgrade")}
        className="mt-4 bg-blue-600 hover:bg-blue-700"
        data-testid={`upgrade-cta-${feature}`}
      >
        Upgrade plan <ArrowRight className="w-4 h-4 ml-1" />
      </Button>
    </div>
  );
}
