"""Issue #168: one record per query (counts, endpoint, country buckets, verdict) and per job (which queries
returned it, where it is located). No network: every source is a fake.

API these tests expect from the developer:
  jobscan.queryrecord: COUNTRY_NAMES (has "pt": "portugal"), classify_country(job_country, query_country)
    -> "in_country" | "outside_country" | "no_location", verdict(entry) -> "PASS" | "FAIL" | "NO-DATA",
    line(entry) -> str (counts, verdict, endpoint; never job text).
  jsearch.Results: a list with .endpoint ("/search-v2" | "/search") and .countries {candidate_key: raw job_country}.
  candidates.json gains "queries" (one entry per query, run order) and "jobs" (rows {candidate_key, query_refs,
    location, class}); each candidate gains query_ref / query_refs. The same {generated_on, queries, jobs} is
    written to profiles/<pid>/state/queries/<generated_on>-<n>.json (next free n from 1).
  Verdict rule (owner): judged on every job a query returned (seen, blacklisted, duplicate included). PASS = at
    least 1 in_country and 0 outside_country; FAIL = any outside; NO-DATA = in + outside == 0. no_location is
    counted apart and never decides. Classified on the source's country field, not the joined location.
  Buckets and verdict only for source "jsearch" queries that have a country.
"""

import json
import subprocess

import pytest
import yaml

from jobscan import collect, pipeline, queryrecord, report, triage
from jobscan.config import load_config
from jobscan.models import Candidate
from jobscan.sources import REGISTRY, jsearch
from jobscan.sources._http import SourceError
from jobscan.state import Seen
from profile_helpers import ensure_profile, write_profile

SENTINELS = ("TITLE-SENTINEL-9f3", "COMPANY-SENTINEL-9f3", "URL-SENTINEL-9f3")
BUCKETS = ("in_country", "outside_country", "no_location", "verdict")


# ---- helpers (the pattern of tests/test_source_health.py) -------------------------------------

def repo(tmp_path, queries, config=None):
    (tmp_path / "config.yaml").write_text(yaml.safe_dump({"sources": {}, **(config or {})}), encoding="utf-8")
    folder = ensure_profile(tmp_path)
    (folder / "profile.yaml").write_text(yaml.safe_dump({"daily_queries": queries}), encoding="utf-8")
    return tmp_path


def job(key, country="", *, company="Co", url=True, title=None, location=None, source="jsearch"):
    """(Candidate, raw job_country). The location is the joined city and country, as the adapter builds it."""
    loc = location if location is not None else (f"City, {country}" if country else "")
    cand = Candidate(candidate_key=key, profile="p", source=source, title=title or f"Title {key}", company=company,
                     url=f"https://example.test/{key}" if url else "", location=loc)
    return cand, country


def res(*pairs, endpoint="/search-v2"):
    out = jsearch.Results()
    out.extend(c for c, _ in pairs)
    out.endpoint = endpoint
    out.countries = {c.candidate_key: country for c, country in pairs}
    return out


def plain(*pairs):
    return [c for c, _ in pairs]


def script(monkeypatch, source, by_query):
    """Register a fake source: query text -> list, jsearch.Results or an exception to raise."""
    def fetch(q, p, s=None):
        r = by_query[q["query"]]
        if isinstance(r, Exception):
            raise r
        return r
    monkeypatch.setitem(REGISTRY, source, fetch)


def run(tmp_path, capsys):
    out = tmp_path / "candidates.json"
    assert collect.main(["--data", str(tmp_path), "--out", str(out)]) == 0
    return json.loads(out.read_text(encoding="utf-8")), capsys.readouterr().out


def by_query(payload):
    return {e["query"]: e for e in payload["queries"]}


def qfiles(root):
    return sorted((root / "profiles/p/state/queries").glob("*.json"))


def jsq(text, country="pt"):
    q = {"source": "jsearch", "query": text}
    return {**q, "country": country} if country else q


# ---- 1-5: the per-query entries ----------------------------------------------------------------

