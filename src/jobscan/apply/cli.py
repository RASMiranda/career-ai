"""python -m jobscan.apply <command>

  enqueue     put today's emailable matches into the queue (applies policy)
  approve K…  you approve queued items (K = first 6+ chars of the key)
  skip K…     not interested            done K…   you applied by hand
  track K     record what came back: replied | interview | offer | rejected | withdrawn
  followed-up K…  you sent the follow-up (it stops being listed as due)
  questions   answers to form questions the runner could not fill: prepare | finish | list |
              approve | reject | set. The model drafts, YOU approve; see jobscan/apply/answers.py
  run         process approved items (see modes below)
  summary     markdown/html status for the daily email
  bundle      redacted failure bundle to paste into Claude Code
  blacklist   list | test "Company name"

Modes (config.yaml -> apply.mode):
  off       nothing is queued
  manual    queue only; you apply yourself                      (default)
  assisted  opens a visible browser, fills the form, YOU click submit
  auto      submits unattended, within caps, only if authorization.yaml allows
"""

import argparse
import json
import sys
import time
import uuid
from pathlib import Path

import yaml

from .. import cv, layout
from ..triage import clean
from ..blacklist import Blacklist
from ..config import ConfigError, data_root, load_authorization, load_config
from ..store import FileStore
from . import answers as drafted
from . import authz, faillog, linkedin, policy, runlog, summary, tracker
from .adapters import ApplyFailure, Code, detect_ats, pick_adapter
from .queue import TRACKING, Queue


DESCRIPTION_CHARS = 2500
# Subcommands that act on one profile's queue or answers; main() resolves args.profile for them.
PROFILE_CMDS = {"approve", "skip", "done", "track", "followed-up", "questions", "run", "summary"}


def _applicant(root: Path, profile: dict) -> tuple[dict, dict]:
    """The person behind one profile: its `applicant:` and `answers:` in profile.yaml.

    Empty answers mean "unknown": the form is handed back to the human.
    """
    pid = profile["id"]
    app, answers = profile.get("applicant") or {}, profile.get("answers") or {}
    legacy = [str(p.relative_to(root)) for p in (root / "applicant.yaml",
                                                 root / "profiles" / pid / "applicant.yaml") if p.is_file()]
    hint = f" Move the contents of {legacy[0]} into it; that file is no longer read." if legacy else ""
    missing = [k for k in ("first_name", "last_name", "email") if not app.get(k)]
    if missing:
        raise ConfigError(f"profiles/{pid}/profile.yaml: applicant is missing "
                          f"{', '.join(missing)} (see profile.example.yaml).{hint}")
    return app, answers


def _known_applicants(root: Path, cfg: dict) -> dict[str, tuple[dict, dict]]:
    """Every profile with a usable applicant; the rest are reported by the caller."""
    found = {}
    for profile in cfg["profiles"]:
        try:
            found[profile["id"]] = _applicant(root, profile)
        except ConfigError:
            pass
    return found


def _cv_for(item: dict, root: Path, cfg: dict) -> str | None:
    """The CV the AI chose for this job, else the profile's default."""
    profile = cv.profile_by_id(cfg, item.get("profile"))
    if profile is None:
        return None
    variant = item.get("cv") or cv.settings(profile)["default"]
    if not variant:
        return None
    path = cv.find(cv.local_files(root, profile), variant)
    if path is None or not path.is_file():
        raise ApplyFailure(Code.CV_MISSING, f"CV variant {variant!r} not found", "prepare")
    return str(path)


GUEST_REFUSAL = ("profile {pid!r} is scan-only: authorization.yaml needs application_submission."
                 "apply_allowed: true before any apply command works for it. Refusing.")


def _refuse_guest(pid, auth) -> bool:
    """Print the refusal and return True when this profile may not use an apply command (issue #170)."""
    if authz.apply_allowed(auth):
        return False
    print("error: " + GUEST_REFUSAL.format(pid=pid), file=sys.stderr)
    return True


