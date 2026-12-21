import React, { useEffect, useRef, useState } from "react";
import { api, formatApiErrorDetail } from "../lib/api";
import { Input } from "./ui/input";
import { Button } from "./ui/button";
import { Building2, Check, ChevronDown, Loader2, Plus } from "lucide-react";
import { toast } from "sonner";

// Clinic branch switcher (Pro all-branches).
//   GET  /api/branches  -> list (array or { items | branches })
//   POST /api/branches  -> { name, city, phone } (Pro-gated;
//                                      402/403 detail is shown inline)
// Selected branch id is kept in localStorage and read by appointment /
// walk-in creation via getSelectedBranchId(). If the endpoint is not
// deployed yet (404 / error) this renders nothing — no broken UI.

export const BRANCH_STORAGE_KEY = "hedesk.branch_id";

export function getSelectedBranchId() {
  try {
    return localStorage.getItem(BRANCH_STORAGE_KEY) || null;
  } catch (e) {
    return null;
  }
}

function setSelectedBranchId(id) {
  try {
    if (id) localStorage.setItem(BRANCH_STORAGE_KEY, id);
    else localStorage.removeItem(BRANCH_STORAGE_KEY);
  } catch (e) { /* private mode etc. — switching still works in-memory */ }
  window.dispatchEvent(new CustomEvent("hedesk:branch-changed", { detail: { branch_id: id } }));
}

function normalizeBranch(b) {
  if (!b) return null;
  return { ...b, branch_id: b.branch_id || b.id || b._id || "" };
}

function extractBranches(data) {
  const list = Array.isArray(data) ? data : data?.items || data?.branches || [];
  return list.map(normalizeBranch).filter((b) => b.branch_id);
}

