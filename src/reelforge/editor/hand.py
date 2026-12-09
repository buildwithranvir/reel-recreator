"""The hand swipe: a hand sweeps past the lens, and behind it the place has changed.

find() looks for such a sweep in a clip, and for whips (the camera swinging round) that the next clip can start on.
The engine then lets the hand wipe from one clip to the other: the edge between them stays inside the hand, so it never shows.
Only real frames are used: phones drop some, and blended ones look like ghosts.
"""
from __future__ import annotations

import subprocess
from pathlib import Path

import cv2
import numpy as np

from ..ffmpeg import _CREATE_NO_WINDOW
from . import vision

W, H = 320, 180
LONGEST = 25.0  # seconds: longer clips are not looked through


def native(path: Path, w: int, h: int) -> tuple[np.ndarray, np.ndarray]:
    """(every frame of a clip as it was filmed, the time of each)."""
    r = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-vf", f"scale={w}:{h}", "-fps_mode", "passthrough", "-f", "rawvideo",
                        "-pix_fmt", "bgr24", "-"], capture_output=True, creationflags=_CREATE_NO_WINDOW)
    fr = np.frombuffer(r.stdout, np.uint8).reshape(-1, h, w, 3)
    q = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "frame=pts_time", "-of", "csv=p=0", str(path)],
                       capture_output=True, text=True, creationflags=_CREATE_NO_WINDOW)
    t = np.array([float(x.strip(",")) for x in q.stdout.split() if x.strip(",")])
    n = min(len(fr), len(t))
    return fr[:n], t[:n] - t[0]


def skin(f: np.ndarray) -> tuple[float, float, float, float]:
    """The largest patch of skin: (share of the picture, left end, right end, middle), 0..1."""
    h, w = f.shape[:2]
    y = cv2.cvtColor(cv2.GaussianBlur(f, (0, 0), 1.5), cv2.COLOR_BGR2YCrCb)
    m = ((y[..., 1] > 137) & (y[..., 1] < 180) & (y[..., 2] > 85) & (y[..., 2] < 128) & (y[..., 0] > 50)).astype(np.uint8)
    n, lab, st, c = cv2.connectedComponentsWithStats(cv2.morphologyEx(m, cv2.MORPH_OPEN, np.ones((5, 5), np.uint8)))
    if n < 2:
        return 0.0, 0.0, 0.0, .5
    k = 1 + int(np.argmax(st[1:, 4]))
    on = np.nonzero((lab == k).sum(0) / h > .25)[0]
    if not len(on):
        return float(st[k, 4] / (w * h)), 0.0, 0.0, float(c[k][0] / w)
    return float(st[k, 4] / (w * h)), float(on.min() / w), float((on.max() + 1) / w), float(c[k][0] / w)


def occluder(f: np.ndarray, ref: np.ndarray) -> tuple[float, float, float, float]:
    """Like skin(), for anything that passes right in front of the lens (a pole, a door, a sleeve): the part of the
    picture that is suddenly unlike the calm frame before it and has no detail of its own (it is too close to be sharp)."""
    h, w = f.shape[:2]
    a, b = (cv2.GaussianBlur(cv2.cvtColor(q, cv2.COLOR_BGR2GRAY), (0, 0), 2).astype(np.float32) for q in (f, ref))
    flat = cv2.GaussianBlur(np.abs(cv2.Laplacian(a, cv2.CV_32F)), (0, 0), 4) < 2.0
    m = ((np.abs(a - b) > 28) & flat).astype(np.uint8)
    m = cv2.morphologyEx(m, cv2.MORPH_OPEN, np.ones((7, 7), np.uint8))
    n, lab, st, c = cv2.connectedComponentsWithStats(m)
    if n < 2:
        return 0.0, 0.0, 0.0, .5
    k = 1 + int(np.argmax(st[1:, 4]))
    on = np.nonzero((lab == k).sum(0) / h > .55)[0]  # it stands from top to bottom, as a wipe does
    if not len(on):
        return 0.0, 0.0, 0.0, float(c[k][0] / w)
    return float(st[k, 4] / (w * h)), float(on.min() / w), float((on.max() + 1) / w), float(c[k][0] / w)


