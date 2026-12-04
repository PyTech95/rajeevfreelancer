#!/usr/bin/env bash
# One-command deploy for rajeevfreelancer.com (run ON the server, inside the project directory).
#
#   bash deploy/deploy.sh                 # deploys the branch named in deploy/deploy.env (or the current one)
#   bash deploy/deploy.sh release-20261204
#   bash deploy/deploy.sh --check-only    # only runs the live acceptance checks
#
# Settings: copy deploy/deploy.env.example to deploy/deploy.env once and fill in
# SERVICE_NAME (the systemd unit of the FastAPI backend). Everything else is detected.
#
# What it does, in order, and stops at the first failure so the live site keeps the old code:
#   1. records the current commit and keeps the old frontend/build/static files (Google still requests old hashes)
#   2. git fetch + checkout + fast-forward of the branch
#   3. backend: pip install -r requirements.txt into the existing venv, pytest
#   4. frontend: npm ci --legacy-peer-deps, npm run build, npm run check:seo (+ check:urls when present)
#   5. restarts the backend service (systemd), waits for /api/health
#   6. live acceptance checks (favicon, sitemap index, www redirect, one-URL-per-page 301s, a city page, 404)
# No database migration, no nginx change. Rollback: deploy/deploy.sh <previous branch or commit>.
set -euo pipefail

ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
[[ -f deploy/deploy.env ]] && set -a && . deploy/deploy.env && set +a

SITE_URL="${SITE_URL:-https://rajeevfreelancer.com}"
SERVICE_NAME="${SERVICE_NAME:-}"
SKIP_TESTS="${SKIP_TESTS:-0}"
CHECK_ONLY=0
BRANCH="${BRANCH:-}"
for arg in "$@"; do
  case "$arg" in
    --check-only) CHECK_ONLY=1 ;;
    --skip-tests) SKIP_TESTS=1 ;;
    *) BRANCH="$arg" ;;
  esac
done
[[ -n "$BRANCH" ]] || BRANCH="$(git rev-parse --abbrev-ref HEAD)"

log()  { printf '\n\033[1;34m==> %s\033[0m\n' "$*"; }
fail() { printf '\n\033[1;31mFAILED: %s\033[0m\n' "$*" >&2; exit 1; }

# ---------- acceptance checks (also used by --check-only) ----------
expect() { # expect <code> <path> [substring-of-Location]
  local want="$1" path="$2" loc="${3:-}" got where
  got=$(curl -s -o /dev/null -w '%{http_code}' --max-time 20 "$SITE_URL$path" || true)
  if [[ "$got" != "$want" ]]; then printf '  [FAIL] %s -> %s (expected %s)\n' "$path" "$got" "$want"; return 1; fi
  if [[ -n "$loc" ]]; then
    where=$(curl -sI --max-time 20 "$SITE_URL$path" | tr -d '\r' | awk 'tolower($1)=="location:"{print $2}')
    [[ "$where" == *"$loc"* ]] || { printf '  [FAIL] %s -> Location %s (expected *%s*)\n' "$path" "$where" "$loc"; return 1; }
  fi
  printf '  [ ok ] %s -> %s %s\n' "$path" "$got" "${loc:+→ $loc}"
}
acceptance() {
  log "Live acceptance checks against $SITE_URL"
  local bad=0
  expect 200 /favicon.ico || bad=1
  expect 200 /favicon-48x48.png || bad=1
  expect 200 /sitemap.xml || bad=1
  curl -s --max-time 20 "$SITE_URL/sitemap.xml" | grep -q '<sitemapindex' && echo '  [ ok ] /sitemap.xml is a sitemap index' || { echo '  [FAIL] /sitemap.xml is not a sitemap index'; bad=1; }
  expect 200 /sitemaps/core.xml || bad=1
  expect 200 /freelancer-app-developer || bad=1
  expect 301 /freelance-app-developer /freelancer-app-developer || bad=1
  expect 301 /freelance-software-developer/sofia-bulgaria /freelancer-software-developer/sofia-bulgaria || bad=1
  expect 200 /freelancer-seo-expert/pune-india || bad=1
  curl -s --max-time 20 "$SITE_URL/freelancer-seo-expert/pune-india" | grep -q 'rf-local-facts' && echo '  [ ok ] city page has the local-facts block' || { echo '  [FAIL] local-facts block missing'; bad=1; }
  expect 200 /delhi-ncr || bad=1
  expect 404 /freelancer-seo-expert/atlantis-nowhere || bad=1
  expect 200 /api/health || expect 200 /api/settings || bad=1
  local www; www=$(curl -s -o /dev/null -w '%{http_code}' --max-time 20 "https://www.${SITE_URL#https://}/about" || true)
  [[ "$www" == "301" ]] && echo '  [ ok ] www → non-www 301' || { echo "  [FAIL] www host answered $www (expected 301)"; bad=1; }
  curl -s --max-time 20 "$SITE_URL/" | grep -q 'emergent.sh' && { echo '  [FAIL] home still loads the Emergent script'; bad=1; } || echo '  [ ok ] no third-party Emergent/PostHog script'
  for p in /freelancer-app-developer/gurgaon-india /freelancer-app-developer /delhi-ncr; do
    printf '  [time] %s %ss\n' "$p" "$(curl -s -o /dev/null -w '%{time_starttransfer}' --max-time 20 "$SITE_URL$p")"
  done
  [[ $bad -eq 0 ]] || fail "acceptance checks failed (see [FAIL] lines)"
  echo "All acceptance checks passed."
}
if [[ $CHECK_ONLY -eq 1 ]]; then acceptance; exit 0; fi

