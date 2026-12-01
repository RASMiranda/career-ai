"""The run date and weekday gate follow the profile timezone, not the container's UTC (ADR-084).
No network, no keys: every source is a fake and the clock is pinned."""

import json
from datetime import datetime, timezone

import pytest
import yaml

from jobscan import clock, collect, report
from jobscan.config import ConfigError
from jobscan.models import Candidate
from jobscan.sources import REGISTRY
from jobscan.state import Budget
from profile_helpers import ensure_profile

SUN_2339 = datetime(2026, 11, 29, 23, 39, tzinfo=timezone.utc)   # Mon 06:39 Bangkok
MON_1659 = datetime(2026, 11, 30, 16, 59, tzinfo=timezone.utc)   # Mon 23:59 Bangkok
MON_1700 = datetime(2026, 11, 30, 17, 0, tzinfo=timezone.utc)    # Tue 00:00 Bangkok
TUE_NOON = datetime(2026, 12, 1, 5, 0, tzinfo=timezone.utc)      # Tue 12:00 Bangkok

DAILY = [{"source": "arbeitnow", "query": "java"}]
WEEKLY = [{"source": "adzuna", "query": "java"}, {"source": "jsearch", "query": "java"}]


def pin(monkeypatch, moment):
    monkeypatch.setattr(clock, "utcnow", lambda: moment)


def cand(source):
    return Candidate(candidate_key=f"{source}-1", profile="p", source=source, title="Job",
                     company="Co", url=f"https://example.test/{source}/1")


def repo(tmp_path, cfg_extra=None, profile_extra=None):
    (tmp_path / "config.yaml").write_text(yaml.safe_dump({"sources": {}, **(cfg_extra or {})}), encoding="utf-8")
    folder = ensure_profile(tmp_path)
    (folder / "profile.yaml").write_text(yaml.safe_dump(
        {"daily_queries": DAILY, "weekly_queries": WEEKLY, **(profile_extra or {})}), encoding="utf-8")
    return tmp_path


@pytest.fixture
def fakes(monkeypatch):
    calls = []
    for name in ("arbeitnow", "adzuna", "jsearch"):
        monkeypatch.setitem(REGISTRY, name, lambda q, p, s=None, n=name: calls.append(n) or [cand(n)])
    monkeypatch.setattr(collect, "blocked_reason", lambda source: None)
    return calls


def run_collect(tmp_path, capsys, *flags):
    out = tmp_path / "candidates.json"
    assert collect.main(["--data", str(tmp_path), "--out", str(out), *flags]) == 0
    return json.loads(out.read_text(encoding="utf-8")), capsys.readouterr().out


def test_sunday_utc_late_evening_is_monday_in_bangkok(monkeypatch):
    pin(monkeypatch, SUN_2339)
    assert clock.today().isoformat() == "2026-11-30" and clock.today().weekday() == 0
    assert clock.today("UTC").isoformat() == "2026-11-29"
    assert collect.queries_for({"daily_queries": DAILY, "weekly_queries": WEEKLY}, clock.today()) == DAILY + WEEKLY


def test_last_minute_of_monday_bangkok_still_runs_weekly(monkeypatch):
    pin(monkeypatch, MON_1659)
    assert clock.today().isoformat() == "2026-11-30"
    assert collect.queries_for({"daily_queries": DAILY, "weekly_queries": WEEKLY}, clock.today()) == DAILY + WEEKLY


def test_midnight_tuesday_bangkok_skips_weekly(monkeypatch):
    pin(monkeypatch, MON_1700)
    assert clock.today().isoformat() == "2026-12-01"
    assert collect.queries_for({"daily_queries": DAILY, "weekly_queries": WEEKLY}, clock.today()) == DAILY


def test_timezone_order_profile_then_config_then_default():
    cfg = {"timezone": "Europe/Brussels", "profiles": [{"id": "a", "timezone": "America/New_York"}, {"id": "b"}]}
    assert clock.timezone_for(cfg, "a") == "America/New_York"
    assert clock.timezone_for(cfg, "b") == "Europe/Brussels"
    assert clock.timezone_for({"profiles": [{"id": "b"}]}, "b") == "Asia/Bangkok"
    assert clock.timezone_for({}, None) == "Asia/Bangkok"
    with pytest.raises(ConfigError):
        clock.today("Mars/Olympus", now=SUN_2339)


