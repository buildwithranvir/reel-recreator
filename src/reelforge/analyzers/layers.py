"""Layers and effects baked into a flattened reel: static overlays, picture-in-picture / split-screen regions,
freeze frames and flashes.

Overlays (stickers, logos, borders)
    Sampled frames (6 fps, ≤480 px). In every shot a pixel's median colour and its spread over time are taken; a
    pixel that keeps the same colour across two *different* shots, while barely changing inside each, belongs to
    something drawn over the video. Connected groups of such pixels (outside the rebuilt text layers) become
    overlay candidates; each must contrast with its surroundings. Presence is then tested on every sample and
    refined to the exact frame at full rate, and the overlay is cut out at full resolution into a full-canvas
    RGBA PNG (opaque where its colour is stable across the frames it shows in, transparent elsewhere).
    Limitation: an overlay that only ever appears over one static shot cannot be told from that shot's own
    content.

Picture-in-picture / split screen
    Per shot, edges that stay put in ≥70 % of samples; a closed rectangle / rounded rectangle / ellipse made of
    such edges, well inside the frame, with content inside that differs from outside, is a masked region. A
    straight line that persists across the whole width or height splits the frame (split screen).

Freeze frames
    Full-rate tiny greyscale frames: a run of ≥ 6 frames where almost no pixel changes, inside a shot that moves
    before (or after) it.

Flashes
    Mean brightness jumps far above (white flash) or below (black blink) both sides for 1 to 8 frames. Cuts the cut
    detector placed inside a flash are reported so the timeline can drop them when the shot continues after it.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Optional

import numpy as np

from ..frames import grab_frames, iter_frames, scaled_size
from ..models import BBox, Boundary, LayersResult, MaskedRegion, OverlayLayer, ProbeResult, TextLayer, VideoEffect
from . import Progress, report

log = logging.getLogger(__name__)

SAMPLE_FPS = 6
SIDE = 480
SAME = 14.0  # colour distance (0-255 RGB, L2) for "same colour"
STILL = 7.0  # per-pixel temporal std inside a shot for "not changing"
MIN_OVERLAY_AREA = 0.0008  # of the frame
MAX_OVERLAY_AREA = 0.25
PRESENT = 0.8  # fraction of overlay pixels matching its colours
FREEZE_MIN = 6
FREEZE_CHANGED = 0.004  # fraction of pixels that change by > 6 levels
MOVING_CHANGED = 0.03
FLASH_DELTA = 35.0


# ----------------------------------------------------------------------------- helpers

def _shot_index(n: int, fps_s: float, fps: float, cut_frames: list[int]) -> np.ndarray:
    """Shot number of each sample (sample i is at source frame round(i * fps / fps_s))."""
    fr = np.round(np.arange(n) * fps / fps_s).astype(int)
    return np.searchsorted(np.asarray(sorted(cut_frames)), fr, side="right")


def _runs(flags: np.ndarray) -> list[tuple[int, int]]:
    """[a, b) runs of True."""
    out, a = [], None
    for i, f in enumerate(flags):
        if f and a is None:
            a = i
        elif not f and a is not None:
            out.append((a, i))
            a = None
    if a is not None:
        out.append((a, len(flags)))
    return out


def _text_exclusion(text_layers: list[TextLayer], w: int, h: int, f0: int = 0, f1: int = 1 << 30) -> np.ndarray:
    """Pixels covered by rebuilt text in frames [f0, f1) (those are text layers, not overlays or insets)."""
    ex = np.zeros((h, w), bool)
    for tl in text_layers:
        for f, x0, y0, x1, y1 in tl.frames:
            if not f0 <= f < f1:
                continue
            pad = 0.01
            ex[max(0, int((y0 - pad) * h)):int(np.ceil((y1 + pad) * h)),
               max(0, int((x0 - pad) * w)):int(np.ceil((x1 + pad) * w))] = True
    return ex


# ----------------------------------------------------------------------------- overlays

def _overlay_masks(samples: np.ndarray, shots: np.ndarray, exclude: np.ndarray) -> list[np.ndarray]:
    import cv2

    n, h, w = samples.shape[:3]
    ids = [int(s) for s in np.unique(shots) if (shots == s).sum() >= 3]
    if len(ids) < 2:
        return []
    med = {s: np.median(samples[shots == s], axis=0).astype(np.float32) for s in ids}
    std = {s: samples[shots == s].astype(np.float32).std(axis=0).max(axis=-1) for s in ids}
    static = np.zeros((h, w), bool)
    for a, b in zip(ids, ids[1:]):
        if np.abs(med[a] - med[b]).mean() < 12:  # same scene on both sides of the cut: proves nothing
            continue
        same = np.linalg.norm(med[a] - med[b], axis=-1) < SAME
        static |= same & (std[a] < STILL) & (std[b] < STILL)
    static &= ~exclude
    static = cv2.morphologyEx(static.astype(np.uint8), cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
    static = cv2.morphologyEx(static, cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8)).astype(bool)
    k, lab, stats, _c = cv2.connectedComponentsWithStats(static.astype(np.uint8), connectivity=8)
    out = []
    for i in range(1, k):
        x, y, bw, bh, area = stats[i]
        if not (MIN_OVERLAY_AREA * h * w <= area <= MAX_OVERLAY_AREA * h * w):
            continue
        m = lab == i
        # it must stand out from what is around it in most shots (two flat backgrounds that happen to agree do
        # not)
        ring = cv2.dilate(m.astype(np.uint8), np.ones((7, 7), np.uint8)).astype(bool) & ~m
        edge = m & ~cv2.erode(m.astype(np.uint8), np.ones((5, 5), np.uint8)).astype(bool)
        contrast = [np.linalg.norm(med[s][edge].mean(0) - med[s][ring].mean(0)) for s in ids]
        if np.mean(np.asarray(contrast) > 20) < 0.5:
            continue
        out.append(m)
    return out


def _presence(samples: np.ndarray, mask: np.ndarray, ref: np.ndarray) -> np.ndarray:
    d = np.linalg.norm(samples[:, mask].astype(np.float32) - ref[None], axis=-1)
    return (d < 2 * SAME).mean(axis=1)


def _refine_edge(video: Path, W: int, H: int, mask_full: np.ndarray, ref_full: np.ndarray, lo: int, hi: int,
                 rising: bool) -> int:
    """First frame (rising) / first frame after (falling) where the overlay is present, between frames lo..hi."""
    fs = list(range(max(0, lo), hi + 1))
    if not fs:
        return lo
    frames = grab_frames(video, W, H, fs)
    pres = []
    for f in fs:
        fr = frames.get(f)
        if fr is None:
            pres.append(False)
            continue
        d = np.linalg.norm(fr[mask_full].astype(np.float32) - ref_full, axis=-1)
        pres.append((d < 2 * SAME).mean() >= PRESENT)
    pres = np.asarray(pres)
    if rising:
        idx = np.nonzero(pres)[0]
        return fs[idx[0]] if len(idx) else hi
    idx = np.nonzero(~pres)[0]
    return fs[idx[0]] if len(idx) else hi + 1


def _cutout(video: Path, W: int, H: int, mask_small: np.ndarray, frames: list[int], dst: Path) -> tuple[np.ndarray,
                                                                                                         np.ndarray]:
    """Full-canvas RGBA cut-out from several frames where the overlay shows: opaque where the colour is stable."""
    import cv2
    from PIL import Image

    m = cv2.resize(mask_small.astype(np.uint8), (W, H), interpolation=cv2.INTER_NEAREST).astype(bool)
    grown = cv2.dilate(m.astype(np.uint8), np.ones((9, 9), np.uint8)).astype(bool)
    grabbed = grab_frames(video, W, H, frames)
    stack = np.stack([grabbed[f] for f in frames if f in grabbed]).astype(np.float32)
    colour = np.median(stack, axis=0)
    spread = np.linalg.norm(stack - colour[None], axis=-1).max(axis=0)
    alpha = grown & (spread < 2 * SAME)
    alpha = cv2.morphologyEx(alpha.astype(np.uint8), cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
    n, lab, stats, _c = cv2.connectedComponentsWithStats(alpha, connectivity=8)
    if n > 2:  # keep the pieces that overlap the detected overlay
        keep = [i for i in range(1, n) if (m & (lab == i)).sum() > 0.2 * stats[i][4]]
        alpha = np.isin(lab, keep).astype(np.uint8)
    a = cv2.GaussianBlur(alpha.astype(np.float32) * 255, (3, 3), 0.7)
    rgba = np.dstack([np.clip(colour, 0, 255).astype(np.uint8), a.astype(np.uint8)])
    dst.parent.mkdir(parents=True, exist_ok=True)
    Image.fromarray(rgba, "RGBA").save(dst)
    sel = alpha.astype(bool)
    return sel, colour[sel]


def _overlays(video: Path, probe: ProbeResult, samples: np.ndarray, shots: np.ndarray, text_layers: list[TextLayer],
              out_dir: Path) -> list[OverlayLayer]:
    import cv2

    W, H, fps = probe.width, probe.height, probe.fps
    n, h, w = samples.shape[:3]
    masks = _overlay_masks(samples, shots, _text_exclusion(text_layers, w, h))
    out: list[OverlayLayer] = []
    for m in masks:
        pres_frac = _presence(samples, m, _ref_colour(samples, m))
        runs = [r for r in _runs(_smooth_bool(pres_frac >= PRESENT, 2)) if r[1] - r[0] >= max(2, SAMPLE_FPS // 2)]
        for a, b in runs:
            f_a, f_b = int(round(a * fps / SAMPLE_FPS)), int(round((b - 1) * fps / SAMPLE_FPS))
            mid = [int(round(i * fps / SAMPLE_FPS)) for i in np.linspace(a, b - 1, 6).round().astype(int)]
            idx = len(out)
            png = out_dir / f"overlay_{idx + 1:02d}.png"
            sel, colours = _cutout(video, W, H, m, sorted(set(mid)), png)
            if sel.sum() < 50:
                png.unlink(missing_ok=True)
                continue
            step = int(np.ceil(fps / SAMPLE_FPS))
            start_f = 0 if a == 0 else _refine_edge(video, W, H, sel, colours, f_a - step, f_a, rising=True)
            end_f = probe.frame_count if b >= n else _refine_edge(video, W, H, sel, colours, f_b, f_b + step,
                                                                  rising=False)
            ys, xs = np.nonzero(sel)
            x0, y0, x1, y1 = xs.min(), ys.min(), xs.max() + 1, ys.max() + 1
            touches = (x0 <= 1) + (y0 <= 1) + (x1 >= W - 1) + (y1 >= H - 1)
            area = sel.sum() / (W * H)
            kind = "frame" if touches >= 2 else "logo" if area < 0.01 and touches == 0 and (
                min(x0, W - x1) < 0.15 * W and min(y0, H - y1) < 0.15 * H) else "sticker"
            cov = float(cv2.resize(m.astype(np.uint8), (W, H), interpolation=cv2.INTER_NEAREST)[sel].mean())
            conf = float(np.clip(0.5 + 0.5 * pres_frac[a:b].mean() * cov, 0, 1))
            out.append(OverlayLayer(id=f"ov{idx + 1:02d}", kind=kind, start=round(start_f / fps, 4),  # type: ignore
                                    end=round(end_f / fps, 4), bbox=BBox(x=x0 / W, y=y0 / H, w=(x1 - x0) / W,
                                                                         h=(y1 - y0) / H),
                                    image=png.name, confidence=round(conf, 3)))
            log.info("overlay %s %s %.2f-%.2fs at (%d,%d %dx%d)", out[-1].id, kind, out[-1].start, out[-1].end, x0,
                     y0, x1 - x0, y1 - y0)
    return out


def _ref_colour(samples: np.ndarray, m: np.ndarray) -> np.ndarray:
    """Per-pixel reference colours of an overlay: the per-pixel median over all samples (it shows most of the
    time it was detected in; if not, the presence test simply fails and nothing is invented)."""
    return np.median(samples[:, m].astype(np.float32), axis=0)


def _smooth_bool(x: np.ndarray, gap: int) -> np.ndarray:
    """Close gaps of ≤ gap samples (a busy frame behind a sticker)."""
    y = x.copy()
    runs = _runs(~x)
    for a, b in runs:
        if 0 < a and b < len(x) and b - a <= gap:
            y[a:b] = True
    return y


# ----------------------------------------------------------------------------- picture in picture / split

def _regions(samples: np.ndarray, shots: np.ndarray, fps: float, cut_frames: list[int], overlay_boxes: list[BBox],
             text_layers: list[TextLayer], video: Path, W: int, H: int) -> list[MaskedRegion]:
    import cv2

    n, h, w = samples.shape[:3]
    out: list[MaskedRegion] = []
    edges_t = sorted(cut_frames)
    for s in np.unique(shots):
        idx = np.nonzero(shots == s)[0]
        if len(idx) < 4:
            continue
        a_f = 0 if s == 0 else edges_t[s - 1]
        b_f = edges_t[s] if s < len(edges_t) else int(round(len(shots) * fps / SAMPLE_FPS))
        tex = _text_exclusion(text_layers, w, h, a_f, b_f)
        grey = [cv2.cvtColor(samples[i], cv2.COLOR_RGB2GRAY) for i in idx]
        edge_freq = np.mean([cv2.Canny(cv2.GaussianBlur(g, (3, 3), 0), 40, 120) > 0 for g in grey], axis=0)
        persist = (edge_freq >= 0.7).astype(np.uint8)
        persist[tex] = 0
        persist = cv2.dilate(persist, np.ones((3, 3), np.uint8))
        cands = _rect_candidates(persist, w, h) + _ellipse_candidates(persist, w, h)
        full = None
        # how much each point changes from one picture to the next: worked out once, then read for every candidate
        moves = sum(np.abs(samples[i].astype(np.int16) - samples[j]).sum(axis=2, dtype=np.int64) for i, j in zip(idx, idx[1:])) if cands else None
        per = (len(idx) - 1) * samples.shape[3]
        accepted: list[MaskedRegion] = []
        for x, y, bw, bh, shape, cover, r_px in cands:
            bb = BBox(x=x / w, y=y / h, w=bw / w, h=bh / h)
            if any(_iou(bb, o) > 0.3 or _iou(bb, o) * (bb.w * bb.h + o.w * o.h) > 0.5 * bb.w * bb.h * (1 + _iou(bb, o))
                   for o in overlay_boxes):
                continue  # the outline of a sticker
            inside = np.zeros((h, w), bool)
            inside[y + 3:y + bh - 3, x + 3:x + bw - 3] = True
            outside = np.zeros((h, w), bool)
            outside[max(0, y - bh // 2):min(h, y + bh + bh // 2), max(0, x - bw // 2):min(w, x + bw + bw // 2)] = True
            outside &= ~cv2.dilate(inside.astype(np.uint8), np.ones((9, 9), np.uint8)).astype(bool)
            if full is None:
                mid_f = int(round(idx[len(idx) // 2] * fps / SAMPLE_FPS))
                full = grab_frames(video, W, H, [mid_f]).get(mid_f)
            sx, sy = W / w, H / h
            border = None if full is None else _framed(full.astype(np.float32), int(x * sx), int(y * sy),
                                                        int(bw * sx), int(bh * sy), shape)
            framed = border is not None
            if border:  # exact outer edge of the drawn border
                bx0, by0, bx1, by1 = border
                bb = BBox(x=bx0 / W, y=by0 / H, w=(bx1 - bx0) / W, h=(by1 - by0) / H)
            e_in, e_out = moves[inside].mean() / per, moves[outside].mean() / per
            independent = max(e_in, e_out) > 4 and max(e_in, e_out) > 3 * max(min(e_in, e_out), 0.5)
            if not (framed or independent):
                continue  # a box-shaped thing in the footage (a window, a screen, a pattern): not a layer
            rad = 0.0
            if shape == "rounded_rectangle":
                rad = round(r_px * W / w, 1)  # the straight sides stop one radius before the corner
            accepted.append(MaskedRegion(id="", kind="pip", shape=shape,  # type: ignore[arg-type]
                                    start=round(a_f / fps, 4), end=round(b_f / fps, 4), bbox=bb, corner_radius=rad,
                                    confidence=round(float(np.clip(cover, 0, 1) * (0.95 if framed and independent else 0.85)), 3),
                                    detail=f"persistent {shape} outline, {cover:.0%} closed"
                                           + (", framed" if framed else "") + (", moves on its own" if independent
                                                                               else "")))

        def inside_of(c: MaskedRegion, o: MaskedRegion) -> bool:
            e = 0.01
            return (o is not c and o.bbox.x <= c.bbox.x + e and o.bbox.y <= c.bbox.y + e
                    and o.bbox.x + o.bbox.w >= c.bbox.x + c.bbox.w - e and o.bbox.y + o.bbox.h >= c.bbox.y + c.bbox.h - e)

        # outermost boxes only (an inset of colour bars has rectangles inside it; a border has two outlines)
        for c in accepted:
            if not any(inside_of(c, o) for o in accepted):
                out.append(c.model_copy(update={"id": f"rg{len(out) + 1:02d}"}))
        # split screen: a straight line across the whole frame, away from the edges
        rows = (edge_freq >= 0.7).mean(axis=1)
        cols = (edge_freq >= 0.7).mean(axis=0)
        for axis, prof, size in (("h", rows, h), ("v", cols, w)):
            for pos in np.nonzero(prof > 0.95)[0]:
                if not 0.15 * size < pos < 0.85 * size:
                    continue
                if tex[pos, :].any() if axis == "h" else tex[:, pos].any():
                    continue
                halves = ((0, 0, 1, pos / h), (0, pos / h, 1, 1 - pos / h)) if axis == "h" else \
                    ((0, 0, pos / w, 1), (pos / w, 0, 1 - pos / w, 1))
                for hx, hy, hw, hh in halves:
                    out.append(MaskedRegion(id=f"rg{len(out) + 1:02d}", kind="split", shape="rectangle",
                                            start=round(a_f / fps, 4), end=round(b_f / fps, 4),
                                            bbox=BBox(x=hx, y=hy, w=hw, h=hh), confidence=0.6,
                                            detail=f"{'horizontal' if axis == 'h' else 'vertical'} split line"))
                break
    return out


def _framed(img: np.ndarray, x: int, y: int, bw: int, bh: int, shape: str) -> Optional[tuple[int, int, int, int]]:
    """A border of one colour drawn around an inset video. `img` is a full-resolution frame and the box is in its
    pixels, found at low resolution (a few pixels off, independently per side). Each side is searched on its own
    for a uniform line; all four must share a colour that stands out from the picture just inside. Returns the
    outer edge of the border (x0, y0, x1, y1), or None."""
    if shape == "ellipse":
        return None
    h, w = img.shape[:2]
    x1, y1 = x + bw - 1, y + bh - 1

    def line(side: str, d: int) -> Optional[np.ndarray]:  # d > 0 moves inward
        if side == "top":
            yy = y + d
            return img[yy, x + 12:x1 - 11] if 0 <= yy < h else None
        if side == "bottom":
            yy = y1 - d
            return img[yy, x + 12:x1 - 11] if 0 <= yy < h else None
        if side == "left":
            xx = x + d
            return img[y + 12:y1 - 11, xx] if 0 <= xx < w else None
        xx = x1 - d
        return img[y + 12:y1 - 11, xx] if 0 <= xx < w else None

    per_side = {}
    for side in ("top", "bottom", "left", "right"):
        found = []
        for d in range(-12, 13):
            px = line(side, d)
            if px is None or len(px) < 20:
                continue
            c = np.median(px, axis=0)
            if np.percentile(np.linalg.norm(px - c, axis=1), 90) < 20:
                found.append((d, c))
        if not found:
            return None
        per_side[side] = found
    for _d0, c in per_side["top"]:
        edges = {}
        for side, found in per_side.items():
            ds = [d for d, cc in found if np.linalg.norm(cc - c) < 30]
            if not ds:
                break
            inner = line(side, max(ds) + 3)
            if inner is None or np.median(np.linalg.norm(inner - c, axis=1)) < 40:
                break  # the same colour continues inward: a flat area, not a border
            edges[side] = min(ds)
        else:
            return (x + edges["left"], y + edges["top"], x1 - edges["right"] + 1, y1 - edges["bottom"] + 1)
    return None


def _rect_candidates(persist: np.ndarray, w: int, h: int) -> list[tuple]:
    """Axis-aligned boxes whose four sides are persistent edges: pairs of horizontal edge segments with matching
    ends, joined by vertical edges at both ends (other lines may cross the box; that does not matter). Rounded
    corners shorten the segments; the vertical sides are looked for up to a corner radius beyond their ends."""
    import cv2

    hz = cv2.dilate(persist, np.ones((1, 5), np.uint8)) > 0
    segs: list[tuple[int, int, int]] = []
    for y in range(3, h - 3):
        for a, b in _runs(hz[y]):
            if b - a >= 0.08 * w and a > 2 and b < w - 2:
                if not any(abs(y - sy) <= 2 and abs(a - sa) <= 3 and abs(b - sb) <= 3 for sy, sa, sb in segs[-40:]):
                    segs.append((y, a, b))
    vt = cv2.dilate(persist, np.ones((5, 1), np.uint8)) > 0
    out = []
    for i, (y1, a1, b1) in enumerate(segs):
        for y2, a2, b2 in segs[i + 1:]:
            if y2 - y1 < 0.05 * h or abs(a1 - a2) > 4 or abs(b1 - b2) > 4:
                continue
            x0, x1 = (a1 + a2) // 2 + 3, (b1 + b2) // 2 - 3  # the dilations widened the runs by 3 px a side
            reach = max(3, int(0.25 * min(x1 - x0, y2 - y1)))
            best = None
            for r in range(0, reach + 1):  # rounded corners: the sides sit r beyond the segment ends
                xl, xr = x0 - r, x1 + r
                if xl < 1 or xr >= w - 1:
                    break
                cl = vt[y1 + r:y2 - r + 1, max(0, xl - 3):xl + 4].any(axis=1).mean()
                cr = vt[y1 + r:y2 - r + 1, max(0, xr - 3):xr + 4].any(axis=1).mean()
                if min(cl, cr) >= 0.95:
                    if r >= 2:  # a rounded corner leaves the corner itself empty; a line through it is not one
                        k = max(1, r // 2)
                        corner = (vt[y1:y1 + k, max(0, xl - 1):xl + 2].any(axis=1).mean()
                                  + vt[y1:y1 + k, max(0, xr - 1):xr + 2].any(axis=1).mean()) / 2
                        if corner > 0.5:
                            continue
                    best = (r, float(min(cl, cr)))
                    break
            if best is None:
                continue
            r, cover = best
            x, y, bw, bh = x0 - r, y1, (x1 - x0) + 2 * r, y2 - y1 + 1
            if not 0.02 * w * h <= bw * bh <= 0.7 * w * h:
                continue
            out.append((x, y, bw, bh, "rounded_rectangle" if r >= 2 else "rectangle", cover, r))
    return out


def _ellipse_candidates(persist: np.ndarray, w: int, h: int) -> list[tuple]:
    import cv2

    contours, _h = cv2.findContours(persist, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_SIMPLE)
    out = []
    for c in contours:
        x, y, bw, bh = cv2.boundingRect(c)
        if not (0.02 * w * h <= bw * bh <= 0.7 * w * h) or x <= 2 or y <= 2 or x + bw >= w - 2 or y + bh >= h - 2:
            continue
        if len(c) < 12 or abs(cv2.contourArea(c) / (bw * bh) - np.pi / 4) > 0.05:
            continue
        border = np.zeros((h, w), np.uint8)
        cv2.ellipse(border, ((x + bw / 2, y + bh / 2), (bw, bh), 0), 1, 2)
        cover = float((persist[border > 0] > 0).mean())
        if cover >= 0.85:
            out.append((x, y, bw, bh, "ellipse", cover, 0))
    return out


def _iou(a: BBox, b: BBox) -> float:
    x0, y0 = max(a.x, b.x), max(a.y, b.y)
    x1, y1 = min(a.x + a.w, b.x + b.w), min(a.y + a.h, b.y + b.h)
    inter = max(0.0, x1 - x0) * max(0.0, y1 - y0)
    return inter / max(a.w * a.h + b.w * b.h - inter, 1e-9)


# ----------------------------------------------------------------------------- freeze / flash

def _tiny_stats(video: Path, probe: ProbeResult) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Per frame: fraction of pixels that changed since the previous frame, mean brightness, and the tiny frames."""
    w, h = scaled_size(probe.width, probe.height, 160)
    changed, lum, tiny = [], [], []
    prev = None
    for fr in iter_frames(video, w, h, gray=True):
        g = fr.astype(np.int16)
        tiny.append(fr)
        lum.append(float(g.mean()))
        changed.append(1.0 if prev is None else float((np.abs(g - prev) > 6).mean()))
        prev = g
    return np.asarray(changed), np.asarray(lum), np.stack(tiny)


