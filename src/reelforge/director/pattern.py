"""A reel read as a score: what is on screen at every moment, where exactly, how large, in which colour, and when it comes and goes.

Everything here is measured from the picture. What was laid over the filming (a card, a logo, a screen) is found by what gives it away: it appears
at one moment, does not move by a hair while it is there, and when it goes, the same picture as before is behind it. The speaker moves, a wall does
not appear. Naming what a thing IS (a logo, a screenshot, a photo) is left to the AI, in like.py; the numbers never come from it.
"""
from __future__ import annotations

import logging
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from .. import ffmpeg

log = logging.getLogger(__name__)
RATE = 10          # looks per second for finding things; their moments are then looked up picture by picture
SIDE = 640         # the longer side while looking
GAP = 6            # looks between "before" and "there": long enough for a thing to have flown in
STEP = 22          # so much has to change (of 255) for a pixel to belong to something new
CALM = 9           # and so little it may move while it is there
LEAST = 0.0035     # of the picture: anything smaller is a speck


@dataclass
class Thing:
    """Something laid over the picture. Places are 0..1 of the picture, times are seconds of the reel."""
    a: float
    b: float
    x: float
    y: float
    w: float
    h: float
    fill: float = 1.0        # how much of its box it covers: 1 for a card, less for a free shape
    round: float = 0.0       # radius of its corners, of its shorter side
    colour: str = "#000000"  # its ground
    come: str = "cut"        # how it arrives: cut, fade, grow, left, right, up, down
    took: float = 0.0        # and how long that takes
    go: str = "cut"
    colour2: str = ""        # its ground at the lower end, when it runs from one colour into another
    calm: float = 1.0        # how much of it is plain ground
    across: bool = False     # ... from left to right instead of from top to bottom
    text: list[dict] = field(default_factory=list)      # {t, x, y, w, h, colour, font}: places are 0..1 of this thing
    pictures: list[dict] = field(default_factory=list)  # {file, x, y, w, h}: a logo or an icon, cut out of its ground
    whole: bool = False      # it fills the picture: nobody is seen meanwhile
    what: str = ""           # card, logo, screen, photo, writing, filming: said by the AI, see like.py


