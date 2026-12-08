"""Architecture-pattern comparison for DODDY across 16 engineering areas.

For each area:
* DODDY's current approach – inventory capabilities, gaps and risks in the
  area, each with the repository evidence measured by the latest scan
  (`engineering.verify_inventory`: paths, evidence class, wiring).
* Candidate patterns – entries of the analyst pattern catalogue
  (`architecture.PATTERNS`), labelled as general engineering knowledge.
* Open-source options – a candidate is named as verified only when the
  knowledge base (documents) or the DODDY repository (latest snapshot's
  mention scan) contains it; the matching record ids / file paths are listed.
  Otherwise its status is `to_research` and nothing else is said about it.
* Tradeoffs – analyst catalogue text (general, not product claims).
* KB evidence – `search.hybrid` over the knowledge base."""
from __future__ import annotations

import re
import sqlite3

from .. import search
from ..db import loads
from . import architecture, engineering

CATALOGUE_VERSION = "1.0"

# name → regex used against KB documents and DODDY repository text (case-sensitive unless (?i)).
CANDIDATES: dict[str, str] = {
    "Mem0": r"\bMem0\b", "Letta": r"\bLetta\b", "MemGPT": r"\bMemGPT\b", "Zep": r"\bZep\b", "Graphiti": r"\bGraphiti\b",
    "Cognee": r"\bCognee\b", "sqlite-vec": r"\bsqlite-vec\b", "GRDB": r"\bGRDB\b", "DSPy": r"\bDSPy\b", "TextGrad": r"\bTextGrad\b",
    "Temporal": r"\bTemporal (?:workflow|Server|SDK|Cloud)\b|temporal\.io|@temporalio|github\.com/temporalio",
    "DBOS": r"\bDBOS\b", "Inngest": r"\bInngest\b", "Restate": r"\brestate\.dev\b|@restatedev", "pg-boss": r"\bpg-boss\b",
    "Graphile Worker": r"\bgraphile-worker\b|\bGraphile Worker\b", "BullMQ": r"\bBullMQ\b",
    "LangGraph": r"\bLangGraph\b", "AutoGen": r"\bAutoGen\b", "OpenHands": r"\bOpenHands\b",
    "Model Context Protocol (MCP)": r"\bModel Context Protocol\b|modelcontextprotocol", "Composio": r"\bComposio\b",
    "ElevenLabs": r"\bElevenLabs\b", "LiveKit": r"\bLiveKit\b|livekit", "Pipecat": r"\bPipecat\b", "Whisper": r"\bWhisper\b(?! the)",
    "AppAgent": r"\bAppAgent\b", "Mobile-Agent": r"\bMobile-Agent\b", "DroidRun": r"\bDroidRun\b",
    "Open Policy Agent": r"\bOpen Policy Agent\b", "Cedar": r"\bCedar (?:policy|language)\b|cedarpolicy",
    "Playwright": r"\bPlaywright\b|\bplaywright\b", "browser-use": r"\bbrowser-use\b", "Stagehand": r"\bStagehand\b",
    "promptfoo": r"\bpromptfoo\b", "Inspect AI": r"\bInspect AI\b|inspect_ai", "Langfuse": r"\bLangfuse\b",
    "LiteLLM": r"\bLiteLLM\b", "OpenRouter": r"\bOpenRouter\b", "OpenTelemetry": r"\bOpenTelemetry\b|@opentelemetry",
}

TRADEOFF_NOTE = "Analyst catalogue: general engineering tradeoffs, not measurements or claims about any product."