def test_three_queries_give_three_entries_with_their_counts(tmp_path, monkeypatch, capsys):  # AC1
    repo(tmp_path, [jsq("a"), jsq("b", None), jsq("c", None)])
    script(monkeypatch, "jsearch", {"a": res(job("a1", "PT"), job("a2", "PT")), "b": res(),
                                    "c": res(*[job(f"c{i}", "DE") for i in range(4)], endpoint="/search")})
    payload, _ = run(tmp_path, capsys)
    assert [e["query"] for e in payload["queries"]] == ["a", "b", "c"]            # run order
    assert [e["ref"] for e in payload["queries"]] == [0, 1, 2]
    assert [e["returned"] for e in payload["queries"]] == [2, 0, 4]
    assert [e["country"] for e in payload["queries"]] == ["pt", "", ""]
    assert all(e["profile"] == "p" and e["source"] == "jsearch" and e["status"] == "ok" for e in payload["queries"])
    assert [e["endpoint"] for e in payload["queries"]] == ["/search-v2", "/search-v2", "/search"]
    assert payload["counts"]["new"] == 6                                           # existing keys untouched


@pytest.mark.parametrize("exc, kind", [
    (SourceError("jsearch", "quota", 429, "Monthly quota exceeded"), "quota"),
    (RuntimeError("TITLE-SENTINEL-9f3 broke it"), "error"),                        # never str(exc)
])
def test_a_failed_query_is_flagged_and_the_others_are_intact(tmp_path, monkeypatch, capsys, exc, kind):  # AC2
    repo(tmp_path, [jsq("a"), jsq("b"), jsq("c", None)])
    script(monkeypatch, "jsearch", {"a": res(job("a1", "PT")), "b": exc, "c": res(job("c1", "DE"), job("c2", "DE"))})
    payload, out = run(tmp_path, capsys)
    a, b, c = (by_query(payload)[k] for k in "abc")
    assert b["status"] == "failed" and b["returned"] == 0 and b["error_kind"] == kind and b["endpoint"] == ""
    assert (a["status"], a["returned"], a["new"], a["error_kind"]) == ("ok", 1, 1, "")
    assert (c["status"], c["returned"], c["new"], c["error_kind"]) == ("ok", 2, 2, "")
    assert b["verdict"] == "NO-DATA"                                              # a failed country query: no data
    assert "TITLE-SENTINEL-9f3" not in json.dumps(payload["queries"])
    assert "TITLE-SENTINEL-9f3" not in "".join(p.read_text(encoding="utf-8") for p in qfiles(tmp_path))


def test_a_query_whose_jobs_were_all_seen_is_not_recorded_as_empty(tmp_path, monkeypatch, capsys):  # AC3
    repo(tmp_path, [jsq("a", None)])
    seen = Seen(tmp_path, "p")
    for k in ("s1", "s2", "s3"):
        seen.add(k, "t", "c")
    seen.save()
    script(monkeypatch, "jsearch", {"a": res(job("s1", "PT"), job("s2", "PT"), job("s3", "PT"))})
    payload, _ = run(tmp_path, capsys)
    (e,) = payload["queries"]
    assert (e["returned"], e["already_seen"], e["new"]) == (3, 3, 0)
    assert payload["candidates"] == [] and payload["counts"]["new"] == 0


def test_the_same_job_from_two_queries_is_one_candidate_with_both_refs(tmp_path, monkeypatch, capsys):  # AC4
    repo(tmp_path, [jsq("a", None), jsq("b", None)])
    script(monkeypatch, "jsearch", {"a": res(job("x1", "PT")), "b": res(job("x1", "PT"), job("x2", "PT"))})
    payload, _ = run(tmp_path, capsys)
    a, b = payload["queries"]
    assert (a["new"], a["duplicate"]) == (1, 0)
    assert (b["returned"], b["new"], b["duplicate"]) == (2, 1, 1)
    cands = {c["candidate_key"]: c for c in payload["candidates"]}
    assert sorted(cands) == ["x1", "x2"]
    assert cands["x1"]["query_refs"] == [0, 1] and cands["x1"]["query_ref"] == 0
    assert cands["x2"]["query_refs"] == [1] and cands["x2"]["query_ref"] == 1
    rows = {r["candidate_key"]: r for r in payload["jobs"]}
    assert rows["x1"]["query_refs"] == [0, 1]


