"""What stands on a reel while the person behind it is cut and moves: windows that stay in their place, titles, and subtitles.

pattern.things finds what appears over a calm filming. In a fast talking reel nothing is calm. There a window gives itself away by its edges, which
stay where they are while everything on both sides changes, and writing by being read: a subtitle is replaced every moment at the same height, a title stays."""
from __future__ import annotations

import re
from pathlib import Path
from typing import Callable

import numpy as np

from . import pattern

RATE = 8        # looks each second
EDGE = 20       # of 255: a step in colour that counts as an edge
EVERY = 4       # every fourth look is read
SHORT = 0.6     # seconds; anything seen for less is not kept


# ---- windows ---------------------------------------------------------------------------------------------------------
def _lines(E: np.ndarray, least: int) -> list[tuple[int, int, int]]:
    """Straight runs along the second axis: (where, from, to)."""
    import cv2
    m = cv2.morphologyEx(E.astype(np.uint8), cv2.MORPH_CLOSE, np.ones((1, 5), np.uint8))
    m = cv2.morphologyEx(m, cv2.MORPH_OPEN, np.ones((1, least), np.uint8))
    n, _, st, _ = cv2.connectedComponentsWithStats(m, connectivity=4)
    return [(int(y), int(x), int(x + w)) for x, y, w, h, _ in st[1:n] if h <= 4 for y in range(y, y + h)]


def _frames(f: np.ndarray) -> list[tuple[int, int, int, int]]:
    """Upright rectangles whose four sides are straight edges, the outermost first."""
    g = f.astype(np.int16)
    ey, ex = np.abs(g[1:] - g[:-1]).max(2) > EDGE, np.abs(g[:, 1:] - g[:, :-1]).max(2) > EDGE
    h, w = f.shape[:2]
    R, C = _lines(ey, round(0.28 * w)), _lines(ex.T, round(0.07 * h))
    out = []
    for y0, a, b in R:
        for y1, c, d in R:
            if y1 - y0 < 0.1 * h or abs(a - c) > 0.04 * w or abs(b - d) > 0.04 * w:
                continue
            tall = y1 - y0
            side = lambda x, far: [q for q in C if abs(q[0] - x) <= far and q[1] < y0 + 0.3 * tall and q[2] > y1 - 0.3 * tall and q[1] > y0 - 6 and q[2] < y1 + 6]
            left, right = side(min(a, c), 0.05 * w), side(max(b, d), 0.05 * w)
            if left and right:
                x0, x1 = min(q[0] for q in left), max(q[0] for q in right)
                out.append((x0 + 1, y0 + 1, x1 + 1, y1 + 1))
    return sorted(out, key=lambda q: -(q[2] - q[0]) * (q[3] - q[1]))


def windows(F: np.ndarray) -> list[dict]:
    """Every window that stays in one place for a while: {a, b, box: (x0, y0, x1, y1), round}, in looks and pixels of F."""
    n, h, w = F.shape[:3]
    first = [_frames(f)[:1] for f in F]
    seen: dict[tuple, int] = {}
    near = lambda p, q: max(abs(a - b) for a, b in zip(p, q)) <= 3
    for L in first:
        for q in L:
            k = next((s for s in seen if near(s, q)), q)
            seen[k] = seen.get(k, 0) + 1
    out = []
    for box, count in sorted(seen.items(), key=lambda q: -q[1]):
        if count < RATE or (box[2] - box[0]) * (box[3] - box[1]) < 0.05 * w * h:
            continue
        there = np.array([_on(f, box) for f in F]) > 0.6
        if there.mean() > 0.92:  # it never goes: part of the room
            continue
        for a, b in _runs(there, 2):
            if b - a < SHORT * RATE:
                continue
            if any(min(b, o["b"]) - max(a, o["a"]) > 0.5 * (b - a) for o in out):
                continue
            for u, v in _parts(F[a:b, box[1]:box[3], box[0]:box[2]]):
                out.append({"a": a + u, "b": a + v, "box": box, "round": _corner(F[a:b], box)})
    return sorted(out, key=lambda q: q["a"])


