// THE primary-URL rule for service hubs and service/place pages, in the browser.
// It is the same rule as backend/live_service_catalog.py canonical_service_path():
// every link (CanonicalLink), canonical tag and schema URL goes through it, and
// the server redirects the other spelling of each page to the URL returned here.
//
//   1. Exact Search Console evidence wins, whichever spelling it was recorded for.
//   2. Legacy NCR locality slugs keep the source spelling (/freelance-…), the
//      only one Google has seen for them.
//   3. Everything else uses the live spelling (/freelancer-…).
//
// scripts/test-primary-urls.mjs proves both implementations agree.
import LIVE_SERVICES from "./live-services.json";
import PATH_MAP from "./canonical-path-map.json";

const liveBySource = new Map(LIVE_SERVICES.filter(service => service.primarySlug).map(service => [service.primarySlug, service.slug]));
const sourceByLive = new Map([...liveBySource].map(([source, live]) => [live, source]));
const exactPreferences = PATH_MAP.preferences || {};
const eligibleDefaultLocationSlugs = new Set(PATH_MAP.eligibleDefaultLocationSlugs || []);
// Old locality URLs: the blocked live-spelling counterparts whose place is outside the base catalog.
const legacyLocalitySlugs = new Set(
  (PATH_MAP.blockedFallbackTargets || [])
    .map(target => target.replace(/^\/+|\/+$/g, "").split("/"))
    .filter(parts => parts.length === 2 && sourceByLive.has(parts[0]) && !eligibleDefaultLocationSlugs.has(parts[1]))
    .map(parts => parts[1]),
);

function pathKey(path) {
  let text = String(path == null ? "/" : path).split(/[?#]/)[0];
  try { text = decodeURI(text); } catch { /* keep the literal path */ }
  const trimmed = text.replace(/^\/+|\/+$/g, "");
  return trimmed ? `/${trimmed}` : "/";
}

function exactPreference(key) {
  const value = exactPreferences[key];
  return typeof value === "string" && value.startsWith("/") && !value.startsWith("//") ? value : undefined;
}

// The same hub or service/place page under the other spelling, or null.
export function twinServicePath(path = "/") {
  const parts = pathKey(path).slice(1).split("/");
  const other = liveBySource.get(parts[0]) || sourceByLive.get(parts[0]);
  if (!other || parts.length > 2) return null;
  return `/${other}${parts.length === 2 ? `/${parts[1]}` : ""}`;
}

export function canonicalServicePath(path = "/") {
  const key = pathKey(path);
  const selected = exactPreference(key);
  if (selected) return selected;
  const twin = twinServicePath(key);
  if (!twin) {
    // Not a service hub or service/place page: the path is returned as given.
    const clean = String(path == null ? "/" : path).split(/[?#]/)[0] || "/";
    return clean.startsWith("/") ? clean : `/${clean}`;
  }
  const evidenced = exactPreference(twin);
  if (evidenced) return evidenced;
  const parts = key.slice(1).split("/");
  const [live, source] = sourceByLive.has(parts[0]) ? [key, twin] : [twin, key];
  if (parts.length === 2 && legacyLocalitySlugs.has(parts[1])) return source;
  return live;
}

// Primary URL of the page for one service (either spelling) and one place.
export const primaryLocationPath = (serviceSlug, locSlug) => canonicalServicePath(`/${serviceSlug}/${locSlug}`);
export const isPrimaryPath = (path) => canonicalServicePath(path) === pathKey(path);
