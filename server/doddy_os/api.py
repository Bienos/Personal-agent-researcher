"""FastAPI application: JSON API under /api plus the built web app.

Security:
* When DOS_API_TOKEN is set (any deployment), every /api route except
  /api/health requires `Authorization: Bearer <token>` (strategy, decisions and
  DODDY analysis are not public). DOS_PUBLIC_READ=1 opts reads back out.
* Without a token, writes (and model-spending chat) accept only loopback
  clients, and `serve` binds to 127.0.0.1.
* Tokens are compared in constant time; responses carry a strict CSP.
* Inputs are validated by Pydantic; every write is recorded in audit_log."""
from __future__ import annotations

import csv
import hmac
import io
import json
import os
import sqlite3
import threading
from datetime import datetime, timedelta, timezone
from typing import Any, Iterator

from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse, Response
from pydantic import BaseModel, Field

from . import jobs, llm, search
from .config import settings
from .connectors.providers import PROVIDERS
from .db import audit, connect, dumps, now_iso, rows
from .intel import analytics, architecture, briefing, chat, doddy, evallab, metrics, opportunities
from .intel.taxonomy import FAILURE_MODES, TAXONOMY_VERSION
from .research import director
from .research.areas import AREAS

app = FastAPI(title="DODDY Intelligence OS", version="0.1.0")
app.add_middleware(GZipMiddleware, minimum_size=2000)


def db() -> Iterator[sqlite3.Connection]:
    conn = connect()
    try:
        yield conn
    finally:
        conn.close()


def _token_ok(request: Request) -> bool:
    return bool(settings.api_token) and hmac.compare_digest(request.headers.get("authorization", "").encode(),
                                                            f"Bearer {settings.api_token}".encode())


CSP = ("default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; font-src 'self' data:; "
       "connect-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'")


@app.middleware("http")
async def _guard(request: Request, call_next):
    path = request.url.path
    if (settings.api_token and path.startswith("/api/") and path != "/api/health" and os.environ.get("DOS_PUBLIC_READ") != "1"
            and not _token_ok(request)):
        resp: Response = JSONResponse({"detail": "this deployment requires an access token"}, status_code=401)
    else:
        resp = await call_next(request)
    resp.headers.setdefault("Content-Security-Policy", CSP)
    resp.headers.setdefault("X-Content-Type-Options", "nosniff")
    resp.headers.setdefault("Referrer-Policy", "no-referrer")
    resp.headers.setdefault("X-Frame-Options", "DENY")
    return resp


def writer(request: Request) -> str:
    if settings.api_token:
        if not _token_ok(request):
            raise HTTPException(401, "write access requires a valid bearer token")
        return "token"
    host = request.client.host if request.client else ""
    if host not in ("127.0.0.1", "::1", "localhost", "testclient"):
        raise HTTPException(403, "set DOS_API_TOKEN to enable writes from non-local clients")
    return "local"


@app.on_event("startup")
def _startup() -> None:
    conn = connect()
    evallab.seed(conn)
    from .worker import ensure_schedules
    ensure_schedules(conn)
    conn.close()
    if os.environ.get("DOS_INPROCESS_WORKER") == "1":
        from .worker import main as wmain
        threading.Thread(target=wmain, daemon=True, name="worker").start()


# --------------------------------------------------------------------------- overview
@app.get("/api/health")
def health(conn=Depends(db)):
    return {"ok": True, "schema": conn.execute("SELECT value FROM meta WHERE key='schema_version'").fetchone()[0],
            "paeval_as_of": (conn.execute("SELECT value FROM meta WHERE key='paeval_as_of'").fetchone() or [None])[0],
            "llm": llm.available(), "time": now_iso(), "timezone": settings.timezone}


@app.get("/api/model/status")
def model_status(conn=Depends(db)):
    """Behind the token like every other route: it carries error text, which /api/health must not."""
    return llm.status(conn)


@app.get("/api/overview")
def overview(conn=Depends(db)):
    c = lambda q, *a: conn.execute(q, a).fetchone()[0]  # noqa: E731
    b = conn.execute("SELECT content FROM briefings ORDER BY date DESC LIMIT 1").fetchone()
    week = (datetime.now(timezone.utc) - timedelta(days=7)).date().isoformat()
    return {
        "counts": {"products": c("SELECT COUNT(*) FROM entities WHERE type='product' AND id!='product:doddy'"),
                   "profiled": c("SELECT COUNT(*) FROM entities WHERE type='product' AND json_extract(attrs,'$.profiled')=1 AND id!='product:doddy'"),
                   "companies": c("SELECT COUNT(*) FROM entities WHERE type='company'"),
                   "observations": c("SELECT COUNT(*) FROM observations WHERE valid_to IS NULL"),
                   "historical_observations": c("SELECT COUNT(*) FROM observations WHERE valid_to IS NOT NULL"),
                   "sources": c("SELECT COUNT(*) FROM sources"), "feedback": c("SELECT COUNT(*) FROM feedback"),
                   "papers": c("SELECT COUNT(*) FROM documents WHERE kind='paper'"), "studies": c("SELECT COUNT(*) FROM documents WHERE kind='study'"),
                   "scores": c("SELECT COUNT(*) FROM scores WHERE valid_to IS NULL"),
                   "events_7d": c("SELECT COUNT(*) FROM observations WHERE attribute LIKE 'event:%' AND valid_to IS NULL AND as_of>=?", week),
                   "findings": c("SELECT COUNT(*) FROM findings"), "open_questions": c("SELECT COUNT(*) FROM research_questions WHERE status='open'"),
                   "jobs_running": c("SELECT COUNT(*) FROM jobs WHERE status='running'"), "jobs_queued": c("SELECT COUNT(*) FROM jobs WHERE status='queued'")},
        "briefing": json.loads(b[0]) if b else None,
        "events": analytics.timeline(conn, since=(datetime.now(timezone.utc) - timedelta(days=14)).date().isoformat())[:20],
        "opportunities": [{k: o[k] for k in ("id", "title", "score", "kind")} for o in opportunities.list_scored(conn)[:5]],
        "recommendations": [{k: r[k] for k in ("id", "title", "domain", "priority", "score")} for r in doddy.recommendations(conn)[:5]],
        "jobs": rows(conn.execute("SELECT id, kind, status, requested_by, created_at, finished_at FROM jobs ORDER BY id DESC LIMIT 8")),
        "velocity": analytics.velocity(conn)[:8],
        "paeval_as_of": (conn.execute("SELECT value FROM meta WHERE key='paeval_as_of'").fetchone() or [None])[0],
        "llm_available": llm.available(),
    }


