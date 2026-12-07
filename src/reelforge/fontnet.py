"""Neural font recogniser: a CNN that looks at one measured text line (soft glyph coverage, the same image the
matcher works on) and names the faces it most likely is.

It is trained on the GPU from synthetic lines: every face of the glyph index draws random caption-like words at
random sizes, letter spacing and weight jitter, degraded the way video degrades text (low resolution, blur,
compression noise, coverage contrast). Labels are free and exact, so all ~5,800 faces can be learned without
anyone labelling a reel. `reelforge train` then adapts it to real reels (see training.py).

It only *proposes* candidates: the matcher still renders each proposal exactly and checks it against the pixels,
so a wrong guess costs time, never a wrong font. Weights: <fonts>/fontnet.pt (with the face list they were trained
on; a model trained on another font set is ignored).
"""

from __future__ import annotations

import json
import logging
import math
import os
import random
import time
from functools import lru_cache
from pathlib import Path
from typing import Callable, Optional, Sequence

import numpy as np

from . import fontindex, fontlib

log = logging.getLogger(__name__)

H_IN, W_IN = 48, 256  # network input: line height 48 px (ink box), up to 256 px wide
VERSION = 1

WORDS = """
the you and for that this with your what just when how all not are but get can have was one out like time
day life work love it if lost started at zero would do to become my best working everyday of week past few
days aint even slept never give up keep going money dream hustle grind mindset success new year goals real
talk every single morning night stop start today tomorrow believe yourself watch wait follow more part story
why who where best ever first last only people world money business learn grow build make take move fast
slow easy hard simple better than nothing everything something always nobody somebody thank god family
friends happy sad crazy wild free power focus game level next big small little huge insane best feeling
""".split()
PUNCT = ["", "", "", "", "!", "?", ".", ",", "...", "'s"]


def weights_path() -> Path:
    return fontlib.library_dir() / "fontnet.pt"


# ----------------------------------------------------------------------------- synthetic lines

def random_text(rng: random.Random) -> str:
    r = rng.random()
    if r < 0.55:
        t = " ".join(rng.choice(WORDS) for _ in range(rng.choice((1, 1, 1, 2, 2, 3))))
    elif r < 0.8:  # letters in English-like frequency: covers glyphs the word list misses
        letters = "eeeeeeeeeeeettttttttaaaaaaaoooooooiiiiiinnnnnnssssssrrrrrhhhhhdddllluuucccmmmwwffggyyppbbvkjxqz"
        t = "".join(rng.choice(letters) for _ in range(rng.randint(3, 10)))
    else:
        t = rng.choice(WORDS) + rng.choice(PUNCT) + (" " + str(rng.randint(1, 2026)) if rng.random() < 0.3 else "")
    c = rng.random()
    if c < 0.25:
        t = t.upper()
    elif c < 0.45:
        t = t[:1].upper() + t[1:]
    return t + (rng.choice(PUNCT) if rng.random() < 0.2 else "")


@lru_cache(maxsize=256)
def _font(path: str, size: int):
    from PIL import ImageFont

    return ImageFont.truetype(path, size, layout_engine=ImageFont.Layout.BASIC)


def render_line(path: str, text: str, size: int, tracking_em: float) -> Optional[np.ndarray]:
    """Antialiased line (float32 0..1, cropped to its ink), letter spacing in em."""
    from PIL import Image, ImageDraw

    f = _font(path, size)
    trk = tracking_em * size
    widths = [f.getlength(c) for c in text]
    total = int(sum(widths) + trk * max(0, len(text) - 1) + 4 * size)
    img = Image.new("L", (max(8, total), 3 * size), 0)
    d = ImageDraw.Draw(img)
    x = 2.0 * size
    for c, w in zip(text, widths):
        d.text((x, 2 * size), c, font=f, fill=255, anchor="ls")
        x += w + trk
    a = np.asarray(img, np.float32) * (1 / 255.0)
    ys, xs = np.nonzero(a > 0.02)
    if len(xs) < 4:
        return None
    return a[ys.min():ys.max() + 1, xs.min():xs.max() + 1]


