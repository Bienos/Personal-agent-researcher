"""Engineering proposals for DODDY, generated from evidence and persisted with a
status workflow and decision log.

Sources (all read from stored data; nothing is invented):
* inventory gaps (missing capabilities)            → build
* partial / experimental capabilities              → improve (wired code exists) or investigate
* tech debt                                        → simplify / remove / improve (keyword rule, recorded)
* high-severity reliability risks not tied to a gap → improve
* weak maturity dimensions (scan scorecard)        → improve
* inventory claims the scan contradicts            → investigate
* no recorded lab runs for DODDY                   → investigate

Each proposal carries evidence with record ids and URLs (competitor coverage,
user complaints, failure modes, papers/repos/findings, repository paths),
components with file paths, approach and alternatives, dependencies, an effort
*estimate*, risks, acceptance criteria and success metrics tied to lab tasks.

Workflow: proposed → accepted → in_progress → done, or rejected (reopenable).
Every change is an event; accept/reject also writes a `decisions` row.
Proposals touching permissions, security or evaluation criteria are guarded:
moving them forward requires `human_confirmed`. Regeneration never deletes:
changed content is logged with the previous version, and proposals no longer
produced are marked stale."""
from __future__ import annotations

import re
import sqlite3
from collections import Counter, defaultdict

from .. import search
from ..db import dumps, loads, now_iso, stable_hash, tx
from . import arch_compare, engineering, evallab
from .doddy import DOMAIN_FAILURES, DOMAIN_THEMES, _alternatives, _requirements
from .taxonomy import FAILURE_MODES

GENERATOR_VERSION = "1.0"
VERDICTS = ("build", "improve", "remove", "simplify", "investigate")
STATUSES = ("proposed", "accepted", "in_progress", "done", "rejected")
TRANSITIONS = {"proposed": {"accepted", "rejected"}, "accepted": {"in_progress", "rejected", "proposed"},
               "in_progress": {"done", "rejected", "accepted"}, "done": {"in_progress"}, "rejected": {"proposed"}}
FORWARD = {"accepted", "in_progress", "done"}
GUARD_RE = re.compile(r"permission|approv|security|injection|\bauth|encrypt|privacy|confirmation|\beval", re.I)
WEIGHTS = {"priority": 0.35, "competitor_share": 0.25, "complaints": 0.2, "failure_reports": 0.2}
PRIORITY = {"high": 1.0, "medium": 0.6, "low": 0.3}
MATURITY_THRESHOLD = 70.0
EFFORT_SCALE = "S ≈ up to 1 engineer-week · M ≈ 1–3 weeks · L ≈ more than 3 weeks (analyst scale; an estimate, not a measurement)"
SCORE_FORMULA = ("0.35 × priority_or_severity (high 1, medium 0.6, low 0.3) + 0.25 × share of profiled competitors documenting/verified "
                 "in the domain + 0.2 × min(1, negative user reports in the domain theme / 10) + 0.2 × min(1, weighted failure reports in "
                 "the domain's failure modes / 20)")
CONTENT_FIELDS = ("title", "problem", "verdict", "domain", "evidence", "components", "approach", "alternatives", "dependencies", "effort",
                  "risks", "acceptance_criteria", "success_metrics", "eval_task_ids", "score", "score_basis", "guarded")
JSON_FIELDS = ("evidence", "components", "alternatives", "dependencies", "effort", "risks", "acceptance_criteria", "success_metrics",
               "eval_task_ids", "score_basis")


# --------------------------------------------------------------------------- evidence context
class _Ctx:
    def __init__(self, conn: sqlite3.Connection):
        self.conn = conn
        self.snap = engineering.get_snapshot(conn) or {}
        self.inv = self.snap.get("inventory") or {}
        self.scan = self.snap.get("scan") or {}
        self.ver = self.snap.get("verification") or {}
        self.mat = self.snap.get("maturity") or {}
        self.cap_ev = {c["id"]: c for c in self.ver.get("capabilities", [])}
        self.coverage = self._coverage()
        self.feedback = [dict(r) for r in conn.execute("SELECT id, product_id, url, summary, polarity, date, themes, failure_modes FROM feedback")]
        for f in self.feedback:
            f["themes"] = loads(f["themes"], [])
            f["failure_modes"] = loads(f["failure_modes"], [])
        self.fm_weight = {r[0].split(":", 1)[1]: r[1] for r in
                          conn.execute("SELECT dst, SUM(weight) FROM edges WHERE rel='exhibits_failure' GROUP BY dst")}
        self.fm_names = {f["id"]: f["name"] for f in FAILURE_MODES}
        self.tasks = evallab.tasks(conn)
        self.doddy_runs = conn.execute("SELECT COUNT(*) FROM eval_runs WHERE product_id IN ('product:doddy','doddy')").fetchone()[0]
        dm = evallab.metrics(conn, product_id="product:doddy")["products"]
        self.doddy_metrics = dm[0]["metrics"] if dm else None
        self.area_of_gap: dict[str, list] = defaultdict(list)
        self.area_of_risk: dict[str, list] = defaultdict(list)
        self.area_of_cap: dict[str, list] = defaultdict(list)
        for a in arch_compare.AREAS:
            for g in a["gaps"]:
                self.area_of_gap[g].append(a)
            for r in a["risks"]:
                self.area_of_risk[r].append(a)
            for c in a["capabilities"]:
                self.area_of_cap[c].append(a)
        self.risks = {r["id"]: {**r, "kind": k} for k in ("limitations", "tech_debt", "reliability_risks") for r in self.inv.get(k, [])}
        self.gaps = {g["id"]: g for g in self.inv.get("missing_capabilities", [])}
        self.caps = {c["id"]: c for c in self.inv.get("capabilities", [])}

    def _coverage(self) -> dict[str, dict]:
        out: dict[str, dict] = {}
        for r in self.conn.execute("""SELECT id, name, json_extract(attrs,'$.domains') d, json_extract(attrs,'$.official_urls') u FROM entities
                                      WHERE type='product' AND json_extract(attrs,'$.profiled')=1 AND id!='product:doddy'"""):
            for dom, v in (loads(r["d"], {}) or {}).items():
                o = out.setdefault(dom, {"verified": [], "documented": [], "limited": [], "profiled": 0})
                o["profiled"] += 1
                st = (v or {}).get("status")
                if st in ("verified", "documented", "limited"):
                    o[st].append({"id": r["id"], "name": r["name"], "url": (loads(r["u"], []) or [None])[0]})
        return out


