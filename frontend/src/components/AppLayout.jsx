import React from "react";
import { NavLink, useLocation, useNavigate } from "react-router-dom";
import { useAuth } from "../contexts/AuthContext";
import { api } from "../lib/api";
import { Button } from "./ui/button";
import {
  LayoutDashboard,
  Calendar,
  Users,
  Receipt,
  LogOut,
  Menu,
  X,
  CreditCard,
  Settings as SettingsIcon,
  UsersRound,
  Clock,
  BarChart3,
  ListOrdered,
  Search,
  ChevronUp,
  Pill,
  Stethoscope,
  BedDouble,
  HeartPulse,
  Siren,
  Scissors,
  FlaskConical,
  Scan,
  Boxes,
  ScrollText,
  ShieldCheck,
  HelpCircle,
  PlayCircle,
  Mail,
  Home,
  Lock,
} from "lucide-react";
import { useState, useEffect } from "react";
import SearchPalette from "./SearchPalette";
import FloatingActionButton from "./FloatingActionButton";
import ProductTour from "./ProductTour";
import BranchSwitcher from "./BranchSwitcher";
import { useEntitlements } from "../contexts/EntitlementsContext";

// Patient entry is the first priority work, so Patients sits directly
// under Dashboard in clinic nav (hospital nav already does this).
const ALL_NAV = [
  { to: "/dashboard", label: "Dashboard", icon: LayoutDashboard, testid: "nav-dashboard", roles: ["admin", "doctor", "receptionist"] },
  { to: "/patients", label: "Patients", icon: Users, testid: "nav-patients", roles: ["admin", "doctor", "receptionist", "nurse", "lab_tech", "pharmacist"] },
  { to: "/appointments", label: "Appointments", icon: Calendar, testid: "nav-appointments", roles: ["admin", "doctor", "receptionist"] },
  { to: "/queue", label: "Queue", icon: ListOrdered, testid: "nav-queue", roles: ["admin", "doctor", "receptionist", "nurse"] },
  { to: "/follow-ups", feature: "recall", label: "Follow-ups", icon: Calendar, testid: "nav-follow-ups", roles: ["admin", "doctor", "receptionist", "nurse"] },
  { to: "/packages", feature: "packages", label: "Packages", icon: Receipt, testid: "nav-packages", roles: ["admin", "doctor", "receptionist", "accountant"] },
  { to: "/schedules", label: "Schedules", icon: Clock, testid: "nav-schedules", roles: ["admin", "doctor"] },
  { to: "/reports", feature: "revenue_analytics", label: "Reports", icon: BarChart3, testid: "nav-reports", roles: ["admin", "doctor", "accountant"] },
  { to: "/billing", label: "Billing", icon: Receipt, testid: "nav-billing", roles: ["admin", "doctor", "receptionist", "accountant"] },
  { to: "/pharmacy", feature: "pharmacy", label: "Pharmacy", icon: Pill, testid: "nav-pharmacy", roles: ["admin", "doctor", "receptionist", "pharmacist", "nurse"] },
];

// Account-level links, shown inside the expandable profile menu at the bottom of the sidebar
const PROFILE_NAV = [
  { to: "/team", label: "Team", icon: UsersRound, testid: "nav-team", roles: ["admin", "doctor"] },
  { to: "/billing/upgrade", label: "Subscription", icon: CreditCard, testid: "nav-subscription", roles: ["admin", "doctor", "accountant"] },
  { to: "/settings", label: "Settings", icon: SettingsIcon, testid: "nav-settings", roles: ["admin", "doctor"] },
];

