"""Text that stands on the screen, whose shot is whose, and changes in plain words: what a plain reel needs to come out as it is."""
import copy
import subprocess
from types import SimpleNamespace

import numpy as np
import pytest

from reelforge.director import edits, sides
from reelforge.director.direct import Sentence
from reelforge.director.listen import Heard, Said
from reelforge.director.roughcut import Piece
from reelforge.editor import overlay, people, pictures, plain, remake, sound, wishes
from reelforge.editor.base import FONTS
from reelforge.errors import ReelForgeError


def text(t="Top 5 things", y=.2, **k):
    return {"id": "t1", "t": t, "x": .5, "y": y, "size": .06, "gap": .075, "track": 0.0, "al": "c", "font": str(FONTS / "InterTight-700.ttf"), "fill": [1, 1, 1], "outline": [0, 0, 0], "ow": .06, "box": None, "pics": {},
            "a": 0.0, "b": None, "whole": True} | k


def edit(**k):
    shots = [dict(src="C:/me.mp4", t=1.0, sp=1.0, crop=[540, 960, 1080], at=[.5, .4], look="plain", gain=1.0, curve=[0.0, 0.0], end=60),
             dict(src="C:/reel.mp4", t=4.0, sp=1.0, crop=[540, 960, 1080], at=[.5, .5], look="plain", gain=1.0, curve=[0.0, 0.0], end=90, reel=[120, 150], of=1, chosen=True)]
    return dict(w=1080, h=1920, fps=30, reel_fps=30, pic=[0, 0, 1080, 1920], shots=shots, words=[], texts=[text(), text("1. milk\n2. tea\n3. rice", .4, id="t2")], voice="C:/me.mp4",
                sound=[dict(kind="voice", src="C:/me.mp4", t=1.0, at=0.0, dur=3.0)]) | k


# ---- whose shot is it?
def face(k):
    v = np.zeros(8, np.float32)
    v[k] = 1
    return v


def test_the_creator_is_the_one_seen_longest():
    none = np.eye(5, dtype=np.float32)
    seen = [[(.3, face(0))], [(.3, face(1))], [], [(.2, face(0))], [(.4, face(2))]]
    assert people.sort(seen, [3, 1, 1, 2, .5], none) == ["me", "other", "side", "me", "other"]
    assert people.sort([[], []], [1, 1], none[:2]) == ["me", "me"]  # nobody is seen: then all of it is the creator's filming


# ---- text
def test_a_text_is_drawn_where_it_stands():
    im, x, y = overlay.picture(text(), 1080, 1920)
    assert abs(x + im.shape[1] / 2 - 540) < 8 and .15 * 1920 < y < .22 * 1920 and im.shape[1] > 250


def test_texts_go_below_a_face_they_would_cover():
    T, face_ = [text(y=.45)], (.5, .45, .5, .35)
    by = plain.aside(T, 1080, 1920, [face_], [(.5, .2, .2, .14)])
    im, _, y = overlay.picture({**T[0], "y": .45 + by}, 1080, 1920)
    assert by > 0 and y / 1920 >= .45 + .5 * .35 - .02
    assert plain.aside(T, 1080, 1920, [(.5, .15, .3, .1)], []) == 0  # there is room already


def test_a_text_is_not_written_twice_over_a_clip_that_carries_it():
    E = edit(was=[text()])
    runs = {d["id"]: r for d, r in plain.shown(E)}
    assert runs["t1"] == [(0, 60)] and runs["t2"] == [(0, 90)]
    E["texts"][0]["t"] = "Another title"
    assert dict((d["id"], r) for d, r in plain.shown(E))["t1"] == [(0, 90)]


# ---- pictures beside the text
def moving(n=30, h=120, w=160):
    """Filming that never stands still, as compression leaves it."""
    r = np.random.default_rng(1)
    base = r.integers(0, 255, (h + n * 3, w, 3), np.uint8)
    return np.stack([base[k * 3:k * 3 + h] for k in range(n)])


def test_a_picture_is_cut_out_by_the_moment_it_comes():
    F = moving()
    yy, xx = np.mgrid[:120, :160]
    disc = (yy - 60) ** 2 + (xx - 80) ** 2 < 25 ** 2
    F[10:22][:, disc] = (240, 90, 40)
    there, m, _ = pictures.shape(F, 15, (50, 40, 115, 80), [15], [3, 27])
    assert (int(there.nonzero()[0][0]), int(there.nonzero()[0][-1])) == (10, 21) and (pictures.tidy(m) != disc).mean() < .01


