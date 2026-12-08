"""Evidence verification over the claims store.

* corroborate        — semantically equivalent claims (same entity, type and polarity) from
                       independent registrable domains. Near-identical text (syndication / copy),
                       known syndication hosts, the same vendor's own sites and PAEval-vs-PAEval
                       matches do not count. Recomputed idempotently: corroborations is the number
                       of distinct independent domains, never an incremented counter.
* verify_primary     — for important third-party claims, fetch the subject's own
                       official pages and look for a supporting sentence
                       (primary-source confirmation). Absence is NOT refutation.
* find_contradictions— conflicting polarity / numbers / capability status about
                       the same entity and topic; dated price differences are
                       labelled as probable changes (temporal supersession).
* backfill_paeval    — PAEval facts and user reports become claims so new
                       research is checked against the existing knowledge base.
Thresholds are constants here and are reported with every result."""
from __future__ import annotations

import json
import sqlite3
from urllib.parse import urlparse

import numpy as np

from .. import embed
from ..db import dumps, now_iso, stable_hash, tx
from ..fetch import FetchError, reg_domain
from . import extract as X

SIM_CORROBORATE = 0.72
SIM_SYNDICATED = 0.95   # at or above: the same text republished, not independent confirmation
SYNDICATORS = {"msn.com", "yahoo.com", "aol.com", "news.google.com", "flipboard.com", "newsbreak.com", "ground.news", "biztoc.com",
               "inkl.com", "headtopics.com", "newsnow.co.uk", "devhub.com", "dailyhunt.in"}
SIM_CONTRADICT = 0.55
SIM_PRIMARY = 0.70
SIM_EXPERIENCE = 0.40   # same entity + same capability domain + clearly related wording (precision over recall)
SIM_PRICE = 0.35
IMPORTANT = ("security_incident", "launch", "capability", "pricing", "limitation", "deprecation", "funding", "partnership", "metric")
TIER_CAT = {"independent": "independent_observation", "official": "vendor_claim", "reported": "third_party_report", "unresolved": "unknown"}
STATUS_POL = {"verified": 1, "documented": 1, "partial": 0, "limited": 0, "planned": 0, "unsupported": -1, "undisclosed": 0, "unknown": 0, "stale": 0}


def _vec(row) -> np.ndarray | None:
    return embed.from_blob(row["embedding"])


def _load(conn, ids: list[int]) -> list[sqlite3.Row]:
    if not ids:
        return []
    return conn.execute(f"SELECT * FROM claims WHERE id IN ({','.join('?' * len(ids))})", ids).fetchall()


def _neighbours(conn, c, *, same_type: bool, min_sim: float, limit: int = 40) -> list[tuple[float, sqlite3.Row]]:
    v = _vec(c)
    if v is None or not c["entity_id"]:
        return []
    q = "SELECT * FROM claims WHERE entity_id=? AND id<>? AND embedding IS NOT NULL"
    args: list = [c["entity_id"], c["id"]]
    if same_type:
        q += " AND claim_type=?"
        args.append(c["claim_type"])
    rows = conn.execute(q + " ORDER BY id DESC LIMIT 400", args).fetchall()
    if not rows:
        return []
    M = np.vstack([embed.from_blob(r["embedding"]) for r in rows])
    sims = M @ v
    order = np.argsort(-sims)[:limit]
    return [(float(sims[i]), rows[i]) for i in order if sims[i] >= min_sim]


def _independent(c, o) -> str | None:
    """The registrable domain through which `o` independently supports `c`, or None."""
    od, cd = reg_domain(o["source_domain"] or ""), reg_domain(c["source_domain"] or "")
    if not od or od == cd or od in SYNDICATORS:
        return None
    if c["is_primary"] and o["is_primary"]:
        return None  # two of the subject's own sites are one voice
    if c["extracted_by"].startswith("paeval:") and o["extracted_by"].startswith("paeval:"):
        return None  # one evaluator's write-ups citing different pages are one author
    return od


