import React, { useState, useEffect, useRef } from "react";
import { Link } from "react-router-dom";
import { motion } from "framer-motion";
import {
  Calendar, Users, Receipt, FileText, MessageCircle, Globe,
  BarChart3, ShieldCheck, Check, ChevronRight, ChevronDown, Menu, X, Pill, BedDouble, TrendingDown, TrendingUp,
} from "lucide-react";
import PageMeta from "../components/PageMeta";

/* HeDesk landing — style reference: framed rounded hero panel on grey,
   floating white pill nav, orange-red accent, Inter + serif italic
   accent word, cream dashboard tray with white cards, pill CTAs with
   circle arrows. Original HeDesk content/implementation throughout.
   Forced light scheme: contrast guaranteed in dark-mode browsers. */

const LANDING_JSON_LD = {
  "@context": "https://schema.org",
  "@graph": [
    {
      "@type": "Organization",
      "@id": "https://hedesk.help/#organization",
      name: "HeDesk",
      url: "https://hedesk.help/",
      logo: "https://hedesk.help/logo512.png",
      contactPoint: { "@type": "ContactPoint", email: "hello@hedesk.help", contactType: "customer support", areaServed: "IN" },
    },
    {
      "@type": "SoftwareApplication",
      name: "HeDesk",
      applicationCategory: "BusinessApplication",
      operatingSystem: "Web",
      url: "https://hedesk.help/",
      description: "Clinic management software for Indian doctors with appointments, patient records, billing and prescriptions.",
      offers: { "@type": "Offer", price: "699", priceCurrency: "INR" },
      provider: { "@id": "https://hedesk.help/#organization" },
    },
  ],
};

const CSS = `
  @import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&family=Instrument+Serif:ital@0;1&display=swap');
  .cvx { color-scheme: light; font-family:"Inter",system-ui,sans-serif; background:#EDEDED; color:#171717;
         -webkit-font-smoothing:antialiased; padding:12px; }
  @media(min-width:640px){ .cvx{ padding:16px; } }
  .cvx em { font-family:"Instrument Serif",Georgia,serif; font-style:italic; font-weight:400; }
  .cvx-hero { position:relative; overflow:hidden; background:#D9D9D9; }
  .cvx-blob { position:absolute; border-radius:50%; filter:blur(70px); opacity:.75; pointer-events:none; }
  @keyframes cvxdrift { 0%{transform:translate(0,0) scale(1)} 50%{transform:translate(60px,-40px) scale(1.15)} 100%{transform:translate(0,0) scale(1)} }
  .cvx-blob{ animation:cvxdrift 18s ease-in-out infinite; }
  @media (prefers-reduced-motion: reduce){ .cvx-blob{ animation:none; } }
  .cvx-pillnav { background:#fff; border:1px solid #E5E5E5; border-radius:999px; box-shadow:0 1px 2px rgba(0,0,0,.05);
                 padding:8px; width:100%; max-width:760px; margin:0 auto; display:flex; align-items:center; position:relative; z-index:30; }
  .cvx-link { color:#171717; text-decoration:none; font-size:14px; font-weight:500; display:inline-flex; align-items:center; gap:6px; }
  .cvx-link:hover{ color:#EF4D23; }
  .cvx-dot { width:5px;height:5px;border-radius:50%;background:#EF4D23; display:inline-block; }
  .cvx-btn-orange { background:#EF4D23; color:#fff; border-radius:999px; font-size:13px; font-weight:600;
                    padding:6px 6px 6px 16px; display:inline-flex; align-items:center; gap:8px; text-decoration:none; white-space:nowrap; }
  .cvx-btn-orange:hover{ background:#D93F18; }
  .cvx-btn-dark { background:#0B0F1A; color:#fff; border-radius:999px; padding:10px 10px 10px 28px; font-size:15px; font-weight:500;
                  display:inline-flex; align-items:center; gap:14px; text-decoration:none; }
  .cvx-btn-dark:hover{ background:#1B2338; }
  .cvx-btn-white { background:#fff; color:#171717; border:1px solid #E5E5E5; border-radius:999px; padding:14px 28px;
                   font-size:15px; font-weight:500; display:inline-flex; align-items:center; gap:8px; text-decoration:none; }
  .cvx-circ { width:26px;height:26px;border-radius:50%;background:rgba(255,255,255,.18);display:flex;align-items:center;justify-content:center;flex-shrink:0; }
  .cvx-badge { display:inline-flex;align-items:center;gap:8px;background:#fff;border-radius:999px;padding:7px 16px;
               box-shadow:0 1px 2px rgba(0,0,0,.06);font-size:13px;font-weight:500; }
  .cvx-h1 { margin:20px auto 0; max-width:56rem; font-size:clamp(36px,8vw,72px); line-height:1.05; font-weight:500; letter-spacing:-.02em; } @media(min-width:640px){.cvx-h1{margin-top:24px}}
  .cvx-h2 { font-size:clamp(32px,5vw,54px); line-height:1.08; font-weight:500; letter-spacing:-.025em; margin:18px 0 0; }
  .cvx-sub { color:#404040; font-size:clamp(15px,2.4vw,18px); line-height:1.6; }
  .cvx-tray { background:#F5F2EE; border-radius:24px; padding:16px; width:100%; max-width:880px; margin:0 auto; }
  @media(min-width:640px){ .cvx-tray{ padding:24px; } }
  .cvx-card { background:#fff; border-radius:16px; padding:20px; text-align:left; }
  .cvx-panel { background:#F5F2EE; border-radius:24px; padding:clamp(28px,5vw,64px); margin-top:16px; }
  .cvx-panel-white { background:#fff; border-radius:24px; padding:clamp(28px,5vw,64px); margin-top:16px; }
  .cvx-feat { background:#fff; border-radius:16px; padding:26px; }
  .cvx-feat:hover{ box-shadow:0 12px 32px rgba(0,0,0,.07); }
  .cvx-icon { width:44px;height:44px;border-radius:12px;background:#FFF1EC;color:#EF4D23;display:flex;align-items:center;justify-content:center; }
  .cvx-tag { display:inline-flex;align-items:center;gap:6px;border-radius:999px;padding:3px 10px;font-size:11px;font-weight:600; }
  .cvx-price { background:#fff; border-radius:20px; padding:32px; display:flex; flex-direction:column; }
  .cvx-footer a{ color:#525252; text-decoration:none; font-size:14px; }
  .cvx-footer a:hover{ color:#EF4D23; }
`;