// Hospital accounts get a separate enterprise HMS platform: every module
// is a tab of /hospital. Clinic screens (appointments/queue/patients/
// schedules/clinic pharmacy/clinic settings) are NOT in hospital nav.
// Clinic accounts get ALL_NAV (clinic only, no Hospital tab).
const HOSPITAL_ROLES = ["admin", "doctor", "receptionist", "nurse", "pharmacist", "lab_tech", "accountant"];
const HOSPITAL_NAV = [
  { to: "/hospital?tab=home", label: "Dashboard", icon: Home, testid: "nav-hospital-home", group: "Main", roles: HOSPITAL_ROLES },
  { to: "/hospital?tab=patient", label: "Patient", icon: Users, testid: "nav-hospital-patient", group: "Main", roles: HOSPITAL_ROLES },
  { to: "/hospital?tab=opd", label: "OPD", icon: Stethoscope, testid: "nav-hospital-opd", group: "Patient flow", roles: ["admin", "doctor", "receptionist", "nurse"] },
  { to: "/hospital?tab=emergency", label: "Emergency", icon: Siren, testid: "nav-hospital-emergency", group: "Patient flow", roles: ["admin", "doctor", "receptionist", "nurse"] },
  { to: "/hospital?tab=ipd", label: "IPD", icon: BedDouble, testid: "nav-hospital-ipd", group: "Patient flow", roles: ["admin", "doctor", "receptionist", "nurse", "accountant"] },
  { to: "/hospital?tab=billing", label: "Billing", icon: Receipt, testid: "nav-hospital-billing", group: "Patient flow", roles: ["admin", "doctor", "receptionist", "accountant"] },
  { to: "/hospital?tab=lab", label: "Lab", icon: FlaskConical, testid: "nav-hospital-lab", group: "Clinical", roles: ["admin", "doctor", "receptionist", "nurse", "lab_tech"] },
  { to: "/hospital?tab=radiology", label: "Radiology", icon: Scan, testid: "nav-hospital-radiology", group: "Clinical", roles: ["admin", "doctor", "receptionist", "nurse", "lab_tech"] },
  { to: "/hospital?tab=pharmacy", label: "Pharmacy", icon: Pill, testid: "nav-hospital-pharmacy", group: "Clinical", roles: ["admin", "doctor", "receptionist", "pharmacist", "nurse"] },
  { to: "/hospital?tab=nursing", label: "Nursing", icon: HeartPulse, testid: "nav-hospital-nursing", group: "Clinical", roles: ["admin", "doctor", "nurse"] },
  { to: "/hospital?tab=ot", label: "OT", icon: Scissors, testid: "nav-hospital-ot", group: "Clinical", roles: ["admin", "doctor", "receptionist", "nurse"] },
  { to: "/hospital?tab=inventory", label: "Inventory", icon: Boxes, testid: "nav-hospital-inventory", group: "Operations", roles: ["admin", "doctor", "receptionist", "nurse", "pharmacist", "lab_tech", "accountant"] },
  { to: "/hospital?tab=insurance", label: "Insurance", icon: ShieldCheck, testid: "nav-hospital-insurance", group: "Operations", roles: ["admin", "doctor", "receptionist", "accountant"] },
  { to: "/hospital?tab=mis", label: "Reports", icon: BarChart3, testid: "nav-hospital-mis", group: "Operations", roles: ["admin", "doctor", "accountant"] },
  { to: "/team", label: "Team", icon: UsersRound, testid: "nav-hospital-team", group: "Admin", roles: ["admin", "doctor"] },
  { to: "/hospital?tab=audit", label: "Audit", icon: ScrollText, testid: "nav-hospital-audit", group: "Admin", roles: ["admin", "doctor", "accountant"] },
  { to: "/hospital?tab=settings", label: "Settings", icon: SettingsIcon, testid: "nav-hospital-settings", group: "Admin", roles: ["admin", "doctor"] },
];

