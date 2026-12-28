import React, { useState } from "react";
import { Link } from "react-router-dom";
import { motion, AnimatePresence } from "framer-motion";
import {
  Calendar, Users, Receipt, FileText, MessageCircle, Globe,
  BarChart3, ShieldCheck, CheckCircle2, ArrowRight, ArrowUpRight,
  Stethoscope, Clock, Menu, X, BedDouble, Pill,
} from "lucide-react";
import PageMeta from "../components/PageMeta";

/* HeDesk landing — style reference: editorial sky-band hero, serif
   display headline, hairline strips, tabbed feature split, dark CTA
   band. Original HeDesk content/implementation throughout.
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
  @import url('https://fonts.googleapis.com/css2?family=Inter+Tight:wght@400;500;600;700&family=Newsreader:ital,opsz,wght@0,6..72,400;0,6..72,500;1,6..72,400;1,6..72,500&display=swap');
  :root { color-scheme: light only; }
  .hd { --blue:#1F78DC; --blue2:#2B8BF2; --ink:#14161C; --mute:#6B707C; --line:#E6E7EA; --paper:#fff; --soft:#F6F7F9;
        font-family:"Inter Tight",Inter,ui-sans-serif,system-ui,sans-serif; background:var(--paper); color:var(--ink);
        -webkit-font-smoothing:antialiased; letter-spacing:-.01em; }
  .hd ::selection { background:#CFE6FF; }
  .hd-serif { font-family:"Newsreader",Georgia,serif; font-weight:500; letter-spacing:-.02em; }
  .hd-serif em { font-style:italic; color:var(--blue); }
  .hd-wrap { max-width:80rem; margin:0 auto; padding-left:1.25rem; padding-right:1.25rem; }
  @media (min-width:640px){ .hd-wrap{ padding-left:2rem; padding-right:2rem; } }
  .hd-eyebrow { display:inline-flex; align-items:center; gap:.5rem; font-size:.78rem; font-weight:600; letter-spacing:.14em; text-transform:uppercase; color:var(--mute); }
  .hd-eyebrow::before,.hd-eyebrow::after { content:""; width:28px; height:1px; background:#CFD1D6; }
  .hd-h1 { font-size:clamp(2.9rem,7vw,5.6rem); line-height:1.0; margin:0; color:var(--ink); }
  .hd-h2 { font-size:clamp(2.2rem,4.6vw,3.6rem); line-height:1.04; margin:0; color:var(--ink); }
  .hd-sub { color:var(--mute); font-size:1.08rem; line-height:1.65; }
  .hd-btn { display:inline-flex; align-items:center; justify-content:center; gap:.5rem; min-height:54px; padding:.85rem 1.9rem;
            font-weight:600; font-size:.98rem; text-decoration:none; border-radius:4px;
            transition:transform .25s cubic-bezier(.2,.8,.2,1), background .25s, color .25s, border-color .25s; }
  .hd-btn-primary { background:var(--blue2); color:#fff; }
  .hd-btn-primary:hover { background:var(--blue); transform:translateY(-2px); }
  .hd-btn-ghost { background:#fff; color:var(--ink); border:1px solid #CFD1D6; }
  .hd-btn-ghost:hover { border-color:var(--ink); transform:translateY(-2px); }
  .hd-btn-white { background:#fff; color:var(--ink); }
  .hd-btn-white:hover { transform:translateY(-2px); }
  .hd-navlink { color:var(--ink); font-size:.95rem; font-weight:500; text-decoration:none; }
  .hd-navlink:hover { color:var(--blue); }
  /* Sky band — pure CSS gradient + soft cloud shapes, no images */
  .hd-sky { position:relative; overflow:hidden; border-radius:6px;
            background:linear-gradient(180deg,#7FC0F7 0%,#A8D4FA 34%,#D9EDFE 68%,#F2F9FF 100%); }
  .hd-cloud { position:absolute; border-radius:999px; background:rgba(255,255,255,.92); filter:blur(2px); }
  .hd-cloud::before,.hd-cloud::after { content:""; position:absolute; border-radius:999px; background:inherit; }
  .hd-cloud::before { width:55%; height:170%; left:14%; top:-95%; }
  .hd-cloud::after { width:38%; height:130%; right:12%; top:-65%; }
  @keyframes hd-drift { from{ transform:translateX(-14px);} to{ transform:translateX(14px);} }
  .hd-drift { animation:hd-drift 11s ease-in-out infinite alternate; }
  .hd-drift2 { animation:hd-drift 15s ease-in-out infinite alternate-reverse; }
  .hd-cue { letter-spacing:.32em; font-size:.68rem; font-weight:600; text-transform:uppercase; color:#2E5E8F; }
  /* Hairline strip */
  .hd-strip { display:grid; border-top:1px solid var(--line); border-bottom:1px solid var(--line); }
  .hd-strip > div { padding:1.15rem .5rem; text-align:center; font-weight:600; color:#8B8E97; font-size:.98rem;
                    display:flex; align-items:center; justify-content:center; gap:.5rem; }
  .hd-strip > div + div { border-left:1px solid var(--line); }
  @media (max-width:767px){ .hd-strip{ grid-template-columns:repeat(3,1fr);} .hd-strip > div:nth-child(4){ border-left:none; }
    .hd-strip > div:nth-child(n+4){ border-top:1px solid var(--line);} }
  @media (min-width:768px){ .hd-strip{ grid-template-columns:repeat(6,1fr);} }
  /* Tabs */
  .hd-tab { padding:.55rem 1.15rem; border-radius:999px; border:1px solid transparent; background:transparent;
            font:inherit; font-weight:600; font-size:.94rem; color:var(--mute); cursor:pointer; transition:all .25s; }
  .hd-tab:hover { color:var(--ink); }
  .hd-tab[aria-selected="true"] { background:var(--ink); color:#fff; }
  .hd-list-item { display:flex; gap:1rem; padding:1.05rem 0; border-top:1px solid var(--line); }
  .hd-card { background:#fff; border:1px solid var(--line); border-radius:6px; }
  .hd-feature { transition:transform .3s cubic-bezier(.2,.8,.2,1), border-color .3s, box-shadow .3s; }
  .hd-feature:hover { transform:translateY(-4px); border-color:#B9D9FA; box-shadow:0 18px 40px rgba(20,22,28,.08); }
  .hd-icon { width:42px; height:42px; border-radius:50%; border:1px solid var(--line); color:var(--blue);
             display:flex; align-items:center; justify-content:center; flex-shrink:0; background:#fff; }
  .hd-price-featured { background:#0A1020; border-color:#0A1020; color:#fff; }
  .hd-footer a { color:var(--mute); text-decoration:none; font-size:.92rem; }
  .hd-footer a:hover { color:var(--blue); }
  @media (prefers-reduced-motion: reduce){ .hd *{ animation:none !important; transition:none !important; } }
`;

const fade = {
  initial: { y: 26 },
  whileInView: { y: 0 },
  viewport: { once: true, amount: 0.12 },
  transition: { duration: 0.7, ease: [0.2, 0.8, 0.2, 1] },
};

function Navbar() {
  const [open, setOpen] = useState(false);
  const links = [["#features", "Features"], ["#how", "How it works"], ["#pricing", "Pricing"]];
  return (
    <header className="fixed top-0 inset-x-0 z-50" style={{ background: "#fff", borderBottom: "1px solid #E6E7EA" }}>
      <div className="hd-wrap flex items-center justify-between" style={{ height: 68 }}>
        <Link to="/" style={{ textDecoration: "none", fontWeight: 700, fontSize: 22, letterSpacing: "-.03em", color: "#14161C" }}>
          HeDesk
        </Link>
        <nav className="hidden md:flex items-center gap-9">
          {links.map(([h, l]) => <a key={h} href={h} className="hd-navlink">{l}</a>)}
        </nav>
        <div className="hidden md:flex items-center gap-6">
          <Link to="/login" className="hd-navlink">Sign in</Link>
          <Link to="/signup" className="hd-btn hd-btn-primary" style={{ minHeight: 46, padding: ".6rem 1.5rem" }}>Start free</Link>
        </div>
        <button type="button" aria-label={open ? "Close menu" : "Open menu"} aria-expanded={open}
          onClick={() => setOpen(v => !v)} className="flex md:hidden items-center justify-center"
          style={{ width: 46, height: 46, background: "#2B8BF2", border: "none", borderRadius: 4, color: "#fff" }}>
          {open ? <X size={20} /> : <Menu size={20} />}
        </button>
      </div>
      {open && (
        <nav className="md:hidden hd-wrap" style={{ paddingBottom: 18, display: "flex", flexDirection: "column", gap: 2 }}>
          {links.map(([h, l]) => (
            <a key={h} href={h} onClick={() => setOpen(false)} className="hd-navlink" style={{ padding: ".75rem .1rem", fontSize: "1.05rem", borderTop: "1px solid #E6E7EA" }}>{l}</a>
          ))}
          <Link to="/login" onClick={() => setOpen(false)} className="hd-navlink" style={{ padding: ".75rem .1rem", fontSize: "1.05rem", borderTop: "1px solid #E6E7EA" }}>Sign in</Link>
          <Link to="/signup" onClick={() => setOpen(false)} className="hd-btn hd-btn-primary" style={{ marginTop: 10 }}>Start free — 14-day trial</Link>
        </nav>
      )}
    </header>
  );
}

function DashboardPreview() {
  const queue = [
    ["09:00", "Token 12 · Check-up", "In queue", "#1F78DC", "#E3F0FE"],
    ["09:20", "Token 13 · Follow-up", "Checked in", "#047857", "#D9F2E6"],
    ["09:40", "Token 14 · New patient", "Scheduled", "#6B707C", "#EFF0F2"],
  ];
  return (
    <div className="hd-card" style={{ overflow: "hidden", textAlign: "left", boxShadow: "0 34px 80px rgba(10,16,32,.20)" }}>
      <div className="flex items-center gap-2" style={{ padding: "11px 16px", borderBottom: "1px solid #E6E7EA", background: "#FBFCFD" }}>
        <span style={{ width: 9, height: 9, borderRadius: "50%", background: "#E5E7EB" }} />
        <span style={{ width: 9, height: 9, borderRadius: "50%", background: "#E5E7EB" }} />
        <span style={{ width: 9, height: 9, borderRadius: "50%", background: "#E5E7EB" }} />
        <span style={{ marginLeft: 8, fontSize: 12, color: "#6B707C" }}>hedesk.help/dashboard</span>
        <span style={{ marginLeft: "auto", fontSize: 10, fontWeight: 700, letterSpacing: ".12em", textTransform: "uppercase", color: "#1F78DC" }}>Preview</span>
      </div>
      <div style={{ padding: "22px 24px 24px" }}>
        <div className="flex items-baseline justify-between flex-wrap gap-2">
          <div>
            <div style={{ fontWeight: 700, fontSize: 19, letterSpacing: "-.02em" }}>Good morning</div>
            <div style={{ color: "#6B707C", fontSize: 13.5, marginTop: 2 }}>Today at your clinic, at a glance.</div>
          </div>
          <span style={{ fontSize: 12, fontWeight: 600, color: "#1F78DC", border: "1px solid #B9D9FA", borderRadius: 999, padding: "4px 12px" }}>Live queue</span>
        </div>
        <div className="grid grid-cols-3" style={{ margin: "20px 0", border: "1px solid #E6E7EA", borderRadius: 6, overflow: "hidden" }}>
          {[["Bookings", "Today"], ["Queue", "Live tokens"], ["Billing", "UPI + cash"]].map(([k, v], i) => (
            <div key={k} style={{ padding: "14px 16px", background: "#FBFCFD", borderLeft: i ? "1px solid #E6E7EA" : "none" }}>
              <div style={{ fontSize: 11, color: "#8B8E97", fontWeight: 600, textTransform: "uppercase", letterSpacing: ".08em" }}>{k}</div>
              <div style={{ fontWeight: 700, marginTop: 4, fontSize: 15 }}>{v}</div>
            </div>
          ))}
        </div>
        {queue.map(([t, n, s, c, bg]) => (
          <div key={t} className="flex items-center gap-3" style={{ padding: "11px 2px", borderTop: "1px solid #E6E7EA" }}>
            <span style={{ fontSize: 12.5, color: "#8B8E97", fontWeight: 600, width: 40 }}>{t}</span>
            <span style={{ flex: 1, fontSize: 14, fontWeight: 600 }}>{n}</span>
            <span style={{ fontSize: 11, fontWeight: 700, color: c, background: bg, borderRadius: 999, padding: "3px 10px" }}>{s}</span>
          </div>
        ))}
      </div>
    </div>
  );
}

function Hero() {
  return (
    <section style={{ paddingTop: 84 }}>
      <div className="hd-wrap">
        {/* Sky band with product preview */}
        <motion.div initial={{ y: 20 }} animate={{ y: 0 }} transition={{ duration: 0.8, ease: [0.2, 0.8, 0.2, 1] }}
          className="hd-sky" style={{ padding: "clamp(36px,6vw,72px) clamp(18px,5vw,72px) 0" }}>
          <div className="hd-cloud hd-drift" aria-hidden="true" style={{ width: 210, height: 44, top: 54, left: "6%" }} />
          <div className="hd-cloud hd-drift2" aria-hidden="true" style={{ width: 150, height: 34, top: 118, right: "7%", opacity: .85 }} />
          <div className="hd-cloud hd-drift" aria-hidden="true" style={{ width: 110, height: 26, top: 34, right: "26%", opacity: .7 }} />
          <div style={{ position: "relative", maxWidth: 860, margin: "0 auto" }}>
            <DashboardPreview />
          </div>
          <p className="hd-cue" style={{ textAlign: "center", padding: "26px 0 30px", margin: 0 }}>
            Appointments · Queue · Billing · Prescriptions
          </p>
        </motion.div>

        {/* Centred serif headline */}
        <motion.div initial={{ y: 30 }} animate={{ y: 0 }} transition={{ duration: 0.8, delay: 0.12, ease: [0.2, 0.8, 0.2, 1] }}
          style={{ textAlign: "center", padding: "clamp(52px,7vw,84px) 0 clamp(44px,6vw,68px)" }}>
          <span className="hd-eyebrow">Built for Indian clinics</span>
          <h1 className="hd-h1 hd-serif" style={{ marginTop: 22 }}>
            All-in-one clinic software<br />for <em>busy doctors</em>
          </h1>
          <p className="hd-sub" style={{ maxWidth: 620, margin: "24px auto 0" }}>
            Run your clinic. Stop managing the paperwork. Appointments, patients,
            billing and prescriptions in one simple system — from ₹699/month.
          </p>
          <div className="flex flex-wrap items-center justify-center gap-3" style={{ marginTop: 34 }}>
            <Link to="/signup" className="hd-btn hd-btn-primary">Start free trial <ArrowRight size={17} /></Link>
            <a href="#pricing" className="hd-btn hd-btn-ghost">See pricing</a>
          </div>
          <p style={{ color: "#6B707C", fontSize: ".92rem", marginTop: 20, display: "flex", gap: 20, justifyContent: "center", flexWrap: "wrap" }}>
            <span>14-day free trial</span><span>No card required</span><span>Cancel any time</span>
          </p>
        </motion.div>
      </div>

      {/* Hairline capability strip */}
      <div className="hd-strip" aria-label="HeDesk capabilities">
        {[[Calendar, "Appointments"], [Users, "Patients"], [Receipt, "Billing"], [FileText, "Prescriptions"], [Pill, "Pharmacy"], [Globe, "Microsite"]].map(([Icon, l]) => (
          <div key={l}><Icon size={16} />{l}</div>
        ))}
      </div>
    </section>
  );
}

const TABS = [
  {
    id: "clinic", label: "Clinic",
    title: <>Your whole clinic day, <em>on one screen.</em></>,
    lead: "Bookings, walk-in tokens, records and billing move together — reception and doctor always see the same live picture.",
    items: [
      [Calendar, "Appointments & queue", "Multi-doctor calendar with a live token queue. No double booking."],
      [Users, "Patient records", "Searchable history linked to every prescription and bill."],
      [Receipt, "Billing & UPI", "Patients pay from the invoice link to your own UPI ID."],
      [FileText, "Letterhead prescriptions", "Your clinic letterhead, patient details printed neatly inside."],
    ],
  },
  {
    id: "hospital", label: "Hospital",
    title: <>Small hospital, <em>proper system.</em></>,
    lead: "OPD to discharge without enterprise complexity — simple names, one patient tab, roles for every department.",
    items: [
      [Stethoscope, "OPD & emergency", "Fast registration and a clear patient flow."],
      [BedDouble, "IPD & beds", "Admissions, bed status and discharge summaries."],
      [ShieldCheck, "Staff roles", "Doctor, reception, nurse, pharmacist, lab, accountant."],
      [BarChart3, "Reports", "Footfall, revenue and department numbers every morning."],
    ],
  },
  {
    id: "grow", label: "Grow",
    title: <>Patients find you. <em>Patients return.</em></>,
    lead: "A free booking microsite and a recall list that brings patients back on time — no separate website needed.",
    items: [
      [Globe, "Free microsite", "yourclinic.hedesk.help with timings, services and booking."],
      [Clock, "Recall & follow-ups", "Due patients listed before they drift away."],
      [MessageCircle, "WhatsApp sharing", "Invoice and prescription PDFs with your clinic name."],
      [BarChart3, "Analytics", "See what is working, branch by branch, on Pro."],
    ],
  },
];

function Features() {
  const [tab, setTab] = useState(TABS[0]);
  return (
    <section id="features" style={{ padding: "clamp(72px,9vw,120px) 0", scrollMarginTop: 80 }}>
      <div className="hd-wrap grid lg:grid-cols-2 gap-12 lg:gap-20 items-start">
        <motion.div {...fade}>
          <div className="flex flex-wrap gap-1" role="tablist" aria-label="Product areas"
            style={{ border: "1px solid #E6E7EA", borderRadius: 999, padding: 4, display: "inline-flex" }}>
            {TABS.map(t => (
              <button key={t.id} role="tab" aria-selected={tab.id === t.id} className="hd-tab" onClick={() => setTab(t)}>{t.label}</button>
            ))}
          </div>
          <AnimatePresence mode="wait">
            <motion.div key={tab.id} initial={{ y: 14 }} animate={{ y: 0 }} exit={{ y: -8 }}
              transition={{ duration: 0.4, ease: [0.2, 0.8, 0.2, 1] }}>
              <h2 className="hd-h2 hd-serif" style={{ marginTop: 30 }}>{tab.title}</h2>
              <p className="hd-sub" style={{ marginTop: 18, maxWidth: 480 }}>{tab.lead}</p>
              <div style={{ marginTop: 26 }}>
                {tab.items.map(([Icon, label, desc]) => (
                  <div key={label} className="hd-list-item">
                    <span className="hd-icon"><Icon size={18} /></span>
                    <div>
                      <div style={{ fontWeight: 700, fontSize: "1.02rem" }}>{label}</div>
                      <div style={{ color: "#6B707C", fontSize: ".94rem", lineHeight: 1.6, marginTop: 2 }}>{desc}</div>
                    </div>
                  </div>
                ))}
              </div>
            </motion.div>
          </AnimatePresence>
        </motion.div>

        <motion.div {...fade} className="hd-sky" style={{ padding: "clamp(28px,4vw,48px)", minHeight: 520, display: "flex", flexDirection: "column" }}>
          <div className="hd-cloud hd-drift2" aria-hidden="true" style={{ width: 150, height: 32, top: 40, right: "10%" }} />
          <div style={{ position: "relative", marginTop: "auto", background: "#fff", borderRadius: 6, padding: "24px 26px", boxShadow: "0 24px 60px rgba(10,16,32,.16)" }}>
            <div className="flex items-center justify-between">
              <span style={{ fontWeight: 700 }}>Today’s flow</span>
              <span style={{ fontSize: 10, fontWeight: 700, letterSpacing: ".12em", textTransform: "uppercase", color: "#1F78DC" }}>Preview</span>
            </div>
            <div className="flex items-end gap-2" style={{ height: 120, marginTop: 22 }} aria-hidden="true">
              {[38, 55, 44, 72, 60, 88, 66].map((h, i) => (
                <div key={i} style={{ flex: 1, height: `${h}%`, borderRadius: "3px 3px 0 0", background: i === 5 ? "#2B8BF2" : "#D9E9FA" }} />
              ))}
            </div>
            <div className="flex justify-between" style={{ color: "#8B8E97", fontSize: 11.5, marginTop: 10 }}>
              {["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"].map(d => <span key={d}>{d}</span>)}
            </div>
            <div style={{ borderTop: "1px solid #E6E7EA", marginTop: 18, paddingTop: 16, display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: 8 }}>
              <span style={{ color: "#6B707C", fontSize: ".92rem" }}>Bookings, queue and billing — live.</span>
              <Link to="/signup" style={{ color: "#1F78DC", fontWeight: 700, textDecoration: "none", display: "inline-flex", alignItems: "center", gap: 4 }}>
                Try it free <ArrowUpRight size={15} />
              </Link>
            </div>
          </div>
        </motion.div>
      </div>
    </section>
  );
}

const STEPS = [
  ["Patient books online", "From your microsite link — share it on WhatsApp and social."],
  ["Appointment & token ready", "Walk-ins join the same live queue. No double booking."],
  ["Doctor consults", "History, notes and past prescriptions on one screen."],
  ["Prescription on letterhead", "Generated as PDF, ready to print or share."],
  ["Bill & UPI payment", "Invoice link goes to the patient; money reaches your UPI."],
  ["Follow-up scheduled", "Recall list keeps patients coming back on time."],
];

function HowItWorks() {
  return (
    <section id="how" style={{ padding: "clamp(72px,9vw,110px) 0", background: "#F6F7F9", borderTop: "1px solid #E6E7EA", borderBottom: "1px solid #E6E7EA", scrollMarginTop: 80 }}>
      <div className="hd-wrap">
        <motion.div {...fade} style={{ maxWidth: 640, marginBottom: 52 }}>
          <span className="hd-eyebrow" style={{ justifyContent: "flex-start" }}>How it works</span>
          <h2 className="hd-h2 hd-serif" style={{ marginTop: 18 }}>Six steps. <em>Zero paperwork.</em></h2>
        </motion.div>
        <div className="grid sm:grid-cols-2 lg:grid-cols-3" style={{ borderTop: "1px solid #E6E7EA", borderLeft: "1px solid #E6E7EA" }}>
          {STEPS.map(([label, desc], i) => (
            <motion.div key={label} {...fade} transition={{ ...fade.transition, delay: (i % 3) * 0.06 }}
              style={{ padding: "30px 28px 34px", borderRight: "1px solid #E6E7EA", borderBottom: "1px solid #E6E7EA", background: "#fff" }}>
              <div className="hd-serif" style={{ fontSize: "2rem", color: "#2B8BF2", lineHeight: 1 }}>{String(i + 1).padStart(2, "0")}</div>
              <div style={{ fontWeight: 700, fontSize: "1.05rem", marginTop: 16 }}>{label}</div>
              <p style={{ color: "#6B707C", fontSize: ".94rem", lineHeight: 1.65, marginTop: 8 }}>{desc}</p>
            </motion.div>
          ))}
        </div>
      </div>
    </section>
  );
}

function Microsite() {
  return (
    <section style={{ padding: "clamp(72px,9vw,120px) 0" }}>
      <div className="hd-wrap grid lg:grid-cols-2 gap-12 lg:gap-20 items-center">
        <motion.div {...fade}>
          <span className="hd-eyebrow">Online presence</span>
          <h2 className="hd-h2 hd-serif" style={{ marginTop: 18 }}>A free microsite for <em>every clinic.</em></h2>
          <p className="hd-sub" style={{ marginTop: 18, maxWidth: 480 }}>
            Patients find you, see your timings and book an appointment from your own
            HeDesk link. No separate website needed.
          </p>
          <div style={{ marginTop: 26 }}>
            {["Live appointment booking", "Your clinic details, doctors and hours", "One shareable link for WhatsApp and social"].map(f => (
              <div key={f} className="hd-list-item" style={{ alignItems: "center", padding: ".9rem 0" }}>
                <CheckCircle2 size={18} color="#1F78DC" style={{ flexShrink: 0 }} />
                <span style={{ fontWeight: 600 }}>{f}</span>
              </div>
            ))}
          </div>
          <Link to="/signup" className="hd-btn hd-btn-primary" style={{ marginTop: 30 }}>Create my clinic page <ArrowRight size={16} /></Link>
        </motion.div>
        <motion.div {...fade} className="hd-card" style={{ overflow: "hidden", boxShadow: "0 24px 60px rgba(10,16,32,.08)" }}>
          <div className="flex items-center gap-2" style={{ padding: "12px 18px", borderBottom: "1px solid #E6E7EA", background: "#FBFCFD" }}>
            <ShieldCheck size={13} color="#047857" />
            <span style={{ fontSize: 12.5, color: "#6B707C", fontWeight: 600 }}>yourclinic.hedesk.help</span>
            <span style={{ marginLeft: "auto", fontSize: 10, fontWeight: 700, letterSpacing: ".12em", textTransform: "uppercase", color: "#1F78DC" }}>Preview</span>
          </div>
          <div style={{ padding: "32px 30px" }}>
            <span className="hd-eyebrow">Your clinic</span>
            <div className="hd-serif" style={{ fontSize: "2rem", lineHeight: 1.12, marginTop: 14 }}>
              Care your patients can <em>book in seconds.</em>
            </div>
            <p style={{ color: "#6B707C", fontSize: ".94rem", marginTop: 12 }}>Open Mon–Sat · Doctors, services and timings on one page.</p>
            <div style={{ marginTop: 24, border: "1px solid #E6E7EA", borderRadius: 6, overflow: "hidden" }}>
              {["10:00 AM", "10:30 AM", "11:00 AM"].map((s, i) => (
                <div key={s} className="flex items-center justify-between" style={{
                  padding: "14px 18px", fontSize: ".94rem", fontWeight: 600,
                  borderTop: i ? "1px solid #E6E7EA" : "none",
                  background: i === 0 ? "#EFF6FF" : "#fff", color: i === 0 ? "#1F78DC" : "#3A3D45",
                }}>
                  <span>Tomorrow · {s}</span><span style={{ fontSize: ".82rem" }}>{i === 0 ? "Selected" : "Available"}</span>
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
    <section id="pricing" style={{ padding: "clamp(72px,9vw,120px) 0", background: "#F6F7F9", borderTop: "1px solid #E6E7EA", scrollMarginTop: 80 }}>
      <div className="hd-wrap">
        <motion.div {...fade} style={{ textAlign: "center", maxWidth: 680, margin: "0 auto 56px" }}>
          <span className="hd-eyebrow">Pricing</span>
          <h2 className="hd-h2 hd-serif" style={{ marginTop: 18 }}>Honest pricing. <em>No per-patient fees.</em></h2>
          <p className="hd-sub" style={{ marginTop: 16 }}>
            14-day free trial, no card required. Cancel any time.
            Annual plans: pay for 10 months, get 12.
          </p>
        </motion.div>
        <div className="grid lg:grid-cols-3 gap-5" style={{ alignItems: "stretch" }}>
          {PLANS.map((p, i) => (
            <motion.div key={p.name} {...fade} transition={{ ...fade.transition, delay: i * 0.07 }}
              className={`hd-card hd-feature ${p.featured ? "hd-price-featured" : ""}`}
              style={{ padding: "34px 30px", display: "flex", flexDirection: "column" }}>
              <div className="flex items-center justify-between">
                <span style={{ fontWeight: 700, fontSize: "1.05rem" }}>{p.name}</span>
                {p.featured && (
                  <span style={{ fontSize: ".68rem", fontWeight: 700, letterSpacing: ".12em", textTransform: "uppercase", background: "#2B8BF2", color: "#fff", padding: ".3rem .7rem", borderRadius: 999 }}>
                    Recommended
                  </span>
                )}
              </div>
              <div style={{ marginTop: 22 }}>
                <span className="hd-serif" style={{ fontSize: "3.2rem", lineHeight: 1 }}>{p.price}</span>
                <span style={{ color: p.featured ? "#9FB3D9" : "#6B707C", fontSize: ".94rem", marginLeft: 6 }}>/month</span>
              </div>
              <div style={{ fontWeight: 700, fontSize: ".9rem", color: p.featured ? "#7FC0F7" : "#1F78DC", marginTop: 10 }}>{p.annual}</div>
              <p style={{ color: p.featured ? "#C3D2EC" : "#6B707C", fontSize: ".94rem", lineHeight: 1.65, marginTop: 12 }}>{p.desc}</p>
              <div style={{ flex: 1, marginTop: 24 }}>
                {p.features.map(f => (
                  <div key={f} className="flex items-start gap-2.5"
                    style={{ fontSize: ".93rem", fontWeight: 500, padding: ".55rem 0", borderTop: `1px solid ${p.featured ? "rgba(255,255,255,.14)" : "#E6E7EA"}`, color: p.featured ? "#EAF2FF" : "#3A3D45" }}>
                    <CheckCircle2 size={16} color={p.featured ? "#7FC0F7" : "#1F78DC"} style={{ marginTop: 2, flexShrink: 0 }} />{f}
                  </div>
                ))}
              </div>
              <Link to="/signup" className={`hd-btn ${p.featured ? "hd-btn-primary" : "hd-btn-ghost"}`} style={{ width: "100%", marginTop: 28 }}>
                Start free trial
              </Link>
            </motion.div>
          ))}
        </div>
        <p style={{ textAlign: "center", color: "#6B707C", fontSize: ".94rem", marginTop: 32 }}>
          Questions? Email <a href="mailto:hello@hedesk.help" style={{ color: "#1F78DC", fontWeight: 700 }}>hello@hedesk.help</a> — setup help included on every plan.
        </p>
      </div>
    </section>
  );
}

function FinalCTA() {
  return (
    <section style={{ padding: "clamp(20px,3vw,36px) 0 0" }}>
      <div className="hd-wrap">
        <motion.div {...fade} style={{ position: "relative", overflow: "hidden", background: "#0A1020", borderRadius: 6, color: "#fff", padding: "clamp(56px,8vw,96px) clamp(28px,6vw,80px)" }}>
          <div aria-hidden="true" style={{ position: "absolute", inset: 0, background: "radial-gradient(ellipse 70% 90% at 85% -10%, rgba(43,139,242,.45), transparent 60%)" }} />
          <div style={{ position: "relative" }}>
            <h2 className="hd-serif" style={{ fontSize: "clamp(2.6rem,6vw,4.8rem)", lineHeight: 1.02, margin: 0, color: "#fff" }}>
              Turn clinic chaos<br />into <em style={{ color: "#7FC0F7" }}>calm.</em>
            </h2>
            <div className="flex flex-wrap items-end justify-between gap-6" style={{ marginTop: 40 }}>
              <p style={{ color: "#C3D2EC", maxWidth: 440, lineHeight: 1.7, margin: 0, fontSize: "1.02rem" }}>
                Start your 14-day free trial in minutes — no credit card,
                no commitment. Setup help on WhatsApp.
              </p>
              <div className="flex flex-wrap gap-3">
                <Link to="/signup" className="hd-btn hd-btn-white">Start free trial <ArrowRight size={16} /></Link>
                <a href="mailto:hello@hedesk.help?subject=HeDesk%20demo" className="hd-btn"
                  style={{ background: "transparent", color: "#fff", border: "1px solid rgba(255,255,255,.4)" }}>
                  Schedule a demo
                </a>
              </div>
            </div>
          </div>
        </motion.div>
      </div>
    </section>
  );
}

function Footer() {
  return (
    <footer className="hd-footer" style={{ padding: "56px 0 36px" }}>
      <div className="hd-wrap">
        <div className="flex flex-col md:flex-row md:items-start md:justify-between gap-10">
          <div>
            <div style={{ fontWeight: 700, fontSize: 22, letterSpacing: "-.03em", color: "#14161C" }}>HeDesk</div>
            <p style={{ color: "#6B707C", fontSize: ".92rem", lineHeight: 1.7, marginTop: 10, maxWidth: 300 }}>
              The all-in-one clinic management platform for Indian doctors and receptionists.
            </p>
          </div>
          <nav className="flex flex-wrap gap-x-12 gap-y-6" aria-label="Footer">
            {[["#features", "Features"], ["#how", "How it works"], ["#pricing", "Pricing"], ["/blog", "Blog"], ["/privacy", "Privacy"], ["/terms", "Terms"], ["/login", "Sign in"], ["mailto:hello@hedesk.help", "hello@hedesk.help"]].map(([href, label]) => (
              <a key={label} href={href}>{label}</a>
            ))}
          </nav>
        </div>
        <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-2"
          style={{ borderTop: "1px solid #E6E7EA", marginTop: 48, paddingTop: 22, color: "#8B8E97", fontSize: ".86rem" }}>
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
        <Pricing />
        <FinalCTA />
      </main>
      <Footer />
    </div>
  );
}
