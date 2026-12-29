"""A project that is done frees its room, and nothing of what was learned goes with it."""
import json
import shutil
from pathlib import Path
from types import SimpleNamespace

import pytest

from reelforge.director import done, hand, learn, make, shelf, videos
from tests.test_shelf import app, video  # noqa: F401
from tests.test_videos import talk, wait  # noqa: F401


@pytest.fixture()
def project(talk, tmp_path, monkeypatch):  # noqa: F811
    def run(o, work, open_, tell, director=None):
        work.mkdir(parents=True, exist_ok=True)
        (work / "final-tall.mp4").write_bytes(b"video" * 1000)
        return {"files": {"tall": str(work / "final-tall.mp4")}, "seconds": 5, "raw": 9, "notes": [], "graphics": {"tall": []}}
    monkeypatch.setattr(make, "make", run)
    monkeypatch.setattr(videos, "thinker", lambda: (None, "Gemma"))
    desk = tmp_path / "desk"
    desk.mkdir()
    monkeypatch.setattr(hand, "desktop", lambda: desk)
    monkeypatch.setattr(done.writer, "capcut_drafts_root", lambda: None)
    monkeypatch.setattr(done.writer, "capcut_running", lambda: False)
    monkeypatch.setattr(done, "reelforge_home", lambda: tmp_path / "home")
    learn.change(lambda d: d.update(videos=7))
    vid = talk.post("/api/director/videos", json={"shapes": ["tall"]}).json()["id"]
    wait(talk, "done")
    return talk, vid, desk, tmp_path


def test_the_files_go_and_what_was_learned_stays(project):
    talk, vid, desk, tmp = project  # noqa: F811
    media = tmp / "home" / "capcut_media" / vid
    media.mkdir(parents=True)
    (media / "film.mp4").write_bytes(b"x" * 500)
    before = learn.know()
    q = talk.get(f"/api/director/videos/{vid}/done").json()
    assert q["versions"] == 1 and q["clips"] == q["originals"] == 1 and q["capcut_bytes"] == 500 and not q["saved"] and q["bytes"] >= 5000
    r = talk.post(f"/api/director/videos/{vid}/done", json={"save": True}).json()
    assert r["freed"] >= 5000 and r["left"] == 0 and len(list((desk / "Finished Reel").glob("*.mp4"))) == 1
    d = talk.get("/api/director").json()
    assert d["videos"] == [] and d["clips"] == [] and (tmp / "me.mp4").is_file()  # the recording itself is the user's
    assert (media / "film.mp4").is_file() and learn.know() == before


def test_everything_of_it_goes_from_capcut_and_nothing_else(project, monkeypatch):
    talk, vid, desk, tmp = project  # noqa: F811
    root, box = tmp / "drafts", desk / "CapCut Projects"
    monkeypatch.setattr(done.writer, "capcut_drafts_root", lambda: root)
    box.mkdir()
    for n, plays in (("Good name", vid), ("Another", "20200101-000000")):
        (root / n).mkdir(parents=True)
        (root / n / "draft_content.json").write_text(json.dumps({"path": f"C:\\x\\capcut_media\\{plays}\\tall.mp4"}), encoding="utf-8")
    (root / "root_meta_info.json").write_text(json.dumps({"all_draft_store": [{"draft_fold_path": (root / n).as_posix()} for n in ("Good name", "Another")]}), encoding="utf-8")
    videos._change(videos.folder(vid), name="Good name")
    for n in ("Good name.mp4", "good name (1).mp4", "Good name too.mp4", "Good name.txt"):
        (box / n).write_bytes(b"x")
    monkeypatch.setattr(done, "to_bin", lambda L: [shutil.rmtree(p) if p.is_dir() else p.unlink() for p in L] and 0)
    q = talk.get(f"/api/director/videos/{vid}/done").json()
    assert q["drafts"] == ["Good name"] and q["exports"] == ["Good name.mp4", "good name (1).mp4"]
    monkeypatch.setattr(done.writer, "capcut_running", lambda: True)
    assert talk.post(f"/api/director/videos/{vid}/done", json={"save": True, "capcut": True}).status_code == 400 and videos.folder(vid).is_dir()
    monkeypatch.setattr(done.writer, "capcut_running", lambda: False)
    talk.post(f"/api/director/videos/{vid}/done", json={"save": True, "capcut": True})
    assert sorted(p.name for p in box.iterdir()) == ["Good name too.mp4", "Good name.txt"]
    assert [p.name for p in root.iterdir() if p.is_dir()] == ["Another"]
    assert [Path(d["draft_fold_path"]).name for d in json.loads((root / "root_meta_info.json").read_text(encoding="utf-8"))["all_draft_store"]] == ["Another"]
    assert [p.name for p in (desk / "Finished Reel").iterdir()] == ["Good name.mp4"]


