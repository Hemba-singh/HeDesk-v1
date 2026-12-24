import React, { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { publicApi, useMicrositeContext } from "./MicrositeLayout";
import { Card, CardContent } from "../../components/ui/card";
import { Stethoscope, Loader2 } from "lucide-react";

export default function MicrositeDoctors() {
  const { clinic, slug, basePath } = useMicrositeContext();
  const [doctors, setDoctors] = useState([]);
  const [loading, setLoading] = useState(true);
  const primary = clinic.primary_color || "#2563EB";

  useEffect(() => {
    publicApi.get(`/public/clinic/${slug}/doctors`).then(({ data }) => setDoctors(data)).finally(() => setLoading(false));
  }, [slug]);

  return (
    <div data-testid="microsite-doctors">
      <div className="text-xs uppercase tracking-widest font-bold mb-2" style={{ color: primary }}>Our team</div>
      <h1 className="text-3xl sm:text-4xl font-bold text-slate-900 mb-2" style={{ fontFamily: "Manrope" }}>Our doctors</h1>
      <p className="text-slate-500 mb-8">Pick a doctor and book directly from their profile.</p>
      {loading ? (
        <div className="py-10 flex justify-center"><Loader2 className="w-6 h-6 animate-spin text-slate-400" /></div>
      ) : doctors.length === 0 ? (
        <div className="py-10 text-center text-slate-400">No doctors listed yet.</div>
      ) : (
        <div className="grid sm:grid-cols-2 lg:grid-cols-3 gap-4">
          {doctors.map((d) => (
            <Card key={d.user_id} className="border-slate-200 shadow-sm hover:shadow-lg hover:-translate-y-1 transition-all" data-testid={`microsite-doctor-${d.user_id}`}>
              <CardContent className="p-6">
                <div className="w-14 h-14 rounded-full flex items-center justify-center text-white font-bold text-xl mb-4 shadow-md" style={{ background: `linear-gradient(135deg, ${primary}, ${shade(primary, -0.15)})` }}>
                  {d.name.replace(/^dr\.?\s*/i, "")[0]?.toUpperCase() || "D"}
                </div>
                <div className="font-semibold text-slate-900 text-lg" style={{ fontFamily: "Manrope" }}>{d.name}</div>
                {(d.specialty || d.qualifications) && <div className="text-sm text-slate-500 mt-1">{[d.specialty, d.qualifications].filter(Boolean).join(" · ")}</div>}
                {d.reg_no && <div className="text-xs text-slate-400 mt-1">Reg. {d.reg_no}</div>}
                {(d.timings || d.consultation_fee != null) && <div className="text-sm text-slate-600 mt-2">{[d.timings, d.consultation_fee != null ? `Fee ₹${d.consultation_fee}` : ""].filter(Boolean).join(" · ")}</div>}
                <div className="mb-4" />
                <Link
                  to={`${basePath}/book?doctor=${d.user_id}`}
                  className="inline-flex items-center gap-2 text-sm font-medium hover:underline"
                  style={{ color: primary }}
                  data-testid={`microsite-doctor-book-${d.user_id}`}
                >
                  Book with {d.name.split(" ").slice(0, 2).join(" ")} →
                </Link>
              </CardContent>
            </Card>
          ))}
        </div>
      )}
    </div>
  );
}

function shade(hex, pct) {
  try {
    const n = parseInt(hex.slice(1), 16);
    let r = (n >> 16) & 255, g = (n >> 8) & 255, b = n & 255;
    r = Math.round(Math.min(255, Math.max(0, r + 255 * pct)));
    g = Math.round(Math.min(255, Math.max(0, g + 255 * pct)));
    b = Math.round(Math.min(255, Math.max(0, b + 255 * pct)));
    return `#${((1 << 24) + (r << 16) + (g << 8) + b).toString(16).slice(1)}`;
  } catch { return hex; }
}
