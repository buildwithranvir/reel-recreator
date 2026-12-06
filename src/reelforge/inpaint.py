"""Inpainting: remove burned-in text (and overlays rebuilt as layers) with ProPainter -> media/clean.mp4.

What is removed is described by a MaskSource: either OCR caption boxes (`--inpaint` without text layers), or the
rebuilt layers (each text layer's per-frame ink box grown by its outline, shadow and box; each overlay's
cut-out), so V1 shows the footage without them and the editable layers on top replace them.

ProPainter (https://github.com/sczhou/ProPainter) is licensed under the NTU S-Lab License 1.0 — non-commercial
use only. It is cloned into the model cache and run as a subprocess with this venv's Python.

6 GB VRAM budget: ProPainter runs at a reduced work resolution (long side ≤ 640, multiples of 8, fp16, short
sub-videos). Only the masked regions are taken from its output (upscaled, feathered) and composited onto the
full-resolution original frames, so untouched pixels keep full quality.
"""

from __future__ import annotations

import logging
import shutil
import subprocess
import sys
from pathlib import Path

import numpy as np

from .analyzers import Progress, report
from .device import free_gpu_memory
from .errors import StageFailed, ToolMissing
from .ffmpeg import _CREATE_NO_WINDOW, require
from .frames import iter_frames
from .models import InpaintResult, OCRResult, OverlayLayer, ProbeResult, TextLayer
from .paths import OutputLayout, models_dir

log = logging.getLogger(__name__)

REPO = "https://github.com/sczhou/ProPainter.git"
COMMIT = "326782529a63d997cab80ab21439b92ed422b3d3"
RELEASE = "https://github.com/sczhou/ProPainter/releases/download/v0.1.0/"
WEIGHTS = ("ProPainter.pth", "raft-things.pth", "recurrent_flow_completion.pth")
WORK_LONG_SIDE = 640  # measured: 5.2 GB peak VRAM on 1080x1920 input (RAFT flow stage); 960 overflows 6 GB
PAD_FRAC = 0.35  # mask padding around each text box, as a fraction of box height


def propainter_dir() -> Path:
    return models_dir() / "ProPainter"


def propainter_cached() -> bool:
    d = propainter_dir()
    return (d / "inference_propainter.py").is_file() and all((d / "weights" / w).is_file() for w in WEIGHTS)


def fetch_propainter() -> None:
    d = propainter_dir()
    if not (d / "inference_propainter.py").is_file():
        git = shutil.which("git")
        if not git:
            raise ToolMissing("git is needed to fetch ProPainter.", "Install git (`winget install Git.Git`).")
        subprocess.run([git, "clone", REPO, str(d)], check=True)
        subprocess.run([git, "-C", str(d), "checkout", COMMIT], check=True)
    (d / "weights").mkdir(exist_ok=True)
    import urllib.request

    for w in WEIGHTS:
        dst = d / "weights" / w
        if not dst.is_file():
            log.info("downloading %s", w)
            tmp = dst.with_suffix(".part")
            urllib.request.urlretrieve(RELEASE + w, tmp)
            tmp.replace(dst)


def _work_size(w: int, h: int) -> tuple[int, int]:
    s = min(1.0, WORK_LONG_SIDE / max(w, h))
    return int(w * s) // 8 * 8, int(h * s) // 8 * 8


def build_masks(ocr: OCRResult, n_frames: int, fps: float, w: int, h: int) -> tuple[np.ndarray, int]:
    """Boolean mask per frame (n, h, w) from caption events (persistent overlays are left alone)."""
    masks = np.zeros((n_frames, h, w), bool)
    used = 0
    for ev in ocr.events:
        if ev.kind != "caption":
            continue
        used += 1
        pad = ev.bbox.h * PAD_FRAC
        x0 = int(max(0, (ev.bbox.x - pad * h / w) * w))
        x1 = int(min(w, np.ceil((ev.bbox.x + ev.bbox.w + pad * h / w) * w)))
        y0 = int(max(0, (ev.bbox.y - pad) * h))
        y1 = int(min(h, np.ceil((ev.bbox.y + ev.bbox.h + pad) * h)))
        f0, f1 = max(0, int(ev.start * fps) - 1), min(n_frames, int(np.ceil(ev.end * fps)) + 1)
        masks[f0:f1, y0:y1, x0:x1] = True
    return masks, used


