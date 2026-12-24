import React, { useEffect, useRef, useState } from "react";
import { api, formatApiErrorDetail } from "../lib/api";
import { Button } from "./ui/button";
import { Input } from "./ui/input";
import { Label } from "./ui/label";
import { Textarea } from "./ui/textarea";
import { Loader2, Save, Upload, Trash2, Eye, Code2, LayoutTemplate } from "lucide-react";
import LockedFeature from "./LockedFeature";
import CustomMicrositeFrame, { CUSTOM_LIMITS } from "./CustomMicrositeFrame";
import { toast } from "sonner";

const BACKEND_URL = process.env.REACT_APP_BACKEND_URL || "";
const DAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"];
const blank = {
  hero_title: "", hero_subtitle: "", about: "", email: "", whatsapp: "",
  services: [], testimonials: [], gallery_file_ids: [], timings: {},
  map_url: "", instagram_url: "", facebook_url: "",
  seo_title: "", seo_description: "",
  show_services: true, show_doctors: true, show_gallery: true,
  show_testimonials: true, show_timings: true, show_map: true,
  content_mode: "builder", custom_html: "", custom_css: "", custom_js: "",
};
const STARTER_HTML = `<section class="hero">
  <h1>{{CLINIC_NAME}}</h1>
  <p>Quality care, easy online booking.</p>
  <a class="btn" href="{{BOOKING_URL}}">Book appointment</a>
  <a class="btn ghost" href="{{WHATSAPP_URL}}">WhatsApp us</a>
  <p class="muted">{{ADDRESS}} · {{PHONE}}</p>
</section>`;
const STARTER_CSS = `body{font-family:system-ui,sans-serif;color:#0f172a}
.hero{padding:64px 24px;text-align:center;background:linear-gradient(135deg,#eff6ff,#fff)}
.hero h1{font-size:42px;margin:0 0 12px}
.btn{display:inline-block;margin:16px 6px 0;padding:12px 22px;border-radius:12px;background:#2563eb;color:#fff;text-decoration:none;font-weight:600}
.btn.ghost{background:#fff;color:#2563eb;border:1px solid #bfdbfe}
.muted{color:#64748b;margin-top:24px}`;
const servicesToText = (list) => (list || []).map((s) =>
  [s.title, s.description, s.price_label].filter(Boolean).join(" | ")).join("\n");
const textToServices = (text) => text.split("\n").map((line) => {
  const [title = "", description = "", price_label = ""] = line.split("|").map((x) => x.trim());
  return { title, description, price_label };
}).filter((s) => s.title);
const testimonialsToText = (list) => (list || []).map((t) =>
  `${t.name} | ${t.rating || 5} | ${t.text}`).join("\n");
const textToTestimonials = (text) => text.split("\n").map((line) => {
  const parts = line.split("|").map((x) => x.trim());
  const rating = parseInt(parts[1], 10);
  return { name: parts[0] || "", rating: Number.isNaN(rating) ? 5 : Math.max(1, Math.min(5, rating)), text: parts.slice(2).join(" | ") };
}).filter((t) => t.name && t.text);

