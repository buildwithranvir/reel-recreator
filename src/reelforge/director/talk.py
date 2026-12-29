"""A talking reel made again: somebody speaks, a window below shows recordings, a title stands above, the subtitles mark what counts.

seen.py measured it. Here the user's lines get the recordings that fit what they say, the titles go with their recordings and are changed where the user
says something else, and the subtitles are set in the reel's letters. Order and moments follow the user's voice, never the clock of the reel."""
from __future__ import annotations

import logging
import re
import subprocess
from pathlib import Path

from .. import ffmpeg
from . import doing, pattern
from .direct import Sentence, sentences
from .listen import Said

log = logging.getLogger(__name__)
VERSION = 2
SHORT = 1.2      # seconds; a window is not opened for less
SLOWEST = 0.7    # a recording can be stretched to this speed, see borrow.py
MOST = 9         # words of a line that gets a recording of its own
LIFT = 0.15      # of the height: so far the speaker may be moved up to stay clear of the window
DOWN = 0.05      # and so far the window may move down


def things(K: dict) -> tuple[list[dict], dict]:
    """The windows and titles of seen.study as the things of a pattern, and the track of every window."""
    out, tracks = [], {}
    base = {"fill": 1.0, "come": "cut", "took": 0.0, "go": "cut", "colour": "#000000", "colour2": "", "across": False, "whole": False}
    for i, q in enumerate(K["windows"]):
        x0, y0, x1, y1 = q["box"]
        out.append(base | {"id": f"w{i + 1}", "a": round(q["a"], 3), "b": round(q["b"], 3), "x": x0, "y": y0, "w": x1 - x0, "h": y1 - y0, "round": q["round"], "calm": 0.5, "text": [], "pictures": [], "what": "app_screen", "name": "", "shows": ""})
        tracks[f"w{i + 1}"] = [[round(v, 4) for v in q["box"]]] * max(1, round((q["b"] - q["a"]) * 30))
    for i, q in enumerate(K["titles"]):
        out.append(base | q | {"id": f"k{i + 1}", "round": 0.0, "calm": 1.0, "bare": True, "come": "pop", "took": 0.17, "what": "text_card", "name": "", "shows": ""})
    return out, tracks


def _ask(b, *a, **k) -> dict | None:
    try:
        return b.ask(*a, **k)
    except (ValueError, KeyError, OSError) as e:
        log.warning("the AI gave no usable answer: %s", e)
        return None


_form = lambda **p: {"type": "object", "additionalProperties": False, "required": list(p), "properties": p}
_text = lambda n: {"type": "string", "maxLength": n}


def names(P: dict) -> list[str]:
    """Names of products as the reel writes them: a word with a capital in front of a number."""
    return list(dict.fromkeys(n for t in P["things"] for q in t["text"] for n in re.findall(r"\b([A-Z][A-Za-z]{2,})\s+\d+(?:\.\d+)?\b", q["t"])))


# ---- what it is ------------------------------------------------------------------------------------------------------
def during(P: dict, a: float, b: float) -> str:
    return " ".join(w for w, u, v in P["words"] if u < b and v > a)