def sweeps(sk: np.ndarray) -> list[dict]:
    """Hand sweeps in a row of skin() readings: [{a, b (frames, b not included), dir, edges}]. edges: for each frame, how far
    across (0..1, in the direction of the sweep) the old picture has been wiped away: always a point inside the hand."""
    area, x0, x1, cx = sk.T
    n, out, i = len(sk), [], 0
    while i < n:
        if area[i] < .18:
            i += 1
            continue
        j = i
        while j < n and area[j] >= .18:
            j += 1
        peak = float(area[i:j].max())
        calm = float(np.median(np.r_[area[max(0, i - 8):i], area[j:j + 8]])) if i or j < n else 1.0
        run = cx[i:j]
        # large, short, with little skin before and after, and from one side to the other
        if 3 <= j - i <= 14 and peak > .34 and calm < .4 * peak and i >= 4 and j <= n - 2 and abs(run[-1] - run[0]) > .35:
            d = 1 if run[-1] > run[0] else -1
            lo, hi = (x0[i:j], x1[i:j]) if d > 0 else (1 - x1[i:j], 1 - x0[i:j])  # as if it went left to right
            big = np.nonzero(hi > .55)[0]
            if not len(big):
                i = j
                continue
            k = int(big[0])
            # inside the hand: nearer its front as it goes, so that nothing of the old face is left behind it
            e = np.maximum.accumulate(lo[k:] + np.linspace(.38, .68, len(lo) - k) * (hi[k:] - lo[k:]))
            if len(e) >= 2 and lo[-1] > .3:
                out.append(dict(a=i + k, b=j, dir=d, edges=[round(float(min(.97, v)), 3) for v in e]))
        i = j
    return out


def sideways(a: np.ndarray, b: np.ndarray) -> float:
    """How far the background moves sideways from a to b (share of the width), from the outer parts of the picture."""
    A, B = (cv2.cvtColor(q, cv2.COLOR_BGR2GRAY) for q in (a, b))
    outer = np.full(A.shape, 255, np.uint8)
    outer[:, int(W * .36):int(W * .78)] = 0  # the person is in the middle
    p = cv2.goodFeaturesToTrack(A, 120, .01, 5, mask=outer)
    if p is not None and len(p) >= 8:
        q, ok, _ = cv2.calcOpticalFlowPyrLK(A, B, p, None, winSize=(25, 25), maxLevel=4)
        r, ok2, _ = cv2.calcOpticalFlowPyrLK(B, A, q, None, winSize=(25, 25), maxLevel=4)
        good = (ok[:, 0] == 1) & (ok2[:, 0] == 1) & (np.abs(r - p).reshape(-1, 2).max(1) < 1.5)
        if good.sum() >= 8:
            return float(np.median((q - p).reshape(-1, 2)[good, 0])) / W
    best = (0.0, 0.0)
    for x in (0, W - 96):
        u, v = (q[:120, x:x + 96].astype(np.float32) for q in (A, B))
        (dx, _), sure = cv2.phaseCorrelate(u, v, cv2.createHanningWindow((96, 120), cv2.CV_32F))
        best = max(best, (sure, dx))
    return best[1] / W if best[0] > .2 else 0.0


def whips(move: np.ndarray) -> list[dict]:
    """Where the camera swings round: [{a (frame it is fastest at or before), dir}]."""
    m = np.convolve(np.pad(move, 2, mode="edge"), np.ones(5) / 5, "valid")
    out, i = [], 0
    while i < len(m):
        if abs(m[i]) < .010:
            i += 1
            continue
        j = i
        while j < len(m) and abs(m[j]) >= .010 and np.sign(m[j]) == np.sign(m[i]):
            j += 1
        if j - i >= 4:
            top = i + int(np.argmax(np.abs(m[i:j])))
            after = np.abs(m[j + 2:j + 12])
            rest = bool(len(after) >= 5 and after.mean() < .45 * np.abs(m[i:j]).max())  # it comes to rest: a whip, not a drive
            out.append(dict(a=max(0, min(top, i + 3)), dir=int(np.sign(m[i])), rest=rest))
        i = j
    return out


