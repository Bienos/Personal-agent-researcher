"""Hybrid retrieval: SQLite FTS5 (BM25) + local dense vectors, fused with RRF.

Dense vectors come from a local static embedding model (embed.py) and are
maintained incrementally: only FTS rows not yet encoded are embedded when the
corpus changes. If the model is unavailable, the TF-IDF → SVD (LSA) index is
used instead (ADR-0003, ADR-0006)."""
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


class DenseIndex:
    """Incremental in-memory dense index keyed by FTS rowid."""
    _rowids: np.ndarray = np.zeros(0, dtype=np.int64)
    _keys: list[tuple[str, str, str]] = []
    _mat: np.ndarray | None = None
    _fp: tuple | None = None

    @classmethod
    def get(cls, conn: sqlite3.Connection):
        from . import embed
        if not embed.available():
            return None
        fp = SemanticIndex._fingerprint(conn)
        with _lock:
            if cls._fp == fp and cls._mat is not None:
                return cls
            live = conn.execute("SELECT rowid, doc_type, doc_id, title FROM search_fts").fetchall()
            have = {int(r): i for i, r in enumerate(cls._rowids)}
            new = [r for r in live if r[0] not in have]
            vecs = {}
            for i in range(0, len(new), 512):
                chunk = new[i:i + 512]
                texts = [f"{t[3]}. {t[3]}. " + (conn.execute("SELECT body FROM search_fts WHERE rowid=?", (t[0],)).fetchone()[0] or "")[:1500]
                         for t in chunk]
                enc = embed.encode(texts)
                for t, v in zip(chunk, enc):
                    vecs[t[0]] = v
            rows, keys, mats = [], [], []
            for r in live:
                rows.append(r[0])
                keys.append((r[1], r[2], r[3]))
                mats.append(vecs[r[0]] if r[0] in vecs else cls._mat[have[r[0]]])
            cls._rowids = np.asarray(rows, dtype=np.int64)
            cls._keys = keys
            cls._mat = np.vstack(mats).astype(np.float32) if mats else np.zeros((0, 1), np.float32)
            cls._fp = fp
            return cls


def semantic(conn: sqlite3.Connection, q: str, limit: int = 30, doc_types: list[str] | None = None) -> list[dict]:
    from . import embed
    dense = DenseIndex.get(conn)
    if dense is not None and q.strip() and len(dense._keys):
        qv = embed.encode([q])[0]
        sims = dense._mat @ qv
        out = []
        for i in np.argsort(-sims):
            t, did, title = dense._keys[i]
            if doc_types and t not in doc_types:
                continue
            if sims[i] <= 0.2:
                break
            out.append({"doc_type": t, "doc_id": did, "title": title, "score": float(sims[i]), "snippet": None})
            if len(out) >= limit:
                break
        return out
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
