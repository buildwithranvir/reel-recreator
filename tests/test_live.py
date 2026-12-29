"""What runs right now, as the page is told every second."""
import threading
import time

from reelforge.director import doing, live, make, shelf, videos
from tests.test_shelf import app  # noqa: F401
from tests.test_videos import talk, wait  # noqa: F401


def quiet(monkeypatch):
    end = time.time() + 20
    while any(s.at for s in (shelf.CLIPS, shelf.CREATORS, shelf.REELS)) and time.time() < end:
        time.sleep(0.05)  # the test before this one may still have something being looked at
    live._kept.clear()
    monkeypatch.setattr(live, "_models", lambda: [{"name": "Gemma", "gb": 7.2, "card": 0.6}])
    monkeypatch.setattr(live, "_card", lambda: None)


def test_nothing_runs(app, monkeypatch):  # noqa: F811
    quiet(monkeypatch)
    d = app.get("/api/director/live").json()
    assert d["jobs"] == [] and d["feed"] == [] and d["practice"] == "off" and d["card"] is None
    assert d["models"][0]["name"] == "Gemma"


def test_a_video_is_told_step_by_step(talk, monkeypatch):  # noqa: F811
    quiet(monkeypatch)
    gate = threading.Event()

    def run(o, work, open_, tell, director=None):
        work.mkdir(parents=True, exist_ok=True)
        tell(0.4, "graphic 1 of 2", step="graphics", graphic={"n": 1, "of": 2, "at": 0, "total": 2, "text": "", "stage": "", "idea": "", "shape": "wide"})
        doing.say("Thinking of three different ideas")
        doing.result("1. a door")
        doing.say("Designing idea 1 of 3", "a door", by="Gemma")
        while not gate.is_set():
            time.sleep(0.02)
        f = work / "final-wide.mp4"
        f.write_bytes(b"video")
        return {"files": {"wide": str(f)}, "seconds": 5, "raw": 9, "notes": [], "graphics": {"wide": []}}
    monkeypatch.setattr(make, "make", run)
    monkeypatch.setattr(videos, "thinker", lambda: (None, "Gemma"))
    talk.post("/api/director/videos", json={"shapes": ["wide"]})
    for _ in range(600):  # a busy computer needs longer
        d = talk.get("/api/director/live").json()
        if d["jobs"] and d["jobs"][0]["by"]:
            break
        time.sleep(0.05)
    j = d["jobs"][0]
    assert (j["what"], j["about"], j["by"], j["part"], j["done"], j["outside"]) == ("Designing idea 1 of 3", "a door", "Gemma", "Graphic 1 of 2", 0.4, False)
    assert [(x["what"], x["result"]) for x in d["feed"]] == [("Thinking of three different ideas", "1. a door")]  # what runs is not among what is done
    gate.set()
    wait(talk, "done")
    d = talk.get("/api/director/live").json()
    assert d["jobs"] == [] and d["feed"]  # what it did stays


def test_work_outside_the_app(app, monkeypatch):  # noqa: F811
    quiet(monkeypatch)
    with live.Outside("Test video") as o, doing.told(o.heard):
        doing.say("Planning")
        doing.say("Drawing", "a door", by="Gemma")
        o._write()
        d = app.get("/api/director/live").json()
        assert [(j["title"], j["what"], j["outside"]) for j in d["jobs"]] == [("Test video", "Drawing", True)]
        monkeypatch.setattr(live, "QUIET", -1)  # it was closed without a word
        assert app.get("/api/director/live").json()["jobs"] == []
        monkeypatch.setattr(live, "QUIET", 12.0)
    d = app.get("/api/director/live").json()
    assert d["jobs"] == [] and [x["what"] for x in d["feed"]] == ["Drawing", "Planning"] and d["feed"][0]["from"] == "Test video"


def test_a_broken_report_does_not_break_the_page(app, monkeypatch):  # noqa: F811
    quiet(monkeypatch)
    (live.folder() / "half.json").write_text('{"title": "x', encoding="utf-8")
    assert app.get("/api/director/live").json()["jobs"] == []


def test_a_clip_being_looked_at(app, monkeypatch):  # noqa: F811
    quiet(monkeypatch)
    monkeypatch.setattr(shelf.CLIPS, "at", ("Looking at it", "me.mp4", time.time()))
    assert [(j["title"], j["what"]) for j in app.get("/api/director/live").json()["jobs"]] == [("Your clip “me.mp4”", "Looking at it")]


