"""Hears a clip: every word with its time, also the "um"s, and how loud each hundredth of a second is, so that cuts can fall where it is quiet."""
from __future__ import annotations

import json
import logging
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from .. import ffmpeg
from ..device import detect_device, free_gpu_memory
from ..errors import ReelForgeError

log = logging.getLogger(__name__)
RATE, STEP = 16000, 0.01  # sound for the ears; one loudness value per STEP seconds
# Whisper tidies speech by itself. Shown an untidy start, it writes down what was really said.
UNTIDY = "Umm, so, uh, I was, I was thinking, like, hmm... let me, let me say that again. Uh, okay."


@dataclass
class Said:
    text: str
    a: float
    b: float
    sure: float = 1.0


@dataclass
class Heard:
    words: list[Said]
    loud: np.ndarray = field(repr=False)  # dB per STEP
    language: str = "en"
    seconds: float = 0

    @property
    def floor(self) -> float:
        """How loud the room is when nobody talks."""
        return float(np.percentile(self.loud, 8)) if len(self.loud) else -90.0

    @property
    def quiet(self) -> float:
        """Below this nobody is talking."""
        talk = float(np.percentile(self.loud, 85)) if len(self.loud) else -20.0
        return max(self.floor + 0.3 * (talk - self.floor), talk - 45)

    def level(self, a: float, b: float) -> np.ndarray:
        return self.loud[max(0, int(a / STEP)):max(1, int(b / STEP) + 1)]

    def quietest(self, a: float, b: float) -> tuple[float, float]:
        """(time, loudness) of the quietest 30 ms between a and b."""
        L = self.level(a, b)
        if len(L) < 3:
            return (a + b) / 2, float(L.max()) if len(L) else 0.0
        m = np.convolve(L, np.ones(3) / 3, "valid")
        i = int(np.argmin(m))
        return max(0, int(a / STEP)) * STEP + (i + 1.5) * STEP, float(m[i])


def sound(p: Path) -> np.ndarray:
    r = subprocess.run([ffmpeg.require("ffmpeg"), "-v", "error", "-i", str(p), "-vn", "-ac", "1", "-ar", str(RATE), "-f", "f32le", "-"], capture_output=True, creationflags=ffmpeg._CREATE_NO_WINDOW)
    a = np.frombuffer(r.stdout, np.float32)
    if r.returncode or not len(a):
        raise ReelForgeError(f"{Path(p).name} has no sound that can be read.", "Use a clip in which you talk.")
    return a


def loudness(a: np.ndarray) -> np.ndarray:
    n = int(RATE * STEP)
    a = a[:len(a) // n * n].reshape(-1, n)
    return 20 * np.log10(np.sqrt((a.astype(np.float64) ** 2).mean(1)) + 1e-5)


class Ears:
    """with Ears() as e: e.hear(clip). The model is loaded once for all clips and let go afterwards."""

    def __init__(self, mode: str = "full") -> None:
        from ..analyzers.speech import load_whisper
        self.model, self.name, self.device = load_whisper(mode, detect_device())

    def __enter__(self) -> "Ears":
        return self

    def __exit__(self, *_) -> None:
        self.model = None
        free_gpu_memory()

    def hear(self, p: Path, names: list[str] = (), tell=lambda k: None) -> Heard:
        """names: words that must be spelled right (tools, brands)."""
        a = sound(p)
        sec = len(a) / RATE
        parts, info = self.model.transcribe(a, word_timestamps=True, vad_filter=True, vad_parameters={"min_silence_duration_ms": 500, "speech_pad_ms": 250}, beam_size=5,
                                            condition_on_previous_text=False, initial_prompt=UNTIDY, hotwords=" ".join(names) or None)
        words = []
        for s in parts:
            words += [Said(w.word.strip(), round(w.start, 3), round(w.end, 3), round(w.probability, 3)) for w in s.words or [] if w.word.strip()]
            tell(min(1.0, s.end / sec))
        return settle(Heard(words, loudness(a), info.language, sec))


def settle(h: Heard) -> Heard:
    """Whisper often dates the first word after a silence into the silence, and sometimes hears words where there are none. The sound itself knows better."""
    on = h.loud > h.quiet
    out: list[Said] = []
    for i, w in enumerate(h.words):
        lo, hi = int(w.a / STEP), max(int(w.a / STEP) + 1, int(w.b / STEP))
        nxt = h.words[i + 1] if i + 1 < len(h.words) else None
        if not on[lo:hi].size or on[lo:hi].mean() < 0.25:  # nobody talks there
            k = hi
            while k < len(on) - 3 and not on[k:k + 3].all():
                k += 1
            if nxt is None or k >= int(nxt.b / STEP) - 5:
                log.info("%r was heard in silence at %.2f s", w.text, w.a)
                continue
            if int(nxt.a / STEP) - k >= 6:  # its sound lies free before the next word
                w.a, w.b = round(k * STEP, 3), nxt.a
            else:  # both words were given one stretch: shared by their length
                n = max(1, len(w.text))
                w.a, w.b = round(k * STEP, 3), round(k * STEP + (nxt.b - k * STEP) * n / (n + max(1, len(nxt.text))), 3)
                nxt.a = w.b
        else:
            while lo < hi - 5 and not on[lo:lo + 3].any():
                lo += 1
            w.a = round(max(w.a, lo * STEP), 3)
        out.append(w)
    h.words = out
    return h


def save(h: Heard, f: Path) -> None:
    f.parent.mkdir(parents=True, exist_ok=True)
    tmp = f.with_name(f.name + ".tmp")
    tmp.write_text(json.dumps({"language": h.language, "seconds": h.seconds, "words": [[w.text, w.a, w.b, w.sure] for w in h.words], "loud": [int(x) for x in np.round(h.loud * 2)]}, ensure_ascii=False), encoding="utf-8")
    tmp.replace(f)


def load(f: Path) -> Heard | None:
    try:
        d = json.loads(f.read_text(encoding="utf-8"))
        return Heard([Said(*w) for w in d["words"]], np.array(d["loud"], float) / 2, d["language"], d["seconds"])
    except (OSError, ValueError, KeyError, TypeError):
        return None
