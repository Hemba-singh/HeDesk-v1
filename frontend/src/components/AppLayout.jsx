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
  ChevronRight,
  Landmark,
  ClipboardList,
  Wallet,
  IndianRupee,
  History,
  Pill,
  Building2,
  UserPlus,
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
  Waypoints,
} from "lucide-react";
import { useState, useEffect } from "react";
import SearchPalette from "./SearchPalette";
import FloatingActionButton from "./FloatingActionButton";
import ProductTour from "./ProductTour";

const ALL_NAV = [
  { to: "/dashboard", label: "Dashboard", icon: LayoutDashboard, testid: "nav-dashboard", roles: ["admin", "doctor", "receptionist"] },
  { to: "/appointments", label: "Appointments", icon: Calendar, testid: "nav-appointments", roles: ["admin", "doctor", "receptionist"] },
  { to: "/queue", label: "Queue", icon: ListOrdered, testid: "nav-queue", roles: ["admin", "doctor", "receptionist", "nurse"] },
  { to: "/patients", label: "Patients", icon: Users, testid: "nav-patients", roles: ["admin", "doctor", "receptionist", "nurse", "lab_tech", "pharmacist"] },
  { to: "/schedules", label: "Schedules", icon: Clock, testid: "nav-schedules", roles: ["admin", "doctor"] },
  { to: "/reports", label: "Reports", icon: BarChart3, testid: "nav-reports", roles: ["admin", "doctor"] },
  { to: "/billing", label: "Billing", icon: Receipt, testid: "nav-billing", roles: ["admin", "doctor", "receptionist", "accountant"] },
  { to: "/pharmacy", label: "Pharmacy", icon: Pill, testid: "nav-pharmacy", roles: ["admin", "doctor", "receptionist", "pharmacist", "nurse"] },
  { to: "/hospital", label: "Hospital", icon: Building2, testid: "nav-hospital", roles: ["admin", "doctor", "receptionist"] },
];

// Account-level links, shown inside the expandable profile menu at the bottom of the sidebar
const PROFILE_NAV = [
  { to: "/team", label: "Team", icon: UsersRound, testid: "nav-team", roles: ["admin", "doctor"] },
  { to: "/billing/upgrade", label: "Subscription", icon: CreditCard, testid: "nav-subscription", roles: ["admin", "doctor", "accountant"] },
  { to: "/settings", label: "Settings", icon: SettingsIcon, testid: "nav-settings", roles: ["admin", "doctor"] },
];

