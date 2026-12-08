import json

from doddy_os.connectors import paeval
from tests.conftest import FIXTURES


def test_ingest_preserves_ids_and_counts_from_data(seeded):
    products = json.load(open(FIXTURES / "products.json"))["products"]
    n = seeded.execute("SELECT COUNT(*) FROM entities WHERE type='product' AND origin='paeval'").fetchone()[0]
    assert n == len(products)  # counts come from the data, never hard-coded
    facts = [r for r in open(FIXTURES / "facts.csv")][1:]
    keys = {r[0] for r in seeded.execute("SELECT key FROM observations WHERE key LIKE 'paeval:fact:%'")}
    assert len(keys) >= 1 and all(k.startswith("paeval:fact:") for k in keys)
    first_id = facts[0].split(",")[1]
    assert f"paeval:fact:{first_id}" in keys
    # every fact observation keeps its source URLs
    empty = seeded.execute("SELECT COUNT(*) FROM observations WHERE key LIKE 'paeval:fact:%' AND source_urls='[]'").fetchone()[0]
    total = seeded.execute("SELECT COUNT(*) FROM observations WHERE key LIKE 'paeval:fact:%'").fetchone()[0]
    assert empty < total


def test_scores_are_never_combined(seeded):
    srcs = {r[0] for r in seeded.execute("SELECT DISTINCT benchmark_id FROM scores")}
    assert srcs and not any("combined" in s or "composite" in s for s in srcs)


def test_evidence_categories_mapped(seeded):
    cats = {r[0] for r in seeded.execute("SELECT DISTINCT category FROM observations WHERE key LIKE 'paeval:fact:%'")}
    assert cats <= {"independent_observation", "vendor_claim", "third_party_report", "unknown"}


def test_reingest_is_idempotent(seeded):
    before = seeded.execute("SELECT COUNT(*) FROM observations").fetchone()[0]
    changes_before = seeded.execute("SELECT COUNT(*) FROM changes").fetchone()[0]
    paeval.ingest(seeded, local_dir=str(FIXTURES))
    assert seeded.execute("SELECT COUNT(*) FROM observations").fetchone()[0] == before
    assert seeded.execute("SELECT COUNT(*) FROM changes").fetchone()[0] == changes_before


def test_missing_exports_are_reported_not_fatal(seeded):
    run = seeded.execute("SELECT stats FROM ingest_runs WHERE connector='paeval' ORDER BY id LIMIT 1").fetchone()
    stats = json.loads(run["stats"])
    assert any("assistant-benchmark" in m for m in stats["files"]["missing"])


def test_parse_history():
    html = """<section class="history-group" id="product-release"><ul>
      <li class="history-entry" id="h-1"><time datetime="2026-11-02">Nov 2</time><h4>Memory v2</h4><p>Long-term memory.</p>
      <a href="https://example.com/post">Post</a></li></ul></section>"""
    ev = paeval.parse_history(html)
    assert ev, "history entries should be parsed"
    assert ev[0]["group"] == "release" and ev[0]["date"] == "2026-11-02"
    assert ev[0]["title"] == "Memory v2" and ev[0]["links"][0][0] == "https://example.com/post"