def named(b, video: Path, P: dict, folder: Path) -> None:
    """What every recording shows, the titles read once more in a large picture, and whether somebody else opens the reel."""
    import cv2
    from rapidfuzz import fuzz
    W, H = P["size"]
    folder.mkdir(parents=True, exist_ok=True)

    def cut(at: float, x: float, y: float, w: float, h: float, name: str, side: int = 768) -> Path:
        f = pattern.frames(video, at, at + 0.04, W, H, 30)[0][max(0, round(y * H)):round((y + h) * H), max(0, round(x * W)):round((x + w) * W)]
        k = side / max(f.shape[:2])
        cv2.imwrite(str(folder / name), cv2.resize(f, None, fx=k, fy=k, interpolation=cv2.INTER_AREA if k < 1 else cv2.INTER_CUBIC))
        return folder / name
    L = P["things"]
    for n, t in enumerate(L):
        doing.say("Looking at what the reel shows", f"{n + 1} of {len(L)}")
        mid = (t["a"] + t["b"]) / 2
        if t["what"] == "app_screen":
            got = _ask(b, "You log the recordings an editor laid over a talking video. Say in a few plain words what one shows, so that somebody can choose it without seeing it: the thing itself, not the mood.",
                       f"Meanwhile the speaker says: {during(P, t['a'], t['b']) or 'nothing'}", schema=_form(shows=_text(120)), images=[cut(mid, t["x"], t["y"], t["w"], t["h"], f"{t['id']}.jpg")], heat=0.1, most=120)
            t["shows"] = (got or {}).get("shows", "")
        elif t["text"]:
            was = [q["t"] for q in t["text"]]
            got = _ask(b, "You read writing off a picture, exactly as it stands there: every letter, space, sign and number. Nothing is translated or corrected.", "A machine read these lines, with small mistakes in spaces and signs:\n" + "\n".join(was),
                       schema=_form(lines={"type": "array", "minItems": len(was), "maxItems": len(was), "items": _text(60)}), images=[cut(mid, t["x"] - 0.02, t["y"] - 0.01, t["w"] + 0.04, t["h"] + 0.02, f"{t['id']}.jpg")], heat=0.0, most=200)
            flat = lambda s: re.sub(r"\W", "", s.lower())
            for q, new in zip(t["text"], (got or {}).get("lines", [])):
                if fuzz.ratio(flat(q["t"]), flat(new)) > 88 and re.findall(r"\d", q["t"]) == re.findall(r"\d", new):
                    q["t"] = new.strip()
    o = P.get("opening")
    if o and o["cuts"]:
        a, c = cut(o["cuts"][0] / 2, 0, 0.3, 1, 0.7, "first.jpg", 512), cut((o["cuts"][0] + o["b"]) / 2 + 0.3, 0, 0.3, 1, 0.7, "then.jpg", 512)
        got = _ask(b, "You compare two pictures from one video.", "Do both pictures show the same person? Look at hair, beard, face and clothes.", schema=_form(same={"type": "boolean"}), images=[a, c], heat=0.0, most=20)
        o["guest"] = got is not None and not got["same"]


# ---- which recording to which line -----------------------------------------------------------------------------------
LAY = """You edit a short talking video. The user says about the same as an older REEL, in their own words, and its recordings are used again. For every line of the USER choose the recording that shows what the line is about, or 0 for none.
Lines that follow each other and belong together get the same recording, up to about its length. Where the line says what was said in the reel while a recording ran, take that one. "This", "such output", "like this" needs a recording that shows it.
About {share} of 10 lines have one: the viewer sees something new every few seconds. The very first line and the last request to the viewer may stay without. Show a recording a second time only when no other one fits. A recording that shows something the line does not speak of is worse than none."""


def short_lines(S: list[Sentence]) -> list[Sentence]:
    return [q for s in S for q in sentences(s.words, MOST)]


