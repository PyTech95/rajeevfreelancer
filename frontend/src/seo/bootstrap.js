// Data the server placed in the HTML of the page that was opened.
//
// window.__RF_BOOTSTRAP__ = { path, settings, data, renderedBy?, live?, liveSettings? }
//   path          the URL this HTML was produced for
//   settings      site settings used for the first render
//   data          page payload (location page, blog post, country places …)
//   renderedBy    "react" when the markup was prerendered by React (hydrate it)
//   live          true when the server read settings/data from the database for
//                 THIS response (or added them to a prerendered page)
//   liveSettings  current settings added to a prerendered page; applied after
//                 hydration so the first render still matches the built markup
//
// Rule for pages: when live data for the opened URL is present, do not request
// the same data from the API again. One HTML request is the whole page.
function payload() { return globalThis.__RF_BOOTSTRAP__; }

function matchesLocation(b) {
  if (typeof window === "undefined") return true;
  return !b.path || b.path === (window.location.pathname.replace(/\/+$/, "") || "/");
}

export function bootstrapData(key) {
  const b = payload();
  if (!b || !matchesLocation(b)) return undefined;
  return b.data?.[key];
}

// True when the HTML of the opened URL came with current data from the server.
export function bootstrapIsLive() {
  const b = payload();
  return Boolean(b && b.live === true && matchesLocation(b));
}

// True while React is hydrating prerendered markup: the first render must then
// match the built HTML, so data that arrived later is applied after mounting.
export function bootstrapIsHydrating() {
  const b = payload();
  return Boolean(b && b.renderedBy === "react" && matchesLocation(b));
}

// Page data that is current as of this page load (never the build-time copy).
export function liveBootstrapData(key) {
  const b = payload();
  if (!b || b.live !== true || !matchesLocation(b)) return undefined;
  return b.data?.[key];
}

// Settings for the first render. A hydrated page must start from the settings
// it was built with; a page mounted fresh can start from the current ones.
export function bootstrapSettings() {
  const b = payload();
  if (!b) return undefined;
  return b.renderedBy === "react" ? b.settings : (b.liveSettings || b.settings);
}

// Current settings delivered with the HTML, or undefined when the browser has to ask the API.
export function liveBootstrapSettings() {
  const b = payload();
  if (!b || b.live !== true) return undefined;
  return b.liveSettings || b.settings;
}
