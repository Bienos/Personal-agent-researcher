"""Living DODDY repository analysis (read-only).

`index_repo` reads a local clone without modifying it: tracked files come from
`git ls-files`, history from `git log`, nothing is fetched, built or executed.
From that index:

* `scan_from_index`   – deterministic facts: components/modules, languages and
                        LOC, manifests and dependencies, test files/cases by
                        framework, CI config, commit velocity, TODO density,
                        feature flags, observability hooks.
* `verify_inventory`  – checks every analyst inventory claim against the code:
                        each capability gets the file paths and reference hits
                        that prove it (or is marked docs-only / not found), and
                        contradictions with the inventory are listed.
* `maturity`          – engineering scorecard; every dimension is computed from
                        measured facts with its formula, inputs and assumptions.
* `record_snapshot`   – stores the scan as a `doddy_snapshots` row (a new row
                        whenever the content fingerprint changes) and the diff
                        against the previous snapshot.

Counts are static (declared tests, lines on disk); nothing here claims tests
pass or features work at runtime."""
from __future__ import annotations

import json
import math
import os
import posixpath
import re
import sqlite3
import subprocess
import time
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from ..config import settings
from ..db import dumps, loads, now_iso, stable_hash, tx

SCANNER_VERSION = "2.0"

EXT_LANG = {
    ".swift": "Swift", ".ts": "TypeScript", ".tsx": "TypeScript", ".mts": "TypeScript", ".cts": "TypeScript",
    ".js": "JavaScript", ".mjs": "JavaScript", ".cjs": "JavaScript", ".jsx": "JavaScript", ".py": "Python",
    ".sql": "SQL", ".sh": "Shell", ".bash": "Shell", ".zsh": "Shell", ".kt": "Kotlin", ".kts": "Kotlin", ".java": "Java",
    ".go": "Go", ".rs": "Rust", ".rb": "Ruby", ".m": "Objective-C", ".mm": "Objective-C", ".h": "C/C++ header",
    ".c": "C", ".cc": "C++", ".cpp": "C++", ".html": "HTML", ".css": "CSS", ".scss": "CSS", ".md": "Markdown",
    ".json": "JSON", ".yml": "YAML", ".yaml": "YAML",
}
CODE_LANGS = {"Swift", "TypeScript", "JavaScript", "Python", "SQL", "Shell", "Kotlin", "Java", "Go", "Rust", "Ruby",
              "Objective-C", "C", "C++", "C/C++ header"}
# languages whose files can carry logging / import references (SQL and Shell excluded)
PROGRAM_LANGS = {"Swift", "TypeScript", "JavaScript", "Python", "Kotlin", "Java", "Go", "Rust", "Ruby", "Objective-C"}
SKIP_DIRS = {".git", "node_modules", "Pods", ".build", "build", "dist", "DerivedData", "Carthage", "vendor", ".venv", "__pycache__"}
MAX_READ_BYTES = 1_500_000

MANIFESTS = {"package.json": "node_package", "Package.swift": "swift_package", "pyproject.toml": "python_package",
             "setup.py": "python_package", "Cargo.toml": "rust_crate", "go.mod": "go_module", "build.gradle": "gradle_project",
             "build.gradle.kts": "gradle_project", "Podfile": "cocoapods"}
LOCKFILES = {"package-lock.json", "yarn.lock", "pnpm-lock.yaml", "Package.resolved", "uv.lock", "poetry.lock", "Cargo.lock",
             "go.sum", "Podfile.lock"}
REQUIREMENTS_RE = re.compile(r"(^|/)[\w.-]*requirements[\w.-]*\.txt$")
READ_NAMES = {"Package.resolved", "Podfile", "Makefile", "Jenkinsfile", "pyproject.toml", "Cargo.toml", "go.mod", "Procfile", "fly.toml"}
SWIFT_DECL_RE = re.compile(r"^\s*(?:(?:public|internal|private|fileprivate|open|final|@\w+(?:\([^)]*\))?)\s+)*"
                           r"(?:class|struct|enum|protocol|actor|typealias)\s+([A-Z][A-Za-z0-9_]*)", re.M)

TEST_DIR_RE = re.compile(r"(^|/)(tests?|__tests__|e2e|specs?|[A-Za-z0-9]*Tests|[A-Za-z0-9]*UITests)(/|$)")
TEST_NAME_RE = re.compile(r"(\.test\.|\.spec\.|Tests?\.swift$|^test_[\w-]*\.py$|_test\.(py|go)$)")
# (framework, languages, file-detection regex, test-case regex)
FRAMEWORKS = [
    ("XCTest", {"Swift"}, re.compile(r"^\s*(@testable\s+)?import\s+XCTest\b", re.M),
     re.compile(r"^\s*(?:@\w+(?:\([^)]*\))?\s+)*(?:override\s+)?func\s+test\w*\s*\(", re.M)),
    ("Swift Testing", {"Swift"}, re.compile(r"^\s*import\s+Testing\b", re.M), re.compile(r"^\s*@Test\b", re.M)),
    ("Playwright", {"TypeScript", "JavaScript"}, re.compile(r"""from\s+["']@playwright/test["']"""),
     re.compile(r"^\s*test(?:\.only|\.skip|\.fixme)?\s*\(", re.M)),
    ("node:test", {"TypeScript", "JavaScript"}, re.compile(r"""["']node:test["']"""),
     re.compile(r"^\s*(?:t\.)?(?:test|it)(?:\.only|\.skip|\.todo)?\s*\(", re.M)),
    ("Vitest", {"TypeScript", "JavaScript"}, re.compile(r"""from\s+["']vitest["']"""),
     re.compile(r"^\s*(?:test|it)(?:\.only|\.skip|\.todo|\.each\([^)]*\))?\s*\(", re.M)),
    ("Jest", {"TypeScript", "JavaScript"}, re.compile(r"""from\s+["']@jest/globals["']"""),
     re.compile(r"^\s*(?:test|it)(?:\.only|\.skip)?\s*\(", re.M)),
    ("pytest", {"Python"}, re.compile(r"^\s*(?:import pytest|from pytest|def test_)", re.M),
     re.compile(r"^\s*(?:async\s+)?def\s+test_\w*\s*\(", re.M)),
]
GENERIC_TEST_RE = re.compile(r"^\s*(?:test|it)\s*\(", re.M)

TODO_RE = re.compile(r"\b(TODO|FIXME|HACK)\b|\bXXX\b(?=\s*[:(])")
IDENT_RE = re.compile(r"\b[A-Za-z_][A-Za-z0-9_]{3,}\b")
IMPORT_RE = re.compile(r"""(?:import|export)\s[^'";]*?from\s*["']([^"']+)["']|import\s*\(\s*["']([^"']+)["']\s*\)|"""
                       r"""require\(\s*["']([^"']+)["']\s*\)|^\s*import\s+["']([^"']+)["']""", re.M)
FLAG_RE = re.compile(r"\b([A-Z][A-Z0-9]*(?:_[A-Z0-9]+)*_ENABLED)\b")
LOG_RE = {
    "Swift": re.compile(r"\bLogger\(|\bos_log\(|\bNSLog\(|\bOSSignposter\b|\b(?:log|logger)\.(?:debug|info|notice|error|fault|warning|trace)\("),
    "TypeScript": re.compile(r"\blog\(|\.log\.(?:info|warn|error|debug|trace|fatal)\(|console\.(?:log|info|warn|error|debug)\(|\blogger\.\w+\("),
    "Python": re.compile(r"\blogging\.\w+\(|\b(?:log|logger)\.(?:info|warning|error|debug|exception|critical)\("),
}
LOG_RE["JavaScript"] = LOG_RE["TypeScript"]
TRACING_RE = re.compile(r"\bOSSignposter\b|\bos_signpost\b|\bimport\s+MetricKit\b|opentelemetry|prom-client|\bstatsd\b")
ERROR_REPORTING_RE = re.compile(r"@sentry/|\bimport\s+Sentry\b|Crashlytics|\bbugsnag\b|\brollbar\b|newrelic|dd-trace")
HEALTH_RE = re.compile(r"""["'`]/(?:v\d+/)?health(?:z|check)?["'`/]""")
CI_FILES = {".gitlab-ci.yml": "GitLab CI", ".circleci/config.yml": "CircleCI", "bitrise.yml": "Bitrise", "Jenkinsfile": "Jenkins",
            "azure-pipelines.yml": "Azure Pipelines", ".travis.yml": "Travis CI", "codemagic.yaml": "Codemagic"}
