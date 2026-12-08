"""Orchestrates ingest -> analyzers -> timeline -> writers -> report. Shared by the CLI and the web API.

Analyzer results are cached as JSON in out/<reel_id>/analysis/, so `regenerate()` can rebuild every export
from (cached analysis + user corrections) without re-running any model.
"""

from __future__ import annotations

import json
import os
import logging
import shutil
import threading
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Callable, Optional, Type, TypeVar

from pydantic import BaseModel

from . import ffmpeg
from .corrections import Corrections, write_eval_labels
from .device import detect_device, free_gpu_memory
from .errors import Cancelled, ReelForgeError, StageFailed
from .ingest import check_video_file, import_local, reel_id_for
from .models import (BeatsResult, CutsResult, InpaintResult, LayersResult, MotionResult, OCRResult, ProbeResult,
                     StageReport, StemsResult, TextStyleResult, TranscriptResult, TransitionsResult)
from .paths import OutputLayout, configure_model_cache
from .probe import normalize_cfr, probe
from .report import build_report, cut_offsets, write_report
from .timeline.builder import Analysis, build_timeline
from .timeline.model import Timeline
from .writers import write_all

log = logging.getLogger(__name__)

STAGES = ["import", "probe", "cuts", "transitions", "stems", "beats", "speech", "ocr", "textstyle", "motion",
          "layers", "inpaint", "timeline"]
STAGE_LABELS = {"import": "Import", "probe": "Probe", "cuts": "Cuts", "transitions": "Transitions",
                "stems": "Stems", "beats": "Beats", "speech": "Speech", "ocr": "OCR", "textstyle": "Text styles",
                "motion": "Zoom/pan", "layers": "Layers + effects", "inpaint": "Inpaint", "timeline": "Timeline + exports"}

EventFn = Callable[[dict[str, Any]], None]
M = TypeVar("M", bound=BaseModel)


@dataclass
class RunOptions:
    source: str
    out_root: Path = Path("out")
    mode: str = "full"  # fast | full
    inpaint: Optional[bool] = None  # None = auto: on when layers were rebuilt and a CUDA GPU + ProPainter are there
    text_layers: bool = True  # rebuild on-screen text as editable layers; find overlays / insets / effects
    motion: Optional[bool] = None  # None = on in full mode
    apply_motion: bool = False

    def motion_enabled(self) -> bool:
        if self.motion is not None:
            return self.motion
        return self.mode == "full" or self.apply_motion  # --apply-motion needs the estimate


@dataclass
class RunResult:
    reel_id: str
    out_dir: Path
    report: dict[str, Any]
    exports: dict[str, str] = field(default_factory=dict)


