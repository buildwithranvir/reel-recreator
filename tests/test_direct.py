"""Choosing what is on screen, subtitles, framing, and a whole small video from beginning to end without the AI."""
import json
import subprocess

import numpy as np
import pytest

from reelforge.director import assemble, broll, direct, make
from reelforge.director.listen import Heard, Said
from reelforge.director.roughcut import Piece, rough


def words(text: str, t=0.3):
    out = []
    for w in text.split():
        out.append(Said(w, round(t, 2), round(t + 0.28, 2)))
        t += 0.34 + (0.4 if w[-1] in ".!?" else 0)
    return out


SCRIPT = ("Hi there and welcome back. A context window is like a desk that can only hold so many pages. When it is full, the oldest pages fall off. I love this one. "
          "Tokens are why long chats get expensive because every message sends everything again. See you soon, take care of yourself.")


def test_graphics_keep_away_from_the_start_and_from_each_other():
    S = direct.sentences(words(SCRIPT))
    assert len(S) == 6
    end = S[-1].b + 0.3
    M = direct.moments(S, [(0, 0, 10), (1, 1, 9), (2, 2, 8), (4, 4, 7)], 0.6, end)
    assert M and M[0].a >= direct.FACE_FIRST and all(q.a - p.b >= direct.FACE_BETWEEN for p, q in zip(M, M[1:]))
    assert all(direct.SHORT - 0.7 <= m.b - m.a <= direct.LONG + 3 for m in M)
    assert direct.moments(S, [(1, 1, 9)], 0.02, end) == []  # no room for graphics
    assert direct.choose(None, S)  # works without the AI


def test_subtitles_are_short_and_never_overlap():
    for tall in (False, True):
        L = direct.captions(words(SCRIPT), tall)
        assert all(len(t) <= (46 if not tall else 30) for _, _, t in L)
        assert all(a < b for a, b, _ in L) and all(p[1] <= q[0] + 1e-6 for p, q in zip(L, L[1:]))
        assert " ".join(t for *_, t in L).split()[:3] == ["Hi", "there", "and"]


def test_words_get_their_new_times():
    h = Heard(words("One two three. Four five six."), np.full(800, -60.0), "en", 8)
    for w in h.words:
        h.loud[int(w.a * 100):int(w.b * 100)] = -15
    cut = rough([h])
    W = direct.spoken(cut, [h])
    assert [w.text for w in W] == [w.text for w in h.words] and W[0].a < 0.2
    assert all(p.b <= q.a + 0.01 for p, q in zip(W, W[1:])) and W[-1].b <= sum(p.b - p.a for p in cut.pieces)


@pytest.mark.parametrize("w,h,face", [(1920, 1080, (0.5, 0.4)), (1080, 1920, (0.5, 0.3)), (3840, 2160, (0.95, 0.1)), (720, 576, (0.1, 0.9)), (1920, 1080, (0.02, 0.5))])
def test_framing_never_leaves_the_picture(w, h, face):
    import re
    c = assemble.Clip(None, w, h, face, False)
    for shape in assemble.SIZES.values():
        for close in (1.0, 1.07):
            sw, sh, cw, ch, x, y = map(int, re.search(r"scale=(\d+):(\d+).*crop=(\d+):(\d+):(\d+):(\d+)", assemble.framing(c, *shape, close)).groups())
            assert (cw, ch) == shape and x + cw <= sw and y + ch <= sh and abs(sw / sh - w / h) < 0.02


def test_a_whole_video_without_ai(tmp_path, monkeypatch):
    clip = tmp_path / "take one's.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=s=640x360:r=24:d=9", "-f", "lavfi", "-i", "sine=f=220:d=9", "-shortest", "-pix_fmt", "yuv420p", str(clip)], check=True)
    h = Heard(words("This is the first line here. ", 1.0) + words("And this is the second one.", 5.0), np.full(900, -65.0), "en", 9)
    for w in h.words:
        h.loud[int(w.a * 100):int(w.b * 100)] = -15
    monkeypatch.setattr(make, "hear", lambda *a: [h])
    monkeypatch.setattr(make, "check_words", lambda *a: [])
    seen = []
    r = make.make(make.Order(clips=[clip], shapes=["wide", "tall"]), tmp_path / "work", None, lambda k, s, **more: seen.append(k))
    assert set(r["files"]) == {"wide", "tall"} and r["seconds"] < 6 and not [n for n in r["notes"] if "length" in n or "black" in n]
    assert seen == sorted(seen) and seen[-1] == 1.0
    info = json.loads(subprocess.run(["ffprobe", "-v", "error", "-show_streams", "-of", "json", r["files"]["tall"]], capture_output=True, text=True).stdout)["streams"]
    assert (info[0]["width"], info[0]["height"]) == (1080, 1920)


def test_pieces_and_graphics_fill_every_frame(tmp_path, monkeypatch):
    made = []
    monkeypatch.setattr(assemble, "_run", lambda args, what, wait=0: (made.append(int(args[args.index("-frames:v") + 1])), open(args[-1], "w").close()))
    monkeypatch.setattr(assemble, "codec", lambda: ("-c:v", "x"))
    clip = tmp_path / "a.mp4"
    clip.write_text("x")
    C = [assemble.Clip(clip, 1920, 1080, (0.5, 0.4), False)]
    P = [Piece(0, 1.013, 3.4, ""), Piece(0, 5.0, 7.777, ""), Piece(0, 9.1, 12.0, "")]
    total = sum(p.b - p.a for p in P)
    assemble.film(C, P, [(1.5, 4.0, clip), (6.0, total, clip)], "wide", tmp_path / "f")
    assert sum(made) == round(total * assemble.FPS)


