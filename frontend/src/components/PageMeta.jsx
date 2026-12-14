import { useEffect } from "react";
import { useLocation } from "react-router-dom";

/**
 * Sets page <title> and <meta name="description"> per route.
 * Lightweight alternative to react-helmet-async — sufficient for crawlers that
 * execute JS (Google, Bing, Semrush JS-render). Restores defaults on unmount.
 *
 * Usage at top of any page component:
 *   <PageMeta title="Login · HeDesk" description="Log in to manage..." />
 */
const SITE = "HeDesk";
const DEFAULT_TITLE = "HeDesk — Patient Manager for Indian Clinics";
const DEFAULT_DESC = "HeDesk — Patient appointment & record manager for Indian clinics";

function setMetaProperty(property, content) {
  let el = document.querySelector(`meta[property="${property}"]`);
  if (!el) {
    el = document.createElement("meta");
    el.setAttribute("property", property);
    document.head.appendChild(el);
  }
  el.setAttribute("content", content);
}

function setMeta(name, content) {
  let el = document.querySelector(`meta[name="${name}"]`);
  if (!el) {
    el = document.createElement("meta");
    el.setAttribute("name", name);
    document.head.appendChild(el);
  }
  el.setAttribute("content", content);
}

function setCanonical(href) {
  let el = document.querySelector('link[rel="canonical"]');
  if (!el) {
    el = document.createElement("link");
    el.setAttribute("rel", "canonical");
    document.head.appendChild(el);
  }
  el.setAttribute("href", href);
}

export default function PageMeta({
  title,
  description,
  canonical,
  image = "https://hedesk.help/logo512.png",
  type = "website",
  noindex = false,
  jsonLd,
}) {
  const location = useLocation();
  useEffect(() => {
    const prevTitle = document.title;
    const prevDesc = (document.querySelector('meta[name="description"]') || {}).content;
    const prevCanonical = document.querySelector('link[rel="canonical"]')?.href;
    const prevRobots = document.querySelector('meta[name="robots"]')?.content;
    document.title = title || DEFAULT_TITLE;
    setMeta("description", description || DEFAULT_DESC);
    setMeta("robots", noindex ? "noindex, nofollow" : "index, follow, max-image-preview:large");
    setMetaProperty("og:title", title || DEFAULT_TITLE);
    setMetaProperty("og:description", description || DEFAULT_DESC);
    setMetaProperty("og:type", type);
    setMetaProperty("og:image", image);
    setMetaProperty("og:url", canonical || `https://hedesk.help${location.pathname}`);
    setMetaProperty("og:site_name", SITE);
    setMeta("twitter:card", "summary_large_image");
    setMeta("twitter:title", title || DEFAULT_TITLE);
    setMeta("twitter:description", description || DEFAULT_DESC);
    setMeta("twitter:image", image);
    if (canonical) {
      setCanonical(canonical);
    } else if (typeof window !== "undefined") {
      setCanonical(`https://hedesk.help${location.pathname}`);
    }
    let jsonLdEl = null;
    if (jsonLd) {
      jsonLdEl = document.createElement("script");
      jsonLdEl.type = "application/ld+json";
      jsonLdEl.text = JSON.stringify(jsonLd);
      document.head.appendChild(jsonLdEl);
    }
    return () => {
      document.title = prevTitle || DEFAULT_TITLE;
      if (prevDesc) setMeta("description", prevDesc);
      if (prevCanonical) setCanonical(prevCanonical);
      if (prevRobots) setMeta("robots", prevRobots);
      jsonLdEl?.remove();
    };
  }, [title, description, canonical, location.pathname, image, type, noindex, jsonLd]);
  return null;
}