class MaskSource:
    """What to remove: which frames have something to remove, and the mask of one frame at a given size."""

    def active(self, n_frames: int) -> np.ndarray:
        raise NotImplementedError

    def frame(self, i: int, w: int, h: int) -> np.ndarray:
        raise NotImplementedError

    used: int = 0
    kind: str = ""


class OCRMasks(MaskSource):
    def __init__(self, ocr: OCRResult, fps: float) -> None:
        self.ocr, self.fps = ocr, fps
        self.used = sum(1 for e in ocr.events if e.kind == "caption")
        self.kind = "caption events"

    def active(self, n_frames: int) -> np.ndarray:
        return build_masks(self.ocr, n_frames, self.fps, 2, 2)[0].reshape(n_frames, -1).any(axis=1)

    def frame(self, i: int, w: int, h: int) -> np.ndarray:
        m = np.zeros((h, w), bool)
        for ev in self.ocr.events:
            if ev.kind != "caption":
                continue
            f0, f1 = max(0, int(ev.start * self.fps) - 1), int(np.ceil(ev.end * self.fps)) + 1
            if not f0 <= i < f1:
                continue
            pad = ev.bbox.h * PAD_FRAC
            m[int(max(0, (ev.bbox.y - pad) * h)):int(min(h, np.ceil((ev.bbox.y + ev.bbox.h + pad) * h))),
              int(max(0, (ev.bbox.x - pad * h / w) * w)):int(min(w, np.ceil((ev.bbox.x + ev.bbox.w + pad * h / w) * w)))] = True
        return m


class LayerMasks(MaskSource):
    """Rebuilt text layers (per-frame ink boxes, grown by outline / shadow / box and a safety margin) and
    overlay cut-outs (their alpha, grown a little)."""

    def __init__(self, texts: list[TextLayer], overlays: list[OverlayLayer], layers_dir: Path, fps: float,
                 W: int, H: int) -> None:
        import cv2

        self.fps, self.W, self.H = fps, W, H
        self.texts = texts
        self.used = len(texts) + len(overlays)
        self.kind = f"{len(texts)} text layers + {len(overlays)} overlays"
        self.boxes: dict[int, list[tuple[float, float, float, float]]] = {}
        for t in texts:
            grow = t.stroke_width + t.shadow_distance + t.shadow_blur + (t.background_padding if t.background else 0)
            grow = grow + max(4.0, 0.12 * t.size)
            frames = {int(f[0]): f[1:] for f in t.frames}
            f_a, f_b = int(np.floor(t.start * fps)), int(np.ceil(t.end * fps))
            known = sorted(frames)
            if not known:
                continue
            for f in range(max(0, f_a - 1), f_b + 1):  # frames the tracker missed take the nearest measured box
                k = min(known, key=lambda x: abs(x - f))
                x0, y0, x1, y1 = frames[k]
                self.boxes.setdefault(f, []).append((x0 * W - grow, y0 * H - grow, x1 * W + grow, y1 * H + grow))
        self.overlays = []
        for o in overlays:
            png = layers_dir / o.image if not Path(o.image).is_absolute() else Path(o.image)
            if not png.is_file():
                continue
            from PIL import Image

            a = np.asarray(Image.open(png).convert("RGBA"))[..., 3] > 16
            a = cv2.dilate(a.astype(np.uint8), np.ones((9, 9), np.uint8)).astype(bool)
            self.overlays.append((int(np.floor(o.start * fps)), int(np.ceil(o.end * fps)), a))

    def active(self, n_frames: int) -> np.ndarray:
        act = np.zeros(n_frames, bool)
        for f in self.boxes:
            if 0 <= f < n_frames:
                act[f] = True
        for a, b, _m in self.overlays:
            act[max(0, a):min(n_frames, b)] = True
        return act

    def frame(self, i: int, w: int, h: int) -> np.ndarray:
        import cv2

        sx, sy = w / self.W, h / self.H
        m = np.zeros((h, w), bool)
        for x0, y0, x1, y1 in self.boxes.get(i, []):
            m[max(0, int(y0 * sy)):min(h, int(np.ceil(y1 * sy))), max(0, int(x0 * sx)):min(w, int(np.ceil(x1 * sx)))] = True
        for a, b, om in self.overlays:
            if a <= i < b:
                m |= cv2.resize(om.astype(np.uint8), (w, h), interpolation=cv2.INTER_NEAREST).astype(bool)
        return m


