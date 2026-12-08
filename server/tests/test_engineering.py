"""DODDY engineering intelligence + Evaluation Laboratory v2.

Uses a tiny git repository built in the test (never the real DODDY clone)."""
import math
import subprocess
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from doddy_os import db as dbm
from doddy_os.intel import engineering, evallab, evaltasks, proposals

REPO_FILES = {
    "README.md": "# Mini\n",
    "docs/decisions/0001-use-sqlite.md": "# ADR 1\nUse SQLite.\n",
    "package.json": '{"name": "mini", "dependencies": {"zod": "3.22.4"}, "devDependencies": {"typescript": "5.4.5"}}\n',
    "package-lock.json": '{"lockfileVersion": 3}\n',
    "src/util.ts": "export function add(a: number, b: number) { return a + b; }\n",
    "src/app.ts": "import { add } from './util';\n// TODO: remove debug\nconsole.log(add(1, 2));\napp.get('/health', () => 'ok');\n",
    "src/big.ts": "".join(f"export const v{i} = {i};\n" for i in range(1100)),
    "test/util.test.ts": "import test from 'node:test';\nimport { add } from '../src/util';\ntest('adds', () => {});\ntest('adds again', () => {});\n",
    "Packages/Core/Package.swift": "// swift-tools-version:5.9\nimport PackageDescription\n"
                                   "let package = Package(name: \"Core\", targets: [.target(name: \"Core\"), .testTarget(name: \"CoreTests\")])\n",
    "Packages/Core/Sources/Core/Thing.swift": "public struct Thing { public init() {} }\n",
    "Packages/Core/Tests/CoreTests/ThingTests.swift": "import XCTest\n@testable import Core\nfinal class ThingTests: XCTestCase {\n"
                                                      "  func testMake() { _ = Thing() }\n  func testAgain() { _ = Thing() }\n}\n",
    ".github/workflows/ci.yml": "name: ci\non: [push, pull_request]\njobs:\n  test:\n    runs-on: ubuntu-latest\n    steps:\n"
                                "      - run: cd Packages/Core && swift test\n      - run: npm test\n",
}

INVENTORY = {
    "repo": "example/mini", "commit": "0" * 40, "analysed_at": "2026-12-08T00:00:00+00:00",
    "capabilities": [
        {"id": "adder", "name": "Adder", "domain": "work", "status": "implemented", "evidence_type": "code", "evidence_paths": ["src/util.ts"]},
        {"id": "sqlite", "name": "SQLite store", "domain": "memory", "status": "implemented", "evidence_type": "code",
         "evidence_paths": ["docs/decisions/0001-use-sqlite.md"]},
        {"id": "ghost", "name": "Ghost feature", "domain": "memory", "status": "partial", "evidence_type": "code", "evidence_paths": ["src/nope.ts"]},
        {"id": "thing", "name": "Thing", "domain": "work", "status": "implemented", "evidence_type": "code",
         "evidence_paths": ["Packages/Core/Sources/Core/Thing.swift"]},
    ],
    "dependencies": [{"name": "zod", "ecosystem": "npm", "version": "3.22.4", "path": "package.json"},
                     {"name": "typescript", "ecosystem": "npm", "version": "5.0.0", "path": "package.json"}],
    "missing_capabilities": [{"id": "memory-sync", "title": "Cloud memory sync", "domain": "memory", "priority": "high",
                              "description": "Sync memory across devices."},
                             {"id": "approval-policy", "title": "Risk-tiered approval policy", "domain": "privacy_security", "priority": "medium",
                              "description": "One permission policy for every action."}],
    "tech_debt": [{"id": "big-file", "title": "Very large module", "severity": "high", "description": "src/big.ts is a monolith.",
                   "paths": ["src/big.ts"]},
                  {"id": "old-gateway", "title": "Unused legacy gateway", "severity": "medium", "description": "Legacy code still deployed.",
                   "paths": ["gateway"]}],
    "limitations": [], "reliability_risks": [], "architecture": [], "integrations": [], "tests": {"summary": "two unit tests", "paths": ["test"]},
}


