"""Deterministic analytics over the knowledge store (no models involved)."""
from __future__ import annotations

import json
import sqlite3
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta, timezone

from ..db import rows
from .taxonomy import FAILURE_MODES, THEMES

STATUS_ORDER = ["verified", "documented", "partial", "limited", "planned", "stale", "unsupported", "undisclosed", "unknown"]
CAP_DOMAINS = ["autonomy", "execution", "communication", "integrations", "memory", "interaction", "work", "transactions",
               "collaboration", "reliability", "privacy_security"]


def products(conn: sqlite3.Connection, include_self: bool = True) -> list[dict]:
    out = []
    for r in conn.execute("SELECT id, name, attrs, first_seen, last_seen FROM entities WHERE type='product' ORDER BY name"):
        a = json.loads(r["attrs"])
        if not include_self and a.get("is_self"):
            continue
        ev = conn.execute("SELECT COUNT(*), MAX(as_of) FROM observations WHERE entity_id=? AND attribute LIKE 'event:%'", (r["id"],)).fetchone()
        fb = conn.execute("SELECT COUNT(*), SUM(polarity<0), SUM(polarity>0) FROM feedback WHERE product_id=?", (r["id"].split(":", 1)[1],)).fetchone()
        out.append({"id": r["id"], "slug": r["id"].split(":", 1)[1], "name": r["name"], "vendor": a.get("vendor"), "region": a.get("region"),
                    "group": a.get("group"), "type": a.get("product_type"), "profiled": a.get("profiled"), "price": a.get("price"),
                    "scores": a.get("scores", {}), "domains": {k: (v or {}).get("status") for k, v in (a.get("domains") or {}).items()},
                    "tiers": a.get("tiers", {}), "fact_count": a.get("fact_count", 0), "events": ev[0], "last_event": ev[1],
                    "feedback": fb[0], "feedback_negative": fb[1] or 0, "feedback_positive": fb[2] or 0,
                    "is_self": bool(a.get("is_self")), "paeval_url": a.get("paeval_url"), "official_urls": a.get("official_urls", [])})
    return out


def capability_matrix(conn: sqlite3.Connection) -> dict:
    ps = [p for p in products(conn) if p["profiled"]]
    adoption = {}
    for d in CAP_DOMAINS:
        c = Counter(p["domains"].get(d) or "unknown" for p in ps if not p["is_self"])
        adoption[d] = dict(c)
    return {"domains": CAP_DOMAINS, "products": ps, "adoption": adoption, "status_order": STATUS_ORDER}


def product_detail(conn: sqlite3.Connection, pid: str) -> dict | None:
    e = conn.execute("SELECT * FROM entities WHERE id=?", (pid,)).fetchone()
    if not e:
        return None
    obs = rows(conn.execute("""SELECT id, attribute, key, value, category, status, tier, confidence, source_urls, as_of, valid_from, valid_to, extra
                               FROM observations WHERE entity_id=? ORDER BY attribute, valid_from""", (pid,)), ("source_urls", "extra"))
    current = [o for o in obs if o["valid_to"] is None]
    history = [o for o in obs if o["valid_to"] is not None]
    for o in current + history:
        if o["attribute"].startswith("event:") or o["attribute"].startswith("domain:"):
            try:
                o["value"] = json.loads(o["value"])
            except ValueError:
                pass
    slug = pid.split(":", 1)[1]
    scores = rows(conn.execute("SELECT * FROM scores WHERE product_id=? ORDER BY benchmark_id, valid_from", (slug,)))
    fb = rows(conn.execute("SELECT * FROM feedback WHERE product_id=? ORDER BY COALESCE(date, checked_at) DESC", (slug,)), ("themes", "failure_modes"))
    edges = rows(conn.execute("""SELECT e.rel, e.dst AS other, e.weight, x.name, x.type FROM edges e LEFT JOIN entities x ON x.id=e.dst WHERE e.src=?
                                 UNION ALL SELECT e.rel, e.src, e.weight, x.name, x.type FROM edges e LEFT JOIN entities x ON x.id=e.src WHERE e.dst=?""",
                                 (pid, pid)))
    studies = rows(conn.execute("""SELECT id, title, url, published, summary FROM documents WHERE kind='study'
                                   AND EXISTS (SELECT 1 FROM json_each(json_extract(attrs,'$.product_ids')) WHERE value=?)""", (slug,)))
    from .landscape import NOT_A_MARKET_CHANGE_SQL  # landscape bookkeeping, first reads and re-assessments are not product changes
    changes = rows(conn.execute(f"""SELECT * FROM changes c WHERE c.entity_id=? AND {NOT_A_MARKET_CHANGE_SQL}
                                    ORDER BY COALESCE(c.event_date, c.detected_at) DESC LIMIT 200""", (pid,)), ("source_urls",))
    return {"entity": {**dict(e), "attrs": json.loads(e["attrs"])}, "current": current, "history": history, "scores": scores,
            "feedback": fb, "edges": edges, "studies": studies, "changes": changes}


