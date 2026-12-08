"""Comparison landscapes: a curated set of companies compared on fixed dimensions, filled only from their own pages.

The first landscape is `agent_builders`: platforms where you create AI agents (Viktor and comparables).

How a cell is filled. Each company's listed pages are fetched (SSRF-guarded fetch, robots.txt honoured). The pages are
split into sentences, and every dimension has a precision-first pattern. A matching sentence is quoted verbatim, with
its URL, as a `vendor_claim`. A dimension with no matching sentence is recorded as "not stated on the pages checked"
(category `unknown`). That is never read as "the product lacks it". Each cell is an observation, so a change in a
vendor's wording, price or status closes the old row and is logged as a change (history is kept, never overwritten).

No model is used: the quotes are the evidence. Third-party scores are never combined into a ranking."""
from __future__ import annotations

import json
import re
import sqlite3
from pathlib import Path
from typing import Callable
from urllib.parse import urlparse
from urllib.robotparser import RobotFileParser

from ..config import ROOT, settings
from ..db import loads, now_iso, tx
from ..fetch import FetchError, fetch
from ..store import record_observation, upsert_entity, upsert_source

SEEDS = {"agent_builders": ROOT / "server" / "seed" / "agent_builders.json"}
ORIGIN = "landscape"
MAX_QUOTES = 3
I = re.I


def _rx(p: str, flags: int = I) -> re.Pattern:
    return re.compile(p, flags)


