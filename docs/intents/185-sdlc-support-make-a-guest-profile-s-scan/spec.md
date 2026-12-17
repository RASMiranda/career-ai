# Spec #185: a guest scan did not email a people-operations role

Source: `intent.md` (same folder) and the owner's comments on the issue. No personal data was read or written.

## Requirements
1. **Pin triage for a people-operations title.** A fixture candidate titled like "Senior People Operations Manager (1 Year Maternity Cover)",
   with a long English description and a remote or unspecified place, is returned in `to_score` by `triage.triage` for a guest profile
   built from a generic fixture (no real guest data), not in `auto`. The fixture's `require_any` is a generic word such as `manager`.
2. **Pin the email path.** The same candidate, decided `disposition: "email"` with a fit above the floor, appears in the guest's `matches`
   and in the email body built by `report.py`, addressed only to that profile's `notify.email` (fixture address, not a real one).
3. **Pin seen-marking, both sides.** On `report --commit`: a scored or auto-discarded candidate left in `candidates["candidates"]` is marked seen;
   a candidate deferred by the cap is not. The deferred half exists (`tests/test_pipeline.py:140`); add only the missing half.
4. **Seen key unchanged.** The key of an already-seen job (`normalize.py:33-43`) is the same before and after the change. A similar title or company does not suppress a new job (exact lookup, `state.py:38-39`).
5. **No guest apply path.** A scan-only guest still gets no `enqueue` and no apply path (ADR-107).
6. **No behaviour change to filters.** `reject_reason`, `languages`, `working_level`, `require_any`, `prefilter`, the cap of 20 and `pending_fit_floor` are not edited.
7. **Optional, only if the owner opts in (see Concerns 2): per-key discard reason.** `auto-decisions.json` already holds `why: "prefilter: <reason>"`.
   If wanted, the committed record (ADR-106) keeps a reason class per auto-discarded key, with no description text and no personal data.
   Counts per class stay as they are (ADR-104 b).
8. `tests/test_no_personal_data.py` stays green; fixtures use invented names, titles and addresses only.

## Acceptance criteria
- **Given** a guest fixture profile and a people-operations manager candidate with an English description over `min_description_chars`,
  **when** `triage.triage` runs, **then** the candidate is in `to_score`.
- **Given** that candidate decided `email` at fit above the floor, **when** `report` runs, **then** it is in `matches`, the body lists it, and the recipient list is the fixture `notify.email` only.
- **Given** a run with one scored, one auto-discarded and one deferred candidate, **when** `report --commit` runs, **then** the first two keys are in seen-state and the deferred one is not.
- **Given** a key already in seen-state, **when** a new job with a similar title arrives under a new id, **then** it is collected as new and the old key is unchanged.
- **Given** a guest profile, **when** `finish` runs, **then** no application is enqueued.
- **Given** the full suite, **when** `python -m pytest -q` runs, **then** it passes, including `tests/test_no_personal_data.py`.
- **Given** Concerns 2 is accepted, **when** a candidate is auto-discarded, **then** the work folder or record names the reason class for that key; the email decision is unchanged.

## Non-goals
- Raising the guest cap (ADR-107 e), changing `languages`, `require_any`, `prefilter` or `pending_fit_floor`, source adapters, or any apply path.
- A "don't mark deferred seen" fix: the code already does this (`pipeline.py:156-157`, `report.py:288-293`).
- Query terms (people, HR, talent) and guest criteria: career-data changes, shipped after code, the owner's call (ADR-104 e).
- Naming the rule that dropped key `3c8e3e11222579bd`: it needs the 17 Dec work folder, not available here.

## Concerns flagged
1. **Conflicting accounts of seen-marking (needs a human).** The owner's comments say `report.py:291-293` marks deferred jobs seen.
   The code and the L3 intent say not: deferred keys are removed from `candidates.json` first. I read both files and agree with the code.
   If the owner still believes it, the 107-deferred reading should be re-checked against the 17 Dec run; the spec then needs a real fix and a new intent. Not resolved here.
2. **Per-key discard reason is a code change in the record (ADR-104 b, ADR-106).** ADR-104 keeps counts only, by design. Requirement 7 is off unless the owner opts in.
3. **ADR-104 (e).** Any filter, threshold, prefilter, profile or source change waits for the owner. This spec makes none. The intent cited (e) for "who decides data vs code", which the owner says it does not say; I did not rely on that.
4. **ADR-020 and ADR-104 (c).** Nothing here may change whether an email is sent. Requirement 2 only pins current behaviour.
5. **ADR-107.** Guest stays scan-only, cap 20, no apply path. Requirements 5 and 6 pin this.
6. **Root cause is unproven.** The likely stage is a description-based discard (`languages` or `working_level`), possibly correct behaviour (e.g. a German posting). The build may end as tests only, which is acceptable. The stage is unconfirmed without the 17 Dec `auto-decisions.json`.

## Test plan
- `tests/test_triage.py`: requirement 1, with a generic guest fixture and a long English description; a second case with a short snippet to show the description-length rule, as documentation only.
- `tests/test_report.py` (or the existing report tests): requirements 2 and 3 (auto-discarded and scored are seen, deferred is not), 4 and 5.
- `tests/test_pipeline.py`: keep the existing deferred assertion; add no duplicate.
- Requirement 7, if accepted: a test that the per-key reason class is written for an auto-discarded fixture candidate and that the email decision and counts are unchanged.
- Run `python -m pytest -q`; the build PR must show it green. A dry run for the real guest is the owner's, on their machine, after merge.
