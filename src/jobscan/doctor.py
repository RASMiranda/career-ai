"""Check that each keyed source works: one tiny real request per source.

    python -m jobscan.doctor --data ../career-data

Run it in a session of the environment the routine uses (a session started AFTER
the keys were saved). It spends one request of each source's monthly quota,
prints only statuses, never a key, and exits 1 if any source fails.

    python -m jobscan.doctor --data ../career-data --funnel [--candidates /tmp/candidates.json]

prints the last run's funnel and each profile's sources that no query names. It reads files only.
See docs/API-KEYS.md for where the keys come from and how they are set.
"""

import argparse
import json
import sys
from pathlib import Path

from . import report
from .collect import proxied_sources
from .config import ConfigError, data_root, load_config, secret
from .sources import REGISTRY, blocked_reason, jsearch
from .sources._http import probe_json
from .sources.remotive import API as REMOTIVE_API
from .sources.workingnomads import API as WORKINGNOMADS_API

HOW = {
    401: "the key was rejected",
    403: "the key was rejected, or the plan is not subscribed, or (proxy) the credential does not match",
    404: "unexpected 404 (wrong path or country)",
    429: "quota or rate limit reached",
}


def _redact(text: str, secrets: list[str]) -> str:
    for s in secrets:
        if s:
            text = text.replace(s, "***")
    return text[:200]


def _verdict(name: str, status, payload, error: str, field: str,
             secrets: list[str] = ()) -> tuple[bool, str]:
    detail = _redact(error, list(secrets))
    if status == 200 and isinstance(payload, dict) and isinstance(payload.get(field), list):
        return True, f"OK, HTTP 200, {len(payload[field])} result(s) returned"
    if status is None and "Timeout" in error:
        return False, (f"timed out ({detail}): the host answered too slowly, not blocked; "
                       "run the check again")
    if status is None:
        return False, (f"cannot reach the host ({detail}): add it under Network access → "
                       "Allowed domains in the environment settings")
    reason = HOW.get(status, "unexpected response")
    return False, f"FAILED, HTTP {status}: {reason}" + (f" [provider said: {detail}]" if detail else "")


def check_adzuna() -> tuple[bool, str]:
    app_id, app_key = secret("ADZUNA_APP_ID"), secret("ADZUNA_APP_KEY")
    missing = [n for n, v in (("ADZUNA_APP_ID", app_id), ("ADZUNA_APP_KEY", app_key)) if not v]
    if missing:
        return False, f"NOT SET: {', '.join(missing)} (environment variables; sessions started before they were saved do not have them)"
    status, payload, error = probe_json(
        "https://api.adzuna.com/v1/api/jobs/gb/search/1",
        {"app_id": app_id, "app_key": app_key, "what": "java", "results_per_page": 1,
         "content-type": "application/json"})
    return _verdict("adzuna", status, payload, error, "results", [app_id, app_key])


def check_jsearch(via_proxy: bool) -> tuple[bool, str]:
    key = secret("RAPIDAPI_KEY")
    if not key and not via_proxy:
        return False, "NOT SET: RAPIDAPI_KEY, and config.yaml does not set auth: proxy for jsearch"
    headers = {"X-RapidAPI-Host": jsearch.HOST, **({"X-RapidAPI-Key": key} if key else {})}
    params = {"query": "java", "page": "1", "num_pages": "1", "date_posted": "week"}
    for api in jsearch.ENDPOINTS:
        status, payload, error = probe_json(api, params, headers=headers, timeout=jsearch.TIMEOUT)
        if status != 404:
            break
    jobs = jsearch.jobs_of(payload)
    ok, msg = _verdict("jsearch", status, {"data": jobs} if jobs is not None else payload, error, "data", [key])
    mode = "key from the environment" if key else "key added by the credential proxy"
    return ok, f"{msg} [{mode}, {api.rsplit('/', 1)[1]}]"


def check_remotive() -> tuple[bool, str]:
    """Public, no key: one search for "java", one result."""
    status, payload, error = probe_json(REMOTIVE_API, {"search": "java", "limit": 1})
    return _verdict("remotive", status, payload, error, "jobs")


def check_workingnomads() -> tuple[bool, str]:
    """Public feed, no key. Not probed while its terms are unreviewed: collect does not run it either."""
    why = blocked_reason("workingnomads")
    if why:
        return True, f"DISABLED: {why}"
    status, payload, error = probe_json(WORKINGNOMADS_API)
    if status == 200 and isinstance(payload, list):
        return True, f"OK, HTTP 200, {len(payload)} job(s) in the feed"
    return False, _verdict("workingnomads", status, {}, error, "")[1]


def funnel_report(cfg: dict, candidates_path: Path) -> int:
    """Read-only (ADR-104): the last run's funnel from the saved files, then each profile's sources with no
    query. No network, no quota, no key read."""
    try:
        payload = json.loads(candidates_path.read_text(encoding="utf-8"))
        decided = candidates_path.with_name("all-decisions.json")
        decisions = json.loads(decided.read_text(encoding="utf-8")) if decided.is_file() else None
    except (OSError, ValueError) as exc:
        print(f"no saved run to read ({candidates_path}): {type(exc).__name__}. "
              "Run `python -m jobscan.pipeline prepare` first.", file=sys.stderr)
        return 1
    if isinstance(decisions, dict):
        decisions = decisions.get("decisions", [])
    # No decisions file (before `finish`, or /tmp wiped): no "scored but not surfaced" figure, it would be false.
    print(report.funnel_text(payload, decisions, cfg["profiles"]) or "Funnel: no counts in this file")
    for profile in cfg["profiles"]:
        named = {q.get("source") for key in ("daily_queries", "weekly_queries")
                 for q in profile.get(key) or [] if isinstance(q, dict)}
        missing = sorted(set(REGISTRY) - named)
        if missing:
            print(f"{profile['id']}: not configured: {', '.join(missing)}")
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data")
    ap.add_argument("--funnel", action="store_true",
                    help="print the last run's funnel and the sources no query names; no network, no quota")
    ap.add_argument("--candidates", default="/tmp/candidates.json",
                    help="with --funnel: the candidates.json that `pipeline prepare` wrote")
    args = ap.parse_args(argv)
    try:
        cfg = load_config(data_root(args.data))
    except ConfigError as exc:
        print(f"config error: {exc}", file=sys.stderr)
        return 2
    if args.funnel:
        return funnel_report(cfg, Path(args.candidates))
    results = {"adzuna": check_adzuna(), "jsearch": check_jsearch("jsearch" in proxied_sources(cfg)),
               "remotive": check_remotive(), "workingnomads": check_workingnomads()}
    for name, (ok, msg) in results.items():
        print(f"{name:8} {msg}")
    return 0 if all(ok for ok, _ in results.values()) else 1


if __name__ == "__main__":
    raise SystemExit(main())
