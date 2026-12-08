"""Comparison landscapes: cells are filled only from quoted vendor sentences; history is kept; robots.txt is honoured."""
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from doddy_os.fetch import FetchError
from doddy_os.intel import landscape as L


def cells(*sentences, url="https://vendor.example/", company=None):
    return L.assess([(url, "\n".join(sentences))], company)


def stated(c):
    return {d for d, cell in c.items() if cell["stated"]}


# --- precision: the false positives seen on live vendor pages stay out ------------------------------------------

def test_negations_and_near_misses_are_not_capabilities():
    c = cells("No workflow editor, no code.",                                   # denies a visual editor
              "Viktor does not train any external AI models on your data.",     # not model choice
              "Build agents with 20+ frontier and open-source models from OpenAI, Anthropic, Google.",  # open-source *models*
              "Programmatic usage rate $0.01 / credit",                         # not a free plan
              "Most AI tools can retrieve a message from Slack.",               # an integration, not living in Slack
              "Every agent is now available in the EU.",                        # "is now available" is not a rename
              "Smart tags you describe in plain English stay applied.")         # describing tags, not building
    assert not c["visual_builder"]["stated"]
    assert not c["self_host_open"]["stated"]
    assert not c["free_start"]["stated"]
    assert not c["lives_in_chat"]["stated"]
    assert not c["lifecycle"]["stated"]
    assert not c["describe_to_build"]["stated"]
    assert c["model_choice"]["stated"] and "20+ frontier" in c["model_choice"]["quotes"][0]["text"]


def test_positive_statements_are_quoted_with_their_url():
    c = cells("Your AI employee in Slack", "Anything you can describe, Viktor can code and execute.",
              "Works across 9,800+ tools", "Up to 3 apps on Free", "Pro $37 / month",
              "Each quantity unit is $5 per month and includes 2,000 monthly credits for heavy usage of the platform.",
              "MindStudio is now Remy", "Free and open source, with no subscription.", "SOC 2 Type II",
              url="https://viktor.example/pricing", company={"slug": "remy", "name": "Remy (formerly MindStudio)", "maker": "MindStudio"})
    assert c["lives_in_chat"]["quotes"] == [{"text": "Your AI employee in Slack", "url": "https://viktor.example/pricing"}]
    assert c["describe_to_build"]["stated"]
    assert c["integrations"]["value"] == 9800 and c["integrations"]["as_written"] == "9,800+"  # the catalogue, not a plan quota
    assert c["entry_price"]["value"] == {"amount": 37.0, "currency": "$", "per": "month", "text": "$37 / month"}  # not the add-on unit
    assert c["lifecycle"]["stated"] and c["self_host_open"]["stated"] and c["compliance"]["stated"]
    assert not c["memory"]["stated"] and c["memory"]["quotes"] == []


def test_testimonials_fill_a_cell_only_as_a_labelled_fallback():
    c = cells("“It runs my reports on a schedule every Friday.”", "Free forever")
    assert c["triggers"]["stated"] and c["triggers"]["testimonial_only"]
    assert c["triggers"]["quotes"][0]["testimonial"] is True
    c2 = cells("“It runs my reports on a schedule.”", "Agents run on a schedule or on webhooks.")
    assert not c2["triggers"]["testimonial_only"] and "testimonial" not in c2["triggers"]["quotes"][0]


# --- refresh: observations with history, robots honoured, failures keep the past -------------------------------

@pytest.fixture()
def fake_web(tmp_path, monkeypatch):
    seed = {"landscape": "agent_builders", "title": "t", "selection": "s", "discovered_via": ["https://list.example/"],
            "companies": [
                {"slug": "acme", "name": "Acme Agents", "maker": "Acme", "kind": "k",
                 "pages": ["https://acme.example/", "https://acme.example/pricing", "https://acme.example/private"]},
                {"slug": "gone", "name": "Gone Co", "maker": "Gone", "kind": "k", "pages": ["https://gone.example/"]},
            ]}
    f = tmp_path / "seed.json"
    f.write_text(json.dumps(seed))
    monkeypatch.setitem(L.SEEDS, "agent_builders", f)
    web = {
        "https://acme.example/robots.txt": "User-agent: *\nDisallow: /private\n",
        "https://acme.example/": "<html><body><p>Your AI employee in Slack. It remembers your preferences.</p></body></html>",
        "https://acme.example/pricing": "<html><body><p>Pro $30/month</p></body></html>",
        "https://acme.example/private": "<html><body><p>Self-host it on your own server.</p></body></html>",
    }
    fetched = []

    class R:
        def __init__(self, t):
            self.text = t

    def fake_fetch(conn, url, **kw):
        fetched.append(url)
        if url not in web:
            raise FetchError(f"HTTP 404 for {url}")
        return R(web[url])

    monkeypatch.setattr(L, "fetch", fake_fetch)
    monkeypatch.setattr(L, "page_text", lambda body, url: body.replace("<html><body><p>", "").replace("</p></body></html>", ""))
    monkeypatch.setattr(L, "FOUND_VIA_MIN_CHARS", 20)  # the fake pages are tiny; test_a_thin_found_via_page_is_not_read checks it
    return web, fetched


