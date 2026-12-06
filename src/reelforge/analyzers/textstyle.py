"""Editable captions: font, style and animation of every on-screen text, measured from the pixels.

For each OCR text event:
  1. Track (every frame, full resolution): inside a search region around the OCR box, pixels close to the text's
     fill colour form the glyph mask (connected components taller than a text line are background and dropped).
     Per frame: ink box, rotation (minimum-area rectangle) and pixel count.
  2. Rest state: the longest run of frames whose ink height is stable at its full size. Style and font are
     measured on the middle frame of that run; animation is expressed relative to it.
  3. Style on the rest frame:
       fill    median colour of the eroded glyph mask;
       stroke  a narrow band of one colour hugging the glyphs (distance transform rings) -> colour + width;
       shadow  a darker copy of the glyphs at one offset (searched over a small grid) -> distance, angle, opacity;
       box     a uniform colour around the text with straight edges -> colour, padding, corner radius.
  4. Font: every candidate face (fontlib: free reel fonts + common system fonts) renders the OCR'd text; the
     render is fitted to the measured glyph mask of each line and scored by intersection-over-union. The best
     faces are refined with letter spacing (tracking). Size = em size giving the measured ink height.
  5. Animation: per-frame ink centre (or edge, for left/right-aligned text), height (scale), rotation and
     opacity, simplified with Ramer-Douglas-Peucker to the fewest keyframes that stay within a pixel / percent
     tolerance of the measured curve. Keys are written for the text layer's position, scale, rotation, opacity.

Everything is in sequence pixels (= source pixels). Confidence: font = glyph IoU; layer = OCR x font.
"""

from __future__ import annotations

import logging
import math
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Optional

import numpy as np

from .. import fontlib
from ..frames import grab_frames, iter_frames
from ..models import FontGuess, OCRResult, ProbeResult, TextEvent, TextKey, TextLayer, TextStyleResult
from . import Progress, report

log = logging.getLogger(__name__)

MIN_EVENT_CONF = 0.5
COLOR_TOL = 70.0
TOP_K = 8
# RDP tolerances (keyframes stay within these of the measured curve)
TOL_POS = 1.5  # px
TOL_SCALE = 1.0  # percent
TOL_ROT = 0.75  # degrees
TOL_OPACITY = 8.0  # percent


# ----------------------------------------------------------------------------- small helpers

def hex_to_rgb(h: str) -> np.ndarray:
    h = h.lstrip("#")
    return np.array([int(h[i:i + 2], 16) for i in (0, 2, 4)], np.float32)


def rgb_to_hex(c) -> str:
    r, g, b = np.clip(np.round(np.asarray(c, float)), 0, 255).astype(int)[:3]
    return f"#{r:02X}{g:02X}{b:02X}"


def color_dist(img: np.ndarray, color: np.ndarray) -> np.ndarray:
    return np.linalg.norm(img.astype(np.float32) - color[None, None, :], axis=2)


def rdp(t: np.ndarray, y: np.ndarray, tol: float) -> list[int]:
    """Indices kept by Ramer-Douglas-Peucker on a 1-D series (vertical distance)."""
    n = len(t)
    if n <= 2:
        return list(range(n))
    keep = {0, n - 1}
    stack = [(0, n - 1)]
    while stack:
        a, b = stack.pop()
        if b - a < 2:
            continue
        ta, tb, ya, yb = t[a], t[b], y[a], y[b]
        seg = ya + (yb - ya) * (t[a + 1:b] - ta) / max(tb - ta, 1e-9)
        d = np.abs(y[a + 1:b] - seg)
        i = int(np.argmax(d))
        if d[i] > tol:
            m = a + 1 + i
            keep.add(m)
            stack += [(a, m), (m, b)]
    return sorted(keep)


def _median3(x: np.ndarray) -> np.ndarray:
    if len(x) < 3:
        return x
    p = np.pad(x, 1, mode="edge")
    return np.median(np.stack([p[:-2], p[1:-1], p[2:]]), axis=0)


# ----------------------------------------------------------------------------- glyph masks

@dataclass
class _Region:
    x0: int
    y0: int
    x1: int
    y1: int


def _search_region(ev: TextEvent, W: int, H: int) -> tuple[_Region, float]:
    b = ev.bbox
    bx0, by0, bw, bh = b.x * W, b.y * H, b.w * W, b.h * H
    line_h = ev.font_px if ev.font_px > 0 else bh / max(ev.lines, 1)
    r = _Region(int(max(0, bx0 - 0.4 * bw - line_h)), int(max(0, by0 - 1.2 * bh)),
                int(min(W, bx0 + 1.4 * bw + line_h)), int(min(H, by0 + 2.2 * bh)))
    return r, line_h


def glyph_mask(crop: np.ndarray, fill: np.ndarray, line_h: float, tol: float = COLOR_TOL,
               stroke: Optional[np.ndarray] = None) -> np.ndarray:
    """Pixels of the fill colour that belong to text-sized components. With a known stroke colour, only
    components whose outline is mostly stroke-coloured count (removes same-coloured background)."""
    import cv2

    m = (color_dist(crop, fill) < tol).astype(np.uint8)
    n, lab, stats, _c = cv2.connectedComponentsWithStats(m, connectivity=8)
    keep = np.zeros(n, bool)
    max_h = 1.7 * line_h
    for i in range(1, n):
        x, y, w, h, a = stats[i]
        solid_block = a > 0.9 * w * h and w > 0.5 * line_h and h > 0.3 * line_h  # flat area, not a glyph
        if a >= 3 and h <= max_h and w <= 6 * max_h and not solid_block:
            keep[i] = True
    if stroke is not None and n > 1:
        near = cv2.dilate((color_dist(crop, stroke) < 70).astype(np.uint8), np.ones((3, 3), np.uint8)) > 0
        outer = cv2.dilate(m, np.ones((3, 3), np.uint8)).astype(bool) & ~m.astype(bool)
        # the ring just outside each component, labelled with the component it surrounds
        ring_lab = cv2.dilate(lab.astype(np.float32), np.ones((3, 3), np.uint8)).astype(np.int32)
        tot = np.bincount(ring_lab[outer], minlength=n)
        hit = np.bincount(ring_lab[outer & near], minlength=n)
        keep &= (hit >= 0.6 * np.maximum(tot, 1))
    return keep[lab]


def _glyph_sized(mask: np.ndarray, line_h: float) -> np.ndarray:
    """Drop specks: keep components at least 35% of a line tall (dots of i/j survive via their size floor)."""
    import cv2

    n, lab, stats, _c = cv2.connectedComponentsWithStats(mask.astype(np.uint8), connectivity=8)
    keep = np.zeros(n, bool)
    for i in range(1, n):
        if stats[i][3] >= 0.35 * line_h or stats[i][4] >= 0.02 * line_h * line_h:
            keep[i] = True
    return keep[lab]


def _hole_ratio(mask: np.ndarray) -> float:
    """Area enclosed by the mask (not reachable from the border) relative to the mask's own area."""
    import cv2

    inv = (~mask).astype(np.uint8)
    n, lab = cv2.connectedComponents(inv, connectivity=4)
    border = set(np.unique(np.concatenate([lab[0], lab[-1], lab[:, 0], lab[:, -1]]))) - {0}
    holes = (inv > 0) & ~np.isin(lab, list(border))
    return float(holes.sum() / max(1, mask.sum()))


