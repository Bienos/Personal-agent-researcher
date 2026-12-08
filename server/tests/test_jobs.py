from doddy_os import jobs


def test_dedupe_and_claim(conn):
    a = jobs.enqueue(conn, "research", {"q": 1}, dedupe_key="r:1")
    b = jobs.enqueue(conn, "research", {"q": 1}, dedupe_key="r:1")
    assert b["deduped"] and a["id"] == b["id"]
    j = jobs.claim(conn, "w1")
    assert j and j["id"] == a["id"] and j["status"] == "running"
    assert jobs.claim(conn, "w2") is None  # nothing else claimable
    jobs.complete(conn, j["id"], {"ok": True})
    assert jobs.get(conn, j["id"])["status"] == "succeeded"
    # after completion the dedupe key is free again
    assert not jobs.enqueue(conn, "research", {"q": 1}, dedupe_key="r:1")["deduped"]


def test_retry_backoff_then_permanent_failure(conn):
    jid = jobs.enqueue(conn, "x", max_attempts=2)["id"]
    jobs.claim(conn, "w")
    assert jobs.fail(conn, jid, "boom") == "retrying"
    assert jobs.get(conn, jid)["status"] == "queued"
    assert jobs.claim(conn, "w") is None  # backoff: run_after is in the future
    conn.execute("UPDATE jobs SET run_after='2000-01-01T00:00:00Z' WHERE id=?", (jid,))
    jobs.claim(conn, "w")
    assert jobs.fail(conn, jid, "boom again") == "failed"
    assert jobs.retry(conn, jid) == "queued"


def test_cancel_running_job_is_cooperative(conn):
    jid = jobs.enqueue(conn, "x")["id"]
    jobs.claim(conn, "w")
    assert jobs.cancel(conn, jid) == "cancel_requested"
    assert jobs.heartbeat(conn, jid, {"step": 3}) is False  # worker sees the request at its next checkpoint
    jobs.mark_cancelled(conn, jid)
    assert jobs.get(conn, jid)["status"] == "cancelled"


def test_expired_lease_is_reclaimed(conn):
    jid = jobs.enqueue(conn, "x")["id"]
    jobs.claim(conn, "w1")
    conn.execute("UPDATE jobs SET lease_until='2000-01-01T00:00:00Z' WHERE id=?", (jid,))
    j = jobs.claim(conn, "w2")
    assert j and j["id"] == jid