def test_refresh_records_quoted_observations_and_honours_robots(conn, fake_web):
    web, fetched = fake_web
    s = L.refresh(conn)
    assert "https://acme.example/private" not in fetched and s["robots_disallowed"] == 1
    assert s["skipped_no_pages"] == ["gone"]  # nothing could be read: nothing is recorded as "not stated"
    m = L.matrix(conn)
    acme = next(c for c in m["companies"] if c["slug"] == "acme")
    assert acme["id"] == "platform:acme" and acme["cells"]["lives_in_chat"]["category"] == "vendor_claim"
    assert acme["cells"]["entry_price"]["value"]["amount"] == 30.0
    assert acme["cells"]["self_host_open"] == {**acme["cells"]["self_host_open"], "stated": False, "category": "unknown"}
    assert {p["status"] for p in acme["coverage"]} == {"ok", "robots_disallowed"}
    gone = next(c for c in m["companies"] if c["slug"] == "gone")
    assert gone["cells"] == {} and gone["stated"] == 0
    # platforms are not PAEval products: product counts and the director's product gaps are unaffected
    assert conn.execute("SELECT type FROM entities WHERE id='platform:acme'").fetchone()[0] == "platform"


def test_a_vendor_change_closes_the_old_row_and_is_logged(conn, fake_web):
    web, _ = fake_web
    L.refresh(conn)
    again = L.refresh(conn)
    assert again["changed"] == 0 and again["added"] == 0  # same pages, nothing rewritten
    web["https://acme.example/pricing"] = "<html><body><p>Pro $45/month</p></body></html>"
    web["https://acme.example/"] = web["https://acme.example/"].replace("</p>", " Acme Agents is now Nova.</p>")
    third = L.refresh(conn)
    assert third["changed"] >= 2
    rows = conn.execute("""SELECT value, valid_to FROM observations WHERE entity_id='platform:acme' AND key='agent_builders:entry_price'
                           ORDER BY id""").fetchall()
    assert len(rows) == 2 and rows[0]["valid_to"] and not rows[1]["valid_to"]  # history kept, never overwritten
    ch = L.changes(conn)
    keys = {c["key"] for c in ch}
    assert {"agent_builders:entry_price", "agent_builders:lifecycle"} <= keys and "agent_builders:_coverage" not in keys
    life = next(c for c in ch if c["key"] == "agent_builders:lifecycle")
    assert life["significance"] >= 0.7


def test_failed_fetch_keeps_previous_observations(conn, fake_web, monkeypatch):
    L.refresh(conn)
    before = L.matrix(conn)

    def down(conn_, url, **kw):
        raise FetchError("offline")

    monkeypatch.setattr(L, "fetch", down)
    s = L.refresh(conn)
    assert "acme" in s["skipped_no_pages"]
    after = L.matrix(conn)
    assert [c["cells"] for c in after["companies"]] == [c["cells"] for c in before["companies"]]


def test_landscape_api_reads_and_guards_refresh(seeded_path, monkeypatch):
    from doddy_os import api
    c = TestClient(api.app)
    m = c.get("/api/landscapes/agent_builders").json()
    assert {d["id"] for d in m["dimensions"]} >= {"describe_to_build", "lives_in_chat", "entry_price", "lifecycle"}
    assert any(co["slug"] == "viktor" for co in m["companies"]) and "not mean the product lacks it" in m["note"]
    assert c.get("/api/landscapes/nope").status_code == 404
    assert c.get("/api/landscapes/agent_builders/changes").json()["kinds"] == ["vendor_change"]
    assert c.get("/api/landscapes/agent_builders/changes?kinds=first_recorded,reassessed").status_code == 200
    assert c.get("/api/landscapes/agent_builders/changes?kinds=bogus").status_code == 400
    monkeypatch.setattr(api, "settings", type("S", (), {**{k: getattr(api.settings, k) for k in api.settings.__dataclass_fields__},
                                                         "api_token": "s3cret"})())
    monkeypatch.delenv("DOS_PUBLIC_READ", raising=False)
    assert c.post("/api/landscapes/agent_builders/refresh").status_code == 401
    assert c.post("/api/research/providers/check").status_code == 401  # spends a request on the user's key: token only
    r = c.post("/api/landscapes/agent_builders/refresh", headers={"Authorization": "Bearer s3cret"})
    assert r.status_code == 200 and r.json()["id"]


def test_price_phrasings_seen_live():
    c = cells("The Team plan is $100 a month for 40,000 credits, shared by the whole workspace, not per seat.")
    assert c["entry_price"]["value"] == {"amount": 100.0, "currency": "$", "per": "month", "text": "$100 a month"}
    c = cells("Copilot Studio is sold as tenant-wide license which includes packs of 25,000 credits each, priced at $200.00/pack/month.")
    assert c["entry_price"]["value"] == {"amount": 200.0, "currency": "$", "per": "pack/month", "text": "$200.00/pack/month"}  # a pack, not a plan
    assert not cells("Up to $100 in credits.", "viktor.com is valued at $2B, ten months after launch.")["entry_price"]["stated"]


# --- audit probes: each sentence below filled a cell before the guards were added --------------------------------

def test_questions_negations_contrasts_and_hedges_are_not_statements():
    c = cells("Do you offer a free trial?", "Can I self-host Viktor?", "No drag-and-drop builders, no workflows to maintain.",
              "No self-hosting required.", "Unlike Zapier's drag-and-drop builder, Tasklet just works.", "We are not HIPAA compliant today.",
              "Use the browser extension to capture pages.", "Recurring billing is handled by Stripe.", "Each sandbox has 4 GB of memory.",
              "Your agents in your teams stay in sync.", "Company knowledge lives in Slack, Notion and Drive.",
              "Connect your on-premises data gateway.", "Sync issues from your self-hosted GitLab.", "Built on open-source agent frameworks.",
              "ShellBench expands to 19 models.", "We compared OpenAI and Anthropic models in our benchmark.",
              "Digital Wallet will be automatically provided for free for any customers.", "$0 setup fees on Enterprise.")
    assert stated(c) == set(), stated(c)
    c = cells("MCP support is coming soon.", "Viktor's SOC 2 Type II audit is in progress.", "SOC 2 Type II audit in progressGDPR aligned")
    assert not c["mcp"]["stated"] and c["mcp"]["pending_only"] and c["mcp"]["pending"][0]["text"] == "MCP support is coming soon."
    assert not c["compliance"]["stated"] and c["compliance"]["pending_only"] and len(c["compliance"]["pending"]) == 2
    c = cells("SOC 2 Type 1", "Our SOC 2 Type II audit is in progress.")
    assert c["compliance"]["stated"] and not c["compliance"]["pending_only"] and c["compliance"]["pending"]  # held, plus one in progress
    # no-code is not a negation
    assert cells("Build agents without code using a drag-and-drop canvas.")["visual_builder"]["stated"]


