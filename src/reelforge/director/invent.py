"""Motion graphics nobody made before: the AI thinks of a picture for what is being said, draws it, looks at it, and corrects it.

There are no layouts to choose from. It gets a pencil (motion/scenes/free.js) and its own idea.
"""
from __future__ import annotations

import logging
import re
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

from . import motion
from .brain import Brain

log = logging.getLogger(__name__)
motion.SCENES.setdefault("free", (("draw",), None, 1.0))

THINK = """You are the motion designer of a popular YouTube channel. For one spoken moment you invent an animation that lets a viewer UNDERSTAND the idea with the sound off.
Think of a visible thing that behaves like the idea: something that fills up, falls, breaks, sorts itself, gets blocked, multiplies, unlocks, shrinks, races, leaks, grows.
Rules:
- The movement itself must carry the meaning. Never just cards, lists, or words appearing. Never a chat window or boxes joined with arrows unless the moment is truly about that.
- Only simple flat shapes, lines, icons and a few words can be drawn. No people, faces, photos or 3D.
- At most 7 words on screen in total, taken from what is said. Never invent numbers.
- One clear change: how it looks at the start, what happens, how it looks at the end.
- Each idea must use a different object and a different kind of movement than the others, and than the ones already used."""

DRAW = """You write JavaScript that draws one animation with the object `s`. Answer with only the code.
THE PAPER: s.W wide and s.H high, 0,0 is the top left. x,y is always the CENTRE of a thing. s.dur is the length in seconds.
THINGS (each returns the thing):
 s.rect({x,y,w,h,r,color,outline,stroke,shadow})   r: round corners. stroke alone gives an empty frame
 s.circle({x,y,r,color,stroke})
 s.path({x,y,d,fill,color,stroke})   any shape, d is an SVG path around 0,0. fill:true fills it, otherwise it is a line
 s.line({x1,y1,x2,y2,bend,arrow,dash,color,stroke})
 s.text("words",{x,y,size,color,bold,width,align})   size 44 to 150. "{n}" in the words shows the number `value`
 s.icon("name",{x,y,size,color})   names: %ICONS%
 const g = s.group({x,y}); g.rect(...), g.text(...)   parts of a group sit around the group's own 0,0 and move with it
MOVES (chain as many as you like):
 thing.from({y:-200,opacity:0},{at:0.5,dur:0.7,ease:"spring"})   comes from there to its place
 thing.to({x:900,rotate:20,color:"bad"},{at:2,dur:0.6,ease:"inout"})   goes there
 can change: x y w h r scale scaleX scaleY rotate opacity blur color stroke, draw (0..1 draws a line), value (counts), reveal (0..1 types words)
 ease: out in inout soft spring bounce line
 s.camera.to({x,y,scale},{at,dur,ease:"inout"})   s.say("word") = the second at which that word is spoken   s.random(i) = 0..1, the same every time
COLOURS: only ink soft accent onaccent card card2 line good bad. The ground is %MODE%. Words on accent use onaccent.
CRAFT:
- Fill the paper: the main thing is at least half as high as the paper. Keep 80 clear at every side.
- Use loops for crowds of things, with small differences from s.random(i), so it feels alive.
- Parts start one after another, 0.05 to 0.15 apart, and overlap in time. Tie the big moments to s.say("...").
- Things react to each other: what gets hit shakes, what gets heavy sinks, what is full spills.
- Something moves in every second, and the last second holds still on the clear end picture.
- Words never lie on other words or on busy parts. What is drawn later lies on top."""

SCHEMA = {"type": "object", "additionalProperties": False, "required": ["meaning", "ideas"], "properties": {
    "meaning": {"type": "string", "maxLength": 200},
    "ideas": {"type": "array", "minItems": 3, "maxItems": 3, "items": {"type": "object", "additionalProperties": False, "required": ["object", "start", "change", "end", "words"], "properties": {
        "object": {"type": "string", "maxLength": 80}, "start": {"type": "string", "maxLength": 200}, "change": {"type": "string", "maxLength": 300},
        "end": {"type": "string", "maxLength": 200}, "words": {"type": "array", "maxItems": 4, "items": {"type": "string", "maxLength": 30}}}}}}}
VERDICT = {"type": "object", "additionalProperties": False, "required": ["see", "explains", "clean", "beautiful", "fix"], "properties": {
    "see": {"type": "string", "maxLength": 300}, "explains": {"type": "integer", "minimum": 0, "maximum": 10}, "clean": {"type": "integer", "minimum": 0, "maximum": 10},
    "beautiful": {"type": "integer", "minimum": 0, "maximum": 10}, "fix": {"type": "string", "maxLength": 300}}}


@dataclass
class Try:
    idea: dict
    draw: str = ""
    faults: list[str] = field(default_factory=list)
    score: float = 0
    verdict: dict = field(default_factory=dict)
    sheet: Path | None = None


def icons() -> list[str]:
    s = (motion.HERE / "icons.js").read_text(encoding="utf-8")
    return re.findall(r"\"?([a-z0-9-]+)\"?:\s*['\"`]", s[:s.index("LOGO")])


def code_of(answer: str) -> str:
    m = re.search(r"```(?:js|javascript)?\s*\n(.*?)(?:```|$)", answer, re.S)
    return (m[1] if m else answer).strip()


