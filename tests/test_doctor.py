import pytest

from jobscan import doctor

SECRET_ID, SECRET_KEY, SECRET_RAPID = "id-12345", "adzkey-SECRET", "rapid-SECRET"


@pytest.fixture
def env(monkeypatch, tmp_path):
    (tmp_path / "profiles/p").mkdir(parents=True)
    (tmp_path / "profiles/p/profile.yaml").write_text("display_name: P\n")
    (tmp_path / "config.yaml").write_text("sources:\n  jsearch: {auth: proxy}\n")
    for n in ("ADZUNA_APP_ID", "ADZUNA_APP_KEY", "RAPIDAPI_KEY"):
        monkeypatch.delenv(n, raising=False)
    return tmp_path


def fake(monkeypatch, status, payload=None, error=""):
    sent = []
    def probe(url, params=None, headers=None, timeout=20):
        sent.append({"url": url, "params": params or {}, "headers": headers or {}})
        return status, payload, error
    monkeypatch.setattr(doctor, "probe_json", probe)
    return sent


def test_everything_ok_exits_zero_and_never_prints_a_key(env, monkeypatch, capsys):
    monkeypatch.setenv("ADZUNA_APP_ID", SECRET_ID); monkeypatch.setenv("ADZUNA_APP_KEY", SECRET_KEY)
    monkeypatch.setenv("RAPIDAPI_KEY", SECRET_RAPID)
    fake(monkeypatch, 200, {"results": [1], "data": [1, 2], "jobs": [1]})
    assert doctor.main(["--data", str(env)]) == 0
    out = capsys.readouterr().out
    assert "adzuna   OK, HTTP 200, 1 result(s)" in out and "jsearch  OK, HTTP 200, 2 result(s)" in out
    assert "remotive OK, HTTP 200, 1 result(s)" in out
    assert "workingnomads DISABLED: terms not reviewed (ADR-080)" in out
    assert not any(s in out for s in (SECRET_ID, SECRET_KEY, SECRET_RAPID))


def test_missing_adzuna_variables_are_named(env, capsys):
    ok, msg = doctor.check_adzuna()
    assert not ok and "ADZUNA_APP_ID, ADZUNA_APP_KEY" in msg


def test_jsearch_via_proxy_sends_no_key_header(env, monkeypatch):
    sent = fake(monkeypatch, 200, {"data": []})
    ok, msg = doctor.check_jsearch(via_proxy=True)
    assert ok and "credential proxy" in msg
    assert "X-RapidAPI-Key" not in sent[0]["headers"] and sent[0]["headers"]["X-RapidAPI-Host"]


def test_jsearch_without_key_or_proxy_is_not_set(env):
    ok, msg = doctor.check_jsearch(via_proxy=False)
    assert not ok and msg.startswith("NOT SET: RAPIDAPI_KEY")


@pytest.mark.parametrize("status, error, needle", [
    (401, "HTTPError", "key was rejected"), (403, "HTTPError", "credential does not match"),
    (429, "HTTPError", "quota or rate limit"), (None, "URLError", "Allowed domains"),
    (500, "HTTPError", "unexpected response")])
def test_failures_say_what_to_do(env, monkeypatch, status, error, needle):
    monkeypatch.setenv("ADZUNA_APP_ID", "i"); monkeypatch.setenv("ADZUNA_APP_KEY", "k")
    fake(monkeypatch, status, None, error)
    ok, msg = doctor.check_adzuna()
    assert not ok and needle in msg


def test_any_failure_exits_one(env, monkeypatch, capsys):
    monkeypatch.setenv("ADZUNA_APP_ID", "i"); monkeypatch.setenv("ADZUNA_APP_KEY", "k")
    fake(monkeypatch, 429)
    assert doctor.main(["--data", str(env)]) == 1


def test_provider_message_is_shown_but_keys_are_redacted(env, monkeypatch):
    monkeypatch.setenv("ADZUNA_APP_ID", SECRET_ID); monkeypatch.setenv("ADZUNA_APP_KEY", SECRET_KEY)
    fake(monkeypatch, 403, None, f"HTTPError: You are not subscribed to this API. ({SECRET_KEY})")
    ok, msg = doctor.check_adzuna()
    assert not ok and "You are not subscribed to this API." in msg
    assert SECRET_KEY not in msg and "***" in msg


