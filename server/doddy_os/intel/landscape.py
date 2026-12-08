"""Comparison landscapes: a curated set of companies compared on fixed dimensions, filled only from their own pages.

The first landscape is `agent_builders`: platforms where you create AI agents (Viktor and comparables).

How a cell is filled. Each company's listed pages are fetched (SSRF-guarded fetch, robots.txt honoured). The pages are
split into sentences, and every dimension has a precision-first pattern. A matching sentence is quoted verbatim, with
its URL, as a `vendor_claim`. A dimension with no matching sentence is recorded as "not stated on the pages checked"
(category `unknown`). That is never read as "the product lacks it". Each cell is an observation, so a change in a
vendor's wording, price or status closes the old row and is logged as a change (history is kept, never overwritten).

No model is used: the quotes are the evidence. Third-party scores are never combined into a ranking."""
from __future__ import annotations

import hashlib
import json
import re
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Callable
from urllib.parse import urlparse
from urllib.robotparser import RobotFileParser

from ..config import ROOT, settings
from ..db import loads, now_iso, tx
from ..fetch import FetchError, fetch, reg_domain
from ..store import record_observation, upsert_entity, upsert_source

SEEDS = {"agent_builders": ROOT / "server" / "seed" / "agent_builders.json"}
ORIGIN = "landscape"
ORIGIN_REASSESSED = "landscape:reassessed"  # a cell changed because the method, the page list or its rules changed, not the vendor
ORIGIN_ALTERNATING = "landscape:alternating"  # the page went back to a value it showed recently (an A/B test or page variant)
ORIGIN_REWORDED = "landscape:reworded"  # same assessment (stated, value, in progress), only the quoted wording differs
ALTERNATION_DAYS = 30
METHOD = "landscape:v2"
MAX_QUOTES = 3
I = re.I


def _rx(p: str, flags: int = I) -> re.Pattern:
    return re.compile(p, flags)


CHAT = r"(slack|(?-i:Microsoft Teams|Teams)|google chat)"  # "teams" as a common noun is not Microsoft Teams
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
     _rx(rf"\b(employee|agent|teammate|coworker|co-worker|assistant)s? (in|inside) (your )?{CHAT}\b"
         rf"|\b(right |directly )?inside (your )?{CHAT}\b"
         rf"|\b(employee|agent|teammate|coworker|assistant|bot)s? (that |who )?lives? in (your )?{CHAT}\b"
         r"|\b(slack|(?-i:Teams))[- ](native|first)\b"
         rf"|\badd (\w+ )?to (your )?{CHAT}\b"
         r"|@ ?mention (an? |your )?agents? in (any |a )?(slack )?(channel|thread)|@\w+ in any thread\b"
         rf"|\bwherever your team (already )?works\b[^.]{{0,20}}\b{CHAT}\b"
         rf"|\b(approve|hand off|reply|respond|chat|talk)\w*\b[^.]{{0,40}}\bfrom {CHAT}\b")),
    ("integrations", "Integrations (vendor's count)", "The largest number of integrations or connectors the vendor states, as written.",
     _rx(r"(?P<n>\d[\d,.]*\s?[kK]?)\s?(?P<plus>\+)?\s*(?:pre-?built |native |app |data |pre-?built data )?"
         r"(?P<what>integrations|apps|tools|connectors|connections)\b")),
    ("triggers", "Runs on schedules or triggers", "The vendor says agents run on a schedule, on a recurring basis, or on events, triggers or webhooks.",
     _rx(r"\bon a schedule\b|\bschedules? (&|and) triggers\b|\bscheduled (tasks?|runs?|agents?|workflows?|jobs?)\b"
         r"|\brecurring (tasks?|runs?|jobs?|workflows?|agents?|work)\b|\bevery (morning|monday|hour)\b"
         r"|\b(event|time)[- ]based (triggers?|automations?|workflows?|runs?)\b|\b(app|event|automated|custom|webhook)[- ]?triggers?\b"
         r"|\btriggers? (and|&) (actions|schedules)\b|\btriggered (by|when|on)\b|\bwebhooks?\b"
         r"|\b(every|custom|enterprise) triggers?\b|(?-i:\bTriggers\b)")),
    ("memory", "Memory / learns over time", "The vendor says the agent has memory or learns from use.",
     _rx(r"\b(long[- ]term |persistent )?memory\b|\bremembers\b|\blearns (from|your|over time|how|as)\b|\blearn over time\b")),
    ("browser_computer", "Browser or computer use", "The vendor says the agent can operate a browser or a computer.",
     _rx(r"\bcomputer[- ]use\b|\bbrowser (agent|automation|use)\b"
         r"|\b(use|uses|control|controls|operate|operates) (a|the|your) (web )?browser\b(?! (extension|plug-?in|add-?on))"
         r"|\bbrowses? the web\b|\bcontrols? your (computer|desktop)\b")),
    ("mcp", "MCP support", "The vendor mentions the Model Context Protocol (MCP).", _rx(r"\bMCP\b|model context protocol", 0)),
    ("human_approval", "Human approval steps", "The vendor describes approval or human-in-the-loop steps.",
     _rx(r"\bhuman[- ]in[- ]the[- ]loop\b|\b(asks?|waits?) for (your )?(approval|sign[- ]off|confirmation)\b|\bapprov(al|als|e) (before|steps?|flows?|rules?)\b"
         r"|\brequires? (human )?approval\b|\bneeds? (your )?(approval|sign[- ]off)\b|\bask for approval\b|\bhuman approval\b")),
    ("self_host_open", "Self-host or open source", "The vendor says the product can be self-hosted, runs on your own machine, or is itself open source.",
     _rx(r"(?<!your )\bself[- ]?host(ed|ing|able)?\b(?! (gitlab|github|jira|bitbucket|instances? of|versions? of)\b)"
         r"|\bon[- ]prem(ise|ises)?\b(?! (data )?gateway)|\bruns? (locally|on your (own )?(computer|machine|server|infrastructure|hardware))\b"
         r"|\bfree and open[- ]source\b|\b(is|are|it's|fully|100%) open[- ]source\b|\bopen[- ]source (platform|project|software|assistant)\b"
         r"|\bopen[- ]source agent\b(?! (frameworks?|librar|sdks?))")),
    ("model_choice", "Several AI models", "The vendor says it uses or lets you choose among several models or model providers.",
     _rx(r"\b(choose|pick|switch|select|bring your own)\b[^.]{0,20}\b(llms?|models?|model providers?)\b"
         r"|\b(access to|use|uses|supports?|works with|connect|choose from|switch between|pick from|across|with) (any|multiple|all (the )?major|every major|\d+\+?) "
         r"[^.]{0,30}?\b(models?|llms?)\b(?! charges| costs| fees)"
         r"|\b(models?|llms?) (from|by|like|such as|including) [^.]{0,40}\b(openai|anthropic|google|gemini|claude|gpt|mistral|llama)\b"
         r"|\b(across|including|using|between)\b[^.]{0,10}\b(?P<p1>openai|anthropic|google|gemini|claude|gpt|mistral|llama)\b[^.]{0,30}"
         r"\b(?!(?P=p1)\b)(?P<p2>openai|anthropic|google|gemini|claude|gpt|mistral|llama|others)\b")),
    ("compliance", "Compliance named", "The vendor names a security or compliance certification or regime as held (SOC 2, ISO 27001, HIPAA, GDPR). "
                                       "Audits the vendor calls in progress are shown as in progress.",
     _rx(r"\bSOC ?2\b|\bISO ?27001\b|\bHIPAA\b|\bGDPR\b", 0)),
    ("free_start", "Free plan or trial", "The vendor states a free plan, free trial, free credits or a $0 start.",
     _rx(r"\bfree (plan|tier|forever|trial|credits)\b|\btry (it |\w+ )?(for )?free\b|\b(get )?start(ed)? (for )?free\b"
         r"|\b(start|try|use|get started|sign up|begin|build)\w*\b[^.]{0,40}\bfor free\b"
         r"|\$0(?![.,]\d)\b(?!\s*(setup|set-up|onboarding|implementation|fees?|transaction))|\bfree to (start|use|try)\b")),
    ("entry_price", "Lowest stated price", "The lowest monthly plan price the vendor states (else per user or seat, else per pack), "
                                           "compared only within the same unit and currency and shown as written.",
     _rx(r"(?P<cur>[$€£])\s?(?P<amt>\d+(?:[.,]\d{1,2})?)\s*(?:USD\s*)?(?:/|per|a)\s*(?P<pack>pack\s*/\s*)?(?P<unit>mo\b|month|user|seat|member)"
         r"(?:\s*(?:/|per|a)\s*(?:mo\b|month))?")),
    ("lifecycle", "Lifecycle notice", "A shutdown, wind-down, discontinuation, acquisition or rename notice about this product on its own pages.",
     _rx(r"\b(has (now )?shut down|(is|are) shutting down|will (be )?shut(ting)? down|shut down (on|in)|(is|are) winding down|will wind down"
         r"|(has been|will be|is being) discontinued|(is|are) sunsetting|will (be )?sunset|will no longer be available|(has been|was|is being) acquired by"
         r"|is now (?P<newname>(?-i:[A-Z][\w.]+)))\b")),
]
DIM_IDS = [d[0] for d in DIMENSIONS]

