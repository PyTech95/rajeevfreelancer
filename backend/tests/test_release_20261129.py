"""Checks for the 29 Nov 2026 release: one URL per page, crawl waste, links, page copy.

Developer to-do items 2-8:
  2  one primary URL per (service, place); the other spelling answers 301
  3  old NCR locality slugs go to a real page; every other unknown URL is a real 404
  4  a real page is never answered as "not found" or noindex (database trouble = 503)
  5  the HTML carries the page data, so opening a page needs no API request
  6  app / software / AI hubs and /delhi-ncr first in every link block
  7  admin-written content blocks for hubs, /delhi-ncr and service/place pages
  8  /free-quote (browser code: frontend/scripts/test-free-quote.mjs)

No MongoDB, network or production data: storage is the in-memory fake below.
"""
import ast
import asyncio
import copy
import json
import re
from collections import Counter
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path
from types import SimpleNamespace
from typing import Optional
import xml.etree.ElementTree as ET

import pytest
from fastapi import FastAPI, Header, HTTPException, Response
from fastapi.testclient import TestClient
from pymongo.errors import ServerSelectionTimeoutError

import public_seo
from content_blocks import MAX_FAQS, MAX_INTRO, build_router as build_content_blocks_router, fetch_block
from data import CITY_MAP, SERVICES
from gsc_route_policy import LOCATION_ALIASES, apply_index_policy, location_for_path
from live_service_catalog import (EXACT_CANONICAL_PATHS, LEGACY_LOCALITY_SLUGS, LIVE_SERVICES, PREFERRED_SERVICE_SLUGS,
                                  PRIORITY_SERVICE_SLUGS, SERVICE_ORDER, canonical_service_path, is_primary_path,
                                  primary_location_path, service_rank, twin_path, with_live_services)
from location_facts import local_facts
from location_resolver import ncr_locality_candidates, resolve_location
from test_seo_edgecases import ParsedPage

BACKEND = Path(__file__).resolve().parents[1]
ORIGIN = "https://rajeevfreelancer.com"
SERVICE_MAP = with_live_services(SERVICES)
SERVICE_SLUGS = set(SERVICE_MAP)
PRIORITY_HUBS = ["/freelancer-app-developer", "/freelancer-software-developer", "/freelancer-ai-consultant"]
NEW_PLACE = next(slug for slug, loc in CITY_MAP.items() if loc.get("is_new_location"))
ADMIN = {"Authorization": "Bearer fixture-admin"}


# ---------------------------------------------------------------- storage fake
def matches(row, query):
    for key, value in query.items():
        if key == "$or":
            if not any(matches(row, branch) for branch in value):
                return False
        elif isinstance(value, dict) and any(str(operator).startswith("$") for operator in value):
            if "$ne" in value and row.get(key) == value["$ne"]:
                return False
            if "$in" in value and row.get(key) not in value["$in"]:
                return False
        elif row.get(key) != value:
            return False
    return True


class Cursor:
    def __init__(self, rows):
        self.rows = rows

    def sort(self, key, direction=1):
        if isinstance(key, list):
            key, direction = key[0]
        self.rows.sort(key=lambda row: str(row.get(key) or ""), reverse=direction == -1)
        return self

    async def to_list(self, length):
        return self.rows[:length]


class Collection:
    """Counts reads and writes; `error` simulates an unreachable database."""
    def __init__(self, rows=()):
        self.rows = [copy.deepcopy(row) for row in rows]
        self.reads, self.writes, self.error = Counter(), 0, None

    def _read(self, kind):
        self.reads[kind] += 1
        if self.error:
            raise self.error

    def find(self, query=None, projection=None):
        self._read("find")
        return Cursor(copy.deepcopy([row for row in self.rows if matches(row, query or {})]))

    async def find_one(self, query, projection=None):
        self._read("find_one")
        return copy.deepcopy(next((row for row in self.rows if matches(row, query)), None))

    async def update_one(self, query, update, upsert=False):
        if self.error:
            raise self.error
        row = next((row for row in self.rows if matches(row, query)), None)
        if row is not None:
            if update.get("$set"):
                row.update(copy.deepcopy(update["$set"]))
                self.writes += 1
            return SimpleNamespace(matched_count=1, upserted_id=None)
        if not upsert:
            return SimpleNamespace(matched_count=0, upserted_id=None)
        row = {key: copy.deepcopy(value) for key, value in query.items() if not key.startswith("$")}
        row.update(copy.deepcopy(update.get("$setOnInsert", {})))
        row.update(copy.deepcopy(update.get("$set", {})))
        self.rows.append(row)
        self.writes += 1
        return SimpleNamespace(matched_count=0, upserted_id="fixture-new-id")

    async def delete_one(self, query):
        before = len(self.rows)
        self.rows = [row for index, row in enumerate(self.rows) if not (matches(row, query) and index == next(i for i, r in enumerate(self.rows) if matches(r, query)))]
        self.writes += before - len(self.rows)
        return SimpleNamespace(deleted_count=before - len(self.rows))


# ------------------------------------------------------------------- fixtures
def fallback(service, loc):
    place = loc["city"]
    return {"title": f"{service['name']} in {place}", "h1": f"{service['name']} in {place}",
            "meta_description": f"{service['name']} for businesses in {place}.", "intro": [f"Fallback introduction for {place}."],
            "service_details": "Scope agreed in writing.", "process": [], "why_choose": [],
            "faqs": [{"q": "Stored question?", "a": "Stored answer."}]}


def page_record(path, **fields):
    """A saved page record at exactly this spelling."""
    service_slug, loc_slug = path.strip("/").split("/")
    location = CITY_MAP.get(loc_slug) or {"city": loc_slug.replace("-", " ").title(), "loc_slug": loc_slug, "country": "India", "country_slug": "india"}
    return {"key": f"{service_slug}::{loc_slug}", "canonical": path, "service": dict(SERVICE_MAP[service_slug]), "location": dict(location),
            "content": {"title": f"Saved title for {path}", "h1": f"Saved heading for {path}", "meta_description": "Saved description.",
                        "intro": ["Saved, owner-approved introduction."], "faqs": [{"q": "Saved question?", "a": "Saved answer."}]},
            **({"is_new_location": True} if location.get("is_new_location") else {}), **fields}


