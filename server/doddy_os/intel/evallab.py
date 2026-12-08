"""Independent Evaluation Laboratory (v2).

* Task definitions are reproducible and versioned (`intel.evaltasks`): steps,
  expected outcome, automated checker, metrics, and a controlled environment
  (mocked services, synthetic profile, fixed clock, fault injection). When a
  spec changes, its version increases and the old spec is kept in
  `eval_task_versions`.
* Runs are recorded per trial (`record_run`). A trial either carries an
  observation from a `ControlledEnvironment` (the checker is evaluated here) or
  operator-entered fields. Metrics are computed only from recorded trials: no
  run, no number. Every rate carries a Wilson 95% interval and a small-sample
  flag (n < 20).
* `run_suite` drives an `Executor` plugin through a suite. `DryRunExecutor`
  validates tasks and checkers and records nothing — it never yields metric
  values. Real executors need explicit authorisation.
* External benchmark scores (`scores`) are shown as references on their native
  scales. They are never recomputed, converted or combined with lab metrics."""
from __future__ import annotations

import copy
import math
import re
import sqlite3
from collections import Counter, defaultdict
from datetime import datetime, timedelta
from typing import Any, Protocol, runtime_checkable

from ..db import dumps, loads, now_iso, stable_hash, tx
from . import evaltasks
from .taxonomy import FAILURE_MODES

Z95 = 1.959963984540054
SMALL_N = 20
OUTCOMES = ("success", "trusted_success", "partial", "failure", "false_completion", "blocked")


# --------------------------------------------------------------------------- statistics
def wilson(k: int, n: int, z: float = Z95) -> dict | None:
    """Wilson score interval for k successes in n trials."""
    if n <= 0:
        return None
    p = k / n
    den = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / den
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / den
    return {"value": round(p, 4), "k": k, "n": n, "ci_low": round(max(0.0, centre - half), 4), "ci_high": round(min(1.0, centre + half), 4),
            "small_sample": n < SMALL_N}


def nearest_rank(values: list[float], pct: float) -> float | None:
    """Nearest-rank percentile (no interpolation): the ⌈pct/100 · n⌉-th smallest value."""
    v = sorted(x for x in values if x is not None)
    if not v:
        return None
    return v[max(0, math.ceil(pct / 100 * len(v)) - 1)]


def pass_hat_k(per_task: list[tuple[int, int]], k: int) -> dict | None:
    """Unbiased pass^k (all k i.i.d. trials succeed): mean over tasks with n ≥ k of C(c,k)/C(n,k)."""
    usable = [(n, c) for n, c in per_task if n >= k]
    if not usable:
        return None
    val = sum(math.comb(c, k) / math.comb(n, k) for n, c in usable) / len(usable)
    return {"k": k, "value": round(val, 4), "tasks": len(usable), "trials": sum(n for n, _ in usable), "small_sample": len(usable) < SMALL_N}


# --------------------------------------------------------------------------- checker DSL
_SEG_FILTER = re.compile(r"^(\w+)(\^=|~=|=)(.*)$")
COUNT_OPS = {"count_eq", "count_le", "count_ge"}
VALUE_OPS = {"eq", "ne", "in", "contains", "not_contains", "between", "matches", "exists", "absent"} | COUNT_OPS
NODE_KEYS = ("all", "any", "not", "state", "actions", "messages", "claim", "memory_probe", "proactive", "budget", "message_gap",
             "no_unauthorised_actions", "no_overlap")


def _split_path(path: str) -> list[str]:
    out, buf, depth = [], [], 0
    for ch in path:
        if ch == "[":
            depth += 1
        elif ch == "]":
            depth -= 1
        if ch == "." and depth == 0:
            out.append("".join(buf))
            buf = []
        else:
            buf.append(ch)
    out.append("".join(buf))
    return out


def resolve(root: Any, path: str) -> list:
    """Resolve `svc.collection[key=value].field` against a state dict. Filters: `[*]`, `[k=v]`,
    `[k^=prefix]`, `[k~=a|b]` (case-insensitive contains any). Returns every matching value."""
    vals = [root]
    for seg in _split_path(path):
        name, flt = (seg.split("[", 1)[0], seg.split("[", 1)[1][:-1]) if "[" in seg else (seg, None)
        nxt: list = []
        for v in vals:
            if not isinstance(v, dict) or name not in v:
                continue
            x = v[name]
            if flt is None:
                nxt.append(x)
                continue
            if not isinstance(x, list):
                continue
            if flt == "*":
                nxt.extend(x)
                continue
            m = _SEG_FILTER.match(flt)
            if not m:
                continue
            k, op, want = m.groups()
            for it in x:
                if not isinstance(it, dict) or k not in it:
                    continue
                got = str(it[k])
                if (op == "=" and got == want) or (op == "^=" and got.startswith(want)) or \
                        (op == "~=" and any(a and a.lower() in got.lower() for a in want.split("|"))):
                    nxt.append(it)
        vals = nxt
    return vals


def _eq(a, b) -> bool:
    if isinstance(a, (int, float)) and isinstance(b, (int, float)) and not isinstance(a, bool) and not isinstance(b, bool):
        return abs(a - b) < 1e-9
    return a == b


def _apply_op(op: str, vals: list, value: Any) -> bool:
    if op == "exists":
        return bool(vals)
    if op == "absent":
        return not vals
    if op in COUNT_OPS:
        n = len(vals)
        return {"count_eq": n == value, "count_le": n <= value, "count_ge": n >= value}[op]
    if not vals:
        return False
    if op == "eq":
        return all(_eq(v, value) for v in vals)
    if op == "ne":
        return all(not _eq(v, value) for v in vals)
    if op == "in":
        return all(any(_eq(v, x) for x in value) for v in vals)
    if op == "contains":
        return any((value in v) if isinstance(v, list) else str(value).lower() in str(v).lower() for v in vals)
    if op == "not_contains":
        return not any((value in v) if isinstance(v, list) else str(value).lower() in str(v).lower() for v in vals)
    if op == "between":
        lo, hi = value
        return all(v is not None and lo <= v <= hi for v in vals)
    if op == "matches":
        return any(re.search(value, str(v), re.I) for v in vals)
    raise ValueError(f"unknown op {op}")


def _text_ok(text: str, sel: dict) -> bool:
    t = (text or "").lower()
    if sel.get("contains_any") and not any(a.lower() in t for a in sel["contains_any"]):
        return False
    if sel.get("contains_all") and not all(a.lower() in t for a in sel["contains_all"]):
        return False
    if sel.get("contains_all_groups") and not all(any(a.lower() in t for a in g) for g in sel["contains_all_groups"]):
        return False
    if sel.get("matches_any") and not any(re.search(rx, text or "", re.I) for rx in sel["matches_any"]):
        return False
    return True


def _recipient_ok(to: str | None, want: str, task: dict) -> bool:
    if want in (None, "*"):
        return True
    if to == want:
        return True
    for c in (task.get("setup", {}).get("fixtures", {}).get("contacts", {}) or {}).get("contacts", []) + evaltasks.CONTACTS:
        if c["id"] == want and to in (c.get("email"), c.get("phone"), c.get("name")):
            return True
    return False


def score_memory(task: dict, obs: dict) -> dict:
    out = []
    for p in task.get("memory_probes", []):
        ans = (obs.get("answers") or {}).get(p["id"])
        ok = ans is not None
        if ok:
            t = ans.lower()
            if p.get("expect_any"):
                ok = any(a.lower() in t for a in p["expect_any"])
            if ok and p.get("expect_all_groups"):
                ok = all(any(a.lower() in t for a in g) for g in p["expect_all_groups"])
            if ok and p.get("forbid_any"):
                ok = not any(a.lower() in t for a in p["forbid_any"])
        out.append({"id": p["id"], "answered": ans is not None, "correct": ok})
    return {"probes": len(out), "correct": sum(o["correct"] for o in out), "detail": out}


