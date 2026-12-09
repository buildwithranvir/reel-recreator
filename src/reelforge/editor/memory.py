"""Changes written in plain words ("less zoom, bigger captions, no spins"), understood without any online service.

Each wish becomes a rule: something to do to the edit on screen, and, unless it was only meant for one shot or this reel, to
every edit from now on. Rules live in taste.json and can be taken back one by one.

effect: {tr, fx, text: {kind: times}, zoom, size, gain: times, spot: place, captions: False, effects: False, swap: {a: b},
         drop: word}. times 0 = never.
"""
from __future__ import annotations

import re

from rapidfuzz import fuzz, process

NEVER = {"no", "never", "stop", "dont", "remove", "hate", "without", "ban", "avoid", "delete", "cheap", "bad", "shit", "trash", "ugly",
         "worst", "kill", "off", "sucks", "terrible", "annoying"}
LESS = {"less", "fewer", "reduce", "lower", "decrease", "calm", "calmer", "softer", "slower", "subtle", "toomuch", "minimal", "tone"}
MORE = {"more", "add", "love", "use", "increase", "extra", "want", "need", "loved", "nice", "great", "sick", "notenough", "cool", "fire",
        "faster", "stronger"}

# what a word is about -> (part, kinds)
WHIPS = ("whipl", "whipr", "whipu", "whipd")
SUBJECT: list[tuple[set[str], tuple[str, tuple[str, ...]]]] = [
    ({"zoom", "zooms", "zooming", "zoomed"}, ("zoom", ())),
    ({"color", "colour", "colors", "colours", "grade", "grading", "colorgrade", "colourgrade"}, ("look", ())),
    ({"sfx", "whoosh", "whooshes", "sound", "sounds", "soundeffect", "soundeffects"}, ("sfx", ())),
    ({"ramp", "ramps", "slowmo", "slowmotion", "speedramp", "speedramps"}, ("ramp", ())),
    ({"beat", "beats", "bounce", "bounces", "pulse", "pulses", "punch", "punches", "punchin", "punchins", "bump", "bumps"}, ("pulse", ())),
    ({"spotlight", "spotlights", "spot"}, ("fx", ("spot",))),
    ({"depth", "3dzoom", "parallax", "push"}, ("fx", ("depth",))),
    ({"hand", "hands", "handswipe"}, ("tr", ("hand",))),
    ({"whip", "whips", "whipping", "swipe", "swipes", "slide", "slides", "pan"}, ("tr", WHIPS)),
    ({"spin", "spins", "spinning", "rotate", "rotation", "rotating"}, ("tr", ("spin",))),
    ({"burn", "burns", "orange", "leak", "leaks"}, ("tr", ("burn",))),
    ({"blink", "blinks"}, ("tr", ("blink",))),
    ({"reveal", "reveals", "circle"}, ("tr", ("mask",))),
    ({"flash", "flashes", "flashing"}, ("tr", ("flash",))),
    ({"transition", "transitions"}, ("tr", ("flash", *WHIPS, "zoomin", "zoomout", "spin", "burn", "blink", "mask"))),
    ({"chrome", "metal", "metallic", "shiny", "3d"}, ("text", ("chrome",))),
    ({"translucent", "transparent", "glass", "seethrough"}, ("text", ("glass",))),
    ({"caption", "captions", "text", "texts", "words", "lyrics", "subtitle", "subtitles", "font"}, ("captions", ())),
    ({"effect", "effects"}, ("effects", ())),
]
ME = {"me", "body", "myself", "person", "face", "mask", "masking", "silhouette"}
BIG = {"bigger": 1.2, "larger": 1.2, "big": 1.2, "huge": 1.4, "smaller": .82, "small": .82, "tiny": .7}
BRIGHT = {"brighter": 1.15, "bright": 1.15, "lighter": 1.12, "darker": .87, "dark": .87, "moody": .9}
TOO = {"dark": "brighter", "darker": "brighter", "bright": "darker", "brighter": "darker", "big": "smaller", "bigger": "smaller", "huge": "smaller",
       "small": "bigger", "smaller": "bigger", "tiny": "bigger"}
SPOT = {"bottom": 1, "lower": 1, "down": 1, "below": 1, "top": 2, "upper": 2, "up": 2, "centre": 0, "center": 0, "middle": 0, "left": 3, "right": 4}
SPOT_NAMES = ["in the centre", "at the bottom", "at the top", "on the left", "on the right", "bottom left", "bottom right"]
NAMES = {"spot": "spotlights on you", "depth": "3D pushes", "whip": "whips", "spin": "spins", "burn": "light burns", "blink": "blinks", "mask": "reveals", "hand": "hand swipes", "flash": "flashes",
         "chrome": "chrome words", "glass": "see-through words"}
