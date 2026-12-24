import React, { useEffect, useRef, useState } from "react";
import { api, formatApiErrorDetail, formatINR } from "../lib/api";
import { Card, CardContent, CardHeader, CardTitle } from "../components/ui/card";
import { Button } from "../components/ui/button";
import { Input } from "../components/ui/input";
import { Label } from "../components/ui/label";
import { Textarea } from "../components/ui/textarea";
import { Badge } from "../components/ui/badge";
import { Loader2, Upload, Save, Building2, Crown, Palette, FileText, DoorOpen, DoorClosed, Sun, Siren, Globe, Copy, ExternalLink, Smartphone, Stethoscope, ChevronDown } from "lucide-react";
import { Link } from "react-router-dom";
import MicrositeEditor from "../components/MicrositeEditor";
import { useAuth } from "../contexts/AuthContext";
import { toast } from "sonner";
import {
  Select, SelectContent, SelectItem, SelectTrigger, SelectValue,
} from "../components/ui/select";

const BACKEND_URL = process.env.REACT_APP_BACKEND_URL || "";

// Letterhead blank-area margins are stored in A4-equivalent mm
// (210x297); A5 printing scales them proportionally on the backend.
const LH_PAGE_W_MM = 210;
const LH_PAGE_H_MM = 297;
const LH_DEFAULT_MARGINS = { top: 42, bottom: 18, left: 15, right: 15 };

function clampLetterheadMargins(m) {
  const snap = (v) => Math.round(v * 2) / 2;
  const out = {
    top: snap(Math.max(0, Math.min(120, Number(m.top) || 0))),
    bottom: snap(Math.max(0, Math.min(80, Number(m.bottom) || 0))),
    left: snap(Math.max(5, Math.min(50, Number(m.left) || 5))),
    right: snap(Math.max(5, Math.min(50, Number(m.right) || 5))),
  };
  // Always keep a usable print area inside the blank space.
  if (out.top + out.bottom > LH_PAGE_H_MM - 70) out.bottom = LH_PAGE_H_MM - 70 - out.top;
  if (out.left + out.right > LH_PAGE_W_MM - 80) out.right = LH_PAGE_W_MM - 80 - out.left;
  return out;
}

const STATUS_OPTIONS = [
  { key: "open", label: "Open", icon: DoorOpen, color: "text-emerald-600 bg-emerald-50 border-emerald-200" },
  { key: "closed", label: "Closed", icon: DoorClosed, color: "text-slate-600 bg-slate-50 border-slate-200" },
  { key: "holiday", label: "Holiday", icon: Sun, color: "text-amber-600 bg-amber-50 border-amber-200" },
  { key: "emergency", label: "Emergency closure", icon: Siren, color: "text-red-600 bg-red-50 border-red-200" },
];