def test_lifecycle_needs_this_product_as_its_subject():
    gum = {"slug": "gumloop", "name": "Gumloop", "maker": "Gumloop"}
    for s in ["Gumloop is now SOC 2 Type II compliant.", "Gumloop is now Available on AWS Marketplace.", "Agent mode is now GA.",
              "This offer will no longer be available after December 31.", "Node 18 reached end of life.", "Plans sunset at renewal.",
              "Winding down after a long day? Let the agent do it.", "Pocket is shutting down: export your saves with Gumloop."]:
        assert not cells(s, company=gum)["lifecycle"]["stated"], s
    assert cells("Gumloop has shut down.", company=gum)["lifecycle"]["stated"]
    oai = {"slug": "openai-agent-builder", "name": "OpenAI Agent Builder (AgentKit)", "maker": "OpenAI"}
    assert cells("Update on June 3, 2026: OpenAI is winding down the Agent Builder and Evals products.", company=oai)["lifecycle"]["stated"]
    assert not cells("OpenAI is winding down the legacy Assistants API.", company=oai)["lifecycle"]["stated"]  # maker, other product
    assert not cells("MindStudio is now Remy")["lifecycle"]["stated"]  # without knowing whose page it is, a rename is not attributed


def test_prices_and_counts_are_plan_prices_and_integration_catalogues():
    for s in ["Save $10/month with annual billing.", "Additional seats $5 per user", "Top up credits for your team at $5/month."]:
        assert not cells(s)["entry_price"]["stated"], s
    c = cells("Plans from €19/month or $20/month.")
    assert c["entry_price"]["value"]["text"] == "$20/month"  # compared only within a currency; never € against $
    c = cells("Pro $49/month, billed annually $39/month")
    assert c["entry_price"]["value"]["amount"] == 39.0 and "billed annually" in c["entry_price"]["quotes"][0]["text"]
    c = cells("Team $30 per user per month", "Pro $45/month")
    assert c["entry_price"]["value"]["text"] == "$45/month"  # a monthly plan is not compared with a per-user price
    for s in ["Over 200,000 apps built on MindStudio.", "Users created 12,000 apps last year.", "Up to 10 apps on Pro.", "Top 10 tools for sales teams."]:
        assert not cells(s)["integrations"]["stated"], s
    assert cells("Connect 1,500+ apps in a click.")["integrations"]["as_written"] == "1,500+"


def test_a_testimonials_closing_sentence_is_not_a_vendor_claim():
    c = cells('"I love this. Memory is amazing, context persists 24/7."', "Memory is amazing, context persists 24/7.\"")
    assert c["memory"]["stated"] and c["memory"]["testimonial_only"]
    assert all(q["testimonial"] for q in c["memory"]["quotes"])
    assert not cells('Click "Create agent" to start.')["memory"]["stated"]


def test_partial_failure_keeps_cells_from_the_unread_page(conn, fake_web):
    web, _ = fake_web
    L.refresh(conn)
    del web["https://acme.example/pricing"]  # the pricing page fails this time
    s = L.refresh(conn)
    assert s["kept_page_failed"] >= 1 and s["changed"] == 0
    m = L.matrix(conn)
    acme = next(c for c in m["companies"] if c["slug"] == "acme")
    assert acme["cells"]["entry_price"]["stated"] and acme["cells"]["entry_price"]["value"]["amount"] == 30.0
    assert {p["status"] for p in acme["coverage"]} == {"ok", "error", "robots_disallowed"}  # the failure is visible
    assert acme["changes"] == 0  # a coverage update is not a vendor change
    assert acme["read_at"] and m["last_read"]


def test_total_failure_is_recorded_in_coverage_but_keeps_cells(conn, fake_web, monkeypatch):
    L.refresh(conn)

    def down(conn_, url, **kw):
        raise FetchError("HTTP 503 for " + url)  # robots.txt unreachable as well: nothing may be crawled

    monkeypatch.setattr(L, "fetch", down)
    s = L.refresh(conn)
    assert s["robots_unavailable"] >= 1 and "acme" in s["skipped_no_pages"]
    acme = next(c for c in L.matrix(conn)["companies"] if c["slug"] == "acme")
    assert {p["status"] for p in acme["coverage"]} == {"robots_unavailable"} and acme["cells"]["entry_price"]["stated"]


def test_first_reads_and_method_changes_are_not_vendor_changes(conn, fake_web, monkeypatch):
    from doddy_os.db import rows
    L.refresh(conn)
    first = rows(conn.execute("SELECT change_type, significance, origin FROM changes WHERE key LIKE 'agent_builders:%'"))
    assert first and all(r["change_type"] == "added" and r["significance"] <= 0.1 for r in first)
    assert L.changes(conn) == [] and L.changes(conn, kinds=("first_recorded",))
    from doddy_os.intel.landscape import NOT_A_MARKET_CHANGE_SQL
    assert conn.execute(f"SELECT COUNT(*) FROM changes c WHERE c.key LIKE 'agent_builders:%' AND {NOT_A_MARKET_CHANGE_SQL}").fetchone()[0] == 0
    monkeypatch.setattr(L, "METHOD", "landscape:test-next")  # a new extractor version re-reads the same pages
    web, _ = fake_web
    web["https://acme.example/pricing"] = "<html><body><p>Pro $35/month</p></body></html>"
    s = L.refresh(conn)
    assert s["reassessed"] >= 1
    ch = L.changes(conn, kinds=("reassessed",))
    assert any(c["key"] == "agent_builders:entry_price" for c in ch) and L.changes(conn) == []


