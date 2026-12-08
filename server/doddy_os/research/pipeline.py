"""Deep-research pipeline: one run investigates one research question.

Stages (each recorded in the job checkpoint so a crashed run resumes):
 1 formulate     → search queries (+ model refinement when available)
 2 retrieve      → existing internal knowledge (hybrid search)
 3 gaps          → what internal knowledge does not cover
 4 hypotheses    → competing hypotheses (model) / templates (deterministic)
 5 discover      → adaptive multi-provider rounds; stops on low information gain
 6 collect       → store sources + discovered documents, fingerprinted
 7 extract       → entity mentions, themes, failure modes (deterministic)
 8 dedupe        → near-duplicate collapse (shingle Jaccard)
 9 verify        → independent-domain corroboration rule
10 contradict    → model critical review when available
11-16 synthesise → findings, recommendations, experiments, follow-up questions

Without a configured model, stages 4/10/11 degrade to deterministic outputs
and the result says so explicitly; nothing is presented as model analysis."""
from __future__ import annotations

import re
import sqlite3
from typing import Callable
from urllib.parse import urlparse

from .. import llm, search
from ..connectors.providers import PROVIDERS, Item, _terms
from ..db import dumps, now_iso, stable_hash, tx
from ..fetch import FetchError
from ..intel.taxonomy import classify_failures, classify_themes
from ..store import add_edge, index_doc, norm_alias, upsert_source
from .areas import AREAS

MAX_ROUNDS = 4
MIN_GAIN = 0.15


def _shingles(t: str) -> set[str]:
    w = re.findall(r"\w+", t.lower())
    return {" ".join(w[i:i + 3]) for i in range(max(1, len(w) - 2))}


def _jaccard(a: set, b: set) -> float:
    return len(a & b) / max(1, len(a | b))


def _mentions(conn: sqlite3.Connection, text: str) -> list[str]:
    """Cheap entity linking: product/company aliases appearing as whole words."""
    t = " " + norm_alias(text) + " "
    out = []
    for alias, eid in _alias_cache(conn):
        if len(alias) >= 4 and f" {alias} " in t:
            out.append(eid)
    return sorted(set(out))


_ALIASES: tuple[int, list] | None = None


def _alias_cache(conn):
    global _ALIASES
    n = conn.execute("SELECT COUNT(*) FROM entity_aliases").fetchone()[0]
    if not _ALIASES or _ALIASES[0] != n:
        _ALIASES = (n, [(r[0], r[1]) for r in conn.execute(
            "SELECT a.alias, a.entity_id FROM entity_aliases a JOIN entities e ON e.id=a.entity_id WHERE e.type IN ('product','company')")])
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
            extra = llm.complete_json(conn, f"Research question: {question['question']}\nExisting queries: {qs}\n"
                                      "Propose up to 3 additional short web/arXiv search queries that would find PRIMARY evidence. JSON list of strings.",
                                      purpose="query_formulation", tier="fast", max_tokens=300)
            qs += [q for q in extra if isinstance(q, str)][:3]
        except (llm.LLMUnavailable, llm.BudgetExceeded, ValueError):
            pass
    return list(dict.fromkeys(qs))[:8]


