"""How a creator edits, measured: how often the picture changes, how much is face, graphics, screen recording or footage, how long each stays, and the look.

Only the style is taken: numbers and colours. No picture, sound or word of theirs is ever used.
"""
from __future__ import annotations

import json
import logging
import subprocess
from pathlib import Path

import numpy as np

from .. import ffmpeg
from ..paths import models_dir

log = logging.getLogger(__name__)
W, H, FPS = 320, 180, 5
KINDS = ("face", "graphic", "screen", "footage")


def frames(p: Path, W: int = W, H: int = H):
    """Small pictures, FPS a second, one after the other: a long video never lies in memory."""
    cmd = [ffmpeg.require("ffmpeg"), "-v", "error", "-threads", "4", "-i", str(p), "-an", "-vf", f"fps={FPS},scale={W}:{H}:force_original_aspect_ratio=decrease,pad={W}:{H}:-1:-1", "-pix_fmt", "bgr24", "-f", "rawvideo", "-"]
    with subprocess.Popen(cmd, stdout=subprocess.PIPE, creationflags=ffmpeg._CREATE_NO_WINDOW) as r:
        while len(b := r.stdout.read(W * H * 3)) == W * H * 3:
            yield np.frombuffer(b, np.uint8).reshape(H, W, 3)


def _faces(W: int = W, H: int = H):
    import cv2
    f = next(iter((models_dir() / "yunet").glob("*.onnx")), None)
    return cv2.FaceDetectorYN.create(str(f), "", (W, H), 0.7) if f else None


def kind_of(img: np.ndarray, find) -> tuple[str, bool]:
    """(what is on screen, whether the speaker sits in a corner of it)"""
    import cv2
    face = 0.0
    if find is not None:
        _, L = find.detect(img)
        if L is not None:
            face = max(float(q[3]) for q in L) / min(img.shape[:2])  # how tall the largest face is
    if face > 0.2:
        return "face", False
    g = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY).astype(np.int16)
    edge = np.abs(np.diff(g, axis=1))[:-1] + np.abs(np.diff(g, axis=0))[:, :-1]
    # flat: neighbours are nearly the same. A drawn ground is flat, a filmed one has grain and texture, a screen is flat but full of lines
    flat, lines = float((edge <= 3).mean()), float((edge > 40).mean())
    corner = 0.05 < face <= 0.2
    if flat > 0.72 and lines < 0.075:
        return "graphic", corner
    if flat > 0.5:
        return "screen", corner
    return "footage", False


def _hex(bgr) -> str:
    return "#{:02x}{:02x}{:02x}".format(*(int(round(v)) for v in bgr[::-1]))


def measure(p: Path, tell=lambda k: None, seconds: float = 0, tall: bool = False) -> dict:
    """tall: an upright reel. It is looked at upright: with black bars at its sides it would count as graphics."""
    import cv2
    size = (H, W) if tall else (W, H)
    find = _faces(*size)
    kinds: list[str] = []
    corner = n = 0
    cuts: list[float] = []
    past: list[float] = []
    before = None
    light: list[float] = []
    hues = np.zeros(180)
    tones: dict[int, list] = {}
    for n, img in enumerate(frames(p, *size), 1):
        small = cv2.resize(img, (36, 64) if tall else (64, 36), interpolation=cv2.INTER_AREA).astype(np.int16)
        if before is not None:
            d = float(np.abs(small - before).mean())
            usual = float(np.median(past[-25:])) if past else 0.0
            if d > max(14.0, usual * 5) and (not cuts or n / FPS - cuts[-1] > 0.5):
                cuts.append(n / FPS)
            past.append(d)
        before = small
        if n % FPS == 1:  # what it is: once a second
            k, c = kind_of(img, find)
            kinds.append(k)
            corner += c
            if k == "graphic":
                hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
                light.append(float(np.median(hsv[..., 2])))
                m = (hsv[..., 1] > 130) & (hsv[..., 2] > 130)
                if 0.002 < m.mean() < 0.4:
                    h = hsv[..., 0][m]
                    hues += np.bincount(h, minlength=180) / len(h)
                    top = int(np.bincount(h // 10, minlength=18).argmax())
                    tones.setdefault(top, []).append(np.median(img[m & (hsv[..., 0] // 10 == top)], axis=0))
            if seconds:
                tell(min(1.0, n / FPS / seconds))
    total = max(1, len(kinds))
    # one odd second inside a stretch is a mistake of the eye, not a change
    calm = [max(set(w := kinds[max(0, i - 1):i + 2]), key=w.count) if len(kinds) > 2 else k for i, k in enumerate(kinds)]
    runs: list[list] = []
    for k in calm:
        if runs and runs[-1][0] == k:
            runs[-1][1] += 1
        else:
            runs.append([k, 1])
    stays = {k: round(float(np.median([r[1] for r in runs if r[0] == k])), 1) for k in KINDS if any(r[0] == k for r in runs)}
    accent = _hex(np.median(tones[max(tones, key=lambda t: len(tones[t]))], axis=0)) if tones else None
    sec = n / FPS
    return {"seconds": round(sec, 1), "cut_every": round(sec / (len(cuts) + 1), 1), "share": {k: round(calm.count(k) / total, 3) for k in KINDS}, "stays": stays,
            "graphic_every": round(sec / g, 1) if (g := sum(r[0] == "graphic" for r in runs)) else None, "corner": round(corner / total, 3),
            "mode": None if not light else "dark" if float(np.median(light)) < 110 else "light", "accent": accent}


def blend(styles: list[dict]) -> dict:
    """Several creators as one: the middle of their numbers. How much is face only counts for those who show one."""
    if not styles:
        return {}
    mid = lambda k: (lambda v: round(float(np.median(v)), 1) if v else None)([s[k] for s in styles if s.get(k)])
    talk = [s for s in styles if s["share"]["face"] > 0.05] or styles
    share = {k: float(np.mean([s["share"][k] for s in talk])) for k in KINDS}
    whole = sum(share.values()) or 1
    dark = [s["mode"] for s in styles if s.get("mode")]
    return {"cut_every": mid("cut_every"), "graphic_every": mid("graphic_every"), "share": {k: round(v / whole, 3) for k, v in share.items()},
            "stays": {k: round(float(np.median(v)), 1) for k in KINDS if (v := [s["stays"][k] for s in styles if k in s["stays"]])},
            "corner": round(float(np.mean([s["corner"] for s in talk])), 3), "mode": max(set(dark), key=dark.count) if dark else None}


def save(f: Path, s: dict) -> None:
    f.parent.mkdir(parents=True, exist_ok=True)
    t = f.with_name(f.name + ".tmp")
    t.write_text(json.dumps(s), encoding="utf-8")
    t.replace(f)


def load(f: Path) -> dict | None:
    try:
        return json.loads(f.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
