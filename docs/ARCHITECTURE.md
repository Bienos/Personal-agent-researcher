# Architecture

```
            ┌────────────── web/ (React SPA, Vite build → web/dist) ──────────────┐
            │ workspaces · ⌘K hybrid search · ⌘J chat · evidence drawer · export │
            └───────────────────────────────┬─────────────────────────────────────┘
                                            │ /api (JSON; writes need bearer or loopback)
┌───────────────────────────────────────────┴───────────────────────────────────────────┐
│ server/doddy_os/api.py (FastAPI)                                                       │
│   intel/*: analytics · opportunities · doddy · briefing · chat · metrics · evallab ·   │
│            architecture                                                                │
│   search.py: FTS5 bm25 + LSA semantic, fused with RRF                                  │
├────────────────────────────────────────────────────────────────────────────────────────┤
│ worker.py: schedules (adaptive) → jobs.py (SQLite queue: dedupe, lease, retry, cancel) │
│   handlers: paeval_ingest · paeval_history · research · director_plan · briefing ·     │
│             opportunities · metrics · doddy_ingest                                     │
│   research/director.py → research/pipeline.py → connectors/providers.py                │
│                                                     (HN, arXiv, GitHub, Exa)           │
│   llm.py: tiered models, cache, budget, cost log, untrusted wrapping                   │
├────────────────────────────────────────────────────────────────────────────────────────┤
│ store.py: temporal writes → db.py (SQLite WAL)                                         │
│   entities/aliases · observations(valid_from/to) · changes · edges · scores(temporal)  │
│   sources(quality) · documents · feedback · findings · jobs · briefings · audit_log    │
│ fetch.py: polite fetch, ETag/Last-Modified, sha256 fingerprints, raw snapshots         │
└────────────────────────────────────────────────────────────────────────────────────────┘
```

## Data model essentials
- **Entity.** `type:slug` ids: `product:muse`, `company:meta`, `capability:memory`, `failure:hallucinated_action`, `doddy_gap:*`. Aliases support entity resolution.
- **Observation.** `(entity, attribute, key, value, category, status, tier, confidence, source_urls, as_of, valid_from, valid_to)`.
  - The `key` is the stable upstream identity, such as `paeval:fact:<fact_id>` or `paeval:history:<id>`.
  - A changed value closes the old row and inserts a new one, and both actions are logged in `changes`.
- **Evidence categories.** `confirmed_fact`, `independent_observation`, `vendor_claim`, `third_party_report`, `user_experience`, `scientific_finding`, `inference`, `prediction`, `hypothesis`, `unknown`. PAEval tiers map as follows: independent → independent_observation, official → vendor_claim, reported → third_party_report, unresolved → unknown.
- **Scores.** Kept per evaluator on the evaluator's native scale with CI and coverage. Changes are temporal. Scores are never combined.
- **Search.** The `search_fts` FTS5 table is mirrored by `index_doc`. The semantic index is LSA, rebuilt whenever the FTS fingerprint changes.

## Research pipeline (16 steps, adaptive)
The 16 steps are:
1. frame
2. decompose
3. select providers
4. generate queries
5. discover
6. score sources
7. deduplicate (shingle Jaccard)
8. persist sources/documents
9. link entities
10. extract claims
11. classify evidence
12. cross-check
13. synthesise (model, URL-whitelisted)
14. identify gaps
15. formulate follow-ups
16. record metrics

Adaptive depth works like this:
- Discovery rounds continue while new-source gain is at least 0.15, up to 4 rounds.
- A broadened query runs when there are no hits.
- Every stage checkpoints into the job, so a crashed worker resumes.

## Scheduling
`interval = base × (1.5 − yield_ema) / max(0.3, importance)`, clamped. Productive, important schedules run more often.

## Security
- Writes require `DOS_API_TOKEN` as a bearer token, or loopback when no token is set.
- Every write is audited.
- External text is always wrapped as untrusted data before a model sees it.
- Only URLs present in the evidence may appear in synthesised findings.
- The LLM budget is enforced per day.
- Secrets come only from env.
