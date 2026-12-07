"""Native FilmCraft project (.fcproj), built by FilmCraft's own headless engine.

FilmCraft (https://github.com/storytold/filmcraft) is an open-source Premiere-style editor. It imports FCP7 XML,
FCPXML, OTIO, AAF and SRT. Rather than writing its project format ourselves, we drive `filmcraft-cli` to:
  1. create a project,
  2. import a FilmCraft-flavoured FCP7 XML (clips butt-joined at each cut, transitions over the cut; FilmCraft
     reads Premiere's -1/handle convention as overlapping clips and pushes one onto another track),
  3. import the transcript and on-screen-text SRTs as caption tracks and name them,
  4. save the project,
  5. (layers) reopen it and add the rebuilt layers on their own video tracks above the shots:
     - inset videos (picture-in-picture): the shot's footage again, masked to the inset's rectangle / ellipse,
     - overlay cut-outs (stickers, logos): full-canvas PNGs for the time they show,
     - editable text: one FilmCraft text layer per caption, with the matched font, colours, outline, shadow,
       box, alignment and line spacing, and position / scale / rotation / opacity keyframes.
     On-screen text that became a text layer is left out of the OCR caption track (no double text).
FilmCraft's import report (linked/offline media, warnings) is checked, and the saved project is read back to
confirm the shots, transitions, caption tracks and layers are where they should be.
"""

from __future__ import annotations

import math

import json
import logging
import os
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from ..models import FontGuess, TextLayer
from ..timeline.model import Caption, Timeline
from .premiere_xml import write_premiere_xml
from .sidecar import write_srt

log = logging.getLogger(__name__)

_NOWIN = 0x08000000 if sys.platform == "win32" else 0
TRACK_OCR = "On-screen text (OCR)"
TRACK_OCR_LEFT = "OCR text left in the picture (hidden)"
TRACK_SPEECH = "Speech transcript"
TICKS = 254016000000  # FilmCraft time unit per second
ALIGN = {"left": 0, "center": 1, "right": 2}


def find_filmcraft_cli() -> Optional[Path]:
    """filmcraft-cli from REELFORGE_FILMCRAFT_CLI, PATH, or the default ArtCraft install folders."""
    env = os.environ.get("REELFORGE_FILMCRAFT_CLI")
    if env and Path(env).is_file():
        return Path(env)
    exe = "filmcraft-cli.exe" if sys.platform == "win32" else "filmcraft-cli"
    found = shutil.which(exe)
    if found:
        return Path(found)
    cands: list[Path] = []
    if sys.platform == "win32":
        for base in (os.environ.get("ProgramFiles"), os.environ.get("LOCALAPPDATA")):
            if base:
                cands += [Path(base) / "ArtCraft" / "FilmCraft" / exe, Path(base) / "FilmCraft" / exe,
                          Path(base) / "Programs" / "ArtCraft" / "FilmCraft" / exe,
                          Path(base) / "Programs" / "FilmCraft" / exe]
    elif sys.platform == "darwin":
        cands += [Path("/Applications/FilmCraft.app/Contents/MacOS") / exe]
    return next((c for c in cands if c.is_file()), None)


def filmcraft_version(cli: Path) -> str:
    try:
        out = subprocess.run([str(cli), "--version"], capture_output=True, text=True, timeout=30, creationflags=_NOWIN)
        return out.stdout.strip().splitlines()[0]
    except Exception:
        return ""


@dataclass
class FilmCraftResult:
    project: Path
    xml: Path
    version: str
    linked_media: int = 0
    offline_media: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    v1_clips: int = 0
    transitions: int = 0
    caption_tracks: dict[str, int] = field(default_factory=dict)
    text_layers: int = 0
    overlays: int = 0
    insets: int = 0
    keyframes: int = 0
    fonts: dict[str, str] = field(default_factory=dict)  # text -> "Family Style" used


