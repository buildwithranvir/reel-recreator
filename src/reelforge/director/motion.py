"""Motion graphics: fills a finished scene with words, checks how it looks, draws it to a video.

A scene never lays anything out by request: it takes words, numbers and pictures. `render` first looks at still
pictures of every scene (text cut off, outside the frame, too small) and only draws the ones that pass.
"""
from __future__ import annotations

import hashlib
import json
import re
import shutil
import subprocess
import tempfile
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

from ..ffmpeg import _CREATE_NO_WINDOW
from ..paths import models_dir
from . import doing

HERE = Path(__file__).parent / "motion"
BROWSER = Path(__file__).resolve().parents[3] / "ui" / "node_modules" / "playwright-core"
SIZES = {"wide": (1920, 1080), "tall": (1080, 1920)}
PLACES = ("full", "left", "right", "top", "bottom")
FONTS = (("Display", "BricolageGrotesque-700", 700), ("Text", "Geist-500", 500), ("Text", "Geist-600", 600), ("Mono", "JetBrainsMono-500", 500), ("Serif", "DMSerifDisplay-400", 400),
         ("Grotesk", "SpaceGrotesk-700", 700), ("Condensed", "BarlowCondensed-700", 700))

# scene -> (fields that must be there, the field that is a list and how many parts it takes, shortest time it can be read in)
SCENES: dict[str, tuple[tuple[str, ...], tuple[str, int, int] | None, float]] = {
    "words": (("text",), None, 1.8),
    "title": (("title",), None, 2.0),
    "list": (("items",), ("items", 2, 6), 3.0),
    "chat": (("ask",), None, 4.0),
    "diagram": (("nodes",), ("nodes", 2, 8), 3.5),
    "versus": (("a", "b", "rows"), ("rows", 1, 5), 3.5),
    "bars": (("bars",), ("bars", 2, 6), 3.0),
    "number": (("value",), None, 2.0),
    "tokens": (("text",), None, 4.0),
    "code": (("lines",), ("lines", 1, 12), 3.5),
    "browser": (("image",), None, 3.0),
    "placed": (("things",), ("things", 1, 40), 0.3),  # measured in a reel, see pattern.py
    "studio": (("plan",), None, 1.0),  # what the AI composes itself, see invent.py
}


class MotionError(ValueError):
    """This scene cannot be shown with these words."""


# ---- colours -------------------------------------------------------------------------------------------------------
def _rgb(c: str) -> tuple[int, int, int]:
    m = re.fullmatch(r"#?([0-9a-fA-F]{6})", c.strip())
    if not m:
        raise MotionError(f"not a colour: {c[:20]}")
    return tuple(int(m[1][k:k + 2], 16) for k in (0, 2, 4))  # type: ignore[return-value]


def contrast(a: str, b: str) -> float:
    """1 (the same) to 21 (black on white)."""
    def lum(c: str) -> float:
        v = [x / 255 for x in _rgb(c)]
        r, g, bl = [x / 12.92 if x <= 0.04045 else ((x + 0.055) / 1.055) ** 2.4 for x in v]
        return 0.2126 * r + 0.7152 * g + 0.0722 * bl
    x, y = sorted((lum(a), lum(b)), reverse=True)
    return (x + 0.05) / (y + 0.05)


def _toward(c: str, goal: str, k: float) -> str:
    return "#" + "".join(f"{round(p + (q - p) * k):02x}" for p, q in zip(_rgb(c), _rgb(goal)))


def theme(accent: str = "#2a3cff", mode: str = "light") -> dict:
    """The look of a whole video from one colour. A colour too close to the ground is made darker (or lighter) until it can be read."""
    if mode not in ("light", "dark"):
        raise MotionError("mode is light or dark")
    ground, goal = ("#ffffff", "#000000") if mode == "light" else ("#232936", "#ffffff")
    base, k = "#" + "".join(f"{v:02x}" for v in _rgb(accent)), 0.0
    out = base
    while contrast(out, ground) < 3 and k < 1:
        k += 0.05
        out = _toward(base, goal, k)
    on = max(("#ffffff", "#14161c"), key=lambda c: contrast(c, out))
    if on != "#ffffff" and contrast("#ffffff", out) >= 4:
        on = "#ffffff"
    return {"mode": mode, "own": base, "vars": {"accent": out, "on-accent": on}}


