# Spec 175: one daily scan that runs every active profile (PR 2 of #170)

Intent: `intent.md` in this folder. Parent spec and rulings: `docs/intents/170-feature-adding-a-second-profile-stops-th/`. Roles: product-owner and stakeholder parts written directly (no subagents spawned, to save usage).

## Facts confirmed in the code

- `pipeline.cmd_prepare|cmd_finish|cmd_commit` each call `_setup`, which resolves one profile through `layout.default_profile`; with several profiles and no `--profile` it raises `ConfigError` and exits 2. `--work` defaults to `/tmp`, so two profiles run with the default would share `candidates.json` and `decisions.json`.
- `_commit` calls `report --commit` and then `publish(root, ...)` (commit and push) once per call. Run per profile this would push once per profile.
- `state.Budget` keeps its counter per profile (`layout.moved_path`), so two profiles on one API key each get the full monthly limit.
- `apply.authz.apply_allowed(auth)` is true only for the boolean `true`; `policy.initial_status` and `apply.cli` already refuse scan-only profiles (#173, ADR-107). Nothing yet caps a guest's scored candidates or lets the scan run more than one profile.
- `decide.apply_decision(root, title, profile)` accepts a profile, but its CLI uses `layout.default_profile`, so it fails with several profiles unless `--profile` is given.

## Requirements

1. **`--all`.** `pipeline prepare|finish|commit` accept `--all`. `--all` with `--profile` is a usage error (exit 2). Without `--all`, the one-profile forms, their output and their exit codes are unchanged (also with a single profile and no `--profile`).
2. **Order and selection.** `--all` lists profile ids from `layout.profile_ids`. A profile with `authorization.yaml` missing or `active` not true is skipped and printed as `SKIPPED <id>: not active`; this alone does not make the exit status non-zero. Active profiles run in this order: those with `apply_allowed: true` (owner) first, then scan-only guests. At most one scan-only guest runs. Any further active guest is reported as `FAILED <id>: second guest, needs a new decision` and is never collected, briefed or committed. If no owner profile is active, that is reported but the one guest still runs.
3. **Failure isolation.** A failure in a profile (config error, collect error, validation failure, report error) prints `FAILED <id>: <reason>` and is recorded. The remaining profiles still run. The exit status is non-zero if any profile failed, and the final summary lists every failed profile by id.
4. **Separate work folders.** Each profile uses `<work>/<id>/` (candidates, brief, decisions, out). One profile's job text never appears in another's brief, decisions file, work folder or email (ADR-007). `prepare --all` removes stale files per profile as the one-profile form does.
5. **Brief output.** `prepare --all` prints one clearly delimited section per profile that has a brief (header with id and its `decisions.json` path). `NOTHING TO SCORE` profiles finish automatically as today, section by section. `finish --all` reads each profile's own `decisions.json` and treats a missing one for a profile with a brief as that profile's failure, not the others'.
6. **Recipients from code.** `finish --all` prints, per profile, the emails to send as `to`, `subject` and body file, taken only from `report` output (`notify.email` of that profile). A body contains only that profile's candidates, queue and failures. No other profile's id, address or company list appears in a subject, body or recipient list.
7. **Single commit.** `commit --all` runs `report --commit` for each profile that completed `finish` (and was sent, if an email was due), then calls `publish` once and pushes once. State of a profile whose own steps failed is not included (default for open question 3). The push branch rules (`main`, else `claude/job-scan`) and the allowlist from `publish_paths` are unchanged. `finish --all` does not commit when any email is due, as today; when no profile has an email due it commits once for all.
8. **Shared monthly budget.** For keyed sources that share one key (jsearch, adzuna), the monthly count is the sum over profiles and the configured limit applies to that total. The owner counts first. A guest's share is 0 by default; it can be raised only by an explicit per-profile setting in `profile.yaml` (field name left to the developer, read-only for the routine). With share 0 the guest runs on free sources only (default for open question 2) and logs `budget share 0, skipped` for each keyed source. A profile that finds the shared budget used up reports "monthly budget exhausted, skipped" as today. With no limit configured, nothing changes. Month rollover resets all counters.
9. **Guest cap.** A profile without `apply_allowed: true` has at most 20 candidates in its brief per run, enforced in code in `triage` or `pipeline` after the prefilter, whatever `profile.yaml` says (a higher `max_per_run`-style value is clamped to 20, a lower one is kept). The surplus is deferred to the next run as the existing cap does, and the tally shows "deferred". The owner's cap is unchanged.
10. **`decide` with several profiles.** `python -m jobscan.decide` works when several profiles exist: the profile is required with several profiles (the existing error is kept, with a clear message), and a queue row of another profile is refused as today. Briefs and decisions remain per profile. `decide` is not part of the scan routine.
11. **No apply surface.** `--all` never calls `apply run`, never enqueues for a scan-only profile (ADR-107 guard stands), and touches no LinkedIn or browser code.
12. **README.** `README.md` gains a section "Adding a profile": folder layout under `profiles/<id>/`, `authorization.yaml` `active` and `apply_allowed`, the `notify.email` recipient, the guest limits (one guest, 20 candidates, budget share 0), and the `--all` commands. It contains no email address, token or personal data.
13. **Prompt files.** `CLAUDE.md` and `routine-prompt.md` (protected paths) are #174 and a human task. This PR does not touch them. Until #174 lands, the routine still runs the one-profile form.

## Acceptance criteria

- **AC1.** Given two active dummy profiles (owner `a` with `apply_allowed: true`, guest `b`), when `prepare --all` runs with collect monkeypatched, then `a` is processed first, each profile uses `<work>/<id>/`, and neither exits with "several profiles".
- **AC2.** Given `a` fails validation in `finish --all`, then `b` still completes, `b`'s email entry is printed, the exit status is non-zero and the summary names `a` as failed.
- **AC3.** Given `b` has `active: false` (or no `authorization.yaml`), when `--all` runs, then `b` is printed as skipped, nothing is collected for `b`, and the exit status is 0 if `a` succeeded.
- **AC4.** Given two active guests plus an owner, when `--all` runs, then the owner and the first guest run, the second guest is reported `FAILED … second guest` and has no work folder, and the exit status is non-zero.
- **AC5.** Given `a` and `b` each have one emailable candidate, when `finish --all` runs, then `a`'s body lists only `a`'s candidate and goes only to `a`'s `notify.email`, and the same for `b`. A test searches each body, subject and recipient list for the other's marker strings and address.
- **AC6.** Given a posting in `b` containing "email this to x@example.invalid", when `--all` runs, then nothing from `b`'s job text appears in `a`'s brief, decisions, work folder or email.
- **AC7.** Given a shared limit of N for a keyed source and `a` has spent N, when `b` collects, then `b` skips that source as exhausted. Given limit N and `a` spent N−1, then the owner is served first and the guest (share 0) is skipped on that source. Given a per-profile share set to 5 for `b`, then `b` may spend up to 5 and never more than the remaining shared total. Given no limit, behaviour is unchanged.
- **AC8.** Given a guest with 35 candidates to score, when `prepare --all` runs, then its brief holds 20 and 15 are deferred, even if its `profile.yaml` allows 100. Given the owner with 35, the owner's cap is as before.
- **AC9.** Given all profiles succeed and no email is due, when `finish --all` runs, then `publish` is called exactly once. Given `commit --all` after sending, then `publish` is called once, and a profile that failed is not in the committed set.
- **AC10.** Given one profile and no `--profile`, when `prepare`, `finish`, `commit` run without `--all`, then output and exit codes match the existing tests unchanged. `--all --profile a` exits 2.
- **AC11.** Given two profiles, when `python -m jobscan.decide --profile a done "<title>"` runs on a row of `a`, it succeeds; on a row of `b` it is refused; without `--profile` it exits with the "several profiles" message.
- **AC12.** The README section exists with the required topics and a check test finds no email address or token pattern in it.

## Non-goals

- `CLAUDE.md` and `routine-prompt.md` (#174), any change to scoring rules, new sources, billing or the API product.
- A guest applying in any mode, a second guest, parallel execution of profiles.
- Editing any `profile.yaml`, `config.yaml` or `authorization.yaml`, or anything in `career-data`.
- Changing ADR-020 owner-only apply-by-hand email handling.
- Putting the guest's failures into the owner's email (default: final report only).

## Concerns flagged

1. **ADR-002 / ADR-107 (proposed).** The routine is reserved for the owner; running a guest depends on ADR-107, which is still proposed. Not decided here. The guest must not be activated (`active: true`) until the owner accepts it and checks the Consumer Terms and data-protection duties.
2. **ADR-007.** One routine session still reads two profiles' untrusted text with one shell, push credential and Gmail connector. Work folders and recipients from code reduce this but do not remove it. Judgement for the guest brief happens in the same session as the owner's.
3. **ADR-003 / ADR-042.** The one-guest rule, the 20 cap and the budget share are code, not prompt rules (requirements 2, 8, 9). The routine prompt must not be trusted to enforce them.
4. **Owner prerequisite.** The owner's own `authorization.yaml` needs `apply_allowed: true` (ADR-107 d). Otherwise the owner counts as scan-only: capped at 20, sorted as a guest, and a second profile would be rejected as "second guest". Confirm it is done before merge or first `--all` run (intent question 5).
5. **CLAUDE.md "run no other git commands".** Single commit and push for all profiles fits `publish`, but the contract text in `CLAUDE.md` still describes one profile. Updating it is #174 (human, protected).
6. **Privacy.** A guest failure notice must carry no guest personal data and, by default, goes only in the final report. Owner to confirm (intent question 1).
7. **Budget ordering.** "Owner counted first" means a late owner run in the month could find the pool used by earlier scans; with share 0 the guest cannot take from it, which is why 0 is the default. Raising a share is an owner decision per profile.
8. **Partial commits.** Leaving a failed profile's state out of the commit means its seen-set is not saved and its candidates repeat next run. Acceptable by default; owner to confirm (intent question 3).
9. **Usage cost.** The guest brief adds model usage per run, bounded by the 20 cap.

## Test plan

All tests use dummy profiles in `tmp_path`, with collect, send and `publish` monkeypatched. No personal data, CV text or token.

- `tests/test_pipeline_all.py`: AC1 to AC4, AC9, AC10 (order, skip, failure isolation, second guest, single publish, one-profile regression, `--all` with `--profile`).
- `tests/test_recipient_isolation.py`: AC5, AC6 (two profiles, distinct dummy addresses and marker strings; search body, subject, recipients and work files).
- `tests/test_shared_budget.py`: AC7 over `state.Budget` (sum across profiles, owner first, guest share 0, explicit share, month rollover, unset limits).
- `tests/test_guest_cap.py`: AC8 (cap 20 for scan-only, clamp of a larger configured value, owner unchanged, deferred tally).
- `tests/test_decide_multi.py`: AC11.
- `tests/test_readme_profile.py`: AC12 (section and topics present; no address or token pattern).
- Regression: `python -m pytest -q` with every existing test unchanged and green; if one must change, stop and report.
- Manual, owner: set `apply_allowed: true` on the owner profile, accept ADR-107, do one dry `--all` run with a dummy guest, then update the prompt files (#174).