def cmd_enqueue(args, root, cfg, auth):
    """Queue the emailable decisions. A row's own profile is authoritative; --profile never overrides it.

    Every row is resolved and checked before any queue is read for writing, so a refusal writes nothing.
    Authorization is read per row, for that row's profile (ADR-042, ADR-075 d, ADR-078 e).
    """
    flag = getattr(args, "profile", None)
    if all(policy.apply_cfg(cfg, p["id"])["mode"] == "off" for p in cfg["profiles"]):
        print("apply.mode is off — nothing queued")
        return 0
    if flag:
        policy.apply_cfg(cfg, flag)                     # an unknown id is a ConfigError
    cands = {c["candidate_key"]: c for c in
             json.loads(Path(args.candidates).read_text(encoding="utf-8"))["candidates"]}
    decisions = json.loads(Path(args.decisions).read_text(encoding="utf-8"))
    decisions = decisions.get("decisions", []) if isinstance(decisions, dict) else decisions

    rows = []                                           # (profile id, decision, candidate)
    for d in decisions:
        key = d["candidate_key"]
        if d["disposition"] != "email" or key not in cands:
            continue
        c = cands[key]
        own = c.get("profile")
        if flag and own and own != flag:
            raise ConfigError(f"candidate {key} names profile {own!r} but --profile is {flag!r}: "
                              "refusing the whole file, nothing queued")
        pid = own or flag or layout.default_profile(root)   # several profiles, no id: ConfigError
        policy.apply_cfg(cfg, pid)                      # an unknown row profile is a ConfigError
        rows.append((pid, d, c))

    queues, auths, added = {}, {}, {"approved": 0, "queued": 0, "skipped": 0}
    for pid, d, c in rows:
        key = d["candidate_key"]
        acfg = policy.apply_cfg(cfg, pid)
        if acfg["mode"] == "off":
            continue
        q = queues.setdefault(pid, Queue(root, pid))
        if q.has(key):
            continue
        if pid not in auths:
            auths[pid] = load_authorization(root, pid)
        if authz.scan_only(auths[pid]):
            print(f"note: profile {pid!r} is scan-only (no apply_allowed): not queued")
            continue
        item = {"title": c["title"], "company": c["company"], "url": c["url"],
                "source": c["source"], "fit": d["fit"], "tier": d["tier"],
                "confidence": d["confidence"], "profile": pid,
                "cv": d.get("cv") or ""}
        # Kept so `jobscan.kit` can draft from the posting later, without a new collect.
        extra = {"description": clean(c.get("description"))[:DESCRIPTION_CHARS],
                 "why": d.get("why", ""), "caution": d.get("caution", "")}
        bl = Blacklist.from_config(cfg, pid)
        status, notes = policy.initial_status(item, acfg, auths[pid], q, bl)
        q.add(key, {**item, **extra, "status": status, "policy_notes": notes,
                    "approval": "policy" if status == "approved" else None})
        added[status] += 1
    for q in queues.values():
        q.save()
    print(f"enqueued: {added}")
    return 0


def _mark(args, root, status):
    q = Queue(root, args.profile)
    for prefix in args.keys:
        key = q.resolve(prefix)
        extra = {"approval": "user"} if status == "approved" else {}
        q.set(key, status, **extra)
        print(f"{status}: {q.items[key]['title']} — {q.items[key]['company']}")
    q.save()
    return 0


def cmd_track(args, root, cfg, auth):
    q = Queue(root, args.profile)
    key = q.resolve(args.key)
    try:
        item = tracker.track(q, key, args.status, args.note or "", args.follow_up or "")
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    q.save()
    print(f"{item['status']}: {item['title']} — {item['company']}")
    return 0


def cmd_followed_up(args, root, cfg, auth):
    q, status = Queue(root, args.profile), 0
    for prefix in args.keys:
        try:
            item = tracker.mark_followed_up(q, q.resolve(prefix))
        except (ValueError, KeyError) as exc:
            print(f"error: {exc}", file=sys.stderr)
            status = 2
            continue
        print(f"followed up: {item['title']} — {item['company']}")
    q.save()
    return status


def cmd_questions(args, root, cfg, auth):
    try:
        return drafted.run(args, root, cfg, _known_applicants(root, cfg))
    except drafted.AnswerError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


