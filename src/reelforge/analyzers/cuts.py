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
from ..frames import load_frames, scaled_size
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


# ----------------------------------------------------------------------------- fast cuts

FAST = {"move": .24, "total": .42}  # how different two frames must be; moved by training (editor/trainer.py)


def _fast_file() -> Path:
    from ..paths import reelforge_home

    return reelforge_home() / "cuts.json"


def load_fast() -> dict:
    import json

    try:
        d = json.loads(_fast_file().read_text(encoding="utf-8"))
        FAST.update(move=float(np.clip(d["move"], .16, .34)), total=float(np.clip(d["total"], .32, .54)))
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return FAST


def save_fast(move: float, total: float) -> None:
    import json

    _fast_file().write_text(json.dumps({"move": move, "total": total}), encoding="utf-8")
    load_fast()


def _blocks_moved(a: np.ndarray, b: np.ndarray) -> float:
    """How much of picture a cannot be found again in b, close to where it was: near 0 for any camera move, 0.3 and more
    for a cut. Blind to brightness, so a flash is not a cut. NaN when a is plain."""
    import cv2

    A, B = (a - a.mean()) / (a.std() + 6), (b - b.mean()) / (b.std() + 6)
    B = cv2.copyMakeBorder(B, 5, 5, 5, 5, cv2.BORDER_REPLICATE)
    miss, weight = [], []
    for y in range(0, 48, 9):
        for x in range(0, 90, 10):
            t = A[y:y + 10, x:x + 12]
            if t.std() < .12:
                continue
            found = cv2.matchTemplate(B[y:y + t.shape[0] + 10, x:x + t.shape[1] + 10], t, cv2.TM_CCOEFF_NORMED)
            miss.append(1 - float(found.max()))
            weight.append(float(t.std()))
    return float(np.average(miss, weights=weight)) if len(miss) >= 4 else float("nan")


def _colours(f: np.ndarray) -> np.ndarray:
    import cv2

    h = cv2.calcHist([cv2.cvtColor(f, cv2.COLOR_RGB2HSV)], [0, 1, 2], None, [12, 4, 6], [0, 180, 0, 256, 0, 256])
    return cv2.GaussianBlur((h / h.sum()).reshape(12, 24), (0, 0), .6)


