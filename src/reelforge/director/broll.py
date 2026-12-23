"""The user's own extra clips over their voice. The AI looks at each clip once, says what is in it, and then where it belongs. What fits nowhere is not used."""
from __future__ import annotations

import logging
import subprocess
from dataclasses import dataclass
from pathlib import Path

from .. import ffmpeg
from . import doing
from .direct import FACE_FIRST, Moment, Sentence

log = logging.getLogger(__name__)
FITS = 7           # out of 10: a wrong picture is worse than the face
SHORT, LONG = 1.6, 6.0
GLIMPSE = 0.9      # the face for less than this between two pictures looks like a mistake


@dataclass
class Insert:
    a: float
    b: float
    clip: int
    start: float  # where in the clip it begins


def seconds(p: Path) -> float:
    return float(ffmpeg.ffprobe_json(p).get("format", {}).get("duration") or 0)


def describe(b, p: Path, sheet: Path) -> dict:
    """Three moments of the clip on one picture, in the words of the AI."""
    doing.say("Looking at your extra clip", p.name)
    sec = seconds(p)
    sheet.parent.mkdir(parents=True, exist_ok=True)
    pick = "+".join(f"between(t,{sec * k:.2f},{sec * k + 0.2:.2f})*lt(selected_n,{i + 1})" for i, k in enumerate((0.15, 0.5, 0.85)))
    r = subprocess.run([ffmpeg.require("ffmpeg"), "-v", "error", "-y", "-i", str(p), "-vf", f"select='{pick}',scale=448:448:force_original_aspect_ratio=decrease,pad=448:448:-1:-1,tile=3x1", "-frames:v", "1", "-fps_mode", "vfr", str(sheet)],
                       capture_output=True, creationflags=ffmpeg._CREATE_NO_WINDOW)
    if r.returncode or not sheet.is_file():
        return {"seconds": sec, "what": "", "usable": False}
    form = {"type": "object", "additionalProperties": False, "required": ["what", "usable"], "properties": {"what": {"type": "string", "maxLength": 220}, "usable": {"type": "boolean"}}}
    d = b.ask("You log footage for a video editor.", "Three moments of one clip, left to right. In one sentence: what is seen, concretely? usable is false when it is black, badly blurred or shows nothing.", schema=form, images=[sheet], heat=0.1, most=200)
    return {"seconds": sec, **d}


WHERE = """You are a video editor. The speaker is seen all the time; extra clips can be shown over the voice. For each clip, find the one sentence during which seeing it makes sense because the sentence talks about that very thing or action.
Be strict: fits 9 to 10 when the clip shows what is being said, 7 to 8 when it clearly belongs to it, below 7 when the link is loose. Most clips fit no sentence well; then say so with a low number."""


def choose(b, S: list[Sentence], clips: list[dict]) -> list[tuple[int, int, int]]:
    """(clip, sentence, how well it fits)"""
    use = [i for i, c in enumerate(clips) if c["usable"] and c["what"] and c["seconds"] >= SHORT]
    if not use or not S:
        return []
    form = {"type": "object", "additionalProperties": False, "required": ["places"], "properties": {"places": {"type": "array", "maxItems": len(use), "items": {
        "type": "object", "additionalProperties": False, "required": ["clip", "sentence", "fits"],
        "properties": {"clip": {"enum": [i + 1 for i in use]}, "sentence": {"type": "integer", "minimum": 1, "maximum": len(S)}, "fits": {"type": "integer", "minimum": 1, "maximum": 10}}}}}}
    doing.say("Finding where your extra clips fit")
    text = "SENTENCES\n" + "\n".join(f"{i + 1}. {s.text}" for i, s in enumerate(S)) + "\n\nCLIPS\n" + "\n".join(f"{i + 1}. {clips[i]['what']}" for i in use)
    try:
        return [(q["clip"] - 1, q["sentence"] - 1, q["fits"]) for q in b.ask(WHERE, text, schema=form, heat=0.2, most=60 * len(use) + 100)["places"]]
    except (ValueError, KeyError, OSError) as e:
        log.warning("the AI could not place the extra clips: %s", e)
        return []


def place(S: list[Sentence], want: list[tuple[int, int, int]], taken: list[Moment], clips: list[dict]) -> list[Insert]:
    """The good ones, on their sentences, never over a graphic, each clip once and one per sentence."""
    out: list[Insert] = []
    used: set[int] = set()
    for c, s, fits in sorted(want, key=lambda q: -q[2]):
        a = max(S[s].a - 0.05, FACE_FIRST)
        z = min(S[s].b + 0.15, a + LONG, a + clips[c]["seconds"] - 0.1)
        if s + 1 < len(S):
            z = min(z, S[s + 1].a)
        nxt = min([m.a for m in taken if m.a >= a] + [i.a for i in out if i.a >= a], default=None)
        if nxt is not None and nxt - z < GLIMPSE and nxt - a < clips[c]["seconds"] - 0.1:
            z = nxt
        if fits < FITS or c in used or z - a < SHORT or any(a < m.b - 0.02 and z > m.a + 0.02 for m in [*taken, *out]):
            continue
        used.add(c)
        out.append(Insert(round(a, 3), round(z, 3), c, round(max(0.0, (clips[c]["seconds"] - (z - a)) / 2), 3)))
    return sorted(out, key=lambda i: i.a)
