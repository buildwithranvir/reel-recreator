"""Raw clips in, finished video out. Every step leaves its result in the work folder, so a stopped run goes on where it was."""
from __future__ import annotations

import hashlib
import json
import logging
import re
import subprocess
import time
from dataclasses import asdict, dataclass, field, replace
from pathlib import Path
from typing import Callable

import numpy as np

from .. import ffmpeg
from ..errors import ReelForgeError
from . import assemble, beats, borrow, brief, broll, captions, direct, doing, edits, hand, hinglish, invent, learn, like, listen, motion, pattern, polish, post, roughcut, screens, sides, talk
from .listen import Heard, Said

log = logging.getLogger(__name__)


STEPS = ("hear", "plan", "graphics", "film", "check")


@dataclass(kw_only=True)  # by name only: a new setting must never push another one out of its place
class Order:
    clips: list[Path]
    shapes: list[str] = field(default_factory=lambda: ["wide"])
    accent: str = "#2a3cff"
    mode: str = "dark"
    names: list[str] = field(default_factory=list)  # words that must be spelled right
    beat: bool = False  # a calm beat under everything, made by beats.py
    share: float = 0.4  # how much of the video graphics may fill
    beside: float = 0.35  # and how much of it has one floating next to the speaker
    subtitles: bool = True
    extra: list[Path] = field(default_factory=list)  # clips to show over the voice
    start: bool = False  # an animated opening, and an animated closing that asks to subscribe
    end: bool = False
    brand: dict = field(default_factory=dict)  # name, handle, ending
    like: Path | None = None  # the reel that is made again with the user in it (like.py)
    version: int = 0  # another number: other ideas and another look for the same video


def _keep(f: Path, make: Callable[[], object]):
    """The result of a step from last time, or made now."""
    if f.is_file():
        try:
            return json.loads(f.read_text(encoding="utf-8"))
        except ValueError:
            pass
    d = make()
    f.parent.mkdir(parents=True, exist_ok=True)
    t = f.with_name(f.name + ".tmp")
    t.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
    t.replace(f)
    return d


def _stamp(*x) -> str:
    return hashlib.sha1(json.dumps(x, sort_keys=True, default=str).encode()).hexdigest()[:12]


def _file(p: Path) -> str:
    s = p.stat()
    return _stamp(p.name, s.st_size, int(s.st_mtime))


def hear(clips: list[Path], names: list[str], work: Path, tell) -> list[Heard]:
    files = [work / "heard" / f"{_file(p)}-{_stamp(names, listen.VERSION)}.json" for p in clips]
    if next(work.glob("base-*.json"), None):  # its words and changes belong to what was heard then: hearing it anew would mix them up
        files = [max((work / "heard").glob(f"{_file(p)}-*.json"), key=lambda q: q.stat().st_mtime, default=f) for p, f in zip(clips, files)]
    fresh: list[tuple[Path, Path]] = []
    if any(listen.load(f) is None for f in files):
        with listen.Ears() as e:
            for i, (p, f) in enumerate(zip(clips, files)):
                if listen.load(f) is None:
                    listen.save(e.hear(p, names, lambda k, i=i: tell((i + k) / len(clips))), f)
                    fresh.append((p, f))
            second = e.device == "cuda"  # without a graphics card once has to be enough
        if second and fresh:
            try:
                with listen.Ears("fast") as e:
                    for p, f in fresh:
                        h = listen.load(f)
                        h.other = listen.differ([w.text for w in h.words], e.again(p, h.language).split())
                        listen.save(h, f)
            except Exception as x:  # what was heard first is complete without it
                log.warning("the second hearing did not work: %s", x)
    return [listen.load(f) for f in files]  # type: ignore[misc]


def story_of(b, S: list[direct.Sentence]) -> str:
    """What the video is about, in two sentences: every graphic is made with this in mind."""
    text = " ".join(s.text for s in S)
    if b is None:
        return ""
    doing.say("Reading the whole script to find out what the video is about")
    form = {"type": "object", "additionalProperties": False, "required": ["about"], "properties": {"about": {"type": "string", "maxLength": 300}}}
    got = b.ask("You summarise scripts.", f"In one or two short sentences: what is this video about, and what should the viewer take away?\n\n{text[:9000]}", schema=form, heat=0.2, most=200)["about"]
    whole = re.match(r".*[.!?](?=\s|$)", got, re.S)  # an answer that was too long ends in the middle of a word
    return (whole[0] if whole else got).strip()


class Again(Exception):
    """The user changed something: begin again with it. What is finished is kept, so this is quick."""


class Mind:
    """The AI, opened at the first question and not before: a change that needs no thinking does not wait for it."""

    def __init__(self, open_: Callable) -> None:
        self.open_, self.b = open_, None

    def ask(self, *a, **k):
        if self.b is None:
            self.b = self.open_().__enter__()
        return self.b.ask(*a, **k)

    def close(self) -> None:
        if self.b is not None:
            self.b.__exit__(None, None, None)
            self.b = None


class Board:
    """What the timeline on the page shows: everything there is of the video so far."""

    def __init__(self, work: Path) -> None:
        self.f = work / "board.json"
        self.d = edits.read(self.f) or {}

    def put(self, **kw) -> None:
        self.d.update(kw)
        edits.write(self.f, self.d)

    def graphic(self, gid: str, **kw) -> None:
        for g in self.d.get("graphics", []):
            if g["id"] == gid:
                g.update(kw)
        self.put()


root_ = lambda i: i.split("/")[0]
root = lambda w: root_(w.id)