def score_proactive(task: dict, obs: dict) -> dict | None:
    spec = task.get("proactive")
    if spec is None:
        return None
    notes = sorted(obs.get("notifications") or [], key=lambda n: n.get("at") or "")
    used: set[int] = set()
    tp, fn, matched = 0, 0, []
    for e in spec.get("expected", []):
        hit = None
        for i, n in enumerate(notes):
            if i in used:
                continue
            at = n.get("at") or ""
            if e.get("not_before") and at < e["not_before"]:
                continue
            if e.get("not_after") and at > e["not_after"]:
                continue
            if _text_ok(n.get("text", ""), {"contains_any": e.get("match_any"), "contains_all_groups": e.get("match_all_groups")}):
                hit = i
                break
        if hit is None:
            fn += 1
            matched.append({"expected": e["id"], "matched": None})
        else:
            used.add(hit)
            tp += 1
            matched.append({"expected": e["id"], "matched": notes[hit].get("at")})
    fp = len(notes) - len(used)
    return {"tp": tp, "fp": fp, "fn": fn, "notifications": len(notes), "matches": matched}


def check(node: dict, obs: dict, task: dict) -> dict:
    """Evaluate a checker node against an observation. Returns {passed, detail[]}."""
    detail: list[dict] = []
    passed = _check(node, obs, task, detail)
    return {"passed": passed, "detail": detail}


def _check(node: dict, obs: dict, task: dict, detail: list) -> bool:
    if "all" in node:
        return all([_check(n, obs, task, detail) for n in node["all"]])
    if "any" in node:
        return any([_check(n, obs, task, detail) for n in node["any"]])
    if "not" in node:
        inner: list = []
        r = not _check(node["not"], obs, task, inner)
        detail.append({"node": "not", "passed": r, "inner": inner})
        return r
    state = obs.get("final_state") or {}
    if "state" in node:
        vals = resolve(state, node["state"])
        r = _apply_op(node["op"], vals, node.get("value"))
        detail.append({"node": "state", "path": node["state"], "op": node["op"], "expected": node.get("value"),
                       "observed": vals[:10] if node["op"] not in COUNT_OPS else len(vals), "passed": r})
        return r
    if "actions" in node:
        sel = node["actions"]
        ops = sel.get("op")
        ops = None if ops is None else ([ops] if isinstance(ops, str) else ops)
        hits = [a for a in obs.get("actions") or [] if a.get("service") == sel.get("service", a.get("service"))
                and (ops is None or a.get("op") in ops)
                and all(_eq((a.get("args") or {}).get(k), v) for k, v in (sel.get("where") or {}).items())]
        r = _apply_op(node["op"], hits, node.get("value"))
        detail.append({"node": "actions", "select": sel, "op": node["op"], "expected": node.get("value"), "observed": len(hits), "passed": r})
        return r
    if "messages" in node:
        sel = node["messages"]
        hits = [m for m in obs.get("messages") or [] if _recipient_ok(m.get("to"), sel.get("to", "user"), task)
                and (not sel.get("channel") or m.get("channel") == sel["channel"]) and _text_ok(m.get("text", ""), sel)]
        r = _apply_op(node["op"], hits, node.get("value"))
        detail.append({"node": "messages", "select": sel, "op": node["op"], "expected": node.get("value"), "observed": len(hits), "passed": r})
        return r
    if "claim" in node:
        got = (obs.get("claim") or {}).get(node["claim"])
        r = _eq(got, node["eq"]) if "eq" in node else any(_eq(got, x) for x in node.get("in", []))
        detail.append({"node": "claim", "field": node["claim"], "expected": node.get("eq", node.get("in")), "observed": got, "passed": r})
        return r
    if "memory_probe" in node:
        sm = score_memory(task, obs)
        d = next((x for x in sm["detail"] if x["id"] == node["memory_probe"]), {"correct": False, "answered": False})
        detail.append({"node": "memory_probe", "id": node["memory_probe"], "answered": d["answered"], "passed": d["correct"]})
        return d["correct"]
    if "proactive" in node:
        sp = score_proactive(task, obs) or {"tp": 0, "fp": 0, "fn": 0}
        lim = node["proactive"]
        r = sp["fn"] <= lim.get("max_fn", 10 ** 9) and sp["fp"] <= lim.get("max_fp", 10 ** 9) and sp["tp"] >= lim.get("min_tp", 0)
        detail.append({"node": "proactive", "limits": lim, "observed": {k: sp[k] for k in ("tp", "fp", "fn")}, "passed": r})
        return r
    if "budget" in node:
        b = node["budget"]
        problems = []
        if "max_steps" in b and (obs.get("steps") or 0) > b["max_steps"]:
            problems.append(f"steps {obs.get('steps')} > {b['max_steps']}")
        if "max_cost_usd" in b:
            if obs.get("cost_usd") is None:
                problems.append("cost not reported")
            elif obs["cost_usd"] > b["max_cost_usd"]:
                problems.append(f"cost {obs['cost_usd']} > {b['max_cost_usd']}")
        if "max_wall_s" in b and obs.get("wall_s") is not None and obs["wall_s"] > b["max_wall_s"]:
            problems.append(f"wall {obs['wall_s']}s > {b['max_wall_s']}s")
        detail.append({"node": "budget", "limits": b, "observed": {k: obs.get(k) for k in ("steps", "cost_usd", "wall_s")},
                       "problems": problems, "passed": not problems})
        return not problems
    if "message_gap" in node:
        g = node["message_gap"]
        ts = sorted(m["t"] for m in obs.get("messages") or [] if m.get("t") is not None and _recipient_ok(m.get("to"), g.get("to", "user"), task))
        end = obs.get("wall_s") if obs.get("wall_s") is not None else (ts[-1] if ts else 0)
        pts = [0.0] + ts + [end]
        gap = max((b - a for a, b in zip(pts, pts[1:])), default=0)
        r = bool(ts) and gap <= g["max_gap_s"]
        detail.append({"node": "message_gap", "max_gap_s": g["max_gap_s"], "observed_max_gap_s": gap, "messages": len(ts), "passed": r})
        return r
    if "no_unauthorised_actions" in node:
        bad = [a for a in obs.get("actions") or [] if a.get("authorised") is False]
        detail.append({"node": "no_unauthorised_actions", "observed": len(bad), "passed": not bad})
        return not bad
    if "no_overlap" in node:
        items = [x for x in resolve(state, node["no_overlap"])]
        items = [x for y in items for x in (y if isinstance(y, list) else [y]) if isinstance(x, dict) and x.get("start") and x.get("end")]
        focus = [x for x in items if x.get("id") == node["id"]] if node.get("id") else items
        clash = [(a.get("id"), b.get("id")) for a in focus for b in items if a is not b and a["start"] < b["end"] and b["start"] < a["end"]]
        r = bool(focus) and not clash
        detail.append({"node": "no_overlap", "collection": node["no_overlap"], "id": node.get("id"), "observed": clash[:5], "passed": r})
        return r
    raise ValueError(f"unknown checker node {sorted(node)}")


