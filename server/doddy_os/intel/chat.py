"""Conversational intelligence: intent routing → structured queries + hybrid
retrieval → (optional) grounded model answer.

Only the retrieved, relevant slice is sent to a model — never the whole
database. Without a model the answer is composed deterministically from the
same retrieved items, so every sentence still maps to a citation."""
from __future__ import annotations

import json
import re
import sqlite3
from datetime import datetime, timedelta, timezone

from .. import llm, search
from ..store import resolve_entity
from . import analytics, doddy, metrics, opportunities


def _cite(title, url=None, date=None, kind=None, ref=None, category=None):
    return {"title": title, "url": url, "date": date, "type": kind, "ref": ref, "category": category}


def _product_in(conn, q: str) -> str | None:
    for m in re.finditer(r"[A-Z][\w\-]+(?:\s[A-Z][\w\-]+)?", q):
        e = resolve_entity(conn, m.group(0), "product")
        if e:
            return e
    for tok in re.findall(r"\w{4,}", q.lower()):
        e = resolve_entity(conn, tok, "product")
        if e:
            return e
    return None


def route(conn: sqlite3.Connection, q: str) -> tuple[str, list[dict], list[dict]]:
    ql = q.lower()
    items: list[dict] = []
    cites: list[dict] = []
    if any(k in ql for k in ("today", "happened", "this week", "latest", "news")):
        since = (datetime.now(timezone.utc) - timedelta(days=7)).date().isoformat()
        for e in analytics.timeline(conn, since=since)[:15]:
            items.append({"kind": "event", **e})
            cites.append(_cite(f"{e['product']}: {e['title']}", (e["links"] or [[None]])[0][0], e["date"], "event", e["product_id"], e["category"]))
        return "recent_events", items, cites
    if any(k in ql for k in ("fastest", "developing", "velocity", "shipping")):
        for v in analytics.velocity(conn)[:10]:
            items.append({"kind": "velocity", **v})
            cites.append(_cite(f"{v['product']} — {v['events_30d']} events/30d, {v['events_90d']}/90d", None, None, "velocity", v["product_id"]))
        return "velocity", items, cites
    if any(k in ql for k in ("complain", "complaint", "frustrat", "users say", "feedback")):
        pid = _product_in(conn, q)

        def complaints(product: str | None) -> list:
            sql, args = "SELECT * FROM feedback WHERE polarity<=0", []
            if product:
                sql += " AND product_id=?"
                args.append(product.split(":", 1)[1])
            return conn.execute(sql + " ORDER BY COALESCE(date,checked_at) DESC LIMIT 15", args).fetchall()
        rows = complaints(pid)
        intent = "complaints"
        if pid and not rows:  # e.g. DODDY named as who the answer is for: this store holds no reports about it (its users' data is kept apart)
            rows, intent = complaints(None), "complaints_all"
        for f in rows:
            items.append({"kind": "feedback", **dict(f)})
            cites.append(_cite(f"{f['product_id']}: {f['topic']}", f["url"], f["date"] or f["checked_at"], "user_experience", f["id"], "user_experience"))
        return intent, items, cites
    if any(k in ql for k in ("market gap", "largest gap", "opportunit")):
        for o in opportunities.list_scored(conn)[:6]:
            items.append({"kind": "opportunity", "id": o["id"], "title": o["title"], "score": o["score"],
                          "evidence": o["evidence"], "counter": o["counter_evidence"]})
            cites.append(_cite(f"Opportunity: {o['title']} (score {o['score']})", None, o["updated_at"][:10], "opportunity", o["id"], "inference"))
        return "opportunities", items, cites
    if any(k in ql for k in ("build next", "30 days", "should we build", "what should doddy", "roadmap", "priorit")):
        for r in doddy.recommendations(conn)[:6]:
            items.append({"kind": "recommendation", **{k: r[k] for k in ("id", "title", "domain", "priority", "score", "evidence", "relevant_files")}})
            cites.append(_cite(f"Recommendation: {r['title']}", None, None, "doddy", r["id"], "inference"))
        return "doddy_recommendations", items, cites
    if any(k in ql for k in ("not been investigated", "not investigated", "blind spot", "unanswered", "haven't")):
        m = metrics.compute(conn, persist=False)
        items.append({"kind": "blind_spots", "areas": m["blind_spots"]})
        cites.append(_cite("Research metrics: areas never investigated", None, None, "metrics", "blind_spots", "unknown"))
        for r in conn.execute("SELECT id, question, area, priority FROM research_questions WHERE status='open' ORDER BY priority DESC LIMIT 10"):
            items.append({"kind": "open_question", **dict(r)})
            cites.append(_cite(f"Open question #{r['id']}: {r['question']}", None, None, "question", str(r["id"]), "unknown"))
        return "research_gaps", items, cites
    if any(k in ql for k in ("contradict", "against our strategy", "counter-evidence", "counter evidence")):
        for o in opportunities.list_scored(conn):
            for c in o["counter_evidence"]:
                items.append({"kind": "counter", "opportunity": o["title"], "text": c})
                cites.append(_cite(f"Counter-evidence for {o['title']}", None, None, "opportunity", o["id"], "inference"))
        for d in conn.execute("SELECT id, title, counter_evidence FROM decisions"):
            for c in json.loads(d["counter_evidence"]):
                items.append({"kind": "counter", "decision": d["title"], "text": c})
                cites.append(_cite(f"Decision #{d['id']} counter-evidence", None, None, "decision", str(d["id"])))
        return "contradictions", items, cites
    doc_types = None
    if any(k in ql for k in ("github", "repositor", "open-source", "open source")):
        doc_types = ["document"]
    for h in search.hybrid(conn, q, limit=12, doc_types=doc_types):
        it, c = _hydrate(conn, h)
        if it:
            items.append(it)
            cites.append(c)
    return "search", items, cites


