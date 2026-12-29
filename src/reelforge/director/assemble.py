"""Puts the finished video together: the pieces of film, the graphics, the subtitles and the sound. Only one short piece is worked on at a time, so length does not matter."""
from __future__ import annotations

import json
import logging
import re
import subprocess
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import numpy as np

from .. import ffmpeg
from ..errors import ReelForgeError
from ..paths import models_dir
from . import doing
from .roughcut import Piece

log = logging.getLogger(__name__)
FPS, SR = 30, 48000
SIZES = {"wide": (1920, 1080), "tall": (1080, 1920)}
CLOSER = 1.07  # every second piece is framed a little closer, so that a cut inside a sentence looks meant


@dataclass
class Clip:
    path: Path
    w: int
    h: int
    face: tuple[float, float]  # where the head usually is, 0..1
    bright: bool               # filmed in HDR: has to be brought back to normal colours
    yellow: float | None = None  # how yellow what should be grey is (blue: below 0); None: not measured, and then the colours stay as they are
    stand: float = 0.5  # where the head is put when the picture is cut to a shape, from left to right: in the middle, or where it is in the reel
    tall: float = 0.0   # how high the face is, 0..1 of the picture; 0: not known
    mood: str = ""      # light and colours of the reel, as a filter
    raw: bool = False   # a clip of the reel: it is shown as it is


def _run(args: list[str], what: str, wait: float = 1800, long: float = 0) -> str:
    """long: how many seconds of video or sound go through, so that the page can show how far it is."""
    def line(x: str) -> None:
        if m := re.match(r"out_time_us=(\d+)", x):
            s = min(long, int(m[1]) / 1e6)
            doing.now(f"{s:.0f} of {long:.0f} seconds done", round(s, 1), round(long, 1))
    code, _, err = doing.run([ffmpeg.require("ffmpeg"), "-hide_banner", "-y", *(["-progress", "pipe:1", "-stats_period", "0.7"] if long else []), *args], line, wait)
    if code:
        raise ReelForgeError(f"{what} did not work.", err.strip()[-300:])
    return err


@lru_cache(maxsize=1)
def codec() -> tuple[str, ...]:
    """The graphics card's own video writer when it is there: many times faster, and it leaves the processor alone."""
    fast = ("-c:v", "h264_nvenc", "-preset", "p5", "-rc", "vbr", "-cq", "19", "-b:v", "0", "-pix_fmt", "yuv420p")
    try:
        _run(["-v", "error", "-f", "lavfi", "-i", "color=s=640x360:r=30:d=0.2", *fast, "-f", "null", "-"], "test", 30)
        return fast
    except (ReelForgeError, subprocess.TimeoutExpired):
        return ("-c:v", "libx264", "-preset", "veryfast", "-crf", "17", "-pix_fmt", "yuv420p")


COLOUR = ["-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709", "-color_range", "tv"]


def look_at(path: Path) -> Clip:
    """Shape, colours, and where the speaker's head is."""
    import cv2

    from .style import _faces
    v = next(s for s in ffmpeg.ffprobe_json(path)["streams"] if s.get("codec_type") == "video")
    w, h = int(v["width"]), int(v["height"])
    if next((int(float(s["rotation"])) for s in v.get("side_data_list", []) if "rotation" in s), 0) % 180:
        w, h = h, w
    sec = float(ffmpeg.ffprobe_json(path).get("format", {}).get("duration") or 1)
    find, at, tint, high = _faces(), [], [], []
    k = 480 / max(w, h)
    fw, fh = int(w * k) // 2 * 2, int(h * k) // 2 * 2
    if find is not None:
        find.setInputSize((fw, fh))
        for q in np.linspace(0.05, 0.95, 9):
            r = subprocess.run([ffmpeg.require("ffmpeg"), "-v", "error", "-ss", f"{sec * q:.2f}", "-i", str(path), "-frames:v", "1", "-vf", f"scale={fw}:{fh}", "-pix_fmt", "bgr24", "-f", "rawvideo", "-"],
                               capture_output=True, creationflags=ffmpeg._CREATE_NO_WINDOW)
            if len(r.stdout) != fw * fh * 3:
                continue
            pic = np.frombuffer(r.stdout, np.uint8).reshape(fh, fw, 3).copy()
            tint.append(cast(pic))
            _, L = find.detect(pic)
            if L is not None:
                b = max(L, key=lambda f: f[2] * f[3])
                at.append(((b[0] + b[2] / 2) / fw, (b[1] + b[3] / 2) / fh))
                high.append(b[3] / fh)
    face = tuple(float(x) for x in np.median(np.array(at), axis=0)) if at else (0.5, 0.4)
    return Clip(path, w, h, face, v.get("color_transfer") in ("arib-std-b67", "smpte2084"), round(float(np.median(tint)), 2) if tint else None, tall=round(float(np.median(high)), 4) if high else 0.0)  # type: ignore[arg-type]