export default function AppLayout({ children }) {
  const { hasFeature } = useEntitlements() || {};
  const { user, logout, setUser } = useAuth();
  const navigate = useNavigate();
  const location = useLocation();
  const [mobileOpen, setMobileOpen] = useState(false);
  const [searchOpen, setSearchOpen] = useState(false);
  // Never carry a dim overlay (mobile drawer / search dialog) across
  // navigation — a leftover backdrop makes the next page look dimmed.
  useEffect(() => { setMobileOpen(false); setSearchOpen(false); }, [location.pathname]);
  const [profileOpen, setProfileOpen] = useState(false);
  const [helpOpen, setHelpOpen] = useState(false);
  const [tourOpen, setTourOpen] = useState(false);

  // First-login tour: only brand-new users (tour_seen === false),
  // never during a support impersonation session.
  useEffect(() => {
    if (user && user.tour_seen === false && !user.impersonation) {
      const t = setTimeout(() => setTourOpen(true), 800);
      return () => clearTimeout(t);
    }
  }, [user?.user_id]); // eslint-disable-line react-hooks/exhaustive-deps

  // Replay from Dashboard checklist / anywhere via custom event.
  useEffect(() => {
    const start = () => setTourOpen(true);
    window.addEventListener("hedesk:start-tour", start);
    return () => window.removeEventListener("hedesk:start-tour", start);
  }, []);

  const closeTour = async () => {
    setTourOpen(false);
    document.querySelectorAll("[data-tour-highlight]").forEach((el) => { el.style.outline = ""; });
    if (user && user.tour_seen === false && !user.impersonation) {
      setUser({ ...user, tour_seen: true });
      try { await api.post("/auth/tour-seen"); } catch (e) { /* replay still works */ }
    }
  };

  const isHospital = user?.account_type === "hospital";
  // /hospital has its own patient search (Ctrl/Cmd+K palette in
  // Hospital.jsx). The clinic SearchPalette must stay out of that page,
  // otherwise one Ctrl/Cmd+K opens both searches at once.
  const onHospitalPage =
    location.pathname === "/hospital" ||
    location.pathname.startsWith("/hospital/");
  // Hospital accounts get the separate HMS platform (HOSPITAL_NAV).
  // Clinic accounts get clinic nav only — no Hospital tab (separate product).
  const orderedNav = isHospital ? HOSPITAL_NAV : ALL_NAV;

  // NavLink's built-in active check ignores the query string, so every
  // /hospital?tab=... link would highlight at once. Compare the tab param
  // explicitly (no tab param on /hospital means the role home tab).
  const isNavActive = (item) => {
    const [path, query] = item.to.split("?");
    if (query) {
      if (location.pathname !== path) return false;
      const want = new URLSearchParams(query).get("tab");
      const current = new URLSearchParams(location.search).get("tab") || "home";
      return want === current;
    }
    return location.pathname === path || location.pathname.startsWith(`${path}/`);
  };
  const navClass = (item) =>
    `flex min-h-10 items-center gap-2.5 px-3 py-2 rounded-[10px] text-[13.5px] leading-5 transition-colors duration-150 ${
      isNavActive(item)
        ? "bg-blue-50 text-blue-700 font-semibold shadow-nav-selected"
        : "font-medium text-slate-600 hover:bg-slate-100/80 hover:text-slate-900"
    }`;
  const myRole = { reception: "receptionist", lab: "lab_tech" }[user?.role] || user?.role;
  const navItems = orderedNav.filter((n) =>
    (!myRole || myRole === "super_admin" || n.roles.includes(myRole)) &&
    !(n.to === "/pharmacy" && user?.features?.pharmacy === false)
  );

  useEffect(() => {
    document.title = isHospital
      ? "HeDesk — Hospital"
      : "HeDesk — Clinic Management";
  }, [isHospital]);
  const profileSource = isHospital ? [
    { to: "/team", label: "Team", icon: UsersRound, testid: "nav-hospital-workforce", roles: ["admin", "doctor"] },
    { to: "/billing/upgrade", label: "Subscription", icon: CreditCard, testid: "nav-subscription", roles: ["admin", "doctor", "accountant"] },
    { to: "/hospital?tab=settings", label: "Settings", icon: SettingsIcon, testid: "nav-hospital-configuration", roles: ["admin", "doctor"] },
  ] : PROFILE_NAV;
  const profileItems = profileSource.filter((n) => !myRole || myRole === "super_admin" || n.roles.includes(myRole));

  const handleLogout = async () => {
    await logout();
    navigate("/login");
  };

  // Global Cmd/Ctrl+K shortcut to open search. Not registered on
  // /hospital: Hospital.jsx owns Ctrl/Cmd+K there (patient palette),
  // so only one search opens per keypress.
  useEffect(() => {
    if (onHospitalPage || isHospital) {
      setSearchOpen(false);
      return;
    }
    const onKey = (e) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        setSearchOpen(true);
      }
      if (e.key === "Escape") setSearchOpen(false);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onHospitalPage, isHospital]);

  const Sidebar = (
    <aside
      className="w-[260px] bg-white border-r border-slate-200/80 shadow-sidebar flex flex-col h-screen max-h-screen overflow-hidden sticky top-0"
      data-testid="app-sidebar"
    >
      <div className="px-5 py-5 border-b border-slate-100 flex items-center gap-2.5" data-testid="sidebar-brand">
        <img
          src="/logo.jpeg"
          alt="HeDesk"
          className="w-10 h-10 rounded-[22%] object-cover"
        />
        <div>
          <div className="font-bold text-slate-900 text-[17px] leading-tight tracking-tight">
            HeDesk
          </div>
          <div className="text-xs text-slate-500">{isHospital ? "Hospital Management" : "Practice Manager"}</div>
        </div>
      </div>

      {!isHospital && (
        <div className="pt-3">
          <BranchSwitcher canAdd={["admin", "doctor"].includes(user?.role)} />
        </div>
      )}

      <nav className="flex-1 min-h-0 overflow-y-auto px-3 py-3 space-y-0.5">
        {/* Global search trigger (clinic palette; /hospital has its
            own Search patient button + Ctrl+K palette) */}
        {!onHospitalPage && !isHospital && (
        <button
          type="button"
          onClick={() => setSearchOpen(true)}
          className="w-full flex items-center gap-2.5 px-3 py-2 mb-3 rounded-[10px] text-[13.5px] text-slate-500 bg-slate-50 hover:bg-slate-100 transition-colors border border-slate-200/80 shadow-card"
          data-testid="global-search-trigger"
          title="Search patients, appointments and more (Ctrl+K)"
        >
          <Search className="w-4 h-4" />
          <span className="flex-1 text-left">Search…</span>
          <kbd className="hidden lg:inline-flex items-center gap-0.5 text-[10px] font-mono text-slate-400 border border-slate-200 rounded px-1 py-0.5 bg-white">⌘K</kbd>
        </button>
        )}
        {navItems.map((item, index) => (
          <React.Fragment key={item.testid}>
          {isHospital && item.group && item.group !== navItems[index - 1]?.group && (
            <div className="px-3 pb-1 pt-4 text-[11px] font-semibold uppercase tracking-[0.14em] text-slate-400 first:pt-1">
              {item.group}
            </div>
          )}
          <NavLink
            to={item.to}
            data-testid={item.testid}
            aria-current={isNavActive(item) ? "page" : undefined}
            onClick={() => setMobileOpen(false)}
            className={navClass(item)}
          >
            <item.icon className={`w-[18px] h-[18px] shrink-0 ${isNavActive(item) ? "text-blue-600" : "text-slate-400"}`} strokeWidth={1.75} />
            <span className="truncate">{item.label}</span>{item.feature && hasFeature && !hasFeature(item.feature) && <Lock className="w-3.5 h-3.5 ml-auto shrink-0 opacity-70" aria-label="Pro feature" />}
          </NavLink>
          </React.Fragment>
        ))}
      </nav>

      <div className="shrink-0 px-3 pt-2 bg-white">
        {helpOpen && (
          <div className="mb-2 space-y-1" data-testid="help-menu">
            <button type="button" data-testid="help-replay-tour" title="Replay the 5-step product tour"
              onClick={() => { setHelpOpen(false); setMobileOpen(false); setTourOpen(true); }}
              className="w-full flex items-center gap-2.5 px-3 py-2 rounded-[10px] text-[13.5px] font-medium text-slate-600 hover:bg-slate-100/80 hover:text-blue-700 transition-colors">
              <PlayCircle className="w-[18px] h-[18px] shrink-0" strokeWidth={1.75} /> Replay product tour
            </button>
            <a href="mailto:hello@hedesk.help?subject=HeDesk%20help" data-testid="help-email" title="Email HeDesk support"
              className="flex items-center gap-2.5 px-3 py-2 rounded-[10px] text-[13.5px] font-medium text-slate-600 hover:bg-slate-100/80 hover:text-blue-700 transition-colors">
              <Mail className="w-[18px] h-[18px] shrink-0" strokeWidth={1.75} /> Email support
            </a>
          </div>
        )}
        <button type="button" onClick={() => setHelpOpen((v) => !v)} aria-expanded={helpOpen}
          title="Help: replay tour or contact support" data-testid="help-toggle"
          className="w-full flex items-center gap-2.5 px-3 py-2 rounded-lg text-sm font-medium text-slate-600 hover:bg-slate-50 hover:text-slate-900 transition-colors">
          <HelpCircle className="w-[18px] h-[18px] shrink-0" strokeWidth={1.75} /> Help &amp; tour
        </button>
      </div>

      <div className="shrink-0 p-3 border-t border-slate-100 bg-white">
        {profileOpen && (
          <div className="mb-2 space-y-1 max-h-[45vh] overflow-y-auto" data-testid="profile-menu">
            {profileItems.map((item) => (
              <NavLink
                key={item.testid}
                to={item.to}
                data-testid={item.testid}
                aria-current={isNavActive(item) ? "page" : undefined}
                onClick={() => {
                  setMobileOpen(false);
                  setProfileOpen(false);
                }}
                className={navClass(item)}
              >
                <item.icon className="w-[18px] h-[18px] shrink-0" strokeWidth={1.75} />
                {item.label}
              </NavLink>
            ))}
            <button
              type="button"
              onClick={handleLogout}
              className="w-full flex items-center gap-2.5 px-3 py-2 rounded-[10px] text-[13.5px] font-medium text-slate-600 hover:bg-red-50 hover:text-red-600 transition-colors"
              data-testid="logout-btn"
            >
              <LogOut className="w-[18px] h-[18px] shrink-0" strokeWidth={1.75} />
              Logout
            </button>
          </div>
        )}

        <button
          type="button"
          onClick={() => setProfileOpen((v) => !v)}
          aria-expanded={profileOpen}
          className={`w-full flex items-center gap-3 px-2 py-2 rounded-lg transition-colors text-left ${
            profileOpen ? "bg-slate-100" : "hover:bg-slate-50"
          }`}
          data-testid="profile-toggle"
          title="Account, team, subscription and settings"
        >
          <div className="w-10 h-10 rounded-full bg-gradient-to-br from-blue-600 to-sky-500 flex items-center justify-center text-white font-semibold shrink-0">
            {user?.name?.charAt(0)?.toUpperCase() || "U"}
          </div>
          <div className="flex-1 min-w-0">
            <div className="text-sm font-semibold text-slate-900 truncate" data-testid="sidebar-user-name">
              {user?.name}
            </div>
            <div className="text-xs text-slate-500 capitalize">{user?.role}{isHospital ? " · Hospital" : ""}</div>
          </div>
          <ChevronUp
            className={`w-4 h-4 text-slate-400 shrink-0 transition-transform duration-200 ${
              profileOpen ? "" : "rotate-180"
            }`}
          />
        </button>
      </div>
    </aside>
  );

  return (
    <div className={`flex min-h-screen ${isHospital ? "bg-[linear-gradient(180deg,#F8FAFC_0%,#EFF6FF_100%)]" : "bg-slate-50"}`}>
      {/* Mobile header */}
      <div className="md:hidden fixed top-0 left-0 right-0 z-40 bg-white/90 backdrop-blur border-b border-slate-200/80 shadow-card px-4 py-3 flex items-center justify-between">
        <div className="flex items-center gap-2">
          <div
            className="w-8 h-8 rounded-[10px] bg-blue-600 shadow-sm flex items-center justify-center text-white font-bold text-sm"
          >
            H
          </div>
          <span className="font-bold text-slate-900 tracking-tight">
            HeDesk
          </span>
        </div>
        <Button variant="ghost" size="icon" onClick={() => setMobileOpen(!mobileOpen)} data-testid="mobile-menu-toggle" title="Open menu" aria-label="Open menu">
          {mobileOpen ? <X className="w-5 h-5" /> : <Menu className="w-5 h-5" />}
        </Button>
      </div>

      {/* Desktop sidebar */}
      <div className="hidden md:block">{Sidebar}</div>

      {/* Mobile drawer */}
      {mobileOpen && (
        <div className="md:hidden fixed inset-0 z-30 bg-black/40" onClick={() => setMobileOpen(false)}>
          <div className="absolute left-0 top-0 h-full" onClick={(e) => e.stopPropagation()}>
            {Sidebar}
          </div>
        </div>
      )}

      {/* Main content */}
      <main className="flex-1 min-w-0 md:pt-0 pt-16">
        {user?.impersonation && (
          <div role="alert" className="sticky top-16 md:top-0 z-30 flex flex-wrap items-center gap-3 border-b border-amber-300 bg-amber-100 px-4 py-2.5 text-sm text-amber-900">
            <span>
              <b>Support session:</b> {user.impersonation.admin_email} is viewing{" "}
              {user.impersonation.clinic_name || (isHospital ? "this hospital" : "this clinic")} as {user.name} (
              {user.impersonation.mode === "full" ? "full access" : "read-only"})
              {user.impersonation.expires_at ? ` until ${new Date(user.impersonation.expires_at).toLocaleTimeString("en-IN", { hour: "numeric", minute: "2-digit" })}` : ""}.
            </span>
            <button
              type="button"
              onClick={async () => {
                try { await api.post("/auth/impersonation/end"); } catch (e) { /* cookie cleared server-side */ }
                window.location.href = "/admin";
              }}
              className="ml-auto rounded-md border border-amber-600 px-3 py-1 font-semibold hover:bg-amber-200"
            >
              End session
            </button>
          </div>
        )}
        {children}
      </main>

      {!onHospitalPage && !isHospital && (
        <SearchPalette open={searchOpen} onOpenChange={setSearchOpen} />
      )}
      <ProductTour open={tourOpen} accountType={user?.account_type} role={user?.role} onClose={closeTour} />
      <FloatingActionButton />
    </div>
  );
}