def _face(fr: np.ndarray, order) -> list[float] | None:
    for k in order:
        f = vision.faces(fr[k])
        if f:
            return [round(v, 4) for v in f[0]]
    return None


def find(path: Path, dur: float) -> dict:
    """{swings: [...], whips: [...]} of a clip, with times in seconds."""
    if dur > LONGEST:
        return {"swings": [], "whips": []}
    w, h, _ = vision.size_of(path)
    if h > w:  # filmed upright: the same look at the middle
        return {"swings": [], "whips": []}
    fr, t = native(path, W, H)
    if len(fr) < 12:
        return {"swings": [], "whips": []}
    rate = float(np.median(1 / np.maximum(1e-3, np.diff(t))))
    sw = []
    found = sweeps(np.array([skin(f) for f in fr]))
    # a pole or a door, not a hand. Only in short clips, filmed for it: in a long one, a face coming close looks the same
    ob = [] if dur > 8 else [s for s in sweeps(np.array([occluder(f, fr[max(0, k - 8)]) for k, f in enumerate(fr)]))
                             if not any(s["a"] < q["b"] + 4 and q["a"] < s["b"] + 4 for q in found)]
    for kind, ss in (("hand", found), ("object", ob)):
        for s in ss:
            face = _face(fr, range(s["a"] - 2, max(0, s["a"] - 14), -1))
            if face:
                sw.append({**s, "kind": kind, "face": face, "times": [round(float(x), 4) for x in t]})
    wh = []
    inside = lambda k: any(s["a"] - 3 <= k <= s["b"] + 1 for s in sw)  # noqa: E731
    for x in whips(np.array([0.0] + [sideways(a, b) for a, b in zip(fr, fr[1:])])):
        face = _face(fr, range(x["a"], min(len(fr), x["a"] + 10)))
        if x.pop("rest") and face and not inside(x["a"]) and t[-1] - t[x["a"]] > .5:
            wh.append({**x, "face": face, "times": [round(float(q), 4) for q in t]})
    return {"swings": sw, "whips": wh, "rate": round(rate, 2)}


# ------------------------------------------------------------------ planning

def _in(x: float, y: float, clip: dict, crop: list, aspect: float) -> tuple[float, float]:
    """A point of the clip (0..1) as a point of the picture cut out of it."""
    cw, ch = crop[2], crop[2] / aspect
    return (x * clip["w"] - (crop[0] - cw / 2)) / cw, (y * clip["h"] - (crop[1] - ch / 2)) / ch


def _fine(clip: dict, t: float) -> bool:
    """Is the clip worth looking at there: filmed on purpose, the right way up?"""
    near = [k for k, q in enumerate(clip["t"]) if t - .5 <= q <= t + 1.2] or [0]
    return min(clip["good"][k] for k in near) > -.03 and not any(clip["flipped"][k] for k in near)


def crowded(clip: dict, t: float, secs: float) -> float:
    """How much faces fill the picture there, or are cut off by its edge: 0 is fine."""
    worst = 0.0
    for k, q in enumerate(clip["t"]):
        if t - .3 <= q <= t + secs + .3:
            for x, y, fw, fh in clip.get("faces", [()] * (k + 1))[k]:
                cut = fh > .25 and (y - fh / 2 < .03 or y + fh / 2 > .97 or x - fw / 2 < .02 or x + fw / 2 > .98)
                worst = max(worst, 6 * max(0.0, fh - .45) + .8 * cut)
    return worst


