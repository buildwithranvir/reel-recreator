"""The same reel again, with the user in it. pattern.py measured the reel; here its things are given names, the user's sentences are matched to the
reel's, and everything is placed at the moment where the user says the same thing. Nothing is designed here: place, size, colour, letters and order are
the reel's. Recordings of apps and websites are taken over from the reel (borrow.py). The creator's own name, logo, face, voice and filming stay out."""
from __future__ import annotations

import json
import logging
import re
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

import numpy as np

from .. import ffmpeg
from . import borrow, broll, direct, doing, pattern, sides, talk
from .direct import Sentence
from .listen import Said

log = logging.getLogger(__name__)
ENOUGH = 0.35  # so much of the user's lines must have a partner in the reel; below that only order and length are followed
LEAST = 1.0    # nothing is shown for less than this

FILMED = ("app_screen", "photo")  # nothing that is drawn again: the user's own clip stands there, or the reel's recording
TAKEN = "app_screen"              # what is taken over from the reel when the user has no clip of it
KINDS = {"tool_logo": "the logo or name of an app, a tool, a website or a company the video talks about", "creator_mark": "the name, @handle, face logo or watermark of the person who made this video",
         "app_screen": "a screen recording or screenshot of an app or a website", "text_card": "a card, list, label or headline with writing on it", "photo": "a photo or a filmed clip of people, places or things",
         "icon": "an icon, emoji, arrow or simple drawing", "part_of_room": "nothing that was added: furniture, clothes, a hand, a wall"}
NAME = """You log what an editor laid over a filmed video. You see one cut-out of the picture. Say what it is and, in a few words, what it shows. name: the name of the tool or app when it is one you can read or recognise, otherwise empty.
""" + "\n".join(f"{k}: {v}" for k, v in KINDS.items())


def name_things(b, video: Path, P: dict, folder: Path) -> None:
    """The AI looks at every thing once and says what it is. Without it: what the measurements say."""
    import cv2
    W, H = P["size"]
    known: list[dict] = []
    for n, t in enumerate(P["things"]):
        words = " ".join(q["t"] for q in t["text"])
        same = None if t.get("whole") else next((k for k in known if k["colour"] == t["colour"] or words and words == " ".join(q["t"] for q in k["text"]) if abs(k["w"] / t["w"] - 1) < 0.15 and abs(k["h"] / t["h"] - 1) < 0.15), None)
        if same:
            t.update(what=same["what"], name=same["name"], shows=same["shows"])
            continue
        large = t["w"] * t["h"] > 0.2
        t.update(what="photo" if t.get("whole") and not t["calm"] else "app_screen" if large and t["calm"] < 0.75 else "text_card" if len(words) > 16 else "tool_logo" if t["pictures"] else "text_card", name="", shows=words[:80])
        if b is not None:
            at = (t["a"] + t["took"] + t["b"]) / 2
            F = pattern.frames(video, at, at + 0.04, W, H, 30)
            pad = 0.01
            c = F[0][round(max(0, t["y"] - pad) * H):round((t["y"] + t["h"] + pad) * H), round(max(0, t["x"] - pad) * W):round((t["x"] + t["w"] + pad) * W)]
            k = 640 / max(c.shape[:2])
            f = folder / f"{t['id']}.jpg"
            f.parent.mkdir(parents=True, exist_ok=True)
            cv2.imwrite(str(f), cv2.resize(c, None, fx=k, fy=k, interpolation=cv2.INTER_AREA if k < 1 else cv2.INTER_CUBIC))
            form = {"type": "object", "additionalProperties": False, "required": ["what", "name", "shows"], "properties": {"what": {"enum": list(KINDS)}, "name": {"type": "string", "maxLength": 40}, "shows": {"type": "string", "maxLength": 140}}}
            doing.say("Looking at what the reel shows", f"{n + 1} of {len(P['things'])}")
            try:
                got = b.ask(NAME, f"Writing found on it: {words or 'none'}", schema=form, images=[f], heat=0.1, most=160)
                if got["what"] == "part_of_room" and (words or large):  # it was measured as something that came and went, and one can read it
                    got["what"] = t["what"]
                if got["what"] in FILMED and not large and t["calm"] > 0.7 and (words or t["pictures"]):  # a plain ground with a sign or a word on it is a card, whatever stands on it
                    got["what"] = "tool_logo" if t["pictures"] else "text_card"
                if t.get("whole") and got["what"] not in FILMED:  # moving writing, a page, a drawing: it was no filming, so it comes along as it is
                    got["what"] = "app_screen" if t["calm"] else "photo"
                t.update(got)
            except (ValueError, KeyError, OSError) as e:
                log.warning("a thing of the reel was not named: %s", e)
        if not t.get("whole"):
            known.append(t)


