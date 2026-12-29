"""CapCut desktop draft: the same edit as the Premiere / FilmCraft exports, as a CapCut project folder.

A CapCut draft is a folder holding draft_content.json (materials, tracks, segments, keyframes) and
draft_meta_info.json. CapCut lists the folders under its drafts root that root_meta_info.json registers.
pyCapCut builds the content; this module adds what it lacks (local font files, hidden reference
segments, track names, the 9.x meta files) and installs the folder where CapCut finds it.

Layout (bottom to top):
  * V1 Shots: the source cut at every detected edit, with cross dissolve / dip transitions.
  * Reference: the original reel, hidden (toggle it on to compare).
  * Inset video (masked): the source again under a rectangle / ellipse mask for each picture-in-picture.
  * Overlay: each sticker / logo cut-out as a full-canvas PNG.
  * Text: every rebuilt text layer with its matched font file, colour, outline, shadow, background,
    alignment, letter / line spacing, and position / scale / rotation / opacity keyframes.
  * Audio: music and vocal stems and the original mix (a disabled reference is kept at volume 0).

CapCut's text units are calibrated against its own renderer (see CAL_* below).
"""

from __future__ import annotations

import hashlib
import json
import logging
import math
import os
import shutil
import time
import uuid
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Optional

from ..models import TextLayer
from ..timeline.model import Clip, Timeline

log = logging.getLogger(__name__)

# ---- CapCut text units, measured in CapCut 9.9 with test cards on 1280x720 and 1080x1920 canvases (Inter Tight Bold):
#   size            LH in pixels = size * CAL_SIZE * canvas WIDTH, where LH is the font's OS/2 typographic line height
#                   (sTypoAscender - sTypoDescender, no gap): checked on 11 fonts, within 2%. So the em differs per font.
#   everything else is in units of LH too:
#   letter_spacing, line_spacing   1.0 = 1 LH; line_spacing 0 = the font's own pitch
#   stroke width    1.0 = 1 LH of outline outside the glyph (CapCut caps it near 0.175)
#   shadow distance 100 = 1 LH; angle -45 = down-right, -90 = down
#   background      the box reaches 0.2 LH + 0.97 LH * background_width / _height beyond the line box
#   opacity         material global_alpha; keyframes KFTypeGlobalAlpha (KFTypeAlpha and clip.alpha do nothing on text)
# The text box (typographic ascender..descender) is centred on the clip transform.
CAL_SIZE = 0.00581
CAL_BOX_BASE, CAL_BOX_UNIT = 0.2, 0.97
CAL_STROKE_MAX = 0.175

TRANSITIONS = {"cross_dissolve": "叠化", "dip_black": "闪黑", "dip_white": "闪白"}
FIT_FONT_SIZE = (1.0, 300.0)  # CapCut's size range


@lru_cache(maxsize=256)
def typo_metrics(path: str) -> tuple[float, float]:
    """(ascender, descender) of a font as CapCut uses them, in em, both positive."""
    try:
        from fontTools.ttLib import TTFont

        f = TTFont(path, lazy=True, fontNumber=0)
        u, o = f["head"].unitsPerEm, f["OS/2"]
        if o.sTypoAscender - o.sTypoDescender > 0:
            return o.sTypoAscender / u, -o.sTypoDescender / u
        return f["hhea"].ascent / u, -f["hhea"].descent / u
    except Exception as exc:
        log.warning("font metrics of %s: %s", path, exc)
        return 0.95, 0.25


def px_per_size(canvas_w: int, font_path: str) -> float:
    """Canvas pixels of em per CapCut size unit, for this font."""
    asc, desc = typo_metrics(font_path)
    return CAL_SIZE * canvas_w / (asc + desc)


@dataclass
class CapCutResult:
    draft: Path
    name: str
    v1_clips: int = 0
    transitions: int = 0
    text_layers: int = 0
    overlays: int = 0
    insets: int = 0
    audio_tracks: int = 0
    keyframes: int = 0
    fonts: dict[str, str] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)
    installed: Optional[Path] = None


# ----------------------------------------------------------------------------- CapCut install

