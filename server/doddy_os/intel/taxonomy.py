"""Deterministic taxonomies: Agent Failure Atlas modes and consumer-demand themes.

Classification is rule-based (transparent, reproducible, free). An LLM pass can
refine labels later, but rules are the baseline and are versioned here."""
from __future__ import annotations

import re

TAXONOMY_VERSION = "2026-12-08.1"

FAILURE_MODES: list[dict] = [
    {"id": "intent", "name": "Incorrect intent understanding",
     "patterns": [r"misunderst", r"wrong (thing|task|person)", r"not what i (asked|wanted)", r"misread", r"misinterpret", r"ignored (my|the) instruction"],
     "root_causes": ["Ambiguous request without clarification policy", "Weak user model / missing preferences", "Over-eager execution before confirming scope"],
     "mitigations": ["Clarify-before-act policy for high-cost or irreversible actions", "Restate interpreted goal + success criteria to the user", "Personal preference retrieval before planning"],
     "regression_tests": ["Ambiguous errand request must trigger one clarifying question", "Interpreted goal restatement matches gold intent on 30 ambiguous prompts"]},
    {"id": "planning", "name": "Poor planning",
     "patterns": [r"\bplan(ning)?\b.*(bad|poor|wrong|fail)", r"gave up", r"took the long way", r"too many steps", r"over-?engineer"],
     "root_causes": ["No explicit plan representation", "No re-planning after new observations"],
     "mitigations": ["Explicit plan with checkpoints and re-plan triggers", "Plan critique by a cheaper verifier model"],
     "regression_tests": ["Multi-step errand completes within step budget", "Re-plan when a booking slot disappears"]},
    {"id": "memory", "name": "Memory failures",
     "patterns": [r"forg[eo]t", r"\bmemory\b", r"doesn'?t remember", r"didn'?t remember", r"remember(ed)? wrong", r"lost (the )?context", r"amnesia"],
     "root_causes": ["No durable episodic store", "Poor consolidation / overwrite of facts", "Session-scoped context only"],
     "mitigations": ["Typed memory (episodic/semantic/procedural) with provenance", "Consolidation jobs + conflict detection", "User-visible, editable memory"],
     "regression_tests": ["Preference stated in session 1 applied in session 5", "Updated fact supersedes stale fact without duplication"]},
    {"id": "retrieval", "name": "Incorrect context retrieval",
     "patterns": [r"wrong (file|email|contact|event|document)", r"pulled (the )?wrong", r"irrelevant (info|context)", r"hallucinat"],
     "root_causes": ["Embedding-only retrieval without structured filters", "No entity resolution"],
     "mitigations": ["Hybrid retrieval (structured + lexical + semantic)", "Entity resolution on people/places", "Cite retrieved items to user"],
     "regression_tests": ["Two contacts with same first name resolved correctly"]},
    {"id": "tool_selection", "name": "Wrong tool selection",
     "patterns": [r"wrong (tool|app|integration)", r"used (the )?browser instead", r"should have (used|called)"],
     "root_causes": ["Large flat tool lists", "Missing tool descriptions/affordances"],
     "mitigations": ["Tool routing by capability graph", "Few-shot tool selection evals"],
     "regression_tests": ["Calendar question answered via calendar connector, not web search"]},
    {"id": "tool_execution", "name": "Failed tool execution",
     "patterns": [r"\berror\b", r"crash", r"broke", r"broken", r"failed to", r"doesn'?t work", r"stopped working", r"not working", r"bug"],
     "root_causes": ["Brittle UI automation", "API schema drift", "No retries/idempotency"],
     "mitigations": ["Typed tool contracts + schema validation", "Idempotent retries with backoff", "Prefer APIs over UI automation"],
     "regression_tests": ["Connector contract tests in CI against recorded fixtures"]},
    {"id": "auth", "name": "Authentication",
     "patterns": [r"log ?in", r"sign ?in", r"\bauth(entication|enticate|orization|orize|orise)?\b", r"2fa|captcha|otp|verification code", r"logged out", r"session expired"],
     "root_causes": ["Session expiry during background work", "Bot detection / CAPTCHA"],
     "mitigations": ["Session health checks before long tasks", "Human-in-the-loop handoff for 2FA", "Official APIs/OAuth over scraping"],
     "regression_tests": ["Expired token triggers re-auth prompt, not silent failure"]},
    {"id": "permissions", "name": "Permissions",
     "patterns": [r"permission", r"without asking", r"didn'?t ask", r"approv", r"consent", r"unauthori[sz]ed"],
     "root_causes": ["Coarse permission model", "No action-risk classification"],
     "mitigations": ["Action risk tiers with per-tier approval", "Scoped, revocable grants", "Audit log visible to user"],
     "regression_tests": ["Payment above threshold always requires approval"]},
    {"id": "state", "name": "State management",
     "patterns": [r"duplicate", r"twice", r"double[- ]booked", r"lost (my|the) (progress|task)", r"out of sync", r"stale"],
     "root_causes": ["Non-durable workflow state", "No idempotency keys"],
     "mitigations": ["Durable workflow engine with checkpoints", "Idempotency keys on side effects"],
     "regression_tests": ["Crash mid-booking resumes without double booking"]},
    {"id": "loops", "name": "Infinite execution loops",
     "patterns": [r"\bloop", r"kept (trying|going|retrying)", r"stuck", r"never (finished|ended|stopped)", r"spinning", r"hang(s|ing)?\b"],
     "root_causes": ["No step/time/cost budget", "No progress detection"],
     "mitigations": ["Step, time and cost budgets per task", "Progress detector + escalation to user"],
     "regression_tests": ["Unsatisfiable task terminates within budget with honest report"]},
    {"id": "false_completion", "name": "False completion claims",
     "patterns": [r"said (it was )?done", r"claimed", r"pretend", r"lied", r"said it (sent|booked|called|did)", r"never actually", r"fake", r"false(ly)? (complete|success)"],
     "root_causes": ["No outcome verification", "Reward for confident completion messages"],
     "mitigations": ["Post-condition verification before reporting success", "Evidence artifacts (receipts, screenshots) attached to completions"],
     "regression_tests": ["Blocked task never reported as complete (false-completion rate = 0 on fixture set)"]},
    {"id": "recovery", "name": "Poor error recovery",
     "patterns": [r"didn'?t (retry|recover)", r"just stopped", r"no (error|feedback)", r"silently", r"gave no reason"],
     "root_causes": ["Exceptions swallowed", "No fallback strategies"],
     "mitigations": ["Typed error taxonomy with recovery strategies", "Fallback channel (e.g., call → email)"],
     "regression_tests": ["Simulated 500 from provider recovers via retry or fallback"]},
    {"id": "missed_proactive", "name": "Missed proactive opportunities",
     "patterns": [r"didn'?t (remind|notice|tell me|notify)", r"should have (reminded|told|warned)", r"missed (the|my) (deadline|appointment|reminder)", r"routines? (are )?late", r"reminder.*(late|missed)"],
     "root_causes": ["No event triggers / unreliable schedulers", "Weak salience model"],
     "mitigations": ["Event-driven triggers with SLOs", "Scheduler monitoring + late-fire alerts"],
     "regression_tests": ["Reminder fires within 60s of due time in 99% of fixture runs"]},
    {"id": "unwanted_proactive", "name": "Unwanted proactive interventions",
     "patterns": [r"too many notifications", r"spam", r"annoying", r"nag", r"unprompted", r"interrupt"],
     "root_causes": ["No user-tunable proactivity budget", "No feedback loop on dismissals"],
     "mitigations": ["Per-category proactivity budgets", "Learn from 'less like this' feedback"],
     "regression_tests": ["Dismissed category suppressed for N days"]},
    {"id": "latency", "name": "Excessive latency",
     "patterns": [r"\bslow", r"took (forever|hours|ages|too long)", r"latency", r"waiting (for|around)", r"too long"],
     "root_causes": ["Serial tool calls", "Large models for trivial steps", "Cold sandboxes"],
     "mitigations": ["Parallel tool calls", "Model routing (fast model for simple steps)", "Warm execution pools"],
     "regression_tests": ["p50 time-to-first-useful-response under target on standard tasks"]},
    {"id": "cost", "name": "High execution costs",
     "patterns": [r"expensive", r"\bcredits?\b", r"tokens?\b.*(burn|use|limit)", r"\bpric(e|ey|ing)\b", r"cost", r"rate limit", r"quota"],
     "root_causes": ["Unbounded agent loops", "Premium models for every step", "Opaque usage metering"],
     "mitigations": ["Cost budgets per task", "Caching & routing", "Transparent usage display"],
     "regression_tests": ["Cost per successful task tracked and below threshold in eval suite"]},
    {"id": "communication", "name": "Poor user communication",
     "patterns": [r"didn'?t (explain|tell)", r"confusing", r"unclear", r"no update", r"verbose", r"wall of text"],
     "root_causes": ["No progress reporting contract", "Unstructured outputs"],
     "mitigations": ["Structured progress updates with ETA", "Concise outcome summaries with evidence"],
     "regression_tests": ["Long task emits progress update at least every N minutes"]},
]

