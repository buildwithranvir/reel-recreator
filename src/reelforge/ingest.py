"""Get the reel onto disk: yt-dlp for URLs, copy/remux for local files."""

from __future__ import annotations

import hashlib
import json
import logging
import re
import shutil
from pathlib import Path
from typing import Any, Callable, Optional

from . import ffmpeg
from .errors import (CookieExtractionFailed, IngestError, InstagramLoginRequired, InstagramRateLimited)
from .models import IngestResult

log = logging.getLogger(__name__)

SUPPORTED_BROWSERS = ("firefox", "chrome", "edge", "brave", "chromium", "opera", "vivaldi", "safari")


def is_url(s: str) -> bool:
    return bool(re.match(r"^https?://", s.strip(), re.I))


def _safe_id(s: str) -> str:
    return re.sub(r"[^A-Za-z0-9_-]+", "_", s).strip("_")[:64] or "reel"


def reel_id_for(source: str) -> str:
    """Stable id before download: Instagram shortcode from the URL, or file stem + content hash."""
    if is_url(source):
        m = re.search(r"instagram\.com/(?:[^/]+/)?(?:reel|reels|p|tv)/([A-Za-z0-9_-]+)", source)
        if m:
            return m.group(1)
        return "url_" + hashlib.sha1(source.encode()).hexdigest()[:10]
    p = Path(source)
    h = hashlib.sha1()
    with p.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return f"{_safe_id(p.stem)}-{h.hexdigest()[:8]}"


def _classify_download_error(msg: str, browser: Optional[str], cookies_file: Optional[str]) -> IngestError:
    low = msg.lower()
    cookie_fix = (
        "Log in to Instagram in Firefox and use `--cookies-from-browser firefox`, or export a Netscape-format "
        "cookies.txt (e.g. with the 'Get cookies.txt LOCALLY' extension) while logged in and pass `--cookies PATH`."
    )
    if any(k in low for k in ("could not copy chrome cookie", "failed to decrypt", "dpapi", "app-bound",
                              "could not find", "cookies database", "permission denied")) and browser:
        return CookieExtractionFailed(
            f"Could not read Instagram cookies from {browser}: {msg.strip()[:300]}",
            ("Chrome/Edge on Windows lock and encrypt their cookie store. Close the browser completely and retry, "
             "or " + cookie_fix[0].lower() + cookie_fix[1:]))
    if "429" in low or "rate-limit" in low or "rate limit" in low or "too many requests" in low:
        if "login required" in low and not (browser or cookies_file):
            return InstagramLoginRequired("Instagram refused the download without login (or rate-limited it).",
                                          cookie_fix)
        return InstagramRateLimited(
            "Instagram is rate-limiting downloads from this network/account.",
            "Wait 10-30 minutes before retrying, make sure you're logged in (cookies), and avoid bulk downloads.")
    if any(k in low for k in ("login required", "log in", "login_required", "checkpoint", "private",
                              "not available", "empty media response", "unable to extract")):
        return InstagramLoginRequired(
            "Instagram requires a logged-in session to download this reel (or it is private/removed).",
            cookie_fix + " If it still fails, open the reel in that browser to confirm it's visible to you.")
    return IngestError(f"Download failed: {msg.strip()[:400]}",
                       "Check the URL opens in a browser. Update yt-dlp (`uv lock --upgrade-package yt-dlp`) "
                       "if Instagram changed its site.")


