# ADR 0008: Comparison landscapes from quoted vendor pages

Status: accepted (2026-12-08)

## Context
The founder asked for a comparison of companies where you can create AI agents, like Viktor. These companies are mostly not PAEval products (PAEval tracks personal agents), and no model key is configured. A comparison table filled from memory or from roundup articles would break the "never invent" rule and go stale without anyone noticing.

## Decision
- **A landscape is a seed file plus fixed dimensions.** `server/seed/<landscape>.json` lists the companies, the pages to read for each, and how the list was chosen (`selection`, `discovered_via`). The first is `agent_builders`.
- **Cells come only from the vendor's own pages.** `intel/landscape.py` fetches each listed page with the SSRF-guarded fetcher. It honours `robots.txt` and splits the text into sentences. A precision-first pattern per dimension selects the sentences, which are stored verbatim with their URL as `vendor_claim`.
  - A dimension with no matching sentence is "not stated on the pages checked" (`unknown`). It is never shown as "lacks it".
  - Customer testimonials shown on a vendor page only fill a cell when the vendor's own copy says nothing, and they are flagged.
  - Prices count only on plan lines (a short line or one with a plan name), not add-on units or worked examples.
  - "Integrations" is the largest count the vendor states, with its quote.
  - Each company also gets an inclusion quote: the vendor's own sentence saying you build AI agents with it, or that it is one. It is stored as a `_inclusion` observation and, like `_coverage`, never counts as a vendor change; a change of its rules is a re-assessment. When no sentence meets the (narrow) quoting rule, the UI says that, not that the pages lack one, and it never fills the gap.
  - The "Found via" pages are read on a full refresh, only to record which listed companies each names, with the sentence (`_found_via`). They are never evidence of capabilities. Names are matched as written. Partial, precision-first guards cover another company's product ("Coinbase AgentKit"), ordinary words and people's names: a one-word name needs a product cue, and job titles veto it. Known gaps are listed in `docs/STATE.md`. A longer capitalised name is kept as a near miss and shown, never counted. Quotes keep the seed's page order and the date their page first matched, so a page that fails and returns does not churn the history. A thin page (little text) counts as not read. A page dropped from the list takes its quotes with it. A new page list or new rules is a re-assessment. If no page can be read, nothing is written.
  - The items of a bulleted list under a denying header ("doesn't support the following:", "Limitations:") are what the product lacks, so they never fill a cell.
- **History, not snapshots.** Each cell is an observation keyed `<landscape>:<dimension>`. A change in wording, price or status closes the old row and logs a change. Lifecycle notices (shutdown, wind-down, rename) are logged as high-significance changes. If no page can be read, the previous observations stay.
- **New companies are `platform` entities.** They are not `product` entities, so PAEval product counts, director gaps and monitors are unaffected. An existing PAEval product (Lindy, OpenClaw) is reused, not duplicated.
- **Guards (method `landscape:v2`, after the 2026-12-08 evidence audit).**
  - Questions are ignored. A negation or contrast just before a match cancels it.
  - A hedged match ("coming soon", "in progress", "waitlist") is kept as `in_progress`, never as stated.
  - A lifecycle notice needs this product (or its maker acting on this product) as its subject.
  - Prices: only plan lines count; savings, add-ons and top-ups never do. Comparison stays within one unit and currency, and the price is shown as written.
- **Changes are classified.** Each observation records the method and a hash of the page list.
  - A change caused by a new method or new pages is logged with origin `landscape:reassessed`.
  - The first read of a cell is significance 0.1.
  - Only a later read of the same pages with the same method is a vendor change.
  - A value that returns to one the cell held in the last 30 days is logged as `landscape:alternating` (a likely A/B test or page variant), not as another vendor change.
  - A change in the quoted wording alone, with the same assessment, is logged as `landscape:reworded`.
  - Each observation also records a fingerprint of its dimension's patterns, so a pattern fix re-assesses only that dimension.
  - Reassessments, alternations, rewordings, first reads, coverage updates and "not stated" results stay out of the global change feed and the briefing.
- **Partial failures keep the past.** A cell whose quoted page could not be read keeps its previous observation. Coverage, with each page's status, is always recorded.
- **Fetch limits.** robots.txt that answers 5xx or cannot be reached means the page is not read this run. A redirect to another registrable domain is refused.
- **No model, no scores, no ranking.** The page shows quotes. Nothing is combined into a score.
- **A weekly schedule** (`landscape-agent-builders`) re-reads the pages. `POST /api/landscapes/{name}/refresh` queues a read on demand.

## Consequences
- Some cells read "—" even when a product has the feature, because its marketing pages don't say so. The UI says this explicitly and links the pages checked.
- Vendor pages vary between loads (A/B tests). The store records what each read showed. A return to a recent value is labelled as variation, but the first flip away is still logged as a vendor change, because one read can't tell a test from a decision.
- Adding a landscape is a new seed file plus, if needed, new dimensions. Dimension patterns are tested against the false positives seen live (`tests/test_landscape.py`).
