import React, { useEffect, useMemo, useRef, useState } from "react";

export const CUSTOM_LIMITS = { custom_html: 100000, custom_css: 50000, custom_js: 50000 };

const escapeHtml = (value) => String(value || "")
  .replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")
  .replace(/"/g, "&quot;").replace(/'/g, "&#39;");

// Code is placed inside <style>/<script>; neutralise only the closing tag
// that would break out of that element. Everything else runs as written,
// inside the sandboxed (opaque-origin) iframe below.
const safeCss = (css) => String(css || "").replace(/<\/style/gi, "<\\/style");
const safeJs = (js) => String(js || "").replace(/<\/script/gi, "<\\/script");

export function fillPlaceholders(html, clinic = {}, bookingUrl = "") {
  const digits = String(clinic.microsite?.whatsapp || clinic.phone || "").replace(/[^0-9]/g, "");
  const values = {
    CLINIC_NAME: clinic.name || "",
    PHONE: clinic.phone || "",
    ADDRESS: clinic.address || "",
    EMAIL: clinic.microsite?.email || "",
    BOOKING_URL: bookingUrl || "",
    WHATSAPP_URL: digits ? `https://wa.me/${digits}` : "",
  };
  return String(html || "").replace(/\{\{\s*([A-Z_]+)\s*\}\}/g, (whole, key) =>
    Object.prototype.hasOwnProperty.call(values, key) ? escapeHtml(values[key]) : whole);
}

export function buildCustomMicrositeDocument(microsite = {}, clinic = {}, bookingUrl = "") {
  const html = fillPlaceholders(microsite.custom_html, clinic, bookingUrl);
  const css = safeCss(microsite.custom_css);
  const js = safeJs(microsite.custom_js);
  // CSP: inline + https assets only; no same-origin access is possible
  // anyway because the iframe sandbox omits allow-same-origin.
  const csp = [
    "default-src 'none'",
    "script-src 'unsafe-inline' https:",
    "style-src 'unsafe-inline' https:",
    "img-src https: data: blob:",
    "font-src https: data:",
    "media-src https: data: blob:",
    "connect-src https:",
    "frame-src https:",
    "form-action https:",
    "base-uri 'none'",
  ].join("; ");
  const resize = `<script>(function(){function send(){try{parent.postMessage({type:"hedesk-microsite-height",height:document.documentElement.scrollHeight},"*")}catch(e){}}window.addEventListener("load",send);if(window.ResizeObserver){new ResizeObserver(send).observe(document.documentElement)}setTimeout(send,300);setTimeout(send,1200);})();<\/script>`;
  return `<!doctype html><html lang="en"><head><meta charset="utf-8">`
    + `<meta name="viewport" content="width=device-width,initial-scale=1">`
    + `<meta http-equiv="Content-Security-Policy" content="${csp}">`
    + `<style>html,body{margin:0;padding:0}*{box-sizing:border-box}${css}</style></head>`
    + `<body>${html}${js ? `<script>${js}<\/script>` : ""}${resize}</body></html>`;
}

/**
 * Renders clinic-supplied HTML/CSS/JS in a sandboxed iframe:
 * allow-scripts ONLY (no allow-same-origin / top-navigation / forms /
 * popups), so custom code gets an opaque origin and cannot read HeDesk
 * cookies, localStorage, tokens, or the parent page.
 */
export default function CustomMicrositeFrame({ microsite, clinic, bookingUrl, title, minHeight = 560 }) {
  const frameRef = useRef(null);
  const [height, setHeight] = useState(minHeight);
  const srcDoc = useMemo(
    () => buildCustomMicrositeDocument(microsite || {}, clinic || {}, bookingUrl || ""),
    [microsite, clinic, bookingUrl],
  );

  useEffect(() => {
    const onMessage = (event) => {
      if (!frameRef.current || event.source !== frameRef.current.contentWindow) return;
      if (event.data?.type !== "hedesk-microsite-height") return;
      const next = Number(event.data.height);
      if (Number.isFinite(next)) setHeight(Math.max(320, Math.min(12000, Math.ceil(next))));
    };
    window.addEventListener("message", onMessage);
    return () => window.removeEventListener("message", onMessage);
  }, []);

  return (
    <iframe
      ref={frameRef}
      title={title || `${clinic?.name || "Clinic"} website`}
      srcDoc={srcDoc}
      sandbox="allow-scripts"
      referrerPolicy="no-referrer"
      loading="lazy"
      data-testid="custom-microsite-frame"
      style={{ width: "100%", height, minHeight, border: 0, display: "block", background: "#fff" }}
    />
  );
}
