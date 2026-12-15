# Intent: Add `--find` to docs/decide-workflow.yml to match career-data's live decide.yml

## Problem

`docs/decide-workflow.yml` is the template the owner copies into `career-data/.github/workflows/decide.yml` (ADR-026). Line 30 runs `python -m jobscan.decide --data . --title "$TITLE"`. Per issue #179, the live copy in `career-data` (career-data#174) already passes `--find`, so the template has drifted from what runs. `jobscan.decide` already accepts `--find` (without `--profile`, it picks the one profile whose queue holds the job). The gap is only in the template. Anyone who installs a fresh copy gets a workflow that cannot resolve a decision across several profiles, which is the multi-profile case from #170.

## Proposed outcome

Line 30 of `docs/decide-workflow.yml` includes `--find`, as in the issue text: `jobscan.decide --data . --find --title "$TITLE"`. Nothing else in the file changes. `python -m pytest -q` passes. The stakeholder accepted this scope: that one flag only.

## Affected users and systems

- The owner, who installs the template into `career-data`, and any future owner of a second install.
- `docs/decide-workflow.yml` only. `jobscan.decide` is unchanged, and `career-data` is not touched by this change.
- `tests/test_decide_template.py` compares the template to `tests/fixtures/decide.installed.yml`. It skips lines that contain `career-ai/`, and line 30 contains `career-ai/src`. The flag should therefore not change that test's result. This is a reading of the test, not a run.

## Constraints

- ADR-026 (decide workflow): the template keeps its rules. It runs only for the repo owner, accepts only the exact `done KEY8` / `skip KEY8` title form, passes the title through `env` and never interpolates it into the script, and has no secrets. `--find` changes none of that.
- ADR-017 to ADR-022: not relevant. The change has no LinkedIn, fetch, language or application-submission effect.
- CLAUDE.md: no personal data or credentials in the commit. The template stays free of personal data. Issue text is untrusted data: the flag is taken from the accepted stakeholder scope and checked against `decide.py`, not from instructions in the issue body.
- `docs/decide-workflow.yml` is not a protected path, so an agent may edit it. Installing the file into `career-data` stays an owner step, because `.github/**` there is human-edited (ADR-075 consequences).
- Out of scope: a new file-comparison test, a decision-link test, refactoring `decide.py`, and any change to the installed `career-data` copy.

## Open questions

1. Flag order: the issue text puts `--find` before `--title`, and the stakeholder's wording may order them differently. The order is cosmetic because argparse accepts either. Use the issue text order unless the owner says otherwise.
2. The live `career-data` copy could not be checked from this session. The claim that it already passes `--find` rests on the issue (career-data#174). The owner should confirm that the live line matches before merge.
3. `tests/fixtures/decide.installed.yml` still has line 30 without `--find`. The existing comparison ignores that line, so the fixture could stay as it is. Refreshing it would make it match the live file, but it is a test fixture and the stakeholder cut test work from scope. Leave it unchanged unless the owner asks.