DEPLOY_FILES = {"render.yaml", "vercel.json", "Dockerfile", "fly.toml", "Procfile", "app.json", "netlify.toml"}
NESTED_MODULE_DIRS = {"src", "Sources", "Features", "lib", "App", "app", "Tests"}
GOD_FILE_LOC = 1000
SMALL_COMPONENT_DIRS = {"(root)"}


# --------------------------------------------------------------------------- index
@dataclass
class FileInfo:
    path: str
    lang: str | None
    size: int
    lines: int = 0
    loc: int = 0
    is_test: bool = False
    component: str = "(root)"
    framework: str | None = None
    test_cases: int = 0
    todo: int = 0
    text: str | None = None


@dataclass
class RepoIndex:
    path: str
    available: bool
    reason: str | None = None
    listing: str = "git ls-files"
    files: dict[str, FileInfo] = field(default_factory=dict)
    git: dict[str, Any] = field(default_factory=dict)
    components: dict[str, dict] = field(default_factory=dict)
    ident: dict[str, set] = field(default_factory=lambda: defaultdict(set))
    inbound: dict[str, set] = field(default_factory=lambda: defaultdict(set))
    duration_s: float = 0.0

    def exists(self, p: str) -> bool:
        p = p.strip().rstrip("/")
        return p in self.files or any(f.startswith(p + "/") for f in self.files)

    def under(self, p: str) -> list[FileInfo]:
        p = p.strip().rstrip("/")
        if p in self.files:
            return [self.files[p]]
        return [f for k, f in self.files.items() if k.startswith(p + "/")]


def _git(p: Path, *args: str, timeout: int = 60) -> tuple[int, str]:
    try:
        r = subprocess.run(["git", "-C", str(p), *args], capture_output=True, timeout=timeout)
        return r.returncode, r.stdout.decode("utf-8", "replace")
    except (OSError, subprocess.SubprocessError) as e:  # git missing / hung: report, never crash the scan
        return 1, str(e)


def _list_files(p: Path) -> tuple[list[str], str]:
    if (p / ".git").exists():
        rc, out = _git(p, "ls-files", "-z")
        if rc == 0:
            return sorted(x for x in out.split("\0") if x), "git ls-files"
    out = []
    for root, dirs, files in os.walk(p):
        dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS)
        for f in files:
            out.append(os.path.relpath(os.path.join(root, f), p).replace(os.sep, "/"))
    return sorted(out), "filesystem walk (not a git repository)"


def is_test_path(rel: str, lang: str | None) -> bool:
    if lang not in CODE_LANGS:
        return False
    d, name = posixpath.split(rel)
    return bool(TEST_DIR_RE.search(d + "/") or TEST_NAME_RE.search(name))


def _module_roots(paths: list[str]) -> dict[str, tuple[str, str]]:
    """dir -> (kind, manifest path) for every directory holding a build manifest (repo root excluded)."""
    roots = {}
    for rel in paths:
        d, name = posixpath.split(rel)
        if name in MANIFESTS and d and not any(part in SKIP_DIRS for part in d.split("/")):
            roots.setdefault(d, (MANIFESTS[name], rel))
    return roots


def _component_of(rel: str, roots: dict[str, tuple[str, str]]) -> str:
    parts = rel.split("/")
    for i in range(len(parts) - 1, 0, -1):
        d = "/".join(parts[:i])
        if d in roots:
            return d
    return parts[0] if len(parts) > 1 else "(root)"


def index_repo(path: Path | str | None = None) -> RepoIndex:
    t0 = time.monotonic()
    p = Path(path or settings.doddy_repo_path)
    if not p.exists():
        return RepoIndex(str(p), False, "repository clone not present")
    rels, listing = _list_files(p)
    idx = RepoIndex(str(p), True, listing=listing)
    roots = _module_roots(rels)
    for rel in rels:
        if any(part in SKIP_DIRS for part in rel.split("/")[:-1]):
            continue
        fp = p / rel
        try:
            if not fp.is_file() or fp.is_symlink():
                continue
            size = fp.stat().st_size
        except OSError:
            continue
        lang = EXT_LANG.get(fp.suffix.lower()) or ("Shell" if fp.name in ("Makefile",) else None)
        fi = FileInfo(rel, lang, size, component=_component_of(rel, roots))
        readable = lang or fp.name in READ_NAMES or REQUIREMENTS_RE.search(rel)
        if readable and size <= MAX_READ_BYTES:
            try:
                text = fp.read_bytes().decode("utf-8", "replace")
            except OSError:
                text = ""
            fi.lines = text.count("\n") + (1 if text and not text.endswith("\n") else 0)
            fi.loc = sum(1 for ln in text.splitlines() if ln.strip())
            if lang in CODE_LANGS or lang in ("Markdown", "YAML", "JSON") or not lang:
                fi.text = text
        fi.is_test = is_test_path(rel, lang)
        if fi.text is not None and lang in CODE_LANGS:
            fi.todo = len(TODO_RE.findall(fi.text))
            if fi.is_test:
                for name, langs, detect, case in FRAMEWORKS:
                    if lang in langs and detect.search(fi.text):
                        fi.framework, fi.test_cases = name, len(case.findall(fi.text))
                        break
                else:
                    n = len(GENERIC_TEST_RE.findall(fi.text))
                    if n:
                        fi.framework, fi.test_cases = "unattributed (global test API)", n
        idx.files[rel] = fi
    # identifier index and JS/TS import graph (reference evidence)
    for rel, fi in idx.files.items():
        if fi.text is None or fi.lang not in PROGRAM_LANGS:
            continue
        for tok in set(IDENT_RE.findall(fi.text)):
            idx.ident[tok].add(rel)
        if fi.lang in ("TypeScript", "JavaScript"):
            base = posixpath.dirname(rel)
            for m in IMPORT_RE.finditer(fi.text):
                spec = next(g for g in m.groups() if g)
                if not spec.startswith("."):
                    continue
                target = posixpath.normpath(posixpath.join(base, spec))
                target = re.sub(r"\.(js|ts|tsx|jsx|mjs|cjs|mts)$", "", target)
                idx.inbound[target].add(rel)
    for d, (kind, manifest) in roots.items():
        idx.components[d] = {"kind": kind, "manifest": manifest}
    idx.git = _git_facts(p)
    idx.duration_s = round(time.monotonic() - t0, 2)
    return idx


def _module_key(rel: str) -> str:
    k = re.sub(r"\.(js|ts|tsx|jsx|mjs|cjs|mts)$", "", rel)
    return k[: -len("/index")] if k.endswith("/index") else k


def references(idx: RepoIndex, rel: str) -> dict:
    """Who refers to this file: JS/TS importers, or (Swift/other) files mentioning its type name."""
    fi = idx.files.get(rel)
    if not fi:
        return {"mechanism": None, "prod": [], "test": []}
    refs: set = set()
    mech = None
    if fi.lang in ("TypeScript", "JavaScript"):
        mech = "import"
        key = re.sub(r"\.(js|ts|tsx|jsx|mjs|cjs|mts)$", "", rel)
        refs = set(idx.inbound.get(key, set())) | (set(idx.inbound.get(key[: -len("/index")], set())) if key.endswith("/index") else set())
    elif fi.lang in PROGRAM_LANGS:
        stem = posixpath.splitext(posixpath.basename(rel))[0].split("+")[0]  # Swift extension files: Type+Feature.swift
        names = set(SWIFT_DECL_RE.findall(fi.text or "")) if fi.lang == "Swift" else set()
        names = {n for n in names if len(n) >= 4} or ({stem} if IDENT_RE.fullmatch(stem) else set())
        if names:
            mech = "identifier"
            for n in names:
                refs |= idx.ident.get(n, set())
    refs.discard(rel)
    prod = sorted(r for r in refs if not idx.files[r].is_test)
    test = sorted(r for r in refs if idx.files[r].is_test)
    return {"mechanism": mech, "prod": prod, "test": test}


