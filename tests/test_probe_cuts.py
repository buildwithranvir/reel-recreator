"""Probe + cut detection on synthetic clips with known cut frames."""

from __future__ import annotations

import numpy as np
import pytest

from synth import FPS, ff

from reelforge.analyzers.cuts import boundaries_from_predictions, detect_cuts
from reelforge.analyzers.transitions import classify_span
from reelforge.probe import probe


def test_probe_cfr(cut_clip):
    p = probe(cut_clip.path)
    assert (p.fps_num, p.fps_den) == (FPS, 1)
    assert p.frame_count == cut_clip.frames
    assert not p.vfr
    assert (p.width, p.height) == (540, 960)


def test_probe_detects_vfr(tmp_path):
    src = tmp_path / "vfr.mp4"
    # 60 frames at 1/30 s, then 60 frames at 1/15 s spacing
    ff(["-f", "lavfi", "-i", "testsrc2=size=320x240:rate=30:duration=4", "-vf",
        "setpts='if(lt(N,60),N/30,2+(N-60)/15)/TB'", "-fps_mode", "passthrough", "-c:v", "libx264", "-frames:v", "120",
        str(src)])
    p = probe(src)
    assert p.vfr, p.vfr_detail


def test_boundaries_hard_cut_convention():
    n = 60
    single = np.zeros(n, np.float32)
    many = np.zeros(n, np.float32)
    single[29] = 0.97  # TransNetV2 fires on the last frame of the outgoing shot
    many[29] = 0.9
    diffs = np.zeros(n, np.float32)
    diffs[30] = 50.0
    b = boundaries_from_predictions(single, many, diffs, 30.0, sd_cuts=[30])
    assert len(b) == 1
    assert b[0].frame == 30 and b[0].type == "hard"
    assert b[0].sources == ["transnetv2", "scenedetect"]
    assert b[0].confidence > 0.97


def test_scenedetect_only_cut_is_candidate():
    n = 60
    z = np.zeros(n, np.float32)
    diffs = np.zeros(n, np.float32)
    diffs[40] = 30
    b = boundaries_from_predictions(z, z, diffs, 30.0, sd_cuts=[40])
    assert len(b) == 1 and b[0].confidence < 0.5 and b[0].sources == ["scenedetect"]


@pytest.mark.slow
def test_detect_cuts_frame_accurate(cut_clip, dev):
    p = probe(cut_clip.path)
    r = detect_cuts(cut_clip.path, p, dev)
    acc = r.accepted()
    hard = [b.frame for b in acc if b.type == "hard"]
    for truth in cut_clip.hard_cuts:
        assert any(abs(h - truth) <= 1 for h in hard), (truth, hard)
    grad = [b for b in acc if b.type == "gradual"]
    assert len(grad) == len(cut_clip.dissolves)
    s, e = cut_clip.dissolves[0]
    assert s - 3 <= grad[0].frame <= e + 3
    assert len(acc) == len(cut_clip.hard_cuts) + len(cut_clip.dissolves)


# ----------------------------------------------------------------------------- transition classifier

def _frames(a, b, n_before=3, n_after=3):
    return [a] * n_before, [b] * n_after


def test_classify_dissolve():
    rng = np.random.default_rng(0)
    A = rng.integers(0, 255, (48, 27, 3)).astype(np.float32)
    B = rng.integers(0, 255, (48, 27, 3)).astype(np.float32)
    span = [(1 - t) * A + t * B for t in np.linspace(0.08, 0.92, 10)]
    frames = np.stack([A] * 3 + span + [B] * 3).astype(np.uint8)
    kind, conf, _ = classify_span(frames, 3, 12)
    assert kind == "dissolve" and conf > 0.6


def test_classify_fade_black_and_white():
    A = np.full((48, 27, 3), 150, np.float32)
    B = np.full((48, 27, 3), 120, np.float32)
    A[::2] = 200
    down = [A * (1 - t) for t in np.linspace(0.2, 1, 5)] + [B * t for t in np.linspace(0, 0.8, 5)]
    frames = np.stack([A] * 3 + down + [B] * 3).astype(np.uint8)
    assert classify_span(frames, 3, 12)[0] == "fade_black"
    up = [A + (255 - A) * t for t in np.linspace(0.2, 1, 5)] + [B + (255 - B) * (1 - t) for t in np.linspace(0, 0.8, 5)]
    frames = np.stack([A] * 3 + up + [B] * 3).astype(np.uint8)
    assert classify_span(frames, 3, 12)[0] == "fade_white"


def test_classify_wipe_is_other():
    rng = np.random.default_rng(1)
    A = rng.integers(0, 255, (48, 27, 3)).astype(np.uint8)
    B = rng.integers(0, 255, (48, 27, 3)).astype(np.uint8)
    span = []
    for k in range(10):
        f = A.copy()
        f[:, : int(27 * (k + 1) / 11)] = B[:, : int(27 * (k + 1) / 11)]
        span.append(f)
    frames = np.stack([A] * 3 + span + [B] * 3)
    assert classify_span(frames, 3, 12)[0] == "other"