// Hospital accounts get a separate HMS platform: every module is a tab of
// /hospital (except Pharmacy, which is its own page), plus the shared
// appointments/queue/patients/schedules/team/settings screens.
// Clinic accounts keep ALL_NAV exactly as before.
const HOSPITAL_ROLES = ["admin", "doctor", "receptionist", "nurse", "pharmacist", "lab_tech", "accountant"];
// GHIMS-style grouped modules (Patient / OPD / IPD / Billing / OT / Report /
// HR / Hospital Account / Service Master / Hospital Setting), rendered as
// expandable submenus in BoardUI style (white sidebar, slate/blue tokens).
const HOSPITAL_GROUPS = [
  { id: "home", label: "Home", icon: Home, items: [
    { to: "/hospital?tab=home", label: "My Home", icon: Home, testid: "nav-hospital-home", roles: HOSPITAL_ROLES },
    { to: "/hospital?tab=dashboard", label: "Hospital Dashboard", icon: LayoutDashboard, testid: "nav-hospital-dashboard", roles: HOSPITAL_ROLES },
  ]},
  { id: "patient", label: "Patient", icon: Users, items: [
    { to: "/hospital?tab=front-office", label: "New Patient / Registration", icon: UserPlus, testid: "nav-hospital-front-office", roles: ["admin", "doctor", "receptionist", "nurse"] },
    { to: "/hospital?tab=journey", label: "Patient Journey", icon: Waypoints, testid: "nav-hospital-journey", roles: HOSPITAL_ROLES },
    { to: "/patients", label: "Patients", icon: Users, testid: "nav-patients", roles: ["admin", "doctor", "receptionist", "nurse", "lab_tech", "pharmacist"] },
    { to: "/appointments", label: "Appointments", icon: Calendar, testid: "nav-appointments", roles: ["admin", "doctor", "receptionist", "nurse"] },
    { to: "/queue", label: "Queue / Token", icon: ListOrdered, testid: "nav-queue", roles: ["admin", "doctor", "receptionist", "nurse"] },
  ]},
  { id: "opd", label: "OPD", icon: Stethoscope, items: [
    { to: "/hospital?tab=opd", label: "OPD Consultation", icon: Stethoscope, testid: "nav-hospital-opd", roles: ["admin", "doctor", "receptionist", "nurse"] },
    { to: "/schedules", label: "Doctor Schedules", icon: Clock, testid: "nav-schedules", roles: ["admin", "doctor", "nurse", "lab_tech"] },
  ]},
  { id: "ipd", label: "IPD", icon: BedDouble, items: [
    { to: "/hospital?tab=ipd", label: "IPD & Beds", icon: BedDouble, testid: "nav-hospital-ipd", roles: ["admin", "doctor", "receptionist", "nurse", "accountant"] },
    { to: "/hospital?tab=nursing", label: "Nursing", icon: HeartPulse, testid: "nav-hospital-nursing", roles: ["admin", "doctor", "nurse"] },
    { to: "/hospital?tab=emergency", label: "Emergency", icon: Siren, testid: "nav-hospital-emergency", roles: ["admin", "doctor", "receptionist", "nurse"] },
  ]},
  { id: "billing", label: "Billing", icon: Receipt, items: [
    { to: "/hospital?tab=billing&bill=opd", label: "OPD Ticket & Services Billing", icon: Stethoscope, testid: "nav-billing-opd", roles: ["admin", "doctor", "receptionist", "accountant"] },
    { to: "/hospital?tab=billing&bill=lab_radio", label: "Lab & Radio Billing", icon: FlaskConical, testid: "nav-billing-lab-radio", roles: ["admin", "doctor", "receptionist", "accountant"] },
    { to: "/hospital?tab=billing&bill=dues", label: "Bill Due Collection", icon: Wallet, testid: "nav-billing-dues", roles: ["admin", "doctor", "receptionist", "accountant"] },
    { to: "/hospital?tab=billing&bill=discount", label: "Discount Request", icon: IndianRupee, testid: "nav-billing-discount", roles: ["admin", "doctor", "receptionist", "accountant"] },
    { to: "/hospital?tab=billing&bill=shares", label: "Runner / Referral Share", icon: UsersRound, testid: "nav-billing-shares", roles: ["admin", "doctor", "receptionist", "accountant"] },
    { to: "/hospital?tab=billing&bill=advance", label: "Advance Deposit", icon: Wallet, testid: "nav-billing-advance", roles: ["admin", "doctor", "receptionist", "accountant"] },
    { to: "/hospital?tab=billing&bill=emergency", label: "EMG Final Billing", icon: Siren, testid: "nav-billing-emg", roles: ["admin", "doctor", "receptionist", "accountant"] },
    { to: "/hospital?tab=billing&bill=ip", label: "IP Final Billing", icon: BedDouble, testid: "nav-billing-ip", roles: ["admin", "doctor", "receptionist", "accountant"] },
    { to: "/hospital?tab=billing&bill=history", label: "Billing History", icon: History, testid: "nav-billing-history", roles: ["admin", "doctor", "receptionist", "accountant"] },
    { to: "/hospital?tab=insurance", label: "Insurance / TPA Claims", icon: ShieldCheck, testid: "nav-hospital-insurance", roles: ["admin", "doctor", "receptionist", "accountant"] },
  ]},
  { id: "ot", label: "OT", icon: Scissors, items: [
    { to: "/hospital?tab=ot", label: "Operation Theatre", icon: Scissors, testid: "nav-hospital-ot", roles: ["admin", "doctor", "receptionist", "nurse"] },
  ]},
  { id: "diagnostics", label: "Lab, Pharmacy & Stores", icon: FlaskConical, items: [
    { to: "/hospital?tab=lab", label: "Laboratory", icon: FlaskConical, testid: "nav-hospital-lab", roles: ["admin", "doctor", "receptionist", "nurse", "lab_tech"] },
    { to: "/hospital?tab=radiology", label: "Radiology", icon: Scan, testid: "nav-hospital-radiology", roles: ["admin", "doctor", "receptionist", "nurse", "lab_tech"] },
    { to: "/pharmacy", label: "Pharmacy", icon: Pill, testid: "nav-pharmacy", roles: ["admin", "doctor", "receptionist", "pharmacist", "nurse"] },
    { to: "/hospital?tab=inventory", label: "Inventory / Central Stores", icon: Boxes, testid: "nav-hospital-inventory", roles: ["admin", "doctor", "receptionist", "nurse", "pharmacist", "lab_tech", "accountant"] },
  ]},
  { id: "report", label: "Report", icon: BarChart3, items: [
    { to: "/hospital?tab=mis", label: "MIS Reports", icon: BarChart3, testid: "nav-hospital-mis", roles: ["admin", "doctor", "accountant"] },
    { to: "/hospital?tab=audit", label: "Audit Log", icon: ScrollText, testid: "nav-hospital-audit", roles: ["admin", "doctor", "accountant"] },
  ]},
  { id: "hr", label: "HR", icon: UsersRound, items: [
    { to: "/team", label: "Team & Roles", icon: UsersRound, testid: "nav-hospital-team", roles: ["admin", "doctor"] },
  ]},
  { id: "account", label: "Hospital Account", icon: Landmark, items: [
    { to: "/billing/upgrade", label: "Subscription & Plan", icon: CreditCard, testid: "nav-hospital-subscription", roles: ["admin", "doctor", "accountant"] },
  ]},
  { id: "masters", label: "Service Master", icon: ClipboardList, items: [
    { to: "/hospital?tab=billing&bill=masters", label: "Tariffs & Packages", icon: ClipboardList, testid: "nav-billing-masters", roles: ["admin", "doctor", "receptionist", "accountant"] },
  ]},
  { id: "setting", label: "Hospital Setting", icon: SettingsIcon, items: [
    { to: "/hospital?tab=settings", label: "Hospital Settings", icon: SettingsIcon, testid: "nav-hospital-settings", roles: ["admin", "doctor"] },
  ]},
];
const HOSPITAL_NAV = HOSPITAL_GROUPS.flatMap((g) => g.items);

