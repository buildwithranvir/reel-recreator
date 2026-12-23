from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))

from synth import make_cut_clip, make_reel  # noqa: E402

from reelforge import speed  # noqa: E402
from reelforge.log import setup_logging  # noqa: E402
from reelforge.paths import configure_model_cache  # noqa: E402

speed.keep()
setup_logging()
configure_model_cache()
os.environ["REELFORGE_CAPCUT_INSTALL"] = "0"  # never write into the real CapCut drafts folder from tests


@pytest.fixture(autouse=True)
def _own_knowledge(tmp_path, monkeypatch):
    """What the tool has learned from real videos is never touched by a test."""
    from reelforge.director import learn
    monkeypatch.setattr(learn, "file", lambda: tmp_path / "knowledge" / "knowledge.json")


@pytest.fixture(scope="session")
def media_dir(tmp_path_factory) -> Path:
    return tmp_path_factory.mktemp("media")


@pytest.fixture(scope="session")
def cut_clip(media_dir):
    return make_cut_clip(media_dir / "cuts.mp4")


@pytest.fixture(scope="session")
def reel(media_dir):
    return make_reel(media_dir / "reel.mp4")


@pytest.fixture(scope="session")
def dev():
    from reelforge.device import detect_device

    return detect_device()
