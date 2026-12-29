"""Transitions that are filmed, not added: seen in a reel (how), found in raw clips (covers), and used in an edit (plan).

hand   a hand sweeps past the lens, and behind it the place has changed (the edit itself is in hand.py)
cover  the lens is covered, and uncovered somewhere else
match  the person stays where they are in the picture while the place changes
spin   the camera turns over the cut
whip   the camera swings round
"""
from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np

from . import hand, vision

CARDS = {  # what to film for each, for the shot list
    "hand": ("Hand swipe", "Stand still 2 seconds, then sweep your hand across the lens, left to right, and swing the phone with it. "
                           "Film a second clip that starts with the phone swinging the same way onto you."),
    "whip": ("Whip", "End one clip by swinging the phone fast to the right. Start the next clip, somewhere else, with the same swing, and stop on you."),
    "object": ("Wipe past something", "Walk the phone past a pole, a door frame or a friend so it fills the screen for a moment, "
                                      "then stop on you. Film a second clip, somewhere else, that starts just as the same thing leaves the screen."),
    "cover": ("Cover the lens", "Clip 1: bring your palm to the lens until the picture is black. Clip 2, somewhere else: start with your palm on the lens, then take it away."),
    "match": ("Same spot, new place", "Film yourself in two places with the phone at the same height and distance, so your face is in the same spot both times."),
    "spin": ("Spin", "End one clip by turning the phone like a steering wheel. Start the next clip, somewhere else, with the same turn, and stop upright."),
}


# ------------------------------------------------------------------ in a reel

def _grey(g: np.ndarray) -> np.ndarray:
    return cv2.resize(g, (64, 64), interpolation=cv2.INTER_AREA).astype(np.float32)


def covered(g: np.ndarray, usual: float) -> bool:
    """Is this grey picture (64x64) a covered lens? usual: how bright the shot is otherwise."""
    return usual > 34 and g.mean() < .42 * usual and g.std() < 16


def grows_over(before: list[np.ndarray], dark: np.ndarray) -> bool:
    """Something comes over the picture from a side or the middle. A fade gets dark everywhere at once."""
    for f in before:
        r = (f + 4) / (before[0] + 4)
        if before[0].std() > 8 and dark.mean() + 6 < f.mean() < .92 * before[0].mean() and np.percentile(r, 85) - np.percentile(r, 15) > .42:
            return True
    return False


def is_object(fr: np.ndarray, c: int, a0: int, b1: int) -> bool:
    """Something with no detail of its own (too close to be sharp) fills the picture from one side right at the cut."""
    if c - a0 < 10:
        return False
    sm = lambda k: cv2.resize(fr[k], (hand.W, hand.H), interpolation=cv2.INTER_AREA)  # noqa: E731
    ref = sm(c - 9)
    r = []
    for k in range(c - 8, c):  # in the old shot: it comes, and the cut hides behind it
        f = sm(k)
        if not 25 < f.mean() < 200:  # a flash or black: an effect, not a thing
            return False
        r.append(hand.occluder(f, ref))
    r = np.array(r)
    # it comes in from a side and covers much, never all, of the picture; it moves across
    r = r[r[:, 0] > .04]  # from when it shows
    return bool(len(r) >= 3 and .45 < r[:, 0].max() < .9 and (r[:, 2] - r[:, 1]).max() > .5 and np.ptp(r[:, 3]) > .3
                and min(r[0, 3], 1 - r[0, 3]) < .3)


def is_cover(g: np.ndarray, c: int, a0: int, b1: int) -> bool:
    near = {k: _grey(g[k]) for k in range(max(a0, c - 14), min(b1, c + 14))}
    dark = [k for k in range(max(a0, c - 3), min(b1, c + 3)) if covered(near[k], float(np.median(g[a0:c][::3].mean((1, 2)) if k < c else g[c:b1][::3].mean((1, 2)))))]
    if not dark or dark[0] >= c:  # the old shot must go dark: one that merely starts dark was not covered
        return False
    out = [near[k] for k in range(max(a0, c - 14), dark[0])]
    back = [near[k] for k in range(min(b1, c + 14) - 1, dark[-1], -1)]
    return bool(out and grows_over(out, near[dark[0]]) or back and grows_over(back, near[dark[-1]]))