def test_what_moves_is_no_picture():
    assert pictures.shape(moving(), 15, (50, 40, 110, 80), [15], []) is None


def picture(tmp_path, **k):
    m = np.zeros((40, 60), bool)
    m[5:35, 10:50] = True
    pictures.cut_out(m, np.full((40, 60, 3), (200, 30, 30), np.uint8), tmp_path / "p.png")
    return dict(id="p1", t="red card", img=str(tmp_path / "p.png"), x=.25, y=.75, size=.2, a=1.0, b=2.0, whole=False) | k


def test_a_picture_goes_the_same_way_as_a_text(tmp_path):
    E = edit(texts=[text(), picture(tmp_path)])
    im, x, y = overlay.picture(E["texts"][1], 1080, 1920)
    assert im.shape[1] == 216 and abs(x + 108 - 270) <= 1 and abs(y + im.shape[0] / 2 - 1440) <= 1 and tuple(im[im.shape[0] // 2, 108]) == (200, 30, 30, 255)
    ask(E, "text_size", number=0, how="more")  # "make the text bigger" is not about the picture
    assert E["texts"][1]["size"] == .2 and E["texts"][0]["size"] > .06
    assert ask(E, "text_size", number=2, how="more")[0] == "Bigger picture" and E["texts"][1]["size"] > .2
    ask(E, "move_text", number=2, place="top")
    assert E["texts"][1]["y"] < .2
    with pytest.raises(wishes.Cannot):
        ask(E, "change_text", number=2, to="x")
    assert ask(E, "remove_text", number=2)[0] == "Picture “red card” removed" and len(E["texts"]) == 1


def test_two_wishes_in_one_sentence_mean_the_numbers_the_user_saw(tmp_path):
    E = edit(texts=[text(), picture(tmp_path), picture(tmp_path, id="p2", t="arrow", kind="arrow", x=.5)])
    ops = [dict(do="remove_text", number=1), dict(do="remove_text", number=3), dict(do="text_size", number=2, how="more"), dict(do="remove_text", number=3)]
    for q in wishes.in_order(ops):
        wishes.do(E, q, {})
    assert [d["t"] for d in E["texts"]] == ["red card"] and E["texts"][0]["size"] > .2
    assert [q["number"] for q in wishes.in_order([dict(do="remove_shot", number=1), dict(do="remove_shot", number=4), dict(do="zoom", number=0)])] == [0, 4, 1]


def test_the_ai_is_told_what_kind_of_picture_it_is(tmp_path):
    assert pictures.listed(text(t="Hello")) == '"Hello"'
    assert pictures.listed(picture(tmp_path, kind="logo", t="play button")) == "PICTURE, logo, lower left: play button"


# ---- example reels
def film(path, w, h):
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"testsrc=s={w}x{h}:r=25:d=1", "-pix_fmt", "yuv420p", str(path)], check=True)
    return path


def test_an_example_reel_trains_both_and_a_wide_video_the_editor(tmp_path, monkeypatch):
    from reelforge.director import both, shelf
    from reelforge.editor import trainer
    monkeypatch.setenv("REELFORGE_HOME", str(tmp_path / "home"))
    monkeypatch.setattr(shelf.Shelf, "look", lambda self: None)
    assert both.give(film(tmp_path / "up.mp4", 72, 128)) == "both" and both.give(film(tmp_path / "wide.mp4", 128, 72)) == "editor"
    (r,), (s,) = trainer.reels(), shelf.REELS.items()
    assert both.id_of(r) == s["id"] and s["example"] and [x["name"] for x in shelf.CREATORS.items()] == ["wide.mp4"]
    both.give(film(tmp_path / "again.mp4", 72, 128))  # the same reel under another name
    assert len(trainer.reels()) == len(shelf.REELS.items()) == 1
    shelf.REELS.add(film(tmp_path / "mine.mp4", 72, 128))  # now a video like it is wanted
    assert not shelf.REELS.items()[0]["example"]


# ---- changes in plain words, as the AI hands them over
def ask(E, do, **k):
    again = {}
    return wishes.do(E, {"do": do, **k}, again), again


