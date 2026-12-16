#!/usr/bin/env node
// One URL per page: the browser's primary-URL rule (src/seo/canonicalPath.js)
// must give the same answer as the server's (backend/live_service_catalog.py)
// for every service hub and every service/place pair in the catalog, because the
// server redirects whatever the browser does not link to.
//
//   node frontend/scripts/test-primary-urls.mjs        (PYTHON=python3 by default)
//
// No network, database or build output is needed.
import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import fs from 'node:fs';
import path from 'node:path';
import { createRequire } from 'node:module';
import { fileURLToPath } from 'node:url';
import { build } from 'esbuild';

const require = createRequire(import.meta.url);
const frontend = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const root = path.resolve(frontend, '..');
const temporary = path.join(frontend, 'node_modules/.cache/primary-url-tests');
fs.mkdirSync(temporary, { recursive: true });
await build({
  entryPoints: [path.join(frontend, 'src/seo/canonicalPath.js')], outfile: path.join(temporary, 'canonicalPath.cjs'),
  bundle: true, platform: 'node', format: 'cjs', target: 'node18', alias: { '@': path.join(frontend, 'src') }, logLevel: 'warning',
});
const rule = require(path.join(temporary, 'canonicalPath.cjs'));
let checks = 0;
const verify = (condition, message) => { assert.ok(condition, message); checks += 1; };

// 1. The data files the two implementations read are the same.
const readJson = (file) => JSON.parse(fs.readFileSync(path.join(root, file), 'utf8'));
assert.deepEqual(readJson('frontend/src/seo/canonical-path-map.json'), readJson('backend/canonical-path-map.json'),
  'frontend/src/seo/canonical-path-map.json differs from the backend copy (npm run build refreshes it)');
checks += 1;
// Services with two spellings: source spelling → live spelling, on both sides.
const spellings = (services) => Object.fromEntries(services.filter((service) => service.slug.startsWith('freelancer-'))
  .map((service) => [service.slug.replace('freelancer-', 'freelance-'), service.slug]).sort());
const browserSpellings = Object.fromEntries(readJson('frontend/src/seo/live-services.json').filter((service) => service.primarySlug)
  .map((service) => [service.primarySlug, service.slug]).sort());
assert.deepEqual(browserSpellings, spellings(readJson('backend/live_services.json').services), 'the browser and the server pair different service spellings');
checks += 1;

// 2. Ask the server's rule for every hub and every service/place pair (both spellings).
const python = process.env.PYTHON || 'python3';
const program = `
import json, runpy, sys
from pathlib import Path
backend = Path(sys.argv[1])
sys.path.insert(0, str(backend))
from live_service_catalog import LIVE_SERVICES, SOURCE_SERVICE_SLUGS, canonical_service_path
places = list(runpy.run_path(str(backend / "data.py"))["CITY_MAP"])
aliases = json.loads((backend / "gsc-location-aliases.json").read_text())["aliases"]
places += [row["loc_slug"] for row in aliases] if isinstance(aliases, list) else list(aliases)
places += [row["loc_slug"] for row in json.loads((backend / "world-expansion-catalog.json").read_text(encoding="utf-8"))["locations"]]
places = list(dict.fromkeys(places)) + ["a-place-nobody-listed", "sector-99-noida"]
services = [service["slug"] for service in LIVE_SERVICES] + list(SOURCE_SERVICE_SLUGS.values())
paths = ["/" + service for service in services] + ["/" + service + "/" + place for service in services for place in places]
paths += ["/", "/about", "/delhi-ncr", "/blog/some-post", "/locations/india", "/not-a-service/delhi-india", "/freelancer-app-developer/delhi-india/extra"]
json.dump({"places": len(places), "pairs": [[path, canonical_service_path(path)] for path in paths]}, sys.stdout)
`;
const result = spawnSync(python, ['-c', program, path.join(root, 'backend')], { encoding: 'utf8', maxBuffer: 256 * 1024 * 1024 });
if (result.status !== 0) throw new Error(`Could not run the server rule with ${python}: ${result.error?.message || result.stderr}`);
const expected = JSON.parse(result.stdout);
verify(expected.places > 5000, 'the whole catalog is covered');

const primaries = new Set();
for (const [url, primary] of expected.pairs) {
  assert.equal(rule.canonicalServicePath(url), primary, `browser and server disagree on the primary URL of ${url}`);
  assert.equal(rule.isPrimaryPath(url), url === primary, `isPrimaryPath(${url})`);
  primaries.add(primary);
  checks += 2;
}
// Both spellings of a pair share one primary, and the primary is stable.
for (const [url, primary] of expected.pairs) {
  const twin = rule.twinServicePath(url);
  if (!twin) continue;
  assert.equal(rule.canonicalServicePath(twin), primary, `the other spelling of ${url} has a different primary URL`);
  assert.equal(rule.canonicalServicePath(primary), primary, `${primary} is not its own primary URL`);
  assert.ok(primary === url || primary === twin, `${url} resolves to a third URL`);
  checks += 3;
}

// 3. The cases the release notes name.
const cases = {
  '/freelance-app-developer': '/freelancer-app-developer',
  '/freelance-app-developer/delhi-india': '/freelancer-app-developer/delhi-india',
  '/freelance-app-developer/gurgaon-india': '/freelancer-app-developer/gurgaon-india',
  '/freelancer-app-developer/noida-india': '/freelance-app-developer/noida-india',       // Search Console evidence
  '/freelance-software-developer/sofia-bulgaria': '/freelancer-software-developer/sofia-bulgaria',
  '/freelancer-seo-expert/hauz-khas-delhi': '/freelance-seo-expert/hauz-khas-delhi',     // old locality URL
  '/whatsapp-marketing-freelancer/delhi-india': '/whatsapp-marketing-freelancer/delhi-india',
};
for (const [url, primary] of Object.entries(cases)) verify(rule.canonicalServicePath(url) === primary, `${url} → ${primary}`);
verify(rule.primaryLocationPath('freelance-app-developer', 'gurgaon-india') === '/freelancer-app-developer/gurgaon-india', 'primaryLocationPath accepts either spelling');
// Input clean-up the link components rely on.
verify(rule.canonicalServicePath('/freelance-app-developer/delhi-india/?utm_source=x#top') === '/freelancer-app-developer/delhi-india', 'query, hash and trailing slash are ignored');
verify(rule.canonicalServicePath('/pricing?plan=1') === '/pricing', 'other pages keep their own path');
verify(rule.twinServicePath('/whatsapp-marketing-freelancer') === null && rule.twinServicePath('/about') === null, 'single-spelling pages have no twin');

console.log(`[primary-urls] PASS: ${checks} checks, ${expected.pairs.length} URLs, ${primaries.size} primary pages; browser and server rules agree.`);