def cast(pic: np.ndarray) -> float:
    """How yellow the light is, read from walls and other things that are nearly grey. 0 when there is too little of that."""
    import cv2
    x = cv2.cvtColor(pic, cv2.COLOR_BGR2LAB).astype(np.float32)
    y, a, b = x[..., 0] / 2.55, x[..., 1] - 128, x[..., 2] - 128
    grey = (y > 30) & (y < 92) & (np.hypot(a, b) < 20) & (np.abs(a) < 7)
    return float(np.median(b[grey])) if grey.mean() > 0.08 else 0.0


def grade(c: Clip) -> str:
    """Light like in the creators' videos: grey is grey, black is deep, skin has some colour. Little enough that nobody sees a filter."""
    if c.yellow is None or c.bright:
        return ""
    k = max(-0.06, min(0.06, c.yellow * 0.0062))  # about half of it: warm light may stay warm
    return f"colorbalance=bm={k:.3f}:bs={k * 0.35:.3f}:rm={-k * 0.2:.3f},curves=all='0/0 0.22/0.2 0.55/0.575 1/1',eq=saturation=1.07,"


def framing(c: Clip, W: int, H: int, close: float) -> str:
    """Cuts the picture to the wanted shape around the head, and never shows an empty edge."""
    k = max(W / c.w, H / c.h) * close
    w, h = max(W, round(c.w * k / 2) * 2), max(H, round(c.h * k / 2) * 2)
    x = min(max(c.face[0] * w - W * c.stand, 0), w - W)
    y = min(max(c.face[1] * h - H * 0.38, 0), h - H) if h > H else 0
    if close > 1 and abs(W / H - c.w / c.h) < 0.02:  # only a little closer: grows around the head, which stays where it was
        x, y = min(max(c.face[0] * (w - W), 0), w - W), min(max(c.face[1] * (h - H), 0), h - H)
    tone = "zscale=t=linear:npl=203,format=gbrpf32le,zscale=p=bt709,tonemap=hable:desat=0,zscale=t=bt709:m=bt709:r=tv,format=yuv420p," if c.bright else ""
    return f"{tone}{grade(c)}scale={w}:{h}:flags=lanczos,crop={W}:{H}:{round(x)}:{round(y)},{c.mood}setsar=1"


LATE = SR // 40  # how many samples the noise filter is behind