# ---- whose sentence is whose -----------------------------------------------------------------------------------------
PAIR = """Two people say about the same thing in a video, each in their own words; one may speak Hindi written in English letters. You get the lines of the REEL and the lines of the USER. For every line of the USER give the number of the reel line that says the same or plays the same part (the hook, the first tool, its price, the ending); 0 when there is none. Usually the order is the same in both. Several lines of the user may belong to one reel line."""


def pair(b, R: list[Sentence], S: list[Sentence]) -> dict[int, int]:
    """own line -> reel line. Only what fits in order is kept: a graphic must not jump back and forth."""
    if b is None or not R or not S:
        return {}
    got: dict[int, int] = {}
    for at in range(0, len(S), 30):
        part = S[at:at + 30]
        form = {"type": "object", "additionalProperties": False, "required": ["pairs"], "properties": {"pairs": {"type": "array", "minItems": len(part), "maxItems": len(part), "items": {
            "type": "object", "additionalProperties": False, "required": ["user", "reel"], "properties": {"user": {"type": "integer", "minimum": at + 1, "maximum": at + len(part)}, "reel": {"type": "integer", "minimum": 0, "maximum": len(R)}}}}}}
        doing.say("Matching what you say to what is said in the reel", f"lines {at + 1} to {at + len(part)} of {len(S)}")
        try:
            d = b.ask(PAIR, "REEL\n" + "\n".join(f"{i + 1}. {s.text}" for i, s in enumerate(R)) + "\n\nUSER\n" + "\n".join(f"{at + i + 1}. {s.text}" for i, s in enumerate(part)), schema=form, heat=0.1, most=40 * len(part) + 100)
            got |= {q["user"] - 1: q["reel"] - 1 for q in d["pairs"] if q["reel"]}
        except (ValueError, KeyError, OSError) as e:
            log.warning("the lines could not be matched: %s", e)
    return in_order(got)


def in_order(got: dict[int, int]) -> dict[int, int]:
    """The most pairs that never go back in the reel."""
    L = sorted(got.items())
    good = lambda q: (len(q), len({r for _, r in q}))  # of two ways the one that uses more of the reel
    best: list[list[tuple[int, int]]] = []
    for i, (s, r) in enumerate(L):
        before = max((best[j] for j in range(i) if L[j][1] <= r), key=lambda q: good([*q, (s, r)]), default=[])
        best.append([*before, (s, r)])
    return dict(max(best, key=good, default=[]))


