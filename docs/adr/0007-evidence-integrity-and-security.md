# ADR 0007: Evidence integrity and the security model
Status: accepted (after independent security and evidence-integrity audits)

**Context.** Two independent audits found two classes of problem. In integrity:
- `rebuild()` deleted claims, so ids were reused and findings cited the wrong claims.
- Corroboration counted syndicated copies and the vendor's own sites, and its counts were inflated.
- Forecasts could resolve from data recorded before the prediction, and stacked duplicates.

In security:
- Reads were open in any deployment, and there was no SSRF guard.
- The untrusted-text wrapper could be escaped.
- Model follow-ups could spend budget unreviewed.
- `javascript:` links were possible.

**Decisions.**
1. **Identity is permanent.** Claim ids are `AUTOINCREMENT` and never reissued; migration 5 raised the sequence above every id findings ever cited.
   - Re-extraction keeps id, `created_at` and verification history.
   - Superseded claims move to `claims_archive`.
   - Findings carry `claim_id` and a `stale_reason` when their claim changes.
2. **Independence means a different organisation.** A source corroborates only through a different registrable domain that is not a syndication host. Near-identical text, the subject's own sites and PAEval-vs-PAEval do not count. Counts are recomputed, never incremented, and a stronger status is never downgraded by a re-run.
3. **No look-ahead.** A prediction resolves only from data recorded after it was made. There is one open prediction per (entity, method, target). Skill is a Brier score per method; the hit rate is labelled as such.
4. **Ambiguity is not guessed.** If several entities own a domain and no subject is given, the claim gets no entity. A vendor blog post is about the product only when it names it.
5. **Security by default.**
   - A token gates every API call once configured. Without one, the server binds to loopback.
   - CSP is `script-src 'self'`.
   - Outbound fetches only reach public IPs, with redirects re-checked.
   - Untrusted text is defused.
   - Model-proposed questions need human approval.
   - Links are http(s) only.
   - Author pseudonyms are keyed (HMAC).

**Consequences.**
- Live corroboration dropped from 8 to 0: all 8 were PAEval boilerplate matching itself. The honest number is the one shown.
- The 18 findings from before migration 5 are flagged stale. They are not silently corrected.
- Every finding above is pinned by a regression test in `server/tests/test_integrity.py`.
