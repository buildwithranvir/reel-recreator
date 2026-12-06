"""User corrections from the review screen. Applied by the timeline builder; analyzers are never re-run."""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Optional

from pydantic import BaseModel, Field

log = logging.getLogger(__name__)


class CaptionEdit(BaseModel):
    id: str
    text: Optional[str] = None
    start: Optional[float] = None
    end: Optional[float] = None
    deleted: bool = False


class NewCaption(BaseModel):
    id: str
    text: str
    start: float
    end: float


class Corrections(BaseModel):
    removed_cuts: list[int] = Field(default_factory=list)  # boundary frames
    added_cuts: list[int] = Field(default_factory=list)  # frames (first frame of new shot)
    caption_edits: list[CaptionEdit] = Field(default_factory=list)
    added_captions: list[NewCaption] = Field(default_factory=list)

    @classmethod
    def load(cls, path: Path) -> "Corrections":
        if path.is_file():
            return cls.model_validate_json(path.read_text(encoding="utf-8"))
        return cls()

    def save(self, path: Path) -> None:
        path.write_text(self.model_dump_json(indent=2), encoding="utf-8")

    def edit_for(self, caption_id: str) -> Optional[CaptionEdit]:
        return next((e for e in self.caption_edits if e.id == caption_id), None)


def write_eval_labels(path: Path, reel_id: str, fps: float, cut_frames: list[int], beats: list[float],
                      captions: list[dict]) -> None:
    """eval/labels/<reel_id>.json consumed by scripts/eval.py. Beats are included only when the user verified them."""
    path.parent.mkdir(parents=True, exist_ok=True)
    data = {"reel_id": reel_id, "fps": fps, "cuts": sorted(cut_frames), "beats": beats, "captions": captions,
            "source": "reelforge review screen"}
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    log.info("wrote eval labels %s", path)