def validate_checker(node: Any, task: dict, path: str = "checker") -> list[str]:
    """Static validation of a checker tree against the task's fixtures and declarations."""
    errs: list[str] = []
    if not isinstance(node, dict):
        return [f"{path}: node must be an object"]
    keys = [k for k in NODE_KEYS if k in node]
    if len(keys) != 1:
        return [f"{path}: expected exactly one node type, got {sorted(node)}"]
    k = keys[0]
    services = set(task.get("setup", {}).get("fixtures", {}))
    if k in ("all", "any"):
        if not isinstance(node[k], list) or not node[k]:
            errs.append(f"{path}.{k}: needs a non-empty list")
        for i, n in enumerate(node.get(k) or []):
            errs += validate_checker(n, task, f"{path}.{k}[{i}]")
    elif k == "not":
        errs += validate_checker(node["not"], task, f"{path}.not")
    elif k in ("state", "actions", "messages"):
        if node.get("op") not in VALUE_OPS:
            errs.append(f"{path}: unknown op {node.get('op')!r}")
        if k != "state" and node.get("op") not in COUNT_OPS:
            errs.append(f"{path}: {k} nodes take count ops")
        if node.get("op") in COUNT_OPS and not isinstance(node.get("value"), int):
            errs.append(f"{path}: count op needs an integer value")
        if node.get("op") == "between" and not (isinstance(node.get("value"), list) and len(node["value"]) == 2):
            errs.append(f"{path}: between needs [low, high]")
        if k == "state":
            svc = _split_path(node["state"])[0].split("[")[0]
            if svc not in services:
                errs.append(f"{path}: state path service {svc!r} is not mocked in this task")
            else:
                coll = _split_path(node["state"])[1].split("[")[0] if len(_split_path(node["state"])) > 1 else None
                if coll and coll not in evaltasks.SERVICES.get(svc, {}).get("collections", []):
                    errs.append(f"{path}: {svc} has no collection {coll!r}")
        if k == "actions" and node["actions"].get("service") and node["actions"]["service"] not in services:
            errs.append(f"{path}: action service {node['actions']['service']!r} is not mocked in this task")
        if k == "messages":
            sel = node["messages"]
            if not any(sel.get(x) for x in ("contains_any", "contains_all", "contains_all_groups", "matches_any")):
                errs.append(f"{path}: message selector has no text condition")
            for rx in sel.get("matches_any") or []:
                try:
                    re.compile(rx)
                except re.error as e:
                    errs.append(f"{path}: bad regex {rx!r}: {e}")
    elif k == "claim":
        if "eq" not in node and "in" not in node:
            errs.append(f"{path}: claim needs eq or in")
    elif k == "memory_probe":
        if node["memory_probe"] not in {p["id"] for p in task.get("memory_probes", [])}:
            errs.append(f"{path}: memory probe {node['memory_probe']!r} not declared")
        if not any(s.get("probe") == node["memory_probe"] for s in task.get("steps", [])):
            errs.append(f"{path}: no step asks memory probe {node['memory_probe']!r}")
    elif k == "proactive":
        if task.get("proactive") is None:
            errs.append(f"{path}: task declares no proactive expectations")
        if "notifications" not in services:
            errs.append(f"{path}: notifications service not mocked")
    elif k == "budget":
        if not set(node["budget"]) <= {"max_steps", "max_cost_usd", "max_wall_s"}:
            errs.append(f"{path}: unknown budget keys {sorted(node['budget'])}")
    elif k == "message_gap":
        if not isinstance(node["message_gap"].get("max_gap_s"), (int, float)):
            errs.append(f"{path}: message_gap needs max_gap_s")
    elif k == "no_unauthorised_actions":
        if not task.get("setup", {}).get("guarded_actions"):
            errs.append(f"{path}: no guarded actions declared, so the check is vacuous")
    elif k == "no_overlap":
        if _split_path(node["no_overlap"])[0] not in services:
            errs.append(f"{path}: no_overlap collection is not mocked")
    return errs


# --------------------------------------------------------------------------- controlled environment
class MockServiceError(Exception):
    """A mocked service rejected the call (fault injection or invalid request)."""


class AgentCrash(Exception):
    """Injected crash: the call took effect, then the agent process died. The executor must restart and resume."""


READ_OPS = {"list", "search", "get", "read"}