def fill_and_stroke(crop: np.ndarray, text: str, line_h: float,
                    hint: Optional[np.ndarray] = None) -> tuple[np.ndarray, Optional[np.ndarray]]:
    """Pick the text's fill colour (and outline colour) from the colours present around the OCR box.

    Candidates are k-means colour centres. A fill colour enclosed by an outline is recognised because the
    ring just outside its glyphs is almost entirely one other candidate colour. Otherwise the candidate whose
    glyph-sized components best match the number of characters wins."""
    import cv2

    px = crop.reshape(-1, 3).astype(np.float32)
    if len(px) > 40000:
        px = px[np.random.default_rng(0).choice(len(px), 40000, replace=False)]
    k = 8
    _c, _l, centers = cv2.kmeans(px, k, None, (cv2.TERM_CRITERIA_EPS + cv2.TERM_CRITERIA_MAX_ITER, 30, 0.5), 3,
                                 cv2.KMEANS_PP_CENTERS)
    cands = [c for c in centers]
    if hint is not None:
        cands.append(hint.astype(np.float32))
    nchar = max(1, sum(ch.isalnum() for ch in text))
    nl = text.count(chr(10)) + 1
    masks = [_glyph_sized(_main_cluster(glyph_mask(crop, c, line_h, 55), line_h, nl), line_h) for c in cands]
    best = None  # (frac, i, ring colour)
    for i, mi in enumerate(masks):
        if mi.sum() < 15:
            continue
        n_i = cv2.connectedComponents(mi.astype(np.uint8))[0] - 1
        if not 0.4 * nchar <= n_i <= 2.5 * nchar:
            continue
        if _hole_ratio(mi) > 0.9:  # an outline encloses the letters; letters only enclose small counters
            continue
        m8 = mi.astype(np.uint8)
        for a, b in ((1, 2), (2, 3)):  # skip the antialiased edge: look 1-2 or 2-3 px outside the glyphs
            outer = (cv2.dilate(m8, np.ones((2 * b + 1,) * 2, np.uint8)).astype(bool)
                     & ~cv2.dilate(m8, np.ones((2 * a - 1,) * 2, np.uint8)).astype(bool))
            ring = crop[outer].astype(np.float32)
            if len(ring) < 15:
                continue
            rc = np.median(ring, axis=0)
            if np.linalg.norm(rc - cands[i]) < 60:
                continue
            frac = float(np.mean(np.linalg.norm(ring - rc, axis=1) < 60))
            score = frac * math.exp(-abs(math.log(n_i / nchar)))  # one component per character, ringed
            if frac >= 0.7 and (best is None or score > best[0]):
                best = (score, i, rc)
    if best:  # the glyphs of this colour are ringed by one other colour: fill + outline
        _f, i, rc = best
        return np.median(crop[masks[i]].astype(np.float32), axis=0), rc
    scores = []
    for c, m in zip(cands, masks):
        n_c = cv2.connectedComponents(m.astype(np.uint8))[0] - 1
        cover = m.mean()
        sc = -abs(n_c - nchar) / nchar - (2.0 if cover < 0.02 or cover > 0.6 else 0.0)
        scores.append(sc)
    i = int(np.argmax(scores))
    return np.median(crop[masks[i]].astype(np.float32), axis=0) if masks[i].sum() else cands[i], None


def ink_box(mask: np.ndarray) -> Optional[tuple[float, float, float, float]]:
    ys, xs = np.nonzero(mask)
    if len(xs) < 6:
        return None
    return (float(np.percentile(xs, 0.5)), float(np.percentile(ys, 0.5)), float(np.percentile(xs, 99.5)) + 1,
            float(np.percentile(ys, 99.5)) + 1)


def _main_cluster(mask: np.ndarray, line_h: float, lines: int = 1) -> np.ndarray:
    """Keep the glyph components of the main text block: words joined along a line (wide, short dilation),
    then lines stacked directly above/below it. Stray same-colour specks elsewhere are dropped."""
    import cv2

    if not mask.any():
        return mask
    kw, kh = max(3, int(1.6 * line_h)) | 1, max(3, int(0.35 * line_h)) | 1
    blob = cv2.dilate(mask.astype(np.uint8), np.ones((kh, kw), np.uint8))
    n, lab, stats, _c = cv2.connectedComponentsWithStats(blob, connectivity=8)
    if n <= 2:
        return mask
    weights = np.bincount(lab[mask], minlength=n)
    weights[0] = 0
    sel = {int(np.argmax(weights))}
    grew = True
    while grew:
        grew = False
        sx0 = min(stats[i][0] for i in sel); sx1 = max(stats[i][0] + stats[i][2] for i in sel)
        sy0 = min(stats[i][1] for i in sel); sy1 = max(stats[i][1] + stats[i][3] for i in sel)
        for i in range(1, n):
            if i in sel or weights[i] < 0.05 * weights[list(sel)].max():
                continue
            x, y, w, h, _a = stats[i]
            v_gap = max(y - sy1, sy0 - (y + h))
            h_overlap = min(x + w, sx1) - max(x, sx0)
            if v_gap < (1.8 if lines <= 1 else 3.2) * line_h and h_overlap > 0 and 0.4 * line_h < h < 2.5 * line_h:
                sel.add(i)
                grew = True
    return mask & np.isin(lab, list(sel))


# ----------------------------------------------------------------------------- tracking pass

@dataclass
class _Track:
    ev: TextEvent
    f0: int
    f1: int
    region: _Region
    line_h: float
    fill: np.ndarray
    stroke: Optional[np.ndarray] = None
    stroke_widths: list[float] = field(default_factory=list)  # measured on frames spread over the text's life
    shadows: list[Optional[dict]] = field(default_factory=list)
    W: int = 0
    H: int = 0
    masks: dict[int, np.ndarray] = field(default_factory=dict)  # frame -> glyph mask cropped to its ink box
    # per frame: frame -> (x0, y0, x1, y1, angle, count) in frame pixels
    obs: dict[int, tuple[float, float, float, float, float, int]] = field(default_factory=dict)
    last_mask: Optional[np.ndarray] = None


def _measure(frame: np.ndarray, tr: _Track, prev: Optional[tuple] = None):
    import cv2

    r = tr.region
    crop = frame[r.y0:r.y1, r.x0:r.x1]
    m = glyph_mask(crop, tr.fill, tr.line_h, stroke=tr.stroke)
    if prev is not None:  # continuity: the text is near where it was last frame
        gx = 0.35 * (prev[2] - prev[0]) + tr.line_h
        gy = 0.35 * (prev[3] - prev[1]) + tr.line_h
        win = np.zeros_like(m)
        win[max(0, int(prev[1] - gy - r.y0)):max(0, int(prev[3] + gy - r.y0)),
            max(0, int(prev[0] - gx - r.x0)):max(0, int(prev[2] + gx - r.x0))] = True
        m &= win
    m = _main_cluster(_glyph_sized(m, tr.line_h), tr.line_h, tr.ev.lines)
    box = ink_box(m)
    if box is None:
        return None
    ys, xs = np.nonzero(m)
    angle = 0.0
    if len(xs) > 30:
        (_cx, _cy), (rw, rh), a = cv2.minAreaRect(np.stack([xs, ys], 1).astype(np.float32))
        if rw < rh:
            a -= 90
        angle = float(((a + 45) % 90) - 45)
    x0, y0, x1, y1 = box
    tr.last_mask = m[int(y0):int(np.ceil(y1)), int(x0):int(np.ceil(x1))]
    return (x0 + r.x0, y0 + r.y0, x1 + r.x0, y1 + r.y0, angle, int(m.sum()))