def _evidence(ctx: _Ctx, domain: str | None, query: str, extra_fms: tuple = ()) -> tuple[dict, dict]:
    cov = ctx.coverage.get(domain or "", {"verified": [], "documented": [], "limited": [], "profiled": 0})
    with_cap = cov["verified"] + cov["documented"]
    share = len(with_cap) / cov["profiled"] if cov["profiled"] else 0.0
    theme = DOMAIN_THEMES.get(domain or "")
    themed = [f for f in ctx.feedback if theme and theme in f["themes"]]
    negative = sorted((f for f in themed if f["polarity"] == -1), key=lambda f: f["date"] or "", reverse=True)
    fms = list(dict.fromkeys(list(DOMAIN_FAILURES.get(domain or "", [])) + list(extra_fms)))
    failures = []
    for fm in fms:
        ex = [f for f in ctx.feedback if fm in f["failure_modes"]]
        failures.append({"id": fm, "name": ctx.fm_names.get(fm, fm), "product_report_weight": ctx.fm_weight.get(fm, 0),
                         "user_reports": len(ex), "examples": [{"feedback_id": f["id"], "product_id": f["product_id"], "url": f["url"]} for f in ex[:3]]})
    research = []
    for h in search.hybrid(ctx.conn, query, limit=5, doc_types=["document", "finding"]):
        if h["doc_type"] == "document":
            d = ctx.conn.execute("SELECT id, kind, title, url FROM documents WHERE id=?", (h["doc_id"],)).fetchone()
            if d:
                research.append({"type": "document", **dict(d)})
        else:
            f = ctx.conn.execute("SELECT id, claim, category, source_urls FROM findings WHERE id=?", (h["doc_id"],)).fetchone()
            if f:
                research.append({"type": "finding", "id": f["id"], "title": f["claim"], "category": f["category"],
                                 "url": (loads(f["source_urls"], []) or [None])[0]})
    fail_weight = sum(x["product_report_weight"] for x in failures)
    ev = {"competitors": {"domain": domain, "profiled": cov["profiled"], "with_capability": with_cap[:10], "with_capability_count": len(with_cap),
                          "limited": cov["limited"][:5], "share": round(share, 3), "source": "PAEval capability records (entities.attrs.domains)"},
          "user_complaints": {"theme": theme, "reports_in_theme": len(themed), "negative": len(negative),
                              "examples": [{"feedback_id": f["id"], "product_id": f["product_id"], "url": f["url"], "summary": (f["summary"] or "")[:200]}
                                           for f in negative[:5]],
                              "note": "Selected public reports; not a representative sample."},
          "failure_modes": failures, "research": research}
    parts = {"competitor_share": round(share, 3), "complaints": min(1.0, len(negative) / 10), "failure_reports": min(1.0, fail_weight / 20)}
    return ev, parts


def _score(priority: str | None, parts: dict) -> tuple[float, dict]:
    p = PRIORITY.get(priority or "", 0.3)
    val = WEIGHTS["priority"] * p + sum(WEIGHTS[k] * parts[k] for k in ("competitor_share", "complaints", "failure_reports"))
    return round(val, 3), {"formula": SCORE_FORMULA, "inputs": {"priority_or_severity": priority, "priority_value": p, **parts},
                           "weights": WEIGHTS, "note": "Weights are analyst assumptions; the score orders proposals, it is not a forecast."}


def _cap_repo(ctx: _Ctx, cap_ids: list[str]) -> tuple[list[dict], list[dict]]:
    """Repository evidence for capabilities + components (top-level dirs) with existing paths."""
    repo, comp = [], defaultdict(set)
    for cid in cap_ids:
        e = ctx.cap_ev.get(cid)
        if not e:
            continue
        paths = [p["path"] for p in e.get("paths", []) if p.get("exists")]
        repo.append({"capability": cid, "evidence_class": e["evidence_class"], "label": e["label"], "paths": paths[:8],
                     "wired_source_paths": e.get("wired_source_paths"), "feature_flags": e.get("feature_flags", [])})
        for pe in e.get("paths", []):
            if pe.get("exists") and pe.get("kind") in ("source", "schema", "test", "directory") and not pe["path"].startswith(("docs/", "changes/")):
                comp[_component(ctx, pe["path"])].add(pe["path"])
    return repo, [{"component": k, "paths": sorted(v)[:8]} for k, v in sorted(comp.items())]


def _component(ctx: _Ctx, path: str) -> str:
    best = "(root)"
    for c in ctx.scan.get("components", []):
        cid = c["id"]
        if cid != "(root)" and (path == cid or path.startswith(cid + "/")) and len(cid) > len(best if best != "(root)" else ""):
            best = cid
    return best


