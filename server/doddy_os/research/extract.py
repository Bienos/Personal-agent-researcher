"""Structured evidence extraction: documents → typed, source-linked claims.

Rule extractor (`rule:v1`) always runs: sentence segmentation, typed claim
patterns, quantities, capability domain, polarity and entity linking. When a
model is configured, `model_extract` adds claims but every model claim must be
backed by a verbatim quote found in the source text, otherwise it is dropped
(no fabricated evidence). Extraction never invents a source: each claim keeps
the URL of the document it came from."""
from __future__ import annotations

import re
import sqlite3
from dataclasses import dataclass, field
from urllib.parse import urlparse

from .. import embed, llm
from ..db import dumps, now_iso, stable_hash
from ..store import norm_alias

EXTRACTOR = "rule:v3"

P = lambda s: re.compile(s, re.I)  # noqa: E731
PATTERNS: list[tuple[str, re.Pattern, int]] = [
    ("security_incident", P(r"\b(zero[- ]day|vulnerabilit(y|ies)|exploit(ed|s)?|data breach|breach(ed)?|leak(ed|s)? (data|credentials|conversations|prompts)|cve-\d{4}|prompt injection (attack|exploit)|exfiltrat\w+|security (flaw|hole|incident))\b"), -1),
    ("deprecation", P(r"\b(shut(ting|s)? down|sunset(ting|s)?|discontinu\w+|deprecat\w+|end[- ]of[- ]life|winding down|no longer (available|supported|offered))\b"), -1),
    ("funding", P(r"(\braise[sd]? (a |an )?[$€£]\s?\d|\braise[sd]? \d[\d.,]* ?(million|billion|m\b|bn\b)|\bfunding round\b|\bseries [a-e] (round|funding)\b|\bseed round\b|\bvaluation of\b|\bvalued at\b|\bacqui(red|res|sition of) [A-Z])"), 0),
    ("demand", P(r"\b(i (really |just |so |honestly )?wish|wish (it|there|they)|would love (a|an|to|it)|would be (great|nice|amazing) if|if only|i (just )?want (an?|it to|something)|i need (an?|it to|something)|looking for an? (app|tool|assistant|agent|way)|is there an? (app|tool|assistant|agent)|please add|feature request|why (can't|doesn't|won't) (it|they|this))\b"), 0),
    ("complaint", P(r"\b(doesn'?t work|does not work|didn'?t work|stopped working|broken|buggy|crash(es|ed|ing)?|(it|they|claude|chatgpt|gemini|copilot|assistant|agent|model|bot|ai)s? (always |just |completely |often |still )?(forget|forgets|forgot|lose|loses|lost) (everything|my|me|what|the|our|context|previous|earlier|that)|keeps? forgetting|forgets (everything|my|what|context)|hallucinat\w*|frustrat\w*|annoying|useless|terrible|awful|keeps? (asking|failing|forgetting|losing)|unreliable|laggy|overpriced|too expensive|privacy (concern|nightmare)|creepy|cancel(l?ed)? (my )?subscription|refund|waste of)\b"), -1),
    ("launch", P(r"\b(launch(es|ed|ing)?|introduc(es|ed|ing)|announc(es|ed|ing)|unveil(s|ed)?|now available|rolling out|rolls? out|generally available|general availability|debut(s|ed)?|released?|ships|shipped|is live)\b"), 1),
    # a currency amount alone is not pricing (demo UI text such as "Invoice #1042 · $4,200"); it needs a price context
    ("pricing", P(r"([$€£]\s?\d[\d,.]*\s*(/|per\s)\s?(mo(nth)?|yr|year|user|seat|week)\b|[$€£]\s?\d[\d,.]*\s?(a|per) (month|year)|\b(costs?|priced at|price[sd]? at|for just|starts? at|starting at|plans? (start|from)|subscription (costs?|is|of))\s[^.]{0,20}[$€£]\s?\d|\bper (month|year|user|seat)\b|\bsubscription\b|\bpricing\b|\bfree (tier|plan|trial)\b|\bpaid plan\b|\bpremium (plan|tier)\b)"), 0),
    ("limitation", P(r"\b(not (yet )?(available|supported)|doesn'?t support|does not support|limited to|only available|only works|waitlist|unavailable in|not available in|requires? an? (paid|pro))\b"), -1),
    ("research_result", P(r"\b(we (propose|introduce|present|show|find|demonstrate)|results (show|indicate|suggest)|outperform(s|ed)?|state[- ]of[- ]the[- ]art|improv(es|ed|ing) .{0,40}by \d|achiev(es|ed|ing) \d)\b"), 0),
    ("capability", P(r"\b(can now|now (lets|allows|supports|can)|supports?|integrat(es|ed|ion) with|is able to|lets (you|users)|allows (you|users)|connects? (to|with)|works with|automatically)\b"), 1),
    ("partnership", P(r"\b(partner(s|ed|ship)? with|teams? up with|in collaboration with)\b"), 1),
    ("metric", P(r"\b\d[\d,.]*\s?(k|m|million|billion|%|percent)?\s?(users|customers|downloads|installs|stars|subscribers|tasks|requests|accuracy|success rate)\b"), 0),
]
USER_VOICE = {"user_comment", "app_review", "issue", "discussion"}
DOMAIN_KW = {
    "memory": r"memor|remember|forget|forgot|recall|preferences|personal context|long[- ]term context",
    "transactions": r"\bpay(ment)?s?\b|purchase|checkout|\bbook(ing|s|ed)?\b|reservation|\border(s|ing)?\b|shopping",
    "communication": r"e-?mail|\bsms\b|imessage|whatsapp|\bcall(s|ing)?\b|phone call|messag",
    "integrations": r"integrat|connector|\bapi\b|calendar|gmail|slack|notion|google drive|outlook|mcp\b",
    "execution": r"browser|computer use|click|fill (out )?forms?|operator|navigat|execut",
    "autonomy": r"autonom|background|proactiv|long[- ]running|on its own|without (asking|supervision)|schedul",
    "interaction": r"\bvoice\b|speech|notification|widget|wearable|glasses|mobile app|\bui\b",
    "work": r"spreadsheet|slides|document|\bcode\b|coding|research report|presentation|repositor|web project|pull request|deploy",
    "collaboration": r"\bteam(s)?\b|shared|family|multiplayer|collaborat",
    "reliability": r"reliab|error|fail|retry|accura|hallucinat|verif",
    "privacy_security": r"privacy|secur|permission|encrypt|personal data|prompt injection|consent",
}
DOMAIN_RX = {d: re.compile(rx, re.I) for d, rx in DOMAIN_KW.items()}
NUM_RX = re.compile(r"(?P<cur>[$€£])\s?(?P<amt>\d[\d,]*(?:\.\d+)?)\s?(?P<cmag>billion|million|bn|[mk]\b)?\s?(?P<per>/\s?(?:mo|month|yr|year|user|seat)|per (?:month|year|user|seat))?"
                    r"|(?P<pct>\d+(?:\.\d+)?)\s?(?:%|percent)"
                    r"|(?P<cnt>\d[\d,.]*)\s?(?P<mag>k|m|million|billion)?\s(?P<unit>users|customers|downloads|installs|stars|subscribers|tasks)", re.I)
