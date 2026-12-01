# Intent: #143 throwaway, verify the engine switch with a trivial doc fix

## Problem

ADR-083 moved career-ai onto the shared engine (`sdlc-engine` v0.2.1, called across repositories). It lists as not yet verified that a real intent run through that call gives the same result as before, and that the budget gate still counts the run. The owner wants one harmless change to push through the pipeline to check this. The issue is a throwaway and is closed right after the run.

## Proposed outcome

- The intent stage runs once through the pinned engine and finishes without errors.
- A single tiny doc or comment fix (a typo) is the payload. No behaviour changes.
- `python -m pytest -q` still passes. The diff has no personal data, CV text or credentials.
- The owner confirms the budget gate counted the run, then closes the issue.

The issue leaves "what done looks like" empty, so the points above are inferred from its text.

## Affected users and systems

- The owner, as the only user.
- The cross-repository call to `RASMiranda/sdlc-engine` and the budget gate.
- One file under `docs/`, outside the protected paths, to be chosen later.
- The scan, apply and email paths are not touched.

## Constraints

- ADR-083: a rollback path and the pin must stay as they are. This run must not change them.
- Intent-stage write limits: only this file. The typo fix itself needs a later stage or a hand edit.
- Protected paths are off limits, including `docs/DECISIONS.md`, `CLAUDE.md`, `.github/**` and `pyproject.toml`.
- No weakening of any test, hook or guard. No personal data (CLAUDE.md, Security).
- ADR-017 (aiapply.co reference) is not relevant here: no product behaviour is added.

Out of scope: the spec, plan, build and review stages beyond what the typo needs; any code, config, workflow or pin change; Dependabot behaviour; the ADR-083 rollback; any ADR or ROADMAP edit.

## Open questions

1. Which typo? Suggest one in `docs/` outside the protected paths. None was found in this stage.
2. Is the intent stage alone the test? A typo fix needs a build, which is a separate run. Either the owner fixes the typo by hand in the PR, or build runs as a second check.
3. Who checks the budget-gate count after the run, as ADR-083 asks?
4. Should this `intent.md` stay in the repository, or be dropped when the issue closes?
