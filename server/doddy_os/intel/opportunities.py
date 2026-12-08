"""Opportunity discovery with transparent, adjustable scoring.

Every factor is 0..1, carries a `basis` string explaining exactly how it was
computed, and is flagged `assumption=True` when it is an analyst prior rather
than measured from data. Opportunities are hypotheses until an experiment
validates them (status field)."""
from __future__ import annotations

import json
import sqlite3
from collections import Counter

from ..db import dumps, now_iso, tx
from .analytics import CAP_DOMAINS, products
from .doddy import DOMAIN_FAILURES, DOMAIN_THEMES, latest

DEFAULT_WEIGHTS = {"demand": 0.16, "severity": 0.12, "frequency": 0.10, "alternatives_gap": 0.10, "competitive_pressure": 0.08,
                   "feasibility": 0.12, "commercial": 0.10, "strategic_fit": 0.12, "effort": 0.05, "confidence": 0.05}
INVERTED = {"competitive_pressure", "effort"}  # higher raw value → lower score
LABELS = {"autonomy": "Reliable background & proactive execution", "execution": "Trusted browser / device execution",
          "communication": "Calls & messaging on the user's behalf", "integrations": "Deep personal-app integrations",
          "memory": "Durable, inspectable personal memory", "interaction": "Voice-first, mobile-native interaction",
          "work": "Research & deliverables", "transactions": "Safe transactions & bookings",
          "collaboration": "Family / shared-task agent", "reliability": "Verified completion (no false 'done')",
          "privacy_security": "Transparent permissions & audit"}
# Analyst priors — explicit assumptions, adjustable in the UI.
COMMERCIAL_PRIOR = {"transactions": 0.8, "autonomy": 0.75, "communication": 0.7, "memory": 0.65, "reliability": 0.7,
                    "integrations": 0.6, "execution": 0.6, "interaction": 0.55, "work": 0.5, "collaboration": 0.55, "privacy_security": 0.45}
FIT_PRIOR = {"interaction": 0.9, "communication": 0.85, "memory": 0.85, "autonomy": 0.8, "reliability": 0.8, "transactions": 0.7,
             "integrations": 0.7, "privacy_security": 0.65, "collaboration": 0.6, "execution": 0.55, "work": 0.45}


def score(factors: dict, weights: dict | None = None) -> float:
    w = weights or DEFAULT_WEIGHTS
    tot = sum(w.values()) or 1
    s = 0.0
    for k, wt in w.items():
        v = (factors.get(k) or {}).get("value", 0.0)
        s += wt * ((1 - v) if k in INVERTED else v)
    return round(s / tot, 4)


