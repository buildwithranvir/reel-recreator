"""Classify gradual boundaries: dissolve, fade to black, fade to white, or other.

Method, per gradual span [s, e]:
  - A = last clean frame before the span, B = first clean frame after it (small RGB thumbnails).
  - Luminance curve over the span: a dip far below both A and B to near-black => fade_black;
    a peak far above both to near-white => fade_white.
  - Blend fit: each frame F in the span is fitted as alpha*A + (1-alpha)*B (least squares). Low residual
    relative to |A-B| and monotonically decreasing alpha => dissolve.
  - Anything else (wipes, zooms, glitch transitions) => other, which the timeline leaves as a hard cut.
"""

from __future__ import annotations

import logging
from pathlib import Path

import numpy as np

from ..frames import load_frames, scaled_size
from ..models import Boundary, ProbeResult, TransitionGuess, TransitionsResult
from . import Progress, report

log = logging.getLogger(__name__)

BLACK_LUMA = 30.0
WHITE_LUMA = 225.0
DISSOLVE_MAX_RESIDUAL = 0.35


def _luma(frames: np.ndarray) -> np.ndarray:
    f = frames.astype(np.float32)
    return (0.2126 * f[..., 0] + 0.7152 * f[..., 1] + 0.0722 * f[..., 2]).mean(axis=(1, 2))


def _spearman(x: np.ndarray, y: np.ndarray) -> float:
    if len(x) < 3:
        return 0.0
    rx, ry = np.argsort(np.argsort(x)), np.argsort(np.argsort(y))
    c = np.corrcoef(rx, ry)[0, 1]
    return float(c) if np.isfinite(c) else 0.0


def classify_span(frames: np.ndarray, s: int, e: int) -> tuple[str, float, str]:
    n = len(frames)
    a_idx, b_idx = max(0, s - 1), min(n - 1, e + 1)
    A = frames[a_idx].astype(np.float32)
    B = frames[b_idx].astype(np.float32)
    span = frames[s:e + 1].astype(np.float32)
    if len(span) == 0:
        return "other", 0.0, "empty span"

    lum = _luma(frames[s:e + 1])
    la, lb = float(_luma(A[None])[0]), float(_luma(B[None])[0])
    lmin, lmax = float(lum.min()), float(lum.max())

    if lmin < BLACK_LUMA and lmin < 0.5 * min(la, lb) + 1:
        depth = (min(la, lb) - lmin) / max(min(la, lb), 1.0)
        return "fade_black", float(np.clip(0.6 + 0.4 * depth, 0, 1)), f"luma dips to {lmin:.0f} (A {la:.0f}, B {lb:.0f})"
    if lmax > WHITE_LUMA and lmax > max(la, lb) + 40:
        height = (lmax - max(la, lb)) / max(255 - max(la, lb), 1.0)
        return "fade_white", float(np.clip(0.6 + 0.4 * height, 0, 1)), f"luma peaks at {lmax:.0f} (A {la:.0f}, B {lb:.0f})"

    d = (A - B).reshape(-1)
    dn = float(np.dot(d, d))
    if dn < 1e-3:
        return "other", 0.2, "frames either side are identical"
    alphas, residuals = [], []
    for F in span:
        y = (F - B).reshape(-1)
        alpha = float(np.clip(np.dot(y, d) / dn, 0.0, 1.0))
        r = y - alpha * d
        alphas.append(alpha)
        residuals.append(float(np.sqrt(np.dot(r, r) / dn)))
    res = float(np.median(residuals))
    mono = -_spearman(np.arange(len(alphas)), np.asarray(alphas))
    if res < DISSOLVE_MAX_RESIDUAL and mono > 0.7:
        conf = float(np.clip((1 - res / DISSOLVE_MAX_RESIDUAL) * 0.5 + 0.5 * mono, 0, 1))
        return "dissolve", conf, f"blend residual {res:.2f}, alpha monotonicity {mono:.2f}"
    return "other", float(np.clip(0.5 + res / 2, 0, 0.9)), f"blend residual {res:.2f}, monotonicity {mono:.2f}"


def classify_transitions(video: Path, probe: ProbeResult, boundaries: list[Boundary],
                         progress: Progress = None) -> TransitionsResult:
    gradual = [b for b in boundaries if b.type == "gradual"]
    if not gradual:
        return TransitionsResult(transitions=[], notes=["No gradual boundaries detected."])
    w, h = scaled_size(probe.width, probe.height, 160)
    report(progress, 0.1, "decoding thumbnails")
    frames = load_frames(video, w, h)
    out: list[TransitionGuess] = []
    for i, b in enumerate(gradual):
        kind, conf, detail = classify_span(frames, b.start_frame, b.end_frame)
        out.append(TransitionGuess(boundary_frame=b.frame, start_frame=b.start_frame, end_frame=b.end_frame,
                                   kind=kind, confidence=round(conf, 3), detail=detail))  # type: ignore[arg-type]
        report(progress, 0.1 + 0.9 * (i + 1) / len(gradual), f"{kind} at frame {b.frame}")
    return TransitionsResult(transitions=out)
