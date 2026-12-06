"""Per-shot zoom / pan estimation (M4).

For consecutive frames in a shot (every 2nd frame, grey, ≤480 px): ORB features, brute-force Hamming matching,
RANSAC similarity fit (cv2.estimateAffinePartial2D — a homography restricted to scale+rotation+translation,
which is far more stable than a full 8-DoF homography for zoom/pan). Transforms are chained to get the
content's scale and the image-centre displacement relative to the shot's first frame.

A shot is "consistent" only if ≥80% of frame pairs fit with ≥20 inliers and ≥50% inlier ratio, AND the
trajectory is smooth (frame-to-frame jitter around a running median stays within tolerance). Consistent,
non-static shots get keyframes: the per-frame curves (scale, pan, rotation) simplified with Ramer-Douglas-Peucker
to the fewest keys that stay within 0.4 % scale / 1.5 px pan / 0.3 deg of the measurement, so eases and holds are
kept, not just start and end.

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

STEP = 1  # every frame: keys land on the exact frame where a move starts or stops
TOL_LOGSCALE = 0.004
TOL_PAN_PX = 1.5
TOL_ROT = 0.3
MAX_JITTER = 1.0  # in tolerances, RMS of the curve around its 5-frame running median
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


def _median(x: np.ndarray, k: int) -> np.ndarray:
    if len(x) < k:
        return x.copy()
    p = np.pad(x, k // 2, mode="edge")
    return np.median(np.lib.stride_tricks.sliding_window_view(p, k), axis=1)


def _rdp(t: np.ndarray, y: np.ndarray, tol: float) -> list[int]:
    from .textstyle import rdp

    return rdp(t, y, tol)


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
    # measure every frame against an anchor frame (not frame-to-frame: chaining 60 small transforms adds up their
    # small biases); re-anchor on the previous frame when the anchor no longer matches well
    anchor, cum_anchor = 0, np.eye(3)
    for i in range(1, len(frames)):
        M, n_in, ratio = _pair_transform(orb, matcher, frames[anchor], frames[i])
        ok = M is not None and n_in >= MIN_INLIERS and ratio >= MIN_INLIER_RATIO
        if not ok and anchor != i - 1:
            anchor, cum_anchor = i - 1, cum
            M, n_in, ratio = _pair_transform(orb, matcher, frames[anchor], frames[i])
            ok = M is not None and n_in >= MIN_INLIERS and ratio >= MIN_INLIER_RATIO
        ratios.append(ratio)
        if ok:
            good += 1
            cum = np.vstack([M, [0, 0, 1]]) @ cum_anchor
        # else: hold position across a bad frame
        s = float(np.sqrt(cum[0, 0] ** 2 + cum[1, 0] ** 2))
        cc = cum @ c
        times.append(i / fps_eff)
        logs.append(float(np.log(max(s, 1e-6))))
        txs.append(float((cc[0] - c[0]) / w))
        tys.append(float((cc[1] - c[1]) / h))
        rots.append(float(np.degrees(np.arctan2(cum[1, 0], cum[0, 0]))))

    t = np.asarray(times)
    good_frac = good / max(1, len(frames) - 1)
    series = {"log": np.asarray(logs), "tx": np.asarray(txs), "ty": np.asarray(tys), "rot": np.asarray(rots)}
    smooth = {k: _median(v, 5) for k, v in series.items()}
    tol = {"log": TOL_LOGSCALE, "tx": TOL_PAN_PX / w, "ty": TOL_PAN_PX / h, "rot": TOL_ROT}
    resid = max(float(np.sqrt(np.mean((series[k] - smooth[k]) ** 2))) / tol[k] for k in ("log", "tx", "ty"))
    consistent = good_frac >= MIN_GOOD_PAIRS and resid <= MAX_JITTER

    total_log = float(smooth["log"][-1])
    total_pan = float(np.hypot(smooth["tx"][-1], smooth["ty"][-1]))
    span_log = float(np.ptp(smooth["log"]))
    span_pan = float(max(np.ptp(smooth["tx"]), np.ptp(smooth["ty"])))
    zoom = max(abs(total_log), span_log) >= STATIC_LOGSCALE
    pan = max(total_pan, span_pan) >= STATIC_PAN
    rot = float(np.ptp(smooth["rot"])) >= 1.0
    kind = ("zoom_pan" if zoom and pan else ("zoom_in" if total_log >= 0 else "zoom_out") if zoom
            else "pan" if pan else "zoom_pan" if rot else "static")
    if not consistent:
        kind = "complex" if (zoom or pan or rot) else "static"

    keys: list[MotionKey] = []
    if consistent and kind != "static":
        moving = [k for k in ("log", "tx", "ty", "rot") if np.ptp(smooth[k]) > 2.5 * tol[k]]
        idx = sorted(set().union(*[_rdp(t, smooth[k], tol[k]) for k in moving])) if moving else [0, len(t) - 1]
        for i in idx:
            keys.append(MotionKey(time=round(start_t + float(t[i]), 4), scale=round(float(np.exp(smooth["log"][i])), 4),
                                  tx=round(float(smooth["tx"][i]), 4), ty=round(float(smooth["ty"][i]), 4),
                                  rotation=round(float(smooth["rot"][i]), 3)))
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
        f"{n_cons} of {len(shots)} shots have a consistent zoom/pan/rotation track; only those get keyframes "
        "(every frame measured, simplified to the fewest keys within tolerance).",
        "Motion is baked into the source; keyframes are written to the XML only with --apply-motion."])
