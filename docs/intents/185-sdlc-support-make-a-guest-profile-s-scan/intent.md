# Intent #185 (defect): a guest scan did not email a people-operations role

## Need
A scan-only guest profile (ADR-107) should be able to receive roles such as a "Senior People Operations Manager"
(candidate key `3c8e3e11222579bd`, arbeitnow, first seen 2026-12-17). It was collected, then not emailed.
This intent is to find out why from evidence the code can give, and to fix only what is a real defect.

## Expected vs actual
- Expected: a job whose title the guest's filters accept is either scored, or kept for the next run if the cap defers it.
  If scored and surfaced, it is emailed.
- Actual: collected (query record), recorded in seen-state, never in the brief, nothing emailed (0 matches).

## Cause (from code, verified)
1. **Not deferred by the cap.** `pipeline.cmd_prepare` removes deferred keys from `candidates.json` (`pipeline.py:156-157`)
   and `report.py` marks seen only matches, pending and what is left in `candidates["candidates"]` (`report.py:288-293`).
   `tests/test_pipeline.py:140` already asserts "the deferred one is not marked seen later".
   A key in seen-state therefore was not deferred. The earlier claim that deferred jobs are marked seen is wrong. No seen-marking defect exists.
2. **Not scored**: the key is not in the 20-key brief (owner's run output).
3. **So it was auto-discarded in `triage.reject_reason`** (`triage.py:163-185`): the only branch that puts a collected, non-deferred job into seen without scoring.
   Owner has ruled out `reject_title` and `require_any` on the title alone. What remains: `languages`
   (posting written in, or demanding, a language the profile lacks) or `working_level` (snippet plus on-site place).
   Both need the description, which is not in any output. `require_any` is also only applied when the description is long enough, so it is not fully ruled out.
   **Not proven.**
4. Collection and the seen lookup are not the gap: `manager` matched it, and seen is an exact key lookup (`state.py:38-39`), so a similar entry never suppresses a job.

## Impact
Guest scans can silently auto-discard a relevant job with no trace of which rule fired. The record keeps only counts per reason class (ADR-104), never a per-key reason, so the owner cannot tell afterwards.

## Open question (needs career-data or the routine machine)
Which `by_reason` class fired for that key. `python -m jobscan.doctor --funnel` on the 17 Dec run, or `auto-decisions.json` in `/tmp/<guest>`, answers it in one step. Do not guess.

## Constraints
- ADR-104 (e): no change to a filter, threshold, prefilter, profile or source adapter without the owner's decision. The cap (ADR-107 e, 20) stays.
- ADR-020 and ADR-104 (c): the funnel line never changes whether an email is sent.
- No personal data in career-ai; `tests/test_no_personal_data.py` stays green. No apply path opens for a guest.

## Acceptance
- A test with a fixture: a people-operations manager title with a long, English, remote-or-unspecified description passes `triage` for a guest profile and reaches `matches` once decided `email`. (Likely passes already: it pins the behaviour.)
- A test pins that a collected, scored-or-auto-discarded key is marked seen and a deferred one is not (exists for deferred; add the other side only if missing).
- Only if the owner wants it: auto-discard keeps a per-run, per-key reason in the work folder output so a dropped key can be traced. This is a code change and the owner decides it.

## Out of scope
Raising the cap, changing `languages`/`require_any` logic, source adapters, any apply path. Data changes (query terms such as people, HR, talent; guest criteria) live in career-data, ship after code, and are the owner's call.
