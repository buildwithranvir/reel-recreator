"""Recreate a reel with the user's own clips, from start to finish. Used by the web API and `reelforge remake`.

out/<reel>-remake/  analysis/*.json (kept: a second run reuses them)  plan.json (the edit, editable)  final.mp4
                    render/ (layers, and draft/<name>: the CapCut project)
"""
from __future__ import annotations

import json
import logging
import re
import shutil
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

import numpy as np

from .. import ffmpeg
from ..device import detect_device, free_gpu_memory
from ..errors import ReelForgeError
from ..ingest import check_video_file, import_local, reel_id_for
from ..models import BeatsResult, CutsResult, OCRResult, ProbeResult, StemsResult, TranscriptResult
from ..paths import OutputLayout, configure_model_cache, reelforge_home
from ..pipeline import EventFn, RunResult, _Ctx, _load, _save
from ..probe import normalize_cfr, probe

log = logging.getLogger(__name__)
_mending = threading.Lock()
EDIT = ["clips", "voice", "plan", "check", "render", "capcut"]
PHASES = {"study": ["import", "cuts", "study", "stems", "speech", "texts", "ocr"], "edit": EDIT, "render": ["render", "capcut"],
          "ask": ["ask", *EDIT]}  # take the reel apart; make the edit; make it again after changes by hand; do what the user asked for in words
LABELS = {"import": "Opening the reel", "cuts": "Finding every cut", "stems": "Separating the vocals", "speech": "Listening to the words",
          "texts": "Looking who is seen and what is written", "ocr": "Reading the captions", "ask": "Reading your request", "voice": "Listening to your clips", "study": "Measuring zooms and transitions", "clips": "Watching your clips",
          "plan": "Planning the edit", "check": "Checking its own work", "render": "Editing the video", "capcut": "Building the CapCut project"}


@dataclass
class RemakeOptions:
    source: str
    out_root: Path = Path("out")
    clips: list[str] = field(default_factory=list)  # clip ids; empty = all of them
    effects: Optional[bool] = None  # None: what suits this reel
    captions: Optional[bool] = None
    sound: str = ""  # mine | reel | "": what suits this reel
    name: str = ""
    phase: str = "study"
    assign: dict[str, list[str]] = field(default_factory=dict)  # shot-list row -> clip ids, or ["reel"]: the reel's own clip, ["mine"]: any of the user's
    slots: Optional[dict] = None  # {shot: {clip, start}}: the clips the user put on the timeline; every other shot stays the reel's own


def options_dict(o: RemakeOptions) -> dict[str, Any]:
    return {"kind": "remake", "source": o.source, "out_root": str(o.out_root), "clips": o.clips, "effects": o.effects,
            "captions": o.captions, "sound": o.sound, "name": o.name, "phase": o.phase, "assign": o.assign, "slots": o.slots}


def captions_of(ocr: Optional[OCRResult], pic, n: int, fps: float) -> tuple[list[dict], list[dict]]:
    """(captions in the picture, lines that stay up). Positions are 0..1 of the picture / of the frame."""
    events, fixed = [], []
    for e in ocr.events if ocr else []:
        t = " ".join(e.text.split())
        if not any(c.isalnum() for c in t) or "@" in t:
            continue
        x, y = e.bbox.x + e.bbox.w / 2, e.bbox.y + e.bbox.h / 2
        a, b = round(e.start * fps), min(n, round(e.end * fps))
        lines = [q.strip() for q in e.text.split("\n") if q.strip()]
        lh = e.bbox.h / max(1, len(lines))
        for i, q in enumerate(lines):
            yy = e.bbox.y + lh * (i + .5)
            if e.end - e.start > .6 * n / fps:
                fixed.append(dict(t=q, a=a, b=b, x=x, y=yy, h=lh))
            else:
                events.append(dict(t=q, a=a, b=b, x=(x - pic[0]) / pic[2], y=min(1.0, max(0.0, (yy - pic[1]) / pic[3])), h=lh / pic[3],
                                   color=e.color))
    return events, fixed


def mend(ocr: Optional[OCRResult], transcript: Optional[TranscriptResult]) -> Optional[OCRResult]:
    """Captions with the words that were misread (fancy letters, mostly) taken from the speech, and lines cut into words
    that arrive as they are said."""
    from ..analyzers.captions import COMMON, _words, key, speech_run

    from ..analyzers.wordfix import tidy, zipf

    words = _words(transcript)
    if ocr is None:
        return ocr
    ocr = ocr.model_copy(update={"events": tidy(ocr.events, words)})
    if not words:
        return ocr
    vocab = COMMON | {w.key for w in words}
    total = max(w.end for w in words)
    out = []
    for e in ocr.events:
        if e.end - e.start > .6 * total or len(e.text.splitlines()) > 1 or e.kind != "caption":
            out.append(e)
            continue
        got, run = speech_run(e.text, e.start, e.end, words)
        toks = e.text.split()
        bad = any(key(t) not in vocab for t in toks) and not all(len(key(t)) >= 6 and zipf(key(t)) >= 3 for t in toks)  # a long real word stays
        if run and (got >= .95 or got >= .6 and bad and len(key(e.text)) > 2):
            big = e.text.isupper()
            toks = [w.text.strip(".,!?;:\"") for w in run]
            toks = [t.upper() if big else t if t.startswith("I'") or t == "I" else t.lower() for t in toks]
            starts = [min(max(w.start, e.start), e.end - .08) for w in run]
        else:
            starts = [e.start + (e.end - e.start) * .5 * k / len(toks) for k in range(len(toks))]
        if len(toks) == 1 or len(toks) > 6 or e.end - e.start < .35:
            toks, starts = [" ".join(toks)], [e.start]
        starts[0], at, n = e.start, 0, sum(len(t) + 1 for t in toks)
        for t, a in zip(toks, starts):
            w = e.model_copy(deep=True)
            w.text, w.start = t, a
            w.bbox.x, w.bbox.w = e.bbox.x + e.bbox.w * at / n, e.bbox.w * len(t) / n
            at += len(t) + 1
            same = next((o for o in out if key(o.text) == key(t) and o.end > a - .1 and abs(o.bbox.y - w.bbox.y) < .2), None)
            if same:
                same.end = max(same.end, w.end)
            else:
                out.append(w)
    spoken = [w for w in words if any(key(e.text) == w.key and abs(e.start - w.start) < 1 for e in out)]
    if len(spoken) > .6 * len(words):  # the captions are the lyrics: a word in a gap was only not read
        sure = {(round(q.start, 2)): q.probability for s in transcript.segments for q in s.words}
        like = min((e for e in out if e.kind == "caption"), key=lambda e: abs(e.bbox.x + e.bbox.w / 2 - .5))
        for w in words:
            if len(w.key) > 2 and sure.get(round(w.start, 2), 0) > .95 and not any(
                    key(e.text) == w.key and abs(e.start - w.start) < 1 for e in out) and not any(
                    e.start < w.end - .05 and e.end > w.start + .05 and key(e.text) not in {q.key for q in words if q is not w and
                    q.end <= w.start + .05} for e in out if e.kind == "caption"):
                n = like.model_copy(deep=True)
                k = words.index(w)  # after the word said before it, however early it was heard
                before = [e.start for e in out if k and key(e.text) == words[k - 1].key and abs(e.start - w.start) < .6]
                n.text, n.start, n.end = w.text.strip(".,!?").lower(), max([w.start, *[b + .08 for b in before]]), max(w.end, w.start + .3)
                out.append(n)
    out.sort(key=lambda e: e.start)
    return ocr.model_copy(update={"events": out})


