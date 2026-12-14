# Plan 168: Record query and location per scanned job, and verify JSearch Portugal

Inputs: `spec.md` and the owner's decisions on the issue. Where they differ from the spec, the decisions win:
verdict on **all jobs the query returned** (seen, blacklisted, duplicate included); **PASS** = at least 1 in-country and
0 outside; **FAIL** = any outside; **NO-DATA** = no job with a location (0 returned, failed, not run, or all without
location); no-location jobs are counted apart and never decide. Failed query: flag only, exit status unchanged.
Retention: keep, no pruning. ADR: new, refers to ADR-096.

## Files that change (and why)

- `src/jobscan/queryrecord.py` (new): pure code, no I/O except one writer. `classify_location(location, country)`
  -> `in_country | outside_country | no_location`; `verdict(buckets)`; `COUNTRY_NAMES` constant (`pt` required, a few
  others); `QueryLog` that collect feeds (`start_query`, `note_job(ref, cand, outcome)`, `finish`); `entries()`;
  `jobs()`; `line(entry)` (counts, verdict, endpoint, never job text); `write(root, pid, date, record)`.
  Kept out of `collect.py` so the 240-line collector stays readable and the logic is table-testable.
- `src/jobscan/collect.py`: feed `QueryLog` at the five places a query ends (unknown source, blocked, budget, raised,
  returned). `consider()` returns an outcome (`already_seen`, `no_url`, `blacklisted`, `duplicate`, `new`) instead of
  only bumping counters; same order of checks as today, so existing counts do not move. Add `queries` and the job
  rows to the payload, `query_ref` / `query_refs` onto each candidate dict **in the payload only** (not on the
  `Candidate` dataclass, so `blacklist.match`, seen and every other `Candidate` consumer are untouched), print one
  line per query, and write the career-data file.
- `src/jobscan/sources/jsearch.py`: return a `list` subclass (`Results`) carrying `.endpoint` (`/search-v2` or
  `/search`). Same list behaviour for every other caller. Other sources return a plain list; collect reads
  `getattr(results, "endpoint", "")`.
- `src/jobscan/pipeline.py`: print the per-query lines in RUN SUMMARY (from `payload["queries"]`), so the routine's
  final report carries them. No behaviour change otherwise.
- `report.py` is not changed: the line formatter lives in `queryrecord.py` and the email body stays as is (spec req. 9).
- `docs/DECISIONS.md`: new ADR (next free number; `main` ends at ADR-105, so **ADR-106**, re-check at build time)
  recording the per-query record, the verdict rule, retention and the file location; refers to ADR-096.
- Tests: `tests/test_query_record.py` (new), plus one adapter test in `tests/test_sources.py`.

Not changed: `models.py`, `triage.py`, `validate.py`, `doctor.py` (reads only known keys; checked in the first test
below that extra keys do not break them), `profile.yaml`, `config.yaml`, scoring, the routine prompt.

## Where the record lives

`profiles/<pid>/state/queries/<generated_on>-<n>.json` in `career-data`. `state/` is already in `PUBLISH_PATHS`,
so `publish()` commits it with no allowlist change. `<n>` is the next free number for that date (1, 2, ...): a
second run the same day never overwrites the first. It is written by `collect` (in `prepare`), so it exists and is
committed on the "NOTHING TO SCORE" path as well as the normal path. It holds:

- `queries`: one entry per considered query, in run order: `ref`, `profile`, `source`, `query`, `country`, `status`
  (`ok|failed|not-run`), `returned`, `new`, `already_seen`, `blacklisted`, `duplicate`, `no_url`, `error_kind`,
  `endpoint`, and for a query with `country`: `in_country`, `outside_country`, `no_location`, `verdict`.
- `jobs`: one row per returned job: `candidate_key`, `query_refs` (all queries that returned it), `location`,
  `class`. **No title, company, URL or description.** A job found by two queries is one row with two refs.

`candidates.json` (in `/tmp`, never committed) gets the same `queries` plus `query_ref` / `query_refs` per candidate.

## Order of work

1. Tests first (below); they fail.
2. `queryrecord.py`: classifier, verdict, `QueryLog`, writer. Table tests go green.
3. `jsearch.py`: `Results` with `.endpoint`.
4. `collect.py`: wire the log, payload keys, stdout lines, file write. Existing tests must stay green unchanged.
5. `pipeline.py` RUN SUMMARY lines.
6. ADR-106.
7. Full `python -m pytest -q`.

## Risks

- **Location with no country** (e.g. `"Lisboa"` only, because JSearch gave a city and no `job_country`) is
  "anything else with a location", so it counts as outside and can cause a false FAIL. Spec and owner rule keep
  that. **A human may prefer** to send an empty-country location to `no_location`; the plan does not change an
  owner decision on its own. The developer records the raw location in the career-data rows so the owner can check a FAIL. Flag in the PR.
- **Counts must sum.** `new + already_seen + blacklisted + duplicate + no_url == returned`, asserted in a test.
  The check order in `consider()` must stay seen, URL, blacklist, duplicate.
- **Seen job found by two queries** counts as `already_seen` for both (not `duplicate`): it never enters `collected`.
  This refines spec req. 2 (`duplicate` = new to this run, first returned by another query); the ADR states it.
  The job rows cover every returned job, so a seen job has a row (class and refs) though it is not in `candidates.json`.
