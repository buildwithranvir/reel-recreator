"""The finish: where words stand, how the camera moves, and that every picture is there. And what the tool learns."""
import random
import subprocess

import numpy as np
import pytest

from reelforge import ffmpeg
from reelforge.director import assemble, direct, learn, polish
from reelforge.director.listen import Said
from reelforge.director.roughcut import Piece

from tests.test_direct import words

FONTS = pytest.mark.skipif(not (polish.models_dir() / "fonts" / "google" / f"{polish.SERIF}.ttf").is_file(), reason="letters not installed")


def said(text, t=0.0):
    W = words(text, t)
    for i, w in enumerate(W):
        w.id = f"{t}:{i}"
    return W


@FONTS
@pytest.mark.parametrize("shape", ["wide", "tall"])
def test_words_stay_in_the_picture_and_never_touch_each_other(shape):
    W = said("My laptop runs a whole model with 60 lines of code and nobody has to pay for it. ")
    L = direct.lines(W, shape == "tall")
    keys = {w.id: 2 for w in W if w.text in ("model", "60", "nobody")}
    for aside in ([], [(0, 99, "right")]):
        T = polish.layout(L, keys, shape, aside)
        assert [t["t"] for t in T] == [polish.clean(w.text) if w is q[-1] else w.text for *_, q in L for w in q]
        w = lambda t: polish.width(t["t"], t["font"], t["size"], t["track"])
        for a in T:
            assert 0 <= a["x"] and a["x"] + w(a) <= polish.SIZES[shape][0] and a["y"] <= polish.SIZES[shape][1]
            for b in T:
                if a is not b and a["y"] == b["y"] and a["b"] > b["a"] and b["b"] > a["a"] and a["x"] < b["x"]:
                    assert a["x"] + w(a) < b["x"]
        if aside and shape == "wide":
            assert max(t["x"] + w(t) for t in T) < 0.62 * 1920  # clear of the graphic
        if aside and shape == "tall":
            H = polish.SIZES[shape][1]
            assert len({t["y"] for t in T}) == 1 and all(t["y"] - 0.8 * t["size"] > polish.UNDER * H and t["y"] < 0.84 * H for t in T)  # one line, below the graphic, above the buttons


def test_an_upright_graphic_ends_where_the_subtitles_begin(tmp_path):
    import numpy as np
    W, H = polish.SIZES["tall"]
    f = tmp_path / "card.mov"
    polish.ffmpeg.ffmpeg(["-f", "lavfi", "-i", f"color=black@0:size={W}x{H}:rate=10,format=rgba,drawbox=x=36:y=1000:w={W - 72}:h=560:color=0x20C040@1:t=fill:replace=1", "-t", "1", "-c:v", "qtrle", str(f)], what="card")
    to = polish.lowered(f, 1)
    top = np.zeros((H, W, 4), np.uint8)
    top[1000:1560, 36:W - 36] = (64, 192, 32, 255)
    got = polish.moved(top, to)
    ys, xs = np.flatnonzero(got[..., 3].max(1) > 128), np.flatnonzero(got[..., 3].max(0) > 128)
    assert abs(ys[-1] + 1 - polish.UNDER * H) <= 2 and abs((xs[0] + xs[-1]) / 2 - W / 2) <= 2 and abs(len(ys) - 560 * polish.SHRUNK) <= 2
    rim = got[(got[..., 3] > 20)][:, :3].astype(int)
    assert abs(rim - (64, 192, 32)).max() <= 12  # no dark rim


