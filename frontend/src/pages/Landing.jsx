import React, { useEffect, useState, useRef } from "react";
import { Link, useNavigate } from "react-router-dom";
import { motion, useScroll, useTransform, useInView, animate } from "framer-motion";
import {
  Stethoscope,
  Calendar,
  Users,
  Receipt,
  FileText,
  MessageCircle,
  Globe,
  BarChart3,
  ShieldCheck,
  CheckCircle2,
  ArrowRight,
  Sparkles,
  Star,
  Quote,
  ChevronRight,
  Play,
  Twitter,
  Linkedin,
  Github,
  Mail,
  ExternalLink,
  Clock,
} from "lucide-react";
import { Button } from "../components/ui/button";
import PageMeta from "../components/PageMeta";

/* =========================================================
   Background — animated gradient mesh + floating orbs
   ========================================================= */
function AnimatedBackground() {
  return (
    <div className="fixed inset-0 -z-10 overflow-hidden pointer-events-none">
      {/* Base */}
      <div className="absolute inset-0 bg-[#05060f]" />
      {/* Grid */}
      <div
        className="absolute inset-0 opacity-[0.08]"
        style={{
          backgroundImage:
            "linear-gradient(rgba(255,255,255,.1) 1px, transparent 1px), linear-gradient(90deg, rgba(255,255,255,.1) 1px, transparent 1px)",
          backgroundSize: "64px 64px",
          maskImage: "radial-gradient(ellipse 80% 60% at 50% 0%, black 30%, transparent 80%)",
        }}
      />
      {/* Orbs */}
      <div className="absolute top-[-200px] left-[10%] w-[600px] h-[600px] rounded-full bg-blue-600/20 blur-[120px] animate-float-slow" />
      <div className="absolute top-[20%] right-[5%] w-[500px] h-[500px] rounded-full bg-indigo-500/20 blur-[120px] animate-float-slower" />
      <div className="absolute bottom-[-200px] left-[40%] w-[700px] h-[700px] rounded-full bg-sky-500/15 blur-[140px] animate-float-slow" />
      {/* Noise */}
      <div
        className="absolute inset-0 opacity-[0.03] mix-blend-overlay"
        style={{
          backgroundImage:
            "url(\"data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='200' height='200'%3E%3Cfilter id='n'%3E%3CfeTurbulence type='fractalNoise' baseFrequency='0.9'/%3E%3C/filter%3E%3Crect width='100%25' height='100%25' filter='url(%23n)'/%3E%3C/svg%3E\")",
        }}
      />
    </div>
  );
}

/* =========================================================
   Floating glass navbar
   ========================================================= */
function Navbar() {
  const [scrolled, setScrolled] = useState(false);
  useEffect(() => {
    const onScroll = () => setScrolled(window.scrollY > 16);
    onScroll();
    window.addEventListener("scroll", onScroll, { passive: true });
    return () => window.removeEventListener("scroll", onScroll);
  }, []);
  const links = [
    { href: "#features", label: "Features" },
    { href: "#workflow", label: "Solutions" },
    { href: "#pricing", label: "Pricing" },
    { href: "#testimonials", label: "Testimonials" },
  ];
  return (
    <motion.header
      initial={{ y: -40, opacity: 0 }}
      animate={{ y: 0, opacity: 1 }}
      transition={{ duration: 0.6, ease: "easeOut" }}
      className={`fixed top-3 sm:top-5 left-1/2 -translate-x-1/2 z-50 w-[calc(100%-1.5rem)] sm:w-auto transition-all duration-300`}
    >
      <div
        className={`flex items-center gap-1 sm:gap-2 px-2 sm:px-3 py-2 rounded-full border border-white/10 shadow-2xl shadow-blue-900/20 backdrop-blur-xl transition-all duration-300 ${
          scrolled ? "bg-white/[0.04] scale-95" : "bg-white/[0.06] scale-100"
        }`}
        style={{ WebkitBackdropFilter: "blur(24px)" }}
      >
        <Link to="/" className="flex items-center gap-2 pl-2 pr-1 sm:pr-3" data-testid="nav-logo">
          <div className="w-7 h-7 rounded-lg bg-gradient-to-br from-blue-500 to-indigo-600 flex items-center justify-center text-white font-bold shadow-lg shadow-blue-500/40">
            H
          </div>
          <span className="text-white font-semibold tracking-tight hidden sm:block" style={{ fontFamily: "Manrope" }}>
            HeDesk
          </span>
        </Link>
        <nav className="hidden md:flex items-center gap-1">
          {links.map((l) => (
            <a
              key={l.href}
              href={l.href}
              className="px-3 py-1.5 text-sm text-slate-300 hover:text-white rounded-full hover:bg-white/[0.06] transition-colors"
            >
              {l.label}
            </a>
          ))}
        </nav>
        <Link to="/signup" className="ml-auto sm:ml-2" data-testid="nav-cta">
          <button className="px-4 py-2 rounded-full text-sm font-medium text-white bg-gradient-to-b from-blue-500 to-blue-600 shadow-lg shadow-blue-600/40 hover:shadow-blue-600/60 hover:from-blue-400 hover:to-blue-500 transition-all whitespace-nowrap">
            Book Demo
          </button>
        </Link>
      </div>
    </motion.header>
  );
}

/* =========================================================
   Animated number counter
   ========================================================= */