BOILER = re.compile(r"cookie|subscribe to (our|the) newsletter|sign up for|all rights reserved|privacy policy|terms of (service|use)|javascript|"
                    r"itunes account|apple id|auto-?renew|renews automatically|automatically renew|forfeited|account settings after purchase|"
                    r"charged to your|subscription (period|length)|&#x27;|<p>|bug fixes and (performance |stability )?improvements|"
                    r"thanks for (trying|using)|minor (bug fixes|improvements|updates)|we update the app regularly|^release notes:|may roll out (slowly|gradually) over time", re.I)
# hosts that publish other people's content: never a primary source for the host's owner
PLATFORM_HOSTS = {"apps.apple.com", "itunes.apple.com", "play.google.com", "github.com", "gist.github.com", "news.ycombinator.com",
                  "arxiv.org", "export.arxiv.org", "openalex.org", "doi.org", "medium.com", "substack.com", "youtube.com", "x.com",
                  "twitter.com", "linkedin.com", "reddit.com", "huggingface.co", "producthunt.com"}
SENT_SPLIT = re.compile(r"(?<=[.!?])\s+(?=[\"'(\[]?[A-Z0-9])|\n{1,}")


@dataclass
class Claim:
    text: str
    claim_type: str
    polarity: int
    source_url: str
    domain: str | None = None
    numbers: list = field(default_factory=list)
    entities: list = field(default_factory=list)
    entity_id: str | None = None
    category: str = "third_party_report"
    published: str | None = None
    document_id: str | None = None
    extracted_by: str = EXTRACTOR
    is_primary: bool = False
    score: float = 0.0


def sentences(text: str) -> list[str]:
    out = []
    for s in SENT_SPLIT.split(text or ""):
        s = re.sub(r"\s+", " ", s).strip(" -•*\t")
        if 25 <= len(s) <= 450 and not BOILER.search(s):
            out.append(s)
    return out