def _corroboration(conn, c) -> tuple[int, str, list[int]]:
    doms, vendor, nb = set(), False, []
    for sim, o in _neighbours(conn, c, same_type=True, min_sim=SIM_CORROBORATE):
        if o["polarity"] != c["polarity"]:
            continue
        is_vendor = bool(o["is_primary"]) and not c["is_primary"]
        if sim >= SIM_SYNDICATED and not is_vendor:
            continue  # a copy of the same text; the vendor's own wording still confirms a third-party report
        d = _independent(c, o)
        if not d:
            continue
        doms.add(d)
        vendor = vendor or is_vendor
        nb.append(o["id"])
    if not doms:
        status = "primary" if c["is_primary"] else "unverified"
    else:
        status = "primary_confirmed" if vendor else ("primary" if c["is_primary"] else "corroborated")
    return len(doms), status, nb


def corroborate(conn: sqlite3.Connection, claim_ids: list[int]) -> dict:
    """Idempotent: recomputes corroboration for the given claims and the claims they corroborate."""
    upd, done, queue = 0, set(), list(claim_ids)
    for depth in (0, 1):
        nxt = []
        for k in range(0, len(queue), 500):
            for c in _load(conn, [i for i in queue[k:k + 500] if i not in done]):
                done.add(c["id"])
                if c["claim_type"] in IMPORTANT:
                    n, status, nb = _corroboration(conn, c)
                else:  # not a checkable assertion (e.g. retyped to "other"): no corroboration status
                    n, status, nb = 0, ("primary" if c["is_primary"] else "unverified"), []
                if c["verification"] == "contradicted":
                    status = "contradicted"  # set by an unresolved numeric/status contradiction; resolved via review
                if (n, status) != (c["corroborations"], c["verification"]):
                    conn.execute("UPDATE claims SET corroborations=?, verification=? WHERE id=?", (n, status, c["id"]))
                    upd += 1
                if depth == 0:
                    nxt += nb
        queue = [i for i in dict.fromkeys(nxt) if i not in done]
    return {"updated": upd, "checked": len(done), "threshold": SIM_CORROBORATE, "syndication_threshold": SIM_SYNDICATED}


TIER_RX = __import__("re").compile(r"\b(free|basic|starter|plus|pro|premium|team|business|enterprise|max|ultra|individual|personal|family|"
                                   r"student|go|standard|advanced|lite|unlimited)\b(?:\s+(?:plan|tier|subscription))?", __import__("re").I)


def _tiers(text: str) -> set[str]:
    return {m.group(1).lower() for m in TIER_RX.finditer(text or "")}


def _price(nums: list[dict]) -> dict | None:
    for n in nums:
        if n["unit"].startswith(("$", "€", "£")) and "/" in n["unit"]:
            return n
    return None


def find_contradictions(conn: sqlite3.Connection, claim_ids: list[int], question_id: int | None = None) -> dict:
    found = 0
    for c in _load(conn, claim_ids):
        best_exp = None
        for sim, o in _neighbours(conn, c, same_type=False, min_sim=min(SIM_EXPERIENCE, SIM_PRICE), limit=60):
            if o["source_url"] == c["source_url"]:
                continue
            kind = expl = None
            pc, po = _price(json.loads(c["numbers"])), _price(json.loads(o["numbers"]))
            tc, to = _tiers(c["text"]), _tiers(o["text"])
            same_plan = (tc == to) if (tc or to) else sim >= SIM_CONTRADICT  # "$20 Plus" vs "$200 Pro" are two plans, not a conflict
            if sim >= SIM_PRICE and c["claim_type"] == o["claim_type"] == "pricing" and pc and po and pc["unit"] == po["unit"] \
                    and same_plan and abs(pc["value"] - po["value"]) / max(pc["value"], po["value"]) > 0.05:
                da, db_ = (c["published"] or "")[:10], (o["published"] or "")[:10]
                apart = bool(da and db_) and abs((np_date(da) - np_date(db_)).days) > 45
                kind = "temporal_supersession" if apart else "numeric"
                expl = f"Price {pc['text']} vs {po['text']} ({pc['unit']})" + (f"; dated {da} vs {db_}: probable price change" if apart else "")
            elif c["domain"] and c["domain"] == o["domain"] and c["polarity"] * o["polarity"] == -1:
                cats = {c["category"], o["category"]}
                user_side = c if c["category"] == "user_experience" else o
                vendor_side = o if user_side is c else c
                if "user_experience" in cats and cats & {"vendor_claim", "third_party_report", "independent_observation"}:
                    # only a genuine complaint that names the product, against a positive vendor/third-party capability statement
                    if not (user_side["claim_type"] == "complaint" and vendor_side["polarity"] > 0
                            and c["entity_id"] in json.loads(user_side["entities"] or "[]") + ([c["entity_id"]] if user_side["extracted_by"] == "paeval:feedback" else [])):
                        continue
                    if best_exp is None or sim > best_exp[0]:
                        best_exp = (sim, o)
                    continue
                if "user_experience" not in cats and sim >= SIM_CONTRADICT:
                    da, db_ = (c["published"] or "")[:10], (o["published"] or "")[:10]
                    if da and db_ and abs((np_date(da) - np_date(db_)).days) > 45:
                        # "not yet available" then "now available": a change over time, not a conflict
                        newer = c if da > db_ else o
                        kind = "temporal_supersession"
                        expl = f"{c['domain']} support changed between {min(da, db_)} and {max(da, db_)} (newer: claim #{newer['id']})"
                    else:
                        kind, expl = "status", f"Conflicting statements about {c['domain']} support"
            if kind:
                found += _record(conn, c["id"], o["id"], kind, sim, expl, question_id)
        if best_exp:
            sim, o = best_exp
            found += _record(conn, c["id"], o["id"], "claim_vs_experience", sim,
                             f"Stated {c['domain']} capability conflicts with a reported user experience", question_id)
    return {"contradictions": found, "thresholds": {"status": SIM_CONTRADICT, "experience": SIM_EXPERIENCE, "price": SIM_PRICE}}