# Shared guards. A match is not a statement when the sentence is a question, when a negation or a contrast sits just
# before it ("no self-hosting required", "unlike Zapier's drag-and-drop builder"), or, as "in progress", when it is
# hedged ("coming soon", "audit in progress", "waitlist").
NEGATION = _rx(r"\b(no|not|without|don'?t|doesn'?t|never|unlike|instead of|zero|nor|neither)\b")
NOT_NEGATION = _rx(r"\b(no[- ]code|no[- ]coding|without (writing |any )?cod(e|ing)|no engineers?)\b")
HEDGE = _rx(r"\b(coming soon|soon to be|in progress|underway|under way|on (our|the) roadmap|wait ?list|pursuing|working (toward|towards)"
            r"|pending|planned|in development|not yet|later this year)")  # no closing \b: page text runs words together ("in progressGDPR")
NO_NEGATION = {"entry_price", "integrations", "lifecycle"}  # "not per seat", "no setup fee": the number still stands
NO_HEDGE = {"lifecycle"}
EXCLUDE = {  # sentence-level exclusions for a dimension (seen live or in the audit probes)
    "integrations": _rx(r"(?<![-\w])(built|created|made|launched|published|generated)\b|\bup to\b|\btop \d|\blimits?\b|\bmax(imum)?\b"),
    # hardware memory, and browser state ("remembers your open tabs", seen live on gumloop.com 2026-12-08)
    "memory": _rx(r"\b\d+\s?(gb|mb|tb|gib)\b|\bram\b|\bmemory (usage|limits?|leaks?)\b|\b(open )?tabs?\b"),
    "entry_price": _rx(r"\b(save|saving|savings|discount\w*|add-?ons?|add on|additional|extra|top[- ]?ups?|overages?|valued at|raised|funding)\b|%\s*off\b"),
}
INTEGRATION_CONTEXT = _rx(r"\b(connect\w*|integrat\w*|works? (with|across)|across|plugs? into|syncs? with|talks? to)\b")
PLAN_WORDS = _rx(r"\b(starter|starts?|pro|plus|business|basic|standard|premium|individual|personal|core|growth|"
                 r"price|priced|plan|plans|license|licence|enterprise|scale|max|ultra|essentials?)\b")
VOICE = _rx(r"\b(my (app|team|company|business|clients?|workflow|life|day)|I was able|I've been|I have been|I can kick|we've been|"
            r"changed how (I|we)|game[- ]?changer)\b")
# A long quotation (27+ characters with its marks) is a testimonial shown on the vendor's page. A sentence that contains one,
# not only one that starts inside it, is a quotation: relevanceai.com lays testimonials out as "Name Title, Company “...”".
LONG_QUOTE = re.compile(r"“[^”]{25,}(?:”|$)|\"[^\"]{25,}(?:\"|$)")
# A bulleted list under a header that denies its items is not a list of capabilities. Seen live on the Gemini Enterprise
# docs (2026-12-08): "Antigravity in Gemini Enterprise doesn't support the following compliance certifications ...:"
# followed by "- Service Organization Control (SOC) 1, SOC 2, and SOC 3".
BULLET = re.compile(r"^\s*(?:[-*•]|\d{1,2}[.)])\s+")
DENYING_HEADER = _rx(r"\b(does ?n[o']t|do ?n[o']t|not|cannot|can'?t|won'?t|never)\b[^:]{0,40}\b(support|include|offer|cover|available|apply|work|allow|eligible)"
                     r"|\b(unsupported|not supported|limitations?|exclusions?|excluded|not included|not available)\b")
BOUNDARY = re.compile(r"(?:(?<=[.!?])|(?<=[.!?][\"”]))\s+(?=[A-Z0-9$€£\"“])")
NOT_A_NEW_NAME = {"Available", "Live", "Generally", "Open", "Part", "Free", "Included", "Integrated", "Supported", "Compliant",
                  "Certified", "In", "On", "The", "Also", "Even", "Here", "Ready", "Powered", "Faster", "Better", "Smarter", "Easier",
                  "Cheaper", "More", "Fully", "Officially", "Native", "Built", "Available."}
PER_RANK = {"month": 0, "user": 1, "seat": 1, "member": 1, "pack/month": 2}
# Why a company is in the list, in its own words: a sentence on its pages that says you build AI agents with it
# ("builds_agents") or that it is itself an AI agent or AI employee ("is_an_agent", Viktor-style products). The selection
# stays the analyst's; this only shows whether the vendor's own pages support it. A sentence counts only when it names the
# product (or its maker) or is a headline in the vendor's own voice ("Build AI agents ...", "Your AI employee ..."): the
# live dry run (2026-12-08) showed that other matches are problem statements ("every team builds agents") or customer-story
# titles. "Is an agent" needs the product as the subject ("Lindy is the AI employee ...", not "... of Relevance AI, in
# conversation"). "Agents" alone can be people, so a sentence that does not name the product must also say AI, LLM or agentic.
BUILDS_VERB = r"\b(build(s|ing)?|creat(e|es|ed|ing)|design(s|ed|ing)?|deploy(s|ed|ing)?|launch(es|ed|ing)?|mak(e|es|ing)|set(s|ting)? up|spin(s|ning)? up|customi[sz](e|es|ed|ing))\b"  # "creating" and "making" too, but not "creator" or "maker"
BUILDS_AGENTS = _rx(BUILDS_VERB + r"[^.]{0,50}"
                    r"\b(agents?|ai (employees?|teammates?|coworkers?|co-workers?|workers?|assistants?))\b"
                    r"|\b(ai[- ])?agent[- ](builder|platform|studio)s?\b|\bagentic (platform|automations?|workflows?)\b")
IS_AN_AGENT = _rx(r"\b(ai|autonomous|personal|virtual)[- ](agent|employee|teammate|coworker|co-worker|worker|assistant)s?\b")
HEADLINE = {"builds_agents": _rx(r"^" + BUILDS_VERB),
            "is_an_agent": _rx(r"^(meet )?your (own )?(personal )?(ai|autonomous|virtual)[- ]")}
AI_WORD = _rx(r"\b(ai|llms?|gpt|agentic|autonomous)\b")
HUMAN_AGENTS = _rx(r"\b(support|sales|service|human|live|field|travel|insurance|real[- ]estate|customer[- ]service|"
                   r"call[- ]cent(er|re)|contact[- ]cent(er|re))\s+agents?\b")  # "makes your support agents more productive"
GENERIC_ALIASES = {"agent", "agents"}  # "Zapier Agents" minus its maker leaves the bare word
MAX_INCLUSION = 1  # the first qualifying sentence in page order; a second added nothing in the live dry run
INCLUSION_RULES = hashlib.sha256("\x1f".join(
    [BUILDS_AGENTS.pattern, IS_AN_AGENT.pattern, *(h.pattern for h in HEADLINE.values()), AI_WORD.pattern, HUMAN_AGENTS.pattern,
     json.dumps(sorted(GENERIC_ALIASES)), str(MAX_INCLUSION)]).encode()).hexdigest()[:12]
# A co-mention of providers counts only when two different providers are named: "using Gemini for your business, Gemini is
# built on Google Cloud" (cloud.google.com, 2026-12-08) names one provider twice. A model and its maker are one provider.
PROVIDER = {"openai": "openai", "gpt": "openai", "anthropic": "anthropic", "claude": "anthropic", "google": "google",
            "gemini": "google", "mistral": "mistral", "llama": "meta", "others": "others"}