def run(conn: sqlite3.Connection, question_id: int, payload: dict, checkpoint: dict,
        save: Callable[[dict], bool], job_id: int | None = None) -> dict:
    q = dict(conn.execute("SELECT * FROM research_questions WHERE id=?", (question_id,)).fetchone())
    if q.get("subject") and not payload.get("subject"):
        import json
        payload = {**payload, "subject": json.loads(q["subject"])}
    area = AREAS.get(q["area"], {})
    cp = checkpoint or {}
    trace: list[dict] = cp.get("trace", [])

    def stage(name, detail):
        trace.append({"stage": name, "at": now_iso(), **detail})
        cp["trace"] = trace
        if not save(cp):
            raise InterruptedError("cancelled")

    conn.execute("UPDATE research_questions SET status='investigating', job_id=?, updated_at=? WHERE id=?", (job_id, now_iso(), question_id))

    # 1 formulate
    if "queries" not in cp:
        cp["queries"] = formulate(conn, q, payload)
        stage("formulate", {"queries": cp["queries"]})
    # 2 retrieve existing knowledge
    if "internal" not in cp:
        hits = search.hybrid(conn, q["question"], limit=12)
        cp["internal"] = [{"doc_type": h["doc_type"], "doc_id": h["doc_id"], "title": h["title"]} for h in hits]
        stage("retrieve", {"internal_hits": len(hits)})
    # 3 gaps
    if "gaps" not in cp:
        gaps = []
        if len(cp["internal"]) < 5:
            gaps.append("little internal evidence on this question")
        if not any(h["doc_type"] in ("document", "event") for h in cp["internal"]):
            gaps.append("no primary documents or dated events linked")
        cp["gaps"] = gaps
        stage("gaps", {"gaps": gaps})
    # 4 hypotheses
    if "hypotheses" not in cp:
        hyps = []
        if llm.available():
            try:
                hyps = llm.complete_json(conn, f"Question: {q['question']}\nInternal evidence titles: {[h['title'] for h in cp['internal']]}\n"
                                         "Give 2-4 competing, falsifiable hypotheses as a JSON list of strings.",
                                         purpose="hypotheses", tier="default", max_tokens=500, job_id=job_id)
            except (llm.LLMUnavailable, llm.BudgetExceeded, ValueError):
                hyps = []
        cp["hypotheses"] = hyps
        cp["hypotheses_mode"] = "model" if hyps else "none (no model configured)"
        stage("hypotheses", {"count": len(hyps), "mode": cp["hypotheses_mode"]})
    # 5-6 adaptive discovery
    providers = [PROVIDERS[p] for p in area.get("providers", []) if p in PROVIDERS and PROVIDERS[p].available()]
    seen_urls: set[str] = set(cp.get("seen_urls", []))
    items: list[dict] = cp.get("items", [])
    rounds = cp.get("rounds", 0)
    errors = cp.get("errors", [])
    while rounds < MAX_ROUNDS and not cp.get("discovery_done"):
        qi = rounds % max(1, len(cp["queries"]))
        query = cp["queries"][qi]
        new, total = 0, 0
        for p in providers:
            try:
                res: list[Item] = p.search(conn, query, limit=8)
                if not res and len(query.split()) > 3:  # adaptive: broaden over-specific queries
                    res = p.search(conn, " ".join(_terms(query)[:3]), limit=8)
            except (FetchError, Exception) as e:  # provider failure is recorded, research continues
                errors.append(f"{p.name}: {str(e)[:200]}")
                continue
            for it in res:
                total += 1
                if it.url in seen_urls:
                    continue
                seen_urls.add(it.url)
                known = conn.execute("SELECT 1 FROM sources WHERE url=?", (it.url,)).fetchone()
                if not known:
                    new += 1
                items.append({"url": it.url, "title": it.title, "published": it.published, "text": it.text[:3000],
                              "kind": it.kind, "provider": it.provider, "meta": it.meta, "previously_known": bool(known)})
        rounds += 1
        gain = new / total if total else 0.0
        cp.update({"seen_urls": sorted(seen_urls), "items": items, "rounds": rounds, "errors": errors})
        stage("discover", {"round": rounds, "query": query, "results": total, "new": new, "gain": round(gain, 3)})
        if total == 0 or (rounds >= 2 and gain < MIN_GAIN) or rounds >= len(cp["queries"]) * 2:
            cp["discovery_done"] = True
    # 8 semantic dedupe
    kept, sh = [], []
    for it in items:
        s = _shingles(it["title"] + " " + it["text"][:500])
        if any(_jaccard(s, o) > 0.6 for o in sh):
            it["duplicate"] = True
            continue
        sh.append(s)
        kept.append(it)
    # 6-7 collect + extract + 9 verify (deterministic)
    findings = []
    with tx(conn):
        for it in kept:
            text = f"{it['title']} {it['text']}"
            ents = _mentions(conn, text)
            themes = classify_themes(text)
            fms = classify_failures(text, negative_only=False)
            sid = upsert_source(conn, it["url"], title=it["title"], kind=it["kind"], published_at=it["published"], origin=it["provider"])
            did = f"disc:{stable_hash(it['url'])}"
            conn.execute(
                """INSERT INTO documents(id,kind,title,url,authors,published,venue,track,topic,summary,body,attrs,origin,first_seen,last_seen)
                   VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET last_seen=excluded.last_seen""",
                (did, it["kind"] if it["kind"] in ("paper", "repo") else "discovered", it["title"], it["url"],
                 ", ".join(it["meta"].get("authors", [])[:6]) if it["meta"].get("authors") else None, it["published"],
                 it["provider"], q["area"], q["area"], it["text"][:600], it["text"],
                 dumps({"meta": it["meta"], "entities": ents, "themes": themes, "failure_modes": fms, "question_id": question_id}),
                 it["provider"], now_iso(), now_iso()),
            )
            index_doc(conn, "document", did, it["title"], it["text"][:4000], tags=f"{q['area']} {' '.join(themes)}")
            for e in ents:
                add_edge(conn, did, e, "mentions", origin="research")
            domain = (urlparse(it["url"]).netloc or "").removeprefix("www.")
            findings.append({"url": it["url"], "title": it["title"], "domain": domain, "entities": ents, "themes": themes,
                             "failure_modes": fms, "source_id": sid, "new": not it["previously_known"], "published": it["published"]})
    domains = {f["domain"] for f in findings}
    stage("collect", {"kept": len(kept), "duplicates": len(items) - len(kept), "independent_domains": len(domains)})

    # 10-16 synthesis
    synthesis = None
    if llm.available() and findings:
        try:
            evid = "\n".join(llm.untrusted(f["domain"], f"{f['title']} ({f['published']}) {f['url']}\n{it_text(kept, f['url'])}", 1200)
                             for f in findings[:15])
            synthesis = llm.complete_json(
                conn,
                f"Research question: {q['question']}\nHypotheses: {cp.get('hypotheses')}\nEvidence:\n{evid}\n\n"
                "Return JSON {\"findings\":[{\"claim\":str,\"category\":one of [confirmed_fact,independent_observation,vendor_claim,"
                "third_party_report,user_experience,scientific_finding,inference,prediction,hypothesis],\"confidence\":0..1,"
                "\"source_urls\":[urls from evidence only],\"contradicted_by\":[urls]}],\"answer\":str,\"recommendations\":[str],"
                "\"experiments\":[str],\"follow_up_questions\":[str],\"hypothesis_assessment\":[{\"hypothesis\":str,\"status\":supported|refuted|open}]}",
                purpose="synthesis", tier="deep", max_tokens=2500, job_id=job_id)
        except (llm.LLMUnavailable, llm.BudgetExceeded, ValueError) as e:
            synthesis = None
            errors.append(f"synthesis: {e}")
    stored = 0
    allowed_urls = {f["url"] for f in findings}
    with tx(conn):
        if synthesis:
            for f in synthesis.get("findings", [])[:30]:
                urls = [u for u in f.get("source_urls", []) if u in allowed_urls]  # output validation: no invented sources
                if not urls:
                    continue
                n_dom = len({urlparse(u).netloc for u in urls})
                conf = min(float(f.get("confidence", 0.5)), 0.9 if n_dom >= 2 else 0.6)
                stored += _store_finding(conn, question_id, job_id, f.get("claim", "")[:1000], f.get("category", "inference"),
                                         conf, urls, f.get("contradicted_by", []), "model synthesis; " +
                                         ("corroborated by ≥2 domains" if n_dom >= 2 else "single domain"))
        else:
            for f in findings:
                if not f["new"]:
                    continue
                claim = f"New {('paper' if 'arxiv' in f['domain'] else 'source')}: {f['title']}"
                cat = "scientific_finding" if "arxiv" in f["domain"] else "third_party_report"
                stored += _store_finding(conn, question_id, job_id, claim, cat, 0.4, [f["url"]], [],
                                         "deterministic signal (no model synthesis); claim = source title")
        follow = (synthesis or {}).get("follow_up_questions", [])[:3]
        for fq in follow:
            _new_question(conn, fq, q["area"], f"follow-up from question #{question_id}", 0.5 * q["priority"] + 0.25, "research")
        answer = (synthesis or {}).get("answer") or (
            f"{len(findings)} sources collected ({sum(f['new'] for f in findings)} new) across {len(domains)} domains. "
            "No model synthesis was run (no model provider configured); review the evidence list.")
        result = {
            "question": q["question"], "area": q["area"], "queries": cp["queries"], "rounds": rounds,
            "internal_hits": cp["internal"], "gaps": cp["gaps"], "hypotheses": cp.get("hypotheses"),
            "hypotheses_mode": cp.get("hypotheses_mode"),
            "evidence": findings, "duplicates": len(items) - len(kept), "errors": errors,
            "synthesis": synthesis, "synthesis_mode": "model" if synthesis else "deterministic",
            "metrics": {"sources": len(findings), "new_sources": sum(f["new"] for f in findings),
                        "duplicates": len(items) - len(kept), "independent_domains": len(domains), "findings_stored": stored,
                        "information_gain": round(sum(f["new"] for f in findings) / max(1, len(items)), 3)},
            "trace": trace,
        }
        conn.execute("UPDATE research_questions SET status='answered', answer=?, updated_at=? WHERE id=?",
                     (answer[:4000], now_iso(), question_id))
    return result


