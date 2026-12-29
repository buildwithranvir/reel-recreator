"""Filesystem layout: model cache and per-reel output folders."""

from __future__ import annotations

import os
import sys
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Iterator, TypeVar

T = TypeVar("T")


def reelforge_home() -> Path:
    """Root for cached model weights and app state. Override with REELFORGE_HOME."""
    env = os.environ.get("REELFORGE_HOME")
    if env:
        return Path(env)
    if sys.platform == "win32":
        base = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local"))
        return base / "reelforge"
    return Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache")) / "reelforge"


def models_dir() -> Path:
    return (reelforge_home() / "models").resolve()  # one name for it, also when it is only linked here: the font index goes by it


def configure_model_cache() -> None:
    """Point every library's download cache into our models dir, so weights download once and stay put."""
    m = models_dir()
    m.mkdir(parents=True, exist_ok=True)
    os.environ.setdefault("TORCH_HOME", str(m / "torch"))  # demucs, beat_this (torch.hub)
    os.environ.setdefault("HF_HOME", str(m / "huggingface"))  # faster-whisper
    os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")
    os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")
    os.environ.setdefault("PADDLE_PDX_CACHE_HOME", str(m / "paddle"))


def app_db_path() -> Path:
    env = os.environ.get("REELFORGE_DB")
    return Path(env) if env else reelforge_home() / "jobs.sqlite3"


def default_out_root() -> Path:
    return Path.cwd() / "out"


@dataclass(frozen=True)
class OutputLayout:
    """out/<reel_id>/ layout, plus analysis/ for cached analyzer results."""

    root: Path

    @property
    def media(self) -> Path:
        return self.root / "media"

    @property
    def stems(self) -> Path:
        return self.root / "stems"

    @property
    def exports(self) -> Path:
        return self.root / "exports"

    @property
    def analysis(self) -> Path:
        return self.root / "analysis"

    @property
    def work(self) -> Path:
        return self.root / "work"

    @property
    def source(self) -> Path:
        return self.media / "source.mp4"

    @property
    def clean(self) -> Path:
        return self.media / "clean.mp4"

    @property
    def info_json(self) -> Path:
        return self.media / "info.json"

    @property
    def original_wav(self) -> Path:
        return self.stems / "original.wav"

    @property
    def report_json(self) -> Path:
        return self.root / "report.json"

    @property
    def report_md(self) -> Path:
        return self.root / "report.md"

    @property
    def corrections(self) -> Path:
        return self.root / "corrections.json"

    @property
    def thumbnail(self) -> Path:
        return self.media / "thumb.jpg"

    def ensure(self) -> "OutputLayout":
        for p in (self.media, self.stems, self.exports, self.analysis, self.work):
            p.mkdir(parents=True, exist_ok=True)
        return self


@contextmanager
def hf_offline() -> Iterator[None]:
    """Load Hugging Face weights from the local cache without any network call (restored afterwards)."""
    try:
        import huggingface_hub.constants as c
    except ImportError:  # pragma: no cover
        yield
        return
    old = c.HF_HUB_OFFLINE
    c.HF_HUB_OFFLINE = True
    try:
        yield
    finally:
        c.HF_HUB_OFFLINE = old


def offline_first(load: Callable[[], T], what: str) -> T:
    """Try the local cache only; go online only if the weights are not cached yet (first run)."""
    import logging

    try:
        with hf_offline():
            return load()
    except Exception as exc:
        logging.getLogger(__name__).info("%s not in local cache (%s); downloading once", what, type(exc).__name__)
        return load()