function CountUp({ to, suffix = "", duration = 1.8, prefix = "" }) {
  const ref = useRef(null);
  const inView = useInView(ref, { once: true, margin: "-100px" });
  const [val, setVal] = useState(0);
  useEffect(() => {
    if (!inView) return;
    const controls = animate(0, to, {
      duration,
      ease: "easeOut",
      onUpdate: (v) => setVal(Math.floor(v)),
    });
    return () => controls.stop();
  }, [inView, to, duration]);
  return (
    <span ref={ref}>
      {prefix}
      {val.toLocaleString()}
      {suffix}
    </span>
  );
}

/* =========================================================
   Hero + Dashboard showcase
   ========================================================= */
function Hero() {
  const dashboardRef = useRef(null);
  const { scrollYProgress } = useScroll({
    target: dashboardRef,
    offset: ["start end", "end start"],
  });
  const scale = useTransform(scrollYProgress, [0, 0.5, 1], [0.92, 1.0, 0.94]);
  const y = useTransform(scrollYProgress, [0, 1], [40, -80]);
  const rotateX = useTransform(scrollYProgress, [0, 0.5, 1], [12, 0, -8]);
  return (
    <section className="relative pt-32 sm:pt-40 pb-32 px-4 sm:px-6 overflow-hidden">
      <div className="max-w-6xl mx-auto text-center relative z-10">
        <motion.div
          initial={{ opacity: 0, y: 24 }}
          animate={{ opacity: 1, y: 0 }}
          transition={{ duration: 0.7, ease: "easeOut" }}
          className="inline-flex items-center gap-2 px-3.5 py-1.5 rounded-full bg-white/[0.06] border border-white/10 backdrop-blur-md text-slate-200 text-xs font-medium mb-6"
        >
          <Sparkles className="w-3.5 h-3.5 text-blue-400" />
          Built for Indian clinics · Now powering 800+ practices
        </motion.div>

        <motion.h1
          initial={{ opacity: 0, y: 32 }}
          animate={{ opacity: 1, y: 0 }}
          transition={{ duration: 0.8, ease: "easeOut", delay: 0.1 }}
          className="text-4xl sm:text-6xl lg:text-7xl font-bold text-white tracking-tight leading-[1.05]"
          style={{ fontFamily: "Manrope" }}
        >
          Run your clinic faster<br />
          <span className="bg-gradient-to-r from-blue-400 via-sky-300 to-indigo-400 bg-clip-text text-transparent">
            with one simple system.
          </span>
        </motion.h1>

        <motion.p
          initial={{ opacity: 0, y: 24 }}
          animate={{ opacity: 1, y: 0 }}
          transition={{ duration: 0.8, ease: "easeOut", delay: 0.2 }}
          className="mt-6 text-base sm:text-lg text-slate-300 max-w-2xl mx-auto leading-relaxed"
        >
          Appointments, patients, billing, prescriptions, reminders, and online booking — all in one calm, professional platform built for Indian doctors and receptionists.
        </motion.p>

        <motion.div
          initial={{ opacity: 0, y: 16 }}
          animate={{ opacity: 1, y: 0 }}
          transition={{ duration: 0.7, ease: "easeOut", delay: 0.3 }}
          className="mt-9 flex flex-col sm:flex-row items-center justify-center gap-3"
        >
          <Link to="/signup" data-testid="hero-primary-cta">
            <button className="px-6 h-12 rounded-xl text-base font-semibold text-white bg-gradient-to-b from-blue-500 to-blue-600 shadow-xl shadow-blue-600/40 hover:shadow-blue-600/70 hover:from-blue-400 hover:to-blue-500 transition-all inline-flex items-center gap-2 group">
              Start free trial
              <ArrowRight className="w-4 h-4 group-hover:translate-x-0.5 transition-transform" />
            </button>
          </Link>
          <a href="#workflow" data-testid="hero-secondary-cta">
            <button className="px-6 h-12 rounded-xl text-base font-semibold text-white bg-white/[0.06] border border-white/10 backdrop-blur-md hover:bg-white/[0.10] transition-all inline-flex items-center gap-2">
              <Play className="w-4 h-4" />
              Book demo
            </button>
          </a>
        </motion.div>

        {/* Trust badges */}
        <motion.div
          initial={{ opacity: 0 }}
          animate={{ opacity: 1 }}
          transition={{ duration: 0.7, delay: 0.5 }}
          className="mt-8 flex flex-wrap items-center justify-center gap-x-6 gap-y-2 text-xs text-slate-400"
        >
          <span className="inline-flex items-center gap-1.5"><CheckCircle2 className="w-3.5 h-3.5 text-emerald-400" /> No credit card</span>
          <span className="inline-flex items-center gap-1.5"><ShieldCheck className="w-3.5 h-3.5 text-blue-400" /> HIPAA-ready</span>
          <span className="inline-flex items-center gap-1.5"><Clock className="w-3.5 h-3.5 text-indigo-400" /> Setup in 2 minutes</span>
        </motion.div>
      </div>

      {/* Dashboard showcase */}
      <div className="mt-16 sm:mt-24 max-w-6xl mx-auto relative" ref={dashboardRef} style={{ perspective: "1500px" }}>
        <motion.div
          style={{ scale, y, rotateX }}
          className="relative"
        >
          {/* Glow ring */}
          <div className="absolute -inset-x-8 -inset-y-12 bg-gradient-to-b from-blue-500/30 to-indigo-500/0 blur-3xl rounded-[3rem] -z-10" />
          {/* Dashboard mockup */}
          <DashboardMockup />
        </motion.div>

        {/* Floating stat cards */}
        <FloatingStat top="6%" left="-3%" delay={0.4} label="Patients today" value={47} testid="stat-patients" icon={Users} accent="blue" />
        <FloatingStat top="22%" right="-4%" delay={0.6} label="Revenue" value={42850} prefix="₹" testid="stat-revenue" icon={Receipt} accent="emerald" />
        <FloatingStat bottom="20%" left="-5%" delay={0.8} label="Appointments" value={128} testid="stat-appts" icon={Calendar} accent="indigo" />
        <FloatingStat bottom="2%" right="-3%" delay={1.0} label="Follow-ups" value={18} testid="stat-followups" icon={Clock} accent="sky" />
      </div>
    </section>
  );
}