# (id, label, what a match means, pattern). Patterns are deliberately narrow: a false "stated" is worse than a missed one.
DIMENSIONS: list[tuple[str, str, str, re.Pattern]] = [
    ("describe_to_build", "Set up by describing it",
     "The vendor says you describe the work, agent, automation or app in plain language and it is set up or done for you.",
     _rx(r"\bdescribe (the work|the (goal|task|job|agent|workflow|automation)|what you (want|need)|your (workflow|task|process|agent))\b"
         r"[^.]{0,80}\b(plain[- ](english|language)|natural[- ]language|builds?|sets? (it )?up|creates?|configures?|deploys?|codes?|does)\b"
         r"|\btell (me|it|us|\w+) what you (want|need)\b[^.]{0,40}\bplain[- ](english|language)\b"
         r"|\b(create|build|set up|make)s? [^.]{0,40}\b(agents?|automations?|workflows?|apps?)\b[^.]{0,30}\b(using|in|with|from) "
         r"(plain[- ](english|language)|natural[- ]language|a (simple |single )?(prompt|description))"
         r"|\banything you can describe\b|\bif you can describe it\b")),
    ("visual_builder", "Visual or low-code builder", "The vendor describes a visual (drag-and-drop, canvas, graphical) or low-code builder.",
     _rx(r"\bdrag[- ]and[- ]drop\b|\bvisual (builder|editor|canvas|workflow)s?\b|\bgraphical interface\b|\blow[- ]code (agent )?builder\b|\bvisual canvas\b")),
    ("lives_in_chat", "Works inside team chat", "The vendor says you work with the agent inside Slack, Microsoft Teams or Google Chat (not merely an integration).",
     _rx(r"\b(employee|agent|teammate|coworker|co-worker|assistant)s? (in|inside) (your )?(slack|microsoft teams|teams|google chat)\b"
         r"|\b(right |directly )?inside (your )?(slack|microsoft teams|teams)\b|\blives? in (your )?(slack|teams|microsoft teams)\b"
         r"|\b(slack|teams)[- ](native|first)\b|\badd (\w+ )?to (your )?(slack|microsoft teams|teams)\b"
         r"|@ ?mention (an? |your )?agents? in (any |a )?(slack )?(channel|thread)|@\w+ in any thread\b"
         r"|\bwherever your team (already )?works\b[^.]{0,20}\b(slack|teams)\b"
         r"|\b(approve|hand off|reply|respond|chat|talk)\w*\b[^.]{0,40}\bfrom (slack|teams|microsoft teams)\b")),
    ("integrations", "Integrations (vendor's count)", "The largest number of integrations/apps/connectors the vendor states.",
     _rx(r"(?P<n>\d[\d,.]*\s?[kK]?)\s?\+?\s*(?:pre-?built |native |app |data |pre-?built data )?(integrations|apps|tools|connectors)\b")),
    ("triggers", "Runs on schedules or triggers", "The vendor says agents run on a schedule, recurring basis, events or triggers.",
     _rx(r"\bon a schedule\b|\bschedules? (&|and) triggers\b|\bscheduled (tasks?|runs?|agents?|workflows?|jobs?)\b|\brecurring\b"
         r"|\bevery (morning|monday|hour)\b|\b(event|time)[- ]based\b|\b(automated |event )?triggers?\b|\bwebhooks?\b")),
    ("memory", "Memory / learns over time", "The vendor says the agent has memory or learns from use.",
     _rx(r"\b(long[- ]term |persistent )?memory\b|\bremembers\b|\blearns (from|your|over time|how|as)\b|\blearn over time\b")),
    ("browser_computer", "Browser or computer use", "The vendor says the agent can operate a browser or a computer.",
     _rx(r"\bcomputer[- ]use\b|\bbrowser (agent|automation|use)\b|\b(use|uses|control|controls|operate|operates) (a|the|your) (web )?browser\b"
         r"|\bbrowses? the web\b|\bcontrols? your (computer|desktop)\b")),
    ("mcp", "MCP support", "The vendor mentions the Model Context Protocol (MCP).", _rx(r"\bMCP\b|model context protocol", 0)),
    ("human_approval", "Human approval steps", "The vendor describes approval or human-in-the-loop steps.",
     _rx(r"\bhuman[- ]in[- ]the[- ]loop\b|\b(asks?|waits?) for (your )?(approval|sign[- ]off|confirmation)\b|\bapprov(al|als|e) (before|steps?|flows?|rules?)\b"
         r"|\brequires? (human )?approval\b|\bneeds? (your )?(approval|sign[- ]off)\b|\bask for approval\b|\bhuman approval\b")),
    ("self_host_open", "Self-host or open source", "The vendor says the product can be self-hosted, runs on your own machine, or is itself open source.",
     _rx(r"\bself[- ]?host(ed|ing|able)?\b|\bon[- ]prem(ise|ises)?\b|\bruns? (locally|on your (own )?(computer|machine|server|infrastructure))\b"
         r"|\bfree and open[- ]source\b|\b(is|are|it's|fully|100%) open[- ]source\b|\bopen[- ]source (platform|project|software|agent|assistant)\b")),
    ("model_choice", "Several AI models", "The vendor says it uses or lets you choose among several models or model providers.",
     _rx(r"\b(choose|pick|switch|select|bring your own)\b[^.]{0,20}\b(llms?|models?|model providers?)\b"
         r"|\b(any|multiple|all (the )?major|every major|\d+\+?) (frontier |ai |leading |llm )?(models?|llms?)\b(?! charges| costs| fees)"
         r"|\b(gpt|openai)\b[^.]{0,60}\b(claude|anthropic|gemini)\b|\b(claude|anthropic)\b[^.]{0,60}\b(gpt|openai|gemini|google)\b")),
    ("compliance", "Security certifications", "The vendor names a security/compliance certification or regime.",
     _rx(r"\bSOC ?2\b|\bISO ?27001\b|\bHIPAA\b|\bGDPR\b", 0)),
    ("free_start", "Free plan or trial", "The vendor states a free plan, free trial, free credits or a $0 start.",
     _rx(r"\bfree (plan|tier|forever|trial|credits)\b|\btry (it |\w+ )?(for )?free\b|\b(get )?start(ed)? (for )?free\b|\bfor free\b"
         r"|\$0(?![.,]\d)\b|\bfree to (start|use|try)\b|\bfree forever\b")),
    ("entry_price", "Lowest plan price", "The lowest per-month, per-user or per-seat plan price stated on the vendor's pages.",
     _rx(r"(?P<cur>[$€£])\s?(?P<amt>\d+(?:[.,]\d{1,2})?)\s*(?:USD\s*)?(?:/|per|a)\s*(?:pack\s*/\s*)?(?P<unit>mo\b|month|user|seat|member)")),
    ("lifecycle", "Lifecycle notice", "A shutdown, wind-down, sunset or rename notice on the vendor's own page.",
     _rx(r"\bhas shut down\b|\bshut down in\b|\bshutting down\b|\bwinding down\b|\bno longer be available\b"
         r"|\bsunset(ting)?\b|\bhas been discontinued\b|\bend of life\b|\bis now (?-i:[A-Z][A-Za-z]+)\b(?! (available|live|in|open|generally))")),
]
PLAN_WORDS = re.compile(r"\b(free|starter|start|pro|plus|team|teams|business|basic|standard|premium|individual|personal|core|growth|"
                        r"price|priced|plan|plans|license|licence|enterprise|scale|max|ultra|essentials?)\b", I)