def _rules_fingerprint(did: str) -> str:
    """A fingerprint of the patterns that decide one dimension: its own pattern and exclusion, which guards apply to it,
    and the guards every dimension shares. METHOD covers the code; this covers the patterns. A cell whose fingerprint
    changed is re-assessed rather than reported as a vendor change, and only that dimension's cells are affected."""
    pat = next(rx for d, _l, _h, rx in DIMENSIONS if d == did)
    shared = [NEGATION, NOT_NEGATION, HEDGE, LONG_QUOTE, BOUNDARY, BULLET, DENYING_HEADER, INTEGRATION_CONTEXT, PLAN_WORDS, VOICE]
    parts = [pat.pattern, EXCLUDE[did].pattern if did in EXCLUDE else "", str(did in NO_NEGATION), str(did in NO_HEDGE), CHAT,
             json.dumps(sorted(NOT_A_NEW_NAME))] + [r.pattern for r in shared]
    if did == "model_choice":
        parts.append(json.dumps(PROVIDER, sort_keys=True))
    return hashlib.sha256("\x1f".join(parts).encode()).hexdigest()[:12]


RULES = {d[0]: _rules_fingerprint(d[0]) for d in DIMENSIONS}
CUR_RANK = {"$": 0, "€": 1, "£": 2}


def seed(landscape: str = "agent_builders") -> dict:
    return json.loads(Path(SEEDS[landscape]).read_text())


def entity_id(c: dict, conn: sqlite3.Connection | None = None) -> str:
    """An existing PAEval product is reused when the seed names it and it exists; otherwise the company is a platform."""
    eid = c.get("entity_id")
    if eid and (conn is None or conn.execute("SELECT 1 FROM entities WHERE id=?", (eid,)).fetchone()):
        return eid
    return f"platform:{c['slug']}"


def ensure_entities(conn: sqlite3.Connection, landscape: str = "agent_builders") -> list[dict]:
    """Companies are `platform` entities (or an existing PAEval product when listed), tagged with the landscape."""
    sd = seed(landscape)
    out = []
    for c in sd["companies"]:
        eid = entity_id(c, conn)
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


def _aliases(company: dict) -> tuple[list[str], list[str]]:
    """(product aliases, maker aliases), lower-case. 'Remy (formerly MindStudio)' gives remy, mindstudio, ...;
    'OpenAI Agent Builder (AgentKit)' with maker OpenAI gives 'agent builder' and 'agentkit'."""
    name, maker = (company.get("name") or "").strip(), (company.get("maker") or "").strip()
    base = re.sub(r"\s*\(.*?\)\s*", " ", name).strip()
    prod = {name, base, company.get("slug", "").replace("-", " ")}
    prod |= {re.sub(r"^(formerly|previously|now)\s+", "", x, flags=I) for x in re.findall(r"\((.*?)\)", name)}
    if maker and base.lower().startswith(maker.lower() + " "):
        prod.add(base[len(maker) + 1:])
    makers = {re.sub(r"\s*\(.*?\)\s*", " ", maker).strip()} if maker else set()
    return sorted({p.lower() for p in prod if len(p) >= 4}), sorted({m.lower() for m in makers if len(m) >= 3})


# ------------------------------------------------------------------------------------------------ page reading
def _robots_allows(conn, url: str, cache: dict) -> bool | None:
    """True/False from robots.txt; None when robots.txt could not be read (5xx or unreachable). RFC 9309: a 4xx means
    no restriction, but an unreadable robots.txt means do not crawl, so the page is skipped this run."""
    u = urlparse(url)
    base = f"{u.scheme}://{u.netloc}"
    if base not in cache:
        rp: RobotFileParser | None = RobotFileParser()
        try:
            rp.parse(fetch(conn, base + "/robots.txt", retries=1, timeout=15).text.splitlines())
        except FetchError as e:
            if re.match(r"HTTP 4\d\d", str(e)):
                rp.parse([])
            else:
                rp = None
        cache[base] = rp
    rp = cache[base]
    return None if rp is None else rp.can_fetch(settings.user_agent, url)


def page_text(body_text: str, url: str) -> str:
    if url.endswith((".md", ".txt")):
        return body_text
    import trafilatura
    return (trafilatura.extract(body_text, include_comments=False, include_tables=True, favor_recall=True) or "")


def _sentences(text: str) -> list[tuple[str, bool]]:
    """[(sentence, inside_quotation)]. A sentence inside or containing a long quotation (a testimonial shown on the vendor's
    page), or the closing sentence of one, is marked so it is never taken as the vendor's own statement. The items of a bulleted list
    under a denying header ("X doesn't support the following:", "Limitations:") are left out: they are what it lacks."""
    out = []
    denied = False
    for raw in text.splitlines():
        bullet = bool(BULLET.match(raw))
        line = re.sub(r"\s+", " ", raw.replace("|", " ")).strip(" -*#>")
        if len(line) < 8:
            continue
        if bullet and denied:
            continue
        if not bullet:
            denied = line.endswith(":") and bool(DENYING_HEADER.search(NOT_NEGATION.sub(" ", line)))
        spans = [(m.start(), m.end()) for m in LONG_QUOTE.finditer(line)]
        start = 0
        for a, b in [(m.start(), m.end()) for m in BOUNDARY.finditer(line)] + [(len(line), len(line))]:
            piece, off, start = line[start:a], start, b
            s = piece.strip()
            if not 8 <= len(s) <= 400:
                continue
            lead = off + len(piece) - len(piece.lstrip())
            marks = s.count('"') + s.count("“") + s.count("”")
            quoted = any(x < lead + len(s) and y > lead for x, y in spans) or (s[-1] in "\"”" and marks % 2 == 1)
            out.append((s, quoted))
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


def _negated(s: str, m: re.Match) -> bool:
    window = re.split(r"[.;:!?,(]", s[max(0, m.start() - 30):m.start()])[-1]
    return bool(NEGATION.search(NOT_NEGATION.sub(" ", window)))


def _hedged(s: str, m: re.Match) -> bool:
    return bool(HEDGE.search(s[max(0, m.start() - 40):m.end() + 40]))


def _lifecycle_about_this(s: str, m: re.Match, prod: list[str], makers: list[str]) -> bool:
    """A notice counts only when this product (or its maker, with the product named after the verb) is the subject.
    'Pocket is shutting down' on Zapier's page, 'This offer will no longer be available' and 'Gumloop is now SOC 2
    compliant' are not lifecycle notices."""
    pre = s[:m.start()].rstrip().lower()
    obj = s[m.end():m.end() + 80].lower()
    direct = any(pre.endswith(a) for a in prod)
    phrase = m.group(0).lower()
    if m.group("newname"):
        new = m.group("newname").rstrip(".")
        return direct and new not in NOT_A_NEW_NAME and not new.isupper() and \
            not re.match(r"\s*(available|compliant|certified|live|integrated|supported|in|on)\b", s[m.end():], I)
    if "no longer be available" in phrase or "acquired" in phrase:
        return direct
    near = any(a in pre[-60:] for a in prod)
    maker_on_product = any(a in pre[-60:] for a in makers) and any(a in obj for a in prod)
    return direct or near or maker_on_product


