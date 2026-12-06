"""Synthetic test media generated with ffmpeg, so ground truth is exact."""

from __future__ import annotations

import subprocess
from dataclasses import dataclass, field
from pathlib import Path

W, H, FPS = 540, 960, 30

# Visually distinct lavfi sources (each animated so they are not flat frames).
SOURCES = [
    "testsrc2=size={w}x{h}:rate={fps}",
    "mandelbrot=size={w}x{h}:rate={fps}",
    "life=size={w}x{h}:rate={fps}:mold=10:ratio=0.2:death_color=#202060:life_color=#ffcc00",
    "smptehdbars=size={w}x{h}:rate={fps}",
    "cellauto=size={w}x{h}:rate={fps}:rule=110",
]


def ff(args: list[str]) -> None:
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", *args], check=True)


@dataclass
class CutClip:
    path: Path
    hard_cuts: list[int]  # first frame of new shot
    dissolves: list[tuple[int, int]] = field(default_factory=list)  # (start_frame, end_frame) inclusive
    fades_black: list[tuple[int, int]] = field(default_factory=list)
    frames: int = 0


def make_cut_clip(dst: Path, shot_frames=(45, 60, 50, 60), dissolve_after: int | None = 2,
                  dissolve_frames: int = 15) -> CutClip:
    """Shots of distinct sources joined by hard cuts; optionally a cross-dissolve after shot index `dissolve_after`."""
    inputs: list[str] = []
    for i, n in enumerate(shot_frames):
        src = SOURCES[i % len(SOURCES)].format(w=W, h=H, fps=FPS)
        inputs += ["-f", "lavfi", "-t", f"{(n + 5) / FPS:.6f}", "-i", src]
    hard: list[int] = []
    dissolves: list[tuple[int, int]] = []
    parts = []
    for i, n in enumerate(shot_frames):
        parts.append(f"[{i}:v]trim=end_frame={n},format=yuv420p,setsar=1,setpts=N/{FPS}/TB,settb=1/{FPS}[v{i}]")
    chain = "v0"
    pos = shot_frames[0]
    for i in range(1, len(shot_frames)):
        out = f"c{i}"
        if dissolve_after is not None and i == dissolve_after + 1:
            off = pos - dissolve_frames
            parts.append(f"[{chain}][v{i}]xfade=transition=fade:duration={dissolve_frames / FPS:.6f}:"
                         f"offset={off / FPS:.6f}[{out}]")
            dissolves.append((off, off + dissolve_frames - 1))
            pos = pos - dissolve_frames + shot_frames[i]
        else:
            parts.append(f"[{chain}][v{i}]concat=n=2:v=1:a=0,settb=1/{FPS}[{out}]")
            hard.append(pos)
            pos += shot_frames[i]
        chain = out
    ff([*inputs, "-filter_complex", ";".join(parts), "-map", f"[{chain}]", "-r", str(FPS), "-c:v", "libx264",
        "-pix_fmt", "yuv420p", "-g", "15", str(dst)])
    return CutClip(dst, hard, dissolves, frames=pos)


def make_click_track(dst: Path, bpm: float = 120.0, seconds: float = 12.0, sr: int = 44100,
                     first: float = 0.25) -> list[float]:
    period = 60.0 / bpm
    ff(["-f", "lavfi", "-i",
        f"aevalsrc='if(lt(mod(t-{first}+{period},{period}),0.03)*gte(t,{first}),"
        f"sin(2*PI*1000*t)*exp(-60*mod(t-{first}+{period},{period})),0)':s={sr}:d={seconds}",
        "-ac", "2", "-c:a", "pcm_s16le", str(dst)])
    beats, t = [], first
    while t < seconds - 1e-6:
        beats.append(round(t, 6))
        t += period
    return beats


# ----------------------------------------------------------------------------- full synthetic reel

def _font() -> str:
    import sys

    cands = ["C:/Windows/Fonts/arialbd.ttf", "C:/Windows/Fonts/arial.ttf", "/System/Library/Fonts/Helvetica.ttc",
             "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", "/usr/share/fonts/TTF/DejaVuSans-Bold.ttf"]
    for c in cands:
        if Path(c).is_file():
            return c.replace(":", r"\:") if sys.platform == "win32" else c
    raise RuntimeError("no TTF font found for drawtext")


