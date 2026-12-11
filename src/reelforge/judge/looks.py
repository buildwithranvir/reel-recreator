"""How a caption word looks and moves on screen, measured from the pixels: the same measure on the reel and on the edit, so
what the measure gets wrong, it gets wrong on both sides.

look(): {x, y (centre), h (ink height) as fractions of the picture, w, fill (rgb 0..255), alpha (0..1), outline (rgb|None),
         outline_w (fraction of h), shadow (bool), box (rgb|None), kind {sans, serif, script, tall: 0..1}, font (a reel font)}
motion(): how it comes on: none | pop | fade | slide | type | blur
"""
from __future__ import annotations

import numpy as np


def _crop(frame: np.ndarray, pic, w: dict, pad: float = .7):
    """(crop, x0, y0, line height px) around a word. pic: (x, y, w, h) of the picture in the frame, pixels."""
    px, py, pw, ph = pic
    lh = max(8.0, w["h"] * ph)
    half_w = max(lh * .9, len(w["t"]) * lh * .42) + pad * lh
    cx, cy = px + w["x"] * pw, py + w["y"] * ph
    x0, x1 = int(max(0, cx - half_w)), int(min(frame.shape[1], cx + half_w))
    y0, y1 = int(max(0, cy - lh * (.5 + pad))), int(min(frame.shape[0], cy + lh * (.5 + pad)))
    return frame[y0:y1, x0:x1], x0, y0, lh


def glyphs(crop: np.ndarray, text: str, lh: float, hint=None):
    """(mask, fill rgb, outline rgb or None) of the letters in a crop."""
    from ..analyzers import textstyle

    fill, outline = textstyle.fill_and_stroke(crop, text, lh, hint=hint)
    mask = textstyle.glyph_mask(crop, fill, lh, stroke=outline)
    if mask.sum() < 12:  # no letters of that colour: the brightest letter-sized parts
        g = crop.astype(np.float32).mean(2)
        mask = textstyle.glyph_mask(crop, crop.reshape(-1, 3)[np.argmax(g)].astype(np.float32), lh)
    return mask, np.asarray(fill, np.float32), outline


def _alpha(crop: np.ndarray, mask: np.ndarray) -> float:
    """How solid the letters are: their contrast with the picture just around them, against what solid letters of their
    colour would have."""
    import cv2

    lum = crop.astype(np.float32) @ np.array([.299, .587, .114], np.float32) / 255
    m = mask.astype(np.uint8)
    core = cv2.erode(m, np.ones((3, 3), np.uint8)).astype(bool)
    if core.sum() < 6:
        core = mask.astype(bool)
    ring = cv2.dilate(m, np.ones((9, 9), np.uint8)).astype(bool) & ~cv2.dilate(m, np.ones((3, 3), np.uint8)).astype(bool)
    if not ring.any() or not core.any():
        return 1.0
    g, r = float(np.median(lum[core])), float(np.median(lum[ring]))
    solid = 1.0 if g >= r else 0.0  # light letters are seen against white, dark ones against black
    return float(np.clip((g - r) / (solid - r + 1e-3), 0, 1))


def look(frame: np.ndarray, pic, w: dict, hint=None) -> dict | None:
    from ..analyzers import fontmatch, textstyle
    from ..editor import fontguess

    import cv2

    crop, x0, y0, lh = _crop(frame, pic, w)
    if crop.size == 0:
        return None
    k = min(1.0, 44 / lh)  # big words are measured small: the measure is about shape, not pixels, and it is far quicker
    if k < 1:
        crop = cv2.resize(crop, (max(8, int(crop.shape[1] * k)), max(8, int(crop.shape[0] * k))), interpolation=cv2.INTER_AREA)
        lh *= k
    mask, fill, outline = glyphs(crop, w["t"], lh, hint)
    box = textstyle.ink_box(mask)
    if box is None:
        return None
    bx0, by0, bx1, by1 = box
    px, py, pw, ph = pic
    ink = (int(bx0), int(by0), int(bx1), int(by1))
    cov, _ = fontmatch.ink_crop(mask.astype(np.float32))
    kinds, font = fontguess.kinds_of(cov)
    shadow = textstyle._shadow(crop, mask, lh)
    back = textstyle._background(crop, mask, ink, lh)
    ow = textstyle._stroke(crop, mask, fill, lh)[1] if outline is not None else 0.0
    bx0, by0, bx1, by1 = (v / k for v in box)
    return {"x": (x0 + (bx0 + bx1) / 2 - px) / pw, "y": (y0 + (by0 + by1) / 2 - py) / ph, "h": (by1 - by0) / ph, "w": (bx1 - bx0) / pw,
            "fill": [round(float(v)) for v in fill], "alpha": round(_alpha(crop, mask), 3),
            "outline": [round(float(v)) for v in outline] if outline is not None else None, "outline_w": round(ow / lh, 3),
            "shadow": shadow is not None, "box": back["color"] if back else None, "kind": {k: round(v, 3) for k, v in kinds.items()},
            "font": font}


