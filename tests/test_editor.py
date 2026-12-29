"""The personal editor: planning, text placement, the shot list, learning, changes by hand. No models or GPU needed."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest

from reelforge.analyzers import cuts
from reelforge.editor import engine, needs, plan, remake, study, taste
from reelforge.models import BBox, OCRResult, SpeechSegment, TextEvent, TranscriptResult, Word


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("REELFORGE_HOME", str(tmp_path))
    return tmp_path


def unit(*v):
    e = np.zeros(512, np.float32)
    for i, x in enumerate(v):
        e[i] = x
    return e / np.linalg.norm(e)


# ------------------------------------------------------------------ fast cuts

def scene(seed, n, flash=()):
    rng = np.random.default_rng(seed)
    import cv2

    base = cv2.resize(rng.integers(0, 255, (9, 16, 3), np.uint8), (112, 70), interpolation=cv2.INTER_CUBIC)
    out = []
    for i in range(n):
        f = base[i % 8:i % 8 + 54, i % 8:i % 8 + 96].copy()  # a moving camera
        if i in flash:
            f = np.clip(f.astype(np.int16) + 110, 0, 255).astype(np.uint8)
        out.append(f)
    return out


def test_fast_cuts_finds_three_frame_shots_and_ignores_movement():
    lens = [12, 3, 4, 3, 10]
    fr = np.stack([f for k, n in enumerate(lens) for f in scene(k, n)])
    want = list(np.cumsum(lens)[:-1])
    got = [k for k, _ in cuts.fast_cuts(fr, np.zeros(len(fr), np.float32))]
    assert got == want


def test_a_quick_insert_of_another_shot_is_two_cuts():
    for k in (1, 2, 3):
        a = scene(1, 30)
        fr = np.stack(a[:12] + [255 - q for q in scene(2, k)] + a[12:])  # another place, in other colours
        assert [(c, ins) for c, _, ins in cuts.fast_cuts_marked(fr, np.zeros(len(fr), np.float32))] == [(12, True), (12 + k, True)]
    from reelforge.editor import study

    assert study.settle([12, 13, 40], 60, [12, 13]) == [12, 13, 40] and study.settle([12, 13, 40], 60) == [12, 40]


def test_a_card_or_a_blank_between_two_frames_of_a_shot_is_no_cut():
    a = scene(1, 30)
    fr = np.stack(a[:12] + [np.full_like(a[0], 20)] * 2 + a[12:])
    assert all(not ins for _, _, ins in cuts.fast_cuts_marked(fr, np.zeros(len(fr), np.float32)))


def test_a_flash_is_not_a_cut():
    fr = np.stack(scene(3, 24, flash=(10, 11)))
    assert cuts.fast_cuts(fr, np.zeros(24, np.float32)) == []


# ------------------------------------------------------------------ zoom

def test_zoom_never_shows_the_edges_and_stays_calm():
    curve = plan.calm(list(np.linspace(0, .3, 20)), .09)
    assert max(curve) - min(curve) == pytest.approx(.09, abs=1e-3)
    for tin, tout in ((None, None), ("zoomin", "zoomout"), ("zoomout", "zoomin"), ("whipl", "whipr")):
        s = [engine.camera(u, 20, ("in", .03), 24, tin, tout, curve)[0] for u in np.arange(0, 20, .5)]
        assert min(s) >= 1.0
        assert max(np.abs(np.diff(s))) < .1


def test_hand_shake_is_not_a_zoom():
    rng = np.random.default_rng(0)
    c = study.zoom_curve(list(rng.normal(0, .01, 30)), 31)
    assert len(c) == 31 and max(c) - min(c) < .05
    assert study.zoom_curve([None] * 30, 31)[-1] <= .02


# ------------------------------------------------------------------ words

class Flat(plan.Scene):
    def __init__(self, E, maps):
        self.E, self.maps, self.masks = E, maps, [np.zeros((10, 10), np.float32)] * len(maps)


def stage(faces):
    """Two or more one-second shots; faces: boxes (x0, x1, y0, y1 in 0..1) where words must not go."""
    maps = []
    for f in faces:
        m = np.zeros((96, 96), np.float32)
        if f:
            m[int(f[2] * 96):int(f[3] * 96), int(f[0] * 96):int(f[1] * 96)] = 5
        maps.append(m)
    E = dict(w=1920, h=1080, fps=24, pic=[0, 0, 1920, 1080], shots=[dict(end=24 * (i + 1)) for i in range(len(faces))])
    return E, Flat(E, maps)


def test_words_keep_clear_of_faces():
    E, sc = stage([(.3, .7, .25, .75)])
    b = [dict(a=0, b=20, w=300, h=100, want=(.5, .5))]
    plan.place(b, sc)
    assert sc.cost(0, b[0]["cx"], b[0]["cy"], 300 / 1920, 100 / 1080) < .5


def test_words_do_not_jump_about():
    E, sc = stage([None] * 4)
    b = [dict(a=k * 8, b=k * 8 + 8, w=200 + 40 * (k % 3), h=100, want=(.5, .5 + .02 * (k % 2))) for k in range(12)]
    plan.place(b, sc)
    assert len({(round(x["cx"], 2), round(x["cy"], 2)) for x in b}) == 1


def test_typeset_is_upright_and_inside_the_picture():
    E, sc = stage([None] * 3)
    ev = [dict(t=t, a=i * 9, b=i * 9 + 9, x=.5, y=.5, h=.06) for i, t in enumerate("this is not a regular tremendously long sentence".split())]
    words = plan.typeset(ev, sc, 100, {"glass": 1.4, "chrome": .7}, np.random.default_rng(0))
    assert [w["t"] for w in words] == [e["t"] for e in ev]
    for w in words:
        assert not w["font"].endswith("i") and w["font"] != "PinyonScript-400" and not w.get("rot") and not w.get("tilt")
        assert w["x"] >= 0 and w["x"] + plan.width(w["t"], w["font"], w["size"], w["tr"]) <= 1920
        assert w["b"] <= E["shots"][-1]["end"]


def cap(t, a, b, x=.4, y=.5):
    return TextEvent(id=t, text=t, start=a, end=b, bbox=BBox(x=x, y=y, w=.2, h=.06), color="#fff", font_px=40, lines=1, kind="caption",
                     confidence=.9, samples=3)


def test_misread_lyrics_are_taken_from_the_speech():
    said = [("of", 0.0), ("being", .3), ("a", .6), ("boss", .8)]
    tr = TranscriptResult(model="m", language="en", language_probability=1, confidence=1, segments=[SpeechSegment(
        start=0, end=1.2, text="", avg_logprob=0, no_speech_prob=0, words=[Word(start=a, end=a + .2, text=t, probability=.99) for t, a in said])])
    got = remake.mend(OCRResult(engine="x", sample_fps=5, events=[cap("of being theBos", 0.0, .55)]), tr)
    assert " ".join(e.text for e in got.events) == "of being a boss"
    assert [e.start for e in got.events] == sorted(e.start for e in got.events)


# ------------------------------------------------------------------ shot list

def test_shots_filmed_in_one_go_are_one_row():
    a, b = unit(1), unit(0, 1)
    shots = [dict(a=i * 24, b=i * 24 + 24, emb=e) for i, e in enumerate((a, b, a, unit(.97, .1)))]
    assert needs.group(shots) == [[0, 2, 3], [1]]


def test_each_clip_is_counted_once():
    a = unit(1)
    shots = [dict(a=0, b=48, emb=a), dict(a=48, b=96, emb=unit(0, 1))]
    lib = {"c1": dict(dur=10.0, emb=np.stack([a, unit(.8, .6)]))}
    rows = needs.shot_list(shots, 24, lib)
    assert [r["clip"] for r in rows].count("c1") == 1 and rows[0]["clip"] == "c1"
    assert all(r["title"] and r["tip"] and r["seconds"] >= 5 for r in rows)
    json.dumps(rows)


def test_a_clip_shorter_than_the_shot_does_not_count():
    a = unit(1)
    rows = needs.shot_list([dict(a=0, b=240, emb=a)], 24, {"c": dict(dur=3.0, emb=np.stack([a]))})
    assert rows[0]["clip"] is None


# ------------------------------------------------------------------ changes by hand, and learning from them

def edit():
    opt = [dict(src="C:/a.mp4", t=1.0, sp=1, crop=[960, 540, 1920], at=[.5, .4], look="sand", gain=1),
           dict(src="C:/b.mp4", t=2.0, sp=1, crop=[960, 540, 1920], at=[.5, .4], look="dark", gain=1.2)]
    shots = [{**opt[0], "end": 24 * (i + 1), "curve": [0, .05], "options": opt, "fx": [["pflash", 24 * i, 24 * i + 8]], "tr": "flash"} for i in range(2)]
    words = [dict(t="hello", a=0, b=12, font="InterTight-700", size=90, x=400.0, y=500.0, al="l", tr=-40, style="glass")]
    return dict(w=1920, h=1080, fps=24, pic=[0, 0, 1920, 1080], shots=shots, words=words)


def test_changes_are_applied():
    E = remake.edit_plan(edit(), [dict(i=1, option=1, tr=None, zoom="none", fx=None)], [dict(i=0, t="goodbye everyone", spot=1)])
    s = E["shots"][1]
    assert s["src"] == "C:/b.mp4" and "tr" not in s and s["curve"] == [0.0, 0.0] and s["fx"] == [] and s["end"] == 48
    w = E["words"][0]
    assert w["t"] == "goodbye everyone" and 0 <= w["x"] and w["y"] > 700
    E = remake.edit_plan(E, [dict(i=1, zoom="reference", fx="light")], [dict(i=0, deleted=True)])
    assert E["shots"][1]["curve"] == [0, .05] and E["shots"][1]["fx"][0][0] == "light" and E["words"] == []


def test_unknown_choices_are_refused():
    E = remake.edit_plan(edit(), [dict(i=0, tr="nonsense", fx="neon")], [])
    assert "tr" not in E["shots"][0] and E["shots"][0]["fx"] == []
    with pytest.raises(IndexError):
        remake.edit_plan(edit(), [dict(i=0, option=9)], [])


def test_it_learns_from_changes_and_verdicts():
    t0 = taste.load()
    taste.learn_changes(edit(), [dict(i=0, option=1), dict(i=1, tr="whipl", zoom="none")], [])
    t = taste.load()
    assert t["moments"][taste.key("C:/a.mp4", 1.0)] < 0 < t["moments"][taste.key("C:/b.mp4", 2.0)]
    assert t["tr"]["flash"] < t0["tr"]["flash"] and t["tr"]["whipl"] > t0["tr"]["whipl"] and t["zoom"] < t0["zoom"]
    said = taste.learn_verdict(edit(), {"zooms": -1, "text": 1, "effects": -1}, "less orange", "Reel")
    t2 = taste.load()
    assert len(said) == 3 and t2["zoom"] < t["zoom"] and t2["text"]["glass"] > t["text"]["glass"] and t2["fx"]["pflash"] < t["fx"]["pflash"]
    assert t2["notes"][-1]["text"] == "less orange"
    for _ in range(80):
        taste.learn_verdict(edit(), {"zooms": -1, "transitions": -1}, "", "Reel")
    t3 = taste.load()
    assert t3["zoom"] >= .2 and min(t3["tr"].values()) >= .05  # it never learns itself into a corner
    taste.reset()
    assert taste.load() == t0


def test_banned_effects_are_never_planned():
    t = taste.load()
    banned = {"glitch", "neg", "neon", "pop", "sticker", "trail", "bw", "cutw"}
    assert not banned & (set(t["tr"]) | set(t["fx"]) | set(remake.EFFECTS) | set(remake.TRANSITIONS))


def test_the_taste_file_survives_damage(home):
    (home / "taste.json").write_text("{broken", encoding="utf-8")
    assert taste.load()["zoom"] == 1.0


# ------------------------------------------------------------------ the app's API

@pytest.fixture
def client(tmp_path):
    from fastapi.testclient import TestClient

    from reelforge.api.server import create_app

    app = create_app(tmp_path / "out", db_path=tmp_path / "jobs.sqlite3", start_worker=False)
    c = TestClient(app)
    c.headers["X-ReelForge"] = "1"
    return c


def made(client, tmp_path, phase="edit"):
    """A finished remake in the job list."""
    root = tmp_path / "out" / "r-remake"
    (root / "analysis").mkdir(parents=True)
    remake.save_plan(root, edit())
    store = client.app.state.store
    jid = store.create("r.mp4", remake.options_dict(remake.RemakeOptions("r.mp4", tmp_path / "out", name="r", phase=phase)))
    store.update(jid, status="done", out_dir=str(root))
    return jid


def test_api_plan_verdict_taste(client, tmp_path):
    jid = made(client, tmp_path)
    p = client.get(f"/api/jobs/{jid}/plan").json()
    assert [s["option"] for s in p["shots"]] == [0, 0] and p["words"][0]["t"] == "hello"
    assert client.post(f"/api/jobs/{jid}/verdict", json={"verdict": {"zooms": -1}, "note": ""}).json()["learned"]
    assert taste.load()["zoom"] < 1
    assert client.put(f"/api/jobs/{jid}/plan", json={"shots": [{"i": 0, "option": 1}], "words": []}).status_code == 200
    j = client.get(f"/api/jobs/{jid}").json()
    assert j["status"] == "queued" and j["phase"] == "render" and list(j["stages"]) == remake.PHASES["render"]
    r = client.put(f"/api/jobs/{jid}/plan", json={"shots": [], "words": []})
    assert r.status_code == 400  # it is already being made again


def test_api_bad_changes_leave_the_plan_alone(client, tmp_path):
    jid = made(client, tmp_path)
    before = (tmp_path / "out" / "r-remake" / "plan.json").read_text(encoding="utf-8")
    assert client.put(f"/api/jobs/{jid}/plan", json={"shots": [{"i": 99, "option": 0}], "words": []}).status_code == 400
    assert (tmp_path / "out" / "r-remake" / "plan.json").read_text(encoding="utf-8") == before


def test_api_clips_and_editing_need_the_reel_and_clips(client, tmp_path):
    assert client.get("/api/clips").json() == []
    r = client.post("/api/clips", files={"files": ("notes.txt", b"hi")})
    assert r.status_code == 400
    jid = made(client, tmp_path, "study")
    assert client.post(f"/api/jobs/{jid}/edit", json={}).status_code == 400  # not taken apart
    assert client.get(f"/api/jobs/{jid}/shotlist").status_code == 400
    assert client.post("/api/remake", data={}).status_code == 400


def test_api_a_clip_is_put_on_a_shot(client, tmp_path, monkeypatch):
    from reelforge.editor import library, vision
    from reelforge.models import ProbeResult

    jid = made(client, tmp_path, "study")
    a = tmp_path / "out" / "r-remake" / "analysis"
    (a / "study.json").write_text(json.dumps({"shots": [{"a": 0, "b": 60, "emb": [0.0]}, {"a": 60, "b": 90, "emb": [0.0]}], "n": 90, "pic": [0, 0, 1, 1]}))
    (a / "probe.json").write_text(ProbeResult(path="r.mp4", width=1080, height=1920, fps_num=30, fps_den=1, duration=3.0, frame_count=90, vfr=False, has_audio=False).model_dump_json())
    f = tmp_path / "c.mp4"
    f.write_bytes(b"0123456789")
    monkeypatch.setattr(library, "clips", lambda: {"c": f})
    monkeypatch.setattr(vision, "size_of", lambda p: (1080, 1920, 1.6))
    monkeypatch.setattr(library, "preview", lambda cid, p: p)
    put = lambda **q: client.post(f"/api/jobs/{jid}/edit", json=q).status_code  # noqa: E731
    assert put(slots={"7": {"clip": "c"}}) == 400 and put(slots={"x": {"clip": "c"}}) == 400 and put(slots={"0": {"clip": "zz"}}) == 404 and put(slots={}) == 400
    assert client.get(f"/api/jobs/{jid}/place", params={"shot": 0, "clip": "c"}).json()["seconds"] == 1.6
    monkeypatch.setattr(vision, "size_of", lambda p: (1080, 1920, .5))
    assert client.get(f"/api/jobs/{jid}/place", params={"shot": 0, "clip": "c"}).status_code == 400  # far too short
    r = client.get("/api/clips/c/preview", headers={"Range": "bytes=2-4"})
    assert r.status_code == 206 and r.content == b"234"
    assert put(slots={"1": {"clip": "c", "start": -3, "seconds": 9}}) == 200
    assert client.app.state.store.get(jid)["options"]["slots"] == {"1": {"clip": "c", "start": 0.0}}


def test_api_refuses_other_websites(client):
    assert client.post("/api/remake", headers={"Origin": "https://evil.example"}).status_code == 403


def test_layers_belong_to_their_project(client, tmp_path):
    jid = made(client, tmp_path)
    assert client.post(f"/api/jobs/{jid}/layers", json={}).status_code == 400  # the reel's file is not there
    (tmp_path / "r.mp4").write_bytes(b"x")
    client.app.state.store._conn().execute("UPDATE jobs SET source = ?", (str(tmp_path / "r.mp4"),)).connection.commit()
    child = client.post(f"/api/jobs/{jid}/layers", json={"remove_text": False}).json()["id"]
    assert client.post(f"/api/jobs/{jid}/layers", json={}).json()["id"] == child  # once
    assert [j["id"] for j in client.get("/api/jobs").json()] == [jid]
    assert client.get(f"/api/jobs/{jid}").json()["layers_job"] == child
    client.app.state.store.update(child, status="cancelled")
    assert client.delete(f"/api/jobs/{jid}").status_code == 200
    assert client.get("/api/jobs").json() == []


# ------------------------------------------------------------------ changes in the user's own words

@pytest.mark.parametrize("text, said", [
    ("less zoom and bigger captions", ["Calmer zooms.", "Bigger captions."]),
    ("no spins and whips", ["No spins.", "No whips."]),
    ("captions are too big", ["Smaller captions."]),
    ("its too dark", ["Brighter."]),
    ("tranistions are too much", ["Fewer transitions."]),
    ("more flashes on me, captions at the top", ["More flashes on you.", "Captions at the top."]),
    ("zooming is shit", ["No zooms."]),
    ("swap shot 2", ["Another clip for shot 2."]),
])
def test_it_understands_plain_words(text, said):
    from reelforge.editor import memory

    wishes, lost = memory.understand(text)
    assert [w["say"] for w in wishes] == said and lost == []


def test_it_says_when_it_does_not_understand():
    from reelforge.editor import memory

    wishes, lost = memory.understand("make it better. less zoom")
    assert [w["say"] for w in wishes] == ["Calmer zooms."] and lost == ["make it better"]


def asked(client, tmp_path, monkeypatch, text):
    """The request goes through the page's address and is read the way the worker does it, without an AI."""
    from reelforge.director import videos
    from reelforge.editor import wishes

    monkeypatch.setattr(videos, "thinker", lambda: (None, ""))
    jid = made(client, tmp_path)
    root = tmp_path / "out" / "r-remake"
    assert client.post(f"/api/jobs/{jid}/ask", json={"text": text}).json() == {"waiting": False}
    j = client.get(f"/api/jobs/{jid}").json()
    assert j["status"] == "queued" and j["phase"] == "ask"

    class Ctx:
        reports = {k: type("R", (), {"status": "pending"})() for k in remake.EDIT}
        run = staticmethod(lambda name, f, **k: f())
        progress_for = staticmethod(lambda k: lambda *a: None)
        skip = staticmethod(lambda *a: None)
    wishes.settle(root, remake.RemakeOptions("r.mp4", tmp_path / "out", name="r", phase="ask"), Ctx, None)
    return root, client.get(f"/api/jobs/{jid}/asks").json()[-1]