@app.get("/api/briefing")
def get_briefing(date: str | None = None, version: int | None = Query(None, ge=1), conn=Depends(db)):
    r = conn.execute("SELECT * FROM briefings WHERE date=?" if date else "SELECT * FROM briefings ORDER BY date DESC LIMIT 1",
                     (date,) if date else ()).fetchone()
    if not r:
        return {"briefing": None, "dates": [], "versions": []}
    versions = rows(conn.execute("""SELECT version, generated_at, generator, superseded_at FROM briefing_versions
                                    WHERE date=? ORDER BY version DESC""", (r["date"],)))
    content, generated_at = json.loads(r["content"]), r["generated_at"]
    if version is not None:
        v = conn.execute("SELECT content, generated_at FROM briefing_versions WHERE date=? AND version=?", (r["date"], version)).fetchone()
        if not v:
            raise HTTPException(404, "no such briefing version")
        content, generated_at = json.loads(v["content"]), v["generated_at"]
    return {"briefing": content, "generated_at": generated_at, "versions": versions,
            "dates": [x[0] for x in conn.execute("SELECT date FROM briefings ORDER BY date DESC LIMIT 60")]}


@app.post("/api/briefing/generate")
def gen_briefing(actor=Depends(writer), conn=Depends(db)):
    b = briefing.build(conn)
    audit(conn, actor, "briefing.generate", b["date"])
    return b


# --------------------------------------------------------------------------- products & capabilities
@app.get("/api/products")
def list_products(conn=Depends(db)):
    return analytics.products(conn)


@app.get("/api/products/{slug}")
def get_product(slug: str, conn=Depends(db)):
    d = analytics.product_detail(conn, f"product:{slug}")
    if not d:
        raise HTTPException(404, "product not found")
    return d


@app.get("/api/compare")
def compare(ids: str, conn=Depends(db)):
    slugs = [s for s in ids.split(",") if s][:6]
    out = []
    for s in slugs:
        d = analytics.product_detail(conn, f"product:{s}")
        if d:
            caps: dict[str, list] = {}
            for o in d["current"]:
                if o["attribute"].startswith("capability:"):
                    dom = o["attribute"].split(":", 1)[1].split("/")[0]
                    caps.setdefault(dom, []).append({"topic": o["attribute"].split("/", 1)[1], "status": o["status"], "tier": o["tier"],
                                                     "value": o["value"], "sources": o["source_urls"], "as_of": o["as_of"]})
            out.append({"id": s, "name": d["entity"]["name"], "attrs": d["entity"]["attrs"], "scores": [x for x in d["scores"] if x["valid_to"] is None],
                        "capabilities": caps, "feedback": len(d["feedback"]),
                        "feedback_negative": sum(1 for f in d["feedback"] if (f["polarity"] or 0) < 0),
                        "events": sum(1 for o in d["current"] if o["attribute"].startswith("event:"))})
    return out


@app.get("/api/capabilities")
def capabilities(conn=Depends(db)):
    return analytics.capability_matrix(conn)


@app.get("/api/capabilities/{slug}/{domain}")
def capability_evidence(slug: str, domain: str, conn=Depends(db)):
    pid = f"product:{slug}"
    cur = rows(conn.execute("""SELECT * FROM observations WHERE entity_id=? AND (attribute LIKE ? OR attribute=?) ORDER BY valid_from DESC""",
                            (pid, f"capability:{domain}/%", f"domain:{domain}")), ("source_urls", "extra"))
    for o in cur:
        o["sources"] = [dict(s) for u in o["source_urls"] for s in conn.execute(
            "SELECT url, title, kind, domain, published_at, quality, quality_reason FROM sources WHERE url=?", (u,))]
    return {"product": slug, "domain": domain, "observations": cur}


@app.get("/api/trends")
def trends(conn=Depends(db)):
    return analytics.trends(conn)


@app.get("/api/pulse")
def pulse(conn=Depends(db)):
    return analytics.pulse(conn)


@app.get("/api/market")
def market(conn=Depends(db)):
    return analytics.market(conn)


