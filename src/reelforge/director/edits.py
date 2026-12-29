"""What the user changed about a video, and what they asked for in their own words.

Every change is kept as a small instruction in edits.json. The video is then made again from these: only what they touch is new work.
Words, lines and graphics are known by the moment of the recording they come from ("2:14.3": clip 2, second 14.3), so an
instruction stays right when something before it is cut.
"""
from __future__ import annotations

import json
import logging
import re
import threading
import time
from pathlib import Path
from typing import Callable

from ..editor import pictures, wishes
from ..errors import ReelForgeError
from . import doing, sides

log = logging.getLogger(__name__)
_lock = threading.RLock()
KEPT = ("lines", "graphics", "added", "words", "subtitles", "look", "texts", "set")
LATER = ("texts", "set")  # came later: videos made before do not know them
# what can be set for the whole video: numbers are times what is usual, from and to
SET = {"voice": (0.0, 6.0), "clips": (0.0, 6.0), "music": (0.0, 6.0), "all": (0.05, 4.0), "sfx": (0.0, 5.0), "zoom": (0.0, 3.0), "change": (0.0, 1.0), "light": (0.5, 2.0), "sub_size": (0.4, 2.2)}


def _empty() -> dict:
    return {"v": 0, "lines": {}, "graphics": {}, "added": [], "words": [], "subtitles": None, "look": {}, "texts": None, "set": {}, "requests": [], "past": []}


def write(f: Path, d: object) -> None:
    """Whole or not at all, also while somebody reads it."""
    with _lock:
        f.parent.mkdir(parents=True, exist_ok=True)
        t = f.with_name(f.name + ".tmp")
        t.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
        for k in range(40):
            try:
                t.replace(f)
                return
            except PermissionError:
                if k == 39:
                    raise
                time.sleep(0.05)


def read(f: Path) -> dict | None:
    with _lock:
        try:
            return json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None


class Edits:
    def __init__(self, work: Path) -> None:
        self.f = work / "edits.json"

    def read(self) -> dict:
        return _empty() | (read(self.f) or {})

    def change(self, how: Callable[[dict], None]) -> None:
        with _lock:
            d = self.read()
            before = json.loads(json.dumps({k: d[k] for k in KEPT}))
            how(d)
            if {k: d[k] for k in KEPT} != before:
                d["past"] = [*d["past"], before][-40:]
                d["v"] += 1
                write(self.f, d)

    def undo(self) -> None:
        with _lock:
            d = self.read()
            if not d["past"]:
                raise ReelForgeError("There is nothing to undo.", "")
            d.update({"texts": None, "set": {}} | d["past"].pop())
            d["v"] += 1
            write(self.f, d)

    def ask(self, text: str) -> None:
        text = " ".join(text.split())[:600]
        if not text:
            raise ReelForgeError("Write what you want changed first.", "")
        with _lock:
            d = self.read()
            d["requests"] = [*d["requests"], {"id": f"{time.time():.3f}", "text": text, "state": "waiting", "answer": ""}][-20:]
            d["v"] += 1
            write(self.f, d)

    def answer(self, rid: str, state: str, answer: str) -> None:
        with _lock:
            d = self.read()
            for r in d["requests"]:
                if r["id"] == rid:
                    r.update(state=state, answer=answer)
            write(self.f, d)


def wanted(d: dict) -> str:
    """Everything that is wanted at the moment, as one text: the same again after an undo."""
    return json.dumps({k: d[k] for k in KEPT if k not in LATER or d.get(k)}, sort_keys=True)


def _graphic(d: dict, gid: str) -> dict:
    return d["graphics"].setdefault(gid, {"gone": False, "steps": []})


COPIED = "This one is copied from the reel. Its words can be changed, or it can be taken away"


