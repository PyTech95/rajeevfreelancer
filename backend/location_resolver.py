"""Decide what a /<service>/<place> URL is: the page, a redirect, or nothing.

One decision for the HTML route, the JSON API and the sitemap, so the three can
never disagree again:

* Every (service, place) pair has ONE primary URL (live_service_catalog.
  canonical_service_path). The other spelling answers with a 301 to it, never
  with a second copy or a noindex page.
* The primary URL keeps serving its own page. Only when that page is not
  published (a noindex draft) and the published page of the pair lives under
  the other spelling (older records) is that page served at the primary URL,
  so consolidating the two spellings never turns a published page into
  "noindex" or "not found", and never changes the copy of an indexed URL.
* A slug of an old NCR locality that has no page (…/vasant-kunj-delhi,
  …/sector-62-noida) is redirected to the matching <locality>-india page when
  that page exists, otherwise to the page of its city. Existing pages are never
  redirected and every other unknown URL stays a real 404.
* An old locality page that is still an unreviewed draft (noindex) while the
  newer <locality>-india page of the same service is published (…/dwarka-delhi
  → …/dwarka-india) answers 301 to that page: one page per place, and the
  noindex draft stops being crawled. A reviewed (indexable) locality page is
  never redirected.

Reading never writes to MongoDB.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from gsc_route_policy import apply_index_policy, location_for_path
from live_service_catalog import canonical_service_path, live_service_slug, twin_path

# Suffix of an old locality slug → the catalog place of its city.
NCR_CITY_PLACES = {
    "delhi": "delhi-india",
    "gurgaon": "gurgaon-india",
    "noida": "noida-india",
    "ghaziabad": "ghaziabad-india",
    "faridabad": "faridabad-india",
}
# Localities whose slug does not end in the city name.
NCR_SPECIAL_LOCALITIES = {
    "noida-extension": ("noida-india",),
    "greater-noida-west": ("greater-noida-india",),
}
_NCR_LOCALITY = re.compile(r"(?P<locality>[a-z0-9]+(?:-[a-z0-9]+)*)-(?P<city>" + "|".join(NCR_CITY_PLACES) + r")")
_PLACE_SLUG = re.compile(r"^[^\W_]+(?:-[^\W_]+)*$", re.UNICODE)


def ncr_locality_india_place(loc_slug: str) -> str | None:
    """'dwarka-india' for 'dwarka-delhi'; None for slugs that are not an old locality address."""
    loc_slug = str(loc_slug or "").lower()
    match = _NCR_LOCALITY.fullmatch(loc_slug)
    if not match or loc_slug in NCR_SPECIAL_LOCALITIES:
        return None
    return f"{match['locality']}-india"


def ncr_locality_candidates(loc_slug: str) -> list:
    """Catalog places to try, in order, for an NCR locality slug without a page."""
    loc_slug = str(loc_slug or "").lower()
    if loc_slug in NCR_SPECIAL_LOCALITIES:
        return list(NCR_SPECIAL_LOCALITIES[loc_slug])
    match = _NCR_LOCALITY.fullmatch(loc_slug)
    if not match:
        return []
    ordered = [f"{loc_slug}-india", f"{match['locality']}-india", NCR_CITY_PLACES[match["city"]]]
    return list(dict.fromkeys(ordered))


def page_indexable(doc: dict | None) -> bool:
    """The exact rule the HTML renderer uses for the robots meta tag."""
    return bool(doc) and not doc.get("seo_noindex") and (not doc.get("is_new_location") or doc.get("seo_reviewed") is True)


@dataclass
class Candidate:
    """What one spelling of a service/place URL can offer on its own."""
    path: str
    service: dict
    location: dict | None
    stored: dict | None      # the saved MongoDB record, if any
    flags: dict              # index policy applied to the record (or to the fallback)
    draft: dict | None = None  # ready-made world-expansion draft
    indexable: bool = False


@dataclass
class Resolution:
    kind: str                 # "page" | "redirect" | "missing"
    path: str = ""            # the primary path (page) or the redirect target
    doc: dict | None = None   # document to render, canonical already set to `path`
    indexable: bool = False
    reason: str = ""          # "primary" | "adopted-twin" | "twin" | "ncr-locality"
    stored: bool = False      # True when `doc` came from a saved record
    twin_stored: bool = False  # True when the other spelling of the pair has a saved record


def _split(path: str):
    parts = str(path).strip("/").split("/")
    return (parts[0], parts[1]) if len(parts) == 2 else (None, None)


async def stored_documents(db, paths) -> dict:
    """Saved records for the given spellings, in one indexed query."""
    clauses, wanted = [], {}
    for path in paths:
        service_slug, loc_slug = _split(path)
        if not service_slug:
            continue
        key = f"{service_slug}::{loc_slug}"
        wanted[path] = key
        clauses += [{"key": key}, {"canonical": path}, {"canonical": path + "/"}]
    if not clauses:
        return {}
    rows = await db.location_pages.find({"$or": clauses}, {"_id": 0}).to_list(4 * len(wanted))
    found = {}
    for path, key in wanted.items():
        # Same precedence as the previous single-path lookup: first matching record.
        match = next((row for row in rows if row.get("key") == key or str(row.get("canonical") or "").rstrip("/") == path), None)
        if match is not None:
            found[path] = match
    return found


def _candidate(path, stored, *, service_map, city_map) -> Candidate | None:
    from public_seo import location_document_valid
    service_slug, loc_slug = _split(path)
    service = service_map.get(service_slug)
    if not service:
        return None
    location = location_for_path(city_map, loc_slug, path)
    if location is not None:
        base = dict(stored) if stored else {"seo_reviewed": False, "is_new_location": location.get("is_new_location") is True}
        flags = apply_index_policy({**base, "canonical": path}, path)
        flags["is_new_location"] = flags.get("is_new_location") is True
        flags["seo_reviewed"] = flags.get("seo_reviewed") is True
        return Candidate(path, service, location, stored, flags, indexable=page_indexable(flags))
    if location_document_valid(stored, path):
        flags = apply_index_policy({**stored, "canonical": path}, path)
        return Candidate(path, service, None, stored, flags, indexable=page_indexable(flags))
    # The additional (world-expansion) catalog is consulted only after the
    # original catalogs and an exact saved record have had priority.
    from world_expansion import expansion_location, expansion_page_document
    expanded = expansion_location(loc_slug, service_slug)
    if expanded:
        draft = expansion_page_document(service, expanded, path)
        return Candidate(path, service, expanded, None, draft, draft=draft, indexable=False)
    return None


# Catalog fields written for reviewers, never for visitors or the page payload.
INTERNAL_LOCATION_FIELDS = ("planning_notes", "route_evidence", "geography_source_scope", "local_context")


def public_location(location: dict | None) -> dict | None:
    if not isinstance(location, dict):
        return location
    return {key: value for key, value in location.items() if key not in INTERNAL_LOCATION_FIELDS}


def _document(candidate: Candidate, path: str, fallback_content) -> dict:
    """The renderable document of a candidate, addressed at `path`."""
    if candidate.draft is not None:
        doc = dict(candidate.draft)
    elif candidate.stored is not None:
        doc = dict(candidate.flags)
    else:
        doc = {"service": candidate.service, "location": candidate.location,
               "content": fallback_content(candidate.service, candidate.location), **candidate.flags}
    doc["canonical"] = path
    doc.pop("_id", None)
    doc["location"] = public_location(doc.get("location"))
    return doc


async def resolve_location(db, path: str, *, service_map: dict, city_map: dict, fallback_content, follow_locality: bool = True) -> Resolution:
    """Resolve one lower-case /<service>/<place> path. Never writes."""
    service_slug, loc_slug = _split(path)
    if not service_slug or service_slug not in service_map or not _PLACE_SLUG.fullmatch(loc_slug or ""):
        return Resolution("missing")
    twin = twin_path(path)
    # Never send a visitor to a spelling this application does not serve.
    if twin and _split(twin)[0] not in service_map:
        twin = None
    target = canonical_service_path(path)
    primary = target if twin and target in (path, twin) else path
    other_path = twin if primary == path else path
    stored = await stored_documents(db, [p for p in (primary, other_path) if p])
    own = _candidate(primary, stored.get(primary), service_map=service_map, city_map=city_map)
    other = _candidate(other_path, stored.get(other_path), service_map=service_map, city_map=city_map) if other_path else None

    if own is None and other is None:
        if follow_locality:
            redirect = await _locality_redirect(db, service_slug, loc_slug, service_map=service_map, city_map=city_map, fallback_content=fallback_content)
            if redirect:
                return Resolution("redirect", redirect, reason="ncr-locality")
        return Resolution("missing")
    if path != primary:
        return Resolution("redirect", primary, reason="twin")

    # Which record is the page?
    # 1. The primary spelling's own page whenever it is a published page: the
    #    primary URL keeps serving exactly what it served before (same saved
    #    record or, where nothing is saved, the same catalog copy), so the title,
    #    description and body of an indexed page never change through this rule.
    # 2. Otherwise the published page of the other spelling (older records, or a
    #    reviewed page saved under the other spelling): it is served here, at
    #    the primary URL, instead of leaving a noindex draft in its place.
    # 3. Otherwise the draft (noindex), the primary spelling's first.
    if own is not None and own.indexable:
        chosen, reason = own, "primary"
    elif other is not None and other.indexable:
        chosen, reason = other, "adopted-twin"
    else:
        chosen, reason = (own, "primary") if own is not None else (other, "adopted-twin")
        # An unreviewed old locality draft whose newer <locality>-india page is
        # published: send the visitor (and Googlebot) to the real page.
        if follow_locality and _is_old_locality(chosen):
            newer = await _published_india_page(db, service_slug, loc_slug, service_map=service_map, city_map=city_map, fallback_content=fallback_content)
            if newer:
                return Resolution("redirect", newer, reason="ncr-locality-newer-page")
    return Resolution("page", primary, _document(chosen, primary, fallback_content), chosen.indexable, reason, stored=chosen.stored is not None,
                      twin_stored=other is not None and other.stored is not None)


def _is_old_locality(candidate: Candidate) -> bool:
    location = candidate.location or (candidate.stored or {}).get("location") or {}
    return str(location.get("location_type") or "") == "locality" and ncr_locality_india_place(location.get("loc_slug") or "") is not None


async def _published_india_page(db, service_slug, loc_slug, *, service_map, city_map, fallback_content) -> str | None:
    place = ncr_locality_india_place(loc_slug)
    if not place:
        return None
    target = canonical_service_path(f"/{live_service_slug(service_slug)}/{place}")
    if _split(target)[0] not in service_map:
        target = f"/{service_slug}/{place}"
    resolved = await resolve_location(db, target, service_map=service_map, city_map=city_map, fallback_content=fallback_content, follow_locality=False)
    return resolved.path if resolved.kind == "page" and resolved.indexable else None


async def _locality_redirect(db, service_slug, loc_slug, *, service_map, city_map, fallback_content) -> str | None:
    for place in ncr_locality_candidates(loc_slug):
        target = canonical_service_path(f"/{live_service_slug(service_slug)}/{place}")
        if _split(target)[0] not in service_map:
            target = f"/{service_slug}/{place}"
        resolved = await resolve_location(db, target, service_map=service_map, city_map=city_map, fallback_content=fallback_content, follow_locality=False)
        # Only a published page is a useful destination.
        if resolved.kind == "page" and resolved.indexable:
            return resolved.path
    return None