HUB_PAGE = ('<!doctype html><html lang="en"><head><title>App developer</title><meta name="robots" content="index, follow"/>'
            '<script type="application/ld+json">{"@context":"https://schema.org","@type":"Organization","name":"Rajeev Freelancer"}</script>'
            '<script type="application/ld+json">{"@context":"https://schema.org","@type":"FAQPage","mainEntity":[{"@type":"Question","name":"Build question?","acceptedAnswer":{"@type":"Answer","text":"Build answer."}}]}</script>'
            '</head><body><div id="root"><main><h1>Freelance app developer</h1><div data-rf-content-intro="true"></div><p>Build-time copy.</p>'
            '<div data-rf-content-sections="true"></div><h2>Questions</h2><div data-rf-content-faqs="true"></div><p>Build question?</p></main></div>'
            '<script>window.__RF_BOOTSTRAP__={"path":"__PATH__","settings":{"seo":{"site_name":"Build-time name"}},"data":{},"renderedBy":"react"}</script></body></html>')


def bootstrap_of(document):
    return json.loads(re.search(r"window\.__RF_BOOTSTRAP__=(.*?)</script>", document, re.S)[1])


class Links(HTMLParser):
    def __init__(self, document):
        super().__init__(convert_charrefs=True)
        self.hrefs = []
        self.feed(document)

    def handle_starttag(self, tag, attrs):
        href = dict(attrs).get("href")
        if tag == "a" and href:
            self.hrefs.append(href)


def service_links_in(document):
    """Every internal link to a service hub or a service/place page."""
    found = []
    for href in Links(document).hrefs:
        parts = href.split("?")[0].strip("/").split("/")
        if href.startswith("/") and parts[0] in SERVICE_SLUGS and len(parts) <= 2:
            found.append(href.split("?")[0])
    return found


def make_site(tmp_path, *, sitemap_cache_seconds=0.0):
    db = SimpleNamespace(location_pages=Collection(), blog_posts=Collection(), case_studies=Collection(), content_blocks=Collection())
    settings = {"seo": {"site_name": "Rajeev Freelancer", "robots_index": True},
                "business": {"rating": "5.0", "reviews_count": "5", "reviews_verified": True},
                "contact": {"email": "hello@rajeevfreelancer.com", "phone": "+919711623561"}}

    async def get_settings():
        return settings

    async def admin(authorization: str = Header("")):
        if authorization != ADMIN["Authorization"]:
            raise HTTPException(401, "Authentication required")
        return {"email": "owner@example.com"}

    async def blocks(path):
        return await fetch_block(db, path)

    async def cards():
        return [{"slug": "clinic-app", "title": "Clinic booking app"}, {"slug": "crm-rollout", "title": "CRM rollout"}]

    build = tmp_path / "build"
    build.mkdir(parents=True)
    (build / "index.html").write_text("<html><head></head><body><h1>Home</h1></body></html>")
    static = ["/freelancer-app-developer", "/whatsapp-marketing-freelancer", "/delhi-ncr"]
    for path in static:
        (build / path.strip("/")).mkdir()
        (build / path.strip("/") / "index.html").write_text(HUB_PAGE.replace("__PATH__", path))
    (build / "seo-manifest.json").write_text(json.dumps({"pages": [{"path": "/", "index": True}, *({"path": path, "index": True} for path in static)]}))
    app = FastAPI()
    app.include_router(build_content_blocks_router(db=db, get_current_admin=admin, service_map=SERVICE_MAP, city_map=CITY_MAP, fallback_content=fallback), prefix="/api")
    app.include_router(public_seo.build_public_router(db=db, get_settings=get_settings, services=list(SERVICE_MAP.values()), city_map=CITY_MAP,
                                                     fallback_content=fallback, build_dir=build, content_blocks=blocks, case_cards=cards,
                                                     sitemap_cache_seconds=sitemap_cache_seconds))
    return SimpleNamespace(client=TestClient(app), db=db, settings=settings, build=build)


@pytest.fixture
def site(tmp_path):
    return make_site(tmp_path)


def get(site, path, **kwargs):
    return site.client.get(path, follow_redirects=False, **kwargs)


def resolve(db, path):
    return asyncio.run(resolve_location(db, path, service_map=SERVICE_MAP, city_map=CITY_MAP, fallback_content=fallback))


# ------------------------------------------------- 2. one primary URL per page
def test_both_spellings_of_every_pair_have_the_same_primary_url():
    from world_expansion import catalog
    places = list(dict.fromkeys([*CITY_MAP, *LOCATION_ALIASES, *catalog()["additional"]]))
    assert len(places) > 5000
    evidenced = set(EXACT_CANONICAL_PATHS.values())
    for source, live in PREFERRED_SERVICE_SLUGS.items():
        assert canonical_service_path("/" + source) == canonical_service_path("/" + live) == "/" + live
        for place in places:
            a, b = f"/{source}/{place}", f"/{live}/{place}"
            primary = canonical_service_path(a)
            assert primary == canonical_service_path(b), place          # symmetric: the twin can be redirected
            assert primary in (a, b), place                             # never a third URL
            assert canonical_service_path(primary) == primary, place    # idempotent: no redirect chain
            assert is_primary_path(primary) and not is_primary_path(b if primary == a else a)
            assert twin_path(a) == b and twin_path(b) == a
            assert primary_location_path(source, place) == primary_location_path(live, place) == primary
            if primary == a:
                # The source spelling stays primary only on Search Console evidence
                # or for an old locality URL; everything else uses the live spelling.
                assert a in evidenced or place in LEGACY_LOCALITY_SLUGS, a
    # Services with a single spelling and other pages are left alone.
    for path in ("/whatsapp-marketing-freelancer", "/sms-marketing-freelancer/delhi-india", "/about", "/blog/some-post", "/", "/delhi-ncr"):
        assert canonical_service_path(path) == path and twin_path(path) is None


