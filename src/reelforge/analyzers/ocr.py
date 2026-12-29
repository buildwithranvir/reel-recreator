"""On-screen text: OCR on sampled frames, tracked into timed text events.

Pipeline:
  1. Sample frames at `sample_fps` (fast 2, full 5) and OCR them (PaddleOCR, fallback EasyOCR).
  2. Track: a detection joins an open track when its box overlaps (IoU > 0.3) and its text is similar
     (ratio > 0.7). A track survives one missed sample. Each track is one text event.
  3. Edges are refined to frame accuracy: within the sample interval before the first/after the last hit,
     pick the frame where the pixels inside the box change most.
  4. Colour: inside the box, Otsu-split the luminance; the class that dominates the box border is background,
     the other is text; its median RGB is the dominant text colour.
  5. Font size ≈ box height / number of lines (in source pixels).
  6. Persistent text (handles, watermarks): on screen for ≥ 60% of the reel, or ≥ 35% and small and near an edge.
  7. Caption pass: word-by-word captions change faster than the sampling (a word can last 0.2 s). The band(s)
     where captions appear are read again at full resolution on every frame where the pixels
     there change (and at least every 3 frames), and tracked frame by frame. Where nothing is read, the part of
     the band where captions sit is read again at 2x (faint text, e.g. white on a bright sky). These events
     replace the sampled caption events in those bands, with frame-exact timing.
"""

from __future__ import annotations

import difflib
import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Optional

import numpy as np

from ..device import DeviceInfo, Mode, free_gpu_memory
from ..frames import iter_frames, load_frames, scaled_size
from ..models import BBox, OCRResult, ProbeResult, TextEvent
from ..paths import models_dir
from . import Progress, report

log = logging.getLogger(__name__)

MIN_CONF = 0.5
IOU_JOIN = 0.3
TEXT_JOIN = 0.7
LONG_TEXT_JOIN = 0.88
MAX_GAP_SAMPLES = 1


@dataclass
class Detection:
    box: BBox
    text: str
    conf: float
    lines: int = 1
    color: str = ""


OCRFn = Callable[[np.ndarray], list[Detection]]


# ----------------------------------------------------------------------------- engines

def _quad_to_bbox(quad, w: int, h: int) -> BBox:
    pts = np.asarray(quad, dtype=np.float32).reshape(-1, 2)
    x0, y0 = pts.min(axis=0)
    x1, y1 = pts.max(axis=0)
    return BBox(x=float(x0 / w), y=float(y0 / h), w=float((x1 - x0) / w), h=float((y1 - y0) / h))


def _disable_paddle_onednn() -> None:
    """Paddle 3.x enables oneDNN on CPU by default, and its fused_conv2d fails on PaddleOCR 2.x models
    ("OneDnnContext does not have the input Filter"). Turn it off on every predictor PaddleOCR creates."""
    from paddle import inference

    if getattr(inference.create_predictor, "_reelforge", False):
        return
    orig = inference.create_predictor

    def create_predictor(config):
        config.disable_mkldnn()
        return orig(config)

    create_predictor._reelforge = True  # type: ignore[attr-defined]
    inference.create_predictor = create_predictor


def paddle_engine(lang: str) -> OCRFn:
    import os

    import torch  # noqa: F401  (paddle's DLLs break torch's if paddle is imported first on Windows)

    os.environ.setdefault("FLAGS_use_mkldnn", "0")
    _disable_paddle_onednn()
    from paddleocr import PaddleOCR

    root = models_dir() / "paddleocr"
    plang = "devanagari" if lang == "hi" else "en"
    ocr = PaddleOCR(use_angle_cls=False, lang=plang, show_log=False, use_gpu=False,
                    det_model_dir=str(root / plang / "det"), rec_model_dir=str(root / plang / "rec"),
                    cls_model_dir=str(root / "cls"))

    def run(img: np.ndarray) -> list[Detection]:
        h, w = img.shape[:2]
        res = ocr.ocr(img[:, :, ::-1].copy(), cls=False)
        out = []
        for line in (res[0] if res and res[0] else []):
            quad, (text, conf) = line[0], line[1]
            out.append(Detection(_quad_to_bbox(quad, w, h), str(text), float(conf)))
        return out

    return run


