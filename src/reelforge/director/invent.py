"""Motion graphics nobody made before: the AI thinks of a picture for what is being said, draws it, looks at it, and corrects it.

There are no scenes to choose from. It builds its own objects and decides what happens to them; motion/scenes/play.js only gives them weight and balance.
"""
from __future__ import annotations

import json
import logging
import re
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

from . import motion
from .brain import Brain

log = logging.getLogger(__name__)
motion.SCENES.setdefault("free", ((), None, 1.0))

THINK = """You are the motion designer of a popular YouTube channel. For one spoken moment you invent an animation that lets a viewer UNDERSTAND the idea with the sound off.
Think of a visible thing that behaves like the idea: something that fills up, falls, breaks, sorts itself, gets blocked, multiplies, unlocks, shrinks, races, leaks, grows.
Rules:
- The movement itself must carry the meaning. Never just cards, lists, or words appearing. Never a chat window or boxes joined with arrows unless the moment is truly about that.
- Only simple flat shapes, lines, icons and a few words can be drawn. No people, faces, photos or 3D.
- At most 7 words on screen in total, taken from what is said. Never invent numbers.
- One clear change: how it looks at the start, what happens, how it looks at the end.
- Each idea must use a different object and a different kind of movement than the others, and than the ones already used."""

SCRIPT = """You turn one idea for an animation into a script. An engine draws it: it handles sizes, balance, gravity and timing. You decide what is there and what happens.
THINGS, 2 to 4. Each has an id (A, B, C, D), and you BUILD it yourself from parts so that a viewer recognises it at once.
- parts: 2 to 8 flat shapes, first the biggest at the back, later ones on top. x,y is the centre and w,h the size, in percent of the thing's own box (0 to 100, 50 is the middle).
  shapes: rect, circle, triangle, ring, bowl. round: true makes a rect a pill. Colours: ink (black), card (white), accent (blue), soft (grey), line (light grey), good (green), bad (red), onaccent (white).
  Example of how shapes become a thing, a padlock: ring 50,28,60,56 soft; rect 50,68,90,64 accent; circle 50,66,18,18 onaccent.
- aspect: width divided by height. size: tiny small medium large huge. The main thing is large or huge.
- many: how many of it (1 to 24). A crowd shows "a lot". arrange: one row stack pile grid scatter ring.
- how it stands: alone, or on / in / above / below / left / right of another thing (of: its id).
- the parts together fill the thing's own box from edge to edge.
- label: at most 2 words written on it, only when the shape alone is not clear, otherwise empty. icon: an icon drawn on it, or none.
- enters: left right top bottom (flies in) or grow. word: the spoken word it appears on, or empty for the start.
EVENTS, 3 to 7, in order. word: the spoken word it happens on. who: id. which: all first last half all_but_one one_by_one. to: the other thing, or none.
  act: fall_off (drops off what it stands on), drop_onto, go_into (disappears inside), go_to, hit (runs into it and bounces back), break_apart, fill_up, drain, multiply, line_up, scatter, grow, shrink, tilt, spin, jump, shake, rise, vanish, turn_bad (red cross), turn_good (green tick)
WORDS: one natural short phrase at the top, complete in at most 7 words, as a person would say it ("It forgets your first message"), or empty. Never a row of single words.
CRAFT: the event that carries the meaning happens on the word that says it. Things react: what gets hit shakes, what is too full breaks. Before and after must look clearly different. No event without a reason."""

WHO = ["A", "B", "C", "D"]
PART = {"type": "object", "additionalProperties": False, "required": ["shape", "x", "y", "w", "h", "color", "round"], "properties": {
    "shape": {"enum": ["rect", "circle", "triangle", "ring", "bowl"]}, **{k: {"type": "integer", "minimum": 0, "maximum": 100} for k in "xywh"},
    "color": {"enum": ["ink", "card", "accent", "soft", "line", "good", "bad", "onaccent"]}, "round": {"type": "boolean"}}}


