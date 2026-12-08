"""Research engine v2: extraction, verification, contradictions, monitors,
forecasts, consumer clustering, director VOI and the v2 API. Offline: a
deterministic hashed bag-of-words embedder replaces the local model."""
import hashlib
import re
from datetime import datetime, timedelta, timezone

import numpy as np
import pytest

from doddy_os import embed, jobs
from doddy_os.db import dumps, now_iso
from doddy_os.research import extract as X
from doddy_os.research import verify as V
from doddy_os.research.pipeline import CorpusLSH, canonical_url


def _fake_encode(texts):
    out = np.zeros((len(texts), 256), dtype=np.float32)
    for i, t in enumerate(texts):
        for w in re.findall(r"[a-z0-9$]+", t.lower()):
            out[i, int(hashlib.md5(w.encode()).hexdigest(), 16) % 256] += 1.0
        n = np.linalg.norm(out[i])
        if n:
            out[i] /= n
    return out


@pytest.fixture()
def fake_embed(monkeypatch):
    monkeypatch.setattr(embed, "encode", _fake_encode)
    monkeypatch.setattr(embed, "available", lambda: True)
    monkeypatch.setattr(embed, "model", lambda: object())


def _product(conn, slug, name, vendor_url=None):
    from doddy_os.store import upsert_entity
    return upsert_entity(conn, "product", slug, name, {"official_urls": [vendor_url] if vendor_url else []}, origin="test", aliases=[name])


# --------------------------------------------------------------------------- extraction
@pytest.mark.parametrize("text,kind,expected", [
    ("Invoice #1042 · $4,200 · 14 days late", "web_page", None),                       # demo UI copy is not pricing
    ("Lindy costs $49.99 per month for the Pro plan.", "web_page", "pricing"),
    ("Plans start at $20/mo with a free trial.", "news", "pricing"),
    ("What does pricing look like?", "web_page", None),                               # questions assert nothing
    ("The details are on the pricing page.", "web_page", None),                       # navigation copy
    ("It raised $12M in seed funding led by Sequoia.", "news", "funding"),
    ("A zero-day exploit leaked user conversations.", "news", "security_incident"),
    ("It always forgets my preferences after a day.", "news", None),                 # complaints need user voice
    ("It always forgets my preferences after a day.", "user_comment", "complaint"),
    ("I wish my assistant could book appointments for me.", "user_comment", "demand"),
])
def test_classify_precision(text, kind, expected):
    r = X.classify(text, kind)
    assert (r[0] if r else None) == expected


def test_numbers_currency_magnitude_and_period():
    ns = X.numbers("The Pro plan is $20/mo and the company raised $1.5 million.")
    units = {n["unit"]: n["value"] for n in ns}
    assert units.get("$/month") == 20.0
    assert any(n["value"] == 1.5e6 for n in ns)


def test_canonical_url_strips_tracking():
    a = canonical_url("http://www.Example.com/post/?utm_source=x&id=7&fbclid=abc#top")
    assert a == "https://example.com/post?id=7"
    assert canonical_url("https://example.com/post/") == canonical_url("https://example.com/post")


def test_corpus_lsh_flags_near_duplicates(conn):
    body = ("Meta launched Muse, a personal agent that can browse the web, make purchases, connect to apps and remember "
            "preferences. It is rolling out in the United States first, with Brazil and other markets following later this year. ")
    for i, b in enumerate([body * 3, "A completely different article about quantum error correction and superconducting qubits. " * 6]):
        conn.execute("INSERT INTO documents(id,kind,title,body,attrs,origin,first_seen,last_seen) VALUES(?,?,?,?,?,?,?,?)",
                     (f"d{i}", "news", "t", b, "{}", "test", now_iso(), now_iso()))
    CorpusLSH._lsh = None
    lsh = CorpusLSH.get(conn)
    assert "d0" in lsh.query(CorpusLSH.mh("t " + body * 3 + " Updated."))
    assert lsh.query(CorpusLSH.mh("t " + "An unrelated recipe for sourdough bread with rye flour and a long cold proof. " * 5)) == []
    CorpusLSH._lsh = None


