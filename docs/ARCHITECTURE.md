# Career AI — architecture

Reference product: [aiapply.co](https://aiapply.co) (ADR-017, `REFERENCE-AIAPPLY.md`).

Goal: run free for one person today; become a multi-tenant, OAuth-protected,
configurable, subscription product without a rewrite. Everything user-specific
is **data**, everything behaviour-specific sits behind an **interface**.

## 1. Today (single user, free)

```
 Claude Code routine (cloud, weekdays)          your machine (optional)
 ┌───────────────────────────────────┐          ┌──────────────────────────┐
 │ collect → [Claude scores] → validate│          │ apply run (Playwright)   │
 │ → enqueue → summary → report → mail │          │ assisted | auto          │
 └───────┬──────────────────┬─────────┘          └───────────┬──────────────┘
         │ clones            │ pushes state                   │ pulls/pushes queue
   career-ai (public)   career-data (PRIVATE) ◄───────────────┘
   code, tests, prompts  criteria, state, queue, logs, reports
```

## 2. Seams that make it scalable

| Seam | Today | Product |
|---|---|---|
| `Source` | `REGISTRY` in `sources/` (name → fetch function) and `MANIFESTS` beside it; each profile's queries in `profile.yaml` (`daily_queries`, `weekly_queries`); the source list, `access_method`, `status` and `auth` in `config.yaml → sources` | plugin registry; each plugin ships a manifest (access method, terms status, rate limit, params JSON-schema); the portal renders the settings form from the schema, so a new source needs no UI work |
| `Evaluator` | Claude inside the routine | API worker: small model for triage, larger for borderline; cached criteria prompt; hard token cap per run |
| `Notifier` | Gmail connector | email, Telegram, Slack per user |
| `Store` | files in the private repo | Postgres, `user_id` on every row, row-level security |
| `ApplyAdapter` | `FormAdapter` (ATS pages) | + email-apply; adapters run on the user's machine/extension |
| `Blacklist` | `config.yaml` | per-user table + optional global defaults |
| `Entitlements` | n/a | table read by the worker; plans are data, not code |

Rules that keep it clean: the engine takes a `TenantContext` (user, profile,
entitlements); no step reads globals or hard-coded paths; the worker never
knows about Stripe, only about entitlements.

## 2b. Source registry (sources are configuration, not code paths)

Every job source is a registry entry. What actually decides whether a source runs today (verified in
`collect.py` and `sources/__init__.py`, 2026-12-21): the adapter is in `REGISTRY` (code); a profile's
`daily_queries` or `weekly_queries` names it; if it has a manifest, `terms_reviewed` is set (else `not-run`,
ADR-080); a keyed source also needs a key and a budget share. `config.yaml → sources` records each source's
`access_method`, `status` and, for JSearch, `auth: proxy`; `collect` reads only `auth` from it, so `status` there is
documentation, and `workingnomads` and `jobgether` have no entry in it yet. A new *kind* of source is a plugin.

**Access methods** (the only allowed values; there is deliberately no `scrape`; `owner_browser` is
the only way to reach a closed platform directly, see below and ADR-017):

| `access_method` | Meaning | Examples |
|---|---|---|
| `public_api` | Open JSON API, no key (ReliefWeb needs a pre-approved `appname`) | Remotive, Arbeitnow, Working Nomads, ReliefWeb, Jobgether, Hacker News "Who is hiring" (Algolia) |
| `keyed_api` | Official API with a key and quota | Adzuna, JSearch (RapidAPI) |
| `feed` | RSS/Atom | We Work Remotely and similar |
| `ats_board` | Per-company public job board of an applicant-tracking system; you configure *which companies*, it does not search the market | Greenhouse, Lever, Ashby (Workable, Recruitee: same shape, to verify; SmartRecruiters' public Posting API answered HTTP 200 for one company on 2026-11-12, terms not reviewed, no adapter) |
| `email_alert` | Alert emails the user receives or forwards | LinkedIn, Indeed, Glassdoor, Braintrust (if it sends alerts) |
| `manual_channel` | No machine access; listed as a checklist in the report | Malt, Toptal, Shakers, Turing |
| `clip` | A page the owner saved from any site; the `JobPosting` JSON-LD in it is read from disk (`jobscan.clip`). No network, login or selectors; `collect` ingests `inbox/clips.json` like a source | LinkedIn, Indeed, Glassdoor, company career pages |
| `owner_browser` | *Not implemented.* The owner's own logged-in browser on the owner's machine, visible, slow, opt-in per source, stops at the first block signal. Never in the cloud routine | LinkedIn, Indeed, Glassdoor (when built) |

**Manifest** every plugin declares: `id`, `access_method`, `terms_reviewed`
(date + link), `rate_limit`, `redistribution_allowed` (matters for the paid
product: aggregator terms often restrict storing or reselling results), `params`
(JSON-schema). Today `MANIFESTS` holds remotive and workingnomads only; `manifest_gaps` lists a missing field
but nothing in `collect` rejects one, and arbeitnow, adzuna and jsearch have no manifest, so the terms gate does
not cover them (ADR-080, ADR-104). A registry that refuses a plugin missing a field, or a denylisted domain, is
P2 step 3b. All sources emit the one normalised `Candidate`; blacklist and dedupe run after normalisation.

**Closed platforms** (LinkedIn, Indeed, Glassdoor, Braintrust) are registered
now so the source list is complete, with `email_alert` or `manual_channel` as the
provisional method (`config.yaml` has Braintrust as `manual_channel`). ADR-017 supersedes the "not approved" of ADR-008: direct access
is allowed as `owner_browser` under these conditions, all of them: opt-in per source
with `terms_reviewed`; owner's machine only; visible by default; capped by
`rate_limit`; first block signal (CAPTCHA, login wall, "unusual activity", 403/429)
ends the source for that day as `SourceHealth: failed`; no spoofing, proxy rotation or
CAPTCHA solving; adapters tested against recorded pages. None is written yet.

**SourceHealth** (per source, per run): `ok | degraded | empty-unexpectedly |
failed`. A source that silently returns zero
results is worse than one that errors, because it quietly breaks "fewer, better".
Implemented in `collect` (ADR-080, ADR-104): `ok`, `empty-unexpectedly`, `failed`, `not-run` and
`not-configured`, written to `candidates.json` and shown in the RUN SUMMARY, the report and the email. A missing
key is `failed` with kind `missing-key` and spends no budget (ADR-086); a source with no budget share is
`not-configured` (ADR-107). A Notifier alert on a *change* between runs is not verified in code: check
`report.py` before relying on it.

**Source state, as of 2026-12-21** (replaces the dated tables of 2026-10-02 and 2026-11-26; ADR-114)

One vocabulary for every doc: **implemented** (adapter runs in the scan) · **adapter built (terms pending)** (code and
tests exist, `terms_reviewed` unset, `collect` refuses it) · **pending sample** (waits for the owner's sample response
and terms, no adapter) · **planned** (decided, no adapter) · **registered (not implemented)** (named in
`config.yaml`, reached by alert email, manual channel or the owner's own browser, no adapter) · **denylisted**
(refused by the registry; none today, the denylist is P2 step 3b).

| Source | access_method | Key | terms_reviewed | `doctor` probe | State |
|---|---|---|---|---|---|
| remotive | public_api | none | 2026-11-26 (manifest) | yes | implemented |
| arbeitnow | public_api | none | no manifest | none | implemented |
| adzuna | keyed_api | `ADZUNA_APP_ID`, `ADZUNA_APP_KEY` (environment) | no manifest | yes | implemented |
| jsearch | keyed_api | `X-RapidAPI-Key` added by the credential proxy (`auth: proxy`) | no manifest | yes | implemented; carries the Portugal query (ADR-096) |
| workingnomads | public_api; listing `https://www.workingnomads.com/jobs`, feed `https://www.workingnomads.com/api/exposed_jobs/` | none | unset (manifest) | prints `DISABLED` while unset | adapter built (terms pending) |
| reliefweb | public_api (ReliefWeb API, `https://api.reliefweb.int/v2/`); listing `https://reliefweb.int/jobs` is not scraped (ADR-008) | a pre-approved `appname` on every request (API docs, read 2026-12-21; request one at `https://apidoc.reliefweb.int/#appname`); a call without one answered HTTP 403 | not reviewed | none | planned |
| jobgether | public_api | none expected, not verified | not reviewed | none | pending sample (ADR-080 d, ADR-081) |
| greenhouse, lever, ashby | ats_board | none | not reviewed | none | planned (P2 step 3b); apply-side form adapters exist separately |
| hn_hiring | public_api | none | not reviewed | none | planned (P2 step 3b) |
| linkedin, indeed, glassdoor | email_alert | none | n/a | none | registered (not implemented); `owner_browser` allowed by ADR-017, not built |
| braintrust | manual_channel | none | n/a | none | registered (not implemented) |
| arc | manual_channel | none | n/a | none | registered (not implemented), ADR-047 |
| smartrecruiters | manual_channel | none | not reviewed (public Posting API answered HTTP 200 for one company, 2026-11-12) | none | registered (not implemented), ADR-050; not listed in `config.yaml → sources`, owner to add |
| malt, toptal, shakers, turing | manual_channel | none | n/a | none | registered (not implemented), `config.yaml → manual_channels` |

`clip` is not a registry source: `collect` reads `inbox/clips.json` (ADR-017). The key, manifest and probe columns
come from `sources/`, `doctor.py` and `config.yaml`; the HTTP 200 observations of 2026-10-02 for the ATS boards and
Hacker News are old and unreviewed. To verify a row: `python -m jobscan.doctor --data ../career-data` for the probes,
and read `MANIFESTS` in `src/jobscan/sources/__init__.py` for `terms_reviewed`.

## 2c. After a match: kit and tracker

```
queue (profiles/<id>/applications/queue.json)  profiles/<id>/03-outputs/<date>-<company>-<title>-<key>/
  queued → approved → submitted | done       cover-letter.md  cv-tailoring.md
                          └→ replied → interview → offer       follow-up-email.md  interview-prep.md
                          └→ rejected | withdrawn
```

- `jobscan.kit prepare` → model drafts → `jobscan.kit finish` (ADR-003 again: the model
  writes, code validates and files). `finish` fails closed and writes nothing if any
  draft has a link, address, phone number, HTML, an unfilled placeholder, a language
  the profile does not speak, a size out of range, or a letter that never names the
  company. It never reads `applicant` or `answers`. The posting text stored in the queue
  (`description`, 2500 characters) is the only input besides the CV cards and knowledge
  files, and it is passed as untrusted data.
- `apply track` / `followed-up` move an applied item along; `summary` shows the funnel,
  what is in progress, and what is due a follow-up (`apply.follow_up_days`, default 7;
  a profile may override with `follow_up_days`). Nothing here contacts anyone.
- The scan routine does not run the kit (usage is limited); the owner does, on request,
  and commits `profiles/` in `career-data` afterwards.

**Form answers (ADR-019).** The adapter's `UNKNOWN_REQUIRED_FIELD` failure now carries each
unanswered question's `kind`, `options` and `max_length`. `apply questions prepare` turns recent
failures into a brief, a model drafts, `finish` validates and stores `proposed` answers in
`profiles/<id>/applications/answers.json`, and **the owner approves each one** (`approve`, `reject`, `set`). Only
`approved` ones reach a form, through `answers_for`, after the owner's explicit `profile.yaml →
answers`. Questions in `OWNER_ONLY` (legal, consent, demographic, pay, notice, start date, any
checkbox, date, email or phone field) never reach the model: they are stored as `needs_owner`.
The model sees the question, the job and the CV cards, never `applicant` or `answers`.

## 3. Data model (multi-tenant)

`users` · `profiles` (criteria markdown, per user) · `source_configs`
(type, params json, enabled) · `blacklist_entries` (user, name, aliases,
domains, scope) · `integrations` (encrypted tokens) · `runs` · `candidates` ·
`decisions` · `seen` · `application_queue` · `application_attempts` (code,
step, redacted details) · `consents` (what the user authorised, when, for what
cap) · `usage_ledger` (API calls + LLM tokens per run) · `subscriptions` ·
`entitlements`.
Row-level security on all of them, with a test proving user A cannot read
user B.

## 4. Product stack (suggested, you are a Java/Angular engineer)
- **Worker**: keep the Python engine (tests exist).
- **DB + auth**: Supabase (Postgres, Google/GitHub OAuth, RLS). *Check current
  free-tier limits and pausing rules before relying on them.*
- **Portal**: Angular + supabase-js. Screens: sign in · profile & criteria ·
  sources · blacklist · notifications · applications queue · billing.
- **Billing**: Stripe Checkout + webhooks → `subscriptions` → `entitlements`.
- **Scheduler/worker hosting**: start with a scheduled job (GitHub Actions cron
  or similar); add a real queue only when volume forces it.
- **LinkedIn alerts**: give each user an inbound address (Postmark inbound or
  Cloudflare Email Routing) and have them forward alerts. This avoids Gmail
  OAuth, which uses a restricted scope that, as far as I know, needs Google
  app verification and an annual security assessment — verify before choosing.

## 5. Security model
- Secrets: never in repos, never in the model context. Today: cloud-environment
  API credentials. Product: a secrets manager; integration tokens encrypted at
  rest, decrypted only inside the worker.
- Untrusted input: job text, alert emails, web pages. The model returns a
  schema-validated decision and nothing else; the validator fails closed.
- Target (P4 `ApiEvaluator`): the model has no network tools, no browser, no send
  capability. In P0 the routine session has a shell and the Gmail connector, so
  the guarantee is *mitigated, not eliminated*: custom network allow-list,
  proxy-injected API credentials, Gmail as the only connector (ADR-007).
- Every external effect passes through code that checks `authorization`
  (today a YAML file, later `entitlements` + `consents`).
- Logs are redacted at write time; bundles shared with an AI contain no names,
  emails, phones, companies, titles or URL paths.

## 6. Application submission — design decisions
- Default **manual**. `assisted` fills the form in a visible browser; the human
  clicks submit. `auto` is bounded by master switch, dated acknowledgement,
  min fit/confidence, per-day and per-week caps, one application per company per
  window, adapter allow-list, blacklist.
- Deterministic adapters, not an LLM-driven browser: a posting can contain
  instructions aimed at an agent.
- Unknown required question, consent box, work-authorisation question, CAPTCHA,
  login wall, changed layout → stop, log, hand to the human with the link. The item becomes
  `failed`, and the next scan email lists it first under "Apply by hand" (ADR-020), as it does any
  `approved` job the runner never submitted.
- **ADR-042 (accepted 2026-11-04):** `auto` submission is also possible for LinkedIn Easy Apply, on
  the owner's machine only. It needs `master_switch`, the adapter's `enabled` flag and `mode: auto`, and a
  dated `linkedin_tos_acknowledgement`; it has its own caps; it draws only on the owner's forwarded
  alerts; its executor is deterministic code, not a model. A LinkedIn warning or challenge page halts the
  run and starts a cooldown. Everything in §6 about the cloud and other users stands.
- **Unchanged by ADR-017 and ADR-042:** the model never drives the browser, and the
  product implication below stands until legal advice says otherwise.
- **Product implication:** do not run server-side auto-submission for paying
  users. It combines ATS terms-of-service exposure, bot detection that harms the
  user's reputation, and liability for wrong answers. Ship `assisted` through a
  browser extension or local agent running on the user's own machine, with a
  per-application consent record. Revisit `auto` only with legal advice.
  Check each ATS's terms on automated submission; I have not verified them.

## 7. Cost model (do this before pricing)
Per active user per month ≈ source API calls + LLM tokens (candidates scored ×
tokens each) + email + hosting. Controls, in order of impact: deterministic
pre-filter before any LLM call (dedupe, blacklist, title/seniority rules) →
small model for triage, escalate only borderline → cached criteria prompt →
per-run token cap enforced in code → `usage_ledger` per tenant. Measure with
your own account for two weeks, then set prices.

## 8. Compliance checklist (before charging anyone)
CVs are personal data under GDPR and the operator is a Portuguese company:
privacy policy, DPA, data-subject export and delete, encryption at rest,
retention limits, sub-processor list (LLM provider, database, email), lawful
basis, breach procedure. Have a lawyer read them; this document is not legal
advice.
