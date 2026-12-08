"""Pluggable source-discovery providers.

Each provider implements `search(conn, query, limit) -> list[Item]` and declares
cost and the kind of evidence it returns. The research pipeline picks
providers per task type (see research/pipeline.py). Providers that need
credentials report `available() == False` instead of failing.

Implemented: Hacker News (Algolia API), arXiv (export API), GitHub (REST),
Exa (neural web search, optional key). Reddit/App Store/Play reviews need
authorised API access and are declared but disabled until credentials exist."""
from __future__ import annotations

import re
import sqlite3
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from datetime import datetime, timezone
from urllib.parse import quote_plus

import httpx

from ..config import settings
from ..fetch import FetchError, fetch


@dataclass
class Item:
    url: str
    title: str
    published: str | None
    text: str
    kind: str                      # paper | discussion | repo | release | web
    provider: str
    meta: dict = field(default_factory=dict)


class Provider:
    name = "base"
    evidence_kind = "web"
    cost_per_query_usd = 0.0
    needs = ""

    def available(self) -> bool:
        return True

    def search(self, conn: sqlite3.Connection, query: str, limit: int = 10) -> list[Item]:
        raise NotImplementedError

    def describe(self) -> dict:
        return {"name": self.name, "evidence_kind": self.evidence_kind, "available": self.available(),
                "cost_per_query_usd": self.cost_per_query_usd, "needs": self.needs}


class HackerNews(Provider):
    name, evidence_kind = "hackernews", "discussion"

    def search(self, conn, query, limit=10):
        url = f"https://hn.algolia.com/api/v1/search_by_date?query={quote_plus(query)}&tags=story&hitsPerPage={limit}"
        data = fetch(conn, url, use_conditional=False).body
        import json
        out = []
        for h in json.loads(data).get("hits", []):
            link = h.get("url") or f"https://news.ycombinator.com/item?id={h['objectID']}"
            out.append(Item(link, h.get("title") or "", (h.get("created_at") or "")[:10],
                            h.get("story_text") or "", "discussion", self.name,
                            {"points": h.get("points"), "comments": h.get("num_comments"),
                             "hn_url": f"https://news.ycombinator.com/item?id={h['objectID']}"}))
        return out


class Arxiv(Provider):
    name, evidence_kind = "arxiv", "paper"
    NS = {"a": "http://www.w3.org/2005/Atom"}

    def search(self, conn, query, limit=10):
        q = " AND ".join(f'all:"{t}"' if " " in t else f"all:{t}" for t in _terms(query))
        url = f"https://export.arxiv.org/api/query?search_query={quote_plus(q)}&sortBy=submittedDate&sortOrder=descending&max_results={limit}"
        body = fetch(conn, url, use_conditional=False).text
        if body.strip().startswith("Rate exceeded"):
            raise FetchError("arXiv rate limited")
        root = ET.fromstring(body)
        out = []
        for e in root.findall("a:entry", self.NS):
            link = (e.findtext("a:id", "", self.NS) or "").replace("http://", "https://")
            out.append(Item(link, re.sub(r"\s+", " ", e.findtext("a:title", "", self.NS)).strip(),
                            (e.findtext("a:published", "", self.NS) or "")[:10],
                            re.sub(r"\s+", " ", e.findtext("a:summary", "", self.NS)).strip(), "paper", self.name,
                            {"authors": [a.findtext("a:name", "", self.NS) for a in e.findall("a:author", self.NS)]}))
        return out


class GitHub(Provider):
    name, evidence_kind = "github", "repo"
    needs = "DOS_GITHUB_TOKEN (optional; unauthenticated calls are rate-limited)"

    def _headers(self):
        h = {"Accept": "application/vnd.github+json"}
        if settings.github_token:
            h["Authorization"] = f"Bearer {settings.github_token}"
        return h

    def search(self, conn, query, limit=10):
        url = f"https://api.github.com/search/repositories?q={quote_plus(query)}&sort=updated&per_page={limit}"
        import json
        data = json.loads(fetch(conn, url, headers=self._headers(), use_conditional=False).body)
        return [Item(r["html_url"], r["full_name"], (r.get("pushed_at") or "")[:10], r.get("description") or "", "repo",
                     self.name, {"stars": r.get("stargazers_count"), "license": (r.get("license") or {}).get("spdx_id"),
                                 "language": r.get("language"), "archived": r.get("archived"),
                                 "open_issues": r.get("open_issues_count"), "pushed_at": r.get("pushed_at")})
                for r in data.get("items", [])]

    def releases(self, conn, repo: str, limit=10) -> list[Item]:
        import json
        data = json.loads(fetch(conn, f"https://api.github.com/repos/{repo}/releases?per_page={limit}", headers=self._headers()).body)
        return [Item(r["html_url"], f"{repo} {r.get('tag_name')}", (r.get("published_at") or "")[:10], (r.get("body") or "")[:4000],
                     "release", self.name, {"tag": r.get("tag_name"), "prerelease": r.get("prerelease")}) for r in data]


class Exa(Provider):
    name, evidence_kind, cost_per_query_usd = "exa", "web", 0.005
    needs = "EXA_API_KEY"

    def available(self):
        return bool(settings.exa_api_key)

    def search(self, conn, query, limit=10):
        if not self.available():
            return []
        r = httpx.post("https://api.exa.ai/search", headers={"x-api-key": settings.exa_api_key},
                       json={"query": query, "numResults": limit, "contents": {"text": {"maxCharacters": 3000}}}, timeout=60)
        r.raise_for_status()
        return [Item(x["url"], x.get("title") or x["url"], (x.get("publishedDate") or "")[:10] or None, x.get("text") or "",
                     "web", self.name, {"score": x.get("score")}) for x in r.json().get("results", [])]


class Disabled(Provider):
    def __init__(self, name, needs, kind):
        self.name, self.needs, self.evidence_kind = name, needs, kind

    def available(self):
        return False

    def search(self, conn, query, limit=10):
        return []


PROVIDERS: dict[str, Provider] = {p.name: p for p in [
    HackerNews(), Arxiv(), GitHub(), Exa(),
    Disabled("reddit", "Reddit Data API OAuth client (authorised use only)", "discussion"),
    Disabled("app_store_reviews", "App Store Connect / authorised review data source", "review"),
    Disabled("google_play_reviews", "Google Play Developer API (own apps) or licensed dataset", "review"),
    Disabled("product_hunt", "Product Hunt API token", "launch"),
]}


def _terms(q: str) -> list[str]:
    q = re.sub(r"[^\w\s\-]", " ", q)
    stop = {"the", "and", "for", "with", "what", "how", "are", "which", "open", "source", "implementation", "natural", "language"}
    words = [w for w in q.split() if len(w) > 2 and w.lower() not in stop]
    return words[:4] or [q.strip()]


def now_date() -> str:
    return datetime.now(timezone.utc).date().isoformat()