def test_probe_reports_http_error_body_and_url_error_reason(monkeypatch):
    import io
    import urllib.error
    from jobscan.sources import _http
    def http_error(req, timeout=20):
        raise urllib.error.HTTPError(req.full_url, 403, "Forbidden", {}, io.BytesIO(b'{"message": "You are not\n subscribed"}'))
    monkeypatch.setattr(_http.urllib.request, "urlopen", http_error)
    assert _http.probe_json("https://x.test/a") == (403, None, 'HTTPError: {"message": "You are not subscribed"}')
    def url_error(req, timeout=20):
        raise urllib.error.URLError("Tunnel connection failed: 403 Forbidden")
    monkeypatch.setattr(_http.urllib.request, "urlopen", url_error)
    assert _http.probe_json("https://x.test/a") == (None, None, "URLError: Tunnel connection failed: 403 Forbidden")


def test_a_timeout_is_slow_not_blocked(env, monkeypatch):
    fake(monkeypatch, None, None, "TimeoutError: The read operation timed out")
    ok, msg = doctor.check_jsearch(via_proxy=True)
    assert not ok and "timed out" in msg and "Allowed domains" not in msg


def test_get_json_retries_only_transient_failures(monkeypatch):
    import io
    import urllib.error
    from jobscan.sources import _http
    class Resp(io.BytesIO):
        def __enter__(self): return self
        def __exit__(self, *a): return False
    def run(failures, retries):
        seq = iter(failures)
        n = []
        def urlopen(req, timeout=20):
            n.append(1)
            exc = next(seq, None)
            if exc:
                raise exc
            return Resp(b'{"ok": 1}')
        monkeypatch.setattr(_http.urllib.request, "urlopen", urlopen)
        return _http.get_json("https://x.test/a", retries=retries), len(n)
    assert run([TimeoutError("t")], 1) == ({"ok": 1}, 2)
    assert run([TimeoutError("t")], 0) == (None, 1)
    assert run([urllib.error.HTTPError("u", 503, "x", {}, None)], 1) == ({"ok": 1}, 2)
    assert run([urllib.error.HTTPError("u", 403, "x", {}, None)], 1) == (None, 1)
    assert run([TimeoutError("t"), TimeoutError("t")], 1) == (None, 2)


def test_remotive_without_a_jobs_list_fails(env, monkeypatch):
    fake(monkeypatch, 200, {"results": [1]})
    ok, msg = doctor.check_remotive()
    assert not ok and "FAILED, HTTP 200" in msg


def test_remotive_unreachable_says_so(env, monkeypatch):
    fake(monkeypatch, None, None, "URLError: <urlopen error timed out>")
    ok, msg = doctor.check_remotive()
    assert not ok and "timed out" in msg


def test_workingnomads_is_not_probed_while_its_terms_are_unreviewed(env, monkeypatch):
    sent = fake(monkeypatch, 200, [])
    ok, msg = doctor.check_workingnomads()
    assert ok and msg.startswith("DISABLED") and sent == []


# ---------------------------------------------------------------------------------------------
# Issue #163, slice B. API these tests expect from the developer (src/jobscan/doctor.py):
#   python -m jobscan.doctor --data D --funnel [--candidates PATH]      (PATH defaults to /tmp/candidates.json,
#       where `pipeline prepare` writes it)
#   Read-only: no network, no quota (probe_json is never called), no key read, exit 0 on success.
#   Prints, for the last run: report.funnel_text(payload, decisions) where decisions come from
#       all-decisions.json in the same folder when it exists (else []), then one line per profile:
#       "<profile id>: not configured: <sources sorted, comma+space separated>"
#       listing every REGISTRY source that no daily or weekly query of that profile names.
#   A missing candidates file exits non-zero with a message on stderr, still without any network call.
#   Without --funnel the live probes behave exactly as before.
# ---------------------------------------------------------------------------------------------

import json

