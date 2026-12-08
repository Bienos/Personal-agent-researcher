"""DODDY engineering intelligence (read-only).

* `scan_repo` – deterministic inventory of a local read-only clone: commit,
  languages, manifests, docs, tests. Never writes to the repository.
* `ingest_inventory` – loads the analyst inventory (server/seed/doddy_inventory.json,
  pinned to a commit) into entities/edges so research links to real files.
* `recommendations` – joins DODDY gaps with competitor coverage, consumer
  demand and failure evidence into engineering recommendations, each with
  files, requirements, alternatives, acceptance criteria and an evaluation plan.
* `draft_issue` – Markdown for a GitHub issue. Drafts only: nothing is posted."""
from __future__ import annotations

import json
import sqlite3
import subprocess
from collections import Counter
from pathlib import Path

from ..config import ROOT, settings
from ..db import dumps, now_iso, tx
from ..store import add_edge, index_doc, upsert_entity

INVENTORY_PATH = ROOT / "server" / "seed" / "doddy_inventory.json"
EXT_LANG = {".swift": "Swift", ".ts": "TypeScript", ".tsx": "TypeScript", ".js": "JavaScript", ".py": "Python", ".sql": "SQL",
            ".md": "Markdown", ".json": "JSON", ".yml": "YAML", ".yaml": "YAML", ".html": "HTML", ".css": "CSS", ".sh": "Shell"}
SKIP = {".git", "node_modules", "build", "dist", ".build", "Pods"}


def scan_repo(path: Path | None = None) -> dict:
    p = Path(path or settings.doddy_repo_path)
    if not (p / ".git").exists():
        return {"available": False, "path": str(p), "reason": "repository clone not present"}

    def git(*a):
        return subprocess.run(["git", "-C", str(p), *a], capture_output=True, text=True, timeout=30).stdout.strip()

    langs: Counter = Counter()
    lines: Counter = Counter()
    top: Counter = Counter()
    manifests, tests, docs = [], [], []
    for f in p.rglob("*"):
        if any(part in SKIP for part in f.parts) or not f.is_file():
            continue
        rel = f.relative_to(p)
        lang = EXT_LANG.get(f.suffix.lower())
        top[rel.parts[0] if len(rel.parts) > 1 else "(root)"] += 1
        if lang:
            langs[lang] += 1
            if lang not in ("JSON", "Markdown") and f.stat().st_size < 2_000_000:
                try:
                    lines[lang] += sum(1 for _ in f.open("rb"))
                except OSError:
                    pass
        if f.name in ("package.json", "Package.swift", "requirements.txt", "pyproject.toml", "Podfile", "render.yaml", "project.yml"):
            manifests.append(str(rel))
        if "test" in str(rel).lower() and lang in ("Swift", "TypeScript", "JavaScript", "Python"):
            tests.append(str(rel))
        if f.suffix == ".md" and len(rel.parts) == 1:
            docs.append(str(rel))
    return {
        "available": True, "path": str(p), "commit": git("rev-parse", "HEAD"), "commit_date": git("log", "-1", "--format=%cI"),
        "commit_subject": git("log", "-1", "--format=%s"), "files": sum(top.values()), "languages": dict(langs.most_common()),
        "lines_of_code": dict(lines.most_common()), "top_level": dict(top.most_common(40)), "manifests": sorted(manifests)[:80],
        "test_files": len(tests), "test_dirs": sorted({t.split('/')[0] for t in tests}), "root_docs": sorted(docs),
        "scanned_at": now_iso(),
    }