def test_text_changes():
    E = edit()
    ask(E, "change_text", number=2, line=3, to="Coffee")
    assert E["texts"][1]["t"] == "1. milk\n2. tea\n3. Coffee"
    ask(E, "text_size", number=2, how="less")
    assert E["texts"][1]["size"] < .06
    ask(E, "text_colour", number=1, to="#ffd400")
    assert E["texts"][0]["fill"] == [1.0, .831, 0.0]
    ask(E, "add_text", text="Follow for part 2", place="bottom", start=1, end=3)
    assert E["texts"][2]["t"].replace("\n", " ") == "Follow for part 2" and E["texts"][2]["a"] == 1 and E["texts"][2]["y"] > .7
    ask(E, "remove_text", number=1)
    assert [d["id"] for d in E["texts"]][:1] == ["t2"]
    with pytest.raises(wishes.Cannot):
        ask(E, "change_text", number=9, to="x")


def test_no_captions_leaves_the_text():
    E = edit(words=[dict(t="hello", a=0, b=9)])
    said, again = ask(E, "captions_off")
    assert E["words"] == [] and len(E["texts"]) == 2 and again == {"captions": False} and "only the text" in said


def test_cutting_takes_picture_sound_and_text_along():
    E = edit()
    ask(E, "cut_out", start=.5, end=1)
    assert [s["end"] for s in E["shots"]] == [15, 45, 75] and E["shots"][1]["t"] == 2.0
    assert [(q["at"], q["dur"]) for q in E["sound"]] == [(0.0, .5), (.5, 2.0)]
    with pytest.raises(wishes.Cannot):
        ask(E, "cut_out", start=0, end=99)


def test_speech_is_never_made_faster():
    with pytest.raises(wishes.Cannot):
        ask(edit(), "speed", number=1, how="more")


# ---- sound
def tone(f, path, seconds, loud):
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"sine=f={f}:r=44100:d={seconds}", "-af", f"volume={loud}", str(path)], check=True)
    return str(path)


def test_the_volumes_that_were_asked_for(tmp_path):
    E = edit(sound=[dict(kind="voice", src=tone(300, tmp_path / "v.wav", 2, .5), t=0.0, at=0.0, dur=2.0), dict(kind="music", src=tone(900, tmp_path / "m.wav", 1, .5), t=0.0, at=0.0, dur=3.0)], level=None)
    before = sound.get(sound.make(E, tmp_path / "a.wav"))
    ask(E, "music_volume", how="off")
    after = sound.get(sound.make(E, tmp_path / "b.wav"))
    assert len(before) == len(after) == 3 * sound.SR
    assert sound.loud(before[int(2.2 * sound.SR):]) > .01 and sound.loud(after[int(2.2 * sound.SR):]) < 1e-4 and sound.loud(after[:sound.SR]) > .01


# ---- the same in the Editor
def words(t, a, n0=0):
    out = []
    for i, w in enumerate(t.split()):
        out.append(Said(w, round(a + i * .3, 2), round(a + i * .3 + .25, 2), 1.0, f"0:{a + i * .3:.1f}"))
    return out


def reel():
    base = dict(x=0.0, y=0.0, w=1.0, h=1.0, come="cut", took=0.0, go="cut", text=[], pictures=[], calm=0.0)
    return {"seconds": 12.0, "size": [1080, 1920], "words": [], "captions": None, "scenes": [
        dict(a=0.0, b=4.0, kind="you", face=[.5, .3, .2]), dict(a=4.0, b=6.0, kind="you", face=[.5, .3, .2]), dict(a=6.0, b=9.0, kind="you", face=[.5, .3, .2]), dict(a=9.0, b=10.0, kind="footage", face=None), dict(a=10.0, b=12.0, kind="graphic", face=None)],
        "things": [dict(base, id="r1", a=4.5, b=5.5, w=.2, h=.1, what="tool_logo"), dict(base, id="r2", a=9.0, b=10.0, whole=True, what="photo", shows="a cat"), dict(base, id="r3", a=10.0, b=12.0, whole=True, what="app_screen"), dict(base, id="r4", a=1.0, b=3.0, w=.2, h=.1, what="tool_logo")]}


def test_the_clips_between_come_along_whole():
    P = reel()
    sides.sort(P, ["me", "other", "me", "side", "side"], [False, True, False, False, False])
    T = {t["id"]: t for t in P["things"]}
    assert set(T) == {"r4", "side2", "side4", "r3"}  # what is drawn on somebody else's clip comes with it; a drawn scene has its own way
    assert T["side2"]["own"] and not T["side4"]["own"] and T["side4"]["shows"] == "a cat" and all(T[k]["what"] == "app_screen" for k in ("side2", "side4"))