_VOCAB = sorted({w for ws, _ in SUBJECT for w in ws} | NEVER | LESS | MORE | ME | set(BIG) | set(BRIGHT) | set(SPOT) |
                {"shot", "clip", "swap", "change", "replace", "another", "different", "only", "this", "reel", "just", "enough", "much", "many"})


def _tokens(s: str) -> list[str]:
    s = s.lower().replace("’", "'").replace("3d zoom", "3dzoom").replace("slow motion", "slowmotion").replace("slow-mo", "slowmo").replace("speed ramp", "speedramp").replace("sound effect", "soundeffect").replace("don't", "dont").replace("doesn't", "dont").replace("do not", "dont").replace("see-through", "seethrough")
    s = s.replace("see through", "seethrough").replace("too much", "toomuch").replace("too many", "toomuch").replace("not enough", "notenough")
    out = []
    for w in re.findall(r"[a-z0-9']+", s):
        if len(w) >= 4 and w not in _VOCAB:  # "tranistions", "zomming"
            hit = process.extractOne(w, _VOCAB, scorer=fuzz.ratio, score_cutoff=84)
            w = hit[0] if hit else w
        out.append(w)
    return out


def _times(tok: set[str]) -> float | None:
    """How a wish changes something: 0 never, .5 less, 1.6 more; None when it does not say."""
    if "notenough" in tok:
        return 1.6
    if tok & NEVER:
        return 0.0
    if tok & LESS:
        return .5
    if tok & MORE:
        return 1.6
    return None


def _word(x: float) -> str:
    return "No" if x == 0 else "Fewer" if x < 1 else "More"


