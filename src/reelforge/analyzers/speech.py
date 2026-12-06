"""Speech-to-text with faster-whisper on the vocals stem: word timestamps, language auto-detect.

Hinglish note: Whisper has no "Hinglish" language; mixed Hindi/English speech is detected as `hi` or `en`, and
Hindi words may come back in Devanagari or romanised. The report states the detected language and its
probability so the user can judge.
"""

from __future__ import annotations

import logging
import math
from pathlib import Path

from ..device import DeviceInfo, Mode, add_cuda_dll_dirs, free_gpu_memory, whisper_choice
from ..models import SpeechSegment, TranscriptResult, Word
from ..paths import models_dir
from . import Progress, report

log = logging.getLogger(__name__)


def load_whisper(mode: Mode, dev: DeviceInfo):
    add_cuda_dll_dirs()
    from faster_whisper import WhisperModel

    name, device, compute = whisper_choice(mode, dev)
    root = models_dir() / "whisper"
    def make(dev_: str, comp: str):
        try:  # cached weights: no network call at all
            return WhisperModel(name, device=dev_, compute_type=comp, download_root=str(root), local_files_only=True)
        except Exception as exc:
            if "local" not in str(exc).lower() and "not found" not in str(exc).lower() and "snapshot" not in str(exc).lower():
                raise
            log.info("Whisper %s not cached; downloading once", name)
            return WhisperModel(name, device=dev_, compute_type=comp, download_root=str(root))

    try:
        return make(device, compute), name, device
    except Exception as exc:
        if device == "cuda":
            log.warning("faster-whisper on CUDA failed (%s); using CPU int8", exc)
            return make("cpu", "int8"), name, "cpu"
        raise


def transcribe(vocals: Path, dev: DeviceInfo, mode: Mode, progress: Progress = None,
               duration: float | None = None) -> TranscriptResult:
    report(progress, 0.05, "loading Whisper")
    model, name, device = load_whisper(mode, dev)
    report(progress, 0.2, f"transcribing with {name} on {device}")
    segments_iter, info = model.transcribe(
        str(vocals), word_timestamps=True, vad_filter=True, beam_size=5 if mode == "full" else 1,
        condition_on_previous_text=False,
    )
    segments: list[SpeechSegment] = []
    for seg in segments_iter:
        words = [Word(start=round(w.start, 3), end=round(w.end, 3), text=w.word.strip(),
                      probability=round(w.probability, 3)) for w in (seg.words or []) if w.word.strip()]
        segments.append(SpeechSegment(start=round(seg.start, 3), end=round(seg.end, 3), text=seg.text.strip(),
                                      avg_logprob=round(seg.avg_logprob, 3),
                                      no_speech_prob=round(seg.no_speech_prob, 3), words=words))
        if duration:
            report(progress, 0.2 + 0.8 * min(1.0, seg.end / duration), seg.text.strip()[:40])
    del model
    free_gpu_memory()

    words = [w for s in segments for w in s.words]
    conf = sum(w.probability for w in words) / len(words) if words else 0.0
    notes = [f"faster-whisper {name} on {device}; VAD filter on."]
    if info.language in ("hi", "ur") or (info.language == "en" and info.language_probability < 0.8):
        notes.append("Possible Hindi/Hinglish speech: Whisper may mix Devanagari and romanised spellings.")
    if not segments:
        notes.append("No speech found in the vocals stem.")
    if segments:
        lp = sum(s.avg_logprob for s in segments) / len(segments)
        notes.append(f"Mean segment log-prob {lp:.2f} (≈ per-token probability {math.exp(lp):.2f}).")
    report(progress, 1.0, f"{len(words)} words ({info.language})")
    return TranscriptResult(model=name, language=info.language, language_probability=round(info.language_probability, 3),
                            segments=segments, confidence=round(conf, 3), notes=notes)
