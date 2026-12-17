# Spec 187: JSearch location-field diagnostic in the query record

Source: `intent.md` (same folder). Diagnostic only; the adapter's field names and the country classification do not change (ADR-106).

## Requirements

1. For every JSearch query that gets an answer (status `ok`), the query entry gets a key `location_fields`, built from the **first job** of the answering response (`jobs_of(payload)[0]`).
2. `location_fields` maps a field name to a boolean. A name is included when it contains `city`, `state`, `country` or `location`, case-insensitive, and the job is a dict with top-level keys.
3. The boolean is `true` when the value is non-empty, `false` when it is empty. Empty means `None`, `""`, a whitespace-only string, `[]` or `{}`. Any other value, including `0` and `False`, is non-empty.
4. Only names matching `^[A-Za-z0-9_]{1,60}$` (full match; use `fullmatch`) are kept. Other names are dropped silently, with no error and no log of the name.
5. At most 100 entries, taken in the payload's key order after filtering.
6. Values never enter the record, the stdout line, the RUN SUMMARY or `candidates.json`. Only names and booleans do.
7. When the first job has no location-like field, `location_fields` is `{}` (present, empty). When the query returned no job, failed, or was not run, the key is `{}` too, so every JSearch entry has the key. Non-JSearch entries do not get the key. (Resolves intent open questions 2 and 1 with the defaults; see Concerns.)
8. The key is set whichever endpoint answered (`/search-v2` or `/search`), since one code path builds both (open question 4, default).
9. Nothing else changes: `Candidate.location`, `countries`, the in/outside/no_location classification, the verdict, the counts, the `jobs` rows and the existing entry keys are byte-for-byte as before. The diagnostic makes no new network call.
10. `Results` carries the diagnostic (for example a `location_fields` attribute, default `{}`), and `collect` passes it to the query log through `log.finish` or an equivalent. A caller that treats `Results` as a plain list is unaffected.
11. A job that is not a dict, or a payload whose first element is not a dict, gives `{}` and raises nothing.

## Acceptance criteria

- **AC1** Given a made-up response whose first job has `job_city: ""`, `job_country: "XX"` and a field named `bad name!` holding a location-like value, when the query is collected, then the entry's `location_fields` is exactly `{"job_city": false, "job_country": true}` and `bad name!` is absent.
- **AC2** Given the AC1 run, when the record file and the collect payload are serialized, then no field value from the response appears in either, and no value appears in the stdout line.
- **AC3** Given a first job with mixed-case names such as `Job_STATE` and `locationText`, when collected, then both are included.
- **AC4** Given a name longer than 60 characters, or one with a hyphen, dot or space, when collected, then it is omitted.
- **AC5** Given a first job with 150 valid location-like names, when collected, then `location_fields` has exactly 100 entries.
- **AC6** Given a first job with no location-like field, or an empty job list, when collected, then `location_fields == {}`.
- **AC7** Given a JSearch query that fails with a `SourceError`, or is not run, when collected, then the entry has `location_fields == {}`, and the other keys are as before.
- **AC8** Given a non-JSearch source query, when collected, then the entry has no `location_fields` key.
- **AC9** Given the same response before and after the change, when collected, then `Candidate.location`, the country buckets, the `verdict`, the counts and the `jobs` rows are equal.
- **AC10** Given an answer from `/search` (list shape) and one from `/search-v2` (`data.jobs` shape), when collected, then each gets `location_fields` from its first job.
- **AC11** `python -m pytest -q` passes, including `tests/test_no_personal_data.py`, and the existing query-record tests are unchanged.

## Non-goals

- Changing the adapter's field names or how location is built, filtered or counted.
- Routing country queries through `/search`, or verifying that `/search` accepts `country`.
- Any live API call, or storing a real response sample.
- Inspecting jobs beyond the first, or nested objects (see Concerns).
- Changing the verdict, the stdout line format or the RUN SUMMARY.

## Concerns flagged

1. **ADR-106 (record shape).** The key extends the record and is outside the list in ADR-106(a). The "does not change other keys" rule holds; whether it needs its own ADR is for the owner (intent open question 3). If yes, the next free number is ADR-109 (last is ADR-108); recheck at write time (ADR-104). Recommendation: a short ADR-109, because it changes the published record's schema.
2. **Untrusted names reach a published repo.** Field names come from the API payload and are written to `career-data`. The pattern and caps limit this, but up to 60 alphanumeric characters per name can still carry a short text. CLAUDE.md "Security" (job text is untrusted): names are validated and never interpreted. A human should accept this residual risk or ask for an allow-list of known stems instead.
3. **First job only.** One job may be unrepresentative: a first job with a missing field would read `false` or absent. The intent accepts this to keep the record small. Alternative: OR the flag across all jobs of the response (still names and booleans). Owner to decide.
4. **Top-level fields only.** If `/search-v2` nests location (for example under an object), this diagnostic sees only the top-level name and a `true` for a non-empty object, not its inner names. Such a result would still be informative but would need a second diagnostic. Owner to decide whether to descend one level.
5. **Key for failed or empty queries.** Requirement 7 uses `{}` for these; this is read as "no diagnostic available" and is indistinguishable from "no location-like field". The `status` and `returned` keys already tell them apart. Say if the key should instead be absent on failure.
6. No conflict found with ADR-017 to ADR-022, ADR-003 or ADR-007: no new network call, no new source, no apply or LinkedIn path. Stakeholder and product-owner subagents were not run in this stage; the spec was written directly from the intent and the code.

## Test plan

Tests use made-up payloads only (no real response, company, title or URL), in the style of the existing mocks.

- `tests/test_sources.py`: a unit test for the helper that builds the map and for `fetch` setting it on `Results` (AC1, AC3 to AC6, AC10, requirement 11), including the 100 cap and the pattern, and that no value appears in the map.
- `tests/test_query_record.py`: through `collect` with a stubbed fetch: AC1 and AC2 (serialize the saved record file and the payload and assert the made-up values are absent), AC7, AC8, AC9 (compare location, buckets, verdict and jobs against the same run's expected values).
- Run `python -m pytest -q` in full; `tests/test_no_personal_data.py` must pass without edits (AC11).
- Manual after merge, not a test: the owner reads `location_fields` in the next scan's query record and picks the follow-up from the issue's two outcomes.