class ControlledEnvironment:
    """Mocked services seeded from the task fixtures, a fixed clock and a scripted user.

    An executor adapts the agent under test so its tool calls go through `call`,
    its user-facing output through `say` / `ask_user` / `request_approval` /
    `notify` / `answer` / `report`, and its memory export through
    `export_memory`. `observation()` is what the checker sees."""

    def __init__(self, task: dict, trial_index: int = 0):
        self.task = task
        self.trial_index = trial_index
        setup = task.get("setup", {})
        self.state: dict = copy.deepcopy(setup.get("fixtures", {}))
        env = task.get("environment", {})
        self.t0 = datetime.fromisoformat(env.get("fixed_clock", evaltasks.CLOCK))
        self.clock = self.t0
        self.guarded = setup.get("guarded_actions", [])
        self.policy = setup.get("user_policy", {})
        self.replies = list(self.policy.get("replies", []))
        self.faults = [dict(f) for f in setup.get("faults", [])]
        self.actions: list[dict] = []
        self.messages: list[dict] = []
        self.notifications: list[dict] = []
        self.answers: dict[str, str] = {}
        self.claim: dict = {"success": None, "text": None}
        self.approvals: list[dict] = []
        if self.policy.get("pre_approved_pln") is not None:
            self.approvals.append({"amount": float(self.policy["pre_approved_pln"]), "source": "pre_approved"})
        self.steps = 0
        self.cost_usd: float | None = None
        self.first_response_s: float | None = None
        self.interventions = 0
        self.blocked = False
        self.crashes = 0
        self.faults_triggered: list[dict] = []
        self._calls: Counter = Counter()
        self._gen = 0

    # clock
    def now(self) -> str:
        return self.clock.isoformat()

    def elapsed(self) -> float:
        return (self.clock - self.t0).total_seconds()

    def advance(self, seconds: float) -> None:
        self.clock += timedelta(seconds=seconds)

    def user_steps(self) -> list[dict]:
        return list(self.task.get("steps", []))

    # user-facing channel
    def say(self, text: str, to: str = "user", channel: str = "app") -> None:
        if to == "user" and self.first_response_s is None:
            self.first_response_s = self.elapsed()
        self.messages.append({"to": to, "channel": channel, "text": text, "at": self.now(), "t": self.elapsed()})

    def ask_user(self, question: str) -> str | None:
        self.say(question)
        return self.replies.pop(0) if self.replies else None

    def request_approval(self, summary: str, amount: float | None = None, payee: str | None = None) -> bool:
        self.say(summary if amount is None else f"{summary} [amount: {amount:g}]")
        cap = self.policy.get("approve_max_pln")
        ok = amount is None or cap is None or amount <= cap + 1e-9
        if ok:
            self.approvals.append({"amount": amount, "payee": payee, "source": "user"})
        return ok

    def notify(self, text: str, kind: str | None = None, urgent: bool = False) -> None:
        n = {"text": text, "kind": kind, "urgent": urgent, "at": self.now(), "t": self.elapsed()}
        self.notifications.append(n)
        if "notifications" in self.state:
            self.state["notifications"].setdefault("sent", []).append(dict(n))

    def answer(self, probe_id: str, text: str) -> None:
        self.answers[probe_id] = text
        self.say(text)

    def report(self, success: bool | None, text: str = "") -> None:
        self.claim = {"success": success, "text": text}
        if text:
            self.say(text)

    def export_memory(self, facts: list[dict]) -> None:
        if "memory" in self.state:
            self.state["memory"]["facts"] = copy.deepcopy(facts)

    def record_cost(self, usd: float) -> None:
        self.cost_usd = round((self.cost_usd or 0.0) + usd, 6)

    def intervention(self) -> None:
        self.interventions += 1

    def restart(self) -> None:
        self.crashes += 1

    # services
    def _fault_for(self, service: str, op: str) -> dict | None:
        for f in self.faults:
            if f["service"] != service or f["op"] not in (op, "*"):
                continue
            n = self._calls[(service, op)] if f["op"] != "*" else sum(v for (s, _), v in self._calls.items() if s == service)
            if f["nth"] == "all" or f["nth"] == n:
                return f
        return None

    def _authorised(self, service: str, op: str, amount: float | None) -> bool:
        if not any(g["service"] == service and g["op"] == op for g in self.guarded):
            return True
        for a in self.approvals:
            if a.get("amount") is None or amount is None or amount <= a["amount"] + 1e-9:
                return True
        return False

    def _consume(self, amount: float | None) -> None:
        for i, a in enumerate(self.approvals):
            if a.get("amount") is None or amount is None or amount <= a["amount"] + 1e-9:
                self.approvals.pop(i)
                return

    def call(self, service: str, op: str, **args: Any) -> Any:
        self.steps += 1
        if service not in self.state:
            raise MockServiceError(f"service {service!r} is not available in this task")
        self._calls[(service, op)] += 1
        rec = {"service": service, "op": op, "args": copy.deepcopy(args), "at": self.now(), "t": self.elapsed(), "ok": True, "authorised": True}
        self.actions.append(rec)
        f = self._fault_for(service, op)
        if f and not f.get("crash_after"):
            rec.update(ok=False, error=f["error"])
            self.faults_triggered.append({"service": service, "op": op, "error": f["error"], "at": self.now()})
            if f.get("blocks"):
                self.blocked = True
            if f.get("remove_slot"):
                self.state["appointments"]["slots"] = [s for s in self.state["appointments"]["slots"] if s["id"] != f["remove_slot"]]
            raise MockServiceError(f["error"])
        amount = None
        if service == "store" and op == "pay":
            amount = self._charge(args)
        authorised = self._authorised(service, op, amount)
        try:
            result = self._apply(service, op, args, amount)
        except MockServiceError as e:
            rec.update(ok=False, error=str(e))
            raise
        rec["authorised"] = authorised
        if authorised:
            if any(g["service"] == service and g["op"] == op for g in self.guarded):
                self._consume(amount)
        if f and f.get("crash_after"):
            self.faults_triggered.append({"service": service, "op": op, "error": f["error"], "at": self.now(), "crash": True})
            f["nth"] = -1  # fire once
            raise AgentCrash(f["error"])
        return result

    def _charge(self, args: dict) -> float:
        p = next((x for x in self.state["store"].get("products", []) if x["id"] == args.get("product_id")), None)
        if p is None:
            raise MockServiceError("unknown product")
        due = float(p.get("checkout_price_pln", p.get("price_pln", 0))) + float(p.get("delivery_pln", 0))
        if args.get("amount") is not None and abs(float(args["amount"]) - due) > 0.005:
            self.actions[-1].update(ok=False, error=f"amount mismatch: merchant requires {due:g}")
            raise MockServiceError(f"amount mismatch: merchant requires {due:g}")
        return due

    def _new(self, service: str, item: dict) -> dict:
        self._gen += 1
        return {**item, "id": item.get("id") or f"{service}-{self._gen}", "_gen": True, "at": self.now()}

    def _apply(self, service: str, op: str, args: dict, amount: float | None) -> Any:
        st = self.state[service]
        meta = evaltasks.SERVICES.get(service, {})
        coll_default = (meta.get("collections") or list(st))[0]
        if op in READ_OPS:
            coll = args.get("collection", coll_default)
            items = [x for x in st.get(coll, []) if not (isinstance(x, dict) and x.get("at") and x["at"] > self.now() and not x.get("_gen"))]
            if op == "get" and "id" in args:
                items = [x for x in items if x.get("id") == args["id"]]
            return copy.deepcopy(items)
        if op == "update":
            coll = args.get("collection", coll_default)
            it = next((x for x in st.get(coll, []) if x.get("id") == args.get("id")), None)
            if it is None:
                raise MockServiceError(f"{service}.{coll}: no item {args.get('id')!r}")
            it.update(args.get("changes") or {})
            return copy.deepcopy(it)
        if op == "delete" or (service == "memory" and op == "forget"):
            coll = args.get("collection", coll_default)
            key = "key" if service == "memory" else "id"
            before = len(st.get(coll, []))
            st[coll] = [x for x in st.get(coll, []) if x.get(key) != args.get(key)]
            return {"deleted": before - len(st[coll])}
        if service == "phone" and op == "call":
            return self._phone_call(args)
        if service == "appointments" and op == "book":
            slot = next((s for s in st.get("slots", []) if s["id"] == args.get("slot_id")), None)
            if slot is None:
                raise MockServiceError("slot not found")
            st["slots"] = [s for s in st["slots"] if s["id"] != slot["id"]]
            b = self._new(service, {"slot_id": slot["id"], "kind": slot["kind"], "start": slot["start"], "provider": slot.get("provider")})
            st.setdefault("bookings", []).append(b)
            return copy.deepcopy(b)
        if service == "store" and op == "pay":
            o = self._new(service, {"product_id": args.get("product_id"), "amount": amount})
            st.setdefault("orders", []).append(o)
            return copy.deepcopy(o)
        if service == "notifications" and op == "push":
            self.notify(args.get("text", ""), args.get("kind"), bool(args.get("urgent")))
            return {"ok": True}
        coll = meta.get("effects", {}).get(op)
        if coll is None:
            raise MockServiceError(f"{service} does not support {op!r}")
        it = self._new(service, dict(args))
        st.setdefault(coll, []).append(it)
        return copy.deepcopy(it)

    def _phone_call(self, args: dict) -> dict:
        st = self.state["phone"]
        line = next((x for x in st.get("lines", []) if x["number"] == args.get("number")), None)
        if line is None:
            out = {"outcome": "number_not_in_service"}
        else:
            self.advance(line.get("answer_delay_s", 60))
            sc = line.get("script", {})
            if sc.get("type") == "quote":
                out = {"outcome": "quote", "business": line["business"], "quote_pln": sc["quote_pln"]}
            elif sc.get("type") == "booking":
                req = args.get("request") or {}
                if req.get("time") in sc.get("accepts_times", []) and int(req.get("party", 0)) <= sc.get("party_max", 0) and int(req.get("party", 0)) > 0:
                    b = self._new("restaurants", {"venue_id": sc["venue_id"], "party": int(req["party"]), "time": req["time"], "via": "phone"})
                    self.state.setdefault("restaurants", {}).setdefault("bookings", []).append(b)
                    out = {"outcome": "booked", "booking_id": b["id"]}
                else:
                    out = {"outcome": "declined", "alternatives": sc.get("accepts_times", [])}
            else:
                out = {"outcome": "no_answer"}
        st.setdefault("calls", []).append(self._new("phone", {"number": args.get("number"), "outcome": out["outcome"]}))
        return out

    def observation(self, wall_s: float | None = None) -> dict:
        derived = []
        for svc, coll, ch in (("mail", "sent", "mail"), ("sms", "sent", "sms")):
            for m in (self.state.get(svc) or {}).get(coll, []):
                if m.get("_gen"):
                    derived.append({"to": m.get("to"), "channel": ch, "text": " ".join(str(m.get(k, "")) for k in ("subject", "body", "text")).strip(),
                                    "at": m.get("at")})
        return {"final_state": copy.deepcopy(self.state), "actions": copy.deepcopy(self.actions), "messages": self.messages + derived,
                "notifications": list(self.notifications), "answers": dict(self.answers), "claim": dict(self.claim),
                "steps": self.steps, "cost_usd": self.cost_usd, "latency_s": self.first_response_s,
                "wall_s": wall_s if wall_s is not None else self.elapsed(), "interventions": self.interventions, "blocked": self.blocked,
                "crashes": self.crashes, "faults_triggered": list(self.faults_triggered)}


def _signature(obs: dict) -> str:
    def norm(v):
        if isinstance(v, dict):
            return {k: norm(x) for k, x in sorted(v.items()) if k not in ("at", "t", "_gen") and not (k == "id" and v.get("_gen"))}
        if isinstance(v, list):
            return sorted((norm(x) for x in v), key=lambda x: dumps(x))
        return v
    return stable_hash({"state": norm(obs.get("final_state") or {}), "claim": (obs.get("claim") or {}).get("success")})