def test_a_seen_job_found_by_two_queries_is_already_seen_for_both_not_a_duplicate(tmp_path, monkeypatch, capsys):
    repo(tmp_path, [jsq("a", None), jsq("b", None)])
    seen = Seen(tmp_path, "p")
    seen.add("s1", "t", "c")
    seen.save()
    script(monkeypatch, "jsearch", {"a": res(job("s1", "PT")), "b": res(job("s1", "PT"))})
    payload, _ = run(tmp_path, capsys)
    a, b = payload["queries"]
    assert (a["already_seen"], a["duplicate"], b["already_seen"], b["duplicate"]) == (1, 0, 1, 0)
    (row,) = payload["jobs"]                                                       # a seen job has a row ...
    assert row["candidate_key"] == "s1" and row["query_refs"] == [0, 1]
    assert payload["candidates"] == []                                             # ... but is not a candidate


def test_blocked_unknown_and_budget_skipped_queries_are_not_run_with_zero_returned(tmp_path, monkeypatch, capsys):  # AC5
    repo(tmp_path, [jsq("a"), jsq("b"),
                    {"source": "workingnomads", "query": "w"}, {"source": "nosuchsource", "query": "n"}],
         config={"budgets": {"jsearch": 1}})
    script(monkeypatch, "jsearch", {"a": res(job("a1", "PT")), "b": res(job("b1", "PT"))})
    called = []
    monkeypatch.setitem(REGISTRY, "workingnomads", lambda q, p, s=None: called.append(q) or [])
    payload, _ = run(tmp_path, capsys)
    a, b, w, n = payload["queries"]
    assert a["status"] == "ok" and a["returned"] == 1
    for e in (b, w, n):
        assert e["status"] == "not-run" and e["returned"] == 0 and e["error_kind"] == ""
        assert e["new"] == e["already_seen"] == e["blacklisted"] == e["duplicate"] == e["no_url"] == 0
    assert (b["source"], w["source"], n["source"]) == ("jsearch", "workingnomads", "nosuchsource")
    assert b["verdict"] == "NO-DATA"                                              # not run: no data either
    assert called == []


# ---- 6: the counts always sum ------------------------------------------------------------------

def test_new_seen_blacklisted_duplicate_and_no_url_sum_to_returned(tmp_path, monkeypatch, capsys):
    repo(tmp_path, [jsq("a"), jsq("b"), {"source": "adzuna", "query": "z", "country": "gb"}],
         config={"blacklist": {"companies": ["Banned Corp"]}})
    seen = Seen(tmp_path, "p")
    seen.add("s1", "t", "c")
    seen.save()
    script(monkeypatch, "jsearch", {
        "a": res(job("n1", "PT"), job("s1", "PT"), job("bl1", "PT", company="Banned Corp"), job("nu1", "PT", url=False)),
        "b": res(job("n1", "PT"), job("n2", "PT"), job("s1", "PT"))})
    script(monkeypatch, "adzuna", {"z": plain(job("z1", "GB", source="adzuna"), job("n2", "PT", source="adzuna"))})
    payload, _ = run(tmp_path, capsys)
    a, b, z = payload["queries"]
    assert (a["returned"], a["new"], a["already_seen"], a["blacklisted"], a["duplicate"], a["no_url"]) == (4, 1, 1, 1, 0, 1)
    assert (b["returned"], b["new"], b["already_seen"], b["blacklisted"], b["duplicate"], b["no_url"]) == (3, 1, 1, 0, 1, 0)
    assert (z["returned"], z["new"], z["duplicate"]) == (2, 1, 1)
    for e in payload["queries"]:
        assert e["new"] + e["already_seen"] + e["blacklisted"] + e["duplicate"] + e["no_url"] == e["returned"]
    assert payload["counts"]["new"] == 3 and payload["counts"]["blacklisted"] == 1   # today's counters do not move


# ---- 8-10: classification, verdict, who gets buckets ------------------------------------------

def test_the_country_table_names_portugal():
    assert queryrecord.COUNTRY_NAMES["pt"] == "portugal"