export default function BranchSwitcher({ canAdd = false }) {
  const [branches, setBranches] = useState(null); // null = not loaded / unavailable
  const [selectedId, setSelectedId] = useState(getSelectedBranchId());
  const [open, setOpen] = useState(false);
  const [adding, setAdding] = useState(false);
  const [form, setForm] = useState({ name: "", city: "", phone: "" });
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const rootRef = useRef(null);

  useEffect(() => {
    let alive = true;
    api
      .get("/branches")
      .then(({ data }) => {
        if (!alive) return;
        const list = extractBranches(data);
        setBranches(list);
        // Keep the stored choice if it still exists, else default to the
        // main/first branch so creations always carry a valid branch_id.
        const stored = getSelectedBranchId();
        const valid = list.find((b) => b.branch_id === stored);
        const fallback = list.find((b) => b.is_default || b.is_main) || list[0];
        const chosen = valid || fallback;
        if (chosen) {
          setSelectedId(chosen.branch_id);
          if (chosen.branch_id !== stored) setSelectedBranchId(chosen.branch_id);
        }
      })
      .catch(() => { if (alive) setBranches([]); });
    return () => { alive = false; };
  }, []);

  useEffect(() => {
    const onDocClick = (e) => {
      if (rootRef.current && !rootRef.current.contains(e.target)) setOpen(false);
    };
    document.addEventListener("mousedown", onDocClick);
    return () => document.removeEventListener("mousedown", onDocClick);
  }, []);

  if (!branches || branches.length === 0) return null;

  const selected = branches.find((b) => b.branch_id === selectedId) || branches[0];
  const multi = branches.length > 1;

  const choose = (branch) => {
    setSelectedId(branch.branch_id);
    setSelectedBranchId(branch.branch_id);
    setOpen(false);
    toast.success(`Branch: ${branch.name}`);
  };

  const submitAdd = async () => {
    setError("");
    if (!form.name.trim()) { setError("Enter the branch name"); return; }
    setSaving(true);
    try {
      const { data } = await api.post("/branches", {
        name: form.name.trim(),
        city: form.city.trim(),
        phone: form.phone.trim(),
      });
      const branch = normalizeBranch(data?.branch || data);
      if (branch?.branch_id) {
        setBranches((prev) => [...prev, branch]);
        choose(branch);
      } else {
        // Created but no id in response — refetch the list.
        const { data: fresh } = await api.get("/branches");
        setBranches(extractBranches(fresh));
        setOpen(false);
      }
      setForm({ name: "", city: "", phone: "" });
      setAdding(false);
      toast.success("Branch added");
    } catch (e) {
      // Pro gate (402/403) and validation errors land here as a readable
      // message instead of a crash or a generic toast.
      setError(
        formatApiErrorDetail(e.response?.data?.detail) ||
          "Could not add branch. Branches are included in the Pro plan."
      );
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="relative px-3 pb-2" ref={rootRef}>
      {multi ? (
        <button
          type="button"
          onClick={() => setOpen((v) => !v)}
          aria-expanded={open}
          className="w-full flex items-center gap-2.5 px-3 py-2 rounded-[10px] text-[13.5px] font-medium text-slate-700 bg-slate-50 hover:bg-slate-100 border border-slate-200/80 transition-colors"
          data-testid="branch-switcher"
          title="Switch branch"
        >
          <Building2 className="w-4 h-4 text-blue-600 shrink-0" />
          <span className="flex-1 text-left truncate">{selected?.name}</span>
          <ChevronDown className={`w-4 h-4 text-slate-400 shrink-0 transition-transform ${open ? "rotate-180" : ""}`} />
        </button>
      ) : canAdd ? (
        <button
          type="button"
          onClick={() => { setOpen((v) => !v); setAdding(true); }}
          aria-expanded={open}
          className="w-full flex items-center gap-2.5 px-3 py-2 rounded-[10px] text-[13.5px] font-medium text-slate-500 hover:bg-slate-100/80 hover:text-blue-700 transition-colors"
          data-testid="branch-add-open"
          title="Add another branch (Pro plan)"
        >
          <Plus className="w-4 h-4 shrink-0" />
          <span className="flex-1 text-left">Add branch</span>
        </button>
      ) : null}

      {open && (multi || canAdd) && (
        <div
          className="absolute left-3 right-3 z-50 mt-1 rounded-lg border border-slate-200 bg-white shadow-lg overflow-hidden"
          data-testid="branch-menu"
        >
          <div className="px-3 py-2 text-xs font-semibold uppercase tracking-wider text-slate-400 border-b border-slate-100">
            Branches
          </div>
          {branches.map((b) => (
            <button
              key={b.branch_id}
              type="button"
              onClick={() => choose(b)}
              className="w-full flex items-center gap-2 px-3 py-2.5 text-left text-sm hover:bg-blue-50"
              data-testid={`branch-option-${b.branch_id}`}
            >
              <span className="flex-1 min-w-0">
                <span className="block font-medium text-slate-900 truncate">{b.name}</span>
                {b.city ? <span className="block text-xs text-slate-500 truncate">{b.city}</span> : null}
              </span>
              {b.branch_id === selected?.branch_id && <Check className="w-4 h-4 text-blue-600 shrink-0" />}
            </button>
          ))}

          {canAdd && !adding && (
            <button
              type="button"
              onClick={() => { setAdding(true); setError(""); }}
              className="w-full flex items-center gap-2 px-3 py-2.5 text-left text-sm font-medium text-blue-700 border-t border-slate-100 hover:bg-blue-50"
              data-testid="branch-add"
            >
              <Plus className="w-4 h-4" /> Add branch
            </button>
          )}

          {canAdd && adding && (
            <div className="border-t border-slate-100 p-3 space-y-2 bg-slate-50" data-testid="branch-add-form">
              <Input
                value={form.name}
                onChange={(e) => setForm({ ...form, name: e.target.value })}
                placeholder="Branch name"
                autoFocus
                data-testid="branch-name-input"
                className="h-9 bg-white"
              />
              <Input
                value={form.city}
                onChange={(e) => setForm({ ...form, city: e.target.value })}
                placeholder="City"
                data-testid="branch-city-input"
                className="h-9 bg-white"
              />
              <Input
                value={form.phone}
                onChange={(e) => setForm({ ...form, phone: e.target.value })}
                placeholder="Phone"
                inputMode="tel"
                data-testid="branch-phone-input"
                className="h-9 bg-white"
              />
              {error && (
                <div className="text-sm text-amber-800 bg-amber-50 border border-amber-200 rounded-lg px-3 py-2" data-testid="branch-add-error">
                  {error}
                </div>
              )}
              <div className="flex gap-2">
                <Button
                  type="button"
                  size="sm"
                  onClick={submitAdd}
                  disabled={saving}
                  className="bg-blue-600 hover:bg-blue-700"
                  data-testid="branch-add-submit"
                >
                  {saving ? <Loader2 className="w-4 h-4 animate-spin" /> : "Add branch"}
                </Button>
                <Button type="button" size="sm" variant="outline" onClick={() => setAdding(false)} disabled={saving}>
                  Cancel
                </Button>
              </div>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
