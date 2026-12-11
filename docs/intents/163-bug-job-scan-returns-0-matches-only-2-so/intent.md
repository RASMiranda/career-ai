# Intent 163: Job scan returns 0 matches, only 2 sources reported

## Problem

The scheduled scan of 2026-12-11 reported 0 matches and 0 to verify. Its footer
listed only `arbeitnow ok · remotive ok`. The owner finds an empty result on
consecutive days implausible for a senior Java/Angular profile, and cannot tell
whether the scan is under-sourced, over-filtered, or both.

- `adzuna`, `jsearch` and `workingnomads` adapters exist, and the owner asked on
  2026-11-26 for Working Nomads and Jobgether in the scheduled scan. None show in
  the sources line. Possible causes: not configured for the profile, skipped
  (terms not reviewed, budget, unsupported country), or a reporting gap. ADR-080(b)
  already says source health is shown in the report and email, so this is unsettled.
- An empty result does not say how many candidates were collected, removed by
  the seen-set, blacklist or prefilter, scored, or dropped by the threshold.

## Proposed outcome

From the owner's side, done means:

1. **Diagnosis, with evidence.** For the 2026-12-11 run and recent runs: per source and per
   stage, candidates collected, seen-set, blacklist, prefilter (`reject_title`,
   `languages`, `working_level`), scored, below threshold. It names the stage that removes
   the most, and why each missing source is absent. Read-only; changes nothing.
2. **An explainable empty scan.** The report and email footer carry a one-line funnel
   summary per source. A configured source that returned 0 or failed is marked, using the
   existing SourceHealth statuses (ADR-080(b)), never silently omitted. Valuable whatever the
   diagnosis finds, so it may ship first and on its own.
3. **Levers, only as far as the diagnosis supports.** Enabling existing adapters,
   loosening `prefilter` or the threshold, or new sources. Each change comes with
   before/after funnel numbers; a threshold change also gives old and new value and how many
   candidates it would have recovered. Loosening must recover real candidates, not add noise.
4. **New adapters (Jobgether, other legal remote boards).** Last, gated on owner input.
5. The decision is recorded as the next free ADR (latest seen: ADR-101; check at the time).
6. Acceptance: a fixture dry run shows the missing sources as `ok` or with an explicit failure
   reason; funnel counts appear in report and footer; `python -m pytest -q` is green,
   including `tests/test_no_personal_data.py`; the issue links the evidence.

Suggested order (product owner): diagnosis, observability, levers, new adapters. Each can
be its own spec/PR.

## Affected users and systems

- The profile owner reading the daily email and report.
- `jobscan.report` (`health_text`, `render_markdown`, email footer), collect and
  prefilter stages, `jobscan.doctor`, the pipeline run summary.
- Source adapters: arbeitnow, remotive, adzuna, jsearch, workingnomads, a future Jobgether.
- `career-data` (private): run history, state and profile configuration. This stage and
  agent roles cannot read it, so the diagnosis needs redacted counts supplied by the owner.

## Constraints

- Out of scope: personal data in code, tests, fixtures or the issue thread
  (`tests/test_no_personal_data.py`); anything LinkedIn (CLAUDE.md, ADR-017); location as a
  hard filter (ADR-007, ADR-029); any weakening of CLAUDE.md (untrusted job text, no apply,
  no recruiter contact, no browser from the scan; ADR-003).
- Edits to `profile.yaml`, `authorization.yaml`, `config.yaml` are the owner's, in
  `career-data`; they are not changed by agents.
- ADR-080(c): Working Nomads runs only after the owner records a terms review and a
  recorded response matches the fixture; collect skips unreviewed sources.
- ADR-080(d), ADR-081: Jobgether has no adapter yet; it waits for the owner's sample
  response and terms, and keeps one candidate per normalised (company, title).
- ADR-096: Adzuna fails before the request on unsupported countries; Portugal goes
  through JSearch; JSearch queries without `country` default to `us`. Per-source budgets
  apply.
- ADR-008: website search pages are not scraped; fetching only through `jobscan.fetchpage` (ADR-021).
- `docs/DECISIONS.md` is protected for agents: the ADR is recorded by a human PR.
- Do not design the solution here; that is the spec stage.

## Open questions

1. Can the owner supply redacted per-stage funnel counts for 2026-12-11 and the previous N
   runs (e.g. `python -m jobscan.doctor` output)? Which days were empty?
2. Are `adzuna`, `jsearch`, `workingnomads` enabled in the profile's queries and sources,
   and does the scheduled run have Adzuna/JSearch keys and budget?
3. Has the owner reviewed and recorded the Working Nomads terms (ADR-080(c))? Can they
   provide the Jobgether sample response and terms?
4. Is success a nonzero number of matches, or an explained empty scan? Is a threshold or
   prefilter change allowed only if the diagnosis shows good candidates were dropped?
5. Should the observability piece ship first, before the diagnosis is complete?
