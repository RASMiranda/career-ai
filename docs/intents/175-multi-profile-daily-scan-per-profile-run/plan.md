# Plan 175: `--all` runner, shared budget, guest cap

Spec: `spec.md` (same folder). Tech-lead and scrum-master parts written directly, no subagents spawned (same choice as the spec). No code here.

## Sizing (scrum master)

Too much for one comfortable review: the spec touches the runner, budget, triage, decide and README. Split into **two PRs on this issue**, each green on its own:

- **PR A, building blocks** (req 8, 9, 10, 12): shared budget, guest cap, `decide` with several profiles, README. Each is independent of the runner and changes nothing for the one-profile path.
- **PR B, the runner** (req 1 to 7, 11): `--all` for `prepare|finish|commit`, isolation, single publish. Depends on A for the cap and budget.

If the owner prefers one PR, the order of work below still holds.

## Files that change (and why)

PR A
- `src/jobscan/state.py` `Budget`: add a shared view. Sum spend across `layout.profile_ids` for a source; the limit applies to the total. Per-profile share (default 0 for a scan-only profile, none for the owner) caps what that profile may spend. No limit configured: unchanged (`10**6`). Month rollover stays per file.
- `src/jobscan/collect.py` (~line 126, 185): build Budget with the profile's authorization/share; skip a keyed source with the logged line `budget share 0, skipped` when the share is 0, else the existing "monthly budget exhausted, skipped".
- `src/jobscan/triage.py` `rules_for` / `triage`: clamp `max_to_score` to 20 for a profile that is not `apply_allowed: true`, in code, whatever `profile.yaml` says. Needs the authorization flag passed in (read through `apply.authz.apply_allowed(load_authorization(...))`), not read from `profile.yaml`. Surplus goes to `deferred` as today.
- `src/jobscan/decide.py`: require `--profile` with several profiles (clear message); keep the refusal of another profile's queue row.
- `README.md`: section "Adding a profile" (no address, token or personal data).
- `tests/` new files listed in Proof.

PR B
- `src/jobscan/pipeline.py`: `--all` flag on `prepare|finish|commit`, mutually exclusive with `--profile` (exit 2). New `_run_all(args, step)`: list profiles, skip inactive (`SKIPPED <id>: not active`), order owners first, allow one guest, report extras as `FAILED <id>: second guest, needs a new decision` before any collect. Per profile use `<work>/<id>/`, call the existing `_setup`/`_finish` logic with an explicit profile, catch failures, print `FAILED <id>: <reason>`, continue, return non-zero if any failed, final summary lists failed ids. Split `_commit` into "report --commit for one profile" and "publish once" so `commit --all` and `finish --all` publish a single time over the profiles that completed. A profile with a brief but no `decisions.json` fails alone. Delimited brief sections with id and decisions path. Per-profile email list from `report` output only.
- `src/jobscan/layout.py` (only if a helper such as owner/guest classification is cleaner there).
- Tests listed below.

Not touched: `CLAUDE.md`, `routine-prompt.md` (#174, human), any `profile.yaml`/`config.yaml`/`authorization.yaml`, `apply run`, LinkedIn or browser code. `publish_paths` and branch rules unchanged.

## Order of work

1. Tests first for PR A (failing), then `Budget`, `collect`, `triage`, `decide`, README.
2. Run `python -m pytest -q`; open PR A.
3. Tests first for PR B (failing), refactor `pipeline.py` so the one-profile path is byte-identical (AC10 regression written before the refactor and green), then add `--all`.
4. Run `python -m pytest -q`; open PR B.

## Risks

- **Regression of the one-profile path.** Mitigation: AC10 tests against current behaviour before refactoring; existing `tests/test_pipeline.py` must stay unchanged and green.
- **Cross-profile leakage (ADR-007).** Separate work folders, recipients only from `report` output; leakage tests search bodies, subjects, recipients and work files for the other's markers.
- **Guard in code, not prompt.** Guest cap, one-guest rule and budget share are enforced in code; the prompt is not trusted. Missing authorization means not owner.
- **Partial commit.** A failed profile's state is left out, so its candidates repeat next run (spec concern 8). Needs the owner's confirmation.
- **Budget ordering.** Owner "first" is by run order, not reservation; guest share 0 default is what protects the owner.
- **ADR-107 is still proposed; ADR-002 reserves the routine for the owner.** Flag, do not resolve. The guest must stay `active: false` until the owner decides. The owner profile needs `apply_allowed: true` before the first `--all` run, or it is treated as a guest.
- **Protected prompt files** stay on the one-profile form until #174, so `--all` is not used by the routine yet.

## Proof

New tests (all use dummy profiles in `tmp_path`; collect, send and `publish` monkeypatched; no personal data):
- `tests/test_pipeline_all.py`: AC1 to AC4, AC9, AC10 (order, work folders, skip, failure isolation, second guest, one `publish`, `--all --profile a` exits 2, one-profile unchanged).
- `tests/test_recipient_isolation.py`: AC5, AC6.
- `tests/test_shared_budget.py`: AC7 (sum across profiles, owner first, share 0, explicit share bounded by the remaining total, no limit, month rollover).
- `tests/test_guest_cap.py`: AC8 (20 for scan-only, clamp of 100, lower value kept, owner unchanged, deferred tally).
- `tests/test_decide_multi.py`: AC11.
- `tests/test_readme_profile.py`: AC12.

Checks: `python -m pytest -q` (all existing tests unchanged and green; if one must change, stop and report); `git diff --stat` shows no protected path; grep of the diff shows no address, token or personal data.

## Tasks

PR A
- [ ] Write `tests/test_shared_budget.py`, `tests/test_guest_cap.py`, `tests/test_decide_multi.py`, `tests/test_readme_profile.py` (failing)
- [ ] `state.Budget`: shared total across profiles, per-profile share, default 0 for scan-only
- [ ] `collect.py`: use the shared budget; log `budget share 0, skipped`
- [ ] `triage.py`: clamp to 20 for non-owner profiles, in code
- [ ] `decide.py`: profile required with several profiles, clear message
- [ ] README "Adding a profile"
- [ ] `python -m pytest -q` green; open PR A

PR B
- [ ] Write `tests/test_pipeline_all.py`, `tests/test_recipient_isolation.py` (failing); AC10 regression tests green first
- [ ] Refactor `pipeline.py`: explicit profile and work folder, `_commit` split from `publish`
- [ ] `--all` for `prepare`, `finish`, `commit`; `--all` with `--profile` exits 2
- [ ] Skip inactive, owners first, one guest, `FAILED … second guest` before any collect
- [ ] Failure isolation, non-zero exit, summary of failed ids
- [ ] Per-profile brief sections and email list from `report` output only
- [ ] Single `publish` for all completed profiles
- [ ] `python -m pytest -q` green; open PR B
- [ ] Note for the owner: set `apply_allowed: true` on the owner profile, decide ADR-107, then #174
