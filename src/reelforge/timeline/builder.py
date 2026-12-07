"""Analyzer results + user corrections -> one Timeline. No analysis happens here; no writer is imported."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from ..corrections import Corrections
from ..models import (BeatsResult, Boundary, CutsResult, LayersResult, MotionResult, OCRResult, ProbeResult,
                      StemsResult, TextLayer, TextStyleResult, TranscriptResult, TransitionsResult)
from .model import Caption, Clip, Marker, MediaRef, Rate, Timeline, Track, Transition

log = logging.getLogger(__name__)

TRANSITION_MAP = {"dissolve": "cross_dissolve", "fade_black": "dip_black", "fade_white": "dip_white"}
CAPTION_MAX_CHARS = 84  # two lines of ~42
CAPTION_MAX_SECONDS = 5.0
CAPTION_GAP = 0.6


@dataclass
class Analysis:
    """Everything the builder may use. Any field may be None if its stage was skipped or failed."""

    reel_id: str
    probe: ProbeResult
    source_path: str  # media/source.mp4 (possibly CFR-normalised)
    clean_path: Optional[str] = None  # media/clean.mp4 from --inpaint
    cuts: Optional[CutsResult] = None
    transitions: Optional[TransitionsResult] = None
    stems: Optional[StemsResult] = None
    transcript: Optional[TranscriptResult] = None
    ocr: Optional[OCRResult] = None
    beats: Optional[BeatsResult] = None
    motion: Optional[MotionResult] = None
    textstyle: Optional[TextStyleResult] = None
    layers: Optional[LayersResult] = None
    layers_dir: Optional[str] = None  # where the overlay PNGs are (exports/layers)


CAPTION_MIN_CONF = 0.5  # weaker OCR events stay in text_events.json and the review screen, not in captions.srt
TEXT_LAYER_SHORT_FONT = 0.6  # two or three letters fit many faces: a weak match is usually a misread scrap
TEXT_LAYER_MIN_FONT = 0.5  # glyph-shape match (IoU) below this: the font is a guess; keep the text as a marker
TEXT_LAYER_MIN_CONF = 0.35
TEXT_LAYER_MIN_PX = 18.0  # smaller text (signs, timestamps, tiny print in the scene) is rebuilt only on a strong match
TEXT_LAYER_SMALL_FONT = 0.8


def text_layer_ok(tl: TextLayer) -> bool:
    if tl.size < TEXT_LAYER_MIN_PX and tl.font.score < TEXT_LAYER_SMALL_FONT:
        return False
    letters = sum(c.isalnum() for c in tl.text)
    if letters <= 3 and tl.font.score < TEXT_LAYER_SHORT_FONT:
        return False
    return tl.font.score >= TEXT_LAYER_MIN_FONT and tl.confidence >= TEXT_LAYER_MIN_CONF


def _text_layers(a: Analysis, corr: Corrections) -> tuple[list[TextLayer], list[TextLayer]]:
    """(rebuilt, too uncertain) with the user's caption edits applied (text, timing, deletion)."""
    good, weak = [], []
    for tl in (a.textstyle.layers if a.textstyle else []):
        e = corr.edit_for(tl.event_id)
        if e and e.deleted:
            continue
        if e:
            text = e.text
            if text is not None and tl.part is not None:  # one line of a split block: its own line of the edit
                parts = text.split(chr(10))
                text = parts[tl.part] if len(parts) > tl.part else tl.text
            upd = {k: v for k, v in (("text", text), ("start", e.start), ("end", e.end)) if v is not None}
            tl = tl.model_copy(update=upd)
        (good if text_layer_ok(tl) else weak).append(tl)
    return good, weak


def final_boundaries(cuts: Optional[CutsResult], corr: Corrections, n_frames: int, fps: float,
                     false_cuts: Optional[list[int]] = None) -> list[Boundary]:
    """Accepted cuts, minus the user's removals and cuts that are a flash / freeze inside one shot."""
    drop = list(corr.removed_cuts) + list(false_cuts or [])
    bounds = [b for b in (cuts.accepted() if cuts else []) if not any(abs(b.frame - r) <= 1 for r in drop)]
    for f in corr.added_cuts:
        if 0 < f < n_frames and not any(abs(b.frame - f) <= 1 for b in bounds):
            bounds.append(Boundary(frame=f, time=f / fps, type="hard", confidence=1.0, start_frame=f, end_frame=f,
                                   sources=["manual"]))
    return sorted(bounds, key=lambda b: b.frame)


def _audio_frames(path: str, rate: Rate, fallback: int) -> int:
    try:
        import soundfile as sf

        return rate.to_frames(sf.info(path).duration)
    except Exception:  # pragma: no cover
        return fallback


