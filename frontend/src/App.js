import React, { useEffect } from "react";
import "@/App.css";
import { BrowserRouter, Routes, Route, useLocation, Navigate } from "react-router-dom";
import { Toaster, toast } from "sonner";
import { AuthProvider, useAuth } from "./contexts/AuthContext";
import { EntitlementsProvider } from "./contexts/EntitlementsContext";
import { setPaymentRequiredHandler } from "./lib/api";
import ProtectedRoute from "./components/ProtectedRoute";
import AppLayout from "./components/AppLayout";
import LockedFeature from "./components/LockedFeature";
import ErrorBoundary from "./components/ErrorBoundary";
import Landing from "./pages/Landing";
import Login from "./pages/Login";
import Signup from "./pages/Signup";
import AuthCallback from "./pages/AuthCallback";
import Dashboard from "./pages/Dashboard";
import Appointments from "./pages/Appointments";
import Patients from "./pages/Patients";
import FollowUps from "./pages/FollowUps";
import Packages from "./pages/Packages";
import PatientDetail from "./pages/PatientDetail";
import Billing from "./pages/Billing";
import BillingUpgrade from "./pages/BillingUpgrade";
import PlatformAdmin from "./pages/PlatformAdmin";
import ForgotPassword from "./pages/ForgotPassword";
import ResetPassword from "./pages/ResetPassword";
import VerifyEmail from "./pages/VerifyEmail";
import Settings from "./pages/Settings";
import BillingNew from "./pages/BillingNew";
import Team from "./pages/Team";
import Schedules from "./pages/Schedules";
import Reports from "./pages/Reports";
import Queue from "./pages/Queue";
import Pharmacy from "./pages/Pharmacy";
import Hospital from "./pages/hospital/Hospital";
import PublicInvoice from "./pages/PublicInvoice";
import PublicPrescription from "./pages/PublicPrescription";
import MicrositeLayout from "./pages/microsite/MicrositeLayout";
import MicrositeHome from "./pages/microsite/MicrositeHome";
import MicrositeAbout from "./pages/microsite/MicrositeAbout";
import MicrositeDoctors from "./pages/microsite/MicrositeDoctors";
import MicrositeServices from "./pages/microsite/MicrositeServices";
import MicrositeContact from "./pages/microsite/MicrositeContact";
import MicrositeBook from "./pages/microsite/MicrositeBook";
import Privacy from "./pages/Privacy";
import Terms from "./pages/Terms";
import BlogIndex from "./pages/blog/BlogIndex";
import BlogPost from "./pages/blog/BlogPost";

// Home screen per clinic role, so a role that cannot open a page lands
// somewhere it CAN use instead of bouncing to a dashboard it also
// cannot open (pharmacist -> Pharmacy, accountant -> Billing, ...).
export function roleHome(user) {
  if (user?.role === "super_admin") return "/admin";
  if (user?.account_type === "hospital") return "/hospital";
  switch (user?.role) {
    case "pharmacist": return "/pharmacy";
    case "accountant": return "/billing";
    case "nurse": return "/queue";
    case "lab_tech": return "/patients";
    default: return "/dashboard";
  }
}

// Route access mirrors AppLayout nav visibility: every nav item a role
// can see must open, and no role lands on a dead-end screen.
// `hospitalAllow` applies instead of `allow` for hospital accounts
// (their staff roles use the /hospital platform, not clinic screens).
function RoleGuard({ children, allow, hospitalAllow, hospitalOk }) {
  const { user } = useAuth();
  // Clinic/hospital separation: hospital accounts use /hospital (plus
  // shared Team/Subscription marked hospitalOk); clinic accounts
  // never open the hospital platform.
  if (user?.account_type === "hospital" && !hospitalAllow && !hospitalOk) {
    return <Navigate to="/hospital" replace />;
  }
  if (user && user.account_type !== "hospital" && hospitalAllow) {
    return <Navigate to={roleHome(user)} replace />;
  }
  const allowed =
    user?.account_type === "hospital" && hospitalAllow ? hospitalAllow : allow;
  if (user && allowed && !allowed.includes(user.role)) {
    return <Navigate to={roleHome(user)} replace />;
  }
  return children;
}

// Super admin landing redirect
function PostLoginRedirect() {
  const { user, loading } = useAuth();
  if (loading) return null;
  if (user?.role === "super_admin") return <Navigate to="/admin" replace />;
  return <Navigate to={roleHome(user)} replace />;
}

