"""Pluggable source-discovery providers.

Each provider implements `search(conn, query, limit) -> list[Item]` and declares
cost and the kind of evidence it returns. The research pipeline picks
providers per task type (see research/pipeline.py). Providers that need
credentials report `available() == False` instead of failing.

Implemented (all public, documented endpoints used within their published
limits): Hacker News stories + comments (Algolia API), arXiv (export API),
OpenAlex (scholarly works), GitHub (repositories, issues, releases, repo stats),
Apple App Store (iTunes Search API + public customer-review RSS feed), vendor
RSS/Atom feeds with auto-discovery, primary web pages (main-text extraction),
PyPI/npm download statistics, and Exa (optional key).
Reddit and Google Play need authorised API access and stay disabled; scraping
them would violate their terms."""
from __future__ import annotations

import re
import sqlite3
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from datetime import datetime, timezone
from urllib.parse import quote_plus

import warnings

import httpx

warnings.filterwarnings("ignore", message=".*SOCKS support.*")

from ..config import settings
from ..fetch import FetchError, fetch, reg_domain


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
                            _strip_html(h.get("story_text") or ""), "discussion", self.name,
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


class HNComments(Provider):
    """User voice: first-person comments, which is where complaints and unmet needs surface."""
    name, evidence_kind = "hn_comments", "user_comment"

    def search(self, conn, query, limit=10):
        import json
        url = f"https://hn.algolia.com/api/v1/search_by_date?query={quote_plus(query)}&tags=comment&hitsPerPage={limit}"
        out = []
        for h in json.loads(fetch(conn, url, use_conditional=False).body).get("hits", []):
            text = _strip_html(h.get("comment_text") or "")
            if len(text) < 40:
                continue
            out.append(Item(f"https://news.ycombinator.com/item?id={h['objectID']}", f"Comment on: {h.get('story_title') or 'HN'}",
                            (h.get("created_at") or "")[:10], text[:3000], "user_comment", self.name,
                            {"story_url": h.get("story_url"), "author_hash": stable_author(h.get("author"))}))
        return out


class OpenAlex(Provider):
    """Peer-reviewed and preprint literature with citation counts (complements arXiv recency)."""
    name, evidence_kind = "openalex", "paper"

    def search(self, conn, query, limit=10):
        import json
        url = (f"https://api.openalex.org/works?search={quote_plus(' '.join(_terms(query, 6)))}&per-page={limit}"
               "&filter=from_publication_date:2023-01-01&sort=relevance_score:desc")
        out = []
        for w in json.loads(fetch(conn, url, use_conditional=False).body).get("results", []):
            inv = w.get("abstract_inverted_index") or {}
            words = sorted(((p, t) for t, ps in inv.items() for p in ps))
            abstract = " ".join(t for _, t in words)
            link = (w.get("primary_location") or {}).get("landing_page_url") or w.get("doi") or w.get("id")
            out.append(Item(link, w.get("display_name") or "", w.get("publication_date"), abstract[:3000], "paper", self.name,
                            {"openalex_id": w.get("id"), "doi": w.get("doi"), "cited_by": w.get("cited_by_count"),
                             "venue": ((w.get("primary_location") or {}).get("source") or {}).get("display_name"),
                             "authors": [a["author"]["display_name"] for a in (w.get("authorships") or [])[:6]]}))
        return out


class GitHubIssues(Provider):
    """Bug reports and feature requests on open-source agents (developer-user voice)."""
    name, evidence_kind = "github_issues", "issue"

    def search(self, conn, query, limit=10):
        import json
        url = f"https://api.github.com/search/issues?q={quote_plus(' '.join(_terms(query, 5)) + ' is:issue')}&sort=created&order=desc&per_page={limit}"
        data = json.loads(fetch(conn, url, headers=GitHub()._headers(), use_conditional=False).body)
        return [Item(i["html_url"], i.get("title") or "", (i.get("created_at") or "")[:10], (i.get("body") or "")[:3000], "issue",
                     self.name, {"repo": "/".join(i["html_url"].split("/")[3:5]), "comments": i.get("comments"),
                                 "reactions": (i.get("reactions") or {}).get("total_count"), "state": i.get("state"),
                                 "labels": [l.get("name") for l in i.get("labels", [])]})
                for i in data.get("items", [])]


