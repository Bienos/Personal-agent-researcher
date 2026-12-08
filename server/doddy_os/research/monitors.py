"""Continuous monitoring: independently scheduled, observable, recoverable watchers.

Each monitor is a row in `monitors` (kind:target) with its own interval,
next run, run/failure counters, last error and yield EMA. The worker enqueues a
`monitor` job per due monitor (deduplicated), so every run is a durable job
with retries, logs and a result. Failures back off exponentially; productive
monitors run more often (interval adapts to yield, clamped per kind).

Outputs land in the shared stores: documents + claims (evidence), dated event
observations (Product Evolution timeline) and metric_series (time series for
stars, downloads, app ratings, mention counts)."""
from __future__ import annotations

import json
from urllib.parse import urlparse
import re
import sqlite3
from datetime import datetime, timedelta, timezone

from .. import embed
from ..connectors.providers import PROVIDERS, package_downloads, repo_stats
from ..db import dumps, now_iso, stable_hash, tx
from ..fetch import FetchError
from ..store import add_edge, index_doc, norm_alias, record_observation, upsert_source
from . import extract as X
from . import verify as V

H = 3600
KINDS = {  # base interval, min, max (seconds)
    "vendor_feed": (6 * H, 2 * H, 48 * H), "app_store": (24 * H, 12 * H, 7 * 24 * H), "hn_mentions": (12 * H, 4 * H, 72 * H),
    "github_repo": (24 * H, 24 * H, 7 * 24 * H), "package": (24 * H, 24 * H, 7 * 24 * H), "science": (24 * H, 12 * H, 7 * 24 * H),
    "voice": (12 * H, 6 * H, 72 * H),
}
SCIENCE_TOPICS = ["personal agent long-term memory", "proactive assistant agent", "LLM agent long-horizon planning reliability",
                  "computer use agent benchmark", "agent prompt injection defense", "personal assistant agent evaluation benchmark",
                  "continual learning language model agents", "user modeling personalization LLM"]
VOICE_QUERIES = {  # first-person complaint and demand streams across all assistants (consumer intelligence)
    "complaint:memory": "assistant forgets context", "complaint:agent_errors": "AI agent booked wrong",
    "complaint:reliability": "AI agent unreliable gave up", "complaint:privacy": "AI assistant privacy creepy",
    "complaint:pricing": "AI assistant subscription too expensive", "complaint:proactive": "assistant notifications annoying",
    "demand:wish_app": "I wish there was an app that", "demand:ai_that_can": "is there an AI that can",
    "demand:assistant_would": "I want an assistant that", "demand:automate_life": "automate my life admin",
}
OSS_REPOS = ["openai/openai-agents-python", "langchain-ai/langgraph", "microsoft/autogen", "crewAIInc/crewAI", "mem0ai/mem0",
             "letta-ai/letta", "getzep/graphiti", "browser-use/browser-use", "OpenHands/OpenHands", "modelcontextprotocol/servers"]
PACKAGES = [("pypi", "openai-agents"), ("pypi", "langgraph"), ("pypi", "mem0ai"), ("pypi", "letta"), ("pypi", "crewai"),
            ("pypi", "browser-use"), ("npm", "@openai/agents"), ("npm", "@modelcontextprotocol/sdk"), ("npm", "ai")]


def _ts(dt: datetime) -> str:
    return dt.replace(microsecond=0).isoformat()


def _upsert(conn, kind: str, target: str, entity_id: str | None = None, config: dict | None = None) -> bool:
    mid = f"{kind}:{target}"
    cur = conn.execute("""INSERT OR IGNORE INTO monitors(id,kind,target,entity_id,config,interval_s,next_run,created_at)
                          VALUES(?,?,?,?,?,?,?,?)""", (mid, kind, target, entity_id, dumps(config or {}), KINDS[kind][0], now_iso(), now_iso()))
    return bool(cur.rowcount)


