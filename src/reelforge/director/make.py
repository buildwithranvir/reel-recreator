"""Raw clips in, finished video out. Every step leaves its result in the work folder, so a stopped run goes on where it was."""
from __future__ import annotations

import hashlib
import json
import logging
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Callable

from ..errors import ReelForgeError
from . import assemble, broll, direct, doing, hinglish, invent, listen, motion, roughcut
from .listen import Heard, Said
from .roughcut import same, plain

log = logging.getLogger(__name__)


STEPS = ("hear", "plan", "graphics", "film", "check")


@dataclass
class Order:
    clips: list[Path]
    shapes: list[str] = field(default_factory=lambda: ["wide"])
    accent: str = "#2a3cff"
    mode: str = "dark"
    names: list[str] = field(default_factory=list)  # words that must be spelled right
    music: str = ""
    share: float = 0.4  # how much of the video graphics may fill
    subtitles: bool = True
    extra: list[Path] = field(default_factory=list)  # clips to show over the voice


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
    if any(listen.load(f) is None for f in files):
        with listen.Ears() as e:
            for i, (p, f) in enumerate(zip(clips, files)):
                if listen.load(f) is None:
                    listen.save(e.hear(p, names, lambda k, i=i: tell((i + k) / len(clips))), f)
    return [listen.load(f) for f in files]  # type: ignore[misc]


def story_of(b, S: list[direct.Sentence]) -> str:
    """What the video is about, in two sentences: every graphic is made with this in mind."""
    text = " ".join(s.text for s in S)
    if b is None:
        return ""
    doing.say("Reading the whole script to find out what the video is about")
    form = {"type": "object", "additionalProperties": False, "required": ["about"], "properties": {"about": {"type": "string", "maxLength": 300}}}
    return b.ask("You summarise scripts.", f"In one or two short sentences: what is this video about, and what should the viewer take away?\n\n{text[:9000]}", schema=form, heat=0.2, most=200)["about"]


def graphics(b, M: list[direct.Moment], story: str, o: Order, shape: str, work: Path, tell) -> list[dict]:
    """One invented graphic per moment. Each remembers what was shown before it, so that they do not look alike."""
    out: list[dict] = []
    look = motion.theme(o.accent, o.mode)
    for i, m in enumerate(M):
        words = [[w.text, round(max(0.05, w.a - m.a), 3)] for w in m.words]
        dur = round(m.b - m.a, 3)
        f = work / "graphics" / f"{_stamp(m.text, dur, shape, look, invent.SCRIPT)}.json"

        calls = 0

        def at(s: str) -> None:
            nonlocal calls
            stage, _, idea = s.partition(": ")
            tell((i + min(0.95, calls / 9)) / len(M), f"graphic {i + 1} of {len(M)}: {s}", {"n": i + 1, "of": len(M), "text": m.text, "stage": stage, "idea": idea})
            calls += 1  # a graphic takes about nine turns of the AI: three ideas written and looked at, some corrected

        def make() -> dict:
            T = invent.invent(b, m.text, dur, f.with_suffix(""), story=story, words=words, used=[q["see"] for q in out if q["plan"]], shape=shape, theme=look, seed=i, tell=at)
            q = T[0]
            return {"text": m.text, "plan": q.plan if invent.good(q) else {}, "score": q.score, "see": q.plan.get("see", q.idea), "faults": q.faults}

        tell(i / len(M), f"graphic {i + 1} of {len(M)}", {"n": i + 1, "of": len(M), "text": m.text, "stage": "", "idea": ""})
        if f.is_file():
            doing.say(f"Graphic {i + 1} was finished before and is used again")
        out.append(_keep(f, make) | {"a": m.a, "b": m.b, "words": words})
    return out