def test_the_camera_glides_and_never_shows_an_edge():
    keys = [[0, 1.03, 0.0, 0], [30, 1.15, -0.07, 0.26], [90, 1.03, 0.0, 0.26]]
    S = [polish.glide(keys, u) for u in range(200)]
    assert S[0] == (1.03, 0.0) and abs(S[85][0] - 1.15) < 0.002 and abs(S[-1][0] - 1.03) < 0.001
    assert max(abs(p[0] - q[0]) for p, q in zip(S, S[1:])) < 0.02
    c = assemble.Clip(None, 3840, 2160, (0.46, 0.38), False)
    seg = polish.plan([c], [Piece(0, 0, 10, "")], [], [(2, 6, "x.mov", "right")], [], [], [], [], [], "wide")
    for f, s, x, _ in seg[0]["keys"]:
        fx = seg[0]["at"][0]
        assert s >= 1 and (s - 1) * (1 - fx) + x >= -1e-6 and (s - 1) * fx - x >= -1e-6  # right and left edge


def test_transitions_vary_and_joins_stay_quiet():
    T = polish.transitions(["you", "graphic", "you", "cut", "graphic"] * 8, 4)
    assert all(p != q or p is None for p, q in zip(T, T[1:])) and len({t for t in T if t}) >= 4
    assert polish.transitions(["you", "cut", "cut"], 1) == [None, None]


def test_strong_moments_keep_their_distance():
    W = said("no internet needed at all here " * 8)
    L = direct.lines(W, False)
    K = [{"ids": [W[i].id, W[i + 1].id], "power": 3} for i in range(0, 48, 6)]
    sizes, pairs, push, flash = polish.moments(K, L, [(6, 9)], "wide")
    t = [p[2] for p in pairs]
    assert pairs and all(b - a > 9 for a, b in zip(t, t[1:])) and not any(5.7 < x < 9.3 for x in t) and all(any(abs(f - q) < 12 for q in t) or f in [p[0] for p in push] for f in flash) and all(b - a > 9 for a, b in zip(flash, flash[1:]))
    assert polish.moments(K, L, [], "tall")[1] == []


def test_the_ai_can_only_enlarge_words_that_are_there():
    W = said("the model runs without internet on your laptop. ")

    class B:
        def ask(self, *a, **k):
            return {"keys": [{"line": 1, "words": "banana", "power": 2}, {"line": 1, "words": "the", "power": 1}, {"line": 1, "words": "Internet", "power": 1}]}
    L = [x for *_, x in direct.lines(W, False)]
    assert polish.choose_keys(B(), L) in ([{"ids": [W[4].id], "power": 1}], [])


@FONTS
def test_every_picture_is_drawn(tmp_path, monkeypatch):
    clip = tmp_path / "c.mp4"
    subprocess.run([ffmpeg.require("ffmpeg"), "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=1280x720:r=30:d=3", "-pix_fmt", "yuv420p", str(clip)], check=True)
    monkeypatch.setattr(polish, "can_cut_out", lambda: False)
    c = assemble.Clip(clip, 1280, 720, (0.5, 0.4), False)
    W = said("one big word here. ")
    T = polish.layout(direct.lines(W, False), {W[1].id: 1}, "wide", [])
    seg = polish.plan([c], [Piece(0, 0, 1, ""), Piece(0, 1.5, 2.2, "")], [(1.0, 1.3, clip)], [], [], T, [], [(0.2, 0.6, 2)], [], "wide")
    F = polish.draw(seg, "wide", tmp_path / "f")
    n = [int(ffmpeg.ffprobe_json(f)["streams"][0]["nb_frames"]) for f in F]
    assert n == [s["n"] for s in seg] and sum(n) == 51
    when = [f.stat().st_mtime_ns for f in F]
    assert [f.stat().st_mtime_ns for f in polish.draw(seg, "wide", tmp_path / "f")] == when  # nothing is drawn twice


# ---- learning -------------------------------------------------------------------------------------------------------
def plan(layout="row", see="a"):
    return {"see": see, "title": "T", "layout": layout, "blocks": [], "beats": [], "links": []}


def test_mistakes_are_remembered_and_fade_when_they_stop():
    for _ in range(3):
        learn.mistakes(["a label with no value: \"Total:\". Write"])
    learn.mistakes(["numbers nobody said: 97%"])
    assert learn.advice().index("label never stands alone") < learn.advice().index("only numbers that are spoken")
    for _ in range(120):
        learn.mistakes([])
    assert "WENT WRONG" not in learn.advice()


