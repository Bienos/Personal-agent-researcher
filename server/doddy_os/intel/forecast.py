"""Predictive intelligence with explicit, auditable methods and automatic resolution.

Every prediction records: statement, probability, method, the data it was
computed from (basis), a resolve-by date and a machine-checkable resolution
rule. `resolve_due` scores them against later observations, so accuracy
(Brier score) is measured, not asserted.

Methods
  cadence:v2   P(≥1 new dated product event within H days) from a Gamma-Poisson
               (negative-binomial) model of distinct event-DAYS: release bursts count once
               per day. Prior: the pooled event-day rate of all tracked products
               (empirical Bayes, strength 1 event-day). Needs ≥4 event-days and a
               tracking window ≥60 days (first event → today), else skipped.
  adoption:v1  P(major product documents capability domain D within 180 days) from
               the share of the other major commercial products already documenting D
               (Laplace-smoothed, shrunk ×0.5 because no temporal hazard data yet).
               Only generated where that share is ≥ 0.5 (an emerging table stake).
  momentum:v1  repository star / package download thresholds from a log-linear
               trend; requires ≥3 observations spanning ≥7 days (else skipped).

One open prediction per (entity, method, target): re-running never stacks correlated
duplicates that would inflate n in the Brier score. Resolution only looks at data
recorded after the prediction was made. These are statistical rules, origin
"rule:forecast"; no language model is involved."""
from __future__ import annotations

import json
import math
import sqlite3
from datetime import date, datetime, timedelta, timezone

import numpy as np

from ..db import dumps, now_iso, tx
from .analytics import CAP_DOMAINS, products

HORIZON_DAYS = 30
MIN_WINDOW_DAYS = 60
MIN_EVENT_DAYS = 4


def _today() -> date:
    return datetime.now(timezone.utc).date()


TARGET_KEYS = ("type", "entity_id", "domain", "metric")


def _exists(conn, method: str, rule: dict) -> bool:
    """An open prediction already covers this (entity, method, target): dates and thresholds may differ."""
    want = {k: rule.get(k) for k in TARGET_KEYS}
    for (r,) in conn.execute("SELECT resolution_rule FROM predictions WHERE entity_id=? AND method=? AND resolved_at IS NULL",
                             (rule.get("entity_id"), method)):
        have = json.loads(r or "{}")
        if {k: have.get(k) for k in TARGET_KEYS} == want:
            return True
    return False


def _add(conn, entity_id, statement, p, method, basis, resolve_by, rule) -> bool:
    if _exists(conn, method, rule):
        return False
    conn.execute("""INSERT INTO predictions(entity_id,statement,basis,probability,made_at,resolve_by,evidence,origin,method,resolution_rule)
                    VALUES(?,?,?,?,?,?,?,?,?,?)""",
                 (entity_id, statement, basis, round(min(0.95, max(0.05, p)), 3), now_iso(), resolve_by, "[]", "rule:forecast", method, dumps(rule)))
    return True