- **Privacy.** Job text must not reach stdout, `/tmp` lines or the repo. Only the career-data file holds
  location strings. `error_kind` is `exc.kind` for `SourceError` and the literal `error` otherwise, never `str(exc)`.
- **Clip jobs** (`clip.pending`) have no query: they get no ref and no row; they are not counted as a query.
- **Payload shape** gains keys (spec C7). Existing readers use `.get` on known keys; one test loads the new payload
  through `triage.triage`, `validate` and `report.funnel_text` to prove it.
- **Endpoint unknown on the failed path.** A failed jsearch query has no `Results`, so `endpoint` is empty; the
  `/search` fallback sending `country` is verified only as "what we send" (spec test plan).
- **Live PASS/FAIL cannot be proven here** (no network). Acceptance for that line is the owner reading the first
  scan after merge (decision 1); if NO-DATA, the next scans.
- **ADR number** may be taken by another PR before merge; at merge time take the next free number, renumber the
  heading and any reference in this PR (as ADR-104 notes).
- **Commit timing.** `prepare` calls `_finish(..., commit_if_no_email=True)` -> `_commit` -> `publish()` on NOTHING TO
  SCORE; on the scoring path `finish` or `commit` does it. Collect never commits, so there is no double commit.
- Unit assumed: the multi-profile case with no `--profile` already raises in `preflight`, so one pid per run.

## Proof

Tests to write first, all with mocked sources via `REGISTRY` monkeypatch and `fetch_json`, a `tmp_path` data repo
(helpers `repo`, `collect_run` in `tests/test_source_health.py` are the pattern), no network, no `RAPIDAPI_KEY`:

1. AC1: three jsearch queries returning 2, 0, 4: three entries, right `query`, `country`, `returned`.
2. AC2: one raises `SourceError(kind="quota")`: `status failed`, `returned 0`, `error_kind quota`; others intact.
3. AC3: all 3 jobs already in seen: `returned 3`, `already_seen 3`, `new 0`.
4. AC4: same job from two queries: one candidate, `query_refs` has both, second query `duplicate 1`.
5. AC5: budget spent and a blocked source: `status not-run`, `returned 0`.
6. Sum invariant over a mixed run (new, seen, blacklisted, duplicate, no-URL).
7. AC6: `fetch_json` mock errors on `/search-v2` (non-auth `SourceError`) and answers on `/search`: `endpoint == "/search"`;
   `/search-v2` answering gives `"/search-v2"`; the mock records that `country=pt` was in the params of both calls;
   `Results` is still a `list`.
8. AC7 table: `Lisboa, PT`, `Porto, Portugal`, `Berlin, DE`, empty -> 2 / 1 / 1; verdicts per the owner rule:
   FAIL (any outside), PASS (only Portuguese, with or without extra no-location), NO-DATA (0 returned, failed,
   not run, only no-location). Also `PT` vs `Portugal` vs `pt`, unknown country code, whitespace.
9. Verdict counts seen/blacklisted/duplicate jobs (a seen outside job still makes FAIL).
10. AC8: query without `country`: no buckets, no verdict, `returned` set.
11. Persisted file: written under `profiles/<pid>/state/queries/`, second run same day makes `...-2.json` and leaves
    the first byte-identical; rows hold keys `candidate_key, query_refs, location, class` and no title/company/url;
    written when nothing is to score (`pipeline prepare` NOTHING TO SCORE path) and picked up by `publish()`
    (`git` fake or a temp repo as in `test_pipeline.py`).
12. AC9: sentinel titles/companies/URLs in mocked results are absent from captured stdout, RUN SUMMARY and
    every file written under the repo checkout (a scan of `Path.cwd()` is not needed: assert the writer only
    targets the data root and `/tmp` work dir).
13. Compatibility: new payload runs through `triage.triage`, `validate.main`, `report.funnel_text` unchanged.
14. AC10: `python -m pytest -q` passes with the existing tests unmodified.

Commands: `PYTHONPATH=src python -m pytest -q tests/test_query_record.py tests/test_source_health.py tests/test_sources.py`,
then `python -m pytest -q`.

## Size and split

One reviewable PR: about 6 source files touched (one new, ~150 lines), ~200 lines of tests, one ADR. Splitting would
leave a half-recorded state (counts without trace). It is reviewable as one PR if commits follow the order above.
Not split.

## Tasks

- [ ] Write `tests/test_query_record.py` (items 1-13) and the adapter test; confirm they fail for the right reason
- [ ] `queryrecord.py`: `COUNTRY_NAMES`, `classify_location`, `verdict`, `QueryLog`, `line`, `write` (next-free file name)
- [ ] `jsearch.py`: `Results(list)` with `.endpoint`; return it from `fetch`
- [ ] `collect.py`: `consider()` returns an outcome; log all five query endings; payload `queries`, `query_ref(s)`
- [ ] `collect.py`: print one count/verdict/endpoint line per query; write the career-data file; no job text in stdout
- [ ] `pipeline.py`: per-query lines in RUN SUMMARY
- [ ] Confirm the record is written on the NOTHING TO SCORE path and committed by `publish()`
- [ ] ADR-106 in `docs/DECISIONS.md` (re-check the number), referring to ADR-096
- [ ] Run `python -m pytest -q`; existing tests unchanged
- [ ] PR description: say the live PASS/FAIL is the owner's read of the next scan (decision 1) and note the city-only risk