def _record(conn, x, y, kind, sim, expl, question_id) -> int:
    a, b = sorted((x, y))
    cur = conn.execute("""INSERT OR IGNORE INTO contradictions(claim_a,claim_b,kind,similarity,explanation,question_id,created_at)
                          VALUES(?,?,?,?,?,?,?)""", (a, b, kind, round(sim, 3), expl, question_id, now_iso()))
    if cur.rowcount and kind in ("numeric", "status"):
        conn.execute("UPDATE claims SET verification='contradicted' WHERE id IN (?,?)", (a, b))
    return cur.rowcount


def np_date(s: str):
    from datetime import date
    return date.fromisoformat(s[:10])


def verify_primary(conn: sqlite3.Connection, claim_ids: list[int], max_pages: int = 4) -> dict:
    """Fetch official pages of claim subjects and look for supporting sentences."""
    from ..connectors.providers import PROVIDERS
    if not embed.available():
        return {"checked": 0, "confirmed": 0, "note": "embedding model unavailable"}
    page_reader = PROVIDERS["web_page"]
    todo = [c for c in _load(conn, claim_ids) if c["claim_type"] in IMPORTANT and not c["is_primary"]
            and c["verification"] in ("unverified", "corroborated") and c["entity_id"]]
    pages_cache: dict[str, list[tuple[str, np.ndarray]]] = {}
    checked = confirmed = fetched = 0
    official = X.official_domains(conn)
    for c in todo:
        ent = conn.execute("SELECT attrs FROM entities WHERE id=?", (c["entity_id"],)).fetchone()
        urls = list((json.loads(ent["attrs"]).get("official_urls") or [])[:2]) if ent else []
        if c["claim_type"] == "pricing" and urls:
            p = urlparse(urls[0])
            urls.insert(0, f"{p.scheme}://{p.netloc}/pricing")
        urls = [u for u in urls if (urlparse(u).netloc or "").removeprefix("www.") in official.get(c["entity_id"], set())]
        if not urls:
            continue
        checked += 1
        v = embed.from_blob(c["embedding"])
        best = (0.0, None, None)
        for u in urls[:2]:
            if u not in pages_cache:
                if fetched >= max_pages:
                    continue
                fetched += 1
                try:
                    item = page_reader.read(conn, u)
                except (FetchError, Exception):
                    item = None
                sents = X.sentences(item.text) if item else []
                enc = embed.encode(sents[:300]) if sents else None
                pages_cache[u] = list(zip(sents, enc)) if enc is not None else []
            for s, sv in pages_cache[u]:
                sim = float(sv @ v)
                if sim > best[0]:
                    best = (sim, s, u)
        if best[0] >= SIM_PRIMARY:
            own = X.classify(best[1], "primary")  # the vendor sentence is judged on its own words, not the claim's
            ok = bool(own) and own[1] == c["polarity"] and (own[0] == c["claim_type"] or c["claim_type"] in ("capability", "limitation"))
            cn = {round(n["value"], 2) for n in json.loads(c["numbers"] or "[]")}
            if ok and cn:
                ok = cn <= {round(n["value"], 2) for n in X.numbers(best[1])}  # every number in the claim must appear
            if ok and c["claim_type"] == "pricing":
                pc = _price(json.loads(c["numbers"]))
                ok = bool(pc) and any(abs(n["value"] - pc["value"]) < 0.01 for n in X.numbers(best[1]))
            if ok:
                X.store(conn, [X.Claim(text=best[1], claim_type=c["claim_type"], polarity=c["polarity"], source_url=best[2],
                                       domain=c["domain"], numbers=X.numbers(best[1]), entity_id=c["entity_id"],
                                       category="vendor_claim", is_primary=True, extracted_by="rule:v1/primary-verification")])
                corroborate(conn, [c["id"]])  # recomputed from evidence: the vendor sentence is now a neighbour
                confirmed += 1
    return {"checked": checked, "confirmed": confirmed, "pages_fetched": fetched, "threshold": SIM_PRIMARY}