def draw(G: list[dict], o: Order, shape: str, work: Path) -> list[tuple[float, float, Path]]:
    L = [q for q in G if q["plan"]]
    shots = [motion.Shot("studio", {"plan": q["plan"], "words": q["words"]}, round(q["b"] - q["a"], 3), shape, theme=motion.theme(o.accent, o.mode), fps=assemble.FPS) for q in L]
    out = []
    for q, d in zip(L, motion.render(shots, work / "drawn", pages=3) if shots else []):
        if d.path:
            out.append((q["a"], q["b"], d.path))
        else:
            log.warning("a graphic was left out (%s): %s", q["text"][:60], "; ".join(d.faults))
    return out


def check_words(out: Path, words: list[Said], names: list[str]) -> list[str]:
    """Listens to the finished video once more: are all words still there, in order?"""
    with listen.Ears() as e:
        again = e.hear(out, names)
    want, got = [plain(w.text) for w in words], [plain(w.text) for w in again.words]
    k, _ = same([w for w in want if w], [w for w in got if w])
    doing.say("Comparing what is heard in the finished video with your script")
    doing.result(f"{k:.0%} of the words are there")
    return [] if k >= 0.9 else [f"only {k:.0%} of the words were heard again in the finished video"]


def make(o: Order, work: Path, brain=None, tell: Callable[..., None] = lambda k, s, **more: None) -> dict:
    """tell(how far, what, step=one of STEPS, more facts for the page).
    brain: something that opens the AI when it is needed (with brain() as b), or None for rules only and no graphics."""
    t0, notes, work = time.time(), [], work.resolve()
    work.mkdir(parents=True, exist_ok=True)
    for p in o.clips:
        if not p.is_file():
            raise ReelForgeError(f"{p.name} is not where it was.", "Add the clip again.")
    N = len(o.clips)
    hearing = lambda k: tell(0.12 * k, "listening", step="hear", clip={"n": min(N, int(k * N) + 1), "of": N, "name": o.clips[min(N - 1, int(k * N))].name})
    hearing(0.0)
    H = hear(o.clips, o.names, work, hearing)
    doing.say("Cutting out pauses, repeated lines and broken-off sentences")
    cut = roughcut.rough(H)
    if not cut.pieces:
        raise ReelForgeError("Nobody talks in these clips.", "Choose clips in which you speak.")
    words = direct.spoken(cut, H)
    heard = words
    total = sum(p.b - p.a for p in cut.pieces)
    gone = sum(not x.keep for x in cut.lines)
    doing.result(f"{sum(h.seconds for h in H):.0f} seconds became {total:.0f}, {gone} of {len(cut.lines)} lines left out")
    (work / "script.json").write_text(json.dumps({"seconds": total, "raw": sum(h.seconds for h in H), "unsure": cut.unsure,
        "lines": [dict(text=x.text, clip=x.clip, a=x.a, b=x.b, keep=x.keep, why=x.why, score=x.score) for x in cut.lines]}, ensure_ascii=False, indent=1), encoding="utf-8")
    notes += [f"check: {u}" for u in cut.unsure]
    shown: list[broll.Insert] = []
    made: dict[str, list[dict]] = {s: [] for s in o.shapes}
    key = _stamp([w.text for w in heard], [round(w.a, 2) for w in heard], o.share, hinglish.ASK, hinglish.MEND, direct.CHOOSE)

    def write(b) -> list[direct.Sentence]:
        """The words as they are read: Hindi in English letters, misheard ones put right."""
        nonlocal words
        d = _keep(work / f"words-{key}-{b is not None}.json", lambda: (lambda W, told: {"words": [asdict(w) for w in W], "told": told})(*hinglish.mend(b, hinglish.roman(b, heard))))
        words = [Said(**w) for w in d["words"]]
        notes.extend(f"check: {t}" for t in d["told"])
        return direct.sentences(words)

    if brain is None:
        write(None)
    else:
        tell(0.13, "reading your script", step="plan", raw=round(sum(h.seconds for h in H), 1), cut=round(total, 1))
        with brain() as b:
            S = write(b)
            tell(0.135, "choosing where graphics help", step="plan")
            plan = _keep(work / f"moments-{key}.json", lambda: (lambda st: {"story": st, "moments": [asdict(m) for m in direct.moments(S, direct.choose(b, S, st), o.share, total)]})(story_of(b, S)))
            M = [direct.Moment(m["a"], m["b"], m["text"], [Said(**w) for w in m["words"]]) for m in plan["moments"]]
            doing.say("Planning the graphics")
            doing.result(f"{len(M)} graphics, {sum(m.b - m.a for m in M):.0f} of {total:.0f} seconds")
            if o.extra:
                tell(0.14, "looking at your extra clips", step="plan")
                seen = [_keep(work / "seen" / f"{_file(p)}.json", lambda p=p: broll.describe(b, p, work / "seen" / f"{_file(p)}.jpg")) for p in o.extra]
                shown = [broll.Insert(**i) for i in _keep(work / f"broll-{key}-{_stamp([c['what'] for c in seen])}.json", lambda: [asdict(i) for i in broll.place(S, broll.choose(b, S, seen), M, seen)])]
            for n, shape in enumerate(o.shapes):
                made[shape] = graphics(b, M, plan["story"], o, shape, work, lambda k, s, g, n=n: tell(0.15 + 0.6 * (n + k) / len(o.shapes), s, step="graphics",
                    graphic=g | {"shape": o.shapes[n], "at": n * len(M) + g["n"] - 1, "total": len(M) * len(o.shapes)}))
    tell(0.76, "preparing the picture", step="film", raw=round(sum(h.seconds for h in H), 1), cut=round(total, 1))
    doing.say("Finding your face in every clip, so that you are framed well")
    C = [assemble.look_at(p) for p in o.clips]
    over = [(i.a, i.b, assemble.look_at(o.extra[i.clip]), i.start) for i in shown]
    lines = {}
    v = assemble.voice(o.clips, cut.pieces)
    out = {}
    for n, shape in enumerate(o.shapes):
        step = lambda k, s: tell(0.78 + 0.2 * (n + k) / len(o.shapes), s, step="film", shape=o.shapes[n])
        step(0.0, "drawing the graphics")
        G = draw(made[shape], o, shape, work)
        step(0.3, "mixing the sound")
        snd = work / f"sound-{shape}.wav"
        assemble.master(v, assemble.sounds(len(v), [g[0] for g in G]), any(h.floor > -62 for h in H), assemble.song(o.music), snd)
        films = assemble.film(C, cut.pieces, G, shape, work / f"film-{shape}", lambda k: step(0.35 + 0.35 * k, "cutting the film"), over)
        ass = work / f"subtitles-{shape}.ass"
        lines[shape] = direct.captions(words, shape == "tall") if o.subtitles else []
        doing.say("Writing the subtitles")
        doing.result(f"{len(lines[shape])} subtitles")
        assemble.subtitles(lines[shape], [(a, b) for a, b, _ in G], shape, ass)
        step(0.72, "writing the video")
        f = work / f"final-{shape}.mp4"
        assemble.finish(films, ass, snd, f, total)
        step(0.9, "checking the video")
        notes += [f"{shape}: {x}" for x in assemble.inspect(f, total)]
        out[shape] = str(f)
    tell(0.98, "listening to the result", step="check")
    notes += check_words(Path(next(iter(out.values()))), heard, o.names)
    r = {"files": out, "seconds": round(total, 2), "raw": round(sum(h.seconds for h in H), 2), "graphics": {k: [dict(a=g["a"], b=g["b"], text=g["text"], score=g["score"], used=bool(g["plan"])) for g in v_] for k, v_ in made.items()},
         "broll": [asdict(i) for i in shown], "notes": notes, "took": round(time.time() - t0)}
    (work / "result.json").write_text(json.dumps(r, ensure_ascii=False, indent=1), encoding="utf-8")
    tell(1.0, "done", step="check")
    return r
