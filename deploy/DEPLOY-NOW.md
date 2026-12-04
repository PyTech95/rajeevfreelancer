# Deploy now – rajeevfreelancer.com (branch `release-20261204`)

This branch = 9 Nov release + 29 Nov PR #1 + the 3 Dec fixes, all tested together (backend tests, `npm run build`,
`check:seo`, `check:urls`). Nothing in the database changes; nginx does not change.

## Fastest way (5 minutes, on the server)

```bash
cd /path/to/rajeev-website                      # the existing git checkout
cp deploy/deploy.env.example deploy/deploy.env  # once
nano deploy/deploy.env                          # set SERVICE_NAME=<backend systemd unit>
bash deploy/deploy.sh release-20261204
```

`deploy/deploy.sh` keeps the old `/static` files, pulls the branch, installs requirements, runs the tests, builds the
frontend, restarts the service and runs the live acceptance checks. It stops before the restart if anything fails,
so the live site is never left half-deployed. Rollback: `bash deploy/deploy.sh <previous commit>` (printed at the end).

## After the deploy (once)

```bash
python3 scripts/indexnow_submit_sitemaps.py                                   # Bing/IndexNow, 40k URLs in 4 requests
sudo zcat -f /var/log/nginx/access.log* | python3 scripts/googlebot_404_report.py - --days 7   # send the output to Rajeev
```

## Optional: let GitHub deploy from now on
`.github/workflows/deploy.yml` runs the same script over SSH. Add the four secrets described at the top of that
file, set the repository variable `DEPLOY_ENABLED=true`, and every push to the `production` branch (or "Run
workflow") deploys. `.github/workflows/ci.yml` already runs the tests and build on every push and uploads the built
frontend as an artifact.

Details of what each release changes: `docs/ONE-URL-CRAWL-LINKS-RELEASE-20261129.md`,
`docs/NCR-LOCALITIES-SCHEMA-RELEASE-20261203.md`, `docs/INDEXING-FAVICON-RELEASE-20261109.md`.