def test_primary_attribution_requires_official_domain(conn, fake_embed):
    eid = _product(conn, "acme", "Acme Agent", "https://acme.ai/")
    official = X.official_domains(conn)
    text = "Acme Agent now supports calendar scheduling for all users."
    kw = dict(title="Acme", kind="web_page", published=None, document_id=None, mentions=[eid], official=official)
    vend = X.extract(conn, text=text, url="https://acme.ai/blog/x", **kw)
    app = X.extract(conn, text=text, url="https://apps.apple.com/app/acme", **kw)
    assert vend and vend[0].is_primary and vend[0].category == "vendor_claim"
    assert app and not app[0].is_primary  # app stores publish other people's content


# --------------------------------------------------------------------------- verification
def _claim(conn, text, url, eid, ctype="capability", pol=1, category="third_party_report", primary=False, domain="work", published=None):
    c = X.Claim(text=text, claim_type=ctype, polarity=pol, source_url=url, entity_id=eid, entities=[eid], category=category,
                is_primary=primary, domain=domain, numbers=X.numbers(text), published=published)
    return X.store(conn, [c])[0]


def test_corroboration_needs_independent_domain(conn, fake_embed):
    eid = _product(conn, "acme", "Acme Agent")
    a = _claim(conn, "Acme Agent launched calendar scheduling for every user today", "https://news-one.com/a", eid, "launch")
    b = _claim(conn, "Acme Agent launched calendar scheduling for every user today", "https://news-one.com/b", eid, "launch")
    V.corroborate(conn, [a, b])
    assert conn.execute("SELECT verification FROM claims WHERE id=?", (a,)).fetchone()[0] == "unverified"  # same domain ≠ corroboration
    c = _claim(conn, "Acme Agent launched calendar scheduling for every user on Tuesday", "https://other-news.org/c", eid, "launch")
    V.corroborate(conn, [c])
    assert conn.execute("SELECT verification FROM claims WHERE id=?", (c,)).fetchone()[0] == "corroborated"


def test_price_contradiction_and_supersession(conn, fake_embed):
    eid = _product(conn, "acme", "Acme Agent")
    other = _product(conn, "beta", "Beta Agent")
    a = _claim(conn, "Acme Agent Pro plan costs $20/month", "https://acme.ai/pricing", eid, "pricing", 0, "vendor_claim", True, None, "2026-01-01")
    b = _claim(conn, "Acme Agent Pro plan costs $30/month", "https://news.com/x", eid, "pricing", 0, "third_party_report", False, None, "2026-06-01")
    d = _claim(conn, "Beta Agent Pro plan costs $50/month", "https://news.com/y", other, "pricing", 0)
    r = V.find_contradictions(conn, [a, b, d])
    rows = conn.execute("SELECT claim_a, claim_b, kind FROM contradictions").fetchall()
    assert r["contradictions"] == 1 and len(rows) == 1
    assert {rows[0][0], rows[0][1]} == {a, b}            # never across different products
    assert rows[0][2] == "temporal_supersession"         # 5 months apart: probable price change, not an error


def test_rebuild_preserves_reviewed_contradictions(conn, fake_embed):
    eid = _product(conn, "acme", "Acme Agent")
    a = _claim(conn, "Acme Agent Pro plan costs $20/month", "https://acme.ai/pricing", eid, "pricing", 0)
    b = _claim(conn, "Acme Agent Pro plan costs $30/month", "https://news.com/x", eid, "pricing", 0)
    conn.execute("UPDATE claims SET extracted_by='rule:v3' WHERE id IN (?,?)", (a, b))
    V.find_contradictions(conn, [a, b])
    conn.execute("UPDATE contradictions SET status='resolved', resolution='vendor page is authoritative'")
    X.rebuild(conn)
    r = conn.execute("SELECT status, resolution FROM contradictions").fetchall()
    assert len(r) == 1 and r[0][0] == "resolved"
    assert conn.execute("SELECT COUNT(*) FROM claims WHERE id IN (?,?)", (a, b)).fetchone()[0] == 2


# --------------------------------------------------------------------------- monitors + worker
def test_monitor_backoff_and_auto_disable(conn):
    from doddy_os.research import monitors as M
    M._upsert(conn, "vendor_feed", "acme", "product:acme", {"name": "Acme"})
    mid = "vendor_feed:acme"
    for _ in range(3):
        m = dict(conn.execute("SELECT * FROM monitors WHERE id=?", (mid,)).fetchone())
        M._finish(conn, m, {}, ok=False, error="LookupError: no feed", permanent=True)
    m = conn.execute("SELECT enabled, failures, last_status FROM monitors WHERE id=?", (mid,)).fetchone()
    assert (m[0], m[1], m[2]) == (0, 3, "error")