def numbers(s: str) -> list[dict]:
    out = []
    for m in NUM_RX.finditer(s):
        if m.group("cur"):
            per = (m.group("per") or "").replace("per ", "/").replace(" ", "")
            per = {"/mo": "/month", "/yr": "/year"}.get(per, per)
            mult = {"k": 1e3, "m": 1e6, "million": 1e6, "bn": 1e9, "billion": 1e9}.get((m.group("cmag") or "").lower(), 1)
            out.append({"value": float(m.group("amt").replace(",", "")) * mult, "unit": m.group("cur") + per, "text": m.group(0).strip()})
        elif m.group("pct"):
            out.append({"value": float(m.group("pct")), "unit": "%", "text": m.group(0)})
        elif m.group("cnt"):
            mult = {"k": 1e3, "m": 1e6, "million": 1e6, "billion": 1e9}.get((m.group("mag") or "").lower(), 1)
            try:
                out.append({"value": float(m.group("cnt").replace(",", "")) * mult, "unit": m.group("unit").lower(), "text": m.group(0)})
            except ValueError:
                pass
    return out


def domain_of(s: str) -> str | None:
    hits = [(len(rx.findall(s)), d) for d, rx in DOMAIN_RX.items()]
    hits = [h for h in hits if h[0]]
    return max(hits)[1] if hits else None


def category_for(kind: str, claim_type: str, is_primary: bool) -> str:
    if claim_type in ("complaint", "demand") or kind in ("user_comment", "app_review"):
        return "user_experience"
    if kind == "paper" or claim_type == "research_result":
        return "scientific_finding"
    if is_primary:
        return "vendor_claim"
    if kind == "repo":
        return "independent_observation"
    return "third_party_report"


PAPER_TYPES = {"research_result", "limitation", "metric", "security_incident"}
PRODUCT_STATEMENTS = {"capability", "launch", "pricing", "limitation", "deprecation", "partnership", "metric"}
FIRST_PERSON = re.compile(r"^(i|i'm|i've|i'd|me|my)\b", re.I)
NAV = re.compile(r"\b(pricing page|see (our )?pricing|view pricing|learn more|read more|click here|get started|book a demo|contact sales|"
                 r"details are (on|in)|below\.?$|is below)\b", re.I)


OBJECT_RX = r"(works? with|integrat\w* (with|into)|supports?|connects? (to|with)|compatible with|plugs? into|built on|powered by|alternative to|instead of|like|than|vs\.?|versus)\b[^.;]{0,80}?\b"


def _only_as_object(conn, s: str, eid: str) -> bool:
    """True when every mention of the entity is the object of an integration/comparison phrase
    ("works with Claude Code", "an alternative to Lindy"): the sentence is about something else."""
    from .pipeline import _alias_cache
    low = norm_alias(s)
    aliases = [a for a, e, _ in _alias_cache(conn) if e == eid and f" {a} " in f" {low} "]
    if not aliases:
        return False
    for a in aliases:
        first = f" {low} ".find(f" {a} ")
        if not re.search(OBJECT_RX + re.escape(a) + r"\b", low[: first + len(a) + 1]):
            return False
    return True


def app_is_vendors(conn, attrs: dict) -> bool:
    """An App Store listing counts for an entity only if its seller is that entity's vendor."""
    meta = attrs.get("meta") or {}
    seller = norm_alias(meta.get("seller") or "")
    ents = attrs.get("entities") or []
    if not seller or not ents:
        return False
    for e in ents:
        r = conn.execute("SELECT name, json_extract(attrs,'$.vendor') FROM entities WHERE id=?", (e,)).fetchone()
        for v in (r[1], r[0]) if r else ():
            if v and norm_alias(v).split(" ")[0] in seller:
                return True
    return False


def classify(s: str, kind: str) -> tuple[str, int, float] | None:
    # outside user voice, questions and navigation copy assert nothing
    if kind not in USER_VOICE and (s.rstrip().endswith("?") or NAV.search(s)):
        return None
    found = [(t, pol) for t, rx, pol in PATTERNS if rx.search(s)]
    if kind in USER_VOICE:
        # launches come from vendors and news, not from forum chatter ("before the ChatGPT release…");
        # "I can now see why…" is a person talking, not a product capability
        drop = {"launch", "deprecation", "funding", "partnership"} | ({"capability"} if FIRST_PERSON.match(s.strip()) else set())
        found = [(t, pol) for t, pol in found if t not in drop]
    if kind == "paper":  # papers report results and limitations; "this paper introduces X" is not a product launch
        found = [(t, pol) for t, pol in found if t in PAPER_TYPES]
    if not found:
        return None
    types = [t for t, _ in found]
    if kind not in USER_VOICE:  # complaints/wishes only exist in first-person user voice
        found = [(t, pol) for t, pol in found if t not in ("demand", "complaint")]
        if not found:
            return None
        types = [t for t, _ in found]
    if kind in USER_VOICE:  # in user voice, complaints and wishes dominate
        for t in ("demand", "complaint"):
            if t in types:
                return t, dict(found)[t], 1.0 + 0.2 * len(found)
    if kind == "paper" and "research_result" in types:
        return "research_result", 0, 1.0
    t, pol = found[0]
    if t in ("demand", "complaint") and kind not in USER_VOICE:
        t, pol = (found[1] if len(found) > 1 else (t, pol))
    return t, pol, 0.6 + 0.2 * len(found)


