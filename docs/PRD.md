# PRD: DODDY Intelligence OS

## Purpose
Give DODDY's founders a continuously updated, evidence-backed view of the personal-AI-agent market. The questions it answers:
- who is building what, and how fast
- what users praise and complain about
- where agents fail
- which opportunities fit DODDY

It also translates that view into concrete, reviewable engineering and strategy recommendations.

## Users
- The founder/strategist: daily briefing, opportunities, decisions.
- The DODDY engineer: capability gaps against competitors, draft issues, architecture patterns.
- The research operator: research queue, source quality, self-improvement proposals.

## Principles (acceptance gates for every feature)
1. **Evidence integrity.** Every displayed claim has an evidence category and a source. Unknown is not the same as unsupported.
2. **No fabrication.** Without a model or provider key the system degrades to deterministic output and says so. Evaluation metrics exist only for recorded runs.
3. **Temporal.** Changes are recorded, never overwritten. Any past value can be inspected.
4. **Bounded autonomy.**
   - Research runs unattended.
   - Anything destructive, external-write, financial or touching guarded areas waits for human approval.
   - DODDY access is read-only.
5. **Transparent scoring.** Opportunity and recommendation scores show their factors and accept user weights. Priors are labelled as assumptions.

## Scope (v1)
| Area | Capability |
|---|---|
| Ingestion | Every PAEval export (products, facts, sources, scores, feedback, studies, benchmarks, papers) and the product history pages. It preserves IDs and URLs, skips unchanged data by fingerprint, and has a baseline flag. |
| Research | A Director that detects gaps across about 29 research areas, plus a staged pipeline that runs a 16-step method with adaptive depth. Providers are HN, arXiv, GitHub and Exa (key-gated). Model synthesis is gated on a key and a daily budget. |
| Intelligence | Competitors, capability matrix, product evolution and velocity, market structure, consumer themes, the Failure Atlas (17 modes with mitigations and regression tests), architecture patterns, the memory/proactivity lab, open source and benchmarks. |
| DODDY | Repository scan and seeded inventory, mapping gaps against competitor coverage, ranked recommendations and draft GitHub issues (not filed). |
| Strategy | The opportunity radar, decision journal, predictions with Brier scoring, and a unit-economics simulator. |
| Operations | The job queue (leases, retries, cancel, checkpoints), adaptive schedules, the daily briefing (Europe/Warsaw), research metrics and guarded improvement proposals. |
| UX | 16+ workspaces, global hybrid search (⌘K), chat with citations (⌘J), evidence drawer, compare, saved views, bookmarks, CSV/JSON export, dark/light themes, and loading, empty and error states. |

## Out of scope (v1)
- Writing to the DODDY repository or GitHub.
- Scraping platforms whose terms forbid it: Reddit, app stores and Product Hunt need authorised API access.
- Running live agent evaluations without explicit authorisation and credentials.
- Multi-user accounts. Access uses a single bearer token for writes.

## Success measures
- Briefings are generated daily with zero unsourced claims.
- The research loop shows positive information gain per run, and its duplicate rate falls over time.
- Prediction Brier scores are tracked once predictions resolve.
- Each DODDY recommendation is traceable to gap, competitor and user evidence.
