import React from "react";
import { Link, useNavigate } from "react-router-dom";
import { Button } from "../components/ui/button";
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
} from "lucide-react";

export default function Landing() {
  const navigate = useNavigate();

  return (
    <div className="min-h-screen bg-white">
      {/* Nav */}
      <header className="border-b border-slate-200 bg-white/80 backdrop-blur sticky top-0 z-30">
        <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 py-4 flex items-center justify-between">
          <Link to="/" className="flex items-center gap-2" data-testid="landing-logo">
            <div className="w-9 h-9 rounded-lg bg-gradient-to-br from-blue-600 to-sky-500 flex items-center justify-center">
              <Stethoscope className="w-5 h-5 text-white" strokeWidth={2} />
            </div>
            <span className="font-bold text-xl text-slate-900" style={{ fontFamily: "Manrope" }}>
              ClinicEase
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
                ClinicEase is the simplest way to manage patients, appointments, prescriptions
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
                <Button
                  size="lg"
                  variant="outline"
                  onClick={() => navigate("/login")}
                  data-testid="hero-demo-btn"
                  className="h-12 px-6 border-slate-300"
                >
                  Try demo account
                </Button>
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
                  src="https://images.unsplash.com/photo-1762625570087-6d98fca29531?crop=entropy&cs=srgb&fm=jpg&ixid=M3w4NjAzMzV8MHwxfHNlYXJjaHwxfHxtb2Rlcm4lMjBjbGluaWMlMjByZWNlcHRpb24lMjBwYXRpZW50fGVufDB8fHx8MTc3NzIyMTAwMnww&ixlib=rb-4.1.0&q=85"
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
                  ₹799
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
                  ₹1,499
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

      {/* Footer */}
      <footer className="border-t border-slate-200 py-8 bg-white">
        <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 flex flex-col sm:flex-row items-center justify-between gap-4">
          <div className="flex items-center gap-2 text-sm text-slate-500">
            <Stethoscope className="w-4 h-4" />
            ClinicEase © {new Date().getFullYear()} · Made for Indian clinics
          </div>
          <div className="flex items-center gap-6 text-sm text-slate-500">
            <a href="#features" className="hover:text-slate-900">Features</a>
            <a href="#pricing" className="hover:text-slate-900">Pricing</a>
            <Link to="/login" className="hover:text-slate-900">Login</Link>
          </div>
        </div>
      </footer>
    </div>
  );
}
