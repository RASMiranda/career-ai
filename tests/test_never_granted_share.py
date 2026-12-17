"""Issue #181: a guest source that was never granted a budget share is "not configured", not a source error.
Offline: fake sources, pinned clock, synthetic data. `remaining` (access, ADR-107) must not change."""

import json
from datetime import datetime, timezone

import pytest
import yaml

from jobscan import clock, collect, pipeline, report
from jobscan.models import Candidate
from jobscan.sources import REGISTRY
from jobscan.state import Budget
from profile_helpers import ensure_profile, write_profile
from test_pipeline import cand as pcand, git, make_repo

SUN_2339 = datetime(2026, 11, 29, 23, 39, tzinfo=timezone.utc)   # Mon 06:39 Bangkok, month 2026-11
MONTH = "2026-11"
OWNER_AUTH = {"active": True, "application_submission": {"apply_allowed": True}}
NOTE_NO_SHARE = "adzuna: not configured (no share set)"


def pin(monkeypatch):
    monkeypatch.setattr(clock, "utcnow", lambda: SUN_2339)


def fake_cand(source, n=1):
    return Candidate(candidate_key=f"{source}-{n}", profile="a", source=source, title="Job",
                     company="Co", url=f"https://example.test/{source}/{n}")


@pytest.fixture
def fakes(monkeypatch):
    calls = []
    for name in ("arbeitnow", "adzuna", "jsearch"):
        monkeypatch.setitem(REGISTRY, name, lambda q, p, s=None, n=name: calls.append(n) or [fake_cand(n)])
    monkeypatch.setattr(collect, "blocked_reason", lambda source: None)
    return calls


def two_profiles(tmp_path, weekly, budgets=None, guest_extra=None, owner_spent=None):
    """Owner ``p`` and guest ``a`` (scan-only). Both run the same daily and weekly queries."""
    (tmp_path / "config.yaml").write_text(yaml.safe_dump({"sources": {}, "budgets": budgets or {}}), encoding="utf-8")
    for pid, auth, extra in (("p", OWNER_AUTH, {}), ("a", {"active": True}, guest_extra or {})):
        write_profile(tmp_path, pid, {"daily_queries": [{"source": "arbeitnow", "query": "java"}],
                                      "weekly_queries": weekly, **extra})
        (tmp_path / f"profiles/{pid}/authorization.yaml").write_text(yaml.safe_dump(auth), encoding="utf-8")
    if owner_spent:
        state = tmp_path / "profiles/p/state/job-scan-budget.json"
        state.parent.mkdir(parents=True, exist_ok=True)
        state.write_text(json.dumps({MONTH: owner_spent}), encoding="utf-8")
    return tmp_path


def queries(source, n):
    return [{"source": source, "query": f"q{i}"} for i in range(n)]


def run_collect(root, capsys, profile):
    out = root / f"candidates-{profile}.json"
    assert collect.main(["--data", str(root), "--profile", profile, "--out", str(out)]) == 0
    return json.loads(out.read_text(encoding="utf-8")), capsys.readouterr().out


# ---- Budget.never_granted ---------------------------------------------------------------------

def budget_data(tmp_path):
    ensure_profile(tmp_path, "p")
    ensure_profile(tmp_path, "a")
    return tmp_path


def spend_as_owner(data, source, n):
    owner = Budget(data, {source: 10}, "p")
    owner.spend(source, n)
    owner.save()


def test_never_granted_names_an_absent_share_and_an_explicit_zero(tmp_path, monkeypatch):
    pin(monkeypatch)
    data = budget_data(tmp_path)
    assert Budget(data, {"jsearch": 10}, "a", share={}).never_granted("jsearch") == "no share set"
    assert Budget(data, {}, "a", share={}, keyed=("adzuna",)).never_granted("adzuna") == "no share set"
    assert Budget(data, {"jsearch": 10}, "a", share={"jsearch": 0}).never_granted("jsearch") == "share set to 0"
    assert Budget(data, {"jsearch": 10}, "a", share={"adzuna": 3}).never_granted("jsearch") == "no share set"