def assess(pages: list[tuple[str, str]], company: dict | None = None) -> dict[str, dict]:
    """pages: [(url, text)] → {dimension: cell}. Pure (tested directly). A cell is
    {stated, value, quotes:[{text,url,testimonial?}], testimonial_only, pending_only, pending?, as_written?}.

    Customer testimonials shown on the vendor's page count only when the vendor's own copy says nothing, and are flagged.
    A statement the vendor hedges ("coming soon", "audit in progress") is kept as `pending`, never as stated."""
    prod, makers = _aliases(company or {})
    res = {d: {"stated": False, "value": None, "quotes": []} for d in DIM_IDS}
    side: dict[str, list[dict]] = {d: [] for d in DIM_IDS}  # testimonial matches, used as a labelled fallback
    pend: dict[str, list[dict]] = {d: [] for d in DIM_IDS}
    best_price: tuple | None = None
    seen: set[str] = set()
    for url, text in pages:
        for s, quoted in _sentences(text):
            key = s.lower()
            if key in seen or s.endswith("?"):
                continue
            seen.add(key)
            testimonial = quoted or bool(VOICE.search(s))
            for did, _label, _desc, rx in DIMENSIONS:
                ms = list(rx.finditer(s))
                if not ms or (did in EXCLUDE and EXCLUDE[did].search(s)):
                    continue
                cell = res[did]
                if did == "lifecycle":
                    if not testimonial and any(_lifecycle_about_this(s, m, prod, makers) for m in ms):
                        cell["stated"] = True
                        if len(cell["quotes"]) < MAX_QUOTES:
                            cell["quotes"].append({"text": s, "url": url})
                    continue
                if did == "model_choice":
                    ms = [m for m in ms if not m.group("p1") or PROVIDER[m.group("p1").lower()] != PROVIDER[m.group("p2").lower()]]
                clean = [m for m in ms if did in NO_NEGATION or not _negated(s, m)]
                if not clean:
                    continue
                firm = [m for m in clean if did in NO_HEDGE or not _hedged(s, m)]
                if not firm:
                    if not testimonial and len(pend[did]) < MAX_QUOTES:
                        pend[did].append({"text": s, "url": url})
                    continue
                if did == "integrations":
                    if testimonial:
                        continue
                    found = [(n, m) for m in firm if (n := _num(m.group("n")))
                             and (m.group("what").lower() not in ("apps", "tools") or INTEGRATION_CONTEXT.search(s))]
                    found = [(n, m) for n, m in found if n >= 5]  # "3 apps" in a plan table is a quota, not the catalogue
                    if not found:
                        continue
                    n, m = max(found, key=lambda x: x[0])
                    if cell["value"] is None or n > cell["value"]:
                        cell["value"] = n
                        cell["as_written"] = m.group("n").strip() + ("+" if m.group("plus") else "")
                        cell["quotes"] = [{"text": s, "url": url}] + [q for q in cell["quotes"] if q["url"] != url][:MAX_QUOTES - 1]
                    cell["stated"] = True
                    continue
                if did == "entry_price":
                    if testimonial or not _is_plan_line(s):
                        continue
                    for m in firm:
                        amt = float(m.group("amt").replace(",", "."))
                        if amt <= 0:
                            continue
                        unit = {"mo": "month"}.get(m.group("unit").lower(), m.group("unit").lower())
                        per = "pack/month" if m.group("pack") else unit
                        rank = (PER_RANK.get(per, 3), CUR_RANK.get(m.group("cur"), 3), amt)
                        if best_price is None or rank < best_price:
                            best_price = rank
                            cell["value"] = {"amount": amt, "currency": m.group("cur"), "per": per, "text": m.group(0).strip()}
                            cell["quotes"] = [{"text": s, "url": url}] + [q for q in cell["quotes"] if q["text"] != s][:MAX_QUOTES - 1]
                        cell["stated"] = True
                    continue
                if testimonial:
                    side[did].append({"text": s, "url": url, "testimonial": True})
                    continue
                cell["stated"] = True
                if len(cell["quotes"]) < MAX_QUOTES:
                    cell["quotes"].append({"text": s, "url": url})
    for did, cell in res.items():
        cell["testimonial_only"] = cell["pending_only"] = False
        if not cell["stated"] and side[did]:
            cell.update(stated=True, testimonial_only=True, quotes=side[did][:MAX_QUOTES])
        if pend[did]:  # hedged statements are kept as "in progress", beside or instead of firm ones
            cell["pending"] = pend[did]
            cell["pending_only"] = not cell["stated"]
    return res


def inclusion_names(company: dict) -> list[str]:
    """Lower-case names that identify a company in a sentence: product aliases, maker, and the name without its brackets."""
    prod, makers = _aliases(company)
    base = re.sub(r"\s*\(.*?\)\s*", " ", company.get("name", "")).strip().lower()
    return sorted(n for n in {*prod, *makers, base} if len(n) >= 3 and n not in GENERIC_ALIASES)


def _names_any(low: str, names) -> bool:
    return any(re.search(r"(?<!\w)" + re.escape(n) + r"(?!\w)", low) for n in names)


def inclusion(pages: list[tuple[str, str]], company: dict | None = None, others: list[str] | None = None) -> dict:
    """pages: [(url, text)] → {tier, words, quotes}: up to MAX_INCLUSION quotes of the best tier, in page order. `words` are
    the matched words, so the UI can say exactly what the page says ("AI employee") rather than a broader label.

    - builds_agents: a build verb, then agents. The sentence names the product, or is a headline in the vendor's voice that
      names no other company in the list (`others`). Agents that are people ("support agents") never count.
    - is_an_agent: the product is the subject ("Lindy is the AI employee ...", "Tasklet agents are persistent AI teammates"),
      or a headline in the second person ("Your own AI assistant ...").
    Questions, testimonials, negated or hedged sentences and lifecycle notices ("winding down the Agent Builder") never count."""
    names = inclusion_names(company or {})
    others = [n for n in (others or []) if n not in names]
    life = next(rx for d, _l, _h, rx in DIMENSIONS if d == "lifecycle")
    found: dict[str, list[tuple[dict, str]]] = {"builds_agents": [], "is_an_agent": []}
    seen: set[str] = set()
    for url, text in pages:
        for s, quoted in _sentences(text):
            low = s.lower()
            if low in seen or s.endswith("?") or quoted or VOICE.search(s) or life.search(s):
                continue
            seen.add(low)
            named = _names_any(low, names)
            if not (named or AI_WORD.search(s)):
                continue
            for tier, rx in (("builds_agents", BUILDS_AGENTS), ("is_an_agent", IS_AN_AGENT)):
                ms = [m for m in rx.finditer(s) if not _negated(s, m) and not _hedged(s, m) and not HUMAN_AGENTS.search(m.group(0))]
                if not ms:
                    continue
                headline = bool(HEADLINE[tier].search(s)) and not _names_any(low, others)
                if tier == "builds_agents":
                    ok = named or headline
                else:  # the product is the subject of "is/are ... AI <noun>", within the first clause
                    pred = [re.match(r"(meet )?" + re.escape(n) + r"( agents?)? (is|are)\b", low) for n in names]
                    ok = headline or any(p and m.start() - p.end() <= 40 for p in pred for m in ms)
                if ok and len(found[tier]) < MAX_INCLUSION:
                    found[tier].append(({"text": s, "url": url}, ms[0].group(0)))
                break
    for tier in ("builds_agents", "is_an_agent"):
        if found[tier]:
            words = found[tier][0][1]
            return {"tier": tier, "words": words if tier == "is_an_agent" else None, "quotes": [q for q, _w in found[tier]]}
    return {"tier": None, "words": None, "quotes": []}


# "Found via" pages: the roundups and articles the analyst found the names in. They are read only to record which listed
# companies each page names, with the sentence; they are never evidence of what a product can do. The guards below are
# precision-first and partial: they were built from probes and live pages, and they can still miss a name or, more rarely,
# take a sentence about something else for the company. In short:
# - a name is matched as written (case-sensitive) and must end where the name ends; a longer capitalised name ("Gemini
#   Enterprise Agent Platform") is kept as a near miss, never counted;
# - a capitalised word right before the name, or a possessive owner a few words before it ("Coinbase AgentKit",
#   "Make.com's AI tool Viktor"), makes it another company's product, unless it is the maker;
# - a one-word name, or one-word-plus-"AI" ("Dust", "Remy", "Relevance AI"), can be an ordinary word or a person, so it
#   needs a product cue right after it: "is a/an … platform" where the product word ends the phrase and no job title is in
#   it, a narrow verb phrase ("lets you", "connects with", "automates … workflows") in a sentence with no personal pronoun,
#   a generic suffix ("Gumloop Pricing"), a rename ("is now called"), a numbered list entry, a name line followed by a
#   description line, or the first cell of a table whose header names tools or products;
# - a bracketed alias that is not a former name ("AgentKit") counts only when attached to its maker ("OpenAI's AgentKit").
NAME_CONTEXT = _rx(r"\b(ai|agents?|agentic|automat\w*|workflows?|platforms?|builders?|assistants?|tools?|startup|copilot|llms?)\b")
GENERIC_NAME_FORMS = GENERIC_ALIASES | {"agent builder"}  # roundups write "AI Agent Builder" for many products
NAME_SUFFIX = r"(?:AI|Pricing|Prices?|Reviews?|Plans?|Features?|Overview|Alternatives?|Pros|Cons|Cloud)"
PRODUCT_NOUN = (r"(platforms?|tools?|builders?|assistants?|agents?|apps?|startups?|frameworks?|copilots?|workspaces?|chatbots?|"
                r"suites?|sdks?|software|solutions?|automations?|workflows?|integrations?)")
