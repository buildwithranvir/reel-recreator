"""A finished video goes to the desktop or into CapCut, and nothing that is there is ever replaced."""
import json
import time

import pytest

from reelforge import paths
from reelforge.director import hand, make, polish, videos
from reelforge.errors import ReelForgeError
from reelforge.writers import capcut
from tests.test_shelf import app, video  # noqa: F401
from tests.test_videos import talk, wait  # noqa: F401


def test_on_the_desktop_nothing_is_replaced(tmp_path, monkeypatch):
    monkeypatch.setattr(hand, "desktop", lambda: tmp_path)
    (tmp_path / "Game prompts.mp4").write_bytes(b"something else")
    film = tmp_path / "x" / "final.mp4"
    film.parent.mkdir()
    film.write_bytes(b"film")
    assert hand.save(film, "Game: prompts").name == "Game prompts (2).mp4"
    assert hand.save(film, "Game: prompts").name == "Game prompts (2).mp4"  # pressed twice
    assert (tmp_path / "Game prompts.mp4").read_bytes() == b"something else"
    assert sorted(p.name for p in tmp_path.glob("*.*")) == ["Game prompts (2).mp4", "Game prompts.mp4"]


@pytest.fixture()
def drafts(tmp_path, monkeypatch):
    root = tmp_path / "drafts"
    root.mkdir()
    monkeypatch.setattr(capcut, "capcut_drafts_root", lambda: root)
    monkeypatch.setattr(capcut, "capcut_running", lambda: False)
    monkeypatch.setattr(hand, "reelforge_home", lambda: tmp_path / "home")
    return root