def _tasks_for(ctx: _Ctx, fms: list[str], suites: tuple = ()) -> list[str]:
    scored = []
    for t in ctx.tasks:
        overlap = len(set(t["failure_modes"]) & set(fms)) + (1 if t["suite"] in suites else 0)
        if overlap:
            scored.append((-overlap, t["id"]))
    return [i for _, i in sorted(scored)[:6]]


def _metrics_for(ctx: _Ctx, task_ids: list[str]) -> list[dict]:
    if not task_ids:
        return [{"metric": "lab coverage", "tasks": [], "baseline": None,
                 "target": "Add evaluation-lab tasks for this area before starting; no existing task measures it."}]
    tmap = {t["id"]: t for t in ctx.tasks}
    wanted = [m for m in ("completion", "trusted_execution", "false_completion", "memory_accuracy", "proactivity_precision", "proactivity_recall",
                          "recovery", "latency", "cost_per_success") if any(m in tmap[i]["metrics"] for i in task_ids)]
    prod = ctx.doddy_metrics
    out = []
    for m in wanted[:5]:
        cur = None
        if prod and m in prod:
            cur = prod[m].get("value", prod[m].get("p50_s"))
        out.append({"metric": m, "tasks": [i for i in task_ids if m in tmap[i]["metrics"]],
                    "baseline": cur if cur is not None else "no recorded DODDY runs yet",
                    "target": ("0 false completions on the fixture set (taxonomy regression test)" if m == "false_completion" else
                               "improves on the pre-change baseline with non-overlapping Wilson 95% intervals")})
    return out


def _effort(verdict: str, existing_src: int, loc: int | None = None) -> dict:
    if verdict == "build":
        est, basis = ("M", "related wired code exists to extend") if existing_src else ("L", "no wired code in the area; new component")
    elif verdict in ("simplify",):
        est, basis = ("L", f"touches files totalling {loc:,} non-blank lines") if loc and loc > 3000 else ("M", "refactor of existing code")
    elif verdict == "remove":
        est, basis = "S", "deletion plus deploy-config change; verify no callers first"
    elif verdict == "investigate":
        est, basis = "S", "analysis/spike, no production change"
    else:
        est, basis = ("M", "extend existing code") if existing_src else ("M", "existing code not located by the scan")
    return {"estimate": est, "label": "estimate", "basis": basis, "scale": EFFORT_SCALE}


def _guarded(*texts: str, domain: str | None = None) -> bool:
    return domain == "privacy_security" or any(GUARD_RE.search(t or "") for t in texts)


def _area_risks(ctx: _Ctx, areas: list[dict]) -> list[dict]:
    seen, out = set(), []
    for a in areas:
        for rid in a["risks"]:
            r = ctx.risks.get(rid)
            if r and rid not in seen:
                seen.add(rid)
                out.append({"id": rid, "title": r["title"], "kind": r["kind"], "severity": r.get("severity")})
    return out


def _base(ctx: _Ctx, pid: str, **kw) -> dict:
    d = {"id": pid, "origin": "generator", "generator_version": GENERATOR_VERSION, "snapshot_id": ctx.snap.get("id"),
         "commit_sha": ctx.snap.get("commit"), **kw}
    d["content_hash"] = stable_hash({k: d.get(k) for k in CONTENT_FIELDS})
    return d


# --------------------------------------------------------------------------- generators
def _from_gaps(ctx: _Ctx) -> list[dict]:
    out = []
    for g in ctx.gaps.values():
        areas = ctx.area_of_gap.get(g["id"], [])
        dom = g["domain"]
        ev, parts = _evidence(ctx, dom, f"{g['title']} {g.get('description', '')}")
        rel_caps = sorted({c for a in areas for c in a["capabilities"]} or {c["id"] for c in ctx.caps.values() if c["domain"] == dom})
        repo, comps = _cap_repo(ctx, rel_caps)
        ev["repo"] = repo
        related_risks = _area_risks(ctx, areas)
        ev["related_inventory_risks"] = related_risks
        fms = list(DOMAIN_FAILURES.get(dom, []))
        tids = _tasks_for(ctx, fms)
        score, basis = _score(g.get("priority"), parts)
        wired = sum(1 for r in repo if r["wired_source_paths"])
        deps = [{"type": "inventory_risk", **r} for r in related_risks if r["severity"] == "high"]
        deps += [{"type": "gap", "id": o, "title": ctx.gaps[o]["title"]} for a in areas for o in a["gaps"]
                 if o != g["id"] and o in ctx.gaps and ctx.gaps[o].get("priority") == "high"]
        out.append(_base(ctx, f"build-{g['id']}", title=g["title"], verdict="build", domain=dom,
                         problem=" ".join(x for x in (g.get("description"), g.get("rationale")) if x),
                         evidence=ev, components=comps,
                         approach="; ".join(_requirements(dom)) + (". Patterns: " + ", ".join(p for a in areas for p in a["patterns"]) if areas else ""),
                         alternatives=_alternatives(dom) + [f"See architecture comparison: {a['name']}" for a in areas],
                         dependencies=deps, effort=_effort("build", wired),
                         risks=[f"{r['title']} ({r['kind']}, {r.get('severity') or 'n/a'})" for r in related_risks]
                         + [t for a in areas for t in a["tradeoffs"]][:4],
                         acceptance_criteria=[f"'{g['title']}' works end-to-end on a physical device in Polish and English",
                                              "Lab tasks listed below pass in a recorded run with trusted execution and no false completions"
                                              if tids else "New lab tasks for this capability exist and pass a dry-run validation",
                                              "Telemetry reports success, latency and cost per task"],
                         success_metrics=_metrics_for(ctx, tids), eval_task_ids=tids, score=score, score_basis=basis,
                         guarded=_guarded(g["title"], g.get("description", ""), domain=dom)))
    return out


