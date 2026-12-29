"""What is heard under an edit: the user's voice, a side clip's own sound, the reel's music, or the reel as it is.

A part: {kind, src, t (where it begins in its file), at (where it begins in the edit), dur}, all in seconds.
  kind: voice (the user) | clip (a side clip with its own sound) | music (goes round when it is too short) | reel (the reel's own sound)
E["level"]: how loud the voice shall be; None = as it is. E["volume"] = {kind: times} is what the user asked for; left out = 1.
"""
from __future__ import annotations

import subprocess
from pathlib import Path

import numpy as np

from .. import ffmpeg

SR = 44100
EDGE = .008  # seconds a part takes to come and go: a hard cut clicks
CLEAR = "highpass=f=75,acompressor=threshold=-21dB:ratio=2.6:attack=8:release=140:makeup=2"  # a phone's voice, evened out


def get(src: str | Path, t: float = 0.0, dur: float | None = None, how: str = "") -> np.ndarray:
    """(n, 2) samples. Nothing when the file has no sound."""
    r = subprocess.run([ffmpeg.require("ffmpeg"), "-v", "error", "-ss", f"{max(0.0, t):.4f}", "-i", str(src), *(["-t", f"{dur:.4f}"] if dur else []), "-vn", *(["-af", how] if how else []),
                        "-ac", "2", "-ar", str(SR), "-f", "f32le", "-"], capture_output=True, creationflags=ffmpeg._CREATE_NO_WINDOW)
    return np.frombuffer(r.stdout, np.float32).reshape(-1, 2).copy()


def loud(x: np.ndarray) -> float:
    """How loud it is where something is heard (0..1)."""
    n = SR // 20
    if len(x) < n:
        return 0.0
    r = np.sqrt((x[:len(x) // n * n].reshape(-1, n * x.shape[1]) ** 2).mean(1))
    return float(np.percentile(r, 85))


def make(E: dict, out: Path) -> Path:
    """All parts as one file, as long as the edit."""
    total = E["shots"][-1]["end"] / E["fps"]
    x = np.zeros((int(round(total * SR)), 2), np.float32)
    vol = E.get("volume") or {}
    parts = [(p, get(p["src"], p["t"], p["dur"], CLEAR if p["kind"] == "voice" and E.get("level", .1) else "")) for p in E["sound"]]
    said = [a for p, a in parts if p["kind"] == "voice" and len(a)]
    even = float(np.clip(E.get("level", .1) / max(1e-4, loud(np.concatenate(said))), .2, 8)) if said and E.get("level", .1) else 1.0
    for p, a in parts:
        n = min(int(round(p["dur"] * SR)), len(x) - int(round(p["at"] * SR)))
        if n <= 0 or not len(a):
            continue
        if p["kind"] == "music" and len(a) < n:
            a = np.concatenate([a] * (n // len(a) + 1))
        a = a[:n] * (even if p["kind"] == "voice" else 1.0) * p.get("gain", 1.0) * vol.get(p["kind"], 1.0)
        k = min(int(EDGE * SR), len(a) // 2)
        if k:
            up = np.linspace(0, 1, k, dtype=np.float32)[:, None]
            a[:k] *= up
            a[-k:] *= up[::-1]
        at = int(round(p["at"] * SR))
        x[at:at + len(a)] += a
    peak = float(np.abs(x).max()) if len(x) else 0.0
    if peak > .98:
        x = np.tanh(x / peak * 1.2) / np.tanh(1.2) * .98
    import soundfile as sf

    out.parent.mkdir(parents=True, exist_ok=True)
    sf.write(str(out), x, SR)
    return out
