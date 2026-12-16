"""Checks for the 4 Dec 2026 release (developer to-do item 12 and decision 2).

  (a) old NCR locality pages: real parent city in title/H1/description, no
      reviewer notes in the public copy, Delhi NCR wording instead of "remote"
  (b) an unreviewed old locality draft whose newer <locality>-india page is
      published answers 301 to that page; reviewed locality pages stay
  (c) old locality addresses without a page keep the PR #1 redirect rule
  (d) Organization / Person entity: trimmed name, priority services in
      knowsAbout, Delhi NCR in areaServed, the Maps listing in sameAs
  (e) llms.txt lists the priority services and Delhi NCR first
  (f) the Noida app/software pages that rank keep their /freelance- address
"""
import json
import re

import pytest

from data import CITY_MAP, SERVICES
from gsc_route_policy import LOCATION_ALIASES
from live_service_catalog import canonical_service_path
from location_resolver import ncr_locality_india_place
from new_market_content import build_new_market_content, ncr_parent_city
from test_release_20261129 import ADMIN, ORIGIN, SERVICE_MAP, get, make_site, page_record
from test_seo_edgecases import ParsedPage

REVIEWER_NOTES = ("legacy location spelling", "Remote service delivery does not imply", "Do not infer a local office",
                  "before publishing", "editorial confirmation", "confirm the client")
NEW_INDIA_PLACES = {slug: loc for slug, loc in CITY_MAP.items() if loc.get("is_new_location") and loc.get("country_slug") == "india"}


@pytest.fixture
def site(tmp_path):
    return make_site(tmp_path)


def graph_of(document):
    scripts = re.findall(r'<script[^>]*type="application/ld\+json"[^>]*>(.*?)</script>', document, re.S)
    nodes = []
    for raw in scripts:
        data = json.loads(raw)
        nodes += data.get("@graph", [data]) if isinstance(data, dict) else data
    return nodes


# ------------------------------------------------------------------ (a)
def test_locality_pages_name_their_real_city_and_hide_reviewer_notes():
    app = SERVICE_MAP["freelance-app-developer"]
    expectations = {"sector-18-noida": "Noida", "ballabgarh-faridabad": "Faridabad", "dlf-phase-3-gurgaon": "Gurugram",
                    "hauz-khas-delhi": "Delhi", "raj-nagar-ghaziabad": "Ghaziabad", "noida-extension": "Greater Noida"}
    for slug, parent in expectations.items():
        loc = LOCATION_ALIASES.get(slug)
        if loc is None:
            continue
        content = build_new_market_content(app, loc)
        assert ncr_parent_city(loc) == parent, slug
        assert content["title"].startswith(f"Freelance App Developer in {loc['city']}, {parent}"), content["title"]
        assert content["h1"] == f"Freelance App Developer in {loc['city']}, {parent}"
        assert "Remote Services by Rajeev" not in content["title"] and "works remotely" not in " ".join(content["intro"])
        assert "Gurugram" in content["intro"][0] and "Delhi NCR" in content["intro"][0]
        assert "In-person meetings" in content["faqs"][0]["a"]
        assert len(content["meta_description"]) <= 158 and parent in content["meta_description"]
    # ", Delhi" is never forced onto a locality of another city.
    for service in SERVICES:
        for slug, loc in LOCATION_ALIASES.items():
            content = build_new_market_content(service, loc)
            if loc.get("parent_city") not in (None, "Delhi"):
                assert ", Delhi" not in content["title"] and ", Delhi" not in content["h1"], (service["slug"], slug)
            text = json.dumps(content)
            assert not any(note in text for note in REVIEWER_NOTES), (service["slug"], slug)


def test_newer_india_localities_and_city_aliases_use_the_same_wording():
    seo = SERVICE_MAP["freelance-seo-expert"]
    patparganj = build_new_market_content(seo, CITY_MAP["patparganj-india"])
    assert patparganj["title"] == "Freelance SEO Expert in Patparganj, Delhi | Rajeev Freelancer"
    assert patparganj["local_context"].startswith("Patparganj is a locality in Delhi, part of Delhi NCR, India.")
    assert "I.P." not in patparganj["local_context"] and "directory" not in patparganj["local_context"]
    greater_noida = build_new_market_content(seo, LOCATION_ALIASES["greater-noida"])
    assert greater_noida["title"] == "Freelance SEO Expert in Greater Noida | Rajeev Freelancer"   # no "Greater Noida, Greater Noida"
    assert "Greater Noida, Greater Noida" not in json.dumps(greater_noida)
    for service in SERVICES:
        for loc in NEW_INDIA_PLACES.values():
            text = json.dumps(build_new_market_content(service, loc))
            assert not any(note in text for note in REVIEWER_NOTES), loc["loc_slug"]