class _Ctx:
    def __init__(self, on_event: Optional[EventFn], cancel: Optional[threading.Event],
                 stages: Optional[list[str]] = None, labels: Optional[dict[str, str]] = None) -> None:
        self.labels = labels or STAGE_LABELS
        self.on_event = on_event
        self.cancel = cancel
        self.live: dict[str, Any] = {}
        self.reports: dict[str, StageReport] = {s: StageReport(name=s) for s in stages or STAGES}

    def emit(self, **ev: Any) -> None:
        path = os.environ.get("REELFORGE_PROGRESS")  # a file the live status page follows
        if path:
            try:
                now = time.time()
                if ev.get("type") == "job" or (ev.get("type") == "stage" and ev.get("status") == "running"):
                    self.live.update(ev, since=now, progress=0.0, message="")
                self.live.update(ev, at=now)
                tmp = f"{path}.tmp"
                with open(tmp, "w", encoding="utf-8") as fh:
                    json.dump(self.live, fh)
                os.replace(tmp, path)
            except OSError:  # being read just now: the next event writes it
                pass
        if self.on_event:
            try:
                self.on_event(ev)
            except Exception:  # pragma: no cover - never let UI plumbing break the pipeline
                log.exception("event handler failed")

    def check(self) -> None:
        if self.cancel is not None and self.cancel.is_set():
            raise Cancelled()

    def progress_for(self, stage: str) -> Callable[[float, str], None]:
        def cb(frac: float, msg: str = "") -> None:
            self.check()
            self.emit(type="progress", stage=stage, progress=round(frac, 3), message=msg)
        return cb

    def run(self, stage: str, fn: Callable[[], Any], *, fatal: bool = False,
            summarize: Optional[Callable[[Any], tuple[str, Optional[float]]]] = None) -> Any:
        self.check()
        rep = self.reports[stage]
        rep.status = "running"
        self.emit(type="stage", stage=stage, status="running")
        log.info("== %s", self.labels[stage])
        t0 = time.perf_counter()
        try:
            result = fn()
        except Cancelled:
            rep.status, rep.seconds = "cancelled", time.perf_counter() - t0
            self.emit(type="stage", stage=stage, status="cancelled", seconds=rep.seconds)
            raise
        except Exception as exc:
            rep.seconds = time.perf_counter() - t0
            rep.status = "failed"
            err = exc.to_dict() if isinstance(exc, ReelForgeError) else {
                "code": "stage_failed", "message": f"{type(exc).__name__}: {exc}",
                "fix": "See the log for details; the rest of the pipeline continues with a fallback."}
            rep.error = err
            log.error("%s failed: %s", stage, err["message"], exc_info=not isinstance(exc, ReelForgeError))
            self.emit(type="stage", stage=stage, status="failed", seconds=rep.seconds, error=err)
            free_gpu_memory()
            if fatal:
                raise
            return None
        rep.seconds = time.perf_counter() - t0
        rep.status = "done"
        if summarize and result is not None:
            rep.summary, rep.confidence = summarize(result)
        log.info("   %s done in %.1f s: %s", stage, rep.seconds, rep.summary)
        self.emit(type="stage", stage=stage, status="done", seconds=round(rep.seconds, 2), summary=rep.summary,
                  confidence=rep.confidence)
        return result

    def skip(self, stage: str, why: str) -> None:
        rep = self.reports[stage]
        rep.status, rep.summary = "skipped", why
        self.emit(type="stage", stage=stage, status="skipped", summary=why)


# ----------------------------------------------------------------------------- cache helpers

def _save(layout: OutputLayout, name: str, obj: Optional[BaseModel]) -> None:
    if obj is not None:
        (layout.analysis / f"{name}.json").write_text(obj.model_dump_json(indent=1), encoding="utf-8")


def _load(layout: OutputLayout, name: str, cls: Type[M]) -> Optional[M]:
    p = layout.analysis / f"{name}.json"
    return cls.model_validate_json(p.read_text(encoding="utf-8")) if p.is_file() else None


def load_analysis(layout: OutputLayout) -> Analysis:
    run = json.loads((layout.analysis / "run.json").read_text(encoding="utf-8"))
    pr = _load(layout, "probe", ProbeResult)
    if pr is None:
        raise ReelForgeError(f"No cached analysis in {layout.root}.", "Run `reelforge run` on the reel first.")
    inp = _load(layout, "inpaint", InpaintResult)
    return Analysis(reel_id=run["reel_id"], probe=pr, source_path=run["source_path"],
                    clean_path=inp.output if inp and Path(inp.output).is_file() else None,
                    cuts=_load(layout, "cuts", CutsResult), transitions=_load(layout, "transitions", TransitionsResult),
                    stems=_load(layout, "stems", StemsResult), transcript=_load(layout, "transcript", TranscriptResult),
                    ocr=_load(layout, "ocr", OCRResult), beats=_load(layout, "beats", BeatsResult),
                    motion=_load(layout, "motion", MotionResult), textstyle=_load(layout, "textstyle", TextStyleResult),
                    layers=_load(layout, "layers", LayersResult), layers_dir=str(layout.exports / "layers"))


# ----------------------------------------------------------------------------- stage summaries

def _sum_cuts(r: CutsResult) -> tuple[str, float]:
    acc = r.accepted()
    cands = len(r.boundaries) - len(acc)
    conf = sum(b.confidence for b in acc) / len(acc) if acc else 1.0
    g = sum(1 for b in acc if b.type == "gradual")
    return (f"{len(acc)} cuts ({g} gradual), {cands} low-confidence candidates, agreement {r.agreement:.0%}",
            round(conf, 3))


