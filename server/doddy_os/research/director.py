"""Research Director: decides what to investigate and why.

Deterministic gap detectors produce candidate questions with an explicit
`gap_signal`. Priority = area importance × uncertainty × staleness, and the
director enqueues the top questions within a per-cycle budget. Every decision
is traceable through research_questions.rationale/gap_signal."""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timedelta, timezone

from .. import jobs
from ..db import dumps, now_iso, tx
from .areas import AREAS
from .pipeline import _new_question

# Starting points named in the brief. Those not found in the database become
# competitor-discovery questions (we never assume they exist until verified).
SEED_COMPETITORS = ["Instinct", "OpenAI dots", "Meta Muse", "Gemini Spark", "Claude Duet", "Poke", "Martin", "Pally",
                    "Town", "Lindy", "Manus", "OpenClaw", "Hermes Agent"]


def detect_gaps(conn: sqlite3.Connection) -> list[dict]:
    from ..store import resolve_entity
    cands: list[dict] = []
    # 1. seed competitors not resolvable in the knowledge base
    for name in SEED_COMPETITORS:
        if not resolve_entity(conn, name, "product"):
            cands.append({"q": f"Is '{name}' a personal AI agent we should track, and what does it do?", "area": "competitor_discovery",
                          "why": "named in the brief but absent from the knowledge base", "signal": f"untracked:{name}",
                          "uncertainty": 0.9, "subject": {"name": name, "type": "product"}})
    # 2. important products with unknown capability domains
    for r in conn.execute("""SELECT e.id, e.name, e.attrs FROM entities e WHERE e.type='product'
                             AND json_extract(e.attrs,'$.profiled')=1"""):
        attrs = json.loads(r["attrs"])
        doms = attrs.get("domains") or {}
        unknown = [d for d, v in doms.items() if (v or {}).get("status") in (None, "unknown", "undisclosed")]
        major = attrs.get("group") == "Major commercial products" or bool(attrs.get("scores"))
        if major and unknown:
            cands.append({"q": f"What does {r['name']} support for {', '.join(unknown[:3])}?", "area": "competitor_architecture",
                          "why": f"{len(unknown)} capability domains unknown/undisclosed for a scored or major product",
                          "signal": f"unknown_domains:{r['id']}", "uncertainty": min(1.0, 0.4 + 0.1 * len(unknown)),
                          "weight": 1.0 if attrs.get("group") == "Major commercial products" else 0.6,
                          "subject": {"id": r["id"], "name": r["name"], "type": "product"}})
    # 3. stale monitoring: major products without events in 21 days
    cutoff = (datetime.now(timezone.utc) - timedelta(days=21)).date().isoformat()
    for r in conn.execute("""SELECT e.id, e.name FROM entities e WHERE e.type='product'
                             AND (json_extract(e.attrs,'$.group')='Major commercial products' OR json_extract(e.attrs,'$.scores') != '{}')"""):
        last = conn.execute("SELECT MAX(as_of) FROM observations WHERE entity_id=? AND attribute LIKE 'event:%'", (r["id"],)).fetchone()[0]
        if not last or last < cutoff:
            cands.append({"q": f"What did {r['name']} ship, change or remove recently?", "area": "product_development",
                          "why": f"no tracked product events since {last or 'ever'}", "signal": f"stale_events:{r['id']}",
                          "uncertainty": 0.6, "subject": {"id": r["id"], "name": r["name"], "type": "product"}})
    # 4. failure modes with many user reports → mitigation research
    for r in conn.execute("""SELECT dst, SUM(weight) w FROM edges WHERE rel='exhibits_failure' GROUP BY dst ORDER BY w DESC LIMIT 6"""):
        name = conn.execute("SELECT name FROM entities WHERE id=?", (r["dst"],)).fetchone()
        if name:
            cands.append({"q": f"Which technical approaches reduce '{name[0]}' in personal agents?", "area": "reliability",
                          "why": f"{int(r['w'])} user reports classified as this failure mode", "signal": f"failure:{r['dst']}",
                          "uncertainty": 0.6, "subject": {"id": r["dst"], "name": name[0], "type": "failure_mode"}})
    # 5. DODDY missing capabilities → engineering research
    snap = conn.execute("SELECT inventory FROM doddy_snapshots ORDER BY analysed_at DESC LIMIT 1").fetchone()
    if snap:
        inv = json.loads(snap[0])
        for m in inv.get("missing_capabilities", []):
            if m.get("priority") == "high":
                cands.append({"q": f"How could DODDY implement {m['title']}? Which open-source components and research apply?",
                              "area": "doddy_engineering", "why": f"high-priority missing capability in DODDY ({m.get('rationale', '')[:120]})",
                              "signal": f"doddy_missing:{m['id']}", "uncertainty": 0.7,
                              "subject": {"id": f"doddy_capability:{m['id']}", "name": m["title"], "type": "doddy_gap"}})
    # 6. standing area questions (every area gets investigated periodically)
    for aid, a in AREAS.items():
        if "{" not in a["question"] and a["providers"]:
            cands.append({"q": a["question"], "area": aid, "why": "standing research area", "signal": f"area:{aid}", "uncertainty": 0.5})
    return cands