AI_ROLE = r"(ai|agentic|autonomous|virtual|digital)\s+(employees?|coworkers?|co-workers?|colleagues?|teammates?|workers?|interns?)"
# the product word must end its noun phrase: "a software engineer" and "a platform lead" are people, "a platform game" is a game
NOUN_END = (r"(?=\s*$|\s*[,.;:!?)–—]|\s+-\s|\s+(?:for|that|which|with|built|designed|made|used|aimed|focused|powered|"
            r"from|by|in|on|to|where|and|or|you|helping|offering|lets|helps|allows|enables)\b)")
ROLE_WORDS = _rx(r"\b(engineers?|writers?|founders?|co-?founders?|leads?|managers?|designers?|consultants?|developers?|editors?|"
                 r"journalists?|analysts?|ceos?|ctos?|cfos?|coos?|heads?|directors?|authors?|researchers?|reporters?|students?|"
                 r"owners?|experts?|reviewers?|investors?|partners?|advocates?|specialists?|architects?|scientists?|marketers?|"
                 r"contributors?|columnists?|hosts?|creators?|bloggers?|freelancers?|people|person|dogs?|cats?)\b")
_STOP = (r"at|of|for|in|on|with|from|by|to|who|whom|whose|which|that|and|or|our|my|his|her|their|your|he|she|covering|about|"
         r"writes|wrote|says|said")
NOUN_CUE = re.compile(r"^(?:\s*,\s*|\s+(?:is|was|are|remains|became)\s+(?:also\s+)?)(?:a|an|the|one of the)\s+"
                      r"(?P<mods>(?:(?!(?:" + _STOP + r")\b)[\w.-]+\s+){0,4})"
                      r"(?:" + PRODUCT_NOUN + r"|" + AI_ROLE + r")" + NOUN_END, I)
DESCRIPTION_LINE = re.compile(r"^(?:it is |it's )?(?:a|an|the|one of the)\s+(?P<mods>(?:(?!(?:" + _STOP + r")\b)[\w.-]+\s+){0,4})"
                              r"(?:" + PRODUCT_NOUN + r"|" + AI_ROLE + r")" + NOUN_END, I)
VERB_CUE = re.compile(r"^\s+(?:also\s+)?(?:(?:lets|helps|allows|enables)\s+(?:you|users|teams|businesses|companies|developers|anyone|"
                      r"organi[sz]ations|employees|non-technical)\b"
                      r"|(?:connects|integrates)\s+(?:with|to)\b"
                      r"|(?:automates|orchestrates|deploys|builds|creates|runs)\s+(?:[\w-]+\s+){0,3}(?:workflows?|tasks?|agents?|"
                      r"processes|automations?|apps?)\b"
                      r"|(?:offers|provides|supports|includes)\s+(?:[\w-]+\s+){0,3}(?:integrations?|templates?|connectors?|agents?|"
                      r"workflows?|automations?|plans?|tiers?)\b)", I)
PERSONAL = _rx(r"\b(he|she|him|his|her|hers|himself|herself|readers?|subscribers?|listeners?)\b")
RENAME_CUE = re.compile(r"^\s+(?:is now called|is now known as|has been renamed|was renamed|rebranded|\(formerly)\b", I)
RENAMED_TO = re.compile(r"\b(?:now called|now known as|renamed(?: to| as)?|rebranded(?: to| as)?|formerly)\s+$", I)
# "Gumloop Pricing", "n8n Cloud", "its own Agentforce product aimed at …": a suffix, or a product word that ends the phrase
SUFFIX_CUE = re.compile(r"^[ \t]+(?:" + NAME_SUFFIX + r"\b|(?:products?|platforms?|workspaces?|assistants?|copilots?)" + NOUN_END + r")")
TABLE_HEADER = _rx(r"\b(tools?|platforms?|products?|builders?|apps?|software|solutions?|agents?)\b")
LEAD_WORDS = {w.lower() for w in (
    "the a an and or but with without using use try meet like unlike while both then also only pick choose consider compare best "
    "top vs versus for in on at by from to of if is was our my your their its this that these those each every some many most "
    "other another plus not so because although though why how what when where which who here there new see read").split()}
FOUND_VIA_MIN_CHARS = 500   # a page with less text than this was not really read (a consent wall, a JS shell)
FOUND_VIA_MIN_SHARE = 0.25  # nor was one with under a quarter of the text of its last good read
FOUND_VIA_RULES = hashlib.sha256("\x1f".join([
    NAME_CONTEXT.pattern, json.dumps(sorted(GENERIC_NAME_FORMS)), NAME_SUFFIX, NOUN_CUE.pattern, DESCRIPTION_LINE.pattern,
    ROLE_WORDS.pattern, VERB_CUE.pattern, PERSONAL.pattern, RENAME_CUE.pattern, RENAMED_TO.pattern, SUFFIX_CUE.pattern,
    TABLE_HEADER.pattern, json.dumps(sorted(LEAD_WORDS)), str(FOUND_VIA_MIN_CHARS), str(FOUND_VIA_MIN_SHARE),
    "forms:v3", "entry:v3", "near:v2", "owner:v2", "alias-attached:v1", "unquoted-first:v1", "rename-possessive:v1"]).encode()).hexdigest()[:12]


def name_forms(company: dict) -> list[dict]:
    """How a company's name is written: 'Remy (formerly MindStudio)' gives Remy and MindStudio; 'Microsoft Copilot Studio'
    with maker Microsoft gives Copilot Studio too. A bracketed alias that is not a former name ('OpenAI Agent Builder
    (AgentKit)') is only that product when attached to its maker ('OpenAI's AgentKit'). The maker alone is not the product."""
    name, maker = company.get("name", ""), (company.get("maker") or "").strip()
    base = re.sub(r"\s*\(.*?\)\s*", " ", name).strip()
    forms: dict[str, str | None] = {base: None}
    for x in re.findall(r"\((.*?)\)", name):
        former = re.match(r"^(formerly|previously|now)\s+", x, I)
        forms.setdefault(x[former.end():] if former else x, None if former else maker or None)
    if maker and base.lower().startswith(maker.lower() + " "):
        forms.setdefault(base[len(maker) + 1:], None)
    return [{"form": f, "needs": n} for f, n in sorted(forms.items()) if len(f) >= 3 and f.lower() not in GENERIC_NAME_FORMS]


def _maker_words(company: dict) -> set[str]:
    maker = (company.get("maker") or "").strip()
    return {maker.lower(), re.sub(r",?\s+(inc|ltd|llc|labs|foundation)\.?$", "", maker, flags=I).lower()} - {""}


def _owned_by_other(before: str, makers: set[str]) -> bool:
    """'Coinbase AgentKit', "Inngest's AgentKit", "Make.com's AI tool Viktor", "Coinbase's open-source AgentKit": the name is
    another company's product. Looks back over the words right before the name, up to punctuation or a common word."""
    toks = re.findall(r"[\w.'’&-]+|[^\w\s]", before)
    for k, w in enumerate(reversed(toks)):
        if k >= 4 or not re.match(r"\w", w) or w.lower() in LEAD_WORDS:
            return False
        if re.sub(r"['’]s$", "", w).lower() in makers:
            return False
        if re.search(r"['’]s$", w):
            return True                       # a possessive owner that is not the maker
        if k == 0 and w[0].isupper():
            return True                       # a capitalised word right before the name
        if not (w.islower() or (w.isupper() and len(w) <= 4)):
            return False                      # not a modifier of this name: stop looking
    return False


def _cue(after: str, before: str, sentence: str) -> bool:
    """A product cue next to a one-word name (see the rules above)."""
    m = NOUN_CUE.match(after)
    if m and not ROLE_WORDS.search(m.group("mods") or ""):
        return True
    s = SUFFIX_CUE.match(after)
    if s and not ROLE_WORDS.match(after[s.end():].lstrip()):
        return True
    if (RENAME_CUE.match(after) or RENAMED_TO.search(before)) and not re.match(r"['’]s\b", after):
        return True                           # "formerly Lindy's head of growth" is about a person, not a rename
    return bool(VERB_CUE.match(after) and NAME_CONTEXT.search(sentence) and not PERSONAL.search(sentence))


