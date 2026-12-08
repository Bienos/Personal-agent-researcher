"""Claim precision review loop.

Each week a random sample of claims from our own extractor (rule-based or model-based, never PAEval's structured data)
goes into a review queue. A person marks each one correct, or names what is wrong with it. Precision per extractor
version is computed from those verdicts, with a 95% Wilson interval, and an extractor version only passes its gate
after enough reviews. Nothing here changes a claim: reviews are a separate record, and every verdict is audited."""
from __future__ import annotations

import math
import random
import sqlite3
from datetime import datetime, timezone

from ..db import audit, dumps, loads, now_iso, rows
from .extract import EXTRACTOR

VERDICTS = ("correct", "wrong_type", "wrong_entity", "wrong_category", "not_a_claim")
VERDICT_HELP = {
    "correct": "The sentence is a claim, the type, product and evidence category are right.",
    "wrong_type": "It is a claim, but the claim type is wrong.",
    "wrong_entity": "It is attached to the wrong product (or to none when one is named).",
    "wrong_category": "The evidence category is wrong (e.g. a user report filed as a vendor claim).",
    "not_a_claim": "Boilerplate, navigation, a question, or otherwise not a claim at all.",
}
GATE = {"min_reviewed": 30, "min_precision": 0.8}  # set by people; changing it is an evaluation-criteria decision
OURS = "(extracted_by LIKE 'rule:%' OR extracted_by LIKE 'llm:%')"
SNAPSHOT_COLS = ("text", "claim_type", "entity_id", "entities", "category", "source_url", "extracted_by", "verification")


def week(ts: datetime | None = None) -> str:
    y, w, _ = (ts or datetime.now(timezone.utc)).isocalendar()
    return f"{y}-W{w:02d}"


def wilson(k: int, n: int, z: float = 1.96) -> tuple[float, float] | None:
    if not n:
        return None
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return round(max(0.0, c - h), 3), round(min(1.0, c + h), 3)


def sample(conn: sqlite3.Connection, n: int = 30, extractor: str | None = None, batch: str | None = None) -> dict:
    """Adds up to `n` claims from `extractor` (default: the current one) to this week's batch. Idempotent per week:
    a second call in the same week only tops the batch up to `n`. Claims already sampled in any batch are skipped."""
    extractor = extractor or EXTRACTOR
    batch = batch or week()
    have = conn.execute("SELECT COUNT(*) FROM claim_reviews WHERE extractor=? AND batch=?", (extractor, batch)).fetchone()[0]
    want = max(0, min(n, 200) - have)
    pool = [r[0] for r in conn.execute(f"""SELECT id FROM claims WHERE extracted_by=? AND {OURS}
                                           AND id NOT IN (SELECT claim_id FROM claim_reviews) ORDER BY id""", (extractor,))]
    picked = random.Random(f"{extractor}:{batch}").sample(pool, min(want, len(pool)))
    cols = ", ".join(("id",) + SNAPSHOT_COLS)
    at = now_iso()
    for cid in picked:
        c = dict(conn.execute(f"SELECT {cols} FROM claims WHERE id=?", (cid,)).fetchone())
        conn.execute("""INSERT INTO claim_reviews(claim_id, extractor, claim_snapshot, batch, sampled_at) VALUES(?,?,?,?,?)""",
                     (cid, extractor, dumps({k: c[k] for k in SNAPSHOT_COLS}), batch, at))
    return {"extractor": extractor, "batch": batch, "added": len(picked), "in_batch": have + len(picked), "unsampled_left": len(pool) - len(picked)}


def record_verdict(conn: sqlite3.Connection, rid: int, verdict: str, note: str | None, actor: str) -> dict | None:
    if verdict not in VERDICTS:
        raise ValueError(f"verdict must be one of {', '.join(VERDICTS)}")
    r = conn.execute("SELECT id, claim_id, verdict FROM claim_reviews WHERE id=?", (rid,)).fetchone()
    if not r:
        return None
    conn.execute("UPDATE claim_reviews SET verdict=?, note=?, reviewed_by=?, reviewed_at=? WHERE id=?",
                 (verdict, (note or "").strip()[:500] or None, actor, now_iso(), rid))
    audit(conn, actor, "claim_review.verdict", f"claim_reviews:{rid}",
          {"claim_id": r["claim_id"], "old": r["verdict"], "new": verdict, "note": note})  # a changed verdict stays traceable
    return {"id": rid, "claim_id": r["claim_id"], "verdict": verdict}


