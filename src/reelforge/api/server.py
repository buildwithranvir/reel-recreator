"""FastAPI app for `reelforge ui`. Binds 127.0.0.1 only. Thin layer over pipeline + jobs."""

from __future__ import annotations

import asyncio
import functools
import json
import re
import logging
import os
import subprocess
import sys
import threading
import time
import uuid
import webbrowser
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Optional

from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles

from .. import __version__
from ..corrections import Corrections
from ..device import detect_device
from ..errors import ReelForgeError
from ..ingest import check_video_file
from .security import LocalEngineGuard
from ..paths import OutputLayout, app_db_path, reelforge_home
from ..pipeline import RunOptions, regenerate
from .jobs import JobStore, Worker, stage_labels

log = logging.getLogger(__name__)

WEBUI = Path(__file__).resolve().parent.parent / "webui"
REPO_ROOT = Path(__file__).resolve().parents[3]

EXPORT_FILES = {
    "premiere_xml": "exports/timeline.xml", "premiere_xml_otio": "exports/timeline_otio.xml",
    "fcpxml": "exports/timeline.fcpxml", "otio": "exports/timeline.otio", "captions_srt": "exports/captions.srt",
    "transcript_srt": "exports/transcript.srt", "beats_csv": "exports/beats.csv",
    "text_events": "exports/text_events.json", "motion_json": "exports/motion.json", "report_md": "report.md",
    "report_json": "report.json", "source": "media/source.mp4", "clean": "media/clean.mp4", "thumb": "media/thumb.jpg",
    "vocals": "stems/vocals.wav", "music": "stems/music.wav", "drums": "stems/drums.wav", "bass": "stems/bass.wav",
    "other": "stems/other.wav", "original": "stems/original.wav",
    "filmcraft_project": "exports/timeline.fcproj", "filmcraft_xml": "exports/timeline_filmcraft.xml",
    "capcut_zip": "exports/capcut_draft.zip",
}


def _capcut_installed() -> bool:
    from ..writers.capcut import capcut_drafts_root

    return capcut_drafts_root() is not None


@functools.lru_cache(maxsize=1)
def _filmcraft_installed() -> str | None:
    """FilmCraft's version string, or None when it isn't installed (cached: health is polled)."""
    from ..writers.filmcraft import filmcraft_version, find_filmcraft_cli

    cli = find_filmcraft_cli()
    return ((filmcraft_version(cli) or "FilmCraft").replace("filmcraft-cli", "FilmCraft")) if cli else None


def labels_dir() -> Path:
    """Where review-screen corrections are saved as evaluation labels (scripts/eval.py). REELFORGE_LABELS overrides."""
    env = os.environ.get("REELFORGE_LABELS")
    return Path(env) if env else REPO_ROOT / "eval" / "labels"


