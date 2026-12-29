"""The recordings of apps and websites a reel shows, taken over as they are. The window is followed picture by picture, so its zooms and the way it
comes and goes come along. Only what is inside it is taken: not the person behind it, and not the reel's own subtitles, which are painted out."""
from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Iterator

import numpy as np

from .. import ffmpeg
from . import doing, pattern

VERSION = 2
FPS = 30
SMALLEST = 0.05       # of the picture: a window is larger than this
SLOW, FAST = 0.7, 1.5  # a recording may be stretched this much; beyond that it stands still at its end, or ends earlier


# ---- where the window is ---------------------------------------------------------------------------------------------
def _box(new: np.ndarray) -> tuple[int, int, int, int] | None:
    """The upright rectangle of what is new: every side of it is covered along most of its length."""
    import cv2
    m = cv2.morphologyEx(new.astype(np.uint8), cv2.MORPH_CLOSE, np.ones((13, 13), np.uint8))
    n, lab, st, _ = cv2.connectedComponentsWithStats(m)
    if n < 2:
        return None
    k = 1 + int(np.argmax(st[1:, 4]))
    m = lab == k
    x, y, w, h = (int(v) for v in st[k, :4])
    u, v = x + w, y + h
    for _ in range(3):  # an arm beside the window makes it too wide first, and then too high
        if u - x < 9 or v - y < 9:
            return None
        cols = np.flatnonzero(m[y:v, x:u].mean(0) > 0.6)
        if not len(cols):
            return None
        x, u = x + int(cols[0]), x + int(cols[-1]) + 1
        rows = np.flatnonzero(m[y:v, x:u].mean(1) > 0.6)
        if not len(rows):
            return None
        y, v = y + int(rows[0]), y + int(rows[-1]) + 1
    return x, y, u, v


