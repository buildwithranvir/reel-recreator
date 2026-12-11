"""What the user likes. Every verdict and every change made by hand moves these numbers, and the next edit is planned with
them. Kept in taste.json in ReelForge's folder; nothing leaves the computer."""
from __future__ import annotations

import json
import threading
import time
from pathlib import Path

import numpy as np

from ..paths import reelforge_home

_lock = threading.Lock()

# where it starts: the user's own words so far (docs/editing-lessons.md)
START = {
    "tr": {"flash": 1.5, "whipl": 1.0, "whipr": 1.0, "whipu": .6, "whipd": .5, "zoomin": .4, "zoomout": .3, "spin": .5, "burn": .4,
           "blink": .3, "mask": .8, "hand": 1.0},
    "fx": {"pflash": 1.4, "light": 1.0, "spot": .9, "depth": .7},
    "text": {"glass": 1.4, "chrome": .7},
    "zoom": 1.0,
    "pulse": 1.0,  # the picture punching in on the beat
    "ramp": 1.0,  # speed ramps: fast, then slow motion on the beat
    "sfx": .8,
    "look": .5,  # how far each shot leans towards the reel's own colours  # how loud the whooshes and hits are under the song
    "moments": {},  # "clip|half seconds": liked (+) or thrown out (-)
    "used": {},  # "clip|half seconds": how often it has been used
    "weights": {"sim": 1.0, "face": 1.0, "sharp": 1.0, "light": 1.0, "you": 1.0, "again": 1.0, "reuse": 1.0},  # how clips are chosen
    "size": 1.0,  # of captions
    "rules": [],  # what the user wrote: [{id, when, text, say, effect}]
    "edits": 0,
    "log": [],
    "notes": [],
}
NAMES = {"flash": "flashes", "whipl": "whips to the left", "whipr": "whips to the right", "whipu": "whips up", "whipd": "whips down",
         "zoomin": "zoom-throughs", "zoomout": "zoom-backs", "spin": "spins", "burn": "light burns", "blink": "blinks",
         "mask": "reveals from behind you", "hand": "hand swipes", "pflash": "flashes on you", "light": "light on you", "spot": "spotlights on you", "depth": "3D pushes", "glass": "see-through words",
         "chrome": "chrome words"}


def _path() -> Path:
    return reelforge_home() / "taste.json"


def load() -> dict:
    """What to plan with: everything learned, then the user's own rules, which always win."""
    t = _raw()
    t.update(gain=1.0, spot=None, captions=True, swap={}, face=1, thin=1.0)
    for r in t["rules"]:
        e = r["effect"]
        for part in ("tr", "fx", "text"):
            for k, x in e.get(part, {}).items():
                if k in t[part]:
                    t[part][k] = round(t[part][k] * x, 3)
        for k in ("zoom", "size", "gain", "pulse", "ramp", "sfx", "look"):
            if k in e:
                t[k] = round(min(2.0, t[k] * e[k]), 3)
        if "me" in e:
            t["weights"]["you"] = round(min(3.0, max(.3, t["weights"]["you"] * e["me"])), 3)
        for k in ("spot", "captions", "face", "thin"):
            if k in e:
                t[k] = e[k]
        t["swap"].update(e.get("swap", {}))
    return t


def _raw() -> dict:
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
        t = _raw()
        for s in E["shots"]:
            k = key(s["src"], s["t"])
            t["used"][k] = t["used"].get(k, 0) + 1
        t["edits"] += 1
        _save(t)


def learn_changes(old: dict, shots: list[dict], words: list[dict]) -> None:
    """The user changed an edit by hand. old: the plan before."""
    with _lock:
        t = _raw()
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
            if c.get("speed") in ("normal", "ramp") and (c["speed"] == "ramp") != (s.get("ramp") is not None):
                t["ramp"] = round(min(2.0, max(.2, t["ramp"] * (1.12 if c["speed"] == "ramp" else .85))), 3)
                _say(t, "More speed ramps." if c["speed"] == "ramp" else "Fewer speed ramps.")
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
        t = _raw()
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


# ------------------------------------------------------------------ the user's rules

def add_rule(text: str, say: str, effect: dict) -> dict:
    with _lock:
        t = _raw()
        # saying the same thing again replaces it; the opposite takes its place
        same = lambda q: {p: sorted(v) if isinstance(v, dict) else None for p, v in q.items()}  # noqa: E731
        t["rules"] = [r for r in t["rules"] if same(r["effect"]) != same(effect)]
        rule = {"id": f"{time.time_ns():x}", "when": time.time(), "text": text[:300], "say": say, "effect": effect}
        t["rules"].append(rule)
        _save(t)
    return rule