def load_study(root: Path) -> dict:
    p = root / "analysis" / "study.json"
    if not p.is_file():
        raise ReelForgeError("This reel has not been taken apart yet.", "Drop it in again.")
    d = json.loads(p.read_text(encoding="utf-8"))
    if not d.get("dips") and (root / "media" / "source.mp4").is_file():  # taken apart by an older version
        with _mending:
            d = json.loads(p.read_text(encoding="utf-8"))
            if not d.get("dips"):
                from . import study

                try:
                    d = study.finish(root / "media" / "source.mp4", ProbeResult.model_validate_json((root / "analysis" / "probe.json").read_text(encoding="utf-8")), d)
                    tmp = p.with_suffix(".tmp")
                    tmp.write_text(json.dumps(d), encoding="utf-8")
                    tmp.replace(p)
                except Exception as exc:  # the shots are still right, only their fades are not known
                    log.warning("the fades were not measured: %s", exc)
    for q in d["shots"]:
        q["emb"] = np.asarray(q["emb"], np.float32)
    return d


def made(root: Path) -> dict:
    """What kind of reel it is (plain.read), or nothing for one that was taken apart before this was known."""
    f = root / "analysis" / "made.json"
    return json.loads(f.read_text(encoding="utf-8")) if f.is_file() else {}


def usual(M: dict, i: int) -> bool:
    """Is shot i taken from the reel unless the user says otherwise? Not in a reel cut to a song: there the maker is
    seen from the side, in the dark and with a cap on, and is easily taken for somebody else."""
    who = (M.get("who") or [])[i:i + 1]
    return who in (["other"], ["side"]) and M.get("style") == "plain"


def texts_read(root: Path, now: bool = True) -> list[dict]:
    """The texts that stand on the reel. now: as the user changed them on the page, else as they are in the reel."""
    for f in ([root / "texts.json"] if now else []) + [root / "analysis" / "texts.json"]:
        if f.is_file():
            return json.loads(f.read_text(encoding="utf-8"))
    return []


def reel_texts(root: Path) -> list[dict]:
    """The texts of the reel. Looked for once more when none was found: it may have been read by an older version."""
    T = texts_read(root, False)
    if any(not d.get("img") for d in T):
        return T
    from . import overlay

    lay = OutputLayout(root)
    T = overlay.texts(lay.source, probe(lay.source), lay.analysis / "pics") + T
    (lay.analysis / "texts.json").write_text(json.dumps(T, ensure_ascii=False), encoding="utf-8")
    return T


def with_texts(T: list[dict], want: list, E: dict | None = None) -> list[dict]:
    """The texts as the page sends them: [{id, t}]. Left out = gone, without a known id = new, in the look of the others."""
    from . import wishes

    old, out = {d["id"]: d for d in T}, []
    for q in want[:40]:
        t = "\n".join(" ".join(x.split()) for x in str(q.get("t") or "").split("\n")).strip()[:400]
        if not t:
            continue
        d = old.get(str(q.get("id")))
        if d and d.get("img"):
            out.append(d)
        elif d:
            out.append({**d, "t": t if t == d["t"] else wishes.wrapped(t, d)})
        else:
            now = {"texts": list(T), "shots": (E or {}).get("shots") or [{"end": 10 ** 6}], "fps": (E or {}).get("fps") or 30}
            wishes.do(now, {"do": "add_text", "text": t, "place": q.get("place") or ""}, {})
            out.append(now["texts"][-1])
    return out


def set_texts(root: Path, want: list) -> None:
    f = root / "texts.json"
    tmp = f.with_suffix(".tmp")
    tmp.write_text(json.dumps(with_texts(texts_read(root, False) + [d for d in texts_read(root) if str(d["id"]).startswith("n")], want), ensure_ascii=False), encoding="utf-8")
    tmp.replace(f)


def choices(root: Path) -> dict:
    """What the last edit was made with: {clips, effects, captions, sound, assign, slots}."""
    f = root / "choices.json"
    return json.loads(f.read_text(encoding="utf-8")) if f.is_file() else {}


def shot_list(root: Path) -> dict:
    """The reel cut into its shots, and which clips the user has put on them: {shots, slots, ...}."""
    d, M, kept = load_study(root), made(root), choices(root)
    fps = ProbeResult.model_validate_json((root / "analysis" / "probe.json").read_text(encoding="utf-8")).fps
    return {"left": M.get("left") or [], "kind": {k: M.get(k) for k in ("style", "talked", "captions", "music")}, "chosen": {k: kept.get(k) for k in ("captions", "effects", "sound")},
            "shots": [{"start": q["a"] / fps, "end": q["b"] / fps} for q in d["shots"]], "slots": kept.get("slots") or {}, "pic": d["pic"]}


