"""A calm beat to lie under a voice. Every sound in it is worked out here, so it belongs to nobody else and can be used anywhere."""
from __future__ import annotations

import hashlib
from pathlib import Path

import numpy as np

SR = 48000
BARS = 32
# four chords each, as steps above the key
WAYS = (
    ((0, 7, 12, 16, 23), (-3, 4, 12, 16, 19), (-7, 5, 9, 12, 16), (-5, 2, 11, 14, 19)),
    ((-3, 9, 12, 16, 19), (-7, 5, 9, 16, 21), (0, 7, 12, 14, 16), (-5, 7, 11, 14, 16)),
    ((-7, 5, 9, 12, 16), (-5, 7, 11, 14, 17), (-8, 4, 11, 14, 19), (-3, 9, 12, 16, 19)),
    ((0, 7, 11, 14, 16), (-7, 5, 9, 12, 16), (-3, 7, 12, 16, 19), (-7, 5, 9, 12, 14)),
)
SPEEDS = (80, 84, 88, 92)


def _note(f: float, seconds: float, soft: float = 3.0, bright: float = 1.0) -> np.ndarray:
    """An electric piano, more or less: the upper tone dies away first."""
    t = np.arange(round(seconds * SR)) / SR
    x = np.sin(2 * np.pi * f * t + 0.9 * bright * np.exp(-t * 5) * np.sin(4 * np.pi * f * t))
    return x * np.exp(-t * soft) * np.clip(t / 0.006, 0, 1) * np.clip((seconds - t) / 0.03, 0, 1)


def _kick() -> np.ndarray:
    t = np.arange(round(0.32 * SR)) / SR
    return np.sin(2 * np.pi * np.cumsum(46 + 70 * np.exp(-t / 0.022)) / SR) * np.exp(-t / 0.1) * np.clip(t / 0.002, 0, 1) * np.clip((0.32 - t) / 0.03, 0, 1)


def _air(rng: np.random.Generator, seconds: float, fade: float, rough: int) -> np.ndarray:
    """A short breath of noise. rough: how many samples it is smoothed over and the smooth part taken away, so a small number is a thin sound."""
    n = round(seconds * SR)
    x = rng.normal(0, 1, n + rough)
    x = x[:n] - np.convolve(x, np.ones(rough) / rough, "same")[:n]
    t = np.arange(n) / SR
    return x * np.exp(-t / fade) * np.clip(t / 0.001, 0, 1) * np.clip((seconds - t) / 0.01, 0, 1) * 0.4


def loop(seed: int) -> np.ndarray:
    """About a minute and a half that runs into its own beginning without a seam. Another seed: another key, speed, chords and tune."""
    rng = np.random.default_rng(seed)
    beat = round(SR * 60 / SPEEDS[rng.integers(len(SPEEDS))])
    key = 130.81 * 2 ** (int(rng.integers(-4, 5)) / 12)
    way = WAYS[rng.integers(len(WAYS))]
    swing = float(rng.uniform(0.08, 0.16))  # the second half of a beat comes a little late, like a hand would play it
    out = np.zeros(beat * 4 * BARS)
    f = lambda step: key * 2 ** (step / 12)

    def put(x: np.ndarray, at: float, loud: float) -> None:
        """at: in beats from the beginning. What rings over the end is heard at the beginning."""
        i = round(at * beat) % len(out)
        n = min(len(x), len(out) - i)
        out[i:i + n] += x[:n] * loud
        out[:len(x) - n] += x[n:] * loud

    kick, half = _kick(), 0.5 + swing
    tune = [(float(rng.choice([0, 1, 2, 3])) + float(rng.choice([0, half])), int(rng.integers(1, 5))) for _ in range(5)]
    for bar in range(BARS):
        part, t, chord = bar // 4 % 8, bar * 4, way[bar % 4]
        for k, s in enumerate(chord[1:]):
            put(_note(f(s), 4.6 * beat / SR, 0.95, 0.6), t + k * 0.03, 0.105)
            if part % 2:
                put(_note(f(s), 1.1, 3.2, 0.5), t + 2 + half, 0.05)
        low = f(chord[0]) / 2
        put(_note(low, 1.3, 1.6, 0.15), t, 0.26)
        if part not in (0, 4):  # the first bars and the middle stay open: only chords, bass and a thin hat
            put(_note(low, 0.7, 2.4, 0.15), t + 2 + half, 0.17)
            put(kick, t, 0.42)
            put(kick, t + 2 + (half if bar % 2 else 0), 0.34)
            for q in (1, 3):
                put(_air(rng, 0.2, 0.05, 24), t + q, 0.24)
        for q in range(8):
            put(_air(rng, 0.06, 0.012, 4), t + q // 2 + (half if q % 2 else 0), (0.12 if q % 2 else 0.07) * float(rng.uniform(0.75, 1.1)))
        if part in (2, 3, 6):
            for at, k in tune[:3 + bar % 3]:
                put(_note(f(chord[k] + 12), 1.4, 2.6, 0.8), t + at, 0.06)
    return (out / np.abs(out).max() * 0.7).astype(np.float32)


def seed(clips: list[Path], version: int = 0) -> int:
    """The same clips keep their beat, also when something in the video is changed later."""
    return int(hashlib.sha1("|".join([*(c.name for c in clips), str(version)]).encode()).hexdigest()[:8], 16)


def write(out: Path, seed: int) -> Path:
    import soundfile as sf

    sf.write(str(out), loop(seed), SR)
    return out