def lay(b, P: dict, S: list[Sentence], clock) -> list[dict]:
    """[{of: id of the recording, first, last: ids of the words between which it is seen}]"""
    W = [t for t in P["things"] if t["what"] == "app_screen"]
    R = short_lines(S)
    share = sum(t["b"] - t["a"] for t in W) / P["seconds"]
    got: list[int] = [0] * len(R)
    if b is not None:
        title = lambda t: " / ".join(q["t"] for k in P["things"] if k["what"] != "app_screen" and min(k["b"], t["b"]) - max(k["a"], t["a"]) > 0.4 for q in k["text"])
        doing.say("Choosing which recording of the reel fits which of your lines")
        x = _ask(b, LAY.format(share=round(10 * min(0.8, share + 0.1))), "RECORDINGS\n" + "\n".join(f"{i + 1}. {t['shows']} | title above it: {title(t) or 'none'} | said in the reel meanwhile: {during(P, t['a'], t['b'])} | {t['b'] - t['a']:.0f} seconds" for i, t in enumerate(W))
                 + "\n\nUSER\n" + "\n".join(f"{i + 1}. {s.text} ({s.b - s.a:.1f} s)" for i, s in enumerate(R)),
                 schema=_form(lines={"type": "array", "minItems": len(R), "maxItems": len(R), "items": _form(line={"type": "integer", "minimum": 1, "maximum": len(R)}, recording={"type": "integer", "minimum": 0, "maximum": len(W)})}), heat=0.1, most=30 * len(R) + 100)
        for q in (x or {}).get("lines", []):
            got[q["line"] - 1] = q["recording"]
    if not any(got):  # without the AI: where the reel shows them
        for i, t in enumerate(W):
            a, z = clock(t["a"]), clock(t["b"])
            for j, s in enumerate(R):
                if a is not None and z is not None and min(z, s.b) - max(a, s.a) > 0.5 * (s.b - s.a):
                    got[j] = i + 1
    out: list[dict] = []
    for i, (k, s) in enumerate(zip(got, R)):
        if not k:
            continue
        w = W[k - 1]
        room = (w["b"] - w["a"]) / SLOWEST + 0.4
        if out and out[-1]["of"] == w["id"] and out[-1]["line"] == i - 1 and s.b - out[-1]["a"] <= room:
            out[-1] |= {"last": s.words[-1].id.split("/")[0], "line": i}
        else:
            out.append({"of": w["id"], "first": s.words[0].id.split("/")[0], "last": s.words[-1].id.split("/")[0], "line": i, "a": s.a})
    return [{k: q[k] for k in ("of", "first", "last")} for q in out]


# ---- the titles ------------------------------------------------------------------------------------------------------
FIT = """Titles from an older video are used again over a new one. For each you get its lines and what the new speaker says while it is seen. Keep every line exactly as it is when it still fits. Change it only when it says something else than the new speaker: another action asked of the viewer, another tool, another number, another place to find something.
A new line is as short as the old one, in the same mix of languages, Hindi in English letters. Say nothing the speaker does not say. No dashes, no emoji."""


def find(words: str, W: list[Said]) -> tuple[Said, Said] | None:
    """Where these words are said, even if they were heard a little differently."""
    from rapidfuzz import fuzz
    flat = lambda s: re.sub(r"[^\w.]", "", s.lower()).strip(".")
    k = [flat(w) for w in words.split() if flat(w)]
    best = (0.0, None)
    for i in range(len(W) - len(k) + 1):
        q = [flat(w.text) for w in W[i:i + len(k)]]
        if [d for d in k if d[0].isdigit()] != [d for d in q if d[:1].isdigit()]:
            continue
        s = fuzz.ratio(" ".join(k), " ".join(q))
        if s > best[0]:
            best = (s, (W[i], W[i + len(k) - 1]))
    return best[1] if k and best[0] > 74 else None


def titles(P: dict, w: dict) -> list[dict]:
    """The titles that stand above a recording of the reel, in order."""
    return [k for k in P["things"] if k["what"] == "text_card" and min(k["b"], w["b"]) - max(k["a"], w["a"]) > 0.5 * min(k["b"] - k["a"], w["b"] - w["a"])]


ADDRESS = re.compile(r"\b[\w-]+\.(?:com|in|io|ai|dev|org|net|app)\b|@\w{3,}", re.I)


def foreign(T: list[dict], new: dict[str, list[str]], S: list[Sentence], loose: bool) -> dict[str, list[str]]:
    """Titles that would put somebody else's words into the speaker's mouth stay away: an address they do not name, and, when they speak about something else than the reel, numbers they do not say."""
    from .motion import numbers
    script = " ".join(s.text for s in S)
    known, out = numbers(script), {}
    for t in T:
        if t["what"] != "text_card":
            continue
        L = new.get(t["from"]) or [p["t"] for p in t["text"]]
        if loose and any(numbers(q) - known for q in L):
            out[t["from"]] = [""] * len(L)
        elif any((m := ADDRESS.search(q)) and not q.lstrip().startswith("@") and m[0].lower() not in script.lower() for q in L):
            keep = ["" if ADDRESS.search(q) else q for q in L]
            out[t["from"]] = keep
    return new | out