def do(op: dict, board: dict) -> Callable[[dict], None]:
    """One instruction, checked against what is really in the video. The buttons and the AI go through the same door."""
    what = op.get("do")
    lines = {x["id"]: x for x in board.get("lines", [])}
    graphics = {g["id"]: g for g in board.get("graphics", [])}
    text = " ".join(str(op.get("text") or "").split())[:600]
    gid, lid = str(op.get("id")), str(op.get("line") or op.get("id"))
    if what and what.startswith("graphic") and gid not in graphics or what in ("line", "add") and lid not in lines:
        raise ReelForgeError("This is not in the video any more.", "Choose it again in the timeline.")

    if what in ("graphic_ask", "graphic_make", "graphic_new") and graphics[gid].get("place") == "reel":
        raise ReelForgeError(COPIED, "Choose it in the timeline.")

    if what == "line":
        return lambda d: d["lines"].__setitem__(lid, bool(op.get("keep")))
    if what == "graphic_gone":
        return lambda d: _graphic(d, gid).update(gone=bool(op.get("gone", True)))
    if what == "graphic_ask" and text:
        return lambda d: (_graphic(d, gid).update(gone=False), _graphic(d, gid)["steps"].append({"ask": text}))
    if what == "graphic_make" and text:  # from nothing, as described
        return lambda d: d["graphics"].__setitem__(gid, {"gone": False, "fresh": True, "steps": [{"ask": text}]})
    if what == "graphic_new":
        return lambda d: (_graphic(d, gid).update(gone=False), _graphic(d, gid)["steps"].append({"new": len(_graphic(d, gid)["steps"]) + 1}))
    if what == "graphic_words":
        new = {str(k): " ".join(str(v).split())[:64] for k, v in (op.get("words") or {}).items() if k in (graphics[gid].get("words") or {}) and str(v).strip() != graphics[gid]["words"][k]}
        return (lambda d: _graphic(d, gid)["steps"].append({"words": new})) if new else (lambda d: None)
    if what == "add":
        ids = lines[lid]["ids"]
        if not lines[lid]["keep"]:
            raise ReelForgeError("This line is not in the video.", "Bring the line back first.")

        def add(d: dict) -> None:
            d["added"] = [q for q in d["added"] if q["ids"][0] != ids[0]] + [{"ids": ids}]
            d["graphics"][ids[0]] = {"gone": False, "fresh": True, "steps": [{"ask": text}] if text else [{"new": 1}]}
        return add
    if what == "words":
        ids = [str(i) for i in op.get("ids") or []][:80]
        if not ids:
            raise ReelForgeError("This subtitle is not in the video any more.", "Choose it again in the timeline.")
        return lambda d: d["words"].append({"ids": ids, "text": text})
    if what == "subtitles":
        return lambda d: d.update(subtitles=bool(op.get("on")))
    if what == "look":
        new = {}
        if re.fullmatch(r"#[0-9a-fA-F]{6}", str(op.get("accent", ""))):
            new["accent"] = op["accent"].lower()
        if op.get("mode") in ("light", "dark"):
            new["mode"] = op["mode"]
        if new:
            return lambda d: d["look"].update(new)
    if what == "text_reel":
        return lambda d: d.update(texts=None)
    if what == "text":
        q = {**op, "do": op.get("act")}
        now = lambda d: d["texts"] if d.get("texts") is not None else board.get("texts") or []
        long = float(board.get("seconds") or 1)
        sides.rewrite(board.get("texts") or [], q, long)  # what cannot be done is said right away
        return lambda d: d.update(texts=sides.rewrite(now(d), q, long)[0])
    if what == "set":
        k, v = str(op.get("key")), op.get("value")
        if k in SET and isinstance(v, (int, float)) and not isinstance(v, bool):
            lo, hi = SET[k]
            return lambda d: d["set"].__setitem__(k, round(min(hi, max(lo, float(v))), 3))
        if k in ("beat", "song"):
            return lambda d: d["set"].__setitem__(k, bool(v))
        if k == "sub_place" and v in ("top", "upper", "middle", "lower", "bottom") or k == "sub_colour" and re.fullmatch(r"#[0-9a-fA-F]{6}", str(v)):
            return lambda d: d["set"].__setitem__(k, v)
    raise ReelForgeError("This change is not understood.", "Try it in other words.")


