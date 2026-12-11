# Development state

Last verified: 2026-12-11 (this session). The live app runs commit 8b46d34 (Today, Trends, Market Observatory and Opportunity Radar, deployed 2026-12-11) (deploy status `live`, `/api/health` shows schema 9). "Done" means verified by an automated test or seen working in the browser e2e run. Counts below are a dated snapshot of the live store; the product itself never hard-codes them.

## Verification at a glance
| Check | Result |
|---|---|
| Backend tests (`pytest -q tests`) | 220 passed |
| Typecheck + build (`tsc -b --noEmit && vite build`) | clean |
| Browser e2e (`node e2e/smoke.mjs`, under the strict CSP) | all checks pass: every workspace renders with no console errors; drawers, ⌘K, chat citations, charts on 11 routes, monitors, claims, contradictions, providers, question tree, reused cache items, prediction methods, clusters, stale badges, token dialog, theme, mobile overflow, the model status in the sidebar and Research Operations, why each agent builder is listed, where its name was found (whose page, first-matched date, near misses) |
| Write flows (`node e2e/flows.mjs`, on a throwaway copy of the store) | 10 checks pass: a saved scenario survives a reload, loads its inputs back and can be deleted; an opportunity's experiment is tracked in the decision journal and its review date, status and success criteria persist; an unknown decision status is refused |
| Security review | 13 findings: 12 fixed and pinned by tests (`tests/test_integrity.py`); 1 partly open (see Partial) |
| Evidence-integrity audit | 4 HIGH fixed and tested; MEDIUM/LOW: see table below |

## Done (verified)
- **Temporal store.** Observations close and insert, never overwrite. Changes are logged and scores kept per evaluator. Migrations are versioned (9 so far) with FK-checked table rebuilds.
- **PAEval ingestion and history crawl.** Read-only; fingerprints skip unchanged content.
- **Research engine v2** (ADR 0006). Director with VOI scoring; role-based micro-agents; multi-provider discovery (HN, HN comments, arXiv, OpenAlex, GitHub, GitHub issues, vendor feeds, web pages; Exa when a key exists); relevance gate; MinHash dedupe; claim extraction `rule:v6`; corroboration; contradictions; primary-source verification; recursive follow-ups (approval-gated); checkpoints and resume.
- **Monitors.** 183 durable monitors across 7 kinds, with adaptive intervals, backoff and auto-disable. Exercised live this session against real sources (see Monitor status).
- **Evidence integrity** (ADR 0007):
  - Permanent claim ids.
  - Non-destructive rebuild: `python -m doddy_os rebuild-claims`.
  - Claim archive and stale-finding flags.
  - Independent-domain corroboration.
  - Tier-aware price contradictions; dated status changes count as supersession.
  - PAEval absence write-ups are no longer typed as capabilities.
- **Job ownership.** A claim is identified by (worker id, attempt). Heartbeat, checkpoint, complete, fail and cancel only write while that claim still holds the job, so a worker whose lease expired cannot overwrite a job another worker took over (`LeaseLost`). The research pipeline extends its lease inside the long collect/extract stage. Tested by `test_stale_worker_cannot_overwrite_a_reclaimed_job` and `test_worker_stops_without_writing_when_its_lease_is_taken_over`, and by real metrics, forecast and research jobs run through the guarded path.
- **Finding confidence.** Derived from how a claim was checked plus a step per agreeing independent domain (`pipeline.finding_confidence`). An uncorroborated vendor statement (0.55) now ranks below a third-party claim that independent domains confirm (0.68 with one, 0.76 with two). Tested; live research run #70 stored findings on the new scale.
- **Visual redesign, first two screens ("Quiet instrument": Today pulse and Trends) and two data fixes.** The user chose the direction on 2026-12-11 and asked to start with Today and Trends. The other three mockups (Market map, Opportunities, design language) are still mockups only.
  - **Data fixes (backend).** (1) The Market Observatory "Active · 30d" tile counted over the 25 products shown; `market()` now returns `active_30d` counted over every product (the 2026-12-08 snapshot read 25, the true count is 38; seen in the browser as 38). (2) `event_heatmap` now has a contiguous Monday-start week axis (the week of 2026-10-05 was missing), skips unparsable and future dates, marks the open week (`partial_week`), returns `totals` over all products rather than the 30 shown rows, and names the `peak` week with its top product and whether that product had events earlier in the window.
  - **New endpoints.** `GET /api/pulse` (Today: events in 7 days, products active in 30 days, weekly totals, movers over 30 and 90 days, evidence mix from `claims`, top complaint themes, convergence) and `GET /api/trends` (heatmap plus capability status counts per domain). Both are derived from the store on each call; no figure is typed in.
  - **Screens.** `web/src/components/viz.tsx` (hero number, weekly area trend, ranked bars, segmented bars, heat grid, sparkline, segmented control; type stays at real pixel size because charts measure their container); `pages/today/Pulse.tsx` sits at the top of the Command Centre, above the existing content, which is unchanged; `pages/Trends.tsx` is a new route (`/trends`, sidebar → Overview). Solid = measured, dashed or hollow = the open week, hatched = "not stated" (a gap, not a zero). Evidence categories keep their colours from `CATEGORY_META`; third-party scores are not combined anywhere. Caveat texts are written only when the data supports them (for example the single-product peak note appears only when one product holds at least half of the peak week; the convergence note says "no domain is documented by most profiled products" only when the highest share is below 50%).
  - **Verified.** 7 new backend tests (`test_event_heatmap_axis_is_contiguous_and_marks_the_open_week`, `test_event_heatmap_ignores_future_dates_and_empty_store`, `test_market_active_30d_does_not_depend_on_the_shown_list`, `test_pulse_numbers_come_from_the_store_and_agree_with_each_other`, `test_pulse_evidence_mix_adds_up_to_the_claim_count`, `test_peak_week_names_the_product_behind_it_and_whether_it_was_new`, `test_trends_adoption_rows_add_up_to_the_profiled_products`); the first three fail against the old code. In the browser on a copy of the store: both screens in dark and light, 1400 px and 390 px wide (no horizontal overflow), hover readouts, the 30/90-day toggle, the table view, row click to the product, and no console errors; with `prefers-reduced-motion` the bars have no animation. `e2e/smoke.mjs` gained 7 checks (hero equals the API figure, one hover target per week, toggle, evidence bar, heatmap cells, one capability bar per domain, tile equals the full count); all pass, and `/trends` is in its route list.
  - **Deployed.** Commit 67aa538, deploy `live` on 2026-12-11 (build about 1.3 minutes); `/api/health` answers (`schema 9`, `llm: true`); `/api/pulse` answers 401 without the token, so the route exists; `/trends` serves the app. **Not seen on the live service:** its data sits behind `DOS_API_TOKEN`, which the session does not hold, so the new screens were only viewed on a copy of the store.
  - **Not verified.** The heat ramp (`--h1..--h6`) comes from the palette reference and was checked by eye in both themes; only the dark categorical hues were run through the palette validator, not the ramp itself and not the light theme. Touch input was not tried on a real device (a tap sets the heatmap readout; the area chart hover is mouse and keyboard focus only). `e2e/flows.mjs` was not re-run (nothing in the write flows changed).