AREAS: list[dict] = [
    {"id": "personal_context_memory", "name": "Personal context & memory", "domain": "memory",
     "capabilities": ["on-device-memory", "semantic-recall", "learned-facts", "cloud-memory-copy"], "gaps": ["cross-device-memory", "document-ingestion"],
     "risks": [], "patterns": ["typed-memory", "hybrid-retrieval", "context-compaction"],
     "candidates": ["Mem0", "Letta", "MemGPT", "Zep", "Graphiti", "sqlite-vec", "GRDB"], "query": "personal agent long-term memory user context retrieval",
     "tradeoffs": ["On-device stores keep personal data local but make cross-device sync and server-side features harder.",
                   "Adding embeddings improves paraphrase recall but needs evaluation of wrong-memory retrieval.",
                   "Hosted memory layers add an operational dependency and move personal data off-device."]},
    {"id": "continual_learning", "name": "Continual learning", "domain": "memory",
     "capabilities": ["learned-facts", "quality-telemetry"], "gaps": [], "risks": [], "patterns": ["continual-learning", "memory-consolidation"],
     "candidates": ["DSPy", "TextGrad"], "query": "continual learning agent user feedback skill library",
     "tradeoffs": ["Learning from corrections improves fit but can entrench wrong habits without review.",
                   "Prompt/skill optimisation needs a fixed evaluation set, otherwise improvements cannot be verified."]},
    {"id": "personal_world_model", "name": "Personal world model", "domain": "memory",
     "capabilities": ["on-device-memory", "calendar-reminders", "contacts-drafts", "health-home-parking"], "gaps": ["cross-device-memory", "finance-aggregation"],
     "risks": ["calendar-not-in-morning-call"], "patterns": ["typed-memory", "hybrid-retrieval"],
     "candidates": ["Graphiti", "Zep", "Cognee"], "query": "personal knowledge graph user model entities relationships agent",
     "tradeoffs": ["A unified entity graph (people, places, commitments) enables reasoning across sources but must reconcile conflicting data.",
                   "Keeping device-only data (EventKit, HealthKit) on the phone limits what server-side jobs can see."]},
    {"id": "proactive_intelligence", "name": "Proactive intelligence", "domain": "autonomy",
     "capabilities": ["proactive-gate", "morning-evening-checkins", "news-radar", "price-deal-fare-watches"], "gaps": ["context-aware-proactivity"],
     "risks": ["proactivity-rules-only"], "patterns": ["event-triggers"], "candidates": [],
     "query": "proactive assistant intervention timing user interruption",
     "tradeoffs": ["Rule-based triggers are predictable and cheap but miss context-dependent opportunities.",
                   "Model-scored salience finds more opportunities but raises false-positive interruptions; needs precision/recall evaluation."]},
    {"id": "long_horizon_autonomy", "name": "Long-horizon autonomy", "domain": "autonomy",
     "capabilities": ["background-errands", "requested-work-grant", "workflow-builder"], "gaps": ["checkpointed-long-tasks", "general-workflows"],
     "risks": ["no-checkpoint-resume"], "patterns": ["durable-workflows", "planner-executor-verifier"],
     "candidates": ["OpenHands", "LangGraph", "AutoGen"], "query": "long-horizon agent multi-day task autonomy",
     "tradeoffs": ["Longer autonomy multiplies the cost of a wrong step; needs budgets, checkpoints and user-visible progress.",
                   "General agent frameworks speed up prototyping but add abstractions over an existing worker."]},
    {"id": "planning", "name": "Planning", "domain": "work",
     "capabilities": ["background-errands", "documents-decks"], "gaps": ["general-workflows"], "risks": [],
     "patterns": ["planner-executor-verifier"], "candidates": ["LangGraph", "DSPy"], "query": "LLM agent planning replanning task decomposition",
     "tradeoffs": ["Explicit plans are inspectable and testable but cost extra model calls.",
                   "Implicit (reactive) planning is cheaper but harder to verify and resume."]},
    {"id": "durable_execution", "name": "Durable execution", "domain": "reliability",
     "capabilities": ["idempotency-unknown-outcome", "background-errands"], "gaps": ["checkpointed-long-tasks"], "risks": ["no-checkpoint-resume"],
     "patterns": ["durable-workflows"], "candidates": ["Temporal", "DBOS", "Inngest", "Restate", "pg-boss", "Graphile Worker"],
     "query": "durable execution workflow checkpoint resume agent",
     "tradeoffs": ["Checkpointing each step lets work survive crashes; side effects then need idempotency keys.",
                   "A dedicated workflow engine adds a service to operate; a Postgres-backed queue reuses the existing database."]},
    {"id": "tool_orchestration", "name": "Tool orchestration", "domain": "integrations",
     "capabilities": ["connected-productivity", "any-app-connections", "web-search", "connected-email"], "gaps": [],
     "risks": ["tool-sprawl", "silent-errors"], "patterns": ["mcp-tools", "model-routing"],
     "candidates": ["Model Context Protocol (MCP)", "Composio", "LangGraph"], "query": "tool selection large tool set agent routing",
     "tradeoffs": ["A large flat tool list raises wrong-tool selection and prompt size; capability routing or progressive loading reduces it.",
                   "Third-party connector platforms speed integration but add a vendor in the data path."]},
    {"id": "voice", "name": "Voice", "domain": "interaction",
     "capabilities": ["voice-conversation", "translator", "task-calls"], "gaps": ["model-routing-fallback"],
     "risks": ["single-vendor-voice", "latency", "silent-sessions", "translator-errors"], "patterns": ["realtime-voice"],
     "candidates": ["ElevenLabs", "LiveKit", "Pipecat", "Whisper"], "query": "realtime voice agent latency turn-taking",
     "tradeoffs": ["A hosted conversational stack is fast to ship but concentrates latency, cost and outage risk in one vendor.",
                   "Self-orchestrated ASR/LLM/TTS pipelines allow fallback and routing at the cost of more engineering."]},
    {"id": "mobile_integration", "name": "Mobile integration", "domain": "interaction",
     "capabilities": ["apple-surfaces", "voice-app-control", "calendar-reminders", "timers-alarms", "watch-mac"], "gaps": ["android-desktop"],
     "risks": ["ios-sandbox", "ios-only"], "patterns": ["mobile-gui-agent"], "candidates": ["AppAgent", "Mobile-Agent", "DroidRun"],
     "query": "mobile GUI agent phone app control intents",
     "tradeoffs": ["OS intents (App Intents/Shortcuts) are sanctioned and stable but cover only what apps expose.",
                   "GUI agents reach more apps but are brittle and restricted on iOS."]},
    {"id": "background_tasks", "name": "Background tasks", "domain": "execution",
     "capabilities": ["background-errands", "push-notifications", "calls-to-user"], "gaps": ["checkpointed-long-tasks", "unified-task-hub"],
     "risks": ["free-plan-backend"], "patterns": ["durable-workflows", "event-triggers"], "candidates": ["pg-boss", "Graphile Worker", "BullMQ"],
     "query": "background job queue worker reliability agent tasks",
     "tradeoffs": ["Server-side workers run while the phone sleeps but cannot read device-only data.",
                   "Hosting tiers that sleep add cold-start latency to scheduled work."]},
    {"id": "permission_management", "name": "Permission management", "domain": "privacy_security",
     "capabilities": ["ask-first-confirmation", "requested-work-grant", "prompt-injection-defence", "accounts-auth", "encryption-privacy"],
     "gaps": ["audit-trail-export"], "risks": ["relaxed-confirmation", "security-review-open", "rules-in-three-places"],
     "patterns": ["risk-tiered-permissions"], "candidates": ["Open Policy Agent", "Cedar"],
     "query": "agent permission approval prompt injection authorization",
     "tradeoffs": ["One declarative policy (risk tier per action) avoids drift between prompt, tool descriptions and code.",
                   "Stricter approvals reduce harm but add friction; approvals should bind to the exact amount and payee."]},
    {"id": "browser_computer_use", "name": "Browser & computer use", "domain": "execution",
     "capabilities": ["server-browser", "shopping-search"], "gaps": ["account-browser-use"], "risks": ["browser-read-only", "shop-scraping-coverage", "playwright-unmanaged"],
     "patterns": ["browser-agent"], "candidates": ["Playwright", "browser-use", "Stagehand", "OpenHands"],
     "query": "browser agent web automation reliability benchmark",
     "tradeoffs": ["Browser automation reaches sites without APIs but is slow, brittle and exposed to page-borne prompt injection.",
                   "Logged-in sessions need credential custody and human handoff for 2FA/CAPTCHA."]},
    {"id": "outcome_verification", "name": "Outcome verification", "domain": "reliability",
     "capabilities": ["activity-log-undo", "idempotency-unknown-outcome", "quality-telemetry"], "gaps": ["staging-evals"],
     "risks": ["no-staging", "no-device-verification"], "patterns": ["planner-executor-verifier"], "candidates": ["promptfoo", "Inspect AI", "Langfuse"],
     "query": "agent false completion verification evaluation",
     "tradeoffs": ["Post-condition checks before reporting success reduce false completions at the cost of extra calls.",
                   "Offline eval suites catch regressions only if they run on every change (CI) against controlled fixtures."]},
    {"id": "failure_recovery", "name": "Failure recovery", "domain": "reliability",
     "capabilities": ["idempotency-unknown-outcome", "activity-log-undo"], "gaps": ["model-routing-fallback", "checkpointed-long-tasks"],
     "risks": ["no-checkpoint-resume", "silent-errors", "single-vendor-voice"], "patterns": ["durable-workflows", "model-routing"],
     "candidates": ["Temporal", "LiteLLM", "OpenRouter"], "query": "agent error recovery retry fallback provider failure",
     "tradeoffs": ["Retries without idempotency can duplicate side effects; unknown outcomes must be reconciled, not retried blindly.",
                   "Multi-provider fallback adds resilience but multiplies prompt/behaviour variance to test."]},
    {"id": "agent_economics", "name": "Agent economics", "domain": "reliability",
     "capabilities": ["cost-limits", "quality-telemetry"], "gaps": ["model-routing-fallback"], "risks": ["no-spend-limits", "tool-sprawl"],
     "patterns": ["model-routing", "context-compaction"], "candidates": ["LiteLLM", "OpenRouter", "Langfuse"],
     "query": "LLM agent cost per task routing budget",
     "tradeoffs": ["Per-user caps protect margins but need cost attribution per task to be fair.",
                   "Routing cheap steps to small models cuts cost but needs quality monitoring per route."]},
]