def think(b: Brain, line: str, story: str = "", used: list[str] = ()) -> dict:
    t = f'THE VIDEO: {story or "a video about AI"}\nTHE MOMENT, word for word: "{line}"\n'
    if used:
        t += "ALREADY USED in this video, do not repeat: " + "; ".join(used[-12:]) + "\n"
    return b.ask(THINK, t + "Give the meaning in one sentence, then three very different ideas.", schema=SCHEMA, heat=0.9, most=1500)


def look(shots: list[tuple[str, motion.Shot]], folder: Path) -> dict[str, tuple[list[str], Path | None]]:
    """Draws six moments of each on one sheet: {name: (faults, sheet)}."""
    from PIL import Image

    files: dict[str, str] = {}
    folder.mkdir(parents=True, exist_ok=True)
    jobs = []
    for name, s in shots:
        j = motion._job(s, files)
        jobs.append({**j, "id": name, "out": str(folder / name), "shots": [round(s.dur * k, 2) for k in (0.1, 0.27, 0.43, 0.58, 0.73, 0.88)]})
    try:
        back = motion._run(jobs, files, 3)
    except (subprocess.TimeoutExpired, RuntimeError):  # one that never ends must not take the others with it
        back = {}
        for j in jobs:
            try:
                back |= motion._run([j], files, 1)
            except (subprocess.TimeoutExpired, RuntimeError):
                back[j["id"]] = {"error": "the code never ends or cannot be read"}
    out = {}
    for j in jobs:
        q = back.get(j["id"], {"error": "it never finished"})
        if q.get("error"):
            out[j["id"]] = ([q["error"].split("\n")[0]], None)
            continue
        pics = [Image.open(folder / f"{j['id']}.{k}.png").convert("RGB") for k in range(6)]
        w = 480 if j["w"] > j["h"] else 270
        h = w * j["h"] // j["w"]
        sheet = Image.new("RGB", (3 * w + 12, 2 * h + 6), (0, 0, 0))
        for k, p in enumerate(pics):
            sheet.paste(p.resize((w, h), Image.LANCZOS), (k % 3 * (w + 6), k // 3 * (h + 6)))
        p = folder / f"{j['id']}.sheet.jpg"
        sheet.save(p, quality=90)
        kinds = {re.sub(r"^at [\d.]+s ", "", str(f[2])): str(f[2]) for f in reversed(q["faults"]) if f[1] == "look"}  # each problem once, when it first shows
        out[j["id"]] = (list(kinds.values())[::-1][:6], p)
    return out


def invent(b: Brain, line: str, dur: float, folder: Path, *, story: str = "", words: list = (), used: list[str] = (), shape: str = "wide", place: str = "full",
           theme: dict | None = None, rounds: int = 2, tell=lambda s: None) -> list[Try]:
    """Three ideas, each drawn, looked at and corrected. Best first. One that still has faults has score 0."""
    theme = theme or motion.theme()
    tell("thinking of ideas")
    got = think(b, line, story, used)
    system = DRAW.replace("%ICONS%", " ".join(icons())).replace("%MODE%", "light" if theme["mode"] == "light" else "dark")
    paper = "1000 wide" if place != "full" else "1600 x 900" if shape == "wide" else "900 wide, 1600 high; keep the top 200 and the bottom 330 empty"
    said = ", ".join(f"{w} {t:.1f}" for w, t in words)
    tries = [Try(i) for i in got["ideas"]]
    brief = lambda q: (f'SPOKEN: "{line}"\nMEANING: {got["meaning"]}\nPAPER: {paper}. LENGTH: {dur:.1f} s. WORD TIMES: {said or "none, spread it evenly"}\n'
                       f'YOUR IDEA: {q.idea["object"]}. Start: {q.idea["start"]} Then: {q.idea["change"]} End: {q.idea["end"]} Words on screen: {", ".join(q.idea["words"]) or "none"}')
    shot = lambda q: motion.Shot("free", {"draw": q.draw, "words": [list(w) for w in words]}, dur, shape, place, place != "full", theme)
    todo = list(range(len(tries)))
    for r in range(rounds + 1):
        for i in todo:
            q = tries[i]
            tell(f"{'drawing' if not r else 'correcting'} idea {i + 1}: {q.idea['object']}")
            fix = f"\n\nYOUR CODE:\n{q.draw}\n\nWHAT IS WRONG WITH IT:\n- " + "\n- ".join(q.faults) + "\nWrite the whole code again with this corrected." if r else ""
            q.draw = code_of(b.ask(system, brief(q) + fix, heat=0.6 if not r else 0.4, most=3000))
        seen = look([(f"idea{i + 1}-{r}", shot(tries[i])) for i in todo], folder)
        for i in todo:
            tries[i].faults, tries[i].sheet = seen[f"idea{i + 1}-{r}"]
        for i in todo:
            q = tries[i]
            if q.sheet and not q.faults:
                tell(f"looking at idea {i + 1}")
                q.verdict = v = b.ask("You are a strict art director. You see six moments of one animation, in reading order. Most animations deserve 3 to 6. Judge only what is visible.",
                                      f'It must explain: "{line}"\nSay what you see, then score: explains (would a viewer get the idea without sound?), clean (nothing cut off, overlapping, lost or empty), beautiful (composition, size, balance). Then the one most important thing to fix.',
                                      schema=VERDICT, images=[q.sheet], heat=0.1, most=400)
                q.score = (v["explains"] * 2 + v["clean"] + v["beautiful"]) / 4
                if q.score < 7 and v["fix"]:
                    q.faults = [v["fix"]]
        todo = [i for i in todo if tries[i].faults]
        if not todo:
            break
    return sorted(tries, key=lambda q: -q.score)
