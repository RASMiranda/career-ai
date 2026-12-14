import pytest

from jobscan import collect
from jobscan.sources import adzuna, jsearch
from jobscan.sources._http import SourceError, fetch_json
from profile_helpers import ensure_profile

Q = {"query": "java"}


@pytest.fixture
def calls(monkeypatch):
    seen = []
    def fake(source, url, params=None, headers=None, timeout=20, retries=0, secrets=()):
        seen.append({"url": url, "headers": headers or {}})
        return {"data": [], "results": []}
    monkeypatch.setattr(jsearch, "fetch_json", fake)
    monkeypatch.setattr(adzuna, "fetch_json", fake)
    return seen


def test_jsearch_without_a_key_says_so(calls):
    with pytest.raises(SourceError) as err:
        jsearch.fetch(Q, "p", {})
    assert err.value.kind == "missing-key" and calls == []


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
    def fake(source, url, params=None, headers=None, timeout=20, retries=0, secrets=()):
        tried.append(url)
        if url.endswith("/search-v2"):
            raise SourceError("jsearch", "not-found", 404)
        return {"data": []}
    monkeypatch.setattr(jsearch, "fetch_json", fake)
    assert jsearch.fetch(Q, "p", {"RAPIDAPI_KEY": "k"}) == []
    assert [u.rsplit("/", 1)[1] for u in tried] == ["search-v2", "search"]


@pytest.mark.parametrize("data", [
    [{"job_id": "1", "job_title": "Java Dev", "employer_name": "Acme"}],
    {"jobs": [{"job_id": "1", "job_title": "Java Dev", "employer_name": "Acme"}], "cursor": "c"},
])
def test_jsearch_reads_both_response_shapes(monkeypatch, data):
    monkeypatch.setattr(jsearch, "fetch_json", lambda *a, **k: {"status": "OK", "data": data})
    out = jsearch.fetch(Q, "p", {"RAPIDAPI_KEY": "k"})
    assert [c.title for c in out] == ["Java Dev"]


@pytest.mark.parametrize("fn, secrets", [
    (jsearch.fetch, {"RAPIDAPI_KEY": "k"}),
    (adzuna.fetch, {"ADZUNA_APP_ID": "i", "ADZUNA_APP_KEY": "k"}),
])
def test_a_failed_call_is_an_error_not_silence(monkeypatch, fn, secrets):
    def boom(*a, **k):
        raise SourceError("x", "auth", 401, "Invalid API key")
    monkeypatch.setattr(jsearch, "fetch_json", boom)
    monkeypatch.setattr(adzuna, "fetch_json", boom)
    with pytest.raises(ConnectionError) as err:
        fn({"query": "java", "country": "pl"}, "p", secrets)
    assert err.value.status == 401 and err.value.kind == "auth"


def test_adzuna_unsupported_country_fails_before_any_call(calls):
    with pytest.raises(SourceError) as err:
        adzuna.fetch({"query": "java", "country": "PT"}, "p", {"ADZUNA_APP_ID": "i", "ADZUNA_APP_KEY": "k"})
    assert err.value.kind == "unsupported-country" and err.value.detail == "pt" and calls == []


def test_adzuna_404_names_the_country_and_never_the_key(monkeypatch):
    def boom(*a, **k):
        raise SourceError("adzuna", "not-found", 404, "UNSUPPORTED_COUNTRY")
    monkeypatch.setattr(adzuna, "fetch_json", boom)
    with pytest.raises(SourceError) as err:
        adzuna.fetch({"query": "java", "country": "pl"}, "p", {"ADZUNA_APP_ID": "i", "ADZUNA_APP_KEY": "SECRETKEY"})
    assert err.value.status == 404 and "pl" in str(err.value) and "SECRETKEY" not in str(err.value)


def test_adzuna_austria_is_supported_and_reaches_the_request(monkeypatch):
    urls = []
    def fake(source, url, params=None, **k):
        urls.append(url); return {"results": []}
    monkeypatch.setattr(adzuna, "fetch_json", fake)
    adzuna.fetch({"query": "java", "country": "AT"}, "p", {"ADZUNA_APP_ID": "i", "ADZUNA_APP_KEY": "k"})
    assert urls == ["https://api.adzuna.com/v1/api/jobs/at/search/1"]


