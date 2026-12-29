"""The same reel again with the user in it: what is measured in a reel, whose line is whose, and when everything comes."""
import json
from types import SimpleNamespace

import numpy as np
import pytest

from reelforge.director import like, motion, pattern
from reelforge.director.direct import sentences
from reelforge.director.listen import Said


def words(text: str, at: float = 0.0, each: float = 0.4) -> list[Said]:
    return [Said(w, round(at + i * each, 3), round(at + i * each + each * 0.9, 3), 1.0, f"0:{at + i * each:.2f}") for i, w in enumerate(text.split())]


def thing(i: str, a: float, b: float, **k) -> dict:
    return {"id": i, "a": a, "b": b, "x": 0.1, "y": 0.1, "w": 0.2, "h": 0.1, "round": 0.2, "colour": "#ffffff", "colour2": "", "across": False, "come": "cut", "took": 0.0, "go": "cut", "text": [], "pictures": [], "calm": 1.0, "what": "tool_logo", "name": "ChatGPT", "shows": "a logo"} | k


REEL = sentences(words("Stop paying for ChatGPT today.") + words("Use Gemini because it is free.", 3) + words("It even makes pictures.", 7))
MINE = sentences(words("Aap ChatGPT ke liye paise mat do.") + words("Main aapko batata hoon.", 4) + words("Gemini bilkul free hai.", 7) + words("Pictures bhi banata hai.", 10))
P = {"seconds": 10.0, "size": [1080, 1920], "scenes": [], "captions": None}


def clock(pairs):
    return like.Clock(REEL, MINE, pairs, 10.0, 12.0)


def test_only_pairs_in_order_are_kept():
    assert like.in_order({0: 0, 1: 2, 2: 1, 3: 2}) == {0: 0, 2: 1, 3: 2}
    assert like.in_order({}) == {}


def test_a_logo_comes_when_the_user_says_the_same_word():
    c = clock({0: 0, 2: 1, 3: 2})
    said_in_reel, said_by_me = REEL[0].words[3].a, MINE[0].words[1].a
    assert c(said_in_reel) == pytest.approx(said_by_me, abs=0.01)
    assert MINE[2].a <= c(REEL[1].a + 1.6) <= MINE[2].b  # no word in common there: the same share of the sentence


def test_a_logo_comes_even_if_its_name_is_never_said():
    T, notes = like.schedule(P | {"things": [thing("r1", 8.0, 9.5, name="Canva")]}, clock({0: 0, 2: 1, 3: 2}), 12.0)
    assert [t["name"] for t in T] == ["Canva"] and MINE[3].a - 0.3 <= T[0]["a"] <= MINE[3].b and not notes


def test_what_the_user_never_talks_about_is_left_out_and_told():
    T, notes = like.schedule(P | {"things": [thing("r1", 3.4, 5.0)]}, clock({0: 0, 3: 2}), 12.0)
    assert T == [] and "do not say" in notes[0]


def test_the_creators_own_mark_never_comes_over():
    handle = [{"t": "@somebody", "x": 0.1, "y": 0.1, "w": 0.5, "h": 0.2, "colour": "#000000", "font": "Inter-500"}]
    T, notes = like.schedule(P | {"things": [thing("r1", 0, 2, what="creator_mark", name="somebody"), thing("r2", 0.2, 2, text=handle)]}, clock({0: 0, 2: 1, 3: 2}), 12.0, {"handle": "@me"})
    assert [t["from"] for t in T] == ["r2"] and T[0]["text"][0]["t"] == "@me" and "own mark" in notes[0]
    assert "@somebody" not in json.dumps(T)


def test_another_script_follows_order_and_length():
    c = clock({})
    assert c.loose and c(5.0) == pytest.approx(6.0)


def test_numbers_that_were_not_said_are_told():
    price = [{"t": "₹499 a month", "x": 0, "y": 0, "w": 1, "h": 1, "colour": "#000000", "font": "Inter-500"}]
    T, _ = like.schedule(P | {"things": [thing("r1", 0, 2, text=price)]}, clock({0: 0, 2: 1, 3: 2}), 12.0)
    assert like.unsaid(T, [w for s in MINE for w in s.words]) and not like.unsaid(T, words("it costs 499 rupees"))


