// Aadhaar helpers — optional patient ID. Authorized staff (admin, doctor,
// receptionist, nurse) see the full number in the patient record and
// entry/edit forms; lists/search return it masked. It is encrypted at
// rest server-side and never logged.

export const aadhaarDigits = (s) => String(s || "").replace(/\D/g, "").slice(0, 12);

// "123456789012" -> "1234 5678 9012" while typing.
export const formatAadhaarInput = (s) =>
  aadhaarDigits(s).replace(/(\d{4})(?=\d)/g, "$1 ");

// "" = not provided (valid, optional). Returns error text or "".
export const aadhaarError = (s) => {
  const d = aadhaarDigits(s);
  if (!d) return "";
  return d.length === 12 ? "" : "Aadhaar must be 12 digits";
};

// Display value from an API patient doc: full formatted number when the
// API revealed it (authorized staff), otherwise the masked form.
export const displayAadhaar = (patient) => {
  if (!patient) return "";
  const raw = String(patient.aadhar_number || "");
  const digits = raw.replace(/\D/g, "");
  if (!raw.includes("X") && digits.length === 12) return formatAadhaarInput(digits);
  if (raw.includes("X")) return raw;
  const last4 = String(patient.aadhar_last4 || digits.slice(-4) || "");
  return last4.length === 4 ? `XXXX XXXX ${last4}` : "";
};
