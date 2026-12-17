"""SourceHealth in the collector, the report and the email (ARCHITECTURE §2b, ADR-080), and the
terms gate for declared sources. No network: every source is a fake."""

import json

import pytest
import yaml

from jobscan import collect, report
from jobscan.models import Candidate
from jobscan.sources import MANIFESTS, REGISTRY, blocked_reason, manifest_gaps
from profile_helpers import ensure_profile


def cand(source, n):
    return Candidate(candidate_key=f"{source}-{n}", profile="p", source=source, title=f"Job {n}",
                     company="Co", url=f"https://example.test/{source}/{n}")


def repo(tmp_path, queries):
    (tmp_path / "config.yaml").write_text("sources: {}\n", encoding="utf-8")
    folder = ensure_profile(tmp_path)
    (folder / "profile.yaml").write_text(yaml.safe_dump({"daily_queries": queries}), encoding="utf-8")
    return tmp_path


def unconfigured(*configured):
    """Every registered source the profile has no query for (slice B of #163): reported, never omitted."""
    return {name: "not-configured" for name in REGISTRY if name not in configured}


def collect_run(tmp_path, capsys):
    out = tmp_path / "candidates.json"
    assert collect.main(["--data", str(tmp_path), "--out", str(out)]) == 0
    capsys.readouterr()
    return json.loads(out.read_text(encoding="utf-8"))


@pytest.mark.parametrize("outcomes, status", [
    ([3, 0], "ok"),                    # one query returned results: the source is working
    ([0, 0], "empty-unexpectedly"),    # every query ran and returned nothing
    ([0, "failed"], "failed"),         # a query raised and nothing came back
    (["failed"], "failed"),
    (["not-run"], "not-run"),
    (["not-run", 0], "empty-unexpectedly"),
])
def test_source_health_rules(outcomes, status):
    assert collect.source_health(outcomes) == status


def test_a_configured_source_with_zero_results_is_visible(tmp_path, monkeypatch, capsys):
    repo(tmp_path, [{"source": "arbeitnow", "query": "java spring"},
                    {"source": "remotive", "query": "java", "limit": 40}])
    monkeypatch.setitem(REGISTRY, "arbeitnow", lambda q, p, s=None: [])
    monkeypatch.setitem(REGISTRY, "remotive", lambda q, p, s=None: [cand("remotive", 1)])
    payload = collect_run(tmp_path, capsys)
    assert payload["source_health"] == {"arbeitnow": "empty-unexpectedly", "remotive": "ok",
                                        **unconfigured("arbeitnow", "remotive")}
    assert payload["counts"]["new"] == 1


def test_a_failing_source_is_failed_and_recorded_as_an_error(tmp_path, monkeypatch, capsys):
    repo(tmp_path, [{"source": "arbeitnow", "query": "java"}])
    def broken(q, p, s=None):
        raise RuntimeError("boom")
    monkeypatch.setitem(REGISTRY, "arbeitnow", broken)
    payload = collect_run(tmp_path, capsys)
    assert payload["source_health"] == {"arbeitnow": "failed", **unconfigured("arbeitnow")}
    assert "arbeitnow: RuntimeError" in payload["errors"]


def test_a_source_whose_terms_are_not_reviewed_is_never_called(tmp_path, monkeypatch, capsys):
    repo(tmp_path, [{"source": "workingnomads", "query": "java"}])
    called = []
    monkeypatch.setitem(REGISTRY, "workingnomads", lambda q, p, s=None: called.append(q) or [cand("workingnomads", 1)])
    payload = collect_run(tmp_path, capsys)
    assert called == []
    assert payload["source_health"] == {"workingnomads": "not-run", **unconfigured("workingnomads")}
    assert any("workingnomads: terms not reviewed (ADR-080)" in e for e in payload["errors"])
    assert payload["counts"]["new"] == 0


def test_the_terms_gate_and_manifests():
    assert blocked_reason("workingnomads") is not None
    assert blocked_reason("remotive") is None
    assert blocked_reason("arbeitnow") is None   # undeclared: not gated here (see sources/__init__.py)
    for name in ("remotive", "workingnomads"):
        assert manifest_gaps(name) == [], name
        assert MANIFESTS[name]["access_method"] == "public_api"
    assert MANIFESTS["remotive"]["redistribution_allowed"] is False
    assert MANIFESTS["workingnomads"]["terms_reviewed"] is None