TESTIMONIAL = re.compile(r"[“”]|^[\"']|\b(my (app|team|company|business|clients?|workflow|life|day)|I was able|I've been|I have been|I can kick|we've been|changed how (I|we)|game[- ]?changer)\b", I)


DIM_IDS = [d[0] for d in DIMENSIONS]


def seed(landscape: str = "agent_builders") -> dict:
    return json.loads(Path(SEEDS[landscape]).read_text())


def entity_id(c: dict) -> str:
    return c.get("entity_id") or f"platform:{c['slug']}"


def ensure_entities(conn: sqlite3.Connection, landscape: str = "agent_builders") -> list[dict]:
    """Companies are `platform` entities (or an existing PAEval product when listed), tagged with the landscape."""
    sd = seed(landscape)
    out = []
    for c in sd["companies"]:
        eid = entity_id(c)
        etype, slug = eid.split(":", 1)
        row = conn.execute("SELECT name, attrs FROM entities WHERE id=?", (eid,)).fetchone()
        attrs = loads(row["attrs"], {}) if row else {}
        lands = sorted({*attrs.get("landscapes", []), landscape})
        upsert_entity(conn, etype, slug, row["name"] if row else c["name"],
                      {"landscapes": lands, "landscape_pages": {**attrs.get("landscape_pages", {}), landscape: c["pages"]},
                       "official_url": attrs.get("official_url") or c["pages"][0], "maker": c.get("maker"), "platform_kind": c.get("kind")},
                      origin=f"seed:{landscape}", aliases=[c["name"]])
        out.append({**c, "id": eid})
    return out


# ------------------------------------------------------------------------------------------------ page reading
def _robots_allows(conn, url: str, cache: dict) -> bool:
    u = urlparse(url)
    base = f"{u.scheme}://{u.netloc}"
    if base not in cache:
        rp = RobotFileParser()
        try:
            rp.parse(fetch(conn, base + "/robots.txt", retries=1, timeout=15).text.splitlines())
        except FetchError:
            rp.parse([])  # no robots.txt (or unreachable): no restriction published
        cache[base] = rp
    return cache[base].can_fetch(settings.user_agent, url)


def page_text(body_text: str, url: str) -> str:
    if url.endswith((".md", ".txt")):
        return body_text
    import trafilatura
    return (trafilatura.extract(body_text, include_comments=False, include_tables=True, favor_recall=True) or "")


def _sentences(text: str) -> list[str]:
    out = []
    for line in text.splitlines():
        line = re.sub(r"\s+", " ", line.replace("|", " ")).strip(" -*#>")
        if len(line) < 8:
            continue
        for s in re.split(r"(?<=[.!?])\s+(?=[A-Z0-9$€£])", line):
            s = s.strip()
            if 8 <= len(s) <= 400:
                out.append(s)
    return out


def _num(s: str) -> int | None:
    s = s.strip().lower().replace(",", "")
    mult = 1000 if s.endswith("k") else 1
    s = s.rstrip("k").strip()
    try:
        return int(float(s) * mult)
    except ValueError:
        return None


def _is_plan_line(s: str) -> bool:
    """A price is a plan price when it sits on a short line or next to a plan word, not inside an add-on or a worked example."""
    return len(s) <= 40 or bool(PLAN_WORDS.search(s[:120]))


