"""Decode video frames through an ffmpeg pipe (frame-exact, rotation applied, no OpenCV seeking)."""

from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Iterator, Optional

import numpy as np

from .ffmpeg import _CREATE_NO_WINDOW, require


def _even(x: float) -> int:
    v = int(round(x))
    return v + (v % 2)


def scaled_size(src_w: int, src_h: int, max_side: int) -> tuple[int, int]:
    s = max_side / max(src_w, src_h)
    if s >= 1:
        return src_w, src_h
    return _even(src_w * s), _even(src_h * s)


def iter_frames(path: Path, width: int, height: int, *, fps: Optional[str] = None, gray: bool = False,
                exact_size: bool = True) -> Iterator[np.ndarray]:
    """Yield frames as uint8 arrays (H, W, 3) RGB or (H, W) gray. `fps` resamples (e.g. "5")."""
    vf = []
    if fps:
        vf.append(f"fps={fps}")
    vf.append(f"scale={width}:{height}" + ("" if exact_size else ":force_original_aspect_ratio=decrease"))
    pix = "gray" if gray else "rgb24"
    cmd = [require("ffmpeg"), "-hide_banner", "-nostdin", "-loglevel", "error", "-i", str(path),
           "-vf", ",".join(vf), "-fps_mode", "passthrough" if not fps else "cfr", "-f", "rawvideo", "-pix_fmt", pix, "pipe:"]
    frame_bytes = width * height * (1 if gray else 3)
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, creationflags=_CREATE_NO_WINDOW)
    assert proc.stdout is not None
    count = 0
    try:
        while True:
            buf = proc.stdout.read(frame_bytes)
            if len(buf) < frame_bytes:
                break
            count += 1
            arr = np.frombuffer(buf, np.uint8)
            yield arr.reshape((height, width) if gray else (height, width, 3))
        if count == 0:
            proc.wait(timeout=30)
            err = proc.stderr.read().decode("utf-8", "replace") if proc.stderr else ""
            raise RuntimeError(f"ffmpeg decoded no frames from {path}: {err.strip()[-500:]}")
    finally:
        proc.stdout.close()
        if proc.stderr:
            proc.stderr.close()
        proc.kill()
        proc.wait()


def load_frames(path: Path, width: int, height: int, *, gray: bool = False, fps: Optional[str] = None) -> np.ndarray:
    frames = list(iter_frames(path, width, height, gray=gray, fps=fps))
    if not frames:
        shape = (0, height, width) if gray else (0, height, width, 3)
        return np.zeros(shape, np.uint8)
    return np.stack(frames)


def grab_frames(path: Path, width: int, height: int, indices: list[int]) -> dict[int, np.ndarray]:
    """Decode only the given frame numbers (RGB). One ffmpeg pass with a select filter."""
    want = sorted(set(int(i) for i in indices if i >= 0))
    if not want:
        return {}
    out: dict[int, np.ndarray] = {}
    for chunk_start in range(0, len(want), 60):  # keep the filter expression short
        chunk = want[chunk_start:chunk_start + 60]
        expr = "+".join(f"eq(n\,{i})" for i in chunk)
        cmd = [require("ffmpeg"), "-hide_banner", "-nostdin", "-loglevel", "error", "-i", str(path),
               "-vf", f"select='{expr}',scale={width}:{height}", "-fps_mode", "passthrough", "-f", "rawvideo",
               "-pix_fmt", "rgb24", "pipe:"]
        res = subprocess.run(cmd, capture_output=True, creationflags=_CREATE_NO_WINDOW)
        fb = width * height * 3
        for k, i in enumerate(chunk):
            buf = res.stdout[k * fb:(k + 1) * fb]
            if len(buf) == fb:
                out[i] = np.frombuffer(buf, np.uint8).reshape(height, width, 3)
    return out