def capcut_drafts_root() -> Optional[Path]:
    """CapCut desktop's drafts folder (Windows / macOS), or None when CapCut isn't installed."""
    cands = []
    if os.name == "nt":
        la = os.environ.get("LOCALAPPDATA")
        if la:
            cands.append(Path(la) / "CapCut" / "User Data" / "Projects" / "com.lveditor.draft")
    else:
        cands.append(Path.home() / "Movies" / "CapCut" / "User Data" / "Projects" / "com.lveditor.draft")
    for c in cands:
        if c.is_dir():
            return c
    return None


def capcut_running() -> bool:
    import subprocess

    try:
        if os.name == "nt":
            r = subprocess.run(["tasklist", "/FI", "IMAGENAME eq CapCut.exe", "/NH"], capture_output=True, text=True,
                               timeout=10)
            return "capcut.exe" in r.stdout.lower()
        r = subprocess.run(["pgrep", "-x", "CapCut"], capture_output=True, timeout=10)
        return r.returncode == 0
    except Exception:
        return False


MARKER = "reelforge.json"  # hash of the draft as we wrote it: a draft that still matches was never edited


def _digest(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def _untouched(dest: Path) -> bool:
    """True only when dest is a draft of ours that CapCut has not saved since."""
    try:
        want = json.loads((dest / MARKER).read_text(encoding="utf-8"))["sha256"]
        return want == _digest(dest / "draft_content.json")
    except (OSError, ValueError, KeyError):
        return False


def install_capcut_draft(draft: Path, root: Optional[Path] = None) -> Path:
    """Copy a draft folder into CapCut's drafts root and register it in root_meta_info.json. An earlier copy is
    replaced only if it was never opened and saved in CapCut; otherwise the new one gets a numbered name, so edits
    are never lost."""
    root = root or capcut_drafts_root()
    if root is None:
        raise FileNotFoundError("CapCut drafts folder not found (is CapCut desktop installed and opened once?)")
    dest, n = root / draft.name, 2
    while dest.exists() and not _untouched(dest):
        dest = root / f"{draft.name} ({n})"
        n += 1
    if dest.exists():
        shutil.rmtree(dest)
    shutil.copytree(draft, dest)
    (dest / MARKER).write_text(json.dumps({"sha256": _digest(dest / "draft_content.json")}), encoding="utf-8")
    meta_p = dest / "draft_meta_info.json"
    meta = json.loads(meta_p.read_text(encoding="utf-8"))
    fold = dest.as_posix()
    meta.update({"draft_fold_path": fold, "draft_root_path": str(root), "draft_name": dest.name,
                 "draft_id": str(uuid.uuid4()).upper()})
    meta_p.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    _register(root, dest, meta)
    if capcut_running():
        log.warning("CapCut is open: restart it to see the new draft %s", draft.name)
    return dest


def forget(root: Path, gone: list[Path]) -> None:
    """Takes projects that were deleted out of CapCut's list. CapCut must be closed: it writes the list again when it ends."""
    p = root / "root_meta_info.json"
    if not p.is_file():
        return
    data = json.loads(p.read_text(encoding="utf-8"))
    names = {os.path.normcase(os.path.abspath(g)) for g in gone}
    store = [d for d in data.get("all_draft_store", []) if os.path.normcase(os.path.abspath(d.get("draft_fold_path") or ".")) not in names]
    if len(store) == len(data.get("all_draft_store", [])):
        return
    shutil.copy2(p, p.with_name("root_meta_info.reelforge-backup.json"))
    data["all_draft_store"], data["draft_ids"] = store, len(store)
    half = p.with_suffix(".part")
    half.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    half.replace(p)


def _register(root: Path, dest: Path, meta: dict) -> None:
    p = root / "root_meta_info.json"
    data = json.loads(p.read_text(encoding="utf-8")) if p.is_file() else {}  # unreadable: raise, never overwrite it
    if p.is_file():
        shutil.copy2(p, p.with_name("root_meta_info.reelforge-backup.json"))
    data.setdefault("root_path", root.as_posix())
    store = [d for d in data.get("all_draft_store", []) if d.get("draft_fold_path") != dest.as_posix()
             and d.get("draft_id") != meta["draft_id"]]
    fold = dest.as_posix()
    store.insert(0, {
        "cloud_draft_cover": False, "cloud_draft_sync": False, "draft_cloud_last_action_download": False,
        "draft_cloud_purchase_info": "", "draft_cloud_template_id": "", "draft_cloud_tutorial_info": "",
        "draft_cloud_videocut_purchase_info": "", "draft_cover": fold + "\\draft_cover.jpg",
        "draft_fold_path": fold, "draft_id": meta["draft_id"], "draft_is_ai_shorts": False,
        "draft_is_cloud_temp_draft": False, "draft_is_infinite_canvas_draft": False, "draft_is_invisible": False,
        "draft_is_pippit_draft": False, "draft_is_web_article_video": False,
        "draft_json_file": fold + "\\draft_content.json", "draft_name": meta["draft_name"], "draft_new_version": "",
        "draft_root_path": str(root), "draft_timeline_materials_size": 0, "draft_type": "",
        "draft_web_article_video_enter_from": "", "pippit_avatar_url": "", "pippit_extra_info": "", "pippit_id": "",
        "pippit_user_name": "", "streaming_edit_draft_ready": True, "tm_draft_cloud_completed": "",
        "tm_draft_cloud_entry_id": -1, "tm_draft_cloud_modified": 0, "tm_draft_cloud_parent_entry_id": -1,
        "tm_draft_cloud_space_id": -1, "tm_draft_cloud_user_id": -1, "tm_draft_create": meta["tm_draft_create"],
        "tm_draft_modified": meta["tm_draft_modified"], "tm_draft_removed": 0, "tm_duration": meta["tm_duration"]})
    data["all_draft_store"] = store
    data["draft_ids"] = len(store)
    p.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")


# ----------------------------------------------------------------------------- geometry helpers

def _hex_rgb(h: str) -> tuple[float, float, float]:
    h = h.lstrip("#")
    return tuple(int(h[i:i + 2], 16) / 255.0 for i in (0, 2, 4))  # type: ignore[return-value]


def _us(seconds: float) -> int:
    return int(round(seconds * 1_000_000))


def _font_box(t: TextLayer) -> tuple[float, float, float, float]:
    """(dx, dy, width, height): the CapCut text box centre relative to the layer's alignment point (first baseline),
    and the box size, in sequence pixels at the rest size."""
    lines = (t.text.upper() if t.caps else t.text).split("\n")
    asc, desc = (v * t.size for v in typo_metrics(t.font.path))
    pitch = asc + desc
    gap = t.line_gap if (len(lines) > 1 and t.line_gap > 0) else pitch
    width = 0.0
    try:
        from PIL import ImageFont

        f = ImageFont.truetype(t.font.path, max(1, int(round(t.size))))
        for ln in lines:
            adv = f.getlength(ln) + t.tracking / 1000.0 * t.size * max(0, len(ln) - 1)
            width = max(width, adv)
    except Exception:
        width = max(len(ln) for ln in lines) * 0.55 * t.size
    top, bottom = -asc, (len(lines) - 1) * gap + desc
    dy = (top + bottom) / 2
    dx = {"left": width / 2, "right": -width / 2}.get(t.align, 0.0)
    return dx, dy, width, bottom - top


def _to_capcut_xy(x: float, y: float, W: int, H: int) -> tuple[float, float]:
    """Canvas pixels (top-left origin) -> CapCut transform (half-canvas units from centre, y up)."""
    return (x - W / 2) / (W / 2), -(y - H / 2) / (H / 2)


# ----------------------------------------------------------------------------- the writer

def reel_number(name: str) -> int:
    """This reel's serial number: the same every time, the next free one for a new reel."""
    from ..paths import models_dir

    p = models_dir().parent / "reel_numbers.json"
    nums: dict[str, int] = json.loads(p.read_text(encoding="utf-8")) if p.is_file() else {}
    if name not in nums:
        nums[name] = max(nums.values(), default=0) + 1
        p.write_text(json.dumps(nums, indent=1), encoding="utf-8")
    return nums[name]


def _draft_name(tl: Timeline) -> str:
    """"Reel 7". Drafts that are not going into CapCut (tests) keep the reel's own name."""
    keep = "".join(c if c.isalnum() or c in "-_ " else "_" for c in tl.name).strip() or "ReelForge"
    if os.environ.get("REELFORGE_CAPCUT_INSTALL", "1") != "0":
        try:
            return f"Reel {reel_number(keep)}"
        except (OSError, ValueError, TypeError) as exc:
            log.warning("reel number: %s", exc)
    return (keep if keep.lower().startswith("reelforge") else f"ReelForge {keep}")[:60]


def write_capcut_draft(tl: Timeline, exports: Path, name: Optional[str] = None) -> CapCutResult:
    """Write exports/capcut/<name>/ (draft_content.json + draft_meta_info.json). Media are referenced by absolute
    path, so the folder works where it is (Import > Draft) or installed with install_capcut_draft()."""
    import pycapcut as cc
    from pycapcut import (AudioMaterial, AudioSegment, ClipSettings, KeyframeProperty, TextSegment, TextStyle,
                          TrackType, TransitionType, VideoMaterial, VideoSegment)
    from pycapcut.metadata import MaskType
    from pycapcut.time_util import Timerange

    name = name or _draft_name(tl)
    out = exports / "capcut" / name
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    res = CapCutResult(draft=out, name=name)

    fps = tl.rate.fps
    W, H = tl.width, tl.height
    script = cc.ScriptFile(W, H, fps=int(round(fps)))

    def fr(frames: int) -> int:  # timeline frames -> microseconds
        return _us(frames / fps)

    materials: dict[str, object] = {}

    def video_mat(media_id: str):
        if media_id not in materials:
            m = tl.media_by_id(media_id)
            materials[media_id] = VideoMaterial(str(Path(m.path).resolve()), material_name=m.name)
            script.add_material(materials[media_id])  # type: ignore[arg-type]
        return materials[media_id]

    hidden: set[str] = set()  # segment ids to export with visible = false
    track_names: list[str] = []

    # ---- video tracks: V1 shots (main track), then the disabled reference hidden above it
    audio_from_tracks = any(c.enabled for t in tl.audio_tracks for c in t.clips)
    for vi, vt in enumerate(tl.video_tracks):
        clips = [c for c in vt.clips if c.end > c.start]
        if not clips:
            continue
        tname = vt.name
        script.add_track(TrackType.video, tname, relative_index=vi)
        track_names.append(tname)
        prev: Optional[object] = None
        prev_clip: Optional[Clip] = None
        for c in clips:
            try:
                mat = video_mat(c.media_id)
            except Exception as exc:
                res.warnings.append(f"{c.name}: media not readable ({exc})")
                continue
            si, dur = fr(c.src_in), fr(c.end) - fr(c.start)
            dur = min(dur, int(getattr(mat, "duration", si + dur)) - si)  # media a few microseconds short
            if dur < fr(1) // 2:
                res.warnings.append(f"{c.name}: beyond the end of {Path(tl.media_by_id(c.media_id).path).name}")
                continue
            seg = VideoSegment(mat, Timerange(fr(c.start), dur),  # type: ignore[arg-type]
                               source_timerange=Timerange(si, dur),
                               volume=0.0 if (audio_from_tracks or not c.enabled) else 1.0)
            if c.transition_in is not None and prev is not None and prev_clip is not None \
                    and prev_clip.end == c.start and c.transition_in.kind in TRANSITIONS:
                ttype = getattr(TransitionType, TRANSITIONS[c.transition_in.kind])
                prev.add_transition(ttype, duration=fr(c.transition_in.duration))  # type: ignore[attr-defined]
                res.transitions += 1
            if c.motion:
                _clip_motion(seg, c, fps, W, H, KeyframeProperty)
            if not c.enabled:
                hidden.add(seg.segment_id)
            script.add_segment(seg, tname)
            if vi == 0:
                res.v1_clips += 1
            prev, prev_clip = seg, c

    # ---- masked insets: the source again, masked to the picture-in-picture
    layer_index = 10
    src_id = tl.video_tracks[0].clips[0].media_id if tl.video_tracks and tl.video_tracks[0].clips else None
    regions = [r for r in tl.regions if r.end > r.start] if src_id else []
    if regions and src_id:
        alloc = _allocate([(r.start, r.end) for r in regions], fps)
        for k in range(max(alloc) + 1):
            script.add_track(TrackType.video, _nm("Inset video (masked)", k, max(alloc) + 1),
                             relative_index=layer_index + k)
        mat = video_mat(src_id)
        sw, sh = getattr(mat, "width", W) or W, getattr(mat, "height", H) or H
        for r, k in zip(regions, alloc):
            a, b = _frame_span(r.start, r.end, fps)
            seg = VideoSegment(mat, Timerange(fr(a), fr(b) - fr(a)),  # type: ignore[arg-type]
                               source_timerange=Timerange(fr(a), fr(b) - fr(a)), volume=0.0)
            cx, cy = (r.bbox.x + r.bbox.w / 2) * sw, (r.bbox.y + r.bbox.h / 2) * sh
            if r.shape == "ellipse":
                seg.add_mask(MaskType.圆形, center_x=cx - sw / 2, center_y=-(cy - sh / 2), size=r.bbox.h)
                seg.mask.width = r.bbox.w  # type: ignore[union-attr]
            else:
                rc = min(100.0, 100.0 * r.corner_radius / max(1.0, min(r.bbox.w * sw, r.bbox.h * sh) / 2)) \
                    if r.shape == "rounded_rectangle" else 0.0
                seg.add_mask(MaskType.矩形, center_x=cx - sw / 2, center_y=-(cy - sh / 2), size=r.bbox.h,
                             rect_width=r.bbox.w, round_corner=rc)
            script.add_segment(seg, _nm("Inset video (masked)", k, max(alloc) + 1))
            res.insets += 1
        layer_index += max(alloc) + 1

    # ---- overlays: full-canvas PNG cut-outs
    ovs = [o for o in tl.overlays if Path(o.image).is_file() and o.end > o.start]
    if ovs:
        alloc = _allocate([(o.start, o.end) for o in ovs], fps)
        n = max(alloc) + 1
        for k in range(n):
            script.add_track(TrackType.video, _nm("Overlay", k, n), relative_index=layer_index + k)
        for o, k in zip(ovs, alloc):
            a, b = _frame_span(o.start, o.end, fps)
            mat = VideoMaterial(str(Path(o.image).resolve()), material_name=Path(o.image).name)
            seg = VideoSegment(mat, Timerange(fr(a), fr(b) - fr(a)))
            script.add_segment(seg, _nm("Overlay", k, n))
            res.overlays += 1
        layer_index += n

    # ---- text layers
    patches: dict[str, dict] = {}
    texts = sorted((t for t in tl.text_layers if t.end > t.start), key=lambda t: t.start)
    if texts:
        alloc = _allocate([(t.start, t.end) for t in texts], fps)
        n = max(alloc) + 1
        for k in range(n):
            script.add_track(TrackType.text, _nm("Text", k, n), relative_index=layer_index + k)
        for t, k in zip(texts, alloc):
            seg, patch, nk = _text_segment(t, fps, W, H, TextSegment, TextStyle, ClipSettings, KeyframeProperty,
                                           Timerange)
            script.add_segment(seg, _nm("Text", k, n))
            patches[seg.material_id] = patch
            res.text_layers += 1
            res.keyframes += nk
            res.fonts[t.text[:40]] = f"{t.font.family} {t.font.style}"
            if not (t.font.path and Path(t.font.path).is_file()):
                res.warnings.append(f"font file missing for {t.text[:30]!r}: {t.font.path}")

    # ---- audio
    for ai, at in enumerate(tl.audio_tracks):
        clips = [c for c in at.clips if c.end > c.start]
        if not clips:
            continue
        m0 = tl.media_by_id(clips[0].media_id)
        if not m0.path or not Path(m0.path).is_file():
            res.warnings.append(f"{at.name}: audio file missing")
            continue
        script.add_track(TrackType.audio, at.name, relative_index=ai)
        for c in clips:
            m = tl.media_by_id(c.media_id)
            if m.id not in materials:
                materials[m.id] = AudioMaterial(str(Path(m.path).resolve()), material_name=m.name)
            si, dur = fr(c.src_in), fr(c.end) - fr(c.start)
            dur = min(dur, int(getattr(materials[m.id], "duration", si + dur)) - si)
            if dur < fr(1) // 2:
                continue
            seg = AudioSegment(materials[m.id], Timerange(fr(c.start), dur),  # type: ignore
                               source_timerange=Timerange(si, dur), volume=1.0 if c.enabled else 0.0)
            script.add_segment(seg, at.name)
        res.audio_tracks += 1

    content = json.loads(script.dumps())
    _patch_content(content, tl, name, patches, hidden)
    (out / "draft_content.json").write_text(json.dumps(content, ensure_ascii=False), encoding="utf-8")
    meta = _meta(out, name, content, tl)
    (out / "draft_meta_info.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    _cover(tl, out)
    log.info("CapCut draft: %d shots, %d transitions, %d text layers (%d keyframes), %d overlays, %d insets, "
             "%d audio tracks -> %s", res.v1_clips, res.transitions, res.text_layers, res.keyframes, res.overlays,
             res.insets, res.audio_tracks, out)
    for w in res.warnings:
        log.warning("CapCut: %s", w)
    return res


def _nm(label: str, k: int, n: int) -> str:
    return f"{label} {k + 1}" if n > 1 else label


def _frame_span(a: float, b: float, fps: float) -> tuple[int, int]:
    fa = int(round(a * fps))
    return fa, max(fa + 1, int(round(b * fps)))  # times are rounded to ms: ceil would spill into the next word


def _allocate(spans: list[tuple[float, float]], fps: float) -> list[int]:
    """Lowest track whose last item ends (in whole frames) before this one starts."""
    from .filmcraft import _allocate as fc_allocate

    return fc_allocate(spans, fps) if spans else []


def _clip_motion(seg, c: Clip, fps: float, W: int, H: int, KP) -> None:
    for k in c.motion:
        t = _us(k["frame"] / fps)
        seg.add_keyframe(KP.uniform_scale, t, float(k.get("scale", 100.0)) / 100.0)
        seg.add_keyframe(KP.position_x, t, float(k.get("tx", 0.0)) / (W / 2))
        seg.add_keyframe(KP.position_y, t, -float(k.get("ty", 0.0)) / (H / 2))
        if k.get("rotation"):
            seg.add_keyframe(KP.rotation, t, float(k["rotation"]))


def _global_alpha(seg, off: int, value: float) -> None:
    """Opacity keyframe for a text clip (pyCapCut only knows the video one, which text ignores)."""
    from pycapcut.keyframe import KeyframeList, KeyframeProperty

    for kl in seg.common_keyframes:
        if getattr(kl, "reelforge_alpha", False):
            kl.add_keyframe(off, value)
            return
    kl = KeyframeList(KeyframeProperty.alpha)
    kl.reelforge_alpha = True
    export = kl.export_json
    kl.export_json = lambda: dict(export(), property_type="KFTypeGlobalAlpha")
    kl.add_keyframe(off, value)
    seg.common_keyframes.append(kl)


def _text_segment(t: TextLayer, fps: float, W: int, H: int, TextSegment, TextStyle, ClipSettings, KP, Timerange):
    """(segment, material patch, keyframe count) for one rebuilt text layer."""
    a, b = _frame_span(t.start, t.end, fps)
    text = t.text.upper() if t.caps else t.text
    ppu = px_per_size(W, t.font.path)
    size = min(max(t.size / ppu, FIT_FONT_SIZE[0]), FIT_FONT_SIZE[1])
    dx, dy, _bw, _bh = _font_box(t)
    cx, cy = t.position[0] + dx, t.position[1] + dy
    tx, ty = _to_capcut_xy(cx, cy, W, H)
    style = TextStyle(size=size, color=_hex_rgb(t.fill), align={"left": 0, "center": 1, "right": 2}[t.align],
                      auto_wrapping=False)
    seg = TextSegment(text, Timerange(_us(a / fps), _us(b / fps) - _us(a / fps)), style=style,
                      clip_settings=ClipSettings(transform_x=tx, transform_y=ty))
    nk = 0
    keys = [k for k in t.keys if t.start - 1e-6 <= k.t <= t.end + 1e-6]
    if len(keys) >= 2:
        chans = {"pos": [(k.x, k.y) for k in keys], "scale": [k.scale for k in keys],
                 "rot": [k.rotation for k in keys], "alpha": [k.opacity for k in keys]}
        moving = {c for c, v in chans.items() if len(set(v)) > 1}
        if "scale" in moving or "rot" in moving:
            moving.add("pos")  # the box centre swings round the anchor when the layer scales / turns
        t0 = _us(a / fps)
        for k in keys:
            off = max(0, _us(k.t) - t0)
            s = k.scale / 100.0
            r = math.radians(k.rotation)
            ox, oy = dx * s, dy * s
            px = k.x + ox * math.cos(r) - oy * math.sin(r)
            py = k.y + ox * math.sin(r) + oy * math.cos(r)
            if "pos" in moving:
                x, y = _to_capcut_xy(px, py, W, H)
                seg.add_keyframe(KP.position_x, off, x)
                seg.add_keyframe(KP.position_y, off, y)
            if "scale" in moving:
                seg.add_keyframe(KP.uniform_scale, off, s)
            if "rot" in moving:
                seg.add_keyframe(KP.rotation, off, k.rotation)
            if "alpha" in moving:
                _global_alpha(seg, off, k.opacity / 100.0)
            nk += 1
    from .filmcraft import _font_metrics

    lines = text.split(chr(10))
    m = _font_metrics(t.font.path, t.size, lines) if t.font.path else None
    asc, desc = (v * t.size for v in typo_metrics(t.font.path))
    lh = max(1.0, asc + desc)
    patch: dict = {"font_path": t.font.path, "font_name": t.font.family, "font_title": t.font.family,
                   "letter_spacing": round(t.tracking / 1000.0 * t.size / lh, 4)}
    if len(lines) > 1 and t.line_gap > 0:
        patch["line_spacing"] = round((t.line_gap - lh) / lh, 4)
    if len(keys) == 1 or (len(keys) >= 2 and len({k.opacity for k in keys}) == 1):
        if keys[0].opacity < 99.5:
            patch["global_alpha"] = round(keys[0].opacity / 100.0, 3)
    style_patch: dict = {}
    if t.stroke and t.stroke_width > 0:
        style_patch["strokes"] = [{"content": {"solid": {"alpha": 1.0, "color": list(_hex_rgb(t.stroke))}},
                                   "width": round(min(CAL_STROKE_MAX, t.stroke_width / lh), 4)}]
    if t.shadow and (t.shadow_distance > 0 or t.shadow_blur > 0):
        # CapCut: angle counter-clockwise from +x (-45 = down-right); Premiere/FilmCraft: 135 = down-right
        style_patch["shadows"] = [{"diffuse": round(min(1.0, 0.4 * t.shadow_blur / lh), 4),
                                   "alpha": round(t.shadow_opacity / 100.0, 3),
                                   "distance": round(100.0 * t.shadow_distance / lh, 3),
                                   "content": {"solid": {"color": list(_hex_rgb(t.shadow))}},
                                   "angle": round(((-(t.shadow_angle - 90.0)) + 180) % 360 - 180, 1)}]
    patch["_style"] = style_patch
    if t.background:
        pad = t.background_padding  # measured around the ink; CapCut pads the line box
        pad_y = pad + ((m["ink_top"] - asc + m["ink_bottom"] - desc) / 2 if m else -0.2 * t.size)
        unit = lambda px: round(min(1.0, max(0.0, (px / lh - CAL_BOX_BASE) / CAL_BOX_UNIT)), 3)  # noqa: E731
        patch.update({"background_style": 1, "background_color": t.background,
                      "background_alpha": round(t.background_opacity / 100.0, 3),
                      "background_round_radius": round(min(1.0, t.background_radius / (_bh / 2 + max(0.0, pad_y))), 3),
                      "background_height": unit(pad_y), "background_width": unit(pad),
                      "background_horizontal_offset": 0.0, "background_vertical_offset": 0.0})
    return seg, patch, nk


def _patch_content(content: dict, tl: Timeline, name: str, patches: dict[str, dict], hidden: set[str]) -> None:
    """Local fonts, hidden segments, track names, ids: what pyCapCut's template leaves out."""
    now = int(time.time())
    content["id"] = str(uuid.uuid4()).upper()
    content["name"] = name
    content["create_time"] = now
    content["update_time"] = now
    content["fps"] = float(tl.rate.fps)
    content.setdefault("canvas_config", {})["ratio"] = "original"
    for mat in content.get("materials", {}).get("texts", []):
        p = patches.get(mat["id"])
        if not p:
            continue
        style_patch = p.pop("_style", {})
        body = json.loads(mat["content"])
        for st in body.get("styles", []):
            if p.get("font_path"):
                st["font"] = {"id": "", "path": p["font_path"]}
            st.update(style_patch)
        if style_patch.get("strokes"):
            mat["check_flag"] = mat.get("check_flag", 7) | 8
        if style_patch.get("shadows"):
            mat["check_flag"] = mat.get("check_flag", 7) | 32
        if "background_color" in p:
            mat["check_flag"] = mat.get("check_flag", 7) | 16
        mat["content"] = json.dumps(body, ensure_ascii=False)
        mat.update({k: v for k, v in p.items() if k != "_style"})
        if p.get("font_path"):
            mat["fonts"] = [{"category_id": "", "category_name": "", "effect_id": "", "file_uri": "",
                             "id": "", "path": p["font_path"], "request_id": "", "resource_id": "",
                             "source_platform": 0, "team_id": "", "title": p.get("font_name", "")}]
    for tr in content.get("tracks", []):
        for s in tr.get("segments", []):
            if s.get("id") in hidden:
                s["visible"] = False


def _meta(out: Path, name: str, content: dict, tl: Timeline) -> dict:
    import pycapcut

    tmpl = Path(pycapcut.__file__).parent / "assets" / "draft_meta_info.json"
    meta = json.loads(tmpl.read_text(encoding="utf-8"))
    us = int(time.time() * 1_000_000)
    meta.update({"draft_id": str(uuid.uuid4()).upper(), "draft_name": name, "draft_fold_path": out.resolve().as_posix(),
                 "draft_root_path": str(out.resolve().parent), "tm_draft_create": us, "tm_draft_modified": us,
                 "tm_duration": int(content.get("duration", 0)), "draft_cover": "draft_cover.jpg"})
    vids = []
    for m in tl.media:
        if not m.path or not Path(m.path).is_file():
            continue
        vids.append({"create_time": us // 1_000_000, "duration": _us(m.duration_frames / tl.rate.fps),
                     "extra_info": m.name, "file_Path": Path(m.path).resolve().as_posix(),
                     "height": m.height, "id": str(uuid.uuid4()), "import_time": us // 1_000_000,
                     "import_time_ms": us, "item_source": 1, "md5": "",
                     "metetype": "video" if m.has_video else "music",
                     "roughcut_time_range": {"duration": -1, "start": -1},
                     "sub_time_range": {"duration": -1, "start": -1}, "type": 0, "width": m.width})
    for d in meta.get("draft_materials", []):
        if d.get("type") == 0:
            d["value"] = vids
    return meta


def _cover(tl: Timeline, out: Path) -> None:
    """draft_cover.jpg: a frame from the middle of the source, for CapCut's draft list."""
    try:
        import subprocess

        clips = tl.video_tracks[0].clips if tl.video_tracks else []
        if not clips:
            return
        src = tl.media_by_id(clips[0].media_id).path
        t = tl.duration / tl.rate.fps / 2
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", f"{t:.2f}", "-i", src, "-frames:v", "1",
                        "-vf", "scale=360:-2", str(out / "draft_cover.jpg")], check=False, timeout=60,
                       capture_output=True)
    except Exception as exc:
        log.debug("draft cover: %s", exc)


def find_capcut_app() -> Optional[Path]:
    if os.name == "nt":
        la = os.environ.get("LOCALAPPDATA", "")
        for c in (Path(la) / "CapCut" / "Apps" / "CapCut.exe", Path(os.environ.get("ProgramFiles", "")) / "CapCut" / "CapCut.exe"):
            if c.is_file():
                return c
    else:
        c = Path("/Applications/CapCut.app")
        if c.exists():
            return c
    return None


def launch_capcut() -> None:
    """Start CapCut desktop (no-op when it is already running: the user restarts it to see new drafts)."""
    import subprocess

    if capcut_running():
        log.info("CapCut is running: restart it to list the new draft")
        return
    app = find_capcut_app()
    if app is None:
        raise FileNotFoundError("CapCut desktop not found")
    if os.name == "nt":
        subprocess.Popen([str(app)], close_fds=True)
    else:
        subprocess.Popen(["open", str(app)])