# ---- sound ----------------------------------------------------------------------------------------------------------
def voice(paths: list[Path], pieces: list[Piece]) -> np.ndarray:
    """The kept pieces one after the other, each with a very short fade so that no cut clicks."""
    out = np.zeros(round(sum(p.b - p.a for p in pieces) * SR) + SR // 10, np.float32)
    t = 0.0
    doing.say("Taking your voice out of the clips", by="FFmpeg")
    for i, p in enumerate(pieces):
        doing.now(f"piece {i + 1} of {len(pieces)}", i + 1, len(pieces))
        r = subprocess.run([ffmpeg.require("ffmpeg"), "-v", "error", "-ss", f"{p.a:.3f}", "-t", f"{p.b - p.a + 0.05:.3f}", "-i", str(paths[p.clip]), "-vn", "-ac", "1", "-ar", str(SR), "-f", "f32le", "-"],
                           capture_output=True, creationflags=ffmpeg._CREATE_NO_WINDOW)
        n = round((t + p.b - p.a) * SR) - round(t * SR)
        a = np.frombuffer(r.stdout, np.float32)[:n].copy()
        f = min(len(a) // 2, SR // 125)
        if f:
            a[:f] *= np.linspace(0, 1, f)
            a[-f:] *= np.linspace(1, 0, f)
        at = round(t * SR)
        out[at:at + len(a)] += a
        t += p.b - p.a
    return out[:round(t * SR)]


def sounds(n: int, moves: list[tuple[float, str]]) -> np.ndarray:
    """Quiet sounds on what moves: air for a whip or a zoom, a soft tap for a flash or a big word. Never the same one twice in a row."""
    from ..editor.sfx import SR as S0, hit, whoosh
    out = np.zeros(n, np.float32)
    for i, (t, kind) in enumerate(moves):
        if kind == "hit":
            w, loud, lead = hit(0.32 + 0.05 * (i % 3), seed=i * 5 + 2), 0.05, 0.0
        else:
            w, loud, lead = whoosh(0.34 + 0.07 * (i % 4), seed=i * 7 + 1), (0.075 if kind == "whoosh" else 0.045) + 0.012 * (i % 2), 0.2
        w = np.interp(np.arange(0, len(w), S0 / SR), np.arange(len(w)), w).astype(np.float32) * loud
        at = max(0, round((t - lead) * SR))
        w = w[:max(0, n - at)]
        out[at:at + len(w)] += w
    return out


def master(v: np.ndarray, fx: np.ndarray, noisy: bool, beat: Path | None, out: Path, loud: float = 1.0, under: float = 1.0) -> None:
    """Clean voice, a beat that steps back while somebody talks, and the loudness YouTube and Instagram play at.
    loud, under: all of it, and the beat, times what is usual."""
    import soundfile as sf
    a, b = out.with_name("voice.wav"), out.with_name("fx.wav")
    sf.write(str(a), v, SR)
    sf.write(str(b), fx, SR)
    # (setting the loudness swallows the last moment too, so there is a little silence behind it, which is cut off again)
    # taking the noise out makes the voice 25 ms late and swallows its end: that is given back, or the lips would not fit
    clean = "highpass=f=75," + (f"apad=pad_dur=0.2,afftdn=nr=10:nf=-42:tn=1,atrim=start_sample={LATE}:end_sample={LATE + len(v)},asetpts=PTS-STARTPTS," if noisy else "") + "acompressor=threshold=-21dB:ratio=2.6:attack=8:release=140:makeup=2"
    inputs, mix = ["-i", str(a), "-i", str(b)], f"[0]{clean}[v];[v][1]amix=2:normalize=0:duration=first[m]"
    if beat:
        inputs += ["-stream_loop", "-1", "-i", str(beat)]
        mix = (f"[0]{clean},asplit[v][k];[2]loudnorm=I=-31:TP=-6,volume={under:.3f},aresample={SR},aformat=channel_layouts=mono[s];[s][k]sidechaincompress=threshold=0.03:ratio=5:attack=60:release=500[d];"
               f"[v][1][d]amix=3:normalize=0:duration=first,afade=t=out:st={max(0, len(v) / SR - 1.2):.2f}:d=1.2[m]")
    doing.say("Measuring how loud the sound is", by="FFmpeg")
    said = _run([*inputs, "-filter_complex", mix + ";[m]loudnorm=I=-14:TP=-1.2:LRA=9:print_format=json[o]", "-map", "[o]", "-t", f"{len(v) / SR:.3f}", "-f", "null", "-"], "Measuring the sound", long=len(v) / SR)
    m = json.loads(said[said.rindex("{"):said.rindex("}") + 1])
    second = f"loudnorm=I=-14:TP=-1.2:LRA=9:measured_I={m['input_i']}:measured_TP={m['input_tp']}:measured_LRA={m['input_lra']}:measured_thresh={m['input_thresh']}:offset={m['target_offset']}:linear=true" if m["input_i"] != "-inf" else "anull"
    if abs(loud - 1) > 0.01:
        second += f",volume={loud:.3f},alimiter=limit=0.89:level=false"
    doing.say("Cleaning your voice and setting the loudness" + (" with the beat under it" if beat else ""), by="FFmpeg")
    _run(["-v", "error", *inputs, "-filter_complex", f"{mix};[m]apad=pad_dur=0.3,{second},aresample={SR},asetpts=N/SR/TB,atrim=end_sample={len(v)}[o]", "-map", "[o]", "-ac", "2", str(out)], "Mixing the sound", long=len(v) / SR)


# ---- subtitles ------------------------------------------------------------------------------------------------------
def subtitles(lines: list[tuple[float, float, str]], hide: list[tuple[float, float]], shape: str, out: Path) -> None:
    """Calm, large and readable. None while a graphic fills the picture: it has words of its own."""
    W, H = SIZES[shape]
    size, low = (62, 92) if shape == "wide" else (84, 560)
    st = lambda t: f"{int(t // 3600)}:{int(t // 60) % 60:02d}:{t % 60:05.2f}"
    head = (f"[Script Info]\nScriptType: v4.00+\nPlayResX: {W}\nPlayResY: {H}\nWrapStyle: 0\nScaledBorderAndShadow: yes\n\n[V4+ Styles]\n"
            "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding\n"
            f"Style: Main,Geist,{size},&H00FFFFFF,&H00FFFFFF,&H64000000,&H00000000,-1,0,0,0,100,100,-0.6,0,1,2.2,0,2,{W // 9},{W // 9},{low},1\n"
            f"Style: Soft,Geist,{size},&HFF000000,&HFF000000,&H5A000000,&H00000000,-1,0,0,0,100,100,-0.6,0,1,9,0,2,{W // 9},{W // 9},{low},1\n\n[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n")
    rows = []
    for a, b, t in lines:
        for x, y in hide:
            if a < y and b > x:  # what is left of it beside the graphic
                a, b = (a, x) if x - a > b - y else (y, b)
        if b - a < 0.2:
            continue
        t = re.sub(r"[{}\\\n]", " ", t)
        rows += [f"Dialogue: 0,{st(a)},{st(b)},Soft,,0,0,0,,{{\\blur14\\fad(50,40)}}{t}", f"Dialogue: 1,{st(a)},{st(b)},Main,,0,0,0,,{{\\blur0.6\\fad(50,40)}}{t}"]
    out.write_text(head + "\n".join(rows) + "\n", encoding="utf-8")


# ---- picture --------------------------------------------------------------------------------------------------------
def film(clips: list[Clip], pieces: list[Piece], graphics: list[tuple[float, float, Path]], shape: str, folder: Path, tell=lambda k: None, broll: list[tuple[float, float, Clip, float]] = ()) -> list[Path]:
    """The picture as short films in a row: pieces of the speaker, and graphics in their places. A piece that is there already is not made again."""
    W, H = SIZES[shape]
    folder.mkdir(parents=True, exist_ok=True)
    fr = lambda t: round(t * FPS)
    parts: list[tuple[int, int, list[str], str]] = []  # (first frame, frames, input, picture chain)
    t, close = 0.0, False
    last = None
    G = [(fr(a), fr(b), p) for a, b, p in graphics]
    B = [(fr(a), fr(b), c, start) for a, b, c, start in broll]
    for p in pieces:
        close = not close if last == p.clip else False
        last = p.clip
        a, b = fr(t), fr(t + p.b - p.a)
        free = [(a, b)]
        for x, y, *_ in G + B:
            free = [q for u, v in free for q in ((u, min(v, x)), (max(u, y), v)) if q[1] > q[0]]
        for u, v in free:
            at = p.a + (u - a) / FPS
            parts.append((u, v - u, ["-ss", f"{at:.4f}", "-i", str(clips[p.clip].path)], framing(clips[p.clip], W, H, CLOSER if close else 1.0)))
        t += p.b - p.a
    parts += [(x, y - x, ["-i", str(p)], f"scale={W}:{H},setsar=1") for x, y, p in G if y > x]
    parts += [(x, y - x, ["-ss", f"{start:.4f}", "-i", str(c.path)], framing(c, W, H, 1.0)) for x, y, c, start in B if y > x]
    parts.sort(key=lambda q: q[0])
    out = []
    import hashlib
    doing.say("Cutting the film", f"{len(parts)} pieces: you, and the graphics between", by="FFmpeg")
    for i, (_, n, src, chain) in enumerate(parts):
        doing.now(f"piece {i + 1} of {len(parts)}, {n / FPS:.1f} seconds long", i + 1, len(parts))
        name = hashlib.sha1(json.dumps([n, src, chain, codec(), Path(src[-1]).stat().st_mtime]).encode()).hexdigest()[:16]
        f = folder / f"{name}.mp4"
        if not f.is_file():
            half = folder / f"{name}.part.mp4"
            # the last picture is held if the source ends a moment early, so that sound and picture stay together
            _run(["-v", "error", *src, "-an", "-vf", f"fps={FPS},{chain},tpad=stop_mode=clone:stop_duration=2,format=yuv420p", "-frames:v", str(n), *codec(), "-g", "30", *COLOUR, "-video_track_timescale", "30000", str(half)], "Cutting the film")
            half.replace(f)
        out.append(f)
        tell((i + 1) / len(parts))
    return out


def finish(films: list[Path], ass: Path, sound: Path, out: Path, long: float = 0) -> None:
    doing.say("Joining picture, sound and subtitles into the finished video", by="FFmpeg")
    lst = out.with_name("films.txt")
    quoted = lambda p: p.resolve().as_posix().replace("'", "'\\''")
    lst.write_text("".join(f"file '{quoted(p)}'\n" for p in films), encoding="utf-8")
    esc = lambda p: str(p).replace("\\", "/").replace(":", "\\:").replace("'", "\\'")
    half = out.with_name(out.stem + ".part.mp4")
    _run(["-v", "error", "-f", "concat", "-safe", "0", "-i", str(lst), "-i", str(sound), "-vf", f"ass='{esc(ass)}':fontsdir='{esc(models_dir() / 'fonts' / 'google')}'", *codec(), *COLOUR,
          "-c:a", "aac", "-b:a", "256k", "-movflags", "+faststart", "-shortest", str(half)], "Writing the video", 7200, long)
    half.replace(out)


# ---- the last look --------------------------------------------------------------------------------------------------
def inspect(out: Path, seconds: float, usual: bool = True) -> list[str]:
    """What a viewer would notice: black pictures, silence, wrong length, wrong loudness."""
    bad = []
    doing.say("Watching the video for black pictures, silence and wrong loudness", by="FFmpeg")
    info = ffmpeg.ffprobe_json(out)
    got = {s["codec_type"]: float(s.get("duration") or info["format"]["duration"]) for s in info["streams"]}
    if abs(got.get("video", 0) - seconds) > 0.12 or abs(got.get("audio", 0) - got.get("video", 0)) > 0.12:
        bad.append(f"length: picture {got.get('video', 0):.2f} s, sound {got.get('audio', 0):.2f} s, planned {seconds:.2f} s")
    said = _run(["-i", str(out), "-vf", "blackdetect=d=0.06:pix_th=0.03:pic_th=0.995", "-af", "silencedetect=n=-48dB:d=1.4,ebur128", "-f", "null", "-"], "The last look", long=seconds)
    bad += [f"black picture at {float(m):.1f} s" for m in re.findall(r"black_start:([\d.]+)", said)]
    bad += [f"silence at {float(m):.1f} s" for m in re.findall(r"silence_start: ([\d.]+)", said) if float(m) < seconds - 1.6]
    loud = re.findall(r"I:\s+(-?[\d.]+) LUFS", said)
    if usual and loud and not -16.5 <= float(loud[-1]) <= -12:
        bad.append(f"loudness {loud[-1]} (should be about -14)")
    doing.result("; ".join(bad) or "nothing wrong found")
    return bad
