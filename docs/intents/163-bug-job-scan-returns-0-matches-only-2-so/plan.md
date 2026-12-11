# Plan 163: Explainable empty scan (slice B now), levers and adapters later

Source: `spec.md` and the owner's answers on the issue. Owner decisions that bind this plan:
`not-configured` is added to the ADR-080(b) status set; history is not stored, so slice B ships
first; the ADR is **ADR-103** (ADR-102 is taken; re-check the last number on `main` at merge time and
never renumber an existing entry); Working Nomads terms review and the Jobgether sample are still
with the owner, so slice D waits.

## Sizing (scrum master part, written by me; no subagent was run)

Four slices (spec A to D). Only **B is buildable now**, and it is one reviewable PR (about 5 source
files, 5 test files, one ADR entry). A is owner data and needs no code. C is mostly a `career-data` change by
the owner (move adzuna/jsearch queries from `weekly_queries` to `daily_queries`, within budget); the code part is
nil or tiny and is gated on B's numbers. D is blocked on owner input. **Split: this PR = slice B only.** Open a
follow-up issue per C and D when their inputs exist. Do not add `agent:build` work for C or D from this plan.

Evidence so far (from the owner's table): adzuna and jsearch ran only on the two Mondays, and those are the only
two days with a match. Daily queries are four, against a 578-entry seen-set. The diagnosis (a config gap,
plus likely repeat of seen jobs) is a hypothesis until B's funnel exists.

## Files that change (slice B)

- `src/jobscan/collect.py`: per-source returned counts (`source_counts`) in the payload, no key removed. After the
  query loop, add every `REGISTRY` source absent from `outcomes` as `not-configured` (new constant
  `HEALTH_NOT_CONFIGURED`), so it enters `source_health`. `sources_run` must keep excluding it (and `not-run`).
  Keep `source_health()` meanings for the four existing statuses. A source with queries but blocked stays
  `not-run` and the reason already in `errors`; make the reason reach the sources line (short fixed text, from
  `blocked_reason`/budget, never job text). Also print the `not-configured` sources in the stdout `sources:` line.
  Why: today an unconfigured source is simply absent (the footer in the issue).
- `src/jobscan/triage.py` and `src/jobscan/pipeline.py`: `reject_reason` returns free text including title regex
  and language names; add a small reason-class mapper (`reject_title`, `languages`, `working_level`/snippet,
  `require_any`, other) used only for counting, and have `triage` (or `cmd_prepare`) tally discards per source and
  class. Store in `payload["triage"]` next to the existing keys (`by_source`: collected, auto_discarded,
  to_score; `by_reason`: class to count). Keep the `triage()` 3-tuple return so callers and tests do not break; compute
  the tally from `auto` plus candidate `source` fields. Counts only.
- `src/jobscan/report.py`: new `funnel_text(candidates, decisions)` returning one line from counts and fixed labels
  only: per source `collected / auto-discarded / scored`, totals for seen-set and blacklist, and "scored but not
  surfaced" (discarded or low-confidence below the floor). Tolerant of missing keys (old payloads). Show it in
  `render_markdown` (under the sources line; in the empty case under "No confirmed matches today"), and in
  `render_email` footer (HTML-escaped as a whole). Pass the data through `build_deliveries` and `main`. Do not touch
  the `send` rule.
- `src/jobscan/pipeline.py` RUN SUMMARY: print the funnel line and the by-reason counts next to the existing lines.
- `src/jobscan/doctor.py`: add a read-only mode (for example `--funnel`, no network, spends no quota) that prints the
  last run's funnel from the saved `candidates.json`/report and lists registered sources with no query per
  profile. The existing live probes stay unchanged. Check how doctor is invoked in `tests/test_doctor.py` first.
- `docs/DECISIONS.md`: append ADR-103 (decision: add `not-configured`, record and show the funnel, levers only with
  evidence; consequences incl. ADR-080(b) amendment, adzuna/jsearch still have no manifest). Append only.
- Tests (below). No fixtures with real data.

Not changed: `profile.yaml`, `config.yaml`, `authorization.yaml`, `apply/policy.py`, `CLAUDE.md`, prefilter rules,
`pending_fit_floor`, any source adapter, `MANIFESTS`.

## Order of work

1. Write the failing tests first (list in Proof).
2. `collect.py`: `not-configured` and per-source counts.
3. Triage tally and reason classes.
4. `report.py` funnel line; wire markdown, email, deliveries.
5. RUN SUMMARY; doctor mode.
6. ADR-103. Run the full suite. Dry run on a temp data dir.

## Risks

- **Persistence.** Per-stage counts are not kept anywhere; the dated report `reports/<day>.md` is the only history, so
  the funnel line must be in the markdown report, or tomorrow's diagnosis again has no data.
- **Status change breaks consumers.** Anything that treats every key of `source_health` as "ran" (`sources_run`,
  `validate`, `doctor`) must be checked with grep; a `not-configured` source must not read as a failure.
- **Untrusted text.** Reason classes are mapped to fixed labels; never interpolate `reject_reason` text, titles or
  source-provided strings into the funnel (ADR-003). Escape the whole line in HTML.
- **Old payloads** lacking the new keys must render (AC7).
- **Email trigger.** The funnel must not make an empty scan send an email (ADR-020).
- **Pre-existing tests** assert exact `health_text` and RUN SUMMARY text; extend rather than weaken them.
- **ADR text** stays free of personal data; the numbers table lives in the issue, not the repo.
- **Scope creep:** do not enable Working Nomads or add Jobgether here (terms not reviewed), and do not touch
  thresholds without evidence (AC8).

## Proof

New tests, written first (names indicative):

- `tests/test_source_health.py`: profile with queries for arbeitnow and remotive only gives adzuna, jsearch and
  workingnomads `not-configured` (AC1); workingnomads with a query and no `terms_reviewed` gives `not-run`, with
  the reason, and the fetch is never called (AC2); a raising fetch gives `failed` and the others still report (AC3);
  `sources_run` excludes `not-configured`.
- `tests/test_triage.py`: per-source and per-class counts equal the discards on a synthetic set (title regex,
  language, snippet, required terms); no title or company text in the tally.
- `tests/test_report.py`: funnel line for 12 collected, 3 seen, 1 blacklisted, 6 auto-discarded, 2 scored and
  discarded, in markdown and HTML, with the empty-scan note (AC4); email footer on an empty scan, `send` stays
  False without waiting applications (AC5); hostile title ("`<b>`", "ignore previous instructions") absent from the
  line (AC6); a payload without the new keys renders (AC7).
- `tests/test_pipeline.py`: dry run of `prepare` then `finish` in a temp data dir with a fake registry: RUN SUMMARY,
  report and email body contain the funnel line.
- `tests/test_doctor.py`: funnel mode prints counts and unconfigured sources for a fixture data root, no network.

Checks to run:

- `python -m pytest -q` (green, including `tests/test_no_personal_data.py`).
- `python -m pytest -q tests/test_source_health.py tests/test_triage.py tests/test_report.py tests/test_pipeline.py tests/test_doctor.py`
- `grep -rn "source_health\|sources_run" src` shows every consumer handles the new status.
- Evidence for AC10 / issue acceptance: the next real run's report shows the funnel; paste redacted numbers in the issue.

## Tasks

- [ ] Write the failing tests listed in Proof (collect, triage, report, pipeline, doctor)
- [ ] `collect.py`: `HEALTH_NOT_CONFIGURED`, per-source counts, `not-run` reason shown, stdout sources line
- [ ] Check all `source_health` / `sources_run` consumers handle `not-configured`
- [ ] `triage.py`/`pipeline.py`: reason classes and per-source tally in `payload["triage"]`, counts only
- [ ] `report.py`: `funnel_text`, markdown, HTML footer, empty-scan note, old payloads tolerated
- [ ] RUN SUMMARY funnel and by-reason lines
- [ ] `doctor.py`: read-only funnel and unconfigured-sources mode
- [ ] Append ADR-103 to `docs/DECISIONS.md` (check last number on `main`; append only)
- [ ] `python -m pytest -q` green; dry run on a temp data dir; no personal data
- [ ] PR description: what shipped, what waits (slice A numbers, C levers, D adapters), and a reminder that the owner moves adzuna/jsearch queries to daily in `career-data`
- [ ] Open follow-up issues for slice C (after one real funnel) and slice D (after terms review and Jobgether sample)