def download(url: str, media_dir: Path, *, browser: Optional[str] = None, cookies_file: Optional[str] = None,
             progress: Optional[Callable[[float, str], None]] = None) -> IngestResult:
    import yt_dlp

    media_dir.mkdir(parents=True, exist_ok=True)

    def hook(d: dict[str, Any]) -> None:
        if progress and d.get("status") == "downloading":
            total = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
            if total:
                progress(min(0.99, d.get("downloaded_bytes", 0) / total), "downloading")

    opts: dict[str, Any] = {
        "outtmpl": str(media_dir / "source.%(ext)s"),
        "format": "bv*[ext=mp4]+ba[ext=m4a]/bv*+ba/b",
        "merge_output_format": "mp4",
        "writeinfojson": True,
        "noplaylist": True,
        "quiet": True,
        "no_warnings": True,
        "noprogress": True,
        "progress_hooks": [hook],
        "retries": 3,
        "logger": _YtdlpLogger(),
    }
    if cookies_file:
        if not Path(cookies_file).is_file():
            raise CookieExtractionFailed(f"cookies file not found: {cookies_file}",
                                         "Pass the path of a Netscape-format cookies.txt exported while logged in.")
        opts["cookiefile"] = cookies_file
    elif browser:
        if browser.lower() not in SUPPORTED_BROWSERS:
            raise CookieExtractionFailed(f"Unsupported browser '{browser}'.",
                                         f"Use one of: {', '.join(SUPPORTED_BROWSERS)}.")
        opts["cookiesfrombrowser"] = (browser.lower(),)

    try:
        with yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(url, download=True)
    except yt_dlp.utils.DownloadError as exc:  # type: ignore[attr-defined]
        raise _classify_download_error(str(exc), browser, cookies_file) from exc
    except Exception as exc:  # cookie DB errors surface as plain exceptions
        raise _classify_download_error(f"{type(exc).__name__}: {exc}", browser, cookies_file) from exc

    if info is None:
        raise IngestError("yt-dlp returned no media for this URL.", "Check that the URL points to a single reel.")
    if info.get("_type") == "playlist" and info.get("entries"):
        info = info["entries"][0]

    produced = sorted(media_dir.glob("source.*"), key=lambda p: p.stat().st_size, reverse=True)
    produced = [p for p in produced if p.suffix.lower() not in (".json", ".part", ".ytdl")]
    if not produced:
        raise IngestError("Download finished but no video file was written.", "Retry; if it persists update yt-dlp.")
    video = produced[0]
    if video.name != "source.mp4":
        _to_mp4(video, media_dir / "source.mp4")
        video.unlink(missing_ok=True)
    info_files = list(media_dir.glob("source*.info.json"))
    if info_files:
        info_files[0].replace(media_dir / "info.json")
    else:
        (media_dir / "info.json").write_text(json.dumps(_slim_info(info), indent=2), encoding="utf-8")

    rid = _safe_id(str(info.get("id") or reel_id_for(url)))
    return IngestResult(reel_id=rid, source_kind="url", source=url, video_path=str(media_dir / "source.mp4"),
                        title=str(info.get("title") or info.get("description") or "")[:200],
                        uploader=str(info.get("uploader") or info.get("channel") or ""),
                        webpage_url=str(info.get("webpage_url") or url))


def _slim_info(info: dict[str, Any]) -> dict[str, Any]:
    keep = ("id", "title", "description", "uploader", "channel", "webpage_url", "duration", "width", "height", "fps",
            "timestamp", "upload_date")
    return {k: info.get(k) for k in keep}


def _to_mp4(src: Path, dst: Path) -> None:
    try:
        ffmpeg.ffmpeg(["-i", str(src), "-map", "0:v:0", "-map", "0:a?", "-c", "copy", "-movflags", "+faststart",
                       str(dst)], what="remux to mp4")
    except Exception:
        log.warning("stream copy to mp4 failed for %s; transcoding", src.name)
        ffmpeg.ffmpeg(["-i", str(src), "-c:v", "libx264", "-crf", "15", "-preset", "medium", "-pix_fmt", "yuv420p",
                       "-c:a", "aac", "-b:a", "256k", str(dst)], what="transcode to mp4")


def import_local(path: Path, media_dir: Path) -> IngestResult:
    if not path.is_file():
        raise IngestError(f"File not found: {path}", "Check the path, or pass an Instagram reel URL.")
    media_dir.mkdir(parents=True, exist_ok=True)
    dst = media_dir / "source.mp4"
    if path.resolve() != dst.resolve():
        if path.suffix.lower() == ".mp4":
            shutil.copy2(path, dst)
        else:
            _to_mp4(path, dst)
    (media_dir / "info.json").write_text(json.dumps({"source_path": str(path.resolve())}, indent=2), encoding="utf-8")
    return IngestResult(reel_id=reel_id_for(str(path)), source_kind="file", source=str(path.resolve()),
                        video_path=str(dst), title=path.stem)


class _YtdlpLogger:
    def debug(self, msg: str) -> None:
        if not msg.startswith("[debug]"):
            log.debug(msg)

    def info(self, msg: str) -> None:
        log.debug(msg)

    def warning(self, msg: str) -> None:
        log.warning("yt-dlp: %s", msg)

    def error(self, msg: str) -> None:
        log.error("yt-dlp: %s", msg)
