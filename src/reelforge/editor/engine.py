"""Editing engine, second version: pro zooms, transitions between clips, mask effects and pro text.

Same edit files as engine.py, plus, per shot:
  curve [log scale per frame] the zoom measured in the reference; wins over zoom
  zoom  ("in" | "out", amount) eased: fast on the cut, gliding to a stop. Default: a 3% push.
  steady True: take the hand shake out of the clip
  at    (x, y) 0..1 what the zoom aims at (the face)
  tr    how this shot arrives: hand (see hand.py), flash, neg, zoomin, zoomout, whipl, whipr, whipu, whipd, spin, glitch, burn, blink, mask
  fx    [(kind, first frame, last frame, *args)] sil, cutw, bw, sticker, neon, pop, trail, depth
Per word: style pro (default) | chrome | solid | invert; an: letters (default) | blur | soft | stamp | slide | none
"""
from __future__ import annotations

import argparse
import json
import logging
from pathlib import Path

import cv2
import numpy as np

from PIL import Image, ImageDraw, ImageFont

from . import base as e1
from . import hand, overlay
from .base import FONTS, Canvas, close, decode, draft, encoder, flash, grade, load, matte, smooth  # noqa: F401

log = logging.getLogger("edit")
SS = 1.2  # shots are decoded larger than the canvas, so a zoom stays sharp
MOVES = {"zoomin", "zoomout", "whipl", "whipr", "whipu", "whipd", "spin"}


# ------------------------------------------------------------------ camera