def test_a_clip_with_its_own_sound_stands_between_two_sentences():
    W = words("This is the first thing I say. ", 0.0) + words("And that is the second one. ", 3.0)
    h = Heard(W, np.full(600, -20.0), "en", 6)
    S = [Sentence(W[:7]), Sentence(W[7:])]
    P = reel()
    sides.sort(P, ["me", "other", "me", "side", "side"], [False, True, False, False, False])
    R = [Sentence(words("Something else is said here.", 1.0)), Sentence(words("And here as well.", 6.5))]
    at = sides.anchors(P, S, R, {0: 0, 1: 1})
    assert at == {"side2": W[6].id}
    pieces = sides.put_in([Piece(0, 0.0, 6.0, "all")], [h], [(1, 2.0, at["side2"])])
    assert [p.clip for p in pieces] == [0, 1, 0] and pieces[0].b == pieces[2].a and W[6].b <= pieces[0].b <= W[7].a and pieces[1].b == 2.0
    assert [p.clip for p in sides.put_in([Piece(0, 0.0, 6.0, "all")], [h], [(1, 2.0, "")])] == [1, 0]
    assert sides.left(W[6].id, [w.id for w in W], {w.id for w in W[:3]}) == W[2].id  # the sentence was cut out: behind the last one that is left


def test_other_things_stay_beside_a_clip_that_is_heard():
    assert sides.beside(1, 6, [(4, 8)]) == (1, 4) and sides.beside(5, 12, [(4, 8)]) == (8, 12) and sides.beside(1, 3, [(4, 8)]) == (1, 3)
    for a, b in (sides.beside(5, 7, [(4, 8)]), sides.beside(3.9, 8.1, [(4, 8)])):
        assert 0 <= b - a < .2


def test_what_comes_behind_a_clip_in_the_reel_does_so_here():
    from reelforge.director import like
    c = like.Clock([], [], {}, 12.0, 30.0, [(4.0, 20.0), (6.0, 22.0)])
    assert c(6.0) == 22.0 and c(9.0) == 26.0 and c(2.0) == 10.0


def test_the_reels_clips_are_as_loud_as_the_user():
    v = np.concatenate([np.full(48000, .2), np.full(48000, .02), np.full(48000, .2)]).astype(np.float32)
    out = sides.level(v, [Piece(0, 0, 1, ""), Piece(1, 0, 1, ""), Piece(0, 1, 2, "")], {1}, 48000, 1.0, .5)
    assert abs(out[60000] - .1) < .01 and out[10] == v[10]


def test_the_maker_is_not_written_on_the_video():
    P = reel()
    P["things"][0]["text"] = [{"t": "Best free tools"}]
    assert sides.known({"t": "@somebody"}, P) and sides.known({"t": "Best free tools"}, P) and not sides.known({"t": "Top 5 things"}, P)


BOARD = {"seconds": 20.0, "lines": [{"id": "a", "ids": ["a"], "text": "One.", "keep": True, "at": 0.0}, {"id": "b", "ids": ["b"], "text": "Two.", "keep": True, "at": 8.0}, {"id": "c", "ids": ["c"], "text": "Three.", "keep": True, "at": 12.0}],
         "graphics": [], "words": [], "texts": [text()], "subtitles_on": True}


class Says:
    def __init__(self, *ops):
        self.ops = [dict(do="", number=0, line=0, text="", to="", place="", how="", start=0, end=0) | q for q in ops]

    def ask(self, *a, **k):
        return {"instructions": copy.deepcopy(self.ops)}


def test_the_editor_can_do_the_same(tmp_path):
    E = edits.Edits(tmp_path)
    E.ask("everything at once")
    edits.settle(Says({"do": "subtitles_off"}, {"do": "change_text", "number": 1, "to": "New title"}, {"do": "add_text", "text": "Link in bio", "place": "bottom"}, {"do": "zoom", "how": "off"}, {"do": "voice_volume", "how": "more"},
                      {"do": "cut_out", "start": 7.8, "end": 12}, {"do": "music_on", "text": "reel"}, {"do": "subtitle_place", "place": "top"}, {"do": "cannot", "text": "a dancing cat"}), E, BOARD)
    d = E.read()
    assert d["subtitles"] is False and [x["t"] for x in d["texts"]] == ["New title", "Link in bio"] and d["lines"] == {"b": False}
    assert d["set"] == {"zoom": 0.0, "voice": 1.5, "song": True, "beat": False, "sub_place": "top"}
    assert d["requests"][0]["state"] == "done" and "I cannot do this yet: a dancing cat. What I can change" in d["requests"][0]["answer"]
    E.ask("take that back")
    edits.settle(Says({"do": "undo"}), E, BOARD)
    assert "sub_place" not in E.read()["set"]