def is_hand(fr: np.ndarray, c: int, a0: int, b1: int) -> bool:
    """A hand goes past the lens at the cut: lots of skin for a moment, little before and after."""
    area = lambda k: hand.skin(cv2.resize(fr[k], (hand.W, hand.H), interpolation=cv2.INTER_AREA))[0]  # noqa: E731
    at = max(area(k) for k in range(max(a0, c - 4), min(b1, c + 4)))
    if at < .34:
        return False
    old, new = [area(k) for k in range(max(a0, c - 16), c - 7)], [area(k) for k in range(c + 7, min(b1, c + 16))]
    return len(old) >= 4 and len(new) >= 4 and np.median(old) < .4 * at and np.median(new) < .4 * at


def turn(a: np.ndarray, b: np.ndarray) -> float:
    """How far the picture turns from a to b, in degrees. 0 when that cannot be seen."""
    p = cv2.goodFeaturesToTrack(a, 300, .01, 6)
    if p is None or len(p) < 25:
        return 0.0
    q, s, _ = cv2.calcOpticalFlowPyrLK(a, b, p, None, winSize=(31, 31), maxLevel=4)
    r, s2, _ = cv2.calcOpticalFlowPyrLK(b, a, q, None, winSize=(31, 31), maxLevel=4)
    ok = (s[:, 0] == 1) & (s2[:, 0] == 1) & (np.abs(r - p).reshape(-1, 2).max(1) < 1.5)
    if ok.sum() < 20:
        return 0.0
    M, i = cv2.estimateAffinePartial2D(p[ok], q[ok], ransacReprojThreshold=2)
    return float(np.degrees(np.arctan2(M[1, 0], M[0, 0]))) if M is not None and i.mean() > .5 else 0.0


def is_spin(g: np.ndarray, c: int, a0: int, b1: int) -> bool:
    for ks in (range(max(a0, c - 5), c - 1), range(c, min(b1, c + 5) - 1)):
        v = np.array([turn(g[k], g[k + 1]) for k in ks])
        if len(v) >= 2 and np.sum(np.abs(v) > 2.5) >= 2 and abs(v.sum()) > .9 * np.abs(v).sum() and abs(v.sum()) > 8:
            return True
    return False


def is_whip(g: np.ndarray, c: int, a0: int, b1: int) -> bool:
    """The picture is smeared sideways (or up and down) around the cut, far more than in the rest of the shots."""
    def smear(k):
        if g[k].std() < 10 or not 8 < g[k].mean() < 225:  # nothing to see: a flash or black
            return None
        x, y = (float(np.abs(cv2.Sobel(g[k], cv2.CV_32F, 1 - d, d)).mean()) for d in (0, 1))
        return float(np.log((y + .5) / (x + .5)))

    n = 0
    for lo, hi, ks in ((a0, c, range(max(a0, c - 4), c)), (c, b1, range(c, min(b1, c + 4)))):
        usual = [v for k in range(lo, hi) if abs(k - c) > 4 for v in [smear(k)] if v is not None]
        if len(usual) < 3:
            continue
        mid = float(np.median(usual))
        got = [v for k in ks for v in [smear(k)] if v is not None]
        n += sum(v - mid > .5 and v > .5 or mid - v > .5 and v < -.5 for v in got)
    return n >= 2