def repo_patterns() -> dict[str, str]:
    """Regexes the scan job runs over the DODDY repository (stored in the snapshot's verification)."""
    return dict(CANDIDATES)


def _kb_index(conn: sqlite3.Connection) -> list[dict]:
    return [dict(r) for r in conn.execute("SELECT id, kind, title, url, summary, substr(COALESCE(body,''),1,6000) AS body FROM documents")]


def _kb_matches(docs: list[dict], rx: str, limit: int = 5) -> list[dict]:
    pat = re.compile(rx)
    out = []
    for d in docs:
        for field in ("title", "url", "summary", "body"):
            m = pat.search(d.get(field) or "")
            if m:
                out.append({"id": d["id"], "kind": d["kind"], "title": d["title"], "url": d["url"], "field": field, "match": m.group(0)})
                break
        if len(out) >= limit:
            break
    return out


def _cap_evidence(cap: dict | None, ev: dict | None) -> dict:
    if cap is None:
        return {}
    e = ev or {}
    return {"id": cap["id"], "name": cap["name"], "inventory_status": cap.get("status"), "description": cap.get("description"),
            "inventory_evidence_paths": cap.get("evidence_paths", []), "evidence_class": e.get("evidence_class"), "evidence_label": e.get("label"),
            "source_paths": e.get("source_paths"), "wired_source_paths": e.get("wired_source_paths"),
            "existing_paths": [p["path"] for p in e.get("paths", []) if p.get("exists")][:8], "missing_paths": e.get("missing_paths", []),
            "feature_flags": e.get("feature_flags", [])}