def fitted(b, P: dict, T: list[dict], S: list[Sentence]) -> dict[str, list[str]]:
    """id of a title in the new video -> its lines, only where something is changed."""
    L = [t for t in T if t["what"] == "text_card"]
    if b is None or not L:
        return {}
    say = lambda t: " ".join(w.text for s in S for w in s.words if w.a < t["b"] and w.b > t["a"] - 0.3)
    doing.say("Checking that the titles fit what you say")
    got = _ask(b, FIT, "\n\n".join(f"{i + 1}. Lines: " + " | ".join(q["t"] for q in t["text"]) + f"\n   Said: {say(t)}" for i, t in enumerate(L)) + "\n\nThe whole new script: " + " ".join(s.text for s in S),
               schema=_form(titles={"type": "array", "minItems": len(L), "maxItems": len(L), "items": _form(title={"type": "integer", "minimum": 1, "maximum": len(L)}, lines={"type": "array", "minItems": 1, "maxItems": 3, "items": _text(44)})}), heat=0.1, most=150 * len(L) + 150)
    out: dict[str, list[str]] = {}
    for q in (got or {}).get("titles", []):
        t = L[q["title"] - 1]
        was = [p["t"] for p in t["text"]]
        new = [re.sub(r"\s*[\u2013\u2014]\s*", " ", n).strip() for n in q["lines"]]
        if len(new) == len(was) and all(new) and new != was and all(len(n) <= max(14, 1.35 * len(o)) for n, o in zip(new, was)):
            out[t["from"]] = new
    script = " ".join(s.text for s in S)
    for t in L:  # a title that asks the viewer for something the speaker never asks for would be a false promise
        now = out.get(t["from"]) or [p["t"] for p in t["text"]]
        if not (odd := asks(" ".join(now)) - asks(script)):
            continue
        new = asked(b, now, script, say(t), odd)
        out[t["from"]] = new or [""] * len(now)
    return out


ASKS = {"comment": r"comments?", "follow": r"follow", "dm": r"dms?|inbox", "subscribe": r"subscribe", "bio": r"bio", "like": r"like (?:karo|kar do|this)", "share": r"share|send this|bhej\w*", "save": r"save"}


def asks(t: str) -> set[str]:
    """What the viewer is asked to do in these words."""
    return {k for k, q in ASKS.items() if re.search(rf"\b(?:{q})\b", t, re.I)}


def asked(b, now: list[str], script: str, here: str, odd: set[str]) -> list[str] | None:
    """The same title with what this speaker really asks for. None: nothing fitting was written."""
    most = [max(18, round(1.35 * len(q))) for q in now]
    bad = ""
    for _ in range(3):
        got = _ask(b, "You write the short title that stands over a talking video. Same language mix as the script, Hindi in English letters. No dashes, no emoji.",
                   f"The old title: {' | '.join(now)}\nIt asks the viewer to {', '.join(sorted(odd))}, which this speaker never says.\n\nThe script: {script}\n\nWhile the title is seen, the speaker says: {here}\n\nWrite the title again so that it says what is asked for in exactly these words, not in another part of the script. {len(now)} line{'s' if len(now) > 1 else ''}, at most {' and '.join(map(str, most))} letters.{bad}",
                   schema=_form(lines={"type": "array", "minItems": len(now), "maxItems": len(now), "items": _text(60)}), heat=0.3, most=200)
        new = [re.sub(r"\s*[\u2013\u2014]\s*", " ", q).strip() for q in (got or {}).get("lines", [])]
        if len(new) == len(now) and all(new) and all(len(q) <= m for q, m in zip(new, most)) and not asks(" ".join(new)) - asks(script):
            return new
        bad = f"\nNot usable: {' | '.join(new)}" if new else ""
    return None


