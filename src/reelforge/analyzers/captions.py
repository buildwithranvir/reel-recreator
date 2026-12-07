"""Caption refinement: what OCR read -> the reel's captions.

OCR reads every letter in the picture (clock faces, keyboards, shop signs, app screens) and misses faint words.
Captions usually follow the speech / lyrics and keep to one or a few places, so:

  1. Match: each event is compared with the words spoken around it.
  2. Anchors: the places where speech-matched events cluster are where the captions sit.
  3. Sort: an event is a caption when it matches the speech, sits at an anchor, or stands next to a caption that is
     on screen with it. Text repeated at one place seconds apart is a handle / watermark (persistent). The rest is
     scene text: kept in OCRResult.scene, not rebuilt.
  4. Spelling: spaces OCR dropped come from the speech (or from common short words); letters are only changed on a
     shaky reading the speech agrees with (what is on screen wins: lyrics captions differ from what Whisper hears).
  5. Gaps: while an anchor shows nothing, it is read again enlarged and under several treatments (text blended with
     the picture inverts over bright areas); repeated confident readings become events.

Without a usable transcript only obvious junk (single characters, digits) is sorted out.
"""

from __future__ import annotations

import difflib
import logging
import re
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional, Sequence

import numpy as np

from ..models import BBox, ProbeResult, TextEvent

log = logging.getLogger(__name__)

SPEECH_OK = 0.75  # letters an event must share with the spoken words to count as spoken
TIME_SLACK = 0.9  # seconds between a word being said and shown
GAP_MIN_FRAMES = 3
GAP_CONF = 0.85

COMMON = set("""a i im ill ive the and but or so if of on in it its is to do be me my we he she you your they them this
that these those was were are am not no yes for from with what when where who why how all just like got get go gone can
could will would wont dont aint gonna wanna gotta here there now then up down out off over too more most much many some
one make made take took know knew think see saw say said tell told let give gave come came want need show ya bout about
at as by did has had have him her his our us been about even ever never read been""".split())


