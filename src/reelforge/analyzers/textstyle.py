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
from typing import Optional, Sequence

import numpy as np

from .. import fontindex, fontlib
from ..frames import grab_frames, iter_frames
from ..models import FontGuess, OCRResult, ProbeResult, TextEvent, TextKey, TextLayer, TextStyleResult
from . import Progress, report
from . import fontmatch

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

HINT_BONUS = 0.2  # fill colour: weight of the OCR's own colour estimate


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


def _popular_faces() -> np.ndarray:
    """Index faces used to pick the fill colour quickly: the most used families plus common system fonts."""
    idx = fontindex.ensure_index()
    return np.array([f.rank <= 150 or f.source in ("library", "custom") or f.family in fontlib.SYSTEM_FAMILIES
                     for f in idx.faces], bool)


def fill_and_stroke(crop: np.ndarray, text: str, line_h: float, hint: Optional[np.ndarray] = None,
                    with_score: bool = False):
    """Pick the text's fill colour (and outline colour) from the colours present around the OCR box.

    Candidates are k-means colour centres (+ the OCR's colour). Each candidate's glyph-sized components must look
    like letters (about one component per character, not a flat area, not enclosing everything). Among those, the
    fill is the colour whose shape a real font explains best (coarse font fit over the most used faces): a dark
    T-shirt or a bright sky behind the text forms blobs, not letters. An outline is a ring of one other colour
    hugging the glyphs, whose colour does not simply continue further out (that would be background).

    Returns (fill, outline or None), plus the winning shape score when `with_score`."""
    import cv2

    px = crop.reshape(-1, 3).astype(np.float32)
    if len(px) > 40000:
        px = px[np.random.default_rng(0).choice(len(px), 40000, replace=False)]
    k = 8
    # deterministic start (luminance octiles): k-means++ seeding differs between runs, and a slightly different
    # fill colour changes the glyph mask and so the font that fits best
    lum = px @ np.array([0.299, 0.587, 0.114], np.float32)
    labels0 = np.minimum(k - 1, (np.argsort(np.argsort(lum, kind="stable"), kind="stable") * k) // len(px))
    _c, _l, centers = cv2.kmeans(px, k, labels0.astype(np.int32).reshape(-1, 1),
                                 (cv2.TERM_CRITERIA_EPS + cv2.TERM_CRITERIA_MAX_ITER, 30, 0.5), 1,
                                 cv2.KMEANS_USE_INITIAL_LABELS)
    cands = [c for c in centers]
    if hint is not None:
        cands.append(hint.astype(np.float32))
    nchar = max(1, sum(ch.isalnum() for ch in text))
    nl = text.count(chr(10)) + 1
    raws = [glyph_mask(crop, c, line_h, 55) for c in cands]
    masks = [_glyph_sized(_main_cluster(r, line_h, nl), line_h) for r in raws]

    def ring_colour(mi: np.ndarray, ci: np.ndarray) -> Optional[np.ndarray]:
        m8 = mi.astype(np.uint8)
        for a, b in ((1, 2), (2, 3)):  # skip the antialiased edge: look 1-2 or 2-3 px outside the glyphs
            outer = (cv2.dilate(m8, np.ones((2 * b + 1,) * 2, np.uint8)).astype(bool)
                     & ~cv2.dilate(m8, np.ones((2 * a - 1,) * 2, np.uint8)).astype(bool))
            ring = crop[outer].astype(np.float32)
            if len(ring) < 15:
                continue
            rc = np.median(ring, axis=0)
            if np.linalg.norm(rc - ci) < 60:
                continue
            if float(np.mean(np.linalg.norm(ring - rc, axis=1) < 60)) < 0.7:
                continue
            # an outline surrounds the letters on every side; a drop shadow (soft or hard) lies on one side only:
            # the ring above / left of the letters must match as well as the ring below / right
            sides = []
            for dy, dx in ((b, 0), (-b, 0), (0, b), (0, -b)):  # ring pixels with a glyph that far below/above/...
                side = outer & np.roll(np.roll(mi, -dy, axis=0), -dx, axis=1)
                if side.sum() >= 8:
                    sides.append(float(np.mean(np.linalg.norm(crop[side].astype(np.float32) - rc, axis=1) < 60)))
            if sides and min(sides) < 0.6:
                continue
            # further out, the colour must change somewhere (else the "outline" is just the background)
            g = max(3, int(0.25 * line_h))
            beyond = (cv2.dilate(m8, np.ones((2 * (b + g) + 1,) * 2, np.uint8)).astype(bool)
                      & ~cv2.dilate(m8, np.ones((2 * (b + 2) + 1,) * 2, np.uint8)).astype(bool))
            far = crop[beyond].astype(np.float32)
            if len(far) > 20 and np.mean(np.linalg.norm(far - rc, axis=1) < 50) > 0.75:
                continue
            return rc
        return None

    plaus = []
    for i, mi in enumerate(masks):
        if mi.sum() < 15:
            continue
        n_i = cv2.connectedComponents(mi.astype(np.uint8))[0] - 1
        cover = mi.mean()
        nwords = max(1, len(text.split()))  # tightly spaced letters touch: as few as one blob per word
        if not nwords * 0.5 <= n_i <= 3.0 * nchar or not 0.005 < cover < 0.6:
            continue
        if _hole_ratio(mi) > 0.9:  # an outline encloses the letters; letters only enclose small counters
            continue
        edge = np.concatenate([mi[0], mi[-1], mi[:, 0], mi[:, -1]])
        if edge.mean() > 0.3:  # it runs out of the box on all sides: the background between the letters
            continue
        plaus.append(i)
    if not plaus:
        scores = []
        for c, m in zip(cands, masks):
            n_c = cv2.connectedComponents(m.astype(np.uint8))[0] - 1
            cover = m.mean()
            scores.append(-abs(n_c - nchar) / nchar - (2.0 if cover < 0.02 or cover > 0.6 else 0.0))
        i = int(np.argmax(scores))
        f = np.median(crop[masks[i]].astype(np.float32), axis=0) if masks[i].sum() else cands[i]
        return (f, None, -1.0) if with_score else (f, None)
    idx = fontindex.ensure_index()
    allowed = _popular_faces()
    line_texts = [t for t in text.split(chr(10)) if t.strip()] or [text]

    def shape_score(cov: np.ndarray, t: str) -> float:
        c, _b = fontmatch.ink_crop(cov)
        if c.size == 0:
            return 0.0
        return max((r[0][0] for sp in dict.fromkeys([t, t.upper()])
                    if (r := fontmatch.coarse_rank(idx, [(sp, c)], allowed))), default=0.0)

    best = None  # (score, i, ring colour)
    for i in plaus:
        mi = fontmatch.attach_marks(raws[i], masks[i], line_h)
        rc = ring_colour(masks[i], cands[i])
        fill = np.median(crop[masks[i]].astype(np.float32), axis=0)
        cov = fontmatch.coverage(crop, mi, fill, line_h, backdrop=rc)
        boxes = _lines(mi, len(line_texts), line_h) if len(line_texts) > 1 else []
        if len(boxes) == len(line_texts):  # each line against its own text (lines may use different fonts)
            per = [(shape_score(cov[max(0, b[1] - 2):b[3] + 2, max(0, b[0] - 2):b[2] + 2], t), b[2] - b[0])
                   for t, b in zip(line_texts, boxes)]
            sc = sum(a * w for a, w in per) / max(1, sum(w for _a, w in per))
        else:
            sc = shape_score(cov, " ".join(line_texts))
        if hint is not None and np.linalg.norm(fill - hint) < 60:
            # the OCR's colour (Otsu split, the class touching the box border is background) is a good
            # polarity cue: the font fit must clearly beat it (overlapping script lines fit no font well)
            sc += HINT_BONUS
        log.debug("fill candidate %s (ring %s): coarse font fit %.3f", rgb_to_hex(fill),
                  rgb_to_hex(rc) if rc is not None else None, sc)
        if best is None or sc > best[0]:
            best = (sc, i, rc, fill)
    if best is None:
        f = np.median(crop[masks[plaus[0]]].astype(np.float32), axis=0)
        return (f, None, -1.0) if with_score else (f, None)
    sc, _i, rc, fill = best
    return (fill, rc, sc) if with_score else (fill, rc)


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
    other: set = field(default_factory=set)  # frames where a different text stood in this text's place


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


def _verify_shapes(tr: _Track, rest_f: int, window: Optional[tuple[int, int]] = None) -> None:
    """Drop frames whose glyph mask does not look like the reference text (scaled): background of the same
    colour merged with or replaced the text there, or - outside the OCR's own time `window` - the next caption
    word took its place (same colour, same spot). Frames clipped by the frame edge are kept."""
    import cv2

    ref = tr.masks.get(rest_f)
    if ref is None or ref.size == 0:
        return
    for f in list(tr.obs):
        m = tr.masks.get(f)
        if m is None or m.size == 0:
            continue
        outside = window is not None and not window[0] <= f <= window[1]
        if any(_touches_edge(tr.obs[f], tr.W, tr.H)):  # sliding in / out: only part of it is visible
            continue
        h, w = m.shape
        if h < 4 or w < 4:
            del tr.obs[f]
            continue
        rr = cv2.resize(ref.astype(np.uint8) * 255, (w, h), interpolation=cv2.INTER_AREA) > 127
        inter = np.logical_and(rr, m).sum()
        union = np.logical_or(rr, m).sum()
        ar = (w / h) / (ref.shape[1] / ref.shape[0])
        lo_iou, lo_ar = (0.6, 0.85) if outside else (0.35, 0.75)
        if union == 0 or inter / union < lo_iou or not lo_ar < ar < 1 / lo_ar:
            del tr.obs[f]
            if outside:
                tr.other.add(f)


def _anchor_frame(tr: _Track, fps: float) -> Optional[int]:
    """The observed frame inside the OCR's time window whose mask is most typical of that window (the word
    the OCR read), used to cut the track where a different word appears."""
    a, b = int(round(tr.ev.start * fps)), int(round(tr.ev.end * fps)) - 1
    fs = [f for f in sorted(tr.obs) if a <= f <= b and f in tr.masks and tr.masks[f].size]
    if not fs:
        return None
    # frames whose ink height agrees with the OCR's line height (same-colour background merged with the text
    # makes it taller), then the most common ink width among them (the rest state of the word the OCR read)
    exp_h = tr.ev.bbox.h * tr.H
    ok = [f for f in fs if 0.7 * exp_h <= tr.masks[f].shape[0] <= 1.35 * exp_h] or fs
    med = np.median([tr.masks[f].shape[1] for f in ok])
    return min(ok, key=lambda f: (abs(tr.masks[f].shape[1] - med), abs(f - (a + b) / 2)))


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
    if n_lines > 1 and len(bands) < n_lines and rows.any():
        # a swash or script letter reaches into the next line: split at the emptiest rows instead
        prof = np.convolve(mask.sum(axis=1).astype(float), np.ones(3) / 3, "same")
        ys = np.nonzero(rows)[0]
        top, bot = int(ys[0]), int(ys[-1]) + 1
        cuts: list[int] = []
        sep = max(2, int(0.5 * line_h))
        for y in np.argsort(prof[top:bot], kind="stable") + top:
            if len(cuts) == n_lines - 1:
                break
            if y - top >= sep and bot - y >= sep and all(abs(y - c) >= sep for c in cuts):
                cuts.append(int(y))
        if len(cuts) == n_lines - 1:
            edges = [top, *sorted(cuts), bot]
            bands = [(edges[i], edges[i + 1]) for i in range(n_lines)]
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


# ----------------------------------------------------------------------------- per event

def _guess(fit: fontmatch.FontFit) -> FontGuess:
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


@dataclass
class _Meas:
    """A text's measurement on its rest frame(s), before the font is decided."""
    crop: np.ndarray
    mask: np.ndarray
    fill: np.ndarray
    texts: list[str]
    lines: list  # (spellings, coverage, weights, ink box in crop) per line
    i_long: int

    @property
    def width(self) -> int:
        return int(self.lines[self.i_long][1].shape[1])

    def match_lines(self):
        return [(sp, c, w) for sp, c, w, _b in self.lines]

    def context(self):
        return self.crop, self.fill, self.lines[self.i_long][3][:2]

    def line(self, k: int) -> "_Meas":
        """Line k alone (its own layer when the lines of a block use different fonts)."""
        x0, y0, x1, y1 = self.lines[k][3]
        m = np.zeros_like(self.mask)
        m[y0:y1, x0:x1] = self.mask[y0:y1, x0:x1]
        return _Meas(self.crop, m, self.fill, [self.texts[k]], [self.lines[k]], 0)


def build_layer(tr: _Track, rest_f: int, frame: np.ndarray, faces, fps: float, W: int, H: int,
                more: Sequence[np.ndarray] = (), speech: Sequence[str] = ()) -> Optional[TextLayer]:
    """Measure, identify the font on its own (no caption-track context) and build the layer."""
    meas = measure_layer(tr, rest_f, frame, more, speech)
    if meas is None:
        return None
    fits = fontmatch.match(meas.match_lines(), faces=faces, context=meas.context())
    return finish_layer(tr, rest_f, meas, fits, fps, W, H) if fits else None


def measure_layer(tr: _Track, rest_f: int, frame: np.ndarray, more: Sequence[np.ndarray] = (),
                  speech: Sequence[str] = ()) -> Optional[_Meas]:
    """`more`: other frames of the rest state (their coverage is averaged with this one's: the background
    changes, the text does not). `speech`: transcript words around the text's time (spelling candidates)."""
    import cv2

    ev = tr.ev
    r = tr.region
    crop = frame[r.y0:r.y1, r.x0:r.x1]
    ob = tr.obs[rest_f]
    win = np.zeros(crop.shape[:2], bool)
    g = 0.15 * tr.line_h + 2
    win[max(0, int(ob[1] - g - r.y0)):max(0, int(ob[3] + g - r.y0)),
        max(0, int(ob[0] - g - r.x0)):max(0, int(ob[2] + g - r.x0))] = True
    b = ev.bbox
    if ev.kind == "caption":
        # the OCR read this text's box at rest (for moving text: the union of its boxes): same-coloured
        # background next to the letters (sky, paper, a lit keyboard) is outside it
        p_ = 0.3 * tr.line_h
        ocr_win = np.zeros_like(win)
        ocr_win[max(0, int(b.y * tr.H - p_ - r.y0)):max(0, int((b.y + b.h) * tr.H + p_ - r.y0)),
                max(0, int(b.x * tr.W - p_ - r.x0)):max(0, int((b.x + b.w) * tr.W + p_ - r.x0))] = True
        win &= ocr_win

    def glyphs(fill_c, tol=COLOR_TOL):
        return _main_cluster(_glyph_sized(glyph_mask(crop, fill_c, tr.line_h, tol, stroke=tr.stroke) & win,
                                          tr.line_h), tr.line_h, tr.ev.lines)

    m0 = glyphs(tr.fill)
    if m0.sum() < 20:
        return None
    core = cv2.erode(m0.astype(np.uint8), np.ones((3, 3), np.uint8)).astype(bool)
    fill = np.median(crop[core if core.sum() > 20 else m0].astype(np.float32), axis=0)
    tol = float(np.clip(np.percentile(color_dist(crop[core if core.sum() > 20 else m0], fill), 98) + 25, 40, 90))
    mask = fontmatch.attach_marks(glyph_mask(crop, fill, tr.line_h, tol, stroke=tr.stroke) & win,
                                  glyphs(fill, tol), tr.line_h)
    texts = [t for t in ev.text.split("\n") if t.strip()] or [ev.text]
    lboxes = _lines(mask, len(texts), tr.line_h)
    if not lboxes:
        return None
    if len(lboxes) != len(texts):  # projection disagrees with OCR's line split: treat as one line
        texts = [" ".join(texts)]
        ys, xs = np.nonzero(mask)
        lboxes = [(int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1)]
    # soft coverage, averaged over the rest frames (same text, changing background)
    cov, wgt = fontmatch.coverage(crop, mask, fill, tr.line_h, backdrop=tr.stroke, with_weight=True)
    n_avg = 1
    for fr2 in more:
        c2 = fr2[r.y0:r.y1, r.x0:r.x1]
        if c2.shape != crop.shape:
            continue
        m2 = fontmatch.attach_marks(glyph_mask(c2, fill, tr.line_h, tol, stroke=tr.stroke) & win,
                                    _main_cluster(_glyph_sized(glyph_mask(c2, fill, tr.line_h, tol, stroke=tr.stroke)
                                                               & win, tr.line_h), tr.line_h, tr.ev.lines), tr.line_h)
        inter, union = np.logical_and(m2, mask).sum(), np.logical_or(m2, mask).sum()
        if union == 0 or inter / union < 0.8:  # moved or occluded in that frame
            continue
        cv2_, w2 = fontmatch.coverage(c2, m2, fill, tr.line_h, backdrop=tr.stroke, with_weight=True)
        cov, wgt, n_avg = cov + cv2_, wgt + w2, n_avg + 1
    cov, wgt = cov / n_avg, wgt / n_avg
    lines = []  # (spellings, coverage, weights, ink box in crop)
    for t, b in zip(texts, lboxes):
        g2 = 2
        y0b, y1b = max(0, b[1] - g2), min(cov.shape[0], b[3] + g2)
        x0b, x1b = max(0, b[0] - g2), min(cov.shape[1], b[2] + g2)
        c_l, (ix0, iy0, ix1, iy1) = fontmatch.ink_crop(cov[y0b:y1b, x0b:x1b])
        if c_l.size == 0:
            return None
        box = (x0b + ix0, y0b + iy0, x0b + ix1, y0b + iy1)
        lines.append((fontmatch.spelling_candidates(t, speech), c_l, wgt[box[1]:box[3], box[0]:box[2]], box))
    i_long = int(np.argmax([ln[1].shape[1] for ln in lines]))
    return _Meas(crop, mask, fill, texts, lines, i_long)


def finish_layer(tr: _Track, rest_f: int, meas: _Meas, fits: list, fps: float, W: int, H: int,
                 note: str = "", part: Optional[int] = None) -> Optional[TextLayer]:
    """Position, style and animation of a measured text, drawn in fits[0]. `part`: meas is that line of the
    tracked block alone (its per-frame boxes follow the block's motion)."""
    import cv2

    ev, r = tr.ev, tr.region
    crop, mask, fill, lines, i_long = meas.crop, meas.mask, meas.fill, meas.lines, meas.i_long
    texts = list(meas.texts)
    best = fits[0]
    chosen = []
    for j, (sp, c, w, _b) in enumerate(lines):  # every line's spelling, at the chosen face / size
        if j == i_long or len(sp) == 1:
            chosen.append(best.text if j == i_long else sp[0])
            continue
        f = max((fontmatch.fine_fit(best.face, s2, c, best.size, best.tracking_px, wgt=w) for s2 in dict.fromkeys(sp)),
                key=lambda x: x.score)
        chosen.append(f.text)
    texts = chosen
    lboxes = [ln[3] for ln in lines]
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
                    dt = abs(keys[b].t - keys[a].t) * keys[a].opacity / (keys[b].opacity - keys[a].opacity)
                    dt = min(dt, 0.25)
                    t0 = max(0.0, keys[a].t - dt) if at_start else keys[a].t + dt
                    k0 = keys[a].model_copy(update={"t": round(float(t0), 4), "opacity": 0.0})
                    keys = [k0, *keys] if at_start else [*keys, k0]
    widths = np.array([tr.obs[f][2] - tr.obs[f][0] for f in fs])
    notes = [note] if note else []
    widths = widths[~clipped] if (~clipped).any() else widths
    if np.ptp(hh) < 0.03 * h_rest and widths.min() < 0.8 * widths.max():
        animation = "reveal" if animation == "static" else animation + "+reveal"
        notes.append("Text is revealed progressively (typewriter / word-by-word); the layer shows the full text.")

    def box_at(f: int):
        x0, y0, x1, y1 = tr.obs[f][:4]
        if part is None:
            return x0, y0, x1, y1
        # this line's place inside the block, carried along with the block's box
        sx = (x1 - x0) / max(1e-6, rest[2] - rest[0])
        sy = (y1 - y0) / max(1e-6, rest[3] - rest[1])
        lx0, ly0, lx1, ly1 = (r.x0 + allbox[0], r.y0 + allbox[1], r.x0 + allbox[2], r.y0 + allbox[3])
        return (x0 + (lx0 - rest[0]) * sx, y0 + (ly0 - rest[1]) * sy, x0 + (lx1 - rest[0]) * sx,
                y0 + (ly1 - rest[1]) * sy)

    frames = [[int(f), *(round(v, 5) for v in (lambda b_: (b_[0] / W, b_[1] / H, b_[2] / W, b_[3] / H))(box_at(f)))]
              for f in fs]
    second = next((f for f in fits[1:] if f.face.family != best.face.family), None)
    margin = best.score - (second.score if second else 0.0)
    font_conf = float(np.clip(best.score * (0.7 + min(margin, 0.15) * 2), 0, 1))
    if best.face.source == "system" and best.face.family not in ("Arial", "Impact"):
        notes.append(f"Matched a system font ({best.face.family}); on another computer it may be missing.")
    return TextLayer(
        event_id=ev.id, part=part, kind=ev.kind, text="\n".join(texts),
        start=round(min(ev.start, fs[0] / fps, keys[0].t if keys else 1e9), 4),
        end=round(max(ev.end, (fs[-1] + 1) / fps, keys[-1].t if keys else 0), 4), font=_guess(best),
        alternatives=[_guess(f) for f in fits[1:4]], size=round(best.size, 2),
        tracking=round(1000 * best.tracking_px / best.size, 1), line_gap=round(line_gap, 2), align=align,  # type: ignore
        caps=False, fill=rgb_to_hex(fill), stroke=stroke, stroke_width=round(sw, 1),
        shadow=shadow["color"] if shadow else None, shadow_distance=shadow["distance"] if shadow else 0.0,
        shadow_angle=shadow["angle"] if shadow else 135.0, shadow_opacity=shadow["opacity"] if shadow else 0.0,
        shadow_blur=shadow["blur"] if shadow else 0.0, background=bg["color"] if bg else None,
        background_opacity=bg["opacity"] if bg else 100.0, background_padding=bg["padding"] if bg else 0.0,
        background_radius=bg["radius"] if bg else 0.0, position=(round(float(px), 2), round(float(py), 2)),
        keys=keys, animation=animation, frames=frames, font_confidence=round(font_conf, 3),
        confidence=round(float(np.clip(ev.confidence * (0.5 + 0.5 * font_conf), 0, 1)), 3), notes=notes)


PLACED_SCORE = 0.5  # the score a placed (not measured) caption carries: enough to be rebuilt, no more


def _ink(path: str, text: str) -> tuple[float, float, float]:
    """(width, height, offset of the ink's centre above the baseline) at an em of 1."""
    x0, y0, x1, y1 = fontmatch._pil_font(path, 200).getbbox(text, anchor="ls")
    return (x1 - x0) / 200, (y1 - y0) / 200, -(y0 + y1) / 400


def _place_unmeasured(layers: list[TextLayer], events: Sequence[TextEvent], idx, fps: float, W: int,
                      H: int) -> list[TextLayer]:
    """A caption that was read but whose letters cannot be measured (see-through, behind a hand) is rebuilt in the
    reel's main caption font, sized and placed on the box it was read in. One whose shape that font cannot take (a
    script word) is left in the picture."""
    by_ev = {e.id: e for e in events}
    good = [L for L in layers if L.kind == "caption" and L.part is None and L.font.score >= 0.6 and L.event_id in by_ev
            and by_ev[L.event_id].lines == 1 and chr(10) not in L.text and L.font.path]
    paths = [L.font.path for L in good]
    if len(good) < 2:
        return layers
    main = max(set(paths), key=paths.count)
    good = [L for L in good if L.font.path == main]
    if len(good) < 2:
        return layers

    def box(e: TextEvent) -> tuple[float, float]:
        return e.bbox.w * W, e.bbox.h * H

    # how much larger than the ink OCR draws its boxes in this reel
    kw, kh = [], []
    for L in good:
        iw, ih, _c = _ink(main, L.text)
        iw += L.tracking / 1000 * (len(L.text) - 1)
        bw, bh = box(by_ev[L.event_id])
        kw.append(bw / (iw * L.size))
        kh.append(bh / (ih * L.size))
    cw, ch = (float(np.clip(np.median(k), 0.95, 1.3)) for k in (kw, kh))
    tpl = sorted(good, key=lambda L: L.size)[len(good) // 2]
    usual = float(np.median([box(by_ev[L.event_id])[1] for L in good]))
    # text blended with the picture changes colour from word to word
    varied = np.mean([np.linalg.norm(hex_to_rgb(L.fill) - hex_to_rgb(tpl.fill)) > 60 for L in good]) >= 0.3
    family = [f for f in idx.faces if f.family == tpl.font.family and ("Italic" in f.style) == ("Italic" in tpl.font.style)]
    bold = next((f for s_ in ("Black", "ExtraBold", "Bold") for f in family if f.style.replace(" Italic", "") == s_), None)

    def covers(L: TextLayer, ev: TextEvent) -> bool:
        """The layer draws about as wide a word as was read: a face fitted to two of five letters does not."""
        if L.part is not None or ev.lines != 1 or chr(10) in L.text or not L.font.path:
            return True
        w = (_ink(L.font.path, L.text)[0] + L.tracking / 1000 * (len(L.text) - 1)) * L.size * cw
        return 0.65 < w / max(1.0, box(ev)[0]) < 1.5

    out = list(layers)
    for ev in events:
        mine = [L for L in out if L.event_id == ev.id]
        if (ev.kind != "caption" or ev.lines != 1 or sum(c.isalpha() for c in ev.text) < 3
                or any(L.font.score >= PLACED_SCORE and covers(L, ev) for L in mine)):
            continue
        bw, bh = box(ev)
        if bh > 2.2 * usual and len(ev.text) <= 3:
            continue  # a huge word of two or three letters is usually a script flourish, and its shape cannot tell
        face = bold if bold is not None and bh > 1.3 * usual else None
        path = face.path if face else main
        iw, ih, c = _ink(path, ev.text)
        trk = tpl.tracking
        sw, sh = bw / cw / (iw + trk / 1000 * (len(ev.text) - 1)), bh / ch / ih
        if not 0.78 < sw / sh < 1.45:
            log.info("text %s %r: its shape does not suit %s (%.2f); left in the picture", ev.id, ev.text, tpl.font.family, sw / sh)
            continue
        size = float(np.sqrt(sw * sh))
        usual_style = abs(size / tpl.size - 1) < 0.25
        size = tpl.size if usual_style else size
        b = ev.bbox
        f0 = int(round(ev.start * fps))
        font = tpl.font.model_copy(update={"score": PLACED_SCORE} if face is None else {
            "style": face.style, "path": face.path, "legacy_family": face.legacy_family,
            "legacy_style": face.legacy_style, "score": PLACED_SCORE})
        new = tpl.model_copy(deep=True, update={
            "event_id": ev.id, "part": None, "text": ev.text, "start": ev.start, "end": ev.end, "font": font,
            "alternatives": [], "size": round(size, 2), "tracking": trk, "line_gap": 0.0, "align": "center",
            # its own style's colour; a bigger word's, as measured (OCR's colour is often the background's)
            "fill": tpl.fill if usual_style and not varied else mine[0].fill if mine else ev.color,
            "position": (round((b.x + b.w / 2) * W, 2), round((b.y + b.h / 2) * H + c * size, 2)), "keys": [],
            "animation": "static", "font_confidence": 0.3, "confidence": round(max(0.36, 0.6 * ev.confidence), 3),
            "frames": [[f, round(b.x, 5), round(b.y, 5), round(b.x + b.w, 5), round(b.y + b.h, 5)]
                       for f in range(f0, max(f0 + 1, int(round(ev.end * fps))))],
            "notes": ["Read but not measurable (see-through or covered): set in the reel's main caption font, on the spot "
                      "where it was read. Check its font and size."]})
        out = [L for L in out if L.event_id != ev.id] + [new]
        log.info("text %s %r: placed in the reel's main font (%s %s, %.0fpx, %.2f)", ev.id, ev.text, font.family, font.style, size, sw / sh)
    return sorted(out, key=lambda L: (L.start, L.event_id))


def _drop_stray_boxes(layers: list[TextLayer]) -> None:
    """A box behind one or two captions of a reel full of them is a flash or a dark shirt, not a design."""
    caps = [L for L in layers if L.kind == "caption"]
    boxed = [L for L in caps if L.background]
    if len(caps) >= 6 and len(boxed) < 0.25 * len(caps):
        for L in boxed:
            L.background, L.background_padding, L.background_radius = None, 0.0, 0.0


def _vivid(colour: str) -> float:
    """How strong a colour is, 0 (grey) .. 1."""
    c = hex_to_rgb(colour)
    return float((c.max() - c.min()) / c.max()) if c.max() > 60 else 0.0


def _bright(colour: str) -> str:
    """A saturated text colour as designed: thin letters over a dark picture read darker than they are."""
    c = hex_to_rgb(colour)
    return rgb_to_hex(np.clip(c * 250.0 / max(1.0, float(c.max())), 0, 255))


def _glow_not_outline(layers: list[TextLayer]) -> None:
    """A dim, greyed version of a light text's own colour around it is a glow over the dark picture, not an outline."""
    glows: dict[str, float] = {}

    def glow(L: TextLayer, k: float) -> None:
        L.shadow, L.shadow_distance, L.shadow_angle = L.fill, 0.0, 135.0
        L.shadow_opacity, L.shadow_blur = round(100 * min(0.8, k + 0.15), 1), round(1.5 * L.stroke_width, 1)
        L.stroke, L.stroke_width = None, 0.0
        L.notes.append("Soft glow in the text's own colour.")

    for L in layers:
        if not L.stroke or L.shadow:
            continue
        f, o = hex_to_rgb(L.fill), hex_to_rgb(L.stroke)
        k = float(o.max() / max(1.0, f.max()))
        if f.max() > 200 and 0.2 < k < 0.75 and np.abs(o - f * k).max() < 28:
            glows[L.stroke] = k
            glow(L, k)
    for L in layers:  # a word in another colour that took its style from glowing ones
        if L.stroke in glows and not L.shadow:
            glow(L, glows[L.stroke])


FADE_SLACK = 0.3  # seconds a caption may fade beyond the time it could be read


def _one_hump(v: list[float], tol: float = 8.0) -> bool:
    """A believable opacity curve: rises to (nearly) full once, then falls."""
    top = int(np.argmax(v))
    return (max(v) >= 90 and all(b >= a - tol for a, b in zip(v[:top], v[1:top + 1]))
            and all(b <= a + tol for a, b in zip(v[top:], v[top + 1:])))


def _tidy_timing(layers: list[TextLayer], events: Sequence[TextEvent], fps: float) -> None:
    """Hold each caption to the time it was read on screen: plus a short fade, and never into the caption that takes
    its place. Keyframes outside that time, and opacity curves that flicker (the next word measured as this one
    fading), are dropped."""
    by_id = {e.id: e for e in events}
    caps = [e for e in events if e.kind == "caption"]
    for t in layers:
        ev = by_id.get(t.event_id)
        if ev is None or ev.kind != "caption":
            continue
        a, b = max(t.start, ev.start - FADE_SLACK), min(t.end, ev.end + FADE_SLACK)
        for o in caps:
            lh = min(o.bbox.h / max(o.lines, 1), ev.bbox.h / max(ev.lines, 1))
            if (o.id == ev.id or o.bbox.iou(ev.bbox) < 0.1  # the line below touches this one but does not replace it
                    or abs((o.bbox.y + o.bbox.h / 2) - (ev.bbox.y + ev.bbox.h / 2)) > 0.6 * lh):
                continue
            if o.start >= ev.start + 1.5 / fps:
                b = min(b, max(ev.start + 2 / fps, o.start))
            elif o.start < ev.start - 1.5 / fps:
                a = max(a, min(ev.start, o.end))
        if b - a < 1 / fps:
            a, b = ev.start, max(ev.end, ev.start + 1 / fps)
        t.start, t.end = round(a, 4), round(b, 4)
        keys = sorted((k for k in t.keys if a - 1e-6 <= k.t <= b + 1e-6), key=lambda k: k.t)
        if keys and not _one_hump([k.opacity for k in keys]):
            keys = [k.model_copy(update={"opacity": 100.0}) for k in keys]
            t.animation = "+".join(x for x in t.animation.split("+") if x != "fade") or "static"
        if len(keys) < 2:
            keys = []
            t.animation = "reveal" if "reveal" in t.animation else "static"
        t.keys = keys


# ----------------------------------------------------------------------------- main

def _fade_frames(tr: _Track, fps: float) -> list[int]:
    """Frames whose opacity is fitted from pixels: the window edges where the colour mask lost the faint text,
    plus the first / last second of detected frames (partly transparent text still passes the colour test)."""
    if not tr.obs:
        return []
    first, last, n = min(tr.obs), max(tr.obs), int(round(fps))
    # never past a frame where another text stood in its place (the next caption word is not a fade)
    lo = max([f for f in tr.other if f < first], default=tr.f0 - 1) + 1
    hi = min([f for f in tr.other if f > last], default=tr.f1 + 1) - 1
    fs = set(range(lo, min(first + n, last + 1))) | set(range(max(last - n + 1, first), hi + 1))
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


SPLIT_BELOW = 0.72  # a block drawn this well in one font is not split
SPLIT_GAIN = 0.12  # a line's own font must draw it this much better than the block's font


def _split_by_font(meas: _Meas, fits: list, faces, track_face, idx) -> Optional[list]:
    """[(line measurement, fits)] when the lines of a multi-line text are clearly drawn in different fonts (a
    sans line + a script line), else None. Each line is matched on its own and compared with the block's font
    drawing that line; the caption track's font is kept for a line it draws about as well."""
    if len(meas.lines) < 2 or not fits or fits[0].score >= SPLIT_BELOW:
        return None
    parts, gains, better = [], [], []
    for k in range(len(meas.lines)):
        sub = meas.line(k)
        own = fontmatch.match(sub.match_lines(), faces=faces, context=sub.context())
        if track_face is not None:
            tf = fontmatch.best_spelling_fit(track_face, sub.match_lines(), precise=True, idx=idx)
            if tf is not None and (not own or tf.score >= own[0].score - 0.05):
                own = [tf, *[f for f in own if f.face != track_face]]
        if not own:
            return None
        block = fontmatch.best_spelling_fit(fits[0].face, sub.match_lines(), precise=True, idx=idx)
        b_sc = block.score if block else 0.0
        gains.append(own[0].score - b_sc)
        # thin script strokes score low in absolute terms: a line drawn far better in relative terms counts too
        better.append(own[0].score - b_sc >= SPLIT_GAIN
                      or (own[0].score - b_sc >= 0.07 and own[0].score >= 1.4 * max(b_sc, 1e-3)))
        parts.append((sub, own))
    log.debug("split check: %s", [(p_[0].texts[0], p_[1][0].face.family, round(p_[1][0].score, 3), round(g_, 3))
                                  for p_, g_ in zip(parts, gains)])
    if len({p_[1][0].face.family for p_ in parts}) < 2 or not any(better):
        return None
    return parts


def _speech_match(text: str, words: Sequence[str]) -> Optional[str]:
    """The transcript's version of an on-screen caption (cased like it), when the OCR reading matches a run of the
    spoken words closely; None when it is not something that was said (a sign, a logo in the scene)."""
    import difflib

    key = "".join(c for c in text.lower() if c.isalnum())
    if not key:
        return None
    best, best_r = None, 0.0
    for i in range(len(words)):
        for j in range(i + 1, min(len(words), i + 4) + 1):
            run = " ".join(w.strip(" .,!?;:") for w in words[i:j]).strip()
            k2 = "".join(c for c in run.lower() if c.isalnum())
            r = difflib.SequenceMatcher(None, key, k2).ratio() if k2 else 0.0
            if r > best_r:
                best, best_r = run, r
    if best is None or best_r < 0.75:
        return None
    if best_r == 1.0 and (" " in text or len(best.split()) == 1):
        return text  # same letters: keep what is on screen (its punctuation, apostrophes, case)
    return best.upper() if text.isupper() else (best[:1].upper() + best[1:]) if text[:1].isupper() else best.lower()


def _infer_from_tracks(layers: list[TextLayer], events: list[TextEvent], groups: list[list[str]],
                       track_face: dict, transcript, fps: float, W: int, H: int) -> list[TextLayer]:
    """Caption-track words that could not be measured (no layer, or a font fit too poor to use) get the style of
    the nearest well-measured word of their track, placed on their OCR box: same font, size, colours, alignment.
    Only words that were spoken (transcript) and sit in the track's band at the track's size: in-scene text
    (signs, screens) is left alone."""
    by_ev = {e.id: e for e in events}
    out = list(layers)
    for gi, ids in enumerate(groups):
        face = track_face.get(gi)
        if face is None:
            continue
        good = [L for L in out if L.event_id in ids and L.part is None and L.font.path == face.path
                and L.font.score >= 0.6]
        if len(good) < 2:
            continue
        boxes = [by_ev[L.event_id].bbox for L in good if L.event_id in by_ev]
        h_med = float(np.median([b.h for b in boxes]))
        y0, y1 = min(b.y for b in boxes) - 0.5 * h_med, max(b.y + b.h for b in boxes) + 0.5 * h_med
        cx_med = float(np.median([b.x + b.w / 2 for b in boxes]))
        cy_med = float(np.median([b.y + b.h / 2 for b in boxes]))
        base = float(np.median([L.position[1] for L in good]))  # words shown one at a time share a baseline
        home = [e for e in events if e.kind == "caption" and abs(e.bbox.x + e.bbox.w / 2 - cx_med) < 0.05
                and abs(e.bbox.y + e.bbox.h / 2 - cy_med) < 0.05]
        off = [e for e in home if np.linalg.norm(hex_to_rgb(e.color) - hex_to_rgb(good[0].fill)) > 60]
        blended = len(off) >= 0.4 * max(1, len(home))  # text blended with the picture has no one colour
        have = {L.event_id: L for L in out}
        for ev in events:
            if ev.kind != "caption":
                continue
            old = have.get(ev.id)
            if old is not None and (old.font.score >= 0.6 or old.part is not None):
                continue
            b = ev.bbox
            if not (y0 <= b.y + b.h / 2 <= y1 and 0.6 * h_med <= b.h / max(ev.lines, 1) <= 1.6 * h_med):
                continue
            if any(o.id != ev.id and o.start < ev.end - 0.02 and ev.start < o.end - 0.02 and abs(o.bbox.x - b.x) < 0.5 * b.w
                   for o in (by_ev[L.event_id] for L in good if L.event_id in by_ev)):
                continue  # a measured word is already there at that time
            text = _speech_match(ev.text.replace(chr(10), " "), _speech_words(transcript, ev.start, ev.end))
            at_home = abs(b.x + b.w / 2 - cx_med) < 0.05 and abs(b.y + b.h / 2 - cy_med) < 0.05
            if old is not None and old.font.score >= 0.45 and not at_home:
                continue
            if text is None and not at_home:
                continue
            text = ev.text
            # a word of the usual size: one caught mid-pop would pass on its size
            sz = float(np.median([L.size for L in good]))
            usual = [L for L in good if abs(L.size / sz - 1) < 0.12] or good
            tpl = min(usual, key=lambda L: min(abs(L.start - ev.end), abs(ev.start - L.end)))
            tb = by_ev[tpl.event_id].bbox
            ax = {"left": 0.0, "center": 0.5, "right": 1.0}[tpl.align]
            # the template's alignment point relative to its OCR box, carried over to this word's OCR box
            px = tpl.position[0] + ((b.x + ax * b.w) - (tb.x + ax * tb.w)) * W
            py = tpl.position[1] + ((b.y + b.h) - (tb.y + tb.h)) * H
            f0, f1 = int(round(ev.start * fps)), max(int(round(ev.start * fps)), int(round(ev.end * fps)) - 1)
            frames = [[f, round(b.x, 5), round(b.y, 5), round(b.x + b.w, 5), round(b.y + b.h, 5)]
                      for f in range(f0, f1 + 1)]
            # a word set smaller / larger than its neighbours: its OCR box height says by how much
            k = float(np.clip((b.h / max(ev.lines, 1)) / max(1e-6, tb.h / max(by_ev[tpl.event_id].lines, 1)), 0.7, 1.3))
            k = 1.0 if abs(k - 1) < 0.08 else k
            if at_home and ev.lines == 1 and abs(py - base) < 0.35 * tpl.size:
                py, k = base, 1.0
            new = tpl.model_copy(deep=True, update={
                "fill": (ev.color if blended else _bright(ev.color) if _vivid(ev.color) > _vivid(tpl.fill) + 0.4 else tpl.fill),
                "size": round(tpl.size * k, 2), "line_gap": round(tpl.line_gap * k, 2),
                "event_id": ev.id, "part": None, "text": text, "start": round(ev.start, 4), "end": round(ev.end, 4),
                "position": (round(px, 2), round(py, 2)), "keys": [], "animation": "static", "frames": frames,
                "font_confidence": round(tpl.font_confidence * 0.7, 3),
                "confidence": round(min(ev.confidence, tpl.confidence) * 0.8, 3),
                "notes": [f"Too faint or too blended with the picture to measure: style taken from its caption track "
                          f"(like '{tpl.text}'), placed on the text the OCR found."]})
            out = [L for L in out if L.event_id != ev.id] + [new]
            have[ev.id] = new
            log.info("text %s %r: style inferred from caption track %d (%s)", ev.id, text, gi + 1, tpl.event_id)
    return sorted(out, key=lambda L: (L.start, L.event_id))


def _speech_words(transcript, t0: float, t1: float, pad: float = 0.35) -> list[str]:
    if transcript is None:
        return []
    return [w.text for seg in transcript.segments for w in seg.words
            if w.end >= t0 - pad and w.start <= t1 + pad]


def _caption_groups(meas: dict, by_id: dict) -> list[list[str]]:
    """Caption tracks: texts of kind caption with a similar fill colour, no conflicting outline colours and a
    similar size, joined transitively."""
    ids = [i for i in meas if by_id[i].ev.kind == "caption"]
    parent = {i: i for i in ids}

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    def size_of(i):  # x/cap height proxy: the measured ink height of the longest line
        return float(meas[i].lines[meas[i].i_long][1].shape[0])

    for a_ in range(len(ids)):
        for b_ in range(a_ + 1, len(ids)):
            i, j = ids[a_], ids[b_]
            ti, tj = by_id[i], by_id[j]
            if np.linalg.norm(meas[i].fill - meas[j].fill) > 60:
                continue
            # an outline seen on one word only is often the soft shadow over a dark background: outline
            # presence does not split a track (the track's majority decides it); two different outlines do
            if ti.stroke is not None and tj.stroke is not None and np.linalg.norm(ti.stroke - tj.stroke) > 80:
                continue
            r_ = size_of(i) / max(1.0, size_of(j))
            if not 0.55 <= r_ <= 1.8:
                continue
            parent[find(i)] = find(j)
    groups: dict[str, list[str]] = {}
    for i in ids:
        groups.setdefault(find(i), []).append(i)
    others = [[i] for i in meas if i not in parent]
    return sorted(groups.values(), key=len, reverse=True) + others


def _consolidate_styles(layers: list[TextLayer], group_of: dict[str, int]) -> None:
    by_group: dict[int, list[TextLayer]] = {}
    for L in layers:
        g = group_of.get(L.event_id)
        if g is not None and not any(n.startswith("This text uses a different font") for n in L.notes):
            by_group.setdefault(g, []).append(L)
    for members in by_group.values():
        if len(members) < 3:
            continue
        n = len(members)
        boxes = [L for L in members if L.background]
        if len(boxes) <= n / 2:
            for L in boxes:
                L.background, L.background_padding, L.background_radius = None, 0.0, 0.0
        shadows = [L for L in members if L.shadow]
        if len(shadows) <= n / 2:
            for L in shadows:
                L.shadow, L.shadow_distance, L.shadow_opacity, L.shadow_blur = None, 0.0, 0.0, 0.0
        else:
            ref = sorted(shadows, key=lambda L: L.shadow_distance)[len(shadows) // 2]
            for L in members:
                L.shadow, L.shadow_distance, L.shadow_angle = ref.shadow, ref.shadow_distance, ref.shadow_angle
                L.shadow_opacity, L.shadow_blur = ref.shadow_opacity, ref.shadow_blur
        strokes = [L for L in members if L.stroke]
        if len(strokes) <= n / 2:
            for L in strokes:
                L.stroke, L.stroke_width = None, 0.0
        else:
            w = float(np.median([L.stroke_width for L in strokes]))
            col = sorted(strokes, key=lambda L: L.stroke_width)[len(strokes) // 2].stroke
            for L in members:
                L.stroke, L.stroke_width = col, round(w * L.size / max(1e-6, np.median([m.size for m in members])), 1)


def analyze_text_styles(video: Path, probe: ProbeResult, ocr: OCRResult, progress: Progress = None,
                        faces: Optional[tuple[fontlib.FontFace, ...]] = None, transcript=None) -> TextStyleResult:
    """`faces`: restrict matching to these faces (default: every indexed face). `transcript`: speech with word
    timings; its words are tried as spellings of the on-screen text."""
    W, H, fps = probe.width, probe.height, probe.fps
    notes: list[str] = []
    report(progress, 0.01, "loading the font index")
    idx = fontindex.ensure_index()
    if not idx.faces:
        raise RuntimeError("No fonts to match against (run `reelforge fonts install`).")
    n_google = sum(f.source == "google" for f in idx.faces)
    if n_google == 0:
        notes.append("Google Fonts library not downloaded: only the reel font library and this computer's fonts "
                     "were tried (run `reelforge fonts install`).")
    events = merge_line_events([e for e in ocr.events if e.confidence >= MIN_EVENT_CONF], fps)
    if not events:
        return TextStyleResult(layers=[], fonts_considered=len(idx.faces), notes=["No on-screen text to rebuild."])

    # fill + outline colours inside the OCR box, read on 3 frames of the text's life; the frame where its shape
    # is clearest wins (on one frame a same-coloured notebook or sky may touch the letters)
    mids = {ev.id: int(round((ev.start + ev.end) / 2 * fps)) for ev in events}
    probes = {ev.id: sorted({min(probe.frame_count - 1, int((ev.start + q * (ev.end - ev.start)) * fps))
                             for q in (0.3, 0.5, 0.7)}) for ev in events}
    report(progress, 0.02, "reading text colours")
    init = grab_frames(video, W, H, sorted(set().union(*probes.values())))
    tracks: list[_Track] = []
    for ev in events:
        reg, line_h = _search_region(ev, W, H)
        ext = int(round(0.5 * fps))  # OCR samples at 2-5 fps and misses small / faint text: look around
        f0 = max(0, int(round(ev.start * fps)) - ext)
        f1 = min(probe.frame_count - 1, int(round(ev.end * fps)) - 1 + ext)
        fill, stroke, best_sc = hex_to_rgb(ev.color), None, -9.0
        b = ev.bbox
        pad = int(0.15 * line_h)
        for f in probes[ev.id]:
            fr = init.get(f)
            if fr is None:
                continue
            box = fr[max(0, int(b.y * H) - pad):min(H, int((b.y + b.h) * H) + pad),
                     max(0, int(b.x * W) - pad):min(W, int((b.x + b.w) * W) + pad)]
            if box.size:
                fl, st, sc = fill_and_stroke(box, ev.text, line_h, hint=hex_to_rgb(ev.color), with_score=True)
                if sc > best_sc:
                    fill, stroke, best_sc = fl, st, sc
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
        anchor = _anchor_frame(tr, fps)
        if anchor is not None:  # one-word-at-a-time captions: the next word is in the same place and colour
            n0 = sorted(tr.obs)
            _verify_shapes(tr, anchor, window=(int(round(tr.ev.start * fps)), int(round(tr.ev.end * fps)) - 1))
            _contiguous(tr, anchor, max_gap=int(fps))  # motion blur on a fast slide fails a few frames
            log.debug("track %s: anchor %d, frames %s-%s -> %s-%s (%d other)", tr.ev.id, anchor, n0[:1], n0[-1:],
                      min(tr.obs, default=None), max(tr.obs, default=None), len(tr.other))
        _reject_outliers(tr)
        rf = _rest_frames(tr)
        if rf:
            _verify_shapes(tr, rf[len(rf) // 2])
            _contiguous(tr, mids[tr.ev.id], max_gap=int(fps))
        tr.masks.clear()
    rest = {id(tr): _rest_frames(tr) for tr in tracks}
    want = {tr.ev.id: rest[id(tr)][len(rest[id(tr)]) // 2] for tr in tracks if rest[id(tr)]}
    # up to 4 more rest frames per text, spread over its rest run: coverage is averaged over them
    extra = {}
    for tr in tracks:
        rf = rest[id(tr)]
        if tr.ev.id in want and len(rf) > 1:
            pick = sorted({rf[int(i)] for i in np.linspace(0, len(rf) - 1, min(5, len(rf)))} - {want[tr.ev.id]})
            extra[tr.ev.id] = pick[:4]
    report(progress, 0.5, "measuring style on rest frames")
    frames = grab_frames(video, W, H, sorted(set(want.values()) | set().union(*extra.values()) if extra
                                            else set(want.values())))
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
    # 1. measure every text on its rest frames
    meas: dict[str, _Meas] = {}
    by_id = {tr.ev.id: tr for tr in tracks}
    for j, tr in enumerate(tracks):
        rf = want.get(tr.ev.id)
        if rf is None or rf not in frames:
            notes.append(f"{tr.ev.id} '{tr.ev.text[:30]}': text not found in the frames; left in the picture.")
            continue
        log.debug("text %s: fill %s, rest frame %d, more %s", tr.ev.id, rgb_to_hex(tr.fill), rf, extra.get(tr.ev.id))
        try:
            m = measure_layer(tr, rf, frames[rf], more=[frames[f] for f in extra.get(tr.ev.id, []) if f in frames],
                              speech=())  # analyzers.captions has settled the words
        except Exception as exc:  # one bad text must not lose the others
            log.warning("measuring text %s failed: %s", tr.ev.id, exc, exc_info=True)
            m = None
        if m is not None:
            meas[tr.ev.id] = m
        report(progress, 0.55 + 0.1 * (j + 1) / len(tracks), f"measured {j + 1}/{len(tracks)}")

    # 2. caption tracks: texts sharing fill colour, outline and size are one style -> one font, fitted jointly
    groups = _caption_groups(meas, by_id)
    fits_for: dict[str, list] = {}
    group_of: dict[str, int] = {}
    track_face: dict[int, fontlib.FontFace] = {}
    for gi, ids in enumerate(groups):
        for i in ids:
            group_of[i] = gi
        if len(ids) < 3:
            continue
        report(progress, 0.66 + 0.2 * gi / max(1, len(groups)),
               f"finding the font {len(ids)} captions share (style {gi + 1})")
        ranked = fontmatch.match_group([meas[i].match_lines() for i in ids], [meas[i].width for i in ids], faces)
        if not ranked:
            continue
        face, mean_sc = ranked[0]
        track_face[gi] = face
        alts = [f for f, _s in ranked[1:6]]
        log.info("caption track %d (%d texts): %s %s (mean fit %.3f; next %s)", gi + 1, len(ids), face.family,
                 face.style, mean_sc, ", ".join(f"{f.family} {f.style} {s_:.3f}" for f, s_ in ranked[1:4]))
        for i in ids:
            f = fontmatch.best_spelling_fit(face, meas[i].match_lines(), precise=True, idx=idx)
            if f is None:
                continue
            # alternatives for the UI: the track's next faces, each fitted to this text
            alt_fits = [a_ for a_ in (fontmatch.best_spelling_fit(af, meas[i].match_lines(), idx=idx)
                                      for af in alts[:3]) if a_]
            fits_for[i] = [f, *alt_fits]

    # where each well-fitted track's words sit: a word there that measures badly (blended with the picture, behind a
    # hand) is in the track's font, so every face need not be tried on it
    places = []
    for gi, ids in enumerate(groups):
        ok = [by_id[i].ev.bbox for i in ids if i in fits_for and fits_for[i][0].score >= 0.6]
        if gi in track_face and len(ok) >= 3:
            places.append((gi, float(np.median([b.x + b.w / 2 for b in ok])), float(np.median([b.y + b.h / 2 for b in ok])),
                           float(np.median([b.h for b in ok]))))

    def track_at(ev: TextEvent) -> Optional[int]:
        b = ev.bbox
        for gi, cx, cy, h in places:
            if (ev.kind == "caption" and abs(b.x + b.w / 2 - cx) < 0.05 and abs(b.y + b.h / 2 - cy) < 0.05
                    and 0.65 < b.h / max(ev.lines, 1) / h < 1.5):
                return gi
        return None

    main_fams = {track_face[g].family for g in track_face if len(groups[g]) >= 4}

    def sibling(i: str) -> Optional[fontmatch.FontFit]:
        """Best fit among the weights / widths of the reel's own caption families: an emphasised word is usually the
        same family, bolder."""
        fs = [fontmatch.best_spelling_fit(f, meas[i].match_lines(), idx=idx) for f in idx.faces if f.family in main_fams]
        return max((f for f in fs if f is not None), key=lambda f: f.score, default=None)

    # 3. texts outside a track, or that the track's face does not draw well: identified on their own
    layers: list[TextLayer] = []
    for j, tr in enumerate(tracks):
        i = tr.ev.id
        if i not in meas:
            continue
        note = ""
        report(progress, 0.86 + 0.12 * j / len(tracks), f"matching \"{tr.ev.text[:30]}\" ({j + 1}/{len(tracks)})")
        fits = fits_for.get(i)
        home = track_at(tr.ev)
        if (fits is None or fits[0].score < 0.6) and home is not None:
            f = fontmatch.best_spelling_fit(track_face[home], meas[i].match_lines(), idx=idx)
            sib = sibling(i)
            if f is not None and sib is not None and sib.score >= max(0.6, f.score + 0.1):
                f = sib  # clearly another weight
            fits = [f] if f is not None else fits
        elif fits is None or fits[0].score < 0.6:
            own = fontmatch.match(meas[i].match_lines(), faces=faces, context=meas[i].context())
            if own and (fits is None or own[0].score > fits[0].score + 0.12):
                if fits is not None:
                    note = (f"This text uses a different font from the rest of its caption track "
                            f"({own[0].face.family} {own[0].face.style}).")
                fits = own
            sib = sibling(i) if fits else None
            if sib is not None and sib.score >= 0.45 and sib.score >= fits[0].score - 0.1:
                fits, note = [sib, *fits[:3]], ""
        if not fits:
            continue
        parts = None if home is not None else _split_by_font(
            meas[i], fits, faces, track_face.get(group_of.get(i, -1)), idx)
        if parts:
            log.info("text %s: lines use different fonts (%s): one layer per line", i,
                     ", ".join(f"{pf[0].face.family} {pf[0].face.style} {pf[0].score:.2f}" for _pm, pf in parts))
            for k, (pm, pf) in enumerate(parts):
                try:
                    layer = finish_layer(tr, want[i], pm, pf, fps, W, H,
                                         note=f"Line {k + 1} of {len(parts)} of a caption block whose lines use "
                                              "different fonts.", part=k)
                except Exception as exc:
                    log.warning("text style %s line %d failed: %s", i, k, exc, exc_info=True)
                    layer = None
                if layer:
                    layers.append(layer)
            continue
        try:
            layer = finish_layer(tr, want[i], meas[i], fits, fps, W, H, note=note)
        except Exception as exc:
            log.warning("text style %s failed: %s", i, exc, exc_info=True)
            layer = None
        if layer:
            layers.append(layer)
        report(progress, 0.86 + 0.12 * (j + 1) / len(tracks), f"text {j + 1}/{len(tracks)}")

    # 4. one look per caption track: outline / shadow / box decided by the track's majority (a dark T-shirt
    #    behind one word is not a box)
    _consolidate_styles(layers, group_of)
    # 5. caption words too faint to measure (white on a bright sky) take their track's look
    if transcript is not None:
        layers = _infer_from_tracks(layers, events, groups, track_face, transcript, fps, W, H)
    layers = _place_unmeasured(layers, events, idx, fps, W, H)
    _drop_stray_boxes(layers)
    _tidy_timing(layers, events, fps)
    _glow_not_outline(layers)
    for layer in layers:
        log.info("text %s %r: %s %s %.0fpx, fill %s%s%s%s, %s (%d keys), font fit %.2f", layer.event_id,
                 layer.text[:24], layer.font.family, layer.font.style, layer.size, layer.fill,
                 f", stroke {layer.stroke} {layer.stroke_width:g}px" if layer.stroke else "",
                 f", shadow {layer.shadow_distance:g}px@{layer.shadow_angle:g}" if layer.shadow else "",
                 f", box {layer.background}" if layer.background else "", layer.animation, len(layer.keys),
                 layer.font.score)
    n_tracks = sum(1 for g in groups if len(g) >= 3)
    if n_tracks:
        notes.append(f"{n_tracks} caption track(s): texts that share colour, outline and size were fitted "
                     "jointly to one font, and their outline / shadow / box decided by majority.")
    notes.append(f"Fonts identified against {len(idx.faces)} faces ({n_google} from Google Fonts, "
                 f"{sum(f.source == 'system' for f in idx.faces)} installed on this computer, "
                 f"{sum(f.source == 'custom' for f in idx.faces)} of your own): every face is screened, the closest "
                 "are rendered exactly (size, letter spacing, kerning, sub-pixel position) and checked against the "
                 "pixels. Fonts that are not free (e.g. Instagram's own, Proxima Nova) get the closest free face; "
                 "alternatives are listed per layer.")
    notes.append("Animation keyframes: position/scale/rotation/opacity measured on every frame and simplified to "
                 f"within {TOL_POS:g} px / {TOL_SCALE:g}% / {TOL_ROT:g} deg / {TOL_OPACITY:g}% of the measured "
                 "curve. Fades are fitted from pixel colours where text and background are still; elsewhere opacity is "
                 "estimated from glyph coverage (approximate).")
    return TextStyleResult(layers=layers, fonts_considered=len(idx.faces), notes=notes)
