"""The same moves at the same time: finds what is done in a shot of the reel in the user's own clip, and leaves the waiting out."""
from __future__ import annotations

import logging
import subprocess
from pathlib import Path
from typing import Optional

import cv2
import numpy as np

from ..ffmpeg import _CREATE_NO_WINDOW
from . import vision

log = logging.getLogger("edit")
KEYPOINTS = "https://download.pytorch.org/models/keypointrcnn_resnet50_fpn_coco-fc266e95.pth"
RATE = 20  # looks per second
SEE = (252, 448)
MOST = 1200  # looks at one clip
FAST, SLOW = 4.0, .5
ALSO = .5  # what the picture says about it, beside the body
WEIGH = np.array([.6, .2, 1.0, 1.0], np.float32)  # head to the side, head up and down, one hand, both hands
_net = None


# ---- looking ---------------------------------------------------------------------------------------------------------
def frames(p: Path, a: float = 0.0, seconds: Optional[float] = None, rate: float = RATE) -> np.ndarray:
    """Small pictures of a video, upright or lying down, in the shape it has."""
    w, h, _ = vision.size_of(p)
    k = SEE[1] / max(w, h)
    w, h = max(2, round(w * k / 2) * 2), max(2, round(h * k / 2) * 2)
    r = subprocess.run(["ffmpeg", "-v", "error", "-ss", f"{a:.4f}", "-i", str(p), *(["-t", f"{seconds:.4f}"] if seconds else []), "-vf", f"fps={rate},scale={w}:{h}", "-f", "rawvideo", "-pix_fmt", "bgr24", "-"],
                       capture_output=True, creationflags=_CREATE_NO_WINDOW)
    return np.frombuffer(r.stdout, np.uint8).reshape(-1, h, w, 3)


def lifted(F) -> list[np.ndarray]:
    """The pictures without a fade from or to black."""
    m = np.array([np.percentile(f, 70) for f in F])
    top = np.percentile(m, 80) if len(m) else 0
    return [f if v > .8 * top else np.clip(f * min(8.0, top / max(v, 4.0)), 0, 255).astype(np.uint8) for f, v in zip(F, m)]


def bodies(F) -> np.ndarray:
    """Head, shoulders and hands of the largest person in every picture: (n, 5, 3) with x, y (0..1) and how sure it is."""
    import torch
    from torchvision.models.detection import keypointrcnn_resnet50_fpn

    global _net
    dev = "cuda" if torch.cuda.is_available() else "cpu"
    if _net is None:
        _net = keypointrcnn_resnet50_fpn(weights=None, weights_backbone=None, min_size=448, max_size=800, box_detections_per_img=5)
        _net.load_state_dict(torch.load(vision._model("pose/keypoints.pth", KEYPOINTS), weights_only=True, map_location="cpu"))
        _net = _net.to(dev).eval()
    out = np.zeros((len(F), 5, 3), np.float32)
    for i in range(0, len(F), 8):
        x = [torch.from_numpy(f[..., ::-1].copy()).permute(2, 0, 1).to(dev).float() / 255 for f in F[i:i + 8]]
        with torch.inference_mode(), torch.autocast(dev, enabled=dev == "cuda"):
            found = _net(x)
        for k, q in enumerate(found):
            sure = q["scores"] > .7
            if not bool(sure.any()):
                continue
            b = q["boxes"]
            n = int(((b[:, 2] - b[:, 0]) * (b[:, 3] - b[:, 1]) * sure).argmax())
            p, s = q["keypoints"][n].float().cpu().numpy(), q["keypoints_scores"][n].float().cpu().numpy()
            h, w = F[i + k].shape[:2]
            out[i + k] = [(p[j, 0] / w, p[j, 1] / h, s[j]) for j in (0, 5, 6, 9, 10)]
    return out


def free() -> None:
    global _net
    _net = None


def changes(F) -> np.ndarray:
    """Where the picture changes from one look to the next, on a coarse grid."""
    g = np.stack([cv2.GaussianBlur(cv2.resize(cv2.cvtColor(f, cv2.COLOR_BGR2GRAY), (72, 128), interpolation=cv2.INTER_AREA), (0, 0), 1) for f in F]).astype(np.float32)
    g /= g.mean((1, 2), keepdims=True) + 4
    d = np.clip(np.abs(g[2:] - g[:-2]) - .06, 0, .8) if len(g) > 2 else np.zeros((1, 128, 72), np.float32)
    d = np.concatenate([d[:1], d, d[-1:]])[:len(F)]
    return np.stack([cv2.GaussianBlur(np.sqrt(cv2.resize(x, (6, 8), interpolation=cv2.INTER_AREA)), (0, 0), .8) for x in d])


