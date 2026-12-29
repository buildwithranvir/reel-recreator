"""How the tool gets better: what it saw in the videos the user likes, what went wrong in its own work, what worked, and what the user
changed. All of it goes into the next design.

The AI itself stays as it is; what grows is what it is told and shown before it designs. Of other people's videos only the craft is
written down (how large, how many, where, how it moves), never their pictures, words or sound. Everything stays on this computer.
"""
from __future__ import annotations

import json
import logging
import random
import re
import subprocess
import threading
import time
from pathlib import Path
from typing import Callable

from .. import ffmpeg
from ..paths import reelforge_home
from . import doing, edits

log = logging.getLogger(__name__)
_lock = threading.RLock()
VERSION = 1
BEST = 80   # own graphics that are remembered as good examples


def file() -> Path:
    return reelforge_home() / "director" / "knowledge.json"


def empty() -> dict:
    return {"v": VERSION, "seen": {}, "notes": {"full": [], "beside": [], "tall_full": [], "tall_beside": []}, "captions": {}, "mistakes": {}, "wishes": [], "best": [], "rounds": [], "videos": 0}


def know() -> dict:
    return empty() | (edits.read(file()) or {})


def change(how: Callable[[dict], None]) -> dict:
    with _lock:
        d = know()
        how(d)
        edits.write(file(), d)
    return d


# ---- its own mistakes -----------------------------------------------------------------------------------------------
KINDS = [  # what a fault says -> (what kind of mistake, what to do instead)
    ("numbers nobody said", "numbers", "Show only numbers that are spoken in the moment."),
    ("title is too long", "title", "Keep the title to 2 to 5 words."),
    ("too little happens", "still", "Let at least three things change for good, each on its word."),
    ("same words twice", "twice", "Never write the same words in two places."),
    ("placeholder", "placeholder", "Write what would really stand there; nothing general such as 'Data' or 'Item 1'."),
    ("too many words", "wordy", "At most five words in one part."),
    ("words to read", "wordy", "At most five words in one part."),
    ("empty box", "empty", "When something leaves a box, something else has to stay in it."),
    ("no value", "novalue", "A label never stands alone: what it announces stands next to it."),
    ("opposite of the spoken", "opposite", "A red cross or an empty bar goes on what is worse according to the speaker, a tick or a full bar on what is better."),
    ("stays empty to the end", "unfilled", "A bar that is shown gets filled on its word."),
    ("only stands there", "idle", "Leave out every block that nothing happens to."),
    ("last picture is empty", "end", "The last picture shows the answer."),
    ("mostly empty", "small", "Fill the picture: large blocks with real contents, or one very big thing."),
    ("almost empty", "small", "Fill the picture: large blocks with real contents, or one very big thing."),
    ("too much on screen", "full", "Fewer things, larger."),
    ("too long for its place", "fits", "Short names and short parts: 1 to 3 words for a name."),
    ("nothing happens between", "gaps", "Spread the beats over the whole sentence, until its last words."),
    ("covers the title", "covers", "Fewer blocks below each other."),
    ("leaves the picture", "leaves", "Fewer or smaller blocks."),
    ("do not belong", "offtopic", "Everything written on screen is about THIS video's topic; spell every word correctly."),
    ("plan was too long", "long", "Fewer blocks and parts."),
]


def kind_of(fault: str) -> tuple[str, str] | None:
    return next(((k, do) for s, k, do in KINDS if s in fault), None)


def mistakes(faults: list[str]) -> None:
    """Counts what went wrong. Older ones weigh less and less, so a mistake it no longer makes is forgotten."""
    found = {k for f in faults if (k := kind_of(str(f)))}

    def how(d: dict) -> None:
        for m in d["mistakes"].values():
            m["w"] = round(m["w"] * 0.97, 3)
        for k, do in found:
            m = d["mistakes"].setdefault(k, {"w": 0.0, "n": 0, "do": do})
            m.update(w=round(m["w"] + 1, 3), n=m["n"] + 1, do=do, last=time.strftime("%Y-%m-%d"))
        d["mistakes"] = {k: m for k, m in d["mistakes"].items() if m["w"] > 0.15}
    change(how)