def test_offsite_redirects_and_missing_products_are_handled(conn, fake_web, monkeypatch):
    web, _ = fake_web
    real = L.fetch

    def redirecting(conn_, url, **kw):
        r = real(conn_, url, **kw)
        if url == "https://acme.example/pricing":
            r.final_url = "https://parked-domains.example/sale"
        return r

    monkeypatch.setattr(L, "fetch", redirecting)
    L.refresh(conn)
    acme = next(c for c in L.matrix(conn)["companies"] if c["slug"] == "acme")
    assert not acme["cells"]["entry_price"]["stated"]  # nothing is quoted from another site under the vendor's URL
    assert {"url": "https://acme.example/pricing", "status": "offsite_redirect", "detail": "https://parked-domains.example/sale"} in acme["coverage"]
    # a seed entity_id that is not in the store falls back to a platform entity (never a new PAEval product)
    assert L.entity_id({"slug": "x", "entity_id": "product:not-there"}, conn) == "platform:x"


def test_a_value_that_flips_back_is_labelled_as_varying_not_as_another_change(conn, fake_web):
    web, _ = fake_web
    L.refresh(conn)  # $30
    web["https://acme.example/pricing"] = "<html><body><p>Pro $45/month</p></body></html>"
    assert L.refresh(conn)["changed"] == 1  # first flip: a vendor change (nothing to compare with yet)
    web["https://acme.example/pricing"] = "<html><body><p>Pro $30/month</p></body></html>"
    s = L.refresh(conn)
    assert s["alternating"] == 1  # back to a value shown recently: an A/B test or page variant, not news
    keys = lambda kinds: [c["key"] for c in L.changes(conn, kinds=kinds)]  # noqa: E731
    assert keys(("vendor_change",)) == ["agent_builders:entry_price"] and keys(("alternating",)) == ["agent_builders:entry_price"]
    cell = next(c for c in L.matrix(conn)["companies"] if c["slug"] == "acme")["cells"]["entry_price"]
    assert sorted(v["value"]["amount"] for v in cell["variants"]) == [30.0, 45.0]
    from doddy_os.intel.landscape import NOT_A_MARKET_CHANGE_SQL
    n = conn.execute(f"SELECT COUNT(*) FROM changes c WHERE c.origin='landscape:alternating' AND {NOT_A_MARKET_CHANGE_SQL}").fetchone()[0]
    assert n == 0  # alternation stays out of the global feed and the briefing


def test_new_wording_for_the_same_assessment_is_reworded_not_a_vendor_change(conn, fake_web):
    web, _ = fake_web
    L.refresh(conn)
    web["https://acme.example/"] = "<html><body><p>Your AI employee in Slack. It remembers what you like.</p></body></html>"
    s = L.refresh(conn)
    assert s["reworded"] >= 1 and s["changed"] == s["reworded"]  # the memory cell is still stated: only the quote changed
    assert L.changes(conn) == []                                  # no vendor change
    assert "agent_builders:memory" in [c["key"] for c in L.changes(conn, kinds=("reworded",))]
    from doddy_os.intel.landscape import NOT_A_MARKET_CHANGE_SQL
    assert conn.execute(f"SELECT COUNT(*) FROM changes c WHERE c.origin='landscape:reworded' AND {NOT_A_MARKET_CHANGE_SQL}").fetchone()[0] == 0
    mem = next(c for c in L.matrix(conn)["companies"] if c["slug"] == "acme")["cells"]["memory"]
    assert mem["stated"] and "what you like" in mem["quotes"][0]["text"]  # the store keeps the latest wording


def test_browser_tab_state_is_not_agent_memory():
    # seen live on docs.gumloop.com (2026-12-08): the browser extension keeps tabs, which says nothing about the agent's memory
    assert "memory" not in stated(cells("Gumloop remembers your open tabs for each agent."))
    assert "memory" in stated(cells("Your agent remembers your preferences across conversations."))


def test_a_rule_change_re_assesses_only_that_dimension(conn, fake_web, monkeypatch):
    import re as _re
    L.refresh(conn)
    # tighten the memory rule (as the 2026-12-08 browser-tabs fix did): its fingerprint changes, the others do not
    monkeypatch.setitem(L.EXCLUDE, "memory", _re.compile(r"\bpreferences\b", _re.I))
    monkeypatch.setitem(L.RULES, "memory", L._rules_fingerprint("memory"))
    s = L.refresh(conn)
    assert s["reassessed"] == 1 and s["changed"] == 1          # only the memory cell, and not as a vendor change
    assert L.changes(conn) == []
    assert [c["key"] for c in L.changes(conn, kinds=("reassessed",))] == ["agent_builders:memory"]


def test_one_provider_named_twice_is_not_model_choice():
    # seen live on cloud.google.com/gemini (2026-12-08): one provider, twice; a model and its maker are one provider too
    assert "model_choice" not in stated(cells(
        "When using Gemini for your business, Gemini is built on Google Cloud's secure-by-design infrastructure.",
        "Teams using Claude, from Anthropic, ship faster."))
    assert "model_choice" in stated(cells("Route each task across Anthropic, OpenAI, and others."))
    assert "model_choice" in stated(cells("Agents run using Gemini or Claude, whichever fits."))
    assert L._rules_fingerprint("model_choice") != L._rules_fingerprint("memory")