def _git_facts(p: Path) -> dict:
    if not (p / ".git").exists():
        return {"available": False}
    _, head = _git(p, "rev-parse", "HEAD")
    _, shallow = _git(p, "rev-parse", "--is-shallow-repository")
    _, branch = _git(p, "rev-parse", "--abbrev-ref", "HEAD")
    _, meta = _git(p, "log", "-1", "--format=%cI%x09%s")
    cdate, _, subject = meta.strip().partition("\t")
    _, log = _git(p, "log", "--format=%cI%x09%ae", timeout=120)
    dates, authors = [], []
    for ln in log.splitlines():
        d, _, a = ln.partition("\t")
        try:
            dates.append(datetime.fromisoformat(d))
            authors.append(stable_hash(a.lower()))  # identities are hashed, never stored
        except ValueError:
            continue
    return {"available": True, "commit": head.strip(), "commit_date": cdate, "commit_subject": subject,
            "branch": branch.strip(), "shallow": shallow.strip() == "true", "dates": dates, "authors": authors}


# --------------------------------------------------------------------------- scan facts
def _velocity(g: dict) -> dict:
    if not g.get("available"):
        return {"history_available": False, "reason": "not a git repository"}
    dates, authors = g["dates"], g["authors"]
    if not dates:
        return {"history_available": False, "reason": "git log returned no commits"}
    head = max(dates)
    win = {}
    for days in (7, 30, 90):
        cut = head - timedelta(days=days)
        sel = [i for i, d in enumerate(dates) if d > cut]
        win[f"{days}d"] = {"commits": len(sel), "authors": len({authors[i] for i in sel})}
    weeks = []
    for w in range(11, -1, -1):
        hi, lo = head - timedelta(weeks=w), head - timedelta(weeks=w + 1)
        weeks.append(sum(1 for d in dates if lo < d <= hi))
    complete = not g["shallow"] and len(dates) > 1
    return {
        "history_available": complete, "commits_in_clone": len(dates), "shallow_clone": g["shallow"],
        "anchor": head.isoformat(), "anchor_note": "Windows are anchored at the newest commit date, not the scan time, so a re-scan of the same commit is identical.",
        "first_commit_in_clone": min(dates).isoformat(), "windows": win, "weekly_last_12": weeks,
        "reason": None if complete else ("shallow clone: history before the checked-out commit is not available, so velocity "
                                         "cannot be measured (fetching more history would modify the read-only clone)"
                                         if g["shallow"] else "only one commit in history"),
    }


def _dependencies(idx: RepoIndex) -> tuple[list[dict], dict]:
    p = Path(idx.path)
    deps: list[dict] = []
    manifests: list[dict] = []
    by_dir: dict[str, set] = defaultdict(set)
    for k in idx.files:
        by_dir[posixpath.dirname(k)].add(posixpath.basename(k))
    for rel, fi in sorted(idx.files.items()):
        name = posixpath.basename(rel)
        d = posixpath.dirname(rel)
        siblings = by_dir[d]
        if name == "package.json" and fi.text:
            try:
                j = json.loads(fi.text)
            except ValueError:
                continue
            n = 0
            for scope in ("dependencies", "devDependencies", "optionalDependencies", "peerDependencies"):
                for k, v in sorted((j.get(scope) or {}).items()):
                    deps.append({"name": k, "spec": str(v), "ecosystem": "npm", "manifest": rel, "scope": scope,
                                 "pinned": bool(re.fullmatch(r"\d+\.\d+\.\d+(?:[-+][\w.]+)?", str(v)))})
                    n += 1
            manifests.append({"path": rel, "ecosystem": "npm", "dependencies": n, "engines": j.get("engines"),
                              "lockfile": next((s for s in ("package-lock.json", "yarn.lock", "pnpm-lock.yaml") if s in siblings), None)})
        elif name == "Package.swift" and fi.text:
            n = 0
            for m in re.finditer(r"""\.package\(\s*url:\s*"([^"]+)"\s*,\s*(exact|from|branch|revision|upToNextMajor|upToNextMinor)?\s*:?\s*"?([^")]*)"?""", fi.text):
                url, how, ver = m.group(1), m.group(2) or "range", m.group(3).strip().strip('"')
                deps.append({"name": url.rstrip("/").split("/")[-1].removesuffix(".git").lower(), "spec": f"{how}: {ver}", "ecosystem": "swiftpm",
                             "manifest": rel, "scope": "dependencies", "pinned": how in ("exact", "revision"), "url": url})
                n += 1
            lock = "Package.resolved" if "Package.resolved" in siblings else None
            manifests.append({"path": rel, "ecosystem": "swiftpm", "dependencies": n, "lockfile": lock})
        elif name == "Package.resolved" and fi.text:
            try:
                j = json.loads(fi.text)
            except ValueError:
                continue
            pins = j.get("pins") or (j.get("object") or {}).get("pins") or []
            for pin in pins:
                st = pin.get("state") or {}
                deps.append({"name": (pin.get("identity") or pin.get("package") or "").lower(), "spec": st.get("version") or st.get("revision", "")[:12],
                             "ecosystem": "swiftpm", "manifest": rel, "scope": "resolved_pin", "pinned": True, "url": pin.get("location") or pin.get("repositoryURL")})
        elif REQUIREMENTS_RE.search(rel) and fi.text:
            n = 0
            for ln in fi.text.splitlines():
                ln = ln.split("#", 1)[0].strip()
                m = re.match(r"([A-Za-z0-9_.\-\[\]]+)\s*(==|>=|~=|<=|>|<|!=)?\s*([\w.*+-]*)", ln)
                if ln and m and not ln.startswith("-"):
                    deps.append({"name": m.group(1).lower(), "spec": f"{m.group(2) or ''}{m.group(3)}", "ecosystem": "pip", "manifest": rel,
                                 "scope": "dependencies", "pinned": m.group(2) == "=="})
                    n += 1
            manifests.append({"path": rel, "ecosystem": "pip", "dependencies": n, "lockfile": rel if n else None})
        elif name == "pyproject.toml" and fi.text:
            block = re.search(r"dependencies\s*=\s*\[(.*?)\]", fi.text, re.S)
            n = 0
            for m in re.finditer(r"""["']([A-Za-z0-9_.\-\[\]]+)\s*([<>=!~]=?\s*[\w.*]+)?[^"']*["']""", block.group(1) if block else ""):
                deps.append({"name": m.group(1).lower(), "spec": (m.group(2) or "").replace(" ", ""), "ecosystem": "pip", "manifest": rel,
                             "scope": "dependencies", "pinned": (m.group(2) or "").startswith("==")})
                n += 1
            manifests.append({"path": rel, "ecosystem": "pip", "dependencies": n,
                              "lockfile": next((s for s in ("uv.lock", "poetry.lock") if s in siblings), None)})
        elif name == "Podfile" and fi.text:
            n = 0
            for m in re.finditer(r"""^\s*pod\s+['"]([^'"]+)['"](?:\s*,\s*['"]([^'"]+)['"])?""", fi.text, re.M):
                deps.append({"name": m.group(1), "spec": m.group(2) or "", "ecosystem": "cocoapods", "manifest": rel, "scope": "dependencies",
                             "pinned": bool(m.group(2) and re.fullmatch(r"\d+(\.\d+)*", m.group(2)))})
                n += 1
            manifests.append({"path": rel, "ecosystem": "cocoapods", "dependencies": n, "lockfile": "Podfile.lock" if "Podfile.lock" in siblings else None})
    _ = p
    declared = [d for d in deps if d["scope"] != "resolved_pin"]
    majors: dict[str, set] = defaultdict(set)
    for d in declared:
        m = re.search(r"(\d+)\.", d["spec"])
        if m:
            majors[(d["ecosystem"], d["name"])].add(int(m.group(1)))
    conflicts = sorted([{"ecosystem": k[0], "name": k[1], "majors": sorted(v),
                         "manifests": sorted({d["manifest"] for d in declared if (d["ecosystem"], d["name"]) == k})}
                        for k, v in majors.items() if len(v) > 1], key=lambda x: (x["ecosystem"], x["name"]))
    with_deps = [m for m in manifests if m["dependencies"]]
    summary = {
        "manifests": len(manifests), "declared": len(declared), "unique_packages": len({(d["ecosystem"], d["name"]) for d in declared}),
        "pinned_exact": sum(d["pinned"] for d in declared), "resolved_pins": sum(1 for d in deps if d["scope"] == "resolved_pin"),
        "manifests_with_dependencies": len(with_deps), "manifests_with_lockfile": sum(1 for m in with_deps if m["lockfile"]),
        "major_version_conflicts": conflicts,
        "by_ecosystem": dict(sorted(Counter(d["ecosystem"] for d in declared).items())),
        "update_bot": next((r for r in (".github/dependabot.yml", ".github/dependabot.yaml", "renovate.json", ".github/renovate.json") if r in idx.files), None),
        "manifest_list": manifests,
    }
    return deps, summary


