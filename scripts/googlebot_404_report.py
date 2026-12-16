#!/usr/bin/env python3
"""What does Googlebot waste its requests on? Read-only report from the nginx access log.

Search Console (29 Nov 2026): 10% of Googlebot requests ended in 404 and 39% were
JSON calls to /api/page. This script lists, for the log files you give it,

  * Googlebot requests by status and by kind (pages, /api/page JSON, assets, ...),
  * the 404 URLs grouped into patterns, most requested first, and
  * for every pattern what the release of 29 Nov 2026 does with it
    (redirected to a page, served, or still a real 404).

Usage (on the server; plain and .gz files, or "-" for standard input):

    sudo python3 scripts/googlebot_404_report.py /var/log/nginx/access.log /var/log/nginx/access.log.1
    sudo zcat -f /var/log/nginx/access.log* | python3 scripts/googlebot_404_report.py - --days 7
    python3 scripts/googlebot_404_report.py access.log --json googlebot-404.json --top 50

Standard library only. Reads logs; changes nothing; sends nothing. A request counts
as Googlebot by its user agent (add --all-bots to include Bingbot and others).
The "after this release" column is worked out from the bundled catalog, without a
database: a place that is in the catalog is assumed to have its page.
"""
import argparse
import gzip
import io
import json
import re
import sys
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import unquote, urlsplit

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

# nginx "combined" format, tolerant of extra fields before or after the user agent.
LINE = re.compile(r'^(?P<ip>\S+) \S+ \S+ \[(?P<time>[^\]]+)\] "(?P<method>[A-Z]+) (?P<target>\S+)[^"]*" (?P<status>\d{3}) \S+ "[^"]*" "(?P<agent>[^"]*)"')
GOOGLE = re.compile(r"Googlebot|Google-InspectionTool|GoogleOther|Storebot-Google|AdsBot-Google|Mediapartners-Google|APIs-Google", re.I)
OTHER_BOTS = re.compile(r"bingbot|DuckDuckBot|YandexBot|Applebot|PetalBot|Baiduspider|GPTBot|OAI-SearchBot|ClaudeBot|PerplexityBot|Amazonbot|facebookexternalhit", re.I)
ASSET = re.compile(r"\.(?:js|css|map|png|jpe?g|gif|webp|avif|svg|ico|woff2?|ttf|json|txt|xml|webmanifest|mp4|pdf)$", re.I)


def catalog():
    """Places and services of the bundled catalog (no database, no network)."""
    import runpy
    from gsc_route_policy import LOCATION_ALIASES, location_for_path
    from live_service_catalog import LIVE_SERVICES, SOURCE_SERVICE_SLUGS, canonical_service_path
    from location_resolver import ncr_locality_candidates
    city_map = runpy.run_path(str(ROOT / "backend/data.py"))["CITY_MAP"]
    more = {row["loc_slug"] for row in json.loads((ROOT / "backend/world-expansion-catalog.json").read_text(encoding="utf-8"))["locations"]}
    services = {service["slug"] for service in LIVE_SERVICES} | set(SOURCE_SERVICE_SLUGS.values())
    return {"city_map": city_map, "more": more, "aliases": LOCATION_ALIASES, "services": services, "primary": canonical_service_path,
            "location_for_path": location_for_path, "localities": ncr_locality_candidates}


def page_outcome(path, data):
    """(pattern, what the release does) for a /<service>/<place> path."""
    service, place = path.strip("/").split("/")
    if service not in data["services"]:
        return "/<unknown>/<slug>", "still 404 (not a service)"
    primary = data["primary"](path)
    has_page = place in data["city_map"] or place in data["more"] or data["location_for_path"](data["city_map"], place, path) is not None
    if has_page and primary != path:
        return "service/place: the other spelling of a page", "301 to the primary URL"
    if has_page:
        return "service/place: a catalog page", "should be 200: check this URL (database or deploy problem?)"
    for candidate in data["localities"](place):
        if candidate in data["city_map"]:
            return "service/place: old NCR locality slug", "301 to the locality or city page"
    return "service/place: unknown place", "still 404 (correct)"