// Subdomain microsite detection — if host is <slug>.hedesk.in render microsite at root
function detectMicrositeSlug() {
  if (typeof window === "undefined") return null;
  const host = window.location.hostname;
  // Match {slug}.hedesk.in or {slug}.hedesk.help (any future apex), but NOT www/app/admin
  const m = host.match(/^([a-z0-9-]+)\.(hedesk\.(in|help))$/i);
  if (!m) return null;
  const candidate = m[1].toLowerCase();
  if (["www", "app", "admin", "adm", "api", "dashboard", "help"].includes(candidate)) return null;
  return candidate;
}

function AppRouter() {
  const location = useLocation();
  useEffect(() => {
    const privatePaths = [
      "/dashboard", "/appointments", "/patients", "/billing", "/team",
      "/schedules", "/reports", "/queue", "/pharmacy", "/settings", "/admin",
      "/hospital", "/follow-ups", "/packages",
      "/post-login",
    ];
    const privateRoute = privatePaths.some((path) =>
      location.pathname === path || location.pathname.startsWith(`${path}/`)
    );
    let robots = document.querySelector('meta[name="robots"]');
    if (!robots) {
      robots = document.createElement("meta");
      robots.setAttribute("name", "robots");
      document.head.appendChild(robots);
    }
    robots.setAttribute("content", privateRoute ? "noindex, nofollow" : "index, follow, max-image-preview:large");
  }, [location.pathname]);
  if (location.hash?.includes("session_id=")) {
    return <AuthCallback />;
  }
  const micrositeSlug = detectMicrositeSlug();
  if (micrositeSlug) {
    // Strip leading slash from path so microsite sub-routes work via base path = /
    const sub = location.pathname.replace(/^\/+/, "");
    return (
      <Routes>
        <Route path="/" element={<MicrositeLayout subdomainSlug={micrositeSlug} />}>
          <Route index element={<MicrositeHome />} />
          <Route path="about" element={<MicrositeAbout />} />
          <Route path="doctors" element={<MicrositeDoctors />} />
          <Route path="services" element={<MicrositeServices />} />
          <Route path="contact" element={<MicrositeContact />} />
          <Route path="book" element={<MicrositeBook />} />
        </Route>
        <Route path="*" element={<Navigate to="/" replace />} />
      </Routes>
    );
  }

  return (
    <Routes>
      <Route path="/" element={<Landing />} />
      <Route path="/login" element={<Login />} />
      <Route path="/signup" element={<Signup />} />
      <Route path="/register" element={<Navigate to="/signup" replace />} />
      <Route path="/forgot-password" element={<ForgotPassword />} />
      <Route path="/reset-password" element={<ResetPassword />} />
      <Route path="/verify-email" element={<VerifyEmail />} />
      <Route path="/privacy" element={<Privacy />} />
      <Route path="/terms" element={<Terms />} />
      <Route path="/blog" element={<BlogIndex />} />
      <Route path="/blog/:slug" element={<BlogPost />} />
      <Route path="/invoice/:token" element={<PublicInvoice />} />
      <Route path="/prescription/:token" element={<PublicPrescription />} />
      {/* Public clinic microsite */}
      <Route path="/c/:slug" element={<MicrositeLayout />}>
        <Route index element={<MicrositeHome />} />
        <Route path="about" element={<MicrositeAbout />} />
        <Route path="doctors" element={<MicrositeDoctors />} />
        <Route path="services" element={<MicrositeServices />} />
        <Route path="contact" element={<MicrositeContact />} />
        <Route path="book" element={<MicrositeBook />} />
      </Route>

      <Route path="/admin" element={<PlatformAdmin />} />

      <Route
        path="/post-login"
        element={
          <ProtectedRoute>
            <PostLoginRedirect />
          </ProtectedRoute>
        }
      />

      <Route
        path="/dashboard"
        element={
          <ProtectedRoute>
            <RoleGuard allow={["admin", "doctor", "receptionist"]}>
              <AppLayout><Dashboard /></AppLayout>
            </RoleGuard>
          </ProtectedRoute>
        }
      />
      <Route
        path="/appointments"
        element={
          <ProtectedRoute>
            <RoleGuard allow={["admin", "doctor", "receptionist"]}>
              <AppLayout><Appointments /></AppLayout>
            </RoleGuard>
          </ProtectedRoute>
        }
      />
      <Route
        path="/patients"
        element={
          <ProtectedRoute>
            <RoleGuard allow={["admin", "doctor", "receptionist", "nurse", "lab_tech", "pharmacist"]}>
              <AppLayout><Patients /></AppLayout>
            </RoleGuard>
          </ProtectedRoute>
        }
      />
      <Route
        path="/patients/:id"
        element={
          <ProtectedRoute>
            <RoleGuard allow={["admin", "doctor", "receptionist", "nurse", "lab_tech", "pharmacist"]}>
              <AppLayout><PatientDetail /></AppLayout>
            </RoleGuard>
          </ProtectedRoute>
        }
      />
      <Route
        path="/billing"
        element={
          <ProtectedRoute>
            <RoleGuard allow={["admin", "doctor", "receptionist", "accountant"]}>
              <AppLayout><Billing /></AppLayout>
            </RoleGuard>
          </ProtectedRoute>
        }
      />
      <Route
        path="/billing/new"
        element={
          <ProtectedRoute>
            <RoleGuard allow={["admin", "doctor", "receptionist", "accountant"]}>
              <AppLayout><BillingNew /></AppLayout>
            </RoleGuard>
          </ProtectedRoute>
        }
      />
      <Route
        path="/billing/upgrade"
        element={
          <ProtectedRoute>
            <RoleGuard allow={["admin", "doctor", "accountant"]} hospitalOk>
              <AppLayout><BillingUpgrade /></AppLayout>
            </RoleGuard>
          </ProtectedRoute>
        }
      />
      <Route
        path="/team"
        element={
          <ProtectedRoute>
            <RoleGuard allow={["admin", "doctor"]} hospitalOk>
              <AppLayout><Team /></AppLayout>
            </RoleGuard>
          </ProtectedRoute>
        }
      />
      <Route
        path="/schedules"
        element={
          <ProtectedRoute>
            <RoleGuard allow={["admin", "doctor"]}>
              <AppLayout><Schedules /></AppLayout>
            </RoleGuard>
          </ProtectedRoute>
        }
      />
      <Route
        path="/reports"
        element={
          <ProtectedRoute>
            <RoleGuard allow={["admin", "doctor", "accountant"]}>
              <AppLayout><LockedFeature feature="revenue_analytics"><Reports /></LockedFeature></AppLayout>
            </RoleGuard>
          </ProtectedRoute>
        }
      />
      <Route
        path="/queue"
        element={
          <ProtectedRoute>
            <RoleGuard allow={["admin", "doctor", "receptionist", "nurse"]}>
              <AppLayout><Queue /></AppLayout>
            </RoleGuard>
          </ProtectedRoute>
        }
      />
      <Route
        path="/pharmacy"
        element={
          <ProtectedRoute>
            <RoleGuard allow={["admin", "doctor", "receptionist", "pharmacist", "nurse"]}>
              <AppLayout><LockedFeature feature="pharmacy"><Pharmacy /></LockedFeature></AppLayout>
            </RoleGuard>
          </ProtectedRoute>
        }
      />
      <Route
        path="/hospital"
        element={
          <ProtectedRoute>
            <RoleGuard allow={["admin", "doctor", "receptionist"]} hospitalAllow={["admin", "doctor", "receptionist", "nurse", "pharmacist", "lab_tech", "accountant"]}>
              <AppLayout><Hospital /></AppLayout>
            </RoleGuard>
          </ProtectedRoute>
        }
      />
      <Route
        path="/settings"
        element={
          <ProtectedRoute>
            <RoleGuard allow={["admin", "doctor"]}>
              <AppLayout><Settings /></AppLayout>
            </RoleGuard>
          </ProtectedRoute>
        }
      />
      {/* Document-template upload removed: letterhead only (Settings). Old links land there. */}
      <Route path="/settings/templates" element={<Navigate to="/settings" replace />} />
            <Route path="/follow-ups" element={<ProtectedRoute><RoleGuard allow={["admin","doctor","receptionist","nurse"]}><AppLayout><LockedFeature feature="recall"><FollowUps /></LockedFeature></AppLayout></RoleGuard></ProtectedRoute>} />
      <Route path="/packages" element={<ProtectedRoute><RoleGuard allow={["admin","doctor","receptionist","accountant"]}><AppLayout><LockedFeature feature="packages"><Packages /></LockedFeature></AppLayout></RoleGuard></ProtectedRoute>} />
<Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  );
}

function App() {
  useEffect(() => {
    setPaymentRequiredHandler((detail) => {
      toast.error(detail || "Your trial has ended — upgrade to continue.", {
        action: { label: "Upgrade", onClick: () => { window.location.href = "/billing/upgrade"; } },
      });
    });
    return () => setPaymentRequiredHandler(null);
  }, []);

  return (
    <div className="App">
      <BrowserRouter>
        <AuthProvider>
          <EntitlementsProvider>
            <ErrorBoundary>
              <AppRouter />
            </ErrorBoundary>
            <Toaster richColors position="bottom-right" />
          </EntitlementsProvider>
        </AuthProvider>
      </BrowserRouter>
    </div>
  );
}

export default App;

