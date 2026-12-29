"""An edit that leaves things as they are.

Where the reel shows its maker, the user's clip stands. The clips in between, of somebody or something else, are taken from the reel as
they are. The text on the reel is written again on top. No colours, no transitions and no effects of its own.

The sound is either the reel's (its cuts are kept to the frame) or the user's voice: then the user's sentences set the length, and every
side clip comes at the moment that belongs to it.
"""
from __future__ import annotations

import difflib
import logging
import re
from pathlib import Path

import numpy as np

from . import people, plan, sound

log = logging.getLogger(__name__)
FAST = 2.0       # shots shorter than this (the middle one, in seconds) are cut to music
LOOKS = ("img", "t", "x", "y", "size", "gap", "track", "al", "font", "fill", "outline", "ow", "box")


# ---- what kind of reel it is ------------------------------------------------------------------------------------------
def spoken(events: list, words: list) -> bool:
    """Do the captions follow the voice? events: ocr events; words: [(text, start, end)]."""
    key = lambda t: re.sub(r"[^\w]", "", t.lower())  # noqa: E731
    said = [(key(t), a) for t, a, _ in words]
    caps = [e for e in events if e.kind == "caption"]
    hit = sum(any(k and k in {key(q) for q in e.text.split()} and e.start - .7 < a < e.end + .7 for k, a in said) for e in caps)
    return len(caps) >= 3 and hit >= .5 * len(caps)


def sung(d: dict, words: list) -> bool:
    """In a reel with captions to a song: is this line one of them? d: a text that seemed to stand; words: [(text, start, end)]."""
    L = [k for k in (flat(q) for q in d["t"].split()) if k]
    near = {flat(t) for t, a, b in words if a < d["b"] + .8 and b > d["a"] - .8}
    return len(L) < 3 or sum(k in near for k in L) >= .5 * len(L)


def read(shots: list[dict], who: list[str], words: list, fps: float, seconds: float, voice: Path | None, music: Path | None, whole: Path | None) -> dict:
    """{style: plain | song, talked, who, own (is a side clip heard with its own sound?), music (is there any?), voice, under (how loud)}"""
    v = sound.get(voice) if voice else np.zeros((0, 2), np.float32)
    m = sound.get(music) if music else np.zeros((0, 2), np.float32)
    w = sound.get(whole) if whole else np.zeros((0, 2), np.float32)
    lv, lm = sound.loud(v), sound.loud(m)
    talked = len(words) / max(1.0, seconds) > 1.1 and lv > 1.7 * lm
    mid = float(np.median([(s["b"] - s["a"]) / fps for s in shots]))
    span = [(s["a"] / fps, s["b"] / fps) for s in shots]
    try:
        his = people.speaks(v, sound.SR, span, who) if talked else [None] * len(shots)
    except Exception as exc:  # no model, no network: a clip of somebody else counts as laid over the voice
        log.warning("the voices are not told apart: %s", exc)
        his = [None] * len(shots)
    own = []
    for i, ((a, b), p) in enumerate(zip(span, who)):
        cut = lambda x: sound.loud(x[int(a * sound.SR):int(b * sound.SR)])  # noqa: E731
        if his[i] is None and i and p != "me" and who[i - 1] != "me" and b - a < 1.2:  # too short to tell: like the one before
            own.append(own[-1])
        else:
            own.append(p != "me" and talked and (his[i] is False or his[i] is None and b - a > .8 and cut(v) < .25 * lv and cut(w) > .35 * lv and cut(m) < .5 * cut(w)))
    return {"style": "plain" if talked or mid >= FAST or len(shots) <= 3 else "song", "talked": bool(talked), "who": who, "own": [bool(x) for x in own],
            "music": bool(lm > .015 and lm > .06 * lv), "voice": round(lv, 4), "under": round(lm, 4)}


# ---- shots -----------------------------------------------------------------------------------------------------------
def as_filmed(clip: dict, src: str, t: float, face, aspect: float, sp: float = 1.0) -> dict:
    """The user's clip, untouched."""
    crop, at = plan._crop(clip, face, aspect)
    return dict(src=str(src), t=round(t, 4), sp=sp, crop=crop, at=at, steady=False, look="plain", gain=1.0, f={}, curve=[0.0, 0.0])