def test_search_console_evidence_and_old_locality_urls_keep_their_address():
    for path, target in EXACT_CANONICAL_PATHS.items():
        assert canonical_service_path(path) == target, path
    # Indexed under the source spelling: stays there, and its twin points to it.
    assert canonical_service_path("/freelancer-app-developer/noida-india") == "/freelance-app-developer/noida-india"
    assert canonical_service_path("/freelance-app-developer/noida-india") == "/freelance-app-developer/noida-india"
    # Priority pages of the plan.
    for place in ("delhi-india", "gurgaon-india"):
        assert canonical_service_path(f"/freelance-app-developer/{place}") == f"/freelancer-app-developer/{place}"
    # Additional places never had a source-spelling URL.
    assert canonical_service_path("/freelance-app-developer/sofia-bulgaria") == "/freelancer-app-developer/sofia-bulgaria"
    # Old locality URLs were only ever seen under the source spelling.
    assert LEGACY_LOCALITY_SLUGS == frozenset(LOCATION_ALIASES) and len(LEGACY_LOCALITY_SLUGS) == 63
    assert canonical_service_path("/freelancer-seo-expert/hauz-khas-delhi") == "/freelance-seo-expert/hauz-khas-delhi"


def test_the_other_spelling_answers_301_to_the_primary_and_keeps_the_query(site):
    cases = {"/freelance-app-developer/delhi-india": "/freelancer-app-developer/delhi-india",       # live spelling is primary
             "/freelancer-app-developer/noida-india": "/freelance-app-developer/noida-india",       # evidence keeps the source spelling
             "/freelance-ai-consultant/sofia-bulgaria": "/freelancer-ai-consultant/sofia-bulgaria",  # additional place
             "/freelancer-seo-expert/hauz-khas-delhi": "/freelance-seo-expert/hauz-khas-delhi",     # old locality URL
             "/freelance-app-developer": "/freelancer-app-developer"}                               # service hub
    for twin, primary in cases.items():
        response = get(site, twin + "?utm_source=google&gclid=abc")
        assert response.status_code == 301, twin
        assert response.headers["location"] == primary + "?utm_source=google&gclid=abc"
        assert response.headers["cache-control"] == "public, max-age=86400"
        assert get(site, twin).headers["location"] == primary
        page = get(site, primary)
        assert page.status_code == 200, primary                          # one hop, never a chain
    assert site.db.location_pages.writes == 0


def test_primary_page_is_indexable_with_a_self_canonical(site):
    for path in ("/freelancer-app-developer/delhi-india", "/freelance-app-developer/noida-india", "/whatsapp-marketing-freelancer/gurgaon-india"):
        response = get(site, path)
        parsed = ParsedPage(response.text)
        assert response.status_code == 200
        assert parsed.meta["robots"] == ["index, follow, max-image-preview:large, max-snippet:-1, max-video-preview:-1"]
        assert parsed.canonicals == [ORIGIN + path]
        assert "x-robots-tag" not in response.headers
        assert len(parsed.headings) == 1


def test_published_page_saved_under_the_other_spelling_is_served_at_the_primary(site):
    # A newer place whose reviewed page was saved under the source spelling (an
    # older record that the bulk publication approved in place).
    primary = f"/freelancer-seo-expert/{NEW_PLACE}"
    saved_at = twin_path(primary)
    assert canonical_service_path(saved_at) == primary
    site.db.location_pages.rows.append(page_record(saved_at, seo_reviewed=True))
    assert get(site, saved_at).headers["location"] == primary
    parsed = ParsedPage(get(site, primary).text)
    assert parsed.titles == [f"Saved title for {saved_at}"]              # the published copy, not a draft
    assert parsed.meta["robots"][0].startswith("index, follow") and parsed.canonicals == [ORIGIN + primary]
    resolution = resolve(site.db, primary)
    assert (resolution.kind, resolution.reason, resolution.stored, resolution.indexable) == ("page", "adopted-twin", True, True)
    assert resolution.doc["canonical"] == primary
    assert site.db.location_pages.writes == 0                            # reading never moves or copies a record


def test_a_published_primary_page_keeps_its_own_title_and_copy(site):
    # The primary URL is the page Google has. Redirecting the other spelling to
    # it must not change what it serves, whatever is saved under that spelling.
    for primary in ("/freelancer-seo-expert/pune-india",       # the live spelling is primary
                    "/freelance-app-developer/noida-india"):   # Search Console evidence: the source spelling is primary
        other = twin_path(primary)
        before = ParsedPage(get(site, primary).text)
        site.db.location_pages.rows = [page_record(other, seo_reviewed=True)]
        after = ParsedPage(get(site, primary).text)
        assert (after.titles, after.meta["description"], after.headings, after.meta["robots"], after.canonicals) == \
               (before.titles, before.meta["description"], before.headings, before.meta["robots"], before.canonicals), primary
        assert after.meta["robots"][0].startswith("index, follow") and after.canonicals == [ORIGIN + primary]
        assert get(site, other).headers["location"] == primary
        resolution = resolve(site.db, primary)
        assert (resolution.reason, resolution.stored, resolution.twin_stored, resolution.indexable) == ("primary", False, True, True)
        # Its own saved record is the page whenever there is one.
        site.db.location_pages.rows.append(page_record(primary))
        assert ParsedPage(get(site, primary).text).titles == [f"Saved title for {primary}"]
        assert resolve(site.db, primary).stored is True
        site.db.location_pages.rows = []
    assert site.db.location_pages.writes == 0


def test_consolidation_never_turns_a_published_page_into_noindex(site):
    # A new place: published (reviewed) under the source spelling, an unreviewed
    # draft under the live one. Before this release the live URL answered noindex.
    primary = f"/freelancer-software-developer/{NEW_PLACE}"
    published = twin_path(primary)
    assert canonical_service_path(published) == primary
    site.db.location_pages.rows += [page_record(primary, seo_reviewed=False), page_record(published, seo_reviewed=True)]
    response = get(site, primary)
    parsed = ParsedPage(response.text)
    assert parsed.titles == [f"Saved title for {published}"]
    assert parsed.meta["robots"][0].startswith("index, follow") and parsed.canonicals == [ORIGIN + primary]
    assert "x-robots-tag" not in response.headers
    assert get(site, published).status_code == 301
    # With no published copy on either spelling the page stays an honest draft.
    site.db.location_pages.rows = [page_record(primary, seo_reviewed=False)]
    draft = get(site, primary)
    assert draft.status_code == 200 and draft.headers["x-robots-tag"] == "noindex, follow"
    assert ParsedPage(draft.text).meta["robots"] == ["noindex, follow"]


def sitemap_paths(site):
    """Every URL of the public sitemap: the root file, or the index and all its children."""
    namespace = {"s": "http://www.sitemaps.org/schemas/sitemap/0.9"}
    root = ET.fromstring(site.client.get("/sitemap.xml").text)
    files = [root] + [ET.fromstring(site.client.get(child.text.replace(ORIGIN, "")).text) for child in root.findall("s:sitemap/s:loc", namespace)]
    return [loc.text.replace(ORIGIN, "") or "/" for file in files for loc in file.findall("s:url/s:loc", namespace)]


