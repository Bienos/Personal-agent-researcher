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
- **History, not snapshots.** Each cell is an observation keyed `<landscape>:<dimension>`. A change in wording, price or status closes the old row and logs a change. Lifecycle notices (shutdown, wind-down, rename) are logged as high-significance changes. If no page can be read, the previous observations stay.
- **New companies are `platform` entities.** They are not `product` entities, so PAEval product counts, director gaps and monitors are unaffected. An existing PAEval product (Lindy, OpenClaw) is reused, not duplicated.
- **No model, no scores, no ranking.** The page shows quotes. Nothing is combined into a score.
- **A weekly schedule** (`landscape-agent-builders`) re-reads the pages. `POST /api/landscapes/{name}/refresh` queues a read on demand.

## Consequences
- Some cells read "—" even when a product has the feature, because its marketing pages don't say so. The UI says this explicitly and links the pages checked.
- Vendor pages vary between loads (A/B tests). The store records what each read showed, and the changes log makes the variation visible.
- Adding a landscape is a new seed file plus, if needed, new dimensions. Dimension patterns are tested against the false positives seen live (`tests/test_landscape.py`).
