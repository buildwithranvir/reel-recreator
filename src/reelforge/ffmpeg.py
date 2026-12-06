"""Thin wrappers around the ffmpeg / ffprobe executables."""

from __future__ import annotations

import json
import logging
import shutil
import subprocess
from pathlib import Path
from typing import Any

from .errors import StageFailed, ToolMissing

log = logging.getLogger(__name__)

_FFMPEG_FIX = (
    "Install ffmpeg and make sure `ffmpeg` and `ffprobe` are on PATH "
    "(Windows: `winget install Gyan.FFmpeg`, macOS: `brew install ffmpeg`, Linux: `sudo apt install ffmpeg`)."
)

# Keep child processes from flashing console windows when launched from the UI on Windows.
_CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def require(tool: str) -> str:
    path = shutil.which(tool)
    if not path:
        raise ToolMissing(f"`{tool}` was not found on PATH.", _FFMPEG_FIX)
    return path


def run(args: list[str], *, what: str) -> subprocess.CompletedProcess[str]:
    exe = require(args[0])
    cmd = [exe, *args[1:]]
    log.debug("run: %s", " ".join(cmd))
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace",
                          creationflags=_CREATE_NO_WINDOW)
    if proc.returncode != 0:
        tail = "\n".join(proc.stderr.strip().splitlines()[-8:])
        raise StageFailed(f"{what} failed (exit {proc.returncode}): {tail}",
                          "Check that the input file is a valid video; see the log for the full ffmpeg output.")
    return proc


def ffmpeg(args: list[str], *, what: str) -> None:
    run(["ffmpeg", "-hide_banner", "-nostdin", "-loglevel", "error", "-y", *args], what=what)


def ffprobe_json(path: Path, extra: list[str] | None = None) -> dict[str, Any]:
    args = ["ffprobe", "-v", "error", "-print_format", "json", *(extra or ["-show_format", "-show_streams"]), str(path)]
    return json.loads(run(args, what=f"ffprobe {path.name}").stdout or "{}")


def extract_wav(src: Path, dst: Path, sample_rate: int = 44100, channels: int = 2) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    ffmpeg(["-i", str(src), "-vn", "-ac", str(channels), "-ar", str(sample_rate), "-c:a", "pcm_s16le", str(dst)],
           what="audio extraction")


def thumbnail(src: Path, dst: Path, at: float = 0.5) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    ffmpeg(["-ss", f"{at:.3f}", "-i", str(src), "-frames:v", "1", "-vf", "scale=270:-2", "-q:v", "4", str(dst)],
           what="thumbnail")


def version(tool: str) -> str:
    exe = shutil.which(tool)
    if not exe:
        return ""
    out = subprocess.run([exe, "-version"], capture_output=True, text=True, creationflags=_CREATE_NO_WINDOW).stdout
    first = out.splitlines()[0] if out else ""
    parts = first.split()
    return parts[2] if len(parts) > 2 else first
