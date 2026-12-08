"""Knowledge-store primitives shared by every connector.

All writes go through these helpers so that history, change detection, entity
resolution and search indexing behave identically regardless of the source."""
from __future__ import annotations

import re
import sqlite3
import unicodedata
from typing import Any, Iterable
from urllib.parse import urlparse

from .db import dumps, loads, now_iso, stable_hash

CATEGORY_BY_TIER = {
    "independent": "independent_observation",
    "official": "vendor_claim",
    "reported": "third_party_report",
    "unresolved": "unknown",
}

# Deterministic confidence prior by evidence tier and normalised status.
TIER_CONFIDENCE = {"independent": 0.85, "official": 0.7, "reported": 0.5, "unresolved": 0.2}
STATUS_ADJ = {
    "verified": 0.1, "documented": 0.0, "partial": -0.1, "limited": -0.05, "planned": -0.15,
    "stale": -0.25, "unsupported": 0.0, "undisclosed": -0.2, "unknown": -0.3,
}


def slugify(text: str) -> str:
    t = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    t = re.sub(r"[^a-zA-Z0-9]+", "-", t).strip("-").lower()
    return t or stable_hash(text)[:10]


def norm_alias(text: str) -> str:
    t = unicodedata.normalize("NFKC", text).lower()
    t = re.sub(r"\(.*?\)", " ", t)
    t = re.sub(r"[^\w]+", " ", t)
    return re.sub(r"\s+", " ", t).strip()


# --------------------------------------------------------------------------- sources
HIGH_QUALITY_HINTS = ("arxiv.org", "aclanthology.org", "openreview.net", "proceedings.", "github.com")
LOW_QUALITY_HINTS = ("x.com", "twitter.com", "reddit.com", "v2ex.com", "note.com")


def source_quality(url: str, kind: str | None) -> tuple[float, str]:
    """Transparent deterministic source-quality heuristic (0..1)."""
    d = (urlparse(url).netloc or "").lower()
    k = (kind or "").lower()
    if any(h in d for h in HIGH_QUALITY_HINTS) or "research" in k or "paper" in k:
        return 0.85, "primary research / code"
    if k.startswith("official") or "release" in k or "pricing" in k or "documentation" in k or "developer_store" in k:
        return 0.75, "primary vendor source (claims, not verification)"
    if "hands_on" in k or "independent" in k or "evaluation" in k or "benchmark" in k:
        return 0.75, "independent evaluation"
    if any(h in d for h in LOW_QUALITY_HINTS):
        return 0.35, "user-generated content (anecdotal)"
    if "news" in k or "report" in k:
        return 0.55, "third-party reporting"
    return 0.5, "unclassified"


def upsert_source(conn: sqlite3.Connection, url: str, *, title: str | None = None, kind: str | None = None,
                  published_at: str | None = None, retrieved_at: str | None = None, origin: str) -> int:
    url = url.strip()
    if urlparse(url).scheme not in ("http", "https"):
        raise ValueError(f"source URL must be http(s): {url[:80]!r}")  # javascript:/data: links never enter the store
    ts = now_iso()
    q, reason = source_quality(url, kind)
    dom = (urlparse(url).netloc or "").lower().removeprefix("www.")
    row = conn.execute("SELECT id FROM sources WHERE url=?", (url,)).fetchone()
    if row:
        conn.execute(
            """UPDATE sources SET title=COALESCE(?,title), kind=COALESCE(NULLIF(?,''),kind),
               published_at=COALESCE(NULLIF(?,''),published_at), retrieved_at=COALESCE(NULLIF(?,''),retrieved_at),
               last_seen=? WHERE id=?""",
            (title, kind, published_at, retrieved_at, ts, row[0]),
        )
        return row[0]
    cur = conn.execute(
        """INSERT INTO sources(url,title,kind,domain,published_at,retrieved_at,origin,quality,quality_reason,first_seen,last_seen)
           VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
        (url, title, kind or None, dom, published_at or None, retrieved_at or None, origin, q, reason, ts, ts),
    )
    return cur.lastrowid


# --------------------------------------------------------------------------- entities
def upsert_entity(conn: sqlite3.Connection, etype: str, slug: str, name: str, attrs: dict | None = None,
                  *, origin: str, aliases: Iterable[str] = ()) -> str:
    eid = f"{etype}:{slug}"
    ts = now_iso()
    row = conn.execute("SELECT attrs FROM entities WHERE id=?", (eid,)).fetchone()
    if row:
        merged = loads(row[0], {}) | (attrs or {})
        conn.execute("UPDATE entities SET name=?, attrs=?, last_seen=? WHERE id=?", (name, dumps(merged), ts, eid))
    else:
        conn.execute(
            "INSERT INTO entities(id,type,name,attrs,origin,first_seen,last_seen) VALUES(?,?,?,?,?,?,?)",
            (eid, etype, name, dumps(attrs or {}), origin, ts, ts),
        )
    for a in {name, slug, *aliases}:
        na = norm_alias(a)
        if na:
            conn.execute("INSERT OR IGNORE INTO entity_aliases(alias,entity_id) VALUES(?,?)", (na, eid))
    return eid


def resolve_entity(conn: sqlite3.Connection, text: str, etype: str | None = None) -> str | None:
    """Entity resolution: exact normalised alias, then prefix match."""
    na = norm_alias(text)
    if not na:
        return None
    q = "SELECT a.entity_id FROM entity_aliases a JOIN entities e ON e.id=a.entity_id WHERE a.alias=?"
    args: list[Any] = [na]
    if etype:
        q += " AND e.type=?"
        args.append(etype)
    r = conn.execute(q, args).fetchone()
    if r:
        return r[0]
    q2 = "SELECT a.entity_id FROM entity_aliases a JOIN entities e ON e.id=a.entity_id WHERE a.alias LIKE ?"
    args2: list[Any] = [na + " %"]
    if etype:
        q2 += " AND e.type=?"
        args2.append(etype)
    r = conn.execute(q2 + " LIMIT 1", args2).fetchone()
    return r[0] if r else None


# --------------------------------------------------------------------------- observations (temporal)
def record_observation(conn: sqlite3.Connection, entity_id: str, attribute: str, key: str, value: Any, *,
                       category: str, origin: str, status: str | None = None, tier: str | None = None,
                       confidence: float | None = None, source_urls: list[str] | None = None,
                       as_of: str | None = None, run_id: int | None = None, extra: dict | None = None,
                       significance: float = 0.5) -> str:
    """Insert or keep an observation; on value change close the old row and log a change.

    Returns 'unchanged' | 'added' | 'changed'."""
    sval = value if isinstance(value, str) else dumps(value)
    vh = stable_hash([sval, status, tier])
    ts = now_iso()
    cur = conn.execute(
        "SELECT id, value, value_hash, status FROM observations WHERE key=? AND entity_id=? AND valid_to IS NULL",
        (key, entity_id),
    ).fetchone()
    if cur and cur["value_hash"] == vh:
        return "unchanged"
    if confidence is None:
        confidence = max(0.05, min(0.98, TIER_CONFIDENCE.get(tier or "", 0.5) + STATUS_ADJ.get(status or "", 0.0)))
    if cur:
        conn.execute("UPDATE observations SET valid_to=? WHERE id=?", (ts, cur["id"]))
    conn.execute(
        """INSERT INTO observations(entity_id,attribute,key,value,value_hash,category,status,tier,confidence,
           source_urls,as_of,valid_from,origin,run_id,extra) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (entity_id, attribute, key, sval, vh, category, status, tier, confidence, dumps(source_urls or []),
         as_of, ts, origin, run_id, dumps(extra or {})),
    )
    change_type = "changed" if cur else "added"
    record_change(conn, entity_id, attribute, change_type, key=key,
                  old=(f"[{cur['status']}] {cur['value']}" if cur else None),
                  new=f"[{status}] {sval}" if status else sval,
                  origin=origin, run_id=run_id, source_urls=source_urls, significance=significance,
                  event_date=as_of)
    return change_type