def _on(f: np.ndarray, box: tuple[int, int, int, int]) -> float:
    """How much of its four sides is an edge right now: the weakest of them."""
    x0, y0, x1, y1 = box
    g = f.astype(np.int16)
    dx, dy = (x1 - x0) // 8, (y1 - y0) // 6
    row = lambda y: max(float((np.abs(g[k, x0 + dx:x1 - dx] - g[k - 1, x0 + dx:x1 - dx]).max(1) > EDGE).mean()) for k in range(max(1, y - 1), min(len(g), y + 2)))
    col = lambda x: max(float((np.abs(g[y0 + dy:y1 - dy, k] - g[y0 + dy:y1 - dy, k - 1]).max(1) > EDGE).mean()) for k in range(max(1, x - 1), min(g.shape[1], x + 2)))
    return min(row(y0), row(y1), col(x0), col(x1))


def _runs(on: np.ndarray, hole: int = 0) -> list[tuple[int, int]]:
    out: list[list[int]] = []
    for i in np.flatnonzero(on):
        if out and i - out[-1][1] <= hole:
            out[-1][1] = int(i) + 1
        else:
            out.append([int(i), int(i) + 1])
    return [(a, b) for a, b in out]


def _parts(G: np.ndarray) -> list[tuple[int, int]]:
    """Where another recording begins in the same window: nearly everything in it changes from one look to the next."""
    q = G[:, ::4, ::4].astype(np.int16)
    d = np.array([0.0, *[(np.abs(b - a).max(2) > 28).mean() for a, b in zip(q, q[1:])]])
    tone = np.array([0.0, *[np.abs(np.histogram(b.max(2), 12, (0, 255))[0] - np.histogram(a.max(2), 12, (0, 255))[0]).sum() / b[..., 0].size for a, b in zip(q, q[1:])]])
    cuts = [0]
    for i in np.flatnonzero((d > 0.45) & (tone > 0.5)):
        if i - cuts[-1] >= SHORT * RATE and len(q) - i >= SHORT * RATE:
            cuts.append(int(i))
    return list(zip(cuts, [*cuts[1:], len(q)]))