def classify(target, data):
    """(kind, pattern, outcome after the release) for one request target."""
    path = unquote(urlsplit(target).path) or "/"
    lower = path.lower().rstrip("/") or "/"
    parts = lower.strip("/").split("/")
    if lower.startswith("/api/page/") and len(parts) == 4:
        pattern, outcome = page_outcome("/" + "/".join(parts[2:]), data)
        outcome = {"301 to the primary URL": "200: the API answers with the primary page", "301 to the locality or city page": "200: the API answers with the city page"}.get(outcome, outcome)
        return "api-page", "/api/page → " + pattern, outcome + "; pages no longer call this API when opened"
    if lower.startswith("/api/"):
        return "api-other", "/api/" + (parts[1] if len(parts) > 1 else ""), "unchanged"
    if lower.startswith("/static/") or lower.startswith("/assets/") or ASSET.search(lower):
        if re.search(r"^/static/(js|css|media)/.+\.[0-9a-f]{8}\.", lower):
            return "asset", "/static/… file of an older build", "still 404: keep the previous build's /static files for a few weeks (see the release notes)"
        if lower.startswith("/wp-") or "/wp-content/" in lower:
            return "asset", "old WordPress file", "still 404 (correct)"
        return "asset", "file: /" + parts[0] + ("/…" if len(parts) > 1 else "") + " (" + lower.rsplit(".", 1)[-1] + ")", "unchanged: check whether a page still references it"
    if len(parts) == 2 and all(re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", part) for part in parts) and (parts[0] in data["services"] or parts[0].startswith(("freelance-", "freelancer-"))):
        pattern, outcome = page_outcome(lower, data)
        return "page", pattern, outcome
    if len(parts) == 1 and parts[0] in data["services"]:
        return "page", "service hub", "301 to the primary hub" if data["primary"](lower) != lower else "should be 200: check this URL"
    if lower.startswith("/wp-") or lower.endswith(".php") or "/feed" in lower and lower != "/feed.xml":
        return "page", "old WordPress URL", "still 404 unless it names a service (those redirect since 9 Nov)"
    return "page", "/" + parts[0] + ("/…" if len(parts) > 1 else ""), "unchanged"


def open_log(name):
    if name == "-":
        return io.TextIOWrapper(sys.stdin.buffer, encoding="utf-8", errors="replace")
    if name.endswith(".gz"):
        return io.TextIOWrapper(gzip.open(name, "rb"), encoding="utf-8", errors="replace")
    return open(name, encoding="utf-8", errors="replace")


def log_time(value):
    try:
        return datetime.strptime(value, "%d/%b/%Y:%H:%M:%S %z")
    except ValueError:
        return None


def build_report(files, *, days=None, all_bots=False, top=30):
    data = catalog()
    cutoff = datetime.now(timezone.utc) - timedelta(days=days) if days else None
    lines = parsed = 0
    status, kinds, first, last = Counter(), Counter(), None, None
    patterns = defaultdict(lambda: {"requests": 0, "urls": Counter(), "outcome": ""})
    for name in files:
        with open_log(name) as handle:
            for line in handle:
                lines += 1
                match = LINE.match(line)
                if not match:
                    continue
                parsed += 1
                agent = match["agent"]
                if not (GOOGLE.search(agent) or all_bots and OTHER_BOTS.search(agent)):
                    continue
                when = log_time(match["time"])
                if cutoff and when and when < cutoff:
                    continue
                if when:
                    first, last = min(first or when, when), max(last or when, when)
                kind, pattern, outcome = classify(match["target"], data)
                status[match["status"]] += 1
                kinds[kind] += 1
                if match["status"] == "404":
                    row = patterns[pattern]
                    row["requests"] += 1
                    row["outcome"] = outcome
                    row["urls"][urlsplit(match["target"]).path] += 1
    total, missing = sum(status.values()), status.get("404", 0)
    rows = sorted(({"pattern": pattern, "requests": row["requests"], "distinct_urls": len(row["urls"]), "after_release": row["outcome"],
                    "examples": [url for url, _ in row["urls"].most_common(5)]} for pattern, row in patterns.items()), key=lambda row: -row["requests"])
    fixed = sum(row["requests"] for row in rows if row["after_release"].startswith(("301", "200")))
    return {"files": list(files), "days": days, "lines_read": lines, "lines_parsed": parsed, "crawler_requests": total,
            "period": [first.isoformat() if first else None, last.isoformat() if last else None],
            "by_status": dict(sorted(status.items())), "by_kind": dict(kinds.most_common()),
            "requests_404": missing, "share_404": round(missing / total, 4) if total else 0,
            "share_api_page": round(kinds.get("api-page", 0) / total, 4) if total else 0,
            "requests_404_answered_after_release": fixed, "patterns": rows[:top], "patterns_total": len(rows)}


def print_report(report):
    total = report["crawler_requests"]
    print(f"Lines read {report['lines_read']:,}; parsed {report['lines_parsed']:,}; crawler requests {total:,}")
    if not total:
        print("No Googlebot request found" + (f" in the last {report['days']} days" if report.get("days") else "") +
              ". Check the file names, the --days window and that the log uses nginx's combined format.")
        return
    print(f"Period {report['period'][0]} → {report['period'][1]}")
    print("By status: " + ", ".join(f"{code} {count:,} ({count / total:.1%})" for code, count in report["by_status"].items()))
    print("By kind:   " + ", ".join(f"{kind} {count:,} ({count / total:.1%})" for kind, count in report["by_kind"].items()))
    print(f"\n404: {report['requests_404']:,} requests = {report['share_404']:.1%} of all crawler requests (Search Console on 29 Nov 2026: 10%).")
    print(f"/api/page JSON: {report['share_api_page']:.1%} of all crawler requests (Search Console on 29 Nov 2026: 39% JSON).")
    if report["requests_404"]:
        print(f"Of the 404 requests, {report['requests_404_answered_after_release']:,} ({report['requests_404_answered_after_release'] / report['requests_404']:.0%}) "
              "are answered with a page or a redirect after this release.\n")
    for row in report["patterns"]:
        print(f"{row['requests']:>7,} req  {row['distinct_urls']:>5,} urls  {row['pattern']}")
        print(f"{'':>9}after the release: {row['after_release']}")
        for url in row["examples"]:
            print(f"{'':>9}  {url}")
    if report["patterns_total"] > len(report["patterns"]):
        print(f"… {report['patterns_total'] - len(report['patterns'])} more patterns (use --top)")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("logs", nargs="+", help='nginx access log files (.gz allowed) or "-" for standard input')
    parser.add_argument("--days", type=int, help="only requests from the last N days")
    parser.add_argument("--top", type=int, default=30, help="number of 404 patterns to list (default 30)")
    parser.add_argument("--all-bots", action="store_true", help="include Bingbot and other known crawlers")
    parser.add_argument("--json", dest="json_path", help="also write the full report to this file")
    args = parser.parse_args()
    report = build_report(args.logs, days=args.days, all_bots=args.all_bots, top=args.top)
    print_report(report)
    if args.json_path:
        Path(args.json_path).write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        print(f"\nReport written to {args.json_path}")


if __name__ == "__main__":
    main()