def timeline(conn: sqlite3.Connection, product_ids: list[str] | None = None, since: str | None = None) -> list[dict]:
    q = """SELECT o.entity_id, e.name, o.attribute, o.as_of, o.value, o.category, o.source_urls FROM observations o
           JOIN entities e ON e.id=o.entity_id WHERE o.attribute LIKE 'event:%' AND o.valid_to IS NULL"""
    args: list = []
    if product_ids:
        q += f" AND o.entity_id IN ({','.join('?' * len(product_ids))})"
        args += product_ids
    if since:
        q += " AND o.as_of >= ?"
        args.append(since)
    out = []
    for r in conn.execute(q + " ORDER BY o.as_of DESC LIMIT 2000", args):
        v = json.loads(r["value"])
        out.append({"product_id": r["entity_id"], "product": r["name"], "group": r["attribute"].split(":", 1)[1], "date": r["as_of"],
                    "title": v.get("title"), "summary": v.get("summary"), "tag": v.get("tag"), "scope": v.get("scope"),
                    "links": v.get("links", []), "category": r["category"]})
    return out


def velocity(conn: sqlite3.Connection, days: int = 90) -> list[dict]:
    """Release/news velocity per product: dated events in windows (30/90 days)."""
    today = datetime.now(timezone.utc).date()
    c30, c90, kinds = Counter(), Counter(), defaultdict(Counter)
    names = {}
    for r in conn.execute("""SELECT o.entity_id, e.name, o.attribute, o.as_of FROM observations o JOIN entities e ON e.id=o.entity_id
                             WHERE o.attribute LIKE 'event:%' AND o.valid_to IS NULL AND o.as_of IS NOT NULL"""):
        try:
            d = date.fromisoformat(r["as_of"][:10])
        except ValueError:
            continue
        age = (today - d).days
        names[r["entity_id"]] = r["name"]
        if age <= days:
            c90[r["entity_id"]] += 1
            kinds[r["entity_id"]][r["attribute"].split(":")[1]] += 1
        if age <= 30:
            c30[r["entity_id"]] += 1
    return sorted([{"product_id": k, "product": names[k], "events_30d": c30[k], "events_90d": c90[k], "by_kind": dict(kinds[k]),
                    # 30-day rate vs the prior 60 days' monthly rate; None without a baseline (no earlier events), never a fake ratio
                    "acceleration": round(c30[k] / ((c90[k] - c30[k]) / 2), 2) if c90[k] > c30[k] else None} for k in c90],
                  key=lambda x: (-x["events_30d"], -x["events_90d"]))


def event_heatmap(conn: sqlite3.Connection, weeks: int = 16) -> dict:
    """Dated events per product per calendar week (Monday start).

    The week axis is contiguous: weeks without any event are kept as zeros, from the first week that has data up to the
    current week. `partial_week` names the current week when it is not over yet (None otherwise), so a reader never
    compares a half week with full ones."""
    today = datetime.now(timezone.utc).date()
    this_week = today - timedelta(days=today.weekday())
    start = this_week - timedelta(weeks=weeks)  # a Monday, so the first column is a whole week
    grid: dict[str, Counter] = defaultdict(Counter)
    ids: dict[str, str] = {}
    for r in conn.execute("""SELECT e.id, e.name, o.as_of FROM observations o JOIN entities e ON e.id=o.entity_id
                             WHERE o.attribute LIKE 'event:%' AND o.valid_to IS NULL AND o.as_of >= ?""", (start.isoformat(),)):
        try:
            d = date.fromisoformat(r["as_of"][:10])
        except ValueError:
            continue
        if d > today:  # a dated event cannot be in the future of the snapshot; do not stretch the axis for it
            continue
        wk = (d - timedelta(days=d.weekday())).isoformat()
        grid[r["name"]][wk] += 1
        ids[r["name"]] = r["id"]
    seen = sorted({w for c in grid.values() for w in c})
    weeks_l: list[str] = []
    if seen:
        w = date.fromisoformat(seen[0])
        while w <= max(date.fromisoformat(seen[-1]), this_week):
            weeks_l.append(w.isoformat())
            w += timedelta(weeks=1)
    partial = this_week.isoformat() if today.weekday() != 6 and this_week.isoformat() in weeks_l else None
    totals = [sum(c.get(w, 0) for c in grid.values()) for w in weeks_l]  # all products, not only the rows shown
    peak = None
    if weeks_l and max(totals) > 0:
        i = max(range(len(weeks_l)), key=lambda k: (totals[k], k))  # latest week among equal peaks
        top = max(grid, key=lambda p: (grid[p].get(weeks_l[i], 0), p))
        peak = {"week": weeks_l[i], "total": totals[i], "top_product": top, "top_count": grid[top].get(weeks_l[i], 0),
                "top_before": sum(n for w, n in grid[top].items() if w < weeks_l[i])}  # that product's events in earlier weeks of the window
    return {"weeks": weeks_l, "partial_week": partial, "totals": totals, "peak": peak,
            "rows": [{"product": p, "product_id": ids[p], "counts": [grid[p].get(w, 0) for w in weeks_l]}
                     for p in sorted(grid, key=lambda p: -sum(grid[p].values()))[:30]]}


