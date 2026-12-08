"""Dynamic research micro-agents.

A micro-agent is a short-lived role instance created by the planner for one
research question: a role (what kind of evidence it hunts), the providers it
may use, the queries it runs and a call budget. Roles are configuration, not
processes; the pipeline runs role instances concurrently (I/O bound) and
reallocates the remaining budget to roles that are still yielding new sources.

Design adopted from open-source deep-research systems (planner → parallel
searchers → reviewer in GPT-Researcher/open_deep_research; perspective-guided
questioning in STORM; breadth/depth recursion in dzhng/deep-research) but kept
deterministic, checkpointed and model-optional. See ADR-0006."""
from __future__ import annotations

import sqlite3
from dataclasses import dataclass, field

from ..connectors.providers import PROVIDERS, _terms, load_state

ROLES: dict[str, dict] = {
    "primary_hunter": {"label": "Primary-source hunter", "providers": ["vendor_feed", "web_page"],
                       "why": "official feeds and pages of the subject: the strongest evidence for launches, pricing and capabilities"},
    "news_scout": {"label": "News & launch scout", "providers": ["hackernews", "exa"],
                   "why": "third-party coverage, launches and discussion"},
    "user_voice": {"label": "User-voice miner", "providers": ["hn_comments", "github_issues"],
                   "why": "first-person complaints, workarounds and wishes"},
    "app_scout": {"label": "App-store scout", "providers": ["app_store"],
                  "why": "consumer apps, ratings, versions and release notes"},
    "science_scout": {"label": "Science scout", "providers": ["arxiv", "openalex"],
                      "why": "recent preprints and cited literature"},
    "oss_scout": {"label": "Open-source scout", "providers": ["github", "github_issues"],
                  "why": "implementations, adoption and maintenance signals"},
    "skeptic": {"label": "Skeptic", "providers": ["hn_comments", "hackernews"],
                "why": "deliberately searches for failures, criticism and disconfirming evidence",
                "templates": ["{subject} problems", "{subject} not working", "{subject} disappointed", "{subject} privacy"]},
}
CONSUMER = ["user_voice", "skeptic", "app_scout"]
TECH = ["science_scout", "oss_scout", "user_voice"]
MARKET = ["news_scout", "primary_hunter", "app_scout"]
AREA_ROLES: dict[str, list[str]] = {
    "competitor_discovery": ["news_scout", "app_scout", "oss_scout"],
    "competitor_architecture": ["primary_hunter", "news_scout", "oss_scout", "science_scout"],
    "product_development": ["primary_hunter", "news_scout", "app_scout", "skeptic"],
    "predictive_ci": ["primary_hunter", "news_scout"],
    "consumer_complaints": CONSUMER, "consumer_demand": ["user_voice", "app_scout", "news_scout"],
    "jtbd": ["user_voice", "news_scout"], "market_gaps": ["user_voice", "news_scout", "app_scout"],
    "adoption": ["app_scout", "news_scout", "user_voice"],
    "memory": TECH, "context_engineering": TECH, "proactivity": TECH, "orchestration": ["science_scout", "oss_scout"],
    "autonomous_execution": TECH, "reliability": TECH + ["skeptic"], "agent_security": TECH,
    "voice": ["oss_scout", "news_scout", "user_voice"], "mobile": ["app_scout", "news_scout", "user_voice"],
    "background_execution": ["oss_scout", "news_scout", "user_voice"], "scientific_research": ["science_scout"],
    "open_source": ["oss_scout", "news_scout"], "interoperability": ["oss_scout", "news_scout"],
    "business_models": MARKET, "funding": ["news_scout"], "distribution": ["news_scout", "app_scout"],
    "agent_economics": ["news_scout", "science_scout"], "poland_europe": ["news_scout", "app_scout", "user_voice"],
    "doddy_engineering": ["oss_scout", "science_scout"],
    "evidence_verification": ["primary_hunter", "skeptic", "news_scout"],
}
DEPTH_BUDGET = {"quick": 8, "standard": 16, "deep": 30}


@dataclass
class RoleRun:
    role: str
    providers: list[str]
    queries: list[str]
    budget: int
    yield_prior: float
    calls: int = 0
    results: int = 0
    new: int = 0
    log: list = field(default_factory=list)

    def gain(self) -> float:
        return self.new / self.results if self.results else 0.0


def provider_yield(conn: sqlite3.Connection, provider: str) -> float:
    """Historical share of new results for a provider (last 50 calls); 0.5 prior when unknown."""
    r = conn.execute("""SELECT SUM(new_results), SUM(results), COUNT(*) FROM (SELECT new_results, results FROM provider_queries
                        WHERE provider=? AND error IS NULL ORDER BY id DESC LIMIT 50)""", (provider,)).fetchone()
    if not r or not r[2] or not r[1]:
        return 0.5
    return (r[0] + 1) / (r[1] + 2)  # Laplace-smoothed


def plan(conn: sqlite3.Connection, question: dict, subject: dict | None, base_queries: list[str], depth: str = "standard",
         has_primary: bool = False) -> list[RoleRun]:
    load_state(conn)  # e.g. an Exa key verified through the environment proxy
    roles = list(AREA_ROLES.get(question["area"], ["news_scout", "user_voice"]))
    if subject and subject.get("type") == "product":
        if has_primary and "primary_hunter" not in roles:
            roles.insert(0, "primary_hunter")
        if "skeptic" not in roles:
            roles.append("skeptic")
    if not has_primary and "primary_hunter" in roles:
        roles.remove("primary_hunter")
    total = DEPTH_BUDGET.get(depth, 16)
    runs = []
    for r in roles:
        provs = [p for p in ROLES[r]["providers"] if p in PROVIDERS and PROVIDERS[p].available()]
        if not provs:
            continue
        name = (subject or {}).get("name") or " ".join(_terms(question["question"], 3))
        qs = [t.format(subject=name) for t in ROLES[r].get("templates", [])] if subject else []
        qs = (qs + base_queries) if r == "skeptic" else (base_queries + qs)
        if r in ("science_scout", "oss_scout") and subject:
            qs = [q.replace(name, "").strip() or q for q in qs]  # science/OSS search topics, not brand names
        y = sum(provider_yield(conn, p) for p in provs) / len(provs)
        runs.append(RoleRun(r, provs, list(dict.fromkeys(q for q in qs if q)), 0, y))
    if not runs:
        return []
    weights = [0.3 + r.yield_prior for r in runs]
    for r, w in zip(runs, weights):  # every role gets ≥1 call (exploration); rest proportional to prior yield
        r.budget = max(len(r.providers), int(round(total * w / sum(weights))))
    return runs