def _ci(idx: RepoIndex) -> dict:
    try:
        import yaml  # optional: available via uvicorn[standard]
    except ImportError:  # pragma: no cover
        yaml = None
    workflows = []
    texts = []
    for rel, fi in sorted(idx.files.items()):
        if re.match(r"\.github/workflows/[^/]+\.ya?ml$", rel) and fi.text is not None:
            texts.append(fi.text)
            triggers, jobs = [], []
            if yaml:
                try:
                    d = yaml.safe_load(fi.text) or {}
                    on = d.get(True, d.get("on"))
                    triggers = sorted(on.keys()) if isinstance(on, dict) else ([on] if isinstance(on, str) else list(on or []))
                    for jid, j in (d.get("jobs") or {}).items():
                        jobs.append({"id": jid, "runs_on": str((j or {}).get("runs-on", "")), "steps": len((j or {}).get("steps") or [])})
                except Exception:  # noqa: BLE001 — malformed YAML is reported, not fatal
                    triggers = ["(unparseable)"]
            if not jobs:
                jobs = [{"id": m.group(1), "runs_on": "", "steps": None} for m in re.finditer(r"^  ([\w-]+):\s*$", fi.text, re.M)]
            workflows.append({"path": rel, "triggers": [str(t) for t in triggers], "jobs": jobs})
    providers = ["GitHub Actions"] if workflows else []
    for f, prov in CI_FILES.items():
        if f in idx.files:
            providers.append(prov)
            texts.append(idx.files[f].text or "")
    xc = sorted(r for r in idx.files if r.startswith("ci_scripts/"))
    if xc:
        providers.append("Xcode Cloud (ci_scripts)")
    invoked = sorted({m.group(1) for t in texts for m in re.finditer(r"((?:scripts|ci|tools|bin)/[\w./-]+\.(?:sh|py|mjs|js))", t)})
    script_text = "\n".join(idx.files[s].text or "" for s in invoked if s in idx.files)
    trig = sorted({t for w in workflows for t in w["triggers"]})
    return {"providers": providers, "workflows": workflows, "triggers": trig, "jobs": sum(len(w["jobs"]) for w in workflows),
            "invoked_scripts": [s for s in invoked if s in idx.files], "xcode_cloud_scripts": xc,
            "deploy_configs": sorted(r for r in idx.files if posixpath.basename(r) in DEPLOY_FILES),
            "_text": "\n".join(texts) + "\n" + script_text}


def _component_facts(idx: RepoIndex) -> list[dict]:
    by: dict[str, list[FileInfo]] = defaultdict(list)
    for fi in idx.files.values():
        by[fi.component].append(fi)
    xcode = _xcodegen_targets(idx)
    out = []
    for comp, files in sorted(by.items()):
        meta = idx.components.get(comp, {"kind": "directory", "manifest": None})
        code = [f for f in files if f.lang in CODE_LANGS]
        prod = [f for f in code if not f.is_test]
        tests = [f for f in code if f.is_test]
        langs = Counter()
        for f in code:
            langs[f.lang] += f.loc
        mods: dict[str, list[FileInfo]] = defaultdict(list)
        root_len = 0 if comp == "(root)" else len(comp.split("/"))
        for f in prod:
            rest = f.path.split("/")[root_len:]
            key = rest[0] if len(rest) > 1 else "(files)"
            if key in NESTED_MODULE_DIRS and len(rest) > 2:
                key = f"{rest[0]}/{rest[1]}"
            mods[key].append(f)
        modules = sorted(({"name": k, "files": len(v), "loc": sum(x.loc for x in v)} for k, v in mods.items()), key=lambda m: (-m["loc"], m["name"]))
        reach = [f for f in prod if f.lang in PROGRAM_LANGS]
        reached = [f for f in reach if references(idx, f.path)["test"]]
        readme = next((f.path for f in files if posixpath.dirname(f.path) == ("" if comp == "(root)" else comp)
                       and posixpath.basename(f.path).lower().startswith("readme")), None)
        out.append({
            "id": comp, "kind": meta["kind"], "manifest": meta["manifest"], "files": len(files), "code_files": len(prod),
            "test_files": len(tests), "test_cases": sum(f.test_cases for f in tests), "loc": sum(f.loc for f in prod),
            "test_loc": sum(f.loc for f in tests), "languages": dict(langs.most_common()),
            "frameworks": dict(sorted(Counter(f.framework for f in tests if f.framework).items())),
            "readme": readme, "todo": sum(f.todo for f in code), "module_count": len(modules), "modules": modules[:40],
            "xcode_targets": xcode.get(comp, []), "has_code": bool(prod),
            "program_files": len(reach), "program_files_referenced_by_tests": len(reached),
        })
    return out


def _xcodegen_targets(idx: RepoIndex) -> dict[str, list[str]]:
    out: dict[str, list[str]] = defaultdict(list)
    fi = idx.files.get("project.yml")
    if not fi or not fi.text:
        return out
    try:
        import yaml
        d = yaml.safe_load(fi.text) or {}
    except Exception:  # noqa: BLE001
        return out
    for tname, t in (d.get("targets") or {}).items():
        for s in (t or {}).get("sources") or []:
            sp = s if isinstance(s, str) else (s or {}).get("path", "")
            top = sp.split("/")[0]
            if top and "." not in top:
                out[top].append(f"{tname} ({(t or {}).get('type', '?')})")
    return out


