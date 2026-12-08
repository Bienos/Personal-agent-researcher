"""Comparison landscapes: cells are filled only from quoted vendor sentences; history is kept; robots.txt is honoured."""
import json

import pytest
from fastapi.testclient import TestClient

from doddy_os.fetch import FetchError
from doddy_os.intel import landscape as L


def cells(*sentences, url="https://vendor.example/"):
    return L.assess([(url, "\n".join(sentences))])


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
              url="https://viktor.example/pricing")
    assert c["lives_in_chat"]["quotes"] == [{"text": "Your AI employee in Slack", "url": "https://viktor.example/pricing"}]
    assert c["describe_to_build"]["stated"]
    assert c["integrations"]["value"] == 9800                       # the catalogue size, not a plan quota
    assert c["entry_price"]["value"] == {"amount": 37.0, "currency": "$", "per": "month"}  # the add-on unit is not a plan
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
    assert c.get("/api/landscapes/agent_builders/changes").status_code == 200
    monkeypatch.setattr(api, "settings", type("S", (), {**{k: getattr(api.settings, k) for k in api.settings.__dataclass_fields__},
                                                         "api_token": "s3cret"})())
    monkeypatch.delenv("DOS_PUBLIC_READ", raising=False)
    assert c.post("/api/landscapes/agent_builders/refresh").status_code == 401
    assert c.post("/api/research/providers/check").status_code == 401  # spends a request on the user's key: token only
    r = c.post("/api/landscapes/agent_builders/refresh", headers={"Authorization": "Bearer s3cret"})
    assert r.status_code == 200 and r.json()["id"]


def test_price_phrasings_seen_live():
    c = cells("The Team plan is $100 a month for 40,000 credits, shared by the whole workspace, not per seat.")
    assert c["entry_price"]["value"] == {"amount": 100.0, "currency": "$", "per": "month"}
    c = cells("Copilot Studio is sold as tenant-wide license which includes packs of 25,000 credits each, priced at $200.00/pack/month.")
    assert c["entry_price"]["value"]["amount"] == 200.0
    assert not cells("Up to $100 in credits.", "viktor.com is valued at $2B, ten months after launch.")["entry_price"]["stated"]
