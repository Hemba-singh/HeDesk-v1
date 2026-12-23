import React, { useEffect, useRef, useState } from "react";
import { api, formatApiErrorDetail } from "../lib/api";
import { Input } from "./ui/input";
import { Button } from "./ui/button";
import { Loader2, Search, UserPlus, X } from "lucide-react";
import { toast } from "sonner";
import { aadhaarDigits, aadhaarError, formatAadhaarInput } from "../lib/aadhaar";

// Patient picker that searches the server as you type, so it keeps
// working past the first 200 patients (the old fixed <Select> did not).
//
// Primary endpoint (clinic-plus backend):
//   GET /api/patients/search?q=<text>&limit=<n>
// If that is not deployed yet (404), fall back to the existing list
// endpoint GET /api/patients?q=<text>&limit=<n> and filter client-side,
// so the picker works before and after the backend lands.
//
// Props:
//   selected      patient object ({ patient_id, name, phone, ... }) or null
//   onSelect      (patient, { created }) => void — explicit pick only;
//                 nothing is ever preselected by this component
//   onClear       () => void (optional; defaults to onSelect(null))
//   allowCreate   show "New patient" inline form (name + phone + age)
//   createLabel   label for the create submit button
//   onQueryChange (text) => void — for list-page search use
//   placeholder, testId, autoFocus

function normalizePatient(p) {
  if (!p) return null;
  return { ...p, patient_id: p.patient_id || p.id || p._id || "" };
}

function extractList(data) {
  if (Array.isArray(data)) return data;
  return data?.items || data?.patients || data?.results || [];
}

// Remember a 404 for the session so we don't re-probe on every keystroke.
let typeaheadUnavailable = false;

export async function searchPatients(q, limit = 10) {
  const query = (q || "").trim();
  if (!typeaheadUnavailable) {
    try {
      const { data } = await api.get("/patients/search", {
        params: { q: query, limit },
      });
      return extractList(data).map(normalizePatient).filter((p) => p.patient_id);
    } catch (e) {
      if (e.response?.status !== 404) throw e;
      typeaheadUnavailable = true;
    }
  }
  const { data } = await api.get("/patients", { params: { q: query, limit: Math.max(limit, 50) } });
  const needle = query.toLowerCase();
  const digits = query.replace(/\D/g, "");
  return extractList(data)
    .map(normalizePatient)
    .filter((p) => p.patient_id)
    .filter(
      (p) =>
        !needle ||
        (p.name || "").toLowerCase().includes(needle) ||
        (digits && (p.phone || "").replace(/\D/g, "").includes(digits))
    )
    .slice(0, limit);
}

