"""API layer with the worker stopped (no models): job CRUD, errors, review/corrections/regenerate."""

from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient

from reelforge.api.server import create_app
from reelforge.paths import OutputLayout
from reelforge.timeline.builder import build_timeline

from test_timeline_writers import analysis  # noqa: F401  (fixture)


def tiny_video(dst):
    from reelforge.ffmpeg import ffmpeg

    ffmpeg(["-f", "lavfi", "-i", "testsrc2=size=64x64:rate=10", "-t", "1", "-pix_fmt", "yuv420p", str(dst)],
           what="tiny test video")


@pytest.fixture()
def client(tmp_path):
    app = create_app(tmp_path / "out", db_path=tmp_path / "jobs.sqlite3", start_worker=False,
                     labels=tmp_path / "labels")
    with TestClient(app, headers={"X-ReelForge": "1"}) as c:
        yield c, app


def test_health(client):
    c, _ = client
    r = c.get("/api/health").json()
    assert r["device"]["kind"] in ("cuda", "mps", "cpu")
    assert [s["key"] for s in r["stages"]][0] == "import"
    assert "browsers" not in r


def test_create_requires_input(client):
    c, _ = client
    r = c.post("/api/jobs", data={"path": ""})
    assert r.status_code == 400
    assert r.json()["error"]["fix"]


def test_create_rejects_missing_or_non_video(client, tmp_path):
    c, _ = client
    r = c.post("/api/jobs", data={"path": str(tmp_path / "nope.mp4")})
    assert r.status_code == 400 and "not found" in r.json()["error"]["message"].lower()
    bad = tmp_path / "notes.mp4"
    bad.write_text("not a video")
    r = c.post("/api/jobs", data={"path": str(bad)})
    assert r.status_code == 400 and r.json()["error"]["fix"]


def test_job_lifecycle(client, tmp_path):
    c, app = client
    vid = tmp_path / "x.mp4"
    tiny_video(vid)
    r = c.post("/api/jobs", data={"path": f'"{vid}"', "mode": "fast"})  # quotes from "Copy as path" are stripped
    jid = r.json()["id"]
    jobs = c.get("/api/jobs").json()
    assert jobs[0]["id"] == jid and jobs[0]["status"] == "queued"
    assert c.post(f"/api/jobs/{jid}/cancel").json()["ok"]
    assert c.get(f"/api/jobs/{jid}").json()["status"] == "cancelled"
    assert c.delete(f"/api/jobs/{jid}").json()["ok"]
    assert c.get(f"/api/jobs/{jid}").status_code == 404


def test_review_and_regenerate(client, analysis, tmp_path):  # noqa: F811
    c, app = client
    store = app.state.store
    lay = OutputLayout(tmp_path / "out" / "test").ensure()
    for name, obj in (("probe", analysis.probe), ("cuts", analysis.cuts), ("transitions", analysis.transitions),
                      ("stems", analysis.stems), ("beats", analysis.beats), ("ocr", analysis.ocr),
                      ("transcript", analysis.transcript)):
        (lay.analysis / f"{name}.json").write_text(obj.model_dump_json(), encoding="utf-8")
    (lay.analysis / "run.json").write_text(json.dumps({"reel_id": "test", "source": "x", "source_path":
                                                       analysis.source_path, "mode": "fast"}), encoding="utf-8")
    (lay.analysis / "timeline.json").write_text(build_timeline(analysis).model_dump_json(), encoding="utf-8")
    jid = store.create("x", {"mode": "fast", "out_root": str(tmp_path / "out")})
    store.update(jid, status="done", out_dir=str(lay.root), reel_id="test")

    rv = c.get(f"/api/jobs/{jid}/review").json()
    assert len(rv["cuts"]["boundaries"]) == 4 and rv["corrections"]["removed_cuts"] == []
    corr = rv["corrections"]
    corr["removed_cuts"] = [60]
    corr["caption_edits"] = [{"id": "ocr000", "text": "EDITED"}]
    assert c.put(f"/api/jobs/{jid}/corrections", json=corr).json()["ok"]
    r = c.post(f"/api/jobs/{jid}/regenerate").json()
    assert r["ok"]
    srt = (lay.exports / "captions.srt").read_text(encoding="utf-8")
    assert "EDITED" in srt
    tl = json.loads((lay.analysis / "timeline.json").read_text(encoding="utf-8"))
    assert [c["start"] for c in tl["video_tracks"][0]["clips"]] == [0, 150, 240]
    assert c.get(f"/api/jobs/{jid}/file/premiere_xml").status_code == 200
    assert c.get(f"/api/jobs/{jid}/file/nope").status_code == 404
