"""Final Cut Pro 7 XML (xmeml) for Adobe Premiere Pro: File > Import > timeline.xml.

Conventions follow FCP7 / Premiere exports and the OpenTimelineIO FCP7 adapter:
  - first <track> under <video> is V1 (bottom);
  - a clip adjacent to a centred transition gets start/end = -1 and its in/out extended into the handle;
  - the first reference to a media file carries the full <file> element, later ones are `<file id=".."/>`;
  - sequence markers carry name + comment (Premiere's xmeml import has no marker colours).
"""

from __future__ import annotations

import uuid
import xml.etree.ElementTree as ET
from pathlib import Path
from urllib.parse import quote

from ..timeline.model import Clip, Marker, MediaRef, Rate, Timeline, Track

TRANSITIONS = {
    "cross_dissolve": ("Cross Dissolve", "Cross Dissolve", "Dissolve"),
    "dip_black": ("Dip to Black", "Dip to Color Dissolve", "Dissolve"),
    "dip_white": ("Dip to White", "Dip to Color Dissolve", "Dissolve"),
}
LABEL_BY_CONF = ((0.8, "Forest"), (0.5, "Mango"), (0.0, "Rose"))


def path_url(path: str) -> str:
    p = Path(path).resolve().as_posix().lstrip("/")
    return "file://localhost/" + quote(p, safe="/:")


def _sub(parent: ET.Element, tag: str, text: object = None, **attrs: str) -> ET.Element:
    el = ET.SubElement(parent, tag, attrs)
    if text is not None:
        el.text = str(text)
    return el


def _bool(v: bool) -> str:
    return "TRUE" if v else "FALSE"


def _rate(parent: ET.Element, r: Rate) -> None:
    el = _sub(parent, "rate")
    _sub(el, "timebase", r.timebase)
    _sub(el, "ntsc", _bool(r.ntsc))


def _timecode(parent: ET.Element, r: Rate) -> None:
    tc = _sub(parent, "timecode")
    _rate(tc, r)
    _sub(tc, "string", "00:00:00:00")
    _sub(tc, "frame", 0)
    _sub(tc, "displayformat", "NDF")