def _corner(F: np.ndarray, box: tuple[int, int, int, int]) -> float:
    """Radius of its corners, of its shorter side: how far from the corner its sides begin."""
    x0, y0, x1, y1 = box
    g = F[:: max(1, len(F) // 12)].astype(np.int16)
    e = np.median(np.abs(g[:, y0:y1, x0] - g[:, y0:y1, x0 - 1]).max(2), axis=0) > EDGE if x0 else np.ones(y1 - y0, bool)
    k = int(np.argmax(e)) if e.any() else 0
    return round(min(0.5, 1.25 * k / min(x1 - x0, y1 - y0)), 3) if k < 0.4 * (y1 - y0) else 0.05


# ---- writing ---------------------------------------------------------------------------------------------------------
def lines(F: np.ndarray, W: list[dict], read: Callable, tell: Callable[[float], None] = lambda k: None) -> list[dict]:
    """Everything that is written outside the windows, each line once: {t, a, b (looks), x, y, w, h (0..1), looks}."""
    from rapidfuzz import fuzz
    n, h, w = F.shape[:3]
    rows: list[dict] = []
    looks = list(range(1, n, EVERY))
    for c, i in enumerate(looks):
        tell(c / len(looks))
        f = F[i].copy()
        for q in W:
            if q["a"] <= i < q["b"]:
                x0, y0, x1, y1 = q["box"]
                f[y0:y1, x0:x1] = 128  # what stands in a window belongs to it, and small print takes long to read
        for d in read(f):
            t = d.text.strip().strip(".·•|")
            if d.conf < 0.8 or len(t) < 2 or d.box.h < 0.011:
                continue
            x, y, bw, bh = d.box.x, d.box.y, d.box.w, d.box.h
            same = next((r for r in rows if i - r["last"] <= 2 * EVERY and abs(r["y"] - y) < 0.012 and abs(r["x"] + r["w"] / 2 - x - bw / 2) < 0.03 and fuzz.ratio(r["t"].lower(), t.lower()) > 74), None)
            if same:
                same["last"] = i
                same["all"].append((d.conf, t))
                same["boxes"].append((x, y, bw, bh))
            else:
                rows.append({"t": t, "first": i, "last": i, "x": x, "y": y, "w": bw, "h": bh, "all": [(d.conf, t)], "boxes": [(x, y, bw, bh)]})
    for r in rows:
        r["t"] = max(r["all"])[1]
        r["x"], r["y"], r["w"], r["h"] = (float(v) for v in np.median(r["boxes"], axis=0))
        r["a"], r["b"] = _while(F, r)
        r["looks"] = len(r.pop("all"))
        r.pop("boxes")
    return rows


def _ink(c: np.ndarray) -> np.ndarray:
    """Writing over filming is light and plain: white, or one strong colour."""
    v, s = c.max(-1).astype(np.int16), c.min(-1).astype(np.int16)
    return (v > 205) & ((s > 185) | (v - s > 110))


def _while(F: np.ndarray, r: dict) -> tuple[int, int]:
    """From which look to which it stands there: as long as the same pixels are light."""
    h, w = F.shape[1:3]
    cut = (slice(round(r["y"] * h), round((r["y"] + r["h"]) * h) + 1), slice(round(r["x"] * w), round((r["x"] + r["w"]) * w) + 1))
    m = _ink(F[(r["first"] + r["last"]) // 2 // EVERY * EVERY + 1 if r["last"] > r["first"] else r["first"]][cut])
    if m.sum() < 12:
        return r["first"], r["last"] + 1
    like = lambda i: (lambda q: (q & m).sum() / max(1, (q | m).sum()))(_ink(F[i][cut])) > 0.5
    a, b = r["first"], r["last"]
    while a > 0 and r["first"] - a < 2 * EVERY and like(a - 1):
        a -= 1
    while b + 1 < len(F) and b - r["last"] < 2 * EVERY and like(b + 1):
        b += 1
    return a, b + 1


def subtitles(L: list[dict], n: int) -> list[dict]:
    """The lines that are subtitles: at the same height one replaces the other, again and again, each only for a moment. They may stand at two or three heights."""
    short = [r for r in L if r["b"] - r["a"] < 2.6 * RATE and abs(r["x"] + r["w"] / 2 - 0.5) < 0.35]
    mid = lambda r: r["y"] + r["h"] / 2
    bands: list[list[dict]] = []
    for r in sorted(short, key=mid):
        if bands and mid(r) - np.median([mid(q) for q in bands[-1]]) < 0.022:
            bands[-1].append(r)
        else:
            bands.append([r])
    good = [B for B in bands if len({q["t"].lower() for q in B}) >= 4 and np.std([q["x"] + q["w"] / 2 for q in B]) < 0.06]
    if not good or sum(len(B) for B in good) < 6:
        return []
    size = np.median([q["h"] for q in max(good, key=len)])
    return [q | {"band": round(float(np.median([mid(r) for r in B])), 4)} for B in good for q in B if 0.6 * size < q["h"] < 2.2 * size]


def titles(L: list[dict], S: list[dict], n: int) -> list[list[dict]]:
    """What is written and stays for a while, lines that come and go together as one."""
    key = {(r["first"], r["t"], r["y"]) for r in S}
    T = [r for r in L if (r["first"], r["t"], r["y"]) not in key and r["looks"] >= 2 and 1.0 * RATE <= r["b"] - r["a"] < 0.8 * n and r["h"] > 0.014]
    out: list[list[dict]] = []
    for r in sorted(T, key=lambda r: (r["a"], r["y"])):
        g = next((g for g in out if abs(g[-1]["a"] - r["a"]) <= RATE * 0.6 and abs(g[-1]["b"] - r["b"]) <= RATE * 0.9 and (abs(r["y"] - g[-1]["y"] - g[-1]["h"]) < 0.03 or abs(r["y"] - g[-1]["y"]) < 0.01)), None)
        if g is None:
            out.append([r])
        else:
            g.append(r)
    return out


def room(T: list[list[dict]], n: int) -> list[list[dict]]:
    """Without what is written in the room itself: a poster is read again and again, each time a little elsewhere, because the camera jumps and it does not."""
    from rapidfuzz import fuzz
    flat = lambda g: " ".join(r["t"] for r in g).lower()
    out = []
    for g in T:
        same = [q for q in T if fuzz.ratio(flat(g), flat(q)) > 78]
        moved = max(abs(q[0]["x"] - r[0]["x"]) + abs(q[0]["y"] - r[0]["y"]) for q in same for r in same)
        rim = g[0]["x"] + g[0]["w"] > 0.97 or g[0]["x"] < 0.03
        if not (len(same) >= 3 and moved > 0.004 or rim and g[0]["looks"] > 2 and len(same) >= 2):
            out.append(g)
    return out


# ---- how it looks ----------------------------------------------------------------------------------------------------
def _strong(c: np.ndarray) -> tuple[int, int, int] | None:
    """The one strong colour of light writing (yellow, green ...), or None when it is white. c: blue green red."""
    v, s = c.max(-1).astype(np.int16), c.min(-1).astype(np.int16)
    white, hue = (v > 205) & (s > 185), (v > 190) & (v - s > 110)
    if hue.sum() < 12 or hue.sum() < 0.8 * white.sum():
        return None
    return tuple(int(q) for q in np.median(c[hue], axis=0))


def _letters(pic: np.ndarray, r: dict) -> dict | None:
    """The ink of one line in a sharp picture: its exact place, colour and typeface."""
    H, W = pic.shape[:2]
    p = 0.35 * r["h"]
    x0, y0, x1, y1 = max(0, round((r["x"] - p * H / W) * W)), max(0, round((r["y"] - p) * H)), min(W, round((r["x"] + r["w"] + p * H / W) * W)), min(H, round((r["y"] + r["h"] + p) * H))
    c = pic[y0:y1, x0:x1]
    hue = _strong(c)
    if hue:
        m = np.abs(c.astype(np.int16) - np.array(hue)).max(2) < 75
    else:
        m = c.min(2) > 196
    import cv2
    n, lab, st, _ = cv2.connectedComponentsWithStats(m.astype(np.uint8))
    for i in range(1, n):  # what is much higher or wider than a letter is behind the writing, or a sign beside it
        if st[i, 3] > 1.35 * r["h"] * H or st[i, 2] > 2.2 * r["h"] * H or st[i, 4] < 3 or st[i, 0] == 0 and x0 > 0:
            m[lab == i] = False
    ys, xs = np.nonzero(m)
    if len(ys) < 40:
        return None
    a, b, u, v = xs.min(), ys.min(), xs.max() + 1, ys.max() + 1
    return {"x": (x0 + a) / W, "y": (y0 + b) / H, "w": (u - a) / W, "h": (v - b) / H, "colour": pattern._hex(hue) if hue else "#ffffff", "near": pattern.alike(m[b:v, a:u], r["t"]), "high": int(v - b)}


def _sign(pic: np.ndarray, L: dict) -> tuple[np.ndarray, tuple[int, int, int, int]] | None:
    """The small tile left of a title (a logo on a light ground with round corners), cut out: (blue green red alpha, box)."""
    import cv2
    H, W = pic.shape[:2]
    high, mid = L["h"] * H, (L["y"] + L["h"] / 2) * H
    x1, x0 = round(L["x"] * W - 0.1 * high), max(0, round(L["x"] * W - 4.2 * high))
    y0, y1 = max(0, round(mid - 2 * high)), min(H, round(mid + 2 * high))
    c = pic[y0:y1, x0:x1]
    if c.shape[1] < high:
        return None
    m = cv2.morphologyEx((c.min(2) > 205).astype(np.uint8), cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8))
    n, lab, st, _ = cv2.connectedComponentsWithStats(m)
    best = None
    for i in range(1, n):
        x, y, w, h, area = (int(q) for q in st[i])
        if 0.8 < w / h < 1.25 and 1.0 * high < h < 3.4 * high and area > 0.45 * w * h and (best is None or area > best[4]):
            best = (x, y, w, h, area)
    if not best:
        return None
    x, y, w, h, _ = best
    k = 4
    r = 0.22 * min(w, h) * k
    yy, xx = np.mgrid[0:h * k, 0:w * k] + 0.5
    d = np.hypot(np.maximum(r - np.minimum(xx, w * k - xx), 0), np.maximum(r - np.minimum(yy, h * k - yy), 0))
    big = cv2.resize(c[y:y + h, x:x + w], None, fx=k, fy=k, interpolation=cv2.INTER_CUBIC)
    return np.dstack([big, (np.clip(r - d + 0.5, 0, 1) * 255).astype(np.uint8)]), (x0 + x, y0 + y, w, h)


def _sharp(video: Path, t: float, size: tuple[int, int]) -> np.ndarray:
    return pattern.frames(video, t, t + 0.04, *size, 30)[0]


def dressed(video: Path, T: list[list[dict]], size: tuple[int, int], folder: Path) -> list[dict]:
    """Titles as things: every line with its place, colour and letters, and the sign beside it."""
    import cv2
    out = []
    for n, g in enumerate(T):
        a, b = max(r["a"] for r in g) / RATE, min(r["b"] for r in g) / RATE
        pic = _sharp(video, (a + b) / 2, size)
        rows, signs = [], []
        for i, r in enumerate(g):
            q = _letters(pic, r)
            if q is None:
                continue
            q.pop("high")
            rows.append(q | {"t": r["t"], "a": 0.0})
            if s := _sign(pic, q):
                folder.mkdir(parents=True, exist_ok=True)
                f = folder / f"title{n}-{i}.png"
                cv2.imwrite(str(f), s[0])
                x, y, w, h = s[1]
                signs.append({"file": str(f), "x": x / size[0], "y": y / size[1], "w": w / size[0], "h": h / size[1], "a": 0.0})
        if not rows:
            continue
        if signs and len(rows) == 1 and signs[0]["x"] + signs[0]["w"] > rows[0]["x"]:
            signs = []
        every = [*rows, *signs]
        x, y = min(q["x"] for q in every), min(q["y"] for q in every)
        w, h = max(q["x"] + q["w"] for q in every) - x, max(q["y"] + q["h"] for q in every) - y
        for q in every:  # places inside a thing are counted from the thing
            q.update(x=(q["x"] - x) / w, y=(q["y"] - y) / h, w=q["w"] / w, h=q["h"] / h)
        for q in rows:
            q["middle"] = not signs
        out.append({"a": round(min(r["a"] for r in g) / RATE, 3), "b": round(max(r["b"] for r in g) / RATE, 3), "x": x, "y": y, "w": w, "h": h, "text": rows, "pictures": signs})
    return out


def spoken(video: Path, S: list[dict], F: np.ndarray, W: list[dict], size: tuple[int, int]) -> dict | None:
    """How the subtitles look: letters, size, colours, and where they stand beside a window and without one."""
    if not S:
        return None
    h, w = F.shape[1:3]
    for r in S:
        c = F[min(len(F) - 1, (r["a"] + r["b"]) // 2)][round(r["y"] * h):round((r["y"] + r["h"]) * h) + 1, round(r["x"] * w):round((r["x"] + r["w"]) * w) + 1]
        r["strong"] = _strong(c)
    look = []
    for r in sorted(S, key=lambda r: -len(r["t"]))[:8]:
        if q := _letters(_sharp(video, (r["a"] + r["b"]) / 2 / RATE, size), r):
            look.append(q | {"t": r["t"]})
    if not look:
        return None
    font = max(pattern.FACES, key=lambda f: sum(q["near"].get(f, -1.0) for q in look))
    inside = lambda r: any(q["a"] <= (r["a"] + r["b"]) / 2 < q["b"] for q in W)
    mid = lambda L: round(float(np.median([r["y"] + r["h"] / 2 for r in L])), 4)
    with_, without = [r for r in S if inside(r)], [r for r in S if not inside(r)]
    hue = [r["strong"] for r in S if r["strong"]]
    text = [r["t"] for r in S]
    return {"font": font, "size": round(float(np.median([pattern._font_size(font, q["t"], q["high"]) / size[1] for q in look])), 4), "colour": "#ffffff", "x": 0.5, "y": mid(without or with_), "beside": mid(with_) if with_ else None,
            "accent": pattern._hex(np.median(hue, axis=0)) if len(hue) >= 2 else "", "often": round(len(hue) / len(S), 3), "rows": 1, "bar": None, "case": "upper" if np.mean([t.upper() == t for t in text]) > 0.6 else "as said",
            "stops": float(np.mean([t[-1:] in ".,!?" for t in text])) > 0.25, "words": max(1, round(float(np.median([len(t.split()) for t in text])))), "wide": round(float(np.percentile([r["w"] for r in S], 90)), 3), "seen": len(S)}


def script(S: list[dict], heard: list[list]) -> list[list]:
    """What is said, word by word with times, read from the subtitles. What was heard fills the time before the first of them.
    Nobody writes full stops into subtitles, but a new sentence begins with a capital letter."""
    S = sorted(S, key=lambda r: r["a"])
    first = S[0]["a"] / RATE
    out = [w for w in heard if w[2] <= first + 0.1]
    if out and out[-1][0][-1:] not in ".!?":
        out[-1] = [out[-1][0] + ".", *out[-1][1:]]
    for i, r in enumerate(S):
        W = r["t"].replace(".output", " output").split()
        a, b = r["a"] / RATE, r["b"] / RATE
        long = [len(w) + 2 for w in W]
        at = np.cumsum([0, *long]) / sum(long)
        L = [[w, round(a + (b - a) * u, 2), round(a + (b - a) * v, 2)] for w, u, v in zip(W, at, at[1:])]
        nxt = S[i + 1] if i + 1 < len(S) else None
        if L and (nxt is None or nxt["t"][:1].isupper() and not nxt.get("strong") and nxt["t"].split()[0][1:].islower()):
            L[-1][0] = L[-1][0].rstrip(".,") + "."
        out += L
    return out


# ---- an opening with somebody cut out in front of black --------------------------------------------------------------
def opening(F: np.ndarray, W: list[dict]) -> dict | None:
    """A reel that begins with a recording above, which fades into black, and a head in front of the black: {b: its end, cuts, edge: where the recording has faded, 0..1}, in looks."""
    h, w = F.shape[1:3]
    side = np.concatenate([F[:, round(0.5 * h):round(0.62 * h), :round(0.1 * w)], F[:, round(0.5 * h):round(0.62 * h), -round(0.1 * w):]], axis=2).max(3)
    top = F[:, round(0.05 * h):round(0.25 * h)].max(3)
    on = (np.median(side, axis=(1, 2)) < 45) & ((top > 60).mean((1, 2)) > 0.6)
    n = int(np.argmin(on[2:])) + 2 if not on[2:].all() else len(on)
    if n < 1.5 * RATE or not on[2:8].all() or n > 0.4 * len(F):
        return None
    q = F[:n, round(0.35 * h):round(0.95 * h), ::3][:, ::3].astype(np.int16)
    d = np.array([0.0, *[(np.abs(b - a).max(2) > 30).mean() for a, b in zip(q, q[1:])]])
    cuts = [int(i) for i in np.flatnonzero(d > max(0.45, 3 * np.median(d[1:]))) if 4 < i < n - 4]
    last = cuts[-1] if cuts else 0
    rows = np.median(F[last + 2:n].max(3)[:, :, [*range(round(0.08 * w)), *range(w - round(0.08 * w), w)]], axis=(0, 2))
    edge = next((y for y in range(round(0.12 * h), round(0.6 * h)) if rows[y:y + 6].max() < 30), round(0.35 * h))
    return {"b": n, "cuts": [c for i, c in enumerate(cuts) if not i or c - cuts[i - 1] > 3], "edge": round(edge / h, 3)}


# ---- all of it -------------------------------------------------------------------------------------------------------
def study(video: Path, size: tuple[int, int], seconds: float, heard: list, read: Callable, folder: Path, tell: Callable[[float], None] = lambda k: None) -> dict | None:
    """The windows, titles, subtitles, script and opening of a talking reel, times in seconds and places 0..1. None: it is not built like that."""
    if seconds > 180:
        return None
    w, h = pattern.small(*size, 640)
    F = pattern.frames(video, 0, seconds, w, h, RATE)
    W = windows(F)
    if len(W) < 2:
        return None
    L = lines(F, W, read, tell)
    S = subtitles(L, len(F))
    T = room(titles(L, S, len(F)), len(F))
    bands = {r["band"] for r in S}
    first = min((r["a"] for r in S), default=0)
    T = [g for g in T if not any(abs(g[0]["y"] + g[0]["h"] / 2 - b) < 0.02 for b in bands) or g[0]["a"] < first]
    stage = opening(F, W)
    if stage:  # what is written there belongs to the opening
        early = [r for r in L if re.search(r"[^\W\d_]{3}", r["t"]) and r["a"] < stage["b"] - 2 and (not stage["cuts"] or r["a"] >= stage["cuts"][0] - 2)]
        T = [g for g in T if g[0]["a"] >= stage["b"] - 2]
        S = [r for r in S if r["a"] >= stage["b"] - 6]
        stage = {"b": stage["b"] / RATE, "cuts": [c / RATE for c in stage["cuts"]], "edge": stage["edge"], "y": round(float(np.median([r["y"] + r["h"] / 2 for r in early])), 4) if early else None}
    out = [{"a": q["a"] / RATE, "b": (q["b"] - 1) / RATE + 0.03, "box": [q["box"][0] / w, q["box"][1] / h, q["box"][2] / w, q["box"][3] / h], "round": q["round"], "tone": [round(float(v), 4) for v in _tone(F[q["a"]:q["b"], q["box"][1]:q["box"][3], q["box"][0]:q["box"][2]])]} for q in W]
    if stage:
        k = _tone(F[2:round(stage["b"] * RATE) - 2, :round(0.2 * h)])
        near = [float(np.minimum(k, np.array(q["tone"])).sum()) for q in out]
        best = max(range(len(out)), key=lambda i: near[i] + 0.02 * (out[i]["b"] - out[i]["a"]))
        stage["film"] = best if near[best] > 0.45 else None
    look = spoken(video, S, F, W, size)
    if look:  # one hand set all of it: the letters of the subtitles are the ones measured best
        family = look["font"].split("-")[0]
        kin = [f for f in pattern.FACES if f.startswith(family + "-")]
        titles_ = dressed(video, T, size, folder)
        for q in (q for t in titles_ for q in t["text"]):
            best, own = max(q["near"].values(), default=0.0), max(kin, key=lambda f: q["near"].get(f, -1.0))
            q["font"] = own if q["near"].get(own, -1.0) > best - 0.12 else max(q["near"], key=q["near"].get)
            if q["font"] in kin and q["near"].get(look["font"], -1.0) > q["near"][own] - 0.12:  # one step bolder or thinner is a matter of a blurred edge
                q["font"] = look["font"]
            q.pop("near")
    else:
        titles_ = dressed(video, T, size, folder)
        for q in (q for t in titles_ for q in t["text"]):
            q["font"] = max(q["near"], key=q["near"].get) if q["near"] else "Poppins-700"
            q.pop("near")
    return {"windows": out, "titles": titles_, "look": look, "words": script(S, heard) if S else heard, "opening": stage}


def _tone(G: np.ndarray) -> np.ndarray:
    """Which colours are in it, however it is cut."""
    q = (G[::3, ::4, ::4] // 43).reshape(-1, 3).astype(int)
    n = np.bincount(q[:, 0] * 36 + q[:, 1] * 6 + q[:, 2], minlength=216)
    return n / n.sum()