def ensure_monitors(conn: sqlite3.Connection) -> dict:
    """Provision monitors from the knowledge base. Idempotent; never re-enables monitors a human disabled."""
    created = 0
    with tx(conn):
        for r in conn.execute("""SELECT id, name, attrs FROM entities WHERE type='product' AND (
                                   json_extract(attrs,'$.group')='Major commercial products' OR json_extract(attrs,'$.scores') != '{}'
                                   OR json_extract(attrs,'$.is_self')=1)"""):
            a = json.loads(r["attrs"])
            if a.get("is_self"):
                continue
            created += _upsert(conn, "hn_mentions", r["id"].split(":", 1)[1], r["id"], {"name": r["name"]})
            created += _upsert(conn, "app_store", r["id"].split(":", 1)[1], r["id"], {"name": r["name"], "vendor": a.get("vendor")})
            if [u for u in a.get("official_urls") or [] if "github.com" not in u]:
                created += _upsert(conn, "vendor_feed", r["id"].split(":", 1)[1], r["id"], {"name": r["name"]})
        for r in conn.execute("SELECT id, attrs FROM entities WHERE type='product'"):
            for u in json.loads(r["attrs"]).get("official_urls") or []:
                m = re.match(r"https?://github\.com/([\w.-]+/[\w.-]+)", u)
                if m:
                    created += _upsert(conn, "github_repo", m.group(1).lower().removesuffix(".git"), r["id"])
        for repo in OSS_REPOS:
            created += _upsert(conn, "github_repo", repo.lower(), None, {"curated": True})
        for eco, pkg in PACKAGES:
            created += _upsert(conn, "package", f"{eco}/{pkg}", None, {"ecosystem": eco, "package": pkg})
        for t in SCIENCE_TOPICS:
            created += _upsert(conn, "science", stable_hash(t)[:10], None, {"topic": t})
        for k, qtext in VOICE_QUERIES.items():
            created += _upsert(conn, "voice", k, None, {"query": qtext, "stream": k.split(":")[0]})
    return {"created": created, "total": conn.execute("SELECT COUNT(*) FROM monitors").fetchone()[0]}


def due(conn: sqlite3.Connection, limit: int = 8) -> list[dict]:
    return [dict(r) for r in conn.execute("SELECT * FROM monitors WHERE enabled=1 AND next_run<=? ORDER BY next_run LIMIT ?",
                                          (now_iso(), limit))]


def _entity_aliases(conn, eid: str) -> set[str]:
    return {r[0] for r in conn.execute("SELECT alias FROM entity_aliases WHERE entity_id=?", (eid,)) if len(r[0]) >= 4}