def test_a_rule_is_kept_only_when_it_is_meant_for_always(client, tmp_path, monkeypatch):
    root, r = asked(client, tmp_path, monkeypatch, "from now on no flashes")
    assert r["state"] == "done" and "No flashes" in r["answer"]
    assert all("tr" not in s for s in remake.load_plan(root)["shots"]) and taste.load()["tr"]["flash"] == 0
    rules = client.get("/api/memory").json()
    assert len(rules) == 1
    client.delete(f"/api/memory/{rules[0]['id']}")
    assert taste.load()["tr"]["flash"] > 1


def test_captions_that_are_not_wanted_go_and_nothing_is_remembered(client, tmp_path, monkeypatch):
    root, r = asked(client, tmp_path, monkeypatch, "I don't want any captions, just the text on the screen")
    assert r["state"] == "done" and remake.load_plan(root)["words"] == [] and taste.load()["rules"] == []
    assert remake.choices(root)["captions"] is False
    assert remake.undo(root) and remake.load_plan(root)["words"]


def test_what_is_not_understood_gets_an_answer(client, tmp_path, monkeypatch):
    root, r = asked(client, tmp_path, monkeypatch, "purple elephants please")
    assert r["state"] == "failed" and "elephants" in r["answer"]


def test_a_request_waits_while_the_edit_is_being_made(client, tmp_path):
    jid = made(client, tmp_path)
    client.app.state.store.update(jid, status="running")
    assert client.post(f"/api/jobs/{jid}/ask", json={"text": "less zoom"}).json() == {"waiting": True}
    assert client.get(f"/api/jobs/{jid}/asks").json()[0]["state"] == "waiting"
    client.app.state.store.update(jid, status="done")
    client.app.state.worker.after(jid)
    j = client.get(f"/api/jobs/{jid}").json()
    assert j["status"] == "queued" and j["phase"] == "ask"


