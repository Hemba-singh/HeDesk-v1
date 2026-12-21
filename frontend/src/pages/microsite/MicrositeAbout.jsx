import React from "react";
import { useMicrositeContext } from "./MicrositeLayout";
import { Card, CardContent } from "../../components/ui/card";
import { MapPin, Phone, Clock } from "lucide-react";
import { fileUrl, TimingsList } from "./shared";

export default function MicrositeAbout() {
  const { clinic } = useMicrositeContext();
  const m = clinic.microsite || {};
  const primary = clinic.primary_color || "#2563EB";
  return (
    <div data-testid="microsite-about" className="space-y-10">
      <div>
        <div className="text-xs uppercase tracking-widest font-bold mb-2" style={{ color: primary }}>About us</div>
        <h1 className="text-3xl sm:text-4xl font-bold text-slate-900 mb-3" style={{ fontFamily: "Manrope" }}>{clinic.name}</h1>
        <p className="text-slate-600 max-w-3xl whitespace-pre-line leading-relaxed">
          {m.about || clinic.tagline || "Compassionate, modern healthcare for our community."}
        </p>
      </div>
      {m.gallery_file_ids?.length > 0 && (
        <div className="grid grid-cols-2 lg:grid-cols-4 gap-3">
          {m.gallery_file_ids.map((id, i) => (
            <img key={id} src={fileUrl(id)} alt={`${clinic.name} photo ${i + 1}`} loading="lazy"
              className="w-full h-44 object-cover rounded-2xl shadow-sm" />
          ))}
        </div>
      )}
      <div className="grid sm:grid-cols-2 gap-4">
        <Card className="border-slate-200 shadow-sm"><CardContent className="p-6 space-y-4">
          {clinic.address && <div className="flex gap-3"><MapPin className="w-5 h-5" style={{ color: primary }} /><div><div className="text-xs uppercase font-semibold text-slate-400">Location</div><div className="text-slate-800">{clinic.address}</div></div></div>}
          {clinic.phone && <div className="flex gap-3"><Phone className="w-5 h-5" style={{ color: primary }} /><div><div className="text-xs uppercase font-semibold text-slate-400">Phone</div><a href={`tel:${clinic.phone}`} className="text-slate-800 hover:underline">{clinic.phone}</a></div></div>}
        </CardContent></Card>
        <Card className="border-slate-200 shadow-sm"><CardContent className="p-6">
          <div className="flex items-center gap-2 font-semibold text-slate-900 mb-2"><Clock className="w-4 h-4" style={{ color: primary }} /> Clinic timings</div>
          {Object.keys(m.timings || {}).length ? <TimingsList timings={m.timings} />
            : <p className="text-sm text-slate-500">{clinic.status === "open" || !clinic.status ? "Open for appointments" : clinic.status_message || "Booking paused"}</p>}
        </CardContent></Card>
      </div>
    </div>
  );
}