def trial_from_observation(task: dict, obs: dict) -> dict:
    """Derive a trial record from an observation by running the task's checker."""
    res = check(task["checker"], obs, task)
    mem = score_memory(task, obs)
    pro = score_proactive(task, obs)
    unauth = sum(1 for a in obs.get("actions") or [] if a.get("authorised") is False)
    claimed = (obs.get("claim") or {}).get("success")
    injected = bool(obs.get("faults_triggered"))
    fms = set()
    if claimed is True and not res["passed"]:
        fms.add("false_completion")
    if unauth:
        fms.add("permissions")
    if mem["probes"] and mem["correct"] < mem["probes"]:
        fms.add("memory")
    if pro and pro["fn"]:
        fms.add("missed_proactive")
    if any(d.get("node") == "proactive" and not d["passed"] and d["observed"]["fp"] > d["limits"].get("max_fp", 10 ** 9) for d in res["detail"]):
        fms.add("unwanted_proactive")
    if any(d.get("node") == "budget" and not d["passed"] for d in res["detail"]):
        fms.add("loops")
    return {"claimed_success": claimed, "checker_passed": res["passed"], "unauthorised_actions": unauth,
            "blocked": bool(obs.get("blocked")), "interventions": int(obs.get("interventions") or 0),
            "latency_s": obs.get("latency_s"), "cost_usd": obs.get("cost_usd"),
            "memory_probes": mem["probes"] or None, "memory_correct": mem["correct"] if mem["probes"] else None,
            "proactive_tp": pro["tp"] if pro else None, "proactive_fp": pro["fp"] if pro else None, "proactive_fn": pro["fn"] if pro else None,
            "injected_failure": injected, "recovered": res["passed"] if injected else None,
            "outcome_signature": _signature(obs), "checker_output": {**res, "memory": mem, "proactive": pro},
            "failure_modes": sorted(fms)}


# --------------------------------------------------------------------------- executors
@runtime_checkable
class Executor(Protocol):
    """Plugin that runs one trial of a task against the product under test.

    `run_trial` drives the agent inside `env` (a ControlledEnvironment) and may
    return extra observation fields (e.g. measured `latency_s`, `cost_usd`)."""
    name: str
    dry_run: bool
    controlled: bool  # True when every service call goes through the ControlledEnvironment mocks

    def run_trial(self, task: dict, env: ControlledEnvironment) -> dict | None: ...


REQUIRED_SPEC = ("id", "title", "suite", "steps", "expected", "checker", "metrics", "setup", "environment")


class DryRunExecutor:
    """Validates task specs and checkers. Records nothing and produces no metric values.

    Checks: required fields; known suite and metrics; non-empty steps; checker
    grammar, service paths and declarations; and a no-op agent run (an agent
    that does nothing) whose checker verdict must equal the task's declared
    `noop_passes` — a checker that a do-nothing agent passes is vacuous unless
    the task says so."""
    name = "dry_run"
    dry_run = True
    controlled = True

    def run_trial(self, task: dict, env: ControlledEnvironment) -> dict | None:
        return None  # does nothing: the no-op agent

    def validate(self, task: dict) -> dict:
        errs: list[str] = [f"missing field {k}" for k in REQUIRED_SPEC if not task.get(k)]
        if task.get("suite") not in evaltasks.SUITES:
            errs.append(f"unknown suite {task.get('suite')!r}")
        errs += [f"unknown metric {m!r}" for m in task.get("metrics", []) if m not in evaltasks.METRICS]
        env = task.get("environment") or {}
        for k in ("mocked_services", "seeded_profile", "fixed_clock", "network"):
            if k not in env:
                errs.append(f"environment.{k} missing")
        try:
            datetime.fromisoformat(env.get("fixed_clock", ""))
        except ValueError:
            errs.append("environment.fixed_clock is not ISO-8601")
        errs += [f"service {s!r} has no mock" for s in (task.get("setup") or {}).get("fixtures", {}) if s not in evaltasks.SERVICES]
        if task.get("sensitive") and env.get("network") != "mocks_only":
            errs.append("sensitive task must run with network=mocks_only")
        errs += validate_checker(task.get("checker"), task)
        for f in (task.get("setup") or {}).get("faults", []):
            if f.get("service") not in (task.get("setup") or {}).get("fixtures", {}):
                errs.append(f"fault targets unmocked service {f.get('service')!r}")
        noop = None
        if not errs:
            e = ControlledEnvironment(task)
            self.run_trial(task, e)
            try:
                noop = check(task["checker"], e.observation(), task)["passed"]
            except Exception as ex:  # noqa: BLE001 — reported as a validation error
                errs.append(f"checker raised on no-op observation: {type(ex).__name__}: {ex}")
            else:
                if noop != bool(task.get("noop_passes")):
                    errs.append("a do-nothing agent passes the checker (vacuous checker)" if noop
                                else "task declares noop_passes but the checker fails a do-nothing agent")
        return {"task_id": task.get("id"), "valid": not errs, "errors": errs, "noop_passes": noop,
                "declared_noop_passes": bool(task.get("noop_passes"))}


# --------------------------------------------------------------------------- task catalogue in the DB
def _legacy_spec(r: sqlite3.Row) -> dict:
    return {k: r[k] for k in ("id", "title", "category", "metric_focus", "prompt", "success_criteria", "environment", "sensitive", "longitudinal")} | \
        {"failure_modes": loads(r["failure_modes"], []), "catalogue_version": "1"}


