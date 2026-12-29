"""A recreated reel that is done frees its room; other reels, other clips and what was learned stay."""
import json
from types import SimpleNamespace

import pytest

from reelforge.director import done, hand, shelf, videos
from reelforge.editor import ending
from reelforge.errors import ReelForgeError


@pytest.fixture()
def reel(tmp_path, monkeypatch):
    home, out, desk = tmp_path / "home", tmp_path / "out", tmp_path / "desk"
    for m in (ending, done):
        monkeypatch.setattr(m, "reelforge_home", lambda: home)
    monkeypatch.setattr(hand, "desktop", lambda: desk)
    monkeypatch.setattr(videos, "root", lambda: home / "videos")
    monkeypatch.setattr(done.writer, "capcut_drafts_root", lambda: None)
    clips = [{"id": "a", "path": str(tmp_path / "a.mp4")}, {"id": "b", "path": str(tmp_path / "b.mp4")}]
    monkeypatch.setattr(shelf, "CLIPS", SimpleNamespace(folder=home / "clips", items=lambda: list(clips), remove=lambda i: clips.remove(next(c for c in clips if c["id"] == i))))
    desk.mkdir()
    for c in clips:
        open(c["path"], "wb").write(b"c" * 50)
    jobs = []
    for n, used in (("one", clips), ("two", clips[1:])):
        root, up = out / f"{n}-remake", home / "uploads" / n
        for d in (root, up, home / "capcut_media" / f"{n}-remake-1"):
            d.mkdir(parents=True)
            (d / "final.mp4").write_bytes(b"x" * 1000)
        (root / "plan.json").write_text(json.dumps({"shots": [{"src": c["path"]} for c in used]}), encoding="utf-8")
        jobs.append({"id": n, "title": f"Reel {n}", "status": "done", "source": str(up / "final.mp4"), "out_dir": str(root), "options": {"out_root": str(out)}, "created": 0})
    (home / "taste.json").write_text("{}")
    worker = SimpleNamespace(out_root=out, store=SimpleNamespace(get=lambda i: None, delete=lambda i: jobs.remove(next(j for j in jobs if j["id"] == i))))
    return worker, jobs, clips, home, out, desk


def test_only_what_belongs_to_it_goes(reel, tmp_path):
    worker, jobs, clips, home, out, desk = reel
    q = ending.plan(jobs[0], jobs)
    assert q["clips"] == q["originals"] == 1 and q["capcut_bytes"] == 1000 and q["finished"] and not q["saved"] and q["bytes"] > 2000
    r = ending.finish(worker, jobs[0], list(jobs), save=True)
    assert r["freed"] > 2000 and r["left"] == 0 and [p.name for p in (desk / "Finished Reel").iterdir()] == ["Reel one.mp4"]
    assert [p.name for p in out.iterdir()] == ["two-remake"] and [p.name for p in (home / "uploads").iterdir()] == ["two"]
    assert [j["id"] for j in jobs] == ["two"] and [c["id"] for c in clips] == ["b"] and (tmp_path / "a.mp4").is_file() and (home / "taste.json").is_file()
    assert (home / "capcut_media" / "one-remake-1").is_dir()  # not asked for


def test_capcut_too_when_asked_and_never_while_it_works(reel):
    worker, jobs, clips, home, out, desk = reel
    with pytest.raises(ReelForgeError):
        ending.finish(worker, {**jobs[0], "status": "running"}, list(jobs))
    ending.finish(worker, jobs[0], list(jobs), capcut=True)
    assert [p.name for p in (home / "capcut_media").iterdir()] == ["two-remake-1"]


def test_nothing_goes_when_saving_fails(reel, monkeypatch):
    worker, jobs, clips, home, out, desk = reel

    def full(*a):
        raise ReelForgeError("There is not enough room on your computer.", "")
    monkeypatch.setattr(hand, "save", full)
    with pytest.raises(ReelForgeError):
        ending.finish(worker, jobs[0], list(jobs), save=True)
    assert len(jobs) == 2 and (out / "one-remake" / "final.mp4").is_file()


def test_a_reel_saved_earlier_under_another_name_is_seen(reel):
    worker, jobs, clips, home, out, desk = reel
    (desk / "Finished Reel").mkdir()
    (desk / "Finished Reel" / "night.mp4").write_bytes(b"y" * 1000)  # same size, another film
    assert not ending.plan(jobs[0], jobs)["saved"]
    (desk / "Finished Reel" / "mine.mp4").write_bytes(b"x" * 1000)
    assert ending.plan(jobs[0], jobs)["saved"]
