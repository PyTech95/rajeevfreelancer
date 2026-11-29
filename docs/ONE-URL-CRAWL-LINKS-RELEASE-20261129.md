# Release 2026-11-29 — one URL per page, less crawl waste, links that follow the business, page copy from the admin

Branch: `seo-crawl-links-content-20261129` (on top of `seo-indexing-favicon-fix-20261109` @ 873aa21, which is still
waiting to be deployed; this branch contains it).
Tests: `backend/tests` 301 passed, 3 skipped · `npm run build` (274 static pages) · `npm run check:seo` PASS ·
`npm run check:urls` PASS (browser and server agree on the primary URL of all 70,945 hub and service/place URLs).

Developer to-do items 2–8. **Not deployed.** No database migration; nothing in the database is rewritten.

**What stays exactly as it is:** every page keeps its address, title, meta description, H1, robots tag, canonical
and its stored copy. Compared before/after for all 273 prerendered pages and for a sweep of 350 service/place URLs
through the real application: 0 differences on pages that stay pages. What changes is what the *other* address of a
page answers, plus the menu, footer and link blocks described in 2.5.

---

## 1. What was wrong (Search Console, 29 Nov 2026)

| # | Problem | Evidence |
|---|---------|----------|
| 2 | Every place existed under two addresses (`/freelance-<service>/<place>` and `/freelancer-<service>/<place>`). One was the page; the other was a second copy or a `noindex` page without canonical, and hubs, country pages and "popular searches" linked to a mix of both. | 1,505 "Excluded by noindex" (rising), 461 "Alternate page with proper canonical", 66 + 58 duplicates. `/locations/bulgaria` linked to `/freelance-software-developer/sofia-bulgaria` (noindex) instead of `/freelancer-software-developer/sofia-bulgaria` (the page). |
| 3 | Old NCR locality addresses that have no page answered 404 and were still crawled. | 159 "Not found (404)" pages; 10% of all Googlebot requests ended in 404. |
| 4 | When the page API was slow or failed, the browser app showed its "not found" view, which carries `noindex`, on a real page. | "noindex" validation failed on 7 Nov. |
| 5 | Every page load cost several requests: the HTML, then `/api/settings`, `/api/geo` and the page data again (`/api/page/…`). | 39% of Googlebot requests were JSON; average response 608 ms. |
| 6 | The sitewide links pushed SEO, marketing, `/fr` and one Singapore SEO page; the app, software and AI hubs were not among the ten most-linked pages. | Links report: `/fr` 8,806, `/freelancer-seo-expert/singapore-singapore` 8,708. |
| 7 | Unique copy for a hub or a city page needed a code change and a deployment. | — |
| 8 | `/free-quote` showed a hard-coded "4.9/5" and told every visitor "I came from your ad". | Live page. |

---

## 2. What changed

### 2.1 One URL per page (item 2)

- **One rule, in one place:** `backend/live_service_catalog.py` → `canonical_service_path()` (and the same rule for the
  browser in `frontend/src/seo/canonicalPath.js`). For a hub or a (service, place) pair it returns the primary URL:
  1. an address recorded in the Search Console evidence (`canonical-path-map.json`) keeps that address;
  2. the 63 old NCR locality slugs keep the `/freelance-…` spelling, the only one Google has seen;
  3. everything else uses `/freelancer-…`.

  Of the 30,384 pairs with two spellings, 29,779 are primary under `/freelancer-…` and 605 under `/freelance-…`
  (227 on Search Console evidence, 378 old locality pairs). For the original catalog this is the address the
  canonical tag already pointed to; 126 pairs where both spellings pointed to themselves now use `/freelancer-…`.
  Newer and additional places are at `/freelancer-…`, where their published pages already are.
- **The other spelling answers 301** to the primary (query string kept, `Cache-Control: public, max-age=86400`),
  for place pages and for the six service hubs (`/freelance-app-developer` → `/freelancer-app-developer`).
  Before: a second 200 page (index or noindex), or a 404 for the additional places.
- **New** `backend/location_resolver.py` — one decision for the HTML route, the JSON API and the sitemap:
  the page at its primary URL, a 301, or a 404. The primary URL keeps serving its own page. Only when that page is a
  noindex draft and the published page of the pair was saved under the other spelling (older records) is that page
  served at the primary URL, so merging the two never turns a published page into "noindex". A record saved under
  a redirected spelling stays in the database untouched. Reading never writes.
