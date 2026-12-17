"""Step 4: render the report and the email body, then update state.

All external text is HTML-escaped and every link is checked to be http(s)
before it reaches the template: job descriptions are untrusted input.
"""

import argparse
import html
import json
import re
import sys
from datetime import date
from pathlib import Path

from .apply.queue import Queue
from .apply.policy import apply_cfg
from .decide import repo_slug
from .apply.summary import count_failures, render_failures
from .apply.summary import render_html as render_applications
from . import clock, feedback, layout
from .config import ConfigError, data_root, load_authorization, load_config, recipients
from .layout import moved_path
from .normalize import is_http_url
from .state import Journal, Seen

PENDING_FIT_FLOOR = 70
PENDING_LIMIT = 6


def _bucket(candidates: dict, decisions: list, profiles: list | None = None) -> tuple[list, list]:
    """Split decisions into matches and "to verify" items.

    Each candidate's profile may set ``pending_fit_floor`` and ``pending_limit``
    (profile.yaml); the module defaults apply when it does not.
    """
    cand = {c["candidate_key"]: c for c in candidates["candidates"]}
    settings = {p["id"]: p for p in profiles or []}
    matches, pending = [], {}
    for d in decisions:
        c = cand.get(d["candidate_key"])
        if not c:
            continue
        row = {**c, **d}
        prof = settings.get(c.get("profile"), {})
        if d["disposition"] == "email":
            matches.append(row)
        elif (d["disposition"] == "low-confidence"
              and d["fit"] >= prof.get("pending_fit_floor", PENDING_FIT_FLOOR)
              and is_http_url(c.get("url", ""))):
            pending.setdefault(c.get("profile"), []).append(row)
    matches.sort(key=lambda r: r["fit"], reverse=True)
    shown = []
    for pid, rows in pending.items():
        rows.sort(key=lambda r: r["fit"], reverse=True)
        shown += rows[:settings.get(pid, {}).get("pending_limit", PENDING_LIMIT)]
    shown.sort(key=lambda r: r["fit"], reverse=True)
    return matches, shown


def health_text(health: dict | None) -> str:
    """One line per run: each source's status (collect's ``source_health``). Empty when there is none."""
    if not health:
        return ""
    return "Sources: " + " · ".join(f"{name} {status.replace('-', ' ')}"  # token "not-configured" shows as words
                                    for name, status in sorted(health.items()))


_SOURCE_NAME = re.compile(r"^[a-z0-9_-]{1,40}$")


def _count(value) -> int:
    return value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else 0


def funnel_text(candidates: dict, decisions: list | None, profiles: list | None = None) -> str:
    """One line of counts and fixed labels: what each stage removed (ADR-104). Never job text: a source
    name is shown only when it looks like an identifier. Missing keys (an older payload) are skipped;
    "" when nothing is known. ``decisions`` None means they are not known: no "scored but not surfaced".
    ``profiles`` gives each profile's own pending floor and limit, as the email applies them."""
    triage_part = candidates.get("triage") or {}
    by_source = triage_part.get("by_source")
    counts = candidates.get("counts") or {}
    parts = []
    if isinstance(by_source, dict) and by_source:
        rows = {str(n): r for n, r in by_source.items() if isinstance(r, dict)}
        for name in sorted(rows):
            if _SOURCE_NAME.match(name):
                r = rows[name]
                parts.append(f"{name} {_count(r.get('collected'))} collected / "
                             f"{_count(r.get('auto_discarded'))} auto-discarded / {_count(r.get('to_score'))} scored")
        total = {k: sum(_count(r.get(k)) for r in rows.values()) for k in ("collected", "auto_discarded", "to_score")}
        parts.append(f"total {total['collected']} collected / {total['auto_discarded']} auto-discarded / "
                     f"{total['to_score']} scored")
    dropped = [f"{_count(counts[k])} {label}" for k, label in (("already_seen", "already seen"),
                                                              ("blacklisted", "blacklisted")) if k in counts]
    if dropped:
        parts.append("dropped before scoring: " + ", ".join(dropped))
    if isinstance(by_source, dict) and by_source and decisions is not None:
        scored = sum(_count(r.get("to_score")) for r in by_source.values() if isinstance(r, dict))
        matches, pending = _bucket({"candidates": candidates.get("candidates") or []}, decisions, profiles)
        parts.append(f"{max(0, scored - len(matches) - len(pending))} scored but not surfaced")
    return "Funnel: " + " · ".join(parts) if parts else ""


