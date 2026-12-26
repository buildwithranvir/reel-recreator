"""What was put away on the pages: videos the user does not want to see any more. Nothing is deleted, and all that was learned from them
stays in use."""
from __future__ import annotations

import time
from typing import Iterable

from ..editor import trainer
from . import learn, shelf, train

FILE = "fresh.json"
KINDS = ("creators", "reels", "copier")


def read() -> dict:
    d = shelf._read(FILE, {})
    return d if isinstance(d, dict) else {}


def old(what: str) -> set[str]:
    """What was put away. what: creators, reels (their ids) or copier (names of its reels)."""
    return set(read().get(what) or ())


def there() -> dict[str, list[str]]:
    return {"creators": [x["id"] for x in shelf.CREATORS.items()], "reels": [x["id"] for x in shelf.REELS.items()], "copier": [p.name for p in trainer.reels()]}


def put(which: dict[str, Iterable[str]] | None = None) -> dict[str, list[str]]:
    """Put these away, or everything. Returns what is newly away."""
    have = there()
    new = {k: [i for i in have[k] if (which is None or i in set(which.get(k) or ())) and i not in old(k)] for k in KINDS}
    shelf._write(FILE, {"when": time.time()} | {k: sorted(old(k) | set(new[k])) for k in KINDS})
    return new


def show(which: dict[str, Iterable[str]] | None = None) -> None:
    """Show these again, or everything."""
    left = {k: sorted(old(k) - set(which.get(k) or ())) for k in KINDS} if which is not None else {}
    if any(left.values()):
        shelf._write(FILE, {"when": time.time()} | left)
    else:
        (shelf.home() / FILE).unlink(missing_ok=True)
    for s in (shelf.CREATORS, shelf.REELS):
        for x in s.items():
            if x.get("rest") and x["id"] not in old(s.name):
                s._change(x["id"], rest=False)


def end(which: dict[str, Iterable[str]]) -> None:
    """No more training on these. One that was never looked at is left alone from now on; the others keep what they gave."""
    for s in (shelf.CREATORS, shelf.REELS):
        L = [x for x in s.items() if x["id"] in set(which.get(s.name) or ())]
        for x in L:
            if not learn.studied(x) or train.usable(train.state(), [x]) is None:
                s._change(x["id"], rest=True)
        train.end(L)