def group(words: list[dict], fps: float = 30) -> list[list[int]]:
    """Words that stand together as one line on screen (indices, left to right): at about the same height, on screen at the
    same time."""
    lines: list[list[int]] = []
    for k in sorted(range(len(words)), key=lambda q: (words[q]["a"], words[q]["x"])):
        w = words[k]
        if w.get("behind"):
            lines.append([k])
            continue
        home = next((g for g in lines if not words[g[0]].get("behind") and abs(words[g[0]]["y"] - w["y"]) < .6 * max(w["h"], words[g[0]]["h"])
                     and w["a"] < max(words[q]["b"] for q in g) and w["a"] - min(words[q]["a"] for q in g) < 3 * fps), None)
        if home is not None:
            home.append(k)
        else:
            lines.append([k])
    return [sorted(g, key=lambda q: words[q]["x"]) for g in lines]


def _split(mask: np.ndarray, texts: list[str]) -> list[tuple[int, int]]:
    """Column ranges of each word in a line's mask: cut at the gaps nearest where the letters say each word ends."""
    cols = mask.any(0)
    xs = np.nonzero(cols)[0]
    if len(texts) == 1 or not len(xs):
        return [(int(xs.min()), int(xs.max()) + 1)] * len(texts) if len(xs) else []
    a, b = int(xs.min()), int(xs.max()) + 1
    n = [max(1, len(t)) + .6 for t in texts]
    ends = np.cumsum(n)[:-1] / sum(n) * (b - a) + a
    gaps = [x for x in range(a, b) if not cols[x]]
    cuts = []
    for e in ends:
        near = min(gaps, key=lambda g: abs(g - e), default=None)
        cuts.append(int(near) if near is not None and abs(near - e) < .12 * (b - a) else int(e))
    edges = [a, *cuts, b]
    return [(edges[k], max(edges[k] + 1, edges[k + 1])) for k in range(len(texts))]


def look_line(frame: np.ndarray, pic, words: list[dict], hint=None) -> dict | None:
    """look() of a whole line, and of each of its words: {..., "each": [{h (letters height / the line's), kind, font}]}."""
    import cv2

    from ..analyzers import fontmatch, textstyle
    from ..editor import fontguess

    px, py, pw, ph = pic
    lh = max(8.0, float(np.median([w["h"] for w in words])) * ph)
    lefts = [px + w["x"] * pw - max(lh * .5, len(w["t"]) * lh * .3) for w in words]
    rights = [px + w["x"] * pw + max(lh * .5, len(w["t"]) * lh * .3) for w in words]
    cy = py + float(np.median([w["y"] for w in words])) * ph
    big = max(w["h"] for w in words) * ph
    x0, x1 = int(max(0, min(lefts) - .5 * lh)), int(min(frame.shape[1], max(rights) + .5 * lh))
    y0, y1 = int(max(0, cy - big * .5 - .6 * lh)), int(min(frame.shape[0], cy + big * .5 + .6 * lh))
    crop = frame[y0:y1, x0:x1]
    if crop.size == 0:
        return None
    k = min(1.0, 44 / lh)
    if k < 1:
        crop = cv2.resize(crop, (max(8, int(crop.shape[1] * k)), max(8, int(crop.shape[0] * k))), interpolation=cv2.INTER_AREA)
    text = " ".join(w["t"] for w in words)
    mask, fill, outline = glyphs(crop, text, lh * k, hint)
    box = textstyle.ink_box(mask)
    if box is None:
        return None
    bx0, by0, bx1, by1 = box
    ink = (int(bx0), int(by0), int(bx1), int(by1))
    shadow = textstyle._shadow(crop, mask, lh * k)
    back = textstyle._background(crop, mask, ink, lh * k)
    ow = textstyle._stroke(crop, mask, fill, lh * k)[1] if outline is not None else 0.0
    each = []
    line_h = None
    for (c0, c1), w in zip(_split(mask, [w["t"] for w in words]), words):
        m = mask[:, c0:c1]
        ys = np.nonzero(m.any(1))[0]
        cov, _ = fontmatch.ink_crop(m.astype(np.float32))
        kinds, font = fontguess.kinds_of(cov)
        each.append({"t": w["t"], "h": float(ys.max() - ys.min() + 1) if len(ys) else 0.0, "kind": {q: round(v, 3) for q, v in kinds.items()}, "font": font})
    hs = [e["h"] for e in each if e["h"] > 0]
    line_h = float(np.median(hs)) if hs else 1.0
    for e in each:
        e["h"] = round(e["h"] / line_h, 3) if line_h else 1.0
    kinds: dict[str, float] = {}
    for e in each:
        for q, v in e["kind"].items():
            kinds[q] = kinds.get(q, 0) + v
    return {"x": (x0 + (bx0 + bx1) / 2 / k - px) / pw, "y": (y0 + (by0 + by1) / 2 / k - py) / ph, "h": line_h / k / ph,
            "w": (bx1 - bx0) / k / pw, "fill": [round(float(v)) for v in fill], "alpha": round(_alpha(crop, mask), 3),
            "outline": [round(float(v)) for v in outline] if outline is not None else None, "outline_w": round(ow / (lh * k), 3),
            "shadow": shadow is not None, "box": back["color"] if back else None, "kind": kinds, "each": each}


