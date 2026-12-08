"""Polite HTTP fetching with content fingerprints and a shared raw cache.

* Per-host minimum interval (politeness) and bounded retries with backoff.
* Conditional requests (ETag / Last-Modified) where servers support them.
* Every body is fingerprinted; unchanged content is reported so connectors can
  skip re-processing (incremental ingestion).
* Fetched content is untrusted data: it is stored and parsed, never executed or
  treated as instructions.
* SSRF guard: URLs come from external content (feed discovery, links), so only
  http(s) to public addresses is fetched; every redirect hop is re-checked and
  bodies are streamed with a size cap.
"""
from __future__ import annotations

import hashlib
import ipaddress
import re
import socket
import sqlite3
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urljoin, urlparse

import httpx

from .config import settings
from .db import now_iso

_host_lock = threading.Lock()
_host_last: dict[str, float] = {}
MIN_INTERVAL_S = {"paeval.com": 1.2, "hn.algolia.com": 0.5, "export.arxiv.org": 3.5, "api.github.com": 1.0,
                  "api.openalex.org": 0.3, "itunes.apple.com": 4.0, "pypistats.org": 2.0, "api.npmjs.org": 0.5}


MAX_BYTES = 10 * 1024 * 1024
MAX_REDIRECTS = 5
_HOST_RX = re.compile(r"[a-z0-9.-]{1,253}")


class FetchError(RuntimeError):
    pass


class UnsafeURL(FetchError):
    """A URL that must not be fetched (non-http scheme, private/internal address)."""


def check_url(url: str) -> str:
    """Return the lower-cased hostname if the URL is safe to fetch, else raise UnsafeURL."""
    p = urlparse(url)
    if p.scheme not in ("http", "https"):
        raise UnsafeURL(f"scheme not allowed: {p.scheme!r}")
    host = (p.hostname or "").lower().rstrip(".")
    if not host or not _HOST_RX.fullmatch(host) or ".." in host or host.startswith(".") or host == "localhost" or host.endswith((".localhost", ".internal", ".local")):
        raise UnsafeURL(f"host not allowed: {host!r}")
    try:
        addrs = {ipaddress.ip_address(host)}
    except ValueError:
        try:
            addrs = {ipaddress.ip_address(a[4][0].split("%")[0]) for a in socket.getaddrinfo(host, p.port or 443, proto=socket.IPPROTO_TCP)}
        except socket.gaierror as e:
            raise FetchError(f"cannot resolve {host}: {e}") from e
    bad = [a for a in addrs if not a.is_global or a.is_multicast]
    if bad:
        raise UnsafeURL(f"{host} resolves to non-public address {bad[0]}")
    return host


@dataclass
class FetchResult:
    url: str
    status: int
    body: bytes
    content_hash: str
    changed: bool
    from_cache: bool = False
    final_url: str | None = None  # where redirects ended (None: no redirect, or served from cache)

    @property
    def text(self) -> str:
        return self.body.decode("utf-8", errors="replace")


def _polite_wait(host: str) -> None:
    gap = MIN_INTERVAL_S.get(host, 1.0)
    with _host_lock:
        last = _host_last.get(host, 0.0)
        wait = last + gap - time.monotonic()
        _host_last[host] = max(time.monotonic(), last + gap)
    if wait > 0:
        time.sleep(wait)


def _is_bot_challenge(resp: httpx.Response, body: bytes) -> bool:
    return resp.status_code in (403, 429) and (
        "security checkpoint" in body[:3000].decode("utf-8", "replace").lower() or resp.status_code == 429
    )