class AppStore(Provider):
    """Apple's public iTunes Search API and customer-review RSS feed (consumer apps)."""
    name, evidence_kind = "app_store", "app"

    def search(self, conn, query, limit=10, country="us"):
        import json
        url = f"https://itunes.apple.com/search?term={quote_plus(query)}&entity=software&limit={limit}&country={country}"
        out = []
        for a in json.loads(fetch(conn, url, use_conditional=False).body).get("results", []):
            out.append(Item(a.get("trackViewUrl", "").split("?")[0], a.get("trackName") or "", (a.get("currentVersionReleaseDate") or "")[:10],
                            f"{a.get('description', '')[:2000]}\nRelease notes: {a.get('releaseNotes', '')[:800]}", "app", self.name,
                            {"app_id": a.get("trackId"), "seller": a.get("sellerName"), "rating": a.get("averageUserRating"),
                             "ratings": a.get("userRatingCount"), "version": a.get("version"), "price": a.get("formattedPrice"),
                             "genre": a.get("primaryGenreName"), "bundle": a.get("bundleId")}))
        return out

    def reviews(self, conn, app_id: int, country="us", pages=1) -> list[Item]:
        import json
        out = []
        for page in range(1, pages + 1):
            url = f"https://itunes.apple.com/{country}/rss/customerreviews/page={page}/id={app_id}/sortby=mostrecent/json"
            feed = json.loads(fetch(conn, url, use_conditional=False).body).get("feed", {})
            for e in feed.get("entry", []) or []:
                if "im:rating" not in e:
                    continue  # first entry can be the app itself
                rid = e.get("id", {}).get("label")
                text = f"{e.get('title', {}).get('label', '')}. {e.get('content', {}).get('label', '')}"
                out.append(Item(f"https://apps.apple.com/{country}/app/id{app_id}?see-all=reviews#review-{rid}", e.get("title", {}).get("label", ""),
                                (e.get("updated", {}).get("label") or "")[:10], text[:3000], "app_review", self.name,
                                {"rating": int(e["im:rating"]["label"]), "version": e.get("im:version", {}).get("label"),
                                 "review_id": rid, "app_id": app_id, "country": country,
                                 "author_hash": stable_author(e.get("author", {}).get("name", {}).get("label"))}))
        return out


class VendorFeed(Provider):
    """Official RSS/Atom feeds: primary sources for launches and changes."""
    name, evidence_kind = "vendor_feed", "primary"
    CANDIDATES = ("/feed", "/rss.xml", "/feed.xml", "/atom.xml", "/blog/rss.xml", "/news/rss.xml", "/blog/feed", "/index.xml")

    def search(self, conn, query, limit=10):
        return []  # feeds are monitored, not searched

    def discover(self, conn, site_url: str) -> str | None:
        from urllib.parse import urljoin, urlparse
        try:
            html = fetch(conn, site_url, retries=1, timeout=15).text[:200000]
        except FetchError:
            html = ""
        site = reg_domain(urlparse(site_url).hostname or "")
        for m in re.finditer(r"<link[^>]+>", html, re.I):
            tag = m.group(0)
            if re.search(r"application/(rss|atom)\+xml", tag, re.I):
                href = re.search(r'href=["\']([^"\']+)', tag, re.I)
                if href:
                    u = urljoin(site_url, href.group(1))
                    # a vendor page may advertise any URL: only accept feeds on the vendor's own registrable domain
                    if urlparse(u).scheme in ("http", "https") and reg_domain(urlparse(u).hostname or "") == site:
                        return u
        root = f"{urlparse(site_url).scheme}://{urlparse(site_url).netloc}"
        for path in self.CANDIDATES:
            try:
                body = fetch(conn, root + path, retries=1, timeout=15).text[:2000]
            except FetchError:
                continue
            if "<rss" in body or "<feed" in body:
                return root + path
        return None

    def read(self, conn, feed_url: str, limit=30) -> list[Item]:
        import feedparser
        parsed = feedparser.parse(fetch(conn, feed_url, retries=2).body)
        out = []
        for e in parsed.entries[:limit]:
            pub = e.get("published_parsed") or e.get("updated_parsed")
            date = f"{pub.tm_year:04d}-{pub.tm_mon:02d}-{pub.tm_mday:02d}" if pub else None
            summary = _strip_html(e.get("summary", "") or "")
            out.append(Item(e.get("link") or feed_url, e.get("title") or "", date, summary[:3000], "primary", self.name,
                            {"feed": feed_url}))
        return out