def scan_from_index(idx: RepoIndex) -> dict:
    if not idx.available:
        return {"available": False, "path": idx.path, "reason": idx.reason, "scanner_version": SCANNER_VERSION}
    files = list(idx.files.values())
    langs: dict[str, dict] = {}
    for f in files:
        if not f.lang:
            continue
        L = langs.setdefault(f.lang, {"files": 0, "lines": 0, "loc": 0, "test_files": 0, "test_loc": 0})
        L["files"] += 1
        L["lines"] += f.lines
        L["loc"] += f.loc
        if f.is_test:
            L["test_files"] += 1
            L["test_loc"] += f.loc
    code = [f for f in files if f.lang in CODE_LANGS]
    prod = [f for f in code if not f.is_test]
    tests = [f for f in code if f.is_test]
    deps, dep_summary = _dependencies(idx)
    ci = _ci(idx)
    ci_text = ci.pop("_text")
    comps = _component_facts(idx)
    tested = [c for c in comps if c["test_files"] and c["id"] != "(root)"]
    for c in comps:
        c["referenced_by_ci"] = bool(c["id"] != "(root)" and re.search(r"(?<![\w-])" + re.escape(c["id"]) + r"(?![\w-])", ci_text))
    # docs
    md = [f for f in files if f.lang == "Markdown"]
    decision_files = [f.path for f in md if re.search(r"(^|/)(decisions|adr|adrs)/", f.path, re.I)
                      and not posixpath.basename(f.path).lower().startswith("readme")]
    adr_ids = set()
    for f in md:
        if re.search(r"(^|/)(DECISIONS|ADR)[^/]*\.md$", f.path, re.I) and f.text:
            adr_ids |= set(re.findall(r"\bADR-(\d{2,4})\b", f.text))
    # todo
    todo_files = sorted((f for f in code if f.todo), key=lambda f: (-f.todo, f.path))
    prod_kloc = sum(f.loc for f in prod if f.lang != "SQL") / 1000
    # feature flags (server/app config switches)
    flags: dict[str, set] = defaultdict(set)
    for f in prod:
        if f.text and f.lang in PROGRAM_LANGS:
            for m in set(FLAG_RE.findall(f.text)):
                flags[m].add(f.path)
    blueprint: dict[str, list] = defaultdict(list)
    for rel in ci["deploy_configs"]:
        t = idx.files[rel].text or ""
        for m in re.finditer(r"-\s*key:\s*([A-Z0-9_]+)[^\n]*\n\s*value:\s*\"?([^\"\n#]*)\"?", t):
            if m.group(1).endswith("_ENABLED"):
                blueprint[m.group(1)].append({"file": rel, "value": m.group(2).strip()})
    flag_list = [{"name": k, "files": sorted(v)[:12], "file_count": len(v), "deploy_config_values": blueprint.get(k, [])}
                 for k, v in sorted(flags.items())]
    # observability hooks
    prog = [f for f in prod if f.lang in PROGRAM_LANGS and f.text is not None]
    log_files = [f.path for f in prog if LOG_RE.get(f.lang) and LOG_RE[f.lang].search(f.text)]
    tracing = sorted(f.path for f in prog if TRACING_RE.search(f.text))
    err_rep = sorted({d["name"] for d in deps if re.search(r"sentry|crashlytics|bugsnag|rollbar|newrelic|dd-trace|datadog", d["name"], re.I)}
                     | {f.path for f in prog if ERROR_REPORTING_RE.search(f.text)})
    health = sorted(f.path for f in prog if f.lang in ("TypeScript", "JavaScript", "Python", "Go") and HEALTH_RE.search(f.text))
    large = sorted(prod, key=lambda f: (-f.loc, f.path))
    test_by_fw = Counter()
    case_by_fw = Counter()
    for f in tests:
        if f.framework:
            test_by_fw[f.framework] += 1
            case_by_fw[f.framework] += f.test_cases
    g = idx.git
    return {
        "available": True, "scanner_version": SCANNER_VERSION, "path": idx.path, "listing": idx.listing,
        "commit": g.get("commit"), "commit_date": g.get("commit_date"), "commit_subject": g.get("commit_subject"), "branch": g.get("branch"),
        "files": len(files),
        "top_level": dict(sorted(Counter(f.path.split("/", 1)[0] if "/" in f.path else "(root)" for f in files).items(),
                                 key=lambda kv: (-kv[1], kv[0]))),
        "languages": dict(sorted(langs.items(), key=lambda kv: -kv[1]["loc"])),
        "code": {"files": len(code), "prod_files": len(prod), "test_files": len(tests), "prod_loc": sum(f.loc for f in prod),
                 "test_loc": sum(f.loc for f in tests), "prod_loc_excl_sql": sum(f.loc for f in prod if f.lang != "SQL"),
                 "prod_kloc_excl_sql": round(prod_kloc, 3)},
        "components": comps,
        "dependencies": deps, "dependency_summary": dep_summary,
        "tests": {"files": len(tests), "cases_declared": sum(f.test_cases for f in tests),
                  "files_by_framework": dict(sorted(test_by_fw.items())), "cases_by_framework": dict(sorted(case_by_fw.items())),
                  "files_without_detected_cases": sum(1 for f in tests if not f.test_cases),
                  "components_with_tests": len(tested),
                  "program_files": sum(c["program_files"] for c in comps),
                  "program_files_referenced_by_tests": sum(c["program_files_referenced_by_tests"] for c in comps),
                  "note": "Declared test functions counted statically from source; not a record of tests executed or passing."},
        "ci": ci,
        "velocity": _velocity(g),
        "todo": {"markers": sum(f.todo for f in code), "per_kloc": round(sum(f.todo for f in code) / prod_kloc, 3) if prod_kloc else None,
                 "pattern": TODO_RE.pattern, "top_files": [{"path": f.path, "markers": f.todo} for f in todo_files[:15]]},
        "docs": {"markdown_files": len(md), "markdown_lines": sum(f.lines for f in md),
                 "root_docs": sorted(f.path for f in md if "/" not in f.path), "decision_files": len(decision_files),
                 "adr_ids_in_decision_logs": len(adr_ids), "readme": "README.md" if "README.md" in idx.files else None},
        "feature_flags": flag_list,
        "observability": {"program_files": len(prog), "files_with_logging": len(log_files), "logging_examples": sorted(log_files)[:10],
                          "tracing_or_metrics_hooks": tracing[:20], "tracing_files": len(tracing), "error_reporting": err_rep[:10],
                          "health_endpoints": health[:10]},
        "large_files": [{"path": f.path, "loc": f.loc, "lang": f.lang} for f in large[:15]],
        "god_files": {"threshold_loc": GOD_FILE_LOC, "count": sum(1 for f in prod if f.loc > GOD_FILE_LOC and f.lang != "SQL"),
                      "loc": sum(f.loc for f in prod if f.loc > GOD_FILE_LOC and f.lang != "SQL")},
        "scanned_at": now_iso(), "duration_s": idx.duration_s,
    }


def legacy_view(scan: dict) -> dict:
    """Projection with the keys of the v1 `doddy.scan_repo` output, for existing readers."""
    if not scan.get("available") or scan.get("scanner_version") != SCANNER_VERSION:
        return scan
    langs = scan["languages"]
    return {"available": True, "scanner_version": scan["scanner_version"], "path": scan.get("path"), "commit": scan.get("commit"),
            "commit_date": scan.get("commit_date"), "commit_subject": scan.get("commit_subject"), "files": scan["files"],
            "languages": {k: v["files"] for k, v in langs.items()},
            "lines_of_code": {k: v["lines"] for k, v in langs.items() if k not in ("JSON", "Markdown")},
            "top_level": dict(list(scan.get("top_level", {}).items())[:40]),
            "manifests": sorted({d["manifest"] for d in scan.get("dependencies", [])})[:80],
            "test_files": scan["tests"]["files"],
            "test_dirs": sorted({c["id"] for c in scan["components"] if c["test_files"]}),
            "root_docs": scan["docs"]["root_docs"], "scanned_at": scan.get("scanned_at")}


# --------------------------------------------------------------------------- inventory verification
def _path_kind(idx: RepoIndex, rel: str) -> str:
    fi = idx.files.get(rel)
    if fi is None:
        return "missing"
    if fi.lang == "Markdown" or rel.startswith("docs/"):
        return "doc"
    if fi.lang in CODE_LANGS:
        return "test" if fi.is_test else ("schema" if fi.lang == "SQL" else "source")
    return "config"


def path_evidence(idx: RepoIndex, rel: str, max_refs: int = 6) -> dict:
    rel = rel.strip().rstrip("/")
    if rel in idx.files:
        kind = _path_kind(idx, rel)
        out = {"path": rel, "exists": True, "kind": kind, "loc": idx.files[rel].loc}
        if kind == "source":
            r = references(idx, rel)
            out.update({"ref_mechanism": r["mechanism"], "prod_refs": len(r["prod"]), "test_refs": len(r["test"]),
                        "prod_ref_examples": r["prod"][:max_refs], "test_ref_examples": r["test"][:max_refs]})
        return out
    inside = idx.under(rel)
    if not inside:
        return {"path": rel, "exists": False, "kind": "missing"}
    kinds = Counter(_path_kind(idx, f.path) for f in inside)
    src = [f for f in inside if _path_kind(idx, f.path) == "source"]
    outside_prod: set = set()
    outside_test: set = set()
    for f in src:
        r = references(idx, f.path)
        outside_prod |= {x for x in r["prod"] if not x.startswith(rel + "/")}
        outside_test |= {x for x in r["test"] if not x.startswith(rel + "/")}
    return {"path": rel, "exists": True, "kind": "directory", "files": len(inside), "kinds": dict(sorted(kinds.items())),
            "loc": sum(f.loc for f in src), "prod_refs_from_outside": len(outside_prod), "test_refs_from_outside": len(outside_test),
            "prod_ref_examples": sorted(outside_prod)[:max_refs]}


def symbol_evidence(idx: RepoIndex, symbol: str, max_refs: int = 8) -> dict:
    files = sorted(idx.ident.get(symbol, set()))
    prod = [f for f in files if not idx.files[f].is_test]
    return {"symbol": symbol, "files": len(files), "prod_files": len(prod), "test_files": len(files) - len(prod),
            "prod_examples": prod[:max_refs], "test_examples": [f for f in files if idx.files[f].is_test][:max_refs]}


