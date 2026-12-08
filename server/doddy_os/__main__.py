"""CLI: python -m doddy_os <command>

  init [--seed DIR]   migrate, seed eval tasks + schedules, ingest PAEval (live, or from DIR), DODDY inventory, opportunities
  ingest [--seed DIR] PAEval exports only
  history [ids...]    crawl PAEval product-history pages
  worker              run the background worker (scheduler + job runner)
  run-jobs [N] [--monitors]  run up to N queued jobs (optionally enqueue due monitors first), then exit
  plan                run the Research Director once
  briefing [DATE]     build the daily briefing
  rebuild-claims      re-derive rule claims from stored documents (non-destructive: ids kept, superseded claims archived)
  serve               run the API + web app (uvicorn). Binds 127.0.0.1 unless DOS_API_TOKEN is set
                      (then 0.0.0.0); DOS_HOST overrides.
"""
from __future__ import annotations

import json
import sys

from .config import settings
from .db import connect


def main(argv: list[str]) -> None:
    if not argv:
        print(__doc__)
        return
    cmd, rest = argv[0], argv[1:]
    seed = rest[rest.index("--seed") + 1] if "--seed" in rest else None
    conn = connect()
    if cmd == "init":
        from .connectors import paeval
        from .intel import doddy, evallab, opportunities
        from .worker import ensure_schedules
        evallab.seed(conn)
        ensure_schedules(conn)
        print("paeval:", json.dumps(paeval.ingest(conn, local_dir=seed, force=True), default=str)[:600])
        print("doddy:", doddy.ingest_inventory(conn))
        print("opportunities:", opportunities.generate(conn))
    elif cmd == "ingest":
        from .connectors import paeval
        print(json.dumps(paeval.ingest(conn, local_dir=seed, force="--force" in rest), indent=1, default=str))
    elif cmd == "history":
        from .connectors import paeval
        ids = [a for a in rest if not a.startswith("--")] or None
        print(paeval.ingest_history(conn, ids))
    elif cmd == "worker":
        from .worker import main as wmain
        wmain()
    elif cmd == "run-jobs":
        from .worker import ensure_schedules, run_one, tick_monitors, tick_schedules
        ensure_schedules(conn)
        n = int(next((a for a in rest if a.isdigit()), 10))
        tick_schedules(conn)
        if "--monitors" in rest:
            tick_monitors(conn, limit=n)
        for _ in range(n):
            r = run_one(conn, "cli")
            if not r:
                break
            print(r)
    elif cmd == "plan":
        from .research import director
        print(json.dumps(director.plan(conn), indent=1))
    elif cmd == "briefing":
        from .intel import briefing
        print(json.dumps(briefing.build(conn, rest[0] if rest else None)["headline_counts"], indent=1))
    elif cmd == "check-providers":
        from .connectors.providers import check_providers
        print(json.dumps(check_providers(conn), indent=1))
    elif cmd == "rebuild-claims":
        from .research import extract
        print(json.dumps(extract.rebuild(conn), indent=1))
    elif cmd == "serve":
        import uvicorn
        import os
        # without a token every read is open, so only listen on loopback unless explicitly told otherwise
        host = os.environ.get("DOS_HOST") or ("0.0.0.0" if settings.api_token else "127.0.0.1")
        if host not in ("127.0.0.1", "localhost", "::1") and not settings.api_token:
            print("warning: serving on a non-loopback address without DOS_API_TOKEN: all reads are public", file=sys.stderr)
        uvicorn.run("doddy_os.api:app", host=host, port=int(os.environ.get("PORT", "8000")))
    else:
        print(__doc__)
    _ = settings


if __name__ == "__main__":
    main(sys.argv[1:])
