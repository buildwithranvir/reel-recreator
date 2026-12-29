"""What the user asks for in their own words, done to the edit.

The local AI reads the request together with what is in the edit and answers with instructions; they are checked and carried out here.
Without the AI the word rules in memory.py do it. A request that comes while the edit is being made waits and is done right after.

Requests are kept in asks.json: [{id, text, state: waiting | done | failed, answer}].
"""
from __future__ import annotations

import copy
import json
import logging
import re
import threading
import time
from dataclasses import replace
from pathlib import Path

from . import memory, pictures, plain

log = logging.getLogger(__name__)
_lock = threading.RLock()
WAYS = {"flash": "flash", "whip": "whipl", "zoom": "zoomin", "spin": "spin", "blink": "blink", "burn": "burn", "reveal": "mask"}
PLACES = {"top": .16, "upper": .30, "middle": .5, "lower": .68, "bottom": .82}
DO = ["copy_text", "add_text", "change_text", "remove_text", "move_text", "text_size", "text_colour", "text_time", "captions_off", "captions_on", "caption_size", "caption_place", "fix_caption", "remove_caption",
      "other_clip", "use_my_clip", "use_reel_clip", "remove_shot", "cut_out", "brightness", "speed", "zoom", "transitions", "effects", "colours", "my_voice", "reel_sound", "voice_volume", "music_volume", "clip_volume", "all_volume", "sound_effects", "undo", "cannot"]
UNDERSTAND = """You are the assistant of a video editor. The user says in their own words, in English or Hindi or both, what should change in their video. You turn it into instructions. Do what they mean and only what they ask for. Every single thing they ask for is an instruction of its own: "write coffee at number 3 AND make the list smaller" are two. Count the wishes before you answer and never drop one.
Words on the video are of two kinds. TEXTS stand on the screen (a headline, a list). CAPTIONS follow the voice word by word. "I don't want captions, just the text on screen" means captions_off and nothing else: the texts stay.
Pictures that stand on the screen (a logo, a photo, an arrow) are in the same list, marked PICTURE: remove_text, move_text, text_size and text_time work for them too, always with their number.
Every instruction has: do, number (which text or shot it is about; 0 = all of them), line (which line of the text; 0 = the whole text), text, to, place, how (off, much less, less, more, much more), start and end (seconds; 0 and 0 = the whole video).
do:
  copy_text: the text that stands on the reel (the original) is taken over, whatever it says: "copy the text of the reel", "add the text that is in the reel", "see what is written there and put it in mine", "reel wala text daalo". You need not know the words.
  add_text: new WORDS on the screen, which the user gives you letter by letter. "text" is exactly what they say, "place" where, start and end when they are seen. Pictures, stickers and animations are not words.
  change_text: text "number" now says "to" (with line breaks as \\n). When only one line of a list changes: "line" is that line and "to" its new words.  remove_text (with "line": only that line).  move_text: to "place".
  text_size: "how" (more = bigger).  text_colour: "to" is a hex code such as #ffd400.  text_time: text "number" is seen from start to end.
  captions_off, captions_on.  caption_size: "how".  caption_place: "place".  fix_caption: the word "text" in the CAPTIONS is written "to"; for the TEXTS take change_text.  remove_caption: the word "text" goes.
  other_clip: another clip or another moment of the user's clips in shot "number".  use_my_clip: shot "number" shows the user.  use_reel_clip: shot "number" shows the clip that the reel itself has there.
  remove_shot: shot "number" goes, the video gets shorter.  cut_out: everything from start to end goes.
  brightness: "how" (more = brighter), "number" the shot.  speed: how fast shot "number" plays (less = slower, slow motion = much less).
  zoom, transitions, effects (flashes and light on the person), colours (how much the picture is coloured like the reel; off = as it was filmed), sound_effects (whooshes): "how". For transitions "to" is one of flash, whip, zoom, spin, blink, burn, reveal when they name one.
  my_voice: the user's own voice is heard.  reel_sound: the reel's sound is heard.  voice_volume, music_volume, clip_volume (the clips from the reel), all_volume: "how" (off = silent, less = quieter, more = louder).
  undo: the last change is taken back.
  cannot: it is really none of these (a picture, an animation, new footage, ...); "text" says in a few words what they want.""" + "\n" + pictures.RULE