def test_world_market_pages_keep_their_previous_template():
    seo = SERVICE_MAP["freelance-seo-expert"]
    washington = build_new_market_content(seo, CITY_MAP["washington-usa"])
    assert washington["title"] == "Freelance SEO Expert for Washington | Remote Services by Rajeev"
    assert "works remotely from India" in washington["intro"][0]
    # The world-expansion catalog (boroughs with a parent city) is untouched as well.
    expansion = {"city": "Camden", "country": "United Kingdom", "country_slug": "united-kingdom", "loc_slug": "camden-united-kingdom",
                 "parent_city": "London", "location_type": "locality", "timezone": "Europe/London"}
    camden = build_new_market_content(seo, expansion, world_expansion=True)
    assert camden["title"] == "Freelance SEO Expert for Camden, London | Remote Services by Rajeev"


def test_the_served_locality_page_prints_no_planning_notes(site):
    # The server HTML used to print location.local_context and planning_notes below the copy.
    response = get(site, "/freelance-seo-expert/sector-18-noida")
    assert response.status_code == 200
    page = ParsedPage(response.text)
    assert not any(note in response.text for note in REVIEWER_NOTES)
    assert "Location and delivery planning" not in response.text and "Location reference" not in response.text
    assert page.meta["robots"][0].startswith("noindex")   # still a draft until approved in the admin
    # A world market page keeps its geographic reference link, without the notes.
    world = get(site, "/freelancer-seo-expert/washington-usa").text
    assert "geographic source" in world and not any(note in world for note in REVIEWER_NOTES)


# ------------------------------------------------------------------ (b)
def test_unreviewed_locality_draft_redirects_to_its_published_india_page(site):
    assert ncr_locality_india_place("dwarka-delhi") == "dwarka-india"
    assert ncr_locality_india_place("noida-extension") is None and ncr_locality_india_place("mumbai-india") is None
    # Dwarka and Vasant Kunj have published <locality>-india catalog pages.
    for service_slug in ("freelance-seo-expert", "freelance-app-developer", "freelance-digital-marketing-consultant"):
        for locality in ("dwarka-delhi", "vasant-kunj-delhi"):
            path = f"/{service_slug}/{locality}"
            response = get(site, path + "?utm_source=old")
            target = canonical_service_path(f"/{service_slug.replace('freelance-', 'freelancer-')}/{locality.replace('-delhi', '-india')}")
            assert response.status_code == 301 and response.headers["location"] == target + "?utm_source=old", path
            landing = get(site, target)
            assert landing.status_code == 200 and ParsedPage(landing.text).meta["robots"][0].startswith("index, follow"), target
    assert site.db.location_pages.writes == 0


def test_reviewed_locality_pages_and_localities_without_an_india_page_are_kept(site):
    # Approved in the admin: the page stays at its own address even though dwarka-india exists.
    site.db.location_pages.rows.append(page_record("/freelance-seo-expert/dwarka-delhi", seo_reviewed=True, is_new_location=True))
    response = get(site, "/freelance-seo-expert/dwarka-delhi")
    assert response.status_code == 200
    assert ParsedPage(response.text).meta["robots"][0].startswith("index, follow")
    # No <locality>-india page: the draft keeps answering 200 noindex (decision 1).
    assert "hauz-khas-india" not in CITY_MAP
    response = get(site, "/freelance-app-developer/hauz-khas-delhi")
    assert response.status_code == 200 and ParsedPage(response.text).meta["robots"][0].startswith("noindex")
    # A newer page that is itself still a draft is no destination.
    assert CITY_MAP["patparganj-india"].get("is_new_location") is True
    draft = get(site, "/freelance-seo-expert/patparganj-delhi")
    assert draft.status_code == 301 and draft.headers["location"] == "/freelancer-seo-expert/delhi-india"  # no old page: PR #1 city rule