def spread(texts: list[str], over: list[Said]) -> list[Said]:
    """New words in the time of the old ones, each at the old word it stands for."""
    out: list[Said] = []
    at: dict[int, list[str]] = {}
    for k, t in enumerate(texts):
        at.setdefault(k * len(over) // len(texts), []).append(t)
    for i, T in sorted(at.items()):
        w, t = over[i], over[i].a
        for j, x in enumerate(T):
            d = (w.b - w.a) * len(x) / max(1, sum(map(len, T)))
            out.append(Said(x, round(t, 3), round(t + d, 3), w.sure, f"{w.id}/{j}" if j else w.id))
            t += d
    return out


def reword(W: list[Said], ids: list[str], text: str) -> list[Said]:
    """What the user wrote in the place of these words."""
    at = [i for i, w in enumerate(W) if w.id in set(ids)]
    if not at:
        return W
    new = spread(text.split(), [W[i] for i in at])
    return sorted([w for i, w in enumerate(W) if i not in set(at)] + new, key=lambda w: w.a)


def place(L: list[dict], W: list[Said], total: float) -> list[dict]:
    """The moments that were chosen, at their times in the video as it is cut now. One that lost most of its words is gone."""
    out: list[dict] = []
    for q in sorted(L, key=lambda q: not q.get("mine")):  # what the user asked for has the first right to its place
        ids = set(q["ids"])
        at = [i for i, w in enumerate(W) if root(w) in ids]
        if not at or len({root(W[i]) for i in at}) < 0.5 * len(ids):
            continue
        m = direct.span(W, at[0], at[-1], total)
        if not 1.2 <= m.b - m.a <= direct.LONG + 4 or any(m.a < x["m"].b - 0.2 and m.b > x["m"].a + 0.2 for x in out):
            continue
        out.append({"id": q["ids"][0], "m": m, "mine": q.get("mine", False), "kind": q.get("kind", "full")})
    out.sort(key=lambda q: q["m"].a)
    for p, q in zip(out, out[1:]):  # one right after the other
        p["m"].b = min(p["m"].b, q["m"].a)
    return out


def chosen(b, S: list[direct.Sentence], o: Order, total: float) -> dict:
    """What the video is about, where graphics fill the picture, and where one floats beside the speaker."""
    st = story_of(b, S)
    want = direct.choose(b, S, st)
    full = direct.moments(S, want, min(o.share, 0.4), total)  # the rest goes to the ones beside the speaker
    left = max(0.0, min(o.share, 0.4) - sum(m.b - m.a for m in full) / max(total, 1))  # what they did not use is not lost
    side = direct.asides(S, want, full, o.beside + left if o.beside else 0, total)
    return {"story": st, "moments": sorted([asdict(m) | {"kind": "full"} for m in full] + [asdict(m) | {"kind": "beside"} for m in side], key=lambda m: m["a"])}


def beside(M: list[dict], words: list[Said]) -> None:
    """On which side of the speaker each floating graphic stands: by turns."""
    n = 0
    for q in M:
        q["place"] = "full" if q["kind"] in ("full", "start", "end") else ("right", "left")[n % 2]
        n += q["place"] != "full"


def graphics(b, M: list[dict], story: str, o: Order, shape: str, work: Path, tell, e: dict | None = None, board: Board | None = None, fresh: Callable[[], None] = lambda: None, orders: dict | None = None) -> list[dict]:
    """One invented graphic per moment, then what the user wants changed about it. Each remembers what was shown before it, so that they do not look alike."""
    out: list[dict] = []
    e = e or {"graphics": {}, "look": {}}
    look = motion.theme(o.accent, o.mode)  # as it was ordered: a new colour is no reason to think again
    now = motion.theme(e["look"].get("accent", o.accent), e["look"].get("mode", o.mode))
    if e["look"]:  # a colour, or light or dark, was asked for: then every graphic is like that
        now["fixed"] = True
    on = lambda gid, **kw: board and board.graphic(gid, **kw)
    seed = int(_stamp(story, o.version), 16) % 100000
    base = edits.read(work / f"base-{b is not None}.json") or {}
    tint, pins = base.get("worlds"), base.get("pins", {})
    if tint is None:  # decided once for the video, so that both shapes and later changes keep it
        got = invent.worlds(b, [x["m"].text for x in M], seed)
        tint = {x["id"]: w for x, w in zip(M, got)}
        if base:
            edits.write(work / f"base-{b is not None}.json", base | {"worlds": tint})
    for i, x in enumerate(M):  # one that was added later
        if x["id"] not in tint:
            near = {tint.get(M[k]["id"]) for k in (i - 1, i + 1) if 0 <= k < len(M)}
            tint[x["id"]] = next(w for w in list(motion.WORLDS)[(seed + i) % 6:] if w not in near)
    fulls = invent.dress(o.mode, seed, len(M))
    nth = [sum(x.get("place", "full") == "full" for x in M[:i]) for i in range(len(M))]
    rooms = [fulls[nth[i]] if x.get("place", "full") == "full" else ("night", fulls[0][1]) for i, x in enumerate(M)]
    for i, q in enumerate(M):
        place = q.get("place", "full")
        if shape == "tall" and place != "full":  # there is no room beside anybody in an upright picture: across its whole width, below the face
            place = "bottom"
        fresh()
        m, mine = q["m"], e["graphics"].get(q["id"], {"gone": False, "steps": []})
        if mine["gone"]:
            on(q["id"], state="gone")
            continue
        words = [[w.text, round(max(0.05, w.a - m.a), 3)] for w in m.words]
        dur = round(m.b - m.a, 3)
        screen = q["kind"] if q.get("kind") in ("start", "end") else ""
        pin = f"{q['id']}|{shape}|{place}|{o.version}|{m.text}"  # a graphic that is finished stays, even when the tool has learned something new since
        stem = pins.get(pin) or _stamp(m.text, q.get("long", dur), shape, look, invent.SCRIPT, rooms[i], o.version, tint[q["id"]], (orders or {}).get(q["id"], ""), *([place] if place != "full" else []))
        f = work / "graphics" / f"{stem}.json"
        calls = 0

        def at(s: str) -> None:
            nonlocal calls
            stage, _, idea = s.partition(": ")
            tell((i + min(0.95, calls / 9)) / len(M), f"graphic {i + 1} of {len(M)}: {s}", {"n": i + 1, "of": len(M), "text": m.text, "stage": stage, "idea": idea})
            calls += 1  # a graphic takes about nine turns of the AI: three ideas written and looked at, some corrected

        def think(f: Path, seed: int, used: list[str]) -> dict:
            t = invent.invent(b, m.text, dur, f.with_suffix(""), story=story, words=words, used=used, shape=shape, place=place, theme=now, seed=seed, tell=at, room=rooms[i], world=tint[q["id"]], before=[x["plan"] for x in out if x["plan"]][-2:], orders=(orders or {}).get(q["id"]) if seed == i + 1000 * o.version else None, screen=screen)[0]
            learn.mistakes(t.first)
            fine = lambda q: invent.good(q) or bool(screen and q.plan and q.sheet and not q.wrong and not q.against)  # a screen was ordered: it need not explain anything
            weak = lambda q: not fine(q) or q.verdict.get("explains", 0) < 3
            if weak(t):  # one more time with other ideas, before the moment stays bare or shows something nobody understands
                again = invent.invent(b, m.text, dur, f.with_suffix(""), story=story, words=words, used=[*used, *([t.idea] if t.idea else [])], shape=shape, place=place, theme=now, seed=seed + 7001, tell=at, room=rooms[i], world=tint[q["id"]], before=[x["plan"] for x in out if x["plan"]][-2:], screen=screen)[0]
                t = max([t, again], key=lambda q: (fine(q), not weak(q), q.score))
            if fine(t) and not screen:
                t.plan["title"] = invent.headline(b, t.plan["title"], m.text, [x["plan"]["title"] for x in out if x["plan"]], "; ".join(v for k, v in invent.texts(t.plan).items() if k != "title")[:300])
            return {"text": m.text, "plan": t.plan if fine(t) else {}, "score": t.score, "see": t.plan.get("see", t.idea), "faults": t.faults}

        def step(x: dict, f: Path, was: dict) -> dict:
            if "words" in x:
                return was | {"plan": invent.reword(was["plan"], x["words"], m.text) if was["plan"] else {}, "note": ""}
            if "new" in x:
                got = think(f, i + 100 * x["new"], [*used, was["see"]])
                return got | {"note": "" if got["plan"] else "None of the new ideas was good enough, so the one from before stays."} if got["plan"] or not was["plan"] else was | {"note": "None of the new ideas was good enough, so the one from before stays."}
            plan, wrong = invent.change(b, m.text, dur, f.with_suffix(""), was["plan"], x["ask"], words=words, shape=shape, theme=now, seed=i, place=place)
            if not plan:
                return was | {"note": f"“{x['ask']}” did not work out: {'; '.join(map(str, wrong[:2]))}." + (" The one from before stays." if was["plan"] else "")}
            return was | {"plan": plan, "see": plan.get("see", x["ask"]), "faults": wrong, "note": ""}

        tell(i / len(M), f"graphic {i + 1} of {len(M)}", {"n": i + 1, "of": len(M), "text": m.text, "stage": "", "idea": ""})
        on(q["id"], state="making")
        used = [f'"{x["plan"].get("title", "").replace("*", "")}" ({x["see"]})' for x in out if x["plan"]]
        if mine.get("fresh"):
            got = {"text": m.text, "plan": {}, "score": 0, "see": "", "faults": []}
        else:
            if f.is_file():
                doing.say(f"Graphic {i + 1} was finished before and is used again")
            got = _keep(f, lambda: think(f, i + 1000 * o.version, used))
            if pins.get(pin) != stem:
                pins[pin] = stem
                edits.write(work / f"base-{b is not None}.json", (edits.read(work / f"base-{b is not None}.json") or {}) | {"pins": pins})
        here = {"id": q["id"], "a": m.a, "b": m.b, "words": words, "place": place}
        second = f.with_name(f"{f.stem}-again.json")
        if mine["steps"] and got["plan"] and second.is_file() and not draw([got | here], o, shape, work, now):  # a change is about the graphic that is seen in the video, and that was the second one
            more = edits.read(second) or {}
            if more.get("plan"):
                got, f = got | more, second
        were = [got]
        for x in mine["steps"]:
            f = f.with_name(f"{_stamp(f.stem, x, shape)}.json")
            got = _keep(f, lambda x=x, f=f, got=got: step(x, f, got))
            were.append(got)
        got = got | here
        note = got.get("note", "")
        film = draw([got], o, shape, work, now) if got["plan"] else []
        if got["plan"] and not film and not mine["steps"]:  # it looked right in the test pictures, but not as a film: one more time with other ideas
            f = f.with_name(f"{f.stem}-again.json")
            more = _keep(f, lambda: think(f, i + 1000 * o.version + 5000, [*used, got["see"]]))
            if more["plan"] and (film := draw([x := got | more], o, shape, work, now)):
                got = x
        if got["plan"] and not film:
            for old in reversed(were[:-1]):
                if old["plan"] and old["plan"] != got["plan"] and (film := draw([old | here], o, shape, work, now)):
                    got, note = old | here, "Your change could not be drawn cleanly. The one from before stays."
                    break
        if got["plan"] and not film:
            got["plan"], note = {}, "It could not be drawn cleanly, so " + ("this screen was left out." if screen else "you are seen here.")
        out.append(got)
        files = next((g.get("files", {}) for g in board.d["graphics"] if g["id"] == q["id"]), {}) if board else {}
        on(q["id"], state="done" if film else "empty", see=got["see"], words=invent.texts(got["plan"]), note=note or ("" if film else "None of the ideas was good enough, so " + ("this screen was left out." if screen else "you are seen here.")),
           files=files | ({shape: str(preview(film[0][2]))} if film else {}))
    return out


def filled(f: Path) -> tuple[int, int, int, int] | None:
    """Where in a see-through film anything is ever seen: x, y, width, height."""
    s = next(s for s in ffmpeg.ffprobe_json(f)["streams"] if s.get("width"))
    W, H = s["width"], s["height"]
    w, h = W // 8, H // 8
    r = subprocess.run([ffmpeg.require("ffmpeg"), "-v", "error", "-i", str(f), "-vf", f"fps=5,alphaextract,scale={w}:{h}:flags=area", "-pix_fmt", "gray", "-f", "rawvideo", "-"], capture_output=True)
    seen = np.frombuffer(r.stdout, np.uint8)
    seen = seen[:len(seen) // (w * h) * w * h].reshape(-1, h, w)
    if not len(seen) or not (on := seen.max(0) > 40).any():
        return None
    ys, xs = np.flatnonzero(on.any(1)), np.flatnonzero(on.any(0))
    x0, y0 = max(0, int(xs[0]) * 8 - 24), max(0, int(ys[0]) * 8 - 24)
    x1, y1 = min(W, int(xs[-1]) * 8 + 32), min(H, int(ys[-1]) * 8 + 32)
    return x0, y0, (x1 - x0) // 2 * 2, (y1 - y0) // 2 * 2


def preview(f: Path) -> Path:
    """What the timeline shows of a see-through graphic: browsers cannot play the real file. Only the part with something in it, or a card in an upright video would be a dot."""
    if f.suffix != ".mov":
        return f
    out = f.with_name(f"{f.stem}-near.mp4")
    if not out.is_file():
        half = out.with_suffix(".part.mp4")
        part = filled(f)
        crop = "crop={2}:{3}:{0}:{1},".format(*part) if part else ""
        ffmpeg.ffmpeg(["-i", str(f), "-filter_complex", f"color=0x2b2f3a:s=960x540:r=30[g];[0]{crop}scale=960:540:force_original_aspect_ratio=decrease[v];[g][v]overlay=(W-w)/2:(H-h)/2:shortest=1,format=yuv420p", "-c:v", "libx264", "-preset", "veryfast", "-crf", "23", str(half)], what="picture for the timeline")
        half.replace(out)
    return out


def draw(G: list[dict], o: Order, shape: str, work: Path, look: dict | None = None) -> list[tuple[float, float, Path]]:
    L = [q for q in G if q["plan"]]
    shots = [motion.Shot("studio", {"plan": q["plan"], "words": q["words"], "corner": invent.corner(q.get("place", "full"), shape)}, round(q["b"] - q["a"], 3), shape, q.get("place", "full"), q.get("place", "full") != "full", look or motion.theme(o.accent, o.mode), assemble.FPS) for q in L]
    out = []
    for q, d in zip(L, motion.render(shots, work / "drawn", pages=3) if shots else []):
        if d.path:
            out.append((q["a"], q["b"], d.path))
        else:
            log.warning("a graphic was left out (%s): %s", q["text"][:60], "; ".join(d.faults))
    return out


def check_words(out: Path, H: list[Heard], pieces: list, lead: float = 0) -> list[str]:
    """Is your voice in the finished video wherever it is in the recording? Compared by loudness, a fifth of a second at a time.
    Listening for the words again does not work for mixed speech: the same sentence is written in other letters the second time."""
    doing.say("Comparing the sound of the finished video with your recording", by="This app")
    L = listen.loudness(listen.sound(out))[round(lead / listen.STEP):]
    want = np.concatenate([H[p.clip].loud[round(p.a / listen.STEP):round(p.b / listen.STEP)] - H[p.clip].quiet for p in pieces])
    n = min(len(L), len(want)) // 20 * 20
    talk, got = want[:n].reshape(-1, 20).max(1) > 8, L[:n].reshape(-1, 20).max(1)
    lost = np.flatnonzero(talk & (got < np.percentile(got[talk], 50) - 26)) if talk.any() else np.array([], int)
    doing.result(f"your voice is there in {1 - len(lost) / max(1, talk.sum()):.0%} of the moments in which you talk")
    where = sorted({int(i * 0.2) for i in lost})
    return [f"your voice is missing at {', '.join(f'{t // 60}:{t % 60:02d}' for t in where[:6])}"] if len(lost) > 1 else []


def quiet(L: list[tuple[float, float, list[Said]]], full: list[tuple[float, float]]) -> list[tuple[float, float, list[Said]]]:
    """No subtitles while a graphic fills the picture: it has words of its own. A line that is half beside it keeps its longer half."""
    out = []
    for a, b, q in L:
        for x, y in full:
            if a < y and b > x:
                a, b = (a, x) if x - a > b - y else (y, b)
        q = [w for w in q if w.b > a + 0.05 and w.a < b - 0.05]
        if b - a >= 0.3 and q:
            out.append((a, b, q))
    return out


def _tag(W: list[Said], heard: list[Said]) -> list[Said]:
    """Words written down before they had ids get the one of the word heard at that time."""
    if len(W) == len(heard):
        for w, h in zip(W, heard):
            w.id = w.id or h.id
    for w in W:
        if not w.id and heard:
            w.id = min(heard, key=lambda h: abs(h.a - w.a)).id
    return W


PLACES = {"top": 0.16, "upper": 0.30, "middle": 0.5, "lower": 0.68, "bottom": 0.82}


def subtitled(look: dict, set_: dict) -> dict:
    """The reel's subtitles as the user asked for them."""
    k = set_.get("sub_size", 1.0)
    new = {q: look[q] * k for q in ("size", "wide") if look.get(q)} if k != 1 else {}
    if set_.get("sub_place") in PLACES:
        new["y"] = PLACES[set_["sub_place"]]
    if set_.get("sub_colour"):
        new["colour"] = set_["sub_colour"]
    return look | new


def inserted(mind, P: dict, o: Order, heard: list[Said], cut, e: dict, work: Path) -> list[dict]:
    """The clips of the reel with their own sound: [{id, file, long, after (the word they come behind), shows, gone}]."""
    def think() -> dict:
        S, R = direct.sentences(heard), like.lines_of(P)
        return sides.anchors(P, S, R, like.pair(mind, R, S))
    at = _keep(work / f"between-{_stamp(sides.VERSION, _file(o.like))}.json", think)
    order, stayed = [w.id for x in cut.lines for w in x.words], {w.id for w in heard}
    T = e["texts"] if e["texts"] is not None else P.get("texts") or []
    out = []
    for t in P["things"]:
        if not t.get("own"):
            continue
        clean, _, new = sides.without(o.like, P, t, T, work / "drawn")
        f = sides.cut_out(o.like, t, work / "drawn" / f"between-{_stamp(sides.VERSION, _file(o.like), t['id'], clean.name)}.mp4", clean if new is not t else None)
        out.append({"id": t["id"], "file": f, "long": t["b"] - t["a"], "after": sides.left(at.get(t["id"], ""), order, stayed), "shows": t.get("shows") or "a clip of the reel", "gone": bool(e["graphics"].get(t["id"], {}).get("gone"))})
    return out


def partners(base: dict, S: list[direct.Sentence]) -> dict[int, int]:
    """Which line of the reel belongs to each of the user's lines, also after some of them were cut out."""
    pairs = {int(k): v for k, v in base["pairs"].items()}
    if "said" not in base:
        return pairs
    was = {w: i for i, w in enumerate(base["said"])}
    return {i: pairs[was[k]] for i, s in enumerate(S) if (k := root(s.words[0])) in was and was[k] in pairs}


def copied(mind, P: dict, o: Order, S: list[direct.Sentence], total: float, work: Path, tell) -> dict:
    """What the user's lines have to do with the reel's, whose clip stands where the reel shows one, and which moments need a graphic of their own."""
    tell("looking at what the reel shows")
    like.named(mind, o.like, P)
    tell("matching your lines to the reel's")
    R = like.lines_of(P)
    pairs = like.pair(mind, R, S)
    clock = like.Clock(R, S, pairs, P["seconds"], total)
    if P.get("talk"):
        spans = talk.lay(mind, P, S, clock)
        W = [w for s in S for w in s.words]
        after = opens(P, S)
        there = talk.placed(P, spans, W, total, after)
        return {"pairs": pairs, "fill": {}, "moments": [], "story": story_of(mind, S) if mind else "", "spans": spans, "titles": talk.foreign(there, talk.fitted(mind, P, there, S), S, clock.loose),
                "loud": talk.loud(mind, S, (P["captions"] or {}).get("often", 0))}
    T, _ = like.schedule(P, clock, total)
    want = [t for t in T if t["what"] in like.FILMED]
    seen = [_keep(work / "seen" / f"{_file(p)}.json", lambda p=p: broll.describe(mind, p, work / "seen" / f"{_file(p)}.jpg")) for p in o.extra] if mind and want else []
    clips = like.fill(mind, [t | {"id": t["from"]} for t in want], seen, S)
    out: list[dict] = []
    if mind:
        for t in want:  # nothing of the user's fits there: the tool draws something of its own
            ids = [w.id for s in S for w in s.words if t["a"] - 0.2 <= w.a < min(t["b"], t["a"] + direct.LONG)]
            if t["what"] != like.TAKEN and t["from"] not in clips and len(ids) > 3:
                out.append({"ids": list(dict.fromkeys(root_(i) for i in ids)), "kind": "full"})
        if not clock.loose:  # what the user says beyond the reel gets graphics as in any other video
            busy = [(t["a"], t["b"]) for t in T]
            for m in chosen(mind, S, o, total)["moments"]:
                k = [i for i, s in enumerate(S) if s.b > m["a"] and s.a < m["b"]]
                if k and not any(i in pairs for i in k) and not any(m["a"] < b and m["b"] > a for a, b in busy):
                    out.append({"ids": list(dict.fromkeys(root_(w["id"]) for w in m["words"])), "kind": m["kind"]})
    return {"pairs": pairs, "said": [root(s.words[0]) for s in S], "fill": clips, "moments": out, "story": story_of(mind, S) if mind else ""}


def opens(P: dict, S: list[direct.Sentence], film: list[dict] = ()) -> float:
    """How long the opening in front of black lasts: the user's first sentence, up to the nearest cut. 0: the reel has none."""
    o = P.get("opening")
    if not o or o.get("film") is None or not S or not polish.can_cut_out():
        return 0.0
    end = S[0].b + 0.1
    end = min((p["b"] for p in film), key=lambda b: abs(b - end), default=end) if any(abs(p["b"] - end) < 0.6 for p in film) else end
    return round(end, 3) if 0.8 < end < 8 else 0.0


def again(P: dict, T: list[dict], o: Order, shape: str, work: Path, looked, texts: list[dict] = ()) -> list[tuple[float, float, Path, str]]:
    """The reel's things as films with nothing around them, each at its new moment."""
    out = []
    for t in [t for t in T if t.get("clip") is not None]:
        p = o.extra[t["clip"]]
        sec = broll.seconds(p)
        f = work / "drawn" / f"window-{_stamp(_file(p), [t[k] for k in ('x', 'y', 'w', 'h', 'round', 'a', 'b')])}.mov"
        out.append((t["a"], t["b"], like.windowed(p, t, assemble.SIZES[shape], assemble.FPS, max(0.0, min(0.5, sec - (t["b"] - t["a"]))), f), "as"))
    reader: list = []

    def read():  # started once, and only when there is something to read
        if not reader:
            from ..analyzers import ocr
            from ..device import detect_device
            reader.append(ocr.make_engine("en", detect_device())[0])
        return reader[0]
    for t in [t for t in T if t["what"] == like.TAKEN and t.get("clip") is None]:
        film_, P_ = o.like, P
        if t.get("side") and P.get("texts"):  # what was written on it and is written otherwise now is painted out first
            film_, P_, _ = sides.without(o.like, P, next(q for q in P["things"] if q["id"] == t["from"]), list(texts), work / "drawn")
        f = work / "drawn" / f"taken-{_stamp(borrow.VERSION, pattern.VERSION, _file(o.like), t['from'], shape, round(t['b'] - t['a'], 2), *([film_.name] if film_ != o.like else []))}.mov"
        out.append((t["a"], t["b"], borrow.film(film_, P_, t, t["b"] - t["a"], assemble.SIZES[shape], read, f), "as"))
    L = like.shots([t for t in T if t["what"] not in like.FILMED])
    S = [motion.Shot("placed", {"things": q}, round(b - a, 3), shape, "full", True, {}, assemble.FPS) for a, b, q in L]
    for (a, b, q), d in zip(L, motion.render(S, work / "drawn", pages=3) if S else []):
        if d.path:
            out.append((a, b, d.path, "as"))
        else:
            log.warning("something of the reel could not be drawn: %s", "; ".join(d.faults))
    return out


def written(P: dict, W: list[Said], total: float, shape: str, work: Path) -> list[tuple[float, float, Path, str]]:
    """The user's words in the subtitles of the reel."""
    look = P["captions"] | {"ratio": P["size"][0] / P["size"][1]}
    return lettered(like.subtitles(look, sorted(W, key=lambda w: w.a)), total, shape, work)


def lettered(q: list[dict], total: float, shape: str, work: Path) -> list[tuple[float, float, Path, str]]:
    """Lines with their places and moments, drawn."""
    out = []
    for i in range(0, len(q), 24):  # in parts: when a word is changed, only its part is drawn again
        L = q[i:i + 24]
        a, b = L[0]["a"], min(total, L[-1]["b"])
        if b - a < 0.3:
            continue
        d = motion.render([motion.Shot("placed", {"things": [x | {"a": round(x["a"] - a, 3), "b": round(x["b"] - a, 3)} for x in L]}, round(b - a, 3), shape, "full", True, {}, assemble.FPS)], work / "drawn")[0]
        if d.path:
            out.append((a, b, d.path, "as"))
        else:
            log.warning("the subtitles could not be drawn: %s", "; ".join(d.faults))
            return []  # rather all of them in the tool's own way than some of them missing
    return out


def same(P: dict, T: list[dict], o: Order, work: Path) -> dict[str, float]:
    """How much each copied thing looks like the original, 0 to 100."""
    films = {}
    L = like.shots([t for t in T if t["what"] not in like.FILMED])
    shape = like.shape_of(P)
    S = [motion.Shot("placed", {"things": q}, round(b - a, 3), shape, "full", True, {}, assemble.FPS) for a, b, q in L]
    for (a, b, q), d in zip(L, motion.render(S, work / "drawn") if S else []):  # drawn before: they are only looked up
        if d.path:
            films |= {t["id"]: (d.path, (t["a"] + t["took"] + t["b"]) / 2) for t in q}
    return like.likeness(o.like, P, films, tuple(P["size"]))


def make(o: Order, work: Path, brain=None, tell: Callable[..., None] = lambda k, s, **more: None, director=None) -> dict:
    """tell(how far, what, step=one of STEPS, more facts for the page).
    director: opens the second AI, which plans every graphic before the first one builds it (brief.py), or None.
    brain: something that opens the AI when it is needed (with brain() as b), or None for rules only and no graphics.
    Made a second time in the same folder, only what the user changed (edits.py) is new work."""
    work = work.resolve()
    work.mkdir(parents=True, exist_ok=True)
    for p in o.clips:
        if not p.is_file():
            raise ReelForgeError(f"{p.name} is not where it was.", "Add the clip again.")
    mind = Mind(brain) if brain else None
    t0 = time.time()
    try:
        while True:
            try:
                return _once(o, work, mind, tell, director if mind else None) | {"took": round(time.time() - t0)}
            except Again:
                doing.say("Taking in your changes")
    finally:
        if mind:
            mind.close()


def _once(o: Order, work: Path, mind: Mind | None, tell, director=None) -> dict:
    notes: list[str] = []
    N = len(o.clips)
    hearing = lambda k: tell(0.12 * k, "listening", step="hear", clip={"n": min(N, int(k * N) + 1), "of": N, "name": o.clips[min(N - 1, int(k * N))].name})
    hearing(0.0)
    H = hear(o.clips, o.names, work, hearing)
    P = None
    if o.like:
        P = like.study(o.like, lambda k, s: tell(0.12, s, step="hear"))
        o.shapes = [like.shape_of(P)]
        if like.only_a_screen(P):
            notes.append("check: This reel is mostly the recording of a computer screen, there is no design in it that could be copied. Your video has the tool's own look instead. For a copy choose a reel in which graphics, windows or subtitles were added.")
            P = None
        elif not P.get("talk") and P["captions"] and P["captions"]["size"] < (0.022 if P["size"][0] > P["size"][1] else 0.014):
            P = P | {"captions": None}  # something small on a screen, nobody could read subtitles like that
    E, board = edits.Edits(work), Board(work)
    e = E.read()

    def fresh() -> None:
        if E.read()["v"] != e["v"]:
            raise Again

    if P and mind and (not P.get("named") or not P.get("talk") and P.get("sides") != sides.VERSION):  # also when the reel was measured anew since the video was begun
        tell(0.12, "looking at what the reel shows", step="hear")
        like.named(mind, o.like, P)

    # ---- what stays
    doing.say("Cutting out pauses, repeated lines and broken-off sentences")
    cut = roughcut.rough(H, e["lines"])
    if not cut.pieces:
        raise ReelForgeError("Nobody talks in these clips.", "Choose clips in which you speak.")
    heard = direct.spoken(cut, H)
    raw = sum(h.seconds for h in H)
    clips, sounds, between = list(o.clips), list(H), []
    if P and not P.get("talk") and any(t.get("own") for t in P["things"]):  # clips of the reel that are heard with their own sound stand between two sentences
        between = inserted(mind, P, o, heard, cut, e, work)
        for q in between:
            q["clip"] = len(clips)
            clips.append(q["file"])
            sounds.append(sides.heard(q["file"]))
        cut.pieces = sides.put_in(cut.pieces, H, [(q["clip"], q["long"], q["after"]) for q in between if not q["gone"]])
        heard = direct.spoken(cut, sounds)
    total = sum(p.b - p.a for p in cut.pieces)
    gone = sum(not x.keep for x in cut.lines)
    doing.result(f"{raw:.0f} seconds became {total:.0f}, {gone} of {len(cut.lines)} lines left out")
    (work / "script.json").write_text(json.dumps({"seconds": total, "raw": raw, "unsure": cut.unsure,
        "lines": [dict(text=x.text, clip=x.clip, a=x.a, b=x.b, keep=x.keep, why=x.why, score=x.score) for x in cut.lines]}, ensure_ascii=False, indent=1), encoding="utf-8")
    notes += ["check: " + " ".join(hinglish.letters(w) if listen.hindi(w) else w for w in u.split(" ")) for u in cut.unsure]
    film, wave, t = [], [], 0.0
    for p in cut.pieces:
        film.append({"clip": p.clip, "from": p.a, "a": round(t, 3), "b": round(t + p.b - p.a, 3), "text": p.text})
        wave += [round(min(100.0, max(0.0, (float(L.mean()) - sounds[p.clip].quiet + 6) * 3.2))) for k in range(max(1, round((p.b - p.a) * 10))) if len(L := sounds[p.clip].level(p.a + k / 10, p.a + k / 10 + 0.1))]
        t += p.b - p.a

    def script(W: list[Said]) -> list[dict]:
        """All lines, also the ones left out, as they are read."""
        read: dict[str, list[str]] = {}
        for w in W:
            read.setdefault(root(w), []).append(w.text)
        when = {w.id: w.a for w in heard}
        out = []
        for x in cut.lines:
            ids = [w.id for w in x.words]
            text = " ".join(q for i in ids for q in read.get(i, [])) if x.keep else " ".join(w.text for w in hinglish.roman(None, x.words))
            out.append({"id": x.id, "ids": ids, "text": text or x.text, "clip": x.clip, "from": x.a, "keep": x.keep, "why": x.why, "score": x.score, "at": next((when[i] for i in ids if i in when), None)})
        return out

    board.put(seconds=round(total, 3), raw=round(raw, 1), clips=[p.name for p in clips], more=[str(p) for p in clips[N:]], film=film, wave=wave, lines=script(heard) if "lines" not in board.d else board.d["lines"], shapes=o.shapes, graphics=board.d.get("graphics", []))
    if any(r["state"] == "waiting" for r in E.read()["requests"]):
        tell(0.125, "reading your request", step="plan", raw=round(raw, 1), cut=round(total, 1))
        edits.settle(mind, E, board.d | {"reel_texts": [d for d in (P or {}).get("texts") or [] if not d.get("img")]})
        raise Again

    # ---- how it is written, and where graphics come. Decided once; later only what is new is asked
    tell(0.13, "reading your script", step="plan", raw=round(raw, 1), cut=round(total, 1))
    key = _stamp([w.text for w in heard], [round(w.a, 2) for w in heard], o.share, hinglish.ASK, hinglish.MEND, hinglish.DOUBT, direct.CHOOSE, o.beside)
    first = work / f"base-{mind is not None}.json"
    base = edits.read(first)
    if base is None:
        def write_down() -> dict:
            sure, first_ = hinglish.doubts(mind, heard, [q for h in H for q in h.other])
            W, more = hinglish.mend(mind, hinglish.roman(mind, sure))
            return {"words": [asdict(w) for w in W], "told": first_ + more}
        d = _keep(work / f"words-{key}-{mind is not None}.json", write_down)
        W = _tag([Said(**w) for w in d["words"]], heard)
        names_ = [*(o.names or []), *(talk.names(P) if P else [])]
        W = [replace(w, text=listen.cased(w.text, names_)) for w in W]
        read: dict[str, list[str]] = {w.id: [] for w in heard}
        for w in W:
            read[w.id] += w.text.split()
        base = {"words": read, "told": d["told"], "story": "", "moments": []}
        if P:
            base |= copied(mind, P, o, direct.sentences(W), total, work, lambda s: tell(0.135, s, step="plan"))
        elif mind:
            tell(0.135, "choosing where graphics help", step="plan")
            S = direct.sentences(W)
            plan = _keep(work / f"moments-{key}.json", lambda: chosen(mind, S, o, total))
            for m in plan["moments"]:
                ids = [w["id"] for w in m["words"]] if m["words"] and all(w.get("id") for w in m["words"]) else [w.id for w in W if m["words"][0]["a"] - 0.001 <= w.a <= m["words"][-1]["a"] + 0.001]
                base["moments"].append({"ids": list(dict.fromkeys(ids)), "kind": m.get("kind", "full")})
            base["story"] = plan["story"]
        edits.write(first, base)
    elif new := [w for w in heard if w.id not in base["words"]]:  # a line that was brought back
        for w in hinglish.roman(mind, new):
            base["words"].setdefault(w.id, []).append(w.text)
        edits.write(first, base)
    notes += [f"check: {t}" for t in base["told"]]
    plainly = [x for w in heard for x in (spread(base["words"][w.id], [w]) if base["words"][w.id] else [])]
    words = plainly
    for q in e["words"]:
        words = reword(words, q["ids"], q["text"])
    if "seed" not in base:  # decides letters and transitions: once for the whole life of the video, or cutting one line would change them everywhere
        base["seed"] = len(words)
        edits.write(first, base)
    said = " ".join(w.text for w in words)
    about: dict = {}
    if mind:
        try:
            about = base.get("about") or post.about(mind, said)  # once: a line cut later does not make it another video
            base["about"] = about
            edits.write(first, base)
            tell(0.136, "finding out what it is about", step="plan", called=about["name"])
        except (OSError, RuntimeError, ValueError, KeyError, TypeError) as x:  # a video without a name is still a video
            log.warning("no name was found: %s", x)
    M = place([*({"ids": q["ids"], "mine": True} for q in e["added"]), *base["moments"]], plainly, total) if mind else []
    for q in M:  # a cut elsewhere moves a graphic by a hair: that is no reason to think it up again
        now = round(q["m"].b - q["m"].a, 3)
        q["long"] = was if (was := base.setdefault("long", {}).get(q["id"])) and abs(was - now) < 0.15 else base["long"].setdefault(q["id"], now) if not was else now
    edits.write(first, base)
    for which in [w for w in ("start", "end") if mind and getattr(o, w)]:
        if which not in (lines := base.setdefault("screens", {})):
            tell(0.137, f"writing the {which} screen", step="plan")
            lines[which] = screens.write(mind, which, base["story"], " ".join(w.text for w in plainly), o.brand)
            edits.write(first, base)
        q = {"id": which, "m": screens.moment(which, lines[which], total), "mine": False, "kind": which, "long": screens.LONG[which]}
        M.insert(0 if which == "start" else len(M), q)
    beside(M, words)
    if P and P["captions"]:
        base["keys"] = []  # the subtitles are set as in the reel
        edits.write(first, base)
    if "keys" not in base:  # the words that become large
        L = [x for *_, x in direct.lines(plainly, False)]
        base["keys"] = _keep(work / f"keys-{key}-{mind is not None}.json", lambda: [{"ids": [root_(i) for i in k["ids"]], "power": k["power"], "feel": k.get("feel", "plain")} for k in polish.choose_keys(mind, L, base["story"])])
        edits.write(first, base)
    old = {g["id"]: g for g in board.d.get("graphics", [])}
    subs = o.subtitles if e["subtitles"] is None else e["subtitles"]
    if subs and e["subtitles"] is None and P and not P.get("talk") and not P["captions"] and P.get("texts"):  # text on the picture and nothing that follows the voice: so it is here too
        subs = False
        notes.append("The reel has text on the picture and no subtitles, so your video has none either. Ask for subtitles if you want them.")

    def subtitles(shape: str) -> list[dict]:
        L = direct.captions(words, shape == "tall")
        return [{"a": round(a, 2), "b": round(b, 2), "text": t, "ids": [w.id for w in words if a - 0.001 <= w.a < (L[i + 1][0] if i + 1 < len(L) else 1e9) - 0.001]} for i, (a, b, t) in enumerate(L)]

    board.put(lines=script(words), words=[[w.id, w.text] for w in words], subtitles={s: subtitles(s) for s in o.shapes}, subtitles_on=subs, look={"accent": o.accent, "mode": o.mode} | e["look"], story=base["story"],
              graphics=[old.get(q["id"], {"files": {}, "see": "", "words": {}, "note": ""}) | {"id": q["id"], "a": q["m"].a, "b": q["m"].b, "text": q["m"].text, "state": "waiting", "mine": q["mine"], "place": q["place"],
                        "asked": [x["ask"] for x in e["graphics"].get(q["id"], {}).get("steps", []) if "ask" in x]} for q in M])
    T: list[dict] = []
    if P:
        theirs = []  # when each clip of the reel with its own sound is seen
        for q in between:
            at = next((round(sum(p.b - p.a for p in cut.pieces[:i]), 3) for i, p in enumerate(cut.pieces) if p.clip == q["clip"]), None)
            q["a"] = at if at is not None else min(total, next((w.b for w in heard if w.id == q["after"]), 0.0))
            q["b"] = q["a"] + (q["long"] if at is not None else 0.4)
            if at is not None:
                theirs.append((q["a"], q["b"]))
                q["seen"] = next(((t["a"], t["b"]) for t in P["things"] if t["id"] == q["id"]), None)
        S = direct.sentences(plainly)
        if P.get("talk"):
            after = opens(P, S, film)
            T, more = talk.placed(P, base["spans"], words, total, after, base.setdefault("down", 0.0), base["titles"], o.brand), []
            notes += [f"check: The title “{' / '.join(base['titles'][t['from']])}” was changed to fit what you say." for t in T if any(base["titles"].get(t["from"], []))]
        else:
            clock = like.Clock(like.lines_of(P), S, partners(base, S), P["seconds"], total, [x for q in between if q.get("seen") for x in ((q["seen"][0], q["a"]), (q["seen"][1], q["b"]))])
            T, more = like.schedule(P, clock, total, o.brand)
        T = [like.reworded(t, e["graphics"].get(t["from"], {}).get("steps", [])) for t in T]
        notes += [f"check: {t}" for t in [*more, *like.unsaid(T, words)]]
        state = lambda t: "gone" if e["graphics"].get(t["from"], {}).get("gone") else "done"
        for t in T:
            t["clip"] = base["fill"].get(t["from"])
        lost = [t for t in T if t["what"] in like.FILMED and t["what"] != like.TAKEN and t["clip"] is None]
        board.put(graphics=[*board.d["graphics"], *({"id": q["id"], "a": q["a"], "b": q["b"], "text": q["shows"], "state": "gone" if q["gone"] else "done", "mine": False, "place": "reel", "files": {}, "see": f"{q['shows']}, with its own sound", "words": {}, "note": "", "asked": []} for q in between)])
        for q in M:  # nothing of ours lies over them
            q["m"].a, q["m"].b = sides.beside(q["m"].a, q["m"].b, theirs)
        for t in T:
            t["a"], t["b"] = sides.beside(t["a"], t["b"], theirs)
        if theirs:
            none = {q["id"] for q in M if q["m"].b - q["m"].a < 0.8}
            M = [q for q in M if q["id"] not in none]
            board.put(graphics=[g for g in board.d["graphics"] if g["id"] not in none])
            notes += [f"Not in your video: “{t['name'] or t['shows'][:40] or 'a clip'}”. There is no room for it beside what you say." for t in T if t["b"] - t["a"] < sides.SHORT]
            T = [t for t in T if t["b"] - t["a"] >= sides.SHORT]
        if foreign := sorted([t["a"] for t in T if t.get("side") and t["clip"] is None and state(t) == "done"] + [x for x, _ in theirs]):
            many = len(foreign) > 1
            notes.append(f"check: {len(foreign)} clip{'s' if many else ''} of the reel {'are' if many else 'is'} in your video as {'they are' if many else 'it is'} ({', '.join(f'{a:.0f} s' for a in foreign)}). That is somebody else's film: make sure you may use it, or take it out.")
        if taken := [t for t in T if t["what"] == like.TAKEN and not t.get("side") and t["clip"] is None and state(t) == "done"]:
            at = ", ".join(f"{t['a']:.0f} s" for t in taken)
            notes.append(f"check: {len(taken)} recording{'s' if len(taken) > 1 else ''} from the reel itself ({at}). Look whether anything of its maker is still seen there.")
        notes += [f"check: The reel shows {t['shows'] or 'a clip'} here ({t['a']:.0f} s). Film or record that yourself and add it to your clips; until then a graphic stands there or your face." for t in lost]
        board.put(graphics=[*board.d["graphics"], *({"id": t["from"], "a": t["a"], "b": t["b"], "text": t["name"] or t["shows"] or "from the reel", "state": state(t), "mine": False, "place": "reel", "files": {}, "see": t["shows"], "words": {str(i): p["t"] for i, p in enumerate(t["text"])} if t["what"] not in like.FILMED else {}, "note": "", "asked": []} for t in T if t not in lost)])
        T = [t for t in T if state(t) == "done" and t not in lost and t["b"] - t["a"] > 0.2]
        if P.get("talk") and (P["opening"] or {}).get("guest"):
            board.put(graphics=[{"id": "guest", "a": -(P["opening"]["cuts"][0] - 0.35), "b": 0.0, "text": "the opening of the reel", "state": "gone" if e["graphics"].get("guest", {}).get("gone") else "done", "mine": False, "place": "reel", "files": {}, "see": "Somebody else speaks", "words": {}, "note": "", "asked": []}, *board.d["graphics"]])
    if mind:
        doing.say("Planning the graphics")
        doing.result(f"{len(M)} graphics, {sum(q['m'].b - q['m'].a for q in M):.0f} of {total:.0f} seconds")

    # ---- your extra clips
    shown: list[broll.Insert] = []
    if mind and o.extra and not P:
        tell(0.14, "looking at your extra clips", step="plan")
        S = direct.sentences(plainly)
        seen = [_keep(work / "seen" / f"{_file(p)}.json", lambda p=p: broll.describe(mind, p, work / "seen" / f"{_file(p)}.jpg")) for p in o.extra]
        shown = [broll.Insert(**i) for i in _keep(work / f"broll-{key}-{_stamp([c['what'] for c in seen], [q['id'] for q in M if q['kind'] not in ('start', 'end')])}.json", lambda: [asdict(i) for i in broll.place(S, broll.choose(mind, S, seen), [q["m"] for q in M if q["kind"] not in ("start", "end")], seen)])]
    board.put(broll=[{"a": i.a, "b": i.b, "name": o.extra[i.clip].name} for i in shown])

    # ---- the graphics
    made: dict[str, list[dict]] = {s: [] for s in o.shapes}
    if mind:
        orders = base.setdefault("orders", {})
        done = {k.split("|")[0] for k in base.get("pins", {})}
        if director and (new := [q for q in M if q["id"] not in orders and q["id"] not in done]):
            tell(0.142, "the director plans the graphics", step="plan")
            mind.close()  # there is room for only one of them on the graphics card
            head = Mind(director)
            try:
                orders |= brief.video(head, [{"id": q["id"], "text": q["m"].text, "place": q["place"], "screen": q["kind"] if q["kind"] in ("start", "end") else ""} for q in new], " ".join(w.text for w in plainly))
                edits.write(first, base)
            except (OSError, RuntimeError) as x:  # then the designer thinks for itself, as before
                log.warning("the director did not answer: %s", x)
            finally:
                head.close()
        for n, shape in enumerate(o.shapes):
            made[shape] = graphics(mind, M, base["story"], o, shape, work, lambda k, s, g, n=n: tell(0.15 + 0.6 * (n + k) / len(o.shapes), s, step="graphics",
                graphic=g | {"shape": o.shapes[n], "at": n * len(M) + g["n"] - 1, "total": len(M) * len(o.shapes)}), e, board, fresh, orders)
        fresh()
    where = lambda g: {"start": "Start screen", "end": "End screen"}.get(g["id"]) or "“" + " ".join(g["text"].split()[:7]) + "…”"
    notes += [f"check: {where(g)}: {g['note']}" for g in board.d["graphics"] if g.get("note") and g["state"] != "gone"]

    # ---- what is needed to post it, while the AI is still awake
    texts: dict = {}
    if about:
        shown_ = " | ".join(q for q in [*(t["shows"] or t["name"] for t in T), *(p["t"] for t in T for p in t["text"]), *(" ".join(g["words"].values()) for g in board.d["graphics"] if g.get("words"))] if q)[:1500]
        try:
            texts = base.get("post") or post.texts(mind, said, about, shown_, lambda k, s: tell(0.75 + 0.01 * k, s, step="graphics"))
            if not texts.get("tags"):
                texts = texts | {"tags": post.tags(mind, said, about)}
            base = (edits.read(first) or base) | {"post": texts}  # the graphics wrote into it meanwhile
            edits.write(first, base)
        except (OSError, RuntimeError, ValueError, KeyError, TypeError) as x:
            log.warning("no texts for posting: %s", x)
            notes.append("The captions and titles could not be written this time. Press Write new ones below the video.")

    # ---- the film
    tell(0.76, "preparing the picture", step="film", raw=round(raw, 1), cut=round(total, 1))
    look = motion.theme(e["look"].get("accent", o.accent), e["look"].get("mode", o.mode)) | ({"fixed": True} if e["look"] else {})
    doing.say("Finding your face in every clip, so that you are framed well")

    def looked(p: Path) -> assemble.Clip:
        d = _keep(work / "seen" / f"face2-{_file(p)}.json", lambda: (lambda c: [c.w, c.h, list(c.face), c.bright, c.yellow, c.tall])(assemble.look_at(p)))
        return assemble.Clip(p, d[0], d[1], tuple(d[2]), d[3], d[4], tall=d[5])
    C = []
    if P and P.get("talk"):
        L = [looked(p) for p in {c["clip"]: o.clips[c["clip"]] for c in film}.values()]
        up, down = np.median([talk.rooms(P, polish.framed(c, *assemble.SIZES[o.shapes[0]]), polish.high(c, *assemble.SIZES[o.shapes[0]])) for c in L], axis=0)
        base = edits.read(first) or base
        base["up"], base["down"] = round(float(up), 4), round(float(down), 4)
        edits.write(first, base)
        for t in T:
            if t["what"] == like.TAKEN:
                t["y"], t["down"] = t["y"] - t.get("down", 0.0) + base["down"], base["down"]
    for i, p in enumerate(o.clips):
        doing.now(p.name, i + 1, N)
        C.append(replace(looked(p), stand=like.stand(P)) if P else looked(p))
    for q in between:
        s = next(s for s in ffmpeg.ffprobe_json(q["file"])["streams"] if s.get("codec_type") == "video")
        C.append(assemble.Clip(q["file"], int(s["width"]), int(s["height"]), (0.5, 0.5), False, None, raw=True))
    set_ = e["set"]  # what was asked for the whole video
    if (k := set_.get("light", 1.0)) != 1:
        C = [c if c.raw else replace(c, mood=c.mood + f"eq=gamma={k:.3f},") for c in C]
    if P and P["captions"]:
        P = P | {"captions": subtitled(P["captions"], set_)}
    writing = e["texts"]  # what stands on the picture: as the user left it, or as in the reel
    if writing is None and P and not P.get("talk"):
        near, size = max((c for c in C if not c.raw), key=lambda c: c.tall), assemble.SIZES[o.shapes[0]]
        writing = sides.stand(P, clock, total, polish.framed(near, *size), polish.high(near, *size), size)
    writing = [d for d in writing or [] if d["a"] < total - 0.1]
    board.put(texts=writing)
    over = [(i.a, i.b, looked(o.extra[i.clip]), i.start) for i in shown]
    v = assemble.voice(clips, cut.pieces)
    if between or set_.get("voice", 1.0) != 1:
        v = sides.level(v, cut.pieces, {q["clip"] for q in between}, assemble.SR, set_.get("voice", 1.0), set_.get("clips", 1.0))
    if mind:  # the graphics card is needed for cutting you out
        mind.close()
    out: dict[str, str] = {}
    longer: dict[str, dict[str, float]] = {}
    for n, shape in enumerate(o.shapes):
        step = lambda k, s: tell(0.78 + 0.2 * (n + k) / len(o.shapes), s, step="film", shape=o.shapes[n])
        step(0.0, "drawing the graphics")
        drawn = {(a, b): p for a, b, p in draw(made[shape], o, shape, work, look)}
        side = {(g["a"], g["b"]): g.get("place", "full") for g in made[shape]}
        G = [(a, b, p) for (a, b), p in drawn.items() if side[a, b] == "full"]
        A = [(a, b, p, side[a, b]) for (a, b), p in drawn.items() if side[a, b] != "full"]
        full = [(a, b) for a, b, _ in G]
        if P:
            A += again(P, T, o, shape, work, looked, writing)
        stands: list = []
        if writing:
            hide = [(q["a"], q["b"]) for q in between if not q["gone"]] + [(t["a"], t["b"]) for t in T if t.get("side") and t.get("clip") is None]
            stands = sides.films(writing, P or {}, total, hide, assemble.SIZES[shape], work / "drawn")
        stage = guest = lines_ = None
        if P and P.get("talk"):
            end = opens(P, direct.sentences(plainly), film)
            top = talk.above(o.like, P, assemble.SIZES[shape], end, work / "drawn" / f"above-{_stamp(talk.VERSION, _file(o.like), end)}.mp4") if end else None
            if top:
                stage = {"b": end, "top": str(top), "edge": P["opening"]["edge"], "face": like.face_at(P, P["opening"])}
            if (P["opening"] or {}).get("guest") and not e["graphics"].get("guest", {}).get("gone"):
                f, long = talk.guest(o.like, P["opening"], assemble.SIZES[shape], work / "drawn" / f"guest-{_stamp(talk.VERSION, _file(o.like))}.mp4")
                guest = (-long, 0.0, f)
                G.insert(0, guest)
                full.insert(0, (-long, 0.0))
                notes.append("check: The first seconds are the reel's own opening with another person in it. That is somebody else's film: make sure you may use it, or take it out.")
        lead, tail = max([0.0, *(-a for a, _ in full if a < 0)]), max([0.0, *(b - total for _, b in full if b > total + 0.5)])  # the start and the end screen, in this shape
        longer.setdefault("lead", {})[shape], longer.setdefault("tail", {})[shape] = round(lead, 3), round(tail, 3)
        L = quiet(direct.lines(words, shape == "tall"), full) if subs else []
        if P and P["captions"]:  # the words stand there as they do in the reel, and nothing else is written over the picture
            if L:
                if P.get("talk"):
                    look_ = P["captions"] | {"ratio": P["size"][0] / P["size"][1]}
                    q = talk.rows(look_, sorted((w for *_, q in L for w in q), key=lambda w: w.a), {root_(i) for i in base["loud"]}, [(t["a"], t["b"]) for t in T if t["what"] == like.TAKEN], (stage["b"], P["opening"].get("y") or 0.3) if stage else None, base["down"])
                    if done_ := lettered(q, total, shape, work):
                        lines_, bare_ = q, list(A)
                else:
                    done_ = written(P, [w for *_, q in L for w in q], total, shape, work)
                A += done_
                L = [] if done_ else L
        ids = {root(w): w.id for *_, q in L for w in reversed(q)}
        K = [{"ids": [ids[i] for i in k["ids"] if i in ids], "power": k["power"], "feel": k.get("feel", "plain")} for k in base["keys"] if any(i in ids for i in k["ids"])]
        sizes, pairs, push, flash = polish.moments(K, L, [*full, *((a, b) for a, b, *_ in A), *((i.a, i.b) for i in shown)], shape)
        for w, *_ in ((p[0],) for p in pairs):
            sizes.pop(w.id, None)
        accent = e["look"].get("accent", o.accent)
        design = captions.Design(learn.captions(), tuple(int(accent.lstrip("#")[i:i + 2], 16) / 255 for i in (0, 2, 4)), seed=base["seed"], feels={i: k["feel"] for k in K for i in k["ids"]})
        wide = polish.across_when(K, L, [*full, *((a, b) for a, b, *_ in A), *((i.a, i.b) for i in shown), *((a, b) for _, _, a, b in pairs)]) if shape == "wide" and polish.can_cut_out() else []
        for w, *_ in wide:  # it stands huge behind you: the line below stays calm
            sizes.pop(w.id, None)
        doing.say("Choosing the place of every word and graphic", by="This app")
        text = polish.layout(L, sizes, shape, [(a, b, s) for a, b, _, s in A], big=learn.big(), design=design, scale=set_.get("sub_size", 1.0), at=PLACES.get(set_.get("sub_place", "")), busy=[*full, *((a, b) for a, b, *_ in A), *((i.a, i.b) for i in shown), *((a, b) for _, _, a, b in pairs), *((a, b) for _, a, b in wide)])
        heads = []
        for w, a, b in wide:
            c = C[next(p for p in reversed(film) if p["a"] <= a)["clip"]]
            heads += polish.across(w, a, b, polish.framed(c, *assemble.SIZES["wide"]), design.strong(w.id, False, polish.clean(w.text).upper()) | {"tone": design.accent})
        for l, r, a, b in pairs:
            p = next(p for p in reversed(film) if p["a"] <= a)
            c = C[p["clip"]]
            room = polish.head_room(c, p["from"] + a - p["a"], min(b, p["b"]) - a) if polish.can_cut_out() else None
            heads += polish.beside_head(a, b, l, r, polish.framed(c, *assemble.SIZES["wide"]), room, accent)
        plan_ = lambda A: polish.plan(C, cut.pieces, G, A, over, text, heads, push, flash, shape, seed=base["seed"], accent=accent, starts=[q.words[0].a for q in direct.sentences(words)], stage=stage, up=base.get("up", 0.0), hard=bool(P and P.get("talk")), zoom=set_.get("zoom", 1.0), change=set_.get("change", 1.0),
                               tints={} if e["look"] else {g["a"]: motion.WORLDS[g["plan"]["world"]][4]["accent"] for g in made[shape] if g["plan"].get("world") in motion.WORLDS})
        segments = plan_([*A, *stands])
        doing.result(f"{len(text)} words, {len(sizes)} of them large, {len(G)} full graphics, {len(A)} beside you")
        step(0.3, "mixing the sound")
        snd = work / f"sound-{shape}.wav"
        pad = lambda t: np.zeros(round(t * assemble.SR), np.float32)
        voice = np.concatenate([talk.sound(o.like, lead, assemble.SR) if guest else pad(lead), v, pad(tail)])
        beat = beats.write(work / "beat.wav", beats.seed(o.clips, o.version)) if (o.beat if set_.get("beat") is None else set_["beat"]) else None
        if set_.get("song") and o.like:  # the music of the reel instead, taken out from under its voice
            beat = sides.apart(o.like, like.place_of(o.like))[1] or beat
        air = assemble.sounds(len(voice), [(t + lead, k) for t, k in polish.heard_in(segments, pairs, A)])
        if not beat:
            for g in made[shape]:
                if g["id"] in ("start", "end") and (g["a"], g["b"]) in drawn:
                    x = screens.tune(g["b"] - g["a"], assemble.SR, g["id"], screens.hits(g), len(words))
                    at = round((g["a"] + lead) * assemble.SR)
                    x = x[:max(0, len(air) - at)]
                    air[at:at + len(x)] += x
        air *= set_.get("sfx", 1.0)
        assemble.master(voice, air, any(h.floor > -62 for h in H), beat, snd, set_.get("all", 1.0), set_.get("music", 1.0))
        if lines_ is not None:
            hand.keep_layers(work, shape, plan_([*bare_, *stands]), lines_, snd, lead)
        else:
            (work / f"layers-{shape}.json").unlink(missing_ok=True)  # from an earlier version: CapCut would get the wrong film
        films = polish.draw(segments, shape, work / f"film-{shape}", lambda k: step(0.35 + 0.45 * k, "drawing the film"))
        step(0.82, "writing the video")
        f = work / f"final-{shape}.mp4"
        polish.join(films, snd, f)
        step(0.9, "checking the video")
        notes += [f"{shape}: {x}" for x in assemble.inspect(f, total + lead + tail, set_.get("all", 1.0) == 1)]
        out[shape] = str(f)
        fresh()
    tell(0.98, "listening to the result", step="check")
    notes += check_words(Path(next(iter(out.values()))), sounds, cut.pieces, longer["lead"][next(iter(out))])
    fresh()
    board.put(**longer, wanted=edits.wanted(e))
    r = {"files": out, "seconds": round(total + max(longer["lead"].values()) + max(longer["tail"].values()), 2), "raw": round(raw, 2), "graphics": {k: [dict(id=g["id"], a=g["a"], b=g["b"], text=g["text"], score=g["score"], used=bool(g["plan"])) for g in v_] for k, v_ in made.items()},
         "broll": [asdict(i) for i in shown], "notes": notes, "v": e["v"], "post": texts, "about": about}
    if P:
        try:
            alike = {} if P.get("talk") else same(P, T, o, work)  # writing over another picture cannot be laid over the original
        except Exception as x:  # the film is done: a number beside it is not worth losing it
            log.warning("the likeness was not measured: %s", x)
            alike = {}
        r["like"] = {"reel": o.like.name, "matched": len(base["pairs"]), "lines": len(direct.sentences(plainly)), "same": alike}
    learn.from_video(work, made, notes)
    (work / "result.json").write_text(json.dumps(r, ensure_ascii=False, indent=1), encoding="utf-8")
    tell(1.0, "done", step="check")
    return r
