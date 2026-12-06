"""FCPXML 1.10 (Final Cut Pro X / DaVinci Resolve). Secondary export; Premiere does not import it.

Layout: V1 shots in the primary storyline; reference video and audio stems as connected clips (lanes) on the
first shot, which starts at source time 0 so its local time equals timeline time; markers sit on the
longest connected clip. Transitions are all written as Cross Dissolve (the dip kinds are noted in the name).
"""

from __future__ import annotations

import xml.etree.ElementTree as ET
from fractions import Fraction
from pathlib import Path

from ..timeline.model import Timeline
from .premiere_xml import path_url

CROSS_DISSOLVE_UID = "FxPlug:4731E73A-8DAC-4113-9A30-AE85B1761265"


def write_fcpxml(tl: Timeline, path: Path) -> None:
    num, den = tl.rate.num, tl.rate.den

    def t(frames: int) -> str:
        f = Fraction(frames * den, num)
        return "0s" if f == 0 else f"{f.numerator}/{f.denominator}s"

    root = ET.Element("fcpxml", version="1.10")
    res = ET.SubElement(root, "resources")
    ET.SubElement(res, "format", id="r1", frameDuration=t(1), width=str(tl.width), height=str(tl.height),
                  colorSpace="1-1-1 (Rec. 709)")
    ids: dict[str, str] = {}
    for i, m in enumerate(tl.media):
        rid = f"r{i + 2}"
        ids[m.id] = rid
        attrs = {"id": rid, "name": m.name, "start": "0s", "duration": t(m.duration_frames),
                 "hasVideo": "1" if m.has_video else "0", "hasAudio": "1" if m.has_audio else "0"}
        if m.has_video:
            attrs["format"] = "r1"
        if m.has_audio:
            attrs.update(audioSources="1", audioChannels=str(m.audio_channels or 2),
                         audioRate=str(m.sample_rate or 48000))
        a = ET.SubElement(res, "asset", attrs)
        ET.SubElement(a, "media-rep", kind="original-media", src=path_url(m.path).replace("file://localhost/", "file:///"))
    ET.SubElement(res, "effect", id="rx", name="Cross Dissolve", uid=CROSS_DISSOLVE_UID)

    lib = ET.SubElement(root, "library")
    ev = ET.SubElement(lib, "event", name="ReelForge")
    proj = ET.SubElement(ev, "project", name=tl.name)
    seq = ET.SubElement(proj, "sequence", format="r1", duration=t(tl.duration), tcStart="0s", tcFormat="NDF",
                        audioLayout="stereo", audioRate="48k")
    spine = ET.SubElement(seq, "spine")

    v1 = tl.video_tracks[0]
    first_el = None
    for clip in v1.clips:
        if clip.transition_in is not None and first_el is not None:
            d = clip.transition_in.duration
            tr = ET.SubElement(spine, "transition", name=f"Cross Dissolve ({clip.transition_in.kind})",
                               offset=t(clip.start - d // 2), duration=t(d))
            ET.SubElement(tr, "filter-video", ref="rx", name="Cross Dissolve")
        el = ET.SubElement(spine, "asset-clip", ref=ids[clip.media_id], name=clip.name, offset=t(clip.start),
                           start=t(clip.src_in), duration=t(clip.duration), format="r1", tcFormat="NDF")
        ET.SubElement(el, "adjust-volume", amount="-96dB")
        if first_el is None:
            first_el = el

    marker_host = None
    if first_el is not None:
        lanes = [(1, tl.video_tracks[1].clips[0])] if len(tl.video_tracks) > 1 and tl.video_tracks[1].clips else []
        lanes += [(-(i + 1), tr.clips[0]) for i, tr in enumerate(tl.audio_tracks) if tr.clips]
        for lane, clip in lanes:
            attrs = {"ref": ids[clip.media_id], "lane": str(lane), "name": clip.name, "offset": t(clip.start),
                     "start": t(clip.src_in), "duration": t(clip.duration)}
            if not clip.enabled:
                attrs["enabled"] = "0"
            el = ET.SubElement(first_el, "asset-clip", attrs)
            if marker_host is None and clip.enabled and lane < 0:
                marker_host = el
        if marker_host is None:
            marker_host = first_el
        for m in tl.markers:
            ET.SubElement(marker_host, "marker", start=t(m.frame), duration=t(max(1, m.duration)),
                          value=m.name, note=m.comment)

    ET.indent(root, space="  ")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text('<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE fcpxml>\n' + ET.tostring(root, encoding="unicode")
                    + "\n", encoding="utf-8")
