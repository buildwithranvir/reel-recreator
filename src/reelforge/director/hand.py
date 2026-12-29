"""Handing a finished video over: onto the desktop, or into CapCut with every cut as a clip of its own and the subtitles as text that can be changed."""
from __future__ import annotations

import hashlib
import json
import logging
import os
import shutil
from pathlib import Path

from .. import ffmpeg
from ..errors import ReelForgeError
from ..paths import models_dir, reelforge_home
from . import assemble, polish, post

log = logging.getLogger(__name__)


def desktop() -> Path:
    """The user's desktop, also when Windows keeps it in OneDrive."""
    if os.name == "nt":
        try:
            import winreg
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders") as k:
                p = Path(os.path.expandvars(winreg.QueryValueEx(k, "Desktop")[0]))
                if p.is_dir():
                    return p
        except OSError:
            pass
    p = Path.home() / "Desktop"
    if not p.is_dir():
        raise ReelForgeError("Your desktop was not found.", "Use Download instead.")
    return p


def finished() -> Path:
    """The folder on the desktop for what is ready to post."""
    to = desktop() / "Finished Reel"
    to.mkdir(exist_ok=True)
    return to


def save(film: Path, name: str, folder: Path | None = None) -> Path:
    """A copy on the desktop, or in a folder. Nothing that is there is ever replaced; the same video is not put there twice."""
    folder, stem = folder or desktop(), post.named(name) or "My reel"
    n = 1
    while (to := folder / f"{stem}{f' ({n})' if n > 1 else ''}.mp4").exists():
        if to.stat().st_size == film.stat().st_size and abs(to.stat().st_mtime - film.stat().st_mtime) < 2:
            return to
        n += 1
    if shutil.disk_usage(folder).free < film.stat().st_size + 50_000_000:
        raise ReelForgeError("There is not enough room on your computer.", "Free some space, then press the button again.")
    half = to.with_suffix(".part")
    try:
        shutil.copy2(film, half)
        half.rename(to)
    finally:
        half.unlink(missing_ok=True)
    return to


# ---- CapCut ----------------------------------------------------------------------------------------------------------
def keep_layers(work: Path, shape: str, segments: list[dict], lines: list[dict], sound: Path, lead: float) -> None:
    """What CapCut needs later: the film without subtitles, and the subtitles."""
    (work / f"layers-{shape}.json").write_text(json.dumps({"segments": segments, "lines": lines, "sound": str(sound), "lead": lead}, ensure_ascii=False, default=str), encoding="utf-8")


def clean(work: Path, shape: str, tell=lambda k: None) -> Path:
    """The film without subtitles. It is drawn quietly once the video is done, so the button only has to hand it over."""
    f = work / f"layers-{shape}.json"
    text = f.read_text(encoding="utf-8")
    out = work / f"clean-{shape}-{hashlib.sha1(text.encode()).hexdigest()[:10]}.mp4"  # a changed video gets a new one
    if not out.is_file():
        d, parts = json.loads(text), work / f"film-{shape}-clean"
        polish.join(polish.draw(d["segments"], shape, parts, tell), Path(d["sound"]), out)
        shutil.rmtree(parts, ignore_errors=True)
    for old in work.glob(f"clean-{shape}-*.mp4"):
        if old != out:
            old.unlink(missing_ok=True)
    return out


def _letters(q: dict, W: int, H: int, lead: float, n: int):
    from PIL import ImageFont

    from ..models import FontGuess, TextLayer
    path = models_dir() / "fonts" / "google" / f"{q['font']}.ttf"
    size = q["size"] * H
    f = ImageFont.truetype(str(path), max(1, round(size)))
    up, down = -f.getbbox("dx", anchor="ls")[1], f.getbbox("xgp", anchor="ls")[3]
    family, style = f.getname()
    return TextLayer(event_id=f"s{n}", kind="caption", text=q["line"], start=q["a"] + lead, end=q["b"] + lead, font=FontGuess(family=family, style=style or "Regular", path=str(path), source="library"), size=size, fill=q["ink"],
                     shadow="#000000", shadow_distance=size * 0.03, shadow_opacity=45, shadow_blur=size * 0.12, position=(q["x"] * W, q["y"] * H - (up + down) / 2 + up))


def project(work: Path, film: Path, shape: str, name: str, vid: str, tell=lambda k: None) -> Path:
    """The video as a CapCut project in CapCut's own list. Returns its folder."""
    from ..timeline.model import Clip, MediaRef, Rate, Timeline, Track
    from ..writers import capcut
    if capcut.capcut_drafts_root() is None:
        raise ReelForgeError("CapCut was not found on this computer.", "Install CapCut and open it once, or save the video to your desktop.")
    if capcut.capcut_running():  # it writes its list of projects again when it closes, and ours would be gone
        raise ReelForgeError("CapCut is open.", "Close CapCut, then press the button again.")
    W, H = polish.SIZES[shape]
    media = reelforge_home() / "capcut_media" / vid  # CapCut plays the files from where they lie, so they must stay
    media.mkdir(parents=True, exist_ok=True)
    f = work / f"layers-{shape}.json"
    texts, cuts, lead = [], [], 0.0
    base = media / f"{film.stem}-{film.stat().st_mtime_ns // 10 ** 9}.mp4"
    if f.is_file():
        d = json.loads(f.read_text(encoding="utf-8"))
        lead = d["lead"]
        cuts = [s["a"] + s["n"] for s in d["segments"]]
        first = min(s["a"] for s in d["segments"])
        cuts = [c - first for c in cuts]
        bare = clean(work, shape, tell)
        base = media / bare.name
        if not base.is_file():
            half = base.with_suffix(".part")
            shutil.copy2(bare, half)
            half.replace(base)
        texts = [_letters(q, W, H, lead, i) for i, q in enumerate(d["lines"])]
    elif not base.is_file():
        shutil.copy2(film, base)
    n = round(float(ffmpeg.ffprobe_json(base)["format"]["duration"]) * assemble.FPS)
    edges = sorted({0, *(c for c in cuts if 0 < c < n), n})
    ref = MediaRef(id="film", path=str(base), name=f"{name}.mp4", duration_frames=n, has_video=True, has_audio=True, width=W, height=H, audio_channels=1, sample_rate=assemble.SR)
    clips = [Clip(id=f"c{i}", name=f"{name} {i + 1}", media_id="film", start=a, end=b, src_in=a, src_out=b) for i, (a, b) in enumerate(zip(edges, edges[1:]))]
    tl = Timeline(name=name, rate=Rate(num=assemble.FPS, den=1), width=W, height=H, duration=n, media=[ref], video_tracks=[Track(name="Video", kind="video", clips=clips)], audio_tracks=[], text_layers=texts)
    made = capcut.write_capcut_draft(tl, media, post.named(name) or "My reel")
    return capcut.install_capcut_draft(made.draft)