from profile_helpers import write_profile


@pytest.fixture
def funnel_env(monkeypatch, tmp_path):
    (tmp_path / "config.yaml").write_text("sources: {}\n")
    write_profile(tmp_path, "p", {"daily_queries": [{"source": "arbeitnow", "query": "java"}],
                                  "weekly_queries": [{"source": "remotive", "query": "java"}]})
    for n in ("ADZUNA_APP_ID", "ADZUNA_APP_KEY", "RAPIDAPI_KEY"):
        monkeypatch.delenv(n, raising=False)

    def no_network(*a, **k):
        raise AssertionError("the funnel mode must not touch the network")
    monkeypatch.setattr(doctor, "probe_json", no_network)
    work = tmp_path / "work"
    work.mkdir()
    (work / "candidates.json").write_text(json.dumps({
        "generated_on": "2026-12-11", "errors": [],
        "counts": {"new": 8, "already_seen": 3, "blacklisted": 1, "clipped": 0},
        "triage": {"auto_discarded": 6, "to_score": 2, "deferred": 0,
                   "by_source": {"remotive": {"collected": 5, "auto_discarded": 4, "to_score": 1},
                                 "arbeitnow": {"collected": 3, "auto_discarded": 2, "to_score": 1}},
                   "by_reason": {"reject_title": 4, "languages": 2}},
        "candidates": []}))
    return tmp_path


def test_funnel_mode_prints_the_last_runs_counts_and_the_unconfigured_sources_without_network(
        funnel_env, capsys):
    cand_file = funnel_env / "work/candidates.json"
    assert doctor.main(["--data", str(funnel_env), "--funnel", "--candidates", str(cand_file)]) == 0
    out = capsys.readouterr().out
    assert "remotive 5 collected / 4 auto-discarded / 1 scored" in out
    assert "total 8 collected / 6 auto-discarded / 2 scored" in out
    assert "3 already seen" in out and "1 blacklisted" in out
    # arbeitnow is a daily query, remotive a weekly one: both are configured; the rest are not
    assert "p: not configured: adzuna, jsearch, workingnomads" in out
    assert "scored but not surfaced" not in out          # no all-decisions.json: the figure would be false
    assert "OK, HTTP" not in out and "NOT SET" not in out and "DISABLED" not in out   # no live probe ran


def test_funnel_mode_reads_the_decisions_next_to_the_candidates(funnel_env, capsys):
    work = funnel_env / "work"
    (work / "all-decisions.json").write_text(json.dumps([
        {"candidate_key": "x", "fit": 10, "tier": "radar", "confidence": "high", "disposition": "discarded",
         "why": "w", "caution": "", "next_action": ""}]))
    assert doctor.main(["--data", str(funnel_env), "--funnel", "--candidates", str(work / "candidates.json")]) == 0
    assert "2 scored but not surfaced" in capsys.readouterr().out


def test_funnel_mode_without_a_saved_run_fails_cleanly(funnel_env, capsys):
    assert doctor.main(["--data", str(funnel_env), "--funnel",
                        "--candidates", str(funnel_env / "nope.json")]) != 0
    assert capsys.readouterr().err.strip() != ""


def test_funnel_mode_works_on_a_file_from_before_the_change(funnel_env, capsys):
    old = funnel_env / "work/old.json"
    old.write_text(json.dumps({"generated_on": "2026-09-18", "errors": [], "candidates": []}))
    assert doctor.main(["--data", str(funnel_env), "--funnel", "--candidates", str(old)]) == 0
    assert "p: not configured: adzuna, jsearch, workingnomads" in capsys.readouterr().out


def test_funnel_mode_lists_nothing_when_every_source_has_a_query(funnel_env, capsys):
    write_profile(funnel_env, "p", {"daily_queries": [{"source": s, "query": "java"} for s in
                                                      ("adzuna", "arbeitnow", "jsearch", "remotive", "workingnomads")]})
    assert doctor.main(["--data", str(funnel_env), "--funnel",
                        "--candidates", str(funnel_env / "work/candidates.json")]) == 0
    assert "not configured: adzuna" not in capsys.readouterr().out