# ---- what worked ----------------------------------------------------------------------------------------------------
def bar() -> float:
    """How good is good: better than most of its own latest work. It is a strict judge of itself, so a fixed mark would never be reached."""
    L = sorted(r["score"] for r in know()["rounds"][-40:] if r.get("ok"))
    return max(3.4, L[int(len(L) * 0.55)]) if len(L) >= 5 else 3.4


def worked(line: str, plan: dict, score: float, place: str) -> None:
    """A design of its own that came out clean and is understood becomes an example for later ones."""
    if not plan or score < bar():
        return
    p = {k: v for k, v in plan.items() if k in ("see", "title", "layout", "ground", "letters", "space", "behind", "blocks", "links", "beats")}

    def how(d: dict) -> None:
        d["best"] = [q for q in d["best"] if q["line"] != line] + [{"line": line, "plan": p, "score": round(score, 2), "place": place}]
        while len(d["best"]) > BEST:  # the weakest of the layout there is most of makes room, so that they stay different
            L = [q["plan"].get("layout") for q in d["best"]]
            most = max(set(L), key=L.count)
            d["best"].remove(min((q for q in d["best"] if q["plan"].get("layout") == most), key=lambda q: q["score"]))
    change(how)


def _words(t: str) -> set[str]:
    return {w for w in re.findall(r"[a-z]{4,}", t.lower())}


def _still_right(q: dict) -> bool:
    """The rules grow. An old design that breaks one of today's is not shown as an example any more."""
    from . import invent
    try:
        return not invent.faults(q["plan"], q["line"], place=q.get("place", "full"))
    except (KeyError, TypeError):
        return False


def examples(line: str, place: str, pick: random.Random, n: int = 2) -> list[dict]:
    """Its own best designs for similar moments, of different layouts."""
    side = place != "full"
    L = [q for q in know()["best"] if (q.get("place", "full") != "full") == side and q["line"] != line]
    W = _words(line)
    L.sort(key=lambda q: -(len(W & _words(q["line"])) * 0.6 + q["score"] * 0.35 + pick.random() * 1.5))
    out: list[dict] = []
    for q in L:
        if len(out) == n:
            break
        if q["plan"].get("layout") not in {x["plan"].get("layout") for x in out} and _still_right(q):
            out.append(q)
    return out


# ---- what the user changed ------------------------------------------------------------------------------------------
def wish(text: str) -> None:
    text = " ".join(text.split())[:160]
    if text:
        change(lambda d: d.update(wishes=[*[w for w in d["wishes"] if w != text], text][-14:]))


def from_video(work: Path, made: dict[str, list[dict]], notes: list[str]) -> None:
    """After every finished video: what was wrong in it, what was good, what the user took out or asked for. Each thing is learned once."""
    told = edits.read(work / "learned.json") or []
    e = edits.Edits(work).read()
    new: list[str] = []

    def once(key: str, do: Callable[[], None]) -> None:
        if key not in told and key not in new:
            do()
            new.append(key)
    for G in made.values():
        for g in G:
            key = f"{g['id']}|{json.dumps(g['plan'], sort_keys=True)[:4000]}"
            changed = e["graphics"].get(g["id"], {})
            if g["plan"] and not changed.get("gone") and not changed.get("steps"):
                once("good " + key, lambda g=g: worked(g["text"], g["plan"], g.get("score", 0), g.get("place", "full")))
            if g.get("faults"):
                once("bad " + key, lambda g=g: mistakes(g["faults"]))
    board = {g["id"]: g for g in (edits.read(work / "board.json") or {}).get("graphics", [])}
    for gid, q in e["graphics"].items():
        see = (board.get(gid) or {}).get("see", "")
        if q.get("gone") and see:
            once(f"gone {gid}", lambda see=see, gid=gid: (wish(f"Took this out, so do not make another like it: {see}"), change(lambda d: d.update(best=[b for b in d["best"] if b["plan"].get("see") != see]))))
        for i, s in enumerate(q.get("steps", [])):
            if s.get("ask"):
                once(f"ask {gid} {i} {s['ask']}", lambda s=s: wish(f"Asked for: {s['ask']}"))
    if new:
        edits.write(work / "learned.json", [*told, *new])
    if not told:
        change(lambda d: d.update(videos=d["videos"] + 1))


