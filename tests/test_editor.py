"""The personal editor: planning, text placement, the shot list, learning, changes by hand. No models or GPU needed."""

from __future__ import annotations

import json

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
    assert client.get("/api/taste").json()["zoom"] < 1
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