def test_saying_the_opposite_replaces_a_rule():
    taste.add_rule("no spins", "No spins.", {"tr": {"spin": 0}})
    taste.add_rule("more spins", "More spins.", {"tr": {"spin": 1.6}})
    t = taste.load()
    assert len(t["rules"]) == 1 and t["tr"]["spin"] > .5


def test_one_shot_wishes_are_not_remembered(client, tmp_path, monkeypatch):
    root, _ = asked(client, tmp_path, monkeypatch, "swap shot 2")
    assert remake.load_plan(root)["shots"][1]["src"] == "C:/b.mp4" and taste.load()["rules"] == []


# ------------------------------------------------------------------ checking its own work, and training

def test_a_fix_is_kept_only_when_it_helps(tmp_path, monkeypatch):
    from reelforge.editor import critic

    marks = iter([.5, .9, .9, .9])  # shot 0 gets better with the other clip

    def review(S, video, ref):
        m = next(marks)
        one = lambda x: dict(mark=x, match=x, tone=1.0, light=1.0, clean=1.0, fresh=1.0, lum=.3)  # noqa: E731
        worse = .4 if S["shots"][1]["src"] == "C:/b.mp4" else .6  # shot 1 gets worse
        return critic.total(S, [one(m), one(worse)], [dict(mark=1.0, legible=1.0, clear=1.0)])

    monkeypatch.setattr(critic, "review", review)
    monkeypatch.setattr(engine, "render", lambda *a, **k: None)
    E = {**edit(), "clips": ""}
    ref = [dict(lum=.3), dict(lum=.3)]
    best, rep, got = critic.improve(E, ref, tmp_path / "w", 3)
    assert best["shots"][0]["src"] == "C:/b.mp4" and best["shots"][1]["src"] == "C:/a.mp4"
    assert got["scores"][-1] > got["scores"][0] and E["shots"][0]["src"] == "C:/a.mp4"


