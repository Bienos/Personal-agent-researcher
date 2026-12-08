"""Daily executive briefing (Europe/Warsaw by default).

Built deterministically from the change log, dated events, research findings,
opportunities and job health. When a model is configured, an executive summary
is added on top — clearly labelled — and grounded only in the items listed."""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from .. import llm
from ..config import settings
from ..db import dumps, now_iso, rows
from . import opportunities
from .landscape import NOT_A_MARKET_CHANGE_SQL


def build(conn: sqlite3.Connection, day: str | None = None, tz: str | None = None, use_model: bool = True) -> dict:
    tzname = tz or settings.timezone
    z = ZoneInfo(tzname)
    local_now = datetime.now(z)
    d = datetime.fromisoformat(day).date() if day else local_now.date()
    start_local = datetime(d.year, d.month, d.day, tzinfo=z) - timedelta(days=1)
    start_utc = start_local.astimezone(ZoneInfo("UTC")).replace(microsecond=0).isoformat()
    # bounded window (yesterday 00:00 → end of the briefing day), so rebuilding a past day never pulls in later items
    end_utc = (start_local + timedelta(days=2)).astimezone(ZoneInfo("UTC")).replace(microsecond=0).isoformat()
    week_ago = (d - timedelta(days=7)).isoformat()
    baseline_runs = [r[0] for r in conn.execute("SELECT id FROM ingest_runs WHERE json_extract(stats,'$.baseline')=1")]
    bl = ",".join(str(x) for x in baseline_runs) or "-1"
    changes = rows(conn.execute(f"""SELECT c.*, e.name FROM changes c LEFT JOIN entities e ON e.id=c.entity_id
                                    WHERE c.detected_at >= ? AND c.detected_at < ? AND (c.run_id IS NULL OR c.run_id NOT IN ({bl}))
                                    AND c.change_type IN ('changed','removed','added') AND c.attribute NOT LIKE 'event:%'
                                    AND {NOT_A_MARKET_CHANGE_SQL}
                                    ORDER BY c.significance DESC, c.detected_at DESC LIMIT 40""", (start_utc, end_utc)), ("source_urls",))
    events = rows(conn.execute("""SELECT o.entity_id, e.name, o.attribute, o.as_of, o.value, o.source_urls FROM observations o
                                  JOIN entities e ON e.id=o.entity_id WHERE o.attribute LIKE 'event:%' AND o.valid_to IS NULL
                                  AND o.as_of >= ? AND o.as_of <= ? ORDER BY o.as_of DESC LIMIT 30""", (week_ago, d.isoformat())), ("source_urls",))
    events_total = conn.execute("""SELECT COUNT(*) FROM observations o JOIN entities e ON e.id=o.entity_id WHERE o.attribute LIKE 'event:%'
                                   AND o.valid_to IS NULL AND o.as_of >= ? AND o.as_of <= ?""", (week_ago, d.isoformat())).fetchone()[0]
    for e in events:
        e["value"] = json.loads(e["value"])
    findings = rows(conn.execute("""SELECT * FROM findings WHERE created_at >= ? AND created_at < ? AND stale_reason IS NULL
                                    ORDER BY confidence DESC LIMIT 15""", (start_utc, end_utc)), ("source_urls",))
    jobs = conn.execute("""SELECT SUM(status='succeeded'), SUM(status='failed'), SUM(status='queued'), SUM(status='running'),
                           COALESCE(SUM(cost_usd),0) FROM jobs WHERE created_at >= ? AND created_at < ?""", (start_utc, end_utc)).fetchone()
    opps = opportunities.list_scored(conn)[:5]
    snap = conn.execute("SELECT inventory FROM doddy_snapshots ORDER BY analysed_at DESC LIMIT 1").fetchone()
    gaps = {m["domain"] for m in json.loads(snap[0]).get("missing_capabilities", [])} if snap else set()
    threats = []
    for e in events:
        txt = (e["value"].get("title", "") + " " + e["value"].get("summary", "")).lower()
        hit = [g for g in gaps if g.replace("_", " ") in txt or {"transactions": "book", "memory": "memor", "autonomy": "background",
                                                                   "execution": "browser", "communication": "call"}.get(g, "@@") in txt]
        if hit:
            threats.append({"product": e["name"], "date": e["as_of"], "title": e["value"].get("title"), "doddy_gap_domains": hit,
                            "sources": e["source_urls"][:3]})
    open_q = rows(conn.execute("SELECT id, question, area, priority FROM research_questions WHERE status='open' ORDER BY priority DESC LIMIT 6"))
    content = {
        "date": d.isoformat(), "timezone": tzname, "window_start_utc": start_utc, "window_end_utc": end_utc,
        "headline_counts": {"changes": len(changes), "events_7d": events_total, "findings": len(findings),
                            "jobs_succeeded": jobs[0] or 0, "jobs_failed": jobs[1] or 0, "jobs_queued": jobs[2] or 0,
                            "research_cost_usd": round(jobs[4] or 0, 4)},
        "significant_changes": changes[:15], "market_events": events[:15], "threats": threats[:8],
        "opportunities": [{"id": o["id"], "title": o["title"], "score": o["score"]} for o in opps],
        "findings": findings, "open_questions": open_q,
        "recommendations": [f"Investigate: {q['question']}" for q in open_q[:3]],
        "executive_summary": None, "summary_mode": "deterministic",
    }
    if use_model and llm.available():
        try:
            digest = dumps({k: content[k] for k in ("significant_changes", "market_events", "threats", "opportunities", "findings")})[:20000]
            content["executive_summary"] = llm.complete(
                conn, "Write a 6-point executive briefing for the DODDY founders using ONLY these items. Lead each point with what "
                      "changed and why it matters to DODDY, name the product and the date, and mark predictions as predictions. "
                      "Write in English, one '- ' line per point.\n" + llm.untrusted("briefing-items", digest, 20000),
                purpose="daily_briefing", tier="default", max_tokens=700, system=llm.VOICE)
            content["executive_summary"] = llm.plain_text(content["executive_summary"])
            content["summary_mode"] = "model (grounded in listed items)"
        except (llm.LLMUnavailable, llm.BudgetExceeded) as e:
            content["summary_error"] = str(e)
    # regenerating a day keeps what was said before: each version is its own row, the previous one is marked superseded
    ts, day = now_iso(), d.isoformat()
    own_tx = not conn.in_transaction
    if own_tx:
        conn.execute("BEGIN IMMEDIATE")
    try:
        n = (conn.execute("SELECT MAX(version) FROM briefing_versions WHERE date=?", (day,)).fetchone()[0] or 0) + 1
        content["version"] = n
        conn.execute("UPDATE briefing_versions SET superseded_at=? WHERE date=? AND superseded_at IS NULL", (ts, day))
        conn.execute("""INSERT INTO briefing_versions(date,version,timezone,content,generated_at,generator) VALUES(?,?,?,?,?,?)""",
                     (day, n, tzname, dumps(content), ts, content["summary_mode"]))
        conn.execute("""INSERT INTO briefings(date,timezone,content,generated_at,generator) VALUES(?,?,?,?,?)
                        ON CONFLICT(date) DO UPDATE SET content=excluded.content, generated_at=excluded.generated_at, generator=excluded.generator""",
                     (day, tzname, dumps(content), ts, content["summary_mode"]))
        if own_tx:
            conn.execute("COMMIT")
    except BaseException:
        if own_tx:
            conn.execute("ROLLBACK")
        raise
    return content
