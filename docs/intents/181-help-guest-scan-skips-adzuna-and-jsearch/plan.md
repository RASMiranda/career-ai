# Plan 181: A guest source with no budget share is reported as `not configured`, not as source errors

Spec: `spec.md`. Owner answers applied: an explicit `0` counts as not configured; requirement 10 (the preflight hint)
is **dropped** per the owner's reply on the issue; the `notes` key is accepted on the condition that notes show in
their own section and are never counted as errors, and that the `not-configured` health line shows in the run
summary and the email health line.

## Size (scrum master)

One reviewable PR: about 5 source files with small edits, plus tests and docs. No split. Not in this PR: the
`add-profile` skill edit (protected path, owner's PR #183) and the guest's `profile.yaml` values (career-data).

## Files that change (and why)

- `src/jobscan/state.py`: add `Budget.never_granted(source) -> str | None`. It returns `"no share set"` (key absent)
  or `"share set to 0"` (explicit 0) when the source is guest-limited, the share is `<= 0` and the shared pool still
  has room; otherwise `None`. `remaining` and `stop_reason` stay **untouched** (access unchanged, ADR-107).
  `stop_reason` still returns `"budget share 0"` because `tests/test_multi_profile_run.py:186` asserts it and no
  existing test may change.
- `src/jobscan/collect.py`: in the `budget.remaining(source) <= 0` branch, if `budget.never_granted(source)` is set,
  add no `errors` line. Record one entry per (profile, source) in a new `notes` list (`adzuna: not configured (no
  share set)`, with the profile id when there are several profiles). Keep `outcomes[source].append(HEALTH_NOT_RUN)`
  and `log.finish(entry, HEALTH_NOT_RUN)` so the ADR-106 log has one row per query. At the health step, a source whose
  every outcome was such a skip gets `HEALTH_NOT_CONFIGURED`; a source with any query that ran keeps its own health.
  Add `"notes"` to the payload and print notes in the console summary under their own heading, not as `!` lines.
- `src/jobscan/pipeline.py` (~l.220-227): "source errors" stays `len(errors)` (now 0 here); print the notes once, on
  a separate line.
- `src/jobscan/report.py`: render `payload.get("notes", [])` once in its own section (markdown and html), never in
  the error section. `health_text` already prints the status, so `not-configured` reaches the run summary and the
  email. `render_markdown` gets an optional `notes` argument (default empty) so existing callers and tests work.
- `README.md` ("Adding a profile") and an ADR-107 note in `docs/DECISIONS.md` (append, no rewrite): a never-granted
  share is reported as `not configured`, with the two reason texts. If `DECISIONS.md` is not writable in the build
  stage, say so in the PR for a human.

## Order of work

1. Write the failing tests (below) and see them fail. 2. `Budget.never_granted`. 3. `collect` notes, health and
payload. 4. `pipeline` and `report` display. 5. Docs. 6. Full suite.

## Risks

- **Access widening (ADR-107).** `remaining` is not touched; tests assert its values are unchanged.
- **Quieter misconfiguration.** Mitigated by the note, the `not-configured` health in summary and email, and the
  owner's `add-profile` question. No preflight hint (deferred; open a follow-up only if forgetting continues).
- **Payload shape.** `notes` is additive; readers use `.get("notes", [])`; an older file still loads.
- **Health token.** The spec writes `not configured`; the existing token is `not-configured` and `health_text`
  prints it as is. Keep the token so existing tests hold.
- **Mixed profiles.** If the owner ran a source in the same run, that source keeps its health; the guest's note still
  appears, naming the profile.

## Proof

New tests, written first (offline, fake sources, no network):

- `Budget` (`tests/test_multi_profile_run.py`): absent key gives `never_granted == "no share set"`; explicit 0 gives
  `"share set to 0"`; share used up gives `None` and `stop_reason == "guest budget share used"`; pool exhausted gives
  `None` and `"monthly budget exhausted"`; `remaining` is identical in all four; owner (`share=None`) gives `None`.
- `collect` (in the style of `tests/test_clock.py` / `tests/test_sources.py`): guest with 10 adzuna and 10 jsearch
  queries and no share: no fetch called, no adzuna/jsearch line in `errors`, one note per source, health
  `not-configured`, not in `sources_run`. `{adzuna: 0}`: note says `share set to 0`. `{jsearch: 2}` with 3 queries:
  2 fetches, the third is an error `guest budget share used`, health `ok`. Pool exhausted by others: error,
  `not-run`. Owner with the pool spent: output equals today's (`test_clock.py:148` stays green).
- Query log: each skipped query has outcome `not-run`.
- `tests/test_pipeline.py`: "source errors: 0" for the no-share payload; a payload without `notes` does not raise.
- `tests/test_report.py`: the health line shows `not-configured`; notes appear once, outside the error section; an
  old payload without `notes` renders as before.

Checks: `python -m pytest -q` is green with no existing test edited; the diff does not touch `applicant`, `answers`,
`authorization.yaml` or any `profile.yaml`.

## Tasks

- [ ] Write the failing tests listed under Proof
- [ ] `Budget.never_granted` in `state.py`; `remaining` and `stop_reason` unchanged
- [ ] `collect.py`: no error line for never-granted, one note per source, `not-configured` health, `notes` in payload and console
- [ ] `pipeline.py`: notes printed once; error count unchanged in meaning
- [ ] `report.py`: notes section (markdown and html), optional argument, old payload safe
- [ ] README and ADR-107 note
- [ ] `python -m pytest -q` passes; no existing test changed
- [ ] PR body: say requirement 10 was dropped on the owner's decision; link career-ai #183 (skill) and career-data #183