def _shot_name(i: int, b: Optional[Boundary], tr: Optional[Transition], raw_kind: Optional[str]) -> str:
    if b is None:
        return f"S{i:02d} | start"
    if "manual" in b.sources:
        return f"S{i:02d} | manual cut"
    src = "+".join("TN" if s == "transnetv2" else "SD" for s in b.sources)
    kind = b.type if b.type == "hard" else f"gradual>{raw_kind or '?'}"
    return f"S{i:02d} | {kind} | {b.confidence:.2f} | {src}"


def _transcript_captions(tr: TranscriptResult) -> list[Caption]:
    caps: list[Caption] = []
    words = [w for s in tr.segments for w in s.words]
    if not words:
        for i, s in enumerate(tr.segments):
            caps.append(Caption(id=f"tr{i:03d}", start=s.start, end=s.end, text=s.text))
        return caps
    cur: list = []
    for w in words:
        if cur:
            text_len = sum(len(x.text) + 1 for x in cur) + len(w.text)
            if (text_len > CAPTION_MAX_CHARS or w.start - cur[-1].end > CAPTION_GAP
                    or w.end - cur[0].start > CAPTION_MAX_SECONDS):
                caps.append(Caption(id=f"tr{len(caps):03d}", start=cur[0].start, end=cur[-1].end,
                                    text=" ".join(x.text for x in cur)))
                cur = []
        cur.append(w)
    if cur:
        caps.append(Caption(id=f"tr{len(caps):03d}", start=cur[0].start, end=cur[-1].end,
                            text=" ".join(x.text for x in cur)))
    return caps


def _apply_caption_edits(caps: list[Caption], corr: Corrections, prefix: str) -> list[Caption]:
    out = []
    for c in caps:
        e = corr.edit_for(c.id)
        if e and e.deleted:
            continue
        if e:
            c = c.model_copy(update={k: v for k, v in (("text", e.text), ("start", e.start), ("end", e.end))
                                     if v is not None})
        out.append(c)
    for n in corr.added_captions:
        if n.id.startswith(prefix):
            out.append(Caption(id=n.id, start=n.start, end=n.end, text=n.text))
    return sorted(out, key=lambda c: c.start)


