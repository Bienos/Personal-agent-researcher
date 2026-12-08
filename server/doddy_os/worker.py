"""Background worker + adaptive scheduler. Runs independently of any Claude
Code session: `python -m doddy_os worker` (Render background worker in prod).

Each loop: (1) enqueue due schedules, (2) claim and run one job, (3) after a
scheduled job finishes, adapt that schedule's interval from its information
yield and strategic importance."""
from __future__ import annotations

import logging
import os
import signal
import sqlite3
import time
import traceback
from datetime import datetime, timedelta, timezone

from . import jobs
from .config import settings
from .connectors import paeval
from .db import connect, dumps, loads, now_iso
from .intel import briefing, doddy, forecast, landscape, metrics, opportunities, voice
from .research import director, monitors, pipeline

log = logging.getLogger("doddy_os.worker")

DEFAULT_SCHEDULES = [
    # id, kind, payload, base_interval_s, min, max, importance, description
    ("paeval-exports", "paeval_ingest", {}, 6 * 3600, 2 * 3600, 48 * 3600, 0.9, "PAEval structured exports (fingerprinted, incremental)"),
    ("paeval-history", "paeval_history", {}, 24 * 3600, 6 * 3600, 7 * 86400, 0.8, "Product history pages (milestones, releases, news)"),
    ("director", "director_plan", {"max_jobs": 4}, 6 * 3600, 3600, 24 * 3600, 0.9, "Research Director: detect gaps, enqueue research"),
    ("briefing", "briefing", {}, 24 * 3600, 24 * 3600, 24 * 3600, 1.0, "Daily executive briefing (Europe/Warsaw)"),
    ("opportunities", "opportunities", {}, 12 * 3600, 6 * 3600, 3 * 86400, 0.7, "Recompute opportunity scores"),
    ("metrics", "metrics", {}, 24 * 3600, 12 * 3600, 3 * 86400, 0.6, "Research-system metrics + improvement proposals"),
    ("doddy-repo", "doddy_ingest", {}, 24 * 3600, 12 * 3600, 7 * 86400, 0.7, "DODDY repository scan (read-only)"),
    ("monitor-provision", "monitor_provision", {}, 24 * 3600, 12 * 3600, 3 * 86400, 0.5, "Create monitors for newly tracked products, repos and feeds"),
    ("consumer-voice", "consumer_analysis", {}, 24 * 3600, 12 * 3600, 3 * 86400, 0.7, "Cluster user complaints and unmet demand; growth vs previous run"),
    ("forecasts", "forecast", {}, 24 * 3600, 12 * 3600, 3 * 86400, 0.6, "Generate base-rate predictions, auto-resolve due ones, score Brier"),
    ("claim-review-sample", "claim_review_sample", {"n": 30}, 7 * 86400, 7 * 86400, 7 * 86400, 0.5,
     "Sample 30 of our extractor's claims into the weekly precision review queue"),
    ("landscape-agent-builders", "landscape_refresh", {"landscape": "agent_builders"}, 7 * 86400, 2 * 86400, 14 * 86400, 0.6,
     "Agent-builder platforms (Viktor and comparables): re-read vendor pages, record what changed"),
]

MONITORS_PER_TICK = 4
MONITOR_LEASE_S = 900  # a monitor's next_run is pushed out while its job is queued, so failures cannot hot-loop


def ensure_schedules(conn: sqlite3.Connection) -> None:
    for sid, kind, payload, base, mn, mx, imp, desc in DEFAULT_SCHEDULES:
        conn.execute("""INSERT OR IGNORE INTO schedules(id,job_kind,payload,base_interval_s,interval_s,min_interval_s,max_interval_s,
                        importance,next_run_at,description) VALUES(?,?,?,?,?,?,?,?,?,?)""",
                     (sid, kind, dumps(payload), base, base, mn, mx, imp, now_iso(), desc))


BOOTSTRAP_PRIORITY = 100  # above every schedule (40 + 40 * importance <= 80)


def bootstrap_empty_store(conn: sqlite3.Connection) -> dict | None:
    """A fresh deployment holds no PAEval data yet, and most schedules read it: queue the PAEval
    ingest ahead of them. Does nothing once PAEval has been read; a failed read is retried on the
    next start (and by its own schedule)."""
    if conn.execute("SELECT 1 FROM meta WHERE key='paeval_as_of'").fetchone():
        return None
    return jobs.enqueue(conn, "paeval_ingest", {}, priority=BOOTSTRAP_PRIORITY, dedupe_key="bootstrap:paeval",
                        requested_by="bootstrap")