def generate(conn: sqlite3.Connection) -> dict:
    ps = [p for p in products(conn) if p["profiled"] and not p["is_self"]]
    n = len(ps) or 1
    themes_all: Counter = Counter()
    themes_neg: Counter = Counter()
    for r in conn.execute("SELECT themes, polarity FROM feedback"):
        t = json.loads(r[0])
        themes_all.update(t)
        if (r[1] or 0) < 0:
            themes_neg.update(t)
    fm = {r[0].split(":", 1)[1]: r[1] for r in conn.execute("SELECT dst, SUM(weight) FROM edges WHERE rel='exhibits_failure' GROUP BY dst")}
    max_theme = max(themes_all.values() or [1])
    max_fail = max(fm.values() or [1])
    snap = latest(conn)
    inv = snap["inventory"] if snap else {}
    d_caps = Counter(c["domain"] for c in inv.get("capabilities", []) if c["status"] in ("implemented", "partial"))
    d_gaps = {m["domain"]: m for m in inv.get("missing_capabilities", [])}
    majors = [p for p in ps if p["group"] == "Major commercial products"] or ps
    opps = []
    for d in CAP_DOMAINS:
        theme = DOMAIN_THEMES.get(d)
        mentions = themes_all.get(theme, 0)
        neg = themes_neg.get(theme, 0)
        fails = sum(fm.get(f, 0) for f in DOMAIN_FAILURES.get(d, []))
        sup = [p["name"] for p in ps if p["domains"].get(d) in ("verified", "documented")]
        verified = [p["name"] for p in ps if p["domains"].get(d) == "verified"]
        maj_sup = sum(1 for p in majors if p["domains"].get(d) in ("verified", "documented")) / max(1, len(majors))
        has = d_caps.get(d, 0)
        gap = d_gaps.get(d)
        evidence_n = mentions + fails + len(sup)
        f = {
            "demand": {"value": round(mentions / max_theme, 3), "basis": f"{mentions} selected user reports tagged '{theme}' (max theme = {max_theme})"},
            "severity": {"value": round(min(1, (neg / max(1, mentions)) * 0.6 + fails / max_fail * 0.4), 3),
                         "basis": f"{neg}/{mentions} negative; {fails} reports in related failure modes"},
            "frequency": {"value": round(min(1, fails / max_fail), 3), "basis": f"{fails} failure-mode reports across products"},
            "alternatives_gap": {"value": round(1 - len(verified) / n, 3),
                                 "basis": f"only {len(verified)}/{n} products independently verified in this domain"},
            "competitive_pressure": {"value": round(maj_sup, 3), "basis": f"{maj_sup:.0%} of major products document/verify this domain"},
            "feasibility": {"value": round(min(1, 0.35 + 0.12 * has), 3),
                            "basis": f"DODDY has {has} implemented/partial capabilities in this domain (inventory {snap['commit'][:8] if snap else 'n/a'})"},
            "commercial": {"value": COMMERCIAL_PRIOR.get(d, 0.5), "basis": "analyst prior (assumption) – adjust in UI", "assumption": True},
            "strategic_fit": {"value": FIT_PRIOR.get(d, 0.5), "basis": "analyst prior for a Polish-first, mobile, voice agent (assumption)", "assumption": True},
            "effort": {"value": {"high": 0.7, "medium": 0.5, "low": 0.3}.get((gap or {}).get("priority"), 0.4 if has else 0.6),
                       "basis": "inferred from DODDY gap priority / existing implementation (assumption)", "assumption": True},
            "confidence": {"value": round(min(1, evidence_n / 60), 3), "basis": f"{evidence_n} evidence items in total"},
        }
        evidence = [{"type": "competitor_coverage", "text": f"{len(sup)}/{n} profiled products document or show support", "examples": sup[:10]},
                    {"type": "consumer", "text": f"{mentions} reports mention {theme} ({neg} negative)"},
                    {"type": "failures", "text": f"related failure modes: " + ", ".join(f"{k}={fm.get(k, 0)}" for k in DOMAIN_FAILURES.get(d, []))}]
        if gap:
            evidence.append({"type": "doddy_gap", "text": f"DODDY missing: {gap['title']} ({gap.get('priority')})"})
        counter = []
        if maj_sup >= 0.6:
            counter.append(f"Crowded: {maj_sup:.0%} of major products already cover this — differentiation must come from reliability/locale, not presence.")
        if mentions < 5:
            counter.append("Thin consumer evidence (<5 reports) — demand not established.")
        opps.append({
            "id": f"domain:{d}", "title": LABELS.get(d, d), "kind": "capability_gap", "domain": d,
            "description": f"Opportunity in '{d}': demand and failure evidence vs. competitor coverage and DODDY readiness.",
            "factors": f, "evidence": evidence, "counter_evidence": counter,
            "experiments": [f"Run 10 Evaluation Lab tasks in '{d}' on DODDY vs. top-2 competitors; target trusted completion ≥ 70%",
                            f"Fake-door test in DODDY app for '{LABELS.get(d, d)}' with 200 Polish users; measure opt-in rate",
                            "Interview 8 target users on the last time this job failed for them"],
        })
    # geographic opportunity: Poland
    pl = [p for p in ps if (p["region"] or "").upper() in ("PL", "POLAND")]
    pl_mentions = conn.execute("SELECT COUNT(*) FROM observations WHERE valid_to IS NULL AND attribute LIKE 'capability:%' AND (value LIKE '%Poland%' OR value LIKE '%Polish%')").fetchone()[0]
    opps.append({
        "id": "geo:poland", "title": "Poland-first personal agent (language, local services, BLIK, KSeF)", "kind": "geographic",
        "domain": "access", "description": "Few tracked agents are built for Polish users or integrate Polish services.",
        "factors": {
            "demand": {"value": 0.5, "basis": "no direct Polish demand data yet (assumption) – research question queued", "assumption": True},
            "severity": {"value": 0.5, "basis": "unknown (assumption)", "assumption": True},
            "frequency": {"value": 0.5, "basis": "unknown (assumption)", "assumption": True},
            "alternatives_gap": {"value": round(max(0.0, 1 - len(pl) / 5), 3), "basis": f"{len(pl)} tracked products from Poland (5+ would mean no gap)"},
            # no record mentioning Poland is missing data, not proof of no competition: neutral prior, flagged
            "competitive_pressure": ({"value": round(min(1, pl_mentions / 40), 3), "basis": f"{pl_mentions} capability records mention Poland/Polish"}
                                     if pl_mentions else {"value": 0.5, "assumption": True,
                                                          "basis": "no tracked record mentions Poland/Polish: unknown, scored neutral (assumption)"}),
            "feasibility": {"value": 0.8, "basis": "DODDY is Polish-first per inventory (BLIK drafts, KSeF modelled, Polish voice); analyst estimate", "assumption": True},
            "commercial": {"value": 0.55, "basis": "smaller market than US; lower willingness to pay (assumption)", "assumption": True},
            "strategic_fit": {"value": 0.95, "basis": "core positioning", "assumption": True},
            "effort": {"value": 0.4, "basis": "existing Polish integrations reduce effort (assumption)", "assumption": True},
            "confidence": {"value": 0.3, "basis": "limited evidence (analyst estimate)", "assumption": True},
        },
        "evidence": [{"type": "competitor_coverage", "text": f"Polish products tracked: {', '.join(p['name'] for p in pl) or 'none'}"}],
        "counter_evidence": ["Global agents (Muse, dots, Gemini) may localise quickly; check regional launch velocity."],
        "experiments": ["Track regional launches of top-5 agents in PL/EU monthly", "Polish-language task suite in the Evaluation Lab"],
    })
    with tx(conn):
        for o in opps:
            conn.execute("""INSERT INTO opportunities(id,title,kind,description,factors,evidence,counter_evidence,experiments,origin,updated_at)
                            VALUES(?,?,?,?,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET title=excluded.title, description=excluded.description,
                            factors=excluded.factors, evidence=excluded.evidence, counter_evidence=excluded.counter_evidence,
                            experiments=excluded.experiments, updated_at=excluded.updated_at""",
                         (o["id"], o["title"], o["kind"], o["description"], dumps(o["factors"]), dumps(o["evidence"]),
                          dumps(o["counter_evidence"]), dumps(o["experiments"]), "opportunity_engine", now_iso()))
    return {"generated": len(opps)}


def list_scored(conn: sqlite3.Connection, weights: dict | None = None) -> list[dict]:
    out = []
    for r in conn.execute("SELECT * FROM opportunities"):
        o = dict(r)
        for k in ("factors", "evidence", "counter_evidence", "experiments"):
            o[k] = json.loads(o[k])
        o["score"] = score(o["factors"], weights)
        out.append(o)
    return sorted(out, key=lambda x: -x["score"])
