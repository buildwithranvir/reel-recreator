"""Study the reference reel: where the picture is, how every shot zooms, and how one shot becomes the next."""
from __future__ import annotations

import cv2
import numpy as np

from ..frames import load_frames, scaled_size
from . import moves, vision


def picture(fr: np.ndarray) -> tuple[float, float, float, float]:
    """(x, y, w, h), 0..1: the part that moves. Black or static bars around it are left out."""
    some = fr[np.linspace(0, len(fr) - 1, min(40, len(fr))).astype(int)].astype(np.float32)
    s, still = some.mean(3), some.mean(0)

    def bar(part, edge) -> bool:
        """Is this a bar, or a wall behind somebody who sits still? A bar has one colour, and a line where it ends."""
        if not part.size:
            return True
        off = np.abs(part - np.median(part.reshape(-1, 3), 0)).max(2)
        return (off < 5).mean() > .75 or (off < 16).mean() > .6 and (np.abs(edge).max(1) > 14).mean() > .6
    act = s.std(0) > 5

    def run(v):
        on = np.concatenate([[0], (v > .35).astype(int), [0]])
        a, b = np.nonzero(np.diff(on) == 1)[0], np.nonzero(np.diff(on) == -1)[0]
        if not len(a):
            return 0.0, 1.0
        k = int(np.argmax(b - a))
        return a[k] / len(v), b[k] / len(v)

    y0, y1 = run(act.mean(1))
    H = act.shape[0]
    x0, x1 = run(act[int(y0 * H):max(int(y0 * H) + 1, int(y1 * H))].mean(0))
    if y1 - y0 > .88 or y1 - y0 < .2:
        y0, y1 = 0.0, 1.0
    a, b = int(y0 * H), int(y1 * H)
    if a > 2 and not bar(still[:a - 1], still[min(H - 1, a + 2)] - still[a - 3]):
        y0 = 0.0
    if b < H - 2 and not bar(still[b + 1:], still[min(H - 1, b + 2)] - still[b - 3]):
        y1 = 1.0
    if x1 - x0 > .9 or x1 - x0 < .3:
        x0, x1 = 0.0, 1.0
    W, rows = act.shape[1], still[int(y0 * H):max(int(y0 * H) + 1, int(y1 * H))]
    a, b = int(x0 * W), int(x1 * W)
    if a > 2 and not bar(rows[:, :a - 1], rows[:, min(W - 1, a + 2)] - rows[:, a - 3]):
        x0 = 0.0
    if b < W - 2 and not bar(rows[:, b + 1:], rows[:, min(W - 1, b + 2)] - rows[:, b - 3]):
        x1 = 1.0
    return float(x0), float(y0), float(x1 - x0), float(y1 - y0)


def _rate(a, b, ma):
    """Growth of the picture from one frame to the next (log), or None."""
    p = cv2.goodFeaturesToTrack(a, 400, .01, 6, mask=ma)
    if p is None or len(p) < 20:
        return None
    q, s, _ = cv2.calcOpticalFlowPyrLK(a, b, p, None, winSize=(25, 25), maxLevel=4)
    r, s2, _ = cv2.calcOpticalFlowPyrLK(b, a, q, None, winSize=(25, 25), maxLevel=4)
    g = (s[:, 0] == 1) & (s2[:, 0] == 1) & (np.abs(r - p).reshape(-1, 2).max(1) < 1)
    if g.sum() < 15:
        return None
    M, i = cv2.estimateAffinePartial2D(p[g], q[g], ransacReprojThreshold=1.5)
    if M is None or i.mean() < .4:
        return None
    return float(np.log(max(.2, np.hypot(M[0, 0], M[1, 0]))))


def zoom_curve(rates: list, n: int, cap: float = .20) -> list[float]:
    """The shot's zoom as log scale per frame, from what could be measured."""
    flat = [round(float(x), 5) for x in np.linspace(0, min(.02, .0012 * n), n)]
    v = np.array([np.nan if r is None else r for r in rates], np.float32)
    if len(v) < 2 or np.isnan(v).mean() > .5:
        return flat
    idx = np.arange(len(v))
    ok = ~np.isnan(v)
    v = np.interp(idx, idx[ok], v[ok])
    if len(v) >= 3:
        p = np.pad(v, 1, mode="edge")
        v = np.median(np.stack([p[:-2], p[1:-1], p[2:]]), 0)
    v = np.clip(v, -.06, .06)
    if abs(v.sum()) / (np.abs(v).sum() + 1e-6) < .6:  # a moving hand, not a zoom
        v = np.full_like(v, np.clip(v.mean() * .5, -.002, .002))
    else:
        v = np.convolve(np.pad(v, 2, mode="edge"), np.array([.06, .24, .4, .24, .06]), "valid")
    c = np.concatenate([[0], np.cumsum(v)])
    span = float(np.ptp(c))
    if span < .006:
        return flat
    if span > cap:
        c *= cap / span
    return [round(float(x), 5) for x in np.interp(np.linspace(0, len(c) - 1, n), np.arange(len(c)), c)]


