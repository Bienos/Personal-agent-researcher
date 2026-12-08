# ADR 0002: SQLite (WAL) as a temporal store
Status: accepted

**Context.** The system needs history for every fact, a single-tenant deployment, and a dataset in the thousands to low millions of rows.

**Decision.**
- SQLite in WAL mode holds every table.
- Observations carry `valid_from` and `valid_to`. Updates close the old row, and a `changes` log records added, changed and removed.
- Migrations are an append-only list in `db.py`.

**Consequences.**
- There is zero operational overhead, and backup is copying a file.
- There is a single writer at a time. That is acceptable because the worker and API writes are short transactions.
- The schema is intentionally plain SQL, so moving to Postgres is mechanical if multi-writer scale is ever needed.
