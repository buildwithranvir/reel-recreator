"""Output writers. Each reads only reelforge.timeline.model.Timeline."""

from __future__ import annotations

import logging
from pathlib import Path

from ..timeline.model import Timeline

log = logging.getLogger(__name__)


def write_all(tl: Timeline, exports: Path, filmcraft: bool = True, capcut: bool = True) -> dict[str, str]:
    """Write every export. Returns {kind: path}; a failing secondary writer is logged and skipped."""
    from .fcpxml import write_fcpxml
    from .otio_writer import write_otio, write_otio_fcp7
    from .premiere_xml import write_premiere_xml
    from .sidecar import write_beats_csv, write_srt, write_text_events

    exports.mkdir(parents=True, exist_ok=True)
    out: dict[str, str] = {}

    p = exports / "timeline.xml"
    write_premiere_xml(tl, p)  # primary: let it raise
    out["premiere_xml"] = str(p)

    for kind, fn in (("otio", lambda: write_otio(tl, exports / "timeline.otio")),
                     ("fcpxml", lambda: write_fcpxml(tl, exports / "timeline.fcpxml"))):
        try:
            res = fn()
            out[kind] = str(exports / ("timeline.otio" if kind == "otio" else "timeline.fcpxml"))
            if kind == "otio":
                write_otio_fcp7(res, exports / "timeline_otio.xml")
                out["premiere_xml_otio"] = str(exports / "timeline_otio.xml")
        except Exception as exc:
            log.error("%s export failed: %s", kind, exc)

    if "OCR captions" in tl.captions:
        write_srt(tl.captions["OCR captions"], exports / "captions.srt")
        out["captions_srt"] = str(exports / "captions.srt")
    if "Transcript" in tl.captions:
        write_srt(tl.captions["Transcript"], exports / "transcript.srt")
        out["transcript_srt"] = str(exports / "transcript.srt")
    write_beats_csv(tl, exports / "beats.csv")
    out["beats_csv"] = str(exports / "beats.csv")
    write_text_events(tl, exports / "text_events.json")
    out["text_events"] = str(exports / "text_events.json")

    if filmcraft:
        _write_filmcraft(tl, exports, out)
    if capcut:
        _write_capcut(tl, exports, out)
    return out


def _write_capcut(tl: Timeline, exports: Path, out: dict[str, str]) -> None:
    """CapCut desktop draft (exports/capcut/<name>/, zipped for download), installed into CapCut when it is here.
    Set REELFORGE_CAPCUT_INSTALL=0 to only write it."""
    import json
    import os
    import shutil

    from .capcut import capcut_drafts_root, install_capcut_draft, write_capcut_draft

    status = exports / "capcut_import.json"
    out["capcut_status"] = str(status)
    try:
        r = write_capcut_draft(tl, exports)
    except Exception as exc:
        log.error("CapCut draft export failed: %s", exc)
        status.write_text(json.dumps({"ok": False, "reason": str(exc)}, indent=2), encoding="utf-8")
        return
    out["capcut_draft"] = str(r.draft)
    z = shutil.make_archive(str(exports / "capcut_draft"), "zip", root_dir=r.draft.parent, base_dir=r.draft.name)
    out["capcut_zip"] = z
    root = capcut_drafts_root()
    if root is not None and os.environ.get("REELFORGE_CAPCUT_INSTALL", "1") != "0":
        try:
            r.installed = install_capcut_draft(r.draft, root)
            out["capcut_installed"] = str(r.installed)
        except Exception as exc:
            r.warnings.append(f"install into CapCut failed: {exc}")
            log.warning("CapCut install failed: %s", exc)
    info = {"ok": True, "draft": str(r.draft), "name": r.name, "installed": str(r.installed or ""),
            "v1_clips": r.v1_clips, "transitions": r.transitions, "text_layers": r.text_layers,
            "keyframes": r.keyframes, "overlays": r.overlays, "insets": r.insets, "audio_tracks": r.audio_tracks,
            "fonts": r.fonts, "warnings": r.warnings}
    status.write_text(json.dumps(info, indent=2, ensure_ascii=False), encoding="utf-8")


def _write_filmcraft(tl: Timeline, exports: Path, out: dict[str, str]) -> None:
    """Native FilmCraft project via its headless CLI (optional: skipped when FilmCraft isn't installed)."""
    import json

    from .filmcraft import find_filmcraft_cli, write_filmcraft_project

    status = exports / "filmcraft_import.json"
    out["filmcraft_status"] = str(status)
    cli = find_filmcraft_cli()
    if cli is None:
        log.info("FilmCraft not found: skipping timeline.fcproj (timeline.xml / timeline.otio still import into it)")
        status.write_text(json.dumps({"ok": False, "reason": "FilmCraft not installed"}, indent=2), encoding="utf-8")
        return
    try:
        r = write_filmcraft_project(tl, exports, _path(out.get("captions_srt")), _path(out.get("transcript_srt")), cli)
    except Exception as exc:
        log.error("FilmCraft project export failed: %s", exc)
        status.write_text(json.dumps({"ok": False, "reason": str(exc)}, indent=2), encoding="utf-8")
        return
    out["filmcraft_project"] = str(r.project)
    out["filmcraft_xml"] = str(r.xml)
    info = {"ok": True, "filmcraft": r.version, "project": str(r.project), "linked_media": r.linked_media,
            "offline_media": r.offline_media, "warnings": r.warnings, "v1_clips": r.v1_clips,
            "transitions": r.transitions, "caption_tracks": r.caption_tracks, "text_layers": r.text_layers,
            "overlays": r.overlays, "insets": r.insets, "keyframes": r.keyframes, "fonts": r.fonts}
    status.write_text(json.dumps(info, indent=2), encoding="utf-8")
    log.info("FilmCraft project: %d shots on V1, %d transitions, captions %s, %d media linked%s",
             r.v1_clips, r.transitions, r.caption_tracks, r.linked_media,
             f", OFFLINE: {r.offline_media}" if r.offline_media else "")


def _path(s: str | None) -> Path | None:
    return Path(s) if s else None
