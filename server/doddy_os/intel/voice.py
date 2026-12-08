"""Consumer complaint clustering and unmet-demand discovery.

Input: claims of type complaint / demand (user voice from monitors and research,
plus PAEval community reports). Method: local embeddings → agglomerative
clustering (cosine, average linkage, distance threshold) → c-TF-IDF labels →
failure-mode mapping → DODDY relevance (nearest DODDY capability/gap) →
growth vs the previous snapshot. Clusters are snapshots (run_at), so history
is kept. Counts are of collected public statements, not population rates."""
from __future__ import annotations

import json
import sqlite3
from collections import Counter

import numpy as np

from .. import embed
from ..db import dumps, now_iso, tx
from .taxonomy import classify_failures

GENERIC = {"built", "build", "using", "use", "used", "like", "just", "really", "thing", "things", "people", "way", "time", "make",
           "want", "need", "got", "get", "going", "know", "think", "app", "apps", "tool", "tools", "problem", "every", "everything",
           # report boilerplate (PAEval feedback summaries open with "The author reports …")
           "author", "authors", "report", "reports", "reported", "user", "users", "says", "said", "mentions", "noted"}
DIST = {"complaint": 0.55, "demand": 0.6}  # cosine distance thresholds (1 - similarity)


def _label(texts_by_cluster: list[list[str]]) -> list[list[str]]:
    from sklearn.feature_extraction.text import TfidfVectorizer
    docs = [" ".join(t) for t in texts_by_cluster]
    if len(docs) < 2:
        return [[] for _ in docs]
    v = TfidfVectorizer(stop_words="english", ngram_range=(1, 2), min_df=1, max_df=0.6, sublinear_tf=True,
                        token_pattern=r"(?u)\b[a-zA-Z][a-zA-Z]{2,}\b")
    X = v.fit_transform(docs)
    terms = np.array(v.get_feature_names_out())
    out = []
    for i in range(X.shape[0]):
        row = X[i].toarray()[0]
        picked: list[str] = []
        for t in terms[np.argsort(-row)]:
            if row[list(terms).index(t)] <= 0 or len(picked) == 5:
                break
            t = str(t)
            if t in GENERIC or any(w in GENERIC for w in t.split()):
                continue
            if any(t[:5] == p[:5] or t in p or p in t for p in picked):  # forget/forgets, weekly/weekly allowance
                continue
            picked.append(t)
        out.append(picked)
    return out


def cluster(conn: sqlite3.Connection, kind: str) -> list[dict]:
    rows = conn.execute("""SELECT id, text, entity_id, source_url, extracted_by, source_domain, embedding FROM claims
                           WHERE claim_type=? AND embedding IS NOT NULL""", (kind,)).fetchall()
    if len(rows) < 3 or not embed.available():
        return []
    from sklearn.cluster import AgglomerativeClustering
    V = np.vstack([embed.from_blob(r["embedding"]) for r in rows])
    labels = AgglomerativeClustering(n_clusters=None, metric="cosine", linkage="average",
                                     distance_threshold=DIST[kind]).fit_predict(V)
    groups: dict[int, list[int]] = {}
    for i, l in enumerate(labels):
        groups.setdefault(int(l), []).append(i)
    groups = {k: v for k, v in groups.items() if len(v) >= 2}
    keys = sorted(groups, key=lambda k: -len(groups[k]))
    terms = _label([[rows[i]["text"] for i in groups[k]] for k in keys])
    doddy = _doddy_targets(conn)
    out = []
    for k, t in zip(keys, terms):
        idx = groups[k]
        cen = V[idx].mean(axis=0)
        cen /= np.linalg.norm(cen) + 1e-9
        order = sorted(idx, key=lambda i: -float(V[i] @ cen))
        text = " ".join(rows[i]["text"] for i in idx)
        rel = None
        if doddy:
            sims = doddy["M"] @ cen
            j = int(np.argmax(sims))
            rel = {"target": doddy["names"][j], "id": doddy["ids"][j], "similarity": round(float(sims[j]), 3)}
        out.append({
            "kind": kind, "label": " · ".join(t[:3]) or rows[order[0]]["text"][:60], "terms": t, "size": len(idx),
            "products": dict(Counter(rows[i]["entity_id"] for i in idx if rows[i]["entity_id"]).most_common(8)),
            "failure_modes": dict(Counter(fm for fm in classify_failures(text, negative_only=False)).most_common(5)),
            "examples": [{"claim_id": rows[i]["id"], "text": rows[i]["text"][:300], "url": rows[i]["source_url"]} for i in order[:4]],
            "members": sorted(int(rows[i]["id"]) for i in idx),
            "sources": dict(Counter(rows[i]["source_domain"] for i in idx).most_common(6)),
            "doddy_relevance": rel, "_centroid": cen,
        })
    return out


def _doddy_targets(conn):
    rows = conn.execute("SELECT id, name FROM entities WHERE type IN ('doddy_capability','doddy_gap')").fetchall()
    if not rows:
        return None
    M = embed.encode([r["name"] for r in rows])
    return {"ids": [r["id"] for r in rows], "names": [r["name"] for r in rows], "M": M} if M is not None else None


def analyse(conn: sqlite3.Connection) -> dict:
    run_at = now_iso()
    res = {}
    with tx(conn):
        for kind in ("complaint", "demand"):
            prev = conn.execute("SELECT label, terms, size, members FROM clusters WHERE kind=? AND run_at=(SELECT MAX(run_at) FROM clusters WHERE kind=?)",
                                (kind, kind)).fetchall()
            cl = cluster(conn, kind)
            for c in cl:
                growth = None
                mine = set(c["members"])
                best = 0.0
                for p in prev:  # same theme = the previous cluster holding most of the same claims (labels drift; members don't)
                    pm = set(json.loads(p["members"] or "[]"))
                    if pm:
                        ov = len(pm & mine) / min(len(pm), len(mine))
                    else:  # snapshots from before members were recorded: fall back to label terms
                        pt = set(json.loads(p["terms"]))
                        ov = len(pt & set(c["terms"])) / len(pt | set(c["terms"])) if pt else 0.0
                    if ov >= 0.5 and ov > best:
                        best, growth = ov, c["size"] - p["size"]
                conn.execute("""INSERT INTO clusters(run_at,kind,label,terms,size,products,failure_modes,examples,sources,doddy_relevance,growth,members)
                                VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""",
                             (run_at, kind, c["label"], dumps(c["terms"]), c["size"], dumps(c["products"]), dumps(c["failure_modes"]),
                              dumps(c["examples"]), dumps(c["sources"]), dumps(c["doddy_relevance"]), growth, dumps(c["members"])))
            res[kind] = {"clusters": len(cl), "claims": conn.execute("SELECT COUNT(*) FROM claims WHERE claim_type=?", (kind,)).fetchone()[0]}
    return {"run_at": run_at, **res}


def latest(conn: sqlite3.Connection, kind: str | None = None) -> list[dict]:
    q = "SELECT * FROM clusters WHERE run_at=(SELECT MAX(run_at) FROM clusters c2 WHERE c2.kind=clusters.kind)"
    args: list = []
    if kind:
        q += " AND kind=?"
        args.append(kind)
    out = []
    for r in conn.execute(q + " ORDER BY size DESC", args):
        d = dict(r)
        for k in ("terms", "products", "failure_modes", "examples", "sources", "doddy_relevance"):
            d[k] = json.loads(d[k]) if d[k] else None
        out.append(d)
    return out