def easyocr_engine(lang: str, dev: DeviceInfo) -> OCRFn:
    import easyocr

    langs = ["hi", "en"] if lang == "hi" else ["en"]
    reader = easyocr.Reader(langs, gpu=dev.kind == "cuda", model_storage_directory=str(models_dir() / "easyocr"),
                            verbose=False)

    def run(img: np.ndarray) -> list[Detection]:
        h, w = img.shape[:2]
        out = []
        for quad, text, conf in reader.readtext(img, paragraph=False):
            out.append(Detection(_quad_to_bbox(quad, w, h), str(text), float(conf)))
        return out

    return run


def make_engine(lang: str, dev: DeviceInfo, prefer: str = "paddle") -> tuple[OCRFn, str, list[str]]:
    notes: list[str] = []
    if prefer == "paddle":
        try:
            fn = paddle_engine(lang)
            fn(np.full((64, 256, 3), 255, np.uint8))  # warm-up; surfaces runtime errors now
            return fn, f"PaddleOCR ({'devanagari' if lang == 'hi' else 'en'}, CPU)", notes
        except Exception as exc:
            log.warning("PaddleOCR unavailable (%s); falling back to EasyOCR", exc)
            notes.append(f"PaddleOCR failed to start ({type(exc).__name__}: {str(exc)[:160]}); used EasyOCR.")
    fn = easyocr_engine(lang, dev)
    return fn, f"EasyOCR ({'hi+en' if lang == 'hi' else 'en'}, {'GPU' if dev.kind == 'cuda' else 'CPU'})", notes


# ----------------------------------------------------------------------------- tracking

@dataclass
class _Track:
    first: int  # sample index
    last: int
    dets: list[tuple[int, Detection]] = field(default_factory=list)

    @property
    def box(self) -> BBox:
        return self.dets[-1][1].box

    @property
    def text(self) -> str:
        return self.dets[-1][1].text


def _norm(t: str) -> str:
    return " ".join(t.casefold().split())


def _key(t: str) -> str:
    """Comparison key that ignores whitespace: OCR engines drop or insert spaces between samples."""
    return "".join(t.casefold().split())


def _similar(a: str, b: str) -> float:
    return difflib.SequenceMatcher(None, _key(a), _key(b)).ratio()


def _merge_words(dets: list[Detection]) -> list[Detection]:
    """Join boxes on the same text row (PaddleOCR sometimes returns one box per word for widely spaced words)."""
    dets = sorted(dets, key=lambda d: (d.box.x, d.box.y))
    rows: list[list[Detection]] = []
    for d in dets:
        for row in rows:
            g = row[-1].box
            v_overlap = min(g.y + g.h, d.box.y + d.box.h) - max(g.y, d.box.y)
            h_gap = d.box.x - (g.x + g.w)
            if (v_overlap > 0.6 * min(g.h, d.box.h) and abs(d.box.h - g.h) < 0.4 * max(d.box.h, g.h)
                    and -0.2 * g.h < h_gap < 1.5 * max(g.h, d.box.h)):
                row.append(d)
                break
        else:
            rows.append([d])
    out = []
    for row in rows:
        if len(row) == 1:
            out.append(row[0])
            continue
        x0 = min(d.box.x for d in row); y0 = min(d.box.y for d in row)
        x1 = max(d.box.x + d.box.w for d in row); y1 = max(d.box.y + d.box.h for d in row)
        out.append(Detection(BBox(x=x0, y=y0, w=x1 - x0, h=y1 - y0), " ".join(d.text for d in row),
                             float(np.mean([d.conf for d in row]))))
    return out