def _freezes(changed: np.ndarray, fps: float, cut_frames: list[int]) -> list[VideoEffect]:
    still = changed < FREEZE_CHANGED
    for c in cut_frames:  # a cut is a change; the frame after it is not part of a freeze
        if 0 <= c < len(still):
            still[c] = False
    out = []
    cuts = sorted(cut_frames)
    for a, b in _runs(still):
        a = max(0, a - 1)  # the first frozen picture is the frame before the first unchanged one
        if b - a < FREEZE_MIN:
            continue
        shot_a = max([0] + [c for c in cuts if c <= a - 3])  # a cut detector may fire where the motion stops
        shot_b = min([len(changed)] + [c for c in cuts if c > a])
        before = changed[max(shot_a + 1, a - 10):a]
        after = changed[b:min(shot_b, b + 10)]
        moving_before = len(before) >= 3 and np.median(before) > MOVING_CHANGED
        moving_after = len(after) >= 3 and np.median(after) > MOVING_CHANGED
        if not (moving_before or moving_after):
            continue  # a still shot, not a freeze
        if a <= shot_a + 1 and b >= shot_b - 1:
            continue  # the whole shot is still
        conf = 0.9 if moving_before and moving_after else 0.75
        out.append(VideoEffect(kind="freeze", start=round(a / fps, 4), end=round(b / fps, 4), confidence=conf,
                               detail=f"frames {a}-{b - 1} repeat one picture"))
    return out