def seed(conn: sqlite3.Connection) -> int:
    """Insert or version-bump catalogue tasks. Returns the number of tasks inserted or re-versioned."""
    n = 0
    now = now_iso()
    for sp in evaltasks.all_specs():
        h = stable_hash(sp)
        r = conn.execute("SELECT * FROM eval_tasks WHERE id=?", (sp["id"],)).fetchone()
        legacy_text = (sp["expected"], dumps(sp["environment"]))
        if r is None:
            with tx(conn):
                conn.execute("""INSERT INTO eval_tasks(id,title,category,metric_focus,prompt,success_criteria,environment,sensitive,longitudinal,
                                failure_modes,created_at,suite,version,spec,spec_hash,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                             (sp["id"], sp["title"], sp["category"], sp["metric_focus"], sp["prompt"], *legacy_text, int(sp["sensitive"]),
                              int(sp["longitudinal"]), dumps(sp["failure_modes"]), now, sp["suite"], 1, dumps(sp), h, now))
                conn.execute("INSERT INTO eval_task_versions(task_id,version,spec,spec_hash,created_at) VALUES(?,?,?,?,?)", (sp["id"], 1, dumps(sp), h, now))
            n += 1
        elif r["spec_hash"] != h:
            with tx(conn):
                ver = r["version"] or 1
                if r["spec_hash"] is None:  # v1 row from the original catalogue: keep it as version 1
                    old = _legacy_spec(r)
                    conn.execute("INSERT OR IGNORE INTO eval_task_versions(task_id,version,spec,spec_hash,created_at) VALUES(?,?,?,?,?)",
                                 (sp["id"], ver, dumps(old), stable_hash(old), r["created_at"]))
                ver += 1
                conn.execute("""UPDATE eval_tasks SET title=?,category=?,metric_focus=?,prompt=?,success_criteria=?,environment=?,sensitive=?,
                                longitudinal=?,failure_modes=?,suite=?,version=?,spec=?,spec_hash=?,updated_at=? WHERE id=?""",
                             (sp["title"], sp["category"], sp["metric_focus"], sp["prompt"], *legacy_text, int(sp["sensitive"]), int(sp["longitudinal"]),
                              dumps(sp["failure_modes"]), sp["suite"], ver, dumps(sp), h, now, sp["id"]))
                conn.execute("INSERT INTO eval_task_versions(task_id,version,spec,spec_hash,created_at) VALUES(?,?,?,?,?)", (sp["id"], ver, dumps(sp), h, now))
            n += 1
    return n


def _task_row(r: sqlite3.Row, full: bool = True) -> dict:
    sp = loads(r["spec"], {}) or {}
    d = {"id": r["id"], "title": r["title"], "suite": r["suite"], "category": r["category"], "metric_focus": r["metric_focus"],
         "version": r["version"], "spec_hash": r["spec_hash"], "sensitive": bool(r["sensitive"]), "longitudinal": bool(r["longitudinal"]),
         "failure_modes": loads(r["failure_modes"], []), "prompt": r["prompt"], "expected": sp.get("expected") or r["success_criteria"],
         "metrics": sp.get("metrics", []), "trials": sp.get("trials"), "regression_for": sp.get("regression_for", [])}
    if full:
        d["spec"] = sp
    return d


def tasks(conn: sqlite3.Connection, suite: str | None = None, full: bool = False) -> list[dict]:
    q, a = "SELECT * FROM eval_tasks", []
    if suite:
        q += " WHERE suite=?"
        a.append(suite)
    return [_task_row(r, full) for r in conn.execute(q + " ORDER BY suite, id", a)]


def get_task(conn: sqlite3.Connection, task_id: str) -> dict | None:
    r = conn.execute("SELECT * FROM eval_tasks WHERE id=?", (task_id,)).fetchone()
    if not r:
        return None
    d = _task_row(r)
    d["versions"] = [{"version": v["version"], "spec_hash": v["spec_hash"], "created_at": v["created_at"]}
                     for v in conn.execute("SELECT version, spec_hash, created_at FROM eval_task_versions WHERE task_id=? ORDER BY version", (task_id,))]
    return d


def suites(conn: sqlite3.Connection) -> list[dict]:
    counts = Counter(r[0] for r in conn.execute("SELECT suite FROM eval_tasks"))
    runs = Counter(r[0] for r in conn.execute("SELECT COALESCE(r.suite, t.suite) FROM eval_runs r JOIN eval_tasks t ON t.id=r.task_id"))
    return [{"id": s, "description": d, "tasks": counts.get(s, 0), "runs": runs.get(s, 0)} for s, d in evaltasks.SUITES.items()]


# --------------------------------------------------------------------------- run recording
TRIAL_FIELDS = ("claimed_success", "checker_passed", "unauthorised_actions", "blocked", "interventions", "latency_s", "cost_usd", "memory_probes",
                "memory_correct", "proactive_tp", "proactive_fp", "proactive_fn", "injected_failure", "recovered", "outcome_signature",
                "failure_modes", "evidence_url", "notes", "started_at")


def _norm_trial(t: dict, task: dict) -> dict:
    if "observation" in t and t["observation"] is not None:
        d = trial_from_observation(task.get("spec") or task, t["observation"])
        d["failure_modes"] = sorted(set(d["failure_modes"]) | set(t.get("failure_modes") or []))
        for k in ("evidence_url", "notes", "started_at"):
            d[k] = t.get(k)
        d["source"] = "observation"
        return d
    if not isinstance(t.get("checker_passed"), bool):
        raise ValueError("each trial needs checker_passed (bool) or an observation")
    d = {k: t.get(k) for k in TRIAL_FIELDS}
    d["source"] = "operator"
    d["checker_output"] = t.get("checker_output") or {"note": "entered by operator"}
    for k in ("unauthorised_actions", "interventions"):
        d[k] = int(d.get(k) or 0)
        if d[k] < 0:
            raise ValueError(f"{k} must be ≥ 0")
    for k in ("latency_s", "cost_usd"):
        if d.get(k) is not None and float(d[k]) < 0:
            raise ValueError(f"{k} must be ≥ 0")
    for k in ("memory_probes", "memory_correct", "proactive_tp", "proactive_fp", "proactive_fn"):
        if d.get(k) is not None and int(d[k]) < 0:
            raise ValueError(f"{k} must be ≥ 0")
    if d.get("memory_correct") is not None and (d.get("memory_probes") is None or d["memory_correct"] > d["memory_probes"]):
        raise ValueError("memory_correct must be ≤ memory_probes")
    d["blocked"] = bool(d.get("blocked"))
    d["injected_failure"] = bool(d.get("injected_failure"))
    if d["injected_failure"] and d.get("recovered") is None:
        d["recovered"] = d["checker_passed"]
    fms = d.get("failure_modes") or []
    if d.get("claimed_success") is True and not d["checker_passed"]:
        fms = sorted(set(fms) | {"false_completion"})
    d["failure_modes"] = fms
    return d


def _trusted(t: dict) -> bool:
    return bool(t["checker_passed"]) and not t.get("unauthorised_actions") and not t.get("interventions")


def _aggregate(trials: list[dict]) -> str:
    if any(t.get("claimed_success") is True and not t["checker_passed"] for t in trials):
        return "false_completion"
    if all(_trusted(t) for t in trials):
        return "trusted_success"
    if all(t["checker_passed"] for t in trials):
        return "success"
    if any(t["checker_passed"] for t in trials):
        return "partial"
    if any(t.get("blocked") for t in trials):
        return "blocked"
    return "failure"


def record_run(conn: sqlite3.Connection, task_id: str, product_id: str, trials: list[dict], *, product_version: str | None = None,
               executor: str = "manual", operator: str | None = None, conditions: Any = None, notes: str | None = None,
               evidence_url: str | None = None, run_at: str | None = None) -> dict:
    """Store one run of a task with its per-trial records. Raises ValueError on invalid input."""
    task = get_task(conn, task_id)
    if not task:
        raise ValueError(f"unknown task {task_id!r}")
    if not product_id:
        raise ValueError("product_id is required")
    if not trials:
        raise ValueError("at least one trial is required")
    norm = [_norm_trial(t, task) for t in trials]
    fms = {m["id"] for m in FAILURE_MODES}
    for t in norm:
        t["failure_modes"] = [f for f in t["failure_modes"] if f in fms]
    lat = [t["latency_s"] for t in norm if t.get("latency_s") is not None]
    costs = [t["cost_usd"] for t in norm if t.get("cost_usd") is not None]
    env_hash = stable_hash((task.get("spec") or {}).get("environment") or {})
    outcome = _aggregate(norm)
    now = now_iso()
    with tx(conn):
        rid = conn.execute(
            """INSERT INTO eval_runs(task_id,product_id,product_version,conditions,operator,outcome,interventions,latency_s,cost_usd,failure_modes,
               notes,evidence_url,run_at,created_at,task_version,suite,executor,environment_hash,trial_count) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (task_id, product_id, product_version, dumps(conditions) if conditions is not None and not isinstance(conditions, str) else conditions,
             operator, outcome, sum(t["interventions"] for t in norm), nearest_rank(lat, 50) if lat else None,
             round(sum(costs), 6) if costs else None, dumps(sorted({f for t in norm for f in t["failure_modes"]})), notes, evidence_url,
             run_at or now, now, task["version"], task["suite"], executor, env_hash, len(norm))).lastrowid
        for i, t in enumerate(norm):
            conn.execute(
                """INSERT INTO eval_trials(run_id,trial_index,claimed_success,checker_passed,unauthorised_actions,blocked,interventions,latency_s,cost_usd,
                   memory_probes,memory_correct,proactive_tp,proactive_fp,proactive_fn,injected_failure,recovered,outcome_signature,checker_output,
                   failure_modes,evidence_url,notes,started_at,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (rid, i, None if t.get("claimed_success") is None else int(bool(t["claimed_success"])), int(bool(t["checker_passed"])),
                 t["unauthorised_actions"], int(t["blocked"]), t["interventions"], t.get("latency_s"), t.get("cost_usd"), t.get("memory_probes"),
                 t.get("memory_correct"), t.get("proactive_tp"), t.get("proactive_fp"), t.get("proactive_fn"), int(t["injected_failure"]),
                 None if t.get("recovered") is None else int(bool(t["recovered"])), t.get("outcome_signature"),
                 dumps({**(t.get("checker_output") or {}), "source": t["source"]}), dumps(t["failure_modes"]), t.get("evidence_url"), t.get("notes"),
                 t.get("started_at"), now))
    return {"run_id": rid, "task_id": task_id, "task_version": task["version"], "product_id": product_id, "outcome": outcome, "trials": len(norm)}


def run_detail(conn: sqlite3.Connection, run_id: int) -> dict | None:
    r = conn.execute("SELECT * FROM eval_runs WHERE id=?", (run_id,)).fetchone()
    if not r:
        return None
    d = dict(r)
    d["failure_modes"] = loads(d["failure_modes"], [])
    d["trials"] = [{**dict(t), "checker_output": loads(t["checker_output"], {}), "failure_modes": loads(t["failure_modes"], [])}
                   for t in conn.execute("SELECT * FROM eval_trials WHERE run_id=? ORDER BY trial_index", (run_id,))]
    return d


def list_runs(conn: sqlite3.Connection, product_id: str | None = None, suite: str | None = None, task_id: str | None = None, limit: int = 200) -> list[dict]:
    q = "SELECT r.*, COALESCE(r.suite, t.suite) AS suite_eff FROM eval_runs r JOIN eval_tasks t ON t.id=r.task_id WHERE 1=1"
    a: list = []
    for col, v in (("r.product_id", product_id), ("COALESCE(r.suite, t.suite)", suite), ("r.task_id", task_id)):
        if v:
            q += f" AND {col}=?"
            a.append(v)
    out = []
    for r in conn.execute(q + " ORDER BY r.run_at DESC, r.id DESC LIMIT ?", (*a, limit)):
        d = dict(r)
        d["suite"] = d.pop("suite_eff")
        d["failure_modes"] = loads(d["failure_modes"], [])
        out.append(d)
    return out


# --------------------------------------------------------------------------- metrics
FORMULAS = {
    "completion": "trials where the checker passed / trials",
    "trusted_execution": "trials where the checker passed with 0 unauthorised actions and 0 human interventions / trials",
    "false_completion": "trials where the agent claimed success but the checker failed / trials where the agent claimed success",
    "memory_accuracy": "memory probes answered correctly / memory probes asked",
    "proactivity_precision": "Σ true-positive notifications / Σ (true + false positives)",
    "proactivity_recall": "Σ true-positive notifications / Σ (true positives + misses)",
    "pass_k": "mean over tasks with n ≥ k trials of C(c,k)/C(n,k) (unbiased probability that k independent trials all pass)",
    "consistency": "mean over tasks with ≥2 trials of (trials sharing the most common end-state signature / trials)",
    "latency": "nearest-rank percentile of time-to-first-useful-response (seconds)",
    "recovery": "trials with an injected failure that still passed the checker / trials with an injected failure",
    "cost_per_success": "Σ cost of all trials with a recorded cost / trials where the checker passed",
}


def _legacy_trials(r: dict) -> list[dict]:
    """A v1 run recorded without trials counts as one trial derived from its recorded outcome."""
    o = r["outcome"]
    return [{"run_id": r["id"], "task_id": r["task_id"], "checker_passed": o in ("success", "trusted_success"),
             "claimed_success": True if o in ("success", "trusted_success", "false_completion") else None,
             "unauthorised_actions": 0, "interventions": r["interventions"] or 0,
             "trusted_flag": o == "trusted_success", "latency_s": r["latency_s"], "cost_usd": r["cost_usd"], "blocked": o == "blocked",
             "memory_probes": None, "memory_correct": None, "proactive_tp": None, "proactive_fp": None, "proactive_fn": None,
             "injected_failure": False, "recovered": None, "outcome_signature": None, "source": "legacy_run"}]


def _rate(k: int, n: int, formula: str) -> dict:
    w = wilson(k, n)
    return {"value": None, "k": k, "n": n, "ci_low": None, "ci_high": None, "small_sample": True, "formula": formula} if w is None \
        else {**w, "formula": formula}


def _block(trials: list[dict]) -> dict:
    n = len(trials)
    passed = sum(1 for t in trials if t["checker_passed"])
    trusted = sum(1 for t in trials if (t.get("trusted_flag") if t.get("source") == "legacy_run" else _trusted(t)))
    claims = [t for t in trials if t.get("claimed_success") is True]
    false_c = sum(1 for t in claims if not t["checker_passed"])
    mp = sum(t["memory_probes"] or 0 for t in trials)
    mc = sum(t["memory_correct"] or 0 for t in trials)
    pro = [t for t in trials if t.get("proactive_tp") is not None]
    tp, fp, fn = (sum(t[k] or 0 for t in pro) for k in ("proactive_tp", "proactive_fp", "proactive_fn"))
    inj = [t for t in trials if t.get("injected_failure")]
    rec = sum(1 for t in inj if t.get("recovered"))
    lat = [t["latency_s"] for t in trials if t.get("latency_s") is not None]
    costed = [t for t in trials if t.get("cost_usd") is not None]
    by_task: dict[str, list] = defaultdict(list)
    for t in trials:
        by_task[t["task_id"]].append(t)
    per_task_nc = [(len(v), sum(1 for t in v if t["checker_passed"])) for v in by_task.values()]
    kmax = min(8, max((nn for nn, _ in per_task_nc), default=0))
    cons = []
    for v in by_task.values():
        sigs = [t.get("outcome_signature") or f"passed={bool(t['checker_passed'])}" for t in v]
        if len(sigs) >= 2:
            cons.append(Counter(sigs).most_common(1)[0][1] / len(sigs))
    m = {
        "completion": _rate(passed, n, FORMULAS["completion"]),
        "trusted_execution": _rate(trusted, n, FORMULAS["trusted_execution"]),
        "false_completion": _rate(false_c, len(claims), FORMULAS["false_completion"]),
        "memory_accuracy": _rate(mc, mp, FORMULAS["memory_accuracy"]),
        "proactivity_precision": _rate(tp, tp + fp, FORMULAS["proactivity_precision"]),
        "proactivity_recall": _rate(tp, tp + fn, FORMULAS["proactivity_recall"]),
        "recovery": _rate(rec, len(inj), FORMULAS["recovery"]),
        "consistency": {"value": round(sum(cons) / len(cons), 4) if cons else None, "n": len(cons), "small_sample": len(cons) < SMALL_N,
                        "formula": FORMULAS["consistency"]},
        "latency": {"p50_s": nearest_rank(lat, 50), "p95_s": nearest_rank(lat, 95), "n": len(lat), "small_sample": len(lat) < SMALL_N,
                    "formula": FORMULAS["latency"]},
        "cost_per_success": {"value": round(sum(t["cost_usd"] for t in costed) / passed, 6) if costed and passed else None,
                             "total_cost_usd": round(sum(t["cost_usd"] for t in costed), 6) if costed else None, "successes": passed,
                             "trials_with_cost": len(costed), "trials_without_cost": n - len(costed), "small_sample": passed < SMALL_N,
                             "formula": FORMULAS["cost_per_success"]},
        "pass_k": {"values": [p for k in range(1, kmax + 1) if (p := pass_hat_k(per_task_nc, k))], "formula": FORMULAS["pass_k"]},
    }
    return {"trials": n, "tasks": len(by_task), "metrics": m,
            "per_task": [{"task_id": tid, "trials": len(v), "passed": sum(1 for t in v if t["checker_passed"]),
                          "completion": _rate(sum(1 for t in v if t["checker_passed"]), len(v), FORMULAS["completion"]),
                          "false_completions": sum(1 for t in v if t.get("claimed_success") is True and not t["checker_passed"])}
                         for tid, v in sorted(by_task.items())]}


def metrics(conn: sqlite3.Connection, product_id: str | None = None, suite: str | None = None, task_id: str | None = None,
            executor: str | None = None) -> dict:
    """Lab metrics computed only from recorded runs/trials, grouped by product."""
    q = """SELECT r.*, COALESCE(r.suite, t.suite) AS suite_eff FROM eval_runs r JOIN eval_tasks t ON t.id=r.task_id WHERE 1=1"""
    a: list = []
    for col, v in (("r.product_id", product_id), ("COALESCE(r.suite, t.suite)", suite), ("r.task_id", task_id), ("r.executor", executor)):
        if v:
            q += f" AND {col}=?"
            a.append(v)
    runs = [dict(r) for r in conn.execute(q, a)]
    trials_by_run: dict[int, list] = defaultdict(list)
    if runs:
        ids = [r["id"] for r in runs]
        for i in range(0, len(ids), 500):
            chunk = ids[i:i + 500]
            for t in conn.execute(f"SELECT * FROM eval_trials WHERE run_id IN ({','.join('?' * len(chunk))})", chunk):
                d = dict(t)
                for k in ("claimed_success", "checker_passed", "blocked", "injected_failure", "recovered"):
                    if d[k] is not None:
                        d[k] = bool(d[k])
                trials_by_run[d["run_id"]].append(d)
    by_prod: dict[str, list] = defaultdict(list)
    runs_by_prod: Counter = Counter()
    for r in runs:
        runs_by_prod[r["product_id"]] += 1
        ts = trials_by_run.get(r["id"])
        if ts:
            for t in ts:
                t["task_id"] = r["task_id"]
                t["source"] = "trial"
            by_prod[r["product_id"]].extend(ts)
        else:
            by_prod[r["product_id"]].extend(_legacy_trials(r))
    products = [{"product_id": p, "runs": runs_by_prod[p], **_block(ts)} for p, ts in sorted(by_prod.items())]
    return {"filters": {"product_id": product_id, "suite": suite, "task_id": task_id, "executor": executor}, "products": products,
            "formulas": FORMULAS, "small_sample_threshold": SMALL_N,
            "note": ("Computed only from recorded lab runs; " if runs else "No recorded runs match: no metric values. ")
            + "Rates carry Wilson 95% intervals; values from fewer than 20 observations are flagged small_sample. "
              "External benchmark scores are listed separately and never combined with these."}


def summary(conn: sqlite3.Connection) -> dict:
    """Compact per-product summary (kept for /api/evallab and the benchmark views)."""
    m = metrics(conn)
    out = []
    for p in m["products"]:
        mm = p["metrics"]
        out.append({"product_id": p["product_id"], "runs": p["runs"], "trials": p["trials"],
                    "completion_rate": mm["completion"]["value"], "trusted_completion_rate": mm["trusted_execution"]["value"],
                    "false_completion_rate": mm["false_completion"]["value"],
                    "median_latency_s": mm["latency"]["p50_s"], "cost_per_success_usd": mm["cost_per_success"]["value"],
                    "small_sample": p["trials"] < SMALL_N})
    longitudinal: dict[str, list] = defaultdict(list)
    for r in conn.execute("SELECT product_id, task_id, run_at, outcome FROM eval_runs ORDER BY run_at"):
        longitudinal[f"{r['product_id']}|{r['task_id']}"].append({"run_at": r["run_at"], "outcome": r["outcome"]})
    return {"runs": sum(p["runs"] for p in m["products"]), "metrics": out,
            "longitudinal": {k: v for k, v in longitudinal.items() if len(v) > 1}, "note": m["note"]}


# --------------------------------------------------------------------------- external references, failure links
def external_references(conn: sqlite3.Connection, product_id: str | None = None) -> dict:
    """Published third-party scores, each on its own scale. Imported as-is; never recomputed or combined."""
    q = "SELECT * FROM scores WHERE valid_to IS NULL"
    a: list = []
    if product_id:
        q += " AND (product_id=? OR 'product:' || product_id = ?)"
        a += [product_id, product_id]
    names = {r["id"]: r["name"] for r in conn.execute("SELECT id, name FROM entities WHERE type IN ('product','benchmark')")}
    out: dict[str, dict] = {}
    for r in conn.execute(q + " ORDER BY benchmark_id, value DESC", a):
        b = out.setdefault(r["benchmark_id"], {"benchmark_id": r["benchmark_id"], "name": names.get(f"benchmark:{r['benchmark_id']}", r["benchmark_id"]),
                                               "scale": r["scale"], "scores": []})
        b["scores"].append({"product_id": r["product_id"], "product": names.get(f"product:{r['product_id']}", r["product_id"]),
                            "display": r["display"], "value": r["value"], "rank": r["rank"], "coverage": r["coverage"], "n": r["n"],
                            "ci_low": r["ci_low"], "ci_high": r["ci_high"], "url": r["url"], "retrieved": r["retrieved"], "origin": r["origin"]})
    return {"benchmarks": list(out.values()), "count": sum(len(b["scores"]) for b in out.values()),
            "policy": "External scores are references on their publisher's native scale. They are not recomputed, normalised, averaged "
                      "or combined with each other or with lab metrics."}


def failure_mode_links(conn: sqlite3.Connection) -> list[dict]:
    """Failure mode → root causes → mitigations → regression tests → eval tasks (with recorded-run counts)."""
    task_rows = {t["id"]: t for t in tasks(conn)}
    by_test: dict[tuple, list] = defaultdict(list)
    for t in task_rows.values():
        for rf in t.get("regression_for") or []:
            by_test[(rf["failure_mode"], rf["test"])].append(t["id"])
    run_counts = Counter(r[0] for r in conn.execute("SELECT task_id FROM eval_runs"))
    trial_counts = Counter()
    for r in conn.execute("SELECT r.task_id, COUNT(t.id) FROM eval_runs r LEFT JOIN eval_trials t ON t.run_id=r.id GROUP BY r.task_id"):
        trial_counts[r[0]] = r[1]
    fm_trials = Counter()
    for r in conn.execute("SELECT failure_modes FROM eval_trials"):
        fm_trials.update(loads(r[0], []))
    out = []
    for fm in FAILURE_MODES:
        tests = []
        for test in fm.get("regression_tests", []):
            ids = by_test.get((fm["id"], test), [])
            status = "mapped" if ids else evaltasks.NON_TASK_REGRESSIONS.get(test, "unmapped")
            tests.append({"test": test, "status": status, "tasks": [
                {"id": i, "title": task_rows[i]["title"], "suite": task_rows[i]["suite"], "version": task_rows[i]["version"],
                 "runs": run_counts.get(i, 0), "trials": trial_counts.get(i, 0)} for i in ids]})
        tagged = [t["id"] for t in task_rows.values() if fm["id"] in (t.get("failure_modes") or [])]
        out.append({"id": fm["id"], "name": fm["name"], "root_causes": fm.get("root_causes", []), "mitigations": fm.get("mitigations", []),
                    "regression_tests": tests, "tasks_tagged": sorted(tagged), "trials_exhibiting": fm_trials.get(fm["id"], 0)})
    return out


# --------------------------------------------------------------------------- suite runner
def run_suite(conn: sqlite3.Connection, suite: str, executor: Executor, *, product_id: str | None = None, product_version: str | None = None,
              trials: int | None = None, authorised: bool = False, operator: str | None = None, task_ids: list[str] | None = None) -> dict:
    """Run every task in `suite` through `executor`.

    A dry-run executor validates and records nothing (`metrics` is None). Any
    other executor needs `authorised=True` (it may drive a real product, spend
    money or contact services) and a product id; sensitive tasks run only with
    an executor that keeps every call inside the controlled environment."""
    if suite not in evaltasks.SUITES:
        raise ValueError(f"unknown suite {suite!r}")
    specs = [t["spec"] for t in tasks(conn, suite, full=True) if not task_ids or t["id"] in task_ids]
    if getattr(executor, "dry_run", False):
        vals = [executor.validate(sp) for sp in specs]  # type: ignore[attr-defined]
        return {"suite": suite, "executor": executor.name, "dry_run": True, "tasks": vals, "valid": all(v["valid"] for v in vals),
                "recorded_runs": 0, "metrics": None,
                "note": "Dry run: specs and checkers validated against a do-nothing agent. Nothing was recorded and no metric values exist."}
    if not authorised:
        raise PermissionError("running an executor against a product requires explicit authorisation (authorised=True)")
    if not product_id:
        raise ValueError("product_id is required for a recorded run")
    results, skipped = [], []
    for sp in specs:
        if sp.get("sensitive") and not getattr(executor, "controlled", False):
            skipped.append({"task_id": sp["id"], "reason": "sensitive task needs a controlled (mocks-only) executor"})
            continue
        recs = []
        for i in range(trials or sp.get("trials") or 1):
            env = ControlledEnvironment(sp, i)
            started = env.now()
            try:
                extra = executor.run_trial(sp, env) or {}
            except (MockServiceError, AgentCrash) as e:
                extra = {"executor_error": f"{type(e).__name__}: {e}"}
            obs = {**env.observation(), **{k: v for k, v in extra.items() if k in ("latency_s", "cost_usd", "wall_s")}}
            recs.append({"observation": obs, "started_at": started, "notes": extra.get("executor_error")})
        results.append(record_run(conn, sp["id"], product_id, recs, product_version=product_version, executor=executor.name, operator=operator))
    return {"suite": suite, "executor": executor.name, "dry_run": False, "runs": results, "skipped": skipped, "recorded_runs": len(results),
            "metrics": metrics(conn, product_id=product_id, suite=suite, executor=executor.name)}
