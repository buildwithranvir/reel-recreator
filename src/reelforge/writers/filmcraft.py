"""Native FilmCraft project (.fcproj), built by FilmCraft's own headless engine.

FilmCraft (https://github.com/storytold/filmcraft) is an open-source Premiere-style editor. It imports FCP7 XML,
FCPXML, OTIO, AAF and SRT. Rather than writing its project format ourselves, we drive `filmcraft-cli` to:
  1. create a project,
  2. import a FilmCraft-flavoured FCP7 XML (clips butt-joined at each cut, transitions over the cut; FilmCraft
     reads Premiere's -1/handle convention as overlapping clips and pushes one onto another track),
  3. import the transcript and on-screen-text SRTs as caption tracks and name them,
  4. save the project.
FilmCraft's import report (linked/offline media, warnings) is checked, and the saved project is read back to
confirm the shots, transitions and caption tracks are where they should be.
"""

from __future__ import annotations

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

from ..timeline.model import Timeline
from .premiere_xml import write_premiere_xml

log = logging.getLogger(__name__)

_NOWIN = 0x08000000 if sys.platform == "win32" else 0
TRACK_OCR = "On-screen text (OCR)"
TRACK_SPEECH = "Speech transcript"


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

    cmds: list[dict] = [{"id": "file.newProject", "params": {"name": tl.name}},
                        {"id": "file.import", "params": {"paths": [p(xml)]}}]
    # each imported SRT becomes caption track C1 and pushes the others down: import speech first, OCR last
    srts = [(s, n) for s, n in ((speech_srt, TRACK_SPEECH), (ocr_srt, TRACK_OCR)) if s is not None and s.is_file()]
    for s, _n in srts:
        cmds.append({"id": "file.import", "params": {"paths": [p(s)]}})
    for i, (_s, n) in enumerate(reversed(srts), 1):
        cmds.append({"id": "captions.setTrack", "params": {"track": f"C{i}", "name": n}})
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
    for ln in lines:
        if ln["id"] == "file.import":
            for doc in (ln.get("result") or {}).get("documents", []):
                res.linked_media += int(doc.get("linkedMedia", 0) or 0)
                res.offline_media += [str(m) for m in doc.get("offlineMedia", []) or []]
                res.warnings += [str(w) for w in (doc.get("report") or []) + (doc.get("warnings") or [])]
    if not project.is_file():
        raise RuntimeError("filmcraft-cli reported success but wrote no project file")
    _verify(res)
    return res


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
