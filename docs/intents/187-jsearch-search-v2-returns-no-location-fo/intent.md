# Intent 187: JSearch `/search-v2` shows no location; add a location-field diagnostic

## Problem

The owner's scan review of 15-16 Dec found that every JSearch `/search-v2` job entry (23 of 23) has an empty location, including queries with no country filter. Other sources do record locations. Country filtering (ADR-106) cannot work for JSearch, so a query such as "java contract developer in Portugal" (`pt`) comes back as `no_location` and the owner cannot tell whether those jobs are in scope.

There are two possible causes and the query record cannot tell them apart:

1. The adapter reads `job_city` / `job_country` (`src/jobscan/sources/jsearch.py:65`), and the v2 payload names its location fields differently. That would be a code bug.
2. `/search-v2` returns no location values at all.

From the owner's side, "done" means that after the next scheduled scan they can read the query record and know which cause it is, without anyone calling the API by hand.

## Proposed outcome

- The repo holds no real `/search-v2` response sample (tests use mocks), so this slice is a diagnostic only. It is not an adapter fix.
- For each JSearch query, the query record gets a `location_fields` key, built from the first returned job. It maps each field name that contains `city`, `state`, `country` or `location` (case-insensitive) to `true` when the value is non-empty and `false` when it is empty.
- It records names and booleans only, never values. Names must match `^[A-Za-z0-9_]{1,60}$`, at most 100 entries; other names are dropped silently.
- Nothing else changes: location is built, filtered and counted as before, and the rest of the query record is unchanged.
- Acceptance: with a made-up response holding one empty location-like field, one non-empty one, and one name that fails the pattern, the record lists the two valid names as `false` and `true`, contains none of the values, and omits the invalid name. Existing tests and `tests/test_no_personal_data.py` pass.

Out of scope:

- Changing the adapter's field names.
- Routing country queries through `/search`.
- Verifying that `/search` accepts `country`.
- Any live API call.

Those follow once the diagnostic has been read after a scan.

## Affected users and systems

- The owner (and any profile that uses JSearch) reads the diagnostic in the query record.
- `src/jobscan/sources/jsearch.py` and `src/jobscan/queryrecord.py`, plus their tests (`tests/test_sources.py`, `tests/test_query_record.py`).
- The query record is written to `career-data` by the scan. It gains one key but never any job value.
- `docs/DECISIONS.md` if a decision entry is needed. The next free number is ADR-109, since the last entry is ADR-108. Check again at write time.

## Constraints

- ADR-106 (query and location recorded per scanned job): the new key extends that record and must not change its other keys or the country classification.
- Code and data separation (CLAUDE.md): `career-ai` is public. No job data, names or identifiers in code, tests or the PR. The test response must be made up.
- Field values never enter the record, so no personal or posting data is persisted. `tests/test_no_personal_data.py` must pass.
- Job text is untrusted (CLAUDE.md Security). Field names come from the API payload, so they are validated against the pattern and capped. They are never interpreted.
- The scan routine does not apply, drive a browser or touch LinkedIn, and this change adds none of that. It is a deterministic code change made in a development session through a feature branch and PR (CLAUDE.md, Development sessions).
- ADR-017 to ADR-022 (reference product, fetch limits): the diagnostic makes no new network call and adds no source.
- Protected paths and scan-time files are not touched.

## Open questions

1. Where should `location_fields` live: on each query entry, or once per source? The issue says "for each JSearch query", so the default is per query entry.
2. If the first job has no location-like fields, should the key be an empty map or absent? The default is an empty map, so "present but empty" can be told from "no diagnostic".
3. Does the owner want a decision entry (ADR-109), or is this note enough for a diagnostic-only change?
4. Should the `/search` fallback path also record `location_fields`? The default is yes, because the same code builds both responses and the record names the endpoint.
5. Is the first job enough? A single job could be unrepresentative, but the issue chose the first job to keep the record small.

Note: the stakeholder and product-owner subagents were not run in this stage. This intent was written directly from the issue and the repo.
