"""Claim precision review: weekly samples of our extractor's claims, human verdicts, precision per extractor version."""
import json
import uuid

from fastapi.testclient import TestClient

from doddy_os.research import review


def add_claims(conn, n, extractor, start=0, ctype="capability"):
    tag = uuid.uuid4().hex[:8]  # the session database is shared between tests
    for i in range(start, start + n):
        conn.execute("""INSERT INTO claims(claim_hash, text, claim_type, category, source_url, extracted_by, created_at, entity_id)
                        VALUES(?,?,?,?,?,?,?,?)""", (f"h{tag}{extractor}{i}", f"Claim {i}", ctype, "vendor_claim", f"https://v.example/{i}",
                                                     extractor, "2026-12-01T00:00:00+00:00", "product:acme"))


def test_sample_takes_only_our_extractor_once_per_week(seeded):
    add_claims(seeded, 50, "rule:t-sample")
    add_claims(seeded, 20, "paeval:fact")  # PAEval's structured data is not our extraction
    r = review.sample(seeded, 30, "rule:t-sample", "2026-W50")
    assert r["added"] == 30 and r["unsampled_left"] == 20
    assert review.sample(seeded, 30, "rule:t-sample", "2026-W50")["added"] == 0  # idempotent within the week
    assert review.sample(seeded, 35, "rule:t-sample", "2026-W50")["added"] == 5   # tops up to n
    ids = [x[0] for x in seeded.execute("SELECT claim_id FROM claim_reviews WHERE extractor='rule:t-sample'")]
    assert len(ids) == len(set(ids)) == 35
    assert not seeded.execute("""SELECT 1 FROM claim_reviews r JOIN claims c ON c.id=r.claim_id WHERE c.extracted_by LIKE 'paeval%'""").fetchone()
    nxt = review.sample(seeded, 30, "rule:t-sample", "2026-W51")
    assert nxt["added"] == 15  # never re-samples a claim


def test_verdicts_precision_interval_and_gate(seeded):
    ex = "rule:t-gate"
    add_claims(seeded, 40, ex)
    review.sample(seeded, 40, ex, "2026-W50")
    ids = [x[0] for x in seeded.execute("SELECT id FROM claim_reviews WHERE extractor=? ORDER BY id", (ex,))]
    st = review.stats(seeded)["extractors"][ex]
    assert st["gate"] == "insufficient_reviews" and st["precision"] is None and st["claims"] == 40
    for i, rid in enumerate(ids[:29]):
        review.record_verdict(seeded, rid, "correct" if i < 26 else "wrong_type", None, "tester")
    st = review.stats(seeded)["extractors"][ex]
    assert st["reviewed"] == 29 and st["gate"] == "insufficient_reviews"  # 29 < 30
    review.record_verdict(seeded, ids[29], "not_a_claim", "cookie banner", "tester")
    st = review.stats(seeded)["extractors"][ex]
    assert st["precision"] == round(26 / 30, 3) and st["gate"] == "pass"
    lo, hi = st["ci95"]
    assert lo < st["precision"] < hi and 0.69 < lo < 0.71  # Wilson interval for 26/30
    assert st["by_verdict"] == {"correct": 26, "wrong_type": 3, "not_a_claim": 1}
    for rid in ids[:5]:  # a reviewer changes their mind: the latest verdict counts, the old one stays in the audit log
        review.record_verdict(seeded, rid, "wrong_entity", None, "tester2")
    st = review.stats(seeded)["extractors"][ex]
    assert st["correct"] == 21 and st["gate"] == "fail"
    old = [json.loads(r[0]) for r in seeded.execute("SELECT detail FROM audit_log WHERE action='claim_review.verdict' AND target=?",
                                                     (f"claim_reviews:{ids[0]}",))]
    assert [o["new"] for o in old] == ["correct", "wrong_entity"] and old[1]["old"] == "correct"
    # the current extractor failing its gate becomes an (unguarded) improvement proposal
    from doddy_os.intel import metrics
    m = metrics.compute(seeded, persist=False)
    m["current_extractor"] = ex
    props = metrics.propose(seeded, m)
    assert any(p["area"] == "extraction" and ex in p["proposal"] and not p["guarded"] for p in props)


def test_review_items_show_claims_that_changed_or_were_archived(seeded):
    ex = "rule:t-items"
    add_claims(seeded, 3, ex)
    review.sample(seeded, 3, ex, "2026-W50")
    cids = [x[0] for x in seeded.execute("SELECT claim_id FROM claim_reviews WHERE extractor=? ORDER BY id", (ex,))]
    seeded.execute("UPDATE claims SET claim_type='limitation' WHERE id=?", (cids[0],))
    row = seeded.execute("SELECT * FROM claims WHERE id=?", (cids[1],)).fetchone()
    seeded.execute("INSERT INTO claims_archive(id,row,archived_at,reason) VALUES(?,?,?,?)", (cids[1], json.dumps({"text": row["text"]}),
                                                                                           "2026-12-05", "no longer extracted"))
    seeded.execute("DELETE FROM claims WHERE id=?", (cids[1],))
    states = {i["claim_id"]: i["current"]["state"] for i in review.items(seeded, "all", ex)}
    assert states == {cids[0]: "changed", cids[1]: "archived", cids[2]: "unchanged"}


def test_review_api_guards_and_validation(seeded_path, monkeypatch):
    from doddy_os import api, db as dbm
    c = dbm.connect(seeded_path)
    ex = "rule:t-api"
    add_claims(c, 5, ex)
    c.commit()
    t = TestClient(api.app)
    r = t.post("/api/research/claim-reviews/sample", json={"n": 5, "extractor": ex})
    assert r.status_code == 200 and r.json()["added"] == 5
    item = t.get(f"/api/research/claim-reviews?extractor={ex}").json()["items"][0]
    assert item["claim_snapshot"]["text"].startswith("Claim") and item["current"]["state"] == "unchanged"
    assert t.post(f"/api/research/claim-reviews/{item['id']}", json={"verdict": "maybe"}).status_code == 400
    assert t.post("/api/research/claim-reviews/999999", json={"verdict": "correct"}).status_code == 404
    assert t.post(f"/api/research/claim-reviews/{item['id']}", json={"verdict": "correct"}).json()["verdict"] == "correct"
    s = t.get("/api/research/claim-reviews/stats").json()
    assert s["extractors"][ex]["reviewed"] == 1 and s["gate"] == {"min_reviewed": 30, "min_precision": 0.8}
    monkeypatch.setattr(api, "settings", type("S", (), {**{k: getattr(api.settings, k) for k in api.settings.__dataclass_fields__},
                                                         "api_token": "s3cret"})())
    monkeypatch.delenv("DOS_PUBLIC_READ", raising=False)
    assert t.post(f"/api/research/claim-reviews/{item['id']}", json={"verdict": "wrong_type"}).status_code == 401
    assert t.post("/api/research/claim-reviews/sample", json={"n": 5, "extractor": ex}).status_code == 401
