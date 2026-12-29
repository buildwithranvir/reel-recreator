"""Making a video from the page: start, stop, go on, delete; and what a creator's style leads to."""
import json
import threading
import time

import pytest

from reelforge.director import make, shelf, videos
from reelforge.errors import ReelForgeError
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
    def run(o, work, open_, tell, director=None):
        assert o.subtitles is True and o.extra == [] and 0 < o.beside < 1  # every setting arrives in its own place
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
    for _ in range(600):
        if talk.get("/api/director").json()["videos"][0]["done"]:
            break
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


def test_the_page_is_told_what_is_being_done(monkeypatch):
    clock = [1000.0]
    monkeypatch.setattr(videos.time, "time", lambda: clock[0])
    g = lambda at: {"step": "graphics", "graphic": {"at": at}}
    P = videos.Progress()
    for wait_, more in ((0, {"step": "hear"}), (30, {"step": "hear"}), (10, g(0)), (100, g(0)), (140, g(1)), (2, g(2)), (60, {"step": "film"})):
        clock[0] += wait_
        P.add(more)
    assert P.d["took"] == {"hear": 40, "graphics": 302}
    assert P.d["each"] == [240, 60]  # the second one was there already: it says nothing about the time
    assert P.d["since"] == clock[0]
    again = videos.Progress(P.d)  # goes on after a stop: the pause is not counted
    clock[0] += 5
    again.add({"step": "film"})
    assert again.d["took"]["film"] == 5 and again.d["each"] == [240, 60]


def test_every_new_thing_is_written_at_once(talk, monkeypatch):
    gate = threading.Event()

    def run(o, work, open_, tell, director=None):
        tell(0.1, "listening", step="hear")
        tell(0.2, "graphic 1 of 2", step="graphics", graphic={"at": 0, "n": 1, "of": 2, "total": 2, "text": "hello"})
        gate.wait(10)
        raise ValueError("enough")
    monkeypatch.setattr(make, "make", run)
    monkeypatch.setattr(videos, "thinker", lambda: (None, "Gemma"))
    talk.post("/api/director/videos", json={"shapes": ["wide"]})
    for _ in range(50):
        v = talk.get("/api/director").json()["videos"][0]
        if (v["progress"] or {}).get("graphic"):
            break
        time.sleep(0.1)
    gate.set()
    assert v["doing"] == "graphic 1 of 2" and v["progress"]["step"] == "graphics" and v["progress"]["graphic"]["text"] == "hello"
    wait(talk, "failed")


def test_the_list_of_what_was_done(monkeypatch):
    clock = [1000.0]
    monkeypatch.setattr(videos.time, "time", lambda: clock[0])
    P = videos.Progress()
    P.add({"step": "graphics", "graphic": {"at": 1, "n": 2, "shape": "wide"}})
    assert P.say({"what": "Designing", "about": "a line", "by": ""})
    clock[0] += 9
    assert not P.say({"detail": "writing", "n": 1, "of": 4}) and P.say({"result": "fine"})
    clock[0] += 1
    P.say({"what": "Drawing"})
    a, b = P.d["log"]
    assert a["took"] == 10 and a["result"] == "fine" and a["graphic"] == 2 and "live" not in a and b["live"]
    clock[0] += 500  # stopped here, and gone on much later: the pause belongs to nothing
    P = videos.Progress(P.d)
    P.say({"what": "Drawing again"})
    assert P.d["log"][1]["took"] == 0 and len(P.d["log"]) == 3
    for i in range(60):
        P.say({"what": str(i)})
    assert len(P.d["log"]) == 40


def test_programs_report_while_they_run():
    import subprocess
    import sys
    from reelforge.director import doing
    got = []
    with doing.told(got.append):
        code, out, err = doing.run([sys.executable, "-c", "import sys;print(1);print(2);print('bad',file=sys.stderr);sys.exit(3)"], lambda x: doing.now(x.strip()), 20)
    assert (code, out.split(), err.strip()) == (3, ["1", "2"], "bad") and [g["detail"] for g in got] == ["1", "2"]
    with pytest.raises(subprocess.TimeoutExpired):
        doing.run([sys.executable, "-c", "import time;time.sleep(30)"], lambda x: None, 0.5)

    def stop(x):
        raise videos.Stopped
    t = time.time()
    with pytest.raises(videos.Stopped), doing.told(stop):
        doing.run([sys.executable, "-u", "-c", "import time;print(1);time.sleep(30)"], lambda x: doing.now("x"), 60)
    assert time.time() - t < 10
    doing.say("nobody listens")  # and nothing happens


