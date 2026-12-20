import React from "react";
import { Link } from "react-router-dom";
import { useMicrositeContext } from "./MicrositeLayout";
import { Card, CardContent } from "../../components/ui/card";
import { Calendar, ShieldCheck, Clock, Heart, ArrowRight, MapPin, Phone, Star } from "lucide-react";

const BACKEND_URL = process.env.REACT_APP_BACKEND_URL || "";

export default function MicrositeHome() {
  const { clinic, slug, basePath, primary } = useMicrositeContext();
  const tagline = clinic.tagline || "Quality care, close to home.";
  const openNow = !clinic.status || clinic.status === "open";

  return (
    <div className="space-y-14" data-testid="microsite-home">
      {/* Hero */}
      <section className="relative overflow-hidden rounded-3xl bg-slate-900 text-white">
        {clinic.banner_file_id ? (
          <img
            src={`${BACKEND_URL}/api/public/files/${clinic.banner_file_id}`}
            alt=""
            className="absolute inset-0 w-full h-full object-cover"
          />
        ) : null}
        {/* Gradient overlays: brand tint + legibility scrim */}
        <div
          className="absolute inset-0"
          style={{
            background: clinic.banner_file_id
              ? `linear-gradient(100deg, rgba(15,23,42,0.88) 0%, rgba(15,23,42,0.55) 55%, ${primary}40 100%)`
              : `linear-gradient(120deg, ${primary} 0%, #0f172a 130%)`,
          }}
        />
        {/* Accent glow */}
        <div
          className="absolute -top-24 -right-24 w-96 h-96 rounded-full blur-3xl opacity-30 pointer-events-none"
          style={{ background: primary }}
        />
        <div className="relative p-8 sm:p-12 lg:p-16">
          <div className="flex items-center gap-2 mb-4">
            <span
              className="inline-flex items-center gap-1.5 text-xs font-semibold px-3 py-1 rounded-full bg-white/10 backdrop-blur ring-1 ring-white/20"
              data-testid="hero-clinic-badge"
            >
              <span className="relative flex h-2 w-2">
                <span className={`absolute inline-flex h-full w-full rounded-full opacity-75 ${openNow ? "animate-ping bg-emerald-400" : "bg-amber-400"}`} />
                <span className={`relative inline-flex rounded-full h-2 w-2 ${openNow ? "bg-emerald-400" : "bg-amber-400"}`} />
              </span>
              {openNow ? "Accepting appointments" : "Booking paused"}
            </span>
          </div>
          <h1 className="text-3xl sm:text-4xl lg:text-5xl font-bold mb-4 max-w-2xl leading-tight" style={{ fontFamily: "Manrope" }}>
            {tagline}
          </h1>
          <p className="text-slate-200/90 text-base sm:text-lg max-w-xl">
            Book an appointment online with our doctors in just a few clicks.
            No phone calls, no waiting on hold.
          </p>
          <div className="mt-8 flex flex-wrap gap-3">
            <Link
              to={`${basePath}/book`}
              className="inline-flex items-center gap-2 px-6 py-3 rounded-xl font-semibold shadow-lg hover:shadow-xl hover:-translate-y-0.5 transition-all"
              style={{ backgroundColor: primary }}
              data-testid="hero-book-btn"
            >
              <Calendar className="w-4 h-4" /> Book an appointment <ArrowRight className="w-4 h-4" />
            </Link>
            <Link
              to={`${basePath}/doctors`}
              className="inline-flex items-center gap-2 px-6 py-3 rounded-xl bg-white/10 backdrop-blur ring-1 ring-white/25 text-white font-medium hover:bg-white/20 transition-colors"
            >
              Meet our doctors
            </Link>
          </div>
        </div>
      </section>

      {/* Trust strip */}
      {(clinic.address || clinic.phone) && (
        <section className="grid sm:grid-cols-2 gap-4">
          {clinic.address && (
            <div className="flex items-center gap-4 rounded-2xl bg-white border border-slate-100 shadow-sm px-5 py-4">
              <div className="w-10 h-10 rounded-xl flex items-center justify-center flex-shrink-0" style={{ backgroundColor: `${primary}1A`, color: primary }}>
                <MapPin className="w-5 h-5" />
              </div>
              <div className="min-w-0">
                <div className="text-xs uppercase tracking-wide text-slate-400 font-semibold">Visit us</div>
                <div className="text-sm text-slate-700 truncate">{clinic.address}</div>
              </div>
            </div>
          )}
          {clinic.phone && (
            <div className="flex items-center gap-4 rounded-2xl bg-white border border-slate-100 shadow-sm px-5 py-4">
              <div className="w-10 h-10 rounded-xl flex items-center justify-center flex-shrink-0" style={{ backgroundColor: `${primary}1A`, color: primary }}>
                <Phone className="w-5 h-5" />
              </div>
              <div className="min-w-0">
                <div className="text-xs uppercase tracking-wide text-slate-400 font-semibold">Call us</div>
                <a href={`tel:${clinic.phone.replace(/\s/g, "")}`} className="text-sm text-slate-700 hover:underline">{clinic.phone}</a>
              </div>
            </div>
          )}
        </section>
      )}

      {/* Feature triplet */}
      <section>
        <div className="grid sm:grid-cols-3 gap-5">
          {[
            { icon: Clock, title: "Quick bookings", desc: "Pick a time slot in seconds — no calls needed." },
            { icon: ShieldCheck, title: "Confirmed instantly", desc: "Get an SMS confirmation as soon as you book." },
            { icon: Heart, title: "Care you trust", desc: "Experienced doctors with a focus on patient outcomes." },
          ].map((f) => (
            <Card key={f.title} className="border-slate-200 hover:shadow-lg hover:-translate-y-1 transition-all duration-200">
              <CardContent className="p-7">
                <div className="w-12 h-12 rounded-xl flex items-center justify-center mb-4 shadow-sm" style={{ backgroundColor: primary, color: "#fff" }}>
                  <f.icon className="w-5.5 h-5.5" />
                </div>
                <div className="font-semibold text-slate-900 mb-1.5 text-[15px]" style={{ fontFamily: "Manrope" }}>{f.title}</div>
                <div className="text-sm text-slate-500 leading-relaxed">{f.desc}</div>
              </CardContent>
            </Card>
          ))}
        </div>
      </section>

      {/* CTA band */}
      <section className="relative overflow-hidden rounded-3xl px-8 py-12 sm:px-12 text-center" style={{ background: `linear-gradient(120deg, ${primary}, ${shade(primary, -0.2)})` }}>
        <div className="absolute -bottom-16 -left-16 w-64 h-64 rounded-full bg-white/10 blur-2xl pointer-events-none" />
        <div className="relative">
          <h2 className="text-2xl sm:text-3xl font-bold text-white mb-2" style={{ fontFamily: "Manrope" }}>
            Ready to see a doctor?
          </h2>
          <p className="text-white/80 text-sm sm:text-base mb-6 max-w-md mx-auto">
            Same-day slots are available. Booking takes less than a minute.
          </p>
          <Link
            to={`${basePath}/book`}
            className="inline-flex items-center gap-2 px-7 py-3 rounded-xl bg-white font-semibold shadow-lg hover:shadow-xl hover:-translate-y-0.5 transition-all"
            style={{ color: primary }}
            data-testid="cta-band-book-btn"
          >
            <Calendar className="w-4 h-4" /> Book now
          </Link>
        </div>
      </section>
    </div>
  );
}

function shade(hex, pct) {
  try {
    const n = parseInt(hex.slice(1), 16);
    const clamp = (v) => Math.max(0, Math.min(255, Math.round(v)));
    const r = clamp(((n >> 16) & 255) + 255 * pct);
    const g = clamp(((n >> 8) & 255) + 255 * pct);
    const b = clamp((n & 255) + 255 * pct);
    return `#${((1 << 24) + (r << 16) + (g << 8) + b).toString(16).slice(1)}`;
  } catch {
    return hex;
  }
}
