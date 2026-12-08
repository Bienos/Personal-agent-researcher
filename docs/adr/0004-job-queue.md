# ADR 0004: Durable SQLite job queue
Status: accepted

**Context.** Research must run unattended, survive crashes, avoid duplicate work and be cancellable.

**Decision.** The `jobs` table supports:
- a partial unique index on `dedupe_key` for active jobs
- an atomic claim via `BEGIN IMMEDIATE`
- leases that requeue on expiry
- exponential backoff (30·2ⁿ s, capped at 1 h)
- checkpoints saved by heartbeat
- cooperative cancel, observed at each checkpoint

Schedules enqueue jobs, and intervals adapt to yield.

**Consequences.** No broker is needed. Throughput is limited to what a single worker can do, which is enough, since the external providers are rate-limited anyway.