def tick_schedules(conn: sqlite3.Connection) -> list[int]:
    out = []
    for s in conn.execute("SELECT * FROM schedules WHERE enabled=1 AND next_run_at <= ?", (now_iso(),)).fetchall():
        r = jobs.enqueue(conn, s["job_kind"], {**loads(s["payload"], {}), "_schedule": s["id"]}, priority=int(40 + 40 * s["importance"]),
                         dedupe_key=f"sched:{s['id']}", requested_by=f"schedule:{s['id']}")
        nxt = (datetime.now(timezone.utc) + timedelta(seconds=s["interval_s"])).replace(microsecond=0).isoformat()
        conn.execute("UPDATE schedules SET next_run_at=?, last_run_at=?, last_job_id=? WHERE id=?", (nxt, now_iso(), r["id"], s["id"]))
        out.append(r["id"])
    return out


def tick_monitors(conn: sqlite3.Connection, limit: int = MONITORS_PER_TICK) -> list[int]:
    """Enqueue due monitors as independent, deduplicated jobs. run_monitor sets the real next_run."""
    out = []
    lease = (datetime.now(timezone.utc) + timedelta(seconds=MONITOR_LEASE_S)).replace(microsecond=0).isoformat()
    for m in monitors.due(conn, limit=limit):
        r = jobs.enqueue(conn, "monitor", {"monitor_id": m["id"]}, priority=45, dedupe_key=f"monitor:{m['id']}", requested_by="monitor")
        conn.execute("UPDATE monitors SET next_run=? WHERE id=?", (lease, m["id"]))
        out.append(r["id"])
    return out


def adapt(conn: sqlite3.Connection, schedule_id: str, yield_value: float) -> None:
    s = conn.execute("SELECT * FROM schedules WHERE id=?", (schedule_id,)).fetchone()
    if not s:
        return
    ema = round(0.7 * s["yield_ema"] + 0.3 * max(0.0, min(1.0, yield_value)), 4)
    interval = s["base_interval_s"] * (1.5 - ema) / max(0.3, s["importance"])
    interval = int(max(s["min_interval_s"], min(s["max_interval_s"], interval)))
    conn.execute("UPDATE schedules SET yield_ema=?, interval_s=? WHERE id=?", (ema, interval, schedule_id))


# --------------------------------------------------------------------------- handlers
def h_paeval_ingest(conn, job, save):
    st = paeval.ingest(conn, force=bool(job["payload"].get("force")))
    f = st.get("facts", {})
    changed = (f.get("added", 0) + f.get("changed", 0) + f.get("removed", 0)) if not st.get("baseline") else 0
    return st, min(1.0, changed / 20)


def h_paeval_history(conn, job, save):
    st = paeval.ingest_history(conn, job["payload"].get("product_ids"), job["checkpoint"], on_progress=lambda cp: _save_or_cancel(save, cp))
    return st, min(1.0, st["events_new"] / 10) if not st.get("baseline") else 0.5


def h_research(conn, job, save):
    res = pipeline.run(conn, job["payload"]["question_id"], job["payload"], job["checkpoint"], save, job["id"])
    return res, res["metrics"]["information_gain"]


def h_director(conn, job, save):
    return director.plan(conn, job["payload"].get("max_jobs", 4), requested_by="director"), 0.5


def h_briefing(conn, job, save):
    b = briefing.build(conn, job["payload"].get("date"))
    return {"date": b["date"], "counts": b["headline_counts"], "summary_mode": b["summary_mode"]}, 0.5


def h_opportunities(conn, job, save):
    return opportunities.generate(conn), 0.5


def h_metrics(conn, job, save):
    m = metrics.compute(conn)
    return {"metrics": m, "proposals": metrics.propose(conn, m)}, 0.5


def h_doddy(conn, job, save):
    """doddy_ingest / doddy_scan: read-only repo scan → snapshot (+diff, verification, maturity) → engineering proposals."""
    from .intel import proposals
    p = job["payload"]
    r = doddy.ingest_inventory(conn, force_snapshot=bool(p.get("force")))
    if p.get("proposals", True) and r.get("ok"):
        r["proposals"] = proposals.generate(conn, actor=f"job:{job['id']}")
    return r, (0.6 if (r.get("snapshot") or {}).get("inserted") else 0.2)


class PermanentJobError(Exception):
    """A failure that retrying cannot fix (bad payload, deleted target): fail the job without retries."""


def h_monitor(conn, job, save):
    mid = job["payload"].get("monitor_id")
    if not mid or not conn.execute("SELECT 1 FROM monitors WHERE id=?", (mid,)).fetchone():
        raise PermanentJobError(f"unknown monitor {mid!r}")
    r = monitors.run_monitor(conn, mid)
    if r.get("status") == "error":
        return r, 0.0  # recorded on the monitor (backoff / auto-disable); the job itself succeeded
    return r, (r["new"] / r["items"]) if r.get("items") else 0.0


def h_monitor_provision(conn, job, save):
    return monitors.ensure_monitors(conn), 0.3


def h_consumer(conn, job, save):
    r = voice.analyse(conn)
    return r, 0.5


