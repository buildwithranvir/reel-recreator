"""Timeline builder + writers from hand-made analysis results (no models)."""

from __future__ import annotations

import xml.etree.ElementTree as ET
from pathlib import Path

import numpy as np
import opentimelineio as otio
import pytest
import soundfile as sf

from reelforge.corrections import CaptionEdit, Corrections
from reelforge.models import (BBox, BeatsResult, Boundary, CutsResult, OCRResult, ProbeResult, SpeechSegment,
                              StemsResult, TextEvent, TranscriptResult, TransitionGuess, TransitionsResult, Word)
from reelforge.timeline.builder import Analysis, build_timeline
from reelforge.writers import write_all
from reelforge.writers.sidecar import srt_time

FPS = 30
N = 300


def _wav(p: Path, seconds: float) -> str:
    sf.write(str(p), np.zeros((int(44100 * seconds), 2), np.float32), 44100)
    return str(p)


@pytest.fixture()
def analysis(tmp_path) -> Analysis:
    src = tmp_path / "source.mp4"
    src.write_bytes(b"")  # writers only need the path
    probe = ProbeResult(path=str(src), width=1080, height=1920, fps_num=FPS, fps_den=1, duration=N / FPS,
                        frame_count=N, vfr=False, has_audio=True, audio_sample_rate=44100, audio_channels=2)
    b = [
        Boundary(frame=60, time=2.0, type="hard", confidence=0.98, start_frame=60, end_frame=60,
                 sources=["transnetv2", "scenedetect"]),
        Boundary(frame=150, time=5.0, type="gradual", confidence=0.9, start_frame=144, end_frame=155,
                 sources=["transnetv2"]),
        Boundary(frame=200, time=200 / 30, type="hard", confidence=0.35, start_frame=200, end_frame=200,
                 sources=["scenedetect"]),
        Boundary(frame=240, time=8.0, type="hard", confidence=0.7, start_frame=240, end_frame=240,
                 sources=["transnetv2"]),
    ]
    cuts = CutsResult(fps=FPS, frame_count=N, boundaries=b, accepted_threshold=0.5, detector="test")
    trans = TransitionsResult(transitions=[TransitionGuess(boundary_frame=150, start_frame=144, end_frame=155,
                                                           kind="dissolve", confidence=0.8)])
    stems = StemsResult(model="t", original=_wav(tmp_path / "original.wav", 10), vocals=_wav(tmp_path / "vocals.wav", 10),
                        music=_wav(tmp_path / "music.wav", 10))
    beats = BeatsResult(engine="t", beats=[0.5 * i for i in range(1, 20)], downbeats=[2.0 * i for i in range(1, 5)],
                        bpm=120, confidence=0.9)
    ocr = OCRResult(engine="t", sample_fps=5, events=[
        TextEvent(id="ocr000", text="HELLO", start=0.5, end=2.0, bbox=BBox(x=0.3, y=0.7, w=0.4, h=0.05),
                  color="#FFFFFF", font_px=60, lines=1, kind="caption", confidence=0.9, samples=8),
        TextEvent(id="ocr001", text="@handle", start=0.0, end=10.0, bbox=BBox(x=0.03, y=0.03, w=0.2, h=0.02),
                  color="#FFFFFF", font_px=30, lines=1, kind="persistent", confidence=0.9, samples=50)])
    tr = TranscriptResult(model="t", language="en", language_probability=0.99, confidence=0.9, segments=[
        SpeechSegment(start=1.0, end=2.0, text="hi there", avg_logprob=-0.1, no_speech_prob=0.01,
                      words=[Word(start=1.0, end=1.4, text="hi", probability=0.9),
                             Word(start=1.5, end=2.0, text="there", probability=0.9)])])
    return Analysis(reel_id="test", probe=probe, source_path=str(src), cuts=cuts, transitions=trans, stems=stems,
                    transcript=tr, ocr=ocr, beats=beats)


def test_builder_layout(analysis):
    tl = build_timeline(analysis)
    v1 = tl.video_tracks[0].clips
    assert [(c.start, c.end) for c in v1] == [(0, 60), (60, 150), (150, 240), (240, 300)]
    assert all(c.src_in == c.start and c.src_out == c.end for c in v1)
    assert v1[2].transition_in is not None and v1[2].transition_in.kind == "cross_dissolve"
    assert v1[2].transition_in.duration == 12
    assert "0.98" in v1[1].name and "TN+SD" in v1[1].name
    assert tl.video_tracks[1].clips[0].enabled is False
    names = [t.name for t in tl.audio_tracks]
    assert names[0].startswith("A1 Music") and names[1].startswith("A2 Vocals") and "Original" in names[2]
    assert tl.audio_tracks[2].clips[0].enabled is False
    kinds = [m.kind for m in tl.markers]
    assert kinds.count("downbeat") == 4 and kinds.count("cut_candidate") == 1 and kinds.count("text") == 2
    assert [c.text for c in tl.captions["OCR captions"]] == ["HELLO"]
    assert tl.captions["Transcript"][0].text == "hi there"


