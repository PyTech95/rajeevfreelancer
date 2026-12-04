# Release 2026-12-04 — old NCR locality pages, entity schema, llms.txt, /free-quote reviews, deploy tooling

Branch: `release-20261204` = `seo-crawl-links-content-20261129` (PR #1, which contains the 9 Nov release) + the
fixes below (developer to-do item 12 and decision 2 of 3 Dec) + `deploy/deploy.sh`, CI and the deploy workflow.
Tests: `backend/tests` 312 passed, 3 skipped · `npm run build` 274 pages · `npm run check:seo` PASS · `npm run check:urls` PASS.

No database migration, no nginx change, no new packages. Deploy exactly as in `deploy/DEPLOY-NOW.md`.

## What changed

### (a) Old NCR locality pages (`/freelance-<service>/<locality>-<city>`, 63 localities × 8 services, plus the newer `<locality>-india` places)
`backend/new_market_content.py`:
- Title, H1 and description use the **real parent city** from the catalog (`parent_city`) or the slug suffix:
  "Freelance SEO Expert in Sector 18, Noida | Rajeev Freelancer" instead of "… for Sector 18, Delhi | Remote Services by Rajeev".
  Gurgaon localities say Gurugram, Noida Extension says Greater Noida (catalog), city-level aliases (`greater-noida`) are not doubled.
- The copy says Rajeev is **based in Gurugram and serves Delhi NCR**, with in-person meetings on request, instead of
  "works remotely from India". FAQ 1 ("Is Rajeev based in <locality>?") answers accordingly.
- **Reviewer notes never print.** The catalog's `local_context` sentence is used only when it is the plain geography
  sentence ("X is a locality in the Noida area of Delhi NCR, India."); planning notes ("confirm the client's actual
  address…", "Do not infer a local office…") are dropped. `backend/location_resolver.py` also strips `planning_notes`,
  `route_evidence`, `geography_source_scope` and the location-level `local_context` from every page payload
  (server HTML bootstrap and `/api/page`), and `public_seo.py` / `LocationPage.jsx` no longer print the
  "Location and delivery planning" list. World-market pages keep their previous template and their geographic
  reference link.
- Meta descriptions are whole sentences ≤ 158 characters (`_fit`).
- These pages stay **noindex drafts until approved** in Admin → SEO tools → Location page review (approval saves the
  previewed copy). After deploy, Claude approves the accurate ones, starting with the 57 that had Search Console
  impressions, and requests indexing.

### (b) Old locality draft with a newer published `<locality>-india` page → 301
`location_resolver.py`: an old locality address that is still an unreviewed draft, whose `<locality>-india` page of
the same service is published, answers **301** to that page (`/freelance-seo-expert/dwarka-delhi` →
`/freelancer-seo-expert/dwarka-india`; query string kept). A **reviewed** (indexable) locality page is never redirected;
a locality without an `-india` page keeps answering 200 noindex (decision 1); a newer page that is itself a draft is
no destination. Covers the 19 twins listed in the to-do (laxmi-nagar, dwarka, nehru-place, vasant-kunj, karol-bagh,
saket, rohini, mayur-vihar, okhla, rajouri-garden, lajpat-nagar).

### (c) `/freelance-ai-consultant/sector-62-noida`, `/freelance-website-developer/greater-kailash-delhi`
Covered by PR #1's locality rule (no page → `<locality>-india` if published, else the city page). Tested.

### (d) Organization / Person schema (`backend/public_seo.py`, `frontend/src/lib/siteConfig.js`)
- Person `name` is trimmed at the settings source ("Rajeev " → "Rajeev"), so bylines and author nodes are clean too.
- Person `knowsAbout` starts with Mobile App Development, Android and iOS Apps, Custom Software Development, CRM
  Development; `jobTitle` and a Gurugram `PostalAddress` on the server node as well.
- Organization `areaServed`: Delhi, Gurugram, Noida, Greater Noida, Faridabad, Ghaziabad (City) + "Worldwide"; `address` Gurugram.
- `sameAs`: social links + the Business Profile share link + the **Maps listing** (`business.google_maps_url`) + any
  URLs in the new Site settings field **`business.profile_links`** (one per line: Clutch, GoodFirms, Justdial, … as
  they go live). De-duplicated; the Person node carries the same minus the share link.
- The same constants exist on both sides; a test checks they match.

### (e) `/llms.txt`
Order: Contact · Public information · **App, software and AI automation (priority services)** · **Delhi NCR**
(`/delhi-ncr` + app/software pages of Gurugram, Delhi, Noida) · Other service guides · Delhi NCR guides (blog posts
whose slug/title mention Delhi/Gurgaon/Noida/NCR/India) · Discovery.

### (f) Ranking URLs keep their address
`/freelance-app-developer/noida-india` and `/freelance-software-developer/noida-india` stay primaries (Search Console
evidence rule of PR #1). Tested.

### Decision 2 — `/free-quote`
The three stock-photo testimonials show only when **testimonials verified** is ticked in Site settings; otherwise the
page shows the real Google reviews block (`GoogleReviews`, same as Home/Contact).

### Deploy tooling
`deploy/deploy.sh` (one command: pull, requirements, tests, build keeping old `/static`, restart, live acceptance),
`deploy/deploy.env.example`, `deploy/DEPLOY-NOW.md`, `.github/workflows/ci.yml` (tests + build + checks on every
push, built frontend as an artifact), `.github/workflows/deploy.yml` (SSH deploy when secrets are set and
`DEPLOY_ENABLED=true`).

## Acceptance (after deploy, in addition to `deploy/deploy.sh --check-only`)

```bash
D=https://rajeevfreelancer.com
curl -s $D/freelance-seo-expert/sector-18-noida | grep -o '<title[^>]*>[^<]*'            # … in Sector 18, Noida | Rajeev Freelancer
curl -s $D/freelance-seo-expert/sector-18-noida | grep -c 'legacy location spelling\|Do not infer'   # 0
curl -sI $D/freelance-seo-expert/dwarka-delhi | grep -i '^HTTP\|^location'                  # 301 → /freelancer-seo-expert/dwarka-india
curl -sI $D/freelance-ai-consultant/sector-62-noida | grep -i '^HTTP\|^location'            # 301 → …/noida-india
curl -s $D/ | grep -o '"name":"Rajeev[^"]*"' | head -2                                       # no trailing space
curl -s $D/ | grep -o 'maps.google.com/maps?cid=10332082874224753124' | head -1               # in sameAs
curl -s $D/llms.txt | grep '^## '                                                            # priority services, Delhi NCR first
curl -s $D/free-quote | grep -c 'What clients say'                                           # 1
```

## After deploy (Claude, in Rajeev's Chrome)
1. Admin → SEO tools → Location page review: approve the accurate NCR locality pages (the 57 with impressions first).
2. Admin → Site settings: paste the directory profile URLs into **Profile links** as they go live.
3. Search Console: request indexing for the approved locality pages (10 a day) and start validation of the
   "noindex" and "alternate canonical" rows.

## Rollback
`bash deploy/deploy.sh <previous commit>` (printed at the end of each deploy). Nothing in the database changes.