def test_monitor_success_adapts_interval(conn):
    from doddy_os.research import monitors as M
    M._upsert(conn, "hn_mentions", "acme", "product:acme", {"name": "Acme"})
    m = dict(conn.execute("SELECT * FROM monitors WHERE id='hn_mentions:acme'").fetchone())
    M._finish(conn, m, {}, ok=True, items=10, new=10)
    hi = conn.execute("SELECT interval_s, yield_ema FROM monitors WHERE id='hn_mentions:acme'").fetchone()
    m = dict(conn.execute("SELECT * FROM monitors WHERE id='hn_mentions:acme'").fetchone())
    for _ in range(4):
        M._finish(conn, m, {}, ok=True, items=10, new=0)
        m = dict(conn.execute("SELECT * FROM monitors WHERE id='hn_mentions:acme'").fetchone())
    assert m["yield_ema"] < hi[1] and m["interval_s"] > hi[0]  # low yield → checked less often


def test_tick_monitors_enqueues_once_and_leases(conn):
    from doddy_os.research import monitors as M
    from doddy_os.worker import tick_monitors
    M._upsert(conn, "package", "pypi/x", None, {"registry": "pypi", "name": "x"})
    conn.execute("UPDATE monitors SET next_run='2000-01-01T00:00:00+00:00'")
    first = tick_monitors(conn)
    second = tick_monitors(conn)
    assert len(first) == 1 and second == []
    assert conn.execute("SELECT next_run FROM monitors").fetchone()[0] > now_iso()
    assert conn.execute("SELECT kind FROM jobs WHERE id=?", (first[0],)).fetchone()[0] == "monitor"


def test_monitor_job_handler_unknown_monitor_fails_cleanly(conn):
    from doddy_os.worker import run_one
    jobs.enqueue(conn, "monitor", {"monitor_id": "nope"}, priority=99)
    r = run_one(conn, "t")
    assert r["status"] == "failed"  # permanent: a missing monitor cannot be fixed by retrying


# --------------------------------------------------------------------------- forecasts
def _event(conn, eid, day, url="https://x.test/e"):
    from doddy_os.store import record_observation
    record_observation(conn, eid, f"event:{day}", day, {"title": "release"}, category="confirmed_fact", origin="test",
                       source_urls=[url], as_of=day)


def test_cadence_prediction_generated_and_resolved(conn):
    from doddy_os.intel import forecast
    eid = _product(conn, "acme", "Acme Agent")
    today = datetime.now(timezone.utc).date()
    for d in (60, 45, 30, 15, 5):
        _event(conn, eid, (today - timedelta(days=d)).isoformat())
    made = forecast.generate(conn)
    assert made["cadence"] == 1
    p = conn.execute("SELECT probability, basis, resolution_rule FROM predictions WHERE entity_id=?", (eid,)).fetchone()
    assert 0.05 <= p[0] <= 0.95 and "Gamma-Poisson" in p[1]
    assert forecast.generate(conn)["cadence"] == 0  # idempotent while open
    # backdate the prediction one day: only events dated strictly after the prediction day count
    yday = (today - timedelta(days=1)).isoformat()
    conn.execute("UPDATE predictions SET made_at=?, resolution_rule=json_set(resolution_rule,'$.after',?)", (yday + "T00:00:00+00:00", yday))
    _event(conn, eid, today.isoformat(), "https://x.test/new")
    assert forecast.resolve_due(conn)["correct"] == 1
    acc = forecast.accuracy(conn)["cadence:v2"]
    assert acc["n"] == 1 and acc["small_sample"] is True and 0 <= acc["brier"] <= 1


def test_cadence_skips_sparse_products(conn):
    from doddy_os.intel import forecast
    eid = _product(conn, "rare", "Rare Agent")
    _event(conn, eid, "2026-01-01")
    assert forecast.generate(conn)["cadence"] == 0