def test_only_good_work_becomes_an_example_and_it_stays_varied(monkeypatch):
    from reelforge.director import invent
    monkeypatch.setattr(invent, "faults", lambda p, *a, **k: p.get("broken", []))
    learn.worked("bad one", plan(), 3, "full")
    for i in range(learn.BEST + 20):
        learn.worked(f"line about laptops number {i}", plan("row" if i % 5 else "hub"), 7 + i % 3 / 10, "full")
    B = learn.know()["best"]
    assert len(B) == learn.BEST and sum(q["plan"]["layout"] == "hub" for q in B) == 20
    E = learn.examples("something about laptops", "full", random.Random(1))
    assert len({q["plan"]["layout"] for q in E}) == 2 and learn.examples("x", "right", random.Random(1)) == []
    learn.change(lambda d: [q["plan"].update(broken=["a new rule"]) for q in d["best"]])
    assert learn.examples("something about laptops", "full", random.Random(1)) == []  # what breaks a rule of today is not taught any more


def test_practice_stops_at_once_when_the_user_needs_the_computer():
    busy = [False]
    L = learn.Learner(lambda: busy[0], lambda: (None, ""))
    learn.change(lambda d: d.update(on=True))
    L._heard({"what": "x"})
    busy[0] = True
    with pytest.raises(learn.Busy):
        L._heard({"detail": "y"})
    assert L.public()["waiting"] and not L.public()["working"]


def test_training_ends_when_the_reels_have_no_captions_and_no_graphics(monkeypatch):
    import time

    opened = []
    learn.change(lambda d: d.update(on=True, captions={}))
    monkeypatch.setattr(learn, "to_study", lambda: [])
    monkeypatch.setattr(learn, "reels", lambda: {})
    monkeypatch.setattr("reelforge.director.train.todo", lambda videos: False)
    L = learn.Learner(lambda: False, lambda: opened.append(1) or (None, ""))
    L.start()
    until = time.time() + 5
    while not L.done and time.time() < until:
        time.sleep(.02)
    assert L.done and not opened and not L.public()["working"]
    L.switch(False)
    L.thread.join(5)


def test_scraps_of_an_answer_are_not_rules():
    got = learn.sentences(["**Insets:** place the speaker in a small portrait (", "inset", "Place the list on the side of the picture, three lines at most.", "Set the headline at the top without distracting from-", "- Place the list on the side of the picture, three lines at most."])
    assert got == ["Place the list on the side of the picture, three lines at most."]


def test_clean_cuts_fall_where_sentences_begin_and_nothing_else_moves():
    T = polish.turns([0, 1, 3, 6, 9, 12, 15, 19.5], [(8.5, 11)], 20)
    assert T == [(3, True), (6, False), (15, True)]
    c = assemble.Clip("a.mp4", 1920, 1080, (0.5, 0.4), False)
    s = polish.plan([c], [Piece(0, 0, 10, "")], [], [], [], [], [], [], [], "wide", starts=[0, 3, 7])[0]
    assert [(k[0], round(k[1], 3), k[3]) for k in s["keys"]] == [(0, 1.03, 0), (90, 1.145, 0), (210, 1.03, 0)]


def test_a_change_has_the_colour_of_its_graphic():
    c = assemble.Clip("a.mp4", 1920, 1080, (0.5, 0.4), False)
    S = polish.plan([c], [Piece(0, 0, 12, "")], [(4, 8, "g.mp4")], [], [], [], [], [], [], "wide", tints={4: "#b9e83c"})
    assert (S[0]["cout"], S[1]["cin"], S[1]["accent"], S[1]["cout"], S[2]["cin"]) == ("#b9e83c",) * 5 and S[0]["accent"] == S[0]["cin"] == "#2a3cff"


