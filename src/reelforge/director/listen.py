"""Hears a clip: every word with its time, also the "um"s, and how loud each hundredth of a second is, so that cuts can fall where it is quiet."""
from __future__ import annotations

import json
import logging
import re
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from .. import ffmpeg
from ..device import detect_device, free_gpu_memory
from ..errors import ReelForgeError
from . import doing

log = logging.getLogger(__name__)
RATE, STEP = 16000, 0.01  # sound for the ears; one loudness value per STEP seconds
# Whisper tidies speech by itself. Shown an untidy start, it writes down what was really said.
UNTIDY = "Umm, so, uh, I was, I was thinking, like, hmm... let me, let me say that again. Uh, okay."

VERSION = 10  # a clip heard by an older version is heard again
# the same for speech that goes from Hindi to English and back: without it half of the Hindi is translated instead of written down
MIXED = "Umm, so, तो मैं, मैं basically ये model run करता हूँ, uh, let me say that again. ठीक है, okay, so इसको download करो."
# names every video about AI is full of, put right after listening. Told to the ears beforehand they do harm: whole sentences were made up
SURE = ["ChatGPT", "Ollama", "OpenAI", "DeepSeek", "Midjourney", "GitHub", "YouTube", "Instagram", "WhatsApp"]
REAL = {"llama", "openly", "instagrams"}  # words of their own that look like one of them


@dataclass
class Said:
    text: str
    a: float
    b: float
    sure: float = 1.0
    id: str = ""  # where in the recording it was said, "clip:second"; given when the video is cut


@dataclass
class Heard:
    words: list[Said]
    loud: np.ndarray = field(repr=False)  # dB per STEP
    language: str = "en"
    seconds: float = 0
    other: list[list[str]] = field(default_factory=list)  # [what is written down, what a second model heard there]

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
        doing.say("Loading the speech model", by="Whisper")
        self.model, self.name, self.device = load_whisper(mode, detect_device())

    def __enter__(self) -> "Ears":
        return self

    def __exit__(self, *_) -> None:
        self.model = None
        free_gpu_memory()

    def hear(self, p: Path, names: list[str] = (), tell=lambda k: None) -> Heard:
        """names: words that must be spelled right (tools, brands)."""
        doing.say("Listening", p.name, by="Whisper")
        doing.now("taking the sound out of the video")
        a = sound(p)
        sec = len(a) / RATE
        listen = lambda **k: self.model.transcribe(a, word_timestamps=True, vad_filter=True, vad_parameters={"min_silence_duration_ms": 500, "speech_pad_ms": 250}, beam_size=5, condition_on_previous_text=False, **k)
        doing.now("finding out where you talk and in which language", 0, round(sec))
        parts, info = listen(initial_prompt=UNTIDY)  # nothing is worked out before the parts are read
        if info.language in ("hi", "ur", "pa"):
            parts, info = listen(initial_prompt=MIXED, language="hi")
        words = []
        for s in parts:
            for w in s.words or []:
                if not w.word.strip():
                    continue
                if words and not w.word.startswith(" ") and re.match(r"[-'’.]\w", w.word):  # "Wi" and "-Fi" are one word
                    words[-1] = Said(words[-1].text + w.word.strip(), words[-1].a, round(w.end, 3), min(words[-1].sure, round(w.probability, 3)))
                else:
                    words.append(Said(w.word.strip(), round(w.start, 3), round(w.end, 3), round(w.probability, 3)))
            doing.now(f"heard: “{s.text.strip()[-110:]}”", round(min(s.end, sec)), round(sec))
            tell(min(1.0, s.end / sec))
        doing.result(f"{len(words)} words heard")
        h = Heard(spell(words, list(names)), loudness(a), info.language, sec)
        for _ in range(4):  # a word that was cut shorter may turn out to be nothing but the room
            was = [(w.text, w.a, w.b) for w in h.words]
            if [(w.text, w.a, w.b) for w in settle(h).words] == was:
                break
        return h


    def again(self, p: Path, language: str) -> str:
        """The clip once more, plainly and with even loudness: only what is said, to compare with."""
        doing.say("Listening a second time, to find misheard words", p.name, by="Whisper")
        a = even(sound(p))
        mixed = language in ("hi", "ur", "pa")
        parts, _ = self.model.transcribe(a, language="hi" if mixed else language, initial_prompt=MIXED if mixed else UNTIDY, vad_filter=True, beam_size=5, condition_on_previous_text=False)
        return " ".join(s.text.strip() for s in parts)


def even(a: np.ndarray) -> np.ndarray:
    """Without the rumble of the room, and always equally loud."""
    from scipy.signal import butter, sosfilt
    a = sosfilt(butter(4, 80, "hp", fs=RATE, output="sos"), a).astype(np.float32)
    return a * min(20.0, 0.12 / (float(np.sqrt((a ** 2).mean())) + 1e-6))