def write_filmcraft_project(tl: Timeline, exports: Path, ocr_srt: Optional[Path], speech_srt: Optional[Path],
                            cli: Optional[Path] = None, timeout: float = 300) -> FilmCraftResult:
    cli = cli or find_filmcraft_cli()
    if cli is None:
        raise FileNotFoundError("filmcraft-cli not found (install FilmCraft, or set REELFORGE_FILMCRAFT_CLI)")
    xml = exports / "timeline_filmcraft.xml"
    write_premiere_xml(tl, xml, butt_joined_transitions=True)
    project = exports / "timeline.fcproj"
    if project.exists():
        project.unlink()  # rebuilt from the timeline every time (regenerate after review corrections)

    def p(x: Path) -> str:
        return str(x.resolve()).replace("\\", "/")

    if tl.text_layers and ocr_srt is not None:  # text rebuilt as layers is not repeated as a caption
        rest = _captions_not_rebuilt(tl)
        ocr_srt = None
        if rest:
            ocr_srt = exports / "captions_not_rebuilt.srt"
            write_srt(rest, ocr_srt)
    overlays = [o for o in tl.overlays if Path(o.image).is_file()]
    cmds: list[dict] = [{"id": "file.newProject", "params": {"name": tl.name}},
                        {"id": "file.import", "params": {"paths": [p(xml)]}}]
    ov_line = len(cmds) if overlays else -1
    if overlays:
        cmds.append({"id": "file.import", "params": {"paths": [p(Path(o.image)) for o in overlays]}})
    # each imported SRT becomes caption track C1 and pushes the others down: import speech first, OCR last
    srts = [(s, n) for s, n in ((speech_srt, TRACK_SPEECH), (ocr_srt, TRACK_OCR)) if s is not None and s.is_file()]
    for s, _n in srts:
        cmds.append({"id": "file.import", "params": {"paths": [p(s)]}})
    for i, (_s, n) in enumerate(reversed(srts), 1):
        params: dict = {"track": f"C{i}", "name": n}
        if n == TRACK_OCR and tl.text_layers:
            # this text is still burned into the picture (it was not rebuilt): keep it for reference, hidden,
            # so it does not show twice
            params.update(name=TRACK_OCR_LEFT, enabled=False)
        cmds.append({"id": "captions.setTrack", "params": params})
    cmds.append({"id": "file.saveAs", "params": {"path": p(project)}})

    with tempfile.TemporaryDirectory(prefix="reelforge-fc-") as td:
        script = Path(td) / "build.jsonl"
        script.write_text("\n".join(json.dumps(c) for c in cmds) + "\n", encoding="utf-8")
        proc = subprocess.run([str(cli), "run", str(script)], capture_output=True, text=True, encoding="utf-8",
                              errors="replace", timeout=timeout, creationflags=_NOWIN)

    res = FilmCraftResult(project=project, xml=xml, version=filmcraft_version(cli))
    lines = [json.loads(ln) for ln in proc.stdout.splitlines() if ln.strip().startswith("{")]
    failed = [ln for ln in lines if not ln.get("ok")]
    if proc.returncode != 0 or failed or len(lines) != len(cmds):
        detail = json.dumps(failed[0])[:400] if failed else (proc.stderr or proc.stdout).strip()[-400:]
        raise RuntimeError(f"filmcraft-cli failed: {detail}")
    overlay_items = [int(i) for i in (lines[ov_line].get("result") or {}).get("items", [])] if ov_line >= 0 else []
    if len(overlay_items) != len(overlays):
        log.warning("FilmCraft imported %d of %d overlay images", len(overlay_items), len(overlays))
        overlays = overlays[:len(overlay_items)]
    for ln in lines:
        if ln["id"] == "file.import":
            for doc in (ln.get("result") or {}).get("documents", []):
                res.linked_media += int(doc.get("linkedMedia", 0) or 0)
                res.offline_media += [str(m) for m in doc.get("offlineMedia", []) or []]
                res.warnings += [str(w) for w in (doc.get("report") or []) + (doc.get("warnings") or [])]
    if not project.is_file():
        raise RuntimeError("filmcraft-cli reported success but wrote no project file")
    if tl.text_layers or overlays or tl.regions:
        _add_layers(tl, project, cli, res, overlays, overlay_items, timeout)
    _verify(res)
    return res


# ----------------------------------------------------------------------------- layers (phase 2)