def transition(g: np.ndarray, c: int, a0: int, b1: int, rates: list) -> str | None:
    """How the reference goes over the cut at frame c. a0..c and c..b1 are the two shots; g: grey frames."""
    lum = lambda k: float(g[k].mean()) / 255  # noqa: E731
    level = lambda a, b: float(np.median([lum(k) for k in range(a, max(a + 1, b))]))  # noqa: E731
    if max(lum(k) for k in range(max(a0, c - 2), min(b1, c + 3))) > max(level(a0, c), level(c, b1)) + .16:
        return "flash"
    r = [rates[k] for k in range(max(a0, c - 3), min(len(rates), c + 3)) if k != c - 1 and rates[k] is not None]
    big = max(r, key=abs, default=0.0)
    if abs(big) > .045:
        return "zoomin" if big > 0 else "zoomout"
    fine = lambda k, d: float(np.abs(cv2.Sobel(g[k], cv2.CV_32F, 1 - d, d)).mean())  # noqa: E731
    for e, (lo, hi) in ((c - 1, (a0, c)), (c, (c, b1))):
        if hi - lo < 5:
            continue
        rx = fine(e, 0) / (np.median([fine(k, 0) for k in range(lo, hi)]) + 1e-3)
        ry = fine(e, 1) / (np.median([fine(k, 1) for k in range(lo, hi)]) + 1e-3)
        if rx < .5 and ry > rx * 1.4:
            return "whipl"
        if ry < .5 and rx > ry * 1.4:
            return "whipu"
        if rx < .45 and ry < .45:
            return "zoomin"
    return None


def colour(f: np.ndarray) -> list[float]:
    """The look of a picture: mean and spread of L, a, b (0..1, a and b around 0), without the brightest specks
    (captions, lamps)."""
    lab = cv2.cvtColor(f, cv2.COLOR_BGR2LAB).reshape(-1, 3).astype(np.float32) / 255
    lab = lab[lab[:, 0] < np.percentile(lab[:, 0], 97)]
    lab[:, 1:] -= 128 / 255
    return [round(float(v), 4) for v in (*lab.mean(0), *lab.std(0))]


def settle(cuts: list[int], n: int, inserts=()) -> list[int]:
    """Cuts without the double ones: a blur or a flash two frames long is the way over a cut, not a shot. inserts: cuts
    around a shot of a frame or two that really is one."""
    out: list[int] = []
    keep = set(inserts)
    for c in sorted({c for c in cuts if 1 <= c <= n - 2}):
        if not out or c - out[-1] > 2 or c in keep and out[-1] in keep:
            out.append(c)
    return out


REACH = 14  # frames a fade may take on each side of a cut
BLACK = 12


def _ramp(L: np.ndarray, at: int, way: int, most: int) -> list[float]:
    """How bright the pictures are on the way to the black at frame at, seen from it: way -1 looks back, 1 ahead."""
    run, k, flat = [], at + way, 0
    while 0 <= k < len(L) and len(run) < most:
        if run and L[k] < max(run) * 1.03:
            flat += 1
            if flat > 2:
                break
        else:
            flat = 0
        run.append(float(L[k]))
        k += way
    if not run or max(run) < 1:
        return []
    r = np.maximum.accumulate(run) / max(run)
    r = r[:int(np.argmax(r >= .95))]
    if np.diff([0.0, *r, 1.0]).max() > .4 or len(r) > 3 and np.abs(r - np.linspace(0, 1, len(r) + 2)[1:-1]).mean() > .17:  # a covered lens or a dark scene, not an even fade
        return []
    return [round(float(x), 3) for x in r]


def dips(g: np.ndarray, shots: list[dict]) -> None:
    """Fades to and from black. The cut goes to the black frame, and a shot remembers how it goes dark: dim = [in, out], how bright its first
    and last frames are. Without this a few dark frames of one shot stand at the edge of the next. g: small grey pictures."""
    n = len(g)

    def light(a: int, b: int) -> np.ndarray:
        """Brightness without the text, which stays when the picture goes."""
        part = g[a:b]
        text = cv2.dilate((part.min(0) > 50).astype(np.uint8), np.ones((3, 3))) > 0
        rest = part[:, ~text] if (~text).mean() > .2 else part.reshape(len(part), -1)
        return rest.astype(np.float32).mean(1)

    for s in shots:
        s["dim"] = [[], []]
    for p, s in zip([None, *shots], [*shots, None]):  # every place where one shot becomes the next, and both ends
        c = s["a"] if s else n
        lo = max(p["a"] + 3, c - REACH) if p else 0
        hi = min(s["b"] - 3, c + REACH + 1) if s else n
        if hi - lo < 5:
            continue
        L = light(lo, hi)
        at = int(L.argmin()) if p and s else 0 if s else len(L) - 1
        at = int(np.argmax(L[:at + 1] <= L[at] + 1))
        before = _ramp(L, at, -1, REACH) if p else []
        after = _ramp(L, at, 1, REACH) if s else []
        left, right = float(L[:at + 1].max()), float(L[at:].max())
        if L[at] > BLACK or p and L[at] > .3 * left or s and L[at] > .5 * right or max(len(before), len(after)) < 3:
            continue
        if p and len(before) >= 2:
            p["dim"][1] = before[::-1]
        if s and len(after) >= 2:
            s["dim"][0] = [0.0, *after]
        if p and s and lo + at != c:
            p["b"] = s["a"] = lo + at
    for s in shots:
        m = s["b"] - s["a"]
        if len(s["curve"]) != m and len(s["curve"]) > 2:
            s["curve"] = [round(float(x), 5) for x in np.interp(np.linspace(0, len(s["curve"]) - 1, m), np.arange(len(s["curve"])), s["curve"])]