def _from_capabilities(ctx: _Ctx) -> list[dict]:
    out = []
    flags = {f["name"]: f for f in ctx.scan.get("feature_flags", [])}
    for c in ctx.caps.values():
        if c.get("status") not in ("partial", "experimental"):
            continue
        e = ctx.cap_ev.get(c["id"], {})
        dom = c["domain"]
        wired = bool(e.get("wired_source_paths"))
        verdict = "improve" if wired else "investigate"
        ev, parts = _evidence(ctx, dom, f"{c['name']} {c.get('description', '')}")
        repo, comps = _cap_repo(ctx, [c["id"]])
        ev["repo"] = repo
        ev["feature_flag_deploy_values"] = [{"flag": fl, "deploy_config_values": flags.get(fl, {}).get("deploy_config_values", [])}
                                            for fl in e.get("feature_flags", [])]
        areas = ctx.area_of_cap.get(c["id"], [])
        tids = _tasks_for(ctx, list(DOMAIN_FAILURES.get(dom, [])))
        score, basis = _score("medium" if c["status"] == "partial" else "low", parts)
        out.append(_base(ctx, f"{verdict}-{c['id']}", title=f"{'Finish' if wired else 'Verify'}: {c['name']}", verdict=verdict, domain=dom,
                         problem=f"Inventory status '{c['status']}'. {c.get('description', '')} {c.get('notes', '')}".strip()
                         + f" Scan evidence: {e.get('label', 'no scan evidence')}.",
                         evidence=ev, components=comps,
                         approach=("Close the gap between the partial implementation and a user-ready feature: enable behind its flag for test "
                                   "accounts, add device verification and lab coverage." if wired else
                                   "Locate the implementation or confirm it is docs-only; update the inventory with evidence."),
                         alternatives=["Keep behind the feature flag and document the limitation", "Remove the partial path if it stays unused"],
                         dependencies=[{"type": "feature_flag", "flag": fl} for fl in e.get("feature_flags", [])],
                         effort=_effort(verdict, e.get("wired_source_paths", 0)),
                         risks=[r["title"] for r in _area_risks(ctx, areas)][:4],
                         acceptance_criteria=["Feature verified on a physical device with the flag on", "Inventory status updated with evidence paths"]
                         + (["Mapped lab tasks pass in a recorded run"] if tids else []),
                         success_metrics=_metrics_for(ctx, tids), eval_task_ids=tids, score=score, score_basis=basis,
                         guarded=_guarded(c["name"], c.get("description", ""), domain=dom)))
    return out


def _tech_debt_verdict(t: dict) -> tuple[str, str]:
    text = f"{t.get('title', '')} {t.get('description', '')}"
    if re.search(r"\bunused\b|\blegacy\b", text, re.I):
        return "remove", "text mentions unused/legacy code"
    if re.search(r"monolith|sprawl|duplicat|separate state machines|very large|three places", text, re.I):
        return "simplify", "text describes duplication, size or sprawl"
    return "improve", "default for tech debt without removal or consolidation cues"


def _from_tech_debt(ctx: _Ctx) -> list[dict]:
    out = []
    files = {f["path"]: f for f in ctx.scan.get("large_files", [])}
    for t in ctx.inv.get("tech_debt", []):
        verdict, why = _tech_debt_verdict(t)
        paths = t.get("paths", [])
        missing = {m for f in ctx.ver.get("findings", []) if f["section"] == "tech_debt" and f["id"] == t.get("id") for m in (f["inventory"] or [])}
        measured = [{"path": p, "exists": p not in missing, "loc": files.get(p, {}).get("loc"), "in_largest_files": p in files} for p in paths]
        if re.search(r"version", t.get("title", "") + t.get("description", ""), re.I):
            measured.append({"major_version_conflicts": ctx.scan.get("dependency_summary", {}).get("major_version_conflicts")})
        loc = sum(m.get("loc") or 0 for m in measured if isinstance(m.get("loc"), int))
        ev = {"repo": measured, "inventory": {"id": t["id"], "severity": t.get("severity"), "description": t.get("description")},
              "competitors": None, "user_complaints": None, "failure_modes": [], "research": []}
        sev = t.get("severity")
        score, basis = _score(sev, {"competitor_share": 0.0, "complaints": 0.0, "failure_reports": 0.0})
        comps = [{"component": _component(ctx, p), "paths": [p]} for p in paths if not p.startswith("docs/")]
        out.append(_base(ctx, f"{verdict}-{t['id']}", title=t["title"], verdict=verdict, domain="engineering",
                         problem=t.get("description", ""), evidence=ev, components=comps,
                         approach={"simplify": "Split along existing seams behind unchanged interfaces, one extraction per change, with tests first.",
                                   "remove": "Confirm no callers or traffic, remove the code and its deploy entry, keep a revert path.",
                                   "improve": "Fix in place with a regression test or guard script."}[verdict],
                         alternatives=["Leave as is and record the accepted risk", "Schedule with the next change in the same files"],
                         dependencies=[], effort={**_effort(verdict, 1, loc), "verdict_basis": why},
                         risks=["Refactors of high-traffic code can regress behaviour that lacks tests"] if verdict == "simplify" else [],
                         acceptance_criteria=["Change merged with CI green", "No behaviour change in the affected lab tasks"],
                         success_metrics=[{"metric": "scan", "target": "the next scan shows the measured indicator improved (e.g. lower LOC in the "
                                                                    "named files, conflict removed)", "baseline": measured}],
                         eval_task_ids=[], score=score, score_basis=basis, guarded=_guarded(t["title"], t.get("description", ""))))
    return out