def assess(pages: list[tuple[str, str]]) -> dict[str, dict]:
    """pages: [(url, text)] → {dimension: {stated, value, quotes:[{text,url,testimonial?}], testimonial_only}}. Pure (tested directly).

    Customer testimonials shown on the vendor's page count only when the vendor's own copy says nothing, and are flagged."""
    res = {d: {"stated": False, "value": None, "quotes": []} for d in DIM_IDS}
    side: dict[str, list[dict]] = {d: [] for d in DIM_IDS}  # testimonial matches, used as a labelled fallback
    seen: set[str] = set()
    for url, text in pages:
        for s in _sentences(text):
            key = s.lower()
            if key in seen:
                continue
            seen.add(key)
            testimonial = bool(TESTIMONIAL.search(s))
            for did, _label, _desc, rx in DIMENSIONS:
                m = rx.search(s)
                if not m:
                    continue
                cell = res[did]
                if did == "integrations":
                    n = _num(m.group("n"))
                    if not n or n < 5 or testimonial:  # "3 apps" in a plan table is a quota, not the integration catalogue
                        continue
                    if cell["value"] is None or n > cell["value"]:
                        cell["value"] = n
                        cell["quotes"] = [{"text": s[:300], "url": url}] + [q for q in cell["quotes"] if q["url"] != url][:MAX_QUOTES - 1]
                    cell["stated"] = True
                    continue
                if did == "entry_price":
                    if testimonial or not _is_plan_line(s):
                        continue
                    amounts = [(float(x.group("amt").replace(",", ".")), x.group("cur"), x.group("unit")) for x in rx.finditer(s)]
                    amounts = [a for a in amounts if a[0] > 0]
                    if not amounts:
                        continue
                    lo = min(amounts)
                    if cell["value"] is None or lo[0] < cell["value"]["amount"]:
                        cell["value"] = {"amount": lo[0], "currency": lo[1], "per": {"mo": "month"}.get(lo[2].lower(), lo[2].lower())}
                        cell["quotes"] = [{"text": s[:300], "url": url}] + cell["quotes"][:MAX_QUOTES - 1]
                    cell["stated"] = True
                    continue
                if testimonial:
                    side[did].append({"text": s[:300], "url": url, "testimonial": True})
                    continue
                cell["stated"] = True
                if len(cell["quotes"]) < MAX_QUOTES:
                    cell["quotes"].append({"text": s[:300], "url": url})
    for did, cell in res.items():
        cell["testimonial_only"] = False
        if not cell["stated"] and side[did]:
            cell.update(stated=True, testimonial_only=True, quotes=side[did][:MAX_QUOTES])
    return res


# ------------------------------------------------------------------------------------------------ refresh
def refresh(conn: sqlite3.Connection, landscape: str = "agent_builders", only: list[str] | None = None,
            heartbeat: Callable[[], None] | None = None) -> dict:
    companies = ensure_entities(conn, landscape)
    robots: dict = {}
    summary = {"landscape": landscape, "companies": 0, "pages_ok": 0, "pages_failed": 0, "robots_disallowed": 0,
               "added": 0, "changed": 0, "unchanged": 0, "skipped_no_pages": [], "at": now_iso()}
    for c in companies:
        if only and c["slug"] not in only:
            continue
        if heartbeat:
            heartbeat()
        pages, checked = [], []
        for url in c["pages"]:
            try:
                if not _robots_allows(conn, url, robots):
                    checked.append({"url": url, "status": "robots_disallowed"})
                    summary["robots_disallowed"] += 1
                    continue
                r = fetch(conn, url, retries=2, timeout=25)
                text = page_text(r.text, url)
                checked.append({"url": url, "status": "ok", "chars": len(text)})
                pages.append((url, text))
                summary["pages_ok"] += 1
            except FetchError as e:
                checked.append({"url": url, "status": "error", "detail": str(e)[:200]})
                summary["pages_failed"] += 1
        summary["companies"] += 1
        if not pages:  # nothing read: keep the previous observations rather than record "not stated"
            summary["skipped_no_pages"].append(c["slug"])
            continue
        cells = assess(pages)
        ok_urls = [u for u, _ in pages]
        with tx(conn):
            for u in ok_urls:
                upsert_source(conn, u, kind="primary", origin=ORIGIN)
            for did, cell in cells.items():
                key = f"{landscape}:{did}"
                prev = conn.execute("SELECT value FROM observations WHERE entity_id=? AND key=? AND valid_to IS NULL",
                                    (c["id"], key)).fetchone()
                pv = loads(prev["value"], {}) if prev else {}
                flip = (pv.get("stated"), pv.get("value")) != (cell["stated"], cell["value"])
                st = record_observation(
                    conn, c["id"], f"landscape.{landscape}", key, cell,
                    category="vendor_claim" if cell["stated"] else "unknown", origin=ORIGIN, status="stated" if cell["stated"] else "not_stated",
                    source_urls=sorted({q["url"] for q in cell["quotes"]}) if cell["stated"] else ok_urls, as_of=now_iso()[:10],
                    extra={"pages_checked": checked}, significance=(0.7 if did == "lifecycle" else 0.55) if flip else 0.15)
                summary[st] += 1
            record_observation(conn, c["id"], f"landscape.{landscape}", f"{landscape}:_coverage",
                               {"pages": [{k: v for k, v in p.items() if k != "chars"} for p in checked]},
                               category="independent_observation", origin=ORIGIN, as_of=now_iso()[:10], significance=0.1,
                               source_urls=ok_urls, extra={"chars": {p["url"]: p.get("chars") for p in checked}})
    return summary