function FloatingStat({ top, bottom, left, right, label, value, prefix, delay = 0, icon: Icon, accent = "blue", testid }) {
  const colors = {
    blue: "from-blue-500/30 to-blue-700/10 text-blue-300 border-blue-400/30",
    emerald: "from-emerald-500/30 to-emerald-700/10 text-emerald-300 border-emerald-400/30",
    indigo: "from-indigo-500/30 to-indigo-700/10 text-indigo-300 border-indigo-400/30",
    sky: "from-sky-500/30 to-sky-700/10 text-sky-300 border-sky-400/30",
  }[accent];
  return (
    <motion.div
      initial={{ opacity: 0, y: 20, scale: 0.9 }}
      whileInView={{ opacity: 1, y: 0, scale: 1 }}
      viewport={{ once: true, margin: "-50px" }}
      transition={{ duration: 0.6, delay, ease: "easeOut" }}
      style={{ top, bottom, left, right }}
      className="absolute hidden lg:flex items-center gap-3 px-4 py-3 rounded-2xl border bg-white/[0.04] backdrop-blur-xl shadow-2xl shadow-black/40 z-20"
      data-testid={testid}
    >
      <div className={`w-10 h-10 rounded-xl bg-gradient-to-br ${colors} flex items-center justify-center border`}>
        <Icon className="w-5 h-5" />
      </div>
      <div className="text-left">
        <div className="text-[10px] uppercase tracking-wider text-slate-400 font-semibold">{label}</div>
        <div className="text-lg font-bold text-white" style={{ fontFamily: "Manrope" }}>
          <CountUp to={value} prefix={prefix} />
        </div>
      </div>
    </motion.div>
  );
}

/* =========================================================
   Dashboard mockup (pure CSS)
   ========================================================= */
function DashboardMockup() {
  return (
    <div className="relative rounded-2xl overflow-hidden border border-white/10 bg-gradient-to-b from-white/[0.04] to-white/[0.01] backdrop-blur-2xl shadow-[0_20px_80px_-10px_rgba(0,0,0,0.6)]" data-testid="dashboard-mockup">
      {/* Top bar */}
      <div className="flex items-center gap-2 px-4 py-3 border-b border-white/10 bg-white/[0.02]">
        <span className="w-3 h-3 rounded-full bg-red-400/70" />
        <span className="w-3 h-3 rounded-full bg-amber-400/70" />
        <span className="w-3 h-3 rounded-full bg-emerald-400/70" />
        <div className="ml-3 px-3 py-1 rounded-md bg-white/[0.06] text-[11px] text-slate-300 font-mono">app.hedesk.help/dashboard</div>
      </div>
      <div className="grid grid-cols-12 min-h-[420px] sm:min-h-[480px]">
        {/* Sidebar */}
        <aside className="col-span-3 lg:col-span-2 border-r border-white/10 bg-white/[0.02] p-3 hidden sm:block">
          <div className="space-y-1">
            {[
              ["Dashboard", true],
              ["Appointments", false],
              ["Queue", false],
              ["Patients", false],
              ["Billing", false],
              ["Prescriptions", false],
              ["Reports", false],
              ["Settings", false],
            ].map(([l, active]) => (
              <div
                key={l}
                className={`px-2.5 py-1.5 rounded-md text-[11px] ${
                  active ? "bg-blue-500/20 text-white font-medium" : "text-slate-400"
                }`}
              >
                {l}
              </div>
            ))}
          </div>
        </aside>
        {/* Main */}
        <main className="col-span-12 sm:col-span-9 lg:col-span-10 p-4 sm:p-6 space-y-4">
          <div className="flex items-center justify-between">
            <div>
              <div className="text-[11px] text-slate-400">Good morning</div>
              <div className="text-lg font-bold text-white" style={{ fontFamily: "Manrope" }}>Dr. Anjali Mehta</div>
            </div>
            <div className="hidden sm:flex items-center gap-2">
              <div className="h-8 px-3 rounded-lg bg-white/[0.06] border border-white/10 text-[11px] text-slate-300 flex items-center">⌘ K Search</div>
              <div className="h-8 w-8 rounded-full bg-gradient-to-br from-blue-500 to-indigo-600" />
            </div>
          </div>
          {/* KPI strip */}
          <div className="grid grid-cols-2 sm:grid-cols-4 gap-2 sm:gap-3">
            {[
              ["Today", "12", "+3"],
              ["Patients", "1,420", "+24"],
              ["Revenue", "₹1.03L", "+12%"],
              ["Queue", "4", "live"],
            ].map(([k, v, d]) => (
              <div key={k} className="p-3 rounded-xl bg-white/[0.03] border border-white/10">
                <div className="text-[10px] text-slate-400 uppercase tracking-wider">{k}</div>
                <div className="mt-1 text-base sm:text-lg font-bold text-white">{v}</div>
                <div className="text-[10px] text-emerald-400 mt-0.5">{d}</div>
              </div>
            ))}
          </div>
          {/* Chart + Schedule */}
          <div className="grid grid-cols-1 lg:grid-cols-3 gap-3">
            <div className="lg:col-span-2 p-4 rounded-xl bg-white/[0.03] border border-white/10 min-h-[160px]">
              <div className="flex items-center justify-between mb-3">
                <div className="text-[11px] text-slate-300 font-medium">Weekly revenue</div>
                <div className="text-[10px] text-slate-500">Last 7 days</div>
              </div>
              {/* Bar chart */}
              <div className="flex items-end justify-between h-24 gap-2">
                {[40, 65, 55, 80, 72, 95, 88].map((h, i) => (
                  <div key={i} className="flex-1 rounded-md bg-gradient-to-t from-blue-500/80 to-indigo-400/60" style={{ height: `${h}%` }} />
                ))}
              </div>
            </div>
            <div className="p-4 rounded-xl bg-white/[0.03] border border-white/10 space-y-2">
              <div className="text-[11px] text-slate-300 font-medium mb-1">Today&apos;s schedule</div>
              {[
                ["09:00", "Priya Patel", "scheduled"],
                ["10:30", "Rahul Singh", "checked-in"],
                ["11:00", "Anita Devi", "done"],
              ].map(([t, n, s]) => (
                <div key={t} className="flex items-center gap-2 p-2 rounded-lg bg-white/[0.02]">
                  <div className="text-[10px] text-slate-400 font-mono w-10">{t}</div>
                  <div className="flex-1 text-[11px] text-slate-200">{n}</div>
                  <div className={`text-[9px] px-1.5 py-0.5 rounded ${
                    s === "done" ? "bg-emerald-500/20 text-emerald-300" :
                    s === "checked-in" ? "bg-blue-500/20 text-blue-300" :
                    "bg-slate-500/20 text-slate-300"
                  }`}>{s}</div>
                </div>
              ))}
            </div>
          </div>
        </main>
      </div>
    </div>
  );
}