def test_sitemaps_list_only_primary_urls_and_each_is_an_indexable_page(site):
    published_new = f"/freelance-app-developer/{NEW_PLACE}"             # saved under the source spelling
    site.db.location_pages.rows += [page_record(published_new, seo_reviewed=True),
                                    page_record("/freelance-seo-expert/pune-india"),
                                    page_record(f"/freelancer-ai-consultant/{NEW_PLACE}", seo_reviewed=False)]  # draft: not listed
    paths = sitemap_paths(site)
    assert len(paths) == len(set(paths))
    places = [path for path in paths if path.count("/") == 2 and path.split("/")[1] in SERVICE_SLUGS]
    assert len(places) > 1500
    for path in places:
        assert is_primary_path(path), path
        assert twin_path(path) not in paths, path
    assert canonical_service_path(published_new) in paths and published_new not in paths
    assert "/freelancer-seo-expert/pune-india" in paths and "/freelance-seo-expert/pune-india" not in paths
    assert f"/freelancer-ai-consultant/{NEW_PLACE}" not in paths
    assert "/freelancer-app-developer" in paths and "/freelance-app-developer" not in paths
    # The sitemap and the page route are one decision: every listed URL is the page itself.
    for path in places:
        resolution = resolve(site.db, path)
        assert (resolution.kind, resolution.path, resolution.indexable) == ("page", path, True), path
    for path in places[::97]:
        parsed = ParsedPage(get(site, path).text)
        assert parsed.meta["robots"][0].startswith("index, follow") and parsed.canonicals == [ORIGIN + path], path


def test_sitemap_index_and_children_scan_the_page_records_once(tmp_path, monkeypatch):
    monkeypatch.setattr(public_seo, "GROUPED_SITEMAP_MIN_URLS", 10)      # the production shape: an index of named groups
    cached = make_site(tmp_path / "cached", sitemap_cache_seconds=300)
    cached.db.location_pages.rows.append(page_record("/freelancer-seo-expert/pune-india"))
    index = cached.client.get("/sitemap.xml").text
    assert index.count("<sitemap>") >= 9 and "/sitemaps/places-base-freelancer-app-developer.xml" in index
    first = sitemap_paths(cached)
    assert len(first) > 1500
    assert cached.db.location_pages.reads["find"] == 1                   # the index and every child: one scan
    assert sitemap_paths(cached) == first and cached.db.location_pages.reads["find"] == 1
    uncached = make_site(tmp_path / "uncached")
    assert sitemap_paths(uncached) == [path for path in first]
    assert uncached.db.location_pages.reads["find"] >= 9                 # without the cache: one scan per file, as before


def test_every_service_link_in_server_html_is_a_primary_url(site):
    site.db.blog_posts.rows.append({"slug": "app-cost-guide", "title": "App cost guide", "excerpt": "What an app costs.", "body_md": "## Scope\n\nBody.", "published": True})
    checked = 0
    for path in ("/freelancer-app-developer/delhi-india", "/freelance-app-developer/noida-india", "/freelancer-seo-expert/pune-india",
                 "/freelance-seo-expert/hauz-khas-delhi", "/whatsapp-marketing-freelancer/mumbai-india", "/blog/app-cost-guide",
                 "/service-areas", "/this-page-does-not-exist"):
        document = site.client.get(path).text
        links = service_links_in(document)
        assert len(links) >= 8, path
        for href in links:
            assert is_primary_path(href), (path, href)
            checked += 1
    assert checked > 150


# ------------------------------------------------ 3. NCR localities and 404s
def test_ncr_locality_candidates_rule():
    assert ncr_locality_candidates("sector-62-noida") == ["sector-62-noida-india", "sector-62-india", "noida-india"]
    assert ncr_locality_candidates("vasant-kunj-delhi") == ["vasant-kunj-delhi-india", "vasant-kunj-india", "delhi-india"]
    assert ncr_locality_candidates("dlf-phase-3-gurgaon")[-1] == "gurgaon-india"
    assert ncr_locality_candidates("indirapuram-ghaziabad")[-1] == "ghaziabad-india"
    assert ncr_locality_candidates("nit-faridabad")[-1] == "faridabad-india"
    assert ncr_locality_candidates("noida-extension") == ["noida-india"]
    assert ncr_locality_candidates("greater-noida-west") == ["greater-noida-india"]
    for slug in ("pune-india", "delhi", "noida", "sector-62-mumbai", "delhi-cantt", "", "-delhi", "a--delhi"):
        assert ncr_locality_candidates(slug) == [], slug


def test_missing_ncr_locality_redirects_to_its_city_page(site):
    cases = {"/freelancer-app-developer/sector-99-noida": "/freelance-app-developer/noida-india",   # lands on the primary directly
             "/freelance-app-developer/sector-99-noida": "/freelance-app-developer/noida-india",
             "/freelancer-seo-expert/model-town-delhi": canonical_service_path("/freelancer-seo-expert/delhi-india"),
             "/freelancer-software-developer/dlf-phase-9-gurgaon": canonical_service_path("/freelancer-software-developer/gurgaon-india"),
             "/whatsapp-marketing-freelancer/raj-nagar-ghaziabad": "/whatsapp-marketing-freelancer/ghaziabad-india",
             "/sms-marketing-freelancer/sector-88-faridabad": "/sms-marketing-freelancer/faridabad-india",
             "/sms-marketing-freelancer/noida-extension": "/sms-marketing-freelancer/noida-india"}
    for path, target in cases.items():
        response = get(site, path + "?ref=old")
        assert response.status_code == 301, path
        assert response.headers["location"] == target + "?ref=old", path
        landing = get(site, target)
        assert landing.status_code == 200 and ParsedPage(landing.text).meta["robots"][0].startswith("index, follow"), target
    assert site.db.location_pages.writes == 0


