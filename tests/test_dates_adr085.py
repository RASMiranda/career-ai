"""Calendar dates a human or an audit trail reads use the Bangkok date, not UTC (ADR-085).
The clock is pinned by patching clock.utcnow; no network."""

import json
import re
from datetime import date, datetime, timezone
from pathlib import Path

import pytest

from jobscan import applylog, clip, clock, fetchpage, kit
from jobscan.apply import tracker
from jobscan.state import Seen
from profile_helpers import ensure_profile

SUN_2339 = datetime(2026, 11, 29, 23, 39, tzinfo=timezone.utc)   # Mon 30 Nov, 06:39 Bangkok


def pin(monkeypatch, moment):
    monkeypatch.setattr(clock, "utcnow", lambda: moment)


def utc(y, m, d, hh, mm):
    return datetime(y, m, d, hh, mm, tzinfo=timezone.utc)


def test_applylog_append_defaults_to_the_bangkok_date_and_explicit_wins(tmp_path, monkeypatch, capsys):
    pin(monkeypatch, SUN_2339)
    log = tmp_path / "profiles" / "p" / "apply" / "log.csv"
    row = applylog.append(log, site="s", employer="Acme", role="Lead", job_id="1", status="SUBMITTED")
    assert row["date"] == "2026-11-30"
    row = applylog.append(log, site="s", employer="Acme", role="Lead", job_id="2", status="SUBMITTED",
                          when="2026-11-29")
    assert row["date"] == "2026-11-29"
    assert applylog.main(["check", "--log", str(log)]) == 0 and "ok" in capsys.readouterr().out.lower()
    assert applylog.main(["check", "--strict", "--log", str(log)]) == 0


def test_employer_applied_recently_counts_the_bangkok_date(tmp_path, monkeypatch):
    pin(monkeypatch, SUN_2339)
    log = tmp_path / "log.csv"
    applylog.append(log, site="s", employer="Acme", role="Lead", job_id="1", status="SUBMITTED",
                    when="2026-11-30")
    assert applylog.employer_applied_recently(log, "Acme", days=0)           # today is 2026-11-30
    assert not applylog.employer_applied_recently(log, "Acme", days=0, today=date(2026, 12, 2))


def test_fetchpage_block_holds_24_hours_rolling(tmp_path, monkeypatch):
    pin(monkeypatch, utc(2026, 11, 30, 23, 50))                              # 06:50 Tue Bangkok
    fetchpage._record_block(tmp_path, "example.test")
    stored = json.loads((tmp_path / fetchpage.BLOCKS_FILE).read_text())["example.test"]
    assert stored.startswith("2026-11-30T23:50")
    blocks = lambda: fetchpage._blocks(tmp_path).get("example.test")
    assert fetchpage._is_blocked(blocks(), utc(2026, 12, 1, 0, 10))          # 07:10 Bangkok: still blocked
    assert fetchpage._is_blocked(blocks(), utc(2026, 12, 1, 23, 49))
    assert not fetchpage._is_blocked(blocks(), utc(2026, 12, 1, 23, 51))     # more than 24 h later


def test_fetchpage_reads_an_old_date_only_entry_until_the_end_of_that_bangkok_day():
    assert fetchpage._is_blocked("2026-12-01", utc(2026, 12, 1, 16, 59))     # 23:59 Bangkok
    assert not fetchpage._is_blocked("2026-12-01", utc(2026, 12, 1, 17, 0))  # 00:00 next day
    assert not fetchpage._is_blocked("garbage", utc(2026, 12, 1, 0, 0))
    assert not fetchpage._is_blocked(None, utc(2026, 12, 1, 0, 0))


def test_fetchpage_fetch_all_refuses_a_host_blocked_in_the_last_24_hours(tmp_path, monkeypatch):
    out = tmp_path / "pages"
    out.mkdir()
    (out / fetchpage.BLOCKS_FILE).write_text(json.dumps({"example.test": "2026-12-01"}))  # old format
    pin(monkeypatch, utc(2026, 12, 1, 0, 10))
    monkeypatch.setattr(fetchpage, "_get", lambda *a: pytest.fail("a blocked host was requested"))
    saved, why = fetchpage.fetch_all(["https://example.test/a"], out)
    assert saved == [] and "24 hours" in why


def _applied(tmp_path, applied_at, **extra):
    from jobscan.apply.queue import Queue
    ensure_profile(tmp_path)
    q = Queue(tmp_path)
    q.add("k1", {"title": "Lead", "company": "Acme", "url": "https://x.test/1", "fit": 90,
                 "profile": "p", "status": "queued", **extra})
    q.set("k1", "submitted")
    q.items["k1"]["applied_at"] = applied_at
    return q


def test_follow_up_is_due_at_bangkok_midnight(tmp_path, monkeypatch):
    q = _applied(tmp_path, "2026-11-20T09:00:00+00:00", follow_up_on="2026-12-05")
    pin(monkeypatch, utc(2026, 12, 4, 16, 59))
    assert tracker.follow_ups_due(q) == []
    pin(monkeypatch, utc(2026, 12, 4, 17, 0))                                # 00:00 Sat Bangkok
    assert [i["title"] for i in tracker.follow_ups_due(q)] == ["Lead"]


def test_applied_on_is_the_bangkok_date():
    assert tracker._applied_on({"applied_at": "2026-11-30T20:00:00+00:00"}) == date(2026, 12, 1)
    assert tracker._applied_on({"applied_at": "2026-11-30T16:59:00+00:00"}) == date(2026, 11, 30)
    assert clock.local_date("2026-11-30T20:00:00") == date(2026, 12, 1)       # naive means UTC


def test_kit_dir_stamp_and_existing_kit_lookup(tmp_path, monkeypatch):
    pin(monkeypatch, SUN_2339)
    item = {"company": "Acme", "title": "Lead", "candidate_key": "abcdef123456", "profile": "p"}
    folder = kit.kit_dir(tmp_path, item)
    assert folder.name.startswith("2026-11-30-")
    folder.mkdir(parents=True)
    pin(monkeypatch, utc(2026, 12, 9, 3, 0))                                  # a later day: found by key
    assert kit.existing_kit(tmp_path, item) == folder


def test_clip_clipped_on_is_the_bangkok_date(tmp_path, monkeypatch):
    pin(monkeypatch, SUN_2339)
    ensure_profile(tmp_path)
    (tmp_path / "config.yaml").write_text("sources: {}\n")
    from jobscan.models import Candidate
    c = Candidate(candidate_key="k" * 16, profile="p", source="clip", title="T", company="C",
                  url="https://example.test/1")
    clip.add(tmp_path, Seen(tmp_path), [c])
    assert json.loads(clip.inbox_path(tmp_path).read_text())["clips"][0]["clipped_on"] == "2026-11-30"


def test_no_system_date_calls_remain_outside_clock():
    src = Path(__file__).resolve().parent.parent / "src" / "jobscan"
    bad = [f"{p.relative_to(src)}:{n}" for p in src.rglob("*.py") if p.name != "clock.py"
           for n, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1)
           if re.search(r"\b(?:date|datetime)\.today\(", line)]
    assert not bad, f"use jobscan.clock.today() (ADR-085): {bad}"