# ---- in the user's own words ----------------------------------------------------------------------------------------
UNDERSTAND = """You are the assistant of a video editor. The user says in their own words, in English or Hindi or both, what should change in their video. You turn it into instructions the editor can carry out. Do what they mean and only what they ask for. Every single thing they ask for is an instruction of its own: count the wishes first and never drop one.
You see the lines of the video with their numbers (OUT means it was cut out), and the motion graphics with their numbers (REMOVED means it is not in the video now; changing it brings it back). The start screen and the end screen are in that list too, after the others: take one of them only when the user speaks of the start, the opening or the end screen. Clips and recordings taken from the reel are in that list as well.
Words are on the video in two ways. TEXTS stand on the picture (a headline, a list). SUBTITLES follow the voice. A logo, a photo or an arrow of the reel may be in the list of TEXTS, marked PICTURE: remove_text, move_text, text_size and text_time with its number work for it. "I don't want subtitles, just the text on screen" means subtitles_off and nothing else.
do:
  cut_line: takes line "number" out of the video.  bring_back_line: puts a line marked OUT back in.  cut_out: everything from "start" to "end" (seconds) goes.
  change_graphic: changes graphic "number"; "text" says exactly what should be different, as an instruction to the motion designer, with everything the user said about it.
  other_graphic: throws graphic "number" away and makes a completely different one ("make it again", "dobara banao", "I don't like it"). "text" is everything the user said it should show, or empty when they said nothing about that.
  remove_graphic: takes graphic, clip or recording "number" away; the speaker is seen instead.
  add_graphic: makes a new graphic for line "number"; "text" says what it should show, or is empty.
  copy_text: the text that stands on the reel (the original) is taken over, whatever it says: "copy the text of the reel", "add the text that is in the reel", "reel wala text daalo". You need not know the words.
  add_text: new words that stand on the picture, which the user gives you letter by letter: "text" exactly as they say it, "place" where, "start" and "end" in seconds (0 and 0 = the whole video).  change_text: text "number" now says "to"; when only one line of a list changes, "line" is that line.  remove_text (with "line": only that line).  move_text: to "place".  text_size: "how".  text_colour: "to" is a hex code.  text_time: seen from "start" to "end".  "number" 0 = all texts.
  fix_words: a wrong word in the subtitles; "text" is how it stands there now, "to" how it should be written.
  subtitles_off, subtitles_on.  subtitle_size: "how".  subtitle_place: "place".  subtitle_colour: "to" is a hex code.
  colour: "text" is the new main colour of the graphics as a hex code such as #ff5500.  dark, light: the background of the graphics.
  zoom, transitions, sound_effects, brightness: "how" (off = none, less, more; more brightness = brighter).
  voice_volume, music_volume, clip_volume (clips of the reel), all_volume: "how" (off = silent, less = quieter, more = louder).  music_on: "text" is "beat" for a calm beat or "reel" for the music of the reel.  music_off.
  undo: the last change is taken back.
  cannot: it is really none of these (new footage, another voice, a filter, ...); "text" names it in a few words.
"All graphics" means one instruction for each graphic. Never drop anything the user described. "Make graphic 2 again with a phone that rings" is other_graphic with the text "a phone that rings".
Take a line only when it really has the words or the meaning the user speaks of. When no line fits, use cannot with the text "no line about ...".""" + "\n" + pictures.RULE
SCREENS = {"start": "Start screen", "end": "End screen"}
DO = ["cut_line", "bring_back_line", "cut_out", "change_graphic", "other_graphic", "remove_graphic", "add_graphic", "copy_text", *sides.WRITING, "fix_words", "subtitles_off", "subtitles_on", "subtitle_size", "subtitle_place", "subtitle_colour", "colour", "dark", "light",
      "zoom", "transitions", "sound_effects", "brightness", "voice_volume", "music_volume", "clip_volume", "all_volume", "music_on", "music_off", "undo", "cannot"]