def from_reel(s: dict, i: int, source: Path, fps: float, wh: tuple[int, int], pic) -> dict:
    """A side clip, as it is in the reel. reel: the frames it comes from."""
    w, h = wh
    return dict(src=str(source), t=round(max(0.0, (s["a"] - .25) / fps), 4), sp=1.0, crop=[int((pic[0] + pic[2] / 2) * w), int((pic[1] + pic[3] / 2) * h), int(pic[2] * w) // 2 * 2],
                at=[.5, .5], steady=False, look="plain", gain=1.0, f={}, curve=[0.0, 0.0], reel=[s["a"], s["b"]], of=i, chosen=True)


def face_of(clip: dict, a: float, b: float):
    """Where the face mostly is between two moments of a clip."""
    F = [f[0] for t, f in zip(clip["t"], clip["faces"]) if a - .3 <= t <= b + .3 and f]
    return tuple(float(np.median([f[k] for f in F])) for k in range(4)) if F else None


# ---- the user's voice -------------------------------------------------------------------------------------------------
def flat(t: str) -> str:
    return re.sub(r"[^\w]", "", t.lower())


def talks(heard: list, words: list) -> list[int]:
    """Which clips the user talks in, in order: those that say what the reel says; without a likeness the newest one that is talked."""
    said = [i for i, h in enumerate(heard) if h and len(h.words) >= 4 and len(h.words) / max(1.0, h.seconds) > .5]
    reel = {flat(t) for t, _, _ in words if len(flat(t)) > 3}
    like = {i: len(reel & {flat(w.text) for w in heard[i].words}) / max(1, len(reel)) for i in said}
    best = max(like.values(), default=0)
    if best >= .2:
        return [i for i in said if like[i] >= .5 * best]
    return said[-1:]


class Clock:
    """Which moment of the user's voice belongs to a moment of the reel's. Words that both say tie them together; in between it is even."""

    def __init__(self, reel: list, mine: list, end: float, total: float) -> None:
        self.x, self.y = [0.0], [0.0]
        a, b = [flat(t) for t, _, _ in reel], [flat(t) for t, _, _ in mine]
        for q in difflib.SequenceMatcher(None, a, b, autojunk=False).get_matching_blocks():
            if q.size >= 2 or q.size and len(a[q.a]) > 4:
                for k in range(q.size):
                    x, y = reel[q.a + k][1], mine[q.b + k][1]
                    if x > self.x[-1] + .05 and y >= self.y[-1]:
                        self.x.append(x)
                        self.y.append(y)
        self.tied = len(self.x) - 1
        if self.tied < .15 * min(len(a), len(b)):  # said quite differently: only the proportions count
            self.x, self.y, self.tied = [0.0], [0.0], 0
        if end > self.x[-1] + .05:
            self.x.append(end)
            self.y.append(max(total, self.y[-1]))

    def __call__(self, t: float) -> float:
        return float(np.interp(t, self.x, self.y))


def pauses(words: list, total: float) -> list[float]:
    """Where the voice may be interrupted: at its ends and between two sentences or breaths."""
    return [0.0, *((p[2] + q[1]) / 2 for p, q in zip(words, words[1:]) if q[1] - p[2] > .12 or re.search(r"[.!?।]$", p[0])), total]


# ---- putting it together -----------------------------------------------------------------------------------------------
def split(L: list[dict], p: int, fps: float) -> None:
    """Cuts the piece that plays at frame p in two there. L: [{a, b, d (its shot)}]"""
    for k, q in enumerate(L):
        if q["a"] < p < q["b"]:
            d = {**q["d"], "t": round(q["d"]["t"] + (p - q["a"]) / fps * q["d"]["sp"], 4)}
            L[k:k + 1] = [{"a": q["a"], "b": p, "d": q["d"]}, {"a": p, "b": q["b"], "d": d}]
            return


def lay_over(L: list[dict], a: int, b: int, d: dict, fps: float) -> None:
    """Puts a shot over what plays from a to b."""
    split(L, a, fps)
    split(L, b, fps)
    at = next((k for k, q in enumerate(L) if q["a"] >= a), len(L))
    L[:] = [*L[:at], {"a": a, "b": b, "d": d}, *(q for q in L[at:] if q["a"] >= b)]


def push_in(L: list[dict], S: list[dict], p: int, n: int, d: dict | None, fps: float) -> None:
    """Makes room for n frames at p; what comes later moves on. S: the parts of the sound. d: the shot that goes there."""
    split(L, p, fps)
    at = next((k for k, q in enumerate(L) if q["a"] >= p), len(L))
    for q in L[at:]:
        q["a"] += n
        q["b"] += n
    if d is not None:
        L.insert(at, {"a": p, "b": p + n, "d": d})
    t, long, out = p / fps, n / fps, []
    for q in S:
        if q["at"] >= t - 1e-6:
            out.append({**q, "at": q["at"] + long})
        elif q["at"] + q["dur"] > t + 1e-6:
            k = t - q["at"]
            out += [{**q, "dur": k}, {**q, "t": q["t"] + k, "at": t + long, "dur": q["dur"] - k}]
        else:
            out.append(q)
    S[:] = out


def voiced(st: dict, made: dict, side: dict[int, dict], pieces: list, clips: list[str], heard: list, lib: dict, words: list, fps: int, rfps: float, aspect: float,
           music: Path | None, source: Path) -> dict:
    """{shots, sound, said, moment} with the user's voice. side: {shot of the reel: its side clip}; pieces: what stays of the user's clips."""
    L: list[dict] = []
    S: list[dict] = []
    said: list[tuple[str, float, float]] = []
    f = 0
    look: dict[int, tuple] = {}
    for p in pieces:  # one framing for a clip: the picture must not hop at every cut
        look.setdefault(p.clip, face_of(lib[clips[p.clip]], 0, 1e9))
        n = max(2, round((p.b - p.a) * fps))
        L.append({"a": f, "b": f + n, "d": as_filmed(lib[clips[p.clip]], clips[p.clip], p.a, look[p.clip], aspect)})
        S.append({"kind": "voice", "src": clips[p.clip], "t": p.a, "at": f / fps, "dur": n / fps})
        said += [(w.text, f / fps + w.a - p.a, f / fps + w.b - p.a) for w in heard[p.clip].words if p.a - .02 <= w.a and w.b <= p.b + .15]
        f += n
    total = f / fps
    shots = st["shots"]
    at = lambda i: (shots[i]["a"] / rfps, shots[i]["b"] / rfps)  # noqa: E731
    alone = [at(i) for i in side if made["own"][i]]
    mine = [w for w in words if not any(a <= (w[1] + w[2]) / 2 < b for a, b in alone)]  # what the maker says
    clock = Clock(mine, said, st["n"] / rfps, total)
    groups: list[list[int]] = []
    for i in sorted(side):
        if groups and groups[-1][-1] == i - 1 and made["own"][i] == made["own"][i - 1]:
            groups[-1].append(i)
        else:
            groups.append([i])
    free = 0
    late = []
    for g in groups:
        a = clock(at(g[0])[0])
        if made["own"][g[0]]:
            late.append((0.0 if g[0] == 0 else total if g[-1] == len(shots) - 1 else min(pauses(said, total), key=lambda t: abs(t - a)), g))
            continue
        a = min((w[1] for w in said if abs(w[1] - a) < .4), key=lambda t: abs(t - a), default=a)
        last = shots[-1]["b"] - shots[-1]["a"] if made["who"][-1] == "me" and len(shots) - 1 not in side else 0
        most = f - min(last, round(1.2 * fps)) - sum(shots[i]["b"] - shots[i]["a"] for i in g)
        k = max(free, min(round(a * fps), most))  # a reel that ends with its maker ends with the user
        for i in g:
            n = min(shots[i]["b"] - shots[i]["a"], f - k)
            if n < .3 * fps:
                break
            lay_over(L, k, k + n, side[i], fps)
            k += n
        free = k
    moved = []  # (when, how much later everything is from there on)
    for t, g in sorted(late, key=lambda q: (-q[0], -q[1][0])):  # from the end, so that what is still to come keeps its place
        p = round(t * fps)
        for i in reversed(g):
            n = shots[i]["b"] - shots[i]["a"]
            push_in(L, S, p, n, side[i], fps)
            S.append({"kind": "clip", "src": str(source), "t": at(i)[0], "at": p / fps, "dur": n / fps})
            S.sort(key=lambda q: q["at"])
            moved.append((t, n / fps))
    later = lambda t: t + sum(d for x, d in moved if x <= t + 1e-6)  # noqa: E731
    where = {q["d"]["of"]: q["a"] / fps for q in L if "of" in q["d"]}

    def moment(t: float) -> float:
        """Where a moment of the reel is now."""
        i = next((i for i in where if at(i)[0] <= t < at(i)[1]), None)
        return where[i] + t - at(i)[0] if i is not None else later(clock(t))

    end = L[-1]["b"] / fps
    if music and made["music"]:
        S.append({"kind": "music", "src": str(music), "t": 0.0, "at": 0.0, "dur": end})
        for q in [q for q in S if q["kind"] == "clip"]:  # it brings its own
            hush(S, q["at"], q["at"] + q["dur"])
    return {"shots": [{**q["d"], "end": q["b"]} for q in L], "sound": S, "said": [(t, later(a), later(a) + b - a) for t, a, b in said], "moment": moment, "tied": clock.tied}


def hush(S: list[dict], a: float, b: float) -> None:
    """No music from a to b."""
    out = []
    for q in S:
        if q["kind"] != "music" or q["at"] + q["dur"] <= a or q["at"] >= b:
            out.append(q)
            continue
        if q["at"] < a:
            out.append({**q, "dur": a - q["at"]})
        if q["at"] + q["dur"] > b:
            out.append({**q, "t": q["t"] + b - q["at"], "at": b, "dur": q["at"] + q["dur"] - b})
    S[:] = out


def chunks(said: list, fps: float, end: int, like: dict | None = None, most: int = 3) -> list[dict]:
    """The user's words as captions, two or three at a time. like: where and how large the reel's are."""
    out: list[list] = []
    for t, a, b in said:
        g = out[-1] if out else None
        if g and len(g) < most and a - g[-1][2] < .45 and not re.search(r"[.!?,।]$", g[-1][0]) and sum(len(w[0]) for w in g) + len(t) < 20:
            g.append((t, a, b))
        else:
            out.append([(t, a, b)])
    q = {"x": .5, "y": .72, "h": .035, **(like or {})}
    ev = []
    for g, nxt in zip(out, [*out[1:], None]):
        stop = min(g[-1][2] + .5, nxt[0][1] if nxt else 1e9)
        ev.append(dict(t=" ".join(w[0] for w in g).strip(",. "), a=round(g[0][1] * fps), b=min(end, max(round(stop * fps), round(g[0][1] * fps) + 3)), **q))
    return [e for e in ev if e["t"] and e["a"] < end]


def texts_at(texts: list[dict], moment, total: float) -> list[dict]:
    """The reel's texts at their moments in the new edit."""
    out = []
    for d in texts:
        d = dict(d)
        if d.get("whole") or d.get("b") is None and not d.get("a"):
            d.update(a=0.0, b=None)
        else:
            a, b = moment(d["a"]), moment(d["b"]) if d.get("b") is not None else total
            d.update(a=round(min(a, total - .2), 3), b=round(min(total, max(b, a + .5)), 3))
        out.append(d)
    return out


def aside(texts: list[dict], W: int, H: int, mine: list[tuple], his: list[tuple]) -> float:
    """How far the texts have to go down (or up, below 0), all together, so that none stands on the user's face which stood beside the face in the reel.
    mine, his: faces as (middle x, middle y, width, height), 0..1 of the picture."""
    from . import overlay

    boxes = []
    for d in texts:
        im, x, y = overlay.picture(d, W, H)
        boxes.append((x / W, y / H, (x + im.shape[1]) / W, (y + im.shape[0]) / H))
    if not boxes or not mine:
        return 0.0
    top, low = min(b[1] for b in boxes), max(b[3] for b in boxes)

    def hit(F: list[tuple], by: float) -> float:
        wide = lambda f, b: max(0.0, min(b[2], f[0] + f[2] * .42) - max(b[0], f[0] - f[2] * .42))  # noqa: E731
        tall = lambda f, b: max(0.0, min(b[3] + by, f[1] + f[3] * .5) - max(b[1] + by, f[1] - f[3] * .6))  # noqa: E731
        return sum(wide(f, b) * tall(f, b) for f in F for b in boxes) / max(1, len(F))

    now = hit(mine, 0)
    if now < 1e-4 or his and hit(his, 0) > .5 * now:
        return 0.0
    ways = [k / 100 for k in range(-60, 61) if top + k / 100 > .05 and low + k / 100 < .93]
    under = sum(f[1] for f in his) / len(his) < (top + low) / 2 if his else True  # below the face in the reel: below it here too, if there is room
    return min(ways, key=lambda v: (int(hit(mine, v) / now / .12), (v < 0) == under, round(hit(mine, v) / now, 2), abs(v)), default=0.0)


def clear(E: dict, lib: dict, was: list[tuple | None]) -> None:
    """Moves the texts off the user's face. was: the faces of the reel's maker."""
    if not E.get("texts") or any(s.get("reel") for s in E["shots"]):  # in the reel's clips they stand where they stood
        return
    W, H = E["w"], E["h"]
    px, py, pw, ph = E["pic"]
    his = [((px + f[0] * pw) / W, (py + f[1] * ph) / H, f[2] * pw / W, f[3] * ph / H) for f in was if f]
    mine = []
    for s in E["shots"]:
        c = lib.get(s["src"])
        for f in [q[0] for t, q in zip(c["t"], c["faces"]) if q and s["t"] - .3 <= t <= s["t"] + 6] if c else ():  # at every moment: people lean to and fro
            cx, cy, cw = s["crop"]
            ch = cw * ph / pw
            mine.append(((px + (f[0] * c["w"] - cx + cw / 2) / cw * pw) / W, (py + (f[1] * c["h"] - cy + ch / 2) / ch * ph) / H, f[2] * c["w"] / cw * pw / W, f[3] * c["h"] / ch * ph / H))
    T = [d for d in E["texts"] if not d.get("img")]
    by = aside(T, W, H, mine, his)
    for d in moving(E["texts"], W, H) if by else ():
        d["y"] = round(d["y"] + by, 4)


def begin(E: dict, i: int) -> int:
    return E["shots"][i - 1]["end"] if i else 0


def later(s: dict, gone: int, fps: float) -> None:
    """The first frames of a shot are gone: its own pace and its way out of black go along. s["t"] was moved on already."""
    p = s.get("pace")
    if p:
        gone_ = min(gone, len(p) - 1)
        s["t"] = round(s["t"] - gone / fps * s.get("sp", 1) + p[gone_], 4)
        s["pace"] = [round(x - p[gone_], 4) for x in p[gone_:]]
    if s.get("dim"):
        s["dim"] = [s["dim"][0][gone:], s["dim"][1]]


def take_out(E: dict, a: int, b: int) -> None:
    """Cuts the frames from a to b out of the whole edit: picture, words, texts and sound."""
    total, fps = E["shots"][-1]["end"], E["fps"]
    a, b = max(0, a), min(total, b)
    if b <= a or b - a >= total - 2:
        raise ValueError("nothing would be left")
    was = lambda f: f if f <= a else max(a, f - (b - a))  # noqa: E731
    if not E.get("sound"):
        E["sound"] = [{"kind": "reel", "src": E["song"], "t": 0.0, "at": 0.0, "dur": total / fps}]
    keep, start = [], 0
    for s in E["shots"]:
        x, y = start, s["end"]
        start = y
        left, right = max(0, min(y, a) - x), max(0, y - max(x, b))
        if left + right < 2:
            continue
        if not left and x < b:  # its beginning goes
            gone = b - x if x >= a else 0
            s["t"] = round(s["t"] + gone / fps * s.get("sp", 1) * max(1, s.get("native") or 1), 4)
            later(s, gone, fps)
            if s.get("curve") and len(s["curve"]) > 2:
                s["curve"] = s["curve"][gone:] or [0.0, 0.0]
            for k in ("tr", "hand", "ramp"):
                s.pop(k, None)
        elif left and right:  # a hole in the middle: two shots
            first = {**s, "end": a}
            s = {**s, "t": round(s["t"] + (b - x) / fps * s.get("sp", 1), 4)}
            if s.get("pace"):
                first["pace"] = s["pace"][:a - x]
            if s.get("dim"):
                first["dim"] = [s["dim"][0][:a - x], []]
            keep.append(first)
            later(s, b - x, fps)
            for k in ("tr", "hand", "ramp"):
                s.pop(k, None)
        elif right == 0 and left and s.get("pace"):
            s["pace"] = s["pace"][:left]
        s["end"] = was(y)
        s["fx"] = [[k, was(p), was(q), *r] for k, p, q, *r in s.get("fx", ()) if was(q) - was(p) >= 3]
        s.pop("pulse", None)
        keep.append(s)
    E["shots"] = keep
    E["words"] = [{**d, "a": was(d["a"]), "b": was(d["b"])} for d in E["words"] if was(d["b"]) - was(d["a"]) >= 2]
    A, B, S = a / fps, b / fps, []
    for q in E["sound"]:
        x, y = q["at"], q["at"] + q["dur"]
        if x < A:
            S.append({**q, "dur": min(y, A) - x})
        if y > B:
            k = max(x, B)
            S.append({**q, "t": q["t"] + k - x, "at": k - (B - A), "dur": y - k})
    E["sound"] = [q for q in S if q["dur"] > .01]
    T = []
    for d in E.get("texts", []):
        end = d["b"] if d.get("b") is not None else None
        d = {**d, "a": was(round(d["a"] * fps)) / fps, "b": None if end is None else was(round(end * fps)) / fps}
        if d["b"] is None or d["b"] - d["a"] > .1:
            T.append(d)
    E["texts"] = T
    E["cover"] = min(E.get("cover", 0), E["shots"][-1]["end"] - 1)


# ---- the text, and what was under it --------------------------------------------------------------------------------------
def moving(texts: list[dict], W: int, H: int) -> list[dict]:
    """What goes along when the texts have to move: the texts and the pictures beside them."""
    from . import overlay

    T = [d for d in texts if not d.get("img")]
    if not T:
        return []
    boxes = [(y / H, (y + im.shape[0]) / H) for im, _, y in (overlay.picture(d, W, H) for d in T)]
    return T + [d for d in texts if d.get("img") and any(a - .02 < d["y"] < b + .02 for a, b in boxes)]


def same(d: dict, o: dict) -> bool:
    return all(d.get(k) == o.get(k) for k in LOOKS)


def burnt(E: dict, s: dict) -> list[dict]:
    """The reel's own texts that are in the picture of a side clip."""
    if not s.get("reel"):
        return []
    a, b = s["reel"][0] / E["reel_fps"], s["reel"][1] / E["reel_fps"]
    y0, y1 = E["pic"][1] / E["h"], (E["pic"][1] + E["pic"][3]) / E["h"]
    return [o for o in E.get("was", []) if y0 <= o["y"] <= y1 and (o.get("b") is None or o["b"] > a) and o["a"] < b]


def shown(E: dict) -> list[tuple[dict, list[tuple[int, int]]]]:
    """Every text and the frames it is drawn in. In a side clip that already carries it unchanged it is not drawn a second time."""
    fps, total = E["fps"], E["shots"][-1]["end"]
    has = []
    for i, s in enumerate(E["shots"]):
        ids = {o["id"] for o in burnt(E, s) if any(d["id"] == o["id"] and same(d, o) for d in E.get("texts", []))}
        has.append((begin(E, i), s["end"], ids))
    out = []
    for d in E.get("texts", []):
        a, b = round(d["a"] * fps), total if d.get("b") is None else min(total, round(d["b"] * fps))
        runs: list[tuple[int, int]] = []
        for x, y, ids in has:
            p, q = max(a, x), min(b, y)
            if q > p and d["id"] not in ids:
                if runs and runs[-1][1] == p:
                    runs[-1] = (runs[-1][0], q)
                else:
                    runs.append((p, q))
        out.append((d, runs))
    return out


def wiped(E: dict, work: Path) -> dict:
    """The edit with side clips from which the texts are gone that the user changed or took away, and captions that say something else."""
    import hashlib
    import json

    from . import overlay

    E = {**E, "shots": [dict(s) for s in E["shots"]]}
    for s in E["shots"]:
        if not s.get("reel"):
            continue
        gone = [o for o in burnt(E, s) if not any(d["id"] == o["id"] and same(d, o) for d in E.get("texts", []))]
        if not gone and not s.get("wipe"):
            continue
        name = hashlib.sha1(json.dumps([s["src"], s["reel"], [[o[k] for k in LOOKS] for o in gone], s.get("wipe")], default=str).encode()).hexdigest()[:14]
        out = work / "side" / f"{name}.mp4"
        try:
            if not out.is_file():
                overlay.wipe(Path(s["src"]), *s["reel"], E["reel_fps"], gone, s.get("wipe") or [], out)
        except Exception as exc:  # with its old text it is still the right clip
            log.warning("the text could not be taken out of a side clip: %s", exc)
            continue
        s["t"] = round(max(0.0, s["t"] - max(0.0, (s["reel"][0] - .25) / E["reel_fps"])), 4)
        s["src"] = str(out)
    return E
