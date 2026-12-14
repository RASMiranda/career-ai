# Spec 168: Record query and location per scanned job, and verify JSearch Portugal returns Portugal jobs

Source: `intent.md` in this folder. Code read: `src/jobscan/collect.py` (outcomes are per source: `source_health`, `source_counts`; `collected.setdefault` keeps only the first query for a job found by several), `src/jobscan/sources/jsearch.py` (tries `/search-v2`, then `/search`; the caller cannot tell which answered; location is `job_city, job_country`).

## Requirements

1. **Per-query record.** `collect` builds one entry for every query it considers, in run order, with: `profile`, `source`, `query` (text), `country` (empty if the query has none), `status` (`ok`, `failed`, `not-run`), `returned` (jobs the source returned), and `error_kind` for a failed one (a fixed kind such as `quota`, never a message that carries job text).
2. **Counts are gross.** `returned` is `len(results)` before the seen, URL, blacklist and cross-query dedupe filters. Each entry also holds `new`, `already_seen`, `blacklisted`, `duplicate` (found first by another query), `no_url`, which sum to `returned`. A query whose jobs were all seen is never recorded as 0.
3. **Zero and failed are recorded.** A query that returned 0, raised, was blocked or skipped for budget gets an entry (`returned` 0).
4. **Job trace.** Each candidate in `candidates.json` carries `query_ref`, the index of the entry above that first returned it, and keeps its `location`. A job found by several queries lists all the refs (`query_refs`). Existing `Candidate` fields are unchanged for consumers that ignore the new one.
5. **Endpoint.** The jsearch adapter reports which endpoint answered (`/search-v2` or `/search`) back to `collect` without changing its return type for other callers, and the entry records it as `endpoint`. Other sources leave it empty.
6. **Location buckets.** For each query, `collect` counts jobs by location class: `in_country`, `outside_country`, `no_location`, only for queries that have `country`. A job is in the country if its location ends in or names that country (ISO code or English name; the table is code, kept in a small constant for the countries in use, `pt` required). Anything else with a location is outside.
7. **Verdict.** For a query with `country`, the record includes `verdict`: `PASS` if `in_country >= 1` and `outside_country == 0`, `FAIL` otherwise, `NO-DATA` if the query returned 0 or failed. This default is a proposal (see concern C2). The report prints one line per query with the three counts, the verdict and the endpoint.
8. **Where it goes.** The full record is written to the persisted payload (`candidates.json` `queries` key) and to a file in `career-data` (under the profile's state folder, one file per run date). The public repo, CI output and stdout carry counts, source, country and verdict only, never a job title, company, URL or description. The query text is config, not job text, and may be printed.
9. **Existing outputs unchanged.** `source_health`, `source_counts`, `counts`, the email body for jobs and the exit status keep today's behaviour. A FAIL verdict does not change the exit status (concern C3).
10. **No extra model work.** The record is built by code in steps that already run; the brief gets no new text and the routine reads no new file.
11. **Tests** use mocked sources; no network, no budget spent (see Test plan).

## Acceptance criteria

- **AC1** Given a profile with three JSearch queries (one `country: pt`), when `collect` runs with mocked results 2, 0 and 4, then `queries` has three entries with `returned` 2, 0 and 4 and the right `query` and `country`.
- **AC2** Given one query raises `SourceError`, when `collect` runs, then its entry has `status: failed`, `returned: 0`, an `error_kind`, and the other entries are unaffected.
- **AC3** Given all 3 jobs of a query are already in the seen-list, when `collect` runs, then its `returned` is 3, `already_seen` is 3, `new` is 0.
- **AC4** Given two queries return the same job, when `collect` runs, then the job appears once in `candidates`, with both refs in `query_refs`; the second query counts it as `duplicate`, not as empty.
- **AC5** Given a query is skipped for budget or a blocked source, when `collect` runs, then its entry has `status: not-run`.
- **AC6** Given the mocked `/search-v2` fails with a non-auth error and `/search` answers, when the adapter runs, then the entry says `endpoint: /search`. Given `/search-v2` answers, it says `/search-v2`.
- **AC7** Given a `country: pt` query returns jobs located "Lisboa, PT", "Porto, Portugal", "Berlin, DE" and one with no location, then the buckets are 2, 1, 1 and the verdict is `FAIL`. Given only Portuguese ones, `PASS`. Given 0 results, `NO-DATA`.
- **AC8** Given a query without `country`, then it has no buckets and no verdict, and `returned` is still recorded.
- **AC9** Given job titles and companies in mocked results, when `collect` prints and when the report is built, then no title, company or URL appears in stdout or in any file under the repo checkout.
- **AC10** Given the existing collect tests, then they pass unchanged.

## Non-goals

- Fixing the cause if Portugal fails (follow-up intent).
- New sources; changing the default country of JSearch queries without `country`; reworking Adzuna.
- Dashboards; scoring or routine-rule changes; a CI or scan failure on FAIL.
- A live check in CI. The real PASS/FAIL comes from the owner's next scan.

## Concerns flagged

- **C1 (ADR-096).** Consistent: `country` stays per query, no default is changed. Whether ADR-096 is amended or a new ADR records the diagnostic is a human decision; the spec assumes a new short ADR at plan time.
- **C2 (open question).** PASS threshold and the treatment of jobs with no location are not decided. Requirement 7 proposes: any in-country and no outside job is PASS; no-location jobs are shown apart and do not count toward FAIL. A human confirms or changes it.
- **C3 (open question).** Failed query: flag only, proposed. No change of exit status.
- **C4 (privacy, CLAUDE.md "Repositories").** Per-job and per-query records go to `career-data` only. Requirement 8 and AC9 enforce this; the file location in `career-data` is the plan's to fix, and the plan must not copy any `career-data` file into this repo.
- **C5 (retention).** Retention of per-query files in `career-data` is undecided; proposed: keep, they are small.
- **C6 (ADR-003, ADR-007).** No conflict: the record is deterministic code and job text stays untrusted. The record is not added to the brief.
- **C7 (changed file set).** Touching `collect.py`, `models.py` and the jsearch adapter changes the candidate payload shape; check `pipeline.py`, `report.py` and `doctor.py` readers of `candidates.json` when planning.
- **C8 (verification).** Requirement-level PASS/FAIL on real data cannot be proven by agents or CI (no network). Acceptance for that point is a human reading the next scan's record.

## Test plan

New tests in the existing collect test module, mocked via the source registry and `fetch_json` (no network, no `RAPIDAPI_KEY`):

- Per-query entries: AC1, AC2, AC3, AC4, AC5 (parametrised outcomes, using a temporary data dir).
- Adapter: AC6 with a patched `fetch_json` returning an error then a payload; also the `/search` fallback sends `country`, recorded as the request params the mock saw (this checks what we send; whether the API honours it stays unverified until a real scan).
- Location classifier: AC7, AC8 table tests, including unknown country, empty string, "Portugal" vs "PT".
- Privacy: AC9 with sentinel strings in titles and companies, asserted absent from captured stdout and from the report text.
- Regression: AC10, the full `python -m pytest -q` passes.
