import React, { useEffect, useRef, useState } from "react";
import { api } from "../../lib/api";
import { Input } from "../ui/input";
import { Loader2, PackageCheck, PackageX } from "lucide-react";

/**
 * Medicine name field with clinic-catalogue autocomplete.
 * Picking a suggestion links the prescription line to the pharmacy catalogue
 * (medicine_id) so reception can dispense it; free text stays allowed.
 */
export default function MedicineAutocomplete({ value, onPick, onChange, index, disabled }) {
  const [open, setOpen] = useState(false);
  const [options, setOptions] = useState([]);
  const [loading, setLoading] = useState(false);
  const boxRef = useRef(null);

  useEffect(() => {
    const onClickAway = (e) => {
      if (boxRef.current && !boxRef.current.contains(e.target)) setOpen(false);
    };
    document.addEventListener("mousedown", onClickAway);
    return () => document.removeEventListener("mousedown", onClickAway);
  }, []);

  useEffect(() => {
    if (!open || (value || "").trim().length < 2) { setOptions([]); return undefined; }
    let cancelled = false;
    const t = setTimeout(async () => {
      setLoading(true);
      try {
        const { data } = await api.get("/pharmacy/medicines", { params: { q: value.trim(), limit: 8 } });
        if (!cancelled) setOptions(data.items || []);
      } catch (e) {
        if (!cancelled) setOptions([]);
      } finally {
        if (!cancelled) setLoading(false);
      }
    }, 220);
    return () => { cancelled = true; clearTimeout(t); };
  }, [value, open]);

  return (
    <div className="relative" ref={boxRef}>
      <Input
        value={value}
        disabled={disabled}
        onChange={(e) => { onChange(e.target.value); setOpen(true); }}
        onFocus={() => setOpen(true)}
        placeholder="e.g. Paracetamol"
        className="h-9"
        data-testid={`rx-name-${index}`}
        autoComplete="off"
      />
      {loading && <Loader2 className="w-3.5 h-3.5 absolute right-2 top-1/2 -translate-y-1/2 animate-spin text-slate-300" />}
      {open && options.length > 0 && (
        <div
          className="absolute z-50 mt-1 w-[min(22rem,80vw)] bg-white border border-slate-200 rounded-lg shadow-lg overflow-hidden"
          data-testid={`rx-medicine-options-${index}`}
        >
          {options.map((m) => (
            <button
              key={m.medicine_id}
              type="button"
              onMouseDown={(e) => e.preventDefault()}
              onClick={() => { onPick(m); setOpen(false); }}
              className="w-full flex items-center justify-between gap-3 px-3 py-2 hover:bg-blue-50 transition-colors text-left"
              data-testid={`rx-medicine-option-${m.medicine_id}`}
            >
              <span className="min-w-0">
                <span className="block text-sm font-medium text-slate-900 truncate">
                  {m.name} {m.strength ? <span className="text-slate-400">· {m.strength}</span> : null}
                </span>
                <span className="block text-xs text-slate-400 capitalize">
                  {m.form}{m.current_mrp ? ` · ₹${m.current_mrp}/${m.unit || "unit"}` : ""}
                </span>
              </span>
              <span className={`text-xs font-semibold flex items-center gap-1 flex-shrink-0 ${m.stock > 0 ? "text-emerald-600" : "text-rose-500"}`}>
                {m.stock > 0 ? <PackageCheck className="w-3.5 h-3.5" /> : <PackageX className="w-3.5 h-3.5" />}
                {m.stock > 0 ? `${m.stock} in stock` : "out of stock"}
              </span>
            </button>
          ))}
        </div>
      )}
    </div>
  );
}