def test_locality_goes_to_its_own_india_page_when_that_page_is_published(site):
    # <locality>-india is tried first. Vasant Kunj has a published catalog page.
    assert get(site, "/sms-marketing-freelancer/vasant-kunj-delhi").headers["location"] == "/sms-marketing-freelancer/vasant-kunj-india"
    assert get(site, "/freelancer-software-developer/dwarka-delhi").headers["location"] == canonical_service_path("/freelancer-software-developer/dwarka-india")
    # Patparganj is a newer catalog place: until its page is published it is no
    # destination (a redirect must never land on a noindex page); the city page is.
    path, own_page = "/sms-marketing-freelancer/patparganj-delhi", "/sms-marketing-freelancer/patparganj-india"
    assert CITY_MAP["patparganj-india"].get("is_new_location") is True
    assert get(site, path).headers["location"] == "/sms-marketing-freelancer/delhi-india"
    site.db.location_pages.rows.append(page_record(own_page, seo_reviewed=True))
    assert get(site, path).headers["location"] == own_page
    assert ParsedPage(get(site, own_page).text).meta["robots"][0].startswith("index, follow")


def test_existing_locality_pages_are_never_redirected(site):
    # An old locality URL that Search Console knows is a page: it keeps answering
    # 200 at its own address. Only the same slug under a service that never had
    # that page is redirected to the city.
    kept = redirected = 0
    for slug in ("hauz-khas-delhi", "noida-extension", "sector-62-noida", "greater-noida-west", "dlf-phase-3-gurgaon"):
        for service_slug in SERVICE_MAP:
            path = f"/{service_slug}/{slug}"
            response = get(site, path)
            if location_for_path(CITY_MAP, slug, path) is None:
                assert response.status_code == 301 and response.headers["location"].split("/")[2] in {"delhi-india", "noida-india", "greater-noida-india", "gurgaon-india"}, path
                redirected += 1
            elif is_primary_path(path):
                assert response.status_code == 200, path
                assert ParsedPage(response.text).canonicals in ([], [ORIGIN + path])
                kept += 1
            else:
                assert response.status_code == 301 and response.headers["location"] == canonical_service_path(path), path
    assert kept >= 15 and redirected >= 15
    assert get(site, "/freelance-app-developer/hauz-khas-delhi").status_code == 200
    # A reviewed locality page is indexable at its own address.
    site.db.location_pages.rows.append(page_record("/freelance-app-developer/hauz-khas-delhi", seo_reviewed=True, is_new_location=True))
    parsed = ParsedPage(get(site, "/freelance-app-developer/hauz-khas-delhi").text)
    assert parsed.meta["robots"][0].startswith("index, follow") and parsed.canonicals == [ORIGIN + "/freelance-app-developer/hauz-khas-delhi"]


def test_unknown_urls_stay_real_404s(site):
    for path in ("/freelancer-app-developer/atlantis-nowhere", "/freelancer-app-developer/sector-99-mumbai", "/freelancer-seo-expert/delhi",
                 "/not-a-service/sector-62-noida", "/freelancer-app-developer/delhi-india/extra", "/freelancer-app-developer/sector_62_noida",
                 "/random-page", "/freelance-app-developer/atlantis-nowhere"):
        response = get(site, path)
        assert response.status_code == 404, path
        assert response.headers["x-robots-tag"] == "noindex, follow"
        assert "Nothing here." in response.text


# --------------------------------------- 4. a real page is never "not found"
def test_database_trouble_answers_503_not_noindex_or_404(site):
    site.db.location_pages.error = ServerSelectionTimeoutError("database unreachable")
    for path in ("/freelancer-app-developer/delhi-india", "/freelance-app-developer/delhi-india", "/freelancer-app-developer/sector-99-noida"):
        response = get(site, path)
        assert response.status_code == 503, path
        assert response.headers["retry-after"] == "120" and response.headers["cache-control"] == "no-store"
        assert "noindex" not in response.text.lower() and "not found" not in response.text.lower()
        assert "x-robots-tag" not in response.headers
    site.db.location_pages.error = None
    assert ParsedPage(get(site, "/freelancer-app-developer/delhi-india").text).meta["robots"][0].startswith("index, follow")


def test_optional_page_copy_never_takes_a_page_down(site):
    site.db.content_blocks.error = ServerSelectionTimeoutError("database unreachable")
    for path in ("/freelancer-app-developer/delhi-india", "/freelancer-app-developer", "/delhi-ncr"):
        response = get(site, path)
        assert response.status_code == 200, path
        assert "noindex" not in " ".join(ParsedPage(response.text).meta["robots"]) and "x-robots-tag" not in response.headers


def api_scope(db):
    """The real page API functions of server.py, without importing the server."""
    names = {"location_page_api", "get_location_page", "_location_page_document", "_with_local_facts", "_page_doc", "_generate_and_cache"}
    tree = ast.parse((BACKEND / "server.py").read_text())
    functions = [node for node in tree.body if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name in names]
    assert {node.name for node in functions} == names
    for function in functions:
        function.decorator_list = []
    scheduled = []

    def create_task(coroutine):
        scheduled.append(coroutine.cr_code.co_name)
        coroutine.close()

    async def ping_indexnow(paths):
        return 0

    scope = {"db": db, "SERVICE_MAP": SERVICE_MAP, "CITY_MAP": CITY_MAP, "_page_content": fallback, "HTTPException": HTTPException, "Response": Response,
             "Optional": Optional, "datetime": datetime, "timezone": timezone, "location_for_path": location_for_path, "apply_index_policy": apply_index_policy,
             "asyncio": SimpleNamespace(create_task=create_task), "_inflight_pages": set(), "ping_indexnow": ping_indexnow, "scheduled": scheduled,
             "logger": SimpleNamespace(warning=lambda *args: None), "generate_content": None}
    exec(compile(ast.Module(body=functions, type_ignores=[]), str(BACKEND / "server.py"), "exec"), scope)
    return scope


def page_api(scope, service_slug, loc_slug):
    response = Response()
    payload = asyncio.run(scope["location_page_api"](service_slug, loc_slug, response))
    return payload, response


