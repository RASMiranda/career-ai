# Plan 200: reconcile: one hidden-employer row covers longer titles of other jobs

Source: `spec.md` (approved by the owner on the issue). No code in this plan.

## Files that change (and why)

- `src/jobscan/applylog.py`
  - Add the constant `HIDDEN_TAG_WORDS` (frozenset of lowercase words from spec requirement 4) next to `HIDDEN_PREFIX`, with a short comment citing the new ADR.
  - Replace `_covered_by_hidden(rows, role)` (a per-entry boolean, one row can cover many entries) with a function that works on the whole list of hidden entries: it pairs entries with rows in two passes (exact normalised title, then tag-only extension in either direction), each row used once, and returns the set of covered entry indexes.
  - `unlogged`: first collect the hidden-employer entries (by index), read the APPLIED `arc-hidden-` rows once, compute the covered indexes, then walk `entries` in input order exactly as now. Named-employer entries keep the `seen` / `_covered_by_prefix` branch untouched. The result keeps input order and returns the same dicts.
  - Update the `unlogged` and `_covered_by_hidden` docstrings and the comment above `HIDDEN_PREFIX` (the plain-prefix rule no longer exists).
- `tests/test_applylog.py`: new tests only, using the file's `log` fixture and `add` helper. No existing test is edited.
- `docs/DECISIONS.md`: new ADR (ADR-118 today; re-check at merge) that amends ADR-088 decision (a) and its consequences. It records the tag list, the one-cover rule and that earlier entries may now show as gaps. The ADR-088 text itself is not rewritten.

Not touched: `seen`, `_covered_by_prefix`, `normalise_role`, `_hidden_employer`, the ADR-115 check, prompts, skills, `career-data`.

## Order of work

1. Write the failing tests first (they fail on today's code for the issue case).
2. Add `HIDDEN_TAG_WORDS` and the two-pass pairing; rewire `unlogged`.
3. Run the new tests, then the whole applylog test file, then the full suite.
4. Write the ADR and update the comments and docstrings.

## Design notes for the developer

- Words are the unit: split `normalise_role(...)` on spaces. A match in pass 2 needs the shorter word list to be a leading run of the longer, and every remaining word in `HIDDEN_TAG_WORDS`. Equal titles are pass 1 only. An empty normalised title is never matched (requirement 7), on either side.
- Pass 1 walks entries in input order and takes the first unused row with an equal title. Pass 2 walks the still-unpaired entries in input order and takes the first unused row (log order) that tag-matches.
- Rows are APPLIED rows whose employer starts with `arc-hidden-`, as now; SKIPPED and named-employer rows are never in the pool.
- A pure-tag title (for example the entry "Remote") normalises to a short or empty key. Treat an empty key as a gap and do not special-case anything else.

## Risks

- Short tag words (`na`, `us`, `uk`, `eu`, `full`, `time`, `based`) can falsely cover "Engineer - US". The owner accepted this, and the one-cover rule limits it. Do not add words.
- Greedy pairing can give a false gap when entries compete for rows. Accepted as the cheaper error. No optimal assignment.
- Behaviour change: earlier Arc entries that were covered may now be gaps. No output note (owner decision).
- ADR number race: another PR may take 118. Re-check `docs/DECISIONS.md` before merge.
- Refactoring `unlogged` could change the order or the dicts returned for named-employer entries. The existing tests are the guard.

## Proof

New tests (written first), synthetic titles and `arc-hidden-x<n>` ids only. One per acceptance criterion:

1. Row "Senior Developer"; entries "Senior Developer" and "Senior Developer (Data Pipelines) - WW - FT": only the second is returned. This is the regression test named for issue 200 and must fail before the change.
2. Entry "Senior Developer - Fulltime - Worldwide": covered.
3. Entry "Senior Developer (Data Pipelines) - WW - FT" alone: returned.
4. Row "Senior Developer - Fulltime", entry "Senior Developer": covered.
5. One row, two identical entries: one covered, one returned.
6. Rows "Senior Developer" and "Senior Developer - Remote - EMEA", the matching two entries: both covered.
7. One row, entries "Senior Developer - Fulltime" then "Senior Developer": the first is returned.
8. Entry "Senior Developer Lead": returned.
9. A SKIPPED `arc-hidden-` row, or an APPLIED named-employer row, with the same title: hidden entry returned.
10. Empty and punctuation-only role: returned.
11. Parametrised: each word in `HIDDEN_TAG_WORDS` as the sole extra word is covered; one unknown word is a gap.
12. Order: gaps mixed with covered entries, including a named-employer entry in between, come back in input order.
13. Docs: `docs/DECISIONS.md` has the new heading and mentions ADR-088 (only if the repo already tests ADR numbering).

Checks to run:

- `python -m pytest tests/test_applylog.py -q`: new tests pass, existing ones unchanged.
- `python -m pytest -q`: the full suite passes.
- `git diff -- tests` shows only added lines.

## Size (scrum master)

One reviewable PR: about 40 lines of logic in one function plus `unlogged`, a constant, about 12 tests in one existing file and one ADR. It has no schema, config or prompt change, so a split would only add overhead. I did not run the scrum-master or tech-lead subagents. The spec already settled the design, so I sized it myself.

## Tasks

- [ ] Write the new failing tests in `tests/test_applylog.py` (items 1 to 12 above)
- [ ] Add `HIDDEN_TAG_WORDS` to `applylog.py`
- [ ] Replace `_covered_by_hidden` with the two-pass, one-cover pairing
- [ ] Rewire `unlogged`: covered indexes first, then the input-order walk; named branch untouched
- [ ] Update the docstrings and the comment above `HIDDEN_PREFIX`
- [ ] Run `python -m pytest tests/test_applylog.py -q`, then `python -m pytest -q`
- [ ] Confirm `git diff -- tests` has no removed or changed lines
- [ ] Add the ADR amending ADR-088 (re-check the next free number)
- [ ] Open the PR; note the earlier-entries-may-flip behaviour in the description