def differ(words: list[str], other: list[str]) -> list[list[str]]:
    """Where two hearings are not the same: [[this one, the other one], ...], short places only."""
    from difflib import SequenceMatcher
    flat = lambda w: re.sub(r"[^\w\u0900-\u0963]", "", w).lower()
    A, B = [w for w in words if flat(w)], [w for w in other if flat(w)]
    out = []
    for how, a, b, c, d in SequenceMatcher(None, [flat(w) for w in A], [flat(w) for w in B], autojunk=False).get_opcodes():
        if how == "replace" and b - a <= 5 and d - c <= 5:
            out.append([" ".join(A[a:b]), " ".join(B[c:d])])
    return out


def hindi(w: str) -> bool:
    return bool(re.search(r"[\u0900-\u097f]", w))


def cased(t: str, names: list[str]) -> str:
    """A name written in small letters after it was turned from Hindi: "github" is GitHub."""
    m = re.fullmatch(r"(\W*)(.*?)(\W*)", t)
    known = {k.lower(): k for k in [*names, *SURE]}
    w = m[2].lower()
    if n := known.get(w):
        return m[1] + n + m[3]
    for end in ("pe", "e"):  # "GitHub pe", said in one breath
        if w.endswith(end) and len(w) > 6 and (n := known.get(w[:-len(end)])):
            return f"{m[1]}{n} pe{m[3]}"
    return t


def spell(words: list[Said], names: list[str]) -> list[Said]:
    """Names of tools as they are written: "TagGPT", "O-Lama" and "chat GPT" are nobody's names."""
    from rapidfuzz import fuzz
    flat = lambda x: re.sub(r"[^a-z0-9]", "", x.lower())
    known = {flat(n): n for n in [*SURE, *names] if len(flat(n)) >= 5}
    out, i = [], 0
    while i < len(words):
        for n in (2, 1):
            part = words[i:i + n]
            t = "".join(flat(w.text) for w in part)
            if len(part) < n or len(t) < 5 or t in REAL or n == 2 and any(hindi(w.text) or re.search(r"[.!?,]$", w.text) for w in part[:1]):
                continue
            best = max(known, key=lambda k: fuzz.ratio(t, k), default="")
            k = fuzz.ratio(t, best) if best else 0
            if k == 100 or n == 1 and k >= 86 or n == 2 and k >= 90 or best == "chatgpt" and t.endswith("gpt") and len(t) < 9 and k >= 55:
                end = re.search(r"['’]s\W*$|[^\w]*$", part[-1].text)[0]
                out.append(Said(known[best] + end, part[0].a, part[-1].b, min(w.sure for w in part)))
                i += n
                break
        else:
            out.append(words[i])
            i += 1
    return out


def settle(h: Heard) -> Heard:
    """Whisper often dates the first word after a silence into the silence, and sometimes hears words where there are none. The sound itself knows better."""
    on = h.loud > h.quiet
    talk = float(np.percentile(h.loud, 85)) if len(h.loud) else -20.0
    tops = [float(h.level(w.a, w.b).max()) for w in h.words if h.level(w.a, w.b).size]
    talk = max(talk, float(np.median(tops)) - 1) if tops else talk  # in a clip that is mostly silence only the words themselves tell how loud the voice is
    out: list[Said] = []
    for i, w in enumerate(h.words):
        lo, hi = int(w.a / STEP), max(int(w.a / STEP) + 1, int(w.b / STEP))
        nxt = h.words[i + 1] if i + 1 < len(h.words) else None
        rustle = nxt is not None and (nxt.a - w.b > 0.8 or w.b - w.a > 1.2) and h.loud[lo:hi].size and float(h.loud[lo:hi].max()) < talk - 8  # a chair, a hand: louder than the room, much quieter than the voice
        if not on[lo:hi].size or on[lo:hi].mean() < 0.25 or rustle:  # nobody talks there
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
        if w.b - w.a > 0.8:  # silence written into a word: it ends where its sound ends
            k, z = int(w.a / STEP), int(w.b / STEP)
            while k < z - 30 and on[k:k + 30].any():
                k += 1
            if k < z - 30:
                w.b = round(max(w.a + 0.1, k * STEP + 0.05), 3)
        # a word glued to the line before, in the other language, whose sound really lies right before the next word
        if nxt and out and nxt.a - w.b > 1.5 and hindi(w.text) != hindi(out[-1].text):
            z = int(nxt.a / STEP)
            free = np.flatnonzero(on[max(0, z - 80):z])
            if len(free) >= 6:
                w.a, w.b = round((max(0, z - 80) + int(free[0])) * STEP, 3), nxt.a
        out.append(w)
    h.words = out
    return h


def save(h: Heard, f: Path) -> None:
    f.parent.mkdir(parents=True, exist_ok=True)
    tmp = f.with_name(f.name + ".tmp")
    tmp.write_text(json.dumps({"language": h.language, "seconds": h.seconds, "words": [[w.text, w.a, w.b, w.sure] for w in h.words], "other": h.other, "loud": [int(x) for x in np.round(h.loud * 2)]}, ensure_ascii=False), encoding="utf-8")
    tmp.replace(f)


def load(f: Path) -> Heard | None:
    try:
        d = json.loads(f.read_text(encoding="utf-8"))
        return Heard([Said(*w) for w in d["words"]], np.array(d["loud"], float) / 2, d["language"], d["seconds"], d.get("other", []))
    except (OSError, ValueError, KeyError, TypeError):
        return None