def fast_scores(fr: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """(content change, colour change) from frame k-1 to k. fr: (n, 54, 96, 3), the picture without its bars."""
    import cv2

    n = len(fr)
    g = [cv2.cvtColor(f, cv2.COLOR_RGB2GRAY).astype(np.float32) for f in fr]
    col = [_colours(f) for f in fr]
    move, tint = np.zeros(n, np.float32), np.zeros(n, np.float32)
    for k in range(1, n):
        tint[k] = np.abs(col[k] - col[k - 1]).sum() / 2
        m = _blocks_moved(g[k - 1], g[k])
        if tint[k] > .5:  # a blank or blurred frame at the cut: look one further on both sides
            m = np.fmax(m, _blocks_moved(g[max(0, k - 2)], g[min(n - 1, k + 1)]))
        if np.isnan(m):  # nothing but a plain colour
            m = .5 if tint[k] > .6 else 0.0
        a, b = cv2.GaussianBlur(g[k - 1], (0, 0), 1), cv2.GaussianBlur(g[k], (0, 0), 1)
        if a.std() > 8 and b.std() > 8 and np.corrcoef(a.ravel(), b.ravel())[0, 1] < -.5:
            m = 0.0  # the colours turned over: an effect on the same shot
        move[k] = m
    return move, tint


def fast_cuts(fr: np.ndarray, single: np.ndarray) -> list[tuple[int, float]]:
    """[(first frame of the new shot, confidence)] for hard cuts, however close together."""
    return [(k, c) for k, c, _ in fast_cuts_marked(fr, single)]


def fast_cuts_marked(fr: np.ndarray, single: np.ndarray) -> list[tuple[int, float, bool]]:
    """fast_cuts(), and for each: is it one end of an insert (a shot of a few frames, then back to the one before)?"""
    lim = load_fast()
    move, tint = fast_scores(fr)
    n, total = len(fr), move + tint
    found = []
    for k in range(2, n - 2):
        near = float(single[max(0, k - 2):k + 2].max())
        if (move[k] >= lim["move"] and tint[k] >= .09 and total[k] >= lim["total"] or near > .5 and move[k] > .15
            and total[k] >= lim["total"] - .08)                 and total[k] >= total[k - 1:k + 2].max() - 1e-6:
            found.append(k)
    import cv2

    grey = lambda q: cv2.cvtColor(fr[q], cv2.COLOR_RGB2GRAY).astype(np.float32)  # noqa: E731
    for k in list(found):  # a single frame of another shot: both its cuts are next to each other, and only one stands out
        j = k + 1 if k + 1 < n - 2 and k + 1 not in found else k - 1 if k - 1 >= 2 and k - 1 not in found else None
        if j is not None and move[j] >= lim["move"] and total[j] >= lim["total"] and _blocks_moved(grey(min(k, j) - 1), grey(max(k, j))) < .2:
            found.append(j)
    found.sort()
    # something that shows for a few frames and gives the same shot back (a flash, a card) is not two cuts
    # but a few frames of another shot in between are an insert: fast edits are full of them
    gone, insert = set(), set()
    for a, b in zip(found, found[1:]):
        if b - a <= 4 and a not in gone and a not in insert:
            x, y = grey(a - 1), grey(min(n - 1, b + 1))
            if _blocks_moved(x, y) < .2 and np.abs(_colours(fr[a - 1]) - _colours(fr[min(n - 1, b + 1)])).sum() / 2 < .3:
                mid = [grey(q) for q in range(a, b)]
                other = all(m.std() > 10 and _blocks_moved(x, m) > (.3 if np.abs(_colours(fr[q]) - _colours(fr[a - 1])).sum() / 2 > .15 else .4)
                            for q, m in zip(range(a, b), mid))  # a glitch on the same shot keeps its colours
                (insert if other else gone).update({a, b})
    return [(k, float(np.clip(.5 + (total[k] - lim["total"]), .5, .99)), k in insert) for k in found if k not in gone]


def detect_cuts(video: Path, probe: ProbeResult, dev: DeviceInfo, progress: Progress = None) -> CutsResult:
    fps = probe.fps
    import cv2

    from ..editor.study import picture

    report(progress, 0.02, "decoding frames")
    w, h = scaled_size(probe.width, probe.height, 256)
    small = load_frames(video, w, h)
    n = len(small)
    if n == 0:
        raise ValueError("no frames decoded")
    px, py, pw, ph = picture(small)  # bars around the picture made it too small to see cuts in
    x0, y0, x1, y1 = int(px * w), int(py * h), int((px + pw) * w), int((py + ph) * h)
    frames96 = np.stack([cv2.resize(q[y0:y1, x0:x1], (96, 54), interpolation=cv2.INTER_AREA) for q in small])
    del small
    frames48 = np.stack([cv2.resize(q, (48, 27), interpolation=cv2.INTER_AREA) for q in frames96])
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
    report(progress, 0.8, "looking for fast cuts")
    for k, conf, ins in fast_cuts_marked(frames96, single):
        b = next((b for b in boundaries if abs(b.frame - k) <= 2 and b.type == "hard" and "fast" not in b.sources), None)
        if b is None and any(q.type == "gradual" and q.start_frame <= k <= q.end_frame and q.confidence >= ACCEPT_THRESHOLD
                             for q in boundaries):
            continue
        if b is None:
            b = Boundary(frame=k, time=k / fps, type="hard", confidence=0, start_frame=k, end_frame=k)
            boundaries.append(b)
        b.frame = b.start_frame = b.end_frame = k
        b.time, b.confidence = k / fps, round(max(b.confidence, conf), 4)
        b.sources.append("fast")
        if ins:  # never to be merged with its neighbour
            b.sources.append("insert")
            b.confidence = max(b.confidence, .9)
    sure = [b.frame for b in boundaries if "fast" in b.sources]
    for b in boundaries:  # flashes and turned-over colours beside a cut look like more cuts
        if b.type == "hard" and "fast" not in b.sources and (any(0 < abs(b.frame - k) <= 4 for k in sure) or b.confidence < .7):
            b.confidence = min(b.confidence, .45)
    boundaries.sort(key=lambda b: b.frame)
    accepted = [b for b in boundaries if b.confidence >= ACCEPT_THRESHOLD]
    both = [b for b in accepted if len(b.sources) >= 2]
    agreement = len(both) / len(accepted) if accepted else 1.0
    if n != probe.frame_count:
        notes.append(f"decoded {n} frames vs {probe.frame_count} from ffprobe; using decoded count.")
    report(progress, 1.0, f"{len(accepted)} cuts")
    return CutsResult(fps=fps, frame_count=n, boundaries=boundaries, accepted_threshold=ACCEPT_THRESHOLD,
                      detector="transnetv2-pytorch + scenedetect ContentDetector + fast cuts", agreement=round(agreement, 3),
                      notes=notes)
