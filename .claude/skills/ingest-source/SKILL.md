---
name: ingest-source
description: Add a new intelligence source or research provider to DODDY Intelligence OS (connector, provider plugin, schedule, tests) following the temporal-store and evidence rules.
---
# Adding a source

1. **Check permission first.** Confirm the source's terms allow automated access. Prefer official APIs. If credentials are needed, read them from env in `config.py` and disable the provider when the key is absent. Never crash.
2. **Search-style source** (returns items for a query): add a `Provider` subclass in `server/doddy_os/connectors/providers.py` that returns `Item`s, register it in `PROVIDERS`, and reference it from the relevant areas in `research/areas.py`.
3. **Structured dataset** (snapshots of entities and facts): write a connector module like `connectors/paeval.py`:
   - fetch through `fetch.fetch()` (polite, fingerprinted, snapshotted)
   - wrap the work in `start_run`/`finish_run`
   - write only via `store.upsert_entity`, `store.record_observation` (stable `key` = upstream id), `store.add_edge` and `store.index_doc`
   - map upstream confidence to an evidence category
4. **Schedule it.** Add a handler in `worker.py` `HANDLERS` and a default schedule in `DEFAULT_SCHEDULES` with an honest importance value.
5. **Test it.** Add a small fixture under `server/tests/fixtures/<source>/`, then test idempotent re-ingest (no new changes) and one changed value (a history row is closed). Run `.venv/bin/python -m pytest -q tests`.
6. **Record it.** Update `docs/STATE.md` with what is verified.
