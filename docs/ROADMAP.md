# Roadmap — phases with exit criteria and the Claude Code prompt for each

Each prompt is run in Claude Code, inside `career-ai`.

**Complexity rubric (ADR-114).** S = docs or config only. M = one adapter or one module, with fixtures.
L = a new subsystem or a schema change. XL = new infrastructure, auth, billing or a legal review.
Tie-breakers, in this order: an external dependency (an owner action, a third party) rates higher, then legal or
terms risk, then blast radius on the owner's live scan. Rated 2026-12-21; re-rate an item when its scope changes.

**Order rule.** This replaces the old rule "Work in order; do not start a phase until the previous exit
criterion is met". Dependencies come first: an item starts only when every item named in its
`depends on:` line has met its exit criterion (or, for a gate marked "owner", the owner has acted). Items with
no dependency between them are ordered by complexity, S then M then L then XL, ties broken as above. The
numbers P0 to P8 are names, not a sequence: read the `depends on:` line, not the number. Where the order
differs from the old P0-to-P8 order, a line next to the item says why. The parity track and the owner portal still run
beside the product phases because they change what the engine does for one person, not who can use it.

Sections: **Done** · **A** ready now, nothing earlier is needed · **B** needs an item from A · **C** the product
track from P2 onward, in dependency order.

## Done

### Parity track
Stay close to aiapply.co (ADR-017). The matrix is `REFERENCE-AIAPPLY.md`; update it when a row moves. The open items
of this track keep their original numbers (1 to 5) and sit in A, B and C by dependency.

Done: GitHub issue forms, in-app report links, support tiers and the gated `sdlc` workflow (ADR-025); application tracker (`apply track`, funnel, follow-ups due); Application Kit
(`jobscan.kit`: cover letter, CV tailoring, follow-up email, interview prep); `jobscan.clip`
(a posting you saved from any site goes into the next scan); `apply questions` (a model drafts
answers to form questions, the owner approves each, ADR-019); `jobscan.redact` and
`CAPTURING-PAGES.md` (how pages reach the cloud safely); the matrix corrected against the real site.