/* =========================================================
   Section wrapper with fade-up animation
   ========================================================= */
function Section({ id, children, className = "" }) {
  return (
    <section id={id} className={`relative py-24 sm:py-32 px-4 sm:px-6 ${className}`}>
      <div className="max-w-6xl mx-auto">{children}</div>
    </section>
  );
}

function SectionHeader({ eyebrow, title, subtitle }) {
  return (
    <div className="max-w-3xl mx-auto text-center mb-14">
      <motion.div
        initial={{ opacity: 0, y: 16 }}
        whileInView={{ opacity: 1, y: 0 }}
        viewport={{ once: true, margin: "-50px" }}
        transition={{ duration: 0.6 }}
        className="inline-block text-xs uppercase tracking-[0.2em] font-semibold text-blue-400 mb-4"
      >
        {eyebrow}
      </motion.div>
      <motion.h2
        initial={{ opacity: 0, y: 24 }}
        whileInView={{ opacity: 1, y: 0 }}
        viewport={{ once: true, margin: "-50px" }}
        transition={{ duration: 0.7 }}
        className="text-3xl sm:text-5xl font-bold text-white tracking-tight"
        style={{ fontFamily: "Manrope" }}
      >
        {title}
      </motion.h2>
      {subtitle && (
        <motion.p
          initial={{ opacity: 0 }}
          whileInView={{ opacity: 1 }}
          viewport={{ once: true, margin: "-50px" }}
          transition={{ duration: 0.7, delay: 0.1 }}
          className="mt-4 text-base sm:text-lg text-slate-400 leading-relaxed"
        >
          {subtitle}
        </motion.p>
      )}
    </div>
  );
}

/* =========================================================
   Features grid
   ========================================================= */
const FEATURES = [
  { icon: Users, title: "Patient Management", desc: "Unified records, history, and search across every clinic.", accent: "blue" },
  { icon: Calendar, title: "Appointment Scheduling", desc: "Multi-doctor calendar with smart slots and walk-in queue.", accent: "indigo" },
  { icon: Receipt, title: "Billing & Payments", desc: "Cash, UPI, Card or Bank Transfer — mark paid in one click.", accent: "emerald" },
  { icon: FileText, title: "Digital Prescriptions", desc: "Generate, sign, and share Rx as PDF or DOCX.", accent: "sky" },
  { icon: MessageCircle, title: "WhatsApp Reminders", desc: "Send confirmations and invoices via wa.me — zero SMS fees.", accent: "green" },
  { icon: Globe, title: "Clinic Microsite", desc: "Free clinicname.hedesk.help with online booking baked in.", accent: "violet" },
  { icon: BarChart3, title: "Reports & Analytics", desc: "Revenue, footfall, follow-ups — at a glance, every day.", accent: "amber" },
  { icon: ShieldCheck, title: "Staff Management", desc: "Role-based access for doctors, receptionists, and admins.", accent: "rose" },
];

const ACCENT_MAP = {
  blue: "from-blue-500/40 to-blue-700/10 text-blue-300 border-blue-400/30",
  indigo: "from-indigo-500/40 to-indigo-700/10 text-indigo-300 border-indigo-400/30",
  emerald: "from-emerald-500/40 to-emerald-700/10 text-emerald-300 border-emerald-400/30",
  sky: "from-sky-500/40 to-sky-700/10 text-sky-300 border-sky-400/30",
  green: "from-green-500/40 to-green-700/10 text-green-300 border-green-400/30",
  violet: "from-violet-500/40 to-violet-700/10 text-violet-300 border-violet-400/30",
  amber: "from-amber-500/40 to-amber-700/10 text-amber-300 border-amber-400/30",
  rose: "from-rose-500/40 to-rose-700/10 text-rose-300 border-rose-400/30",
};

