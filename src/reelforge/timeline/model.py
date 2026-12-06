"""The single internal Timeline every writer reads. Frame-based at the sequence rate.

Writers (Premiere FCP7 XML, FCPXML, OTIO, SRT) import only this module, never analyzers.
"""

from __future__ import annotations

from fractions import Fraction
from typing import Literal, Optional

from pydantic import BaseModel, Field

from ..models import MaskedRegion, OverlayLayer, TextLayer, VideoEffect


class Rate(BaseModel):
    num: int
    den: int

    @property
    def fps(self) -> float:
        return self.num / self.den

    @property
    def fraction(self) -> Fraction:
        return Fraction(self.num, self.den)

    @property
    def timebase(self) -> int:
        """FCP7 XML timebase: integer nominal rate (30 for 29.97)."""
        return round(self.num / self.den)

    @property
    def ntsc(self) -> bool:
        return self.den == 1001

    def to_frames(self, seconds: float) -> int:
        return int(round(seconds * self.num / self.den))

    def to_seconds(self, frames: int) -> float:
        return frames * self.den / self.num


class MediaRef(BaseModel):
    id: str
    path: str
    name: str
    duration_frames: int  # in sequence frames
    has_video: bool
    has_audio: bool
    width: int = 0
    height: int = 0
    audio_channels: int = 0
    sample_rate: int = 0


TransitionKindTL = Literal["cross_dissolve", "dip_black", "dip_white"]


class Transition(BaseModel):
    kind: TransitionKindTL
    duration: int  # frames, centred on the edit
    confidence: float


class Clip(BaseModel):
    id: str
    name: str
    media_id: str
    start: int  # timeline frame (inclusive)
    end: int  # timeline frame (exclusive)
    src_in: int  # source frame (inclusive)
    src_out: int  # source frame (exclusive)
    enabled: bool = True
    transition_in: Optional[Transition] = None  # transition centred on this clip's head edit
    note: str = ""
    motion: list[dict[str, float]] = Field(default_factory=list)  # keyframes: frame(rel), scale, tx, ty, rotation

    @property
    def duration(self) -> int:
        return self.end - self.start


class Track(BaseModel):
    name: str
    kind: Literal["video", "audio"]
    clips: list[Clip] = Field(default_factory=list)


MarkerKind = Literal["beat", "downbeat", "cut_candidate", "text", "motion", "note", "effect", "layer"]


class Marker(BaseModel):
    frame: int
    duration: int = 0
    name: str
    comment: str = ""
    kind: MarkerKind


class Caption(BaseModel):
    id: str
    start: float  # seconds
    end: float
    text: str
    x: Optional[float] = None  # normalised bbox
    y: Optional[float] = None
    w: Optional[float] = None
    h: Optional[float] = None
    color: Optional[str] = None
    font_px: Optional[float] = None


class Timeline(BaseModel):
    name: str
    rate: Rate
    width: int
    height: int
    duration: int  # frames
    media: list[MediaRef]
    video_tracks: list[Track]
    audio_tracks: list[Track]
    markers: list[Marker] = Field(default_factory=list)
    captions: dict[str, list[Caption]] = Field(default_factory=dict)
    # rebuilt layers (editable text, overlay cut-outs, masked insets) and effects baked into the source
    text_layers: list[TextLayer] = Field(default_factory=list)
    overlays: list[OverlayLayer] = Field(default_factory=list)  # image = absolute PNG path
    regions: list[MaskedRegion] = Field(default_factory=list)
    effects: list[VideoEffect] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)

    def media_by_id(self, mid: str) -> MediaRef:
        for m in self.media:
            if m.id == mid:
                return m
        raise KeyError(mid)