def test_a_clip_the_user_chose_is_not_swapped(tmp_path):
    from reelforge.editor import critic

    E = edit()
    E["shots"][0]["chosen"] = True
    rep = dict(shots=[dict(mark=.1, match=.1, tone=1, light=1, clean=1, fresh=1, lum=.3)] * 2, words=[dict(mark=1, clear=1, legible=1)])
    critic._fix(E, rep, {}, [dict(lum=.3)] * 2)
    assert E["shots"][0]["src"] == "C:/a.mp4" and E["shots"][1]["src"] == "C:/b.mp4"


def test_practice_moves_the_weights_towards_what_won():
    w0 = taste.load()["weights"]
    taste.learn_practice([({"sim": -5.0}, {"sim": -4.2})] * 5, [], edit())
    w1 = taste.load()["weights"]
    assert w1["sim"] > w0["sim"] and w1["sim"] <= 2.5 and w1["sharp"] == w0["sharp"]


def test_the_cut_finder_is_good_on_hand_marked_reels():
    from reelforge.editor import trainer

    assert trainer.f1(trainer.hand_marked(), .24, .42) > .93


def test_its_own_transitions_do_not_teach_it_about_cuts():
    from reelforge.editor import trainer

    n = 60
    move, tint = np.zeros(n, np.float32), np.zeros(n, np.float32)
    move[[20, 40]], tint[[20, 40]] = .5, .3
    s = dict(move=move, tint=tint, single=np.zeros(n, np.float32), cuts=[20, 30])
    assert trainer.f1([s], .24, .42) < .6  # a hidden cut at 30, a whip at 40
    assert trainer.f1([{**s, "skip": [30, 40]}], .24, .42) == 1.0


def test_training_never_makes_the_cut_finder_worse(home):
    from reelforge.editor import trainer

    (trainer.home() / "cuts").mkdir()
    rng = np.random.default_rng(0)
    np.savez(trainer.home() / "cuts" / "odd.npz", move=rng.random(100) * .3, tint=rng.random(100) * .3, single=np.zeros(100), cuts=[10, 50])
    before = trainer.f1(trainer.hand_marked(), **{"move": cuts.FAST["move"], "tot": cuts.FAST["total"]})
    trainer.tune_cuts()
    assert trainer.f1(trainer.hand_marked(), cuts.FAST["move"], cuts.FAST["total"]) >= before - .0011
    cuts.FAST.update(move=.24, total=.42)


def test_training_order_and_stopping(home):
    from reelforge.editor import trainer

    t = trainer.Trainer(lambda: False)
    assert t._next() is None
    for n in ("a.mp4", "b.mp4"):
        (trainer.home() / "reels" / n).write_bytes(n.encode())
    a, b = trainer.reels()
    assert t._next() == a
    done = lambda p, best: t._change(lambda s: s["reels"].update({trainer.rid(p): dict(passes=s["reels"].get(trainer.rid(p), {}).get("passes", 0) + 1, best=best, state="done", result=None)}))  # noqa: E731
    done(a, 85)
    assert t._next() == b
    done(b, 60)
    assert t._next() == a  # one loop is never enough
    done(a, 85)
    done(b, 62)
    assert t._next() == b  # a: two loops and a decent score; b: not decent yet
    done(b, 63)
    assert t._next() is None and trainer.Trainer(lambda: False)._next() is None  # three loops are the end, also after a restart
    (trainer.home() / "reels" / "c.mp4").write_bytes(b"new")
    assert t._next().name == "c.mp4"
    done(trainer.home() / "reels" / "c.mp4", 90)
    done(trainer.home() / "reels" / "c.mp4", 90)
    assert t._next() is None and t.again(["a.mp4"]) and t._next() == a  # Train again: that one, and only that one
    assert not t.again(["nope.mp4"])
    t.pause(True)
    assert t._next() is None and t.public()["status"] == "paused"


def test_a_thumbs_down_teaches_it_and_it_tries_again(client, home):
    from reelforge.editor import taste, trainer

    p = trainer.home() / "reels" / "r.mp4"
    p.write_bytes(b"reel")
    trainer.result(p).write_bytes(b"edit")
    E = {"shots": [{"src": "a.mp4", "t": 1.0, "tr": "flash"}], "words": [{"style": "glass"}]}
    trainer.result(p).with_suffix(".json").write_text(json.dumps(E), encoding="utf-8")
    t = trainer.Trainer(lambda: False)
    t._change(lambda s: s["reels"].update({trainer.rid(p): dict(passes=2, best=82, state="done", gain=0, result={"score": 82.0, "when": 1}, code=trainer.CODE)}))
    assert t._next() is None
    before = taste._raw()["tr"]["flash"]
    got = client.post("/api/training/reels/r.mp4/verdict", json={"good": False, "parts": ["transitions", "nonsense"]}).json()
    assert got["learned"] and taste._raw()["tr"]["flash"] < before
    r = client.get("/api/training").json()["reels"][0]
    assert r["verdict"]["good"] is False and r["verdict"]["parts"] == ["transitions"] and r["result"]["score"] == -1
    assert t._next() == p  # practised again first
    assert client.post("/api/training/reels/nope.mp4/verdict", json={"good": True}).status_code == 404


def test_it_says_what_to_film_next(home):
    from reelforge.editor import trainer

    t = trainer.Trainer(lambda: False)
    for n, miss in (("a.mp4", ["Night walk", "Hand swipe"]), ("b.mp4", ["Night walk"])):
        p = trainer.home() / "reels" / n
        p.write_bytes(n.encode())
        t._change(lambda s, p=p, miss=miss: s["reels"].update({trainer.rid(p): dict(passes=1, missing=[{"title": m, "tip": "x", "move": m == "Hand swipe"} for m in miss])}))
    assert [(f["title"], f["reels"]) for f in t.public()["film"]] == [("Night walk", 2), ("Hand swipe", 1)]


def test_favourite_and_never_clips(client, home):
    from reelforge.editor import library

    p = library.home() / "a.mp4"
    p.write_bytes(b"x" * 100)
    cid = library.clip_id(p)
    got = client.post(f"/api/clips/{cid}/prefs", json={"fav": True, "tags": ["Gym ", "gym", "night", ""]}).json()
    assert got == {"fav": True, "never": False, "tags": ["gym", "night"]}
    assert client.get("/api/clips").json()[0]["tags"] == ["gym", "night"]
    assert client.post(f"/api/clips/{cid}/prefs", json={"never": True}).json()["fav"] is False  # never wins
    assert client.post("/api/clips/nope/prefs", json={"fav": True}).status_code == 404


def test_the_week_in_numbers():
    from reelforge.editor import trainer

    s = {"curve": [dict(when=100, reel="a", start=70, end=74, avg=74), dict(when=9e5, reel="a", start=75, end=77, avg=76),
                   dict(when=9.5e5, reel="b", start=80, end=81, avg=78)], "lessons": [dict(when=9e5, text="x")],
         "reels": {"a": {"verdict": {"good": True, "when": 9e5}}}}
    w = trainer.week(s, 1e6)
    assert w == {"rounds": 2, "reels": 2, "gain": 1.5, "avg": 78, "was": 76, "lessons": 1, "liked": 1, "disliked": 0}