# ---- colour worlds -------------------------------------------------------------------------------------------------
# One strong colour for everything in a picture, as measured in the videos the user likes: ground, cards, lines and light all belong to it.
# A world is only colour and light. What stands in it, and how it moves, is thought up for every moment.
# name: (what it is good for, light or dark, how its light falls, letters, colours)
_DARK = {"rim": "rgba(255,255,255,.20)", "fall": "rgba(0,0,0,.62)", "shade": "rgba(0,0,0,.55)", "on-accent": "#0b0b10"}
_LIGHT = {"rim": "#ffffff", "shade": "rgba(60,50,30,.10)", "on-accent": "#ffffff", "frame": "#15161b"}
WORLDS: dict[str, tuple[str, str, str, str, dict[str, str]]] = {
    "violet": ("AI models, computing power, how something works inside", "dark", "arc", "grotesk", _DARK | {"ground": "#070416", "lamp": "#5a3cf0", "lamp2": "#2a1c8c", "ink": "#f6f4ff", "soft": "#aaa2d6", "card": "#1c173d", "card2": "#2b2458", "line": "rgba(158,140,255,.30)", "accent": "#a48dff", "frame": "#0b0820"}),
    "lime": ("free, saving money, allowed, more of something", "dark", "corners", "condensed", _DARK | {"ground": "#080907", "lamp": "#a0ce3d", "lamp2": "#55701f", "ink": "#f7faef", "soft": "#a3aa95", "card": "#191d14", "card2": "#272d1e", "line": "rgba(190,230,90,.24)", "accent": "#b9e83c", "frame": "#0c0e08"}),
    "ember": ("effort, limits, a plan that runs out, what most people get wrong", "dark", "floor", "bold", _DARK | {"ground": "#120d0a", "lamp": "#c4542c", "lamp2": "#5a2a18", "ink": "#fff6f0", "soft": "#bfa397", "card": "#2a1a13", "card2": "#3c261c", "line": "rgba(255,150,110,.26)", "accent": "#ff8a5f", "frame": "#140b07"}),
    "cream": ("documents, notes, study, calm explaining", "light", "paper", "bold", _LIGHT | {"ground": "#ece9df", "lamp": "#ffffff", "lamp2": "#fff7e2", "ink": "#17181c", "soft": "#6b685e", "card": "#ffffff", "card2": "#f1efe7", "line": "rgba(40,34,18,.12)", "accent": "#0b63f0", "fall": "rgba(70,58,28,.30)"}),
    "coral": ("people, fun, asking the viewer to do something", "light", "waves", "grotesk", _LIGHT | {"ground": "#ffbda6", "lamp": "#ffe0d2", "lamp2": "#ff9c7d", "ink": "#2a0f0a", "soft": "#80483a", "card": "#fff8f4", "card2": "#ffe6dc", "line": "rgba(110,30,10,.14)", "accent": "#d2361a", "fall": "rgba(140,45,20,.38)"}),
    "ocean": ("internet, cloud, servers, data that travels", "dark", "corners", "grotesk", _DARK | {"ground": "#031216", "lamp": "#17a7b5", "lamp2": "#0b4c66", "ink": "#eefcff", "soft": "#8fb6bf", "card": "#0c272e", "card2": "#143a43", "line": "rgba(90,220,230,.26)", "accent": "#4fe3e0", "frame": "#041114"}),
    "gold": ("the best one, winning, value, a price", "dark", "halo", "serif", _DARK | {"ground": "#0f0b04", "lamp": "#c98d1e", "lamp2": "#5b3f0c", "ink": "#fffaf0", "soft": "#bfae8a", "card": "#251c0c", "card2": "#372a13", "line": "rgba(255,205,100,.26)", "accent": "#ffc94a", "frame": "#120d05"}),
    "mint": ("privacy, safe, runs at home, healthy, easy", "light", "grid", "bold", _LIGHT | {"ground": "#d5efe0", "lamp": "#f6fffa", "lamp2": "#b4e3c9", "ink": "#0c231a", "soft": "#4d6c5e", "card": "#ffffff", "card2": "#e6f6ed", "line": "rgba(10,80,50,.14)", "accent": "#0a7d50", "fall": "rgba(15,80,50,.28)"}),
    "cobalt": ("one strong statement, a turning point", "dark", "waves", "bold", _DARK | {"ground": "#1c36e6", "lamp": "#5f7bff", "lamp2": "#1021a0", "ink": "#ffffff", "soft": "#c9d2ff", "card": "#1328b4", "card2": "#2a43d6", "line": "rgba(255,255,255,.30)", "accent": "#ffe14d", "frame": "#0a1666", "fall": "rgba(3,10,80,.55)"}),
    "rose": ("problems, warnings, what goes wrong, losing something", "dark", "floor", "condensed", _DARK | {"ground": "#14060c", "lamp": "#d02a5c", "lamp2": "#5e1230", "ink": "#fff3f6", "soft": "#c89aa9", "card": "#2c101b", "card2": "#421a2a", "line": "rgba(255,120,160,.26)", "accent": "#ff7299", "frame": "#17060d"}),
    "sky": ("apps, websites, phones, downloading and installing", "light", "corners", "grotesk", _LIGHT | {"ground": "#cfe3ff", "lamp": "#ffffff", "lamp2": "#9cc4ff", "ink": "#0d1b36", "soft": "#526484", "card": "#ffffff", "card2": "#e8f1ff", "line": "rgba(20,60,140,.14)", "accent": "#1557e6", "fall": "rgba(25,65,150,.32)"}),
    "graphite": ("code, tools, settings, technical detail", "dark", "grid", "mono", _DARK | {"ground": "#0c0d0f", "lamp": "#5c6470", "lamp2": "#2a2f37", "ink": "#f5f6f8", "soft": "#a0a6b0", "card": "#1c1f24", "card2": "#2a2e35", "line": "rgba(255,255,255,.17)", "accent": "#6fd08c", "frame": "#08090a"}),
}


