"""Analyzer result models. Analyzers return these; they know nothing about output writers.

All times are seconds (float) unless a field name says `frame`. Every analyzer result carries
`confidence` (0-1) where it can be estimated, plus free-text `notes` for the report.
"""

from __future__ import annotations

from typing import Literal, Optional

from pydantic import BaseModel, Field


class Base(BaseModel):
    model_config = {"extra": "forbid"}


# ----------------------------------------------------------------------------- ingest / probe

class IngestResult(Base):
    reel_id: str
    source: str  # path of the user's downloaded video
    video_path: str
    title: str = ""


class ProbeResult(Base):
    path: str
    width: int  # display width (rotation applied)
    height: int
    rotation: int = 0
    fps_num: int
    fps_den: int
    duration: float
    frame_count: int
    vfr: bool
    vfr_detail: str = ""
    normalized_to_cfr: bool = False
    has_audio: bool
    audio_sample_rate: int = 0
    audio_channels: int = 0
    video_codec: str = ""
    audio_codec: str = ""

    @property
    def fps(self) -> float:
        return self.fps_num / self.fps_den


# ----------------------------------------------------------------------------- cuts

BoundaryType = Literal["hard", "gradual"]


class Boundary(Base):
    """A shot boundary. `frame` is the first frame of the new shot.
    For gradual boundaries, [start_frame, end_frame] is the transition span (inclusive) and
    `frame` is its midpoint."""

    frame: int
    time: float
    type: BoundaryType
    confidence: float
    start_frame: int
    end_frame: int
    sources: list[str] = Field(default_factory=list)  # "transnetv2", "scenedetect", "manual"
    transnet_score: float = 0.0
    scenedetect_score: float = 0.0


class CutsResult(Base):
    fps: float
    frame_count: int
    boundaries: list[Boundary]
    accepted_threshold: float
    detector: str
    agreement: float = 0.0  # fraction of accepted boundaries both detectors found within ±1 frame
    notes: list[str] = Field(default_factory=list)

    def accepted(self) -> list[Boundary]:
        return [b for b in self.boundaries if b.confidence >= self.accepted_threshold]


# ----------------------------------------------------------------------------- stems

class StemsResult(Base):
    model: str
    original: str
    vocals: Optional[str] = None
    drums: Optional[str] = None
    bass: Optional[str] = None
    other: Optional[str] = None
    music: Optional[str] = None
    sample_rate: int = 44100
    vocal_activity: float = 0.0  # fraction of 100 ms windows where vocals are > -40 dBFS
    vocal_energy_ratio: float = 0.0  # vocals RMS / original RMS
    notes: list[str] = Field(default_factory=list)


# ----------------------------------------------------------------------------- speech

class Word(Base):
    start: float
    end: float
    text: str
    probability: float


class SpeechSegment(Base):
    start: float
    end: float
    text: str
    avg_logprob: float
    no_speech_prob: float
    words: list[Word] = Field(default_factory=list)


class TranscriptResult(Base):
    model: str
    language: str
    language_probability: float
    segments: list[SpeechSegment]
    confidence: float
    notes: list[str] = Field(default_factory=list)


# ----------------------------------------------------------------------------- OCR

class BBox(Base):
    """Normalised to frame size (0-1), top-left origin."""

    x: float
    y: float
    w: float
    h: float

    def iou(self, o: "BBox") -> float:
        ix = max(0.0, min(self.x + self.w, o.x + o.w) - max(self.x, o.x))
        iy = max(0.0, min(self.y + self.h, o.y + o.h) - max(self.y, o.y))
        inter = ix * iy
        union = self.w * self.h + o.w * o.h - inter
        return inter / union if union > 0 else 0.0


TextKind = Literal["caption", "persistent"]


class TextEvent(Base):
    id: str
    text: str
    start: float
    end: float
    bbox: BBox
    color: str  # #RRGGBB dominant text colour
    font_px: float  # estimated cap-to-descender line height in source pixels
    lines: int
    kind: TextKind
    confidence: float
    samples: int


class OCRResult(Base):
    engine: str
    sample_fps: float
    events: list[TextEvent]
    scene: list[TextEvent] = Field(default_factory=list)  # text in the footage itself (signs, screens): not rebuilt
    notes: list[str] = Field(default_factory=list)


# ----------------------------------------------------------------------------- beats

class BeatsResult(Base):
    engine: str
    beats: list[float]
    downbeats: list[float]
    bpm: float
    confidence: float
    notes: list[str] = Field(default_factory=list)


class CutBeatOffset(Base):
    cut_time: float
    beat_time: Optional[float]
    offset_ms: Optional[float]  # cut - beat, signed
    on_downbeat: bool = False


# ----------------------------------------------------------------------------- transitions

TransitionKind = Literal["dissolve", "fade_black", "fade_white", "other"]


class TransitionGuess(Base):
    boundary_frame: int
    start_frame: int
    end_frame: int
    kind: TransitionKind
    confidence: float
    detail: str = ""


