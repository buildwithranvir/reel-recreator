"""Beat / downbeat tracking with beat_this (CPJKU), fallback librosa.

madmom (the usual fallback) does not build on Python 3.11 / Windows, so the fallback is librosa's beat tracker,
which gives no downbeats and is labelled low-confidence in the report.

Confidence: mean sigmoid activation of the beat head at the detected beat frames (beat_this), scaled by tempo
stability (coefficient of variation of inter-beat intervals).
"""

from __future__ import annotations

import bisect
import logging
from pathlib import Path

import numpy as np

from ..device import DeviceInfo, free_gpu_memory
from ..models import BeatsResult, CutBeatOffset
from . import Progress, report

log = logging.getLogger(__name__)

CHECKPOINT = "final0"
FALLBACK_CHECKPOINT = "small0"


def _loads(path: Path) -> bool:
    import torch

    try:
        torch.load(str(path), map_location="cpu", weights_only=False)
        return True
    except Exception as exc:  # truncated / corrupt download
        log.warning("beat_this checkpoint %s is unreadable (%s); moving it aside", path.name, type(exc).__name__)
        path.replace(path.with_name(path.name + ".bad"))
        return False


def pick_checkpoint() -> tuple[str, str]:
    """Return (name, local path). final0 is the paper's best model (81 MB) but its host can be slow, so small0
    (8 MB) is used until final0 is cached. Downloads go through a resumable, size-checked downloader."""
    from ..modelstore import beat_this_ckpt, ensure_beat_this

    for name in (CHECKPOINT, FALLBACK_CHECKPOINT):
        p = beat_this_ckpt(name)
        if p.is_file() and _loads(p):
            return name, str(p)
    p = ensure_beat_this(FALLBACK_CHECKPOINT)
    return FALLBACK_CHECKPOINT, str(p)


def _bpm(beats: np.ndarray) -> tuple[float, float]:
    if len(beats) < 3:
        return 0.0, 1.0
    ioi = np.diff(beats)
    med = float(np.median(ioi))
    cv = float(np.std(ioi) / med) if med > 0 else 1.0
    return (60.0 / med if med > 0 else 0.0), cv


def _beat_this(audio: Path, dev: DeviceInfo) -> BeatsResult:
    import soundfile as sf
    import torch
    from beat_this.inference import Audio2Frames
    from beat_this.model.postprocessor import Postprocessor

    signal, sr = sf.read(str(audio), dtype="float32", always_2d=True)
    device = "cuda" if dev.kind == "cuda" else "cpu"
    ckpt, ckpt_path = pick_checkpoint()
    a2f = Audio2Frames(checkpoint_path=ckpt_path, device=device, float16=False)
    beat_logits, down_logits = a2f(signal, sr)
    beats, downbeats = Postprocessor(type="minimal")(beat_logits, down_logits)
    act = torch.sigmoid(beat_logits).cpu().numpy()
    del a2f
    free_gpu_memory()

    beats = np.asarray(beats, dtype=np.float64)
    downbeats = np.asarray(downbeats, dtype=np.float64)
    idx = np.clip(np.round(beats * 50).astype(int), 0, len(act) - 1) if len(beats) else np.array([], int)
    mean_act = float(act[idx].mean()) if len(idx) else 0.0
    bpm, cv = _bpm(beats)
    stability = float(np.clip(1.0 - cv * 3, 0.0, 1.0))
    conf = mean_act * (0.5 + 0.5 * stability) if len(beats) >= 4 else 0.1
    notes = [f"beat_this {ckpt} on {device}, minimal post-processing (no DBN)."]
    if ckpt != CHECKPOINT:
        notes.append(f"Used the smaller '{ckpt}' checkpoint because '{CHECKPOINT}' is not cached yet "
                     "(`reelforge models download`).")
    if len(beats) < 4:
        notes.append("Fewer than 4 beats found: the music stem may have no clear pulse.")
    if cv > 0.15:
        notes.append(f"Tempo unstable (IOI CV {cv:.2f}); BPM is a median estimate.")
    return BeatsResult(engine=f"beat_this ({ckpt})", beats=[round(float(b), 4) for b in beats],
                       downbeats=[round(float(b), 4) for b in downbeats], bpm=round(bpm, 2),
                       confidence=round(float(conf), 3), notes=notes)


def _librosa(audio: Path) -> BeatsResult:
    import librosa

    y, sr = librosa.load(str(audio), sr=22050, mono=True)
    _tempo, frames = librosa.beat.beat_track(y=y, sr=sr, units="frames")
    beats = librosa.frames_to_time(frames, sr=sr)
    bpm, cv = _bpm(np.asarray(beats))
    return BeatsResult(engine="librosa (fallback)", beats=[round(float(b), 4) for b in beats], downbeats=[],
                       bpm=round(bpm, 2), confidence=0.3,
                       notes=["beat_this unavailable; librosa fallback used. No downbeats; confidence is a fixed "
                              "low value because librosa gives no per-beat activation."])


def track_beats(audio: Path, dev: DeviceInfo, progress: Progress = None) -> BeatsResult:
    report(progress, 0.1, "beat_this")
    try:
        res = _beat_this(audio, dev)
    except Exception as exc:
        log.warning("beat_this failed (%s); falling back to librosa", exc)
        report(progress, 0.5, "librosa fallback")
        res = _librosa(audio)
        res.notes.insert(0, f"beat_this error: {type(exc).__name__}: {exc}")
    report(progress, 1.0, f"{len(res.beats)} beats, {res.bpm:.1f} BPM")
    return res


def cut_beat_offsets(cut_times: list[float], beats: list[float], downbeats: list[float]) -> list[CutBeatOffset]:
    out: list[CutBeatOffset] = []
    bs = sorted(beats)
    dset = set(round(d, 3) for d in downbeats)
    for t in cut_times:
        if not bs:
            out.append(CutBeatOffset(cut_time=t, beat_time=None, offset_ms=None))
            continue
        i = bisect.bisect_left(bs, t)
        cands = [bs[j] for j in (i - 1, i) if 0 <= j < len(bs)]
        nb = min(cands, key=lambda b: abs(b - t))
        out.append(CutBeatOffset(cut_time=round(t, 4), beat_time=nb, offset_ms=round((t - nb) * 1000, 1),
                                 on_downbeat=round(nb, 3) in dset))
    return out


def summarize_offsets(offsets: list[CutBeatOffset], window_ms: float = 50.0) -> str:
    valid = [o for o in offsets if o.offset_ms is not None]
    if not valid:
        return "No beats available to compare cuts against."
    near = sum(1 for o in valid if abs(o.offset_ms or 0) <= window_ms)
    return f"{near} of {len(valid)} cuts within {window_ms:.0f} ms of a beat"
