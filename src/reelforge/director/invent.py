"""Motion graphics nobody made before: for every spoken moment the AI thinks of what the viewer should see, composes it, looks at it, and corrects it.

There are no finished scenes to choose from. motion/scenes/studio.js only knows parts (cards, windows, lines, meters, headlines) and what can
happen to them. What is on screen, how it is connected and what happens on which word is decided anew each time.
lessons.json teaches the craft: worked examples about other sentences. A few are shown each time, never the same set, and never to be copied.
"""
from __future__ import annotations

import json
import logging
import random
import re
import subprocess
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

from . import brief, doing, learn, motion, screens, train

log = logging.getLogger(__name__)

THINK = """You are the motion designer of a popular YouTube channel about AI. For one spoken moment you decide what the viewer SEES, so that the idea is understood even with the sound off.
Think like the best explainers: put the real things on screen (the chat, the phone, the bill, the server, the document, the people) and let something HAPPEN to them that proves the point: it fills up, falls out, gets sent, gets crossed out, gets copied, turns into something else, stops working, wins.
Good: "A chat window fills up; when a new message comes in, the oldest one drops out at the bottom."  Bad: "Text about memory appears with a brain icon."
What can be drawn: chat windows, programs, websites, phones, documents, forms, lists, code, bills, calendars, folders, search boxes, buttons, labels, icons, app logos, lines between things, bars that fill up, counters, charts, sound waves. What cannot be drawn: rooms, furniture, machines, liquids, bodies, scenery. If the speaker compares with something (a desk, a kitchen, a library), show the real thing that is meant, with the comparison's names for its parts.
LITERAL: the viewer sees the very things the speaker names, in the order they are named, while they are named. "It sends the PDF to the AI model and the model makes questions" shows a PDF, that goes to an AI model, out of which questions come. Do not add things, tools, subjects or examples that were not spoken of. If the speaker names no subject, it stays open ("My notes", "Question 1 of the quiz"), it does not become biology.
Give three ideas that differ in what is on screen AND in what happens. Name the contents (what the message, the file, the bill says), taken from the speaker's own words. One or two short sentences each. Never invent numbers."""

SCRIPT = """You are a motion designer. You turn one spoken moment into a plan that an engine animates. The engine does sizes, spacing, colours and smooth movement. You decide what is on screen and what happens to it on which word.

"see": first say in one sentence what the viewer sees happen and why that proves the point.
"form": which form the sentence has. number (a figure or price was said), comparison, steps (first this, then that), cause (this makes that happen), many (several things), screen (something done in a program), statement (one claim), question, call (the viewer should do something). Then choose the picture that has this form.
"title": the message in 2 to 6 words, as a person would say it, with *stars* around the one or two words that matter. It says what it MEANS for the viewer ("You pay for it *twice*"), never just a topic ("Subscription costs").
"ground": what everything stands on: paper (light), grid (light, with fine lines), night (dark, one coloured light), glow (dark, large soft light in the middle), colour (the accent colour itself, for a strong statement).
"letters": of the title: bold, serif (elegant), mono (technical).
"layout": row (side by side), column (one below the other), split (two sides against each other), hub (the first block in the middle, the others around it), steps (a staircase, for things in order), grid (four or six alike), center (one block only), orbit (the first block huge in the middle, up to four small ones around it, partly in front of it), poster (the first block huge on the left, the others stacked in front of its edge).
"space": the depth behind everything. floor (a shining grid that runs to the horizon: technology, building), dust (points of light: ideas, memory, night), rings (circles around the middle: one thing that reaches everything), rays (light from the middle: a win, a shock), none (calm).
"behind": ONE spoken word or number, giant and see-through behind everything, or empty. Only when one word carries the sentence, and never the same as something in front.
"blocks", 1 to 6: the things on screen, ids a, b, c, d, e, f.
  look: card, window (a program or website), phone, pill (one short line), solid (filled with the accent colour, for the one that matters most), bare (no box around it).
  said: the words of the spoken moment that this block shows, copied exactly. A block for which there are no words does not belong here.
  name: 1 to 3 words. icon. size: small, medium, large. A block with only a name and an icon is a fine station in a flow.
  parts, 0 to 5, what is inside, top to bottom. Their ids are the block's letter and their number: a1, a2, ...
    row (icon + up to 5 words) · button (one or two words on something to press, with its icon) · bubble_me, bubble_ai (chat messages) · input (a prompt that types itself) · page (a document; n lines) · code (lines divided by |) · icons (icon names divided by |) · icon (one big one) · chips (short words divided by |) · text (2 to 4 big words) · tiles (n small squares, for many of something; value: how many percent are lit) · meter (a bar; value 0 to 100) · number (a number that was SAID, counts up) · ring (a percentage that was SAID) · wave (sound) · trend (a line; value 100 climbs, 0 falls) · bars (two to five things compared by the length of their bars: "Paid model 90|Yours 60"; the numbers set the length and are not shown) · huge (ONE to THREE words or a number that was said, as large as the picture allows; alone in a bare block) · draw (a simple line drawing that draws itself, for a thing no icon shows: SVG path commands in a square of 100 by 100)
    THINGS WITH DEPTH, made of light and points. They look best huge, alone in a bare block, as the hero:
    swarm (a thousand points that fly together into the shape of "icon", or of a word of up to 8 letters in "text"; "change" lets them fly apart into another icon name or word) · core (a living ball of light: an AI model, a brain, energy; value: how awake it is) · layers (glass plates floating above each other, names divided by |, the lowest first; value: how many percent are lit, from below) · field (a plain of hundreds of points up to the horizon, for many people, words or sums; value: how many percent shine) · coins (a tower of n coins, for money; empty lets them fly away) · globe (the earth with lights travelling over it: internet, the whole world; value: how much travels)
"links": lines between blocks. look: line, or flow (something keeps running through it).
"beats", 5 to 12, in the order of the words. word: the spoken word it happens on. on: a block or part.
    show (appears only now) · focus (lights up, the rest goes dark) · send (something travels from "on" to "to") · move_into (flies into "to" and is gone) · drop (loses its hold and falls out) · hide · fill, empty (meter, tiles or ring, to "value") · change (its writing turns into "text") · good (green tick) · bad (red cross) · strike (crossed out) · copies (value: how many) · press (a mouse comes in and clicks it) · shake · grow · shrink · zoom_to (the camera moves close to it for a moment and then back; at most twice, for a detail that has to be read) · spin (turns once) · float (hovers from now on) · burst (breaks into points of light and is gone) · shock (a ring of light runs out of it over the picture, for THE word of the sentence; at most twice)
CRAFT
- LITERAL: what stands on screen are the speaker's own words and the things they name (Hindi turned into simple English), each one coming on the word that names it. Nothing that was not said: no other subject, no other tool, no made-up file or question.
- ONE HERO: one thing is far larger than all the rest: the number or price that was said, the one word that matters (huge, number), or the thing the sentence is about. Everything else is small and serves it.
- Never placeholders such as "Data 1", "Old page", "Item 2", "Current task", "...".
- FILL THE PICTURE: two or three large blocks with real contents, or one very big thing. A small box in an empty room looks unfinished.
- What a label announces stands next to it: never "Total:" with nothing behind it.
- Spell everything correctly. Names of real products only when they were spoken.
- text is for one big statement only, never for a list: a list is made of rows.
- What proves the point happens exactly on the word that says it. Something happens every one to two seconds, until the end.
- At least two beats change something for good (fill, drop, send, move_into, change, bad, good, strike, copies). Focus alone explains nothing.
- "show" what is only spoken of later, so the picture builds up. Something is there from the start.
- Every block takes part: something happens to it, or a line leads to it. If it only stands there, leave it out. A thing that has left is gone: nothing more can happen to it.
- A box never ends up empty: when its contents leave, something else must stay in it or come in.
- The last picture is the answer: the viewer can read the point from it alone.
- At most 25 words on screen besides the title, 2 to 5 in each part. The viewer is listening and cannot read sentences.
- Show the mistake or the point itself as a picture of real things, never as words like "Error", "Processing" or "Garbled output".
- Never the same words twice. Only numbers that were said. Before and after look clearly different."""