NEG_RX = __import__("re").compile(r"\b(cannot|can't|can ?not|does not|doesn't|is not|isn't|not (yet )?(available|supported|offered|possible)|no (public|official) support|unsupported|lacks?)\b", __import__("re").I)
# PAEval's "we could not establish this" write-ups are statements about the evidence, not about the product
ABSENCE_RX = __import__("re").compile(r"\b(not (be )?(found|confirmed|verified|established|documented|disclosed)|no (public|official|clear|sufficient) "
                                      r"(evidence|documentation|information)|insufficient (public )?(evidence|documentation)|unclear whether|"
                                      r"could not (be )?(find|found|confirm|verify|determine)|unable to (find|confirm|verify))\b", __import__("re").I)


def backfill_paeval(conn: sqlite3.Connection) -> dict:
    """Materialise PAEval capability facts and community reports as claims (idempotent)."""
    rows = conn.execute("""SELECT o.entity_id, o.attribute, o.key, o.value, o.status, o.tier, o.source_urls, o.as_of
                           FROM observations o WHERE o.key LIKE 'paeval:fact:%' AND o.valid_to IS NULL""").fetchall()
    claims = []
    for r in rows:
        urls = json.loads(r["source_urls"] or "[]")
        if not urls or not r["value"]:
            continue
        dom = r["attribute"].split(":", 1)[1].split("/")[0] if r["attribute"].startswith("capability:") else X.domain_of(r["value"])
        dom = dom if dom in X.DOMAIN_KW else X.domain_of(r["value"])
        absent = bool(ABSENCE_RX.search(r["value"])) or (r["status"] or "unknown") in ("unknown", "undisclosed", "stale")
        neg = bool(NEG_RX.search(r["value"]))
        pol = 0 if absent else (-1 if neg or r["status"] == "unsupported" else STATUS_POL.get(r["status"] or "unknown", 0))
        ctype = "other" if absent else ("limitation" if pol < 0 else "capability" if pol > 0 else "other")
        claims.append(X.Claim(text=r["value"][:450], claim_type=ctype,
                              polarity=pol, source_url=urls[0], domain=dom,
                              numbers=X.numbers(r["value"]), entity_id=r["entity_id"], category=TIER_CAT.get(r["tier"] or "", "unknown"),
                              published=r["as_of"], document_id=r["key"], extracted_by="paeval:fact",
                              is_primary=r["tier"] == "official"))
    for f in conn.execute("SELECT id, product_id, summary, topic, url, polarity, date, checked_at FROM feedback"):
        if not f["url"] or not f["summary"]:
            continue
        pol = f["polarity"] or 0
        claims.append(X.Claim(text=f"{f['topic']}: {f['summary']}"[:450],
                              claim_type="complaint" if pol < 0 else ("capability" if pol > 0 else "other"),  # neutral reports assert nothing
                              polarity=pol, source_url=f["url"], domain=X.domain_of(f"{f['topic']} {f['summary']}"),
                              entity_id=f"product:{f['product_id']}", category="user_experience", published=f["date"] or f["checked_at"],
                              document_id=f"feedback:{f['id']}", extracted_by="paeval:feedback"))
    touched: list[int] = []
    with tx(conn):
        new = X.store(conn, claims, upsert=True, touched=touched)  # re-typing keeps ids and verification history
    return {"facts": len(rows), "claims_considered": len(claims), "new_claims": len(new), "refreshed": len(touched)}


_ = (dumps, stable_hash)