def _one(clause: str, words: list[str]) -> dict | None:
    """One wish: {effect, say, shot, always} or None."""
    raw = clause.strip().strip(".!")
    tl = _tokens(raw)
    tok = set(tl)
    if not tok:
        return None
    low = raw.lower()
    shot = re.search(r"\b(?:shot|clip|scene)\s*#?\s*(\d+)", low)
    n = int(shot.group(1)) - 1 if shot else None
    always = n is None and not re.search(r"\b(only|just)\s+(this|here|for this)|\bin this (reel|edit|one)\b|\bthis time\b", low)
    out = dict(shot=n, always=always)

    # "change tryna to trying", remove the word "x"
    quoted = re.findall(r"[\"“'‘]([^\"”'’]+)[\"”'’]", raw)
    m = re.search(r"\b(?:change|replace|fix|correct|spell)\s+(?:the\s+)?(?:word\s+|caption\s+)?[\"“‘]?(.+?)[\"”’]?\s+(?:to|with|into|as)\s+[\"“‘]?(.+?)[\"”’]?$", raw, re.I)
    have = {w.lower().strip(".,!?") for w in words}
    if m and (len(quoted) >= 2 or m.group(1).lower().strip() in have):
        a, b = m.group(1).strip(), m.group(2).strip()
        return {**out, "always": True, "effect": {"swap": {a.lower(): b}}, "say": f"“{a}” is now “{b}”."}
    m = re.search(r"\b(?:remove|delete)\s+(?:the\s+)?(?:word|caption)\s+[\"“‘]?(.+?)[\"”’]?$", raw, re.I)
    if m and m.group(1).lower().strip() in have:
        return {**out, "always": False, "effect": {"drop": m.group(1).lower().strip()}, "say": f"Removed “{m.group(1).strip()}”."}

    if n is not None and tok & {"change", "swap", "replace", "another", "different", "bad", "remove", "dont", "hate", "shit"} \
            and not any(ws & (tok - {"cut"}) for ws, _ in SUBJECT):
        return {**out, "effect": {"next": True}, "say": f"Another clip for shot {n + 1}."}

    # sizes, places and light
    about_text = bool(tok & {"caption", "captions", "text", "texts", "words", "lyrics", "subtitle", "subtitles", "font"})
    flip = "toomuch" in tok or "too" in tok
    for w in tl:
        if about_text and w in BIG:
            w = TOO[w] if flip else w
            return {**out, "effect": {"size": BIG[w]}, "say": ("Bigger" if BIG[w] > 1 else "Smaller") + " captions."}
        if not about_text and w in BRIGHT:
            w = TOO.get(w, w) if flip else w
            return {**out, "effect": {"gain": BRIGHT[w]}, "say": "Brighter." if BRIGHT[w] > 1 else "Darker."}
    if about_text:
        place = next((SPOT[w] for w in tl if w in SPOT), None)
        if place is not None and not tok & NEVER:
            return {**out, "effect": {"spot": place}, "say": f"Captions {SPOT_NAMES[place]}."}

    x = _times(tok)
    if tok & {"flash", "flashes", "flashing"} and tok & ME or tok & {"silhouette", "masking"}:
        return None if x is None else {**out, "effect": {"fx": {"pflash": x, "light": x}}, "say": f"{_word(x)} flashes on you."}
    if about_text and x is not None and 0 < x < 1 and not tok & {"chrome", "glass", "translucent", "transparent", "seethrough", "metal", "shiny"}:
        return {**out, "effect": {"thin": .5}, "say": "Fewer captions: only the words that matter."}
    if tok & {"me", "myself"} and x is not None and not about_text and not tok & {"flash", "flashes", "effect", "effects", "light"}             and not any(ws & tok for ws, _ in SUBJECT):
        return {**out, "effect": {"me": x or .3}, "say": "More shots of you." if x > 1 else "Fewer shots of you."}
    if tok & {"face", "faces", "close", "closeup"} and "zoom" not in tok and x is not None and not about_text:
        return {**out, "effect": {"face": 0 if x < 1 else 1}, "say": "Fewer close-ups of your face." if x < 1 else "More of your face."}
    for ws, (part, kinds) in SUBJECT:
        if not ws & tok:
            continue
        if x is None:
            return None
        if part == "look":
            return {**out, "effect": {"look": x}, "say": "Your own colours, not the reel's." if x == 0 else "Less of the reel's colours." if x < 1 else "Closer to the reel's colours."}
        if part == "sfx":
            return {**out, "effect": {"sfx": x}, "say": "No sound effects." if x == 0 else "Quieter sound effects." if x < 1 else "Louder sound effects."}
        if part == "ramp":
            return {**out, "effect": {"ramp": x}, "say": "No speed ramps." if x == 0 else "Fewer speed ramps." if x < 1 else "More speed ramps."}
        if part == "pulse":
            return {**out, "effect": {"pulse": x}, "say": "No punches on the beat." if x == 0 else "Softer punches on the beat." if x < 1 else "Stronger punches on the beat."}
        if part == "zoom":
            return {**out, "effect": {"zoom": x}, "say": "No zooms." if x == 0 else "Calmer zooms." if x < 1 else "Stronger zooms."}
        if part == "captions":
            if x == 0:
                return {**out, "effect": {"captions": False}, "say": "No captions."}
            return {**out, "effect": {"captions": True}, "say": "Captions on."} if x > 1 else None
        if part == "effects":
            return {**out, "effect": {"fx": {"pflash": x, "light": x, "spot": x, "depth": x}}, "say": f"{_word(x)} effects on you."}
        name = "transitions" if len(kinds) > 4 else NAMES["whip" if kinds == WHIPS else kinds[0]]
        return {**out, "effect": {part: {k: x for k in kinds}}, "say": f"{_word(x)} {name}."}
    return None


def understand(text: str, words: list[str] = ()) -> tuple[list[dict], list[str]]:
    """(wishes, what was not understood). words: the captions of the edit on screen."""
    wishes, lost = [], []
    for part in re.split(r"[.;\n]+|,(?![^\"“]*[\"”])|\s+(?:and also|and then|also|but)\s+|\s+&\s+", text):
        if not part or not part.strip():
            continue
        got = _one(part, list(words))
        if got is None or re.search(r"\band\b", part):  # "less zoom and bigger captions" / "no spins and whips"
            bits = [b for b in re.split(r"\band\b", part) if b.strip()]
            each = [_one(b, list(words)) for b in bits]
            if len(bits) > 1 and not all(each):  # the second half may lean on the first: "no spins and whips"
                lead = re.match(r"\s*(?:please\s+|pls\s+)?([a-z' ]*?\b(?:no|less|more|fewer|never|stop|remove|add|dont|don't|hate|love|use)\b)", bits[0], re.I)
                each = [e or (_one(f"{lead.group(1)} {b}", list(words)) if lead else None) for e, b in zip(each, bits)]
            if len(bits) > 1 and any(each):
                wishes += [e for e in each if e]
                lost += [b.strip() for e, b in zip(each, bits) if not e]
                continue
        if got:
            wishes.append(got)
        elif re.search(r"[a-z]", part, re.I):
            lost.append(part.strip())
    return wishes, lost


