"""Search, director, opportunities, chat, metrics, evaluation lab: behaviour on seeded fixture data."""
from doddy_os import search
from doddy_os.intel import chat, evallab, metrics, opportunities
from doddy_os.research import director


def test_hybrid_search_finds_seeded_product(seeded):
    name = seeded.execute("SELECT name FROM entities WHERE type='product' AND json_extract(attrs,'$.profiled') LIMIT 1").fetchone()[0]
    hits = search.hybrid(seeded, name, limit=10)
    assert hits and any(name.lower() in (h.get("title") or "").lower() for h in hits)


def test_lexical_search_handles_hostile_query(seeded):
    assert isinstance(search.lexical(seeded, 'memory" OR * NEAR(', limit=5), list)


def test_director_plans_bounded_jobs(seeded):
    out = director.plan(seeded, max_jobs=3)
    assert len(out.get("enqueued", [])) <= 3
    gaps = director.detect_gaps(seeded)
    assert gaps and all(g.get("q") and g.get("area") for g in gaps)


def test_director_reads_complaint_growth_stored_as_real(seeded):
    # clusters.growth is REAL: a growth of 0 comes back as 0.0 (seen live 2026-12-08, it stopped the scheduled plan)
    for label, growth in (("chat · forget", 0.0), ("weekly · allowance", 2.0)):
        seeded.execute("""INSERT INTO clusters(run_at,kind,label,terms,size,products,failure_modes,examples,sources,doddy_relevance,growth,members)
                          VALUES('2999-01-01T00:00:00+00:00','complaint',?,'[]',4,'[]','[]','[]','[]','[]',?,'[]')""", (label, growth))
    why = {g["signal"]: g["why"] for g in director.detect_gaps(seeded)}
    assert why["cluster:chat · forget"].endswith("(growth +0 since previous run)")
    assert why["cluster:weekly · allowance"].endswith("(growth +2 since previous run)")


def test_opportunity_scoring_is_transparent(seeded):
    opportunities.generate(seeded)
    base = opportunities.list_scored(seeded)
    assert base and all("factors" in o for o in base)
    # changing a weight changes scores: scoring is adjustable, not baked in
    w = dict(opportunities.DEFAULT_WEIGHTS)
    k = next(iter(w))
    w[k] = 0.0
    alt = opportunities.list_scored(seeded, w)
    assert [round(o["score"], 6) for o in base] != [round(o["score"], 6) for o in alt] or len(base) == 1


def test_chat_without_model_cites_sources(seeded):
    r = chat.answer(seeded, "What are users complaining about?", use_model=False)
    assert r["mode"] != "model"
    assert isinstance(r["citations"], list)


def test_guarded_proposals_flagged(seeded):
    m = metrics.compute(seeded)
    props = metrics.propose(seeded, m)
    for p in props:
        if p.get("area") in ("permissions", "security", "evaluation_criteria"):
            assert p["guarded"]


def test_evallab_never_fabricates_results(seeded):
    evallab.seed(seeded)
    s = evallab.summary(seeded)
    # no runs recorded yet: no metrics may appear
    for t in s.get("tasks", []):
        assert not t.get("runs")
