# Plan 170: scan-only guest profiles and a per-profile daily scan

Spec: `spec.md`. Owner rulings (issue comment) are binding: (1) new positive flag `application_submission.apply_allowed: true`, missing/false/malformed means scan-only, `master_switch` stays separate; (2) the loop lives in code; (3) one monthly total per keyed source across profiles, owner first, guest share default 0, raised by an explicit per-profile setting; (4) one guest, one run per scan, at most 20 candidates scored, enforced in code.

Roles: tech-lead and scrum-master parts written directly, no subagents spawned (same as earlier stages, to save usage).

## Sizing (scrum-master)

More than one reviewable PR. Split in two, in this order:

- **PR 1, guest safety.** `apply_allowed` flag, refusal in every apply path, tests, proposed ADR. Small and independent. It must merge only after the owner has put `apply_allowed: true` in their own `authorization.yaml` (human task), or the owner's own apply run is refused.
- **PR 2, multi-profile run.** Per-profile runner in `pipeline`, failure isolation, skipped profiles, shared budget, guest caps, recipient-isolation tests, README. Depends on PR 1 (the guest cap keys off the same scan-only test).

## Files that change

PR 1
- `src/jobscan/apply/authz.py`: add `apply_allowed(auth) -> bool` (`submission(auth).get("apply_allowed") is True`, nothing else). Also `scan_only(auth) -> bool` as its negation. Fails closed.
- `src/jobscan/apply/cli.py`: refuse before any work in `cmd_run` (before the mode check, so `off`/`manual`/dry-run are refused too), `cmd_questions`, `_mark` (approve/skip/done), `track`/`followed-up`. In `cmd_enqueue`, a row of a scan-only profile is not queued (no approvable state); print a one-line note. `main()` loads authorization for these commands, not only `run`. Non-zero exit, no browser import reached, no state written.
- `src/jobscan/apply/policy.py`: `initial_status` returns `skipped` for a scan-only auth as a second guard (defence in depth); `auto_switch_on` unchanged.
- `src/jobscan/apply/linkedin.py` / `adapters.py`: only if a path reaches a browser without passing `cmd_run`; check with grep and add the same guard at the entry point.
- `tests/profile_helpers.py`: the dummy owner profile gets `apply_allowed: true` so existing apply tests keep their meaning. Fixture data only; no assertion is changed or removed.
- `docs/DECISIONS.md`: new ADR, status proposed, until the owner accepts: exception to ADR-002 for one scan-only guest; cost on the owner's subscription; cap (one guest, 20 scored per run, keyed-source share 0 unless set); privacy boundary (ADR-007); fail-closed flag. Records that ADR-003/042 stand.