def test_the_project_has_every_cut_and_subtitles_that_can_be_changed(tmp_path, drafts, monkeypatch):
    font = next((p for p in (paths.models_dir() / "fonts" / "google").glob("Poppins-7*.ttf")), None)
    if font is None:
        pytest.skip("the letters are not on this computer")
    film = video(tmp_path / "work" / "final-tall.mp4", sound=True) if (tmp_path / "work").mkdir() is None else None
    n = round(float(hand.ffmpeg.ffprobe_json(film)["format"]["duration"]) * 30)
    monkeypatch.setattr(polish, "draw", lambda segments, shape, out, tell: [film])
    monkeypatch.setattr(polish, "join", lambda films, sound, out: out.write_bytes(film.read_bytes()))
    line = {"line": "Opus 5.6", "a": 0.2, "b": 0.8, "font": font.stem, "size": 0.03, "ink": "#fdda44", "x": 0.5, "y": 0.66}
    hand.keep_layers(tmp_path / "work", "tall", [{"a": 0, "n": n // 2}, {"a": n // 2, "n": n - n // 2}], [line], film, 0.0)
    made = hand.project(tmp_path / "work", film, "tall", "Game prompts", "v1")
    d = json.loads((made / "draft_content.json").read_text(encoding="utf-8"))
    kinds = {t["type"]: len(t["segments"]) for t in d["tracks"]}
    assert made.name == "Game prompts" and kinds["video"] == 2 and kinds["text"] == 1
    assert "Opus 5.6" in json.dumps(d["materials"]["texts"])


def test_an_open_capcut_is_said_and_nothing_is_written(tmp_path, drafts, monkeypatch):
    monkeypatch.setattr(capcut, "capcut_running", lambda: True)
    with pytest.raises(ReelForgeError, match="open"):
        hand.project(tmp_path, tmp_path / "f.mp4", "tall", "x", "v1")
    assert not list(drafts.iterdir())


def test_the_name_and_the_buttons_from_the_page(talk, tmp_path, monkeypatch):  # noqa: F811
    monkeypatch.setattr(hand, "desktop", lambda: tmp_path)

    def run(o, work, open_, tell, director=None):
        work.mkdir(parents=True, exist_ok=True)
        tell(0.3, "listening", called="Game prompts")
        (work / "final-tall.mp4").write_bytes(b"video")
        return {"files": {"tall": str(work / "final-tall.mp4")}, "seconds": 5, "raw": 9, "notes": [], "graphics": {"tall": []}, "post": {"titles": ["A title"], "captions": [], "descriptions": []}}
    monkeypatch.setattr(make, "make", run)
    monkeypatch.setattr(videos, "thinker", lambda: (None, "Gemma"))
    vid = talk.post("/api/director/videos", json={"shapes": ["tall"]}).json()["id"]
    v = wait(talk, "done")
    assert v["name"] == "Game prompts" and v["post"]["titles"] == ["A title"]
    assert talk.post(f"/api/director/videos/{vid}/desktop?shape=tall").json() == {"name": "Game prompts.mp4"}
    assert "Game%20prompts.mp4" in talk.get(f"/api/director/videos/{vid}/tall.mp4?save=1").headers["content-disposition"]
    assert talk.post(f"/api/director/videos/{vid}/name", json={"name": "  "}).status_code == 400
    talk.post(f"/api/director/videos/{vid}/name", json={"name": "My own name"})
    assert talk.get("/api/director").json()["videos"][0]["name"] == "My own name"


def test_one_version_is_kept_and_only_the_named_others_go(talk, monkeypatch):  # noqa: F811
    def run(o, work, open_, tell, director=None):
        work.mkdir(parents=True, exist_ok=True)
        (work / "final-tall.mp4").write_bytes(b"video")
        return {"files": {"tall": str(work / "final-tall.mp4")}, "seconds": 5, "raw": 9, "notes": [], "graphics": {"tall": []}}
    monkeypatch.setattr(make, "make", run)
    monkeypatch.setattr(videos, "thinker", lambda: (None, "Gemma"))
    ids = []
    for _ in range(3):
        time.sleep(1.05)  # a video is named after its second
        ids.append(talk.post("/api/director/videos", json={"shapes": ["tall"]}).json()["id"])
        wait(talk, "done")
    L = talk.get("/api/director").json()["videos"]
    assert len(L) == 3 and len({v["set"] for v in L}) == 1 and L[0]["set"]
    other = videos.root() / "20200101-000000"  # made from other clips: never a version of this one
    other.mkdir()
    d = json.loads((videos.root() / ids[0] / "video.json").read_text(encoding="utf-8"))
    (other / "video.json").write_text(json.dumps(d | {"id": other.name, "clips": ["C:/else.mp4"]}), encoding="utf-8")
    keep = lambda o: talk.post(f"/api/director/videos/{ids[1]}/keep", json={"others": o})
    assert keep([other.name]).status_code == 400 and keep([]).status_code == 400
    assert keep([ids[0]]).json() == {"gone": 1}
    assert {v["id"] for v in talk.get("/api/director").json()["videos"]} == {ids[1], ids[2], other.name}


def test_a_changed_video_never_hands_over_the_old_film(tmp_path, monkeypatch):
    drawn = []
    monkeypatch.setattr(polish, "draw", lambda segments, shape, out, tell: drawn.append(segments) or [])
    monkeypatch.setattr(polish, "join", lambda films, sound, out: out.write_bytes(b"film"))
    seg = [{"a": 0, "n": 30}]
    hand.keep_layers(tmp_path, "tall", seg, [], tmp_path / "s.wav", 0.0)
    first = hand.clean(tmp_path, "tall")
    assert hand.clean(tmp_path, "tall") == first and len(drawn) == 1  # ready already: nothing is drawn again
    hand.keep_layers(tmp_path, "tall", [{"a": 0, "n": 40}], [], tmp_path / "s.wav", 0.0)
    second = hand.clean(tmp_path, "tall")
    assert second != first and len(drawn) == 2 and not first.exists()


def test_capcut_is_made_ready_quietly_and_gives_way(talk, monkeypatch):  # noqa: F811
    made, slow = [], []

    def run(o, work, open_, tell, director=None):
        work.mkdir(parents=True, exist_ok=True)
        (work / "final-tall.mp4").write_bytes(b"video")
        hand.keep_layers(work, "tall", [{"a": 0, "n": 30}], [], work / "s.wav", 0.0)
        return {"files": {"tall": str(work / "final-tall.mp4")}, "seconds": 5, "raw": 9, "notes": [], "graphics": {"tall": []}}

    def clean(work, shape, tell=lambda k: None):
        while slow:
            tell(0.5)
            time.sleep(0.02)
        made.append(shape)
    monkeypatch.setattr(make, "make", run)
    monkeypatch.setattr(hand, "clean", clean)
    monkeypatch.setattr(videos, "thinker", lambda: (None, "Gemma"))
    talk.post("/api/director/videos", json={"shapes": ["tall"]})
    wait(talk, "done")
    for _ in range(200):
        if made:
            break
        time.sleep(0.05)
    assert made == ["tall"]
    slow.append(1)
    time.sleep(1.05)
    vid = talk.post("/api/director/videos", json={"shapes": ["tall"]}).json()["id"]
    wait(talk, "done")
    assert talk.delete(f"/api/director/videos/{vid}").status_code == 200  # nothing has to be waited for
    assert made == ["tall"]


def test_new_tags_leave_the_other_texts_alone(talk, monkeypatch):  # noqa: F811
    from contextlib import nullcontext

    from reelforge.director import edits, post

    def run(o, work, open_, tell, director=None):
        work.mkdir(parents=True, exist_ok=True)
        (work / "final-tall.mp4").write_bytes(b"video")
        edits.write(work / "board.json", {"words": [["1", "game"], ["2", "prompts"]]})
        return {"files": {"tall": str(work / "final-tall.mp4")}, "seconds": 5, "raw": 9, "notes": [], "graphics": {"tall": []}, "post": {"titles": ["A title"], "tags": ["old"]}, "about": {"topic": "games"}}
    monkeypatch.setattr(make, "make", run)
    monkeypatch.setattr(videos, "thinker", lambda: (lambda: nullcontext(None), "Gemma"))
    asked = []
    monkeypatch.setattr(post, "tags", lambda b, said, about, title="", old=(): asked.append((said, about, title, old)) or ["new one"])
    vid = talk.post("/api/director/videos", json={"shapes": ["tall"]}).json()["id"]
    wait(talk, "done")
    assert talk.post(f"/api/director/videos/{vid}/tags", json={"title": " My  title "}).json() == {"tags": ["new one"]}
    assert asked == [("game prompts", {"topic": "games"}, "My title", ["old"])]
    assert talk.get("/api/director").json()["videos"][0]["post"] == {"titles": ["A title"], "tags": ["new one"]}