def test_a_list_under_a_denying_header_is_not_a_list_of_capabilities():
    # seen live on docs.cloud.google.com (2026-12-08): the certifications listed are the ones the feature does NOT support
    denied = ("Compliance limitations\n"
              "Antigravity in Gemini Enterprise doesn't support the following compliance certifications and security controls:\n"
              "- Access Transparency (AXT)\n"
              "- International Organization for Standardization (ISO) certifications, including ISO 27001 and ISO 42001\n"
              "- Service Organization Control (SOC) 1, SOC 2, and SOC 3\n")
    assert "compliance" not in stated(L.assess([("https://vendor.example/", denied)]))
    # the list ends at the next ordinary line, and a header that does not deny keeps its items
    assert "compliance" in stated(L.assess([("https://vendor.example/", denied + "We are SOC 2 Type II certified.")]))
    held = "Our platform holds these certifications:\n- SOC 2 Type II, audited yearly\n- ISO 27001 certified"
    assert "compliance" in stated(L.assess([("https://vendor.example/", held)]))
    no_card = "Start building, no credit card needed:\n- Free plan with 3 agents included"  # "no" alone does not deny the list
    assert "free_start" in stated(L.assess([("https://vendor.example/", no_card)]))


def test_inclusion_quotes_why_a_company_is_listed_in_its_own_words():
    page = ("Build AI agents that do real work across your apps.\n"
            "Meet your AI employee: it answers in Slack.\n"
            "Hand tickets to your support agents.\n"                    # people, not AI agents
            "You don't need to build AI agents from scratch.\n"          # negated
            "\"We build AI agents for every team now,\" says a customer.\n"  # a testimonial
            "Can you build AI agents without code?")                     # a question
    inc = L.inclusion([("https://vendor.example/", page)])
    assert inc == {"tier": "builds_agents", "words": None,
                   "quotes": [{"text": "Build AI agents that do real work across your apps.", "url": "https://vendor.example/"}]}
    # a product that is itself an AI agent (Viktor-style) is quoted at the lower tier
    assert L.inclusion([("https://v.example/", "Your AI employee in Slack.")])["tier"] == "is_an_agent"
    # nothing on the pages: no quote, never a guess
    assert L.inclusion([("https://x.example/", "Hand tickets to your support agents. Pricing for teams.")]) == {"tier": None, "words": None, "quotes": []}


def test_inclusion_is_stored_with_history_and_never_reported_as_a_market_change(conn, fake_web):
    from doddy_os.intel.landscape import NOT_A_MARKET_CHANGE_SQL
    web, _ = fake_web
    L.refresh(conn)
    acme = next(c for c in L.matrix(conn)["companies"] if c["slug"] == "acme")
    assert acme["inclusion"]["tier"] == "is_an_agent" and acme["inclusion"]["quotes"][0]["url"] == "https://acme.example/"
    web["https://acme.example/"] = web["https://acme.example/"].replace("</p>", " Build AI agents for every team.</p>")
    L.refresh(conn)
    acme = next(c for c in L.matrix(conn)["companies"] if c["slug"] == "acme")
    assert acme["inclusion"]["tier"] == "builds_agents"
    assert conn.execute("SELECT COUNT(*) FROM observations WHERE key='agent_builders:_inclusion' AND entity_id='platform:acme'").fetchone()[0] == 2
    assert "agent_builders:_inclusion" not in {c["key"] for c in L.changes(conn, kinds=L.CHANGE_KINDS)}
    assert acme["changes"] == 0  # the vendor-change count ignores bookkeeping keys
    assert conn.execute(f"SELECT COUNT(*) FROM changes c WHERE c.key LIKE '%:\\_inclusion' ESCAPE '\\' AND {NOT_A_MARKET_CHANGE_SQL}").fetchone()[0] == 0
    assert conn.execute("SELECT COUNT(*) FROM changes c WHERE c.key LIKE '%:\\_inclusion' ESCAPE '\\'").fetchone()[0] >= 1


def test_inclusion_needs_the_product_named_or_a_headline_seen_live():
    # live dry run, 2026-12-08: each of these was a wrong or missed reason before the rule was tightened
    gemini = {"slug": "gemini-enterprise", "name": "Google Gemini Enterprise", "maker": "Google"}
    inc = L.inclusion([("https://g.example/", "Workflow Builder is a platform for creating, managing, and turning on chat agents "
                                              "and workflows in your Gemini Enterprise web app.")], gemini)
    assert inc["tier"] == "builds_agents"  # "creating" counts, not only "create"
    rel = {"slug": "relevance-ai", "name": "Relevance AI", "maker": "Relevance AI"}
    assert L.inclusion([("https://r.example/", "Agent sprawl: every rep has an AI assistant and every team builds agents.\n"
                                               "How Autodesk put AI agents to work in GTM with Daniel Vassilev of Relevance AI, in conversation.")],
                       rel)["quotes"] == []  # a problem statement and a webinar title are not why it is listed
    oai = {"slug": "openai-agent-builder", "name": "OpenAI Agent Builder (AgentKit)", "maker": "OpenAI"}
    inc = L.inclusion([("https://o.example/", "Update: OpenAI is winding down the Agent Builder and Evals products.\n"
                                              "Agent Builder: a visual canvas for creating and versioning multi-agent workflows")], oai)
    assert inc["quotes"][0]["text"].startswith("Agent Builder: a visual canvas")  # a wind-down notice is not a reason
    lindy = {"slug": "lindy", "name": "Lindy", "maker": "Lindy"}
    assert L.inclusion([("https://l.example/", "Lindy is the AI employee that plugs into your tools.")], lindy)["tier"] == "is_an_agent"


