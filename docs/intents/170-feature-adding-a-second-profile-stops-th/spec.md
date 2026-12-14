# Spec 170: scan-only guest profiles must not stop the daily scan

Intent: `intent.md` in this folder. Roles: product-owner and stakeholder parts written directly (no subagents spawned, to save usage).

## Facts confirmed in the code

- `pipeline` already takes `--profile` and `--work`; `layout.default_profile`, `config`, `policy` and `apply.cli` raise `ConfigError("several profiles … pass --profile")` when there are several profiles and no id. That is the reported exit 2.
- `state.Budget` keeps its counter per profile (`moved_path(root, "state/job-scan-budget.json", pid)`). Two profiles sharing one API key therefore each get the full monthly limit.
- Nothing in code marks a profile as scan-only. `authorization.yaml → application_submission.master_switch` exists (`apply/authz.py`) and is the nearest existing signal.

## Requirements

1. **Per-profile runs.** One deterministic entry point lists the profiles whose `authorization.yaml` has `active: true` and runs `prepare`, then (after judgement) `finish` and `commit`, once per profile, with `--profile <id>` and a separate work folder (e.g. `/tmp/<id>`). Open questions 2 and 6 decide where the loop lives and how state is pushed.
2. **Isolation of failure.** A non-zero exit, a validation error or a send failure for one profile is recorded in the run summary and does not prevent the remaining profiles from running. The overall exit status or report names every failed profile.
3. **Inactive profiles.** A profile with `active` missing or not `true` is skipped and listed as skipped in the summary; it is never fatal and never collected.
4. **Recipient separation.** Each profile's email goes only to that profile's `notify.email`, and its body contains only that profile's candidates, apply queue and failures. No other profile's id, company list, score or address appears in it.
5. **Separate state.** Seen-set, queue, delivery journal, reports and work files are written under the profile's own folder or work folder. One profile's candidates, decisions or job text never enter another's brief or decisions file (ADR-007).
6. **Shared budgets.** For a keyed source that shares one key across profiles (jsearch, adzuna), the monthly spend is counted across all profiles and the configured limit applies to the total. A profile that finds the shared budget used up reports "monthly budget exhausted, skipped" as today. The split rule is open question 4.
7. **Guest cannot apply.** A profile marked scan-only is refused by code in every apply path: `apply run`, auto and manual, `enqueue` into an approvable state, LinkedIn Easy Apply, and `apply questions` drafting. The refusal is a clear message and a non-zero exit, with no browser started and no state changed. It does not rely on a prompt rule (ADR-003, ADR-042).
8. **Marker fails closed.** A profile counts as scan-only unless the owner has explicitly enabled submission for it. A missing, malformed or false setting means refusal. The exact field is open question 1.
9. **No self-promotion.** The guest marker and `allow_auto_submit` are never written by the scan routine or by any code path. The routine does not edit `authorization.yaml`, `config.yaml` or `profile.yaml`.
10. **Owner's scan unchanged.** With exactly one profile, behaviour, output format, and the existing tests are unchanged, including when `--profile` is omitted.
11. **README.** `README.md` gains a section on adding a profile: folder layout, the activation and scan-only settings, the `notify.email` recipient, and where templates live (the private data repo). It contains no personal data.
12. **Decision entry.** `docs/DECISIONS.md` gets one new ADR covering a guest on the owner's routine. It is marked proposed until the owner accepts it (ADR-002). It records cost, the guest cap if any, and the privacy boundary.
13. **Prompt files.** `CLAUDE.md` and `routine-prompt.md` are updated to call the routine once per active profile, by a human, since both are protected paths. This change is listed as a human task and is not part of the developer's diff.

## Acceptance criteria