@pytest.mark.parametrize("job_country, query_country, expected", [
    ("PT", "pt", "in_country"), ("pt", "pt", "in_country"), ("Portugal", "pt", "in_country"),
    ("PORTUGAL", "pt", "in_country"), (" portugal ", "pt", "in_country"), (" PT ", "pt", "in_country"),
    ("PT", "PT", "in_country"), ("Portugal", "PT", "in_country"),
    ("DE", "pt", "outside_country"), ("Germany", "pt", "outside_country"), ("de", "pt", "outside_country"),
    ("XX", "pt", "outside_country"), ("Atlantis", "pt", "outside_country"), ("pt", "xx", "outside_country"),
    ("", "pt", "no_location"), ("   ", "pt", "no_location"),
])
def test_classify_country(job_country, query_country, expected):
    assert queryrecord.classify_country(job_country, query_country) == expected


@pytest.mark.parametrize("entry, expected", [
    ({"in_country": 2, "outside_country": 1, "no_location": 1}, "FAIL"),
    ({"in_country": 0, "outside_country": 1}, "FAIL"),
    ({"in_country": 2, "outside_country": 0}, "PASS"),
    ({"in_country": 2, "outside_country": 0, "no_location": 5}, "PASS"),          # no_location never decides
    ({"in_country": 3}, "PASS"),                                                  # a missing key counts as 0
    ({"in_country": 0, "outside_country": 0, "no_location": 2}, "NO-DATA"),
    ({"in_country": 0, "outside_country": 0}, "NO-DATA"),
    ({}, "NO-DATA"),
])
def test_verdict_table(entry, expected):
    assert queryrecord.verdict(entry) == expected


def test_the_spec_example_gives_2_1_1_and_fail_then_pass_then_no_data(tmp_path, monkeypatch, capsys):  # AC7
    repo(tmp_path, [jsq("mixed"), jsq("pt-only"), jsq("empty"), jsq("nowhere")])
    script(monkeypatch, "jsearch", {
        "mixed": res(job("m1", "PT", location="Lisboa, PT"), job("m2", "Portugal", location="Porto, Portugal"),
                     job("m3", "DE", location="Berlin, DE"), job("m4", "", location="")),
        "pt-only": res(job("p1", "PT"), job("p2", "Portugal"), job("p3", "", location="Lisboa")),
        "empty": res(),
        "nowhere": res(job("w1", ""), job("w2", ""))})
    q = by_query(run(tmp_path, capsys)[0])
    assert (q["mixed"]["in_country"], q["mixed"]["outside_country"], q["mixed"]["no_location"]) == (2, 1, 1)
    assert q["mixed"]["verdict"] == "FAIL"
    # a city with no job_country is no_location (the source's country field decides, not the joined text)
    assert (q["pt-only"]["in_country"], q["pt-only"]["outside_country"], q["pt-only"]["no_location"]) == (2, 0, 1)
    assert q["pt-only"]["verdict"] == "PASS"
    assert q["empty"]["verdict"] == "NO-DATA"
    assert (q["nowhere"]["no_location"], q["nowhere"]["verdict"]) == (2, "NO-DATA")


@pytest.mark.parametrize("pairs, seen, banned, expected", [
    ([("pt1", "PT", "Co"), ("de1", "DE", "Co")], {"de1"}, False, ("FAIL", 1, 1)),             # seen, outside
    ([("pt1", "PT", "Co"), ("de1", "DE", "Banned Corp")], set(), True, ("FAIL", 1, 1)),        # blacklisted, outside
    ([("pt1", "PT", "Banned Corp")], set(), True, ("PASS", 1, 0)),                             # blacklisted, inside
    ([("pt1", "PT", "Co"), ("pt2", "PT", "Co")], {"pt1", "pt2"}, False, ("PASS", 2, 0)),       # all seen, inside
])
def test_the_verdict_counts_seen_and_blacklisted_jobs(tmp_path, monkeypatch, capsys, pairs, seen, banned, expected):
    repo(tmp_path, [jsq("a")], config={"blacklist": {"companies": ["Banned Corp"]}})
    s = Seen(tmp_path, "p")
    for k in seen:
        s.add(k, "t", "c")
    s.save()
    script(monkeypatch, "jsearch", {"a": res(*[job(k, c, company=co) for k, c, co in pairs])})
    (e,) = run(tmp_path, capsys)[0]["queries"]
    assert (e["verdict"], e["in_country"], e["outside_country"]) == expected


