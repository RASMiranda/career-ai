# Spec 163: Explainable empty scan, then evidence-gated levers

Source: `intent.md` (this folder). Delivery is in ordered slices; each can be its own PR.
Slice A (diagnosis) is read-only and needs the owner's redacted numbers. Slice B (observability)
is code only and ships first. Slices C and D wait for evidence and owner input.

## Findings from the code (no private data read)

- `collect.py` builds `outcomes` only from queries that `queries_for(profile, ...)` yields. A source
  with no query in the profile never enters `outcomes`, so it is absent from `source_health`, the
  RUN SUMMARY, the report and the email. That matches the footer showing only `arbeitnow` and
  `remotive`: adzuna, jsearch and workingnomads most likely have no query for the profile (a
  `career-data` config matter), not a silent failure. A source that has queries but is blocked or over
  budget is already recorded `not-run` (ADR-080 b). To be confirmed by the owner (A1).
- Funnel counts exist only as totals: `counts` (new, already_seen, blacklisted, clipped) and
  `triage` (auto_discarded, to_score, deferred). Nothing is per source, nothing records the
  prefilter reason, and the report and email footer show none of them.
- The only fit threshold in `report.py` is `PENDING_FIT_FLOOR = 70` for "to verify" rows
  (per-profile `pending_fit_floor`). Matches are decided by the model's `disposition`, not a number.
  `apply/policy.py` `min_fit` (85) governs the apply queue, not the email.

## Requirements

### A. Diagnosis (owner-supplied, read-only)

1. The owner supplies redacted per-stage counts for 2026-12-11 and the last N runs (N at least 5):
   collected per source, seen-set, blacklist, prefilter (reject_title, languages, working_level),
   scored, dispositions. The diagnosis names the stage that removed the most and why each missing
   source is absent. No agent reads `career-data`; the numbers go in the issue, free of personal data.
2. Until A1 exists, no filter, threshold or profile value is changed (B excepted).

### B. Observability (code only, may ship first)

3. `collect` records, per source, the number of candidates returned, and per run the totals
   already kept. `candidates.json` gains these per-source counts without removing any existing key.
4. Every source registered in `REGISTRY` that the profile has no query for is reported with a distinct status
   `not-configured`, so it is never omitted. A source whose terms are not reviewed (ADR-080 c) or that
   fails the Adzuna country check (ADR-096) shows `not-run` with the reason. The existing statuses
   `ok`, `empty-unexpectedly`, `failed`, `not-run` keep their meaning and names.
5. The triage step records the prefilter's discards per source and per reason class
   (`reject_title`, `languages`, `working_level`, other), in `candidates.json` and the run summary. Counts only: no
   titles, companies or text.
6. `health_text` and a new funnel line show, per source, `collected / auto-discarded / scored`, plus the
   total "dropped by seen-set / blacklist" and "scored but not surfaced (discarded, low-confidence below
   the floor)". The line appears in the markdown report, the HTML email footer and the RUN SUMMARY, also on
   an empty scan.
7. An empty result (0 matches, 0 to verify) renders the funnel line under "No confirmed matches today" instead of
   the bare sentence. The funnel line never changes whether an email is sent (ADR-080 b, ADR-020).
8. All strings from sources (names, reasons) are HTML-escaped in the email; the funnel uses counts and
   fixed labels only, so untrusted job text never reaches it (ADR-003, ADR-007).
9. `jobscan.doctor` prints the same per-source funnel for the last run, and lists the registered sources
   with no queries for each profile.

### C. Levers (only as far as A supports)

10. Enabling adzuna, jsearch or workingnomads is a `career-data` change by the owner. The code change, if
    any, is limited to what A shows is missing (for example a clearer `not-configured` reason).
11. Working Nomads stays off until the owner records the terms review and the fixture matches a recorded
    response (ADR-080 c). Adzuna and JSearch keep the ADR-096 country rules and per-source budgets.
12. A change to `prefilter`, `pending_fit_floor` or a threshold needs, in the PR: old and new value, the
    count of candidates it would have recovered over the last N runs, and the sample of why they were
    good (redacted). Without that evidence, no change. Location stays a per-user preference, never a hard
    filter (ADR-007, ADR-029). Language deal-breakers stay enforced (ADR-018, ADR-022).

### D. New adapters (last, owner input first)

13. Jobgether: no adapter until the owner supplies a sample response and terms (ADR-080 d). Then the
    adapter ships with the repost collapse of ADR-081 and a recorded fixture. Other boards: only a
    public API or `jobscan.fetchpage` (ADR-021), never scraped search pages (ADR-008), never LinkedIn.
