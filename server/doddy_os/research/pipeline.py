"""Deep-research pipeline v2: one run investigates one research question.

Stages (checkpointed into the job so a crashed or cancelled run resumes):
 1 formulate   — search queries from area templates + subject (+ model refinement)
 2 retrieve    — existing knowledge first (hybrid search + claims about the subject)
 3 gaps        — what the knowledge base does not cover yet
 4 hypotheses  — competing hypotheses (model only; otherwise explicitly none)
 5 plan        — dynamic micro-agents (research/agents.py) with call budgets
 6 discover    — role instances run concurrently; query cache (TTL) avoids repeat
                 calls; budget shifts to roles that keep yielding new sources
 7 dedupe      — canonical URL, within-run shingles, corpus-wide MinHash LSH
 8 collect     — sources + documents + entity links (fingerprinted, idempotent)
 9 extract     — typed claims with quantities, domain, polarity (rule:v1, +model
                 with verbatim-quote validation)
10 corroborate — independent-domain agreement
11 verify      — primary-source confirmation on the subject's official pages
12 contradict  — numeric / status / claim-vs-experience conflicts
13 recurse     — child questions for contradictions and newly seen products
14 synthesise  — answer from verified claims (model synthesis only when configured)
15 findings    — top claims stored as findings with verification-based confidence
16 metrics     — information gain, cache reuse, duplicates, latency, cost

Without a model the system never presents rule output as model analysis."""
from __future__ import annotations

import json
import re
import sqlite3
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from typing import Callable
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

from .. import embed, llm, search
from ..connectors.providers import PROVIDERS, Item, _terms
from ..db import connect, dumps, now_iso, stable_hash, tx
from ..fetch import FetchError
from ..intel.taxonomy import classify_failures, classify_themes
from ..store import add_edge, index_doc, norm_alias, upsert_source
from . import agents
from . import extract as X
from . import verify as V
from .areas import AREAS

MAX_ROUNDS = 4
MIN_GAIN = 0.15
MAX_DEPTH = 2
CACHE_TTL_H = {"hackernews": 12, "hn_comments": 12, "arxiv": 72, "openalex": 168, "github": 48, "github_issues": 24,
               "app_store": 24, "exa": 24}
VERIFICATION = ("primary_confirmed", "corroborated", "primary", "unverified", "contradicted")
# Finding confidence = a base for how the claim was checked, plus a step per independent registrable domain that agrees
# (capped). A vendor describing itself is one interested source, so an uncorroborated vendor statement ("primary") ranks
# below a third-party claim that other independent domains confirm. These are ranking weights, not probabilities.
CONF_BASE = {"primary_confirmed": 0.65, "corroborated": 0.6, "primary": 0.55, "unverified": 0.45, "contradicted": 0.3}
CONF_STEP, CONF_MAX_STEPS, CONF_CAP = 0.08, 3, 0.9


def finding_confidence(verification: str | None, corroborations: int | None) -> float:
    base = CONF_BASE.get(verification or "", 0.4)
    if verification == "contradicted":
        return base  # an open contradiction is not outweighed by agreement elsewhere until someone reviews it
    return round(min(CONF_CAP, base + CONF_STEP * min(int(corroborations or 0), CONF_MAX_STEPS)), 3)


def rank_for_findings(claims: list[dict]) -> list[dict]:
    """Best-supported first; untyped ("other") claims last among equals; then more independent agreement."""
    return sorted(claims, key=lambda c: (-finding_confidence(c["verification"], c["corroborations"]), c["claim_type"] == "other",
                                         -(c["corroborations"] or 0)))


def _shingles(t: str) -> set[str]:
    w = re.findall(r"\w+", t.lower())
    return {" ".join(w[i:i + 3]) for i in range(max(1, len(w) - 2))}


def _jaccard(a: set, b: set) -> float:
    return len(a & b) / max(1, len(a | b))


def canonical_url(u: str) -> str:
    p = urlparse(u.strip())
    q = [(k, v) for k, v in parse_qsl(p.query) if not k.lower().startswith(("utm_", "ref", "fbclid", "gclid", "mc_"))]
    host = p.netloc.lower().removeprefix("www.")
    path = p.path.rstrip("/") or "/"
    frag = p.fragment if p.fragment.startswith("review-") else ""
    return urlunparse(("https", host, path, "", urlencode(q), frag))


class CorpusLSH:
    """Corpus-wide near-duplicate index (MinHash LSH over document text), rebuilt when the corpus grows."""
    _n = -1
    _lsh = None
    PERM = 64

    @classmethod
    def mh(cls, text: str):
        from datasketch import MinHash
        m = MinHash(num_perm=cls.PERM)
        for sh in _shingles(text[:3000]):
            m.update(sh.encode())
        return m

    @classmethod
    def get(cls, conn):
        from datasketch import MinHashLSH
        n = conn.execute("SELECT COUNT(*) FROM documents").fetchone()[0]
        if cls._lsh is None or n != cls._n:
            lsh = MinHashLSH(threshold=0.8, num_perm=cls.PERM)
            for r in conn.execute("SELECT id, title, body FROM documents WHERE body IS NOT NULL AND length(body) > 200"):
                try:
                    lsh.insert(r["id"], cls.mh(f"{r['title']} {r['body']}"))
                except ValueError:
                    pass
            cls._lsh, cls._n = lsh, n
        return cls._lsh