ACTS = ["show", "focus", "send", "move_into", "drop", "hide", "fill", "empty", "change", "good", "bad", "strike", "copies", "shake", "grow", "shrink", "zoom_to", "spin", "float", "burst", "shock", "press"]
LASTING = {"send", "move_into", "drop", "hide", "fill", "empty", "change", "good", "bad", "strike", "copies", "burst", "press"}
LEAVES = {"drop", "hide", "move_into", "burst"}
KINDS = ["row", "button", "bubble_me", "bubble_ai", "input", "page", "code", "icons", "icon", "chips", "text", "tiles", "meter", "number", "ring", "wave", "trend", "bars", "huge", "draw", "swarm", "core", "layers", "field", "coins", "globe"]
MATTER = {"swarm", "core", "layers", "field", "coins", "globe"}  # made of light and points, with depth
FILLS = {"meter", "tiles", "ring", "core", "layers", "field", "coins", "globe"}
WORDLESS = {"wave", "icon", "page", "tiles", "meter", "trend", "ring", "core", "layers", "field", "coins", "globe"}
SPACES = ["none", "floor", "dust", "rings", "rays"]
BLOCKS = "abcdef"
GROUNDS = {"paper": "light", "grid": "light", "night": "dark", "glow": "dark", "colour": "dark"}
FORMS = ["number", "comparison", "steps", "cause", "many", "screen", "statement", "question", "call"]
ENTER = ["rise", "side", "settle", "grow", "fall", "swing", "unfold"]  # how the things of a graphic come in; the engine draws it
LETTERS = ["bold", "serif", "mono"]
BESIDE = """

THIS ONE FLOATS BESIDE THE SPEAKER, on a narrow upright pane (about a third of the picture), while the speaker keeps talking and the subtitles run. So: ONE or TWO blocks below each other (layout column or center), title of 2 to 4 words, at most 8 words besides it, one clear thing happening. Large and simple: a name with its icon, one number, three short rows that come one by one, one bar that fills, one thing that is crossed out."""


@lru_cache(maxsize=1)
def lessons() -> list[dict]:
    return json.loads((Path(__file__).parent / "lessons.json").read_text(encoding="utf-8"))


@lru_cache(maxsize=1)
def icons() -> list[str]:
    s = (motion.HERE / "icons.js").read_text(encoding="utf-8")
    line, logo = s[:s.index("LOGO")], s[s.index("LOGO"):]
    return re.findall(r"\"([a-z0-9-]+)\":\s*\"<", line) + re.findall(r"\"([a-z0-9]+)\":\s*\{", logo)


@lru_cache(maxsize=1)
def logos() -> set[str]:
    s = (motion.HERE / "icons.js").read_text(encoding="utf-8")
    return set(re.findall(r"\"([a-z0-9]+)\":\s*\{", s[s.index("LOGO"):]))


# what to draw when the logo of a brand was chosen that nobody named: by the words next to it
MEANT = [(r"no (wi-?fi|internet)|offline|disconnect|wi-?fi.*off", "wifi-off"), (r"wi-?fi|internet|online", "wifi"), (r"pdf|document|note|script", "file-text"), (r"server|cloud", "server"), (r"chat|message|prompt|comment", "message-circle"), (r"quiz|question", "list-checks"),
         (r"ram|memory", "memory-stick"), (r"free|price|fee|cost|paid|subscri", "wallet"), (r"download|install", "download"), (r"code|python|line", "code"), (r"laptop|computer|pc|local", "laptop"), (r"model|ai\b", "brain-circuit")]


def drawn(icon: str, near: str, spoken: str) -> str:
    """The icon, unless it is a brand's logo and the brand was not spoken of."""
    if icon not in logos():
        return icon
    flat = re.sub(r"[^a-z0-9]", "", spoken.lower())
    if (icon not in ("x", "make", "meta", "apple", "cursor", "react") and icon in flat) or re.search(rf"\b{icon}\b", spoken.lower()) and icon not in ("x", "make", "react"):
        return icon
    return next((i for p, i in MEANT if re.search(p, near.lower())), "sparkles")


def plain(w: str) -> str:
    return re.sub(r"[^\w']", "", w).lower()


FILLER = re.compile(r"\b(paste|type|enter|write)\b.*\bhere\b|^(ai is |ai |it is )?(thinking|processing|loading|searching|analyzing|generating)\b", re.I)


def unsaid(text: str, said: set[float]) -> str:
    """Takes out counts nobody spoke of: "Analyze 500 leads" becomes "Analyze leads". Names like Q3 stay."""
    out = " ".join(w for w in text.split() if not (re.fullmatch(r"[$€£₹]?\d[\d.,]*[%kKmM+]?", w) and motion.numbers(w) - said - {1.0}))
    return out if len(out.split()) > 1 or out == text else text


PRICE = re.compile(r"[$€£₹]\s?(\d[\d.,]*)\s*(?:(?:/|per\b|a\b)\s*(mo|month|m|yr|year|y)\b\.?)?", re.I)


def honest(text: str, said: set[float]) -> str:
    """What would get a good idea rejected for a trifle is put right: dots at the end, a price or a count that nobody said."""
    text = re.sub(r"\s*(\.{2,}|…)+(?=\W*$)", "", text).strip()

    def price(m: re.Match) -> str:
        v = float(re.sub(r"[^\d.]", "", m[1]).rstrip(".") or 0) if m[1].count(".") < 2 else 1.0
        return "Free" if not v else m[0] if v in said else "Yearly fee" if (m[2] or "").lower().startswith("y") else "Monthly fee" if m[2] else ""
    new = " ".join(PRICE.sub(price, text).split())
    new = unsaid(new, said)
    return new if new == text or re.search(r"[^\W\d_]{3,}", new) else ""


HEROES = ["huge", "number", "icon", "ring", "draw", "swarm", "core", "layers", "field", "coins", "globe"]


def script_schema(line: str, small: bool = False, worlds: bool = False, hero: bool | str = False, screen: str = "") -> dict:
    """The only form an answer can have. The words are the ones really spoken, so nothing can be tied to a word that is not there.
    hero: the first block is one huge thing without a box, of this kind when it is named. small: beside the speaker one block with up to four parts fits, or two with up to two.
    screen: a start screen is one huge thing and at most one small block, never a list."""
    heard = list(dict.fromkeys(w for w in map(plain, line.split()) if w))
    obj = lambda p, need=None: {"type": "object", "additionalProperties": False, "required": list(p) if need is None else need, "properties": p}
    text = lambda n: {"type": "string", "maxLength": n}
    ids = list(BLOCKS)[:2 if small else None]
    every = [*ids, *(f"{b}{k}" for b in ids for k in range(1, 6))]
    icon, share = {"enum": icons()}, {"type": "integer", "minimum": 0, "maximum": 100}
    block = lambda parts, big=False: obj({
        "id": {"enum": ids}, "said": text(70), "look": {"enum": ["bare"] if big else ["card", "window", "phone", "pill", "solid", "bare"]}, "name": text(24), "icon": icon, "size": {"enum": ["small", "medium", "large"]},
        "parts": {"type": "array", "minItems": int(big), "maxItems": parts, "items": obj({"kind": {"enum": ([hero] if isinstance(hero, str) else HEROES) if big else KINDS}, "text": text(150), "icon": icon, "n": {"type": "integer", "minimum": 1, "maximum": 60}, "value": share}, ["kind", "text"])}}, ["id", "said", "look", "parts"])
    some = lambda least, most, parts: {"type": "array", "minItems": least, "maxItems": most, "items": block(parts)}
    def led(most: int, parts: int) -> dict:  # the huge thing first, then what belongs to it
        return {"type": "array", "minItems": 2, "maxItems": most, "prefixItems": [block(1, True), *[block(parts)] * (most - 1)]}
    return obj({
        "see": text(260), "form": {"enum": FORMS}, "title": text(48), **({"world": {"enum": list(motion.WORLDS)}} if worlds else {"ground": {"enum": list(GROUNDS)}, "letters": {"enum": LETTERS}}), "layout": {"enum": ["row", "column", "center"] if small else ["row", "column", "split", "hub", "steps", "grid", "center", "orbit", "poster"]}, **({} if small else {"space": {"enum": SPACES}, "behind": text(14)}),
        "blocks": {"type": "array", "minItems": 1, "maxItems": 2, "prefixItems": [block(1, True), block(1)]} if screen == "start" and hero else led(2, 2) if small and hero else led(3, 4) if hero else {"anyOf": [some(1, 1, 4), some(2, 2, 2)]} if small else some(1, 6, 5),
        "links": {"type": "array", "maxItems": 5, "items": obj({"from": {"enum": ids}, "to": {"enum": ids}, "look": {"enum": ["line", "flow"]}})},
        "beats": {"type": "array", "minItems": 5, "maxItems": 12, "items": obj({"word": {"enum": heard}, "act": {"enum": ACTS}, "on": {"enum": every}, "to": {"enum": every}, "text": text(30), "value": share}, ["word", "act", "on"])},
    })


