"""Shot boundaries: TransNetV2 (PyTorch port) cross-checked with PySceneDetect ContentDetector.

Conventions: a boundary's `frame` is the first frame of the new shot. TransNetV2's single-frame head peaks on
the *last* frame of the outgoing shot, so its hard cuts are at peak + 1. Hard cuts are then refined to the
largest pixel change within ±1 frame.

Confidence:
  - TransNetV2 peak probability, boosted when PySceneDetect independently finds the same cut (±2 frames);
  - PySceneDetect-only detections are capped below the acceptance threshold, so they become "possible cut"
    markers rather than edits.
"""

from __future__ import annotations

import logging
from pathlib import Path

import numpy as np

from ..device import DeviceInfo, free_gpu_memory
from ..frames import load_frames
from ..models import Boundary, CutsResult, ProbeResult
from . import Progress, report

log = logging.getLogger(__name__)

ACCEPT_THRESHOLD = 0.5
CANDIDATE_THRESHOLD = 0.2
MANY_HOT_THRESHOLD = 0.5
GRADUAL_MIN_FRAMES = 3
SD_ONLY_MAX_CONF = 0.45


def transnet_predict(frames48: np.ndarray, dev: DeviceInfo) -> tuple[np.ndarray, np.ndarray]:
    import torch
    from transnetv2_pytorch import TransNetV2

    device = "cuda" if dev.kind == "cuda" else "cpu"  # the port documents MPS as numerically inconsistent
    model = TransNetV2(device=device)
    with torch.no_grad():
        single, many = model.predict_frames(torch.from_numpy(frames48).to(device), quiet=True)
    out = single.numpy().astype(np.float32), many.numpy().astype(np.float32)
    del model
    free_gpu_memory()
    return out


def scenedetect_cuts(path: Path, fps: float) -> list[int]:
    from scenedetect import ContentDetector, detect

    min_len = max(2, int(round(fps * 0.15)))  # reels cut fast; default 15 frames would merge shots
    scenes = detect(str(path), ContentDetector(threshold=27.0, min_scene_len=min_len), show_progress=False)
    cuts = []
    for start, _end in scenes[1:]:
        fn = getattr(start, "frame_num", None)
        cuts.append(int(fn if fn is not None else start.get_frames()))
    return cuts


def _runs(mask: np.ndarray) -> list[tuple[int, int]]:
    runs, start = [], None
    for i, v in enumerate(mask):
        if v and start is None:
            start = i
        elif not v and start is not None:
            runs.append((start, i - 1))
            start = None
    if start is not None:
        runs.append((start, len(mask) - 1))
    return runs


def _refine_hard(frame: int, diffs: np.ndarray) -> int:
    """diffs[i] = change between frame i-1 and i. Pick the strongest change within ±1."""
    lo, hi = max(1, frame - 1), min(len(diffs) - 1, frame + 1)
    if lo > hi:
        return frame
    return int(lo + np.argmax(diffs[lo:hi + 1]))


def boundaries_from_predictions(single: np.ndarray, many: np.ndarray, diffs: np.ndarray, fps: float,
                                sd_cuts: list[int]) -> list[Boundary]:
    n = len(single)
    out: list[Boundary] = []
    used_sd: set[int] = set()

    for a, b in _runs(single > CANDIDATE_THRESHOLD):
        peak = int(a + np.argmax(single[a:b + 1]))
        p = float(single[peak])
        # Transition span from the many-hot head around the peak.
        s = e = peak
        while s - 1 >= 0 and many[s - 1] > MANY_HOT_THRESHOLD:
            s -= 1
        while e + 1 < n and many[e + 1] > MANY_HOT_THRESHOLD:
            e += 1
        span = e - s + 1 if many[peak] > MANY_HOT_THRESHOLD else 1
        if span >= GRADUAL_MIN_FRAMES:
            btype = "gradual"
            start_f, end_f = s, e
            frame = (s + e + 1) // 2
            p = max(p, float(many[s:e + 1].max()))
        else:
            btype = "hard"
            frame = _refine_hard(min(peak + 1, n - 1), diffs)
            start_f = end_f = frame
        if frame <= 0 or frame >= n:
            continue

        lo, hi = (start_f - 2, end_f + 2) if btype == "gradual" else (frame - 2, frame + 2)
        match = next((c for c in sd_cuts if lo <= c <= hi and c not in used_sd), None)
        sources = ["transnetv2"]
        conf = p
        if match is not None:
            used_sd.add(match)
            sources.append("scenedetect")
            conf = 1.0 - (1.0 - p) * 0.4
        out.append(Boundary(frame=frame, time=frame / fps, type=btype, confidence=round(conf, 4),
                            start_frame=start_f, end_frame=end_f, sources=sources,
                            transnet_score=round(p, 4), scenedetect_score=1.0 if match is not None else 0.0))

    for c in sd_cuts:
        if c in used_sd or c <= 0 or c >= n:
            continue
        if any(abs(b.frame - c) <= 2 for b in out):
            continue
        local = float(single[max(0, c - 2):min(n, c + 2)].max()) if n else 0.0
        conf = min(SD_ONLY_MAX_CONF, 0.3 + local)
        f = _refine_hard(c, diffs)
        out.append(Boundary(frame=f, time=f / fps, type="hard", confidence=round(conf, 4), start_frame=f, end_frame=f,
                            sources=["scenedetect"], transnet_score=round(local, 4), scenedetect_score=1.0))

    out.sort(key=lambda b: b.frame)
    # De-duplicate anything that collapsed onto the same frame.
    dedup: list[Boundary] = []
    for b in out:
        if dedup and abs(dedup[-1].frame - b.frame) <= 1:
            if b.confidence > dedup[-1].confidence:
                dedup[-1] = b
            continue
        dedup.append(b)
    return dedup


def detect_cuts(video: Path, probe: ProbeResult, dev: DeviceInfo, progress: Progress = None) -> CutsResult:
    fps = probe.fps
    report(progress, 0.02, "decoding frames (48x27)")
    frames48 = load_frames(video, 48, 27)
    n = len(frames48)
    if n == 0:
        raise ValueError("no frames decoded")
    f = frames48.astype(np.int16)
    diffs = np.zeros(n, np.float32)
    diffs[1:] = np.abs(f[1:] - f[:-1]).mean(axis=(1, 2, 3))

    report(progress, 0.25, f"TransNetV2 on {n} frames")
    single, many = transnet_predict(frames48, dev)

    report(progress, 0.6, "PySceneDetect ContentDetector")
    notes: list[str] = []
    try:
        sd = scenedetect_cuts(video, fps)
    except Exception as exc:  # cross-check is advisory; never fail the stage on it
        log.warning("PySceneDetect failed: %s", exc)
        notes.append(f"PySceneDetect cross-check failed ({exc}); confidences are TransNetV2-only.")
        sd = []

    boundaries = boundaries_from_predictions(single, many, diffs, fps, sd)
    accepted = [b for b in boundaries if b.confidence >= ACCEPT_THRESHOLD]
    both = [b for b in accepted if len(b.sources) == 2]
    agreement = len(both) / len(accepted) if accepted else 1.0
    if n != probe.frame_count:
        notes.append(f"decoded {n} frames vs {probe.frame_count} from ffprobe; using decoded count.")
    report(progress, 1.0, f"{len(accepted)} cuts")
    return CutsResult(fps=fps, frame_count=n, boundaries=boundaries, accepted_threshold=ACCEPT_THRESHOLD,
                      detector="transnetv2-pytorch + scenedetect ContentDetector", agreement=round(agreement, 3),
                      notes=notes)
