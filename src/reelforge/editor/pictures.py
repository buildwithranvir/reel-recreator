"""Pictures that are laid over a reel beside its text: a logo, a photo, a sticker, an arrow, a drawing.

The AI on this computer says what was laid over the filming and roughly where. The exact shape and the moments come from the picture itself:
what is laid over it stands still to the pixel while the filming behind it moves, or it is there at once and gone at once.

A picture goes the same way as a text (see overlay.py): {id, t (what it is), img (its file), x, y (its middle), size (its width, of the
width of the video), a, b, whole}. So it can be moved, made larger, taken away and cut like one.
"""
from __future__ import annotations

import hashlib
import logging
from pathlib import Path

import cv2
import numpy as np

from ..frames import grab_frames

log = logging.getLogger(__name__)
CALM = 16
KINDS = ("logo", "photo", "sticker", "emoji", "arrow", "drawing", "app window")
OTHER = ("writing", "username or logo of the maker", "part of the filming")
LOOK = ("You look at one picture of a short video. Editors lay things over the filming: logos, photos, stickers, emojis, arrows, drawings, app windows. You list what was laid over it, each once, with its box as [y0, x0, y1, x1] from 0 to 1000. "
        "What really is in the room (furniture, clothes, print on clothes, a poster) is part of the filming. Plain text is writing. The name, the @name or the own sign of the person who made the video is \"username or logo of the maker\".")
FORM = {"type": "object", "additionalProperties": False, "required": ["things"], "properties": {"things": {"type": "array", "maxItems": 12, "items": {
    "type": "object", "additionalProperties": False, "required": ["name", "kind", "box_2d"],
    "properties": {"name": {"type": "string", "maxLength": 60}, "kind": {"enum": [*KINDS, *OTHER]}, "box_2d": {"type": "array", "items": {"type": "integer", "minimum": 0, "maximum": 1000}, "minItems": 4, "maxItems": 4}}}}}}


def meet(p: tuple, q: tuple) -> float:
    """How much of the smaller of two boxes (x0, y0, x1, y1) lies in the other."""
    w, h = min(p[2], q[2]) - max(p[0], q[0]), min(p[3], q[3]) - max(p[1], q[1])
    return max(0.0, w) * max(0.0, h) / max(1e-9, min((p[2] - p[0]) * (p[3] - p[1]), (q[2] - q[0]) * (q[3] - q[1])))


def told(b, F: dict[int, np.ndarray], folder: Path, tell) -> list[dict]:
    """What the AI sees laid over the pictures: [{name, kind, box, at: frames in which it was seen}]."""
    out: list[dict] = []
    folder.mkdir(parents=True, exist_ok=True)
    f = folder / "look.jpg"
    for i, (k, im) in enumerate(sorted(F.items())):
        tell(.1 + .6 * i / len(F), "looking for pictures on it")
        s = 896 / max(im.shape[:2])
        f.write_bytes(cv2.imencode(".jpg", cv2.cvtColor(cv2.resize(im, None, fx=s, fy=s, interpolation=cv2.INTER_AREA), cv2.COLOR_RGB2BGR))[1].tobytes())
        for q in b.ask(LOOK, "What was laid over this picture?", schema=FORM, images=[f], heat=.1, most=900)["things"]:
            y0, x0, y1, x1 = (v / 1000 for v in q["box_2d"])
            if x1 - x0 < .015 or y1 - y0 < .008 or q["kind"] in ("writing", OTHER[2]):
                continue
            box = (x0, y0, x1, y1)
            same = next((o for o in out if meet(o["box"], box) > .5 and (o["kind"] == OTHER[1]) == (q["kind"] == OTHER[1])), None)
            if same:
                same["at"].append(k)
            else:
                out.append({"name": " ".join(q["name"].split()), "kind": q["kind"], "box": box, "at": [k]})
    f.unlink(missing_ok=True)
    return out


def inner(m: np.ndarray, box: tuple[int, int, int, int]) -> np.ndarray:
    """The pieces of a mask that lie in the box or reach into it, without crumbs."""
    n, lab, st, _ = cv2.connectedComponentsWithStats(m.astype(np.uint8), connectivity=8)
    x0, y0, x1, y1 = box
    keep = np.zeros(m.shape, bool)
    big = max((int(st[i, 4]) for i in range(1, n)), default=0)
    for i in range(1, n):
        q = lab == i
        if st[i, 4] >= max(12, .03 * big) and q[y0:y1, x0:x1].sum() > .4 * st[i, 4]:
            keep |= q
    return keep


def reaches(m: np.ndarray) -> float:
    """How much of the rim of the region is covered: a wall that stands still too, no thing of its own."""
    return float(np.concatenate([m[0], m[-1], m[:, 0], m[:, -1]]).mean())