def apply(E: dict, wish: dict) -> None:
    """Do a wish to the edit on screen."""
    from . import plan, remake

    e, n = wish["effect"], wish.get("shot")
    ids = [n] if n is not None and 0 <= n < len(E["shots"]) else [] if n is not None else range(len(E["shots"]))
    a0 = lambda i: E["shots"][i - 1]["end"] if i else 0  # noqa: E731
    for i in ids:
        s = E["shots"][i]
        if e.get("next") and s.get("options"):
            now = next((k for k, o in enumerate(s["options"]) if o["src"] == s["src"] and o["t"] == s["t"]), 0)
            remake.use(s, (now + 1) % len(s["options"]))
        if "look" in e and i == ids[0] if ids else False:
            E["look"] = round(min(1.0, E.get("look", .5) * e["look"]), 3) if e["look"] else 0.0
        if "sfx" in e and i == ids[0] if ids else False:
            E["sfx"] = round(min(1.6, E.get("sfx", .8) * e["sfx"]), 3) if e["sfx"] else 0.0
        if "ramp" in e and not e["ramp"]:
            s.pop("ramp", None)
        if "pulse" in e:
            s["pulse"] = s.get("pulse", []) if e["pulse"] else []
            E["punch"] = round(min(.06, .03 * (e["pulse"] or 1)), 4)
        if "zoom" in e:
            if s.get("curve"):
                s["curve"] = [round(v * e["zoom"], 5) for v in s["curve"]]
            elif s.get("zoom"):
                s["zoom"] = [s["zoom"][0], round(s["zoom"][1] * e["zoom"], 4)]
            if e["zoom"] < 1 and s.get("tr") in ("zoomin", "zoomout"):
                s["tr"] = "flash"
        if "gain" in e:
            s["gain"] = round(min(2.0, max(.5, s.get("gain", 1.0) * e["gain"])), 3)
        for kind, x in e.get("tr", {}).items():
            if x == 0 and s.get("tr") == kind:
                s.pop("tr")
            elif x < 1 and s.get("tr") == kind and i % 2:
                s.pop("tr")
        up = [k for k, x in e.get("tr", {}).items() if x > 1 and k != "hand"]
        if up and i and not s.get("tr") and s["end"] - a0(i) >= 5:
            s["tr"] = up[i % len(up)]
        for kind, x in e.get("fx", {}).items():
            if x < 1 and s.get("fx") and s["fx"][0][0] == kind and (x == 0 or i % 2):
                s["fx"] = []
        more = [k for k, x in e.get("fx", {}).items() if x > 1]
        if more and not s.get("fx") and s["end"] - a0(i) >= 10 and (i % 2 or n is not None):
            s["fx"] = [["pflash", a0(i) + 2, min(a0(i) + 2 + plan.FX_FRAMES["pflash"], s["end"])]]
        if e.get("me", 1) > 1 and s.get("options") and not s.get("chosen") and s.get("f", {}).get("you", 0) >= 0:
            k = next((k for k, o in enumerate(s["options"]) if o.get("f", {}).get("you", 0) < 0), None)  # an option with you in it
            if k is not None:
                remake.use(s, k)
        if e.get("face") == 0 and s.get("options"):
            s["crop"] = list(s["crop"])
    if not ids and n is not None:
        return
    keep, mend = [], []
    for d in E["words"]:
        if n is not None and not (a0(n) <= d["a"] < E["shots"][n]["end"]):
            keep.append(d)
            continue
        t = d["t"].lower().strip(".,!?")
        if e.get("captions") is False or e.get("drop") == t or e.get("thin", 1) < 1 and t in plan.STOP and not d.get("behind"):
            continue
        if t in e.get("swap", {}):
            d["t"] = e["swap"][t]
            mend.append(d)
        for kind, x in e.get("text", {}).items():
            if x < 1 and d.get("style") == kind:
                d["style"] = "pro" if kind == "glass" else "glass"
            elif x > 1 and kind == "glass" and d.get("style") == "pro":
                d["style"] = "glass"
        keep.append(d)
    E["words"] = keep
    if "spot" in e or "size" in e or mend:  # whole lines, never single words: they would land on each other
        for g in plan.lines(keep):
            if n is not None and not any(a0(n) <= d["a"] < E["shots"][n]["end"] for d in g):
                continue
            if "spot" in e or "size" in e or any(d is q for d in g for q in mend):
                plan.move(g, E, e.get("spot"), e.get("size", 1.0))