# ---- what is told before a design -----------------------------------------------------------------------------------
def advice(place: str = "full", book: list[str] | None = None, shape: str = "wide") -> str:
    """What it knows by now, for the one who designs. book: the rules that proved themselves in the training.
    An upright video follows what was seen in reels, as soon as there is enough of that."""
    from . import train
    d = know()
    out = ""
    book = train.rules() if book is None else book
    if book:
        out += "\n\nRULES THAT MADE YOUR DESIGNS BETTER. Follow every one\n- " + "\n- ".join(book)
    where = "full" if place == "full" else "beside"
    notes = (sentences(d["notes"].get(f"tall_{where}") or []) if shape == "tall" else []) or sentences(d["notes"].get(where) or [])
    if notes:
        out += "\n\nWHAT THE BEST VIDEOS DO (studied; make your own of it, never a copy)\n- " + "\n- ".join(notes[:9])
    bad = sorted(d["mistakes"].values(), key=lambda m: -m["w"])[:6]
    if bad:
        out += "\n\nWHAT WENT WRONG MOST OFTEN IN YOUR OWN EARLIER WORK. Do it right this time\n- " + "\n- ".join(dict.fromkeys(m["do"] for m in bad))
    if d["wishes"]:
        out += "\n\nWHAT THE USER SAID ABOUT EARLIER ONES\n- " + "\n- ".join(d["wishes"][-6:])
    return out


def big() -> float:
    """How much larger the word that matters is than the others, as in the reels."""
    return float(know()["captions"].get("big", 1.75))


def share_of_lines() -> float:
    return float(know()["captions"].get("share", 0.42))


# ---- studying the videos the user likes -----------------------------------------------------------------------------
LOOK = """You are a motion design teacher. You see six pictures from one video, in order. Look ONLY at the added graphics and lettering: cards, diagrams, numbers, big words, screens, arrows, corner pictures.
Write down the craft so that another designer can use it for a completely different topic: how much of the picture they fill, how many things there are at once, how large the largest word is, where the speaker is while it is shown, the background, colours and light, what is emphasised and how, what is left out.
Never write what the video is about, and never repeat its words, names or numbers. When a picture has no added graphics, pass over it."""