function Features() {
  return (
    <Section id="features">
      <SectionHeader
        eyebrow="Features"
        title="Everything your clinic runs on, finally in one place."
        subtitle="Built from the ground up for Indian clinics — from a 1-doctor practice to multi-specialty centres."
      />
      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
        {FEATURES.map((f, i) => (
          <motion.div
            key={f.title}
            initial={{ opacity: 0, y: 24 }}
            whileInView={{ opacity: 1, y: 0 }}
            viewport={{ once: true, margin: "-50px" }}
            transition={{ duration: 0.5, delay: i * 0.05 }}
            whileHover={{ y: -6 }}
            className="group relative p-5 rounded-2xl border border-white/10 bg-white/[0.03] backdrop-blur-xl overflow-hidden"
            data-testid={`feature-${f.title.toLowerCase().replace(/[^a-z0-9]/g, "-")}`}
          >
            <div className="absolute inset-x-0 -top-px h-px bg-gradient-to-r from-transparent via-white/20 to-transparent opacity-0 group-hover:opacity-100 transition-opacity" />
            <div className={`w-10 h-10 rounded-xl bg-gradient-to-br ${ACCENT_MAP[f.accent]} flex items-center justify-center border`}>
              <f.icon className="w-5 h-5" />
            </div>
            <h3 className="mt-4 text-base font-semibold text-white" style={{ fontFamily: "Manrope" }}>{f.title}</h3>
            <p className="mt-1.5 text-sm text-slate-400 leading-relaxed">{f.desc}</p>
          </motion.div>
        ))}
      </div>
    </Section>
  );
}

/* =========================================================
   Workflow process flow
   ========================================================= */
const WORKFLOW = [
  { label: "Patient books online", icon: Globe, color: "from-blue-500/40 to-blue-700/20 text-blue-300 border-blue-400/40" },
  { label: "Appointment created", icon: Calendar, color: "from-indigo-500/40 to-indigo-700/20 text-indigo-300 border-indigo-400/40" },
  { label: "Patient arrives", icon: Users, color: "from-sky-500/40 to-sky-700/20 text-sky-300 border-sky-400/40" },
  { label: "Doctor consultation", icon: Stethoscope, color: "from-violet-500/40 to-violet-700/20 text-violet-300 border-violet-400/40" },
  { label: "Bill generated", icon: Receipt, color: "from-amber-500/40 to-amber-700/20 text-amber-300 border-amber-400/40" },
  { label: "Payment completed", icon: CheckCircle2, color: "from-emerald-500/40 to-emerald-700/20 text-emerald-300 border-emerald-400/40" },
  { label: "Follow-up scheduled", icon: Clock, color: "from-rose-500/40 to-rose-700/20 text-rose-300 border-rose-400/40" },
];

function Workflow() {
  return (
    <Section id="workflow">
      <SectionHeader
        eyebrow="Workflow"
        title="From booking to follow-up, in seven taps."
        subtitle="Every step is captured automatically — no spreadsheets, no copy-paste, no missed revenue."
      />
      <div className="relative">
        {/* Vertical connecting line */}
        <div className="absolute left-1/2 top-0 bottom-0 w-px -translate-x-1/2 bg-gradient-to-b from-transparent via-blue-500/40 to-transparent hidden md:block" />
        <div className="grid gap-4 max-w-2xl mx-auto">
          {WORKFLOW.map((step, i) => (
            <motion.div
              key={step.label}
              initial={{ opacity: 0, x: i % 2 === 0 ? -40 : 40 }}
              whileInView={{ opacity: 1, x: 0 }}
              viewport={{ once: true, margin: "-50px" }}
              transition={{ duration: 0.5, delay: i * 0.06 }}
              className="relative"
            >
              <div className="flex items-center gap-4 p-4 rounded-2xl border border-white/10 bg-white/[0.04] backdrop-blur-xl shadow-lg shadow-black/30">
                <div className={`w-12 h-12 rounded-xl bg-gradient-to-br ${step.color} border flex items-center justify-center flex-shrink-0`}>
                  <step.icon className="w-5 h-5" />
                </div>
                <div className="flex-1">
                  <div className="text-[10px] uppercase tracking-wider text-slate-500 font-semibold">Step {i + 1}</div>
                  <div className="text-base font-semibold text-white" style={{ fontFamily: "Manrope" }}>{step.label}</div>
                </div>
                <ChevronRight className="w-4 h-4 text-slate-600" />
              </div>
            </motion.div>
          ))}
        </div>
      </div>
    </Section>
  );
}

/* =========================================================
   Microsite showcase
   ========================================================= */