def motion(frames: list[np.ndarray], pic, w: dict, rest: dict) -> str:
    """How the word comes on, from its first frames: none (already there), pop (grows or shrinks into place), slide (moves into
    place), type (letters appear left to right), fade (all there, but faint), blur (all there, but soft)."""
    import cv2

    from ..analyzers import textstyle

    if not frames or rest is None:
        return "none"
    fill = np.asarray(rest["fill"], np.float32)
    out = []
    for f in frames:
        crop, x0, y0, lh = _crop(f, pic, {**w, "x": rest["x"], "y": rest["y"], "h": max(w["h"], rest["h"])}, pad=1.2)
        if crop.size == 0:
            continue
        m = textstyle.glyph_mask(crop, fill, lh)
        b = textstyle.ink_box(m)
        g = cv2.cvtColor(crop, cv2.COLOR_RGB2GRAY).astype(np.float32)
        sharp = float(np.abs(cv2.Laplacian(g, cv2.CV_32F))[m].mean()) if m.any() else 0.0
        out.append((float(m.sum()), b, sharp, _alpha(crop, m) if m.any() else 0.0, x0, y0))
    if len(out) < 2:
        return "none"
    area_end, b_end, sharp_end, alpha_end = out[-1][0], out[-1][1], out[-1][2], out[-1][3]
    area0, b0, sharp0, alpha0 = out[0][0], out[0][1], out[0][2], out[0][3]
    if area_end <= 0 or b_end is None:
        return "none"
    if b0 is None or area0 < .35 * area_end:
        if b0 is not None and (b0[0] + out[0][4]) <= (b_end[0] + out[-1][4]) + 3 and (b0[2] - b0[0]) < .7 * (b_end[2] - b_end[0]):
            return "type"
        return "fade" if alpha0 < .5 * max(alpha_end, 1e-3) else "pop"
    h0, h1 = b0[3] - b0[1], b_end[3] - b_end[1]
    if abs(h0 / max(1.0, h1) - 1) > .15:
        return "pop"
    c0 = ((b0[0] + b0[2]) / 2 + out[0][4], (b0[1] + b0[3]) / 2 + out[0][5])
    c1 = ((b_end[0] + b_end[2]) / 2 + out[-1][4], (b_end[1] + b_end[3]) / 2 + out[-1][5])
    if np.hypot(c0[0] - c1[0], c0[1] - c1[1]) > .25 * max(1.0, h1):
        return "slide"
    if alpha0 < .6 * max(alpha_end, 1e-3):
        return "fade"
    if sharp0 < .55 * max(sharp_end, 1e-3):
        return "blur"
    return "none"
