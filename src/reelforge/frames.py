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
