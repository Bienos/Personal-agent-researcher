"""Founder questions: the six questions a founder asks every morning, each
answered deterministically from stored data with links to the evidence and
the workspace that holds the detail. Nothing here is generated text: every
number is a count or a stored score, and every item carries its source."""
from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta, timezone

from . import analytics, doddy, opportunities, voice


def _since(days: int) -> str:
    return (datetime.now(timezone.utc) - timedelta(days=days)).replace(microsecond=0).isoformat()


def answers(conn: sqlite3.Connection) -> list[dict]:
    week_d = _since(7)[:10]
    out = []

    # 1. What changed this week?
    ev = analytics.timeline(conn, since=week_d)
    new_claims = conn.execute("""SELECT claim_type, COUNT(*) FROM claims WHERE created_at>=? AND extracted_by NOT LIKE 'paeval%'
                                 AND claim_type IN ('launch','pricing','capability','deprecation','security_incident','funding','limitation')
                                 GROUP BY 1 ORDER BY 2 DESC""", (_since(7),)).fetchall()
    sec = conn.execute("""SELECT text, source_url, entity_id FROM claims WHERE claim_type='security_incident' AND created_at>=?
                          ORDER BY verification<>'unverified' DESC, id DESC LIMIT 2""", (_since(7),)).fetchall()
    out.append({"id": "changed", "question": "What changed in the market this week?", "route": "/evolution",
                "headline": f"{len(ev)} dated product events in 7 days" + (f"; {sum(n for _, n in new_claims)} new typed claims from research and monitors" if new_claims else ""),
                "items": [{"text": f"{e['product']}: {e['title']}", "url": (e.get("links") or [[None]])[0][0], "category": e.get("category"),
                           "date": e["date"]} for e in ev[:4]]
                + [{"text": f"Security signal: {r['text'][:160]}", "url": r["source_url"], "category": "third_party_report"} for r in sec],
                "basis": "Dated events from PAEval history pages and vendor feeds; claims extracted by the rule extractor from monitored sources."})

    # 2. Who is moving fastest?
    vel = analytics.velocity(conn)[:3]
    out.append({"id": "fastest", "question": "Which competitors are moving fastest?", "route": "/market",
                "headline": ", ".join(f"{v['product']} ({v['events_30d']} events / 30d)" for v in vel) or "No dated events yet",
                "items": [{"text": f"{v['product']}: {v['events_30d']} events in 30 days, {v['events_90d']} in 90"
                           + (f" (×{v['acceleration']} vs prior 60-day rate)" if v["acceleration"] is not None else " (no earlier events tracked: no baseline)"),
                           "route": f"/competitors/{v['product_id'].split(':', 1)[1]}"} for v in vel],
                "basis": "Count of dated product events; volume of shipping, not quality."})

    # 3. What do users complain about?
    cl = voice.latest(conn, "complaint")[:3]
    out.append({"id": "complaints", "question": "What are users of personal agents complaining about?", "route": "/consumers",
                "headline": "; ".join(f"“{c['label']}” ({c['size']} statements)" for c in cl) or "Not enough complaint statements to cluster yet",
                "items": [{"text": f"{c['label']} — e.g. “{c['examples'][0]['text'][:140]}”", "url": c["examples"][0]["url"],
                           "category": "user_experience"} for c in cl if c.get("examples")],
                "basis": "Clusters of collected public complaint statements; counts are what was collected, not prevalence."})

    # 4. What should DODDY build next?
    recs = doddy.recommendations(conn)[:3]
    opp = opportunities.list_scored(conn)[:2]
    out.append({"id": "build", "question": "What should DODDY build or fix next?", "route": "/doddy",
                "headline": recs[0]["title"] if recs else "Run the DODDY repository scan to get recommendations",
                "items": [{"text": f"[{r['priority']}] {r['title']}", "route": "/doddy"} for r in recs]
                + [{"text": f"Opportunity: {o['title']} (score {o['score']:.2f}, hypothesis)", "route": "/opportunities"} for o in opp],
                "basis": "Recommendations combine DODDY's own inventory with competitor coverage and user-reported failure modes; opportunities are hypotheses until tested."})

    # 5. What is commoditising vs differentiating?
    conv = analytics.convergence(conn)
    com = [c for c in conv if c["signal"] == "commoditising"]
    dif = sorted([c for c in conv if c["signal"] == "differentiating"], key=lambda c: c["share"])
    out.append({"id": "convergence", "question": "Where are competitors converging, and where can we differentiate?", "route": "/capabilities",
                "headline": (f"Table stakes: {', '.join(c['domain'] for c in com)}. " if com else "No domain is documented by ≥60% of profiled products. ")
                + (f"Least covered: {', '.join(c['domain'] for c in dif[:3])}" if dif else ""),
                "items": [{"text": f"{c['domain']}: {c['supported']}/{c['profiled']} profiled products document it ({round(c['share'] * 100)}%)",
                           "route": "/capabilities"} for c in sorted(conv, key=lambda c: -c["share"])[:4]],
                "basis": "Share of profiled products with documented or verified support per capability domain (PAEval statuses). Documented ≠ works well."})

    # 6. What is uncertain, and what will happen next?
    contra = conn.execute("SELECT COUNT(*) FROM contradictions WHERE status='open'").fetchone()[0]
    top_q = conn.execute("""SELECT id, question, voi FROM research_questions WHERE status='open' ORDER BY COALESCE(voi, priority) DESC LIMIT 2""").fetchall()
    fc = conn.execute("""SELECT p.statement, p.probability, p.method, p.resolve_by FROM predictions p WHERE p.resolved_at IS NULL AND p.method IS NOT NULL
                         ORDER BY p.resolve_by, ABS(p.probability-0.5) DESC LIMIT 2""").fetchall()
    out.append({"id": "uncertain", "question": "What don't we know yet, and what do we expect next?", "route": "/research-ops",
                "headline": f"{contra} open contradictions; top open question: {top_q[0]['question'][:120] if top_q else 'none'}",
                "items": [{"text": f"Open question (VOI {q['voi'] if q['voi'] is not None else '—'}): {q['question']}", "route": "/research-ops"} for q in top_q]
                + [{"text": f"Forecast {round(f['probability'] * 100)}% ({f['method']}): {f['statement']}", "route": "/evolution", "category": "prediction"} for f in fc],
                "basis": "Questions ranked by value of information; forecasts are base-rate predictions with stated methods, scored when they resolve."})
    return out