### Owner portal (managing jobs outside the CLI, requested 2026-10-15)
Hosting rule: use what exists (GitHub, the owner's machine); if something extra is unavoidable, a free tier.
Each step is its own intent/spec/PR (docs/SDLC.md).
- **vX · done (ADR-026)** email links "I applied" / "Not interested" via a pre-filled GitHub issue + workflow in `career-data`.
Support loop: done in ADR-025 (issue forms, in-app report links, L1 to L3 agents, gated `sdlc` workflow). It stays inert until the owner adds the Claude GitHub App, the API key secret and the repository settings in docs/SDLC.md.

### Apply
Done in code: `jobscan.bank` loads `profiles/<id>/answer_bank.yaml` (version 2), `lookup` searches bank, profile, then 01-knowledge, and `append_outcome` writes the apply-run record.
- unify status vocabulary (done in this PR)  *(ADR-049; `applylog.APPLY_STATUSES`)*

### P0 defect: a missing source key
Known P0 defects to fix in Claude Code before relying on Adzuna/JSearch:
`collect` returns silently empty and still spends budget when a source's key is
missing. Prompt: "In jobscan.collect, if a source requires a secret that is not
set, record `<source>: missing credentials, skipped` in errors and do not call
budget.spend. Add a test with a fake source. Do not change any other behaviour."
Status 2026-12-21: fixed by ADR-086 in a different shape from the prompt above: `collect` records the failing
source's `SourceError` (kind `missing-key`, naming the variable, never a value) and spends no budget. A source with
no share set is `not configured` (ADR-104, ADR-107). The prompt is kept as written.

## A · Ready now (nothing earlier is needed)

### A1 · Test `clip` on saved pages (parity track, item 1)
Complexity: S, depends on: nothing (owner action: saved pages from LinkedIn, Indeed and Glassdoor).
1. Test `clip` on a saved page from LinkedIn, Indeed and Glassdoor, then send the pages in
   `CAPTURING-PAGES.md` (owner).

### A2 · P0 · Prove it for one person
Complexity: S, depends on: nothing. It is the gate for P1 (the old "(now)" label).
Do: setup per GETTING-STARTED.md; manual apply mode; fill the five knowledge docs.
Sources for P0: only the four implemented sources that run (Remotive, Arbeitnow, Adzuna,
JSearch). Working Nomads is "adapter built (terms pending)" and stays off until the owner
records its terms review; every other source is planned, pending, or registered (not
implemented). `ARCHITECTURE.md` §2b holds the one table of states.
Measure per run: candidates, emailed, opened by you, dismissed as noise, minutes
spent. The criteria file should include 5-10 past postings labelled would-open /
would-not, as the baseline for false positives.
Exit: two weeks of dry runs where you would genuinely open most emailed matches.

### A3 · Working Nomads: terms review, then enable
Complexity: S, depends on: the owner's terms review (external). State: adapter built (terms pending), ADR-080.
- Two addresses, both explicit. The listing page `https://www.workingnomads.com/jobs` is for people and is
  not read by code (ADR-008). The feed `https://www.workingnomads.com/api/exposed_jobs/` is what the adapter
  fetches: one JSON array per run, filtered locally.
- Next step: the owner reads the terms, then records `terms_reviewed` (`<date> <link>`) in `MANIFESTS` in
  `src/jobscan/sources/__init__.py`, checks a recorded response against `tests/fixtures/workingnomads/`,
  adds `www.workingnomads.com` to the routine's allowed domains, and names `workingnomads` in a profile's
  queries. Until then `collect` reports it `not-run` and `doctor` prints `DISABLED`.
- Read by Claude on 2026-12-21, not a review: the terms are at `https://www.workingnomads.com/terms-and-conditions`.
  They do not mention the feed or an API. They bar reselling or commercially exploiting the Service and using it to
  build a competitive product. The site's own menu links "API" to the feed. The owner decides whether personal
  scoring and the email digest fit. This PR sets no `terms_reviewed` flag.

### A4 · Apply: wire the executor to the answer bank (ADR-043 to ADR-046)
Complexity: M, depends on: nothing open (`jobscan.bank` is built).
Still to do: the executor calls `lookup` for each form question and stops at NEEDS_ANSWER or CONFLICT; the owner resolves each CONFLICT in career-data; the v1 `profiles/<id>/apply/answer-bank.yaml` is retired once every answer it holds is in the v2 bank.
Exit criteria: a dry run against one Greenhouse form fills only ANSWER values, hands every other field to the owner, and writes one outcome line per job.
Add a `Greenhouse` form test to the executor: fields answered from the bank must match the bank value, and no work-authorisation field is filled unless `authorization.yaml` has `work_auth_standing.acknowledged_on`. Test: CONFLICT and NEEDS_ANSWER leave the field empty and the job goes to the owner's list.

### A5 · Apply: ID-number field detector (ADR-049)
Complexity: M, depends on: nothing open.
- ID-number field detector: classify field labels (cpf, documento, passport, tax id, ssn) as HUMAN_ONLY in the executor

### A6 · Apply: applied-list reader per site, as a verifier (ADR-049)
Complexity: M per site, depends on: a recorded Applied page per site (owner, `CAPTURING-PAGES.md`).
- Applied-list reader per site as a verifier

### A7 · ReliefWeb source (planned)
Complexity: M, depends on: the owner's terms review and the API access rules (external); uses the ADR-080 manifest gate, not P2.
State: planned. Page: `https://reliefweb.int/jobs`. Method: `public_api` (the ReliefWeb API). Do not scrape the listing page (ADR-008).
- Key: a pre-approved `appname` on every request (API docs, read 2026-12-21). Owner action: request one at `https://apidoc.reliefweb.int/#appname`; ReliefWeb replies by email.
- Terms: read by Claude on 2026-12-21, not a review. The API docs say use is governed by the ReliefWeb Terms &
  Conditions (`https://reliefweb.int/terms-conditions`), which allow download and copy for personal, non-commercial
  use, with no resale, redistribution, compilation or derivative works, and say materials may belong to their
  original sources. The owner decides whether a personal digest fits. `terms_reviewed` stays unset.
- Fit: humanitarian and NGO jobs, relevant to the owner's search outside pure software. The Java/Angular
  prefilter will drop most of it. `prefilter` is per profile, not per source, so this needs its own title and
  skill rules (design choice to make with the owner: a separate profile, or a per-source rule set).
- Next: the owner reads the API terms and docs, then an adapter with a manifest and a recorded fixture, then enable.

### A8 · Jobgether adapter (pending sample)
Complexity: M, depends on: the owner's sample response and terms (external, ADR-080 d). The repost collapse of ADR-081 ships with it.
State: pending sample; no adapter exists.

### A9 · Parity track, item 4: resume scanner, LinkedIn-to-CV importer, CV translation, cover-letter tone
Complexity: L (four modules; each is M, and the tone option is S), depends on: nothing open.
4. A resume scanner (ATS check) and a LinkedIn-to-CV importer, which the real site offers;
   CV file translation; a cover-letter tone option in the kit.

### A10 · Owner portal vX+1: dashboard
Complexity: L, depends on: vX (done, ADR-026).
- **vX+1** the email links to a profile dashboard to remove an item or change its status. Candidate: a static page on GitHub Pages generated from `queue.json` (private repo Pages needs a paid plan, so the page would be built from a redacted export, or hosted on a free tier such as Cloudflare Pages behind its access control).

## B · Needs an item from A

### B1 · P1 · Two more users, separate data
Complexity: S, depends on: A2 (P0 exit). It is the product gate: if the exit fails, stop here.
Do: one **private data repo per person** (never share one repo between people);
same engine, different `--data`.
Exit: both use the digest weekly without your help. If they do not, stop here.

### B2 · Owner portal vX+2: dashboard history
Complexity: M, depends on: A10 (vX+1).
- **vX+2** dashboard history: applied, auto-applied, not-applied/ignored. Auto-applied jobs never appear under "Waiting"; they show once, in the first email after submission (already so: "Submitted automatically", last 7 days).

### B3 · Owner portal vX+3: edit the profile configuration
Complexity: XL (auth), depends on: A10 (vX+1), and a decision on how edits reach `profile.yaml` (owner-only file, ADR-024).
- **vX+3** dashboard edits the profile configuration now kept in `career-data` files, with basic username/password. Decide first how edits reach `profile.yaml` (owner-only file, ADR-024) and keep `applicant`/`answers` unreadable from the page.

### B4 · Owner portal vX+4: admin area
Complexity: XL, depends on: B3.
- **vX+4** admin area: general variables and user permissions.

### B5 · Owner portal vX+5: OAuth sign-in
Complexity: XL, depends on: B3 (it replaces basic auth). Overlaps P5's OAuth: decide once whether to build it once.
- **vX+5** sign-in with Google, Apple, Facebook and similar (OAuth/OIDC) replacing basic auth.

### B6 · Parity track, item 3: `owner_browser` adapters for LinkedIn, Indeed, Glassdoor
Complexity: XL (terms review per source, account risk, ADR-017), depends on: A1 and pages from `CAPTURING-PAGES.md`.
3. `owner_browser` adapters for LinkedIn, Indeed, Glassdoor on the owner's machine,
   headed, written in the cloud from the owner's redacted pages, with the stop-on-block rule.
   Easy Apply last.

## C · Product track (P2 onward)

### C1 · P2 · Tenant-ready engine
Complexity: L, depends on: B1 (P1 exit).
```
Read CLAUDE.md and src/jobscan. Refactor for multi-tenancy without changing
behaviour; all tests must still pass.
1. Add TenantContext (user_id, profile_id, entitlements) passed to every step.
2. Define Protocols: Source, Evaluator, Notifier, Store, ApplyAdapter. Move file
   and state code behind FileStore. Sources become registered plugins, each with
   a JSON-schema for its params.
3. Load config from the Store, not hard-coded paths.
3b. Add SourceManifest (id, access_method enum with no "scrape", terms_reviewed,
   rate_limit, redistribution_allowed, params JSON-schema). The registry rejects a
   manifest with missing fields or a denylisted domain (LinkedIn first). Add
   SourceHealth (ok | degraded | empty-unexpectedly | failed) per source per run
   and have the Notifier report any change. Implement ats_board (greenhouse,
   lever, ashby) and hn_hiring as the first new plugins, tested against recorded
   fixtures with no live network in tests.
4. Add a UsageLedger recording API calls and LLM tokens per tenant per run.
5. Add tests for every seam using fakes, plus: incomplete manifest rejected,
   denylisted domain rejected, every plugin's output validates as a Candidate,
   an unexpectedly empty source raises SourceHealth, not silence.
Do not add a web server, database or auth yet.
```
Exit: a second tenant runs from a fake in-memory Store in tests.

Parts of step 3b, in build order (each is also rated here; each is built inside P2):
- SourceManifest and the rejecting registry. Complexity: M, depends on: P2 steps 1 and 2. Today `MANIFESTS` covers
  remotive and workingnomads only and nothing in `collect` rejects a missing field. SourceHealth statuses already
  exist in `collect` (ADR-080, ADR-104); the Notifier alert on a change between runs is not verified.
- `hn_hiring`. Complexity: M, depends on: the manifest above. State: planned.
- `ats_board` (greenhouse, lever, ashby). Complexity: L (three platforms, one shape), depends on: the manifest above.
  Parity item 2, verbatim: "2. Greenhouse / Lever / Ashby `ats_board` sources (these are P2 step 3b below; they also
  widen what auto-apply can reach)."
  State: planned as a source; the apply-side form adapters for the same three platforms already exist and are
  a different thing. The ADR-080 gate would also let them ship before P2; that is an owner decision, not made here.