export default function AppLayout({ children }) {
  const { user, logout, setUser } = useAuth();
  const navigate = useNavigate();
  const location = useLocation();
  const [mobileOpen, setMobileOpen] = useState(false);
  const [searchOpen, setSearchOpen] = useState(false);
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
  // Hospital accounts get the separate HMS platform (HOSPITAL_NAV).
  // Clinic accounts keep the exact existing nav (Hospital = upsell).
  const orderedNav = isHospital ? HOSPITAL_NAV : ALL_NAV;

  // NavLink's built-in active check ignores the query string, so every
  // /hospital?tab=... link would highlight at once. Compare the tab param
  // explicitly (no tab param on /hospital means the role home tab).
  const isNavActive = (item) => {
    const [path, query] = item.to.split("?");
    if (query) {
      if (location.pathname !== path) return false;
      const want = new URLSearchParams(query);
      const current = new URLSearchParams(location.search);
      if (want.get("tab") !== (current.get("tab") || "home")) return false;
      const wantBill = want.get("bill");
      if (wantBill) return wantBill === (current.get("bill") || "opd");
      return true;
    }
    return location.pathname === path || location.pathname.startsWith(`${path}/`);
  };
  const navClass = (item) =>
    `flex items-center gap-2.5 px-3 py-2 rounded-[10px] text-[13.5px] leading-5 transition-colors duration-150 ${
      isNavActive(item)
        ? "bg-blue-50 text-blue-700 font-semibold shadow-nav-selected"
        : "font-medium text-slate-600 hover:bg-slate-100/80 hover:text-slate-900"
    }`;
  const navItems = orderedNav.filter((n) =>
    (!user?.role || n.roles.includes(user.role)) &&
    !(n.to === "/pharmacy" && user?.features?.pharmacy === false)
  );

  const visibleGroups = isHospital
    ? HOSPITAL_GROUPS.map((g) => ({ ...g, items: g.items.filter((n) =>
        (!user?.role || n.roles.includes(user.role)) &&
        !(n.to === "/pharmacy" && user?.features?.pharmacy === false)) }))
        .filter((g) => g.items.length > 0)
    : [];
  const activeGroupId = visibleGroups.find((g) => g.items.some((n) => isNavActive(n)))?.id;
  const [openGroups, setOpenGroups] = useState({});
  useEffect(() => {
    if (activeGroupId) setOpenGroups((o) => ({ ...o, [activeGroupId]: true }));
  }, [activeGroupId]);
  const toggleGroup = (id) => setOpenGroups((o) => ({ ...o, [id]: !o[id] }));

  useEffect(() => {
    document.title = isHospital
      ? "HeDesk — Hospital Management"
      : "HeDesk — Clinic Management";
  }, [isHospital]);
  const profileItems = PROFILE_NAV.filter((n) => !user?.role || n.roles.includes(user.role));

  const handleLogout = async () => {
    await logout();
    navigate("/login");
  };

  // Global Cmd/Ctrl+K shortcut to open search
  useEffect(() => {
    const onKey = (e) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        setSearchOpen(true);
      }
      if (e.key === "Escape") setSearchOpen(false);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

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
          <div className="text-xs text-slate-500">{isHospital ? "Hospital Manager" : "Practice Manager"}</div>
        </div>
      </div>

      <nav className="flex-1 min-h-0 overflow-y-auto px-3 py-3 space-y-0.5">
        {/* Global search trigger */}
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
        {isHospital ? visibleGroups.map((group) => {
          const open = !!openGroups[group.id];
          const groupActive = group.items.some((n) => isNavActive(n));
          return (
            <div key={group.id} data-testid={`nav-group-${group.id}`}>
              <button type="button" onClick={() => toggleGroup(group.id)}
                aria-expanded={open} data-testid={`nav-group-toggle-${group.id}`}
                className={`w-full flex items-center gap-2.5 px-3 py-2 rounded-[10px] text-[13.5px] leading-5 transition-colors duration-150 ${
                  groupActive ? "text-blue-700 font-semibold" : "font-medium text-slate-700 hover:bg-slate-100/80 hover:text-slate-900"}`}>
                <group.icon className="w-[18px] h-[18px] shrink-0" strokeWidth={1.75} />
                <span className="flex-1 text-left truncate">{group.label}</span>
                <ChevronRight className={`w-4 h-4 text-slate-400 shrink-0 transition-transform duration-200 ${open ? "rotate-90" : ""}`} />
              </button>
              {open && (
                <div className="ml-[21px] pl-3 border-l border-slate-200/80 space-y-0.5 py-0.5">
                  {group.items.map((item) => (
                    <NavLink key={item.testid} to={item.to} data-testid={item.testid}
                      aria-current={isNavActive(item) ? "page" : undefined}
                      onClick={() => setMobileOpen(false)}
                      className={`${navClass(item)} !px-2.5 !py-1.5 text-[13px]`}>
                      <ChevronRight className="w-3.5 h-3.5 shrink-0 opacity-60" />
                      <span className="truncate">{item.label}</span>
                    </NavLink>
                  ))}
                </div>
              )}
            </div>
          );
        }) : navItems.map((item) => (
          <NavLink
            key={item.testid}
            to={item.to}
            data-testid={item.testid}
            aria-current={isNavActive(item) ? "page" : undefined}
            onClick={() => setMobileOpen(false)}
            className={navClass(item)}
          >
            <item.icon className="w-[18px] h-[18px] shrink-0" strokeWidth={1.75} />
            <span className="truncate">{item.label}</span>
          </NavLink>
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
    <div className="flex min-h-screen bg-slate-50">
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

      <SearchPalette open={searchOpen} onOpenChange={setSearchOpen} />
      <ProductTour open={tourOpen} accountType={user?.account_type} onClose={closeTour} />
      <FloatingActionButton />
    </div>
  );
}