- **Every link generator** uses the rule: header, footer, hubs, city grids, popular searches, country pages,
  breadcrumbs, "nearby places", "other services", schema URLs. Audit of 27 page types: 3,453 distinct hub/place
  links, all 200, none to a redirecting address.
- **Sitemaps list primaries only**, and only pages that are served `index, follow` (same resolver).

### 2.2 Old NCR locality addresses and 404s (item 3)

- `/<service>/<slug>` without a page whose slug ends in `-delhi`, `-gurgaon`, `-noida`, `-ghaziabad` or
  `-faridabad` (plus `noida-extension` → Noida, `greater-noida-west` → Greater Noida) answers **301** to
  `<locality>-india` when that page exists and is published (`vasant-kunj-india`, `janakpuri-india`, …), otherwise to
  the city page (`…/sector-62-noida` → `…/noida-india`). The redirect goes straight to the primary URL (one hop).
- An existing page is never redirected (`/freelance-seo-expert/hauz-khas-delhi` answers as before).
- Every other unknown address stays a real HTTP 404 with `noindex`.
- `/api/page/<service>/<place>` answers either spelling (and an old locality slug) with the page of the primary
  URL instead of 404.
- **New** `scripts/googlebot_404_report.py` for item 3(b): reads the nginx access log and lists what Googlebot
  requested, the 404 patterns, and what this release does with each. See section 5.

### 2.3 A real page is never "not found" (item 4)

- Server: a database error on a service/place page answers **503 with `Retry-After: 120`**, never 404 or noindex.
  A published page is always `index, follow` with a self canonical (tests).
- Browser app: the page data comes with the HTML, so there is no API call that could fail. After client-side
  navigation, only an API 404 shows the not-found view; any other failure shows a "Try again" view without a robots
  tag (`LocationPage.jsx`, `BlogPost.jsx`, new `components/LoadError.jsx`).
- Server-rendered pages carried every head tag twice after the app started (two titles, two robots tags, two
  canonicals, two FAQ schemas); two robots tags that disagree are read as noindex. New `components/HeadHandover.jsx`
  removes the served copies once the app's own tags are in place.

### 2.4 One request per page (item 5)

