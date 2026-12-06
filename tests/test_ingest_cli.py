"""Local-file ingest and the CLI's file/folder expansion (no models)."""

from __future__ import annotations

import pytest

from reelforge.cli import _expand_sources
from reelforge.errors import IngestError
from reelforge.ingest import check_video_file, import_local, reel_id_for

from test_api import tiny_video


def test_import_local_mp4_and_mov(tmp_path):
    for ext in (".mp4", ".mov"):
        src = tmp_path / f"reel{ext}"
        tiny_video(src)
        res = import_local(src, tmp_path / f"media{ext}")
        assert (tmp_path / f"media{ext}" / "source.mp4").is_file()
        assert res.reel_id == reel_id_for(src) and res.reel_id.startswith("reel-")
        check_video_file(tmp_path / f"media{ext}" / "source.mp4")


def test_check_video_file_errors(tmp_path):
    with pytest.raises(IngestError, match="not found"):
        check_video_file(tmp_path / "missing.mp4")
    audio_like = tmp_path / "x.mp4"
    audio_like.write_bytes(b"\x00" * 100)
    with pytest.raises(IngestError):
        check_video_file(audio_like)


def test_expand_sources_folder(tmp_path):
    (tmp_path / "b.mp4").write_bytes(b"0")
    (tmp_path / "a.MOV").write_bytes(b"0")
    (tmp_path / "notes.txt").write_text("x")
    one = tmp_path / "single.mp4"
    assert _expand_sources([tmp_path]) == [tmp_path / "a.MOV", tmp_path / "b.mp4", one] or \
        _expand_sources([tmp_path])[:2] == [tmp_path / "a.MOV", tmp_path / "b.mp4"]
    assert _expand_sources([one]) == [one]
