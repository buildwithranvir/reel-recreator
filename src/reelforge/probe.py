"""ffprobe-based media probe with variable-frame-rate detection and optional CFR normalisation."""

from __future__ import annotations

import logging
from fractions import Fraction
from pathlib import Path

import numpy as np

from . import ffmpeg
from .models import ProbeResult

log = logging.getLogger(__name__)

# Frame-duration jitter above this (relative std) means frame index != round(t * fps): treat as VFR.
VFR_REL_STD = 0.08
VFR_BAD_FRACTION = 0.02
STANDARD_RATES = [Fraction(24000, 1001), Fraction(24), Fraction(25), Fraction(30000, 1001), Fraction(30),
                  Fraction(50), Fraction(60000, 1001), Fraction(60)]


def _rate(s: str) -> Fraction:
    try:
        num, den = s.split("/")
        return Fraction(int(num), int(den)) if int(den) else Fraction(0)
    except (ValueError, ZeroDivisionError):
        return Fraction(0)


def _snap_rate(r: Fraction) -> Fraction:
    if r <= 0:
        return Fraction(30)
    best = min(STANDARD_RATES, key=lambda s: abs(float(s) - float(r)))
    return best if abs(float(best) - float(r)) / float(r) < 0.01 else r.limit_denominator(1001)


def _rotation(stream: dict) -> int:
    for sd in stream.get("side_data_list", []) or []:
        if "rotation" in sd:
            return int(round(float(sd["rotation"]))) % 360
    rot = stream.get("tags", {}).get("rotate")
    return int(rot) % 360 if rot else 0


def _frame_times(path: Path) -> np.ndarray:
    data = ffmpeg.ffprobe_json(path, ["-select_streams", "v:0", "-show_entries", "packet=pts_time,flags"])
    times = [float(p["pts_time"]) for p in data.get("packets", []) if p.get("pts_time") not in (None, "N/A")]
    return np.sort(np.asarray(times, dtype=np.float64))


def probe(path: Path) -> ProbeResult:
    info = ffmpeg.ffprobe_json(path)
    streams = info.get("streams", [])
    v = next((s for s in streams if s.get("codec_type") == "video"), None)
    a = next((s for s in streams if s.get("codec_type") == "audio"), None)
    if v is None:
        from .errors import IngestError

        raise IngestError(f"{path.name} has no video stream.", "Pass a video file (mp4/mov/webm).")

    rot = _rotation(v)
    w, h = int(v["width"]), int(v["height"])
    if rot in (90, 270):
        w, h = h, w

    r_rate = _rate(v.get("r_frame_rate", "0/1"))
    avg_rate = _rate(v.get("avg_frame_rate", "0/1"))
    nominal = _snap_rate(avg_rate if avg_rate > 0 else r_rate)
    duration = float(v.get("duration") or info.get("format", {}).get("duration") or 0.0)

    times = _frame_times(path)
    vfr, detail = False, ""
    if len(times) > 2:
        d = np.diff(times)
        nominal_d = 1.0 / float(nominal)
        rel_std = float(np.std(d) / max(np.mean(d), 1e-9))
        bad = float(np.mean(np.abs(d - nominal_d) > 0.25 * nominal_d))
        vfr = rel_std > VFR_REL_STD or bad > VFR_BAD_FRACTION
        detail = f"frame-duration rel. std {rel_std:.3f}, {bad:.1%} of frames off nominal by >25%"
        frame_count = len(times)
        duration = max(duration, float(times[-1] - times[0] + nominal_d))
    else:
        frame_count = int(v.get("nb_frames") or round(duration * float(nominal)))

    return ProbeResult(
        path=str(path), width=w, height=h, rotation=rot,
        fps_num=nominal.numerator, fps_den=nominal.denominator,
        duration=duration, frame_count=frame_count, vfr=vfr, vfr_detail=detail,
        has_audio=a is not None,
        audio_sample_rate=int(a.get("sample_rate", 0)) if a else 0,
        audio_channels=int(a.get("channels", 0)) if a else 0,
        video_codec=v.get("codec_name", ""), audio_codec=a.get("codec_name", "") if a else "",
    )


def normalize_cfr(src: Path, dst: Path, p: ProbeResult) -> ProbeResult:
    """Re-encode to constant frame rate at the nominal rate. Only called when VFR would break frame-accurate cuts."""
    rate = f"{p.fps_num}/{p.fps_den}"
    log.warning("source is VFR (%s); normalising to CFR %s fps", p.vfr_detail, rate)
    ffmpeg.ffmpeg(["-i", str(src), "-vf", f"fps={rate}", "-c:v", "libx264", "-preset", "medium", "-crf", "15",
                   "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "256k", "-movflags", "+faststart", str(dst)],
                  what="CFR normalisation")
    out = probe(dst)
    return out.model_copy(update={"normalized_to_cfr": True, "vfr_detail": p.vfr_detail})