@dataclass
class Clock:
    """From a moment of the reel to the moment of the user's video that says the same."""
    R: list[Sentence]
    S: list[Sentence]
    pairs: dict[int, int]
    reel: float
    own: float
    ties: list = field(default_factory=list)  # (moment of the reel, moment of the user's video): clips of the reel that stand between two sentences
    loose: bool = field(init=False)  # hardly anything is the same: only order and length are followed

    def __post_init__(self) -> None:
        self.loose = len(self.pairs) < max(1, ENOUGH * min(len(self.S), len(self.R)))

    def __call__(self, t: float) -> float | None:
        if self.loose:
            return self.between(t)
        r = min(range(len(self.R)), key=lambda i: max(self.R[i].a - t, t - self.R[i].b, 0))
        mine = [s for s, q in self.pairs.items() if q == r]
        if not mine:
            return None
        A, B = self.R[r], (self.S[min(mine)], self.S[max(mine)])
        near = min(A.words, key=lambda w: abs(w.a - t))  # the same word, said by the user: that is the moment
        if abs(near.a - t) < 0.7 and (w := said(near.text, [w for s in self.S[min(mine):max(mine) + 1] for w in s.words])):
            return max(0.0, w.a + t - near.a)
        k = (t - A.a) / max(0.2, A.b - A.a)
        return max(0.0, B[0].a + k * (B[1].b - B[0].a)) if 0 <= k <= 1 else max(0.0, B[0].a + (t - A.a) if k < 0 else B[1].b + (t - A.b))

    def between(self, t: float) -> float:
        """The same when the user says nothing like it: between what was matched before and after."""
        ties = [(0.0, 0.0), *sorted([*self.ties, *([] if self.loose else ((self.R[r].a, self.S[s].a) for s, r in self.pairs.items()))]), (max(self.reel, 0.1), self.own)]
        x, y = zip(*((a, b) for i, (a, b) in enumerate(ties) if i == 0 or a > ties[i - 1][0]))
        return float(np.interp(t, x, np.maximum.accumulate(y)))


def flat(s: str) -> str:
    return re.sub(r"[^\w]", "", s.lower())


def said(word: str, L: list[Said]) -> Said | None:
    """The same word, when it is one worth looking for."""
    from rapidfuzz import fuzz
    k = flat(word)
    if len(k) < 4:
        return None
    w = max(L, key=lambda w: fuzz.ratio(k, flat(w.text)), default=None)
    return w if w and fuzz.ratio(k, flat(w.text)) > 84 else None


# ---- what is shown when ----------------------------------------------------------------------------------------------
def schedule(P: dict, clock: Clock, total: float, brand: dict | None = None) -> tuple[list[dict], list[str]]:
    """Every thing of the reel at its moment in the user's video, and what could not be copied, in words."""
    out, notes = [], []
    fits = min(1.0, total / max(0.1, P["seconds"])) if clock.loose else 1.0
    title = lambda t: t.get("name") or " ".join(q["t"] for q in t["text"])[:40] or t.get("shows", "")[:40] or "a graphic"
    for t in P["things"]:
        if t.get("what") in ("creator_mark", "part_of_room"):
            if t["what"] == "creator_mark":
                notes.append(f"Left out: “{title(t)}”, it is the creator's own mark.")
            continue
        if t.get("own"):  # it has a place of its own between two sentences, see sides.py
            continue
        a = clock(t["a"])
        if a is None and t.get("side"):  # whatever is said meanwhile: it still shows what the reel shows
            a = clock.between(t["a"])
        if a is None:
            notes.append(f"Not in your video: “{title(t)}”. The reel shows it while a line is said that you do not say.")
            continue
        z = clock(t["b"])
        least = sides.SHORT if t.get("side") else LEAST
        long = max(least, (t["b"] - t["a"]) * fits)
        z = a + long if z is None or not 0.5 * long <= z - a <= 2 * long else z
        a, z = max(0.0, min(a, total - least)), min(z, total)
        if z - a < least * 0.8:
            continue
        q = json.loads(json.dumps(t)) | {"a": round(a, 3), "b": round(z, 3), "from": t["id"]}
        k = (z - a) / max(0.1, t["b"] - t["a"])
        for p in [*q["text"], *q["pictures"]]:
            if p.get("a"):
                p["a"] = round(p["a"] * min(1.0, k), 2)
        for p in q["text"]:
            if p["t"].lstrip().startswith("@"):  # somebody's handle: the user's own stands there
                p["t"] = (brand or {}).get("handle") or ""
                p["middle"], p["free"] = True, min(1.0, p["w"] * 1.3)
        q["text"] = [p for p in q["text"] if p["t"]]
        out.append(q)
    for x, y in zip(out, out[1:]):  # what gave way to the next thing in the reel does so here too
        r, s = (next(t for t in P["things"] if t["id"] == q["from"]) for q in (x, y))
        if r["b"] <= s["a"] + 0.05 and x["b"] > y["a"]:
            x["b"] = max(x["a"] + 0.5, y["a"])
    return out, notes


