"""PAEval connector: imports every documented structured export plus product
history pages. Original identifiers (product ids, fact ids, report ids, study
ids) are preserved as entity slugs and observation keys.

PAEval asks that third-party scores be cited to their original evaluators; we
keep each score on its own scale with its URL and never combine scales."""
from __future__ import annotations

import csv
import html
import io
import json
import re
import sqlite3
from typing import Any

from ..config import settings
from ..db import dumps, now_iso, tx
from ..fetch import FetchError, fetch
from ..intel.taxonomy import FAILURE_MODES, classify_failures, classify_themes, polarity_of
from ..store import (CATEGORY_BY_TIER, add_edge, close_missing_observations, finish_run, index_doc,
                     record_change, record_observation, slugify, start_run, upsert_entity, upsert_source)

ORIGIN = "paeval"
DATA_FILES = [
    "products.json", "facts.csv", "sources.csv", "scores.csv", "taxonomy.json", "community-feedback.json",
    "supplemental-evaluations.json", "benchmark-coverage.json", "index-method.json", "personal-agent-eval.json",
    "assistant-benchmark.json", "micro1.json", "superclue-xclaw.json", "continual-learning.csv", "proactive-research.csv",
]
DOMAIN_LABELS = {
    "autonomy": "Autonomy & background work", "execution": "Execution environments",
    "communication": "Calls, messages & identity", "integrations": "Connectors & tools",
    "memory": "Memory & personalization", "interaction": "Channels & interfaces", "work": "Research & deliverables",
    "transactions": "Transactions & bookings", "collaboration": "Collaboration & parallelism",
    "reliability": "Reliability & recovery", "privacy_security": "Permissions, security & data",
    "positioning": "Positioning & scope", "access": "Regions, eligibility & access", "pricing": "Pricing & quotas",
    "evaluation": "External evaluations & observations",
}
BENCHMARK_NAMES = {
    "assistant-benchmark": "Assistant Benchmark", "micro1": "micro1 PersonalAgentBench",
    "personal-agent-eval": "PersonalAgentEval", "superclue-xclaw": "SuperCLUE XClaw",
}


def _url(name: str) -> str:
    return f"{settings.paeval_base}/data/{name}" if not name.startswith("http") else name


def load_files(conn: sqlite3.Connection | None, local_dir: str | None = None) -> dict[str, Any]:
    """Fetch (or read from a local directory) every export. Missing files are reported, not fatal."""
    out: dict[str, Any] = {"_meta": {"fetched": [], "missing": [], "unchanged": []}}
    for name in DATA_FILES:
        try:
            if local_dir:
                with open(f"{local_dir}/{name}", "rb") as fh:
                    body = fh.read()
                changed = True
            else:
                r = fetch(conn, _url(name))
                body, changed = r.body, r.changed
        except (FileNotFoundError, FetchError) as e:
            out["_meta"]["missing"].append(f"{name}: {e}")
            continue
        text = body.decode("utf-8-sig", errors="replace")
        out[name] = json.loads(text) if name.endswith(".json") else list(csv.DictReader(io.StringIO(text)))
        out["_meta"]["fetched"].append(name)
        if not changed:
            out["_meta"]["unchanged"].append(name)
    return out


def ingest(conn: sqlite3.Connection, local_dir: str | None = None, force: bool = False) -> dict:
    baseline = not conn.execute("SELECT 1 FROM ingest_runs WHERE connector='paeval' AND status='succeeded'").fetchone()
    run_id = start_run(conn, "paeval")
    stats: dict[str, Any] = {"baseline": baseline}
    try:
        files = load_files(conn, local_dir)
        stats["files"] = files["_meta"]
        if not force and not local_dir and files["_meta"]["fetched"] and \
                set(files["_meta"]["unchanged"]) == set(files["_meta"]["fetched"]):
            stats["skipped"] = "all exports unchanged (content fingerprints match)"
            finish_run(conn, run_id, "succeeded", stats)
            return stats
        with tx(conn):
            if "taxonomy.json" in files:
                _ingest_taxonomy(conn, files["taxonomy.json"])
            if "sources.csv" in files:
                stats["sources"] = _ingest_sources(conn, files["sources.csv"])
            if "products.json" in files:
                stats.update(_ingest_products(conn, files["products.json"], run_id))
            if "facts.csv" in files:
                stats.update(_ingest_facts(conn, files["facts.csv"], run_id))
            if "scores.csv" in files:
                stats["scores"] = _ingest_scores(conn, files["scores.csv"], files.get("benchmark-coverage.json"), run_id)
            if "community-feedback.json" in files:
                stats["feedback"] = _ingest_feedback(conn, files["community-feedback.json"])
            if "supplemental-evaluations.json" in files:
                stats["studies"] = _ingest_studies(conn, files["supplemental-evaluations.json"])
            stats["benchmark_docs"] = _ingest_benchmark_docs(conn, files)
            for name, track in (("continual-learning.csv", "continual-learning"), ("proactive-research.csv", "proactive")):
                if name in files:
                    stats[f"papers_{track}"] = _ingest_papers(conn, files[name], track)
            conn.execute("INSERT OR REPLACE INTO meta(key,value) VALUES('paeval_as_of',?)",
                         ((files.get("products.json") or {}).get("as_of", ""),))
        finish_run(conn, run_id, "succeeded", stats)
    except Exception as e:  # recorded, then re-raised so the job system can retry
        finish_run(conn, run_id, "failed", stats, error=repr(e))
        raise
    return stats