def _sum_stems(r: StemsResult) -> tuple[str, Optional[float]]:
    return f"4 stems + music; vocal activity {r.vocal_activity:.0%}", None


def _sum_beats(r: BeatsResult) -> tuple[str, float]:
    return f"{len(r.beats)} beats, {len(r.downbeats)} downbeats, {r.bpm:.1f} BPM ({r.engine})", r.confidence


def _sum_speech(r: TranscriptResult) -> tuple[str, float]:
    words = sum(len(s.words) for s in r.segments)
    return f"{words} words, language {r.language} (p={r.language_probability:.2f}), {r.model}", r.confidence


def _sum_ocr(r: OCRResult) -> tuple[str, Optional[float]]:
    caps = [e for e in r.events if e.kind == "caption"]
    conf = sum(e.confidence for e in caps) / len(caps) if caps else None
    return f"{len(caps)} captions, {len(r.events) - len(caps)} persistent ({r.engine})", conf


def _sum_trans(r: TransitionsResult) -> tuple[str, Optional[float]]:
    if not r.transitions:
        return "no gradual boundaries", None
    kinds = [t.kind for t in r.transitions]
    return ", ".join(f"{kinds.count(k)} {k}" for k in sorted(set(kinds))), round(
        sum(t.confidence for t in r.transitions) / len(r.transitions), 3)


def _sum_motion(r: MotionResult) -> tuple[str, Optional[float]]:
    cons = [s for s in r.shots if s.consistent and s.kind != "static"]
    keys = sum(len(s.keys) for s in cons)
    return f"{len(cons)} of {len(r.shots)} shots with consistent zoom/pan ({keys} keyframes)", None


def _sum_textstyle(r: TextStyleResult) -> tuple[str, Optional[float]]:
    from .timeline.builder import text_layer_ok

    ok = [t for t in r.layers if text_layer_ok(t)]
    fonts = sorted({f"{t.font.family} {t.font.style}" for t in ok})
    anim = sum(1 for t in ok if t.keys)
    conf = sum(t.font.score for t in ok) / len(ok) if ok else None
    return (f"{len(ok)} editable text layers ({anim} animated), fonts: {', '.join(fonts[:4])}"
            + (" ..." if len(fonts) > 4 else "") if ok else "no text could be rebuilt", conf)


def _sum_layers(r: LayersResult) -> tuple[str, Optional[float]]:
    fx = [e.kind for e in r.effects]
    parts = [f"{len(r.overlays)} overlays", f"{len(r.regions)} masked regions"]
    parts += [f"{fx.count(k)} {k}" for k in sorted(set(fx))]
    return ", ".join(parts), None


# ----------------------------------------------------------------------------- main entry points