export default function PatientTypeahead({
  selected = null,
  onSelect,
  onClear,
  allowCreate = false,
  createLabel = "Add & select",
  onQueryChange,
  placeholder = "Search patient by name or phone…",
  testId = "patient-typeahead",
  autoFocus = false,
}) {
  const [query, setQuery] = useState("");
  const [results, setResults] = useState([]);
  const [open, setOpen] = useState(false);
  const [loading, setLoading] = useState(false);
  const [highlight, setHighlight] = useState(0);
  const [creating, setCreating] = useState(false);
  const [newPatient, setNewPatient] = useState({ name: "", phone: "", age: "", gender: "other" });
  const [saving, setSaving] = useState(false);
  const [createError, setCreateError] = useState("");
  const rootRef = useRef(null);
  const requestRef = useRef(0);

  // Debounced server search.
  useEffect(() => {
    if (selected || creating) return;
    const q = query.trim();
    if (!q) {
      setResults([]);
      return;
    }
    const t = setTimeout(async () => {
      const req = ++requestRef.current;
      setLoading(true);
      try {
        const list = await searchPatients(q, 10);
        if (requestRef.current === req) {
          setResults(list);
          setHighlight(0);
          setOpen(true);
        }
      } catch (e) {
        if (requestRef.current === req) setResults([]);
      } finally {
        if (requestRef.current === req) setLoading(false);
      }
    }, 250);
    return () => clearTimeout(t);
  }, [query, selected, creating]);

  useEffect(() => {
    const onDocClick = (e) => {
      if (rootRef.current && !rootRef.current.contains(e.target)) setOpen(false);
    };
    document.addEventListener("mousedown", onDocClick);
    return () => document.removeEventListener("mousedown", onDocClick);
  }, []);

  const pick = (patient, created = false) => {
    setOpen(false);
    setCreating(false);
    setQuery(patient?.name || "");
    onSelect?.(patient, { created });
  };

  const clear = () => {
    setQuery("");
    setResults([]);
    if (onClear) onClear();
    else onSelect?.(null, { created: false });
  };

  const startCreate = () => {
    const q = query.trim();
    const looksLikePhone = /^[\d+\s-]{6,}$/.test(q);
    setNewPatient({
      name: looksLikePhone ? "" : q,
      phone: looksLikePhone ? q : "",
      age: "",
      gender: "other",
      aadhar_number: "",
    });
    setCreateError("");
    setCreating(true);
    setOpen(false);
  };

  const submitCreate = async () => {
    setCreateError("");
    if (!newPatient.name.trim()) { setCreateError("Enter the patient's name"); return; }
    if (newPatient.phone.replace(/\D/g, "").length < 10) { setCreateError("Enter a valid phone number"); return; }
    if (newPatient.age === "" || Number(newPatient.age) < 0) { setCreateError("Enter age"); return; }
    if (aadhaarError(newPatient.aadhar_number)) { setCreateError(aadhaarError(newPatient.aadhar_number)); return; }
    setSaving(true);
    try {
      const { data } = await api.post("/patients", {
        name: newPatient.name.trim(),
        phone: newPatient.phone.trim(),
        age: parseInt(newPatient.age, 10),
        gender: newPatient.gender,
        aadhar_number: aadhaarDigits(newPatient.aadhar_number),
      });
      const patient = normalizePatient(data?.patient || data);
      if (!patient?.patient_id) throw new Error("Patient created but no id returned");
      toast.success(`Patient added · ${patient.name}`);
      pick(patient, true);
    } catch (e) {
      setCreateError(
        e.message && !e.response
          ? e.message
          : formatApiErrorDetail(e.response?.data?.detail) || "Could not add patient"
      );
    } finally {
      setSaving(false);
    }
  };

  const onKeyDown = (e) => {
    if (!open || results.length === 0) return;
    if (e.key === "ArrowDown") {
      e.preventDefault();
      setHighlight((h) => Math.min(h + 1, results.length - 1));
    } else if (e.key === "ArrowUp") {
      e.preventDefault();
      setHighlight((h) => Math.max(h - 1, 0));
    } else if (e.key === "Enter") {
      e.preventDefault();
      if (results[highlight]) pick(results[highlight]);
    } else if (e.key === "Escape") {
      setOpen(false);
    }
  };

  if (selected) {
    return (
      <div
        className="mt-1.5 flex items-center gap-3 rounded-lg border border-blue-200 bg-blue-50 px-3 py-2.5"
        data-testid={`${testId}-selected`}
      >
        <div className="w-8 h-8 rounded-full bg-blue-600 text-white flex items-center justify-center text-sm font-semibold shrink-0">
          {(selected.name || "?").charAt(0).toUpperCase()}
        </div>
        <div className="flex-1 min-w-0">
          <div className="text-sm font-semibold text-slate-900 truncate">{selected.name}</div>
          <div className="text-xs text-slate-500 truncate">
            {selected.phone || ""}
            {selected.age != null && selected.age !== "" ? ` · ${selected.age}y` : ""}
          </div>
        </div>
        <button
          type="button"
          onClick={clear}
          className="text-slate-400 hover:text-slate-700 shrink-0"
          data-testid={`${testId}-clear`}
          title="Choose a different patient"
          aria-label="Choose a different patient"
        >
          <X className="w-4 h-4" />
        </button>
      </div>
    );
  }

  if (creating) {
    return (
      <div className="mt-1.5 rounded-lg border border-slate-200 bg-slate-50 p-3 space-y-2" data-testid={`${testId}-create`}>
        <div className="text-xs font-semibold uppercase tracking-wider text-slate-500">New patient</div>
        <div className="grid grid-cols-2 gap-2">
          <Input
            value={newPatient.name}
            onChange={(e) => setNewPatient({ ...newPatient, name: e.target.value })}
            placeholder="Full name"
            autoFocus
            data-testid={`${testId}-new-name`}
            className="h-10 bg-white"
          />
          <Input
            value={newPatient.phone}
            onChange={(e) => setNewPatient({ ...newPatient, phone: e.target.value })}
            placeholder="Phone"
            inputMode="tel"
            data-testid={`${testId}-new-phone`}
            className="h-10 bg-white"
          />
          <Input
            value={newPatient.age}
            onChange={(e) => setNewPatient({ ...newPatient, age: e.target.value.replace(/\D/g, "").slice(0, 3) })}
            placeholder="Age"
            inputMode="numeric"
            data-testid={`${testId}-new-age`}
            className="h-10 bg-white"
          />
          <select
            value={newPatient.gender}
            onChange={(e) => setNewPatient({ ...newPatient, gender: e.target.value })}
            data-testid={`${testId}-new-gender`}
            className="h-10 rounded-md border border-slate-200 bg-white px-2 text-sm text-slate-700"
            aria-label="Gender"
          >
            <option value="other">Gender: Other</option>
            <option value="male">Male</option>
            <option value="female">Female</option>
          </select>
          <Input
            value={newPatient.aadhar_number || ""}
            onChange={(e) => setNewPatient({ ...newPatient, aadhar_number: formatAadhaarInput(e.target.value) })}
            placeholder="Aadhaar (optional)"
            inputMode="numeric"
            autoComplete="off"
            data-testid={`${testId}-new-aadhaar`}
            className="h-10 bg-white col-span-2"
          />
        </div>
        {createError && (
          <div className="text-sm text-red-700 bg-red-50 border border-red-200 rounded-lg px-3 py-2" data-testid={`${testId}-create-error`}>
            {createError}
          </div>
        )}
        <div className="flex gap-2">
          <Button
            type="button"
            onClick={submitCreate}
            disabled={saving}
            className="bg-blue-600 hover:bg-blue-700"
            data-testid={`${testId}-create-submit`}
          >
            {saving ? <Loader2 className="w-4 h-4 animate-spin" /> : createLabel}
          </Button>
          <Button type="button" variant="outline" onClick={() => setCreating(false)} disabled={saving}>
            Back to search
          </Button>
        </div>
      </div>
    );
  }

  return (
    <div className="relative" ref={rootRef}>
      <Search className="w-4 h-4 absolute left-3 top-1/2 -translate-y-1/2 text-slate-400 pointer-events-none" />
      <Input
        value={query}
        onChange={(e) => {
          setQuery(e.target.value);
          onQueryChange?.(e.target.value);
          if (e.target.value.trim()) setOpen(true);
        }}
        onFocus={() => { if (query.trim()) setOpen(true); }}
        onKeyDown={onKeyDown}
        placeholder={placeholder}
        autoFocus={autoFocus}
        data-testid={testId}
        className="mt-1.5 pl-9 h-10"
        autoComplete="off"
      />
      {loading && (
        <Loader2 className="w-4 h-4 animate-spin text-blue-600 absolute right-3 top-1/2 -translate-y-1/2" />
      )}
      {open && query.trim() && (
        <div
          className="absolute z-50 mt-1 w-full rounded-lg border border-slate-200 bg-white shadow-lg overflow-hidden"
          data-testid={`${testId}-results`}
        >
          {results.length === 0 && !loading ? (
            <div className="px-3 py-2.5 text-sm text-slate-500">No matching patient</div>
          ) : (
            results.map((p, i) => (
              <button
                key={p.patient_id}
                type="button"
                onMouseDown={(e) => { e.preventDefault(); pick(p); }}
                onMouseEnter={() => setHighlight(i)}
                className={`w-full flex items-center gap-3 px-3 py-2.5 text-left ${i === highlight ? "bg-blue-50" : "bg-white"}`}
                data-testid={`${testId}-option-${p.patient_id}`}
              >
                <span className="w-8 h-8 rounded-full bg-gradient-to-br from-blue-500 to-sky-400 text-white flex items-center justify-center text-sm font-semibold shrink-0">
                  {(p.name || "?").charAt(0).toUpperCase()}
                </span>
                <span className="min-w-0">
                  <span className="block text-sm font-medium text-slate-900 truncate">{p.name}</span>
                  <span className="block text-xs text-slate-500 truncate">
                    {p.phone || ""}
                    {p.age != null && p.age !== "" ? ` · ${p.age}y` : ""}
                  </span>
                </span>
              </button>
            ))
          )}
          {allowCreate && (
            <button
              type="button"
              onMouseDown={(e) => { e.preventDefault(); startCreate(); }}
              className="w-full flex items-center gap-2 px-3 py-2.5 text-left text-sm font-medium text-blue-700 border-t border-slate-100 hover:bg-blue-50"
              data-testid={`${testId}-new`}
            >
              <UserPlus className="w-4 h-4" /> New patient
              {query.trim() ? <span className="text-slate-500 font-normal truncate">“{query.trim()}”</span> : null}
            </button>
          )}
        </div>
      )}
      {allowCreate && !open && (
        <button
          type="button"
          onClick={startCreate}
          className="mt-1.5 inline-flex items-center gap-1.5 text-sm font-medium text-blue-700 hover:text-blue-800"
          data-testid={`${testId}-new-link`}
        >
          <UserPlus className="w-4 h-4" /> New patient
        </button>
      )}
    </div>
  );
}
