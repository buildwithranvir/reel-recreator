"""The local engine only serves ReelForge's own UIs (see reelforge/api/security.py)."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from reelforge.api import security
from reelforge.api.server import create_app


@pytest.fixture()
def app(tmp_path):
    return create_app(tmp_path / "out", db_path=tmp_path / "jobs.sqlite3", start_worker=False, labels=tmp_path / "l")


def test_local_ui_and_plain_get_allowed(app):
    c = TestClient(app)
    assert c.get("/api/health").status_code == 200
    r = c.get("/api/health", headers={"Origin": "http://127.0.0.1:8765"})
    assert r.status_code == 200 and r.headers["access-control-allow-origin"] == "http://127.0.0.1:8765"


def test_foreign_origin_rejected(app):
    c = TestClient(app)
    r = c.get("/api/jobs", headers={"Origin": "https://evil.example"})
    assert r.status_code == 403 and "access-control-allow-origin" not in r.headers
    r = c.options("/api/jobs", headers={"Origin": "https://evil.example", "Access-Control-Request-Method": "POST"})
    assert r.status_code == 403


def test_post_requires_csrf_header(app):
    c = TestClient(app)
    r = c.post("/api/jobs", data={"path": "x.mp4"})
    assert r.status_code == 403 and "X-ReelForge" in r.json()["error"]["message"]
    r = c.post("/api/jobs", data={"path": ""}, headers={"X-ReelForge": "1"})
    assert r.status_code == 400  # reached the endpoint (validation error)


def test_rebinding_host_rejected(app):
    c = TestClient(app, base_url="http://attacker.example:8765")
    assert c.get("/api/health").status_code == 403


def test_hosted_origin_preflight_with_private_network(app, monkeypatch):
    monkeypatch.setenv("REELFORGE_ALLOWED_ORIGINS", "https://reelforge.example.app")
    c = TestClient(app)
    r = c.options("/api/jobs", headers={"Origin": "https://reelforge.example.app",
                                        "Access-Control-Request-Method": "POST",
                                        "Access-Control-Request-Headers": "x-reelforge",
                                        "Access-Control-Request-Private-Network": "true"})
    assert r.status_code == 204
    assert r.headers["access-control-allow-origin"] == "https://reelforge.example.app"
    assert r.headers["access-control-allow-private-network"] == "true"
    assert "x-reelforge" in r.headers["access-control-allow-headers"]
    r = c.get("/api/health", headers={"Origin": "https://reelforge.example.app"})
    assert r.status_code == 200 and r.headers["access-control-allow-origin"] == "https://reelforge.example.app"


def test_vercel_preview_domains_not_trusted_by_default(app):
    assert not security.origin_allowed("https://reelforge-git-branch-someone.vercel.app")


@pytest.mark.parametrize("origin", ["https://reelrecreator.vercel.app", "https://cutlikethis.vercel.app", "https://reelforge-hq.vercel.app", "https://reelforge-mu-bice.vercel.app"])
def test_production_web_app_trusted(app, origin):
    c = TestClient(app)
    r = c.options("/api/jobs", headers={"Origin": origin, "Access-Control-Request-Method": "POST",
                                        "Access-Control-Request-Private-Network": "true"})
    assert r.status_code == 204 and r.headers["access-control-allow-origin"] == origin