@app.get("/api/evolution")
def evolution(products: str | None = None, since: str | None = None, conn=Depends(db)):
    pids = [f"product:{p}" for p in products.split(",")] if products else None
    return {"timeline": analytics.timeline(conn, pids, since), "velocity": analytics.velocity(conn),
            "heatmap": analytics.event_heatmap(conn), "convergence": analytics.convergence(conn),
            "predictions": rows(conn.execute("SELECT * FROM predictions ORDER BY made_at DESC"), ("evidence",))}


@app.get("/api/changes")
def changes(since: str | None = None, entity: str | None = None, include_baseline: bool = False, limit: int = Query(200, ge=1, le=2000), conn=Depends(db)):
    from .intel.landscape import NOT_A_MARKET_CHANGE_SQL
    q = f"SELECT c.*, e.name FROM changes c LEFT JOIN entities e ON e.id=c.entity_id WHERE {NOT_A_MARKET_CHANGE_SQL}"
    a: list[Any] = []
    if not include_baseline:
        q += " AND (c.run_id IS NULL OR c.run_id NOT IN (SELECT id FROM ingest_runs WHERE json_extract(stats,'$.baseline')=1))"
    if since:
        q += " AND c.detected_at >= ?"
        a.append(since)
    if entity:
        q += " AND c.entity_id=?"
        a.append(entity)
    return rows(conn.execute(q + " ORDER BY c.detected_at DESC LIMIT ?", (*a, min(limit, 2000))), ("source_urls",))


# --------------------------------------------------------------------------- consumer & failures
@app.get("/api/consumer")
def consumer(conn=Depends(db)):
    return analytics.consumer(conn)


@app.get("/api/feedback")
def feedback(product: str | None = None, theme: str | None = None, polarity: int | None = None, failure: str | None = None,
             q: str | None = None, conn=Depends(db)):
    sql = "SELECT * FROM feedback WHERE 1=1"
    a: list[Any] = []
    if product:
        sql += " AND product_id=?"
        a.append(product)
    if polarity is not None:
        sql += " AND polarity=?"
        a.append(polarity)
    if theme:
        sql += " AND EXISTS (SELECT 1 FROM json_each(themes) WHERE value=?)"
        a.append(theme)
    if failure:
        sql += " AND EXISTS (SELECT 1 FROM json_each(failure_modes) WHERE value=?)"
        a.append(failure)
    if q:
        sql += " AND (topic LIKE ? OR summary LIKE ?)"
        a += [f"%{q}%", f"%{q}%"]
    return rows(conn.execute(sql + " ORDER BY COALESCE(date, checked_at) DESC LIMIT 500", a), ("themes", "failure_modes"))


@app.get("/api/failures")
def failures(conn=Depends(db)):
    return {"taxonomy_version": TAXONOMY_VERSION, "modes": analytics.failure_atlas(conn)}


# --------------------------------------------------------------------------- library, OSS, benchmarks, lab
@app.get("/api/library")
def library(kind: str | None = None, q: str | None = None, topic: str | None = None, track: str | None = None,
            page: int = Query(1, ge=1), size: int = Query(50, ge=1, le=200), conn=Depends(db)):
    if q:
        hits = search.hybrid(conn, q, limit=200, doc_types=["document"])
        ids = [h["doc_id"] for h in hits]
        if not ids:
            return {"total": 0, "items": [], "facets": {}}
        docs = {d["id"]: d for d in rows(conn.execute(f"SELECT id,kind,title,url,authors,published,venue,track,topic,summary FROM documents WHERE id IN ({','.join('?' * len(ids))})", ids))}
        items = [docs[i] for i in ids if i in docs and (not kind or docs[i]["kind"] == kind) and (not topic or topic in (docs[i]["topic"] or ""))
                 and (not track or docs[i]["track"] == track)]
        return {"total": len(items), "items": items[(page - 1) * size: page * size], "facets": _facets(conn)}
    sql = "FROM documents WHERE 1=1"
    a: list[Any] = []
    if kind:
        sql += " AND kind=?"
        a.append(kind)
    if topic:
        sql += " AND topic LIKE ?"
        a.append(f"%{topic}%")
    if track:
        sql += " AND track=?"
        a.append(track)
    total = conn.execute("SELECT COUNT(*) " + sql, a).fetchone()[0]
    items = rows(conn.execute("SELECT id,kind,title,url,authors,published,venue,track,topic,summary " + sql +
                              " ORDER BY published DESC LIMIT ? OFFSET ?", (*a, size, (page - 1) * size)))
    return {"total": total, "items": items, "facets": _facets(conn)}


def _facets(conn):
    return {"kind": dict(conn.execute("SELECT kind, COUNT(*) FROM documents GROUP BY 1").fetchall()),
            "track": dict(conn.execute("SELECT COALESCE(track,'(none)'), COUNT(*) FROM documents WHERE kind='paper' GROUP BY 1").fetchall()),
            "topic": dict(conn.execute("SELECT COALESCE(topic,'(none)'), COUNT(*) FROM documents GROUP BY 1 ORDER BY 2 DESC LIMIT 30").fetchall())}


@app.get("/api/documents/{doc_id:path}")
def document(doc_id: str, conn=Depends(db)):
    r = rows(conn.execute("SELECT * FROM documents WHERE id=?", (doc_id,)), ("attrs",))
    if not r:
        raise HTTPException(404, "not found")
    return r[0]


