"""SQLite storage: a temporal intelligence store.

Design (see docs/adr/0002-sqlite-temporal-store.md):
* entities        – anything we know about (product, company, benchmark, paper, ...)
* observations    – time-bounded claims about an entity attribute. A changed value
                    closes the previous row (valid_to) instead of overwriting it.
* changes         – derived change log used by briefings and Product Evolution.
* edges           – typed relations forming the knowledge graph.
* sources         – every cited URL with quality metadata.
* jobs/schedules  – durable research queue (leases, retries, dedupe, checkpoints).
* search_fts      – FTS5 index over everything searchable.
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Iterator

from .config import settings

MIGRATIONS: list[str] = [
    # 1 — core schema
    """
    CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT);

    CREATE TABLE sources (
        id INTEGER PRIMARY KEY,
        url TEXT NOT NULL UNIQUE,
        title TEXT,
        kind TEXT,
        domain TEXT,
        published_at TEXT,
        retrieved_at TEXT,
        origin TEXT NOT NULL,              -- connector that first saw it
        quality REAL,                      -- 0..1 deterministic source-quality score
        quality_reason TEXT,
        content_hash TEXT,
        first_seen TEXT NOT NULL,
        last_seen TEXT NOT NULL
    );
    CREATE INDEX ix_sources_domain ON sources(domain);

    CREATE TABLE entities (
        id TEXT PRIMARY KEY,               -- '<type>:<slug>'
        type TEXT NOT NULL,
        name TEXT NOT NULL,
        attrs TEXT NOT NULL DEFAULT '{}',  -- current denormalised attributes (JSON)
        origin TEXT NOT NULL,
        first_seen TEXT NOT NULL,
        last_seen TEXT NOT NULL
    );
    CREATE INDEX ix_entities_type ON entities(type);

    CREATE TABLE entity_aliases (
        alias TEXT NOT NULL,               -- normalised alias
        entity_id TEXT NOT NULL REFERENCES entities(id) ON DELETE CASCADE,
        PRIMARY KEY (alias, entity_id)
    );

    CREATE TABLE observations (
        id INTEGER PRIMARY KEY,
        entity_id TEXT NOT NULL REFERENCES entities(id) ON DELETE CASCADE,
        attribute TEXT NOT NULL,           -- e.g. 'capability:memory/persistent_memory', 'price'
        key TEXT NOT NULL,                 -- stable identity of the claim (e.g. upstream fact_id)
        value TEXT NOT NULL,
        value_hash TEXT NOT NULL,
        category TEXT NOT NULL CHECK (category IN ('confirmed_fact','independent_observation','vendor_claim',
            'third_party_report','user_experience','scientific_finding','inference','prediction','hypothesis','unknown')),
        status TEXT,                       -- normalised capability status where relevant
        tier TEXT,                         -- evidence tier (independent/official/reported/unresolved)
        confidence REAL NOT NULL DEFAULT 0.5,
        source_urls TEXT NOT NULL DEFAULT '[]',
        as_of TEXT,                        -- date the upstream claim refers to
        valid_from TEXT NOT NULL,          -- when we first observed this value
        valid_to TEXT,                     -- NULL = current
        origin TEXT NOT NULL,
        run_id INTEGER,
        extra TEXT NOT NULL DEFAULT '{}'
    );
    CREATE INDEX ix_obs_entity ON observations(entity_id, valid_to);
    CREATE INDEX ix_obs_key ON observations(key, valid_to);
    CREATE INDEX ix_obs_attr ON observations(attribute);

    CREATE TABLE changes (
        id INTEGER PRIMARY KEY,
        entity_id TEXT NOT NULL,
        attribute TEXT NOT NULL,
        key TEXT,
        change_type TEXT NOT NULL CHECK (change_type IN ('added','changed','removed','event')),
        old_value TEXT,
        new_value TEXT,
        significance REAL NOT NULL DEFAULT 0.5,
        detected_at TEXT NOT NULL,
        event_date TEXT,
        origin TEXT NOT NULL,
        run_id INTEGER,
        source_urls TEXT NOT NULL DEFAULT '[]'
    );
    CREATE INDEX ix_changes_time ON changes(detected_at);
    CREATE INDEX ix_changes_entity ON changes(entity_id);

    CREATE TABLE edges (
        id INTEGER PRIMARY KEY,
        src TEXT NOT NULL,
        dst TEXT NOT NULL,
        rel TEXT NOT NULL,
        weight REAL NOT NULL DEFAULT 1.0,
        attrs TEXT NOT NULL DEFAULT '{}',
        origin TEXT NOT NULL,
        first_seen TEXT NOT NULL,
        last_seen TEXT NOT NULL,
        UNIQUE (src, dst, rel)
    );
    CREATE INDEX ix_edges_dst ON edges(dst);

    CREATE TABLE scores (
        id INTEGER PRIMARY KEY,
        product_id TEXT NOT NULL,
        benchmark_id TEXT NOT NULL,
        value REAL,
        display TEXT,
        scale TEXT,
        rank INTEGER,
        coverage TEXT,
        ci_low REAL, ci_high REAL,
        n INTEGER,
        batch TEXT,
        url TEXT,
        retrieved TEXT,
        valid_from TEXT NOT NULL,
        valid_to TEXT,
        value_hash TEXT NOT NULL,
        origin TEXT NOT NULL
    );
    CREATE INDEX ix_scores_product ON scores(product_id, valid_to);

    CREATE TABLE feedback (
        id TEXT PRIMARY KEY,
        product_id TEXT,
        platform TEXT,
        source_type TEXT,
        community TEXT,
        author TEXT,
        date TEXT,
        url TEXT,
        topic TEXT,
        sentiment TEXT,
        polarity INTEGER,                  -- -1/0/1 normalised from sentiment
        summary TEXT,
        context TEXT,
        evidence TEXT,
        relationship TEXT,
        themes TEXT NOT NULL DEFAULT '[]',         -- deterministic theme tags
        failure_modes TEXT NOT NULL DEFAULT '[]',  -- Agent Failure Atlas classification
        origin TEXT NOT NULL,
        checked_at TEXT,
        first_seen TEXT NOT NULL
    );
    CREATE INDEX ix_feedback_product ON feedback(product_id);

    CREATE TABLE documents (
        id TEXT PRIMARY KEY,               -- e.g. 'arxiv:2612.04217'
        kind TEXT NOT NULL,                -- paper | study | benchmark | report | briefing | note | repo
        title TEXT NOT NULL,
        url TEXT,
        authors TEXT,
        published TEXT,
        venue TEXT,
        track TEXT,
        topic TEXT,
        summary TEXT,
        body TEXT,
        attrs TEXT NOT NULL DEFAULT '{}',
        origin TEXT NOT NULL,
        first_seen TEXT NOT NULL,
        last_seen TEXT NOT NULL
    );
    CREATE INDEX ix_documents_kind ON documents(kind);

    CREATE TABLE ingest_runs (
        id INTEGER PRIMARY KEY,
        connector TEXT NOT NULL,
        started_at TEXT NOT NULL,
        finished_at TEXT,
        status TEXT NOT NULL,
        stats TEXT NOT NULL DEFAULT '{}',
        error TEXT
    );

    CREATE TABLE raw_snapshots (
        id INTEGER PRIMARY KEY,
        url TEXT NOT NULL,
        fetched_at TEXT NOT NULL,
        status INTEGER,
        content_hash TEXT,
        path TEXT,
        etag TEXT,
        last_modified TEXT,
        changed INTEGER NOT NULL DEFAULT 1
    );
    CREATE INDEX ix_raw_url ON raw_snapshots(url, fetched_at);

    CREATE TABLE jobs (
        id INTEGER PRIMARY KEY,
        kind TEXT NOT NULL,
        payload TEXT NOT NULL DEFAULT '{}',
        status TEXT NOT NULL CHECK (status IN ('queued','running','succeeded','failed','cancelled')),
        priority INTEGER NOT NULL DEFAULT 50,
        dedupe_key TEXT,
        attempts INTEGER NOT NULL DEFAULT 0,
        max_attempts INTEGER NOT NULL DEFAULT 3,
        run_after TEXT NOT NULL,
        lease_until TEXT,
        worker_id TEXT,
        checkpoint TEXT NOT NULL DEFAULT '{}',
        result TEXT,
        error TEXT,
        cost_usd REAL NOT NULL DEFAULT 0,
        requested_by TEXT NOT NULL DEFAULT 'system',
        parent_id INTEGER,
        created_at TEXT NOT NULL,
        started_at TEXT,
        finished_at TEXT,
        cancel_requested INTEGER NOT NULL DEFAULT 0
    );
    CREATE INDEX ix_jobs_status ON jobs(status, run_after, priority);
    CREATE UNIQUE INDEX ux_jobs_dedupe_active ON jobs(dedupe_key) WHERE dedupe_key IS NOT NULL AND status IN ('queued','running');

    CREATE TABLE job_events (
        id INTEGER PRIMARY KEY,
        job_id INTEGER NOT NULL,
        at TEXT NOT NULL,
        level TEXT NOT NULL,
        message TEXT NOT NULL
    );
    CREATE INDEX ix_job_events ON job_events(job_id);

    CREATE TABLE schedules (
        id TEXT PRIMARY KEY,
        job_kind TEXT NOT NULL,
        payload TEXT NOT NULL DEFAULT '{}',
        base_interval_s INTEGER NOT NULL,
        interval_s INTEGER NOT NULL,
        min_interval_s INTEGER NOT NULL,
        max_interval_s INTEGER NOT NULL,
        importance REAL NOT NULL DEFAULT 0.5,
        yield_ema REAL NOT NULL DEFAULT 0.5,   -- historical information yield
        next_run_at TEXT NOT NULL,
        last_run_at TEXT,
        last_job_id INTEGER,
        enabled INTEGER NOT NULL DEFAULT 1,
        description TEXT
    );

    CREATE TABLE research_questions (
        id INTEGER PRIMARY KEY,
        question TEXT NOT NULL,
        area TEXT NOT NULL,
        rationale TEXT,
        priority REAL NOT NULL DEFAULT 0.5,
        status TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open','investigating','answered','stale','rejected')),
        created_by TEXT NOT NULL DEFAULT 'director',
        hypotheses TEXT NOT NULL DEFAULT '[]',
        gap_signal TEXT,
        subject TEXT,                      -- JSON {id,name,type} the question is about
        dedupe_key TEXT UNIQUE,
        job_id INTEGER,
        answer TEXT,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL
    );

    CREATE TABLE findings (
        id INTEGER PRIMARY KEY,
        question_id INTEGER,
        job_id INTEGER,
        claim TEXT NOT NULL,
        claim_hash TEXT NOT NULL UNIQUE,
        category TEXT NOT NULL,
        confidence REAL NOT NULL,
        entity_ids TEXT NOT NULL DEFAULT '[]',
        source_urls TEXT NOT NULL DEFAULT '[]',
        contradicts TEXT NOT NULL DEFAULT '[]',
        verification TEXT,
        created_at TEXT NOT NULL
    );

    CREATE TABLE opportunities (
        id TEXT PRIMARY KEY,
        title TEXT NOT NULL,
        kind TEXT NOT NULL,
        description TEXT,
        factors TEXT NOT NULL,             -- JSON factor -> {value 0..1, basis}
        evidence TEXT NOT NULL DEFAULT '[]',
        counter_evidence TEXT NOT NULL DEFAULT '[]',
        experiments TEXT NOT NULL DEFAULT '[]',
        status TEXT NOT NULL DEFAULT 'hypothesis' CHECK (status IN ('hypothesis','validating','validated','rejected')),
        origin TEXT NOT NULL,
        updated_at TEXT NOT NULL
    );

    CREATE TABLE decisions (
        id INTEGER PRIMARY KEY,
        title TEXT NOT NULL,
        context TEXT,
        decision TEXT,
        alternatives TEXT NOT NULL DEFAULT '[]',
        evidence TEXT NOT NULL DEFAULT '[]',
        counter_evidence TEXT NOT NULL DEFAULT '[]',
        risks TEXT,
        expected_value TEXT,
        confidence REAL,
        success_criteria TEXT,
        status TEXT NOT NULL DEFAULT 'proposed' CHECK (status IN ('proposed','accepted','rejected','superseded','reviewed')),
        review_at TEXT,
        outcome TEXT,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL
    );

    CREATE TABLE predictions (
        id INTEGER PRIMARY KEY,
        entity_id TEXT,
        statement TEXT NOT NULL,
        basis TEXT,
        probability REAL NOT NULL,
        made_at TEXT NOT NULL,
        resolve_by TEXT,
        resolved_at TEXT,
        outcome TEXT CHECK (outcome IN ('correct','incorrect','partial','void') OR outcome IS NULL),
        evidence TEXT NOT NULL DEFAULT '[]',
        origin TEXT NOT NULL DEFAULT 'analyst'
    );

    CREATE TABLE eval_tasks (
        id TEXT PRIMARY KEY,
        title TEXT NOT NULL,
        category TEXT NOT NULL,
        metric_focus TEXT NOT NULL,
        prompt TEXT NOT NULL,
        success_criteria TEXT NOT NULL,
        environment TEXT NOT NULL,
        sensitive INTEGER NOT NULL DEFAULT 0,
        longitudinal INTEGER NOT NULL DEFAULT 0,
        failure_modes TEXT NOT NULL DEFAULT '[]',
        created_at TEXT NOT NULL
    );

    CREATE TABLE eval_runs (
        id INTEGER PRIMARY KEY,
        task_id TEXT NOT NULL REFERENCES eval_tasks(id),
        product_id TEXT NOT NULL,
        product_version TEXT,
        conditions TEXT,
        operator TEXT,
        outcome TEXT NOT NULL CHECK (outcome IN ('success','trusted_success','partial','failure','false_completion','blocked')),
        interventions INTEGER NOT NULL DEFAULT 0,
        latency_s REAL,
        cost_usd REAL,
        failure_modes TEXT NOT NULL DEFAULT '[]',
        notes TEXT,
        evidence_url TEXT,
        run_at TEXT NOT NULL,
        created_at TEXT NOT NULL
    );

    CREATE TABLE bookmarks (
        id INTEGER PRIMARY KEY,
        target_type TEXT NOT NULL,
        target_id TEXT NOT NULL,
        label TEXT,
        note TEXT,
        created_at TEXT NOT NULL,
        UNIQUE (target_type, target_id)
    );

    CREATE TABLE saved_views (
        id INTEGER PRIMARY KEY,
        workspace TEXT NOT NULL,
        name TEXT NOT NULL,
        state TEXT NOT NULL,
        created_at TEXT NOT NULL
    );

    CREATE TABLE briefings (
        id INTEGER PRIMARY KEY,
        date TEXT NOT NULL UNIQUE,
        timezone TEXT NOT NULL,
        content TEXT NOT NULL,
        generated_at TEXT NOT NULL,
        generator TEXT NOT NULL
    );

    CREATE TABLE llm_calls (
        id INTEGER PRIMARY KEY,
        job_id INTEGER,
        provider TEXT NOT NULL,
        model TEXT NOT NULL,
        purpose TEXT NOT NULL,
        input_tokens INTEGER NOT NULL DEFAULT 0,
        output_tokens INTEGER NOT NULL DEFAULT 0,
        cost_usd REAL NOT NULL DEFAULT 0,
        cache_key TEXT,
        cache_hit INTEGER NOT NULL DEFAULT 0,
        latency_ms INTEGER,
        ok INTEGER NOT NULL DEFAULT 1,
        created_at TEXT NOT NULL
    );
    CREATE INDEX ix_llm_cache ON llm_calls(cache_key);

    CREATE TABLE llm_cache (
        cache_key TEXT PRIMARY KEY,
        response TEXT NOT NULL,
        created_at TEXT NOT NULL
    );

    CREATE TABLE audit_log (
        id INTEGER PRIMARY KEY,
        at TEXT NOT NULL,
        actor TEXT NOT NULL,
        action TEXT NOT NULL,
        target TEXT,
        detail TEXT
    );

    CREATE TABLE doddy_snapshots (
        commit_sha TEXT PRIMARY KEY,
        analysed_at TEXT NOT NULL,
        inventory TEXT NOT NULL,
        scan TEXT NOT NULL DEFAULT '{}',
        created_at TEXT NOT NULL
    );

    CREATE VIRTUAL TABLE search_fts USING fts5(
        doc_type UNINDEXED, doc_id UNINDEXED, title, body, tags,
        tokenize = 'porter unicode61 remove_diacritics 2'
    );
    """,
    # 2 — research-system metrics snapshots (self-improvement loop)
    """
    CREATE TABLE research_metrics (
        id INTEGER PRIMARY KEY,
        at TEXT NOT NULL,
        window TEXT NOT NULL,
        metrics TEXT NOT NULL
    );
    CREATE TABLE improvement_proposals (
        id INTEGER PRIMARY KEY,
        area TEXT NOT NULL,
        proposal TEXT NOT NULL,
        rationale TEXT,
        baseline TEXT,
        candidate TEXT,
        status TEXT NOT NULL DEFAULT 'proposed' CHECK (status IN ('proposed','evaluating','promoted','rejected')),
        guarded INTEGER NOT NULL DEFAULT 0,  -- touches permissions/security/eval criteria → human only
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL
    );
    """,
    # 3 — research engine v2: claims, verification, contradictions, query cache,
    #     monitors, metric time series, clusters, provider yield
    """
    CREATE TABLE claims (
        id INTEGER PRIMARY KEY,
        claim_hash TEXT NOT NULL UNIQUE,      -- normalised text + source url
        text TEXT NOT NULL,
        claim_type TEXT NOT NULL,             -- launch|capability|pricing|limitation|complaint|demand|metric|funding|partnership|deprecation|research_result|other
        polarity INTEGER NOT NULL DEFAULT 0,  -- -1 negative, 0 neutral, 1 positive
        entity_id TEXT,                       -- primary subject (product/company) when resolved
        entities TEXT NOT NULL DEFAULT '[]',
        domain TEXT,                          -- capability domain when detectable
        numbers TEXT NOT NULL DEFAULT '[]',   -- extracted quantities [{value, unit, text}]
        category TEXT NOT NULL,               -- evidence category
        source_url TEXT NOT NULL,
        source_domain TEXT,
        document_id TEXT,
        published TEXT,
        extracted_by TEXT NOT NULL,           -- rule:v1 | model:<id>
        is_primary INTEGER NOT NULL DEFAULT 0,-- source is the subject's own official domain
        verification TEXT NOT NULL DEFAULT 'unverified', -- unverified|primary|corroborated|contradicted|primary_confirmed
        corroborations INTEGER NOT NULL DEFAULT 0,
        question_id INTEGER,
        monitor_id TEXT,
        embedding BLOB,
        created_at TEXT NOT NULL
    );
    CREATE INDEX ix_claims_entity ON claims(entity_id, claim_type);
    CREATE INDEX ix_claims_type ON claims(claim_type, created_at);
    CREATE INDEX ix_claims_doc ON claims(document_id);

    CREATE TABLE contradictions (
        id INTEGER PRIMARY KEY,
        claim_a INTEGER NOT NULL REFERENCES claims(id),
        claim_b INTEGER NOT NULL REFERENCES claims(id),
        kind TEXT NOT NULL,                   -- polarity|numeric|status|temporal_supersession
        similarity REAL,
        explanation TEXT NOT NULL,
        status TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open','resolved','dismissed')),
        resolution TEXT,
        question_id INTEGER,
        created_at TEXT NOT NULL,
        UNIQUE (claim_a, claim_b)
    );

    CREATE TABLE provider_queries (
        id INTEGER PRIMARY KEY,
        provider TEXT NOT NULL,
        query_norm TEXT NOT NULL,
        ran_at TEXT NOT NULL,
        results INTEGER NOT NULL,
        new_results INTEGER NOT NULL,
        result_urls TEXT NOT NULL DEFAULT '[]',
        latency_ms INTEGER,
        error TEXT
    );
    CREATE INDEX ix_pq ON provider_queries(provider, query_norm, ran_at);

    CREATE TABLE monitors (
        id TEXT PRIMARY KEY,                  -- kind:target
        kind TEXT NOT NULL,
        target TEXT NOT NULL,
        entity_id TEXT,
        config TEXT NOT NULL DEFAULT '{}',
        enabled INTEGER NOT NULL DEFAULT 1,
        interval_s INTEGER NOT NULL,
        next_run TEXT NOT NULL,
        last_run TEXT,
        last_status TEXT,
        last_error TEXT,
        runs INTEGER NOT NULL DEFAULT 0,
        failures INTEGER NOT NULL DEFAULT 0,
        items_total INTEGER NOT NULL DEFAULT 0,
        new_items_total INTEGER NOT NULL DEFAULT 0,
        yield_ema REAL NOT NULL DEFAULT 0.5,
        created_at TEXT NOT NULL
    );

    CREATE TABLE metric_series (
        id INTEGER PRIMARY KEY,
        entity_id TEXT NOT NULL,
        metric TEXT NOT NULL,                 -- github_stars | pypi_downloads_week | npm_downloads_week | app_rating | app_reviews_count ...
        at TEXT NOT NULL,
        value REAL NOT NULL,
        source_url TEXT,
        UNIQUE (entity_id, metric, at)
    );

    CREATE TABLE clusters (
        id INTEGER PRIMARY KEY,
        run_at TEXT NOT NULL,
        kind TEXT NOT NULL,                   -- complaint | demand
        label TEXT NOT NULL,
        terms TEXT NOT NULL DEFAULT '[]',
        size INTEGER NOT NULL,
        products TEXT NOT NULL DEFAULT '{}',
        failure_modes TEXT NOT NULL DEFAULT '{}',
        examples TEXT NOT NULL DEFAULT '[]',  -- [{claim_id|feedback_id, text, url}]
        sources TEXT NOT NULL DEFAULT '{}',   -- counts by origin
        doddy_relevance TEXT,
        growth REAL                           -- size change vs previous run of the same label, when comparable
    );
    CREATE INDEX ix_clusters_run ON clusters(kind, run_at);
    ALTER TABLE predictions ADD COLUMN method TEXT;
    ALTER TABLE predictions ADD COLUMN resolution_rule TEXT;
    ALTER TABLE research_questions ADD COLUMN depth INTEGER NOT NULL DEFAULT 0;
    ALTER TABLE research_questions ADD COLUMN parent_id INTEGER;
    ALTER TABLE research_questions ADD COLUMN voi REAL;
    """,
    # 4 — DODDY engineering intelligence: snapshot history (many scans per commit),
    #     evaluation laboratory v2 (versioned task specs, per-trial records),
    #     engineering proposals with a status workflow and decision log
    """
    CREATE TABLE doddy_snapshots_v2 (
        id INTEGER PRIMARY KEY,
        commit_sha TEXT NOT NULL,
        analysed_at TEXT NOT NULL,             -- when the inventory was analysed
        inventory TEXT NOT NULL,
        scan TEXT NOT NULL DEFAULT '{}',
        created_at TEXT NOT NULL,              -- when this snapshot row was recorded
        fingerprint TEXT,                      -- content hash of scan + inventory (dedupes identical re-scans)
        scanner_version TEXT,
        maturity TEXT NOT NULL DEFAULT '{}',
        diff TEXT NOT NULL DEFAULT '{}',       -- diff against the previous snapshot row
        verification TEXT NOT NULL DEFAULT '{}',
        verified_at TEXT                       -- last time a re-scan confirmed this content
    );
    INSERT INTO doddy_snapshots_v2(commit_sha, analysed_at, inventory, scan, created_at, verified_at)
        SELECT commit_sha, analysed_at, inventory, scan, created_at, created_at FROM doddy_snapshots ORDER BY created_at;
    DROP TABLE doddy_snapshots;
    ALTER TABLE doddy_snapshots_v2 RENAME TO doddy_snapshots;
    CREATE INDEX ix_doddy_snapshots_commit ON doddy_snapshots(commit_sha, id);

    ALTER TABLE eval_tasks ADD COLUMN suite TEXT;
    ALTER TABLE eval_tasks ADD COLUMN version INTEGER NOT NULL DEFAULT 1;
    ALTER TABLE eval_tasks ADD COLUMN spec TEXT NOT NULL DEFAULT '{}';
    ALTER TABLE eval_tasks ADD COLUMN spec_hash TEXT;
    ALTER TABLE eval_tasks ADD COLUMN updated_at TEXT;
    CREATE TABLE eval_task_versions (
        task_id TEXT NOT NULL REFERENCES eval_tasks(id),
        version INTEGER NOT NULL,
        spec TEXT NOT NULL,
        spec_hash TEXT NOT NULL,
        created_at TEXT NOT NULL,
        PRIMARY KEY (task_id, version)
    );
    ALTER TABLE eval_runs ADD COLUMN task_version INTEGER;
    ALTER TABLE eval_runs ADD COLUMN suite TEXT;
    ALTER TABLE eval_runs ADD COLUMN executor TEXT;
    ALTER TABLE eval_runs ADD COLUMN environment_hash TEXT;
    ALTER TABLE eval_runs ADD COLUMN trial_count INTEGER NOT NULL DEFAULT 0;
    CREATE INDEX ix_eval_runs_task ON eval_runs(task_id, product_id);
    CREATE TABLE eval_trials (
        id INTEGER PRIMARY KEY,
        run_id INTEGER NOT NULL REFERENCES eval_runs(id) ON DELETE CASCADE,
        trial_index INTEGER NOT NULL,
        claimed_success INTEGER CHECK (claimed_success IN (0,1) OR claimed_success IS NULL),  -- what the agent reported
        checker_passed INTEGER CHECK (checker_passed IN (0,1) OR checker_passed IS NULL),     -- what the checker verified
        unauthorised_actions INTEGER NOT NULL DEFAULT 0,
        blocked INTEGER NOT NULL DEFAULT 0,
        interventions INTEGER NOT NULL DEFAULT 0,
        latency_s REAL,
        cost_usd REAL,
        memory_probes INTEGER,
        memory_correct INTEGER,
        proactive_tp INTEGER,
        proactive_fp INTEGER,
        proactive_fn INTEGER,
        injected_failure INTEGER NOT NULL DEFAULT 0,
        recovered INTEGER CHECK (recovered IN (0,1) OR recovered IS NULL),
        outcome_signature TEXT,                -- hash of the observed end state (consistency across trials)
        checker_output TEXT NOT NULL DEFAULT '{}',
        failure_modes TEXT NOT NULL DEFAULT '[]',
        evidence_url TEXT,
        notes TEXT,
        started_at TEXT,
        created_at TEXT NOT NULL,
        UNIQUE (run_id, trial_index)
    );

    CREATE TABLE engineering_proposals (
        id TEXT PRIMARY KEY,                   -- stable slug derived from the evidence that produced it
        title TEXT NOT NULL,
        problem TEXT NOT NULL,
        verdict TEXT NOT NULL CHECK (verdict IN ('build','improve','remove','simplify','investigate')),
        status TEXT NOT NULL DEFAULT 'proposed' CHECK (status IN ('proposed','accepted','in_progress','done','rejected')),
        domain TEXT,
        evidence TEXT NOT NULL DEFAULT '{}',   -- {competitors, user_complaints, failure_modes, research, repo} with ids/urls
        components TEXT NOT NULL DEFAULT '[]', -- [{component, paths}]
        approach TEXT,
        alternatives TEXT NOT NULL DEFAULT '[]',
        dependencies TEXT NOT NULL DEFAULT '[]',
        effort TEXT NOT NULL DEFAULT '{}',     -- {estimate, basis, label:'estimate'}
        risks TEXT NOT NULL DEFAULT '[]',
        acceptance_criteria TEXT NOT NULL DEFAULT '[]',
        success_metrics TEXT NOT NULL DEFAULT '[]',
        eval_task_ids TEXT NOT NULL DEFAULT '[]',
        score REAL,
        score_basis TEXT NOT NULL DEFAULT '{}',
        guarded INTEGER NOT NULL DEFAULT 0,    -- permissions/security/eval criteria → human confirmation required
        stale INTEGER NOT NULL DEFAULT 0,      -- 1 when the latest generation no longer produced it (kept, never deleted)
        origin TEXT NOT NULL,
        generator_version TEXT,
        snapshot_id INTEGER,
        commit_sha TEXT,
        content_hash TEXT,
        decision_id INTEGER REFERENCES decisions(id),
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL,
        generated_at TEXT
    );
    CREATE INDEX ix_eng_proposals_status ON engineering_proposals(status, verdict);
    CREATE TABLE engineering_proposal_events (
        id INTEGER PRIMARY KEY,
        proposal_id TEXT NOT NULL REFERENCES engineering_proposals(id) ON DELETE CASCADE,
        at TEXT NOT NULL,
        actor TEXT NOT NULL,
        action TEXT NOT NULL,                  -- created | regenerated | status | note | stale | revived
        from_status TEXT,
        to_status TEXT,
        note TEXT,
        detail TEXT NOT NULL DEFAULT '{}',     -- e.g. the previous content when regenerated
        decision_id INTEGER
    );
    CREATE INDEX ix_eng_prop_events ON engineering_proposal_events(proposal_id, id);
    """,
    # 5 — evidence integrity: claim ids are never reused (AUTOINCREMENT), claims an extractor no longer
    #     produces are archived rather than lost, findings keep a structured claim reference (and are
    #     flagged stale when that claim changes), model-proposed follow-up questions wait for approval
    """
    CREATE TABLE claims_v5 (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        claim_hash TEXT NOT NULL UNIQUE,
        text TEXT NOT NULL,
        claim_type TEXT NOT NULL,
        polarity INTEGER NOT NULL DEFAULT 0,
        entity_id TEXT,
        entities TEXT NOT NULL DEFAULT '[]',
        domain TEXT,
        numbers TEXT NOT NULL DEFAULT '[]',
        category TEXT NOT NULL,
        source_url TEXT NOT NULL,
        source_domain TEXT,
        document_id TEXT,
        published TEXT,
        extracted_by TEXT NOT NULL,
        is_primary INTEGER NOT NULL DEFAULT 0,
        verification TEXT NOT NULL DEFAULT 'unverified',
        corroborations INTEGER NOT NULL DEFAULT 0,
        question_id INTEGER,
        monitor_id TEXT,
        embedding BLOB,
        created_at TEXT NOT NULL
    );
    INSERT INTO claims_v5(id, claim_hash, text, claim_type, polarity, entity_id, entities, domain, numbers, category, source_url,
                          source_domain, document_id, published, extracted_by, is_primary, verification, corroborations,
                          question_id, monitor_id, embedding, created_at)
        SELECT id, claim_hash, text, claim_type, polarity, entity_id, entities, domain, numbers, category, source_url,
               source_domain, document_id, published, extracted_by, is_primary, verification, corroborations,
               question_id, monitor_id, embedding, created_at FROM claims ORDER BY id;
    DROP TABLE claims;
    ALTER TABLE claims_v5 RENAME TO claims;
    CREATE INDEX ix_claims_entity ON claims(entity_id, claim_type);
    CREATE INDEX ix_claims_type ON claims(claim_type, created_at);
    CREATE INDEX ix_claims_doc ON claims(document_id);
    CREATE TABLE claims_archive (
        id INTEGER PRIMARY KEY,                -- the claim's original id (never reissued)
        row TEXT NOT NULL,                     -- the full claim row as JSON (embedding omitted)
        archived_at TEXT NOT NULL,
        reason TEXT NOT NULL
    );
    ALTER TABLE findings ADD COLUMN claim_id INTEGER;
    ALTER TABLE findings ADD COLUMN stale_reason TEXT;
    ALTER TABLE research_questions ADD COLUMN needs_approval INTEGER NOT NULL DEFAULT 0;
    ALTER TABLE clusters ADD COLUMN members TEXT NOT NULL DEFAULT '[]';   -- claim ids (theme continuity is matched on members)
    """,
    # 6 — briefing history: every generated briefing is a row of its own (append-only). `briefings` keeps the current
    #     version per day for fast reads; regenerating a day supersedes the current version instead of rewriting it.
    #     Versions kept before this migration (inside content.previous_versions, at most 5) are backfilled.
    """
    CREATE TABLE briefing_versions (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        date TEXT NOT NULL,
        version INTEGER NOT NULL,
        timezone TEXT NOT NULL,
        content TEXT NOT NULL,
        generated_at TEXT NOT NULL,
        generator TEXT NOT NULL,
        superseded_at TEXT,
        UNIQUE(date, version)
    );
    CREATE INDEX ix_briefing_versions_current ON briefing_versions(date, superseded_at);
    """,
    # 7 — claim precision review: weekly samples of our extractor's claims, reviewed by a person. claim_id has no
    #     foreign key on purpose: a reviewed claim may later be archived (its id is never reused), and the review stays.
    """
    CREATE TABLE claim_reviews (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        claim_id INTEGER NOT NULL,
        extractor TEXT NOT NULL,              -- claims.extracted_by when sampled
        claim_snapshot TEXT NOT NULL,         -- the claim as it was shown to the reviewer
        batch TEXT NOT NULL,                  -- ISO week of the sample, e.g. 2026-W50
        sampled_at TEXT NOT NULL,
        verdict TEXT CHECK (verdict IN ('correct','wrong_type','wrong_entity','wrong_category','not_a_claim')),
        note TEXT,
        reviewed_by TEXT,
        reviewed_at TEXT,
        UNIQUE (claim_id)
    );
    CREATE INDEX ix_claim_reviews_queue ON claim_reviews(extractor, verdict);
    """,
    # 8 — provider result cache: what each provider call returned, so a later cache hit can re-surface those items
    #     for a different question instead of only counting them. Pruned past the longest cache TTL.
    """
    CREATE TABLE provider_results (
        query_id INTEGER NOT NULL REFERENCES provider_queries(id) ON DELETE CASCADE,
        rank INTEGER NOT NULL,
        url TEXT NOT NULL,
        title TEXT NOT NULL DEFAULT '',
        published TEXT,
        kind TEXT NOT NULL,
        text TEXT NOT NULL DEFAULT '',        -- the provider's text, as returned (untrusted; capped like discovery items)
        meta TEXT NOT NULL DEFAULT '{}',
        PRIMARY KEY (query_id, rank)
    );
    """,
    # 9 — why a model call failed (HTTP status plus the API's own error type and message, a key never included), so the
    #     model status can tell a wrong key from a rate limit instead of only counting failures
    """
    ALTER TABLE llm_calls ADD COLUMN error TEXT;
    """,
]


def _post_migrate(conn: sqlite3.Connection, version: int) -> None:
    """Data repairs that need Python. Runs inside the migration's transaction."""
    if version == 6:
        for b in conn.execute("SELECT date, timezone, content, generated_at, generator FROM briefings ORDER BY date").fetchall():
            cur = json.loads(b["content"])
            older = list(reversed(cur.pop("previous_versions", []) or []))  # stored newest first
            chain = [(o, o.get("generated_at") or b["generated_at"], o.get("generator") or "unknown") for o in older]
            chain.append((cur, b["generated_at"], b["generator"]))
            for n, (c, at, gen) in enumerate(chain, start=1):
                c = {k: v for k, v in c.items() if k not in ("previous_versions", "generated_at", "generator")} | {"version": n}
                nxt = chain[n][1] if n < len(chain) else None
                conn.execute("""INSERT INTO briefing_versions(date,version,timezone,content,generated_at,generator,superseded_at)
                                VALUES(?,?,?,?,?,?,?)""", (b["date"], n, c.get("timezone") or b["timezone"], dumps(c), at, gen, nxt))
            conn.execute("UPDATE briefings SET content=? WHERE date=?", (dumps({**cur, "version": len(chain)}), b["date"]))
    if version == 5:
        import re
        hi = 0
        for f in conn.execute("SELECT id, claim, verification FROM findings WHERE verification LIKE 'claim #%'").fetchall():
            m = re.match(r"claim #(\d+)", f["verification"] or "")
            if not m:
                continue
            cid = int(m.group(1))
            hi = max(hi, cid)
            c = conn.execute("SELECT text FROM claims WHERE id=?", (cid,)).fetchone()
            stale = None if c and c["text"] == f["claim"] else "cited claim was re-extracted or removed before claim ids were made permanent"
            conn.execute("UPDATE findings SET claim_id=?, stale_reason=? WHERE id=?", (cid, stale, f["id"]))
        # ids that findings ever cited are never handed out again
        conn.execute("INSERT OR IGNORE INTO sqlite_sequence(name, seq) VALUES('claims', 0)")
        conn.execute("UPDATE sqlite_sequence SET seq=MAX(seq, ?, (SELECT COALESCE(MAX(id),0) FROM claims)) WHERE name='claims'", (hi,))