def test_extra_clips_only_where_they_fit():
    S = direct.sentences(words(SCRIPT))
    clips = [{"seconds": 8.0, "what": "a desk full of paper", "usable": True}, {"seconds": 1.0, "what": "short", "usable": True}, {"seconds": 9.0, "what": "a beach", "usable": True}, {"seconds": 9.0, "what": "", "usable": False}]

    class B:
        def ask(self, system, text, schema=None, **k):
            assert schema["properties"]["places"]["items"]["properties"]["clip"]["enum"] == [1, 3]  # too short and unusable ones are not offered
            return {"places": [{"clip": 1, "sentence": 2, "fits": 9}, {"clip": 3, "sentence": 5, "fits": 4}]}

    want = broll.choose(B(), S, clips)
    L = broll.place(S, want, [], clips)
    assert len(L) == 1 and L[0].clip == 0 and S[1].a - 0.1 <= L[0].a and L[0].b <= S[2].a and L[0].start + L[0].b - L[0].a <= 8
    assert broll.place(S, want, [direct.Moment(S[1].a, S[1].b, "")], clips) == []  # never over a graphic
    close = direct.Moment(L[0].b + 0.4, L[0].b + 5, "")
    assert broll.place(S, want, [close], clips)[0].b == close.a  # no glimpse of the face in between


def test_a_clip_is_described_from_one_sheet(tmp_path):
    from PIL import Image
    p = tmp_path / "x.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=s=320x568:r=25:d=3", "-pix_fmt", "yuv420p", str(p)], check=True)

    class B:
        def ask(self, *a, images=(), **k):
            assert Image.open(images[0]).size == (1344, 448)
            return {"what": "a test card", "usable": True}

    assert broll.describe(B(), p, tmp_path / "s" / "x.jpg")["what"] == "a test card"


def test_floating_graphics_fill_what_the_full_ones_leave():
    S = direct.sentences(words("This is how the video opens today. " + "A small model runs on your own laptop without any internet. " * 8))
    total = S[-1].b + 0.5
    want = [(2, 2, 9, "full"), (4, 4, 5, "beside"), (5, 5, 5, "full")]
    full = direct.moments(S, want, 0.2, total)
    side = direct.asides(S, want, full, 0.4, total)
    assert len(full) >= 1 and len(side) >= 2 and side[0].a < 1.0  # the opening is never bare
    for m in side:
        assert direct.BESIDE[0] <= m.b - m.a <= direct.BESIDE[1] + 0.6
        assert not any(m.a < q.b and m.b > q.a for q in [*full, *[x for x in side if x is not m]])
    assert direct.asides(S, want, full, 0, total) == [] or sum(m.b - m.a for m in direct.asides(S, want, full, 0, total)) <= 1


def test_a_story_that_is_cut_off_ends_with_a_whole_sentence():
    from reelforge.director import make

    class B:
        def ask(self, *a, **k):
            return {"about": "It shows a local AI. No fees. They can study moreHILL and"}
    assert make.story_of(B(), direct.sentences(words("Hello there."))) == "It shows a local AI. No fees."


def test_a_full_graphic_at_five_seconds_is_too_late_for_an_opening():
    S = direct.sentences(words("My wifi is off and this model is about to test me on my own notes. " + "When you use a chatbot it runs somewhere else on a server. " * 5))
    total, want = S[-1].b + 0.5, [(1, 1, 10, "full")]
    full = direct.moments(S, want, 0.4, total)
    assert full[0].a > direct.OPENS and direct.asides(S, want, full, 0.4, total)[0].a < 1.0


def test_no_long_stretch_stays_bare_even_when_the_share_is_used_up():
    S = direct.sentences(words("A small model runs on your own laptop without any internet. " * 12))
    total = S[-1].b + 0.5
    side = direct.asides(S, [], [], 0.1, total)
    ends = [0.0, *(x for m in side for x in (m.a, m.b)), total]
    assert max(b - a for a, b in zip(ends[::2], ends[1::2])) <= direct.BARE + 1.5


def test_a_small_card_fills_its_picture_in_the_timeline(tmp_path):
    from reelforge import ffmpeg
    from reelforge.director import make
    f = tmp_path / "card.mov"
    ffmpeg.ffmpeg(["-f", "lavfi", "-i", "color=black@0:s=1080x1920:r=30:d=0.5,format=rgba,drawbox=x=300:y=1200:w=480:h=240:color=red@1:t=fill:replace=1", "-c:v", "qtrle", str(f)], what="test")
    x, y, w, h = make.filled(f)
    assert 260 <= x <= 300 and 1160 <= y <= 1200 and 780 <= x + w <= 830 and 1440 <= y + h <= 1490
    small = make.preview(f)
    s = next(s for s in ffmpeg.ffprobe_json(small)["streams"] if s.get("width"))
    assert small.suffix == ".mp4" and (s["width"], s["height"]) == (960, 540)
