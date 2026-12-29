"""OCR tracking/colour helpers, beat offsets, and (slow) beat tracking + OCR on synthetic media."""

from __future__ import annotations

import numpy as np
import pytest

from synth import make_click_track

from reelforge.analyzers.beats import cut_beat_offsets, summarize_offsets, track_beats
from reelforge.analyzers.ocr import Detection, _classify, _merge_lines, dominant_text_color, track_detections
from reelforge.models import BBox


def test_cut_beat_offsets():
    offs = cut_beat_offsets([1.02, 2.4], [0.5, 1.0, 1.5, 2.0, 2.5], [1.0, 2.0])
    assert offs[0].beat_time == 1.0 and abs(offs[0].offset_ms - 20.0) < 1e-6 and offs[0].on_downbeat
    assert offs[1].beat_time == 2.5 and abs(offs[1].offset_ms + 100.0) < 1e-6
    assert summarize_offsets(offs) == "1 of 2 cuts within 50 ms of a beat"


def test_track_detections_merges_and_splits():
    b = BBox(x=0.2, y=0.7, w=0.6, h=0.05)
    samples = [
        [Detection(b, "HELLO WORLD", 0.95)],
        [Detection(b, "HELLO WORLD", 0.93)],
        [],  # one missed sample is tolerated
        [Detection(b, "HELL0 WORLD", 0.9)],
        [Detection(b, "SECOND CAPTION", 0.9)],  # same place, different text => new event
    ]
    tracks = track_detections(samples)
    assert len(tracks) == 2
    t0 = min(tracks, key=lambda t: t.first)
    assert (t0.first, t0.last) == (0, 3)


def test_merge_lines_stacks_caption_block():
    a = Detection(BBox(x=0.3, y=0.70, w=0.4, h=0.04), "LINE ONE", 0.9)
    b = Detection(BBox(x=0.32, y=0.745, w=0.36, h=0.04), "LINE TWO", 0.9)
    far = Detection(BBox(x=0.05, y=0.05, w=0.2, h=0.02), "@handle", 0.9)
    merged = _merge_lines([b, far, a])
    block = next(m for m in merged if "LINE" in m.text)
    assert block.text == "LINE ONE\nLINE TWO" and block.lines == 2
    assert len(merged) == 2


def test_dominant_text_color_yellow_on_dark():
    img = np.full((100, 300, 3), 20, np.uint8)
    img[40:60, 50:250] = (255, 221, 0)
    col = dominant_text_color(img, BBox(x=0.1, y=0.3, w=0.8, h=0.4))
    r, g, b = (int(col[i:i + 2], 16) for i in (1, 3, 5))
    assert r > 230 and 200 < g < 240 and b < 30


def test_persistent_classification():
    assert _classify(0.0, 9.0, BBox(x=0.03, y=0.03, w=0.2, h=0.02), 10.0) == "persistent"
    assert _classify(1.0, 3.0, BBox(x=0.2, y=0.7, w=0.6, h=0.05), 10.0) == "caption"


@pytest.mark.slow
def test_beat_this_on_click_track(tmp_path, dev):
    import mir_eval

    wav = tmp_path / "click.wav"
    truth = make_click_track(wav, bpm=120.0, seconds=12.0)
    r = track_beats(wav, dev)
    assert r.engine.startswith("beat_this"), r.notes
    assert abs(r.bpm - 120.0) < 2.0
    f = mir_eval.beat.f_measure(mir_eval.beat.trim_beats(np.array(truth)), mir_eval.beat.trim_beats(np.array(r.beats)),
                                f_measure_threshold=0.07)
    assert f > 0.9, f


@pytest.mark.slow
def test_ocr_on_synthetic_reel(reel, dev):
    from reelforge.analyzers.ocr import detect_text
    from reelforge.probe import probe

    p = probe(reel.path)
    r = detect_text(reel.path, p, dev, "full")
    caps = [e for e in r.events if e.kind == "caption"]
    for t in reel.captions:
        match = [e for e in caps if t.text.replace(" ", "") in e.text.upper().replace(" ", "").replace("0", "O")]
        assert match, (t.text, [e.text for e in caps])
        e = match[0]
        assert abs(e.start - t.start) <= 0.1, (t.text, e.start)
        assert abs(e.end - t.end) <= 0.1, (t.text, e.end)
        assert abs(e.bbox.y - t.y_frac) < 0.05
    pers = [e for e in r.events if e.kind == "persistent"]
    assert any("reelforge" in e.text.lower() for e in pers), [e.text for e in r.events]
    yellow = next(e for e in caps if "SECOND" in e.text.upper())
    r_, g_, b_ = (int(yellow.color[i:i + 2], 16) for i in (1, 3, 5))
    assert r_ > 180 and g_ > 150 and b_ < 120, yellow.color


def test_the_colour_of_letters_with_a_black_edge():
    from reelforge.analyzers.ocr import usual_color

    assert usual_color(["#070202", "#FFE000", "#FEE102", "#FFDF01"]) in ("#FFE000", "#FEE102", "#FFDF01")
    assert usual_color(["#060202"] * 8 + ["#FFDB00"] * 3 + ["#FDDA02"] * 3) == "#FFDB00"  # the edge was read more often than the letters
    assert usual_color(["#060202"] * 9 + ["#F0F0F0"]) == "#060202"  # black text stays black
    assert usual_color(["#111111", "#FFFFFF", "#FEFEFE", "#FFFFFF"]) == "#FFFFFF"
