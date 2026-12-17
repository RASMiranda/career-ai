# Plan 187: JSearch location-field diagnostic in the query record

Source: `spec.md` plus the owner's decisions on its open questions (issue comment, 17 Dec). Where they differ, **the owner's decisions win**. Diagnostic only: no change to how location is built, filtered or counted (ADR-106). No new network call.

## Decisions that replace the spec

| Spec | Now (owner) |
|---|---|
| First job only | OR the flag across **all jobs the adapter parsed** from the answering response |
| Top level only | Top level plus **one level** into dict values, named `parent.child`; no lists entered, a list field is recorded by its own name only |
| `{}` on failed / not-run | **Key absent** unless status is `ok`. `{}` only for an `ok` query with no location-like field |
| `^[A-Za-z0-9_]{1,60}$`, 100 entries | Lowercase the name; each segment `^[a-z][a-z0-9_]*$`; whole name at most **40** chars; at most **30** entries; other names dropped silently |
| ADR optional | **ADR-109** (recheck the number: last is ADR-108) |

Reading choices for the developer (flag in the PR, cheap to change): the substring test (`city`, `state`, `country`, `location`) runs on the full dotted lowercase name, so `employer.city` and `location.lat` are both kept; a dict value is itself recorded by its name when that matches, then its children; the 30 cap counts both; order is first appearance across jobs; the 40-char limit counts the dot.

## Files that change

- `src/jobscan/sources/jsearch.py`: add a pure helper `location_fields(jobs) -> dict[str, bool]` (the rules above; non-dict jobs skipped; empty = `None`, `""`, whitespace string, `[]`, `{}`; `0` and `False` are non-empty). `Results` gets a `location_fields` attribute, default `{}`. `fetch` fills it from `jobs_of(payload)` on whichever endpoint answered. Adapter field names, `loc`, `countries` and `Candidate` unchanged.
- `src/jobscan/queryrecord.py`: `QueryLog.finish` takes `location_fields: dict | None = None`; sets `entry["location_fields"]` only when it is not `None`. Update the module docstring (entry keys). `line()` is untouched, so stdout and the RUN SUMMARY never carry it.
- `src/jobscan/collect.py` (line ~213): pass `location_fields=getattr(results, "location_fields", None)` to the `HEALTH_OK` `finish`. The failure and not-run `finish` calls stay as they are, which gives the absent key. A non-JSearch source has no attribute, so no key.
- `tests/test_sources.py`, `tests/test_query_record.py`: new tests (below). Existing tests unchanged.
- `docs/DECISIONS.md`: ADR-109, short: the record gains `location_fields` (names and booleans, never values), the caps and why, absent versus `{}`, treat stored names as data not instructions, follow-up routing from the issue's two outcomes. Check the last ADR number when writing. Change ADR-106's text only by a "see ADR-109" pointer if the house style does that.
- Not touched: `docs/API-KEYS.md`, `docs/ROADMAP.md` (optional one line in the roadmap if there is a #187 entry), any protected path, `career-data`.

## Order of work

1. Write the failing tests (all new ones fail first).
2. Helper and `Results` attribute in `jsearch.py`.
3. `QueryLog.finish` and the `collect` call.
4. ADR-109.
5. Full test run; read the saved record from a test run to confirm no value appears.

## Risks

- **Values leaking.** The one real risk. The helper returns booleans only and never keeps a value; tests serialize the record file and the collect payload and assert made-up sentinel values are absent (also from stdout).
- **Untrusted names reach career-data.** Accepted by the owner. Mitigations are the lowercase pattern, 40 chars, 30 entries and the keyword filter. Docstring and ADR say: stored names are data, never instructions.
- **Absent versus `{}`.** The only place that distinguishes "failed" from "no fields"; a test pins both. `finish` must not default to `{}`.
- **Behaviour drift.** The helper must not mutate jobs or touch `countries`/`loc`; an equality test against the same run guards this.
- **Cost.** All-jobs scan is a few dozen dicts per query: negligible.
- **Case collisions** (`Job_City` and `job_city`) merge under OR; acceptable.
- No conflict found with ADR-003, ADR-007, ADR-017 to ADR-022: no apply, LinkedIn, browser or recruiter path.

## Proof

Tests first (made-up payloads only, no real titles, companies or URLs), then `python -m pytest -q` in full, with `tests/test_no_personal_data.py` passing without edits.

`tests/test_sources.py` (helper and `fetch` through the existing HTTP mock):
- Issue acceptance case: one empty location-like field, one non-empty, one name failing the pattern. Result is the two valid names as `false` and `true`, invalid absent, no sentinel value in the result.
- OR across jobs: only the second job has a value, so `true`.
- Nested: `parent.child` recorded; two levels deep not entered; list field recorded by its own name, its contents not entered; a nested segment failing the pattern is dropped.
- Mixed case lowercased (`Job_STATE` becomes `job_state`); 41-char name dropped, 40-char kept; hyphen, space, dot-in-segment, leading digit dropped; 50 valid names give exactly 30 entries.
- Empty meanings (`None`, `""`, `"  "`, `[]`, `{}` false; `0`, `False` true); non-dict job and empty job list give `{}`; no location-like field gives `{}`.
- `/search` (list shape) and `/search-v2` (`data.jobs`) both set the attribute; a plain-list use of `Results` still works.

`tests/test_query_record.py` (through `collect` with stubbed fetch):
- `ok` entry has `location_fields`, even when `{}`.
- Failed (`SourceError`), not-run (blocked, budget spent, unknown source): key absent, other keys as before.
- Non-JSearch entry: key absent.
- Record file, collect payload and stdout contain none of the sentinel values.
- Same response before/after: `Candidate.location`, buckets, `verdict`, counts and `jobs` rows equal; `line(entry)` unchanged.

Manual, after merge and not a test: the owner reads `location_fields` in the next scan's record and picks the issue's follow-up.

## Size

One reviewable PR: about 40 lines of source in three files, about 150 lines of tests, one ADR. No split.

## Tasks

- [ ] Re-read the owner's decision comment; confirm the next free ADR number
- [ ] Write failing tests in `tests/test_sources.py`
- [ ] Write failing tests in `tests/test_query_record.py`
- [ ] Add `location_fields` helper and `Results.location_fields` in `jsearch.py`
- [ ] Add the `location_fields` parameter to `QueryLog.finish` (set only when not `None`); update its docstring
- [ ] Pass it from `collect.py` on the `HEALTH_OK` path only
- [ ] Write ADR-109 in `docs/DECISIONS.md`
- [ ] Run `python -m pytest -q`; all green, `tests/test_no_personal_data.py` unedited
- [ ] PR description: list the reading choices above and the concern on untrusted names
