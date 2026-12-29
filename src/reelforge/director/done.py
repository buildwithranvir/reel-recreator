"""A project is done: its videos and working files go and the room is free again. What the tool learned from it stays, for that lies
in knowledge.json, in the school folder and in the measured reel, and none of these is touched here."""
from __future__ import annotations

import ctypes
import logging
import os
import shutil
from pathlib import Path

from ..errors import ReelForgeError
from ..paths import reelforge_home
from . import fresh, hand, learn, shelf, videos

log = logging.getLogger(__name__)


def size(p: Path) -> int:
    try:
        return p.stat().st_size if p.is_file() else sum(f.stat().st_size for f in p.rglob("*") if f.is_file())
    except OSError:
        return 0


def _same(a: str | Path, b: str | Path) -> bool:
    return os.path.normcase(os.path.abspath(a)) == os.path.normcase(os.path.abspath(b))


def _media(vid: str) -> Path:
    return reelforge_home() / "capcut_media" / videos.folder(vid).name


def _ours(shelf_: shelf.Shelf, path: str) -> bool:
    """Is it the tool's own copy, and not the user's file somewhere on the computer?"""
    return shelf_.folder.resolve() in Path(path).resolve().parents


def _films(vid: str) -> dict[str, Path]:
    """What can be watched of it. A video that was changed and stopped on the way still has its earlier film."""
    d = videos._load(videos.folder(vid))
    return {s: f for s in d["shapes"] if (f := videos.Maker._film(videos.folder(vid), d, s)).is_file()}


def _saved(films: list[Path]) -> bool:
    """Every one of them lies on the desktop."""
    try:
        there = [f.stat() for f in hand.desktop().glob("*.mp4")]
    except (OSError, ReelForgeError):
        return False
    return all(any(t.st_size == f.stat().st_size and abs(t.st_mtime - f.stat().st_mtime) < 2 for t in there) for f in films) and bool(films)


def _parts(vid: str) -> dict:
    """What belongs to this project and to no other one."""
    vid = videos.folder(vid).name
    mine = videos._set(videos._load(videos.folder(vid)))
    every = {p.name: videos._load(p) for p in videos.root().iterdir() if not p.name.startswith("deleted-") and (p / "video.json").is_file()}
    group = [vid, *(k for k, x in every.items() if k != vid and mine and videos._set(x) == mine)]
    rest = [x for k, x in every.items() if k not in group]
    used = [c for x in rest for c in [*x.get("clips", []), *x.get("extra", [])]]
    own = [c for k in group for c in [*every[k].get("clips", []), *every[k].get("extra", [])]]
    clips = [c for c in shelf.CLIPS.items() if any(_same(c["path"], o) for o in own) and not any(_same(c["path"], u) for u in used)]
    reels = {(every[k].get("like") or {}).get("id") for k in group} - {(x.get("like") or {}).get("id") for x in rest}
    return {"group": group, "every": every, "clips": clips, "reels": [r for r in shelf.REELS.items() if r["id"] in reels]}


def plan(vid: str) -> dict:
    """What would go, for the question on the page."""
    q, there = _parts(vid), list(_films(vid).values())
    copies = [c for c in q["clips"] if _ours(shelf.CLIPS, c["path"])]
    mine = [c for c in q["clips"] if c not in copies]
    films = [r for r in q["reels"] if _ours(shelf.REELS, r["path"]) and learn.studied(r)]
    return {"versions": len(q["group"]), "bytes": sum(size(videos.root() / k) for k in q["group"]) + sum(size(Path(c["path"])) for c in [*copies, *films]),
            "clips": len(q["clips"]), "originals": len(mine), "original_bytes": sum(size(Path(c["path"])) for c in mine),
            "folders": sorted({str(Path(c["path"]).parent) for c in mine}), "capcut_bytes": sum(size(_media(k)) for k in q["group"]), "finished": bool(there), "saved": _saved(there)}


def to_bin(files: list[Path]) -> int:
    """Into the recycle bin, never past it. Returns how many could not be moved."""
    if os.name != "nt":
        raise ReelForgeError("Your recordings can only be moved to the recycle bin on Windows.", "Delete them yourself.")

    class Order(ctypes.Structure):
        _fields_ = [("hwnd", ctypes.c_void_p), ("wFunc", ctypes.c_uint), ("pFrom", ctypes.c_wchar_p), ("pTo", ctypes.c_wchar_p), ("fFlags", ctypes.c_ushort), ("fAborted", ctypes.c_int), ("hNameMappings", ctypes.c_void_p), ("title", ctypes.c_wchar_p)]
    left = 0
    for f in files:
        f = f.resolve()
        if ctypes.windll.kernel32.GetDriveTypeW(f.anchor) != 3:  # a stick or a network drive has no bin: it would be gone at once
            left += 1
            continue
        names = ctypes.create_unicode_buffer(str(f) + "\0")
        # 3: delete. 0x40: undo is possible, 0x10: no question, 0x400: no window with an error, 0x4: silent, 0x4000: ask before something that does not fit into the bin is gone for good
        o = Order(None, 3, ctypes.cast(names, ctypes.c_wchar_p), None, 0x40 | 0x10 | 0x400 | 0x4 | 0x4000, 0, None, None)
        if ctypes.windll.shell32.SHFileOperationW(ctypes.byref(o)) or f.exists():
            left += 1
    return left


def finish(maker: videos.Maker, vid: str, save: bool = False, capcut: bool = False, originals: bool = False) -> dict:
    """save: the finished film goes to the desktop first. capcut: also the film a CapCut project plays from. originals: the user's own recordings go to the recycle bin."""
    q = _parts(vid)
    if set((maker.now or "").split()) & set(q["group"]):  # not what its file says: that still says so when the computer was switched off on the way
        raise ReelForgeError("This project is being worked on right now.", "Stop it first, or wait until it is done.")
    vid = q["group"][0]
    if save:  # when this does not work nothing at all is deleted
        for s in _films(vid):
            maker.to_desktop(vid, s)
    media = {k: _media(k) for k in q["group"]}
    freed = 0
    for k in [*q["group"][1:], vid]:  # the one that is shown goes last: if something is still open, the project can be ended again
        n = size(videos.root() / k)
        maker.remove(k)
        freed += n
        if capcut and media[k].is_dir():
            n = size(media[k])
            shutil.rmtree(media[k], ignore_errors=True)
            freed += n - size(media[k]) if media[k].exists() else n
    left = 0
    if originals:
        left = to_bin([Path(c["path"]) for c in q["clips"] if not _ours(shelf.CLIPS, c["path"]) and Path(c["path"]).is_file()])
    for c in q["clips"]:
        ours, n = _ours(shelf.CLIPS, c["path"]), size(Path(c["path"]))
        shelf.CLIPS.remove(c["id"])
        freed += n if ours and not Path(c["path"]).exists() else 0
    for r in q["reels"]:  # its place in the list stays: how it is edited is read from there for the next video
        shelf.REELS._change(r["id"], done=True)  # but it is not offered for a new one
        if _ours(shelf.REELS, r["path"]) and learn.studied(r):
            n = size(Path(r["path"]))
            try:
                Path(r["path"]).unlink(missing_ok=True)
                freed += n
            except PermissionError:
                log.info("%s is being read; it stays", r["name"])
    if q["reels"]:
        fresh.put({"reels": [r["id"] for r in q["reels"]]})
    return {"freed": freed, "left": left}
