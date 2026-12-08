"""Durable job queue on SQLite: dedupe, priorities, leases, retries with
exponential backoff, checkpoints, cancellation and an event log.

Deliberately not Celery/Redis: one process type, one database, and the
workload (tens to thousands of jobs per day) is far below SQLite's limits.
See ADR-0004."""
from __future__ import annotations

import sqlite3
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from .db import dumps, loads, now_iso, rows

LEASE_S = 300


def _ts(dt: datetime) -> str:
    return dt.replace(microsecond=0).isoformat()


def enqueue(conn: sqlite3.Connection, kind: str, payload: dict | None = None, *, priority: int = 50,
            dedupe_key: str | None = None, max_attempts: int = 3, run_after: str | None = None,
            requested_by: str = "system", parent_id: int | None = None) -> dict:
    """Returns {'id':..., 'deduped': bool}. An active job with the same dedupe_key is reused."""
    if dedupe_key:
        r = conn.execute("SELECT id FROM jobs WHERE dedupe_key=? AND status IN ('queued','running')", (dedupe_key,)).fetchone()
        if r:
            return {"id": r[0], "deduped": True}
    try:
        jid = conn.execute(
            """INSERT INTO jobs(kind,payload,status,priority,dedupe_key,max_attempts,run_after,requested_by,parent_id,created_at)
               VALUES(?,?,?,?,?,?,?,?,?,?)""",
            (kind, dumps(payload or {}), "queued", priority, dedupe_key, max_attempts, run_after or now_iso(),
             requested_by, parent_id, now_iso()),
        ).lastrowid
    except sqlite3.IntegrityError:  # raced with another enqueuer
        r = conn.execute("SELECT id FROM jobs WHERE dedupe_key=? AND status IN ('queued','running')", (dedupe_key,)).fetchone()
        return {"id": r[0], "deduped": True}
    log(conn, jid, "info", f"queued by {requested_by}")
    return {"id": jid, "deduped": False}


def claim(conn: sqlite3.Connection, worker_id: str | None = None, kinds: list[str] | None = None) -> dict | None:
    """Atomically claim the highest-priority due job (or one whose lease expired)."""
    worker_id = worker_id or f"w-{uuid.uuid4().hex[:8]}"
    now = now_iso()
    conn.execute("BEGIN IMMEDIATE")
    try:
        # recover expired leases (crashed workers) → back to queued
        for r in conn.execute("""SELECT id, attempts, max_attempts, cancel_requested FROM jobs
                                 WHERE status='running' AND lease_until < ?""", (now,)).fetchall():
            if r["cancel_requested"]:
                conn.execute("UPDATE jobs SET status='cancelled', finished_at=?, worker_id=NULL, lease_until=NULL WHERE id=?", (now, r["id"]))
                log(conn, r["id"], "info", "lease expired after cancellation was requested; cancelled")
            elif r["attempts"] >= r["max_attempts"]:
                # a job that keeps killing its worker must not loop forever
                conn.execute("UPDATE jobs SET status='failed', finished_at=?, worker_id=NULL, lease_until=NULL, "
                             "error=COALESCE(error,'') || ? WHERE id=?", (now, f"lease expired on final attempt {r['attempts']}", r["id"]))
                log(conn, r["id"], "error", f"lease expired on attempt {r['attempts']}/{r['max_attempts']}; failed permanently")
            else:
                conn.execute("UPDATE jobs SET status='queued', worker_id=NULL WHERE id=?", (r["id"],))
                log(conn, r["id"], "warn", "lease expired; requeued (will resume from checkpoint)")
        q = "SELECT * FROM jobs WHERE status='queued' AND run_after <= ? AND cancel_requested=0"
        args: list[Any] = [now]
        if kinds:
            q += f" AND kind IN ({','.join('?' * len(kinds))})"
            args += kinds
        r = conn.execute(q + " ORDER BY priority DESC, id ASC LIMIT 1", args).fetchone()
        if not r:
            conn.execute("COMMIT")
            return None
        lease = _ts(datetime.now(timezone.utc) + timedelta(seconds=LEASE_S))
        conn.execute(
            "UPDATE jobs SET status='running', attempts=attempts+1, lease_until=?, worker_id=?, started_at=COALESCE(started_at,?) WHERE id=?",
            (lease, worker_id, now, r["id"]),
        )
        conn.execute("COMMIT")
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    log(conn, r["id"], "info", f"claimed by {worker_id} (attempt {r['attempts'] + 1})")
    job = dict(r)
    job["payload"] = loads(job["payload"], {})
    job["checkpoint"] = loads(job["checkpoint"], {})
    job["attempts"] += 1
    job["worker_id"] = worker_id
    job["status"] = "running"
    job["lease_until"] = lease
    return job