def test_changes_from_outside_are_checked():
    for op in ({"do": "set", "key": "nonsense", "value": 1}, {"do": "set", "key": "voice", "value": "loud"}, {"do": "set", "key": "sub_colour", "value": "red"}, {"do": "text", "act": "captions_off"}, {"do": "text", "act": "change_text", "number": 7, "to": "x"}):
        with pytest.raises(ReelForgeError):
            edits.do(op, BOARD)
    d = edits._empty()
    edits.do({"do": "set", "key": "voice", "value": 99}, BOARD)(d)
    assert d["set"]["voice"] == 6.0


def test_videos_from_before_do_not_look_changed():
    old = {k: v for k, v in edits._empty().items() if k in edits.KEPT and k not in edits.LATER}
    import json
    assert edits.wanted(edits._empty()) == json.dumps(old, sort_keys=True)


# ---- a reel cut to a song
def test_in_a_song_reel_nothing_of_the_reel_is_taken_unasked():
    who = ["me", "other", "side"]
    assert [remake.usual({"style": "plain", "who": who}, i) for i in range(3)] == [False, True, True]
    assert not any(remake.usual({"style": "song", "who": who}, i) for i in range(3))


def test_a_sung_line_is_a_caption_and_a_title_is_not():
    words = [("winners", 1.4, 1.7), ("never", 1.7, 1.9), ("quit", 1.9, 2.4), ("lives", 13.4, 14)]
    assert plain.sung(text("winners never quit", a=1.3, b=2.6, whole=False), words)
    assert plain.sung(text("KS", a=5.8, b=7.6, whole=False), words)
    assert not plain.sung(text("How I edit my reels", a=0.0, b=3.0, whole=False), words)


# ---- what real filming does to it
def test_a_photo_with_the_colour_of_the_wall_is_not_torn():
    yy, xx = np.mgrid[0:200, 0:220]
    whole = (abs(xx - 110) < 60) & (abs(yy - 100) < 60)
    may = whole.copy()
    torn = whole & ~((xx > 120) & (yy < 90) & ((xx + yy) % 37 > 9))
    assert (pictures.card(torn, may) != whole).sum() < .04 * whole.sum()
    star = whole & (abs(xx - 110) + abs(yy - 100) < 60)
    assert (pictures.card(star, star) == star).all()  # what is no card stays as it is