def test_things_seen_together_are_drawn_together():
    L = like.shots([thing("a", 1, 3), thing("b", 2, 4), thing("c", 6, 7)])
    assert [(round(a, 1), round(b, 1), len(q)) for a, b, q in L] == [(1, 4, 2), (6, 7, 1)]
    assert L[0][2][1]["a"] == 1 and "what" not in L[0][2][0]


LOOK = {"font": "Inter-500", "size": 0.04, "colour": "#000000", "x": 0.5, "y": 0.86, "rows": 1, "bar": {"colour": "#ffffff", "up": 0.008, "down": 0.008, "side": 0.02}, "case": "lower", "stops": False, "words": 3, "wide": 0.8, "seen": 9, "ratio": 9 / 16}


@pytest.mark.skipif(not (pattern_fonts := __import__("reelforge.paths", fromlist=["models_dir"]).models_dir() / "fonts" / "google" / "Inter-500.ttf").is_file(), reason="fonts are not downloaded")
def test_subtitles_are_written_as_in_the_reel():
    q = like.subtitles(LOOK, words("Stop paying for ChatGPT today. Use Gemini, it is free."))
    text = [x["line"] for x in q]
    assert " ".join(text) == "stop paying for chatgpt today use gemini it is free" and all(len(t.split()) <= 3 for t in text)
    assert all(a["b"] <= b["a"] + 1e-6 for a, b in zip(q, q[1:])) and q[0]["colour"] == "#ffffff"


@pytest.fixture(scope="module")
def reel(tmp_path_factory):
    """A filmed-looking wall with a card that is there from 2.0 to 5.0 s, and a cut at 7.0 s."""
    import cv2
    f = tmp_path_factory.mktemp("reel") / "reel.mp4"
    W, H, fps = 640, 360, 30
    rng = np.random.default_rng(3)
    walls = [cv2.GaussianBlur(cv2.resize(rng.integers(20, 130, (18, 32, 3), np.uint8), (W, H), interpolation=cv2.INTER_CUBIC), (0, 0), 3) for _ in range(2)]
    v = cv2.VideoWriter(str(f), cv2.VideoWriter_fourcc(*"mp4v"), fps, (W, H))
    for k in range(9 * fps):
        p = walls[k >= 7 * fps].copy()
        if 2 * fps <= k < 5 * fps:
            cv2.rectangle(p, (64, 72), (256 - 1, 180 - 1), (240, 230, 225), -1)
            cv2.circle(p, (160, 115), 18, (30, 60, 220), -1)
        v.write(p)
    v.release()
    return f


def test_a_card_is_found_where_and_when_it_is(reel):
    L = pattern.things(reel, 0, 6.8, (640, 360))
    assert len(L) == 1
    t = pattern.closer(reel, L[0], (640, 360), 30, 0, 7)
    assert t.a == pytest.approx(2.0, abs=0.1) and t.b == pytest.approx(5.0, abs=0.1)
    assert (t.x, t.y, t.w, t.h) == pytest.approx((0.1, 0.2, 0.3, 0.3), abs=0.03)
    assert t.come == "cut" and t.round < 0.1