def reworded(q: dict, steps: list[dict]) -> dict:
    """A copied thing with the words the user put on it."""
    new = {k: v for s in steps for k, v in (s.get("words") or {}).items()}
    for i, p in enumerate(q["text"]):
        t = new.get(str(i))
        if t is not None and t != p["t"]:
            p["t"], p["middle"], p["free"] = t, True, min(1.0, p["w"] * 1.3)
    return q


def unsaid(L: list[dict], words: list[Said]) -> list[str]:
    """Numbers and prices that stand on a copied card but were not said: the user has to look at them."""
    from .motion import numbers
    known = numbers(" ".join(w.text for w in words))
    return [f"“{p['t']}” is from the reel and you do not say it. Check that it is right." for q in L if q["what"] != "app_screen" for p in q["text"] if numbers(p["t"]) - known]


def shots(L: list[dict]) -> list[tuple[float, float, list[dict]]]:
    """Things that are seen together are drawn together: (from, to, things with times counted from there)."""
    out: list[list] = []
    for q in sorted(L, key=lambda q: q["a"]):
        if out and q["a"] < out[-1][1] + 0.05:
            out[-1][1] = max(out[-1][1], q["b"])
            out[-1][2].append(q)
        else:
            out.append([q["a"], q["b"], [q]])
    keep = ("x", "y", "w", "h", "round", "colour", "colour2", "across", "come", "took", "go", "text", "pictures", "id", "bare")
    return [(a, b, [{k: q[k] for k in keep if k in q} | {"a": round(q["a"] - a, 3), "b": round(q["b"] - a, 3)} for q in T]) for a, b, T in out]


def stand(P: dict) -> float:
    """Where the head of the person in the reel is, from left to right: the user stands there too, so that nothing lies over their face that did not lie over that one."""
    L = [(s["b"] - s["a"], s["face"][0]) for s in P["scenes"] if s["kind"] == "you" and s.get("face")]
    if not L:
        return 0.5
    return round(min(0.72, max(0.28, sum(n * x for n, x in L) / sum(n for n, _ in L))), 3)


def face_at(P: dict, o: dict) -> tuple[float, float, float] | None:
    """Where the maker's face is in the opening, and how high."""
    a = o["cuts"][0] if o["cuts"] else 0.0
    L = [(min(s["b"], o["b"]) - max(s["a"], a), s["face"]) for s in P["scenes"] if s.get("face")]
    n, face = max(L, key=lambda q: q[0], default=(0, None))
    return tuple(face) if face and n > 0.3 else None


