"""Recreate a reel with the user's own clips, from start to finish. Used by the web API and `reelforge remake`.

out/<reel>-remake/  analysis/*.json (kept: a second run reuses them)  plan.json (the edit, editable)  final.mp4
                    render/ (layers, and draft/<name>: the CapCut project)
"""
from __future__ import annotations

import json
import logging
import shutil
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

from .. import ffmpeg
from ..device import detect_device, free_gpu_memory
from ..errors import ReelForgeError
from ..ingest import check_video_file, import_local, reel_id_for
from ..models import BeatsResult, CutsResult, OCRResult, ProbeResult, StemsResult, TranscriptResult
from ..paths import OutputLayout, configure_model_cache, reelforge_home
from ..pipeline import EventFn, RunResult, _Ctx, _load, _save
from ..probe import normalize_cfr, probe

log = logging.getLogger(__name__)
PHASES = {"study": ["import", "cuts", "study", "stems", "speech", "ocr"], "edit": ["clips", "plan", "check", "render", "capcut"],
          "render": ["render", "capcut"]}  # take the reel apart; make the edit; make it again after changes by hand
LABELS = {"import": "Opening the reel", "cuts": "Finding every cut", "stems": "Separating the vocals", "speech": "Listening to the words",
          "ocr": "Reading the captions", "study": "Measuring zooms and transitions", "clips": "Watching your clips",
          "plan": "Planning the edit", "check": "Checking its own work", "render": "Editing the video", "capcut": "Building the CapCut project"}


@dataclass
class RemakeOptions:
    source: str
    out_root: Path = Path("out")
    clips: list[str] = field(default_factory=list)  # clip ids; empty = all of them
    effects: bool = True
    captions: bool = True
    name: str = ""
    phase: str = "study"
    assign: dict[str, list[str]] = field(default_factory=dict)  # shot-list row -> clip ids


def options_dict(o: RemakeOptions) -> dict[str, Any]:
    return {"kind": "remake", "source": o.source, "out_root": str(o.out_root), "clips": o.clips, "effects": o.effects,
            "captions": o.captions, "name": o.name, "phase": o.phase, "assign": o.assign}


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
    import numpy as np

    p = root / "analysis" / "study.json"
    if not p.is_file():
        raise ReelForgeError("This reel has not been taken apart yet.", "Drop it in again.")
    d = json.loads(p.read_text(encoding="utf-8"))
    for q in d["shots"]:
        q["emb"] = np.asarray(q["emb"], np.float32)
    return d


def shot_list(root: Path) -> dict:
    """What to film for this reel: {shots, rows, missing}. Clips not looked at yet are looked at now."""
    from . import library, needs

    d = load_study(root)
    fps = ProbeResult.model_validate_json((root / "analysis" / "probe.json").read_text(encoding="utf-8")).fps
    lib = {}
    for cid, p in library.clips().items():
        try:
            lib[cid] = library.look(cid, p)
        except Exception as exc:
            log.warning("%s could not be read: %s", p.name, exc)
    rows = needs.shot_list(d["shots"], fps, lib)
    return {"shots": [{"start": q["a"] / fps, "end": q["b"] / fps} for q in d["shots"]], "rows": rows,
            "missing": sum(1 for q in rows if q["clip"] is None and not q["quick"]), "pic": d["pic"]}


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
    tmp = root / "plan.json.tmp"
    tmp.write_text(json.dumps(E, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(root / "plan.json")


def run(opts: RemakeOptions, on_event: Optional[EventFn] = None, cancel: Optional[threading.Event] = None) -> RunResult:
    from . import critic, engine, library, needs, plan, study, taste, vision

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
        lang = tr.language if tr and tr.language_probability > .5 else "en"
        ctx.run("ocr", lambda: cached("ocr", OCRResult, lambda: ocr.detect_text(
            lay.source, pr, dev, "full", language=lang, transcript=tr, progress=ctx.progress_for("ocr"))),
            summarize=lambda r: (f"{len(r.events)} captions", None))
        free_gpu_memory()
        return RunResult(rid, lay.root, {"probe": {"duration": pr.duration}, "meta": {"title": name},
                                         "stages": [dict(name=k, status=r.status) for k, r in ctx.reports.items()]})

    if opts.phase == "render":
        E = load_plan(lay.root)
    else:
        load_study(lay.root)
        paths = {k: str(v) for k, v in library.clips().items()}
        assign = {n: [paths[c] for c in opts.assign.get(str(row), []) if c in paths]
                  for row, g in enumerate(needs.group(load_study(lay.root)["shots"])) for n in g}

        pr, sd, lib, ev, fixed, _ = ctx.run(
            "clips", lambda: prepare(lay.root, opts.clips, lambda i, n: ctx.progress_for("clips")(i / n, ""), opts.captions), fatal=True,
            summarize=lambda r: (f"{len(r[2])} clips", None))
        E = ctx.run("plan", lambda: plan.make(sd, lib, ev, fixed, round(pr.fps), (pr.width, pr.height), lay.original_wav, opts.effects, assign),
                    fatal=True, summarize=lambda e: (f"{len(e['shots'])} shots, {len(e['words'])} captions", None))
        for i in assign:  # a clip filmed for this shot is not swapped away
            if E["shots"][i]["src"] in assign[i]:
                E["shots"][i]["chosen"] = True

        def check():
            best, marks, got = critic.improve(E, sd["shots"], lay.root / "practice", 2, lambda t, f: ctx.progress_for("check")(f, t),
                                               reel=lay.root, judged=2 if fetch_settings().get("judge_fix") else 0)
            shutil.rmtree(lay.root / "practice", ignore_errors=True)
            taste.learn_practice(got["pairs"], got["changes"], best)
            best["marks"] = {"score": marks["score"], "first": got["scores"][0], "parts": marks["parts"], "fixed": len(got["changes"])}
            return best

        better = ctx.run("check", check, summarize=lambda e: (f"{e['marks']['fixed']} mistakes fixed", None))
        E = better or E  # a check that fails must not cost the edit
        save_plan(lay.root, E)
        taste.learn_used(E)
    work = lay.root / "render"
    work.mkdir(exist_ok=True)
    total = len(E["shots"])

    def note(t):  # "shot 3 of 20"
        ctx.progress_for("render")((int(t.split()[1]) - 1) / total, t)

    def render():
        engine.render({**E, "clips": Path(E["clips"])}, work, note)
        shutil.copy2(work / "final.mp4", lay.root / "final.mp4")
        ffmpeg.thumbnail(lay.root / "final.mp4", lay.thumbnail, at=E["cover"] / E["fps"])
        return E

    ctx.run("render", render, fatal=True, summarize=lambda e: (f"{e['shots'][-1]['end'] / e['fps']:.1f} s video", None))
    vision.free()

    def capcut():
        k = 1
        media = reelforge_home() / "capcut_media"  # not in the job's folder: deleting a job must not break a CapCut project
        while (media / f"{rid}-{k}").exists():
            k += 1
        mixed = work / "song_sfx.wav"  # the song with its whooshes, as in the video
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
TAKEN = ("src", "t", "sp", "crop", "at", "look", "gain", "glow", "f", "native", "steady")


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