def test_page_api_follows_the_same_decision_as_the_html_route(site):
    db = site.db
    scope = api_scope(db)
    # A reviewed page saved under the source spelling of a newer place: either
    # spelling returns that page at the primary URL, and no second record is created.
    primary = f"/freelancer-seo-expert/{NEW_PLACE}"
    saved_at = twin_path(primary)
    db.location_pages.rows.append(page_record(saved_at, seo_reviewed=True))
    for service_slug in ("freelance-seo-expert", "freelancer-seo-expert"):
        payload, response = page_api(scope, service_slug, NEW_PLACE)
        assert payload["primary_path"] == payload["canonical"] == primary
        assert payload["content"]["title"] == f"Saved title for {saved_at}"
        assert payload["seo_noindex"] is False and payload["local_facts"]["place"]["city"]
        assert response.headers["cache-control"] == "public, max-age=300"
    assert len(db.location_pages.rows) == 1 and db.location_pages.writes == 0 and scope["scheduled"] == []
    # A published primary page answers with its own copy for both spellings, and a
    # record saved under the other spelling is never duplicated.
    db.location_pages.rows = [page_record("/freelance-seo-expert/pune-india")]
    html_title = ParsedPage(get(site, "/freelancer-seo-expert/pune-india").text).titles[0]
    for service_slug in ("freelance-seo-expert", "freelancer-seo-expert"):
        payload, _ = page_api(scope, service_slug, "pune-india")
        assert payload["primary_path"] == "/freelancer-seo-expert/pune-india" and payload["content"]["title"] == html_title
    assert len(db.location_pages.rows) == 1 and db.location_pages.writes == 0 and scope["scheduled"] == []
    # An old locality slug without a page resolves to the page of its city.
    payload, _ = page_api(scope, "sms-marketing-freelancer", "sector-88-faridabad")
    assert payload["primary_path"] == "/sms-marketing-freelancer/faridabad-india"
    # Unknown places are a 404 ...
    with pytest.raises(HTTPException) as missing:
        page_api(scope, "freelancer-app-developer", "atlantis-nowhere")
    assert missing.value.status_code == 404
    # ... and an unreachable database is a 503 the browser app can retry, never "not found".
    db.location_pages.error = ServerSelectionTimeoutError("database unreachable")
    with pytest.raises(HTTPException) as unavailable:
        page_api(scope, "freelancer-app-developer", "delhi-india")
    assert unavailable.value.status_code == 503 and unavailable.value.headers == {"Retry-After": "120"}


def test_page_api_delivers_the_content_block_of_the_primary_url(site):
    scope = api_scope(site.db)
    site.db.content_blocks.rows.append({"path": "/freelancer-app-developer/delhi-india", "custom_intro_md": "Delhi app projects.", "custom_sections_md": "", "custom_faqs": []})
    payload, _ = page_api(scope, "freelance-app-developer", "delhi-india")
    assert payload["primary_path"] == "/freelancer-app-developer/delhi-india"
    assert payload["content_block"]["custom_intro_md"] == "Delhi app projects."


# ----------------------------------------------- 5. page data inside the HTML
def test_location_html_carries_the_page_data_so_the_browser_asks_nothing(site):
    path = "/freelancer-app-developer/gurgaon-india"
    boot = bootstrap_of(get(site, path).text)
    assert boot["live"] is True and boot["path"] == path
    assert boot["settings"]["business"]["rating"] == "5.0"
    page = boot["data"]["locationPage"]
    assert page["canonical"] == path and page["location"]["loc_slug"] == "gurgaon-india" and page["content"]["h1"]
    assert page["local_facts"]["sibling_services"] and page["local_facts"]["nearby"]
    assert "renderedBy" not in boot


def test_prerendered_pages_get_live_settings_and_page_data(site):
    response = get(site, "/whatsapp-marketing-freelancer")
    boot = bootstrap_of(response.text)
    assert response.status_code == 200
    assert boot["live"] is True and boot["renderedBy"] == "react"         # still hydrated: the markup is untouched
    assert boot["settings"] == {"seo": {"site_name": "Build-time name"}}  # what the markup was built with
    assert boot["liveSettings"]["business"]["reviews_count"] == "5"       # what the app applies after mounting
    assert [row["slug"] for row in boot["data"]["caseCards"]["items"]] == ["clinic-app", "crm-rollout"]
    without_script = re.sub(r"<script>window\.__RF_BOOTSTRAP__=.*?</script>", "", response.text, flags=re.S)
    assert without_script == re.sub(r"<script>window\.__RF_BOOTSTRAP__=.*?</script>", "", HUB_PAGE.replace("__PATH__", "/whatsapp-marketing-freelancer"), flags=re.S)


def test_work_index_carries_its_listing_and_filter_options(site):
    from portfolio import taxonomy
    boot = bootstrap_of(site.client.get("/work").text)
    assert boot["live"] is True
    assert boot["data"]["portfolio"]["items"] and boot["data"]["portfolio"]["pagination"]["page"] == 1
    assert boot["data"]["portfolioTaxonomy"] == taxonomy()               # no /api/portfolio/taxonomy request on load
    assert len(boot["data"]["portfolioTaxonomy"]["services"]) >= 5


def test_live_static_html_leaves_other_documents_alone():
    settings = {"seo": {"site_name": "Rajeev Freelancer"}}
    for document in ("<html><head></head><body><h1>Older build</h1></body></html>", "<script>window.__RF_BOOTSTRAP__=not json</script>", "<script>window.__RF_BOOTSTRAP__=[1]</script>"):
        assert public_seo.live_static_html(document, settings, path="/x", data={"a": 1}, content_block={"custom_intro_md": "Copy"}) == document
    # A page without the three regions keeps its markup and hydration; the block still travels in the data.
    plain = '<html><head></head><body><div id="root"><p>Page</p></div><script>window.__RF_BOOTSTRAP__={"path":"/x","data":{},"renderedBy":"react"}</script></body></html>'
    out = public_seo.live_static_html(plain, settings, path="/x", content_block={"custom_intro_md": "Copy"})
    assert bootstrap_of(out)["renderedBy"] == "react" and bootstrap_of(out)["data"]["contentBlock"]["custom_intro_md"] == "Copy"
    assert out.split("<script>")[0] == plain.split("<script>")[0]