def test_adzuna_budget_is_not_spent_on_an_unsupported_country(tmp_path, monkeypatch):
    import json, yaml
    (tmp_path / "config.yaml").write_text("sources: {}\n", encoding="utf-8")
    folder = ensure_profile(tmp_path)
    (folder / "profile.yaml").write_text(yaml.safe_dump(
        {"daily_queries": [{"source": "adzuna", "query": "java", "country": "pt"}]}), encoding="utf-8")
    monkeypatch.setenv("ADZUNA_APP_ID", "i"); monkeypatch.setenv("ADZUNA_APP_KEY", "k")
    monkeypatch.setattr(adzuna, "fetch_json", lambda *a, **k: pytest.fail("no request expected"))
    out = tmp_path / "c.json"
    assert collect.main(["--data", str(tmp_path), "--out", str(out)]) == 0
    payload = json.loads(out.read_text(encoding="utf-8"))
    assert any("unsupported-country" in e and "pt" in e for e in payload["errors"])
    health = payload["source_health"]
    assert health["adzuna"] == "failed"
    assert {s for s, v in health.items() if v != "not-configured"} == {"adzuna"}


def test_jsearch_sends_country_only_when_the_query_has_one(monkeypatch):
    sent = []
    def fake(source, url, params=None, **k):
        sent.append(dict(params)); return {"data": []}
    monkeypatch.setattr(jsearch, "fetch_json", fake)
    jsearch.fetch({"query": "java", "country": "pt"}, "p", {"RAPIDAPI_KEY": "k"})
    jsearch.fetch(Q, "p", {"RAPIDAPI_KEY": "k"})
    assert sent[0]["country"] == "pt" and "country" not in sent[1]


def test_adzuna_without_keys_says_which(calls):
    with pytest.raises(SourceError) as err:
        adzuna.fetch(Q, "p", {"ADZUNA_APP_ID": "i"})
    assert err.value.kind == "missing-key" and "ADZUNA_APP_KEY" in str(err.value) and calls == []


@pytest.mark.parametrize("status, error, kind", [
    (401, 'HTTPError: {"message":"Invalid API key. Go to https://x"}', "auth"),
    (403, "HTTPError", "auth"), (429, "HTTPError", "quota"), (404, "HTTPError", "not-found"),
    (503, "HTTPError", "server"), (None, "URLError: Tunnel connection failed", "network"),
    (200, "JSONDecodeError", "bad-response"),
])
def test_fetch_json_names_the_error_class(monkeypatch, status, error, kind):
    from jobscan.sources import _http
    monkeypatch.setattr(_http, "probe_json", lambda *a, **k: (status, None, error))
    with pytest.raises(SourceError) as err:
        fetch_json("jsearch", "https://x.test", secrets=["SECRETKEY"])
    assert err.value.kind == kind and err.value.status == status


def test_the_error_text_never_holds_the_key(monkeypatch):
    from jobscan.sources import _http
    monkeypatch.setattr(_http, "probe_json",
                        lambda *a, **k: (401, None, 'HTTPError: {"message":"bad key SECRETKEY"}'))
    with pytest.raises(SourceError) as err:
        fetch_json("jsearch", "https://x.test", secrets=["SECRETKEY"])
    assert "SECRETKEY" not in str(err.value) and "***" in str(err.value)


def test_a_timeout_or_5xx_is_retried_once_but_a_401_is_not(monkeypatch):
    from jobscan.sources import _http
    calls = []
    def probe(*a, **k):
        calls.append(1)
        return (503, None, "HTTPError") if len(calls) == 1 else (200, {"ok": 1}, "")
    monkeypatch.setattr(_http, "probe_json", probe)
    assert fetch_json("s", "https://x.test", retries=1) == {"ok": 1} and len(calls) == 2
    calls.clear()
    monkeypatch.setattr(_http, "probe_json", lambda *a, **k: (calls.append(1), (401, None, "HTTPError"))[1])
    with pytest.raises(SourceError):
        fetch_json("s", "https://x.test", retries=1)
    assert len(calls) == 1


def test_collect_reports_the_class_and_spends_no_budget(tmp_path, monkeypatch, capsys):
    import json, yaml
    from jobscan.sources import REGISTRY
    (tmp_path / "config.yaml").write_text("sources: {}\n", encoding="utf-8")
    folder = ensure_profile(tmp_path)
    (folder / "profile.yaml").write_text(yaml.safe_dump(
        {"daily_queries": [{"source": "jsearch", "query": "java"}]}), encoding="utf-8")
    def boom(q, p, s=None):
        raise SourceError("jsearch", "auth", 401, "Invalid API key")
    monkeypatch.setitem(REGISTRY, "jsearch", boom)
    out = tmp_path / "c.json"
    assert collect.main(["--data", str(tmp_path), "--out", str(out)]) == 0
    payload = json.loads(out.read_text(encoding="utf-8"))
    assert payload["errors"] == ["jsearch: HTTP 401 auth (Invalid API key)"]
    health = payload["source_health"]
    assert health["jsearch"] == "failed"
    assert {s for s, v in health.items() if v != "not-configured"} == {"jsearch"}
    assert "Invalid API key" in capsys.readouterr().out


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
    def fake(source, url, params=None, headers=None, timeout=20, retries=0, secrets=()):
        tried.append(url.rsplit("/", 1)[1])
        if url.endswith("/search-v2"):
            raise SourceError("jsearch", "server", 500)
        return {"data": []}
    monkeypatch.setattr(jsearch, "fetch_json", fake)
    jsearch.fetch(Q, "p", {"RAPIDAPI_KEY": "k"})
    assert tried == ["search-v2", "search"]