def names_on_page(text: str, companies: list[dict]) -> dict[str, dict]:
    """{slug: {quote, as_written}} for the first sentence (or, failing that, the line) on a page that names each company,
    by the rules above; else {slug: {near_miss: {quote, as_written, longer, only_inside}}} where the name was seen inside a
    longer capitalised name (only_inside: every occurrence of it on the page is inside one), so the analyst sees it."""
    sents = _sentences(text)
    lines = [re.sub(r"\s+", " ", ln).strip(" -*#>") for ln in text.splitlines()]
    lines = [ln.strip(" |") if "|" in ln else ln for ln in lines]
    flat = re.sub(r"[ \t]+", " ", text)
    # the page's own sentences first; a quoted testimonial only when nothing else on the page names the company
    candidates = ([(s, None) for s, q in sents if not q] + [(ln, i) for i, ln in enumerate(lines) if ln]
                  + [(s, None) for s, q in sents if q])
    candidates = [(x, i) for x, i in candidates if len(x) <= 400]
    raw_lines = text.splitlines()

    def entry_ok(f: str, x: str, i: int | None) -> bool:
        """A list entry, name line or table row that is the name itself."""
        if re.fullmatch(r"\d{1,2}[.)]\s*" + re.escape(f) + r"(\s+" + NAME_SUFFIX + r")?\s*[:.]?", x):
            return True                       # "9. Relevance AI"
        if i is None:
            return False
        if re.fullmatch(re.escape(f) + r"\s*[:.]?", x):  # a name line: only with a description line right after it
            nxt = next((ln for ln in lines[i + 1:i + 3] if ln), "")
            m = DESCRIPTION_LINE.match(nxt)
            return bool(m and not ROLE_WORDS.search(m.group("mods") or ""))
        if re.match(re.escape(f) + r"\s*\|", x) and "|" in raw_lines[i]:  # a table row: only under a header naming tools
            j = i
            while j > 0 and "|" in raw_lines[j - 1]:
                j -= 1
            return j < i and bool(TABLE_HEADER.search(raw_lines[j]))
        return False

    out: dict[str, dict] = {}
    for c in companies:
        makers = _maker_words(c)
        maker = (c.get("maker") or "").strip()
        near = None
        for nf in name_forms(c):
            f, needs = nf["form"], nf["needs"]
            pat = re.escape(f)
            if maker and f.startswith(maker + " "):  # "OpenAI's Agent Builder" is OpenAI Agent Builder
                pat = re.escape(maker) + r"(?:['’]s)?\s+" + re.escape(f[len(maker) + 1:])
            rx = re.compile(r"(?<![\w.])" + pat + r"(?!\w)")
            longer = re.compile(r"^[ \t]+(?!" + NAME_SUFFIX + r"\b)((?-i:[A-Z][\w.-]*)(?:[ \t]+(?-i:[A-Z][\w.-]*)){0,3})")
            one_word = " " not in f or bool(re.fullmatch(r"\S+ AI", f))
            hit = None
            for x, i in candidates:
                for m in rx.finditer(x):
                    before, after = x[:m.start()], x[m.end():]
                    if needs:  # the alias counts only when attached to its maker
                        n = re.escape(needs)
                        if (re.search(n + r"(?:['’]s)?\s+$", before) or re.match(r"\s+(?:by|from)\s+" + n + r"\b", after)
                                or (re.match(r"\s*\)", after) and re.search(n + r"\b[^()]*\(\s*$", before))):
                            hit = x
                            break
                        continue
                    if _owned_by_other(before, makers):
                        continue
                    lm = longer.match(after)
                    if lm:
                        if near is None and (not one_word or NAME_CONTEXT.search(x)):
                            occ = [o for o in rx.finditer(flat)]
                            near = {"quote": x, "as_written": f, "longer": f"{f} {lm.group(1)}",
                                    "only_inside": all(longer.match(flat[o.end():]) for o in occ)}
                        continue
                    if one_word and not (entry_ok(f, x, i) or _cue(after, before, x)):
                        continue
                    hit = x
                    break
                if hit:
                    break
            if hit:
                out[c["slug"]] = {"quote": hit, "as_written": f}
                break
        if c["slug"] not in out and near:
            out[c["slug"]] = {"near_miss": near}
    return out


def _read_found_via(conn: sqlite3.Connection, landscape: str, companies: list[dict], robots: dict, summary: dict) -> list[dict]:
    """Read each Found-via page and record, per company, the pages that name it (`<landscape>:_found_via`, with history).
    - A page that cannot be read, or that comes back with too little text to have been read (a consent wall, a script-only
      shell: under FOUND_VIA_MIN_CHARS, or under FOUND_VIA_MIN_SHARE of its last good read), keeps what it said last time;
      its status is recorded, and it is never fetched another way.
    - A page taken out of the seed's list takes its quotes with it.
    - If no page can be read, nothing is written.
    - Quotes are kept in the seed's page order; each keeps the date its page first matched the company and the rules that
      matched it, so a page that fails and comes back does not churn the history. A new rule set, a new page list or a page
      re-read under new rules is recorded as a re-assessment."""
    sd = seed(landscape)
    via = list(sd.get("discovered_via", []))
    order = {u: i for i, u in enumerate(via)}
    pages_hash = hashlib.sha256("\x1f".join(via).encode()).hexdigest()[:16]
    last = {p["url"]: p for p in (_read_state(conn, landscape).get("found_via") or {}).get("pages", [])}
    pages: list[dict] = []
    named: dict[str, list[dict]] = {c["slug"]: [] for c in companies}
    near: dict[str, list[dict]] = {c["slug"]: [] for c in companies}
    for url in via:
        entry: dict = {"url": url}
        ok_chars = (last.get(url) or {}).get("ok_chars")
        try:
            allowed = _robots_allows(conn, url, robots)
            if allowed is not True:
                entry["status"] = "robots_unavailable" if allowed is None else "robots_disallowed"
            else:
                r = fetch(conn, url, retries=1, timeout=25)
                final = getattr(r, "final_url", None)
                if final and reg_domain(urlparse(final).hostname or "") != reg_domain(urlparse(url).hostname or ""):
                    entry.update(status="offsite_redirect", detail=final[:200])
                else:
                    text = page_text(r.text, url)
                    if len(text) < FOUND_VIA_MIN_CHARS or (ok_chars and len(text) < FOUND_VIA_MIN_SHARE * ok_chars):
                        entry.update(status="thin", chars=len(text),
                                     detail=f"only {len(text)} characters of text" + (f" (last good read: {ok_chars})" if ok_chars else ""))
                    else:
                        found = names_on_page(text, companies)
                        ok_chars = len(text)
                        entry.update(status="ok", chars=len(text), names=sorted(k for k, v in found.items() if "quote" in v))
                        for slug, f in found.items():
                            if "quote" in f:
                                named[slug].append({"url": url, "text": f["quote"], "as_written": f["as_written"]})
                            else:
                                nm = f["near_miss"]
                                near[slug].append({"url": url, "text": nm["quote"], "as_written": nm["as_written"],
                                                   "longer": nm["longer"], "only_inside": nm["only_inside"]})
        except FetchError as e:
            entry.update(status="error", detail=str(e)[:200])
        if ok_chars:
            entry["ok_chars"] = ok_chars
        summary["found_via_ok" if entry["status"] == "ok" else "found_via_not_read"] += 1
        pages.append(entry)
    read = {p["url"] for p in pages if p["status"] == "ok"}
    if not read:
        return pages  # nothing was read: what the pages said last time stands, and no history row is written
    at = now_iso()
    with tx(conn):
        for c in companies:
            key = f"{landscape}:_found_via"
            prev = conn.execute("SELECT value, valid_from FROM observations WHERE entity_id=? AND key=? AND valid_to IS NULL",
                                (c["id"], key)).fetchone()
            pv = loads(prev["value"], {}) if prev else {}
            since = (prev["valid_from"] or at)[:10] if prev else at[:10]
            old_q, old_n = pv.get("quotes", []), pv.get("near_misses", [])

            def merge(fresh: list[dict], old: list[dict]) -> list[dict]:
                # the date a page first matched the company carries over while it keeps matching (whatever sentence is quoted)
                was = {q["url"]: q.get("first_read") or since for q in old}
                out = [{**q, "first_read": was.get(q["url"], at[:10]), "rules": FOUND_VIA_RULES} for q in fresh]
                # a page in the list but not read this time keeps what it said, as it was; a page out of the list is dropped
                out += [{**q, "first_read": q.get("first_read") or since} for q in old if q["url"] in order and q["url"] not in read]
                return sorted(out, key=lambda q: (order.get(q["url"], len(order)), q["url"]))

            quotes, near_misses = merge(named[c["slug"]], old_q), merge(near[c["slug"]], old_n)
            reread = any(q.get("rules") != FOUND_VIA_RULES for q in old_q + old_n if q["url"] in read)
            reassessed = bool(prev) and ((pv.get("method"), pv.get("rules"), pv.get("pages_hash")) != (METHOD, FOUND_VIA_RULES, pages_hash)
                                         or reread)
            record_observation(conn, c["id"], f"landscape.{landscape}", key,
                               {"quotes": quotes, "near_misses": near_misses, "method": METHOD, "rules": FOUND_VIA_RULES,
                                "pages_hash": pages_hash},
                               category="independent_observation" if quotes else "unknown",
                               origin=ORIGIN_REASSESSED if reassessed else ORIGIN, as_of=at[:10], significance=0.05,
                               source_urls=sorted({q["url"] for q in quotes}) or sorted(read))
    return pages