def world(name: str, own: str = "") -> dict:
    """The look of one graphic. own: the user's colour, kept for the case that they choose one look for the whole video."""
    _, mode, light, _, colours = WORLDS[name]
    return {"mode": mode, "own": own, "world": name, "falls": light, "vars": dict(colours)}


# ---- words ---------------------------------------------------------------------------------------------------------
_ONES = "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen".split()
_TENS = "twenty thirty forty fifty sixty seventy eighty ninety".split()
_BIG = {"hundred": 100, "thousand": 1_000, "lakh": 100_000, "million": 1_000_000, "crore": 10_000_000, "billion": 1_000_000_000, "trillion": 1_000_000_000_000}
_SHORT = {"k": 1e3, "m": 1e6, "b": 1e9, "t": 1e12, "x": 1}
_NUM = re.compile(r"(?<![\w.])(\d[\d,]*(?:\.\d+)?)\s?(k|m|b|t|x)?(?:(?![a-z])|(?=(?:[kmgt]b|ms|hz|fps|px|km|kg|cm|mm|hrs?|mins?|secs?|rs)\b))", re.I)  # "16GB" is a number too


def numbers(text: str) -> set[float]:
    """Every number in the text, written ("$1,200", "1.2K") or said ("twelve hundred", "two million")."""
    found: set[float] = set()
    text = text.lower()
    text = re.sub(r"(?<![\w-])[a-z][a-z0-9.]*(?=[\w.-]*\d)(?:[-_][a-z0-9.]+)+", "name", text)  # "Llama-3-8B" is what a thing is called, not a claim
    for m in _NUM.finditer(text):
        v = float(m[1].replace(",", ""))
        tail = re.match(r"\s*(" + "|".join(_BIG) + r")\b", text[m.end():])
        found.add(round(v * _SHORT.get(m[2] or "", 1), 6))
        if tail:
            found.add(round(v * _BIG[tail[1]], 6))
    total = part = 0.0
    going = False
    for w in re.findall(r"[a-z]+|[^\sa-z]", text.replace("-", " ")) + ["."]:
        if w in _ONES:
            part += _ONES.index(w)
        elif w in _TENS:
            part += (_TENS.index(w) + 2) * 10
        elif w in _BIG and going:
            if w == "hundred":
                part *= 100
            else:
                total += part * _BIG[w]
                part = 0
        elif w == "and" and going:
            continue
        else:
            if going:
                found.add(round(total + part, 6))
            total = part = 0.0
            going = False
            continue
        going = True
    return found


def _strings(v) -> list[str]:
    if isinstance(v, str):
        return [v]
    if isinstance(v, dict):
        return [s for k, q in v.items() if k not in ("id", "icon", "logo", "image", "url", "kind", "show_as") for s in _strings(q)]
    if isinstance(v, (list, tuple)):
        return [s for q in v for s in _strings(q)]
    return [str(v)] if isinstance(v, (int, float)) and not isinstance(v, bool) else []