def plan(shots: list[dict], ref: list[dict], lib: dict, fps: int, aspect: float, dress, taken: set[int]) -> int:
    """Use the hand sweeps in the clips at the cuts that suit them best. Changes shots; returns how many were used.
    dress(clip path, face, start time) makes a shot's look; taken: shots whose clip the user chose."""
    swings = [(p, s) for p, c in lib.items() for s in c.get("swings", ())]
    if not swings or len(shots) < 2:
        return 0
    length = lambda i: shots[i]["end"] - (shots[i - 1]["end"] if i else 0)  # noqa: E731
    used: list[int] = []
    turned: list[str] = []  # clips already swung into
    for path, s in swings:
        step = max(1, round(lib[path].get("rate", 30) / fps))
        seen, post = len(s["edges"]), min(2, len(s["edges"]) - 1)
        best = None
        for i in range(1, len(shots)):  # the cut between shots i-1 and i
            a, b = length(i - 1), length(i)
            start = s["b"] - (a + post) * step  # the first frame of shot i-1
            if i in taken or i - 1 in taken or start < 0 or a < max(8, seen + 3) or b < 8 or any(abs(i - u) < 2 for u in used) \
                    or any(abs(shots[i - 1]["end"] - shots[u - 1]["end"]) < (1 if ref[i].get("how") == "hand" else 3) * fps for u in used):
                continue
            mark = 1.5 * (ref[i].get("how") in ("hand", "whip")) + 2.0 * (ref[i]["tr"] in ("whipl", "whipr", "whipu", "whipd", "zoomin")) + .6 * (ref[i]["tr"] is not None) + min(1.5, a / fps) + min(1.0, b / fps)
            if best is None or mark > best[0]:
                best = (mark, i, start)
        if best is None:
            continue
        _, i, start = best
        pre = seen - post  # frames of the next clip seen before the cut
        need = length(i) + pre
        # the next clip: one that begins with the camera swinging the same way, in another place if there is one
        turn = []
        for q, c in lib.items():
            for x in c.get("whips", ()):
                if x["dir"] != s["dir"] or q == path or not _fine(c, x["times"][x["a"]]) or x["a"] + need * max(1, round(c.get("rate", 30) / fps)) > len(x["times"]):
                    continue
                far = float(np.hypot(x["face"][0] - s["face"][0], x["face"][1] - s["face"][1]))  # a face in the same place hides the cut
                size = abs(float(np.log(max(.02, x["face"][3]) / max(.02, s["face"][3]))))
                alike = float(lib[path]["emb"][0] @ c["emb"][min(len(c["t"]) - 1, int(x["times"][x["a"]] * 2.5))])
                meant = x["a"] < 15 and c["dur"] < 8  # filmed for this: a short clip that starts with the swing
                turn.append((3 * far + size + .6 * alike + .9 * turned.count(q) - .6 * meant
                             + crowded(c, x["times"][x["a"]], need / fps), q, x))
        if not turn:
            continue
        _, q, x = min(turn, key=lambda v: v[0])
        turned.append(q)
        kb = max(1, round(lib[q].get("rate", 30) / fps))
        exact = lambda q: max(0.0, q - .004)  # just before the frame, so that rounding never skips it  # noqa: E731
        A = dress(path, s["face"], exact(s["times"][start]))
        B = dress(q, x["face"], exact(x["times"][x["a"]]))
        for d, k in ((A, step), (B, kb)):
            d.update(native=k, steady=False, curve=[0.0, 0.0], chosen=True)
        fa, fb = _in(*s["face"][:2], lib[path], A["crop"], aspect), _in(*x["face"][:2], lib[q], B["crop"], aspect)
        ha, hb = s["face"][3] * lib[path]["h"] / (A["crop"][2] / aspect), x["face"][3] * lib[q]["h"] / (B["crop"][2] / aspect)
        cut = lambda v: _in(v, 0, lib[path], A["crop"], aspect)[0] if s["dir"] > 0 else 1 - _in(1 - v, 0, lib[path], A["crop"], aspect)[0]  # noqa: E731
        hand = dict(edges=[round(float(np.clip(cut(v), 0, 1)), 3) for v in s["edges"]], post=post, dir=s["dir"], a=[round(v, 4) for v in fa],
                    b=[round(v, 4) for v in fb], grow=round(float(np.clip(ha / max(.02, hb), .6, 1.6)), 3), of=[A["src"], A["t"]], to=[B["src"], B["t"]])
        for j, d in ((i - 1, A), (i, B)):
            keep = {k: shots[j][k] for k in ("end", "options", "tr") if k in shots[j]}
            shots[j].clear()
            shots[j].update({**d, **keep})
            shots[j].pop("fx", None)
        shots[i].update(tr="hand", hand=hand)
        used.append(i)
    return len(used)


