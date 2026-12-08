# Architecture

```
            ┌──────────────── web/ (React SPA, Vite build → web/dist) ─────────────────┐
            │ 21 workspaces · founder questions · ⌘K hybrid search · ⌘J chat · drawers │
            │ token dialog on 401 · http(s)-only links · CSP: script-src 'self'         │
            └──────────────────────────────────┬────────────────────────────────────────┘
                                               │ /api (JSON). With DOS_API_TOKEN: every /api call
                                               │ needs the bearer token; without it, writes are loopback-only
┌──────────────────────────────────────────────┴────────────────────────────────────────────┐
│ api.py (FastAPI, guard middleware + security headers)                                      │
│   api_research.py  claims · contradictions · monitors · providers · question trees ·       │
│                    forecasts · consumer clusters · founder questions · approve/reject      │
│   api_engineering.py  DODDY engineering intelligence · evaluation lab v2 · proposals      │
│   intel/landscape.py  comparison landscapes (agent builders) from quoted vendor pages     │
│   intel/*  analytics · opportunities · briefing · chat · metrics · forecast · voice ·      │
│            founder · doddy · evallab · evaltasks · engineering · arch_compare · proposals │
│   search.py  FTS5 bm25 + LSA semantic, fused with RRF                                      │
├────────────────────────────────────────────────────────────────────────────────────────────┤
│ worker.py  schedules (adaptive) + monitors (leased) → jobs.py (SQLite queue: dedupe, lease,│
│            retry, cancel, attempt cap, PermanentJobError)                                  │
│   research/director.py (VOI) → research/pipeline.py (micro-agents) → connectors/providers │
│   research/monitors.py  vendor feeds · App Store · HN mentions · GitHub · packages ·       │
│                         science (relevance-gated) · consumer voice                         │
│   research/extract.py (rule:v6 claims) · verify.py (corroboration, primary, contradictions)│
│   llm.py  tiered models, cache, budget, cost log, untrusted() wrapping                     │
├────────────────────────────────────────────────────────────────────────────────────────────┤
│ store.py temporal writes → db.py (SQLite WAL, versioned migrations, FK-checked rebuilds)    │
│ fetch.py SSRF-guarded fetch (public IPs only, re-checked redirects, 10 MB cap), ETags,     │
│          raw snapshots · embed.py model2vec (potion-base-32M), deterministic fallback      │
└────────────────────────────────────────────────────────────────────────────────────────────┘
```

## Data model essentials
- **Entity.** `type:slug` ids (`product:muse`, `company:meta`, `capability:memory`, `doddy_gap:*`) with aliases for resolution.
- **Observation.** `(entity, attribute, key, value, category, status, tier, source_urls, as_of, valid_from, valid_to)`. A changed value closes the old row and inserts a new one; both are logged in `changes`. History is never overwritten.
- **Evidence categories.** `confirmed_fact`, `independent_observation`, `vendor_claim`, `third_party_report`, `user_experience`, `scientific_finding`, `inference`, `prediction`, `hypothesis`, `unknown`.
- **Scores.** Per evaluator, on the evaluator's native scale with CI and coverage. Never combined.
- **Claims.** Sentence-level assertions extracted from documents: `(text, claim_type, polarity, entity_id, domain, numbers, category, source_url, is_primary, verification, corroborations, extracted_by)`.
  - Ids are `AUTOINCREMENT` and never reissued.
  - A re-extraction refreshes a claim's derived fields and keeps its id, `created_at` and verification history.
  - Claims an extractor no longer produces move to `claims_archive` (the row is kept). Findings that cite them get a `stale_reason`.
- **Findings** cite their claim by `claim_id`. `contradicts` lists the claim ids of open contradictions.
- **Contradictions.** `numeric`, `status`, `claim_vs_experience` or `temporal_supersession`.
  - Human review (resolved or dismissed) is history: it survives rebuilds.
  - Different price tiers and dated status changes are not contradictions.

## Research engine (ADR 0006)
1. **Director** (`director.py`). It detects gaps:
   - untracked products
   - DODDY capability gaps
   - stale or uncertain areas
   - open contradictions
   - growing complaint clusters
   - standing areas

   It scores each by value of information: `VOI = importance × uncertainty × weight × (1+emerging) × (1+contradictions) × (0.6+0.8×area_yield)`. The top questions are enqueued.
   - Model-proposed follow-ups are stored with `needs_approval=1` and never run until a person approves them (`POST /api/research/questions/{id}/approve`).
   - Answered questions reopen only when their gap is detected again after 14 days, at reduced priority.
Providers that need credentials report a key state. Exa is on with `EXA_API_KEY`, or after `check-providers` saw a proxy-injected network secret work. HTTP 401 or 402 means no key, and the app never pays.

2. **Pipeline** (`pipeline.py`). Its steps:
   - formulate queries
   - retrieve internal knowledge first
   - gaps and hypotheses
   - role-based micro-agents (primary hunter, skeptic, news scout, …) fan out over providers in parallel rounds, which stop when the round gain drops below a threshold
   - relevance gate
   - dedupe (in-run shingles plus corpus MinHash LSH)
   - collect, then extract claims
   - corroborate, find contradictions, verify against primary sources
   - synthesis (model, URL-whitelisted; deterministic without a model)
   - findings, then follow-ups

   Every stage checkpoints, so a crashed run resumes. Verification covers all claims from the run's documents, not only newly inserted ones.
   - `information_gain` is the number of new, relevant, non-duplicate sources per raw provider result.
   - `discovery_novelty` is the raw new-URL ratio before filtering.
   - **Finding confidence** (`finding_confidence`) is a base for how the claim was checked (`primary_confirmed` 0.65, `corroborated` 0.6, `primary` 0.55, `unverified` 0.45, `contradicted` 0.3) plus 0.08 per agreeing independent domain (at most 3 steps, capped at 0.9). A vendor describing itself is one interested source, so independent agreement outranks it. An open contradiction is not outvoted. These are ranking weights, not probabilities.