def test_the_graphics_of_a_video(tmp_path):
    f = tmp_path / "board.json"
    assert live.pieces(f) == []
    f.write_text('{"graphics": [{"state": "done", "text": "a"}, {"state": "gone", "text": "b"}, {"state": "making", "text": "c"}]}', encoding="utf-8")
    assert live.pieces(f) == [{"state": "done", "text": "a"}, {"state": "making", "text": "c"}]


def test_the_page_says_who_trains_and_from_which_video(app, monkeypatch):
    wide, reel = {"id": "a", "name": "youtube-x.mp4", "title": "Ten tools", "path": "C:/a.mp4"}, {"id": "b", "name": "instagram-y.mp4", "path": "C:/b.mp4"}
    monkeypatch.setattr(shelf.CREATORS, "items", lambda: [wide])
    monkeypatch.setattr(shelf.REELS, "items", lambda: [reel])
    assert shelf.called(wide) == "YouTube video “Ten tools”" and shelf.called(reel) == "reel “instagram-y”"
    from reelforge.director import train
    assert train.source_of({"video": "C:/a.mp4"}) == "YouTube video “Ten tools”" and train.source_of({"video": "C:/gone.mp4"}) == ""
    log = []
    with doing.told(lambda x: doing.note(log, x)):
        doing.source(shelf.called(wide))
        doing.say("Thinking")
        doing.now("writing", by="Gemma")
        doing.say("Drawing", by="The drawing engine")
    school = type("S", (), {"working": True, "log": log, "on": lambda self: True, "taken": lambda self: False})()
    d = live.public(type("M", (), {"now": None, "learner": school})())
    assert (d["jobs"][0]["title"], d["jobs"][0]["source"]) == ("Gemma is training", "YouTube video “Ten tools”") and d["feed"][0]["source"] == "YouTube video “Ten tools”"
    with doing.told(lambda x: doing.note(log, x)):
        doing.say("Something else")
    assert "source" not in log[-1]  # it does not stay for the next piece of work


def test_the_reel_copier_is_named_next_to_gemma(app):
    school = type("S", (), {"working": True, "log": [], "on": lambda self: True, "taken": lambda self: False})()
    coach = type("C", (), {"now": {"reel": "hand transition.mp4", "text": "Watching your clips", "part": 0.5}})()
    d = live.public(type("M", (), {"now": None, "learner": school})(), None, coach)
    assert [(j["title"], j["source"]) for j in d["jobs"]] == [("Gemma is training", ""), ("The reel copier is training", "reel “hand transition”")]


def test_both_trainings_say_how_far_they_are(app, monkeypatch):  # noqa: F811
    quiet(monkeypatch)
    from reelforge.director import train
    monkeypatch.setattr(shelf, "liked", lambda: [{"id": "a", "path": "v"}])
    monkeypatch.setattr(train, "ahead", lambda L, skip=(): {"done": 2, "of": 2, "ready": 1, "all": 1, "left": 0})
    school = type("S", (), {"working": False, "done": True, "log": [], "on": lambda self: True, "taken": lambda self: False})()
    coach = type("C", (), {"now": {}, "ahead": lambda self, old=(): {"state": "waiting", "done": 1, "of": 4, "ready": 0, "all": 2, "left": 900}})()
    a, b = live.training(school, coach)
    assert (a["who"], a["state"], b["who"], b["left"]) == ("gemma", "finished", "copier", 900)
    assert live.public(type("M", (), {"now": None, "learner": school})(), None, coach)["practice"] == "finished"


def test_a_slow_look_never_makes_the_pages_wait():
    import threading
    import time

    from reelforge.director import live
    gate, asked = threading.Event(), []

    def slow():
        asked.append(1)
        gate.wait(10)
        return "new"
    live._kept["slow"] = (0.0, "old")
    t = time.time()
    assert [live._every("slow", 1, slow) for _ in range(20)] == ["old"] * 20
    assert time.time() - t < 3 and len(asked) == 1
    gate.set()
    for _ in range(100):
        if live._every("slow", 1, slow) == "new":
            break
        time.sleep(0.02)
    assert live._every("slow", 1, slow) == "new" and len(asked) == 1