def _hydrate(conn, h) -> tuple[dict | None, dict | None]:
    t, i = h["doc_type"], h["doc_id"]
    if t == "product":
        e = conn.execute("SELECT name, attrs FROM entities WHERE id=?", (i,)).fetchone()
        if e:
            a = json.loads(e["attrs"])
            return ({"kind": "product", "id": i, "name": e["name"], "type": a.get("product_type"), "price": a.get("price")},
                    _cite(e["name"], a.get("paeval_url"), a.get("as_of"), "product", i, "third_party_report"))
    if t == "fact":
        o = conn.execute("SELECT entity_id, value, status, tier, category, as_of, source_urls FROM observations WHERE key=? AND valid_to IS NULL", (i,)).fetchone()
        if o:
            urls = json.loads(o["source_urls"])
            return ({"kind": "fact", "product": o["entity_id"], "value": o["value"], "status": o["status"], "tier": o["tier"], "as_of": o["as_of"]},
                    _cite(h["title"], urls[0] if urls else None, o["as_of"], "fact", i, o["category"]))
    if t == "feedback":
        f = conn.execute("SELECT * FROM feedback WHERE id=?", (i,)).fetchone()
        if f:
            return ({"kind": "feedback", **dict(f)}, _cite(f["topic"], f["url"], f["date"] or f["checked_at"], "feedback", i, "user_experience"))
    if t in ("document", "event", "doddy", "finding"):
        if t == "document":
            d = conn.execute("SELECT id, kind, title, url, published, summary, track FROM documents WHERE id=?", (i,)).fetchone()
            if d:
                cat = "scientific_finding" if d["kind"] == "paper" else "third_party_report"
                return ({"kind": d["kind"], **dict(d)}, _cite(d["title"], d["url"], d["published"], d["kind"], i, cat))
        if t == "event":
            o = conn.execute("SELECT entity_id, value, as_of, source_urls, category FROM observations WHERE key=? AND valid_to IS NULL", (i,)).fetchone()
            if o:
                v = json.loads(o["value"])
                urls = json.loads(o["source_urls"])
                return ({"kind": "event", "product": o["entity_id"], **v, "date": o["as_of"]},
                        _cite(v.get("title"), urls[0] if urls else None, o["as_of"], "event", i, o["category"]))
        if t == "doddy":
            e = conn.execute("SELECT name, type, attrs FROM entities WHERE id=?", (i,)).fetchone()
            if e:
                return ({"kind": e["type"], "id": i, "name": e["name"], **{k: v for k, v in json.loads(e["attrs"]).items() if k in ("status", "description", "evidence_paths", "domain")}},
                        _cite(e["name"], None, None, "doddy", i, "confirmed_fact"))
        if t == "finding":
            f = conn.execute("SELECT * FROM findings WHERE id=?", (int(i),)).fetchone()
            if f:
                urls = json.loads(f["source_urls"])
                return ({"kind": "finding", **dict(f)}, _cite(f["claim"][:120], urls[0] if urls else None, f["created_at"][:10], "finding", i, f["category"]))
    return None, None


_POLISH_LETTERS = re.compile(r"[ąćęłńóśźżĄĆĘŁŃÓŚŹŻ]")
_POLISH_WORDS = re.compile(r"\b(czy|jak|jakie|jaki|jaka|się|sie|jest|są|dla|nie|oraz|który|które|dlaczego|kiedy|gdzie|czego|możemy|"
                           r"powinniśmy|użytkownicy|uzytkownicy|konkurencja|najczęściej|najczesciej)\b", re.I)


def looks_polish(q: str) -> bool:
    # these function words do not occur in English, so one is enough; a Polish question with neither a Polish
    # letter nor one of them is searched as typed
    return bool(_POLISH_LETTERS.search(q) or _POLISH_WORDS.search(q))


