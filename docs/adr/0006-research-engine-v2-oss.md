# ADR 0006: Research engine v2 and open-source components
Status: accepted

**Context.** Version 1 searched and summarised. It could not tell whether a statement was corroborated, contradicted or confirmed by the vendor. It also watched nothing between explicit research runs.

**Decision.** Research produces sentence-level **claims**. These are verified, contradiction-checked and monitored continuously. We built on small, well-maintained libraries and avoided frameworks.

| Need | Chosen | Considered and rejected | Why |
|---|---|---|---|
| Main-text extraction | trafilatura | readability-lxml, newspaper3k | Best maintained; handles boilerplate and metadata |
| Feeds | feedparser | hand-rolled XML | Handles RSS, Atom and broken feeds |
| Near-duplicates | datasketch MinHash LSH | simhash, exact hashes | Catches syndicated rewrites; persistent corpus index |
| Embeddings | model2vec potion-base-32M | sentence-transformers, hosted APIs | Numpy only, CPU, no torch; ~30 MB; deterministic |
| Clustering | scikit-learn agglomerative (cosine, average) + c-TF-IDF labels | BERTopic, HDBSCAN | Small corpora; no UMAP or torch; transparent thresholds |
| Orchestration | in-house role-based micro-agents on the SQLite job queue (ADR 0004) | LangGraph, CrewAI, AutoGen | The queue already gives durability, leases, checkpoints and audit; no extra runtime |

**Consequences.**
- Precision before recall. The rule extractor (now `rule:v4`) is deliberately conservative. A model pass (when a key is configured) only keeps claims backed by a verbatim quote.
- Re-extraction is non-destructive (ADR 0007). Thresholds are constants that are reported with every result.
- Monitors run on durable leases with adaptive intervals. Sources that are disabled by their terms (Reddit, Play Store) or unreachable from this environment (App Store reviews) stay off and are reported as blocked.
