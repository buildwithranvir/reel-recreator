"""Sound effects, made here (no sound packs): a whoosh under whips, swipes and spins, a soft hit under flashes, a deep boom
where a speed ramp lands. Mixed under the song, never over it."""
from __future__ import annotations

from pathlib import Path

import numpy as np

SR = 44100


def _lowpass(x: np.ndarray, cut: np.ndarray) -> np.ndarray:
    """One-pole low-pass with a cutoff (Hz) that may change every sample."""
    a = 1 - np.exp(-2 * np.pi * np.asarray(cut, np.float64) / SR)
    a = np.broadcast_to(a, x.shape)
    y, out = 0.0, np.empty_like(x)
    for i in range(len(x)):  # short sounds: a plain loop is fast enough
        y += a[i] * (x[i] - y)
        out[i] = y
    return out


def whoosh(seconds: float = .42, seed: int = 0) -> np.ndarray:
    n = int(seconds * SR)
    t = np.linspace(0, 1, n)
    noise = np.random.default_rng(seed).normal(0, 1, n)
    cut = 300 + 5200 * np.sin(np.pi * t) ** 2  # the air opens up and closes again as it passes
    body = _lowpass(noise, cut) - .6 * _lowpass(noise, cut * .25)
    env = np.sin(np.pi * t ** .8) ** 2
    out = body * env
    return (out / (np.abs(out).max() + 1e-9) * .9).astype(np.float32)


def hit(seconds: float = .5, seed: int = 1) -> np.ndarray:
    n = int(seconds * SR)
    t = np.arange(n) / SR
    noise = np.random.default_rng(seed).normal(0, 1, n)
    snap = (noise - _lowpass(noise, 1800)) * np.exp(-t / .012)  # bright, short
    tail = _lowpass(noise, 2500) * np.exp(-t / .16) * .35  # and a little room after it
    out = snap + tail
    return (out / (np.abs(out).max() + 1e-9) * .8).astype(np.float32)


def boom(seconds: float = .9) -> np.ndarray:
    n = int(seconds * SR)
    t = np.arange(n) / SR
    f = 38 + 34 * np.exp(-t / .09)  # falls in pitch, like a sub drop
    body = np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-t / .35)
    click = np.random.default_rng(2).normal(0, 1, n) * np.exp(-t / .004) * .3
    out = body + click
    return (out / (np.abs(out).max() + 1e-9)).astype(np.float32)


SOUNDS = {"whoosh": (whoosh, .38, .62), "hit": (hit, .28, 0.0), "boom": (boom, .5, 0.0)}  # (make, loudness, lead: seconds before the moment)


def events(E: dict) -> list[tuple[int, str]]:
    """(frame, sound) for an edit: where the moves are."""
    out = []
    a = 0
    for i, s in enumerate(E["shots"]):
        tr = s.get("tr")
        if i and tr:
            out.append((a, "whoosh" if tr in ("hand", "whipl", "whipr", "whipu", "whipd", "spin", "zoomin", "zoomout") else "hit" if tr == "flash" else None))
        if s.get("ramp") is not None:
            out.append((a + int(s["ramp"]), "boom"))
        a = s["end"]
    return [(f, k) for f, k in out if k]


def mix(song: Path, E: dict, out: Path, level: float = 1.0) -> Path:
    """The song with the effects under it, as a new wav. Returns song itself when there is nothing to add."""
    import soundfile as sf

    ev = events(E)
    if not ev or level <= 0:
        return song
    x, sr = sf.read(str(song), dtype="float32", always_2d=True)
    if sr != SR:
        return song  # the app's songs are 44.1 kHz; anything else stays as it is
    made = {}
    for k, (frame, kind) in enumerate(ev):
        make, loud, lead = SOUNDS[kind]
        if kind not in made:
            made[kind] = make()
        s = made[kind] * loud * level
        at = int((frame / E["fps"] - lead) * SR)
        if at < 0:
            s, at = s[-at:], 0
        end = min(len(x), at + len(s))
        if end > at:
            x[at:end] += s[:end - at, None]
    peak = np.abs(x).max()
    if peak > .98:  # a soft ceiling, never clipping
        x = np.tanh(x / peak * 1.2) / np.tanh(1.2) * .98
    sf.write(str(out), x, SR)
    return out