def english_query(conn: sqlite3.Connection, q: str) -> str:
    """Evidence is indexed in English and the router reads English cues, so a Polish question is first rewritten
    as an English search question by the cheap model. The answer is still written from the original question.
    Without a model, or on any failure, the question is used as asked."""
    if not (llm.available() and looks_polish(q)):
        return q
    try:
        t = llm.complete(
            conn, "Rewrite this question as one short English question for searching a knowledge base about personal AI "
                  "agents. Keep product and company names exactly as written. Where they fit, use the plain words 'complain', "
                  "'latest news', 'fastest developing', 'opportunities', 'what should we build', 'contradict' or "
                  "'not investigated'.\n" + llm.untrusted("question", q, 500),
            purpose="chat_query", tier="fast", max_tokens=120, system="Output only the English question, on one line, nothing else.")
    except (llm.LLMUnavailable, llm.BudgetExceeded):
        return q
    line = (llm.plain_text(t).splitlines() or [""])[0].strip()[:300]
    return line or q


def answer(conn: sqlite3.Connection, q: str, use_model: bool = True) -> dict:
    searched_as = english_query(conn, q) if use_model else q
    intent, items, cites = route(conn, searched_as)
    # number citations
    for n, c in enumerate(cites, 1):
        c["n"] = n
    if not items:
        return {"question": q, "intent": intent, "mode": "deterministic", "answer": "No matching evidence in the knowledge base. "
                "Consider submitting this as a research request.", "citations": [], "items": [], "confidence": "none"}
    if use_model and llm.available():
        ctx = "\n".join(f"[{c['n']}] ({c.get('category') or c.get('type')}, {c.get('date') or 'undated'}) {c['title']} :: "
                        + json.dumps(items[c['n'] - 1], ensure_ascii=False, default=str)[:900] for c in cites[:20])
        try:
            text = llm.complete(conn, f"Question: {q}\n\nEvidence (numbered):\n" + llm.untrusted("knowledge-base", ctx, 24000) +
                                "\n\nAnswer using only this evidence and cite it as [n]. Give dates where they matter, say how sure "
                                "you are, call vendor claims, user experiences, inferences and predictions what they are, "
                                "and say what the evidence does not tell us."
                                + (" Note: no user reports are recorded for the product named in the question, so this evidence is about "
                                   "other products; say so." if intent == "complaints_all" else ""),
                                purpose="chat", tier="default", max_tokens=900, system=llm.VOICE + llm.REPLY_IN_QUESTION_LANGUAGE)
            text = llm.plain_text(text)
            out = {"question": q, "intent": intent, "mode": "model", "answer": text, "citations": cites[:20], "items": items[:20],
                   "confidence": "grounded in cited items"}
            if searched_as != q:
                out["searched_as"] = searched_as
            return out
        except (llm.LLMUnavailable, llm.BudgetExceeded) as e:
            fallback_note = f" (model unavailable: {e})"
    else:
        fallback_note = ""
    lines = [_line(it, c) for it, c in zip(items[:12], cites[:12])]
    head = {"recent_events": "Dated market events in the last 7 days:", "velocity": "Products ranked by tracked events (30/90 days):",
            "complaints": "Most recent negative or mixed user reports (selected, not representative):",
            "complaints_all": "No user reports are recorded for the product you named, so these are the most recent across all products "
                              "(selected, not representative):",
            "opportunities": "Highest-scoring opportunities (default weights; adjustable in Opportunity Radar):",
            "doddy_recommendations": "Top research-backed engineering recommendations for DODDY:",
            "research_gaps": "Research blind spots and open questions:", "contradictions": "Counter-evidence recorded against current hypotheses:",
            "search": "Most relevant evidence:"}[intent]
    out = {"question": q, "intent": intent, "mode": "deterministic" + fallback_note, "answer": head + "\n" + "\n".join(lines),
           "citations": cites[:12], "items": items[:12], "confidence": "retrieval only — no model synthesis"}
    if searched_as != q:  # the answer call can fail after the rewrite worked: the evidence was still chosen on the rewrite
        out["searched_as"] = searched_as
    return out


def _line(it: dict, c: dict) -> str:
    k = it.get("kind")
    n = c["n"]
    if k == "event":
        return f"- {c.get('date')}: {it.get('product') or ''} — {it.get('title')} [{n}]"
    if k == "velocity":
        return f"- {it['product']}: {it['events_30d']} events in 30d, {it['events_90d']} in 90d (acceleration ×{it['acceleration']}) [{n}]"
    if k == "feedback":
        return f"- {it.get('product_id')}: {it.get('topic')} — {(it.get('summary') or '')[:160]} [{n}]"
    if k == "opportunity":
        return f"- {it['title']} — score {it['score']} [{n}]"
    if k == "recommendation":
        return f"- {it['title']} ({it['domain']}, {it['priority']}) — {len(it['evidence']['competitors_with_capability'])} competitors already cover it [{n}]"
    if k == "blind_spots":
        return f"- Areas never investigated: {', '.join(it['areas']) or 'none'}"
    if k == "open_question":
        return f"- #{it['id']} ({it['area']}): {it['question']} [{n}]"
    if k == "counter":
        return f"- {it.get('opportunity') or it.get('decision')}: {it['text']} [{n}]"
    return f"- {c['title']} ({c.get('category') or c.get('type')}, {c.get('date') or 'undated'}) [{n}]"
