"""Plan an edit without help: which clip plays in each shot of the reference, how it moves and arrives, and where every
word goes."""
from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np
from PIL import ImageFont

from . import base, hand, moves, taste, vision
from .base import FONTS

SANS, KEY, HEAVY = "InterTight-700", "InterTight-800", "Anton-400"
STOP = set("a an the and or but of to in on at by for is it i i'm i'll i've you your we they he she me my his her its that this "
           "with was are be been do did don't so just if then what when where who how not no oh yeah ain't can't it's being gonna wanna gotta been have has had here there they're from into about like them their could would".split())
FX_FRAMES = {"pflash": 8, "light": 14, "spot": 18, "depth": 20}
GLOW = {"blue": .28, "red": .34}


# ------------------------------------------------------------------ clips

def _crop(clip, face, aspect):
    """(centre x, centre y, width) in source pixels, and where the face sits in it. Always as wide as the clip allows: the
    room around the person is part of the picture."""
    w, h = clip["w"], clip["h"]
    cw = min(w, h * aspect)
    ch = cw / aspect
    fx, fy = (face[0], face[1]) if face else (.5, .5)
    cx = float(np.clip(fx * w, cw / 2, w - cw / 2))
    cy = float(np.clip((fy + (.06 if face else 0)) * h, ch / 2, h - ch / 2))
    at = ((fx * w - cx) / cw + .5, (fy * h - cy) / ch + .5) if face else (.5, .45)
    return [int(cx), int(cy), int(cw) // 2 * 2], [round(float(np.clip(a, .2, .8)), 3) for a in at]


def choose(shots, lib: dict, fps: float, tst: dict, assign: dict[int, list[str]], stars: set[int] = frozenset(),
           wide: bool = False, skip: set[int] = frozenset()) -> list[list[dict]]:
    """For every shot: possible clip moments, the pick first; nothing for those in skip. lib: {path: look()}; assign: {shot: clips meant for it}."""
    used: list[tuple] = []  # (path, t0, t1)
    ref_sharp = float(np.median(np.concatenate([c["sharp"] for c in lib.values()])))
    out: list = [None] * len(shots)
    for si in sorted((k for k in range(len(shots)) if k not in skip), key=lambda k: -(shots[k]["b"] - shots[k]["a"])):
        s = shots[si]
        need = (s["b"] - s["a"]) / fps
        cand = []
        for path, c in lib.items():
            sp = 1.0
            if c["dur"] < need + .25:
                sp = round((c["dur"] - .25) / need, 2)
                if sp < .35:
                    continue
            span = need * sp
            for i, t in enumerate(c["t"]):
                if t + span > c["dur"] - .15:
                    break
                j = [k for k in range(i, len(c["t"])) if c["t"][k] <= t + span] or [i]
                fs = [c["faces"][k][0] if c["faces"][k] else None for k in j]
                have = [f for f in fs if f]
                face = have[len(have) // 2] if len(have) >= len(fs) / 2 else None
                lum = float(np.mean(np.array(c["lum"])[j]))
                w = tst["weights"]
                f = dict(sim=-6.0 * float(np.mean(c["emb"][j] @ s["emb"])), face=.45 * ((s["face"] is not None) != (face is not None)),
                         sharp=-.2 * min(2.0, float(np.mean(np.array(c["sharp"])[j])) / (ref_sharp + 1e-6)), light=.6 * abs(lum - s["lum"]),
                         you=-.3 * (face is not None and face[3] > .07), reuse=0.0, again=0.0)
                cost = .8 * max(0.0, .05 - lum) / .05 + .01 * abs(float(np.mean(np.array(c["move"])[j])) - s["move"])
                cost += (2.5 if tst["face"] else 6.0) * max(0.0, (face[3] if face else 0) - (.42 if tst["face"] else .3))  # not just face
                cost += 1.2 * (wide and c["h"] > c["w"] and face is None)  # an upright clip cut down to a wide one loses heads
                mk = taste.key(path, t)
                cost -= .5 * tst["moments"].get(mk, 0)
                cost += min(.3, .06 * tst["used"].get(mk, 0))
                if si in stars:
                    cost -= 2.2 * (face is not None and .16 < face[3] < .45 and .33 < face[0] < .67)
                cost -= 3.0 * (path in assign.get(si, ())) + .6 * bool(c.get("fav"))  # one the user loves
                around = range(max(0, j[0] - 1), min(len(c["t"]), j[-1] + 2))  # and just outside it
                q = min(c["good"][k] for k in around)
                cost += 16.0 * max(0.0, .01 - q) + 3.0 * (q < -.045)  # the floor, a blur, the wrong way up
                cost += 4.0 * any(c["flipped"][k] for k in around) + .9 * (float(np.mean(np.array(c["lit"])[j])) < .04)
                for p, t0, t1 in used:
                    if p == path:
                        f["reuse"] += .32
                        cost += (1.1 if t < t1 + .2 and t + span > t0 - .2 else 0)
                view = c["emb"][j[len(j) // 2]]
                for nb in range(max(0, si - 4), min(len(out), si + 5)):
                    if nb != si and out[nb]:
                        near = float(np.clip((float(view @ out[nb][0]["view"]) - .84) / .12, 0, 1))
                        f["again"] += near * (1.0 if abs(nb - si) < 3 else .5)
                for nb in (si - 1, si + 1):
                    if 0 <= nb < len(out) and out[nb] and out[nb][0]["src"] == path:
                        cost += 1.0
                cost += sum(w[k] * x for k, x in f.items())
                cand.append(dict(f={k: round(float(x), 4) for k, x in f.items()}, src=path, t=t, sp=sp, cost=cost, face=face, lum=lum, view=view))
        if not cand:
            from ..errors import ReelForgeError

            raise ReelForgeError(f"No clip is long enough for a {need:.1f} second shot.", "Add a longer raw clip.")
        cand.sort(key=lambda q: q["cost"])
        keep: list[dict] = []
        for q in cand:
            if all(q["src"] != k["src"] or abs(q["t"] - k["t"]) > 1.5 for k in keep):
                keep.append(q)
            if len(keep) == 8:
                break
        out[si] = keep
        used.append((keep[0]["src"], keep[0]["t"], keep[0]["t"] + need * keep[0]["sp"]))
    return out


def calm(curve: list[float], most: float) -> list[float]:
    """The reference's zoom, kept small."""
    c = np.asarray(curve, np.float32)
    span = float(np.ptp(c)) if len(c) else 0.0
    return [round(float(x), 5) for x in (c * most / span if span > most else c)]


def dress(warm, pick: dict, clip: dict, aspect: float, glow: str) -> dict:
    """The engine's shot for a pick: framing and colour."""
    crop, at = _crop(clip, pick["face"], aspect)
    d = dict(src=str(pick["src"]), t=round(pick["t"], 4), sp=pick["sp"], crop=crop, at=at, steady=True, f=pick["f"])
    L = pick["lum"]
    if L < .09:
        d.update(look="dark" if pick["face"] else "room", gain=round(float(np.clip(.10 / max(L, .03), 1, 1.45)), 2))
        if not pick["face"]:
            d["glow"] = dict(c=glow, s=GLOW[glow], at=[.30, .30, .34, .5])
    elif L < .27:
        d.update(look="warm" if warm > .06 else "night", gain=round(float(np.clip(.17 / L, .95, 1.25)), 2))
    else:
        d.update(look="sand", gain=round(float(np.clip(.40 / L, .82, 1.1)), 2))
    return d


def on_beat(shots: list[dict], beats: list[int], down: list[int], fps: float, amount: float) -> None:
    """The picture punches in a little on strong beats, inside shots long enough to feel it. Shots that carry a filmed
    transition are left alone."""
    if amount <= 0 or len(beats) < 4:
        return
    strong = down if len(down) >= max(2, len(beats) / 6) else beats[::2]
    a = 0
    for i, s in enumerate(shots):
        b, a0 = s["end"], a
        a = b
        nxt = shots[i + 1] if i + 1 < len(shots) else {}
        if b - a0 < 12 or s.get("native") or s.get("reel") or s.get("tr") == "hand" or nxt.get("tr") == "hand" or s.get("card") is not None:
            continue
        got: list[int] = []
        for k in strong:
            if a0 + 5 <= k <= b - 4 and (not got or k - got[-1] >= .8 * fps):
                got.append(k - a0)
        if got:
            s["pulse"] = got


def ramps(shots: list[dict], lib: dict, beats: list[int], down: list[int], fps: float, amount: float) -> int:
    """Speed ramps: a moving shot rushes in and lands in slow motion on a strong beat. Only where the clip moves, has
    footage enough for the rush, and no filmed transition needs the shot as it is. Returns how many."""
    from .engine import ramp_speeds

    if amount <= 0 or len(beats) < 4:
        return 0
    strong = down if len(down) >= max(2, len(beats) / 6) else beats[::2]
    cand = []
    a = 0
    for i, s in enumerate(shots):
        a0, b = a, s["end"]
        a = b
        nxt = shots[i + 1] if i + 1 < len(shots) else {}
        c = lib.get(s.get("src"))
        if c is None or b - a0 < 1.4 * fps or s.get("native") or s.get("chosen") or s.get("tr") == "hand" or nxt.get("tr") == "hand" or s.get("card") is not None:
            continue
        hit = next((k - a0 for k in strong if a0 + 10 <= k <= b - 12), None)
        if hit is None:
            continue
        need = float(ramp_speeds(b - a0, hit).sum() + 2) / fps * s.get("sp", 1)
        if s["t"] + need > c["dur"] - .1:
            continue
        near = [k for k, q in enumerate(c["t"]) if s["t"] <= q <= s["t"] + need] or [0]
        move = float(np.mean([c["move"][k] for k in near]))
        if move > 8:  # slow motion is only worth it on movement
            cand.append((move, i, hit))
    picked: list[int] = []
    room = (shots[-1]["end"] / fps) / max(.5, 5.5 / min(2.0, amount))  # about one every five and a half seconds
    for _, i, hit in sorted(cand, reverse=True):
        if len(picked) < room and all(abs(i - k) > 2 for k in picked):
            shots[i]["ramp"] = hit
            shots[i].pop("pulse", None)
            shots[i]["steady"] = False  # the motion is the point
            picked.append(i)
    return len(picked)


# ------------------------------------------------------------------ words

def width(t, font, size, tr=0):
    f = ImageFont.truetype(str(FONTS / (font + ".ttf")), max(8, int(size)))
    return f.getlength(t) + max(0, len(t) - 1) * tr / 1000 * size


class Scene:
    """Where words must not go in each shot: the face most of all, then the person, bright and busy parts."""

    GW = GH = 96

    def __init__(self, E):
        self.E, self.maps, self.masks = E, [], []
        _, _, pw, ph = E.get("pic", (0, 0, E["w"], E["h"]))
        k = 640 / max(pw, ph)
        w, h = int(pw * k) // 2 * 2, int(ph * k) // 2 * 2
        a = 0
        for s in E["shots"]:
            n = max(2, s["end"] - a)
            a = s["end"]
            if s.get("card") is not None:
                self.maps.append(np.zeros((self.GH, self.GW), np.float32))
                self.masks.append(np.zeros((h, w), np.float32))
                continue
            fr = base.decode(Path(E["clips"]) / s["src"], s["t"], n, E["fps"], s.get("sp", 1), s["crop"], s.get("crop2", s["crop"]),
                             w, h, s.get("rot180", False), False)
            idx = sorted({0, n // 2, n - 1})
            al = np.max(base.matte([fr[i] for i in idx], E["matting"]), 0)
            m = np.zeros((h, w), np.float32)
            face = np.zeros((h, w), bool)
            for i in idx:
                g = cv2.cvtColor(fr[i], cv2.COLOR_BGR2GRAY).astype(np.float32) / 255
                busy = cv2.GaussianBlur(np.abs(cv2.Laplacian(cv2.GaussianBlur(g, (0, 0), 1.2), cv2.CV_32F)), (0, 0), 8)
                m += (np.clip((g - .5) * 1.6, 0, .8) + np.clip(busy * 12, 0, .6)) / len(idx)
                for fx, fy, fw, fh in vision.faces(fr[i])[:4]:
                    x0, x1 = int((fx - fw * .75) * w), int((fx + fw * .75) * w)
                    y0, y1 = int((fy - fh * .8) * h), int((fy + fh * .7) * h)
                    face[max(0, y0):max(0, y1), max(0, x0):max(0, x1)] = True
            m = np.where(face, 5, np.minimum(m + .55 * al, 1.6)).astype(np.float32)
            self.maps.append(cv2.resize(m, (self.GW, self.GH), interpolation=cv2.INTER_AREA))
            self.masks.append(al)

    def shots_of(self, a, b):
        out, st = [], 0
        for i, s in enumerate(self.E["shots"]):
            if a < s["end"] and b > st:
                out.append(i)
            st = s["end"]
        return out or [len(self.maps) - 1]

    def cost(self, i, cx, cy, bw, bh):
        """Of a box (0..1 of the picture) in shot i."""
        x0, x1 = int(max(0, cx - bw / 2) * self.GW), int(np.ceil(min(1, cx + bw / 2) * self.GW))
        y0, y1 = int(max(0, cy - bh / 2) * self.GH), int(np.ceil(min(1, cy + bh / 2) * self.GH))
        return float(self.maps[i][y0:max(y0 + 1, y1), x0:max(x0 + 1, x1)].mean())


# The few places words may live. Few, so that they do not jump about.
SPOTS = [(.5, .5), (.5, .80), (.5, .18), (.27, .5), (.73, .5), (.27, .78), (.73, .78)]


def place(blocks: list[dict], scene: Scene, spot: int | None = None) -> None:
    """Give every block (a word, or lines built up together) a spot: away from faces, and the spot of the block before
    unless moving is clearly better. blocks: {a, b, w, h (pixels), want: (x, y) 0..1 or None}; sets cx, cy (0..1)."""
    if not blocks:
        return
    E = scene.E
    _, _, pw, ph = E.get("pic", (0, 0, E["w"], E["h"]))

    def fit(b, p):
        bw, bh = min(.98, b["w"] / pw), min(.98, b["h"] / ph)
        mx, my = bw / 2 + .035, bh / 2 + .05
        return (float(np.clip(p[0], mx, 1 - mx)) if mx < .5 else .5, float(np.clip(p[1], my, 1 - my)) if my < .5 else .5), bw, bh

    U = np.zeros((len(blocks), len(SPOTS)))
    for bi, b in enumerate(blocks):
        ids = scene.shots_of(b["a"], b["b"])
        for k, p in enumerate(SPOTS):
            (cx, cy), bw, bh = fit(b, p)
            U[bi, k] = max(scene.cost(i, cx, cy, bw, bh) for i in ids) + abs(cx - .5) * .5
            if spot is not None:  # where the user wants them; only a face moves them away
                U[bi, k] = (0 if k == spot else 2.0) + (U[bi, k] if U[bi, k] > 2 else 0)
            elif b.get("want"):
                U[bi, k] += .5 * float(np.hypot(cx - b["want"][0], cy - b["want"][1]))
    best, back = U[0].copy(), []
    for bi in range(1, len(blocks)):  # moving is cheap on a cut, dear in the middle of a shot
        same = scene.shots_of(blocks[bi - 1]["a"], blocks[bi - 1]["b"])[-1] == scene.shots_of(blocks[bi]["a"], blocks[bi]["b"])[0]
        step = best[:, None] + (1 - np.eye(len(SPOTS))) * (3.0 if same else .55)
        back.append(step.argmin(0))
        best = step.min(0) + U[bi]
    k = int(best.argmin())
    path = [k]
    for bk in reversed(back):
        k = int(bk[k])
        path.append(k)
    for b, k in zip(blocks, reversed(path)):
        (b["cx"], b["cy"]), _, _ = fit(b, SPOTS[k])


def _groups(ev: list[dict]) -> list[list[dict]]:
    """Lines that share the screen are one block; a block ends when the next begins."""
    out: list[list[dict]] = []
    for e in sorted(ev, key=lambda q: (q["a"], q["y"])):
        g = out[-1] if out else None
        if g and len(g) < 8 and e["a"] < min(o["b"] for o in g) - 1 and all(
                abs(o["y"] - e["y"]) > .5 * e["h"] or abs(o["x"] - e["x"]) > .06 for o in g):
            g.append(e)
        else:
            for o in g or ():
                o["b"] = max(o["a"] + 1, min(o["b"], e["a"]))
            out.append([e])
    return out


def accent(events: list[dict]) -> tuple[float, float, float] | None:
    """The colour the reel sets its captions in, when it is a real colour (not white, grey or black): (r, g, b) 0..1."""
    import colorsys

    got = []
    for e in events:
        c = str(e.get("color") or "")
        if len(c) == 7 and c.startswith("#"):
            r, g, b = (int(c[k:k + 2], 16) / 255 for k in (1, 3, 5))
            h, s, v = colorsys.rgb_to_hsv(r, g, b)
            if s > .45 and v > .45:
                got.append((h, s, v))
    if len(got) < max(2, .25 * len(events)):
        return None
    h = float(np.angle(np.mean([np.exp(2j * np.pi * q[0]) for q in got])) / (2 * np.pi)) % 1  # hues go round
    s, v = float(np.median([q[1] for q in got])), float(np.median([q[2] for q in got]))
    return tuple(round(x, 3) for x in colorsys.hsv_to_rgb(h, min(.85, s), max(.75, v)))


def typeset(events: list[dict], scene: Scene, size: int, liked: dict, rng, spot: int | None = None, font: dict | None = None) -> list[dict]:
    """Words for the engine. events: [{t, a, b (frames), x, y, h (0..1 of the picture)}]."""
    E = scene.E
    px, py, pw, ph = E["pic"]
    fps, end = E["fps"], E["shots"][-1]["end"]
    ev = [dict(e) for e in events if e["b"] - e["a"] >= 2 and e["a"] < end]
    med = float(np.median([e["h"] for e in ev])) if ev else 1.0
    last_key, blocks = -99, []
    tone = accent(ev)  # the reel's own caption colour, for the words that matter
    body, key_font = (font["body"], font["key"]) if font and (FONTS / f"{font['body']}.ttf").is_file() and (FONTS / f"{font['key']}.ttf").is_file() else (SANS, KEY)

    def weight(e):
        w = e["t"].lower().strip(".,!?\"'")
        return e["h"] / med * 1.5 + min(1.5, (e["b"] - e["a"]) / fps) + (1.0 if w.isdigit() else .6 if w not in STOP and len(w) > 3 else -1.5) \
            - (2 if len(w) > 12 or " " in w else 0)

    for g in _groups(ev):
        key = max(g, key=weight)  # the key word of the block, set larger in its own face
        is_key = weight(key) > 1.9 and key["a"] - last_key > 1.3 * fps and key["b"] - key["a"] >= .28 * fps
        last_key = key["a"] if is_key else last_key
        rows: list[list[dict]] = []
        for e in sorted(g, key=lambda q: (q["a"], q["y"], q["x"])):
            row = next((q for q in rows if abs(q[0]["y"] - e["y"]) < .5 * max(e["h"], q[0]["h"])), None)
            if row is not None and row is rows[-1]:
                row.append(e)
            else:
                rows.append([e])
        for e in g:
            e.update(font=body, size=size, tr=-40 if body == SANS else 0, style="glass" if liked["glass"] >= .5 else "pro")
            if is_key and e is key:
                if rng.random() < liked["chrome"] / max(1e-6, liked["chrome"] + liked["glass"]):
                    e.update(font=HEAVY, size=int(size * 1.9), tr=5, style="chrome")
                elif tone:
                    e.update(font=key_font, size=int(size * 2.0), tr=-35 if key_font == KEY else 0, style="solid", fill=tone, glow=.3, tint=tone)
                else:
                    e.update(font=key_font, size=int(size * 2.0), tr=-35 if key_font == KEY else 0, style="glass")
        parts, y, W = [], 0.0, 0.0
        for r in rows:
            r.sort(key=lambda q: (q["a"], q["x"]))
            gap = size * .24
            tot = sum(width(e["t"], e["font"], e["size"], e["tr"]) for e in r) + gap * (len(r) - 1)
            if tot > .86 * pw:
                for e in r:
                    e["size"] = max(8, int(e["size"] * .86 * pw / tot))
                tot = sum(width(e["t"], e["font"], e["size"], e["tr"]) for e in r) + gap * (len(r) - 1)
            y += max(e["size"] for e in r) * (1.0 if parts else .80)
            x = -tot / 2
            for e in r:
                parts.append((e, x, y))
                x += width(e["t"], e["font"], e["size"], e["tr"]) + gap
            W = max(W, tot)
        blocks.append(dict(a=min(e["a"] for e in g), b=max(e["b"] for e in g), w=W, h=y + size * .22, parts=parts,
                           key=key if is_key else None,
                           want=(float(np.mean([e["x"] for e in g])), float(np.mean([e["y"] for e in g])))))
    place(blocks, scene, spot)
    words = []
    for b in blocks:
        for e, x, y in b["parts"]:
            d = dict(t=e["t"], a=int(max(0, e["a"])), b=int(min(end, e["b"])), font=e["font"], size=int(e["size"]),
                     x=round(px + b["cx"] * pw + x, 1), y=round(py + b["cy"] * ph - b["h"] / 2 + y, 1), al="l", tr=e["tr"],
                     style=e["style"])
            d.update({k: e[k] for k in ("an", "fill", "glow", "tint") if k in e})
            if d["b"] - d["a"] >= 2:
                words.append(d)
                if e is b["key"] and len(b["parts"]) == 1:
                    d["key"] = True
    return words


def star_words(events: list[dict], shots: list[dict], fps: int, most: int = 2) -> dict[int, str]:
    """{shot: word} the words to set huge behind the person: short, on screen long enough, within one shot. Numbers first."""
    found = []
    for e in events:
        w = e["t"].strip(".,!?\"'")
        long = (e["b"] - e["a"]) / fps
        if not (2 <= len(w) <= 7 and w.isalnum() and w.lower() not in STOP and long >= .4):
            continue
        inside = [i for i, q in enumerate(shots) if q["a"] - 1 <= e["a"] and e["b"] <= q["b"] + 1]
        if inside:
            found.append((w.isdigit() * 2 + min(1.5, long) - .05 * len(w), inside[0], w))
    out: dict[int, str] = {}
    for _, i, w in sorted(found, reverse=True):
        if len(out) < most and all(abs(shots[i]["a"] - shots[k]["a"]) > 4 * fps for k in out):
            out[i] = w
    return out


def behind(words: list[dict], scene: Scene, stars: dict[int, str], most: int = 2) -> None:
    """Set one or two key words huge, behind the person's head, where that stays readable."""
    E = scene.E
    px, py, pw, ph = E["pic"]
    done: list[int] = []
    is_star = lambda w: stars.get(scene.shots_of(w["a"], w["b"])[0], "").lower() == w["t"].strip(".,!?\"'").lower()  # noqa: E731
    for d in sorted((w for w in words if w.get("key") or is_star(w)), key=lambda w: (not is_star(w), w["a"] - w["b"])):
        ids = scene.shots_of(d["a"], max(d["a"] + 1, d["b"] - 1))
        txt = d["t"].strip(".,!?\"'").upper()
        if len(done) >= most or len(ids) != 1 or not 2 <= len(txt) <= 7 or not txt.isalnum() \
                or d["b"] - d["a"] < .4 * E["fps"] or any(abs(d["a"] - q) < 4 * E["fps"] for q in done):
            continue
        al = scene.masks[ids[0]]
        h, w = al.shape
        ys, xs = np.nonzero(al > .5)
        if not .10 < len(ys) / al.size < .5:
            continue
        top, cx = ys.min() / h, float(np.mean(xs[ys < ys.min() + .15 * h])) / w
        if top > .45 or not .3 < cx < .7:
            continue
        size = int(min(.62 * ph / .75, .80 * pw / width(txt, HEAVY, 100, 40) * 100))
        cap, half = size * .86, width(txt, HEAVY, size, 40) / 2 / pw
        y = float(np.clip((top + .16) * ph + cap / 2, cap + .04 * ph, ph * .96))
        hid = float(al[int(max(0, (y - cap) / ph) * h):int(min(1, y / ph) * h), int((.5 - half) * w):int((.5 + half) * w)].mean())
        if not .08 < hid < .36:
            continue
        d.update(t=txt, font=HEAVY, size=size, x=px + pw / 2, y=round(py + y, 1), al="c", tr=40, style="chrome", behind=True, an="soft")
        done.append(d["a"])


# ------------------------------------------------------------------ lines that stand together

def lines(words: list[dict]) -> list[list[dict]]:
    """Captions that build up together on screen (not the huge ones behind a person): they are moved and sized as one."""
    out: list[list[dict]] = []
    for d in sorted((w for w in words if not w.get("behind") and w.get("an") != "none"), key=lambda w: w["a"]):
        g = out[-1] if out else None
        if g and any(d["a"] < q["b"] and q["a"] < d["b"] for q in g):
            g.append(d)
        else:
            out.append([d])
    return out


def _box(g: list[dict]) -> tuple[float, float, float, float]:
    xs = [(d["x"] - (w / 2 if d.get("al", "c") == "c" else 0), w) for d in g for w in [width(d["t"], d["font"], d["size"], d.get("tr", 0))]]
    return min(x for x, _ in xs), min(d["y"] - d["size"] * .8 for d in g), max(x + w for x, w in xs), max(d["y"] + d["size"] * .22 for d in g)


def move(g: list[dict], E: dict, spot: int | None = None, size: float = 1.0) -> None:
    """Put a line at a spot, and make it larger or smaller, keeping its words in order and inside the picture."""
    px, py, pw, ph = E["pic"]
    x0, y0, x1, y1 = _box(g)
    k = min(size, .9 * pw / max(1.0, x1 - x0), .9 * ph / max(1.0, y1 - y0))
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    for d in g:
        d.update(size=max(8, int(round(d["size"] * k))), x=cx + (d["x"] - cx) * k, y=cy + (d["y"] - cy) * k)
    x0, y0, x1, y1 = _box(g)
    tx, ty = (px + SPOTS[spot][0] * pw, py + SPOTS[spot][1] * ph) if spot is not None else ((x0 + x1) / 2, (y0 + y1) / 2)
    hw, hh = (x1 - x0) / 2, (y1 - y0) / 2
    tx = min(max(tx, px + hw + .03 * pw), px + pw - hw - .03 * pw) if 2 * hw < .94 * pw else px + pw / 2
    ty = min(max(ty, py + hh + .04 * ph), py + ph - hh - .04 * ph) if 2 * hh < .92 * ph else py + ph / 2
    for d in g:
        d.update(x=round(d["x"] + tx - (x0 + x1) / 2, 1), y=round(d["y"] + ty - (y0 + y1) / 2, 1))


def write(E: dict, events: list[dict], font: dict | None, effects: bool, stars: dict[int, str], big: int, tst: dict, rng) -> None:
    """The captions of an edit. events: [{t, a, b (frames), x, y, h (0..1 of the picture)}]"""
    scene = Scene(E)
    pic = E["pic"]
    lo, hi = (.048, .064) if pic[2] / pic[3] > 1.2 else (.075, .105)
    ref = float(np.median([e["h"] for e in events])) * pic[3] * 1.05 if events else 0
    swap = tst["swap"]
    events = [{**e, "t": swap.get(e["t"].lower().strip(".,!?"), e["t"])} for e in events] if tst["captions"] else []
    if tst.get("thin", 1) < 1:  # fewer captions: only the words that carry the line
        events = [e for e in events if e["t"].lower().strip(".,!?'\"") not in STOP]
    E["words"] = typeset(events, scene, int(np.clip(ref, lo * pic[2], hi * pic[2]) * tst["size"]), tst["text"], rng, tst["spot"], font)
    if effects:
        behind(E["words"], scene, stars, big)
    for d in E["words"]:
        d.pop("key", None)


# ------------------------------------------------------------------ the whole edit

def make(st: dict, lib: dict, events: list[dict], fixed: list[dict], fps: int, src_wh: tuple[int, int], song: Path,
         effects: bool = True, assign: dict[int, list[str]] | None = None, side: dict[int, dict] | None = None, picks: list | None = None) -> dict:
    """st: study(); lib: {path: look()}; events: captions; fixed: lines that stay up for most of the reel; side: {shot: the reel's own clip there}; picks: what choose() would find, when the user has placed the clips."""
    side = side or {}
    sw, sh = src_wh
    W, H = (1920, int(1920 * sh / sw) // 2 * 2) if sw > sh else (1080, int(1080 * sh / sw) // 2 * 2)
    p = st["pic"]
    pic = [int(p[0] * W) // 2 * 2, int(p[1] * H) // 2 * 2, int(p[2] * W) // 2 * 2, int(p[3] * H) // 2 * 2]
    aspect = pic[2] / pic[3]
    tst = taste.load()
    big = int(min(3, max(2, st["n"] / fps / 8)))  # words behind you: two, three in a longer reel
    stars = star_words(events, st["shots"], fps, big) if effects else {}
    picks = picks or choose(st["shots"], lib, fps, tst, assign or {}, set(stars), aspect > 1.2, set(side))
    seed = int(st["n"]) + len(st["shots"])
    glow = list(GLOW)[seed % len(GLOW)]  # one colour for the whole reel: changing it on every shot looks cheap
    rng = np.random.default_rng(seed + int(tst["edits"]))  # no two edits alike
    shots, last = [], None
    for i, (s, pk) in enumerate(zip(st["shots"], picks)):
        if i in side:
            shots.append({**side[i], "end": s["b"]})
            continue
        d = dress(s["warm"], pk[0], lib[pk[0]["src"]], aspect, glow)
        d.update(end=s["b"], curve=calm(s["curve"], .09 * tst["zoom"]))
        if s.get("lab") and tst.get("look", .5) > 0:
            d["match"] = s["lab"]  # the reel's colours here, for the engine to lean towards
        if i:
            short = min(s["b"] - s["a"], st["shots"][i - 1]["b"] - st["shots"][i - 1]["a"])
            tr = "spin" if s.get("how") == "spin" else s["tr"]
            if tr in ("whipl", "whipu") and i % 2:
                tr = {"whipl": "whipr", "whipu": "whipd"}[tr]
            if tr is None and short >= 6:
                kinds = [q for q in tst["tr"] if q != "hand" and (q != last or q == "flash") and tst["tr"][q] > 0]
                wt = np.array([tst["tr"][q] for q in kinds])
                tr = str(rng.choice(kinds, p=wt / wt.sum())) if kinds else None
            elif tr and not tst["tr"].get(tr, 1):  # the user never wants this one
                tr = None
            if tr and (short >= 5 or tr == "flash"):
                d["tr"] = last = tr
        d["gain"] = round(d["gain"] * tst["gain"], 3)
        d["options"] = [dress(s["warm"], q, lib[q["src"]], aspect, glow) for q in pk]
        shots.append(d)
    own = {i for i, paths in (assign or {}).items() if paths and shots[i]["src"] in paths} | set(side)
    glance = lambda path, face, t: dress(0.0, dict(src=path, t=t, sp=1.0, face=tuple(face) if face else None, lum=float(np.median(lib[path]["lum"])), f={}),  # noqa: E731
                                         lib[path], aspect, glow)
    if tst["tr"].get("hand", 1) > 0:
        hand.plan(shots, st["shots"], lib, fps, aspect, glance, own)
    moves.plan_cover(shots, st["shots"], lib, fps, glance, own)
    moves.plan_match(shots, st["shots"], lib, fps, aspect, own)
    beats = [round(t * fps) for t in st.get("beats", ())]
    down = [round(t * fps) for t in st.get("down", ())]
    on_beat(shots, beats, down, fps, tst["pulse"])
    ramps(shots, lib, beats, down, fps, tst["ramp"])
    if effects:  # the person lights up as a shot begins
        can = [i for i, d in enumerate(shots) if i and i not in side and d["end"] - shots[i - 1]["end"] >= 10 and picks[i][0]["face"]]
        want = max(1, round(st["n"] / fps / 3.5 * min(2.0, max(tst["fx"].values()) / 1.4))) if can else 0
        for i in sorted(rng.permutation(can)[:want]):
            a, i = shots[int(i) - 1]["end"], int(i)
            kinds = [q for q in tst["fx"] if tst["fx"][q] > 0]
            if not kinds:
                break
            wt = np.array([tst["fx"][q] for q in kinds])
            kind = str(rng.choice(kinds, p=wt / wt.sum()))
            go = min((b for b in beats if a + 1 <= b <= a + 9), key=lambda b: abs(b - a - 2), default=a + 2)  # on the beat
            shots[i]["fx"] = [[kind, go, min(go + FX_FRAMES[kind], shots[i]["end"])]]
    E = dict(w=W, h=H, fps=fps, pic=pic, shots=shots, words=[], clips="", song=str(song), matting=str(vision.matting_model()), punch=round(.03 * min(2.0, tst["pulse"]), 4), look=round(min(1.0, tst.get("look", .5)), 3), sfx=round(min(1.6, tst["sfx"]), 3),
             cover=shots[-1]["end"] // 2)
    write(E, events, st.get("font"), effects, stars, big, tst, rng)
    for f in fixed if tst["captions"] else ():
        s = int(np.clip(f["h"] * H * .95, .028 * W, .06 * W))
        s = int(min(s, s * .92 * W / width(f["t"], "InterTight-600", s, -15)))
        E["words"].append(dict(t=f["t"], a=f["a"], b=min(f["b"], shots[-1]["end"]), font="InterTight-600", size=s, x=int(f["x"] * W),
                               y=int(f["y"] * H + s * .35), al="c", tr=-15, style="pro", white=1, an="none", shadow=.7))
    return E