function Microsite() {
  return (
    <Section id="microsite">
      <SectionHeader
        eyebrow="Online presence"
        title="A free microsite for every clinic."
        subtitle="Your patients can find you, learn about you, and book — all from a custom subdomain you own."
      />
      <motion.div
        initial={{ opacity: 0, y: 40 }}
        whileInView={{ opacity: 1, y: 0 }}
        viewport={{ once: true, margin: "-50px" }}
        transition={{ duration: 0.7 }}
        className="relative max-w-4xl mx-auto"
      >
        <div className="absolute -inset-x-8 -inset-y-12 bg-gradient-to-b from-indigo-500/20 to-blue-500/0 blur-3xl rounded-[3rem] -z-10" />
        <div className="rounded-2xl border border-white/10 bg-gradient-to-b from-white/[0.04] to-white/[0.01] backdrop-blur-2xl overflow-hidden shadow-2xl">
          {/* Browser bar */}
          <div className="flex items-center gap-2 px-4 py-3 border-b border-white/10 bg-white/[0.02]">
            <span className="w-3 h-3 rounded-full bg-red-400/70" />
            <span className="w-3 h-3 rounded-full bg-amber-400/70" />
            <span className="w-3 h-3 rounded-full bg-emerald-400/70" />
            <div className="ml-3 flex-1 px-3 py-1 rounded-md bg-white/[0.06] text-[11px] text-slate-300 font-mono flex items-center gap-2">
              <ShieldCheck className="w-3 h-3 text-emerald-400" />
              sanathoi.hedesk.help
            </div>
          </div>
          {/* Microsite content */}
          <div className="grid grid-cols-1 md:grid-cols-2 min-h-[360px]">
            <div className="p-6 sm:p-10 flex flex-col justify-center bg-gradient-to-br from-blue-600/20 to-indigo-700/10">
              <div className="text-[10px] uppercase tracking-widest text-blue-300 font-semibold">Sanathoi Care</div>
              <h3 className="mt-2 text-2xl sm:text-3xl font-bold text-white" style={{ fontFamily: "Manrope" }}>
                Compassionate family care in Imphal.
              </h3>
              <p className="mt-3 text-sm text-slate-300">MG Road, Imphal · Open Mon–Sat · Dr. Anjali Mehta</p>
              <button className="mt-5 self-start px-5 py-2.5 rounded-full text-sm font-medium text-white bg-white/[0.10] border border-white/20 backdrop-blur hover:bg-white/[0.16] transition-all">
                Book appointment →
              </button>
            </div>
            <div className="p-6 sm:p-10 bg-white/[0.02] space-y-3">
              <div className="text-[10px] uppercase tracking-widest text-slate-500 font-semibold">Choose a slot</div>
              {["Tomorrow · 10:00", "Tomorrow · 10:30", "Tomorrow · 11:00", "Fri 14 · 10:00"].map((s, i) => (
                <div key={s} className={`flex items-center justify-between p-3 rounded-xl border ${i === 0 ? "bg-blue-500/15 border-blue-400/40 text-white" : "bg-white/[0.02] border-white/10 text-slate-300"}`}>
                  <span className="text-sm font-medium">{s}</span>
                  <span className="text-xs">{i === 0 ? "Selected" : "Available"}</span>
                </div>
              ))}
            </div>
          </div>
        </div>
      </motion.div>
    </Section>
  );
}

/* =========================================================
   Testimonials — auto-scrolling carousel
   ========================================================= */
const TESTIMONIALS = [
  { name: "Dr. Anjali Mehta", role: "GP · Imphal", quote: "I shut down my Excel sheets the day we switched. Patient checkout went from 12 minutes to 90 seconds.", stars: 5 },
  { name: "Dr. Rohan Patel", role: "Pediatrician · Pune", quote: "WhatsApp reminders alone cut my no-show rate by 40%. I'd pay for that feature alone.", stars: 5 },
  { name: "Sneha Iyer", role: "Receptionist · Bangalore", quote: "The walk-in queue board is genius. Patients see their token, doctors see who's next. Zero confusion.", stars: 5 },
  { name: "Dr. Karthik N.", role: "Dermatologist · Chennai", quote: "Online booking via my microsite is bringing in 30+ new patients a month. Better than any ad spend.", stars: 5 },
  { name: "Dr. Priya Sharma", role: "Multi-specialty · Delhi", quote: "HeDesk handles 4 doctors and 3 receptionists without breaking a sweat. The reports are stunning.", stars: 5 },
  { name: "Dr. Mohan Reddy", role: "Cardiologist · Hyderabad", quote: "Generating an invoice + Rx and sending both on WhatsApp takes less than a minute. Patients love it.", stars: 5 },
];

function Testimonials() {
  return (
    <Section id="testimonials">
      <SectionHeader
        eyebrow="Loved by doctors"
        title="Built with clinics across India."
        subtitle="From single-doctor practices to multi-location chains, HeDesk is the dashboard they actually open every morning."
      />
      <div className="relative overflow-hidden" style={{ maskImage: "linear-gradient(to right, transparent, black 8%, black 92%, transparent)" }}>
        <div className="flex gap-4 animate-marquee">
          {[...TESTIMONIALS, ...TESTIMONIALS].map((t, i) => (
            <div key={i} className="flex-shrink-0 w-[300px] sm:w-[360px] p-5 rounded-2xl border border-white/10 bg-white/[0.04] backdrop-blur-xl">
              <Quote className="w-5 h-5 text-blue-400/50 mb-3" />
              <div className="flex items-center gap-0.5 mb-3">
                {Array.from({ length: t.stars }).map((_, j) => (
                  <Star key={j} className="w-3.5 h-3.5 fill-amber-400 text-amber-400" />
                ))}
              </div>
              <p className="text-sm text-slate-200 leading-relaxed">&ldquo;{t.quote}&rdquo;</p>
              <div className="mt-4 pt-4 border-t border-white/10">
                <div className="text-sm font-semibold text-white">{t.name}</div>
                <div className="text-xs text-slate-400">{t.role}</div>
              </div>
            </div>
          ))}
        </div>
      </div>
    </Section>
  );
}

/* =========================================================
   Pricing
   ========================================================= */
const PLANS = [
  {
    name: "Basic",
    price: "₹699",
    sub: "/month",
    desc: "Perfect for a single-doctor practice getting started.",
    features: ["1 doctor + 1 receptionist", "Up to 500 patients", "Online booking microsite", "WhatsApp reminders", "PDF invoices"],
    cta: "Start free trial",
  },
  {
    name: "Pro",
    price: "₹899",
    sub: "/month",
    desc: "Everything growing clinics need to run on autopilot.",
    features: ["Unlimited doctors & staff", "Unlimited patients", "Custom subdomain", "Razorpay payments", "DOCX exports", "Priority support"],
    cta: "Start free trial",
    featured: true,
  },
  {
    name: "Enterprise",
    price: "Coming soon",
    sub: "",
    desc: "Multi-location chains with custom workflows and SLAs.",
    features: ["Multi-location dashboard", "Patient mobile app API", "Custom roles & audit logs", "Advanced reports", "Dedicated success manager"],
    cta: "Notify me",
    comingSoon: true,
  },
];