def invented(scene: str, props: dict, said: str) -> list[str]:
    """Numbers the graphic shows that were never said. Order numbers of a chapter, places and times do not count."""
    skip = {"cues", "focus", "at", "mark", "best", "links", "phone", "loop"} | ({"number"} if scene == "title" else set())
    if scene in ("code", "browser"):
        return []
    known = numbers(said)
    return sorted({s for s in _strings({k: v for k, v in props.items() if k not in skip}) if numbers(s) - known})


def validate(scene: str, props: dict, dur: float) -> None:
    if scene not in SCENES:
        raise MotionError(f"no scene called {scene}")
    need, many, least = SCENES[scene]
    for k in need:
        if props.get(k) in (None, "", [], {}):
            raise MotionError(f"{scene} needs {k}")
    if many:
        k, lo, hi = many
        if not isinstance(props[k], (list, tuple)) or not lo <= len(props[k]) <= hi:
            raise MotionError(f"{scene} takes {lo} to {hi} {k}")
    if dur < least:
        raise MotionError(f"{scene} cannot be read in {dur:.1f} s, it needs {least} s")


# ---- drawing -------------------------------------------------------------------------------------------------------
@dataclass
class Shot:
    """One graphic of a video."""
    scene: str
    props: dict
    dur: float
    shape: str = "wide"
    place: str = "full"
    clear: bool = False      # see-through, to lie over the footage
    theme: dict = field(default_factory=theme)
    fps: int = 30


@dataclass
class Drawn:
    path: Path | None        # None: it did not pass, show something else
    faults: list[str]


def ready() -> str:
    """Empty when graphics can be drawn, otherwise what is missing."""
    if not shutil.which("node"):
        return "Node.js is not installed"
    if not BROWSER.is_dir():
        return "the drawing browser is missing (run npm install in the ui folder)"
    return "" if shutil.which("ffmpeg") else "ffmpeg is not installed"


@lru_cache(maxsize=1)
def _look() -> str:
    """Changes whenever a scene's code changes, so old drawings are not reused."""
    h = hashlib.sha1()
    for f in sorted(p for p in HERE.rglob("*") if p.suffix in (".js", ".mjs", ".css", ".html")):
        h.update(f.read_bytes())
    return h.hexdigest()


def _job(s: Shot, files: dict[str, str]) -> dict:
    validate(s.scene, s.props, s.dur)
    if s.shape not in SIZES or s.place not in PLACES:
        raise MotionError("unknown shape or place")
    w, h = SIZES[s.shape]
    props = dict(s.props)
    look = dict(s.theme)
    if s.scene == "studio":  # the room and the letters are part of the design
        room = {"paper": "light", "grid": "light", "night": "dark", "glow": "dark", "colour": "dark"}
        g = s.props["plan"].get("ground")
        w_ = s.props["plan"].get("world")
        if w_ in WORLDS and not look.get("fixed"):
            look = world(w_, look.get("own", ""))
        elif s.clear:
            look = theme(look.get("own") or look["vars"]["accent"], "dark")
        elif g in room and not look.get("fixed"):
            look = theme(look.get("own") or look["vars"]["accent"], room[g]) | {"ground": g}
            if g == "colour":
                look["vars"] = {"accent": look["vars"]["accent"] if contrast("#ffffff", look["vars"]["accent"]) >= 3.4 else _toward(look["vars"]["accent"], "#000000", 0.35), "on-accent": "#ffffff"}
        look["letters"] = s.props["plan"].get("letters", "")
    stamp = ""
    if s.scene == "browser":
        p = Path(props["image"])
        if not p.is_file() or p.suffix.lower() not in (".png", ".jpg", ".jpeg", ".webp"):
            raise MotionError("the picture of the page is missing")
        d = hashlib.sha1(p.read_bytes()).hexdigest()
        files[d + p.suffix.lower()] = str(p)
        props["image"], stamp = f"/f/{d}{p.suffix.lower()}", d
    folder = models_dir() / "fonts" / "google"
    fonts = []
    if s.scene == "placed":
        props = json.loads(json.dumps(props))
        for q in props["things"]:
            for p in q.get("pictures") or []:
                f = Path(p.pop("file"))
                if not f.is_file():
                    raise MotionError("a cut-out picture is missing")
                d = hashlib.sha1(f.read_bytes()).hexdigest()
                files[d + ".png"], p["image"] = str(f), f"/f/{d}.png"
        for f in sorted({p["font"] for q in props["things"] for p in [*(q.get("text") or []), *([q] if q.get("line") else [])]}):
            if not (folder / f"{f}.ttf").is_file():
                raise MotionError(f"the letters {f} are missing")
            files[f"{f}.ttf"] = str(folder / f"{f}.ttf")
            fonts.append({"name": f, "url": f"/f/{f}.ttf", "weight": 400})
    for name, f, weight in FONTS:
        if (folder / f"{f}.ttf").is_file():
            files[f"{f}.ttf"] = str(folder / f"{f}.ttf")
            fonts.append({"name": name, "url": f"/f/{f}.ttf", "weight": weight})
    job = dict(scene=s.scene, props=props, theme={**look, "fonts": fonts}, w=w, h=h, dur=round(s.dur, 3), fps=s.fps, place=s.place, clear=s.clear)
    job["id"] = hashlib.sha1((_look() + stamp + json.dumps(job, sort_keys=True, ensure_ascii=False)).encode()).hexdigest()[:20]
    return job