- **Visual redesign, Market Observatory and Opportunity Radar.** Same direction, same `viz.tsx` parts; all existing behaviour kept (region and group filters, saved views, CSV/JSON export, weight sliders, status changes, bookmarks, evidence, counter-evidence and experiments are untouched).
  - **Market Observatory.** The ECharts scatter is now `BreadthScatter` (SVG): one dot per product in a column per breadth, equal values nudged apart so every product stays visible, log evidence axis, size = dated events. A filter does not move dots, it turns the others gray. Regions and groups are clickable bars; "Not recorded" is a hatched gap, not a region. The convergence chart is now `ThresholdBars` with the 25% and 60% lines (the classification is written in the row's tooltip and in a derived count line, not coloured). The event heatmap is the same `HeatGrid` as Trends. Key figures are one hero number plus five figures, all from `/api/market`. Region codes get display names from `REGION_LABEL` (a code with no entry is shown as it is).
  - **Opportunity Radar.** The radar chart and factor table are replaced by factor bars. Every score is split into points from measured factors and points from factors flagged `assumption` (same arithmetic as the score; inverted factors count as 1 − v), shown in the ranking as a solid and a striped part and in the detail as "N points measured, M points assumed (K% of the score)". Weights still re-score live and the split follows them.
  - **Verified.** `tsc` and `vite build` clean; both pages in dark and light at 1400 px and 390 px (no horizontal overflow, no console errors); on a copy of the store: hover readout, region filter keeps all 135 dots, dot click opens the product, convergence row opens the definition drawer, heatmap name opens the timeline. `e2e/smoke.mjs` has 7 new checks (one dot per product, region filter keeps dots in place, heatmap drawn, measured + assumed = score, top score equals the server's, assumption tags match the data, the split still adds up after a weight change) and passes in full; the chart-count check for `/market` and `/opportunities` was removed because those pages no longer use ECharts (the other pages still do).
  - **Deployed.** Commit 8b46d34, deploy `live` on 2026-12-11 (build about 40 seconds); `/api/health` answers (`schema 9`, `llm: true`); `/api/market` answers 401 without the token. The pages were not seen on the live service, because its data sits behind `DOS_API_TOKEN`, which the session does not hold.
  - **Not verified.** Touch input on a phone. The Opportunities factor bars show the raw factor value 0 to 1 (for inverted factors the points use 1 − v and the row says "Lower is better").
- **Hosting on Render** (ADR 0009). Live at https://doddy-intelligence-os-jgsx.onrender.com since 2026-12-08: one Docker service (starter, 0.5 CPU / 512 MB), a 5 GB disk at `/var/data`, Frankfurt, blueprint `render.yaml` on this branch, redeployed on every push.
  - **Verified live.** `/api/health` answers; every other `/api` read answers 401 without the token. A browser sees the token prompt, and a wrong token is rejected with no page errors. On the empty disk, the worker read PAEval first (job 1). The next day (2026-12-09) `/api/health` showed `paeval_as_of` moved from 2026-12-08 to 2026-12-09 with nobody asking, so the scheduler and the in-process worker run on the service.
  - **Model status** (`llm.status`, `GET /api/model/status`, behind the token; sidebar footer and Research Operations → Metrics). Says whether the model works and why not: `no_key`, `untested` (key set, no call yet), `failing` (the last real call failed, with the HTTP status and the API's own error type and message), `budget_reached`, or `ok`. A cache hit never counts as working. Migration 9 adds `llm_calls.error`; before it, a failed call recorded only `ok=0`, so a wrong key and a rate limit looked the same. The error text is one line, capped, and anything shaped like a key is masked (tested). `/api/health` stays a yes/no. **Verified:** 3 backend tests (each state, key masking, cache hit, budget, token), the migration on a copy of the development store (8 → 9, integrity check ok), and the browser e2e. The e2e serves the failing and other states from the browser, so it checks the wording and the reason on the page, not the backend side. **Not yet seen live:** the real state of the deployed service.
  - **Build filter** (`render.yaml`, `buildFilter.ignoredPaths`: `docs/**`, `server/tests/**`, `web/e2e/**`, `.claude/**`, `CLAUDE.md`). A deploy on this service stops the old instance before the new one starts, which showed as a 502 for about 1, 2.5 and 1.7 minutes on three deploys. **Verified:** Render's service settings show the filter after the blueprint synced, and a docs-only push (aab13a5, 2026-12-09) created no deploy while the service stayed up. A push that touches the image still deploys, as the commit that added the filter did.
  - **Verified in the same image locally**, under `--memory 512m --cpus 0.5`:
    - healthy 1.5 s after start;
    - over the first 77 jobs on a fresh disk (including the 51-page agent-builder refresh), memory peaked at 442 MiB of 512 with no limit hits, no OOM and no failed job;
    - the heavy jobs on a copy of the development store peaked at 399 MB;
    - the model loads with no network;
    - after the right token, the pages load, and the DODDY page shows the inventory without a clone.
  - **Fixed while deploying**, each with a test:
    - the DODDY scan crashed when no clone was present (`test_inventory_is_stored_when_the_doddy_clone_is_absent`);
    - the model was downloaded again on every start;
    - `HEAD /` answered 405 to uptime checks (`test_the_web_app_answers_head_requests_from_uptime_checks`).
  - **Not verified by the assistant:** reading data with the real token. Render generates the token, and it is not read into the session.
- **Agent-builder comparison** (ADR 0008; page `/agent-builders`, API `/api/landscapes/agent_builders`; method `landscape:v2`).
  - 15 platforms: Viktor and comparables. They are named from cited search results; those pages are not evidence, and the label under each name is marked as the analyst's. The makers of Viktor ("Zeta AI, Inc."), OpenClaw (OpenClaw Foundation) and Remy (MindStudio) cite the vendor page that states them.
  - 15 dimensions, each filled only from quoted sentences on the vendor's own pages (`vendor_claim`). A dash means "not stated on the pages read". "◐" means the vendor says it is in progress or coming, which is never counted as stated. "✓*" means only a customer quote on the vendor's page says it (`user_experience`).
  - **Evidence audit (2026-12-08), fixed and tested.** The independent audit found cells that showed things the vendor had not said. The fixes:
    - Shared guards: questions, negations and contrasts ("no self-hosting required", "unlike Zapier's drag-and-drop builder") don't count; hedged claims ("coming soon", "audit in progress") are kept as in-progress.
    - Testimonial spans are detected across sentence splits.
    - A lifecycle notice needs this product as its subject.
    - A price only counts on a plan line, never on savings, add-on or top-up lines. Prices are compared only within the same unit and currency and shown as written ("$200.00/pack/month").
    - Integration counts need a connect or integrate context and are shown as written.
    - Narrower trigger, memory, chat, self-host, browser, model and free-start patterns.
    - A page that fails keeps the cells it supported. Coverage is always recorded, with a separate last-read time.
    - robots.txt that answers 5xx or is unreachable means the page is skipped.
    - Off-site redirects are refused.
    - First reads, and changes caused by a method or page-list change, are logged as `first_recorded` or `reassessed`, not as vendor changes. They stay out of `/api/changes` and the briefing.
    - A seed `entity_id` missing from the store falls back to a platform entity.
    - **Price tests.** A cell that goes back to a value it held in the last 30 days is logged as `alternating` (origin `landscape:alternating`, significance 0.2), not as another vendor change. The matrix marks it with "~", and the drawer lists the values seen. Like reassessments, it stays out of the global change feed and the briefing. The flip away from a value is still a vendor change the first time, because one read can't tell a test from a decision.
    - **Rewordings.** A cell whose assessment is unchanged (stated, value, in progress) but whose quoted wording differs is logged as `reworded` (origin `landscape:reworded`). It stays out of the vendor-change view, the global feed and the briefing. Before this, one Lindy page variant put 8 wording-only rows into the global feed; those were relabelled, with an audit entry each.
    - **Rule fingerprints.** Every observation records a fingerprint of the patterns that decide its dimension. A pattern fix re-assesses only that dimension's cells instead of showing as a vendor change. The first read with fingerprints (#84) re-assessed all 225 cells once.
  - **Coverage (2026-12-08).** Added the vendor's own product, docs, security and integrations pages for Gumloop, Agentforce, Dust and n8n. Each was chosen from links on the vendor's own pages; no customer stories.
    - Stated cells: Gumloop 4 → 8, Agentforce 3 → 6, Dust 5 → 7, n8n 7 → 9.
    - Rejected: Gemini Enterprise's connectors page redirects to another domain and was refused; n8n's privacy page describes telemetry, which read as "triggers" and "memory" (2 false positives).
    - Fixed: "remembers your open tabs" no longer counts as memory.
  - **Coverage, Gemini Enterprise and Copilot Studio (2026-12-08).** Docs pages on each vendor's own domain (docs.cloud.google.com, learn.microsoft.com), chosen from links on its docs pages, and each probed and read before it was added.
    - Stated cells: Gemini Enterprise 2 → 7 (workflow builder, MCP, human-in-the-loop steps, schedules, personal memory); Copilot Studio 6 → 13 (Teams, event triggers, memory, computer use, human-in-the-loop, model selection, HIPAA BAA).
    - Rejected: Gemini's AI developer tools page. Its "SOC 2" and "ISO 27001" are bullets under "Antigravity in Gemini Enterprise doesn't support the following compliance certifications". Two Copilot Studio pages that only repeated cells already covered were also left out.
    - Fixed: a provider named twice ("using Gemini for your business, Gemini is built on Google Cloud") no longer counts as model choice. A co-mention now needs two different providers, and a model and its maker count as one provider (Gemini and Google, Claude and Anthropic, GPT and OpenAI). Gemini's model-choice cell now rests on "automated routing to select the optimal model".
    - Fixed: the items of a bulleted list under a denying header ("doesn't support the following:", "Limitations:") are not read as statements. The list ends at the next ordinary line. A header with a bare "no" ("no credit card needed:") does not deny its list.
    - Checked: no other company's cells changed under the two new rules (matrix diffed before and after #85).
  - **Live reads on 2026-12-08** (robots.txt honoured throughout):
    - #71: first read, 28 of 28 pages.
    - #73: 29 of 29 pages.
    - #74 (method v2): 29 of 29 pages, 225 cells re-recorded as `reassessed`. The only vendor change in the log is Lindy's price.
    - #83 (new pages): 41 of 42 pages, 75 cells re-assessed. Lindy served another variant: its price went back to $49.99/mo (a vendor change: the earlier $49.99 was read under method v1) and "describe to build" became stated. The other 8 Lindy rows were wording only.
    - #84 (rule fingerprints): 40 of 40 pages, 225 cells re-assessed, no vendor changes.
    - #85 (Gemini and Copilot Studio pages, two new rules): 51 of 51 pages, 225 cells re-assessed (the shared guards changed every fingerprint), no vendor changes.
    - #86 (inclusion quotes): 51 of 51 pages, 225 cells unchanged; 15 inclusion rows recorded, none in either change feed.
    - #87 (evidence-audit fixes): 51 of 51 pages, 225 cells re-assessed (the testimonial rule is a shared guard, so every fingerprint changed), no vendor changes. No cell's stated or customer-quote status changed.
    - #88 (Found-via pages): 51 of 51 vendor pages, 225 cells unchanged, no vendor changes; 4 of 5 Found-via pages read.
    - #89 (Found-via audit fixes): 51 of 51 vendor pages, 224 cells unchanged; Lindy's price alternated back to $29.99/mo and was labelled `landscape:alternating`. The 15 Found-via rows were re-recorded as `reassessed` (new rules); no vendor changes.
    - #72 (scheduled run, third-audit fixes): 51 of 51 vendor pages, 224 cells unchanged, Lindy's price alternated again (`landscape:alternating`), the 15 Found-via rows re-recorded as `reassessed`, no vendor changes. A second read of the same live pages on a copy of the store wrote no Found-via rows.
    - Two #73 rows caused by my own seed and regex edits (Viktor, Copilot Studio) were relabelled `reassessed`, with an audit-log entry each.
  - **Why each company is listed (2026-12-08).** Selecting a company's name opens its drawer. The drawer quotes the vendor's own sentence that says you build AI agents with it (`builds_agents`) or that it is itself an AI agent or AI employee (`is_an_agent`). The quote comes from the pages already read. The selection stays the analyst's; the quote only shows whether the vendor's pages support it.
    - A sentence counts only when it names the product or its maker, or is a headline in the vendor's own voice ("Build AI agents …", "Your AI assistant …") that names no other company in the list. For "is an agent", the product must be the subject of "is/are … AI <noun>". Agents who are people ("support agents") never count, and neither do questions, testimonials, negated or hedged sentences or lifecycle notices.
    - The drawer shows the evidence category and repeats that membership is the analyst's selection. For "is an agent" it uses the page's own words ("AI assistant", "AI employee"), not a broader label. With no quote, it says that no sentence met the quoting rule, which is a narrow pattern. It does not say the pages lack such a sentence. A lifecycle notice on the company's pages is shown beside the quote (OpenAI's Agent Builder wind-down).
    - **Evidence audit (2026-12-08), fixed and tested.** The independent audit found no wrong live row, but these latent problems:
      - A testimonial laid out as "Name Title, Company “quote”" (relevanceai.com) was not detected. Now any sentence containing a long quotation counts as one, for the cells too.
      - The labels claimed more than the matcher established.
      - The no-quote text overstated what the rule can know.
      - The category was not shown.
      - A rule change would have looked like a vendor change: inclusion rows now carry the method and a rule fingerprint, and a change of rules is a re-assessment.
      - The product page's Changes tab listed landscape bookkeeping, first reads and re-assessments. It now applies the global feed's filter, so Lindy's tab went from 107 rows to 37.
    - Each rule came from a live dry run on a copy of the store. Before them, the quotes included a problem statement ("every team builds agents"), a customer-story headline, a webinar title, a docs instruction and OpenAI's wind-down notice.
    - Live (#86): 13 of 15 companies have a quote (11 `builds_agents`, 2 `is_an_agent`). Relevance AI and Relay.app have none on the pages read; the drawer says so and points to "Found via".
    - Stored as `<landscape>:_inclusion` observations with history. Like `_coverage`, they never count as vendor changes and stay out of the landscape log, the global feed and the briefing (bookkeeping keys are excluded by the `META_KEYS` pattern, which the global-feed filter is built from).
  - **Where each name was found (2026-12-08).** On a full refresh, the "Found via" pages are read too, with robots.txt honoured. For each company, the run records which pages name it and quotes the sentence (`<landscape>:_found_via`, `independent_observation`, kept with history and out of every change feed). They show where a name was found, never what a product can do. A page that cannot be read keeps what it said last time and is never fetched another way.
    - The naming rules are precision-first and **partial guards**: they reject every probe the audits wrote, but close variants can still slip through or be missed. In short:
      - A name is matched as written and must end where the name ends.
      - A capitalised word right before the name, or a possessive owner a few words before it ("Coinbase AgentKit", "Make.com's AI tool Viktor"), means it is another company's product, unless that word is the maker.
      - A one-word name, or one word plus "AI" ("Dust", "Remy", "Relevance AI"), also needs a product cue next to it:
        - "is a/an … platform/tool/assistant", where the product word ends the phrase and no job title is in it ("a software engineer" and "a platform lead" are people);
        - a narrow verb phrase ("lets you", "connects with", "automates … workflows") in a sentence with no personal pronoun;
        - a generic suffix ("Gumloop Pricing", "n8n Cloud");
        - a rename ("is now called");
        - a numbered list entry, a name line followed by a description line, or the first cell of a table whose header names tools or products.
      - The bracketed alias AgentKit counts only when attached to OpenAI ("OpenAI's AgentKit", "AgentKit by OpenAI"), because Inngest and Coinbase ship AgentKits that also mention OpenAI.
      - A customer's quoted words are used only when the page's own sentences do not name the company.
    - Known gaps, from the third audit's probes: a lowercase owner ("the acme Dust platform") is not caught; "Dust Cloud is our hosted offering, says Acme" counts as Dust; a person described with a narrow verb phrase in a sentence about AI and with no pronoun ("Remy helps teams adopt AI tools") counts as Remy; and a list of names with no cue ("Zapier, Gumloop and Lindy are popular AI tools") does not count for the one-word names.
    - A longer capitalised name ("Gemini Enterprise Agent Platform" on hostinger.com, "Agentforce Agent Builder") is kept as a near miss with its sentence. The drawer says "only as part of" only when every occurrence of the name on that page is inside the longer name; otherwise it says the other mentions did not meet the rule. It also says the longer name may be another product, company or person.
    - **Evidence audits of the Found-via reading (2026-12-08).** Three audits. The second found false attributions on probe sentences, a misleading "not named" for Gemini Enterprise, history churn when a page failed and returned, and labels that overclaimed. The third (of `f834c26`) found that close variants still matched: people with job titles, other companies' AgentKits that mention OpenAI, bylines and author tables, a possessive owner further back, ordinary words. It also found that a page dropped from the list kept its quotes forever, a thin 200 response counted as read, a page returning after a rule change was not labelled as a re-assessment, and the first-read date reset when a different sentence was quoted. The live data was correct both times. Fixes:
      - the rules above;
      - quotes kept in the seed's page order, each with the date its page first matched the company and the rules that matched it;
      - a page with under 500 characters of text, or under a quarter of its last good read, is "thin" and not read;
      - a page taken out of the list takes its quotes with it;
      - a new page list, or a page re-read under new rules, is a re-assessment;
      - nothing is written when no Found-via page can be read;
      - status text says "matched as written";
      - the drawer shows the category, whose page each quote is on (the vendor's own or a third party's), the first-matched date, and whether the page could be read on the last refresh.
      - `tests/test_landscape.py` holds every probe from both audits.
    - Live (#89): thectoclub.com answered HTTP 403 and is shown as not read. Hostinger matches 8 of the 15, Fortune matches Viktor and Agentforce, and Viktor's own page matches Viktor (labelled as Viktor's own page). Glean's roundup lists product categories, not products, so it matches none. Gemini Enterprise appears on Hostinger only inside "Gemini Enterprise Agent Platform" (near miss).
    - Not matched as written on any page that could be read: Tasklet, Dust, Gemini Enterprise, Remy, OpenClaw and Relay.app. The page shows this per company. The rule is narrow, so the drawer does not say the pages leave them out.
  - **Model calls made ready for current models (2026-12-08), tested with a stubbed API, not yet live.** The models think by default and thinking tokens count against `max_tokens`. Each tier now sets its effort (fast: low, default: medium, deep: high), and each request gets 8,000 extra tokens of room (capped at 16,000). A refusal, a cut-off answer or an empty one is recorded with its cost (`ok=0`) and raises, so callers fall back to their labelled deterministic output; it is never cached. The price table was out of date (it overstated cost about 1.25–10×) and now holds the current list prices, which the daily budget uses too.
  - **Fixed alongside (2026-12-08).** The scheduled Research Director plan failed after a PAEval ingest: `clusters.growth` is REAL, so a growth of 0 came back as 0.0 and the "growth {:+d}" text raised. Fixed, with a regression test; the plan ran live (#91). The Poland opportunity's competitive-pressure count now reads only capability records, so landscape quotes can never inflate it (it was 0 either way).
  - Live signals seen:
    - Relay.app says it shut down in September 2026.
    - OpenAI says it is winding down Agent Builder (gone from 30 Nov 2026).
    - MindStudio says it is now Remy.
    - Viktor states "SOC 2 Type 1" and says its Type II audit is in progress.
    - Lindy's pricing page alternated between $29.99/mo and $49.99/mo across reads.
  - Tested by `tests/test_landscape.py` (30 tests, including the evidence-audit probes, including every audit probe, alternation, rewording, rule fingerprints, repeated providers, denying lists and inclusion quotes) and e2e (in-progress cell drawer; vendor-changes-only feed; why a company is listed, with and without a quote). No live cell has alternated under method v2 yet, so the "~" marker has only been seen in tests.
- **Exa ready for a key.** Exa turns on when `EXA_API_KEY` is set, or when a network secret for `api.exa.ai` (header `x-api-key`) reaches it, verified by `python -m doddy_os check-providers`, `POST /api/research/providers/check` or the "Check Exa key" button. Without a key, Exa answers 401 or 402 (an offer to pay per request), and the app records "no key". It never pays. The live check on 2026-12-08 reported `no_key`. Tested.
- **Forecasts.** `cadence:v2` (Gamma-Poisson on event-days), `adoption:v1`, `momentum:v1`. No look-ahead; one open prediction per target; Brier score and calibration per method.
- **Consumer intelligence.** Complaint and demand clustering with growth matched on members.
- **Security** (ADR 0007): token-gated API, loopback default bind, CSP, SSRF guard, defused untrusted wrapper, approval-gated model follow-ups, http(s)-only links, keyed pseudonyms, bounded inputs, audited writes.
- **Dashboard.** 21 workspaces plus product detail. Founder-questions home; research ops (jobs, questions with approve/reject, monitors, claims, contradictions, providers, schedules, metrics, proposals, findings); predictions; consumer clusters; token dialog; authenticated exports.
- **Claim precision review loop** (`research/review.py`, migration 7, Research Ops → Claim review).
  - Each week a reproducible random sample of 30 claims from our own extractor goes into a review queue. PAEval's structured data is never sampled, and a claim is never sampled twice.
  - A person marks each claim: correct, wrong type, wrong product, wrong category, or not a claim. Every verdict is audited, including changes.
  - Precision is computed per extractor version, never blended, with a 95% Wilson interval.
  - The gate (at least 30 reviews and precision of 0.8 or more) reports `insufficient_reviews`, `pass` or `fail`. A failing current extractor becomes an `extraction` improvement proposal, and precision is part of the research metrics.
  - Tested (`tests/test_review.py`, 4 tests) and checked in e2e.
  - The first live sample (job #75, 2026-W50) holds 30 of the 159 `rule:v5` claims, waiting for a person to review.
- **Science monitor gate, tuned from data** (`research/monitors.py`, 2026-12-08).
  - Measured on 160 live arXiv and OpenAlex results for the 8 science monitor topics, with analyst labels (my judgment from the title and topic, kept in `tests/fixtures/science_gate_sample.json`; not ground truth).
  - Topic similarity separated relevant from irrelevant papers poorly between 0.2 and 0.45. The old gate (similarity of 0.35 or more) kept 109 of 131 relevant papers, dropping, for example, Mem0's long-term memory paper at 0.345, and kept 6 of 17 irrelevant ones.
  - Most irrelevant results were physical-world agent research (robots, driving, drones, embodied agents), and their titles name it.
  - New gate: agent terms, then a title rule for those domains, then similarity of 0.2 or more. On the sample it keeps 129 of 131 relevant and 4 of 17 irrelevant papers; the title rule dropped no relevant paper.
  - Each run now records why items were dropped (no agent terms, off-domain title, low similarity) and the 8 items closest to the threshold, so the next tuning can use recorded runs.
  - Tested against the fixture and in a unit test. Live monitor jobs #80–82 dropped 8 of 60 results (7 for off-domain titles, 1 without agent terms, 0 for similarity).
  - Known miss: a paper on random walks (0.312) is still kept.
- **Scenarios and experiments.**
  - Unit Economics scenarios are saved views: save, reload, load and (new) delete.
  - An opportunity's proposed validation experiment can be tracked from Strategy Studio question 10 ("Track as experiment"). It opens a decision journal entry prefilled with the experiment's wording, the opportunity and a link to it, and confidence left unset. Success criteria, review date and outcome are filled in by a person.
  - `POST /api/decisions` now refuses an unknown status, as `PUT` did, and `PUT` on a missing decision answers 404.
  - `Button` now passes `aria-label` through, so icon-only buttons get an accessible name.
  - Tested (`tests/test_api.py`) and by `e2e/flows.mjs`. The flows copy the store with SQLite's online backup and serve the copy on port 8010, so they never write to the live store; after the 2026-12-08 run the live journal and saved views were unchanged.
- **Provider cache reuse** (migration 8, `research/pipeline.py`).
  - Each live provider call stores what it returned (`provider_results`, up to 20 items per call, pruned after the longest cache TTL).
  - A later cache hit re-surfaces those items for the new question instead of only counting the hit. They go through that question's relevance gate and dedupe like live items, are marked `from_cache`, and are not counted as new.
  - Calls made before migration 8 fall back to the document an earlier run stored. A cached URL with neither is counted (`cache_unavailable`, distinct URLs), never refetched.
  - A round answered only from the cache no longer ends discovery, so a role's later cached queries are consulted too. Live results still stop discovery when their gain is too low.
  - `information_gain` counts live results only, so it stays comparable with older runs. New metrics: `cache_reused`, `cache_reused_kept`, `cache_unavailable`. The question drawer shows "kept/reused".
  - Tested (`tests/test_research_v2.py`: a second question with the same queries makes no provider call and gets the same evidence from the cache; the pre-migration fallback). Checked in e2e.
  - **Live, question 27, 2026-12-08** (store migrated after a backup):
    - Original run #70: 10 provider calls, 10 sources.
    - Re-run #79: 1 call (the uncached vendor feed) and 11 cache hits over 3 rounds. 15 items were reused, 10 passed the relevance gate, and 8 cached URLs had no stored text. Result: 10 sources and 9 claims.
    - Before this change, a re-run would have had no sources: #77's cache hits were counted and their results dropped.
- **Briefings.** Bounded window and stale findings excluded.
  - Every generated briefing is its own row in `briefing_versions` (migration 6, append-only). Regenerating a day supersedes the current version rather than rewriting it.
  - Versions kept before migration 6 were backfilled.
  - `GET /api/briefing?date=&version=` serves any version, and the Command Centre has a version picker.
  - Tested (`test_briefing_versions_are_served_and_backfilled`) and checked in e2e. The live store was migrated on 2026-12-08, after a backup.
- **DODDY engineering intelligence and evaluation lab v2** (`api_engineering.py`, `intel/engineering.py`, `evaltasks.py`, `evallab.py`, `arch_compare.py`, `proposals.py`; pages `/eval-lab` and `/engineering`).
  - Verified by `tests/test_engineering.py` (16 tests), curl checks of every `/api/engineering/*` endpoint, and a 31-check Playwright run against a scratch copy of the DB. The Playwright run opened all 56 proposals, hit the guarded-accept 409, recorded a run from the form, and checked that a dry run records nothing.
  - Real scan of DODDY at commit `9ffdbb25`: stored as snapshot #2 in `data/intel.db`. Maturity 81.3 (tests 83.1, CI 100, docs 60.9, dependency hygiene 99.4, modularity 92.2, observability 52.3).
  - 56 proposals generated: 21 build, 28 improve, 5 simplify, 1 remove, 1 investigate.
  - The seed inventory's test counts were corrected from the repo, with evidence paths, in a `verification` block (`server/seed/doddy_inventory.json`).
  - No DODDY run has been recorded, so the lab shows no DODDY metric values (see BACKLOG).

## Monitor status (live batch run, 2026-12-08)
A mixed batch was made due and drained through the job queue (`run-jobs 40 --monitors`) against real sources:

| Kind | OK | Error | Notes |
|---|---|---|---|
| hn_mentions | 10 | 0 | daily mention counts accumulate per day |
| voice | 5 | 0 | the complaint clusters re-ran into 4 clusters with growth matched on members |
| science | 5 | 0 | relevance gate dropped 7, 7, 1 and 4 off-topic papers in the runs that reported it |
| package | 4 | 0 | weekly downloads recorded |
| github_repo | 5 | 0 | `All-Hands-AI/OpenHands` moved to `OpenHands/OpenHands` (verified via GitHub search); the old monitor is disabled with the reason, and a new one is live |
| vendor_feed | 2 | 9 | most vendor sites publish no RSS/Atom feed; these back off and auto-disable after 3 permanent failures |
| app_store | 0 | 7 | iTunes Search returns 403 from this environment (blocked), or no app by the vendor exists |

Forecasts after the run: `cadence:v2` made 6 predictions (p 0.36–0.95, each with its basis). 43 products were skipped for fewer than 4 event-days or a window under 60 days. A re-run made no duplicates.

## Data quality snapshot (development store, 2026-12-08)
Counts from the store in the sandbox; the Render store started empty and builds its own. Measured, not estimated.
- **Claims: 1,292, every one with a source URL.** 996 come from PAEval's structured facts and feedback (762 of the facts are primary). 296 were extracted by rule from papers, repositories and web pages (this store is still at `rule:v5`; it has not been rebuilt), 19 of them primary, from 19 source domains. Categories: 781 vendor claims, 217 scientific findings, 167 user experiences, 47 third-party reports, 35 independent observations, 45 unknown.
- **No claim has a primary-source verification recorded, and none is corroborated by a second domain.** The "verified" ranks in findings rest on source type alone.
  - **First live run, 2026-12-10, on a throwaway copy of this store (nothing written to the real store or the live service).** 64 unverified claims of an important type had an entity; 56 of them had a vendor domain, which meant 43 distinct pages. All 43 were requested: 42 were fetched and 1 returned 404. Of the 42, 32 gave 700 characters of text or more, 8 gave less than that and 2 gave none, so 10 pages (about a quarter) were close to empty. Many are built by script (claude.com's front page, instinct.com, theszn.ai), and the static reader sees almost nothing on them.
  - **Result: 0 of 56 confirmed.** The closest vendor sentence per claim had cosine similarity 0.69 at best (median 0.40, only 4 claims at 0.6 or more); the threshold is 0.70. I read the closest pairs. They are the same topic but not the same assertion (for example "Google's Gemini Spark can now manage your Google Photos library" against the heading "Learn about Google Photos tasks in Gemini", 0.69). Rejecting them is correct, so the gates did their job and no false confirmation was produced.
  - **Why so few can be confirmed:** 46 of the 64 candidates come from PAEval (26 are a tester's or community member's report of using the product, 20 are PAEval facts). Another 18 were extracted by rule. A vendor homepage rarely repeats a report of someone's experience, and a paper's result is not a statement about a product. The vendor's own text can only confirm what a product does or costs, and that was a minority of the sample. Confirmation will stay rare by design; do not read a low count as a defect.
  - **Also found:** the fetch layer waits between requests to one host and sends an identifying user agent, and it does not read robots.txt. The user decided on 2026-12-10 to keep fetching as it is and not to skip any pages, so the user agent no longer calls itself "respectful". A claim typed as pricing from a Hacker News remark about Claude's free tier, and a paper about three assistants linked to one product, show the entity and type rules still over-reach on forum text; the verification gates stopped both.
  - The confirm path itself had no direct test (it was monkeypatched out). Four tests now cover it: a matching vendor sentence confirms and is stored in the vendor's words as a primary claim; a different price or the opposite statement confirms nothing (checked by removing each gate in turn, which makes the test fail); an unreadable page and a vendor with no official site do not crash or count as confirmed; the page budget is respected.
- **Rule-extraction precision is unknown.** The 30 sampled `rule:v5` claims have no human verdict yet. A random look at the 296 showed the typical weakness: sentences lifted from paper abstracts that describe the authors' own work ("we propose …", "we present …") labelled `scientific_finding`.
- **`rule:v6` (written and tested this session; not yet applied to this store).** A paper sentence is kept only when it reports a result or a limit ("we show / find / demonstrate / observe / report …", "improves … by 15", "achieves 80"), not when it only says what the authors introduce. A multi-digit bug is fixed along the way: `improves … by 15.3%` and `achieves 80%` never matched before, because the pattern allowed a single digit.
  - Measured by running `rebuild` on a copy of this store: 296 rule claims became 178. The pass archived 138: 119 scientific findings (118 are "we propose / introduce / present …" sentences; the other is a marketing sentence), 17 third-party reports from other developers' apps (the existing rule that an app of the same name from another developer is not evidence), and 2 user experiences dropped by the existing precision filters (a pricing remark that names no product; a question). 20 claims were derived again from older documents (next bullet). I read samples of the kept and the dropped scientific claims; the kept ones look like results, but that is my reading, not a person's verdict.
  - Found while checking: `rebuild` skipped documents stored before `evidence_kind` was recorded, and then archived their claims as "no longer extracted", although nothing had been re-examined (13 documents here, 11 of them repositories). It now re-derives such a document with its provider's kind, and archives only claims from documents it examined. A document whose kind cannot be told keeps its claims. Test: `test_rebuild_rederives_old_documents_and_never_archives_what_it_did_not_examine`, which fails on the old code. A store built by the current pipeline (the Render store) always records the kind, so it was not affected.
- **Findings: 122,** confidence 0.40 to 0.75 (mean 0.46), 19 stale, 58 of them third-party reports and only 3 independent observations. **Contradictions recorded: 0.**
- **Model calls: 0** in this store. On the live service the key is set; no model answer has been checked yet.

## Partial
- **Answer voice and Polish questions** (`llm.VOICE`, `llm.plain_text`, `chat.english_query`; tests in `tests/test_integrity.py`).
  - The model is asked to write like a colleague: direct answer first, short paragraphs, about 120 words (200 at most), sources in plain words, no filler, plain text only, in the language of the question. Its text is cleaned of markdown before it reaches a page, because chat and briefing show text as typed. The evidence rules did not change (use only the items, cite `[n]`, say what is unknown), and a test pins them.
  - Found by running a real Polish question: the router reads English cues and the embedding model is English, so a Polish question returned unrelated evidence. When a model exists, a cheap call (the fast tier) now rewrites a Polish question as an English search question; the answer is still written from the original. A Polish question with no Polish letter and none of the listed function words is searched as typed. Without a model the answer stays English retrieval lines. The chat panel shows the English question the evidence was searched with, also when the rewrite worked and the answer call then failed (a gap found while adding this: the deterministic answer used to leave it out). Tests: `test_the_rewrite_is_still_reported_when_only_the_answer_call_fails`; the browser e2e serves the reply, so it checks the line on the page, not the rewrite.
  - Found in the same run: a complaints question naming a product with no reports (such as DODDY) returned "no evidence". It now shows market-wide reports and says so.
  - **Verified:** the tests, plus a stand-in model (a fresh agent given the exact prompt on real data). The first prompt gave 450 words in long paragraphs, so the length rule was added; the second gave about 150 words in short paragraphs. **Not verified:** the live Sonnet answer in the deployed app (the key is not in this session).
- **Security finding "prompt injection".** The wrapper is defused, model text is wrapped, and follow-ups are gated. The model claim extraction (`extract.model_extract`) is now isolated by structure, not only by a warning. Tests: four in `tests/test_integrity.py` (the injected page, malformed replies, the schema and cache key, and the channel split).
  - The task goes in the system prompt. The user turn holds only the wrapped document. The call has no tools.
  - The reply must match a JSON schema (`output_config.format`). The model returns no free text.
  - The stored claim is never the model's text. The model only gives a quote, and the whole page sentence that contains it is stored in the page's own words. A quote that is not in the page, a fragment shorter than 20 characters, and a sentence that talks to a model ("ignore all previous instructions", "system prompt", "you are now") are dropped.
  - Unknown claim types and polarities fall back to `other` and 0 instead of crashing. At most 6 claims per document.
  - Also fixed: `extracted_by` stored a function repr instead of the model name.
  - **Not verified:** a real model reply on the deployed app. The page does not say whether `format` combines with `effort`, and the app has not made that call live, so the first real extraction with a key is the check. If the API rejects the combination, the call fails closed (no claims stored, the error is shown in the model status).
- **Evidence-audit MEDIUM/LOW items**

  | # | Item | State |
  |---|---|---|
  | 5 | PAEval backfill typing | fixed (absence → `other`, "without" no longer negative, neutral reports → `other`) |
  | 6 | primary verification on cosine only | fixed (own type, polarity and numbers must match; platform hosts removed from official domains); run live once on a copy on 2026-12-10, 0 of 56 confirmed, no false confirmation; gates pinned by tests |
  | 7 | price tiers / dated status | fixed and tested |
  | 8 | cadence overconfidence | fixed (`cadence:v2`) |
  | 9 | `information_gain` misnamed | fixed (new relevant sources per raw result; `discovery_novelty` kept); cache hits now re-surface their results (see "Provider cache reuse") |
  | 10 | resume skipped verification | fixed (verifies all claims of the run's documents); the lease is extended inside long extraction |
  | 11 | stuck cancelled jobs, endless lease loops, stale-worker overwrites | fixed and tested (writes are conditional on the claim's worker id and attempt) |
  | 12 | cluster growth matching | fixed (member overlap) |
  | 13 | live claim precision | improved (`rule:v5`: vendor legal and pre-release disclaimers are dropped; found in a live run, the one such claim was archived by a rebuild); vendor feeds of multi-product vendors attribute to the maker unless the product is named |
  | low | calibration bin overlap, KeyError permanence, HN daily count, briefing window/overwrite, Poland "no data = no competition", forecast origin, `prediction_accuracy` naming | fixed |
  | low | director reopening answered questions blindly | fixed (only when the gap is re-detected; priority × 0.7) |
  | low | vendor "primary" outranked independent corroboration in finding confidence | fixed and tested |

## Blocked (needs a person, credentials or a policy change)
- **No model key.** All synthesis, briefings and chat run in labelled deterministic mode. An Anthropic key can only be set as an environment variable in the environment settings, by the user (see the session report).
- **Exa search.** Wired and tested; waiting for the key (the user will provide it). Once it is saved, run the check and Exa joins research automatically.
- **App Store reviews.** The iTunes Search/RSS endpoints return 403 from this environment. App Store monitors back off and report the error.
- **GitHub web pages and `/repos` REST** are refused by the environment proxy; the search API works. GitHub-repo monitors use what is reachable.
- **Reddit and Google Play** are disabled by their terms (ADR 0005).
- **DODDY repository** is read-only by policy. Nothing is written to it, and issue output stays as drafts.
