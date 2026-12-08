"""DODDY engineering intelligence + Evaluation Laboratory v2 API (/api/engineering/*).

Read endpoints are open; writes use the `writer` guard from api.py and are
recorded in audit_log. The DODDY repository is only ever read. Draft issues
are returned as text and never posted.

`db` and `writer` come from doddy_os.api, which includes this router after
defining them (import doddy_os.api, not this module, as the entry point)."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, Field

from . import jobs
from .api import db, writer
from .db import audit
from .intel import arch_compare, doddy, engineering, evallab, proposals

router = APIRouter(prefix="/api/engineering")


# --------------------------------------------------------------------------- repository scan & snapshots
class ScanIn(BaseModel):
    force: bool = False              # store a new snapshot even when nothing changed
    generate_proposals: bool = True
    background: bool = False         # enqueue a doddy_scan job instead of scanning in the request


@router.post("/scan")
def scan(body: ScanIn, actor=Depends(writer), conn=Depends(db)):
    if body.background:
        r = jobs.enqueue(conn, "doddy_scan", {"force": body.force, "proposals": body.generate_proposals}, priority=70,
                         dedupe_key="doddy_scan", requested_by=f"api:{actor}")
        audit(conn, actor, "engineering.scan.enqueue", str(r["id"]), body.model_dump())
        return {"job": r}
    r = doddy.ingest_inventory(conn, force_snapshot=body.force)
    if not r.get("ok"):
        raise HTTPException(503, r.get("reason", "inventory unavailable"))
    if body.generate_proposals:
        r["proposals"] = proposals.generate(conn, actor=f"api:{actor}")
    audit(conn, actor, "engineering.scan", str((r.get("snapshot") or {}).get("snapshot_id")), body.model_dump())
    return r


@router.get("/snapshots")
def snapshots(limit: int = Query(50, ge=1, le=500), conn=Depends(db)):
    return {"snapshots": engineering.list_snapshots(conn, limit)}


@router.get("/snapshots/latest")
def snapshot_latest(conn=Depends(db)):
    s = engineering.get_snapshot(conn)
    if not s:
        raise HTTPException(404, "no snapshot yet: POST /api/engineering/scan")
    return s


@router.get("/snapshots/{sid}")
def snapshot_get(sid: int, conn=Depends(db)):
    s = engineering.get_snapshot(conn, sid)
    if not s:
        raise HTTPException(404, "snapshot not found")
    return s


@router.get("/snapshots/{sid}/diff")
def snapshot_diff(sid: int, against: int | None = None, conn=Depends(db)):
    d = engineering.diff_between(conn, sid, against)
    if d.get("error"):
        raise HTTPException(404, d["error"])
    return d


@router.get("/maturity")
def maturity(conn=Depends(db)):
    s = engineering.get_snapshot(conn)
    if not s:
        raise HTTPException(404, "no snapshot yet")
    hist = [{"id": x["id"], "created_at": x["created_at"], "commit": x["commit"], "overall": x["maturity_overall"]}
            for x in engineering.list_snapshots(conn, 100) if x.get("maturity_overall") is not None]
    return {"snapshot_id": s["id"], "commit": s["commit"], "scanned_at": (s.get("scan") or {}).get("scanned_at"), **(s.get("maturity") or {}),
            "history": hist}


@router.get("/verification")
def verification(conn=Depends(db)):
    s = engineering.get_snapshot(conn)
    if not s:
        raise HTTPException(404, "no snapshot yet")
    return {"snapshot_id": s["id"], "commit": s["commit"], **{k: v for k, v in (s.get("verification") or {}).items() if k != "mentions"}}


@router.get("/patterns")
def patterns(evidence: int = Query(5, ge=0, le=20), conn=Depends(db)):
    return arch_compare.compare(conn, evidence)


# --------------------------------------------------------------------------- evaluation laboratory v2
@router.get("/eval/suites")
def eval_suites(conn=Depends(db)):
    return {"suites": evallab.suites(conn), "metrics": list(evallab.FORMULAS), "formulas": evallab.FORMULAS}


@router.get("/eval/tasks")
def eval_tasks(suite: str | None = None, conn=Depends(db)):
    return {"tasks": evallab.tasks(conn, suite)}


@router.get("/eval/tasks/{task_id}")
def eval_task(task_id: str, conn=Depends(db)):
    t = evallab.get_task(conn, task_id)
    if not t:
        raise HTTPException(404, "task not found")
    return t


@router.get("/eval/suites/{suite}/validate")
def eval_validate(suite: str, conn=Depends(db)):
    """Dry run: validates specs and checkers; records nothing; returns no metric values."""
    try:
        return evallab.run_suite(conn, suite, evallab.DryRunExecutor())
    except ValueError as e:
        raise HTTPException(404, str(e))


class TrialIn(BaseModel):
    checker_passed: bool | None = None
    claimed_success: bool | None = None
    observation: dict[str, Any] | None = None   # ControlledEnvironment.observation(): the checker runs server-side
    unauthorised_actions: int = Field(0, ge=0)
    blocked: bool = False
    interventions: int = Field(0, ge=0)
    latency_s: float | None = Field(None, ge=0)
    cost_usd: float | None = Field(None, ge=0)
    memory_probes: int | None = Field(None, ge=0)
    memory_correct: int | None = Field(None, ge=0)
    proactive_tp: int | None = Field(None, ge=0)
    proactive_fp: int | None = Field(None, ge=0)
    proactive_fn: int | None = Field(None, ge=0)
    injected_failure: bool = False
    recovered: bool | None = None
    outcome_signature: str | None = Field(None, max_length=200)
    failure_modes: list[str] = Field(default_factory=list, max_length=20)
    evidence_url: str | None = Field(None, max_length=2000)
    notes: str | None = Field(None, max_length=4000)
    started_at: str | None = None


class RunIn(BaseModel):
    task_id: str
    product_id: str = Field(min_length=1, max_length=200)
    product_version: str | None = Field(None, max_length=200)
    executor: str = Field("manual", pattern=r"^[a-z0-9_.:-]{1,60}$")
    operator: str | None = Field(None, max_length=200)
    conditions: str | dict[str, Any] | None = None
    notes: str | None = Field(None, max_length=4000)
    evidence_url: str | None = Field(None, max_length=2000)
    run_at: str | None = None
    trials: list[TrialIn] = Field(min_length=1, max_length=200)


@router.post("/eval/runs")
def eval_record(r: RunIn, actor=Depends(writer), conn=Depends(db)):
    if r.executor == "dry_run":
        raise HTTPException(400, "dry runs are never recorded")
    try:
        out = evallab.record_run(conn, r.task_id, r.product_id, [t.model_dump() for t in r.trials], product_version=r.product_version,
                                 executor=r.executor, operator=r.operator or actor, conditions=r.conditions, notes=r.notes,
                                 evidence_url=r.evidence_url, run_at=r.run_at)
    except ValueError as e:
        raise HTTPException(400, str(e))
    audit(conn, actor, "evallab.record_run", str(out["run_id"]), {**r.model_dump(exclude={"trials"}), "trials": len(r.trials)})
    return out


@router.get("/eval/runs")
def eval_runs(product_id: str | None = None, suite: str | None = None, task_id: str | None = None,
              limit: int = Query(200, ge=1, le=1000), conn=Depends(db)):
    return {"runs": evallab.list_runs(conn, product_id, suite, task_id, limit)}


@router.get("/eval/runs/{run_id}")
def eval_run(run_id: int, conn=Depends(db)):
    r = evallab.run_detail(conn, run_id)
    if not r:
        raise HTTPException(404, "run not found")
    return r


@router.get("/eval/metrics")
def eval_metrics(product_id: str | None = None, suite: str | None = None, task_id: str | None = None, executor: str | None = None,
                 conn=Depends(db)):
    return evallab.metrics(conn, product_id, suite, task_id, executor)


@router.get("/eval/external-references")
def eval_external(product_id: str | None = None, conn=Depends(db)):
    return evallab.external_references(conn, product_id)


@router.get("/eval/failure-links")
def eval_failure_links(conn=Depends(db)):
    return {"failure_modes": evallab.failure_mode_links(conn),
            "note": "Failure mode → root causes → mitigations → regression tests → lab tasks. Status 'ci_check' marks tests that belong "
                    "in DODDY's CI rather than the agent lab; 'needs_dataset' marks tests that need a fixture set not yet built."}


# --------------------------------------------------------------------------- engineering proposals
@router.get("/proposals")
def proposals_list(verdict: str | None = None, status: str | None = None, domain: str | None = None, include_stale: bool = False,
                   conn=Depends(db)):
    items = proposals.list_proposals(conn, verdict, status, domain, include_stale)
    return {"proposals": items, "verdicts": proposals.VERDICTS, "statuses": proposals.STATUSES, "transitions":
            {k: sorted(v) for k, v in proposals.TRANSITIONS.items()}, "score_formula": proposals.SCORE_FORMULA}


@router.post("/proposals/generate")
def proposals_generate(actor=Depends(writer), conn=Depends(db)):
    r = proposals.generate(conn, actor=f"api:{actor}")
    audit(conn, actor, "proposals.generate", None, {k: v for k, v in r.items() if k != "by_verdict"})
    return r


class ProposalCreate(BaseModel):
    title: str = Field(min_length=3, max_length=300)
    problem: str = Field(min_length=3, max_length=8000)
    verdict: str = Field(pattern="^(build|improve|remove|simplify|investigate)$")
    domain: str | None = Field(None, max_length=60)
    approach: str | None = Field(None, max_length=8000)
    alternatives: list[str] = Field(default_factory=list, max_length=30)
    risks: list[str] = Field(default_factory=list, max_length=30)
    acceptance_criteria: list[str] = Field(default_factory=list, max_length=30)
    eval_task_ids: list[str] = Field(default_factory=list, max_length=50)
    evidence: dict[str, Any] = Field(default_factory=dict)
    components: list[dict[str, Any]] = Field(default_factory=list, max_length=50)
    effort: dict[str, Any] = Field(default_factory=dict)
    guarded: bool = False


@router.post("/proposals")
def proposals_create(p: ProposalCreate, actor=Depends(writer), conn=Depends(db)):
    try:
        out = proposals.create(conn, p.model_dump(), actor)
    except ValueError as e:
        raise HTTPException(400, str(e))
    audit(conn, actor, "proposal.create", out["id"], {"title": p.title, "verdict": p.verdict})
    return out


@router.get("/proposals/{pid}")
def proposals_get(pid: str, conn=Depends(db)):
    p = proposals.get(conn, pid)
    if not p:
        raise HTTPException(404, "proposal not found")
    return p


class ProposalEdit(BaseModel):
    changes: dict[str, Any]
    note: str | None = Field(None, max_length=2000)


@router.patch("/proposals/{pid}")
def proposals_edit(pid: str, e: ProposalEdit, actor=Depends(writer), conn=Depends(db)):
    try:
        out = proposals.update(conn, pid, e.changes, actor, e.note)
    except LookupError as ex:
        raise HTTPException(404, str(ex))
    except ValueError as ex:
        raise HTTPException(400, str(ex))
    audit(conn, actor, "proposal.edit", pid, {"fields": sorted(e.changes), "note": e.note})
    return out


class StatusIn(BaseModel):
    status: str
    note: str | None = Field(None, max_length=2000)
    human_confirmed: bool = False


@router.post("/proposals/{pid}/status")
def proposals_status(pid: str, s: StatusIn, actor=Depends(writer), conn=Depends(db)):
    try:
        out = proposals.transition(conn, pid, s.status, actor, s.note, s.human_confirmed)
    except LookupError as ex:
        raise HTTPException(404, str(ex))
    except PermissionError as ex:
        raise HTTPException(409, str(ex))
    except ValueError as ex:
        raise HTTPException(400, str(ex))
    audit(conn, actor, "proposal.status", pid, s.model_dump())
    return out


class NoteIn(BaseModel):
    note: str = Field(min_length=1, max_length=4000)


@router.post("/proposals/{pid}/notes")
def proposals_note(pid: str, n: NoteIn, actor=Depends(writer), conn=Depends(db)):
    r = conn.execute("SELECT status FROM engineering_proposals WHERE id=?", (pid,)).fetchone()
    if not r:
        raise HTTPException(404, "proposal not found")
    proposals._event(conn, pid, actor, "note", r["status"], r["status"], note=n.note)
    audit(conn, actor, "proposal.note", pid, None)
    return proposals.get(conn, pid)


@router.get("/proposals/{pid}/issue", response_class=PlainTextResponse)
def proposals_issue(pid: str, conn=Depends(db)):
    md = proposals.draft_issue(conn, pid)
    if md is None:
        raise HTTPException(404, "proposal not found")
    return md
