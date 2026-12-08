"""Research-engine v2 API: claims, verification, contradictions, monitors,
metric series, provider yield, consumer clusters, forecasts and question trees.

Read endpoints are open; writes require the same `writer` guard as api.py and
are recorded in audit_log. Every list is bounded."""
from __future__ import annotations

import json

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field

from . import jobs
from .db import audit, now_iso, rows
from .intel import forecast, founder, voice
from .research import agents, director
from .research.monitors import KINDS

router = APIRouter()


def _db():  # late import: api.py includes this router
    from .api import db as _d
    yield from _d()


def _w(request: Request) -> str:
    from .api import writer as _wr
    return _wr(request)


CLAIM_COLS = ("id, text, claim_type, polarity, entity_id, entities, domain, numbers, category, source_url, source_domain, document_id, "
              "published, extracted_by, is_primary, verification, corroborations, question_id, monitor_id, created_at")


def _origin_sql(origin: str | None) -> tuple[str, list]:
    if origin == "paeval":
        return " AND extracted_by LIKE 'paeval%'", []
    if origin == "research":
        return " AND extracted_by NOT LIKE 'paeval%'", []
    return "", []


# --------------------------------------------------------------------------- claims
@router.get("/api/research/claims")
def claims(type: str | None = None, verification: str | None = None, entity: str | None = None, domain: str | None = None,
           q: str | None = Query(None, max_length=200), origin: str | None = Query(None, pattern="^(paeval|research)$"),
           monitor: str | None = None, question: int | None = None,
           limit: int = Query(100, ge=1, le=500), offset: int = Query(0, ge=0), conn=Depends(_db)):
    where, args = " WHERE 1=1", []
    for col, v in (("claim_type", type), ("verification", verification), ("entity_id", entity), ("domain", domain),
                   ("monitor_id", monitor), ("question_id", question)):
        if v is not None and v != "":
            where += f" AND {col}=?"
            args.append(v)
    if q:
        where += " AND text LIKE ?"
        args.append(f"%{q}%")
    o, oa = _origin_sql(origin)
    where += o
    args += oa
    total = conn.execute("SELECT COUNT(*) FROM claims" + where, args).fetchone()[0]
    items = rows(conn.execute(f"SELECT {CLAIM_COLS} FROM claims{where} ORDER BY COALESCE(published, created_at) DESC, id DESC LIMIT ? OFFSET ?",
                              (*args, limit, offset)), ("entities", "numbers"))
    facet = lambda col: dict(conn.execute(f"SELECT {col}, COUNT(*) FROM claims{where} GROUP BY 1 ORDER BY 2 DESC LIMIT 30", args).fetchall())  # noqa: E731
    return {"total": total, "items": items,
            "facets": {"type": facet("claim_type"), "verification": facet("verification"), "category": facet("category"),
                       "extractor": facet("extracted_by"), "domain": facet("domain")},
            "note": "Claims are atomic statements extracted from collected documents (rule extractor or verbatim-quoted model "
                    "extraction) and from PAEval records. 'primary' = stated on an official vendor domain; 'corroborated' = "
                    "independent domains agree; 'primary_confirmed' = re-found on the vendor's own page."}


@router.get("/api/research/claims/{cid}")
def claim_detail(cid: int, conn=Depends(_db)):
    c = conn.execute(f"SELECT {CLAIM_COLS} FROM claims WHERE id=?", (cid,)).fetchone()
    if not c:
        a = conn.execute("SELECT row, archived_at, reason FROM claims_archive WHERE id=?", (cid,)).fetchone()
        if not a:
            raise HTTPException(404, "claim not found")
        # superseded claims stay inspectable: findings that cited them can still be traced
        d = json.loads(a["row"])
        for k in ("entities", "numbers"):
            d[k] = json.loads(d.get(k) or "[]")
        return {**d, "archived": True, "archived_at": a["archived_at"], "archive_reason": a["reason"], "contradictions": [],
                "document": None, "same_entity_type": []}
    d = rows([c], ("entities", "numbers"))[0]
    d["contradictions"] = _contradictions(conn, "WHERE x.claim_a=? OR x.claim_b=?", [cid, cid], 50)
    d["document"] = None
    if d["document_id"]:
        r = conn.execute("SELECT id, url, title, published, attrs FROM documents WHERE id=?", (d["document_id"],)).fetchone()
        if r:
            d["document"] = {**dict(r), "attrs": json.loads(r["attrs"] or "{}")}
    d["same_entity_type"] = rows(conn.execute(f"""SELECT {CLAIM_COLS} FROM claims WHERE entity_id IS ? AND claim_type=? AND id<>?
                                                 ORDER BY verification='corroborated' DESC, id DESC LIMIT 10""",
                                              (d["entity_id"], d["claim_type"], cid)), ("entities", "numbers"))
    return d