def test_a_daily_copy_and_the_way_back(client, home):
    from reelforge.editor import backups

    (home / "taste.json").write_text('{"v": 1}', encoding="utf-8")
    backups.make("2026-12-01")
    (home / "taste.json").write_text('{"v": 2}', encoding="utf-8")
    (home / "clip_prefs.json").write_text("{}", encoding="utf-8")
    days = client.get("/api/backups").json()["days"]
    assert [d["id"] for d in days] == ["2026-12-01"]
    assert client.post("/api/backups/2026-12-01/restore").json()["ok"]
    assert (home / "taste.json").read_text() == '{"v": 1}' and not (home / "clip_prefs.json").exists()  # as it was that day
    assert any(d["id"].startswith("before going back") for d in client.get("/api/backups").json()["days"])
    assert client.post("/api/backups/..%5Ctaste.json/restore").status_code in (404, 405)
    backups.daily()
    assert len(backups.listing()) == 3


def test_training_api(client, tmp_path):
    assert client.get("/api/training").json()["status"] == "idle"
    assert client.post("/api/training/reels", files={"files": ("x.txt", b"hi")}).status_code == 400
    assert client.post("/api/training/pause", json={"on": True}).json()["ok"]
    assert client.get("/api/training").json()["status"] == "paused"


def test_its_edits_can_be_watched(client, home):
    from reelforge.editor import trainer

    p = trainer.home() / "reels" / "my reel.mp4"
    p.write_bytes(b"reel")
    t = trainer.Trainer(lambda: False)
    t._change(lambda s: s["reels"].update({trainer.rid(p): dict(passes=2, best=80, state="done", gain=0, code=trainer.CODE)}))
    t._change(lambda s: s["reels"][trainer.rid(p)].update(result={"score": 80.0, "when": 1}))
    assert t._next() is None and client.get("/api/training").json()["reels"][0]["result"] is None  # no video there
    assert client.get("/api/training/reels/my reel.mp4/result").status_code == 404
    trainer.result(p).write_bytes(b"edit")
    assert client.get("/api/training").json()["reels"][0]["result"]["score"] == 80
    assert client.get("/api/training/reels/my reel.mp4/result").content == b"edit" and client.get("/api/training/reels/my reel.mp4/reel").content == b"reel"
    assert client.get("/api/training/reels/state.json/reel").status_code == 404 and client.get("/api/training/reels/my reel.mp4/x").status_code == 404
    t._change(lambda s: s["reels"][trainer.rid(p)]["result"].update(code=trainer.CODE))
    assert t._show(p, {}, 70.0, home / "w", lambda *a: None)["score"] == 80.0 and trainer.result(p).read_bytes() == b"edit"  # the better one stays


def test_an_edit_cut_off_by_a_restart_carries_on(client, tmp_path):
    jid = made(client, tmp_path)
    store = client.app.state.store
    store.update(jid, status="running")
    assert store.recover() == [jid] and store.get(jid)["status"] == "queued"


def test_captions_that_run_into_each_other_are_moved_as_a_line():
    from reelforge.editor import critic

    E = edit()
    w = E["words"][0]
    E["words"] = [{**w, "t": "started"}, {**w, "t": "at", "x": w["x"] + 400}, {**w, "t": "ZERO", "size": 500, "x": 960.0, "al": "c", "behind": True}]
    assert critic._meet(E["words"][0], E["words"][2]) > .2
    bad = dict(mark=.6, legible=1.0, clear=0.0)
    rep = dict(shots=[dict(mark=1, match=1, tone=1, light=1, clean=1, fresh=1, lum=.3)] * 2, words=[bad, bad, dict(mark=1, legible=1, clear=1)])
    _, did = critic._fix(E, rep, {}, [dict(lum=.3)] * 2)
    assert did == [((0, 1), "spot")]
    assert E["words"][0]["y"] == E["words"][1]["y"] != w["y"] and E["words"][2]["y"] == w["y"]


def test_moving_captions_keeps_a_line_in_order():
    from reelforge.editor import critic, memory

    E = edit()
    w = E["words"][0]
    E["words"] = [{**w, "t": t, "a": i * 3, "b": 24, "x": 300.0 + 260 * i} for i, t in enumerate(("of", "being", "a", "boss"))] + [{**w, "t": "next", "a": 24, "b": 40}]
    for text in ("captions at the bottom", "bigger captions", "captions on the left"):
        for wish in memory.understand(text)[0]:
            memory.apply(E, wish)
        line = E["words"][:4]
        assert [d["t"] for d in sorted(line, key=lambda d: d["x"])] == ["of", "being", "a", "boss"]
        assert all(critic._meet(a, b) < .05 for a in line for b in line)
        for d in E["words"]:
            x0, y0, x1, y1 = critic.box_of(d)
            assert x0 >= 0 and x1 <= 1920 and y0 >= 0 and y1 <= 1080
    E = remake.edit_plan(E, [], [dict(i=1, spot=2)])
    assert len({d["y"] for d in E["words"][:4]}) == 1 and E["words"][0]["y"] < 400


def test_training_forgives_a_hiccup(home, monkeypatch):
    from reelforge.editor import trainer

    for n in ("a.mp4", "b.mp4"):
        (trainer.home() / "reels" / n).write_bytes(n.encode())
    t, seen = trainer.Trainer(lambda: False), []

    def practise(p):
        seen.append(p.name)
        if len(seen) > 8:
            raise SystemExit
        if p.name == "a.mp4":
            raise RuntimeError("out of memory")
        t._change(lambda s: s["reels"].setdefault(trainer.rid(p), {}).update(passes=seen.count(p.name), state="done", result=None))

    monkeypatch.setattr(t, "_practise", practise)
    monkeypatch.setattr(trainer.time, "sleep", lambda s: None)
    monkeypatch.setattr(t.wake, "wait", lambda s: (_ for _ in ()).throw(SystemExit))
    with pytest.raises(SystemExit):
        t._loop()
    assert seen == ["a.mp4", "b.mp4", "a.mp4", "a.mp4", "b.mp4", "b.mp4"]  # the others first, three tries; three loops for the other one, then it stops
    assert [r["state"] for r in t.public()["reels"]] == ["failed", "done"]


# ------------------------------------------------------------------ the hand swipe

def readings(n=60, at=40, steps=((.3, 0, .42), (.6, 0, .77), (.8, 0, 1.0), (.36, .63, 1.0)), wall=0.0):
    """skin() readings of a clip with a hand going past at frame `at`."""
    sk = np.tile([max(.06, wall), .55, .68, .62], (n, 1)).astype(float)
    for k, (area, a, b) in enumerate(steps):
        sk[at + k] = [area, a, b, (a + b) / 2]
    return sk


def test_a_hand_swipe_is_found_both_ways():
    from reelforge.editor import hand

    s, = hand.sweeps(readings())
    assert s["dir"] == 1 and s["b"] == 44 and s["edges"] == sorted(s["edges"]) and 0 < s["edges"][0] < s["edges"][-1] < 1
    back = tuple((ar, 1 - b, 1 - a) for ar, a, b in ((.3, 0, .42), (.6, 0, .77), (.8, 0, 1.0), (.36, .63, 1.0)))
    assert hand.sweeps(readings(steps=back))[0]["dir"] == -1


