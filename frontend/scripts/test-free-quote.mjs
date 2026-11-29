#!/usr/bin/env node
// /free-quote details (developer to-do item 8):
//   * the rating tile shows the Google rating saved in Admin → Site settings,
//     never a figure written into the code, and is hidden when unchecked;
//   * the WhatsApp opening line is neutral and mentions an ad only for a
//     visit that really came from one.
//
//   node frontend/scripts/test-free-quote.mjs
//
// No browser, network or build output is needed.
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { createRequire } from 'node:module';
import { fileURLToPath } from 'node:url';
import { build } from 'esbuild';

const require = createRequire(import.meta.url);
const frontend = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const temporary = path.join(frontend, 'node_modules/.cache/free-quote-tests');
fs.mkdirSync(temporary, { recursive: true });
await build({
  stdin: {
    contents: `export { visibleStats, STATS } from "@/data/site";
               export { setSiteConfig } from "@/lib/siteConfig";
               export { quotePrefill, adNetwork } from "@/lib/quotePrefill";`,
    resolveDir: frontend, loader: 'js',
  },
  outfile: path.join(temporary, 'free-quote.cjs'), bundle: true, platform: 'node', format: 'cjs', target: 'node18', packages: 'external',
  jsx: 'automatic', alias: { '@': path.join(frontend, 'src') }, loader: { '.js': 'jsx', '.jsx': 'jsx' }, logLevel: 'warning',
});
const { visibleStats, STATS, setSiteConfig, quotePrefill, adNetwork } = require(path.join(temporary, 'free-quote.cjs'));
let checks = 0;
const verify = (condition, message) => { assert.ok(condition, message); checks += 1; };
const same = (actual, expected, message) => { assert.equal(actual, expected, message); checks += 1; };

// ---- rating tile ----------------------------------------------------------
const ratingTile = () => visibleStats().find((tile) => tile.setting === 'rating');
verify(STATS.every((tile) => tile.setting !== 'rating' || tile.value === null), 'the code carries no rating figure of its own');
verify(!JSON.stringify(STATS).includes('4.9'), 'the old hard-coded 4.9 is gone');

setSiteConfig({ business: { rating: '5.0', reviews_count: '5', reviews_verified: true } });
same(ratingTile()?.value, 5, 'the tile shows the rating from Site settings');
same(ratingTile()?.label, 'Google rating', 'the tile says whose rating it is');
same(ratingTile()?.decimals, 1, 'one decimal: 5.0/5');
same(visibleStats().length, STATS.length, 'the other tiles are unchanged');

setSiteConfig({ business: { rating: '4.6', reviews_verified: true } });
same(ratingTile()?.value, 4.6, 'a new rating saved in the admin appears without a code change');

for (const business of [{ rating: '5.0', reviews_verified: false }, { rating: '', reviews_verified: true }, { rating: 'n/a', reviews_verified: true },
  { rating: '0', reviews_verified: true }, { rating: '7', reviews_verified: true }, { rating: '4.9', reviews_verified: 'yes' }]) {
  setSiteConfig({ business });
  same(ratingTile(), undefined, `no tile for ${JSON.stringify(business)}`);
  same(visibleStats().length, STATS.length - 1, 'the remaining tiles stay');
}

// ---- WhatsApp opening line ------------------------------------------------
const text = (query) => quotePrefill(new URLSearchParams(query));
const neutral = "Hi Rajeev, I'd like a free quote for my project.";
same(text(''), neutral, 'a visitor without campaign data');
same(quotePrefill(null), neutral, 'no parameters at all');
same(text('svc=website'), "Hi Rajeev, I'd like a free quote for a website.", 'names the chosen service');
same(text('svc=app'), "Hi Rajeev, I'd like a free quote for a mobile app.", 'names the chosen service');
same(text('svc=marketing'), "Hi Rajeev, I'd like a free quote for digital marketing and SEO.", 'names the chosen service');
same(text('svc=%3Cscript%3E'), neutral, 'an unknown service value is ignored');
// Visits that are not ads never say "ad".
for (const query of ['utm_source=google&utm_medium=organic', 'utm_source=google', 'utm_source=gbp&utm_medium=listing', 'utm_source=newsletter&utm_medium=email',
  'utm_source=linkedin&utm_medium=social', 'ref=whatsapp', 'utm_medium=referral&utm_source=clutch']) {
  same(text(query), neutral, `not an ad visit: ${query}`);
  same(adNetwork(new URLSearchParams(query)), null, `not an ad visit: ${query}`);
}
// Visits from an ad say so, with the network when it is known.
same(text('gclid=abc123'), "Hi Rajeev, I saw your Google ad and I'd like a free quote for my project.", 'Google click ID');
same(text('gbraid=x&svc=app'), "Hi Rajeev, I saw your Google ad and I'd like a free quote for a mobile app.", 'Google app click ID');
same(text('wbraid=x'), "Hi Rajeev, I saw your Google ad and I'd like a free quote for my project.", 'Google web-to-app click ID');
same(text('msclkid=x'), "Hi Rajeev, I saw your Bing ad and I'd like a free quote for my project.", 'Microsoft click ID');
same(text('utm_source=facebook&utm_medium=cpc&svc=website'), "Hi Rajeev, I saw your Facebook ad and I'd like a free quote for a website.", 'paid social');
same(text('utm_source=Instagram&utm_medium=Paid-Social'), "Hi Rajeev, I saw your Instagram ad and I'd like a free quote for my project.", 'case is ignored');
same(text('utm_source=partner-site&utm_medium=cpc'), "Hi Rajeev, I saw your ad and I'd like a free quote for my project.", 'paid visit from an unknown network');
for (const query of ['', 'svc=app', 'gclid=1', 'utm_source=google&utm_medium=cpc', 'utm_medium=organic']) {
  verify(!/came from your ad/i.test(text(query)), 'the old sentence is never used');
  verify(text(query).length < 120 && !/[<>&]/.test(text(query)), 'short, plain text');
}

// ---- the page uses both ---------------------------------------------------
const landing = fs.readFileSync(path.join(frontend, 'src/pages/Landing.jsx'), 'utf8');
verify(/const whatsappText = quotePrefill\(params\)/.test(landing), 'the page builds the line from the visit');
same((landing.match(/waLink\(whatsappText\)/g) || []).length, 3, 'all three WhatsApp buttons use it');
verify(!/waLink\(\s*["'`]/.test(landing), 'no WhatsApp button has its own fixed text');
verify(/visibleStats\(\)/.test(landing) && !/4\.9/.test(landing), 'the stat tiles come from visibleStats()');

console.log(`[free-quote] PASS: ${checks} checks.`);
