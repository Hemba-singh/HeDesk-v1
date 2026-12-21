import React, { useEffect, useState } from "react";
import { Link, useLocation, useParams, useNavigate, Outlet } from "react-router-dom";
import axios from "axios";
import { Stethoscope, MapPin, Phone, Mail, Clock, Calendar, ArrowRight, AlertTriangle, ExternalLink, Menu, X, Navigation } from "lucide-react";
import { Badge } from "../../components/ui/badge";

const BACKEND_URL = process.env.REACT_APP_BACKEND_URL || "";
const publicApi = axios.create({ baseURL: `${BACKEND_URL}/api` });

const NAV = [
  { to: "", label: "Home" },
  { to: "about", label: "About" },
  { to: "doctors", label: "Doctors" },
  { to: "services", label: "Services" },
  { to: "contact", label: "Contact" },
];

export const useMicrositeContext = () => React.useContext(MicrositeCtx);
const MicrositeCtx = React.createContext({ clinic: null, slug: "" });

// Lighten/darken a hex color for subtle accent variants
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

export default function MicrositeLayout({ subdomainSlug }) {
  const params = useParams();
  const slug = subdomainSlug || params.slug;
  const location = useLocation();
  const navigate = useNavigate();
  const [clinic, setClinic] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [menuOpen, setMenuOpen] = useState(false);

  // When rendered from subdomain, base path is "/" not "/c/<slug>"
  const basePath = subdomainSlug ? "" : `/c/${slug}`;
  const homePath = basePath || "/";

  useEffect(() => {
    setLoading(true);
    publicApi.get(`/public/clinic/${slug}`)
      .then(({ data }) => setClinic(data))
      .catch((e) => setError(e.response?.status === 404 ? "not_found" : "error"))
      .finally(() => setLoading(false));
  }, [slug]);

  useEffect(() => { setMenuOpen(false); }, [location.pathname]);

  // SEO: title/meta/OG/canonical + MedicalClinic JSON-LD per clinic.
  useEffect(() => {
    if (!clinic) return undefined;
    const m = clinic.microsite || {};
    const title = m.seo_title || `${clinic.name}${clinic.tagline ? ` — ${clinic.tagline}` : ""} | Book appointment online`;
    const description = m.seo_description || m.hero_subtitle || clinic.tagline
      || `Book an appointment online at ${clinic.name}${clinic.address ? `, ${clinic.address}` : ""}.`;
    const prevTitle = document.title;
    document.title = title;
    const tags = [];
    const setMeta = (attr, key, content) => {
      if (!content) return;
      let el = document.head.querySelector(`meta[${attr}="${key}"]`);
      const created = !el;
      if (!el) { el = document.createElement("meta"); el.setAttribute(attr, key); document.head.appendChild(el); }
      const prev = el.getAttribute("content");
      el.setAttribute("content", content);
      tags.push({ el, created, prev });
    };
    setMeta("name", "description", description);
    setMeta("property", "og:title", title);
    setMeta("property", "og:description", description);
    setMeta("property", "og:type", "website");
    if (clinic.banner_file_id || clinic.logo_file_id) {
      setMeta("property", "og:image", `${BACKEND_URL}/api/public/files/${clinic.banner_file_id || clinic.logo_file_id}`);
    }
    const canonical = document.createElement("link");
    canonical.rel = "canonical";
    canonical.href = window.location.href.split("?")[0];
    document.head.appendChild(canonical);
    const ld = document.createElement("script");
    ld.type = "application/ld+json";
    ld.textContent = JSON.stringify({
      "@context": "https://schema.org",
      "@type": "MedicalClinic",
      name: clinic.name,
      description,
      url: window.location.href.split("?")[0],
      ...(clinic.phone ? { telephone: clinic.phone } : {}),
      ...(m.email ? { email: m.email } : {}),
      ...(clinic.address ? { address: { "@type": "PostalAddress", streetAddress: clinic.address } } : {}),
      ...(Object.keys(m.timings || {}).length ? {
        openingHoursSpecification: Object.entries(m.timings).map(([day, hours]) => ({
          "@type": "OpeningHoursSpecification",
          dayOfWeek: day[0].toUpperCase() + day.slice(1),
          description: hours,
        })),
      } : {}),
      sameAs: [m.instagram_url, m.facebook_url].filter(Boolean),
    });
    document.head.appendChild(ld);
    return () => {
      document.title = prevTitle;
      tags.forEach(({ el, created, prev }) => {
        if (created) el.remove(); else if (prev != null) el.setAttribute("content", prev);
      });
      canonical.remove();
      ld.remove();
    };
  }, [clinic]);

  if (loading) {
    return (
      <div className="min-h-screen flex items-center justify-center bg-slate-50">
        <div className="flex flex-col items-center gap-3">
          <div className="w-8 h-8 rounded-full border-2 border-slate-200 border-t-slate-400 animate-spin" />
          <span className="text-sm text-slate-400">Loading…</span>
        </div>
      </div>
    );
  }
  if (error === "not_found") {
    return (
      <div className="min-h-screen flex items-center justify-center p-6 bg-slate-50">
        <div className="text-center max-w-md bg-white rounded-2xl shadow-sm border border-slate-100 p-10">
          <div className="w-14 h-14 rounded-full bg-slate-100 flex items-center justify-center mx-auto mb-4">
            <Stethoscope className="w-7 h-7 text-slate-400" />
          </div>
          <h1 className="text-2xl font-bold text-slate-800 mb-2" style={{ fontFamily: "Manrope" }}>Clinic not found</h1>
          <p className="text-slate-500 text-sm">The link you followed does not match any clinic on HeDesk.</p>
        </div>
      </div>
    );
  }

  const primary = clinic.primary_color || "#2563EB";
  const primaryDark = shade(primary, -0.15);
  const primaryLight = shade(primary, 0.92);
  const sub = location.pathname.replace(homePath === "/" ? "" : homePath, "").replace(/^\//, "") || "";

  const linkFor = (n) => `${basePath}${n.to ? "/" + n.to : "/"}`.replace(/\/+$/, basePath ? "" : "/");

  return (
    <MicrositeCtx.Provider value={{ clinic, slug, basePath, homePath, primary }}>
      <div className="min-h-screen bg-slate-50 flex flex-col" data-testid="microsite-root" style={{ "--primary": primary }}>
        {/* Header */}
        <header className="bg-white/90 backdrop-blur border-b border-slate-200/80 sticky top-0 z-30 shadow-[0_1px_3px_rgba(0,0,0,0.03)]">
          <div className="max-w-6xl mx-auto px-4 py-3 flex items-center justify-between gap-4">
            <Link to={homePath} className="flex items-center gap-3 min-w-0" data-testid="microsite-home-link">
              {clinic.logo_file_id ? (
                <img
                  src={`${BACKEND_URL}/api/public/files/${clinic.logo_file_id}`}
                  alt={clinic.name}
                  className="w-11 h-11 rounded-xl object-cover ring-1 ring-slate-200 shadow-sm"
                />
              ) : (
                <div
                  className="w-11 h-11 rounded-xl flex items-center justify-center text-white font-bold text-lg shadow-sm"
                  style={{ backgroundColor: `linear-gradient(135deg, ${primary}, ${primaryDark})`, background: `linear-gradient(135deg, ${primary}, ${primaryDark})` }}
                >
                  {clinic.name?.[0]?.toUpperCase() || "C"}
                </div>
              )}
              <div className="min-w-0">
                <div className="font-bold text-slate-900 leading-tight truncate" style={{ fontFamily: "Manrope" }}>{clinic.name}</div>
                {clinic.tagline && <div className="text-xs text-slate-500 truncate">{clinic.tagline}</div>}
              </div>
            </Link>
            <nav className="hidden md:flex items-center gap-1">
              {NAV.map((n) => {
                const active = sub === n.to;
                return (
                  <Link
                    key={n.to || "home"}
                    to={linkFor(n)}
                    className={`relative px-3.5 py-2 rounded-lg text-sm font-medium transition-colors ${active ? "text-white" : "text-slate-600 hover:text-slate-900 hover:bg-slate-100"}`}
                    style={active ? { backgroundColor: primary } : {}}
                    data-testid={`microsite-nav-${n.to || "home"}`}
                  >
                    {n.label}
                  </Link>
                );
              })}
            </nav>
            <div className="flex items-center gap-2">
              <button
                onClick={() => navigate(`${basePath}/book`)}
                className="hidden sm:inline-flex items-center gap-1.5 text-white text-sm font-semibold px-4 py-2 rounded-lg shadow-sm hover:shadow-md hover:brightness-110 transition-all"
                style={{ backgroundColor: primary }}
                data-testid="microsite-book-cta"
              >
                <Calendar className="w-4 h-4" />
                Book appointment
              </button>
              <button
                className="md:hidden p-2 rounded-lg text-slate-600 hover:bg-slate-100 transition-colors"
                onClick={() => setMenuOpen((v) => !v)}
                aria-label="Toggle menu"
                data-testid="microsite-menu-toggle"
              >
                {menuOpen ? <X className="w-5 h-5" /> : <Menu className="w-5 h-5" />}
              </button>
            </div>
          </div>
          {/* Mobile dropdown menu */}
          {menuOpen && (
            <div className="md:hidden border-t border-slate-100 bg-white px-3 py-2 space-y-0.5 shadow-lg" data-testid="microsite-mobile-menu">
              {NAV.map((n) => {
                const active = sub === n.to;
                return (
                  <Link
                    key={n.to || "home"}
                    to={linkFor(n)}
                    className={`block px-3 py-2.5 rounded-lg text-sm font-medium transition-colors ${active ? "text-white" : "text-slate-700 hover:bg-slate-50"}`}
                    style={active ? { backgroundColor: primary } : {}}
                  >
                    {n.label}
                  </Link>
                );
              })}
              <button
                onClick={() => { setMenuOpen(false); navigate(`${basePath}/book`); }}
                className="w-full mt-1.5 inline-flex items-center justify-center gap-1.5 text-white text-sm font-semibold px-4 py-2.5 rounded-lg"
                style={{ backgroundColor: primary }}
              >
                <Calendar className="w-4 h-4" />
                Book appointment
              </button>
            </div>
          )}
        </header>

        {clinic.status && clinic.status !== "open" && (
          <div
            className="border-b"
            style={{ backgroundColor: primaryLight, borderColor: shade(primary, 0.8) }}
            data-testid="microsite-closure-banner"
          >
            <div className="max-w-6xl mx-auto px-4 py-2.5 text-sm flex items-start gap-2" style={{ color: primaryDark }}>
              <AlertTriangle className="w-4 h-4 mt-0.5 flex-shrink-0" />
              <div>
                <span className="font-semibold uppercase mr-1">{clinic.status}:</span>
                {clinic.status_message || `Online booking is paused${clinic.status_until ? " until " + clinic.status_until : ""}.`}
              </div>
            </div>
          </div>
        )}

        <main className="flex-1 w-full max-w-6xl mx-auto px-4 py-8">
          <Outlet />
        </main>

        {/* Footer */}
        <footer className="bg-slate-900 text-slate-400 mt-16">
          <div className="max-w-6xl mx-auto px-4 py-12 grid gap-10 sm:grid-cols-2 lg:grid-cols-4">
            <div className="sm:col-span-2">
              <div className="flex items-center gap-3">
                {clinic.logo_file_id ? (
                  <img
                    src={`${BACKEND_URL}/api/public/files/${clinic.logo_file_id}`}
                    alt=""
                    className="w-9 h-9 rounded-lg object-cover ring-1 ring-white/10"
                  />
                ) : (
                  <div className="w-9 h-9 rounded-lg flex items-center justify-center text-white font-bold" style={{ backgroundColor: primary }}>
                    {clinic.name?.[0]?.toUpperCase() || "C"}
                  </div>
                )}
                <div className="font-bold text-white text-lg" style={{ fontFamily: "Manrope" }}>{clinic.name}</div>
              </div>
              {clinic.tagline && <p className="text-sm mt-3 text-slate-400 max-w-sm">{clinic.tagline}</p>}
            </div>
            <div>
              <div className="text-xs font-semibold uppercase tracking-wider text-slate-500 mb-3">Quick links</div>
              <ul className="space-y-1.5 text-sm">
                {NAV.map((n) => (
                  <li key={n.to || "home"}>
                    <Link to={linkFor(n)} className="hover:text-white transition-colors">{n.label}</Link>
                  </li>
                ))}
                <li><Link to={`${basePath}/book`} className="hover:text-white transition-colors" style={{ color: primary }}>Book appointment</Link></li>
              </ul>
            </div>
            <div>
              <div className="text-xs font-semibold uppercase tracking-wider text-slate-500 mb-3">Contact</div>
              <ul className="space-y-2.5 text-sm">
                {clinic.address && (
                  <li className="flex items-start gap-2">
                    <MapPin className="w-4 h-4 mt-0.5 flex-shrink-0" style={{ color: primary }} />
                    <span>{clinic.address}</span>
                  </li>
                )}
                {clinic.phone && (
                  <li className="flex items-center gap-2">
                    <Phone className="w-4 h-4 flex-shrink-0" style={{ color: primary }} />
                    <a href={`tel:${clinic.phone.replace(/\s/g, "")}`} className="hover:text-white transition-colors">{clinic.phone}</a>
                  </li>
                )}
                {clinic.microsite?.email && (
                  <li className="flex items-center gap-2">
                    <Mail className="w-4 h-4 flex-shrink-0" style={{ color: primary }} />
                    <a href={`mailto:${clinic.microsite.email}`} className="hover:text-white transition-colors">{clinic.microsite.email}</a>
                  </li>
                )}
                {clinic.microsite?.instagram_url && (
                  <li><a href={clinic.microsite.instagram_url} target="_blank" rel="noreferrer" className="hover:text-white transition-colors">Instagram</a></li>
                )}
                {clinic.microsite?.facebook_url && (
                  <li><a href={clinic.microsite.facebook_url} target="_blank" rel="noreferrer" className="hover:text-white transition-colors">Facebook</a></li>
                )}
              </ul>
            </div>
          </div>
          <div className="border-t border-white/10">
            <div className="max-w-6xl mx-auto px-4 py-4 flex flex-col sm:flex-row items-center justify-between gap-2 text-xs">
              <span>© {new Date().getFullYear()} {clinic.name}. All rights reserved.</span>
              <span className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full bg-white/5 ring-1 ring-white/10">
                Powered by <a className="text-white font-semibold inline-flex items-center gap-0.5" href="https://hedesk.help" target="_blank" rel="noreferrer">HeDesk <ExternalLink className="w-3 h-3" /></a>
              </span>
            </div>
          </div>
        </footer>
      </div>
    </MicrositeCtx.Provider>
  );
}

export { publicApi };
