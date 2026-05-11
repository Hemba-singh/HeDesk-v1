import React, { useEffect, useRef, useState } from "react";
import { api, formatApiErrorDetail, formatINR } from "../lib/api";
import { Card, CardContent, CardHeader, CardTitle } from "../components/ui/card";
import { Button } from "../components/ui/button";
import { Input } from "../components/ui/input";
import { Label } from "../components/ui/label";
import { Textarea } from "../components/ui/textarea";
import { Badge } from "../components/ui/badge";
import { Loader2, Upload, Save, Building2, Crown, MessageSquare, AlertTriangle, CheckCircle2 } from "lucide-react";
import { Link } from "react-router-dom";
import { toast } from "sonner";

const BACKEND_URL = process.env.REACT_APP_BACKEND_URL;

export default function Settings() {
  const [form, setForm] = useState({
    name: "",
    address: "",
    phone: "",
    gstin: "",
    license_number: "",
    default_consultation_fee: "",
  });
  const [logoFileId, setLogoFileId] = useState(null);
  const [plan, setPlan] = useState(null);
  const [planExpiresAt, setPlanExpiresAt] = useState(null);
  const [integrations, setIntegrations] = useState(null);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const fileRef = useRef(null);

  const load = async () => {
    setLoading(true);
    try {
      const [settingsRes, intRes] = await Promise.all([
        api.get("/clinic/settings"),
        api.get("/system/integrations").catch(() => ({ data: null })),
      ]);
      const data = settingsRes.data;
      setForm({
        name: data.name || "",
        address: data.address || "",
        phone: data.phone || "",
        gstin: data.gstin || "",
        license_number: data.license_number || "",
        default_consultation_fee: data.default_consultation_fee != null ? String(data.default_consultation_fee) : "",
      });
      setLogoFileId(data.logo_file_id || null);
      setPlan(data.current_plan || data.plan);
      setPlanExpiresAt(data.plan_expires_at);
      setIntegrations(intRes.data);
    } catch (e) {
      toast.error("Failed to load settings");
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => { load(); }, []);

  const handleSave = async (e) => {
    e.preventDefault();
    setSaving(true);
    setError("");
    try {
      const payload = { ...form };
      if (payload.default_consultation_fee === "") {
        payload.default_consultation_fee = null;
      } else {
        payload.default_consultation_fee = parseFloat(payload.default_consultation_fee);
      }
      await api.put("/clinic/settings", payload);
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

  if (loading) {
    return (
      <div className="flex justify-center py-20">
        <Loader2 className="w-8 h-8 animate-spin text-blue-600" />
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
    <div className="p-6 lg:p-10 max-w-4xl mx-auto fade-in" data-testid="settings-page">
      <div className="mb-8">
        <div className="text-xs uppercase tracking-[0.2em] font-semibold text-blue-600 mb-2">
          Settings
        </div>
        <h1 className="text-3xl lg:text-4xl font-bold text-slate-900" style={{ fontFamily: "Manrope" }}>
          Clinic settings
        </h1>
        <p className="text-slate-600 mt-1">Update your clinic profile, branding, and defaults.</p>
      </div>

      {/* Plan banner */}
      <Card className="border-slate-200 mb-6" data-testid="settings-plan-card">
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

      {/* SMS / MSG91 status */}
      {integrations && (
        <Card className="border-slate-200 mb-6" data-testid="settings-sms-card">
          <CardContent className="p-5 flex items-start justify-between flex-wrap gap-3">
            <div className="flex items-start gap-3">
              <div className={`w-10 h-10 rounded-lg flex items-center justify-center ${integrations.msg91?.configured ? "bg-emerald-50" : "bg-amber-50"}`}>
                <MessageSquare className={`w-5 h-5 ${integrations.msg91?.configured ? "text-emerald-600" : "text-amber-600"}`} />
              </div>
              <div>
                <div className="text-sm font-medium text-slate-900 flex items-center gap-2">
                  SMS reminders (MSG91)
                  {integrations.msg91?.configured ? (
                    <Badge variant="outline" className="bg-emerald-50 text-emerald-700 border-emerald-200">
                      <CheckCircle2 className="w-3 h-3 mr-1" /> Connected
                    </Badge>
                  ) : (
                    <Badge variant="outline" className="bg-amber-50 text-amber-700 border-amber-200">
                      <AlertTriangle className="w-3 h-3 mr-1" /> Not configured
                    </Badge>
                  )}
                </div>
                <div className="text-xs text-slate-500 mt-1 max-w-md">
                  {integrations.msg91?.configured
                    ? "MSG91 is connected. Pro plan clinics can send SMS reminders to patients."
                    : "Add MSG91_AUTH_KEY and a DLT-approved MSG91_TEMPLATE_ID in backend .env to enable SMS. MSG91 requires your server IP to be whitelisted."}
                </div>
              </div>
            </div>
            {!integrations.msg91?.configured && (
              <a href="https://control.msg91.com" target="_blank" rel="noreferrer">
                <Button variant="outline" size="sm" data-testid="settings-msg91-setup-btn">Get MSG91 keys</Button>
              </a>
            )}
          </CardContent>
        </Card>
      )}

      <form onSubmit={handleSave}>
        <Card className="border-slate-200 mb-6">
          <CardHeader>
            <CardTitle className="text-lg flex items-center gap-2" style={{ fontFamily: "Manrope" }}>
              <Building2 className="w-5 h-5 text-slate-500" /> Clinic profile
            </CardTitle>
          </CardHeader>
          <CardContent className="space-y-4">
            <div className="grid sm:grid-cols-2 gap-4">
              <div className="sm:col-span-2">
                <Label>Clinic name</Label>
                <Input value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} required data-testid="settings-name-input" className="mt-1.5 h-11" />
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

        <Card className="border-slate-200 mb-6">
          <CardHeader>
            <CardTitle className="text-lg" style={{ fontFamily: "Manrope" }}>Logo</CardTitle>
          </CardHeader>
          <CardContent>
            <div className="flex items-center gap-6 flex-wrap">
              <div className="w-24 h-24 rounded-xl border-2 border-dashed border-slate-200 bg-slate-50 flex items-center justify-center overflow-hidden">
                {logoFileId ? (
                  <img
                    src={`${BACKEND_URL}/api/public/files/${logoFileId}`}
                    alt="Clinic logo"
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
                <p className="text-xs text-slate-400 mt-2">PNG, JPG, WebP, or SVG. Max 5MB. Appears on invoices and shared links.</p>
              </div>
            </div>
          </CardContent>
        </Card>

        {error && (
          <div className="mb-4 p-3 rounded-lg bg-red-50 border border-red-200 text-red-700 text-sm">
            {error}
          </div>
        )}

        <div className="flex justify-end">
          <Button type="submit" disabled={saving} className="bg-blue-600 hover:bg-blue-700" data-testid="settings-save-btn">
            {saving ? <Loader2 className="w-4 h-4 animate-spin mr-2" /> : <Save className="w-4 h-4 mr-2" />}
            Save changes
          </Button>
        </div>
      </form>
    </div>
  );
}