SLOWEST = .5  # a clip that is shorter than its place is slowed down, but not more than this


def fits(seconds: float, need: float) -> None:
    if seconds - .05 < SLOWEST * need:
        raise ReelForgeError(f"This clip is {seconds:.1f} s long, the shot is {need:.1f} s.", "Choose a longer clip for it.")


LONGEST = 12.0  # seconds: in a longer shot people talk, and there is no one thing they do


def followed(root: Path, shot: dict, cid: str, clip: Path, seconds: float, fps: float) -> Optional[list[float]]:
    """The moment of the clip for every frame of the shot, so that the user does what is done in the reel when it is done there.
    None: nothing happens in the shot, or it is not in the clip."""
    from . import follow, library

    n = shot["b"] - shot["a"]
    if not .3 <= n / fps <= LONGEST or seconds < .5 * n / fps:
        return None
    try:
        rate = max(4.0, min(follow.RATE, follow.MOST / seconds))
        mine = follow.look(library.preview(cid, clip), rate=rate, keep=reelforge_home() / "clips_index" / f"{cid}.body.npz")
        reel = follow.look(root / "media" / "source.mp4", shot["a"] / fps, n / fps, keep=root / "analysis" / f"body-{shot['a']}-{shot['b']}.npz")
        got = follow.find(reel, mine, n, seconds)
    except Exception as exc:  # the best part is then chosen the plain way
        log.warning("%s: the moves were not compared: %s", clip.name, exc)
        return None
    return [round(float(x), 4) for x in got["t"]] if got else None


def moments(shot: dict, path: str, clip: dict, start: Optional[float], fps: float, wide: bool = False, pace: Optional[list[float]] = None) -> list[dict]:
    """The parts of this one clip that can stand in the shot, the one to take first. start: where the user wants it to begin; None: the best part.
    pace: the moment of the clip for every frame (see followed)."""
    from . import plain, plan, taste

    need = (shot["b"] - shot["a"]) / fps
    fits(clip["dur"], need)
    sp = round(min(1.0, (clip["dur"] - .05) / need), 3)
    if pace and start is None:
        a, b = pace[0], pace[-1]
        first = dict(src=path, t=a, sp=1.0, face=plain.face_of(clip, a, b), lum=float(np.median(clip["lum"])), f={}, pace=[round(x - a, 4) for x in pace])
        rest = plan.choose([shot], {path: clip}, fps, taste.load(), {}, set(), wide)[0] if clip["dur"] >= need + .6 else []
        return [first, *(q for q in rest if abs(q["t"] - a) > 1.5)]
    if clip["dur"] < need + .6:  # there is nothing to choose
        best = []
    else:
        best = plan.choose([shot], {path: clip}, fps, taste.load(), {}, set(), wide)[0]
    if start is not None or not best:
        t = round(min(max(0.0, start or 0.0), max(0.0, clip["dur"] - .05 - need * sp)), 3)
        first = dict(src=path, t=t, sp=sp, face=plain.face_of(clip, t, t + need * sp), lum=float(np.median(clip["lum"])), f={})
        best = [first, *(q for q in best if abs(q["t"] - t) > 1.5)]
    return best


def own_pace(q: dict) -> dict:
    return {"pace": q["pace"]} if q.get("pace") else {}


def hide_private(E: dict, mine: set[str]) -> None:
    """Marks the places in the user's own clips where an email address can be read."""
    from . import base, private

    w, h, start = E["pic"][2], E["pic"][3], 0
    for s in E["shots"]:
        n, start = (s["end"] - start) / E["fps"], s["end"]
        if s["src"] not in mine:
            continue
        p = s.get("pace") or [0.0, n * s.get("sp", 1)]
        pics = []
        for k in (.1, .5, .9):
            try:
                pics.append(base.decode(Path(s["src"]), s["t"] + float(np.interp(k, np.linspace(0, 1, len(p)), p)), 1, E["fps"], 1, s["crop"], s["crop"], w, h, plain=True)[0])
            except RuntimeError as exc:
                log.warning("%s: %s", Path(s["src"]).name, exc)
        try:
            found = private.boxes(pics)
        except Exception as exc:  # no reader, no network
            log.warning("nobody looked for email addresses: %s", exc)
            return
        if found:
            s["hide"] = found
            for o in s.get("options", []):
                if (o["src"], o["t"]) == (s["src"], s["t"]):
                    o["hide"] = found


def faded(shot: dict) -> dict:
    """The shot's way out of black and into it, for a clip that takes its place."""
    return {"dim": shot["dim"]} if any(shot.get("dim") or ()) else {}


def over(events: list[dict], spans: list[tuple[int, int]]) -> list[dict]:
    """The captions that stand over these spans, cut at their ends: the reel's own shots have theirs in the picture."""
    return [{**e, "a": max(e["a"], a), "b": min(e["b"], b)} for e in events for a, b in spans if min(e["b"], b) - max(e["a"], a) >= 3]


def prepare(root: Path, clips: list[str], step, captions: bool = True):
    """Everything an edit of a reel that was taken apart needs: (probe, study, library, captions, fixed lines, layout).
    clips: clip ids, empty = all; step(i, n) is called for every clip."""
    from . import library

    lay = OutputLayout(root)
    pr, sd = _load(lay, "probe", ProbeResult), load_study(root)
    if pr is None:
        raise ReelForgeError("This reel has not been taken apart yet.", "Drop it in again.")
    tr, oc = (_load(lay, "transcript", TranscriptResult), _load(lay, "ocr", OCRResult)) if captions else (None, None)
    want = {k: v for k, v in library.clips().items() if k in clips or not clips and not library.pref_of(v)["never"]}
    if not want:
        raise ReelForgeError("There are no clips to edit with.", "Add some of your own videos first.")
    lib = {}
    for i, (cid, p) in enumerate(want.items()):
        step(i, len(want))
        try:
            lib[str(p)] = library.look(cid, p)
            lib[str(p)]["fav"] = library.pref_of(p)["fav"]
        except Exception as exc:  # one broken clip must not stop the edit
            log.warning("%s could not be read: %s", p.name, exc)
    if not lib:
        raise ReelForgeError("None of the clips could be read.", "Try other clips (.mp4 or .mov).")
    ev, fixed = captions_of(mend(oc, tr), sd["pic"], sd["n"], pr.fps)
    sd["beats"], sd["down"] = beats_of(lay)
    sd["font"] = font_of(lay, pr, oc) if captions else None
    return pr, sd, lib, ev, fixed, lay