def _merge_lines(dets: list[Detection]) -> list[Detection]:
    """Merge vertically stacked lines of one caption block into a single detection (reading order)."""
    dets = sorted(dets, key=lambda d: (d.box.y, d.box.x))
    merged: list[list[Detection]] = []
    for d in dets:
        placed = False
        for group in merged:
            g = group[-1].box
            same_col = min(g.x + g.w, d.box.x + d.box.w) - max(g.x, d.box.x) > 0.3 * min(g.w, d.box.w)
            gap = d.box.y - (g.y + g.h)
            if same_col and -0.5 * g.h < gap < 0.8 * g.h and abs(d.box.h - g.h) < 0.5 * max(d.box.h, g.h):
                group.append(d)
                placed = True
                break
        if not placed:
            merged.append([d])
    out = []
    for group in merged:
        x0 = min(d.box.x for d in group)
        y0 = min(d.box.y for d in group)
        x1 = max(d.box.x + d.box.w for d in group)
        y1 = max(d.box.y + d.box.h for d in group)
        text = "\n".join(d.text for d in sorted(group, key=lambda d: (d.box.y, d.box.x)))
        conf = float(np.mean([d.conf for d in group]))
        out.append(Detection(BBox(x=x0, y=y0, w=x1 - x0, h=y1 - y0), text, conf, lines=len(group)))
    return out


def track_detections(per_sample: list[list[Detection]]) -> list[_Track]:
    open_tracks: list[_Track] = []
    closed: list[_Track] = []
    for si, dets in enumerate(per_sample):
        used: set[int] = set()
        for d in dets:
            best, best_score = None, 0.0
            for ti, t in enumerate(open_tracks):
                if ti in used:
                    continue
                iou = d.box.iou(t.box)
                sim = _similar(d.text, t.text)
                long = min(len(_key(d.text)), len(_key(t.text))) > 12  # "but / cause you gotta survive" are two lines
                if iou > IOU_JOIN and sim > (LONG_TEXT_JOIN if long else TEXT_JOIN) and iou + sim > best_score:
                    best, best_score = ti, iou + sim
            if best is None:
                open_tracks.append(_Track(first=si, last=si, dets=[(si, d)]))
                used.add(len(open_tracks) - 1)
            else:
                t = open_tracks[best]
                t.last = si
                t.dets.append((si, d))
                used.add(best)
        still = []
        for t in open_tracks:
            (still if si - t.last <= MAX_GAP_SAMPLES else closed).append(t)
        open_tracks = still
    return closed + open_tracks


# ----------------------------------------------------------------------------- measurements

