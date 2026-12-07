"""report.json + report.md: what was reconstructed, how reliable each part is, what failed, runtimes."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from .analyzers.beats import cut_beat_offsets, summarize_offsets
from .models import CutBeatOffset, StageReport
from .timeline.builder import Analysis, final_boundaries
from .timeline.model import Timeline

DISCLAIMER = (
    "A reel is a single flattened video with one mixed audio track. Nothing here is the creator's original "
    "project: every layer below is *reconstructed* by analysis and carries a confidence estimate."
)


def _fmt_conf(c: Optional[float]) -> str:
    return "-" if c is None else f"{c:.2f}"


def cut_offsets(a: Analysis, tl: Timeline, removed: list[int], added: list[int]) -> list[CutBeatOffset]:
    if not a.beats:
        return []
    from .corrections import Corrections

    bounds = final_boundaries(a.cuts, Corrections(removed_cuts=removed, added_cuts=added), tl.duration, tl.rate.fps,
                              a.layers.false_cuts if a.layers else None)
    return cut_beat_offsets([b.frame / tl.rate.fps for b in bounds], a.beats.beats, a.beats.downbeats)


def build_report(a: Analysis, tl: Timeline, stages: list[StageReport], exports: dict[str, str],
                 meta: dict[str, Any], offsets: list[CutBeatOffset]) -> dict[str, Any]:
    p = a.probe
    v1 = tl.video_tracks[0].clips
    reconstructed = []
    reconstructed.append({
        "layer": "Edit (V1 cuts)",
        "how": "TransNetV2 shot-boundary model, cross-checked with PySceneDetect",
        "reliability": (f"{len(v1) - 1} cuts; detector agreement {a.cuts.agreement:.0%}" if a.cuts
                        else "cut detection failed — V1 is one uncut shot"),
    })
    if a.transitions:
        kinds = [t.kind for t in a.transitions.transitions]
        reconstructed.append({"layer": "Transitions", "how": "luminance + frame-blend analysis of gradual boundaries",
                              "reliability": ", ".join(f"{kinds.count(k)} {k}" for k in sorted(set(kinds))) or "none"})
    if a.stems:
        reconstructed.append({"layer": "Music / vocals", "how": "Demucs htdemucs source separation",
                              "reliability": f"vocal activity {a.stems.vocal_activity:.0%}; separation quality "
                                             "not measurable without the original multitrack"})
    if a.beats:
        reconstructed.append({"layer": "Beat grid", "how": a.beats.engine,
                              "reliability": f"{len(a.beats.beats)} beats @ {a.beats.bpm:.1f} BPM, "
                                             f"confidence {a.beats.confidence:.2f}"})
    if a.transcript:
        reconstructed.append({"layer": "Speech (Transcript SRT)", "how": f"faster-whisper {a.transcript.model}",
                              "reliability": f"language {a.transcript.language} "
                                             f"(p={a.transcript.language_probability:.2f}), mean word prob "
                                             f"{a.transcript.confidence:.2f}"})
    if a.ocr:
        caps = [e for e in a.ocr.events if e.kind == "caption"]
        pers = [e for e in a.ocr.events if e.kind == "persistent"]
        mean = sum(e.confidence for e in caps) / len(caps) if caps else None
        reconstructed.append({"layer": "On-screen text (Captions SRT + markers)", "how": a.ocr.engine,
                              "reliability": f"{len(caps)} captions (mean conf {_fmt_conf(mean)}), "
                                             f"{len(pers)} persistent overlays"})
    if a.motion:
        cons = [s for s in a.motion.shots if s.consistent and s.kind != "static"]
        reconstructed.append({"layer": "Zoom / pan / rotation keyframes",
                              "how": "ORB + RANSAC similarity on every frame, simplified to the fewest keys",
                              "reliability": f"{len(cons)} of {len(a.motion.shots)} shots with a consistent track, "
                                             f"{sum(len(s.keys) for s in cons)} keyframes (markers; applied to V1 "
                                             "only with --apply-motion)"})
    if tl.text_layers:
        fonts = sorted({f"{t.font.family} {t.font.style}" for t in tl.text_layers})
        anim = [t for t in tl.text_layers if t.keys]
        reconstructed.append({"layer": "Editable text (FilmCraft text layers)",
                              "how": "colour / outline / shadow / box measured on the pixels, font matched by glyph "
                                     "shape, position / scale / rotation / opacity tracked on every frame",
                              "reliability": f"{len(tl.text_layers)} layers, fonts {', '.join(fonts)}; {len(anim)} "
                                             f"animated ({sum(len(t.keys) for t in anim)} keyframes); mean font match "
                                             f"{sum(t.font.score for t in tl.text_layers) / len(tl.text_layers):.2f}"})
    if tl.overlays:
        reconstructed.append({"layer": "Overlays (stickers / logos)", "how": "pixels that stay fixed across shots, "
                              "cut out to transparent PNGs", "reliability": f"{len(tl.overlays)} overlays"})
    if tl.regions:
        reconstructed.append({"layer": "Masked insets (picture-in-picture / split)",
                              "how": "persistent outlines; the inset is the footage again with a mask",
                              "reliability": f"{len(tl.regions)} regions"})
    if tl.effects:
        k = [e.kind for e in tl.effects]
        reconstructed.append({"layer": "Effects", "how": "frame-difference and brightness analysis (markers)",
                              "reliability": ", ".join(f"{k.count(x)} {x}" for x in sorted(set(k)))})

    not_reconstructed = [
        "Original source clips beyond what appears in the reel (V1 references the flattened reel itself).",
        "Editable styled text in Premiere: FCP7 XML cannot carry it. Premiere gets SRT caption tracks and 'Text:' "
        "markers; the editable text layers are in the FilmCraft project.",
        "Fonts that are not free (e.g. Instagram's own, Proxima Nova, SF Pro) are replaced by the closest free face "
        "(alternatives are listed per layer). Text whose font match is weak stays in the picture as a marker.",
        "Colour grading, speed ramps, blurs / glows, soft shadows and semi-transparent parts of stickers.",
        "Insets and overlays that only ever appear over one still shot (they cannot be told from the footage).",
        "Separate sound effects (they stay inside the music or vocals stem).",
    ]
    if tl.text_layers and not a.clean_path:
        not_reconstructed.append("The original burned-in text is still in the footage under the text layers "
                                 "(inpainting did not run); hide or move a layer and the old text shows.")
    if a.transitions and any(t.kind != "other" for t in a.transitions.transitions):
        not_reconstructed.append("Transitions are re-created as Premiere transitions, but the original transition "
                                 "is also baked into the source pixels of V1.")

    return {
        "reel_id": a.reel_id,
        "generated": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "disclaimer": DISCLAIMER,
        "meta": meta,
        "probe": p.model_dump(),
        "stages": [s.model_dump() for s in stages],
        "reconstructed": reconstructed,
        "not_reconstructed": not_reconstructed,
        "cuts": [{"shot": c.name, "start_frame": c.start, "end_frame": c.end,
                  "start_s": round(tl.rate.to_seconds(c.start), 3),
                  "transition": c.transition_in.kind if c.transition_in else None} for c in v1],
        "cut_beat_offsets": [o.model_dump() for o in offsets],
        "cut_beat_summary": summarize_offsets(offsets) if offsets else None,
        "timeline_notes": tl.notes,
        "analysis_notes": {name: getattr(getattr(a, name), "notes", []) for name in
                           ("cuts", "transitions", "stems", "transcript", "ocr", "beats", "motion", "textstyle",
                            "layers")
                           if getattr(a, name) is not None},
        "exports": exports,
        "premiere_import": PREMIERE_STEPS,
        "filmcraft_import": FILMCRAFT_STEPS if "filmcraft_project" in exports else [],
        "filmcraft_status": _filmcraft_status(exports),
        "capcut": _capcut_status(exports),
        "layers": _layers_summary(tl),
    }


def _capcut_status(exports: dict[str, str]) -> dict[str, Any]:
    p = exports.get("capcut_status")
    try:
        st = json.loads(Path(p).read_text(encoding="utf-8")) if p else {}
    except (OSError, ValueError):
        st = {}
    if st.get("ok"):
        st["steps"] = CAPCUT_STEPS_INSTALLED if st.get("installed") else CAPCUT_STEPS_ZIP
    return st


CAPCUT_STEPS_INSTALLED = [
    "Open CapCut desktop: the draft is listed under Projects (restart CapCut if it was open during the export).",
    "Tracks: the main track holds the shots (transitions over the cuts), a hidden reference track holds the original "
    "reel (click its eye to compare), then 'Inset video (masked)', 'Overlay' and 'Text' tracks and the audio stems.",
    "Click a text clip to edit it: its font, colour, outline, shadow, spacing and keyframes are set.",
]
CAPCUT_STEPS_ZIP = [
    "Unzip exports/capcut_draft.zip into CapCut's drafts folder (Windows: "
    r"%LOCALAPPDATA%\CapCut\User Data\Projects\com.lveditor.draft; "
    "macOS: ~/Movies/CapCut/User Data/Projects/com.lveditor.draft) and restart CapCut.",
    "The draft points at the media in this job folder by absolute path: keep the job folder where it is.",
]


def _layers_summary(tl: Timeline) -> dict[str, Any]:
    return {
        "text": [{"id": t.event_id if t.part is None else f"{t.event_id}.{t.part + 1}", "text": t.text, "start": t.start, "end": t.end,
                  "font": f"{t.font.family} {t.font.style}", "font_match": t.font.score, "source": t.font.source,
                  "alternatives": [f"{g.family} {g.style}" for g in t.alternatives[:3]], "size": t.size,
                  "align": t.align, "fill": t.fill, "stroke": t.stroke, "stroke_width": t.stroke_width,
                  "shadow": t.shadow, "shadow_distance": t.shadow_distance, "shadow_angle": t.shadow_angle,
                  "background": t.background, "background_padding": t.background_padding,
                  "animation": t.animation, "keys": len(t.keys), "position": t.position,
                  "confidence": t.confidence} for t in tl.text_layers],
        "overlays": [{"id": o.id, "kind": o.kind, "start": o.start, "end": o.end, "image": Path(o.image).name,
                      "bbox": o.bbox.model_dump(), "confidence": o.confidence} for o in tl.overlays],
        "regions": [{"id": r.id, "kind": r.kind, "shape": r.shape, "start": r.start, "end": r.end,
                     "bbox": r.bbox.model_dump(), "corner_radius": r.corner_radius, "confidence": r.confidence,
                     "detail": r.detail} for r in tl.regions],
        "effects": [e.model_dump() for e in tl.effects],
    }


FILMCRAFT_STEPS = [
    "In FilmCraft: File > Open Project... > exports/timeline.fcproj (or double-click it).",
    "The sequence opens with V1 = shots (transitions over the cuts), V2 = disabled reference, then the rebuilt "
    "layers: 'Inset video (masked)', 'Overlay' and 'Text' tracks (double-click a text clip to edit it; its font, "
    "colours and keyframes are in the Effect Controls). A1 = music, A2 = vocals, A3 = disabled original, and "
    "caption tracks for the speech transcript and any on-screen text that was not rebuilt.",
    "Media is linked by absolute path to this reel's media/ and stems/ folders: keep the output folder where it is, "
    "or relink in FilmCraft if you move it.",
    "To rebuild it yourself: File > Import... > exports/timeline_filmcraft.xml, then import the SRTs.",
]


def _filmcraft_status(exports: dict[str, Any]) -> dict[str, Any] | None:
    p = exports.get("filmcraft_status")
    if not p:
        return None
    try:
        return json.loads(Path(p).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


PREMIERE_STEPS = [
    "In Premiere Pro: File > Import... > exports/timeline.xml. A bin with the sequence and media appears.",
    "Open the sequence. V1 = shots, V2 = disabled reference, A1 = music, A2 = vocals, A3 = disabled original.",
    "Captions: File > Import... > exports/captions.srt (and transcript.srt), then drag each onto the sequence; "
    "Premiere creates a caption track. Use the 'Text:' markers' comments for position, size and colour.",
    "If timeline.xml fails to import, try exports/timeline_otio.xml (written by OpenTimelineIO's FCP7 adapter).",
    "If media shows offline, right-click > Link Media and point at the reel's media/ and stems/ folders.",
]


def render_md(r: dict[str, Any]) -> str:
    L: list[str] = []
    L.append(f"# ReelForge report: {r['reel_id']}\n")
    L.append(f"> {r['disclaimer']}\n")
    m = r["meta"]
    p = r["probe"]
    L.append(f"- Source: `{m.get('source', '')}`")
    L.append(f"- Mode: {m.get('mode')} · device: {m.get('device')} · generated {r['generated']}")
    L.append(f"- Video: {p['width']}x{p['height']} @ {p['fps_num']}/{p['fps_den']} fps, {p['duration']:.2f} s, "
             f"{p['frame_count']} frames" + (f", **VFR** ({p['vfr_detail']})" if p['vfr'] else "")
             + (" — normalised to CFR" if p.get("normalized_to_cfr") else ""))
    L.append("")
    L.append("## Stages\n")
    L.append("| Stage | Status | Time | Confidence | Summary |")
    L.append("|---|---|---:|---:|---|")
    for s in r["stages"]:
        L.append(f"| {s['name']} | {s['status']} | {s['seconds']:.1f} s | {_fmt_conf(s['confidence'])} | "
                 f"{(s['summary'] or '').replace('|', '/')} |")
    total = sum(s["seconds"] for s in r["stages"])
    L.append(f"\nTotal runtime: {total:.1f} s\n")
    failed = [s for s in r["stages"] if s["status"] == "failed"]
    if failed:
        L.append("### Failures\n")
        for s in failed:
            e = s.get("error") or {}
            L.append(f"- **{s['name']}**: {e.get('message', '')}" + (f" — fix: {e['fix']}" if e.get("fix") else ""))
        L.append("")
    L.append("## What was reconstructed\n")
    L.append("| Layer | How | Reliability |")
    L.append("|---|---|---|")
    for x in r["reconstructed"]:
        L.append(f"| {x['layer']} | {x['how']} | {x['reliability']} |")
    L.append("\n## Not reconstructed\n")
    L += [f"- {x}" for x in r["not_reconstructed"]]
    L.append("\n## Cuts\n")
    L.append("| Shot | Boundary | Confidence | Detectors | Start (s) | Frames | Transition in |")
    L.append("|---|---|---:|---|---:|---|---|")
    for c in r["cuts"]:
        # clip names are "S03 | hard | 0.97 | TN+SD" (readable in Premiere); split them into columns here
        parts = [x.strip() for x in str(c["shot"]).split("|")] + ["", "", ""]
        shot, kind, conf, det = parts[0], parts[1], parts[2], parts[3]
        L.append(f"| {shot} | {kind} | {conf or '-'} | {det or '-'} | {c['start_s']:.3f} | "
                 f"{c['start_frame']}-{c['end_frame']} | {c['transition'] or ''} |")
    if r.get("cut_beat_summary"):
        L.append(f"\n## Cuts vs beats\n\n**{r['cut_beat_summary']}.**\n")
        L.append("| Cut (s) | Nearest beat (s) | Offset (ms) | Downbeat |")
        L.append("|---:|---:|---:|---|")
        for o in r["cut_beat_offsets"]:
            L.append(f"| {o['cut_time']:.3f} | {o['beat_time'] if o['beat_time'] is not None else '-'} | "
                     f"{o['offset_ms'] if o['offset_ms'] is not None else '-'} | {'yes' if o['on_downbeat'] else ''} |")
    lay = r.get("layers") or {}
    if lay.get("text"):
        L.append("\n## Editable text layers\n")
        L.append("| Text | Time (s) | Font (match) | Size | Fill | Outline | Shadow | Box | Animation |")
        L.append("|---|---|---|---:|---|---|---|---|---|")
        for t in lay["text"]:
            txt = t["text"].replace("\n", " / ").replace("|", "/")[:40]
            outline = f"{t['stroke']} {t['stroke_width']:g}px" if t["stroke"] else "-"
            shadow = f"{t['shadow']} {t['shadow_distance']:g}px" if t["shadow"] else "-"
            L.append(f"| {txt} | {t['start']:.2f}-{t['end']:.2f} | {t['font']} ({t['font_match']:.2f}) | "
                     f"{t['size']:.0f} | {t['fill']} | {outline} | {shadow} | {t['background'] or '-'} | "
                     f"{t['animation']} ({t['keys']} keys) |")
    if lay.get("overlays") or lay.get("regions") or lay.get("effects"):
        L.append("\n## Layers and effects\n")
        for o in lay.get("overlays", []):
            L.append(f"- Overlay {o['id']} ({o['kind']}), {o['start']:.2f}-{o['end']:.2f} s: `exports/layers/{o['image']}`")
        for g in lay.get("regions", []):
            L.append(f"- Masked {g['kind']} {g['shape']}, {g['start']:.2f}-{g['end']:.2f} s ({g['detail']})")
        for e in lay.get("effects", []):
            L.append(f"- {e['kind'].title()} {e['start']:.2f}-{e['end']:.2f} s: {e['detail']}")
    notes = [n for ns in r["analysis_notes"].values() for n in ns] + r["timeline_notes"]
    if notes:
        L.append("\n## Notes\n")
        L += [f"- {n}" for n in notes]
    cc = r.get("capcut") or {}
    if cc.get("ok"):
        L.append("\n## Open in CapCut\n")
        L += [f"{i}. {s}" for i, s in enumerate(cc.get("steps", []), 1)]
        L.append(f"\nDraft '{cc.get('name')}': {cc.get('v1_clips')} shots, {cc.get('transitions')} transition(s), "
                 f"{cc.get('text_layers')} text layers ({cc.get('keyframes')} keyframes), {cc.get('overlays')} overlays, "
                 f"{cc.get('insets')} insets, {cc.get('audio_tracks')} audio tracks.")
        L += [f"- warning: {w}" for w in cc.get("warnings") or []]
    fc = r.get("filmcraft_status") or {}
    if r.get("filmcraft_import"):
        L.append("\n## Open in FilmCraft\n")
        L += [f"{i}. {s}" for i, s in enumerate(r["filmcraft_import"], 1)]
        L.append(f"\nChecked with {fc.get('filmcraft', 'FilmCraft')}: {fc.get('v1_clips', '?')} shots on V1, "
                 f"{fc.get('transitions', '?')} transition(s), {fc.get('linked_media', '?')} media linked, "
                 f"{len(fc.get('offline_media') or [])} offline.")
        if fc.get("warnings"):
            L += [f"- FilmCraft warning: {w}" for w in fc["warnings"]]
    elif fc and not fc.get("ok"):
        L.append(f"\n## FilmCraft\n\nNo .fcproj written: {fc.get('reason')}. exports/timeline.xml also imports "
                 "into FilmCraft (File > Import...).")
    L.append("\n## Open in Premiere Pro\n")
    L += [f"{i}. {s}" for i, s in enumerate(r["premiere_import"], 1)]
    L.append("\n## Exports\n")
    L += [f"- {k}: `{v}`" for k, v in r["exports"].items()]
    return "\n".join(L) + "\n"


def write_report(path_json: Path, path_md: Path, r: dict[str, Any]) -> None:
    path_json.write_text(json.dumps(r, indent=2, ensure_ascii=False, default=str), encoding="utf-8")
    path_md.write_text(render_md(r), encoding="utf-8")