def script_schema(line: str) -> dict:
    """The only form an answer can have. The words are the ones really spoken, so nothing can be tied to a word that is not there."""
    heard = ["", *dict.fromkeys(w for w in (re.sub(r"[^\w']", "", x).lower() for x in line.split()) if w)]
    obj = lambda p: {"type": "object", "additionalProperties": False, "required": list(p), "properties": p}
    return obj({
        "things": {"type": "array", "minItems": 2, "maxItems": 4, "items": obj({
            "id": {"enum": WHO}, "name": {"type": "string", "maxLength": 30}, "parts": {"type": "array", "minItems": 2, "maxItems": 8, "items": PART},
            "aspect": {"type": "number", "minimum": 0.25, "maximum": 4}, "size": {"enum": ["tiny", "small", "medium", "large", "huge"]}, "many": {"type": "integer", "minimum": 1, "maximum": 24},
            "arrange": {"enum": ["one", "row", "stack", "pile", "grid", "scatter", "ring"]}, "how": {"enum": ["alone", "on", "in", "above", "below", "left", "right"]}, "of": {"enum": ["none", *WHO]},
            "label": {"type": "string", "maxLength": 16}, "icon": {"enum": ["none", *icons()]}, "enters": {"enum": ["left", "right", "top", "bottom", "grow"]}, "word": {"enum": heard}})},
        "events": {"type": "array", "minItems": 3, "maxItems": 7, "items": obj({
            "word": {"enum": heard}, "who": {"enum": WHO}, "which": {"enum": ["all", "first", "last", "half", "all_but_one", "one_by_one"]},
            "act": {"enum": ["fall_off", "drop_onto", "go_into", "go_to", "hit", "break_apart", "fill_up", "drain", "multiply", "line_up", "scatter", "grow", "shrink", "tilt", "spin", "jump", "shake", "rise", "vanish", "turn_bad", "turn_good"]},
            "to": {"enum": ["none", *WHO]}})},
        "words": obj({"text": {"type": "string", "maxLength": 70}, "word": {"enum": heard}})})


def tidy(plan: dict) -> dict:
    """Things with an id of their own, events about things that exist, no overlong words at the top."""
    seen: set[str] = set()
    plan["things"] = [q for q in plan["things"] if not (q["id"] in seen or seen.add(q["id"]))]
    plan["events"] = [e for e in plan["events"] if e["who"] in seen and (e["to"] in seen or e["act"] not in ("drop_onto", "go_into", "go_to", "hit"))]
    if len(plan["words"]["text"].split()) > 9:  # half a sentence at the top is worse than none
        plan["words"]["text"] = ""
    return plan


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
    plan: dict = field(default_factory=dict)
    faults: list[str] = field(default_factory=list)
    score: float = 0
    verdict: dict = field(default_factory=dict)
    sheet: Path | None = None


def icons() -> list[str]:
    s = (motion.HERE / "icons.js").read_text(encoding="utf-8")
    return re.findall(r"\"?([a-z0-9-]+)\"?:\s*['\"`]", s[:s.index("LOGO")])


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
    form = script_schema(line)
    tries = [Try(i) for i in got["ideas"]]
    brief = lambda q: (f'SPOKEN: "{line}"\nMEANING: {got["meaning"]}\nLENGTH: {dur:.1f} s\n'
                       f'YOUR IDEA: {q.idea["object"]}. Start: {q.idea["start"]} Then: {q.idea["change"]} End: {q.idea["end"]} Words on screen: {", ".join(q.idea["words"]) or "none"}')
    shot = lambda q: motion.Shot("free", {"plan": q.plan, "words": [list(w) for w in words]}, dur, shape, place, place != "full", theme)
    todo = list(range(len(tries)))
    older: dict[int, list[Try]] = {i: [] for i in todo}  # a correction can also make it worse: the best version is kept
    for r in range(rounds + 1):
        for i in todo:
            q = tries[i]
            tell(f"{'drawing' if not r else 'correcting'} idea {i + 1}: {q.idea['object']}")
            fix = f"\n\nYOUR SCRIPT:\n{json.dumps(q.plan)}\n\nWHAT IS WRONG WITH IT:\n- " + "\n- ".join(q.faults) + "\nWrite the whole script again with this corrected." if r else ""
            before = q
            if r:
                q = Try(before.idea)
                older[i].append(before)
                tries[i] = q
            q.plan = tidy(b.ask(SCRIPT, brief(q) + fix, schema=form, heat=0.6 if not r else 0.5, most=2600))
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
    return sorted((max([q, *older[i]], key=lambda x: x.score) for i, q in enumerate(tries)), key=lambda q: -q.score)