# ---- everything at its moment ----------------------------------------------------------------------------------------
def placed(P: dict, spans: list[dict], W: list[Said], total: float, after: float = 0.0, down: float = 0.0, new: dict[str, list[str]] | None = None, brand: dict | None = None) -> list[dict]:
    """The recordings and titles of the reel at their moments in the user's video. after: the opening lasts until here. down: how far the windows move."""
    import json
    root = lambda w: w.id.split("/")[0]
    at = {}
    for w in W:
        at.setdefault(root(w), [w.a, w.b])[1] = w.b
    by = {t["id"]: t for t in P["things"]}
    out, count = [], {}
    copy = lambda t, a, b, name: json.loads(json.dumps(t)) | {"a": round(a, 3), "b": round(b, 3), "from": name, "of": t["id"]}

    def name(i: str) -> str:
        count[i] = count.get(i, 0) + 1
        return i if count[i] == 1 else f"{i}x{count[i]}"
    L = []
    for q in spans:
        if q["first"] not in at or q["last"] not in at or q["of"] not in by:  # the line was taken out
            continue
        w = by[q["of"]]
        a, b = max(after, at[q["first"]][0] - 0.05), min(total, at[q["last"]][1] + 0.12)
        L.append([a, min(b, a + (w["b"] - w["a"]) / SLOWEST + 0.4), w])
    for p, q in zip(L, L[1:]):  # a glimpse of the speaker between two windows would only flicker
        p[1] = q[0] if -5 < q[0] - p[1] < 0.55 else p[1]
    for a, b, w in L:
        if b - a < SHORT * 0.7:
            continue
        out.append(copy(w, a, b, name(w["id"])) | {"y": w["y"] + down, "down": down})
        T = titles(P, w)
        k = (b - a) / max(0.1, w["b"] - w["a"])
        for i, t in enumerate(T):
            u = a if not i else a + max(0.0, t["a"] - w["a"]) * k
            v = b if i + 1 == len(T) else a + (T[i + 1]["a"] - w["a"]) * k
            if v - u > 0.7:
                out.append(copy(t, u, v, name(t["id"])))
    used = {t["of"] for t in out}
    busy = [(t["a"], t["b"]) for t in out]
    loose: list[dict] = []
    for t in P["things"]:  # titles without a window: a name that stands there when it is said
        if t["what"] != "text_card" or t["id"] in used or any(t in titles(P, w) for w in P["things"] if w["what"] == "app_screen"):
            continue
        q = find(" ".join(p["t"] for p in t["text"]), W)
        if q and q[0].a >= after - 0.1:
            loose.append(copy(t, max(after, q[0].a - 0.05), q[0].a + max(1.6, t["b"] - t["a"]), name(t["id"])))
    if loose:  # names that came one after the other in the reel leave together
        end = max(t["b"] for t in loose)
        for t in loose:
            t["b"] = min([total, end if end - t["a"] < 6 else t["b"], *(a for a, _ in busy if a > t["a"])])
    out += [t for t in loose if t["b"] - t["a"] > 0.6 and not any(a < t["b"] - 0.05 and b > t["a"] + 0.05 for a, b in busy)]
    for t in out:
        for p, n in zip(t["text"], (new or {}).get(t["from"], [])):
            p["t"] = n
            p["free"] = min(1.0, p["w"]) if t["pictures"] else min(0.94 / t["w"], p["w"] * 1.35)
        for p in t["text"]:
            if p["t"].lstrip().startswith("@"):
                p["t"] = (brand or {}).get("handle") or ""
        t["text"] = [p for p in t["text"] if p["t"]]
    out = [t for t in out if any((new or {}).get(t["from"], ["x"]))]  # nothing fitting was found for it: it stays away as a whole
    return sorted([t for t in out if t["what"] == "app_screen" or t["text"] or t["pictures"]], key=lambda t: t["a"])


# ---- the subtitles ---------------------------------------------------------------------------------------------------
LOUD = """In the subtitles of a short video some words stand in colour: the ones a viewer must catch without listening. Names of tools and products with their number, the thing that is promised, the strongest claim. One to three words in a row that belong together, never a whole sentence, never filler like "ye", "to", "hai" alone.
Give for each the number of the line and the words exactly as they are written there."""


SMALL = set("aur ya to hai hain ho na ye yeh wo woh ka ki ke ko se pe par mein me bhi hi wala wale waale wali waali and or the a an of is to in on it this that".split())