def _mentions(conn: sqlite3.Connection, text: str) -> list[str]:
    """Entity linking: product/company aliases appearing as whole words.

    Single-word aliases are often ordinary words ("dots", "muse", "spark", "town"). For those
    we require a capitalised mention that is not sentence-initial, or the vendor named nearby."""
    t = " " + norm_alias(text) + " "
    out = []
    for alias, eid, vendor in _alias_cache(conn):
        if len(alias) < 4 or f" {alias} " not in t:
            continue
        if " " not in alias and alias.isalpha() and alias in _ambiguous(conn):
            cap = re.search(r"(?<![.!?:]\s)(?<!^)\b" + re.escape(alias.capitalize()) + r"\b", text) or \
                re.search(r"\b" + re.escape(alias.upper()) + r"\b", text)
            if not (cap or (vendor and f" {vendor} " in t and vendor != alias)):
                continue
        out.append(eid)
    return sorted(set(out))


_ALIASES: tuple[tuple, list] | None = None
_AMBIG: tuple[tuple, set] | None = None


def _alias_key(conn) -> tuple:
    """Cache key for alias-derived caches: which database, and its alias table's size and newest row
    (a count alone collides across databases and after delete+insert)."""
    path = conn.execute("PRAGMA database_list").fetchone()[2]
    return (path, *conn.execute("SELECT COUNT(*), COALESCE(MAX(rowid),0) FROM entity_aliases").fetchone())


def _ambiguous(conn) -> set[str]:
    """Single-word aliases that also occur as ordinary lowercase words in the corpus ("dots", "muse", "spark")."""
    global _AMBIG
    n = _alias_key(conn)
    if _AMBIG and _AMBIG[0] == n:
        return _AMBIG[1]
    single = {r[0] for r in conn.execute("SELECT alias FROM entity_aliases") if r[0].isalpha() and " " not in r[0] and len(r[0]) >= 4}
    corpus = " ".join(r[0] or "" for r in conn.execute("SELECT body FROM documents WHERE body IS NOT NULL ORDER BY random() LIMIT 1500"))
    lower_words: dict[str, int] = {}
    for w in re.findall(r"\b[a-z]{4,}\b", corpus):
        lower_words[w] = lower_words.get(w, 0) + 1
    amb = {a for a in single if lower_words.get(a, 0) >= 3}
    _AMBIG = (n, amb)
    return amb


def _alias_cache(conn):
    global _ALIASES
    n = _alias_key(conn)
    if not _ALIASES or _ALIASES[0] != n:
        _ALIASES = (n, [(r[0], r[1], norm_alias(r[2] or "").split(" ")[0] or None) for r in conn.execute(
            """SELECT a.alias, a.entity_id, json_extract(e.attrs,'$.vendor') FROM entity_aliases a JOIN entities e ON e.id=a.entity_id
               WHERE e.type IN ('product','company')""")])
    return _ALIASES[1]


def formulate(conn, question: dict, payload: dict) -> list[str]:
    area = AREAS.get(question["area"], {})
    subj = payload.get("subject") or {}
    qs = []
    for t in area.get("queries", []):
        try:
            qs.append(t.format(product=subj.get("name", ""), capability=subj.get("name", "")).strip())
        except (KeyError, IndexError):
            qs.append(t)
    qs = [q for q in qs if q and "{" not in q] or [question["question"]]
    if llm.available():
        try:
            extra = llm.complete_json(conn, llm.untrusted("question", question["question"], 600) + f"\nExisting queries: {qs}\n"
                                      "Propose up to 3 additional short web/arXiv search queries that would find PRIMARY evidence. JSON list of strings.",
                                      purpose="query_formulation", tier="fast", max_tokens=300)
            qs += [q for q in extra if isinstance(q, str)][:3]
        except (llm.LLMUnavailable, llm.BudgetExceeded, ValueError):
            pass
    return list(dict.fromkeys(qs))[:8]


def _cached(conn, provider: str, query: str) -> dict | None:
    ttl = CACHE_TTL_H.get(provider, 24)
    cut = (datetime.now(timezone.utc) - timedelta(hours=ttl)).replace(microsecond=0).isoformat()
    r = conn.execute("""SELECT id, result_urls, results, new_results FROM provider_queries WHERE provider=? AND query_norm=?
                        AND ran_at>=? AND error IS NULL ORDER BY id DESC LIMIT 1""", (provider, norm_alias(query), cut)).fetchone()
    return dict(r) if r else None


def _store_results(conn, query_id: int, res: list[Item]) -> None:
    """Keep what a provider call returned so a cache hit can re-surface it (migration 8)."""
    conn.executemany("INSERT OR IGNORE INTO provider_results(query_id,rank,url,title,published,kind,text,meta) VALUES(?,?,?,?,?,?,?,?)",
                     [(query_id, i, it.url, it.title or "", it.published, it.kind, (it.text or "")[:4000], dumps(it.meta or {}))
                      for i, it in enumerate(res[:20])])


