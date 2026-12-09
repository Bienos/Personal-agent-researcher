# ADR 0009: Hosting on Render (one Docker service with a disk)

Status: accepted (2026-12-08)

## Context
The founder asked for a deployment that is cheap for now and done properly. The store is SQLite with FTS5 plus raw pages on local disk. The worker is a long-running scheduler. Vercel functions keep no disk between calls, so they do not fit without a port to Postgres and queues (see `docs/BACKLOG.md` history).

## Decision
- **One Render web service** built from the `Dockerfile` runs the API, the web app and the worker in one process (`DOS_INPROCESS_WORKER=1`). A Render disk attaches to one service only, and the store lives on that disk.
- **Docker, not the native Python runtime.**
  - The server finds its seed files relative to the repository root, so the image runs from the source tree (`pip install -e`). A plain `pip install ./server` would have lost the seeds.
  - The same image is built and run locally under Render's limits before it ships.
  - Base images come from the ECR Public mirror of the Docker official images, which avoids Docker Hub pull limits.
- **The embedding model is part of the image.** It is loaded with `force_download=False`; model2vec otherwise downloads it again on every start. A restart needs no network (verified with `--network none`).
- **The store** sits on a 5 GB disk at `/var/data`. Raw pages grow with every read. Render snapshots the disk daily and keeps snapshots for 7 days. A disk can be grown later but never shrunk.
- **Plan `starter` (0.5 CPU, 512 MB), chosen from measurements** of this image, run with `--memory 512m --cpus 0.5`:
  - The server settles near 340 MB. Over the first 77 jobs on a fresh disk, the container's memory maximum was 442 MiB of 512, with no limit hits and no failed job. The embedding model accounts for about 180 MB.
  - The heavy jobs (search index, complaint clustering, opportunities, briefing, metrics, forecasts, director) were run against a copy of the development store, about 1,400 documents. They peaked at 399 MB.
  - Storing the model in float16 was tried and rejected. The vectors matched (cosine 0.99999988), but model2vec's Rust encoder makes a float32 copy on first use, so memory went up, not down.
  - If Render's memory graph runs high as the corpus grows, change `plan` to `standard` (1 CPU, 2 GB). The disk and the data stay.
  - An out-of-memory restart loses no data: SQLite is crash-safe, and an interrupted job is retried once its lease expires.
- **A fresh store bootstraps itself.** The worker queues a PAEval ingest at priority 100, ahead of every schedule (`worker.bootstrap_empty_store`). It does nothing once PAEval has been read.
- **Access.**
  - Every `/api` route except `/api/health` requires `DOS_API_TOKEN`, which Render generates. The web app asks for it once and keeps it in the browser.
  - `DOS_PSEUDONYM_KEY` is generated too.
  - Model, Exa and GitHub keys are declared `sync: false`. They are entered on the service's Environment page and never stored in the repository.
- **Deploys.**
  - The blueprint tracks branch `claude/doddy-intelligence-os-rwiasg`. A push that changes something the image contains redeploys; the build filter below skips the rest.
  - A service with a disk has no zero-downtime deploys: the old instance stops before the new one starts. Measured on 2026-12-08: the gap (502 from the front door) was about 1 minute, 2.5 minutes and 1.7 minutes for three deploys.
  - `buildFilter.ignoredPaths` (`docs/**`, `server/tests/**`, `web/e2e/**`, `.claude/**`, `CLAUDE.md`) keeps a push that changes nothing in the image from redeploying and costing that gap. `docs` and `server/tests` are already in `.dockerignore`. A job interrupted that way is retried after its lease expires.

## Consequences
- Data recorded in the development sandbox is not copied over. The hosted store builds its own history from public sources, starting on its first day.
- Cost at Render's published prices on 2026-12-08: $7 a month for the instance plus 5 × $0.25 for the disk, $8.25 a month, plus build pipeline minutes. Model spend is separate and capped per day by `DOS_DAILY_LLM_BUDGET_USD` (5, the app default).
- The hosted instance has no DODDY clone. The DODDY page shows the analyst inventory with "automated repository scan unavailable", and the scan no longer fails in that case (`test_inventory_is_stored_when_the_doddy_clone_is_absent`).
- With half a CPU, the first round of jobs on a fresh store takes longer than in development. Page reads stay fast because they are single SQLite queries.