def camera(u, N, zoom, fps, tin, tout, curve=None):
    """(scale, x shift, y shift, rotation) at time u (frames) of a shot of N frames. The scale never goes below 1:
    that would show mirrored edges."""
    if curve is not None and len(curve):
        c = np.asarray(curve, np.float32)
        s = float(np.exp(np.interp(u, np.arange(len(c)), c - c.min())))
    else:
        kind, amt = zoom
        g = float(np.exp(-max(0.0, u) / (.17 * fps)))
        s = 1 + amt * (1 - g) if kind == "in" else 1 + amt * g
    x = y = r = 0.0
    K = min(5 if fps < 27 else 6, max(2, N // 2))
    qi, qo = max(0.0, 1 - u / K) ** 3, max(0.0, (u - (N - 1 - K)) / K) ** 3
    # zoom transitions keep one direction through the cut
    if tin == "zoomin":
        s *= 1 + .06 * (1 - qi)
    elif tin == "zoomout":
        s *= 1 + .22 * qi
    if tout == "zoomin":
        s *= 1 + .22 * qo
    elif tout == "zoomout":
        s *= 1 + .06 * (1 - qo)
    for q, t, sign in ((qi, tin, 1), (qo, tout, -1)):
        if q <= 0 or t not in MOVES:
            continue
        if t == "spin":
            r += sign * 24 * q
            s *= 1 + .45 * q
        else:
            x += {"whipl": sign, "whipr": -sign}.get(t, 0) * .75 * q
            y += {"whipu": sign, "whipd": -sign}.get(t, 0) * .75 * q
    return s, x, y, r


def ramp_speeds(n, hit):
    """Speed (source frames per frame) for a shot of n frames that rushes in and lands in slow motion on frame hit, then
    comes back to normal."""
    u = np.arange(n, dtype=np.float32)
    into = np.clip((hit - u) / 8, 0, 1)  # 1 well before the hit, 0 at it
    out = np.clip((u - hit - 6) / 10, 0, 1)  # back to normal after it
    slow = .32
    v = slow + (2.0 - slow) * smooth(into) ** .7
    return np.where(u > hit, slow + (1 - slow) * smooth(out), v)


def dimmed(s: dict, i: int, N: int) -> float:
    """How bright frame i of a shot is that comes out of black or goes into it."""
    into, out = s.get("dim") or ((), ())
    k = i - (N - len(out))
    return (into[i] if i < len(into) else 1.0) * (out[k] if k >= 0 else 1.0)


def paced(get, s: dict, N: int, fps: float) -> np.ndarray:
    """The shot with its own pace: s["pace"] has the moment of the clip for every frame, in seconds after its start."""
    p = np.asarray(s["pace"], np.float64)
    pos = np.maximum.accumulate(np.interp(np.linspace(0, len(p) - 1, N), np.arange(len(p)), p)) * fps
    out = []
    for k in range(0, N, 60):  # in pieces: a fast shot needs many more pictures than it shows
        q = pos[k:k + 60]
        first, need = int(q[0]), int(np.ceil(q[-1])) - int(q[0]) + 1
        for less in range(4):  # the last pictures of a clip are sometimes missing
            try:
                raw = get(s, s["t"] + first / fps, need - less)
                break
            except RuntimeError:
                if less == 3 or need - less < 2:
                    raise
        out.extend(retime(raw, at=np.minimum(q - first, len(raw) - 1)))
    return np.stack(out)


def retime(raw, speeds=(), at=None):
    """Frames at the given speeds, or at the given places. Between two filmed frames a new one is made from the motion, so slow motion is smooth."""
    pos = np.concatenate([[0.0], np.cumsum(speeds[:-1])]) if at is None else at
    pos = np.clip(pos, 0, len(raw) - 1.001)
    dis = None
    out = []
    for x in pos:
        i, a = int(x), float(x - int(x))
        if a < .12 or i + 1 >= len(raw):
            out.append(raw[i])
            continue
        if a > .88:
            out.append(raw[i + 1])
            continue
        if dis is None:
            dis = cv2.DISOpticalFlow_create(cv2.DISOPTICAL_FLOW_PRESET_FAST)
        A, B = raw[i], raw[i + 1]
        k = 2 if A.shape[1] > 900 else 1
        ga, gb = (cv2.cvtColor(cv2.resize(q, (q.shape[1] // k, q.shape[0] // k)), cv2.COLOR_BGR2GRAY) for q in (A, B))
        f = cv2.resize(dis.calc(ga, gb, None), (A.shape[1], A.shape[0])) * k
        h, w = A.shape[:2]
        yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
        wa = cv2.remap(A, xx - f[..., 0] * a, yy - f[..., 1] * a, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
        fb = cv2.resize(dis.calc(gb, ga, None), (w, h)) * k
        wb = cv2.remap(B, xx - fb[..., 0] * (1 - a), yy - fb[..., 1] * (1 - a), cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
        out.append(cv2.addWeighted(wa, 1 - a, wb, a, 0))
    return np.stack(out)


def punch(cam, u, beats, amount, fps):
    """A quick push in on each beat (frames of the shot), easing back out: the cut feels the music."""
    s, x, y, r = cam
    k = sum(float(np.exp(-(u - b) / (.12 * fps))) for b in beats if u >= b) if beats else 0.0
    return s * (1 + amount * min(1.0, k)), x, y, r


def steady(raw, fps):
    """Frames with the hand shake removed: the path is smoothed, what is left is undone (a little larger, so no edges)."""
    n, h, w = raw.shape[:3]
    if n < 8:
        return raw
    k = 320 / w
    g = [cv2.resize(cv2.cvtColor(f, cv2.COLOR_BGR2GRAY), (320, int(h * k)), interpolation=cv2.INTER_AREA) for f in raw]
    path = np.zeros((n, 3))
    for i in range(1, n):
        p = cv2.goodFeaturesToTrack(g[i - 1], 200, .01, 6)
        d = np.zeros(3)
        if p is not None and len(p) >= 20:
            q, st, _ = cv2.calcOpticalFlowPyrLK(g[i - 1], g[i], p, None)
            ok = st[:, 0] == 1
            M, inl = cv2.estimateAffinePartial2D(p[ok], q[ok], ransacReprojThreshold=1.5) if ok.sum() > 15 else (None, None)
            if M is not None and inl.mean() > .4:
                c = M @ np.array([160, h * k / 2, 1])
                d = np.array([(c[0] - 160) / k, (c[1] - h * k / 2) / k, np.arctan2(M[1, 0], M[0, 0])])
        path[i] = path[i - 1] + d
    sg = .3 * fps
    R = int(3 * sg)
    ker = np.exp(-.5 * (np.arange(-R, R + 1) / sg) ** 2)
    ker /= ker.sum()
    # mirrored through the end points, so the first and last frames are not pulled
    ext = np.concatenate([2 * path[0] - path[np.clip(np.arange(R, 0, -1), 0, n - 1)], path,
                          2 * path[-1] - path[np.clip(n - 1 - np.arange(1, R + 1), 0, n - 1)]])
    fix = np.stack([np.convolve(ext[:, j], ker, "valid") for j in range(3)], 1) - path
    if np.abs(fix[:, :2]).mean() < .0012 * w:
        return raw
    m = .022 * w
    fix[:, :2] = np.clip(fix[:, :2], -m, m)
    fix[:, 2] = np.clip(fix[:, 2], -.012, .012)
    out = np.empty_like(raw)
    for i in range(n):
        M = cv2.getRotationMatrix2D((w / 2, h / 2), -np.degrees(fix[i, 2]), 1.06)
        M[:, 2] += fix[i, :2]
        out[i] = cv2.warpAffine(raw[i], M, (w, h), flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_REFLECT_101)
    return out


def _matrix(cam, at, w, h, ss):
    s, x, y, r = cam
    cx, cy = at[0] * w, at[1] * h
    M = cv2.getRotationMatrix2D((cx, cy), r, s)
    M[0, 2] += x * w
    M[1, 2] += y * h
    M[:, :2] /= ss
    return M


def shoot(raw, u, at, w, h, ss, cam):
    """One frame through the camera, with real motion blur when it moves fast."""
    a, b = cam(u - .35), cam(u + .35)
    pts = np.float32([[0, 0, 1], [w * ss, 0, 1], [0, h * ss, 1], [w * ss, h * ss, 1]]).T
    d = np.abs(_matrix(a, at, w, h, ss) @ pts - _matrix(b, at, w, h, ss) @ pts).max()
    n = int(np.clip(d / 9, 1, 41))
    if n < 2:
        return cv2.warpAffine(raw, _matrix(cam(u), at, w, h, ss), (w, h), flags=cv2.INTER_CUBIC,
                              borderMode=cv2.BORDER_REFLECT_101)
    acc = np.zeros((h, w, 3), np.float32)
    for k in np.linspace(-.35, .35, n):
        acc += cv2.warpAffine(raw, _matrix(cam(u + k), at, w, h, ss), (w, h), flags=cv2.INTER_LINEAR,
                              borderMode=cv2.BORDER_REFLECT_101)
    return (acc / n + .5).astype(np.uint8)


# ------------------------------------------------------------------ between clips

def boundary(g, kind, k, first, cv, rng):
    """Effect on a graded frame. first: frame k of the new clip (0, 1, ...), else k frames before the cut (0 = last)."""
    f = g.astype(np.float32) / 255
    if kind == "flash":
        lev = ((.82, .42, .16) if first else (.55, .18))
        if k < len(lev):
            v = lev[k]
            bloom = cv2.resize(cv2.GaussianBlur(cv2.resize(f, (cv.w // 4, cv.h // 4)), (0, 0), 10), (cv.w, cv.h))
            f = f * (1 + 1.5 * v) + bloom * 1.1 * v + (.34 if first else .10) * v
    elif kind == "neg" and k < 2:
        n = 1 - f
        lum = n.mean(2, keepdims=True)
        f = np.clip((lum + (n - lum) * 1.25) * 1.05, 0, 1)
    elif kind == "glitch" and k < (4 if first else 3):
        p = (4 - k) / 4
        s = int(26 * p * cv.w / 1920) + 2
        f = np.dstack([np.roll(f[..., 0], s, 1), f[..., 1], np.roll(f[..., 2], -s, 1)])
        for _ in range(int(9 * p)):
            y, h = int(rng.integers(0, cv.h - 20)), int(rng.integers(8, max(9, cv.h // 10)))
            f[y:y + h] = np.roll(f[y:y + h], int(rng.integers(-90, 90) * p), 1)
    elif kind == "burn" and k < (7 if first else 6):
        v = (1 - k / (7 if first else 6)) ** 1.3
        pos = .25 + .5 * (1 - v if first else v)
        lk = np.exp(-(((cv.xx / cv.w - pos) / .42) ** 2 + ((cv.yy / cv.h - .35) / .8) ** 2))[..., None]
        leak = lk * np.array([.12, .42, .85], np.float32) * .8 * v + lk ** 4 * .5 * v
        f = 1 - (1 - np.clip(f, 0, 1)) * (1 - np.clip(leak, 0, 1))
    elif kind == "blink" and k < 4:
        o = (k + .15) / 4
        lid = np.abs(cv.yy / cv.h - .5) / (.02 + .62 * o * np.sqrt(np.clip(1 - ((cv.xx / cv.w - .5) / .8) ** 2, .05, 1)))
        f = f * np.clip((1.15 - lid) / .3, 0, 1)[..., None]
    return (np.clip(f, 0, 1) * 255 + .5).astype(np.uint8)


# ------------------------------------------------------------------ the person, masked

def _fill(g, a):
    """The picture with the person smeared away (only seen as a thin edge)."""
    small = cv2.resize(g, (g.shape[1] // 4, g.shape[0] // 4), interpolation=cv2.INTER_AREA).astype(np.float32)
    w = 1 - cv2.dilate(cv2.resize(a, small.shape[1::-1], interpolation=cv2.INTER_AREA), np.ones((9, 9)))
    num, den = small * w[..., None], w.copy()
    out = np.zeros_like(small)
    done = np.zeros_like(w)
    for s in (2, 6, 18, 50):
        d = cv2.GaussianBlur(den, (0, 0), s)
        c = cv2.GaussianBlur(num, (0, 0), s) / np.maximum(d, 1e-4)[..., None]
        t = np.clip(d * 6, 0, 1) * (1 - done)
        out += c * t[..., None]
        done += t
    out = cv2.resize(out / np.maximum(done, 1e-3)[..., None], g.shape[1::-1])
    m = cv2.GaussianBlur(cv2.dilate(a, np.ones((13, 13))), (0, 0), 4)[..., None]
    return (g * (1 - m) + out * m).astype(np.uint8)


def lift(x, amt):
    """Brighter by amt (0 = as is), as a camera would expose it: the darks open up, the brights roll off and keep their
    detail. Never a flat white."""
    g = 1 + amt
    x = np.clip(x, 0, 1)
    return x * g / (1 + (g - 1) * x)


def person(kind, g, a, i, n, args, hist):
    """Effects that need the mask. i of n: where in the effect. hist: earlier (frame, mask) pairs."""
    if kind in ("sil", "bw", "neg", "cutw"):
        return flash(kind, g, a)
    A = a[..., None]
    if kind == "pflash":  # a strobe on the person only: bright, off, bright, then dying away. Never a flat white shape
        k = (1.0, 0.0, .8, .15, .45, .2, .1, 0)[min(i, 7)]
        if k == 0:
            return g
        core = np.clip((a - .4) * 2.5, 0, 1)
        halo = cv2.resize(cv2.GaussianBlur(cv2.resize(core, (g.shape[1] // 4, g.shape[0] // 4)), (0, 0), 7), g.shape[1::-1])
        x = g.astype(np.float32) / 255
        lit = lift(x, 5 * k)
        lit = lit + .35 * (smooth(lit) - lit)  # crisp, like a flash at close range
        f = x * (1 - .3 * k) * (1 - core[..., None]) + lit * core[..., None] + (halo * (1 - core) * .3 * k)[..., None]
        return (np.clip(f, 0, 1) * 255 + .5).astype(np.uint8)
    if kind == "light":  # the person lit up for a moment, fading
        k = float(np.exp(-i / 3.0))
        x = g.astype(np.float32) / 255
        return (np.clip(x * (1 - .12 * k * (1 - A)) + (lift(x, 2.2 * k) - x) * A, 0, 1) * 255 + .5).astype(np.uint8)
    if kind == "spot":  # the room falls back into shadow and softens; the person stays as lit as they were
        e = smooth(min(1.0, (i + 1) / 4, max(0.0, (n - i) / 5)))
        x = g.astype(np.float32)
        bg = cv2.GaussianBlur(x, (0, 0), 1 + 5 * e) * (1 - .5 * e)
        y = bg.mean(2, keepdims=True)
        bg = y + (bg - y) * (1 - .25 * e)  # a little less colour behind, never grey
        return np.clip(x * A + bg * (1 - A), 0, 255).astype(np.uint8)
    if kind == "sticker":  # black and white cut-out, white outline, flat colour behind
        col = np.array((args[0] if args else (.80, .05, .08))[::-1], np.float32) * 255
        y = cv2.cvtColor(g, cv2.COLOR_BGR2GRAY).astype(np.float32)
        bg = col * (.35 + .9 * cv2.GaussianBlur(y, (0, 0), 2)[..., None] / 255)
        hard = np.clip((a - .35) * 4, 0, 1)
        k = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (17, 17))
        ring = cv2.GaussianBlur(cv2.dilate(hard, k), (0, 0), 1)[..., None]
        drop = cv2.GaussianBlur(np.roll(ring[..., 0], (14, 10), (0, 1)), (0, 0), 14)[..., None]
        yy = np.clip((y / 255) ** .8 * 1.25, 0, 1)[..., None] * 255
        out = bg * (1 - .55 * drop)
        out = out * (1 - ring) + 245 * ring
        h = hard[..., None]
        return np.clip(out * (1 - h) + yy * h, 0, 255).astype(np.uint8)
    if kind == "neon":
        col = np.array((args[0] if args else (.2, .7, 1))[::-1], np.float32)
        e = np.clip(cv2.dilate(a, np.ones((7, 7))) - cv2.erode(a, np.ones((3, 3))), 0, 1)
        p = .75 + .25 * np.sin(i * 1.1)
        glow = e * .9 + cv2.GaussianBlur(e, (0, 0), 9) * 1.5 + cv2.GaussianBlur(e, (0, 0), 34) * 1.3
        f = g.astype(np.float32) / 255 * (.72 + .28 * A)
        return (np.clip(f + glow[..., None] * col * p * min(1, (i + 1) / 3, (n - i) / 3), 0, 1) * 255).astype(np.uint8)
    if kind == "pop":  # only the person keeps colour
        y = cv2.cvtColor(g, cv2.COLOR_BGR2GRAY)[..., None].astype(np.float32) * .8
        e = min(1, (i + 1) / 4)
        return (g * (A + (1 - A) * (1 - e)) + y * (1 - A) * e).astype(np.uint8)
    if kind == "trail":
        col = np.array((args[0] if args else (.25, .55, 1))[::-1], np.float32)
        out = g.astype(np.float32)
        for j, st in ((9, .28), (6, .42), (3, .6)):
            if len(hist) > j:
                pf, pa = hist[-1 - j]
                sh = cv2.warpAffine(pa, cv2.getRotationMatrix2D((g.shape[1] / 2, g.shape[0] / 2), 0, 1 + j * .012), g.shape[1::-1])
                gh = cv2.cvtColor(pf, cv2.COLOR_BGR2GRAY)[..., None] * col * 1.6 + 40 * col
                m = (sh * st)[..., None] * (1 - A)
                out = out * (1 - m) + gh * m
        return np.clip(out, 0, 255).astype(np.uint8)
    if kind == "depth":  # the background falls away while the person stays: the "3D" zoom
        e = (1 - np.exp(-i / 7)) * min(1.0, max(0.0, (n - i) / 6))
        s = 1 + (args[0] if args else .16) * e
        h, w = g.shape[:2]
        ys, xs = np.nonzero(a > .5)
        c = (float(xs.mean()), float(ys.mean())) if len(xs) else (w / 2, h / 2)
        M = cv2.getRotationMatrix2D(c, 0, s)
        bg = cv2.GaussianBlur(cv2.warpAffine(_fill(g, a), M, (w, h), borderMode=cv2.BORDER_REFLECT_101), (0, 0), .4 + 4 * e)
        return (bg * (1 - A) + g * A).astype(np.uint8)
    raise ValueError(kind)


# ------------------------------------------------------------------ text

def glyphs(d, w, h):
    """[(mask, x0, y0)] one per letter (a script word is one piece)."""
    f = ImageFont.truetype(str(FONTS / (d["font"] + ".ttf")), d["size"])
    out = []
    for li, t in enumerate(d["t"].split("\n")):
        y = d["y"] + li * d.get("gap", d["size"] * .95)
        parts = [t] if d.get("script") else list(t)
        sp, pos, p = d.get("tr", 0) / 1000 * d["size"], [], 0.0
        for i, ch in enumerate(parts):
            pos.append(p)
            nx = parts[i + 1] if i + 1 < len(parts) else ""
            p += (f.getlength(ch + nx) - f.getlength(nx) if nx else f.getlength(ch)) + (sp if nx else 0)
        x = d["x"] - {"c": p / 2, "r": p}.get(d.get("al", "c"), 0)
        for ch, q in zip(parts, pos):
            if not ch.strip():
                continue
            im = Image.new("L", (w, h), 0)
            ImageDraw.Draw(im).text((x + q, y), ch, font=f, fill=255, anchor="ls")
            m = np.asarray(im, np.float32) / 255
            ys, xs = np.nonzero(m)
            if len(ys):
                out.append((m[ys.min():ys.max() + 1, xs.min():xs.max() + 1], int(xs.min()), int(ys.min())))
    return out


def word_at(d, gl, i, w, h):
    """The word's mask at frame i of its life."""
    n, an = d["b"] - d["a"], d.get("an") or "letters"
    quick = n < 8
    m = np.zeros((h, w), np.float32)
    if an in ("letters", "none"):
        dur = (2.2 if quick else 5.0) * d.get("slow", 1)
        gap = min(.9, (n * .35) / max(1, len(gl))) * (0 if quick else 1) * d.get("slow", 1)
        for j, (g, x0, y0) in enumerate(gl):
            p = 1.0 if an == "none" else float(np.clip((i + 1 - j * gap) / dur, 0, 1))
            if p <= 0:
                continue
            ez = 1 - (1 - p) ** 3
            if p < 1:
                pad = int(d["size"] * .25)
                q = np.pad(g, pad)
                q = cv2.GaussianBlur(q, (0, 0), max(.01, (1 - ez) * d["size"] * (.05 if quick else .09)) + .01) * ez
                x1, y1 = x0 - pad, y0 - pad + int((1 - ez) * d["size"] * .10)
            else:
                q, x1, y1 = g, x0, y0
            a0, b0 = max(0, y1), max(0, x1)
            a1, b1 = min(h, y1 + q.shape[0]), min(w, x1 + q.shape[1])
            if a1 > a0 and b1 > b0:
                m[a0:a1, b0:b1] = np.maximum(m[a0:a1, b0:b1], q[a0 - y1:a1 - y1, b0 - x1:b1 - x1])
    else:
        for g, x0, y0 in gl:
            a0, b0, a1, b1 = max(0, y0), max(0, x0), min(h, y0 + g.shape[0]), min(w, x0 + g.shape[1])
            if a1 > a0 and b1 > b0:
                m[a0:a1, b0:b1] = np.maximum(m[a0:a1, b0:b1], g[a0 - y0:a1 - y0, b0 - x0:b1 - x0])
        m = e1.animate(m, {**d, "rot": d.get("rot", 0), "out": 0}, i * max(1.0, 14 / n))
    if n > 11 or d.get("rot") or d.get("tilt"):  # a slow push, so nothing on screen is ever dead still
        s = 1 + .025 * i / max(1, n)
        c = (d["x"], d["y"] - d["size"] * .3)
        M = cv2.getRotationMatrix2D(c, d.get("rot", 0) if an in ("letters", "none") else 0, s)
        if d.get("tilt"):
            M[0] += np.array([0, -np.tan(np.radians(d["tilt"])), np.tan(np.radians(d["tilt"])) * c[1]])
        m = cv2.warpAffine(m, M, (w, h), flags=cv2.INTER_LINEAR)
    out = d.get("out", 0)
    if out and n - i <= out:
        e = (n - i) / (out + 1)
        m = cv2.GaussianBlur(m, (0, 0), (1 - e) * d["size"] * .06 + .01) * e
    return m


def paint(bg, m, d, f, cv):
    """(colour, alpha) of the word."""
    st = d.get("style", "pro")
    if st in ("invert",):
        return e1.paint(bg, m, d, f, cv)
    ys, xs = np.nonzero(m > .004)
    c = np.zeros((*m.shape, 3), np.float32)
    if not len(ys):
        return c, m
    H, W = m.shape
    pad = int(d["size"] * .55) + 8
    y0, y1, x0, x1 = max(0, ys.min() - pad), min(H, ys.max() + pad), max(0, xs.min() - pad), min(W, xs.max() + pad)
    b, mm = bg[y0:y1, x0:x1].astype(np.float32) / 255, m[y0:y1, x0:x1]
    t = np.clip((np.arange(y0, y1) - ys.min()) / max(1, ys.max() - ys.min()), 0, 1)[:, None, None].astype(np.float32)
    lum = cv2.GaussianBlur(b.mean(2), (0, 0), 14)
    bright = smooth(np.clip((lum - .58) / .22, 0, 1))[..., None] * (0 if d.get("white") else 1)
    if st == "solid":
        fill = np.empty_like(b)
        fill[:] = np.array(d.get("fill", (1, 1, 1))[::-1], np.float32)
    elif st == "glass":  # see-through: the picture, blurred and lit, with a bright rim
        inner = cv2.GaussianBlur(b, (0, 0), max(3, d["size"] * .06))
        inner = np.roll(inner, -int(d["size"] * .05), 0)
        m1 = float(np.clip(inner[mm > .5].mean(), 0, 1)) if (mm > .5).any() else .3
        white = .34 + .22 * (1 - t) + (.12 if m1 > .55 else 0) + (.24 if d["size"] < 130 else 0)
        white = white + (.85 - white) * .75 * float(np.clip(1 - m1 / .35, 0, 1))  # on black, glass needs light
        fill = inner * (1 - white) * 1.15 + white
        er = cv2.erode(mm, np.ones((3, 3)), iterations=max(1, int(d["size"] * .010)))
        rim = np.clip(mm - er, 0, 1)
        lit = np.clip(.75 - .45 * t[..., 0], .2, 1)
        fill = fill + (rim * lit * .75)[..., None]
    elif st == "chrome":
        hard = (mm > .5).astype(np.uint8)
        dist = cv2.distanceTransform(hard, cv2.DIST_L2, 5)
        bev = max(3.0, d["size"] * .035)
        ht = cv2.GaussianBlur(np.sqrt(np.clip(dist / bev, 0, 1)), (0, 0), max(1.2, bev * .3)) * bev
        nx, ny = cv2.Sobel(ht, cv2.CV_32F, 1, 0, ksize=3) / 8, cv2.Sobel(ht, cv2.CV_32F, 0, 1, ksize=3) / 8
        u = t[..., 0] * 1.0 + ny * 1.1 + nx * .35
        ph = u * 7.0 + cv.xx[y0:y1, x0:x1] / W * 3.2 + f * .10
        band = .74 + .26 * np.sin(ph) + .14 * np.sin(ph * 2.3 + 1)
        spec = np.clip(-(nx * .6 + ny * .8) * 2.2, 0, 1) ** 1.6
        v = np.clip(band + spec * .8, .08, 1.25)
        tint = np.array(d.get("tint", (1, 1, 1))[::-1], np.float32)
        env = cv2.GaussianBlur(b, (0, 0), 30)
        fill = np.clip(v[..., None] * tint * .92 + env * .18, 0, 1)
    else:  # pro: clean white with a soft gradient on dark; on bright parts the letters invert the picture
        base = 1 - t * .10
        ref = cv2.GaussianBlur(b, (0, 0), 2.0)
        inv = .98 - np.clip(ref, 0, 1) ** .85
        g = inv.mean(2, keepdims=True)
        inv = np.clip(g + (inv - g) * 1.8, 0, 1)
        push = np.clip(.36 - np.abs(inv.mean(2) - lum), 0, .36)[..., None] / .36
        inv = np.clip(inv + push * np.where(lum < .55, .5, -.45)[..., None], 0, 1)
        fill = (base * .86 + inv * .14) * (1 - bright) + inv * bright
        fill = fill + np.clip(mm - np.roll(mm, (2, 1), (0, 1)), 0, 1)[..., None] * .25 + d.get("lift", 0)
    fill = np.clip(fill, 0, 1)
    s = d["size"]
    sh = cv2.GaussianBlur(np.roll(mm, max(2, int(s * .03)), 0), (0, 0), max(2, s * .07)) * d.get("shadow", .5)
    glow = cv2.GaussianBlur(mm, (0, 0), max(3, s * .15)) * d.get("glow", .22) * (1 - bright[..., 0])
    gc = np.array((d.get("fill") if st == "solid" else d.get("tint", (1, 1, 1)))[::-1] if st != "pro" else (1, 1, 1), np.float32)
    a, col = sh.copy(), np.zeros_like(b)
    layers = [(gc, glow)]
    if d.get("box"):  # a plate behind the word, like the reel's: (r, g, b, opacity), corners rounded
        r_, g_, b_, op = d["box"]
        hard = (mm > .3).astype(np.uint8)
        ys2, xs2 = np.nonzero(hard)
        plate = np.zeros_like(mm)
        if len(ys2):
            p_ = int(s * .22)
            rad = int(s * .18)
            x_0, y_0, x_1, y_1 = max(0, xs2.min() - p_), max(0, ys2.min() - p_), min(mm.shape[1], xs2.max() + p_), min(mm.shape[0], ys2.max() + p_)
            cv2.rectangle(plate, (x_0 + rad, y_0), (x_1 - rad, y_1), 1.0, -1)
            cv2.rectangle(plate, (x_0, y_0 + rad), (x_1, y_1 - rad), 1.0, -1)
            for cx_, cy_ in ((x_0 + rad, y_0 + rad), (x_1 - rad, y_0 + rad), (x_0 + rad, y_1 - rad), (x_1 - rad, y_1 - rad)):
                cv2.circle(plate, (cx_, cy_), rad, 1.0, -1)
            plate = cv2.GaussianBlur(plate, (0, 0), .8)
        a, col = plate * op, np.broadcast_to(np.array((b_, g_, r_), np.float32), b.shape).copy()
        layers = [(np.zeros(3, np.float32), sh)] + layers
    if d.get("outline"):  # a ring of colour around every letter
        r_, g_, b_ = d["outline"]
        k_ = max(1, int(round(s * d.get("outline_w", .06))))
        ring = np.clip(cv2.dilate(mm, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * k_ + 1, 2 * k_ + 1))) - mm * .0, 0, 1)
        layers.append((np.array((b_, g_, r_), np.float32), ring * d.get("alpha", 1.0)))
    layers.append((fill, mm * d.get("alpha", 1.0)))
    for lc, la in layers:
        na = la + a * (1 - la)
        col = (lc * la[..., None] + col * (a * (1 - la))[..., None]) / np.maximum(na, 1e-5)[..., None]
        a = na
    al = np.zeros_like(m)
    c[y0:y1, x0:x1] = np.clip(col, 0, 1)
    al[y0:y1, x0:x1] = np.clip(a, 0, 1)
    return c, al


# ------------------------------------------------------------------ render

MASKED = {"pflash", "light", "spot", "sil", "cutw", "sticker", "neon", "pop", "trail", "depth"}


def texts_of(E, work, quick=False) -> list:
    """The texts that stand on the edit: [(picture, the frames it is seen in)]. Each is kept as a picture for CapCut."""
    from . import plain

    (work / "texts.json").unlink(missing_ok=True)
    if not E.get("texts"):
        return []
    out, kept = [], []
    for k, (d, runs) in enumerate(plain.shown(E)):
        pic = overlay.picture(d, E["w"], E["h"])
        out.append((pic, runs))
        if not quick:
            im, x, y = pic
            whole = np.zeros((E["h"], E["w"], 4), np.uint8)
            whole[y:y + im.shape[0], x:x + im.shape[1]] = im
            (work / "texts").mkdir(parents=True, exist_ok=True)
            f = work / "texts" / f"t{k:02}.png"
            f.write_bytes(cv2.imencode(".png", cv2.cvtColor(whole, cv2.COLOR_RGBA2BGRA))[1].tobytes())
            kept.append({"file": str(f), "t": " ".join(d["t"].split()), "runs": runs})
    if kept:
        (work / "texts.json").write_text(json.dumps(kept, ensure_ascii=False), encoding="utf-8")
    return out


def render(E, work, progress=lambda t: None, quick=False):
    """quick: only final.mp4, without the layers for CapCut."""
    import shutil

    gone = sorted({Path(s["src"]).name for s in E["shots"] if s.get("card") is None and not (E["clips"] / s["src"]).is_file()})
    if gone:
        from ..errors import ReelForgeError

        raise ReelForgeError(f"This edit uses clips that are gone: {', '.join(gone)}.", "Put them back, or swap those shots to other clips.")
    W, H, fps = E["w"], E["h"], E["fps"]
    px, py, pw, ph = E.get("pic", (0, 0, W, H))
    for sub in ("shots", "words"):
        shutil.rmtree(work / sub, ignore_errors=True)
        (work / sub).mkdir(parents=True)
    cv, full = Canvas(pw, ph), Canvas(W, H)
    words, shots = E["words"], E["shots"]
    gl = [glyphs(d, W, H) for d in words]
    from . import private, sfx

    try:  # whooshes and hits under the song, where the moves are
        song = sfx.mix(Path(E["song"]), E, work / "song_sfx.wav", E.get("sfx", .8))
    except Exception as exc:  # the edit stands without them
        log.warning("no sound effects: %s", exc)
        song = E["song"]
    final = encoder(work / "final.mp4", W, H, fps, song=song, crf=15)
    rw, rh = int(pw * SS) // 2 * 2, int(ph * SS) // 2 * 2
    ss = rw / pw
    enc, start = {}, 0
    get = lambda s, t, n: decode(E["clips"] / s["src"], t, n, fps, s.get("sp", 1), s["crop"], s.get("crop2", s["crop"]), rw, rh,  # noqa: E731
                                 s.get("rot180", False), s["look"] not in ("home", "sand"), s.get("native", 0), s["look"] == "plain")

    for before, s in zip(shots, shots[1:]):  # a hand swipe whose clips were changed becomes a whip
        if s.get("tr") == "hand" and not hand.ready(s, before):
            s["tr"] = "whipr" if s.get("hand", {}).get("dir", 1) > 0 else "whipl"
            for q in (before, s):
                q.pop("native", None)
    left = None  # the end of a clip with a hand in it, still passing over the next one
    stand = texts_of(E, work, quick)

    def glow_at(s, i):
        g = s.get("glow")
        return [v for k, v in g if k <= i][-1] if isinstance(g, list) else g

    for n, s in enumerate(shots, 1):
        N = s["end"] - start
        nxt = shots[n] if n < len(shots) else None
        tin, tout = s.get("tr") if n > 1 else None, nxt.get("tr") if nxt else None
        progress(f"shot {n} of {len(shots)}")
        zoom = s.get("zoom", ("in", E.get("amount", .03)))
        at = s.get("at", (.5, .42))
        cam = lambda u, N=N, z=zoom, a=tin, b=tout, c=s.get("curve"), p=s.get("pulse", ()): punch(camera(u, N, z, fps, a, b, c), u, p, E.get("punch", .03), fps)  # noqa: E731
        black = s.get("card")  # a plain colour instead of a clip
        if black is None:
            lead = len(s["hand"]["edges"]) - s["hand"]["post"] if tin == "hand" else 0  # seen behind the hand, before the cut
            tail = nxt["hand"]["post"] if tout == "hand" else 0  # seen in front of it, after the cut
            raw = None
            if s.get("pace") and not lead and not tail:
                raw = paced(get, s, N, fps)
            elif s.get("ramp") is not None and not lead and not tail:  # fast, then slow on the beat
                v = ramp_speeds(N, s["ramp"])
                try:
                    raw = retime(get(s, s["t"], int(np.ceil(v.sum())) + 2), v)
                except RuntimeError:  # another clip was put in, too short for the rush: plain speed then
                    raw = None
            if raw is None:
                raw = get(s, s["t"], lead + N + tail)[lead:]
            if s.get("hide"):  # an email address on a filmed screen
                raw = private.cover(raw, s["hide"])
            if s.get("steady"):
                raw = steady(raw, fps)
            view = [shoot(raw[i], i, at, pw, ph, ss, cam) for i in range(N)]
            over = [shoot(raw[N + i], N - 1, at, pw, ph, ss, cam) for i in range(tail)]
            del raw
        else:
            view = [np.full((ph, pw, 3), black, np.uint8)] * N
        behind = [d for d in words if d.get("behind") and d["a"] < s["end"] and d["b"] > start]
        K = min(8, N // 2)
        mask_out = tout == "mask" and nxt["t"] > K / fps and black is None
        al = matte(view, E["matting"]) if behind or mask_out or any(x[0] in MASKED for x in s.get("fx", ())) else None
        pre = None
        if mask_out:  # the next clip already running behind the person
            r2 = get(nxt, nxt["t"] - K / fps * nxt.get("sp", 1), K)
            z2 = nxt.get("zoom", ("in", E.get("amount", .03)))
            rr = np.random.default_rng(99)
            pre = [grade(shoot(r2[k], 0, nxt.get("at", (.5, .42)), pw, ph, ss, lambda u: camera(0, 99, z2, fps, None, None, nxt.get("curve"))),
                         nxt["look"], cv, rr, glow_at(nxt, 0), nxt.get("gain", 1.0)) for k in range(K)]
        rng = np.random.default_rng(n)
        swipe = None
        if tout == "hand" and black is None:
            hd = nxt["hand"]
            lead2 = len(hd["edges"]) - hd["post"]
            still = lambda u: camera(0, 99, ("in", 0), fps, None, None, [0.0, 0.0])  # noqa: E731
            r2 = get(nxt, nxt["t"], lead2)
            swipe = (hd, lead2, [grade(shoot(r2[k], 0, nxt.get("at", (.5, .42)), pw, ph, ss, still), nxt["look"], cv, np.random.default_rng(99),
                                       glow_at(nxt, 0), nxt.get("gain", 1.0)) for k in range(lead2)])
        se = None if quick else encoder(work / f"shots/shot{n:02}.mp4", W, H, fps)
        ce = encoder(work / f"shots/cut{n:02}.mov", W, H, fps, True) if behind and not quick else None
        hist = []
        have = None
        for i in range(N):
            f = start + i
            g = view[i].copy() if black is not None else grade(view[i], s["look"], cv, rng, glow_at(s, i), s.get("gain", 1.0))
            if black is None and s.get("match") and E.get("look", .5) > 0:  # lean towards the reel's own colours
                if i == 0 or have is None:
                    have = e1.look_of(g)
                g = e1.toward(g, have, s["match"], E.get("look", .5))
            if s.get("focus") and i < s["focus"]:
                k = 20 * (1 - i / s["focus"]) ** 1.5
                g = cv2.GaussianBlur(g, (0, 0), k) if k > .3 else g
            if swipe:  # leaning into the swipe, then the next place behind the hand
                hd, lead2, seen = swipe
                q = smooth(float(np.clip((i - (N - lead2 - 9)) / 10, 0, 1)))
                g = hand.warp(g, hand.push(hd, q, pw, ph))
                if i >= N - lead2:
                    k = i - (N - lead2)
                    g = hand.mix(g, hand.warp(seen[k], hand.settle(hd, k, pw, ph)), hd, k)
            if tin == "hand" and s.get("hand"):
                hd = s["hand"]
                g = hand.warp(g, hand.settle(hd, i + len(hd["edges"]) - hd["post"], pw, ph))
                if left and i < len(left):
                    g = hand.mix(left[i], g, hd, len(hd["edges"]) - hd["post"] + i)
            dark = dimmed(s, i, N)
            if dark < 1:
                g = (g * dark).astype(np.uint8)
            if al is not None:
                hist.append((g, al[i]))
            for kind, a, b, *args in s.get("fx", ()):
                if a <= f < b:
                    g = person(kind, g, None if al is None else al[i], f - a, b - a, args, hist)
            if pre is not None and i >= N - K:
                k = i - (N - K)
                q = smooth((k + 1) / K)
                ys, xs = np.nonzero(al[i] > .5)
                c = (xs.mean(), ys.mean()) if len(xs) else (pw / 2, ph / 2)
                r = np.hypot(cv.xx - c[0], cv.yy - c[1]) / pw
                R = 1.25 * q
                w = np.clip((R - r) / .14, 0, 1)
                keep = al[i] * (1 - smooth(max(0.0, (k - K + 3) / 3)))
                w = (w * (1 - keep))[..., None]
                g = np.clip(g * (1 - w) + pre[k] * w, 0, 255).astype(np.uint8)
            if tin:
                g = boundary(g, tin, i, True, cv, rng)
            if tout:
                g = boundary(g, tout, N - 1 - i, False, cv, rng)
            fade = 1 - np.clip((f - E["fade"][0]) / (E["fade"][1] - E["fade"][0]), 0, 1) if E.get("fade") else 1
            bg = np.full((H, W, 3), s.get("surround", 0), np.uint8)
            bg[py:py + ph, px:px + pw] = g if fade == 1 else (g * fade).astype(np.uint8)
            if se:
                se.stdin.write(bg.tobytes())
            cut = None
            if behind:
                q = np.zeros((H, W), np.float32)
                q[py:py + ph, px:px + pw] = al[i]
                cut = np.dstack([bg, (q * 255).astype(np.uint8)])
                if ce:
                    ce.stdin.write(cut.tobytes())
            out = bg.astype(np.float32)
            act = [(k, d) for k, d in enumerate(words) if d["a"] <= f < d["b"]]
            for beh in (True, False):
                for k, d in act:
                    if bool(d.get("behind")) != beh:
                        continue
                    c, a = paint(bg, word_at(d, gl[k], f - d["a"], W, H), d, f, full)
                    if not quick:
                        if k not in enc:
                            enc[k] = encoder(work / f"words/w{k:02}.mov", W, H, fps, True)
                        enc[k].stdin.write(np.dstack([(c * 255).astype(np.uint8), (a * 255).astype(np.uint8)]).tobytes())
                    out = out * (1 - a[..., None]) + c * 255 * a[..., None]
                    if f == d["b"] - 1 and not quick:
                        close(enc.pop(k))
                if beh and cut is not None and any(d.get("behind") for _, d in act):
                    a = cut[..., 3:].astype(np.float32) / 255
                    out = out * (1 - a) + cut[..., :3] * a
            for pic, runs in stand:
                if any(a <= f < b for a, b in runs):
                    overlay.lay(out, pic)
            final.stdin.write(np.clip(out, 0, 255).astype(np.uint8).tobytes())
        if se:
            close(se)
        left = None
        if swipe:
            hd, lead2, _ = swipe
            left = [hand.warp(grade(v, s["look"], cv, rng, glow_at(s, N - 1), s.get("gain", 1.0)), hand.push(hd, 1.0, pw, ph)) for v in over]
        if ce:
            close(ce)
        start = s["end"]
    for p in enc.values():
        close(p)
    close(final)


def main():
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    ap = argparse.ArgumentParser()
    ap.add_argument("edit", type=Path)
    ap.add_argument("--work", type=Path, required=True)
    ap.add_argument("--draft")
    ap.add_argument("--media", type=Path)
    a = ap.parse_args()
    E = load(a.edit.resolve())
    a.work.mkdir(parents=True, exist_ok=True)
    if a.draft:
        log.info("%s", draft(E, a.work, a.draft, a.media))
    else:
        render(E, a.work, log.info)


if __name__ == "__main__":
    main()