def test_other_things_are_not_a_hand_swipe():
    from reelforge.editor import hand

    assert hand.sweeps(readings(steps=())) == []
    assert hand.sweeps(readings(wall=.3)) == []  # a warm wall
    assert hand.sweeps(readings(steps=((.4, .3, .7),) * 5)) == []  # a face that comes close and goes
    assert hand.sweeps(readings(at=1)) == []  # nothing before it to cut from


def test_a_whip_comes_to_rest_and_a_drive_does_not():
    from reelforge.editor import hand

    assert [w["rest"] for w in hand.whips(np.r_[np.zeros(5), np.full(8, .05), np.zeros(20)])] == [True]
    assert not any(w["rest"] for w in hand.whips(np.r_[np.zeros(5), np.full(60, .05)]))


def hand_lib():
    from reelforge.editor import hand

    t = [round(i / 30, 4) for i in range(90)]
    base = dict(w=3840, h=2160, dur=3.0, rate=30.0, t=[0.0, 1.0, 2.0], good=[0.0] * 3, flipped=[False] * 3, lum=[.4] * 3)
    sw = [{**s, "face": [.6, .4, .15, .35], "times": t} for s in hand.sweeps(readings(90, 46))]
    return {"a.mp4": {**base, "emb": np.stack([unit(1)] * 3), "swings": sw, "whips": []},
            "b.mp4": {**base, "emb": np.stack([unit(0, 1)] * 3), "swings": [], "whips": [dict(a=8, dir=1, face=[.58, .3, .15, .33], times=t)]}}


def hand_edit(lib, taken=frozenset(), fps=30):
    from reelforge.editor import hand

    shots = [dict(end=e, src="x.mp4", t=0.0, tr="flash", options=[], fx=[["light", 0, 4]]) for e in (30, 60, 100, 130)]
    look = lambda p, face, t: dict(src=p, t=round(t, 4), sp=1.0, crop=[1920, 1080, 3840], at=[.5, .4], look="sand", gain=1)  # noqa: E731
    n = hand.plan(shots, [dict(tr=None), dict(tr=None), dict(tr="whipl"), dict(tr=None)], lib, fps, 16 / 9, look, set(taken))
    return n, shots


def test_the_swipe_goes_where_the_reel_swings_and_ends_on_the_cut():
    from reelforge.editor import hand

    n, shots = hand_edit(hand_lib())
    assert n == 1 and shots[2]["tr"] == "hand" and [s["src"] for s in shots[1:3]] == ["a.mp4", "b.mp4"]
    h, s = shots[2]["hand"], hand_lib()["a.mp4"]["swings"][0]
    first = round((shots[1]["t"] + .004) * 30)
    assert first + (60 - 30) + h["post"] == s["b"]  # its last frame is the last of the sweep
    assert hand.ready(shots[2], shots[1]) and "fx" not in shots[1] and [q["end"] for q in shots] == [30, 60, 100, 130]
    shots[1]["src"] = "other.mp4"
    assert not hand.ready(shots[2], shots[1])  # another clip was put in: no swipe
    json.dumps(shots)


def test_the_swipe_never_takes_a_clip_the_user_chose():
    n, shots = hand_edit(hand_lib(), taken={0, 1, 2, 3})
    assert n == 0 and all(s["src"] == "x.mp4" for s in shots)
    assert hand_edit({**hand_lib(), "b.mp4": {**hand_lib()["b.mp4"], "whips": []}})[0] == 0  # nothing to swing into


def test_the_swipe_never_shows_an_edge():
    from reelforge.editor import hand

    for a, b in (((.7, .4), (.6, .3)), ((.3, .6), (.7, .2)), ((.5, .5), (.5, .5))):
        for q in np.linspace(0, 1, 6):
            M = hand.push(dict(a=a, b=b), float(q), 1920, 1080)
            x0, y0 = M @ [0, 0, 1]
            x1, y1 = M @ [1920, 1080, 1]
            assert x0 <= .5 and y0 <= .5 and x1 >= 1919.5 and y1 >= 1079.5 and M[0, 0] <= 1.33
    f = np.full((90, 160, 3), 10, np.uint8)
    g = np.full((90, 160, 3), 200, np.uint8)
    out = hand.mix(f, g, dict(edges=[.5], dir=1), 0)
    assert out[45, 5, 0] > 190 and out[45, 155, 0] < 20  # the new place behind the hand, the old one in front
    out = hand.mix(f, g, dict(edges=[.5], dir=-1), 0)
    assert out[45, 155, 0] > 190 and out[45, 5, 0] < 20


def test_a_blur_over_a_cut_is_not_a_shot():
    assert study.settle([42, 44, 107, 109, 160, 163], 400) == [42, 107, 160, 163]


def test_copies_of_a_clip_count_once(home):
    from reelforge.editor import library

    mine = home / "mine"
    mine.mkdir()
    (home / "clip_folders.json").write_text(json.dumps([str(mine)]), encoding="utf-8")
    for d in (mine, library.home()):
        (d / "x.mp4").write_bytes(b"same clip")
    (mine / "y.mp4").write_bytes(b"another!!")
    got = library.clips()
    assert len(got) == 2 and all(mine in p.parents for p in got.values())


# ------------------------------------------------------------------ filmed transitions

def views(seed, n=24):
    import cv2

    big = cv2.resize(np.random.default_rng(seed).integers(40, 255, (14, 24), np.uint8), (340, 220), interpolation=cv2.INTER_CUBIC)
    return np.stack([big[10:190, 10:330]] * n)


def seen_as(g, c):
    from reelforge.editor import moves

    return moves.how(np.repeat(g[..., None], 3, 3), g, c, 0, len(g), .4)


def test_a_plain_cut_and_a_fade_are_no_filmed_transition(monkeypatch):
    monkeypatch.setattr("reelforge.editor.vision.faces", lambda q: [])
    g = np.concatenate([views(1), views(2)])
    assert seen_as(g, 24) is None
    fade = g.copy()
    for k in range(6):
        fade[18 + k] = (fade[18 + k] * (1 - (k + 1) / 6)).astype(np.uint8)
        fade[24 + k] = (fade[24 + k] * (k / 6)).astype(np.uint8)
    assert seen_as(fade, 24) is None


def test_a_covered_lens_is_seen(monkeypatch):
    monkeypatch.setattr("reelforge.editor.vision.faces", lambda q: [])
    g = np.concatenate([views(1), views(2)])
    for k in range(6):  # a palm from the right, and off again
        g[18 + k, :, 320 - int(320 * (k + 1) / 6):] = 12
        g[24 + k, :, int(320 * k / 6):] = 12
    assert seen_as(g, 24) == "cover"


def test_a_whip_and_a_hand_are_told_apart(monkeypatch):
    import cv2

    g = np.concatenate([views(1), views(2)])
    for k in (22, 23, 24):
        g[k] = cv2.blur(g[k], (101, 1))
    monkeypatch.setattr("reelforge.editor.vision.faces", lambda q: [])
    assert seen_as(g, 24) == "whip"
    monkeypatch.setattr("reelforge.editor.vision.faces", lambda q: [(.5, .4, .1, .2)])
    assert seen_as(g, 24) == "hand"


def test_every_filmed_transition_gets_one_card():
    shots = [dict(a=i * 30, b=i * 30 + 30, emb=unit(1, i), tr="flash", how=h) for i, h in enumerate((None, "cover", "hand", "cover"))]
    rows = [r for r in needs.shot_list(shots, 30, {}) if r.get("move")]
    assert [r["title"] for r in rows] == ["Cover the lens", "Hand swipe"] and all(r["quick"] and r["tip"] for r in rows)