def tidy(plan: dict, line: str, also: str = "") -> dict:
    """Puts right what can be put right without asking again: ids, dead references, the order of the words, numbers nobody said."""
    p = json.loads(json.dumps(plan))
    said = motion.numbers(f"{line} {also}")  # also: words of the user, who may bring in a number
    p["blocks"] = [{**b, "id": BLOCKS[i], "was": b["id"]} for i, b in enumerate([b for b in p["blocks"] if b.get("parts") or (b.get("name") or "").strip() or b.get("icon", "none") != "none"][:6])]  # one with nothing in it cannot be seen
    new = {}
    for b in p["blocks"]:
        new.setdefault(b["was"], b["id"])
        keep = []
        for k, x in enumerate(b.get("parts") or []):
            x["text"] = x.get("text", "").strip()
            if x.get("icon") not in icons():
                x.pop("icon", None)
            else:
                x["icon"] = drawn(x["icon"], f'{x["text"]} {b.get("name", "")} {b.get("said", "")}', f"{line} {also}")
            if x["kind"] == "icons":
                x["text"] = "|".join(drawn(i, b.get("said", ""), f"{line} {also}") for i in (re.sub(r"[\s_]+", "-", t.strip().lower()) for t in re.split(r"[|,]", x["text"])) if i in icons())
            if x["kind"] == "ring" and float(x.get("value", 0)) not in said:
                x["kind"] = "meter"
            if x["kind"] == "number" and not re.search(r"\d", x["text"]):
                x["kind"] = "text"
            if x["kind"] == "draw":
                if not drawable(x["text"]):
                    continue
            elif x["kind"] == "bars":
                L = [m for q in x["text"].split("|") if (m := re.fullmatch(r"\s*(.+?)[\s:]+(\d{1,3})\s*%?\s*", q))][:5]
                if len(L) < 2:
                    continue
                x["text"] = "|".join(f"{m[1].strip()[:18]} {min(100, int(m[2]))}" for m in L)
            elif x["kind"] == "huge":
                x["text"] = " ".join(x["text"].split()[:3])
            elif x["kind"] not in ("number", "code", "ring"):
                x["text"] = x["text"][:64]
            if x["kind"] not in ("number", "code", "ring", "draw", "bars"):
                x["text"] = honest(x["text"], said)
            if FILLER.search(x["text"]) and len(b["parts"]) > 1:  # what a waiting program shows says nothing
                continue
            if x["kind"] == "page" and len(x["text"].split()) > 5:  # a document has a heading, its words are lines
                head = re.split(r"[:.\n|]", x["text"])[0].split()
                x["text"] = " ".join(head[:5] if len(head) > 1 else x["text"].split()[:5])
            if x["kind"] == "number" and re.fullmatch(r"[01]", x["text"]):  # "one prompt" is not a figure
                continue
            if x["kind"] == "text" and (any(q["kind"] == "text" for q in keep) or len(x["text"].split()) > 6):  # one big statement; the others are lines of a list
                x["kind"] = "row"
            if x["kind"] == "swarm":  # points can write one short word, or take the shape of an icon
                if x["text"].lower() in icons():
                    x["icon"], x["text"] = drawn(x["text"].lower(), b.get("said", ""), f"{line} {also}"), ""
                elif len(x["text"]) > 9:
                    x["text"] = "" if x.get("icon") else x["text"].split()[0][:9]
            if x["kind"] in ("core", "field", "coins", "globe") and len(x["text"].split()) > 4:
                x["text"] = ""
            if not x["text"] and x["kind"] not in WORDLESS and not (x["kind"] in ("row", "swarm") and x.get("icon")):
                continue
            x["old"] = f"{b['was']}{k + 1}"
            keep.append(x)
        if b.get("icon") in icons():
            b["icon"] = drawn(b["icon"], f'{b.get("name", "")} {b.get("said", "")}', f"{line} {also}")
        if b["look"] == "pill" and (len(keep) > 1 or any(x["kind"] not in ("row", "chips") for x in keep)):  # a pill holds one short line
            b["look"] = "card"
        for k, x in enumerate(keep):
            x["id"] = f"{b['id']}{k + 1}"
            new.setdefault(x.pop("old"), x["id"])
        b["parts"] = keep
        del b["was"]
    there = {b["id"]: b for b in p["blocks"]} | {x["id"]: x for b in p["blocks"] for x in b["parts"]}
    words = [plain(w) for w in line.split()]
    beats, at = [], 0
    for e in p.get("beats") or []:
        if e.get("text"):
            e["text"] = honest(e["text"], said)
        e["on"], to = new.get(e["on"]), new.get(e.get("to", ""))
        e.pop("to", None)
        if to:
            e["to"] = to
        if e["act"] == "change" and "swarm" in {there.get(e["on"], {}).get("kind"), *(x["kind"] for x in there.get(e["on"], {}).get("parts", []))}:  # points can only become an icon or one short word
            t = re.sub(r"[\s_]+", "-", e.get("text", "").lower())
            e["text"] = t if t in icons() else "" if len(e.get("text", "")) > 9 else e["text"].upper()
        if e["on"] not in there or e["act"] in ("send", "move_into") and (not to or to[0] == e["on"][0]) or e["act"] == "change" and not e.get("text"):
            continue
        if e["act"] in ("strike", "bad"):  # crossing out "No internet" would say that there is internet
            q = there[e["on"]]
            inside = " ".join(x["text"] for x in q["parts"]) if "parts" in q else q["text"]
            if re.match(r"(no|not|without|zero|never)\b", inside.strip(), re.I):
                e["act"] = "focus"
        if e["act"] in ("fill", "empty") and there[e["on"]].get("kind", "meter") not in FILLS:  # it means the bar next to it
            e["on"] = next((x["id"] for x in there[e["on"][0]]["parts"] if x["kind"] in FILLS), e["on"])
        L = [i for i, w in enumerate(words) if w == plain(e["word"])]
        if not L:
            continue
        i = next((i for i in L if i >= at), L[-1])
        at = max(at, i)
        gone = {q["on"] for _, q in beats if q["act"] in LEAVES}
        if {e["on"], e["on"][0], e.get("to", "-"), e.get("to", "-")[0]} & gone:  # it has left already
            continue
        if not any(q["on"] == e["on"] and q["act"] == e["act"] and e["act"] not in ("fill", "empty", "change", "send", "focus") for _, q in beats):
            beats.append((i, e))
    p["beats"] = [e for _, e in sorted(beats, key=lambda q: q[0])]
    p["links"] = [{**q, "from": new[q["from"]], "to": new[q["to"]]} for q in p.get("links") or [] if new.get(q["from"]) and new.get(q["to"]) and q["from"] != q["to"]]
    if len(p["blocks"]) == 1:
        p["layout"] = "center"
    elif p["layout"] == "center" or p["layout"] == "hub" and len(p["blocks"]) < 3:
        p["layout"] = "row"
    for b in p["blocks"]:
        if b.get("name"):
            b["name"] = honest(b["name"], said)
    p["title"] = " ".join(p.get("title", "").split())
    if "behind" in p:  # only a word that is really spoken, and not one that is in front as well
        w = str(p["behind"] or "").strip(' .,!?"*')
        front = {plain(x["text"]) for b in p["blocks"] for x in b["parts"]} | {plain(b.get("name", "")) for b in p["blocks"]}
        p["behind"] = w.upper() if w and len(w.split()) < 3 and all(plain(q) in words for q in w.split()) and plain(w) not in front else ""
    if len(p["blocks"]) > 5 and p["layout"] == "orbit":
        p["layout"] = "hub"
    shocks = [e for e in p["beats"] if e["act"] == "shock"]
    p["beats"] = [e for e in p["beats"] if e["act"] != "shock" or any(e is q for q in shocks[:2])]
    if p["title"].count("*") % 2:
        p["title"] = p["title"].replace("*", "")
    return p