def _run_on(cli: Path, project: Path, cmds: list[dict], timeout: float) -> list[dict]:
    """Run commands on an existing project and save it in place. FilmCraft stores media paths relative to the
    project file, so the new version is saved next to it (not in a temp folder) and then replaces it."""
    tmp = project.with_name(project.stem + ".layers-tmp.fcproj")
    tmp.unlink(missing_ok=True)
    # FilmCraft re-relativises media paths against the script's folder when it saves: keep the script beside the
    # project or every clip goes offline
    script = project.with_name(project.stem + ".layers-tmp.jsonl")
    script.write_text("\n".join(json.dumps(c) for c in cmds) + "\n", encoding="utf-8")
    try:
        proc = subprocess.run([str(cli), "--project", str(project), "--save-as", str(tmp), "--compact", "run",
                               str(script)], capture_output=True, text=True, encoding="utf-8", errors="replace",
                              timeout=timeout, creationflags=_NOWIN, cwd=str(project.parent))
    finally:
        script.unlink(missing_ok=True)
    lines = [json.loads(ln) for ln in proc.stdout.splitlines() if ln.strip().startswith("{")]
    failed = [ln for ln in lines if not ln.get("ok")]
    if proc.returncode != 0 or failed or len(lines) != len(cmds) or not tmp.is_file():
        tmp.unlink(missing_ok=True)
        detail = json.dumps(failed[0])[:400] if failed else (proc.stderr or proc.stdout).strip()[-400:]
        raise RuntimeError(f"filmcraft-cli (layers) failed: {detail}")
    os.replace(tmp, project)
    return lines


def _inspect_items(cli: Path, project: Path) -> dict[str, int]:
    out = subprocess.run([str(cli), "--project", str(project), "--compact", "inspect", "project"], capture_output=True,
                         text=True, encoding="utf-8", errors="replace", timeout=120, creationflags=_NOWIN)
    items: dict[str, int] = {}

    def walk(o) -> None:
        if isinstance(o, dict):
            if "item" in o and "name" in o and o.get("type") not in (None, "Bin", "Sequence"):
                items.setdefault(str(o["name"]), int(o["item"]))
            for v in o.values():
                walk(v)
        elif isinstance(o, list):
            for v in o:
                walk(v)

    walk(json.loads(out.stdout))
    return items


_FONT_CACHE: dict[str, dict[str, list[str]]] = {}


def filmcraft_fonts(cli: Path) -> dict[str, list[str]]:
    """family -> styles, as FilmCraft lists them (installed fonts included)."""
    key = str(cli)
    if key not in _FONT_CACHE:
        out = subprocess.run([str(cli), "--compact", "exec", "fonts.list", "system=true"], capture_output=True,
                             text=True, encoding="utf-8", errors="replace", timeout=120, creationflags=_NOWIN)
        data = json.loads(out.stdout) if out.stdout.strip() else []
        data = data.get("result", data) if isinstance(data, dict) else data
        _FONT_CACHE[key] = {str(d["family"]): [str(x) for x in d.get("styles", [])] for d in data
                            if isinstance(d, dict) and "family" in d}
    return _FONT_CACHE[key]


def resolve_font(g: FontGuess, available: dict[str, list[str]]) -> tuple[str, str, bool]:
    """(family, style, found) under which FilmCraft knows this face. Fonts may be listed by their typographic
    names (Montserrat / ExtraBold) or their legacy ones (Poppins SemiBold / Regular)."""
    for fam, sty in ((g.family, g.style), (g.legacy_family, g.legacy_style)):
        if fam and fam in available and sty in available[fam]:
            return fam, sty, True
    if g.family in available:
        styles = available[g.family]
        return g.family, (g.style if g.style in styles else "Bold" if "Bold" in styles and "Bold" in g.style
                          else styles[0] if styles else "Regular"), True
    return g.family, g.style, False