def test_inclusion_holds_against_the_evidence_audit_probes():
    # the 2026-12-08 evidence audit: each sentence below was quoted, or labelled more broadly than the page says
    rel = {"slug": "relevance-ai", "name": "Relevance AI", "maker": "Relevance AI"}
    testimonial = "Kieran SnaithSVP of Revenue Operations, Qualified “With Relevance AI our reps build AI agents for every account in minutes.”"
    assert L.inclusion([("https://r.example/", testimonial)], rel)["quotes"] == []          # an attributed customer quote
    assert L._sentences(testimonial)[0][1] is True                                           # and assess() sees it as one too
    acme = {"slug": "acme", "name": "Acme", "maker": "Acme"}
    for s in ("Acme makes your support agents more productive.",                             # agents who are people
              "Acme integrates with your AI assistant of choice.",                           # not the subject of "is an AI ..."
              "Acme replaces your AI assistant with a human concierge."):
        assert L.inclusion([("https://a.example/", s)], acme)["quotes"] == [], s
    other = "Create an AI agent in Zapier and connect it to your CRM."                       # a headline about another company
    assert L.inclusion([("https://a.example/", other)], acme, ["zapier"])["quotes"] == []
    assert L.inclusion([("https://a.example/", other)], acme)["tier"] == "builds_agents"      # without the list, it would count
    # the words shown are the page's own: "AI assistant" is not relabelled "AI agent or AI employee"
    assert L.inclusion([("https://o.example/", "Your own AI assistant, running on your computer.")], acme)["words"] == "AI assistant"
    assert L.inclusion([("https://a.example/", "Acme is the AI employee for your team.")], acme)["words"] == "AI employee"


def test_an_inclusion_rule_change_is_a_reassessment(conn, fake_web, monkeypatch):
    L.refresh(conn)
    monkeypatch.setattr(L, "INCLUSION_RULES", "changed-rule")
    L.refresh(conn)
    o = conn.execute("""SELECT origin FROM changes WHERE entity_id='platform:acme' AND key='agent_builders:_inclusion'
                        AND change_type='changed' ORDER BY id DESC""").fetchone()
    assert o["origin"] == L.ORIGIN_REASSESSED


def test_product_pages_list_only_market_changes(conn, fake_web, monkeypatch):
    from doddy_os.intel import analytics
    seed = json.loads(L.SEEDS["agent_builders"].read_text())
    seed["companies"][0]["entity_id"] = "product:acme-app"
    L.SEEDS["agent_builders"].write_text(json.dumps(seed))
    from doddy_os.store import upsert_entity
    upsert_entity(conn, "product", "acme-app", "Acme App", {}, origin="test")
    L.refresh(conn)
    keys = {c["key"] for c in analytics.product_detail(conn, "product:acme-app")["changes"]}
    assert not any(k.startswith("agent_builders:") for k in keys)  # first reads and bookkeeping are not product changes


def test_names_on_a_found_via_page_are_matched_as_written_and_in_context():
    cos = [{"slug": "dust", "name": "Dust", "maker": "Dust"}, {"slug": "viktor", "name": "Viktor", "maker": "Zeta AI, Inc."},
           {"slug": "gumloop", "name": "Gumloop", "maker": "Gumloop"},
           {"slug": "oab", "name": "OpenAI Agent Builder (AgentKit)", "maker": "OpenAI"},
           {"slug": "cs", "name": "Microsoft Copilot Studio", "maker": "Microsoft"}]
    page = ("# The 9 best AI Agent Builders\n"          # the generic phrase is not OpenAI's product
            "Dust off your old spreadsheets first.\n"   # the ordinary word
            "Viktor Petrov, our editor, tested each one.\n"  # a person's name
            "5. Gumloop\n"                              # a numbered list entry is the name itself
            "Copilot Studio suits teams already on Microsoft 365.")
    found = L.names_on_page(page, cos)
    assert set(found) == {"gumloop", "cs"} and found["cs"]["as_written"] == "Copilot Studio"
    # a bracketed alias that is not a former name is only this product when its maker is in the sentence
    assert set(L.names_on_page("Dust is an AI agent platform for teams. Built with AgentKit.", cos)) == {"dust"}
    assert set(L.names_on_page("OpenAI's AgentKit lets developers build agents.", cos)) == {"oab"}
    # seen live on hostinger.com (2026-12-08): a longer name may be another product, so it is kept as a near miss, not counted
    gem = [{"slug": "gemini-enterprise", "name": "Google Gemini Enterprise", "maker": "Google"}]
    assert L.names_on_page("Gemini Enterprise Agent Platform", gem) == {"gemini-enterprise": {"near_miss": {
        "quote": "Gemini Enterprise Agent Platform", "as_written": "Gemini Enterprise", "longer": "Gemini Enterprise Agent Platform",
        "only_inside": True}}}
    assert set(L.names_on_page("Gemini Enterprise suits Google Workspace teams.", gem)) == {"gemini-enterprise"}


