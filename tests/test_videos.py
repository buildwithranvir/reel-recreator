"""Making a video from the page: start, stop, go on, delete; and what a creator's style leads to."""
import threading
import time

import pytest

from reelforge.director import make, shelf, videos
from tests.test_shelf import app, seen, video  # noqa: F401


def wait(c, state):
    for _ in range(150):
        v = c.get("/api/director").json()["videos"]
        if v and v[0]["state"] == state:
            return v[0]
        time.sleep(0.1)
    raise AssertionError(v)


@pytest.fixture()
def talk(app, tmp_path):  # noqa: F811
    p = video(tmp_path / "me.mp4", sound=True)
    shelf.CLIPS.add(p)
    c = seen(app)[0]
    app.post(f"/api/director/clips/{c['id']}/kind", json={"kind": "talking"})
    return app


def fake(gate, fail=False):
    def run(o, work, open_, tell):
        work.mkdir(parents=True, exist_ok=True)
        tell(0.3, "listening")
        while not gate.is_set():
            tell(0.4, "graphic 1 of 2")
            time.sleep(0.05)
        if fail:
            raise ValueError("boom")
        out = {}
        for s in o.shapes:
            out[s] = str(work / f"final-{s}.mp4")
            (work / f"final-{s}.mp4").write_bytes(b"video")
        return {"files": out, "seconds": 5, "raw": 9, "notes": [], "graphics": {s: [{"used": True}, {"used": False}] for s in o.shapes}}
    return run


def test_from_the_button_to_the_file(talk, monkeypatch):
    gate = threading.Event()
    monkeypatch.setattr(make, "make", fake(gate))
    monkeypatch.setattr(videos, "thinker", lambda: (None, "Gemma"))
    assert talk.post("/api/director/videos", json={"shapes": []}).status_code == 400
    vid = talk.post("/api/director/videos", json={"shapes": ["tall", "wide"]}).json()["id"]
    v = wait(talk, "working")
    assert v["id"] == vid and v["files"] == []
    assert talk.post("/api/director/videos", json={"shapes": ["wide"]}).status_code == 400  # one at a time
    assert talk.delete(f"/api/director/videos/{vid}").status_code == 400
    while not talk.get("/api/director").json()["videos"][0]["done"]:
        time.sleep(0.05)
    talk.post(f"/api/director/videos/{vid}/stop")
    assert wait(talk, "stopped")["done"] >= 0.3
    gate.set()
    talk.post(f"/api/director/videos/{vid}/start")
    v = wait(talk, "done")
    assert v["files"] == ["wide", "tall"] and v["graphics"] == 1 and v["seconds"] == 5
    assert talk.get(f"/api/director/videos/{vid}/tall.mp4").content == b"video"
    assert talk.get(f"/api/director/videos/{vid}/other.mp4").status_code == 400
    talk.delete(f"/api/director/videos/{vid}")
    assert talk.get("/api/director").json()["videos"] == [] and len(seen(talk)) == 1  # the clip stays


def test_a_mistake_is_said_and_can_go_on(talk, monkeypatch):
    gate = threading.Event()
    gate.set()
    monkeypatch.setattr(make, "make", fake(gate, fail=True))
    monkeypatch.setattr(videos, "thinker", lambda: (None, ""))
    vid = talk.post("/api/director/videos", json={"shapes": ["wide"]}).json()["id"]
    v = wait(talk, "failed")
    assert "Something went wrong" in v["error"] and v["id"] == vid


def test_no_clip_no_video(app):  # noqa: F811
    r = app.post("/api/director/videos", json={"shapes": ["wide"]})
    assert r.status_code == 400 and "no clip" in r.json()["error"]["message"]
    for bad in ("nothing", "..", "."):
        with pytest.raises(videos.ReelForgeError):
            videos.folder(bad)


def test_share_of_graphics_follows_the_creators():
    s = lambda **k: {"cut_every": 5, "graphic_every": 20, "share": {"face": 0, "graphic": 0, "screen": 0, "footage": 0} | k, "stays": {}, "corner": 0, "mode": "dark"}
    assert videos.share_of([]) == 0.4
    assert videos.share_of([s(face=0.9, graphic=0.1)]) == 0.25
    assert videos.share_of([s(face=0.55, graphic=0.45)]) == 0.45
    assert videos.share_of([s(face=0.1, graphic=0.9)]) == 0.55