def pulse(conn: sqlite3.Connection) -> dict:
    """Everything the Today screen shows, in one call, derived from the store (no fixed numbers)."""
    today = datetime.now(timezone.utc).date()
    vel = velocity(conn)
    hm = event_heatmap(conn, weeks=13)
    week = (today - timedelta(days=7)).isoformat()

    def mover(v: dict) -> dict:
        return {"product_id": v["product_id"], "product": v["product"], "events_30d": v["events_30d"], "events_90d": v["events_90d"],
                "prior_60d": v["events_90d"] - v["events_30d"]}
    ev = [(r[0], r[1]) for r in conn.execute("SELECT category, COUNT(*) FROM claims GROUP BY 1 ORDER BY 2 DESC")]
    themes = [{"theme": c["theme"], "label": c["label"], "total": c["total"], "negative": c.get("negative", 0),
               "mixed": c.get("mixed", 0), "positive": c.get("positive", 0)} for c in consumer(conn)["clusters"][:5]]
    conv = convergence(conn)
    return {"events_7d": conn.execute("SELECT COUNT(*) FROM observations WHERE attribute LIKE 'event:%' AND valid_to IS NULL AND as_of>=?", (week,)).fetchone()[0],
            "active_30d": sum(1 for v in vel if v["events_30d"] > 0),
            "weeks": hm["weeks"], "totals": hm["totals"], "partial_week": hm["partial_week"], "peak": hm["peak"],
            "movers": {"30d": [mover(v) for v in vel[:7]],
                       "90d": [mover(v) for v in sorted(vel, key=lambda v: (-v["events_90d"], -v["events_30d"]))[:7]]},
            "evidence": [{"category": c, "count": n} for c, n in ev], "claims_total": sum(n for _, n in ev),
            "themes": themes,
            "convergence": [{"domain": c["domain"], "share": c["share"], "supported": c["supported"], "profiled": c["profiled"], "signal": c["signal"]} for c in conv],
            "paeval_as_of": (conn.execute("SELECT value FROM meta WHERE key='paeval_as_of'").fetchone() or [None])[0]}


def trends(conn: sqlite3.Connection) -> dict:
    """What the Trends screen needs, without the heavy timeline/product lists of the pages it summarises."""
    cm = capability_matrix(conn)
    return {"heatmap": event_heatmap(conn), "domains": cm["domains"], "adoption": cm["adoption"], "status_order": cm["status_order"],
            "profiled": sum(1 for p in cm["products"] if not p["is_self"])}


def convergence(conn: sqlite3.Connection) -> list[dict]:
    """Commoditisation signal per capability domain: share of profiled products with
    documented/verified support, and how many of them gained the domain since first ingest."""
    out = []
    ps = [p for p in products(conn) if p["profiled"] and not p["is_self"]]
    n = len(ps) or 1
    for d in CAP_DOMAINS:
        sup = sum(1 for p in ps if p["domains"].get(d) in ("verified", "documented"))
        part = sum(1 for p in ps if p["domains"].get(d) in ("partial", "limited", "planned"))
        gained = conn.execute("""SELECT COUNT(*) FROM changes WHERE attribute=? AND change_type='changed'
                                 AND (new_value LIKE '[documented]%' OR new_value LIKE '[verified]%')""",
                              (f"domain:{d}",)).fetchone()[0]
        share = sup / n
        out.append({"domain": d, "supported": sup, "partial_or_limited": part, "profiled": n, "share": round(share, 3),
                    "recent_gains": gained,
                    "signal": "commoditising" if share >= 0.6 else "differentiating" if share <= 0.25 else "contested"})
    return out