def test_found_via_names_hold_against_the_second_audit_probes():
    cos = json.loads((Path(L.__file__).parents[2] / "seed" / "agent_builders.json").read_text())["companies"]

    def hits(text):
        return {k for k, v in L.names_on_page(text, cos).items() if "quote" in v}

    # another company's product, an ordinary word, an idiom, a person: none is the listed company
    for text in ("Coinbase AgentKit gives AI agents a crypto wallet.",
                 "Inngest's AgentKit lets you build multi-agent networks in TypeScript.",
                 "Dust off your old automation scripts before you migrate.",
                 "The Lindy effect suggests the AI tools that last are the boring ones.",
                 "Viktor, our editor, tested each AI tool for two weeks.",
                 "We asked Remy, a product lead at Acme, which AI agent builder he prefers.",
                 "Remy, an engineer at an AI startup, said so."):
        assert hits(text) == set(), text
    # a generic suffix, a table row, a list entry, a product cue, a rename, the maker's possessive: these are the company
    for text, slug in (("Gumloop Pricing: plans start at $37 per month for AI workflows.", "gumloop"),
                       ("Tasklet Review: an AI agent that runs in the cloud", "tasklet"),
                       ("Tool | Price | Trial\nDust | $29 per user | 14-day trial", "dust"),  # a table row under a tools header
                       ("n8n Cloud starts at $24 per month for workflow automation.", "n8n"),
                       ("Relay.app Pricing", "relay-app"),
                       ("1. Lindy", "lindy"),
                       ("Try Lindy, an AI assistant for email.", "lindy"),
                       ("Slack's parent company already has its own Agentforce product.", "agentforce"),
                       ("Several products later, that partnership has produced Viktor, an AI agent that operates like a virtual coworker.", "viktor"),
                       ("MindStudio is now called Remy.", "remy"),
                       ("OpenAI's Agent Builder is a visual canvas for AI agents.", "openai-agent-builder")):
        assert hits(text) == {slug}, text
    # a longer capitalised name is shown to the analyst as a near miss, never counted
    near = L.names_on_page("Agentforce Agent Builder lets admins create AI agents in Salesforce.", cos)
    assert near == {"agentforce": {"near_miss": {"quote": "Agentforce Agent Builder lets admins create AI agents in Salesforce.",
                                                 "as_written": "Agentforce", "longer": "Agentforce Agent Builder", "only_inside": True}}}
    # "only" is claimed only when every occurrence on the page is inside the longer name
    both = L.names_on_page("Dust Studio lets you build AI agents. We moved our whole team to Dust last year and it stuck.", cos)
    assert both["dust"]["near_miss"]["only_inside"] is False
    # a customer's quoted words are used only when the page's own sentences do not name the company
    page = "“Viktor is the AI agent builder we stuck with.” — a customer\nViktor is an AI coworker that lives in Slack."
    assert L.names_on_page(page, cos)["viktor"]["quote"] == "Viktor is an AI coworker that lives in Slack."


def test_found_via_pages_are_read_and_a_failed_read_keeps_what_they_said(conn, fake_web):
    web, fetched = fake_web
    web["https://list.example/"] = "<html><body><p>The best AI agent builders: Acme Agents leads for small teams.</p></body></html>"
    s = L.refresh(conn)
    assert s["found_via_ok"] == 1
    m = L.matrix(conn)
    acme = next(c for c in m["companies"] if c["slug"] == "acme")
    assert acme["found_via"]["quotes"][0]["url"] == "https://list.example/" and acme["found_via"]["category"] == "independent_observation"
    assert next(c for c in m["companies"] if c["slug"] == "gone")["found_via"]["quotes"] == []
    assert [{k: p[k] for k in ("url", "status", "names")} for p in m["found_via_read"]["pages"]] == [
        {"url": "https://list.example/", "status": "ok", "names": ["acme"]}]
    del web["https://list.example/"]                       # the roundup cannot be read next time
    s = L.refresh(conn)
    assert s["found_via_not_read"] == 1
    m = L.matrix(conn)
    assert next(c for c in m["companies"] if c["slug"] == "acme")["found_via"]["quotes"]  # kept, not forgotten
    assert m["found_via_read"]["pages"][0]["status"] == "error"
    assert "agent_builders:_found_via" not in {c["key"] for c in L.changes(conn, kinds=L.CHANGE_KINDS)}
    n = len(fetched)
    L.refresh(conn, only=["acme"])                         # a partial refresh does not re-read the roundups
    assert "https://list.example/" not in fetched[n:]


def test_found_via_names_hold_against_the_third_audit_probes():
    cos = json.loads((Path(L.__file__).parents[2] / "seed" / "agent_builders.json").read_text())["companies"]

    def hits(text):
        return {k for k, v in L.names_on_page(text, cos).items() if "quote" in v}

    for text in (
        # people with job titles: the product word is only a modifier, or a job title is in the phrase
        "Viktor is a software engineer who builds AI agents.", "Remy is a platform engineer at Stripe working on AI.",
        "Lindy is an automation consultant who reviews AI tools.", "Remy is a freelance writer covering AI tools and SaaS.",
        "We spoke to Remy, a founder whose startup sells AI tools.", "Viktor, a software engineer at an AI startup, tested every tool.",
        "Remy, the platform lead at Acme, picked the AI agent builder.", "Lindy, the agent who handled my insurance claim, uses AI tools.",
        "Dust, the startup founder's dog, sleeps under the desk.",
        # people doing things
        "Remy runs our AI tools review team.", "Viktor helps readers pick AI tools every week.",
        "Lindy offers her take on the best AI agent builders.",
        # other companies' AgentKits that mention OpenAI
        "Inngest released AgentKit, a TypeScript framework for building multi-agent networks with OpenAI models.",
        "AgentKit, the open-source framework from Inngest, supports OpenAI, Anthropic and Gemini models.",
        "The AgentKit framework from Coinbase supports OpenAI models.",
        "Coinbase's open-source AgentKit, a framework for AI agents, works with OpenAI.",
        # bylines, author boxes, team tables
        "Viktor", "Remy.", "Viktor:", "Viktor | Author", "Remy | Head of Product | Acme", "Name | Role\nRemy | Head of Product",
        # another company's product further back, ordinary words, other things
        "Make.com's AI tool Viktor is a platform for agents.", "Dust tools and cleaning apps are part of every AI lab budget.",
        "OpenClaw is an open-source platform game based on Captain Claw.", "Relevance AI matters for search engines.",
        "Jane, formerly Lindy's head of growth, now runs AI at Acme.",
    ):
        assert hits(text) == set(), text
    # a name line counts when the next line describes a product
    assert hits("Viktor\nAn AI coworker that lives in Slack.") == {"viktor"}