def runs(eq: np.ndarray, on: int) -> tuple[np.ndarray, np.ndarray]:
    """For every pixel the first and the last moment around `on` at which it looks as it does then. One look that differs in between does not count."""
    n = len(eq)
    first, last = np.full(eq.shape[1:], on, np.int16), np.full(eq.shape[1:], on, np.int16)
    for out, way in ((first, range(on - 1, -1, -1)), (last, range(on + 1, n))):
        alive, miss = np.ones(eq.shape[1:], bool), np.zeros(eq.shape[1:], bool)
        for k in way:
            alive &= eq[k] | ~miss
            miss = ~eq[k]
            out[alive & eq[k]] = k
    return first, last


def shape(R: np.ndarray, on: int, box: tuple[int, int, int, int], yes: list[int] = (), no: list[int] = ()) -> tuple[np.ndarray, np.ndarray, np.ndarray] | None:
    """R: the region at many moments, n x h x w x 3; on: a moment at which it is there; box: where about, in pixels of the region; yes, no: the
    moments at which the AI saw it and did not see it. (which moments it is there, its mask, its colours) or nothing when it does not stand still."""
    n = len(R)
    x0, y0, x1, y1 = box
    lo, hi = max(0, on - 2), min(n, on + 3)
    ref = np.median(R[lo:hi], 0).astype(np.int16)
    off = np.stack([np.abs(f.astype(np.int16) - ref).max(2) for f in R]).astype(np.uint8)
    first, last = runs(off < CALM, on)
    # all pixels of one thing come and go at the same moment, those of the filming whenever something moves
    px, py = (x1 - x0) // 4, (y1 - y0) // 3
    part = np.s_[max(0, y0 - py):y1 + py, max(0, x0 - px):x1 + px]
    count = np.zeros((n, n), np.float32)
    np.add.at(count, (first[part].ravel(), last[part].ravel()), 1)
    many = cv2.blur(count, (3, 3), borderType=cv2.BORDER_CONSTANT) * 9
    best = (0.0, 0, 0)
    for a, z in np.argwhere(count > max(12, .02 * (x1 - x0) * (y1 - y0))):
        if z - a < 2:
            continue
        fits = np.mean([a - 1 <= k <= z + 1 for k in yes] or [1]) * (.15 + .85 * np.mean([not a + 1 < k < z - 1 for k in no] or [1]))
        best = max(best, (float(many[a, z] * fits ** 2), int(a), int(z)))
    if not best[0]:
        return None
    _, a, z = best
    there = (np.arange(n) >= a) & (np.arange(n) <= z)
    mine = (np.abs(first - a) <= 1) & (np.abs(last - z) <= 1)
    dev = off[there].mean(0)
    core = mine[y0:y1, x0:x1]
    calm = dev < max(3.0, 2.2 * float(np.median(dev[y0:y1, x0:x1][core])) if core.any() else 3.0)
    m = mine & calm
    thin = cv2.morphologyEx(m.astype(np.uint8), cv2.MORPH_OPEN, np.ones((5, 5), np.uint8))  # what hangs on it by a thread is no part of it
    if thin.sum() > .5 * m.sum():
        m &= cv2.dilate(thin, np.ones((5, 5), np.uint8)) > 0
    m = inner(m, box)
    whole = a <= 1 and z >= n - 2
    if whole and (reaches(m) > .12 or m.sum() > 1.6 * (x1 - x0) * (y1 - y0)):  # the wall behind it stands still as well: its edge has to be found by colour
        cx, cy = (x1 - x0) // 6, (y1 - y0) // 6
        g = np.full(m.shape, cv2.GC_BGD, np.uint8)
        g[max(1, y0 - py):min(m.shape[0] - 1, y1 + py), max(1, x0 - px):min(m.shape[1] - 1, x1 + px)] = cv2.GC_PR_BGD
        g[y0 + cy:y1 - cy, x0 + cx:x1 - cx] = cv2.GC_PR_FGD
        try:
            cv2.grabCut(ref.astype(np.uint8), g, None, np.zeros((1, 65)), np.zeros((1, 65)), 5, cv2.GC_INIT_WITH_MASK)
        except cv2.error:
            return None
        m = inner(np.isin(g, (cv2.GC_FGD, cv2.GC_PR_FGD)) & calm, box)
        if reaches(m) > .05:
            return None
    # what is enclosed belongs to it when it stands still too; where the filming moves in it, it is open
    n_, lab, st, _ = cv2.connectedComponentsWithStats((~m).astype(np.uint8), connectivity=4)
    for i in range(1, n_):
        x, y, w, h, _a = st[i]
        hole = lab == i
        if x and y and x + w < m.shape[1] and y + h < m.shape[0] and (dev[hole] < CALM / 2).mean() > .6:
            m |= hole
    m = cv2.morphologyEx(m.astype(np.uint8), cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8)) > 0
    return (there, m, ref.clip(0, 255).astype(np.uint8)) if m.sum() >= 60 else None