def test_the_registry_has_the_new_and_existing_sources():
    assert {"remotive", "workingnomads"} <= set(REGISTRY)
    assert "jobgether" not in REGISTRY   # waits for the owner's sample (ADR-081)


def test_health_text_names_every_source_and_escapes_html():
    assert report.health_text(None) == ""
    text = report.health_text({"remotive": "ok", "arbeitnow": "empty-unexpectedly"})
    assert text == "Sources: arbeitnow empty-unexpectedly · remotive ok"
    html = report.render_email("2026-11-26", [], [], health={"<x>": "failed"})
    assert "Sources: &lt;x&gt; failed" in html
    assert "Sources:" not in report.render_email("2026-11-26", [], [])
    assert "Sources: remotive ok" in report.render_markdown("2026-11-26", [], [], [], {"remotive": "ok"})


# ---------------------------------------------------------------------------------------------
# Issue #163, slice B. API these tests expect from the developer:
#   collect.HEALTH_NOT_CONFIGURED == "not-configured"
#   candidates.json["source_health"] has every REGISTRY source: a source no profile query (daily or
#     weekly) names is "not-configured"; one named only in weekly_queries on a day the weekly set is not
#     due is "not-run" (configured, just not due today); the four existing statuses keep their meaning.
#   candidates.json["source_counts"]: {source: total candidates its queries returned (before dedupe)}
#     for each source that ran; a source that did not run is absent or 0.
#   candidates.json["sources_run"] excludes "not-configured" and "not-run" (a "failed" source still counts).
#   The stdout "sources:" line lists every source in source_health, "not-configured" ones included,
#     and a blocked source's short fixed reason (the text of blocked_reason()).
# ---------------------------------------------------------------------------------------------

def collect_out(tmp_path, capsys):
    out = tmp_path / "candidates.json"
    assert collect.main(["--data", str(tmp_path), "--out", str(out)]) == 0
    return json.loads(out.read_text(encoding="utf-8")), capsys.readouterr().out


def forbid(monkeypatch, *names):
    """Replace sources by fetchers that record a call; the test asserts the log stays empty."""
    called = []
    for name in names:
        monkeypatch.setitem(REGISTRY, name, lambda q, p, s=None, n=name: called.append(n) or [])
    return called


def test_the_constant_names_the_new_status():
    assert collect.HEALTH_NOT_CONFIGURED == "not-configured"


def test_sources_without_a_query_are_not_configured_and_never_called(tmp_path, monkeypatch, capsys):  # AC1
    repo(tmp_path, [{"source": "arbeitnow", "query": "java"}, {"source": "remotive", "query": "java"}])
    monkeypatch.setitem(REGISTRY, "arbeitnow", lambda q, p, s=None: [cand("arbeitnow", 1)])
    monkeypatch.setitem(REGISTRY, "remotive", lambda q, p, s=None: [cand("remotive", 1), cand("remotive", 2)])
    called = forbid(monkeypatch, "adzuna", "jsearch", "workingnomads")
    payload, out = collect_out(tmp_path, capsys)
    assert payload["source_health"] == {"arbeitnow": "ok", "remotive": "ok",
                                        "adzuna": "not-configured", "jsearch": "not-configured",
                                        "workingnomads": "not-configured"}
    assert called == []
    assert payload["sources_run"] == ["arbeitnow", "remotive"]      # not-configured never reads as "ran"
    line = next(l for l in out.splitlines() if l.startswith("sources:"))
    for name in ("adzuna", "jsearch", "workingnomads"):
        assert f"{name} not-configured" in line
    assert "arbeitnow ok" in line and "remotive ok" in line


def test_a_profile_with_no_queries_reports_every_source_not_configured(tmp_path, capsys):
    repo(tmp_path, [])
    payload, out = collect_out(tmp_path, capsys)
    assert payload["source_health"] == unconfigured()
    assert set(payload["source_health"].values()) == {"not-configured"}
    assert payload["sources_run"] == []
    assert payload["counts"]["new"] == 0
    assert "sources:" in out and "adzuna not-configured" in out      # printed even when nothing ran