@dataclass
class TextTruth:
    text: str
    start: float
    end: float
    y_frac: float  # top of text box as fraction of height (approx)
    color: str


@dataclass
class ReelTruth:
    path: Path
    fps: int
    hard_cuts: list[int]
    dissolves: list[tuple[int, int]]
    beats: list[float]
    bpm: float
    captions: list[TextTruth]
    persistent: list[TextTruth]
    speech_text: str
    speech_start: float


def tts_wav(text: str, dst: Path) -> bool:
    """Windows SAPI text-to-speech (offline). Returns False where unavailable."""
    import shutil
    import sys

    if sys.platform != "win32" or not shutil.which("powershell"):
        return False
    ps = ("Add-Type -AssemblyName System.Speech; $s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
          f"$s.Rate = 0; $s.SetOutputToWaveFile('{dst}'); $s.Speak('{text}'); $s.Dispose()")
    subprocess.run(["powershell", "-NoProfile", "-Command", ps], check=True)
    return dst.is_file() and dst.stat().st_size > 1000


def make_reel(dst: Path, w: int = 1080, h: int = 1920) -> ReelTruth:
    """~8 s 'reel': 5 shots (4 hard cuts + 1 dissolve), burned captions, a persistent handle, 120 BPM clicks
    mixed with TTS speech."""
    global W, H
    work = dst.parent / (dst.stem + "_parts")
    work.mkdir(parents=True, exist_ok=True)
    W0, H0 = W, H
    W, H = w, h
    try:
        cut = make_cut_clip(work / "video.mp4", shot_frames=(45, 54, 51, 60, 48), dissolve_after=2, dissolve_frames=12)
    finally:
        W, H = W0, H0
    dur = cut.frames / FPS
    font = _font()
    caps = [TextTruth("HELLO WORLD", 0.5, 2.0, 0.72, "#FFFFFF"), TextTruth("SECOND CAPTION", 2.5, 4.5, 0.72, "#FFDD00"),
            TextTruth("MAKE IT POP", 5.0, 7.0, 0.30, "#FFFFFF")]
    pers = [TextTruth("@reelforge", 0.0, dur, 0.04, "#FFFFFF")]
    fs = int(h * 0.04)
    draws = []
    for c in caps:
        col = "white" if c.color == "#FFFFFF" else "0xFFDD00"
        draws.append(f"drawtext=fontfile='{font}':text='{c.text}':fontsize={fs}:fontcolor={col}:borderw=4:"
                     f"bordercolor=black:x=(w-text_w)/2:y={int(c.y_frac * h)}:enable='between(t,{c.start},{c.end - 1e-3})'")
    for c in pers:
        draws.append(f"drawtext=fontfile='{font}':text='{c.text}':fontsize={int(h * 0.022)}:fontcolor=white:"
                     f"borderw=2:bordercolor=black:x={int(w * 0.04)}:y={int(c.y_frac * h)}")
    texted = work / "texted.mp4"
    ff(["-i", str(cut.path), "-vf", ",".join(draws), "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "16",
        str(texted)])

    click = work / "click.wav"
    beats = make_click_track(click, bpm=120.0, seconds=dur, first=0.25)
    speech_text = "This is a test reel for reel forge. Cuts, captions and beats."
    speech = work / "speech.wav"
    speech_start = 1.0
    has_speech = tts_wav(speech_text, speech)
    audio = work / "mix.wav"
    if has_speech:
        ff(["-i", str(click), "-i", str(speech), "-filter_complex",
            f"[1:a]aresample=44100,aformat=channel_layouts=stereo,adelay={int(speech_start * 1000)}:all=1,volume=1.6[s];"
            f"[0:a]volume=0.6[c];[c][s]amix=inputs=2:duration=first:normalize=0[a]", "-map", "[a]",
            "-c:a", "pcm_s16le", str(audio)])
    else:
        speech_text = ""
        audio = click
    ff(["-i", str(texted), "-i", str(audio), "-map", "0:v", "-map", "1:a", "-c:v", "copy", "-c:a", "aac",
        "-b:a", "192k", "-shortest", str(dst)])
    return ReelTruth(dst, FPS, cut.hard_cuts, cut.dissolves, beats, 120.0, caps, pers, speech_text, speech_start)