def cmd_run(args, root, cfg, auth):
    acfg = policy.apply_cfg(cfg, getattr(args, "profile", None))
    mode = args.mode or acfg["mode"]
    if mode in ("off", "manual"):
        print(f"mode is {mode!r}: nothing to run. Use --mode assisted, or set apply.mode.")
        return 0
    if mode == "auto" and not args.dry_run and not policy.auto_switch_on(auth):
        print("auto mode needs authorization.yaml → application_submission."
              "master_switch: true AND acknowledged_on: <date>. Refusing.", file=sys.stderr)
        return 2

    applicants = _known_applicants(root, cfg)
    secrets = [a.get(k, "") for a, _ in applicants.values()
               for k in ("first_name", "last_name", "email", "phone")]
    only = getattr(args, "profile", None)  # None: the only profile (several profiles: ConfigError)
    flog, q, store = faillog.FailureLog(root, secrets), Queue(root, only), drafted.AnswerStore(root, only)
    fstore = FileStore(root)
    runs = runlog.RunLog(fstore, file=layout.moved_name(root, runlog.FILE, only))
    cooldown_file = layout.moved_name(root, linkedin.COOLDOWN_FILE, only)
    submit = mode == "auto" and not args.dry_run
    headless = (mode == "auto" or args.dry_run) and not args.headed
    quota = policy.remaining_quota(acfg, q) if submit else 10**6
    limit = min(quota, args.limit or 10**6)
    if submit and quota == 0:
        print("daily/weekly submission cap reached — nothing to do")
        return 0

    run_id = uuid.uuid4().hex[:8]
    approved = sorted((i for i in q.by_status("approved") if not only or i.get("profile") == only),
                      key=lambda i: -i.get("fit", 0))
    for pid in sorted({i.get("profile") for i in approved} - set(applicants)):
        profile = cv.profile_by_id(cfg, pid)
        try:
            if profile is None:
                raise ConfigError(f"profiles/{pid}/profile.yaml not found")
            _applicant(root, profile)
        except ConfigError as exc:
            print(f"  SKIPPED profile {pid!r}: {exc}", file=sys.stderr)
    todo = [i for i in approved if i.get("profile") in applicants][:limit]
    if approved and not todo:
        return 2        # approved jobs exist but none has a usable applicant.yaml

    print(f"run {run_id}: mode={mode} dry_run={args.dry_run} items={len(todo)}")
    cooling = submit and linkedin.cooldown_active(fstore, file=cooldown_file)
    if cooling:
        print("LinkedIn is in cooldown after a warning page: LinkedIn items wait")
    halted = False

    for n, item in enumerate(todo):
        key, t0 = item["candidate_key"], time.time()
        label = f"{item['title']} — {item['company']}"
        record = runs.start(run_id, item["url"])
        outcome = "already_applied"
        hold = _hold_reason(item, q, acfg, auth, submit, cooling)
        if policy.already_applied(item):      # dedup: an applied_at record is never submitted again
            print(f"  already applied {label}")
        elif hold:
            outcome = "held"
            print(f"  held       {label} → {hold}")
        else:
            try:
                if Blacklist.from_config(cfg, item.get("profile")).match(item):
                    raise ApplyFailure(Code.BLOCKED_BY_POLICY, "company is blacklisted", "gate")
                adapter = pick_adapter(item["url"], policy.allowed_adapters(acfg, auth))
                if adapter is None:
                    raise ApplyFailure(Code.NO_ADAPTER, "no adapter for host", "gate")
                applicant, answers = applicants[item["profile"]]
                answers = drafted.answers_for(store, item["profile"], key, answers)   # approved ones; yours win
                result = adapter.apply(item, applicant, answers, _cv_for(item, root, cfg),
                                       submit=submit, headless=headless, hold=mode == "assisted")
                outcome = result.status
                attempt = {"run": run_id, "outcome": result.status}
                if result.status == "submitted":
                    # Proof is the /confirmation page; the record keeps when and where it was confirmed.
                    attempt.update(applied_at=result.applied_at, confirmation_url=result.confirmation_url)
                    q.set(key, "submitted", applied_at=result.applied_at, confirmation_url=result.confirmation_url)
                    print(f"  submitted  {label}")
                elif args.dry_run:
                    print(f"  dry-run ok {label} (fields: {len(result.filled)})")
                else:
                    q.set(key, "filled"); print(f"  filled     {label}")
                item["attempts"].append(attempt)
            except ApplyFailure as fail:
                _record_failure(flog, q, item, fail, mode, run_id, t0, args.dry_run)
                outcome = fail.code
                print(f"  FAILED     {label} → {fail.code}")
                if fail.code == Code.LINKEDIN_CHALLENGE and not args.dry_run:
                    until = linkedin.start_cooldown(fstore, authz.linkedin_cooldown_days(auth), file=cooldown_file)
                    print(f"  HALTED: LinkedIn cooldown until {until}. Nothing else is tried this run.")
                    halted = True
            except Exception as exc:  # never let one job abort the batch
                fail = ApplyFailure(Code.INTERNAL, type(exc).__name__, "run")
                _record_failure(flog, q, item, fail, mode, run_id, t0, args.dry_run)
                outcome = Code.INTERNAL
                print(f"  FAILED     {label} → INTERNAL ({type(exc).__name__})")
        q.save()                              # the queue first: a failed run-log write must not lose a submit
        try:
            runs.finish(record, outcome)
        except (OSError, ValueError) as exc:
            print(f"  run log not written ({type(exc).__name__})", file=sys.stderr)
        if halted:
            break
        if submit and n < len(todo) - 1:
            time.sleep(acfg["delay_seconds"])
    return 0


