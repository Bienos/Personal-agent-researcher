# ADR 0003: Local LSA semantic search behind a hybrid interface
Status: accepted

**Context.** Semantic search was required, but no embedding API key is guaranteed, and results must be reproducible.

**Decision.**
- Use TF-IDF and TruncatedSVD (LSA) over the FTS corpus, cached by corpus fingerprint.
- Fuse with FTS5 bm25 using reciprocal-rank fusion.
- `search.hybrid(mode=hybrid|semantic|lexical)` is the only interface callers use.

**Consequences.** Quality is below modern neural embeddings, but it is offline and deterministic. A future embedding provider can replace `SemanticIndex` without touching callers.