class WebPage(Provider):
    """Fetch a single page and extract its main text (primary-source verification)."""
    name, evidence_kind = "web_page", "web"

    def search(self, conn, query, limit=10):
        return []

    def read(self, conn, url: str) -> Item | None:
        import trafilatura
        r = fetch(conn, url, retries=2, timeout=25)
        text = (trafilatura.extract(r.text, include_comments=False, include_tables=False, favor_precision=True)
                or trafilatura.extract(r.text, include_comments=False, include_tables=True) or "")
        meta = trafilatura.extract_metadata(r.text)
        if not text:
            return None
        return Item(url, (meta.title if meta and meta.title else url), (meta.date if meta else None), text[:20000], "web", self.name,
                    {"sitename": meta.sitename if meta else None})


def repo_stats(conn, repo: str) -> dict:
    """Repository statistics. Uses the search endpoint (works for any public repo even
    under repository-scoped tokens); /repos/{repo} is used when our own token is set."""
    import json
    r = None
    if settings.github_token:
        try:
            r = json.loads(fetch(conn, f"https://api.github.com/repos/{repo}", headers=GitHub()._headers(), use_conditional=False).body)
        except FetchError:
            r = None
    if r is None:
        try:
            items = json.loads(fetch(conn, f"https://api.github.com/search/repositories?q=repo:{quote_plus(repo)}",
                                     headers=GitHub()._headers(), use_conditional=False).body).get("items", [])
        except FetchError as e:
            if "HTTP 422" in str(e):  # GitHub: "cannot be searched" = renamed, moved, deleted or private
                raise LookupError(f"repository {repo} cannot be found (renamed, moved, deleted or private)") from e
            raise
        if not items:
            raise LookupError(f"repository {repo} not found")
        r = items[0]
    return {"stars": r.get("stargazers_count"), "forks": r.get("forks_count"), "open_issues": r.get("open_issues_count"),
            "pushed_at": r.get("pushed_at"), "archived": r.get("archived"), "license": (r.get("license") or {}).get("spdx_id"),
            "html_url": r.get("html_url")}


def package_downloads(conn, ecosystem: str, package: str) -> float | None:
    import json
    if ecosystem == "pypi":
        d = json.loads(fetch(conn, f"https://pypistats.org/api/packages/{package.lower()}/recent", use_conditional=False).body)
        return float(d["data"]["last_week"])
    if ecosystem == "npm":
        d = json.loads(fetch(conn, f"https://api.npmjs.org/downloads/point/last-week/{package}", use_conditional=False).body)
        return float(d["downloads"])
    return None


