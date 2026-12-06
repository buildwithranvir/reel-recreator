"""Editable text layers, overlays / insets / effects, per-frame motion keys and the FilmCraft layer writer, checked
against a synthetic reel whose texts, sticker, inset, freeze and flash are known (tests/synth.make_styled_reel).

The OCR stage is replaced by the events a real OCR run produced on this reel (boxes, timing, colours), so these
tests need no OCR model: they check what happens after OCR.
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import numpy as np
import pytest

from reelforge import fontlib
from reelforge.models import BBox, Boundary, OCRResult, TextEvent

pytestmark = pytest.mark.skipif(fontlib.installed_library_count() == 0 and not any(
    fontlib.library_dir().glob("Anton-*.ttf")), reason="font library not downloaded (reelforge fonts install)")

OCR_EVENTS = [
    ("ocr000", "@forge.studio", 0.0, 7.867, "#FCFFEE", 40.5, "persistent", 0.99, (0.0389, 0.0414, 0.2667, 0.0211)),
    ("ocr001", "BIG NEWS", 0.4, 2.0, "#FDFDFD", 114.0, "caption", 0.994, (0.3083, 0.1555, 0.3861, 0.0594)),
    ("ocr003", "00:00:01.667", 2.1, 4.0, "#C16626", 13.5, "caption", 0.913, (0.0042, 0.0023, 0.0861, 0.007)),
    ("ocr004", "Swipe for more", 2.4, 4.533, "#FDD200", 60.0, "caption", 0.984, (0.075, 0.6258, 0.4486, 0.0312)),
    ("ocr005", "THIS IS", 4.967, 7.533, "#FDFDFD", 81.0, "caption", 0.95, (0.3403, 0.4219, 0.3125, 0.0422)),
    ("ocr006", "LINE TWO", 4.967, 7.533, "#FDFDFD", 82.5, "caption", 0.945, (0.275, 0.5469, 0.4403, 0.043)),
]


def _ocr() -> OCRResult:
    return OCRResult(engine="recorded", sample_fps=5.0, events=[
        TextEvent(id=i, text=t, start=a, end=b, color=c, font_px=px, lines=1, kind=k, confidence=conf, samples=10,
                  bbox=BBox(x=x, y=y, w=w, h=h)) for i, t, a, b, c, px, k, conf, (x, y, w, h) in OCR_EVENTS])


@pytest.fixture(scope="module")
def styled(tmp_path_factory):
    from synth import make_styled_reel

    from reelforge.probe import probe

    d = tmp_path_factory.mktemp("styled")
    truth = make_styled_reel(d / "styled.mp4", fontlib.library_dir())
    return truth, probe(truth.path)


@pytest.fixture(scope="module")
def text_layers(styled):
    from reelforge.analyzers.textstyle import analyze_text_styles

    truth, pr = styled
    res = analyze_text_styles(truth.path, pr, _ocr())
    return {l.text.split("\n")[0]: l for l in res.layers}


def test_text_fonts_and_styles(text_layers):
    big = text_layers["BIG NEWS"]
    assert big.font.family == "Anton"
    assert abs(big.size - 120) / 120 < 0.05
    assert big.align == "center" and big.fill.upper() == "#FFFFFF"
    assert big.shadow and abs(big.shadow_distance - 8.5) < 1.5 and abs(big.shadow_angle - 135) < 10

    sw = text_layers["Swipe for more"]
    assert sw.font.family == "Poppins" or sw.font.legacy_family.startswith("Poppins")
    assert abs(sw.size - 64) / 64 < 0.06 and sw.align == "left"
    assert sw.background == "#000000" and 14 <= sw.background_padding <= 28
    assert not sw.stroke  # the box is not mistaken for an outline

    two = text_layers["THIS IS"]
    assert two.text == "THIS IS\nLINE TWO"  # the two OCR lines are one caption block
    assert two.font.family == "Montserrat" and two.font.style in ("ExtraBold", "Bold", "Black")
    assert abs(two.size - 90) / 90 < 0.05 and two.align == "center"
    assert two.stroke == "#000000" and 4 <= two.stroke_width <= 6
    assert two.line_gap > 0

    handle = text_layers["@forge.studio"]
    assert handle.font.family == "Montserrat" and handle.align == "left" and handle.animation == "static"


def test_text_animation_keys(text_layers):
    big = text_layers["BIG NEWS"]  # pop 40 -> 120 px between 0.3 and 0.6 s
    assert "pop" in big.animation
    assert abs(big.keys[0].t - 0.333) < 0.05 and big.keys[0].scale < 45
    assert any(abs(k.t - 0.6) < 0.05 and abs(k.scale - 100) < 2 for k in big.keys)

    sw = text_layers["Swipe for more"]  # slides in to x = 80 between 2.2 and 2.6 s
    assert "slide" in sw.animation
    rest = [k for k in sw.keys if abs(k.t - 2.6) < 0.05]
    assert rest and abs(rest[0].x - 80) < 4

    two = text_layers["THIS IS"]  # fades in between 4.8 and 5.3 s
    assert "fade" in two.animation
    assert abs(two.start - 4.8) < 0.08
    assert two.keys[0].opacity == 0 and any(k.opacity == 100 and 5.15 < k.t < 5.4 for k in two.keys)


def test_layers_and_effects(styled, text_layers, tmp_path):
    from reelforge.analyzers.layers import analyze_layers

    truth, pr = styled
    fps = pr.fps
    # the cut detector also fired at the freeze start and around the flash: those must be recognised
    cut_frames = truth.cuts + [163, 200, 203]
    bounds = [Boundary(frame=f, time=f / fps, type="hard", confidence=0.9, start_frame=f, end_frame=f,
                       sources=["test"]) for f in sorted(cut_frames)]
    res = analyze_layers(truth.path, pr, bounds, list(text_layers.values()), tmp_path)

    (ov,) = res.overlays
    x, y, w, h = truth.sticker[2]
    assert abs(ov.bbox.x * pr.width - x) < 10 and abs(ov.bbox.y * pr.height - y) < 10
    assert abs(ov.bbox.w * pr.width - w) < 16 and ov.start == 0 and ov.end >= 7.9
    assert (tmp_path / ov.image).is_file()

    (rg,) = res.regions
    a, b, (rx, ry, rw, rh) = truth.pip
    assert rg.kind == "pip" and rg.shape == "rectangle"
    assert abs(rg.bbox.x * pr.width - rx) <= 3 and abs(rg.bbox.y * pr.height - ry) <= 3
    assert abs(rg.bbox.w * pr.width - rw) <= 4 and abs(rg.bbox.h * pr.height - rh) <= 4
    assert abs(rg.start - a / fps) < 0.05 and abs(rg.end - b / fps) < 0.05

    freeze = [e for e in res.effects if e.kind == "freeze"]
    flash = [e for e in res.effects if e.kind == "flash"]
    assert len(freeze) == 1 and abs(freeze[0].start * fps - truth.freeze[0]) <= 1
    assert abs(freeze[0].end * fps - truth.freeze[1]) <= 1
    assert len(flash) == 1 and round(flash[0].start * fps) == truth.flash[0]
    assert round(flash[0].end * fps) == truth.flash[1]
    assert set(res.false_cuts) == {163, 200, 203}


def test_motion_keys_on_a_still_zoom(tmp_path):
    """A still image zoomed 1.0 -> 1.3 linearly: every frame measured, three keys, no drift."""
    from reelforge.analyzers.motion import analyze_shot
    from reelforge.frames import load_frames

    still, clip = tmp_path / "still.png", tmp_path / "zoom.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "mandelbrot=size=1080x1920:rate=30",
                    "-frames:v", "1", str(still)], check=True)
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-loop", "1", "-i", str(still), "-vf",
                    "trim=end_frame=60,setpts=N/30/TB,scale=w='trunc(1080*(1+0.3*n/59)/2)*2':"
                    "h='trunc(1920*(1+0.3*n/59)/2)*2':eval=frame,crop=1080:1920,format=yuv420p", "-r", "30",
                    str(clip)], check=True)
    s = analyze_shot(load_frames(clip, 270, 480, gray=True), 30.0, 0.0, 1)
    assert s.consistent and s.kind == "zoom_in"
    assert 2 <= len(s.keys) <= 4
    for k in s.keys:
        assert abs(k.scale - (1 + 0.3 * round(k.time * 30) / 59)) < 0.01


@pytest.mark.skipif(__import__("reelforge.writers.filmcraft", fromlist=["x"]).find_filmcraft_cli() is None,
                    reason="FilmCraft not installed")
def test_filmcraft_layers_project(styled, text_layers, tmp_path):
    """Text layers, the sticker and the masked inset land in the FilmCraft project, all media online."""
    from reelforge.analyzers.layers import analyze_layers
    from reelforge.models import CutsResult, ProbeResult
    from reelforge.timeline.builder import Analysis, build_timeline
    from reelforge.writers import write_all
    from reelforge.writers.filmcraft import find_filmcraft_cli

    truth, pr = styled
    fps = pr.fps
    bounds = [Boundary(frame=f, time=f / fps, type="hard", confidence=0.95, start_frame=f, end_frame=f,
                       sources=["test"]) for f in truth.cuts]
    layers = analyze_layers(truth.path, pr, bounds, list(text_layers.values()), tmp_path / "exports" / "layers")
    from reelforge.models import TextStyleResult

    a = Analysis(reel_id="styled", probe=ProbeResult.model_validate(pr.model_dump()), source_path=str(truth.path),
                 cuts=CutsResult(fps=fps, boundaries=bounds, frame_count=pr.frame_count, accepted_threshold=0.5,
                                 detector="test", agreement=1.0),
                 ocr=_ocr(), textstyle=TextStyleResult(layers=list(text_layers.values())), layers=layers,
                 layers_dir=str(tmp_path / "exports" / "layers"))
    tl = build_timeline(a)
    assert {t.text.split("\n")[0] for t in tl.text_layers} >= {"BIG NEWS", "Swipe for more", "THIS IS"}
    assert "00:00:01.667" not in {t.text for t in tl.text_layers}  # weak font match: left in the picture

    out = write_all(tl, tmp_path / "exports")
    st = json.loads(Path(out["filmcraft_status"]).read_text())
    assert st["ok"] and st["text_layers"] == len(tl.text_layers) and st["overlays"] == 1 and st["insets"] == 1
    assert st["keyframes"] >= 6 and st["offline_media"] == []
    proj = Path(out["filmcraft_project"])
    # rendering fails (exit 1) when any media is offline
    r = subprocess.run([str(find_filmcraft_cli()), "--project", str(proj), "render", "--seconds", "3",
                        "--out", str(tmp_path / "f.png"), "--scale", "0.25"], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    img = np.asarray(__import__("PIL.Image", fromlist=["Image"]).open(tmp_path / "f.png").convert("RGB"))
    assert img.mean() > 5
