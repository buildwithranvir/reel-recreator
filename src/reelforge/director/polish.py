"""The finish of a professional editor: words that arrive as they are spoken, a camera that moves when something matters, transitions,
and graphics that float beside the speaker, behind the shoulder, while the talking goes on.

The film is a row of short segments. Each is drawn picture by picture straight from the recording into its own file and kept, so a
video of any length needs little memory, a stopped run goes on, and a change only draws again what it touches.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import random
import re
import subprocess
import threading
import time
from collections import deque
from dataclasses import replace
from functools import lru_cache
from pathlib import Path
from types import SimpleNamespace

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

from .. import ffmpeg
from ..editor import base as fx
from ..editor import engine
from ..errors import ReelForgeError
from ..paths import models_dir
from . import assemble, captions, direct, doing
from .assemble import COLOUR, FPS, SIZES, Clip
from .listen import Said

log = logging.getLogger(__name__)
VERSION = 6
SS = 1.2               # the recording is read larger than the picture, so that going closer stays sharp
SMALL = (1152, 648)    # what the person is cut out at
SANS, HEAVY, SERIF = "InterTight-700", "InterTight-800", "DMSerifDisplay-400"
ASIDE = 1.15           # how close the camera is while a graphic floats beside the speaker, who moves over to make room


BLINK = 6              # pictures: shorter than this nobody can see what it is
UNDER = 0.79           # upright: a floating graphic ends here, and the subtitles stand on one line below it, still above the buttons of the app
SHRUNK = 0.9           # upright: it is a little smaller, so that the mouth stays free


# ---- words ----------------------------------------------------------------------------------------------------------
@lru_cache(maxsize=64)
def _font(name: str, size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(str(models_dir() / "fonts" / "google" / f"{name}.ttf"), size)


@lru_cache(maxsize=512)
def spell(text: str, font: str, size: int, track: float) -> tuple[np.ndarray, int, float]:
    """A word as a mask: (mask, how far its top is above the line it stands on, its width). track: letter spacing in parts of the size."""
    f, sp = _font(font, size), track * size
    at, x = [], 0.0
    for i, c in enumerate(text):
        at.append(x)
        n = text[i + 1] if i + 1 < len(text) else ""
        x += (f.getlength(c + n) - f.getlength(n) if n else f.getlength(c)) + (sp if n else 0)
    up, down, pad = int(size * 1.05), int(size * 0.35), 4
    im = Image.new("L", (int(x) + 2 * pad + size // 3, up + down), 0)
    d = ImageDraw.Draw(im)
    for c, q in zip(text, at):
        layer = Image.new("L", im.size, 0)
        ImageDraw.Draw(layer).text((pad + q, up), c, font=f, fill=255, anchor="ls")
        im = Image.fromarray(np.maximum(np.asarray(im), np.asarray(layer)))
    del d
    return np.asarray(im, np.float32) / 255, up, x


def width(text: str, font: str, size: int, track: float) -> float:
    return spell(text, font, size, track)[2]


def clean(t: str) -> str:
    return re.sub(r"[,;:.।]+$", "", t)


def layout(L: list[tuple[float, float, list[Said]]], keys: dict[str, int], shape: str, aside: list[tuple[float, float, str]], face: float = 0.5, big: float = 1.75, design: captions.Design | None = None, busy: list[tuple[float, float]] = (), scale: float = 1.0, at: float | None = None) -> list[dict]:
    """Where every spoken word stands and when it comes. The line keeps its place at the bottom; the word that matters is larger and in
    another letter. Beside a floating graphic the lines are narrower and stay with the speaker.
    design: how the words look and move (captions.py). busy: when the place beside the head is taken. scale, at: another size, and how far down (0..1), when the user asked for it."""
    W, H = SIZES[shape]
    size, low, wide = (66, H - 96, 0.74 * W) if shape == "wide" else (84, H - 560, 0.84 * W)
    size, low = round(size * scale), low if at is None else round(at * H)
    out: list[dict] = []
    for a, b, words in L:
        side = next((s for x, y, s in aside if a < y - 0.2 and b > x + 0.2), "")
        cx, room = W / 2, wide
        if side and shape == "wide":
            cx, room = (0.335 * W, 0.50 * W) if side == "right" else (0.665 * W, 0.50 * W)
        low_ = bool(side) and shape == "tall"  # there is one line of room below the graphic
        if low_:
            room = 0.9 * W
        row: list[dict] = []
        if design and words:
            design.begin(words[0].id)
        for w in words:
            k = keys.get(w.id, 0)
            t = clean(w.text) if w is words[-1] else w.text
            if not t:
                continue
            num = bool(re.search(r"\d", t))
            font, s, track = (HEAVY if num else SERIF, round(size * (big + 0.35 * (k - 1))), -0.045 if num else -0.012) if k else (SANS, size, -0.032)
            row.append({"t": t, "font": font, "size": s, "track": track, "key": k, "a": w.a, "b": b})
            if design and k:  # two strong words next to each other belong together: the same letters, the same material
                near = row[-2] if len(row) > 1 and row[-2]["key"] else None
                row[-1] |= {q: near[q] for q in ("look", "font", "tone")} | {"size": near["size"]} if near else design.strong(w.id, num, t) | {"tone": design.accent}
                if near and not captions.spells(near["font"], t):
                    row[-1]["font"] = HEAVY
                elif not near:
                    row[-1]["size"] = captions.even(row[-1]["font"], s, t, width)
        if design:  # what was said steps back a little, the word that is spoken now is the brightest
            for r, q in zip(row, row[1:]):
                if not r["key"]:
                    r["till"] = round(q["a"] * FPS)
        if design and row:
            come = design.arrives(any(r["key"] for r in row))
            for r in row:
                r["come"] = come if not r["key"] else "pop" if come in ("blur", "slide") else come
            power = max(r["key"] for r in row)
            if shape == "wide" and not side and b - a > 0.9 and not any(a < y + 0.1 and b > x - 0.1 for x, y in busy) and design.group(a, len(row), power):
                for r in captions.build(row, W, H, design.groups % 2 == 1, width):
                    r.setdefault("look", "clear")
                    out.append(_word(r, a))
                continue
        if low_:
            for r in row:
                r["size"] = min(72, r["size"]) if not r["key"] else 78
        gap = lambda p, q: 0.25 * min(p["size"], q["size"]) + (0.03 * size if p["key"] != q["key"] else 0)
        for r in row:
            r["w"] = width(r["t"], r["font"], r["size"], r["track"])
        # rows: as few as possible, evenly filled
        total = sum(r["w"] for r in row) + sum(gap(p, q) for p, q in zip(row, row[1:]))
        want = 1 if low_ else max(1, int(np.ceil(total / room)))
        rows: list[list[dict]] = [[]]
        run = 0.0
        for r in row:
            g = gap(rows[-1][-1], r) if rows[-1] else 0
            if not low_ and rows[-1] and (run + g + r["w"] > room or (want > 1 and run >= total / want * 0.93 and len(rows) < want)):
                rows.append([])
                run, g = 0.0, 0
            rows[-1].append(r)
            run += g + r["w"]
        y = low if not low_ else round(UNDER * H + 78)
        for R in rows[::-1]:
            long = sum(r["w"] for r in R) + sum(gap(p, q) for p, q in zip(R, R[1:]))
            k = min(1.0, room / long)
            x = cx - long * k / 2
            x = min(max(x, 0.03 * W), W * 0.97 - long * k)
            for i, r in enumerate(R):
                if k < 1:
                    r["size"] = int(r["size"] * k)
                    r["w"] = width(r["t"], r["font"], r["size"], r["track"])
                x += gap(R[i - 1], r) if i else 0
                r["x"], r["y"] = x, y
                out.append(_word(r, a) | ({"left": round(cx - long * k / 2)} if design else {}))
                x += r["w"]
            y -= max(r["size"] for r in R) * 1.06
    return sorted(out, key=lambda t: (t["a"], t["y"], t["x"]))


def _word(r: dict, begins: float) -> dict:
    q = {"t": r["t"], "font": r["font"], "size": r["size"], "track": r["track"], "key": r["key"], "x": round(r["x"], 1), "y": round(r["y"], 1), "a": round(r["a"] * FPS), "b": round(r["b"] * FPS)}
    return q | {k: r[k] for k in ("look", "come", "tone", "till") if k in r} | ({"from": round(begins * FPS)} if "come" in r else {})


COME = 6  # pictures in which a word comes out of the blur


@lru_cache(maxsize=256)
def _coming(text: str, font: str, size: int, track: float, step: int) -> tuple[np.ndarray, np.ndarray, int, int]:
    """(mask, soft shadow, left, up) of a word while it arrives: sharp, whole and in its place at the last step."""
    m, up, _ = spell(text, font, size, track)
    pad = int(size * 0.42) + 6
    m = np.pad(m, pad)
    e = 1 - (1 - min(1.0, (step + 1) / COME)) ** 3
    if e < 1:
        m = np.roll(cv2.GaussianBlur(m, (0, 0), (1 - e) * size * 0.11 + 0.01), int((1 - e) * size * 0.16), 0) * e
    s = cv2.GaussianBlur(np.roll(m, max(2, size // 34), 0), (0, 0), max(3, size * 0.13))
    return m, np.clip(s * 1.15, 0, 1), pad + 4, pad + up


def write(pic: np.ndarray, words: list[dict], f: int, style: str = "white") -> None:
    """Draws the words of this moment onto the picture."""
    H, W = pic.shape[:2]
    for w in words:
        if not w["a"] <= f < w["b"]:
            continue
        if w.get("come"):
            m, left, up = captions.coming(w["t"], w["font"], w["size"], w["track"], w["come"], min(captions.STEPS - 1, f - w["a"]))
            sh = None
        else:
            m, sh, left, up = _coming(w["t"], w["font"], w["size"], w["track"], min(COME - 1, f - w["a"]))
        x0, y0 = round(w["x"]) - left, round(w["y"]) - up
        a, b, c, d = max(0, y0), min(H, y0 + m.shape[0]), max(0, x0), min(W, x0 + m.shape[1])
        if b <= a or d <= c:
            continue
        m = m[a - y0:b - y0, c - x0:d - x0]
        sh = np.clip(cv2.GaussianBlur(np.roll(m, max(2, w["size"] // 34), 0), (0, 0), max(3, w["size"] * 0.13)) * 1.15, 0, 1) if sh is None else sh[a - y0:b - y0, c - x0:d - x0]
        go = min(1.0, (w["b"] - f) / 3)  # leaves in three pictures
        if "till" in w:
            go *= 1 - 0.22 * min(1.0, max(0.0, (f - w["till"]) / 6))
        part = pic[a:b, c:d]
        if w.get("look"):
            col, al = captions.paint(part, m, w, f, _part(c, a, d, b))
            al = (al * go)[..., None]
            pic[a:b, c:d] = np.clip(part * (1 - al) + col * 255 * al, 0, 255).astype(np.uint8)
            continue
        how = w.get("style") or style
        if how != "white":
            q = {"t": w["t"], "size": w["size"], "style": how, "x": 0, "y": 0, "shadow": 0.35, "glow": 0.2}
            col, al = engine.paint(part, m, q, f, _canvas(W, H))
            al = (al * go)[..., None]
            pic[a:b, c:d] = np.clip(part * (1 - al) + col * 255 * al, 0, 255).astype(np.uint8)
            continue
        x = part.astype(np.float32) * (1 - 0.52 * go * sh[..., None])
        fall = np.linspace(255, 236, m.shape[0], dtype=np.float32)[:, None, None]  # a little darker towards the foot: not flat paper white
        if w.get("come"):
            fall = np.minimum(255, fall * captions.sheen(w, f, c, d - c)[None, :, None])
        if w.get("colour"):
            fall = fall / 255 * np.array(w["colour"], np.float32)
        k = (m * go)[..., None]
        pic[a:b, c:d] = np.clip(x * (1 - k) + fall * k, 0, 255).astype(np.uint8)


def _part(x0: int, y0: int, x1: int, y1: int) -> SimpleNamespace:
    """The piece of the picture a word stands on, in the form the painter wants."""
    yy, xx = np.mgrid[y0:y1, x0:x1].astype(np.float32)
    return SimpleNamespace(w=x1 - x0, h=y1 - y0, xx=xx, yy=yy)


@lru_cache(maxsize=2)
def _canvas(W: int, H: int) -> fx.Canvas:
    return fx.Canvas(W, H)


def light(accent: str, k: float = 0.22) -> list[int]:
    """The accent colour (blue, green, red) with some white in it, so that it can be read over a film."""
    q = [int(accent.lstrip("#")[i:i + 2], 16) for i in (4, 2, 0)]
    return [round(x + (255 - x) * k) for x in q]


def beside_head(a: float, b: float, L: Said, R: Said, face: tuple[float, float], head: tuple[float, float] | None = None, accent: str = "#2a3cff") -> list[dict]:
    """Two big words, one on each side of the head and behind the person."""
    W, H = SIZES["wide"]
    lx, rx = 0.035 * W, 0.965 * W
    gap = 0.115 * W
    il, ir = (face[0] * W - gap, face[0] * W + gap) if head is None else (head[0] * W, head[1] * W)  # where the head begins and ends
    rl, rr = il - lx, rx - ir
    T = [clean(L.text).upper(), clean(R.text).upper()]
    size = 300
    while size > 90 and (width(T[0], HEAVY, size, -0.05) > rl or width(T[1], HEAVY, size, -0.05) > rr):
        size -= 6
    y = face[1] * H + size * 0.38
    x = (lx + (rl - width(T[0], HEAVY, size, -0.05)) / 2, ir + (rr - width(T[1], HEAVY, size, -0.05)) / 2)
    return [{"t": t, "font": HEAVY, "size": size, "track": -0.05, "key": 3, "x": round(q, 1), "y": round(y, 1), "a": round(w.a * FPS), "b": round(b * FPS), "colour": c, "dim": 0.45} for t, q, w, c in zip(T, x, (L, R), ([255, 255, 255], light(accent)))]


def across_when(K: list[dict], L: list[tuple[float, float, list[Said]]], taken: list[tuple[float, float]]) -> list[tuple[Said, float, float]]:
    """The strong single words that stand huge behind the head, across the whole picture: the strongest first, at least eleven seconds apart, only where nothing else is."""
    where = {w.id: (w, b) for _, b, q in L for w in q}
    out: list[tuple[Said, float, float]] = []
    for k in sorted(K, key=lambda k: -k["power"]):
        for w, b in (where[i] for i in k["ids"][:1] if i in where):
            t, end = clean(w.text), max(b, w.a + 1.3)
            end = min([end, *(x - 0.06 for x, _ in taken if x > w.a)])  # it makes room for what comes next
            if k["power"] >= 2 and 4 <= len(t) <= 10 and end - w.a >= 0.75 and not any(x <= w.a < y + 0.15 for x, y in taken) and all(abs(w.a - q[1]) > 11 for q in out):
                out.append((w, w.a, end))
    return sorted(out, key=lambda q: q[1])


def across(w: Said, a: float, b: float, face: tuple[float, float], look: dict) -> list[dict]:
    """One huge word behind the person, as in the reels. It stands on the freer side of the head and only its edge goes behind it: covered in the middle nobody can read it.
    Nothing when there is too little room for it to be huge."""
    W, H = SIZES["wide"]
    t, font = clean(w.text).upper(), look["font"]
    if not captions.spells(font, t):
        font = HEAVY
    head, right = 0.115 * W, face[0] < 0.5  # half a head with its hair
    room = (0.97 * W - face[0] * W if right else face[0] * W - 0.03 * W) - head
    size = 460
    long = lambda: width(t, font, size, -0.02)
    while size > 120 and long() * (1 - 0.3 / len(t)) > room:  # a third of one letter may be hidden
        size -= 6
    if size < 170:
        return []
    x = 0.97 * W - long() if right else 0.03 * W
    if long() < room:  # a short one stays close to the head
        x = face[0] * W + head - 0.3 * long() / len(t) if right else face[0] * W - head - long() * (1 - 0.3 / len(t))
    y = max(size * 0.86, face[1] * H + size * 0.02)
    return [{"t": t, "font": font, "size": size, "track": -0.02, "key": 3, "x": round(x, 1), "y": round(y, 1), "a": round(a * FPS), "b": round(b * FPS), "dim": 0.3, "come": "blur"} | {k: look[k] for k in ("look", "tone") if k in look}]


# ---- the person -----------------------------------------------------------------------------------------------------
_net = None


def can_cut_out() -> bool:
    try:
        import torch
        return torch.cuda.is_available() and next((models_dir() / "rvm").glob("*.torchscript"), None) is not None
    except (ImportError, OSError):
        return False


class Person:
    """Cuts the speaker out, one picture after the other; it remembers the ones before, so the edge does not flicker."""

    def __init__(self) -> None:
        import torch
        global _net
        if _net is None:
            _net = torch.jit.load(str(next((models_dir() / "rvm").glob("*.torchscript")))).cuda().eval().float()
        self.rec: list = [None] * 4
        self.warm = False

    def __call__(self, pic: np.ndarray) -> np.ndarray:
        import torch
        h, w = pic.shape[:2]
        size = SMALL if w > h else SMALL[::-1]
        s = cv2.resize(pic, size, interpolation=cv2.INTER_AREA)
        with torch.no_grad():
            t = (torch.from_numpy(s[..., ::-1].copy()).cuda().permute(2, 0, 1)[None].float() / 255) ** 0.8
            for _ in range(1 if self.warm else 5):
                _, p, *self.rec = _net(t, *self.rec, downsample_ratio=0.5)
        self.warm = True
        return np.clip((p[0, 0].float().cpu().numpy() - 0.06) / 0.86, 0, 1)


def let_go() -> None:
    """Gives the graphics card back."""
    global _net
    if _net is not None:
        import torch
        _net = None
        torch.cuda.empty_cache()


# ---- the camera -----------------------------------------------------------------------------------------------------
MOVES = ("zoomin", "zoomout", "whipl", "whipr", "whipu")


def glide(keys: list[list[float]], u: float) -> tuple[float, float]:
    """(how close, how far aside) at picture u. keys: [picture, close, aside, how slow], each reached by gliding, fast at first and then settling."""
    s, x = keys[0][1], keys[0][2]
    for i, (f, ks, kx, slow) in enumerate(keys):
        if f > u and i:
            break
        till = min(u, keys[i + 1][0]) if i + 1 < len(keys) else u
        k = float(np.exp(-max(0.0, till - f) / max(0.01, slow * FPS))) if slow else 0.0
        s, x = ks + (s - ks) * k, kx + (x - kx) * k
    return s, x


def camera(keys: list[list[float]], n: int, tin: str | None, tout: str | None, u: float) -> tuple[float, float, float, float]:
    s, x = glide(keys, u)
    y, K = 0.0, min(7, max(2, n // 2))
    qi, qo = max(0.0, 1 - max(0.0, u) / K) ** 3, max(0.0, (min(u, n - 1) - (n - 1 - K)) / K) ** 3
    if tout == "zoomin":
        s *= 1 + 0.28 * qo
    elif tout == "zoomout":
        s = 1 + (s - 1) * (1 - qo)
    if tin == "zoomin":
        s = 1 + (s - 1) * (1 - qi)
    elif tin == "zoomout":
        s *= 1 + 0.28 * qi
    for q, t, sign in ((qi, tin, 1), (qo, tout, -1)):
        if q > 0 and t in ("whipl", "whipr"):
            x += (sign if t == "whipl" else -sign) * 0.7 * q
        elif q > 0 and t == "whipu":
            y += sign * 0.7 * q
    return s, x, y, 0.0


# ---- planning -------------------------------------------------------------------------------------------------------
def framed(c: Clip, W: int, H: int) -> tuple[float, float]:
    """Where the head is once the recording is cut to the shape."""
    k = max(W / c.w, H / c.h)
    w, h = max(W, c.w * k), max(H, c.h * k)
    x = min(max(c.face[0] * w - W * c.stand, 0), w - W)
    y = min(max(c.face[1] * h - H * 0.38, 0), h - H) if h > H else 0
    return (c.face[0] * w - x) / W, (c.face[1] * h - y) / H


def high(c: Clip, W: int, H: int) -> float:
    """How high the face is once the recording is cut to the shape. 0: not known."""
    return c.tall * max(W / c.w, H / c.h) * c.h / H


# Measured in the creators' videos the user likes (150 cuts): two of three are plain hard cuts, then come zooms, flashes and whips.
# Which one it is depends on what happens there: into a graphic one dives, out of it one steps back, a new thought gets a flash.
BAG = {"in": {"zoomin": 0.42, "flash": 0.20, "whipl": 0.16, "wipe": 0.14, "burn": 0.08}, "out": {"zoomout": 0.40, "flash": 0.22, "whipr": 0.18, "wipe": 0.08, "burn": 0.12},
       "new": {"flash": 0.40, "zoomin": 0.18, "whipl": 0.16, "whipr": 0.10, "burn": 0.16}}


def transitions(kinds: list[str], seed: int, bag: dict[str, dict[str, float]] = BAG, at: list[int] = ()) -> list[str | None]:
    """How the picture goes from each segment to the next. kinds: what each segment shows, 'cut' for a join inside one thought.
    Never the same twice in a row. at: where each segment begins; the choice hangs on that, so taking out one graphic does not change the transitions after it."""
    pick, last, out = random.Random(seed), None, []
    for i, (p, q) in enumerate(zip(kinds, kinds[1:]), 1):
        if at:
            pick = random.Random(f"{seed}|{at[i]}")
        if q == "cut":
            out.append(None)
            continue
        here = bag["in" if q in ("graphic", "broll") else "out" if p in ("graphic", "broll") else "new"]
        L = [t for t in here if t != last]
        last = pick.choices(L, [here[t] for t in L])[0]
        out.append(last)
    return out


NEAR, CALM = 0.115, 2.4  # how much closer a cut goes, and how long a picture stays before the next one


def turns(starts: list[float], busy: list[tuple[float, float]], end: float) -> list[tuple[float, bool]]:
    """Hard cuts to closer and back while nothing else happens: [(second, closer?)]. They fall where a sentence begins, and never while something else moves."""
    out: list[tuple[float, bool]] = []
    last, close = 0.0, False
    for t in sorted(starts):
        inside = next((y for x, y in busy if x - 1.0 < t < y + 0.8), None)
        if inside is not None:
            last = max(last, inside)
            continue
        if t - max([last, *(y for _, y in busy if y <= t)]) < CALM or end - t < 1.2:
            continue
        close = not close
        out.append((t, close))
        last = t
    return out


def plan(clips: list[Clip], pieces: list, full: list[tuple[float, float, Path]], aside: list[tuple[float, float, Path, str]], broll: list[tuple[float, float, Clip, float]], words: list[dict],
         behind: list[dict], accents: list[tuple[float, float, int]], flashes: list[float], shape: str, seed: int = 0, accent: str = "#2a3cff", small: bool = True,
         starts: list[float] = (), tints: dict[float, str] | None = None, stage: dict | None = None, up: float = 0.0, hard: bool = False, zoom: float = 1.0, change: float = 1.0) -> list[dict]:
    """Every segment with all that happens in it, in pictures counted from its own first one.
    starts: where sentences begin. tints: the colour of the graphic that starts at a second.
    stage: an opening in front of black, {b: until when, top: the film above, edge: where it has faded, face: (x, y, how high)}. up: how far the speaker is moved up. hard: plain cuts only.
    zoom, change: how much of the camera moves and of the transitions there is, 0 to 1 and more."""
    W, H = SIZES[shape]
    fr = lambda t: round(t * FPS)
    G = [(fr(a), fr(b), p) for a, b, p in full]
    B = [(fr(a), fr(b), c, start) for a, b, c, start in broll]
    seg: list[dict] = []
    t, close, last = 0.0, False, None
    for p in pieces:
        same = last == p.clip
        close = not close if same else False
        last = p.clip
        raw = clips[p.clip].raw
        a, b = fr(t), fr(t + p.b - p.a)
        free = [(a, b)]
        if stage and a < fr(stage["b"]) < b:
            free = [(a, fr(stage["b"])), (fr(stage["b"]), b)]
        for x, y, *_ in G + B:
            free = [q for u, v in free for q in ((u, min(v, x)), (max(u, y), v)) if q[1] > q[0]]
        for u, v in free:
            seg.append({"kind": "you", "a": u, "n": v - u, "ss": p.a + (u - a) / FPS, "clip": p.clip, "base": 1.0 if raw else 1.0 + (0.09 if close else 0.03) * zoom, "join": same and u == a and not raw})
        t += p.b - p.a
    seg += [{"kind": "graphic", "a": x, "n": y - x, "file": str(p)} for x, y, p in G if y > x]
    seg += [{"kind": "broll", "a": x, "n": y - x, "ss": start, "extra": c} for x, y, c, start in B if y > x]
    seg.sort(key=lambda s: s["a"])
    for q, s in zip(seg[:], seg[1:]):  # a few pictures left over between two parts would be a flicker: what comes before stays that much longer
        if s["kind"] == "you" and s["n"] < BLINK:
            before_ = max((x for x in seg if x["a"] < s["a"]), key=lambda x: x["a"])
            before_["n"] += s["n"]
            seg.remove(s)
    before = lambda i: seg[i]["kind"] == seg[i - 1]["kind"] == "you" and seg[i]["join"] and seg[i - 1]["a"] + seg[i - 1]["n"] == seg[i]["a"]
    T = transitions(["cut" if i and before(i) else s["kind"] for i, s in enumerate(seg)], seed, at=[s["a"] for s in seg])
    if hard or change <= 0:
        T = [None] * len(T)
    raw = [s["kind"] == "you" and clips[s["clip"]].raw for s in seg]
    T = [None if raw[i] or raw[i + 1] or change < 1 and sum(q is not None for q in T[:i]) % 2 else t for i, t in enumerate(T)]  # clips of the reel follow with plain cuts, as they do there
    if small and shape == "wide":  # the speaker stays, small, while a graphic fills the picture
        shown = [i for i, s in enumerate(seg) if s["kind"] == "graphic"]
        for k, i in enumerate(shown):
            s, t = seg[i], 0.0
            s["you"] = []
            for p in pieces:
                a, b = fr(t), fr(t + p.b - p.a)
                u, v = max(a, s["a"]), min(b, s["a"] + s["n"])
                if v > u:
                    c = clips[p.clip]
                    s["you"].append({"from": u - s["a"], "n": v - u, "src": ["-ss", f"{p.a + (u - a) / FPS:.4f}", "-i", str(c.path)], "chain": assemble.framing(replace(c, stand=0.5), *LITTLE, 1.0), "face": framed(c, W, H)})
                t += p.b - p.a
            s["open"] = s["close"] = 0.0
            if s["you"] and s["n"] > 4 * GROW:  # now and then you shrink into the corner and grow back out of it; otherwise a transition
                if k % 2 == 0 and i and seg[i - 1]["kind"] == "you":
                    s["open"], T[i - 1] = seg[i - 1]["base"], None
                if k % 3 != 1 and i + 1 < len(seg) and seg[i + 1]["kind"] == "you":
                    s["close"], T[i] = seg[i + 1]["base"], None
    A = [(fr(a), fr(b), p, s) for a, b, p, s in aside]
    total = sum(p.b - p.a for p in pieces)
    cuts = [(fr(x), near) for x, near in turns(list(starts), sorted([(a, b) for a, b, *_ in [*full, *(q for q in aside if q[3] != "as"), *broll]] + [(a, b) for a, b, _ in accents] + [(q["a"] / FPS, q["b"] / FPS) for q in behind]), total)]
    tint = {fr(k): v for k, v in (tints or {}).items()}
    hidden = set()
    lower = {str(p): lowered(p, (y - x) / FPS) for x, y, p, side in A if side != "as"} if shape == "tall" else {}  # "as": it stands where it stood in the reel, whatever is there
    if A and shape == "wide" and can_cut_out():
        doing.say("Looking whether your hands would cover a floating graphic", by="This app")
        for x, y, _, side in A:  # behind the shoulder looks best, but it has to be readable
            for s in seg if side != "as" else ():
                u, v = max(x, s["a"]), min(y, s["a"] + s["n"])
                if s["kind"] == "you" and v - u > 5 and in_the_way(clips[s["clip"]], s["ss"] + (u - s["a"]) / FPS, (v - u) / FPS, side) > 0.05:
                    hidden.add((x, y))
    for i, s in enumerate(seg):
        a, n = s["a"], s["n"]
        s["tin"], s["tout"] = T[i - 1] if i else None, T[i] if i < len(T) else None
        own = lambda k: tint.get(seg[k]["a"]) if 0 <= k < len(seg) and seg[k]["kind"] == "graphic" else None
        s["accent"] = own(i) or accent  # the colour that flows over a change, and the ring around you, belong to the graphic
        s["cin"], s["cout"] = own(i) or own(i - 1) or accent, own(i) or own(i + 1) or accent
        rel = lambda L: [w | {"a": w["a"] - a, "b": w["b"] - a} for w in L if w["a"] < a + n and w["b"] > a]
        if s["kind"] != "you":
            if s["kind"] == "graphic":
                s |= {"src": ["-i", s.pop("file")], "chain": f"scale={W}:{H},setsar=1", "ss_": 1.0, "at": (0.5, 0.5), "keys": [[0, 1.0, 0.0, 0]], "words": [], "behind": [], "over": [], "flash": []}
            else:
                c = s.pop("extra")
                s |= {"src": ["-ss", f"{s['ss']:.4f}", "-i", str(c.path)], "chain": assemble.framing(c, int(W * SS), int(H * SS), 1.0), "ss_": SS, "at": framed(c, W, H), "keys": [[0, 1.0, 0.0, 0], [0, 1.06, 0.0, 1.6]], "words": rel(words), "behind": [], "over": [], "flash": []}
            continue
        c = clips[s["clip"]]
        face = framed(c, W, H)
        base = s["base"]
        was = lambda f: base + (NEAR if next((c for q, c in reversed(cuts) if q <= f and q >= a), False) else 0.0)
        s["up"] = up
        if c.raw:
            s |= {"src": ["-ss", f"{s['ss']:.4f}", "-i", str(c.path)], "chain": assemble.framing(c, int(W * SS) // 2 * 2, int(H * SS) // 2 * 2, 1.0), "ss_": SS, "at": (0.5, 0.5), "keys": [[0, 1.0, 0.0, 0]], "words": rel(words), "behind": [],
                  "over": [{"file": str(p), "from": x - a, "n": y - x, "side": side, "front": True, "to": None} for x, y, p, side in A if side == "as" and x < a + n and y > a], "flash": [], "up": 0.0}
            continue
        if stage and a < fr(stage["b"]) - 2:
            tall = high(c, W, H)
            x, y, t = stage["face"] or (0.5, 0.62, tall)
            k = min(1.3, max(0.85, t / tall)) if tall else 1.0
            x = max(min(x, k * face[0] + 0.07), 1 - k * (1 - face[0]) - 0.07)  # not much further than the recording reaches
            s |= {"src": ["-ss", f"{s['ss']:.4f}", "-i", str(c.path)], "chain": assemble.framing(c, int(W * SS) // 2 * 2, int(H * SS) // 2 * 2, 1.0), "ss_": SS, "at": face, "keys": [[0, k * (1.05 if i % 2 else 1.0), x - face[0], 0]], "words": rel(words), "behind": [],
                  "over": [{"file": str(p), "from": q - a, "n": r - q, "side": side, "front": True, "to": None} for q, r, p, side in A if q < a + n and r > a], "flash": [], "up": -(y - face[1]), "stage": {"top": stage["top"], "from": a, "edge": stage["edge"]}}
            continue
        near = base
        keys: list[list[float]] = [[0, near, 0.0, 0]]
        marks: list[tuple[int, float, float, float]] = []
        for x, y, _, side in A:  # the speaker makes room, and comes back
            if side == "as":
                continue
            d = min(0.085, (ASIDE - 1) * ((1 - face[0]) if side == "right" else face[0]) - 0.002) * (-1 if side == "right" else 1)
            if shape == "tall":
                d = 0.0
            marks += [(x - 3, ASIDE if shape == "wide" else 1.0, d, 0.26), (y - 6, was(y), 0.0, 0.26)]
        for x, y, _ in accents:  # a push in on what matters, and out again
            if not any(fr(x) < q + 8 and fr(y) > p - 8 for p, q, _, side in A if side != "as"):
                marks += [(fr(x), was(fr(x)) + 0.10, 0.0, 0.14), (fr(y), was(fr(y)), 0.0, 0.30)]
        marks += [(q, base + (NEAR if c else 0.0), 0.0, 0) for q, c in cuts if a + 12 < q < a + n - 12]
        for f, q, d, slow in sorted(marks):
            if f - a >= n:
                continue
            if f <= a:  # began before this segment: it is so from the first picture
                keys = [[0, q, d, 0]]
            else:
                keys.append([f - a, q, d, slow])
        if zoom != 1:
            keys = [[f, q if f == 0 and q == base else round(1 + (q - 1) * zoom, 4), d, slow] for f, q, d, slow in keys]
        s |= {"src": ["-ss", f"{s['ss']:.4f}", "-i", str(c.path)], "chain": assemble.framing(c, int(W * SS) // 2 * 2, int(H * SS) // 2 * 2, 1.0), "ss_": SS, "at": face, "keys": keys, "words": rel(words), "behind": rel(behind),
              "over": [{"file": str(p), "from": x - a, "n": y - x, "side": side, "front": shape == "tall" or side == "as" or (x, y) in hidden, "to": lower.get(str(p)), "copied": Path(p).name.startswith("text-")} for x, y, p, side in A if x < a + n and y > a], "flash": [fr(q) - a for q in flashes if a <= fr(q) < a + n - 10]}
    return seg


# ---- drawing --------------------------------------------------------------------------------------------------------
class Reel:
    """Pictures of a film, one after the other, read ahead a little by a thread of its own."""

    def __init__(self, args: list[str], w: int, h: int, deep: int = 3) -> None:
        self.shape = (h, w, deep)
        self.p = subprocess.Popen([ffmpeg.require("ffmpeg"), "-v", "error", *args, "-pix_fmt", "bgr24" if deep == 3 else "bgra", "-f", "rawvideo", "-"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                  creationflags=ffmpeg._CREATE_NO_WINDOW, bufsize=0)
        self.q: deque = deque()
        self.cond, self.end = threading.Condition(), False
        self.last: np.ndarray | None = None
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self) -> None:
        size = int(np.prod(self.shape))
        while True:
            buf, got = bytearray(size), 0
            view = memoryview(buf)
            while got < size:
                try:
                    k = self.p.stdout.readinto(view[got:])  # type: ignore[union-attr]
                except (OSError, ValueError):
                    k = 0
                if not k:
                    break
                got += k
            with self.cond:
                if got < size:
                    self.end = True
                else:
                    self.q.append(np.frombuffer(buf, np.uint8).reshape(self.shape))
                self.cond.notify_all()
                while len(self.q) >= 6 and not self.end:
                    self.cond.wait()
                if self.end:
                    return

    def peek(self) -> np.ndarray | None:
        with self.cond:
            while not self.q and not self.end:
                self.cond.wait(30)
            return self.q[0] if self.q else None

    def next(self) -> np.ndarray | None:
        """The next picture; the last one again when the film ends a moment early."""
        with self.cond:
            while not self.q and not self.end:
                self.cond.wait(30)
            if self.q:
                self.last = self.q.popleft()
            self.cond.notify_all()
        return self.last

    def close(self) -> None:
        with self.cond:
            self.end = True
            self.q.clear()
            self.cond.notify_all()
        if self.p.poll() is None:
            self.p.kill()
        self.p.wait()
        self.p.stdout.close()  # type: ignore[union-attr]


def lowered(film: Path, seconds: float) -> tuple[float, float, float] | None:
    """How a floating graphic is made smaller and moved (scale, x, y) so that it ends where the subtitles begin."""
    W, H = SIZES["tall"]
    r = Reel(["-ss", f"{seconds * 0.6:.2f}", "-i", str(film)], W, H, 4)
    try:
        top = r.next()
    finally:
        r.close()
    ys = np.flatnonzero((top[..., 3] > 128).sum(1) > W * 0.2) if top is not None else ()
    return (SHRUNK, W * (1 - SHRUNK) / 2, UNDER * H - (int(ys[-1]) + 1) * SHRUNK) if len(ys) else None


def moved(top: np.ndarray, to: tuple[float, float, float]) -> np.ndarray:
    """The see-through picture, smaller and in its new place. Colour is weighed by how solid it is, so no dark rim appears."""
    k, x, y = to
    ys, xs = np.flatnonzero(top[..., 3].max(1)), np.flatnonzero(top[..., 3].max(0))
    if not len(ys):
        return top
    y0, y1, x0, x1 = ys[0], ys[-1] + 1, xs[0], xs[-1] + 1
    part = top[y0:y1, x0:x1].astype(np.float32)
    part[..., :3] *= part[..., 3:] / 255
    H, W = top.shape[:2]
    a, b = max(0, int(k * y0 + y) - 1), min(H, int(k * y1 + y) + 2)
    c, d = max(0, int(k * x0 + x) - 1), min(W, int(k * x1 + x) + 2)
    got = cv2.warpAffine(part, np.float32([[k, 0, k * x0 + x - c], [0, k, k * y0 + y - a]]), (d - c, b - a), flags=cv2.INTER_LINEAR)
    got[..., :3] *= 255 / np.maximum(got[..., 3:], 1)
    out = np.zeros_like(top)
    out[a:b, c:d] = np.clip(got, 0, 255)
    return out


def outlined(top: np.ndarray) -> bool:
    """Do the light letters have a dark line of their own around them?"""
    small = top[::2, ::2]
    solid = small[..., 3] > 128
    light = solid & (small[..., :3].max(2) > 190)
    ring = (cv2.dilate(light.astype(np.uint8), np.ones((3, 3), np.uint8)) > 0) & ~light
    return bool(ring.any()) and float((solid & (small[..., :3].max(2) < 110))[ring].mean()) > 0.6


def readable(pic: np.ndarray, top: np.ndarray, o: dict | None = None) -> np.ndarray:
    """A light title on a light wall cannot be read: the wall gets softly darker towards the upper edge. Where it is dark already, nothing changes.
    o: what is remembered about this title from picture to picture. The light in the room must not change because a head moves behind the words."""
    H, W = pic.shape[:2]
    o = {} if o is None else o
    if o.get("copied"):  # words of the reel, with the line around them that they have there
        if "outlined" not in o:
            o["outlined"] = outlined(top)
        if o["outlined"]:
            return pic
    size = (W // 8, H // 8)
    al = cv2.resize(top[..., 3], size, interpolation=cv2.INTER_AREA).astype(np.float32) / 255
    if not 0.001 < al.mean() < 0.08:  # nothing there, or a window and no words
        return pic
    seen = top[::4, ::4][top[::4, ::4, 3] > 200]
    if not len(seen) or (seen[:, :3].max(1) > 190).mean() < 0.4:  # dark words
        return pic
    near = np.clip(cv2.GaussianBlur(cv2.dilate(al, np.ones((3, 3), np.uint8)), (0, 0), 2) * 1.5, 0, 1)
    grey = cv2.resize(cv2.cvtColor(pic, cv2.COLOR_BGR2GRAY), size, interpolation=cv2.INTER_AREA)
    wall = lambda soft: np.clip((cv2.GaussianBlur(grey, (0, 0), soft).astype(np.float32) - 120) / 80, 0, 1)
    need = min(1.0, float((near * wall(2)).max()) * 1.3)
    if "need" in o:
        need = min(max(need, o["need"]), o["need"] + 0.02)
    o["need"] = need
    if need < 0.1:
        return pic
    # from the words to the upper edge of the picture, like light that gets weaker there: a spot or a stripe on the wall looks like dirt
    at = np.flatnonzero(near.max(1) > 0.5)
    y, h = np.arange(size[1], dtype=np.float32), size[1]
    if not len(at) or at[-1] > 0.35 * h:  # subtitles come and go all the time: that would flicker
        return pic
    x = np.clip(1 - (y - at[-1] + 0.01 * h) / (0.17 * h), 0, 1)
    k = need * (x * x * (3 - 2 * x))[:, None] * wall(1.2)
    ys = np.flatnonzero(k.max(1) > 0.01)
    a, b = int(ys[0]) * 8, min(H, (int(ys[-1]) + 1) * 8)
    f = cv2.resize(1 - 0.48 * k, (W, H), interpolation=cv2.INTER_LINEAR)[a:b, :, None]
    out = pic.copy()
    out[a:b] = (out[a:b] * f).astype(np.uint8)
    return out


def _lay(pic: np.ndarray, top: np.ndarray) -> np.ndarray:
    """A see-through picture over this one. What is behind its glass is soft, as behind frosted glass."""
    al = top[..., 3]
    ys, xs = np.flatnonzero(al.max(1)), np.flatnonzero(al.max(0))
    if not len(ys):
        return pic
    y0, y1, x0, x1 = ys[0], ys[-1] + 1, xs[0], xs[-1] + 1
    part = np.ascontiguousarray(pic[y0:y1, x0:x1])
    a = np.multiply(al[y0:y1, x0:x1], 1 / 255, dtype=np.float32)
    h, w = part.shape[:2]
    soft = cv2.resize(cv2.GaussianBlur(cv2.resize(part, (max(1, w // 8), max(1, h // 8)), interpolation=cv2.INTER_AREA), (0, 0), 4), (w, h), interpolation=cv2.INTER_LINEAR)
    m = np.clip((a - 0.45) * 5, 0, 1)
    out = pic.copy()
    out[y0:y1, x0:x1] = mixed(np.ascontiguousarray(top[y0:y1, x0:x1, :3]), mixed(soft, part, m), a)
    return out


def mixed(p: np.ndarray, q: np.ndarray, k: np.ndarray) -> np.ndarray:
    """k of p and the rest of q."""
    return cv2.blendLinear(p, q, k, 1 - k)


@lru_cache(maxsize=256)
def _turned(path: str) -> int:
    """How far the phone says its film has to be turned, 0 to 270."""
    v = next((q for q in ffmpeg.ffprobe_json(Path(path))["streams"] if q.get("codec_type") == "video"), {})
    return next((int(float(d["rotation"])) for d in v.get("side_data_list", []) if "rotation" in d), 0) % 360


def _reading(s: dict, n: int) -> list[str]:
    """A recording is read and made smaller on the graphics card, about four times as fast."""
    m = re.match(r"scale=(\d+):(\d+):flags=lanczos,(crop=.*)$", s["chain"])
    turn = _turned(s["src"][-1]) if m else 0
    if not m or turn not in (0, 180) or assemble.codec()[1] != "h264_nvenc":
        return [*s["src"], "-an", "-vf", f"fps={FPS},{s['chain']}", "-frames:v", str(n)]
    return ["-noautorotate", "-hwaccel", "cuda", "-hwaccel_output_format", "cuda", *s["src"], "-an", "-vf", f"scale_cuda={m[1]}:{m[2]}:interp_algo=lanczos:format=nv12,hwdownload,format=nv12,{'hflip,vflip,' if turn else ''}fps={FPS},{m[3]}", "-frames:v", str(n)]


def head_room(c: Clip, ss: float, seconds: float) -> tuple[float, float] | None:
    """How far the head reaches to the left and right during these seconds, 0..1 of the picture, so that no letter disappears behind the hair."""
    face, person, L, R = framed(c, *SIZES["wide"]), Person(), [], []
    r = Reel(["-ss", f"{ss:.3f}", "-t", f"{seconds:.3f}", "-i", str(c.path), "-an", "-vf", f"fps=4,{assemble.framing(c, *SMALL, 1.0)}"], *SMALL)
    try:
        while (pic := r.peek()) is not None:
            r.next()
            person.rec, person.warm = [None] * 4, False
            m = person(pic)
            h, w = m.shape[:2]
            on = (m[int(max(0, face[1] - 0.1) * h):int((face[1] + 0.06) * h)] > 0.5).any(axis=0)
            near = np.flatnonzero(on[int(max(0, face[0] - 0.12) * w):int((face[0] + 0.12) * w)])
            if not len(near):
                continue
            x = y = int(max(0, face[0] - 0.12) * w) + int(near[len(near) // 2])
            while x > 0 and on[x - 1]:
                x -= 1
            while y < w - 1 and on[y + 1]:
                y += 1
            L.append(x / w), R.append(y / w)
    finally:
        r.close()
    if not L or not 0.2 < min(L) < max(R) < 0.8:  # a raised arm, or no head found
        return None
    return min(L) - 0.012, max(R) + 0.012


def in_the_way(c: Clip, ss: float, seconds: float, side: str) -> float:
    """How much of the place of a floating graphic hands and shoulders cover, 0..1, looked at in a few pictures."""
    W, H = SIZES["wide"]
    person, seen = Person(), []
    r = Reel(["-ss", f"{ss:.3f}", "-t", f"{seconds:.3f}", "-i", str(c.path), "-an", "-vf", f"fps=1.5,{assemble.framing(c, *SMALL, 1.0)}"], *SMALL)
    try:
        face = framed(c, W, H)
        d = (ASIDE - 1) * ((1 - face[0]) if side == "right" else -face[0])
        while (pic := r.peek()) is not None:
            r.next()
            person.rec, person.warm = [None] * 4, False
            m = person(pic)
            M = engine._matrix((ASIDE, -d, 0, 0), face, *SMALL, 1.0)
            m = cv2.warpAffine(m, M, SMALL)
            seen.append(float((m[int(0.12 * m.shape[0]):int(0.86 * m.shape[0]), int((0.64 if side == "right" else 0.05) * m.shape[1]):int((0.95 if side == "right" else 0.36) * m.shape[1])] > 0.5).mean()))
    finally:
        r.close()
    return max(seen, default=0.0)


WIPE = 8  # pictures on each side of the cut


@lru_cache(maxsize=4)
def _liquid(W: int, H: int, seed: int) -> np.ndarray:
    """How early the colour reaches each spot, 0..1: from one side to the other, with soft tongues that run ahead."""
    rng = np.random.default_rng(seed)
    w, h = W // 4, H // 4
    lumps = cv2.resize(rng.random((5, 7), np.float32), (w, h), interpolation=cv2.INTER_CUBIC) - 0.5 + 0.45 * (cv2.resize(rng.random((9, 13), np.float32), (w, h), interpolation=cv2.INTER_CUBIC) - 0.5)
    x = np.linspace(0, 1, w, dtype=np.float32)[None, :]
    f = (x if seed % 2 else 1 - x) * 0.62 + 0.42 * lumps
    f = (f - f.min()) / (f.max() - f.min())
    return cv2.resize(f, (W, H), interpolation=cv2.INTER_CUBIC)


def wipe(pic: np.ndarray, k: int, accent: str, seed: int) -> np.ndarray:
    """k: 0 to 2 * WIPE - 1. Two shades of the accent colour flow over the old picture and off the new one."""
    H, W = pic.shape[:2]
    f = _liquid(W, H, seed)
    out = pic
    for shade, late in ((0.5, 0.0), (0.0, 0.2)):
        go = np.clip((k + 0.5) / WIPE, 0, 2)
        edge = go * 1.25 - late if go < 1 else (go - 1) * 1.25 - (0.25 - late)
        a = np.clip((edge - f) * 60, 0, 1).astype(np.float32)
        if go >= 1:
            a = 1 - a
        out = mixed(np.full_like(pic, light(accent, shade)), np.ascontiguousarray(out), a)
    return out


# ---- the speaker in a small window while a graphic fills the picture ------------------------------------------------
LITTLE, TILE, ROUND, MARGIN, GROW = (960, 540), 240, 46, 48, 12


def _soft(x: float) -> float:
    x = min(1.0, max(0.0, x))
    return x * x * x * (x * (6 * x - 15) + 10)


def _corners(w: int, h: int, r: float) -> np.ndarray:
    """A sheet with round corners, smooth at the edge."""
    x = np.abs(np.arange(w, dtype=np.float32) + 0.5 - w / 2)[None, :] - (w / 2 - r)
    y = np.abs(np.arange(h, dtype=np.float32) + 0.5 - h / 2)[:, None] - (h / 2 - r)
    d = np.hypot(np.maximum(x, 0), np.maximum(y, 0)) + np.minimum(np.maximum(x, y), 0) - r
    return np.clip(0.5 - d, 0, 1)


def window(pic: np.ndarray, you: np.ndarray, face: tuple[float, float], small: float, there: float, near: float, accent: str) -> np.ndarray:
    """The speaker over a graphic. small: 0 fills the picture as before, 1 sits in the corner. there: how far it has appeared. near: how close the camera was."""
    H, W = pic.shape[:2]
    lw, lh = LITTLE
    fw, fh = lw / near, lh / near
    fx_, fy_ = (face[0] * lw) * (1 - 1 / near), (face[1] * lh) * (1 - 1 / near)
    side = 0.60 * lh
    tx, ty = min(max(face[0] * lw - side / 2, 0), lw - side), min(max(face[1] * lh - side * 0.46, 0), lh - side)
    mix = lambda a, b: a + (b - a) * small
    sx, sy, sw, sh = mix(fx_, tx), mix(fy_, ty), mix(fw, side), mix(fh, side)
    t = TILE * (0.86 + 0.14 * there)
    dx, dy, dw, dh = mix(0, W - MARGIN - TILE / 2 - t / 2), mix(0, H - MARGIN - TILE / 2 - t / 2), mix(W, t), mix(H, t)
    x0, y0, w, h = round(dx), round(dy), max(2, round(dw)), max(2, round(dh))
    M = np.float32([[w / sw, 0, -sx * w / sw], [0, h / sh, -sy * h / sh]])
    tile = cv2.warpAffine(you, M, (w, h), flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE)
    r = ROUND * min(1.0, small * 1.6)
    m = _corners(w, h, max(0.5, r)) if small > 0.01 else np.ones((h, w), np.float32)
    out = pic.copy()
    if small > 0.05:  # a soft shadow below it, and a fine line of light around it
        pad = 40
        q = cv2.GaussianBlur(cv2.copyMakeBorder(cv2.resize(m, (max(1, w // 4), max(1, h // 4)), interpolation=cv2.INTER_AREA), pad // 4, pad // 4, pad // 4, pad // 4, cv2.BORDER_CONSTANT), (0, 0), 4)
        q = cv2.resize(q, (w + 2 * pad, h + 2 * pad)) * 0.34 * small * there
        a, b, c, d = max(0, y0 - pad + 12), min(H, y0 + h + pad + 12), max(0, x0 - pad), min(W, x0 + w + pad)
        q = q[a - (y0 - pad + 12):b - (y0 - pad + 12), c - (x0 - pad):d - (x0 - pad)]
        out[a:b, c:d] = (out[a:b, c:d] * (1 - q[..., None])).astype(np.uint8)
        ring = m - _corners(w, h, max(0.5, r)) * (cv2.copyMakeBorder(_corners(w - 8, h - 8, max(0.5, r - 4)), 4, 4, 4, 4, cv2.BORDER_CONSTANT) if min(w, h) > 40 else 1)
        tile = mixed(np.full_like(tile, light(accent, 0.55)), tile, np.ascontiguousarray(ring * 0.85 * small).astype(np.float32))
    a, b, c, d = max(0, y0), min(H, y0 + h), max(0, x0), min(W, x0 + w)
    m = np.ascontiguousarray(m[a - y0:b - y0, c - x0:d - x0] * there).astype(np.float32)
    out[a:b, c:d] = mixed(np.ascontiguousarray(tile[a - y0:b - y0, c - x0:d - x0]), np.ascontiguousarray(out[a:b, c:d]), m)
    return out


def floor(pic: np.ndarray, face: float, near: float, up: float) -> np.ndarray:
    """The speaker was moved up: what is missing below is their own clothes, out of focus and running into the dark."""
    H, W = pic.shape[:2]
    y = round((face + (1 - face) * near - up) * H)
    if y >= H:
        return pic
    out = pic.copy()
    a = max(0, y - 60)
    c = out[a:]
    soft = cv2.resize(cv2.GaussianBlur(cv2.resize(c, (W // 8, max(2, (H - a) // 8)), interpolation=cv2.INTER_AREA), (0, 0), 7), (W, H - a), interpolation=cv2.INTER_LINEAR)
    k = np.clip((np.arange(a, H, dtype=np.float32) - a) / max(1, y - a), 0, 1)[:, None]
    dark = 1 - 0.75 * np.clip((np.arange(a, H, dtype=np.float32) - a) / (H - a), 0, 1)[:, None] ** 0.8
    m = np.ascontiguousarray(np.broadcast_to(k, (H - a, W)))
    d = np.broadcast_to(dark[..., None], c.shape)
    out[a:] = (mixed(soft, np.ascontiguousarray(c), m) * d).astype(np.uint8)
    return out


def faded(w: int, part: float = 0.11) -> np.ndarray:
    """1 in the middle, softly 0 at both ends."""
    x = np.arange(w, dtype=np.float32) / max(1, w - 1)
    k = np.clip(np.minimum(x, 1 - x) / part, 0, 1)
    return k * k * (3 - 2 * k)


def staged(pic: np.ndarray, A: np.ndarray, top: np.ndarray, edge: float) -> np.ndarray:
    """The speaker in front of black, and above them a film that fades into it."""
    H, W = pic.shape[:2]
    g = np.full_like(pic, 8)
    e = round(edge * H)
    h = min(top.shape[0], e + round(0.03 * H))
    k = np.clip((h - np.arange(h, dtype=np.float32)) / (0.09 * H), 0, 1)[:, None, None]
    g[:h] = (top[:h] * k + g[:h] * (1 - k)).astype(np.uint8)
    return mixed(np.ascontiguousarray(pic), g, A)


def _draw(s: dict, shape: str, out: Path, cut_out: bool, tell) -> None:
    W, H = SIZES[shape]
    n, big = s["n"], s["ss_"]
    w, h = (int(W * big) // 2 * 2, int(H * big) // 2 * 2)
    cv = SimpleNamespace(w=W, h=H, xx=_canvas(W, H).xx, yy=_canvas(W, H).yy)
    rng = np.random.default_rng(1)
    jumps = [k[0] for k in s["keys"][1:] if not k[3]]

    def cam(u: float) -> tuple[float, float, float, float]:
        f = int(np.floor(u + 0.5))  # the picture this moment belongs to: a hard cut must not smear into the picture before or after it
        if f in jumps:
            u = max(u, f)
        elif f + 1 in jumps:
            u = min(u, f + 0.49)
        q = camera(s["keys"], n, s["tin"], s["tout"], u)
        return (q[0], q[1], q[2] - s.get("up", 0.0), q[3])
    need = [(o["from"], o["from"] + o["n"]) for o in s["over"] if not o.get("front")] + [(q["a"], q["b"]) for q in s["behind"]] + [(f, f + 8) for f in s["flash"]] + ([(0, n)] if s.get("stage") else [])
    films: list[Reel] = []
    enc = None
    person: Person | None = None
    try:
        raw = Reel(_reading(s, n), w, h)
        films.append(raw)
        if raw.peek() is None:  # the graphics card cannot read this kind of film: the processor can
            raw.close()
            raw = films[0] = Reel([*s["src"], "-an", "-vf", f"fps={FPS},{s['chain']}", "-frames:v", str(n)], w, h)
        over = []
        for o in s["over"]:
            r = Reel([*(["-ss", f"{-o['from'] / FPS:.4f}"] if o["from"] < 0 else []), "-i", o["file"]], W, H, 4)
            films.append(r)
            over.append((o, r))
        ground = None
        if s.get("stage"):
            t = s["stage"]
            v = next(x for x in ffmpeg.ffprobe_json(Path(t["top"]))["streams"] if x.get("codec_type") == "video")
            ground = Reel(["-ss", f"{t['from'] / FPS:.4f}", "-i", t["top"]], int(v["width"]), int(v["height"]))
            films.append(ground)
        yous = []
        for q in s.get("you", []):
            films.append(Reel(_reading(q, q["n"]), *LITTLE))
            yous.append((q, films[-1]))
        enc = subprocess.Popen([ffmpeg.require("ffmpeg"), "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-", "-vf", "scale=out_color_matrix=bt709:out_range=tv", *assemble.codec(), "-g", "30",
                                *COLOUR, "-video_track_timescale", "30000", "-f", "mp4", str(out)], stdin=subprocess.PIPE, stderr=subprocess.PIPE, creationflags=ffmpeg._CREATE_NO_WINDOW)
        for i in range(n):
            r = raw.next()
            if r is None:
                raise ReelForgeError("A piece of the recording could not be read.", "Play the clip once to see whether it is damaged.")
            pic = engine.shoot(r, i, s["at"], W, H, big, cam)
            if pic.shape[:2] != (H, W):
                pic = cv2.resize(pic, (W, H))
            A = None
            if cut_out and any(a <= i < b for a, b in need):
                person = person or Person()
                m = person(r)
                k = m.shape[1] / w
                if ground:  # where the recording ends beside them, the shoulders run into the dark instead of being cut off
                    m = m * faded(m.shape[1])[None, :]
                M = engine._matrix(cam(i), s["at"], W, H, big)
                M[:, :2] /= k
                A = cv2.warpAffine(m, M, (W, H), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT if ground else cv2.BORDER_REFLECT_101)
            if s.get("up", 0) > 0 and not ground:
                pic = floor(pic, s["at"][1], cam(i)[0], s["up"])
            if ground is not None:
                t = ground.next()
                pic = staged(pic, A, t, s["stage"]["edge"]) if t is not None and A is not None else pic
            f0 = next((f for f in s["flash"] if f <= i < f + 8), None)
            if A is not None and f0 is not None:
                pic = engine.person("pflash", pic, A, i - f0, 8, [], [])
            me, back = pic, pic
            front = []
            for o, film in over:
                if o["from"] <= i < o["from"] + o["n"]:
                    top = film.next()
                    if top is not None and o.get("to"):
                        top = moved(top, o["to"])
                    if top is not None and o.get("front"):
                        front.append((top, o))
                    elif top is not None:
                        back = _lay(back, top)
            if any(q["a"] <= i < q["b"] for q in s["behind"]):
                back = back.copy() if back is me else back
                q = [q for q in s["behind"] if q.get("dim")]
                if q:  # the room goes darker, the speaker does not
                    a, b = min(x["a"] for x in q), max(x["b"] for x in q)
                    back = cv2.convertScaleAbs(back, alpha=1 - max(x["dim"] for x in q) * _soft(min((i - a + 1) / 7, (b - i) / 5)))
                write(back, s["behind"], i)
            if back is not me:
                if A is not None:
                    pic = mixed(np.ascontiguousarray(me), back, A)
                else:
                    pic = back
            for top, o in front:
                pic = _lay(readable(pic, top, o), top)
            if any(q["a"] <= i < q["b"] for q in s["words"]):
                pic = pic if pic.flags.writeable and pic is not me else pic.copy()
                write(pic, s["words"], i)
            me = next((x for x in yous if x[0]["from"] <= i < x[0]["from"] + x[0]["n"]), None)
            you = me[1].next() if me else None
            if you is not None:
                went = _soft((i + 1) / GROW) if s["open"] else 1.0
                back_ = _soft((n - i) / GROW) if s["close"] else 1.0
                there = 1.0 if s["open"] else _soft((i - 5) / 9)
                pic = window(pic, you, me[0]["face"], min(went, back_), there, s["open"] if went < back_ else s["close"] or 1.0, s["accent"])
            if s["tin"] == "wipe" and i < WIPE:
                pic = wipe(pic, WIPE + i, s["cin"], s["a"] % 97)
            if s["tout"] == "wipe" and i >= n - WIPE:
                pic = wipe(pic, i - (n - WIPE), s["cout"], (s["a"] + n) % 97)
            if s["tin"] in ("flash", "burn") and i < 8:
                pic = engine.boundary(pic, s["tin"], i, True, cv, rng)
            if s["tout"] in ("flash", "burn") and i >= n - 8:
                pic = engine.boundary(pic, s["tout"], n - 1 - i, False, cv, rng)
            enc.stdin.write(pic.data if pic.flags.c_contiguous else pic.tobytes())  # type: ignore[union-attr]
            if i % 10 == 0:
                tell(i)
        enc.stdin.close()  # type: ignore[union-attr]
        err = enc.stderr.read().decode("utf-8", "replace")  # type: ignore[union-attr]
        if enc.wait(120):
            raise ReelForgeError("Drawing the film did not work.", err.strip()[-300:])
    finally:
        for r in films:
            r.close()
        if enc and enc.poll() is None:
            enc.kill()
            enc.wait()


def draw(segments: list[dict], shape: str, folder: Path, tell=lambda k: None) -> list[Path]:
    """Every segment as a film of its own, in order. One that is there already is not drawn again."""
    folder.mkdir(parents=True, exist_ok=True)
    cut_out = can_cut_out()
    total, done, out = sum(s["n"] for s in segments), 0, []
    doing.say("Drawing the film: camera, words, transitions and floating graphics", f"{len(segments)} pieces", by="This app")
    for i, s in enumerate(segments):
        name = hashlib.sha1(json.dumps([VERSION, s, shape, cut_out, assemble.codec(), [Path(f).stat().st_mtime for f in [s["src"][-1], *(o["file"] for o in s["over"]), *(q["src"][-1] for q in s.get("you", []))]]], sort_keys=True, default=str).encode()).hexdigest()[:16]
        f = folder / f"{name}.mp4"

        def on(k: int, i=i, done=done) -> None:
            doing.now(f"piece {i + 1} of {len(segments)}, {(done + k) / FPS:.0f} of {total / FPS:.0f} seconds", done + k, total)
            tell((done + k) / total)
        if not f.is_file():
            half = f.with_suffix(".part")
            _draw(s, shape, half, cut_out, on)
            half.replace(f)
        done += s["n"]
        on(0, done=done)
        out.append(f)
    let_go()
    tidy(folder, out)
    return out


ROOM = 1_500_000_000  # bytes of drawn parts that are kept for each shape of a video


def tidy(folder: Path, used: list[Path], room: int = ROOM) -> None:
    """Every change leaves the parts it replaced. The latest are kept, so taking a change back is quick; the oldest go."""
    now = time.time()
    for f in used:
        os.utime(f, (now, f.stat().st_mtime))  # when it was last used; when it was drawn stays
    left = room - sum(f.stat().st_size for f in set(used))
    for f in sorted(set(folder.glob("*.mp4")) - set(used), key=lambda f: f.stat().st_atime, reverse=True):
        left -= f.stat().st_size
        if left < 0:
            try:
                f.unlink()
            except OSError:
                log.info("%s is in use and stays", f.name)


def join(films: list[Path], sound: Path, out: Path) -> None:
    """The segments one after the other with the sound. Nothing is drawn or written a second time."""
    doing.say("Joining picture and sound into the finished video", by="FFmpeg")
    lst = out.with_name("films.txt")
    lst.write_text("".join("file '" + p.resolve().as_posix().replace("'", "'\\''") + "'\n" for p in films), encoding="utf-8")
    half = out.with_name(out.stem + ".part.mp4")
    assemble._run(["-v", "error", "-f", "concat", "-safe", "0", "-i", str(lst), "-i", str(sound), "-map", "0:v", "-map", "1:a", "-c:v", "copy", "-c:a", "aac", "-b:a", "256k", "-movflags", "+faststart", "-shortest", str(half)], "Writing the video", 1800)
    half.replace(out)


# ---- which words matter ---------------------------------------------------------------------------------------------
KEYS = """You are the caption designer of the best short videos. You get the subtitle lines of a video, numbered. In about two of five lines ONE word (or two that belong together) is written much larger, because it carries the meaning: a number, a name, the surprising word, the result, the opposite of what people think. Never a small word such as "the", "and", "is", "hai", "ko", never a word only because it is long.
power: 1 for an important word, 2 for the word a whole sentence is about, 3 only for the few strongest moments of the whole video (a claim, a surprise, a promise); there it must be two words next to each other that say it all, like "NO INTERNET" or "60 LINES".
feel: what the word says, it decides what the letters are made of. win (better, free, done, best), money (price, cost, pay), warning (danger, mistake, slow, lost, not allowed), calm (private, safe, easy, offline), tech (a tool, a model, code, a machine), plain (anything else)."""
SMALL_WORDS = set("a an the of to in on is are was be and or but so for with no i we you it this that my your its at as by from hai hain ko ka ki ke se me mein ye wo aur par pe ho hota hoti kar karta karke jo jisse jisme isliye kyunki bhi nahi raha rahi tha thi just very can want need do did not don't what when how why there here if then than like make get use have has had about will would should".split())


def moments(K: list[dict], L: list[tuple[float, float, list[Said]]], busy: list[tuple[float, float]], shape: str) -> tuple[dict[str, int], list[tuple[Said, Said, float, float]], list[tuple[float, float, int]], list[float]]:
    """What is made of the chosen words: (size of each, pairs that stand beside the head, pushes of the camera, flashes on the person).
    Strong things keep their distance from each other: what happens all the time is noticed by nobody."""
    where = {w.id: (w, a, b) for a, b, q in L for w in q}
    sizes: dict[str, int] = {}
    pairs, push, flash = [], [], []
    free = lambda a, b, room=0.3: not any(a < y + room and b > x - room for x, y in busy)
    for k in sorted(K, key=lambda k: -k["power"]):
        T = [where[i] for i in k["ids"] if i in where]
        if not T:
            continue
        (w, a, b), last = T[0], T[-1]
        end = max(last[2], w.a + 1.5)
        if k["power"] == 3 and shape == "wide" and len(T) == 2 and T[1][0].a - w.a < 1.6 and free(w.a, end) and all(abs(w.a - p[2]) > 9 for p in pairs):
            pairs.append((w, T[1][0], w.a, end))
            if all(abs(w.a - f) > 12 for f in flash):
                flash.append(w.a)
            continue  # it stands large in the picture already: the line below stays calm
        for q in T:
            sizes[q[0].id] = min(2, k["power"])
        if k["power"] >= 2 and free(w.a, last[2], -0.1) and all(abs(w.a - p[0]) > 5 for p in push):
            push.append((w.a, max(last[2], w.a + 0.9), k["power"]))
            if all(abs(w.a - f) > 9 for f in flash) and len(flash) < 1 + len(push) // 2:  # every second strong word also lights the speaker up
                flash.append(w.a)
    return sizes, sorted(pairs, key=lambda p: p[2]), sorted(push), sorted(flash)


def heard_in(segments: list[dict], pairs: list, aside: list) -> list[tuple[float, str]]:
    """(second, sound) for everything that moves."""
    out = [(s["a"] / FPS, "whoosh" if s["tin"] in MOVES or s["tin"] == "wipe" else "hit") for s in segments if s["tin"]]
    out += [(s["a"] / FPS, "air") for s in segments if s.get("open")] + [((s["a"] + s["n"] - GROW) / FPS, "air") for s in segments if s.get("close")]
    out += [(p[2], "hit") for p in pairs] + [(a, "air") for a, *_ in aside]
    keep: list[tuple[float, str]] = []
    for t, k in sorted(out):
        if not keep or t - keep[-1][0] > 0.5:
            keep.append((t, k))
    return keep


def rules(L: list[list[Said]]) -> list[dict]:
    """Without the AI: numbers and names."""
    out = []
    for q in L:
        best = [w for w in q if re.search(r"\d", w.text)] or [w for w in q[1:] if w.text[:1].isupper() and w.text.lower().strip(".,!?") not in SMALL_WORDS and len(w.text) > 2]
        if best:
            out.append({"ids": [best[0].id], "power": 1})
    return out


def choose_keys(b, L: list[list[Said]], story: str = "", more: str = "") -> list[dict]:
    """[{ids, power}]: the words the captions make large."""
    if b is None:
        return rules(L)
    flat = lambda t: re.sub(r"[^\w']", "", t).lower()
    out: list[dict] = []
    for at in range(0, len(L), 40):
        part = L[at:at + 40]
        doing.say("Choosing the words that become large in the subtitles", f"lines {at + 1} to {at + len(part)} of {len(L)}")
        form = {"type": "object", "additionalProperties": False, "required": ["keys"], "properties": {"keys": {"type": "array", "maxItems": len(part), "items": {
            "type": "object", "additionalProperties": False, "required": ["line", "words", "power", "feel"], "properties": {
                "line": {"type": "integer", "minimum": at + 1, "maximum": at + len(part)}, "words": {"type": "string", "maxLength": 40}, "power": {"type": "integer", "minimum": 1, "maximum": 3}, "feel": {"enum": captions.FEELS}}}}}}
        try:
            got = b.ask(KEYS + more, (f"THE VIDEO: {story}\n" if story else "") + "\n".join(f"{at + i + 1}. {' '.join(w.text for w in q)}" for i, q in enumerate(part)), schema=form, heat=0.3, most=1400)["keys"]
        except (ValueError, KeyError, OSError) as e:
            log.warning("the AI could not choose the big words (%s); using rules", e)
            out += rules(part)
            continue
        seen: set[int] = set()
        for k in got:
            q, want = L[k["line"] - 1], [x for x in map(flat, k["words"].split()) if x][:2]
            i = next((i for i in range(len(q)) if [flat(w.text) for w in q[i:i + len(want)]] == want), None) if want else None
            if i is None or k["line"] in seen or all(x in SMALL_WORDS for x in want):
                continue
            seen.add(k["line"])
            out.append({"ids": [w.id for w in q[i:i + len(want)]], "power": k["power"], "feel": k.get("feel", "plain")})
    return thin(out, len(L))


def thin(K: list[dict], lines: int, share: float = 0.5) -> list[dict]:
    """When everything is large nothing is: at most this share of the lines, the strongest first."""
    keep = sorted(range(len(K)), key=lambda i: (-K[i]["power"], i))[:max(1, round(lines * share))]
    return [K[i] for i in sorted(keep)]