def _category(cell: dict) -> tuple[str, str]:
    if cell["stated"] and cell.get("testimonial_only"):
        return "user_experience", "customer_quote"
    if cell["stated"]:
        return "vendor_claim", "stated"
    if cell.get("pending_only"):
        return "vendor_claim", "in_progress"
    return "unknown", "not_stated"


# ------------------------------------------------------------------------------------------------ refresh
def _shape(v: dict) -> str:
    return json.dumps([v.get("stated"), v.get("value"), v.get("pending_only")], sort_keys=True)


def _seen_recently(conn: sqlite3.Connection, eid: str, key: str, cell: dict) -> bool:
    """True when a closed observation of this cell, read with the same method within ALTERNATION_DAYS, had this value."""
    cutoff = (datetime.now(timezone.utc) - timedelta(days=ALTERNATION_DAYS)).replace(microsecond=0).isoformat()
    want = _shape(cell)
    for r in conn.execute("""SELECT value FROM observations WHERE entity_id=? AND key=? AND valid_to IS NOT NULL AND valid_to >= ?
                             ORDER BY id DESC LIMIT 12""", (eid, key, cutoff)):
        v = loads(r[0], {})
        if v.get("method") == METHOD and _shape(v) == want:
            return True
    return False


def _variants(conn: sqlite3.Connection, eid: str, key: str) -> list:
    """The distinct values a cell alternated between in the last ALTERNATION_DAYS (empty unless it alternated)."""
    cutoff = (datetime.now(timezone.utc) - timedelta(days=ALTERNATION_DAYS)).replace(microsecond=0).isoformat()
    if not conn.execute("SELECT 1 FROM changes WHERE entity_id=? AND key=? AND origin=? AND detected_at >= ? LIMIT 1",
                        (eid, key, ORIGIN_ALTERNATING, cutoff)).fetchone():
        return []
    out, seen = [], set()
    for r in conn.execute("""SELECT value FROM observations WHERE entity_id=? AND key=? AND (valid_to IS NULL OR valid_to >= ?)
                             ORDER BY id DESC LIMIT 24""", (eid, key, cutoff)):
        v = loads(r[0], {})
        if v.get("method") != METHOD or _shape(v) in seen:
            continue
        seen.add(_shape(v))
        out.append({"stated": v.get("stated"), "value": v.get("value"), "as_written": v.get("as_written")})
    return out if len(out) > 1 else []


def _read_state(conn: sqlite3.Connection, landscape: str) -> dict:
    r = conn.execute("SELECT value FROM meta WHERE key=?", (f"landscape_read:{landscape}",)).fetchone()
    return loads(r[0], {}) if r else {}


