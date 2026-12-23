// Aadhaar helpers — optional patient ID. Only the masked form
// ("XXXX XXXX 1234") ever comes back from the API; the full number is
// hashed server-side and never displayed or logged.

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

// Masked display from an API patient doc (aadhar_number is already masked;
// fall back to last4 for older payloads). "" when none on file.
export const maskedAadhaar = (patient) => {
  if (!patient) return "";
  const raw = String(patient.aadhar_number || "");
  if (raw.includes("X")) return raw;
  const last4 = String(patient.aadhar_last4 || raw.replace(/\D/g, "").slice(-4) || "");
  return last4.length === 4 ? `XXXX XXXX ${last4}` : "";
};
