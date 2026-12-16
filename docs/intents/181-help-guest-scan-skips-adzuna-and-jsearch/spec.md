# Spec 181: A guest source with no budget share is reported as `not configured`, not as source errors

Intent: `intent.md`. Owner answers (issue #181, last comment): an explicit `0` counts as "not configured" for
reporting, with a distinct reason text; `add-profile` should ask for `budget_share` (human edit).

## Requirements

1. **Access unchanged (ADR-107).** For a guest (`share is not None`), a keyed or limited source whose share is
   absent or `<= 0` takes no request. `Budget.remaining` returns 0 for it exactly as today. The default does not
   widen access.
2. **Classification lives in `Budget`.** `Budget` exposes a way to tell "never granted" (share absent or 0, while
   the shared pool still has room) from "granted and used up" and from "pool exhausted". The existing
   `stop_reason` strings `guest budget share used` and `monthly budget exhausted` stay as they are. The
   never-granted case returns two distinct reasons: `no share set` (key absent) and `share set to 0` (explicit 0).
3. **One note per source, not per query.** In `collect`, a skipped query whose reason is never-granted adds no line
   to `errors`. Instead, one note per source per run is added to a separate `notes` list in the payload, e.g.
   `adzuna: not configured (no share set)`. With several profiles in one run the note names the profile.
4. **Health.** A source skipped only for a never-granted share has health `not-configured`, not `not-run`. It is
   not in `sources_run`. If a source also ran for the owner's profile in the same run, its health stays that of
   the queries that ran.
5. **Source-error count.** `pipeline.py` "source errors" counts `errors` only. A never-granted skip adds 0.
6. **Still errors, unchanged.** `guest budget share used` and `monthly budget exhausted` still add one error line
   per skipped query and count as `not-run`.
7. **Query log (ADR-106).** Each skipped query is still logged with outcome `not-run`, one row per query.
8. **Owner unchanged.** With `share is None`, behaviour, errors, health and notes are identical to today.
9. **Surface.** The report and email health line show `not configured` for such a source. The notes list is shown
   once, and is not mixed into the error section. A payload without `notes` (older file) still loads.
10. **Preflight hint (open question 3, minimal).** `preflight` prints one line for a guest that names a keyed or
    limited source in its queries with no positive share. It reads only `budget_share` and query sources, never
    `applicant` or `answers`. If this proves larger than a few lines, defer it and say so.
11. **Docs.** README "Adding a profile" and the ADR-107 notes say a never-granted share is reported as
    `not configured`, with the reason texts above.

## Acceptance criteria

- **Given** a guest with 10 Adzuna and 10 JSearch queries and no `budget_share`, **when** `collect` runs, **then**
  no keyed request is made, `errors` has no adzuna/jsearch line, the payload has one note per source, health of both
  is `not-configured`, and "source errors" is 0.
- **Given** the same guest with `budget_share: {adzuna: 0}`, **when** it runs, **then** the Adzuna note reads
  `share set to 0`, health is `not-configured`, and no request is made.
- **Given** a guest with `budget_share: {jsearch: 2}` and 3 JSearch queries, **when** it runs, **then** two
  requests are made and the third logs `jsearch: guest budget share used, skipped` as an error, health `ok`.
- **Given** a guest with no share and a pool already exhausted by others, **when** it runs, **then** the reason is
  `monthly budget exhausted` and it is an error, as today.
- **Given** the owner (no share), **when** it runs with the pool spent, **then** output equals today's.
- **Given** the skipped guest queries, **when** the query log is read, **then** each has outcome `not-run`.
- **Given** the guest's scan, **when** the report is built, **then** the health line shows `not configured` for
  both sources and the notes appear once.

## Non-goals

- Choosing the guest's `budget_share` values or trimming its queries: owner-only, in `career-data` (owner
  suggestion: `{jsearch: 60, adzuna: 124}`, 2 and 4 daily queries). Not verified against the query log.
- Editing `.claude/skills/add-profile/SKILL.md`: protected path, a human makes it (owner's suggested wording is
  in the issue).
- Granting a default share, or changing the quota maths, pool sharing or the guest guard.
- Changing any `profile.yaml`, `authorization.yaml` or `career-data`.
- Changing how real source failures (`failed`, blocked) are counted.

## Concerns flagged

1. **ADR-107 (default must not widen access).** The change is reporting only; criteria 1 and 2 test that
   `remaining` is unchanged. No conflict, provided the guard stays in `Budget`.
2. **ADR-106 (query log).** Rows must stay one per query; requirement 7. No conflict.
3. **Payload shape.** Adding a `notes` list touches the collect payload read by `pipeline`, report and email.
   Not an ADR conflict. A human should confirm a new key is preferred to a new health-only display.
4. **Hiding a deliberate misconfiguration.** Removing the errors makes a forgotten share quieter. Mitigated by the
   health line, the note and the preflight hint (requirement 10). A human should confirm that is enough.
5. **Protected path.** The `add-profile` change needs a human edit under `.claude/**`; not an ADR conflict.
6. **Process.** The product-owner and stakeholder subagents were not run: the owner has already answered the
   open questions in the issue, and a previous spec run ended without a report. This spec was written directly.

No conflict found with ADR-003 or ADR-017 to ADR-022.

## Test plan

Add to the existing collect/state tests (offline, fake sources, no network):

- `Budget`: guest with absent key, explicit 0, used-up share, and exhausted pool give the four reasons; `remaining`
  values are unchanged for all four; owner path unchanged.
- `collect`: the guest-without-share scenario (no errors, one note per source, health `not-configured`, no fetch
  called); explicit 0; share used up (error, `ok`); pool exhausted (error); owner regression.
- Query log: skipped rows are `not-run`.
- `pipeline`: "source errors" is 0 for the no-share guest; `notes` missing from an old payload does not raise.
- Report/email: health line shows `not configured`; notes appear once.
- `preflight`: hint appears for a guest with keyed queries and no share, and not for the owner or a guest with a share.
- Run `python -m pytest -q`; no existing test is changed to pass.
