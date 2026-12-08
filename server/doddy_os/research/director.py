"""Research Director: decides what to investigate and why.

Deterministic gap detectors produce candidate questions with an explicit
`gap_signal`. Each candidate gets a value-of-information score

    VOI = importance(area) × uncertainty × strategic_weight
          × (1 + emerging evidence) × (1 + open contradictions) × area_yield_factor

where emerging evidence = new claims about the subject in the last 7 days
(capped), open contradictions = unresolved contradictions on the subject's
claims (capped), and area_yield_factor = 0.6 + 0.8 × mean information gain
of the area's last five research runs (0.5 prior). VOI is clipped to [0, 1],
stored on the question with its components (gap_signal JSON), and refreshed
for existing open questions every cycle; the director enqueues the top
questions within a per-cycle budget. Every decision is traceable through
research_questions.rationale / gap_signal / voi."""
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
    # 6. open contradictions found by monitors or research → resolution questions
    for r in conn.execute("""SELECT x.id, x.kind, a.entity_id, a.text at, b.text bt FROM contradictions x JOIN claims a ON a.id=x.claim_a
                             JOIN claims b ON b.id=x.claim_b WHERE x.status='open' ORDER BY x.id DESC LIMIT 10"""):
        name = conn.execute("SELECT name FROM entities WHERE id=?", (r["entity_id"],)).fetchone() if r["entity_id"] else None
        cands.append({"q": f"Which is correct{' for ' + name[0] if name else ''}: \"{r['at'][:120]}\" or \"{r['bt'][:120]}\"?",
                      "area": "evidence_verification" if "evidence_verification" in AREAS else "market_gaps",
                      "why": f"open {r['kind']} contradiction #{r['id']}", "signal": f"contradiction:{r['id']}", "uncertainty": 0.9,
                      "subject": {"id": r["entity_id"], "name": name[0], "type": "product"} if name else None})
    # 7. growing consumer complaint clusters → mitigation research
    for r in conn.execute("""SELECT label, size, growth, failure_modes FROM clusters WHERE kind='complaint'
                             AND run_at=(SELECT MAX(run_at) FROM clusters WHERE kind='complaint') AND size >= 3 ORDER BY size DESC LIMIT 4"""):
        cands.append({"q": f"Why do users complain about '{r['label']}' in AI assistants, and what fixes it?", "area": "reliability",
                      "why": f"complaint cluster of {r['size']} statements" + (f" (growth {int(r['growth']):+d} since previous run)" if r["growth"] is not None else ""),
                      "signal": f"cluster:{r['label']}", "uncertainty": 0.6, "weight": 1.0 + min(0.5, max(0, r["growth"] or 0) / 10)})
    # 8. standing area questions (every area gets investigated periodically)
    for aid, a in AREAS.items():
        if "{" not in a["question"] and a["providers"]:
            cands.append({"q": a["question"], "area": aid, "why": "standing research area", "signal": f"area:{aid}", "uncertainty": 0.5})
    return cands


def area_yield(conn: sqlite3.Connection) -> dict[str, float]:
    """Mean information gain of each area's last five completed research runs."""
    out: dict[str, list[float]] = {}
    for r in conn.execute("""SELECT q.area, json_extract(j.result,'$.metrics.information_gain') g FROM jobs j
                             JOIN research_questions q ON q.id=json_extract(j.payload,'$.question_id')
                             WHERE j.kind='research' AND j.status='succeeded' ORDER BY j.id DESC LIMIT 400"""):
        if r["g"] is not None and len(out.setdefault(r["area"], [])) < 5:
            out[r["area"]].append(float(r["g"]))
    return {a: sum(v) / len(v) for a, v in out.items() if v}


def voi(conn: sqlite3.Connection, c: dict, yields: dict[str, float]) -> tuple[float, dict]:
    imp = AREAS.get(c["area"], {}).get("importance", 0.5)
    eid = (c.get("subject") or {}).get("id")
    week = (datetime.now(timezone.utc) - timedelta(days=7)).replace(microsecond=0).isoformat()
    emerging = contra = 0
    if eid:
        emerging = conn.execute("SELECT COUNT(*) FROM claims WHERE entity_id=? AND created_at>=? AND extracted_by NOT LIKE 'paeval%'",
                                (eid, week)).fetchone()[0]
        contra = conn.execute("""SELECT COUNT(*) FROM contradictions x JOIN claims a ON a.id=x.claim_a
                                 WHERE x.status='open' AND a.entity_id=?""", (eid,)).fetchone()[0]
    y = yields.get(c["area"])
    yf = 0.6 + 0.8 * (y if y is not None else 0.5)
    comp = {"importance": imp, "uncertainty": c["uncertainty"], "weight": c.get("weight", 1.0),
            "emerging": round(min(0.5, emerging / 20), 3), "contradictions": round(min(0.5, contra / 4), 3),
            "area_yield": None if y is None else round(y, 3), "yield_factor": round(yf, 3)}
    v = imp * c["uncertainty"] * comp["weight"] * (1 + comp["emerging"]) * (1 + comp["contradictions"]) * yf
    return round(max(0.0, min(1.0, v)), 3), comp