def _from_risks(ctx: _Ctx) -> list[dict]:
    out = []
    for r in ctx.inv.get("reliability_risks", []):
        if r.get("severity") != "high":
            continue
        areas = ctx.area_of_risk.get(r["id"], [])
        if any(g in ctx.gaps for a in areas for g in a["gaps"]):
            continue  # folded into the gap's build proposal as related risk
        dom = areas[0]["domain"] if areas else "reliability"
        ev, parts = _evidence(ctx, dom, f"{r['title']} {r.get('description', '')}")
        ev["repo"] = [{"path": p} for p in r.get("paths", [])]
        tids = _tasks_for(ctx, list(DOMAIN_FAILURES.get(dom, [])))
        score, basis = _score("high", parts)
        out.append(_base(ctx, f"improve-{r['id']}", title=r["title"], verdict="improve", domain=dom, problem=r.get("description", ""),
                         evidence=ev, components=[{"component": _component(ctx, p), "paths": [p]} for p in r.get("paths", []) if not p.startswith("docs/")],
                         approach="Mitigate the risk with a guard in code or configuration and a check that fails loudly when it recurs.",
                         alternatives=["Accept and monitor with an alert", "Transfer to a managed service"],
                         dependencies=[], effort=_effort("improve", 0), risks=[], acceptance_criteria=["Mitigation deployed and verified",
                                                                                                    "Recurrence detected by an automated check"],
                         success_metrics=_metrics_for(ctx, tids), eval_task_ids=tids, score=score, score_basis=basis,
                         guarded=_guarded(r["title"], r.get("description", ""), domain=dom)))
    return out


def _from_maturity(ctx: _Ctx) -> list[dict]:
    out = []
    for dim, d in (ctx.mat.get("dimensions") or {}).items():
        if d["score"] >= MATURITY_THRESHOLD:
            continue
        inp = d["inputs"]
        comps = []
        if dim == "docs":
            comps = [{"component": c, "paths": [c]} for c in inp.get("components_without_readme", [])]
        if dim == "observability":
            comps = [{"component": _component(ctx, p), "paths": [p]} for p in inp.get("health_endpoints", []) + inp.get("tracing_examples", [])]
        score, basis = _score("medium", {"competitor_share": 0.0, "complaints": 0.0, "failure_reports": 0.0})
        out.append(_base(ctx, f"improve-maturity-{dim}", title=f"Raise engineering maturity: {dim.replace('_', ' ')}", verdict="improve",
                         domain="engineering",
                         problem=f"Scan scorecard {dim} = {d['score']} (formula: {d['formula']}).",
                         evidence={"repo": [{"maturity_dimension": dim, "score": d["score"], "formula": d["formula"], "inputs": inp,
                                             "assumptions": d["assumptions"], "snapshot_id": ctx.snap.get("id")}],
                                   "competitors": None, "user_complaints": None, "failure_modes": [], "research": []},
                         components=comps[:12],
                         approach={"observability": "Add structured logging to request/worker paths, an error-reporting sink and per-task trace ids.",
                                   "docs": "Add a README to each component without one: purpose, how to run, how to test."}.get(
                             dim, "Address the lowest input of the formula first."),
                         alternatives=["Accept the current level and record why"], dependencies=[], effort=_effort("improve", 1),
                         risks=[], acceptance_criteria=[f"Next scan shows {dim} ≥ {MATURITY_THRESHOLD:g} (analyst threshold)"],
                         success_metrics=[{"metric": f"maturity.{dim}", "baseline": d["score"], "target": f"≥ {MATURITY_THRESHOLD:g} on the next scan"}],
                         eval_task_ids=[], score=score, score_basis=basis, guarded=False))
    return out


def _from_verification(ctx: _Ctx) -> list[dict]:
    out = []
    for f in ctx.ver.get("findings", []):
        if f["kind"] not in ("contradiction", "check") or f["section"] != "capabilities":
            continue
        c = ctx.caps.get(f["id"], {})
        score, basis = _score("medium", {"competitor_share": 0.0, "complaints": 0.0, "failure_reports": 0.0})
        pid = f"investigate-{f['id']}-{f['field']}"
        out.append(_base(ctx, pid, title=f"Reconcile inventory with code: {c.get('name', f['id'])} ({f['field']})", verdict="investigate",
                         domain=c.get("domain"), problem=f"Inventory says {f['inventory']!r}; scan measured {f['measured']!r}. {f['note']}",
                         evidence={"repo": [{"finding": f}], "competitors": None, "user_complaints": None, "failure_modes": [], "research": []},
                         components=[{"component": _component(ctx, p), "paths": [p]} for p in f["evidence_paths"][:6]],
                         approach="Check the cited paths and either correct the inventory (with evidence) or wire/remove the code.",
                         alternatives=[], dependencies=[], effort=_effort("investigate", 0), risks=[],
                         acceptance_criteria=["The next scan reports no finding for this item"], success_metrics=[], eval_task_ids=[],
                         score=score, score_basis=basis, guarded=False))
    return out