def _hold_reason(item, q, acfg, auth, submit, cooling) -> str | None:
    """Why a submit run must not start this item now, or None. Caps and cooldown are read live."""
    if not submit:
        return None
    ats = detect_ats(item["url"])
    if policy.remaining_quota(acfg, q) == 0:
        return "daily/weekly cap reached"
    if ats == linkedin.ADAPTER:
        if cooling:
            return "LinkedIn cooldown after a warning page"
        caps = authz.linkedin_caps(auth)
        if policy.remaining_quota(acfg, q, linkedin.ADAPTER, caps) == 0:
            return "LinkedIn's own daily or weekly cap reached"
    else:
        caps = acfg["auto"]
    if policy.recently_applied(q, item.get("company", ""), caps["one_per_company_days"]):
        return (f"already applied to {item.get('company', 'this company')} "
                f"in the last {caps['one_per_company_days']} days")
    return None


def _record_failure(flog, q, item, fail, mode, run_id, t0, dry_run):
    flog.write({
        "run_id": run_id, "candidate_key": item["candidate_key"],
        "company": item["company"], "title": item["title"], "url": item["url"],
        "ats": detect_ats(item["url"]), "adapter": detect_ats(item["url"]),
        "mode": "dry-run" if dry_run else mode, "step": fail.step,
        "error_code": fail.code, "message": fail.message, "details": fail.details,
        "duration_ms": int((time.time() - t0) * 1000),
    }, item.get("profile"))
    item["attempts"].append({"run": run_id, "outcome": "failed", "error_code": fail.code})
    if not dry_run:
        status = "consent_pending" if fail.code == Code.CONSENT_PENDING else "failed"
        q.set(item["candidate_key"], status, error_code=fail.code, error_message=fail.message)


def cmd_summary(args, root, cfg, auth):
    q = Queue(root, args.profile)
    wait = policy.apply_cfg(cfg, args.profile)["follow_up_days"]
    md = summary.render_markdown(q, args.days, wait)
    if args.html:
        Path(args.html).write_text(summary.render_html(q, args.days, follow_up_days=wait), encoding="utf-8")
    out = layout.moved_path(root, "reports/applications.md", args.profile)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(md, encoding="utf-8")
    print(md)
    return 0


def cmd_bundle(args, root, cfg, auth):
    entries = faillog.FailureLog(root).read_since(args.days, getattr(args, "profile", None))
    if not entries:
        print("no failures in that window")
        return 0
    text = faillog.bundle(entries)
    Path(args.out).write_text(text, encoding="utf-8")
    print(f"wrote {args.out} ({len(entries)} failures) — paste it into Claude Code in career-ai")
    return 0