HOW = {"off": 0, "much less": 1, "less": 2, "more": 3, "much more": 4}
STEPS = {"text_size": (.5, .65, .82, 1.22, 1.6), "caption_size": (.5, .65, .82, 1.22, 1.6), "brightness": (.6, .72, .87, 1.15, 1.35), "speed": (.25, .4, .6, 1.5, 2.0), "volume": (0, .35, .6, 1.5, 2.2)}


# ---- the list of requests ----------------------------------------------------------------------------------------------
def asks(root: Path) -> list[dict]:
    with _lock:
        try:
            return json.loads((root / "asks.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return []


def _keep(root: Path, L: list[dict]) -> None:
    t = root / "asks.json.tmp"
    t.write_text(json.dumps(L[-20:], ensure_ascii=False), encoding="utf-8")
    t.replace(root / "asks.json")


def ask(root: Path, text: str) -> None:
    with _lock:
        _keep(root, [*asks(root), {"id": f"{time.time_ns()}", "text": " ".join(text.split())[:600], "state": "waiting", "answer": ""}])


def waiting(root: Path) -> bool:
    return any(q["state"] == "waiting" for q in asks(root))


def answer(root: Path, rid: str, state: str, text: str) -> None:
    with _lock:
        L = asks(root)
        for q in L:
            if q["id"] == rid:
                q.update(state=state, answer=text)
        _keep(root, L)


# ---- understanding -----------------------------------------------------------------------------------------------------
def seen(E: dict) -> str:
    fps = E["fps"]
    out = ["TEXTS on the screen"]
    out += [f"{i + 1}. " + pictures.listed(d) + ("" if d.get("b") is None else f" ({d['a']:.1f} to {d['b']:.1f} s)") for i, d in enumerate(E.get("texts", []))] or ["none"]
    out += ["", "SHOTS"]
    for i, s in enumerate(E["shots"]):
        out.append(f"{i + 1}. {plain.begin(E, i) / fps:.1f} to {s['end'] / fps:.1f} s, {'a clip from the reel' if s.get('reel') else 'the user'}")
    caps = " ".join(w["t"] for w in E["words"])
    out += ["", f"CAPTIONS: {caps[:1200] or 'off'}", f"SOUND: {'the voice of the user' if E.get('voice') else 'the sound of the reel'}", f"LENGTH: {E['shots'][-1]['end'] / fps:.1f} s"]
    return "\n".join(out)


def understand(b, text: str, E: dict) -> list[dict]:
    """The request as instructions, from the local AI."""
    most = max(len(E["shots"]), len(E.get("texts", [])), 1)
    piece = {"type": "string", "maxLength": 300}
    num = {"type": "number", "minimum": 0, "maximum": 36000}
    form = {"type": "object", "additionalProperties": False, "required": ["instructions"], "properties": {"instructions": {"type": "array", "minItems": 1, "maxItems": 10, "items": {
        "type": "object", "additionalProperties": False, "required": ["do", "number", "line", "text", "to", "place", "how", "start", "end"],
        "properties": {"do": {"enum": DO}, "number": {"type": "integer", "minimum": 0, "maximum": most}, "line": {"type": "integer", "minimum": 0, "maximum": 20}, "text": piece, "to": piece, "place": {"enum": ["", *PLACES, "left", "right"]},
                       "how": {"enum": ["", *HOW]}, "start": num, "end": num}}}}}
    return b.ask(UNDERSTAND, f"{seen(E)}\n\nTHE USER SAYS: {text}", schema=form, heat=.1, most=900)["instructions"]


def by_rule(text: str, E: dict) -> tuple[list[dict], list[tuple[dict, str]], list[str]]:
    """(instructions, wishes for memory.py with their words, what was not understood), without the AI."""
    low, ops = text.lower(), []
    q = re.findall(r"[\"“]([^\"”]+)[\"”]", text)
    about = re.search(r"\b(text|title|headline|heading)\b", low)
    if re.search(r"\b(no|remove|without|hate|off|dont|don't|do not|stop)\b[^.,;]{0,30}\b(captions?|subtitles?)\b", low):
        ops.append({"do": "captions_off"})
        text = re.sub(r"(?i)[^.,;]*\b(captions?|subtitles?)\b[^.,;]*[.,;]?", " ", text)
        text = re.sub(r"(?i)\b(just|only)\b[^.,;]*\btext\b[^.,;]*", " ", text)
    elif q and about and re.search(r"\b(add|put|write|show)\b", low):
        ops.append({"do": "add_text", "text": q[0], "place": next((p for p in PLACES if p in low), "top")})
        text = ""
    elif len(q) >= 2 and about:
        n = next((i for i, d in enumerate(E.get("texts", [])) if q[0].lower() in d["t"].lower()), None)
        if n is not None:
            t = E["texts"][n]["t"]
            k = t.lower().index(q[0].lower())
            ops.append({"do": "change_text", "number": n + 1, "to": t[:k] + q[1] + t[k + len(q[0]):]})
            text = ""
    elif re.search(r"\bundo\b", low):
        ops, text = [{"do": "undo"}], ""
    if not text.strip():
        return ops, [], []
    wishes, lost = memory.understand(text, [w["t"] for w in E["words"]])
    return ops, [(w, w["say"]) for w in wishes], lost


# ---- doing -------------------------------------------------------------------------------------------------------------
class Cannot(Exception):
    pass


def style_of(E: dict) -> dict:
    """How a new text looks: like the one that is there, else clean white with a dark edge."""
    if have := [d for d in E.get("texts", []) if not d.get("img")]:
        d = max(have, key=lambda d: d["size"] * (d.get("b") is None) + .001)
        return {k: copy.deepcopy(d[k]) for k in ("size", "track", "font", "fill", "outline", "ow", "box")} | {"gap": d["size"] * 1.18}
    from .base import FONTS

    return {"size": .06, "gap": .072, "track": 0.0, "font": str(FONTS / "InterTight-700.ttf"), "fill": [1, 1, 1], "outline": [.04, .04, .05], "ow": .06, "box": None}


def wrapped(t: str, d: dict, W: int = 1080) -> str:
    """A long line in several, so that it stays large."""
    from . import overlay

    out = []
    for line in t.replace("\\n", "\n").split("\n"):
        now = ""
        for w in line.split():
            if now and overlay.wide(f"{now} {w}", d, d["size"] * W) > .88 * W:
                out.append(now)
                now = w
            else:
                now = f"{now} {w}".strip()
        out.append(now)
    return "\n".join(out).strip()


def put(d: dict, place: str) -> None:
    """Moves a text to a place of the picture."""
    if d.get("img"):
        half = d["size"] / 2
        if place in ("left", "right"):
            d["x"] = round(.05 + half if place == "left" else .95 - half, 4)
        elif place in PLACES:
            d["y"] = PLACES[place]
        return
    if place in ("left", "right"):
        d.update(al="l" if place == "left" else "r", x=.07 if place == "left" else .93)
    elif place in PLACES:
        n = d["t"].count("\n")
        high = d["gap"] * n * 9 / 16
        d.update(y=round(min(.93 - high, max(.08, PLACES[place] - high / 2 + d["size"] * .2)), 4))
        if d["al"] == "c" and abs(d["x"] - .5) > .02:
            d["x"] = .5


def amount(q: dict) -> float:
    """How much of it there shall be: times what there is now."""
    k = HOW.get(str(q.get("how") or ""), 3)
    return STEPS.get("volume" if q["do"].endswith("_volume") else q["do"], (0, .25, .5, 1.6, 2.2))[k]


def in_order(ops: list[dict], kinds: tuple = ("remove_text", "remove_shot", "cut_out")) -> list[dict]:
    """All numbers and seconds are those of the video as the user sees it now. So what takes something away comes last, and from the back to the front."""
    num = lambda q, k: float(q.get(k) or 0)  # noqa: E731
    away = {"remove_text": lambda q: (1, -num(q, "number"), -num(q, "line")), "remove_shot": lambda q: (2, -num(q, "number"), 0), "cut_out": lambda q: (3, -num(q, "start"), 0)}
    away = {k: away[k] for k in kinds}
    once = [q for i, q in enumerate(ops) if q["do"] not in away or q not in ops[:i]]
    return sorted(once, key=lambda q: away[q["do"]](q) if q["do"] in away else (0, 0, 0))


TALKS_OF_IT = re.compile(r"\b(text|words?|line|title|headline|likha|likha hua)\b.*\b(reel|original|video|clip)\b|\b(reel|original)\b.*\b(text|words|title|headline|likha)\b", re.I)


def meant(ops: list[dict], asked: str) -> list[dict]:
    """"The text that is in the reel" is no text to be written: whoever says so wants the one that stands there."""
    out = []
    for q in ops:
        new = str(q.get("text" if q["do"] == "add_text" else "to") or "")
        if q["do"] in ("add_text", "change_text") and TALKS_OF_IT.search(new) and not re.search(r"[\"“”]", asked):
            q = {**q, "do": "copy_text"}
        if q["do"] != "copy_text" or not any(o["do"] == "copy_text" for o in out):
            out.append(q)
    return out


def taken(E: dict, R: list[dict]) -> None:
    """The texts of the reel, in their place. What the user wrote stays, unless it stands where they stand."""
    long = E["shots"][-1]["end"] / E["fps"]
    R = [{**copy.deepcopy(d), "b": None if d.get("b") is None else min(d["b"], round(long, 3))} for d in R if d["a"] < long - .2]
    ids = {d["id"] for d in R}
    low = lambda d: d["y"] + d["gap"] * d["t"].count("\n") * 9 / 16  # noqa: E731
    E["texts"] = R + [d for d in E.get("texts", []) if d["id"] not in ids and (d.get("img") or not any(d["y"] < low(r) + .05 and low(d) > r["y"] - .05 for r in R))]


def do(E: dict, q: dict, again: dict) -> str:
    """One instruction on the edit; again collects what needs a new edit: {captions, sound, clip: {shot: whose}}. Returns what was done, in words."""
    k, n = q["do"], int(q.get("number") or 0)
    T, S, fps = E.setdefault("texts", []), E["shots"], E["fps"]
    text, to, place = str(q.get("text") or "").strip(), str(q.get("to") or "").strip(), str(q.get("place") or "")
    by, line = amount(q), int(q.get("line") or 0)
    a, b = float(q.get("start") or 0), float(q.get("end") or 0)
    long = S[-1]["end"] / fps
    some = lambda L: L if n == 0 else [L[n - 1]] if 0 < n <= len(L) else []  # noqa: E731
    short = lambda t: "“" + (t if len(t) < 48 else t[:45].rstrip() + "...").replace("\n", " ") + "”"  # noqa: E731
    if k in ("change_text", "remove_text", "move_text", "text_size", "text_colour", "text_time"):
        some = lambda L: [d for d in L if not d.get("img")] if n == 0 else [L[n - 1]] if 0 < n <= len(L) else []  # noqa: E731
        if not some(T):
            raise Cannot("There is no such text on the video")
        if some(T)[0].get("img") and k in ("change_text", "text_colour"):
            raise Cannot("This is a picture. It can be moved, made larger or smaller, and taken away")
    if k == "copy_text":
        R = [d for d in again["reel"]() if not d.get("img")] if again.get("reel") else []
        if not R:
            raise Cannot("I found no text on the reel. Write the words in quotation marks and I put them on")
        taken(E, R)
        return f"The text of the reel: {short(R[0]['t'])}"
    if k == "add_text":
        if not text:
            raise Cannot("Say what the new text should be")
        d = dict(id=f"n{time.time_ns():x}", x=.5, y=.2, al="c", pics={}, a=round(min(a, long - .3), 3) if b > a else 0.0, b=round(min(b, long), 3) if b > a else None, whole=not b > a, t=text, **style_of(E))
        d["t"] = wrapped(text, d)
        put(d, place or ("lower" if any(x["y"] < .4 for x in T) else "top"))
        T.append(d)
        return f"New text {short(d['t'])}"
    if k == "change_text":
        d = some(T)[0]
        if not to:
            raise Cannot("Say what the text should be")
        L = d["t"].split("\n")
        if 0 < line <= len(L) and len(L) > 1 and "\n" not in to and "\\n" not in to:
            head = re.match(r"\s*(\d+[.)]|[-*•])\s*", L[line - 1])
            L[line - 1] = to if not head or re.match(r"\s*(\d+[.)]|[-*•])", to) else f"{head[1]} {to}"
            d["t"] = "\n".join(L)
            if head and d["al"] == "c":  # a list that gets words grows to the right, its numbers stay where they are
                from . import overlay

                d.update(al="l", x=round(d["x"] - overlay.wide(head[1], d, d["size"] * 1080) / 2160, 4))
            return f"Line {line} is now {short(L[line - 1])}"
        d["t"] = wrapped(to, d)
        return f"The text is now {short(d['t'])}"
    if k == "remove_text" and line and n and "\n" in some(T)[0]["t"]:
        d = some(T)[0]
        L = d["t"].split("\n")
        if line > len(L):
            raise Cannot(f"The text has no line {line}")
        gone = L.pop(line - 1)
        d["t"] = "\n".join(L)
        return f"{short(gone)} removed"
    if k == "remove_text":
        gone = some(T)
        E["texts"] = [d for d in T if not any(d is g for g in gone)]
        if gone[0].get("img"):
            return f"Picture {short(gone[0]['t'])} removed"
        return "All texts removed" if n == 0 and len(gone) > 1 else f"Text {short(gone[0]['t'])} removed"
    if k == "move_text":
        if place not in (*PLACES, "left", "right"):
            raise Cannot("Say where the text should go: top, middle, bottom, left or right")
        for d in some(T):
            put(d, place)
        return f"{'Picture' if some(T)[0].get('img') else 'Text'} moved: {place}"
    if k == "text_size":
        for d in some(T):
            d.update(size=round(min(1.0 if d.get("img") else .3, max(.015, d["size"] * by)), 4), **({} if d.get("img") else {"gap": round(d["gap"] * by, 4)}))
        return f"{'Bigger' if by > 1 else 'Smaller'} {'picture' if some(T)[0].get('img') else 'text'}"
    if k == "text_colour":
        if not re.fullmatch(r"#[0-9a-fA-F]{6}", to):
            raise Cannot("Say which colour the text should have")
        rgb = [round(int(to[i:i + 2], 16) / 255, 3) for i in (1, 3, 5)]
        for d in some(T):
            d["fill"] = rgb
            if d.get("outline") and sum(abs(x - y) for x, y in zip(rgb, d["outline"])) < .6:  # it would melt into its edge
                d["outline"] = [1, 1, 1] if sum(rgb) < 1.5 else [.04, .04, .05]
        return f"Text in {to}"
    if k == "text_time":
        for d in some(T):
            d.update(a=round(min(a, long - .3), 3), b=round(min(b, long), 3) if b > a else None, whole=False)
        return f"Text from {a:.1f} s" + (f" to {b:.1f} s" if b > a else "")
    if k == "captions_off":
        E["words"], E["captions"], again["captions"] = [], False, False
        return "No captions" + (", only the text on the screen" if T else "")
    if k == "captions_on":
        again.update(captions=True, new=True)
        return "Captions on"
    if k in ("caption_size", "caption_place"):
        if not E["words"]:
            raise Cannot("There are no captions on this video")
        spot = {"middle": 0, "lower": 1, "bottom": 1, "upper": 2, "top": 2, "left": 3, "right": 4}.get(place, 1)
        memory.apply(E, {"effect": {"size": by} if k == "caption_size" else {"spot": spot}, "shot": None})
        return ("Bigger captions" if by > 1 else "Smaller captions") if k == "caption_size" else f"Captions {memory.SPOT_NAMES[spot]}"
    if k == "fix_caption" and not E["words"] and T:  # there are no captions: it is about a text
        t = next((d for d in T if text and not d.get("img") and text.lower() in d["t"].lower()), None)
        if t is not None and to and "\n" not in to and text.lower() != t["t"].lower():
            t["t"] = wrapped(re.sub(re.escape(text), lambda _: to, t["t"], flags=re.I), t)
            return f"The text is now {short(t['t'])}"
        return do(E, {**q, "do": "change_text", "number": n if 0 < n <= len(T) else 1, "to": to or text}, again)
    if k in ("fix_caption", "remove_caption"):
        want = text.lower().strip(".,!?\"' ")
        hit = [d for d in E["words"] if d["t"].lower().strip(".,!?") == want or f" {want} " in f" {d['t'].lower()} "]
        if not hit or not want:
            raise Cannot(f"The captions do not say {short(text)}")
        for d in hit:
            d["t"] = " ".join(re.sub(rf"(?i)\b{re.escape(want)}\b", to if k == "fix_caption" else "", d["t"]).split())
        E["words"] = [d for d in E["words"] if d["t"]]
        return f"{short(text)} is now {short(to)} in the captions" if k == "fix_caption" else f"{short(text)} is gone from the captions"
    if k in ("other_clip", "use_my_clip", "use_reel_clip", "remove_shot") and not 0 < n <= len(S):
        raise Cannot("Say which shot you mean, by its number")
    if k == "other_clip":
        s = S[n - 1]
        if s.get("reel") and "placed" in E:
            raise Cannot(NOT_PLACED.format(n))
        if s.get("reel"):
            again.setdefault("clip", {})[s["of"]] = "mine"
            return f"Your own clip in shot {n}"
        if len(s.get("options") or []) < 2:
            raise Cannot(f"There is no other clip for shot {n}. Add one that fits")
        memory.apply(E, {"effect": {"next": True}, "shot": n - 1})
        s["chosen"] = True
        return f"Another clip in shot {n}"
    if k in ("use_my_clip", "use_reel_clip"):
        s, whose = S[n - 1], "mine" if k == "use_my_clip" else "reel"
        if bool(s.get("reel")) == (whose == "reel"):
            raise Cannot(f"Shot {n} shows that already")
        if "placed" in E and whose == "mine":
            raise Cannot(NOT_PLACED.format(n))
        i = s.get("of", None if E.get("voice") else n - 1)
        if i is None:
            raise Cannot("With your own voice the reel's clips are chosen on the page Add clips")
        if E.get("placed") == [i]:
            raise Cannot("That is the only clip of yours in this reel")
        again.setdefault("clip", {})[i] = whose
        return f"{'Your' if whose == 'mine' else 'The reel’s'} clip in shot {n}"
    if k in ("remove_shot", "cut_out"):
        x, y = (plain.begin(E, n - 1), S[n - 1]["end"]) if k == "remove_shot" else (round(a * fps), round(b * fps))
        try:
            plain.take_out(E, x, y)
        except ValueError:
            raise Cannot("Then nothing would be left of the video") from None
        return f"Shot {n} removed" if k == "remove_shot" else f"{x / fps:.1f} to {y / fps:.1f} s cut out"
    if k == "brightness":
        for s in some(S):
            s["gain"] = round(min(2.0, max(.4, s.get("gain", 1.0) * by)), 3)
        return ("Brighter" if by > 1 else "Darker") + (f" in shot {n}" if n else "")
    if k == "speed":
        if E.get("voice") and any(not s.get("reel") for s in some(S)):
            raise Cannot("Where you talk the speed stays, or your lips would not fit your voice")
        for s in some(S):
            if s.get("pace"):
                s["pace"] = [round(x * by, 4) for x in s["pace"]]
            else:
                s["sp"] = round(min(4.0, max(.25, s.get("sp", 1.0) * by)), 3)
            s.pop("ramp", None)
        return f"Shot {n} plays {'slower' if by < 1 else 'faster'}" if n else "Slower" if by < 1 else "Faster"
    if k in ("zoom", "transitions", "effects", "colours", "sound_effects"):
        shot = n - 1 if n else None
        if k == "zoom" and by > 1:
            for i, s in enumerate(S):
                flat = not s.get("curve") or max(s["curve"]) - min(s["curve"]) < .01
                if (shot is None or i == shot) and flat and not s.get("reel"):
                    s["curve"] = [0.0, .08]
                    long_ = s["end"] - plain.begin(E, i)
                    s["curve"] = [round(.08 * j / max(1, long_ - 1), 5) for j in range(long_)]
            return "A slow zoom" + (f" in shot {n}" if n else "")
        kinds = [WAYS[to]] if to in WAYS else list(WAYS.values()) + ["whipr", "whipu", "whipd", "zoomout"]
        if to == "whip":
            kinds = ["whipl", "whipr", "whipu", "whipd"]
        effect = {"zoom": {"zoom": by}, "transitions": {"tr": {q: by for q in (kinds if by < 1 or to in WAYS else ["flash", "whipl"])}}, "effects": {"fx": {q: by for q in ("pflash", "light", "spot", "depth")}},
                  "colours": {"look": by}, "sound_effects": {"sfx": by}}[k]
        if k == "sound_effects" and by > 1 and not E.get("sfx"):
            E["sfx"] = .8
        if k == "colours" and by == 0:
            for s in S:
                s.update(look="plain", gain=1.0)
                s.pop("match", None)
                s.pop("glow", None)
        memory.apply(E, {"effect": effect, "shot": shot})
        if by == 0 and k == "effects":
            for s in some(S):
                s["fx"] = []
        name = {"zoom": "zoom", "transitions": f"{to} transitions" if to in WAYS else "transitions", "effects": "effects", "colours": "colours of the reel", "sound_effects": "sound effects"}[k]
        return f"{'No' if by == 0 else 'Less' if by < 1 else 'More'} {name}" + (f" in shot {n}" if n else "")
    if k in ("my_voice", "reel_sound"):
        want = "mine" if k == "my_voice" else "reel"
        if bool(E.get("voice")) == (want == "mine"):
            raise Cannot("Your voice is heard already" if want == "mine" else "The reel's sound is heard already")
        again.update(sound=want, new=True)
        return "Your voice" if want == "mine" else "The reel's sound"
    if k.endswith("_volume"):
        part = k[:-7]
        if not E.get("sound"):
            E["sound"] = [{"kind": "reel", "src": E["song"], "t": 0.0, "at": 0.0, "dur": long}]
        have = {q["kind"] for q in E["sound"]}
        if part != "all" and part not in have and have != {"reel"}:
            raise Cannot({"music": "There is no music in this video", "clip": "No side clip has its own sound here"}.get(part, "This is not in the video by itself"))
        if part != "all" and have == {"reel"}:
            if E.get("parts") and part in ("voice", "music"):  # the reel's sound was separated: its voice and its music apart
                E["sound"] = [{**s, "kind": x, "src": E["parts"][x]} for s in E["sound"] for x in ("voice", "music")]
                E["level"] = None
            else:
                part = "reel"
        vol = E.setdefault("volume", {})
        for x in have if part == "all" else [part]:
            vol[x] = round(min(6.0, vol.get(x, 1.0) * by), 3)
        name = {"voice": "The voice", "music": "The music", "clip": "The side clips"}.get(part, "The sound")
        return f"{name} {'off' if by == 0 else 'quieter' if by < 1 else 'louder'}"
    raise Cannot(f"I cannot do this yet: {text or 'this'}. What I can change here: texts, captions, clips, cuts, speed, light, zooms, transitions, effects and sound")


NOT_PLACED = "No clip of yours is on shot {}. Put one there on the page Add clips"


def carry(old: dict, new: dict) -> None:
    """What the user had changed by hand or in words stays in an edit that had to be made again."""
    mine = {d["id"]: d for d in old.get("texts", [])}
    kept = []
    for d in new.get("texts", []):
        if d["id"] in mine:
            o = mine.pop(d["id"])
            kept.append({**o, "a": d["a"], "b": d["b"]} if o.get("whole") == d.get("whole") else o)
    long = new["shots"][-1]["end"] / new["fps"]
    new["texts"] = kept + [d for d in mine.values() if d["a"] < long - .2]
    if old.get("volume"):
        new["volume"] = old["volume"]
    if [s["end"] for s in old["shots"]] == [s["end"] for s in new["shots"]] and bool(old.get("voice")) == bool(new.get("voice")):
        for i, (o, s) in enumerate(zip(old["shots"], new["shots"])):
            if bool(o.get("reel")) == bool(s.get("reel")):
                new["shots"][i] = o


def settle(root: Path, opts, ctx, edit) -> dict | None:
    """Everything that was asked for. Returns the edit to make, or None when it stays as it is."""
    from . import needs, remake, taste

    E = remake.load_plan(root)
    base = replace(opts, **{k: v for k, v in remake.choices(root).items() if v is not None})
    first, again = json.dumps(E, sort_keys=True), {}
    back = False

    def read() -> int:
        nonlocal E, back
        from ..director.videos import thinker

        todo = [q for q in asks(root) if q["state"] == "waiting"]
        open_, _ = thinker()
        b = None
        try:
            for i, r in enumerate(todo):
                ctx.progress_for("ask")(i / len(todo), r["text"][:80])
                rules, lost, told, ok, ops = [], [], [], 0, None
                if open_:
                    try:
                        b = b or open_().__enter__()
                        ops = understand(b, r["text"], E)
                    except (ValueError, KeyError, OSError, RuntimeError) as exc:
                        log.warning("the AI did not read a request: %s", exc)
                if ops is None:
                    ops, rules, lost = by_rule(r["text"], E)
                always = bool(re.search(r"\b(always|never again|from now on|every (video|reel|time)|in future|har baar|hamesha)\b", r["text"], re.I))
                again["reel"] = lambda: remake.reel_texts(root)
                for q in in_order(meant(ops, r["text"])):
                    if q["do"] == "undo":
                        if remake.undo(root):
                            E, back, ok = remake.load_plan(root), True, ok + 1
                            again.clear()
                            told.append("The last change is taken back")
                        else:
                            told.append("There is nothing to take back")
                        continue
                    try:
                        told.append(do(E, q, again))
                        ok += 1
                    except Cannot as exc:
                        told.append(str(exc))
                for w, say in rules:
                    if w["shot"] is not None and not 0 <= w["shot"] < len(E["shots"]):
                        lost.append(f"shot {w['shot'] + 1}")
                        continue
                    memory.apply(E, w)
                    if always or w["always"] and not {"captions", "drop", "swap", "thin", "spot", "size"} & set(w["effect"]):
                        taste.add_rule(r["text"], say, w["effect"])
                    told.append(say.rstrip("."))
                    ok += 1
                if always:
                    for q in ops:
                        e = lasting(q)
                        if e:
                            taste.add_rule(r["text"], told[0], e)
                told += [f"Not understood: {x}" for x in lost]
                answer(root, r["id"], "done" if ok else "failed", ". ".join(told) + "." if told else "I could not turn this into a change. Say what should be different, for example: remove shot 2.")
        finally:
            if b is not None:
                b.__exit__(None, None, None)
        return len(todo)

    ctx.run("ask", read, fatal=True, summarize=lambda n: (f"{n} read", None))
    if again.get("new") or again.get("clip"):
        G = needs.group(remake.load_study(root)["shots"], remake.made(root).get("who"))
        assign, slots = dict(base.assign), base.slots
        if slots is not None:  # the clips stand where the user put them
            slots = {k: v for k, v in slots.items() if (again.get("clip") or {}).get(int(k)) != "reel"}
            if not slots:
                slots = base.slots
        for i, whose in (again.get("clip") or {}).items() if slots is None else ():
            row = next(k for k, g in enumerate(G) if i in g)
            assign[str(row)] = [whose]
        new = edit(replace(base, assign=assign, slots=slots, sound=again.get("sound", base.sound), captions=again.get("captions", base.captions)))
        carry(E, new)
        E = new
    elif "captions" in again:
        (root / "choices.json").write_text(json.dumps({**remake.choices(root), "captions": again["captions"]}, ensure_ascii=False), encoding="utf-8")
    if not back and json.dumps(E, sort_keys=True) == first:
        return None
    if json.dumps(E, sort_keys=True) != json.dumps(remake.load_plan(root), sort_keys=True):
        remake.save_plan(root, E)
    for k in remake.EDIT[:4]:
        if ctx.reports[k].status == "pending":
            ctx.skip(k, "not needed for this")
    return E


def lasting(q: dict) -> dict | None:
    """An instruction as a rule for every edit to come (memory.py), where that makes sense."""
    by = amount(q)
    return {"zoom": {"zoom": by}, "effects": {"fx": {k: by for k in ("pflash", "light", "spot", "depth")}}, "transitions": {"tr": {k: by for k in plan_ways(q)}}, "colours": {"look": by},
            "sound_effects": {"sfx": by}, "caption_size": {"size": by}, "brightness": {"gain": by}}.get(q["do"]) if not q.get("number") else None


def plan_ways(q: dict) -> list[str]:
    to = str(q.get("to") or "")
    return ["whipl", "whipr", "whipu", "whipd"] if to == "whip" else [WAYS[to]] if to in WAYS else [*WAYS.values(), "whipr", "whipu", "whipd", "zoomout"]
