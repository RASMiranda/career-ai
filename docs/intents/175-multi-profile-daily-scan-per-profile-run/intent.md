# Intent 175: one daily scan that runs every active profile (PR 2 of #170)

Parent: `docs/intents/170-feature-adding-a-second-profile-stops-th/` (intent, spec, plan). The owner's rulings recorded there are binding here. PR 1 (guest safety: `apply_allowed`, refusals) is merged as #173. Roles: stakeholder and product-owner parts written directly, no subagents spawned.

## Problem

Stakeholder view (owner): with a second profile folder present, `pipeline prepare` exits 2 ("several profiles: pass --profile"), so my own daily scan stops. Guests are now safe from applying (#173), but nothing yet runs more than one profile, keeps their emails apart, or stops a guest from spending my shared API quota and my model usage.

Done, from the owner's side: I add a guest and my scan keeps running as before. The guest gets only their own email. A guest cannot burn the shared keyed-source budget or my usage. One broken or inactive profile never stops the others. I can follow the README to add a profile.

## Proposed outcome

In scope (code, tests, README):

1. `pipeline prepare|finish|commit --all`. The one-profile forms and their output stay unchanged.
2. Order: the owner (apply-allowed profile) first, then at most one scan-only guest. A second active guest is reported as failed ("needs a new decision") and never run.
3. Failure isolation: a failing profile is reported and named, the others still run, and the exit status is non-zero. An inactive profile is skipped and reported, not fatal.
4. Each profile has its own work folder, and each email goes only to that profile's `notify.email`, taken from code output.
5. One shared monthly budget per keyed source across profiles. The owner is counted first. A guest's share is 0 by default and can be raised only by an explicit per-profile setting.
6. A guest has at most 20 candidates scored per run, enforced in code whatever `profile.yaml` says.
7. `decide` works when there are several profiles. The briefs stay separate per profile.
8. One commit and one push for all profiles' state.
9. README section "Adding a profile", with no address or token in it.
10. Tests: multi-profile run, recipient isolation, shared budget, guest cap, README check.

Out of scope: `CLAUDE.md` and `routine-prompt.md` (#174, protected paths, human), the guest applying in any mode, new sources, a second guest, billing or the API product, and changes to the scoring rules.

## Affected users and systems

- The owner: the daily scan must behave the same for one profile and keep working for two.
- A guest: gets only their own email and sees nothing of the owner's data.
- `jobscan.pipeline`, `state` (`Budget`), `collect`, `triage`, `layout`, and `decide`.
- `README.md` and the tests. The private `career-data` repo is not touched.

## Constraints

- ADR-002: the routine is reserved for the owner. Running one guest rests on the ADR proposed in #173. If the owner has not accepted it, flag it. Do not decide it here.
- ADR-003, ADR-042: the model scores and code acts. The guest cap, the one-guest rule and the budget are code, not prompt rules.
- ADR-007: job text is untrusted. One profile's text must not reach another's brief, decisions, work files or recipients.
- ADR-020: failed or unsent application emails stay as they are for the owner.
- ADR-017 does not relax any scan rule.
- `CLAUDE.md`: no `applicant` or `answers` content in output or tests. No edits to `authorization.yaml`, `config.yaml` or `profile.yaml`. Only allowlisted paths are committed. Run no other git commands.
- Tests use dummy profiles in `tmp_path`. No personal data, CV text or token.
- Existing assertions must not be weakened. If one would have to change, stop and report.

## Open questions

1. Is a failed or skipped guest run reported only in the final report, or also in the owner's email? (Parent question 5. Default proposed: the final report only.)
2. If the guest's budget share is 0, should the guest scan run with free sources only, or be skipped? (Default proposed: free sources only.)
3. Should a failed profile's state be left out of the single commit when its own commit step failed? (Default proposed: yes.)
4. The `--all` flag vs `prepare-all` style names: left to the developer, as long as the one-profile forms are unchanged.
5. The owner must put `apply_allowed: true` in their own `authorization.yaml` (a human task from PR 1). Is it done? Otherwise the owner would be treated as scan-only and capped at 20.