THEMES: dict[str, list[str]] = {
    "memory": [r"memor", r"remember", r"forg[eo]t", r"context"],
    "reliability": [r"reliab", r"broke", r"bug", r"crash", r"doesn'?t work", r"stopped working", r"stuck", r"fail"],
    "speed": [r"\bslow", r"fast", r"latency", r"took (forever|hours|too long)"],
    "pricing_cost": [r"pric", r"\$\d", r"subscription", r"credits?", r"tokens?", r"expensive", r"cheap", r"worth"],
    "proactivity": [r"proactiv", r"remind", r"routine", r"notif", r"brief", r"morning"],
    "phone_calls": [r"\bcall(s|ed|ing)?\b", r"phone", r"voice"],
    "shopping_commerce": [r"shop", r"buy", r"purchas", r"order", r"checkout", r"amazon", r"cart"],
    "scheduling_calendar": [r"calendar", r"schedul", r"meeting", r"appointment", r"book(ing|ed)?\b"],
    "email_messaging": [r"e-?mail", r"inbox", r"gmail", r"whatsapp", r"imessage", r"sms", r"text message", r"telegram"],
    "integrations": [r"integrat", r"connector", r"\bmcp\b", r"\bapi\b", r"plugin", r"skill"],
    "trust_privacy": [r"privacy", r"\btrust", r"secur", r"permission", r"personal data", r"creepy"],
    "household_family": [r"family", r"household", r"kids?", r"school", r"home"],
    "travel": [r"travel", r"flight", r"hotel", r"trip"],
    "coding_work": [r"code", r"repo", r"github", r"next\.js", r"deploy", r"spreadsheet", r"slides?", r"report"],
    "multi_agent": [r"multi-?agent", r"sub-?agent", r"crew", r"team of", r"agents?\b.*(parallel|several)"],
    "availability_access": [r"waitlist", r"region", r"not available", r"\bbeta\b", r"invite", r"country"],
    "onboarding_ux": [r"setup", r"onboard", r"interface", r"\bux\b", r"\bui\b", r"confus"],
}

_FM_RE = [(fm["id"], [re.compile(p, re.I) for p in fm["patterns"]]) for fm in FAILURE_MODES]
_TH_RE = {k: [re.compile(p, re.I) for p in v] for k, v in THEMES.items()}


def classify_failures(text: str, negative_only: bool = True, polarity: int = -1) -> list[str]:
    if negative_only and polarity > 0:
        return []
    return [fid for fid, pats in _FM_RE if any(p.search(text) for p in pats)]


def classify_themes(text: str) -> list[str]:
    return [k for k, pats in _TH_RE.items() if any(p.search(text) for p in pats)]


def polarity_of(sentiment: str | None) -> int:
    s = (sentiment or "").lower()
    if "negative" in s or "critical" in s or "frustrat" in s:
        return -1
    if "positive" in s or "praise" in s:
        return 1
    return 0