def loud(b, S: list[Sentence], often: float) -> list[str]:
    """ids of the words that stand in the second colour. often: how large a part of the subtitles has it in the reel."""
    if not often:
        return []
    R = short_lines(S)
    want = max(3, round(often * len(R) * 1.9))
    got = _ask(b, LOUD, f"Choose about {want}, spread over the whole video.\n\n" + "\n".join(f"{i + 1}. {s.text}" for i, s in enumerate(R)), heat=0.2, most=60 * want + 150,
               schema=_form(marks={"type": "array", "minItems": min(3, want), "maxItems": want + 2, "items": _form(line={"type": "integer", "minimum": 1, "maximum": len(R)}, words=_text(40))})) if b is not None else None
    out: list[str] = []
    for q in (got or {}).get("marks", []):
        s = R[q["line"] - 1]
        if len(q["words"].split()) <= 4 and (f := find(q["words"], s.words)):
            i, j = s.words.index(f[0]), s.words.index(f[1])
            out += [w.id for w in s.words[i:j + 1] if re.sub(r"\W", "", w.text.lower()) not in SMALL]
    for s in R:  # names with a number always
        out += [w.id for p, q in zip(s.words, s.words[1:]) if re.match(r"\d", q.text) and p.text[:1].isupper() for w in (p, q)]
    return list(dict.fromkeys(out))


