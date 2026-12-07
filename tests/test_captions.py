"""Caption refinement: spacing, spelling, scene text, repeats."""

from __future__ import annotations

from types import SimpleNamespace as NS

from reelforge.analyzers import captions as C
from reelforge.models import BBox, TextEvent


def _words(*ws):
    return C._words(NS(segments=[NS(words=[NS(text=t, start=s, end=s + 0.3) for s, t in ws])]))


def _ev(i, text, start, end, x=0.4, y=0.45, w=0.2, h=0.08, conf=0.95):
    return TextEvent(id=str(i), text=text, start=start, end=end, bbox=BBox(x=x, y=y, w=w, h=h), color="#FFFFFF",
                     font_px=50, lines=1, kind="caption", confidence=conf, samples=3)


def test_spacing_and_spelling():
    w = _words((0, "pay"), (0.3, "me"), (1, "confused"), (2, "let"), (2.2, "me"), (3, "what"), (3.2, "I"), (4, "Nike"))
    v = C.COMMON | {x.key for x in w}
    fix = lambda t, at: C.fix_spelling(t, at, at + 0.3, w, v)  # noqa: E731
    assert fix("payme", 0) == "pay me"
    assert fix("CONFOSED", 1) == "CONFUSED"
    assert fix("lemme", 2) == "lemme"  # what is on screen stands
    assert fix("Nikey", 4) == "Nikey"
    assert fix("whatit", 3) == "what it"


def test_scene_text_is_set_aside():
    said = ["you", "ever", "get", "tired", "life"]
    w = _words(*[(k * 0.5, t) for k, t in enumerate(said)])
    evs = [_ev(k, t, k * 0.5, k * 0.5 + 0.4) for k, t in enumerate(said)]
    junk = [_ev(10, "11", 0, 1, x=0.1, y=0.1), _ev(11, "Enter", 1, 2, x=0.8, y=0.9), _ev(12, "Q}-{", 0, 1, x=0.7, y=0.2)]
    kept, scene, anchors = C.sort_events(evs + junk, w)
    assert {e.text for e in kept} == set(said) and {e.id for e in scene} == {"10", "11", "12"} and anchors[0].n == 5


def test_repeats_merge():
    out = C.merge_repeats([_ev(1, "survive", 0, 1), _ev(2, "survive", 1.1, 2), _ev(3, "survive", 5, 6)])
    assert [(e.start, e.end) for e in out] == [(0, 2), (5, 6)]


def test_caption_layers_keep_to_their_time():
    from reelforge.analyzers.textstyle import _tidy_timing
    from reelforge.models import FontGuess, TextKey, TextLayer

    evs = [_ev("a", "it", 0.1, 0.4), _ev("b", "lost", 0.4, 0.6)]
    key = lambda t, o: TextKey(t=t, x=1, y=1, opacity=o)  # noqa: E731
    la = TextLayer(event_id="a", kind="caption", text="it", start=-0.2, end=1.2, font=FontGuess(family="F", style="R"),
                   size=50, fill="#FFFFFF", position=(1, 1), animation="fade",
                   keys=[key(0.1, 100), key(0.2, 28), key(0.3, 100), key(1.1, 24), key(-0.2, 0)])
    _tidy_timing([la], evs, 30)
    assert la.start <= 0.1 and la.end == 0.4
    assert all(la.start <= k.t <= la.end and k.opacity == 100 for k in la.keys) and "fade" not in la.animation


def test_similar_song_lines_stay_apart():
    from reelforge.analyzers.ocr import Detection, _merge_runs, track_detections

    det = lambda t: [Detection(BBox(x=0.3, y=0.9, w=0.3, h=0.04), t, 0.99)]  # noqa: E731
    assert len(track_detections([det("but you gotta survive")] * 3 + [det("Cause you gotta survive")] * 3)) == 2
    lines = [_ev(1, "but you gotta survive", 0, 1), _ev(2, "Cause you gotta survive", 1, 2)]
    assert len(_merge_runs(lines, 30)) == 2
    assert len(_merge_runs([_ev(1, "become", 0, 1), _ev(2, "becone", 1, 2)], 30)) == 1


def test_glow_is_not_an_outline():
    from reelforge.analyzers.textstyle import _glow_not_outline
    from reelforge.models import FontGuess, TextLayer

    def layer(fill, stroke):
        return TextLayer(event_id="a", kind="caption", text="x", start=0, end=1, font=FontGuess(family="F", style="R"),
                         size=50, fill=fill, stroke=stroke, stroke_width=6, position=(1, 1))

    white, red, outlined = layer("#FFF9FD", "#59575D"), layer("#FA1818", "#59575D"), layer("#FFFFFF", "#000000")
    _glow_not_outline([white, red, outlined])
    assert white.stroke is None and white.shadow == "#FFF9FD" and red.stroke is None and red.shadow == "#FA1818"
    assert outlined.stroke == "#000000"
