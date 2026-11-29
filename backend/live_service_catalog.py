"""Service catalog and THE primary-URL rule for service hubs and service/place pages.

Every service except WhatsApp and SMS marketing exists under two spellings: the
uploaded source spelling (/freelance-<service>) and the live spelling
(/freelancer-<service>). Until November 2026 both spellings answered with a full
page: one was indexable, its twin was a canonicalised copy or a noindex page, and
internal links pointed at a mix of both. Search Console listed the result as
"Excluded by noindex", "Alternate page with proper canonical" and "Duplicate
without user-selected canonical".

`canonical_service_path()` is the single helper that answers "which URL is the
page?" for a (service, place) pair. Every link generator, the canonical tag, the
sitemaps and the redirect of the twin URL go through it, and the browser bundle
carries the same rule in frontend/src/seo/canonicalPath.js.
"""
import json
from pathlib import Path

try:
    _CANONICAL_POLICY = json.loads(Path(__file__).with_name("canonical-path-map.json").read_text(encoding="utf-8"))
    EXACT_CANONICAL_PATHS = _CANONICAL_POLICY.get("preferences", {})
    BLOCKED_FALLBACK_TARGETS = frozenset(_CANONICAL_POLICY.get("blockedFallbackTargets", []))
    ELIGIBLE_DEFAULT_LOCATION_SLUGS = frozenset(_CANONICAL_POLICY.get("eligibleDefaultLocationSlugs", []))
except (OSError, ValueError):
    EXACT_CANONICAL_PATHS = {}
    BLOCKED_FALLBACK_TARGETS = frozenset()
    ELIGIBLE_DEFAULT_LOCATION_SLUGS = frozenset()

LIVE_SERVICES = json.loads(Path(__file__).with_name("live_services.json").read_text(encoding="utf-8"))["services"]


def with_live_services(primary):
    catalog = {s["slug"]: dict(s) for s in primary}
    for service in LIVE_SERVICES:
        catalog.setdefault(service["slug"], dict(service))
    return catalog


def source_service_slug(slug):
    return slug.replace("freelancer-", "freelance-", 1) if slug.startswith("freelancer-") else slug


PREFERRED_SERVICE_SLUGS = {
    source_service_slug(service["slug"]): service["slug"]
    for service in LIVE_SERVICES
    if service["slug"].startswith("freelancer-")
}
SOURCE_SERVICE_SLUGS = {live: source for source, live in PREFERRED_SERVICE_SLUGS.items()}

# The business priorities, in the order every menu, footer and "other services"
# list uses: app development, custom software and AI automation first.
PRIORITY_SERVICE_SLUGS = ("freelancer-app-developer", "freelancer-software-developer", "freelancer-ai-consultant")
SERVICE_NAV_LABELS = {
    "freelancer-app-developer": "App Development",
    "freelancer-software-developer": "Custom Software & CRM",
    "freelancer-ai-consultant": "AI Automation",
    "freelancer-website-developer": "Website Development",
    "freelancer-seo-expert": "SEO",
    "freelancer-digital-marketing-consultant": "Digital Marketing",
    "whatsapp-marketing-freelancer": "WhatsApp Marketing",
    "sms-marketing-freelancer": "SMS Marketing",
}
SERVICE_ORDER = tuple(SERVICE_NAV_LABELS)


def live_service_slug(slug):
    """The live spelling of a service slug (unchanged for WhatsApp/SMS and unknown slugs)."""
    return PREFERRED_SERVICE_SLUGS.get(slug, slug)


def service_rank(slug):
    """Sort key that puts the priority services first and keeps the rest in menu order."""
    live = live_service_slug(slug)
    return SERVICE_ORDER.index(live) if live in SERVICE_ORDER else len(SERVICE_ORDER)


def twin_service_slug(slug):
    """The other spelling of a service slug, or None when the service has only one."""
    return PREFERRED_SERVICE_SLUGS.get(slug) or SOURCE_SERVICE_SLUGS.get(slug)


def _path_key(path):
    from urllib.parse import unquote
    text = unquote(str(path)).split("?", 1)[0].split("#", 1)[0]
    return "/" + text.strip("/") if text.strip("/") else "/"


def twin_path(path):
    """The same hub or service/place page under the other spelling, or None."""
    first, separator, rest = _path_key(path).lstrip("/").partition("/")
    other = twin_service_slug(first)
    if not other or "/" in rest:
        return None
    return "/" + other + ("/" + rest if separator else "")


# Old NCR locality URLs (…/hauz-khas-delhi, …/sector-62-noida) reached Google only
# under the source spelling. The Search Console preservation data records their
# live-spelling counterparts as blocked fallback targets; any such target whose
# place is outside the base catalog is one of those localities.
LEGACY_LOCALITY_SLUGS = frozenset(
    parts[1] for parts in (target.strip("/").split("/") for target in BLOCKED_FALLBACK_TARGETS)
    if len(parts) == 2 and parts[0] in SOURCE_SERVICE_SLUGS and parts[1] not in ELIGIBLE_DEFAULT_LOCATION_SLUGS
)


def canonical_service_path(path):
    """Return the primary public path for a service hub or a service/place page.

    1. Exact Search Console evidence wins, whichever spelling it was recorded
       for (an indexed URL keeps its address; its twin points to it).
    2. Legacy NCR locality slugs keep the source spelling, the only one Google
       has seen for them.
    3. Everything else (hubs, catalog places, new and additional places, unknown
       slugs) uses the live /freelancer-… spelling.

    Both spellings of one pair always return the same answer, so the twin can be
    redirected to it. Paths that are not a service hub or service/place page
    are returned unchanged.
    """
    key = _path_key(path)
    if key in EXACT_CANONICAL_PATHS:
        return EXACT_CANONICAL_PATHS[key]
    twin = twin_path(key)
    if twin is None:
        return path
    if twin in EXACT_CANONICAL_PATHS:
        return EXACT_CANONICAL_PATHS[twin]
    first, separator, rest = key.lstrip("/").partition("/")
    live, source = (key, twin) if first in SOURCE_SERVICE_SLUGS else (twin, key)
    if separator and rest in LEGACY_LOCALITY_SLUGS:
        return source
    return live


def primary_location_path(service_slug, loc_slug):
    """Primary URL of the page for one service and one place (either spelling accepted)."""
    return canonical_service_path(f"/{service_slug}/{loc_slug}")


def is_primary_path(path):
    return canonical_service_path(path) == _path_key(path)
