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

from ..errors import ReelForgeError
from . import doing

log = logging.getLogger(__name__)
_lock = threading.RLock()
KEPT = ("lines", "graphics", "added", "words", "subtitles", "look")


def _empty() -> dict:
    return {"v": 0, "lines": {}, "graphics": {}, "added": [], "words": [], "subtitles": None, "look": {}, "requests": [], "past": []}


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
            d.update(d["past"].pop())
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
    return json.dumps({k: d[k] for k in KEPT}, sort_keys=True)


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
    raise ReelForgeError("This change is not understood.", "Try it in other words.")


# ---- in the user's own words ----------------------------------------------------------------------------------------
UNDERSTAND = """You are the assistant of a video editor. The user says in their own words, in English or Hindi or both, what should change in their video. You turn it into instructions the editor can carry out. Only what the user asked for, nothing more.
You see the lines of the video with their numbers (OUT means it was cut out), and the motion graphics with their numbers (REMOVED means it is not in the video now; changing it brings it back). The start screen and the end screen are in that list too, after the others: take one of them only when the user speaks of the start, the opening or the end screen.
do:
  cut_line: takes line "number" out of the video.  bring_back_line: puts a line marked OUT back in.
  change_graphic: changes graphic "number"; "text" says exactly what should be different, as an instruction to the motion designer, with everything the user said about it.
  other_graphic: throws graphic "number" away and makes a completely different one ("make it again", "dobara banao", "I don't like it"). "text" is everything the user said it should show, or empty when they said nothing about that.
  remove_graphic: takes graphic "number" away; the speaker is seen instead.
  add_graphic: makes a new graphic for line "number"; "text" says what it should show, or is empty.
  fix_words: a wrong word in the subtitles; "text" is how it stands there now, "to" how it should be written.
  subtitles_off, subtitles_on.
  colour: "text" is the new main colour of the graphics as a hex code such as #ff5500.  dark, light: the background of the graphics.
  cannot: everything else (music, zoom, speed, filters, transitions, voice, new footage, ...); "text" names it in a few words.
"All graphics" means one instruction for each graphic. Never drop anything the user described. "Make graphic 2 again with a phone that rings" is other_graphic with the text "a phone that rings".
Take a line only when it really has the words or the meaning the user speaks of. When no line fits, use cannot with the text "no line about ..."."""
SCREENS = {"start": "Start screen", "end": "End screen"}
DO = ["cut_line", "bring_back_line", "change_graphic", "other_graphic", "remove_graphic", "add_graphic", "fix_words", "subtitles_off", "subtitles_on", "colour", "dark", "light", "cannot"]


def understand(b, text: str, board: dict) -> tuple[list[dict], list[str]]:
    """(instructions for do(), what is told to the user about each)"""
    L, G = board.get("lines", []), board.get("graphics", [])
    G = [*(g for g in G if g["id"] not in SCREENS), *(g for g in G if g["id"] in SCREENS)]  # the numbers the page shows: a removed one keeps its number, the two screens have names
    name = lambda n: SCREENS.get(G[n]["id"]) or f"Graphic {n + 1}"
    piece = lambda n: {"type": "string", "maxLength": n}
    form = {"type": "object", "additionalProperties": False, "required": ["instructions"], "properties": {"instructions": {"type": "array", "minItems": 1, "maxItems": 12, "items": {
        "type": "object", "additionalProperties": False, "required": ["do", "number", "text", "to"],
        "properties": {"do": {"enum": DO}, "number": {"type": "integer", "minimum": 0, "maximum": max(len(L), len(G), 1)}, "text": piece(400), "to": piece(80)}}}}}
    seen = "LINES\n" + "\n".join(f"{i + 1}. {'' if x['keep'] else 'OUT: '}{x['text']}" for i, x in enumerate(L))[:9000]
    seen += "\n\nGRAPHICS\n" + ("\n".join(f"{i + 1}. {'REMOVED, ' if g['state'] == 'gone' else ''}{SCREENS[g['id']].upper() if g['id'] in SCREENS else 'while they say'} \"{g['text'][:120]}\": {g.get('see') or 'not made yet'}" for i, g in enumerate(G)) or "none")
    got = b.ask(UNDERSTAND, f"{seen}\n\nTHE USER SAYS: {text}", schema=form, heat=0.1, most=900)["instructions"]
    ops, told = [], []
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
        elif k == "cannot":
            told.append(f"{t[0].upper()}{t[1:]} was found" if t.lower().startswith("no line") else f"Not possible here yet: {t or 'this'}")
    return ops, told


def settle(b, E: Edits, board: dict) -> None:
    """Everything the user asked for in words becomes instructions."""
    for r in [r for r in E.read()["requests"] if r["state"] == "waiting"]:
        if b is None:
            E.answer(r["id"], "failed", "The AI is not installed, so only the buttons work.")
            continue
        doing.say("Reading your request", f"“{r['text']}”")
        try:
            ops, told = understand(b, r["text"], board)
        except (ValueError, KeyError, OSError) as e:
            log.warning("a request was not understood: %s", e)
            E.answer(r["id"], "failed", "This was not understood. Try it in other words.")
            continue
        done = 0
        for op in ops:
            try:
                E.change(do(op, board))
                done += 1
            except ReelForgeError as e:
                told.append(e.message)
        E.answer(r["id"], "done" if done else "failed", ". ".join(told) or "Nothing in this could be turned into a change. Name the line or the graphic you mean.")
        doing.result(". ".join(told) or "nothing could be done with it")