def items(conn: sqlite3.Connection, state: str = "pending", extractor: str | None = None, limit: int = 100) -> list[dict]:
    where, args = [], []
    if state == "pending":
        where.append("verdict IS NULL")
    elif state == "reviewed":
        where.append("verdict IS NOT NULL")
    if extractor:
        where.append("extractor=?")
        args.append(extractor)
    sql = "SELECT * FROM claim_reviews" + (" WHERE " + " AND ".join(where) if where else "") + " ORDER BY verdict IS NOT NULL, id DESC LIMIT ?"
    out = rows(conn.execute(sql, (*args, min(limit, 500))), ("claim_snapshot",))
    for it in out:
        cur = conn.execute("SELECT text, claim_type, entity_id, category FROM claims WHERE id=?", (it["claim_id"],)).fetchone()
        snap = it["claim_snapshot"]
        if cur is None:
            archived = conn.execute("SELECT archived_at, reason FROM claims_archive WHERE id=?", (it["claim_id"],)).fetchone()
            it["current"] = {"state": "archived", **(dict(archived) if archived else {})} if archived else {"state": "missing"}
        else:
            same = all(cur[k] == snap.get(k) for k in ("text", "claim_type", "entity_id", "category"))
            it["current"] = {"state": "unchanged" if same else "changed"}
    return out


def stats(conn: sqlite3.Connection) -> dict:
    ex = {}
    for r in conn.execute("""SELECT extractor, COUNT(*) n, SUM(verdict IS NOT NULL) reviewed, SUM(verdict='correct') ok,
                             MIN(sampled_at) first_sampled, MAX(reviewed_at) last_reviewed FROM claim_reviews GROUP BY extractor"""):
        reviewed, ok = r["reviewed"] or 0, r["ok"] or 0
        by_verdict = dict(conn.execute("SELECT verdict, COUNT(*) FROM claim_reviews WHERE extractor=? AND verdict IS NOT NULL GROUP BY 1",
                                       (r["extractor"],)).fetchall())
        by_type: dict[str, dict] = {}
        for t in conn.execute("SELECT claim_snapshot, verdict FROM claim_reviews WHERE extractor=? AND verdict IS NOT NULL", (r["extractor"],)):
            ty = loads(t["claim_snapshot"], {}).get("claim_type") or "?"
            b = by_type.setdefault(ty, {"reviewed": 0, "correct": 0})
            b["reviewed"] += 1
            b["correct"] += t["verdict"] == "correct"
        precision = round(ok / reviewed, 3) if reviewed else None
        ex[r["extractor"]] = {"sampled": r["n"], "reviewed": reviewed, "correct": ok, "precision": precision, "ci95": wilson(ok, reviewed),
                              "by_verdict": by_verdict, "by_type": by_type, "first_sampled": r["first_sampled"],
                              "last_reviewed": r["last_reviewed"], "gate": gate_status(reviewed, precision)}
    total = conn.execute(f"SELECT extracted_by, COUNT(*) FROM claims WHERE {OURS} GROUP BY 1").fetchall()
    for name, n in total:
        ex.setdefault(name, {"sampled": 0, "reviewed": 0, "correct": 0, "precision": None, "ci95": None, "by_verdict": {}, "by_type": {},
                             "gate": gate_status(0, None)})["claims"] = n
    return {"current_extractor": EXTRACTOR, "gate": GATE, "verdicts": [{"id": v, "help": VERDICT_HELP[v]} for v in VERDICTS],
            "extractors": ex, "this_week": week()}


def gate_status(reviewed: int, precision: float | None) -> str:
    """'insufficient_reviews' until GATE['min_reviewed'] verdicts exist; then 'pass' or 'fail' on GATE['min_precision']."""
    if reviewed < GATE["min_reviewed"] or precision is None:
        return "insufficient_reviews"
    return "pass" if precision >= GATE["min_precision"] else "fail"