# --------------------------------------------------------------------------- contradictions
def _contradictions(conn, where: str, args: list, limit: int) -> list[dict]:
    out = []
    for r in conn.execute(f"""SELECT x.*, a.text at, a.source_url au, a.source_domain ad, a.category ac, a.entity_id ae, a.published ap,
                                     b.text bt, b.source_url bu, b.source_domain bd, b.category bc, b.entity_id be, b.published bp
                              FROM contradictions x JOIN claims a ON a.id=x.claim_a JOIN claims b ON b.id=x.claim_b {where}
                              ORDER BY x.status='open' DESC, x.id DESC LIMIT ?""", (*args, limit)):
        out.append({"id": r["id"], "kind": r["kind"], "similarity": r["similarity"], "explanation": r["explanation"], "status": r["status"],
                    "resolution": r["resolution"], "question_id": r["question_id"], "created_at": r["created_at"],
                    "a": {"id": r["claim_a"], "text": r["at"], "url": r["au"], "domain": r["ad"], "category": r["ac"], "entity_id": r["ae"], "published": r["ap"]},
                    "b": {"id": r["claim_b"], "text": r["bt"], "url": r["bu"], "domain": r["bd"], "category": r["bc"], "entity_id": r["be"], "published": r["bp"]}})
    return out


@router.get("/api/research/contradictions")
def contradictions(status: str | None = Query(None, pattern="^(open|resolved|dismissed)$"), conn=Depends(_db)):
    where, args = ("WHERE x.status=?", [status]) if status else ("", [])
    return {"items": _contradictions(conn, where, args, 300),
            "stats": dict(conn.execute("SELECT status, COUNT(*) FROM contradictions GROUP BY 1").fetchall()),
            "kinds": dict(conn.execute("SELECT kind, COUNT(*) FROM contradictions GROUP BY 1").fetchall())}


class ContradictionIn(BaseModel):
    status: str = Field(pattern="^(open|resolved|dismissed)$")
    resolution: str | None = Field(None, max_length=2000)


@router.patch("/api/research/contradictions/{xid}")
def contradiction_update(xid: int, body: ContradictionIn, actor=Depends(_w), conn=Depends(_db)):
    if not conn.execute("SELECT 1 FROM contradictions WHERE id=?", (xid,)).fetchone():
        raise HTTPException(404, "contradiction not found")
    conn.execute("UPDATE contradictions SET status=?, resolution=? WHERE id=?", (body.status, body.resolution, xid))
    audit(conn, actor, "contradiction.update", str(xid), body.model_dump())
    return {"ok": True}


# --------------------------------------------------------------------------- monitors
@router.get("/api/monitors")
def list_monitors(kind: str | None = None, conn=Depends(_db)):
    q, a = "SELECT * FROM monitors", []
    if kind:
        q += " WHERE kind=?"
        a.append(kind)
    items = rows(conn.execute(q + " ORDER BY enabled DESC, last_status='error' DESC, next_run LIMIT 1000", a), ("config",))
    summary = rows(conn.execute("""SELECT kind, COUNT(*) total, SUM(enabled) enabled, SUM(runs>0) ran, SUM(last_status='error') erroring,
                                   SUM(items_total) items, SUM(new_items_total) new_items, ROUND(AVG(yield_ema),3) yield_ema,
                                   MIN(CASE WHEN enabled=1 THEN next_run END) next_due FROM monitors GROUP BY kind ORDER BY kind"""))
    return {"items": items, "summary": summary,
            "kinds": {k: {"base_interval_s": v[0], "min_interval_s": v[1], "max_interval_s": v[2]} for k, v in KINDS.items()}}