def test_collect_prints_weekly_running_and_calls_the_weekly_sources(tmp_path, monkeypatch, capsys, fakes):
    pin(monkeypatch, SUN_2339)
    payload, out = run_collect(repo(tmp_path), capsys)
    assert "weekly queries: running 2" in out
    assert sorted(set(fakes)) == ["adzuna", "arbeitnow", "jsearch"]
    assert "adzuna ok" in out and "jsearch ok" in out
    assert payload["generated_on"] == "2026-11-30"
    assert payload["sources_run"] == ["adzuna", "arbeitnow", "jsearch"]


def test_a_skipped_weekly_set_is_printed_not_silent(tmp_path, monkeypatch, capsys, fakes):
    pin(monkeypatch, TUE_NOON)
    payload, out = run_collect(repo(tmp_path), capsys)
    assert "weekly queries: skipped (today is Tue, weekly_day=Mon)" in out
    assert sorted(set(fakes)) == ["arbeitnow"] and payload["sources_run"] == ["arbeitnow"]


def test_run_id_and_report_date_are_the_bangkok_date(tmp_path, monkeypatch, capsys, fakes):
    pin(monkeypatch, SUN_2339)
    root = repo(tmp_path)
    (root / "profiles" / "p" / "authorization.yaml").write_text("active: true\n", encoding="utf-8")
    payload, _ = run_collect(root, capsys)
    decisions = tmp_path / "decisions.json"
    decisions.write_text("[]", encoding="utf-8")
    rc = report.main(["--data", str(root), "--candidates", str(tmp_path / "candidates.json"),
                      "--decisions", str(decisions), "--out-dir", str(tmp_path / "out"), "--commit"])
    err = capsys.readouterr()
    assert rc == 0, err
    assert list(root.glob("profiles/*/reports/2026-11-30.md")) and not list(root.glob("profiles/*/reports/2026-11-29.md"))
    journal = json.loads(next(root.glob("profiles/*/state/job-scan-delivery.json")).read_text(encoding="utf-8"))
    run = journal["runs"][-1]
    assert run["run_id"] == "2026-11-30"
    assert run["at"].endswith("+00:00")  # machine timestamps stay UTC
    seen = json.loads(next(root.glob("profiles/*/state/job-scan-seen.json")).read_text(encoding="utf-8"))
    assert {v["first_seen"] for v in seen.values()} == {"2026-11-30"}


def test_budget_month_rolls_over_at_17_utc_on_the_last_day(tmp_path, monkeypatch):
    ensure_profile(tmp_path)
    pin(monkeypatch, datetime(2026, 11, 30, 16, 59, tzinfo=timezone.utc))
    assert Budget(tmp_path, {}, None, "Asia/Bangkok").month == "2026-11"
    pin(monkeypatch, datetime(2026, 11, 30, 17, 0, tzinfo=timezone.utc))
    assert Budget(tmp_path, {}, None, "Asia/Bangkok").month == "2026-12"
    assert Budget(tmp_path, {}, None, "UTC").month == "2026-11"


def test_force_weekly_runs_on_a_tuesday(tmp_path, monkeypatch, capsys, fakes):
    pin(monkeypatch, TUE_NOON)
    _, out = run_collect(repo(tmp_path), capsys, "--force-weekly")
    assert "weekly queries: running 2 (forced)" in out
    assert {"adzuna", "jsearch"} <= set(fakes)


def test_force_weekly_still_stops_at_an_exhausted_budget(tmp_path, monkeypatch, capsys, fakes):
    pin(monkeypatch, TUE_NOON)
    root = repo(tmp_path, {"budgets": {"adzuna": 1}})
    budget_file = root / "profiles" / next(p.name for p in (root / "profiles").iterdir()) / "state" / "job-scan-budget.json"
    budget_file.parent.mkdir(parents=True, exist_ok=True)
    budget_file.write_text(json.dumps({"2026-12": {"adzuna": 1}}), encoding="utf-8")
    payload, out = run_collect(root, capsys, "--force-weekly")
    assert "adzuna" not in fakes and "jsearch" in fakes
    assert payload["source_health"]["adzuna"] == "not-run"
    assert any("adzuna: monthly budget exhausted" in e for e in payload["errors"])


def test_the_routine_prompt_never_sets_force_weekly():
    from pathlib import Path
    root = Path(__file__).resolve().parent.parent
    for name in ("routine-prompt.md", "CLAUDE.md"):
        assert "force-weekly" not in (root / name).read_text(encoding="utf-8")