def test_only_connections_of_this_app_and_the_ai_count():
    from reelforge.director import doing
    row = "  TCP    {}    {}    {}    {}".format
    rows = [row("127.0.0.1:11434", "0.0.0.0:0", "LISTENING", 7), row("127.0.0.1:500", "0.0.0.0:0", "LISTENING", 8), row("127.0.0.1:900", "127.0.0.1:500", "ESTABLISHED", 7),
            row("127.0.0.1:901", "127.0.0.1:11434", "ESTABLISHED", 1), row("192.168.1.5:902", "20.1.1.1:443", "ESTABLISHED", 99)]
    assert doing.outside("\n".join(rows), me=1) == 0  # 99 is somebody else's browser
    assert doing.outside("\n".join([*rows, row("192.168.1.5:903", "20.1.1.1:443", "ESTABLISHED", 8)]), me=1) == 1
    assert doing.outside("", me=1) is None


def test_reading_the_progress_never_breaks_the_work(tmp_path):
    videos._save(tmp_path, {"n": 0})
    over = threading.Event()

    def read():  # another program, that knows nothing of our lock
        while not over.is_set():
            with open(tmp_path / "video.json", "rb") as f:
                f.read()
                time.sleep(0.002)
            time.sleep(0.004)
    t = threading.Thread(target=read)
    t.start()
    try:
        for i in range(60):
            videos._change(tmp_path, n=i)
    finally:
        over.set()
        t.join()
    assert videos._load(tmp_path)["n"] == 59


def test_the_timeline_and_changes_from_the_page(talk, tmp_path, monkeypatch):
    home = tmp_path / "home"
    from reelforge.director import edits
    ran = []

    def run(o, work, open_, tell, director=None):
        ran.append(edits.Edits(work).read()["v"])
        g = work / "g.mp4"
        work.mkdir(parents=True, exist_ok=True)
        g.write_bytes(b"graphic")
        edits.write(work / "board.json", {"seconds": 1, "lines": [{"id": "0:0.1", "ids": ["0:0.1"], "text": "hello", "keep": True}], "words": [["0:0.1", "hello"]],
                                          "graphics": [{"id": "0:0.1", "a": 0, "b": 1, "text": "hello", "state": "done", "words": {}, "files": {"wide": str(g)}}]})
        tell(0.5, "listening")
        if len(ran) == 1:
            edits.Edits(work).change(lambda d: d.update(subtitles=False))  # in the very last moment
            v = 0
        else:
            v = ran[-1]
        (work / "final-wide.mp4").write_bytes(b"video %d" % len(ran))
        return {"files": {"wide": str(work / "final-wide.mp4")}, "seconds": 1, "raw": 1, "notes": [], "graphics": {"wide": []}, "v": v}
    monkeypatch.setattr(make, "make", run)
    monkeypatch.setattr(videos, "thinker", lambda: (None, "Gemma"))
    vid = talk.post("/api/director/videos", json={"shapes": ["wide"]}).json()["id"]
    at = f"/api/director/videos/{vid}"
    v = wait(talk, "done")
    assert ran == [0, 1] and v["version"] == 1 and talk.get(f"{at}/wide.mp4").content == b"video 2"  # what was changed at the end is in it
    b = talk.get(f"{at}/board").json()
    assert b["v"] == b["made"] == 1 and b["graphics"][0]["files"] == {"wide": "g"} and str(videos.root()) not in json.dumps(b)
    assert talk.get(f"{at}/graphic", params={"id": "0:0.1", "shape": "wide"}).content == b"graphic"
    monkeypatch.setattr(videos.Maker, "_still", staticmethod(lambda src, at, f: src))
    monkeypatch.setattr(videos.ffmpeg, "ffprobe_json", lambda p: {})
    assert talk.get(f"{at}/graphic", params={"id": "0:0.1", "still": True}).headers["content-type"] == "image/jpeg"
    monkeypatch.undo()
    monkeypatch.setenv("REELFORGE_HOME", str(home))
    monkeypatch.setattr(make, "make", run)
    monkeypatch.setattr(videos, "thinker", lambda: (None, "Gemma"))
    assert talk.get(f"{at}/graphic", params={"id": "nothing", "shape": "wide"}).status_code == 400
    assert talk.get(f"{at}/frame", params={"clip": 0, "at": 0.4}).content[:2] == b"\xff\xd8"
    assert talk.get(f"{at}/frame", params={"clip": 7, "at": 0.4}).status_code == 400
    b = talk.post(f"{at}/edit", json={"do": "line", "id": "0:0.1", "keep": False}).json()
    assert b["v"] == 2 and b["made"] == 1 and not b["lines"][0]["wanted"] and b["undo"] and len(ran) == 2  # it waits for the button
    assert talk.post(f"{at}/edit", json={"do": "line", "id": "5:5", "keep": False}).status_code == 400
    assert talk.post(f"{at}/edit", json={"do": "undo"}).json()["lines"][0]["wanted"]
    assert talk.post(f"{at}/ask", json={"text": "  "}).status_code == 400
    assert talk.post(f"{at}/ask", json={"text": "make it nicer"}).json()["requests"][0]["text"] == "make it nicer"
    for _ in range(100):
        if len(ran) == 3 and talk.get("/api/director").json()["videos"][0]["state"] == "done":
            break
        time.sleep(0.05)
    assert ran == [0, 1, 4] and len(list((videos.root() / vid).glob("*.mp4"))) == 1  # a request starts by itself, old versions go