def test_never_granted_is_none_for_a_used_up_share_a_spent_pool_and_the_owner(tmp_path, monkeypatch):
    pin(monkeypatch)
    data = budget_data(tmp_path)
    used = Budget(data, {"jsearch": 10}, "a", share={"jsearch": 2})
    used.spend("jsearch", 2)
    assert used.never_granted("jsearch") is None and used.stop_reason("jsearch") == "guest budget share used"
    spend_as_owner(data, "jsearch", 10)
    spent = Budget(data, {"jsearch": 10}, "a", share={})
    assert spent.never_granted("jsearch") is None and spent.stop_reason("jsearch") == "monthly budget exhausted"
    assert Budget(data, {"jsearch": 10}, "a", share={"jsearch": 5}).never_granted("jsearch") is None
    assert Budget(data, {"jsearch": 10}, "p").never_granted("jsearch") is None
    assert Budget(data, {}, "p").never_granted("adzuna") is None


def test_an_unlimited_unkeyed_source_is_never_never_granted(tmp_path, monkeypatch):
    pin(monkeypatch)
    budget = Budget(budget_data(tmp_path), {"jsearch": 10}, "a", share={}, keyed=("adzuna",))
    assert budget.remaining("remoteok") > 0 and budget.never_granted("remoteok") is None


def test_remaining_and_stop_reason_are_unchanged_by_never_granted(tmp_path, monkeypatch):
    pin(monkeypatch)
    data = budget_data(tmp_path)
    assert Budget(data, {"jsearch": 10}, "a", share={}).remaining("jsearch") == 0
    assert Budget(data, {"jsearch": 10}, "a", share={"jsearch": 0}).remaining("jsearch") == 0
    assert Budget(data, {"jsearch": 10}, "a", share={}).stop_reason("jsearch") == "budget share 0"
    assert Budget(data, {"jsearch": 10}, "a", share={"jsearch": 0}).stop_reason("jsearch") == "budget share 0"
    used = Budget(data, {"jsearch": 10}, "a", share={"jsearch": 2})
    used.spend("jsearch", 2)
    assert used.remaining("jsearch") == 0
    assert Budget(data, {"jsearch": 10}, "a", share={"jsearch": 2}).remaining("jsearch") == 2
    spend_as_owner(data, "jsearch", 10)
    assert Budget(data, {"jsearch": 10}, "a", share={"jsearch": 5}).remaining("jsearch") == 0
    assert Budget(data, {"jsearch": 10}, "p").remaining("jsearch") == 0


def test_stop_reason_and_never_granted_agree_for_each_of_the_four_cases(tmp_path, monkeypatch):
    pin(monkeypatch)
    data = budget_data(tmp_path)
    absent = Budget(data, {"jsearch": 10}, "a", share={})
    zero = Budget(data, {"jsearch": 10}, "a", share={"jsearch": 0})
    used = Budget(data, {"jsearch": 10}, "a", share={"jsearch": 2})
    used.spend("jsearch", 2)
    spend_as_owner(data, "adzuna", 10)
    spent = Budget(data, {"adzuna": 10}, "a", share={"adzuna": 5})
    got = [(b.stop_reason(s), b.never_granted(s)) for b, s in
           ((absent, "jsearch"), (zero, "jsearch"), (used, "jsearch"), (spent, "adzuna"))]
    assert got == [("budget share 0", "no share set"), ("budget share 0", "share set to 0"),
                   ("guest budget share used", None), ("monthly budget exhausted", None)]


# ---- collect ----------------------------------------------------------------------------------

def test_a_guest_with_no_share_gets_notes_not_errors_and_fetches_nothing(tmp_path, monkeypatch, capsys, fakes):
    pin(monkeypatch)
    root = two_profiles(tmp_path, queries("adzuna", 10) + queries("jsearch", 10), budgets={"jsearch": 10})
    payload, out = run_collect(root, capsys, "a")
    assert "adzuna" not in fakes and "jsearch" not in fakes and "arbeitnow" in fakes
    assert not [e for e in payload["errors"] if "adzuna" in e or "jsearch" in e]
    notes = payload["notes"]
    assert sum("adzuna: not configured (no share set)" in n for n in notes) == 1
    assert sum("jsearch: not configured (no share set)" in n for n in notes) == 1
    assert len(notes) == 2 and all(n.startswith("[a] ") for n in notes)    # one per (profile, source), profile named
    assert payload["source_health"]["adzuna"] == "not-configured"
    assert payload["source_health"]["jsearch"] == "not-configured"
    assert "adzuna" not in payload["sources_run"] and "jsearch" not in payload["sources_run"]
    assert "errors: 0" in out


