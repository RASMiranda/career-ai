# Intent 170: a second, scan-only profile must not stop the daily scan

## Problem

Stakeholder view (owner): I want to add one other person to my job scan. They get a search and an email, and nothing is ever applied for them. Today, the moment a second profile folder exists, `python -m jobscan.pipeline prepare --data <data>` exits 2 with `several profiles (a, b): pass --profile <id> to choose one`. `CLAUDE.md` and `routine-prompt.md` call it without `--profile`, so adding a guest stops my own daily scan too. Nothing in the setup tells me how a guest is kept away from applying, or how their recipients and API quota are kept separate from mine.

Done, from the owner's side: I add a guest, my scan keeps running, the guest gets only their own matches by email, and they can never trigger an application.

## Proposed outcome

Product owner shaping. In scope:

1. The routine runs `prepare`, `finish` and `commit` once per active profile, each with `--profile` and its own work folder. A failure in one profile is reported and does not stop the others.
2. An inactive profile (`active` not `true`) is skipped and reported, not fatal.
3. Each recipient gets only their own matches, covered by a test.
4. Budgets for keyed sources are enforced across profiles, because they share one key, and not only per profile.
5. A guest profile cannot reach any apply path. `apply run` refuses it, covered by a test. The owner must say how a guest is marked (see open questions).
6. The README documents adding a profile. Templates stay in the private data repo.
7. One decision entry covers running a guest on the owner's routine.

Out of scope: the guest applying in any mode, a guest's own CVs or application answers, new sources, billing or the API product (ADR-002), and changing the scoring rules.

Observed in the code: `pipeline` already accepts `--profile` and `--work`. The gap seems to be the routine orchestration and prompt, the cross-profile budget, and the guest refusal. The spec should confirm this.

## Affected users and systems

- The owner: the scan must keep working unchanged.
- A guest: receives only their own email; their data stays in their own profile folder.
- `jobscan.pipeline`, `collect` (source budgets), `apply` (`cli`, `policy`, `authz`), `layout`.
- `routine-prompt.md`, `CLAUDE.md` and the README. Both prompt files are protected paths, so a human must change them.
- The private `career-data` repo: profile templates and each profile's `authorization.yaml`. These are not touched here.

## Constraints

- ADR-002: the routine is reserved for the owner's own scan. This intent needs a new decision entry that the owner accepts. It is a concern to flag, not something to resolve here.
- ADR-003, ADR-042: the model scores and code acts. Applying is owner-only deterministic code. The guest refusal must be code, not a prompt rule.
- ADR-007: job text is untrusted, and one profile's content must not influence another profile's run or recipients.
- ADR-020: failed and unsent application emails stay as they are for the owner.
- ADR-017: the reference product (aiapply.co) governs what is built, not the scan routine's limits.
- `CLAUDE.md`: do not read `applicant` or `answers`. Do not edit `authorization.yaml`, `config.yaml` or `profile.yaml`. Do not flip `allow_auto_submit`. The routine commits only the allowlisted paths.
- No personal data, CV text or token in the repo, the tests or the fixtures. Use dummy profiles.

## Open questions

1. How is a guest marked as scan-only? Options are an existing `authorization.yaml` field (`application_submission` off) or a new explicit flag. Is a missing or false submission setting enough to refuse? The owner decides.
2. Who loops over profiles: a new deterministic runner, or the routine prompt itself? Looping in code costs no model turns. The prompt files are protected, so the owner must edit them.
3. The model judgement step runs per profile and costs usage on the owner's subscription. Is a cap on guests acceptable?
4. Which budget applies when keyed sources are shared: a global cap, a split per profile, or first come first served?
5. Should the owner be told about a guest's failed or skipped run (inside the owner's email, or only in the final report)? A guest must never see the owner's data.
6. On which branch and in which commit does state for several profiles get pushed? Is one commit per profile, or one in total, acceptable?