3. **Monitors** (`monitors.py`). One durable monitor per (kind, target), with adaptive intervals (yield EMA), backoff, and auto-disable after 3 permanent failures.
   - Vendor-feed posts are attributed to the product only when they name it, otherwise to its maker.
   - Science results must be about agents/assistants and semantically close to the topic.
4. **Verification** (`verify.py`). Corroboration counts distinct independent registrable domains for the same entity, type and polarity at similarity ≥ 0.72. These do not count:
   - near-identical text (≥ 0.95: syndication)
   - syndication hosts
   - two of the subject's own sites
   - PAEval versus PAEval

   Counts are recomputed idempotently. Primary verification requires the vendor sentence's own type and polarity to match, plus every number in the claim.
5. **Claim extraction** (`extract.py`, `rule:v6`). Precision-first rules, for example:
   - pricing needs a price context
   - user voice cannot launch, fund or partner, or report research
   - questions are not complaints
   - hypotheticals are not incidents
   - papers yield results and limitations only; what the authors introduce ("we propose …", "we present …") is not a result
   - integration objects ("works with X") are not subjects
   - off-topic gripes are dropped
   - legal and pre-release disclaimers on vendor pages are dropped

   `rebuild` re-derives claims after a rule change and archives (never deletes) only claims from documents it examined; a document whose evidence kind cannot be told is left as it is.

   The subject is chosen by: research subject, then earliest mention, then a product before its maker, then the longest alias. An ambiguous domain owner is never guessed.

## Prediction (ADR 0007)
`intel/forecast.py` runs statistical rules (origin `rule:forecast`) with machine-checkable resolution rules:
- **`cadence:v2`.** Gamma-Poisson on distinct event-days with an empirical-Bayes prior (pooled rate). Needs ≥4 event-days and a ≥60-day window.
- **`adoption:v1`.** Share of major products that already document a domain.
- **`momentum:v1`.** Log-linear trend.

There is one open prediction per (entity, method, target). Resolution only uses data recorded after the prediction was made. Brier score and calibration are reported per method, never blended.

## Comparison landscapes (ADR 0008)
`intel/landscape.py` + `server/seed/<landscape>.json`. Each company's listed pages are fetched (SSRF guard, robots.txt honoured) and split into sentences. Each dimension's precision-first pattern picks the quotes, stored as `vendor_claim` observations keyed `<landscape>:<dimension>` (history on change).
- No match means "not stated on the pages checked" (`unknown`).
- Testimonials are a flagged fallback.
- Prices count only on plan lines.
- Companies are `platform` entities, so PAEval product views are unaffected.
- Refreshed weekly by the `landscape-agent-builders` schedule.

## Consumer intelligence
`intel/voice.py` clusters complaint and demand claims: model2vec embeddings, agglomerative clustering (cosine, average linkage), c-TF-IDF labels, failure-mode tags and DODDY relevance. Snapshots are stored per run; growth is matched on member overlap.

## Scheduling
`interval = base × (1.5 − yield_ema) / max(0.3, importance)`, clamped. Monitors are leased (900 s) when enqueued, so a tick never double-enqueues.

Jobs are leased for 5 minutes. A claim is identified by (worker id, attempt). Every later write (heartbeat, checkpoint, complete, fail, cancel) is conditional on that claim still holding the job. A worker whose lease expired and whose job was recovered by another worker gets `LeaseLost` and stops without writing. Long stages extend the lease without writing a half-finished checkpoint.

## Security model (ADR 0007)
- **Access.** With `DOS_API_TOKEN` set, every `/api/*` call except `/api/health` needs `Authorization: Bearer <token>` (constant-time compare). `DOS_PUBLIC_READ=1` re-opens reads. `/api/health` is only a yes/no on the model key; why a model call failed is in `/api/model/status`, behind the token. Without a token, writes and model-spending chat accept loopback clients only, and `serve` binds 127.0.0.1 (`DOS_HOST` overrides).
- **Headers.** CSP `script-src 'self'` with no inline script (the theme bootstrap is `/theme-init.js`), `nosniff`, `Referrer-Policy: no-referrer`, `X-Frame-Options: DENY`.
- **Outbound.** `fetch.check_url` allows only http(s) to public IPs and checks again on every redirect. The streamed body is capped at 10 MB. Feed discovery stays on the vendor's registrable domain.
- **Untrusted content.** External text, question text and titles are wrapped by `llm.untrusted()`. It strips case-variant wrapper tags and sanitises the label. Synthesised findings may only cite URLs present in the evidence.
- **Stored links.** `upsert_source` rejects non-http(s) URLs, and the UI renders links through `safeHref`.
- **Privacy.** Public authors are pseudonymised with HMAC (`DOS_PSEUDONYM_KEY`, or a random key stored next to the DB). Private DODDY data never enters the market store.
- **Audit and limits.** Every write is audited, including bookmarks, views and question approvals. Query limits are bounded. Guarded proposals need `human_confirmed` (409 otherwise).