SPAN_CONTEXT = 10  # unmasked frames on each side of a masked span, so ProPainter can borrow background
SPAN_MAX = 120     # frames per ProPainter run (bounds VRAM and RAM)


def mask_spans(active: np.ndarray, pad: int, max_len: int) -> list[tuple[int, int]]:
    """[start, end) frame ranges covering every active frame plus `pad` context, merged, split to <= max_len."""
    n = len(active)
    idx = np.flatnonzero(active)
    if not len(idx):
        return []
    spans: list[list[int]] = []
    for i in idx:
        a, b = max(0, i - pad), min(n, i + pad + 1)
        if spans and a <= spans[-1][1]:
            spans[-1][1] = max(spans[-1][1], b)
        else:
            spans.append([a, b])
    out: list[tuple[int, int]] = []
    for a, b in spans:
        k = int(np.ceil((b - a) / max_len))
        edges = np.linspace(a, b, k + 1).round().astype(int)
        out += [(int(edges[j]), int(edges[j + 1])) for j in range(k)]
    return out


def _run_propainter(fdir: Path, mdir: Path, odir: Path, fps: float) -> None:
    import os

    free_gpu_memory()
    cmd = [sys.executable, "inference_propainter.py", "-i", str(fdir), "-m", str(mdir), "-o", str(odir),
           "--fp16", "--subvideo_length", "40", "--neighbor_length", "8", "--ref_stride", "10",
           "--save_frames", "--save_fps", str(round(fps))]
    env = {**os.environ, "PYTORCH_CUDA_ALLOC_CONF": "expandable_segments:True"}
    proc = subprocess.run(cmd, cwd=propainter_dir(), capture_output=True, text=True, encoding="utf-8",
                          errors="replace", creationflags=_CREATE_NO_WINDOW, env=env)
    if proc.returncode != 0:
        tail = "\n".join((proc.stderr or proc.stdout).strip().splitlines()[-6:])
        oom = "out of memory" in tail.lower()
        raise StageFailed(f"ProPainter failed: {tail}",
                          "GPU ran out of memory; close other GPU apps (browsers, games) and retry." if oom else
                          "Check the ProPainter install (`reelforge models download --with-inpaint`).")


def inpaint_captions(video: Path, layout: OutputLayout, probe: ProbeResult, ocr: OCRResult,
                     progress: Progress = None) -> InpaintResult:
    return inpaint_video(video, layout, probe, OCRMasks(ocr, probe.fps), progress)