def run_pipeline(opts: RunOptions, on_event: Optional[EventFn] = None,
                 cancel: Optional[threading.Event] = None) -> RunResult:
    configure_model_cache()
    ctx = _Ctx(on_event, cancel)
    dev = detect_device()
    mode = "fast" if opts.mode == "fast" else "full"
    check_video_file(Path(opts.source))
    reel_id = reel_id_for(Path(opts.source))
    layout = OutputLayout(Path(opts.out_root).resolve() / reel_id).ensure()
    ctx.emit(type="job", reel_id=reel_id, out_dir=str(layout.root), device=f"{dev.kind} ({dev.name})")
    log.info("reel %s -> %s (device %s %s, mode %s)", reel_id, layout.root, dev.kind, dev.name, mode)

    # ---- import the user's downloaded video
    ing = ctx.run("import", lambda: import_local(Path(opts.source), layout.media), fatal=True,
                  summarize=lambda r: (f"{Path(r.source).name} imported", None))
    source = layout.source

    # ---- probe (+ CFR normalisation if VFR)
    def do_probe() -> ProbeResult:
        pr = probe(source)
        if pr.vfr:
            vfr_src = layout.media / "source_vfr.mp4"
            shutil.move(str(source), vfr_src)
            pr = normalize_cfr(vfr_src, source, pr)
        try:
            ffmpeg.thumbnail(source, layout.thumbnail, at=min(1.0, pr.duration / 3))
        except Exception as exc:  # thumbnail is cosmetic
            log.warning("thumbnail failed: %s", exc)
        return pr

    pr: ProbeResult = ctx.run("probe", do_probe, fatal=True, summarize=lambda r: (
        f"{r.width}x{r.height} {r.fps:.3f} fps {r.duration:.1f}s" + (" VFR->CFR" if r.normalized_to_cfr else ""),
        None))
    _save(layout, "probe", pr)
    (layout.analysis / "run.json").write_text(json.dumps({
        "reel_id": reel_id, "source": opts.source, "source_path": str(source), "mode": mode,
        "inpaint": opts.inpaint, "apply_motion": opts.apply_motion, "title": ing.title if ing else "",
        "device": f"{dev.kind} ({dev.name})"}, indent=2), encoding="utf-8")

    # ---- analyzers (failures are recorded, pipeline continues)
    from .analyzers import beats as beats_mod
    from .analyzers import cuts as cuts_mod
    from .analyzers import ocr as ocr_mod
    from .analyzers import speech as speech_mod
    from .analyzers import stems as stems_mod
    from .analyzers import transitions as trans_mod

    cuts = ctx.run("cuts", lambda: cuts_mod.detect_cuts(source, pr, dev, ctx.progress_for("cuts")), summarize=_sum_cuts)
    _save(layout, "cuts", cuts)

    trans = None
    if cuts:
        trans = ctx.run("transitions", lambda: trans_mod.classify_transitions(source, pr, cuts.accepted(),
                                                                               ctx.progress_for("transitions")),
                        summarize=_sum_trans)
        _save(layout, "transitions", trans)
    else:
        ctx.skip("transitions", "no cuts")

    stems = None
    if pr.has_audio:
        def do_stems() -> StemsResult:
            ffmpeg.extract_wav(source, layout.original_wav)
            return stems_mod.separate(layout.original_wav, layout.stems, dev, mode, ctx.progress_for("stems"))

        stems = ctx.run("stems", do_stems, summarize=_sum_stems)
        if stems is None and layout.original_wav.is_file():
            stems = StemsResult(model="none (separation failed)", original=str(layout.original_wav),
                                notes=["Demucs failed; only the original mix is available."])
        _save(layout, "stems", stems)
    else:
        for s in ("stems", "beats", "speech"):
            ctx.skip(s, "source has no audio")

    beats = None
    if stems:
        beat_src = Path(stems.music) if stems.music else layout.original_wav
        beats = ctx.run("beats", lambda: beats_mod.track_beats(beat_src, dev, ctx.progress_for("beats")),
                        summarize=_sum_beats)
        _save(layout, "beats", beats)

    transcript = None
    if stems:
        if stems.vocals and stems.vocal_activity < 0.02:
            ctx.skip("speech", f"vocals stem near-silent ({stems.vocal_activity:.0%} activity)")
        else:
            sp_src = Path(stems.vocals) if stems.vocals else layout.original_wav
            transcript = ctx.run("speech", lambda: speech_mod.transcribe(sp_src, dev, mode, ctx.progress_for("speech"),
                                                                         duration=pr.duration),
                                 summarize=_sum_speech)
            _save(layout, "transcript", transcript)

    lang = transcript.language if transcript and transcript.language_probability > 0.5 else "en"
    ocr = ctx.run("ocr", lambda: ocr_mod.detect_text(source, pr, dev, mode, language=lang, transcript=transcript,
                                                      progress=ctx.progress_for("ocr")), summarize=_sum_ocr)
    _save(layout, "ocr", ocr)

    textstyle = None
    if opts.text_layers and ocr and ocr.events:
        from .analyzers import textstyle as ts_mod

        textstyle = ctx.run("textstyle", lambda: ts_mod.analyze_text_styles(source, pr, ocr, ctx.progress_for("textstyle"),
                                                                            transcript=transcript),
                            summarize=_sum_textstyle)
        _save(layout, "textstyle", textstyle)
        if textstyle and textstyle.layers:  # the editor needs the matched fonts installed to draw them
            try:
                from . import fontlib

                faces = {(l.font.family, l.font.style): fontlib.FontFace(
                    l.font.family, l.font.style, l.font.path, l.font.source, l.font.legacy_family,
                    l.font.legacy_style) for l in textstyle.layers if l.font.path}
                new = fontlib.ensure_installed(list(faces.values()))
                if new:
                    log.info("installed %d matched font(s) for this user: %s", len(new), ", ".join(new))
            except Exception as exc:  # a font that will not install leaves the editor's fallback font
                log.warning("could not install matched fonts: %s", exc)
    else:
        ctx.skip("textstyle", "no on-screen text" if opts.text_layers else "text layers off")

    motion = None
    if opts.motion_enabled():
        from .analyzers import motion as motion_mod

        motion = ctx.run("motion", lambda: motion_mod.estimate_motion(
            source, pr, cuts.accepted() if cuts else [], ctx.progress_for("motion")), summarize=_sum_motion)
        _save(layout, "motion", motion)
    else:
        ctx.skip("motion", "fast mode (use --motion)")

    layers = None
    if opts.text_layers:
        from .analyzers import layers as layers_mod

        layers = ctx.run("layers", lambda: layers_mod.analyze_layers(
            source, pr, cuts.accepted() if cuts else [], textstyle.layers if textstyle else [],
            layout.exports / "layers", ctx.progress_for("layers")), summarize=_sum_layers)
        _save(layout, "layers", layers)
    else:
        ctx.skip("layers", "text layers off")

    from .timeline.builder import text_layer_ok

    good_text = [t for t in (textstyle.layers if textstyle else []) if text_layer_ok(t)]
    rebuilt = bool(good_text or (layers and layers.overlays))
    clean = None
    want_inpaint = opts.inpaint
    if want_inpaint is None:  # auto
        from . import inpaint as inpaint_mod

        # the rebuilt text layers replace the burned-in text, so it is painted out whenever layers were rebuilt
        # (the slowest stage: minutes per reel; `--no-inpaint` / "Off" skips it)
        want_inpaint = rebuilt and dev.has_gpu and inpaint_mod.propainter_cached()
        if not want_inpaint:
            why = ("nothing rebuilt as layers" if not rebuilt else
                   "no CUDA GPU" if not dev.has_gpu else
                   "ProPainter not downloaded (`reelforge models download --with-inpaint`)")
            ctx.skip("inpaint", f"auto: {why}; the original text stays in the footage under the layers")
    if want_inpaint and rebuilt:
        if not dev.has_gpu:
            ctx.reports["inpaint"].status = "failed"
            ctx.reports["inpaint"].error = {"code": "no_gpu", "message": "Inpainting needs a CUDA GPU.",
                                            "fix": "Run without --inpaint, or on a machine with an NVIDIA GPU."}
            ctx.emit(type="stage", stage="inpaint", status="failed", error=ctx.reports["inpaint"].error)
        else:
            from . import inpaint as inpaint_mod

            src_masks = inpaint_mod.LayerMasks(good_text, layers.overlays if layers else [], layout.exports / "layers",
                                               pr.fps, pr.width, pr.height)
            res = ctx.run("inpaint", lambda: inpaint_mod.inpaint_video(source, layout, pr, src_masks,
                                                                       ctx.progress_for("inpaint")),
                          summarize=lambda r: (f"removed {src_masks.kind} at {r.work_resolution} ({r.engine})", None))
            _save(layout, "inpaint", res)
            clean = res.output if res else None
    elif want_inpaint:
        if not dev.has_gpu:
            ctx.reports["inpaint"].status = "failed"
            ctx.reports["inpaint"].error = {"code": "no_gpu", "message": "--inpaint needs a CUDA GPU.",
                                            "fix": "Run without --inpaint, or on a machine with an NVIDIA GPU."}
            ctx.emit(type="stage", stage="inpaint", status="failed", error=ctx.reports["inpaint"].error)
        elif not ocr or not any(e.kind == "caption" for e in ocr.events):
            ctx.skip("inpaint", "no OCR captions to remove")
        else:
            from . import inpaint as inpaint_mod

            res = ctx.run("inpaint", lambda: inpaint_mod.inpaint_captions(
                source, layout, pr, ocr, ctx.progress_for("inpaint")), summarize=lambda r: (
                f"{r.masked_events} caption events removed at {r.work_resolution} ({r.engine})", None))
            _save(layout, "inpaint", res)
            clean = res.output if res else None
    elif opts.inpaint is False:
        ctx.skip("inpaint", "turned off")

    analysis = Analysis(reel_id=reel_id, probe=pr, source_path=str(source), clean_path=clean, cuts=cuts,
                        transitions=trans, stems=stems, transcript=transcript, ocr=ocr, beats=beats, motion=motion,
                        textstyle=textstyle, layers=layers, layers_dir=str(layout.exports / "layers"))
    meta = {"source": opts.source, "mode": mode, "device": f"{dev.kind} ({dev.name}, {dev.vram_gb} GB)",
            "inpaint": opts.inpaint, "apply_motion": opts.apply_motion, "title": ing.title if ing else ""}
    report_data, exports = ctx.run("timeline", lambda: _finish(layout, analysis, Corrections.load(layout.corrections),
                                                               list(ctx.reports.values()), meta, opts.apply_motion),
                                   fatal=True, summarize=lambda r: (f"{len(r[1])} files written", None))
    # re-render report so the timeline stage's own timing is included
    report_data["stages"] = [s.model_dump() for s in ctx.reports.values()]
    write_report(layout.report_json, layout.report_md, report_data)
    ctx.emit(type="done", reel_id=reel_id, out_dir=str(layout.root))
    return RunResult(reel_id=reel_id, out_dir=layout.root, report=report_data, exports=exports)