def normalise(cov: np.ndarray, rng: Optional[random.Random] = None) -> list[np.ndarray]:
    """Line coverage -> network inputs [H_IN, W_IN] (ink height scaled to H_IN). A wide line gives several
    overlapping windows (training: one random window)."""
    import cv2

    h, w = cov.shape
    if h < 2 or w < 2:
        return []
    nw = max(1, int(round(w * H_IN / h)))
    img = cv2.resize(cov.astype(np.float32), (nw, H_IN), interpolation=cv2.INTER_AREA if h > H_IN else cv2.INTER_CUBIC)
    img = np.clip(img, 0, 1)
    if nw <= W_IN:
        out = np.zeros((H_IN, W_IN), np.float32)
        x0 = rng.randint(0, W_IN - nw) if rng else (W_IN - nw) // 2
        out[:, x0:x0 + nw] = img
        return [out]
    if rng:
        x0 = rng.randint(0, nw - W_IN)
        return [img[:, x0:x0 + W_IN]]
    starts = sorted({*range(0, nw - W_IN + 1, W_IN // 2), nw - W_IN})
    return [img[:, s:s + W_IN] for s in starts]


def degrade(a: np.ndarray, rng: random.Random) -> np.ndarray:
    """Video-like damage on a clean coverage image."""
    import cv2

    if rng.random() < 0.3:  # weight jitter: the measured mask is a little bolder / thinner than the font
        k = np.ones((2, 2), np.uint8)
        a = cv2.dilate(a, k) if rng.random() < 0.5 else cv2.erode(a, k)
    if rng.random() < 0.5:
        a = cv2.GaussianBlur(a, (0, 0), rng.uniform(0.3, 1.2))
    if rng.random() < 0.5:
        a = np.clip(a, 0, 1) ** rng.uniform(0.6, 1.6)
    if rng.random() < 0.6:
        a = a + np.random.default_rng(rng.randrange(1 << 30)).normal(0, rng.uniform(0.01, 0.08), a.shape)
    if rng.random() < 0.15:  # part of a letter lost against a bright background
        h, w = a.shape
        x, y = rng.randrange(w), rng.randrange(h)
        a[max(0, y - h // 6):y + h // 6, max(0, x - h // 6):x + h // 6] *= rng.uniform(0.0, 0.6)
    return np.clip(a, 0, 1).astype(np.float32)


def synth_sample(path: str, rng: random.Random) -> Optional[np.ndarray]:
    """One training input for the face at `path`: rendered small (video text is 20-60 px tall), degraded,
    normalised."""
    text = random_text(rng)
    size = rng.choice((18, 22, 26, 30, 34, 40, 48, 56, 64))
    try:
        a = render_line(path, text, size, rng.uniform(-0.08, 0.15) if rng.random() < 0.7 else 0.0)
    except Exception:
        return None
    if a is None:
        return None
    a = degrade(a, rng)
    ys, xs = np.nonzero(a > 0.35)
    if len(xs) < 4:
        return None
    a = a[ys.min():ys.max() + 1, xs.min():xs.max() + 1]
    win = normalise(a, rng)
    return win[0] if win else None


def synth_from_index(idx, fi: int, rng: random.Random) -> Optional[np.ndarray]:
    """Fast training input: the word composed from the glyph index (EM px per em, no kerning), shrunk to a random
    video text size, degraded, normalised. ~0.5 ms vs ~15 ms for a fresh render."""
    import cv2

    for _ in range(4):
        text = random_text(rng)
        if idx.covers(fi, text):
            break
    else:
        return None
    img, _o, _a = idx.compose(fi, text, rng.uniform(-0.08, 0.15) * fontindex.EM if rng.random() < 0.7 else 0.0)
    if img is None or img.shape[0] < 3:
        return None
    k = rng.uniform(0.45, 1.0)  # video text: 18-40 px per em
    if k < 0.97:
        img = cv2.resize(img, (max(2, int(img.shape[1] * k)), max(2, int(img.shape[0] * k))), interpolation=cv2.INTER_AREA)
    a = degrade(img, rng)
    ys, xs = np.nonzero(a > 0.35)
    if len(xs) < 4:
        return None
    win = normalise(a[ys.min():ys.max() + 1, xs.min():xs.max() + 1], rng)
    return win[0] if win else None


# ----------------------------------------------------------------------------- model

def build_model(n_classes: int):
    import torch.nn as nn

    class Block(nn.Module):
        def __init__(self, cin: int, cout: int, stride: int):
            super().__init__()
            self.c1 = nn.Conv2d(cin, cout, 3, stride, 1, bias=False)
            self.b1 = nn.BatchNorm2d(cout)
            self.c2 = nn.Conv2d(cout, cout, 3, 1, 1, bias=False)
            self.b2 = nn.BatchNorm2d(cout)
            self.sk = None if stride == 1 and cin == cout else nn.Sequential(
                nn.Conv2d(cin, cout, 1, stride, bias=False), nn.BatchNorm2d(cout))
            self.act = nn.ReLU(inplace=True)

        def forward(self, x):
            y = self.act(self.b1(self.c1(x)))
            y = self.b2(self.c2(y))
            return self.act(y + (x if self.sk is None else self.sk(x)))

    class FontNet(nn.Module):
        def __init__(self, n: int):
            super().__init__()
            # full resolution only in the stem (thin strokes matter there), then halve early: laptop GPUs
            self.stem = nn.Sequential(nn.Conv2d(1, 32, 3, 1, 1, bias=False), nn.BatchNorm2d(32), nn.ReLU(inplace=True))
            chans = [(32, 64, 2), (64, 64, 1), (64, 128, 2), (128, 128, 1), (128, 256, 2), (256, 256, 1),
                     (256, 384, 2), (384, 384, 1)]
            self.body = nn.Sequential(*[Block(a, b, s) for a, b, s in chans])
            self.pool = nn.AdaptiveAvgPool2d(1)
            self.emb = nn.Sequential(nn.Flatten(), nn.Linear(384, 512), nn.BatchNorm1d(512), nn.ReLU(inplace=True),
                                     nn.Dropout(0.2))
            self.head = nn.Linear(512, n)

        def forward(self, x):
            return self.head(self.emb(self.pool(self.body(self.stem(x)))))

    return FontNet(n_classes)


# ----------------------------------------------------------------------------- training

def validation_set(paths: Sequence[str], per_class: int = 3, seed: int = 12345) -> tuple[np.ndarray, np.ndarray]:
    rng = random.Random(seed)
    idx = fontindex.load_index()
    xs, ys = [], []
    for ci, p in enumerate(paths):
        got = 0
        for _ in range(per_class * 3):
            x = synth_from_index(idx, ci, rng)
            if x is not None:
                xs.append(x)
                ys.append(ci)
                got += 1
                if got == per_class:
                    break
    return np.stack(xs)[:, None], np.array(ys)


def train(steps: int = 60000, batch: int = 192, lr: float = 2e-3, workers: Optional[int] = None,
          progress: Optional[Callable[[dict], None]] = None, resume: bool = True,
          extra: Optional[Callable[[], Optional[tuple[np.ndarray, np.ndarray]]]] = None) -> dict:
    """Train (or continue training) the recogniser on synthetic lines of every indexed face. `extra`: a source of
    real labelled batches (pseudo-labelled reel captions) mixed in. Saves to weights_path() every 2,000 steps."""
    import torch
    import torch.nn.functional as F

    from .fontnet_data import SynthLines

    idx = fontindex.ensure_index()
    paths = [f.path for f in idx.faces]
    dev = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    torch.backends.cudnn.benchmark = True  # fixed input size: 4x faster convolutions once tuned
    model = build_model(len(paths)).to(dev)
    start = 0
    wp = weights_path()
    if resume and wp.is_file():
        ck = torch.load(wp, map_location="cpu", weights_only=False)
        if ck.get("paths") == paths:
            model.load_state_dict(ck["state"])
            start = int(ck.get("step", 0))
            log.info("fontnet: resuming from step %d (val top1 %.3f)", start, ck.get("val_top1", 0))
    opt = torch.optim.AdamW(model.parameters(), lr=lr, weight_decay=0.02)
    total = start + steps
    sched = torch.optim.lr_scheduler.LambdaLR(
        opt, lambda s: min(1.0, (s + 1) / 1000) * 0.5 * (1 + math.cos(math.pi * min(1.0, s / max(1, steps)))))
    workers = workers if workers is not None else max(2, min(14, (os.cpu_count() or 4) - 2))
    dl = torch.utils.data.DataLoader(SynthLines(paths, seed=start + 1), batch_size=batch, num_workers=workers,
                                     persistent_workers=workers > 0, prefetch_factor=4 if workers else None,
                                     pin_memory=dev.type == "cuda")
    log.info("fontnet: %d faces, %d steps of %d on %s, %d data workers", len(paths), steps, batch, dev, workers)
    vx, vy = validation_set(paths, per_class=2)
    scaler = torch.amp.GradScaler(enabled=dev.type == "cuda")
    t0, seen, run_loss = time.time(), 0, 0.0
    best = {"val_top1": 0.0}
    it = iter(dl)
    model.train()
    for k in range(steps):
        x, y = next(it)
        if extra is not None and k % 4 == 0:
            more = extra()
            if more is not None:
                ex, ey = more
                x = torch.cat([x, torch.from_numpy(ex)], 0)
                y = torch.cat([y, torch.from_numpy(ey)], 0)
        x, y = x.to(dev, non_blocking=True), y.to(dev, non_blocking=True)
        with torch.autocast(dev.type, dtype=torch.float16, enabled=dev.type == "cuda"):
            loss = F.cross_entropy(model(x), y, label_smoothing=0.1)
        opt.zero_grad(set_to_none=True)
        scaler.scale(loss).backward()
        scaler.step(opt)
        scaler.update()
        sched.step()
        seen += len(y)
        lv = float(loss.detach())
        run_loss = 0.98 * run_loss + 0.02 * lv if k else lv
        step = start + k + 1
        if step % 2000 == 0 or k == steps - 1:
            m = evaluate(model, vx, vy, dev)
            m.update(step=step, total=total, loss=round(run_loss, 4), samples_per_s=round(seen / (time.time() - t0)))
            log.info("fontnet step %d/%d: loss %.3f, val top1 %.3f top5 %.3f top20 %.3f, %d samples/s", step, total,
                     run_loss, m["val_top1"], m["val_top5"], m["val_top20"], m["samples_per_s"])
            torch.save({"version": VERSION, "paths": paths, "state": model.state_dict(), "step": step, **m}, wp)
            best = m
            if progress:
                progress(m)
            model.train()
    load_model.cache_clear()
    return best


def evaluate(model, vx: np.ndarray, vy: np.ndarray, dev) -> dict:
    import torch

    model.eval()
    hits = {1: 0, 5: 0, 20: 0}
    with torch.no_grad(), torch.autocast(dev.type, dtype=torch.float16, enabled=dev.type == "cuda"):
        for i in range(0, len(vx), 512):
            lg = model(torch.from_numpy(vx[i:i + 512]).to(dev)).float()
            top = lg.topk(20, dim=1).indices.cpu().numpy()
            y = vy[i:i + 512, None]
            for k in hits:
                hits[k] += int((top[:, :k] == y).any(axis=1).sum())
    return {f"val_top{k}": round(v / len(vy), 4) for k, v in hits.items()}


# ----------------------------------------------------------------------------- inference

@lru_cache(maxsize=1)
def load_model():
    """(model, device, {face path: class}) or None when no usable weights (not trained / other font set)."""
    wp = weights_path()
    if not wp.is_file():
        return None
    try:
        import torch

        ck = torch.load(wp, map_location="cpu", weights_only=False)
        idx = fontindex.load_index()
        paths = [f.path for f in idx.faces]
        if ck.get("paths") != paths:
            log.info("fontnet: trained on another font set; not used (run `reelforge train --fonts-only`)")
            return None
        dev = torch.device("cuda" if torch.cuda.is_available() else "cpu")
        model = build_model(len(paths))
        model.load_state_dict(ck["state"])
        model.to(dev).eval()
        return model, dev, ck.get("val_top1", 0.0)
    except Exception as exc:  # a broken weights file must not stop matching
        log.warning("fontnet: cannot load %s: %s", wp, exc)
        return None


def propose(cov: np.ndarray, k: int = 40, allowed: Optional[np.ndarray] = None) -> list[tuple[float, int]]:
    """[(probability, face index)] best first for one measured line (coverage cropped to its ink), [] when no
    model is available."""
    m = load_model()
    if m is None:
        return []
    import torch

    model, dev, _acc = m
    wins = normalise(cov)
    if not wins:
        return []
    with torch.no_grad():
        x = torch.from_numpy(np.stack(wins)[:, None]).to(dev)
        p = torch.softmax(model(x).float(), dim=1).mean(0).cpu().numpy()
    if allowed is not None:
        p = np.where(allowed, p, 0.0)
    top = np.argsort(-p)[:k]
    return [(float(p[i]), int(i)) for i in top if p[i] > 0]


def status() -> dict:
    wp = weights_path()
    if not wp.is_file():
        return {"trained": False}
    meta = json.loads(json.dumps({k: v for k, v in _meta(wp).items()}))
    return {"trained": True, **meta}


def _meta(wp: Path) -> dict:
    import torch

    ck = torch.load(wp, map_location="cpu", weights_only=False)
    return {k: ck.get(k) for k in ("step", "val_top1", "val_top5", "val_top20")} | {"faces": len(ck.get("paths", []))}
