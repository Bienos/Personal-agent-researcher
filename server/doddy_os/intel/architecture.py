"""Architecture intelligence: a curated catalogue of technical approaches for
personal agents, each linked at query time to evidence in the knowledge base
(papers, studies, discovered repos), to DODDY components and to the failure
modes it addresses.

The catalogue entries are general engineering knowledge, labelled
`analyst_catalogue`. They are not claims about any specific product's private
architecture; product-specific statements come only from cited records."""
from __future__ import annotations

import json
import sqlite3

from .. import search

PATTERNS = [
    {"id": "typed-memory", "area": "memory", "name": "Typed long-term memory (episodic / semantic / procedural)",
     "summary": "Separate stores for events, stable facts/preferences and learned procedures, each with provenance and timestamps.",
     "pros": ["Targeted retrieval per memory type", "Supports correction and forgetting", "Auditable"],
     "cons": ["More write-path logic", "Consolidation needed to avoid drift"],
     "failure_modes": ["memory", "retrieval"], "query": "long-term memory agent episodic semantic", "maturity": "production-ready (core), research (consolidation)"},
    {"id": "memory-consolidation", "area": "memory", "name": "Memory consolidation & conflict resolution",
     "summary": "Background jobs merge, deduplicate and supersede memories; contradictions trigger clarification.",
     "pros": ["Prevents stale-fact errors", "Keeps context small"], "cons": ["Risk of lossy summarisation", "Needs evals"],
     "failure_modes": ["memory", "state"], "query": "memory consolidation update conflicting facts agent", "maturity": "emerging"},
    {"id": "hybrid-retrieval", "area": "context", "name": "Hybrid retrieval (structured + lexical + vector)",
     "summary": "Combine filters on structured personal data with BM25 and embeddings; fuse rankings.",
     "pros": ["Robust to exact names and paraphrase", "Cheap"], "cons": ["Tuning fusion weights"],
     "failure_modes": ["retrieval"], "query": "hybrid retrieval personal context agent", "maturity": "production-ready"},
    {"id": "context-compaction", "area": "context", "name": "Context compaction & progressive disclosure",
     "summary": "Summarise or evict old turns/tool outputs; load tool schemas and documents only when needed.",
     "pros": ["Lower cost/latency", "Longer horizons"], "cons": ["Can drop critical details"],
     "failure_modes": ["cost", "latency", "memory"], "query": "context compression long-horizon agent", "maturity": "production-ready"},
    {"id": "planner-executor-verifier", "area": "orchestration", "name": "Planner → executor → verifier loop",
     "summary": "Explicit plan, tool execution, and an independent verification step before reporting completion.",
     "pros": ["Reduces false completions", "Debuggable"], "cons": ["Extra model calls"],
     "failure_modes": ["false_completion", "planning"], "query": "agent verifier false completion self-verification", "maturity": "production-ready"},
    {"id": "durable-workflows", "area": "execution", "name": "Durable workflow execution with checkpoints",
     "summary": "Persist each step so long-running tasks survive crashes and resume (Temporal/DBOS/Inngest-style).",
     "pros": ["Exactly-once side effects with idempotency keys", "Resumable multi-day tasks"], "cons": ["Operational overhead"],
     "failure_modes": ["state", "recovery", "loops"], "query": "durable execution workflow LLM agent checkpoint", "maturity": "production-ready"},
    {"id": "event-triggers", "area": "proactivity", "name": "Event-driven triggers & proactivity budgets",
     "summary": "Calendar/email/location events trigger evaluation; per-category budgets and feedback limit interruptions.",
     "pros": ["Timely help", "User control"], "cons": ["Salience modelling is hard"],
     "failure_modes": ["missed_proactive", "unwanted_proactive"], "query": "proactive assistant intervention timing benchmark", "maturity": "emerging"},
    {"id": "model-routing", "area": "cost", "name": "Dynamic model routing",
     "summary": "Route simple steps to small/fast models, hard reasoning to large models, with caching.",
     "pros": ["Large cost/latency savings"], "cons": ["Router errors degrade quality"],
     "failure_modes": ["cost", "latency"], "query": "LLM model routing cost quality", "maturity": "production-ready"},
    {"id": "browser-agent", "area": "execution", "name": "Browser / computer-use agents with human handoff",
     "summary": "Sandboxed browser with persistent sessions; hand off 2FA/CAPTCHA/payment confirmation to the user.",
     "pros": ["Covers sites without APIs"], "cons": ["Brittle, slow, bot detection", "Security exposure"],
     "failure_modes": ["tool_execution", "auth", "loops"], "query": "browser agent computer use benchmark reliability", "maturity": "experimental → early production"},
    {"id": "mobile-gui-agent", "area": "execution", "name": "On-device mobile GUI agents / app intents",
     "summary": "Operate phone apps via accessibility APIs or OS intents (App Intents, Android AppFunctions).",
     "pros": ["Reaches the user's real apps", "Privacy"], "cons": ["Platform restrictions on iOS"],
     "failure_modes": ["tool_execution", "permissions"], "query": "mobile GUI agent phone apps benchmark", "maturity": "experimental"},
    {"id": "mcp-tools", "area": "interoperability", "name": "MCP tool servers & capability-based tool routing",
     "summary": "Standard tool protocol; select tools by capability metadata rather than a flat list.",
     "pros": ["Ecosystem of connectors", "Decoupled integrations"], "cons": ["Tool-poisoning / injection risk"],
     "failure_modes": ["tool_selection", "permissions"], "query": "model context protocol tool selection agents", "maturity": "production-ready"},
    {"id": "risk-tiered-permissions", "area": "security", "name": "Risk-tiered permissions & audit log",
     "summary": "Classify actions by reversibility/cost; require approval above thresholds; show an audit trail.",
     "pros": ["Trust", "Limits blast radius of injection"], "cons": ["Friction if mis-tuned"],
     "failure_modes": ["permissions", "false_completion"], "query": "prompt injection defense tool agent permission", "maturity": "production-ready"},
    {"id": "realtime-voice", "area": "voice", "name": "Realtime speech-to-speech with tool calls",
     "summary": "Streaming ASR/TTS or native speech models with barge-in and low-latency tool use.",
     "pros": ["Natural conversation"], "cons": ["Latency budget tight; tool calls stall audio"],
     "failure_modes": ["latency", "communication"], "query": "realtime voice agent latency speech", "maturity": "production-ready"},
    {"id": "continual-learning", "area": "learning", "name": "Continual learning from feedback & skill creation",
     "summary": "Agents learn procedures (skills) from successful runs and user corrections without retraining.",
     "pros": ["Improves with use"], "cons": ["Risk of learning wrong habits", "Hard to evaluate"],
     "failure_modes": ["planning", "memory"], "query": "continual learning agent skill library experience", "maturity": "research"},
]