# ------------------------------------------------------ 6. internal linking
def test_priority_services_come_first_everywhere():
    assert PRIORITY_SERVICE_SLUGS == tuple(SERVICE_ORDER[:3]) == tuple(path.strip("/") for path in PRIORITY_HUBS)
    assert set(SERVICE_ORDER) == {service["slug"] for service in LIVE_SERVICES}
    assert [service_rank(slug) for slug in ("freelance-app-developer", "freelancer-app-developer", "freelance-ai-consultant", "sms-marketing-freelancer")] == [0, 0, 2, 7]
    assert {slug.replace("freelance-", "freelancer-") for slug in sorted(SERVICE_MAP, key=service_rank)[:6]} == set(PRIORITY_SERVICE_SLUGS)
    links = public_seo.service_links()
    assert [href for _, href in links[:3]] == PRIORITY_HUBS
    assert [label for label, _ in links[:3]] == ["App Development", "Custom Software & CRM", "AI Automation"]
    assert len(links) == 8 and all(is_primary_path(href) for _, href in links)
    # "Other services in <city>" on every city page.
    siblings = local_facts("freelancer-seo-expert", "pune-india", path="/freelancer-seo-expert/pune-india")["sibling_services"]
    assert [row["slug"] for row in siblings[:3]] == list(PRIORITY_SERVICE_SLUGS)
    assert all(is_primary_path(row["path"]) for row in siblings)
    own = local_facts("freelancer-app-developer", "pune-india", path="/freelancer-app-developer/pune-india")["sibling_services"]
    assert [row["slug"] for row in own[:2]] == list(PRIORITY_SERVICE_SLUGS[1:])


def test_server_pages_link_priority_hubs_and_delhi_ncr_first(site):
    site.db.blog_posts.rows += [{"slug": "app-cost-guide", "title": "App cost guide", "excerpt": "What an app costs.", "body_md": "## Scope\n\nBody.", "published": True, "created_at": "2026-11-02"},
                                {"slug": "crm-checklist", "title": "CRM checklist", "excerpt": "Before you buy.", "body_md": "Body.", "published": True, "created_at": "2026-11-20"},
                                {"slug": "hidden-draft", "title": "Draft", "excerpt": "Draft.", "body_md": "Body.", "published": False}]
    for path in ("/freelancer-seo-expert/pune-india", "/blog/app-cost-guide", "/service-areas", "/this-page-does-not-exist"):
        document = site.client.get(path).text
        header = document.split("<header>")[1].split("</header>")[0]
        assert Links(header).hrefs[:6] == ["/", *PRIORITY_HUBS, "/services", "/delhi-ncr"], path
        footer = document.split("<footer>")[1].split("</footer>")[0]
        assert Links(footer).hrefs[:3] == PRIORITY_HUBS and "/delhi-ncr" in Links(footer).hrefs, path
        for retired in ('href="/fr"', "seo-expert/singapore"):
            assert retired not in header + footer, path
    article = site.client.get("/blog/app-cost-guide").text
    closing = article.split('class="rf-priority-links"')[1].split("</section>")[0]
    assert Links("<div" + closing).hrefs == [*PRIORITY_HUBS, "/delhi-ncr"]   # every article ends with the priority links
    assert 'href="/blog/crm-checklist"' in article and "hidden-draft" not in article
    # The article's "related" list travels in the page data: no /api/blog request on load.
    assert [row["slug"] for row in bootstrap_of(article)["data"]["blogPost"]["related"]] == ["crm-checklist"]


def test_city_page_lists_other_services_in_the_same_city(site):
    path = "/freelancer-seo-expert/gurgaon-india"
    body = get(site, path).text.split("<body>")[1]
    hrefs = [href for href in Links(body).hrefs if href.endswith("/gurgaon-india") and href != path]
    assert hrefs[:3] == [canonical_service_path(f"/{slug}/gurgaon-india") for slug in PRIORITY_SERVICE_SLUGS]
    assert len(hrefs) == 7 and len(set(hrefs)) == 7


# ------------------------------------------- 7. admin-written content blocks
BLOCK = {"custom_intro_md": "We build **booking apps** for clinics in Gurgaon.",
         "custom_sections_md": "## Recent Gurgaon work\n\nA clinic app with [case study](/case-studies/clinic-app).",
         "custom_faqs": [{"q": "Do you meet in Gurgaon?", "a": "Yes, at the Sector 44 office."}]}


def test_content_block_api_needs_an_admin_and_validates(site):
    client = site.client
    assert client.get("/api/admin/content-blocks").status_code == 401
    assert client.put("/api/admin/content-blocks/item", json={"path": "/delhi-ncr", **BLOCK}).status_code == 401
    bad = [({"path": "/about", **BLOCK}, 404),                                        # only hubs, /delhi-ncr and service/place pages
           ({"path": "/freelancer-app-developer/atlantis-nowhere", **BLOCK}, 404),   # no such page
           ({"path": "not a path!", **BLOCK}, 400),
           ({"path": "/delhi-ncr", "custom_intro_md": "Click [here](javascript:alert(1))"}, 400),
           ({"path": "/delhi-ncr", "custom_sections_md": "x" * 40_001}, 400),
           ({"path": "/delhi-ncr", "custom_intro_md": "x" * (MAX_INTRO + 1)}, 400),
           ({"path": "/delhi-ncr", "custom_faqs": [{"q": "Only a question?", "a": ""}]}, 400),
           ({"path": "/delhi-ncr", "custom_faqs": [{"q": f"Question {n}?", "a": "Answer."} for n in range(MAX_FAQS + 1)]}, 400)]
    for payload, status in bad:
        assert client.put("/api/admin/content-blocks/item", headers=ADMIN, json=payload).status_code == status, payload["path"]
    assert site.db.content_blocks.rows == []
    # Raw HTML is removed, Markdown is kept.
    saved = client.put("/api/admin/content-blocks/item", headers=ADMIN, json={"path": "/delhi-ncr", "custom_intro_md": "<b>Bold</b> and **Markdown**"}).json()
    assert saved["block"]["custom_intro_md"] == "Bold and **Markdown**"


