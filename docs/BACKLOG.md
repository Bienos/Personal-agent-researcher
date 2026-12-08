# Backlog

Ordered by value. Pick the first unblocked item. Move it to `docs/STATE.md` only once a test or the browser shows it working.

## Next (unblocked)
1. **Finding confidence order.** Independent corroboration (≥2 domains) should outrank a vendor's own statement (`pipeline.CONF`). Add a test that a corroborated third-party claim ranks above an uncorroborated vendor claim.
2. **Job ownership.** `jobs.heartbeat` and `jobs.complete` should check `worker_id`, so a worker whose lease expired cannot overwrite a re-claimed job. Heartbeat during long collect/extract stages.
3. **Briefing history table.** Previous versions are kept inside `content.previous_versions` (last 5). A proper `briefing_versions` table needs a migration; coordinate the migration number.
4. **Claim precision review loop.** Sample 30 live `rule:v4` claims per week into a review queue (UI: accept / wrong type / wrong entity). Track precision per extractor version as a metric, and gate future extractor changes on it.
5. **Cache-hit reuse.** On a provider cache hit, re-surface the cached result URLs from `provider_queries.result_urls` as previously known items. Today they are only counted.
6. **Scenario simulation and experiments.** The pages exist (strategy studio, decision journal). Add e2e flows that create a scenario and an experiment and see them persist.
7. **Science monitor tuning.** `SCIENCE_MIN_SIM` = 0.35 is a first guess. Measure the kept and dropped counts that monitor runs report (`off_topic_dropped`) and adjust from data.

## Needs a person
- **Baseline DODDY in the evaluation lab (needs a person to run it).** No DODDY run is recorded, so every DODDY lab metric is empty and the proposals' success metrics have no baseline.
  - Run the tasks on a device and record them, either with the "Record a run" form or with an executor through `evallab.run_suite(..., authorised=True)`.
  - Start with `doddy_core` and `reliability`.
  - Sensitive tasks need a controlled (mocks-only) executor.
- **Model key.** Set `ANTHROPIC_API_KEY` as an environment variable in the environment settings. This enables synthesis, model extraction (quote-backed), briefings and grounded chat. Then structurally isolate extraction prompts (a tool-less call with a strict JSON schema), closing the remaining part of security finding 5.
- **Exa key** (declined this session). Wider web discovery.
- **App Store access** from a network where the iTunes endpoints are allowed.
- **Deployment.** Set `DOS_API_TOKEN` (and `DOS_PSEUDONYM_KEY`) before exposing the server. `DOS_HOST=0.0.0.0` is only needed behind a proxy.

## Later
- Reddit / Play Store via official, terms-compliant APIs if access is granted.
- Calibration-driven method retirement: after ≥20 resolved predictions per method, retire methods whose Brier score is worse than climatology.
- Multi-tenant views (if more than one founder uses the instance).
