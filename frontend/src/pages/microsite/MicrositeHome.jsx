import React, { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { publicApi, useMicrositeContext } from "./MicrositeLayout";
import { Card, CardContent } from "../../components/ui/card";
import CustomMicrositeFrame from "../../components/CustomMicrositeFrame";
import {
  Calendar, ShieldCheck, Clock, Heart, ArrowRight, MapPin, Phone,
  Stethoscope, MessageCircle, Mail, Navigation, Quote,
} from "lucide-react";
import {
  fileUrl, shade, SectionHead, Stars, TimingsList, mapEmbedUrl,
  whatsappLink, DEFAULT_SERVICES,
} from "./shared";

export default function MicrositeHome() {
  const { clinic, slug, basePath, primary } = useMicrositeContext();
  const m = clinic.microsite || {};
  const [doctors, setDoctors] = useState([]);
  const openNow = !clinic.status || clinic.status === "open";
  const services = m.services?.length ? m.services : DEFAULT_SERVICES;
  const wa = whatsappLink(clinic);
  const embed = mapEmbedUrl(clinic);

  useEffect(() => {
    if (m.content_mode === "custom" || m.show_doctors === false) return;
    publicApi.get(`/public/clinic/${slug}/doctors`)
      .then(({ data }) => setDoctors(Array.isArray(data) ? data : []))
      .catch(() => setDoctors([]));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [slug]);

  if (m.content_mode === "custom" && (m.custom_html || m.custom_css || m.custom_js)) {
    return (
      <div data-testid="microsite-home-custom" className="overflow-hidden rounded-3xl border border-slate-200 bg-white shadow-sm">
        <CustomMicrositeFrame microsite={m} clinic={clinic} bookingUrl={`${basePath}/book`} />
      </div>
    );
  }

  return (
    <div className="space-y-16" data-testid="microsite-home">
      {/* Hero */}
      <section className="relative overflow-hidden rounded-3xl bg-slate-900 text-white">
        {clinic.banner_file_id && (
          <img src={fileUrl(clinic.banner_file_id)} alt={clinic.name}
            className="absolute inset-0 w-full h-full object-cover" />
        )}
        <div className="absolute inset-0" style={{
          background: clinic.banner_file_id
            ? `linear-gradient(100deg, rgba(15,23,42,0.88) 0%, rgba(15,23,42,0.55) 55%, ${primary}40 100%)`
            : `linear-gradient(120deg, ${primary} 0%, #0f172a 130%)`,
        }} />
        <div className="absolute -top-24 -right-24 w-96 h-96 rounded-full blur-3xl opacity-30 pointer-events-none"
          style={{ background: primary }} />
        <div className="relative p-8 sm:p-12 lg:p-16">
          <span className="inline-flex items-center gap-1.5 text-xs font-semibold px-3 py-1 rounded-full bg-white/10 backdrop-blur ring-1 ring-white/20 mb-4">
            <span className={`relative inline-flex rounded-full h-2 w-2 ${openNow ? "bg-emerald-400" : "bg-amber-400"}`} />
            {openNow ? "Accepting appointments" : "Booking paused"}
          </span>
          <h1 className="text-3xl sm:text-4xl lg:text-5xl font-bold mb-4 max-w-2xl leading-tight" style={{ fontFamily: "Manrope" }}>
            {m.hero_title || clinic.tagline || clinic.name}
          </h1>
          <p className="text-slate-200/90 text-base sm:text-lg max-w-xl">
            {m.hero_subtitle || "Book an appointment online with our doctors in just a few clicks. No phone calls, no waiting on hold."}
          </p>
          <div className="mt-8 flex flex-wrap gap-3">
            <Link to={`${basePath}/book`}
              className="inline-flex items-center gap-2 px-6 py-3 rounded-xl font-semibold shadow-lg hover:-translate-y-0.5 transition-all"
              style={{ backgroundColor: primary }} data-testid="hero-book-btn">
              <Calendar className="w-4 h-4" /> Book an appointment <ArrowRight className="w-4 h-4" />
            </Link>
            {wa && (
              <a href={wa} target="_blank" rel="noreferrer"
                className="inline-flex items-center gap-2 px-6 py-3 rounded-xl bg-white/10 backdrop-blur ring-1 ring-white/25 font-medium hover:bg-white/20">
                <MessageCircle className="w-4 h-4" /> WhatsApp us
              </a>
            )}
            {clinic.phone && (
              <a href={`tel:${clinic.phone.replace(/\s/g, "")}`}
                className="inline-flex items-center gap-2 px-6 py-3 rounded-xl bg-white/10 backdrop-blur ring-1 ring-white/25 font-medium hover:bg-white/20">
                <Phone className="w-4 h-4" /> {clinic.phone}
              </a>
            )}
          </div>
          {(clinic.address || clinic.phone) && (
            <div className="mt-8 flex flex-wrap gap-x-6 gap-y-2 text-sm text-slate-200">
              {clinic.address && <span className="inline-flex items-center gap-1.5"><MapPin className="w-4 h-4" />{clinic.address}</span>}
            </div>
          )}
        </div>
      </section>

      {/* Trust strip */}
      <section className="grid sm:grid-cols-3 gap-5">
        {[
          { icon: Clock, title: "Quick bookings", desc: "Pick a time slot in seconds — no calls needed." },
          { icon: ShieldCheck, title: "Confirmed instantly", desc: "Get a confirmation as soon as you book." },
          { icon: Heart, title: "Care you trust", desc: "Experienced doctors with a focus on patient outcomes." },
        ].map((f) => (
          <Card key={f.title} className="border-slate-200 hover:shadow-lg hover:-translate-y-1 transition-all">
            <CardContent className="p-7">
              <div className="w-12 h-12 rounded-xl flex items-center justify-center mb-4" style={{ backgroundColor: primary, color: "#fff" }}>
                <f.icon className="w-5 h-5" />
              </div>
              <div className="font-semibold text-slate-900 mb-1.5" style={{ fontFamily: "Manrope" }}>{f.title}</div>
              <div className="text-sm text-slate-500 leading-relaxed">{f.desc}</div>
            </CardContent>
          </Card>
        ))}
      </section>

      {/* About */}
      {m.about && (
        <section id="about">
          <SectionHead eyebrow="About us" title={`Welcome to ${clinic.name}`} primary={primary} />
          <div className="grid lg:grid-cols-2 gap-8 items-start">
            <p className="text-slate-600 leading-relaxed whitespace-pre-line">{m.about}</p>
            {m.gallery_file_ids?.[0] && (
              <img src={fileUrl(m.gallery_file_ids[0])} alt={clinic.name}
                className="rounded-3xl w-full h-72 object-cover shadow-md" loading="lazy" />
            )}
          </div>
        </section>
      )}

      {/* Services */}
      {m.show_services !== false && (
        <section id="services">
          <SectionHead eyebrow="What we do" title="Our services" primary={primary}
            sub={`Treatments and care available at ${clinic.name}.`} />
          <div className="grid sm:grid-cols-2 lg:grid-cols-3 gap-4">
            {services.map((s) => (
              <Card key={s.title} className="border-slate-200 shadow-sm hover:shadow-lg hover:-translate-y-1 transition-all">
                <CardContent className="p-6">
                  <div className="w-10 h-10 rounded-lg flex items-center justify-center mb-3" style={{ backgroundColor: primary, color: "white" }}>
                    <Stethoscope className="w-5 h-5" />
                  </div>
                  <div className="flex items-start justify-between gap-2">
                    <div className="font-semibold text-slate-900" style={{ fontFamily: "Manrope" }}>{s.title}</div>
                    {s.price_label && <span className="text-xs font-semibold px-2 py-0.5 rounded-full whitespace-nowrap" style={{ backgroundColor: `${primary}1A`, color: primary }}>{s.price_label}</span>}
                  </div>
                  {s.description && <div className="text-sm text-slate-500 mt-1">{s.description}</div>}
                  <Link to={`${basePath}/book`} className="inline-flex items-center gap-1 text-sm font-medium mt-4 hover:underline" style={{ color: primary }}>
                    Book <ArrowRight className="w-3.5 h-3.5" />
                  </Link>
                </CardContent>
              </Card>
            ))}
          </div>
        </section>
      )}

      {/* Doctors */}
      {m.show_doctors !== false && doctors.length > 0 && (
        <section id="doctors">
          <SectionHead eyebrow="Our team" title="Meet our doctors" primary={primary}
            sub="Pick a doctor and book directly from their profile." />
          <div className="grid sm:grid-cols-2 lg:grid-cols-3 gap-4">
            {doctors.map((d) => (
              <Card key={d.user_id} className="border-slate-200 shadow-sm hover:shadow-lg hover:-translate-y-1 transition-all">
                <CardContent className="p-6">
                  <div className="w-14 h-14 rounded-full flex items-center justify-center text-white font-bold text-xl mb-4 shadow-md"
                    style={{ background: `linear-gradient(135deg, ${primary}, ${shade(primary, -0.15)})` }}>
                    {d.name.replace(/^dr\.?\s*/i, "")[0]?.toUpperCase() || "D"}
                  </div>
                  <div className="font-semibold text-slate-900 text-lg" style={{ fontFamily: "Manrope" }}>{d.name}</div>
                  {(d.specialty || d.qualifications) && (
                    <div className="text-sm text-slate-500 mt-0.5">
                      {[d.specialty, d.qualifications].filter(Boolean).join(" · ")}
                    </div>
                  )}
                  {d.reg_no && <div className="text-xs text-slate-400 mt-1">Reg. {d.reg_no}</div>}
                  <Link to={`${basePath}/book?doctor=${d.user_id}`}
                    className="inline-flex items-center gap-2 text-sm font-medium mt-4 hover:underline" style={{ color: primary }}>
                    Book with {d.name.split(" ").slice(0, 2).join(" ")} <ArrowRight className="w-3.5 h-3.5" />
                  </Link>
                </CardContent>
              </Card>
            ))}
          </div>
        </section>
      )}

      {/* Gallery */}
      {m.show_gallery !== false && m.gallery_file_ids?.length > 0 && (
        <section id="gallery">
          <SectionHead eyebrow="Inside the clinic" title="Gallery" primary={primary} />
          <div className="grid grid-cols-2 lg:grid-cols-4 gap-3">
            {m.gallery_file_ids.map((id, i) => (
              <img key={id} src={fileUrl(id)} alt={`${clinic.name} photo ${i + 1}`} loading="lazy"
                className={`w-full object-cover rounded-2xl shadow-sm hover:shadow-md transition-shadow ${i === 0 ? "col-span-2 row-span-2 h-full min-h-64" : "h-40"}`} />
            ))}
          </div>
        </section>
      )}

      {/* Testimonials — only clinic-entered reviews, never invented */}
      {m.show_testimonials !== false && m.testimonials?.length > 0 && (
        <section id="testimonials">
          <SectionHead eyebrow="Patient stories" title="What patients say" primary={primary} />
          <div className="grid sm:grid-cols-2 lg:grid-cols-3 gap-4">
            {m.testimonials.map((t, i) => (
              <Card key={`${t.name}-${i}`} className="border-slate-200 shadow-sm">
                <CardContent className="p-6">
                  <Quote className="w-6 h-6 mb-3" style={{ color: primary }} />
                  <p className="text-sm text-slate-600 leading-relaxed mb-4">{t.text}</p>
                  <Stars rating={t.rating || 5} primary={primary} />
                  <div className="font-semibold text-slate-900 text-sm mt-2">{t.name}</div>
                </CardContent>
              </Card>
            ))}
          </div>
        </section>
      )}

      {/* Timings + contact + map */}
      <section id="visit">
        <SectionHead eyebrow="Visit us" title="Timings & contact" primary={primary} />
        <div className="grid lg:grid-cols-5 gap-5">
          <Card className="border-slate-200 shadow-sm lg:col-span-2">
            <CardContent className="p-6 space-y-5">
              {m.show_timings !== false && Object.keys(m.timings || {}).length > 0 && (
                <div>
                  <div className="flex items-center gap-2 font-semibold text-slate-900 mb-2">
                    <Clock className="w-4 h-4" style={{ color: primary }} /> Clinic timings
                  </div>
                  <TimingsList timings={m.timings} />
                </div>
              )}
              <div className="space-y-2.5 text-sm">
                {clinic.address && (
                  <div className="flex items-start gap-2 text-slate-600">
                    <MapPin className="w-4 h-4 mt-0.5 flex-shrink-0" style={{ color: primary }} />{clinic.address}
                  </div>
                )}
                {clinic.phone && (
                  <a href={`tel:${clinic.phone.replace(/\s/g, "")}`} className="flex items-center gap-2 text-slate-600 hover:underline">
                    <Phone className="w-4 h-4" style={{ color: primary }} />{clinic.phone}
                  </a>
                )}
                {m.email && (
                  <a href={`mailto:${m.email}`} className="flex items-center gap-2 text-slate-600 hover:underline">
                    <Mail className="w-4 h-4" style={{ color: primary }} />{m.email}
                  </a>
                )}
              </div>
              <div className="flex flex-wrap gap-2 pt-1">
                <Link to={`${basePath}/book`}
                  className="inline-flex items-center gap-2 px-4 py-2.5 rounded-lg text-white text-sm font-semibold"
                  style={{ backgroundColor: primary }}>
                  <Calendar className="w-4 h-4" /> Book appointment
                </Link>
                {wa && (
                  <a href={wa} target="_blank" rel="noreferrer"
                    className="inline-flex items-center gap-2 px-4 py-2.5 rounded-lg text-sm font-semibold border border-slate-200 hover:bg-slate-50">
                    <MessageCircle className="w-4 h-4" style={{ color: primary }} /> WhatsApp
                  </a>
                )}
                {(m.map_url || clinic.address) && (
                  <a href={m.map_url || `https://www.google.com/maps/search/?api=1&query=${encodeURIComponent(clinic.address)}`}
                    target="_blank" rel="noreferrer"
                    className="inline-flex items-center gap-2 px-4 py-2.5 rounded-lg text-sm font-semibold border border-slate-200 hover:bg-slate-50">
                    <Navigation className="w-4 h-4" style={{ color: primary }} /> Directions
                  </a>
                )}
              </div>
            </CardContent>
          </Card>
          {m.show_map !== false && embed && (
            <div className="lg:col-span-3 rounded-3xl overflow-hidden border border-slate-200 shadow-sm min-h-80">
              <iframe title={`Map — ${clinic.name}`} src={embed} className="w-full h-full min-h-80"
                loading="lazy" referrerPolicy="no-referrer-when-downgrade" />
            </div>
          )}
        </div>
      </section>

      {/* CTA band */}
      <section className="relative overflow-hidden rounded-3xl px-8 py-12 sm:px-12 text-center"
        style={{ background: `linear-gradient(120deg, ${primary}, ${shade(primary, -0.2)})` }}>
        <div className="relative">
          <h2 className="text-2xl sm:text-3xl font-bold text-white mb-2" style={{ fontFamily: "Manrope" }}>
            Ready to see a doctor?
          </h2>
          <p className="text-white/80 text-sm sm:text-base mb-6 max-w-md mx-auto">
            Booking takes less than a minute.
          </p>
          <Link to={`${basePath}/book`}
            className="inline-flex items-center gap-2 px-7 py-3 rounded-xl bg-white font-semibold shadow-lg hover:-translate-y-0.5 transition-all"
            style={{ color: primary }} data-testid="cta-band-book-btn">
            <Calendar className="w-4 h-4" /> Book now
          </Link>
        </div>
      </section>
    </div>
  );
}