def tidy(m: np.ndarray) -> np.ndarray:
    """A card with round corners and a disc get their exact outline back, everything else a smooth one: compression frays the edges."""
    ys, xs = np.nonzero(m)
    x0, y0, x1, y1 = int(np.percentile(xs, .3)), int(np.percentile(ys, .3)), int(np.percentile(xs, 99.7)) + 1, int(np.percentile(ys, 99.7)) + 1
    w, h = x1 - x0, y1 - y0
    yy, xx = np.mgrid[0:m.shape[0], 0:m.shape[1]] + .5
    best = (9.0, None)
    for r in [k / 50 for k in range(26)]:
        R = r * min(w, h)
        dx, dy = np.maximum(np.maximum(x0 + R - xx, xx - (x1 - R)), 0), np.maximum(np.maximum(y0 + R - yy, yy - (y1 - R)), 0)
        q = dx * dx + dy * dy <= R * R if R else (dx + dy) <= 0
        q &= (xx > x0) & (xx < x1) & (yy > y0) & (yy < y1)
        best = min(best, (float((q != m).sum()) / m.sum(), q), key=lambda v: v[0])
    q = ((xx - (x0 + x1) / 2) / (w / 2)) ** 2 + ((yy - (y0 + y1) / 2) / (h / 2)) ** 2 <= 1
    best = min(best, (float((q != m).sum()) / m.sum(), q), key=lambda v: v[0])
    if best[0] < .05:
        return best[1]
    return cv2.GaussianBlur(m.astype(np.float32), (0, 0), 1.6) > .45


def cut_out(m: np.ndarray, ref: np.ndarray, out: Path) -> tuple[int, int, int, int]:
    """Writes the thing with a soft edge and returns its box in the region. Its rim takes the colour from inside: no trace of what was behind it."""
    core = cv2.erode(m.astype(np.uint8), np.ones((3, 3), np.uint8)) if m.sum() > 900 else m.astype(np.uint8)
    core = core if core.sum() > .5 * m.sum() else m.astype(np.uint8)
    k = np.ones((3, 3), np.uint8)
    rgb, have = ref.astype(np.float32), core.astype(np.float32)
    rgb = rgb * have[..., None]
    for _ in range(4):
        near = cv2.dilate(have, k)
        s, c = cv2.blur(rgb, (3, 3)), cv2.blur(have, (3, 3))
        new = (near > 0) & (have == 0)
        rgb[new] = s[new] / np.maximum(c[new], 1e-6)[:, None]
        have = near
    a = np.clip(cv2.GaussianBlur(m.astype(np.float32), (0, 0), .8), 0, 1)
    ys, xs = np.nonzero(a > .02)
    x0, y0, x1, y1 = int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1
    im = np.dstack([rgb[..., ::-1].clip(0, 255), a * 255]).round().astype(np.uint8)[y0:y1, x0:x1]
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(cv2.imencode(".png", im)[1].tobytes())
    return x0, y0, x1, y1


