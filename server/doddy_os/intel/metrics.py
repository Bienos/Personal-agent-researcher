"""Research-system self-measurement and controlled improvement proposals.

Proposals are generated from measured metrics. Any proposal touching
permissions, security policy or evaluation criteria is flagged `guarded` and
can only be promoted by a human (API enforces this)."""
from __future__ import annotations

import json
import sqlite3

from ..db import dumps, now_iso
from ..research.areas import AREAS

GUARDED_AREAS = {"permissions", "security", "evaluation_criteria"}


def compute(conn: sqlite3.Connection, persist: bool = True) -> dict:
    jobs = conn.execute("""SELECT COUNT(*), SUM(status='succeeded'), SUM(status='failed'), COALESCE(SUM(cost_usd),0)
                           FROM jobs WHERE kind='research'""").fetchone()
    res = [json.loads(r[0]) for r in conn.execute("SELECT result FROM jobs WHERE kind='research' AND status='succeeded' AND result IS NOT NULL")]
    srcs = sum(r.get("metrics", {}).get("sources", 0) for r in res)
    new = sum(r.get("metrics", {}).get("new_sources", 0) for r in res)
    dup = sum(r.get("metrics", {}).get("duplicates", 0) for r in res)
    # runs recorded before raw_results existed fall back to their source count (the ratio is then a source-level novelty)
    raw = sum(r.get("metrics", {}).get("raw_results") or r.get("metrics", {}).get("sources", 0) for r in res)
    by_area: dict[str, dict] = {}
    for r in res:
        a = by_area.setdefault(r.get("area", "?"), {"runs": 0, "new_sources": 0, "sources": 0})
        a["runs"] += 1
        a["new_sources"] += r.get("metrics", {}).get("new_sources", 0)
        a["sources"] += r.get("metrics", {}).get("sources", 0)
    f = conn.execute("""SELECT COUNT(*), SUM(json_array_length(source_urls)=0), SUM(json_array_length(contradicts)>0),
                        AVG(confidence) FROM findings""").fetchone()
    q = conn.execute("""SELECT COALESCE(AVG(quality),0), COUNT(*) FROM sources""").fetchone()
    pred = conn.execute("""SELECT COUNT(*), SUM(outcome='correct'), SUM(outcome='incorrect'), SUM(outcome='partial') FROM predictions
                           WHERE outcome IS NOT NULL""").fetchone()
    dec = conn.execute("SELECT COUNT(*), SUM(status='reviewed') FROM decisions").fetchone()
    fresh = conn.execute("""SELECT COUNT(*) FROM sources WHERE retrieved_at >= date('now','-30 day') OR first_seen >= date('now','-30 day')""").fetchone()[0]
    covered = {r[0] for r in conn.execute("SELECT DISTINCT area FROM research_questions WHERE status IN ('answered','investigating')")}
    m = {
        "research_runs": jobs[0], "research_succeeded": jobs[1] or 0, "research_failed": jobs[2] or 0, "research_cost_usd": round(jobs[3], 4),
        "sources_collected": srcs, "unique_new_sources": new, "duplicate_discoveries": dup,
        # same definition as each run's metrics.information_gain: new relevant sources per raw provider result
        "information_gain": round(new / raw, 3) if raw else None, "source_novelty": round(new / srcs, 3) if srcs else None,
        "duplicate_rate": round(dup / (srcs + dup), 3) if (srcs + dup) else None,
        "findings": f[0], "unsupported_claim_rate": round((f[1] or 0) / f[0], 3) if f[0] else None,
        "contradictions_found": f[2] or 0, "mean_finding_confidence": round(f[3], 3) if f[3] else None,
        "mean_source_quality": round(q[0], 3), "sources_total": q[1], "fresh_sources_30d": fresh,
        # hit rate is the share of resolved predictions that came true (depends on how bold they were);
        # forecast skill is the Brier score per method, reported by /api/forecasts — never one blended number
        "prediction_hit_rate": round((pred[1] or 0) / pred[0], 3) if pred[0] else None, "predictions_resolved": pred[0],
        "decisions": dec[0], "decisions_reviewed": dec[1] or 0,
        "cost_per_new_source": round(jobs[3] / new, 4) if new else None,
        "by_area": by_area, "blind_spots": sorted(set(AREAS) - covered - {"research_gaps"}),
    }
    from ..research import review
    rs = review.stats(conn)
    # precision per extractor version, from human verdicts only (never blended across versions)
    m["extractor_precision"] = {k: {x: v.get(x) for x in ("reviewed", "correct", "precision", "ci95", "gate")} for k, v in rs["extractors"].items()}
    m["current_extractor"] = rs["current_extractor"]
    if persist:
        conn.execute("INSERT INTO research_metrics(at,window,metrics) VALUES(?,?,?)", (now_iso(), "all", dumps(m)))
    return m


def propose(conn: sqlite3.Connection, m: dict | None = None) -> list[dict]:
    m = m or compute(conn, persist=False)
    props = []
    for area, a in (m.get("by_area") or {}).items():
        if a["runs"] >= 2 and a["sources"] and a["new_sources"] / a["sources"] < 0.1:
            props.append(("source_selection", f"Reduce monitoring frequency or change providers for '{area}'",
                          f"information gain {a['new_sources']}/{a['sources']} over {a['runs']} runs"))
    if m.get("duplicate_rate") and m["duplicate_rate"] > 0.3:
        props.append(("deduplication", "Tighten near-duplicate threshold from 0.6 to 0.5 Jaccard", f"duplicate rate {m['duplicate_rate']}"))
    for b in m.get("blind_spots", [])[:5]:
        props.append(("coverage", f"Schedule first investigation for blind spot '{b}'", "area never investigated"))
    cur = (m.get("extractor_precision") or {}).get(m.get("current_extractor") or "")
    if cur and cur.get("gate") == "fail":
        props.append(("extraction", f"Revise extractor {m['current_extractor']}: reviewed precision is below the gate",
                      f"precision {cur['precision']} (95% CI {cur['ci95']}) on {cur['reviewed']} human-reviewed claims"))
    if m.get("unsupported_claim_rate") and m["unsupported_claim_rate"] > 0:
        props.append(("evaluation_criteria", "Reject findings without sources at write time", f"unsupported claim rate {m['unsupported_claim_rate']}"))
    out = []
    for area, proposal, why in props:
        exists = conn.execute("SELECT 1 FROM improvement_proposals WHERE proposal=? AND status IN ('proposed','evaluating')", (proposal,)).fetchone()
        if exists:
            continue
        guarded = int(area in GUARDED_AREAS)
        conn.execute("""INSERT INTO improvement_proposals(area,proposal,rationale,baseline,status,guarded,created_at,updated_at)
                        VALUES(?,?,?,?,?,?,?,?)""", (area, proposal, why, dumps(m), "proposed", guarded, now_iso(), now_iso()))
        out.append({"area": area, "proposal": proposal, "rationale": why, "guarded": bool(guarded)})
    return out