def _flashes(lum: np.ndarray, fps: float) -> list[VideoEffect]:
    out = []
    n = len(lum)
    i = 0
    while i < n:
        lo, hi = max(0, i - 10), min(n, i + 20)
        found = None
        for length in range(1, 9):  # the longest run that stands out from both sides
            if i + length >= n or i == 0:
                break
            seg = lum[i:i + length]
            pre = np.median(lum[max(0, i - 6):i])
            post = np.median(lum[i + length:min(n, i + length + 6)])
            base_hi, base_lo = max(pre, post), min(pre, post)
            if seg.min() - base_hi > FLASH_DELTA:
                found = ("white", length, float(seg.max() - base_hi))
            elif base_lo - seg.max() > FLASH_DELTA:
                found = ("black", length, float(base_lo - seg.min()))
        del lo, hi
        if found:
            colour, length, mag = found
            out.append(VideoEffect(kind="flash", start=round(i / fps, 4), end=round((i + length) / fps, 4),
                                   confidence=round(float(np.clip(0.6 + mag / 200, 0, 0.98)), 3),
                                   detail=f"{colour} flash, {length} frame{'s' if length > 1 else ''}"))
            i += length
        else:
            i += 1
    return out


def _false_cuts(effects: list[VideoEffect], cut_frames: list[int], changed: np.ndarray, tiny: np.ndarray,
                fps: float) -> list[int]:
    """Cuts inside a flash when the picture after it continues the picture before it, and cuts at the start of a
    freeze where almost nothing changed (the motion stopped; the picture did not change)."""
    out = set()
    for e in effects:
        a, b = int(round(e.start * fps)), int(round(e.end * fps))
        if e.kind == "flash" and a >= 1 and b < len(tiny):
            inside = [c for c in cut_frames if a - 1 <= c <= b + 1]
            if inside and np.abs(tiny[a - 1].astype(np.int16) - tiny[b].astype(np.int16)).mean() < 12:
                out.update(inside)
        if e.kind == "freeze":
            out.update(c for c in cut_frames if a - 3 <= c <= a + 1 and changed[c] < 0.2)
    return sorted(out)