def _ingest_taxonomy(conn, tax: dict) -> None:
    for dom_id, label, desc in tax.get("capability_domains", []):
        upsert_entity(conn, "capability", dom_id, label, {"description": desc, "kind": "capability_domain"}, origin=ORIGIN)
    for dom_id, label in tax.get("info_domains", []):
        upsert_entity(conn, "capability", dom_id, label, {"kind": "info_domain"}, origin=ORIGIN)
    conn.execute("INSERT OR REPLACE INTO meta(key,value) VALUES('paeval_taxonomy',?)", (dumps(tax),))


def _ingest_sources(conn, rows: list[dict]) -> int:
    for r in rows:
        if r.get("url"):
            upsert_source(conn, r["url"], title=r.get("title"), kind=r.get("kind"),
                          published_at=r.get("published_or_updated"), retrieved_at=r.get("retrieved"), origin=ORIGIN)
    return len(rows)


def _ingest_products(conn, data: dict, run_id: int) -> dict:
    as_of = data.get("as_of")
    n = 0
    seen: set[str] = set()
    for p in data.get("products", []):
        n += 1
        vendor = (p.get("vendor") or "Unknown").strip()
        company_id = upsert_entity(conn, "company", slugify(vendor), vendor, {"region": p.get("region")}, origin=ORIGIN)
        attrs = {
            "vendor": vendor, "region": p.get("region"), "group": p.get("group"), "product_type": p.get("type"),
            "profiled": p.get("profiled"), "official_urls": p.get("official_urls", []), "tiers": p.get("tiers", {}),
            "price": p.get("price"), "domains": p.get("domains", {}), "fact_count": p.get("facts", 0),
            "paeval_url": f"{settings.paeval_base}/products/{p['id']}", "paeval_id": p["id"],
            "scores": p.get("scores", {}), "as_of": as_of,
        }
        aliases = [p["name"], re.sub(r"\(.*?\)", "", p["name"])]
        pid = upsert_entity(conn, "product", p["id"], p["name"], attrs, origin=ORIGIN, aliases=aliases)
        add_edge(conn, pid, company_id, "made_by", origin=ORIGIN)
        for u in p.get("official_urls", []):
            upsert_source(conn, u, kind="official_product_page", origin=ORIGIN)
        if p.get("price"):
            key = f"paeval:{p['id']}:price"
            seen.add(key)
            record_observation(conn, pid, "pricing", key, p["price"], category="vendor_claim", tier="official",
                               status="documented", origin=ORIGIN, as_of=as_of, run_id=run_id,
                               source_urls=[attrs["paeval_url"]], significance=0.8)
        for dom, info in (p.get("domains") or {}).items():
            if info.get("status"):
                key = f"paeval:{p['id']}:domain:{dom}"
                seen.add(key)
                record_observation(conn, pid, f"domain:{dom}", key, info, category="third_party_report", tier="reported",
                                   status=info["status"], origin=ORIGIN, as_of=as_of, run_id=run_id,
                                   source_urls=[attrs["paeval_url"]], significance=0.6)
                add_edge(conn, pid, f"capability:{dom}", "has_capability", origin=ORIGIN,
                         weight=1.0 if info["status"] in ("verified", "documented") else 0.5, attrs={"status": info["status"]})
        body = " ".join(filter(None, [p.get("type"), vendor, p.get("group"), p.get("price"), p.get("region")]))
        index_doc(conn, "product", pid, p["name"], body, tags=" ".join(attrs["domains"].keys()))
    removed = close_missing_observations(conn, ORIGIN, seen, run_id, attribute_prefix="domain:") + \
        close_missing_observations(conn, ORIGIN, seen, run_id, attribute_prefix="pricing")
    return {"products": n, "product_obs_removed": removed}