export default function Settings() {
  const { user } = useAuth();
  const org = user?.account_type === "hospital" ? "Hospital" : "Clinic";
  const orgLower = org.toLowerCase();
  // Settings sections collapse/expand; clinic/hospital setup (profile) first + open, rest closed.
  const [openSections, setOpenSections] = useState({ profile: true });
  const toggleSection = (key) => setOpenSections((o) => ({ ...o, [key]: !o[key] }));
  const sectionHeader = (key) => ({
    onClick: () => toggleSection(key),
    role: "button", tabIndex: 0, "aria-expanded": !!openSections[key],
    onKeyDown: (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); toggleSection(key); } },
    className: "cursor-pointer select-none",
    "data-testid": `settings-section-${key}`,
  });
  const chevron = (key) => (
    <ChevronDown className={`w-5 h-5 ml-auto shrink-0 text-slate-400 transition-transform ${openSections[key] ? "rotate-180" : ""}`} />
  );
  const sectionBody = (key, cls = "") => `${cls} ${openSections[key] ? "" : "hidden"}`.trim();
  const [form, setForm] = useState({
    name: "",
    address: "",
    phone: "",
    gstin: "",
    license_number: "",
    default_consultation_fee: "",
    primary_color: "#2563EB",
    tagline: "",
    upi_vpa: "",
    upi_payee_name: "",
    reg_no: "",
    specialty: "",
    signature: "",
    document_page_size: "A4",
    letterhead_enabled: true,
    letterhead_margin_top_mm: 42,
    letterhead_margin_bottom_mm: 18,
    letterhead_margin_left_mm: 15,
    letterhead_margin_right_mm: 15,
  });
  const [letterheadIds, setLetterheadIds] = useState({ header: null, footer: null, signature: null, background: null });
  const [previewDoc, setPreviewDoc] = useState("invoice");
  const [savingLetterhead, setSavingLetterhead] = useState(false);
  const letterheadRefs = { header: useRef(null), footer: useRef(null), signature: useRef(null), background: useRef(null) };
  const [backgroundIsPdf, setBackgroundIsPdf] = useState(false);
  const [detectingLetterhead, setDetectingLetterhead] = useState(false);
  const letterheadDragRef = useRef(null);
  const [logoFileId, setLogoFileId] = useState(null);
  const [bannerFileId, setBannerFileId] = useState(null);
  const [statusForm, setStatusForm] = useState({
    status: "open",
    status_message: "",
    status_until: "",
    notify_patients: false,
  });
  const [slug, setSlug] = useState("");
  const [micrositeInitial, setMicrositeInitial] = useState(null);
  const [slugDraft, setSlugDraft] = useState("");
  const [savingSlug, setSavingSlug] = useState(false);
  const [savingStatus, setSavingStatus] = useState(false);
  const [plan, setPlan] = useState(null);
  const [planExpiresAt, setPlanExpiresAt] = useState(null);
  const [loading, setLoading] = useState(true);
  const [loaded, setLoaded] = useState(false);
  const [loadError, setLoadError] = useState("");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const fileRef = useRef(null);
  const bannerRef = useRef(null);

  const load = async () => {
    setLoading(true);
    setLoadError("");
    try {
      const { data } = await api.get("/clinic/settings");
      setForm({
        name: data.name || "",
        address: data.address || "",
        phone: data.phone || "",
        gstin: data.gstin || "",
        license_number: data.license_number || "",
        default_consultation_fee: data.default_consultation_fee != null ? String(data.default_consultation_fee) : "",
        primary_color: data.primary_color || "#2563EB",
        tagline: data.tagline || "",
        upi_vpa: data.upi_vpa || "",
        upi_payee_name: data.upi_payee_name || "",
        reg_no: data.reg_no || data.doctor_reg_no || "",
        specialty: data.specialty || data.doctor_specialty || "",
        signature: data.signature || data.doctor_signature || "",
        document_page_size: data.document_page_size || "A4",
        letterhead_enabled: data.letterhead_enabled !== false,
        letterhead_margin_top_mm: data.letterhead_margin_top_mm ?? 42,
        letterhead_margin_bottom_mm: data.letterhead_margin_bottom_mm ?? 18,
        letterhead_margin_left_mm: data.letterhead_margin_left_mm ?? 15,
        letterhead_margin_right_mm: data.letterhead_margin_right_mm ?? 15,
      });
      setLetterheadIds({
        header: data.letterhead_header_file_id || null,
        footer: data.letterhead_footer_file_id || null,
        signature: data.signature_file_id || null,
        background: data.letterhead_background_file_id || null,
      });
      setBackgroundIsPdf(data.letterhead_background_content_type === "application/pdf");
      setLogoFileId(data.logo_file_id || null);
      setBannerFileId(data.banner_file_id || null);
      setSlug(data.slug || "");
      setMicrositeInitial(data.microsite || null);
      setSlugDraft(data.slug || "");
      setStatusForm({
        status: data.status || "open",
        status_message: data.status_message || "",
        status_until: data.status_until ? String(data.status_until).slice(0,10) : "",
        notify_patients: false,
      });
      setPlan(data.current_plan || data.plan);
      setPlanExpiresAt(data.plan_expires_at);
      setLoaded(true);
    } catch (e) {
      // Keep Save disabled so the blank/default form can never wipe
      // the real settings; surface an error with retry instead.
      setLoaded(false);
      setLoadError(formatApiErrorDetail(e.response?.data?.detail) || "Failed to load settings. Please retry.");
      toast.error("Failed to load settings");
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => { load(); }, []);

  const handleSave = async (e) => {
    e.preventDefault();
    if (!loaded) return;
    if (!form.name?.trim()) { setOpenSections((o) => ({ ...o, profile: true })); setError(`${org} name is required.`); return; }
    setSaving(true);
    setError("");
    try {
      const payload = { ...form, doctor_reg_no: form.reg_no, doctor_specialty: form.specialty, doctor_signature: form.signature };
      delete payload.reg_no; delete payload.specialty; delete payload.signature;
      if (payload.default_consultation_fee === "") {
        payload.default_consultation_fee = null;
      } else {
        payload.default_consultation_fee = parseFloat(payload.default_consultation_fee);
      }
      try {
        await api.put("/clinic/settings", payload);
      } catch (putErr) {
        // Older backend may reject the doctor fields (422). Retry without
        // them so the rest of the settings still save, and say so plainly.
        if (putErr.response?.status !== 422) throw putErr;
        const rest = { ...payload };
        delete rest.doctor_reg_no;
        delete rest.doctor_specialty;
        delete rest.doctor_signature;
        await api.put("/clinic/settings", rest);
        toast.warning("Settings saved, but doctor registration/specialty/signature are not supported yet");
        load();
        return;
      }
      toast.success("Settings saved");
      load();
    } catch (e) {
      setError(formatApiErrorDetail(e.response?.data?.detail) || "Save failed");
    } finally {
      setSaving(false);
    }
  };

  const handleLogoUpload = async (e) => {
    const file = e.target.files?.[0];
    if (!file) return;
    const fd = new FormData();
    fd.append("file", file);
    try {
      const { data } = await api.post("/clinic/logo", fd, {
        headers: { "Content-Type": "multipart/form-data" },
      });
      setLogoFileId(data.file_id);
      toast.success("Logo uploaded");
    } catch (e2) {
      toast.error(formatApiErrorDetail(e2.response?.data?.detail) || "Upload failed");
    }
  };

  const handleBannerUpload = async (e) => {
    const file = e.target.files?.[0];
    if (!file) return;
    const fd = new FormData();
    fd.append("file", file);
    try {
      const { data } = await api.post("/clinic/banner", fd, {
        headers: { "Content-Type": "multipart/form-data" },
      });
      setBannerFileId(data.file_id);
      toast.success("Banner uploaded");
    } catch (e2) {
      toast.error(formatApiErrorDetail(e2.response?.data?.detail) || "Upload failed");
    }
  };

  const handleLetterheadUpload = async (asset, e) => {
    const file = e.target.files?.[0];
    e.target.value = "";
    if (!file) return;
    const fd = new FormData();
    fd.append("file", file);
    try {
      const { data } = await api.post(`/clinic/letterhead/${asset}`, fd, {
        headers: { "Content-Type": "multipart/form-data" },
      });
      setLetterheadIds((s) => ({ ...s, [asset]: data.file_id }));
      if (asset === "background") setBackgroundIsPdf(data.content_type === "application/pdf");
      if (asset === "background" && data.detected_margins) {
        // Blank area auto-detected on upload; drag the blue box to fine-tune.
        const m = clampLetterheadMargins(data.detected_margins);
        setForm((f) => ({
          ...f, letterhead_enabled: true,
          letterhead_margin_top_mm: m.top, letterhead_margin_bottom_mm: m.bottom,
          letterhead_margin_left_mm: m.left, letterhead_margin_right_mm: m.right,
        }));
        toast.success(`Letterhead uploaded — blank area auto-fitted (top ${m.top}mm). Drag the blue box to adjust, then Save.`);
      } else {
        setForm((f) => ({ ...f, letterhead_enabled: true }));
        toast.success(`${asset[0].toUpperCase() + asset.slice(1)} uploaded — applied to invoices & prescriptions`);
      }
    } catch (e2) {
      toast.error(formatApiErrorDetail(e2.response?.data?.detail) || "Upload failed");
    }
  };

  const handleLetterheadRemove = async (asset) => {
    try {
      await api.delete(`/clinic/letterhead/${asset}`);
      setLetterheadIds((s) => ({ ...s, [asset]: null }));
      if (asset === "background") setBackgroundIsPdf(false);
      toast.success("Removed");
    } catch (e2) {
      toast.error(formatApiErrorDetail(e2.response?.data?.detail) || "Remove failed");
    }
  };

  const applyLetterheadMargins = (m) => {
    const c = clampLetterheadMargins(m);
    setForm((f) => ({
      ...f,
      letterhead_margin_top_mm: c.top, letterhead_margin_bottom_mm: c.bottom,
      letterhead_margin_left_mm: c.left, letterhead_margin_right_mm: c.right,
    }));
    return c;
  };

  const currentLetterheadMargins = () => clampLetterheadMargins({
    top: form.letterhead_margin_top_mm, bottom: form.letterhead_margin_bottom_mm,
    left: form.letterhead_margin_left_mm, right: form.letterhead_margin_right_mm,
  });

  const autoFitLetterhead = async () => {
    setDetectingLetterhead(true);
    try {
      const { data } = await api.post("/clinic/letterhead/background/detect");
      const m = applyLetterheadMargins(data.detected_margins);
      toast.success(`Blank area auto-fitted (top ${m.top}mm, bottom ${m.bottom}mm) — drag to fine-tune, then Save.`);
    } catch (e2) {
      toast.error(formatApiErrorDetail(e2.response?.data?.detail) || "Auto-fit failed — drag the blue box instead");
    } finally {
      setDetectingLetterhead(false);
    }
  };

  const startLetterheadDrag = (edge, e) => {
    const box = letterheadDragRef.current;
    if (!box) return;
    e.preventDefault();
    const rect = box.getBoundingClientRect();
    const startX = e.clientX;
    const startY = e.clientY;
    const start = currentLetterheadMargins();
    const move = (ev) => {
      const dx = (ev.clientX - startX) / rect.width * LH_PAGE_W_MM;
      const dy = (ev.clientY - startY) / rect.height * LH_PAGE_H_MM;
      const next = { ...start };
      if (edge.includes("top")) next.top = start.top + dy;
      if (edge.includes("bottom")) next.bottom = start.bottom - dy;
      if (edge.includes("left")) next.left = start.left + dx;
      if (edge.includes("right")) next.right = start.right - dx;
      applyLetterheadMargins(next);
    };
    const up = () => {
      window.removeEventListener("pointermove", move);
      window.removeEventListener("pointerup", up);
    };
    window.addEventListener("pointermove", move);
    window.addEventListener("pointerup", up);
  };

  const letterheadHandleKey = (edge, e) => {
    const step = e.shiftKey ? 5 : 1;
    const next = currentLetterheadMargins();
    let used = true;
    if (edge === "top" && e.key === "ArrowDown") next.top += step;
    else if (edge === "top" && e.key === "ArrowUp") next.top -= step;
    else if (edge === "bottom" && e.key === "ArrowUp") next.bottom += step;
    else if (edge === "bottom" && e.key === "ArrowDown") next.bottom -= step;
    else if (edge === "left" && e.key === "ArrowRight") next.left += step;
    else if (edge === "left" && e.key === "ArrowLeft") next.left -= step;
    else if (edge === "right" && e.key === "ArrowLeft") next.right += step;
    else if (edge === "right" && e.key === "ArrowRight") next.right -= step;
    else used = false;
    if (used) { e.preventDefault(); applyLetterheadMargins(next); }
  };

  const saveLetterhead = async () => {
    if (!loaded) return false;
    setSavingLetterhead(true);
    try {
      await api.put("/clinic/settings", {
        letterhead_enabled: form.letterhead_enabled,
        document_page_size: form.document_page_size,
        letterhead_margin_top_mm: Number(form.letterhead_margin_top_mm),
        letterhead_margin_bottom_mm: Number(form.letterhead_margin_bottom_mm),
        letterhead_margin_left_mm: Number(form.letterhead_margin_left_mm),
        letterhead_margin_right_mm: Number(form.letterhead_margin_right_mm),
      });
      toast.success("Letterhead saved — applied to invoices & prescriptions");
      return true;
    } catch (e2) {
      toast.error(formatApiErrorDetail(e2.response?.data?.detail) || "Letterhead save failed");
      return false;
    } finally {
      setSavingLetterhead(false);
    }
  };

  const openLetterheadPreviewPdf = async () => {
    // Open the tab synchronously (popup blockers) and save first so the
    // sample PDF matches the preview the user is looking at.
    const win = window.open("", "_blank");
    try {
      if (!(await saveLetterhead())) { if (win) win.close(); return; }
      const res = await fetch(
        `${BACKEND_URL}/api/clinic/letterhead/preview?doc=${previewDoc}&page_size=${form.document_page_size}`,
        { credentials: "include" });
      if (!res.ok) {
        let detail = `HTTP ${res.status}`;
        try { detail = (await res.json())?.detail || detail; } catch (_) {}
        throw new Error(detail);
      }
      const url = URL.createObjectURL(await res.blob());
      if (win) win.location = url; else window.open(url, "_blank");
      setTimeout(() => URL.revokeObjectURL(url), 60000);
    } catch (e2) {
      if (win) win.close();
      toast.error(`Preview failed: ${e2.message || "unknown error"}`);
    }
  };

  const handleStatusSave = async () => {
    if (!loaded) return;
    setSavingStatus(true);
    try {
      const { data } = await api.put("/clinic/status", {
        status: statusForm.status,
        status_message: statusForm.status_message,
        status_until: statusForm.status_until || null,
        notify_patients: statusForm.notify_patients,
      });
      if (data.warning) toast.warning(data.warning);
      else if (statusForm.notify_patients && statusForm.status !== "open") {
        toast.success(`Status updated. Notified ${data.notified || 0} patient(s).`);
      } else {
        toast.success(`${org} status updated`);
      }
      setStatusForm((s) => ({ ...s, notify_patients: false }));
    } catch (e) {
      toast.error(formatApiErrorDetail(e.response?.data?.detail) || "Failed");
    } finally {
      setSavingStatus(false);
    }
  };

  const handleSlugSave = async () => {
    if (!loaded || (slugDraft || "").length < 3) return;
    setSavingSlug(true);
    try {
      const { data } = await api.put("/clinic/slug", { slug: slugDraft });
      setSlug(data.slug || slugDraft);
      setSlugDraft(data.slug || slugDraft);
      toast.success("Microsite URL updated");
    } catch (e) {
      toast.error(formatApiErrorDetail(e.response?.data?.detail) || "Failed");
    } finally {
      setSavingSlug(false);
    }
  };

  const copyMicrositeUrl = () => {
    const url = `${window.location.origin}/c/${slug}`;
    navigator.clipboard?.writeText(url);
    api.post("/clinic/booking-link-shared").catch(() => {});
    toast.success("Microsite link copied");
  };

  if (loading) {
    return (
      <div className="flex justify-center py-20">
        <Loader2 className="w-8 h-8 animate-spin text-blue-600" />
      </div>
    );
  }

  if (loadError || !loaded) {
    return (
      <div className="p-6 lg:p-10 max-w-4xl mx-auto fade-in flex flex-col" data-testid="settings-page">
        <div className="p-6 rounded-lg bg-red-50 border border-red-200 text-center" data-testid="settings-load-error">
          <p className="text-red-700 text-sm mb-4">{loadError || "Failed to load settings. Please retry."}</p>
          <Button onClick={load} className="bg-blue-600 hover:bg-blue-700" data-testid="settings-retry-btn">
            Retry
          </Button>
        </div>
      </div>
    );
  }

  const planColors = {
    trial: "bg-slate-100 text-slate-700 border-slate-200",
    basic: "bg-blue-50 text-blue-700 border-blue-200",
    pro: "bg-emerald-50 text-emerald-700 border-emerald-200",
    expired: "bg-red-50 text-red-700 border-red-200",
    cancelled: "bg-red-50 text-red-700 border-red-200",
  };

  return (
    <div className="p-6 lg:p-10 max-w-4xl mx-auto fade-in flex flex-col" data-testid="settings-page">
      <div className="mb-8 order-1">
        <div className="text-xs uppercase tracking-[0.2em] font-semibold text-blue-600 mb-2">
          Settings
        </div>
        <h1 className="text-3xl lg:text-4xl font-bold text-slate-900" style={{ fontFamily: "Manrope" }}>
          {org} settings
        </h1>
        <p className="text-slate-600 mt-1">Update your {orgLower} profile, branding, and defaults.</p>
      </div>

      {/* Plan banner */}
      <Card className="border-slate-200 mb-6 order-2" data-testid="settings-plan-card">
        <CardContent className="p-5 flex items-center justify-between flex-wrap gap-3">
          <div className="flex items-center gap-3">
            <div className="w-10 h-10 rounded-lg bg-blue-50 flex items-center justify-center">
              <Crown className="w-5 h-5 text-blue-600" />
            </div>
            <div>
              <div className="text-sm font-medium text-slate-900">
                Current plan: <Badge variant="outline" className={`ml-2 ${planColors[plan] || planColors.trial}`}>{plan?.toUpperCase() || "TRIAL"}</Badge>
              </div>
              {planExpiresAt && (
                <div className="text-xs text-slate-500 mt-0.5">
                  Renews on {new Date(planExpiresAt).toLocaleDateString("en-IN", { day: "numeric", month: "short", year: "numeric" })}
                </div>
              )}
            </div>
          </div>
          <Link to="/billing/upgrade">
            <Button variant="outline" size="sm" data-testid="settings-manage-plan-btn">Manage subscription</Button>
          </Link>
        </CardContent>
      </Card>

      {/* Public Microsite URL card */}
      <Card className="border-slate-200 mb-6 order-11" data-testid="microsite-card">
        <CardHeader {...sectionHeader("microsite")}>
          <CardTitle className="text-lg flex items-center gap-2" style={{ fontFamily: "Manrope" }}>
            <Globe className="w-5 h-5 text-slate-500" /> Public microsite
          {chevron("microsite")} </CardTitle>
          <p className="text-xs text-slate-500 mt-1">
            Your patients can find you, learn about your {orgLower}, and book appointments — all from a custom URL you own. Lowercase letters, numbers, and hyphens only.
          </p>
        </CardHeader>
        <CardContent className={sectionBody("microsite", "space-y-5")}>
          <div>
            <Label>Microsite identifier (slug)</Label>
            <div className="mt-1.5 flex items-center gap-2 flex-wrap">
              <div className="flex items-center gap-1 px-3 py-2 rounded-md bg-slate-100 border border-slate-200 text-sm text-slate-500 font-mono">
                <Input
                  value={slugDraft || ""}
                  onChange={(e) => setSlugDraft(e.target.value.toLowerCase().replace(/[^a-z0-9-]/g, "-"))}
                  maxLength={48}
                  placeholder="your-clinic"
                  className="h-7 px-1 bg-transparent border-0 focus-visible:ring-0 font-mono text-sm text-slate-900 w-40"
                  data-testid="settings-slug-input"
                />
                <span>.hedesk.help</span>
              </div>
              {slugDraft !== slug && (
                <Button onClick={handleSlugSave} size="sm" disabled={savingSlug || !loaded || (slugDraft || "").length < 3} data-testid="save-slug-btn">
                  {savingSlug ? <Loader2 className="w-3 h-3 animate-spin mr-1" /> : <Save className="w-3 h-3 mr-1" />} Save
                </Button>
              )}
            </div>
            {(slugDraft || "").length > 0 && (slugDraft || "").length < 3 && (
              <p className="text-xs text-amber-600 mt-1.5">Slug must be at least 3 characters.</p>
            )}
          </div>

          {slug && slugDraft === slug && (
            <div className="grid sm:grid-cols-2 gap-3">
              <div className="p-3 rounded-lg bg-blue-50/40 border border-blue-100">
                <div className="text-[10px] uppercase tracking-wider text-blue-700 font-semibold mb-1">Subdomain</div>
                <div className="text-sm font-mono text-slate-900 break-all">{slug}.hedesk.help</div>
                <div className="mt-2 flex items-center gap-2">
                  <Button size="sm" variant="outline" onClick={() => { navigator.clipboard?.writeText(`https://${slug}.hedesk.help`); api.post("/clinic/booking-link-shared").catch(() => {}); toast.success("Subdomain copied"); }} data-testid="copy-subdomain-btn">
                    <Copy className="w-3 h-3 mr-1" /> Copy
                  </Button>
                  <a
                    href={`https://${slug}.hedesk.help`}
                    target="_blank"
                    rel="noreferrer"
                    className="inline-flex items-center text-xs text-blue-600 hover:underline gap-1"
                    data-testid="open-subdomain-link"
                  >
                    Open <ExternalLink className="w-3 h-3" />
                  </a>
                </div>
              </div>
              <div className="p-3 rounded-lg bg-slate-50 border border-slate-200">
                <div className="text-[10px] uppercase tracking-wider text-slate-500 font-semibold mb-1">Working link</div>
                <div className="text-sm font-mono text-slate-900 break-all">hedesk.help/c/{slug}</div>
                <div className="mt-2 flex items-center gap-2">
                  <Button size="sm" variant="outline" onClick={copyMicrositeUrl} data-testid="copy-microsite-btn">
                    <Copy className="w-3 h-3 mr-1" /> Copy
                  </Button>
                  <a
                    href={`/c/${slug}`}
                    target="_blank"
                    rel="noreferrer"
                    className="inline-flex items-center text-xs text-blue-600 hover:underline gap-1"
                    data-testid="open-microsite-link"
                  >
                    Open <ExternalLink className="w-3 h-3" />
                  </a>
                </div>
              </div>
            </div>
          )}
          <MicrositeEditor initial={micrositeInitial} slug={slug}
            clinic={{ name: form.name, phone: form.phone, address: form.address }}
            bannerFileId={bannerFileId} onBanner={handleBannerUpload} />
        </CardContent>
      </Card>

      {/* Clinic status card (separate from main form — has own save) */}
      <Card className="border-slate-200 mb-6 order-4" data-testid="status-card">
        <CardHeader {...sectionHeader("status")}>
          <CardTitle className="text-lg flex items-center gap-2" style={{ fontFamily: "Manrope" }}>
            <DoorOpen className="w-5 h-5 text-slate-500" /> {org} status
          {chevron("status")} </CardTitle>
        </CardHeader>
        <CardContent className={sectionBody("status", "space-y-5")}>
          <div className="grid grid-cols-2 md:grid-cols-4 gap-2">
            {STATUS_OPTIONS.map((opt) => {
              const active = statusForm.status === opt.key;
              const Icon = opt.icon;
              return (
                <button
                  key={opt.key}
                  type="button"
                  onClick={() => setStatusForm((s) => ({ ...s, status: opt.key }))}
                  className={`rounded-xl border-2 p-3 flex flex-col items-center gap-2 transition-all ${active ? "border-blue-600 bg-blue-50/40" : "border-slate-200 hover:border-slate-300"}`}
                  data-testid={`status-opt-${opt.key}`}
                >
                  <div className={`w-9 h-9 rounded-full flex items-center justify-center border ${opt.color}`}>
                    <Icon className="w-4 h-4" />
                  </div>
                  <span className="text-sm font-medium text-slate-800">{opt.label}</span>
                </button>
              );
            })}
          </div>

          {statusForm.status !== "open" && (
            <>
              <div className="grid sm:grid-cols-2 gap-4">
                <div>
                  <Label>Status until (optional)</Label>
                  <Input
                    type="date"
                    value={statusForm.status_until}
                    onChange={(e) => setStatusForm((s) => ({ ...s, status_until: e.target.value }))}
                    className="mt-1.5 h-11"
                    data-testid="status-until-input"
                  />
                  <p className="text-xs text-slate-400 mt-1.5">Used to identify affected appointments. Leave blank for next 7 days.</p>
                </div>
                <div>
                  <Label>Message to patients</Label>
                  <Input
                    value={statusForm.status_message}
                    onChange={(e) => setStatusForm((s) => ({ ...s, status_message: e.target.value }))}
                    maxLength={120}
                    placeholder="e.g. Closed for Diwali — reopens Nov 5"
                    className="mt-1.5 h-11"
                    data-testid="status-message-input"
                  />
                </div>
              </div>
              <div className="p-3 rounded-lg border border-blue-100 bg-blue-50/40 text-xs text-blue-800">
                <strong className="font-semibold">Tip:</strong> after saving, use the WhatsApp Quick Action on each affected appointment to notify patients individually — free and instant.
              </div>
            </>
          )}
          <div className="flex justify-end">
            <Button type="button" onClick={handleStatusSave} disabled={savingStatus || !loaded} className="bg-blue-600 hover:bg-blue-700" data-testid="status-save-btn">
              {savingStatus ? <Loader2 className="w-4 h-4 animate-spin mr-2" /> : <Save className="w-4 h-4 mr-2" />}
              Save status
            </Button>
          </div>
        </CardContent>
      </Card>

      <form onSubmit={handleSave} className="contents">
        <Card className="border-slate-200 mb-6 order-3" data-testid="profile-card">
          <CardHeader {...sectionHeader("profile")}>
            <CardTitle className="text-lg flex items-center gap-2" style={{ fontFamily: "Manrope" }}>
              <Building2 className="w-5 h-5 text-slate-500" /> {org} setup
            {chevron("profile")} </CardTitle>
          </CardHeader>
          <CardContent className={sectionBody("profile", "space-y-4")}>
            <div className="grid sm:grid-cols-2 gap-4">
              <div className="sm:col-span-2">
                <Label>{org} name</Label>
                <Input value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} data-testid="settings-name-input" className="mt-1.5 h-11" />
              </div>
              <div className="sm:col-span-2">
                <Label>Address</Label>
                <Textarea value={form.address} onChange={(e) => setForm({ ...form, address: e.target.value })} rows={2} placeholder="Street, locality, city, PIN" data-testid="settings-address-input" className="mt-1.5" />
              </div>
              <div>
                <Label>Phone</Label>
                <Input value={form.phone} onChange={(e) => setForm({ ...form, phone: e.target.value })} placeholder="+91 98765 43210" data-testid="settings-phone-input" className="mt-1.5 h-11" />
              </div>
              <div>
                <Label>GSTIN (optional)</Label>
                <Input value={form.gstin} onChange={(e) => setForm({ ...form, gstin: e.target.value.toUpperCase() })} placeholder="22AAAAA0000A1Z5" maxLength={15} data-testid="settings-gstin-input" className="mt-1.5 h-11" />
              </div>
              <div>
                <Label>License / Registration number</Label>
                <Input value={form.license_number} onChange={(e) => setForm({ ...form, license_number: e.target.value })} placeholder="MCI/MMC reg no." data-testid="settings-license-input" className="mt-1.5 h-11" />
              </div>
              <div>
                <Label>Default consultation fee (₹)</Label>
                <Input type="number" min="0" step="50" value={form.default_consultation_fee} onChange={(e) => setForm({ ...form, default_consultation_fee: e.target.value })} placeholder="500" data-testid="settings-fee-input" className="mt-1.5 h-11" />
              </div>
            </div>
          </CardContent>
        </Card>

        {/* Doctor card — printed on prescriptions */}
        <Card className="border-slate-200 mb-6 order-5" data-testid="doctor-card">
          <CardHeader {...sectionHeader("doctor")}>
            <CardTitle className="text-lg flex items-center gap-2" style={{ fontFamily: "Manrope" }}>
              <Stethoscope className="w-5 h-5 text-slate-500" /> Doctor
            {chevron("doctor")} </CardTitle>
            <p className="text-xs text-slate-500 mt-1">
              Registration number, specialty and signature shown on prescriptions.
              Add more doctors in <a href="/team" className="font-semibold text-blue-600 hover:underline">Team → Add doctor</a>.
            </p>
          </CardHeader>
          <CardContent className={sectionBody("doctor", "")}>
            <div className="grid sm:grid-cols-2 gap-4">
              <div>
                <Label>Registration number</Label>
                <Input
                  value={form.reg_no}
                  onChange={(e) => setForm({ ...form, reg_no: e.target.value })}
                  placeholder="e.g. MMC-12345"
                  maxLength={64}
                  data-testid="settings-reg-no-input"
                  className="mt-1.5 h-11"
                />
              </div>
              <div>
                <Label>Specialty</Label>
                <Input
                  value={form.specialty}
                  onChange={(e) => setForm({ ...form, specialty: e.target.value })}
                  placeholder="e.g. Dental surgeon, Dermatologist"
                  maxLength={100}
                  data-testid="settings-specialty-input"
                  className="mt-1.5 h-11"
                />
              </div>
              <div className="sm:col-span-2">
                <Label>Signature text</Label>
                <Textarea
                  value={form.signature}
                  onChange={(e) => setForm({ ...form, signature: e.target.value })}
                  rows={2}
                  placeholder={"Dr. Name, MBBS MD\nReg no. MMC-12345"}
                  maxLength={300}
                  data-testid="settings-signature-input"
                  className="mt-1.5"
                />
                <p className="text-xs text-slate-400 mt-1.5">Printed above the signature line on prescriptions.</p>
              </div>
            </div>
          </CardContent>
        </Card>

        {/* UPI payments card */}
        <Card className="border-slate-200 mb-6 order-6" data-testid="upi-card">
          <CardHeader {...sectionHeader("upi")}>
            <CardTitle className="text-lg flex items-center gap-2" style={{ fontFamily: "Manrope" }}>
              <Smartphone className="w-5 h-5 text-violet-500" /> UPI payments
            {chevron("upi")} </CardTitle>
            <p className="text-xs text-slate-500 mt-1">
              Add your {orgLower}&apos;s UPI ID to show a scannable QR at the billing desk. Patients pay directly from any UPI app (GPay/PhonePe/Paytm) into your bank — no platform fees.
            </p>
          </CardHeader>
          <CardContent className={sectionBody("upi", "")}>
            <div className="grid sm:grid-cols-2 gap-4">
              <div>
                <Label>UPI ID (VPA)</Label>
                <Input
                  value={form.upi_vpa}
                  onChange={(e) => setForm({ ...form, upi_vpa: e.target.value.trim().toLowerCase() })}
                  placeholder="clinic@upi"
                  data-testid="settings-upi-vpa-input"
                  className="mt-1.5 h-11 font-mono"
                  maxLength={64}
                />
                <p className="text-xs text-slate-400 mt-1.5">Format: <span className="font-mono">name@bank</span> · e.g. <span className="font-mono">drsharma@hdfcbank</span></p>
              </div>
              <div>
                <Label>Payee name (shown in UPI app)</Label>
                <Input
                  value={form.upi_payee_name}
                  onChange={(e) => setForm({ ...form, upi_payee_name: e.target.value })}
                  placeholder={form.name || `${org} name`}
                  data-testid="settings-upi-payee-input"
                  className="mt-1.5 h-11"
                  maxLength={50}
                />
                <p className="text-xs text-slate-400 mt-1.5">Leave blank to use your {orgLower} name.</p>
              </div>
            </div>
            {form.upi_vpa && form.upi_vpa.includes("@") && (
              <div className="mt-4 p-3 rounded-lg bg-violet-50/50 border border-violet-100 text-xs text-violet-800">
                <strong className="font-semibold">Ready:</strong> A "Show UPI QR" button will appear on the Quick Bill dialog and unpaid invoices in Billing.
              </div>
            )}
            {form.upi_vpa && !form.upi_vpa.includes("@") && (
              <div className="mt-4 p-3 rounded-lg bg-amber-50 border border-amber-200 text-xs text-amber-800">
                UPI ID must contain <span className="font-mono">@</span> — e.g. <span className="font-mono">drsharma@hdfcbank</span>
              </div>
            )}
          </CardContent>
        </Card>

        <Card className="border-slate-200 mb-6 order-7" data-testid="logo-card">
          <CardHeader {...sectionHeader("logo")}>
            <CardTitle className="text-lg flex items-center gap-2" style={{ fontFamily: "Manrope" }}>Logo{chevron("logo")} </CardTitle>
          </CardHeader>
          <CardContent className={sectionBody("logo", "")}>
            <div className="flex items-center gap-6 flex-wrap">
              <div className="w-24 h-24 rounded-xl border-2 border-dashed border-slate-200 bg-slate-50 flex items-center justify-center overflow-hidden">
                {logoFileId ? (
                  <img
                    src={`${BACKEND_URL}/api/public/files/${logoFileId}`}
                    alt={`${org} logo`}
                    className="w-full h-full object-contain"
                    data-testid="settings-logo-preview"
                  />
                ) : (
                  <span className="text-xs text-slate-400">No logo</span>
                )}
              </div>
              <div>
                <input ref={fileRef} type="file" accept="image/png,image/jpeg,image/webp,image/svg+xml" onChange={handleLogoUpload} className="hidden" data-testid="settings-logo-input" />
                <Button type="button" variant="outline" onClick={() => fileRef.current?.click()} data-testid="settings-logo-upload-btn">
                  <Upload className="w-4 h-4 mr-2" /> {logoFileId ? "Replace logo" : "Upload logo"}
                </Button>
                <p className="text-xs text-slate-400 mt-2">PNG, JPG, WebP, or SVG. Max 5MB. Shown on your microsite only — not added to invoice/prescription documents.</p>
              </div>
            </div>
          </CardContent>
        </Card>

        <Card className="border-slate-200 mb-6 order-8" data-testid="letterhead-card">
          <CardHeader {...sectionHeader("letterhead")}>
            <CardTitle className="text-lg flex items-center gap-2" style={{ fontFamily: "Manrope" }}>
              <FileText className="w-5 h-5 text-slate-500" /> Letterhead — invoice, bill &amp; prescription <span className="text-[10px] font-normal text-slate-400" data-testid="letterhead-ui-version">v2026-12-21.4</span>
            {chevron("letterhead")} </CardTitle>
          </CardHeader>
          <CardContent className={sectionBody("letterhead", "space-y-5")}>
            <p className="text-sm text-slate-500">
              Upload your own letterhead sheet, header/footer and signature. Only your uploaded
              letterhead is used on invoice/bill and prescription PDFs and printouts. If you
              upload nothing, documents print as plain details with no generated header or design.
            </p>
            <label className="flex items-center gap-3 text-sm cursor-pointer">
              <input type="checkbox" checked={form.letterhead_enabled}
                onChange={(e) => setForm({ ...form, letterhead_enabled: e.target.checked })}
                data-testid="letterhead-enabled" className="w-4 h-4" />
              Use letterhead on documents
            </label>

            {/* Full-page own letterhead sheet */}
            <div className="rounded-xl border border-blue-100 bg-blue-50/50 p-4" data-testid="letterhead-background-box">
              <Label>Your own letterhead sheet (full page) — recommended</Label>
              <p className="text-xs text-slate-500 mt-1">
                Upload your printed letterhead as a 1-page PDF or full-page PNG/JPG (like your
                hospital/clinic pad). Prescription &amp; invoice content prints on top of it,
                inside the margins below. This replaces the header/footer strips.
              </p>
              <div className="flex items-start gap-4 mt-3 flex-wrap">
                <div className="w-32 rounded-lg border-2 border-dashed border-slate-200 bg-white flex items-center justify-center overflow-hidden"
                  style={{ aspectRatio: "210 / 297" }}>
                  {letterheadIds.background && !backgroundIsPdf ? (
                    <img src={`${BACKEND_URL}/api/public/files/${letterheadIds.background}`}
                      alt="Letterhead sheet" className="w-full h-full object-contain"
                      data-testid="letterhead-background-preview" />
                  ) : letterheadIds.background ? (
                    <span className="text-xs text-slate-500 text-center px-2" data-testid="letterhead-background-pdf">
                      PDF letterhead uploaded — use “Open sample PDF” to preview
                    </span>
                  ) : (
                    <span className="text-xs text-slate-400">No letterhead sheet</span>
                  )}
                </div>
                <div className="flex-1 min-w-[220px]">
                  <input ref={letterheadRefs.background} type="file"
                    accept="application/pdf,image/png,image/jpeg,image/webp"
                    onChange={(e) => handleLetterheadUpload("background", e)} className="hidden"
                    data-testid="letterhead-background-input" />
                  <div className="flex gap-2">
                    <Button type="button" variant="outline" size="sm"
                      onClick={() => letterheadRefs.background.current?.click()}
                      data-testid="letterhead-background-upload-btn">
                      <Upload className="w-4 h-4 mr-1" /> {letterheadIds.background ? "Replace letterhead" : "Upload letterhead PDF / image"}
                    </Button>
                    {letterheadIds.background && (
                      <Button type="button" variant="ghost" size="sm" className="text-red-600"
                        onClick={() => handleLetterheadRemove("background")}
                        data-testid="letterhead-background-remove-btn">Remove</Button>
                    )}
                  </div>
                  <p className="text-xs text-slate-400 mt-1.5">A4 1-page PDF works best. Max 10MB.</p>
                  <div className="grid grid-cols-4 gap-2 mt-3">
                    {[["letterhead_margin_top_mm", "Top mm"], ["letterhead_margin_bottom_mm", "Bottom mm"],
                      ["letterhead_margin_left_mm", "Left mm"], ["letterhead_margin_right_mm", "Right mm"]].map(([k, label]) => (
                      <div key={k}>
                        <Label className="text-xs">{label}</Label>
                        <Input type="number" min="0" max="120" value={form[k]}
                          onChange={(e) => setForm({ ...form, [k]: e.target.value })}
                          className="mt-1 h-9" data-testid={k} />
                      </div>
                    ))}
                  </div>
                  <p className="text-xs text-slate-400 mt-1.5">
                    Content area inside your letterhead. Increase Top if content overlaps your
                    header; then Save letterhead + Open sample PDF to check.
                  </p>
                  <div className="flex gap-2 mt-3 flex-wrap">
                    <Button type="button" variant="outline" size="sm" onClick={autoFitLetterhead}
                      disabled={!letterheadIds.background || detectingLetterhead}
                      data-testid="letterhead-autofit-btn">
                      {detectingLetterhead ? <Loader2 className="w-4 h-4 mr-1 animate-spin" /> : null}
                      Auto-fit blank area
                    </Button>
                    <Button type="button" variant="ghost" size="sm"
                      onClick={() => applyLetterheadMargins(LH_DEFAULT_MARGINS)}
                      data-testid="letterhead-reset-margins-btn">Reset margins</Button>
                  </div>
                </div>
              </div>

              {/* Drag-margin preview: blue box = blank print area.
                  Always visible so the feature is discoverable; the
                  drag box appears once a letterhead sheet is uploaded. */}
              {!letterheadIds.background && (
                <div className="mt-4 rounded-xl border-2 border-dashed border-blue-200 bg-white/60 p-4 text-center" data-testid="letterhead-drag-preview-empty">
                  <div className="text-sm font-semibold text-slate-800">Drag print-area preview</div>
                  <p className="text-xs text-slate-500 mt-1">
                    Upload your full letterhead PDF / image above — then drag the blue box
                    here to fit the blank area where prescription &amp; invoice details print.
                  </p>
                  <div className="relative mx-auto mt-3 w-40 bg-white border border-slate-200 shadow-sm" style={{ aspectRatio: "210 / 297" }} aria-hidden="true">
                    <div className="absolute border-2 border-dashed border-blue-500 bg-blue-50/40 text-[10px] text-blue-700 flex items-center justify-center text-center px-2"
                      style={{ top: "14%", bottom: "6%", left: "7%", right: "7%" }}>
                      Blank print area — drag after upload
                    </div>
                  </div>
                </div>
              )}
              {letterheadIds.background && (() => {
                const m = currentLetterheadMargins();
                const leftPct = m.left / LH_PAGE_W_MM * 100;
                const rightPct = m.right / LH_PAGE_W_MM * 100;
                const topPct = m.top / LH_PAGE_H_MM * 100;
                const bottomPct = m.bottom / LH_PAGE_H_MM * 100;
                const handleCls = "absolute z-20 bg-blue-600 text-white text-[10px] font-semibold rounded-full px-2 py-0.5 shadow focus:outline-none focus:ring-2 focus:ring-blue-300";
                const cornerCls = "absolute z-20 w-4 h-4 bg-white border-2 border-blue-600 rounded-sm shadow focus:outline-none focus:ring-2 focus:ring-blue-300";
                return (
                  <div className="mt-4" data-testid="letterhead-drag-preview">
                    <div className="flex items-center gap-2 flex-wrap mb-2">
                      <Label>Drag the blue box to fit your blank area</Label>
                      {["invoice", "prescription"].map((d) => (
                        <Button key={d} type="button" size="sm"
                          variant={previewDoc === d ? "default" : "outline"}
                          className={previewDoc === d ? "bg-blue-600 hover:bg-blue-700" : ""}
                          onClick={() => setPreviewDoc(d)}
                          data-testid={`letterhead-drag-preview-${d}`}>
                          {d === "invoice" ? "Invoice" : "Prescription"}
                        </Button>
                      ))}
                      <span className="text-xs text-slate-500">
                        Top {m.top} · Bottom {m.bottom} · Left {m.left} · Right {m.right} mm
                      </span>
                    </div>
                    <div ref={letterheadDragRef}
                      className="relative mx-auto bg-white border border-slate-300 shadow-sm overflow-hidden select-none"
                      style={{ width: 420, maxWidth: "100%", aspectRatio: "210 / 297", touchAction: "none" }}>
                      {backgroundIsPdf ? (
                        <iframe title="Your letterhead sheet"
                          src={`${BACKEND_URL}/api/clinic/letterhead/background/file?v=${letterheadIds.background}#toolbar=0&navpanes=0&scrollbar=0&view=Fit`}
                          className="absolute inset-0 w-full h-full pointer-events-none border-0"
                          data-testid="letterhead-drag-pdf" />
                      ) : (
                        <img src={`${BACKEND_URL}/api/public/files/${letterheadIds.background}`}
                          alt="Your letterhead sheet"
                          className="absolute inset-0 w-full h-full pointer-events-none"
                          style={{ objectFit: "fill" }} draggable={false}
                          data-testid="letterhead-drag-image" />
                      )}
                      {/* Shade everything outside the print area */}
                      <div className="absolute left-0 right-0 top-0 bg-red-500/10 pointer-events-none" style={{ height: `${topPct}%` }} />
                      <div className="absolute left-0 right-0 bottom-0 bg-red-500/10 pointer-events-none" style={{ height: `${bottomPct}%` }} />
                      <div className="absolute left-0 bg-red-500/10 pointer-events-none" style={{ width: `${leftPct}%`, top: `${topPct}%`, bottom: `${bottomPct}%` }} />
                      <div className="absolute right-0 bg-red-500/10 pointer-events-none" style={{ width: `${rightPct}%`, top: `${topPct}%`, bottom: `${bottomPct}%` }} />
                      {/* Sample content inside the blank area */}
                      <div className="absolute z-10 overflow-hidden pointer-events-none text-[11px] text-slate-800 bg-white/40 p-2"
                        style={{ left: `${leftPct}%`, right: `${rightPct}%`, top: `${topPct}%`, bottom: `${bottomPct}%` }}>
                        {previewDoc === "invoice" ? (
                          <>
                            <div className="flex justify-between"><strong>INVOICE</strong><span className="font-bold">PAID</span></div>
                            <div className="mt-1">Bill To<br /><strong>Sample Patient</strong></div>
                            <div className="mt-2 bg-slate-200/80 px-1.5 py-0.5 flex justify-between font-semibold"><span>Description</span><span>Amount</span></div>
                            <div className="px-1.5 py-0.5 flex justify-between border-b border-slate-300"><span>Consultation</span><span>Rs 600.00</span></div>
                            <div className="px-1.5 py-1 flex justify-between font-bold"><span>Total</span><span>Rs 600.00</span></div>
                          </>
                        ) : (
                          <>
                            <div className="flex justify-between"><span className="text-xl font-bold text-blue-600">Rx</span><span>Date: today</span></div>
                            <div><strong>Patient: Sample Patient</strong><br />32 yrs | Female</div>
                            <div className="mt-1"><strong>Diagnosis:</strong> Sample diagnosis</div>
                            <div className="mt-2 bg-slate-200/80 px-1.5 py-0.5 font-semibold">Medicine · Dosage · Frequency · Duration</div>
                            <div className="px-1.5 py-0.5 border-b border-slate-300">Paracetamol 500mg · 1 tablet · Twice daily · 5 days</div>
                          </>
                        )}
                        <div className="absolute right-2 bottom-2 text-right">
                          <div className="border-t border-slate-400 w-28 pt-0.5 text-[10px]">
                            {previewDoc === "invoice" ? "Authorised signatory" : "Doctor"}
                          </div>
                        </div>
                      </div>
                      <div className="absolute z-10 border-2 border-dashed border-blue-600 pointer-events-none"
                        style={{ left: `${leftPct}%`, right: `${rightPct}%`, top: `${topPct}%`, bottom: `${bottomPct}%` }} />
                      <button type="button" aria-label={`Top margin ${m.top} millimetres. Drag or use arrow keys.`}
                        className={`${handleCls} cursor-ns-resize`}
                        style={{ left: "50%", top: `${topPct}%`, transform: "translate(-50%,-50%)" }}
                        onPointerDown={(e) => startLetterheadDrag("top", e)}
                        onKeyDown={(e) => letterheadHandleKey("top", e)}
                        data-testid="letterhead-handle-top">Top {m.top}mm</button>
                      <button type="button" aria-label={`Bottom margin ${m.bottom} millimetres. Drag or use arrow keys.`}
                        className={`${handleCls} cursor-ns-resize`}
                        style={{ left: "50%", top: `${100 - bottomPct}%`, transform: "translate(-50%,-50%)" }}
                        onPointerDown={(e) => startLetterheadDrag("bottom", e)}
                        onKeyDown={(e) => letterheadHandleKey("bottom", e)}
                        data-testid="letterhead-handle-bottom">Bottom {m.bottom}mm</button>
                      <button type="button" aria-label={`Left margin ${m.left} millimetres. Drag or use arrow keys.`}
                        className={`${handleCls} cursor-ew-resize`}
                        style={{ left: `${leftPct}%`, top: "50%", transform: "translate(-50%,-50%) rotate(-90deg)" }}
                        onPointerDown={(e) => startLetterheadDrag("left", e)}
                        onKeyDown={(e) => letterheadHandleKey("left", e)}
                        data-testid="letterhead-handle-left">Left {m.left}mm</button>
                      <button type="button" aria-label={`Right margin ${m.right} millimetres. Drag or use arrow keys.`}
                        className={`${handleCls} cursor-ew-resize`}
                        style={{ left: `${100 - rightPct}%`, top: "50%", transform: "translate(-50%,-50%) rotate(90deg)" }}
                        onPointerDown={(e) => startLetterheadDrag("right", e)}
                        onKeyDown={(e) => letterheadHandleKey("right", e)}
                        data-testid="letterhead-handle-right">Right {m.right}mm</button>
                      {[["top-left", leftPct, topPct, "nwse-resize"], ["top-right", 100 - rightPct, topPct, "nesw-resize"],
                        ["bottom-left", leftPct, 100 - bottomPct, "nesw-resize"], ["bottom-right", 100 - rightPct, 100 - bottomPct, "nwse-resize"]]
                        .map(([edge, x, y, cursor]) => (
                          <button key={edge} type="button" aria-label={`Drag ${edge} corner of print area`}
                            className={cornerCls}
                            style={{ left: `${x}%`, top: `${y}%`, transform: "translate(-50%,-50%)", cursor }}
                            onPointerDown={(e) => startLetterheadDrag(edge, e)}
                            data-testid={`letterhead-handle-${edge}`} />
                        ))}
                    </div>
                    <p className="text-xs text-slate-500 mt-2 text-center">
                      Blue box = where invoice/prescription details print. Pink = your header/footer/watermark design.
                      Drag edges or corners (arrow keys work too), then Save letterhead.
                    </p>
                  </div>
                );
              })()}
            </div>

            <div className="grid md:grid-cols-3 gap-4">
              {[
                { asset: "header", label: "Header image", hint: "Full-width strip, e.g. 2480×350px PNG/JPG. Max 10MB.", wide: true },
                { asset: "footer", label: "Footer image", hint: "Full-width strip, e.g. 2480×250px PNG/JPG. Max 10MB.", wide: true },
                { asset: "signature", label: "Signature image", hint: "Transparent PNG works best. Max 5MB.", wide: false },
              ].map(({ asset, label, hint, wide }) => (
                <div key={asset}>
                  <Label>{label}</Label>
                  <div className={`mt-1.5 ${wide ? "h-20" : "h-20"} rounded-xl border-2 border-dashed border-slate-200 bg-slate-50 flex items-center justify-center overflow-hidden`}>
                    {letterheadIds[asset] ? (
                      <img src={`${BACKEND_URL}/api/public/files/${letterheadIds[asset]}`} alt={label}
                        className="w-full h-full object-contain" data-testid={`letterhead-${asset}-preview`} />
                    ) : (
                      <span className="text-xs text-slate-400">No {asset}</span>
                    )}
                  </div>
                  <input ref={letterheadRefs[asset]} type="file" accept="image/png,image/jpeg,image/webp"
                    onChange={(e) => handleLetterheadUpload(asset, e)} className="hidden"
                    data-testid={`letterhead-${asset}-input`} />
                  <div className="flex gap-2 mt-2">
                    <Button type="button" variant="outline" size="sm"
                      onClick={() => letterheadRefs[asset].current?.click()}
                      data-testid={`letterhead-${asset}-upload-btn`}>
                      <Upload className="w-4 h-4 mr-1" /> {letterheadIds[asset] ? "Replace" : "Upload"}
                    </Button>
                    {letterheadIds[asset] && (
                      <Button type="button" variant="ghost" size="sm" className="text-red-600"
                        onClick={() => handleLetterheadRemove(asset)}
                        data-testid={`letterhead-${asset}-remove-btn`}>Remove</Button>
                    )}
                  </div>
                  <p className="text-xs text-slate-400 mt-1.5">{hint}</p>
                </div>
              ))}
            </div>

            <div className="grid sm:grid-cols-2 gap-4">
              <div>
                <Label>Document page size</Label>
                <div className="mt-1.5 flex gap-2">
                  {["A4", "A5"].map((size) => (
                    <Button key={size} type="button" size="sm"
                      variant={form.document_page_size === size ? "default" : "outline"}
                      className={form.document_page_size === size ? "bg-blue-600 hover:bg-blue-700" : ""}
                      onClick={() => setForm({ ...form, document_page_size: size })}
                      data-testid={`letterhead-pagesize-${size}`}>{size}</Button>
                  ))}
                </div>
                <p className="text-xs text-slate-400 mt-1.5">A5 suits prescription pads; A4 suits invoices.</p>
              </div>
            </div>

            {/* Live preview */}
            <div>
              <div className="flex items-center gap-2 flex-wrap mb-2">
                <Label>Preview</Label>
                {["invoice", "prescription"].map((d) => (
                  <Button key={d} type="button" size="sm"
                    variant={previewDoc === d ? "default" : "outline"}
                    className={previewDoc === d ? "bg-blue-600 hover:bg-blue-700" : ""}
                    onClick={() => setPreviewDoc(d)} data-testid={`letterhead-preview-${d}`}>
                    {d === "invoice" ? "Invoice / Bill" : "Prescription"}
                  </Button>
                ))}
                <Button type="button" size="sm" variant="outline" onClick={openLetterheadPreviewPdf}
                  data-testid="letterhead-preview-pdf-btn">Open sample PDF</Button>
                <Button type="button" size="sm" onClick={saveLetterhead} disabled={savingLetterhead || !loaded}
                  className="bg-blue-600 hover:bg-blue-700" data-testid="letterhead-save-btn">
                  {savingLetterhead ? <Loader2 className="w-3 h-3 animate-spin mr-1" /> : <Save className="w-3 h-3 mr-1" />} Save letterhead
                </Button>
                <span className="text-xs text-slate-400">Sample PDF saves first, then opens.</span>
              </div>
              <div className="mx-auto bg-white border border-slate-300 shadow-sm overflow-hidden flex flex-col"
                style={{ width: form.document_page_size === "A5" ? 300 : 420, maxWidth: "100%", aspectRatio: "210 / 297",
                  ...(form.letterhead_enabled && letterheadIds.background && !backgroundIsPdf ? {
                    backgroundImage: `url(${BACKEND_URL}/api/public/files/${letterheadIds.background})`,
                    backgroundSize: "100% 100%", backgroundRepeat: "no-repeat",
                  } : {}) }}
                data-testid="letterhead-live-preview">
                {form.letterhead_enabled && letterheadIds.background ? null
                : form.letterhead_enabled && letterheadIds.header ? (
                  <img src={`${BACKEND_URL}/api/public/files/${letterheadIds.header}`} alt="Letterhead header"
                    className="w-full object-contain" style={{ maxHeight: "14%" }} />
                ) : null}
                <div className="px-4 py-3 text-[12px] text-slate-700 flex-1"
                  style={form.letterhead_enabled && letterheadIds.background ? {
                    paddingTop: `${(Number(form.letterhead_margin_top_mm) || 0) / 210 * 100}%`,
                    paddingBottom: `${(Number(form.letterhead_margin_bottom_mm) || 0) / 210 * 100}%`,
                    paddingLeft: `${(Number(form.letterhead_margin_left_mm) || 0) / 210 * 100}%`,
                    paddingRight: `${(Number(form.letterhead_margin_right_mm) || 0) / 210 * 100}%`,
                  } : undefined}>
                  {previewDoc === "invoice" ? (
                    <>
                      <div className="flex justify-between"><strong className="text-slate-900">INVOICE</strong><span className="font-bold">PAID</span></div>
                      <div className="mt-2">Bill To<br /><strong>Sample Patient</strong></div>
                      <div className="mt-3 bg-slate-100 px-2 py-1 flex justify-between font-semibold"><span>Description</span><span>Amount</span></div>
                      <div className="px-2 py-1 flex justify-between border-b"><span>Consultation</span><span>Rs 600.00</span></div>
                      <div className="px-2 py-2 flex justify-between font-bold"><span>Total</span><span>Rs 600.00</span></div>
                    </>
                  ) : (
                    <>
                      <div className="flex justify-between"><span className="text-2xl font-bold text-slate-900">Rx</span><span>Date: today</span></div>
                      <div><strong>Patient: Sample Patient</strong><br />32 yrs | Female</div>
                      <div className="mt-2"><strong>Diagnosis:</strong> Sample diagnosis</div>
                      <div className="mt-3 bg-slate-100 px-2 py-1 font-semibold">Medicine · Dosage · Frequency · Duration</div>
                      <div className="px-2 py-1 border-b">Paracetamol 500mg · 1 tablet · Twice daily · 5 days</div>
                    </>
                  )}
                  <div className="text-right mt-6">
                    {form.letterhead_enabled && letterheadIds.signature && (
                      <img src={`${BACKEND_URL}/api/public/files/${letterheadIds.signature}`} alt="Signature"
                        className="h-10 object-contain ml-auto" />
                    )}
                    <div className="border-t border-slate-300 w-36 ml-auto pt-1 text-[11px]">
                      {previewDoc === "invoice" ? "Authorised signatory" : "Doctor"}
                    </div>
                  </div>
                </div>
                {form.letterhead_enabled && !letterheadIds.background && letterheadIds.footer ? (
                  <img src={`${BACKEND_URL}/api/public/files/${letterheadIds.footer}`} alt="Letterhead footer"
                    className="w-full object-contain" style={{ maxHeight: "10%" }} />
                ) : null}
              </div>
              <p className="text-xs text-slate-400 mt-2 text-center">{form.document_page_size} preview — actual PDF uses only your uploaded letterhead, or plain details if none.</p>
            </div>
          </CardContent>
        </Card>

        <Card className="border-slate-200 mb-6 order-9" data-testid="branding-card">
          <CardHeader {...sectionHeader("branding")}>
            <CardTitle className="text-lg flex items-center gap-2" style={{ fontFamily: "Manrope" }}>
              <Palette className="w-5 h-5 text-slate-500" /> Branding
            {chevron("branding")} </CardTitle>
          </CardHeader>
          <CardContent className={sectionBody("branding", "space-y-5")}>
            {/* Banner */}
            <div>
              <Label>Banner image (for microsite hero)</Label>
              <div className="mt-1.5 flex items-center gap-4 flex-wrap">
                <div className="w-48 h-24 rounded-xl border-2 border-dashed border-slate-200 bg-slate-50 flex items-center justify-center overflow-hidden">
                  {bannerFileId ? (
                    <img src={`${BACKEND_URL}/api/public/files/${bannerFileId}`} alt="Banner" className="w-full h-full object-cover" data-testid="settings-banner-preview" />
                  ) : (
                    <span className="text-xs text-slate-400">No banner</span>
                  )}
                </div>
                <div>
                  <input ref={bannerRef} type="file" accept="image/png,image/jpeg,image/webp" onChange={handleBannerUpload} className="hidden" data-testid="settings-banner-input" />
                  <Button type="button" variant="outline" onClick={() => bannerRef.current?.click()} data-testid="settings-banner-upload-btn">
                    <Upload className="w-4 h-4 mr-2" /> {bannerFileId ? "Replace banner" : "Upload banner"}
                  </Button>
                  <p className="text-xs text-slate-400 mt-2">Wide image. Max 10MB. Shown as the hero banner on your public microsite.</p>
                </div>
              </div>
            </div>

            {/* Color + Tagline */}
            <div className="grid sm:grid-cols-2 gap-4">
              <div>
                <Label>Primary color</Label>
                <div className="mt-1.5 flex items-center gap-3">
                  <input
                    type="color"
                    value={form.primary_color}
                    onChange={(e) => setForm({ ...form, primary_color: e.target.value.toUpperCase() })}
                    className="h-11 w-14 rounded-md cursor-pointer border border-slate-200"
                    data-testid="settings-color-input"
                  />
                  <Input
                    value={form.primary_color}
                    onChange={(e) => setForm({ ...form, primary_color: e.target.value.toUpperCase() })}
                    maxLength={7}
                    className="h-11 font-mono uppercase"
                  />
                </div>
                <p className="text-xs text-slate-400 mt-1.5">Applied to your microsite and key UI accents only — not documents.</p>
              </div>
              <div>
                <Label>Tagline (optional)</Label>
                <Input
                  value={form.tagline}
                  onChange={(e) => setForm({ ...form, tagline: e.target.value })}
                  placeholder="Quality care, close to home."
                  maxLength={60}
                  className="mt-1.5 h-11"
                  data-testid="settings-tagline-input"
                />
                <p className="text-xs text-slate-400 mt-1.5">Shown on your microsite header only — not documents.</p>
              </div>
            </div>

          </CardContent>
        </Card>

        {error && (
          <div className="mb-4 p-3 rounded-lg bg-red-50 order-10 border border-red-200 text-red-700 text-sm">
            {error}
          </div>
        )}

        <div className="flex justify-end order-10 mb-6">
          <Button type="submit" disabled={saving || !loaded} className="bg-blue-600 hover:bg-blue-700" data-testid="settings-save-btn">
            {saving ? <Loader2 className="w-4 h-4 animate-spin mr-2" /> : <Save className="w-4 h-4 mr-2" />}
            Save changes
          </Button>
        </div>
      </form>
    </div>
  );
}