def refresh(conn: sqlite3.Connection, landscape: str = "agent_builders", only: list[str] | None = None,
            heartbeat: Callable[[], None] | None = None) -> dict:
    companies = ensure_entities(conn, landscape)
    robots: dict = {}
    summary = {"landscape": landscape, "companies": 0, "pages_ok": 0, "pages_failed": 0, "robots_disallowed": 0, "robots_unavailable": 0,
               "added": 0, "changed": 0, "unchanged": 0, "reassessed": 0, "alternating": 0, "reworded": 0, "kept_page_failed": 0, "skipped_no_pages": [], "at": now_iso(),
               "found_via_ok": 0, "found_via_not_read": 0}
    state = _read_state(conn, landscape)
    for c in companies:
        if only and c["slug"] not in only:
            continue
        if heartbeat:
            heartbeat()
        pages, checked = [], []
        for url in c["pages"]:
            try:
                allowed = _robots_allows(conn, url, robots)
                if allowed is None:
                    checked.append({"url": url, "status": "robots_unavailable"})
                    summary["robots_unavailable"] += 1
                    continue
                if not allowed:
                    checked.append({"url": url, "status": "robots_disallowed"})
                    summary["robots_disallowed"] += 1
                    continue
                r = fetch(conn, url, retries=2, timeout=25)
                final = getattr(r, "final_url", None)
                if final and reg_domain(urlparse(final).hostname or "") != reg_domain(urlparse(url).hostname or ""):
                    checked.append({"url": url, "status": "offsite_redirect", "detail": final[:200]})  # quotes would cite the wrong site
                    summary["pages_failed"] += 1
                    continue
                text = page_text(r.text, url)
                checked.append({"url": url, "status": "ok", "chars": len(text)})
                pages.append((url, text))
                summary["pages_ok"] += 1
            except FetchError as e:
                checked.append({"url": url, "status": "error", "detail": str(e)[:200]})
                summary["pages_failed"] += 1
        summary["companies"] += 1
        read_at = now_iso()
        ok_urls = [u for u, _ in pages]
        not_read = {p["url"] for p in checked if p["status"] != "ok"}
        pages_hash = hashlib.sha256(json.dumps(sorted(c["pages"])).encode()).hexdigest()[:16]
        with tx(conn):
            # coverage is always recorded (its own key), so a failed read is visible even when every cell is kept
            record_observation(conn, c["id"], f"landscape.{landscape}", f"{landscape}:_coverage",
                               {"pages": [{k: v for k, v in p.items() if k != "chars"} for p in checked]},
                               category="independent_observation", origin=ORIGIN, as_of=read_at[:10], significance=0.05,
                               source_urls=ok_urls, extra={"chars": {p["url"]: p.get("chars") for p in checked}, "read_at": read_at})
            state.setdefault("companies", {})[c["slug"]] = {"at": read_at, "pages_ok": len(pages), "pages_not_read": len(not_read)}
            if not pages:  # nothing read: keep the previous observations rather than record "not stated"
                summary["skipped_no_pages"].append(c["slug"])
                continue
            for u in ok_urls:
                upsert_source(conn, u, kind="primary", origin=ORIGIN)
            inc = inclusion(pages, c, [n for o in companies if o["slug"] != c["slug"] for n in inclusion_names(o)])
            prev = conn.execute("SELECT value, source_urls FROM observations WHERE entity_id=? AND key=? AND valid_to IS NULL",
                                (c["id"], f"{landscape}:_inclusion")).fetchone()
            pv = loads(prev["value"], {}) if prev else {}
            if not (pv.get("quotes") and not_read & set(loads(prev["source_urls"], []))):
                # like coverage: its own key, kept in history, never a market change (see NOT_A_MARKET_CHANGE_SQL).
                # A change of method or rules is recorded as a re-assessment, as the cells are.
                rules_changed = bool(prev) and (pv.get("method"), pv.get("rules")) != (METHOD, INCLUSION_RULES)
                record_observation(conn, c["id"], f"landscape.{landscape}", f"{landscape}:_inclusion",
                                   {**inc, "method": METHOD, "rules": INCLUSION_RULES},
                                   category="vendor_claim" if inc["quotes"] else "unknown", origin=ORIGIN_REASSESSED if rules_changed else ORIGIN,
                                   as_of=read_at[:10], significance=0.05, source_urls=sorted({q["url"] for q in inc["quotes"]}) or ok_urls)
            for did, cell in assess(pages, c).items():
                key = f"{landscape}:{did}"
                prev = conn.execute("SELECT value, source_urls FROM observations WHERE entity_id=? AND key=? AND valid_to IS NULL",
                                    (c["id"], key)).fetchone()
                pv = loads(prev["value"], {}) if prev else {}
                if prev and (pv.get("stated") or pv.get("pending_only")) and not_read & set(loads(prev["source_urls"], [])):
                    summary["kept_page_failed"] += 1  # the page that said it was not read this time: keep what it said
                    continue
                flip = (pv.get("stated"), pv.get("value"), pv.get("pending_only")) != (cell["stated"], cell["value"], cell["pending_only"])
                method_changed = bool(prev) and (pv.get("method"), pv.get("pages_hash"), pv.get("rules")) != (METHOD, pages_hash, RULES[did])
                if not prev:
                    sig, origin = 0.1, ORIGIN  # first recorded: a baseline, not a vendor change
                elif method_changed:
                    sig, origin = 0.15, ORIGIN_REASSESSED
                elif flip and _seen_recently(conn, c["id"], key, cell):
                    sig, origin = 0.2, ORIGIN_ALTERNATING  # back to a recent value: the page varies between reads
                elif not flip:
                    sig, origin = 0.1, ORIGIN_REWORDED  # copy edits and page variants: kept in history, not a vendor change
                else:
                    sig, origin = (0.7 if did == "lifecycle" else 0.55), ORIGIN
                category, status = _category(cell)
                urls = sorted({q["url"] for q in cell["quotes"] + cell.get("pending", [])}) or ok_urls
                st = record_observation(conn, c["id"], f"landscape.{landscape}", key, {**cell, "method": METHOD, "pages_hash": pages_hash, "rules": RULES[did]},
                                        category=category, origin=origin, status=status, source_urls=urls, as_of=read_at[:10],
                                        extra={"pages_checked": checked}, significance=sig)
                summary[st] += 1
                if st == "changed" and origin == ORIGIN_REASSESSED:
                    summary["reassessed"] += 1
                if st == "changed" and origin == ORIGIN_ALTERNATING:
                    summary["alternating"] += 1
                if st == "changed" and origin == ORIGIN_REWORDED:
                    summary["reworded"] += 1
    if not only:  # the Found-via pages are read on a full refresh
        state["found_via"] = {"at": now_iso(), "pages": _read_found_via(conn, landscape, companies, robots, summary)}
    state["at"] = summary["at"]
    conn.execute("INSERT INTO meta(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                 (f"landscape_read:{landscape}", json.dumps(state)))
    conn.commit()
    return summary


# ------------------------------------------------------------------------------------------------ read model
def matrix(conn: sqlite3.Connection, landscape: str = "agent_builders") -> dict:
    sd = seed(landscape)
    state = _read_state(conn, landscape)
    companies = []
    last_change = None
    for c in sd["companies"]:
        eid = entity_id(c, conn)
        cells, coverage, included, found_via = {}, None, None, None
        for r in conn.execute("""SELECT key, value, category, status, source_urls, as_of, valid_from FROM observations
                                 WHERE entity_id=? AND key LIKE ? AND valid_to IS NULL""", (eid, f"{landscape}:%")):
            dim = r["key"].split(":", 1)[1]
            v = loads(r["value"], {})
            if dim == "_coverage":
                coverage = v.get("pages")
                continue
            if dim == "_found_via":
                own = {reg_domain(urlparse(pg["url"] if isinstance(pg, dict) else pg).hostname or "") for pg in c["pages"]}
                mark = lambda qs: [{k: x for k, x in q.items() if k != "rules"}  # noqa: E731
                                   | {"own_site": reg_domain(urlparse(q["url"]).hostname or "") in own,
                                      "current_rules": q.get("rules") == FOUND_VIA_RULES} for q in qs]
                found_via = {"quotes": mark(v.get("quotes", [])), "near_misses": mark(v.get("near_misses", [])),
                             "as_of": r["as_of"], "since": r["valid_from"], "category": r["category"]}
                continue
            if dim == "_inclusion":
                included = {k: x for k, x in v.items() if k not in ("method", "rules")}
                included.update(as_of=r["as_of"], category=r["category"], source_urls=loads(r["source_urls"], []))
                continue
            v.pop("method", None)
            v.pop("pages_hash", None)
            v.pop("rules", None)
            cells[dim] = {**v, "category": r["category"], "status": r["status"], "as_of": r["as_of"], "since": r["valid_from"],
                          "source_urls": loads(r["source_urls"], [])}
            if var := _variants(conn, eid, r["key"]):
                cells[dim]["variants"] = var
            last_change = max(last_change or "", r["valid_from"])
        n_changes = conn.execute("""SELECT COUNT(*) FROM changes WHERE entity_id=? AND key LIKE ? AND key NOT LIKE ? ESCAPE '\\'
                                    AND change_type='changed' AND origin=?""", (eid, f"{landscape}:%", META_KEYS.format(landscape), ORIGIN)).fetchone()[0]
        companies.append({"id": eid, "slug": c["slug"], "name": c["name"], "maker": c.get("maker"), "maker_source": c.get("maker_source"),
                          "kind": c.get("kind"), "pages": c["pages"], "coverage": coverage, "inclusion": included, "found_via": found_via, "cells": cells, "changes": n_changes,
                          "read_at": (state.get("companies") or {}).get(c["slug"], {}).get("at"),
                          "stated": sum(1 for d in DIM_IDS if (cells.get(d) or {}).get("stated") and not cells[d].get("testimonial_only")),
                          "customer_quoted": sum(1 for d in DIM_IDS if (cells.get(d) or {}).get("testimonial_only")),
                          "in_progress": sum(1 for d in DIM_IDS if (cells.get(d) or {}).get("pending_only"))})
    return {"landscape": landscape, "title": sd["title"], "selection": sd["selection"], "discovered_via": sd["discovered_via"],
            "found_via_read": state.get("found_via"),
            "kind_note": sd.get("kind_note"), "method": METHOD,
            "dimensions": [{"id": d, "label": lbl, "description": desc} for d, lbl, desc, _ in DIMENSIONS],
            "companies": companies, "last_read": state.get("at"), "last_change": last_change,
            "note": "Each filled cell quotes the vendor's own page (vendor_claim). A dash means the pages read did not state it; it does "
                    "not mean the product lacks it. No model was used and nothing is scored or ranked."}


CHANGE_KINDS = ("vendor_change", "first_recorded", "reassessed", "alternating", "reworded")
META_KEYS = "{}:\\_%"  # LIKE pattern (ESCAPE '\\') for a landscape's own bookkeeping keys: _coverage, _inclusion, _found_via
# (format it with "%" for every landscape, as NOT_A_MARKET_CHANGE_SQL does)


def changes(conn: sqlite3.Connection, landscape: str = "agent_builders", limit: int = 100,
            kinds: tuple[str, ...] = ("vendor_change",)) -> list[dict]:
    """The landscape's change log. kind: vendor_change (a later read of the same pages, with the same method, found something
    different), first_recorded (the first read of a cell), reassessed (the method, the page list or the dimension's rules changed), alternating
    (the page went back to a value it showed recently: likely an A/B test or a page variant), reworded (same assessment,
    different quoted wording)."""
    from ..db import rows
    kinds = tuple(k for k in kinds if k in CHANGE_KINDS) or ("vendor_change",)
    marks = ",".join("?" * len(kinds))
    return rows(conn.execute(f"""SELECT * FROM (
                                   SELECT c.entity_id, e.name, c.key, c.change_type, c.old_value, c.new_value, c.significance, c.detected_at,
                                          c.source_urls, CASE WHEN c.origin=? THEN 'reassessed' WHEN c.origin=? THEN 'alternating' WHEN c.origin=? THEN 'reworded'
                                          WHEN c.change_type='added' THEN 'first_recorded'
                                          ELSE 'vendor_change' END AS kind, c.id AS cid
                                   FROM changes c JOIN entities e ON e.id=c.entity_id
                                   WHERE c.origin LIKE 'landscape%' AND c.key LIKE ? AND c.key NOT LIKE ? ESCAPE '\\'
                                   AND NOT (c.change_type='added' AND c.new_value LIKE '[not\\_stated]%' ESCAPE '\\'))
                                 WHERE kind IN ({marks}) ORDER BY cid DESC LIMIT ?""",
                             (ORIGIN_REASSESSED, ORIGIN_ALTERNATING, ORIGIN_REWORDED, f"{landscape}:%", META_KEYS.format(landscape), *kinds, min(limit, 500))),
                ("source_urls",))


# Landscape rows that are not vendor changes (first reads, re-assessments, coverage, inclusion) or that say "not stated" stay out of
# the global change feed and the briefing, where "not stated" could be read as "lacks it".
NOT_A_MARKET_CHANGE_SQL = ("NOT (c.origin LIKE 'landscape%' AND (c.origin != 'landscape' OR c.change_type != 'changed' "
                           f"OR c.key LIKE '{META_KEYS.format('%')}' ESCAPE '\\' OR c.new_value LIKE '[not\\_stated]%' ESCAPE '\\'))")
