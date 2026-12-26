"""Videos can be put away: they leave the pages, their training ends, and nothing is deleted or forgotten."""
from __future__ import annotations

from reelforge.director import fresh, learn, shelf, train
from reelforge.editor import trainer


def test_what_was_there_is_old_and_new_things_are_not(tmp_path, monkeypatch):
    monkeypatch.setenv("REELFORGE_HOME", str(tmp_path))
    shelf._write("creators.json", [{"id": "a", "path": "a.mp4", "name": "a.mp4", "state": "seen"}])
    assert fresh.old("creators") == set() and not fresh.read()
    fresh.put()
    shelf._write("creators.json", [*shelf.CREATORS.items(), {"id": "b", "path": "b.mp4", "name": "b.mp4", "state": "seen"}])
    assert fresh.old("creators") == {"a"} and len(shelf.CREATORS.items()) == 2
    fresh.show()
    assert fresh.old("creators") == set() and len(shelf.CREATORS.items()) == 2
    fresh.show()  # twice does no harm


def test_the_copier_counts_old_reels_only_while_they_train(tmp_path, monkeypatch):
    monkeypatch.setenv("REELFORGE_HOME", str(tmp_path))
    (trainer.home() / "reels").mkdir(parents=True, exist_ok=True)
    for n in ("a.mp4", "b.mp4"):
        (trainer.home() / "reels" / n).write_bytes(n.encode())
    a, b = sorted(trainer.reels(), key=lambda p: p.name)
    coach = trainer.Trainer(lambda: True)
    done = {"passes": 2, "best": 99, "finished": True, "code": trainer.CODE}
    coach._change(lambda s: s["reels"].update({trainer.rid(a): dict(done)}))
    far = coach.ahead({"a.mp4", "b.mp4"})
    assert far["all"] == 2 and far["state"] == "waiting"  # one of the old ones still trains
    coach._change(lambda s: s["reels"].update({trainer.rid(b): dict(done)}))
    assert coach.ahead()["all"] == 2
    assert coach.ahead({"a.mp4", "b.mp4"})["state"] == "nothing"
    assert coach.ahead({"a.mp4"})["all"] == 1


def test_gemmas_bar_leaves_out_what_is_skipped(monkeypatch):
    L = [{"id": "a", "path": "a"}, {"id": "b", "path": "b"}]
    far = {"loops": {}, "practice": [{"id": "m", "mark": 9.0, "at": "2026-01-01 10:00"}] * 2}
    monkeypatch.setattr(train, "state", lambda: far)
    monkeypatch.setattr(train, "times", lambda s: {"m": 2})
    monkeypatch.setattr(train, "usable", lambda s, c: None if any(x["id"] == "b" for x in c) else ([{"id": "m", "video": "a"}] if c else [], []))
    assert train.ahead(L) == {"done": 2, "of": 4, "ready": 1, "all": 2, "left": None}  # one is new: the finished one still counts
    assert train.ahead(L, {"a"})["all"] == 1
    t = train.table(L)
    assert t["a"]["finished"] and t["a"]["mark"] == 9.0 and not t["b"]["finished"]


def reel(home, name):
    (trainer.home() / "reels").mkdir(parents=True, exist_ok=True)
    p = trainer.home() / "reels" / name
    p.write_bytes(name.encode())
    return p


def test_ending_stops_a_reel_for_good_until_it_is_trained_again(tmp_path, monkeypatch):
    monkeypatch.setenv("REELFORGE_HOME", str(tmp_path))
    a, b = reel(tmp_path, "a.mp4"), reel(tmp_path, "b.mp4")
    coach = trainer.Trainer(lambda: False)
    coach._change(lambda s: s["reels"].update({trainer.rid(a): {"passes": 1, "best": 70.0, "begun": 60.0}}))
    coach.end(["a.mp4"])
    assert coach._next() == b and a.is_file()
    assert coach.state()["reels"][trainer.rid(a)]["best"] == 70.0  # nothing it learned is lost
    coach.end(["b.mp4"])
    assert coach._next() is None and coach.ahead()["state"] == "finished"
    coach.again(["a.mp4"])
    assert coach._next() == a


def test_ending_a_video_of_gemmas(tmp_path, monkeypatch):
    monkeypatch.setenv("REELFORGE_HOME", str(tmp_path))
    L = [{"id": "m", "video": "v.mp4"}]
    assert not train.finished(train.state(), L)
    train.end([{"id": "a", "path": "v.mp4"}])
    assert train.finished(train.state(), L)
    train.again([{"id": "a", "path": "v.mp4"}])
    assert not train.finished(train.state(), L)


def test_putting_away_over_the_page(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from reelforge.api.server import create_app

    monkeypatch.setenv("REELFORGE_HOME", str(tmp_path))
    a, b = reel(tmp_path, "a.mp4"), reel(tmp_path, "b.mp4")
    film = tmp_path / "v.mp4"
    film.write_bytes(b"v")
    shelf._write("creators.json", [{"id": "c1", "path": str(film), "name": "v.mp4", "state": "seen", "style": None}])
    c = TestClient(create_app(tmp_path / "out", db_path=tmp_path / "j.sqlite3", start_worker=False, labels=tmp_path / "l"), headers={"X-ReelForge": "1"})
    seen = lambda: {r["name"]: r["old"] for r in c.get("/api/training").json()["reels"]}
    assert c.post("/api/director/fresh", json={"on": True, "end": True, "which": {"copier": ["a.mp4", "no such"]}}).json() == {"on": True}
    assert seen() == {"a.mp4": True, "b.mp4": False} and a.is_file()
    c.post("/api/training/pause", json={"on": True})
    monkeypatch.setattr(learn.Learner, "start", lambda self: None)
    assert c.post("/api/director/fresh", json={"on": True, "end": True}).status_code == 200
    assert learn.know()["on"]
    assert c.get("/api/training").json()["status"] == "idle"  # not paused: a new reel begins by itself
    d = c.get("/api/director").json()
    assert d["fresh"] and [x["old"] for x in d["creators"]] == [True] and film.is_file()
    assert shelf.liked() == []  # it was never looked at: it is left alone
    assert c.get("/api/director/live").json()["training"] == []
    c.post("/api/training/again", json={"reels": ["b.mp4"]})
    assert seen() == {"a.mp4": True, "b.mp4": False}  # trained again: seen again
    c.post("/api/director/fresh", json={"on": False})
    assert seen() == {"a.mp4": False, "b.mp4": False} and len(shelf.liked()) == 1