@pytest.mark.parametrize("start,end", [(False, False), (True, False), (False, True)])
def test_the_two_screens_are_ordered_one_by_one(talk, monkeypatch, start, end):
    got = []

    def run(o, work, open_, tell, director=None):
        got.append((o.start, o.end, set(o.brand)))
        return fake(gate)(o, work, open_, tell)
    gate = threading.Event()
    gate.set()
    monkeypatch.setattr(make, "make", run)
    monkeypatch.setattr(videos, "thinker", lambda: (None, ""))
    talk.post("/api/director/videos", json={"shapes": ["wide"]} | ({"start": True} if start else {}) | ({"end": True} if end else {}))
    v = wait(talk, "done")
    assert got == [(start, end, {"name", "handle", "ending"})] and (v["start"], v["end"]) == (start, end)


def test_a_video_that_is_being_watched_is_deleted_whole_or_not_at_all(talk):  # noqa: F811
    p = videos.root() / "20260101-000000"
    (p / "work").mkdir(parents=True)
    (p / "wide-1.mp4").write_bytes(b"film")
    (p / "work" / "a.json").write_text("{}")
    videos._save(p, {"id": p.name, "made": 1, "state": "done", "done": 1, "doing": "", "name": "x", "clips": [], "shapes": ["wide"], "files": {"wide": "wide-1.mp4"}})
    with (p / "wide-1.mp4").open("rb"):
        r = talk.delete(f"/api/director/videos/{p.name}")
    if r.status_code == 400:  # Windows holds on to a film that is open
        assert "played" in r.json()["error"]["message"] and (p / "video.json").is_file() and (p / "work" / "a.json").is_file()
        assert talk.delete(f"/api/director/videos/{p.name}").status_code == 200
    assert not p.exists() and talk.get("/api/director").json()["videos"] == []


def test_a_screen_that_was_left_out_is_not_promised(talk):  # noqa: F811
    p = videos.root() / "20260101-000000"
    p.mkdir(parents=True)
    d = {"id": p.name, "made": 1, "state": "done", "done": 1, "doing": "", "name": "x", "clips": [], "shapes": ["wide"], "files": {}, "start": True, "end": True}
    look = lambda G: (videos._save(p, d | {"graphics": {"wide": G}}), talk.get("/api/director").json()["videos"][0])[1]
    v = look([{"id": "start", "used": False}, {"id": "0:1", "used": True}, {"id": "end", "used": True}])
    assert (v["start"], v["end"], v["graphics"]) == (False, True, 2)
    v = look([{"used": True}])  # made before this was written down
    assert (v["start"], v["end"]) == (True, True)


def test_a_clip_knows_the_videos_made_from_it_and_a_refused_start_leaves_nothing(talk):  # noqa: F811
    c = shelf.CLIPS.items()[0]
    assert talk.get("/api/director").json()["clips"][0]["used"] == 0
    for n in (1, 2):
        p = videos.root() / f"20260101-00000{n}"
        p.mkdir(parents=True)
        videos._save(p, {"id": p.name, "made": n, "state": "done", "done": 1, "doing": "", "name": "x", "clips": [c["path"], c["path"]], "shapes": ["wide"], "files": {}})
    assert talk.get("/api/director").json()["clips"][0]["used"] == 2


def test_no_empty_video_is_left_when_a_reel_is_worked_on(talk, monkeypatch):  # noqa: F811
    maker = videos.Maker(other=lambda: True)
    with pytest.raises(ReelForgeError):
        maker.new(["wide"], True)
    assert not list(videos.root().iterdir())