def font_of(lay: OutputLayout, pr: ProbeResult, oc) -> Optional[dict]:
    """The kind of letters the reel's captions use, when it is not plain (see fontguess). Found once, then kept."""
    from . import fontguess

    f = lay.analysis / "font.json"
    if f.is_file():
        return json.loads(f.read_text(encoding="utf-8")).get("font")
    try:
        got = fontguess.guess(lay.source, pr, oc.events) if oc else None
    except Exception as exc:  # the house font is a fine answer
        log.warning("no caption font: %s", exc)
        got = None
    f.write_text(json.dumps({"font": got}), encoding="utf-8")
    return got


def fetch_settings() -> dict:
    from ..fetch import settings

    return settings()


def beats_of(lay: OutputLayout) -> tuple[list[float], list[float]]:
    """(beats, first beats of the bar) of the reel's music, in seconds. Found once, then kept. Empty when there is no beat."""
    from ..analyzers.beats import track_beats
    from ..device import detect_device

    got = _load(lay, "beats", BeatsResult)
    if got is None:
        song = next((p for p in (lay.stems / "drums.wav", lay.stems / "music.wav", lay.original_wav) if p.is_file()), None)
        if song is None:
            return [], []
        try:
            got = track_beats(song, detect_device())
        except Exception as exc:  # an edit without beats is still an edit
            log.warning("no beats: %s", exc)
            return [], []
        _save(lay, "beats", got)
    return (list(got.beats), list(got.downbeats)) if got.confidence >= .2 and len(got.beats) >= 4 else ([], [])


def use(s: dict, option: int) -> None:
    """Play another clip in a shot."""
    o = s["options"][option]
    for k in TAKEN:
        s.pop(k, None)
        if k in o:
            s[k] = o[k]


def captions_read(root: Path) -> Optional[list[dict]]:
    """The reel's captions as they will be used, or None while they are not read yet."""
    lay = OutputLayout(root)
    oc = _load(lay, "ocr", OCRResult)
    if oc is None:
        return None
    oc = mend(oc, _load(lay, "transcript", TranscriptResult))
    return [{"t": " ".join(e.text.split()), "start": e.start} for e in oc.events]


def load_plan(root: Path) -> dict:
    p = root / "plan.json"
    if not p.is_file():
        raise ReelForgeError("There is no edit plan here yet.", "Wait for the remake to finish.")
    return json.loads(p.read_text(encoding="utf-8"))