def test_a_weekly_only_source_off_its_day_is_not_run_not_not_configured(tmp_path, monkeypatch, capsys):
    """A source named in weekly_queries is configured: on a day the set is not due it did not run."""
    from datetime import date
    (tmp_path / "config.yaml").write_text("sources: {}\n", encoding="utf-8")
    folder = ensure_profile(tmp_path)
    off_day = (date.today().weekday() + 3) % 7                    # never today, whatever the timezone
    (folder / "profile.yaml").write_text(yaml.safe_dump({
        "weekly_day": off_day,
        "daily_queries": [{"source": "arbeitnow", "query": "java"}],
        "weekly_queries": [{"source": "adzuna", "query": "java"}]}), encoding="utf-8")
    monkeypatch.setitem(REGISTRY, "arbeitnow", lambda q, p, s=None: [cand("arbeitnow", 1)])
    called = forbid(monkeypatch, "adzuna")
    payload, _ = collect_out(tmp_path, capsys)
    assert called == []
    assert payload["source_health"]["adzuna"] == "not-run"
    assert payload["source_health"]["jsearch"] == "not-configured"
    assert payload["sources_run"] == ["arbeitnow"]


def test_per_source_counts_are_the_candidates_each_source_returned(tmp_path, monkeypatch, capsys):
    repo(tmp_path, [{"source": "arbeitnow", "query": "java"}, {"source": "arbeitnow", "query": "spring"},
                    {"source": "remotive", "query": "java"}, {"source": "workingnomads", "query": "java"}])
    monkeypatch.setitem(REGISTRY, "arbeitnow", lambda q, p, s=None: [cand("arbeitnow", 1), cand("arbeitnow", 2)]
                        if q["query"] == "java" else [cand("arbeitnow", 3)])
    monkeypatch.setitem(REGISTRY, "remotive", lambda q, p, s=None: [])
    forbid(monkeypatch, "workingnomads")
    payload, _ = collect_out(tmp_path, capsys)
    counts = payload["source_counts"]
    assert counts["arbeitnow"] == 3 and counts["remotive"] == 0
    assert counts.get("workingnomads", 0) == 0 and counts.get("adzuna", 0) == 0
    assert payload["counts"]["new"] == 3                           # existing keys untouched
    assert {"counts", "blocked_by", "errors", "weekly", "candidates", "cv_variants"} <= set(payload)


def test_a_raising_source_is_failed_and_the_others_still_report(tmp_path, monkeypatch, capsys):  # AC3
    repo(tmp_path, [{"source": "arbeitnow", "query": "java"}, {"source": "remotive", "query": "java"}])
    def broken(q, p, s=None):
        raise RuntimeError("boom")
    monkeypatch.setitem(REGISTRY, "arbeitnow", broken)
    monkeypatch.setitem(REGISTRY, "remotive", lambda q, p, s=None: [cand("remotive", 1)])
    payload, _ = collect_out(tmp_path, capsys)
    assert payload["source_health"]["arbeitnow"] == "failed"
    assert payload["source_health"]["remotive"] == "ok"
    assert payload["source_health"]["adzuna"] == "not-configured"
    assert payload["sources_run"] == ["arbeitnow", "remotive"]
    assert payload["source_counts"]["remotive"] == 1
    assert payload["counts"]["new"] == 1


def test_an_unreviewed_source_with_a_query_is_not_run_and_its_reason_reaches_the_sources_line(
        tmp_path, monkeypatch, capsys):  # AC2
    repo(tmp_path, [{"source": "workingnomads", "query": "java"}])
    called = forbid(monkeypatch, "workingnomads")
    payload, out = collect_out(tmp_path, capsys)
    assert called == []
    assert payload["source_health"]["workingnomads"] == "not-run"
    assert "workingnomads" not in payload["sources_run"]
    line = next(l for l in out.splitlines() if l.startswith("sources:"))
    assert "workingnomads not-run" in line and "terms not reviewed" in line
    assert "workingnomads: terms not reviewed (ADR-080)" in " ".join(payload["errors"])


def test_the_not_configured_token_is_shown_as_words_in_the_report_and_the_email():
    health = {"adzuna": "not-configured", "remotive": "ok"}
    assert report.health_text(health) == "Sources: adzuna not configured · remotive ok"
    for text in (report.render_markdown("2026-12-11", [], [], [], health),
                 report.render_email("2026-12-11", [], [], health=health)):
        assert "adzuna not configured" in text and "not-configured" not in text