14. Every new source has a manifest with `terms_reviewed` unset by default and a per-source budget.

### Cross-cutting

15. No personal data in code, tests, fixtures or comments; `tests/test_no_personal_data.py` stays green.
16. `python -m pytest -q` passes. No guard, hook or test is weakened.
17. The decision is recorded as the next free ADR (latest seen ADR-101) by a human PR, because
    `docs/DECISIONS.md` is protected.

## Acceptance criteria

- **AC1** Given a profile with queries only for arbeitnow and remotive, when collect runs on fixtures,
  then the sources line also lists adzuna, jsearch and workingnomads as `not-configured`.
- **AC2** Given workingnomads has queries but unreviewed terms, when collect runs, then it shows `not-run`
  with the terms reason and no request is made.
- **AC3** Given a source whose query raises, when the report renders, then it shows `failed` and the funnel
  still renders for the others.
- **AC4** Given 12 collected, 3 seen, 1 blacklisted, 6 auto-discarded by prefilter, 2 scored and both
  `discarded`, when the report renders, then the funnel line shows those figures per source and in total, and
  the empty-scan note appears.
- **AC5** Given an empty scan, when `finish` builds the email, then the footer contains the funnel line and the
  email is sent only under the existing rules.
- **AC6** Given a job title containing HTML or "ignore previous instructions", when the footer renders, then
  the text appears nowhere in the funnel line and the HTML is escaped elsewhere.
- **AC7** Given a `candidates.json` from before this change, when the report renders, then it does not crash and
  shows the funnel with the fields it has.
- **AC8** Given A1 shows the threshold or prefilter did not drop good candidates, then no such change is made.
- **AC9** Given a changed lever, then the PR states old and new value and the recovered count.
- **AC10** `python -m pytest -q` is green, `test_no_personal_data.py` included.

## Non-goals

- LinkedIn, any browser, any apply or recruiter action from the scan.
- Location as a hard filter. Editing `profile.yaml`, `config.yaml` or `authorization.yaml`.
- Designing a score threshold for the email: dispositions stay the model's.
- Changing `apply/policy.py` `min_fit`.
- Editing `docs/DECISIONS.md` or `CLAUDE.md` from an agent.
- Scraping search pages of any board.

## Concerns flagged

1. **ADR-080(b) vs the observed footer.** The ADR says source health is shown; a source without queries is
   omitted, so the promise is incomplete. Requirement 4 adds a status. A human should confirm that
   `not-configured` is an addition and not a rename (the status set is named in the ADR).
2. **ADR-080(c)/(d), ADR-081.** Working Nomads and Jobgether depend on the owner's terms review and sample. The
   request of 2026-11-26 does not satisfy them. Slices C and D are blocked until then.
3. **ADR-007, ADR-029.** Loosening filters must not touch location; checked in R12.
4. **ADR-018, ADR-022.** A looser `languages` or `working_level` rule would conflict with the language
   deal-breakers. Out unless the owner decides otherwise in their own words.
5. **ADR-003, ADR-017.** Nothing here adds apply, browser or LinkedIn behaviour.
6. **ADR-080 consequences.** adzuna and jsearch have no manifests, so the terms gate does not cover them.
   Not changed here; a human may want a follow-up.
7. **Protected paths.** The ADR must come from a human PR (`docs/DECISIONS.md`). Profile and config edits
   belong to the owner in `career-data`.
8. **Evidence gap.** This stage cannot see the funnel. Whether the cause is config (probable, from the
   code) or filters is unproven; success may be an explained empty scan, not a nonzero count (open question 4).

## Test plan

- Unit, `collect`: fixture profile with a subset of sources yields `not-configured` for the rest; unreviewed
  terms give `not-run` with reason; a raising fetch gives `failed` (AC1 to AC3). No network.
- Unit, triage: per-source and per-reason counts equal the discards on a fixture set, and carry no text.
- Unit, `report`: funnel line in markdown and HTML footer for empty and non-empty scans (AC4, AC5); an old
  payload without the new keys renders (AC7); hostile titles stay out of the line (AC6).
- Unit, `doctor`: prints the funnel and the unconfigured sources for a fixture data root.
- Dry-run: `python -m jobscan.pipeline prepare` and `finish` against fixtures in a temp data dir, checking the
  RUN SUMMARY, report and email body.
- Regression: existing health, prefilter and email-send tests unchanged and passing; `tests/test_no_personal_data.py`.
- Lever slices: a test per changed rule using synthetic candidates; the evidence table lives in the PR, not in
  the repo.
