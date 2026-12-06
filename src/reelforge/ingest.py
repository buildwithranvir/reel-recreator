"""Bring the user's downloaded reel into the output folder as media/source.mp4 (copy, or remux/transcode)."""

from __future__ import annotations

import hashlib
import json
import logging
import re
import shutil
from pathlib import Path

from . import ffmpeg
from .errors import IngestError
from .models import IngestResult

log = logging.getLogger(__name__)

VIDEO_EXTS = (".mp4", ".mov", ".m4v", ".mkv", ".webm", ".avi")


def _safe_id(s: str) -> str:
    return re.sub(r"[^A-Za-z0-9_-]+", "_", s).strip("_")[:64] or "reel"


def reel_id_for(path: Path) -> str:
    """Stable id: file stem + content hash, so re-running the same file reuses its output folder."""
    h = hashlib.sha1()
    with Path(path).open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return f"{_safe_id(Path(path).stem)}-{h.hexdigest()[:8]}"


def check_video_file(path: Path) -> None:
    """Raise a clear IngestError unless `path` is an existing file with a video stream."""
    path = Path(path)
    if not path.is_file():
        raise IngestError(f"File not found: {path}", "Check the path to your downloaded reel (e.g. an .mp4 file).")
    try:
        info = ffmpeg.ffprobe_json(path)
    except Exception as exc:
        raise IngestError(f"Can't read {path.name} as a video: the file is damaged or not a video.",
                          f"Use a video file ({', '.join(VIDEO_EXTS)}); re-download it if it may be incomplete.") from exc
    if not any(s.get("codec_type") == "video" for s in info.get("streams", [])):
        raise IngestError(f"{path.name} has no video stream.", "Pick the reel's video file, not an audio or image file.")


def _to_mp4(src: Path, dst: Path) -> None:
    try:
        ffmpeg.ffmpeg(["-i", str(src), "-map", "0:v:0", "-map", "0:a?", "-c", "copy", "-movflags", "+faststart",
                       str(dst)], what="remux to mp4")
    except Exception:
        log.warning("stream copy to mp4 failed for %s; transcoding", src.name)
        dst.unlink(missing_ok=True)
        ffmpeg.ffmpeg(["-i", str(src), "-c:v", "libx264", "-crf", "15", "-preset", "medium", "-pix_fmt", "yuv420p",
                       "-c:a", "aac", "-b:a", "256k", str(dst)], what="transcode to mp4")


def import_local(path: Path, media_dir: Path) -> IngestResult:
    path = Path(path)
    check_video_file(path)
    media_dir.mkdir(parents=True, exist_ok=True)
    dst = media_dir / "source.mp4"
    if path.resolve() != dst.resolve():
        if path.suffix.lower() == ".mp4":
            shutil.copy2(path, dst)
        else:
            _to_mp4(path, dst)
    (media_dir / "info.json").write_text(json.dumps({"source_path": str(path.resolve())}, indent=2), encoding="utf-8")
    return IngestResult(reel_id=reel_id_for(path), source=str(path.resolve()), video_path=str(dst), title=path.stem)