def look(p: Path, a: float = 0.0, seconds: Optional[float] = None, rate: float = RATE, keep: Optional[Path] = None) -> dict:
    """{rate, body, moves} of a video, or of a part of it."""
    if keep and keep.is_file():
        try:
            with np.load(keep) as z:
                return {"rate": float(z["rate"]), "body": z["body"], "moves": z["moves"]}
        except (OSError, ValueError, KeyError) as exc:
            log.warning("%s is looked at again: %s", p.name, exc)
    F = frames(p, a, seconds, rate)
    if not len(F):
        raise RuntimeError(f"{p.name}: no pictures")
    F = lifted(F) if seconds else F
    d = {"rate": rate, "body": bodies(F), "moves": changes(F)}
    if keep:
        keep.parent.mkdir(parents=True, exist_ok=True)
        tmp = keep.with_name(keep.stem + ".part.npz")
        np.savez_compressed(tmp, **d)
        tmp.replace(keep)
    return d


# ---- comparing -------------------------------------------------------------------------------------------------------
def soft(x: np.ndarray, r: float) -> np.ndarray:
    s = max(.5, .07 * r)
    n = max(1, int(3 * s))
    k = np.exp(-.5 * (np.arange(-n, n + 1) / s) ** 2)
    return np.convolve(np.pad(x, n, mode="edge"), k / k.sum(), "valid")


def signals(d: dict) -> Optional[np.ndarray]:
    """What the person does, look by look: (head to the side, head up and down, the higher hand, the other hand). None: nobody to be seen."""
    B, r = d["body"], d["rate"]
    ok = B[:, 0, 2] > 6
    if len(B) < 3 or ok.mean() < .6:
        return None
    at = np.flatnonzero(ok)
    fill = lambda x: np.interp(np.arange(len(B)), at, x[at])  # noqa: E731
    wide = max(.12, float(np.median(np.abs(B[ok, 1, 0] - B[ok, 2, 0]))))
    head = []
    for k in (0, 1):
        x = soft(fill(B[:, 0, k]), r) / wide
        x = x - np.median(x)
        head.append(x)
    big = max(.25, float(np.quantile(np.abs(head[0]), .95)), float(np.quantile(np.abs(head[1]), .95)))
    up = []
    for k in (3, 4):
        seen = 1 / (1 + np.exp(-np.clip(B[:, k, 2] - 3.5, -20, 20)))
        up.append(soft(np.where(ok, seen * np.clip(1 - B[:, k, 1], 0, 1), 0), r))
    one, both = np.maximum(*up), np.minimum(*up)
    top = max(.05, float(np.quantile(one, .97)))
    return np.stack([np.clip(head[0] / big, -1.2, 1.2), np.clip(head[1] / big, -1.2, 1.2), np.clip(one / top, 0, 1), np.clip(both / max(.02, .3 * top, float(np.quantile(both, .97))), 0, 1)], 1).astype(np.float32)


def path(S: np.ndarray, step: float, price: float) -> tuple[float, np.ndarray]:
    """The way through the clip that is most like the reel. S[i, j]: how like look i of the reel is to look j of the clip. It never goes back; step is normal speed."""
    n, m = S.shape
    lo, hi = max(1, int(np.floor(step * SLOW))), max(1, int(np.ceil(step * FAST)))
    best, came = S[0].astype(np.float64), np.zeros((n, m), np.int32)
    for i in range(1, n):
        new = np.full(m, -1e9)
        for d in range(lo, hi + 1):
            if d >= m:
                break
            v = np.full(m, -1e9)
            v[d:] = best[:m - d] - price * abs(np.log2(d / step))
            b = v > new
            new[b], came[i][b] = v[b], d
        best = new + S[i]
    j = [int(best.argmax())]
    for i in range(n - 1, 0, -1):
        j.append(j[-1] - came[i][j[-1]])
    return float(best.max()) / n, np.array(j[::-1])


def compare(reel: np.ndarray, clip: np.ndarray, off: float = 0.0, side: int = 1) -> np.ndarray:
    """How like two sets of signals are, look by look (0 at best). off: the head's usual place is not the same in both. side -1: left is right."""
    c = clip * np.array([side, 1, 1, 1], np.float32) + np.array([off, 0, 0, 0], np.float32)
    s = -(np.abs(reel[:, None] - c[None]) * WEIGH).sum(-1)
    go = lambda x: np.clip(np.gradient(x, axis=0) * 3, -1, 1)  # noqa: E731
    return s - .5 * (np.abs(go(reel)[:, None] - go(c)[None]) * WEIGH).sum(-1)


