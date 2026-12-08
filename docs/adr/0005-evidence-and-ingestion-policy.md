# ADR 0005: Evidence and ingestion policy
Status: accepted

- **Sources.** Use only public pages and official APIs, at a polite per-host rate, honouring ETag and Last-Modified.
  - Platforms that require authorisation for automated access stay disabled until credentials and terms allow it. This covers Reddit, the app stores and Product Hunt.
  - PAEval is read-only. It is never modified, and it is re-read only when content fingerprints change.
- **Provenance.** Every observation keeps upstream ids (`paeval:fact:<id>`), source URLs, retrieval time and an evidence category. Raw responses are snapshotted by sha256.
- **Model output.**
  - Findings may cite only URLs present in the gathered evidence.
  - External text is wrapped as untrusted data.
  - Without a model, the system emits deterministic findings labelled as such.
- **Evaluation.** Benchmark and eval-lab numbers come only from recorded runs or the original publisher, shown at native scale. Small samples are flagged.
- **Privacy.** DODDY private user data is never ingested into the market store. The DODDY integration reads code metadata only.