def _finish(layout: OutputLayout, a: Analysis, corr: Corrections, stages: list[StageReport], meta: dict[str, Any],
            apply_motion: bool) -> tuple[dict[str, Any], dict[str, str]]:
    tl = build_timeline(a, corr, apply_motion=apply_motion)
    (layout.analysis / "timeline.json").write_text(tl.model_dump_json(indent=1), encoding="utf-8")
    exports = write_all(tl, layout.exports)
    if a.motion:
        (layout.exports / "motion.json").write_text(a.motion.model_dump_json(indent=2), encoding="utf-8")
        exports["motion_json"] = str(layout.exports / "motion.json")
    offsets = cut_offsets(a, tl, corr.removed_cuts, corr.added_cuts)
    data = build_report(a, tl, stages, exports, meta, offsets)
    write_report(layout.report_json, layout.report_md, data)
    return data, exports


def regenerate(out_dir: Path, *, write_labels_to: Optional[Path] = None) -> RunResult:
    """Rebuild timeline + every export + report from cached analysis and corrections.json. No models run."""
    layout = OutputLayout(Path(out_dir).resolve())
    a = load_analysis(layout)
    corr = Corrections.load(layout.corrections)
    run = json.loads((layout.analysis / "run.json").read_text(encoding="utf-8"))
    prev = json.loads(layout.report_json.read_text(encoding="utf-8")) if layout.report_json.is_file() else {}
    stages = [StageReport.model_validate(s) for s in prev.get("stages", [])]
    meta = prev.get("meta", {"source": run.get("source"), "mode": run.get("mode")})
    meta["regenerated"] = True
    meta["corrections"] = {"removed_cuts": len(corr.removed_cuts), "added_cuts": len(corr.added_cuts),
                           "caption_edits": len(corr.caption_edits), "added_captions": len(corr.added_captions)}
    t0 = time.perf_counter()
    data, exports = _finish(layout, a, corr, stages, meta, bool(run.get("apply_motion")))
    log.info("regenerated %s in %.2f s", layout.root, time.perf_counter() - t0)
    if write_labels_to is not None:
        tl = Timeline.model_validate_json((layout.analysis / "timeline.json").read_text(encoding="utf-8"))
        cut_frames = [c.start for c in tl.video_tracks[0].clips[1:]]
        caps = [{"start": c.start, "end": c.end, "text": c.text} for c in tl.captions.get("OCR captions", [])]
        write_eval_labels(write_labels_to / f"{a.reel_id}.json", a.reel_id, tl.rate.fps, cut_frames, [], caps)
    return RunResult(reel_id=a.reel_id, out_dir=layout.root, report=data, exports=exports)


def options_dict(opts: RunOptions) -> dict[str, Any]:
    d = asdict(opts)
    d["out_root"] = str(d["out_root"])
    return d