def fetch(conn: sqlite3.Connection | None, url: str, *, retries: int = 4, timeout: float = 30.0,
          headers: dict | None = None, use_conditional: bool = True) -> FetchResult:
    host = check_url(url)
    h = {"User-Agent": settings.user_agent, "Accept": "*/*"} | (headers or {})
    prev = None
    if conn is not None and use_conditional:
        prev = conn.execute(
            "SELECT content_hash, path, etag, last_modified FROM raw_snapshots WHERE url=? AND status=200 ORDER BY id DESC LIMIT 1",
            (url,),
        ).fetchone()
        if prev and prev["etag"]:
            h["If-None-Match"] = prev["etag"]
        if prev and prev["last_modified"]:
            h["If-Modified-Since"] = prev["last_modified"]
    last_err: Exception | None = None
    for attempt in range(retries):
        _polite_wait(host)
        try:
            resp, body = _get(url, h, timeout)
        except httpx.HTTPError as e:  # network failure → retry with backoff
            last_err = e
            time.sleep(min(30, 2 ** attempt))
            continue
        if resp.status_code == 304 and prev and prev["path"] and Path(prev["path"]).exists():
            body = Path(prev["path"]).read_bytes()
            _record(conn, url, 200, prev["content_hash"], prev["path"], prev["etag"], prev["last_modified"], False)
            return FetchResult(url, 200, body, prev["content_hash"], False, from_cache=True,
                               final_url=str(resp.url) if str(resp.url) != url else None)
        if _is_bot_challenge(resp, body) or resp.status_code >= 500:
            last_err = FetchError(f"{resp.status_code} from {url}")
            time.sleep(min(30, 3 * (attempt + 1)))
            continue
        ch = hashlib.sha256(body).hexdigest()
        changed = not (prev and prev["content_hash"] == ch)
        path = None
        if resp.status_code == 200:
            d = settings.raw_dir / host
            d.mkdir(parents=True, exist_ok=True)
            path = str(d / f"{ch[:32]}")
            if not Path(path).exists():
                Path(path).write_bytes(body)
        _record(conn, url, resp.status_code, ch, path, resp.headers.get("etag"), resp.headers.get("last-modified"), changed)
        if resp.status_code != 200:
            raise FetchError(f"HTTP {resp.status_code} for {url}")
        return FetchResult(url, 200, body, ch, changed, final_url=str(resp.url) if str(resp.url) != url else None)
    raise FetchError(f"giving up on {url}: {last_err}")


def _get(url: str, headers: dict, timeout: float) -> tuple[httpx.Response, bytes]:
    """GET with manual redirects (each hop re-checked by check_url) and a streamed size cap."""
    with httpx.Client(timeout=timeout, follow_redirects=False) as c:
        for _ in range(MAX_REDIRECTS + 1):
            with c.stream("GET", url, headers=headers) as resp:
                if resp.is_redirect and resp.headers.get("location"):
                    url = urljoin(url, resp.headers["location"])
                    check_url(url)
                    continue
                chunks, size = [], 0
                for chunk in resp.iter_bytes():
                    size += len(chunk)
                    if size > MAX_BYTES:
                        raise FetchError(f"response larger than {MAX_BYTES} bytes: {url}")
                    chunks.append(chunk)
                return resp, b"".join(chunks)
    raise FetchError(f"too many redirects: {url}")


def _record(conn, url, status, ch, path, etag, lm, changed) -> None:
    if conn is None:
        return
    if not changed and status == 200:  # unchanged content: touch the latest snapshot instead of adding a row
        cur = conn.execute("""UPDATE raw_snapshots SET fetched_at=?, etag=COALESCE(?,etag), last_modified=COALESCE(?,last_modified)
                              WHERE id=(SELECT MAX(id) FROM raw_snapshots WHERE url=? AND content_hash=?)""",
                           (now_iso(), etag, lm, url, ch))
        if cur.rowcount:
            return
    conn.execute(
        "INSERT INTO raw_snapshots(url,fetched_at,status,content_hash,path,etag,last_modified,changed) VALUES(?,?,?,?,?,?,?,?)",
        (url, now_iso(), status, ch, path, etag, lm, int(changed)),
    )


def reg_domain(host: str) -> str:
    """Registrable domain approximation (example.com, example.co.uk): the unit of source independence and of
    "the vendor's own site"."""
    parts = (host or "").lower().rstrip(".").removeprefix("www.").split(".")
    if len(parts) >= 3 and len(parts[-1]) == 2 and parts[-2] in ("co", "com", "org", "net", "gov", "ac", "edu"):
        return ".".join(parts[-3:])
    return ".".join(parts[-2:])