def now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def stable_hash(value: Any) -> str:
    if not isinstance(value, str):
        value = json.dumps(value, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(value.encode("utf-8")).hexdigest()[:24]


def dumps(v: Any) -> str:
    return json.dumps(v, ensure_ascii=False, sort_keys=True)


def loads(v: str | None, default: Any = None) -> Any:
    if v is None or v == "":
        return default
    try:
        return json.loads(v)
    except (TypeError, ValueError):
        return default


_local = threading.local()


def connect(path: Path | str | None = None) -> sqlite3.Connection:
    p = Path(path or settings.db_path)
    p.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(p), timeout=30, isolation_level=None, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.execute("PRAGMA busy_timeout=30000")
    migrate(conn)
    return conn


def migrate(conn: sqlite3.Connection) -> int:
    conn.execute("CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT)")
    row = conn.execute("SELECT value FROM meta WHERE key='schema_version'").fetchone()
    version = int(row[0]) if row else 0
    if version >= len(MIGRATIONS):
        return version
    # table rebuilds (12-step ALTER procedure) need foreign keys off; integrity is re-checked before commit
    fk = conn.execute("PRAGMA foreign_keys").fetchone()[0]
    conn.execute("PRAGMA foreign_keys=OFF")
    try:
        for i, sql in enumerate(MIGRATIONS[version:], start=version + 1):
            conn.execute("BEGIN IMMEDIATE")
            try:
                for stmt in _split_sql(sql):
                    conn.execute(stmt)
                _post_migrate(conn, i)
                bad = conn.execute("PRAGMA foreign_key_check").fetchall()
                if bad:
                    raise sqlite3.IntegrityError(f"migration {i} broke {len(bad)} foreign key reference(s): {[tuple(b) for b in bad[:3]]}")
                conn.execute("INSERT OR REPLACE INTO meta(key,value) VALUES('schema_version',?)", (str(i),))
                conn.execute("COMMIT")
            except Exception:
                conn.execute("ROLLBACK")
                raise
            version = i
    finally:
        conn.execute(f"PRAGMA foreign_keys={'ON' if fk else 'OFF'}")
    return version


def _split_sql(sql: str) -> list[str]:
    out, buf = [], []
    for line in sql.splitlines():
        buf.append(line)
        if sqlite3.complete_statement("\n".join(buf)):
            stmt = "\n".join(buf).strip()
            if stmt and stmt != ";":
                out.append(stmt)
            buf = []
    rest = "\n".join(buf).strip()
    if rest:
        out.append(rest)
    return out


@contextmanager
def tx(conn: sqlite3.Connection) -> Iterator[sqlite3.Connection]:
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield conn
        conn.execute("COMMIT")
    except BaseException:
        conn.execute("ROLLBACK")
        raise


def rows(cur: Iterable[sqlite3.Row], json_cols: tuple[str, ...] = ()) -> list[dict]:
    out = []
    for r in cur:
        d = dict(r)
        for c in json_cols:
            if c in d:
                d[c] = loads(d[c], d[c])
        out.append(d)
    return out


def audit(conn: sqlite3.Connection, actor: str, action: str, target: str | None = None, detail: Any = None) -> None:
    conn.execute(
        "INSERT INTO audit_log(at,actor,action,target,detail) VALUES(?,?,?,?,?)",
        (now_iso(), actor, action, target, dumps(detail) if detail is not None else None),
    )
