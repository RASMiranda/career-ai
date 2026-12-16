# Intent 181: A guest source with no budget share is reported as 20 source errors

## Problem

Expected: a scan-only guest that was never granted a keyed-source share (ADR-107) shows that source as
"not configured" in one note. The run summary does not call this a failure.

Actual (scan of 2026-12-16): the guest's 10 Adzuna and 10 JSearch daily queries each logged
`<source>: budget share 0, skipped`. The run summary counted 20 source errors and listed both sources as `not-run`.
Only arbeitnow and remotive ran. The guard worked as designed. The report makes a missing configuration look like
20 faults, and a reader cannot tell it from a real outage.

Cause (verified in code):

- `src/jobscan/collect.py:127-135`: for a guest, `share` is the profile's `budget_share`, or `{}` when absent.
- `src/jobscan/state.py:73-87` (`Budget.remaining`, `stop_reason`): a guest gets 0 for a keyed or limited source
  with no entry in `share`. The reason is `budget share 0`. A share used up mid-month gives `guest budget share used`.
- `src/jobscan/collect.py:194-200`: each skipped query appends one error line and one `not-run` outcome, with no
  difference between "never granted" and "granted and spent".
- `collect.py:226-230` already has `HEALTH_NOT_CONFIGURED` for a source no query names. A never-granted share does
  not reach it, because the queries do name the source.
- `pipeline.py:220` prints `source errors: len(payload["errors"])`, so every skipped query counts.

## Proposed outcome

1. For a guest whose share for a keyed or limited source is absent or 0, the scan skips the source as today
   (no request, no widening of access), and reports it once: one `not configured` note per source instead of one
   error per query. The source's health is `not-configured`, not `not-run`, and the line does not count in
   "source errors".
2. A share that was granted and used up (`guest budget share used`) and a spent shared pool
   (`monthly budget exhausted`) stay visible as errors, unchanged.
3. The owner's behaviour is unchanged.
4. The per-query log (ADR-106) still records each skipped query as `not-run`.
5. Tests: a guest with no share gives zero errors and one note per source; a guest with a share that runs out
   still gives `guest budget share used`; the owner is unchanged; the guard stays in `Budget`.

## Affected users and systems

- Scan-only guest profiles and the owner reading the run summary and report.
- `jobscan.collect` (the skip branch, health computation, `reasons`), `jobscan.state.Budget` (a way to tell
  "never granted" from "used up"), `jobscan.pipeline` (error count), and the report/email health line.

## Constraints

- ADR-107: a guest takes no keyed-source request unless `budget_share` grants it. The default must not widen
  a guest's access. The guard stays in code.
- ADR-003 and ADR-017 to ADR-022 are not touched. ADR-106 query log keeps its per-query rows.
- Never read or edit a `profile.yaml`. Choosing the guest's `budget_share` values and trimming its queries is the
  owner's decision, in `career-data`. Arithmetic from the issue's figures (not verified): JSearch limit 200 with
  about 93 used by the owner leaves about 107; Adzuna limit 250 with about 62 leaves about 188. Ten daily queries
  need about 310 a month per source, so a share alone is not enough.
- Asking for `budget_share` in the `add-profile` skill edits `.claude/**`, which agents cannot write. A human
  makes that change. It is not part of this code fix.
- Do not design the solution here; that is the spec stage.

## Open questions

1. Does "not configured" mean only an absent entry, or also an explicit `0`? An explicit 0 may be a deliberate
   choice, and it reads the same.
2. Should the note be one line per source or one line per profile?
3. Should an absent share be a hint for `python -m jobscan.doctor` or `preflight`, so the owner sees it before
   the scan?