def compare(conn: sqlite3.Connection, evidence: int = 5) -> dict:
    snap = engineering.get_snapshot(conn)
    inv = (snap or {}).get("inventory") or {}
    ver = (snap or {}).get("verification") or {}
    ev = {c["id"]: c for c in ver.get("capabilities", [])}
    mentions = ver.get("mentions") or {}
    caps = {c["id"]: c for c in inv.get("capabilities", [])}
    gaps = {m["id"]: m for m in inv.get("missing_capabilities", [])}
    risks = {r["id"]: {**r, "kind": k} for k in ("limitations", "tech_debt", "reliability_risks") for r in inv.get(k, [])}
    pats = {p["id"]: p for p in architecture.PATTERNS}
    docs = _kb_index(conn)
    kb_cache: dict[str, list] = {}
    out = []
    for a in AREAS:
        cands = []
        for name in a["candidates"]:
            if name not in kb_cache:
                kb_cache[name] = _kb_matches(docs, CANDIDATES[name])
            repo = mentions.get(name) or {}
            kb = kb_cache[name]
            status = "verified" if (kb or repo.get("files")) else "to_research"
            cands.append({"name": name, "status": status, "kb_records": kb, "repo_mentions": repo.get("examples", [])[:5],
                          "repo_files": repo.get("files", 0), "basis": "named in KB records / DODDY repository files listed" if status == "verified"
                          else "not found in the KB or the DODDY repository: to research"})
        hits = search.hybrid(conn, a["query"], limit=evidence, doc_types=["document", "finding"])
        kb_ev = []
        for h in hits:
            if h["doc_type"] == "document":
                d = conn.execute("SELECT id, kind, title, url, published FROM documents WHERE id=?", (h["doc_id"],)).fetchone()
                if d:
                    kb_ev.append({**dict(d), "type": "document"})
            else:
                f = conn.execute("SELECT id, claim, category, confidence, source_urls FROM findings WHERE id=?", (h["doc_id"],)).fetchone()
                if f:
                    kb_ev.append({"type": "finding", "id": f["id"], "title": f["claim"], "category": f["category"],
                                  "confidence": f["confidence"], "source_urls": loads(f["source_urls"], [])})
        current = [_cap_evidence(caps.get(cid), ev.get(cid)) for cid in a["capabilities"] if cid in caps]
        out.append({
            "id": a["id"], "name": a["name"], "domain": a["domain"],
            "doddy": {"capabilities": current,
                      "gaps": [{"id": g, "title": gaps[g]["title"], "priority": gaps[g].get("priority")} for g in a["gaps"] if g in gaps],
                      "risks": [{"id": r, "title": risks[r]["title"], "kind": risks[r]["kind"], "severity": risks[r].get("severity"),
                                 "paths": risks[r].get("paths", [])} for r in a["risks"] if r in risks],
                      "summary": _summary(current)},
            "patterns": [{"id": pid, "name": pats[pid]["name"], "summary": pats[pid]["summary"], "pros": pats[pid]["pros"], "cons": pats[pid]["cons"],
                          "maturity": pats[pid]["maturity"], "source": "analyst_catalogue"} for pid in a["patterns"] if pid in pats],
            "oss_options": cands,
            "tradeoffs": {"items": a["tradeoffs"], "source": "analyst_catalogue", "note": TRADEOFF_NOTE},
            "kb_evidence": kb_ev,
        })
    return {"areas": out, "snapshot_id": (snap or {}).get("id"), "commit": (snap or {}).get("commit"), "catalogue_version": CATALOGUE_VERSION,
            "repo_mentions_available": bool(mentions),
            "policy": "OSS projects are named as verified only when a KB record or a DODDY repository file mentions them (ids/paths listed); "
                      "otherwise they are marked to_research. A mention is not an endorsement or an evaluation."}


def _summary(current: list[dict]) -> str:
    if not current:
        return "No inventory capability in this area."
    parts = []
    for c in current:
        cls = c.get("evidence_label") or "no scan evidence"
        parts.append(f"{c['name']} ({c['inventory_status']}; {cls})")
    return "; ".join(parts)
