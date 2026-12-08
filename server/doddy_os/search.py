"""Hybrid retrieval: SQLite FTS5 (BM25) + local latent-semantic vectors.

The semantic component is TF-IDF → truncated SVD (LSA), computed locally with
no external API, cached in memory and rebuilt when the corpus fingerprint
changes. It captures co-occurrence semantics ("forgetting" ≈ "memory") cheaply.
A hosted embedding provider can replace `SemanticIndex` behind the same
interface when cost/quality justifies it (see ADR-0003)."""
from __future__ import annotations

import re
import sqlite3
import threading
from dataclasses import dataclass

import numpy as np

_lock = threading.Lock()


def fts_query(q: str) -> str:
    toks = re.findall(r"[\w]+", q.lower())
    toks = [t for t in toks if len(t) > 1][:12]
    if not toks:
        return ""
    return " OR ".join(f'"{t}"*' for t in toks)


def lexical(conn: sqlite3.Connection, q: str, limit: int = 30, doc_types: list[str] | None = None) -> list[dict]:
    fq = fts_query(q)
    if not fq:
        return []
    sql = ("SELECT doc_type, doc_id, title, snippet(search_fts, 3, '[', ']', '…', 18) AS snippet, bm25(search_fts, 0, 0, 5.0, 1.0, 2.0) AS score "
           "FROM search_fts WHERE search_fts MATCH ?")
    args: list = [fq]
    if doc_types:
        sql += f" AND doc_type IN ({','.join('?' * len(doc_types))})"
        args += doc_types
    sql += " ORDER BY score LIMIT ?"
    args.append(limit)
    try:
        return [dict(r) for r in conn.execute(sql, args)]
    except sqlite3.OperationalError:
        return []


@dataclass
class _Sem:
    fingerprint: tuple
    keys: list[tuple[str, str, str]]
    vectorizer: object
    svd: object
    matrix: np.ndarray


class SemanticIndex:
    _cache: _Sem | None = None

    @classmethod
    def _fingerprint(cls, conn) -> tuple:
        r = conn.execute("SELECT COUNT(*), COALESCE(MAX(rowid),0) FROM search_fts").fetchone()
        return (r[0], r[1])

    @classmethod
    def get(cls, conn: sqlite3.Connection) -> _Sem | None:
        fp = cls._fingerprint(conn)
        with _lock:
            if cls._cache and cls._cache.fingerprint == fp:
                return cls._cache
            from sklearn.decomposition import TruncatedSVD
            from sklearn.feature_extraction.text import TfidfVectorizer
            rows = conn.execute("SELECT doc_type, doc_id, title, body, tags FROM search_fts").fetchall()
            if len(rows) < 5:
                return None
            texts = [f"{r[2]} {r[2]} {r[3]} {r[4]}" for r in rows]
            vec = TfidfVectorizer(sublinear_tf=True, min_df=2, max_df=0.5, stop_words="english", ngram_range=(1, 2),
                                  max_features=60000)
            X = vec.fit_transform(texts)
            k = max(2, min(192, X.shape[1] - 1, X.shape[0] - 1))
            svd = TruncatedSVD(n_components=k, random_state=7)
            M = svd.fit_transform(X)
            M /= np.linalg.norm(M, axis=1, keepdims=True) + 1e-9
            cls._cache = _Sem(fp, [(r[0], r[1], r[2]) for r in rows], vec, svd, M.astype(np.float32))
            return cls._cache


def semantic(conn: sqlite3.Connection, q: str, limit: int = 30, doc_types: list[str] | None = None) -> list[dict]:
    idx = SemanticIndex.get(conn)
    if idx is None or not q.strip():
        return []
    v = idx.svd.transform(idx.vectorizer.transform([q]))[0]
    n = np.linalg.norm(v)
    if n == 0:
        return []
    sims = idx.matrix @ (v / n).astype(np.float32)
    order = np.argsort(-sims)
    out = []
    for i in order:
        t, did, title = idx.keys[i]
        if doc_types and t not in doc_types:
            continue
        if sims[i] <= 0.05:
            break
        out.append({"doc_type": t, "doc_id": did, "title": title, "score": float(sims[i]), "snippet": None})
        if len(out) >= limit:
            break
    return out


def hybrid(conn: sqlite3.Connection, q: str, limit: int = 20, doc_types: list[str] | None = None,
           mode: str = "hybrid") -> list[dict]:
    """Reciprocal-rank fusion of lexical and semantic results."""
    lex = lexical(conn, q, 50, doc_types) if mode in ("hybrid", "lexical") else []
    sem = semantic(conn, q, 50, doc_types) if mode in ("hybrid", "semantic") else []
    fused: dict[tuple[str, str], dict] = {}
    for lst, label in ((lex, "lexical"), (sem, "semantic")):
        for rank, r in enumerate(lst):
            k = (r["doc_type"], r["doc_id"])
            e = fused.setdefault(k, {**r, "rrf": 0.0, "matched": []})
            e["rrf"] += 1.0 / (60 + rank)
            e["matched"].append(label)
            if r.get("snippet") and not e.get("snippet"):
                e["snippet"] = r["snippet"]
    out = sorted(fused.values(), key=lambda x: -x["rrf"])[:limit]
    for r in out:
        r.pop("score", None)
    return out