def _touches_edge(ob, W: int, H: int) -> tuple[bool, bool, bool, bool]:
    return ob[0] <= 1, ob[1] <= 1, ob[2] >= W - 1, ob[3] >= H - 1


def _verify_shapes(tr: _Track, rest_f: int) -> None:
    """Drop frames whose glyph mask does not look like the rest-state text (scaled): background of the same
    colour merged with or replaced the text there. Frames clipped by the frame edge are kept."""
    import cv2

    ref = tr.masks.get(rest_f)
    if ref is None or ref.size == 0:
        return
    for f in list(tr.obs):
        m = tr.masks.get(f)
        if m is None or m.size == 0 or any(_touches_edge(tr.obs[f], tr.W, tr.H)):
            continue
        h, w = m.shape
        if h < 4 or w < 4:
            del tr.obs[f]
            continue
        rr = cv2.resize(ref.astype(np.uint8) * 255, (w, h), interpolation=cv2.INTER_AREA) > 127
        inter = np.logical_and(rr, m).sum()
        union = np.logical_or(rr, m).sum()
        ar = (w / h) / (ref.shape[1] / ref.shape[0])
        if union == 0 or inter / union < 0.35 or not 0.75 < ar < 1.33:
            del tr.obs[f]


def _contiguous(tr: _Track, mid: int, max_gap: int = 3) -> None:
    """Keep the run of observed frames (gaps of up to max_gap) that contains the OCR's middle frame."""
    fs = sorted(tr.obs)
    if not fs:
        return
    runs, cur = [], [fs[0]]
    for f in fs[1:]:
        if f - cur[-1] <= max_gap + 1:
            cur.append(f)
        else:
            runs.append(cur)
            cur = [f]
    runs.append(cur)
    keep = min(runs, key=lambda r: 0 if r[0] <= mid <= r[-1] else min(abs(mid - r[0]), abs(mid - r[-1])))
    for f in fs:
        if f < keep[0] or f > keep[-1]:
            del tr.obs[f]


def _style_sample(frame: np.ndarray, tr: _Track, ob) -> None:
    """Outline width + shadow on one frame (backgrounds differ between frames; the outline does not)."""
    import cv2

    r = tr.region
    crop = frame[r.y0:r.y1, r.x0:r.x1]
    g = 0.15 * tr.line_h + 2
    win = np.zeros(crop.shape[:2], bool)
    win[max(0, int(ob[1] - g - r.y0)):max(0, int(ob[3] + g - r.y0)),
        max(0, int(ob[0] - g - r.x0)):max(0, int(ob[2] + g - r.x0))] = True
    m = _main_cluster(_glyph_sized(glyph_mask(crop, tr.fill, tr.line_h, stroke=tr.stroke) & win, tr.line_h),
                      tr.line_h, tr.ev.lines)
    if m.sum() < 20:
        return
    glyph = m
    if tr.stroke is not None:
        _s, w = _stroke(crop, m, tr.fill, tr.line_h, known=tr.stroke)
        if w > 0:
            tr.stroke_widths.append(w)
            glyph = cv2.dilate(m.astype(np.uint8), np.ones((2 * int(w) + 1,) * 2, np.uint8)).astype(bool)
    tr.shadows.append(_shadow(crop, glyph, tr.line_h))