def build_timeline(a: Analysis, corr: Optional[Corrections] = None, *, apply_motion: bool = False) -> Timeline:
    corr = corr or Corrections()
    p = a.probe
    rate = Rate(num=p.fps_num, den=p.fps_den)
    n = a.cuts.frame_count if a.cuts else p.frame_count
    notes: list[str] = []

    video_src = a.clean_path or a.source_path
    media = [MediaRef(id="src", path=video_src, name=Path(video_src).name, duration_frames=n, has_video=True,
                      has_audio=p.has_audio, width=p.width, height=p.height, audio_channels=p.audio_channels,
                      sample_rate=p.audio_sample_rate)]
    if a.clean_path:
        media.append(MediaRef(id="ref", path=a.source_path, name=Path(a.source_path).name, duration_frames=n,
                              has_video=True, has_audio=p.has_audio, width=p.width, height=p.height,
                              audio_channels=p.audio_channels, sample_rate=p.audio_sample_rate))
        notes.append("V1 uses media/clean.mp4 (captions inpainted); V2 reference is the untouched original.")
    ref_id = "ref" if a.clean_path else "src"

    # ---- V1: source split at cuts
    false_cuts = a.layers.false_cuts if a.layers else []
    bounds = final_boundaries(a.cuts, corr, n, rate.fps, false_cuts)
    if false_cuts:
        notes.append(f"Cut-detector boundaries at frames {false_cuts} are a flash / freeze inside one shot: not cut.")
    trans_by_frame = {t.boundary_frame: t for t in (a.transitions.transitions if a.transitions else [])}
    edges = [0] + [b.frame for b in bounds] + [n]
    v1 = Track(name="V1 Shots", kind="video")
    motion_by_shot = {m.shot_index: m for m in (a.motion.shots if a.motion else [])}
    for i in range(len(edges) - 1):
        s, e = edges[i], edges[i + 1]
        if e <= s:
            continue
        b = bounds[i - 1] if i > 0 else None
        tr: Optional[Transition] = None
        raw_kind = None
        if b is not None and b.type == "gradual" and b.frame in trans_by_frame:
            g = trans_by_frame[b.frame]
            raw_kind = g.kind
            if g.kind in TRANSITION_MAP:
                prev_len = s - edges[i - 1]
                next_len = e - s
                d = g.end_frame - g.start_frame + 1
                d = max(2, min(d, 2 * min(prev_len, next_len) - 2, 2 * s, 2 * (n - s)))
                tr = Transition(kind=TRANSITION_MAP[g.kind], duration=d, confidence=g.confidence)  # type: ignore
            else:
                notes.append(f"Gradual transition at frame {b.frame} classified 'other' ({g.detail}); "
                             "left as a hard cut.")
        clip = Clip(id=f"v1_{i + 1:02d}", name=_shot_name(i + 1, b, tr, raw_kind), media_id="src", start=s, end=e,
                    src_in=s, src_out=e, transition_in=tr,
                    note=(f"boundary conf {b.confidence:.2f}, sources {', '.join(b.sources)}" if b else "first shot"))
        m = motion_by_shot.get(i + 1)
        if apply_motion and m and m.consistent and m.kind != "static":
            clip.motion = [{"frame": float(rate.to_frames(k.time) - s), "scale": k.scale, "tx": k.tx, "ty": k.ty,
                            "rotation": k.rotation} for k in m.keys]
        v1.clips.append(clip)

    v2 = Track(name="V2 Reference", kind="video", clips=[
        Clip(id="v2_ref", name="Reference: original reel (disabled)", media_id=ref_id, start=0, end=n, src_in=0,
             src_out=n, enabled=False)])

    # ---- audio
    audio_tracks: list[Track] = []
    st = a.stems
    if st and st.music:
        media.append(MediaRef(id="music", path=st.music, name="music.wav", has_video=False, has_audio=True,
                              duration_frames=_audio_frames(st.music, rate, n), audio_channels=2,
                              sample_rate=st.sample_rate))
        media.append(MediaRef(id="vocals", path=st.vocals or "", name="vocals.wav", has_video=False, has_audio=True,
                              duration_frames=_audio_frames(st.vocals or "", rate, n), audio_channels=2,
                              sample_rate=st.sample_rate))
        for tid, mid, label in (("a1", "music", "Music stem (drums+bass+other)"), ("a2", "vocals", "Vocals stem")):
            mr = next(m for m in media if m.id == mid)
            end = min(n, mr.duration_frames)
            audio_tracks.append(Track(name=f"{tid.upper()} {label}", kind="audio", clips=[
                Clip(id=f"{tid}_{mid}", name=label, media_id=mid, start=0, end=end, src_in=0, src_out=end)]))
    if st and st.original:
        media.append(MediaRef(id="orig", path=st.original, name="original.wav", has_video=False, has_audio=True,
                              duration_frames=_audio_frames(st.original, rate, n), audio_channels=2,
                              sample_rate=st.sample_rate))
        mr = media[-1]
        end = min(n, mr.duration_frames)
        enabled = not bool(st.music)
        audio_tracks.append(Track(name=f"A{len(audio_tracks) + 1} Original mix", kind="audio", clips=[
            Clip(id="a_orig", name="Original mix" + ("" if enabled else " (disabled reference)"), media_id="orig",
                 start=0, end=end, src_in=0, src_out=end, enabled=enabled)]))
        if enabled:
            notes.append("Stem separation unavailable: the original mix is enabled on the only audio track.")
    if not p.has_audio:
        notes.append("Source has no audio track.")

    # ---- markers
    markers: list[Marker] = []
    if a.beats:
        downs = {round(d, 3) for d in a.beats.downbeats}
        bar = 0
        for i, t in enumerate(a.beats.beats):
            f = rate.to_frames(t)
            if f >= n:
                continue
            if round(t, 3) in downs:
                bar += 1
                markers.append(Marker(frame=f, name=f"Downbeat {bar}", kind="downbeat",
                                      comment=f"{t:.3f}s, {a.beats.bpm:.1f} BPM ({a.beats.engine})"))
            else:
                markers.append(Marker(frame=f, name=f"Beat {i + 1}", kind="beat", comment=f"{t:.3f}s"))
    if a.cuts:
        for b in a.cuts.boundaries:
            if b.confidence < a.cuts.accepted_threshold and not any(abs(b.frame - r) <= 1 for r in corr.removed_cuts) \
                    and not any(abs(b.frame - x) <= 1 for x in corr.added_cuts):
                markers.append(Marker(frame=b.frame, name=f"Possible cut ({b.confidence:.2f})", kind="cut_candidate",
                                      comment=f"{b.type}; sources {', '.join(b.sources)}; not applied"))
    ocr_events = a.ocr.events if a.ocr else []
    styles = a.textstyle.layers if a.textstyle else []

    def style_of(ev) -> str:
        """The matched font and look of this text, for restyling captions by hand (Premiere has no styled text)."""
        for t in styles:
            if t.event_id == ev.id or (ev.text in t.text.split(chr(10)) and t.start < ev.end and ev.start < t.end):
                look = [f"font {t.font.family} {t.font.style} {t.size:.0f}px (match {t.font.score:.2f})",
                        f"fill {t.fill}", f"align {t.align}"]
                if t.stroke:
                    look.append(f"outline {t.stroke} {t.stroke_width:.0f}px")
                if t.shadow:
                    look.append(f"shadow {t.shadow} {t.shadow_distance:.0f}px at {t.shadow_angle:.0f}deg")
                if t.background:
                    look.append(f"box {t.background} padding {t.background_padding:.0f}px")
                if t.animation != "static":
                    look.append(f"animation {t.animation}")
                return "; " + ", ".join(look)
        return ""

    for ev in ocr_events:
        e = corr.edit_for(ev.id)
        if e and e.deleted:
            continue
        text = e.text if e and e.text is not None else ev.text
        start = e.start if e and e.start is not None else ev.start
        end = e.end if e and e.end is not None else ev.end
        f0, f1 = rate.to_frames(start), rate.to_frames(end)
        markers.append(Marker(
            frame=f0, duration=max(0, f1 - f0), kind="text",
            name=("Text: " if ev.kind == "caption" else "Overlay: ") + text.replace("\n", " ")[:48],
            comment=(f"{ev.kind}; box x={ev.bbox.x:.3f} y={ev.bbox.y:.3f} w={ev.bbox.w:.3f} h={ev.bbox.h:.3f} "
                     f"(fraction of frame, top-left); line height ~{ev.font_px:.0f}px of {p.height}; "
                     f"colour {ev.color}; {ev.lines} line(s); conf {ev.confidence:.2f}" + style_of(ev))))
    if a.motion and not apply_motion:
        for m in a.motion.shots:
            if m.consistent and m.kind != "static" and m.keys:
                markers.append(Marker(frame=rate.to_frames(m.start), duration=rate.to_frames(m.end - m.start),
                                      kind="motion", name=f"Motion S{m.shot_index:02d}: {m.kind}",
                                      comment=f"scale {m.keys[0].scale:.3f}->{m.keys[-1].scale:.3f}, "
                                              f"pan {m.keys[-1].tx:+.3f},{m.keys[-1].ty:+.3f} (see exports/motion.json)"))
    # ---- rebuilt layers and effects
    text_layers, weak_text = _text_layers(a, corr)
    for tl in weak_text:
        f0, f1 = rate.to_frames(tl.start), rate.to_frames(tl.end)
        markers.append(Marker(frame=f0, duration=max(0, f1 - f0), kind="layer",
                              name="Text not rebuilt: " + tl.text.replace(chr(10), " ")[:40],
                              comment=f"closest font {tl.font.family} {tl.font.style} (match {tl.font.score:.2f}) is "
                                      "too uncertain; left in the picture"))
    layers = a.layers or LayersResult()
    overlays = []
    for o in layers.overlays:
        img = Path(a.layers_dir or "") / o.image
        if img.is_file():
            overlays.append(o.model_copy(update={"image": str(img.resolve())}))
            markers.append(Marker(frame=rate.to_frames(o.start), duration=rate.to_frames(o.end - o.start),
                                  kind="layer", name=f"Overlay {o.id}: {o.kind}",
                                  comment=f"cut out to {img.name} (confidence {o.confidence:.2f})"))
    for r in layers.regions:
        markers.append(Marker(frame=rate.to_frames(r.start), duration=rate.to_frames(r.end - r.start), kind="layer",
                              name=f"Masked region {r.id}: {r.kind} {r.shape}",
                              comment=f"box x={r.bbox.x:.3f} y={r.bbox.y:.3f} w={r.bbox.w:.3f} h={r.bbox.h:.3f}; "
                                      f"{r.detail}"))
    for e in layers.effects:
        label = {"freeze": "Freeze frame", "flash": "Flash"}.get(e.kind, e.kind)
        markers.append(Marker(frame=rate.to_frames(e.start), duration=rate.to_frames(e.end - e.start), kind="effect",
                              name=f"{label} ({e.end - e.start:.2f}s)", comment=f"{e.detail}; conf {e.confidence:.2f}"))
    markers.sort(key=lambda m: (m.frame, m.kind))

    # ---- captions
    captions: dict[str, list[Caption]] = {}
    ocr_caps = [Caption(id=ev.id, start=ev.start, end=ev.end, text=ev.text, x=ev.bbox.x, y=ev.bbox.y, w=ev.bbox.w,
                        h=ev.bbox.h, color=ev.color, font_px=ev.font_px) for ev in ocr_events
                if ev.kind == "caption" and ev.confidence >= CAPTION_MIN_CONF]
    captions["OCR captions"] = _apply_caption_edits(ocr_caps, corr, "ocr")
    if a.transcript:
        captions["Transcript"] = _apply_caption_edits(_transcript_captions(a.transcript), corr, "tr")

    return Timeline(name=f"ReelForge {a.reel_id}", rate=rate, width=p.width, height=p.height, duration=n,
                    media=media, video_tracks=[v1, v2], audio_tracks=audio_tracks, markers=markers,
                    captions=captions, text_layers=text_layers, overlays=overlays, regions=layers.regions,
                    effects=layers.effects, notes=notes)
