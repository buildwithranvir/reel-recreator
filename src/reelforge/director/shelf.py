"""What the user gives the REEL EDITOR: creators whose editing they like, their own clips, and their brand.

A clip chosen with the file window stays where it is (only its place is remembered). A dropped one is copied, because a browser
never says where a file came from. Nothing outside this app's own folder is ever moved, renamed or deleted.
"""
from __future__ import annotations

import hashlib
import json
import logging
import re
import subprocess
import sys
import threading
import time
from pathlib import Path

from .. import ffmpeg
from ..errors import ReelForgeError
from ..ingest import VIDEO_EXTS, check_video_file
from ..paths import reelforge_home

log = logging.getLogger(__name__)
KINDS = ("talking", "extra")
_lock = threading.RLock()


def home() -> Path:
    p = reelforge_home() / "director"
    p.mkdir(parents=True, exist_ok=True)
    return p


def _read(name: str, empty):
    try:
        return json.loads((home() / name).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return empty


def _write(name: str, data) -> None:
    f = home() / name
    tmp = f.with_name(f.name + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(f)


# ---- clips and creators: two shelves of videos ----------------------------------------------------------------------
class Shelf:
    """An ordered list of videos, looked at in the background: length, shape, picture, and whether somebody talks in it."""

    def __init__(self, name: str, listen: bool, learn: bool = False) -> None:
        self.name, self.listen, self.file = name, listen, f"{name}.json"
        self.wake = threading.Event()
        self.started = False
        self.learn = learn  # measure how it is edited, while nothing else runs
        self.rest = lambda: False  # is something more important running?

    @property
    def folder(self) -> Path:
        p = home() / self.name
        p.mkdir(parents=True, exist_ok=True)
        return p

    def items(self) -> list[dict]:
        with _lock:
            return _read(self.file, [])

    def get(self, vid: str) -> dict:
        q = next((x for x in self.items() if x["id"] == vid), None)
        if q is None:
            raise ReelForgeError("This video is not in the list any more.", "Reload the page.")
        return q

    def _change(self, vid: str, **kw) -> None:
        with _lock:
            L = self.items()
            for x in L:
                if x["id"] == vid:
                    x.update(kw)
            _write(self.file, L)

    def add(self, path: Path) -> dict | None:
        """Puts a video at the end of the list. None: it is there already."""
        path = Path(path).resolve()
        if path.suffix.lower() not in VIDEO_EXTS:
            raise ReelForgeError(f"{path.name} is not a video.", "Use .mp4 or .mov files.")
        check_video_file(path)
        st = path.stat()
        with path.open("rb") as f:  # the same file twice, also under another name
            vid = hashlib.sha1(f"{st.st_size}|".encode() + f.read(1 << 20)).hexdigest()[:14]
        with _lock:
            L = self.items()
            old = next((x for x in L if x["id"] == vid), None)
            if old:
                if not Path(old["path"]).is_file():
                    self._change(vid, path=str(path))
                elif self.folder in path.parents and Path(old["path"]) != path:
                    path.unlink(missing_ok=True)  # the copy just made is not needed
                return None
            q = {"id": vid, "path": str(path), "name": path.name, "added": time.time(), "state": "new", "kind": None}
            _write(self.file, [*L, q])
        self.look()
        return q

    def remove(self, vid: str) -> None:
        with _lock:
            q = self.get(vid)
            _write(self.file, [x for x in self.items() if x["id"] != vid])
        p = Path(q["path"])
        if self.folder.resolve() in p.parents:
            p.unlink(missing_ok=True)
        self.thumb(vid).unlink(missing_ok=True)

    def order(self, ids: list[str]) -> None:
        with _lock:
            L = self.items()
            at = {v: k for k, v in enumerate(ids)}
            _write(self.file, sorted(L, key=lambda x: at.get(x["id"], len(at))))

    def set_kind(self, vid: str, kind: str) -> None:
        if kind not in KINDS:
            raise ReelForgeError("Unknown kind of clip.", "Choose talking or extra.")
        self.get(vid)
        self._change(vid, kind=kind, by_hand=True)

    def thumb(self, vid: str) -> Path:
        return home() / "thumbs" / f"{re.sub(r'[^0-9a-f]', '', vid)}.jpg"

    def public(self) -> list[dict]:
        out = []
        for x in self.items():
            p = Path(x["path"])
            out.append({k: x.get(k) for k in ("id", "name", "kind", "seconds", "shape", "sound", "problem", "style")}
                       | {"ready": x["state"] == "seen", "missing": not p.is_file(), "copied": self.folder.resolve() in p.parents})
        return out

    # -- looking
    def look(self) -> None:
        self.wake.set()
        with _lock:
            if self.started:
                return
            self.started = True
        threading.Thread(target=self._loop, name=f"shelf-{self.name}", daemon=True).start()

    def _loop(self) -> None:
        while True:
            q = next((x for x in self.items() if x["state"] == "new"), None)
            if q is None and self.learn and not self.rest():
                q = next((x for x in self.items() if x["state"] == "seen" and "style" not in x and not x.get("problem") and Path(x["path"]).is_file()), None)
                if q:
                    try:
                        from . import style
                        self._change(q["id"], style=style.measure(Path(q["path"]), seconds=q.get("seconds") or 0))
                    except Exception as exc:
                        log.warning("could not measure %s: %s", q["name"], exc)
                        self._change(q["id"], style=None)
                    continue
            if q is None:
                self.wake.wait(30)
                self.wake.clear()
                continue
            try:
                self._change(q["id"], **self.see(q), state="seen")
            except Exception as exc:
                log.warning("could not look at %s: %s", q["name"], exc)
                self._change(q["id"], state="seen", problem="This video could not be read all the way.")

    def see(self, q: dict) -> dict:
        p = Path(q["path"])
        info = ffmpeg.ffprobe_json(p)
        v = next(s for s in info["streams"] if s.get("codec_type") == "video")
        sound = any(s.get("codec_type") == "audio" for s in info["streams"])
        sec = float(info.get("format", {}).get("duration") or v.get("duration") or 0)
        turn = next((int(float(s["rotation"])) for s in v.get("side_data_list", []) if "rotation" in s), 0)
        w, h = int(v["width"]), int(v["height"])
        if turn % 180:
            w, h = h, w
        out = {"seconds": round(sec, 1), "shape": "wide" if w > h * 1.1 else "tall" if h > w * 1.1 else "square", "sound": sound}
        ffmpeg.thumbnail(p, self.thumb(q["id"]), at=min(2.0, sec / 3))
        if self.listen and not q.get("by_hand"):
            out["kind"] = "talking" if sound and speech_part(p, sec) > 0.3 else "extra"
        return out


def speech_part(p: Path, seconds: float) -> float:
    """How much of a video is somebody talking (0..1), from up to three pieces of 20 s."""
    import numpy as np
    from faster_whisper.vad import VadOptions, get_speech_timestamps

    heard = total = 0
    for at in ([0.0] if seconds <= 60 else [seconds * k for k in (0.1, 0.45, 0.8)]):
        r = subprocess.run([ffmpeg.require("ffmpeg"), "-v", "error", "-ss", f"{at:.2f}", "-t", "60" if seconds <= 60 else "20", "-i", str(p), "-vn", "-ac", "1",
                            "-ar", "16000", "-f", "f32le", "-"], capture_output=True, creationflags=ffmpeg._CREATE_NO_WINDOW)
        a = np.frombuffer(r.stdout, np.float32)
        if len(a) < 8000:
            continue
        total += len(a)
        heard += sum(s["end"] - s["start"] for s in get_speech_timestamps(a, VadOptions(min_silence_duration_ms=400)))
    return heard / total if total else 0.0


CLIPS = Shelf("clips", listen=True)
CREATORS = Shelf("creators", listen=False, learn=True)


def pick(title: str) -> list[Path]:
    """The computer's own window for choosing files. It gives their real place, so nothing has to be copied."""
    code = ("import sys,tkinter as t;from tkinter import filedialog as f;r=t.Tk();r.withdraw();r.attributes('-topmost',1);"
            "sys.stdout.reconfigure(encoding='utf-8');"
            "print('\\n'.join(f.askopenfilenames(parent=r,title=sys.argv[1],filetypes=[('Videos',sys.argv[2]),('All files','*.*')])))")
    r = subprocess.run([sys.executable, "-c", code, title, " ".join("*" + e for e in VIDEO_EXTS)], capture_output=True, text=True, encoding="utf-8",
                       creationflags=ffmpeg._CREATE_NO_WINDOW)
    if r.returncode:
        raise ReelForgeError("The window for choosing files did not open.", "Drop the videos onto the page instead.")
    return [Path(x) for x in r.stdout.splitlines() if x.strip()]


# ---- brand ----------------------------------------------------------------------------------------------------------
BRAND = {"name": "", "handle": "", "accent": "#2a3cff", "mode": "light", "ending": "", "words": [], "music": ""}
LOGOS = ("light", "dark")  # the logo for light grounds, the logo for dark grounds


def logo(which: str) -> Path:
    if which not in LOGOS:
        raise ReelForgeError("Unknown logo.", "Choose the light or the dark one.")
    return home() / f"logo-{which}.png"


def brand() -> dict:
    return {**BRAND, **_read("brand.json", {}), "logos": {k: int(logo(k).stat().st_mtime) if logo(k).is_file() else 0 for k in LOGOS}, "stock_key": bool(stock_key()), "kimi_key": bool(kimi_key())}


def save_brand(b: dict) -> dict:
    from .motion import MotionError, theme

    s = {**BRAND, **_read("brand.json", {})}
    for k in ("name", "handle", "ending"):
        if k in b:
            s[k] = " ".join(str(b[k]).split())[:120]
    if "accent" in b or "mode" in b:
        s["accent"], s["mode"] = str(b.get("accent", s["accent"])).lower(), str(b.get("mode", s["mode"]))
        try:
            theme(s["accent"], s["mode"])
        except MotionError:
            raise ReelForgeError("That is not a colour.", "Pick one, or type six letters and numbers like #2a3cff.") from None
    if "words" in b:
        words = b["words"] if isinstance(b["words"], list) else re.split(r"[,\n]", str(b["words"]))
        s["words"] = list(dict.fromkeys(w for w in (" ".join(str(x).split())[:60] for x in words) if w))[:300]
    if "music" in b:
        m = str(b["music"]).strip().strip('"')
        if m and not Path(m).is_dir():
            raise ReelForgeError("That music folder does not exist.", "Copy its path from the address bar of the folder.")
        s["music"] = m
    with _lock:
        _write("brand.json", s)
    return brand()


def save_logo(which: str, data: bytes) -> None:
    import io

    from PIL import Image

    out = logo(which)
    try:
        im = Image.open(io.BytesIO(data))
        im.load()
    except Exception:
        raise ReelForgeError("This logo could not be read.", "Use a PNG, JPG or WebP picture.") from None
    im = im.convert("RGBA")
    im.thumbnail((2000, 2000), Image.LANCZOS)
    tmp = out.with_suffix(".tmp")
    im.save(tmp, "PNG")
    tmp.replace(out)


def stock_key() -> str:
    """The free Pexels key. Kept in a file of its own: never sent back to the page, never logged, not in the backups."""
    return str(_read("keys.json", {}).get("pexels") or "")


def save_stock_key(key: str) -> None:
    key = key.strip()
    if key and not re.fullmatch(r"[A-Za-z0-9_-]{20,120}", key):
        raise ReelForgeError("That does not look like a Pexels key.", "Copy it from pexels.com/api, under “Your API key”.")
    with _lock:
        _write("keys.json", {**_read("keys.json", {}), "pexels": key})


def kimi_key() -> str:
    """The user's key for Kimi at NVIDIA. Kept like the other one."""
    return str(_read("keys.json", {}).get("nvidia") or "")


def save_kimi_key(key: str) -> None:
    from . import kimi

    key = key.strip()
    if key:
        if not re.fullmatch(r"[A-Za-z0-9_-]{20,200}", key):
            raise ReelForgeError("That does not look like an NVIDIA key.", "Copy the whole key from build.nvidia.com. It has no spaces.")
        kimi.check(key)
    with _lock:
        _write("keys.json", {**_read("keys.json", {}), "nvidia": key})