def _prune_results(conn) -> None:
    cut = (datetime.now(timezone.utc) - timedelta(hours=max(CACHE_TTL_H.values(), default=24))).replace(microsecond=0).isoformat()
    conn.execute("DELETE FROM provider_results WHERE query_id IN (SELECT id FROM provider_queries WHERE ran_at < ?)", (cut,))


def _reuse_cached(conn, hit: dict, provider: str, role: str, seen: set[str], unavailable: set[str]) -> list[dict]:
    """Re-surface what a cached provider call returned, for the current question. Before this, a cache hit was
    only counted, so a question asked after another one with the same query lost those results.
    Items come from the result cache (migration 8) or, for calls made before it, from the document an earlier run
    stored. A URL with neither is counted, not refetched: refetching would defeat the cache.
    Reused items still pass this question's relevance gate and dedupe. Canonical URLs that could not be reused are
    added to `unavailable` (a set, so a URL several cached queries returned counts once)."""
    rows = conn.execute("SELECT url, title, published, kind, text, meta FROM provider_results WHERE query_id=? ORDER BY rank",
                        (hit["id"],)).fetchall()
    if rows:
        found = [{"url": r["url"], "title": r["title"], "published": r["published"], "kind": r["kind"], "text": r["text"],
                  "meta": json.loads(r["meta"] or "{}")} for r in rows]
    else:
        found = []
        for u in json.loads(hit.get("result_urls") or "[]"):
            cu = canonical_url(u)
            if cu in seen:
                continue
            d = conn.execute("SELECT title, published, body, attrs FROM documents WHERE id=?", (f"disc:{stable_hash(cu)}",)).fetchone()
            if not d or not d["body"]:
                unavailable.add(cu)
                continue
            a = json.loads(d["attrs"] or "{}")
            found.append({"url": u, "title": d["title"], "published": d["published"], "kind": a.get("evidence_kind") or "web",
                          "text": d["body"], "meta": a.get("meta") or {}})
    out = []
    for f in found:
        cu = canonical_url(f["url"])
        if cu in seen:
            continue
        seen.add(cu)
        known = conn.execute("SELECT 1 FROM sources WHERE url IN (?,?)", (f["url"], cu)).fetchone()
        out.append({**f, "canonical": cu, "text": (f["text"] or "")[:4000], "provider": provider, "previously_known": bool(known),
                    "role": role, "from_cache": True})
    return out


def _call(provider: str, query: str, limit: int, subject: dict | None) -> tuple[list[Item], int, str | None]:
    """Runs in a worker thread with its own connection (SQLite connections are not shared across threads)."""
    t0 = time.monotonic()
    c = connect()
    try:
        p = PROVIDERS[provider]
        if provider == "vendor_feed":
            feed = (subject or {}).get("feed_url") or p.discover(c, (subject or {}).get("official_url"))
            items = p.read(c, feed, limit=15) if feed else []
            if feed and subject is not None:
                subject["feed_url"] = feed
        elif provider == "web_page":
            it = p.read(c, (subject or {}).get("official_url"))
            items = [it] if it else []
        else:
            items = p.search(c, query, limit=limit)
            if not items and len(query.split()) > 3:  # adaptive broadening of over-specific queries
                items = p.search(c, " ".join(_terms(query, 3)), limit=limit)
        return items, int((time.monotonic() - t0) * 1000), None
    except (FetchError, Exception) as e:  # provider failure is recorded; research continues
        return [], int((time.monotonic() - t0) * 1000), f"{type(e).__name__}: {str(e)[:200]}"
    finally:
        c.close()


def _subject_info(conn, subject: dict | None) -> dict | None:
    if not subject or not subject.get("id"):
        return subject
    r = conn.execute("SELECT attrs FROM entities WHERE id=?", (subject["id"],)).fetchone()
    if not r:
        return subject
    a = json.loads(r["attrs"] or "{}")
    official = X.official_domains(conn).get(subject["id"], set())
    urls = [u for u in (a.get("official_urls") or []) if (urlparse(u).netloc or "").lower().removeprefix("www.") in official]
    return {**subject, "official_url": urls[0] if urls else None, "feed_url": a.get("feed_url")}