def rows(look: dict, L: list[Said], marked: set[str], windows: list[tuple[float, float]], stage: tuple[float, float] | None = None, down: float = 0.0) -> list[dict]:
    """The user's words as the reel writes them: a few at a time, what counts in colour and by itself, higher while a window is open."""
    from PIL import ImageFont

    from ..paths import models_dir
    from . import captions, like
    from .polish import SANS
    font = look["font"] if captions.spells(look["font"], " ".join(w.text for w in L)) else SANS
    f = ImageFont.truetype(str(models_dir() / "fonts" / "google" / f"{font}.ttf"), 200)

    def text(q: list[Said]) -> str:
        s = " ".join(w.text for w in q).strip()
        s = s if look["stops"] else re.sub(r"[.,;:!?\u0964]+(?=\s|$)", "", s)
        return s.upper() if look["case"] == "upper" else s
    wide = lambda q: f.getlength(text(q)) / 200 * look["size"] / look["ratio"]
    room = min(0.86, max(look["wide"], 0.4) * 1.12)
    R: list[tuple[list[Said], bool]] = []
    for s in sentences(L):
        runs: list[tuple[list[Said], bool]] = []
        for w in s.words:
            m = w.id.split("/")[0] in marked
            if runs and runs[-1][1] == m:
                runs[-1][0].append(w)
            else:
                runs.append(([w], m))
        for i, (q, m) in enumerate(runs):  # one small word left alone goes with its neighbour
            if not m and len(q) == 1 and len(text(q)) <= 3 and i + 1 < len(runs) and not runs[i + 1][1] and wide([*q, *runs[i + 1][0]]) < room:
                runs[i + 1][0].insert(0, q[0])
                q.clear()
        for q, m in runs:
            n = max(1, -(-len(q) // max(2, look["words"] + 1)))
            while n < len(q) and any(wide(p) > room for p in like.parts(q, n)):
                n += 1
            R += [(p, m) for p in like.parts(q, n) if p]
    out = []
    for i, (q, m) in enumerate(R):
        t = text(q)
        if not t:
            continue
        nxt = R[i + 1][0][0].a if i + 1 < len(R) else q[-1].b + 0.4
        a, b = q[0].a, max(q[0].a + 0.12, nxt if nxt - q[-1].b < 0.7 else q[-1].b + 0.35)
        mid = (a + min(b, q[-1].b)) / 2
        on = stage and mid < stage[0]
        y = stage[1] if on else look["beside"] + down if look.get("beside") and any(u - 0.05 <= mid < v for u, v in windows) else look["y"]
        k = 1.45 if on and m and len(t) < 12 else 1.0
        out.append({"line": t, "a": round(a, 3), "b": round(b, 3), "font": font, "size": look["size"] * min(k, 0.9 / max(0.01, wide(q))), "ink": look["accent"] if m and look["accent"] else look["colour"], "x": look["x"], "y": round(y, 4)})
    return out


# ---- the opening -----------------------------------------------------------------------------------------------------
def guest(video: Path, o: dict, size: tuple[int, int], out: Path) -> tuple[Path, float]:
    """The part of the reel in which somebody else speaks, unchanged, up to the cut to its maker."""
    long = round((o["cuts"][0] - 0.35) * 30) / 30
    if not out.is_file():
        out.parent.mkdir(parents=True, exist_ok=True)
        half = out.with_name(out.stem + ".part.mp4")
        ffmpeg.ffmpeg(["-i", str(video), "-t", f"{long:.3f}", "-an", "-vf", f"fps=30,scale={size[0]}:{size[1]}:flags=lanczos,setsar=1", "-c:v", "libx264", "-crf", "14", "-preset", "veryfast", "-pix_fmt", "yuv420p", str(half)], what="the opening of the reel")
        half.replace(out)
    return out, long


def sound(video: Path, long: float, rate: int):
    import numpy as np
    r = subprocess.run([ffmpeg.require("ffmpeg"), "-v", "error", "-i", str(video), "-t", f"{long:.3f}", "-vn", "-ac", "1", "-ar", str(rate), "-f", "f32le", "-"], capture_output=True, creationflags=ffmpeg._CREATE_NO_WINDOW)
    x = np.frombuffer(r.stdout, np.float32)[:round(long * rate)].copy()
    n = min(len(x) // 2, rate // 50)
    if n:
        x[-n:] *= np.linspace(1, 0, n)
    return np.pad(x, (0, max(0, round(long * rate) - len(x))))


def above(video: Path, P: dict, size: tuple[int, int], long: float, out: Path) -> Path | None:
    """What runs above the head in the opening: the recording as it is seen in its window, where nothing is written over it, as wide as the picture."""
    k = (P.get("opening") or {}).get("film")
    if k is None:
        return None
    t = next(t for t in P["things"] if t["id"] == f"w{k + 1}")
    if not out.is_file():
        out.parent.mkdir(parents=True, exist_ok=True)
        W, H = P["size"]
        rim = 0.032 * W  # without the frame of the window and its round corners
        x, y, w, h = t["x"] * W + rim, t["y"] * H + rim, t["w"] * W - 2 * rim, t["h"] * H - 2 * rim
        slow = max(1.0, long / max(0.1, t["b"] - t["a"] - 0.1))
        half = out.with_name(out.stem + ".part.mp4")
        ffmpeg.ffmpeg(["-ss", f"{t['a']:.3f}", "-t", f"{t['b'] - t['a'] - 0.05:.3f}", "-i", str(video), "-an", "-vf", f"crop={w:.0f}:{h:.0f}:{x:.0f}:{y:.0f},setpts={slow:.3f}*PTS,fps=30,scale={size[0]}:-2:flags=lanczos,setsar=1,tpad=stop_mode=clone:stop_duration=2", "-t", f"{long + 0.2:.3f}",
                       "-c:v", "libx264", "-crf", "14", "-preset", "veryfast", "-pix_fmt", "yuv420p", str(half)], what="the recording above the opening")
        half.replace(out)
    return out


def rooms(P: dict, face: tuple[float, float], tall: float) -> tuple[float, float]:
    """(how far the speaker moves up, how far the windows move down), so that neither window nor subtitle lies over the mouth. Nothing when there is room."""
    W = [t for t in P["things"] if t["what"] == "app_screen"]
    if not W or not tall:
        return 0.0, 0.0
    top = min(t["y"] for t in W)
    look = P["captions"] or {}
    first = look["beside"] - 0.75 * look["size"] if look.get("beside") else top
    chin = face[1] + 0.5 * tall
    up = min(LIFT, max(0.0, chin + 0.012 - first), max(0.0, face[1] - 0.95 * tall - 0.02))  # the hair stays in the picture
    low = max(t["y"] + t["h"] for t in W)
    return round(up, 4), round(min(DOWN, max(0.0, chin - up + 0.008 - first), max(0.0, 0.93 - low)), 4)