@app.get("/api/opensource")
def opensource(conn=Depends(db)):
    repos = rows(conn.execute("SELECT id,title,url,published,summary,attrs,topic FROM documents WHERE kind='repo' OR url LIKE 'https://github.com/%' ORDER BY last_seen DESC LIMIT 500"), ("attrs",))
    src = rows(conn.execute("SELECT url,title,kind,first_seen FROM sources WHERE domain='github.com' ORDER BY first_seen DESC LIMIT 300"))
    return {"repos": repos, "github_sources": src,
            "note": "Repos discovered by research jobs (GitHub provider) plus GitHub URLs cited in PAEval evidence. Licence/maintenance fields come from the GitHub API when available."}


@app.get("/api/benchmarks")
def benchmarks(conn=Depends(db)):
    sc = rows(conn.execute("""SELECT s.*, e.name AS product FROM scores s LEFT JOIN entities e ON e.id='product:'||s.product_id
                              WHERE s.valid_to IS NULL ORDER BY s.benchmark_id, s.rank"""))
    by: dict[str, list] = {}
    for s in sc:
        by.setdefault(s["benchmark_id"], []).append(s)
    bents = {r["id"].split(":", 1)[1]: {**dict(r), "attrs": json.loads(r["attrs"])} for r in conn.execute("SELECT id,name,attrs FROM entities WHERE type='benchmark'")}
    docs = rows(conn.execute("SELECT id,kind,title,url,published,summary,attrs FROM documents WHERE kind IN ('benchmark','methodology','study') ORDER BY kind, published DESC"), ("attrs",))
    for d in docs:
        if d["kind"] in ("benchmark", "methodology"):
            d["attrs"] = {k: d["attrs"].get(k) for k in ("caveats", "metrics", "sample", "scale", "method", "components", "normalization",
                                                          "requirements", "current_scope", "overlap", "interval_method") if isinstance(d["attrs"], dict) and k in d["attrs"]}
    return {"leaderboards": [{"id": k, "name": bents.get(k, {}).get("name", k), "meta": bents.get(k, {}).get("attrs", {}), "rows": v} for k, v in by.items()],
            "documents": docs, "lab": evallab.summary(conn),
            "policy": "Each evaluator's score stays on its own scale. Scores are never averaged or converted across evaluators."}


class EvalRunIn(BaseModel):
    task_id: str
    product_id: str
    product_version: str | None = None
    conditions: str | None = None
    operator: str | None = None
    outcome: str = Field(pattern="^(success|trusted_success|partial|failure|false_completion|blocked)$")
    interventions: int = 0
    latency_s: float | None = None
    cost_usd: float | None = None
    failure_modes: list[str] = []
    notes: str | None = None
    evidence_url: str | None = None
    run_at: str | None = None


@app.get("/api/evallab")
def evallab_get(conn=Depends(db)):
    return {"tasks": rows(conn.execute("SELECT * FROM eval_tasks ORDER BY category, id"), ("failure_modes",)),
            "runs": rows(conn.execute("SELECT * FROM eval_runs ORDER BY run_at DESC LIMIT 500"), ("failure_modes",)),
            "summary": evallab.summary(conn)}