def same_place(f: np.ndarray, t: np.ndarray) -> bool:
    """The same view in other colours: the lines are in the same places."""
    def lines(q):
        e = cv2.GaussianBlur(cv2.Canny(cv2.resize(q, (160, 160)), 60, 140).astype(np.float32), (0, 0), 1.5)
        return (e - e.mean()) / (e.std() + 1e-3)

    return float((lines(f) * lines(t)).mean()) > .3


def is_match(f: np.ndarray, t: np.ndarray, alike: float) -> bool:
    """The same face in the same spot on both sides of a cut, in two places."""
    if alike > .78 or same_place(f, t):
        return False
    a, b = vision.faces(f), vision.faces(t)
    if not a or not b or min(a[0][3], b[0][3]) < .12:
        return False
    return np.hypot(a[0][0] - b[0][0], a[0][1] - b[0][1]) < .06 and abs(np.log(a[0][3] / b[0][3])) < .22


def how(fr: np.ndarray, g: np.ndarray, c: int, a0: int, b1: int, alike: float) -> str | None:
    """The filmed transition at the cut c between the shots a0..c and c..b1, or None. alike: how alike the two shots are."""
    if min(c - a0, b1 - c) < 5:
        return None
    if is_hand(fr, c, a0, b1):
        return "hand"
    if is_cover(g, c, a0, b1):
        return "cover"
    if alike < .72 and is_spin(g, c, a0, b1):
        return "spin"
    if is_whip(g, c, a0, b1):  # with a person in front of the camera, their hand brings it on
        return "hand" if any(vision.faces(fr[k]) for k in range(c - 5, max(a0, c - 20), -3)) else "whip"
    if is_object(fr, c, a0, b1):
        return "object"
    return "match" if is_match(fr[max(a0, c - 3)], fr[min(b1 - 1, c + 3)], alike) else None


# ------------------------------------------------------------------ in a raw clip

def cover_runs(g: list[np.ndarray], fps: float) -> list[dict]:
    """Where the lens is covered: [{a, b}] seconds of the first and the last covered picture. Only near the ends of a clip:
    in the middle of one it is a dark street."""
    if len(g) < 4:
        return []
    usual = float(np.median([q.mean() for q in g]))
    on = [covered(q, usual) for q in g]
    out, i = [], 0
    while i < len(g):
        if not on[i]:
            i += 1
            continue
        j = i
        while j < len(g) and on[j]:
            j += 1
        if i < 1.5 * fps or j > len(g) - 1.5 * fps:
            out.append(dict(a=round(i / fps, 3), b=round((j - 1) / fps, 3)))
        i = j
    return out


def covers(path: Path, dur: float) -> list[dict]:
    return [] if dur > 12 else cover_runs([_grey(cv2.cvtColor(f, cv2.COLOR_BGR2GRAY)) for f in vision.sample(path, 30, 64, 64)], 30.0)


# ------------------------------------------------------------------ in an edit

def _put(shot: dict, look: dict, **more) -> None:
    keep = {k: shot[k] for k in ("end", "options") if k in shot}
    shot.clear()
    shot.update({**look, **keep, **more})


