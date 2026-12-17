import React from "react";
import { useMicrositeContext } from "./MicrositeLayout";
import { Card, CardContent } from "../../components/ui/card";
import { MapPin, Phone, Clock, AlertCircle } from "lucide-react";

export default function MicrositeAbout() {
  const { clinic } = useMicrositeContext();
  const primary = clinic.primary_color || "#2563EB";
  return (
    <div data-testid="microsite-about">
      <div className="text-xs uppercase tracking-widest font-bold mb-2" style={{ color: primary }}>About us</div>
      <h1 className="text-3xl sm:text-4xl font-bold text-slate-900 mb-2" style={{ fontFamily: "Manrope" }}>{clinic.name}</h1>
      <p className="text-slate-500 mb-8 max-w-2xl">
        {clinic.tagline || "Compassionate, modern healthcare for our community."}
      </p>
      <div className="grid sm:grid-cols-2 gap-4">
        <Card className="border-slate-200 shadow-sm hover:shadow-md transition-shadow">
          <CardContent className="p-6 space-y-4">
            <div className="flex items-start gap-3">
              <div className="w-10 h-10 rounded-lg flex items-center justify-center flex-shrink-0" style={{ backgroundColor: `${primary}1A`, color: primary }}>
                <MapPin className="w-5 h-5" />
              </div>
              <div>
                <div className="text-xs uppercase tracking-wide font-semibold text-slate-400">Location</div>
                {clinic.address ? (
                  <div className="text-slate-800 mt-0.5">{clinic.address}</div>
                ) : <div className="text-slate-400 italic text-sm mt-0.5">Address not provided</div>}
              </div>
            </div>
            {clinic.phone && (
              <div className="flex items-start gap-3">
                <div className="w-10 h-10 rounded-lg flex items-center justify-center flex-shrink-0" style={{ backgroundColor: `${primary}1A`, color: primary }}>
                  <Phone className="w-5 h-5" />
                </div>
                <div>
                  <div className="text-xs uppercase tracking-wide font-semibold text-slate-400">Phone</div>
                  <a href={`tel:${clinic.phone}`} className="text-slate-800 mt-0.5 hover:underline">{clinic.phone}</a>
                </div>
              </div>
            )}
          </CardContent>
        </Card>
        <Card className="border-slate-200 shadow-sm hover:shadow-md transition-shadow">
          <CardContent className="p-6">
            <div className="w-10 h-10 rounded-lg flex items-center justify-center mb-3" style={{ backgroundColor: `${primary}1A`, color: primary }}>
              <Clock className="w-5 h-5" />
            </div>
            <div className="text-xs uppercase tracking-wide font-semibold text-slate-400 mb-2">Status</div>
            {clinic.status === "open" ? (
              <div className="text-emerald-700 font-medium flex items-center gap-2"><Clock className="w-4 h-4" /> Open for appointments</div>
            ) : (
              <div className="text-amber-700 font-medium flex items-center gap-2">
                <AlertCircle className="w-4 h-4" />
                {clinic.status?.toUpperCase()}{clinic.status_until ? ` until ${clinic.status_until}` : ""}
              </div>
            )}
            {clinic.status_message && (
              <div className="text-sm text-slate-500 mt-2">{clinic.status_message}</div>
            )}
          </CardContent>
        </Card>
      </div>
    </div>
  );
}