def test_the_query_log_keeps_one_not_run_row_per_skipped_query(tmp_path, monkeypatch, capsys, fakes):
    pin(monkeypatch)
    root = two_profiles(tmp_path, queries("adzuna", 10) + queries("jsearch", 10), budgets={"jsearch": 10})
    payload, _ = run_collect(root, capsys, "a")
    for source in ("adzuna", "jsearch"):
        rows = [q for q in payload["queries"] if q["source"] == source]
        assert len(rows) == 10 and {q["status"] for q in rows} == {"not-run"}


def test_an_explicit_zero_share_says_so(tmp_path, monkeypatch, capsys, fakes):
    pin(monkeypatch)
    root = two_profiles(tmp_path, queries("adzuna", 3), guest_extra={"budget_share": {"adzuna": 0}})
    payload, _ = run_collect(root, capsys, "a")
    assert [n for n in payload["notes"] if "adzuna" in n] == ["[a] adzuna: not configured (share set to 0)"]
    assert not [e for e in payload["errors"] if "adzuna" in e]
    assert payload["source_health"]["adzuna"] == "not-configured" and "adzuna" not in fakes


def test_a_used_up_share_stays_an_error_and_the_source_is_ok(tmp_path, monkeypatch, capsys, fakes):
    pin(monkeypatch)
    root = two_profiles(tmp_path, queries("jsearch", 3), budgets={"jsearch": 10},
                        guest_extra={"budget_share": {"jsearch": 2}})
    payload, _ = run_collect(root, capsys, "a")
    assert fakes.count("jsearch") == 2
    assert [e for e in payload["errors"] if "jsearch" in e] == ["jsearch: guest budget share used, skipped"]
    assert not [n for n in payload["notes"] if "jsearch" in n]
    assert payload["source_health"]["jsearch"] == "ok" and "jsearch" in payload["sources_run"]


def test_a_pool_spent_by_others_stays_an_error_and_not_run(tmp_path, monkeypatch, capsys, fakes):
    pin(monkeypatch)
    root = two_profiles(tmp_path, queries("jsearch", 2), budgets={"jsearch": 10}, owner_spent={"jsearch": 10},
                        guest_extra={"budget_share": {"jsearch": 5}})
    payload, _ = run_collect(root, capsys, "a")
    assert "jsearch" not in fakes
    assert any("jsearch: monthly budget exhausted" in e for e in payload["errors"])
    assert not [n for n in payload["notes"] if "jsearch" in n]
    assert payload["source_health"]["jsearch"] == "not-run" and "jsearch" not in payload["sources_run"]


def test_an_absent_share_with_the_pool_also_spent_is_an_error_not_a_note(tmp_path, monkeypatch, capsys, fakes):
    pin(monkeypatch)
    root = two_profiles(tmp_path, queries("jsearch", 2), budgets={"jsearch": 10}, owner_spent={"jsearch": 10})
    payload, _ = run_collect(root, capsys, "a")
    assert any("jsearch: monthly budget exhausted" in e for e in payload["errors"])
    assert not [n for n in payload["notes"] if "jsearch" in n]
    assert payload["source_health"]["jsearch"] == "not-run"


def test_the_owner_with_a_spent_pool_is_unchanged_and_has_empty_notes(tmp_path, monkeypatch, capsys, fakes):
    pin(monkeypatch)
    root = two_profiles(tmp_path, queries("jsearch", 2), budgets={"jsearch": 10}, owner_spent={"jsearch": 10})
    payload, _ = run_collect(root, capsys, "p")
    assert "jsearch" not in fakes
    assert sum("jsearch: monthly budget exhausted" in e for e in payload["errors"]) == 2
    assert payload["notes"] == [] and payload["source_health"]["jsearch"] == "not-run"


def test_the_payload_always_has_a_notes_list(tmp_path, monkeypatch, capsys, fakes):
    pin(monkeypatch)
    root = two_profiles(tmp_path, [])
    payload, _ = run_collect(root, capsys, "p")
    assert payload["notes"] == []


def test_the_console_shows_a_note_once_and_not_as_an_error_line(tmp_path, monkeypatch, capsys, fakes):
    pin(monkeypatch)
    root = two_profiles(tmp_path, queries("adzuna", 4))
    _, out = run_collect(root, capsys, "a")
    assert out.count(NOTE_NO_SHARE) == 1
    assert not [l for l in out.splitlines() if l.strip().startswith("!") and "adzuna" in l]