class MonitorIn(BaseModel):
    enabled: bool


@router.patch("/api/monitors/{mid}")
def monitor_update(mid: str, body: MonitorIn, actor=Depends(_w), conn=Depends(_db)):
    if not conn.execute("SELECT 1 FROM monitors WHERE id=?", (mid,)).fetchone():
        raise HTTPException(404, "monitor not found")
    conn.execute("UPDATE monitors SET enabled=?, failures=CASE WHEN ? THEN 0 ELSE failures END WHERE id=?", (int(body.enabled), int(body.enabled), mid))
    audit(conn, actor, "monitor.update", mid, body.model_dump())
    return {"ok": True}


@router.post("/api/monitors/{mid}/run")
def monitor_run(mid: str, actor=Depends(_w), conn=Depends(_db)):
    if not conn.execute("SELECT 1 FROM monitors WHERE id=?", (mid,)).fetchone():
        raise HTTPException(404, "monitor not found")
    r = jobs.enqueue(conn, "monitor", {"monitor_id": mid}, priority=85, dedupe_key=f"monitor:{mid}", requested_by=f"user:{actor}")
    audit(conn, actor, "monitor.run", mid, {"job": r["id"]})
    return r


@router.get("/api/metric-series")
def metric_series(entity: str | None = None, metric: str | None = None, conn=Depends(_db)):
    if not entity and not metric:
        return {"metrics": rows(conn.execute("""SELECT metric, COUNT(DISTINCT entity_id) entities, COUNT(*) points, MAX(at) latest
                                               FROM metric_series GROUP BY metric ORDER BY metric"""))}
    q, a = "SELECT m.entity_id, e.name, m.metric, m.at, m.value, m.source_url FROM metric_series m LEFT JOIN entities e ON e.id=m.entity_id WHERE 1=1", []
    if entity:
        q += " AND m.entity_id=?"
        a.append(entity)
    if metric:
        q += " AND m.metric=?"
        a.append(metric)
    pts = rows(conn.execute(q + " ORDER BY m.entity_id, m.metric, m.at LIMIT 5000", a))
    latest: dict[tuple, dict] = {}
    for p in pts:
        latest[(p["entity_id"], p["metric"])] = p
    return {"points": pts, "latest": sorted(latest.values(), key=lambda p: -(p["value"] or 0))}


# --------------------------------------------------------------------------- providers
@router.get("/api/research/providers")
def provider_stats(conn=Depends(_db)):
    out = []
    for r in conn.execute("""SELECT provider, COUNT(*) calls, SUM(error IS NOT NULL) errors, SUM(results) results, SUM(new_results) new_results,
                             MAX(ran_at) last_call FROM provider_queries GROUP BY provider ORDER BY calls DESC"""):
        lat = sorted(x[0] for x in conn.execute("SELECT latency_ms FROM provider_queries WHERE provider=? AND latency_ms IS NOT NULL", (r["provider"],)))
        pct = (lambda p: lat[min(len(lat) - 1, int(p * len(lat)))] if lat else None)
        out.append({**dict(r), "yield": round(agents.provider_yield(conn, r["provider"]), 3), "p50_ms": pct(0.5), "p95_ms": pct(0.95)})
    from .connectors.providers import PROVIDERS, load_state
    load_state(conn)
    return {"items": out, "catalogue": [p.describe() for p in PROVIDERS.values()],
            "note": "Yield = Laplace-smoothed share of results that were new to the corpus over the last 50 successful calls; "
                    "it drives each micro-agent's budget allocation."}


@router.post("/api/research/providers/check")
def check_providers(request: Request, conn=Depends(_db)):
    """Sends one minimal request per credentialed provider (Exa) to see whether a key reaches it. Never pays."""
    from .connectors.providers import check_providers as run_check
    actor = _w(request)
    r = run_check(conn)
    audit(conn, actor, "providers.check", "exa", r)
    return r


# --------------------------------------------------------------------------- question tree / run detail
@router.post("/api/research/questions/{qid}/approve")
def approve_question(qid: int, request: Request, conn=Depends(_db)):
    """Model-proposed follow-up questions never spend budget until a person approves them here."""
    actor = _w(request)
    r = director.approve(conn, qid)
    if not r:
        raise HTTPException(404, "question not found")
    audit(conn, actor, "research.question.approve", str(qid), r)
    return r