def render_markdown(day: str, matches: list, pending: list, errors: list,
                    health: dict | None = None, funnel: str = "", notes: list | None = None) -> str:
    lines = [f"# Job scan — {day}", "",
             f"{len(matches)} match(es), {len(pending)} to verify.", ""]
    if health_text(health):
        lines += [health_text(health), ""]
    if funnel and matches:
        lines += [funnel, ""]
    if not matches:
        lines += ["_No confirmed matches today._", ""]
        if funnel:
            lines += [funnel, ""]
    for m in matches:
        lines += [
            f"## {m['title']} — {m['company']}",
            f"- **Fit** {m['fit']} ({m['confidence']} confidence) · {m['tier']}",
            f"- **Where** {m.get('location') or 'n/a'} · {m.get('contract_type') or 'n/a'}"
            + (f" · {m['salary']}" if m.get("salary") else ""),
            f"- **Why** {m['why']}",
            f"- **Caution** {m.get('caution') or '—'}",
            f"- **Next** {m.get('next_action') or '—'}"
            + (f" · **CV** {m['cv']}" if m.get("cv") else ""),
            f"- **Link** {m['url']} ({m['source']})", "",
        ]
    if pending:
        lines += ["## To verify (thin source data)", ""]
        lines += [f"- {p['title']} — {p['company']} · fit {p['fit']} · {p['url']}"
                  for p in pending] + [""]
    if notes:  # configuration, not failures: a guest source that was never granted a share
        lines += ["## Not configured", ""] + [f"- {n}" for n in notes] + [""]
    if errors:
        lines += ["## Run notes", ""] + [f"- {e}" for e in errors] + [""]
    lines += ["---", "_Nothing was submitted or sent on your behalf._"]
    return "\n".join(lines)


def _own_notes(notes: list, pid: str) -> list:
    """One profile's email shows its own "[id] ..." notes and any without a prefix, never another profile's."""
    return [n for n in notes if n.startswith(f"[{pid}] ") or not n.startswith("[")]


def _card(row: dict) -> str:
    e = html.escape
    url = row["url"] if is_http_url(row.get("url", "")) else ""
    link = f'<a href="{e(url)}" style="color:#0b5cad">Open posting</a>' if url else "no link"
    meta = " · ".join(filter(None, [e(row.get("location") or ""),
                                    e(row.get("contract_type") or ""),
                                    e(row.get("salary") or ""),
                                    e(f"CV: {row['cv']}") if row.get("cv") else ""]))
    return (
        '<div style="border:1px solid #ddd;border-radius:8px;padding:12px;margin:0 0 12px">'
        f'<div style="font-weight:600;font-size:15px">{e(row["title"])}</div>'
        f'<div style="color:#555">{e(row["company"])}{" · " + meta if meta else ""}</div>'
        f'<div style="margin:8px 0"><b>Fit {row["fit"]}</b> '
        f'({e(row["confidence"])}) · {e(row.get("tier",""))}</div>'
        f'<div>{e(row["why"])}</div>'
        + (f'<div style="color:#8a6d3b;margin-top:6px">⚠ {e(row["caution"])}</div>'
           if row.get("caution") else "")
        + f'<div style="margin-top:8px">{link}</div></div>'
    )


def render_email(day: str, matches: list, pending: list, extra_html: str = "", urgent_html: str = "",
                 repo: str = feedback.DEFAULT_REPO, health: dict | None = None, funnel: str = "",
                 notes: list | None = None) -> str:
    """``urgent_html`` (applications to do by hand) goes first: it is the part that needs you today.
    ``health`` (per-source status) is shown under the counts, so a silent empty source is seen.
    ``funnel`` (what each stage removed) is escaped as a whole and sits in the footer, empty scan included."""
    body = [f'<div style="font-family:system-ui,Segoe UI,Arial,sans-serif;max-width:640px">',
            f'<h2 style="margin:0 0 4px">Job scan · {html.escape(day)}</h2>',
            f'<p style="color:#666;margin:0 0 16px">{len(matches)} match(es), '
            f'{len(pending)} to verify.</p>']
    if health_text(health):
        body.append(f'<p style="color:#666;margin:-8px 0 16px;font-size:13px">'
                    f'{html.escape(health_text(health))}</p>')
    if notes:  # configuration, not failures: one short line per source and profile
        body.append('<ul style="color:#666;margin:-8px 0 16px;padding-left:18px;font-size:13px">'
                    + "".join(f"<li>{html.escape(n)}</li>" for n in notes) + "</ul>")
    if urgent_html:
        body.append(urgent_html)
    body += [_card(m) for m in matches] or ['<p>No confirmed matches today.</p>']
    if pending:
        body.append('<h3>To verify</h3>')
        body += [_card(p) for p in pending]
    body.append(extra_html)
    body.append(feedback.links_html(day, repo))
    if funnel:
        body.append(f'<p style="color:#666;margin:16px 0 0;font-size:12px">{html.escape(funnel)}</p>')
    body.append('<p style="color:#888;font-size:12px;margin-top:20px">'
                'Automated scan. Applications are only ever submitted if you enabled it; see the Applications section.</p></div>')
    return "\n".join(body)