CAN = "What I can change here: lines, graphics, clips of the reel, text on the picture, subtitles, colours, zooms, transitions, light and sound"
KEYS = {"zoom": "zoom", "transitions": "change", "sound_effects": "sfx", "brightness": "light", "voice_volume": "voice", "music_volume": "music", "clip_volume": "clips", "all_volume": "all", "subtitle_size": "sub_size"}
TIMES = {"brightness": (0.6, 0.72, 0.87, 1.15, 1.35), "subtitle_size": (0.5, 0.65, 0.82, 1.22, 1.6), "volume": (0, 0.35, 0.6, 1.5, 2.2)}  # off, much less, less, more, much more


def whole(k: str, how: str, now: dict) -> tuple[dict, str]:
    """Something for the whole video: (the instruction, what is told)."""
    n = {"off": 0, "much less": 1, "less": 2, "more": 3, "much more": 4}.get(how, 3)
    by = TIMES.get("volume" if k.endswith("_volume") else k, (0, 0.25, 0.5, 1.6, 2.2))[n]
    key = KEYS[k]
    v = by if by == 0 or not now.get(key) else now[key] * by
    if k in ("brightness", "subtitle_size"):
        v = max(v, 0.4)
        said = ("Brighter" if by > 1 else "Darker") if k == "brightness" else ("Bigger" if by > 1 else "Smaller") + " subtitles"
    elif k.endswith("_volume"):
        said = f"{({'voice': 'Your voice', 'music': 'The music', 'clips': 'The clips of the reel', 'all': 'The sound'})[key]} {'off' if by == 0 else 'quieter' if by < 1 else 'louder'}"
    else:
        said = f"{'No' if by == 0 else 'Less' if by < 1 else 'More'} {k.replace('_', ' ')}" if k != "zoom" else f"{'No' if by == 0 else 'Less' if by < 1 else 'More'} zoom"
    return {"do": "set", "key": key, "value": v}, said