def patterns(conn: sqlite3.Connection, evidence: int = 5) -> list[dict]:
    snap = conn.execute("SELECT inventory FROM doddy_snapshots ORDER BY analysed_at DESC LIMIT 1").fetchone()
    inv = json.loads(snap[0]) if snap else {}
    comps = inv.get("architecture", [])
    out = []
    for p in PATTERNS:
        hits = search.hybrid(conn, p["query"], limit=evidence, doc_types=["document"])
        docs = []
        for h in hits:
            d = conn.execute("SELECT id, kind, title, url, published FROM documents WHERE id=?", (h["doc_id"],)).fetchone()
            if d:
                docs.append(dict(d))
        kw = [w for w in p["query"].split() if len(w) > 4]
        related = [{"id": c["id"], "component": c["component"]} for c in comps
                   if any(k.lower() in (c.get("description", "") + " " + c["component"]).lower() for k in kw[:3])][:4]
        out.append({**p, "evidence": docs, "doddy_components": related, "source": "analyst_catalogue + retrieved evidence"})
    return out


def topic(conn: sqlite3.Connection, name: str) -> dict:
    """Memory / proactivity lab data: product records, research, user reports, lab tasks."""
    domains = {"memory": ["memory"], "proactive": ["autonomy"]}[name]
    themes = {"memory": "memory", "proactive": "proactivity"}[name]
    records = []
    for r in conn.execute(f"""SELECT o.entity_id, e.name, o.attribute, o.value, o.status, o.tier, o.category, o.as_of, o.source_urls
                              FROM observations o JOIN entities e ON e.id=o.entity_id WHERE o.valid_to IS NULL AND
                              ({' OR '.join("o.attribute LIKE ?" for _ in domains)}) ORDER BY e.name""",
                           [f"capability:{d}/%" for d in domains]):
        d = dict(r)
        d["source_urls"] = json.loads(d["source_urls"])
        records.append(d)
    papers = [dict(r) for r in conn.execute("""SELECT id, title, url, published, track, authors FROM documents WHERE kind='paper' AND
                                               topic LIKE ? ORDER BY published DESC LIMIT 400""",
                                            ("%continual-learning%" if name == "memory" else "%proactive%",))]
    tracks: dict[str, int] = {}
    for p in papers:
        tracks[p["track"] or "(none)"] = tracks.get(p["track"] or "(none)", 0) + 1
    fb = [dict(r) for r in conn.execute("""SELECT id, product_id, topic, summary, url, sentiment, polarity, date FROM feedback
                                           WHERE EXISTS (SELECT 1 FROM json_each(themes) WHERE value=?) ORDER BY COALESCE(date, checked_at) DESC""", (themes,))]
    tasks = [dict(r) for r in conn.execute("SELECT * FROM eval_tasks WHERE category=?", ("memory" if name == "memory" else "proactivity",))]
    status_by_product: dict[str, dict] = {}
    for r in records:
        s = status_by_product.setdefault(r["name"], {})
        s[r["status"] or "unknown"] = s.get(r["status"] or "unknown", 0) + 1
    return {"topic": name, "records": records, "status_by_product": status_by_product, "papers": papers, "paper_tracks": tracks,
            "feedback": fb, "lab_tasks": tasks,
            "patterns": [p for p in PATTERNS if p["area"] in ({"memory", "context", "learning"} if name == "memory" else {"proactivity"})]}