def _font_metrics(path: str, size: float, text_lines: list[str]) -> Optional[dict]:
    """Line pitch FilmCraft uses (hhea ascent - descent + lineGap) and how far the ink of the first / last line
    reaches above / below the baseline, in pixels at `size`."""
    try:
        from fontTools.ttLib import TTFont
        from PIL import ImageFont

        f = TTFont(path, lazy=True)
        upm = f["head"].unitsPerEm
        hh = f["hhea"]
        k = size / upm
        pil = ImageFont.truetype(path, max(1, int(round(size))))
        top = -pil.getbbox(text_lines[0] or " ", anchor="ls")[1]
        bot = pil.getbbox(text_lines[-1] or " ", anchor="ls")[3]
        return {"ascent": hh.ascent * k, "descent": -hh.descent * k, "pitch": (hh.ascent - hh.descent + hh.lineGap) * k,
                "ink_top": float(top), "ink_bottom": float(bot)}
    except Exception as exc:  # metrics only refine spacing; the layer is still written
        log.warning("font metrics for %s: %s", path, exc)
        return None


def text_props(t: TextLayer) -> dict:
    """FilmCraft graphic_text properties for a rebuilt text layer (static style; animation is keyframed)."""
    lines = t.text.split("\n")
    m = _font_metrics(t.font.path, t.size, lines) if t.font.path else None
    props: dict = {"align": ALIGN.get(t.align, 1), "fill_color": t.fill, "tracking": round(t.tracking, 1)}
    if t.line_gap > 0 and len(lines) > 1 and m:
        props["leading"] = round(t.line_gap - m["pitch"], 1)  # FilmCraft adds leading to the font's line pitch
    if t.stroke and t.stroke_width > 0:
        props.update({"stroke": True, "stroke_color": t.stroke, "stroke_width": round(t.stroke_width, 1)})
    if t.shadow and t.shadow_distance > 0:
        props.update({"shadow": True, "shadow_color": t.shadow, "shadow_distance": round(t.shadow_distance, 1),
                      "shadow_angle": round(t.shadow_angle, 1), "shadow_opacity": round(t.shadow_opacity),
                      "shadow_blur": round(t.shadow_blur, 1)})
    if t.background:
        pad = t.background_padding
        if m:  # the box is measured around the ink; FilmCraft pads the line box (ascent/descent, advance)
            cands = sorted([pad + m["ink_top"] - m["ascent"], pad + m["ink_bottom"] - m["descent"], pad, pad])
            pad = (cands[1] + cands[2]) / 2
        props.update({"background": True, "background_color": t.background,
                      "background_opacity": round(t.background_opacity), "background_size": round(max(0.0, pad), 1),
                      "background_radius": round(t.background_radius, 1)})
    return props


def _frame_span(a: float, b: float, fps: float) -> tuple[int, int]:
    """[first frame, end frame) an item covers: placement and track allocation use the same frames."""
    fa = int(round(a * fps))
    return fa, max(fa + 1, int(round(b * fps)))  # times are rounded to ms: ceil would spill into the next word


def _allocate(spans: list[tuple[float, float]], fps: float) -> list[int]:
    """Greedy track assignment so that no two items overlap on a track (FilmCraft refuses overlaps). Compared in
    whole frames, the way FilmCraft places them: an item ending in a frame blocks that frame."""
    ends: list[int] = []
    out = []
    for a, b in spans:
        fa, fb = _frame_span(a, b, fps)
        for i, e in enumerate(ends):
            if fa >= e:
                ends[i] = fb
                out.append(i)
                break
        else:
            ends.append(fb)
            out.append(len(ends) - 1)
    return out


def _captions_not_rebuilt(tl: Timeline) -> list[Caption]:
    """OCR captions that no text layer covers (same time, same place)."""
    boxes = []
    for t in tl.text_layers:
        if t.frames:
            fr = t.frames
            boxes.append((t.start, t.end, min(f[1] for f in fr), min(f[2] for f in fr), max(f[3] for f in fr),
                          max(f[4] for f in fr)))
    out = []
    for c in tl.captions.get("OCR captions", []):
        cx = (c.x or 0) + (c.w or 0) / 2
        cy = (c.y or 0) + (c.h or 0) / 2
        covered = any(min(c.end, b) - max(c.start, a) > 0.5 * (c.end - c.start) and
                      x0 - 0.02 <= cx <= x1 + 0.02 and y0 - 0.02 <= cy <= y1 + 0.02 for a, b, x0, y0, x1, y1 in boxes)
        if not covered:
            out.append(c)
    return out


