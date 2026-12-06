"""FilmCraft project export, checked by FilmCraft's own engine (skipped when FilmCraft isn't installed)."""

from __future__ import annotations

import json

import pytest

from reelforge.ffmpeg import ffmpeg
from reelforge.models import TransitionGuess, TransitionsResult
from reelforge.timeline.builder import build_timeline
from reelforge.writers import write_all
from reelforge.writers.filmcraft import TRACK_OCR, TRACK_SPEECH, find_filmcraft_cli

from test_timeline_writers import FPS, N, analysis  # noqa: F401  (fixture)

pytestmark = pytest.mark.skipif(find_filmcraft_cli() is None, reason="FilmCraft (filmcraft-cli) not installed")


def _real_source(path):
    ffmpeg(["-f", "lavfi", "-i", f"testsrc2=size=216x384:rate={FPS}", "-f", "lavfi", "-i", "sine=f=440:r=44100",
            "-t", f"{N / FPS}", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(path)], what="test source")


@pytest.mark.parametrize("kind,effect", [("dissolve", "dissolve"), ("fade_black", "black")])
def test_filmcraft_project_matches_timeline(analysis, tmp_path, kind, effect):  # noqa: F811
    _real_source(analysis.source_path)
    analysis.transitions = TransitionsResult(transitions=[TransitionGuess(
        boundary_frame=150, start_frame=144, end_frame=155, kind=kind, confidence=0.8)])
    tl = build_timeline(analysis)
    out = write_all(tl, tmp_path / "exports")

    status = json.loads((tmp_path / "exports" / "filmcraft_import.json").read_text(encoding="utf-8"))
    assert status["ok"], status
    assert out["filmcraft_project"].endswith("timeline.fcproj")
    v1 = tl.video_tracks[0].clips
    assert status["v1_clips"] == len(v1)  # every shot on V1, none pushed to another track
    assert status["transitions"] == 1
    assert not status["offline_media"], status["offline_media"]
    assert not any("overlap" in w for w in status["warnings"]), status["warnings"]
    assert status["caption_tracks"].get(TRACK_OCR) == 1  # HELLO (the persistent handle is not a caption)
    assert status["caption_tracks"].get(TRACK_SPEECH) == 1

    proj = json.loads((tmp_path / "exports" / "timeline.fcproj").read_text(encoding="utf-8"))
    text = json.dumps(proj).lower()
    assert effect in text
    assert proj.get("format") == "filmcraft.project"
