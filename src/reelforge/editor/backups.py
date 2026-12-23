"""A copy of what the app has learned, once a day, and the way back to any of them."""
from __future__ import annotations

import json
import shutil
import time
from pathlib import Path

from ..paths import reelforge_home

FILES = ("taste.json", "cuts.json", "clip_prefs.json", "training/state.json", "training/verdicts.json",
         "director/brand.json", "director/logo-light.png", "director/logo-dark.png")
KEEP = 21  # days


def home() -> Path:
    p = reelforge_home() / "backup" / "days"
    p.mkdir(parents=True, exist_ok=True)
    return p


def make(name: str | None = None) -> Path | None:
    """Copy the learned files to backup/days/<name, today by default>. Returns the folder, or None if there is nothing yet."""
    out = home() / (name or time.strftime("%Y-%m-%d"))
    got = False
    for f in FILES:
        src = reelforge_home() / f
        if src.is_file():
            dst = out / f
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)
            got = True
    if not got:
        return None
    (out / "when.json").write_text(json.dumps({"when": time.time()}), encoding="utf-8")
    for first in (str.isdigit, lambda c: not c.isdigit()):  # days, and the copies made before going back
        days = sorted((p for p in home().iterdir() if p.is_dir() and first(p.name[:1])), key=lambda p: p.name)
        for old in days[:-(KEEP if first is str.isdigit else 5)]:
            shutil.rmtree(old, ignore_errors=True)
    return out


def daily() -> None:
    """Make today's copy, if it is not there yet."""
    if not (home() / time.strftime("%Y-%m-%d") / "when.json").is_file():
        make()


def listing() -> list[dict]:
    out = []
    for p in sorted(home().iterdir(), reverse=True):
        w = p / "when.json"
        if p.is_dir() and w.is_file():
            out.append({"id": p.name, "when": json.loads(w.read_text(encoding="utf-8"))["when"]})
    return out


def restore(name: str) -> None:
    """Go back to a copy. What there is now is kept first, as "before going back"."""
    src = home() / name
    if not name or "/" in name or "\\" in name or name.startswith(".") or not (src / "when.json").is_file():
        raise FileNotFoundError(name)
    make(f"before going back {time.strftime('%Y-%m-%d %H-%M-%S')}")
    for f in FILES:
        q = src / f
        dst = reelforge_home() / f
        if q.is_file():
            dst.parent.mkdir(parents=True, exist_ok=True)
            tmp = dst.with_suffix(dst.suffix + ".tmp")
            shutil.copy2(q, tmp)
            tmp.replace(dst)
        elif dst.is_file() and f != "training/state.json" and not f.startswith("director/"):
            dst.unlink()  # it did not exist then