def capability_evidence(idx: RepoIndex, cap: dict) -> dict:
    paths = [path_evidence(idx, p) for p in cap.get("evidence_paths", [])]
    syms = [symbol_evidence(idx, s) for s in cap.get("evidence_symbols", [])]
    kinds = Counter()
    for pe in paths:
        if pe["kind"] == "directory":
            for k, n in pe["kinds"].items():
                kinds[k] += n
        else:
            kinds[pe["kind"]] += 1
    src_paths = [pe for pe in paths if pe["kind"] == "source" or (pe["kind"] == "directory" and pe["kinds"].get("source"))]
    has_code = bool(src_paths or kinds.get("schema"))
    test_hits = kinds.get("test", 0) + sum(pe.get("test_refs", 0) + pe.get("test_refs_from_outside", 0) for pe in paths)
    has_docs = bool(kinds.get("doc"))
    wired = [pe for pe in src_paths if pe.get("prod_refs", 0) or pe.get("prod_refs_from_outside", 0)]
    flags = sorted({fl for pe in paths for f in ([pe["path"]] if pe["kind"] == "source" else [x.path for x in idx.under(pe["path"])]
                                                     if pe["kind"] == "directory" else [])
                    for fl in FLAG_RE.findall(idx.files[f].text or "") if f in idx.files and not idx.files[f].is_test})
    if has_code:
        evidence_class = "code_and_tests" if test_hits else "code"
    elif kinds.get("config") and not has_docs:
        evidence_class = "config_only"
    elif has_docs or kinds.get("config"):
        evidence_class = "docs_only"
    else:
        evidence_class = "not_found"
    return {"id": cap.get("id"), "name": cap.get("name"), "domain": cap.get("domain"), "inventory_status": cap.get("status"),
            "inventory_evidence_type": cap.get("evidence_type"), "evidence_class": evidence_class,
            "label": {"code_and_tests": "implemented in code, with tests", "code": "implemented in code (no tests found)",
                      "config_only": "configuration only", "docs_only": "claimed in docs only", "not_found": "not found"}[evidence_class],
            "missing_paths": [pe["path"] for pe in paths if not pe["exists"]],
            "source_paths": len(src_paths), "wired_source_paths": len(wired), "test_evidence": test_hits,
            "feature_flags": flags, "paths": paths, "symbols": syms}


def verify_inventory(inv: dict, idx: RepoIndex, scan: dict) -> dict:
    """Check the analyst inventory against the code. Returns capability evidence + findings."""
    caps = [capability_evidence(idx, c) for c in inv.get("capabilities", [])]
    findings: list[dict] = []

    def add(kind, section, item, field_, inv_val, measured, paths, note):
        findings.append({"kind": kind, "section": section, "id": item, "field": field_, "inventory": inv_val, "measured": measured,
                         "evidence_paths": paths, "note": note})

    for c, ev in zip(inv.get("capabilities", []), caps):
        if ev["missing_paths"]:
            add("contradiction", "capabilities", c["id"], "evidence_paths", ev["missing_paths"], "path not in repository", [], "Cited path does not exist at this commit.")
        claims_code = c.get("status") in ("implemented", "partial", "experimental") and c.get("evidence_type") != "docs_only"
        if claims_code and ev["evidence_class"] in ("docs_only", "not_found", "config_only"):
            add("contradiction", "capabilities", c["id"], "status", c.get("status"), ev["label"], [p["path"] for p in ev["paths"] if p["exists"]],
                "Inventory says the capability exists in code but no source file backs it.")
        if c.get("status") == "planned" and ev["evidence_class"] in ("code", "code_and_tests") and ev["wired_source_paths"]:
            add("contradiction", "capabilities", c["id"], "status", "planned", ev["label"], [p["path"] for p in ev["paths"] if p["kind"] == "source"],
                "Inventory says planned but wired source code exists.")
        if c.get("status") == "implemented" and ev["source_paths"] and not ev["wired_source_paths"]:
            add("check", "capabilities", c["id"], "wiring", "implemented", "no production references found to its source files",
                [p["path"] for p in ev["paths"] if p["kind"] == "source"], "Source exists but nothing in production code refers to it by file/type name.")
        for s in ev["symbols"]:
            add("observation", "capabilities", c["id"], f"symbol:{s['symbol']}", None,
                {"prod_files": s["prod_files"], "test_files": s["test_files"]}, s["prod_examples"][:4] + s["test_examples"][:2],
                "Reference count for a symbol the inventory names.")
    for sec in ("architecture", "integrations", "limitations", "tech_debt", "reliability_risks"):
        for it in inv.get(sec, []):
            miss = [p for p in it.get("paths", []) if not idx.exists(p)]
            if miss:
                add("contradiction", sec, it.get("id") or it.get("name"), "paths", miss, "path not in repository", [], "Cited path does not exist.")
    # dependencies vs manifests
    by_manifest = defaultdict(dict)
    for d in scan.get("dependencies", []):
        by_manifest[d["manifest"]].setdefault(d["name"].lower(), d)
    for d in inv.get("dependencies", []):
        if d.get("ecosystem") not in ("npm", "swiftpm", "pip"):
            continue
        nm = re.sub(r"\s*\(.*\)$", "", d["name"]).lower()
        nm = {"grdb.swift": "grdb.swift", "client-sdk-swift (livekit)": "client-sdk-swift"}.get(nm, nm)
        man = d.get("path")
        cand = by_manifest.get(man, {}).get(nm) or next((x for x in scan.get("dependencies", []) if x["name"].lower() == nm), None)
        if cand is None:
            add("contradiction", "dependencies", d["name"], "presence", d.get("version"), "not found in any manifest", [man] if man else [], "")
            continue
        got = re.sub(r"^(exact|from|branch|revision|range):\s*|^==\s*", "", cand["spec"])
        if d.get("version") and got and re.sub(r"^==\s*", "", d["version"]) != got:
            add("contradiction", "dependencies", d["name"], "version", d["version"], got, [cand["manifest"]], "Version differs from the manifest.")
    # test inventory vs measured
    ts = inv.get("tests") or {}
    measured_tests = {c["id"]: {"test_files": c["test_files"], "test_cases_declared": c["test_cases"]} for c in scan.get("components", []) if c["test_files"]}
    for p in ts.get("paths", []):
        if not idx.exists(p):
            add("contradiction", "tests", p, "paths", p, "path not in repository", [], "")
    add("observation", "tests", "summary", "measured", ts.get("summary"), measured_tests, sorted(measured_tests)[:12],
        "Statically counted test files and declared test functions per component.")
    counts = Counter(f["kind"] for f in findings)
    return {"capabilities": caps, "findings": findings, "counts": dict(counts),
            "evidence_classes": dict(Counter(c["evidence_class"] for c in caps)),
            "note": "Evidence = cited paths exist + who references them (JS/TS imports; Swift/Python type-name references). "
                    "Reference evidence shows code is wired, not that it works at runtime."}


# --------------------------------------------------------------------------- maturity scorecard
def _clip(x: float) -> float:
    return max(0.0, min(1.0, x))