# ---- RUN SUMMARY ------------------------------------------------------------------------------

def notes_payload(**over):
    return {"generated_on": "2026-10-05", "errors": [], "weekly": [],
            "counts": {"new": 1, "already_seen": 0, "blacklisted": 0, "clipped": 0},
            "source_health": {"adzuna": "not-configured", "arbeitnow": "ok"}, "sources_run": ["arbeitnow"],
            "candidates": [pcand("k1", "Senior Java Engineer", source="arbeitnow")], **over}


def finish_summary(tmp_path, capsys, payload):
    data, work = make_repo(tmp_path), tmp_path / "work"
    work.mkdir()
    (work / "candidates.json").write_text(json.dumps(payload))
    (work / "decisions.json").write_text(json.dumps([
        {"candidate_key": "k1", "fit": 30, "tier": "radar", "confidence": "high",
         "disposition": "discarded", "why": "wrong stack", "caution": "", "next_action": "None"}]))
    assert pipeline.main(["finish", "--data", str(data), "--work", str(work)]) == 0
    out = capsys.readouterr().out
    return out[out.index("RUN SUMMARY"):]


def test_the_run_summary_counts_no_error_for_notes_and_prints_them_once(tmp_path, capsys):
    summary = finish_summary(tmp_path, capsys, notes_payload(notes=[f"[a] {NOTE_NO_SHARE}"]))
    assert "source errors: 0" in summary
    assert summary.count(NOTE_NO_SHARE) == 1
    line = next(l for l in summary.splitlines() if NOTE_NO_SHARE in l)
    assert "source errors" not in line
    assert "adzuna not configured" in summary and "not-configured" not in summary


def test_the_run_summary_survives_a_payload_without_notes(tmp_path, capsys):
    summary = finish_summary(tmp_path, capsys, notes_payload())
    assert "source errors: 0" in summary


# ---- report -----------------------------------------------------------------------------------

def test_markdown_lists_notes_once_in_their_own_section_and_not_in_run_notes():
    health = {"adzuna": "not-configured", "arbeitnow": "ok"}
    md = report.render_markdown("2026-12-11", [], [], ["jsearch: monthly budget exhausted, skipped"], health,
                                notes=[f"[a] {NOTE_NO_SHARE}"])
    assert "## Not configured" in md and md.count(NOTE_NO_SHARE) == 1
    assert "adzuna not configured" in md and "not-configured" not in md
    sections = {s.split("\n", 1)[0]: s for s in md.split("\n## ")}   # first piece starts with "## " minus the split
    run_notes = next(s for h, s in sections.items() if h.endswith("Run notes"))
    not_configured = next(s for h, s in sections.items() if h.endswith("Not configured"))
    assert NOTE_NO_SHARE in not_configured and NOTE_NO_SHARE not in run_notes
    assert "jsearch: monthly budget exhausted" in run_notes and "jsearch" not in not_configured


def test_markdown_without_notes_is_unchanged():
    args = ("2026-12-11", [], [], ["x: boom"], {"adzuna": "ok"})
    assert report.render_markdown(*args) == report.render_markdown(*args, notes=None)
    assert report.render_markdown(*args) == report.render_markdown(*args, notes=[])
    assert "## Not configured" not in report.render_markdown(*args)
    assert "## Run notes" in report.render_markdown(*args)


def test_email_lists_notes_apart_from_errors_and_shows_health_as_words():
    health = {"adzuna": "not-configured", "arbeitnow": "ok"}
    body = report.render_email("2026-12-11", [], [], health=health, notes=[f"[a] {NOTE_NO_SHARE}"])
    assert body.count(NOTE_NO_SHARE) == 1 and "<li>" in body
    assert "adzuna not configured" in body and "not-configured" not in body
    assert "<li>" not in report.render_email("2026-12-11", [], [], health=health)


def test_each_profiles_email_shows_only_its_own_notes():
    assert report._own_notes(["[a] adzuna: x", "[b] jsearch: y", "plain note"], "a") == ["[a] adzuna: x", "plain note"]
    assert report._own_notes(["[a] adzuna: x"], "b") == []


def test_notes_alone_do_not_create_a_run_notes_section():
    md = report.render_markdown("2026-12-11", [], [], [], {"adzuna": "not-configured"}, notes=[NOTE_NO_SHARE])
    assert "## Not configured" in md and "## Run notes" not in md
