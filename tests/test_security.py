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


@pytest.mark.parametrize("origin", ["https://reelrecreator.vercel.app", "https://cutlikethis.vercel.app", "https://reelforge-hq.vercel.app",
                                    "https://reelforge-mu-bice.vercel.app"])
def test_the_old_web_addresses_are_not_trusted(app, origin):
    """They were given up: anyone could own them now."""
    assert not security.origin_allowed(origin)
    assert TestClient(app).get("/api/jobs", headers={"Origin": origin}).status_code == 403

@pytest.mark.parametrize("link", ["http://localhost/x", "http://localhost./x", "http://127.0.0.1:8765/api", "http://2130706433/", "http://0x7f.0.0.1/", "http://[::1]:8765/",
                                  "http://192.168.1.1/x", "http://printer.local/x", "http://router/x", "http://[abc", "file:///c:/x", "ftp://a.example/x"])
def test_links_to_this_computer_or_the_home_network_are_refused(link):
    from reelforge import fetch
    from reelforge.errors import ReelForgeError

    with pytest.raises(ReelForgeError):
        fetch.check_link(link)


@pytest.mark.parametrize("ip,home", [("127.0.0.1", True), ("10.1.2.3", True), ("::1", True), ("::ffff:192.168.0.4", True), ("93.184.216.34", False)])
def test_a_name_that_leads_home_is_not_downloaded(monkeypatch, tmp_path, ip, home):
    from reelforge import fetch
    from reelforge.errors import ReelForgeError

    monkeypatch.setattr(fetch.socket, "getaddrinfo", lambda *a, **k: [(0, 0, 0, "", (ip, 0))])
    assert fetch.at_home("reels.example.com") is home
    if home:
        with pytest.raises(ReelForgeError, match="Only links"):
            fetch.download("https://reels.example.com/1", tmp_path)


def test_other_websites_cannot_show_or_load_anything(app):
    c = TestClient(app)
    assert c.get("/api/jobs", headers={"Sec-Fetch-Site": "cross-site"}).status_code == 403
    r = c.get("/api/jobs", headers={"Sec-Fetch-Site": "same-origin"})
    assert r.status_code == 200 and r.headers["x-frame-options"] == "DENY" and "frame-ancestors 'none'" in r.headers["content-security-policy"]
    assert c.get("/openapi.json").headers["content-type"].startswith("text/html") or c.get("/openapi.json").status_code in (404, 503)


def test_a_broken_request_is_answered_plainly(app):
    r = TestClient(app).post("/api/settings", content=b"{no", headers={"X-ReelForge": "1"})
    assert r.status_code == 400 and r.json()["error"]["message"]


def test_odd_file_names_stay_in_their_folder(app, tmp_path, monkeypatch):
    from reelforge.api import server

    monkeypatch.setenv("REELFORGE_HOME", str(tmp_path / "home"))
    seen = []
    monkeypatch.setattr(server, "check_video_file", lambda p: seen.append(p))
    c = TestClient(app)
    r = c.post("/api/clips", files=[("files", ("../../a:b?.mp4", b"x", "video/mp4"))], headers={"X-ReelForge": "1"})
    assert r.status_code == 200, r.text
    folder = seen[0].parent
    assert [p.name for p in folder.iterdir() if p.is_file()] == [seen[0].name] and ":" not in seen[0].name and (tmp_path / "home") in seen[0].parents


@pytest.mark.parametrize("name", ["..", "C:", "nothing", "."])
def test_only_real_copies_can_be_gone_back_to(tmp_path, monkeypatch, name):
    from reelforge.editor import backups

    monkeypatch.setenv("REELFORGE_HOME", str(tmp_path))
    with pytest.raises(FileNotFoundError):
        backups.restore(name)