def _add_layers(tl: Timeline, project: Path, cli: Path, res: FilmCraftResult, overlays: list, overlay_items: list[int],
                timeout: float) -> None:
    fps = tl.rate.fps
    items = _inspect_items(cli, project)
    v1_media = tl.media_by_id(tl.video_tracks[0].clips[0].media_id).name if tl.video_tracks[0].clips else ""
    src_item = items.get(v1_media)
    regions = [r for r in tl.regions if src_item is not None and r.end > r.start]
    groups: list[tuple[str, list, list[int]]] = []
    if regions:
        groups.append(("Inset video (masked)", regions, _allocate([(r.start, r.end) for r in regions], fps)))
    ov = [(o, it) for o, it in zip(overlays, overlay_items)]
    if ov:
        groups.append(("Overlay", ov, _allocate([(o.start, o.end) for o, _ in ov], fps)))
    texts = sorted(tl.text_layers, key=lambda t: t.start)
    if texts:
        groups.append(("Text", texts, _allocate([(t.start, t.end) for t in texts], fps)))
    n_tracks = sum(max(alloc) + 1 for _n, _l, alloc in groups)
    if not n_tracks:
        return
    available = filmcraft_fonts(cli)
    base = len(tl.video_tracks)  # rebuilt layers go above V1 shots / V2 reference
    cmds: list[dict] = [{"id": "sequence.addTracks", "params": {"video": n_tracks}}]
    names: list[tuple[int, str]] = []
    first = base
    W, H = tl.width, tl.height
    for label, objs, alloc in groups:
        n = max(alloc) + 1
        for k in range(n):
            names.append((first + k, f"{label} {k + 1}" if n > 1 else label))
        for obj, k in zip(objs, alloc):
            track = first + k
            if label.startswith("Inset"):
                r = obj
                cmds.append({"id": "timeline.place", "params": {
                    "item": src_item, "track": f"V{track + 1}", "seconds": round(r.start, 6),
                    "sourceIn": {"seconds": round(r.start, 6)}, "duration": {"seconds": round(r.end - r.start, 6)},
                    "audio": False}})
                cx, cy = (r.bbox.x + r.bbox.w / 2) * W, (r.bbox.y + r.bbox.h / 2) * H
                mask = {"effect": "opacity", "shape": "ellipse" if r.shape == "ellipse" else "rectangle",
                        "center": [round(cx, 2), round(cy, 2)], "size": [round(r.bbox.w * W, 2), round(r.bbox.h * H, 2)]}
                if r.shape == "rounded_rectangle":
                    mask["cornerRadius"] = r.corner_radius
                cmds.append({"id": "masks.add", "params": mask})
                res.insets += 1
            elif label == "Overlay":
                o, item = obj
                fa, fb = _frame_span(o.start, o.end, fps)
                cmds.append({"id": "timeline.place", "params": {
                    "item": item, "track": f"V{track + 1}", "seconds": round(fa / fps, 6),
                    "duration": {"seconds": round((fb - fa) / fps, 6)}, "audio": False}})
                res.overlays += 1
            else:
                t: TextLayer = obj
                fam, sty, found = resolve_font(t.font, available)
                if not found:
                    log.warning("FilmCraft has no font %s %s (run `reelforge fonts install`)", fam, sty)
                res.fonts[t.text[:40]] = f"{fam} {sty}"
                text = t.text.upper() if t.caps else t.text
                fa, fb = _frame_span(t.start, t.end, fps)
                cmds.append({"id": "graphics.newText", "params": {
                    "text": text, "position": [round(t.position[0], 2), round(t.position[1], 2)],
                    "size": round(t.size, 2), "font": fam, "fontStyle": sty, "seconds": round((fb - fa) / fps, 6),
                    "time": int(round(fa * TICKS / fps)), "track": track}})
                cmds.append({"id": "graphics.set", "params": {"layer": 0, "props": text_props(t)}})
                keys = [k for k in t.keys if t.start - 1e-6 <= k.t <= t.end + 1e-6]
                if len(keys) >= 2:
                    chans = {"position": [(k.x, k.y) for k in keys], "scale": [k.scale for k in keys],
                             "rotation": [k.rotation for k in keys], "opacity": [k.opacity for k in keys]}
                    moving = [c for c, v in chans.items() if len(set(v)) > 1]
                    for k in keys:
                        props = {}
                        for c in moving:
                            props[c] = ([round(k.x, 2), round(k.y, 2)] if c == "position" else
                                        round(getattr(k, c), 2))
                        if props:
                            cmds.append({"id": "graphics.set", "params": {
                                "layer": 0, "time": int(round(k.t * TICKS)), "keyframe": True, "props": props}})
                            res.keyframes += 1
                res.text_layers += 1
        first += n
    for idx, name in names:
        cmds.append({"id": "timeline.setTrack", "params": {"track": f"V{idx + 1}", "name": name}})
    _run_on(cli, project, cmds, timeout)
    log.info("FilmCraft layers: %d text, %d overlays, %d insets, %d keyframes", res.text_layers, res.overlays,
             res.insets, res.keyframes)