def test_a_thin_found_via_page_is_not_read_and_a_dropped_page_takes_its_quotes(conn, fake_web):
    web, _ = fake_web
    pad = " Filler text about software." * 30
    web["https://list.example/"] = "<html><body><p>The best AI agent builders: Acme Agents leads for small teams." + pad + "</p></body></html>"
    L.refresh(conn)
    acme = lambda: next(c for c in L.matrix(conn)["companies"] if c["slug"] == "acme")["found_via"]  # noqa: E731
    assert acme()["quotes"]
    web["https://list.example/"] = "<html><body><p>Please accept cookies to continue reading this page.</p></body></html>"
    s = L.refresh(conn)                                    # under a quarter of the last good read: not read
    assert s["found_via_not_read"] == 1 and L.matrix(conn)["found_via_read"]["pages"][0]["status"] == "thin"
    assert acme()["quotes"] and acme()["category"] == "independent_observation"  # kept, not dropped
    f = L.SEEDS["agent_builders"]
    sd = json.loads(f.read_text())
    sd["discovered_via"] = ["https://other.example/"]       # the analyst replaces the page
    f.write_text(json.dumps(sd))
    web["https://other.example/"] = "<html><body><p>Our notes on automation." + pad + "</p></body></html>"
    L.refresh(conn)
    assert acme()["quotes"] == []                          # the dropped page's quote goes with it
    last = conn.execute("SELECT origin FROM changes WHERE key='agent_builders:_found_via' ORDER BY id DESC LIMIT 1").fetchone()
    assert last["origin"] == L.ORIGIN_REASSESSED           # a new page list is a re-assessment, not a change on a page


def test_a_found_via_page_returning_after_a_rule_change_is_a_reassessment(conn, fake_web, monkeypatch):
    web, _ = fake_web
    f = L.SEEDS["agent_builders"]
    sd = json.loads(f.read_text())
    sd["discovered_via"] = ["https://list.example/", "https://acme.example/blog"]
    f.write_text(json.dumps(sd))
    web["https://list.example/"] = "<html><body><p>The best AI agent builders: Acme Agents leads for small teams.</p></body></html>"
    web["https://acme.example/blog"] = "<html><body><p>Acme Agents is now in beta.</p></body></html>"
    L.refresh(conn)
    first = next(c for c in L.matrix(conn)["companies"] if c["slug"] == "acme")["found_via"]["quotes"][0]["first_read"]
    saved = web.pop("https://list.example/")
    monkeypatch.setattr(L, "FOUND_VIA_RULES", "next-rules")   # the rules change while the page is down
    L.refresh(conn)
    web["https://list.example/"] = saved.replace("leads for small teams", "is the pick for small teams")  # back, reworded
    L.refresh(conn)
    origins = [r["origin"] for r in conn.execute("SELECT origin FROM changes WHERE key='agent_builders:_found_via' AND entity_id=? ORDER BY id",
                                                  (next(c for c in L.matrix(conn)["companies"] if c["slug"] == "acme")["id"],))]
    assert origins[1:] == [L.ORIGIN_REASSESSED, L.ORIGIN_REASSESSED]
    q = next(c for c in L.matrix(conn)["companies"] if c["slug"] == "acme")["found_via"]["quotes"][0]
    assert q["first_read"] == first and "is the pick" in q["text"]  # the page has matched since its first read


def test_found_via_writes_nothing_when_no_page_can_be_read(conn, fake_web):
    s = L.refresh(conn)                                    # the roundup is not on the fake web: it cannot be read
    assert s["found_via_ok"] == 0 and s["found_via_not_read"] == 1
    assert conn.execute("SELECT COUNT(*) FROM observations WHERE key='agent_builders:_found_via'").fetchone()[0] == 0
    m = L.matrix(conn)
    assert all(c["found_via"] is None for c in m["companies"]) and m["found_via_read"]["pages"][0]["status"] == "error"


def test_found_via_history_does_not_churn_when_a_page_fails_and_returns(conn, fake_web):
    web, _ = fake_web
    f = L.SEEDS["agent_builders"]
    sd = json.loads(f.read_text())
    sd["discovered_via"] = ["https://list.example/", "https://acme.example/blog"]
    f.write_text(json.dumps(sd))
    web["https://list.example/"] = "<html><body><p>The best AI agent builders: Acme Agents leads for small teams.</p></body></html>"
    web["https://acme.example/blog"] = "<html><body><p>Acme Agents is now in beta.</p></body></html>"
    L.refresh(conn)
    rows = lambda: conn.execute("SELECT COUNT(*) FROM observations WHERE key='agent_builders:_found_via'").fetchone()[0]  # noqa: E731
    n = rows()
    first = next(c for c in L.matrix(conn)["companies"] if c["slug"] == "acme")["found_via"]["quotes"]
    assert [q["url"] for q in first] == ["https://list.example/", "https://acme.example/blog"]  # the seed's order
    assert [q["own_site"] for q in first] == [False, True] and all(q["current_rules"] and q["first_read"] for q in first)
    saved = web.pop("https://list.example/")              # the first page fails: what it said is kept, in its place
    L.refresh(conn)
    assert rows() == n
    web["https://list.example/"] = saved                  # and comes back unchanged: still no new history row
    L.refresh(conn)
    assert rows() == n
    assert next(c for c in L.matrix(conn)["companies"] if c["slug"] == "acme")["found_via"]["quotes"] == first

