"""Parts of the editing engine: colour, decoding, person masks, encoding, CapCut project."""
from __future__ import annotations

import importlib.util
import json
import logging
import shutil
import subprocess
from pathlib import Path
from types import SimpleNamespace as NS

import cv2
import numpy as np

from ..paths import models_dir

log = logging.getLogger("edit")
FONTS = models_dir() / "fonts" / "google"
TINT = {"red": (1, .05, .02), "blue": (.03, .14, .8), "amber": (1, .42, .05), "purple": (.55, .06, .8),
        "cyan": (.02, .6, .7), "magenta": (.95, .04, .4), "green": (.05, .6, .2)}


def smooth(x):
    return x * x * (3 - 2 * x)


class Canvas:
    def __init__(self, w, h):
        self.w, self.h = w, h
        self.yy, self.xx = np.mgrid[0:h, 0:w].astype(np.float32)
        r = np.hypot((self.xx - w / 2) / (w / 2), (self.yy - h / 2) / (h / 2))
        self.vig = np.clip(r - .35, 0, 1)[..., None] ** 1.6 * .42

    def radial(self, cx, cy, rx, ry):
        return np.exp(-(((self.xx / self.w - cx) / rx) ** 2 + ((self.yy / self.h - cy) / ry) ** 2))[..., None]


