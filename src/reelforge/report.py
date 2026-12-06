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

    bounds = final_boundaries(a.cuts, Corrections(removed_cuts=removed, added_cuts=added), tl.duration, tl.rate.fps)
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
        reconstructed.append({"layer": "Zoom / pan", "how": "ORB + RANSAC similarity per shot",
                              "reliability": f"{len(cons)} of {len(a.motion.shots)} shots with a consistent fit"})

    not_reconstructed = [
        "Original source clips beyond what appears in the reel (V1 references the flattened reel itself).",
        "Editable styled text in Premiere: FCP7 XML cannot carry it. Captions come as SRT caption tracks; "
        "position/size/colour of each on-screen text is in the 'Text:' marker comments and exports/text_events.json.",
        "Font faces, text animations, stickers, effects, colour grading, speed ramps.",
        "Separate sound effects (they stay inside the music or vocals stem).",
    ]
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
                           ("cuts", "transitions", "stems", "transcript", "ocr", "beats", "motion")
                           if getattr(a, name) is not None},
        "exports": exports,
        "premiere_import": PREMIERE_STEPS,
        "filmcraft_import": FILMCRAFT_STEPS if "filmcraft_project" in exports else [],
        "filmcraft_status": _filmcraft_status(exports),
    }


FILMCRAFT_STEPS = [
    "In FilmCraft: File > Open Project... > exports/timeline.fcproj (or double-click it).",
    "The sequence opens with V1 = shots (transitions over the cuts), V2 = disabled reference, A1 = music, "
    "A2 = vocals, A3 = disabled original, and two caption tracks: 'On-screen text (OCR)' and 'Speech transcript'.",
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
    notes = [n for ns in r["analysis_notes"].values() for n in ns] + r["timeline_notes"]
    if notes:
        L.append("\n## Notes\n")
        L += [f"- {n}" for n in notes]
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