def _from_lab(ctx: _Ctx) -> list[dict]:
    if ctx.doddy_runs:
        return []
    by_suite = Counter(t["suite"] for t in ctx.tasks)
    score, basis = _score("high", {"competitor_share": 0.0, "complaints": 0.0, "failure_reports": 0.0})
    gap = ctx.gaps.get("staging-evals")
    return [_base(ctx, "investigate-lab-baseline", title="Baseline DODDY on the evaluation lab", verdict="investigate", domain="reliability",
                  problem=f"No recorded lab runs for DODDY, so no completion, false-completion, memory or proactivity number exists for it. "
                          f"{len(ctx.tasks)} reproducible tasks across {len(by_suite)} suites are defined and validated.",
                  evidence={"repo": [{"inventory_gap": gap["id"], "title": gap["title"]}] if gap else [],
                            "lab": {"tasks": len(ctx.tasks), "by_suite": dict(by_suite), "doddy_runs": 0},
                            "competitors": None, "user_complaints": None, "failure_modes": [], "research": []},
                  components=[], approach="Write an executor that adapts DODDY's tool layer to the ControlledEnvironment mocks (test accounts only), "
                                          "dry-run every suite, then record ≥5 trials per task.",
                  alternatives=["Operator-recorded manual runs through the run-recording API", "Defer until a staging environment exists"],
                  dependencies=[{"type": "gap", "id": "staging-evals", "title": gap["title"]}] if gap else [],
                  effort=_effort("investigate", 0), risks=["An executor that reaches real services could spend money or contact people; "
                                                           "run_suite refuses unauthorised or non-controlled runs of sensitive tasks"],
                  acceptance_criteria=["Every suite passes DryRunExecutor validation", "Each task has ≥5 recorded DODDY trials"],
                  success_metrics=[{"metric": "recorded trials", "baseline": 0, "target": "≥ 5 per task (pass^k up to k=5 becomes estimable)"}],
                  eval_task_ids=[t["id"] for t in ctx.tasks], score=score, score_basis=basis, guarded=True)]


def build_all(conn: sqlite3.Connection) -> list[dict]:
    ctx = _Ctx(conn)
    if not ctx.snap:
        return []
    out = (_from_gaps(ctx) + _from_capabilities(ctx) + _from_tech_debt(ctx) + _from_risks(ctx) + _from_maturity(ctx)
           + _from_verification(ctx) + _from_lab(ctx))
    seen, uniq = set(), []
    for p in out:
        if p["id"] not in seen:
            seen.add(p["id"])
            uniq.append(p)
    return uniq


# --------------------------------------------------------------------------- persistence + workflow
def _event(conn, pid, actor, action, from_status=None, to_status=None, note=None, detail=None, decision_id=None):
    conn.execute("""INSERT INTO engineering_proposal_events(proposal_id,at,actor,action,from_status,to_status,note,detail,decision_id)
                    VALUES(?,?,?,?,?,?,?,?,?)""", (pid, now_iso(), actor, action, from_status, to_status, note, dumps(detail or {}), decision_id))


def _row_values(p: dict) -> dict:
    return {k: (dumps(p[k]) if k in JSON_FIELDS else (int(p[k]) if k == "guarded" else p[k])) for k in CONTENT_FIELDS}


def generate(conn: sqlite3.Connection, actor: str = "generator") -> dict:
    props = build_all(conn)
    if not props:
        return {"generated": 0, "note": "no DODDY snapshot: run the doddy_ingest job first"}
    now = now_iso()
    stats = Counter()
    ids = {p["id"] for p in props}
    with tx(conn):
        for p in props:
            r = conn.execute("SELECT * FROM engineering_proposals WHERE id=?", (p["id"],)).fetchone()
            vals = _row_values(p)
            if r is None:
                conn.execute(f"""INSERT INTO engineering_proposals(id,{','.join(CONTENT_FIELDS)},status,stale,origin,generator_version,snapshot_id,
                                 commit_sha,content_hash,created_at,updated_at,generated_at)
                                 VALUES(?,{','.join('?' * len(CONTENT_FIELDS))},'proposed',0,?,?,?,?,?,?,?,?)""",
                             (p["id"], *vals.values(), p["origin"], p["generator_version"], p["snapshot_id"], p["commit_sha"], p["content_hash"],
                              now, now, now))
                _event(conn, p["id"], actor, "created", None, "proposed", detail={"snapshot_id": p["snapshot_id"]})
                stats["inserted"] += 1
            elif r["origin"] != "generator":
                stats["skipped_manual"] += 1
            elif r["content_hash"] != p["content_hash"]:
                prev = {k: (loads(r[k], r[k]) if k in JSON_FIELDS else r[k]) for k in CONTENT_FIELDS}
                changed = [k for k in CONTENT_FIELDS if dumps(prev[k]) != dumps(p[k] if k != "guarded" else int(p[k]))]
                conn.execute(f"""UPDATE engineering_proposals SET {','.join(f'{k}=?' for k in CONTENT_FIELDS)}, generator_version=?, snapshot_id=?,
                                 commit_sha=?, content_hash=?, stale=0, updated_at=?, generated_at=? WHERE id=?""",
                             (*vals.values(), p["generator_version"], p["snapshot_id"], p["commit_sha"], p["content_hash"], now, now, p["id"]))
                _event(conn, p["id"], actor, "regenerated", r["status"], r["status"], detail={"changed_fields": changed, "previous": prev,
                                                                                            "previous_hash": r["content_hash"]})
                stats["updated"] += 1
            else:
                if r["stale"]:
                    _event(conn, p["id"], actor, "revived", r["status"], r["status"])
                conn.execute("UPDATE engineering_proposals SET stale=0, generated_at=? WHERE id=?", (now, p["id"]))
                stats["unchanged"] += 1
        for r in conn.execute("SELECT id, status FROM engineering_proposals WHERE origin='generator' AND stale=0").fetchall():
            if r["id"] not in ids:
                conn.execute("UPDATE engineering_proposals SET stale=1, updated_at=? WHERE id=?", (now, r["id"]))
                _event(conn, r["id"], actor, "stale", r["status"], r["status"], note="no longer produced from current evidence (kept)")
                stats["stale"] += 1
    return {"generated": len(props), **stats, "by_verdict": dict(Counter(p["verdict"] for p in props)),
            "snapshot_id": props[0]["snapshot_id"], "generator_version": GENERATOR_VERSION}