def find_filmcraft_app(cli: Optional[Path] = None) -> Optional[Path]:
    """The FilmCraft GUI executable (installed next to filmcraft-cli)."""
    cli = cli or find_filmcraft_cli()
    if cli is None:
        return None
    app = cli.with_name("filmcraft.exe" if sys.platform == "win32" else "filmcraft")
    return app if app.is_file() else None


def open_in_filmcraft(project: Path, wait: float = 60.0) -> None:
    """Launch FilmCraft with a control port and open `project` in it (FilmCraft registers no file association).

    Runs in a background thread: starts the app, then retries `file.open` over the bridge until the app answers.
    """
    import secrets
    import socket
    import threading
    import time

    cli = find_filmcraft_cli()
    app = find_filmcraft_app(cli)
    if cli is None or app is None:
        raise FileNotFoundError("FilmCraft is not installed (filmcraft.exe not found).")
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    env = {**os.environ, "FILMCRAFT_CONTROL_TOKEN": secrets.token_hex(32)}  # the bridge needs it on both sides
    subprocess.Popen([str(app), "--control", str(port)], cwd=str(app.parent), env=env)
    path = str(project.resolve()).replace("\\", "/")

    def bridge() -> None:
        deadline = time.monotonic() + wait
        while time.monotonic() < deadline:
            time.sleep(1.5)
            try:
                r = subprocess.run([str(cli), "--bridge", f"127.0.0.1:{port}", "--compact", "exec", "file.open",
                                    json.dumps({"path": path})], capture_output=True, text=True, timeout=30,
                                   creationflags=_NOWIN, env=env)
            except subprocess.TimeoutExpired:
                continue
            if r.returncode == 0:
                log.info("Opened %s in FilmCraft", project)
                return
        log.error("FilmCraft started but did not open %s (open it with File > Open Project)", project)

    threading.Thread(target=bridge, daemon=True, name="filmcraft-open").start()


def _verify(res: FilmCraftResult) -> None:
    """Read the saved project back: shots on V1, transitions, caption tracks by name."""
    doc = json.loads(res.project.read_text(encoding="utf-8"))

    def sequences(o):
        if isinstance(o, dict):
            if isinstance(o.get("kind"), dict) and "Sequence" in o["kind"]:
                yield o["kind"]["Sequence"]
            for v in o.values():
                yield from sequences(v)
        elif isinstance(o, list):
            for v in o:
                yield from sequences(v)

    seqs = list(sequences(doc))
    if not seqs:
        raise RuntimeError("FilmCraft project has no sequence")
    seq = seqs[0]
    vt = seq.get("video_tracks") or seq.get("video") or []
    if vt:
        v1 = vt[0]
        res.v1_clips = len(v1.get("items") or v1.get("clips") or [])
        res.transitions = len(v1.get("transitions") or [])
    res.caption_tracks = {t.get("name", ""): len(t.get("captions") or []) for t in seq.get("caption_tracks") or []}