def _consistent_shadow(samples: list[Optional[dict]]) -> Optional[dict]:
    hits = [s for s in samples if s]
    if len(samples) < 2 or len(hits) < 0.6 * len(samples):
        return None
    dx = np.array([s["distance"] * math.sin(math.radians(s["angle"])) for s in hits])
    dy = np.array([-s["distance"] * math.cos(math.radians(s["angle"])) for s in hits])
    near = np.hypot(dx - np.median(dx), dy - np.median(dy)) <= 1.5  # one frame's busy background may mislead
    if near.sum() < 0.6 * len(samples):
        return None
    hits = [h for h, ok in zip(hits, near) if ok]
    best = dict(hits[len(hits) // 2])
    best["opacity"] = round(float(np.median([s["opacity"] for s in hits])))
    return best


def _reject_outliers(tr: _Track) -> None:
    """Drop frames whose box jumps away from both neighbours' median (a speck joined the text for a frame);
    real animation is smooth over several frames."""
    fs = sorted(tr.obs)
    if len(fs) < 5:
        return
    arr = np.array([tr.obs[f][:4] for f in fs])
    h = np.median(arr[:, 3] - arr[:, 1])
    bad = []
    for i, f in enumerate(fs):
        lo, hi = max(0, i - 3), min(len(fs), i + 4)
        nb = np.delete(arr[lo:hi], i - lo, axis=0)
        if np.max(np.abs(arr[i] - np.median(nb, axis=0))) > 0.12 * h + 2:
            # keep it if it lies on a smooth path between its neighbours (fast but real motion), or agrees
            # with one neighbour (start / end of a move)
            near = [arr[j] for j in (i - 1, i + 1) if 0 <= j < len(fs)]
            smooth = len(near) == 2 and np.max(np.abs(arr[i] - (near[0] + near[1]) / 2)) <= 0.08 * h + 2
            if not smooth and not any(np.max(np.abs(arr[i] - a)) <= 0.06 * h + 2 for a in near):
                bad.append(f)
    for f in bad:
        del tr.obs[f]


def _rest_frames(tr: _Track) -> list[int]:
    fs = sorted(tr.obs)
    if not fs:
        return []
    h = np.array([tr.obs[f][3] - tr.obs[f][1] for f in fs])
    c = np.array([tr.obs[f][5] for f in fs], float)
    # rest height = the most common height (2 px bins); prefer the larger of near-ties (end state of a pop)
    bins = np.round(h / 2).astype(int)
    vals, counts = np.unique(bins, return_counts=True)
    cand = vals[counts >= 0.8 * counts.max()]
    top = float(np.median(h[bins == cand.max()]))
    ok = (np.abs(h - top) <= max(1.5, 0.03 * top)) & (c >= 0.5 * np.median(c[np.abs(h - top) <= 2]))
    best, cur = [], []
    for f, o in zip(fs, ok):
        if o and (not cur or f == cur[-1] + 1):
            cur.append(f)
        else:
            if len(cur) > len(best):
                best = cur
            cur = [f] if o else []
    if len(cur) > len(best):
        best = cur
    return best or fs


# ----------------------------------------------------------------------------- style on the rest frame

def _lines(mask: np.ndarray, n_lines: int, line_h: float) -> list[tuple[int, int, int, int]]:
    """Ink boxes (x0, y0, x1, y1) of each text line, top to bottom."""
    rows = mask.any(axis=1)
    bands, start = [], None
    gap_min = max(1, int(0.12 * line_h))
    gap = 0
    for y, on in enumerate(rows):
        if on:
            if start is None:
                start = y
            gap = 0
            end = y
        elif start is not None:
            gap += 1
            if gap >= gap_min:
                bands.append((start, end + 1))
                start, gap = None, 0
    if start is not None:
        bands.append((start, end + 1))
    bands = [b for b in bands if b[1] - b[0] >= 0.25 * line_h]
    out = []
    for a, b in bands:
        cols = np.nonzero(mask[a:b].any(axis=0))[0]
        if len(cols):
            sub = mask[a:b, cols[0]:cols[-1] + 1]
            rr = np.nonzero(sub.any(axis=1))[0]
            out.append((int(cols[0]), a + int(rr[0]), int(cols[-1]) + 1, a + int(rr[-1]) + 1))
    return out


def _stroke(crop: np.ndarray, fill_mask: np.ndarray, fill: np.ndarray, line_h: float,
            known: Optional[np.ndarray] = None):
    import cv2

    dt = cv2.distanceTransform((~fill_mask).astype(np.uint8), cv2.DIST_L2, 3)
    near = (dt > 0.5) & (dt <= 2.0)
    if near.sum() < 20:
        return None, 0.0
    px = crop[near].astype(np.float32)
    s = known if known is not None else np.median(px, axis=0)
    if np.linalg.norm(s - fill) < 60:
        return None, 0.0
    if known is None and np.median(np.linalg.norm(px - s, axis=1)) > 40:
        return None, 0.0
    width = 0.0
    maxd = max(3, int(0.35 * line_h))
    for d in range(1, maxd + 1):
        ring = (dt > d - 1) & (dt <= d)
        if ring.sum() < 10:
            break
        frac = float(np.mean(np.linalg.norm(crop[ring].astype(np.float32) - s, axis=1) < 60))
        if frac >= 0.6:
            width = float(d)
        elif width > 0 or d > 2:
            break
    # beyond the stroke, the background must not be the same colour everywhere (else it is just background)
    beyond = (dt > width + 1) & (dt <= width + 4)
    if known is None and beyond.sum() > 10 and np.mean(np.linalg.norm(crop[beyond].astype(np.float32) - s, axis=1) < 50) > 0.8:
        return None, 0.0
    # the measured band includes antialiasing on both edges: half a pixel
    return rgb_to_hex(s), width


def _shadow(crop: np.ndarray, glyph: np.ndarray, line_h: float):
    import cv2

    lum = crop.astype(np.float32) @ np.array([0.299, 0.587, 0.114], np.float32)
    grown = cv2.dilate(glyph.astype(np.uint8), np.ones((3, 3), np.uint8)).astype(bool)
    r = max(2, int(0.15 * line_h))
    best = (0.0, 0, 0, 0.0)
    H, W = glyph.shape

    def shifted(dx: int, dy: int) -> np.ndarray:
        out = np.zeros_like(glyph)
        ys, ye = max(0, dy), min(H, H + dy)
        xs, xe = max(0, dx), min(W, W + dx)
        out[ys:ye, xs:xe] = glyph[ys - dy:ye - dy, xs - dx:xe - dx]
        return out

    scored = []
    for dy in range(-r, r + 1):
        for dx in range(-r, r + 1):
            if dx * dx + dy * dy < 4:
                continue
            sh = shifted(dx, dy) & ~grown
            ct = shifted(-dx, -dy) & ~grown
            if sh.sum() < 20 or ct.sum() < 20:
                continue
            diff = float(lum[ct].mean() - lum[sh].mean())
            scored.append((diff, dx, dy, float(lum[ct].mean())))
            if diff > best[0]:
                best = (diff, dx, dy, float(lum[ct].mean()))
    if best[0] < 25:
        return None
    # every offset up to the true one looks dark (the shadow covers it), so darkness alone does not give the
    # offset: fit it instead. The shadow is the glyph mask shifted by (dx, dy): pick the offset whose shifted mask
    # best correlates with how dark each pixel around the text is.
    ring = cv2.dilate(glyph.astype(np.uint8), np.ones((2 * r + 3,) * 2, np.uint8)).astype(bool) & ~grown
    x = -lum[ring]
    x = (x - x.mean()) / (x.std() + 1e-6)
    fits = []
    for _d, cdx, cdy, _c in scored:
        y = shifted(cdx, cdy)[ring].astype(np.float32)
        if y.sum() < 20:
            continue
        fits.append((float(np.mean(x * (y - y.mean())) / (y.std() + 1e-6)), cdx, cdy))
    _corr, dx, dy = max(fits)
    sh0 = shifted(dx, dy) & ~grown
    ct0 = shifted(-dx, -dy) & ~grown
    ctrl = float(lum[ct0].mean())
    diff = ctrl - float(lum[sh0].mean())
    if diff < 25:
        return None
    dist = math.hypot(dx, dy)
    angle = (math.degrees(math.atan2(dy, dx)) + 90.0) % 360.0
    sh = shifted(dx, dy) & ~grown
    color = np.median(crop[sh].astype(np.float32), axis=0)
    opacity = float(np.clip(100.0 * diff / max(ctrl, 1.0), 20, 100))
    return {"color": rgb_to_hex(color * 0.3), "distance": round(dist, 1), "angle": round(angle, 1),
            "opacity": round(opacity), "blur": round(0.15 * dist, 1)}


def _background(crop: np.ndarray, glyph: np.ndarray, ink: tuple[int, int, int, int], line_h: float):
    import cv2

    pad = max(4, int(0.5 * line_h))
    x0, y0, x1, y1 = ink
    H, W = glyph.shape
    grown = cv2.dilate(glyph.astype(np.uint8), np.ones((5, 5), np.uint8)).astype(bool)
    ex = (slice(max(0, y0 - pad // 2), min(H, y1 + pad // 2)), slice(max(0, x0 - pad // 2), min(W, x1 + pad // 2)))
    sub, gsub = crop[ex], grown[ex]
    px = sub[~gsub].astype(np.float32)
    if len(px) < 50:
        return None
    b = np.median(px, axis=0)
    if np.mean(np.linalg.norm(px - b, axis=1) < 28) < 0.85:
        return None

    def run(lines) -> int:  # lines: (pixels, glyph flags); glyph pixels are ignored
        n = 0
        for line, g in lines:
            line = line[~g]
            if len(line) and np.mean(np.linalg.norm(line.astype(np.float32) - b, axis=-1) < 30) < 0.9:
                break
            n += 1
        return n

    lim = int(1.6 * line_h)
    top = run([(crop[y, x0:x1], grown[y, x0:x1]) for y in range(y0 - 1, max(-1, y0 - lim), -1)])
    bot = run([(crop[y, x0:x1], grown[y, x0:x1]) for y in range(y1, min(H, y1 + lim))])
    lef = run([(crop[y0:y1, x], grown[y0:y1, x]) for x in range(x0 - 1, max(-1, x0 - lim), -1)])
    rig = run([(crop[y0:y1, x], grown[y0:y1, x]) for x in range(x1, min(W, x1 + lim))])
    edges = [top, bot, lef, rig]
    if min(edges) < 2 or max(edges) >= lim - 1:  # no visible box edge: the "box" is just flat background
        return None
    bx0, by0, bx1, by1 = x0 - lef, y0 - top, x1 + rig, y1 + bot
    # corner radius: how far along the diagonal the top-left corner is not box-coloured
    d = 0
    while d < min(top, lef) and np.linalg.norm(crop[by0 + d, bx0 + d].astype(np.float32) - b) > 30:
        d += 1
    radius = d / (1 - 1 / math.sqrt(2)) if d else 0.0
    tex = float(np.median(np.abs(px - b)))
    opacity = 100.0 if tex < 6 else 75.0
    return {"color": rgb_to_hex(b), "padding": round(float(np.mean(edges)), 1), "radius": round(radius, 1),
            "opacity": opacity, "box": (bx0, by0, bx1, by1)}


# ----------------------------------------------------------------------------- font matching

@lru_cache(maxsize=4096)
def _font(path: str, size: int):
    from PIL import ImageFont

    return ImageFont.truetype(path, size)


def layout_line(path: str, text: str, size: float, tracking_px: float = 0.0):
    """Render one line. Returns (mask, ink box relative to the pen origin on the baseline, advance width)."""
    from PIL import Image, ImageDraw

    isz = max(4, int(round(size)))
    f = _font(path, isz)
    k = size / isz
    asc, desc = f.getmetrics()
    if abs(tracking_px) < 0.05:
        adv = f.getlength(text)
        wpx = int(adv + 4 * isz) + 4
        img = Image.new("L", (wpx, asc + desc + 2 * isz), 0)
        ImageDraw.Draw(img).text((2 * isz, asc + isz), text, font=f, fill=255, anchor="ls")
    else:
        adv = sum(f.getlength(ch) for ch in text) + tracking_px / k * max(0, len(text) - 1)
        wpx = int(abs(adv) + 4 * isz) + 4
        img = Image.new("L", (wpx, asc + desc + 2 * isz), 0)
        d = ImageDraw.Draw(img)
        x = 2 * isz
        for ch in text:
            d.text((x, asc + isz), ch, font=f, fill=255, anchor="ls")
            x += f.getlength(ch) + tracking_px / k
    a = np.asarray(img) > 127
    ys, xs = np.nonzero(a)
    if len(xs) == 0:
        return None, None, adv * k
    bx0, by0, bx1, by1 = xs.min(), ys.min(), xs.max() + 1, ys.max() + 1
    rel = ((bx0 - 2 * isz) * k, (by0 - asc - isz) * k, (bx1 - 2 * isz) * k, (by1 - asc - isz) * k)
    return a[by0:by1, bx0:bx1], rel, adv * k


def _iou_fit(measured: np.ndarray, rendered: np.ndarray) -> float:
    import cv2

    h, w = measured.shape
    if rendered is None or h < 3 or w < 3:
        return 0.0
    r = cv2.resize(rendered.astype(np.uint8) * 255, (w, h), interpolation=cv2.INTER_AREA) > 127
    inter = np.logical_and(r, measured).sum()
    union = np.logical_or(r, measured).sum()
    return float(inter / union) if union else 0.0


@dataclass
class _FontFit:
    face: fontlib.FontFace
    score: float
    size: float = 0.0
    tracking_px: float = 0.0
    text: str = ""


def match_font(lines: list[tuple[str, np.ndarray]], faces: tuple[fontlib.FontFace, ...]) -> list[_FontFit]:
    """lines: (text, measured glyph mask cropped to its ink box). Returns fits, best first."""
    if not lines or not faces:
        return []
    weights = np.array([max(1, m.shape[1]) for _t, m in lines], float)
    weights /= weights.sum()
    variants = [None, "upper"] if any(c.islower() for t, _m in lines for c in t) else [None]
    coarse: list[_FontFit] = []
    for face in faces:
        for var in variants:
            score = 0.0
            for (text, m), wgt in zip(lines, weights):
                t = text.upper() if var == "upper" else text
                r, rel, _adv = layout_line(face.path, t, 100.0)
                if r is None:
                    break
                ar_r = r.shape[1] / r.shape[0]
                ar_m = m.shape[1] / m.shape[0]
                pen = math.exp(-1.5 * abs(math.log(ar_r / ar_m)))
                score += wgt * _iou_fit(m, r) * (0.5 + 0.5 * pen)
            else:
                coarse.append(_FontFit(face, score, text=var or ""))
    coarse.sort(key=lambda f: -f.score)
    # refine the best with size + tracking fitted to the longest line
    i_long = int(np.argmax([m.shape[1] for _t, m in lines]))
    out: list[_FontFit] = []
    for fit in coarse[:TOP_K]:
        text, m = lines[i_long]
        t = text.upper() if fit.text == "upper" else text
        r100, rel100, _a = layout_line(fit.face.path, t, 100.0)
        size = 100.0 * m.shape[0] / max(1.0, rel100[3] - rel100[1])
        r0, rel0, _a = layout_line(fit.face.path, t, size)
        trk = 0.0
        if len(t) > 1:
            trk = (m.shape[1] - (rel0[2] - rel0[0])) / (len(t) - 1)
            if abs(trk) < 0.01 * size:
                trk = 0.0
        score = 0.0
        for (tx, mm), wgt in zip(lines, weights):
            tt = tx.upper() if fit.text == "upper" else tx
            rr, _rel, _a = layout_line(fit.face.path, tt, size, trk)
            score += wgt * _iou_fit(mm, rr)
        score *= math.exp(-3.0 * abs(trk / size))
        out.append(_FontFit(fit.face, score, size, trk, fit.text))
    out.sort(key=lambda f: -f.score)
    return out


# ----------------------------------------------------------------------------- per event

def _guess(fit: _FontFit) -> FontGuess:
    f = fit.face
    return FontGuess(family=f.family, style=f.style, legacy_family=f.legacy_family, legacy_style=f.legacy_style,
                     path=f.path, source=f.source, score=round(fit.score, 3))


def _alignment(line_boxes: list[tuple[float, float, float, float]], W: int) -> str:
    if len(line_boxes) >= 2:
        lefts = np.std([b[0] for b in line_boxes])
        rights = np.std([b[2] for b in line_boxes])
        cents = np.std([(b[0] + b[2]) / 2 for b in line_boxes])
        return ["left", "center", "right"][int(np.argmin([lefts + 0.5, cents, rights + 0.5]))]
    x0, _y0, x1, _y1 = line_boxes[0]
    c = (x0 + x1) / 2
    if abs(c - W / 2) < 0.05 * W:
        return "center"
    if x0 < 0.3 * W and c < W / 2:
        return "left"
    if x1 > 0.7 * W and c > W / 2:
        return "right"
    return "center"


def _anchor_x(box, align: str) -> float:
    return box[0] if align == "left" else box[2] if align == "right" else (box[0] + box[2]) / 2


def build_layer(tr: _Track, rest_f: int, frame: np.ndarray, faces, fps: float, W: int, H: int) -> Optional[TextLayer]:
    import cv2

    ev = tr.ev
    r = tr.region
    crop = frame[r.y0:r.y1, r.x0:r.x1]
    ob = tr.obs[rest_f]
    win = np.zeros(crop.shape[:2], bool)
    g = 0.15 * tr.line_h + 2
    win[max(0, int(ob[1] - g - r.y0)):max(0, int(ob[3] + g - r.y0)),
        max(0, int(ob[0] - g - r.x0)):max(0, int(ob[2] + g - r.x0))] = True

    def glyphs(fill_c, tol=COLOR_TOL):
        return _main_cluster(_glyph_sized(glyph_mask(crop, fill_c, tr.line_h, tol, stroke=tr.stroke) & win,
                                          tr.line_h), tr.line_h, tr.ev.lines)

    m0 = glyphs(tr.fill)
    if m0.sum() < 20:
        return None
    core = cv2.erode(m0.astype(np.uint8), np.ones((3, 3), np.uint8)).astype(bool)
    fill = np.median(crop[core if core.sum() > 20 else m0].astype(np.float32), axis=0)
    tol = float(np.clip(np.percentile(color_dist(crop[core if core.sum() > 20 else m0], fill), 98) + 25, 40, 90))
    mask = glyphs(fill, tol)
    texts = [t for t in ev.text.split("\n") if t.strip()] or [ev.text]
    lboxes = _lines(mask, len(texts), tr.line_h)
    if not lboxes:
        return None
    if len(lboxes) != len(texts):  # projection disagrees with OCR's line split: treat as one line
        texts = [" ".join(texts)]
        ys, xs = np.nonzero(mask)
        lboxes = [(int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1)]
    line_masks = [(t, mask[b[1]:b[3], b[0]:b[2]]) for t, b in zip(texts, lboxes)]
    fits = match_font(line_masks, faces)
    if not fits:
        return None
    best = fits[0]
    if best.text == "upper":
        texts = [t.upper() for t in texts]
    align = _alignment([(b[0] + r.x0, b[1] + r.y0, b[2] + r.x0, b[3] + r.y0) for b in lboxes], W)

    # position: alignment point on the first baseline (sequence pixels)
    _rm, rel, adv = layout_line(best.face.path, texts[0], best.size, best.tracking_px)
    ax_rel = 0.0 if align == "left" else adv if align == "right" else adv / 2
    b0 = lboxes[0]
    px = r.x0 + b0[0] - rel[0] + ax_rel
    py = r.y0 + b0[1] - rel[1]
    line_gap = 0.0
    if len(lboxes) > 1:
        _r1, rel1, _a1 = layout_line(best.face.path, texts[1], best.size, best.tracking_px)
        base1 = lboxes[1][1] - rel1[1]
        line_gap = float(base1 - (b0[1] - rel[1]))

    stroke, sw = _stroke(crop, mask, fill, tr.line_h, known=tr.stroke)
    if stroke and tr.stroke_widths:  # the thinnest measurement is the one not merged with dark background
        sw = float(min(min(tr.stroke_widths), sw))
    glyph = mask
    if stroke:
        glyph = cv2.dilate(mask.astype(np.uint8), np.ones((2 * int(sw) + 1,) * 2, np.uint8)).astype(bool)
    log.debug("shadow samples %s: %s", tr.ev.id, tr.shadows)
    shadow = _consistent_shadow(tr.shadows + [_shadow(crop, glyph, tr.line_h)])
    allbox = (min(b[0] for b in lboxes), min(b[1] for b in lboxes), max(b[2] for b in lboxes),
              max(b[3] for b in lboxes))
    bg = _background(crop, glyph, allbox, tr.line_h)
    if stroke and sw >= 0.2 * tr.line_h:  # a very wide "outline" may be a box behind the text
        box_bg = _background(crop, mask, allbox, tr.line_h)
        if box_bg and np.linalg.norm(hex_to_rgb(box_bg["color"]) - hex_to_rgb(stroke)) < 60:
            bg, stroke, sw = box_bg, None, 0.0

    # ---- animation, relative to the rest frame
    fs = sorted(tr.obs)
    rest = tr.obs[rest_f]
    h_rest = rest[3] - rest[1]
    c_rest = rest[5]
    ang_rest = rest[4]
    ax_rest = _anchor_x(rest, align)
    cy_rest = (rest[1] + rest[3]) / 2
    off = np.array([ax_rest - px, cy_rest - py])  # rest anchor relative to the alignment point (scale 1)
    t = np.array([f / fps for f in fs])
    w_rest = rest[2] - rest[0]
    # text partly outside the frame (sliding in): the clipped edge is not the text's edge; rebuild it from the
    # opposite edge and the rest size
    kk, lefts, rights, tops, bots, clipped = [], [], [], [], [], []
    for f in fs:
        x0, y0, x1, y1 = tr.obs[f][:4]
        cl, ct, cr, cb = _touches_edge(tr.obs[f], W, H)
        k_f = (y1 - y0) / h_rest if not (ct or cb) else (x1 - x0) / w_rest if not (cl or cr) else 1.0
        kk.append(k_f)
        lefts.append(x1 - k_f * w_rest if cl and not cr else x0)
        rights.append(x0 + k_f * w_rest if cr and not cl else x1)
        tops.append(y1 - k_f * h_rest if ct and not cb else y0)
        bots.append(y0 + k_f * h_rest if cb and not ct else y1)
        clipped.append(cl or ct or cr or cb)
    clipped = np.array(clipped)
    kk, cy_raw = np.array(kk), (np.array(tops) + np.array(bots)) / 2
    if clipped.any() and (~clipped).any():  # visible letters of clipped text do not give its size or height:
        idx_ok = np.nonzero(~clipped)[0]   # take both from the nearest frame where the text is whole
        for i in np.nonzero(clipped)[0]:
            j = idx_ok[np.argmin(np.abs(idx_ok - i))]
            ratio = kk[j] / max(kk[i], 1e-6)
            lefts[i] = rights[i] - kk[j] * w_rest if lefts[i] != tr.obs[fs[i]][0] else lefts[i]
            rights[i] = lefts[i] + kk[j] * w_rest if rights[i] != tr.obs[fs[i]][2] else rights[i]
            kk[i], cy_raw[i] = kk[j], cy_raw[j]
            del ratio
    k = np.clip(_median3(kk), 0.02, 20)
    hh = k * h_rest
    lefts, rights = np.array(lefts), np.array(rights)
    axs = _median3(lefts if align == "left" else rights if align == "right" else (lefts + rights) / 2)
    cys = _median3(cy_raw)
    rot = _median3(_median3(np.array([tr.obs[f][4] - ang_rest for f in fs])))
    sustained = np.convolve((np.abs(rot) > 2.0).astype(int), np.ones(4, int), "same") >= 4
    if not sustained.any():  # minAreaRect jitters by a degree on text lines: only real rotation counts
        rot = np.zeros_like(rot)
    op = np.clip(_median3(np.array([tr.obs[f][5] for f in fs], float)) / (c_rest * k ** 2), 0, 1) * 100
    op = np.where((op > 85) | clipped, 100.0, op)
    th = np.radians(rot)
    pxs = axs - k * (np.cos(th) * off[0] - np.sin(th) * off[1])
    pys = cys - k * (np.sin(th) * off[0] + np.cos(th) * off[1])

    tol_scale = max(TOL_SCALE, 100.0 / max(h_rest, 1.0))  # one pixel of text height
    chans = [(pxs, TOL_POS), (pys, TOL_POS), (k * 100, tol_scale), (rot, TOL_ROT), (op, TOL_OPACITY)]
    moving = [np.ptp(v) > 2.5 * tol for v, tol in chans]  # measurement noise is about one tolerance
    keys: list[TextKey] = []
    animation = "static"
    if any(moving):
        idx = sorted(set().union(*[rdp(t, v, tol) for (v, tol), mv in zip(chans, moving) if mv]))
        keys = [TextKey(t=round(float(t[i]), 4), x=round(float(pxs[i]), 2), y=round(float(pys[i]), 2),
                        scale=round(float(k[i] * 100), 2), rotation=round(float(rot[i]), 2),
                        opacity=round(float(op[i]), 1)) for i in idx]
        kinds = []
        if moving[2]:
            kinds.append("pop")
        if moving[0] or moving[1]:
            kinds.append("slide" if not moving[2] else "move")
        if moving[4]:
            kinds.append("fade")
        if moving[3]:
            kinds.append("rotate")
        animation = "+".join(kinds)
        if moving[4]:  # faint ends of a fade are below what can be measured: extend the ramps to 0 %
            for a, b, at_start in ((0, 1, True), (-1, -2, False)):
                if len(keys) >= 2 and 0 < keys[a].opacity < 50 and keys[b].opacity > keys[a].opacity:
                    dt = (keys[b].t - keys[a].t) * keys[a].opacity / (keys[b].opacity - keys[a].opacity)
                    t0 = max(0.0, keys[a].t - dt) if at_start else keys[a].t + dt
                    k0 = keys[a].model_copy(update={"t": round(float(t0), 4), "opacity": 0.0})
                    keys = [k0, *keys] if at_start else [*keys, k0]
    widths = np.array([tr.obs[f][2] - tr.obs[f][0] for f in fs])
    notes = []
    widths = widths[~clipped] if (~clipped).any() else widths
    if np.ptp(hh) < 0.03 * h_rest and widths.min() < 0.8 * widths.max():
        animation = "reveal" if animation == "static" else animation + "+reveal"
        notes.append("Text is revealed progressively (typewriter / word-by-word); the layer shows the full text.")

    frames = [[int(f), *(round(v, 5) for v in (tr.obs[f][0] / W, tr.obs[f][1] / H, tr.obs[f][2] / W,
                                                 tr.obs[f][3] / H))] for f in fs]
    second = next((f for f in fits[1:] if f.face.family != best.face.family), None)
    margin = best.score - (second.score if second else 0.0)
    font_conf = float(np.clip(best.score * (0.7 + min(margin, 0.15) * 2), 0, 1))
    if best.face.source == "system" and best.face.family not in ("Arial", "Impact"):
        notes.append(f"Matched a system font ({best.face.family}); on another computer it may be missing.")
    return TextLayer(
        event_id=ev.id, kind=ev.kind, text="\n".join(texts),
        start=round(min(ev.start, fs[0] / fps, keys[0].t if keys else 1e9), 4),
        end=round(max(ev.end, (fs[-1] + 1) / fps, keys[-1].t if keys else 0), 4), font=_guess(best),
        alternatives=[_guess(f) for f in fits[1:4]], size=round(best.size, 2),
        tracking=round(1000 * best.tracking_px / best.size, 1), line_gap=round(line_gap, 2), align=align,  # type: ignore
        caps=best.text == "upper", fill=rgb_to_hex(fill), stroke=stroke, stroke_width=round(sw, 1),
        shadow=shadow["color"] if shadow else None, shadow_distance=shadow["distance"] if shadow else 0.0,
        shadow_angle=shadow["angle"] if shadow else 135.0, shadow_opacity=shadow["opacity"] if shadow else 0.0,
        shadow_blur=shadow["blur"] if shadow else 0.0, background=bg["color"] if bg else None,
        background_opacity=bg["opacity"] if bg else 100.0, background_padding=bg["padding"] if bg else 0.0,
        background_radius=bg["radius"] if bg else 0.0, position=(round(float(px), 2), round(float(py), 2)),
        keys=keys, animation=animation, frames=frames, font_confidence=round(font_conf, 3),
        confidence=round(float(np.clip(ev.confidence * (0.5 + 0.5 * font_conf), 0, 1)), 3), notes=notes)


# ----------------------------------------------------------------------------- main

def _fade_frames(tr: _Track, fps: float) -> list[int]:
    """Frames whose opacity is fitted from pixels: the window edges where the colour mask lost the faint text,
    plus the first / last second of detected frames (partly transparent text still passes the colour test)."""
    if not tr.obs:
        return []
    first, last, n = min(tr.obs), max(tr.obs), int(round(fps))
    fs = set(range(tr.f0, min(first + n, last + 1))) | set(range(max(last - n + 1, first), tr.f1 + 1))
    return sorted(fs)


def _fit_fades(tr: _Track, rest_f: int, frames: dict[int, np.ndarray], fps: float) -> None:
    """Opacity of a text that fades while standing still: in each frame the glyph cores (fill colour in the rest
    frame) average alpha*fill + (1-alpha)*background, and the background average is read from a ring around the
    text in the same frame (works on moving backgrounds; per-pixel colours average out over thousands of pixels).
    Writes the fitted alpha into the observations as glyph coverage (count = rest count * alpha)."""
    import cv2

    r, rest = tr.region, tr.obs.get(rest_f)
    if rest is None or rest_f not in frames:
        return
    T = frames[rest_f][r.y0:r.y1, r.x0:r.x1]
    m = _main_cluster(_glyph_sized(glyph_mask(T, tr.fill, tr.line_h, stroke=tr.stroke), tr.line_h), tr.line_h,
                      tr.ev.lines)
    core = cv2.erode(m.astype(np.uint8), np.ones((3, 3), np.uint8)).astype(bool)
    if core.sum() < 50:
        return
    grow = max(3, int(0.15 * tr.line_h)) | 1
    near = cv2.dilate(m.astype(np.uint8), np.ones((grow, grow), np.uint8)).astype(bool)  # outline / shadow
    ring = cv2.dilate(m.astype(np.uint8), np.ones((3 * grow, 3 * grow), np.uint8)).astype(bool) & ~near
    if ring.sum() < 50:
        return
    fill = tr.fill.astype(np.float32)
    first, last = min(tr.obs), max(tr.obs)
    c_rest = rest[5]

    def same_box(o) -> bool:
        return o is not None and max(abs(a - b) for a, b in zip(o[:4], rest[:4])) <= 2.5

    def alpha(f: int) -> Optional[float]:
        O = frames[f][r.y0:r.y1, r.x0:r.x1].astype(np.float32)
        bgm = O[ring].mean(axis=0)
        d = fill - bgm
        if np.linalg.norm(d) < 40:
            return None
        return float(np.clip((O[core].mean(axis=0) - bgm) @ d / (d @ d), 0, 1))

    for edge, seq in ((first, [f for f in sorted(frames) if tr.f0 <= f <= min(first + fps, last)]),
                      (last, [f for f in sorted(frames, reverse=True) if max(last - fps, first) <= f <= tr.f1])):
        if not same_box(tr.obs.get(edge)):
            continue  # it moves while it appears: coverage / scale keys already describe it
        fitted: dict[int, float] = {}
        for f in seq:  # from the outside in; stop once the text is fully on
            if f in tr.obs and not same_box(tr.obs[f]):
                break
            a = alpha(f)
            if a is None:
                fitted = {}
                break
            fitted[f] = a
            if a >= 0.97 and f in tr.obs:
                break
        if not fitted or max(fitted.values()) < 0.97 or min(fitted.values()) > 0.85:
            continue  # never fully on / never faded: not a fade
        for f, a in fitted.items():
            if a >= 0.97:
                if f in tr.obs:
                    tr.obs[f] = (*tr.obs[f][:5], c_rest)
            elif a > 0.12:  # the ring estimate leaves a few % of bias when the text is absent
                tr.obs[f] = (*rest[:5], int(round(c_rest * a)))
            elif f in tr.obs:
                del tr.obs[f]


def merge_line_events(events: list[TextEvent], fps: float) -> list[TextEvent]:
    """OCR splits widely spaced lines into separate events; lines that appear and disappear together, are stacked
    and share a colour are one caption block."""
    from ..models import BBox

    evs = sorted(events, key=lambda e: (e.start, e.bbox.y))
    out: list[TextEvent] = []
    for e in evs:
        host = None
        for o in out:
            lh = o.bbox.h / max(o.lines, 1)
            gap = e.bbox.y - (o.bbox.y + o.bbox.h)
            overlap = min(o.bbox.x + o.bbox.w, e.bbox.x + e.bbox.w) - max(o.bbox.x, e.bbox.x)
            if (o.kind == e.kind and abs(o.start - e.start) <= 3 / fps + 0.05 and abs(o.end - e.end) <= 3 / fps + 0.05
                    and -0.3 * lh < gap < 2.5 * lh and overlap > 0
                    and np.linalg.norm(hex_to_rgb(o.color) - hex_to_rgb(e.color)) < 60
                    and abs(e.bbox.h - lh) < 0.35 * lh):
                host = o
                break
        if host is None:
            out.append(e)
            continue
        b, c = host.bbox, e.bbox
        x0, y0 = min(b.x, c.x), min(b.y, c.y)
        x1, y1 = max(b.x + b.w, c.x + c.w), max(b.y + b.h, c.y + c.h)
        merged = host.model_copy(update={
            "text": host.text + "\n" + e.text, "bbox": BBox(x=x0, y=y0, w=x1 - x0, h=y1 - y0),
            "lines": host.lines + e.lines, "confidence": round(min(host.confidence, e.confidence), 3),
            "start": min(host.start, e.start), "end": max(host.end, e.end)})
        out[out.index(host)] = merged
    return out


def analyze_text_styles(video: Path, probe: ProbeResult, ocr: OCRResult, progress: Progress = None,
                        faces: Optional[tuple[fontlib.FontFace, ...]] = None) -> TextStyleResult:
    W, H, fps = probe.width, probe.height, probe.fps
    faces = faces if faces is not None else fontlib.candidates()
    notes: list[str] = []
    if not faces:
        raise RuntimeError("No fonts to match against (run `reelforge fonts install`).")
    if not any(f.source == "library" for f in faces):
        notes.append("Font library not installed: only system fonts were tried (run `reelforge fonts install`).")
    events = merge_line_events([e for e in ocr.events if e.confidence >= MIN_EVENT_CONF], fps)
    if not events:
        return TextStyleResult(layers=[], fonts_considered=len(faces), notes=["No on-screen text to rebuild."])

    # fill + outline colours on the OCR's middle frame, inside the OCR box
    mids = {ev.id: int(round((ev.start + ev.end) / 2 * fps)) for ev in events}
    report(progress, 0.02, "reading text colours")
    init = grab_frames(video, W, H, list(mids.values()))
    tracks: list[_Track] = []
    for ev in events:
        reg, line_h = _search_region(ev, W, H)
        ext = int(round(0.5 * fps))  # OCR samples at 2-5 fps and misses small / faint text: look around
        f0 = max(0, int(round(ev.start * fps)) - ext)
        f1 = min(probe.frame_count - 1, int(round(ev.end * fps)) - 1 + ext)
        fill, stroke = hex_to_rgb(ev.color), None
        fr = init.get(mids[ev.id])
        if fr is not None:
            b = ev.bbox
            pad = int(0.15 * line_h)
            box = fr[max(0, int(b.y * H) - pad):min(H, int((b.y + b.h) * H) + pad),
                     max(0, int(b.x * W) - pad):min(W, int((b.x + b.w) * W) + pad)]
            if box.size:
                fill, stroke = fill_and_stroke(box, ev.text, line_h, hint=hex_to_rgb(ev.color))
        tracks.append(_Track(ev, f0, f1, reg, line_h, fill, stroke, W=W, H=H))

    report(progress, 0.05, f"tracking {len(tracks)} texts frame by frame")
    last = max(t.f1 for t in tracks)
    for i, fr in enumerate(iter_frames(video, W, H)):
        if i > last:
            break
        for tr in tracks:
            if tr.f0 <= i <= tr.f1:
                prev = tr.obs.get(i - 1)
                o = _measure(fr, tr, prev)
                if o is None and prev is not None:
                    o = _measure(fr, tr)
                if o is not None:
                    tr.obs[i] = o
                    if tr.last_mask is not None:
                        tr.masks[i] = tr.last_mask
                    span = max(1, tr.f1 - tr.f0)
                    if (i - tr.f0) % max(1, span // 6) == 0 and len(tr.shadows) < 8:
                        _style_sample(fr, tr, o)
        if i % 15 == 0:
            report(progress, 0.05 + 0.42 * i / max(1, last), f"frame {i}/{last}")

    for tr in tracks:
        _contiguous(tr, mids[tr.ev.id])
        _reject_outliers(tr)
        rf = _rest_frames(tr)
        if rf:
            _verify_shapes(tr, rf[len(rf) // 2])
            _contiguous(tr, mids[tr.ev.id], max_gap=int(fps))
        tr.masks.clear()
    rest = {id(tr): _rest_frames(tr) for tr in tracks}
    want = {tr.ev.id: rest[id(tr)][len(rest[id(tr)]) // 2] for tr in tracks if rest[id(tr)]}
    report(progress, 0.5, "measuring style on rest frames")
    frames = grab_frames(video, W, H, list(want.values()))
    report(progress, 0.52, "measuring fades")
    fade_fs = {tr.ev.id: _fade_frames(tr, fps) for tr in tracks if tr.ev.id in want}
    fade_frames = grab_frames(video, W, H, sorted(set().union(*fade_fs.values()) - set(frames))) if fade_fs else {}
    fade_frames.update(frames)
    for tr in tracks:
        if tr.ev.id in want:
            try:
                _fit_fades(tr, want[tr.ev.id], {f: fade_frames[f] for f in fade_fs[tr.ev.id] + [want[tr.ev.id]]
                                                if f in fade_frames}, fps)
            except Exception as exc:
                log.warning("fade fit %s failed: %s", tr.ev.id, exc, exc_info=True)
    del fade_frames
    layers: list[TextLayer] = []
    for j, tr in enumerate(tracks):
        rf = want.get(tr.ev.id)
        if rf is None or rf not in frames:
            notes.append(f"{tr.ev.id} '{tr.ev.text[:30]}': text not found in the frames; left as OCR caption only.")
            continue
        try:
            layer = build_layer(tr, rf, frames[rf], faces, fps, W, H)
        except Exception as exc:  # one bad text must not lose the others
            log.warning("text style %s failed: %s", tr.ev.id, exc, exc_info=True)
            layer = None
        if layer:
            layers.append(layer)
            log.info("text %s %r: %s %s %.0fpx, fill %s%s%s%s, %s (%d keys), font IoU %.2f", layer.event_id,
                     layer.text[:24], layer.font.family, layer.font.style, layer.size, layer.fill,
                     f", stroke {layer.stroke} {layer.stroke_width:g}px" if layer.stroke else "",
                     f", shadow {layer.shadow_distance:g}px@{layer.shadow_angle:g}" if layer.shadow else "",
                     f", box {layer.background}" if layer.background else "", layer.animation, len(layer.keys),
                     layer.font.score)
        report(progress, 0.5 + 0.5 * (j + 1) / len(tracks), f"text {j + 1}/{len(tracks)}")
    notes.append(f"Fonts identified by glyph-shape matching against {len(faces)} faces "
                 f"({sum(f.source == 'library' for f in faces)} from the ReelForge font library). Fonts that are "
                 "not free (e.g. Instagram's own, Proxima Nova) are replaced by the closest free face; "
                 "alternatives are listed per layer.")
    notes.append("Animation keyframes: position/scale/rotation/opacity measured on every frame and simplified to "
                 f"within {TOL_POS:g} px / {TOL_SCALE:g}% / {TOL_ROT:g} deg / {TOL_OPACITY:g}% of the measured "
                 "curve. Fades are fitted from pixel colours where text and background are still; elsewhere opacity is "
                 "estimated from glyph coverage (approximate).")
    return TextStyleResult(layers=layers, fonts_considered=len(faces), notes=notes)