def _run(jobs: list[dict], files: dict[str, str], pages: int) -> dict[str, dict]:
    if not jobs:
        return {}
    with tempfile.TemporaryDirectory(prefix="motion-") as d:
        f = Path(d) / "jobs.json"
        f.write_text(json.dumps({"jobs": jobs, "files": files, "browser": str(BROWSER), "pages": pages}), encoding="utf-8")
        limit = 60 + sum(20 if j.get("shots") else 30 + j["dur"] * 15 for j in jobs)
        out: dict[str, dict] = {}
        order = [j["id"] for j in jobs]

        def line(x: str) -> None:
            try:
                q = json.loads(x)
            except ValueError:
                return
            if "frame" in q:
                doing.now(f"graphic {order.index(q['job']) + 1} of {len(jobs)}, picture {q['frame']:,} of {q['of']:,}", q["frame"], q["of"])
            elif "id" in q:
                out[q["id"]] = q
                if jobs[0].get("shots"):
                    doing.now(f"{len(out)} of {len(jobs)} drawn", len(out), len(jobs))

        _, _, wrong = doing.run(["node", str(HERE / "render.mjs"), str(f)], line, limit)
    if not out:
        raise RuntimeError("graphics could not be drawn: " + wrong.strip()[-300:])
    return out


SAY = {"outside": "text leaves the picture", "small": "text too small to read", "cut": "text is cut off"}


def render(shots: list[Shot], folder: Path, pages: int = 4) -> list[Drawn]:
    """Draws every graphic into `folder`, in order. The same graphic with the same settings is drawn once and kept."""
    if (why := ready()):
        raise RuntimeError(why)
    folder.mkdir(parents=True, exist_ok=True)
    files: dict[str, str] = {}
    out: list[Drawn | None] = [None] * len(shots)
    want: dict[str, tuple[dict, Path, list[int]]] = {}
    for i, s in enumerate(shots):
        try:
            j = _job(s, files)
        except MotionError as e:
            out[i] = Drawn(None, [str(e)])
            continue
        path = folder / f"{j['id']}{'.mov' if s.clear else '.mp4'}"
        if path.is_file():
            out[i] = Drawn(path, [])
        else:
            want.setdefault(j["id"], (j, path, []))[2].append(i)
    if want:
        with tempfile.TemporaryDirectory(prefix="motion-look-") as d:
            doing.say("Checking every graphic for text that is cut off or too small", by="The drawing engine")
            looks = _run([{**j, "out": str(Path(d) / k), "shots": [round(j["dur"] * q, 3) for q in (0.35, 0.6, 0.82)]} for k, (j, _, _) in want.items()], files, pages)
        good = []
        for k, (j, path, at) in want.items():
            q = looks.get(k, {"error": "nothing came back"})
            faults = [q["error"]] if q.get("error") else sorted({f"{SAY.get(f[1], f[1])}: {f[2]}" for f in q["faults"]})
            if faults:
                for i in at:
                    out[i] = Drawn(None, faults)
            else:
                good.append((k, j, path, at))
        # drawn beside its place and moved there when whole: a stopped run never leaves half a video behind
        half = {k: p.with_name(f"{p.stem}.part{p.suffix}") for k, _, p, _ in good}
        doing.say("Drawing the graphics, picture by picture", by="The drawing engine")
        films = _run([{**j, "out": str(half[k])} for k, j, _, _ in good], files, pages)
        for k, _, path, at in good:
            err = films.get(k, {"error": "nothing came back"}).get("error")
            if not err:
                half[k].replace(path)
            else:
                half[k].unlink(missing_ok=True)
            for i in at:
                out[i] = Drawn(None, [err]) if err else Drawn(path, [])
    return [q for q in out if q is not None]