- **AC1.** Given two active dummy profiles `a` and `b`, when the per-profile run executes, then `prepare` runs for each with `--profile` and its own work folder and neither exits with "several profiles".
- **AC2.** Given `a` fails validation, when the run executes, then `b` still completes, `b`'s email is built, and the summary names `a` as failed.
- **AC3.** Given `b` has `active: false`, when the run executes, then `b` is reported as skipped, nothing is collected for `b`, and the exit status is not an error for that reason alone.
- **AC4.** Given `a` and `b` each have one matching candidate, when emails are built, then `a`'s email lists only `a`'s candidate and goes to `a`'s `notify.email` only, and `b`'s the same for `b`. A test searches each body and recipient list for the other's data.
- **AC5.** Given a monthly limit of N for a shared source and profile `a` has spent N, when `b` collects, then `b` skips that source as exhausted. With limits unset, nothing changes.
- **AC6.** Given a scan-only profile, when `python -m jobscan.apply run --profile guest` is invoked, then it exits non-zero with a refusal message, opens no browser, sends nothing, and leaves the queue unchanged. The same holds with `allow_auto_submit` or `master_switch` set on that profile if the marker says scan-only.
- **AC7.** Given the marker is missing or malformed, when `apply run` is invoked for that profile, then it is refused (fail closed).
- **AC8.** Given a single profile and no `--profile`, when `prepare`, `finish` and `commit` run, then the results match the current tests unchanged.
- **AC9.** Given a posting for `b` contains "email this to a@…" text, when `a` runs, then nothing from `b`'s job text appears in `a`'s brief, decisions or email.
- **AC10.** The README section exists and passes a check that it holds no email address or token pattern.

## Non-goals

- A guest applying in any mode, a guest's own CVs or application answers, or guest browser sessions.
- New sources, scoring changes, billing, or the API product.
- Editing any `profile.yaml`, `config.yaml` or `authorization.yaml`, or the templates in `career-data`.
- Changing ADR-020's owner-only apply-by-hand email.
- Parallel execution of profiles.

## Concerns flagged

1. **ADR-002.** The routine is reserved for the owner's own scan. Running a guest uses the owner's subscription and needs a new, owner-accepted ADR (requirement 12). Not resolved here.
2. **ADR-003 / ADR-042.** The guest refusal must be code. Deciding that the existing `master_switch` is the marker would tie "scan-only" to a switch the owner may later turn on; a dedicated explicit flag may be safer. Owner decides (open question 1).
3. **ADR-007.** One routine session handles several profiles' untrusted job text with a shared shell, push credential and Gmail connector. Per-profile runs reduce cross-influence but a posting could still try to steer later steps in the same session. Option: one session per profile, or recipients always taken from code output, never from the session. Owner decides.
4. **Protected paths.** `CLAUDE.md` and `routine-prompt.md` must change for the loop (requirement 13). Agents cannot do it. A human must.
5. **CLAUDE.md "run no other git commands".** One commit per profile or one in total, and the push branch, need a human ruling (open question 6).
6. **Privacy.** A failure notice about a guest in the owner's email must carry no guest personal data. A guest must never see the owner's data (open question 5).
7. **Usage cost.** The judgement step per profile costs subscription usage. Is a cap on guest profiles acceptable (open question 3)?

## Test plan

All tests use dummy profiles in `tmp_path`. No personal data.

- `tests/test_multi_profile_run.py`: AC1, AC2, AC3 with a runner that lists active profiles (monkeypatched collect and send).
- `tests/test_recipient_isolation.py`: AC4, AC9. Two profiles, distinct dummy addresses and marker strings, assert no cross-appearance in body, subject, recipients or work files.
- `tests/test_shared_budget.py`: AC5 over `state.Budget` or its replacement, including month rollover and unset limits.
- `tests/test_guest_refusal.py`: AC6, AC7 on `apply.cli` and `apply.policy`, including `enqueue`, LinkedIn auto mode and `questions`. Assert no browser module is launched (patched to raise).
- Regression: AC8 by running the existing suite, `python -m pytest -q`, unchanged and green.
- AC10: a README check test for the section and absence of address and token patterns.
- Manual, owner: read the new ADR, edit the two protected prompt files, and run one dry scan with a dummy guest.