def test_capcut_and_recordings_only_when_asked(project, monkeypatch):
    talk, vid, desk, tmp = project  # noqa: F811
    media = tmp / "home" / "capcut_media" / vid
    media.mkdir(parents=True)
    binned = []
    monkeypatch.setattr(done, "to_bin", lambda L: binned.extend(L) or 0)
    talk.post(f"/api/director/videos/{vid}/done", json={"capcut": True, "originals": True})
    assert not media.exists() and [p.name for p in binned] == ["me.mp4"] and not list(desk.iterdir())


def test_when_saving_fails_nothing_is_deleted(project, monkeypatch):
    talk, vid, *_ = project  # noqa: F811

    def full(*a):
        raise videos.ReelForgeError("There is not enough room on your computer.", "")
    monkeypatch.setattr(hand, "save", full)
    assert talk.post(f"/api/director/videos/{vid}/done", json={"save": True}).status_code == 400
    assert len(talk.get("/api/director").json()["videos"]) == 1


def test_a_clip_of_another_project_stays(project):
    talk, vid, _, tmp = project  # noqa: F811
    shelf.CLIPS.add(video(tmp / "more.mp4", src="testsrc", sound=True))
    other = videos.root() / "20200101-000000"
    other.mkdir()
    d = json.loads((videos.folder(vid) / "video.json").read_text(encoding="utf-8"))
    (other / "video.json").write_text(json.dumps(d | {"id": other.name, "clips": [*d["clips"], str(tmp / "more.mp4")]}), encoding="utf-8")
    talk.post(f"/api/director/videos/{vid}/done", json={})
    assert not (videos.root() / vid).exists() and other.exists() and len(shelf.CLIPS.items()) == 2


def test_a_stopped_one_with_a_film_can_still_be_saved(project):
    talk, vid, desk, _ = project  # noqa: F811
    videos._change(videos.folder(vid), state="stopped")
    assert talk.get(f"/api/director/videos/{vid}/done").json()["finished"]
    talk.post(f"/api/director/videos/{vid}/done", json={"save": True})
    assert len(list((desk / "Finished Reel").glob("*.mp4"))) == 1


def test_not_while_it_is_worked_on(project):
    talk, vid, *_ = project  # noqa: F811
    for now in (vid, f"texts {vid}"):
        with pytest.raises(videos.ReelForgeError):
            done.finish(SimpleNamespace(now=now), vid)
    assert videos.folder(vid).is_dir()


def test_one_that_was_cut_off_can_be_ended(project):
    talk, vid, *_ = project  # noqa: F811
    videos._change(videos.folder(vid), state="working")  # the computer was switched off in the middle of it
    assert talk.post(f"/api/director/videos/{vid}/done", json={}).status_code == 200
    assert talk.get("/api/director").json()["videos"] == []


def test_the_reel_is_put_away_and_its_habits_stay(project):
    talk, vid, _, tmp = project  # noqa: F811
    reel = shelf.REELS.folder / "reel.mp4"
    video(reel, sound=True)
    x = shelf.REELS.add(reel)
    shelf.REELS._change(x["id"], style={"share": {}}, state="seen")
    videos._change(videos.folder(vid), like={"id": x["id"], "path": str(reel), "title": "reel"})
    talk.post(f"/api/director/videos/{vid}/done", json={})
    assert not reel.exists() and shelf.REELS.items()[0]["style"] == {"share": {}}
    assert x["id"] in done.fresh.old("reels") and shelf.REELS.items()[0]["done"]
    shelf.REELS.add(video(reel, sound=True))  # chosen again for a new project
    assert not shelf.REELS.items()[0]["done"] and x["id"] not in done.fresh.old("reels")