def test_no_part_flashes_up_for_a_picture_or_two():
    c = assemble.Clip(None, 3840, 2160, (0.46, 0.38), False)
    cut = [Piece(0, 0, 4.03, ""), Piece(0, 6, 12, "")]
    seg = polish.plan([c], cut, [(1.0, 4.0, "a.mp4")], [], [], [], [], [], [], "wide", small=False)
    assert [s["kind"] for s in seg] == ["you", "graphic", "you"]  # the last picture before the cut belongs to the graphic
    assert all(p["a"] + p["n"] == q["a"] for p, q in zip(seg, seg[1:])) and sum(s["n"] for s in seg) == round(10.03 * assemble.FPS)


@FONTS
def test_a_line_looks_the_same_when_one_before_it_is_taken_out():
    L = [(a, a + 2.0, said(x, a)) for a, x in ((0.0, "This runs on my laptop"), (3.0, "and nobody has to pay"), (6.0, "for a single word of it"), (9.0, "so try it at home"), (12.0, "and tell me how it went"), (15.0, "because I want to know"))]
    look = lambda part: {t["t"]: t["come"] for t in polish.layout(part, {}, "tall", [], design=polish.captions.Design(seed=7))}
    whole, less = look(L), look(L[1:])
    same = [k for k in ("home", "went", "know") if whole[k] == less[k]]
    assert same == ["home", "went", "know"] and len(set(whole.values())) > 1


def test_transitions_after_a_graphic_that_was_taken_out_stay():
    K = ["you", "graphic"] * 12 + ["you"]
    at = [i * 90 for i in range(len(K))]
    whole = dict(zip(at[1:], polish.transitions(K, 4, at=at)))
    less = dict(zip([a for i, a in enumerate(at) if i not in (3, 4)][1:], polish.transitions([k for i, k in enumerate(K) if i not in (3, 4)], 4, at=[a for i, a in enumerate(at) if i not in (3, 4)])))
    changed = [a for a in less if less[a] != whole[a]]
    assert len(changed) <= 3 and len(set(whole.values())) >= 4 and all(p != q for p, q in zip(list(whole.values()), list(whole.values())[1:]))


def test_old_parts_make_room_and_the_film_keeps_its_own(tmp_path):
    import os
    F = [tmp_path / f"{i}.mp4" for i in range(6)]
    for i, f in enumerate(F):
        f.write_bytes(b"x" * 100)
        os.utime(f, (1000 + i, 1000 + i))
    (tmp_path / "other.txt").write_text("stays")
    polish.tidy(tmp_path, F[:2], room=400)  # the two oldest are the ones in the film
    assert sorted(f.name for f in tmp_path.iterdir()) == ["0.mp4", "1.mp4", "4.mp4", "5.mp4", "other.txt"]
    polish.tidy(tmp_path, F[:2], room=50)
    assert F[0].is_file() and F[1].is_file() and not F[5].exists()


def test_a_light_title_can_be_read_on_a_light_wall():
    def top(y):
        t = np.zeros((1920, 1080, 4), np.uint8)
        t[y:y + 40, 300:800:3] = t[y:y + 40, 301:801:3] = 255
        return t
    wall, night = np.full((1920, 1080, 3), 240, np.uint8), np.full((1920, 1080, 3), 40, np.uint8)
    got = polish.readable(wall, top(240))
    assert got[250, 60].max() < 170 and got[900].min() == 240  # beside the words too, and not below them
    assert polish.readable(night, top(240)) is night and polish.readable(wall, top(1200)) is wall  # dark already; subtitles
    # a head moves behind the words and away again: the wall stays as it is
    head, o = wall.copy(), {}
    head[200:330, 260:840] = 30
    polish.readable(wall, top(240), o)
    assert polish.readable(head, top(240), o)[100, 60].max() < 170 and polish.readable(head, top(240))[100, 60].min() == 240
    # words with a dark line around them, as in the reel, need no darker wall
    t = np.zeros((1920, 1080, 4), np.uint8)
    t[230:290, 290:810] = (0, 0, 0, 255)
    t[240:280, 300:800] = 255
    assert polish.readable(wall, t, {"copied": True}) is wall and polish.readable(wall, top(240), {"copied": True}) is not wall