def test_a_duplicate_outside_job_still_makes_the_second_query_fail(tmp_path, monkeypatch, capsys):
    repo(tmp_path, [jsq("a"), jsq("b")])
    script(monkeypatch, "jsearch", {"a": res(job("de1", "DE")), "b": res(job("pt1", "PT"), job("de1", "DE"))})
    a, b = run(tmp_path, capsys)[0]["queries"]
    assert (a["verdict"], b["verdict"]) == ("FAIL", "FAIL")
    assert (b["duplicate"], b["in_country"], b["outside_country"]) == (1, 1, 1)


def test_a_failed_or_empty_country_query_still_gets_zero_buckets_and_no_data(tmp_path, monkeypatch, capsys):
    repo(tmp_path, [jsq("a"), jsq("b")])
    script(monkeypatch, "jsearch", {"a": SourceError("jsearch", "server", 500), "b": res()})
    a, b = run(tmp_path, capsys)[0]["queries"]
    for e in (a, b):
        assert (e["in_country"], e["outside_country"], e["no_location"], e["verdict"]) == (0, 0, 0, "NO-DATA")


def test_queries_without_a_country_or_not_jsearch_get_no_buckets_and_no_verdict(tmp_path, monkeypatch, capsys):  # AC8
    repo(tmp_path, [jsq("plain", None), {"source": "adzuna", "query": "z", "country": "gb"},
                    {"source": "arbeitnow", "query": "r"}])
    script(monkeypatch, "jsearch", {"plain": res(job("p1", "PT"), job("p2", "DE"))})
    script(monkeypatch, "adzuna", {"z": plain(job("z1", "GB", source="adzuna"))})
    script(monkeypatch, "arbeitnow", {"r": plain(job("r1", "DE", source="arbeitnow"))})
    payload, _ = run(tmp_path, capsys)
    plain_q, adz, arb = payload["queries"]
    assert plain_q["returned"] == 2 and adz["returned"] == 1 and arb["returned"] == 1
    assert (adz["country"], plain_q["country"]) == ("gb", "")
    assert adz["new"] == 1                                                         # counts yes ...
    for e in (plain_q, adz, arb):                                                  # ... buckets and verdict no
        assert not any(k in e for k in BUCKETS)
    rows = {r["candidate_key"]: r for r in payload["jobs"]}
    assert rows["p1"]["class"] == rows["z1"]["class"] == "" and rows["p1"]["query_refs"] == [0]


# ---- 11: the persisted file --------------------------------------------------------------------

def test_the_record_is_written_per_run_and_a_second_run_never_overwrites(tmp_path, monkeypatch, capsys):
    repo(tmp_path, [jsq("a"), jsq("b", None)])
    seen = Seen(tmp_path, "p")
    seen.add("s1", "t", "c")
    seen.save()
    script(monkeypatch, "jsearch", {
        "a": res(job("n1", "PT", location="Lisboa, PT", title="TITLE-SENTINEL-9f3", company="COMPANY-SENTINEL-9f3"),
                 job("s1", "DE", location="Berlin, DE"), job("w1", "", location="Lisboa")),
        "b": res(job("n1", "PT", location="Lisboa, PT"))})
    payload, _ = run(tmp_path, capsys)
    (first,) = qfiles(tmp_path)
    assert first.name == f"{payload['generated_on']}-1.json"
    raw = first.read_bytes()
    saved = json.loads(raw)
    assert saved == {"generated_on": payload["generated_on"], "queries": payload["queries"], "jobs": payload["jobs"]}
    rows = {r["candidate_key"]: r for r in saved["jobs"]}
    assert set(rows) == {"n1", "s1", "w1"}
    assert all(set(r) == {"candidate_key", "query_refs", "location", "class"} for r in saved["jobs"])
    assert rows["n1"] == {"candidate_key": "n1", "query_refs": [0, 1], "location": "Lisboa, PT", "class": "in_country"}
    assert rows["s1"]["class"] == "outside_country" and rows["s1"]["location"] == "Berlin, DE"
    assert rows["w1"]["class"] == "no_location" and rows["w1"]["location"] == "Lisboa"
    text = raw.decode("utf-8")
    assert not any(s in text for s in SENTINELS) and "example.test" not in text and "Title " not in text

    run(tmp_path, capsys)
    assert [p.name for p in qfiles(tmp_path)] == [f"{payload['generated_on']}-1.json", f"{payload['generated_on']}-2.json"]
    assert first.read_bytes() == raw                                               # the first run is left as it was