def find(b, video: Path, probe, folder: Path, texts: list[dict], side: list[tuple[float, float]] = (), tell=lambda f, m="": None) -> tuple[list[dict], list[str]]:
    """(the pictures that stand on the reel, the names of what could not be taken). side: when clips of others are seen; what lies on them comes along with them."""
    from . import overlay

    W, H, fps, n = probe.width, probe.height, probe.fps, probe.frame_count
    free = lambda k: not any(x - .05 <= k / fps < y + .05 for x, y in side)  # noqa: E731
    many = int(min(8, max(3, round(probe.duration / 3))))
    ask = [k for k in sorted({int((i + .5) * n / many) for i in range(many)}) if free(k)]
    at = [k for k in sorted({int(v) for v in np.linspace(0, n - 1, int(min(90, max(16, probe.duration * 5))))} | set(ask)) if free(k)]
    if not ask or len(at) < 6:
        return [], []
    F = grab_frames(video, W, H, at)
    at = [k for k in at if k in F]
    seen = told(b, {k: F[k] for k in ask if k in F}, folder, tell)
    written = np.zeros((H, W), bool)
    for d in texts:
        im, x, y = overlay.picture(d, W, H)
        q = written[max(0, y):y + im.shape[0], max(0, x):x + im.shape[1]]
        q |= im[max(0, -y):, max(0, -x):, 3][:q.shape[0], :q.shape[1]] > 20
    near = cv2.dilate(written.astype(np.uint8), np.ones((9, 9), np.uint8)) > 0
    out, left = [], []
    for i, q in enumerate(seen):
        tell(.7 + .3 * i / len(seen), "cutting out the pictures")
        if q["kind"] == OTHER[1]:
            continue
        x0, y0, x1, y1 = (round(v * k) for v, k in zip(q["box"], (W, H, W, H)))
        if near[y0:y1, x0:x1].any() and overlap(texts, q["box"], W, H) > .5:  # an emoji in a line of text
            continue
        mx, my = max(round(.05 * W), (x1 - x0) // 4), max(round(.06 * H), (y1 - y0) // 3)  # its place is only known roughly
        X, Y, U, V = max(0, x0 - mx), max(0, y0 - my), min(W, x1 + mx), min(H, y1 + my)
        R = np.stack([F[k][Y:V, X:U] for k in at])
        got = shape(R, at.index(q["at"][len(q["at"]) // 2]), (x0 - X, y0 - Y, x1 - X, y1 - Y), [at.index(k) for k in q["at"]], [at.index(k) for k in ask if k in F and k not in q["at"]])
        if got is None:
            left.append(q["name"])
            continue
        there, m, ref = got
        m &= ~near[Y:V, X:U]
        ys, xs = np.nonzero(m)
        if len(ys) < 60 or m.sum() > .5 * W * H or m.sum() < .12 * (x1 - x0) * (y1 - y0):  # most of it moves: a recording, no picture
            left.append(q["name"])
            continue
        m = tidy(m)
        name = folder / f"p{hashlib.sha1(m.tobytes() + ref.tobytes()).hexdigest()[:10]}.png"
        u0, v0, u1, v1 = cut_out(m, ref, name)
        place = ((X + u0) / W, (Y + v0) / H, (X + u1) / W, (Y + v1) / H)
        if any(meet(place, o["box"]) > .6 and o["i"] <= there.nonzero()[0][-1] and there.nonzero()[0][0] <= o["j"] for o in out):
            continue
        i0, i1 = int(there.nonzero()[0][0]), int(there.nonzero()[0][-1])

        def stands(ks, m=m, ref=ref, X=X, Y=Y, U=U, V=V):
            G = grab_frames(video, W, H, ks)
            return [k for k in ks if k in G and (np.abs(G[k][Y:V, X:U].astype(np.int16) - ref).max(2)[m] < CALM * 1.5).mean() > .7]
        a = min(stands(list(range(at[i0 - 1], at[i0] + 1))), default=at[i0]) if i0 else 0
        z = max(stands(list(range(at[i1], at[i1 + 1] + 1))), default=at[i1]) + 1 if i1 < len(at) - 1 else n
        whole = z - a > .9 * n
        out.append(dict(id=f"p{len(out) + 1}", t=q["name"] or q["kind"], kind=q["kind"], img=str(name), x=round((place[0] + place[2]) / 2, 4), y=round((place[1] + place[3]) / 2, 4), size=round(place[2] - place[0], 4),
                        a=0.0 if whole else round(a / fps, 3), b=None if whole or z >= n - 1 else round(z / fps, 3), whole=whole, box=place, i=i0, j=i1))
    return [{k: v for k, v in d.items() if k not in ("i", "j", "box")} for d in out], left


def overlap(texts: list[dict], box: tuple, W: int, H: int) -> float:
    from . import overlay

    best = 0.0
    for d in texts:
        im, x, y = overlay.picture(d, W, H)
        t = (x / W, y / H, (x + im.shape[1]) / W, (y + im.shape[0]) / H)
        w, h = min(t[2], box[2]) - max(t[0], box[0]), min(t[3], box[3]) - max(t[1], box[1])
        best = max(best, max(0, w) * max(0, h) / max(1e-9, (box[2] - box[0]) * (box[3] - box[1])))
    return best


def drawn(d: dict, W: int, H: int) -> tuple[np.ndarray, int, int]:
    """The picture as red green blue alpha and where its corner goes, like overlay.picture."""
    im = cv2.imdecode(np.fromfile(d["img"], np.uint8), cv2.IMREAD_UNCHANGED)
    if im is None:
        return np.zeros((1, 1, 4), np.uint8), 0, 0
    w = max(2, round(d["size"] * W))
    h = max(2, round(im.shape[0] * w / im.shape[1]))
    f = im.astype(np.float32)
    f[..., :3] *= f[..., 3:] / 255
    f = cv2.resize(f, (w, h), interpolation=cv2.INTER_AREA if w < im.shape[1] else cv2.INTER_CUBIC)
    f[..., :3] /= np.maximum(f[..., 3:] / 255, 1e-3)
    f[f[..., 3] < 1] = 0
    return f.round().clip(0, 255).astype(np.uint8)[..., [2, 1, 0, 3]], round(d["x"] * W - w / 2), round(d["y"] * H - h / 2)