def frames(video: Path, a: float, b: float, w: int, h: int, rate: float) -> np.ndarray:
    """Small pictures between two moments: (n, h, w, 3), blue green red."""
    cmd = [ffmpeg.require("ffmpeg"), "-v", "error", "-ss", f"{a:.3f}", "-i", str(video), "-t", f"{max(0.05, b - a):.3f}", "-an", "-vf", f"fps={rate},scale={w}:{h}:flags=area", "-pix_fmt", "bgr24", "-f", "rawvideo", "-"]
    r = subprocess.run(cmd, stdout=subprocess.PIPE, creationflags=ffmpeg._CREATE_NO_WINDOW, check=True).stdout
    return np.frombuffer(r, np.uint8)[: len(r) // (w * h * 3) * (w * h * 3)].reshape(-1, h, w, 3)


def small(w: int, h: int, side: int = SIDE) -> tuple[int, int]:
    k = side / max(w, h)
    return round(w * k / 2) * 2, round(h * k / 2) * 2


def _wall(F: np.ndarray) -> np.ndarray:
    """The filming itself, before anything was laid over it: the first calm looks, after a fade from black."""
    lit = next((k for k in range(len(F)) if F[k].mean() > 12), 0)
    return np.median(F[lit:lit + 6], axis=0)


def _steps(F: np.ndarray, wall: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """For every look k: which pixels show something new that then stays still. (masks, how many)
    When a card leaves, the wall behind it is "new" as well: it looks as it did in the beginning, and does not count."""
    n = len(F)
    M = np.zeros((n, *F.shape[1:3]), bool)
    for k in range(2, n - GAP - 1):
        was = np.median(F[max(0, k - 3):k], axis=0)
        there = F[k + GAP - 2:k + GAP + 2].astype(np.int16)
        now = np.median(there, axis=0)
        M[k] = (np.abs(now - was).max(2) > STEP) & (np.ptp(there, axis=0).max(2) < CALM * 2) & (np.abs(now - wall).max(2) > STEP)
    return M, M.reshape(n, -1).sum(1)


def _blobs(m: np.ndarray) -> list[tuple[int, int, int, int, np.ndarray]]:
    """Solid pieces of a mask: holes and thin gaps are closed (a white word on a card belongs to the card), specks and threads are gone."""
    import cv2
    k = max(3, round(max(m.shape) / 90)) | 1
    q = cv2.morphologyEx(m.astype(np.uint8), cv2.MORPH_CLOSE, np.ones((k, k), np.uint8))
    q = cv2.morphologyEx(q, cv2.MORPH_OPEN, np.ones((k, k), np.uint8))
    n, lab, st, _ = cv2.connectedComponentsWithStats(q)
    out = []
    for i in range(1, n):
        x, y, w, h, area = st[i]
        if area > LEAST * m.size and min(w, h) > 0.03 * min(m.shape):
            out.append((int(x), int(y), int(w), int(h), lab[y:y + h, x:x + w] == i))
    return out


def _meet(p, q) -> float:
    """How much two boxes are the same one, 0 to 1."""
    x, y = max(p[0], q[0]), max(p[1], q[1])
    u, v = min(p[0] + p[2], q[0] + q[2]), min(p[1] + p[3], q[1] + q[3])
    both = max(0, u - x) * max(0, v - y)
    return both / (p[2] * p[3] + q[2] * q[3] - both)


def things(video: Path, a: float, b: float, size: tuple[int, int]) -> list[Thing]:
    """What was laid over one uncut stretch of filming."""
    w, h = small(*size)
    F = frames(video, a, b, w, h, RATE)
    if len(F) < GAP + 5:
        return []
    wall = _wall(F)
    M, many = _steps(F, wall)
    # moments at which most is new; around each the clearest look counts
    peaks, k = [], 0
    floor = LEAST * w * h
    while k < len(many):
        if many[k] > floor:
            e = k
            while e + 1 < len(many) and many[e + 1] > floor * 0.6:
                e += 1
            peaks += range(k, e + 1)
            k = e + 1
        k += 1
    seen: list[dict] = []  # everything that changed for good, with its moment
    for k in peaks:
        for x, y, bw, bh, m in _blobs(M[k]):
            if bw > 0.93 * w and bh > 0.93 * h:  # the whole picture is another one: that is a cut
                continue
            same = next((s for s in seen if k - s["last"] <= 3 and _meet(s["box"], (x, y, bw, bh)) > 0.35), None)
            if same is None:
                seen.append({"k": k, "last": k, "box": (x, y, bw, bh), "m": m, "area": int(m.sum())})
            else:
                same["last"] = k
                if m.sum() > same["area"] * (1.25 if same["area"] > 0.2 * w * h else 1):  # what scrolls in a window later is not its beginning
                    same.update(k=k, box=(x, y, bw, bh), m=m, area=int(m.sum()))
    out: list[Thing] = []
    for s in _whole(seen, h, w):
        x, y, bw, bh = s["box"]
        part, m = F[:, y:y + bh, x:x + bw].astype(np.int16), s["m"]
        solid, large = float(m.mean()), bw * bh > 0.2 * w * h
        if solid < (0.6 if large else 0.78):  # hands, hair and folds of a shirt are ragged; what somebody designed is not
            continue
        there = np.median(part[s["k"] + GAP - 2:s["k"] + GAP + 2], axis=0)
        before = wall[y:y + bh, x:x + bw]
        if large:  # what is in a window or a screen may change: it is there as long as the filming behind it is not
            on = np.array([(np.abs(f - before).max(2)[m] > STEP).mean() for f in part])
            on = on > 0.55 * on[min(len(on) - 1, s["k"] + GAP)]  # a head that moved is no more than a part of it
        else:
            on = np.array([np.abs(f - there).max(2)[m].mean() for f in part]) < STEP * 0.6
        c = min(len(on) - 1, s["k"] + GAP)
        if not on[c]:
            continue
        p = q = c
        while p and (on[p - 1] or p > 1 and on[p - 2]):
            p -= 1
        while q + 1 < len(on) and (on[q + 1] or q + 2 < len(on) and on[q + 2]):
            q += 1
        if q - p < RATE * 0.6:
            continue
        out.append(Thing(a=a + p / RATE, b=a + (q + 1) / RATE, x=x / w, y=y / h, w=bw / w, h=bh / h, fill=round(solid, 2)))
    return _merge(out)


def _whole(seen: list[dict], h: int, w: int) -> list[dict]:
    """Pieces that came at the same moment and stand in line with each other are one thing: a writing of the same colour as the wall behind it had cut it in two."""
    L = sorted(seen, key=lambda s: -s["area"])
    out: list[dict] = []
    for s in L:
        x, y, bw, bh = s["box"]
        for o in out:
            u, v, ow, oh = o["box"]
            gx, gy = max(u - x - bw, x - u - ow), max(v - y - bh, y - v - oh)  # how far apart they are
            wide = min(x + bw, u + ow) - max(x, u) > 0.6 * max(bw, ow)
            high = min(y + bh, v + oh) - max(y, v) > 0.6 * max(bh, oh)
            if abs(s["k"] - o["k"]) <= 3 and (wide and gy < 0.035 * h or high and gx < 0.035 * w):
                X, Y, U, V = min(x, u), min(y, v), max(x + bw, u + ow), max(y + bh, v + oh)
                m = np.zeros((V - Y, U - X), bool)
                for q in (s, o):
                    a, b, c, d = q["box"]
                    m[b - Y:b - Y + d, a - X:a - X + c] |= q["m"]
                if wide:
                    m[min(y + bh, v + oh) - Y:max(y, v) - Y, max(x, u) - X:min(x + bw, u + ow) - X] = True
                else:
                    m[max(y, v) - Y:min(y + bh, v + oh) - Y, min(x + bw, u + ow) - X:max(x, u) - X] = True
                o.update(box=(X, Y, U - X, V - Y), m=m, area=int(m.sum()))
                break
        else:
            out.append(dict(s))
    return out


def _merge(L: list[Thing]) -> list[Thing]:
    """One thing that was found twice, and pieces of one that lie inside it at the same time."""
    out: list[Thing] = []
    for t in sorted(L, key=lambda t: -(t.w * t.h * (t.b - t.a))):
        box = (t.x, t.y, t.w, t.h)
        double = False
        for o in out:
            time = min(t.b, o.b) - max(t.a, o.a)
            inside = max(0, min(t.x + t.w, o.x + o.w) - max(t.x, o.x)) * max(0, min(t.y + t.h, o.y + o.h) - max(t.y, o.y)) / (t.w * t.h)
            if time > 0.5 * (t.b - t.a) and (_meet(box, (o.x, o.y, o.w, o.h)) > 0.5 or inside > 0.8):
                double = True
        if not double:
            out.append(t)
    return sorted(out, key=lambda t: (t.a, t.y, t.x))


# ---- a closer look at each: its exact moment, corners, colour, and how it moves ------------------------------------
def closer(video: Path, t: Thing, size: tuple[int, int], fps: float, lo: float = 0.0, hi: float = 1e9, empty: np.ndarray | None = None) -> Thing:
    """Full rate around its beginning and its end. lo, hi: the cuts around it."""
    import cv2
    w, h = small(*size, 960)
    mid = frames(video, (t.a + t.b) / 2, (t.a + t.b) / 2 + 2 / fps, w, h, fps)[0]
    x, y, bw, bh = (round(v * k) for v, k in ((t.x, w), (t.y, h), (t.w, w), (t.h, h)))
    # its edge, found again in the sharper picture: where it stops being the wall
    a0 = max(lo, t.a - 0.75)
    F = frames(video, a0, min(t.b, t.a + 0.7), w, h, fps)
    wall = np.median(F[:max(2, round((t.a - a0 - 0.45) * fps))], axis=0).astype(np.int16)
    if empty is not None:  # another card may have stood there a moment ago
        wall = cv2.resize(empty.astype(np.uint8), (w, h), interpolation=cv2.INTER_LINEAR).astype(np.int16)
    def soft(q):  # a fine pattern behind it, a hair out of place, is no difference
        return cv2.GaussianBlur(q.astype(np.float32), (5, 5), 0)
    new = np.abs(soft(mid) - soft(wall)).max(2) > STEP
    pad = round(0.012 * max(w, h))
    X, Y, U, V = max(0, x - pad), max(0, y - pad), min(w, x + bw + pad), min(h, y + bh + pad)
    q = cv2.morphologyEx(new[Y:V, X:U].astype(np.uint8), cv2.MORPH_CLOSE, np.ones((9, 9), np.uint8))
    n, lab, st, _ = cv2.connectedComponentsWithStats(q)
    if n > 1:
        k = 1 + int(np.argmax(st[1:, 4]))
        if st[k, 4] > 0.6 * bw * bh:
            x, y, bw, bh = X + int(st[k, 0]), Y + int(st[k, 1]), int(st[k, 2]), int(st[k, 3])
            m = lab == k
            # loose strips at the sides belong to what is behind it: a side of a card is filled along most of its length
            while bh > 8 and m[y - Y, x - X:x - X + bw].mean() < 0.4:
                y, bh = y + 1, bh - 1
            while bh > 8 and m[y - Y + bh - 1, x - X:x - X + bw].mean() < 0.4:
                bh -= 1
            while bw > 8 and m[y - Y:y - Y + bh, x - X].mean() < 0.4:
                x, bw = x + 1, bw - 1
            while bw > 8 and m[y - Y:y - Y + bh, x - X + bw - 1].mean() < 0.4:
                bw -= 1
            t.x, t.y, t.w, t.h = x / w, y / h, bw / w, bh / h
            # corners: how much of the four corner squares is missing, a quarter circle leaves out 21 %
            m = m[y - Y:y - Y + bh, x - X:x - X + bw]
            best = (9.0, 0.0)
            for r in np.arange(0, 0.51, 0.02):
                R = r * min(bw, bh)
                yy, xx = np.mgrid[0:bh, 0:bw] + 0.5
                dx, dy = np.maximum(R - np.minimum(xx, bw - xx), 0), np.maximum(R - np.minimum(yy, bh - yy), 0)
                miss = float((((dx * dx + dy * dy) <= R * R) != m).mean())
                best = min(best, (miss + r * 1e-4, float(r)))
            t.round = round(best[1], 2)
    inner = mid[y + bh // 12:y + bh - bh // 12, x + bw // 12:x + bw - bw // 12].reshape(-1, 3)
    tone, count = np.unique(inner // 12, axis=0, return_counts=True)
    ground = tone[count.argmax()]
    c = np.median(inner[(np.abs(inner // 12 - ground.astype(int)) <= 1).all(1)], axis=0)
    t.colour = "#{:02x}{:02x}{:02x}".format(*(int(v) for v in c[::-1]))
    t.a, t.come, t.took = _way(F, mid, wall, (x, y, bw, bh), a0, fps, t.a)
    b0 = max(t.a + 0.1, t.b - 0.7)
    E = frames(video, b0, min(hi, t.b + 0.6), w, h, fps)[::-1]
    if len(E) > 4 and t.b < hi - 0.15:
        behind = np.median(E[:3], axis=0).astype(np.int16)
        end, t.go, took = _way(E, mid, behind, (x, y, bw, bh), 0.0, fps, 0.6)
        t.b = round(b0 + len(E) / fps - end, 3)
    return t


def _way(F: np.ndarray, there: np.ndarray, wall: np.ndarray, box, a0: float, fps: float, about: float) -> tuple[float, str, float]:
    """(when it starts to show, how it comes, how long that takes): how far each picture is from the wall towards the finished thing, and where the changed part lies."""
    x, y, w, h = box
    T, W = there[y:y + h, x:x + w].astype(np.float32), wall[y:y + h, x:x + w].astype(np.float32)
    d = T - W
    far = np.array([float(((f[y:y + h, x:x + w] - W) * d).sum() / max(1.0, float((d * d).sum()))) for f in F.astype(np.float32)])
    full = next((k for k in range(len(far)) if far[k] > 0.93 and far[k:k + 4].min() > 0.9), None)
    if full is None:
        return about, "cut", 0.0
    k = full
    while k and far[k - 1] > 0.06 and far[k - 1] <= far[k] + 0.06:
        k -= 1
    took = (full - k) / fps
    if full - k < 2:
        return round(a0 + full / fps, 3), "cut", 0.0
    # half way: is it all there but faint (fade), smaller (grow), or somewhere else (it slides)
    f = F[(k + full) // 2].astype(np.int16)
    pad = round(0.6 * max(w, h))
    X, Y = max(0, x - pad), max(0, y - pad)
    m = np.abs(f - wall).max(2)[Y:y + h + pad, X:x + w + pad] > STEP
    ys, xs = np.nonzero(m)
    if len(xs) < 0.05 * w * h:
        return round(a0 + k / fps, 3), "fade", round(took, 3)
    u, v = np.percentile(xs, [3, 97]) + X, np.percentile(ys, [3, 97]) + Y
    dx, dy = ((u[0] + u[1]) / 2 - x - w / 2) / w, ((v[0] + v[1]) / 2 - y - h / 2) / h
    size = min((u[1] - u[0]) / w, (v[1] - v[0]) / h)
    way = "fade"
    if max(abs(dx), abs(dy)) > 0.12 and max(abs(dx), abs(dy)) < 1.5:
        way = ("left" if dx < 0 else "right") if abs(dx) > abs(dy) else ("up" if dy < 0 else "down")  # the side it comes from
    elif size < 0.86:
        way = "grow"
    return round(a0 + k / fps, 3), way, round(took, 3)


# ---- what is inside a card -------------------------------------------------------------------------------------------
FACES = ("Geist-500", "Geist-600", "InterTight-500", "InterTight-700", "InterTight-800", "Inter-400", "Inter-500", "Inter-600", "Inter-700", "Poppins-500", "Poppins-600", "Poppins-700", "Poppins-800", "Montserrat-600", "Montserrat-700", "Montserrat-800",
         "Anton-400", "BebasNeue-400", "ArchivoBlack-400", "LeagueSpartan-800", "SpaceGrotesk-700", "DMSans-500", "DMSans-700", "Outfit-500", "Outfit-700", "Manrope-600", "Manrope-800", "BricolageGrotesque-700", "BarlowCondensed-700", "Oswald-600",
         "PlayfairDisplay-700", "DMSerifDisplay-400", "InstrumentSerif-400", "LibreBaskerville-700", "JetBrainsMono-500", "Caveat-700", "PermanentMarker-400")


def _ink(m: np.ndarray) -> np.ndarray:
    ys, xs = np.nonzero(m)
    return m[ys.min():ys.max() + 1, xs.min():xs.max() + 1] if len(ys) else m[:0, :0]


def drawn(t: Thing) -> bool:
    """Is a whole picture really drawn? A dark shot looks like a drawn ground too, and nobody's filming may get into the copy."""
    return bool(t.text) and t.calm > 0.72 and sum(p["w"] * p["h"] for p in t.pictures) < 0.3


def dress(L: list[Thing]) -> None:
    """Gives every writing its typeface, among those the drawing engine can use. The same writing has the same letters wherever it stands."""
    by: dict[str, list[dict]] = {}
    for t in L:
        for p in t.text:
            by.setdefault(p["t"].lower(), []).append(p)
    for q in by.values():
        S = [p.pop("near") for p in q]
        font = max(FACES, key=lambda f: sum(s.get(f, -1.0) for s in S)) if any(S) else "Geist-600"
        for p in q:
            p["font"] = font


def alike(mask: np.ndarray, text: str) -> dict[str, float]:
    """How well each typeface covers the ink, 1 at most."""
    import cv2
    from PIL import Image, ImageDraw, ImageFont

    from ..paths import models_dir
    ink = _ink(mask)
    out: dict[str, float] = {}
    if ink.size < 60 or not text.strip():
        return out
    H, W = 64, max(8, round(64 * ink.shape[1] / ink.shape[0]))
    want = cv2.resize(ink.astype(np.float32), (W, H), interpolation=cv2.INTER_AREA)
    for f in FACES:
        p = models_dir() / "fonts" / "google" / f"{f}.ttf"
        if not p.is_file():
            continue
        font = ImageFont.truetype(str(p), 96)
        x0, y0, x1, y1 = font.getbbox(text)
        if x1 <= x0 or y1 <= y0:
            continue
        im = Image.new("L", (x1 - x0, y1 - y0))
        ImageDraw.Draw(im).text((-x0, -y0), text, font=font, fill=255)
        got = _ink(np.asarray(im) > 100)
        if not got.size:
            continue
        shape = (got.shape[1] / got.shape[0]) / (ink.shape[1] / ink.shape[0])
        have = cv2.resize(got.astype(np.float32), (W, H), interpolation=cv2.INTER_AREA)
        out[f] = float(np.minimum(want, have).sum() / max(1e-6, np.maximum(want, have).sum())) - 0.6 * abs(np.log(shape))
    return out


def inside(video: Path, t: Thing, size: tuple[int, int], read, folder: Path, name: str) -> Thing:
    """The ground of a card, the writing on it, and what else is drawn there, cut out with a clear edge. read: an ocr engine."""
    import cv2

    from ..analyzers.ocr import dominant_text_color
    W, H = size
    at = (t.a + t.took + t.b) / 2
    pic = frames(video, at, at + 0.05, W, H, 30)[0]
    x, y, w, h = round(t.x * W), round(t.y * H), round(t.w * W), round(t.h * H)
    c = pic[y:y + h, x:x + w]
    # the ground: one colour, or one running into another from top to bottom
    rows = []
    for lo, hi in ((0.06, 0.2), (0.8, 0.94)):
        q = c[round(lo * h):round(hi * h), round(0.3 * w):round(0.7 * w)].reshape(-1, 3)
        rows.append(np.median(q, axis=0))
    cols = [np.median(c[round(0.3 * h):round(0.7 * h), round(lo * w):round(hi * w)].reshape(-1, 3), axis=0) for lo, hi in ((0.02, 0.05), (0.95, 0.98))]
    t.across = bool(np.abs(cols[0] - cols[1]).max() > np.abs(rows[0] - rows[1]).max() + 4)
    if t.across:
        rows = cols
        k = np.clip((np.arange(w) / w - 0.035) / 0.93, -0.1, 1.1)[None, :, None]
    else:
        k = np.clip((np.arange(h) / h - 0.13) / 0.74, -0.2, 1.2)[:, None, None]
    ground = rows[0] * (1 - k) + rows[1] * k
    t.colour, t.colour2 = _hex(rows[0]), _hex(rows[1])
    far = np.abs(c.astype(np.float32) - ground).max(2)
    t.calm = round(float((far < 24).mean()), 3)
    edge = max(2, round(0.05 * min(w, h)))
    free = np.zeros((h, w), bool)
    R = max(edge, round(t.round * min(w, h) * 0.75))
    free[edge:h - edge, edge:w - edge] = True
    for cy, cx in ((slice(0, R // 2), slice(0, R // 2)), (slice(0, R // 2), slice(w - R // 2, w)), (slice(h - R // 2, h), slice(0, R // 2)), (slice(h - R // 2, h), slice(w - R // 2, w))):
        free[cy, cx] = False
    m = (far > 30) & free
    big = max(1, round(700 / max(w, h)))
    t.text = []
    for d in read(cv2.resize(c, None, fx=big, fy=big, interpolation=cv2.INTER_CUBIC) if big > 1 else c):
        if d.conf < 0.6 or not any(q.isalnum() for q in d.text):
            continue
        a, b, u, v = (round(q) for q in (d.box.x * w, d.box.y * h, (d.box.x + d.box.w) * w, (d.box.y + d.box.h) * h))
        g = m[max(0, b):v, max(0, a):u]
        ys, xs = np.nonzero(g)
        if len(ys) < 12:
            continue
        b, v, a, u = b + ys.min(), b + ys.max() + 1, a + xs.min(), a + xs.max() + 1
        t.text.append({"t": d.text.strip(), "x": a / w, "y": b / h, "w": (u - a) / w, "h": (v - b) / h, "colour": dominant_text_color(c[:, :, ::-1], d.box), "near": alike(m[b:v, a:u], d.text.strip())})
    # everything else that is not ground
    rest = m.copy()
    for d in t.text:
        p = 0.02
        rest[max(0, round((d["y"] - p) * h)):round((d["y"] + d["h"] + p) * h), max(0, round((d["x"] - p) * w)):round((d["x"] + d["w"] + p) * w)] = False
    join = max(3, round(min(w, h) / 14)) | 1
    n, lab, st, _ = cv2.connectedComponentsWithStats(cv2.morphologyEx(rest.astype(np.uint8), cv2.MORPH_CLOSE, np.ones((join, join), np.uint8)))
    t.pictures = []
    for i in range(1, n):
        a, b, u, v, area = st[i]
        if area < 0.004 * w * h or min(u, v) < 0.06 * min(w, h):
            continue
        # words on a logo belong to the logo
        inner = [d for d in t.text if d["x"] * w >= a - 2 and d["y"] * h >= b - 2 and (d["x"] + d["w"]) * w <= a + u + 2 and (d["y"] + d["h"]) * h <= b + v + 2]
        t.text = [d for d in t.text if d not in inner]
        g = 3
        a, b, u, v = max(0, a - g), max(0, b - g), min(w, a + u + g), min(h, b + v + g)
        q = c[b:v, a:u].astype(np.float32)
        own = lab[b:v, a:u] == i
        for d in inner:
            x0, y0 = max(0, round((d["x"] - 0.02) * w) - a), max(0, round((d["y"] - 0.02) * h) - b)
            own[y0:round((d["y"] + d["h"] + 0.02) * h) - b, x0:round((d["x"] + d["w"] + 0.02) * w) - a] = True
        solid = cv2.morphologyEx((own & m[b:v, a:u]).astype(np.uint8), cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8))
        # what is enclosed by the logo is part of it; its outline is soft
        flood = np.pad(solid, 1)
        cv2.floodFill(flood, None, (0, 0), 2)
        solid = (flood[1:-1, 1:-1] != 2).astype(np.float32)
        alpha = np.clip(far[b:v, a:u] / 60, 0, 1) * solid
        core = cv2.erode(solid, np.ones((5, 5), np.uint8))
        alpha = np.maximum(alpha, core)
        out = np.dstack([q, alpha * 255]).round().clip(0, 255).astype(np.uint8)
        folder.mkdir(parents=True, exist_ok=True)
        f = folder / f"{name}-{i}.png"
        cv2.imwrite(str(f), out)
        t.pictures.append({"file": str(f), "x": a / w, "y": b / h, "w": (u - a) / w, "h": (v - b) / h})
    return t


def _hex(c) -> str:
    return "#{:02x}{:02x}{:02x}".format(*(int(round(float(v))) for v in c[::-1]))


# ---- the whole reel --------------------------------------------------------------------------------------------------
VERSION = 8
BAND = 0.045  # captions of one reel stand at the same height, give or take this much


WHOLE = (0.0, 0.0, 1.0, 1.0)


def area(video: Path, seconds: float, size: tuple[int, int]) -> tuple[float, float, float, float]:
    """(x, y, w, h), 0..1: the picture without plain bars around it. A bar has one colour all along, the whole time; a headline may stand on it."""
    w, h = small(*size, 320)
    F = [f[0] for t in np.linspace(0.04 * seconds, 0.94 * seconds, 24) if len(f := frames(video, float(t), float(t) + 0.05, w, h, 30))]
    if len(F) < 6:
        return WHOLE
    G = np.stack(F).astype(np.float32).mean(3)

    def inner(G: np.ndarray) -> tuple[float, float]:  # along the second axis
        tone = np.median(G, axis=(0, 2))
        plain = (np.abs(G - tone[None, :, None]) < 7).mean((0, 2)) > 0.6
        n = len(plain)
        up = next((k for k in range(n) if not plain[k] or abs(tone[k] - tone[0]) > 7), 0)
        down = next((k for k in range(n) if not plain[n - 1 - k] or abs(tone[n - 1 - k] - tone[-1]) > 7), 0)
        return (up / n, 1 - (up + down) / n) if up + down > 0.08 * n and up + down < 0.85 * n else (0.0, 1.0)
    y, high = inner(G)
    x, wide = inner(G[:, round(y * h):round((y + high) * h)].transpose(0, 2, 1))
    return x, y, wide, high


def _crop(img: np.ndarray, at: tuple[float, float, float, float]) -> np.ndarray:
    h, w = img.shape[:2]
    return img[round(at[1] * h):round((at[1] + at[3]) * h), round(at[0] * w):round((at[0] + at[2]) * w)]


def _cuts(video: Path, probe, bounds: list[float], at: tuple[float, float, float, float] = WHOLE) -> list[float]:
    """Only where the filming itself changes. A card or a screen that pops up over it looks like a cut to the finder, but the picture around it stays."""
    import cv2
    out = []
    for t in bounds:
        a, b = frames(video, max(0, t - 0.12), max(0.04, t - 0.04), 320, 180, probe.fps), frames(video, t + 0.12, t + 0.2, 320, 180, probe.fps)
        if not len(a) or not len(b):
            continue
        p, q = (cv2.GaussianBlur(cv2.resize(_crop(v, at), (320, 180), interpolation=cv2.INTER_AREA).astype(np.float32), (7, 7), 0) for v in (a[0], b[0]))
        d = np.abs(p - q).max(2)
        cells = d[:180 // 10 * 10, :320].reshape(10, 18, 16, 20).mean((1, 3))
        rim = np.concatenate([cells[0], cells[:, 0], cells[:, -1]])  # what pops up large still leaves the edge of the filming
        if (cells < 7).mean() < 0.3 and (rim < 9).mean() < 0.6 or p.mean() < 6:
            out.append(round(t, 3))
    return out


def _seen(video: Path, a: float, b: float, size: tuple[int, int], at: tuple[float, float, float, float] = WHOLE) -> dict:
    """What an uncut stretch shows: {kind: you, screen, graphic or footage, face: [x, y, tall]}, places 0..1."""
    from . import style
    w, h = small(*size, 480)
    find = style._faces(w, h)
    L, kinds = [], []
    for t in np.linspace(a + 0.1 * (b - a), b - 0.1 * (b - a), 5 if b - a > 1 else 2):
        F = frames(video, float(t), float(t) + 0.05, w, h, 30)
        if not len(F):
            continue
        kinds.append(style.kind_of(_crop(F[0], at), None)[0])  # bars would count as a drawn ground
        _, q = find.detect(F[0]) if find is not None else (0, None)
        if q is not None:
            x, y, fw, fh = max(q, key=lambda v: v[3])[:4]
            if fh > 0.08 * min(w, h):
                L.append([(x + fw / 2) / w, (y + fh / 2) / h, fh / h])
    if len(L) * 2 >= max(1, len(kinds)):
        return {"kind": "you", "face": [round(float(v), 3) for v in np.median(L, axis=0)]}
    rest = [k for k in kinds if k != "face"] or ["footage"]
    return {"kind": max(set(rest), key=rest.count), "face": None}


def _font_size(font: str, text: str, ink: float) -> float:
    """The size in which this text has letters so many pixels high."""
    from PIL import ImageFont

    from ..paths import models_dir
    x0, y0, x1, y1 = ImageFont.truetype(str(models_dir() / "fonts" / "google" / f"{font}.ttf"), 200).getbbox(text)
    return 200 * ink / max(1, y1 - y0)


def captions(video: Path, size: tuple[int, int], words: list, read, seconds: float, tell=lambda k: None) -> dict | None:
    """How the subtitles of the reel look: place, letters, colours, the bar behind them, how many words at once. None: it has none.
    words: what is said, with times. A writing counts as a subtitle when it stands there while just that is said."""
    import cv2
    from rapidfuzz import fuzz

    from ..analyzers.ocr import dominant_text_color
    from ..models import BBox
    W, H = size
    k = min(1.0, 1280 / max(W, H))
    flat = lambda s: "".join(c for c in s.lower() if c.isalnum())
    hits = []
    spoken = [w for w in words if w.b > w.a]
    if not spoken:
        return None
    step = max(1.0, seconds / 16)  # sixteen looks are enough, also in a long reel
    at = np.arange(spoken[0].a + 0.4, min(seconds, spoken[-1].b) - 0.1, step)
    for i, t in enumerate(at):
        tell(i / len(at))
        F = frames(video, float(t), float(t) + 0.04, round(W * k) // 2 * 2, round(H * k) // 2 * 2, 30)
        if not len(F):
            continue
        said = flat("".join(w.text for w in spoken if t - 3.5 < w.b and w.a < t + 3.5))
        # once it is clear where they stand only that strip is read: a screen full of small print takes a minute
        known = [d.box.y + d.box.h / 2 for _, d in hits]
        strip = next((v for v in known if sum(abs(v - q) < BAND for q in known) >= 4), None)
        look = F[0]
        if strip is not None:
            n = look.shape[0]
            look = np.full_like(F[0], 128)  # the whole picture stays: the reader blows a narrow strip up to several times its size
            up, down = max(0, round((strip - 2 * BAND) * n)), round((strip + 2 * BAND) * n)
            look[up:down] = F[0][up:down]
        for d in read(look):
            s = flat(d.text)
            if d.conf > 0.7 and len(s) > 2 and fuzz.partial_ratio(s, said) > 78:
                hits.append((float(t), d))
    if len(hits) < 3:
        return None
    mid = [d.box.y + d.box.h / 2 for _, d in hits]
    y = max(mid, key=lambda v: sum(abs(v - q) < BAND for q in mid))
    L = [q for q, m in zip(hits, mid) if abs(m - y) < BAND]
    times = len({t for t, _ in L})
    if times < max(3, 0.2 * len(at)):
        return None
    # two lines at once: the usual number of rows
    rows = round(float(np.mean([sum(t == u for u, _ in L) for t in {t for t, _ in L}])))
    fonts, looks = [], []
    for t, d in sorted(L, key=lambda q: -len(q[1].text))[:6]:
        pic = frames(video, t, t + 0.04, W, H, 30)[0]
        pad = d.box.h * 1.3
        x0, y0, x1, y1 = (round(v) for v in (max(0, d.box.x - 2.5 * pad * H / W) * W, max(0, d.box.y - pad) * H, min(1, d.box.x + d.box.w + 2.5 * pad * H / W) * W, min(1, d.box.y + d.box.h + pad) * H))
        c = pic[y0:y1, x0:x1]
        own = BBox(x=(d.box.x * W - x0) / c.shape[1], y=(d.box.y * H - y0) / c.shape[0], w=d.box.w * W / c.shape[1], h=d.box.h * H / c.shape[0])
        colour = dominant_text_color(c[:, :, ::-1], own)
        rgb = np.array([int(colour[i:i + 2], 16) for i in (5, 3, 1)], np.float32)
        ink = np.abs(c.astype(np.float32) - rgb).max(2) < 70
        a, b, u, v = round(own.x * c.shape[1]), round(own.y * c.shape[0]), round((own.x + own.w) * c.shape[1]), round((own.y + own.h) * c.shape[0])
        m = np.zeros_like(ink)
        m[b:v, a:u] = ink[b:v, a:u]
        ys, xs = np.nonzero(m)
        if len(ys) < 40:
            continue
        # a bar behind it: right beside the letters everything has one colour, which is not theirs
        rim = np.concatenate([c[ys.min():ys.max(), max(0, xs.min() - 6):max(1, xs.min() - 2)].reshape(-1, 3), c[ys.min():ys.max(), xs.max() + 3:xs.max() + 7].reshape(-1, 3)]).astype(np.float32)
        bar = None
        if len(rim) > 20 and rim.std(0).max() < 14:
            g = np.median(rim, axis=0)
            on = np.abs(c.astype(np.float32) - g).max(2) < 26
            cy, cx = (ys.min() + ys.max()) // 2, max(0, xs.min() - 4)
            up = ys.min() - next((q for q in range(ys.min(), -1, -1) if not on[q, cx]), -1)
            left = xs.min() - next((q for q in range(cx, -1, -1) if not on[cy, q]), -1)
            down = next((q for q in range(ys.max(), c.shape[0]) if not on[q, cx]), c.shape[0]) - ys.max()
            if up < ys.min() and left < xs.min() and down < c.shape[0] - ys.max():  # it ends somewhere: not simply a calm wall
                top, end = ys.min() - up + 3, ys.max() + down - 3
                m[top:end, a:u] = ink[top:end, a:u]  # the reader often cuts through the tails of y and p: on a bar everything of that colour is writing
                was = ys
                ys, xs = np.nonzero(m)
                bar = {"colour": _hex(g), "up": (up - (was.min() - ys.min())) / H, "down": (down - (ys.max() - was.max())) / H, "side": left / W}
        fonts.append(alike(m, d.text))
        looks.append({"colour": colour, "text": d.text, "high": int(ys.max() - ys.min() + 1), "bar": bar, "y": (y0 + (ys.min() + ys.max()) / 2) / H})
    if not looks:
        return None
    font = max(FACES, key=lambda f: sum(q.get(f, -1.0) for q in fonts))  # all samples together: a single one is easily mistaken
    for q in looks:
        q["size"] = _font_size(font, q["text"], q["high"]) / H
    bars = [q["bar"] for q in looks if q["bar"]]
    med = lambda k, L: round(float(np.median([q[k] for q in L])), 4)
    text = [d.text for _, d in L]
    big = [s for s in text if any(c.isalpha() for c in s)]
    count = float(np.median([len(s.split()) for s in text]))
    return {"font": font, "size": med("size", looks), "colour": max((q["colour"] for q in looks), key=[q["colour"] for q in looks].count), "x": round(float(np.median([d.box.x + d.box.w / 2 for _, d in L])), 3), "y": med("y", looks), "rows": max(1, min(3, rows)),
            "bar": {"colour": bars[0]["colour"], "up": med("up", bars), "down": med("down", bars), "side": med("side", bars)} if len(bars) * 2 > len(looks) else None,
            "case": "upper" if np.mean([s.upper() == s for s in big] or [0]) > 0.6 else "lower" if np.mean([sum(c.isupper() for c in s) <= 0.12 * len(s) for s in big] or [0]) > 0.8 and np.mean([s[0].islower() for s in big] or [0]) > 0.5 else "as said",
            "stops": float(np.mean([s.rstrip()[-1:] in ".,!?" for s in text])) > 0.25, "words": max(1, round(count)), "wide": round(float(np.percentile([d.box.w for _, d in L], 90)), 3), "seen": times}


def _within(o: Thing, t: Thing) -> float:
    return max(0, min(t.x + t.w, o.x + o.w) - max(t.x, o.x)) * max(0, min(t.y + t.h, o.y + o.h) - max(t.y, o.y)) / (o.w * o.h)


def moments(video: Path, t: Thing, size: tuple[int, int]) -> None:
    """When each writing and picture of a thing shows up, in seconds after the thing itself: 0 for what is there from the start."""
    parts = [*t.text, *t.pictures]
    if not parts or t.b - t.a < 0.8:
        return
    w, h = small(*size)
    F = frames(video, t.a, min(t.b, t.a + 20), w, h, 15)
    k = min(len(F) - 1, round((t.b - t.a + t.took) / 2 * 15))
    for p in parts:
        x, y = round((t.x + p["x"] * t.w) * w), round((t.y + p["y"] * t.h) * h)
        c = F[:, y:y + max(2, round(p["h"] * t.h * h)), x:x + max(2, round(p["w"] * t.w * w))]
        if not c.size:
            continue
        there = c[k].astype(np.int16)
        on = np.array([np.abs(f - there).max(2).mean() for f in c]) < 16
        a = k
        while a and on[a - 1]:
            a -= 1
        p["a"] = round(a / 15, 2) if a / 15 > t.took + 0.2 else 0.0


def read(video: Path, folder: Path, words: list, ocr, tell=lambda k, s: None) -> dict:
    """Everything about a reel that is needed to build it again. words: what is said in it. folder: where cut-out logos go."""
    from ..analyzers import cuts
    from ..device import detect_device
    from ..probe import probe
    pr = probe(video)
    size, fps = (pr.width, pr.height), pr.fps
    tell(0.02, "finding the cuts")
    C = _cuts(video, pr, [b.time for b in cuts.detect_cuts(video, pr, detect_device(), lambda *a, **k: None).accepted()], at := area(video, pr.duration, size))
    edges = [0.0, *[t for t in C if 0.3 < t < pr.duration - 0.3], pr.duration]
    from . import seen, talk
    tell(0.05, "looking for windows and titles")
    K = seen.study(video, size, pr.duration, [[w.text, w.a, w.b] for w in words], ocr, folder, lambda k: tell(0.05 + 0.85 * k, "reading the titles and subtitles"))
    if K:  # somebody talks beside windows and titles: all of it is measured already
        L, tracks = talk.things(K)
        scenes = [{"a": a, "b": b} | _seen(video, a, b, size, at) for a, b in zip(edges, edges[1:])]
        return {"version": VERSION, "size": list(size), "fps": fps, "seconds": round(pr.duration, 3), "area": [round(v, 4) for v in at], "scenes": scenes, "captions": K["look"], "things": L, "tracks": tracks, "opening": K["opening"], "words": K["words"], "talk": True}
    tell(0.2, "reading the subtitles")
    look = captions(video, size, words, ocr, pr.duration, lambda k: tell(0.2 + 0.3 * k, "reading the subtitles"))
    scenes, L = [], []
    for i, (a, b) in enumerate(zip(edges, edges[1:])):
        tell(0.5 + 0.5 * i / (len(edges) - 1), "measuring what is laid over the filming")
        s = {"a": a, "b": b} | _seen(video, a, b, size, at)
        scenes.append(s)
        if s["kind"] == "graphic" or b - a < 1.2:
            continue
        w, h = small(*size, 960)
        for u in np.arange(a, b, 40.0):  # a long stretch in parts: its pictures must fit into memory
            v = min(b, u + 42)
            if v - u < 1.2:
                continue
            found = things(video, float(u), float(v), size)
            empty = _wall(frames(video, float(u), float(u) + 1.5, w, h, RATE)) if found and u == a else None
            for t in found:
                bar = look and t.h < 0.13 and abs(t.y + t.h / 2 - look["y"]) < 0.07
                if bar or any(abs(t.a - o.a) < 0.4 and _meet((t.x, t.y, t.w, t.h), (o.x, o.y, o.w, o.h)) > 0.6 for o in L):
                    continue
                try:
                    t = closer(video, t, size, fps, float(a), float(b), empty)
                except (subprocess.CalledProcessError, IndexError, ValueError) as x:  # too short a stretch for a closer look: it is no thing worth copying
                    log.info("a thing at %.1f s was not measured: %s", t.a, x)
                    continue
                t = inside(video, t, size, ocr, folder, f"t{len(L)}")
                rim = t.x < 0.004 or t.y < 0.004 or t.x + t.w > 0.996 or t.y + t.h > 0.996
                if t.w * t.h < 0.2 and not t.text and (rim or t.calm < 0.3):  # a sleeve, a knee, a shadow: part of the filming
                    continue
                if s["kind"] != "you" and not (t.calm > 0.7 and t.w * t.h < 0.35 and (t.text or t.pictures)):  # nobody talks here: what moves may be the filming itself, so only plain cards count
                    continue
                L.append(t)
    big = sorted([t for t in L if t.w * t.h > 0.2], key=lambda t: -t.w * t.h)
    for t in big:  # what goes on inside a window that is open belongs to the window
        if t in L:
            L = [o for o in L if o is t or not (min(o.b, t.b) - max(o.a, t.a) > 0.5 * (o.b - o.a) and _within(o, t) > 0.6)]
    for s in scenes:  # a picture that is drawn as a whole: its ground, its writing and its pictures, each with its moment
        if s["kind"] == "graphic" and s["b"] - s["a"] > 0.6:
            t = inside(video, Thing(s["a"], s["b"], 0.0, 0.0, 1.0, 1.0), size, ocr, folder, f"s{round(s['a'] * 10)}")
            if drawn(t):
                L.append(t)
    full: list[Thing] = []  # what is filmed or recorded and fills the picture; what it is, the AI says
    for s in scenes:
        if s["kind"] == "you" or any(t.a < s["b"] - 0.1 and t.b > s["a"] + 0.1 and t.w * t.h > 0.99 for t in L):
            continue
        if s["b"] - s["a"] >= 0.6:
            full.append(Thing(s["a"], s["b"], 0.0, 0.0, 1.0, 1.0, calm=0.5 if s["kind"] != "footage" else 0.0, whole=True))
        elif full and abs(full[-1].b - s["a"]) < 0.02:  # a glimpse belongs to what was seen before it
            full[-1].b = s["b"]
    L += full
    dress(L)
    for t in L:
        moments(video, t, size)
    out = {"version": VERSION, "size": list(size), "fps": fps, "seconds": round(pr.duration, 3), "area": [round(v, 4) for v in at], "scenes": scenes, "captions": look, "things": []}
    for i, t in enumerate(sorted(L, key=lambda t: (t.a, t.y))):
        if t.b - t.a > 0.75 * pr.duration and t.w * t.h < 0.06:  # it never goes away: somebody's mark
            continue
        out["things"].append({"id": f"r{i + 1}", **{k: v for k, v in t.__dict__.items() if k != "fill"}})
    return out