const fade = { initial: { opacity: 0, y: 24 }, whileInView: { opacity: 1, y: 0 }, viewport: { once: true, margin: "-60px" }, transition: { duration: 0.6, ease: [0.22, 1, 0.36, 1] } };

const QUEUE = [
  ["Token 1", "Consultation", "In room", "#EF4D23", "#FFF1EC"],
  ["Token 2", "Follow-up visit", "Waiting", "#525252", "#F5F5F5"],
  ["Token 3", "New patient", "Waiting", "#525252", "#F5F5F5"],
];

const FEATURES = [
  [Calendar, "Appointments & queue", "Book visits, run the waiting queue with tokens, and see the whole day at a glance."],
  [Users, "Patients & history", "Find any patient in seconds — visits, prescriptions and payments in one record."],
  [FileText, "Prescriptions on your letterhead", "Upload your clinic letterhead once. Prescriptions print clean, exactly in your design."],
  [Receipt, "Billing & UPI payment", "Invoices in seconds. Patients pay straight to your clinic's own UPI ID from the invoice link."],
  [MessageCircle, "WhatsApp sharing", "Share invoices and prescription PDFs with patients on WhatsApp, from the system."],
  [Pill, "Pharmacy & packages", "Stock, loose medicines and treatment packages — Pro plan, all branches included."],
  [BedDouble, "Hospital modules", "OPD, IPD, emergency, lab, radiology, nursing, OT and more on the Hospital plan."],
  [Globe, "Your clinic microsite", "Every clinic gets its own page at yourname.hedesk.help to share with patients."],
  [BarChart3, "Reports that matter", "Collections, visits and dues — simple reports, no spreadsheet work."],
];