def drawable(d: str) -> bool:
    """A line drawing the engine can draw: path commands only, inside its square, and more than a stroke."""
    n = [float(x) for x in re.findall(r"-?\d+(?:\.\d+)?", d)]
    return bool(re.fullmatch(r"\s*M[MLHVCSQTAZ\d\s,.\-]+", d)) and len(n) >= 8 and all(-2 <= x <= 102 for x in n)


def one_light(p: dict) -> dict:
    """Beside the speaker there is room for one thing made of light. The others become a plain line with an icon."""
    seen = False
    for b in p["blocks"]:
        for x in b["parts"]:
            if x["kind"] in MATTER:
                if seen and (x["text"] or b.get("name")):
                    x |= {"kind": "row", "text": x["text"].replace("|", " ") or b["name"], "icon": x.get("icon") or b.get("icon") or "none"}
                    if b["look"] == "bare":
                        b["look"] = "card"
                seen = True
    return p


def faults(p: dict, line: str, also: str = "", place: str = "full") -> list[str]:
    """What is weak about a plan, in words the AI can act on."""
    out = []
    reads = lambda x: "" if x["kind"] == "draw" else x["text"].replace("|", " ") if x["kind"] == "layers" else re.sub(r" \d+(?=\||$)", "", x["text"]).replace("|", " ") if x["kind"] == "bars" else x["text"]
    shown = [p["title"], *(b.get("name", "") for b in p["blocks"]), *(reads(x) for b in p["blocks"] for x in b["parts"]), *(e.get("text", "") for e in p["beats"] if e.get("text") not in icons())]
    new = sorted({s for s in shown if motion.numbers(s) - motion.numbers(f"{line} {also}") - {1.0}})
    if new:
        out.append(f"numbers nobody said: {'; '.join(new)[:120]}")
    if len(p["title"].replace("*", "").split()) > 8:
        out.append("the title is too long: 2 to 6 words")
    lasting = [e for e in p["beats"] if e["act"] in LASTING]
    need = 2 if place == "full" else 1  # a small one only underlines what the speaker says
    if len(p["beats"]) < need + 2 or len(lasting) < need:
        out.append(f"too little happens: at least {'two beats' if need == 2 else 'one beat'} must change something for good (fill, drop, send, move_into, change, bad, good, strike, copies) on the word that says it")
    texts = [s.strip().lower() for s in shown[1:] if len(s.split()) > 1]
    twice = {s for s in texts if texts.count(s) > 1}
    if twice and len(p["blocks"]) < 4:
        out.append(f"the same words twice: {', '.join(sorted(twice))[:80]}")
    typed = {x["text"] for b in p["blocks"] for x in b["parts"] if x["kind"] == "code"}
    named = lambda s: re.search(r"[^\W\d_]{3,}.*\.[a-z0-9]{2,4}$", s, re.I) and not re.match(r"(file|document|doc|data|untitled|test)[\W_]*\d*\.", s, re.I)  # "Biology_Notes.pdf" is what a real file is called
    lazy = [s for s in shown[1:] if not named(s.strip()) and ("_" in s and s not in typed and not re.search(r"\w\(.*\)", s)) or not named(s.strip()) and re.search(r"\b(data|item|page|point|log|task|step|file|message|document|text|entry|info|source|answer|doc|option|tool|example|packet)s?[ _]?(\d|[a-c]\b)|\.\.\.|…|^(old|new|current|clean|garbled) (data|page|item|info|message|text|output|input)s?$|^(error|processing|loading|output|result)s?\b|here$", s.strip(), re.I)]
    if lazy:
        out.append(f'placeholders instead of real contents: {", ".join(lazy[:4])}. Write what would really stand there')
    alone = [x["text"] for b in p["blocks"] for x in b["parts"] if x["kind"] in ("row", "text", "chips") and re.search(r"[:=]\s*$", x["text"])]
    if alone:
        out.append(f'a label with no value: "{alone[0]}". Write what it is, next to it')
    if place != "full" and (len(p["blocks"]) > 2 or sum(len(b["parts"]) for b in p["blocks"]) > 4):
        out.append("too much on screen: beside the speaker there is room for 1 or 2 blocks with at most 4 parts in all")
    long = [x["text"] for b in p["blocks"] for x in b["parts"] if x["kind"] in ("row", "text", "chips") and len(x["text"].split()) > 7]
    if long:
        out.append(f'too many words in one part: "{long[0]}"')
    moved = {e["on"] for e in p["beats"] if e["act"] == "fill"}
    idle = [x for b in p["blocks"] for x in b["parts"] if x["kind"] == "meter" and not x.get("value", 100) and not {x["id"], b["id"]} & moved]
    if idle:
        out.append(f'the bar "{idle[0]["text"]}" ({idle[0]["id"]}) stays empty to the end: fill it on its word, or leave it out')
    left = {e["on"] for e in p["beats"] if e["act"] in LEAVES}
    for b in p["blocks"]:
        if b["look"] == "bare" and not b.get("name"):  # no box to be seen around it
            continue
        what = b.get("name") or b["look"]
        if b["id"] not in left and b["parts"] and all(x["id"] in left for x in b["parts"]):
            out.append(f'"{what}" ({b["id"]}) is an empty box at the end: something must stay in it')
        busy = {e["on"][0] for e in p["beats"] if e["act"] != "show"} | {e.get("to", "-")[0] for e in p["beats"]} | {q[k] for q in p["links"] for k in ("from", "to")}
        if len(p["blocks"]) > 1 and b["id"] not in busy:
            out.append(f'"{what}" ({b["id"]}) only stands there: let something happen to it on its word, or leave it out')
    if p["blocks"] and all(b["id"] in left for b in p["blocks"]):
        out.append("the last picture is empty")
    read = sum(len(s.split()) for s in shown[1:])
    if read > (34 if place == "full" else 20):
        out.append(f"{read} words to read besides the title: nobody can read that while listening. At most {25 if place == 'full' else 12}")
    if not any(b["parts"] for b in p["blocks"]) and len(p["blocks"]) < 3:
        out.append("almost empty: put real contents into the blocks")
    return out


IDEAS = {"type": "object", "additionalProperties": False, "required": ["meaning", "ideas"], "properties": {
    "meaning": {"type": "string", "maxLength": 200}, "ideas": {"type": "array", "minItems": 3, "maxItems": 3, "items": {"type": "string", "maxLength": 260}}}}
VERDICT = {"type": "object", "additionalProperties": False, "required": ["see", "explains", "clean", "beautiful", "wrong", "fix"], "properties": {
    "see": {"type": "string", "maxLength": 300}, "explains": {"type": "integer", "minimum": 0, "maximum": 10}, "clean": {"type": "integer", "minimum": 0, "maximum": 10},
    "beautiful": {"type": "integer", "minimum": 0, "maximum": 10}, "wrong": {"type": "array", "maxItems": 3, "items": {"type": "string", "maxLength": 40}}, "fix": {"type": "string", "maxLength": 300}}}


@dataclass
class Try:
    idea: str
    plan: dict = field(default_factory=dict)
    faults: list[str] = field(default_factory=list)
    first: list[str] = field(default_factory=list)  # what was wrong at the first try: this is what it learns from
    slow: bool = False  # a pause in it: worth another try, but no reason to throw it away
    odd: list[str] = field(default_factory=list)  # words that are misspelled or belong to another topic
    wrong: int = 0  # how many of them were measured; the rest is the opinion of the AI, which likes nothing
    score: float = 0
    verdict: dict = field(default_factory=dict)
    sheet: Path | None = None
    against: str = ""  # what in it says the opposite of the words
    alike: bool = False  # built like one of the graphics just before it
    free: list[str] = field(default_factory=list)  # what it shows although nobody said it
    small: bool = False  # floats beside the speaker, who explains the rest


def rank(q: Try) -> tuple:
    """What was measured counts before what the AI thinks of its own work."""
    return q.sheet is not None, -q.wrong - len(q.odd) - 0.7 * min(4, len(q.free)) - 0.8 * q.alike - 2 * bool(q.against) - 0.5 * q.slow, q.score


