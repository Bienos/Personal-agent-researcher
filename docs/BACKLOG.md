# Backlog

Ordered by value. Pick the first unblocked item. Move it to `docs/STATE.md` only once a test or the browser shows it working.

## Next (unblocked)
1. **Cite the source of the six agent builders not matched on a "Found via" page (analyst decision).** Tasklet, Dust, Gemini Enterprise, Remy, OpenClaw and Relay.app are not matched as written on any readable "Found via" page (thectoclub.com answers 403). Gemini Enterprise does appear on hostinger.com, but only inside "Gemini Enterprise Agent Platform", which is kept as a near miss. The analyst should add the search results or articles they came from to `discovered_via`, or record that they were added directly. This is a choice about where the list came from, so it is left to a person.
2. **Platform mentions in research (low value for now).** On 2026-12-08, only 1 of the 1,407 documents in the corpus named any of the 13 new platforms: a Hacker News comment listing Microsoft's Copilot Studio and Agent Builder among M365 Copilot features. (An earlier count of 2 was wrong.) Lindy and OpenClaw are already linked as products. Revisit once research covers agent builders. Alias ambiguity still needs handling: "Dust" and "Relay" are common words, and "Viktor" and "Remy" are first names.

3. **Data quality: measure and raise the precision of extracted claims** (see "Data quality snapshot" in `docs/STATE.md`).
   - Run primary-source verification live on a sample once, so finding confidence rests on more than source type (it has never run against real pages).
   - Compare `rule:v6` with model extraction on the same documents, now that a key exists on the live service, using the reviewed sample as the yardstick. Reviewed verdicts come from a person (see below).

## Needs a person
- **Check the science gate labels (optional).** `server/tests/fixtures/science_gate_sample.json` holds 160 papers labelled by the assistant (R, N or unsure). The gate was tuned on them. A person's corrections would make the tuning test stronger.
- **Review this week's claim sample.** Research Ops → Claim review holds 30 sampled `rule:v5` claims (2026-W50). The extractor gate needs at least 30 human verdicts before an extractor's precision means anything. Precision is kept per version, so these 30 count for `rule:v5` only; `rule:v6` starts with no reviews. Verdicts must come from a person, so the system does not fill them in.
- **Baseline DODDY in the evaluation lab (needs a person to run it).** No DODDY run is recorded, so every DODDY lab metric is empty and the proposals' success metrics have no baseline.
  - Run the tasks on a device and record them, either with the "Record a run" form or with an executor through `evallab.run_suite(..., authorised=True)`.
  - Start with `doddy_core` and `reliability`.
  - Sensitive tasks need a controlled (mocks-only) executor.
- **Model key (added by the user, not yet verified).** On 2026-12-08 the user added `ANTHROPIC_API_KEY` to the Default cloud environment's variables. Anthropic keys can only go in an environment variable there (network secrets are never sent to api.anthropic.com), and a new session picks it up; the session that added it cannot see it. In the next session: confirm `/api/health` shows `llm: true`, run one research job and one chat question, and check `llm_calls` (cost, `ok`) before relying on model output. The daily spend cap is `DOS_DAILY_LLM_BUDGET_USD` (default $5). Extraction prompts are already isolated (system-prompt task, schema-only reply, whole-sentence storage; see STATE). The first real extraction call also checks that `output_config.format` works together with `effort`; if the API rejects it, drop `effort` for that call.
- **Exa key** (the user will provide it). Save it as a network secret for `api.exa.ai` with header `x-api-key` (or set `EXA_API_KEY`), then run `python -m doddy_os check-providers`.
- **App Store access** from a network where the iTunes endpoints are allowed.
- **Check the model on the live service (needs the user's token; the service is live, ADR 0009).** The user set `ANTHROPIC_API_KEY` on the Render service on 2026-12-08, and `/api/health` then showed `llm: true` with the worker running and no errors. No model call has been checked yet, because reading the app's data needs `DOS_API_TOKEN`, which is not read into the session. The sidebar now shows the model's state ("Model: working", "key set, not tried yet", "last call failed" with the reason in Research Operations → Metrics), so the first question asked in the app also settles this. Next: in the app, ask one chat question in Polish and one in English (each should answer in its own language, in short plain paragraphs, without the "deterministic" label), run one research job, and check `llm_calls` (cost, `ok`). Then watch the service's memory graph; if it runs high as the corpus grows, change `plan` to `standard` in `render.yaml`. `EXA_API_KEY` is still unset. Cost at Render's published prices on 2026-12-08: $7 a month for the instance plus $1.25 for the 5 GB disk, plus build minutes, plus model spend (capped at $5 a day).

## Later
- Reddit / Play Store via official, terms-compliant APIs if access is granted.
- Calibration-driven method retirement: after ≥20 resolved predictions per method, retire methods whose Brier score is worse than climatology.
- Multi-tenant views (if more than one founder uses the instance).
