import React, { useState } from "react";
import { Link } from "react-router-dom";
import { motion } from "framer-motion";
import {
  Calendar, Users, Receipt, FileText, MessageCircle, Globe,
  BarChart3, ShieldCheck, CheckCircle2, ArrowRight, ChevronRight,
  Stethoscope, Clock, Menu, X,
} from "lucide-react";
import PageMeta from "../components/PageMeta";

/* HeDesk landing — simple editorial, BoardUI tokens, Inter.
   Solid surfaces only: no translucent glass, no fixed colour
   circles, forced light scheme so dark-mode browsers cannot
   turn the hero black behind dark text. */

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
  :root { color-scheme: light only; }
  .hd { font-family: Inter, ui-sans-serif, system-ui, sans-serif; background:#fff; color:#0B1526; -webkit-font-smoothing:antialiased; }
  .hd ::selection { background:#BFDBFE; }
  .hd-wrap { max-width:72rem; margin:0 auto; padding-left:1.25rem; padding-right:1.25rem; }
  @media (min-width:640px){ .hd-wrap{ padding-left:1.5rem; padding-right:1.5rem; } }
  .hd-badge { display:inline-flex; align-items:center; gap:.45rem; background:#1769E8; color:#fff; font-size:.78rem; font-weight:700; letter-spacing:.04em; text-transform:uppercase; padding:.42rem .9rem; border-radius:999px; }
  .hd-badge-soft { background:#E3EEFF; color:#0F56C7; }
  .hd-h1 { font-size:clamp(2.7rem,6.4vw,4.9rem); line-height:1.02; letter-spacing:-.035em; font-weight:800; color:#0B1526; margin:0; }
  .hd-h1 em, .hd-h2 em { font-style:italic; color:#1769E8; }
  .hd-h2 { font-size:clamp(1.9rem,4vw,2.9rem); line-height:1.08; letter-spacing:-.03em; font-weight:800; color:#0B1526; margin:0; }
  .hd-sub { color:#475569; font-size:1.06rem; line-height:1.7; }
  .hd-btn { display:inline-flex; align-items:center; justify-content:center; gap:.5rem; min-height:52px; padding:.8rem 1.6rem; border-radius:999px; font-weight:700; font-size:.95rem; text-decoration:none; transition:transform .2s ease, background .2s ease, box-shadow .2s ease; }
  .hd-btn-primary { background:#1769E8; color:#fff; box-shadow:0 10px 24px rgba(23,105,232,.28); }
  .hd-btn-primary:hover { background:#0F56C7; transform:translateY(-2px); }
  .hd-btn-ghost { background:#fff; color:#0B1526; border:1px solid #D7E2F2; }
  .hd-btn-ghost:hover { border-color:#1769E8; color:#0F56C7; transform:translateY(-2px); }
  .hd-btn-white { background:#fff; color:#0B2A5B; }
  .hd-btn-white:hover { transform:translateY(-2px); }
  .hd-btn-outline-w { background:transparent; color:#fff; border:1px solid rgba(255,255,255,.45); }
  .hd-btn-outline-w:hover { border-color:#fff; transform:translateY(-2px); }
  .hd-navlink { color:#475569; font-size:.92rem; font-weight:500; text-decoration:none; }
  .hd-navlink:hover { color:#0F56C7; }
  .hd-card { background:#fff; border:1px solid #E2EAF6; border-radius:20px; box-shadow:0 1px 2px rgba(15,23,42,.05), 0 10px 30px rgba(15,23,42,.05); }
  .hd-feature { transition:transform .25s ease, box-shadow .25s ease, border-color .25s ease; }
  .hd-feature:hover { transform:translateY(-4px); border-color:#B9D2F7; box-shadow:0 16px 36px rgba(23,105,232,.12); }
  .hd-icon { width:44px; height:44px; border-radius:12px; background:#E3EEFF; color:#1769E8; display:flex; align-items:center; justify-content:center; flex-shrink:0; }
  .hd-hero-bg { background:linear-gradient(180deg,#F2F8FF 0%,#FFFFFF 78%); }
  .hd-grid-bg { background-image:linear-gradient(rgba(23,105,232,.055) 1px,transparent 1px),linear-gradient(90deg,rgba(23,105,232,.055) 1px,transparent 1px); background-size:56px 56px; -webkit-mask-image:radial-gradient(ellipse 85% 70% at 50% 0%,black,transparent 78%); mask-image:radial-gradient(ellipse 85% 70% at 50% 0%,black,transparent 78%); }
  .hd-price-featured { background:#0B2A5B; border-color:#0B2A5B; color:#fff; box-shadow:0 24px 48px rgba(11,42,91,.28); }
  @media (min-width:1024px){ .hd-price-featured{ transform:translateY(-14px); } .hd-price-featured:hover{ transform:translateY(-18px); } }
  .hd-footer a { color:#64748B; text-decoration:none; font-size:.88rem; }
  .hd-footer a:hover { color:#0F56C7; }
  @media (prefers-reduced-motion: reduce){ .hd *{ animation:none !important; transition:none !important; } }
`;

const fade = {
  initial: { opacity: 0, y: 24 },
  whileInView: { opacity: 1, y: 0 },
  viewport: { once: true, amount: 0.15 },
  transition: { duration: 0.65, ease: [0.22, 1, 0.36, 1] },
};

function Navbar() {
  const [open, setOpen] = useState(false);
  const links = [["#features", "Features"], ["#how", "How it works"], ["#pricing", "Pricing"]];
  return (
    <header className="fixed top-0 inset-x-0 z-50" style={{ background: "rgba(255,255,255,.96)", borderBottom: "1px solid #E2EAF6", backdropFilter: "blur(10px)" }}>
      <div className="hd-wrap flex items-center justify-between" style={{ height: 68 }}>
        <Link to="/" className="flex items-center gap-2" style={{ textDecoration: "none" }}>
          <span style={{ fontWeight: 800, fontSize: 21, letterSpacing: "-.03em", color: "#0B1526" }}>HeDesk</span>
          <span className="hd-badge" style={{ fontSize: ".62rem", padding: ".2rem .55rem" }}>Clinic OS</span>
        </Link>
        <nav className="hidden md:flex items-center gap-8">
          {links.map(([h, l]) => <a key={h} href={h} className="hd-navlink">{l}</a>)}
        </nav>
        <div className="hidden md:flex items-center gap-5">
          <Link to="/login" className="hd-navlink">Log in</Link>
          <Link to="/signup" className="hd-btn hd-btn-primary" style={{ minHeight: 44, padding: ".55rem 1.25rem", fontSize: ".9rem" }}>Start free</Link>
        </div>
        <button type="button" aria-label={open ? "Close menu" : "Open menu"} aria-expanded={open}
          onClick={() => setOpen(v => !v)} className="flex md:hidden items-center justify-center"
          style={{ width: 44, height: 44, background: "#fff", border: "1px solid #D7E2F2", borderRadius: 12, color: "#0B1526" }}>
          {open ? <X size={20} /> : <Menu size={20} />}
        </button>
      </div>
      {open && (
        <nav className="md:hidden hd-wrap" style={{ paddingBottom: 16, display: "flex", flexDirection: "column", gap: 4 }}>
          {links.map(([h, l]) => (
            <a key={h} href={h} onClick={() => setOpen(false)} className="hd-navlink" style={{ padding: ".7rem .25rem", fontSize: "1rem" }}>{l}</a>
          ))}
          <Link to="/login" onClick={() => setOpen(false)} className="hd-navlink" style={{ padding: ".7rem .25rem", fontSize: "1rem" }}>Log in</Link>
          <Link to="/signup" onClick={() => setOpen(false)} className="hd-btn hd-btn-primary" style={{ marginTop: 8 }}>Start free — 14-day trial</Link>
        </nav>
      )}
    </header>
  );
}

function DashboardPreview() {
  const nav = ["Dashboard", "Appointments", "Queue", "Patients", "Billing", "Pharmacy", "Reports"];
  const queue = [
    ["09:00", "Token 12 · Check-up", "In queue", "#1769E8", "#E3EEFF"],
    ["09:20", "Token 13 · Follow-up", "Checked in", "#047857", "#D1FAE5"],
    ["09:40", "Token 14 · New patient", "Scheduled", "#475569", "#EEF2F7"],
  ];
  return (
    <div className="hd-card" style={{ overflow: "hidden", textAlign: "left", boxShadow: "0 30px 70px rgba(11,42,91,.16)" }}>
      <div className="flex items-center gap-2" style={{ padding: "12px 16px", borderBottom: "1px solid #E2EAF6", background: "#F8FBFF" }}>
        <span style={{ width: 10, height: 10, borderRadius: "50%", background: "#F87171" }} />
        <span style={{ width: 10, height: 10, borderRadius: "50%", background: "#FBBF24" }} />
        <span style={{ width: 10, height: 10, borderRadius: "50%", background: "#34D399" }} />
        <span style={{ marginLeft: 8, fontSize: 12, color: "#64748B", background: "#fff", border: "1px solid #E2EAF6", borderRadius: 6, padding: "3px 10px" }}>hedesk.help/dashboard</span>
        <span className="hd-badge hd-badge-soft" style={{ marginLeft: "auto", fontSize: ".6rem", padding: ".18rem .5rem" }}>Preview</span>
      </div>
      <div className="grid" style={{ gridTemplateColumns: "180px 1fr" }}>
        <aside className="hidden sm:block" style={{ borderRight: "1px solid #E2EAF6", padding: 14, background: "#FCFDFF" }}>
          <div style={{ fontWeight: 800, letterSpacing: "-.02em", marginBottom: 14, paddingLeft: 8 }}>HeDesk</div>
          {nav.map((l, i) => (
            <div key={l} style={{ padding: "8px 10px", borderRadius: 8, fontSize: 13, marginBottom: 2, background: i === 0 ? "#E3EEFF" : "transparent", color: i === 0 ? "#0F56C7" : "#64748B", fontWeight: i === 0 ? 700 : 500 }}>{l}</div>
          ))}
        </aside>
        <div style={{ padding: "20px 22px" }} className="col-span-2 sm:col-span-1">
          <div style={{ fontWeight: 800, fontSize: 18, letterSpacing: "-.02em" }}>Good morning</div>
          <div style={{ color: "#64748B", fontSize: 13, marginTop: 2 }}>Today at your clinic, at a glance.</div>
          <div className="grid grid-cols-3 gap-3" style={{ margin: "18px 0" }}>
            {[["Bookings", "Today"], ["Queue", "Live tokens"], ["Billing", "UPI + cash"]].map(([k, v]) => (
              <div key={k} style={{ border: "1px solid #E2EAF6", borderRadius: 14, padding: "12px 14px", background: "#F8FBFF" }}>
                <div style={{ fontSize: 11, color: "#64748B", fontWeight: 600, textTransform: "uppercase", letterSpacing: ".05em" }}>{k}</div>
                <div style={{ fontWeight: 700, marginTop: 4, fontSize: 14 }}>{v}</div>
              </div>
            ))}
          </div>
          <div style={{ fontSize: 12, fontWeight: 700, color: "#64748B", textTransform: "uppercase", letterSpacing: ".05em", marginBottom: 8 }}>Next in queue</div>
          {queue.map(([t, n, s, c, bg]) => (
            <div key={t} className="flex items-center gap-3" style={{ border: "1px solid #E2EAF6", borderRadius: 12, padding: "10px 14px", marginBottom: 8 }}>
              <span style={{ fontSize: 12, color: "#64748B", fontWeight: 600, width: 38 }}>{t}</span>
              <span style={{ flex: 1, fontSize: 13.5, fontWeight: 600 }}>{n}</span>
              <span style={{ fontSize: 11, fontWeight: 700, color: c, background: bg, borderRadius: 999, padding: "3px 9px" }}>{s}</span>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}

function Hero() {
  return (
    <section className="hd-hero-bg" style={{ position: "relative", paddingTop: 150, overflow: "hidden" }}>
      <div className="hd-grid-bg" aria-hidden="true" style={{ position: "absolute", inset: 0 }} />
      <div className="hd-wrap" style={{ position: "relative", textAlign: "center" }}>
        <motion.div initial={{ y: 26 }} animate={{ y: 0 }} transition={{ duration: 0.7, ease: [0.22, 1, 0.36, 1] }}>
          <span className="hd-badge">Built for Indian clinics</span>
          <h1 className="hd-h1" style={{ marginTop: 26 }}>
            Run your clinic.<br /><em>Stop managing</em> the paperwork.
          </h1>
          <p className="hd-sub" style={{ maxWidth: 640, margin: "24px auto 0" }}>
            Appointments, patients, billing and prescriptions in one simple system
            your receptionist can learn in a day — from ₹699/month.
          </p>
          <div className="flex flex-wrap items-center justify-center gap-3" style={{ marginTop: 34 }}>
            <Link to="/signup" className="hd-btn hd-btn-primary">Start free trial <ArrowRight size={17} /></Link>
            <a href="#pricing" className="hd-btn hd-btn-ghost">See pricing <ChevronRight size={16} /></a>
          </div>
          <p style={{ color: "#64748B", fontSize: ".9rem", marginTop: 18, display: "flex", gap: 18, justifyContent: "center", flexWrap: "wrap" }}>
            <span>✓ 14-day free trial</span><span>✓ No card required</span><span>✓ Cancel any time</span>
          </p>
        </motion.div>
        <motion.div initial={{ y: 44 }} animate={{ y: 0 }} transition={{ duration: 0.85, delay: 0.15, ease: [0.22, 1, 0.36, 1] }}
          style={{ maxWidth: 920, margin: "56px auto 0" }}>
          <DashboardPreview />
        </motion.div>
        <div className="grid grid-cols-2 md:grid-cols-4 gap-6" style={{ maxWidth: 920, margin: "0 auto", padding: "44px 0 8px", textAlign: "center" }}>
          {[["₹699", "per month to start"], ["2 months", "free on annual"], ["14 days", "free trial"], ["All branches", "on Pro, one price"]].map(([v, l]) => (
            <div key={l}>
              <div style={{ fontWeight: 800, fontSize: "clamp(1.5rem,3vw,2.1rem)", letterSpacing: "-.03em" }}>{v}</div>
              <div style={{ color: "#64748B", fontSize: ".88rem", marginTop: 2 }}>{l}</div>
            </div>
          ))}
        </div>
      </div>
    </section>
  );
}

const FEATURES = [
  [Calendar, "Appointments & queue", "Multi-doctor calendar, walk-in token queue and online booking from your clinic microsite."],
  [Users, "Patient records", "Searchable history, visit notes and follow-ups — linked to every prescription and bill."],
  [Receipt, "Billing & UPI payments", "Invoices in one click. Patients pay from the invoice link to your own UPI ID."],
  [FileText, "Prescriptions on your letterhead", "Upload your clinic letterhead once; patient details print neatly inside it. Share as PDF."],
  [MessageCircle, "WhatsApp sharing", "Send invoices and prescription PDFs to patients on WhatsApp, with your clinic name on every message."],
  [Globe, "Free clinic microsite", "Your own page at yourclinic.hedesk.help with timings, services and appointment booking."],
  [BarChart3, "Reports that matter", "Footfall, revenue and busiest hours — clear on your dashboard every morning."],
  [ShieldCheck, "Staff roles", "Doctor, reception, nurse, pharmacist, lab, accountant — everyone sees only what they need."],
];

function SectionHead({ badge, title, sub }) {
  return (
    <motion.div {...fade} style={{ maxWidth: 640, marginBottom: 48 }}>
      <span className="hd-badge hd-badge-soft">{badge}</span>
      <h2 className="hd-h2" style={{ marginTop: 18 }}>{title}</h2>
      {sub && <p className="hd-sub" style={{ marginTop: 14 }}>{sub}</p>}
    </motion.div>
  );
}

function Features() {
  return (
    <section id="features" style={{ padding: "96px 0 84px", scrollMarginTop: 80 }}>
      <div className="hd-wrap">
        <SectionHead badge="What's inside"
          title={<>Everything your clinic runs on, <em>finally in one place.</em></>}
          sub="From a single-doctor practice to a small hospital — simple names, fast flow, no training manual needed." />
        <div className="grid sm:grid-cols-2 lg:grid-cols-4 gap-4">
          {FEATURES.map(([Icon, label, desc], i) => (
            <motion.div key={label} {...fade} transition={{ ...fade.transition, delay: (i % 4) * 0.06 }}
              className="hd-card hd-feature" style={{ padding: 24 }}>
              <div className="hd-icon"><Icon size={20} /></div>
              <div style={{ fontWeight: 700, fontSize: "1.02rem", marginTop: 16, letterSpacing: "-.01em" }}>{label}</div>
              <p style={{ color: "#64748B", fontSize: ".92rem", lineHeight: 1.65, marginTop: 8 }}>{desc}</p>
            </motion.div>
          ))}
        </div>
      </div>
    </section>
  );
}

const STEPS = [
  [Globe, "Patient books online", "From your microsite link — share it on WhatsApp and social."],
  [Calendar, "Appointment & token ready", "Walk-ins join the same live queue. No double booking."],
  [Stethoscope, "Doctor consults", "History, notes and past prescriptions on one screen."],
  [FileText, "Prescription on letterhead", "Generated as PDF, ready to print or share."],
  [Receipt, "Bill & UPI payment", "Invoice link goes to the patient; money reaches your UPI."],
  [Clock, "Follow-up scheduled", "Recall list keeps patients coming back on time."],
];

function HowItWorks() {
  return (
    <section id="how" style={{ padding: "84px 0", background: "#F7FAFF", borderTop: "1px solid #E2EAF6", borderBottom: "1px solid #E2EAF6", scrollMarginTop: 80 }}>
      <div className="hd-wrap">
        <SectionHead badge="How it works" title={<>Six steps. <em>Zero paperwork.</em></>} />
        <div className="grid sm:grid-cols-2 lg:grid-cols-3 gap-4">
          {STEPS.map(([Icon, label, desc], i) => (
            <motion.div key={label} {...fade} transition={{ ...fade.transition, delay: (i % 3) * 0.06 }}
              className="hd-card" style={{ padding: 24, display: "flex", gap: 16 }}>
              <div style={{ width: 40, height: 40, borderRadius: "50%", background: "#1769E8", color: "#fff", display: "flex", alignItems: "center", justifyContent: "center", fontWeight: 800, flexShrink: 0 }}>{i + 1}</div>
              <div>
                <div style={{ fontWeight: 700, display: "flex", alignItems: "center", gap: 8 }}><Icon size={16} color="#1769E8" />{label}</div>
                <p style={{ color: "#64748B", fontSize: ".92rem", lineHeight: 1.65, marginTop: 6 }}>{desc}</p>
              </div>
            </motion.div>
          ))}
        </div>
      </div>
    </section>
  );
}

function Microsite() {
  return (
    <section style={{ padding: "96px 0" }}>
      <div className="hd-wrap grid lg:grid-cols-2 gap-12 items-center">
        <motion.div {...fade}>
          <span className="hd-badge hd-badge-soft">Online presence</span>
          <h2 className="hd-h2" style={{ marginTop: 18 }}>A free microsite for <em>every clinic.</em></h2>
          <p className="hd-sub" style={{ marginTop: 16 }}>
            Patients find you, see your timings and book an appointment from your own
            HeDesk link. No separate website needed.
          </p>
          <div style={{ marginTop: 24, display: "grid", gap: 12 }}>
            {["Live appointment booking", "Your clinic details, doctors and hours", "One shareable link for WhatsApp and social"].map(f => (
              <div key={f} className="flex items-center gap-3" style={{ fontWeight: 600, fontSize: ".96rem" }}>
                <CheckCircle2 size={18} color="#1769E8" />{f}
              </div>
            ))}
          </div>
          <Link to="/signup" className="hd-btn hd-btn-primary" style={{ marginTop: 30 }}>Create my clinic page <ArrowRight size={16} /></Link>
        </motion.div>
        <motion.div {...fade} className="hd-card" style={{ overflow: "hidden" }}>
          <div className="flex items-center gap-2" style={{ padding: "12px 16px", borderBottom: "1px solid #E2EAF6", background: "#F8FBFF" }}>
            <ShieldCheck size={13} color="#047857" />
            <span style={{ fontSize: 12.5, color: "#64748B", fontWeight: 600 }}>yourclinic.hedesk.help</span>
            <span className="hd-badge hd-badge-soft" style={{ marginLeft: "auto", fontSize: ".6rem", padding: ".18rem .5rem" }}>Preview</span>
          </div>
          <div style={{ padding: 28 }}>
            <span className="hd-badge hd-badge-soft">Your clinic</span>
            <div style={{ fontWeight: 800, fontSize: "1.55rem", letterSpacing: "-.025em", lineHeight: 1.15, marginTop: 14 }}>
              Care your patients can <em style={{ color: "#1769E8" }}>book in seconds.</em>
            </div>
            <p style={{ color: "#64748B", fontSize: ".92rem", marginTop: 10 }}>Open Mon–Sat · Doctors, services and timings on one page.</p>
            <div style={{ marginTop: 22, display: "grid", gap: 8 }}>
              {["10:00 AM", "10:30 AM", "11:00 AM"].map((s, i) => (
                <div key={s} className="flex items-center justify-between" style={{
                  padding: "12px 16px", borderRadius: 12, fontSize: ".92rem", fontWeight: 600,
                  border: i === 0 ? "1.5px solid #1769E8" : "1px solid #E2EAF6",
                  background: i === 0 ? "#EFF6FF" : "#fff", color: i === 0 ? "#0F56C7" : "#475569",
                }}>
                  <span>Tomorrow · {s}</span><span style={{ fontSize: ".8rem" }}>{i === 0 ? "Selected" : "Available"}</span>
                </div>
              ))}
            </div>
            <Link to="/signup" className="hd-btn hd-btn-primary" style={{ width: "100%", marginTop: 18 }}>Confirm booking</Link>
          </div>
        </motion.div>
      </div>
    </section>
  );
}

const WHO = [
  ["Dental & aesthetic clinics", "Appointments, follow-ups and packages without a register."],
  ["Eye & specialty clinics", "Records and prescriptions linked, searchable in seconds."],
  ["Small hospitals & nursing homes", "Beds, admissions, IPD billing and discharge — ₹1,399/month."],
  ["Multi-branch clinics", "Pro covers all branches for one ₹899/month price."],
  ["New clinics", "Start free for 14 days with setup help. No card."],
  ["Busy reception desks", "Token queue, billing and WhatsApp sharing in one flow."],
];

function WhoFor() {
  return (
    <section style={{ padding: "84px 0", background: "#F7FAFF", borderTop: "1px solid #E2EAF6" }}>
      <div className="hd-wrap">
        <SectionHead badge="Who HeDesk is for" title={<>Built for clinics &amp; small hospitals <em>in India.</em></>} />
        <div className="grid sm:grid-cols-2 lg:grid-cols-3 gap-4">
          {WHO.map(([name, desc], i) => (
            <motion.div key={name} {...fade} transition={{ ...fade.transition, delay: (i % 3) * 0.06 }}
              className="hd-card hd-feature" style={{ padding: 24 }}>
              <div style={{ fontWeight: 700, fontSize: "1.02rem" }}>{name}</div>
              <p style={{ color: "#64748B", fontSize: ".92rem", lineHeight: 1.65, marginTop: 8 }}>{desc}</p>
            </motion.div>
          ))}
        </div>
      </div>
    </section>
  );
}

const PLANS = [
  {
    name: "Basic", price: "₹699", annual: "₹6,990/year · 2 months free",
    desc: "A single-doctor practice getting started.",
    features: ["1 branch · 1 doctor", "Appointments & walk-in queue", "Patient records & prescriptions", "Billing & UPI invoice payments", "Online booking microsite"],
  },
  {
    name: "Pro", price: "₹899", annual: "₹8,990/year · 2 months free · all branches",
    desc: "Growing clinics that need everything in one place.",
    features: ["All branches — ₹899 total, not per branch", "Multi-doctor & staff roles", "Pharmacy & packages", "Recall & follow-ups", "Custom microsite design & analytics"],
    featured: true,
  },
  {
    name: "Hospital", price: "₹1,399", annual: "₹13,990/year · 2 months free",
    desc: "For small hospitals and nursing homes.",
    features: ["Everything in Pro", "OPD, emergency & IPD", "Beds, admissions & discharge", "Lab, radiology, pharmacy & OT", "Insurance & reports"],
  },
];

function Pricing() {
  return (
    <section id="pricing" style={{ padding: "96px 0", scrollMarginTop: 80 }}>
      <div className="hd-wrap">
        <SectionHead badge="Pricing"
          title={<>Honest pricing. <em>No per-patient fees.</em></>}
          sub="14-day free trial, no card required. Cancel any time. Annual plans: pay for 10 months, get 12." />
        <div className="grid lg:grid-cols-3 gap-5" style={{ alignItems: "stretch" }}>
          {PLANS.map((p, i) => (
            <motion.div key={p.name} {...fade} transition={{ ...fade.transition, delay: i * 0.07 }}
              className={`hd-card hd-feature ${p.featured ? "hd-price-featured" : ""}`}
              style={{ padding: 30, display: "flex", flexDirection: "column" }}>
              <div className="flex items-center justify-between">
                <span style={{ fontWeight: 800, fontSize: "1.05rem" }}>{p.name}</span>
                {p.featured && <span className="hd-badge" style={{ fontSize: ".64rem" }}>Recommended</span>}
              </div>
              <div style={{ marginTop: 18 }}>
                <span style={{ fontWeight: 800, fontSize: "2.6rem", letterSpacing: "-.035em" }}>{p.price}</span>
                <span style={{ color: p.featured ? "#B9D2F7" : "#64748B", fontSize: ".92rem", marginLeft: 4 }}>/month</span>
              </div>
              <div style={{ fontWeight: 700, fontSize: ".9rem", color: p.featured ? "#8FC1FF" : "#1769E8", marginTop: 6 }}>{p.annual}</div>
              <p style={{ color: p.featured ? "#C7D8F5" : "#64748B", fontSize: ".93rem", lineHeight: 1.65, marginTop: 12 }}>{p.desc}</p>
              <div style={{ flex: 1, marginTop: 22, display: "grid", gap: 11, alignContent: "start" }}>
                {p.features.map(f => (
                  <div key={f} className="flex items-start gap-2.5" style={{ fontSize: ".92rem", fontWeight: 500, color: p.featured ? "#EAF2FF" : "#334155" }}>
                    <CheckCircle2 size={16} color={p.featured ? "#8FC1FF" : "#1769E8"} style={{ marginTop: 2, flexShrink: 0 }} />{f}
                  </div>
                ))}
              </div>
              <Link to="/signup" className={`hd-btn ${p.featured ? "hd-btn-white" : "hd-btn-ghost"}`} style={{ width: "100%", marginTop: 28 }}>
                Start free trial
              </Link>
            </motion.div>
          ))}
        </div>
        <p style={{ textAlign: "center", color: "#64748B", fontSize: ".92rem", marginTop: 28 }}>
          Questions? Email <a href="mailto:hello@hedesk.help" style={{ color: "#0F56C7", fontWeight: 700 }}>hello@hedesk.help</a> — setup help included on every plan.
        </p>
      </div>
    </section>
  );
}

function FinalCTA() {
  return (
    <section style={{ padding: "0 0 96px" }}>
      <div className="hd-wrap">
        <motion.div {...fade} style={{ background: "#0B2A5B", borderRadius: 28, padding: "clamp(40px,6vw,68px)", textAlign: "center", color: "#fff" }}>
          <span className="hd-badge">14-day free trial</span>
          <h2 className="hd-h2" style={{ color: "#fff", marginTop: 20 }}>Ready to modernize <em style={{ color: "#8FC1FF" }}>your clinic?</em></h2>
          <p style={{ color: "#C7D8F5", maxWidth: 520, margin: "16px auto 0", lineHeight: 1.7 }}>
            Start in minutes — no credit card, no commitment. Setup help on WhatsApp.
          </p>
          <div className="flex flex-wrap items-center justify-center gap-3" style={{ marginTop: 32 }}>
            <Link to="/signup" className="hd-btn hd-btn-white">Start free trial <ArrowRight size={16} /></Link>
            <a href="mailto:hello@hedesk.help?subject=HeDesk%20demo" className="hd-btn hd-btn-outline-w">Schedule a demo</a>
          </div>
        </motion.div>
      </div>
    </section>
  );
}

function Footer() {
  const cols = [
    ["Product", [["#features", "Features"], ["#how", "How it works"], ["#pricing", "Pricing"], ["/signup", "Start free trial"]]],
    ["Company", [["/blog", "Blog"], ["/privacy", "Privacy"], ["/terms", "Terms"]]],
    ["Contact", [["mailto:hello@hedesk.help", "hello@hedesk.help"], ["/login", "Sign in"]]],
  ];
  return (
    <footer className="hd-footer" style={{ borderTop: "1px solid #E2EAF6", background: "#F8FBFF", padding: "56px 0 32px" }}>
      <div className="hd-wrap">
        <div className="grid grid-cols-2 lg:grid-cols-[2fr_1fr_1fr_1fr] gap-10">
          <div className="col-span-2 lg:col-span-1">
            <div style={{ fontWeight: 800, fontSize: 21, letterSpacing: "-.03em", color: "#0B1526" }}>HeDesk</div>
            <p style={{ color: "#64748B", fontSize: ".9rem", lineHeight: 1.7, marginTop: 10, maxWidth: 280 }}>
              The all-in-one clinic management platform for Indian doctors and receptionists.
            </p>
          </div>
          {cols.map(([title, links]) => (
            <div key={title}>
              <div style={{ fontWeight: 700, fontSize: ".9rem", color: "#0B1526", marginBottom: 14 }}>{title}</div>
              <div style={{ display: "grid", gap: 10 }}>
                {links.map(([href, label]) => <a key={label} href={href}>{label}</a>)}
              </div>
            </div>
          ))}
        </div>
        <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-2"
          style={{ borderTop: "1px solid #E2EAF6", marginTop: 44, paddingTop: 22, color: "#94A3B8", fontSize: ".84rem" }}>
          <span>© {new Date().getFullYear()} HeDesk. Built with care for Manipur clinics.</span>
          <span>Made in Manipur · For India</span>
        </div>
      </div>
    </footer>
  );
}

export default function Landing() {
  return (
    <div className="hd" data-testid="landing-root" style={{ minHeight: "100vh" }}>
      <style>{CSS}</style>
      <PageMeta
        title="HeDesk — Clinic Management Software for Indian Doctors"
        description="HeDesk is an all-in-one clinic management platform for Indian doctors: online booking, appointments, prescriptions and billing. Start free."
        canonical="https://hedesk.help/"
        jsonLd={LANDING_JSON_LD}
      />
      <Navbar />
      <main>
        <Hero />
        <Features />
        <HowItWorks />
        <Microsite />
        <WhoFor />
        <Pricing />
        <FinalCTA />
      </main>
      <Footer />
    </div>
  );
}