def ingest_inventory(conn: sqlite3.Connection, inv_path: Path | None = None, scan: dict | None = None) -> dict:
    path = Path(inv_path or INVENTORY_PATH)
    if not path.exists():
        return {"ok": False, "reason": f"{path} not found"}
    inv = json.loads(path.read_text())
    scan = scan if scan is not None else scan_repo()
    origin = "doddy_repo"
    with tx(conn):
        conn.execute("""INSERT INTO doddy_snapshots(commit_sha,analysed_at,inventory,scan,created_at) VALUES(?,?,?,?,?)
                        ON CONFLICT(commit_sha) DO UPDATE SET inventory=excluded.inventory, scan=excluded.scan, analysed_at=excluded.analysed_at""",
                     (inv["commit"], inv["analysed_at"], dumps(inv), dumps(scan), now_iso()))
        root = upsert_entity(conn, "product", "doddy", "DODDY", {"vendor": "DODDY", "region": "PL", "group": "Our product",
                             "product_type": "Mobile-first personal AI agent", "profiled": True, "is_self": True,
                             "official_urls": ["https://doddy.lol"], "repo": inv["repo"], "commit": inv["commit"]}, origin=origin)
        for a in inv.get("architecture", []):
            eid = upsert_entity(conn, "doddy_component", a["id"], a["component"], a, origin=origin)
            add_edge(conn, root, eid, "has_component", origin=origin)
            index_doc(conn, "doddy", eid, a["component"], a.get("description", ""), tags="doddy component " + " ".join(a.get("tech", [])))
        for c in inv.get("capabilities", []):
            eid = upsert_entity(conn, "doddy_capability", c["id"], c["name"], c, origin=origin)
            add_edge(conn, root, eid, "has_capability_impl", origin=origin, attrs={"status": c["status"]})
            add_edge(conn, eid, f"capability:{c['domain']}", "in_domain", origin=origin)
            index_doc(conn, "doddy", eid, c["name"], f"{c.get('description', '')} {c.get('notes', '')}",
                      tags=f"doddy capability {c['domain']} {c['status']}")
        for m in inv.get("missing_capabilities", []):
            eid = upsert_entity(conn, "doddy_gap", m["id"], m["title"], m, origin=origin)
            add_edge(conn, root, eid, "missing", origin=origin, weight={"high": 1.0, "medium": 0.6, "low": 0.3}.get(m.get("priority"), 0.5))
            add_edge(conn, eid, f"capability:{m['domain']}", "in_domain", origin=origin)
            index_doc(conn, "doddy", eid, m["title"], f"{m.get('description', '')} {m.get('rationale', '')}", tags=f"doddy gap {m['domain']}")
        for kind in ("limitations", "tech_debt", "reliability_risks"):
            for l in inv.get(kind, []):
                eid = upsert_entity(conn, "doddy_risk", l["id"], l["title"], {**l, "kind": kind}, origin=origin)
                add_edge(conn, root, eid, kind, origin=origin)
                index_doc(conn, "doddy", eid, l["title"], l.get("description", ""), tags=f"doddy {kind} {l.get('severity')}")
    return {"ok": True, "commit": inv["commit"], "capabilities": len(inv.get("capabilities", [])),
            "missing": len(inv.get("missing_capabilities", [])), "scan_available": scan.get("available")}


def latest(conn: sqlite3.Connection) -> dict | None:
    r = conn.execute("SELECT * FROM doddy_snapshots ORDER BY analysed_at DESC, created_at DESC LIMIT 1").fetchone()
    if not r:
        return None
    return {"commit": r["commit_sha"], "analysed_at": r["analysed_at"], "inventory": json.loads(r["inventory"]),
            "scan": json.loads(r["scan"])}


DOMAIN_FAILURES = {"memory": ["memory", "retrieval"], "autonomy": ["missed_proactive", "loops", "state"],
                   "execution": ["tool_execution", "auth", "loops"], "reliability": ["false_completion", "recovery", "state"],
                   "integrations": ["tool_selection", "tool_execution", "auth"], "transactions": ["permissions", "false_completion"],
                   "privacy_security": ["permissions"], "communication": ["communication"], "interaction": ["latency", "communication"],
                   "work": ["planning"], "collaboration": ["planning", "state"]}
DOMAIN_THEMES = {"memory": "memory", "autonomy": "proactivity", "transactions": "shopping_commerce", "communication": "phone_calls",
                 "integrations": "integrations", "privacy_security": "trust_privacy", "reliability": "reliability",
                 "interaction": "onboarding_ux", "work": "coding_work", "collaboration": "multi_agent", "execution": "reliability"}


def competitor_coverage(conn: sqlite3.Connection) -> dict[str, dict]:
    out: dict[str, dict] = {}
    rows = conn.execute("""SELECT id, name, json_extract(attrs,'$.domains') d FROM entities WHERE type='product'
                           AND json_extract(attrs,'$.profiled')=1 AND id!='product:doddy'""").fetchall()
    for r in rows:
        for dom, v in (json.loads(r["d"] or "{}") or {}).items():
            o = out.setdefault(dom, {"verified": [], "documented": [], "limited": [], "total": 0})
            o["total"] += 1
            st = (v or {}).get("status")
            if st in o:
                o[st].append(r["name"])
    return out


def recommendations(conn: sqlite3.Connection) -> list[dict]:
    snap = latest(conn)
    if not snap:
        return []
    inv = snap["inventory"]
    cov = competitor_coverage(conn)
    fm_counts = {r[0].split(":", 1)[1]: r[1] for r in conn.execute("SELECT dst, SUM(weight) FROM edges WHERE rel='exhibits_failure' GROUP BY dst")}
    theme_counts: Counter = Counter()
    for r in conn.execute("SELECT themes FROM feedback"):
        theme_counts.update(json.loads(r[0]))
    caps_by_dom: dict[str, list] = {}
    for c in inv.get("capabilities", []):
        caps_by_dom.setdefault(c["domain"], []).append(c)
    recs = []
    for m in inv.get("missing_capabilities", []):
        dom = m["domain"]
        c = cov.get(dom, {"verified": [], "documented": [], "total": 0})
        leaders = (c["verified"] + c["documented"])[:8]
        share = (len(c["verified"]) + len(c["documented"])) / c["total"] if c["total"] else 0
        fails = {f: fm_counts.get(f, 0) for f in DOMAIN_FAILURES.get(dom, [])}
        theme = DOMAIN_THEMES.get(dom)
        related = caps_by_dom.get(dom, [])
        files = sorted({p for x in related for p in x.get("evidence_paths", [])})[:10]
        prio = {"high": 3, "medium": 2, "low": 1}.get(m.get("priority"), 1)
        score = round(prio / 3 * 0.5 + share * 0.3 + min(1, sum(fails.values()) / 20) * 0.2, 3)
        recs.append({
            "id": m["id"], "title": m["title"], "domain": dom, "priority": m.get("priority"), "score": score,
            "problem": m.get("description"), "rationale": m.get("rationale"),
            "evidence": {
                "competitors_with_capability": leaders, "competitor_share": round(share, 2), "competitors_profiled": c["total"],
                "user_failure_reports": fails, "consumer_theme": theme, "consumer_theme_mentions": theme_counts.get(theme, 0),
            },
            "related_doddy_capabilities": [{"id": x["id"], "name": x["name"], "status": x["status"]} for x in related],
            "relevant_files": files,
            "technical_requirements": _requirements(dom),
            "alternatives": _alternatives(dom),
            "acceptance_criteria": _acceptance(dom, m["title"]),
            "evaluation_plan": f"Add Evaluation Lab tasks in category '{dom}'; run on DODDY and ≥2 competitors before and after; "
                               f"track trusted completion, false-completion rate and interventions.",
            "confidence": "medium" if c["total"] >= 20 else "low",
            "basis": "Deterministic join of DODDY inventory (commit " + snap["commit"][:8] + "), PAEval capability coverage and classified user reports.",
        })
    return sorted(recs, key=lambda r: -r["score"])