def _ingest_facts(conn, rows: list[dict], run_id: int) -> dict:
    seen: set[str] = set()
    counts = {"added": 0, "changed": 0, "unchanged": 0}
    for r in rows:
        pid = f"product:{r['product_id']}"
        if not conn.execute("SELECT 1 FROM entities WHERE id=?", (pid,)).fetchone():
            upsert_entity(conn, "product", r["product_id"], r["product_id"], {"profiled": False}, origin=ORIGIN)
        key = f"paeval:fact:{r['fact_id']}"
        seen.add(key)
        urls = [u for u in (r.get("source_urls") or "").split() if u.startswith("http")]
        for u in urls:
            upsert_source(conn, u, origin=ORIGIN)
        tier = r.get("tier") or "unresolved"
        res = record_observation(
            conn, pid, f"capability:{r['domain']}/{r['topic']}", key, r["value"],
            category=CATEGORY_BY_TIER.get(tier, "unknown"), status=r.get("status"), tier=tier,
            source_urls=urls, as_of=r.get("as_of"), origin=ORIGIN, run_id=run_id,
            extra={"raw_status": r.get("raw_availability"), "raw_evidence_type": r.get("raw_evidence_type"),
                   "domain": r["domain"], "topic": r["topic"], "fact_id": r["fact_id"]},
            significance=0.7 if r.get("status") in ("verified", "documented") else 0.5,
        )
        counts[res] += 1
        index_doc(conn, "fact", key, f"{r['product_id']} · {DOMAIN_LABELS.get(r['domain'], r['domain'])} · {r['topic']}",
                  r["value"], tags=f"{r['domain']} {r.get('status')} {tier}")
    counts["removed"] = close_missing_observations(conn, ORIGIN, seen, run_id, attribute_prefix="capability:")
    return {"facts": counts}