def build_deliveries(day: str, cfg: dict, candidates: dict, decisions: list,
                     queue: Queue | None = None, out_dir: Path = Path("."),
                     decision_repo: str | None = None) -> list[dict]:
    """One email per profile, addressed only to that profile's notify.email.

    Writes ``email-<profile>.html`` and returns the delivery manifest. ``send`` is
    False when the profile has nothing to report, so no email goes out.
    """
    deliveries = []
    for profile in cfg["profiles"]:
        pid = profile["id"]
        own = {"candidates": [c for c in candidates["candidates"] if c.get("profile") == pid]}
        matches, pending = _bucket(own, decisions, [profile])
        wait = int(profile.get("follow_up_days") or apply_cfg(cfg, pid)["follow_up_days"])
        apps = render_applications(queue, profile=pid, follow_up_days=wait, failures=False,
                                   decision_repo=decision_repo) if queue else ""
        repo = (cfg.get("feedback") or {}).get("repo") or feedback.DEFAULT_REPO
        urgent = render_failures(queue, pid, repo=repo, decision_repo=decision_repo) if queue else ""
        by_hand = count_failures(queue, pid) if queue else 0
        body = out_dir / f"email-{pid}.html"
        body.write_text(render_email(day, matches, pending, apps, urgent, repo,
                                     candidates.get("source_health"), funnel_text(candidates, decisions, [profile]),
                                     _own_notes(candidates.get("notes") or [], pid)),
                        encoding="utf-8")
        deliveries.append({
            "profile": pid,
            "to": recipients(profile),
            "subject": f"[Job Scan] {day} — {len(matches)} matches"
                       + (f" — ⚠ {by_hand} to apply by hand" if by_hand else ""),
            "body": str(body),
            "matches": len(matches),
            "pending": len(pending),
            "apply_by_hand": by_hand,
            # A failed application always produces an email, even on a day with no new matches.
            "send": bool(matches or pending or apps or urgent),
        })
    return deliveries


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Render report and email; update state.")
    ap.add_argument("--data")
    ap.add_argument("--profile", help="profile whose state and reports are written "
                                      "(default: the only profile)")
    ap.add_argument("--candidates", default="candidates.json")
    ap.add_argument("--decisions", default="decisions.json")
    ap.add_argument("--out-dir", default=".",
                    help="where email-<profile>.html and deliveries.json are written")
    ap.add_argument("--commit", action="store_true",
                    help="persist seen-state and journal (omit for a dry run)")
    args = ap.parse_args(argv)

    try:
        root = data_root(args.data)
        cfg = load_config(root)
        load_authorization(root, layout.default_profile(root, args.profile))
    except ConfigError as exc:
        print(f"config error: {exc}", file=sys.stderr)
        return 2

    candidates = json.loads(Path(args.candidates).read_text(encoding="utf-8"))
    decisions = json.loads(Path(args.decisions).read_text(encoding="utf-8"))
    if isinstance(decisions, dict):
        decisions = decisions.get("decisions", [])

    tz = clock.timezone_for(cfg, args.profile)
    day = candidates.get("generated_on") or clock.today(tz).isoformat()
    try:
        journal = Journal(root, args.profile)
        report_file = moved_path(root, f"reports/{day}.md", args.profile)
    except ConfigError as exc:  # several profiles and nothing to choose one from
        print(f"config error: {exc}", file=sys.stderr)
        return 2
    if journal.has_open_send():
        print("a previous delivery is stuck in 'sending' — review it by hand first",
              file=sys.stderr)
        return 1

    if args.profile:  # one profile's run builds only that profile's email and deliveries
        cfg["profiles"] = [p for p in cfg["profiles"] if p["id"] == args.profile]
    matches, pending = _bucket(candidates, decisions, cfg["profiles"])

    md = render_markdown(day, matches, pending, candidates.get("errors", []),
                         candidates.get("source_health"), funnel_text(candidates, decisions, cfg["profiles"]),
                         candidates.get("notes", []))
    report_file.parent.mkdir(parents=True, exist_ok=True)
    report_file.write_text(md, encoding="utf-8")
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    deliveries = build_deliveries(day, cfg, candidates, decisions, Queue(root, args.profile), out_dir, repo_slug(root))
    (out_dir / "deliveries.json").write_text(json.dumps(deliveries, indent=2), encoding="utf-8")

    print(f"report: {report_file.relative_to(root).as_posix()}")
    print(f"deliveries: {out_dir / 'deliveries.json'}")
    for d in deliveries:
        status = f"send to {', '.join(d['to']) or 'NOBODY'}" if d["send"] else "nothing to send"
        print(f"  {d['profile']}: {d['matches']} match(es), {d['pending']} to verify"
              f" · {d['body']} · {status}")
    print(f"matches: {len(matches)}  to verify: {len(pending)}")

    if not args.commit:
        print("dry run — state not written (pass --commit after the email is sent)")
        return 0

    seen = Seen(root, args.profile, tz)
    for row in [*matches, *pending]:
        seen.add(row["candidate_key"], row["title"], row["company"])
    for c in candidates["candidates"]:
        seen.add(c["candidate_key"], c["title"], c["company"])
    seen.save()
    journal.record(day, "completed", matches=len(matches), pending=len(pending))
    journal.save()
    print("state committed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
