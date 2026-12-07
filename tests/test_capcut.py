"""CapCut draft writer: structure, timing, text styling and install registration."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))

from test_timeline_writers import analysis  # noqa: E402,F401  (fixture)

from reelforge.models import FontGuess, TextKey, TextLayer  # noqa: E402
from reelforge.timeline.builder import build_timeline  # noqa: E402
from reelforge.writers import capcut as cc  # noqa: E402

pytest.importorskip("pycapcut")


def _font() -> str:

    for p in (Path("C:/Windows/Fonts/arialbd.ttf"), Path("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf")):
        if p.is_file():
            return str(p)
    pytest.skip("no system font to test with")


@pytest.fixture()
def timeline(analysis, tmp_path):  # noqa: F811
    import subprocess

    clip = tmp_path / "clip.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=s=1080x1920:r=30:d=10",
                    "-pix_fmt", "yuv420p", "-c:v", "libx264", "-preset", "ultrafast", str(clip)], check=True)
    tl = build_timeline(analysis)
    for m in tl.media:
        if m.has_video:
            m.path = str(clip)
    tl.overlays = []
    font = _font()
    tl.text_layers = [TextLayer(
        event_id="ocr000", kind="caption", text="HELLO\nworld", start=0.5, end=2.0,
        font=FontGuess(family="Arial", style="Bold", path=font, score=0.9), size=80.0, tracking=50.0, line_gap=100.0,
        align="center", fill="#FFEE00", stroke="#000000", stroke_width=6.0, position=(540.0, 1400.0),
        keys=[TextKey(t=0.5, x=540.0, y=1500.0, scale=60.0, opacity=0.0), TextKey(t=0.8, x=540.0, y=1400.0, scale=100.0)],
        animation="pop", confidence=0.9)]
    return tl


def test_capcut_draft(timeline, tmp_path):
    r = cc.write_capcut_draft(timeline, tmp_path)
    content = json.loads((r.draft / "draft_content.json").read_text(encoding="utf-8"))
    meta = json.loads((r.draft / "draft_meta_info.json").read_text(encoding="utf-8"))
    assert meta["draft_name"] == r.name and meta["tm_duration"] == content["duration"]
    assert content["canvas_config"]["width"] == 1080 and content["canvas_config"]["height"] == 1920
    kinds = [t["type"] for t in content["tracks"]]
    assert kinds.count("video") >= 1 and "text" in kinds and kinds.count("audio") == r.audio_tracks >= 2
    main = next(t for t in content["tracks"] if t["type"] == "video")
    assert len(main["segments"]) == r.v1_clips == len(timeline.video_tracks[0].clips)
    # segments are frame-exact and back to back
    end = 0
    for s in main["segments"]:
        assert s["target_timerange"]["start"] == end
        end += s["target_timerange"]["duration"]
    assert r.transitions == 1  # the dissolve at frame 150
    # the disabled reference is present but hidden
    hidden = [s for t in content["tracks"] if t["type"] == "video" for s in t["segments"] if not s.get("visible", True)]
    assert hidden

    text = content["materials"]["texts"][0]
    body = json.loads(text["content"])
    st = body["styles"][0]
    assert body["text"] == "HELLO\nworld"
    assert st["font"]["path"] == timeline.text_layers[0].font.path and text["font_path"] == st["font"]["path"]
    assert st["fill"]["content"]["solid"]["color"] == pytest.approx([1.0, 0xEE / 255, 0.0])
    assert st["size"] == pytest.approx(80.0 / cc.px_per_size(1080, timeline.text_layers[0].font.path))
    assert st["strokes"] and text["check_flag"] & 8
    asc, desc = cc.typo_metrics(timeline.text_layers[0].font.path)
    assert text["letter_spacing"] == pytest.approx(0.05 / (asc + desc), abs=1e-3)  # 50/1000 em in line heights
    seg = next(s for t in content["tracks"] if t["type"] == "text" for s in t["segments"])
    assert seg["target_timerange"]["start"] == 500_000
    kf = {k["property_type"]: k["keyframe_list"] for k in seg["common_keyframes"]}
    assert "KFTypeScaleX" in kf and len(kf["KFTypeScaleX"]) == 2
    assert kf["KFTypeScaleX"][0]["values"][0] == pytest.approx(0.6)
    assert [k["values"][0] for k in kf["KFTypeGlobalAlpha"]] == [0.0, 1.0] and "KFTypeAlpha" not in kf
    # rest position: box centre below the baseline anchor, y up, half-canvas units
    assert -1 < seg["clip"]["transform"]["y"] < -0.3


def test_capcut_install_registers(timeline, tmp_path):
    r = cc.write_capcut_draft(timeline, tmp_path / "exports")
    root = tmp_path / "drafts"
    root.mkdir()
    dest = cc.install_capcut_draft(r.draft, root)
    reg = json.loads((root / "root_meta_info.json").read_text(encoding="utf-8"))
    assert reg["all_draft_store"][0]["draft_fold_path"] == dest.as_posix()
    cc.install_capcut_draft(r.draft, root)  # again: replaced, not duplicated
    reg = json.loads((root / "root_meta_info.json").read_text(encoding="utf-8"))
    assert len(reg["all_draft_store"]) == 1


def test_capcut_install_keeps_edits(timeline, tmp_path):
    r = cc.write_capcut_draft(timeline, tmp_path / "exports")
    root = tmp_path / "drafts"
    root.mkdir()
    first = cc.install_capcut_draft(r.draft, root)
    edited = first / "draft_content.json"
    edited.write_text(edited.read_text(encoding="utf-8") + " ", encoding="utf-8")  # saved by CapCut
    second = cc.install_capcut_draft(r.draft, root)
    assert second != first and edited.read_text(encoding="utf-8").endswith(" ")
    reg = json.loads((root / "root_meta_info.json").read_text(encoding="utf-8"))
    assert {d["draft_name"] for d in reg["all_draft_store"]} == {first.name, second.name}
    (root / "root_meta_info.json").write_text("not json", encoding="utf-8")
    with pytest.raises(ValueError):
        cc.install_capcut_draft(r.draft, root)
    assert (root / "root_meta_info.json").read_text(encoding="utf-8") == "not json"
