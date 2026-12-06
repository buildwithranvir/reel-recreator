"""OpenTimelineIO export (.otio) and a second FCP7 XML produced by OTIO's own fcp_xml adapter (fallback for
Premiere if the hand-written timeline.xml misbehaves)."""

from __future__ import annotations

import logging
from pathlib import Path

import opentimelineio as otio

from ..timeline.model import Timeline
from .premiere_xml import path_url

log = logging.getLogger(__name__)

_OTIO_TRANSITION = {
    "cross_dissolve": ("Cross Dissolve", "Cross Dissolve"),
    "dip_black": ("Dip to Black", "Dip to Color Dissolve"),
    "dip_white": ("Dip to White", "Dip to Color Dissolve"),
}


def to_otio(tl: Timeline) -> otio.schema.Timeline:
    fps = tl.rate.fps

    def rt(frames: int) -> otio.opentime.RationalTime:
        return otio.opentime.RationalTime(frames, fps)

    def rng(start: int, dur: int) -> otio.opentime.TimeRange:
        return otio.opentime.TimeRange(rt(start), rt(dur))

    out = otio.schema.Timeline(name=tl.name, global_start_time=rt(0))
    out.metadata["reelforge"] = {"width": tl.width, "height": tl.height, "notes": tl.notes}

    refs = {m.id: m for m in tl.media}

    def build_track(track, kind) -> otio.schema.Track:
        t = otio.schema.Track(name=track.name, kind=kind)
        cursor = 0
        for clip in track.clips:
            if clip.start > cursor:
                t.append(otio.schema.Gap(source_range=rng(0, clip.start - cursor)))
            m = refs[clip.media_id]
            if clip.transition_in is not None and len(t) and isinstance(t[-1], otio.schema.Clip):
                d = clip.transition_in.duration
                name, effectid = _OTIO_TRANSITION[clip.transition_in.kind]
                tr = otio.schema.Transition(name=name, transition_type=otio.schema.TransitionTypes.SMPTE_Dissolve,
                                            in_offset=rt(d // 2), out_offset=rt(d - d // 2))
                tr.metadata["fcp_xml"] = {"effectid": effectid}
                t.append(tr)
            ref = otio.schema.ExternalReference(target_url=path_url(m.path), available_range=rng(0, m.duration_frames))
            c = otio.schema.Clip(name=clip.name, media_reference=ref, source_range=rng(clip.src_in, clip.end - clip.start))
            c.enabled = clip.enabled
            if clip.note:
                c.metadata["reelforge"] = {"note": clip.note}
            t.append(c)
            cursor = clip.end
        return t

    for tr in tl.video_tracks:
        out.tracks.append(build_track(tr, otio.schema.TrackKind.Video))
    for tr in tl.audio_tracks:
        out.tracks.append(build_track(tr, otio.schema.TrackKind.Audio))

    for m in tl.markers:
        mk = otio.schema.Marker(name=m.name, marked_range=rng(m.frame, max(m.duration, 0)),
                                color={"downbeat": otio.schema.MarkerColor.RED, "beat": otio.schema.MarkerColor.PINK,
                                       "cut_candidate": otio.schema.MarkerColor.ORANGE,
                                       "text": otio.schema.MarkerColor.CYAN,
                                       "motion": otio.schema.MarkerColor.GREEN}.get(m.kind,
                                                                                    otio.schema.MarkerColor.WHITE))
        mk.metadata["reelforge"] = {"kind": m.kind, "comment": m.comment}
        out.tracks.markers.append(mk)
    return out


def write_otio(tl: Timeline, path: Path) -> otio.schema.Timeline:
    t = to_otio(tl)
    otio.adapters.write_to_file(t, str(path))
    return t


def write_otio_fcp7(otio_tl: otio.schema.Timeline, path: Path) -> None:
    otio.adapters.write_to_file(otio_tl, str(path), adapter_name="fcp_xml")