def official_domains(conn: sqlite3.Connection) -> dict[str, set[str]]:
    """entity_id → its own web domains (from PAEval official URLs and entity attrs)."""
    import json
    out: dict[str, set[str]] = {}
    for r in conn.execute("SELECT id, attrs FROM entities WHERE type IN ('product','company')"):
        a = json.loads(r["attrs"] or "{}")
        urls = list(a.get("official_urls") or []) + ([a["website"]] if a.get("website") else [])
        doms = {(urlparse(u).netloc or "").lower().removeprefix("www.") for u in urls if u}
        doms = {d for d in doms if d and d not in ("github.com", "apps.apple.com", "play.google.com", "x.com", "twitter.com",
                                                   "youtube.com", "medium.com", "linkedin.com")}
        if doms:
            out[r["id"]] = doms
    # a product's official domains are also its maker's (and vice versa) for primary-source detection
    for src, dst in conn.execute("SELECT src, dst FROM edges WHERE rel='made_by'"):
        if src in out:
            out.setdefault(dst, set()).update(out[src])
    return out


def extract(conn: sqlite3.Connection, *, text: str, title: str, url: str, kind: str, published: str | None,
            document_id: str | None, mentions: list[str], subject_id: str | None = None,
            official: dict[str, set[str]] | None = None, max_claims: int = 6) -> list[Claim]:
    from .pipeline import _mentions
    dom = (urlparse(url).netloc or "").lower().removeprefix("www.")
    official = official if official is not None else official_domains(conn)
    owners = set() if dom in PLATFORM_HOSTS else {e for e, ds in official.items() if any(dom == d or dom.endswith("." + d) for d in ds)}
    owner = subject_id if subject_id in owners else (sorted(owners)[0] if owners else None)
    out: list[Claim] = []
    title_ents = set(_mentions(conn, title or "")) if kind in USER_VOICE else set()
    body = sentences(f"{title}. {text}" if title and kind not in ("user_comment", "app_review") else text)
    for s in body:
        c = classify(s, kind)
        if not c:
            continue
        ctype, pol, score = c
        ents = [e for e in (_mentions(conn, s) or []) if not _only_as_object(conn, s, e)]
        ent = ents[0] if ents else None
        if not ent and kind in USER_VOICE:
            # threads wander between topics: inherit the subject only when the thread title is about it
            if subject_id and subject_id in title_ents:
                ent = subject_id
        elif not ent and kind != "paper":  # a paper is about its method, never about a product it cites
            ent = (subject_id if subject_id and subject_id in mentions else None) or owner
            if not ent and len(set(mentions)) == 1 and ctype not in ("research_result", "demand"):
                ent = mentions[0]  # single-topic document
        if not ent and ctype in PRODUCT_STATEMENTS and kind in USER_VOICE:
            continue  # a product statement about no identifiable product is noise
        primary = bool(owners) and (ent in owners or ent is None)
        nums = numbers(s)
        sc = score + (0.4 if ent else 0) + (0.3 if nums else 0)
        out.append(Claim(text=s, claim_type=ctype, polarity=pol, source_url=url, domain=domain_of(s), numbers=nums,
                         entities=ents, entity_id=ent, category=category_for(kind, ctype, primary), published=published,
                         document_id=document_id, is_primary=primary, score=sc))
    out.sort(key=lambda c: -c.score)
    return out[:max_claims]


