# Plan: Add `--find` to docs/decide-workflow.yml (#179)

Size: one reviewable PR, two one-line edits. No split.

## Files that change

- `docs/decide-workflow.yml` line 30: `--data . --title "$TITLE"` becomes `--data . --find --title "$TITLE"`. Matches career-data `decide.yml` (confirmed by the owner on the issue).
- `tests/fixtures/decide.installed.yml` line 30: the same edit. `test_the_path_lines_name_the_same_paths` compares every `career-ai/` line between template and fixture, and line 30 contains `PYTHONPATH=career-ai/src`. The owner confirmed this on the issue.

Nothing else changes: not `decide.py`, not career-data, not any test file, not a protected path.

## Order of work

1. Edit the template only. Run `python -m pytest tests/test_decide_template.py -q` and expect `test_the_path_lines_name_the_same_paths` to fail. This is the failing-test-first step, and no new test is needed.
2. Edit the fixture line the same way. Re-run and expect all five tests to pass.
3. Run the full suite.

## Risks

- Editing only one of the two files breaks the path-lines test. Step 1 shows this on purpose.
- Edits to `tests/fixtures/` must change only line 30. Do not touch any test assertion.
- Typos in the exact call string. Compare against the owner's quoted career-data line: `python -m jobscan.decide --data . --find --title "$TITLE"`.
- No ADR conflict (ADR-026 rules in the template stay as they are).

## Proof

- `python -m pytest tests/test_decide_template.py -q`: all five pass after both edits, and the path-lines test fails after the template edit alone.
- `python -m pytest -q`: passes.
- `git diff --stat` shows exactly two files, one line each. `git diff` shows only `--find` added on line 30.
- `grep -n "jobscan.decide" docs/decide-workflow.yml tests/fixtures/decide.installed.yml` gives identical lines containing `--find`.

## Tasks

- [ ] Add `--find` to line 30 of `docs/decide-workflow.yml`.
- [ ] Run `tests/test_decide_template.py`. Confirm the path-lines test fails.
- [ ] Add `--find` to line 30 of `tests/fixtures/decide.installed.yml`.
- [ ] Run `tests/test_decide_template.py`. Confirm all five pass.
- [ ] Run `python -m pytest -q`. Confirm it passes.
- [ ] Check `git diff` shows only the two one-line changes.