def close_missing_observations(conn: sqlite3.Connection, origin: str, seen_keys: set[str], run_id: int | None,
                               attribute_prefix: str = "") -> int:
    """Observations from `origin` not present in the latest full snapshot are closed (removed upstream)."""
    ts = now_iso()
    n = 0
    for r in conn.execute(
        "SELECT id, entity_id, attribute, key, value, status FROM observations WHERE origin=? AND valid_to IS NULL AND attribute LIKE ?",
        (origin, attribute_prefix + "%"),
    ).fetchall():
        if r["key"] not in seen_keys:
            conn.execute("UPDATE observations SET valid_to=? WHERE id=?", (ts, r["id"]))
            record_change(conn, r["entity_id"], r["attribute"], "removed", key=r["key"],
                          old=f"[{r['status']}] {r['value']}", new=None, origin=origin, run_id=run_id, significance=0.6)
            n += 1
    return n


def record_change(conn: sqlite3.Connection, entity_id: str, attribute: str, change_type: str, *, key: str | None = None,
                  old: str | None = None, new: str | None = None, origin: str, run_id: int | None = None,
                  source_urls: list[str] | None = None, significance: float = 0.5, event_date: str | None = None) -> None:
    conn.execute(
        """INSERT INTO changes(entity_id,attribute,key,change_type,old_value,new_value,significance,detected_at,event_date,
           origin,run_id,source_urls) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""",
        (entity_id, attribute, key, change_type, old, new, significance, now_iso(), event_date, origin, run_id,
         dumps(source_urls or [])),
    )


# --------------------------------------------------------------------------- graph
def add_edge(conn: sqlite3.Connection, src: str, dst: str, rel: str, *, origin: str, weight: float = 1.0,
             attrs: dict | None = None) -> None:
    ts = now_iso()
    conn.execute(
        """INSERT INTO edges(src,dst,rel,weight,attrs,origin,first_seen,last_seen) VALUES(?,?,?,?,?,?,?,?)
           ON CONFLICT(src,dst,rel) DO UPDATE SET weight=excluded.weight, attrs=excluded.attrs, last_seen=excluded.last_seen""",
        (src, dst, rel, weight, dumps(attrs or {}), origin, ts, ts),
    )


# --------------------------------------------------------------------------- search index
def index_doc(conn: sqlite3.Connection, doc_type: str, doc_id: str, title: str, body: str = "", tags: str = "") -> None:
    conn.execute("DELETE FROM search_fts WHERE doc_type=? AND doc_id=?", (doc_type, doc_id))
    conn.execute(
        "INSERT INTO search_fts(doc_type,doc_id,title,body,tags) VALUES(?,?,?,?,?)",
        (doc_type, doc_id, title or "", body or "", tags or ""),
    )


def start_run(conn: sqlite3.Connection, connector: str) -> int:
    return conn.execute(
        "INSERT INTO ingest_runs(connector,started_at,status) VALUES(?,?,?)", (connector, now_iso(), "running")
    ).lastrowid


def finish_run(conn: sqlite3.Connection, run_id: int, status: str, stats: dict, error: str | None = None) -> None:
    conn.execute(
        "UPDATE ingest_runs SET finished_at=?, status=?, stats=?, error=? WHERE id=?",
        (now_iso(), status, dumps(stats), error, run_id),
    )