# ----------------------------------------------------------------------------- main

def analyze_layers(video: Path, probe: ProbeResult, boundaries: list[Boundary], text_layers: list[TextLayer],
                   out_dir: Path, progress: Progress = None) -> LayersResult:
    fps = probe.fps
    cut_frames = sorted(b.frame for b in boundaries)
    notes: list[str] = []
    report(progress, 0.02, "measuring frame changes")
    changed, lum, tiny = _tiny_stats(video, probe)
    effects = _freezes(changed, fps, cut_frames) + _flashes(lum, fps)
    false_cuts = _false_cuts(effects, cut_frames, changed, tiny, fps)
    if false_cuts:
        notes.append(f"Cuts at frames {false_cuts} are a flash / freeze inside one shot and were dropped.")
        cut_frames = [c for c in cut_frames if c not in false_cuts]
    del tiny

    report(progress, 0.25, "sampling frames")
    w, h = scaled_size(probe.width, probe.height, SIDE)
    samples = np.stack(list(iter_frames(video, w, h, fps=str(SAMPLE_FPS))))
    shots = _shot_index(len(samples), SAMPLE_FPS, fps, cut_frames)
    # flash frames say nothing about overlays
    for e in effects:
        if e.kind == "flash":
            a, b = int(e.start * SAMPLE_FPS), int(np.ceil(e.end * SAMPLE_FPS))
            shots[a:b] = -1
    keep = shots >= 0
    report(progress, 0.45, "looking for overlays")
    overlays = _overlays(video, probe, samples[keep], shots[keep], text_layers, out_dir) if keep.sum() > 4 else []
    report(progress, 0.75, "looking for picture-in-picture")
    regions = _regions(samples[keep], shots[keep], fps, cut_frames, [o.bbox for o in overlays], text_layers,
                       video, probe.width, probe.height)
    if len(np.unique(shots[keep])) < 2:
        notes.append("Only one shot: overlays cannot be told apart from the footage (they need two different shots "
                     "behind them).")
    notes.append("Overlays are cut out as full-canvas PNGs (opaque where their colour is stable); soft shadows and "
                 "semi-transparent parts are not recovered.")
    notes.append("Picture-in-picture regions are found from persistent outlines; the inner video is the same flattened "
                 "footage, masked to the region.")
    log.info("layers: %d overlays, %d regions, %d effects", len(overlays), len(regions), len(effects))
    report(progress, 1.0, f"{len(overlays)} overlays, {len(regions)} regions, {len(effects)} effects")
    return LayersResult(overlays=overlays, regions=regions, effects=effects, false_cuts=false_cuts, notes=notes)