@router.post("/api/research/questions/{qid}/reject")
def reject_question(qid: int, request: Request, conn=Depends(_db)):
    actor = _w(request)
    if not director.reject(conn, qid):
        raise HTTPException(404, "question not found")
    audit(conn, actor, "research.question.reject", str(qid), {})
    return {"question_id": qid, "status": "rejected"}


@router.get("/api/research/questions/{qid}")
def question_detail(qid: int, conn=Depends(_db)):
    q = conn.execute("SELECT * FROM research_questions WHERE id=?", (qid,)).fetchone()
    if not q:
        raise HTTPException(404, "question not found")
    d = rows([q], ("subject", "hypotheses", "gap_signal"))[0]
    d["children"] = rows(conn.execute("SELECT id, question, area, status, depth, voi, priority FROM research_questions WHERE parent_id=? ORDER BY id", (qid,)))
    d["parent"] = rows(conn.execute("SELECT id, question, status FROM research_questions WHERE id=?", (d.get("parent_id"),))) if d.get("parent_id") else []
    jl = rows(conn.execute("SELECT id, status, created_at, started_at, finished_at, error, result, checkpoint FROM jobs WHERE kind='research' "
                           "AND json_extract(payload,'$.question_id')=? ORDER BY id DESC LIMIT 5", (qid,)), ("result", "checkpoint"))
    for j in jl:
        cp = j.pop("checkpoint", None) or {}
        res = j.get("result") or {}
        j["trace"] = res.get("trace") or cp.get("trace") or []
        j["roles"] = res.get("roles") or []
        j["metrics"] = res.get("metrics") or {}
        j.pop("result", None)
    d["jobs"] = jl
    d["findings"] = rows(conn.execute("SELECT * FROM findings WHERE question_id=? ORDER BY confidence DESC", (qid,)), ("entity_ids", "source_urls", "contradicts"))
    d["claims"] = rows(conn.execute(f"SELECT {CLAIM_COLS} FROM claims WHERE question_id=? ORDER BY is_primary DESC, corroborations DESC LIMIT 200", (qid,)),
                       ("entities", "numbers"))
    d["contradictions"] = _contradictions(conn, "WHERE x.question_id=?", [qid], 50)
    return d


# --------------------------------------------------------------------------- consumer voice
@router.get("/api/consumer/clusters")
def consumer_clusters(conn=Depends(_db)):
    runs = rows(conn.execute("SELECT run_at, kind, COUNT(*) clusters, SUM(size) claims FROM clusters GROUP BY run_at, kind ORDER BY run_at DESC LIMIT 60"))
    counts = dict(conn.execute("SELECT claim_type, COUNT(*) FROM claims WHERE claim_type IN ('complaint','demand') GROUP BY 1").fetchall())
    srcs = dict(conn.execute("""SELECT source_domain, COUNT(*) FROM claims WHERE claim_type IN ('complaint','demand')
                                GROUP BY 1 ORDER BY 2 DESC LIMIT 12""").fetchall())
    return {"clusters": voice.latest(conn), "runs": runs, "claim_counts": counts, "sources": srcs,
            "note": "Counts are collected public statements (HN comments, issues, PAEval community reports, research documents), not "
                    "population rates. Complaint/demand typing applies only to user-voice sources. Clusters need ≥2 statements."}


@router.post("/api/consumer/analyse")
def consumer_analyse(actor=Depends(_w), conn=Depends(_db)):
    r = voice.analyse(conn)
    audit(conn, actor, "consumer.analyse", None, r)
    return r


