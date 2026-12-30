# Spec 200: reconcile: one hidden-employer row covers longer titles of other jobs

Source: `intent.md` and the owner's answers on the issue (development session, acting for the owner). Those answers are treated as the decisions on the intent's five open questions.

## Requirements

Scope: `unlogged` and its hidden-employer branch (`_covered_by_hidden`) in `src/jobscan/applylog.py`, which `reconcile` uses. Titles are compared with `normalise_role` (lowercase, gender marker and trailing remote tag removed, punctuation reduced to spaces), so words are the unit.

1. **One row, one entry.** Within one `unlogged` call, each APPLIED `arc-hidden-` row covers at most one hidden-employer Applied entry. A covered row is consumed and cannot cover another entry.
2. **Exact first.** Pass 1 pairs hidden entries with rows whose normalised titles are equal, in input order, each row used once. Pass 2 runs only on entries still unpaired, over rows still unused, in input order.
3. **Tag-only extension.** In pass 2 an entry and a row match when one normalised title is the other plus trailing words and every extra word is in `HIDDEN_TAG_WORDS`. This holds in either direction (longer Applied title or longer logged title). An extra word outside the set means no match.
4. **Tag list.** `HIDDEN_TAG_WORDS` is a small module constant (frozenset of lowercase words) in `applylog.py`: `fulltime full time part ft pt perm contract permanent worldwide ww remote emea apac latam na eu uk us based`. The owner changes it by PR. It is not read from config or `career-data`.
5. **Parentheses.** Brackets are not special. `(Data Pipelines)` is role meaning because `data` is not a tag; `(Remote - EMEA)` is covered because every word is a tag.
6. **Ties.** When an entry could match several rows, take the first unused row in log order. Two identical entries against one row: the first in input order is covered, the second is a gap.
7. **Uncertain is a gap.** Empty normalised title, no row, or any unknown extra word leaves the entry in the `unlogged` result.
8. **Output unchanged.** `unlogged` returns the uncovered entries in input order, the same dicts, with no new output text or note. Exit codes unchanged.
9. **Unchanged paths.** `seen`, `_covered_by_prefix`, named-employer matching (ADR-095, ADR-098), `normalise_role`, the hidden-employer detection and the ADR-115 label check do not change. SKIPPED rows and named-employer rows still never cover a hidden entry.
10. **Docs.** A new `docs/DECISIONS.md` entry amends ADR-088 decision (a) and its consequences (the plain-prefix rule is replaced). Use the next free number at merge time (ADR-118 today). It records the tag list, the one-cover rule and that earlier entries may now show as gaps.
11. **Tests** use synthetic titles only (see Test plan).

## Acceptance criteria

1. Given one APPLIED row `arc-hidden-x1` "Senior Developer" and entries "Senior Developer" and "Senior Developer (Data Pipelines) - WW - FT", when `unlogged` runs, then only the second entry is returned.
2. Given the same row and the single entry "Senior Developer - Fulltime - Worldwide", then the result is empty.
3. Given the same row and the single entry "Senior Developer (Data Pipelines) - WW - FT", then that entry is returned (`data` and `pipelines` are not tags).
4. Given row "Senior Developer - Fulltime" and entry "Senior Developer", then the entry is covered (the longer title is the row's).
5. Given one row "Senior Developer" and two identical entries "Senior Developer", then one is covered and one is returned.
6. Given rows "Senior Developer" and "Senior Developer - Remote - EMEA" and entries "Senior Developer - Remote - EMEA" and "Senior Developer", then both are covered (exact pairs first).
7. Given one row "Senior Developer" and entries "Senior Developer - Fulltime" then "Senior Developer", then the second (exact) is covered and the first is returned, because exact matches are consumed first.
8. Given one row "Senior Developer", entry "Senior Developer Lead", then it is returned.
9. Given a SKIPPED `arc-hidden-` row or an APPLIED named-employer row with the same title, then a hidden entry is returned.
10. Given named-employer entries, `seen` calls and ADR-095/098 cases, then results are identical to before; the existing tests for them pass unchanged.
11. Given an entry with an empty or punctuation-only role, then it is returned.

## Non-goals

- The duplicate check (`seen`) and named-employer matching (ADR-095, ADR-098).
- Fuzzy or similarity matching; rewording that is not a tag addition stays a gap, as in ADR-088.
- Other hidden-employer sites (Jobgether, Braintrust labels).
- Editing `career-data` rows or logging missing rows.
- Prompt or skill changes; extra output or notes about flipped entries.
- Optimal assignment between entries and rows (greedy in input order is enough).

## Concerns flagged

- No ADR conflict. ADR-088 is amended, not contradicted: its tag-only case stays covered, only the plain-prefix part of decision (a) changes. ADR-095, ADR-098, ADR-115 untouched.
- Behaviour change for the owner: earlier Arc entries previously reported covered may now be gaps (owner accepted, no output note).
- Short ambiguous tag words (`na`, `us`, `uk`, `eu`, `full`, `time`, `based`) can wrongly cover a role such as "Engineer - US" or "Engineer Time"; the owner chose these knowingly. A false cover remains possible only through this list, so it should stay short.
- Greedy order can give a false gap when two entries compete for rows; accepted as the cheaper error.
- Two APPLIED rows for the same role were untested under ADR-088 and now each cover one entry, which is the intended meaning.
- The ADR number must be re-checked at merge; another PR may take 118.

## Test plan

New tests in the existing applylog test file, following its helpers; synthetic titles and `arc-hidden-x<n>` ids only.

- One test per acceptance criterion 1 to 9 and 11 (criterion 1 is the regression test named for issue 200).
- Parametrised tag test: each word in `HIDDEN_TAG_WORDS` as the sole extra word is covered; one unknown word makes a gap.
- Order test: result keeps input order when gaps are mixed with covered entries.
- Guard for criterion 10: run the whole existing applylog test file and `python -m pytest -q` unchanged; no existing test is edited or weakened.
- Docs: a check that `docs/DECISIONS.md` has the new entry heading and mentions ADR-088 (if the repo already tests ADR numbering, keep it passing).
