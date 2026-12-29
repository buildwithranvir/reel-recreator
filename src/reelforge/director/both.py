"""One place for example reels: what is put there trains the Recreator and the Editor."""
from __future__ import annotations

import os
import shutil
from functools import lru_cache
from pathlib import Path

from ..editor import trainer
from . import shelf


@lru_cache(maxsize=512)
def _id(path: str, size: int, when: float) -> str:
    return shelf.file_id(Path(path))


def id_of(p: Path) -> str:
    """The same for the same file, whatever its name: so the two lists know that they mean one reel."""
    st = p.stat()
    return _id(str(p), st.st_size, st.st_mtime)


def is_wide(p: Path) -> bool:
    from ..probe import probe
    pr = probe(p)
    return pr.width > 1.1 * pr.height


def _named(folder: Path, name: str) -> Path:
    p, n = folder / name, 1
    while p.exists():
        n += 1
        p = folder / f"{Path(name).stem}-{n}{Path(name).suffix}"
    return p


def give(p: Path) -> str:
    """A video that was just added, anywhere on this disk; it is moved. Reels go to both, a wide video only to the Editor: the Recreator makes
    reels. Returns who trains on it: both or editor."""
    if is_wide(p):
        to = _named(shelf.CREATORS.folder, p.name)
        p.replace(to)
        shelf.CREATORS.add(to)
        return "editor"
    vid, home = id_of(p), trainer.home() / "reels"
    here = next((q for q in trainer.reels() if q != p and id_of(q) == vid), None)
    if here:  # it is there already, perhaps under another name
        p.unlink(missing_ok=True)
        p = here
    elif p.parent != home:
        home.mkdir(parents=True, exist_ok=True)
        to = _named(home, p.name)
        p.replace(to)
        p = to
    from . import fresh
    if p.name in fresh.old("copier"):  # it was put away and is wanted again
        fresh.show({"copier": [p.name]})
    also = _named(shelf.REELS.folder, p.name)
    try:
        os.link(p, also)  # one file under two names: no room is used twice
    except OSError:
        shutil.copy2(p, also)
    shelf.REELS.add(also, example=True)
    return "both"