def heartbeat(conn: sqlite3.Connection, job_id: int, checkpoint: dict | None = None) -> bool:
    """Extend lease and persist a checkpoint. Returns False if cancellation was requested."""
    lease = _ts(datetime.now(timezone.utc) + timedelta(seconds=LEASE_S))
    if checkpoint is not None:
        conn.execute("UPDATE jobs SET lease_until=?, checkpoint=? WHERE id=?", (lease, dumps(checkpoint), job_id))
    else:
        conn.execute("UPDATE jobs SET lease_until=? WHERE id=?", (lease, job_id))
    r = conn.execute("SELECT cancel_requested FROM jobs WHERE id=?", (job_id,)).fetchone()
    return not (r and r[0])


def complete(conn: sqlite3.Connection, job_id: int, result: Any, cost_usd: float = 0.0) -> None:
    conn.execute("UPDATE jobs SET status='succeeded', result=?, finished_at=?, lease_until=NULL, cost_usd=cost_usd+? WHERE id=?",
                 (dumps(result), now_iso(), cost_usd, job_id))
    log(conn, job_id, "info", "succeeded")


def fail(conn: sqlite3.Connection, job_id: int, error: str, retryable: bool = True) -> str:
    r = conn.execute("SELECT attempts, max_attempts, cancel_requested FROM jobs WHERE id=?", (job_id,)).fetchone()
    if r and r["cancel_requested"]:
        # never requeue a job someone asked to cancel: claim() skips it, so it would sit "queued" forever
        conn.execute("UPDATE jobs SET status='cancelled', error=?, finished_at=?, lease_until=NULL, worker_id=NULL WHERE id=?",
                     (error[:4000], now_iso(), job_id))
        log(conn, job_id, "info", f"failed after cancellation was requested; cancelled: {error[:300]}")
        return "cancelled"
    if retryable and r and r["attempts"] < r["max_attempts"]:
        delay = min(3600, 30 * 2 ** (r["attempts"] - 1))
        conn.execute("UPDATE jobs SET status='queued', error=?, run_after=?, lease_until=NULL, worker_id=NULL WHERE id=?",
                     (error[:4000], _ts(datetime.now(timezone.utc) + timedelta(seconds=delay)), job_id))
        log(conn, job_id, "warn", f"failed (retry in {delay}s): {error[:300]}")
        return "retrying"
    conn.execute("UPDATE jobs SET status='failed', error=?, finished_at=?, lease_until=NULL WHERE id=?",
                 (error[:4000], now_iso(), job_id))
    log(conn, job_id, "error", f"failed permanently: {error[:300]}")
    return "failed"


def cancel(conn: sqlite3.Connection, job_id: int) -> str:
    r = conn.execute("SELECT status FROM jobs WHERE id=?", (job_id,)).fetchone()
    if not r:
        return "not_found"
    if r["status"] == "queued":
        conn.execute("UPDATE jobs SET status='cancelled', finished_at=?, cancel_requested=1 WHERE id=?", (now_iso(), job_id))
        log(conn, job_id, "info", "cancelled before start")
        return "cancelled"
    if r["status"] == "running":
        conn.execute("UPDATE jobs SET cancel_requested=1 WHERE id=?", (job_id,))
        log(conn, job_id, "info", "cancellation requested")
        return "cancel_requested"
    return r["status"]


def mark_cancelled(conn: sqlite3.Connection, job_id: int) -> None:
    conn.execute("UPDATE jobs SET status='cancelled', finished_at=?, lease_until=NULL WHERE id=?", (now_iso(), job_id))
    log(conn, job_id, "info", "cancelled at checkpoint")


def retry(conn: sqlite3.Connection, job_id: int) -> str:
    r = conn.execute("SELECT status FROM jobs WHERE id=?", (job_id,)).fetchone()
    if not r or r["status"] not in ("failed", "cancelled"):
        return "not_retryable"
    conn.execute("UPDATE jobs SET status='queued', run_after=?, cancel_requested=0, max_attempts=attempts+1, error=NULL WHERE id=?",
                 (now_iso(), job_id))
    log(conn, job_id, "info", "manually requeued")
    return "queued"


def log(conn: sqlite3.Connection, job_id: int, level: str, message: str) -> None:
    conn.execute("INSERT INTO job_events(job_id,at,level,message) VALUES(?,?,?,?)", (job_id, now_iso(), level, message[:2000]))


def get(conn: sqlite3.Connection, job_id: int) -> dict | None:
    r = rows(conn.execute("SELECT * FROM jobs WHERE id=?", (job_id,)), ("payload", "checkpoint", "result"))
    if not r:
        return None
    j = r[0]
    j["events"] = rows(conn.execute("SELECT at, level, message FROM job_events WHERE job_id=? ORDER BY id", (job_id,)))
    return j
