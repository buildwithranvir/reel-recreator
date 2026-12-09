"""What the user changed in CapCut, in the projects this app made: the best lesson there is.

A project of ours names its media capcut_media/<reel id>-<n>/shotNN.mp4 and "NN word.mov", so each piece on CapCut's
timeline can be traced back to the plan it came from. Only read, never written: CapCut's projects are the user's.
"""
from __future__ import annotations

import hashlib
import json
import logging
import re
import sqlite3
from pathlib import Path

from ..paths import reelforge_home
from . import taste

log = logging.getLogger(__name__)
SHOT = re.compile(r"shot(\d+)\.mp4$", re.I)
WORD = re.compile(r"^(\d+) .*\.mov$", re.I)
ADDED = ("transitions", "video_effects", "effects", "filters", "color_curves", "hsl", "primary_color_wheels", "stickers")


def _plan_of(rid: str, folder: Path | None = None) -> dict | None:
    """The plan a project was made from: kept with its media, or in the reel's folder if that is still there."""
    if folder is not None and (folder / "reelforge_plan.json").is_file():
        return json.loads((folder / "reelforge_plan.json").read_text(encoding="utf-8"))
    roots = []
    db = reelforge_home() / "jobs.sqlite3"
    if db.is_file():
        try:
            with sqlite3.connect(f"file:{db}?mode=ro", uri=True) as c:
                roots = [Path(r[0]) for r in c.execute("select out_dir from jobs where out_dir is not null") if r[0]]
        except sqlite3.Error:
            pass
    for r in roots:
        if r.name == rid and (r / "plan.json").is_file():
            return json.loads((r / "plan.json").read_text(encoding="utf-8"))
    return None


def read(content: dict) -> dict:
    """What is in a CapCut project: {rid, shots: {n: (seconds on screen, speed)}, words: set, own_video, texts, added: {kind: n}}."""
    mats = content.get("materials", {})
    by_id = {m["id"]: m for m in mats.get("videos", [])}
    rid, shots, words, own, folder = None, {}, set(), 0, None
    for t in content.get("tracks", []):
        for s in t.get("segments", []):
            m = by_id.get(s.get("material_id"))
            if not m:
                continue
            p = Path(str(m.get("path", "")).replace("\\", "/"))
            if "capcut_media" not in p.parts:
                own += t.get("type") == "video"
                continue
            rid = rid or re.sub(r"-\d+$", "", p.parent.name)
            folder = folder or p.parent
            if (g := SHOT.search(p.name)):
                n = int(g.group(1))
                d = shots.get(n, (0.0, 1.0))
                shots[n] = (d[0] + s["target_timerange"]["duration"] / 1e6, float(s.get("speed", 1.0)))
            elif (g := WORD.match(p.name)):
                words.add(int(g.group(1)))
    added = {k: len(mats.get(k) or []) for k in ADDED if mats.get(k)}
    return {"rid": rid, "folder": folder, "shots": shots, "words": words, "own_video": own, "texts": len(mats.get("texts") or []), "added": added}


def compare(E: dict, got: dict) -> tuple[list[str], dict]:
    """(lessons in words, changes to make to taste) from a plan and what the project holds now."""
    said, change = [], {"moments": {}}
    fps = E["fps"]
    starts = [0, *[s["end"] for s in E["shots"][:-1]]]
    gone = [n for n in range(1, len(E["shots"]) + 1) if n not in got["shots"]]
    for n in gone:
        s = E["shots"][n - 1]
        if s.get("card") is None and s.get("src"):
            change["moments"][taste.key(s["src"], s["t"])] = -1.0
    kept = [n for n in got["shots"] if 1 <= n <= len(E["shots"])]
    for n in kept:
        s = E["shots"][n - 1]
        planned = (s["end"] - starts[n - 1]) / fps
        if got["shots"][n][0] < .5 * planned and s.get("src"):  # cut down to a blink
            change["moments"][taste.key(s["src"], s["t"])] = -.5
        elif s.get("src"):
            change["moments"].setdefault(taste.key(s["src"], s["t"]), .15)
    if gone:
        said.append(f"You took out {len(gone)} {'shot' if len(gone) == 1 else 'shots'}: those moments are picked less.")
    if got["own_video"]:
        said.append(f"You put in {got['own_video']} clip{'s' if got['own_video'] > 1 else ''} of your own.")
    caps = [k for k, d in enumerate(E["words"]) if not d.get("behind")]
    behind = [k for k, d in enumerate(E["words"]) if d.get("behind")]
    lost = [k for k in caps if k not in got["words"]]
    if caps and len(lost) / len(caps) > .4:
        change["thin"] = True
        said.append(f"You deleted {len(lost)} of {len(caps)} captions: fewer captions from now on.")
    if behind and not any(k in got["words"] for k in behind):
        change["chrome"] = .8
        said.append("You took out the big words behind you: fewer of them.")
    if got["texts"]:
        said.append(f"You typed {got['texts']} {'caption' if got['texts'] == 1 else 'captions'} yourself.")
    if got["added"]:
        said.append("You added " + ", ".join(f"{n} {k.replace('_', ' ')}" for k, n in got["added"].items()) + ".")
    return said, change


def learn(change: dict) -> None:
    with taste._lock:
        t = taste._raw()
        for k, v in change["moments"].items():
            t["moments"][k] = round(min(3, max(-3, t["moments"].get(k, 0) + v)), 2)
        if change.get("chrome"):
            t["text"]["chrome"] = round(max(.2, t["text"]["chrome"] * change["chrome"]), 3)
        if change.get("thin") and not any(r["effect"].get("thin") for r in t["rules"]):
            t["rules"].append({"id": "capcut-thin", "when": __import__("time").time(), "text": "(from your CapCut edits)",
                               "say": "Fewer captions: only the words that matter.", "effect": {"thin": .5}})
        taste._save(t)


def scan(seen: dict, root: Path | None = None) -> list[tuple[str, str]]:
    """Learn from every project of ours that changed since it was last looked at. seen: {project: digest}, updated.
    Returns [(project, lesson)]."""
    from ..writers.capcut import capcut_drafts_root

    root = root or capcut_drafts_root()
    if root is None:
        return []
    out = []
    for d in sorted(root.iterdir()):
        f, mark = d / "draft_content.json", d / "reelforge.json"
        if not f.is_file() or not mark.is_file():  # not one of ours
            continue
        try:
            raw = f.read_bytes()
            dig = hashlib.sha256(raw).hexdigest()
            if seen.get(d.name) == dig:
                continue
            seen[d.name] = dig
            if json.loads(mark.read_text(encoding="utf-8")).get("sha256") == dig:  # as we wrote it
                continue
            got = read(json.loads(raw.decode("utf-8")))
            E = _plan_of(got["rid"], got["folder"]) if got["rid"] else None
            if E is None or not got["shots"]:
                continue
            said, change = compare(E, got)
            if said:
                learn(change)
                out += [(d.name, s) for s in said]
        except Exception as exc:  # a project being saved right now, or an older format
            log.warning("CapCut project %s: %s", d.name, exc)
    return out