def run(conn: sqlite3.Connection, question_id: int, payload: dict, checkpoint: dict,
        save: Callable[[dict], bool], job_id: int | None = None) -> dict:
    q = dict(conn.execute("SELECT * FROM research_questions WHERE id=?", (question_id,)).fetchone())
    if q.get("subject") and not payload.get("subject"):
        payload = {**payload, "subject": json.loads(q["subject"])}
    cp = checkpoint or {}
    trace: list[dict] = cp.get("trace", [])
    t_start = time.monotonic()

    def stage(name, detail):
        trace.append({"stage": name, "at": now_iso(), **detail})
        cp["trace"] = trace
        if not save(cp):
            raise InterruptedError("cancelled")

    last_touch = [time.monotonic()]

    def touch(every_s: float = 60.0):
        """Keep the job's lease alive inside a long stage without writing a half-finished checkpoint."""
        if time.monotonic() - last_touch[0] >= every_s:
            last_touch[0] = time.monotonic()
            if not save(None):
                raise InterruptedError("cancelled")

    conn.execute("UPDATE research_questions SET status='investigating', job_id=?, updated_at=? WHERE id=?", (job_id, now_iso(), question_id))
    subject = _subject_info(conn, payload.get("subject"))

    # 1 formulate
    if "queries" not in cp:
        cp["queries"] = formulate(conn, q, payload)
        stage("formulate", {"queries": cp["queries"]})
    # 2 retrieve existing knowledge (knowledge reuse before any external call)
    if "internal" not in cp:
        hits = search.hybrid(conn, q["question"], limit=12)
        known_claims = conn.execute("SELECT COUNT(*) FROM claims WHERE entity_id=?", ((subject or {}).get("id"),)).fetchone()[0] if subject else 0
        cp["internal"] = [{"doc_type": h["doc_type"], "doc_id": h["doc_id"], "title": h["title"]} for h in hits]
        cp["known_claims"] = known_claims
        stage("retrieve", {"internal_hits": len(hits), "known_claims_about_subject": known_claims})
    # 3 gaps
    if "gaps" not in cp:
        gaps = []
        if len(cp["internal"]) < 5:
            gaps.append("little internal evidence on this question")
        if not any(h["doc_type"] in ("document", "event") for h in cp["internal"]):
            gaps.append("no primary documents or dated events linked")
        if subject and cp.get("known_claims", 0) < 5:
            gaps.append("few extracted claims about the subject")
        cp["gaps"] = gaps
        stage("gaps", {"gaps": gaps})
    # 4 hypotheses (model only)
    if "hypotheses" not in cp:
        hyps = []
        if llm.available():
            try:
                hyps = llm.complete_json(conn, llm.untrusted("question", q["question"], 600) + "\n"
                                         + llm.untrusted("internal-evidence-titles", "\n".join(h["title"] for h in cp["internal"]), 4000) + "\n"
                                         "Give 2-4 competing, falsifiable hypotheses as a JSON list of strings.",
                                         purpose="hypotheses", tier="default", max_tokens=500, job_id=job_id)
            except (llm.LLMUnavailable, llm.BudgetExceeded, ValueError):
                hyps = []
        cp["hypotheses"] = hyps
        cp["hypotheses_mode"] = "model" if hyps else "none (no model configured)"
        stage("hypotheses", {"count": len(hyps), "mode": cp["hypotheses_mode"]})
    # 5 plan micro-agents
    if "roles" not in cp:
        runs = agents.plan(conn, q, subject, cp["queries"], payload.get("depth", "standard"),
                           has_primary=bool(subject and subject.get("official_url")))
        cp["roles"] = [r.__dict__ for r in runs]
        stage("plan", {"roles": [{"role": r.role, "providers": r.providers, "budget": r.budget, "prior_yield": round(r.yield_prior, 3)}
                                 for r in runs]})
    roles = [agents.RoleRun(**r) for r in cp["roles"]]
    # 6 discover (concurrent, cached, adaptive)
    seen: set[str] = set(cp.get("seen_urls", []))
    items: list[dict] = cp.get("items", [])
    errors: list[str] = cp.get("errors", [])
    stats = cp.get("stats", {"calls": 0, "cache_hits": 0, "results": 0, "new": 0, "latency_ms": []})
    stats.setdefault("cache_reused", 0)
    unavailable: set[str] = set(cp.get("cache_unavailable_urls", []))
    rounds = cp.get("rounds", 0)
    while rounds < MAX_ROUNDS and not cp.get("discovery_done"):
        tasks = []
        hits_here = 0
        for r in roles:
            if r.calls >= r.budget or (rounds >= 1 and r.results and r.gain() < MIN_GAIN):
                continue
            for p in r.providers:
                if r.calls >= r.budget:
                    break
                qi = r.calls // max(1, len(r.providers))
                if p in ("vendor_feed", "web_page"):
                    if rounds > 0:
                        continue
                    query = f"{p}:{(subject or {}).get('official_url')}"
                else:
                    if qi >= len(r.queries):
                        continue
                    query = r.queries[qi]
                r.calls += 1
                hit = _cached(conn, p, query) if p not in ("vendor_feed",) else None
                if hit:
                    before = len(unavailable)
                    reused = _reuse_cached(conn, hit, p, r.role, seen, unavailable)
                    items += reused
                    stats["cache_hits"] += 1
                    hits_here += 1
                    stats["cache_reused"] += len(reused)
                    r.log.append({"provider": p, "query": query, "cached": True, "results": hit["results"], "reused": len(reused),
                                  "unavailable": len(unavailable) - before})
                    continue
                tasks.append((r, p, query))
        if not tasks and not hits_here:
            cp.update({"discovery_done": True, "seen_urls": sorted(seen), "items": items, "stats": stats,
                       "cache_unavailable_urls": sorted(unavailable),
                       "roles": [r.__dict__ for r in roles]})
            break
        results = []
        if tasks:
            with ThreadPoolExecutor(max_workers=6) as ex:
                futs = [(r, p, query, ex.submit(_call, p, query, 8, subject)) for r, p, query in tasks]
                results = [(r, p, query, f.result()) for r, p, query, f in futs]
        rnd_total = rnd_new = 0
        for r, p, query, (res, ms, err) in results:
            stats["calls"] += 1
            stats["latency_ms"].append(ms)
            new_here = 0
            for it in res:
                cu = canonical_url(it.url)
                if cu in seen:
                    continue
                seen.add(cu)
                known = conn.execute("SELECT 1 FROM sources WHERE url IN (?,?)", (it.url, cu)).fetchone()
                new_here += 0 if known else 1
                items.append({"url": it.url, "canonical": cu, "title": it.title, "published": it.published, "text": it.text[:4000],
                              "kind": it.kind, "provider": it.provider, "meta": it.meta, "previously_known": bool(known), "role": r.role})
            r.results += len(res)
            r.new += new_here
            rnd_total += len(res)
            rnd_new += new_here
            r.log.append({"provider": p, "query": query, "results": len(res), "new": new_here, "ms": ms, "error": err})
            if err:
                errors.append(f"{r.role}/{p}: {err}")
            cur = conn.execute("""INSERT INTO provider_queries(provider,query_norm,ran_at,results,new_results,result_urls,latency_ms,error)
                                  VALUES(?,?,?,?,?,?,?,?)""", (p, norm_alias(query), now_iso(), len(res), new_here,
                                                                dumps([i.url for i in res][:20]), ms, err))
            if not err:
                _store_results(conn, cur.lastrowid, res)
        if tasks:
            _prune_results(conn)
        stats["results"] += rnd_total
        stats["new"] += rnd_new
        rounds += 1
        gain = rnd_new / rnd_total if rnd_total else 0.0
        cp.update({"seen_urls": sorted(seen), "items": items, "rounds": rounds, "errors": errors, "stats": stats,
                   "cache_unavailable_urls": sorted(unavailable),
                   "roles": [r.__dict__ for r in roles]})
        stage("discover", {"round": rounds, "calls": len(tasks), "cache_hits": hits_here, "results": rnd_total, "new": rnd_new, "gain": round(gain, 3),
                           "by_role": {r.role: {"calls": r.calls, "results": r.results, "new": r.new} for r in roles}})
        # a cache hit costs nothing, so a round answered only from the cache does not end discovery: the next
        # round's queries may be cached too. Live results still stop it when they bring too little that is new.
        if (rnd_total == 0 and not hits_here) or (rnd_total and gain < MIN_GAIN):
            cp["discovery_done"] = True
    if subject and subject.get("id") and subject.get("feed_url"):
        ent = conn.execute("SELECT attrs FROM entities WHERE id=?", (subject["id"],)).fetchone()
        if ent:
            a = json.loads(ent["attrs"])
            if a.get("feed_url") != subject["feed_url"]:
                a["feed_url"] = subject["feed_url"]
                conn.execute("UPDATE entities SET attrs=? WHERE id=?", (dumps(a), subject["id"]))

    # 7a relevance gate: keep items that mention the subject or are semantically close to the question
    items, irrelevant = _relevance_gate(conn, q, subject, items)
    # 7b dedupe: within-run shingles + corpus-wide MinHash (syndicated / re-posted content)
    lsh = CorpusLSH.get(conn)
    kept, sh, dup_run, dup_corpus = [], [], 0, 0
    for it in items:
        body = f"{it['title']} {it['text']}"
        s_ = _shingles(it["title"] + " " + it["text"][:500])
        if any(_jaccard(s_, o) > 0.6 for o in sh):
            dup_run += 1
            continue
        if len(it["text"]) > 200 and not it["previously_known"]:
            near = [d for d in lsh.query(CorpusLSH.mh(body)) if d != f"disc:{stable_hash(it['canonical'])}"]
            if near:
                it["near_duplicate_of"] = near[:3]
                dup_corpus += 1
                continue
        sh.append(s_)
        kept.append(it)
    # 8 collect + 9 extract
    official = X.official_domains(conn)
    findings, all_claims = [], []
    with tx(conn):
        for it in kept:
            touch()  # model extraction can take minutes over many documents; the lease is 5 minutes
            text = f"{it['title']} {it['text']}"
            ents = _mentions(conn, text)
            themes = classify_themes(text)
            fms = classify_failures(text, negative_only=False)
            sid = upsert_source(conn, it["url"], title=it["title"], kind=it["kind"], published_at=it["published"], origin=it["provider"])
            did = f"disc:{stable_hash(it['canonical'])}"
            kind = it["kind"] if it["kind"] in ("paper", "repo") else "discovered"
            conn.execute(
                """INSERT INTO documents(id,kind,title,url,authors,published,venue,track,topic,summary,body,attrs,origin,first_seen,last_seen)
                   VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET last_seen=excluded.last_seen""",
                (did, kind, it["title"], it["url"],
                 ", ".join(it["meta"].get("authors", [])[:6]) if it["meta"].get("authors") else None, it["published"],
                 it["provider"], q["area"], q["area"], it["text"][:600], it["text"],
                 dumps({"meta": it["meta"], "entities": ents, "themes": themes, "failure_modes": fms, "question_id": question_id,
                        "evidence_kind": it["kind"], "role": it["role"], "subject_id": (subject or {}).get("id")}),
                 it["provider"], now_iso(), now_iso()),
            )
            index_doc(conn, "document", did, it["title"], it["text"][:4000], tags=f"{q['area']} {' '.join(themes)} {it['kind']}")
            for e in ents:
                add_edge(conn, did, e, "mentions", origin="research")
            cl = X.extract(conn, text=it["text"], title=it["title"], url=it["url"], kind=it["kind"], published=it["published"],
                           document_id=did, mentions=ents, subject_id=(subject or {}).get("id"), official=official)
            if llm.available() and it["kind"] in ("primary", "web", "discovered", "discussion"):
                cl += X.model_extract(conn, text=it["text"], url=it["url"], kind=it["kind"], published=it["published"],
                                      document_id=did, job_id=job_id)
            all_claims += cl
            domain = (urlparse(it["url"]).netloc or "").removeprefix("www.")
            findings.append({"url": it["url"], "title": it["title"], "domain": domain, "entities": ents, "themes": themes,
                             "failure_modes": fms, "source_id": sid, "new": not it["previously_known"], "published": it["published"],
                             "kind": it["kind"], "role": it["role"], "from_cache": bool(it.get("from_cache"))})
        new_claim_ids = X.store(conn, all_claims, question_id=question_id)
        # verify every claim from this run's documents, not only newly inserted ones: after a crash and resume the
        # claims already exist, and they must still be corroborated, checked and turned into findings
        dids = [f"disc:{stable_hash(it['canonical'])}" for it in kept]
        claim_ids = sorted({*new_claim_ids, *(r[0] for k in range(0, len(dids), 500) for r in conn.execute(
            f"SELECT id FROM claims WHERE document_id IN ({','.join('?' * len(dids[k:k + 500]))})", dids[k:k + 500]))})
    domains = {f["domain"] for f in findings}
    stage("collect", {"kept": len(kept), "irrelevant_dropped": irrelevant, "duplicates_within_run": dup_run, "near_duplicates_in_corpus": dup_corpus,
                      "independent_domains": len(domains), "claims_extracted": len(all_claims), "claims_new": len(new_claim_ids),
                      "claims_for_verification": len(claim_ids)})
    # 10-12 verification
    with tx(conn):
        corr = V.corroborate(conn, claim_ids)
        contra = V.find_contradictions(conn, claim_ids, question_id)
    touch(0)
    with tx(conn):
        prim = V.verify_primary(conn, claim_ids, max_pages=int(payload.get("verify_pages", 4)))
    stage("verify", {"corroboration": corr, "contradictions": contra, "primary": prim})
    claims = [dict(r) for r in conn.execute(
        f"SELECT id, text, claim_type, polarity, entity_id, domain, category, source_url, verification, corroborations, published "
        f"FROM claims WHERE id IN ({','.join('?' * len(claim_ids)) or 'NULL'})", claim_ids)]
    # 13 recursion: child questions (bounded depth)
    children = []
    depth = int(q.get("depth") or 0)
    if depth < MAX_DEPTH:
        with tx(conn):
            for x in conn.execute("""SELECT x.id, x.kind, x.explanation, a.entity_id, a.text ta, b.text tb FROM contradictions x
                                     JOIN claims a ON a.id=x.claim_a JOIN claims b ON b.id=x.claim_b
                                     WHERE x.question_id=? AND x.kind IN ('numeric','status','claim_vs_experience') LIMIT 2""", (question_id,)):
                name = conn.execute("SELECT name FROM entities WHERE id=?", (x["entity_id"],)).fetchone()
                txt = f"Resolve conflicting evidence about {name[0] if name else x['entity_id']}: \"{x['ta'][:90]}\" vs \"{x['tb'][:90]}\""
                cid = _new_question(conn, txt, "product_development", f"contradiction #{x['id']} found by question #{question_id}",
                                    q["priority"] * 0.9, "research", f"contradiction:{x['id']}",
                                    {"id": x["entity_id"], "name": name[0] if name else x["entity_id"], "type": "product"},
                                    parent_id=question_id, depth=depth + 1)
                if cid:
                    children.append(cid)
            for it in kept:
                if it["kind"] == "app" and it["meta"].get("ratings") and len(children) < 4:
                    nm = it["title"]
                    if not _mentions(conn, nm) and re.search(r"\b(ai|agent|assistant|gpt|copilot)\b", nm, re.I):
                        cid = _new_question(conn, f"Is '{nm}' (by {it['meta'].get('seller')}) a personal AI agent we should track, and what does it do?",
                                            "competitor_discovery", f"seen in App Store results for question #{question_id}",
                                            q["priority"] * 0.7, "research", f"untracked_app:{it['meta'].get('app_id')}",
                                            {"name": nm, "type": "product", "app_id": it["meta"].get("app_id")},
                                            parent_id=question_id, depth=depth + 1)
                        if cid:
                            children.append(cid)
    stage("recurse", {"children": children, "depth": depth})
    # 14 synthesis
    synthesis = None
    if llm.available() and claims:
        try:
            evid = "\n".join(llm.untrusted(urlparse(c["source_url"]).netloc, f"[{c['verification']}] {c['text']} ({c['source_url']})", 600)
                             for c in claims[:25])
            synthesis = llm.complete_json(
                conn,
                llm.untrusted("question", q["question"], 600) + "\n" + llm.untrusted("hypotheses", json.dumps(cp.get("hypotheses")), 2000)
                + f"\nExtracted claims:\n{evid}\n\n"
                "Return JSON {\"answer\":str,\"recommendations\":[str],\"experiments\":[str],\"follow_up_questions\":[str],"
                "\"hypothesis_assessment\":[{\"hypothesis\":str,\"status\":\"supported|refuted|open\"}]}. Use only the claims given.",
                purpose="synthesis", tier="deep", max_tokens=1800, job_id=job_id)
        except (llm.LLMUnavailable, llm.BudgetExceeded, ValueError) as e:
            errors.append(f"synthesis: {e}")
    # 15 findings: verified claims, ranked
    ranked = rank_for_findings(claims)
    stored = 0
    with tx(conn):
        for c in ranked[:12]:
            against = [r[0] for r in conn.execute("""SELECT CASE WHEN claim_a=? THEN claim_b ELSE claim_a END FROM contradictions
                                                      WHERE (claim_a=? OR claim_b=?) AND status='open'""", (c["id"], c["id"], c["id"]))]
            stored += _store_finding(conn, question_id, job_id, c["text"], c["category"],
                                     finding_confidence(c["verification"], c["corroborations"]),
                                     [c["source_url"]], against, f"claim #{c['id']} ({c['claim_type']}); verification: {c['verification']}"
                                     + (f"; corroborated by {c['corroborations']} other domain(s)" if c["corroborations"] else ""),
                                     claim_id=c["id"])
        for fq in ((synthesis or {}).get("follow_up_questions") or [])[:3]:
            if depth < MAX_DEPTH and isinstance(fq, str):
                # model-proposed questions wait for human approval: they never spend budget on their own
                nid = _new_question(conn, fq, q["area"], f"model follow-up from question #{question_id} (awaiting approval)",
                                    0.5 * q["priority"] + 0.25, "research", parent_id=question_id, depth=depth + 1)
                if nid:
                    conn.execute("UPDATE research_questions SET needs_approval=1 WHERE id=?", (nid,))
        by_type: dict[str, int] = {}
        for c in claims:
            by_type[c["claim_type"]] = by_type.get(c["claim_type"], 0) + 1
        ver = {k: sum(1 for c in claims if c["verification"] == k) for k in VERIFICATION}
        answer = (synthesis or {}).get("answer") or _deterministic_answer(q, findings, ranked, by_type, ver, contra, children)
        lat = sorted(stats["latency_ms"]) or [0]
        result = {
            "question": q["question"], "area": q["area"], "queries": cp["queries"], "rounds": rounds,
            "internal_hits": cp["internal"], "gaps": cp["gaps"], "hypotheses": cp.get("hypotheses"),
            "hypotheses_mode": cp.get("hypotheses_mode"),
            "roles": [{"role": r.role, "label": agents.ROLES[r.role]["label"], "providers": r.providers, "budget": r.budget,
                       "calls": r.calls, "results": r.results, "new": r.new, "gain": round(r.gain(), 3), "log": r.log} for r in roles],
            "evidence": findings, "claims": claims[:60], "errors": errors, "children": children,
            "synthesis": synthesis, "synthesis_mode": "model" if synthesis else "deterministic (rule-extracted claims; no model configured)",
            "answer": answer,
            "metrics": {"sources": len(findings), "new_sources": sum(f["new"] for f in findings),
                        "duplicates": dup_run + dup_corpus, "near_duplicates_in_corpus": dup_corpus, "irrelevant_dropped": irrelevant, "independent_domains": len(domains),
                        "provider_calls": stats["calls"], "cache_hits": stats["cache_hits"],
                        # items re-surfaced from cached provider calls, and how many of them passed this question's gate
                        "cache_reused": stats.get("cache_reused", 0), "cache_reused_kept": sum(f["from_cache"] for f in findings),
                        # distinct cached URLs with no stored text that no live call in this run returned either
                        "cache_unavailable": len(set(cp.get("cache_unavailable_urls", [])) - set(cp.get("seen_urls", []))),
                        "latency_p50_ms": lat[len(lat) // 2], "latency_p95_ms": lat[min(len(lat) - 1, int(len(lat) * 0.95))],
                        "claims": len(claims), "claims_by_type": by_type, "verification": ver,
                        "contradictions": contra["contradictions"], "primary_confirmed": prim.get("confirmed", 0),
                        "findings_stored": stored, "children": len(children),
                        # information gain = share of raw provider results that became NEW, relevant, non-duplicate
                        # sources of this run (after the relevance gate and dedupe); discovery_novelty is the raw
                        # new-URL ratio before those filters (kept for comparison with older runs)
                        # (reused cache items are left out: the denominator counts live provider results only)
                        "information_gain": round(sum(f["new"] for f in findings if not f["from_cache"]) / max(1, stats["results"]), 3),
                        "discovery_novelty": round(stats["new"] / max(1, stats["results"]), 3),
                        "raw_results": stats["results"],
                        "wall_s": round(time.monotonic() - t_start, 1)},
            "trace": trace,
        }
        conn.execute("UPDATE research_questions SET status='answered', answer=?, updated_at=? WHERE id=?",
                     (answer[:4000], now_iso(), question_id))
    return result


REL_MIN = 0.30


def _relevance_gate(conn, q: dict, subject: dict | None, items: list[dict]) -> tuple[list[dict], int]:
    """Search APIs match words, not meaning. Items must mention the subject entity (alias match) or be
    semantically related to the question (cosine ≥ REL_MIN); without embeddings, ≥2 shared key terms."""
    if not items:
        return items, 0
    terms = {t.lower() for t in _terms(q["question"], 8)}
    aliases = set()
    if subject and subject.get("id"):
        aliases = {r[0] for r in conn.execute("SELECT alias FROM entity_aliases WHERE entity_id=?", (subject["id"],)) if len(r[0]) >= 4}
    texts = [f"{it['title']}. {it['text'][:800]}" for it in items]
    sims = None
    if embed.available():
        qv = embed.encode([q["question"]])[0]
        sims = embed.encode(texts) @ qv
    vendor = None
    if subject and subject.get("id"):
        r = conn.execute("SELECT json_extract(attrs,'$.vendor') FROM entities WHERE id=?", (subject["id"],)).fetchone()
        vendor = norm_alias(r[0]) if r and r[0] else None
    keep = []
    for i, it in enumerate(items):
        t = " " + norm_alias(texts[i]) + " "
        if it["kind"] == "app" and vendor:  # same-named apps from other developers are different products
            seller = norm_alias(it["meta"].get("seller") or "")
            if vendor.split()[0] not in seller:
                continue
        mentions_subject = any(f" {a} " in t for a in aliases)
        if subject and subject.get("id") and it["role"] in ("skeptic", "news_scout", "user_voice", "app_scout") and not mentions_subject:
            it["relevance"] = round(float(sims[i]), 3) if sims is not None else None
            if sims is None or sims[i] < REL_MIN + 0.1:  # subject-focused roles must actually be about the subject
                continue
        elif not mentions_subject:
            ok = (sims[i] >= REL_MIN) if sims is not None else (len(terms & set(t.split())) >= 2)
            if not ok:
                continue
        it["relevance"] = round(float(sims[i]), 3) if sims is not None else None
        keep.append(it)
    return keep, len(items) - len(keep)


def _deterministic_answer(q, findings, claims, by_type, ver, contra, children) -> str:
    parts = [f"{len(findings)} sources kept ({sum(f['new'] for f in findings)} new) → {len(claims)} extracted claims "
             f"({', '.join(f'{v} {k}' for k, v in sorted(by_type.items(), key=lambda x: -x[1])[:5]) or 'none'})."]
    strong = [c for c in claims if c["verification"] in ("primary_confirmed", "primary", "corroborated")]
    if strong:
        parts.append("Best-supported: " + " | ".join(f"[{c['verification']}] {c['text'][:160]}" for c in strong[:3]))
    elif claims:
        parts.append("No claim is independently verified yet; strongest unverified: " + claims[0]["text"][:160])
    if contra["contradictions"]:
        parts.append(f"{contra['contradictions']} contradiction(s) detected and queued for resolution.")
    if children:
        parts.append(f"{len(children)} follow-up investigation(s) spawned.")
    parts.append("Rule-based extraction; no model synthesis was run.")
    return " ".join(parts)


def it_text(items, url):
    for i in items:
        if i["url"] == url:
            return i["text"][:1000]
    return ""


def _store_finding(conn, qid, jid, claim, category, conf, urls, contradicts, verification, claim_id: int | None = None) -> int:
    if not claim:
        return 0
    allowed = {"confirmed_fact", "independent_observation", "vendor_claim", "third_party_report", "user_experience",
               "scientific_finding", "inference", "prediction", "hypothesis", "unknown"}
    cur = conn.execute(
        """INSERT OR IGNORE INTO findings(question_id,job_id,claim,claim_hash,category,confidence,source_urls,contradicts,verification,created_at,claim_id)
           VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
        (qid, jid, claim, stable_hash(norm_alias(claim)), category if category in allowed else "inference", conf,
         dumps(urls), dumps(contradicts or []), verification, now_iso(), claim_id))
    if cur.rowcount:
        index_doc(conn, "finding", str(cur.lastrowid), claim[:200], claim, tags=category)
    return cur.rowcount


def _new_question(conn, text, area, rationale, priority, by, gap_signal=None, subject=None, parent_id=None, depth=0) -> int | None:
    key = stable_hash(norm_alias(text))
    cur = conn.execute(
        """INSERT OR IGNORE INTO research_questions(question,area,rationale,priority,created_by,gap_signal,subject,dedupe_key,
           created_at,updated_at,parent_id,depth) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""",
        (text[:500], area, rationale, max(0.0, min(1.0, priority)), by, gap_signal, dumps(subject) if subject else None, key,
         now_iso(), now_iso(), parent_id, depth))
    return cur.lastrowid if cur.rowcount else None