PR 2
- `src/jobscan/pipeline.py`: `prepare|finish|commit --all` (or `prepare-all` etc., developer picks one and keeps the one-profile forms untouched). Lists profiles from `layout.profile_ids`, reads each `authorization.yaml`, runs the existing `_setup/_finish/_commit` per profile with `--profile` and work folder `<work>/<id>`. Each profile in its own try/except: result recorded as ok, failed(reason) or skipped(inactive); exit status non-zero if any failed, with every failed id named. Order: apply-allowed profiles first (the owner), scan-only after. More than one active scan-only profile: the second and later are failed with "a second guest needs a new decision", never run. Output prints one `SEND` list with the profile id, `to`, subject and body file per entry, taken from code output only. `commit --all`: per-profile `report --commit`, then one `publish()` (it already stages every profile's allowlist), so there is one commit and one push. A failed profile's state is not staged if its own commit step failed; the commit message names no guest data.
- `src/jobscan/state.py`: `Budget` also reads every other profile's `state/job-scan-budget.json` for the current month and counts their spend against the limit (`remaining = limit - spent_by_all`). Own file is still the only one written, so the publish allowlist is unchanged and no root file is needed. Add the guest share: a per-profile cap for keyed sources, default 0 when scan-only, read from a profile setting (name chosen by developer, documented in the README, e.g. `budget_share`). Unset limits behave as today.
- `src/jobscan/collect.py`: pass the scan-only flag/share into `Budget`; a guest with share 0 reports the keyed source as "monthly budget exhausted, skipped" (existing wording).
- `src/jobscan/triage.py`: `triage()` takes the set of scan-only profile ids and clamps `max_to_score` to `min(configured, 20)` for them, regardless of `profile.yaml`.
- `README.md`: section "Adding a profile": folder layout, `active`, `apply_allowed` (omit for a guest), `notify.email`, guest caps, templates live in the private data repo. No address or token.
- `docs/DECISIONS.md`: ADR from PR 1 gets the implementation notes if needed.
- New tests (below).

Not in the diff (human tasks, protected paths): edit `CLAUDE.md` and `routine-prompt.md` to call prepare-all, score each profile's brief on its own, finish-all, send the listed emails, commit-all; add `apply_allowed: true` to the owner's `authorization.yaml` before PR 1 merges; accept the ADR; check the Consumer Terms and data-protection duties before the guest is activated.

## Order of work

1. Tests first for PR 1 (failing), then `authz` + `cli` + `policy`, then fixtures, then ADR.
2. Owner adds the flag to their own profile; PR 1 squash-merges once `python -m pytest -q` passes.
3. Tests first for PR 2, then `state.Budget` shared count, `triage` clamp, `pipeline` runner, README.
4. Human: prompt files, ADR acceptance, dry scan with a dummy guest.

## Risks

- **Owner locked out** if PR 1 merges before the flag is in the owner's `authorization.yaml`. Mitigation: ordering above, a clear refusal message naming the missing key, and the PR description says so.
- **Fixtures**: many existing tests build auth dicts; some may need `apply_allowed`. Only fixtures change. If an assertion would have to change, stop and report (no weakening).
- **ADR-007**: one session still reads two profiles' untrusted text. Code-side mitigations only: separate work folders, recipients from code output, briefs per profile. The prompt (human) should say never to merge briefs. Residual risk is recorded in the ADR.
- **Budget race/ordering**: sequential run, owner first, so the sum is stable. A partial earlier-month file is ignored.
- **One commit for all profiles** means one profile's bad state could block the push: `publish` already refuses stray paths; a failed profile's files are simply not changed.
- **Single-profile behaviour** must stay identical (AC8): the old commands and output are untouched.
- CLAUDE.md says "run no other git commands": one commit per scan satisfies it; a human confirms.

## Proof

New tests (written first, dummy profiles in `tmp_path`, no personal data):
- `tests/test_guest_refusal.py` (PR 1): AC6, AC7. `apply run` (auto, assisted, manual, dry-run), `questions`, `approve`, `enqueue` and LinkedIn auto refused for scan-only, missing, `false`, string `"true"` and malformed flag; also with `master_switch` and `allow_auto_submit` on. Browser/adapter entry patched to raise; queue file unchanged; non-zero exit. The owner profile with the flag still runs.
- `tests/test_multi_profile_run.py` (PR 2): AC1 (two active, each prepared with its own `--profile`/work folder, no "several profiles"), AC2 (a fails validation, b completes, summary names a, exit non-zero), AC3 (inactive skipped, nothing collected, no error), second active guest refused, owner runs first.
- `tests/test_recipient_isolation.py`: AC4, AC9. Marker strings and addresses per profile; none cross into the other's body, subject, recipients, brief, decisions or work files.
- `tests/test_shared_budget.py`: AC5, month rollover, unset limits, guest share 0 and raised.
- `tests/test_guest_cap.py` (or in the triage tests): guest `max_to_score` clamped to 20 even when `profile.yaml` says 100.
- README check test: section present, no address or token pattern (AC10).
- Regression: `python -m pytest -q` green with existing assertions unchanged (AC8).

Checks to run: `python -m pytest -q`; `python -m jobscan.apply run --profile guest --data <dummy>` exits non-zero.

## Tasks

PR 1
- [ ] Write `tests/test_guest_refusal.py` (failing)
- [ ] Add `apply_allowed` / `scan_only` to `apply/authz.py`
- [ ] Guard `run`, `questions`, approve/skip/done, track, followed-up, enqueue in `apply/cli.py`
- [ ] Second guard in `policy.initial_status`; check LinkedIn/adapter entry points
- [ ] Add `apply_allowed: true` to the dummy owner profile in `tests/profile_helpers.py`
- [ ] Draft ADR (proposed) in `docs/DECISIONS.md`
- [ ] `python -m pytest -q` green; PR notes the owner must add the flag first

PR 2
- [ ] Write the four test files above (failing)
- [ ] Shared count and guest share in `state.Budget`; plumb through `collect.py`
- [ ] Clamp guest `max_to_score` in `triage.py`
- [ ] Per-profile runner and `--all` commands in `pipeline.py` with isolation, skip, one-guest rule, single publish
- [ ] README "Adding a profile" and its check test
- [ ] `python -m pytest -q` green

Human
- [ ] Owner adds `apply_allowed: true` to their `authorization.yaml` (before PR 1)
- [ ] Owner accepts the ADR; Consumer Terms and data-protection check
- [ ] Edit `CLAUDE.md` and `routine-prompt.md` for the per-profile calls
- [ ] Dry scan with a dummy guest