def opposite(b, p: dict, line: str) -> str:
    """A tick on what the speaker calls worse, or a cross on what is better. The AI only says what the speaker thinks of each thing; the comparing is done here."""
    names = {x["id"]: (x.get("name") or "").strip() or " ".join(q["text"] for q in x["parts"] if q["text"] and q["kind"] != "draw")[:60] for x in p["blocks"]}
    names |= {q["id"]: q["text"] for x in p["blocks"] for q in x["parts"] if q["kind"] != "draw"}
    marks = {names[e["on"]]: e["act"] for e in p["beats"] if e["act"] in ("good", "bad", "strike") and names.get(e["on"])}
    if not marks:
        return ""
    sides = [*dict.fromkeys([*marks, *(names[x["id"]] for x in p["blocks"] if names[x["id"]])]), "none of them"]
    pick_one = {"type": "string", "enum": sides}
    form = {"type": "object", "additionalProperties": False, "required": ["meaning", "compares", "better", "worse"], "properties": {
        "meaning": {"type": "string", "maxLength": 240}, "compares": {"type": "boolean"}, "better": pick_one, "worse": pick_one}}
    got = b.ask("You read what a speaker says (Hindi in English letters and English mixed) and say which side comes off better.",
                f'SPOKEN: "{line}"\nmeaning: in simple English, what does the speaker recommend, praise, warn of or call weaker, and why? compares: does the speaker set two things against each other? '
                f'THINGS: {"; ".join(sides[:-1])}. better: the one that comes off better in this sentence (recommended, faster, safer, enough). worse: the one that comes off worse (slower, risky, not needed). "none of them" when it is only a step or is not judged.', schema=form, heat=0.1, most=350)
    if got["compares"] and got["better"] != got["worse"]:
        if marks.get(got["better"], "good") != "good":
            return f'"{got["better"]}" is crossed out, but the speaker calls it the better one'
        if marks.get(got["worse"]) == "good":
            return f'"{got["worse"]}" gets a tick, but the speaker calls it worse'
    return ""


LITERAL = """You compare what a graphic shows with what the speaker says at that moment (Hindi in English letters and English mixed).
"means": the sentence in simple English. Then for every numbered text on screen:
is: said = the speaker says it, in these or other words or in Hindi; part = an ordinary label of a thing the speaker names (a chat has "Send", a download has "Downloading"); invented = a subject, tool, name, file, question, number or claim the speaker does not speak of.
instead: for an invented one, 1 to 4 simple English words for what the speaker really names at that place, different from all other texts on screen; empty when nothing fits or when it is not invented.
Example: the speaker says "it tests me on my own study notes". "Study notes" said, "Quiz" said, "Start" part, "History of Rome" invented (no subject was named), instead "My own notes"; "What is mitosis?" invented, instead "Test me"."""


def literal(b, p: dict, line: str) -> tuple[dict, list[str]]:
    """The plan with the speaker's own words in the places where something stood that nobody said, and what is still left of that."""
    said = set(re.findall(r"[a-z0-9]+", line.lower()))
    T = {k: t for k, t in texts(p).items() if k != "title" and t.strip() and t not in icons() and set(re.findall(r"[a-z0-9]+", t.lower())) - said}
    L = list(dict.fromkeys(T.values()))[:14]
    if not L:
        return p, []
    one = {"type": "object", "additionalProperties": False, "required": ["is", "instead"], "properties": {"is": {"enum": ["said", "part", "invented"]}, "instead": {"type": "string", "maxLength": 32}}}
    form = {"type": "object", "additionalProperties": False, "required": ["means", *(str(i + 1) for i in range(len(L)))], "properties": {"means": {"type": "string", "maxLength": 240}, **{str(i + 1): one for i in range(len(L))}}}
    doing.say("Checking that it shows only what you say")
    try:
        got = b.ask(LITERAL, f'SPOKEN: "{line}"\nON SCREEN\n' + "\n".join(f"{i + 1}. {t}" for i, t in enumerate(L)), schema=form, heat=0.1, most=200 + 34 * len(L))
    except ValueError:
        return p, []
    wrong = {t: got[str(i + 1)]["instead"].strip(' ."') for i, t in enumerate(L) if got[str(i + 1)]["is"] == "invented"}
    odd = {w for t in wrong for w in re.findall(r"[a-z]{7,}", t.lower())} - said - set(re.findall(r"[a-z]+", str(got["means"]).lower())) - {"question", "questions", "message", "download", "computer"}
    wrong |= {t: "" for t in L if t not in wrong and odd & set(re.findall(r"[a-z]{7,}", t.lower()))}  # its relatives go with it
    if not wrong:
        doing.result("yes")
        return p, []
    q, there = json.loads(json.dumps(p)), {t.lower() for t in texts(p).values() if t not in wrong}

    def new(t: str) -> str:
        bad = set(re.findall(r"[a-z]{5,}", t.lower())) - said - set(re.findall(r"[a-z]+", str(got["means"]).lower())) - {"question", "questions", "message", "download", "computer"}
        w = " ".join(x for x in wrong[t].split()[:5] if plain(x) not in bad)  # "Neuron question" would bring the neuron back
        w = honest(w[:1].upper() + w[1:], motion.numbers(line))
        if not w or w.lower() in there or w.lower() == t.lower():
            return ""
        there.add(w.lower())
        return w
    left = []
    for x in q["blocks"]:
        for m in list(x["parts"]):
            if m.get("text") in wrong and m["kind"] not in ("icons", "draw", "bars"):
                t, m["text"] = m["text"], ""
                m["text"] = new(t)
                if not m["text"] and m["kind"] not in WORDLESS:
                    if len(x["parts"]) > 1:
                        x["parts"].remove(m)
                    else:
                        m["text"] = t
                        left.append(t)
        if x.get("name") in wrong:
            t = x["name"]
            x["name"] = new(t)
            if not x["name"] and not x["parts"]:
                x["name"] = t
                left.append(t)
    for e in q["beats"]:
        if e.get("text") in wrong:
            e["text"] = new(e["text"])
            if not e["text"] and e["act"] == "change":
                e["act"] = "focus"
    q = tidy(q, line)
    doing.result("; ".join(f"“{t}” became “{w}”" if w else f"“{t}” was taken out" for t, w in wrong.items())[:300])
    return q, left


WORLD = """You choose the colours of the graphics in one video, as a good art director does. Each graphic gets one colour world that fits what is said in it. Graphics that follow each other look clearly different; the same world comes back only for the same subject.
THE WORLDS
"""