def _sheet(video: Path, times: list[float], out: Path) -> Path | None:
    from PIL import Image
    import io
    pics = []
    for t in times:
        r = subprocess.run([ffmpeg.require("ffmpeg"), "-v", "error", "-ss", f"{t:.2f}", "-i", str(video), "-frames:v", "1", "-vf", "scale=512:512:force_original_aspect_ratio=decrease:force_divisible_by=2", "-f", "image2pipe", "-c:v", "png", "-"], capture_output=True, creationflags=ffmpeg._CREATE_NO_WINDOW)
        if r.stdout:
            pics.append(Image.open(io.BytesIO(r.stdout)).convert("RGB"))
    if len(pics) < 4:
        return None
    w, h = pics[0].size
    s = Image.new("RGB", (3 * w + 12, 2 * h + 6))
    for k, p in enumerate(pics[:6]):
        s.paste(p.resize((w, h)), (k % 3 * (w + 6), k // 3 * (h + 6)))
    out.parent.mkdir(parents=True, exist_ok=True)
    s.save(out, quality=88)
    return out


def _seen(c: dict) -> dict:
    p = Path(c["path"])
    return know()["seen"].get(f"{c['id']}-{p.stat().st_size}", {}) if p.is_file() else {}


def studied(c: dict) -> bool:
    return _seen(c).get("parts", 0) >= (REEL if c.get("shape") == "tall" else 5)


def to_study() -> list[dict]:
    """What it has not looked at yet, reels first."""
    from . import shelf
    return [c for c in [*shelf.REELS.items(), *shelf.CREATORS.items()] if c["state"] == "seen" and not c.get("problem") and not c.get("rest") and Path(c["path"]).is_file() and not studied(c)]


REEL = 3  # a reel is short: three looks at it are enough


def study(b, video: Path, name: str, parts: int = 5, tall: bool = False) -> int:
    """Looks at a video in parts and writes down how its graphics are made. Goes on where it was."""
    key = f"{name}-{video.stat().st_size}"
    done = know()["seen"].get(key, {"parts": 0, "full": [], "beside": []})
    sec = float(ffmpeg.ffprobe_json(video).get("format", {}).get("duration") or 0)
    if tall:
        done["tall"] = True
    if sec < 5:  # nothing to see; it counts as looked at, or it would come up for ever
        change(lambda d: d["seen"].__setitem__(key, done | {"parts": parts}))
        return 0
    n = {"type": "array", "maxItems": 3, "items": {"type": "string", "maxLength": 170}}
    form = {"type": "object", "additionalProperties": False, "required": ["whole_picture", "beside_the_speaker"], "properties": {"whole_picture": n, "beside_the_speaker": n}}
    for k in range(done["parts"], parts):
        doing.say("Studying how a video you like is made", f"{'reel, ' if tall else ''}part {k + 1} of {parts}")
        a, step = sec * (0.04 + 0.92 * k / parts), sec * 0.92 / parts / 6
        s = _sheet(video, [a + step * i for i in range(6)], file().with_name("study") / "sheet.jpg")
        if s:
            got = b.ask(LOOK, "What can be learned here about graphics that fill the whole picture, and about graphics or words shown next to the speaker? One sentence each, as an instruction. Leave a list empty when there is nothing.", schema=form, images=[s], heat=0.3, most=500)
            done["full"] += got["whole_picture"]
            done["beside"] += got["beside_the_speaker"]
            doing.result("; ".join(got["whole_picture"] + got["beside_the_speaker"])[:300] or "no graphics here")
        done["parts"] = k + 1
        change(lambda d: d["seen"].__setitem__(key, done))
    return len(done["full"]) + len(done["beside"])


def sentences(L: list[str]) -> list[str]:
    """Only whole sentences: an answer that ran out of room leaves scraps such as "inset" or half a thought."""
    out = []
    for x in L:
        x = " ".join(re.sub(r"\*+|^[\s\-\d.)]+", "", x).split())
        if len(x.split()) >= 6 and re.search(r"[a-z)][.!]$", x) and x.count("(") == x.count(")") and x not in out:
            out.append(x)
    return out


def condense(b, shapes: tuple[str, ...] = ("wide", "tall")) -> None:
    """From everything written down while studying: a few rules that hold for all of it. Reels and wide videos each have their own."""
    d = know()
    W = (("full", "graphics that fill the whole picture"), ("beside", "graphics and words shown next to a speaker who keeps talking"))
    for shape, place, what in [(s, p, w + (" of an upright reel" if s == "tall" else "")) for s in shapes for p, w in W]:
        L = sentences([x for s in d["seen"].values() if bool(s.get("tall")) == (shape == "tall") for x in s[place]])
        place = f"tall_{place}" if shape == "tall" else place
        if len(L) < 3:
            continue
        doing.say("Putting together what was learned", what)
        form = {"type": "object", "additionalProperties": False, "required": ["rules"], "properties": {"rules": {"type": "array", "minItems": 1, "maxItems": 9, "items": {"type": "string", "maxLength": 260}}}}
        got = b.ask("You are a motion design teacher. You turn many notes into a few clear rules a designer can follow at once.",
                    f"NOTES about {what}, from several videos:\n- " + "\n- ".join(L[-70:]) + "\n\nWrite 6 to 9 rules, each one plain sentence of at most 25 words ending with a full stop. The designer draws only the graphic: leave out what concerns the speaker's picture, portrait or camera, and general truths ('high contrast', 'minimalist'). Rules must be concrete (sizes, how many, where, how something is emphasised), different from each other, and true for any topic. What several notes say comes first. No slanted text, no outlines around people, no split colours.", schema=form, heat=0.3, most=900)["rules"]
        got = sentences(got)
        if len(got) < 3:
            doing.result("no clear rules came out of it")
            continue
        change(lambda d, place=place, got=got: d["notes"].__setitem__(place, got))
        doing.result("; ".join(got)[:400])


def reels() -> dict:
    """How the captions of the reels are set, from what was measured when they were studied."""
    from . import captions as design
    size, lines, n, every = [], 0, 0, []
    for f in sorted((reelforge_home() / "training" / "work").glob("*/analysis/judge_ref.json")):
        named = [(k, v) for k, v in ((edits.read(f) or {}).get("lines") or {}).items() if v and v.get("h")]
        L = [v for _, v in named]
        if len(L) < 6:
            continue
        n += 1
        mid = sorted(v["h"] for v in L)[len(L) // 2]
        every += [(k, v | {"big": v["h"] > 1.35 * mid}) for k, v in named]
        over = [v["h"] / mid for v in L if v["h"] > 1.35 * mid]
        lines += len(L)
        size += over
    if not size:
        return {}
    size.sort()
    c = {"reels": n, "lines": lines, "big": round(min(2.1, max(1.55, size[len(size) // 2])), 2), "share": round(min(0.5, max(0.3, len(size) / lines + 0.12)), 2)} | design.profile(every)
    change(lambda d: d.update(captions=c))
    return c


def captions() -> dict:
    """The habits of the captions the user likes; measured now when that was never done."""
    c = know()["captions"]
    return c if "come" in c else reels() or c


# ---- practice -------------------------------------------------------------------------------------------------------
SAY = """You write lines for a YouTuber who explains AI tools to students in simple words."""
TOPICS = ["running an AI on your own laptop", "AI for exam revision", "a prompt that saves time", "why an AI makes things up", "free tools instead of paid ones", "an AI agent that does a chore", "how a model learns", "privacy when chatting with AI", "images made by AI",
          "AI that writes code", "voice assistants", "summarising long PDFs", "comparing two AI models", "tokens and what they cost", "the limits of a small model", "automating emails", "AI for beginners' mistakes", "what a context window is", "making notes and flashcards", "AI news in a minute"]


def practise(b, folder: Path, seed: int) -> dict:
    """One made-up moment, designed as in a real video, judged, and learned from."""
    from . import invent, train
    train.begin("own")
    doing.source()
    train.tick("Thinking of a sentence", to=0)
    pick = random.Random(seed)
    place = "full" if seed % 2 else pick.choice(["left", "right"])
    topic = pick.choice(TOPICS)
    doing.say("Thinking of a sentence to train with", topic)
    line = b.ask(SAY, f"Topic: {topic}. Write ONE spoken sentence of {'9 to 15' if place != 'full' else '15 to 24'} words from the middle of such a video that explains something concrete. Only the sentence.",
                 schema={"type": "object", "additionalProperties": False, "required": ["line"], "properties": {"line": {"type": "string", "maxLength": 200}}}, heat=1.0, most=120)["line"]
    W, t = [], 0.12
    for w in line.split():
        W.append([w, round(t, 2)])
        t += 0.13 + 0.052 * len(w)
    dur = round(t + 0.45, 2)
    T = invent.invent(b, line, dur, folder, story=f"a video about {topic}", words=W, place=place, seed=seed, rounds=1, tell=lambda t: train.tick(t.partition(":")[0].capitalize()) if train._run.get("done", 9) < 8 else None)
    train.finish()
    best = T[0]
    ok = invent.good(best)
    mistakes([f for q in T for f in q.first])
    if ok:
        worked(line, best.plan, best.score, place)
    r = {"at": time.strftime("%Y-%m-%d %H:%M"), "place": place, "ok": ok, "score": round(best.score, 2), "wrong": round(sum(len(q.first) for q in T) / len(T), 2)}
    change(lambda d: d.update(rounds=[*d["rounds"], r][-600:]))
    return r | {"line": line, "sheet": str(best.sheet or "")}


class Busy(Exception):
    """The user needs the computer: practice waits."""


class Learner:
    """Studies and practises while nothing else runs. It stops within a second when the user wants something, and goes on afterwards."""

    def __init__(self, taken: Callable[[], bool], open_: Callable) -> None:
        self.taken, self.open_ = taken, open_  # taken: is the computer needed for the user right now?
        self.thread: threading.Thread | None = None
        self.now: dict = {}
        self.log: list[dict] = []  # the latest things it did
        self.working = False
        self.done = False  # everything it was given has had its loops
        self.looked = False  # for the captions of the reels
        self.wake = threading.Event()

    def on(self) -> bool:
        return bool(know().get("on"))

    def switch(self, on: bool) -> None:
        change(lambda d: d.update(on=on))
        self.wake.set()
        self.start()

    def start(self) -> None:
        if self.on() and not (self.thread and self.thread.is_alive()):
            self.thread = threading.Thread(target=self._run, name="reel-editor-learn", daemon=True)
            self.thread.start()

    def wait(self, seconds: float = 60) -> None:
        """Until the graphics card is free again."""
        until = time.time() + seconds
        while self.working and time.time() < until:
            time.sleep(0.2)

    def _heard(self, x: dict) -> None:
        if self.taken() or not self.on():
            raise Busy
        doing.note(self.log, x)
        self.now = {**({} if "what" in x else self.now), **{k: v for k, v in x.items() if v or v == 0}}

    def _run(self) -> None:
        from . import shelf, train
        while self.on():
            if self.taken():
                self.wake.wait(20)
                self.wake.clear()
                continue
            videos = shelf.liked()
            if not (self.looked or know()["captions"]):  # once: the reels may have no captions at all
                self.looked = True
                reels()
            self.done = not to_study() and not train.todo(videos)
            if self.done:  # every video has had its loops: it stops by itself, until one is added or Train again is pressed
                self.wake.wait(30)
                self.wake.clear()
                continue
            mind = None
            self.working = True
            try:
                with doing.told(self._heard):
                    for c in shelf.liked():
                        train.gather(Path(c["path"]), c["id"], title=c.get("title") or c["name"], shape="tall" if c.get("shape") == "tall" else "wide")
                    open_, name = self.open_()
                    if not open_:
                        return
                    with open_() as mind:
                        d = know()
                        if not d["captions"]:
                            reels()
                        for c in (new := to_study()):
                            tall = c.get("shape") == "tall"
                            doing.source(shelf.called(c))
                            study(mind, Path(c["path"]), c["id"], REEL if tall else 5, tall)
                        doing.source()
                        shapes = {"tall" if c.get("shape") == "tall" else "wide" for c in new}
                        if not all(sentences(know()["notes"].get(q) or []) for q in ("full", "beside")):
                            shapes.add("wide")
                        if shapes:
                            condense(mind, tuple(sorted(shapes)))
                        while self.on() and not to_study() and train.todo(videos := shelf.liked()):  # a video that is added meanwhile is looked at first
                            seed = len(know()["rounds"]) + int(time.time()) % 100000 * 1000
                            folder = file().with_name("practice") / str(seed % 6)
                            if train.step(mind, videos):
                                change(lambda d: d.update(steps=d.get("steps", 0) + 1))
                                if know()["steps"] % train.OWN:  # mostly training against the videos; now and then a sentence of its own
                                    continue
                            practise(mind, folder, seed)
            except Busy:
                pass
            except Exception:
                log.exception("practice went wrong; trying again later")
                self.wake.wait(120)
            finally:
                self.working, self.now = False, {}
                doing.over(self.log)
                train._run.clear()

    def public(self) -> dict:
        from . import train
        d = know()
        R = d["rounds"]
        mean = lambda L, k: round(sum(r[k] for r in L) / len(L), 2) if L else None
        part = max(5, min(20, len(R) // 3))
        return {"train": train.public(d.get("steps", 0)), "on": bool(d.get("on")), "working": self.working, "finished": self.done, "now": self.now if self.working else {}, "waiting": bool(d.get("on")) and self.taken(), "practised": len(R), "videos": d["videos"],
                "good": len(d["best"]), "studied": sum(s.get("parts", 0) >= 5 for s in d["seen"].values()), "notes": empty()["notes"] | d["notes"], "reels": sum(bool(s.get("tall")) and s.get("parts", 0) >= REEL for s in d["seen"].values()), "captions": d["captions"],
                "mistakes": [{"do": m["do"], "n": m["n"]} for m in sorted(d["mistakes"].values(), key=lambda m: -m["w"])[:6]], "wishes": d["wishes"][-6:],
                "before": mean(R[:part], "wrong") if len(R) >= 2 * part else None, "after": mean(R[-part:], "wrong") if len(R) >= 2 * part else None}
