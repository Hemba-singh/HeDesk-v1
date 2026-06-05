import React, { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { api, formatApiErrorDetail } from "../lib/api";
import { Card, CardContent } from "../components/ui/card";
import { Button } from "../components/ui/button";
import { Input } from "../components/ui/input";
import { Label } from "../components/ui/label";
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
  DialogFooter,
} from "../components/ui/dialog";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "../components/ui/select";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "../components/ui/table";
import { Plus, Search, Loader2, ArrowRight } from "lucide-react";
import { toast } from "sonner";

const BLOOD_GROUPS = ["A+", "A-", "B+", "B-", "AB+", "AB-", "O+", "O-", "Unknown"];export default function Patients() {
  const [patients, setPatients] = useState([]);
  const [loading, setLoading] = useState(true);
  const [q, setQ] = useState("");
  const [open, setOpen] = useState(false);

  const load = async () => {
    setLoading(true);
    try {
      const { data } = await api.get("/patients", { params: q ? { q, limit: 200 } : { limit: 200 } });
      setPatients(data.items || data);
    } catch (e) {
      toast.error("Failed to load patients");
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    const t = setTimeout(load, 300);
    return () => clearTimeout(t);
    // eslint-disable-next-line
  }, [q]);

  return (
    <div className="p-6 lg:p-10 max-w-7xl mx-auto fade-in" data-testid="patients-page">
      <div className="flex items-start justify-between mb-8 flex-wrap gap-4">
        <div>
          <div className="text-xs uppercase tracking-[0.2em] font-semibold text-blue-600 mb-2">
            Records
          </div>
          <h1 className="text-3xl lg:text-4xl font-bold text-slate-900" style={{ fontFamily: "Manrope" }}>
            Patients
          </h1>
          <p className="text-slate-600 mt-1">Manage patient records and visit history.</p>
        </div>
        <Button onClick={() => setOpen(true)} className="bg-blue-600 hover:bg-blue-700" data-testid="add-patient-btn">
          <Plus className="w-4 h-4 mr-2" /> Add patient
        </Button>
      </div>

      <Card className="border-slate-200 mb-6">
        <CardContent className="p-4">
          <div className="relative">
            <Search className="w-4 h-4 absolute left-3 top-1/2 -translate-y-1/2 text-slate-400" />
            <Input
              value={q}
              onChange={(e) => setQ(e.target.value)}
              placeholder="Search by name or phone..."
              className="pl-9 h-11"
              data-testid="patient-search-input"
            />
          </div>
        </CardContent>
      </Card>

      <Card className="border-slate-200">
        <CardContent className="p-0">
          {loading ? (
            <div className="flex justify-center py-16">
              <Loader2 className="w-8 h-8 animate-spin text-blue-600" />
            </div>
          ) : patients.length === 0 ? (
            <div className="p-16 text-center" data-testid="patients-empty-state">
              <div className="w-16 h-16 rounded-full bg-blue-50 flex items-center justify-center mx-auto mb-4">
                <Users className="w-7 h-7 text-blue-600" />
              </div>
              <h3 className="text-lg font-semibold text-slate-900 mb-1" style={{ fontFamily: "Manrope" }}>
                {q ? "No matching patients" : "No patients yet"}
              </h3>
              <p className="text-sm text-slate-500 mb-5 max-w-sm mx-auto">
                {q ? "Try a different name or phone number." : "Add your first patient to get started."}
              </p>
              {!q && (
                <Button onClick={() => setOpen(true)} className="bg-blue-600 hover:bg-blue-700">
                  <Plus className="w-4 h-4 mr-2" /> Add first patient
                </Button>
              )}
            </div>
          ) : (
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>Name</TableHead>
                  <TableHead>Age / Gender</TableHead>
                  <TableHead>Phone</TableHead>
                  <TableHead>Blood group</TableHead>
                  <TableHead className="text-right">Action</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {patients.map((p) => (
                  <TableRow key={p.patient_id} data-testid={`patient-row-${p.patient_id}`}>
                    <TableCell className="font-medium">
                      <div className="flex items-center gap-3">
                        <div className="w-9 h-9 rounded-full bg-gradient-to-br from-blue-500 to-sky-400 text-white flex items-center justify-center text-sm font-semibold">
                          {p.name.charAt(0)}
                        </div>
                        <div>
                          <div className="font-semibold text-slate-900">{p.name}</div>
                          <div className="text-xs text-slate-500 truncate max-w-[200px]">{p.address}</div>
                        </div>
                      </div>
                    </TableCell>
                    <TableCell>
                      <span className="text-sm">{p.age}y · <span className="capitalize">{p.gender}</span></span>
                    </TableCell>
                    <TableCell><span className="text-sm">{p.phone}</span></TableCell>
                    <TableCell>
                      <span className="text-sm font-medium">{p.blood_group || "—"}</span>
                    </TableCell>
                    <TableCell className="text-right">
                      <Link to={`/patients/${p.patient_id}`}>
                        <Button variant="ghost" size="sm" className="text-blue-600" data-testid={`view-patient-${p.patient_id}`}>
                          View <ArrowRight className="w-3.5 h-3.5 ml-1" />
                        </Button>
                      </Link>
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          )}
        </CardContent>
      </Card>

      <PatientDialog open={open} onOpenChange={setOpen} onSaved={load} />
    </div>
  );
}

export function PatientDialog({ open, onOpenChange, onSaved, initial }) {
  const isEdit = !!initial;
  const [form, setForm] = useState({
    name: "",
    age: "",
    gender: "male",
    phone: "+91 ",
    address: "",
    blood_group: "",
    aadhar_number: "",
  });
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    if (open) {
      if (initial) {
        setForm({
          name: initial.name || "",
          age: String(initial.age || ""),
          gender: initial.gender || "male",
          phone: initial.phone || "+91 ",
          address: initial.address || "",
          blood_group: initial.blood_group || "",
          aadhar_number: initial.aadhar_number || "",
        });
      } else {
        setForm({ name: "", age: "", gender: "male", phone: "+91 ", address: "", blood_group: "", aadhar_number: "" });
      }
      setError("");
    }
  }, [open, initial]);

  const handleSubmit = async (e) => {
    e.preventDefault();
    setSubmitting(true);
    setError("");
    try {
      // Validate aadhar (12 digits, optional)
      const aad = (form.aadhar_number || "").replace(/\s/g, "");
      if (aad && !/^\d{12}$/.test(aad)) {
        setError("Aadhar must be 12 digits.");
        setSubmitting(false);
        return;
      }
      const payload = { ...form, aadhar_number: aad, age: parseInt(form.age) };
      if (isEdit) {
        await api.put(`/patients/${initial.patient_id}`, payload);
        toast.success("Patient updated");
      } else {
        await api.post("/patients", payload);
        toast.success("Patient added");
      }
      onOpenChange(false);
      onSaved && onSaved();
    } catch (e) {
      setError(formatApiErrorDetail(e.response?.data?.detail) || "Failed");
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent data-testid="patient-dialog" className="sm:max-w-lg">
        <DialogHeader>
          <DialogTitle style={{ fontFamily: "Manrope" }}>{isEdit ? "Edit patient" : "Add patient"}</DialogTitle>
        </DialogHeader>
        <form onSubmit={handleSubmit} className="space-y-3">
          <div>
            <Label>Full name</Label>
            <Input value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} required data-testid="patient-name-input" className="mt-1.5" />
          </div>
          <div className="grid grid-cols-2 gap-3">
            <div>
              <Label>Age</Label>
              <Input type="number" value={form.age} onChange={(e) => setForm({ ...form, age: e.target.value })} required min="0" max="150" data-testid="patient-age-input" className="mt-1.5" />
            </div>
            <div>
              <Label>Gender</Label>
              <Select value={form.gender} onValueChange={(v) => setForm({ ...form, gender: v })}>
                <SelectTrigger data-testid="patient-gender-select" className="mt-1.5">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  <SelectItem value="male">Male</SelectItem>
                  <SelectItem value="female">Female</SelectItem>
                  <SelectItem value="other">Other</SelectItem>
                </SelectContent>
              </Select>
            </div>
          </div>
          <div>
            <Label>Phone (Indian format)</Label>
            <Input value={form.phone} onChange={(e) => setForm({ ...form, phone: e.target.value })} required placeholder="+91 98765 43210" data-testid="patient-phone-input" className="mt-1.5" />
          </div>
          <div>
            <Label>Blood group</Label>
            <Select value={form.blood_group} onValueChange={(v) => setForm({ ...form, blood_group: v })}>
              <SelectTrigger data-testid="patient-blood-select" className="mt-1.5">
                <SelectValue placeholder="Select" />
              </SelectTrigger>
              <SelectContent>
                {BLOOD_GROUPS.map((b) => (
                  <SelectItem key={b} value={b}>{b}</SelectItem>
                ))}
              </SelectContent>
            </Select>
          </div>
          <div>
            <Label>Address</Label>
            <Input value={form.address} onChange={(e) => setForm({ ...form, address: e.target.value })} placeholder="Locality, City" data-testid="patient-address-input" className="mt-1.5" />
          </div>
          <div>
            <Label>Aadhar number</Label>
            <Input
              value={form.aadhar_number}
              onChange={(e) => setForm({ ...form, aadhar_number: e.target.value.replace(/[^\d\s]/g, "").slice(0, 14) })}
              placeholder="1234 5678 9012"
              maxLength={14}
              data-testid="patient-aadhar-input"
              className="mt-1.5"
            />
            <p className="text-xs text-slate-400 mt-1">12-digit Aadhar number. Stored encrypted-in-transit.</p>
          </div>
          {error && (
            <div className="p-3 rounded-lg bg-red-50 border border-red-200 text-red-700 text-sm">{error}</div>
          )}
          <DialogFooter>
            <Button type="button" variant="outline" onClick={() => onOpenChange(false)}>Cancel</Button>
            <Button type="submit" disabled={submitting} className="bg-blue-600 hover:bg-blue-700" data-testid="patient-submit-btn">
              {submitting ? <Loader2 className="w-4 h-4 animate-spin" /> : (isEdit ? "Save" : "Add patient")}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
