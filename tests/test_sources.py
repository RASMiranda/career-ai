import pytest

from jobscan import collect
from jobscan.sources import _http, adzuna, jsearch
from jobscan.sources._http import SourceError
from profile_helpers import ensure_profile

Q = {"query": "java"}


@pytest.fixture
def calls(monkeypatch):
    seen = []
    def fake(url, params=None, headers=None, timeout=20):
        seen.append({"url": url, "headers": headers or {}})
        return 200, {"data": [], "results": []}, ""
    monkeypatch.setattr(_http, "probe_json", fake)
    return seen


def test_jsearch_without_a_key_is_a_missing_key_error(calls):
    with pytest.raises(SourceError) as e:
        jsearch.fetch(Q, "p", {})
    assert e.value.kind == "missing-key" and calls == []


def test_jsearch_with_an_env_key_sends_it(calls):
    jsearch.fetch(Q, "p", {"RAPIDAPI_KEY": "k"})
    assert calls[0]["headers"]["X-RapidAPI-Key"] == "k"
    assert calls[0]["headers"]["X-RapidAPI-Host"] == "jsearch.p.rapidapi.com"


def test_jsearch_with_proxy_auth_sends_no_key_itself(calls):
    jsearch.fetch(Q, "p", {"_proxy": {"jsearch"}})
    assert "X-RapidAPI-Key" not in calls[0]["headers"]
    assert calls[0]["headers"]["X-RapidAPI-Host"] == "jsearch.p.rapidapi.com"


def test_jsearch_falls_back_to_the_older_endpoint(monkeypatch):
    tried = []
    def fake(url, params=None, headers=None, timeout=20):
        tried.append(url)
        return (404, None, "HTTPError") if url.endswith("/search-v2") else (200, {"data": []}, "")
    monkeypatch.setattr(_http, "probe_json", fake)
    assert jsearch.fetch(Q, "p", {"RAPIDAPI_KEY": "k"}) == []
    assert [u.rsplit("/", 1)[1] for u in tried] == ["search-v2", "search"]


@pytest.mark.parametrize("data", [
    [{"job_id": "1", "job_title": "Java Dev", "employer_name": "Acme"}],
    {"jobs": [{"job_id": "1", "job_title": "Java Dev", "employer_name": "Acme"}], "cursor": "c"},
])
def test_jsearch_reads_both_response_shapes(monkeypatch, data):
    monkeypatch.setattr(_http, "probe_json", lambda *a, **k: (200, {"status": "OK", "data": data}, ""))
    out = jsearch.fetch(Q, "p", {"RAPIDAPI_KEY": "k"})
    assert [c.title for c in out] == ["Java Dev"]


KEYED = [
    (jsearch.fetch, {"RAPIDAPI_KEY": "sekret-key-123"}),
    (adzuna.fetch, {"ADZUNA_APP_ID": "app-id-1", "ADZUNA_APP_KEY": "sekret-key-123"}),
]


@pytest.mark.parametrize("fn, secrets", KEYED)
@pytest.mark.parametrize("result, line", [
    ((401, None, 'HTTPError: {"message":"Invalid API key sekret-key-123 for x@example.com"}'), "HTTP 401 auth (Invalid API key"),
    ((403, None, "HTTPError"), "HTTP 403 auth"),
    ((429, None, 'HTTPError: {"error":"Too many requests"}'), "HTTP 429 quota (Too many requests)"),
    ((502, None, "HTTPError"), "HTTP 502 server"),
    ((None, None, "URLError: Tunnel connection failed: 403 Forbidden"), "network (URLError: Tunnel"),
    ((200, None, "JSONDecodeError"), "HTTP 200 bad-response (not JSON)"),
    ((200, {"message": "oops"}, ""), "HTTP 200 bad-response (unexpected response shape)"),
])
def test_a_failed_call_says_why(monkeypatch, fn, secrets, result, line):
    monkeypatch.setattr(_http, "probe_json", lambda *a, **k: result)
    with pytest.raises(SourceError) as e:
        fn({"query": "java", "country": "pt"}, "p", secrets)
    text = str(e.value)
    assert line in text
    assert "sekret-key-123" not in text and "x@example.com" not in text and "\n" not in text
    assert all(len(part) < 200 for part in [text])


def test_the_provider_message_is_cut_to_80_chars(monkeypatch):
    msg = "x" * 300
    monkeypatch.setattr(_http, "probe_json", lambda *a, **k: (401, None, 'HTTPError: {"message":"%s"}' % msg))
    with pytest.raises(SourceError) as e:
        jsearch.fetch(Q, "p", {"RAPIDAPI_KEY": "k"})
    assert e.value.message == "x" * 80


def test_auth_failure_does_not_try_the_older_endpoint(monkeypatch):
    tried = []
    monkeypatch.setattr(_http, "probe_json", lambda url, *a, **k: tried.append(url) or (401, None, "HTTPError"))
    with pytest.raises(SourceError):
        jsearch.fetch(Q, "p", {"RAPIDAPI_KEY": "k"})
    assert len(tried) == 1