def drop_rule(rid: str) -> bool:
    with _lock:
        t = _raw()
        n = len(t["rules"])
        t["rules"] = [r for r in t["rules"] if r["id"] != rid]
        _save(t)
        return len(t["rules"]) < n


def add_note(text: str, reel: str) -> None:
    with _lock:
        t = _raw()
        t["notes"].append({"when": time.time(), "reel": reel, "text": text.strip()[:1000]})
        _save(t)


# ------------------------------------------------------------------ what practice teaches (editor/trainer.py)

def learn_judge(report: dict) -> list[str]:
    """What keeps coming back when the Judge puts an edit next to its reel becomes the way captions start out: bigger or
    smaller, solid or see-through. Returns what was learned, in words."""
    said = []
    f = report.get("findings", [])
    sizes = [x["fix"]["factor"] for x in f if x["kind"] == "line.size" and x.get("fix")]
    solid = sum(1 for x in f if x["kind"] == "line.alpha" and (x.get("fix") or {}).get("value", 0) >= 1)
    clear = sum(1 for x in f if x["kind"] == "line.alpha" and (x.get("fix") or {}).get("value", 1) < 1)
    with _lock:
        t = _raw()
        if len(sizes) >= 3:
            k = float(np.median(sizes))
            if k > 1.3 and t["size"] < 1.6:
                t["size"] = round(min(1.6, t["size"] * 1.05), 3)
                said.append("Next to the reels, captions were too small. They start a little bigger now.")
            elif k < .77 and t["size"] > .7:
                t["size"] = round(max(.7, t["size"] * .95), 3)
                said.append("Next to the reels, captions were too big. They start a little smaller now.")
        if solid >= 3 and solid > 2 * clear and t["text"]["glass"] > .4:
            t["text"]["glass"] = round(max(.4, t["text"]["glass"] * .92), 3)
            said.append("The reels set captions solid. Fewer see-through ones.")
        elif clear >= 3 and clear > 2 * solid and t["text"]["glass"] < 2.5:
            t["text"]["glass"] = round(min(2.5, t["text"]["glass"] * 1.08), 3)
            said.append("The reels set captions see-through. More of them.")
        if said:
            _save(t)
    if report.get("match") is not None:
        said.append(f"Next to the reel: {report['match']:.0f}% alike.")
    return said


def learn_practice(pairs: list, changes: list[dict], E: dict) -> list[str]:
    """pairs: [(what the better pick was like, what the worse one was like)]. Returns what was learned, in words."""
    said = []
    with _lock:
        t = _raw()
        w = t["weights"]
        before = dict(w)
        for win, lose in pairs:
            for k in w:
                w[k] = round(min(2.5, max(.8 if k == "you" else .4, w[k] + .12 * max(-1.0, min(1.0, lose.get(k, 0) - win.get(k, 0))))), 4)
        moved = [k for k in w if abs(w[k] - before[k]) > .03]
        names = {"sim": "looking like the reel", "face": "matching faces", "sharp": "sharpness", "light": "matching the light", "you": "showing you",
                 "again": "variety", "reuse": "not repeating clips"}
        if moved:
            k = max(moved, key=lambda q: abs(w[q] - before[q]))
            said.append(f"Choosing clips: {names[k]} counts {'more' if w[k] > before[k] else 'less'} now.")
        bad = [c for c in changes if c.get("bad")]
        for c in bad:
            a, b = key(*c["bad"]), key(*c["good"])
            t["moments"][a] = round(max(-3, t["moments"].get(a, 0) - .5), 2)
            t["moments"][b] = round(min(3, t["moments"].get(b, 0) + .25), 2)
        if bad:
            said.append(f"Replaced {len(bad)} weak {'shot' if len(bad) == 1 else 'shots'}. One {bad[0]['why']}.")
        hard = [c for c in changes if c.get("how")]
        n = max(1, len(E["words"]))
        if sum(c["how"] == "bigger" for c in hard) / n > .12 and t["size"] < 1.3:
            t["size"] = round(min(1.3, t["size"] * 1.05), 3)
            said.append("Captions were too small to read. They are a little bigger now.")
        if sum(c["how"] == "plain" for c in hard) / n > .25 and t["text"]["glass"] > .6:
            t["text"]["glass"] = round(max(.6, t["text"]["glass"] * .95), 3)
            said.append("Some see-through captions were hard to read. Fewer of them.")
        elif hard:
            said.append(f"Made {len(hard)} {'caption' if len(hard) == 1 else 'captions'} easier to read.")
        _save(t)
    return said
