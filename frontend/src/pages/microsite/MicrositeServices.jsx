import React from "react";
import { useMicrositeContext } from "./MicrositeLayout";
import { Card, CardContent } from "../../components/ui/card";
import { Stethoscope, Activity, Pill, Syringe, FileText, Calendar } from "lucide-react";

import { DEFAULT_SERVICES } from "./shared";

export default function MicrositeServices() {
  const { clinic } = useMicrositeContext();
  const primary = clinic.primary_color || "#2563EB";
  return (
    <div data-testid="microsite-services">
      <div className="text-xs uppercase tracking-widest font-bold mb-2" style={{ color: primary }}>What we do</div>
      <h1 className="text-3xl sm:text-4xl font-bold text-slate-900 mb-2" style={{ fontFamily: "Manrope" }}>Services</h1>
      <p className="text-slate-500 mb-8">What we offer at {clinic.name}.</p>
      <div className="grid sm:grid-cols-2 lg:grid-cols-3 gap-4">
        {(clinic.microsite?.services?.length ? clinic.microsite.services : DEFAULT_SERVICES).map((s) => (
          <Card key={s.title} className="border-slate-200 shadow-sm hover:shadow-lg hover:-translate-y-1 transition-all">
            <CardContent className="p-6">
              <div className="w-10 h-10 rounded-lg flex items-center justify-center mb-3" style={{ backgroundColor: primary, color: "white" }}>
                <Stethoscope className="w-5 h-5" />
              </div>
              <div className="font-semibold text-slate-900 mb-1" style={{ fontFamily: "Manrope" }}>{s.title}</div>
              <div className="text-sm text-slate-500">{s.description}{s.price_label ? ` · ${s.price_label}` : ""}</div>
            </CardContent>
          </Card>
        ))}
      </div>
    </div>
  );
}
