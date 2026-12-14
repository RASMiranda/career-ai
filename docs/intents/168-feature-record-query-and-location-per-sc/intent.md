# Intent 168: Record query and location per scanned job, and verify JSearch Portugal returns Portugal jobs

## Problem

The owner cannot tell whether the JSearch query for Portugal (`country: pt`, ADR-096) returns jobs located in Portugal. On the 14 Dec 2026 scan JSearch returned 6 jobs across 3 queries, and nothing recorded which query or location each job came from. `collect` keeps `source_health` and `source_counts` per source, so "jsearch ok" can come entirely from the other JSearch queries. A query that returned zero, failed, or whose jobs were all already seen or deduplicated looks the same as one that never ran. The result was NOT VERIFIABLE, which is not proof that no Portuguese jobs came back.

## Proposed outcome

Seen from the owner's side, done means:

1. **Per-query record.** A run's persisted output lists every configured query with source, query text, `country` and the number of jobs returned. Zero and failed queries are included. Jobs already seen, blacklisted or deduplicated across queries still count toward the query that returned them, so a query never looks empty because of them.
2. **Traceability.** Each collected job can be traced after the run to its query and its location.
3. **Verdict.** After a real scan, the JSearch Portugal query is reported PASS or FAIL, with how many of its jobs are in Portugal, outside it, or have no location.
4. **Cause.** If it returns jobs outside Portugal, or none, the cause is named, and the report notes which endpoint answered. Whether the `/search` fallback accepts `country` (open since #156) is stated as verified or still unverified, never assumed.
5. **Tests.** The per-query record is covered by tests with mocked sources and no live API calls.

Out of scope:

- Fixing the cause. That is a follow-up intent once the diagnostic names it.
- Adding sources.
- Changing the default country of JSearch queries that have no `country` (ADR-096 keeps the provider default; a change is a separate decision).
- Reworking Adzuna.
- Any dashboard.
- Changes to scoring or to the routine's rules.

## Affected users and systems

- The owner, who reads the report and decides what to fix.
- `jobscan.collect` and its persisted payload, the report and email builders, the seen-list, and the JSearch source adapter.
- The private `career-data` repo, where per-job and per-query records are stored.
- The scan routine, whose behaviour must not change beyond recording more.

## Constraints

- Per-job and per-query records belong in `career-data`. This public repo, CI output and logs stay free of job text and personal data (CLAUDE.md "Repositories"; no personal data in `career-ai`).
- ADR-096: Portugal is a JSearch query with a per-query `country`; queries without `country` keep the provider default. This intent must stay consistent with it.
- ADR-003 and ADR-007: the model scores, code acts. Recording is done by deterministic code, and job text stays untrusted data.
- Tests use mocked sources only (no network; no live API spending against the monthly budget).
- The scan routine must not read extra files or spend extra model turns: the record is produced by the pipeline steps that already run.
- The agents in this stage have no network. A real-scan PASS/FAIL can only come from the owner's next scan, not from this change's CI.

## Open questions

- Is the "after a real scan" verification a human step, accepted by the owner reading the next scan's record, with mocked tests as the only automated acceptance? The product owner suggests yes.
- What is the PASS threshold: any job in Portugal, or at least N% of located jobs?
- Are jobs with no location a separate bucket, or counted toward FAIL?
- Should a failed query only be flagged, or should it affect the scan's exit status?
- How long are per-query records kept in `career-data`?
- Does ADR-096 need an amendment, or does this need a new ADR?
- Is the per-job query and location trace written into `candidates.json`, the seen-list, or a separate file in `career-data`? (Left to the spec and tech-lead; not decided here.)