@app.post("/api/evallab/runs")
def evallab_run(r: EvalRunIn, actor=Depends(writer), conn=Depends(db)):
    if not conn.execute("SELECT 1 FROM eval_tasks WHERE id=?", (r.task_id,)).fetchone():
        raise HTTPException(400, "unknown task")
    fms = [f for f in r.failure_modes if f in {m["id"] for m in FAILURE_MODES}]
    rid = conn.execute("""INSERT INTO eval_runs(task_id,product_id,product_version,conditions,operator,outcome,interventions,latency_s,cost_usd,
                          failure_modes,notes,evidence_url,run_at,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                       (r.task_id, r.product_id, r.product_version, r.conditions, r.operator, r.outcome, r.interventions, r.latency_s,
                        r.cost_usd, dumps(fms), r.notes, r.evidence_url, r.run_at or now_iso(), now_iso())).lastrowid
    audit(conn, actor, "evallab.run", str(rid), r.model_dump())
    return {"id": rid}


# --------------------------------------------------------------------------- opportunities, DODDY, strategy
@app.get("/api/opportunities")
def opps(weights: str | None = Query(None, max_length=2000), conn=Depends(db)):
    w = None
    if weights:
        try:
            w = json.loads(weights)
        except json.JSONDecodeError:
            raise HTTPException(422, "weights must be a JSON object") from None
        if not isinstance(w, dict) or not all(isinstance(k, str) and isinstance(v, (int, float)) and 0 <= v <= 10 for k, v in w.items()):
            raise HTTPException(422, "weights must map factor names to numbers in [0, 10]")
    return {"weights": w or opportunities.DEFAULT_WEIGHTS, "default_weights": opportunities.DEFAULT_WEIGHTS,
            "inverted": sorted(opportunities.INVERTED), "items": opportunities.list_scored(conn, w)}


@app.post("/api/opportunities/regenerate")
def opps_regen(actor=Depends(writer), conn=Depends(db)):
    r = opportunities.generate(conn)
    audit(conn, actor, "opportunities.regenerate")
    return r


class StatusIn(BaseModel):
    status: str


@app.patch("/api/opportunities/{oid:path}")
def opp_status(oid: str, body: StatusIn, actor=Depends(writer), conn=Depends(db)):
    if body.status not in ("hypothesis", "validating", "validated", "rejected"):
        raise HTTPException(400, "bad status")
    conn.execute("UPDATE opportunities SET status=?, updated_at=? WHERE id=?", (body.status, now_iso(), oid))
    audit(conn, actor, "opportunity.status", oid, body.status)
    return {"ok": True}


@app.get("/api/doddy")
def doddy_get(conn=Depends(db)):
    s = doddy.latest(conn)
    if not s:
        return {"available": False}
    return {"available": True, **s, "coverage": doddy.competitor_coverage(conn)}


@app.get("/api/doddy/recommendations")
def doddy_recs(conn=Depends(db)):
    return doddy.recommendations(conn)


@app.get("/api/doddy/recommendations/{rid}/issue", response_class=PlainTextResponse)
def doddy_issue(rid: str, conn=Depends(db)):
    s = doddy.latest(conn)
    for r in doddy.recommendations(conn):
        if r["id"] == rid:
            return doddy.draft_issue(r, s["commit"])
    raise HTTPException(404, "recommendation not found")


class DecisionIn(BaseModel):
    title: str = Field(min_length=3, max_length=300)
    context: str | None = None
    decision: str | None = None
    alternatives: list[str] = []
    evidence: list[str] = []
    counter_evidence: list[str] = []
    risks: str | None = None
    expected_value: str | None = None
    confidence: float | None = Field(None, ge=0, le=1)
    success_criteria: str | None = None
    status: str = "proposed"
    review_at: str | None = None
    outcome: str | None = None


@app.get("/api/decisions")
def decisions(conn=Depends(db)):
    return rows(conn.execute("SELECT * FROM decisions ORDER BY updated_at DESC"), ("alternatives", "evidence", "counter_evidence"))


DECISION_STATUSES = ("proposed", "accepted", "rejected", "superseded", "reviewed")


@app.post("/api/decisions")
def decision_create(d: DecisionIn, actor=Depends(writer), conn=Depends(db)):
    if d.status not in DECISION_STATUSES:
        raise HTTPException(400, "bad status")
    i = conn.execute("""INSERT INTO decisions(title,context,decision,alternatives,evidence,counter_evidence,risks,expected_value,confidence,
                        success_criteria,status,review_at,outcome,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                     (d.title, d.context, d.decision, dumps(d.alternatives), dumps(d.evidence), dumps(d.counter_evidence), d.risks,
                      d.expected_value, d.confidence, d.success_criteria, d.status, d.review_at, d.outcome, now_iso(), now_iso())).lastrowid
    audit(conn, actor, "decision.create", str(i))
    return {"id": i}


@app.put("/api/decisions/{did}")
def decision_update(did: int, d: DecisionIn, actor=Depends(writer), conn=Depends(db)):
    if d.status not in DECISION_STATUSES:
        raise HTTPException(400, "bad status")
    if not conn.execute("SELECT 1 FROM decisions WHERE id=?", (did,)).fetchone():
        raise HTTPException(404, "no such decision")
    conn.execute("""UPDATE decisions SET title=?,context=?,decision=?,alternatives=?,evidence=?,counter_evidence=?,risks=?,expected_value=?,
                    confidence=?,success_criteria=?,status=?,review_at=?,outcome=?,updated_at=? WHERE id=?""",
                 (d.title, d.context, d.decision, dumps(d.alternatives), dumps(d.evidence), dumps(d.counter_evidence), d.risks,
                  d.expected_value, d.confidence, d.success_criteria, d.status, d.review_at, d.outcome, now_iso(), did))
    audit(conn, actor, "decision.update", str(did))
    return {"ok": True}


class PredictionIn(BaseModel):
    entity_id: str | None = None
    statement: str = Field(min_length=5)
    basis: str | None = None
    probability: float = Field(ge=0, le=1)
    resolve_by: str | None = None
    evidence: list[str] = []


class ResolveIn(BaseModel):
    outcome: str = Field(pattern="^(correct|incorrect|partial|void)$")


@app.get("/api/predictions")
def predictions(conn=Depends(db)):
    p = rows(conn.execute("SELECT * FROM predictions ORDER BY made_at DESC"), ("evidence",))
    res = [x for x in p if x["outcome"] in ("correct", "incorrect")]
    brier = sum((x["probability"] - (1 if x["outcome"] == "correct" else 0)) ** 2 for x in res) / len(res) if res else None
    return {"items": p, "resolved": len(res), "accuracy": (sum(x["outcome"] == "correct" for x in res) / len(res)) if res else None,
            "brier": round(brier, 4) if brier is not None else None}


@app.post("/api/predictions")
def prediction_create(p: PredictionIn, actor=Depends(writer), conn=Depends(db)):
    i = conn.execute("INSERT INTO predictions(entity_id,statement,basis,probability,made_at,resolve_by,evidence,origin) VALUES(?,?,?,?,?,?,?,?)",
                     (p.entity_id, p.statement, p.basis, p.probability, now_iso(), p.resolve_by, dumps(p.evidence), actor)).lastrowid
    audit(conn, actor, "prediction.create", str(i))
    return {"id": i}


@app.post("/api/predictions/{pid}/resolve")
def prediction_resolve(pid: int, r: ResolveIn, actor=Depends(writer), conn=Depends(db)):
    conn.execute("UPDATE predictions SET outcome=?, resolved_at=? WHERE id=?", (r.outcome, now_iso(), pid))
    audit(conn, actor, "prediction.resolve", str(pid), r.outcome)
    return {"ok": True}


# --------------------------------------------------------------------------- research operations
class ResearchIn(BaseModel):
    question: str = Field(min_length=8, max_length=500)
    area: str = "market_gaps"
    priority: float = Field(0.8, ge=0, le=1)


@app.get("/api/research/areas")
def areas():
    return [{"id": k, **{x: v[x] for x in ("label", "importance", "providers", "question")}} for k, v in AREAS.items()]


@app.get("/api/research/questions")
def questions(status: str | None = None, conn=Depends(db)):
    q = "SELECT * FROM research_questions" + (" WHERE status=?" if status else "") + " ORDER BY CASE status WHEN 'investigating' THEN 0 WHEN 'open' THEN 1 ELSE 2 END, priority DESC, id DESC LIMIT 500"
    return rows(conn.execute(q, (status,) if status else ()), ("subject",))


@app.post("/api/research/requests")
def research_request(r: ResearchIn, actor=Depends(writer), conn=Depends(db)):
    out = director.submit(conn, r.question, r.area, r.priority)
    audit(conn, actor, "research.request", str(out["question_id"]), r.model_dump())
    return out


@app.post("/api/director/plan")
def director_plan(actor=Depends(writer), conn=Depends(db)):
    r = director.plan(conn, requested_by=f"user:{actor}")
    audit(conn, actor, "director.plan", None, {"enqueued": len(r["enqueued"])})
    return r


@app.get("/api/jobs")
def list_jobs(status: str | None = None, kind: str | None = None, limit: int = Query(100, ge=1, le=500), conn=Depends(db)):
    q = "SELECT id,kind,status,priority,attempts,max_attempts,requested_by,created_at,started_at,finished_at,error,cost_usd,dedupe_key FROM jobs WHERE 1=1"
    a: list[Any] = []
    if status:
        q += " AND status=?"
        a.append(status)
    if kind:
        q += " AND kind=?"
        a.append(kind)
    stats = dict(conn.execute("SELECT status, COUNT(*) FROM jobs GROUP BY 1").fetchall())
    return {"items": rows(conn.execute(q + " ORDER BY id DESC LIMIT ?", (*a, min(limit, 500)))), "stats": stats}


@app.get("/api/jobs/{jid}")
def get_job(jid: int, conn=Depends(db)):
    j = jobs.get(conn, jid)
    if not j:
        raise HTTPException(404, "job not found")
    return j


@app.post("/api/jobs/{jid}/cancel")
def cancel_job(jid: int, actor=Depends(writer), conn=Depends(db)):
    r = jobs.cancel(conn, jid)
    audit(conn, actor, "job.cancel", str(jid), r)
    return {"result": r}


@app.post("/api/jobs/{jid}/retry")
def retry_job(jid: int, actor=Depends(writer), conn=Depends(db)):
    r = jobs.retry(conn, jid)
    audit(conn, actor, "job.retry", str(jid), r)
    return {"result": r}


class JobIn(BaseModel):
    kind: str
    payload: dict = {}


@app.post("/api/jobs")
def create_job(j: JobIn, actor=Depends(writer), conn=Depends(db)):
    from .worker import HANDLERS
    if j.kind not in HANDLERS or j.kind == "research":
        raise HTTPException(400, f"kind must be one of {sorted(set(HANDLERS) - {'research'})} (use /api/research/requests for research)")
    r = jobs.enqueue(conn, j.kind, j.payload, priority=80, dedupe_key=f"manual:{j.kind}", requested_by=f"user:{actor}")
    audit(conn, actor, "job.create", str(r["id"]), j.model_dump())
    return r


@app.get("/api/schedules")
def schedules(conn=Depends(db)):
    return rows(conn.execute("SELECT * FROM schedules ORDER BY importance DESC"), ("payload",))


class ScheduleIn(BaseModel):
    enabled: bool | None = None
    importance: float | None = Field(None, ge=0, le=1)


@app.patch("/api/schedules/{sid}")
def schedule_update(sid: str, s: ScheduleIn, actor=Depends(writer), conn=Depends(db)):
    if s.enabled is not None:
        conn.execute("UPDATE schedules SET enabled=? WHERE id=?", (int(s.enabled), sid))
    if s.importance is not None:
        conn.execute("UPDATE schedules SET importance=? WHERE id=?", (s.importance, sid))
    audit(conn, actor, "schedule.update", sid, s.model_dump())
    return {"ok": True}


@app.get("/api/research/metrics")
def research_metrics(conn=Depends(db)):
    hist = rows(conn.execute("SELECT at, metrics FROM research_metrics ORDER BY id DESC LIMIT 60"), ("metrics",))
    return {"current": metrics.compute(conn, persist=False), "history": hist, "llm": llm.usage_summary(conn),
            "providers": [p.describe() for p in PROVIDERS.values()],
            "ingest_runs": rows(conn.execute("SELECT * FROM ingest_runs ORDER BY id DESC LIMIT 30"), ("stats",)),
            "evidence_quality": rows(conn.execute("""SELECT quality_reason AS kind, COUNT(*) n, ROUND(AVG(quality),2) q FROM sources GROUP BY 1 ORDER BY n DESC""")),
            "categories": dict(conn.execute("SELECT category, COUNT(*) FROM observations WHERE valid_to IS NULL GROUP BY 1").fetchall())}


@app.get("/api/research/proposals")
def proposals(conn=Depends(db)):
    return rows(conn.execute("SELECT * FROM improvement_proposals ORDER BY id DESC"))


class ProposalIn(BaseModel):
    status: str
    human_confirmed: bool = False


@app.patch("/api/research/proposals/{pid}")
def proposal_update(pid: int, p: ProposalIn, actor=Depends(writer), conn=Depends(db)):
    r = conn.execute("SELECT guarded FROM improvement_proposals WHERE id=?", (pid,)).fetchone()
    if not r:
        raise HTTPException(404, "not found")
    if p.status not in ("proposed", "evaluating", "promoted", "rejected"):
        raise HTTPException(400, "bad status")
    if r["guarded"] and p.status == "promoted" and not p.human_confirmed:
        raise HTTPException(409, "guarded proposal (permissions/security/evaluation criteria) requires explicit human confirmation")
    conn.execute("UPDATE improvement_proposals SET status=?, updated_at=? WHERE id=?", (p.status, now_iso(), pid))
    audit(conn, actor, "proposal.update", str(pid), p.model_dump())
    return {"ok": True}


@app.get("/api/findings")
def findings(conn=Depends(db)):
    return rows(conn.execute("SELECT * FROM findings ORDER BY id DESC LIMIT 500"), ("source_urls", "contradicts", "entity_ids"))


@app.get("/api/sources")
def sources(q: str | None = None, domain: str | None = None, limit: int = Query(200, ge=1, le=1000), conn=Depends(db)):
    sql = "SELECT * FROM sources WHERE 1=1"
    a: list[Any] = []
    if q:
        sql += " AND (url LIKE ? OR title LIKE ?)"
        a += [f"%{q}%", f"%{q}%"]
    if domain:
        sql += " AND domain=?"
        a.append(domain)
    return rows(conn.execute(sql + " ORDER BY COALESCE(published_at, first_seen) DESC LIMIT ?", (*a, min(limit, 1000))))


# --------------------------------------------------------------------------- search, graph, chat
@app.get("/api/search")
def do_search(q: str = Query(..., min_length=1, max_length=300), mode: str = "hybrid", types: str | None = None,
              limit: int = Query(25, ge=1, le=100), conn=Depends(db)):
    if mode not in ("hybrid", "lexical", "semantic"):
        raise HTTPException(400, "mode must be hybrid|lexical|semantic")
    res = search.hybrid(conn, q, limit=min(limit, 100), doc_types=types.split(",") if types else None, mode=mode)
    return {"query": q, "mode": mode, "results": res}


@app.get("/api/graph")
def graph(center: str | None = None, depth: int = Query(1, ge=1, le=2), rels: str | None = None, limit: int = Query(400, ge=1, le=2000), conn=Depends(db)):
    rel_list = rels.split(",") if rels else None
    nodes: dict[str, dict] = {}
    edges: list[dict] = []

    def add_node(i):
        if i not in nodes:
            e = conn.execute("SELECT id, type, name FROM entities WHERE id=?", (i,)).fetchone()
            if e:
                nodes[i] = dict(e)
            else:
                d = conn.execute("SELECT id, kind, title FROM documents WHERE id=?", (i,)).fetchone()
                nodes[i] = {"id": i, "type": d["kind"] if d else i.split(":")[0], "name": d["title"] if d else i}

    if center:
        frontier = {center}
        add_node(center)
        for _ in range(depth):
            nxt = set()
            for n in frontier:
                for e in conn.execute("SELECT * FROM edges WHERE src=? OR dst=? LIMIT 200", (n, n)):
                    if rel_list and e["rel"] not in rel_list:
                        continue
                    edges.append({"src": e["src"], "dst": e["dst"], "rel": e["rel"], "weight": e["weight"]})
                    for x in (e["src"], e["dst"]):
                        if x not in nodes:
                            add_node(x)
                            nxt.add(x)
            frontier = nxt
            if len(nodes) > limit:
                break
    else:
        q = "SELECT * FROM edges WHERE rel IN ('made_by','exhibits_failure','missing','in_domain','has_capability')"
        for e in conn.execute(q + " LIMIT ?", (limit * 3,)):
            if e["rel"] == "has_capability" and e["weight"] < 1:
                continue
            edges.append({"src": e["src"], "dst": e["dst"], "rel": e["rel"], "weight": e["weight"]})
            add_node(e["src"])
            add_node(e["dst"])
    seen = set()
    uniq = []
    for e in edges:
        k = (e["src"], e["dst"], e["rel"])
        if k not in seen:
            seen.add(k)
            uniq.append(e)
    return {"nodes": list(nodes.values())[:limit], "edges": [e for e in uniq if e["src"] in nodes and e["dst"] in nodes]}


class ChatIn(BaseModel):
    question: str = Field(min_length=2, max_length=1000)


@app.post("/api/chat")
def ask(c: ChatIn, actor=Depends(writer), conn=Depends(db)):  # may spend model budget: same guard as writes
    return chat.answer(conn, c.question)


# --------------------------------------------------------------------------- bookmarks, saved views, exports
class BookmarkIn(BaseModel):
    target_type: str
    target_id: str
    label: str | None = None
    note: str | None = None


@app.get("/api/bookmarks")
def bookmarks(conn=Depends(db)):
    return rows(conn.execute("SELECT * FROM bookmarks ORDER BY id DESC"))


@app.post("/api/bookmarks")
def bookmark_add(b: BookmarkIn, actor=Depends(writer), conn=Depends(db)):
    conn.execute("""INSERT INTO bookmarks(target_type,target_id,label,note,created_at) VALUES(?,?,?,?,?)
                    ON CONFLICT(target_type,target_id) DO UPDATE SET label=excluded.label, note=excluded.note""",
                 (b.target_type, b.target_id, b.label, b.note, now_iso()))
    audit(conn, actor, "bookmark.add", f"{b.target_type}:{b.target_id}")
    return {"ok": True}


@app.delete("/api/bookmarks/{bid}")
def bookmark_del(bid: int, actor=Depends(writer), conn=Depends(db)):
    conn.execute("DELETE FROM bookmarks WHERE id=?", (bid,))
    audit(conn, actor, "bookmark.delete", str(bid))
    return {"ok": True}


class ViewIn(BaseModel):
    workspace: str
    name: str = Field(min_length=1, max_length=120)
    state: dict


@app.get("/api/views")
def views(workspace: str | None = None, conn=Depends(db)):
    q = "SELECT * FROM saved_views" + (" WHERE workspace=?" if workspace else "") + " ORDER BY id DESC"
    return rows(conn.execute(q, (workspace,) if workspace else ()), ("state",))


@app.post("/api/views")
def view_add(v: ViewIn, actor=Depends(writer), conn=Depends(db)):
    i = conn.execute("INSERT INTO saved_views(workspace,name,state,created_at) VALUES(?,?,?,?)", (v.workspace, v.name, dumps(v.state), now_iso())).lastrowid
    audit(conn, actor, "view.add", str(i), {"workspace": v.workspace, "name": v.name})
    return {"id": i}


@app.delete("/api/views/{vid}")
def view_del(vid: int, actor=Depends(writer), conn=Depends(db)):
    conn.execute("DELETE FROM saved_views WHERE id=?", (vid,))
    audit(conn, actor, "view.delete", str(vid))
    return {"ok": True}


EXPORTS = {
    "products": ("SELECT id, name, attrs FROM entities WHERE type='product'", ()),
    "observations": ("SELECT entity_id, attribute, key, value, category, status, tier, confidence, source_urls, as_of, valid_from, valid_to FROM observations", ()),
    "changes": ("SELECT * FROM changes", ()),
    "scores": ("SELECT * FROM scores", ()),
    "feedback": ("SELECT * FROM feedback", ()),
    "sources": ("SELECT * FROM sources", ()),
    "findings": ("SELECT * FROM findings", ()),
    "opportunities": ("SELECT * FROM opportunities", ()),
    "decisions": ("SELECT * FROM decisions", ()),
    "eval_runs": ("SELECT * FROM eval_runs", ()),
}


@app.get("/api/export/{dataset}")
def export(dataset: str, format: str = "csv", conn=Depends(db)):
    if dataset not in EXPORTS:
        raise HTTPException(404, f"datasets: {sorted(EXPORTS)}")
    q, a = EXPORTS[dataset]
    data = rows(conn.execute(q, a))
    if format == "json":
        return JSONResponse(data, headers={"Content-Disposition": f'attachment; filename="{dataset}.json"'})
    buf = io.StringIO()
    if data:
        w = csv.DictWriter(buf, fieldnames=list(data[0].keys()))
        w.writeheader()
        w.writerows(data)
    return Response(buf.getvalue(), media_type="text/csv", headers={"Content-Disposition": f'attachment; filename="{dataset}.csv"'})


@app.get("/api/taxonomy")
def taxonomy(conn=Depends(db)):
    t = conn.execute("SELECT value FROM meta WHERE key='paeval_taxonomy'").fetchone()
    return {"paeval": json.loads(t[0]) if t else None, "failure_modes": FAILURE_MODES, "version": TAXONOMY_VERSION,
            "categories": ["confirmed_fact", "independent_observation", "vendor_claim", "third_party_report", "user_experience",
                           "scientific_finding", "inference", "prediction", "hypothesis", "unknown"]}


@app.get("/api/architecture")
def arch(conn=Depends(db)):
    return {"patterns": architecture.patterns(conn), "note": "Pattern descriptions are an analyst catalogue of general engineering "
            "approaches; evidence links are retrieved from the knowledge base. No private competitor architecture is asserted."}


@app.get("/api/topics/{name}")
def topic(name: str, conn=Depends(db)):
    if name not in ("memory", "proactive"):
        raise HTTPException(404, "topics: memory, proactive")
    return architecture.topic(conn, name)


# --------------------------------------------------------------------------- research engine v2 (must precede the SPA catch-all)
from .api_research import router as _research_router  # noqa: E402

app.include_router(_research_router)
app.include_router(__import__("doddy_os.api_engineering", fromlist=["router"]).router)  # DODDY engineering + eval lab v2


# --------------------------------------------------------------------------- web app (SPA)
@app.api_route("/{path:path}", methods=["GET", "HEAD"], include_in_schema=False)  # HEAD: uptime checks
def spa(path: str):
    if path.startswith("api/"):
        raise HTTPException(404)
    dist = settings.web_dist
    f = (dist / path).resolve()
    if path and f.is_file() and f.is_relative_to(dist.resolve()):
        return FileResponse(f)
    idx = dist / "index.html"
    if idx.exists():
        return FileResponse(idx)
    return PlainTextResponse("Web app not built. Run: cd web && npm install && npm run build", status_code=503)