def test_filming_that_comes_to_rest_is_not_cut_out():
    rng = np.random.default_rng(1)
    F = rng.integers(0, 255, (30, 120, 160, 3), dtype=np.uint8)  # everything moves
    rest = rng.integers(60, 200, (120, 160, 3), dtype=np.uint8)
    for x in range(40, 120):  # a hand that comes to rest, one part after the other
        F[5 + (x - 40) // 9:26 - (x - 40) // 13, 30:90, x] = rest[30:90, x]
    assert pictures.shape(F, 15, (45, 35, 115, 85), [15], []) is None
    F[12:25, 50:70, 60:100] = (250, 210, 0)  # an arrow on top of it
    there, m, _ = pictures.shape(F, 15, (58, 48, 102, 72), [15], [])
    assert (int(np.flatnonzero(there)[0]), int(np.flatnonzero(there)[-1])) == (12, 24) and 700 < m.sum() < 900
    assert (pictures.shape(F, 15, (56, 44, 104, 55), [15], [])[1] == m).all()  # the box shows only its upper edge


class Said1:
    """Of three sentences of the reel the user says only the last."""
    R, pairs = [1, 2, 3], {0: 2}

    def __call__(self, t):
        return .1


def test_a_picture_does_not_shrink_to_a_blink():
    at = sides.moment(Said1(), 11, 4.1)
    assert [round(at(t), 2) for t in (0, 2, 8, 11)] == [0, .75, 2.98, 4.1]
    T = [{"a": 1.0, "b": 1.5}, {"a": 0.0, "b": None}]
    sides.steady(T, [{"a": 2.0, "b": 8.0}, {"a": 0.0, "b": None}], .5)
    assert T[0]["b"] == 2.5 and T[1]["b"] is None


# ---- a reel with its text on a black bar
def test_white_letters_on_black_keep_their_colour():
    import cv2
    im = np.zeros((200, 900, 3), np.uint8)
    cv2.putText(im, "important stuff", (60, 110), cv2.FONT_HERSHEY_SIMPLEX, 2, (250, 250, 250), 6, cv2.LINE_AA)
    im = cv2.GaussianBlur(im, (0, 0), 1.5)
    im[165:] = np.random.default_rng(0).integers(0, 255, (35, 900, 3))  # the picture begins right below
    s = overlay.on_plain(im.astype(np.float32), 60)
    assert min(s["fill"]) > .85 and s["outline"] is None and (s["cov"] > .5).sum() > 2000 and not s["cov"][165:].any()


def test_the_text_of_the_reel_is_no_text_to_be_written():
    asked = "cut the first clip and also add the text that is in the reel on top"
    ops = wishes.meant([dict(do="cut_out", start=3.5, end=3.7), dict(do="add_text", text="the text that is in the reel", number=0)], asked)
    assert [q["do"] for q in ops] == ["cut_out", "copy_text"]
    assert wishes.meant([dict(do="add_text", text="My first reel", number=0)], "add My first reel")[0]["do"] == "add_text"
    assert wishes.meant([dict(do="add_text", text="the text of my reel", number=0)], 'write "the text of my reel"')[0]["do"] == "add_text"
    E = edit(texts=[text(id="n1", t="copy that text from the reel", y=.17), text(id="n2", t="my own line", y=.8)])
    told = wishes.do(E, dict(do="copy_text"), {"reel": lambda: [text(id="t1", t="POV:\nIt works", y=.19)]})
    assert "POV:" in told and [d["id"] for d in E["texts"]] == ["t1", "n2"]
    with pytest.raises(wishes.Cannot):
        wishes.do(E, dict(do="copy_text"), {"reel": lambda: []})


def test_a_film_scene_is_not_asked_of_the_user(tmp_path, monkeypatch):
    from reelforge.editor import people

    class Eye:
        def ask(self, *a, **k):
            return {"shots": [{"number": 1, "shows": "a desk", "from": "filmed by the maker"}, {"number": 2, "shows": "a film", "from": "taken from somewhere else"}]}

    monkeypatch.setattr(people, "pictures", lambda v, p, at, size: {k: np.full((90, 160, 3), 0 if k > 25 else 120, np.uint8) for k in at})
    shots = [{"a": 0, "b": 10}, {"a": 10, "b": 20}, {"a": 20, "b": 40}]
    assert people.taken(Eye(), tmp_path, None, shots, ["me"] * 3, tmp_path) == ["me", "other", "other"]  # the last one is black


def test_a_reel_gets_a_name_and_keeps_it(tmp_path):
    from reelforge.editor import names
    E = edit(texts=[text(t="POV:\nYou finished your day job")])
    assert names.simple(E) == "You finished your day job" and names.simple(edit(texts=[]), "hello my friends") == "Hello my friends"
    names.keep(tmp_path, "Night: shift?")
    assert names.give(tmp_path, E, "", "x") == "Night shift"


# ---- the user's clips on the timeline
def looked(dur, n=0):
    k = max(1, int(dur * 2.5))
    e = np.eye(8, dtype=np.float32)[[n] * k]
    return dict(w=270, h=480, dur=dur, t=[i / 2.5 for i in range(k)], lum=[.4] * k, sharp=[1.0] * k, move=[1.0] * k, faces=[[] for _ in range(k)], emb=e, good=[.1] * k, flipped=[False] * k, lit=[.8] * k, fav=False)


def shot(a, b, n=0):
    return dict(a=a, b=b, emb=np.eye(8, dtype=np.float32)[n], face=None, lum=.4, move=1.0, curve=[0.0, 0.0], tr=None, warm=0.0)


def test_a_clip_starts_where_it_was_put():
    q = remake.moments(shot(0, 60), "me.mp4", looked(10), 4.2, 30)
    assert q[0]["src"] == "me.mp4" and q[0]["t"] == 4.2 and q[0]["sp"] == 1.0 and {k["src"] for k in q} == {"me.mp4"}
    assert remake.moments(shot(0, 60), "me.mp4", looked(10), 9.9, 30)[0]["t"] == pytest.approx(7.95)  # it does not run out
    assert remake.moments(shot(0, 60), "me.mp4", looked(10), None, 30)[0]["t"] <= 7.95


def test_a_short_clip_is_slowed_down_but_not_to_a_crawl():
    q = remake.moments(shot(0, 60), "me.mp4", looked(1.45), None, 30)[0]
    assert q["t"] == 0 and q["sp"] == .7
    with pytest.raises(ReelForgeError):
        remake.moments(shot(0, 60), "me.mp4", looked(.9), None, 30)


def test_captions_stay_off_the_reels_own_shots():
    ev = [dict(t="one", a=0, b=20), dict(t="two", a=20, b=50), dict(t="three", a=50, b=90)]
    assert [(e["t"], e["a"], e["b"]) for e in remake.over(ev, [(30, 60)])] == [("two", 30, 50), ("three", 50, 60)]
    assert remake.over(ev, []) == []


@pytest.fixture()
def timeline(tmp_path, monkeypatch):
    """compose() for a reel of four shots (the third one is black) and two clips, with small test videos."""
    from reelforge.editor import base, library, private, vision
    from reelforge.pipeline import OutputLayout

    lay = OutputLayout(tmp_path).ensure()
    shots = [shot(0, 60, 1), shot(60, 90, 2), shot(90, 120, 3), shot(120, 180, 1)]
    M = dict(style="song", talked=False, who=["me", "side", "side", "me"], own=[False] * 4, music=True, captions=True, voice=.1)
    study_ = dict(shots=shots, n=180, pic=[0, 0, 1, 1], beats=[], down=[], font=None)
    clips = {"a": tmp_path / "a.mp4", "b": tmp_path / "b.mp4"}
    for f, long in ((clips["a"], 8), (clips["b"], 8), (lay.source, 6)):
        f.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"testsrc=s=270x480:r=30:d={long}", "-pix_fmt", "yuv420p", "-preset", "ultrafast", str(f)], check=True)
    lib = {str(clips["a"]): looked(8, 1), str(clips["b"]): looked(8, 2)}
    asked = []
    monkeypatch.setattr(remake, "load_study", lambda root: study_)
    monkeypatch.setattr(remake, "made", lambda root: dict(M))
    monkeypatch.setattr(library, "clips", lambda: clips)
    monkeypatch.setattr(remake, "followed", lambda *a: None)
    monkeypatch.setattr(private, "boxes", lambda pics: [])
    monkeypatch.setattr(vision, "free", lambda: None)
    monkeypatch.setattr(vision, "matting_model", lambda: "m")
    monkeypatch.setattr(base, "matte", lambda F, model: [np.zeros(f.shape[:2], np.float32) for f in F])
    ev = [dict(t="hello", a=0, b=80, x=.5, y=.7, h=.04), dict(t="there", a=95, b=170, x=.5, y=.7, h=.04)]

    def prepare(root, ids, step, captions=True):
        asked.append(ids)
        return SimpleNamespace(fps=30, width=270, height=480), study_, {str(clips[k]): lib[str(clips[k])] for k in ids or clips}, ev, [], lay
    monkeypatch.setattr(remake, "prepare", prepare)
    ctx = SimpleNamespace(run=lambda k, fn, **kw: fn(), skip=lambda *a: None, progress_for=lambda k: lambda *a: None)
    make = lambda **k: remake.compose(lay, remake.RemakeOptions("r.mp4", tmp_path, phase="edit", **k), ctx)  # noqa: E731
    return make, M, asked, tmp_path, clips


