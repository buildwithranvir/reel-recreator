"""Text that stands on a reel: a headline, a list, a line that stays. Not the captions, which follow the voice.

It is read once, measured (letters, size, colour, outline, place, when it comes and goes) and written again in the same place. The letters
stand still while the picture behind them moves, so a pixel that never changes belongs to them. That is how they are told apart from
print on a shirt, and how their exact shape is found.

A text: {id, t, x, y, size, gap, track, al, font, fill, outline, ow, box, pics, a, b, whole}
  t: its lines; x, y: where the first line begins (its left end, middle or right end, on the baseline), 0..1; size, gap: of the width of
  the picture; pics: {emoji: [file, width, height, how far below the baseline]} cut out of the reel; a, b: seconds, b None = to the end.
"""
from __future__ import annotations

import logging
import re
import statistics
from functools import lru_cache
from pathlib import Path

import cv2
import numpy as np

from ..frames import grab_frames
from ..paths import models_dir

log = logging.getLogger(__name__)
CALM = 14        # a pixel of the lettering changes less than this over time
EMOJI = re.compile("[\U0001F000-\U0001FAFF\u2600-\u27BF\u2B00-\u2BFF\u2300-\u23FF\u203C\u2049\u2122\u2139\u2194-\u21AA\u3030\u303D\u3297\u3299](?:[\uFE0F\U0001F3FB-\U0001F3FF]|\u200D[\U0001F000-\U0001FAFF\u2600-\u27BF]\uFE0F?)*|[\U0001F1E6-\U0001F1FF]{2}")
KNOWN = ("😂🤣😭😍🥰😎🤔😅😊😉😘😏😒😔😢😡🤯🥲🥹😳🙄😱🤩😴🤫🤡💀👻🤖👀🧠💪🙏👏🙌👍👎👊✌🤞🤙👌👇👆👉👈💅🫡🫶🫠❤🧡💛💚💙💜🖤🤍💔💕💖💘💯💥💫✨⭐🌟🔥⚡💧🌈☀🌙🎉🎊🎁🏆🥇🎯🚀✈🚗🏠💰💵💸💳📈📉📊"
         "💡🔔📢📌📍📎✂📝📚📖📅⏰⏳⌛🔒🔑🔍🔗💻🖥📱☎📷🎥🎬🎧🎤🎵🎶🎮🕹🍕🍔☕🍿🍎🌹🌸🌍🐐🐍🦁🐶🐱✅❌❗❓⚠🚫➡⬅⬆⬇💎👑🛑🆓🔴🟢🟡🔵⚪⚫")


# ---- reading ---------------------------------------------------------------------------------------------------------
@lru_cache(maxsize=1)
def reader():
    """Finds and reads lines of text in a picture. Finding is quick, reading is not: every line is read once."""
    from rapidocr import LangRec, ModelType, OCRVersion, RapidOCR

    return RapidOCR(params={"Global.log_level": "error", "Global.use_cls": False, "Global.model_root_dir": str(models_dir() / "rapidocr"), "Det.ocr_version": OCRVersion.PPOCRV5,
                            "Det.model_type": ModelType.MOBILE, "Rec.ocr_version": OCRVersion.PPOCRV5, "Rec.model_type": ModelType.SERVER, "Rec.lang_type": LangRec.CH})


def boxes(img: np.ndarray) -> list[tuple[float, float, float, float]]:
    """(x, y, x2, y2), 0..1, of every line of text in a picture (blue green red)."""
    o = reader()(img, use_det=True, use_cls=False, use_rec=False)
    h, w = img.shape[:2]
    return [] if o.boxes is None else [(float(b[:, 0].min() / w), float(b[:, 1].min() / h), float(b[:, 0].max() / w), float(b[:, 1].max() / h)) for b in np.asarray(o.boxes)]


def read(img: np.ndarray) -> tuple[str, float]:
    o = reader()(img, use_det=False, use_cls=False, use_rec=True)
    t = (o.txts or ("",))[0]
    t = "".join(chr(ord(c) - 0xFEE0) if 0xFF01 <= ord(c) <= 0xFF5E else c for c in t).replace("\u3000", " ")  # wide signs
    return " ".join(t.split()), float((o.scores or (0.0,))[0])


def follow(seen: list[list[tuple]], times: list[float], step: float) -> list[dict]:
    """Lines that stand in the same place in one picture after the other: {box, i, j} (first and last picture)."""
    out: list[dict] = []
    for k, L in enumerate(seen):
        for q in L:
            def like(o):
                r = o["box"]
                return abs(r[1] - q[1]) < .006 and abs(r[3] - q[3]) < .008 and min(r[2], q[2]) - max(r[0], q[0]) > .5 * max(r[2] - r[0], q[2] - q[0])
            old = next((o for o in out if k - o["j"] <= 2 and like(o)), None)
            if old:
                old["all"].append(q)
                old["j"] = k
                old["box"] = tuple(statistics.median(v) for v in zip(*old["all"]))
            else:
                out.append({"box": q, "all": [q], "i": k, "j": k})
    return [o for o in out if len(o["all"]) >= max(2, .5 * (o["j"] - o["i"] + 1)) or len(times) < 4]