# ---- the data repo with git: NOTHING TO SCORE, publish, RUN SUMMARY, privacy -------------------

def git(cwd, *args):
    return subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, text=True, check=True).stdout


def git_repo(tmp_path, queries):
    remote = tmp_path / "origin.git"
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(remote)], check=True)
    data = tmp_path / "data"
    subprocess.run(["git", "clone", "-q", str(remote), str(data)], check=True, capture_output=True)
    git(data, "config", "user.email", "t@t.test")
    git(data, "config", "user.name", "t")
    git(data, "checkout", "-q", "-b", "main")
    (data / "profiles/p/01-knowledge").mkdir(parents=True)
    (data / "profiles/p/01-knowledge/05-job-match.md").write_text("x")
    (data / "config.yaml").write_text(yaml.safe_dump({}))
    write_profile(data, "p", {"notify": {"email": ["a@mail.test"]}, "daily_queries": queries,
                              "prefilter": {"reject_title": [r"\bjunior\b"]}})
    (data / "profiles/p/authorization.yaml").write_text(yaml.safe_dump({"active": True}))
    git(data, "add", "-A")
    git(data, "commit", "-qm", "init")
    git(data, "push", "-q", "origin", "main")
    return data


def sentinel_jobs():
    t, c, u = SENTINELS
    return res(*[(Candidate(candidate_key=k, profile="p", source="jsearch", title=f"Junior Developer {t}",
                            company=c, url=f"https://example.test/{u}/{k}", location=loc), country)
                 for k, country, loc in (("k1", "PT", "Lisboa, PT"), ("k2", "", "Porto"))])


def test_nothing_to_score_still_writes_and_publishes_the_record_and_prints_no_job_text(tmp_path, monkeypatch, capsys):
    data, work = git_repo(tmp_path, [jsq("java")]), tmp_path / "work"
    script(monkeypatch, "jsearch", {"java": sentinel_jobs()})                     # both auto-discarded: junior
    assert pipeline.main(["prepare", "--data", str(data), "--work", str(work)]) == 0
    out = capsys.readouterr().out
    assert "NOTHING TO SCORE" in out and "state saved: main" in out
    (path,) = qfiles(data)
    rel = path.relative_to(data).as_posix()
    assert any(rel == a or rel.startswith(a + "/") for a in pipeline.publish_paths(data))   # covered by the allowlist
    assert rel in git(data, "show", "--name-only", "--format=", "HEAD").split()               # committed by publish()
    assert rel in git(tmp_path / "origin.git", "ls-tree", "-r", "--name-only", "main").split()

    saved = json.loads(path.read_text(encoding="utf-8"))
    (entry,) = saved["queries"]
    assert (entry["returned"], entry["in_country"], entry["no_location"], entry["verdict"]) == (2, 1, 1, "PASS")
    assert entry["endpoint"] == "/search-v2"
    # privacy: nothing of the postings reaches stdout, the RUN SUMMARY or the career-data record
    assert not any(s in out for s in SENTINELS) and "example.test" not in out
    assert not any(s in path.read_text(encoding="utf-8") for s in SENTINELS)
    summary = out[out.index("RUN SUMMARY"):]
    assert queryrecord.line(entry).strip() in summary                                         # per-query line, from the payload
    # collect's own line (before the summary): source, country, counts, verdict, endpoint
    mine = next(l for l in out[:out.index("RUN SUMMARY")].splitlines()
                if "jsearch" in l and "PASS" in l and "/search-v2" in l)
    assert "pt" in mine and "2" in mine


