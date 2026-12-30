# Intent 200: reconcile: one hidden-employer row covers longer titles of other jobs

## Problem

For hidden employers (ADR-088), `applylog reconcile` / `unlogged` treats an Applied-list entry as covered when its title equals an `arc-hidden-<job_id>` row's title, or one title is the other plus trailing words (`_covered_by_hidden` in `src/jobscan/applylog.py`). One short-titled row therefore also covers every longer title that starts with the same words, even when that is a different job.

Synthetic example: the log holds one SUBMITTED row, `arc-hidden-x1`, role `Senior Developer`. The Applied list holds `Senior Developer` and `Senior Developer (Data Pipelines) - WW - FT`. Both are reported covered and the run exits 0, but the second job has no row. This was seen on a real run: logging a new short-titled job made an older, unlogged, longer-titled entry vanish from the gaps.

From the owner's side: a false gap is only a report; a false cover hides an application never recorded. The cheaper mistake must be the one made.

## Proposed outcome

- In the synthetic case the second entry is reported as uncovered.
- An Applied-list title that only adds tags (for example `- Fulltime - Worldwide`) to a logged title stays covered, so a run does not go back to reporting every entry as a gap (the case ADR-088 was written for).
- Where the match is uncertain, the entry is a gap.
- A regression test with synthetic titles only.
- A new `docs/DECISIONS.md` entry that amends ADR-088. ADR-117 is the highest number now, so ADR-118 is next; re-check at merge time.

Out of scope: the duplicate check (`seen`); named-employer matching (ADR-095, ADR-098); fuzzy matching; other hidden-employer sites; edits to `career-data` rows; prompt changes.

## Affected users and systems

- The owner, who reads the closing reconcile of an Arc apply run and acts on the gaps.
- `src/jobscan/applylog.py` (`_covered_by_hidden`, `unlogged`/`reconcile` path) and its tests.
- `docs/DECISIONS.md` (ADR-088 amendment).
- Past Arc logs: some entries previously reported covered may now show as gaps.

## Constraints

- ADR-088: the tag-only case must keep working.
- ADR-095 and ADR-098: named-employer matching does not change.
- `seen` (the duplicate check) stays exact and unchanged.
- A false cover is worse than a false gap.
- Tests use synthetic titles; no personal data or real employer names in the repo.
- No ADR conflict found.

## Open questions

1. Which rule: (a) each log row covers at most one Applied entry, exact titles first; (b) only known tag words may follow the shorter title; or both?
2. If (b): what the tag word list holds (candidates: Fulltime, Worldwide, WW, FT) and who maintains it.
3. Does a parenthetical such as `(Data Pipelines)` always count as role meaning?
4. May earlier Arc logs now flip to gaps, and should the output say so?
5. How are ties handled, for example duplicate short titles or two entries competing for one row?