def _requirements(dom: str) -> list[str]:
    return {
        "memory": ["Typed memory store (episodic/semantic/procedural) with provenance and timestamps", "Consolidation + conflict detection job",
                   "User-visible memory inspector with edit/delete", "Retrieval eval on preference carry-over"],
        "autonomy": ["Durable workflow runtime with checkpoints and resumable steps", "Event triggers (calendar/email/location) with SLOs",
                     "Proactivity budget per category with feedback learning"],
        "transactions": ["Risk-tiered approval policy", "Idempotency keys for side effects", "Receipt/evidence capture for every transaction"],
        "execution": ["Sandboxed browser with persistent authenticated sessions", "Human handoff for 2FA/CAPTCHA", "Step/cost budgets"],
        "integrations": ["Connector contract tests", "OAuth token health monitoring", "Tool routing by capability"],
        "reliability": ["Post-condition verification before reporting success", "Typed error taxonomy + recovery strategies"],
        "communication": ["Channel abstraction (SMS/WhatsApp/iMessage/email)", "Outbound identity and consent policy"],
        "interaction": ["Cross-device session continuity", "Latency budget per turn"],
    }.get(dom, ["Define capability contract", "Add instrumentation and evaluation tasks"])


def _alternatives(dom: str) -> list[str]:
    return {
        "memory": ["Extend existing on-device SQLite FTS memory with semantic recall", "Server-side memory service (e.g. pgvector) synced to device",
                   "Adopt an open-source memory layer after licence/maintenance review (see Open-Source Radar)"],
        "autonomy": ["Extend the existing Postgres worker with checkpoints", "Adopt a durable-execution engine (Temporal/Inngest/DBOS)"],
        "execution": ["Server Playwright with session vault", "Partner computer-use API", "Defer: API-first integrations only"],
    }.get(dom, ["Build in-house", "Integrate a third-party provider", "Defer and monitor competitor evidence"])


def _acceptance(dom: str, title: str) -> list[str]:
    base = [f"'{title}' works end-to-end on a physical device in Polish and English",
            "Evaluation Lab tasks for this capability pass with trusted completion ≥ target and zero false completions",
            "Telemetry shows success rate, latency and cost per task"]
    return base


def draft_issue(rec: dict, commit: str) -> str:
    ev = rec["evidence"]
    lines = [
        f"## {rec['title']}", "", f"**Domain:** {rec['domain']} · **Priority:** {rec['priority']} · **Score:** {rec['score']} · "
        f"**Confidence:** {rec['confidence']}", "", "### Problem", rec.get("problem") or "", "", "### Evidence",
        f"- {len(ev['competitors_with_capability'])}/{ev['competitors_profiled']} profiled competitors document or show this domain "
        f"(e.g. {', '.join(ev['competitors_with_capability'][:5]) or 'none recorded'}) — source: PAEval capability records.",
        f"- Classified user failure reports in related modes: {ev['user_failure_reports']}",
        f"- Consumer theme '{ev['consumer_theme']}' mentions: {ev['consumer_theme_mentions']} (selected public reports; not representative)",
        "", "### Relevant files (commit " + commit[:8] + ")", *([f"- `{f}`" for f in rec["relevant_files"]] or ["- (none identified)"]),
        "", "### Technical requirements", *[f"- {x}" for x in rec["technical_requirements"]],
        "", "### Alternatives", *[f"- {x}" for x in rec["alternatives"]],
        "", "### Acceptance criteria", *[f"- [ ] {x}" for x in rec["acceptance_criteria"]],
        "", "### Evaluation plan", rec["evaluation_plan"], "",
        "_Draft generated by DODDY Intelligence OS. Not posted automatically; review before filing._",
    ]
    return "\n".join(lines)