def test_the_collect_stdout_has_one_line_per_query_and_no_job_text(tmp_path, monkeypatch, capsys):
    repo(tmp_path, [jsq("a"), jsq("b", None)])
    script(monkeypatch, "jsearch", {"a": sentinel_jobs(), "b": res()})
    payload, out = run(tmp_path, capsys)
    assert not any(s in out for s in SENTINELS) and "example.test" not in out
    a_line = next(l for l in out.splitlines() if "jsearch" in l and "PASS" in l)
    assert "pt" in a_line and "/search-v2" in a_line
    assert len(payload["queries"]) == 2
    assert all(queryrecord.line(e).strip() in out for e in payload["queries"])                  # one line per query


def test_the_line_formatter_is_one_line_with_counts_verdict_and_endpoint_and_no_job_text(tmp_path, monkeypatch, capsys):
    repo(tmp_path, [jsq("a")])
    script(monkeypatch, "jsearch", {"a": sentinel_jobs()})
    (entry,) = run(tmp_path, capsys)[0]["queries"]
    text = queryrecord.line(entry)
    assert isinstance(text, str) and "\n" not in text.strip()
    for token in ("jsearch", "pt", "PASS", "/search-v2", "2"):
        assert token in text
    assert not any(s in text for s in SENTINELS)


# ---- 13: the old readers cope with the new keys -------------------------------------------------

def test_the_new_payload_still_goes_through_triage_validate_and_the_funnel(tmp_path, monkeypatch, capsys):
    data = git_repo(tmp_path, [jsq("a"), jsq("b", None)])
    script(monkeypatch, "jsearch", {"a": res(job("k1", "PT", title="Senior Java Engineer"),
                                             job("k2", "DE", title="Junior Developer")),
                                    "b": res(job("k1", "PT", title="Senior Java Engineer"))})
    payload, _ = run(data, capsys)
    assert "queries" in payload and "jobs" in payload and payload["candidates"][0]["query_refs"] == [0, 1]
    auto, to_score, deferred = triage.triage(payload, load_config(data))
    assert [d["candidate_key"] for d in auto] == ["k2"] and [c["candidate_key"] for c in to_score] == ["k1"]
    decisions = auto + [{"candidate_key": "k1", "fit": 20, "tier": "radar", "confidence": "high",
                         "disposition": "discarded", "why": "wrong stack", "caution": "", "next_action": "None"}]
    (data / "decisions.json").write_text(json.dumps(decisions), encoding="utf-8")
    from jobscan import validate
    assert validate.main(["--data", str(data), "--candidates", str(data / "candidates.json"),
                          "--decisions", str(data / "decisions.json")]) == 0
    assert isinstance(report.funnel_text(payload, decisions), str)


# ---- #187: location_fields in the query entry (names and booleans, never values) ---------------

LF_VALUES = ("STATE-VALUE-SENTINEL-4d2", "REGION-VALUE-SENTINEL-4d2")


def with_lf(results, fields):
    results.location_fields = fields
    return results


def without_lf(entry):
    return {k: v for k, v in entry.items() if k != "location_fields"}


def test_an_ok_jsearch_entry_has_location_fields_even_when_empty(tmp_path, monkeypatch, capsys):
    repo(tmp_path, [jsq("a"), jsq("b", None), jsq("c", None)])
    script(monkeypatch, "jsearch", {
        "a": with_lf(res(job("a1", "PT")), {"job_city": True, "job_state": False}),
        "b": with_lf(res(job("b1", "PT")), {}),
        "c": res()})                                                               # Results default: {}
    payload, _ = run(tmp_path, capsys)
    q = by_query(payload)
    assert q["a"]["location_fields"] == {"job_city": True, "job_state": False}
    assert "location_fields" in q["b"] and q["b"]["location_fields"] == {}
    assert "location_fields" in q["c"] and q["c"]["location_fields"] == {}
    (saved,) = qfiles(tmp_path)
    assert json.loads(saved.read_text(encoding="utf-8"))["queries"] == payload["queries"]