def consumer(conn: sqlite3.Connection) -> dict:
    fb = rows(conn.execute("SELECT * FROM feedback"), ("themes", "failure_modes"))
    theme_pol: dict[str, Counter] = defaultdict(Counter)
    theme_prod: dict[str, Counter] = defaultdict(Counter)
    prod_pol: dict[str, Counter] = defaultdict(Counter)
    platforms = Counter()
    for f in fb:
        pol = {-1: "negative", 0: "mixed", 1: "positive"}[f["polarity"] or 0]
        platforms[f["platform"]] += 1
        prod_pol[f["product_id"] or "unknown"][pol] += 1
        for t in f["themes"]:
            theme_pol[t][pol] += 1
            theme_prod[t][f["product_id"] or "unknown"] += 1
    clusters = sorted([{"theme": t, "label": t.replace("_", " "), "total": sum(c.values()), **dict(c),
                        "products": dict(theme_prod[t].most_common(8))} for t, c in theme_pol.items()], key=lambda x: -x["total"])
    switching = [f for f in fb if any(k in (f["summary"] or "").lower() + (f["topic"] or "").lower()
                                      for k in ("switch", "moved from", "migrat", "instead of", " vs ", "compared"))]
    requests = [f for f in fb if any(k in (f["summary"] or "").lower() for k in ("wish", "want", "would love", "request", "missing", "needs to"))]
    return {"reports": len(fb), "platforms": dict(platforms), "clusters": clusters,
            "by_product": {k: dict(v) for k, v in prod_pol.items()},
            "switching": [{k: f[k] for k in ("id", "product_id", "topic", "summary", "url", "sentiment")} for f in switching[:40]],
            "requests": [{k: f[k] for k in ("id", "product_id", "topic", "summary", "url", "sentiment")} for f in requests[:40]],
            "theme_catalog": list(THEMES.keys()),
            "caveat": "Selected public reports (manual selection by PAEval and our connectors). Not statistically representative."}


def failure_atlas(conn: sqlite3.Connection) -> list[dict]:
    fb = rows(conn.execute("SELECT id, product_id, topic, summary, url, sentiment, date, failure_modes FROM feedback"), ("failure_modes",))
    out = []
    for fm in FAILURE_MODES:
        ex = [f for f in fb if fm["id"] in f["failure_modes"]]
        prods = Counter(f["product_id"] for f in ex)
        lab = conn.execute("SELECT COUNT(*) FROM eval_runs WHERE EXISTS (SELECT 1 FROM json_each(failure_modes) WHERE value=?)", (fm["id"],)).fetchone()[0]
        out.append({"id": fm["id"], "name": fm["name"], "reports": len(ex), "products": dict(prods.most_common(10)),
                    "root_causes": fm["root_causes"], "mitigations": fm["mitigations"], "regression_tests": fm["regression_tests"],
                    "lab_observations": lab,
                    "examples": [{k: f[k] for k in ("id", "product_id", "topic", "summary", "url", "sentiment", "date")} for f in ex[:12]]})
    return sorted(out, key=lambda x: -x["reports"])


def market(conn: sqlite3.Connection) -> dict:
    ps = products(conn, include_self=False)
    by = lambda k: dict(Counter(p[k] or "Unknown" for p in ps).most_common())  # noqa: E731
    types = Counter((p["type"] or "Unknown").strip() for p in ps)
    scored = [p for p in ps if p["scores"]]
    vel = velocity(conn)
    return {"products": len(ps), "profiled": sum(1 for p in ps if p["profiled"]), "scored": len(scored), "by_region": by("region"),
            "by_group": by("group"), "by_type": dict(types.most_common(25)), "convergence": convergence(conn),
            "velocity": vel[:25], "active_30d": sum(1 for v in vel if v["events_30d"] > 0),  # counted over the full list, not the shown 25
            "heatmap": event_heatmap(conn),
            "map": [{"id": p["id"], "name": p["name"], "region": p["region"], "group": p["group"],
                     "breadth": sum(1 for v in p["domains"].values() if v in ("verified", "documented")),
                     "evidence": p["fact_count"], "events": p["events"], "feedback": p["feedback"], "scored": bool(p["scores"])} for p in ps]}
