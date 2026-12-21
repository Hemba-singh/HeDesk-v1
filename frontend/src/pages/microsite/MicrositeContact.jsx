import React from "react";
import { Link } from "react-router-dom";
import { useMicrositeContext } from "./MicrositeLayout";
import { Card, CardContent } from "../../components/ui/card";
import { MapPin, Phone, Calendar, Mail, MessageCircle, Navigation, Clock } from "lucide-react";
import { TimingsList, mapEmbedUrl, whatsappLink } from "./shared";

export default function MicrositeContact() {
  const { clinic, basePath } = useMicrositeContext();
  const m = clinic.microsite || {};
  const primary = clinic.primary_color || "#2563EB";
  const wa = whatsappLink(clinic);
  const embed = mapEmbedUrl(clinic);
  const row = (Icon, label, node) => (
    <div className="flex items-start gap-3">
      <div className="w-10 h-10 rounded-lg flex items-center justify-center flex-shrink-0" style={{ backgroundColor: `${primary}1A`, color: primary }}>
        <Icon className="w-5 h-5" />
      </div>
      <div><div className="text-xs uppercase tracking-wide font-semibold text-slate-400">{label}</div>{node}</div>
    </div>
  );
  return (
    <div data-testid="microsite-contact">
      <div className="text-xs uppercase tracking-widest font-bold mb-2" style={{ color: primary }}>Get in touch</div>
      <h1 className="text-3xl sm:text-4xl font-bold text-slate-900 mb-2" style={{ fontFamily: "Manrope" }}>Contact us</h1>
      <p className="text-slate-500 mb-8">We&apos;ll get back to you as soon as possible.</p>
      <div className="grid lg:grid-cols-5 gap-5">
        <Card className="border-slate-200 shadow-sm lg:col-span-2"><CardContent className="p-6 sm:p-8 space-y-5">
          {clinic.address && row(MapPin, "Address", <div className="text-slate-800 mt-0.5">{clinic.address}</div>)}
          {clinic.phone && row(Phone, "Phone", <a href={`tel:${clinic.phone}`} className="text-slate-800 mt-0.5 hover:underline block">{clinic.phone}</a>)}
          {m.email && row(Mail, "Email", <a href={`mailto:${m.email}`} className="text-slate-800 mt-0.5 hover:underline block">{m.email}</a>)}
          {Object.keys(m.timings || {}).length > 0 && (
            <div>
              <div className="flex items-center gap-2 font-semibold text-slate-900 mb-2"><Clock className="w-4 h-4" style={{ color: primary }} /> Timings</div>
              <TimingsList timings={m.timings} />
            </div>
          )}
          <div className="flex flex-wrap gap-2 pt-2 border-t border-slate-100">
            <Link to={`${basePath}/book`} className="inline-flex items-center gap-2 px-4 py-2.5 rounded-lg text-white font-medium text-sm" style={{ backgroundColor: primary }}>
              <Calendar className="w-4 h-4" /> Book online
            </Link>
            {wa && <a href={wa} target="_blank" rel="noreferrer" className="inline-flex items-center gap-2 px-4 py-2.5 rounded-lg border border-slate-200 font-medium text-sm"><MessageCircle className="w-4 h-4" style={{ color: primary }} /> WhatsApp</a>}
            {(m.map_url || clinic.address) && (
              <a href={m.map_url || `https://www.google.com/maps/search/?api=1&query=${encodeURIComponent(clinic.address)}`} target="_blank" rel="noreferrer"
                className="inline-flex items-center gap-2 px-4 py-2.5 rounded-lg border border-slate-200 font-medium text-sm">
                <Navigation className="w-4 h-4" style={{ color: primary }} /> Directions
              </a>
            )}
          </div>
        </CardContent></Card>
        {m.show_map !== false && embed && (
          <div className="lg:col-span-3 rounded-3xl overflow-hidden border border-slate-200 shadow-sm min-h-96">
            <iframe title={`Map — ${clinic.name}`} src={embed} className="w-full h-full min-h-96" loading="lazy" referrerPolicy="no-referrer-when-downgrade" />
          </div>
        )}
      </div>
    </div>
  );
}