def grade(f, look, cv, rng, glow=None, gain=1.0):
    """look: room (dark room, coloured glow) | dark | night | home | sand | warm | teal | plain (as it was filmed)"""
    if look == "plain":
        return f.copy() if gain == 1 else (np.clip(f.astype(np.float32) * gain, 0, 255) + .5).astype(np.uint8)
    x = f[..., ::-1].astype(np.float32) / 255 * gain
    vig, curve = .4, .11
    arr = lambda *v: np.array(v, np.float32)  # noqa: E731
    if look == "room":
        x = np.clip(x - arr(.055, .02, .06), 0, None)
        x = np.where(x < .5, x * 1.35, .675 + (x - .5) * .2)
        tint = arr(*TINT[glow["c"]])
        lum = np.clip(x.mean(2, keepdims=True), 0, 1)
        g = cv.radial(*glow.get("at", (.30, .30, .34, .5)))
        x = x * (1 - .45 * g * (1 - lum)) + x * tint * .67 * g + tint * g * glow.get("s", .34) * (1 - lum)
        vig, curve = 1, .16
    elif look in ("dark", "warm", "teal"):
        x = x * 1.12
        lum = x.mean(2, keepdims=True)
        x = lum + (x - lum) * .82
        if look == "warm":
            x = x * arr(1.1, .98, .82) + arr(.02, .008, 0) * np.clip(lum * 4, 0, 1)
        elif look == "teal":
            x = x * arr(.86, 1.0, 1.02) + arr(0, .012, .016) * (1 - lum)
        vig, curve = .8, .14
    elif look == "sand":  # normally lit room: warm, a little darker, no heavy corners
        x = np.clip(x, 0, 1) ** 1.08 * .84
        lum = x.mean(2, keepdims=True)
        x = lum + (x - lum) * .88
        x = x * arr(1.09, .985, .84) + arr(-.012, .004, .014) * (1 - lum) ** 2
        vig, curve = .3, .1
    elif look == "night":
        x = np.clip(x - .012, 0, 1) ** .92 * 1.1
        x = x / (1 + .12 * x)
        lum = x.mean(2, keepdims=True)
        x = x + arr(-.02, .008, .028) * (1 - lum) ** 2 * np.clip(lum * 6, 0, 1) + arr(.03, .008, -.03) * lum - .012
    elif look == "home":
        x = np.clip(x, 0, 1) ** 1.1 * .86
        lum = x.mean(2, keepdims=True)
        x = lum + (x - lum) * .92
        x = x * arr(.95, 1.0, 1.04) + arr(-.015, .006, .018) * (1 - lum) ** 2
        vig, curve = .12, .06
    x = np.clip(x, 0, 1)
    x = x + curve * (smooth(x) - x) * 2
    hl = cv2.GaussianBlur(cv2.resize(np.clip(x - .62, 0, 1), (cv.w // 4, cv.h // 4)), (0, 0), 9)
    x = x + cv2.resize(hl, (cv.w, cv.h)) * arr(.42, .26, .22)
    x = x * (1 - vig * cv.vig) + rng.normal(0, .010, (cv.h, cv.w, 1)).astype(np.float32)
    return (np.clip(x, 0, 1)[..., ::-1] * 255 + .5).astype(np.uint8)


def look_of(f: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """(mean, spread) of L, a, b of a picture, a and b around 0, without the brightest specks."""
    small = cv2.resize(f, (96, max(2, int(96 * f.shape[0] / f.shape[1]))), interpolation=cv2.INTER_AREA)
    lab = cv2.cvtColor(small, cv2.COLOR_BGR2LAB).reshape(-1, 3).astype(np.float32) / 255
    lab = lab[lab[:, 0] < np.percentile(lab[:, 0], 97)]
    lab[:, 1:] -= 128 / 255
    return lab.mean(0), lab.std(0) + 1e-3


def toward(f: np.ndarray, have, want, amount: float) -> np.ndarray:
    """A graded frame moved part of the way to the colours of the reel's shot (study.colour). have: look_of() the shot,
    measured once so nothing flickers. Light and contrast move little, so faces stay as they were lit; the tint moves
    most: that is the reel's grade."""
    if not want or amount <= 0:
        return f
    m, s = have
    tm, ts = np.array(want[:3], np.float32), np.array(want[3:], np.float32) + 1e-3
    k = np.array([.35, 1.0, 1.0], np.float32) * amount
    scale = np.clip(1 + (ts / s - 1) * k, .85, 1.2)
    shift = np.clip((tm - m) * k, [-.06, -.05, -.05], [.06, .05, .05])
    x = cv2.cvtColor(f, cv2.COLOR_BGR2LAB).astype(np.float32) / 255
    x[..., 1:] -= 128 / 255
    x = (x - m) * scale + m + shift
    x[..., 1:] += 128 / 255
    return cv2.cvtColor((np.clip(x, 0, 1) * 255 + .5).astype(np.uint8), cv2.COLOR_LAB2BGR)


def decode(src, t, n, fps, speed, crop, crop2, w, h, rot180=False, denoise=True, native=0, plain=False):
    """plain: the picture as it is, not cleaned or sharpened. native: use every native-th frame just as it was filmed, instead of keeping time (see hand.py)."""
    p = f"min(1,t/{n / fps:.4f})"
    cw = int(crop[2]) // 2 * 2
    ch = int(cw * h / w) // 2 * 2
    e = lambda i: f"({crop[i]}+({crop2[i]}-{crop[i]})*{p})"  # noqa: E731
    pace = (f"select='not(mod(n,{native}))'," if native else "") + (f"setpts=N/({fps}*TB)," if native else f"setpts=(PTS-STARTPTS)/{speed},fps={fps},")
    vf = ("hflip,vflip," if rot180 else "") + pace + f"crop={cw}:{ch}:'{e(0)}-{cw / 2}':'{e(1)}-{ch / 2}',"         + ("" if plain else "hqdn3d=4:3:6:5," if denoise else "hqdn3d=1.5:1:3:3,") + f"scale={w}:{h}:flags=lanczos" + ("" if plain else ",unsharp=5:5:0.6:5:5:0")
    r = subprocess.run(["ffmpeg", "-v", "error", "-ss", f"{t:.4f}", "-i", str(src), "-t", f"{n / fps * max(1, native) * 2 + 1:.3f}",
                        "-vf", vf, *(["-fps_mode", "passthrough"] if native else []), "-frames:v", str(n), "-f", "rawvideo", "-pix_fmt", "bgr24", "-"], capture_output=True)
    a = np.frombuffer(r.stdout, np.uint8).reshape(-1, h, w, 3)
    if len(a) != n:
        raise RuntimeError(f"{src.name} at {t}: {len(a)} of {n} frames {r.stderr.decode()[-300:]}")
    return a


_net = None


def matte(frames, model):
    """Alpha of the people in the shot (Robust Video Matting)."""
    import torch

    global _net
    if _net is None:
        _net = torch.jit.load(str(model)).cuda().eval().float()
    rec, out = [None] * 4, []
    with torch.no_grad():
        for f in [*frames[:6][::-1], *frames]:
            t = torch.from_numpy(((f[..., ::-1].astype(np.float32) / 255) ** .7).copy()).permute(2, 0, 1)[None].cuda()
            _, p, *rec = _net(t, *rec, downsample_ratio=.35)
            out.append(p[0, 0].cpu().numpy())
    torch.cuda.empty_cache()
    return [np.clip((a - .08) / .84, 0, 1) for a in out[len(frames[:6]):]]


def animate(m, d, i):
    """Entrances: blur (fades in from a blur), soft (settles), stamp (lands), slide."""
    s, dx, bl, al, rot, an = 1.0, 0.0, 0.0, 1.0, d.get("rot", 0.0), d.get("an", "")
    if an == "blur":
        e = max(0, 1 - i / 6)
        bl, al = 16 * e, 1 - .85 * e
    elif an == "soft":
        e = max(0, 1 - i / 4) ** 2
        s, bl, al = 1 + .1 * e, 9 * e, 1 - .6 * e
    elif an == "stamp":
        e = max(0, 1 - i / 3)
        s, al = 1 + .5 * e * e, 1 - .5 * e
    elif an == "slide":
        dx = -560 + 900 * smooth(i / max(1, d["b"] - d["a"] - 1))
    if d.get("out"):  # fades out over the last frames
        al *= min(1, (d["b"] - d["a"] - i) / d["out"])
    if s != 1 or dx or rot:
        M = cv2.getRotationMatrix2D((d["x"], d["y"] - d["size"] * .3), rot, s)
        M[0, 2] += dx
        m = cv2.warpAffine(m, M, (m.shape[1], m.shape[0]), flags=cv2.INTER_LINEAR)
    if bl > .4:
        m = cv2.GaussianBlur(m, (0, 0), bl)
    return m * al


def paint(bg, m, d, f, cv):
    """(colour 0..1, alpha) of a word. style invert: the letters show the inverted picture; solid: flat colour + glow."""
    if d.get("style", "invert") == "solid":
        c = np.empty((*m.shape, 3), np.float32)
        c[:] = np.array(d.get("fill", (1, 1, 1))[::-1], np.float32)
        a = m * d.get("alpha", 1.0)
        if d.get("glow"):
            a = np.clip(a + cv2.GaussianBlur(m, (0, 0), d["size"] * .16) * d["glow"], 0, 1)
        return c, a
    ys, xs = np.nonzero(m > .004)
    c = np.zeros((*m.shape, 3), np.float32)
    if not len(ys):
        return c, m
    H, W = m.shape
    y0, y1, x0, x1 = max(0, ys.min() - 80), min(H, ys.max() + 80), max(0, xs.min() - 80), min(W, xs.max() + 80)
    b, mm = bg[y0:y1, x0:x1].astype(np.float32) / 255, m[y0:y1, x0:x1]
    ref = np.roll(cv2.GaussianBlur(b, (0, 0), 2.2), -10, 0)
    v = .97 - np.clip(ref, 0, 1) ** .85
    g = v.mean(2, keepdims=True)
    v = g + (v - g) * 1.7
    lum = cv2.GaussianBlur(b.mean(2), (0, 0), 25)
    push = np.clip(.4 - np.abs(v.mean(2) - lum), 0, .4)[..., None] / .4
    v = v + push * np.where(lum < .56, .55, -.5)[..., None] + d.get("lift", 0)
    v = v * (.93 + .07 * np.sin((cv.xx[y0:y1, x0:x1] * .8 + cv.yy[y0:y1, x0:x1] * 1.6) / 150 + f * .09))[..., None]
    v = v + np.clip(mm - np.roll(mm, (2, 2), (0, 1)), 0, 1)[..., None] * .35
    c[y0:y1, x0:x1] = np.clip(v, 0, 1)
    return c, m * .95


def encoder(p, w, h, fps, alpha=False, song=None, crf=13):
    a = ["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "bgra" if alpha else "bgr24", "-s", f"{w}x{h}",
         "-r", str(fps), "-i", "-"]
    if song:
        a += ["-i", str(song), "-c:a", "aac", "-b:a", "256k", "-shortest"]
    a += ["-c:v", "prores_ks", "-profile:v", "4444", "-pix_fmt", "yuva444p10le", "-alpha_bits", "16"] if alpha else \
         ["-c:v", "libx264", "-crf", str(crf), "-preset", "medium", "-pix_fmt", "yuv420p", "-movflags", "+faststart"]
    return subprocess.Popen([*a, "-vf", "scale=out_color_matrix=bt709:out_range=tv", "-colorspace", "bt709",
                             "-color_primaries", "bt709", "-color_trc", "bt709", str(p)], stdin=subprocess.PIPE)


def close(p):
    p.stdin.close()
    if p.wait():
        raise RuntimeError("encoding failed")


def flash(kind, g, a):
    """bw: hard black and white; neg: its negative; sil: the person as a flat white shape; cutw: the person in black and
    white on plain white."""
    if kind == "sil":
        return (g * (1 - a[..., None]) + 250 * a[..., None]).astype(np.uint8)
    if kind == "cutw":
        y = cv2.cvtColor(g, cv2.COLOR_BGR2GRAY).astype(np.float32)
        y = np.clip((y - 25) * 1.9, 0, 250)
        return np.repeat((y * a + 250 * (1 - a))[..., None], 3, 2).astype(np.uint8)
    y = cv2.GaussianBlur(cv2.cvtColor(g, cv2.COLOR_BGR2GRAY), (0, 0), 1.2).astype(np.float32)
    lo, hi = np.percentile(y, 30), np.percentile(y, 85)
    t = np.clip((y - (lo + hi) / 2) / max(8, (hi - lo) * .35) + .5, 0, 1)
    if kind == "neg":
        t = 1 - t
    return np.repeat((t * 250)[..., None], 3, 2).astype(np.uint8)


def draft(E, work, name, media):
    """CapCut project: shots, words behind, cut-outs, captions, song. media: the folder the project will use."""
    import pycapcut as cc
    from pycapcut import AudioMaterial, AudioSegment, Timerange, TrackType, VideoMaterial, VideoSegment

    from ..writers import capcut as C

    out = work / "draft" / name
    shutil.rmtree(work / "draft", ignore_errors=True)
    out.mkdir(parents=True)
    media.mkdir(parents=True, exist_ok=False)  # never overwrite media an existing project may use
    us = lambda f: int(round(f / E["fps"] * 1e6))  # noqa: E731
    tr = lambda a, b: Timerange(us(a), us(b) - us(a))  # noqa: E731

    def put(src, nm):
        shutil.copy2(src, media / nm)
        return VideoMaterial(str((media / nm).resolve()))

    s = cc.ScriptFile(E["w"], E["h"], fps=E["fps"])
    caps, busy = [], []
    for k, d in sorted(enumerate(E["words"]), key=lambda q: q[1]["a"]):
        if d.get("behind"):
            continue
        t = next((i for i, b in enumerate(busy) if b <= d["a"]), len(busy))
        if t == len(busy):
            busy.append(0)
        busy[t] = d["b"]
        caps.append((k, d, t))
    stand = [q for q in json.loads((work / "texts.json").read_text(encoding="utf-8")) if q["runs"]] if (work / "texts.json").is_file() else []
    tracks = ["Shots", "Words behind you", "You (cut out)"] + [f"Captions {i + 1}" for i in range(len(busy))] + [f"Text {i + 1}" for i in range(len(stand))]
    for i, t in enumerate(tracks):
        s.add_track(TrackType.video, t, absolute_index=i * 10)
    s.add_track(TrackType.audio, "Song")

    def add(mat, a, b, track, src=0):
        dur = min(us(b) - us(a), mat.duration - us(src))
        s.add_segment(VideoSegment(mat, Timerange(us(a), dur), source_timerange=Timerange(us(src), dur), volume=0), track)

    start = 0
    for n, sh in enumerate(E["shots"], 1):
        add(put(work / f"shots/shot{n:02}.mp4", f"shot{n:02}.mp4"), start, sh["end"], "Shots")
        start = sh["end"]
    clean = lambda t: "".join(c if c.isalnum() else "_" for c in t)  # noqa: E731
    for k, d in enumerate(E["words"]):
        if not d.get("behind"):
            continue
        add(put(work / f"words/w{k:02}.mov", f"{k:02} {clean(d['t'])}.mov"), d["a"], d["b"], tracks[1])
        start = 0
        for n, sh in enumerate(E["shots"], 1):
            a, b = max(start, d["a"]), min(sh["end"], d["b"])
            if a < b:
                add(put(work / f"shots/cut{n:02}.mov", f"you{n:02}_{k}.mov"), a, b, tracks[2], a - start)
            start = sh["end"]
    for k, d, t in caps:
        add(put(work / f"words/w{k:02}.mov", f"{k:02} {clean(d['t'])}.mov"), d["a"], d["b"], f"Captions {t + 1}")
    for i, q in enumerate(stand):  # one picture for each text: it can be moved, made smaller or taken away
        pic = put(Path(q["file"]), f"text {i + 1} {clean(q['t'])[:30]}.png")
        for a, b in q["runs"]:
            s.add_segment(VideoSegment(pic, Timerange(us(a), us(b) - us(a)), volume=0), f"Text {i + 1}")
    shutil.copy2(E["song"], media / "song.wav")
    plan = {k: E[k] for k in ("fps", "w", "h")} | {"shots": [{k: q.get(k) for k in ("src", "t", "end", "card")} for q in E["shots"]],
                                                   "words": [{"t": q["t"], "behind": bool(q.get("behind"))} for q in E["words"]]}
    (media / "reelforge_plan.json").write_text(json.dumps(plan, ensure_ascii=False), encoding="utf-8")  # to learn from the user's changes
    am = AudioMaterial(str((media / "song.wav").resolve()))
    s.add_segment(AudioSegment(am, Timerange(0, min(us(E["shots"][-1]["end"]), am.duration))), "Song")
    c = json.loads(s.dumps())
    tl = NS(rate=NS(fps=float(E["fps"])), media=[])
    C._patch_content(c, tl, name, {}, set())
    (out / "draft_content.json").write_text(json.dumps(c, ensure_ascii=False), encoding="utf-8")
    (out / "draft_meta_info.json").write_text(json.dumps(C._meta(out, name, c, tl), ensure_ascii=False), encoding="utf-8")
    v = cv2.VideoCapture(str(work / "final.mp4"))
    v.set(1, E.get("cover", E["shots"][-1]["end"] // 2))
    cv2.imwrite(str(out / "draft_cover.jpg"), v.read()[1])
    return out


def load(path):
    sp = importlib.util.spec_from_file_location("edit_file", path)
    m = importlib.util.module_from_spec(sp)
    sp.loader.exec_module(m)
    E = m.EDIT
    prev = 0
    for s in E["shots"]:
        if s["end"] <= prev:
            raise ValueError(f"shot ends at {s['end']}, after {prev}")
        prev = s["end"]
    for d in E["words"]:
        if not (0 <= d["a"] < d["b"] <= prev):
            raise ValueError(f"word {d['t']!r}: {d['a']}-{d['b']} outside 0-{prev}")
        if not (FONTS / (d["font"] + ".ttf")).is_file():
            raise FileNotFoundError(d["font"])
    return E
