"""The start screen and the end screen of a video, each only when it was ticked.

Nobody talks in them, so there is no sentence to draw. The AI writes one: what this video promises, or what a subscriber gets. That line then goes the same
way as every spoken one: ideas, plan, test pictures, correction. So no two videos open or close alike. Their times lie before 0 and after the last word,
which keeps every other time in the video as it is.
"""
from __future__ import annotations

import re

import numpy as np

from . import doing
from .direct import Moment
from .listen import Said

LONG = {"start": 4.4, "end": 7.0}
REST = {"start": 1.5, "end": 2.3}  # the finished picture stands this long

WRITE = {
    "start": """You write the opening line of a YouTube video, shown as an animation before the speaker begins. From the script, give the ONE thing the viewer gets or finds out, as a promise or a question that makes people stay.
"line": 6 to 10 simple words, in English or in the speaker's own mix with Hindi in English letters. Only what the script really says. No greeting, no "in this video", no channel name, no emoji.""",
    "end": """You write the closing line of a YouTube video, shown as an animation after the speaker's last word. It asks the viewer to subscribe and says what more they get, fitting THIS video's topic.
"line": 8 to 13 simple words, in English. The first word is "Subscribe". The rest names the kind of videos that come, taken from the script's topic. No promise of dates or numbers, no emoji, no "thanks for watching".""",
}

DESIGN = {
    "start": """

THIS ONE IS THE START SCREEN of the video, alone in the whole picture. Nobody speaks: the words come by themselves, one after the other, and the title carries the promise. Make it an opening people remember: ONE huge hero that belongs to the topic, a "space" behind it, and a big change in the middle (the hero turns into something else, bursts, lights up, shocks the picture). The title is drawn enormous, so 3 to 5 words, the strongest of the line. At most 4 words besides the title. No list, no window, no chat, no explanation. Something happens from the first word to the LAST one: the strongest change comes near the end, never a finished picture that only stands there.""",
    "end": """

THIS ONE IS THE END SCREEN of the video, alone in the whole picture. Nobody speaks: the words come by themselves. It has one job: the viewer subscribes. There is a part of the kind "button" with the text "Subscribe" and the icon bell, large, and on a later word the act "press" on it: a hand clicks it. After the press something celebrates it (shock, burst, change, grow, good). Around it one hero that belongs to THIS video's topic, moving, and what more the viewer gets. If the line has a channel name, it stands there clearly. Three blocks at the most: the hero; the button with the channel name directly below it (a part of the kind "text"); nothing that says the same twice. Never write what a thing is ("call to action", "handle", "button"). At most 10 words besides the title. The last picture still shows the button.""",
}


def write(b, which: str, story: str, script: str, brand: dict) -> str:
    """The line of the screen. What the user wrote as their own ending is taken as it is."""
    own = " ".join((brand.get("ending") or "").split()) if which == "end" else ""
    who = " ".join((brand.get("handle") or brand.get("name") or "").split()) if which == "end" else ""
    line = own
    if not line:
        doing.say(f"Writing the line for the {which} screen")
        form = {"type": "object", "additionalProperties": False, "required": ["line"], "properties": {"line": {"type": "string", "maxLength": 110}}}
        try:
            line = b.ask(WRITE[which], f"ABOUT: {story}\n\nSCRIPT\n{script[:5000]}", schema=form, heat=0.6, most=120)["line"]
        except ValueError:
            line = ""
        line = " ".join(re.sub(r"[^\w\s'?!.,%$€₹&+-]", " ", line).split())
        if not line:
            line = "Subscribe for more videos like this one" if which == "end" else " ".join(story.split()[:9])
    if which == "end" and "subscribe" not in line.lower():
        line = f"Subscribe. {line}"
    if who and who.lower() not in line.lower():
        line = f"{line.rstrip('.')} . {who}".replace(" .", ".")
    doing.result(line)
    return line


def moment(which: str, line: str, total: float) -> Moment:
    """The line with a time for each word, as if somebody read it: that is what the animation goes by."""
    T, long = line.split(), LONG[which]
    a = -long if which == "start" else total
    step = min(1.3, (long - REST[which] - 0.35) / max(1, len(T) - 1))
    return Moment(round(a, 3), round(a + long, 3), line, [Said(t, round(a + 0.35 + i * step, 3), round(a + 0.35 + (i + 0.8) * step, 3), 1.0, f"{which}/{i}" if i else which) for i, t in enumerate(T)])