def understand(b, text: str, board: dict, now: dict | None = None) -> tuple[list[dict], list[str]]:
    """(instructions for do(), what is told to the user about each). now: what is set for the whole video already."""
    L, G = board.get("lines", []), board.get("graphics", [])
    G = [*(g for g in G if g["id"] not in SCREENS), *(g for g in G if g["id"] in SCREENS)]  # the numbers the page shows: a removed one keeps its number, the two screens have names
    name = lambda n: SCREENS.get(G[n]["id"]) or f"Graphic {n + 1}"
    piece = lambda n: {"type": "string", "maxLength": n}
    T, second = board.get("texts") or [], {"type": "number", "minimum": 0, "maximum": 36000}
    now = dict(now or {})
    form = {"type": "object", "additionalProperties": False, "required": ["instructions"], "properties": {"instructions": {"type": "array", "minItems": 1, "maxItems": 12, "items": {
        "type": "object", "additionalProperties": False, "required": ["do", "number", "line", "text", "to", "place", "how", "start", "end"],
        "properties": {"do": {"enum": DO}, "number": {"type": "integer", "minimum": 0, "maximum": max(len(L), len(G), len(T), 1)}, "line": {"type": "integer", "minimum": 0, "maximum": 20}, "text": piece(400), "to": piece(200),
                       "place": {"enum": ["", "top", "upper", "middle", "lower", "bottom", "left", "right"]}, "how": {"enum": ["", "off", "much less", "less", "more", "much more"]}, "start": second, "end": second}}}}}
    clock = lambda t: "" if t is None else f"({t:.0f} s) "
    seen = "LINES\n" + "\n".join(f"{i + 1}. {clock(x.get('at')) if x['keep'] else 'OUT: '}{x['text']}" for i, x in enumerate(L))[:9000]
    seen += "\n\nGRAPHICS\n" + ("\n".join(f"{i + 1}. {'REMOVED, ' if g['state'] == 'gone' else ''}{SCREENS[g['id']].upper() if g['id'] in SCREENS else 'while they say'} \"{g['text'][:120]}\": {g.get('see') or 'not made yet'}" for i, g in enumerate(G)) or "none")
    seen += "\n\nTEXTS\n" + ("\n".join(f"{i + 1}. " + pictures.listed(d) for i, d in enumerate(T)) or "none") + f"\n\nSUBTITLES: {'on' if board.get('subtitles_on') else 'off'}. LENGTH: {board.get('seconds') or 0:.0f} s"
    got = b.ask(UNDERSTAND, f"{seen}\n\nTHE USER SAYS: {text}", schema=form, heat=0.1, most=1300)["instructions"]
    got = wishes.in_order(wishes.meant(got, text), ("remove_text",))  # lines keep their names here, texts are only counted
    ops, told = [], []
    texts = T
    for q in got:
        k, n, t = q["do"], q["number"] - 1, q["text"].strip()
        line = L[n] if 0 <= n < len(L) else None
        g = G[n] if 0 <= n < len(G) else None
        short = lambda s: s if len(s) < 60 else s[:57].rstrip() + "..."
        if k in ("cut_line", "bring_back_line") and line:
            if line["keep"] == (k != "cut_line"):
                told.append(f"“{short(line['text'])}” is {'in the video' if line['keep'] else 'left out'} already")
                continue
            ops.append({"do": "line", "id": line["id"], "keep": k != "cut_line"})
            told.append(f"{'Cut out' if k == 'cut_line' else 'Brought back'}: “{short(line['text'])}”")
        elif k in ("change_graphic", "other_graphic", "remove_graphic") and g:
            if k == "change_graphic" and not t:
                continue
            if k != "remove_graphic" and g.get("place") == "reel":
                told.append(f"{name(n)}: {COPIED[0].lower()}{COPIED[1:]}")
                continue
            ops.append({"do": {"change_graphic": "graphic_ask", "other_graphic": "graphic_make" if t else "graphic_new", "remove_graphic": "graphic_gone"}[k], "id": g["id"], "text": t})
            told.append({"change_graphic": f"{name(n)}: {t}", "other_graphic": f"{name(n)} made anew" + (f": {t}" if t else ""), "remove_graphic": f"{name(n)} removed"}[k])
        elif k == "add_graphic" and line and line["keep"]:
            ops.append({"do": "add", "line": line["id"], "text": t})
            told.append(f"New graphic for “{short(line['text'])}”")
        elif k == "fix_words" and t and q["to"].strip():
            flat = lambda s: re.sub(r"[^\w']", "", s.lower())
            want, W = [flat(w) for w in t.split()], board.get("words", [])
            hits = [i for i in range(len(W) - len(want) + 1) if [flat(w[1]) for w in W[i:i + len(want)]] == want]
            for i in hits[:10]:
                ops.append({"do": "words", "ids": [w[0] for w in W[i:i + len(want)]], "text": q["to"].strip()})
            told.append(f"“{t}” is now “{q['to'].strip()}” in the subtitles" if hits else f"“{t}” was not found in the subtitles")
        elif k in ("subtitles_on", "subtitles_off"):
            ops.append({"do": "subtitles", "on": k == "subtitles_on"})
            told.append("Subtitles " + ("on" if k == "subtitles_on" else "off"))
        elif k == "colour" and re.fullmatch(r"#[0-9a-fA-F]{6}", t):
            ops.append({"do": "look", "accent": t})
            told.append(f"Graphics in {t}")
        elif k in ("dark", "light"):
            ops.append({"do": "look", "mode": k})
            told.append(f"Graphics on a {k} background")
        elif k == "cut_out" and float(q.get("end") or 0) > float(q.get("start") or 0):
            a, z = float(q["start"]), float(q["end"])
            K = [x for x in L if x["keep"] and x.get("at") is not None]
            hit = [x for x, nxt in zip(K, [*K[1:], None]) if min(z, nxt["at"] if nxt else board.get("seconds") or z) - max(a, x["at"]) > 0.5 * ((nxt["at"] if nxt else board.get("seconds") or z) - x["at"])]
            ops += [{"do": "line", "id": x["id"], "keep": False} for x in hit]
            told.append(f"{len(hit)} line{'s' if len(hit) != 1 else ''} between {a:.0f} and {z:.0f} s cut out" if hit else f"Nothing is said between {a:.0f} and {z:.0f} s")
        elif k == "copy_text":
            if board.get("reel_texts"):
                ops.append({"do": "text_reel"})
                texts = board["reel_texts"]
                told.append("The text of the reel, as it stands there")
            else:
                told.append("I found no text on the reel. Write the words in quotation marks and I put them on")
        elif k in sides.WRITING:
            op = {x: q.get(x) for x in ("number", "line", "text", "to", "place", "how", "start", "end")} | {"do": "text", "act": k}
            try:
                texts, done = sides.rewrite(texts, {**op, "do": k}, float(board.get("seconds") or 1))
            except ReelForgeError as x:
                told.append(x.message.rstrip("."))
                continue
            ops.append(op)
            told.append(done)
        elif k in KEYS:
            op, done = whole(k, str(q.get("how") or ""), now)
            now[op["key"]] = op["value"]
            ops.append(op)
            told.append(done)
        elif k in ("subtitle_place", "subtitle_colour"):
            v = q.get("place") if k == "subtitle_place" else q["to"].strip() or t
            ops.append({"do": "set", "key": "sub_place" if k == "subtitle_place" else "sub_colour", "value": v})
            told.append(f"Subtitles {'at the ' + str(v) if k == 'subtitle_place' else 'in ' + str(v)}")
        elif k in ("music_on", "music_off"):
            reel = "reel" in t.lower()
            ops += [{"do": "set", "key": "song", "value": k == "music_on" and reel}, {"do": "set", "key": "beat", "value": k == "music_on" and not reel}]
            told.append("No music" if k == "music_off" else "The music of the reel, quietly under your voice" if reel else "A calm beat under your voice")
        elif k == "undo":
            ops.append({"do": "undo"})
            told.append("The last change is taken back")
        elif k == "cannot":
            told.append(f"{t[0].upper()}{t[1:]} was found" if t.lower().startswith("no line") else f"I cannot do this yet: {t or 'this'}. {CAN}")
    return ops, told


def settle(b, E: Edits, board: dict) -> None:
    """Everything the user asked for in words becomes instructions."""
    for r in [r for r in E.read()["requests"] if r["state"] == "waiting"]:
        if b is None:
            E.answer(r["id"], "failed", "The AI is not installed, so only the buttons work.")
            continue
        doing.say("Reading your request", f"“{r['text']}”")
        try:
            now = E.read()
            ops, told = understand(b, r["text"], board | ({"texts": now["texts"]} if now["texts"] is not None else {}), now["set"])
        except (ValueError, KeyError, OSError) as e:
            log.warning("a request was not understood: %s", e)
            E.answer(r["id"], "failed", "This was not understood. Try it in other words.")
            continue
        done = 0
        for op in ops:
            try:
                E.undo() if op["do"] == "undo" else E.change(do(op, board | {"texts": x} if (x := E.read()["texts"]) is not None else board))
                done += 1
            except ReelForgeError as e:
                told.append(e.message)
        E.answer(r["id"], "done" if done else "failed", ". ".join(told) or "Nothing in this could be turned into a change. Name the line or the graphic you mean.")
        doing.result(". ".join(told) or "nothing could be done with it")