def _ingest_scores(conn, rows: list[dict], coverage: dict | None, run_id: int) -> dict:
    ts = now_iso()
    c = {"added": 0, "unchanged": 0, "changed": 0}
    for b in (coverage or {}).get("sources", []):
        upsert_entity(conn, "benchmark", b["id"], b.get("name") or b["id"],
                      {"metric": b.get("metric"), "sample": b.get("sample"), "url": b.get("publisher_url"),
                       "retrieved_at": b.get("retrieved_at"), "scored_products": len(b.get("product_ids", []))},
                      origin=ORIGIN)
    for r in rows:
        bid = r["source"]
        bent = upsert_entity(conn, "benchmark", bid, BENCHMARK_NAMES.get(bid, bid), {}, origin=ORIGIN)
        pid = f"product:{r['product_id']}"
        if not conn.execute("SELECT 1 FROM entities WHERE id=?", (pid,)).fetchone():
            upsert_entity(conn, "product", r["product_id"], r.get("product") or r["product_id"], {"profiled": False}, origin=ORIGIN)
        add_edge(conn, pid, bent, "evaluated_by", origin=ORIGIN)
        f = lambda k: float(r[k]) if r.get(k) not in (None, "") else None  # noqa: E731
        vh = dumps([r.get("value"), r.get("rank"), r.get("coverage"), r.get("ci95_low"), r.get("ci95_high"), r.get("batch")])
        cur = conn.execute("SELECT id, value_hash, display FROM scores WHERE product_id=? AND benchmark_id=? AND COALESCE(batch,'')=? AND valid_to IS NULL",
                           (r["product_id"], bid, r.get("batch") or "")).fetchone()
        if cur and cur["value_hash"] == vh:
            c["unchanged"] += 1
            continue
        if cur:
            conn.execute("UPDATE scores SET valid_to=? WHERE id=?", (ts, cur["id"]))
            c["changed"] += 1
        else:
            c["added"] += 1
        conn.execute(
            """INSERT INTO scores(product_id,benchmark_id,value,display,scale,rank,coverage,ci_low,ci_high,batch,url,retrieved,
               valid_from,value_hash,origin) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (r["product_id"], bid, f("value"), r.get("value"), r.get("scale"), int(r["rank"]) if r.get("rank") else None,
             r.get("coverage"), f("ci95_low"), f("ci95_high"), r.get("batch") or None, r.get("url"), r.get("retrieved"),
             ts, vh, ORIGIN),
        )
        record_change(conn, pid, f"score:{bid}", "changed" if cur else "added",
                      old=cur["display"] if cur else None, new=f"{r.get('value')} ({r.get('scale')})",
                      origin=ORIGIN, run_id=run_id, source_urls=[r.get("url")] if r.get("url") else [],
                      significance=0.8, event_date=r.get("retrieved"))
        if r.get("url"):
            upsert_source(conn, r["url"], kind="evaluations", retrieved_at=r.get("retrieved"), origin=ORIGIN)
    return c


def _ingest_feedback(conn, data: dict) -> dict:
    ts = now_iso()
    new = 0
    reports = data.get("reports", [])
    for r in reports:
        text = " ".join(filter(None, [r.get("topic"), r.get("summary"), r.get("context")]))
        pol = polarity_of(r.get("sentiment"))
        themes = classify_themes(text)
        fms = classify_failures(text, polarity=pol)
        exists = conn.execute("SELECT 1 FROM feedback WHERE id=?", (r["id"],)).fetchone()
        conn.execute(
            """INSERT INTO feedback(id,product_id,platform,source_type,community,author,date,url,topic,sentiment,polarity,summary,
               context,evidence,relationship,themes,failure_modes,origin,checked_at,first_seen) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
               ON CONFLICT(id) DO UPDATE SET topic=excluded.topic, sentiment=excluded.sentiment, polarity=excluded.polarity,
               summary=excluded.summary, context=excluded.context, evidence=excluded.evidence, themes=excluded.themes,
               failure_modes=excluded.failure_modes, checked_at=excluded.checked_at""",
            (r["id"], r.get("product_id"), r.get("platform"), r.get("source_type"), r.get("subreddit") or r.get("community"),
             r.get("author"), r.get("date"), r.get("url"), r.get("topic"), r.get("sentiment"), pol, r.get("summary"),
             r.get("context"), r.get("evidence"), r.get("relationship"), dumps(themes), dumps(fms), ORIGIN,
             r.get("checked_at"), ts),
        )
        if not exists:
            new += 1
            if r.get("product_id"):
                record_change(conn, f"product:{r['product_id']}", "feedback", "event", key=r["id"],
                              new=f"[{r.get('sentiment')}] {r.get('topic')}", origin=ORIGIN,
                              source_urls=[r["url"]] if r.get("url") else [], significance=0.4,
                              event_date=r.get("date") or r.get("checked_at"))
        if r.get("url"):
            upsert_source(conn, r["url"], title=r.get("topic"), kind=f"community_{(r.get('platform') or '').lower()}", origin=ORIGIN)
        index_doc(conn, "feedback", r["id"], r.get("topic") or "", text, tags=" ".join(themes + fms))
    # failure-mode entities + product→failure edges (weighted by report count)
    for fm in FAILURE_MODES:
        upsert_entity(conn, "failure_mode", fm["id"], fm["name"],
                      {k: fm[k] for k in ("root_causes", "mitigations", "regression_tests")}, origin="taxonomy")
    conn.execute("DELETE FROM edges WHERE rel='exhibits_failure' AND origin=?", (ORIGIN,))
    agg: dict[tuple[str, str], int] = {}
    for row in conn.execute("SELECT product_id, failure_modes FROM feedback WHERE product_id IS NOT NULL"):
        for fm in json.loads(row[1]):
            agg[(row[0], fm)] = agg.get((row[0], fm), 0) + 1
    for (pid, fm), cnt in agg.items():
        add_edge(conn, f"product:{pid}", f"failure_mode:{fm}", "exhibits_failure", origin=ORIGIN, weight=cnt)
    conn.execute("INSERT OR REPLACE INTO meta(key,value) VALUES('paeval_feedback_method',?)",
                 (dumps({"method": data.get("method"), "search_runs": data.get("search_runs"),
                         "reddit_discovery": data.get("reddit_discovery")}),))
    return {"reports": len(reports), "new": new}


def _ingest_studies(conn, data: dict) -> int:
    ts = now_iso()
    for s in data.get("studies", []):
        did = f"study:{s['id']}"
        body = " ".join(filter(None, [s.get("summary"), s.get("sample"), s.get("method"), s.get("use"),
                                      " ".join(s.get("limits") or [])]))
        conn.execute(
            """INSERT INTO documents(id,kind,title,url,authors,published,venue,track,topic,summary,body,attrs,origin,first_seen,last_seen)
               VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET title=excluded.title, url=excluded.url,
               summary=excluded.summary, body=excluded.body, attrs=excluded.attrs, last_seen=excluded.last_seen""",
            (did, "study", s.get("name") or s["id"], s.get("url"), s.get("publisher"), s.get("published_at"),
             s.get("publisher"), s.get("level"), s.get("family"), s.get("summary"), body,
             dumps({k: s.get(k) for k in ("product_ids", "sample", "method", "use", "limits", "tables", "languages", "level")}),
             ORIGIN, ts, ts),
        )
        bent = upsert_entity(conn, "benchmark", s["id"], s.get("name") or s["id"],
                             {"level": s.get("level"), "url": s.get("url"), "publisher": s.get("publisher"),
                              "kind": "specialist_study"}, origin=ORIGIN)
        for pid in s.get("product_ids") or []:
            add_edge(conn, f"product:{pid}", bent, "evaluated_by", origin=ORIGIN, weight=0.5)
        if s.get("url"):
            upsert_source(conn, s["url"], title=s.get("name"), kind=s.get("level") or "evaluations",
                          published_at=s.get("published_at"), origin=ORIGIN)
        index_doc(conn, "document", did, s.get("name") or s["id"], body, tags="study " + (s.get("level") or ""))
    return len(data.get("studies", []))


def _ingest_benchmark_docs(conn, files: dict) -> int:
    ts = now_iso()
    n = 0
    for name in ("personal-agent-eval.json", "micro1.json", "superclue-xclaw.json", "assistant-benchmark.json",
                 "index-method.json", "benchmark-coverage.json"):
        d = files.get(name)
        if not isinstance(d, dict):
            continue
        bid = name.removesuffix(".json")
        title = d.get("name") or {"assistant-benchmark": "Assistant Benchmark", "index-method": "PAEval Index draft method",
                                  "benchmark-coverage": "Benchmark coverage & overlap"}.get(bid, bid)
        summary = d.get("method") or (d.get("methodology") or {}).get("summary") if isinstance(d.get("methodology"), dict) else d.get("method")
        caveats = d.get("caveats") or []
        body = " ".join([str(summary or ""), " ".join(c if isinstance(c, str) else json.dumps(c) for c in caveats)])
        conn.execute(
            """INSERT INTO documents(id,kind,title,url,authors,published,venue,track,topic,summary,body,attrs,origin,first_seen,last_seen)
               VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET summary=excluded.summary, body=excluded.body,
               attrs=excluded.attrs, last_seen=excluded.last_seen""",
            (f"benchmark:{bid}", "methodology" if bid in ("index-method", "benchmark-coverage") else "benchmark", title,
             d.get("url") or _url(name), d.get("publisher"), d.get("published_at") or d.get("snapshot_date") or d.get("as_of"),
             d.get("publisher"), None, "evaluation", str(summary or "")[:2000], body[:20000],
             dumps(d)[:400000], ORIGIN, ts, ts),
        )
        index_doc(conn, "document", f"benchmark:{bid}", title, body[:5000], tags="benchmark methodology")
        n += 1
    return n


def _ingest_papers(conn, rows: list[dict], track: str) -> int:
    ts = now_iso()
    for r in rows:
        rid = r.get("id") or r.get("﻿id") or r.get("url")
        did = rid if ":" in rid else f"arxiv:{rid}"
        conn.execute(
            """INSERT INTO documents(id,kind,title,url,authors,published,venue,track,topic,summary,body,attrs,origin,first_seen,last_seen)
               VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET title=excluded.title, last_seen=excluded.last_seen,
               topic=CASE WHEN documents.topic LIKE '%'||excluded.topic||'%' THEN documents.topic ELSE documents.topic||','||excluded.topic END""",
            (did, "paper", r.get("title", ""), r.get("url"), r.get("authors"), r.get("date"), r.get("source"), r.get("track"),
             track, r.get("type"), None,
             dumps({"doi": r.get("doi"), "revision": r.get("revision"), "added": r.get("added"), "scope": r.get("scope"),
                    "origin": r.get("origin")}), ORIGIN, ts, ts),
        )
        if r.get("url"):
            upsert_source(conn, r["url"], title=r.get("title"), kind="research", published_at=r.get("date"), origin=ORIGIN)
        index_doc(conn, "document", did, r.get("title", ""), " ".join(filter(None, [r.get("authors"), r.get("track"), r.get("type"), r.get("scope")])),
                  tags=f"paper {track}")
    return len(rows)


# --------------------------------------------------------------------------- product history pages
_ENTRY_RE = re.compile(r'<li class="history-entry" id="([^"]+)">(.*?)</li>', re.S)
_GROUP_RE = re.compile(r'<section class="history-group" id="product-([a-z]+)"(.*?)</section>', re.S)


def _strip(s: str) -> str:
    return html.unescape(re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", s))).strip()


def parse_history(page: str) -> list[dict]:
    events = []
    for group, chunk in _GROUP_RE.findall(page):
        for hid, body in _ENTRY_RE.findall(chunk):
            dt = re.search(r'<time datetime="([^"]+)"', body)
            tag = re.search(r'<span class="tag">(.*?)</span>', body)
            title = re.search(r"<h4>(.*?)</h4>", body, re.S)
            paras = re.findall(r"<p>(.*?)</p>", body, re.S)
            scope = re.search(r'<p class="small muted">(.*?)</p>', body, re.S)
            links = [(html.unescape(u), _strip(t)) for u, t in re.findall(r'<a href="(https?://[^"]+)"[^>]*>(.*?)</a>', body, re.S)]
            events.append({
                "id": hid, "group": group, "date": dt.group(1)[:10] if dt else None, "tag": _strip(tag.group(1)) if tag else None,
                "title": _strip(title.group(1)) if title else hid, "summary": " ".join(_strip(p) for p in paras),
                "scope": _strip(scope.group(1)) if scope else None, "links": links,
            })
    return events


def ingest_history(conn: sqlite3.Connection, product_ids: list[str] | None = None, checkpoint: dict | None = None,
                   on_progress=None) -> dict:
    """Crawl product pages for source-linked history events (milestones, releases, news)."""
    baseline = not conn.execute("SELECT 1 FROM ingest_runs WHERE connector='paeval_history' AND status IN ('succeeded','partial')").fetchone()
    run_id = start_run(conn, "paeval_history")
    if product_ids is None:
        product_ids = [r[0].split(":", 1)[1] for r in conn.execute(
            "SELECT id FROM entities WHERE type='product' AND json_extract(attrs,'$.profiled')=1 AND origin='paeval' ORDER BY id")]
    done = set((checkpoint or {}).get("done", []))
    stats = {"pages": 0, "skipped_unchanged": 0, "events_new": 0, "errors": [], "baseline": baseline}
    for pid in product_ids:
        if pid in done:
            continue
        try:
            r = fetch(conn, f"{settings.paeval_base}/products/{pid}")
        except FetchError as e:
            stats["errors"].append(f"{pid}: {e}")
            continue
        stats["pages"] += 1
        known = conn.execute("SELECT COUNT(*) FROM observations WHERE entity_id=? AND attribute LIKE 'event:%'",
                             (f"product:{pid}",)).fetchone()[0]
        if not r.changed and known:
            stats["skipped_unchanged"] += 1
        else:
            with tx(conn):
                for ev in parse_history(r.text):
                    official = ev["group"] in ("milestone", "release")
                    urls = [u for u, _ in ev["links"]]
                    res = record_observation(
                        conn, f"product:{pid}", f"event:{ev['group']}", f"paeval:history:{ev['id']}",
                        {"title": ev["title"], "summary": ev["summary"], "tag": ev["tag"], "scope": ev["scope"], "links": ev["links"]},
                        category="vendor_claim" if official else "third_party_report",
                        tier="official" if official else "reported", status="documented", as_of=ev["date"],
                        source_urls=urls, origin="paeval_history", run_id=run_id, significance=0.75)
                    if res == "added":
                        stats["events_new"] += 1
                    for u, t in ev["links"]:
                        upsert_source(conn, u, title=t, kind="official_release_notes" if official else "news",
                                      published_at=ev["date"], origin="paeval_history")
                    index_doc(conn, "event", f"paeval:history:{ev['id']}", ev["title"], ev["summary"], tags=f"{pid} {ev['group']} {ev['tag'] or ''}")
        done.add(pid)
        if on_progress:
            on_progress({"done": sorted(done)})
    finish_run(conn, run_id, "succeeded" if not stats["errors"] else "partial", stats)
    return stats
