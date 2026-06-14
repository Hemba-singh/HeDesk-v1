import React from "react";
import { Link, useNavigate } from "react-router-dom";
import { Button } from "../components/ui/button";
import {
  Accordion,
  AccordionContent,
  AccordionItem,
  AccordionTrigger,
} from "../components/ui/accordion";
import {
  Stethoscope,
  Calendar,
  Users,
  Receipt,
  Bell,
  ShieldCheck,
  CheckCircle2,
  ArrowRight,
  Sparkles,
  Star,
  Quote,
} from "lucide-react";
import PageMeta from "../components/PageMeta";

export default function Landing() {
  const navigate = useNavigate();

  return (
    <div className="min-h-screen bg-white">
      <PageMeta
        title="HeDesk — Clinic Management Software for Indian Doctors"
        description="HeDesk is an all-in-one clinic management platform for Indian doctors: online booking, appointment scheduling, prescriptions, billing, WhatsApp reminders and patient records. Start free."
        canonical="https://hedesk.help/"
      />
      {/* Nav */}
      <header className="border-b border-slate-200 bg-white/80 backdrop-blur sticky top-0 z-30">
        <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 py-4 flex items-center justify-between">
          <Link to="/" className="flex items-center gap-2.5" data-testid="landing-logo">
            <div
              className="w-9 h-9 rounded-lg bg-blue-600 flex items-center justify-center text-white font-bold text-base"
              style={{ fontFamily: "Manrope" }}
            >
              H
            </div>
            <span className="font-bold text-xl text-slate-900 tracking-tight" style={{ fontFamily: "Manrope" }}>
              HeDesk
            </span>
          </Link>
          <div className="flex items-center gap-3">
            <Button
              variant="ghost"
              onClick={() => navigate("/login")}
              data-testid="landing-login-btn"
              className="text-slate-700"
            >
              Login
            </Button>
            <Button
              onClick={() => navigate("/signup")}
              data-testid="landing-start-trial-btn"
              className="bg-blue-600 hover:bg-blue-700 text-white"
            >
              Start Free Trial
            </Button>
          </div>
        </div>
      </header>

      {/* Hero */}
      <section className="relative overflow-hidden">
        <div className="absolute inset-0 bg-gradient-to-br from-blue-50 via-white to-sky-50" />
        <div className="relative max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 py-20 lg:py-28">
          <div className="grid lg:grid-cols-2 gap-12 items-center">
            <div>
              <div className="inline-flex items-center gap-2 px-3 py-1.5 rounded-full bg-blue-50 border border-blue-100 text-blue-700 text-xs font-semibold mb-6">
                <Sparkles className="w-3.5 h-3.5" />
                Built for Indian clinics
              </div>
              <h1
                className="text-4xl sm:text-5xl lg:text-6xl font-bold text-slate-900 tracking-tight leading-tight"
                style={{ fontFamily: "Manrope" }}
              >
                Run your clinic.
                <br />
                <span className="brand-gradient-text">Not paperwork.</span>
              </h1>
              <p className="mt-6 text-lg text-slate-600 leading-relaxed max-w-lg">
                HeDesk is the simplest way to manage patients, appointments, prescriptions
                and billing — all in one calm, professional dashboard.
              </p>
              <div className="mt-8 flex flex-wrap gap-3">
                <Button
                  size="lg"
                  onClick={() => navigate("/signup")}
                  data-testid="hero-start-trial-btn"
                  className="bg-blue-600 hover:bg-blue-700 text-white h-12 px-6"
                >
                  Start 14-day free trial <ArrowRight className="ml-2 w-4 h-4" />
                </Button>
                {/*<Button
                  size="lg"
                  variant="outline"
                  onClick={() => navigate("/login")}
                  data-testid="hero-demo-btn"
                  className="h-12 px-6 border-slate-300"
                >
                  Try demo account
                </Button> */}
              </div>
              <div className="mt-6 flex items-center gap-6 text-sm text-slate-600">
                <div className="flex items-center gap-2">
                  <CheckCircle2 className="w-4 h-4 text-emerald-500" />
                  No credit card
                </div>
                <div className="flex items-center gap-2">
                  <CheckCircle2 className="w-4 h-4 text-emerald-500" />
                  Setup in 2 minutes
                </div>
              </div>
            </div>

            <div className="relative">
              <div className="relative rounded-2xl overflow-hidden border border-slate-200 shadow-2xl shadow-blue-500/10">
                <img
                  src="/theme.png"
                  alt="Modern clinic"
                  className="w-full h-[480px] object-cover"
                />
                <div className="absolute inset-0 bg-gradient-to-t from-blue-900/30 via-transparent to-transparent" />
              </div>
              <div className="absolute -bottom-6 -left-6 bg-white rounded-xl border border-slate-200 shadow-lg p-4 hidden md:block">
                <div className="flex items-center gap-3">
                  <div className="w-10 h-10 rounded-full bg-emerald-100 flex items-center justify-center">
                    <Calendar className="w-5 h-5 text-emerald-600" />
                  </div>
                  <div>
                    <div className="text-sm font-semibold text-slate-900">12 appointments today</div>
                    <div className="text-xs text-slate-500">Next: 11:00 AM · Priya Patel</div>
                  </div>
                </div>
              </div>
            </div>
          </div>
        </div>
      </section>

      {/* Features */}
      <section className="py-24 bg-slate-50" id="features">
        <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8">
          <div className="max-w-2xl">
            <div className="text-xs uppercase tracking-[0.2em] font-semibold text-blue-600 mb-3">
              Everything you need
            </div>
            <h2 className="text-3xl sm:text-4xl font-bold text-slate-900" style={{ fontFamily: "Manrope" }}>
              One workspace for the entire clinic
            </h2>
            <p className="mt-4 text-slate-600 text-lg">
              From the receptionist's desk to the doctor's chamber — every workflow, simplified.
            </p>
          </div>

          <div className="mt-12 grid md:grid-cols-2 lg:grid-cols-3 gap-6">
            {[
              {
                icon: Calendar,
                title: "Appointment booking",
                desc: "Daily and weekly calendar with conflict-free time slots and one-click status updates.",
              },
              {
                icon: Users,
                title: "Patient records",
                desc: "Complete history, visit notes, and prescription images — searchable in seconds.",
              },
              {
                icon: Receipt,
                title: "Smart billing",
                desc: "Auto-generated invoices, paid/unpaid tracking, and monthly revenue reports in ₹.",
              },
              {
                icon: Bell,
                title: "Reminders",
                desc: "Send appointment reminders to patients via SMS to reduce no-shows.",
              },
              {
                icon: ShieldCheck,
                title: "Multi-tenant secure",
                desc: "Each clinic's data is isolated. Role-based access for admin, doctor, receptionist.",
              },
              {
                icon: Stethoscope,
                title: "Doctor-first UX",
                desc: "Designed with Indian GPs and dentists. Clean, fast, and offline-friendly.",
              },
            ].map((f, i) => (
              <div
                key={i}
                className="bg-white rounded-xl border border-slate-200 p-6 card-hover"
                data-testid={`feature-card-${i}`}
              >
                <div className="w-11 h-11 rounded-lg bg-blue-50 flex items-center justify-center mb-4">
                  <f.icon className="w-5 h-5 text-blue-600" strokeWidth={1.75} />
                </div>
                <h3 className="font-semibold text-slate-900 text-lg mb-2" style={{ fontFamily: "Manrope" }}>
                  {f.title}
                </h3>
                <p className="text-sm text-slate-600 leading-relaxed">{f.desc}</p>
              </div>
            ))}
          </div>
        </div>
      </section>

      {/* Stats strip */}
      <section className="py-16 border-y border-slate-200 bg-white">
        <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8">
          <div className="grid grid-cols-2 md:grid-cols-4 gap-8 text-center">
            {[
              { num: "500+", label: "Clinics onboarded" },
              { num: "1.2L+", label: "Patients managed" },
              { num: "32%", label: "Less no-shows" },
              { num: "4.8/5", label: "Doctor rating" },
            ].map((s, i) => (
              <div key={i} data-testid={`stat-strip-${i}`}>
                <div className="text-3xl sm:text-4xl font-bold brand-gradient-text" style={{ fontFamily: "Manrope" }}>
                  {s.num}
                </div>
                <div className="text-sm text-slate-500 mt-1">{s.label}</div>
              </div>
            ))}
          </div>
        </div>
      </section>

      {/* Testimonials */}
      <section className="py-24 bg-white" id="testimonials">
        <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8">
          <div className="max-w-2xl mb-12">
            <div className="text-xs uppercase tracking-[0.2em] font-semibold text-blue-600 mb-3">
              Loved by clinics across India
            </div>
            <h2 className="text-3xl sm:text-4xl font-bold text-slate-900" style={{ fontFamily: "Manrope" }}>
              Doctors don't have time for clunky software.
              <br />
              <span className="text-slate-500">Here's what they say about HeDesk.</span>
            </h2>
          </div>

          <div className="grid md:grid-cols-3 gap-6">
            {[
              {
                quote: "Switched from paper registers in a week. My receptionist was checking in patients within an hour of setup. The ₹ billing finally makes sense for an Indian clinic.",
                name: "Dr. Rajesh Iyer",
                title: "General Physician, Chennai",
                avatar: "RI",
                accent: "from-blue-500 to-sky-500",
              },
              {
                quote: "I run two dental clinics. HeDesk keeps each clinic's data totally separate but I can switch between them. SMS reminders alone cut our no-shows by a third.",
                name: "Dr. Anjali Mehta",
                title: "Dentist · 2 clinics, Mumbai",
                avatar: "AM",
                accent: "from-emerald-500 to-teal-500",
                featured: true,
              },
              {
                quote: "Prescription image uploads have been a quiet game-changer. No more 'sir mujhe parchi nahi mil rahi' calls. Everything sits with the patient record.",
                name: "Dr. Prakash Reddy",
                title: "Pediatrician, Hyderabad",
                avatar: "PR",
                accent: "from-amber-500 to-orange-500",
              },
            ].map((t, i) => (
              <div
                key={i}
                className={`relative p-7 rounded-2xl border ${t.featured ? "border-blue-300 bg-gradient-to-br from-blue-50 to-sky-50 shadow-lg shadow-blue-500/10" : "border-slate-200 bg-white"} card-hover`}
                data-testid={`testimonial-${i}`}
              >
                <Quote className={`w-7 h-7 ${t.featured ? "text-blue-500" : "text-slate-300"} mb-4`} strokeWidth={1.5} />
                <p className="text-slate-700 leading-relaxed mb-6">"{t.quote}"</p>
                <div className="flex items-center gap-1 mb-4">
                  {[...Array(5)].map((_, k) => (
                    <Star key={k} className="w-4 h-4 fill-amber-400 text-amber-400" />
                  ))}
                </div>
                <div className="flex items-center gap-3">
                  <div className={`w-11 h-11 rounded-full bg-gradient-to-br ${t.accent} text-white flex items-center justify-center font-bold text-sm`}>
                    {t.avatar}
                  </div>
                  <div>
                    <div className="font-semibold text-slate-900 text-sm" style={{ fontFamily: "Manrope" }}>
                      {t.name}
                    </div>
                    <div className="text-xs text-slate-500">{t.title}</div>
                  </div>
                </div>
              </div>
            ))}
          </div>

          {/* Trust logos / endorsements */}
          <div className="mt-16 pt-10 border-t border-slate-100">
            <div className="text-center text-xs uppercase tracking-[0.2em] font-semibold text-slate-400 mb-8">
              Trusted at clinics in
            </div>
            <div className="flex flex-wrap items-center justify-center gap-x-12 gap-y-4 text-slate-400 text-lg font-semibold tracking-wide">
              {["Mumbai", "Bengaluru", "Delhi NCR", "Chennai", "Hyderabad", "Pune", "Kolkata", "Ahmedabad"].map((c) => (
                <span key={c} className="hover:text-slate-700 transition-colors">{c}</span>
              ))}
            </div>
          </div>
        </div>
      </section>

      {/* Pricing */}
      <section className="py-24" id="pricing">
        <div className="max-w-5xl mx-auto px-4 sm:px-6 lg:px-8">
          <div className="text-center max-w-2xl mx-auto">
            <div className="text-xs uppercase tracking-[0.2em] font-semibold text-blue-600 mb-3">
              Pricing
            </div>
            <h2 className="text-3xl sm:text-4xl font-bold text-slate-900" style={{ fontFamily: "Manrope" }}>
              Simple, honest pricing
            </h2>
            <p className="mt-4 text-slate-600 text-lg">
              Start with a 14-day free trial. No credit card needed.
            </p>
          </div>

          <div className="mt-12 grid md:grid-cols-2 gap-6">
            {/* Basic */}
            <div className="bg-white border border-slate-200 rounded-2xl p-8" data-testid="pricing-basic">
              <div className="text-sm font-semibold text-slate-500 uppercase tracking-wider">Basic</div>
              <div className="mt-3 flex items-baseline gap-1">
                <span className="text-5xl font-bold text-slate-900" style={{ fontFamily: "Manrope" }}>
                  ₹699
                </span>
                <span className="text-slate-500">/month</span>
              </div>
              <p className="mt-3 text-slate-600">For solo doctors and small practices.</p>
              <ul className="mt-6 space-y-3">
                {[
                  "Unlimited patients",
                  "Appointment booking",
                  "Basic billing & invoices",
                  "1 doctor account",
                  "Email support",
                ].map((f) => (
                  <li key={f} className="flex items-start gap-2 text-sm text-slate-700">
                    <CheckCircle2 className="w-4 h-4 text-emerald-500 mt-0.5 shrink-0" />
                    {f}
                  </li>
                ))}
              </ul>
              <Button
                onClick={() => navigate("/signup")}
                variant="outline"
                className="mt-8 w-full h-11 border-slate-300"
                data-testid="pricing-basic-cta"
              >
                Start Free Trial
              </Button>
            </div>

            {/* Pro */}
            <div
              className="relative bg-gradient-to-br from-blue-600 to-sky-600 text-white rounded-2xl p-8 shadow-xl shadow-blue-500/20"
              data-testid="pricing-pro"
            >
              <div className="absolute -top-3 right-6 bg-amber-400 text-amber-950 text-xs font-bold px-3 py-1 rounded-full">
                MOST POPULAR
              </div>
              <div className="text-sm font-semibold uppercase tracking-wider text-blue-100">Pro</div>
              <div className="mt-3 flex items-baseline gap-1">
                <span className="text-5xl font-bold" style={{ fontFamily: "Manrope" }}>
                  ₹899
                </span>
                <span className="text-blue-100">/month</span>
              </div>
              <p className="mt-3 text-blue-50">For multi-doctor clinics.</p>
              <ul className="mt-6 space-y-3">
                {[
                  "Everything in Basic",
                  "Unlimited doctor accounts",
                  "SMS appointment reminders",
                  "Prescription image uploads",
                  "Monthly revenue analytics",
                  "Priority support",
                ].map((f) => (
                  <li key={f} className="flex items-start gap-2 text-sm">
                    <CheckCircle2 className="w-4 h-4 text-emerald-300 mt-0.5 shrink-0" />
                    {f}
                  </li>
                ))}
              </ul>
              <Button
                onClick={() => navigate("/signup")}
                className="mt-8 w-full h-11 bg-white text-blue-700 hover:bg-blue-50"
                data-testid="pricing-pro-cta"
              >
                Start Free Trial
              </Button>
            </div>
          </div>
        </div>
      </section>

      {/* FAQ */}
      <section className="py-24 bg-slate-50" id="faq">
        <div className="max-w-3xl mx-auto px-4 sm:px-6 lg:px-8">
          <div className="text-center mb-12">
            <div className="text-xs uppercase tracking-[0.2em] font-semibold text-blue-600 mb-3">
              FAQ
            </div>
            <h2 className="text-3xl sm:text-4xl font-bold text-slate-900" style={{ fontFamily: "Manrope" }}>
              Quick answers
            </h2>
            <p className="mt-3 text-slate-600">
              Still have questions? Email us at <a href="mailto:hello@hedesk.in" className="text-blue-600 hover:underline">hello@hedesk.in</a>.
            </p>
          </div>

          <Accordion type="single" collapsible className="space-y-3" data-testid="faq-accordion">
            {[
              {
                q: "Do I need to install anything? Is there a desktop app?",
                a: "HeDesk runs entirely in your web browser — no installation, no updates, no IT support needed. It works on any laptop, tablet, or phone with internet. Many clinics use a low-cost Chromebook at the reception desk.",
              },
              {
                q: "What happens to my data? Is it safe?",
                a: "Your patient data is encrypted at rest and in transit. Each clinic has a fully isolated workspace — nobody else can see your records. We follow standard HIPAA-equivalent security practices and store data on Indian-region servers where available.",
              },
              {
                q: "Can my receptionist use it without seeing billing?",
                a: "Yes. HeDesk has three roles built in — Admin, Doctor, and Receptionist. Receptionists can book appointments, check patients in, and update records, but they cannot see invoices, revenue, or subscription details.",
              },
              {
                q: "Do the SMS reminders actually work for Indian numbers?",
                a: "Yes. We support +91 numbers natively and use a delivery-friendly SMS provider. You can also send WhatsApp reminders on the Pro plan (rolling out shortly).",
              },
              {
                q: "What if I want to leave? Can I export my data?",
                a: "Always. You own your data. Export patients, appointments, visits, and invoices to CSV at any time from the Settings page. No lock-in.",
              },
              {
                q: "Is the free trial really free? Do I need a card?",
                a: "100% free for 14 days, no credit card required. After that, pick Basic at ₹699/month or Pro at ₹899/month — or cancel and your account stays read-only so you don't lose history.",
              },
              {
                q: "What if I have multiple clinics?",
                a: "Pro plan supports unlimited doctor accounts within one clinic. For separately branded clinics or franchises, we offer multi-clinic accounts — talk to us and we'll set you up.",
              },
              {
                q: "Do you offer training and onboarding?",
                a: "Yes. Pro plans include a 30-minute onboarding call where we set up your clinic, import your existing patient list, and walk your team through the basics. Most clinics are fully live within a single afternoon.",
              },
            ].map((item, i) => (
              <AccordionItem
                key={i}
                value={`item-${i}`}
                className="bg-white border border-slate-200 rounded-xl px-5 data-[state=open]:border-blue-200 data-[state=open]:shadow-sm transition-all"
                data-testid={`faq-item-${i}`}
              >
                <AccordionTrigger className="text-left font-semibold text-slate-900 hover:no-underline py-5" style={{ fontFamily: "Manrope" }}>
                  {item.q}
                </AccordionTrigger>
                <AccordionContent className="text-slate-600 leading-relaxed pb-5">
                  {item.a}
                </AccordionContent>
              </AccordionItem>
            ))}
          </Accordion>
        </div>
      </section>

      {/* Final CTA */}
      <section className="py-20 bg-gradient-to-br from-blue-600 via-blue-700 to-sky-700 text-white relative overflow-hidden">
        <div className="absolute inset-0 opacity-20" style={{ backgroundImage: "radial-gradient(circle at 20% 50%, white 1px, transparent 1px), radial-gradient(circle at 80% 30%, white 1px, transparent 1px)", backgroundSize: "60px 60px" }} />
        <div className="relative max-w-4xl mx-auto px-4 sm:px-6 lg:px-8 text-center">
          <h2 className="text-3xl sm:text-4xl lg:text-5xl font-bold tracking-tight" style={{ fontFamily: "Manrope" }}>
            Spend less time on paperwork.
            <br />
            <span className="text-blue-100">More time with patients.</span>
          </h2>
          <p className="mt-5 text-blue-50 text-lg max-w-xl mx-auto">
            Setup takes under 2 minutes. Your team will love it. So will your accountant.
          </p>
          <div className="mt-8 flex flex-wrap items-center justify-center gap-3">
            <Button
              size="lg"
              onClick={() => navigate("/signup")}
              data-testid="cta-final-trial-btn"
              className="bg-white text-blue-700 hover:bg-blue-50 h-12 px-7 font-semibold"
            >
              Start free trial <ArrowRight className="ml-2 w-4 h-4" />
            </Button>
            {/*<Button
              size="lg"
              variant="outline"
              onClick={() => navigate("/login")}
              data-testid="cta-final-demo-btn"
              className="h-12 px-7 border-white/40 text-white hover:bg-white/10 hover:text-white bg-transparent"
            >
              Try demo account
            </Button>*/}
          </div>
          <div className="mt-6 text-sm text-blue-100/90">
            14-day trial · No credit card · Cancel anytime
          </div>
        </div>
      </section>

      {/* Footer */}
      <footer className="border-t border-slate-200 py-8 bg-white">
        <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 flex flex-col sm:flex-row items-center justify-between gap-4">
          <div className="flex items-center gap-2 text-sm text-slate-500">
            <div className="w-5 h-5 rounded-md bg-blue-600 flex items-center justify-center text-white font-bold text-[10px]" style={{ fontFamily: "Manrope" }}>H</div>
            HeDesk © {new Date().getFullYear()} · Made for Indian clinics
          </div>
          <div className="flex items-center gap-6 text-sm text-slate-500">
            <a href="#features" className="hover:text-slate-900">Features</a>
            <a href="#testimonials" className="hover:text-slate-900">Testimonials</a>
            <a href="#pricing" className="hover:text-slate-900">Pricing</a>
            <a href="#faq" className="hover:text-slate-900">FAQ</a>
            <Link to="/login" className="hover:text-slate-900">Login</Link>
          </div>
        </div>
      </footer>
    </div>
  );
}