def dominant_text_color(img: np.ndarray, box: BBox) -> str:
    h, w = img.shape[:2]
    x0, y0 = int(box.x * w), int(box.y * h)
    x1, y1 = int(np.ceil((box.x + box.w) * w)), int(np.ceil((box.y + box.h) * h))
    crop = img[max(0, y0):min(h, y1), max(0, x0):min(w, x1)]
    if crop.size == 0 or min(crop.shape[:2]) < 3:
        return "#FFFFFF"
    import cv2

    gray = cv2.cvtColor(crop, cv2.COLOR_RGB2GRAY)
    _t, mask = cv2.threshold(gray, 0, 1, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    border = np.concatenate([mask[0, :], mask[-1, :], mask[:, 0], mask[:, -1]])
    bg_class = 1 if border.mean() >= 0.5 else 0
    text_px = crop[mask != bg_class]
    if len(text_px) < 5:
        text_px = crop.reshape(-1, 3)
    r, g, b = np.median(text_px, axis=0).astype(int)
    return f"#{r:02X}{g:02X}{b:02X}"


def usual_color(colors: list[str]) -> str:
    """The colour a text has in most of the frames. Shades of one colour count together. Letters with a black edge are sometimes read as
    black, so black only wins when hardly anything else was read."""
    rgb = {c: np.array([int(c[i:i + 2], 16) for i in (1, 3, 5)]) for c in colors}
    groups: list[list[str]] = []
    for c in colors:
        near = next((g for g in groups if np.abs(rgb[g[0]] - rgb[c]).max() <= 40), None)
        if near is None:
            groups.append([c])
        else:
            near.append(c)
    groups.sort(key=len, reverse=True)
    best = groups[0]
    if rgb[best[0]].max() < 60:
        best = next((g for g in groups[1:] if rgb[g[0]].max() > 150 and len(g) >= len(colors) / 3), best)
    mid = np.median([rgb[c] for c in best], axis=0)
    return max(dict.fromkeys(best), key=lambda c: (best.count(c), -float(np.abs(rgb[c] - mid).sum())))


def _refine_edge(small: np.ndarray, box: BBox, lo: int, hi: int) -> int:
    """Return the frame in (lo, hi] with the largest pixel change inside `box` (first frame of the new state)."""
    n = len(small)
    lo, hi = max(0, lo), min(n - 1, hi)
    if hi <= lo:
        return hi
    hh, ww = small.shape[1:3]
    x0, y0 = int(box.x * ww), int(box.y * hh)
    x1, y1 = max(x0 + 1, int(np.ceil((box.x + box.w) * ww))), max(y0 + 1, int(np.ceil((box.y + box.h) * hh)))
    seg = small[lo:hi + 1, y0:y1, x0:x1].astype(np.int16)
    if seg.shape[0] < 2:
        return hi
    d = np.abs(np.diff(seg, axis=0)).mean(axis=tuple(range(1, seg.ndim)))
    return lo + 1 + int(np.argmax(d))


def _classify(start: float, end: float, box: BBox, duration: float) -> str:
    frac = (end - start) / duration if duration > 0 else 0
    near_edge = box.y < 0.12 or box.y + box.h > 0.88 or box.x < 0.05 or box.x + box.w > 0.95
    small = box.h < 0.05
    if frac >= 0.6 or (frac >= 0.35 and small and near_edge):
        return "persistent"
    return "caption"


# ----------------------------------------------------------------------------- main

def _inside(a: BBox, b: BBox) -> float:
    """Fraction of a's area inside b."""
    iw = max(0.0, min(a.x + a.w, b.x + b.w) - max(a.x, b.x))
    ih = max(0.0, min(a.y + a.h, b.y + b.h) - max(a.y, b.y))
    return iw * ih / max(a.w * a.h, 1e-9)


def _drop_fragments(events: list[TextEvent]) -> list[TextEvent]:
    """Remove one- or two-sample misreads (split words, partial lines) that lie inside a stronger event's box and
    time span; they are the same text read badly in a single frame, not separate overlays."""
    keep = []
    for e in events:
        host = next((f for f in events if f is not e and f.samples >= 3 * e.samples and e.samples <= 2
                     and f.start <= e.start + 0.05 and e.end <= f.end + 0.05 and _inside(e.bbox, f.bbox) > 0.6), None)
        if host is None:
            keep.append(e)
        else:
            log.debug("dropping OCR fragment %r inside %r", e.text, host.text)
    return keep


def _events_from_tracks(tracks: list[_Track], step: float, small: np.ndarray, probe: ProbeResult, fps: float,
                        prefix: str = "ocr") -> list[TextEvent]:
    """One text event per track: voted text, frame-refined start/end, colour, size, kind."""
    n_frames = len(small)
    events: list[TextEvent] = []
    for k, t in enumerate(sorted(tracks, key=lambda t: t.first)):
        if len(t.dets) < 1:
            continue
        _best_si, best = max(t.dets, key=lambda sd: sd[1].conf)
        votes: dict[str, float] = {}
        for _si, d in t.dets:  # vote on the space-insensitive reading, weighted by confidence
            votes[_key(d.text)] = votes.get(_key(d.text), 0.0) + d.conf
        win = max(votes, key=votes.__getitem__)
        spellings = [d.text for _si, d in t.dets if _key(d.text) == win]
        text = max(set(spellings), key=lambda s: (len(s.split()), spellings.count(s)))  # keep word spaces
        # the box of that reading: a line revealed word by word is narrower in its first readings
        best = max((d for _si, d in t.dets if _key(d.text) == win), key=lambda d: d.conf)
        box = best.box
        f_first = int(round(t.first * step))
        f_last = int(round(t.last * step))
        start_f = _refine_edge(small, box, f_first - int(np.ceil(step)), f_first)
        end_f = _refine_edge(small, box, f_last, min(n_frames - 1, f_last + int(np.ceil(step))))
        start, end = start_f / fps, max(start_f + 1, end_f) / fps
        colors = [d.color for _si, d in t.dets if d.color]
        color = usual_color(colors) if colors else (best.color or "#FFFFFF")
        lines = best.lines
        font_px = box.h * probe.height / max(lines, 1)
        kind = _classify(start, end, box, probe.duration)
        conf = float(np.mean([d.conf for _si, d in t.dets])) * min(1.0, 0.6 + 0.2 * len(t.dets))
        events.append(TextEvent(id=f"{prefix}{k:03d}", text=text, start=round(start, 3), end=round(end, 3), bbox=box,
                                color=color, font_px=round(font_px, 1), lines=lines, kind=kind,  # type: ignore
                                confidence=round(min(conf, 1.0), 3), samples=len(t.dets)))
    return events


def _merge_runs(events: list[TextEvent], fps: float) -> list[TextEvent]:
    """Join back-to-back events at the same place whose texts are one word read differently while it animates
    (a pop / scale makes the OCR read "ome" between two "become")."""
    evs = sorted(events, key=lambda e: e.start)
    out: list[TextEvent] = []
    for e in evs:
        host = None
        for o in reversed(out[-4:]):
            if e.start - o.end > 1.5 / fps or e.bbox.iou(o.bbox) < 0.2 and _inside(e.bbox, o.bbox) < 0.6:
                continue
            a, b = _key(o.text), _key(e.text)
            if a == b or a in b or b in a or difflib.SequenceMatcher(None, a, b).ratio() >= (
                    0.75 if max(len(a), len(b)) <= 12 else 0.9):  # two lines of a song may differ by one word
                host = o
                break
        if host is None:
            out.append(e)
            continue
        best = host if (host.confidence * host.samples >= e.confidence * e.samples
                        and len(_key(host.text)) >= len(_key(e.text))) else e
        out[out.index(host)] = best.model_copy(update={
            "start": min(host.start, e.start), "end": max(host.end, e.end), "samples": host.samples + e.samples,
            "confidence": max(host.confidence, e.confidence)})
    return out


ZOOM_MIN_CONF = 0.8  # a zoomed re-read of a band where nothing was found must be sure


def _caption_bands(events: list[TextEvent]) -> list[tuple[float, float]]:
    """Vertical bands (y0, y1 as fractions of the height) where captions appear, padded by a line height."""
    bands: list[list[float]] = []
    for e in sorted((e for e in events if e.kind == "caption"), key=lambda e: e.bbox.y):
        lh = e.bbox.h / max(e.lines, 1)
        y0, y1 = max(0.0, e.bbox.y - 1.2 * lh), min(1.0, e.bbox.y + e.bbox.h + 1.2 * lh)
        if bands and y0 <= bands[-1][1]:
            bands[-1][1] = max(bands[-1][1], y1)
        else:
            bands.append([y0, y1])
    return [(a, b) for a, b in bands]


def caption_pass(video: Path, probe: ProbeResult, events: list[TextEvent], engine: OCRFn,
                 progress: Progress = None, max_gap: int = 3) -> tuple[list[TextEvent], dict]:
    """Re-read the caption bands at every change (see module docstring, step 7)."""
    import cv2

    bands = _caption_bands(events)
    if not bands:
        return events, {"bands": 0, "reads": 0}
    W, H, fps = probe.width, probe.height, probe.fps
    pix = [(int(a * H), int(np.ceil(b * H))) for a, b in bands]
    # where in each band the captions sit (x range, frame pixels): faint words are re-read there zoomed
    xr = []
    for a, b in bands:
        xs = [(e.bbox.x, e.bbox.x + e.bbox.w) for e in events
              if e.kind == "caption" and a - 0.01 <= e.bbox.y and e.bbox.y + e.bbox.h <= b + 0.01]
        x0 = max(0.0, min(x for x, _ in xs) - 0.08) if xs else 0.0
        x1 = min(1.0, max(x for _, x in xs) + 0.08) if xs else 1.0
        xr.append((int(x0 * W), int(np.ceil(x1 * W))))
    per_frame: list[list[Detection]] = []
    last_sig: list[Optional[np.ndarray]] = [None] * len(bands)
    last_dets: list[list[Detection]] = [[] for _ in bands]
    last_read = [-10 ** 9] * len(bands)
    reads = zoomed = 0
    n_est = max(1, probe.frame_count)
    for fi, img in enumerate(iter_frames(Path(video), W, H)):
        dets_f: list[Detection] = []
        for bi, (y0, y1) in enumerate(pix):
            band = img[y0:y1]
            small_b = cv2.resize(band, (max(8, band.shape[1] // 4), max(4, band.shape[0] // 4)),
                                 interpolation=cv2.INTER_AREA).astype(np.float32)
            # read again on any visible change where the captions sit: words last as little as 3 frames, and text
            # blended with the picture has no colour of its own to watch
            cx0, cx1 = xr[bi]
            sig = small_b[:, cx0 // 4:max(cx0 // 4 + 2, cx1 // 4)]
            prev = last_sig[bi]
            changed = prev is None or float(np.abs(sig - prev).mean()) > 0.8
            if changed or fi - last_read[bi] >= max_gap:
                found = [d_ for d_ in engine(band) if d_.conf >= MIN_CONF and d_.text.strip()]
                reads += 1
                bh = (y1 - y0) / H
                for d_ in found:  # band coordinates -> frame fractions
                    d_.box = BBox(x=d_.box.x, y=y0 / H + d_.box.y * bh, w=d_.box.w, h=d_.box.h * bh)
                if not found:  # faint text (white on a bright sky) is missed at this scale: zoom in on the captions
                    cx0, cx1 = xr[bi]
                    sub = band[:, cx0:cx1]
                    if sub.size:
                        z = cv2.resize(sub, None, fx=2, fy=2, interpolation=cv2.INTER_CUBIC)
                        found = [d_ for d_ in engine(z) if d_.conf >= ZOOM_MIN_CONF and d_.text.strip()]
                        zoomed += 1
                        cw = (cx1 - cx0) / W
                        for d_ in found:
                            d_.box = BBox(x=cx0 / W + d_.box.x * cw, y=y0 / H + d_.box.y * bh, w=d_.box.w * cw,
                                          h=d_.box.h * bh)
                merged = _merge_words(found)  # line by line: a block often builds up one line at a time
                for d_ in merged:
                    d_.color = dominant_text_color(img, d_.box)
                last_dets[bi], last_sig[bi], last_read[bi] = merged, sig, fi
            dets_f.extend(last_dets[bi])
        per_frame.append(dets_f)
        if fi % 10 == 0:
            report(progress, 0.85 + 0.1 * min(1.0, fi / n_est), f"caption pass: frame {fi}/{n_est}" + (
                f", reading \"{dets_f[0].text[:40]}\"" if dets_f else ""))
    tracks = track_detections(per_frame)
    sw, sh = scaled_size(W, H, 240)
    small = load_frames(Path(video), sw, sh, gray=True)
    dense = _events_from_tracks(tracks, 1.0, small, probe, fps, prefix="cap")
    in_band = lambda e: any(a - 0.01 <= e.bbox.y and e.bbox.y + e.bbox.h <= b + 0.01 for a, b in bands)  # noqa: E731
    dense = _merge_runs([e for e in dense if e.kind == "caption" and in_band(e)], fps)
    keep = [e for e in events if not (e.kind == "caption" and in_band(e))]
    out = keep + dense
    return out, {"bands": len(bands), "reads": reads, "zoomed": zoomed, "frames": len(per_frame), "dense": len(dense),
                 "replaced": len(events) - len(keep)}


def detect_text(video: Path, probe: ProbeResult, dev: DeviceInfo, mode: Mode, language: str = "en",
                progress: Progress = None, engine: Optional[OCRFn] = None, engine_name: str = "",
                caption_pass_on: bool = True, transcript=None) -> OCRResult:
    sample_fps = 2.0 if mode == "fast" else 5.0
    fps = probe.fps
    notes: list[str] = []
    if engine is None:
        report(progress, 0.02, "loading OCR engine")
        engine, engine_name, notes = make_engine(language, dev)

    ow, oh = scaled_size(probe.width, probe.height, 1280 if mode == "full" else 960)
    report(progress, 0.05, f"{engine_name}: OCR at {sample_fps:g} fps")
    per_sample: list[list[Detection]] = []
    est = max(1, int(probe.duration * sample_fps))
    for i, img in enumerate(iter_frames(Path(video), ow, oh, fps=f"{sample_fps:g}")):
        dets = [d for d in engine(img) if d.conf >= MIN_CONF and d.text.strip()]
        merged = _merge_lines(_merge_words(dets))
        for d in merged:
            d.color = dominant_text_color(img, d.box)
        per_sample.append(merged)
        report(progress, 0.05 + 0.75 * min(1.0, (i + 1) / est), f"sample {i + 1}/{est}")

    free_gpu_memory()
    tracks = track_detections(per_sample)

    report(progress, 0.85, "refining text timing")
    sw, sh = scaled_size(probe.width, probe.height, 240)
    small = load_frames(Path(video), sw, sh, gray=True)
    n_frames = len(small)
    step = fps / sample_fps  # source frames per sample

    events = _events_from_tracks(tracks, step, small, probe, fps)
    events = _drop_fragments(events)
    from . import captions as cap

    scene: list[TextEvent] = []
    if transcript is not None:  # scene text (signs, screens) must not widen the caption bands
        for k, e in enumerate(events):
            e.id = f"s{k:04d}"
        events, scene, _anchors = cap.sort_events(events, cap._words(transcript))
    if caption_pass_on and any(e.kind == "caption" for e in events):
        report(progress, 0.85, "caption pass: reading every caption change")
        events, st = caption_pass(Path(video), probe, events, engine, progress)
        events = _drop_fragments(events)
        if st.get("bands"):
            notes.append(f"Caption pass: {st['bands']} caption band(s) re-read {st['reads']} times over {st['frames']} "
                         f"frames (every change; {st['zoomed']} zoomed re-reads where faint text was missed); "
                         f"{st['dense']} caption events replace {st['replaced']} sampled ones.")
    if transcript is not None and events:
        for k, e in enumerate(events):
            e.id = f"r{k:04d}"
        report(progress, 0.96, "sorting captions from scene text")
        events, sc2, note = cap.refine(events, transcript, Path(video), probe, engine)
        scene += sc2
        notes.append(note)
    for k, e in enumerate(sorted(events, key=lambda e: (e.start, e.bbox.y))):
        e.id = f"ocr{k:03d}"
    events.sort(key=lambda e: (e.start, e.bbox.y))
    notes.append(f"Sampled at {sample_fps:g} fps; edges refined to the frame by pixel change inside each box. "
                 "Font size is the measured line height, not a font point size.")
    report(progress, 1.0, f"{len(events)} text events")
    return OCRResult(engine=engine_name, sample_fps=sample_fps, events=events, scene=scene, notes=notes)
