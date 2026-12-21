import axios from "axios";

const BACKEND_URL = process.env.REACT_APP_BACKEND_URL || "";
export const API = `${BACKEND_URL}/api`;

export const api = axios.create({
  baseURL: API,
  withCredentials: true,
  // Never spin forever on a hung/slow backend: fail so pages can
  // show an error + retry instead of an endless loader.
  timeout: 20000,
});

// 402 = Payment Required: read-only grace (trial ended) or locked plan feature.
// Surface the backend's upgrade message instead of a generic error toast.
let onPaymentRequired = null;
api.interceptors.response.use(
  (res) => res,
  (err) => {
    if (err.response?.status === 402 && onPaymentRequired) {
      onPaymentRequired(err.response.data?.detail);
    }
    return Promise.reject(err);
  }
);

export function setPaymentRequiredHandler(fn) {
  onPaymentRequired = typeof fn === "function" ? fn : null;
}

let padminToken = null;

export const padminApi = axios.create({
  baseURL: API,
  withCredentials: true,
  timeout: 20000,
});

padminApi.interceptors.request.use((config) => {
  if (padminToken) {
    config.headers["X-Padmin-Token"] = padminToken;
  }
  return config;
});

export function setPadminToken(token) {
  padminToken = token || null;
}

export function formatApiErrorDetail(detail) {
  if (detail == null) return "Something went wrong. Please try again.";
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail))
    return detail
      .map((e) => (e && typeof e.msg === "string" ? e.msg : JSON.stringify(e)))
      .filter(Boolean)
      .join(" ");
  if (detail && typeof detail.msg === "string") return detail.msg;
  if (detail && typeof detail.message === "string") return detail.message;
  return String(detail);
}

export function formatINR(n) {
  if (n == null) return "₹0";
  return "₹" + Number(n).toLocaleString("en-IN");
}