def h_forecast(conn, job, save):
    resolved = forecast.resolve_due(conn)
    made = forecast.generate(conn)
    return {"generated": made, "resolved": resolved, "accuracy": forecast.accuracy(conn)}, 0.4


def h_claim_review(conn, job, save):
    from .research import review
    r = review.sample(conn, int(job["payload"].get("n", 30)), job["payload"].get("extractor"))
    return r, 0.3


def h_landscape(conn, job, save):
    def beat():
        if not save(None):
            raise InterruptedError("cancelled")
    r = landscape.refresh(conn, job["payload"].get("landscape", "agent_builders"), only=job["payload"].get("only"), heartbeat=beat)
    return r, min(1.0, (r["changed"] + r["added"]) / max(1.0, r["companies"] * 3.0))


HANDLERS = {"paeval_ingest": h_paeval_ingest, "paeval_history": h_paeval_history, "research": h_research,
            "director_plan": h_director, "briefing": h_briefing, "opportunities": h_opportunities, "metrics": h_metrics,
            "doddy_ingest": h_doddy, "doddy_scan": h_doddy, "monitor": h_monitor, "monitor_provision": h_monitor_provision,
            "consumer_analysis": h_consumer, "forecast": h_forecast,
            "landscape_refresh": h_landscape, "claim_review_sample": h_claim_review}


def _save_or_cancel(save, cp):
    if not save(cp):
        raise InterruptedError("cancelled")


def run_one(conn: sqlite3.Connection, worker_id: str = "worker") -> dict | None:
    job = jobs.claim(conn, worker_id)
    if not job:
        return None
    owner = (job["worker_id"], job["attempts"])  # every write below is conditional on still holding this claim
    handler = HANDLERS.get(job["kind"])
    if not handler:
        return {"id": job["id"], "status": jobs.fail(conn, job["id"], f"unknown job kind {job['kind']}", retryable=False, owner=owner)}

    def save(cp: dict | None) -> bool:
        """Checkpoint (or, with None, only extend the lease). False = cancellation requested; LeaseLost = taken over."""
        return jobs.heartbeat(conn, job["id"], cp, owner=owner)

    t0 = time.monotonic()
    try:
        result, yld = handler(conn, job, save)
        cost = conn.execute("SELECT COALESCE(SUM(cost_usd),0) FROM llm_calls WHERE job_id=?", (job["id"],)).fetchone()[0]
        if not jobs.complete(conn, job["id"], {**(result if isinstance(result, dict) else {"result": result}),
                                               "_duration_s": round(time.monotonic() - t0, 2)}, cost_usd=cost, owner=owner):
            return {"id": job["id"], "status": "lease_lost"}
        if job["payload"].get("_schedule"):
            adapt(conn, job["payload"]["_schedule"], yld)
        return {"id": job["id"], "status": "succeeded"}
    except jobs.LeaseLost:
        log.warning("job %s: lease lost by %s; stopped without writing", job["id"], worker_id)
        return {"id": job["id"], "status": "lease_lost"}
    except InterruptedError:
        return {"id": job["id"], "status": "cancelled" if jobs.mark_cancelled(conn, job["id"], owner=owner) else "lease_lost"}
    except PermanentJobError as e:
        log.warning("job %s failed permanently: %s", job["id"], e)
        return {"id": job["id"], "status": jobs.fail(conn, job["id"], f"PermanentJobError: {e}", retryable=False, owner=owner)}
    except Exception as e:  # noqa: BLE001 — every failure is recorded and retried with backoff
        log.error("job %s failed: %s", job["id"], traceback.format_exc())
        st = jobs.fail(conn, job["id"], f"{type(e).__name__}: {e}", owner=owner)
        return {"id": job["id"], "status": st}


_stop = False


def main(poll_s: float = 5.0) -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    conn = connect()
    ensure_schedules(conn)
    if (b := bootstrap_empty_store(conn)) and not b["deduped"]:
        log.info("empty store: PAEval ingest queued first (job %s)", b["id"])
    try:
        monitors.ensure_monitors(conn)
    except Exception:  # provisioning is retried daily by the monitor-provision schedule
        log.exception("monitor provisioning failed")
    wid = f"worker-{os.getpid()}"

    def _sig(*_):
        global _stop
        _stop = True
    import threading
    if threading.current_thread() is threading.main_thread():  # in-process (API thread) mode has no signal handlers
        signal.signal(signal.SIGTERM, _sig)
        signal.signal(signal.SIGINT, _sig)
    log.info("worker %s started; db=%s tz=%s", wid, settings.db_path, settings.timezone)
    while not _stop:
        try:
            tick_schedules(conn)
            tick_monitors(conn)
            r = run_one(conn, wid)
        except Exception:  # a broken handler must not kill the loop; the job itself records its failure
            log.exception("worker loop error")
            time.sleep(poll_s)
            continue
        if r:
            log.info("job %s → %s", r["id"], r["status"])
        else:
            time.sleep(poll_s)
    log.info("worker stopped")