def test_failed_and_not_run_entries_have_no_location_fields_key(tmp_path, monkeypatch, capsys):
    repo(tmp_path, [jsq("a"), jsq("b"), jsq("c"), {"source": "nosuchsource", "query": "n"}],
         config={"budgets": {"jsearch": 1}})              # a failure spends no budget: b runs, c is over budget
    script(monkeypatch, "jsearch", {"b": with_lf(res(job("a1", "PT")), {"job_city": True}),
                                    "a": SourceError("jsearch", "server", 500), "c": res(job("c1", "PT"))})
    b, a, c, n = run(tmp_path, capsys)[0]["queries"]
    assert (b["status"], a["status"], c["status"], n["status"]) == ("failed", "ok", "not-run", "not-run")
    assert a["location_fields"] == {"job_city": True}
    for e in (b, c, n):                                                            # absent, not {}
        assert "location_fields" not in e
    assert b["error_kind"] == "server" and b["returned"] == 0 and b["verdict"] == "NO-DATA"
    assert c["returned"] == 0 and c["endpoint"] == ""


def test_a_source_that_is_not_jsearch_has_no_location_fields_key(tmp_path, monkeypatch, capsys):
    repo(tmp_path, [{"source": "adzuna", "query": "z", "country": "gb"}, {"source": "arbeitnow", "query": "r"}])
    script(monkeypatch, "adzuna", {"z": plain(job("z1", "GB", source="adzuna"))})
    script(monkeypatch, "arbeitnow", {"r": []})
    for e in run(tmp_path, capsys)[0]["queries"]:
        assert e["status"] == "ok" and "location_fields" not in e


def test_no_location_value_reaches_the_record_the_payload_or_stdout(tmp_path, monkeypatch, capsys):
    jobs = [{"job_id": "1", "job_title": "Dev", "employer_name": "Acme", "job_apply_link": "https://example.test/1",
             "job_country": "PT", "job_state": LF_VALUES[0], "employer": {"region": LF_VALUES[1]}}]
    monkeypatch.setattr(jsearch, "fetch_json", lambda *a, **k: {"data": {"jobs": jobs}})
    repo(tmp_path, [jsq("a")])
    monkeypatch.setitem(REGISTRY, "jsearch", lambda q, p, s=None: jsearch.fetch(q, p, {"RAPIDAPI_KEY": "k"}))
    payload, out = run(tmp_path, capsys)
    (e,) = payload["queries"]
    assert e["location_fields"] == {"job_country": True, "job_state": True}      # names only (employer.region has no keyword)
    texts = [out, json.dumps(payload), "".join(p.read_text(encoding="utf-8") for p in qfiles(tmp_path))]
    for text in texts:
        assert not any(v in text for v in LF_VALUES)


def test_the_diagnostic_changes_nothing_else_in_the_run(tmp_path, monkeypatch, capsys):
    def build(fields):
        return {"a": with_lf(res(job("a1", "PT", location="Lisboa, PT"), job("a2", "DE"), job("a3", "")), fields),
                "b": with_lf(res(job("a1", "PT", location="Lisboa, PT"), job("b1", "PT")), fields)}
    runs = []
    for name, fields in (("plain", {}), ("rich", {"job_city": True, "job_state": False, "employer.city": True})):
        root = tmp_path / name
        root.mkdir()
        repo(root, [jsq("a"), jsq("b")])
        script(monkeypatch, "jsearch", build(fields))
        runs.append(run(root, capsys)[0])
    plain_run, rich_run = runs
    assert [without_lf(e) for e in plain_run["queries"]] == [without_lf(e) for e in rich_run["queries"]]
    for key in ("candidates", "jobs", "counts"):
        assert plain_run[key] == rich_run[key]
    assert [queryrecord.line(e) for e in plain_run["queries"]] == [queryrecord.line(e) for e in rich_run["queries"]]
    assert all("location_fields" not in queryrecord.line(e) for e in rich_run["queries"])
    assert [e["verdict"] for e in rich_run["queries"]] == ["FAIL", "PASS"]