def test_the_logo_on_it_is_cut_out(reel, tmp_path):
    import cv2
    t = pattern.inside(reel, pattern.Thing(2.0, 5.0, 0.1, 0.2, 0.3, 0.3), (640, 360), lambda img: [], tmp_path, "t")
    assert len(t.pictures) == 1
    q = cv2.imread(t.pictures[0]["file"], cv2.IMREAD_UNCHANGED)
    h, w = q.shape[:2]
    assert q[h // 2, w // 2, 3] == 255 and q[0, 0, 3] < 40 and abs(int(q[h // 2, w // 2, 2]) - 220) < 25


def test_a_card_is_no_cut_but_another_picture_is(reel):
    from reelforge.probe import probe
    assert pattern._cuts(reel, probe(reel), [2.0, 5.0, 7.0]) == [7.0]


@pytest.mark.skipif(bool(motion.ready()), reason=motion.ready() or "ready")
def test_a_measured_card_is_drawn_where_it_was(reel, tmp_path):
    t = pattern.inside(reel, pattern.Thing(2.0, 5.0, 0.1, 0.2, 0.3, 0.3), (640, 360), lambda img: [], tmp_path, "t")
    q = {k: v for k, v in t.__dict__.items() if k not in ("fill", "what", "calm")} | {"id": "r1", "a": 0.0, "b": 1.5}
    d = motion.render([motion.Shot("placed", {"things": [q]}, 1.5, "wide", "full", True)], tmp_path)[0]
    assert d.path, d.faults
    same = like.likeness(reel, {"things": [t.__dict__ | {"id": "r1"}]}, {"r1": (d.path, 0.7)}, (640, 360))
    assert same["r1"] > 90


def test_the_words_of_a_copied_card_can_be_changed_and_nothing_else_is_promised():
    from reelforge.director import edits
    from reelforge.errors import ReelForgeError
    board = {"graphics": [{"id": "r1", "place": "reel", "words": {"0": "Final Round", "1": "AI"}, "state": "done"}], "lines": []}
    d = edits._empty()
    edits.do({"do": "graphic_words", "id": "r1", "words": {"0": "My own tool", "1": "AI"}}, board)(d)
    q = like.reworded({"text": [{"t": "Final Round", "w": 0.6}, {"t": "AI", "w": 0.2}]}, d["graphics"]["r1"]["steps"])
    assert [p["t"] for p in q["text"]] == ["My own tool", "AI"] and "free" not in q["text"][1]
    for what in ("graphic_ask", "graphic_make", "graphic_new"):
        with pytest.raises(ReelForgeError):
            edits.do({"do": what, "id": "r1", "text": "make it blue"}, board)
    edits.do({"do": "graphic_gone", "id": "r1"}, board)(d)
    assert d["graphics"]["r1"]["gone"]


def test_subtitles_on_a_bar_keep_their_bar_and_their_letters(tmp_path):
    """The bar reaches further than the letters are high, and the reader cuts through the tails of the letters."""

    import cv2
    from PIL import Image, ImageDraw, ImageFont

    from reelforge.models import BBox
    from reelforge.paths import models_dir
    face = models_dir() / "fonts" / "google" / "Inter-500.ttf"
    if not face.is_file():
        pytest.skip("the fonts are not installed")
    W, H, say = 1280, 720, "they only copy what you type"
    f = ImageFont.truetype(str(face), 34)
    x0, y0, x1, y1 = f.getbbox(say)
    left, top = (W - x1) // 2, 600
    pic = Image.fromarray(np.random.default_rng(1).integers(0, 90, (H, W, 3), np.uint8))
    d = ImageDraw.Draw(pic)
    d.rounded_rectangle((left - 44, top + y0 - 6, left + x1 + 44, top + y1 + 6), 6, fill="white")
    d.text((left, top), say, font=f, fill="black")
    out = cv2.VideoWriter(str(tmp_path / "r.mp4"), cv2.VideoWriter_fourcc(*"mp4v"), 30, (W, H))
    for _ in range(150):
        out.write(np.asarray(pic)[:, :, ::-1])
    out.release()
    read = lambda img: [SimpleNamespace(text=say, conf=0.99, box=BBox(x=left / W, y=(top + y0) / H, w=x1 / W, h=(y1 - y0 - 6) / H))]
    words = [Said(w, 0.2 + 0.7 * i, 0.8 + 0.7 * i, 1.0) for i, w in enumerate(say.split())]
    c = pattern.captions(tmp_path / "r.mp4", (W, H), words, read, 5.0)
    assert c["font"].split("-")[0] in ("Inter", "InterTight", "Geist") and c["bar"] and c["bar"]["colour"] > "#f0f0f0"
    assert abs(c["bar"]["side"] * W - 44) < 5 and c["bar"]["up"] * H < 12 and c["bar"]["down"] * H < 12


def test_the_same_writing_has_the_same_letters_everywhere():
    card = lambda near: SimpleNamespace(text=[{"t": "Final Round", "near": near}])
    L = [card({"Inter-500": 0.8, "Geist-600": 0.78}), card({"Inter-500": 0.7, "Geist-600": 0.71}), SimpleNamespace(text=[{"t": "?", "near": {}}])]
    pattern.dress(L)
    assert [q.text[0]["font"] for q in L] == ["Inter-500", "Inter-500", "Geist-600"] and "near" not in L[0].text[0]


def test_bars_are_cut_away_and_dark_filming_is_no_drawing(tmp_path):
    """With black bars around it a filmed shot looked like a drawn ground: the creator's own footage would have been copied."""
    import cv2
    r = np.random.default_rng(2)
    out = cv2.VideoWriter(str(tmp_path / "bars.mp4"), cv2.VideoWriter_fourcc(*"mp4v"), 30, (360, 640))
    for i in range(90):
        f = np.zeros((640, 360, 3), np.uint8)
        f[220:420] = r.integers(0, 255, (200, 360, 3)) if i < 45 else r.integers(0, 90, (200, 360, 3))
        out.write(f)
    out.release()
    x, y, w, h = pattern.area(tmp_path / "bars.mp4", 3.0, (360, 640))
    assert (x, w) == (0.0, 1.0) and abs(y - 220 / 640) < 0.03 and abs(h - 200 / 640) < 0.05
    assert pattern._seen(tmp_path / "bars.mp4", 0.2, 1.3, (360, 640), (x, y, w, h))["kind"] == "footage"
    T = lambda calm, text, pictures: pattern.Thing(0, 1, 0, 0, 1, 1, calm=calm, text=text, pictures=pictures)
    word, half = [{"t": "Plan"}], [{"w": 0.7, "h": 0.6}]
    assert pattern.drawn(T(0.9, word, [])) and not pattern.drawn(T(0.6, word, [])) and not pattern.drawn(T(0.9, [], half)) and not pattern.drawn(T(0.9, word, half))


def test_a_subtitle_never_leaves_the_picture_and_can_be_read():
    look = {"font": "Inter-500", "size": 0.045, "colour": "#000000", "x": 0.82, "y": 0.86, "rows": 1, "bar": None, "case": "as said", "stops": False, "words": 4, "wide": 0.9, "ratio": 9 / 16}
    q = like.subtitles(look, [Said(w, i * 0.4, i * 0.4 + 0.3, 1.0) for i, w in enumerate("these apps stay hidden all the time.".split())])
    from PIL import ImageFont
    from reelforge.paths import models_dir
    face = models_dir() / "fonts" / "google" / f"{q[0]['font']}.ttf"
    for r in q:
        half = ImageFont.truetype(str(face), 200).getlength(r["line"]) / 200 * r["size"] / look["ratio"] / 2
        assert r["x"] + half <= 0.985 and r["x"] - half >= 0.015 and r["colour"] == "#ffffff"


def test_the_user_stands_where_the_person_in_the_reel_stands():
    from pathlib import Path

    from reelforge.director import assemble, polish
    P2 = {"scenes": [{"a": 0, "b": 4, "kind": "you", "face": [0.68, 0.3, 0.2]}, {"a": 4, "b": 5, "kind": "graphic", "face": None}]}
    assert like.stand(P2) == 0.68 and like.stand({"scenes": []}) == 0.5
    c = assemble.Clip(Path("x.mp4"), 1920, 1080, (0.5, 0.4), False, None, 0.68)
    assert abs(polish.framed(c, 1080, 1920)[0] - 0.68) < 0.01
    assert abs(polish.framed(c, 1920, 1080)[0] - 0.5) < 0.01  # nothing is cut off here, so nothing can move


def test_a_moving_computer_screen_is_no_design():
    at = lambda *b: dict(zip("xywh", b)) | {"what": like.TAKEN}
    scraps = [at(0.0, 0.0, 0.77, 0.59), at(0.0, 0.07, 0.13, 0.93), at(0.02, 0.0, 0.26, 0.22), at(0.0, 0.0, 1.0, 0.16)]
    window, half, whole = at(0.07, 0.6, 0.86, 0.28), at(0.0, 0.0, 1.0, 0.5), at(0.0, 0.0, 1.0, 1.0)
    assert all(map(like.scrap, scraps)) and not any(map(like.scrap, [window, half, whole]))
    assert like.only_a_screen({"things": scraps}) and not like.only_a_screen({"things": [*scraps[:2], window, half]})
    assert not like.only_a_screen({"things": scraps, "talk": True})