def save_plan(root: Path, E: dict) -> None:
    """The edit from now on. The one before is kept, so that it can be brought back."""
    if (root / "plan.json").is_file():
        d = root / "before"
        d.mkdir(exist_ok=True)
        old = sorted(d.glob("*.json"), key=lambda p: int(p.stem))
        shutil.copy2(root / "plan.json", d / f"{int(old[-1].stem) + 1 if old else 1}.json")
        for p in old[:-29]:
            p.unlink(missing_ok=True)
    tmp = root / "plan.json.tmp"
    tmp.write_text(json.dumps(E, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(root / "plan.json")


def undo(root: Path) -> bool:
    """Brings the edit before the last change back."""
    old = sorted((root / "before").glob("*.json"), key=lambda p: int(p.stem))
    if not old:
        return False
    old[-1].replace(root / "plan.json")
    return True


def laid(lay: OutputLayout, pr: ProbeResult, T: list[dict], side: list, tell) -> tuple[list[dict], list[str]]:
    """The pictures beside the text, when the local AI is there to say what they are."""
    from ..director.videos import thinker
    from . import pictures, vision

    open_, _ = thinker()
    if not open_:
        return [], []
    vision.free()
    free_gpu_memory()
    b = open_().__enter__()
    try:
        return pictures.find(b, lay.source, pr, lay.analysis / "pics", T, side, tell)
    finally:
        b.__exit__(None, None, None)


def look_at(lay: OutputLayout, pr: ProbeResult, tr: Optional[TranscriptResult], tell) -> dict:
    """Who is seen in every shot, what stands on the reel, and what kind of reel it is."""
    from . import overlay, people, plain, vision

    f = lay.analysis / "made.json"
    if f.is_file():
        return json.loads(f.read_text(encoding="utf-8"))
    shots = load_study(lay.root)["shots"]
    said = [(w.text, w.start, w.end) for s in tr.segments for w in s.words] if tr else []
    who = people.who(lay.source, pr, shots, [(a, b) for _, a, b in said])
    tell(.1, "looking for text")
    M = plain.read(shots, who, said, pr.fps, pr.duration, *(p if p.is_file() else None for p in (lay.stems / "vocals.wav", lay.stems / "music.wav", lay.original_wav)))
    if M["style"] == "song":
        M["who"] = who = ["me" if w == "other" else w for w in who]
    theirs = [(s["a"] / pr.fps, s["b"] / pr.fps) for i, s in enumerate(shots) if usual(M, i)]
    rest: list = []
    try:
        T = overlay.texts(lay.source, pr, lay.analysis / "pics", lambda k, m="": tell(.1 + .9 * k, m), theirs, rest)
    except ImportError as exc:  # the reader is not installed: everything else still works
        log.warning("the text on the reel is not read: %s", exc)
        T, rest = [], [(0, ["?"])]
    near = lambda t: {plain.flat(w) for w, a, b in said if a - .8 < t < b + .8}  # noqa: E731
    if M["style"] == "song" and rest:
        T = [d for d in T if d.get("whole") or not plain.sung(d, said)]
    M["left"] = []
    if M["style"] == "plain":  # cut to music, nothing stands long enough to be read
        try:
            found, M["left"] = laid(lay, pr, T, theirs, tell)
            T = T + found
        except Exception as exc:  # the texts are worth something without them
            log.warning("the pictures on the reel were not read: %s", exc)
    M["changing"] = bool(rest) and (M["style"] == "song" or sum(any(len(plain.flat(x)) > 2 and plain.flat(x) in near(t) for x in L) for t, L in rest) >= 2)
    (lay.analysis / "texts.json").write_text(json.dumps(T, ensure_ascii=False), encoding="utf-8")
    f.write_text(json.dumps(M), encoding="utf-8")
    vision.free()
    return M


def compose(lay: OutputLayout, opts: RemakeOptions, ctx) -> dict:
    """The edit: which clip plays when, what is written and what is heard."""
    from . import follow, library, needs, people, plain, plan, taste, vision

    M, root = made(lay.root), lay.root
    st = load_study(root)
    slots = None if opts.slots is None else {int(k): v for k, v in opts.slots.items() if int(k) < len(st["shots"])}
    G = needs.group(st["shots"], M.get("who"))
    paths = {k: str(v) for k, v in library.clips().items()}
    row = lambda k: opts.assign.get(str(k), [])  # noqa: E731
    side = {n for k, g in enumerate(G) for n in g if row(k) == ["reel"] or not row(k) and usual(M, n)}
    assign = {n: [paths[c] for c in row(k) if c in paths] for k, g in enumerate(G) for n in g}
    if slots is not None:
        slots = {i: q for i, q in slots.items() if q["clip"] in paths}
        if not slots:
            raise ReelForgeError("None of your clips is on the timeline.", "Click a shot and put a clip on it.")
        side = {i for i in range(len(st["shots"])) if i not in slots}
        assign = {i: [paths[q["clip"]]] for i, q in slots.items()}
        if M:  # the maker is heard in the shots that stay
            M = {**M, "own": [i in side and bool(o or M.get("talked") and w == "me") for i, (o, w) in enumerate(zip(M["own"], M["who"]))], "who": ["other" if i in side else "me" for i in range(len(st["shots"]))]}
    pr, sd, lib, ev, fixed, _ = ctx.run("clips", lambda: prepare(root, opts.clips if slots is None else list(dict.fromkeys(q["clip"] for q in slots.values())), lambda i, n: ctx.progress_for("clips")(i / n, "")), fatal=True,
                                        summarize=lambda r: (f"{len(r[2])} clips", None))
    fps, wh = round(pr.fps), (pr.width, pr.height)
    if slots is not None and M and fixed and not any(not d.get("img") for d in texts_read(root, False)):  # a text was seen but not measured: older versions lost long lines
        ctx.progress_for("clips")(1.0, "reading the text on the reel")
        reel_texts(root)
    texts = texts_read(root)
    if M:  # what stands on the reel is measured and written by itself, not a caption
        T = texts_read(root, False)
        if M.get("style") != "song" or T:
            fixed = []
        flat = lambda t: re.sub(r"[^\w]", "", t.lower())  # noqa: E731
        whole = "".join(flat(d["t"]) for d in T)
        ev = [e for e in ev if not (len(flat(e["t"])) > 1 and flat(e["t"]) in whole)]
    if slots is not None:
        lost = [paths[q["clip"]] for q in slots.values() if paths[q["clip"]] not in lib]
        if lost:
            raise ReelForgeError(f"{Path(lost[0]).name} could not be read.", "Put another clip in its place.")
    caps = opts.captions if opts.captions is not None else bool(M.get("captions", not M))
    heard_ = _load(lay, "transcript", TranscriptResult)
    said = [(w.text, w.start, w.end) for s in heard_.segments for w in s.words] if heard_ else []

    def listen():
        """The user's clips with speech in them, when their voice carries the edit: (clips, what is heard, pieces)."""
        from ..director import make as talk, roughcut

        chosen = list(dict.fromkeys(p for n, L in assign.items() if n not in side for p in L))
        L = chosen or [p for p in lib if lib[p]["dur"] < 900][-10:]
        heard = talk.hear([Path(p) for p in L], [], reelforge_home() / "clips_index" / "speech", lambda k: ctx.progress_for("voice")(k, ""))
        free_gpu_memory()
        ids = plain.talks(heard, said)
        if not ids:
            return None
        cut = roughcut.rough([heard[i] for i in ids])
        return ([L[i] for i in ids], [heard[i] for i in ids], cut.pieces) if cut.pieces else None

    mine = None
    if opts.sound == "mine" or not opts.sound and M.get("talked"):
        mine = ctx.run("voice", listen, summarize=lambda r: (f"{sum(p.b - p.a for p in r[2]):.0f} s of your voice", None))
        if mine is None and opts.sound == "mine":
            raise ReelForgeError("Nobody talks in these clips.", "Add a clip in which you talk, or choose the reel's sound.")
    else:
        ctx.skip("voice", "the reel's own sound is used")
    W, H = (1920, int(1920 * wh[1] / wh[0]) // 2 * 2) if wh[0] > wh[1] else (1080, int(1080 * wh[1] / wh[0]) // 2 * 2)
    p = sd["pic"]
    pic = [int(p[0] * W) // 2 * 2, int(p[1] * H) // 2 * 2, int(p[2] * W) // 2 * 2, int(p[3] * H) // 2 * 2]
    aspect = pic[2] / pic[3]
    sides = {i: plain.from_reel(sd["shots"][i], i, lay.source, pr.fps, wh, p) for i in sorted(side)}
    for i, d in sides.items():  # the maker's words are not the user's: they do not stay under a side clip that is laid over the user's voice
        if mine and M.get("captions") and not M["own"][i]:
            a, b = sd["shots"][i]["a"], sd["shots"][i]["b"]
            d["wipe"] = [[p[0] + (e["x"] - .5) * p[2], p[1] + (e["y"] - e["h"] * .6) * p[3], p[0] + (e["x"] + .5) * p[2], p[1] + (e["y"] + e["h"] * .6) * p[3], e["a"] / pr.fps, e["b"] / pr.fps]
                         for e in ev if e["a"] < b and e["b"] > a]
    effects = opts.effects if opts.effects is not None else slots is None and M.get("style", "song") == "song"
    placed = None
    if slots is not None:
        placed = []
        for i, s in enumerate(sd["shots"]):
            q = slots.get(i)
            if q is None:
                placed.append(None)
                continue
            ctx.progress_for("clips")(1.0, "finding the same moves in your clips")
            free = q.get("follow", q.get("start") is None)  # not started where the user wants it
            clip = lib[assign[i][0]]
            pace = followed(root, s, q["clip"], Path(assign[i][0]), clip["dur"], pr.fps) if free else None
            placed.append(moments(s, assign[i][0], clip, q.get("start") if not free or pace is None else None, pr.fps, aspect > 1.2, pace))
        follow.free()
        if mine:  # clips without speech lie over the voice, where they were put
            M["who"] = ["me" if i in slots and assign[i][0] in mine[0] else "other" for i in range(len(sd["shots"]))]
            for i in slots:
                if assign[i][0] not in mine[0]:
                    q = placed[i][0]
                    sides[i] = {**plain.as_filmed(lib[q["src"]], q["src"], q["t"], q["face"], aspect, q["sp"]), "of": i, "chosen": True, **own_pace(q), **faded(sd["shots"][i])}
        else:
            ev = over(ev if effects else ev + fixed, [(sd["shots"][i]["a"], sd["shots"][i]["b"]) for i in sorted(slots)])
            fixed = over(fixed, [(sd["shots"][i]["a"], sd["shots"][i]["b"]) for i in sorted(slots)])
    for d in sides.values():
        d["options"] = [{k: v for k, v in d.items() if k in TAKEN}]

    def build():
        if not mine and effects:
            E = plan.make(sd, lib, ev if caps else [], fixed, fps, wh, lay.original_wav, True, {k: v for k, v in assign.items() if k not in side}, sides, placed)
            for i, s in enumerate(E["shots"]):
                if i not in sides:
                    s.update(faded(sd["shots"][i]))
                    q = placed[i][0] if placed and placed[i] else {}
                    if q.get("pace") and s["src"] == str(q["src"]) and abs(s["t"] - q["t"]) < .01:
                        s["pace"] = q["pace"]
                        for o in s.get("options", [])[:1]:
                            o["pace"] = q["pace"]
        else:
            E = dict(w=W, h=H, fps=fps, pic=pic, shots=[], words=[], clips="", matting=str(vision.matting_model()), punch=0.0, look=0.0, sfx=0.0, plain=True)
            if mine:
                L, heard, pieces = mine
                v = plain.voiced(sd, M or {"own": [False] * len(sd["shots"]), "who": ["me"] * len(sd["shots"]), "music": False}, sides, pieces, L, heard, lib, said, fps, pr.fps, aspect, lay.stems / "music.wav" if (lay.stems / "music.wav").is_file() else None, lay.source)
                E.update(shots=v["shots"], sound=v["sound"], level=float(min(.16, max(.07, M.get("voice") or .1))))
                moment, words = v["moment"], v["said"]
            else:
                picks = placed or plan.choose(sd["shots"], lib, fps, taste.load(), {k: v for k, v in assign.items() if k not in side}, set(), aspect > 1.2, set(sides))
                for i, s in enumerate(sd["shots"]):
                    if i in sides:
                        d = dict(sides[i])
                    else:
                        opt = [{**plain.as_filmed(lib[q["src"]], q["src"], q["t"], q["face"], aspect, q["sp"]), **own_pace(q)} for q in picks[i]]
                        curve = s["curve"] if len(s["curve"]) > 2 and max(s["curve"]) - min(s["curve"]) > .03 and not s.get("still") else [0.0, 0.0]
                        d = {**opt[0], "options": opt, "curve": plan.calm(curve, .12), **faded(s)}
                    E["shots"].append({**d, "end": s["b"]})
                E["sound"] = [{"kind": "reel", "src": str(lay.original_wav), "t": 0.0, "at": 0.0, "dur": sd["n"] / fps}]
                moment, words = (lambda t: t), None
                if all((lay.stems / f"{k}.wav").is_file() for k in ("vocals", "music")):
                    E["parts"] = {"voice": str(lay.stems / "vocals.wav"), "music": str(lay.stems / "music.wav")}
            E["cover"] = E["shots"][-1]["end"] // 2
            E["song"] = str(lay.original_wav)
            if caps:
                if words is not None:
                    from ..director import hinglish, listen as ears
                    from ..director.videos import thinker

                    if any(ears.hindi(t) for t, _, _ in words):
                        open_, _ = thinker()
                        ask = open_().__enter__() if open_ else None
                        try:
                            words = [(w.text, w.a, w.b) for w in hinglish.roman(ask, [ears.Said(*w) for w in words])]
                        finally:
                            if ask:
                                ask.__exit__(None, None, None)
                    med = lambda k: float(np.median([e[k] for e in ev]))  # noqa: E731
                    ev2 = plain.chunks(words, fps, E["shots"][-1]["end"], {k: med(k) for k in ("x", "y", "h")} if ev and M.get("captions") else None)
                else:
                    ev2 = ev
                tst = taste.load()
                plan.write(E, ev2, sd.get("font"), False, {}, 0, {**tst, "captions": True}, np.random.default_rng(len(ev2)))
            texts_ = plain.texts_at(texts, moment, E["shots"][-1]["end"] / fps)
            E["was"] = texts_read(root, False)
            E.update(texts=texts_, reel_fps=pr.fps, voice=bool(mine), captions=caps)
            plain.clear(E, lib, [s["face"] for s, w in zip(sd["shots"], M.get("who") or ["me"] * len(sd["shots"])) if w == "me"])
            return E
        E.update(texts=[dict(d) for d in texts], was=texts_read(root, False), reel_fps=pr.fps, voice=False, captions=caps)
        return E

    E = ctx.run("plan", build, fatal=True, summarize=lambda e: (f"{len(e['shots'])} shots, {len(e['words'])} captions, {len(e['texts'])} texts", None))
    if not E.get("plain"):
        for i in assign:  # a clip filmed for this shot is not swapped away
            if E["shots"][i]["src"] in assign[i]:
                E["shots"][i]["chosen"] = True
    if slots is not None:
        E["placed"] = sorted(slots)
        hide_private(E, set(lib))
    (root / "choices.json").write_text(json.dumps({k: getattr(opts, k) for k in ("clips", "effects", "captions", "sound", "assign", "slots")}, ensure_ascii=False), encoding="utf-8")
    vision.free()
    return E


def run(opts: RemakeOptions, on_event: Optional[EventFn] = None, cancel: Optional[threading.Event] = None) -> RunResult:
    from . import critic, engine, names, plain, sound, study, taste, vision, wishes

    configure_model_cache()
    src = Path(opts.source)
    check_video_file(src)
    ctx = _Ctx(on_event, cancel, PHASES[opts.phase], LABELS)
    dev = detect_device()
    rid = reel_id_for(src) + "-remake"
    lay = OutputLayout(Path(opts.out_root).resolve() / rid).ensure()
    ctx.emit(type="job", reel_id=rid, out_dir=str(lay.root), device=f"{dev.kind} ({dev.name})")
    name = opts.name or src.stem

    if opts.phase == "study":
        def opening() -> ProbeResult:
            import_local(src, lay.media)
            p = probe(lay.source)
            if p.vfr or p.fps > 31:  # edits run at 24 to 30 pictures a second
                raw = lay.media / "source_raw.mp4"
                shutil.move(str(lay.source), raw)
                if p.vfr:
                    p = normalize_cfr(raw, lay.source, p)
                else:
                    ffmpeg.ffmpeg(["-i", str(raw), "-vf", "fps=30", "-c:v", "libx264", "-crf", "16", "-c:a", "copy", str(lay.source)],
                                  what="converting to 30 fps")
                    p = probe(lay.source)
            ffmpeg.thumbnail(lay.source, lay.thumbnail, at=min(1.0, p.duration / 3))
            if p.has_audio:
                ffmpeg.extract_wav(lay.source, lay.original_wav)
            else:  # a silent reel gets a silent song
                lay.original_wav.parent.mkdir(parents=True, exist_ok=True)
                ffmpeg.ffmpeg(["-f", "lavfi", "-i", "anullsrc=r=44100:cl=stereo", "-t", f"{p.duration:.3f}", str(lay.original_wav)], what="silent sound")
            return p

        pr = ctx.run("import", opening, fatal=True, summarize=lambda r: (f"{r.width}x{r.height}, {r.duration:.1f} s", None))
        _save(lay, "probe", pr)

        def cached(nm, cls, fn):
            got = _load(lay, nm, cls)
            if got is None:
                got = fn()
                _save(lay, nm, got)
            return got

        from ..analyzers import cuts, ocr, speech, stems

        cr = ctx.run("cuts", lambda: cached("cuts", CutsResult, lambda: cuts.detect_cuts(lay.source, pr, dev, ctx.progress_for("cuts"))),
                     fatal=True, summarize=lambda r: (f"{len(r.accepted()) + 1} shots", None))

        def learn_it():
            d = study.study(lay.source, pr, [b.frame for b in cr.accepted()], ctx.progress_for("study"),
                            [b.frame for b in cr.accepted() if "insert" in b.sources])
            for q in d["shots"]:
                q["emb"] = [round(float(x), 5) for x in q["emb"]]
            (lay.analysis / "study.json").write_text(json.dumps(d), encoding="utf-8")
            return d

        ctx.run("study", learn_it, fatal=True, summarize=lambda r: (f"{len(r['shots'])} shots measured", None))
        vision.free()
        st = ctx.run("stems", lambda: cached("stems", StemsResult, lambda: stems.separate(lay.original_wav, lay.stems, dev, "full",
                                                                                       ctx.progress_for("stems"))))
        voice = Path(st.vocals) if st and st.vocals else lay.original_wav
        tr = ctx.run("speech", lambda: cached("transcript", TranscriptResult, lambda: speech.transcribe(
            voice, dev, "full", ctx.progress_for("speech"), duration=pr.duration)),
            summarize=lambda r: (f"{sum(len(s.words) for s in r.segments)} words", None))
        free_gpu_memory()
        M = ctx.run("texts", lambda: look_at(lay, pr, tr, ctx.progress_for("texts")), summarize=lambda m: (
            f"{len(texts_read(lay.root, False))} texts, {sum(w != 'me' for w in m['who'])} side clips", None)) or {"changing": True}
        free_gpu_memory()
        if not M["changing"]:  # nothing on it follows the voice
            _save(lay, "ocr", OCRResult(engine="none", sample_fps=0, events=[]))
        lang = tr.language if tr and tr.language_probability > .5 else "en"
        ctx.run("ocr", lambda: cached("ocr", OCRResult, lambda: ocr.detect_text(
            lay.source, pr, dev, "full", language=lang, transcript=tr, progress=ctx.progress_for("ocr"))),
            summarize=lambda r: (f"{len(r.events)} captions", None))
        if M.get("who"):
            got = _load(lay, "ocr", OCRResult)
            M["captions"] = bool(got and got.events) and (M["style"] == "song" or plain.spoken(got.events, [(w.text, w.start, w.end) for s in tr.segments for w in s.words] if tr else []))
            (lay.analysis / "made.json").write_text(json.dumps(M), encoding="utf-8")
        free_gpu_memory()
        return RunResult(rid, lay.root, {"probe": {"duration": pr.duration}, "meta": {"title": name},
                                         "stages": [dict(name=k, status=r.status) for k, r in ctx.reports.items()]})

    def check(E):
        shots = load_study(lay.root)["shots"]
        best, marks, got = critic.improve(E, shots, lay.root / "practice", 2, lambda t, f: ctx.progress_for("check")(f, t),
                                           reel=lay.root, judged=2 if fetch_settings().get("judge_fix") else 0)
        shutil.rmtree(lay.root / "practice", ignore_errors=True)
        taste.learn_practice(got["pairs"], got["changes"], best)
        best["marks"] = {"score": marks["score"], "first": got["scores"][0], "parts": marks["parts"], "fixed": len(got["changes"])}
        return best

    def edit(o: RemakeOptions) -> dict:
        E = compose(lay, o, ctx)
        if E.get("plain"):
            ctx.skip("check", "every clip stays as it was filmed")
            return E
        better = ctx.run("check", lambda: check(E), summarize=lambda e: (f"{e['marks']['fixed']} mistakes fixed", None))
        E = better or E  # a check that fails must not cost the edit
        taste.learn_used({**E, "shots": [s for s in E["shots"] if not s.get("reel")]})
        return E

    if opts.phase == "render":
        E = load_plan(lay.root)
    elif opts.phase == "ask":
        E = wishes.settle(lay.root, opts, ctx, edit)
        if E is None:  # nothing to change: the video stays as it is
            for k in PHASES["ask"][1:]:
                if ctx.reports[k].status == "pending":
                    ctx.skip(k, "nothing changed")
            return RunResult(rid, lay.root, {"probe": {"duration": load_plan(lay.root)["shots"][-1]["end"] / load_plan(lay.root)["fps"]}, "meta": {"title": name},
                                             "stages": [dict(name=k, status=r.status) for k, r in ctx.reports.items()]})
    else:
        E = edit(opts)
        save_plan(lay.root, E)
    work = lay.root / "render"
    work.mkdir(exist_ok=True)
    total = len(E["shots"])

    def note(t):  # "shot 3 of 20"
        ctx.progress_for("render")((int(t.split()[1]) - 1) / total, t)

    def render():
        if E.get("sound"):
            E["song"] = str(sound.make(E, work / "sound.wav"))
        now = plain.wiped(E, work) if any(s.get("reel") for s in E["shots"]) else E
        engine.render({**now, "clips": Path(E["clips"])}, work, note)
        shutil.copy2(work / "final.mp4", lay.root / "final.mp4")
        ffmpeg.thumbnail(lay.root / "final.mp4", lay.thumbnail, at=E["cover"] / E["fps"])
        return E

    ctx.run("render", render, fatal=True, summarize=lambda e: (f"{e['shots'][-1]['end'] / e['fps']:.1f} s video", None))
    vision.free()

    heard = _load(lay, "transcript", TranscriptResult)
    said = " ".join(w.text.strip() for s in heard.segments for w in s.words) if heard and not E.get("voice") else ""
    shown = _load(lay, "ocr", OCRResult)
    if not E.get("texts") and shown and shown.events:  # what is written on it says more than what is heard in a song
        said = " ".join(dict.fromkeys(" ".join(e.text.split()) for e in shown.events))
    name = names.give(lay.root, E, said, name)

    def capcut():
        k = 1
        media = reelforge_home() / "capcut_media"  # not in the job's folder: deleting a job must not break a CapCut project
        while (media / f"{rid}-{k}").exists():
            k += 1
        mixed = work / "song_sfx.wav"  # the song with its whooshes, as in the video
        if E.get("plain"):
            mixed = Path(E["song"])
        return engine.draft({**E, "song": mixed if mixed.is_file() else Path(E["song"])}, work, name, media / f"{rid}-{k}")

    ctx.run("capcut", capcut, summarize=lambda p: (p.name, None))
    stages = [dict(name=k, status=r.status) for k, r in ctx.reports.items()]
    return RunResult(rid, lay.root, {"probe": {"duration": E["shots"][-1]["end"] / E["fps"]}, "meta": {"title": name}, "stages": stages})


def draft_of(root: Path) -> Optional[Path]:
    d = sorted((root / "render" / "draft").glob("*/draft_content.json"))
    return d[0].parent if d else None


# ------------------------------------------------------------------ changes made by hand in the app

TRANSITIONS = ("flash", "whipl", "whipr", "whipu", "whipd", "zoomin", "zoomout", "spin", "burn", "blink", "mask")
EFFECTS = ("pflash", "light", "spot", "depth")
ZOOMS = {"none": [0.0, 0.0], "in": ("in", .07), "out": ("out", .07)}
TAKEN = ("src", "t", "sp", "pace", "hide", "crop", "at", "look", "gain", "glow", "f", "native", "steady")


def edit_plan(E: dict, shots: list[dict], words: list[dict]) -> dict:
    """Apply the app's changes. shots: [{i, option, tr, zoom, fx}], words: [{i, t, deleted, spot}]; a missing key = keep."""
    from . import plan

    px, py, pw, ph = E["pic"]
    for c in shots:
        i = int(c["i"])
        s = E["shots"][i]
        if c.get("option") is not None:
            use(s, int(c["option"]))
            s["chosen"] = True
        if "tr" in c:
            s.pop("tr", None)
            if c["tr"] in TRANSITIONS or c["tr"] == "hand" and s.get("hand"):
                s["tr"] = c["tr"]
        if c.get("zoom"):
            s.setdefault("ref_curve", s.get("curve"))
            s["zoom_kind"] = c["zoom"]
            s.pop("zoom", None)
            if c["zoom"] in ("in", "out"):
                s.pop("curve", None)
                s["zoom"] = ZOOMS[c["zoom"]]
            else:
                s["curve"] = s["ref_curve"] if c["zoom"] == "reference" else ZOOMS["none"]
        if c.get("speed") in ("normal", "ramp"):
            a = E["shots"][i - 1]["end"] if i else 0
            s.pop("ramp", None)
            if c["speed"] == "ramp" and s["end"] - a >= 20 and not s.get("native"):
                s["ramp"] = (s["end"] - a) // 2  # the slow part in the middle; it falls back to normal if the clip is too short
        if "fx" in c:
            a = E["shots"][i - 1]["end"] if i else 0
            s["fx"] = [[c["fx"], a, min(a + plan.FX_FRAMES[c["fx"]], s["end"])]] if c["fx"] in EFFECTS else []
    for c in words:
        d = E["words"][int(c["i"])]
        if c.get("deleted"):
            d["gone"] = True
            continue
        w = plan.width(d["t"], d["font"], d["size"], d.get("tr", 0))
        mid = d["x"] + (w / 2 if d.get("al") == "l" else 0)
        if str(c.get("t") or "").strip():
            d["t"] = " ".join(str(c["t"]).split())[:80]
            w = plan.width(d["t"], d["font"], d["size"], d.get("tr", 0))
            if w > .92 * pw:
                d["size"] = int(d["size"] * .92 * pw / w)
                w = .92 * pw
        d["x"] = round(mid - (w / 2 if d.get("al") == "l" else 0), 1)
        if c.get("spot") is not None:
            plan.move(next((g for g in plan.lines(E["words"]) if any(q is d for q in g)), [d]), E, int(c["spot"]))
    E["words"] = [d for d in E["words"] if not d.get("gone")]
    return E