/** Editable full landing page for the clinic microsite. */
export default function MicrositeEditor({ initial, slug, bannerFileId, onBanner, clinic }) {
  const [m, setM] = useState(blank);
  const [servicesText, setServicesText] = useState("");
  const [testimonialsText, setTestimonialsText] = useState("");
  const [saving, setSaving] = useState(false);
  const [uploading, setUploading] = useState(false);
  const galleryRef = useRef(null);
  const bannerRef = useRef(null);

  useEffect(() => {
    const next = { ...blank, ...(initial || {}) };
    setM(next);
    setServicesText(servicesToText(next.services));
    setTestimonialsText(testimonialsToText(next.testimonials));
  }, [initial]);

  const set = (key, value) => setM((s) => ({ ...s, [key]: value }));

  const save = async () => {
    setSaving(true);
    try {
      const payload = {
        ...m,
        services: textToServices(servicesText),
        testimonials: textToTestimonials(testimonialsText),
      };
      const { data } = await api.put("/clinic/settings", { microsite: payload });
      if (data.microsite) setM({ ...blank, ...data.microsite });
      toast.success("Landing page saved — live on your microsite");
    } catch (e) {
      toast.error(formatApiErrorDetail(e.response?.data?.detail) || "Save failed");
    } finally { setSaving(false); }
  };

  const uploadGallery = async (e) => {
    const files = Array.from(e.target.files || []);
    e.target.value = "";
    if (!files.length) return;
    setUploading(true);
    try {
      const ids = [...(m.gallery_file_ids || [])];
      for (const file of files.slice(0, 12 - ids.length)) {
        const fd = new FormData();
        fd.append("file", file);
        const { data } = await api.post("/clinic/microsite/gallery", fd, {
          headers: { "Content-Type": "multipart/form-data" },
        });
        ids.push(data.file_id);
      }
      set("gallery_file_ids", ids);
      toast.success("Gallery photo added");
    } catch (err) {
      toast.error(formatApiErrorDetail(err.response?.data?.detail) || "Upload failed");
    } finally { setUploading(false); }
  };

  const removeGallery = async (id) => {
    try {
      await api.delete(`/clinic/microsite/gallery/${id}`);
      set("gallery_file_ids", (m.gallery_file_ids || []).filter((x) => x !== id));
    } catch (err) {
      toast.error(formatApiErrorDetail(err.response?.data?.detail) || "Remove failed");
    }
  };

  const field = (label, key, props = {}) => (
    <div>
      <Label>{label}</Label>
      <Input value={m[key] || ""} onChange={(e) => set(key, e.target.value)} className="mt-1.5 h-11" {...props} />
    </div>
  );
  const toggle = (label, key) => (
    <label className="flex items-center gap-2 text-sm text-slate-700 cursor-pointer">
      <input type="checkbox" checked={m[key] !== false}
        onChange={(e) => set(key, e.target.checked)} className="w-4 h-4 accent-blue-600" />
      {label}
    </label>
  );

  return (
    <div className="border-t border-slate-100 pt-5 space-y-6" data-testid="microsite-editor">
      <div>
        <div className="font-semibold text-slate-900" style={{ fontFamily: "Manrope" }}>Landing page content</div>
        <p className="text-xs text-slate-500 mt-1">
          Hero, services, doctors, timings, gallery, testimonials, booking, contact, map and SEO — all editable here.
        </p>
      </div>

      <div>
        <Label>Home page design</Label>
        <div className="mt-2 flex flex-wrap gap-2" role="radiogroup" aria-label="Microsite content mode">
          <Button type="button" variant={m.content_mode !== "custom" ? "default" : "outline"}
            onClick={() => set("content_mode", "builder")} data-testid="microsite-mode-builder">
            <LayoutTemplate className="w-4 h-4 mr-2" /> Builder
          </Button>
          <Button type="button" variant={m.content_mode === "custom" ? "default" : "outline"}
            onClick={() => set("content_mode", "custom")} data-testid="microsite-mode-custom">
            <Code2 className="w-4 h-4 mr-2" /> Custom HTML / CSS / JS
          </Button>
        </div>
        <p className="text-xs text-slate-500 mt-2">
          {m.content_mode === "custom"
            ? "Your code replaces the builder home page and runs in a secure sandbox. Header, booking and contact pages stay available."
            : "Use the ready-made HeDesk sections below, or switch to custom code for your own design."}
        </p>
      </div>

      {m.content_mode === "custom" ? (<LockedFeature feature="custom_microsite">
        <div className="space-y-4" data-testid="microsite-custom-editor">
          {!(m.custom_html || m.custom_css || m.custom_js) && (
            <Button type="button" variant="outline" onClick={() => setM((prev) => ({
              ...prev, custom_html: STARTER_HTML, custom_css: STARTER_CSS,
            }))}>
              Insert starter template
            </Button>
          )}
          {[
            ["HTML", "custom_html", 10, "<section>…</section>"],
            ["CSS", "custom_css", 8, ".hero { … }"],
            ["JavaScript", "custom_js", 8, "document.querySelector(…)"],
          ].map(([label, key, rows, placeholder]) => (
            <div key={key}>
              <div className="flex items-center justify-between gap-3">
                <Label>{label}</Label>
                <span className="text-xs text-slate-400">
                  {(m[key] || "").length.toLocaleString()} / {CUSTOM_LIMITS[key].toLocaleString()} characters
                </span>
              </div>
              <Textarea value={m[key] || ""} onChange={(e) => set(key, e.target.value)}
                rows={rows} maxLength={CUSTOM_LIMITS[key]} spellCheck={false}
                className="mt-1.5 font-mono text-sm" placeholder={placeholder}
                data-testid={`microsite-${key}`} />
            </div>
          ))}
          <p className="text-xs text-slate-500">
            Placeholders in HTML: {"{{CLINIC_NAME}}"}, {"{{PHONE}}"}, {"{{ADDRESS}}"}, {"{{EMAIL}}"}, {"{{BOOKING_URL}}"}, {"{{WHATSAPP_URL}}"}. Use https images/fonts/scripts only.
          </p>
          <div>
            <Label>Live preview (sandboxed)</Label>
            <div className="mt-2 overflow-hidden rounded-xl border border-slate-200 bg-white">
              <CustomMicrositeFrame microsite={m}
                clinic={{ ...(clinic || {}), microsite: m }}
                bookingUrl={slug ? `/c/${slug}/book` : "/book"}
                title="Custom microsite preview" minHeight={420} />
            </div>
          </div>
        </div>
      </LockedFeature>) : (<>
      <div className="grid sm:grid-cols-2 gap-4">
        {field("Hero headline", "hero_title", { placeholder: "Gentle dental care in Imphal" })}
        {field("Contact email", "email", { placeholder: "care@yourclinic.in" })}
      </div>
      <div>
        <Label>Hero sub-headline</Label>
        <Textarea value={m.hero_subtitle || ""} onChange={(e) => set("hero_subtitle", e.target.value)}
          rows={2} className="mt-1.5" placeholder="Book online in under a minute…" />
      </div>
      <div className="flex items-center gap-3 flex-wrap">
        {bannerFileId && (
          <img src={`${BACKEND_URL}/api/public/files/${bannerFileId}`} alt="Hero banner"
            className="w-28 h-16 object-cover rounded-lg border border-slate-200" />
        )}
        <input ref={bannerRef} type="file" accept="image/png,image/jpeg,image/webp" className="hidden"
          onChange={(e) => { onBanner?.(e); }} />
        <Button type="button" variant="outline" size="sm" onClick={() => bannerRef.current?.click()}>
          <Upload className="w-4 h-4 mr-2" /> {bannerFileId ? "Replace hero image" : "Upload hero image"}
        </Button>
        <span className="text-xs text-slate-400">Wide photo works best (PNG/JPG/WebP).</span>
      </div>
      <div>
        <Label>About your clinic</Label>
        <Textarea value={m.about || ""} onChange={(e) => set("about", e.target.value)}
          rows={4} className="mt-1.5" placeholder="Your story, specialties, facilities…" />
      </div>
      <div>
        <Label>Services — one per line: Title | Description | Price</Label>
        <Textarea value={servicesText} onChange={(e) => setServicesText(e.target.value)}
          rows={5} className="mt-1.5 font-mono text-sm"
          placeholder={"Root canal | Painless single-visit RCT | ₹3,500 onwards\nBraces | Metal & ceramic options | EMI available"} />
      </div>
      <div>
        <Label>Patient testimonials — one per line: Name | Stars (1-5) | Review</Label>
        <Textarea value={testimonialsText} onChange={(e) => setTestimonialsText(e.target.value)}
          rows={4} className="mt-1.5 font-mono text-sm"
          placeholder="Priya S. | 5 | Painless treatment, booked online in a minute." />
        <p className="text-xs text-slate-400 mt-1">Only add real patient reviews.</p>
      </div>

      <div>
        <Label>Clinic timings (leave blank = Closed; empty all = taken from doctor schedules)</Label>
        <div className="grid sm:grid-cols-2 gap-3 mt-2">
          {DAYS.map((day) => (
            <div key={day} className="flex items-center gap-2">
              <span className="w-24 text-sm text-slate-600 capitalize">{day}</span>
              <Input value={m.timings?.[day] || ""} placeholder="9:00 AM – 8:00 PM"
                onChange={(e) => set("timings", { ...(m.timings || {}), [day]: e.target.value })}
                className="h-10" />
            </div>
          ))}
        </div>
      </div>

      <div>
        <Label>Gallery photos (max 12)</Label>
        <div className="flex flex-wrap gap-3 mt-2">
          {(m.gallery_file_ids || []).map((id) => (
            <div key={id} className="relative group">
              <img src={`${BACKEND_URL}/api/public/files/${id}`} alt="Gallery"
                className="w-24 h-24 object-cover rounded-xl border border-slate-200" />
              <button type="button" onClick={() => removeGallery(id)} aria-label="Remove photo"
                className="absolute -top-2 -right-2 bg-white border border-slate-200 rounded-full p-1 shadow hover:text-red-600">
                <Trash2 className="w-3.5 h-3.5" />
              </button>
            </div>
          ))}
          <input ref={galleryRef} type="file" multiple accept="image/png,image/jpeg,image/webp"
            className="hidden" onChange={uploadGallery} />
          <Button type="button" variant="outline" className="h-24 w-24 flex-col gap-1"
            disabled={uploading || (m.gallery_file_ids || []).length >= 12}
            onClick={() => galleryRef.current?.click()}>
            {uploading ? <Loader2 className="w-5 h-5 animate-spin" /> : <Upload className="w-5 h-5" />}
            <span className="text-xs">Add photos</span>
          </Button>
        </div>
      </div>

      <div className="grid sm:grid-cols-2 gap-4">
        {field("WhatsApp number", "whatsapp", { placeholder: "+91 98765 43210" })}
        {field("Google Maps link", "map_url", { placeholder: "Paste your clinic's Google Maps link" })}
        {field("Instagram URL", "instagram_url", { placeholder: "https://instagram.com/yourclinic" })}
        {field("Facebook URL", "facebook_url", { placeholder: "https://facebook.com/yourclinic" })}
        {field("SEO title (Google)", "seo_title", { placeholder: "Best dental clinic in Imphal | Your Clinic" })}
      </div>
      <div>
        <Label>SEO description (Google)</Label>
        <Textarea value={m.seo_description || ""} onChange={(e) => set("seo_description", e.target.value)}
          rows={2} className="mt-1.5" maxLength={320}
          placeholder="Services, area and why patients choose you — about 150 characters." />
      </div>

      <div>
        <Label>Show sections</Label>
        <div className="flex flex-wrap gap-x-5 gap-y-2 mt-2">
          {toggle("Services", "show_services")}
          {toggle("Doctors", "show_doctors")}
          {toggle("Gallery", "show_gallery")}
          {toggle("Testimonials", "show_testimonials")}
          {toggle("Timings", "show_timings")}
          {toggle("Map", "show_map")}
        </div>
      </div>

      </>)}
      <div className="flex flex-wrap gap-3">
        <Button type="button" onClick={save} disabled={saving} className="bg-blue-600 hover:bg-blue-700"
          data-testid="microsite-save-btn">
          {saving ? <Loader2 className="w-4 h-4 animate-spin mr-2" /> : <Save className="w-4 h-4 mr-2" />}
          Save landing page
        </Button>
        {slug && (
          <Button type="button" variant="outline" onClick={() => window.open(`/c/${slug}`, "_blank")}>
            <Eye className="w-4 h-4 mr-2" /> Preview
          </Button>
        )}
      </div>
    </div>
  );
}
