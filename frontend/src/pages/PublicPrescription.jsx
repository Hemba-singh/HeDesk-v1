import React, { useEffect, useState } from "react";
import { useParams } from "react-router-dom";
import axios from "axios";
import { Loader2, Download, FileText } from "lucide-react";
import { Button } from "../components/ui/button";

const BACKEND_URL = process.env.REACT_APP_BACKEND_URL || "";
const API = `${BACKEND_URL}/api`;

// Landing page for the WhatsApp prescription_ready dynamic button:
// https://hedesk.help/prescription/<share-token>
// The template has no document header, so this page is where the
// patient opens/downloads the letterhead PDF.
export default function PublicPrescription() {
  const { token } = useParams();
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(true);
  const [notFound, setNotFound] = useState(false);

  useEffect(() => {
    (async () => {
      try {
        const { data } = await axios.get(`${API}/public/prescription/${token}`);
        setData(data);
      } catch (e) {
        setNotFound(true);
      } finally {
        setLoading(false);
      }
    })();
  }, [token]);

  if (loading) {
    return (
      <div className="min-h-screen flex items-center justify-center">
        <Loader2 className="w-8 h-8 animate-spin text-blue-600" />
      </div>
    );
  }
  if (notFound || !data) {
    return (
      <div className="min-h-screen flex items-center justify-center bg-slate-50 px-4">
        <div className="text-center max-w-md">
          <FileText className="w-12 h-12 text-slate-300 mx-auto mb-4" />
          <h1 className="text-2xl font-bold text-slate-900" style={{ fontFamily: "Manrope" }}>
            Prescription not found
          </h1>
          <p className="text-slate-600 mt-2">The link may have expired or been revoked.</p>
        </div>
      </div>
    );
  }

  const rx = data.prescription || {};
  const pdfUrl = `${API}/public/prescription/${token}/pdf`;
  const dateLabel = rx.date
    ? new Date(rx.date).toLocaleDateString("en-IN", { day: "numeric", month: "long", year: "numeric" })
    : null;

  return (
    <div className="min-h-screen bg-slate-100 py-8 px-4" data-testid="public-prescription-page">
      <div className="max-w-xl mx-auto bg-white rounded-2xl shadow-lg shadow-slate-300/30 border border-slate-200 p-8 text-center">
        <FileText className="w-12 h-12 text-blue-600 mx-auto mb-4" />
        <h1 className="text-2xl font-bold tracking-tight text-slate-900" style={{ fontFamily: "Manrope" }}>
          Your prescription is ready
        </h1>
        {rx.patient_name && (
          <p className="text-slate-600 mt-2">
            {rx.patient_name}
            {dateLabel ? ` · ${dateLabel}` : ""}
          </p>
        )}
        <div className="mt-6 flex flex-col sm:flex-row gap-3 justify-center">
          <Button asChild>
            <a href={pdfUrl} target="_blank" rel="noreferrer" data-testid="prescription-view-pdf">
              <FileText className="w-4 h-4 mr-2" /> View prescription PDF
            </a>
          </Button>
          <Button asChild variant="outline">
            <a href={pdfUrl} download data-testid="prescription-download-pdf">
              <Download className="w-4 h-4 mr-2" /> Download
            </a>
          </Button>
        </div>
        <p className="text-xs text-slate-400 mt-6">
          This link is private to you. Please do not share it.
        </p>
      </div>
    </div>
  );
}
