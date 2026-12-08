from doddy_os import store


def test_observation_is_temporal(conn):
    eid = store.upsert_entity(conn, "product", "acme", "Acme Agent", origin="test")
    kw = dict(category="vendor_claim", origin="test", status="documented", tier="official")
    assert store.record_observation(conn, eid, "pricing", "k1", "$10/mo", **kw) == "added"
    assert store.record_observation(conn, eid, "pricing", "k1", "$10/mo", **kw) == "unchanged"
    assert store.record_observation(conn, eid, "pricing", "k1", "$20/mo", **kw) == "changed"
    rows = conn.execute("SELECT value, valid_to FROM observations WHERE key='k1' ORDER BY id").fetchall()
    assert [r["value"] for r in rows] == ["$10/mo", "$20/mo"]
    assert rows[0]["valid_to"] is not None and rows[1]["valid_to"] is None  # history preserved, not overwritten
    changes = conn.execute("SELECT change_type, old_value, new_value FROM changes WHERE key='k1' ORDER BY id").fetchall()
    assert [c["change_type"] for c in changes] == ["added", "changed"]
    assert "$10/mo" in changes[1]["old_value"] and "$20/mo" in changes[1]["new_value"]


def test_status_change_alone_is_a_change(conn):
    eid = store.upsert_entity(conn, "product", "acme", "Acme Agent", origin="test")
    kw = dict(category="vendor_claim", origin="test", tier="official")
    store.record_observation(conn, eid, "capability:memory/x", "k2", "same text", status="planned", **kw)
    assert store.record_observation(conn, eid, "capability:memory/x", "k2", "same text", status="documented", **kw) == "changed"


def test_entity_aliases_resolve(conn):
    eid = store.upsert_entity(conn, "product", "acme", "Acme Agent", origin="test", aliases=["ACME Personal Agent"])
    assert store.resolve_entity(conn, "acme personal agent") == eid
    assert store.resolve_entity(conn, "Acme Agent") == eid


def test_source_quality_ranks_independent_above_forums():
    hi, _ = store.source_quality("https://arxiv.org/abs/1234", "paper")
    lo, _ = store.source_quality("https://www.reddit.com/r/x/comments/1", None)
    assert hi > lo