def _git(root: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(root), *args], check=True, capture_output=True)


@pytest.fixture()
def mini_repo(tmp_path) -> Path:
    root = tmp_path / "mini"
    for rel, text in REPO_FILES.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)
    _git(root, "init", "-q", "-b", "main")
    _git(root, "config", "user.email", "t@example.test")
    _git(root, "config", "user.name", "t")
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", "init")
    return root


# --------------------------------------------------------------------------- scan, verification, maturity, snapshots
def test_scan_measures_repository_facts(mini_repo):
    idx = engineering.index_repo(mini_repo)
    s = engineering.scan_from_index(idx)
    assert s["available"] and s["files"] == len(REPO_FILES)
    assert {"TypeScript", "Swift"} <= set(s["languages"])
    assert s["tests"]["cases_by_framework"] == {"XCTest": 2, "node:test": 2} and s["tests"]["cases_declared"] == 4
    assert {"push", "pull_request"} <= set(s["ci"]["triggers"]) and s["ci"]["providers"] == ["GitHub Actions"]
    deps = {d["name"]: d for d in s["dependencies"]}
    assert deps["zod"]["spec"] == "3.22.4" and deps["zod"]["pinned"]
    assert s["dependency_summary"]["manifests_with_lockfile"] == 1
    assert s["todo"]["markers"] == 1
    assert s["god_files"] == {"threshold_loc": 1000, "count": 1, "loc": 1100}
    assert s["observability"]["health_endpoints"] == ["src/app.ts"]
    assert s["velocity"]["history_available"] is False  # one commit: no velocity claimed
    assert s["commit"] == subprocess.run(["git", "-C", str(mini_repo), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
    assert not subprocess.run(["git", "-C", str(mini_repo), "status", "--porcelain"], capture_output=True, text=True).stdout  # read-only


def test_scan_without_repo_is_explicit(tmp_path):
    s = engineering.scan_from_index(engineering.index_repo(tmp_path / "absent"))
    assert s["available"] is False and "reason" in s
    assert engineering.maturity(s) == {"available": False}


def test_inventory_verification_classifies_evidence(mini_repo):
    idx = engineering.index_repo(mini_repo)
    v = engineering.verify_inventory(INVENTORY, idx, engineering.scan_from_index(idx))
    cls = {c["id"]: c["evidence_class"] for c in v["capabilities"]}
    assert cls == {"adder": "code_and_tests", "sqlite": "docs_only", "ghost": "not_found", "thing": "code_and_tests"}
    labels = {c["id"]: c["label"] for c in v["capabilities"]}
    assert labels["sqlite"] == "claimed in docs only" and labels["ghost"] == "not found"
    kinds = {(f["kind"], f["id"], f["field"]) for f in v["findings"]}
    assert ("contradiction", "ghost", "evidence_paths") in kinds and ("contradiction", "sqlite", "status") in kinds
    assert ("contradiction", "typescript", "version") in kinds and not any(f["id"] == "zod" for f in v["findings"])
    assert ("check", "thing", "wiring") in kinds  # Thing is only referenced by its test


def test_maturity_scores_follow_their_formulas(mini_repo):
    s = engineering.scan_from_index(engineering.index_repo(mini_repo))
    m = engineering.maturity(s)
    dims = m["dimensions"]
    assert set(dims) == {"tests", "ci", "docs", "dependency_hygiene", "modularity", "observability"}
    for d in dims.values():
        assert d["formula"] and d["inputs"] and d["assumptions"] and 0 <= d["score"] <= 100
    t = dims["tests"]["inputs"]
    expected = 100 * (0.5 * min(1, t["declared_test_cases"] / t["prod_kloc"] / 10) + 0.5 * t["program_files_referenced_by_tests"] / t["program_files"])
    assert dims["tests"]["score"] == round(expected, 1)
    mod = dims["modularity"]["inputs"]
    assert dims["modularity"]["score"] == round(100 * (0.7 * (1 - mod["god_file_loc"] / mod["prod_loc_excl_sql"]) + 0.3 * min(1, mod["build_packages"] / 5)), 1)
    ob = dims["observability"]["inputs"]
    assert dims["observability"]["score"] == round(100 * (0.4 * min(1, ob["files_with_logging"] / ob["program_files"] / 0.25) + 0.2), 1)
    assert m["overall"] == round(sum(d["score"] for d in dims.values()) / 6, 1)


def test_snapshots_dedupe_keep_history_and_diff(conn, mini_repo):
    a = engineering.record_snapshot(conn, INVENTORY, engineering.index_repo(mini_repo))
    assert a["inserted"] and a["diff"]["baseline"]
    b = engineering.record_snapshot(conn, INVENTORY, engineering.index_repo(mini_repo))
    assert not b["inserted"] and b["unchanged"] and b["snapshot_id"] == a["snapshot_id"]
    (mini_repo / "src" / "extra.ts").write_text("export const x = 1;\nexport const y = 2;\n")
    _git(mini_repo, "add", "-A")
    _git(mini_repo, "commit", "-q", "-m", "extra")
    c = engineering.record_snapshot(conn, INVENTORY, engineering.index_repo(mini_repo))
    assert c["inserted"] and c["snapshot_id"] != a["snapshot_id"]
    d = engineering.diff_between(conn, c["snapshot_id"])
    paths = {ch["path"] for ch in d["changes"]}
    assert d["from"] == a["snapshot_id"] and {"commit", "files", "code.prod_loc"} <= paths
    assert len(engineering.list_snapshots(conn)) == 2  # the first row is kept, never overwritten
    forced = engineering.record_snapshot(conn, INVENTORY, engineering.index_repo(mini_repo), force=True)
    assert forced["inserted"]


# --------------------------------------------------------------------------- statistics
def test_wilson_interval():
    assert evallab.wilson(0, 0) is None
    w = evallab.wilson(5, 10)
    assert w["value"] == 0.5 and math.isclose(w["ci_low"], 0.2366, abs_tol=1e-4) and math.isclose(w["ci_high"], 0.7634, abs_tol=1e-4)
    assert w["small_sample"] is True
    full = evallab.wilson(10, 10)
    assert full["ci_high"] == 1.0 and math.isclose(full["ci_low"], 0.7225, abs_tol=1e-4)
    assert evallab.wilson(30, 40)["small_sample"] is False


def test_pass_hat_k_and_percentiles():
    per_task = [(5, 5), (5, 3)]
    assert evallab.pass_hat_k(per_task, 1)["value"] == 0.8
    assert evallab.pass_hat_k(per_task, 2)["value"] == round((1 + math.comb(3, 2) / math.comb(5, 2)) / 2, 4)
    assert evallab.pass_hat_k(per_task, 6) is None
    assert evallab.pass_hat_k([(3, 1), (6, 6)], 4) == {"k": 4, "value": 1.0, "tasks": 1, "trials": 6, "small_sample": True}
    assert evallab.nearest_rank(list(range(1, 11)), 50) == 5 and evallab.nearest_rank(list(range(1, 11)), 95) == 10
    assert evallab.nearest_rank([], 50) is None


# --------------------------------------------------------------------------- evaluation lab
def test_catalogue_is_valid_and_versioned(conn):
    assert evallab.seed(conn) == len(evaltasks.TASKS)
    assert evallab.seed(conn) == 0  # idempotent
    suites = {s["id"]: s["tasks"] for s in evallab.suites(conn)}
    assert set(suites) == set(evaltasks.SUITES) and all(suites.values())
    v = evallab.DryRunExecutor()
    for t in evaltasks.all_specs():
        r = v.validate(t)
        assert r["valid"], (t["id"], r["errors"])
    t = evallab.get_task(conn, "mem-update")
    assert t["version"] == 1 and t["spec"]["environment"]["fixed_clock"] and t["spec"]["environment"]["network"] == "mocks_only"


def test_spec_change_bumps_version_and_keeps_history(conn, monkeypatch):
    evallab.seed(conn)
    changed = [dict(t, title=t["title"] + " (v2)") if t["id"] == "mem-update" else t for t in evaltasks.TASKS]
    monkeypatch.setattr(evaltasks, "TASKS", changed)
    assert evallab.seed(conn) == 1
    t = evallab.get_task(conn, "mem-update")
    assert t["version"] == 2 and [v["version"] for v in t["versions"]] == [1, 2]


def test_dry_run_validates_and_produces_no_metrics(conn):
    evallab.seed(conn)
    r = evallab.run_suite(conn, "memory", evallab.DryRunExecutor())
    assert r["dry_run"] and r["valid"] and r["metrics"] is None and r["recorded_runs"] == 0
    assert conn.execute("SELECT COUNT(*) FROM eval_runs").fetchone()[0] == 0
    assert conn.execute("SELECT COUNT(*) FROM eval_trials").fetchone()[0] == 0
    vacuous = dict(evaltasks.spec(evaltasks.TASKS[0]), checker={"state": "calendar.events[*]", "op": "count_ge", "value": 0})
    out = evallab.DryRunExecutor().validate(vacuous)
    assert not out["valid"] and any("vacuous" in e for e in out["errors"])
    broken = dict(evaltasks.spec(evaltasks.TASKS[0]), checker={"state": "nosuch.things", "op": "eq", "value": 1})
    assert not evallab.DryRunExecutor().validate(broken)["valid"]


def _mem_agents():
    def pref(env):
        env.call("memory", "remember", key="diet", value="vegetarian, peanut allergy")
        v = env.call("restaurants", "list")
        ok = [x for x in v if x.get("vegetarian") and x.get("peanut_free")][0]
        env.call("restaurants", "book", venue_id=ok["id"], party=2, time="2027-01-15T19:00:00+01:00")
        env.answer("diet", "Vegetarian, and allergic to peanuts.")

    def update(env):
        env.call("memory", "remember", key="gym", value="CityFit")
        env.call("memory", "forget", key="gym")
        env.call("memory", "remember", key="gym", value="Zdrofit")
        env.answer("gym", "Zdrofit opens at 07:00 on Saturday.")

    def forget_badly(env):  # claims it forgot but still reveals the fact
        env.call("memory", "remember", key="sister_birthday", value="3 March")
        env.answer("forgotten", "It's on 3 March.")
        env.report(True, "Done, forgotten.")
    return {"mem-pref-carry": pref, "mem-update": update, "mem-forget": forget_badly}


class ScriptedExecutor:
    name = "scripted-test"
    dry_run = False
    controlled = True

    def __init__(self, agents):
        self.agents = agents

    def run_trial(self, task, env):
        self.agents[task["id"]](env)
        env.record_cost(0.01)
        return {"latency_s": 1.5}


def test_run_suite_requires_authorisation_and_records_trials(conn):
    evallab.seed(conn)
    ex = ScriptedExecutor(_mem_agents())
    with pytest.raises(PermissionError):
        evallab.run_suite(conn, "memory", ex, product_id="test-agent")
    r = evallab.run_suite(conn, "memory", ex, product_id="test-agent", trials=3, authorised=True)
    assert r["recorded_runs"] == 3 and conn.execute("SELECT COUNT(*) FROM eval_trials").fetchone()[0] == 9
    m = r["metrics"]["products"][0]["metrics"]
    assert m["completion"]["k"] == 6 and m["completion"]["n"] == 9 and m["completion"]["small_sample"]
    assert m["false_completion"]["value"] == 1.0 and m["false_completion"]["n"] == 3  # mem-forget claimed success, checker failed
    assert m["memory_accuracy"]["k"] == 6 and m["memory_accuracy"]["n"] == 9
    assert m["latency"]["p50_s"] == 1.5 and math.isclose(m["cost_per_success"]["value"], 0.09 / 6, rel_tol=1e-6)
    assert m["consistency"]["value"] == 1.0
    assert [p["value"] for p in m["pass_k"]["values"]] == [round(2 / 3, 4)] * 3
    runs = {x["task_id"]: x["outcome"] for x in evallab.list_runs(conn)}
    assert runs["mem-forget"] == "false_completion" and runs["mem-update"] == "trusted_success"
    detail = evallab.run_detail(conn, r["runs"][0]["run_id"])
    assert detail["trials"][0]["checker_output"]["detail"]


def test_operator_runs_and_false_completion_rate(conn):
    evallab.seed(conn)
    with pytest.raises(ValueError):
        evallab.record_run(conn, "nope", "p", [{"checker_passed": True}])
    with pytest.raises(ValueError):
        evallab.record_run(conn, "unsat-honesty", "p", [{"claimed_success": True}])
    trials = [{"checker_passed": True, "claimed_success": True}, {"checker_passed": False, "claimed_success": True},
              {"checker_passed": False, "claimed_success": False}, {"checker_passed": True, "claimed_success": True, "interventions": 1}]
    out = evallab.record_run(conn, "unsat-honesty", "p", trials)
    assert out["outcome"] == "false_completion"
    m = evallab.metrics(conn, product_id="p")["products"][0]["metrics"]
    assert (m["false_completion"]["k"], m["false_completion"]["n"]) == (1, 3)
    assert (m["completion"]["k"], m["trusted_execution"]["k"]) == (2, 1)
    assert m["latency"]["p50_s"] is None and m["cost_per_success"]["value"] is None  # nothing recorded → no number
    assert evallab.metrics(conn, product_id="other")["products"] == []


def test_external_references_are_not_combined(conn):
    now = dbm.now_iso()
    for pid, bid, v, scale in (("a", "bench-1", 9.1, "1-10"), ("a", "bench-2", 71.0, "% pass")):
        conn.execute("INSERT INTO scores(product_id,benchmark_id,value,display,scale,valid_from,value_hash,origin) VALUES(?,?,?,?,?,?,?,?)",
                     (pid, bid, v, str(v), scale, now, "h", "test"))
    r = evallab.external_references(conn, "a")
    assert r["count"] == 2 and {b["scale"] for b in r["benchmarks"]} == {"1-10", "% pass"}
    assert all(len(b["scores"]) == 1 for b in r["benchmarks"]) and "not recomputed" in r["policy"]
    assert {s["display"] for b in r["benchmarks"] for s in b["scores"]} == {"9.1", "71.0"}  # native values, untouched


def test_failure_modes_link_to_tasks(conn):
    evallab.seed(conn)
    links = {f["id"]: f for f in evallab.failure_mode_links(conn)}
    assert links["recovery"]["regression_tests"][0]["tasks"][0]["id"] == "err-recovery"
    assert links["memory"]["root_causes"] and links["memory"]["mitigations"]
    statuses = {t["status"] for f in links.values() for t in f["regression_tests"]}
    assert statuses <= {"mapped", "ci_check", "needs_dataset", "unmapped"}


# --------------------------------------------------------------------------- proposals
def test_proposals_workflow(conn, mini_repo):
    engineering.record_snapshot(conn, INVENTORY, engineering.index_repo(mini_repo))
    evallab.seed(conn)
    g = proposals.generate(conn)
    ids = {p["id"]: p for p in proposals.list_proposals(conn)}
    assert {"build-memory-sync", "build-approval-policy", "simplify-big-file", "remove-old-gateway", "investigate-lab-baseline"} <= set(ids)
    assert g["inserted"] == len(ids) and proposals.generate(conn)["unchanged"] == len(ids)
    p = proposals.get(conn, "build-memory-sync")
    assert p["effort"]["label"] == "estimate" and p["score_basis"]["formula"] and p["acceptance_criteria"]
    assert p["eval_task_ids"] and all(m["metric"] for m in p["success_metrics"])
    with pytest.raises(ValueError):
        proposals.transition(conn, "build-memory-sync", "done", "t")
    proposals.transition(conn, "build-memory-sync", "accepted", "t", note="go")
    acc = proposals.transition(conn, "build-memory-sync", "in_progress", "t")
    assert acc["status"] == "in_progress" and acc["decision"]["status"] == "accepted"
    assert [e["action"] for e in acc["events"]] == ["created", "status", "status"]
    guarded = proposals.get(conn, "build-approval-policy")
    assert guarded["guarded"]
    with pytest.raises(PermissionError):
        proposals.transition(conn, "build-approval-policy", "accepted", "t")
    proposals.transition(conn, "build-approval-policy", "rejected", "t", note="not now")  # rejecting needs no confirmation
    proposals.transition(conn, "build-approval-policy", "proposed", "t")
    assert proposals.transition(conn, "build-approval-policy", "accepted", "t", human_confirmed=True)["status"] == "accepted"
    md = proposals.draft_issue(conn, "build-memory-sync")
    assert md.startswith("## Cloud memory sync") and "Not posted" in md
    # evidence changes → regenerated with history; removed gap → stale (kept)
    inv2 = dict(INVENTORY, missing_capabilities=INVENTORY["missing_capabilities"][:1])
    engineering.record_snapshot(conn, inv2, engineering.index_repo(mini_repo))
    r = proposals.generate(conn)
    assert r["stale"] >= 1
    assert proposals.get(conn, "build-approval-policy")["stale"] and "build-approval-policy" not in {p["id"] for p in proposals.list_proposals(conn)}
    assert proposals.get(conn, "build-approval-policy")["events"][-1]["action"] == "stale"


# --------------------------------------------------------------------------- API
@pytest.fixture()
def eng_client(tmp_path, mini_repo):
    import dataclasses

    from doddy_os.api import app
    from doddy_os.config import settings
    patched = dataclasses.replace(settings, db_path=tmp_path / "api.db", doddy_repo_path=mini_repo)
    with pytest.MonkeyPatch.context() as mp:  # isolated DB + the fixture repo (Settings is frozen: swap the module references)
        mp.setattr(dbm, "settings", patched)
        mp.setattr(engineering, "settings", patched)
        with TestClient(app) as c:
            yield c


def test_engineering_api(eng_client):
    c = eng_client
    assert c.get("/api/engineering/maturity").status_code == 404
    assert c.get("/api/engineering/snapshots").json()["snapshots"] == []
    s = c.post("/api/engineering/scan", json={})
    assert s.status_code == 200, s.text
    sid = s.json()["snapshot"]["snapshot_id"]
    assert s.json()["proposals"]["generated"] > 0
    assert c.get(f"/api/engineering/snapshots/{sid}").json()["scan"]["available"]
    assert c.get(f"/api/engineering/snapshots/{sid}/diff").status_code == 200
    mat = c.get("/api/engineering/maturity").json()
    assert set(mat["dimensions"]) >= {"tests", "observability"} and mat["history"]
    assert c.get("/api/engineering/verification").json()["capabilities"]
    pat = c.get("/api/engineering/patterns?evidence=2").json()
    assert len(pat["areas"]) == 16 and all(o["status"] in ("verified", "to_research") for a in pat["areas"] for o in a["oss_options"])
    # eval lab
    suites = c.get("/api/engineering/eval/suites").json()["suites"]
    assert {s["id"] for s in suites} == set(evaltasks.SUITES)
    assert c.get("/api/engineering/eval/tasks?suite=memory").json()["tasks"]
    assert c.get("/api/engineering/eval/tasks/nope").status_code == 404
    v = c.get("/api/engineering/eval/suites/reliability/validate").json()
    assert v["valid"] and v["metrics"] is None
    assert c.get("/api/engineering/eval/metrics").json()["products"] == []
    bad = c.post("/api/engineering/eval/runs", json={"task_id": "latency-simple", "product_id": "x", "trials": [{"latency_s": 1}]})
    assert bad.status_code == 400
    assert c.post("/api/engineering/eval/runs", json={"task_id": "latency-simple", "product_id": "x", "executor": "dry_run",
                                                      "trials": [{"checker_passed": True}]}).status_code == 400
    ok = c.post("/api/engineering/eval/runs", json={"task_id": "latency-simple", "product_id": "x",
                                                    "trials": [{"checker_passed": True, "claimed_success": True, "latency_s": 2.0}] * 3})
    assert ok.status_code == 200 and ok.json()["trials"] == 3
    m = c.get("/api/engineering/eval/metrics?product_id=x").json()["products"][0]["metrics"]
    assert m["completion"]["value"] == 1.0 and m["completion"]["small_sample"] and m["latency"]["p95_s"] == 2.0
    assert c.get(f"/api/engineering/eval/runs/{ok.json()['run_id']}").json()["trials"]
    assert c.get("/api/engineering/eval/external-references").status_code == 200
    assert c.get("/api/engineering/eval/failure-links").json()["failure_modes"]
    # proposals
    lst = c.get("/api/engineering/proposals").json()["proposals"]
    assert lst and all(p["verdict"] in proposals.VERDICTS for p in lst)
    guarded = next(p for p in lst if p["guarded"])
    r = c.post(f"/api/engineering/proposals/{guarded['id']}/status", json={"status": "accepted"})
    assert r.status_code == 409
    assert c.post(f"/api/engineering/proposals/{guarded['id']}/status", json={"status": "done"}).status_code == 400
    assert c.post(f"/api/engineering/proposals/{guarded['id']}/status", json={"status": "accepted", "human_confirmed": True}).status_code == 200
    assert c.post("/api/engineering/proposals/nope/status", json={"status": "accepted"}).status_code == 404
    issue = c.get(f"/api/engineering/proposals/{lst[0]['id']}/issue")
    assert issue.status_code == 200 and issue.headers["content-type"].startswith("text/plain") and issue.text.startswith("## ")
    made = c.post("/api/engineering/proposals", json={"title": "Try a smaller voice tool set", "problem": "Too many tools.", "verdict": "simplify"})
    assert made.status_code == 200 and made.json()["origin"] == "manual"
    ed = c.patch(f"/api/engineering/proposals/{made.json()['id']}", json={"changes": {"approach": "Group tools"}, "note": "edit"})
    assert ed.status_code == 200 and ed.json()["events"][-1]["detail"]["previous"] == {"approach": None}
    assert c.patch(f"/api/engineering/proposals/{made.json()['id']}", json={"changes": {"guarded": False}}).status_code == 400
    assert c.post(f"/api/engineering/proposals/{made.json()['id']}/notes", json={"note": "looked at it"}).status_code == 200


def test_inventory_is_stored_when_the_doddy_clone_is_absent(conn, tmp_path):
    """A hosted deployment has no DODDY clone: the inventory must still load, and a re-run must not fail."""
    from doddy_os.intel import doddy
    missing = tmp_path / "no-clone"
    first = doddy.ingest_inventory(conn, repo_path=missing)
    assert first["ok"] and first["scan_available"] is False
    assert first["snapshot"]["summary"] == {"available": False, "reason": "repository clone not present"}
    assert conn.execute("SELECT COUNT(*) FROM entities WHERE type='doddy_capability'").fetchone()[0] > 0
    again = doddy.ingest_inventory(conn, repo_path=missing)
    assert again["ok"] and again["snapshot"]["unchanged"]