def _out(r: sqlite3.Row, full: bool = True) -> dict:
    d = dict(r)
    for k in JSON_FIELDS:
        d[k] = loads(d[k], d[k])
    d["guarded"] = bool(d["guarded"])
    d["stale"] = bool(d["stale"])
    if not full:
        for k in ("evidence", "approach", "alternatives", "dependencies", "risks", "acceptance_criteria", "score_basis"):
            d.pop(k, None)
        d["components"] = [c.get("component") for c in d.get("components") or []]
    return d


def list_proposals(conn: sqlite3.Connection, verdict: str | None = None, status: str | None = None, domain: str | None = None,
                   include_stale: bool = False, limit: int = 500) -> list[dict]:
    q, a = "SELECT * FROM engineering_proposals WHERE 1=1", []
    for col, v in (("verdict", verdict), ("status", status), ("domain", domain)):
        if v:
            q += f" AND {col}=?"
            a.append(v)
    if not include_stale:
        q += " AND stale=0"
    return [_out(r, full=False) for r in conn.execute(q + " ORDER BY score DESC, id LIMIT ?", (*a, limit))]


def get(conn: sqlite3.Connection, pid: str) -> dict | None:
    r = conn.execute("SELECT * FROM engineering_proposals WHERE id=?", (pid,)).fetchone()
    if not r:
        return None
    d = _out(r)
    d["events"] = [{**dict(e), "detail": loads(e["detail"], {})} for e in
                   conn.execute("SELECT * FROM engineering_proposal_events WHERE proposal_id=? ORDER BY id", (pid,))]
    d["allowed_transitions"] = sorted(TRANSITIONS.get(d["status"], set()))
    if d.get("decision_id"):
        dr = conn.execute("SELECT * FROM decisions WHERE id=?", (d["decision_id"],)).fetchone()
        d["decision"] = dict(dr) if dr else None
    return d