def generate(conn: sqlite3.Connection) -> dict:
    made = {"cadence": 0, "adoption": 0, "momentum": 0, "skipped_cadence": 0, "skipped_momentum": 0}
    today = _today()
    with tx(conn):
        # cadence: distinct event-days, Gamma-Poisson with an empirical-Bayes prior
        rows = conn.execute("""SELECT o.entity_id, e.name, COUNT(DISTINCT substr(o.as_of,1,10)) k, MIN(o.as_of) first FROM observations o
                               JOIN entities e ON e.id=o.entity_id WHERE o.attribute LIKE 'event:%' AND o.valid_to IS NULL AND o.as_of IS NOT NULL
                               AND e.type='product' GROUP BY o.entity_id""").fetchall()
        windows = {r["entity_id"]: max(1, (today - date.fromisoformat(r["first"][:10])).days) for r in rows}
        pooled_k, pooled_t = sum(r["k"] for r in rows), sum(windows.values())
        a0 = 1.0                                                   # prior strength: one event-day
        b0 = a0 / (pooled_k / pooled_t) if pooled_k else 60.0      # prior mean = pooled event-day rate
        for r in rows:
            T = windows[r["entity_id"]]
            if r["k"] < MIN_EVENT_DAYS or T < MIN_WINDOW_DAYS:
                made["skipped_cadence"] += 1
                continue
            a, b = a0 + r["k"], b0 + T
            p = 1 - (b / (b + HORIZON_DAYS)) ** a                  # negative-binomial predictive P(≥1 event-day in H)
            by = (today + timedelta(days=HORIZON_DAYS)).isoformat()
            rule = {"type": "new_event", "entity_id": r["entity_id"], "after": today.isoformat(), "by": by}
            made["cadence"] += _add(conn, r["entity_id"], f"{r['name']} will publish at least one new dated product event (release, milestone or announcement) by {by}",
                                    p, "cadence:v2", f"{r['k']} distinct event-days in {T} days since the first tracked event; Gamma-Poisson "
                                    f"(prior: pooled rate {pooled_k}/{pooled_t} event-days/day, strength 1); posterior mean {a / b:.3f}/day", by, rule)
        # adoption (table-stakes gaps among major products)
        ps = [p for p in products(conn) if p["profiled"] and not p["is_self"]]
        major = [p for p in ps if p.get("group") == "Major commercial products"]
        for d in CAP_DOMAINS:
            sup = sum(1 for p in major if p["domains"].get(d) in ("verified", "documented"))
            share = (sup + 1) / (len(major) + 2)
            if len(major) < 4 or share < 0.5:
                continue
            for p in major:
                if p["domains"].get(d) in ("verified", "documented"):
                    continue
                by = (today + timedelta(days=180)).isoformat()
                rule = {"type": "capability_documented", "entity_id": p["id"], "domain": d, "after": today.isoformat(), "by": by}
                made["adoption"] += _add(conn, p["id"], f"{p['name']} will document {d.replace('_', ' ')} support by {by}", share * 0.5,
                                         "adoption:v1", f"{sup}/{len(major)} major commercial products already document {d}; current status "
                                         f"'{p['domains'].get(d) or 'no record'}'; shrunk ×0.5 (no temporal hazard data yet)", by, rule)
        # momentum
        for ent, metric in conn.execute("SELECT DISTINCT entity_id, metric FROM metric_series WHERE metric IN ('github_stars','downloads_week')").fetchall():
            pts = conn.execute("SELECT at, value FROM metric_series WHERE entity_id=? AND metric=? ORDER BY at", (ent, metric)).fetchall()
            if len(pts) < 3 or (date.fromisoformat(pts[-1]["at"][:10]) - date.fromisoformat(pts[0]["at"][:10])).days < 7:
                made["skipped_momentum"] += 1
                continue
            t = np.array([(date.fromisoformat(x["at"][:10]) - date.fromisoformat(pts[0]["at"][:10])).days for x in pts], float)
            y = np.log(np.maximum(1.0, np.array([x["value"] for x in pts], float)))
            b, a = np.polyfit(t, y, 1)
            resid = float(np.std(y - (a + b * t))) or 0.05
            h = t[-1] + 30
            target = float(np.exp(y[-1]) * 1.1)
            z = (math.log(target) - (a + b * h)) / (resid * math.sqrt(1 + 30 / max(1, t[-1])))
            p = 0.5 * math.erfc(z / math.sqrt(2))
            by = (date.fromisoformat(pts[-1]["at"][:10]) + timedelta(days=30)).isoformat()
            rule = {"type": "metric_at_least", "entity_id": ent, "metric": metric, "value": round(target), "by": by}
            made["momentum"] += _add(conn, ent, f"{ent} {metric} will reach ≥{round(target):,} by {by}", p, "momentum:v1",
                                     f"log-linear trend over {len(pts)} points ({int(t[-1])} days), residual σ={resid:.3f}", by, rule)
    return made


def resolve_due(conn: sqlite3.Connection) -> dict:
    out = {"correct": 0, "incorrect": 0}
    today = _today().isoformat()
    with tx(conn):
        for p in conn.execute("SELECT * FROM predictions WHERE resolved_at IS NULL AND resolution_rule IS NOT NULL").fetchall():
            rule = json.loads(p["resolution_rule"])
            hit, ev = False, []
            if rule["type"] == "new_event":
                r = conn.execute("""SELECT source_urls FROM observations WHERE entity_id=? AND attribute LIKE 'event:%' AND as_of>? AND as_of<=?
                                    AND valid_from>=? LIMIT 1""", (rule["entity_id"], rule["after"], rule["by"], p["made_at"])).fetchone()
                hit, ev = bool(r), (json.loads(r[0]) if r else [])
            elif rule["type"] == "capability_documented":
                r = conn.execute("""SELECT source_urls FROM observations WHERE entity_id=? AND attribute LIKE ? AND valid_to IS NULL
                                    AND status IN ('documented','verified') AND valid_from>=? LIMIT 1""",
                                 (rule["entity_id"], f"capability:{rule['domain']}/%", p["made_at"])).fetchone()
                hit, ev = bool(r), (json.loads(r[0]) if r else [])
            elif rule["type"] == "metric_at_least":
                # only measurements taken after the prediction count (no look-ahead from pre-prediction history)
                r = conn.execute("SELECT MAX(value), source_url FROM metric_series WHERE entity_id=? AND metric=? AND at>? AND at<=?",
                                 (rule["entity_id"], rule["metric"], p["made_at"], rule["by"])).fetchone()
                hit, ev = bool(r and r[0] is not None and r[0] >= rule["value"]), ([r[1]] if r and r[1] else [])
            if hit or today > rule["by"]:
                outcome = "correct" if hit else "incorrect"
                conn.execute("UPDATE predictions SET outcome=?, resolved_at=?, evidence=? WHERE id=?", (outcome, now_iso(), dumps(ev), p["id"]))
                out[outcome] += 1
    return out


def accuracy(conn: sqlite3.Connection) -> dict:
    rows = conn.execute("SELECT method, probability, outcome FROM predictions WHERE outcome IN ('correct','incorrect')").fetchall()
    by: dict[str, list] = {}
    for r in rows:
        by.setdefault(r["method"] or "analyst", []).append((r["probability"], 1.0 if r["outcome"] == "correct" else 0.0))
    return {m: {"n": len(v), "brier": round(sum((p - o) ** 2 for p, o in v) / len(v), 4), "hit_rate": round(sum(o for _, o in v) / len(v), 3),
                "small_sample": len(v) < 20} for m, v in by.items()}