def create_app(out_root: Path, db_path: Optional[Path] = None, start_worker: bool = True,
               labels: Optional[Path] = None) -> FastAPI:
    labels = labels or labels_dir()
    out_root = out_root.resolve()
    store = JobStore(db_path or app_db_path())
    worker = Worker(store, out_root)
    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        if start_worker:
            worker.start()
        yield

    app = FastAPI(title="ReelForge", version=__version__, lifespan=lifespan)
    app.add_middleware(LocalEngineGuard)  # host/origin/CSRF checks + CORS for the hosted web app (security.py)
    app.state.store, app.state.worker = store, worker

    @app.exception_handler(ReelForgeError)
    async def _rf_error(_req: Request, exc: ReelForgeError) -> JSONResponse:
        return JSONResponse(status_code=400, content={"error": exc.to_dict()})

    def job_or_404(jid: str) -> dict[str, Any]:
        job = store.get(jid)
        if job is None:
            raise HTTPException(404, "job not found")
        return job

    def layout_of(job: dict[str, Any]) -> OutputLayout:
        if not job.get("out_dir"):
            raise ReelForgeError("This job has no output yet.", "Wait for the import stage to finish.")
        return OutputLayout(Path(job["out_dir"]))

    # ------------------------------------------------------------------ meta
    @app.get("/api/health")
    def health() -> dict[str, Any]:
        from ..doctor import find_premiere

        dev = detect_device()
        return {"version": __version__, "device": {"kind": dev.kind, "name": dev.name, "vram_gb": dev.vram_gb},
                "has_gpu": dev.has_gpu, "premiere": [v for _p, v in find_premiere()],
                "filmcraft": _filmcraft_installed(), "capcut": _capcut_installed(),
                "stages": stage_labels(), "out_root": str(out_root)}

    # ------------------------------------------------------------------ jobs
    @app.post("/api/jobs")
    async def create_job(path: str = Form(""), mode: str = Form("full"), inpaint: str = Form("auto"),
                         motion: str = Form("auto"), apply_motion: bool = Form(False), text_layers: bool = Form(True),
                         file: Optional[UploadFile] = File(None)) -> dict:
        source = path.strip().strip('"')
        if file is not None and file.filename:
            up = reelforge_home() / "uploads" / uuid.uuid4().hex[:8]
            up.mkdir(parents=True, exist_ok=True)
            dst = up / Path(file.filename).name
            with dst.open("wb") as f:
                while chunk := await file.read(1 << 20):
                    f.write(chunk)
            source = str(dst)
        if not source:
            raise ReelForgeError("No video given.", "Drop your downloaded reel (.mp4) or paste its file path.")
        check_video_file(Path(source))
        if mode not in ("fast", "full"):
            raise ReelForgeError(f"Unknown mode {mode!r}.", "Use fast or full.")
        inp = {"auto": None, "on": True, "true": True, "1": True, "off": False, "false": False, "0": False}.get(
            inpaint.strip().lower(), None)
        if inp and not detect_device().has_gpu:
            raise ReelForgeError("Inpainting needs a GPU and none was detected.", "Set text removal to Auto or Off.")
        opts = RunOptions(source=source, out_root=out_root, mode=mode, inpaint=inp,
                          motion=None if motion == "auto" else motion == "on", apply_motion=apply_motion,
                          text_layers=text_layers)
        jid = worker.submit(source, opts)
        return {"id": jid}

    @app.get("/api/jobs")
    def list_jobs() -> list[dict[str, Any]]:
        return [_public(j) for j in store.list()]

    @app.get("/api/jobs/{jid}")
    def get_job(jid: str) -> dict[str, Any]:
        job = job_or_404(jid)
        d = _public(job)
        d["progress"] = worker.progress.get(jid, {})
        if job["status"] == "done" and job.get("out_dir"):
            lay = OutputLayout(Path(job["out_dir"]))
            if lay.report_json.is_file():
                rep = json.loads(lay.report_json.read_text(encoding="utf-8"))
                d["report"] = {k: rep.get(k) for k in ("reconstructed", "not_reconstructed", "cut_beat_summary",
                                                       "premiere_import", "filmcraft_import", "filmcraft_status", "capcut",
                                                       "timeline_notes", "stages", "layers")}
            d["files"] = {k: (lay.root / v).is_file() for k, v in EXPORT_FILES.items()}
        return d

    @app.post("/api/jobs/{jid}/cancel")
    def cancel_job(jid: str) -> dict[str, bool]:
        job_or_404(jid)
        return {"ok": worker.cancel(jid)}

    @app.delete("/api/jobs/{jid}")
    def delete_job(jid: str) -> dict[str, bool]:
        job_or_404(jid)
        return {"ok": worker.delete(jid)}

    @app.get("/api/jobs/{jid}/events")
    async def events(jid: str, request: Request) -> StreamingResponse:
        job_or_404(jid)

        async def gen():
            last_seq, last_state = 0, ""
            while True:
                if await request.is_disconnected():
                    return
                job = store.get(jid)
                if job is None:
                    return
                state = json.dumps({"status": job["status"], "stages": job["stages"], "error": job.get("error"),
                                    "progress": worker.progress.get(jid, {}), "reel_id": job.get("reel_id")})
                if state != last_state:
                    last_state = state
                    yield f"event: state\ndata: {state}\n\n"
                for row in store.logs_after(jid, last_seq):
                    last_seq = row["seq"]
                    yield f"event: log\ndata: {json.dumps(row)}\n\n"
                if job["status"] in ("done", "failed", "cancelled"):
                    yield f"event: end\ndata: {json.dumps({'status': job['status']})}\n\n"
                    return
                await asyncio.sleep(0.4)

        return StreamingResponse(gen(), media_type="text/event-stream",
                                 headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})

    @app.get("/api/jobs/{jid}/logs")
    def job_logs(jid: str) -> list[dict[str, Any]]:
        job_or_404(jid)
        return store.logs_after(jid, 0)

    @app.get("/api/jobs/{jid}/file/{kind}")
    def job_file(jid: str, kind: str, download: bool = False) -> FileResponse:
        job = job_or_404(jid)
        if kind not in EXPORT_FILES:
            raise HTTPException(404, "unknown file kind")
        p = layout_of(job).root / EXPORT_FILES[kind]
        if not p.is_file():
            raise HTTPException(404, f"{EXPORT_FILES[kind]} was not produced for this job")
        return FileResponse(p, filename=p.name if download else None,
                            content_disposition_type="attachment" if download else "inline")

    @app.post("/api/jobs/{jid}/open-folder")
    def open_folder(jid: str) -> dict[str, bool]:
        root = layout_of(job_or_404(jid)).root
        if not root.is_dir():
            raise ReelForgeError("Output folder not found.", f"It was expected at {root}.")
        if sys.platform == "win32":
            os.startfile(root)  # type: ignore[attr-defined]
        elif sys.platform == "darwin":
            subprocess.Popen(["open", str(root)])
        else:
            subprocess.Popen(["xdg-open", str(root)])
        return {"ok": True}

    @app.post("/api/jobs/{jid}/open-filmcraft")
    def open_filmcraft(jid: str) -> dict[str, bool]:
        from ..writers.filmcraft import open_in_filmcraft

        proj = layout_of(job_or_404(jid)).root / EXPORT_FILES["filmcraft_project"]
        if not proj.is_file():
            raise ReelForgeError("No FilmCraft project for this job.",
                                 "Install FilmCraft, then press Save & regenerate in Review (or run the job again).")
        try:
            open_in_filmcraft(proj)
        except FileNotFoundError as exc:
            raise ReelForgeError(str(exc), "Install FilmCraft from https://github.com/storytold/filmcraft.") from exc
        return {"ok": True}

    @app.post("/api/jobs/{jid}/open-capcut")
    def open_capcut(jid: str) -> dict[str, Any]:
        """Install the job's CapCut draft (again) and start CapCut, where it is listed under Projects."""
        from ..writers.capcut import capcut_drafts_root, install_capcut_draft, launch_capcut

        drafts = sorted((layout_of(job_or_404(jid)).root / "exports" / "capcut").glob("*/draft_content.json"))
        if not drafts:
            raise ReelForgeError("No CapCut draft for this job.", "Press Save & regenerate in Review (or run the job again).")
        if capcut_drafts_root() is None:
            raise ReelForgeError("CapCut desktop not found.",
                                 "Install CapCut desktop and open it once, or download the draft zip and unzip it into "
                                 "CapCut's drafts folder.")
        dest = install_capcut_draft(drafts[0].parent)
        launch_capcut()
        return {"ok": True, "draft": dest.name}

    # ------------------------------------------------------------------ review (UI v2)
    @app.get("/api/jobs/{jid}/review")
    def review(jid: str) -> dict[str, Any]:
        job = job_or_404(jid)
        lay = layout_of(job)
        tl_path = lay.analysis / "timeline.json"
        if not tl_path.is_file():
            raise ReelForgeError("No timeline for this job yet.", "Wait for the job to finish.")

        def load(name: str) -> Any:
            p = lay.analysis / f"{name}.json"
            return json.loads(p.read_text(encoding="utf-8")) if p.is_file() else None

        rep = json.loads(lay.report_json.read_text(encoding="utf-8")) if lay.report_json.is_file() else {}
        return {"timeline": json.loads(tl_path.read_text(encoding="utf-8")), "cuts": load("cuts"),
                "beats": load("beats"), "ocr": load("ocr"), "transcript": load("transcript"), "probe": load("probe"),
                "textstyle": load("textstyle"), "layers": load("layers"), "motion": load("motion"),
                "corrections": Corrections.load(lay.corrections).model_dump(),
                "cut_beat_offsets": rep.get("cut_beat_offsets", []), "cut_beat_summary": rep.get("cut_beat_summary"),
                "files": {k: (lay.root / v).is_file() for k, v in EXPORT_FILES.items()}}

    @app.get("/api/jobs/{jid}/layer/{name}")
    def layer_image(jid: str, name: str) -> FileResponse:
        """An overlay cut-out (exports/layers/overlay_NN.png)."""
        if not re.fullmatch(r"overlay_\d{2,3}\.png", name):
            raise HTTPException(404, "no such layer image")
        p = layout_of(job_or_404(jid)).exports / "layers" / name
        if not p.is_file():
            raise HTTPException(404, "no such layer image")
        return FileResponse(p, media_type="image/png")

    @app.put("/api/jobs/{jid}/corrections")
    async def put_corrections(jid: str, request: Request) -> dict[str, bool]:
        lay = layout_of(job_or_404(jid))
        corr = Corrections.model_validate(await request.json())
        corr.save(lay.corrections)
        return {"ok": True}

    regen_lock = threading.Lock()

    @app.post("/api/jobs/{jid}/regenerate")
    def regen(jid: str) -> dict[str, Any]:
        lay = layout_of(job_or_404(jid))
        t0 = time.perf_counter()
        with regen_lock:
            res = regenerate(lay.root, write_labels_to=labels)
        return {"ok": True, "seconds": round(time.perf_counter() - t0, 2), "exports": res.exports,
                "cut_beat_summary": res.report.get("cut_beat_summary"),
                "labels": str(labels / f"{res.reel_id}.json")}

    # ------------------------------------------------------------------ static UI
    if (WEBUI / "index.html").is_file():
        app.mount("/assets", StaticFiles(directory=WEBUI / "assets"), name="assets")

        @app.get("/{path:path}", include_in_schema=False)
        def spa(path: str) -> FileResponse:
            f = (WEBUI / path).resolve()
            if path and WEBUI in f.parents and f.is_file():
                return FileResponse(f)
            return FileResponse(WEBUI / "index.html")
    else:
        @app.get("/", include_in_schema=False)
        def no_ui() -> JSONResponse:
            return JSONResponse({"error": {"code": "ui_not_built", "message": "The web UI has not been built.",
                                           "fix": "cd ui && npm ci && npm run build"}}, status_code=503)

    return app


def _public(job: dict[str, Any]) -> dict[str, Any]:
    d = {k: job.get(k) for k in ("id", "created", "started", "finished", "status", "source", "reel_id", "out_dir",
                                 "title", "duration", "device", "error", "stages")}
    d["options"] = {k: job["options"].get(k) for k in ("mode", "inpaint", "motion", "apply_motion", "text_layers")}
    d["has_thumb"] = bool(job.get("out_dir")) and (Path(job["out_dir"]) / "media" / "thumb.jpg").is_file()
    return d


def serve(port: int = 8765, open_browser: bool = True, out_root: Path = Path("out")) -> None:
    import uvicorn

    app = create_app(out_root)
    url = f"http://127.0.0.1:{port}/"
    if open_browser:
        threading.Timer(1.2, lambda: webbrowser.open(url)).start()
    log.info("ReelForge UI on %s (local only)", url)
    uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning")
