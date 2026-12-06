"""Output writers. Each reads only reelforge.timeline.model.Timeline."""

from __future__ import annotations

import logging
from pathlib import Path

from ..timeline.model import Timeline

log = logging.getLogger(__name__)


def write_all(tl: Timeline, exports: Path) -> dict[str, str]:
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
    return out