def _strip_html(s: str) -> str:
    import html as _h
    return _h.unescape(re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", s))).strip()


def stable_author(name: str | None) -> str | None:
    """Authors of public posts are pseudonymised with a keyed hash (HMAC, server-side secret), so a pseudonym
    cannot be reversed by hashing candidate usernames. We analyse content, not people."""
    import hmac
    from ..config import pseudonym_key
    return hmac.new(pseudonym_key(), name.encode(), "sha256").hexdigest()[:12] if name else None


# Provider state (e.g. "a key reached Exa through the environment proxy") lives in the meta table, cached here.
_STATE: dict[str, dict] = {}


def load_state(conn: sqlite3.Connection) -> dict[str, dict]:
    import json
    for k, v in conn.execute("SELECT key, value FROM meta WHERE key LIKE 'provider_state:%'"):
        _STATE[k.split(":", 1)[1]] = json.loads(v)
    return _STATE


def set_state(conn: sqlite3.Connection, name: str, status: str, detail: str) -> dict:
    import json
    from ..db import now_iso
    prev = _STATE.get(name) or {}
    st = {"status": status, "detail": detail[:500], "checked_at": now_iso(),
          "verified_at": now_iso() if status == "verified" else prev.get("verified_at")}
    conn.execute("INSERT INTO meta(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                 (f"provider_state:{name}", json.dumps(st)))
    _STATE[name] = st
    return st


class Exa(Provider):
    """Exa web search. The key comes from EXA_API_KEY, or from a network secret the environment's proxy injects into
    requests to api.exa.ai (header x-api-key); in that case we send a placeholder the proxy replaces, and Exa is
    enabled only after `check()` has seen a real answer. Without a key Exa answers 401 or 402 (an offer to pay per
    request with x402); both count as "no key". This application never pays for a request on its own."""
    name, evidence_kind, cost_per_query_usd = "exa", "web", 0.005
    needs = ("Exa API key: set EXA_API_KEY, or save it as a network secret for api.exa.ai (header x-api-key), "
             "then run `python -m doddy_os check-providers`")
    URL = "https://api.exa.ai/search"
    PLACEHOLDER = "injected-by-environment-proxy"
    NO_KEY = {401: "no_key", 402: "payment_required", 403: "no_key"}

    def mode(self) -> str | None:
        if settings.exa_api_key:
            return "env_key"
        return "proxy_secret" if (_STATE.get("exa") or {}).get("status") == "verified" else None

    def available(self):
        return self.mode() is not None

    def describe(self) -> dict:
        return {**super().describe(), "mode": self.mode(), "state": _STATE.get("exa")}

    def _post(self, body: dict, timeout: float = 60) -> httpx.Response:
        return httpx.post(self.URL, headers={"x-api-key": settings.exa_api_key or self.PLACEHOLDER}, json=body, timeout=timeout)

    def _no_key(self, conn, r: httpx.Response) -> dict:
        status = self.NO_KEY[r.status_code]
        why = ("Exa asked for payment per request (HTTP 402, x402); no key reached it. Nothing was paid."
               if status == "payment_required" else f"Exa rejected the request (HTTP {r.status_code}): no valid key reached it.")
        return set_state(conn, "exa", status, why)

    def check(self, conn) -> dict:
        """One minimal search (1 result, no contents) to see whether a key reaches Exa. Costs one request on that key."""
        try:
            r = self._post({"query": "personal AI agent", "numResults": 1}, timeout=30)
        except httpx.HTTPError as e:
            return set_state(conn, "exa", "error", f"{type(e).__name__}: {e}")
        if r.status_code in self.NO_KEY:
            return self._no_key(conn, r)
        if r.status_code == 200 and isinstance(r.json().get("results"), list):
            return set_state(conn, "exa", "verified", f"key accepted ({'EXA_API_KEY' if settings.exa_api_key else 'proxy network secret'})")
        return set_state(conn, "exa", "error", f"unexpected HTTP {r.status_code}")

    def search(self, conn, query, limit=10):
        if not self.available():
            return []
        r = self._post({"query": query, "numResults": limit, "contents": {"text": {"maxCharacters": 3000}}})
        if r.status_code in self.NO_KEY:  # key removed or expired: stop using Exa until a check passes again
            raise RuntimeError(self._no_key(conn, r)["detail"])
        r.raise_for_status()
        return [Item(x["url"], x.get("title") or x["url"], (x.get("publishedDate") or "")[:10] or None, x.get("text") or "",
                     "web", self.name, {"score": x.get("score")}) for x in r.json().get("results", [])]


def check_providers(conn: sqlite3.Connection) -> dict:
    """Checks the providers that need credentials. Only Exa today."""
    load_state(conn)
    return {"exa": PROVIDERS["exa"].check(conn)}


class Disabled(Provider):
    def __init__(self, name, needs, kind):
        self.name, self.needs, self.evidence_kind = name, needs, kind

    def available(self):
        return False

    def search(self, conn, query, limit=10):
        return []


PROVIDERS: dict[str, Provider] = {p.name: p for p in [
    HackerNews(), HNComments(), Arxiv(), OpenAlex(), GitHub(), GitHubIssues(), AppStore(), VendorFeed(), WebPage(), Exa(),
    Disabled("reddit", "Reddit Data API OAuth client (authorised use only)", "discussion"),
    Disabled("google_play_reviews", "Google Play Developer API (own apps) or licensed dataset", "review"),
    Disabled("product_hunt", "Product Hunt API token", "launch"),
]}


STOP = {"the", "and", "for", "with", "what", "how", "are", "which", "open", "source", "implementation", "natural", "language",
        "does", "did", "should", "could", "would", "that", "this", "from", "into", "about", "have", "has", "its", "their", "our",
        "who", "why", "when", "where", "most", "more", "any", "all", "can", "will", "been", "recently", "track", "they"}


def _terms(q: str, n: int = 4) -> list[str]:
    q = re.sub(r"[^\w\s\-]", " ", q)
    words = [w for w in q.split() if len(w) > 2 and w.lower() not in STOP]
    return words[:n] or [q.strip()]


def now_date() -> str:
    return datetime.now(timezone.utc).date().isoformat()
