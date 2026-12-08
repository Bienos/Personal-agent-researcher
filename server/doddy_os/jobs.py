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


class LeaseLost(Exception):
    """This worker no longer owns the job: its lease expired and the job was requeued or claimed again.
    The worker must stop and write nothing more to the job row."""


Owner = tuple[str, int]  # (worker_id, attempt) of one claim; attempts grows on every claim, so it is unique per claim
_OWNED = " AND status='running' AND worker_id=? AND attempts=?"


def _guard(q: str, args: list, owner: Owner | None) -> tuple[str, list]:
    return (q + _OWNED, [*args, owner[0], owner[1]]) if owner else (q, args)


def _lost(conn: sqlite3.Connection, job_id: int, owner: Owner, what: str) -> None:
    log(conn, job_id, "warn", f"{owner[0]} (attempt {owner[1]}) no longer holds the lease; its {what} was discarded")


def heartbeat(conn: sqlite3.Connection, job_id: int, checkpoint: dict | None = None, owner: Owner | None = None) -> bool:
    """Extend the lease, and persist a checkpoint when one is given. Returns False if cancellation was requested.
    With `owner`, raises LeaseLost when another claim has taken the job over."""
    lease = _ts(datetime.now(timezone.utc) + timedelta(seconds=LEASE_S))
    sets, args = ["lease_until=?"], [lease]
    if checkpoint is not None:
        sets.append("checkpoint=?")
        args.append(dumps(checkpoint))
    q, args = _guard(f"UPDATE jobs SET {', '.join(sets)} WHERE id=?", [*args, job_id], owner)
    if conn.execute(q, args).rowcount == 0 and owner:
        _lost(conn, job_id, owner, "checkpoint" if checkpoint is not None else "heartbeat")
        raise LeaseLost(f"job {job_id}")
    r = conn.execute("SELECT cancel_requested FROM jobs WHERE id=?", (job_id,)).fetchone()
    return not (r and r[0])


def complete(conn: sqlite3.Connection, job_id: int, result: Any, cost_usd: float = 0.0, owner: Owner | None = None) -> bool:
    """Record success. With `owner`, a worker that lost its lease cannot overwrite the job; returns False then."""
    q, args = _guard("UPDATE jobs SET status='succeeded', result=?, finished_at=?, lease_until=NULL, cost_usd=cost_usd+? WHERE id=?",
                     [dumps(result), now_iso(), cost_usd, job_id], owner)
    if conn.execute(q, args).rowcount == 0 and owner:
        _lost(conn, job_id, owner, "result")
        return False
    log(conn, job_id, "info", "succeeded")
    return True


def fail(conn: sqlite3.Connection, job_id: int, error: str, retryable: bool = True, owner: Owner | None = None) -> str:
    r = conn.execute("SELECT attempts, max_attempts, cancel_requested, status, worker_id FROM jobs WHERE id=?", (job_id,)).fetchone()
    if owner and not (r and r["status"] == "running" and r["worker_id"] == owner[0] and r["attempts"] == owner[1]):
        _lost(conn, job_id, owner, f"failure ({error[:200]})")
        return "lease_lost"

    def upd(q: str, args: list) -> bool:
        q, args = _guard(q, args, owner)
        return conn.execute(q, args).rowcount > 0 or not owner

    if r and r["cancel_requested"]:
        # never requeue a job someone asked to cancel: claim() skips it, so it would sit "queued" forever
        if not upd("UPDATE jobs SET status='cancelled', error=?, finished_at=?, lease_until=NULL, worker_id=NULL WHERE id=?",
                   [error[:4000], now_iso(), job_id]):
            return "lease_lost"
        log(conn, job_id, "info", f"failed after cancellation was requested; cancelled: {error[:300]}")
        return "cancelled"
    if retryable and r and r["attempts"] < r["max_attempts"]:
        delay = min(3600, 30 * 2 ** (r["attempts"] - 1))
        if not upd("UPDATE jobs SET status='queued', error=?, run_after=?, lease_until=NULL, worker_id=NULL WHERE id=?",
                   [error[:4000], _ts(datetime.now(timezone.utc) + timedelta(seconds=delay)), job_id]):
            return "lease_lost"
        log(conn, job_id, "warn", f"failed (retry in {delay}s): {error[:300]}")
        return "retrying"
    if not upd("UPDATE jobs SET status='failed', error=?, finished_at=?, lease_until=NULL WHERE id=?",
               [error[:4000], now_iso(), job_id]):
        return "lease_lost"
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


def mark_cancelled(conn: sqlite3.Connection, job_id: int, owner: Owner | None = None) -> bool:
    q, args = _guard("UPDATE jobs SET status='cancelled', finished_at=?, lease_until=NULL WHERE id=?", [now_iso(), job_id], owner)
    if conn.execute(q, args).rowcount == 0 and owner:
        _lost(conn, job_id, owner, "cancellation")
        return False
    log(conn, job_id, "info", "cancelled at checkpoint")
    return True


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