def opening(p: dict, line: str) -> list[str]:
    """A start screen is a title and one huge thing, and it moves until its end."""
    out, T = [], [re.sub(r"[^\w']", "", w).lower() for w in line.split()]
    n = len(p["title"].replace("*", "").split())
    if not 2 <= n <= 6:
        out.append("the title must have 3 to 5 words: it is drawn enormous")
    if len(p["blocks"]) > 2 or sum(len(b["parts"]) for b in p["blocks"]) > 2 or any(x["kind"] in ("row", "input", "msg", "page") for b in p["blocks"] for x in b["parts"]):
        out.append("a start screen is no list and no window: only the title, one huge thing and at most one small part")
    late = set(T[-max(2, len(T) // 3):])
    if late and not any(re.sub(r"[^\w']", "", e["word"]).lower() in late and e["act"] in ("fill", "change", "burst", "shock", "good", "grow", "copies", "drop", "send") for e in p["beats"]):
        out.append(f'nothing happens at the end: the strongest beat (burst, change, shock, copies) belongs on one of the last words: {", ".join(sorted(late))}')
    return out


def settle(p: dict, which: str) -> dict:
    """What needs no asking: on a screen nothing carries a small label, and the channel name is large plain text."""
    if which:
        flat = lambda s: set(re.findall(r"[\w@']+", s.lower()))
        title = flat(p["title"])
        twice = {b["id"] for b in p["blocks"] if b["parts"] and all(x["kind"] in ("text", "huge") and flat(x.get("text", "")) and flat(x["text"]) <= title for x in b["parts"])}
        if twice and len(twice) < len(p["blocks"]):  # what only says the title again
            p["blocks"] = [b for b in p["blocks"] if b["id"] not in twice]
            p["beats"] = [e for e in p["beats"] if e["on"][0] not in twice and (e.get("to") or "-")[0] not in twice]
        p["links"] = []
        for b in p["blocks"]:
            if any(x["kind"] == "button" for x in b["parts"]):
                b["look"] = "bare"  # a box around it would stand half empty
            if b["look"] != "window":
                b["name"] = ""
                b.pop("icon", None)
            for x in b["parts"]:
                if re.fullmatch(r"@[\w.]+", x.get("text", "").strip()) and x["kind"] != "text":
                    x["kind"] = "text"
                    x.pop("icon", None)
                    if len(b["parts"]) == 1:
                        b["look"] = "bare"
    return p


def faults(p: dict, which: str, line: str = "") -> list[str]:
    """What this screen cannot do without."""
    if which == "start":
        return opening(p, line)
    if which != "end":
        return []
    buttons = {x["id"] for b in p["blocks"] for x in b["parts"] if x["kind"] == "button" and "subscribe" in x["text"].lower()}
    said = [x["text"].strip().lower() for b in p["blocks"] for x in b["parts"] if x.get("text")]
    who = re.search(r"@[\w.]+", line)
    extra = []
    if len(p["blocks"]) > 3:
        extra.append("too many blocks for an end screen: one hero, and the button with the channel name below it")
    if any(x["kind"] == "text" and x["text"].lower().startswith("subscribe") for b in p["blocks"] for x in b["parts"]):
        extra.append("the button says Subscribe already: take out the other text that says it again")
    if any(re.search(r"\b(call to action|cta|handle|channel name|subscribe button)\b", t) for t in [*said, p["title"].lower()]):
        extra.append("it says what a thing is instead of showing it (call to action, handle): take that out")
    if who and not any(who[0].lower() in t for t in said):
        extra.append(f'the channel name {who[0]} is missing: a part of the kind "text" directly below the button')
    out = extra if buttons else [*extra, 'there is no part of the kind "button" with the text "Subscribe"']
    if buttons and not any(e["act"] == "press" and e["on"] in buttons for e in p["beats"]):
        out.append(f'nobody presses the Subscribe button: one beat with the act "press" on "{sorted(buttons)[0]}"')
    if any(e["act"] in ("drop", "hide", "move_into", "burst", "bad", "strike", "change") and e["on"] in buttons | {i[0] for i in buttons} for e in p["beats"]):
        out.append("the Subscribe button must stay whole and readable until the end: nothing may drop, hide, burst, cross out or change it or its block")
    return out


def tune(seconds: float, sr: int, which: str, hits: list[float] = (), seed: int = 0) -> np.ndarray:
    """A few soft notes under a screen, made here, so that it belongs to nobody else: a warm chord that opens, and one bell on each thing that happens."""
    n, t = round(seconds * sr), np.arange(round(seconds * sr)) / sr
    root = 220.0 * 2 ** (((seed * 5) % 7 - 3) / 12)
    chord = [0, 7, 12, 16, 19] if which == "end" else [0, 7, 12, 14, 19]
    out = np.zeros(n, np.float64)
    for k, s in enumerate(chord):
        f = root / 2 * 2 ** (s / 12)
        for off in (-0.6, 0.6):  # two strings a hair apart sound warm
            out += np.sin(2 * np.pi * (f + off) * t + k) * 0.05 + np.sin(4 * np.pi * (f + off) * t) * 0.012
    out *= np.clip(t / (0.9 if which == "end" else 1.6), 0, 1) ** 1.5
    for i, h in enumerate(hits):
        x = t - h
        f = root * 2 ** ([12, 16, 19, 24, 19, 28][i % 6] / 12)
        out += np.where(x > 0, np.exp(-np.maximum(x, 0) * 3.2) * (np.sin(2 * np.pi * f * x) + 0.3 * np.sin(2 * np.pi * 2.01 * f * x)) * np.clip(x / 0.004, 0, 1), 0) * 0.11
    out *= np.clip((seconds - t) / (1.4 if which == "end" else 0.5), 0, 1)
    return (out * 0.42).astype(np.float32)


def hits(g: dict) -> list[float]:
    """When something happens in a finished graphic, in seconds from its beginning."""
    out: list[float] = []
    when: dict[str, float] = {}
    for w, t in g["words"]:
        when.setdefault(re.sub(r"[^\w']", "", w).lower(), t)
    for t in sorted(when[k] for e in g["plan"].get("beats", []) if (k := re.sub(r"[^\w']", "", e["word"]).lower()) in when):
        if not out or t - out[-1] > 0.3:
            out.append(t)
    return out