def inpaint_video(video: Path, layout: OutputLayout, probe: ProbeResult, masks: MaskSource,
                  progress: Progress = None) -> InpaintResult:
    import cv2
    from PIL import Image

    if not propainter_cached():
        report(progress, 0.02, "fetching ProPainter (first run)")
        fetch_propainter()
    work = layout.work / "inpaint"
    if work.exists():
        shutil.rmtree(work)
    ww, wh = _work_size(probe.width, probe.height)

    report(progress, 0.05, f"writing work frames {ww}x{wh}")
    alldir = work / "all"
    alldir.mkdir(parents=True)
    n = 0
    for i, fr in enumerate(iter_frames(video, ww, wh)):
        Image.fromarray(fr).save(alldir / f"{i:05d}.png", compress_level=1)
        n += 1
    active = masks.active(n)
    used = masks.used
    spans = mask_spans(active, pad=SPAN_CONTEXT, max_len=SPAN_MAX)
    # ProPainter sizes its RAFT batches by frame *width* assuming landscape video; portrait 540x960 frames would
    # batch 12 flow pairs (~6 GB). Rotating to landscape gives 4-pair batches; the model is orientation-agnostic.
    rotate = wh > ww
    out_paths: dict[int, Path] = {}
    total = sum(b - a for a, b in spans) or 1
    done = 0
    for k, (a, b) in enumerate(spans):
        sdir = work / f"span{k:03d}"
        fdir, mdir, odir = sdir / "frames", sdir / "masks", sdir / "out"
        fdir.mkdir(parents=True)
        mdir.mkdir()
        for j, i in enumerate(range(a, b)):
            fr = np.asarray(Image.open(alldir / f"{i:05d}.png"))
            m = (masks.frame(i, ww, wh) * 255).astype(np.uint8)
            if rotate:
                fr, m = np.rot90(fr, 1), np.rot90(m, 1)
            Image.fromarray(np.ascontiguousarray(fr)).save(fdir / f"{j:05d}.png", compress_level=1)
            Image.fromarray(np.ascontiguousarray(m)).save(mdir / f"{j:05d}.png")
        report(progress, 0.15 + 0.6 * done / total, f"ProPainter span {k + 1}/{len(spans)}: frames {a}-{b - 1}")
        _run_propainter(fdir, mdir, odir, probe.fps)
        frames_out = sorted((odir / fdir.name / "frames").glob("*.png"))
        if len(frames_out) != b - a:
            raise StageFailed(f"ProPainter wrote {len(frames_out)} frames for span {a}-{b - 1}, expected {b - a}.",
                              "See the log.")
        for j, fp in enumerate(frames_out):
            out_paths[a + j] = fp
        done += b - a

    report(progress, 0.75, "compositing at full resolution")
    W, H = probe.width, probe.height
    tmp_video = layout.work / "clean_noaudio.mp4"
    enc = subprocess.Popen([require("ffmpeg"), "-hide_banner", "-loglevel", "error", "-y", "-f", "rawvideo",
                            "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", f"{probe.fps_num}/{probe.fps_den}", "-i", "pipe:",
                            "-c:v", "libx264", "-crf", "15", "-preset", "medium", "-pix_fmt", "yuv420p", str(tmp_video)],
                           stdin=subprocess.PIPE, creationflags=_CREATE_NO_WINDOW)
    assert enc.stdin is not None
    for i, orig in enumerate(iter_frames(video, W, H)):
        if i >= n:
            break
        m = masks.frame(i, W, H) if active[i] else None
        if m is not None and m.any():
            if i not in out_paths:  # mask outside every span cannot happen (spans cover all masked frames)
                raise StageFailed(f"no inpainted frame for {i}", "This is a bug; please report it.")
            inp = np.asarray(Image.open(out_paths[i]).convert("RGB"))
            if rotate:
                inp = np.ascontiguousarray(np.rot90(inp, -1))
            inp = cv2.resize(inp, (W, H), interpolation=cv2.INTER_CUBIC)
            alpha = cv2.GaussianBlur(m.astype(np.float32), (0, 0), sigmaX=max(2.0, H / 400))[..., None]
            frame = (orig.astype(np.float32) * (1 - alpha) + inp.astype(np.float32) * alpha).astype(np.uint8)
        else:
            frame = orig
        enc.stdin.write(frame.tobytes())
        if i % 30 == 0:
            report(progress, 0.75 + 0.2 * i / n, f"frame {i}/{n}")
    enc.stdin.close()
    if enc.wait() != 0:
        raise StageFailed("Encoding clean.mp4 failed.", "See the log.")

    from . import ffmpeg as ff

    if probe.has_audio:
        ff.ffmpeg(["-i", str(tmp_video), "-i", str(video), "-map", "0:v", "-map", "1:a", "-c", "copy",
                   str(layout.clean)], what="mux clean.mp4")
        tmp_video.unlink(missing_ok=True)
    else:
        tmp_video.replace(layout.clean)
    shutil.rmtree(work, ignore_errors=True)
    report(progress, 1.0, "clean.mp4 written")
    return InpaintResult(engine=f"ProPainter@{COMMIT[:7]}", output=str(layout.clean), masked_events=used,
                         work_resolution=f"{ww}x{wh}",
                         notes=["ProPainter is licensed for non-commercial use only (S-Lab License 1.0).",
                                f"Removed: {masks.kind}.",
                                f"Inpainted at {ww}x{wh}, composited into the full-resolution frames only inside "
                                "the masks; fine texture inside those regions is softer than the original.",
                                "On static shots (no camera or subject motion) the hidden background is never "
                                "visible, so a faint smudge of the text can remain: check those shots by eye."])
