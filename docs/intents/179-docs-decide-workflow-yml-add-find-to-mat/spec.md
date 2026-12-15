# Spec: Add `--find` to docs/decide-workflow.yml (#179)

## Requirements

1. Line 30 of `docs/decide-workflow.yml` calls `python -m jobscan.decide --data . --find --title "$TITLE"`. The `PYTHONPATH=career-ai/src` prefix and the `2>&1` capture are unchanged.
2. No other line of `docs/decide-workflow.yml` changes. The ADR-026 rules hold: owner-only `if`, the `job-decision` label, the title passed through `env`, no secrets.
3. `tests/fixtures/decide.installed.yml` line 30 gets the same `--find` edit, so the fixture stays a copy of the installed file. This is needed because `test_the_path_lines_name_the_same_paths` compares every line that contains `career-ai/` (line 30 does) between the template and the fixture. Without the edit that test fails.
4. No new test is added, and no existing test is weakened, skipped or loosened.
5. `jobscan.decide`, `career-data` and every protected path stay untouched.
6. `python -m pytest -q` passes.

## Acceptance criteria

- **Given** the template, **when** line 30 is read, **then** it contains `--find` and still passes `--data .` and `--title "$TITLE"`.
- **Given** the change, **when** the template and `docs/decide-workflow.yml` at `main` are diffed, **then** the only difference is the added `--find` on line 30.
- **Given** the template and the fixture, **when** `tests/test_decide_template.py` runs, **then** all five tests pass.
- **Given** `jobscan.decide`, **when** `--find` is passed without `--profile`, **then** it picks the profile whose queue holds the job. This already exists (`decide.py`, `--find` argument) and is not changed.
- **Given** the full suite, **when** `python -m pytest -q` runs, **then** it passes.

## Non-goals

- A new test that compares the template to the live career-data file.
- A decision-link test (it waits for a real click once a second profile exists).
- Any change to `decide.py`, or to the installed career-data copy (an owner step).
- Reordering flags beyond what the issue states.

## Concerns flagged

- **The intent is wrong about the tests.** It says the comparison tests skip line 30, so pytest is unaffected. The first comparison does skip it. `test_the_path_lines_name_the_same_paths` does not: it compares all `career-ai/` lines exactly. Editing only the template would break it. Requirement 3 (refresh the fixture) is the smallest fix. It is not new test work and it weakens nothing. The owner should confirm it, because the intent said to leave the fixture alone. This was read, not run.
- The live career-data `decide.yml` could not be seen. That it already passes `--find` rests on the issue text (career-data#174). The owner should confirm before merge.
- No conflict with ADR-003, ADR-007, ADR-017 to ADR-022 or ADR-026. No personal data is involved.

## Test plan

- Run `python -m pytest tests/test_decide_template.py -q` after the template edit alone and expect `test_the_path_lines_name_the_same_paths` to fail. Then refresh the fixture and expect all five tests to pass.
- Run `python -m pytest -q` and expect a pass.
- Check by diff that only line 30 changed in each of the two files.