const PLANS = [
  { name: "Basic", monthly: "₹699", annual: "₹6,990/year · 2 months free", desc: "For a single clinic getting organised.", dark: false,
    points: ["1 branch, 1 doctor", "Appointments, queue & patients", "Billing with your own UPI", "Prescriptions on your letterhead", "Clinic microsite"] },
  { name: "Pro", monthly: "₹899", annual: "₹8,990/year · 2 months free", desc: "For growing clinics. All branches, not per branch.", dark: true, badge: "RECOMMENDED",
    points: ["All branches included", "Multi-doctor & team roles", "Pharmacy & packages", "Recall & follow-ups", "Custom microsite & analytics"] },
  { name: "Hospital", monthly: "₹1,399", annual: "₹13,990/year · 2 months free", desc: "Everything in Pro, plus hospital modules.", dark: false,
    points: ["OPD, IPD & emergency", "Lab, radiology & pharmacy", "Nursing, OT & inventory", "Insurance & audit", "Role-based access"] },
];


function Gauge({ value, color = "#ef4d23", showLabels, min, max }) {
  const active = Math.round((value / 100) * 40);
  const ticks = Array.from({ length: 40 }, (_, i) => {
    const a = Math.PI + (i / 39) * Math.PI;
    const r1 = 70, r2 = 80;
    return <line key={i} x1={100 + r1 * Math.cos(a)} y1={100 + r1 * Math.sin(a)}
      x2={100 + r2 * Math.cos(a)} y2={100 + r2 * Math.sin(a)}
      stroke={i < active ? color : "#d4d4d8"} strokeWidth="2.5" strokeLinecap="round" />;
  });
  return (
    <div>
      <svg viewBox="0 0 200 120" style={{ width: "100%", maxWidth: 260, display: "block", margin: "0 auto" }}>
        {ticks}
        <text x="100" y="105" textAnchor="middle" fontSize="22" fontWeight="600" fill="#171717">{value}%</text>
      </svg>
      {showLabels && (
        <div style={{ display: "flex", justifyContent: "space-between", fontSize: 11, color: "#737373", maxWidth: 260, margin: "0 auto" }}>
          <span>{min}</span><span>{max}</span>
        </div>
      )}
    </div>
  );
}

const Toggle = ({ a, b }) => (
  <div style={{ display: "flex", background: "#F5F5F5", borderRadius: 999, padding: 4, marginTop: 14 }}>
    <span style={{ flex: 1, textAlign: "center", background: "#fff", borderRadius: 999, padding: "6px 8px", fontSize: 12, fontWeight: 600, boxShadow: "0 1px 2px rgba(0,0,0,.08)" }}>{a}</span>
    <span style={{ flex: 1, textAlign: "center", padding: "6px 8px", fontSize: 12, color: "#737373" }}>{b}</span>
  </div>
);