def _calm(L: np.ndarray, n: int) -> np.ndarray:
    pad = np.pad(L, ((n // 2, n // 2), (0, 0)), mode="edge")
    return np.median(np.lib.stride_tricks.sliding_window_view(pad, n, axis=0), axis=-1)


def follow(video: Path, a: float, b: float, size: tuple[int, int], lo: float, hi: float) -> dict | None:
    """The window between about a and b, inside the uncut stretch lo to hi: {a, b, round, at: one [x, y, x2, y2] for each picture}, places 0..1."""
    import cv2
    w, h = pattern.small(*size, 960)
    soft = lambda f: cv2.GaussianBlur(f, (5, 5), 0).astype(np.int16)
    walls = []
    for u, v in ((a - 0.9, a - 0.3), (b + 0.3, b + 0.9)):  # the filming without it, before and after
        u, v = max(lo + 0.05, u), min(hi - 0.05, v)
        if v - u > 0.12 and len(F := pattern.frames(video, u, v, w, h, 10)):
            walls.append(soft(np.median(F, axis=0).astype(np.uint8)))
    if not walls:
        return None
    a0, b0 = max(lo, a - 0.6), min(hi, b + 0.6)
    boxes: list[tuple | None] = []
    corner = None
    for f in stream(video, a0, b0, (w, h)):
        s = soft(f)
        new = np.min([np.abs(s - q).max(2) for q in walls], axis=0) > pattern.STEP
        q = _box(new)
        boxes.append(q if q and (q[2] - q[0]) * (q[3] - q[1]) > SMALLEST * w * h else None)
        if boxes[-1] and len(boxes) == round((a + b) / 2 * FPS - a0 * FPS):
            corner = new[q[1]:q[3], q[0]:q[2]]
    there = [i for i, q in enumerate(boxes) if q]
    if len(there) < 0.5 * FPS:
        return None
    # the longest run, small holes allowed
    runs, at = [], there[0]
    for i, k in zip(there, [*there[1:], None]):
        if k is None or k - i > 8:
            runs.append((at, i))
            at = k
    i0, i1 = max(runs, key=lambda r: r[1] - r[0])
    last, L = None, []
    for q in boxes[i0:i1 + 1]:
        last = q or last
        L.append(last)
    B = np.array(L, np.float32)
    quick, slow = _calm(B, 5), _calm(B, 15)
    still = np.abs(quick - slow).max(1, keepdims=True) < 5  # it does not move here: no trembling
    B = np.where(still, slow, quick) / np.array([w, h, w, h], np.float32)
    B[:, :2][B[:, :2] < 0.008] = 0
    B[:, 2:][B[:, 2:] > 0.992] = 1
    return {"a": round(a0 + i0 / FPS, 3), "b": round(a0 + (i1 + 1) / FPS, 3), "round": _round(corner) if corner is not None else 0.03, "at": [[round(float(v), 4) for v in q] for q in B]}


def _round(m: np.ndarray) -> float:
    """The radius of its corners, of its shorter side. Seen in the four corners only."""
    h, w = m.shape
    n = max(4, round(0.2 * min(w, h)))
    C = [m[:n, :n], m[:n, ::-1][:, :n], m[::-1][:n, :n], m[::-1, ::-1][:n, :n]]
    yy, xx = np.mgrid[0:n, 0:n] + 0.5
    best = (9.0, 0.0)
    for r in range(0, n + 1):
        full = np.hypot(np.maximum(r - xx, 0), np.maximum(r - yy, 0)) <= max(r, 0.1)
        best = min(best, (float(np.median([(c != full).mean() for c in C])), float(r)))
    return round(best[1] / min(w, h), 3)


def recordings(video: Path, P: dict) -> None:
    """Pieces of one window become one recording, with the way it moves. What stands inside it comes along with it."""
    P["tracks"] = {}
    size = tuple(P["size"])
    mine = sorted([t for t in P["things"] if t.get("what") == "app_screen" and not t.get("whole")], key=lambda t: t["a"])
    groups: list[list[dict]] = []
    scene = lambda t: next((s for s in P["scenes"] if s["a"] - 0.05 <= (t["a"] + t["b"]) / 2 <= s["b"] + 0.05), {"a": 0.0, "b": P["seconds"]})
    for t in mine:
        if groups and t["a"] < max(q["b"] for q in groups[-1]) + 0.3 and scene(t) == scene(groups[-1][0]):
            groups[-1].append(t)
        else:
            groups.append([t])
    for G in groups:
        s, first = scene(G[0]), max(G, key=lambda t: t["w"] * t["h"])
        q = follow(video, min(t["a"] for t in G), max(t["b"] for t in G), size, s["a"], s["b"])
        if not q:
            continue
        B = np.array(q["at"])
        x, y, u, v = (float(n) for n in np.median(B, axis=0))
        first.update(a=q["a"], b=q["b"], x=x, y=y, w=u - x, h=v - y, round=q["round"], come="cut", took=0.0, go="cut")
        P["tracks"][first["id"]] = q["at"]
        inside = lambda t: min(t["b"], q["b"]) - max(t["a"], q["a"]) > 0.5 * (t["b"] - t["a"]) and (max(0, min(t["x"] + t["w"], u) - max(t["x"], x)) * max(0, min(t["y"] + t["h"], v) - max(t["y"], y))) > 0.6 * t["w"] * t["h"]
        P["things"] = [t for t in P["things"] if t is first or not (any(t is g for g in G) or inside(t))]
    P["things"].sort(key=lambda t: (t["a"], t["y"]))


# ---- the reel's own subtitles go -------------------------------------------------------------------------------------
def stream(video: Path, a: float, b: float, size: tuple[int, int], rows: tuple[int, int] | None = None) -> Iterator[np.ndarray]:
    """Picture after picture, blue green red. rows: only this strip of it."""
    w, h = size
    y0, y1 = rows or (0, h)
    cut = f",crop={w}:{y1 - y0}:0:{y0}:exact=1" if rows else ""
    cmd = [ffmpeg.require("ffmpeg"), "-v", "error", "-ss", f"{a:.3f}", "-i", str(video), "-t", f"{max(0.04, b - a):.3f}", "-an", "-vf", f"fps={FPS},scale={w}:{h}:flags=lanczos,format=bgr24{cut}", "-f", "rawvideo", "-"]
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, creationflags=ffmpeg._CREATE_NO_WINDOW)
    n = w * (y1 - y0) * 3
    try:
        while len(d := p.stdout.read(n)) == n:
            yield np.frombuffer(d, np.uint8).reshape(y1 - y0, w, 3)
    finally:
        p.stdout.close()
        p.kill()
        p.wait()


def strip_of(look: dict, h: int) -> tuple[int, int]:
    half = 0.5 * look["size"] * 1.35 * look["rows"] + 0.022
    return max(0, round((look["y"] - half) * h) // 2 * 2), min(h, round((look["y"] + half) * h) // 2 * 2)


def written(S: np.ndarray, top: int, size: tuple[int, int], look: dict, words: list, a: float, read) -> np.ndarray:
    """Which pixels of the strip S (all its pictures) belong to a subtitle."""
    import cv2
    from rapidfuzz import fuzz
    W, H = size
    flat = lambda s: "".join(c for c in s.lower() if c.isalnum())
    n, h = S.shape[:2]
    bar = look.get("bar") or {}
    every, found, was = 5, [], None
    for i in range(0, n, every):
        g = cv2.resize(S[i], (W // 4, max(4, h // 4)), interpolation=cv2.INTER_AREA).astype(np.int16)
        if was is not None and (np.abs(g - was).max(2) > 40).mean() < 0.004:  # nothing changed: the same words
            found.append(found[-1])
            continue
        was = g
        k = min(1.0, 1280 / max(W, H))
        pic = np.full((round(H * k), round(W * k), 3), 128, np.uint8)  # the reader needs a whole picture: it blows a narrow strip up
        s = cv2.resize(S[i], (round(W * k), max(1, round(h * k))), interpolation=cv2.INTER_AREA)
        y = min(round(top * k), pic.shape[0] - s.shape[0])
        pic[y:y + s.shape[0]] = s
        t = a + i / FPS
        said = flat("".join(w for w, u, v in words if t - 3 < v and u < t + 3))
        here = []
        for d in read(pic):
            q, x = flat(d.text), d.box
            middle = abs(x.y + x.h / 2 - look["y"]) < 0.5 * look["size"] * look["rows"] + 0.008
            if middle and x.h > 0.45 * look["size"] and (len(q) > 2 and fuzz.partial_ratio(q, said) > 70 or q and abs(x.x + x.w / 2 - look["x"]) < 0.04):
                here.append((x.x, x.y, x.x + x.w, x.y + x.h))
        found.append(here)
    M = np.zeros((n, h, W), bool)
    px, up, down = max(0.35 * look["size"] * H / W, bar.get("side", 0) + 0.006), max(0.3 * look["size"], bar.get("up", 0) + 0.006), max(0.35 * look["size"], bar.get("down", 0) + 0.008)
    for j, L in enumerate(found):
        i = j * every
        for x, y, u, v in L:
            M[max(0, i - every):i + every + 1, max(0, round((y - up) * H) - top):max(0, round((v + down) * H) - top), max(0, round((x - px) * W)):round((u + px) * W)] = True
    return M


def painted(S: np.ndarray, M: np.ndarray) -> np.ndarray:
    """The strip without what is marked. First from another moment, when the same thing stood there without words over it; the rest from around it."""
    import cv2
    out = S.copy()
    n = len(S)
    small = S[:, ::4, ::8].astype(np.int16)
    free = ~M[:, ::4, ::8]
    for i in np.flatnonzero(M.any((1, 2))):
        left = M[i].copy()
        for step in (6, 12, 18, 27, 36, 48, 60, 75, 90, 120):
            for j in (i - step, i + step):
                if not 0 <= j < n or not left.any():
                    continue
                gain = left & ~M[j]
                both = free[i] & free[j]
                if gain.any() and both.sum() > 50 and (np.abs(small[i] - small[j]).max(2)[both] > 14).mean() < 0.02:  # around it nothing has moved
                    out[i][gain] = S[j][gain]
                    left &= ~gain
        if left.any():
            ys, xs = np.nonzero(left)
            y0, y1, x0, x1 = max(0, ys.min() - 12), ys.max() + 13, max(0, xs.min() - 12), xs.max() + 13
            c, m = out[i][y0:y1, x0:x1], left[y0:y1, x0:x1].astype(np.uint8)
            k = 0.5  # half the size: four times as fast, and what is guessed is soft anyway
            small_c = cv2.resize(c, None, fx=k, fy=k, interpolation=cv2.INTER_AREA)
            g = cv2.inpaint(small_c, cv2.dilate(cv2.resize(m, small_c.shape[1::-1], interpolation=cv2.INTER_NEAREST), np.ones((3, 3), np.uint8)), 4, cv2.INPAINT_TELEA)
            g = cv2.resize(g, c.shape[1::-1], interpolation=cv2.INTER_LINEAR)
            c[m > 0] = g[m > 0]
    return out


# ---- the film --------------------------------------------------------------------------------------------------------
def when(n: int, long: float) -> np.ndarray:
    """Which of n pictures is seen at every moment of a stretch of this length."""
    k = min(FAST, max(SLOW, n / FPS / max(0.1, long)))
    return np.minimum(n - 1, (np.arange(max(1, round(long * FPS))) * k).astype(int))


def _window(q: list[float], r: float, W: int, H: int) -> np.ndarray:
    """How much of every pixel lies in it. Where it leaves the picture it has no corners."""
    x, y, u, v = (q[0] * W + 1.5, q[1] * H + 1.5, q[2] * W - 1.5, q[3] * H - 1.5)
    R = r * min(u - x, v - y)
    x, y, u, v = (x if q[0] > 0 else -R - 2), (y if q[1] > 0 else -R - 2), (u if q[2] < 1 else W + R + 2), (v if q[3] < 1 else H + R + 2)
    xx, yy = np.arange(W, dtype=np.float32) + 0.5, np.arange(H, dtype=np.float32)[:, None] + 0.5
    dx, dy = np.maximum(np.maximum(x + R - xx, xx - (u - R)), 0), np.maximum(np.maximum(y + R - yy, yy - (v - R)), 0)
    return (np.clip(R + 0.5 - np.hypot(dx, dy), 0, 1) * 255).astype(np.uint8)


def film(video: Path, P: dict, t: dict, long: float, size: tuple[int, int], read, out: Path) -> Path:
    """The recording t of the reel as a film with nothing around it, exactly this long. read: gives the reader, asked for only when there are subtitles to remove."""
    if out.is_file():
        return out
    W, H = size
    old = next(q for q in P["things"] if q["id"] == t.get("of", t["from"]))
    a, b = old["a"], old["b"]
    track = P.get("tracks", {}).get(old["id"])
    down = round(t.get("down", 0.0) * H)
    doing.say("Taking over a recording of the reel", old.get("shows") or old.get("name") or "", by="This app")
    look, strip, rows = P.get("captions"), None, None
    if look:
        rows = strip_of(look, H)
        if track and P.get("talk"):  # the subtitles stand above the window there, never on it
            look = None
    if look:
        S = np.stack(list(stream(video, a, b, size, rows)))
        M = written(S, rows[0], size, look, P.get("words", []), a, read())
        strip = painted(S, M) if M.any() else None
        del S, M
    x, y, w, h = P.get("area") or pattern.WHOLE
    bars = not track and w * h < 0.98
    n = max(1, len(track) if track else round((b - a) * FPS))
    order = when(n, long)
    out.parent.mkdir(parents=True, exist_ok=True)
    half = out.with_name(out.stem + ".part.mov")
    enc = subprocess.Popen([ffmpeg.require("ffmpeg"), "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "bgra", "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-", "-c:v", "qtrle", "-pix_fmt", "argb", str(half)],
                           stdin=subprocess.PIPE, stderr=subprocess.DEVNULL, creationflags=ffmpeg._CREATE_NO_WINDOW)
    try:
        k, pic = 0, None
        for i, f in enumerate(stream(video, a, b, size)):
            if k >= len(order):
                break
            if order[k] > i:
                pic = f
                continue
            f = f.copy()
            if strip is not None and i < len(strip):
                f[rows[0]:rows[1]] = strip[i]
            if bars:  # nothing of what stands in the bars comes along
                c = f[round(y * H):round((y + h) * H), round(x * W):round((x + w) * W)].copy()
                f[:] = np.median(np.concatenate([f[:2].reshape(-1, 3), f[-2:].reshape(-1, 3)]), axis=0)
                f[round(y * H):round((y + h) * H), round(x * W):round((x + w) * W)] = c
            alpha = _window(track[min(i, n - 1)], t["round"], W, H) if track else np.full((H, W), 255, np.uint8)
            if down:  # the user's face is larger than the one in the reel: the window makes room
                f, alpha = np.roll(f, down, axis=0), np.roll(alpha, down, axis=0)
                alpha[:down] = 0
            pic = np.dstack([f, alpha]).tobytes()
            while k < len(order) and order[k] <= i:
                enc.stdin.write(pic)
                k += 1
        while k < len(order) and isinstance(pic, bytes):  # the last picture stays
            enc.stdin.write(pic)
            k += 1
        enc.stdin.close()
        if enc.wait() or not k:
            raise RuntimeError("a recording of the reel could not be written")
    finally:
        if enc.poll() is None:
            enc.kill()
            enc.wait()
    half.replace(out)
    return out