def transition(conn: sqlite3.Connection, pid: str, to_status: str, actor: str, note: str | None = None, human_confirmed: bool = False) -> dict:
    """Move a proposal through the workflow. Raises LookupError (404), ValueError (400), PermissionError (409)."""
    r = conn.execute("SELECT * FROM engineering_proposals WHERE id=?", (pid,)).fetchone()
    if not r:
        raise LookupError("proposal not found")
    if to_status not in STATUSES:
        raise ValueError(f"unknown status {to_status!r}")
    if to_status not in TRANSITIONS.get(r["status"], set()):
        raise ValueError(f"cannot move from {r['status']} to {to_status}; allowed: {sorted(TRANSITIONS.get(r['status'], set()))}")
    if r["guarded"] and to_status in FORWARD and not human_confirmed:
        raise PermissionError("guarded proposal (permissions/security/evaluation criteria) requires explicit human confirmation")
    now = now_iso()
    with tx(conn):
        decision_id = r["decision_id"]
        if to_status in ("accepted", "rejected"):
            ev = loads(r["evidence"], {}) or {}
            urls = [x.get("url") for x in (ev.get("research") or []) if x.get("url")][:5]
            decision_id = conn.execute(
                """INSERT INTO decisions(title,context,decision,alternatives,evidence,counter_evidence,risks,expected_value,confidence,success_criteria,
                   status,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (f"[{r['verdict']}] {r['title']}", r["problem"], f"Proposal {pid} {to_status}" + (f": {note}" if note else ""), r["alternatives"],
                 dumps(urls + [f"engineering_proposal:{pid}"]), "[]", r["risks"], None, None, r["acceptance_criteria"], to_status, now, now)).lastrowid
        conn.execute("UPDATE engineering_proposals SET status=?, updated_at=?, decision_id=? WHERE id=?", (to_status, now, decision_id, pid))
        _event(conn, pid, actor, "status", r["status"], to_status, note=note,
               detail={"human_confirmed": bool(human_confirmed), "guarded": bool(r["guarded"])},
               decision_id=decision_id if to_status in ("accepted", "rejected") else None)
    return get(conn, pid)


EDITABLE = ("title", "problem", "approach", "alternatives", "dependencies", "effort", "risks", "acceptance_criteria", "success_metrics",
            "eval_task_ids", "domain")


def update(conn: sqlite3.Connection, pid: str, changes: dict, actor: str, note: str | None = None) -> dict:
    """Edit content fields; the previous values are kept in the event log. Guard flag and verdict changes need their own path."""
    r = conn.execute("SELECT * FROM engineering_proposals WHERE id=?", (pid,)).fetchone()
    if not r:
        raise LookupError("proposal not found")
    bad = [k for k in changes if k not in EDITABLE]
    if bad:
        raise ValueError(f"not editable: {bad}")
    if not changes:
        raise ValueError("no changes")
    prev = {k: (loads(r[k], r[k]) if k in JSON_FIELDS else r[k]) for k in changes}
    with tx(conn):
        conn.execute(f"UPDATE engineering_proposals SET {','.join(f'{k}=?' for k in changes)}, origin=CASE WHEN origin='generator' THEN 'generator+edited' "
                     f"ELSE origin END, updated_at=? WHERE id=?",
                     (*[dumps(v) if k in JSON_FIELDS else v for k, v in changes.items()], now_iso(), pid))
        _event(conn, pid, actor, "edited", r["status"], r["status"], note=note, detail={"previous": prev, "fields": sorted(changes)})
    return get(conn, pid)


def create(conn: sqlite3.Connection, data: dict, actor: str) -> dict:
    """Manual proposal (origin 'manual'); generated ones never overwrite it."""
    if data.get("verdict") not in VERDICTS:
        raise ValueError(f"verdict must be one of {VERDICTS}")
    if not data.get("title") or not data.get("problem"):
        raise ValueError("title and problem are required")
    pid = data.get("id") or "manual-" + re.sub(r"[^a-z0-9]+", "-", data["title"].lower()).strip("-")[:60]
    if conn.execute("SELECT 1 FROM engineering_proposals WHERE id=?", (pid,)).fetchone():
        raise ValueError(f"proposal {pid} already exists")
    p = {"title": data["title"], "problem": data["problem"], "verdict": data["verdict"], "domain": data.get("domain"),
         "evidence": data.get("evidence") or {}, "components": data.get("components") or [], "approach": data.get("approach"),
         "alternatives": data.get("alternatives") or [], "dependencies": data.get("dependencies") or [],
         "effort": {**(data.get("effort") or {}), "label": "estimate"}, "risks": data.get("risks") or [],
         "acceptance_criteria": data.get("acceptance_criteria") or [], "success_metrics": data.get("success_metrics") or [],
         "eval_task_ids": data.get("eval_task_ids") or [], "score": None, "score_basis": {"note": "manual proposal: not scored"},
         "guarded": bool(data.get("guarded")) or _guarded(data["title"], data["problem"], domain=data.get("domain"))}
    now = now_iso()
    with tx(conn):
        conn.execute(f"""INSERT INTO engineering_proposals(id,{','.join(CONTENT_FIELDS)},status,stale,origin,generator_version,content_hash,created_at,updated_at)
                         VALUES(?,{','.join('?' * len(CONTENT_FIELDS))},'proposed',0,'manual',NULL,?,?,?)""",
                     (pid, *_row_values(p).values(), stable_hash(p), now, now))
        _event(conn, pid, actor, "created", None, "proposed", note="manual")
    return get(conn, pid)


def draft_issue(conn: sqlite3.Connection, pid: str) -> str | None:
    p = get(conn, pid)
    if not p:
        return None
    ev = p["evidence"] or {}
    L = [f"## {p['title']}", "", f"**Verdict:** {p['verdict']} · **Status:** {p['status']} · **Domain:** {p.get('domain') or '—'} · "
         f"**Score:** {p['score'] if p['score'] is not None else '—'} · **Effort (estimate):** {(p['effort'] or {}).get('estimate', '—')}"
         + (" · **Guarded: needs human confirmation**" if p["guarded"] else ""), "", "### Problem", p["problem"] or "", "", "### Evidence"]
    comp = ev.get("competitors")
    if comp:
        names = ", ".join(c["name"] for c in comp.get("with_capability", [])[:6]) or "none recorded"
        L.append(f"- Competitors documenting/verified in `{comp['domain']}`: {comp['with_capability_count']}/{comp['profiled']} profiled "
                 f"(e.g. {names}) — {comp['source']}.")
    uc = ev.get("user_complaints")
    if uc:
        L.append(f"- User reports in theme `{uc['theme']}`: {uc['reports_in_theme']} ({uc['negative']} negative). {uc['note']}")
        L += [f"  - [{x['feedback_id']}]({x['url']})" for x in uc.get("examples", [])[:3] if x.get("url")]
    for f in ev.get("failure_modes") or []:
        if f["user_reports"] or f["product_report_weight"]:
            L.append(f"- Failure mode `{f['id']}` ({f['name']}): {f['user_reports']} user reports, product-report weight {f['product_report_weight']}.")
    for x in (ev.get("research") or [])[:5]:
        L.append(f"- {x['type']} `{x['id']}`: {x['title']}" + (f" — {x['url']}" if x.get("url") else ""))
    for x in (ev.get("repo") or [])[:6]:
        if isinstance(x, dict) and x.get("capability"):
            L.append(f"- Repo: `{x['capability']}` — {x['label']}: " + ", ".join(f"`{q}`" for q in x["paths"][:5]))
    L += ["", f"### Components (commit {(p.get('commit_sha') or '')[:8]})"]
    L += [f"- `{c['component']}`: " + ", ".join(f"`{q}`" for q in c.get("paths", [])[:5]) for c in p["components"] or []] or ["- (none identified)"]
    L += ["", "### Approach", p.get("approach") or "—", "", "### Alternatives"]
    L += [f"- {a}" for a in p["alternatives"] or []] or ["- —"]
    if p["dependencies"]:
        L += ["", "### Dependencies", *[f"- {d.get('title') or d.get('flag') or d.get('id')}" for d in p["dependencies"]]]
    if p["risks"]:
        L += ["", "### Risks", *[f"- {r}" for r in p["risks"]]]
    L += ["", "### Acceptance criteria", *[f"- [ ] {a}" for a in p["acceptance_criteria"] or []]]
    L += ["", "### Success metrics"]
    for m in p["success_metrics"] or []:
        L.append(f"- **{m.get('metric')}**" + (f" on {', '.join(m['tasks'])}" if m.get("tasks") else "") + f": baseline {m.get('baseline')!s:.80}; target {m.get('target')}")
    L += ["", f"_Effort scale: {(p['effort'] or {}).get('scale', EFFORT_SCALE)}_",
          "", "_Draft generated by DODDY Intelligence OS from stored evidence. Not posted anywhere; review before filing._"]
    return "\n".join(L)