def test_only_the_shots_with_a_clip_change(timeline):
    make, M, asked, root, clips = timeline
    E = make(slots={"3": {"clip": "b", "start": 1.5}, "0": {"clip": "a", "start": 2.0}})
    S = E["shots"]
    assert [bool(s.get("reel")) for s in S] == [False, True, True, False] and [s["end"] for s in S] == [60, 90, 120, 180]  # the black one stays where it is
    assert [(s["src"], s["t"]) for s in (S[0], S[3])] == [(str(clips["a"]), 2.0), (str(clips["b"]), 1.5)]  # as put, although the other one looks more alike
    assert E["placed"] == [0, 3] and sorted(asked[-1]) == ["a", "b"] and E["sound"][0]["kind"] == "reel"
    assert E["words"] and all(w["b"] <= 60 or w["a"] >= 120 for w in E["words"])
    assert not any(s.get("tr") or s.get("fx") for s in S) and remake.choices(root)["slots"]["0"] == {"clip": "a", "start": 2.0}


def test_effects_when_asked_do_not_move_the_clips(timeline):
    make, *_, clips = timeline
    S = make(slots={"0": {"clip": "b", "start": 2.0}}, effects=True)["shots"]
    assert S[0]["src"] == str(clips["b"]) and [bool(s.get("reel")) for s in S] == [False, True, True, True]