def plan(conn: sqlite3.Connection, max_jobs: int = 6, requested_by: str = "director") -> dict:
    """Create/refresh questions, score them by value of information and enqueue the top ones."""
    from ..db import stable_hash
    from ..store import norm_alias
    created = refreshed = reopened = 0
    yields = area_yield(conn)
    stale_cut = (datetime.now(timezone.utc) - timedelta(days=14)).replace(microsecond=0).isoformat()
    with tx(conn):
        for c in detect_gaps(conn):
            v, comp = voi(conn, c, yields)
            sig = dumps({"signal": c["signal"], "voi": comp})
            qid = _new_question(conn, c["q"], c["area"], c["why"], v, "director", sig, c.get("subject"))
            if qid:
                conn.execute("UPDATE research_questions SET voi=? WHERE id=?", (v, qid))
                created += 1
            else:
                key = stable_hash(norm_alias(c["q"]))
                refreshed += conn.execute("""UPDATE research_questions SET voi=?, priority=?, gap_signal=?, updated_at=?
                                             WHERE dedupe_key=? AND status='open' AND created_by='director'""",
                                          (v, v, sig, now_iso(), key)).rowcount
                # staleness: an answered question is reopened only when its gap is detected again and the answer is >14 days
                # old, at a reduced priority (re-checking an answer is worth less than a first answer)
                reopened += conn.execute("""UPDATE research_questions SET status='open', voi=?, priority=?, gap_signal=?, updated_at=?
                                            WHERE dedupe_key=? AND status='answered' AND updated_at < ? AND created_by='director'""",
                                         (v, round(v * 0.7, 4), sig, now_iso(), key, stale_cut)).rowcount
    # model-proposed follow-ups (needs_approval=1) never run until a person approves them
    open_qs = conn.execute("""SELECT id, question, area, priority FROM research_questions WHERE status='open' AND needs_approval=0
                              ORDER BY priority DESC, id ASC LIMIT ?""", (max_jobs,)).fetchall()
    enq = []
    for q in open_qs:
        r = jobs.enqueue(conn, "research", {"question_id": q["id"]}, priority=int(q["priority"] * 100),
                         dedupe_key=f"research:{q['id']}", requested_by=requested_by)
        if not r["deduped"]:
            enq.append({"job_id": r["id"], "question_id": q["id"], "question": q["question"]})
    return {"questions_created": created, "questions_rescored": refreshed, "questions_reopened": reopened, "area_yield": {k: round(v, 3) for k, v in yields.items()}, "enqueued": enq,
            "open_questions": conn.execute("SELECT COUNT(*) FROM research_questions WHERE status='open'").fetchone()[0],
            "awaiting_approval": conn.execute("SELECT COUNT(*) FROM research_questions WHERE status='open' AND needs_approval=1").fetchone()[0]}


def approve(conn: sqlite3.Connection, qid: int) -> dict | None:
    """Human approval of a model-proposed follow-up question: it becomes runnable and is enqueued."""
    q = conn.execute("SELECT id, priority, needs_approval, status FROM research_questions WHERE id=?", (qid,)).fetchone()
    if not q:
        return None
    conn.execute("UPDATE research_questions SET needs_approval=0, status=CASE WHEN status IN ('rejected','stale') THEN 'open' ELSE status END, "
                 "updated_at=? WHERE id=?", (now_iso(), qid))
    j = jobs.enqueue(conn, "research", {"question_id": qid}, priority=int(q["priority"] * 100), dedupe_key=f"research:{qid}", requested_by="user")
    return {"question_id": qid, "job_id": j["id"], "deduped": j["deduped"], "was_pending_approval": bool(q["needs_approval"])}


def reject(conn: sqlite3.Connection, qid: int) -> bool:
    return conn.execute("UPDATE research_questions SET status='rejected', needs_approval=0, updated_at=? WHERE id=?", (now_iso(), qid)).rowcount > 0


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
            # a person asking for it is approval (also for a model-proposed question with the same text)
            conn.execute("UPDATE research_questions SET status='open', needs_approval=0, priority=MAX(priority,?), updated_at=? WHERE id=?",
                         (priority, now_iso(), qid))
    j = jobs.enqueue(conn, "research", {"question_id": qid}, priority=90, dedupe_key=f"research:{qid}", requested_by="user")
    return {"question_id": qid, "job_id": j["id"], "deduped": j["deduped"]}


_ = dumps