def worlds(b, lines: list[str], seed: int = 0) -> list[str]:
    """One colour world for each graphic, by what is said in it. Never the same twice within four, and dark and light take turns now and then."""
    names, n = list(motion.WORLDS), len(lines)
    want: list[str] = []
    if b is not None and n:
        doing.say("Choosing the colours of every graphic")
        two = {"type": "array", "minItems": 2, "maxItems": 2, "items": {"enum": names}}
        try:
            got = b.ask(WORLD + "\n".join(f"{k}: {v[0]} ({v[1]})" for k, v in motion.WORLDS.items()), "THE GRAPHICS\n" + "\n".join(f'{i + 1}. "{q[:200]}"' for i, q in enumerate(lines)) + "\nGive the best and the second best world for each.",
                        schema={"type": "object", "additionalProperties": False, "required": [str(i + 1) for i in range(n)], "properties": {str(i + 1): two for i in range(n)}}, heat=0.3, most=40 * n + 60)
            want = [[w for w in got[str(i + 1)] if w in names] for i in range(n)]
        except (ValueError, KeyError, OSError) as e:
            log.warning("colours are chosen by turns: %s", e)
    pick, out = random.Random(seed), []
    for i in range(n):
        near = out[-3:]
        rest = sorted(names, key=lambda w: (out.count(w), pick.random()))
        same = len(out) > 1 and motion.WORLDS[out[-1]][1] == motion.WORLDS[out[-2]][1] and motion.WORLDS[out[-1]][1]  # after two dark ones a light one, if there is a choice
        L = [w for w in [*(want[i] if want else []), *rest] if w not in near and out.count(w) < 2 + n // 12]
        out.append(next((w for w in L[:2] if motion.WORLDS[w][1] != same), None) or (next((w for w in rest if w not in near and motion.WORLDS[w][1] != same), L[0]) if same and len(out) > 2 and motion.WORLDS[out[-3]][1] == same else L[0]))
    doing.result(", ".join(out))
    return out


HEADLINE = """You are the editor of a YouTube channel and check one headline that is shown while a sentence is spoken (Hindi in English letters and English mixed).
point: what the speaker says in THIS sentence, in simple English, one short sentence.
fits: is it a whole phrase that makes sense by itself ("Request a custom" is broken off), and does it say exactly that point? A headline about something else in the video does not fit, nor one that leaves out what the sentence is mainly about, nor one that contradicts the things SHOWN below it ("It is free" above a paid plan).
again: does one of the EARLIER headlines already say the same thing in other words?
better: a headline of 2 to 5 English words for the point, with the speaker's own words wherever they are English, a whole thought, different from the earlier ones, no numbers that were not said, with *stars* around the one word that matters."""


def headline(b, title: str, line: str, before: list[str] = (), shown: str = "") -> str:
    """The headline, or a better one when it misses the point of the sentence or repeats an earlier one."""
    flat = lambda t: re.sub(r"[^\w ]", "", t).lower().split()
    form = {"type": "object", "additionalProperties": False, "required": ["point", "fits", "again", "better"], "properties": {
        "point": {"type": "string", "maxLength": 200}, "fits": {"type": "boolean"}, "again": {"type": "boolean"}, "better": {"type": "string", "maxLength": 48}}}
    doing.say("Checking that the headline fits the sentence", title.replace("*", ""))
    try:
        got = b.ask(HEADLINE, f'SPOKEN: "{line}"\nHEADLINE: "{title.replace("*", "")}"\nSHOWN below it: {shown or "nothing"}\nEARLIER: {"; ".join(t.replace("*", "") for t in before) or "none"}', schema=form, heat=0.1, most=260)
    except ValueError:
        return title
    new = " ".join(got["better"].strip(' ."').split())
    said = set(re.findall(r"\d+", line))
    if (got["fits"] and not (got["again"] and before)) or not 2 <= len(new.split()) <= 6 or new.count("*") not in (0, 2) or set(re.findall(r"\d+", new)) - said or flat(new) in [flat(t) for t in before]:
        return title
    if "*" not in new:  # one word always stands out: the longest one after the first
        most = max(new.split()[1:], key=len)
        new = f"{new[:(i := new.rindex(most))]}*{most}*{new[i + len(most):]}"
    doing.result(f"changed to: {new.replace('*', '')}")
    return new


def alike(p: dict, q: dict) -> int:
    """How many of four things two graphics have in common: arrangement, number of blocks, what the boxes look like, what is mostly in them."""
    kinds = lambda x: sorted(m["kind"] for b in x["blocks"] for m in b["parts"])
    most = lambda x: max(sorted(set(kinds(x))), key=kinds(x).count, default="")
    return sum([p.get("layout") == q.get("layout"), len(p["blocks"]) == len(q["blocks"]), sorted(b["look"] for b in p["blocks"]) == sorted(b["look"] for b in q["blocks"]), most(p) == most(q)])


def good(q: Try) -> bool:
    """May it be shown in a video? Nothing measurably wrong, it does not say the opposite, and a full one comes across at least a little. Beside a small one the speaker explains."""
    return bool(q.plan) and q.sheet is not None and not q.wrong and not q.against and (q.small or q.verdict.get("explains", 0) >= 3)


BELOW = """

THIS ONE FLOATS BELOW THE SPEAKER'S FACE, on a low pane as wide as the upright picture, while the speaker keeps talking and the subtitles run above it. So: ONE block, or TWO side by side (layout row or center), title of 2 to 4 words, at most 8 words besides it, one clear thing happening. Large, simple and LOW: at most two parts in a block; a name with its icon, one number, one bar that fills, one thing that is crossed out."""


def showpieces(line: str, place: str, pick: random.Random, n: int = 2) -> list[dict]:
    """The ones that fit this place, built differently from each other, those about a similar thing first."""
    W = learn._words(line)
    L = sorted((m for m in masters().values() if (m["place"] != "full") == (place != "full")), key=lambda m: -(0.8 * len(W & learn._words(m["line"])) + 2 * pick.random()))
    out: list[dict] = []
    for m in L:
        if len(out) < n and (place != "full" or m["plan"]["layout"] not in {x["plan"]["layout"] for x in out}):
            out.append(m)
    return out


def around(place: str) -> str:
    """What the AI has to know about the place its graphic gets."""
    return "" if place == "full" else BELOW if place == "bottom" else BESIDE


def think(b, line: str, story: str = "", used: list[str] = (), more: str = "") -> dict:
    t = f'THE VIDEO: {story or "a video about AI"}\nTHE MOMENT, word for word: "{line}"\n'
    t += "Show what THIS moment says, not what the video says in general. When it asks the viewer to do something (comment, download, follow), show exactly that being done.\n"
    if used:
        t += "ALREADY SHOWN in this video. Another message, another headline, other things on screen: " + "; ".join(used[-10:]) + "\n"
    return b.ask(THINK + more, t + "Give the meaning in one sentence, then three different ideas.", schema=IDEAS, heat=0.9, most=700)


@lru_cache(maxsize=1)
def masters() -> dict[str, dict]:
    """Showpieces a designer made about other subjects, to learn the level of craft from. They are never put into a video: see copied()."""
    f = Path(__file__).parent / "masters.json"
    return json.loads(f.read_text(encoding="utf-8")) if f.is_file() else {}


def copied(p: dict) -> str:
    """The showpiece this one was taken from instead of being thought up, or nothing."""
    own = lambda x: {t.lower() for k, t in texts(x).items() if k != "title" and len(t) > 3 and t not in icons()}
    build = lambda x: (x["layout"], [(b["look"], [m["kind"] for m in b["parts"]]) for b in x["blocks"]])
    acts = lambda x: [(e["act"], e["on"]) for e in x["beats"]]
    for name, m in masters().items():
        q = m["plan"]
        if (plain(p["title"]) == plain(q["title"])) + len(own(p) & own(q)) > 1 or build(p) == build(q) and len(set(acts(p)) & set(acts(q))) > 0.6 * len(q["beats"]):
            return name
    return ""


def teach(pick: random.Random, n: int = 4, own: list[dict] = (), best: list[dict] = ()) -> str:
    """A few lessons, of different layouts where possible, and the best of its own earlier work."""
    L = pick.sample(lessons(), len(lessons()))
    out: list[dict] = []
    for x in L:
        if len(out) < n and x["plan"]["layout"] not in {q["plan"]["layout"] for q in out}:
            out.append(x)
    return "\n\nEXAMPLES of the craft. Yours is about something else, so it must look different.\n" + "\n".join(
        f'SPOKEN: "{x["line"]}"\n{json.dumps({k: v for k, v in x["plan"].items() if k not in ("hand", "world", "enter", "ground", "letters")}, ensure_ascii=False, separators=(",", ":"))}' for x in [*out[:max(0, n - len(own) - len(best))], *own, *best])


def look(shots: list[tuple[str, motion.Shot]], folder: Path, more: int = 0) -> dict[str, tuple[list[str], Path | None]]:
    """Draws six moments of each on one sheet: {name: (faults, sheet)}. more: this many further pictures, evenly spaced, are drawn after them for measuring."""
    from PIL import Image

    files: dict[str, str] = {}
    folder.mkdir(parents=True, exist_ok=True)
    jobs = []
    for name, s in shots:
        j = motion._job(s, files)
        jobs.append({**j, "id": name, "out": str(folder / name), "shots": [round(s.dur * k, 2) for k in (*(0.1, 0.27, 0.43, 0.58, 0.73, 0.88), *((k + 0.5) / more for k in range(more)))]})
    try:
        back = motion._run(jobs, files, 3)
    except (subprocess.TimeoutExpired, RuntimeError):  # one that never ends must not take the others with it
        back = {}
        for j in jobs:
            try:
                back |= motion._run([j], files, 1)
            except (subprocess.TimeoutExpired, RuntimeError):
                back[j["id"]] = {"error": "it cannot be drawn"}
    out = {}
    for j in jobs:
        q = back.get(j["id"], {"error": "it never finished"})
        if q.get("error"):
            out[j["id"]] = ([q["error"].split("\n")[0]], None)
            continue
        pics = [Image.open(folder / f"{j['id']}.{k}.png").convert("RGB") for k in range(6)]
        if j["clear"] and j["place"] in ("left", "right"):  # only the part it is in, large enough to be judged
            x = {"left": 0.02, "right": 0.6}[j["place"]]
            pics = [p.crop((int(x * j["w"]), int(0.06 * j["h"]), int((x + 0.38) * j["w"]), int(0.92 * j["h"]))) for p in pics]
        elif j["clear"] and j["place"] == "bottom":
            pics = [p.crop((0, int(0.5 * j["h"]), j["w"], int(0.83 * j["h"]))) for p in pics]
        w = 480 if pics[0].width > pics[0].height else 270
        h = w * pics[0].height // pics[0].width
        sheet = Image.new("RGB", (3 * w + 12, 2 * h + 6), (0, 0, 0))
        for k, p in enumerate(pics):
            sheet.paste(p.resize((w, h), Image.LANCZOS), (k % 3 * (w + 6), k // 3 * (h + 6)))
        p = folder / f"{j['id']}.sheet.jpg"
        sheet.save(p, quality=90)
        kinds = {re.sub(r"^at [\d.]+s ", "", str(f[2])): str(f[2]) for f in reversed(q["faults"]) if f[1] == "look"}  # each problem once, when it first shows
        out[j["id"]] = (list(kinds.values())[::-1][:6], p)
    return out


def corner(place: str, shape: str) -> bool:
    """The speaker sits in the lower right corner of a full wide graphic: nothing else may stand there."""
    return place == "full" and shape == "wide"


def dress(mode: str, seed: int, n: int) -> list[tuple[str, str]]:
    """One look for a whole video, as the good ones do it: the same ground and letters throughout, and now and then the accent colour itself as the ground."""
    pick = random.Random(seed)
    main, letters = pick.choice(["paper", "grid"] if mode == "light" else ["night", "glow"]), pick.choice(["bold", "bold", "bold", "serif"])
    return [("colour" if k % 4 == 2 else main, letters) for k in range(n)]


def sketch(b, line: str, dur: float, idea: str, book: list[str], seed: int, shape: str = "wide") -> dict:
    """One design of one idea in one go, with the given rules: what the training compares."""
    pick = random.Random(f"{seed}{line}")
    craft = SCRIPT + learn.advice("full", book, shape) + teach(pick, 4)
    p = tidy(b.ask(craft, f'SPOKEN: "{line}"\nLENGTH: {dur:.1f} s\nIDEA: {idea}', schema=script_schema(line), heat=0.45, most=2400, seed=seed % 10000), line)
    p["world"] = pick.choice(list(motion.WORLDS))
    p["ground"], p["letters"] = "night" if motion.WORLDS[p["world"]][1] == "dark" else "paper", motion.WORLDS[p["world"]][3]
    return p


def invent(b, line: str, dur: float, folder: Path, *, story: str = "", words: list = (), used: list[str] = (), shape: str = "wide", place: str = "full",
           theme: dict | None = None, rounds: int = 1, seed: int = 0, tell=lambda s: None, grounds: list[str] = (), room: tuple[str, str] | None = None, world: str = "", before: list[dict] = (), orders: dict | None = None, screen: str = "") -> list[Try]:
    """screen: start or end, when nobody speaks and it opens or closes the video (screens.py). orders: what the director found in the sentence (brief.py): its meaning, the things that are named, and one picture that competes with the designer's own. before: the last graphics, which this one must not resemble. world: its colour world (motion.WORLDS). Without one, room: (ground, letters) of this video. grounds, when there is none: what the graphics before this one stood on. Three ideas (two for a small one beside the speaker), each composed, drawn, looked at and corrected. Best first."""
    theme = theme or motion.theme()
    pick = random.Random(f"{seed}{line}")
    tell("thinking of ideas")
    small = place != "full"
    doing.say("Thinking of three different ideas")
    got = think(b, line, story, used, around(place) + screens.DESIGN.get(screen, "") + (brief.facts(orders) if orders else ""))
    got["ideas"] = got["ideas"][:2 if small else 3]
    if orders:  # the last idea is the director's own; the best one wins
        got = {"meaning": orders["means"], "ideas": [*got["ideas"][:-1], brief.idea(orders) + (" And the Subscribe button, which is pressed." if screen == "end" else "")]}
    doing.result("; ".join(f"{i + 1}. {q}" for i, q in enumerate(got["ideas"])))
    led = lambda p: bool(p.get("blocks")) and p["blocks"][0]["look"] == "bare" and [x["kind"] for x in p["blocks"][0]["parts"]][:1] and p["blocks"][0]["parts"][0]["kind"] in HEROES
    first = bool(before) and bool(led(before[-1]))  # by turns: one of the ideas is built around one huge thing, the others are free
    forms = []
    made = [False, True, orders["one"]["made"] if orders and orders["one"]["made"] in HEROES else bool(screen)]  # what the director orders is not up for choice
    if screen:
        made[0] = True  # a screen always has one huge thing
    for h in made:
        form = script_schema(line, small, bool(world), h, screen)
        form["properties"].pop("world", None)  # it is chosen for the whole video at once
        form["required"] = [k for k in form["required"] if k != "world"]
        forms.append(form)
    forms = [forms[2] if orders and i == len(got["ideas"]) - 1 else forms[(i % 2 == 0) != first] for i in range(len(got["ideas"]))]
    tries = [Try(i, small=small) for i in got["ideas"]]
    craft = [SCRIPT + around(place) + screens.DESIGN.get(screen, "") + learn.advice(place, shape=shape) + teach(pick, 3 if small else 4, learn.examples(line, place, pick, 1), showpieces(line, place, pick)) for _ in tries]
    free = [g for g in GROUNDS if g not in list(grounds)[-2:]]  # never the same room twice in a row
    pick.shuffle(free)
    hands = pick.sample(["bold", "serif", "bold", "mono"], 4)  # left to itself it always takes the same letters
    task = lambda q: f'SPOKEN: "{line}"\nMEANING: {got["meaning"]}{brief.facts(orders) if orders else ""}\nLENGTH: {dur:.1f} s\nIDEA: {q.idea}' + ("" if small or world else f'\nGROUND: {room[0] if room else free[tries.index(q) % len(free)] if q in tries else free[0]}')
    shot = lambda q: motion.Shot("studio", {"plan": q.plan, "words": [list(w) for w in words], "corner": corner(place, shape)}, dur, shape, place, place != "full", theme)
    todo = list(range(len(tries)))
    older: dict[int, list[Try]] = {i: [] for i in todo}  # a correction can also make it worse: the best version is kept
    for r in range(rounds + 1):
        for i in todo:
            q = tries[i]
            tell(f"{'composing' if not r else 'correcting'} idea {i + 1}: {q.idea[:90]}")
            doing.say(f"{'Designing' if not r else 'Repairing'} idea {i + 1} of {len(tries)}", q.idea if not r else "wrong with it: " + "; ".join(map(str, q.faults[:3])))
            fix = ""
            if r:
                raw = {k: v for k, v in q.plan.items() if k not in ("hand", "world", "enter", "screen")}
                fix = f"\n\nYOUR PLAN:\n{json.dumps(raw, ensure_ascii=False, separators=(',', ':'))}\n\nWHAT IS WRONG WITH IT:\n- " + "\n- ".join(q.faults) + "\nWrite the whole plan again with this corrected. Keep what was good."
                older[i].append(q)
                q = tries[i] = Try(q.idea, small=small)
            try:
                q.plan = tidy(b.ask(craft[i], task(q) + fix, schema=forms[i], heat=0.7 if not r else 0.5, most=2400), line)
                if small:
                    q.plan = one_light(q.plan)
                q.plan, q.free = literal(b, q.plan, line)
                q.plan["ground"] = "night" if small else room[0] if room else free[i % len(free)]
                if screen:
                    screens.settle(q.plan, screen)
                    q.plan["screen"] = screen  # its title is drawn far larger
                q.plan["hand"] = train.hand()  # stays with this graphic, whatever is learned later
                q.plan["letters"] = room[1] if room else hands[i % len(hands)]
                if world:
                    q.plan |= {"world": world, "ground": "night" if motion.WORLDS[world][1] == "dark" else "paper", "letters": motion.WORLDS[world][3]}
            except ValueError:  # an answer cut off in the middle
                q.faults = ["the plan was too long: fewer blocks and parts"]
                doing.result("the design became too long and is not used")
                continue
            q.plan["enter"] = pick.choice([k for k in ENTER if k not in [x.get("enter") for x in before]]) if not r else older[i][0].plan.get("enter", "rise")
            q.faults = faults(q.plan, line, place=place) + screens.faults(q.plan, screen, line)
            q.alike = max((alike(q.plan, x) for x in before), default=0) >= 3
            if copied(q.plan):
                q.alike = True
                q.faults.append("it is a copy of one of the examples. The examples only show the level: think up your own picture from the spoken words")
            elif q.alike:
                q.faults.append("it is built like one of the graphics just before it. Build it differently: another layout, other kinds of parts, or one huge thing instead of cards")
        ready = [i for i in todo if tries[i].plan]
        if ready:
            doing.say(f"Drawing six test pictures of idea {' and '.join(str(i + 1) for i in ready)}", by="The drawing engine")
        seen = look([(f"idea{i + 1}-{r}", shot(tries[i])) for i in ready], folder, 0 if small or shape != "wide" else 24) if ready else {}
        for i in ready:
            q = tries[i]
            f, q.sheet = seen[f"idea{i + 1}-{r}"]
            q.faults += f
            q.slow = any("nothing happens" in f for f in q.faults)
            q.wrong = sum("nothing happens" not in f for f in q.faults)
            if not r:
                q.first = list(q.faults)
            else:
                q.first = older[i][0].first
            if not q.sheet:
                continue
            tell(f"looking at idea {i + 1}")
            doing.say(f"Judging the test pictures of idea {i + 1}", f"measured faults: {'; '.join(map(str, q.faults[:3])) or 'none'}")
            q.verdict = v = b.ask("You are a strict art director. You see six moments of one animation, in reading order. Most animations deserve 4 to 7. Judge only what is visible.",
                                  f'It must explain: "{line}"\nSay what you see, then score: explains (would a viewer get the idea without sound?), clean (nothing cut off, overlapping, lost or empty), beautiful (composition, size, balance; is the picture filled?). wrong: words on screen that are misspelled or cut off, or that belong to another topic than the video ({story[:160] or "AI"}); empty when there are none. Then the one most important thing to fix.',
                                  schema=VERDICT, images=[q.sheet], heat=0.1, most=450)
            there = " ".join(texts(q.plan).values()).lower()
            q.odd = [w for w in v.get("wrong", []) if w.strip() and w.strip().lower() in there and w.strip().lower() not in line.lower()]  # only what is really written there
            if q.odd:
                q.faults.append(f"these words are misspelled or do not belong to this video: {', '.join(q.odd)}")
                if not r:
                    q.first = [*q.first, q.faults[-1]]
            q.against = opposite(b, q.plan, line)
            if q.against:
                q.faults.append(f"it says the opposite of the spoken words: {q.against}")
                if not r:
                    q.first = [*q.first, q.faults[-1]]
            if q.free:
                q.faults.append(f"the speaker never says this: {'; '.join(q.free[:5])}. Show the speaker's own words instead, or leave it out")
                if not r:
                    q.first = [*q.first, q.faults[-1]]
            q.score = max(0.0, (v["explains"] * 2 + v["clean"] + v["beautiful"]) / 4 - 0.8 * q.wrong - 0.6 * len(q.odd) - 0.5 * min(4, len(q.free)))
            near = None if small or shape != "wide" else train.near(folder, f"idea{i + 1}-{r}", dur)
            if near is not None:  # its own opinion is moody; how it measures against the videos the user likes is not
                q.score = round(0.7 * q.score + 0.3 * near, 2)
            doing.result(f"easy to understand {v['explains']}, clean {v['clean']}, beautiful {v['beautiful']} out of 10" + (f"; {near} out of 10 like the videos you like" if near is not None else ""))
            if q.score < 8 and v["fix"]:
                q.faults.append(v["fix"])
        # what is measurably wrong is corrected, until there are two sound ones to choose from; the opinion alone is not worth the time
        sound = sum(good(x) and not x.odd and not x.slow and len(x.free) < 2 and not x.alike for x in (max([*older[i], tries[i]], key=rank) for i in range(len(tries))))
        todo = [] if sound >= (1 if small else 2) else [i for i in todo if (not good(tries[i]) or tries[i].odd or tries[i].slow or tries[i].free or tries[i].alike) and tries[i].faults]
        if not todo:
            break
    best = sorted((max([*older[i], q], key=rank) for i, q in enumerate(tries)), key=rank, reverse=True)
    doing.say("Choosing the best idea")
    doing.result(best[0].idea if good(best[0]) else "none was good enough, so you stay in the picture here")
    return best


# ---- changes the user asks for --------------------------------------------------------------------------------------
def change(b, line: str, dur: float, folder: Path, plan: dict, wish: str, *, words: list = (), shape: str = "wide", theme: dict | None = None, seed: int = 0, rounds: int = 3, place: str = "full") -> tuple[dict, list[str]]:
    """The plan with the user's wish carried out, or a new one from the wish alone: (plan, what is still wrong). Empty when it did not work."""
    theme = theme or motion.theme()
    craft = SCRIPT + around(place) + teach(random.Random(f"{seed}{wish}"))
    own = {k: plan[k] for k in ("hand", "world", "ground", "letters", "enter", "screen") if k in plan}
    if plan.get("world"):
        craft += "\n\n\"world\": the colours of the whole graphic. Keep it, unless the user asks for other colours.\n" + "\n".join(f"{k}: {v[0]} ({v[1]})" for k, v in motion.WORLDS.items())
    show = lambda p: json.dumps({k: v for k, v in p.items() if k not in ("hand", "enter")}, ensure_ascii=False, separators=(",", ":"))
    start = f'SPOKEN: "{line}"\nLENGTH: {dur:.1f} s\n'
    start += (f"\nTHE PLAN AS IT IS:\n{show(plan)}\n\nTHE USER WANTS THIS CHANGED: {wish}\nWrite the whole plan again. Do exactly what the user wants, and leave everything else as it is."
              if plan else f"\nTHE USER WANTS TO SEE: {wish}")
    best: tuple[int, dict, list[str]] | None = None
    fix = ""
    for r in range(rounds):
        doing.say("Changing the graphic as you asked" if plan and not r else "Making the graphic you asked for" if not r else "Repairing the changed graphic", f"“{wish}”" if not r else "wrong with it: " + "; ".join(best[2][:3] if best else ["the answer was cut off"]))
        try:
            new = tidy(b.ask(craft, start + fix, schema=script_schema(line, place != "full", bool(plan.get("world"))), heat=0.5, most=2200), line, wish)
            new |= {k: own[k] for k in ("hand", "enter") if k in own}
            if new.get("world") in motion.WORLDS:
                new |= {"ground": "night" if motion.WORLDS[new["world"]][1] == "dark" else "paper", "letters": motion.WORLDS[new["world"]][3]}
        except ValueError:
            fix = "\n\nYour last answer was too long. Use fewer blocks and parts."
            continue
        doing.say("Drawing six test pictures of it", by="The drawing engine")
        seen, sheet = look([(f"change{r}", motion.Shot("studio", {"plan": new, "words": [list(w) for w in words], "corner": corner(place, shape)}, dur, shape, place, place != "full", theme=theme))], folder)[f"change{r}"]
        wrong = faults(new, line, wish, place) + seen
        doing.result("; ".join(map(str, wrong[:3])) or "nothing wrong found")
        hard = len(seen) + (100 if sheet is None else 0)  # what is wrong in the picture itself counts; matters of taste are the user's
        if best is None or (hard, len(wrong)) < (best[0], len(best[2])):
            best = hard, new, wrong
        if not wrong:
            break
        fix = f"\n\nYOUR LAST TRY:\n{show(new)}\n\nWHAT IS WRONG WITH IT:\n- " + "\n- ".join(map(str, wrong)) + "\nWrite the whole plan again with this corrected."
    if best is None or best[0]:
        return {}, best[2] if best else ["the answer was cut off"]
    return best[1], best[2]


def texts(plan: dict) -> dict[str, str]:
    """Everything that is written in a graphic, by its place."""
    out = {"title": plan.get("title", "")}
    for b in plan.get("blocks", []):
        if b.get("name"):
            out[b["id"]] = b["name"]
        out |= {x["id"]: x["text"] for x in b.get("parts", []) if x.get("text") and x["kind"] not in ("icons", "draw", "bars")}
    return out | {f"beat{i}": e["text"] for i, e in enumerate(plan.get("beats", [])) if e["act"] == "change" and e.get("text")}


def reword(plan: dict, new: dict[str, str], line: str) -> dict:
    """The same graphic with other words in it."""
    p = json.loads(json.dumps(plan))
    p["title"] = new.get("title", p.get("title", ""))
    for b in p["blocks"]:
        if b["id"] in new:
            b["name"] = new[b["id"]]
        for x in b["parts"]:
            x["text"] = new.get(x["id"], x.get("text", ""))
    for i, e in enumerate(p["beats"]):
        if f"beat{i}" in new:
            e["text"] = new[f"beat{i}"]
    return tidy(p, line, " ".join(new.values()))