# ------------------------------------------------------------------------------------------------ read model
def matrix(conn: sqlite3.Connection, landscape: str = "agent_builders") -> dict:
    sd = seed(landscape)
    companies = []
    last = None
    for c in sd["companies"]:
        eid = entity_id(c)
        cells, coverage = {}, None
        for r in conn.execute("""SELECT key, value, category, status, source_urls, as_of, valid_from FROM observations
                                 WHERE entity_id=? AND key LIKE ? AND valid_to IS NULL""", (eid, f"{landscape}:%")):
            dim = r["key"].split(":", 1)[1]
            v = loads(r["value"], {})
            if dim == "_coverage":
                coverage = v.get("pages")
                continue
            cells[dim] = {**v, "category": r["category"], "as_of": r["as_of"], "since": r["valid_from"], "source_urls": loads(r["source_urls"], [])}
            last = max(last or "", r["valid_from"])
        changes = conn.execute("""SELECT COUNT(*) FROM changes WHERE entity_id=? AND key LIKE ? AND change_type='changed'""",
                               (eid, f"{landscape}:%")).fetchone()[0]
        companies.append({"id": eid, "slug": c["slug"], "name": c["name"], "maker": c.get("maker"), "kind": c.get("kind"),
                          "pages": c["pages"], "coverage": coverage, "cells": cells, "changes": changes,
                          "stated": sum(1 for d in DIM_IDS if (cells.get(d) or {}).get("stated"))})
    return {"landscape": landscape, "title": sd["title"], "selection": sd["selection"], "discovered_via": sd["discovered_via"],
            "dimensions": [{"id": d, "label": lbl, "description": desc} for d, lbl, desc, _ in DIMENSIONS],
            "companies": companies, "last_observed": last,
            "note": "Each filled cell quotes the vendor's own page (vendor_claim). A dash means the pages checked did not state it; it does "
                    "not mean the product lacks it. No model was used and nothing is scored or ranked."}


def changes(conn: sqlite3.Connection, landscape: str = "agent_builders", limit: int = 100) -> list[dict]:
    from ..db import rows
    return rows(conn.execute("""SELECT c.entity_id, e.name, c.key, c.change_type, c.old_value, c.new_value, c.significance, c.detected_at, c.source_urls
                                FROM changes c JOIN entities e ON e.id=c.entity_id WHERE c.key LIKE ? AND c.key != ?
                                AND NOT (c.change_type='added' AND c.new_value LIKE '[not\\_stated]%' ESCAPE '\\')
                                ORDER BY c.id DESC LIMIT ?""", (f"{landscape}:%", f"{landscape}:_coverage", min(limit, 500))),
                ("source_urls",))
