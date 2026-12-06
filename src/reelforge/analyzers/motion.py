"""Per-shot zoom / pan estimation (M4).

For consecutive frames in a shot (every 2nd frame, grey, ≤480 px): ORB features, brute-force Hamming matching,
RANSAC similarity fit (cv2.estimateAffinePartial2D — a homography restricted to scale+rotation+translation,
which is far more stable than a full 8-DoF homography for zoom/pan). Transforms are chained to get the
content's scale and the image-centre displacement relative to the shot's first frame.

A shot is "consistent" only if ≥80% of frame pairs fit with ≥20 inliers and ≥50% inlier ratio, AND the
trajectory is smooth (a quadratic in time explains log-scale and pan to within tolerance). Only consistent,
non-static shots get keyframes (start, middle, end of the fitted curve).

`scale` > 1 means the content grows over the shot (zoom in); tx/ty are the displacement of the image
centre in fractions of width/height (positive = content moves right/down).
"""

from __future__ import annotations

import logging
from pathlib import Path

import numpy as np

from ..frames import load_frames, scaled_size
from ..models import Boundary, MotionKey, MotionResult, ProbeResult, ShotMotion
from . import Progress, report

log = logging.getLogger(__name__)

STEP = 2
MIN_INLIERS = 20
MIN_INLIER_RATIO = 0.5
MIN_GOOD_PAIRS = 0.8
MAX_LOGSCALE_RESID = 0.01
MAX_PAN_RESID = 0.012
STATIC_LOGSCALE = 0.02
STATIC_PAN = 0.02


def _pair_transform(orb, matcher, a: np.ndarray, b: np.ndarray):
    import cv2

    ka, da = orb.detectAndCompute(a, None)
    kb, db = orb.detectAndCompute(b, None)
    if da is None or db is None or len(ka) < 8 or len(kb) < 8:
        return None, 0, 0.0
    matches = matcher.match(da, db)
    if len(matches) < 8:
        return None, 0, 0.0
    pa = np.float32([ka[m.queryIdx].pt for m in matches])
    pb = np.float32([kb[m.trainIdx].pt for m in matches])
    M, inl = cv2.estimateAffinePartial2D(pa, pb, method=cv2.RANSAC, ransacReprojThreshold=2.0, maxIters=2000,
                                         confidence=0.99)
    if M is None or inl is None:
        return None, 0, 0.0
    n_in = int(inl.sum())
    return M, n_in, n_in / len(matches)


def analyze_shot(frames: np.ndarray, fps_eff: float, start_t: float, shot_index: int) -> ShotMotion:
    import cv2

    h, w = frames.shape[1:3]
    end_t = start_t + len(frames) / fps_eff
    if len(frames) < 3:
        return ShotMotion(shot_index=shot_index, start=start_t, end=end_t, consistent=False, inlier_ratio=0.0,
                          residual=1.0, kind="complex")
    orb = cv2.ORB_create(nfeatures=1500, fastThreshold=10)
    matcher = cv2.BFMatcher(cv2.NORM_HAMMING, crossCheck=True)
    cum = np.eye(3)
    c = np.array([w / 2, h / 2, 1.0])
    times, logs, txs, tys, rots = [0.0], [0.0], [0.0], [0.0], [0.0]
    good, ratios = 0, []
    for i in range(1, len(frames)):
        M, n_in, ratio = _pair_transform(orb, matcher, frames[i - 1], frames[i])
        ratios.append(ratio)
        if M is None or n_in < MIN_INLIERS or ratio < MIN_INLIER_RATIO:
            M = np.array([[1, 0, 0], [0, 1, 0]], float)  # hold position across a bad pair
        else:
            good += 1
        cum = np.vstack([M, [0, 0, 1]]) @ cum
        s = float(np.sqrt(cum[0, 0] ** 2 + cum[1, 0] ** 2))
        cc = cum @ c
        times.append(i / fps_eff)
        logs.append(float(np.log(max(s, 1e-6))))
        txs.append(float((cc[0] - c[0]) / w))
        tys.append(float((cc[1] - c[1]) / h))
        rots.append(float(np.degrees(np.arctan2(cum[1, 0], cum[0, 0]))))

    t = np.asarray(times)
    good_frac = good / max(1, len(frames) - 1)
    resid = 0.0
    fits = {}
    for name, ys in (("log", logs), ("tx", txs), ("ty", tys)):
        y = np.asarray(ys)
        deg = 2 if len(t) >= 4 else 1
        coef = np.polyfit(t, y, deg)
        fits[name] = coef
        r = float(np.sqrt(np.mean((np.polyval(coef, t) - y) ** 2)))
        resid = max(resid, r / (MAX_LOGSCALE_RESID if name == "log" else MAX_PAN_RESID))
    consistent = good_frac >= MIN_GOOD_PAIRS and resid <= 1.0

    total_log = float(np.polyval(fits["log"], t[-1]))
    total_pan = float(np.hypot(np.polyval(fits["tx"], t[-1]), np.polyval(fits["ty"], t[-1])))
    zoom = abs(total_log) >= STATIC_LOGSCALE
    pan = total_pan >= STATIC_PAN
    kind = ("zoom_pan" if zoom and pan else ("zoom_in" if total_log > 0 else "zoom_out") if zoom
            else "pan" if pan else "static")
    if not consistent:
        kind = "complex" if (zoom or pan) else "static"

    keys: list[MotionKey] = []
    if consistent and kind != "static":
        for tk in (0.0, t[-1] / 2, t[-1]):
            keys.append(MotionKey(time=round(start_t + float(tk), 4),
                                  scale=round(float(np.exp(np.polyval(fits["log"], tk))), 4),
                                  tx=round(float(np.polyval(fits["tx"], tk)), 4),
                                  ty=round(float(np.polyval(fits["ty"], tk)), 4),
                                  rotation=round(float(np.interp(tk, t, rots)), 3)))
    return ShotMotion(shot_index=shot_index, start=round(start_t, 4), end=round(end_t, 4), consistent=consistent,
                      inlier_ratio=round(float(np.mean(ratios)) if ratios else 0.0, 3), residual=round(resid, 3),
                      kind=kind, keys=keys)  # type: ignore[arg-type]


def estimate_motion(video: Path, probe: ProbeResult, boundaries: list[Boundary], progress: Progress = None) -> MotionResult:
    w, h = scaled_size(probe.width, probe.height, 480)
    report(progress, 0.05, "decoding grey frames")
    frames = load_frames(video, w, h, gray=True)
    n = len(frames)
    edges = [0] + [b.frame for b in sorted(boundaries, key=lambda b: b.frame)] + [n]
    shots: list[ShotMotion] = []
    fps = probe.fps
    for i in range(len(edges) - 1):
        s, e = edges[i], edges[i + 1]
        # trim gradual-transition frames at the edges so blends don't pollute the fit
        trim = 2
        seg = frames[min(e, s + trim):max(s, e - trim):STEP]
        shots.append(analyze_shot(seg, fps / STEP, (s + trim) / fps, i + 1))
        report(progress, 0.1 + 0.9 * (i + 1) / (len(edges) - 1), f"shot {i + 1}: {shots[-1].kind}")
    n_cons = sum(1 for s in shots if s.consistent and s.kind != "static")
    return MotionResult(shots=shots, notes=[
        f"{n_cons} of {len(shots)} shots have a consistent zoom/pan fit; only those get keyframes.",
        "Motion is baked into the source; keyframes are written to the XML only with --apply-motion."])