def plan_cover(shots: list[dict], ref: list[dict], lib: dict, fps: float, dress, taken: set[int]) -> list[int]:
    """Cut from a clip that ends with the lens covered to one that starts so. The cuts (shot numbers) where that was done."""
    ends = [(p, r["a"]) for p, c in lib.items() for r in c.get("covers", ()) if r["a"] > .5]
    starts = [(p, r["b"]) for p, c in lib.items() for r in c.get("covers", ()) if c["dur"] - r["b"] > .5]
    length = lambda i: (shots[i]["end"] - (shots[i - 1]["end"] if i else 0)) / fps  # noqa: E731
    done: list[int] = []
    for p, t in ends:
        for q, u in sorted(starts, key=lambda v: sum(shots[k]["src"] == v[0] for k in done)):
            fits = [i for i in range(1, len(shots)) if not {i, i - 1} & taken and shots[i].get("tr") != "hand" and shots[i - 1].get("tr") != "hand"
                    and (i + 1 >= len(shots) or shots[i + 1].get("tr") != "hand") and all(abs(i - k) > 1 for k in done)
                    and .3 <= length(i - 1) <= t and .3 <= length(i) and u + length(i) < lib[q]["dur"] - .05]
            if q == p or not fits:
                continue
            i = max(fits, key=lambda k: (3.0 * (ref[k].get("how") == "cover") + min(1.5, length(k - 1)) + min(1.5, length(k)), -k))
            _face = lambda x, s: next((c["faces"][k][0] for c in [lib[x]] for k in np.argsort(np.abs(np.array(c["t"]) - s)) if c["faces"][k]), None)  # noqa: E731
            still = dict(steady=False, curve=[0.0, 0.0], chosen=True)
            _put(shots[i - 1], dress(p, _face(p, t - 1), max(0.0, t + 1 / fps - length(i - 1))), **still)
            _put(shots[i], dress(q, _face(q, u + 1), u), **still)
            done.append(i)
            break
    return done


def _face_at(c: dict, t: float):
    k = int(np.argmin(np.abs(np.array(c["t"]) - t)))
    return c["faces"][k][0] if abs(c["t"][k] - t) < .45 and c["faces"][k] else None


def same_spot(target: tuple[float, float, float], face, w: int, h: int, aspect: float) -> tuple[list[int], float]:
    """(crop, how far off) that puts a face of a w x h clip at target (x, y, height: 0..1 of the picture)."""
    most = min(w, h * aspect)
    cw = float(np.clip(face[3] * h / target[2] * aspect, .78 * most, most))  # never much closer: the place must show
    ch = cw / aspect
    cx = float(np.clip(face[0] * w - (target[0] - .5) * cw, cw / 2, w - cw / 2))
    cy = float(np.clip(face[1] * h - (target[1] - .5) * ch, ch / 2, h - ch / 2))
    x, y, size = (face[0] * w - cx) / cw + .5, (face[1] * h - cy) / ch + .5, face[3] * h / ch
    return [int(cx), int(cy), int(cw) // 2 * 2], float(np.hypot(x - target[0], y - target[1]) + .4 * abs(np.log(size / target[2])))


def plan_match(shots: list[dict], ref: list[dict], lib: dict, fps: float, aspect: float, own: set[int]) -> list[int]:
    """Where the reel keeps the face in one spot over a cut, do the same."""
    done = []
    for i in range(1, len(shots)):
        A, B = shots[i - 1], shots[i]
        if ref[i].get("how") != "match" or A.get("native") or B.get("native") or B.get("chosen") or A.get("reel"):
            continue
        n = A["end"] - (shots[i - 2]["end"] if i > 1 else 0)
        f, c = _face_at(lib[A["src"]], A["t"] + (n - 1) / fps * A.get("sp", 1)), lib[A["src"]]
        if f is None:
            continue
        x, y, w = A["crop"]
        at = (f[0] * c["w"] - x) / w + .5, (f[1] * c["h"] - y) / (w / aspect) + .5, f[3] * c["h"] / (w / aspect)
        best = None
        for q in [B] if i in own else [B, *B.get("options", ())]:
            g = _face_at(lib[q["src"]], q["t"])
            if g is None or q["src"] == A["src"]:
                continue
            crop, off = same_spot(at, g, lib[q["src"]]["w"], lib[q["src"]]["h"], aspect)
            off += .03 * (q is not B)
            if off < .13 and (best is None or off < best[0]):
                best = (off, q, crop)
        if best:
            _, q, crop = best
            look = {k: v for k, v in q.items() if k not in ("options", "end", "tr", "fx", "curve")}
            _put(B, look, crop=crop, at=[round(float(np.clip(v, .2, .8)), 3) for v in at[:2]], curve=B.get("curve", [0.0, 0.0]), chosen=True)
            done.append(i)
    return done