# ------------------------------------------------------------------ drawing

def ready(shot: dict, before: dict) -> bool:
    """Is this hand swipe still between the two clips it was made for?"""
    h = shot.get("hand")
    return bool(h) and h["of"] == [before["src"], before["t"]] and h["to"] == [shot["src"], shot["t"]]


def push(h: dict, q: float, w: int, hh: int) -> np.ndarray:
    """The move that takes the face of the first clip to where it is in the next one. q 0..1: how far. It only ever grows the
    picture, as far as it must to keep its edges out of sight."""
    (ax, ay), (bx, by) = h["a"], h["b"]
    need = lambda k: max(1.0, *(v for tx, ty in [(ax + (bx - ax) * k, ay + (by - ay) * k)]  # noqa: E731
                               for v in (tx / max(.02, ax), (1 - tx) / max(.02, 1 - ax), ty / max(.02, ay), (1 - ty) / max(.02, 1 - ay))))
    k = next((v for v in np.linspace(1, 0, 21) if need(v) <= 1.32), 0.0) * q
    s = need(k)
    tx, ty = ax + (bx - ax) * k, ay + (by - ay) * k
    return np.float32([[s, 0, (tx - s * ax) * w], [0, s, (ty - s * ay) * hh]])


def settle(h: dict, u: float, w: int, hh: int) -> np.ndarray:
    """The next clip starts with the face as large as it was, and glides back to its own size. u: frames since it appeared."""
    s = 1 + max(0.0, min(.22, h["grow"] - 1)) * float(np.exp(-u / 6))
    bx, by = h["b"]
    return np.float32([[s, 0, (1 - s) * bx * w], [0, s, (1 - s) * by * hh]])


def warp(f: np.ndarray, M: np.ndarray) -> np.ndarray:
    return f if np.allclose(M, [[1, 0, 0], [0, 1, 0]], atol=1e-3) else cv2.warpAffine(f, M, f.shape[1::-1], flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE)


def mix(a: np.ndarray, b: np.ndarray, h: dict, k: int) -> np.ndarray:
    """Frame k of the wipe: b is already there behind the hand, a still in front of it."""
    e = h["edges"][k]
    H_, W_ = a.shape[:2]
    last = h["edges"][k - 1] if k else 0.0
    soft = max(.07, min(.2, .5 * (e - last)))  # as wide as the hand's own blur
    x = np.arange(W_, dtype=np.float32) / W_
    x = x if h["dir"] > 0 else 1 - x
    lean = np.linspace(-.03, .03, H_, dtype=np.float32)[:, None]  # a hand never passes quite upright
    m = np.clip((e + lean + soft - x[None]) / (2 * soft), 0, 1) if e > 0 else np.zeros((H_, W_), np.float32)
    m = (m * m * (3 - 2 * m))[..., None]
    f = a * (1 - m) + b * m
    n = int(W_ * .035 * min(1.0, (e - last) * 4)) | 1  # the speed of the hand, as blur
    if n > 3:
        f = cv2.blur(f.astype(np.float32), (n, 1))
    return np.clip(f, 0, 255).astype(np.uint8)
