"""Step 1: collect, normalise, dedupe. No AI, no email, no credentials logged.

Writes candidates.json — the only job data the model ever sees.
"""

import argparse
import json
import os
import sys
import calendar
from datetime import date
from pathlib import Path

from . import clip, clock, guest, layout, queryrecord
from .config import ConfigError, data_root, load_config, secret
from .blacklist import Blacklist
from .cv import catalog
from .layout import moved_path
from .normalize import is_http_url
from .queryrecord import QueryLog
from .sources import REGISTRY, blocked_reason
from .sources._http import SourceError
from .state import Budget, Seen

SECRET_NAMES = ("ADZUNA_APP_ID", "ADZUNA_APP_KEY", "RAPIDAPI_KEY")
HEALTH_OK, HEALTH_EMPTY, HEALTH_FAILED, HEALTH_NOT_RUN = "ok", "empty-unexpectedly", "failed", "not-run"
# A registered source the profile has no query for (ADR-104): reported, never omitted, never a failure.
HEALTH_NOT_CONFIGURED = "not-configured"


def source_health(outcomes: list) -> str:
    """One status per source from its query outcomes (ARCHITECTURE §2b).

    Each outcome is the number of candidates a query returned, or "failed", or "not-run" (blocked,
    or the monthly budget was spent). ok: some query returned something. failed: a query raised and
    none returned anything. empty-unexpectedly: every query ran and returned zero (a silent zero
    breaks "fewer, better", so it is shown, not hidden). not-run: nothing ran.
    """
    if any(isinstance(o, int) and o > 0 for o in outcomes):
        return HEALTH_OK
    if "failed" in outcomes:
        return HEALTH_FAILED
    if any(isinstance(o, int) for o in outcomes):
        return HEALTH_EMPTY
    if outcomes and all(o == HEALTH_NOT_CONFIGURED for o in outcomes):  # a guest never granted a share
        return HEALTH_NOT_CONFIGURED
    return HEALTH_NOT_RUN


def proxied_sources(cfg: dict) -> set[str]:
    """Sources whose credential the environment's proxy adds to the request
    (`auth: proxy` in config.yaml → sources), so no key is in the shell."""
    return {name for name, meta in (cfg.get("sources") or {}).items()
            if isinstance(meta, dict) and meta.get("auth") == "proxy"}


def preflight(root: Path, cfg: dict, pid: str | None = None) -> list[str]:
    """Report readiness without ever printing a secret value."""
    report = []
    proxied = proxied_sources(cfg)
    for name in SECRET_NAMES:
        if name == "RAPIDAPI_KEY" and "jsearch" in proxied and not secret(name):
            report.append(f"  {name}: added by the credential proxy (not checked here)")
        else:
            report.append(f"  {name}: {'ok' if secret(name) else 'missing'}")
    for profile in cfg["profiles"]:
        criteria = root / profile["criteria"]
        report.append(f"  criteria[{profile['id']}]: {'ok' if criteria.is_file() else 'MISSING'}")
    moved_path(root, "state", pid).mkdir(parents=True, exist_ok=True)
    return report


def weekly_due(profile: dict, today: date, force_weekly: bool = False) -> bool:
    return force_weekly or today.weekday() == profile.get("weekly_day", 0)


def queries_for(profile: dict, today: date, force_weekly: bool = False) -> list[dict]:
    """Daily queries, plus the weekly ones on ``weekly_day`` (or always with ``force_weekly``,
    the owner-only flag: budgets, caps and the blacklist still apply downstream)."""
    qs = list(profile.get("daily_queries") or [])
    if weekly_due(profile, today, force_weekly):
        qs += list(profile.get("weekly_queries") or [])
    return qs