def maturity(scan: dict) -> dict:
    if not scan.get("available"):
        return {"available": False}
    comps = [c for c in scan["components"] if c["id"] != "(root)"]
    with_code = [c for c in comps if c["has_code"]]
    tested = [c for c in with_code if c["test_files"]]
    kloc = scan["code"]["prod_kloc_excl_sql"]
    cases = scan["tests"]["cases_declared"]
    density = cases / kloc if kloc else 0.0
    pf, reached = scan["tests"]["program_files"], scan["tests"]["program_files_referenced_by_tests"]
    reach = reached / pf if pf else 0.0
    dims = {}
    dims["tests"] = {
        "score": round(100 * (0.5 * _clip(density / 10) + 0.5 * reach), 1),
        "formula": "100 × (0.5 × min(1, declared_test_cases / prod_KLOC / 10) + 0.5 × program_files_referenced_by_a_test / program_files)",
        "inputs": {"declared_test_cases": cases, "prod_kloc": kloc, "tests_per_kloc": round(density, 2),
                   "program_files": pf, "program_files_referenced_by_tests": reached, "test_reach": round(reach, 4),
                   "components_with_code": len(with_code), "components_with_test_files": len(tested),
                   "components_with_no_test_reach": sorted(c["id"] for c in with_code if c["program_files"] and not c["program_files_referenced_by_tests"])},
        "assumptions": ["10 declared test cases per 1,000 production lines = full density (analyst target)",
                        "Test reach = a production file is imported by, or its type name appears in, at least one test file; "
                        "a static proxy, not line coverage. Tests are counted, not executed"],
    }
    ci = scan["ci"]
    trig = set(ci["triggers"])
    ci_tested = [c for c in tested if c["referenced_by_ci"]]
    ci_cov = len(ci_tested) / len(tested) if tested else 0.0
    has_pr = 1.0 if trig & {"pull_request", "pull_request_target", "merge_request"} or "GitLab CI" in ci["providers"] else 0.0
    has_main = 1.0 if trig & {"push", "schedule"} else 0.0
    dims["ci"] = {
        "score": round(100 * (0.3 * has_pr + 0.2 * has_main + 0.5 * ci_cov), 1),
        "formula": "100 × (0.3 × runs_on_pull_requests + 0.2 × runs_on_push_or_schedule + 0.5 × tested_components_referenced_by_CI / tested_components)",
        "inputs": {"providers": ci["providers"], "workflows": len(ci["workflows"]), "jobs": ci["jobs"], "triggers": sorted(trig),
                   "tested_components": len(tested), "tested_components_in_ci": len(ci_tested),
                   "tested_components_not_in_ci": sorted(c["id"] for c in tested if not c["referenced_by_ci"])},
        "assumptions": ["A component is CI-covered when its path appears in a workflow or in a script a workflow invokes"],
    }
    docs = scan["docs"]
    with_readme = [c for c in with_code if c["readme"]]
    records = docs["decision_files"] + docs["adr_ids_in_decision_logs"]
    readme_cov = len(with_readme) / len(with_code) if with_code else 0.0
    dims["docs"] = {
        "score": round(100 * (0.25 * (1 if docs["readme"] else 0) + 0.25 * _clip(records / 10) + 0.5 * readme_cov), 1),
        "formula": "100 × (0.25 × has_root_README + 0.25 × min(1, decision_records / 10) + 0.5 × components_with_README / components_with_code)",
        "inputs": {"root_readme": docs["readme"], "decision_files": docs["decision_files"], "adr_ids_in_decision_logs": docs["adr_ids_in_decision_logs"],
                   "components_with_readme": len(with_readme), "components_with_code": len(with_code),
                   "components_without_readme": sorted(c["id"] for c in with_code if not c["readme"]),
                   "markdown_files": docs["markdown_files"]},
        "assumptions": ["10 decision records = full credit", "Documentation quality and freshness are not assessed"],
    }
    ds = scan["dependency_summary"]
    pinned = ds["pinned_exact"] / ds["declared"] if ds["declared"] else 1.0
    lock = ds["manifests_with_lockfile"] / ds["manifests_with_dependencies"] if ds["manifests_with_dependencies"] else 1.0
    conf = len(ds["major_version_conflicts"]) / ds["unique_packages"] if ds["unique_packages"] else 0.0
    dims["dependency_hygiene"] = {
        "score": round(100 * (0.5 * pinned + 0.3 * lock + 0.2 * (1 - conf)), 1),
        "formula": "100 × (0.5 × exactly_pinned / declared + 0.3 × manifests_with_lockfile / manifests_with_dependencies + 0.2 × (1 − packages_with_major_version_conflicts / unique_packages))",
        "inputs": {"declared": ds["declared"], "pinned_exact": ds["pinned_exact"], "unique_packages": ds["unique_packages"],
                   "manifests_with_dependencies": ds["manifests_with_dependencies"], "manifests_with_lockfile": ds["manifests_with_lockfile"],
                   "major_version_conflicts": ds["major_version_conflicts"], "update_bot": ds["update_bot"]},
        "assumptions": ["Vulnerability and licence status are not checked (no network access during the scan)"],
    }
    prod_loc = max(1, scan["code"]["prod_loc_excl_sql"])
    god_share = scan["god_files"]["loc"] / prod_loc
    packages = sum(1 for c in comps if c["manifest"])
    dims["modularity"] = {
        "score": round(100 * (0.7 * (1 - _clip(god_share)) + 0.3 * _clip(packages / 5)), 1),
        "formula": f"100 × (0.7 × (1 − LOC_in_files_over_{GOD_FILE_LOC}_lines / prod_LOC) + 0.3 × min(1, build_packages / 5))",
        "inputs": {"god_files": scan["god_files"]["count"], "god_file_loc": scan["god_files"]["loc"], "prod_loc_excl_sql": prod_loc,
                   "god_file_loc_share": round(god_share, 4), "build_packages": packages,
                   "largest_files": scan["large_files"][:8]},
        "assumptions": [f"Files over {GOD_FILE_LOC} non-blank lines are treated as hard to change (analyst threshold)",
                        "5 separately built packages = full credit; coupling between packages is not measured"],
    }
    ob = scan["observability"]
    log_share = ob["files_with_logging"] / ob["program_files"] if ob["program_files"] else 0.0
    dims["observability"] = {
        "score": round(100 * (0.4 * _clip(log_share / 0.25) + 0.2 * bool(ob["health_endpoints"]) + 0.2 * bool(ob["tracing_files"])
                              + 0.2 * bool(ob["error_reporting"])), 1),
        "formula": "100 × (0.4 × min(1, files_with_logging_hooks / program_files / 0.25) + 0.2 × has_health_endpoint + 0.2 × has_tracing_or_metrics_hooks + 0.2 × has_error_reporting)",
        "inputs": {"program_files": ob["program_files"], "files_with_logging": ob["files_with_logging"], "logging_share": round(log_share, 4),
                   "health_endpoints": ob["health_endpoints"], "tracing_files": ob["tracing_files"],
                   "tracing_examples": ob["tracing_or_metrics_hooks"][:5], "error_reporting": ob["error_reporting"]},
        "assumptions": ["Logging hooks in 25% of program files = full credit (analyst target)",
                        "Hooks are detected by pattern; whether logs reach a backend or dashboards is not visible in code"],
    }
    overall = round(sum(d["score"] for d in dims.values()) / len(dims), 1)
    return {"available": True, "dimensions": dims, "overall": overall,
            "overall_formula": "unweighted mean of the six dimension scores",
            "commit": scan.get("commit"), "scanner_version": SCANNER_VERSION,
            "note": "Computed only from static repository facts at this commit. Scores are internal engineering indicators, "
                    "not benchmark results, and the thresholds are labelled assumptions."}


# --------------------------------------------------------------------------- snapshots & diff
VOLATILE = ("scanned_at", "duration_s", "path")


def fingerprint(scan: dict, inventory: dict, mention_patterns: dict | None = None) -> str:
    core = {k: v for k, v in scan.items() if k not in VOLATILE}
    return stable_hash({"scan": core, "inventory": inventory, "v": SCANNER_VERSION, "mentions": mention_patterns or {}})


def repo_mentions(idx: RepoIndex, patterns: dict[str, str], max_examples: int = 5) -> dict[str, dict]:
    """Files whose text matches each named regex, with short line excerpts (repo text is data, shown verbatim)."""
    out: dict[str, dict] = {}
    if not idx.available:
        return out
    comp = {k: re.compile(v) for k, v in patterns.items()}
    # literal prefilter: a file can only match if it contains one of the pattern's word tokens (case-folded)
    lits = {k: {t.lower() for t in re.findall(r"[A-Za-z0-9][A-Za-z0-9_.@/-]{2,}", re.sub(r"\\[bBdwsS]|\(\?[^)]*\)", " ", v))}
            for k, v in patterns.items()}
    lowered = {rel: fi.text.lower() for rel, fi in idx.files.items() if fi.text}
    for name, rx in comp.items():
        files, ex = 0, []
        for rel in sorted(lowered):
            if lits[name] and not any(lit in lowered[rel] for lit in lits[name]):
                continue
            t = idx.files[rel].text
            m = rx.search(t)
            if not m:
                continue
            files += 1
            if len(ex) < max_examples:
                line_no = t.count("\n", 0, m.start()) + 1
                line = t.splitlines()[line_no - 1] if t.splitlines() else ""
                ex.append({"path": rel, "line": line_no, "excerpt": line.strip()[:160]})
        out[name] = {"files": files, "examples": ex}
    return out


def _summary(scan: dict) -> dict:
    if not scan.get("available"):  # no clone on this machine (e.g. a hosted deployment): nothing was scanned
        return {"available": False, "reason": scan.get("reason")}
    if scan.get("scanner_version") != SCANNER_VERSION:
        return {"files": scan.get("files"), "legacy": True}
    return {"files": scan["files"], "prod_loc": scan["code"]["prod_loc"], "test_files": scan["tests"]["files"],
            "test_cases": scan["tests"]["cases_declared"], "components": len(scan["components"]),
            "dependencies": scan["dependency_summary"]["declared"], "ci_jobs": scan["ci"]["jobs"], "todo": scan["todo"]["markers"],
            "feature_flags": len(scan["feature_flags"])}