### C2 · P4 · API evaluator with cost control
Complexity: L, depends on: C1 (the Evaluator protocol and the UsageLedger). It does not need P3, so it now comes
before P3 (L before XL); the old order was P3 then P4.
```
Add ApiEvaluator using the Claude API: small model for triage, escalate only
fit 60-85 to a larger model, cache the criteria prompt, enforce a hard token cap
per run in code, write every call to UsageLedger. Add a deterministic pre-filter
(dedupe, blacklist, seniority/title rules) before any LLM call. Report cost per
run.
```
Exit: measured cost per user-month on real data.

### C3 · P3 · Postgres store + isolation
Complexity: XL, depends on: C1 (P3 needs P2's Store protocol).
```
Add PostgresStore and SQL migrations for the tables in docs/ARCHITECTURE.md §3,
with row-level security. Run Supabase locally. Add a test proving user A cannot
read or write user B's rows through any table. Keep FileStore working.
```
Exit: isolation test green; both stores pass the same contract tests.

### C4 · P5 · Portal MVP
Complexity: XL, depends on: C3 (Supabase and the tables), and C1 step 3b for the source forms generated from each plugin's schema.
Before coding, mock the five screens as one clickable HTML artifact in the
Claude Project. Then:
```
Create an Angular app with supabase-js: Google/GitHub OAuth; screens for profile
& criteria (markdown), sources (form generated from each plugin's JSON-schema),
blacklist, notifications, applications queue. No billing yet. RLS enforces
isolation; add an e2e test for it.
```
Exit: a friend completes onboarding unaided and receives a digest.

### C5 · Parity track, item 5: resume hosting with view tracking
Complexity: XL, depends on: C4 (the portal).
5. Resume hosting with view tracking, with the portal (P5).

### C6 · P6 · Billing
Complexity: XL, depends on: C4 (billing needs the portal).
```
Add Stripe Checkout and a webhook handler that writes subscriptions and
entitlements. The worker reads only entitlements. Test: webhook replay is
idempotent; cancelling downgrades limits at period end.
```

### C7 · P7 · Assisted apply for users (browser extension / local agent)
Complexity: XL (legal read of ATS terms), depends on: C3 (the consents table) and the legal read (external).
Fill-and-pause on the user's own machine with a per-application consent record.
No server-side submission. Legal read of ATS terms first.

### C8 · P8 · Launch checks
Complexity: XL (lawyer review), depends on: C6 and C7, and everything that holds user data.
Privacy policy, DPA, export/delete, retention, sub-processor list, breach
procedure, abuse/rate limits, cost alerts. Lawyer review.