def test_a_covered_lens_joins_two_clips():
    from reelforge.editor import moves

    bright, dark = np.random.default_rng(0).integers(60, 250, (64, 64)).astype(np.float32), np.full((64, 64), 8, np.float32)
    assert moves.cover_runs([bright] * 60 + [dark] * 6, 30) == [dict(a=2.0, b=2.167)]
    assert moves.cover_runs([bright] * 60, 30) == [] and moves.cover_runs([dark] * 60, 30) == []
    base = dict(w=1920, h=1080, t=[0.0, 1.0, 2.0], faces=[[], [], []], lum=[.4] * 3, dur=3.0)
    lib = {"a.mp4": {**base, "covers": [dict(a=2.0, b=2.9)]}, "b.mp4": {**base, "covers": [dict(a=0.0, b=.3)]}}
    shots = [dict(end=e, src="x.mp4", t=0.0, tr="flash", options=[]) for e in (30, 60, 100)]
    ref = [dict(), dict(), dict(how="cover")]
    look = lambda p, f, t: dict(src=p, t=round(t, 4), sp=1.0)  # noqa: E731
    assert moves.plan_cover(shots, ref, lib, 30, look, {0, 1, 2}) == []  # the user's own choices stay
    assert moves.plan_cover(shots, ref, lib, 30, look, set()) == [2]
    assert [s["src"] for s in shots[1:]] == ["a.mp4", "b.mp4"] and shots[2]["t"] == .3 and "tr" not in shots[2]
    assert abs(shots[1]["t"] + 1 - 2.0 - 1 / 30) < 1e-3 and [s["end"] for s in shots] == [30, 60, 100]


def test_a_match_cut_keeps_the_face_in_its_spot():
    from reelforge.editor import moves

    base = dict(w=3840, h=2160, t=[0.0, .4, .8, 1.2], dur=4.0)
    lib = {"a.mp4": {**base, "faces": [[(.5, .4, .1, .25)]] * 4}, "b.mp4": {**base, "faces": [[(.54, .42, .1, .22)]] * 4}}
    shot = lambda src, end: dict(src=src, t=0.0, sp=1.0, crop=[1920, 1080, 3840], at=[.5, .4], end=end, options=[], tr="flash")  # noqa: E731
    shots = [shot("a.mp4", 30), shot("b.mp4", 60)]
    assert moves.plan_match(shots, [{}, {}], lib, 30, 16 / 9, set()) == []
    assert moves.plan_match(shots, [{}, dict(how="match")], lib, 30, 16 / 9, set()) == [1]
    x, y, w = shots[1]["crop"]
    h = w * 9 / 16
    assert abs((.54 * 3840 - x) / w + .5 - .5) < .03 and x - w / 2 >= -1 and x + w / 2 <= 3841 and y - h / 2 >= -1 and y + h / 2 <= 2161
    assert w >= .77 * 3840 and "tr" not in shots[1]


def test_the_picture_punches_on_strong_beats_only_where_it_fits():
    shots = [dict(end=e, src="a.mp4") for e in (8, 60, 120, 125)]
    shots[3]["tr"] = "hand"
    plan.on_beat(shots, list(range(0, 130, 15)), [0, 30, 60, 90, 120], 30, 1.0)
    assert "pulse" not in shots[0] and shots[1]["pulse"] == [30 - 8] and "pulse" not in shots[2]  # next to a hand swipe
    s0 = engine.punch((1.0, 0, 0, 0), 21, [22], .03, 30)[0]
    assert s0 == 1.0 and 1.02 < engine.punch((1.0, 0, 0, 0), 22, [22], .03, 30)[0] > engine.punch((1.0, 0, 0, 0), 30, [22], .03, 30)[0] > 1
    plan.on_beat(shots, list(range(0, 130, 15)), [], 30, 0.0)  # "no punches"
    from reelforge.editor import memory

    w, _ = memory.understand("no beat punches", [])
    assert w and w[0]["effect"] == {"pulse": 0.0}


def test_links_are_checked_and_queued(client, monkeypatch):
    from reelforge import fetch
    from reelforge.errors import ReelForgeError

    assert fetch.links_in("look https://www.instagram.com/reel/abc/?x=1, and https://vm.tiktok.com/zz) twice https://www.instagram.com/reel/abc/?x=1") == \
        ["https://www.instagram.com/reel/abc/?x=1", "https://vm.tiktok.com/zz"]
    for bad in ("file:///c:/x.mp4", "http://127.0.0.1:8765/api", "http://localhost/x", "not a link"):
        with pytest.raises(ReelForgeError):
            fetch.check_link(bad)
    got = []
    monkeypatch.setattr(fetch, "download", lambda url, folder, b=None: got.append((url, b)) or (_ for _ in ()).throw(ReelForgeError("The site would not give this reel without a login.")))
    with pytest.raises(ReelForgeError):
        fetch.get("https://www.instagram.com/reel/abc/", Path("."))
    assert got == [("https://www.instagram.com/reel/abc/", None)]  # no browser login unless the user allowed it
    assert client.post("/api/settings", json={"browser_login": True}).json()["browser_login"]
    with pytest.raises(ReelForgeError):
        fetch.get("https://www.instagram.com/reel/abc/", Path("."))
    assert [b for _, b in got[1:]] == [None, *fetch.BROWSERS]
    assert client.post("/api/training/links", json={"text": "nothing here"}).status_code == 400


def test_a_new_version_or_a_long_rest_does_not_start_it_again(home, monkeypatch):
    from reelforge.editor import trainer

    p = trainer.home() / "reels" / "a.mp4"
    p.write_bytes(b"a")
    t = trainer.Trainer(lambda: False)
    t._change(lambda s: s["reels"].update({trainer.rid(p): dict(passes=10, best=60, state="done", code="old")}))
    monkeypatch.setattr(trainer.time, "time", lambda: 2e10)
    assert t._next() is None


def test_it_learns_from_what_you_changed_in_capcut(home, tmp_path):
    from reelforge.editor import capcut_learn, taste

    media = tmp_path / "capcut_media" / "my-reel-ab12-remake-1"
    media.mkdir(parents=True)
    E = {"fps": 30, "w": 1080, "h": 1920, "shots": [{"src": "a.mp4", "t": 1.0, "end": 30}, {"src": "b.mp4", "t": 2.0, "end": 60}, {"src": "c.mp4", "t": 0.0, "end": 90}],
         "words": [{"t": w, "behind": False} for w in ("one", "two", "three")] + [{"t": "BIG", "behind": True}]}
    (media / "reelforge_plan.json").write_text(json.dumps(E), encoding="utf-8")
    vid = lambda i, name: {"id": f"m{i}", "path": str(media / name)}  # noqa: E731
    seg = lambda i, sec: {"material_id": f"m{i}", "target_timerange": {"start": 0, "duration": int(sec * 1e6)}, "speed": 1.0}  # noqa: E731
    content = {"materials": {"videos": [vid(1, "shot01.mp4"), vid(3, "shot03.mp4"), vid(4, "00 one.mov"), {"id": "x", "path": "D:/mine.mp4"}], "texts": [{}]},
               "tracks": [{"type": "video", "segments": [seg(1, 1.0), seg(3, .2), {**seg("x", 1), "material_id": "x"}]}, {"type": "video", "segments": [seg(4, 1)]}]}
    proj = tmp_path / "drafts" / "My Reel"
    proj.mkdir(parents=True)
    (proj / "draft_content.json").write_text(json.dumps(content), encoding="utf-8")
    (proj / "reelforge.json").write_text('{"sha256": "as written"}', encoding="utf-8")
    seen = {}
    said = [t for _, t in capcut_learn.scan(seen, tmp_path / "drafts")]
    t = taste._raw()
    assert t["moments"][taste.key("b.mp4", 2.0)] == -1 and t["moments"][taste.key("c.mp4", 0.0)] == -.5 and t["moments"][taste.key("a.mp4", 1.0)] > 0
    assert any("took out 1 shot" in s for s in said) and any("2 of 3 captions" in s for s in said) and any("behind you" in s for s in said)
    assert taste.load()["thin"] == .5 and t["text"]["chrome"] < .7
    assert capcut_learn.scan(seen, tmp_path / "drafts") == []  # once


