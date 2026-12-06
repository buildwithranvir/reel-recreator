"""Source separation with Demucs htdemucs: vocals, drums, bass, other; music = drums + bass + other.

Separation quality cannot be measured without ground truth, so the result reports vocal activity and
energy ratios (useful to decide whether a reel has speech at all), not an accuracy figure.
"""

from __future__ import annotations

import logging
from pathlib import Path

import numpy as np
import soundfile as sf

from ..device import DeviceInfo, Mode, free_gpu_memory
from ..models import StemsResult
from . import Progress, report

log = logging.getLogger(__name__)

MODEL_NAME = "htdemucs"
STEMS = ("drums", "bass", "other", "vocals")


def load_model():  # pragma: no cover - exercised by slow tests
    from demucs.pretrained import get_model

    from ..paths import offline_first

    model = offline_first(lambda: get_model(MODEL_NAME), "htdemucs")
    model.eval()
    return model


def _rms_db(x: np.ndarray) -> float:
    return float(20 * np.log10(np.sqrt(np.mean(np.square(x))) + 1e-12))


def separate(original_wav: Path, stems_dir: Path, dev: DeviceInfo, mode: Mode, progress: Progress = None) -> StemsResult:
    import torch
    from demucs.apply import apply_model

    stems_dir.mkdir(parents=True, exist_ok=True)
    audio, sr = sf.read(str(original_wav), dtype="float32", always_2d=True)  # (n, ch)
    report(progress, 0.05, "loading htdemucs")
    model = load_model()
    if sr != model.samplerate:
        raise ValueError(f"expected {model.samplerate} Hz input, got {sr}")
    wav = torch.from_numpy(audio.T.copy())
    if wav.shape[0] == 1:
        wav = wav.repeat(2, 1)
    wav = wav[:2]

    ref = wav.mean(0)
    mean, std = ref.mean(), ref.std() + 1e-8
    x = ((wav - mean) / std)[None]

    device = dev.torch_device if dev.kind != "mps" else "cpu"  # demucs on MPS is unreliable
    shifts = 0 if mode == "fast" else 1
    report(progress, 0.15, f"separating on {device} (shifts={shifts})")
    with torch.no_grad():
        try:
            out = apply_model(model, x, device=device, shifts=shifts, split=True, overlap=0.25, progress=False)[0]
        except torch.cuda.OutOfMemoryError:  # type: ignore[attr-defined]
            log.warning("CUDA OOM in demucs; retrying on CPU")
            free_gpu_memory()
            out = apply_model(model, x, device="cpu", shifts=0, split=True, overlap=0.25, progress=False)[0]
    out = out * std + mean
    report(progress, 0.85, "writing stems")

    paths: dict[str, str] = {}
    arrays: dict[str, np.ndarray] = {}
    for i, name in enumerate(model.sources):
        arr = out[i].cpu().numpy().T
        arrays[name] = arr
        p = stems_dir / f"{name}.wav"
        sf.write(str(p), arr, sr, subtype="PCM_16")
        paths[name] = str(p)
    music = arrays["drums"] + arrays["bass"] + arrays["other"]
    music_path = stems_dir / "music.wav"
    sf.write(str(music_path), np.clip(music, -1.0, 1.0), sr, subtype="PCM_16")

    del model, out
    free_gpu_memory()

    vocals = arrays["vocals"].mean(axis=1)
    win = int(sr * 0.1)
    n = len(vocals) // win
    activity = 0.0
    if n:
        frames = vocals[: n * win].reshape(n, win)
        db = 20 * np.log10(np.sqrt(np.mean(frames**2, axis=1)) + 1e-12)
        activity = float(np.mean(db > -40.0))
    ratio = float(10 ** ((_rms_db(vocals) - _rms_db(audio.mean(axis=1))) / 20))

    notes = [f"htdemucs on {device}, shifts={shifts}. Separation quality is not measurable without the "
             "original multitrack; listen to the stems before relying on them."]
    if activity < 0.05:
        notes.append("Vocals stem is near-silent: the reel probably has no speech or singing.")
    report(progress, 1.0, "stems done")
    return StemsResult(model=MODEL_NAME, original=str(original_wav), vocals=paths.get("vocals"),
                       drums=paths.get("drums"), bass=paths.get("bass"), other=paths.get("other"),
                       music=str(music_path), sample_rate=sr, vocal_activity=round(activity, 3),
                       vocal_energy_ratio=round(min(ratio, 10.0), 3), notes=notes)