# ---------- 0. preflight ----------
[[ -n "$SERVICE_NAME" ]] || fail "SERVICE_NAME is not set. Copy deploy/deploy.env.example to deploy/deploy.env and put the backend's systemd unit name in it (systemctl list-units --type=service | grep -i -E 'rajeev|uvicorn|fastapi')."
systemctl status "$SERVICE_NAME" >/dev/null 2>&1 || fail "systemd unit '$SERVICE_NAME' not found."
command -v node >/dev/null || fail "node is not installed (Node 20+ needed)."
command -v npm  >/dev/null || fail "npm is not installed."
PY=""
for cand in "$ROOT/venv/bin/python" "$ROOT/backend/venv/bin/python" "$ROOT/.venv/bin/python" "$ROOT/backend/.venv/bin/python" "${PYTHON:-}"; do
  [[ -n "$cand" && -x "$cand" ]] && "$cand" -c 'import fastapi' >/dev/null 2>&1 && { PY="$cand"; break; }
done
[[ -n "$PY" ]] || fail "no virtualenv with fastapi found (set PYTHON=/path/to/venv/bin/python in deploy/deploy.env)."
PREV_COMMIT="$(git rev-parse HEAD)"
mkdir -p deploy/.history
printf '%s %s %s\n' "$(date -Is)" "$PREV_COMMIT" "$(git rev-parse --abbrev-ref HEAD)" >> deploy/.history/deploys.log
log "Deploying branch '$BRANCH' (current: $PREV_COMMIT) with python=$PY service=$SERVICE_NAME"

# ---------- 1. keep old static assets ----------
OLD_STATIC=""
if [[ -d frontend/build/static ]]; then
  OLD_STATIC="$(mktemp -d /tmp/rf-static-XXXX)"; cp -r frontend/build/static "$OLD_STATIC/"
fi

# ---------- 2. code ----------
log "git fetch / checkout $BRANCH"
git fetch --all --prune
git checkout "$BRANCH"
if git show-ref --verify --quiet "refs/heads/$BRANCH"; then
  git pull --ff-only || fail "git pull --ff-only failed (local changes on the server?)."
fi
log "Now at $(git rev-parse --short HEAD): $(git log -1 --pretty=%s)"

# ---------- 3. backend ----------
log "backend: requirements + tests"
"$PY" -m pip install -q -r backend/requirements.txt
if [[ "$SKIP_TESTS" != "1" ]]; then
  "$PY" -m pip install -q -r backend/requirements-dev.txt
  (cd backend && "$PY" -m pytest -q -p no:cacheprovider tests/) || fail "backend tests failed; nothing was restarted."
fi

# ---------- 4. frontend ----------
log "frontend: npm ci + build + checks"
(cd frontend && npm ci --legacy-peer-deps --no-audit --no-fund) || fail "npm ci failed."
(cd frontend && CI=true GENERATE_SOURCEMAP=false NODE_OPTIONS=--max-old-space-size=4096 npm run build) || fail "npm run build failed."
(cd frontend && npm run check:seo) || fail "check:seo failed."
if grep -q '"check:urls"' frontend/package.json; then (cd frontend && npm run check:urls) || fail "check:urls failed."; fi
if [[ -n "$OLD_STATIC" ]]; then cp -rn "$OLD_STATIC/static/." frontend/build/static/ 2>/dev/null || true; rm -rf "$OLD_STATIC"; fi

# ---------- 5. restart ----------
log "restarting $SERVICE_NAME"
sudo systemctl restart "$SERVICE_NAME"
for i in $(seq 1 30); do
  if curl -s -o /dev/null -w '%{http_code}' --max-time 5 "$SITE_URL/api/health" | grep -qE '^(200|404)$'; then break; fi
  sleep 2
done
systemctl is-active --quiet "$SERVICE_NAME" || fail "$SERVICE_NAME is not running after restart: journalctl -u $SERVICE_NAME -n 100"

# ---------- 6. acceptance ----------
acceptance
log "Deployed $(git rev-parse --short HEAD) (was ${PREV_COMMIT:0:7}). Rollback: bash deploy/deploy.sh $PREV_COMMIT"