class TransitionsResult(Base):
    transitions: list[TransitionGuess]
    notes: list[str] = Field(default_factory=list)


# ----------------------------------------------------------------------------- motion (M4)

class MotionKey(Base):
    time: float
    scale: float  # relative to shot start
    tx: float  # translation in normalised frame units (fraction of width)
    ty: float  # fraction of height
    rotation: float = 0.0  # degrees


class ShotMotion(Base):
    shot_index: int
    start: float
    end: float
    consistent: bool
    inlier_ratio: float
    residual: float
    kind: Literal["static", "zoom_in", "zoom_out", "pan", "zoom_pan", "complex"]
    keys: list[MotionKey] = Field(default_factory=list)


class MotionResult(Base):
    shots: list[ShotMotion]
    notes: list[str] = Field(default_factory=list)


# ----------------------------------------------------------------------------- text layers (editable captions)

class FontGuess(Base):
    family: str  # typographic family (name IDs 16/1)
    style: str
    legacy_family: str = ""  # name IDs 1/2 (some apps list the face under these)
    legacy_style: str = ""
    path: str = ""
    source: str = ""  # library | system
    score: float = 0.0  # glyph-shape match, 0..1 (IoU of rendered vs measured glyphs)


class TextKey(Base):
    t: float  # seconds (sequence time)
    x: float  # alignment point of the first baseline, sequence pixels
    y: float
    scale: float = 100.0  # percent of the rest size
    rotation: float = 0.0  # degrees, clockwise
    opacity: float = 100.0  # percent


class TextLayer(Base):
    event_id: str
    part: Optional[int] = None  # line index, when a block mixing fonts was split into one layer per line
    kind: str  # caption | persistent
    text: str  # lines separated by a newline
    start: float
    end: float
    font: FontGuess
    alternatives: list[FontGuess] = Field(default_factory=list)
    size: float  # font size in sequence pixels (em size)
    tracking: float = 0.0  # 1/1000 em
    leading: float = 0.0  # extra line spacing, pixels
    line_gap: float = 0.0  # measured baseline-to-baseline distance, pixels (0 = one line)
    align: Literal["left", "center", "right"] = "center"
    caps: bool = False
    fill: str
    stroke: Optional[str] = None
    stroke_width: float = 0.0  # pixels outside the glyph
    shadow: Optional[str] = None
    shadow_distance: float = 0.0
    shadow_angle: float = 135.0  # Premiere/FilmCraft convention: 135 = down-right
    shadow_opacity: float = 0.0
    shadow_blur: float = 0.0
    background: Optional[str] = None
    background_opacity: float = 100.0
    background_padding: float = 0.0
    background_radius: float = 0.0
    position: tuple[float, float]  # rest-state alignment point
    keys: list[TextKey] = Field(default_factory=list)  # empty = static
    animation: str = "static"  # static | pop | slide | fade | move | complex | reveal
    frames: list[list[float]] = Field(default_factory=list)  # [frame, x0, y0, x1, y1] ink box (fractions) per frame
    font_confidence: float = 0.0
    confidence: float = 0.0
    notes: list[str] = Field(default_factory=list)


class TextStyleResult(Base):
    layers: list[TextLayer]
    fonts_considered: int = 0
    notes: list[str] = Field(default_factory=list)


# ----------------------------------------------------------------------------- layers + effects

class OverlayLayer(Base):
    id: str
    kind: Literal["sticker", "logo", "frame"] = "sticker"
    start: float
    end: float
    bbox: BBox
    image: str  # full-canvas RGBA PNG (transparent except the overlay)
    confidence: float


class MaskedRegion(Base):
    id: str
    kind: Literal["pip", "split"]
    shape: Literal["rectangle", "rounded_rectangle", "ellipse"]
    start: float
    end: float
    bbox: BBox
    corner_radius: float = 0.0  # pixels
    confidence: float
    detail: str = ""


class VideoEffect(Base):
    kind: Literal["freeze", "flash", "fade_in", "fade_out", "speed_change"]
    start: float
    end: float
    confidence: float
    detail: str = ""


class LayersResult(Base):
    overlays: list[OverlayLayer] = Field(default_factory=list)
    regions: list[MaskedRegion] = Field(default_factory=list)
    effects: list[VideoEffect] = Field(default_factory=list)
    false_cuts: list[int] = Field(default_factory=list)  # cut frames that are a flash / freeze inside one shot
    notes: list[str] = Field(default_factory=list)


# ----------------------------------------------------------------------------- inpaint (M4)

class InpaintResult(Base):
    engine: str
    output: str
    masked_events: int
    work_resolution: str
    notes: list[str] = Field(default_factory=list)


# ----------------------------------------------------------------------------- reporting

StageStatus = Literal["pending", "running", "done", "skipped", "failed", "cancelled"]


class StageReport(Base):
    name: str
    status: StageStatus = "pending"
    seconds: float = 0.0
    confidence: Optional[float] = None
    summary: str = ""
    error: Optional[dict[str, str]] = None
    notes: list[str] = Field(default_factory=list)