def test_jsearch_v2_nested_jobs_are_parsed(monkeypatch):
    job = {"job_id": "1", "job_title": "Dev", "employer_name": "Acme"}
    monkeypatch.setattr(jsearch, "fetch_json", lambda *a, **k: {"data": {"jobs": [job], "cursor": "x"}})
    out = jsearch.fetch(Q, "p", {"RAPIDAPI_KEY": "k"})
    assert [c.title for c in out] == ["Dev"]


def test_jsearch_waits_longer_and_retries(calls, monkeypatch):
    got = {}
    def fake(source, url, params=None, headers=None, timeout=20, retries=0, secrets=()):
        got.update(timeout=timeout, retries=retries)
        return {"data": []}
    monkeypatch.setattr(jsearch, "fetch_json", fake)
    jsearch.fetch(Q, "p", {"RAPIDAPI_KEY": "k"})
    assert got == {"timeout": jsearch.TIMEOUT, "retries": jsearch.RETRIES} and jsearch.TIMEOUT > 20


def test_the_error_text_drops_emails_and_phone_numbers(monkeypatch):
    from jobscan.sources import _http
    monkeypatch.setattr(_http, "probe_json", lambda *a, **k: (
        403, None, 'HTTPError: {"message":"contact ops@example.com or +351 912 345 678"}'))
    with pytest.raises(SourceError) as err:
        fetch_json("jsearch", "https://x.test")
    assert "ops@example.com" not in str(err.value) and "912" not in str(err.value)


@pytest.mark.parametrize("payload", [{"message": "oops"}, {"data": "nope"}, [], {"results": []}])
def test_jsearch_200_with_an_unexpected_shape_is_bad_response(monkeypatch, payload):
    monkeypatch.setattr(jsearch, "fetch_json", lambda *a, **k: payload)
    with pytest.raises(SourceError) as err:
        jsearch.fetch(Q, "p", {"RAPIDAPI_KEY": "k"})
    assert err.value.kind == "bad-response" and err.value.status == 200


@pytest.mark.parametrize("payload", [{"message": "oops"}, {"results": None}, []])
def test_adzuna_200_with_an_unexpected_shape_is_bad_response(monkeypatch, payload):
    monkeypatch.setattr(adzuna, "fetch_json", lambda *a, **k: payload)
    with pytest.raises(SourceError) as err:
        adzuna.fetch(Q, "p", {"ADZUNA_APP_ID": "i", "ADZUNA_APP_KEY": "k"})
    assert err.value.kind == "bad-response"


def test_a_200_with_an_empty_list_is_not_an_error(monkeypatch):
    monkeypatch.setattr(jsearch, "fetch_json", lambda *a, **k: {"data": []})
    monkeypatch.setattr(adzuna, "fetch_json", lambda *a, **k: {"results": []})
    assert jsearch.fetch(Q, "p", {"RAPIDAPI_KEY": "k"}) == []
    assert adzuna.fetch(Q, "p", {"ADZUNA_APP_ID": "i", "ADZUNA_APP_KEY": "k"}) == []


@pytest.mark.parametrize("v2_fails, endpoint", [(True, "/search"), (False, "/search-v2")])
def test_jsearch_reports_the_endpoint_that_answered_and_sends_country_to_every_call(monkeypatch, v2_fails, endpoint):  # #168 AC6
    jobs = [{"job_id": "1", "job_title": "Dev", "employer_name": "Acme", "job_city": "Lisboa", "job_country": "PT"},
            {"job_id": "2", "job_title": "Dev 2", "employer_name": "Acme", "job_city": "Lisboa"}]
    sent = []
    def fake(source, url, params=None, **k):
        sent.append((url, dict(params)))
        if v2_fails and url.endswith("/search-v2"):
            raise SourceError("jsearch", "server", 500)   # a non-auth failure: the adapter tries the next endpoint
        return {"data": jobs}
    monkeypatch.setattr(jsearch, "fetch_json", fake)
    out = jsearch.fetch({"query": "java", "country": "PT"}, "p", {"RAPIDAPI_KEY": "k"})
    assert isinstance(out, list) and len(out) == 2           # still a list for every other caller
    assert out.endpoint == endpoint
    assert len(sent) == (2 if v2_fails else 1)
    assert all(params["country"] == "pt" for _, params in sent)
    assert out.countries == {out[0].candidate_key: "PT", out[1].candidate_key: ""}