def test_a_speed_ramp_rushes_then_lands_slow_on_the_beat():
    v = engine.ramp_speeds(45, 20)
    assert v[0] > 1.8 and v[20] < .4 and abs(v[-1] - 1) < .05 and len(v) == 45
    raw = np.stack([np.full((24, 24, 3), i * 4, np.uint8) for i in range(60)])
    out = engine.retime(raw, v)
    assert len(out) == 45 and out[0].mean() == 0 and out[-1].mean() > out[20].mean() > out[0].mean()
    base = dict(dur=10.0, t=[i / 2.5 for i in range(25)], move=[20.0] * 25)
    shots = [dict(end=e, src="a.mp4", t=0.0, sp=1.0) for e in (60, 120, 125)]
    shots[2]["tr"] = "hand"
    n = plan.ramps(shots, {"a.mp4": base}, list(range(0, 130, 15)), [0, 30, 60, 90, 120], 30, 1.0)
    assert n == 1 and shots[0]["ramp"] == 30 and "ramp" not in shots[1]  # not next to a hand swipe
    still = [dict(end=60, src="a.mp4", t=0.0, sp=1.0)]
    assert plan.ramps(still, {"a.mp4": {**base, "move": [1.0] * 25}}, list(range(0, 70, 15)), [0, 30, 60], 30, 1.0) == 0  # nothing moves


def test_something_passing_the_lens_is_an_object_wipe(monkeypatch):
    from reelforge.editor import moves

    monkeypatch.setattr("reelforge.editor.vision.faces", lambda q: [])
    g = np.concatenate([views(1, 30), views(2, 30)])
    fr = np.repeat(g[..., None], 3, 3).copy()
    for k, x in zip(range(23, 30), (.1, .25, .4, .55, .7, .85, 1.0)):  # a dark, soft bar comes in from the left
        fr[k, :, :int(320 * x)] = 60
    assert moves.is_object(fr, 30, 0, 60)
    assert not moves.is_object(np.repeat(g[..., None], 3, 3), 30, 0, 60)
    white = np.repeat(g[..., None], 3, 3).copy()
    white[25:30] = 250
    assert not moves.is_object(white, 30, 0, 60)  # a flash is not a thing


def test_a_training_reel_has_a_picture(client, home, tmp_path):
    import subprocess

    from reelforge.editor import trainer

    p = trainer.home() / "reels" / "r.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc=s=320x180:d=2", str(p)], check=True)
    got = client.get("/api/training/reels/r.mp4/thumb")
    assert got.status_code == 200 and got.content[:2] == b"\xff\xd8"
    assert client.get("/api/training/reels/nope.mp4/thumb").status_code == 404


def test_sound_effects_sit_under_the_song_where_the_moves_are(tmp_path):
    import soundfile as sf

    from reelforge.editor import memory, sfx

    for make in (sfx.whoosh, sfx.hit, sfx.boom):
        s = make()
        assert s.dtype == np.float32 and .5 < np.abs(s).max() <= 1 and np.isfinite(s).all()
    E = {"fps": 30, "shots": [{"end": 30}, {"end": 60, "tr": "whipl"}, {"end": 90, "tr": "flash", "ramp": 10}, {"end": 120}]}
    assert sfx.events(E) == [(30, "whoosh"), (60, "hit"), (70, "boom")]
    song = tmp_path / "song.wav"
    sf.write(str(song), np.zeros((sfx.SR * 4, 2), np.float32), sfx.SR)
    out = sfx.mix(song, E, tmp_path / "mixed.wav")
    x, _ = sf.read(str(out))
    assert np.abs(x[int(.5 * sfx.SR):int(1.05 * sfx.SR)]).max() > .1 and np.abs(x).max() <= .99  # the whoosh leads into the cut
    assert sfx.mix(song, {"fps": 30, "shots": [{"end": 30}]}, tmp_path / "none.wav") == song
    assert memory.understand("no sound effects", [])[0][0]["effect"] == {"sfx": 0.0}


def test_a_shot_leans_towards_the_reels_colours_but_keeps_its_light():
    from reelforge.editor import base, study

    warm = np.zeros((60, 80, 3), np.uint8)
    warm[:] = (60, 120, 200)  # orange, in BGR
    warm[::7] = (40, 90, 160)
    teal = np.zeros_like(warm)
    teal[:] = (170, 140, 60)
    teal[::7] = (140, 110, 40)
    out = base.toward(warm, base.look_of(warm), study.colour(teal), .5)
    assert out[..., 0].mean() > warm[..., 0].mean() and out[..., 2].mean() < warm[..., 2].mean()  # bluer, less red
    assert abs(float(out.mean()) - float(warm.mean())) < 25  # about as bright
    assert (base.toward(warm, base.look_of(warm), None, .5) == warm).all()


def test_the_report_card_has_its_own_address(client):
    got = client.get("/api/training/judge/none.mp4")
    assert got.status_code == 404 and "edit" in got.json()["detail"]
    assert client.get("/api/jobs/nope/judge").status_code == 404


def test_an_exact_number_of_loops_for_one_reel_or_all(client, home):
    from reelforge.editor import trainer
    assert not trainer.finished({"passes": 4, "best": 99, "want": 5}) and trainer.finished({"passes": 5, "best": 1, "want": 5})
    assert not trainer.finished({"passes": 14, "base": 10, "want": 5}) and trainer.finished({"passes": 11, "base": 10, "want": 1})
    h = {"X-ReelForge": "1"}
    assert client.post("/api/training/again", json={"loops": 11}, headers=h).status_code == 400
    assert client.post("/api/training/again", json={"reels": ["nope.mp4"], "loops": 2}, headers=h).json() == {"reels": 0}
    assert client.post("/api/director/learning/again", json={"videos": [], "loops": 3}, headers=h).json() == {"videos": 0}


def test_the_copier_knows_its_loops_and_the_time_left(home):
    from reelforge.editor import trainer
    t = trainer.Trainer(lambda: False)
    assert t.ahead()["state"] == "nothing"
    for n in ("a.mp4", "b.mp4", "c.mp4"):
        (trainer.home() / "reels" / n).write_bytes(n.encode())
    a, b, _ = trainer.reels()
    put = lambda p, **r: t._change(lambda s: s["reels"].update({trainer.rid(p): r}))  # noqa: E731
    put(a, passes=12, base=10, best=85)  # finished
    put(b, passes=12, base=10, best=70)  # not decent: it gets a third
    t._change(lambda s: s.update(curve=[{"when": 1000 + k * 600} for k in range(6)]))
    d = t.ahead()
    assert (d["state"], d["done"], d["of"], d["ready"], d["all"]) == ("waiting", 4, 8, 1, 3) and d["left"] == 4 * 600
    put(b, passes=11, base=10, best=70, want=5)
    assert t.ahead()["of"] == 2 + 5 + 3
    t.now, t.began = {"reel": "b.mp4"}, trainer.time.time() - 300
    d = t.ahead()
    assert d["state"] == "running" and abs(d["left"] - (7 * 600 - 300)) <= 2
    t.now = {}
    t.pause(True)
    assert t.ahead()["state"] == "paused"
    for p in trainer.reels():
        put(p, passes=3, best=50)
    d = t.ahead()
    assert d["state"] == "finished" and d["left"] == 0 and d["done"] == d["of"] == 9