# --------------------------------------------------------------------------- consumer voice
def test_complaint_clusters_and_growth(conn, fake_embed):
    eid = _product(conn, "acme", "Acme Agent")
    texts = ["Acme keeps forgetting my preferences every single day", "Acme forgets my preferences every day again",
             "Acme keeps forgetting my preferences each day", "the weekly allowance ran out after two prompts",
             "weekly allowance ran out after two prompts again", "unrelated statement about weather in Warsaw"]
    for i, t in enumerate(texts):
        _claim(conn, t, f"https://news.ycombinator.com/item?id={i}", eid, "complaint", -1, "user_experience")
    from doddy_os.intel import voice
    r1 = voice.analyse(conn)
    assert r1["complaint"]["clusters"] >= 1
    cl = voice.latest(conn, "complaint")
    assert all(c["size"] >= 2 for c in cl) and cl[0]["examples"][0]["url"].startswith("https://")
    _claim(conn, "Acme forgets my preferences every day, so annoying", "https://news.ycombinator.com/item?id=99", eid, "complaint", -1, "user_experience")
    voice.analyse(conn)
    grown = [c for c in voice.latest(conn, "complaint") if c["growth"] is not None]
    assert grown and max(c["growth"] for c in grown) >= 1


# --------------------------------------------------------------------------- director VOI
def test_director_voi_components(conn):
    from doddy_os.research import director
    c = {"q": "x", "area": "reliability", "uncertainty": 0.6, "weight": 1.0, "signal": "s"}
    v0, comp0 = director.voi(conn, c, {})
    v_low, _ = director.voi(conn, c, {"reliability": 0.0})
    v_high, _ = director.voi(conn, c, {"reliability": 1.0})
    assert v_low < v0 < v_high and comp0["yield_factor"] == 1.0
    assert 0 <= v_high <= 1


def test_director_plan_stores_voi(seeded):
    from doddy_os.research import director
    r = director.plan(seeded, max_jobs=2)
    assert "questions_rescored" in r
    q = seeded.execute("SELECT voi, gap_signal FROM research_questions WHERE created_by='director' AND voi IS NOT NULL LIMIT 1").fetchone()
    assert q is not None and '"voi"' in q[1]


# --------------------------------------------------------------------------- API
def test_research_v2_api(seeded_path):
    from fastapi.testclient import TestClient
    from doddy_os.api import app
    c = TestClient(app)
    j = c.get("/api/research/claims?limit=5").json()
    assert {"total", "items", "facets", "note"} <= set(j)
    assert c.get("/api/research/claims?origin=bogus").status_code == 422
    assert c.get("/api/research/claims/999999").status_code == 404
    assert c.get("/api/research/contradictions").status_code == 200
    assert c.patch("/api/research/contradictions/999999", json={"status": "resolved"}).status_code == 404
    assert c.patch("/api/research/contradictions/1", json={"status": "bogus"}).status_code == 422
    m = c.get("/api/monitors").json()
    assert {"items", "summary", "kinds"} <= set(m)
    assert c.patch("/api/monitors/nope", json={"enabled": False}).status_code == 404
    assert c.get("/api/forecasts").status_code == 200
    assert c.get("/api/consumer/clusters").status_code == 200
    assert c.get("/api/research/providers").status_code == 200
    assert c.get("/api/metric-series").status_code == 200
    assert c.get("/api/research/questions/999999").status_code == 404


def test_user_voice_claims_need_a_named_product(conn, fake_embed):
    eid = _product(conn, "acme", "Acme Agent")
    other = _product(conn, "beta", "Beta Agent")
    text = "Acme Agent was mentioned once. Separately, it now lets you connect Gmail. I can now see why people avoid this."
    kw = dict(title="Show HN: a Roku remote", kind="discussion", published=None, document_id=None, mentions=[eid, other], subject_id=eid)
    cl = X.extract(conn, text=text, url="https://news.ycombinator.com/item?id=1", **kw)
    assert all(c.entity_id is None or c.entity_id in c.entities for c in cl)       # no inheritance from a passing mention
    assert not any(c.text.startswith("I can now") for c in cl)                     # first person is not a capability
    titled = X.extract(conn, text="It now lets you connect Gmail and Slack.", url="https://news.ycombinator.com/item?id=2",
                       **{**kw, "title": "Acme Agent adds connectors"})
    assert titled and titled[0].entity_id == eid                                   # thread about the subject: inherit