def stands(g: np.ndarray, shots: list[dict]) -> None:
    """still: the edge of the picture does not zoom, so what looked like a zoom was somebody moving."""
    h, w = g.shape[1:]
    edge = np.zeros((h, w), np.uint8)
    top = int(h * (.55 if h > w else 1))  # below it, somebody close to the camera fills the picture
    edge[:top, :int(w * .24)] = edge[:top, int(w * .76):] = 255
    for s in shots:
        c = s["curve"]
        span = max(c) - min(c) if len(c) > 2 else 0
        s["still"] = False
        if span <= .02:
            continue
        a, b = s["a"] + len(s["dim"][0]), s["b"] - len(s["dim"][1])
        at = np.unique(np.linspace(a, b - 1, max(2, min(8, (b - a) // 4 + 1))).round().astype(int))
        r = [_rate(g[x], g[y], edge) for x, y in zip(at, at[1:])]
        r = [x for x in r if x is not None]
        if len(r) >= max(1, .5 * (len(at) - 1)):
            s["still"] = abs(float(np.sum(r))) < .4 * span
        else:  # a plain wall says nothing: a little growing of somebody in front of it is most likely their own
            s["still"] = bool(s.get("face")) and span < .1


def finish(video, probe, d: dict) -> dict:
    """What older versions did not measure: fades and cameras that stand still."""
    w, h = scaled_size(probe.width, probe.height, 360)
    g = load_frames(video, w, h, gray=True)
    x0, y0, x1, y1 = (int(v) for v in (d["pic"][0] * w, d["pic"][1] * h, (d["pic"][0] + d["pic"][2]) * w, (d["pic"][1] + d["pic"][3]) * h))
    g = np.ascontiguousarray(g[:, y0:y1, x0:x1])
    dips(g[:, ::2, ::2], d["shots"])
    stands(g, d["shots"])
    d["dips"] = True
    return d


def study(video, probe, cut_frames: list[int], progress=lambda f, m="": None, inserts=()) -> dict:
    """{pic, n, shots: [{a, b, curve, tr, lum, move, face, emb, ...}]}"""
    w, h = scaled_size(probe.width, probe.height, 480)
    fr = load_frames(video, w, h)[..., ::-1]
    pic = picture(fr)
    x0, y0, x1, y1 = int(pic[0] * w), int(pic[1] * h), int((pic[0] + pic[2]) * w), int((pic[1] + pic[3]) * h)
    fr = np.ascontiguousarray(fr[:, y0:y1, x0:x1])
    g = np.stack([cv2.cvtColor(f, cv2.COLOR_BGR2GRAY) for f in fr])
    n = len(fr)
    rates = []
    for k in range(n - 1):  # captions are painted on top and do not zoom: white letters are not tracked
        white = cv2.dilate((g[k] > 215).astype(np.uint8), np.ones((9, 9)))
        rates.append(_rate(g[k], g[k + 1], ((1 - white) * 255).astype(np.uint8) if white.mean() < .4 else None))
        if k % 40 == 0:
            progress(.9 * k / n, "measuring the zooms")
    edges = [0, *settle(cut_frames, n, inserts), n]
    shots = []
    for i, (a, b) in enumerate(zip(edges, edges[1:])):
        m = (a + b) // 2
        f = vision.faces(fr[m])
        mv = [float(cv2.absdiff(g[k], g[k + 1]).mean()) for k in range(a, b - 1)]
        shots.append(dict(a=a, b=b, curve=zoom_curve(rates[a:b - 1], b - a), lum=float(g[a:b].mean()) / 255,
                          move=float(np.mean(mv)) if mv else 0.0, face=f[0] if f else None,
                          warm=float(fr[m][..., 2].mean() - fr[m][..., 0].mean()) / 255, lab=colour(fr[m]),
                          tr=transition(g, a, edges[i - 1], b, rates) if i else None))
    for s, e in zip(shots, vision.embed([fr[(s["a"] + s["b"]) // 2] for s in shots])):
        s["emb"] = e
    for p, s in zip(shots, shots[1:]):  # transitions that were filmed, not added
        s["how"] = moves.how(fr, g, s["a"], p["a"], s["b"], float(np.asarray(p["emb"]) @ np.asarray(s["emb"])))
    dips(g[:, ::2, ::2], shots)
    stands(g, shots)
    return dict(pic=pic, n=n, shots=shots, dips=True)