# ------------------------------------------------------------------ (c)
def test_old_locality_addresses_that_had_impressions_now_redirect(site):
    cases = {"/freelance-ai-consultant/sector-62-noida": "/freelancer-ai-consultant/noida-india",
             "/freelance-website-developer/greater-kailash-delhi": canonical_service_path("/freelancer-website-developer/delhi-india")}
    for path, expected in cases.items():
        response = get(site, path)
        assert response.status_code == 301, path
        assert response.headers["location"] in (expected, canonical_service_path(expected)), (path, response.headers["location"])


# ------------------------------------------------------------------ (d)
def test_entity_schema_names_delhi_ncr_the_priority_services_and_the_maps_listing(site):
    site.settings["business"].update({"founder_name": "Rajeev ", "google_profile_url": "https://share.google/ddhGdf8R7JkjaWji3",
                                      "google_maps_url": "https://maps.google.com/maps?cid=10332082874224753124",
                                      "profile_links": "https://clutch.co/profile/rajeev-freelancer\nnot-a-url"})
    site.settings["social"] = {"linkedin": "https://www.linkedin.com/in/rajeev90"}
    nodes = graph_of(get(site, "/freelancer-seo-expert/pune-india").text)
    org = next(n for n in nodes if n.get("@type") == "Organization")
    person = next(n for n in nodes if n.get("@type") == "Person")
    assert person["name"] == "Rajeev"
    assert {"Mobile App Development", "Android and iOS Apps", "Custom Software Development", "CRM Development"} <= set(person["knowsAbout"])
    assert person["address"]["addressLocality"] == "Gurugram"
    names = {a["name"] for a in org["areaServed"] if isinstance(a, dict)}
    assert {"Delhi", "Gurugram", "Noida", "Greater Noida", "Faridabad", "Ghaziabad"} <= names and "Worldwide" in org["areaServed"]
    assert "https://maps.google.com/maps?cid=10332082874224753124" in org["sameAs"]
    assert "https://clutch.co/profile/rajeev-freelancer" in org["sameAs"] and "not-a-url" not in json.dumps(org)
    assert "https://www.linkedin.com/in/rajeev90" in org["sameAs"] and "https://www.linkedin.com/in/rajeev90" in person["sameAs"]
    assert len(org["sameAs"]) == len(set(org["sameAs"]))


def test_frontend_entity_facts_match_the_backend():
    from pathlib import Path
    import public_seo
    js = (Path(__file__).resolve().parents[2] / "frontend/src/lib/siteConfig.js").read_text()
    for term in public_seo.PERSON_KNOWS_ABOUT:
        assert f'"{term}"' in js, term
    for city in ("Delhi", "Gurugram", "Noida", "Greater Noida", "Faridabad", "Ghaziabad"):
        assert f'"{city}"' in js
    assert 'addressLocality: "Gurugram"' in js and "google_maps_url" in js


# ------------------------------------------------------------------ (e)
def test_llms_txt_puts_priority_services_and_delhi_ncr_first(site):
    text = get(site, "/llms.txt").text
    headings = [line for line in text.splitlines() if line.startswith("## ")]
    assert headings[:4] == ["## Contact", "## Public information", "## App, software and AI automation (priority services)", "## Delhi NCR"]
    priority = text.split("## App, software and AI automation (priority services)")[1].split("## Delhi NCR")[0]
    assert "/freelancer-app-developer)" in priority and "/freelancer-software-developer)" in priority and "/freelancer-ai-consultant)" in priority
    ncr = text.split("## Delhi NCR")[1].split("## Other service guides")[0]
    assert f"{ORIGIN}/delhi-ncr" in ncr and "gurgaon-india" in ncr and "noida-india" in ncr
    assert text.index("## Other service guides") < text.index("## Discovery")


# ------------------------------------------------------------------ (f)
def test_ranking_noida_pages_keep_their_address():
    for service in ("app-developer", "software-developer"):
        assert canonical_service_path(f"/freelancer-{service}/noida-india") == f"/freelance-{service}/noida-india"
        assert canonical_service_path(f"/freelance-{service}/noida-india") == f"/freelance-{service}/noida-india"