def cmd_blacklist(args, root, cfg, auth):
    bl = Blacklist.from_config(cfg)
    if args.action == "list":
        for e in bl.entries:
            print(f"- {e['name']}  aliases={sorted(e['squashed'])}  domains={e['domains']}")
        return 0
    hit = bl.match({"company": args.name, "url": args.url or ""})
    print(f"BLOCKED by {hit}" if hit else "not blacklisted")
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="jobscan.apply", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data")
    sub = ap.add_subparsers(dest="cmd", required=True)
    # --profile on every subcommand that acts on one profile's queue or answers (issue: apply --profile).
    prof = argparse.ArgumentParser(add_help=False)
    prof.add_argument("--profile", help="the profile to act on (default: the only profile; required with several)")

    p = sub.add_parser("enqueue", parents=[prof])
    p.add_argument("--candidates", default="candidates.json")
    p.add_argument("--decisions", default="decisions.json")
    for name in ("approve", "skip", "done"):
        sub.add_parser(name, parents=[prof]).add_argument("keys", nargs="+")
    p = sub.add_parser("track", parents=[prof])
    p.add_argument("key")
    p.add_argument("--status", required=True, choices=list(TRACKING))
    p.add_argument("--note", help="one line for yourself, e.g. 'recruiter call Thursday'")
    p.add_argument("--follow-up", metavar="YYYY-MM-DD", help="remind me on this date instead of the default wait")
    sub.add_parser("followed-up", parents=[prof]).add_argument("keys", nargs="+")
    p = sub.add_parser("questions")
    qs = p.add_subparsers(dest="action", required=True)
    work = argparse.ArgumentParser(add_help=False)
    work.add_argument("--work", default="/tmp", help="where questions-request.json and answers-draft.json live")
    q = qs.add_parser("prepare", parents=[work, prof])
    q.add_argument("--days", type=int, default=30, help="failures from the last N days (default %(default)s)")
    q.add_argument("--limit", type=int, default=drafted.DEFAULT_LIMIT)
    qs.add_parser("finish", parents=[work, prof])
    q = qs.add_parser("list", parents=[prof])
    q.add_argument("--status", choices=[*drafted.STATUSES, "waiting", "all"], default="waiting",
                   help="waiting = proposed + needs_owner (default)")
    q = qs.add_parser("approve", parents=[prof])
    q.add_argument("keys", nargs="*")
    q.add_argument("--all", action="store_true", help="approve every proposed answer")
    qs.add_parser("reject", parents=[prof]).add_argument("keys", nargs="+")
    q = qs.add_parser("set", parents=[prof])
    q.add_argument("key")
    q.add_argument("text", help="your own answer")
    p = sub.add_parser("run")
    p.add_argument("--mode", choices=["assisted", "auto"])
    p.add_argument("--dry-run", action="store_true", help="fill forms, never submit")
    p.add_argument("--headed", action="store_true", help="show the browser")
    p.add_argument("--limit", type=int)
    p.add_argument("--profile", help="run this profile's queue only (default: the only profile)")
    p = sub.add_parser("summary", parents=[prof])
    p.add_argument("--html")
    p.add_argument("--days", type=int, default=7)
    p = sub.add_parser("bundle")
    p.add_argument("--days", type=int, default=14)
    p.add_argument("--profile", help="only this profile's failures (default: all)")
    p.add_argument("--out", default="failures.md")
    p = sub.add_parser("blacklist")
    p.add_argument("action", choices=["list", "test"])
    p.add_argument("name", nargs="?", default="")
    p.add_argument("--url")
    args = ap.parse_args(argv)

    try:
        root = data_root(args.data)
        cfg = load_config(root)
        pid = None
        if args.cmd in PROFILE_CMDS:                    # one id, or ConfigError with several
            pid = layout.default_profile(root, getattr(args, "profile", None))
            if args.cmd != "run":                       # run keeps its own None-means-all-approved semantics
                args.profile = pid
        # Every command that changes a queue or an answer reads authorization here and refuses a scan-only
        # profile before any work. enqueue reads it per row; summary (read-only), blacklist and bundle need none.
        guarded = args.cmd in PROFILE_CMDS - {"summary"}
        auth = load_authorization(root, pid) if guarded else None
        if guarded and _refuse_guest(pid, auth):
            return 2
        if args.cmd in ("approve", "skip", "done"):
            return _mark(args, root, {"approve": "approved", "skip": "skipped", "done": "done"}[args.cmd])
        return {"enqueue": cmd_enqueue, "run": cmd_run, "summary": cmd_summary,
                "bundle": cmd_bundle, "blacklist": cmd_blacklist, "track": cmd_track,
                "followed-up": cmd_followed_up, "questions": cmd_questions}[args.cmd](args, root, cfg, auth)
    except (ConfigError, KeyError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