@pytest.mark.parametrize("effects", [None, True])
def test_a_clip_does_what_the_reel_does_when_it_does_it(timeline, monkeypatch, effects):
    make, *_, clips = timeline
    at = [1.0 + k * .05 for k in range(60)]
    monkeypatch.setattr(remake, "followed", lambda *a: at)
    remake.load_study(None)["shots"][0]["dim"] = [[], [.7, .3]]
    s = make(slots={"0": {"clip": "a", "start": 4.0, "follow": True}}, effects=effects)["shots"][0]
    assert s["t"] == 1.0 and len(s["pace"]) == 60 and s["pace"][-1] == pytest.approx(2.95) and s["sp"] == 1 and s["dim"] == [[], [.7, .3]]
    s = make(slots={"0": {"clip": "a", "start": 4.0, "follow": False}}, effects=effects)["shots"][0]
    assert s["t"] == 4.0 and "pace" not in s  # the user's own start stays


def test_an_email_address_on_a_filmed_screen_is_marked(timeline, monkeypatch):
    from reelforge.editor import private

    monkeypatch.setattr(private, "boxes", lambda pics: [[.1, .1, .4, .2]] if len(pics) == 3 else [])
    S = timeline[0](slots={"0": {"clip": "a", "start": 1.0}})["shots"]
    assert S[0]["hide"] == [[.1, .1, .4, .2]] and not any(s.get("hide") for s in S[1:])  # what the reel shows is left alone


def test_a_clip_that_is_gone_is_said(timeline):
    with pytest.raises(ReelForgeError):
        timeline[0](slots={"0": {"clip": "gone", "start": None}})


def test_the_users_voice_with_clips_that_are_silent(timeline, monkeypatch):
    from reelforge.director import make as talk, roughcut

    make, M, asked, root, clips = timeline
    M.update(style="plain", talked=True, captions=False, music=False)
    words_ = [Said(t, 1 + i * .4, 1.3 + i * .4) for i, t in enumerate("this is what I want to tell you".split())]
    monkeypatch.setattr(talk, "hear", lambda L, *a: [Heard(words_, 8.0) if p == clips["a"] else None for p in L])
    monkeypatch.setattr(roughcut, "rough", lambda H: SimpleNamespace(pieces=[Piece(0, 1.0, 5.0, "this is what I want to tell you")]))
    E = make(slots={"0": {"clip": "a", "start": None}, "1": {"clip": "b", "start": 3.0}})
    assert E["voice"] and any(s["src"] == str(clips["b"]) and s["t"] == 3.0 for s in E["shots"])
    assert sorted(s["of"] for s in E["shots"] if s.get("reel")) == [2, 3] and M["own"] == [False] * 4


def test_changes_in_words_know_the_timeline():
    E = edit(voice=False, placed=[0])
    for w in ("use_my_clip", "other_clip"):
        with pytest.raises(wishes.Cannot, match="Put one there"):
            wishes.do(copy.deepcopy(E), dict(do=w, number=2), {})
    with pytest.raises(wishes.Cannot, match="only clip"):
        wishes.do(copy.deepcopy(E), dict(do="use_reel_clip", number=1), {})
    again = {}
    wishes.do({**E, "placed": [0, 1]}, dict(do="use_reel_clip", number=1), again)
    assert again["clip"] == {0: "reel"}


def test_a_long_line_is_read_in_pieces(monkeypatch):
    cov = np.zeros((40, 700), np.float32)
    for x in range(0, 700, 20):
        cov[5:35, x:x + 16] = 1
    for x in (200, 420):
        cov[:, x:x + 20] = 0  # between two words
    wide = []

    def reads(img):
        wide.append(img.shape[1] / img.shape[0])
        return ("wrong", .7) if wide[-1] > 8 else ("word", .9)
    monkeypatch.setattr(overlay, "read", reads)
    assert overlay.read_long(cov)[0] == "word word word"
    monkeypatch.setattr(overlay, "read", lambda img: ("the whole line", .99) if img.shape[1] / img.shape[0] > 8 else ("word", .9))
    assert overlay.read_long(cov) == ("the whole line", .99)
