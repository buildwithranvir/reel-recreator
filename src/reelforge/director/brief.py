"""The director: a second AI on this computer that thinks each graphic through before the first one builds it.

Gemma had to do everything at once: understand the sentence, think of a picture, place it, time it, and write it in the engine's language.
Now one model reads the whole script and says for every moment what it means, what has to be seen, what the largest thing is, and what happens on which
word. Gemma keeps to what was found and builds that picture next to ideas of its own; the best one wins. (Building only the orders was tried: the
graphics became crowded and harder to read.) Only one of them fits on the graphics card, so the director finishes the whole video first and then makes room.
"""
from __future__ import annotations

import logging
import re

from . import doing

log = logging.getLogger(__name__)
MODEL = "qwen3.5:9b"

DIRECT = """You are the director of a YouTube channel about AI. A designer builds the graphics, you tell the designer what to build. You get the whole script of a video and ONE moment of it. The speaker mixes English with Hindi in English letters: understand the Hindi first.

"means": what the speaker says in this moment, in one plain English sentence. Not more than is said, nothing from other sentences.
"must": the things the speaker really names here, all that the sentence needs (who or what does it, what it is done to, what comes out), in the order they are spoken, each as a label of 1 to 3 simple English words, with the spoken word on which it appears. No thing that is not named. Never a brand, subject, file or number that is not spoken in this moment.
"title": the message in 2 to 5 words, true to what is said.
"one": the picture of this meaning for the designer to build:
  hero: the ONE thing that is far larger than all others: one of the things in "must", or the thing the sentence is about. 1 to 4 words.
  made: how the hero is made. swarm (a thousand points of light form an icon and can turn into another icon) · core (a living ball of light: an AI, a brain, energy) · layers (glass plates above each other: parts of a system) · field (a plain of hundreds of points: many people, words, sums) · coins (a tower of coins: money) · globe (the whole world, the internet) · huge (one to three spoken words) · number (a figure that was spoken) · cards (windows, chats, phones, documents with real contents) · bars (two or more things compared) · draw (a simple line drawing)
  icon: the icon that shows the hero best.
  happens: 2 to 4 changes in the order of the words. word: the spoken word it happens on. thing: the hero or a thing of "must". does: what it does. to: only for "turns into" (the new word or thing), "flies into" and "sends something to" (which thing); otherwise empty.
Think of the sentence as a tiny story without sound: how it is before, what changes, how it is after. The change must SHOW the meaning. Examples: "my Wi-Fi is off" = the Wi-Fi is crossed out while the AI beside it lights up. "It turns my notes into a quiz" = the notes fly into the AI, then the AI sends something to the quiz. "You pay every month" = the coins multiply, the wallet empties.
Rules: What wins or is good must look like it wins. A thing on the speaker's own computer is never a cloud. Do not use the same "made" that the graphics before this one used. Beside the speaker there is only room for the hero and one small thing."""

MADE = ["swarm", "core", "layers", "field", "coins", "globe", "huge", "number", "cards", "bars", "draw"]
DOES = {"appears": "show", "lights up": "focus", "sends something to": "send", "flies into": "move_into", "falls out": "drop", "fills up": "fill", "empties": "empty", "turns into": "change",
        "gets a tick": "good", "gets a cross": "bad", "is crossed out": "strike", "multiplies": "copies", "bursts into light": "burst", "shocks the whole picture": "shock", "grows": "grow", "shrinks": "shrink", "is clicked": "press"}


def _form(line: str, small: bool) -> dict:
    from . import invent
    heard = list(dict.fromkeys(w for w in (re.sub(r"[^\w']", "", w).lower() for w in line.split()) if w))
    obj = lambda p: {"type": "object", "additionalProperties": False, "required": list(p), "properties": p}
    text = lambda n: {"type": "string", "maxLength": n}
    happens = obj({"word": {"enum": heard}, "thing": text(28), "does": {"enum": list(DOES)}, "to": text(28)})
    picture = obj({"hero": text(40), "made": {"enum": MADE}, "icon": {"enum": invent.icons()}, "happens": {"type": "array", "minItems": 2, "maxItems": 3 if small else 4, "items": happens}})
    return obj({"means": text(220), "must": {"type": "array", "minItems": 1 if small or len(heard) < 7 else 2, "maxItems": 2 if small else 4, "items": obj({"thing": text(28), "word": {"enum": heard}})}, "title": text(40), "one": picture})


def direct(b, line: str, script: str, place: str = "full", before: list[dict] = (), screen: str = "") -> dict:
    """What the designer has to build for this moment, or nothing when the answer is of no use."""
    t = f'THE SCRIPT\n{script[:3500]}\n\nTHE MOMENT, word for word: "{line}"\nWHERE: {"the whole picture" if place == "full" else "a narrow upright pane beside the speaker"}\n'
    if screen:  # nobody speaks in it
        t += f"THIS IS THE {screen.upper()} SCREEN of the video. Nobody speaks, the words appear by themselves. " + ("It opens the video: one huge, surprising picture of what the video is about." if screen == "start" else
             "It asks the viewer to subscribe; the designer adds the Subscribe button. You choose the huge moving hero around it: something from this video's topic.") + "\n"
    if before:
        t += "THE GRAPHICS BEFORE THIS ONE: " + "; ".join(f'"{q["title"]}" ({q["one"]["made"]})' for q in before[-3:]) + "\n"
    try:
        q = b.ask(DIRECT, t, schema=_form(line, place != "full"), heat=0.6, most=600, think=False)
    except ValueError:  # cut off in the middle
        return {}
    return q


def facts(q: dict) -> str:
    """What the designer has to keep to, whatever picture it thinks up: this is what keeps invented quizzes and subjects out."""
    return "\nNAMED IN THIS SENTENCE: " + ", ".join(f'{m["thing"]} (on "{m["word"]}")' for m in q["must"]) + ". Nothing else was named: no subject, question, file or tool of your own."


def idea(q: dict) -> str:
    """The director's picture, as an order for the designer."""
    said = lambda h: f'on "{h["word"]}" {h["thing"]} {h["does"]}' + (f' {h["to"]}' if h["to"] and h["does"] in ("sends something to", "flies into", "turns into") else "") + f' (act {DOES[h["does"]]})'
    p = q["one"]
    return (f'THE DIRECTOR SUGGESTS. Hero, far the largest and the only thing made like this: {p["hero"]}, made as {p["made"]}' + (f' (icon {p["icon"]})' if p["made"] in ("swarm", "cards", "core") else "") + ". Besides it at most two small things. What happens: "
            + "; ".join(map(said, p["happens"])) + ".")


def video(b, moments: list[dict], script: str) -> dict[str, dict]:
    """The whole video in one go: {moment: its orders}. moments: id, text, place."""
    out: dict[str, dict] = {}
    done: list[dict] = []
    for i, m in enumerate(moments):
        doing.say(f"The director thinks through graphic {i + 1} of {len(moments)}", m["text"][:120])
        q = direct(b, m["text"], script, m["place"], done, m.get("screen", ""))
        if q:
            out[m["id"]] = q
            done.append(q)
            doing.result(q["means"])
    return out