def weekly_line(profile: dict, today: date, force_weekly: bool = False) -> str:
    """One line saying whether the weekly set runs, so a skipped set is never silent."""
    weekly = profile.get("weekly_queries") or []
    if not weekly:
        return "weekly queries: none configured"
    if weekly_due(profile, today, force_weekly):
        return f"weekly queries: running {len(weekly)}" + ("" if today.weekday() == profile.get("weekly_day", 0)
                                                           else " (forced)")
    day = profile.get("weekly_day", 0)
    name = calendar.day_abbr[day] if isinstance(day, int) and 0 <= day < 7 else str(day)
    return f"weekly queries: skipped (today is {calendar.day_abbr[today.weekday()]}, weekly_day={name})"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Collect and dedupe job candidates.")
    ap.add_argument("--data", help="path to the private data repo")
    ap.add_argument("--profile", help="collect for this profile only, with its own seen-set and "
                                      "budget (default: the only profile)")
    ap.add_argument("--out", default="candidates.json")
    ap.add_argument("--preflight-only", action="store_true")
    ap.add_argument("--force-weekly", action="store_true",
                    help="OWNER ONLY, never in the routine prompt: add weekly_queries whatever the weekday "
                         "(budgets, caps and the blacklist still apply)")
    args = ap.parse_args(argv)

    try:
        root = data_root(args.data)
        cfg = load_config(root)
    except ConfigError as exc:
        print(f"config error: {exc}", file=sys.stderr)
        return 2

    print("preflight:")
    try:
        if args.profile and args.profile not in {p["id"] for p in cfg["profiles"]}:
            raise ConfigError(f"unknown profile {args.profile!r}")
        for line in preflight(root, cfg, args.profile):
            print(line)
        if args.preflight_only:
            return 0
        tz = clock.timezone_for(cfg, args.profile)
        seen = Seen(root, args.profile, tz)
        pid = args.profile or layout.default_profile(root)
        share = None
        if pid in guest.guests(root):
            share = next((p.get("budget_share") for p in cfg["profiles"] if p["id"] == pid), None) or {}
            if not isinstance(share, dict) or not all(
                    isinstance(k, str) and isinstance(v, int) and not isinstance(v, bool) and v >= 0
                    for k, v in share.items()):
                raise ConfigError(f"profile {pid}: budget_share must map a source name to a "
                                  "non-negative integer")
        budget = Budget(root, cfg.get("budgets", {}), args.profile, tz, share=share, keyed=guest.KEYED_SOURCES)
    except ConfigError as exc:  # several profiles and no state folder to choose from
        print(f"config error: {exc}", file=sys.stderr)
        return 2

    secrets = {name: secret(name) for name in SECRET_NAMES}
    secrets["_proxy"] = proxied_sources(cfg)
    today = clock.today(tz)  # profile timezone, not the container's UTC (ADR-084)
    weekly_notes: list[str] = []

    collected, skipped_seen, errors = {}, 0, []
    notes: list[str] = []  # configuration notes (a guest share never granted): shown apart, never counted as errors
    blocked: dict[str, int] = {}
    outcomes: dict[str, list] = {}  # source -> one entry per query: result count, "failed" or "not-run"
    reasons: dict[str, str] = {}  # source -> short fixed reason it did not run (never job text)
    named: set[str] = set()  # sources some daily or weekly query of a profile in scope names

    log = QueryLog()  # one entry per query and one row per returned job (ADR-106)

    def consider(cand, blacklist) -> str:
        """What became of the job: an entry of queryrecord.COUNTS (checks in this order: seen, url, blacklist, duplicate)."""
        nonlocal skipped_seen
        if cand.candidate_key in seen:
            skipped_seen += 1
            return "already_seen"
        if not is_http_url(cand.url):
            return "no_url"
        if hit := blacklist.match(cand.to_dict()):  # not added to seen: removing the entry later brings the job back
            blocked[hit] = blocked.get(hit, 0) + 1
            return "blacklisted"
        if cand.candidate_key in collected:  # cross-source dedupe
            return "duplicate"
        collected[cand.candidate_key] = cand
        return "new"

    for profile in cfg["profiles"]:
        if args.profile and profile["id"] != args.profile:
            continue
        blacklist = Blacklist.from_config(cfg, profile["id"])
        ptoday = clock.today(clock.timezone_for(cfg, profile))
        note = weekly_line(profile, ptoday, args.force_weekly)
        weekly_notes.append(note)
        for key in ("daily_queries", "weekly_queries"):
            named.update(q["source"] for q in profile.get(key) or [] if isinstance(q, dict) and "source" in q)
        print(note if len(cfg["profiles"]) == 1 else f"[{profile['id']}] {note}")
        for query in queries_for(profile, ptoday, args.force_weekly):
            source = query["source"]
            entry = log.begin(profile["id"], query)
            fetch = REGISTRY.get(source)
            if not fetch:
                errors.append(f"unknown source: {source}")
                log.finish(entry, HEALTH_NOT_RUN)
                continue
            why = blocked_reason(source)
            if why:
                errors.append(f"{source}: {why}")
                reasons.setdefault(source, why)
                outcomes.setdefault(source, []).append(HEALTH_NOT_RUN)
                log.finish(entry, HEALTH_NOT_RUN)
                continue
            if budget.remaining(source) <= 0:
                unset = budget.never_granted(source)
                if unset:  # configuration, not a failure: one note per source, no error line (ADR-107)
                    text = f"{source}: not configured ({unset})"
                    text = text if len(cfg["profiles"]) == 1 else f"[{profile['id']}] {text}"
                    if text not in notes:
                        notes.append(text)
                    outcomes.setdefault(source, []).append(HEALTH_NOT_CONFIGURED)
                    log.finish(entry, HEALTH_NOT_RUN)
                    continue
                stopped = budget.stop_reason(source)
                errors.append(f"{source}: {stopped}, skipped")
                reasons.setdefault(source, stopped)
                outcomes.setdefault(source, []).append(HEALTH_NOT_RUN)
                log.finish(entry, HEALTH_NOT_RUN)
                continue
            try:
                results = fetch(query, profile["id"], secrets)
            except Exception as exc:  # a broken source degrades, never aborts
                errors.append(str(exc) if isinstance(exc, SourceError) else f"{source}: {type(exc).__name__}")
                outcomes.setdefault(source, []).append("failed")
                log.finish(entry, HEALTH_FAILED, exc.kind if isinstance(exc, SourceError) else "error")  # never str(exc)
                continue
            budget.spend(source)
            outcomes.setdefault(source, []).append(len(results))
            countries = getattr(results, "countries", {})
            for cand in results:
                log.note(entry, cand, consider(cand, blacklist), countries.get(cand.candidate_key, ""))
            log.finish(entry, HEALTH_OK, endpoint=getattr(results, "endpoint", ""),
                       location_fields=getattr(results, "location_fields", None))

    # Jobs the owner clipped from pages they saved (jobscan.clip): same filters as any source.
    known = {p["id"] for p in cfg["profiles"]}
    profiles = {p for p in known if not args.profile or p == args.profile}
    clipped = clip.pending(root, seen)
    for pid, cand in clipped:
        if pid in profiles:
            consider(cand, Blacklist.from_config(cfg, pid))
        elif pid not in known:  # another profile's clip waits for its own run and is never named here
            errors.append(f"clip: unknown profile {pid!r}")

    # Every registered source is reported: one the profile names but that did not run today (a weekly
    # set not due) is not-run; one no query names is not-configured.
    health = {name: source_health(o) for name, o in outcomes.items()}
    for name in REGISTRY:
        if name not in health:
            health[name] = HEALTH_NOT_RUN if name in named else HEALTH_NOT_CONFIGURED
    health = dict(sorted(health.items()))
    source_counts = {name: sum(o for o in outs if isinstance(o, int)) for name, outs in sorted(outcomes.items())}

    payload = {
        "generated_on": today.isoformat(),
        "counts": {"new": len(collected), "already_seen": skipped_seen,
                   "blacklisted": sum(blocked.values()), "clipped": len(clipped)},
        "blocked_by": blocked,
        "errors": errors,
        "notes": notes,
        "source_health": health,
        "source_counts": source_counts,
        "sources_run": sorted(n for n, st in health.items() if st not in (HEALTH_NOT_RUN, HEALTH_NOT_CONFIGURED)),
        "weekly": weekly_notes,
        "candidates": [{**c.to_dict(), **({"query_ref": log.refs[k][0], "query_refs": log.refs[k]}
                                          if k in log.refs else {})} for k, c in collected.items()],
        # CV variants per profile: the AI picks one per match from profiles/<id>/cv/<variant>.md
        "cv_variants": {p["id"]: sorted(catalog(root, p)) for p in cfg["profiles"]},
        "queries": log.entries,
        "jobs": log.jobs(),
    }
    Path(args.out).write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    if log.entries:  # career-data keeps it: counts and locations per job, no title, company, URL or text
        queryrecord.write(root, args.profile, payload["generated_on"],
                          {"generated_on": payload["generated_on"], "queries": log.entries, "jobs": log.jobs()})
    budget.save()

    print(f"\nnew: {len(collected)}  already seen: {skipped_seen}  "
          f"blacklisted: {sum(blocked.values())}  errors: {len(errors)}")
    for name, n in sorted(blocked.items()):
        print(f"  - blocked {n} from {name}")
    for err in errors:
        print(f"  ! {err}")
    for line in notes:
        print(f"  note: {line}")
    if health:
        print("sources: " + " · ".join(
            f"{n} {st}" + (f" ({reasons[n]})" if st == HEALTH_NOT_RUN and n in reasons else "")
            for n, st in health.items()))
    for entry in log.entries:
        print("  " + queryrecord.line(entry))
    print(f"wrote {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