function Pricing() {
  return (
    <Section id="pricing">
      <SectionHeader
        eyebrow="Pricing"
        title="Honest pricing. No per-patient fees, ever."
        subtitle="Pick the plan that fits your clinic. Cancel any time, no contracts."
      />
      <div className="grid grid-cols-1 md:grid-cols-3 gap-4 max-w-5xl mx-auto items-stretch">
        {PLANS.map((p, i) => (
          <motion.div
            key={p.name}
            initial={{ opacity: 0, y: 30 }}
            whileInView={{ opacity: 1, y: 0 }}
            viewport={{ once: true, margin: "-50px" }}
            transition={{ duration: 0.6, delay: i * 0.08 }}
            whileHover={p.comingSoon ? {} : { y: -6 }}
            className={`relative flex flex-col p-6 rounded-3xl border backdrop-blur-xl overflow-hidden ${
              p.featured
                ? "bg-gradient-to-b from-blue-600/30 to-indigo-700/10 border-blue-400/40 shadow-2xl shadow-blue-600/40"
                : p.comingSoon
                ? "bg-white/[0.02] border-white/10 border-dashed"
                : "bg-white/[0.03] border-white/10"
            }`}
            data-testid={`plan-${p.name.toLowerCase()}`}
          >
            {p.featured && (
              <div className="absolute top-4 right-4 px-2.5 py-1 rounded-full bg-blue-500/30 border border-blue-400/40 text-[10px] uppercase tracking-wider font-semibold text-blue-100">
                Recommended
              </div>
            )}
            {p.comingSoon && (
              <div className="absolute top-4 right-4 px-2.5 py-1 rounded-full bg-amber-500/20 border border-amber-400/40 text-[10px] uppercase tracking-wider font-semibold text-amber-200">
                Coming soon
              </div>
            )}
            <div className="text-sm font-semibold text-slate-300">{p.name}</div>
            <div className="mt-2 flex items-baseline gap-1 min-h-[3rem]">
              {p.comingSoon ? (
                <div className="text-2xl font-bold text-slate-300" style={{ fontFamily: "Manrope" }}>Coming soon</div>
              ) : (
                <>
                  <div className="text-4xl font-bold text-white" style={{ fontFamily: "Manrope" }}>{p.price}</div>
                  <div className="text-sm text-slate-400">{p.sub}</div>
                </>
              )}
            </div>
            <p className="mt-2 text-sm text-slate-400">{p.desc}</p>
            <ul className="mt-6 space-y-2.5 flex-1">
              {p.features.map((f) => (
                <li key={f} className="flex items-start gap-2 text-sm text-slate-200">
                  <CheckCircle2 className={`w-4 h-4 mt-0.5 flex-shrink-0 ${p.comingSoon ? "text-slate-500" : "text-blue-400"}`} />
                  {f}
                </li>
              ))}
            </ul>
            {p.comingSoon ? (
              <button
                disabled
                className="mt-7 w-full h-11 rounded-xl text-sm font-semibold bg-white/[0.04] text-slate-400 border border-white/10 cursor-not-allowed"
                data-testid={`plan-cta-${p.name.toLowerCase()}`}
              >
                {p.cta}
              </button>
            ) : (
              <Link to="/signup" className="block mt-7" data-testid={`plan-cta-${p.name.toLowerCase()}`}>
                <button className={`w-full h-11 rounded-xl text-sm font-semibold transition-all ${
                  p.featured
                    ? "bg-gradient-to-b from-white to-slate-100 text-slate-900 hover:from-slate-50 hover:to-white shadow-lg"
                    : "bg-white/[0.06] text-white border border-white/10 hover:bg-white/[0.10]"
                }`}>
                  {p.cta}
                </button>
              </Link>
            )}
          </motion.div>
        ))}
      </div>
    </Section>
  );
}

/* =========================================================
   Final CTA
   ========================================================= */
function FinalCTA() {
  return (
    <section className="relative py-24 sm:py-32 px-4 sm:px-6">
      <div className="max-w-5xl mx-auto">
        <motion.div
          initial={{ opacity: 0, y: 32 }}
          whileInView={{ opacity: 1, y: 0 }}
          viewport={{ once: true, margin: "-50px" }}
          transition={{ duration: 0.7 }}
          className="relative rounded-3xl overflow-hidden border border-white/10 bg-gradient-to-br from-blue-600/30 via-indigo-700/20 to-slate-900/60 backdrop-blur-2xl p-10 sm:p-16 text-center shadow-2xl"
        >
          <div className="absolute inset-x-0 -top-32 h-64 bg-blue-500/20 blur-3xl rounded-full" />
          <h2 className="relative text-3xl sm:text-5xl font-bold text-white tracking-tight" style={{ fontFamily: "Manrope" }}>
            Ready to modernize your clinic?
          </h2>
          <p className="relative mt-4 text-base sm:text-lg text-slate-300 max-w-xl mx-auto">
            Join 800+ practices already running on HeDesk. Start free in two minutes — no credit card, no risk.
          </p>
          <div className="relative mt-8 flex flex-col sm:flex-row items-center justify-center gap-3">
            <Link to="/signup" data-testid="final-cta-trial">
              <button className="px-6 h-12 rounded-xl text-base font-semibold text-slate-900 bg-white hover:bg-slate-100 shadow-xl transition-all inline-flex items-center gap-2 group">
                Start free trial
                <ArrowRight className="w-4 h-4 group-hover:translate-x-0.5 transition-transform" />
              </button>
            </Link>
            <a href="mailto:hello@hedesk.help" data-testid="final-cta-demo">
              <button className="px-6 h-12 rounded-xl text-base font-semibold text-white bg-white/[0.08] border border-white/10 backdrop-blur-md hover:bg-white/[0.14] transition-all">
                Schedule demo
              </button>
            </a>
          </div>
        </motion.div>
      </div>
    </section>
  );
}

