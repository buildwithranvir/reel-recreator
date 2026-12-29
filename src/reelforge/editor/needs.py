"""The shot list: what the user should film to recreate a reel, and what they already have."""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path

import numpy as np

from . import moves

SAME = .815  # shots this alike were filmed in one go
HAVE, KIN = .79, .62  # a clip this alike will do; or this alike and the same kind of shot
LEAVE_OUT = {"Text on black", "You getting ready"}


@lru_cache(maxsize=1)
def _kinds():
    z = np.load(Path(__file__).with_name("shotkinds.npz"))
    keep = [i for i, t in enumerate(z["title"]) if str(t) not in LEAVE_OUT]
    return z["emb"][keep], [str(z["title"][i]) for i in keep], [str(z["tip"][i]) for i in keep]


def kind_of(emb: np.ndarray) -> int:
    return int(np.argmax(_kinds()[0] @ emb))


def quality(emb: np.ndarray) -> np.ndarray:
    """How much pictures look like something filmed on purpose, and not the floor, a blur or nothing at all."""
    z = np.load(Path(__file__).with_name("shotkinds.npz"))
    return (emb @ z["good"].T).max(1) - (emb @ z["bad"].T).max(1)


def group(shots: list[dict], who: list[str] | None = None) -> list[list[int]]:
    """Shots that were filmed in one go. who: whose shot each is (see people.py); shots of two people are never one."""
    if who and len(who) == len(shots) and len(set(who)) > 1:
        out = [[ids[k] for k in g] for w in dict.fromkeys(who) for ids in [[i for i, x in enumerate(who) if x == w]] for g in group([shots[i] for i in ids])]
        return sorted(out, key=lambda g: g[0])
    out: list[list[int]] = []
    for i, s in enumerate(shots):
        e = np.asarray(s["emb"], np.float32)
        best = max(out, key=lambda g: np.mean([e @ np.asarray(shots[k]["emb"]) for k in g]), default=None)
        if best is not None and np.mean([e @ np.asarray(shots[k]["emb"]) for k in best]) > SAME:
            best.append(i)
        else:
            out.append([i])
    return out


def shot_list(shots: list[dict], fps: float, lib: dict[str, dict], who: list[str] | None = None) -> list[dict]:
    """[{id, shots, title, tip, seconds, at, clip, quick}] in order of appearance. quick: on screen for a blink, can be left out. lib: {clip id: look()}.
    clip: the clip the user already has for it, each clip counted once, or None."""
    _, titles, tips = _kinds()
    rows, score = [], []
    for g in group(shots, who):
        e = np.mean([np.asarray(shots[k]["emb"], np.float32) for k in g], 0)
        e /= np.linalg.norm(e)
        kind = kind_of(e)
        longest = max(shots[k]["b"] - shots[k]["a"] for k in g) / fps
        total = sum(shots[k]["b"] - shots[k]["a"] for k in g) / fps
        big = max(g, key=lambda k: shots[k]["b"] - shots[k]["a"])
        rows.append(dict(id=len(rows), shots=g, title=titles[kind], tip=tips[kind], at=(shots[big]["a"] + shots[big]["b"]) / 2 / fps,
                         seconds=int(max(5, np.ceil(total + 3))), clip=None, quick=total < .35, whose=who[g[0]] if who else "me"))
        fit = {}
        for cid, c in lib.items():
            if c["dur"] < longest + .3:
                continue
            sim = float(np.max(c["emb"] @ e))
            kinds = [kind_of(q) for q in c["emb"]]
            if sim >= HAVE or sim >= KIN and kinds.count(kind) >= .15 * len(kinds):
                fit[cid] = sim
        score.append(fit)
    seen: dict[str, int] = {}
    for k, q in enumerate(shots):  # older studies only know that the picture swings
        kind = q["how"] if "how" in q else "hand" if str(q.get("tr") or "").startswith("whip") else None
        if kind in moves.CARDS:
            seen.setdefault(kind, k)
    has = {"hand": "swings", "whip": "whips", "cover": "covers", "object": "swings"}
    for kind, k in seen.items():  # one card for every filmed transition in the reel
        title, tip = moves.CARDS[kind]
        rows.append(dict(id=len(rows), shots=[], title=title, tip=tip, at=shots[k]["a"] / fps, seconds=5, quick=True, move=True,
                         clip=next((cid for cid, c in lib.items() if c.get(has.get(kind))), None)))
        score.append({})
    pairs = sorted(((v, i, cid) for i, f in enumerate(score) for cid, v in f.items()), reverse=True)
    taken = set()
    for v, i, cid in pairs:
        if rows[i]["clip"] is None and cid not in taken:
            rows[i]["clip"] = cid
            taken.add(cid)
    return rows