def it_text(items, url):
    for i in items:
        if i["url"] == url:
            return i["text"][:1000]
    return ""


def _store_finding(conn, qid, jid, claim, category, conf, urls, contradicts, verification) -> int:
    if not claim:
        return 0
    allowed = {"confirmed_fact", "independent_observation", "vendor_claim", "third_party_report", "user_experience",
               "scientific_finding", "inference", "prediction", "hypothesis", "unknown"}
    cur = conn.execute(
        """INSERT OR IGNORE INTO findings(question_id,job_id,claim,claim_hash,category,confidence,source_urls,contradicts,verification,created_at)
           VALUES(?,?,?,?,?,?,?,?,?,?)""",
        (qid, jid, claim, stable_hash(norm_alias(claim)), category if category in allowed else "inference", conf,
         dumps(urls), dumps(contradicts or []), verification, now_iso()))
    if cur.rowcount:
        index_doc(conn, "finding", str(cur.lastrowid), claim[:200], claim, tags=category)
    return cur.rowcount


def _new_question(conn, text, area, rationale, priority, by, gap_signal=None, subject=None) -> int | None:
    key = stable_hash(norm_alias(text))
    cur = conn.execute(
        """INSERT OR IGNORE INTO research_questions(question,area,rationale,priority,created_by,gap_signal,subject,dedupe_key,created_at,updated_at)
           VALUES(?,?,?,?,?,?,?,?,?,?)""",
        (text[:500], area, rationale, max(0.0, min(1.0, priority)), by, gap_signal, dumps(subject) if subject else None, key,
         now_iso(), now_iso()))
    return cur.lastrowid if cur.rowcount else None