export default function Landing() {
  const [open, setOpen] = useState(false);
  const videoRef = useRef(null);
  useEffect(() => {
    const v = videoRef.current;
    if (!v) return;
    v.muted = true; v.defaultMuted = true;
    const tryPlay = () => { const p = v.play(); if (p && p.catch) p.catch(() => {}); };
    tryPlay();
    v.addEventListener("canplay", tryPlay);
    const onVis = () => { if (!document.hidden) tryPlay(); };
    document.addEventListener("visibilitychange", onVis);
    return () => { v.removeEventListener("canplay", tryPlay); document.removeEventListener("visibilitychange", onVis); };
  }, []);
  const links = [["Features", "#features"], ["Pricing", "#pricing"], ["About", "#how"]];

  return (
    <div className="cvx min-h-screen w-full">
      <PageMeta title="HeDesk — Clinic Management Software for Indian Doctors"
        description="Appointments, patients, billing, prescriptions and WhatsApp sharing for clinics and hospitals. Plans from ₹699/month, 14-day free trial, no card required."
        jsonLd={LANDING_JSON_LD} />
      <style>{CSS}</style>

      {/* HERO — exact Convix specs, HeDesk content */}
      <section className="cvx-hero relative w-full h-[calc(100vh-24px)] sm:h-[calc(100vh-32px)] overflow-hidden bg-[#d9d9d9] rounded-2xl sm:rounded-3xl">
        <video ref={videoRef} className="absolute inset-0 w-full h-full object-cover pointer-events-none"
          src="https://www.hembas.site/hedesk-hero.mp4" poster="https://www.hembas.site/hedesk-hero-poster.jpg"
          autoPlay loop muted playsInline preload="auto" fetchPriority="high"
          disableRemotePlayback disablePictureInPicture controls={false}
          {...{ "webkit-playsinline": "true", "x5-playsinline": "true" }} />
        <div className="absolute inset-0 bg-white/10" />
        <div className="relative z-10">
          <div className="flex justify-center pt-4 sm:pt-6 px-3 sm:px-4">
            <div className="cvx-pillnav">
              <Link to="/" style={{ textDecoration: "none", color: "#171717", fontWeight: 700, fontSize: 19, letterSpacing: "-.03em", paddingLeft: 10, flexShrink: 0 }}>
                HeDesk<span style={{ color: "#EF4D23" }}>.</span>
              </Link>
              <nav className="hidden md:flex" style={{ gap: 24, marginLeft: 30, alignItems: "center" }}>
                <a href="#top" className="cvx-link"><span style={{ width: 6, height: 6, borderRadius: "50%", background: "#171717", display: "inline-block" }} />Home</a>
                {links.map(([l, h]) => <a key={h} href={h} className="cvx-link">{l}</a>)}
              </nav>
              <div style={{ marginLeft: "auto", display: "flex", alignItems: "center", gap: 10 }}>
                <Link to="/login" className="cvx-link hidden sm:inline-flex">Sign in</Link>
                <Link to="/signup" className="cvx-btn-orange">
                  <span className="hidden sm:inline">Start free trial</span><span className="sm:hidden">Free trial</span>
                  <span className="cvx-circ" style={{ width: 22, height: 22, background: "rgba(255,255,255,.2)" }}><ChevronRight size={14} /></span>
                </Link>
                <button className="md:hidden" aria-label="Menu" onClick={() => setOpen(!open)}
                  style={{ background: "none", border: 0, cursor: "pointer", padding: 6, color: "#171717" }}>
                  {open ? <X size={22} /> : <Menu size={22} />}
                </button>
              </div>
              {open && (
                <div className="md:hidden" style={{ position: "absolute", top: "100%", left: 8, right: 8, marginTop: 8, background: "#fff",
                  borderRadius: 16, boxShadow: "0 12px 32px rgba(0,0,0,.12)", border: "1px solid #E5E5E5", padding: 12, zIndex: 20, display: "flex", flexDirection: "column" }}>
                  <a href="#top" onClick={() => setOpen(false)} className="cvx-link" style={{ padding: "11px 12px", fontSize: 15 }}>Home</a>
                  {links.map(([l, h]) => (
                    <a key={h} href={h} onClick={() => setOpen(false)} className="cvx-link" style={{ padding: "11px 12px", fontSize: 15 }}>{l}</a>
                  ))}
                  <Link to="/login" onClick={() => setOpen(false)} className="cvx-link" style={{ padding: "11px 12px", fontSize: 15 }}>Sign in</Link>
                </div>
              )}
            </div>
          </div>

          <div id="top" className="flex flex-col items-center px-4 pt-10 sm:pt-16 pb-8 sm:pb-12 text-center">
            <span className="cvx-badge"><span className="cvx-dot" />HeDesk — Clinic &amp; Hospital Software</span>
            <h1 className="cvx-h1">Run your clinic.<br /><em>Stop the paperwork.</em></h1>
            <p className="px-2" style={{ marginTop: 16, color: "#404040", fontSize: "clamp(13px,3.5vw,16px)", maxWidth: 640, lineHeight: 1.6 }}>
              Appointments, patients, billing and prescriptions in one simple system — from ₹699/month.
            </p>
            <Link to="/signup" className="cvx-btn-dark" style={{ marginTop: 28, fontSize: 14, padding: "8px 8px 8px 26px", gap: 12 }}>
              Start free trial
              <span className="cvx-circ" style={{ width: 26, height: 26, background: "rgba(255,255,255,.15)" }}><ChevronRight size={16} /></span>
            </Link>
            <p style={{ marginTop: 14, fontSize: 13, color: "#404040" }}>14-day free trial · No card required</p>
          </div>

          {/* DASHBOARD PREVIEW — bleeds off hero bottom */}
          <div className="px-3 sm:px-4">
            <div className="cvx-tray">
              <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3" style={{ gap: 14 }}>
                <div className="cvx-card">
                  <div style={{ fontSize: 13 }}><b style={{ color: "#EF4D23", fontWeight: 600 }}>Today's Queue</b> <span style={{ color: "#525252" }}>Preview</span></div>
                  <div style={{ display: "flex", alignItems: "center", gap: 10, marginTop: 10 }}>
                    <span style={{ fontSize: 28, fontWeight: 600 }}>24</span>
                    <span className="cvx-tag" style={{ background: "#FEF2F2", color: "#DC2626" }}><TrendingDown size={12} /> waiting</span>
                  </div>
                  <div style={{ fontSize: 12, color: "#737373", marginTop: 2 }}>Patients seen today (preview)</div>
                  <div style={{ textAlign: "center", fontSize: 12.5, fontWeight: 500, marginTop: 12 }}>Day target progress</div>
                  <Gauge value={72} showLabels min="0" max="30" />
                  <Toggle a="Queue" b="Appointments" />
                </div>

                <div className="cvx-card" style={{ display: "flex", flexDirection: "column", gap: 12 }}>
                  <div style={{ fontSize: 13 }}><b style={{ color: "#EF4D23", fontWeight: 600 }}>Clinic Settings</b> <span style={{ color: "#525252" }}>Preview</span></div>
                  {[["Show figures for", "This month"], ["Compare period by", "Month-to-date (MTD)"]].map(([l, v]) => (
                    <div key={l}>
                      <div style={{ fontSize: 12, color: "#404040", marginBottom: 5 }}>{l}</div>
                      <div style={{ border: "1px solid #E5E5E5", borderRadius: 8, padding: "8px 12px", fontSize: 13, display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                        {v}<ChevronDown size={14} color="#737373" />
                      </div>
                    </div>
                  ))}
                  {[["Daily patient target", "30"], ["Monthly target", "600"]].map(([l, v]) => (
                    <div key={l}>
                      <div style={{ fontSize: 12, color: "#404040", marginBottom: 5 }}>{l}</div>
                      <div style={{ border: "1px solid #E5E5E5", borderRadius: 8, padding: "8px 12px", fontSize: 13 }}>
                        <span style={{ color: "#A3A3A3", marginRight: 6 }}>#</span>{v}
                      </div>
                    </div>
                  ))}
                  <div style={{ display: "flex", alignItems: "center", gap: 14, marginTop: 2 }}>
                    <span style={{ background: "#EF4D23", color: "#fff", borderRadius: 8, padding: "8px 20px", fontSize: 13, fontWeight: 600 }}>Save</span>
                    <span style={{ fontSize: 13, textDecoration: "underline", color: "#404040" }}>Cancel</span>
                    <X size={16} color="#737373" style={{ marginLeft: "auto" }} />
                  </div>
                </div>

                <div className="cvx-card">
                  <div style={{ fontSize: 13 }}><b style={{ color: "#EF4D23", fontWeight: 600 }}>Billing &amp; UPI</b> <span style={{ color: "#525252" }}>Preview</span></div>
                  <div style={{ display: "flex", alignItems: "center", gap: 10, marginTop: 10 }}>
                    <span style={{ fontSize: 28, fontWeight: 600 }}>₹</span>
                    <span className="cvx-tag" style={{ background: "#F5F5F5", color: "#525252" }}><TrendingUp size={12} /> your UPI</span>
                  </div>
                  <div style={{ fontSize: 12, color: "#737373", marginTop: 2 }}>Patients pay your clinic directly</div>
                  <div style={{ textAlign: "center", fontSize: 12.5, fontWeight: 500, marginTop: 12 }}>Collections progress</div>
                  <Gauge value={68} color="#9ca3af" />
                  <Toggle a="Invoices" b="WhatsApp PDF" />
                </div>
              </div>
            </div>
          </div>
        </div>
      </section>
      {/* FEATURES */}
      <section id="features" className="cvx-panel">
        <motion.div {...fade} style={{ textAlign: "center", maxWidth: 760, margin: "0 auto" }}>
          <span className="cvx-badge"><span className="cvx-dot" />Features</span>
          <h2 className="cvx-h2">Everything your clinic needs, <em>nothing it doesn't.</em></h2>
          <p className="cvx-sub" style={{ marginTop: 16 }}>Simple names, fast flow. Your team learns it in a day — no training manual.</p>
        </motion.div>
        <div className="grid sm:grid-cols-2 lg:grid-cols-3" style={{ gap: 14, marginTop: 44 }}>
          {FEATURES.map(([Icon, title, desc]) => (
            <motion.div key={title} {...fade} className="cvx-feat">
              <div className="cvx-icon"><Icon size={21} /></div>
              <div style={{ fontWeight: 600, fontSize: 16.5, marginTop: 18 }}>{title}</div>
              <p style={{ color: "#525252", fontSize: 14.5, lineHeight: 1.65, marginTop: 6 }}>{desc}</p>
            </motion.div>
          ))}
        </div>
      </section>

      {/* HOW IT WORKS */}
      <section id="how" className="cvx-panel-white">
        <motion.div {...fade} style={{ textAlign: "center", maxWidth: 760, margin: "0 auto" }}>
          <span className="cvx-badge" style={{ background: "#F5F2EE", boxShadow: "none" }}><span className="cvx-dot" />How it works</span>
          <h2 className="cvx-h2">Live in <em>minutes,</em> not weeks.</h2>
        </motion.div>
        <div className="grid md:grid-cols-3" style={{ gap: 14, marginTop: 44 }}>
          {[
            ["01", "Create your account", "Sign up as a Clinic or Hospital with your mobile number. 14 days free, no card."],
            ["02", "Add your clinic", "Upload your letterhead, add doctors and branches, set your UPI ID for payments."],
            ["03", "Start your day", "Book appointments, run the queue, bill and prescribe — all from one screen."],
          ].map(([n, title, desc]) => (
            <motion.div key={n} {...fade} style={{ background: "#F5F2EE", borderRadius: 16, padding: 28 }}>
              <div style={{ fontFamily: '"Instrument Serif",serif', fontStyle: "italic", fontSize: 34, color: "#EF4D23", lineHeight: 1 }}>{n}</div>
              <div style={{ fontWeight: 600, fontSize: 17, marginTop: 16 }}>{title}</div>
              <p style={{ color: "#525252", fontSize: 14.5, lineHeight: 1.65, marginTop: 6 }}>{desc}</p>
            </motion.div>
          ))}
        </div>
        <motion.div {...fade} style={{ marginTop: 14, background: "#0B0F1A", borderRadius: 16, padding: "clamp(24px,4vw,40px)", color: "#fff",
          display: "flex", flexWrap: "wrap", gap: 20, alignItems: "center", justifyContent: "space-between" }}>
          <div style={{ maxWidth: 560 }}>
            <div style={{ display: "flex", alignItems: "center", gap: 10, fontWeight: 600, fontSize: 18 }}>
              <ShieldCheck size={20} color="#FF8A66" /> Your data stays yours
            </div>
            <p style={{ color: "#C9CEDA", fontSize: 14.5, lineHeight: 1.65, marginTop: 8 }}>
              Role-based access for doctor, reception, nurse, pharmacist and accountant.
              Patient payments go directly to your clinic — never through us.
            </p>
          </div>
          <span className="cvx-badge" style={{ color: "#171717" }}><Globe size={15} color="#EF4D23" /> yourclinic.hedesk.help</span>
        </motion.div>
      </section>

      {/* PRICING */}
      <section id="pricing" className="cvx-panel">
        <motion.div {...fade} style={{ textAlign: "center", maxWidth: 760, margin: "0 auto" }}>
          <span className="cvx-badge"><span className="cvx-dot" />Pricing</span>
          <h2 className="cvx-h2">Honest pricing. <em>No per-patient fees.</em></h2>
          <p className="cvx-sub" style={{ marginTop: 16 }}>Annual plans: pay 10 months, get 12. Every plan starts with a 14-day free trial.</p>
        </motion.div>
        <div className="grid lg:grid-cols-3" style={{ gap: 14, marginTop: 44, alignItems: "stretch" }}>
          {PLANS.map((p) => (
            <motion.div key={p.name} {...fade} className="cvx-price"
              style={p.dark ? { background: "#0B0F1A", color: "#fff" } : {}}>
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                <span style={{ fontWeight: 600, fontSize: 17 }}>{p.name}</span>
                {p.badge && <span className="cvx-tag" style={{ background: "#EF4D23", color: "#fff", letterSpacing: ".06em" }}>{p.badge}</span>}
              </div>
              <div style={{ marginTop: 20 }}>
                <span style={{ fontSize: 46, fontWeight: 600, letterSpacing: "-.03em" }}>{p.monthly}</span>
                <span style={{ color: p.dark ? "#C9CEDA" : "#737373", fontSize: 15 }}>/month</span>
              </div>
              <div style={{ fontSize: 13.5, color: p.dark ? "#FFB59D" : "#EF4D23", fontWeight: 600, marginTop: 4 }}>{p.annual}</div>
              <p style={{ color: p.dark ? "#C9CEDA" : "#525252", fontSize: 14.5, lineHeight: 1.6, marginTop: 12 }}>{p.desc}</p>
              <ul style={{ listStyle: "none", padding: 0, margin: "22px 0 28px", display: "flex", flexDirection: "column", gap: 11, flex: 1 }}>
                {p.points.map((pt) => (
                  <li key={pt} style={{ display: "flex", gap: 10, fontSize: 14.5, alignItems: "flex-start" }}>
                    <Check size={17} color="#EF4D23" style={{ flexShrink: 0, marginTop: 2 }} />{pt}
                  </li>
                ))}
              </ul>
              <Link to="/signup" className={p.dark ? "cvx-btn-orange" : "cvx-btn-dark"}
                style={{ justifyContent: "space-between", paddingLeft: 24, fontSize: 14.5 }}>
                Start 14-day free trial
                <span className="cvx-circ"><ChevronRight size={16} /></span>
              </Link>
            </motion.div>
          ))}
        </div>
        <p style={{ textAlign: "center", color: "#525252", fontSize: 13.5, marginTop: 26 }}>
          Pro is ₹899 for all branches — not per branch. No card required to start.
        </p>
      </section>

      {/* CTA */}
      <section style={{ marginTop: 16, background: "#0B0F1A", borderRadius: 24, padding: "clamp(44px,7vw,84px) 24px", textAlign: "center", color: "#fff", position: "relative", overflow: "hidden" }}>
        <div className="cvx-blob" style={{ width: 420, height: 420, background: "#EF4D23", opacity: 0.28, top: -220, right: -80 }} />
        <motion.div {...fade} style={{ position: "relative" }}>
          <span className="cvx-badge" style={{ color: "#171717" }}><span className="cvx-dot" />14 days free</span>
          <h2 className="cvx-h2" style={{ color: "#fff" }}>Start your free trial <em>in minutes.</em></h2>
          <p style={{ color: "#C9CEDA", fontSize: 16, lineHeight: 1.65, maxWidth: 560, margin: "18px auto 0" }}>
            No credit card, no commitment. Setup help on WhatsApp if you need it.
          </p>
          <div style={{ marginTop: 32 }}>
            <Link to="/signup" className="cvx-btn-orange" style={{ padding: "10px 10px 10px 28px", fontSize: 15 }}>
              Create free account
              <span className="cvx-circ" style={{ width: 28, height: 28 }}><ChevronRight size={16} /></span>
            </Link>
          </div>
        </motion.div>
      </section>

      {/* FOOTER */}
      <footer className="cvx-footer" style={{ padding: "36px clamp(8px,3vw,32px) 20px", display: "flex", flexWrap: "wrap", gap: 24, alignItems: "center", justifyContent: "space-between" }}>
        <div>
          <div style={{ fontWeight: 700, fontSize: 20, letterSpacing: "-.03em" }}>HeDesk<span style={{ color: "#EF4D23" }}>.</span></div>
          <div style={{ color: "#737373", fontSize: 13, marginTop: 4 }}>© 2026 HeDesk. Built with care for Manipur clinics.</div>
        </div>
        <nav style={{ display: "flex", gap: 24, flexWrap: "wrap" }}>
          <a href="#features">Features</a>
          <a href="#pricing">Pricing</a>
          <Link to="/signup">Start free</Link>
          <Link to="/login">Sign in</Link>
          <a href="mailto:hello@hedesk.help">hello@hedesk.help</a>
        </nav>
      </footer>
    </div>
  );
}