# ---- measuring -------------------------------------------------------------------------------------------------------
def shape(P: np.ndarray, lh: float) -> dict | None:
    """The lettering in a piece of the picture. P: n pictures of it, red green blue; lh: how high a line is.
    {cov: how much of each pixel is letter, fill, outline, ow, calm: what never changes}"""
    F = P.astype(np.float32)
    mid = np.median(F, 0)
    calm = np.percentile(np.abs(F - mid).max(3), 85, axis=0) < CALM
    if len(P) < 3 or calm.mean() > .75:  # the picture behind it stands still as well
        return still_shape(mid, lh)
    px = mid[calm]
    if len(px) < 40:
        return None
    _, lab, C = cv2.kmeans(px, min(4, len(px) // 10), None, (3, 25, .5), 3, cv2.KMEANS_PP_CENTERS)
    n = np.bincount(lab.ravel(), minlength=len(C)) / len(px)
    order = [k for k in np.argsort(-n) if n[k] > .06]
    best = None
    for k in order[:4]:  # the fill: solid, bright or strong, and closed in by what is around it
        m = np.zeros(calm.shape, bool)
        m[calm] = lab.ravel() == k
        m = cv2.morphologyEx(m.astype(np.uint8), cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8)) > 0
        depth = cv2.distanceTransform(m.astype(np.uint8), cv2.DIST_L2, 3)
        thick = float(np.percentile(depth[m], 90)) if m.any() else 0
        ring = (cv2.dilate(m.astype(np.uint8), np.ones((5, 5), np.uint8)) > 0) & ~m
        c = C[k]
        closed = float((np.abs(mid[ring] - c).max(1) > 60).mean()) if ring.any() else 0
        other = [j for j in order if j != k and np.abs(C[j] - c).max() > 70]
        round_ = max((float((np.abs(mid[ring] - C[j]).max(1) < 60).mean()), j) for j in other) if other and ring.any() else (0.0, -1)
        s = closed + .5 * round_[0] + .25 * float(c.max()) / 255 + min(.4, thick / lh * 3)
        if best is None or s > best[0]:
            best = (s, k, round_)
    if best is None:
        return None
    fill = C[best[1]]
    edge = C[best[2][1]] if best[2][0] > .45 else None
    far = np.percentile(np.linalg.norm(F - fill, axis=3), 85, axis=0)
    cov = np.clip(1 - far / (float(np.linalg.norm(edge - fill)) if edge is not None else 150.0) * 1.05, 0, 1)
    cov[cv2.dilate((cov > .5).astype(np.uint8), np.ones((5, 5), np.uint8)) == 0] = 0
    return finish(cov, mid, calm, fill, edge, lh)


def on_plain(mid: np.ndarray, lh: float) -> dict | None:
    """Letters of one colour on a ground of one colour, a black bar for example: how far a pixel has gone from the one to the other is how much of it is letter."""
    ground = np.median(mid.reshape(-1, 3), 0)
    d = np.linalg.norm(mid - ground, axis=2)
    off = (d < 20).mean(1) < .3  # the picture that begins right below the words
    mid = np.where(off[:, None, None], ground, mid).astype(np.float32)
    d[off] = 0
    if (d < 20).mean() < .5 or (d > 60).sum() < 30:
        return None
    fill = np.median(mid[d > .9 * np.percentile(d[d > 60], 90)], 0)  # not the soft edge: on small letters there is more of it than of the letter itself
    way = fill - ground
    cov = (mid - ground) @ way / float(way @ way)
    aside = np.linalg.norm(mid - ground - cov[..., None] * way, axis=2)
    if float(np.linalg.norm(way)) < 90 or (aside[d > 60] > 40).mean() > .1:  # more than two colours: an outline, an emoji, a picture
        return None
    return finish(np.clip(cov, 0, 1).astype(np.float32), mid, np.ones(cov.shape, bool), fill, None, lh)


def still_shape(mid: np.ndarray, lh: float) -> dict | None:
    """The same from a single picture: colours split it."""
    if (easy := on_plain(mid, lh)) is not None:
        return easy
    from ..analyzers import fontmatch
    from ..analyzers.textstyle import fill_and_stroke, glyph_mask

    img = mid.astype(np.uint8)
    fill, edge = fill_and_stroke(img, "", lh)
    if fill is None:
        return None
    m = glyph_mask(img, fill, lh, stroke=edge)
    cov = fontmatch.coverage(img, m, fill, lh, backdrop=edge)
    return finish(cov, mid, np.ones(cov.shape, bool), np.asarray(fill, np.float32), None if edge is None else np.asarray(edge, np.float32), lh)


def finish(cov, mid, calm, fill, edge, lh) -> dict | None:
    n, lab, st, _ = cv2.connectedComponentsWithStats((cov > .3).astype(np.uint8), connectivity=8)
    core = cov > .6
    solid, sure = np.bincount(lab[core], minlength=n), np.bincount(lab[core & calm], minlength=n)
    keep = (solid > 4) & (sure > .55 * solid) & (st[:, 3] < 1.8 * lh) & (st[:, 1] > 0) & (st[:, 1] + st[:, 3] < cov.shape[0])  # a letter is as high as a line and does not go on outside
    keep[0] = False
    cov = np.where(cv2.dilate(keep[lab].astype(np.uint8), np.ones((3, 3), np.uint8)) > 0, cov, 0).astype(np.float32)
    if (cov > .5).sum() < 30:
        return None
    ow, box = 0.0, None
    if edge is not None:
        out = cv2.distanceTransform((cov < .5).astype(np.uint8), cv2.DIST_L2, 3)
        ring = calm & (np.abs(mid - edge).max(2) < 60) & (cov < .3)
        if ring.any():
            ow = float(np.percentile(out[ring & (out < .5 * lh)], 80)) if (ring & (out < .5 * lh)).any() else 0.0
            for k in range(1, int(ow) + 1) if ow > .12 * lh else ():  # dark hair behind the words is no part of their edge: an edge is there all the way round
                at = (out > k - .5) & (out <= k + .5)
                if at.any() and ring[at].mean() < .8:
                    ow = min(ow, max(1.0, k - .5))
                    break
            ys, xs = np.nonzero(ring)
            whole = (ys.max() - ys.min()) * (xs.max() - xs.min())
            if whole and ((cov > .3) | ring)[ys.min():ys.max() + 1, xs.min():xs.max() + 1].mean() > .86:  # a plate behind the words
                box, ow = [round(float(v) / 255, 3) for v in edge], 0.0
    c = lambda v: [round(float(q) / 255, 3) for q in v]  # noqa: E731
    return {"cov": cov, "fill": c(fill), "outline": c(edge) if ow else None, "ow": ow, "box": box, "calm": calm, "mid": mid}


def rows(cov: np.ndarray, lh: float) -> list[tuple[int, int]]:
    """Where the lines of text are, from top to bottom."""
    on = np.convolve((cov > .5).sum(1) > 0, np.ones(max(1, int(lh * .06))), "same") > 0
    e = np.flatnonzero(np.diff(np.concatenate([[0], on.astype(int), [0]])))
    return [(int(a), int(b)) for a, b in zip(e[::2], e[1::2]) if b - a > .3 * lh]


def clean(cov: np.ndarray) -> np.ndarray:
    """Black letters on white, for the reader."""
    ys, xs = np.nonzero(cov > .4)
    c = cov[ys.min():ys.max() + 1, xs.min():xs.max() + 1]
    p = max(8, int(.3 * c.shape[0]))
    c = np.pad(c, ((p, p), (2 * p, 2 * p)))
    k = 64 / c.shape[0]
    g = 255 - (cv2.resize(c, None, fx=k, fy=k, interpolation=cv2.INTER_AREA if k < 1 else cv2.INTER_CUBIC).clip(0, 1) * 255).astype(np.uint8)
    return cv2.cvtColor(g, cv2.COLOR_GRAY2BGR)


def holds(P: np.ndarray, s: dict) -> np.ndarray:
    """In which of the pictures this lettering is there."""
    core = s["cov"] > .7
    fill = np.asarray(s["fill"], np.float32) * 255
    hit = np.stack([(np.abs(f[core].astype(np.float32) - fill).max(1) < 48).mean() for f in P]) > .8
    if s.get("outline") or s.get("box"):  # white letters on a white wall look like they are always there: their edge does not
        edge = np.asarray(s.get("outline") or s["box"], np.float32) * 255
        ring = (cv2.dilate(core.astype(np.uint8), np.ones((5, 5), np.uint8)) > 0) & (s["cov"] < .1) & s["calm"]
        if ring.sum() > 20:
            hit &= np.stack([(np.abs(f[ring].astype(np.float32) - edge).max(1) < 70).mean() for f in P]) > .6
    else:
        ring = (cv2.dilate(core.astype(np.uint8), np.ones((9, 9), np.uint8)) > 0) & (s["cov"] < .1)
        hit &= np.stack([(np.abs(f[ring].astype(np.float32) - fill).max(1) > 40).mean() for f in P]) > .5
    return hit


def emojis(s: dict, lh: float) -> list[dict]:
    """Coloured pictures that stand among the letters: {x0, y0, x1, y1, a (how much of each pixel)}"""
    letters = cv2.dilate((s["cov"] > .3).astype(np.uint8), np.ones((3, 3), np.uint8)) > 0
    m = s["mid"]
    strong = m.max(2) - m.min(2) > 70
    on = cv2.morphologyEx((s["calm"] & strong & ~letters).astype(np.uint8), cv2.MORPH_CLOSE, np.ones((max(3, int(lh * .12)) | 1,) * 2, np.uint8))
    n, lab, st, _ = cv2.connectedComponentsWithStats(on)
    out = []
    for k in range(1, n):
        x, y, w, h, area = st[k]
        if not (.45 * lh < h < 1.9 * lh and .5 < w / h < 2.0 and area > .4 * w * h):
            continue
        p = max(2, int(.06 * h))
        x0, y0, x1, y1 = max(0, x - p), max(0, y - p), min(m.shape[1], x + w + p), min(m.shape[0], y + h + p)
        a = (lab[y0:y1, x0:x1] == k).astype(np.uint8)
        c, _ = cv2.findContours(a, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
        a = cv2.drawContours(np.zeros_like(a), c, -1, 1, -1)  # eyes and mouths are part of it
        a = cv2.GaussianBlur(cv2.erode(a, np.ones((3, 3), np.uint8)).astype(np.float32), (0, 0), .8)
        out.append({"x0": x0, "y0": y0, "x1": x1, "y1": y1, "a": a})
    return out


@lru_cache(maxsize=1)
def _known() -> tuple[list[str], np.ndarray]:
    from . import vision

    L = EMOJI.findall(KNOWN)
    return L, vision.embed([_on_grey(emoji(c, 120)) for c in L])


def _on_grey(im: np.ndarray) -> np.ndarray:
    a = im[..., 3:].astype(np.float32) / 255
    q = im[..., 2::-1].astype(np.float32) * a + 90 * (1 - a)
    n = max(q.shape[:2]) + 12
    out = np.full((n, n, 3), 90, np.uint8)
    y, x = (n - q.shape[0]) // 2, (n - q.shape[1]) // 2
    out[y:y + q.shape[0], x:x + q.shape[1]] = q
    return out


def which(im: np.ndarray) -> str:
    """The emoji that looks the most like this picture (red green blue alpha)."""
    from . import vision

    L, E = _known()
    mine = _on_grey(im)
    hue = lambda p: cv2.calcHist([cv2.cvtColor(p, cv2.COLOR_BGR2HSV)], [0, 1], (cv2.inRange(p, (0, 0, 0), (88, 88, 88)) | cv2.inRange(p, (92, 92, 92), (255, 255, 255))), [18, 4], [0, 180, 0, 256])  # noqa: E731
    h = hue(mine)
    small = lambda p: (lambda q: (q - q.mean()) / (q.std() + 1e-3))(cv2.resize(p, (28, 28), interpolation=cv2.INTER_AREA).astype(np.float32))  # noqa: E731
    m = small(mine)
    same = []
    for c in L:
        p = _on_grey(emoji(c, 120))
        same.append(.12 * cv2.compareHist(cv2.normalize(h, None, 1, 0, cv2.NORM_L1), cv2.normalize(hue(p), None, 1, 0, cv2.NORM_L1), cv2.HISTCMP_INTERSECT) + .25 * float((m * small(p)).mean()))
    c = L[int(np.argmax(E @ vision.embed([mine])[0] + np.array(same)))]
    if c == "❤":  # a broken one is the same but for the crack
        h, w = im.shape[:2]
        mid = im[int(.25 * h):int(.7 * h), int(.3 * w):int(.7 * w), :3].astype(np.int16)
        if (mid.max(2) - mid.min(2) < 90).mean() > .06:
            return "💔"
    return c


LONG = 8  # a line this many times as wide as high is squeezed by the reader, and words get lost


def read_long(cov: np.ndarray) -> tuple[str, float]:
    """Reads one line of lettering. A long one is read in pieces as well, cut between its words; the surer of the two counts."""
    t, sure = read(clean(cov))
    ys, xs = np.nonzero(cov > .4)
    if not len(xs):
        return t, sure
    c = cov[ys.min():ys.max() + 1, xs.min():xs.max() + 1]
    h, w = c.shape
    if w <= LONG * h:
        return t, sure
    e = np.flatnonzero(np.diff(np.concatenate([[0], (c > .4).any(0).astype(int), [0]])))
    gaps = list(zip(e[1::2], e[2::2]))
    usual = float(np.median([b - a for a, b in gaps])) if gaps else 0
    cuts = [int(a + b) // 2 for a, b in gaps if b - a > max(.13 * h, 1.6 * usual)]
    x, got = 0, []
    while x < w:
        fit = [k for k in cuts if x < k <= x + LONG * h]
        y = w if w - x <= LONG * h or not fit else fit[-1]
        got.append(read(clean(c[:, x:y])) if (c[:, x:y] > .4).any() else ("", 1.0))
        x = y
    if len(got) > 1 and all(q[0] for q in got) and min(q[1] for q in got) > sure:
        return " ".join(q[0] for q in got), min(q[1] for q in got)
    return t, sure


def line(s: dict, y0: int, y1: int, lh: float) -> list[tuple[int, int, str, np.ndarray | None]]:
    """What stands in one line, from left to right: (x, x2, text, None) or (x, x2, emoji, its picture)."""
    cov = s["cov"].copy()
    E = [q for q in s.get("emoji", []) if y0 < (q["y0"] + q["y1"]) / 2 < y1]
    for q in E:
        cov[q["y0"]:q["y1"], q["x0"]:q["x1"]] = 0
    cov = cov[y0:y1]
    cuts = [0, *sorted(v for q in E for v in (q["x0"], q["x1"])), cov.shape[1]]
    out: list = [(q["x0"], q["x1"], which(p := np.dstack([s["mid"][q["y0"]:q["y1"], q["x0"]:q["x1"]], q["a"] * 255]).clip(0, 255).astype(np.uint8)), (p, q["y0"], q["y1"])) for q in E]
    for a, b in zip(cuts[::2], cuts[1::2]):
        part = cov[:, a:b]
        cols = np.flatnonzero((part > .5).any(0))
        if len(cols) < 3 or (part > .5).sum() < .006 * lh * lh:
            continue
        x, u = a + int(cols[0]), a + int(cols[-1]) + 1
        rs = np.flatnonzero((part > .5).any(1))
        tall = rs[-1] - rs[0] + 1
        if tall < .28 * lh and u - x > 1.3 * tall:  # too flat for the reader
            out.append((x, u, "-", None))
            continue
        t, sure = read_long(part)
        if t and sure > .55:
            out.append((x, u, t, None))
    return sorted(out, key=lambda q: q[0])


def measure(P: np.ndarray, box: tuple, wh: tuple[int, int], top: int = 0, span: tuple[float, float] | None = None) -> list[dict]:
    """Where the lines of text are in a piece of the picture, P: pictures of its whole width, from the height top down. span: from
    where to where the whole line goes, when only a part of it is in the box. Not read yet: that is the slow part."""
    W, H = wh
    lh = (box[3] - box[1]) * H
    if lh > 1.5 * (box[2] - box[0]) * W:  # signs one under the other are found as one: 1. 2. 3.
        lh = (box[2] - box[0]) * W
    u, v = span or (box[0], box[2])
    x0, x1 = int(max(0, u * W - 1.6 * lh)), int(min(W, v * W + 3.2 * lh))  # an emoji or a dash at the end is not found as text
    s = shape(P[:, :, x0:x1], lh)
    if s is None:
        return []
    s["emoji"] = emojis(s, lh)
    out = []
    for a, b in rows(s["cov"], lh):
        if not box[1] * H < top + (a + b) / 2 < box[3] * H:  # the line above or below it: that has a box of its own
            continue
        on = (s["cov"][a:b] > .5).any(0)
        for q in s["emoji"]:
            if a < (q["y0"] + q["y1"]) / 2 < b:
                on[q["x0"]:q["x1"]] = True
        cols = np.flatnonzero(on)
        gaps = np.flatnonzero(np.diff(cols) > 1.3 * lh)
        runs = [(int(cols[i]), int(cols[j - 1]) + 1) for i, j in zip([0, *(gaps + 1)], [*(gaps + 1), len(cols)])] if len(cols) else []
        runs = [q for q in runs if x0 + q[1] > box[0] * W and x0 + q[0] < box[2] * W]
        if runs and runs[-1][1] - runs[0][0] > 2:
            out.append({"x0": x0 + runs[0][0], "x1": x0 + runs[-1][1], "y0": a, "y1": b, "s": s, "off": x0, "lh": lh})
    return out


def written(r: dict) -> bool:
    """Reads a line. False: there is nothing to read in it."""
    s = {**r["s"], "cov": r["s"]["cov"].copy()}
    s["cov"][:, :max(0, r["x0"] - r["off"])] = 0
    s["cov"][:, r["x1"] - r["off"]:] = 0
    s["emoji"] = [q for q in s["emoji"] if r["x0"] - r["off"] <= q["x0"] + 2 and q["x1"] - 2 <= r["x1"] - r["off"]]
    L = line(s, r["y0"], r["y1"], r["lh"])
    if not any(any(c.isalnum() for c in t) and p is None for _, _, t, p in L):
        return False
    r.update(x0=r["off"] + L[0][0], x1=r["off"] + L[-1][1], parts=[(r["off"] + u, r["off"] + v, t, p) for u, v, t, p in L])
    return True


# ---- the whole reel --------------------------------------------------------------------------------------------------
def find(video: Path, probe, tell=lambda f, m="": None, rest: list | None = None) -> list[dict]:
    """The lines of text that stand on the reel, measured: {parts, x0, x1, y0, y1 (pixels), a, b (seconds), whole, s}.
    rest: gets what else is written there, [(seconds, its words)], from a few pictures: captions come and go with the voice."""
    W, H, fps, n = probe.width, probe.height, probe.fps, probe.frame_count
    many = max(6, min(48, int(probe.duration * 2)))
    at = sorted({int((k + .5) * n / many) for k in range(many)})
    F = grab_frames(video, W, H, at)
    at = [k for k in at if k in F]
    A = np.stack([F.pop(k) for k in at])
    k = min(1.0, 1280 / max(W, H))
    seen = []
    for i, f in enumerate(A):
        seen.append(boxes(cv2.cvtColor(cv2.resize(f, None, fx=k, fy=k, interpolation=cv2.INTER_AREA), cv2.COLOR_RGB2BGR)))
        tell(.45 * (i + 1) / len(A), "looking for text")
    todo = sorted(follow(seen, at, n / many), key=lambda q: -len(q["all"]) * (q["box"][2] - q["box"][0]))
    out: list[dict] = []
    for i, q in enumerate(todo):
        tell(.45 + .3 * i / len(todo), "reading the text")
        x, y, u, v = q["box"]
        if q["j"] - q["i"] < 1 or any(o["i"] <= q["i"] + 1 and o["j"] >= q["j"] - 1 and min(v * H, o["Y1"]) - max(y * H, o["Y0"]) > .5 * (v - y) * H and min(u * W, o["x1"]) - max(x * W, o["x0"]) > .3 * (u - x) * W for o in out):
            continue
        lh = min(v - y, (u - x) * W / H)
        a, b = int(max(0, (y - 1.1 * lh) * H)), int(min(H, (v + 1.1 * lh) * H))
        row = [o["box"] for o in todo if o["i"] <= q["j"] and o["j"] >= q["i"] and min(v, o["box"][3]) - max(y, o["box"][1]) > .6 * (v - y) and max(x, o["box"][0]) - min(u, o["box"][2]) < 1.5 * lh * H / W]
        L = measure(A[q["i"]:q["j"] + 1, a:b], q["box"], (W, H), a, (min(o[0] for o in row), max(o[2] for o in row)))  # one line is often found in two halves
        for r in L:
            s = r["s"]
            piece = {**s, "cov": np.where((np.arange(s["cov"].shape[0]) >= r["y0"])[:, None] & (np.arange(s["cov"].shape[0]) < r["y1"])[:, None] & (np.arange(s["cov"].shape[1]) >= r["x0"] - r["off"]) & (np.arange(s["cov"].shape[1]) < r["x1"] - r["off"]), s["cov"], 0)}
            hit = holds(A[:, a:b, r["off"]:r["off"] + s["cov"].shape[1]], piece)
            i0, i1 = q["i"], q["j"]
            if hit[i0:i1 + 1].mean() < .6:  # the words change: captions, or nothing that stands
                continue
            while i0 and hit[max(0, i0 - 2):i0].any():
                i0 -= 1
            while i1 < len(at) - 1 and hit[i1 + 1:i1 + 3].any():
                i1 += 1
            r.update(i=i0, j=i1, Y0=a + r["y0"], Y1=a + r["y1"], top=a, piece=piece)
            if not any(o["i"] <= i1 and o["j"] >= i0 and min(r["Y1"], o["Y1"]) - max(r["Y0"], o["Y0"]) > .5 * (r["Y1"] - r["Y0"]) and min(r["x1"], o["x1"]) - max(r["x0"], o["x0"]) > 0 for o in out) and written(r):
                out.append(r)
    for r in out:
        s = r["piece"]
        h, w = s["cov"].shape
        def there(ks, r=r, s=s, h=h, w=w):
            G = grab_frames(video, W, H, ks)
            ks = [k for k in ks if k in G]
            return dict(zip(ks, holds(np.stack([G[k][r["top"]:r["top"] + h, r["off"]:r["off"] + w] for k in ks]), s))) if ks else {}
        a, b = 0, n
        if r["i"]:
            g = there(list(range(at[r["i"] - 1], at[r["i"]] + 1)))
            a = min((k for k, x in g.items() if x), default=at[r["i"]])
        if r["j"] < len(at) - 1:
            g = there(list(range(at[r["j"]], at[r["j"] + 1] + 1)))
            b = max((k for k, x in g.items() if x), default=at[r["j"]]) + 1
        r.update(a=a / fps, b=b / fps, whole=b - a > .9 * n)
    if rest is not None:
        for i in sorted({int(v) for v in np.linspace(0, len(A) - 1, 14)}):
            t, words = at[i] / fps, []
            big = [q for q in sorted(seen[i], key=lambda q: (q[0] - q[2]) * (q[3] - q[1])) if .012 < q[3] - q[1] < .2 and (q[2] - q[0]) * W > .06 * min(W, H)]
            for x, y, u, v in big[:3]:
                if any(min(v * H, o["Y1"]) - max(y * H, o["Y0"]) > .4 * (v - y) * H and min(u * W, o["x1"]) > max(x * W, o["x0"]) for o in out):
                    continue
                p = .15 * (v - y) * H
                words += read(cv2.cvtColor(A[i][int(max(0, y * H - p)):int(v * H + p), int(max(0, x * W - p)):int(u * W + p)], cv2.COLOR_RGB2BGR))[0].split()
            if words:
                rest.append((t, words))
    return no_captions(out, probe)


def no_captions(L: list[dict], probe) -> list[dict]:
    """Without the lines that follow each other in one place every second or two: those are captions."""
    out = []
    for r in L:
        long = r["b"] - r["a"]
        near = [o for o in L if o is not r and abs(o["Y0"] - r["Y0"]) < .05 * probe.height and (o["b"] <= r["a"] + .1 or o["a"] >= r["b"] - .1)]
        if r["whole"] or long >= 2.6 or len(near) < 3:
            out.append(r)
    return out


def typeface(q: tuple[list[str], np.ndarray]):
    """The typeface of a line. The search goes through thousands of them, so it looks at the longest words only; the whole line decides between the best."""
    from ..analyzers import fontmatch

    spells, c = q
    on = np.flatnonzero((c > .4).any(0))
    gaps = sorted(np.flatnonzero(np.diff(on) > 1), key=lambda k: on[k] - on[k + 1])
    W = spells[0].split()
    parts = [(spells, c)]
    if len(W) > 2 and len(gaps) >= len(W) - 1:
        cut = sorted(gaps[:len(W) - 1])
        edge = [0, *(int(on[k]) + 1 for k in cut), c.shape[1]]
        words = [([w], fontmatch.ink_crop(c[:, x:y])[0]) for w, x, y in zip(W, edge, edge[1:])]
        parts = sorted((x for x in words if x[0][0].isalnum()), key=lambda x: -len(x[0][0]))[:2] or parts
    faces = {}
    for t, p in parts:
        k = min(1.0, 34 / p.shape[0], 440 / p.shape[1])
        for g in fontmatch.match([(t, cv2.resize(p, None, fx=k, fy=k, interpolation=cv2.INTER_AREA))]):
            faces[g.face.path] = g.face
    return max((f for f in (fontmatch.best_spelling_fit(x, [q], precise=True) for x in faces.values()) if f), key=lambda f: f.score, default=None)


def blocks(L: list[dict], wh: tuple[int, int], folder: Path) -> list[dict]:
    """Lines that belong together become one text, with one typeface."""
    from ..analyzers import fontmatch

    W, H = wh
    L = sorted(L, key=lambda r: (r["Y0"], r["x0"]))
    G: list[list[dict]] = []
    for r in L:
        big = r["Y1"] - r["Y0"]
        near = next((g for g in G if abs(g[-1]["a"] - r["a"]) < .15 and abs(g[-1]["b"] - r["b"]) < .15 and 0 < r["Y1"] - g[-1]["Y1"] < 2.4 * max(big, g[-1]["Y1"] - g[-1]["Y0"])
                     and np.abs(np.subtract(g[-1]["s"]["fill"], r["s"]["fill"])).max() < .15 and max(big, g[-1]["Y1"] - g[-1]["Y0"]) < 1.45 * min(big, g[-1]["Y1"] - g[-1]["Y0"])
                     and min(abs(g[-1]["x0"] - r["x0"]), abs(g[-1]["x1"] - r["x1"]), abs(g[-1]["x0"] + g[-1]["x1"] - r["x0"] - r["x1"]) / 2) < .016 * W
                     and (len(g) < 2 or .66 < (r["Y1"] - g[-1]["Y1"]) / max(1, g[-1]["Y1"] - g[-2]["Y1"]) < 1.52)), None)
        if near:
            near.append(r)
        else:
            G.append([r])
    out, faces = [], []
    for g in sorted(G, key=lambda g: g[0]["x0"] - g[0]["x1"]):  # the longest line tells the most about the letters
        fits = []
        for r in g:
            for u, v, t, p in r["parts"]:
                if p is None and any(c.isalnum() for c in t):
                    c = r["s"]["cov"][r["y0"]:r["y1"], u - r["off"]:v - r["off"]]
                    c, _ = fontmatch.ink_crop(c)
                    fits.append(([t, t.replace("'", "\u2019")] if "'" in t else [t], c))
        fits.sort(key=lambda q: -q[1].shape[1])
        f = max((q for face in faces if (q := fontmatch.best_spelling_fit(face, fits[:1], precise=True))), key=lambda q: q.score, default=None)
        if f is None or f.score < .8:  # texts of one reel mostly share their typeface: only another one is searched for
            f = typeface(fits[0])
            if f is None or f.score < .5:
                continue
            faces.append(f.face)
        lead = fits[0][0][0]
        size = f.size
        base, X = [], []
        pics: dict[str, list] = {}
        for r in g:
            words = [(u, v, t) for u, v, t, p in r["parts"] if p is None]
            t0 = words[0][2] if words else lead
            ink = fontmatch.ink_crop(fontmatch.render(f.face.path, t0, size, f.tracking_px)[0])
            pen = fontmatch.render(f.face.path, t0, size, f.tracking_px)[1]
            c = r["s"]["cov"][r["y0"]:r["y1"], words[0][0] - r["off"]:words[0][1] - r["off"]] if words else None
            top = fontmatch.ink_crop(c)[1][1] if c is not None else 0
            base.append(r["Y0"] + top + pen[1] - ink[1][1])
            X.append((r["x0"], r["x1"]))
            for j, (u, v, t, p) in enumerate(r["parts"]):
                if p is not None and t not in pics:
                    left = (u - r["parts"][j - 1][1]) / size - fontmatch._advances(f.face.path, " ", 100)[0] / 100 if j else .03
                    folder.mkdir(parents=True, exist_ok=True)
                    im, y0, y1 = p
                    file = folder / f"emoji-{'-'.join(f'{ord(q):x}' for q in t)}.png"
                    cv2.imwrite(str(file), cv2.cvtColor(im, cv2.COLOR_RGBA2BGRA))
                    pics[t] = [str(file), round((v - u) / size, 3), round((y1 - y0) / size, 3), round((r["top"] + y1 - base[-1]) / size, 3), round(float(np.clip(left, 0, .8)), 3)]
        lines = []
        for r in g:
            t = ""
            for k, (u, v, q, _p) in enumerate(r["parts"]):
                t += (" " if k and u - r["parts"][k - 1][1] > .12 * size else "") + q
            lines.append(re.sub(r"(?<=\w)'(?=\w)", "\u2019", t))
        al = "l"
        if len(g) > 1:
            spread = {"l": np.ptp([a for a, _ in X]), "r": np.ptp([b for _, b in X]), "c": np.ptp([(a + b) / 2 for a, b in X])}
            al = min(spread, key=lambda k: spread[k] + (k != "l") * .002 * W)
        elif abs((X[0][0] + X[0][1]) / 2 - W / 2) < .03 * W:
            al = "c"
        x = {"l": np.median([a for a, _ in X]), "r": np.median([b for _, b in X]), "c": np.median([(a + b) / 2 for a, b in X])}[al]
        s = g[0]["s"]
        whole = all(r["whole"] for r in g)
        out.append(dict(id=f"t{len(out) + 1}", t="\n".join(lines), x=round(float(x) / W, 4), y=round(base[0] / H, 4), size=round(size / W, 4),
                        gap=round(float(np.median(np.diff(base))) / W, 4) if len(base) > 1 else round(size * 1.18 / W, 4), track=round(f.tracking_px / size, 4), al=al,
                        font=f.face.path, fill=s["fill"], outline=s["outline"], ow=round(float(np.median([r["s"]["ow"] for r in g])) / size, 4), box=s["box"], pics=pics,
                        a=0.0 if whole else round(g[0]["a"], 3), b=None if whole else round(g[0]["b"], 3), whole=whole, sure=round(float(f.score), 3)))
    return out


def texts(video: Path, probe, folder: Path, tell=lambda f, m="": None, side: list[tuple[float, float]] = (), rest: list | None = None) -> list[dict]:
    """All of it: what stands on this reel, ready to be written on another video. side: from when to when a clip of somebody else is shown.
    What is written only there belongs to that clip."""
    L = [r for r in find(video, probe, tell, rest) if r["whole"] or not any(a - .12 <= r["a"] and r["b"] <= b + .12 for a, b in side)]
    tell(.8, "finding the letters")
    return sorted(blocks(L, (probe.width, probe.height), folder), key=lambda d: (d["a"], d["y"]))


# ---- writing ---------------------------------------------------------------------------------------------------------
@lru_cache(maxsize=256)
def _font(path: str, size: float):
    from PIL import ImageFont

    return ImageFont.truetype(path, size)


def emoji(c: str, size: int, pics: dict | None = None) -> np.ndarray:
    """An emoji as a picture (red green blue alpha): the one of the reel, else the one of this computer."""
    from PIL import Image, ImageDraw

    p = (pics or {}).get(c)
    if p and Path(p[0]).is_file():
        im = cv2.cvtColor(cv2.imdecode(np.fromfile(p[0], np.uint8), cv2.IMREAD_UNCHANGED), cv2.COLOR_BGRA2RGBA)
        return cv2.resize(im, (max(1, round(p[1] * size)), max(1, round(p[2] * size))), interpolation=cv2.INTER_AREA if im.shape[1] > p[1] * size else cv2.INTER_CUBIC)
    path = next((q for q in (Path("C:/Windows/Fonts/seguiemj.ttf"), Path("/System/Library/Fonts/Apple Color Emoji.ttc"), Path("/usr/share/fonts/truetype/noto/NotoColorEmoji.ttf")) if q.is_file()), None)
    if path is None:
        return np.zeros((size, size, 4), np.uint8)
    im = Image.new("RGBA", (400, 300))
    ImageDraw.Draw(im).text((60, 60), c, font=_font(str(path), 109), embedded_color=True)
    a = np.asarray(im)
    ys, xs = np.nonzero(a[..., 3])
    if not len(ys):
        return np.zeros((size, 1, 4), np.uint8)
    a = a[ys.min():ys.max() + 1, xs.min():xs.max() + 1]
    k = size * 1.02 / a.shape[0]
    return cv2.resize(a, None, fx=k, fy=k, interpolation=cv2.INTER_AREA)


def split(t: str) -> list[tuple[str, bool]]:
    """[(piece, is it an emoji)]"""
    out, at = [], 0
    for m in EMOJI.finditer(t):
        if m.start() > at:
            out.append((t[at:m.start()], False))
        out.append((m.group(), True))
        at = m.end()
    if at < len(t):
        out.append((t[at:], False))
    return out


def _pic(d: dict, c: str) -> list:
    """[file, width, height, how far below the line, room before it] of an emoji in a text."""
    p = (d.get("pics") or {}).get(c) or ["", 1.08, 1.02, .14, .03]
    return [*p, .03][:5]


def wide(t: str, d: dict, size: float) -> float:
    """How wide a line is, in pixels."""
    f = _font(d["font"], size)
    w = 0.0
    for q, em in split(t):
        w += (_pic(d, q)[1] + _pic(d, q)[4] + .03) * size if em else f.getlength(q) + len(q) * d.get("track", 0) * size
    return w


def fitted(d: dict, W: int) -> float:
    """The size of the letters in pixels: as measured, smaller only when a line would leave the picture."""
    size = d["size"] * W
    most = max((wide(t, d, size) for t in d["t"].split("\n")), default=0)
    x = d["x"] * W
    room = {"l": W * .97 - x, "r": x - W * .03, "c": 2 * min(x, W - x) - W * .03}[d["al"]]
    return size * min(1.0, max(.2, room / most)) if most else size


def picture(d: dict, W: int, H: int) -> tuple[np.ndarray, int, int]:
    """The text as a picture (red green blue alpha) and where its corner goes."""
    if d.get("img"):
        from . import pictures

        return pictures.drawn(d, W, H)
    from PIL import Image, ImageDraw

    K = 2  # drawn at twice the size: fine edges
    size = fitted(d, W)
    k = size / (d["size"] * W)
    f = _font(d["font"], size * K)
    ow = d.get("ow", 0) * size * K if d.get("outline") else 0
    rgb = lambda c: tuple(int(round(v * 255)) for v in c[:3]) + (255,)  # noqa: E731
    im = Image.new("RGBA", (W * K, H * K), (0, 0, 0, 0))
    D = ImageDraw.Draw(im)
    todo, faces = [], []
    asc = size * .78
    for i, t in enumerate(d["t"].split("\n")):
        y = d["y"] * H + i * d["gap"] * W * k
        w = wide(t, d, size)
        x = d["x"] * W - {"l": 0, "c": w / 2, "r": w}[d["al"]]
        if d.get("box") and t.strip():
            p = size * .28
            D.rounded_rectangle([(x - p) * K, (y - asc - p * .8) * K, (x + w + p) * K, (y + size * .24 + p * .6) * K], size * .22 * K, fill=rgb(d["box"]))
        for q, em in split(t):
            if em:
                e = emoji(q, max(8, round(size)), d.get("pics"))
                faces.append((e, round(x + _pic(d, q)[4] * size), round(y + _pic(d, q)[3] * size - e.shape[0])))
                x += wide(q, d, size)
                continue
            for j, c in enumerate(q):
                todo.append((x * K, y * K, c))
                x += _font(d["font"], size).getlength(q[j:j + 2]) - (_font(d["font"], size).getlength(q[j + 1]) if j + 1 < len(q) else 0) + d.get("track", 0) * size
    if ow:  # first every outline, then every letter: no outline over the letter before it
        for x, y, c in todo:
            D.text((x, y), c, font=f, fill=rgb(d["outline"]), stroke_width=max(1, round(ow)), stroke_fill=rgb(d["outline"]), anchor="ls")
    for x, y, c in todo:
        D.text((x, y), c, font=f, fill=rgb(d["fill"]), anchor="ls")
    a = np.asarray(im).astype(np.float32)
    a[..., :3] *= a[..., 3:] / 255
    a = cv2.resize(a, (W, H), interpolation=cv2.INTER_AREA)
    for e, x, y in faces:
        x0, y0, x1, y1 = max(0, x), max(0, y), min(W, x + e.shape[1]), min(H, y + e.shape[0])
        if x1 > x0 and y1 > y0:
            p = e[y0 - y:y1 - y, x0 - x:x1 - x].astype(np.float32)
            p[..., :3] *= p[..., 3:] / 255
            a[y0:y1, x0:x1] = p + a[y0:y1, x0:x1] * (1 - p[..., 3:] / 255)
    ys, xs = np.nonzero(a[..., 3] > .5)
    if not len(ys):
        return np.zeros((1, 1, 4), np.uint8), 0, 0
    x0, y0 = int(xs.min()), int(ys.min())
    a = a[y0:ys.max() + 1, x0:xs.max() + 1]
    a[..., :3] = a[..., :3] / np.maximum(a[..., 3:] / 255, 1e-3)
    return a.clip(0, 255).astype(np.uint8), x0, y0


def lay(bg: np.ndarray, pic: tuple[np.ndarray, int, int], alpha: float = 1.0) -> None:
    """Puts it on a picture (blue green red), in place."""
    im, x, y = pic
    h, w = im.shape[:2]
    a = im[..., 3:].astype(np.float32) / 255 * alpha
    p = bg[y:y + h, x:x + w]
    p[:] = p * (1 - a) + im[..., 2::-1] * a


def wipe(video: Path, a: int, b: int, fps: float, gone: list[dict], marks: list[list[float]], out: Path) -> None:
    """The frames a to b of a video without these texts, as a file. marks: other places to clean, [x, y, x2, y2 (0..1), from, to (seconds)]."""
    import subprocess

    from .. import ffmpeg
    from ..director.borrow import painted
    from ..probe import probe

    pr = probe(video)
    W, H, n = pr.width, pr.height, b - a
    M = np.zeros((H, W), bool)
    for d in gone:
        im, x, y = picture(d, W, H)
        M[y:y + im.shape[0], x:x + im.shape[1]] |= im[..., 3] > 20
    M = cv2.dilate(M.astype(np.uint8), np.ones((max(5, W // 120) | 1,) * 2, np.uint8)) > 0
    each = np.repeat(M[None], n, 0) if gone else np.zeros((n, H, W), bool)
    for x, y, u, v, t0, t1 in marks:
        each[max(0, round(t0 * fps) - a - 1):max(0, round(t1 * fps) - a + 2), int(max(0, y - .006) * H):int((v + .006) * H), int(max(0, x - .012) * W):int((u + .012) * W)] = True
    ys = np.flatnonzero(each.any((0, 2)))
    if not len(ys):
        raise ValueError("nothing to take out")
    y0, y1 = max(0, int(ys[0]) - 14), min(H, int(ys[-1]) + 15)

    def frames():
        p = subprocess.Popen([ffmpeg.require("ffmpeg"), "-v", "error", "-ss", f"{max(0.0, (a - .25) / fps):.4f}", "-i", str(video), "-frames:v", str(n), "-f", "rawvideo", "-pix_fmt", "bgr24", "-"], stdout=subprocess.PIPE, creationflags=ffmpeg._CREATE_NO_WINDOW)
        try:
            while len(q := p.stdout.read(W * H * 3)) == W * H * 3:
                yield np.frombuffer(q, np.uint8).reshape(H, W, 3)
        finally:
            p.stdout.close()
            p.wait()

    S = np.stack([f[y0:y1].copy() for f in frames()])
    S = painted(S, each[:len(S), y0:y1])
    out.parent.mkdir(parents=True, exist_ok=True)
    half = out.with_suffix(".part.mp4")
    e = subprocess.Popen([ffmpeg.require("ffmpeg"), "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", f"{W}x{H}", "-r", f"{fps:.5f}", "-i", "-", "-vf", "scale=out_color_matrix=bt709:out_range=tv",
                          "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709", "-c:v", "libx264", "-crf", "12", "-preset", "fast", "-pix_fmt", "yuv420p", str(half)], stdin=subprocess.PIPE, creationflags=ffmpeg._CREATE_NO_WINDOW)
    for f, q in zip(frames(), S):
        f = f.copy()
        f[y0:y1] = q
        e.stdin.write(f.tobytes())
    e.stdin.close()
    if e.wait():
        raise RuntimeError("the side clip could not be written")
    half.replace(out)
