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


# ----------------------------------------------------------------------------- styled reel (layers + text styles)

@dataclass
class StyledTruth:
    path: Path
    fps: int
    frames: int
    texts: dict  # id -> dict(text, font family, style, size, fill, stroke, stroke_w, shadow, box, align, anim...)
    zoom: tuple[int, int, float, float]  # shot frames [a, b), scale at a, scale at b-1
    pip: tuple[int, int, tuple[int, int, int, int]]  # frames [a, b), rect x, y, w, h
    sticker: tuple[int, int, tuple[int, int, int, int]]
    freeze: tuple[int, int]  # frames [a, b) identical
    flash: tuple[int, int]
    cuts: list[int]


def _ff_path(p: Path) -> str:
    import sys

    s = str(p).replace("\\", "/")
    return s.replace(":", r"\:") if sys.platform == "win32" else s


def make_styled_reel(dst: Path, font_dir: Path) -> StyledTruth:
    """8 s, 1080x1920, 30 fps: a zoom-in shot, a picture-in-picture shot, a shot with a freeze frame, a shot with a
    white flash; a sticker over everything; four styled, animated texts in library fonts."""
    import numpy as np
    from PIL import Image, ImageDraw

    work = dst.parent / (dst.stem + "_parts")
    work.mkdir(parents=True, exist_ok=True)
    w, h, fps = 1080, 1920, 30
    # sticker: a pink rounded badge with a white star, RGBA
    st = Image.new("RGBA", (180, 180), (0, 0, 0, 0))
    d = ImageDraw.Draw(st)
    d.rounded_rectangle((4, 4, 176, 176), 40, fill=(255, 40, 140, 255))
    cx, cy = 90, 90
    pts = []
    for k in range(10):
        r = 60 if k % 2 == 0 else 26
        a = np.pi / 2 + k * np.pi / 5
        pts.append((cx + r * np.cos(a), cy - r * np.sin(a)))
    d.polygon(pts, fill=(255, 255, 255, 255))
    sticker_png = work / "sticker.png"
    st.save(sticker_png)

    # shots (each rendered at 1080x1920)
    s1 = "mandelbrot=size=1080x1920:rate=30"
    zoom_a, zoom_b = 0, 60
    parts = [
        # S1: zoom-in 1.0 -> 1.3 about the centre
        f"{s1},trim=end_frame=60,setpts=N/30/TB,scale=w='trunc(1080*(1+0.3*n/59)/2)*2':h='trunc(1920*(1+0.3*n/59)/2)*2':"
        f"eval=frame,crop=1080:1920,setsar=1,format=yuv420p",
        # S2: testsrc2 with a picture-in-picture (smpte bars 420x300 at 600,260 with a white 6 px frame)
        None,
        # S3: life with a freeze frame (frames 150..164 repeat frame 150)
        None,
        # S4: cellauto with a white flash at 200..202
        "cellauto=size=1080x1920:rate=30:rule=30,trim=end_frame=60,setpts=N/30/TB,"
        "drawbox=x=0:y=0:w=iw:h=ih:color=white:t=fill:enable='between(n,20,22)',format=yuv420p",
    ]
    ff(["-f", "lavfi", "-i", parts[0], "-frames:v", "60", "-c:v", "libx264", "-crf", "12", str(work / "s1.mp4")])
    ff(["-f", "lavfi", "-i", "testsrc2=size=1080x1920:rate=30", "-f", "lavfi", "-i", "smptehdbars=size=408x288:rate=30",
        "-filter_complex", "[1:v]pad=420:300:6:6:white[p];[0:v][p]overlay=600:260,format=yuv420p",
        "-frames:v", "60", "-c:v", "libx264", "-crf", "12", str(work / "s2.mp4")])
    life = "life=size=1080x1920:rate=30:mold=10:ratio=0.2:death_color=#202060:life_color=#ffcc00"
    ff(["-f", "lavfi", "-i", life, "-filter_complex",
        "[0:v]trim=end_frame=45,setpts=N/30/TB[a];[a]split[a1][a2];[a2]trim=start_frame=30,setpts=N/30/TB,"
        "tpad=stop_mode=clone:stop_duration=0.5,trim=start_frame=0:end_frame=30,setpts=N/30/TB[b];"
        "[a1]trim=end_frame=30,setpts=N/30/TB[c];[c][b]concat=n=2:v=1:a=0,format=yuv420p",
        "-frames:v", "60", "-c:v", "libx264", "-crf", "12", str(work / "s3.mp4")])
    ff(["-f", "lavfi", "-i", parts[3], "-frames:v", "60", "-c:v", "libx264", "-crf", "12", str(work / "s4.mp4")])
    lst = work / "list.txt"
    lst.write_text("".join(f"file '{(work / f's{i}.mp4').resolve().as_posix()}'\n" for i in range(1, 5)))
    ff(["-f", "concat", "-safe", "0", "-i", str(lst), "-c", "copy", str(work / "shots.mp4")])

    anton, poppins = _ff_path(font_dir / "Anton-400.ttf"), _ff_path(font_dir / "Poppins-700.ttf")
    mont8, mont6 = _ff_path(font_dir / "Montserrat-800.ttf"), _ff_path(font_dir / "Montserrat-600.ttf")
    (work / "t3.txt").write_text("THIS IS\nLINE TWO", encoding="utf-8")
    t3file = _ff_path(work / "t3.txt")
    draws = [
        # T1: pop-in 40 -> 120 px over 0.3 s from 0.3 s, white, drop shadow 6/6 black, centred, top y=300
        f"drawtext=fontfile='{anton}':text='BIG NEWS':fontsize='if(lt(t,0.6),40+80*(t-0.3)/0.3,120)':fontcolor=white:"
        f"shadowx=6:shadowy=6:shadowcolor=black:x=(w-text_w)/2:y=300:enable='between(t,0.3,2.0)'",
        # T2: slide in from the left, yellow on a black box (20 px padding), left-aligned
        f"drawtext=fontfile='{poppins}':text='Swipe for more':fontsize=64:fontcolor=0xFFD400:box=1:boxcolor=black:"
        f"boxborderw=20:x='80-600*max(0,1-(t-2.2)/0.4)':y=1200:enable='between(t,2.2,4.5)'",
        # T3: two lines, white with a 5 px black outline, centred, fades in over 0.5 s
        f"drawtext=fontfile='{mont8}':textfile='{t3file}':fontsize=90:fontcolor=white:borderw=5:bordercolor=black:"
        f"line_spacing=10:text_align=C:x=(w-text_w)/2:y=820:alpha='min(1,(t-4.8)/0.5)':enable='between(t,4.8,7.5)'",
        # T4: persistent handle
        f"drawtext=fontfile='{mont6}':text='@forge.studio':fontsize=40:fontcolor=white:x=40:y=80",
    ]
    ff(["-i", str(work / "shots.mp4"), "-i", str(sticker_png), "-filter_complex",
        f"[0:v][1:v]overlay=80:1560,{','.join(draws)},format=yuv420p", "-c:v", "libx264", "-crf", "14",
        "-an", str(dst)])
    texts = {
        "T1": dict(text="BIG NEWS", family="Anton", style="Regular", size=120, fill="#FFFFFF", stroke=None,
                   shadow=(6, 6), box=None, align="center", anim="pop", start=0.3, end=2.0),
        "T2": dict(text="Swipe for more", family="Poppins", style="Bold", size=64, fill="#FFD400", stroke=None,
                   shadow=None, box=("#000000", 20), align="left", anim="slide", start=2.2, end=4.5),
        "T3": dict(text="THIS IS\nLINE TWO", family="Montserrat", style="ExtraBold", size=90, fill="#FFFFFF",
                   stroke=("#000000", 5), shadow=None, box=None, align="center", anim="fade", start=4.8, end=7.5),
        "T4": dict(text="@forge.studio", family="Montserrat", style="SemiBold", size=40, fill="#FFFFFF",
                   stroke=None, shadow=None, box=None, align="left", anim="static", start=0.0, end=8.0),
    }
    return StyledTruth(dst, fps, 240, texts, (0, 60, 1.0, 1.3), (60, 120, (600, 260, 420, 300)),
                       (0, 240, (80, 1560, 180, 180)), (164, 180), (200, 203), [60, 120, 180])