def test_a_transient_failure_is_retried_once(monkeypatch):
    seq = iter([(500, None, "HTTPError"), (200, {"data": []}, "")])
    monkeypatch.setattr(_http, "probe_json", lambda *a, **k: next(seq))
    assert jsearch.fetch(Q, "p", {"RAPIDAPI_KEY": "k"}) == []


def test_a_200_with_an_empty_list_is_not_an_error(monkeypatch):
    monkeypatch.setattr(_http, "probe_json", lambda *a, **k: (200, {"data": [], "results": []}, ""))
    assert jsearch.fetch(Q, "p", {"RAPIDAPI_KEY": "k"}) == []
    assert adzuna.fetch(Q, "p", {"ADZUNA_APP_ID": "i", "ADZUNA_APP_KEY": "k"}) == []


def test_collect_records_the_reason_and_spends_no_budget(tmp_path, monkeypatch, capsys):
    import json
    import yaml
    (tmp_path / "config.yaml").write_text("sources: {}\n", encoding="utf-8")
    folder = ensure_profile(tmp_path)
    (folder / "profile.yaml").write_text(yaml.safe_dump({"daily_queries": [{"source": "jsearch", "query": "java"}]}), encoding="utf-8")
    monkeypatch.setenv("RAPIDAPI_KEY", "sekret-key-123")
    monkeypatch.setattr(_http, "probe_json", lambda *a, **k: (401, None, 'HTTPError: {"message":"Invalid API key"}'))
    out = tmp_path / "candidates.json"
    assert collect.main(["--data", str(tmp_path), "--out", str(out)]) == 0
    payload = json.loads(out.read_text(encoding="utf-8"))
    assert payload["errors"] == ["jsearch: HTTP 401 auth (Invalid API key)"]
    assert payload["source_health"]["jsearch"] == "failed"
    assert "sekret-key-123" not in out.read_text(encoding="utf-8") + capsys.readouterr().out


def test_adzuna_without_keys_is_a_missing_key_error(calls):
    with pytest.raises(SourceError) as e:
        adzuna.fetch(Q, "p", {"ADZUNA_APP_ID": "i"})
    assert e.value.kind == "missing-key" and calls == []


def test_proxied_sources_and_preflight(tmp_path, monkeypatch):
    ensure_profile(tmp_path)
    for var in ("RAPIDAPI_KEY", "ADZUNA_APP_ID", "ADZUNA_APP_KEY"):
        monkeypatch.delenv(var, raising=False)
    cfg = {"profiles": [], "sources": {"jsearch": {"access_method": "keyed_api", "auth": "proxy"},
                                       "adzuna": {"access_method": "keyed_api"}}}
    assert collect.proxied_sources(cfg) == {"jsearch"}
    lines = collect.preflight(tmp_path, cfg)
    assert "  RAPIDAPI_KEY: added by the credential proxy (not checked here)" in lines
    assert "  ADZUNA_APP_KEY: missing" in lines
    lines = collect.preflight(tmp_path, {"profiles": []})
    assert "  RAPIDAPI_KEY: missing" in lines


def test_jsearch_falls_back_to_the_older_endpoint(monkeypatch):
    tried = []
    def fake(url, params=None, headers=None, timeout=20):
        tried.append(url.rsplit("/", 1)[1])
        return (404, None, "HTTPError") if url.endswith("/search-v2") else (200, {"data": []}, "")
    monkeypatch.setattr(_http, "probe_json", fake)
    jsearch.fetch(Q, "p", {"RAPIDAPI_KEY": "k"})
    assert tried == ["search-v2", "search"]


def test_jsearch_v2_nested_jobs_are_parsed(monkeypatch):
    job = {"job_id": "1", "job_title": "Dev", "employer_name": "Acme"}
    monkeypatch.setattr(_http, "probe_json", lambda *a, **k: (200, {"data": {"jobs": [job], "cursor": "x"}}, ""))
    out = jsearch.fetch(Q, "p", {"RAPIDAPI_KEY": "k"})
    assert [c.title for c in out] == ["Dev"]


def test_jsearch_waits_longer_and_retries(calls, monkeypatch):
    got = {}
    def fake(url, params=None, headers=None, timeout=20):
        got.update(timeout=timeout, n=got.get("n", 0) + 1)
        return 503, None, "HTTPError"
    monkeypatch.setattr(_http, "probe_json", fake)
    with pytest.raises(SourceError):
        jsearch.fetch(Q, "p", {"RAPIDAPI_KEY": "k"})
    assert got["timeout"] == jsearch.TIMEOUT and jsearch.TIMEOUT > 20
    assert got["n"] == 2 * (jsearch.RETRIES + 1)   # one retry per endpoint on a 5xx