def test_corrections(analysis):
    corr = Corrections(removed_cuts=[60], added_cuts=[100, 199],
                       caption_edits=[CaptionEdit(id="ocr000", text="HELLO!", end=2.5)])
    tl = build_timeline(analysis, corr)
    edges = [c.start for c in tl.video_tracks[0].clips]
    assert edges == [0, 100, 150, 199, 240]
    assert "manual" in tl.video_tracks[0].clips[1].name
    cap = tl.captions["OCR captions"][0]
    assert cap.text == "HELLO!" and cap.end == 2.5
    # a promoted candidate is no longer a "possible cut" marker
    assert not any(m.kind == "cut_candidate" for m in tl.markers)


def test_premiere_xml_structure(analysis, tmp_path):
    tl = build_timeline(analysis)
    out = write_all(tl, tmp_path / "exports", filmcraft=False)
    root = ET.parse(out["premiere_xml"]).getroot()
    assert root.tag == "xmeml"
    seq = root.find("sequence")
    assert seq.findtext("rate/timebase") == "30" and seq.findtext("rate/ntsc") == "FALSE"
    vtracks = seq.findall("media/video/track")
    assert len(vtracks) == 2
    items = list(vtracks[0])
    clips = [e for e in items if e.tag == "clipitem"]
    trans = [e for e in items if e.tag == "transitionitem"]
    assert len(clips) == 4 and len(trans) == 1
    # transition centred on frame 150, 12 frames => 144..156; neighbours use -1 and extended in/out
    assert (trans[0].findtext("start"), trans[0].findtext("end")) == ("144", "156")
    assert trans[0].findtext("effect/effectid") == "Cross Dissolve"
    assert clips[1].findtext("end") == "-1" and clips[1].findtext("out") == "156"
    assert clips[2].findtext("start") == "-1" and clips[2].findtext("in") == "144"
    # media: first clip carries the full file element, the rest reference it
    assert clips[0].find("file/pathurl").text.startswith("file://localhost/")
    assert clips[1].find("file").attrib == {"id": "file-1"} and len(list(clips[1].find("file"))) == 0
    ref = vtracks[1].find("clipitem")
    assert ref.findtext("enabled") == "FALSE"
    atracks = seq.findall("media/audio/track")
    assert len(atracks) == 3 and atracks[2].find("clipitem").findtext("enabled") == "FALSE"
    assert len(seq.findall("marker")) == len(tl.markers)


def test_premiere_xml_reads_back_with_otio(analysis, tmp_path):
    tl = build_timeline(analysis)
    out = write_all(tl, tmp_path / "exports", filmcraft=False)
    for key in ("premiere_xml", "premiere_xml_otio"):
        t = otio.adapters.read_from_file(out[key], adapter_name="fcp_xml")
        v1 = t.video_tracks()[0]
        clips = [c for c in v1 if isinstance(c, otio.schema.Clip)]
        assert len(clips) == 4, key
        assert any(isinstance(c, otio.schema.Transition) for c in v1), key
        assert clips[0].source_range.duration.to_frames() == 60, key
        assert clips[3].source_range.start_time.to_frames() == 240, key
        assert len(t.audio_tracks()) == 3, key


def test_sidecars(analysis, tmp_path):
    tl = build_timeline(analysis)
    out = write_all(tl, tmp_path / "exports", filmcraft=False)
    srt = Path(out["captions_srt"]).read_text(encoding="utf-8")
    assert srt.startswith("1\n00:00:00,500 --> 00:00:02,000\nHELLO\n")
    assert Path(out["transcript_srt"]).read_text(encoding="utf-8").count("-->") == 1
    assert Path(out["beats_csv"]).read_text(encoding="utf-8").count("\n") == 1 + len(analysis.beats.beats)
    fcpx = ET.parse(out["fcpxml"]).getroot()
    assert fcpx.tag == "fcpxml" and fcpx.find(".//spine") is not None
    assert srt_time(3661.5) == "01:01:01,500"


def test_ntsc_rate(analysis):
    a = analysis
    a.probe = a.probe.model_copy(update={"fps_num": 30000, "fps_den": 1001})
    tl = build_timeline(a)
    assert tl.rate.timebase == 30 and tl.rate.ntsc
