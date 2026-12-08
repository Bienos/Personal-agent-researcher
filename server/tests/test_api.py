"""HTTP surface: read endpoints respond, write auth is enforced, guarded proposals need a human."""
import pytest
from fastapi.testclient import TestClient


@pytest.fixture(scope="module")
def client(seeded_path):
    from doddy_os.api import app
    with TestClient(app) as c:
        yield c


READS = ["/api/health", "/api/overview", "/api/products", "/api/capabilities", "/api/market", "/api/evolution",
         "/api/consumer", "/api/feedback", "/api/failures", "/api/library", "/api/benchmarks", "/api/evallab",
         "/api/opportunities", "/api/research/areas", "/api/research/questions", "/api/jobs", "/api/schedules",
         "/api/research/metrics", "/api/taxonomy", "/api/architecture", "/api/topics/memory", "/api/search?q=memory",
         "/api/graph", "/api/bookmarks", "/api/views", "/api/decisions", "/api/predictions", "/api/doddy"]


@pytest.mark.parametrize("path", READS)
def test_read_endpoints(client, path):
    r = client.get(path)
    assert r.status_code == 200, (path, r.text[:300])


def test_product_detail_and_compare(client):
    slug = client.get("/api/products").json()[0]["slug"]
    assert client.get(f"/api/products/{slug}").status_code == 200
    assert client.get("/api/products/does-not-exist").status_code == 404
    assert client.get(f"/api/compare?ids={slug}").json()[0]["id"] == slug


def test_export_csv(client):
    r = client.get("/api/export/products?format=csv")
    assert r.status_code == 200 and "text/csv" in r.headers["content-type"]


def test_chat_returns_citations(client):
    r = client.post("/api/chat", json={"question": "Which products moved fastest?"})
    assert r.status_code == 200 and "citations" in r.json()


def test_write_requires_token_when_configured(client, monkeypatch):
    from doddy_os import api
    monkeypatch.setattr(api, "settings", type("S", (), {**{k: getattr(api.settings, k) for k in api.settings.__dataclass_fields__}, "api_token": "secret"})())
    assert client.post("/api/bookmarks", json={"target_type": "product", "target_id": "x", "label": "x"}).status_code == 401
    ok = client.post("/api/bookmarks", json={"target_type": "product", "target_id": "x", "label": "x"}, headers={"Authorization": "Bearer secret"})
    assert ok.status_code in (200, 201)


def test_guarded_proposal_needs_human_confirmation(client, seeded):
    seeded.execute("""INSERT INTO improvement_proposals(area, proposal, rationale, status, guarded, created_at, updated_at)
                      VALUES('security','tighten','t','proposed',1,'2026-01-01','2026-01-01')""")
    pid = seeded.execute("SELECT MAX(id) FROM improvement_proposals").fetchone()[0]
    r = client.patch(f"/api/research/proposals/{pid}", json={"status": "promoted"})
    assert r.status_code == 409
    r = client.patch(f"/api/research/proposals/{pid}", json={"status": "promoted", "human_confirmed": True})
    assert r.status_code == 200