Requests the browser (and Googlebot's renderer) makes when a page is opened, measured in Chrome against the base
branch and this branch on the same data:

| Page | API requests before | after | HTML before | after |
|---|---|---|---|---|
| City page (`/freelancer-app-developer/gurgaon-india`) | 3 (`/api/page/…`, `/api/geo`, `/api/settings`) | 0 | 25.8 KB | 26.9 KB |
| Service hub | 4 | 0 | 305 KB | 209 KB |
| `/delhi-ncr` | 2 | 0 | 230 KB | 135 KB |
| Home | 3 | 0 | 227 KB | 120 KB |
| `/locations` · a country page | 3 | 0 | 332 KB · 186 KB | 235 KB · 90 KB |
| `/free-quote` | 2 | 0 | 166 KB | 70 KB |
| Blog post · case study · project | 3 · 4 · 3 | 0 | — | — |
| `/blog`, `/case-studies`, `/work`, `/service-areas` | 3 · 3 · 4 · 3 | 0 | — | — |
| `/pricing` | 4 | 2 (visitor's country and exchange rates) | 159 KB | 62 KB |

- The server puts the page data and the current site settings into the HTML (`window.__RF_BOOTSTRAP__`, flag `live`);
  the app uses them and asks the API only after client-side navigation.
- Prerendered pages (hubs, `/delhi-ncr`, country pages, …) no longer carry the whole location catalog (~97 KB) in
  every page; the hub pages get their case-study cards from the server.
- The visitor-country lookup (`/api/geo`, a third-party IP lookup on the server) starts at the first interaction,
  not at page load.
- HTML and JSON are compressed by the application (`GZipMiddleware`): a hub is 22 KB on the wire, a city page 7 KB.
- `/sitemap.xml` and its 16 children are built once and kept for 5 minutes (`SITEMAP_CACHE_SECONDS`, default 300).
  Before, each of the 17 requests scanned all ~40,000 page records. A page published in the admin therefore
  appears in the sitemap within five minutes instead of at once.
- `/api/page` answers with `Cache-Control: public, max-age=300`. Startup creates the `location_pages.canonical`
  index if it is missing (every page lookup matches on key or canonical).

The 300 ms target is a production figure (Search Console → Settings → Crawl stats). Locally the application answers a
city page in about 4 ms on an in-memory database, so the remaining time is database and network; measure after
deployment (section 4).

### 2.5 Internal links (item 6)

- Header, mobile menu, footer and every "services" list: **App Development, Custom Software & CRM, AI Automation**
  first, then Website Development, SEO, Digital Marketing, WhatsApp Marketing, SMS Marketing.
- `/delhi-ncr` is linked from every page: the services menu, the footer block "Delhi NCR" (with the app, software
  and AI pages of Gurgaon, Delhi and Noida), the server-rendered header and footer, `/free-quote` and the language
  pages.
- The sitewide links to `/freelancer-seo-expert/singapore-singapore` and `/fr` are gone from the template. The
  Singapore page is still linked from the SEO hub and its country page; the language switcher is on the home page.
- Every city page lists **"Other services in <city>"** (all seven, app/software/AI first, each at its primary URL);
  NCR city pages also link to `/delhi-ncr`.
- Every blog post ends with links to the three priority hubs and `/delhi-ncr`, and shows three more posts; a case
  study links to two more case studies.

### 2.6 Page copy from the admin (item 7)

- **New** collection `content_blocks` (one document per primary URL) with `custom_intro_md`, `custom_sections_md`,
  `custom_faqs` (`[{q, a}]`), for the 8 service hubs, `/delhi-ncr` and any service/place page.
- Rendered **in the server HTML** and in the app: introduction under the page introduction, sections above the FAQ,
  questions first in the FAQ and in the FAQ schema. Title, description, canonical and the stored page are not touched.
- **Admin → "Page content (hubs, Delhi NCR and city pages)"**: paste a page address (any spelling or a full URL; it is
  resolved to the primary URL), write Markdown, "Save and publish". Live immediately, no build, no deployment.
  "Import several pages" takes JSON (section 6). Raw HTML is removed; script content is refused.
- API: `GET/PUT/DELETE /api/admin/content-blocks/item`, `GET /api/admin/content-blocks`,
  `PUT /api/admin/content-blocks/bulk` (all-or-nothing), public `GET /api/content-block?path=`.
- No copy is published by this release. The drafts for the hubs and NCR pages wait for Rajeev's approval.

### 2.7 `/free-quote` (item 8)

- The rating tile reads the Google rating from Admin → Site settings and is hidden unless the rating is marked as
  checked. It shows "5.0/5 · Google rating" today. The label was "client rating".
- WhatsApp opening line: "Hi Rajeev, I'd like a free quote for a website / a mobile app / digital marketing and SEO /
  my project." An ad is mentioned only for a visit with an ad click ID or a paid `utm_medium`
  ("I saw your Google ad and …").
- The code's fallback review count (13, from 9 Nov) and the build-time snapshot now match the admin value (5.0 from
  5 reviews, checked 29 Nov), so the prerendered HTML of home, hubs and `/contact` shows the same figure.

---

## 3. Deploy (developer)

Same procedure as `deploy/DEPLOY.md`: keep MongoDB, `.env`, uploads and the admin account. No new Python or npm
packages. Deploy backend and frontend build together.

```bash
# 0. backup code + nginx config + mongodump as usual

# 1. code
git fetch && git checkout seo-crawl-links-content-20261129
#    new files: backend/location_resolver.py backend/content_blocks.py scripts/googlebot_404_report.py
#    frontend/src/components/{ContentBlock,HeadHandover,LoadError,Markdown}.jsx frontend/src/lib/{firstInteraction,quotePrefill}.js
#    frontend/src/pages/admin/ContentBlocks.jsx frontend/scripts/test-{primary-urls,free-quote}.mjs

# 2. backend
cd backend && source ../venv/bin/activate && python -m pytest -q tests/        # 301 passed, 3 skipped

# 3. frontend (Node 20+, python3). Keep the old hashed files: pages cached by Google still ask for them.
cd ../frontend && cp -r build/static /tmp/static-before 2>/dev/null
npm ci --legacy-peer-deps && npm run build && npm run check:seo && npm run check:urls
cp -rn /tmp/static-before/. build/static/ 2>/dev/null                          # old JS/CSS stay reachable for a few weeks

# 4. restart the backend service (creates the content_blocks collection index and, if missing, location_pages.canonical)
sudo systemctl restart <rajeev-backend.service>
```

nginx: no change needed. Optional: `SITEMAP_CACHE_SECONDS=300` in the backend `.env` (that is the default; `0`
rebuilds the sitemap on every request).

## 4. Acceptance

```bash
D=https://rajeevfreelancer.com
# one URL per page: the other spelling moves, the page is index + self canonical
curl -sI $D/freelance-software-developer/sofia-bulgaria | grep -i '^HTTP\|^location'    # 301 → /freelancer-software-developer/sofia-bulgaria
curl -sI "$D/freelance-app-developer/gurgaon-india?utm_source=x" | grep -i '^location'   # …/freelancer-app-developer/gurgaon-india?utm_source=x
curl -sI $D/freelancer-app-developer/noida-india | grep -i '^HTTP\|^location'            # 301 → /freelance-app-developer/noida-india (Search Console evidence)
curl -sI $D/freelance-app-developer | grep -i '^HTTP\|^location'                         # 301 → /freelancer-app-developer
curl -s $D/freelancer-software-developer/sofia-bulgaria | grep -o '<meta[^>]*name="robots"[^>]*>\|<link[^>]*rel="canonical"[^>]*>'
curl -s $D/locations/bulgaria | grep -o 'href="/freelance[a-z-]*/sofia-bulgaria"' | sort -u   # only /freelancer-… addresses
# titles unchanged
curl -s $D/freelancer-seo-expert/pune-india | grep -o '<title[^>]*>[^<]*'
# old NCR locality addresses
curl -sI $D/freelancer-software-developer/sector-62-noida | grep -i '^HTTP\|^location'   # 301 → …/noida-india
curl -sI $D/freelance-app-developer/vasant-kunj-delhi | grep -i '^HTTP\|^location'       # 301 → /freelancer-app-developer/vasant-kunj-india
curl -sI $D/freelance-seo-expert/hauz-khas-delhi | grep '^HTTP'                          # 200 (existing page, not redirected)
curl -sI $D/freelancer-seo-expert/atlantis-nowhere | grep '^HTTP'                        # 404
# page data inside the HTML, compressed
curl -s $D/freelancer-app-developer/gurgaon-india | grep -c '"live": *true'              # 1
curl -s -H 'Accept-Encoding: gzip' -o /dev/null -w '%{size_download} bytes, %{time_starttransfer}s\n' $D/freelancer-app-developer
# sitemap: no address that redirects (prints nothing when correct)
for u in $(curl -s $D/sitemaps/places-base-freelancer-app-developer.xml | grep -o '<loc>[^<]*' | cut -c6- | head -60); do
  c=$(curl -s -o /dev/null -w '%{http_code}' "$u"); [ "$c" = 200 ] || echo "$c $u"; done
# links
curl -s $D/about | grep -c 'href="/delhi-ncr"'                                           # ≥ 1
curl -s $D/about | grep -c 'href="/fr"\|singapore-singapore'                             # 0
# free quote
curl -s $D/free-quote | grep -c 'came from your ad'                                      # 0
# response time before/after (run a few times; the target is under 0.3 s)
for p in /freelancer-app-developer/gurgaon-india /freelancer-app-developer /delhi-ncr; do
  curl -s -o /dev/null -w "%{time_starttransfer}s $p\n" $D$p; done
```

In a browser: open DevTools → Network → Fetch/XHR and load a city page, a hub and `/delhi-ncr`: no request to
`/api/…`. Open `/admin` → "Page content", open `/delhi-ncr`, save a test introduction, view the page source, remove it.

## 5. After deployment

1. **Googlebot 404s (item 3b)**, on the server, before and one week after:
   ```bash
   sudo zcat -f /var/log/nginx/access.log* | python3 scripts/googlebot_404_report.py - --days 7
   ```
   It prints the share of 404 and of `/api/page` requests and the 404 patterns with examples. Patterns marked
   "still 404" that are not old WordPress files are the ones to look at (a missing image a page still references,
   an address worth a redirect). Send the output to Rajeev.
2. **Search Console:** the sitemap index stays `/sitemap.xml`. In Page indexing, start validation for
   "Excluded by 'noindex' tag", "Alternate page with proper canonical" and "Not found (404)" a few days after
   deployment. These rows move to "Page with redirect" and shrink over weeks; "Page with redirect" will grow, which
   is the intended result.
3. **IndexNow:** `python3 scripts/indexnow_submit_sitemaps.py` (still open from the 9 Nov release) now submits
   primary URLs only.

## 6. Page copy: format for "Import several pages"

```json
[
  {"path": "/freelancer-app-developer",
   "custom_intro_md": "Two or three sentences that only this page has.",
   "custom_sections_md": "## A heading\n\nText, **bold**, a [link](/pricing).\n\n- a list item",
   "custom_faqs": [{"q": "A question?", "a": "Its answer."}]},
  {"path": "/freelancer-app-developer/gurgaon-india", "custom_intro_md": "…"},
  {"path": "/delhi-ncr", "custom_sections_md": "## …"}
]
```

Limits: introduction 6,000 characters, sections 40,000, 12 questions. Nothing is saved unless every entry is valid.
Saving an entry with all three fields empty removes the copy of that page.

## 7. Decisions for Rajeev

1. **218 old locality pages** (63 NCR localities such as `/freelance-seo-expert/hauz-khas-delhi`) are existing
   pages and are left as they are: 200 with `noindex` unless they were approved in Admin → SEO tools. They keep
   appearing under "Excluded by noindex". Either approve the ones worth having, or decide to redirect them to the
   locality's `-india` page (15 localities have one) or the city page.
2. **`/free-quote` testimonials:** three testimonials with stock photos are shown to every visitor, while the rest of
   the site hides testimonials until "testimonials verified" is ticked. Replace them with the real Google reviews or
   hide them.
3. **Google reviews in the code:** the built-in list has seven reviews copied on 9 Nov; the listing shows five now.
   Check which are still public and update the list in Admin → Site settings.
4. **Admin password:** commit messages on the old `main` branch contain the admin login in plain text. Change the
   password if it is still that one.

## 8. Rollback

`git checkout seo-indexing-favicon-fix-20261109` (or `main`) + the previous `frontend/build`; restart the service.
The database was not changed: the new `content_blocks` collection and the `location_pages.canonical` index can stay.
Browsers remember a 301 for one day.

## 9. Files

- Backend: `live_service_catalog.py` (the rule), **`location_resolver.py`**, **`content_blocks.py`**,
  `public_seo.py` (301s, 503, embedded data, links, blocks, sitemap cache), `server.py` (page API, routers, gzip,
  indexes), `location_facts.py` (order of "other services").
- Frontend: `seo/canonicalPath.js`, `seo/bootstrap.js`, `context/SettingsContext.jsx`, `index.js`, `data/site.js`,
  `components/{Nav,Footer}.jsx`, **`components/{ContentBlock,HeadHandover,LoadError,Markdown}.jsx`**,
  **`lib/{firstInteraction,quotePrefill}.js`**, `hooks/useOfferRegion.js`, the page components,
  **`pages/admin/ContentBlocks.jsx`**, `ssr/entry-server.jsx`, `seo/live-site-settings.json`.
- Tests and checks: **`backend/tests/test_release_20261129.py`** (31 tests), **`frontend/scripts/test-primary-urls.mjs`**,
  **`frontend/scripts/test-free-quote.mjs`** (`npm run check:urls`), **`scripts/googlebot_404_report.py`**;
  `test_world_expansion.py`, `test_startup_url_preservation.py`, `test_release_20261109.py` updated for the new policy.
- Not run here: `scripts/check_gsc_routes.py` needs the private Search Console export
  (`docs/gsc-active-url-inventory.json`), which is not in the repository. `scripts/check_expansion_preservation.py`
  compares with the 26 Oct snapshot and already fails on the base branch (the 9 Nov release changed those pages).