def subtitles(look: dict, L: list[Said]) -> list[dict]:
    """The user's words in the reel's subtitles: as many at once, in the same letters, at the same place."""
    from PIL import ImageFont

    from ..paths import models_dir
    from . import captions
    from .polish import SANS
    font = look["font"] if captions.spells(look["font"], " ".join(w.text for w in L)) else SANS
    f = ImageFont.truetype(str(models_dir() / "fonts" / "google" / f"{font}.ttf"), 200)

    def text(q: list[Said]) -> str:
        s = " ".join(w.text for w in q).strip()
        if not look["stops"]:
            s = re.sub(r"[.,;:!?।]+(?=\s|$)", "", s)
        return s.upper() if look["case"] == "upper" else s.lower() if look["case"] == "lower" else s
    wide = lambda q: f.getlength(text(q)) / 200 * look["size"]  # in heights of the picture
    room = max(look["wide"], 0.3) * look["ratio"] * 1.05

    def inside(q: list[Said]) -> float:
        """The middle of the line, moved just so far that none of it leaves the picture."""
        half = min(0.94, wide(q) / look["ratio"]) / 2 + 0.03
        return round(min(max(look["x"], half), 1 - half), 4)
    rows: list[list[Said]] = []
    for s in direct.sentences(L):
        W = s.words
        n = max(1, -(-len(W) // max(1, look["words"])))
        while n < len(W) and any(wide(q) > room for q in parts(W, n)):
            n += 1
        rows += parts(W, n)
    out = []
    bar = look["bar"]
    if not bar and sum(int(look["colour"][i:i + 2], 16) for i in (1, 3, 5)) < 240:  # dark letters always had something light behind them, also when it was not found
        bar = {"colour": "#ffffff", "up": 0.008, "down": 0.006, "side": 0.024}
    for q, nxt in zip(rows, [*rows[1:], None]):
        t = text(q)
        if t:
            b = min(q[-1].b + 0.5, nxt[0].a) if nxt else q[-1].b + 0.4
            out.append({"line": t, "a": round(q[0].a, 3), "b": round(max(b, q[0].a + 0.12), 3), "font": font, "size": look["size"] * min(1.0, 0.94 * look["ratio"] / wide(q)), "ink": look["colour"], "x": inside(q), "y": look["y"]} | ({k: bar[k] for k in ("colour", "up", "down", "side")} if bar else {}))
    return out


def parts(W: list, n: int) -> list[list]:
    """n even parts."""
    at = [round(i * len(W) / n) for i in range(n + 1)]
    return [W[a:b] for a, b in zip(at, at[1:]) if b > a]


# ---- the user's own recordings where the reel shows an app or a filmed clip ------------------------------------------
FIT = """A reel shows a clip while something is said; the user wants the same with their own clips. For every PLACE choose the user's clip that shows the same kind of thing. fits: 8 to 10 when it shows that very thing, 6 to 7 when it shows something close, below 6 when it is another thing."""


def fill(b, want: list[dict], seen: list[dict], S: list[Sentence]) -> dict[str, int]:
    """id of the place -> number of the user's clip. A wrong one is worse than none."""
    use = [i for i, c in enumerate(seen) if c.get("usable") and c.get("what")]
    if b is None or not want or not use:
        return {}
    form = {"type": "object", "additionalProperties": False, "required": ["places"], "properties": {"places": {"type": "array", "maxItems": len(want), "items": {"type": "object", "additionalProperties": False, "required": ["place", "clip", "fits"],
            "properties": {"place": {"type": "integer", "minimum": 1, "maximum": len(want)}, "clip": {"enum": [i + 1 for i in use]}, "fits": {"type": "integer", "minimum": 1, "maximum": 10}}}}}}
    during = lambda q: " ".join(s.text for s in S if s.b > q["a"] and s.a < q["b"])[:240]
    doing.say("Finding your own clips for what the reel shows")
    try:
        got = b.ask(FIT, "PLACES\n" + "\n".join(f"{i + 1}. In the reel: {q.get('name', '')} {q.get('shows', '')}. The user says meanwhile: {during(q)}" for i, q in enumerate(want)) + "\n\nCLIPS\n" + "\n".join(f"{i + 1}. {seen[i]['what']}" for i in use), schema=form, heat=0.1, most=60 * len(want) + 80)["places"]
    except (ValueError, KeyError, OSError) as e:
        log.warning("no clips were chosen for the reel's places: %s", e)
        return {}
    out: dict[str, int] = {}
    for q in sorted(got, key=lambda q: -q["fits"]):
        if q["fits"] >= (8 if want[q["place"] - 1].get("side") else 6) and (i := want[q["place"] - 1]["id"]) not in out:
            out[i] = q["clip"] - 1
    return out


def windowed(clip: Path, q: dict, size: tuple[int, int], fps: int, start: float, out: Path) -> Path:
    """The user's clip in the window the reel had, with its round corners, on nothing."""
    import cv2
    if out.is_file():
        return out
    W, H = size
    x, y, w, h = round(q["x"] * W), round(q["y"] * H), round(q["w"] * W) // 2 * 2, round(q["h"] * H) // 2 * 2
    r = min(q["round"] * min(w, h), min(w, h) / 2)
    yy, xx = np.mgrid[0:h, 0:w] + 0.5
    dx, dy = np.maximum(r - np.minimum(xx, w - xx), 0), np.maximum(r - np.minimum(yy, h - yy), 0)
    m = np.clip(r - np.hypot(dx, dy) + 0.5, 0, 1) if r > 1 else np.ones((h, w))
    out.parent.mkdir(parents=True, exist_ok=True)
    mask = out.with_suffix(".png")
    cv2.imwrite(str(mask), (m * 255).round().astype(np.uint8))
    half = out.with_name(out.stem + ".part.mov")
    long = q["b"] - q["a"]
    fade = f",fade=in:st=0:d={q['took']}:alpha=1" if q.get("come") == "fade" and q["took"] else ""
    ffmpeg.ffmpeg(["-stream_loop", "-1", "-ss", f"{start:.3f}", "-i", str(clip), "-loop", "1", "-i", str(mask), "-filter_complex",
                   f"[0:v]fps={fps},scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h}:(iw-ow)/2:0,setsar=1,format=rgba[a];[1:v]format=gray[m];[a][m]alphamerge{fade},pad={W}:{H}:{x}:{y}:color=black@0,format=argb[v]",
                   "-map", "[v]", "-t", f"{long:.3f}", "-r", str(fps), "-c:v", "qtrle", str(half)], what="placing your clip in the window of the reel")
    mask.unlink(missing_ok=True)
    half.replace(out)
    return out


def likeness(video: Path, P: dict, films: dict[str, tuple[Path, float]], size: tuple[int, int]) -> dict[str, float]:
    """How much each copied thing looks like the original, 0 to 100: colour and shape inside its own frame. films: id -> (drawn film, second at which to look)."""
    import cv2
    W, H = size
    out = {}
    for t in P["things"]:
        if t["id"] not in films:
            continue
        f, at = films[t["id"]]
        r = subprocess.run([ffmpeg.require("ffmpeg"), "-v", "error", "-ss", f"{at:.3f}", "-i", str(f), "-frames:v", "1", "-vf", f"scale={W}:{H}", "-f", "rawvideo", "-pix_fmt", "bgra", "-"], capture_output=True, creationflags=ffmpeg._CREATE_NO_WINDOW)
        if len(r.stdout) != W * H * 4:
            continue
        own = np.frombuffer(r.stdout, np.uint8).reshape(H, W, 4)
        m = (t["a"] + t["took"] + t["b"]) / 2
        F = pattern.frames(video, m, m + 0.04, W, H, 30)
        cut = (slice(round(t["y"] * H), round((t["y"] + t["h"]) * H)), slice(round(t["x"] * W), round((t["x"] + t["w"]) * W)))
        a, b = own[cut][..., :3].astype(np.float32), F[0][cut].astype(np.float32)
        k = own[cut][..., 3] > 128
        if k.mean() < 0.3:
            out[t["id"]] = 0.0
            continue
        soft = lambda q: cv2.GaussianBlur(q, (0, 0), max(1.0, min(q.shape[:2]) / 60))
        d = np.abs(soft(a) - soft(b)).max(2)[k]
        out[t["id"]] = round(float(100 * k.mean() * (1 - np.clip(d / 90, 0, 1).mean())), 1)
    return out


# ---- a reel is read once ---------------------------------------------------------------------------------------------
def place_of(video: Path) -> Path:
    """The folder of a reel that is copied: known by what is in the file, not by its name."""
    import hashlib

    from .shelf import home
    h = hashlib.sha1()
    with open(video, "rb") as f:
        h.update(f.read(4 << 20))
    return home() / "likes" / f"{h.hexdigest()[:16]}-{video.stat().st_size:x}"


def in_hindi(video: Path, read: Callable) -> bool:
    """Is the writing in this reel in Hindi letters? Asked of a few pictures: a reader of the wrong letters takes every line apart."""
    from ..probe import probe
    pr = probe(video)
    w, h = pattern.small(pr.width, pr.height, 640)
    long = max(pr.duration, 0.5)
    text = ""
    for k in range(8):
        t = long * (k + 0.5) / 8
        for f in pattern.frames(video, t, t + 0.06, w, h, 24)[:1]:
            text += "".join(d.text for d in read(f) if d.conf > 0.6)
    ours, other = len(re.findall(r"[\u0904-\u0939]", text)), len(re.findall(r"[A-Za-z]", text))
    return ours > other


def study(video: Path, tell: Callable[[float, str], None] = lambda k, s: None) -> dict:
    """The measured reel, from last time or measured now: what is said, the subtitles, everything laid over the filming."""
    from ..analyzers import ocr
    from ..device import detect_device
    from . import listen
    d = place_of(video)
    f = d / "pattern.json"
    try:
        P = json.loads(f.read_text(encoding="utf-8"))
        if P["version"] == pattern.VERSION:
            return P
    except (OSError, ValueError, KeyError):
        pass
    d.mkdir(parents=True, exist_ok=True)
    tell(0.0, "listening to the reel")
    H = listen.load(d / "heard.json")
    if H is None:
        try:
            with listen.Ears() as e:
                H = e.hear(video)
            listen.save(H, d / "heard.json")
        except Exception as x:  # a reel without a voice can be copied as well
            log.warning("nothing is said in the reel, or it could not be heard: %s", x)
    words = H.words if H else []
    doing.say("Measuring the reel: cuts, subtitles and everything laid over it", video.name, by="This app")
    look = None
    if H and H.language == "hi" and sum(listen.hindi(w.text) for w in words) > len(words) / 2:  # spoken Hindi is written in either letters
        look = ocr.make_engine("hi", detect_device())[0]
        if not in_hindi(video, look):
            look = None
    look = look or ocr.make_engine("en", detect_device())[0]
    P = pattern.read(video, d / "cut", words, look, lambda k, s: (tell(0.2 + 0.8 * k, s), doing.now(s)))
    P.setdefault("words", [[w.text, w.a, w.b] for w in words])
    _write(f, P)
    doing.result(f"{len(P['things'])} things found, {len(P['scenes'])} shots" + ("" if P["captions"] else ", no subtitles"))
    return P


def named(b, video: Path, P: dict) -> dict:
    """The same with names, asked once."""
    if P.get("talk"):
        if b is not None and not P.get("named"):
            talk.named(b, video, P, place_of(video) / "look")
            P["named"] = True
            _write(place_of(video) / "pattern.json", P)
        return P
    if b is None or P.get("named"):
        if not P.get("named"):
            name_things(None, video, P, place_of(video) / "look")
            borrow.recordings(video, P)
        if sides.read(video, P, place_of(video), b) and P.get("named"):
            _write(place_of(video) / "pattern.json", P)
        return P
    name_things(b, video, P, place_of(video) / "look")
    doing.say("Following the recordings the reel shows", by="This app")
    borrow.recordings(video, P)
    P["named"] = True
    sides.read(video, P, place_of(video), b)
    _write(place_of(video) / "pattern.json", P)
    return P


def _write(f: Path, d: dict) -> None:
    t = f.with_name(f.name + ".tmp")
    t.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
    t.replace(f)


def scrap(t: dict) -> bool:
    """A corner or a thin strip of a computer screen. A window stands free, half a picture reaches from edge to edge."""
    x, y, w, h = (t[k] for k in "xywh")
    side, end = x <= 0.03 or x + w >= 0.97, y <= 0.03 or y + h >= 0.97
    return t["what"] == TAKEN and side and end and not (w >= 0.9 and h >= 0.25) and not (h >= 0.9 and w >= 0.25)


def only_a_screen(P: dict) -> bool:
    """The reel is the recording of a computer in which the view moves about. Its menus are no design that could be copied."""
    L = [t for t in P["things"] if t["what"] == TAKEN]
    n = sum(scrap(t) for t in L)
    return not P.get("talk") and n >= 3 and 2 * n >= len(L)


def lines_of(P: dict) -> list[Sentence]:
    return direct.sentences([Said(t, a, z, 1.0) for t, a, z in P.get("words", [])])


def shape_of(P: dict) -> str:
    return "tall" if P["size"][1] > P["size"][0] else "wide"
