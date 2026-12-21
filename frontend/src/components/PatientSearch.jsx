import React, { useEffect, useRef, useState } from "react";
import { api } from "../lib/api";
import { Input } from "./ui/input";
import { X } from "lucide-react";

/**
 * Simple patient typeahead over the existing GET /patients?q= endpoint.
 * value: selected patient object ({ patient_id, name, phone }) or null.
 */
export default function PatientSearch({ value, onChange, placeholder = "Search patient by name or phone", testId = "patient-search" }) {
  const [query, setQuery] = useState("");
  const [results, setResults] = useState([]);
  const [open, setOpen] = useState(false);
  const timer = useRef(null);

  useEffect(() => () => timer.current && clearTimeout(timer.current), []);

  const search = (q) => {
    setQuery(q);
    if (timer.current) clearTimeout(timer.current);
    if (q.trim().length < 2) {
      setResults([]);
      setOpen(false);
      return;
    }
    timer.current = setTimeout(async () => {
      try {
        const { data } = await api.get("/patients", { params: { q: q.trim(), limit: 8 } });
        const list = Array.isArray(data) ? data : data?.patients || data?.items || [];
        setResults(list);
        setOpen(true);
      } catch (e) {
        setResults([]);
      }
    }, 300);
  };

  if (value) {
    return (
      <div className="flex items-center justify-between gap-2 h-10 px-3 rounded-md border border-blue-200 bg-blue-50/60" data-testid={`${testId}-selected`}>
        <span className="text-sm font-medium text-slate-900 truncate">
          {value.name}
          {value.phone ? <span className="text-slate-500 font-normal"> · {value.phone}</span> : null}
        </span>
        <button type="button" onClick={() => { onChange(null); setQuery(""); }} className="text-slate-400 hover:text-slate-700" aria-label="Clear patient">
          <X className="w-4 h-4" />
        </button>
      </div>
    );
  }

  return (
    <div className="relative">
      <Input
        value={query}
        onChange={(e) => search(e.target.value)}
        onFocus={() => results.length && setOpen(true)}
        onBlur={() => setTimeout(() => setOpen(false), 150)}
        placeholder={placeholder}
        className="h-10"
        data-testid={`${testId}-input`}
      />
      {open && results.length > 0 && (
        <div className="absolute z-20 mt-1 w-full rounded-lg border border-slate-200 bg-white shadow-lg overflow-hidden" data-testid={`${testId}-results`}>
          {results.map((p) => (
            <button
              key={p.patient_id}
              type="button"
              onMouseDown={(e) => e.preventDefault()}
              onClick={() => { onChange(p); setOpen(false); }}
              className="w-full text-left px-3 py-2 text-sm hover:bg-blue-50 flex items-center justify-between gap-2"
              data-testid={`${testId}-option-${p.patient_id}`}
            >
              <span className="font-medium text-slate-900 truncate">{p.name}</span>
              <span className="text-xs text-slate-500 flex-shrink-0">{p.phone || ""}</span>
            </button>
          ))}
        </div>
      )}
      {open && query.trim().length >= 2 && results.length === 0 && (
        <div className="absolute z-20 mt-1 w-full rounded-lg border border-slate-200 bg-white shadow-lg px-3 py-2 text-sm text-slate-400">
          No patient found
        </div>
      )}
    </div>
  );
}