/* =========================================================
   Footer
   ========================================================= */
function Footer() {
  return (
    <footer className="relative border-t border-white/10 backdrop-blur-xl bg-white/[0.02] mt-16">
      <div className="max-w-6xl mx-auto px-4 sm:px-6 py-12">
        <div className="grid grid-cols-2 md:grid-cols-5 gap-8">
          <div className="col-span-2">
            <div className="flex items-center gap-2 mb-3">
              <div className="w-8 h-8 rounded-lg bg-gradient-to-br from-blue-500 to-indigo-600 flex items-center justify-center text-white font-bold">H</div>
              <span className="text-white font-semibold" style={{ fontFamily: "Manrope" }}>HeDesk</span>
            </div>
            <p className="text-sm text-slate-400 leading-relaxed max-w-xs">
              The all-in-one clinic management platform built for Indian doctors and receptionists.
            </p>
            <div className="mt-4 flex items-center gap-3">
              <a href="#" className="w-8 h-8 rounded-lg bg-white/[0.04] border border-white/10 flex items-center justify-center text-slate-400 hover:text-white hover:bg-white/[0.08] transition-colors" aria-label="Twitter"><Twitter className="w-4 h-4" /></a>
              <a href="#" className="w-8 h-8 rounded-lg bg-white/[0.04] border border-white/10 flex items-center justify-center text-slate-400 hover:text-white hover:bg-white/[0.08] transition-colors" aria-label="LinkedIn"><Linkedin className="w-4 h-4" /></a>
              <a href="#" className="w-8 h-8 rounded-lg bg-white/[0.04] border border-white/10 flex items-center justify-center text-slate-400 hover:text-white hover:bg-white/[0.08] transition-colors" aria-label="GitHub"><Github className="w-4 h-4" /></a>
            </div>
          </div>
          <div>
            <div className="text-xs uppercase tracking-wider text-slate-500 font-semibold mb-3">Product</div>
            <ul className="space-y-2 text-sm">
              <li><a href="#features" className="text-slate-300 hover:text-white">Features</a></li>
              <li><a href="#workflow" className="text-slate-300 hover:text-white">Workflow</a></li>
              <li><a href="#pricing" className="text-slate-300 hover:text-white">Pricing</a></li>
              <li><Link to="/signup" className="text-slate-300 hover:text-white">Start free</Link></li>
            </ul>
          </div>
          <div>
            <div className="text-xs uppercase tracking-wider text-slate-500 font-semibold mb-3">Company</div>
            <ul className="space-y-2 text-sm">
              <li><a href="#testimonials" className="text-slate-300 hover:text-white">Testimonials</a></li>
              <li><a href="#" className="text-slate-300 hover:text-white">Blog</a></li>
              <li><a href="#" className="text-slate-300 hover:text-white">Privacy</a></li>
              <li><a href="#" className="text-slate-300 hover:text-white">Terms</a></li>
            </ul>
          </div>
          <div>
            <div className="text-xs uppercase tracking-wider text-slate-500 font-semibold mb-3">Contact</div>
            <ul className="space-y-2 text-sm">
              <li><a href="mailto:hello@hedesk.help" className="text-slate-300 hover:text-white inline-flex items-center gap-1.5"><Mail className="w-3 h-3" /> hello@hedesk.help</a></li>
              <li><Link to="/login" className="text-slate-300 hover:text-white">Sign in</Link></li>
              <li><a href="#" className="text-slate-300 hover:text-white inline-flex items-center gap-1.5">Support <ExternalLink className="w-3 h-3" /></a></li>
            </ul>
          </div>
        </div>
        <div className="mt-10 pt-6 border-t border-white/10 flex flex-col sm:flex-row items-center justify-between gap-3">
          <p className="text-xs text-slate-500">© {new Date().getFullYear()} HeDesk. Built with care for Indian clinics.</p>
          <p className="text-xs text-slate-500">Made in India · For India</p>
        </div>
      </div>
    </footer>
  );
}

/* =========================================================
   Root export
   ========================================================= */
export default function Landing() {
  const navigate = useNavigate();
  useEffect(() => {
    document.documentElement.style.scrollBehavior = "smooth";
    return () => { document.documentElement.style.scrollBehavior = ""; };
  }, []);
  return (
    <div className="min-h-screen text-white relative" data-testid="landing-root">
      <PageMeta
        title="HeDesk — Clinic Management Software for Indian Doctors"
        description="HeDesk is an all-in-one clinic management platform for Indian doctors: online booking, appointment scheduling, prescriptions, billing, WhatsApp reminders and patient records. Start free."
        canonical="https://hedesk.help/"
      />
      <AnimatedBackground />
      <Navbar />
      <Hero />
      <Features />
      <Workflow />
      <Microsite />
      <Testimonials />
      <Pricing />
      <FinalCTA />
      <Footer />
    </div>
  );
}