def _even(t: np.ndarray, n: int) -> np.ndarray:
    """The moments for n frames, without jumps in speed."""
    x = np.interp(np.linspace(0, len(t) - 1, n), np.arange(len(t)), t)
    k = max(1, min(5, n // 6))
    v = np.diff(x, append=x[-1] + (x[-1] - x[-2] if n > 1 else 0))
    v = np.convolve(np.pad(v, k, mode="edge"), np.ones(2 * k + 1) / (2 * k + 1), "valid")
    y = np.concatenate([[0.0], np.cumsum(v[:-1])])
    span = x[-1] - x[0]
    return x[0] + (y * span / y[-1] if y[-1] > 0 else y)


def alike(A: np.ndarray, B: np.ndarray, side: int = 1) -> np.ndarray:
    """How like the changes in two videos are, look by look: the same place and about as much of it (0..1). Two quiet looks are alike too."""
    a, b = A.reshape(len(A), -1), B[:, :, ::side].reshape(len(B), -1)
    x, y = np.linalg.norm(a, axis=1), np.linalg.norm(b, axis=1)
    top = max(1e-3, float(np.quantile(x, .9)))
    x_, y_ = np.maximum(x, .15 * top), np.maximum(y, .15 * top)
    return (a @ b.T + .3 * np.maximum(0, x_[:, None] - x[:, None]) * np.maximum(0, y_[None] - y[None])) / np.maximum(x_[:, None], y_[None]) ** 1.2 / np.minimum(x_[:, None], y_[None]) ** .8


def steady_pace(S: np.ndarray, step: float) -> tuple[float, np.ndarray]:
    """The best place in the clip for something that is done at one speed, as fast as in the reel or slower."""
    n, m = S.shape
    best = (-1e9, np.zeros(n))
    for v in (1.0, 1.25, 1.6, 2.0):
        far = (np.arange(n) * step * v).round().astype(int)
        k = m - far[-1]
        if k < 1:
            continue
        total = sum(S[i, far[i]:far[i] + k] for i in range(n)) / n - .06 * abs(np.log2(v))
        j = int(total.argmax())
        if total[j] > best[0]:
            best = (float(total[j]), j + np.arange(n) * step * v)
    return best


def find(reel: dict, clip: dict, n: int, seconds: float) -> Optional[dict]:
    """Where the clip does what the reel does in a shot of n frames: {t: a moment of the clip for every frame, how: body | moves, sure}. None: nothing to go by."""
    a, b = signals(reel), signals(clip)
    r = clip["rate"]
    pick = max(1, round(reel["rate"] / 10))
    step = r * pick / reel["rate"]
    if a is not None and b is not None and np.ptp(a[:, 0]) + np.ptp(a[:, 2]) > .5:
        ways = []
        for side in (1, -1):
            same = alike(reel["moves"], clip["moves"], side)[::pick]
            ways += [(*path(compare(a, b, off, side)[::pick] + ALSO * (same - 1), step, .1), off, side) for off in (-.9, -.6, -.3, 0, .3, .6, .9)]
        got, j, *_ = max(ways, key=lambda w: w[0] - .04 * abs(w[2]) - .05 * (w[3] < 0))
        nothing = max(float(compare(a, np.array([[off, 0, 0, 0]] * 3, np.float32))[:, 1].mean()) for off in np.linspace(-1, 1, 9)) - ALSO
        sure = round(1 - got / nothing, 3)  # how much better than somebody who sits still
        if sure < .2:
            return None
        t = _even(j / r, n)
        return {"t": np.clip(t, 0, seconds - .05), "how": "body", "sure": sure}
    A, B = reel["moves"], clip["moves"]
    if A.sum() / len(A) < .3 or len(B) < 3:
        return None
    # a hand, a thing, a screen: the same movement in the same place
    got, j = max((steady_pace(alike(A, B, side)[::pick] - .04 * (side < 0), step) for side in (1, -1)), key=lambda w: w[0])
    if got < .35:
        return None
    t = np.interp(np.linspace(0, len(j) - 1, n), np.arange(len(j)), j) / r
    return {"t": np.clip(t, 0, seconds - .05), "how": "moves", "sure": round(got, 3)}