# --------------------------------------------------------------------------- forecasts
@router.get("/api/forecasts")
def forecasts(conn=Depends(_db)):
    items = rows(conn.execute("""SELECT p.*, e.name entity_name FROM predictions p LEFT JOIN entities e ON e.id=p.entity_id
                                 ORDER BY p.resolved_at IS NOT NULL, p.resolve_by, p.probability DESC LIMIT 1000"""), ("evidence", "resolution_rule"))
    res = [x for x in items if x["outcome"] in ("correct", "incorrect")]
    bins = []
    for k in range(5):  # integer bin index: 0.4+0.2 != 0.6 in floating point, so never compare against summed edges
        b = [x for x in res if min(int(x["probability"] * 5 + 1e-9), 4) == k]
        bins.append({"bin": f"{k / 5:.1f}–{(k + 1) / 5:.1f}", "n": len(b), "predicted": round(sum(x["probability"] for x in b) / len(b), 3) if b else None,
                     "observed": round(sum(x["outcome"] == "correct" for x in b) / len(b), 3) if b else None})
    return {"items": items, "accuracy_by_method": forecast.accuracy(conn), "calibration": bins,
            "open": sum(1 for x in items if not x["resolved_at"]), "resolved": len(res),
            "methods": forecast.__doc__}


@router.post("/api/forecasts/run")
def forecasts_run(actor=Depends(_w), conn=Depends(_db)):
    r = {"resolved": forecast.resolve_due(conn), "generated": forecast.generate(conn), "at": now_iso()}
    audit(conn, actor, "forecast.run", None, r)
    return r



# --------------------------------------------------------------------------- founder questions
@router.get("/api/founder")
def founder_questions(conn=Depends(_db)):
    return {"questions": founder.answers(conn), "generated_at": now_iso(),
            "note": "Computed from stored data on request; every item links to its source or to the workspace holding the evidence."}


# --------------------------------------------------------------------------- comparison landscapes
def _landscape(name: str) -> str:
    from .intel import landscape
    if name not in landscape.SEEDS:
        raise HTTPException(404, "unknown landscape")
    return name


@router.get("/api/landscapes/{name}")
def landscape_matrix(name: str, conn=Depends(_db)):
    from .intel import landscape
    return landscape.matrix(conn, _landscape(name))


@router.get("/api/landscapes/{name}/changes")
def landscape_changes(name: str, limit: int = Query(100, ge=1, le=500), kinds: str = "vendor_change", conn=Depends(_db)):
    from .intel import landscape
    ks = tuple(k for k in kinds.split(",") if k in landscape.CHANGE_KINDS)
    if not ks:
        raise HTTPException(400, f"kinds must be some of {', '.join(landscape.CHANGE_KINDS)}")
    return {"items": landscape.changes(conn, _landscape(name), limit, ks), "kinds": ks}


@router.post("/api/landscapes/{name}/refresh")
def landscape_refresh(name: str, request: Request, conn=Depends(_db)):
    """Queues a re-read of every company's listed pages (robots.txt honoured)."""
    actor = _w(request)
    r = jobs.enqueue(conn, "landscape_refresh", {"landscape": _landscape(name)}, requested_by=actor, priority=70,
                     dedupe_key=f"landscape:{name}")
    audit(conn, actor, "landscape.refresh", name, r)
    return r


# --------------------------------------------------------------------------- claim precision review
class ReviewSample(BaseModel):
    n: int = Field(30, ge=1, le=200)
    extractor: str | None = Field(None, max_length=60)


class ReviewVerdict(BaseModel):
    verdict: str = Field(..., max_length=40)
    note: str | None = Field(None, max_length=500)


@router.get("/api/research/claim-reviews")
def claim_reviews(state: str = Query("pending", pattern="^(pending|reviewed|all)$"), extractor: str | None = None,
                  limit: int = Query(100, ge=1, le=500), conn=Depends(_db)):
    from .research import review
    return {"items": review.items(conn, state, extractor, limit)}


@router.get("/api/research/claim-reviews/stats")
def claim_review_stats(conn=Depends(_db)):
    from .research import review
    return review.stats(conn)


@router.post("/api/research/claim-reviews/sample")
def claim_review_sample(body: ReviewSample, request: Request, conn=Depends(_db)):
    from .research import review
    actor = _w(request)
    r = review.sample(conn, body.n, body.extractor)
    audit(conn, actor, "claim_review.sample", r["batch"], r)
    return r


@router.post("/api/research/claim-reviews/{rid}")
def claim_review_verdict(rid: int, body: ReviewVerdict, request: Request, conn=Depends(_db)):
    from .research import review
    actor = _w(request)
    try:
        r = review.record_verdict(conn, rid, body.verdict, body.note, actor)
    except ValueError as e:
        raise HTTPException(400, str(e))
    if not r:
        raise HTTPException(404, "review not found")
    return r