def plan(conn: sqlite3.Connection, max_jobs: int = 6, requested_by: str = "director") -> dict:
    """Create/refresh questions and enqueue the highest-priority ones."""
    created = 0
    with tx(conn):
        for c in detect_gaps(conn):
            imp = AREAS.get(c["area"], {}).get("importance", 0.5)
            prio = round(imp * c["uncertainty"] * c.get("weight", 1.0), 3)
            if _new_question(conn, c["q"], c["area"], c["why"], prio, "director", c["signal"], c.get("subject")):
                created += 1
    # staleness: answered questions older than 14 days become open again (with lower priority boost)
    stale_cut = (datetime.now(timezone.utc) - timedelta(days=14)).replace(microsecond=0).isoformat()
    conn.execute("UPDATE research_questions SET status='open', updated_at=? WHERE status='answered' AND updated_at < ? AND created_by='director'",
                 (now_iso(), stale_cut))
    open_qs = conn.execute("""SELECT id, question, area, priority FROM research_questions WHERE status='open'
                              ORDER BY priority DESC, id ASC LIMIT ?""", (max_jobs,)).fetchall()
    enq = []
    for q in open_qs:
        r = jobs.enqueue(conn, "research", {"question_id": q["id"]}, priority=int(q["priority"] * 100),
                         dedupe_key=f"research:{q['id']}", requested_by=requested_by)
        if not r["deduped"]:
            enq.append({"job_id": r["id"], "question_id": q["id"], "question": q["question"]})
    return {"questions_created": created, "enqueued": enq,
            "open_questions": conn.execute("SELECT COUNT(*) FROM research_questions WHERE status='open'").fetchone()[0]}


def submit(conn: sqlite3.Connection, question: str, area: str = "market_gaps", priority: float = 0.8,
           subject: dict | None = None) -> dict:
    if area not in AREAS:
        area = "market_gaps"
    qid = _new_question(conn, question, area, "submitted by user", priority, "user", "user_request", subject)
    if qid is None:
        qid = conn.execute("SELECT id FROM research_questions WHERE dedupe_key=(SELECT dedupe_key FROM research_questions WHERE question=? LIMIT 1)",
                           (question[:500],)).fetchone()
        qid = qid[0] if qid else None
        if qid:
            conn.execute("UPDATE research_questions SET status='open', priority=MAX(priority,?), updated_at=? WHERE id=?", (priority, now_iso(), qid))
    j = jobs.enqueue(conn, "research", {"question_id": qid}, priority=90, dedupe_key=f"research:{qid}", requested_by="user")
    return {"question_id": qid, "job_id": j["id"], "deduped": j["deduped"]}


_ = dumps