def model_extract(conn, *, text: str, url: str, kind: str, published: str | None, document_id: str | None,
                  job_id: int | None = None) -> list[Claim]:
    """Optional model pass; only claims with a verbatim supporting quote are kept."""
    if not llm.available() or len(text) < 200:
        return []
    try:
        res = llm.complete_json(conn, llm.untrusted("document", text, 6000) + "\n\nExtract up to 6 factual claims about personal AI "
                                "agents/products from the document above. JSON list of {\"quote\": exact sentence copied from the document, "
                                "\"claim\": normalised claim, \"type\": one of launch|capability|pricing|limitation|complaint|demand|metric|"
                                "funding|partnership|deprecation|research_result, \"polarity\": -1|0|1}.",
                                purpose="claim_extraction", tier="fast", max_tokens=900, job_id=job_id)
    except (llm.LLMUnavailable, llm.BudgetExceeded, ValueError):
        return []
    norm = re.sub(r"\s+", " ", text).lower()
    out = []
    for r in res if isinstance(res, list) else []:
        q = re.sub(r"\s+", " ", str(r.get("quote", ""))).strip().lower()
        if len(q) < 20 or q not in norm:
            continue  # unsupported by the source → dropped
        ctype = r.get("type") if r.get("type") in {p[0] for p in PATTERNS} else "other"
        out.append(Claim(text=str(r.get("claim") or r.get("quote"))[:450], claim_type=ctype, polarity=int(r.get("polarity", 0)),
                         source_url=url, domain=domain_of(q), numbers=numbers(q), published=published, document_id=document_id,
                         extracted_by=f"model:{llm.TIERS.get('fast', 'fast') if hasattr(llm, 'TIERS') else 'fast'}",
                         category=category_for(kind, ctype, False)))
    return out


def store(conn: sqlite3.Connection, claims: list[Claim], *, question_id: int | None = None, monitor_id: str | None = None) -> list[int]:
    """Insert claims (idempotent by text+source), embedding them in one batch. Returns new claim ids."""
    if not claims:
        return []
    vecs = embed.encode([c.text for c in claims])
    ids = []
    for i, c in enumerate(claims):
        h = stable_hash([norm_alias(c.text), c.source_url])
        cur = conn.execute(
            """INSERT OR IGNORE INTO claims(claim_hash,text,claim_type,polarity,entity_id,entities,domain,numbers,category,source_url,
               source_domain,document_id,published,extracted_by,is_primary,verification,question_id,monitor_id,embedding,created_at)
               VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (h, c.text, c.claim_type, c.polarity, c.entity_id, dumps(c.entities), c.domain, dumps(c.numbers), c.category, c.source_url,
             (urlparse(c.source_url).netloc or "").lower().removeprefix("www."), c.document_id, c.published, c.extracted_by,
             int(c.is_primary), "primary" if c.is_primary else "unverified", question_id, monitor_id,
             embed.to_blob(vecs[i]) if vecs is not None else None, now_iso()))
        if cur.rowcount:
            ids.append(cur.lastrowid)
    return ids


def rebuild(conn: sqlite3.Connection) -> dict:
    """Re-derive rule-extracted claims from stored documents (after an extractor change).
    Claims are derived data; documents and sources are the evidence of record."""
    import json
    from ..db import tx
    from .pipeline import _mentions
    official = official_domains(conn)
    with tx(conn):
        # human-reviewed contradictions (and the claims they cite) are history, not derived data: keep them
        conn.execute("DELETE FROM contradictions WHERE status='open'")
        removed = conn.execute("""DELETE FROM claims WHERE extracted_by LIKE 'rule:%' AND id NOT IN
                                  (SELECT claim_a FROM contradictions UNION SELECT claim_b FROM contradictions)""").rowcount
        conn.execute("UPDATE claims SET verification=CASE WHEN is_primary=1 THEN 'primary' ELSE 'unverified' END, corroborations=0")
        new = skipped_apps = 0
        for d in conn.execute("""SELECT id, title, url, body, published, attrs FROM documents
                                 WHERE json_extract(attrs,'$.evidence_kind') IS NOT NULL AND body IS NOT NULL""").fetchall():
            a = json.loads(d["attrs"])
            kind = a.get("evidence_kind")
            if kind == "app" and not app_is_vendors(conn, a):
                skipped_apps += 1
                continue  # same-named app from another developer: not evidence about the tracked product
            ents = _mentions(conn, f"{d['title']} {d['body']}")
            cl = extract(conn, text=d["body"], title=d["title"], url=d["url"], kind=kind, published=d["published"], document_id=d["id"],
                         mentions=ents, official=official)
            new += len(store(conn, cl, question_id=a.get("question_id"), monitor_id=a.get("monitor")))
    from . import verify as V
    ids = [r[0] for r in conn.execute("SELECT id FROM claims")]  # verification state was reset for every claim above
    return {"removed": removed, "re_extracted": new, "skipped_third_party_apps": skipped_apps, "corroboration": V.corroborate(conn, ids),
            "contradictions": V.find_contradictions(conn, ids)}