def _store_items(conn, items, *, monitor_id: str, entity_id: str | None, kind_override: str | None = None,
                 require_alias: set[str] | None = None, official=None) -> tuple[int, list[int]]:
    from .pipeline import _mentions, canonical_url
    new_docs, claim_objs = 0, []
    for it in items:
        text = f"{it.title}. {it.text}"
        if require_alias is not None and not any(f" {a} " in f" {norm_alias(text)} " for a in require_alias):
            continue
        did = f"disc:{stable_hash(canonical_url(it.url))}"
        if conn.execute("SELECT 1 FROM documents WHERE id=?", (did,)).fetchone():
            continue
        new_docs += 1
        ents = _mentions(conn, text)
        upsert_source(conn, it.url, title=it.title, kind=kind_override or it.kind, published_at=it.published, origin=it.provider)
        dkind = it.kind if it.kind in ("paper", "repo") else "discovered"
        conn.execute("""INSERT INTO documents(id,kind,title,url,authors,published,venue,track,topic,summary,body,attrs,origin,first_seen,last_seen)
                        VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                     (did, dkind, it.title, it.url, ", ".join(it.meta.get("authors", [])[:6]) or None, it.published, it.provider,
                      "monitor", monitor_id.split(":")[0], it.text[:600], it.text,
                      dumps({"meta": it.meta, "entities": ents, "monitor": monitor_id, "evidence_kind": it.kind, "subject_id": entity_id}), it.provider,
                      now_iso(), now_iso()))
        index_doc(conn, "document", did, it.title, it.text[:4000], tags=f"monitor {monitor_id.split(':')[0]} {it.kind}")
        for e in ents:
            add_edge(conn, did, e, "mentions", origin="monitor")
        claim_objs += X.extract(conn, text=it.text, title=it.title, url=it.url, kind=it.kind, published=it.published,
                                document_id=did, mentions=ents, subject_id=entity_id, official=official)
    ids = X.store(conn, claim_objs, monitor_id=monitor_id)
    return new_docs, ids


SCIENCE_TERMS = re.compile(r"\b(agents?|agentic|assistants?|llms?|language models?|chatbots?|tool[- ]use|function calling|"
                           r"conversational|dialog(ue)?|personali[sz]\w+|prompt injection|computer[- ]use|gui agent|web agent)\b", re.I)
# Tuned on 2026-12-08 from 148 analyst-labelled arXiv/OpenAlex results for the 8 science monitor topics
# (tests/fixtures/science_gate_sample.json). The old gate (similarity >= 0.35, no title rule) kept 109 of 131 relevant papers
# and 6 of 17 irrelevant ones. Topic similarity separates poorly between 0.2 and 0.45: Mem0's memory paper scored 0.345, papers
# on poker and driving 0.36-0.41. Most irrelevant results are physical-world agent research, and their titles say so.
# With the title rule and 0.2 the sample keeps 129 of 131 relevant papers and 4 of 17 irrelevant ones.
SCIENCE_MIN_SIM = 0.2
SCIENCE_OFF_DOMAIN = re.compile(r"\b(robot\w*|embodi\w*|uavs?|drones?|airspace|autonomous driving|self-driving|vehicles?|agricultur\w*|"
                                r"locomotion|vlas?|world[- ]model\w*)\b", re.I)


def science_keep(title: str, sim: float | None) -> bool:
    """The title and similarity part of the gate (the agent-terms check runs first). sim is None without embeddings."""
    return not SCIENCE_OFF_DOMAIN.search(title or "") and (sim is None or sim >= SCIENCE_MIN_SIM)


def science_gate(topic: str, items: list, detail: dict | None = None) -> tuple[list, int]:
    """Keep papers that are about agents/assistants, are not physical-world agent research (robots, driving, drones,
    embodied agents: the title names it), and are semantically close to the monitor topic.
    Search APIs return keyword neighbours ("render", "world model") that are not about personal agents.
    `detail`, when given, receives why items were dropped and the items closest to the threshold, so the threshold
    can be re-tuned from recorded runs."""
    from .. import embed
    terms = [it for it in items if SCIENCE_TERMS.search(f"{it.title} {it.text[:1500]}")]
    sims: list[float | None] = [None] * len(terms)
    if terms and embed.available():
        vecs = embed.encode([topic] + [f"{it.title}. {it.text[:800]}" for it in terms])
        if vecs is not None:
            sims = [float(v @ vecs[0]) for v in vecs[1:]]
    keep = [it for it, sv in zip(terms, sims) if science_keep(it.title, sv)]
    if detail is not None:
        off = sum(1 for it in terms if SCIENCE_OFF_DOMAIN.search(it.title or ""))
        near = sorted(((abs(sv - SCIENCE_MIN_SIM), it.title, round(sv, 3), science_keep(it.title, sv))
                       for it, sv in zip(terms, sims) if sv is not None and not SCIENCE_OFF_DOMAIN.search(it.title or "")))[:8]
        detail.update({"min_sim": SCIENCE_MIN_SIM, "dropped_no_agent_terms": len(items) - len(terms), "dropped_off_domain": off,
                       "dropped_low_similarity": len(terms) - off - len(keep),
                       "near_threshold": [{"title": t[:160], "sim": sv, "kept": k} for _, t, sv, k in near]})
    return keep, len(items) - len(keep)


def feed_subject(conn: sqlite3.Connection, eid: str, text: str) -> str | None:
    """Subject of a vendor-feed post: the monitored product if the post names it, else the product's maker."""
    about = f" {norm_alias(text)} "
    if any(f" {a} " in about for a in _entity_aliases(conn, eid)):
        return eid
    maker = conn.execute("SELECT dst FROM edges WHERE src=? AND rel='made_by' LIMIT 1", (eid,)).fetchone()
    return maker[0] if maker else None


def run_monitor(conn: sqlite3.Connection, monitor_id: str) -> dict:
    m = conn.execute("SELECT * FROM monitors WHERE id=?", (monitor_id,)).fetchone()
    if not m:
        raise ValueError(f"unknown monitor {monitor_id}")
    m = dict(m)
    cfg = json.loads(m["config"] or "{}")
    kind, eid = m["kind"], m["entity_id"]
    res: dict = {"monitor": monitor_id, "kind": kind}
    items_total = new_items = 0
    claim_ids: list[int] = []
    official = X.official_domains(conn)
    try:
        with tx(conn):
            if kind == "vendor_feed":
                vf = PROVIDERS["vendor_feed"]
                feed = cfg.get("feed_url")
                if not feed:
                    a = json.loads(conn.execute("SELECT attrs FROM entities WHERE id=?", (eid,)).fetchone()[0])
                    own = official.get(eid, set())  # only the vendor's own domains, never third-party pages listed as references
                    sites = [u for u in a.get("official_urls") or [] if "github.com" not in u
                             and (urlparse(u).hostname or "").lower().removeprefix("www.") in own][:2]
                    for s in sites:
                        feed = vf.discover(conn, s)
                        if feed:
                            break
                    if not feed:
                        raise LookupError(f"no RSS/Atom feed discoverable from {sites}")
                    cfg["feed_url"] = feed
                items = vf.read(conn, feed, limit=20)
                items_total = len(items)
                # a vendor blog covers all of the vendor's products: a post is about this product only when it names it,
                # otherwise its subject is the maker (never silently the monitored product)
                groups: dict[str | None, list] = {}
                for it in items:
                    groups.setdefault(feed_subject(conn, eid, f"{it.title} {it.text[:1500]}"), []).append(it)
                new_items, claim_ids = 0, []
                for subj, its in groups.items():
                    n_, ids_ = _store_items(conn, its, monitor_id=monitor_id, entity_id=subj, official=official)
                    new_items += n_
                    claim_ids += ids_
                aliases = _entity_aliases(conn, eid)
                maker = conn.execute("SELECT dst FROM edges WHERE src=? AND rel='made_by' LIMIT 1", (eid,)).fetchone()
                for it in items:  # dated announcements: on the product timeline only when the post names the product
                    about = f" {norm_alias(it.title + ' ' + it.text[:1500])} "
                    target = eid if any(f" {a} " in about for a in aliases) else (maker[0] if maker else None)
                    if it.published and target:
                        if record_observation(conn, target, "event:announcement", f"feed:{stable_hash(it.url)}",
                                              {"title": it.title, "summary": it.text[:400], "tag": "official feed", "links": [[it.url, "post"]]},
                                              category="vendor_claim", tier="official", status="documented", as_of=it.published,
                                              source_urls=[it.url], origin="monitor:vendor_feed", significance=0.6) == "added":
                            res["events_added"] = res.get("events_added", 0) + 1
            elif kind == "app_store":
                ap = PROVIDERS["app_store"]
                app = None
                if cfg.get("app_id"):
                    found = ap.search(conn, cfg["name"], limit=10)
                    app = next((a for a in found if a.meta.get("app_id") == cfg["app_id"]), None)
                else:
                    vendor = norm_alias(cfg.get("vendor") or "").split(" ")[0]
                    for a in ap.search(conn, cfg["name"], limit=10):
                        if vendor and vendor in norm_alias(a.meta.get("seller") or "") and \
                                (norm_alias(cfg["name"]).split(" ")[-1] in norm_alias(a.title)):
                            app = a
                            break
                    if not app:
                        raise LookupError(f"no App Store app by '{cfg.get('vendor')}' matching '{cfg['name']}'")
                    cfg["app_id"], cfg["app_name"] = app.meta["app_id"], app.title
                if app:
                    items_total = 1
                    day = now_iso()[:10]
                    for metric, val in (("app_rating", app.meta.get("rating")), ("app_ratings_count", app.meta.get("ratings"))):
                        if val is not None:
                            conn.execute("INSERT OR REPLACE INTO metric_series(entity_id,metric,at,value,source_url) VALUES(?,?,?,?,?)",
                                         (eid, metric, day, float(val), app.url))
                    ver = app.meta.get("version")
                    if ver and record_observation(conn, eid, "event:release", f"appstore:{cfg['app_id']}:{ver}",
                                                  {"title": f"{app.title} {ver} (App Store)", "summary": app.text.split("Release notes:")[-1][:600].strip(),
                                                   "tag": "app release", "links": [[app.url, "App Store"]]},
                                                  category="vendor_claim", tier="official", status="documented", as_of=app.published,
                                                  source_urls=[app.url], origin="monitor:app_store", significance=0.5) == "added":
                        new_items = 1
                        res["new_version"] = ver
            elif kind == "hn_mentions":
                aliases = _entity_aliases(conn, eid) | {norm_alias(cfg["name"])}
                items = PROVIDERS["hackernews"].search(conn, cfg["name"], limit=15) + PROVIDERS["hn_comments"].search(conn, cfg["name"], limit=20)
                items_total = len(items)
                new_items, claim_ids = _store_items(conn, items, monitor_id=monitor_id, entity_id=eid, require_alias=aliases, official=official)
                conn.execute("""INSERT INTO metric_series(entity_id,metric,at,value,source_url) VALUES(?,?,?,?,?)
                                ON CONFLICT(entity_id,metric,at) DO UPDATE SET value=value+excluded.value""",  # several runs a day add up
                             (eid, "hn_new_mentions", now_iso()[:10], float(new_items), None))
            elif kind == "github_repo":
                st = repo_stats(conn, m["target"])
                items_total = 1
                ent = eid or f"repo:{m['target']}"
                if not eid:
                    from ..store import upsert_entity
                    upsert_entity(conn, "repo", m["target"].replace("/", "__"), m["target"], {"url": st.get("html_url"), "license": st.get("license")},
                                  origin="monitor")
                    ent = f"repo:{m['target'].replace('/', '__')}"
                day = now_iso()[:10]
                for metric in ("stars", "forks", "open_issues"):
                    if st.get(metric) is not None:
                        conn.execute("INSERT OR REPLACE INTO metric_series(entity_id,metric,at,value,source_url) VALUES(?,?,?,?,?)",
                                     (ent, f"github_{metric}", day, float(st[metric]), st.get("html_url")))
                res["stars"] = st.get("stars")
                new_items = 1
            elif kind == "package":
                val = package_downloads(conn, cfg["ecosystem"], cfg["package"])
                items_total = new_items = 1
                conn.execute("INSERT OR REPLACE INTO metric_series(entity_id,metric,at,value,source_url) VALUES(?,?,?,?,?)",
                             (f"package:{m['target']}", "downloads_week", now_iso()[:10], float(val or 0),
                              f"https://pypi.org/project/{cfg['package']}/" if cfg["ecosystem"] == "pypi" else f"https://www.npmjs.com/package/{cfg['package']}"))
                res["downloads_week"] = val
            elif kind == "science":
                items = PROVIDERS["arxiv"].search(conn, cfg["topic"], limit=10) + PROVIDERS["openalex"].search(conn, cfg["topic"], limit=10)
                items_total = len(items)
                res["gate"] = {}
                items, res["off_topic_dropped"] = science_gate(cfg["topic"], items, res["gate"])
                new_items, claim_ids = _store_items(conn, items, monitor_id=monitor_id, entity_id=None, official=official)
            elif kind == "voice":
                items = PROVIDERS["hn_comments"].search(conn, cfg["query"], limit=25)
                items_total = len(items)
                new_items, claim_ids = _store_items(conn, items, monitor_id=monitor_id, entity_id=None, official=official)
        with tx(conn):
            if claim_ids:
                res["corroboration"] = V.corroborate(conn, claim_ids)
                res["contradictions"] = V.find_contradictions(conn, claim_ids)
        res.update({"items": items_total, "new": new_items, "claims": len(claim_ids), "status": "ok"})
        _finish(conn, m, cfg, ok=True, items=items_total, new=new_items)
    except (FetchError, LookupError, ValueError, KeyError) as e:
        res.update({"status": "error", "error": f"{type(e).__name__}: {str(e)[:300]}"})
        # LookupError = the target does not exist (no feed, unknown package); a KeyError is a parse glitch: retry normally
        _finish(conn, m, cfg, ok=False, error=res["error"], permanent=isinstance(e, LookupError) and not isinstance(e, KeyError))
    return res


def _finish(conn, m: dict, cfg: dict, *, ok: bool, items: int = 0, new: int = 0, error: str | None = None, permanent: bool = False):
    base, lo, hi = KINDS[m["kind"]]
    now = datetime.now(timezone.utc)
    if ok:
        y = (new / items) if items else 0.0
        ema = 0.7 * m["yield_ema"] + 0.3 * y
        interval = int(max(lo, min(hi, base * (1.5 - ema))))
        conn.execute("""UPDATE monitors SET config=?, last_run=?, last_status='ok', last_error=NULL, runs=runs+1, failures=0,
                        items_total=items_total+?, new_items_total=new_items_total+?, yield_ema=?, interval_s=?, next_run=? WHERE id=?""",
                     (dumps(cfg), now_iso(), items, new, ema, interval, _ts(now + timedelta(seconds=interval)), m["id"]))
    else:
        fails = m["failures"] + 1
        backoff = hi if permanent else min(hi, base * 2 ** min(fails, 5))
        conn.execute("""UPDATE monitors SET config=?, last_run=?, last_status='error', last_error=?, runs=runs+1, failures=?,
                        next_run=?, enabled=CASE WHEN ? AND ?>=3 THEN 0 ELSE enabled END WHERE id=?""",
                     (dumps(cfg), now_iso(), error, fails, _ts(now + timedelta(seconds=backoff)), int(permanent), fails, m["id"]))


_ = embed