class _Writer:
    def __init__(self, tl: Timeline, butt_joined_transitions: bool = False) -> None:
        self.tl = tl
        self.butt = butt_joined_transitions
        self.files_written: dict[str, str] = {}
        self.clip_n = 0

    def file_el(self, parent: ET.Element, m: MediaRef) -> None:
        if m.id in self.files_written:
            _sub(parent, "file", id=self.files_written[m.id])
            return
        fid = f"file-{len(self.files_written) + 1}"
        self.files_written[m.id] = fid
        f = _sub(parent, "file", id=fid)
        _sub(f, "name", m.name)
        _sub(f, "pathurl", path_url(m.path))
        _rate(f, self.tl.rate)
        _sub(f, "duration", m.duration_frames)
        _timecode(f, self.tl.rate)
        media = _sub(f, "media")
        if m.has_video:
            v = _sub(media, "video")
            sc = _sub(v, "samplecharacteristics")
            _rate(sc, self.tl.rate)
            _sub(sc, "width", m.width)
            _sub(sc, "height", m.height)
            _sub(sc, "anamorphic", "FALSE")
            _sub(sc, "pixelaspectratio", "square")
            _sub(sc, "fielddominance", "none")
        if m.has_audio:
            a = _sub(media, "audio")
            sc = _sub(a, "samplecharacteristics")
            _sub(sc, "depth", 16)
            _sub(sc, "samplerate", m.sample_rate or 48000)
            _sub(a, "channelcount", m.audio_channels or 2)

    def clip_el(self, track_el: ET.Element, clip: Clip, kind: str, start: int, end: int, src_in: int,
                src_out: int) -> None:
        self.clip_n += 1
        m = self.tl.media_by_id(clip.media_id)
        c = _sub(track_el, "clipitem", id=f"clipitem-{self.clip_n}")
        _sub(c, "masterclipid", f"masterclip-{list(x.id for x in self.tl.media).index(m.id) + 1}")
        _sub(c, "name", clip.name)
        _sub(c, "enabled", _bool(clip.enabled))
        _sub(c, "duration", m.duration_frames)
        _rate(c, self.tl.rate)
        _sub(c, "start", start)
        _sub(c, "end", end)
        _sub(c, "in", src_in)
        _sub(c, "out", src_out)
        if kind == "video":
            _sub(c, "alphatype", "none")
            _sub(c, "pixelaspectratio", "square")
            _sub(c, "anamorphic", "FALSE")
        self.file_el(c, m)
        if kind == "audio":
            st = _sub(c, "sourcetrack")
            _sub(st, "mediatype", "audio")
            _sub(st, "trackindex", 1)
        if kind == "video" and clip.motion:
            self.motion_filter(c, clip, src_in)
        if clip.note:
            _sub(_sub(c, "comments"), "mastercomment1", clip.note)
        label = "Violet" if not clip.enabled else next(l for th, l in LABEL_BY_CONF if _conf(clip.name) >= th)
        _sub(_sub(c, "labels"), "label2", label)

    def motion_filter(self, c: ET.Element, clip: Clip, src_in: int) -> None:
        """Experimental: Basic Motion scale/center keyframes (only with --apply-motion)."""
        flt = _sub(c, "filter")
        eff = _sub(flt, "effect")
        _sub(eff, "name", "Basic Motion")
        _sub(eff, "effectid", "basic")
        _sub(eff, "effectcategory", "motion")
        _sub(eff, "effecttype", "motion")
        _sub(eff, "mediatype", "video")
        sc = _sub(eff, "parameter", authoringApp="PremierePro")
        _sub(sc, "parameterid", "scale")
        _sub(sc, "name", "Scale")
        _sub(sc, "valuemin", 0)
        _sub(sc, "valuemax", 1000)
        _sub(sc, "value", 100)
        for k in clip.motion:
            kf = _sub(sc, "keyframe")
            _sub(kf, "when", int(src_in + k["frame"]))
            _sub(kf, "value", round(100.0 * k["scale"], 3))
        ce = _sub(eff, "parameter", authoringApp="PremierePro")
        _sub(ce, "parameterid", "center")
        _sub(ce, "name", "Center")
        v = _sub(ce, "value")
        _sub(v, "horiz", 0)
        _sub(v, "vert", 0)
        for k in clip.motion:
            kf = _sub(ce, "keyframe")
            _sub(kf, "when", int(src_in + k["frame"]))
            kv = _sub(kf, "value")
            _sub(kv, "horiz", round(k["tx"], 5))
            _sub(kv, "vert", round(k["ty"], 5))

    def transition_el(self, track_el: ET.Element, kind: str, start: int, end: int) -> None:
        name, effectid, category = TRANSITIONS[kind]
        t = _sub(track_el, "transitionitem")
        _sub(t, "start", start)
        _sub(t, "end", end)
        _sub(t, "alignment", "center")
        _rate(t, self.tl.rate)
        e = _sub(t, "effect")
        _sub(e, "name", name)
        _sub(e, "effectid", effectid)
        _sub(e, "effectcategory", category)
        _sub(e, "effecttype", "transition")
        _sub(e, "mediatype", "video")
        _sub(e, "wipecode", 0)
        _sub(e, "wipeaccuracy", 100)
        _sub(e, "startratio", 0)
        _sub(e, "endratio", 1)
        _sub(e, "reverse", "FALSE")
        if kind in ("dip_black", "dip_white"):
            p = _sub(e, "parameter")
            _sub(p, "parameterid", "color")
            _sub(p, "name", "Color")
            v = _sub(p, "value")
            val = 0 if kind == "dip_black" else 255
            for ch in ("alpha", "red", "green", "blue"):
                _sub(v, ch, 255 if ch == "alpha" else val)

    def track_el(self, parent: ET.Element, track: Track, attrs: dict[str, str]) -> None:
        t = _sub(parent, "track", **attrs)
        clips = track.clips
        for i, clip in enumerate(clips):
            start, end, src_in, src_out = clip.start, clip.end, clip.src_in, clip.src_out
            tr_in = clip.transition_in
            nxt = clips[i + 1] if i + 1 < len(clips) else None
            tr_out = nxt.transition_in if nxt is not None and nxt.start == clip.end else None
            if tr_in is not None:
                in_off = tr_in.duration // 2
                self.transition_el(t, tr_in.kind, clip.start - in_off, clip.start + (tr_in.duration - in_off))
                if not self.butt:
                    start, src_in = -1, src_in - in_off
            if tr_out is not None and not self.butt:
                out_off = tr_out.duration - tr_out.duration // 2
                end, src_out = -1, src_out + out_off
            self.clip_el(t, clip, track.kind, start, end, src_in, src_out)
        _sub(t, "enabled", "TRUE")
        _sub(t, "locked", "FALSE")

    def marker_el(self, parent: ET.Element, m: Marker) -> None:
        el = _sub(parent, "marker")
        _sub(el, "comment", m.comment)
        _sub(el, "name", m.name)
        _sub(el, "in", m.frame)
        _sub(el, "out", m.frame + m.duration if m.duration > 0 else -1)

    def build(self) -> ET.Element:
        tl = self.tl
        root = ET.Element("xmeml", version="4")
        seq = _sub(root, "sequence", id="sequence-1")
        _sub(seq, "uuid", str(uuid.uuid5(uuid.NAMESPACE_URL, tl.name)))
        _sub(seq, "duration", tl.duration)
        _rate(seq, tl.rate)
        _sub(seq, "name", tl.name)
        media = _sub(seq, "media")

        video = _sub(media, "video")
        fmt = _sub(video, "format")
        sc = _sub(fmt, "samplecharacteristics")
        _rate(sc, tl.rate)
        _sub(sc, "width", tl.width)
        _sub(sc, "height", tl.height)
        _sub(sc, "anamorphic", "FALSE")
        _sub(sc, "pixelaspectratio", "square")
        _sub(sc, "fielddominance", "none")
        _sub(sc, "colordepth", 24)
        for tr in tl.video_tracks:
            self.track_el(video, tr, {"MZ.TrackName": tr.name})

        audio = _sub(media, "audio")
        _sub(audio, "numOutputChannels", 2)
        afmt = _sub(audio, "format")
        asc = _sub(afmt, "samplecharacteristics")
        _sub(asc, "depth", 16)
        _sub(asc, "samplerate", 48000)
        outputs = _sub(audio, "outputs")
        for ch in (1, 2):
            g = _sub(outputs, "group")
            _sub(g, "index", ch)
            _sub(g, "numchannels", 1)
            _sub(g, "downmix", 0)
            _sub(_sub(g, "channel"), "index", ch)
        for tr in tl.audio_tracks:
            self.track_el(audio, tr, {"MZ.TrackName": tr.name, "premiereTrackType": "Stereo",
                                      "currentExplodedTrackIndex": "0", "totalExplodedTrackCount": "1"})

        _timecode(seq, tl.rate)
        for m in tl.markers:
            self.marker_el(seq, m)
        return root


def _conf(name: str) -> float:
    """Clip names are 'S03 | hard | 0.97 | TN+SD'; manual / first shots count as certain."""
    for part in name.split("|"):
        try:
            return float(part.strip())
        except ValueError:
            continue
    return 1.0


def write_premiere_xml(tl: Timeline, path: Path, butt_joined_transitions: bool = False) -> None:
    """butt_joined_transitions: clips meet at the cut with real start/end and the transition just overlaps the cut
    (FilmCraft reads this form; Premiere's own -1/handle convention makes FilmCraft see overlapping clips)."""
    root = _Writer(tl, butt_joined_transitions).build()
    ET.indent(root, space="  ")
    body = ET.tostring(root, encoding="unicode")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text('<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE xmeml>\n' + body + "\n", encoding="utf-8")