def test_content_block_is_stored_once_at_the_primary_url(site):
    client = site.client
    # Entered with the other spelling, a full URL and a trailing slash.
    saved = client.put("/api/admin/content-blocks/item", headers=ADMIN, json={"path": "https://rajeevfreelancer.com/freelance-app-developer/gurgaon-india/?x=1", **BLOCK}).json()
    assert (saved["page"]["path"], saved["page"]["kind"], saved["page"]["indexable"]) == ("/freelancer-app-developer/gurgaon-india", "location", True)
    assert "Gurgaon" in saved["page"]["title"]
    hub = client.put("/api/admin/content-blocks/item", headers=ADMIN, json={"path": "/freelance-app-developer", **BLOCK}).json()
    assert hub["page"]["path"] == "/freelancer-app-developer" and hub["page"]["kind"] == "hub"
    assert [row["path"] for row in site.db.content_blocks.rows] == ["/freelancer-app-developer/gurgaon-india", "/freelancer-app-developer"]
    assert site.db.content_blocks.rows[0]["updated_by"] == "owner@example.com"
    listing = client.get("/api/admin/content-blocks", headers=ADMIN).json()
    assert [(row["path"], row["faqs"]) for row in listing["blocks"]] == [("/freelancer-app-developer", 1), ("/freelancer-app-developer/gurgaon-india", 1)]
    # Reading it back through either spelling opens the same block.
    item = client.get("/api/admin/content-blocks/item", headers=ADMIN, params={"path": "/freelance-app-developer/gurgaon-india"}).json()
    assert item["saved"] is True and item["block"]["custom_intro_md"] == BLOCK["custom_intro_md"]
    # The public endpoint (used only after client-side navigation) and removal.
    public = client.get("/api/content-block", params={"path": "/freelance-app-developer/gurgaon-india"})
    assert public.json()["block"]["custom_faqs"] == BLOCK["custom_faqs"] and public.headers["cache-control"] == "public, max-age=300"
    assert "updated_by" not in public.json()["block"]
    assert client.get("/api/content-block", params={"path": "/freelancer-seo-expert/pune-india"}).json() == {"block": None}
    # Saving an empty block removes it.
    emptied = client.put("/api/admin/content-blocks/item", headers=ADMIN, json={"path": "/freelancer-app-developer"}).json()
    assert emptied["deleted"] is True
    assert client.delete("/api/admin/content-blocks/item", headers=ADMIN, params={"path": "/freelancer-app-developer/gurgaon-india"}).json() == {"deleted": True}
    assert site.db.content_blocks.rows == [] and site.db.location_pages.writes == 0


def test_bulk_import_is_all_or_nothing(site):
    client = site.client
    good = [{"path": "/delhi-ncr", **BLOCK}, {"path": "/freelancer-software-developer/noida-india", "custom_intro_md": "CRM projects in Noida."}]
    rejected = client.put("/api/admin/content-blocks/bulk", headers=ADMIN, json={"blocks": [*good, {"path": "/freelancer-app-developer/atlantis-nowhere", **BLOCK}]})
    assert rejected.status_code == 404 and "Block 3" in rejected.json()["detail"]
    assert site.db.content_blocks.rows == []
    assert client.put("/api/admin/content-blocks/bulk", headers=ADMIN, json={"blocks": []}).status_code == 400
    saved = client.put("/api/admin/content-blocks/bulk", headers=ADMIN, json={"blocks": good}).json()
    assert saved == {"saved": ["/delhi-ncr", canonical_service_path("/freelancer-software-developer/noida-india")], "removed": []}


def test_content_block_is_rendered_in_the_city_page_html(site):
    path = "/freelancer-app-developer/gurgaon-india"
    before = get(site, path).text
    site.client.put("/api/admin/content-blocks/item", headers=ADMIN, json={"path": path, **BLOCK})
    response = get(site, path)
    document = response.text
    body = document.split("<body>")[1]
    assert "<strong>booking apps</strong>" in body and 'href="/case-studies/clinic-app"' in body
    # Order on the page: stored introduction, admin introduction, ..., admin sections, questions (admin's first).
    positions = [body.index(marker) for marker in ("Fallback introduction for Gurgaon.", 'data-rf-block="intro"', "What the service covers",
                                                   'data-rf-block="sections"', "Do you meet in Gurgaon?", "Stored question?")]
    assert positions == sorted(positions)
    schema = json.loads(re.search(r'<script[^>]*type="application/ld\+json"[^>]*>(.*?)</script>', document, re.S)[1])
    faq = next(node for node in schema["@graph"] if node["@type"] == "FAQPage")
    assert [q["name"] for q in faq["mainEntity"]] == ["Do you meet in Gurgaon?", "Stored question?"]
    assert bootstrap_of(document)["data"]["locationPage"]["content_block"]["custom_sections_md"] == BLOCK["custom_sections_md"]
    # The page's own title, description, robots and canonical are untouched.
    was, now = ParsedPage(before), ParsedPage(document)
    assert (was.titles, was.meta["description"], was.meta["robots"], was.canonicals) == (now.titles, now.meta["description"], now.meta["robots"], now.canonicals)
    assert site.db.location_pages.writes == 0
    # Other pages are not affected.
    assert "booking apps" not in get(site, "/freelancer-app-developer/delhi-india").text


def test_content_block_is_rendered_in_hub_and_delhi_ncr_html(site):
    for path in ("/freelancer-app-developer", "/delhi-ncr"):
        untouched = get(site, path).text
        assert bootstrap_of(untouched)["renderedBy"] == "react" and "contentBlock" not in bootstrap_of(untouched)["data"]
        site.client.put("/api/admin/content-blocks/item", headers=ADMIN, json={"path": path, **BLOCK})
        document = get(site, path).text
        body = document.split("<body>")[1]
        assert '<div data-rf-content-intro="true"><section class="rf-content-intro"' in body and "<strong>booking apps</strong>" in body
        assert '<div data-rf-content-sections="true"><section class="rf-content-sections"' in body and "Recent Gurgaon work" in body
        assert '<div data-rf-content-faqs="true"><section class="rf-content-faqs"' in body and "Do you meet in Gurgaon?" in body
        positions = [body.index(marker) for marker in ("rf-content-intro", "Build-time copy.", "rf-content-sections", "rf-content-faqs")]
        assert positions == sorted(positions)
        boot = bootstrap_of(document)
        assert boot["data"]["contentBlock"]["custom_faqs"] == BLOCK["custom_faqs"]
        assert "renderedBy" not in boot                                    # changed markup is mounted, not hydrated
        faq_nodes = [json.loads(text) for text in re.findall(r'<script type="application/ld\+json">(.*?)</script>', document, re.S)]
        faq_nodes = [node for node in faq_nodes if node.get("@type") == "FAQPage"]
        assert len(faq_nodes) == 1                                         # merged into the page's own FAQ schema
        assert [q["name"] for q in faq_nodes[0]["mainEntity"]] == ["Do you meet in Gurgaon?", "Build question?"]
        assert '<meta name="robots" content="index, follow"/>' in document and "<h1>Freelance app developer</h1>" in document
    # The twin hub address still moves to the primary hub, where the block is.
    assert get(site, "/freelance-app-developer").headers["location"] == "/freelancer-app-developer"
