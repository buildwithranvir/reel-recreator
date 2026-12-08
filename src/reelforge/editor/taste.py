"""What the user likes. Every verdict and every change made by hand moves these numbers, and the next edit is planned with
them. Kept in taste.json in ReelForge's folder; nothing leaves the computer."""
from __future__ import annotations

import json
import threading
import time
from pathlib import Path

from ..paths import reelforge_home

_lock = threading.Lock()

# where it starts: the user's own words so far (docs/editing-lessons.md)
START = {
    "tr": {"flash": 1.5, "whipl": 1.0, "whipr": 1.0, "whipu": .6, "whipd": .5, "zoomin": .4, "zoomout": .3, "spin": .5, "burn": .4,
           "blink": .3, "mask": .8},
    "fx": {"pflash": 1.4, "light": 1.0},
    "text": {"glass": 1.4, "chrome": .7},
    "zoom": 1.0,
    "moments": {},  # "clip|half seconds": liked (+) or thrown out (-)
    "used": {},  # "clip|half seconds": how often it has been used
    "edits": 0,
    "log": [],
    "notes": [],
}
NAMES = {"flash": "flashes", "whipl": "whips to the left", "whipr": "whips to the right", "whipu": "whips up", "whipd": "whips down",
         "zoomin": "zoom-throughs", "zoomout": "zoom-backs", "spin": "spins", "burn": "light burns", "blink": "blinks",
         "mask": "reveals from behind you", "pflash": "flashes on you", "light": "light on you", "glass": "see-through words",
         "chrome": "chrome words"}


def _path() -> Path:
    return reelforge_home() / "taste.json"


def load() -> dict:
    t = json.loads(json.dumps(START))
    if _path().is_file():
        try:
            saved = json.loads(_path().read_text(encoding="utf-8"))
        except ValueError:
            saved = {}
        for k, v in saved.items():
            if isinstance(t.get(k), dict):
                t[k].update(v)
            else:
                t[k] = v
    return t


def _save(t: dict) -> None:
    tmp = _path().with_suffix(".tmp")
    tmp.write_text(json.dumps(t, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(_path())


def key(src: str, t: float) -> str:
    return f"{Path(src).name}|{int(t * 2)}"


def _move(t: dict, part: str, k: str, by: float) -> None:
    t[part][k] = round(min(3.0, max(.05, t[part].get(k, 1.0) * by)), 3)


def _say(t: dict, text: str) -> None:
    if not t["log"] or t["log"][-1]["text"] != text:
        t["log"].append({"when": time.time(), "text": text})
    t["log"] = t["log"][-200:]


def learn_used(E: dict) -> None:
    """A new edit is done: show its moments less next time."""
    with _lock:
        t = load()
        for s in E["shots"]:
            k = key(s["src"], s["t"])
            t["used"][k] = t["used"].get(k, 0) + 1
        t["edits"] += 1
        _save(t)


def learn_changes(old: dict, shots: list[dict], words: list[dict]) -> None:
    """The user changed an edit by hand. old: the plan before."""
    with _lock:
        t = load()
        for c in shots:
            s = old["shots"][int(c["i"])]
            if c.get("option") is not None:
                new = s["options"][int(c["option"])]
                a, b = key(s["src"], s["t"]), key(new["src"], new["t"])
                if a != b:
                    t["moments"][a] = round(max(-3, t["moments"].get(a, 0) - 1), 2)
                    t["moments"][b] = round(min(3, t["moments"].get(b, 0) + .5), 2)
                    _say(t, f"You swapped out a moment of {Path(s['src']).name}. It will be picked less.")
            for part, name in (("tr", "tr"), ("fx", "fx")):
                if name not in c:
                    continue
                was = s.get("tr") if name == "tr" else (s["fx"][0][0] if s.get("fx") else None)
                if was and c[name] != was and was in t[part]:
                    _move(t, part, was, .8)
                    _say(t, f"Fewer {NAMES.get(was, was)}.")
                if c[name] and c[name] != was and c[name] in t[part]:
                    _move(t, part, c[name], 1.2)
                    _say(t, f"More {NAMES.get(c[name], c[name])}.")
            if c.get("zoom") == "none":
                t["zoom"] = round(max(.2, t["zoom"] * .93), 3)
                _say(t, "Less zooming.")
            elif c.get("zoom") in ("in", "out"):
                t["zoom"] = round(min(1.5, t["zoom"] * 1.05), 3)
                _say(t, "A little more zooming.")
        fixed = [(old["words"][int(c["i"])]["t"], str(c["t"]).strip()) for c in words if str(c.get("t") or "").strip()]
        for a, b in fixed:
            if a != b:
                _say(t, f"You corrected the caption “{a}” to “{b}”.")
        _save(t)


def learn_verdict(E: dict, verdict: dict, note: str, reel: str) -> list[str]:
    """verdict: {zooms, transitions, text, effects, clips: 1 or -1}. Returns what was learned, in words."""
    said = []
    with _lock:
        t = load()
        v = {k: (1 if x > 0 else -1) for k, x in verdict.items() if x}
        if "zooms" in v:
            t["zoom"] = round(min(1.5, max(.2, t["zoom"] * (1.08 if v["zooms"] > 0 else .7))), 3)
            said.append("Keeping the zooms like this." if v["zooms"] > 0 else "Calmer zooms from now on.")
        for word, part, seen in (("transitions", "tr", {s["tr"] for s in E["shots"] if s.get("tr")}),
                                 ("effects", "fx", {f[0] for s in E["shots"] for f in s.get("fx") or ()}),
                                 ("text", "text", {w["style"] for w in E["words"] if w.get("style")})):
            hit = [k for k in seen if k in t[part]]
            if word in v and hit:
                for k in hit:
                    _move(t, part, k, 1.15 if v[word] > 0 else .75)
                said.append(("More " if v[word] > 0 else "Fewer ") + ", ".join(sorted(NAMES.get(k, k) for k in hit)) + ".")
        if "clips" in v:
            for s in E["shots"]:
                k = key(s["src"], s["t"])
                t["moments"][k] = round(min(3, max(-3, t["moments"].get(k, 0) + .4 * v["clips"])), 2)
            said.append("Picking moments like these again." if v["clips"] > 0 else "Picking other moments of your clips next time.")
        for x in said:
            _say(t, x)
        if note.strip():
            t["notes"].append({"when": time.time(), "reel": reel, "text": note.strip()[:1000]})
        _save(t)
    return said


def reset() -> None:
    with _lock:
        _path().unlink(missing_ok=True)