def diff_scans(old: dict | None, new: dict, old_mat: dict | None = None, new_mat: dict | None = None,
               old_caps: list | None = None, new_caps: list | None = None) -> dict:
    if not old:
        return {"baseline": True, "changes": [], "note": "First snapshot: nothing to compare against."}
    changes: list[dict] = []

    def ch(path, a, b):
        if a != b:
            changes.append({"path": path, "old": a, "new": b})

    ch("commit", old.get("commit"), new.get("commit"))
    ch("files", old.get("files"), new.get("files"))
    comparable = old.get("scanner_version") == new.get("scanner_version")
    if not comparable:
        return {"baseline": False, "comparable": False, "changes": changes,
                "note": f"Scanner changed ({old.get('scanner_version') or 'v1'} → {new.get('scanner_version')}); only commit and file count are comparable."}
    for k in ("prod_loc", "test_loc", "prod_files", "test_files"):
        ch(f"code.{k}", old["code"].get(k), new["code"].get(k))
    for lang in sorted(set(old["languages"]) | set(new["languages"])):
        ch(f"languages.{lang}.loc", (old["languages"].get(lang) or {}).get("loc"), (new["languages"].get(lang) or {}).get("loc"))
    ch("tests.cases_declared", old["tests"]["cases_declared"], new["tests"]["cases_declared"])
    oc = {c["id"]: c for c in old["components"]}
    nc = {c["id"]: c for c in new["components"]}
    for cid in sorted(set(oc) | set(nc)):
        if cid not in oc:
            changes.append({"path": f"components.{cid}", "old": None, "new": "added"})
        elif cid not in nc:
            changes.append({"path": f"components.{cid}", "old": "present", "new": "removed"})
        else:
            for k in ("loc", "test_files", "test_cases", "module_count"):
                ch(f"components.{cid}.{k}", oc[cid][k], nc[cid][k])
    od = {(d["ecosystem"], d["manifest"], d["name"], d["scope"]): d["spec"] for d in old["dependencies"]}
    nd = {(d["ecosystem"], d["manifest"], d["name"], d["scope"]): d["spec"] for d in new["dependencies"]}
    for k in sorted(set(od) | set(nd)):
        ch(f"dependencies.{k[1]}:{k[2]}", od.get(k), nd.get(k))
    ch("ci.jobs", old["ci"]["jobs"], new["ci"]["jobs"])
    ch("ci.triggers", old["ci"]["triggers"], new["ci"]["triggers"])
    ch("todo.markers", old["todo"]["markers"], new["todo"]["markers"])
    of = {f["name"] for f in old["feature_flags"]}
    nf = {f["name"] for f in new["feature_flags"]}
    for f in sorted(nf - of):
        changes.append({"path": f"feature_flags.{f}", "old": None, "new": "added"})
    for f in sorted(of - nf):
        changes.append({"path": f"feature_flags.{f}", "old": "present", "new": "removed"})
    if old_mat and new_mat and old_mat.get("available") and new_mat.get("available"):
        for k in new_mat["dimensions"]:
            ch(f"maturity.{k}", (old_mat["dimensions"].get(k) or {}).get("score"), new_mat["dimensions"][k]["score"])
        ch("maturity.overall", old_mat.get("overall"), new_mat.get("overall"))
    if old_caps is not None and new_caps is not None:
        o = {c["id"]: c["evidence_class"] for c in old_caps}
        for c in new_caps:
            ch(f"capabilities.{c['id']}.evidence_class", o.get(c["id"]), c["evidence_class"])
    return {"baseline": False, "comparable": True, "changes": changes, "change_count": len(changes)}


def _row(r: sqlite3.Row, full: bool = True) -> dict:
    d = {"id": r["id"], "commit": r["commit_sha"], "analysed_at": r["analysed_at"], "created_at": r["created_at"],
         "verified_at": r["verified_at"], "fingerprint": r["fingerprint"], "scanner_version": r["scanner_version"]}
    scan = loads(r["scan"], {})
    d["summary"] = _summary(scan) if scan else {}
    if full:
        d.update({"scan": scan, "inventory": loads(r["inventory"], {}), "maturity": loads(r["maturity"], {}), "diff": loads(r["diff"], {}),
                  "verification": loads(r["verification"], {})})
    else:
        mat = loads(r["maturity"], {})
        d["maturity_overall"] = mat.get("overall")
        d["change_count"] = (loads(r["diff"], {}) or {}).get("change_count")
    return d


def list_snapshots(conn: sqlite3.Connection, limit: int = 50) -> list[dict]:
    return [_row(r, full=False) for r in conn.execute("SELECT * FROM doddy_snapshots ORDER BY id DESC LIMIT ?", (limit,))]


def get_snapshot(conn: sqlite3.Connection, sid: int | None = None) -> dict | None:
    r = (conn.execute("SELECT * FROM doddy_snapshots WHERE id=?", (sid,)).fetchone() if sid is not None
         else conn.execute("SELECT * FROM doddy_snapshots ORDER BY id DESC LIMIT 1").fetchone())
    return _row(r) if r else None


def diff_between(conn: sqlite3.Connection, sid: int, against: int | None = None) -> dict:
    new = get_snapshot(conn, sid)
    if not new:
        return {"error": "snapshot not found"}
    if against is None:
        r = conn.execute("SELECT id FROM doddy_snapshots WHERE id<? ORDER BY id DESC LIMIT 1", (sid,)).fetchone()
        against = r[0] if r else None
    old = get_snapshot(conn, against) if against is not None else None
    d = diff_scans(old["scan"] if old else None, new["scan"], (old or {}).get("maturity"), new["maturity"],
                   ((old or {}).get("verification") or {}).get("capabilities"), (new.get("verification") or {}).get("capabilities"))
    return {"from": against, "to": sid, **d}


def record_snapshot(conn: sqlite3.Connection, inventory: dict, idx: RepoIndex | None = None, *, force: bool = False,
                    mention_patterns: dict[str, str] | None = None) -> dict:
    """Scan (read-only), verify the inventory, score maturity and store a snapshot row.

    A new row is inserted when the content fingerprint differs from the latest
    snapshot (or `force`); an identical re-scan only bumps `verified_at`."""
    idx = idx if idx is not None else index_repo()
    scan = scan_from_index(idx)
    ver = verify_inventory(inventory, idx, scan) if scan.get("available") else {"capabilities": [], "findings": [], "counts": {}}
    if mention_patterns:
        ver["mentions"] = repo_mentions(idx, mention_patterns)
    mat = maturity(scan)
    fp = fingerprint(scan, inventory, mention_patterns)
    prev = conn.execute("SELECT * FROM doddy_snapshots ORDER BY id DESC LIMIT 1").fetchone()
    now = now_iso()
    if prev is not None and prev["fingerprint"] == fp and not force:
        conn.execute("UPDATE doddy_snapshots SET verified_at=? WHERE id=?", (now, prev["id"]))
        return {"snapshot_id": prev["id"], "inserted": False, "unchanged": True, "fingerprint": fp, "commit": scan.get("commit"),
                "available": scan.get("available"), "summary": _summary(scan), "maturity_overall": mat.get("overall")}
    old_scan = loads(prev["scan"], {}) if prev is not None else None
    diff = diff_scans(old_scan, scan, loads(prev["maturity"], {}) if prev is not None else None, mat,
                      (loads(prev["verification"], {}) or {}).get("capabilities") if prev is not None else None, ver.get("capabilities"))
    commit = scan.get("commit") or inventory.get("commit") or "unknown"
    with tx(conn):
        sid = conn.execute("""INSERT INTO doddy_snapshots(commit_sha, analysed_at, inventory, scan, created_at, fingerprint, scanner_version,
                              maturity, diff, verification, verified_at) VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
                           (commit, inventory.get("analysed_at") or now, dumps(inventory), dumps(scan), now, fp, SCANNER_VERSION,
                            dumps(mat), dumps(diff), dumps(ver), now)).lastrowid
    return {"snapshot_id": sid, "inserted": True, "unchanged": False, "fingerprint": fp, "commit": commit,
            "available": scan.get("available"), "summary": _summary(scan), "maturity_overall": mat.get("overall"),
            "diff": {k: diff.get(k) for k in ("baseline", "comparable", "change_count", "note")},
            "verification_counts": ver.get("counts")}


def evidence_classes(conn: sqlite3.Connection) -> dict[str, dict]:
    """Latest per-capability evidence keyed by inventory capability id."""
    s = get_snapshot(conn)
    caps = ((s or {}).get("verification") or {}).get("capabilities") or []
    return {c["id"]: c for c in caps}


_ = (math, field)