def key(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", s.lower())


def _ratio(a: str, b: str) -> float:
    return difflib.SequenceMatcher(None, a, b, autojunk=False).ratio() if a and b else 0.0


@dataclass
class _W:
    text: str
    key: str
    start: float
    end: float


def _words(transcript) -> list[_W]:
    if transcript is None:
        return []
    out = []
    for s in transcript.segments:
        for w in s.words:
            if key(w.text):
                out.append(_W(w.text.strip(), key(w.text), w.start, w.end))
    return out


def speech_run(text: str, start: float, end: float, words: Sequence[_W]) -> tuple[float, list[_W]]:
    """(similarity, words): the run of spoken words around [start, end] closest to `text`."""
    k = key(text)
    best: tuple[float, list[_W]] = (0.0, [])
    if not k:
        return best
    near = [i for i, w in enumerate(words) if w.end >= start - TIME_SLACK and w.start <= end + TIME_SLACK]
    for i in near:
        run = ""
        for j in range(i, min(len(words), i + 14)):
            run += words[j].key
            r = _ratio(k, run)
            if r > best[0]:
                best = (r, list(words[i:j + 1]))
            if len(run) > 1.6 * len(k) + 4:
                break
    return best


# ----------------------------------------------------------------------------- spelling

def respace(token: str, run: Sequence[_W]) -> str:
    """Put the word breaks of `run` into `token` (read without spaces) where the letters line up."""
    if len(run) < 2:
        return token
    pos = [i for i, c in enumerate(token) if c.isalnum()]  # letter -> position in token
    k, target = key(token), "".join(w.key for w in run)
    if len(pos) != len(k):
        return token
    amap: dict[int, int] = {}
    for a, b, n in difflib.SequenceMatcher(None, k, target, autojunk=False).get_matching_blocks():
        for d in range(n):
            amap[b + d] = a + d
    cuts, at = [], 0
    for w in run[:-1]:
        at += len(w.key)
        here = amap.get(at) if at in amap else (amap[at - 1] + 1 if at - 1 in amap else None)
        if here is not None and 0 < here < len(k):
            cuts.append(pos[here])
    out = token
    for c in sorted(set(cuts), reverse=True):
        if out[c - 1] != " " and out[c] != " ":
            out = out[:c] + " " + out[c:]
    parts = [key(t) for t in out.split()]
    if len(parts) == len(run):  # "lemme" is not "let me": every piece must look like the word said there
        for a, w in zip(parts, run):
            if not (a.startswith(w.key) or w.key.startswith(a) or _ratio(a, w.key) >= 0.75):
                return token
    return out


def split_lines(events: list[TextEvent]) -> list[TextEvent]:
    """One event per caption line: a block that builds up line by line is read as several overlapping blocks."""
    out: list[TextEvent] = []
    for e in events:
        ls = e.text.split(chr(10))
        if e.kind != "caption" or len(ls) < 2:
            out.append(e)
            continue
        for k, ln in enumerate(ls):
            b = BBox(x=e.bbox.x, y=e.bbox.y + e.bbox.h * k / len(ls), w=e.bbox.w, h=e.bbox.h / len(ls))
            out.append(e.model_copy(update={"id": f"{e.id}.{k}", "text": ln, "bbox": b, "lines": 1}))
    return out


def _same_place(a: BBox, b: BBox) -> bool:
    if a.iou(b) > 0.3:
        return True
    ix = min(a.x + a.w, b.x + b.w) - max(a.x, b.x)
    iy = min(a.y + a.h, b.y + b.h) - max(a.y, b.y)
    return ix > 0.6 * min(a.w, b.w) and iy > 0.5 * min(a.h, b.h)


def merge_repeats(events: list[TextEvent]) -> list[TextEvent]:
    """One event per text: the same words at the same place, read in pieces a moment apart."""
    out: list[TextEvent] = []
    for e in sorted(events, key=lambda e: e.start):
        o = next((o for o in out if o.kind == e.kind and key(o.text) == key(e.text) and e.start - o.end <= 0.35
                  and _same_place(o.bbox, e.bbox) and not any(  # "do what I do": another word stood there in between
                      x is not o and x is not e and o.end - 0.02 <= x.start and x.end <= e.start + 0.02
                      and x.bbox.iou(e.bbox) > 0.1 for x in events)), None)
        if o is None:
            out.append(e)
            continue
        o.end = max(o.end, e.end)
        o.samples += e.samples
        if e.bbox.w < 0.8 * o.bbox.w or (e.confidence > o.confidence and e.bbox.w < 1.2 * o.bbox.w):
            o.bbox, o.color = e.bbox, e.color  # a box of its own beats a line of a block's box
        o.confidence = max(o.confidence, e.confidence)
    return out


def merge_fragments(events: list[TextEvent], words: Sequence[_W]) -> list[TextEvent]:
    """A word the picture cuts up (blended over a busy background) is read as "agan", "aga", "gain": consecutive
    pieces of one spoken word at one place become that word."""
    def word_of(e: TextEvent) -> Optional[_W]:
        k = key(e.text)
        c = [(_ratio(k, w.key), w) for w in words if len(w.key) >= 4 and w.start - 1.5 <= e.end and w.end + 3 >= e.start]
        r, w = max(c, key=lambda q: q[0], default=(0.0, None))
        own, run = speech_run(e.text, e.start, e.end, words)
        if own >= 0.99 and (w is None or k != w.key):
            return None  # other words, read correctly
        return w if len(k) >= 2 and r >= 0.55 and len(k) <= len(w.key) + 1 else None

    out: list[TextEvent] = []
    for e in sorted(events, key=lambda e: e.start):
        w = word_of(e)
        o = next((o for o in reversed(out) if w is not None and e.start - o.end <= 1.0 and o.bbox.iou(e.bbox) > 0.15
                  and word_of(o) is not None and word_of(o).key == w.key
                  and not (key(o.text) == w.key and key(e.text) == w.key)), None)
        if o is None:
            out.append(e)
            continue
        if key(e.text) == w.key or (key(o.text) != w.key and e.bbox.w > o.bbox.w):
            o.bbox, o.color = e.bbox, e.color
        # the spoken spelling only when a piece was read that way; else the longest piece (captions misspell)
        o.text = max((o.text, e.text), key=lambda t: (key(t) == w.key, len(key(t))))
        o.end, o.samples = max(o.end, e.end), o.samples + e.samples
    return out


def split_common(token: str, vocab: set[str]) -> str:
    """'payme' -> 'pay me', 'anumber' -> 'a number': a token that is no known word but is two or three of them."""
    k = key(token)
    if k in vocab or len(k) < 3 or len(k) != len(token.rstrip("?!.,")):
        return token
    best: Optional[tuple[int, ...]] = None
    for i in range(1, len(k)):
        if k[:i] in vocab and k[i:] in vocab and (i > 1 or k[0] in "ai") and (len(k) - i > 1 or k[-1] in "ai"):
            if best is None or abs(i - len(k) / 2) < abs(best[0] - len(k) / 2):
                best = (i,)
    if best is None:
        for i in range(1, len(k) - 1):
            for j in range(i + 1, len(k)):
                parts = (k[:i], k[i:j], k[j:])
                if all(p in vocab and (len(p) > 1 or p in "ai") for p in parts):
                    best = best or (i, j)
    if best is None:
        return token
    out = token
    for c in reversed(best):
        out = out[:c] + " " + out[c:]
    return out


def _cased_like(src: str, words: Sequence[str]) -> str:
    letters = [c for c in src if c.isalpha()]
    if letters and all(c.isupper() for c in letters) and len(letters) > 1:
        return " ".join(words).upper()
    s = " ".join(w.strip(".,!?;:\"") for w in words)
    s = s.lower() if letters and letters[0].islower() else s
    return re.sub(r"\bi\b", "I", s) if "I" in src else s


def fix_spelling(line: str, start: float, end: float, words: Sequence[_W], vocab: set[str]) -> str:
    r, run = speech_run(line, start, end, words)
    k = key(line)
    if run and r >= 0.7:
        target = "".join(w.key for w in run)
        # one or two wrong letters in a long word ("CONFOSED"), or one dropped ("abutit"); anything else on screen
        # stands: captions are often spelt unlike what the recogniser hears ("lemme", "Nikey")
        same = len(k) == len(target) and sum(x != y for x, y in zip(k, target)) <= (2 if len(k) >= 8 else 1)
        dropped = len(k) + 1 == len(target) and k[0] == target[0] and k[-1] == target[-1]
        if k != target and len(k) >= 6 and (same or dropped) and any(key(t) not in vocab for t in line.split()):
            return _cased_like(line, [w.text for w in run])
        if len(line.split()) < len(run):
            line = " ".join(respace(line.replace(" ", ""), run).split()) if " " not in line else line
    return " ".join(split_common(t, vocab) for t in line.split())


# ----------------------------------------------------------------------------- sorting

@dataclass
class Anchor:
    cx: float
    cy: float
    h: float
    n: int


def _line_h(e: TextEvent) -> float:
    return e.bbox.h / max(1, e.lines)


def anchors_of(events: Sequence[TextEvent]) -> list[Anchor]:
    groups: list[list[TextEvent]] = []
    for e in events:
        cx, cy = e.bbox.x + e.bbox.w / 2, e.bbox.y + e.bbox.h / 2
        for g in groups:
            gx = float(np.median([o.bbox.x + o.bbox.w / 2 for o in g]))
            gy = float(np.median([o.bbox.y + o.bbox.h / 2 for o in g]))
            if abs(cx - gx) < 0.07 and abs(cy - gy) < 0.06:
                g.append(e)
                break
        else:
            groups.append([e])
    out = [Anchor(float(np.median([o.bbox.x + o.bbox.w / 2 for o in g])),
                  float(np.median([o.bbox.y + o.bbox.h / 2 for o in g])),
                  float(np.median([_line_h(o) for o in g])), len(g)) for g in groups]
    return sorted(out, key=lambda a: -a.n)


def _at(e: TextEvent, a: Anchor) -> bool:
    return (abs(e.bbox.x + e.bbox.w / 2 - a.cx) < 0.06 and abs(e.bbox.y + e.bbox.h / 2 - a.cy) < 0.05
            and 0.5 < _line_h(e) / max(a.h, 1e-6) < 1.9)


def _beside(e: TextEvent, o: TextEvent) -> bool:
    """e stands next to o and is on screen with it (or right after: a block that builds up word by word)."""
    if e.start > o.end + 0.25 or e.end < o.start - 0.25:
        return False
    lh = max(_line_h(e), _line_h(o))
    gx = max(0.0, max(e.bbox.x, o.bbox.x) - min(e.bbox.x + e.bbox.w, o.bbox.x + o.bbox.w))
    gy = max(0.0, max(e.bbox.y, o.bbox.y) - min(e.bbox.y + e.bbox.h, o.bbox.y + o.bbox.h))
    return gx < 0.6 * lh and gy < 0.6 * lh and 0.35 < _line_h(e) / max(_line_h(o), 1e-6) < 3.5


def _wordlike(t: str) -> bool:
    k = key(t)
    a = sum(c.isalpha() for c in t)
    return len(k) >= 2 and a >= 0.7 * len(t.replace(" ", "").replace("\n", "")) and bool(re.search(r"[aeiouy]", k))


def sort_events(events: Sequence[TextEvent], words: Sequence[_W]) -> tuple[list[TextEvent], list[TextEvent],
                                                                           list[Anchor]]:
    """(captions + persistent, scene text, anchors)"""
    usable = len(words) >= 4
    pers = [e for e in events if e.kind == "persistent" and _wordlike(e.text)]
    caps = [e for e in events if e.kind != "persistent"]
    if not usable:
        keep = [e for e in caps if any(_wordlike(t) for t in e.text.split())]
        return pers + keep, [e for e in events if e not in keep and e not in pers], anchors_of(keep)
    said: list[TextEvent] = []
    for e in caps:
        k = key(e.text)
        r, _run = speech_run(e.text, e.start, e.end, words)
        if (len(k) >= 3 and r >= SPEECH_OK) or (len(k) == 2 and r == 1.0):
            said.append(e)
    # a place counts when several spoken words, or a long spoken line, were shown there
    anchors = [a for a in anchors_of(said) if a.n >= 3 or any(_at(e, a) and len(key(e.text)) >= 9 for e in said)]
    keep: list[TextEvent] = []
    for e in caps:
        at = any(_at(e, a) for a in anchors)
        k = key(e.text)
        if e in said and (at or len(k) >= 4 or any(_beside(e, o) for o in said if o is not e)):
            keep.append(e)
        elif at and (_wordlike(e.text) or k in ("i", "a")):
            keep.append(e)
    grown = True
    while grown:  # words set beside a caption (big / script words that the speech does not match letter by letter)
        grown = False
        for e in caps:
            if e not in keep and _wordlike(e.text) and len(key(e.text)) >= 2 and "\n" not in e.text and any(
                    _beside(e, o) for o in keep):
                r, _run = speech_run(e.text, e.start, e.end, words)
                if r >= 0.5 and len(key(e.text)) >= 3:
                    keep.append(e)
                    grown = True
    by_text: dict[str, list[TextEvent]] = defaultdict(list)
    for e in caps:
        if e not in keep and _wordlike(e.text) and len(key(e.text)) >= 5:
            by_text[key(e.text)].append(e)
    for es in by_text.values():  # a handle seen on and off at one place
        if len(es) >= 2 and max(e.start for e in es) - min(e.start for e in es) >= 2.0 and all(
                e.bbox.iou(es[0].bbox) > 0.5 for e in es):
            keep.append(es[0].model_copy(update={"kind": "persistent", "start": min(e.start for e in es),
                                                 "end": max(e.end for e in es),
                                                 "samples": sum(e.samples for e in es)}))
    ids = {e.id for e in keep} | {e.id for e in pers}
    return pers + keep, [e for e in events if e.id not in ids], anchors


# ----------------------------------------------------------------------------- gaps

def treatments(crop: np.ndarray, before: Optional[np.ndarray]) -> list[np.ndarray]:
    """Versions of an RGB crop in which faint or blended text may stand out."""
    import cv2

    z = cv2.resize(crop, None, fx=2, fy=2, interpolation=cv2.INTER_CUBIC)
    out = [z]
    g = cv2.cvtColor(z, cv2.COLOR_RGB2GRAY)
    out.append(cv2.cvtColor(cv2.createCLAHE(4.0, (4, 4)).apply(g), cv2.COLOR_GRAY2RGB))
    # difference from the local background, any colour direction: text that inverts the picture reads as one shade
    k = max(3, (z.shape[0] // 3) | 1)
    bg = cv2.medianBlur(z, min(k, 99))
    d = np.abs(z.astype(np.int16) - bg).max(axis=2).astype(np.float32)
    d = np.clip(d / max(20.0, float(np.percentile(d, 99))) * 255, 0, 255).astype(np.uint8)
    out.append(cv2.cvtColor(255 - d, cv2.COLOR_GRAY2RGB))
    if before is not None and before.shape == crop.shape:  # what changed since the anchor last showed nothing
        t = np.abs(crop.astype(np.int16) - before).max(axis=2).astype(np.float32)
        if np.median(t) < 12:
            t = np.clip(t / max(25.0, float(np.percentile(t, 99))) * 255, 0, 255).astype(np.uint8)
            out.append(cv2.cvtColor(cv2.resize(255 - t, (z.shape[1], z.shape[0]), interpolation=cv2.INTER_CUBIC),
                                    cv2.COLOR_GRAY2RGB))
    return out


def read_gaps(video: Path, probe: ProbeResult, kept: list[TextEvent], anchors: Sequence[Anchor], words: Sequence[_W],
              engine: Callable) -> list[TextEvent]:
    """Events found by re-reading each main anchor on the frames where it shows no caption."""
    from ..frames import iter_frames
    from .ocr import dominant_text_color

    W, H, fps, n = probe.width, probe.height, probe.fps, probe.frame_count
    plans = []
    for a in [a for a in anchors if a.n >= 4][:2]:
        busy = np.zeros(n + 1, bool)
        for e in kept:  # a block beside the anchor means the caption is elsewhere just then
            busy[max(0, int(round(e.start * fps))):max(0, int(round(e.end * fps)))] = True
        free, f = [], 0
        while f < n:
            if busy[f]:
                f += 1
                continue
            g = f
            while g < n and not busy[g]:
                g += 1
            if g - f >= GAP_MIN_FRAMES:
                free.append((f, g))
            f = g
        hw = 0.22
        x0, x1 = int(max(0, a.cx - hw) * W), int(min(1, a.cx + hw) * W)
        y0, y1 = int(max(0, a.cy - 1.3 * a.h) * H), int(min(1, a.cy + 1.3 * a.h) * H)
        plans.append((a, free, (x0, y0, x1, y1)))
    want = {f for _a, free, _b in plans for s, e in free for f in range(s, e)}
    if not want:
        return []
    hits: dict[int, list[tuple[int, str, float, BBox, str]]] = defaultdict(list)
    before: dict[int, np.ndarray] = {}
    for fi, img in enumerate(iter_frames(Path(video), W, H)):
        if fi not in want:
            continue
        for pi, (a, free, (x0, y0, x1, y1)) in enumerate(plans):
            if not any(s <= fi < e for s, e in free):
                continue
            crop = img[y0:y1, x0:x1]
            got: dict[str, tuple[float, BBox]] = {}
            for v in treatments(crop, before.get(pi)):
                for d in engine(v):
                    k = key(d.text)
                    if not k or d.conf < 0.6:
                        continue
                    b = BBox(x=(x0 + d.box.x * (x1 - x0)) / W, y=(y0 + d.box.y * (y1 - y0)) / H,
                             w=d.box.w * (x1 - x0) / W, h=d.box.h * (y1 - y0) / H)
                    if abs(b.x + b.w / 2 - a.cx) > 0.06 or not 0.45 < b.h / a.h < 1.9:
                        continue
                    r, run = speech_run(d.text, fi / fps, fi / fps, words)
                    sure = (r >= 0.8 and len(k) >= 3) or (r == 1.0 and d.conf >= 0.8) or (
                        d.conf >= GAP_CONF and _wordlike(d.text) and len(k) >= 3)
                    if sure and (d.text not in got or d.conf > got[d.text][0]):
                        got[d.text] = (d.conf + (0.3 if r >= 0.8 else 0.0), b)
            if got:
                t, (c, b) = max(got.items(), key=lambda kv: kv[1][0])
                hits[pi].append((fi, t, c, b, dominant_text_color(img, b)))
            else:
                before[pi] = crop.copy()
    out: list[TextEvent] = []
    for pi, hs in hits.items():
        runs: list[list[tuple[int, str, float, BBox, str]]] = []
        for h in hs:
            if runs and h[0] - runs[-1][-1][0] <= 4 and _ratio(key(h[1]), key(runs[-1][-1][1])) >= 0.6:
                runs[-1].append(h)
            else:
                runs.append([h])
        for r_ in runs:
            votes: dict[str, float] = defaultdict(float)
            for h in r_:
                votes[key(h[1])] += h[2]
            win = max(votes, key=lambda q: votes[q])
            best = max((h for h in r_ if key(h[1]) == win), key=lambda h: h[2])
            s, e = r_[0][0] / fps, (r_[-1][0] + 1) / fps
            spoken = speech_run(best[1], s, e, words)[0] >= 0.8
            if len(r_) < (2 if spoken else 3):
                continue
            # the tail of a neighbouring caption is that caption, not a new one
            near = [o for o in kept if o.start - 0.2 <= e and o.end + 0.2 >= s
                    and _ratio(key(o.text), win) >= 0.6]
            if near:
                o = near[0]
                o.start, o.end = round(min(o.start, s), 3), round(max(o.end, e), 3)
                continue
            out.append(TextEvent(id=f"gap{pi}{r_[0][0]:05d}", text=best[1], start=round(s, 3), end=round(e, 3),
                                 bbox=best[3], color=best[4], font_px=round(best[3].h * H, 1), lines=1, kind="caption",
                                 confidence=round(min(0.9, best[2]), 3), samples=len(r_)))
    return out


# ----------------------------------------------------------------------------- second opinion

_second: list = []


def second_reader() -> Optional[Callable[[np.ndarray], tuple[str, float]]]:
    """Reads one line image with PP-OCRv5's large model (RapidOCR, optional), or None. Too slow for every frame."""
    if not _second:
        try:
            from rapidocr import LangRec, ModelType, OCRVersion, RapidOCR

            from ..paths import models_dir

            eng = RapidOCR(params={"Global.log_level": "error", "Global.use_cls": False,
                                   "Global.model_root_dir": str(models_dir() / "rapidocr"),
                                   "Rec.ocr_version": OCRVersion.PPOCRV5, "Rec.model_type": ModelType.SERVER,
                                   "Rec.lang_type": LangRec.CH})

            def read(img: np.ndarray) -> tuple[str, float]:
                o = eng(img[:, :, ::-1].copy(), use_det=False, use_cls=False, use_rec=True)
                t = "".join(c for c in (o.txts or ("",))[0] if ord(c) < 0x250)
                return t.strip(), float((o.scores or (0.0,))[0])

            _second.append(read)
        except Exception as exc:
            log.info("no second reader (%s)", exc)
            _second.append(None)
    return _second[0]


def recheck(kept: list[TextEvent], words: Sequence[_W], video: Path, probe: ProbeResult) -> int:
    """Read doubtful one-line captions again with the second reader. Its reading replaces the first when it is what is
    being said there and the first is not, or when it reads the same confident word on most of the frames."""
    from .textstyle import grab_frames

    read = second_reader()
    W, H, fps = probe.width, probe.height, probe.fps
    todo = []
    for e in kept:
        if e.kind != "caption" or e.lines > 1:
            continue
        r, _run = speech_run(e.text, e.start, e.end, words)
        if r < 1.0:
            fs = sorted({min(probe.frame_count - 1, max(0, int((e.start + q * (e.end - e.start)) * fps)))
                         for q in (0.25, 0.5, 0.75)})
            todo.append((e, r, fs))
    if read is None or not todo:
        return 0
    frames = grab_frames(Path(video), W, H, sorted({f for _e, _r, fs in todo for f in fs}))
    n = 0
    for e, r, fs in todo:
        lh, got = e.bbox.h * H, []
        for f in fs:
            img = frames.get(f)
            if img is None:
                continue
            x0, x1 = int(max(0, e.bbox.x * W - 0.35 * lh)), int(min(W, (e.bbox.x + e.bbox.w) * W + 0.35 * lh))
            y0, y1 = int(max(0, e.bbox.y * H - 0.12 * lh)), int(min(H, (e.bbox.y + e.bbox.h) * H + 0.12 * lh))
            if x1 - x0 > 4 and y1 - y0 > 4:
                got.append(read(img[y0:y1, x0:x1]))
        best = None
        for t in {t for t, _c in got if key(t)}:
            cs = [c for u, c in got if key(u) == key(t)]
            r2, _run = speech_run(t, e.start, e.end, words)
            said = r2 >= 0.99 and len(key(t)) >= 2 and max(cs) >= 0.6 and _ratio(key(t), key(e.text)) >= 0.4
            agreed = len(cs) >= 2 and min(cs) >= 0.85 and r2 >= r + 0.1 and _wordlike(t)
            if len(key(t)) < 0.7 * len(key(e.text)):
                continue  # it saw only part of the line
            if (said or agreed) and (best is None or (r2, sum(cs)) > best[0]):
                best = ((r2, sum(cs)), t)
        if best and key(best[1]) != key(e.text):
            log.debug("second reader: %r -> %r", e.text, best[1])
            e.text = best[1]
            n += 1
    return n


# ----------------------------------------------------------------------------- main

def refine(events: Sequence[TextEvent], transcript, video: Path, probe: ProbeResult,
           engine: Optional[Callable] = None) -> tuple[list[TextEvent], list[TextEvent], str]:
    """(captions + persistent text, scene text, note)"""
    words = _words(transcript)
    vocab = COMMON | {w.key for w in words}
    kept, scene, anchors = sort_events([e.model_copy(deep=True) for e in events], words)
    found: list[TextEvent] = []
    if engine is not None and words and anchors:
        found = read_gaps(video, probe, kept, anchors, words, engine)
        kept += found
    rechecked = recheck(kept, words, video, probe) if engine is not None and words else 0
    changed = 0
    for e in kept:
        if e.kind == "persistent":
            continue
        lines = e.text.split("\n")
        if len(lines) > 1 and words:  # a block that swallowed scene text: keep the spoken lines
            lines = [ln for ln in lines if speech_run(ln, e.start, e.end, words)[0] >= SPEECH_OK] or lines
        new = "\n".join(fix_spelling(ln, e.start, e.end, words, vocab) for ln in lines)
        if new != e.text:
            log.debug("caption %r -> %r", e.text, new)
            e.text = new
            changed += 1
    kept = merge_repeats(merge_fragments(split_lines(kept), words))
    if words:  # a blink of two or three letters nobody says is a misread
        kept = [e for e in kept if e.kind != "caption" or len(key(e.text)) > 3 or e.end - e.start > 5.5 / probe.fps
                or speech_run(e.text, e.start, e.end, words)[0] >= 0.8]
    kept.sort(key=lambda e: (e.start, e.bbox.y))
    note = (f"Captions: {len(kept)} kept ({len(found)} found by re-reading gaps, {rechecked} corrected by a second reader, {changed} respaced or corrected from "
            f"the speech); {len(scene)} scene-text readings set aside.")
    return kept, scene, note
