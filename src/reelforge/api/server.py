"""FastAPI app for `reelforge ui`. Binds 127.0.0.1 only. Thin layer over pipeline + jobs."""

from __future__ import annotations

import asyncio
import functools
import json
import re
import logging
import math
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

from fastapi.concurrency import run_in_threadpool
from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles

from .. import __version__, fetch
from ..corrections import Corrections
from ..device import detect_device
from ..errors import ReelForgeError
from ..ingest import check_video_file
from .security import LocalEngineGuard
from ..paths import OutputLayout, app_db_path, reelforge_home
from ..pipeline import RunOptions, regenerate
from ..editor import library, remake, taste, trainer, wishes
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
    "capcut_zip": "exports/capcut_draft.zip", "final": "final.mp4",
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
    from ..director import videos

    maker = videos.Maker(worker.busy)
    worker.hold = maker.busy
    worker.free = maker.after
    coach = trainer.Trainer(lambda: worker.busy() or maker.busy())
    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        if start_worker:
            worker.start()
            coach.thread.start()
        yield

    app = FastAPI(title="ReelForge", version=__version__, lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    app.add_middleware(LocalEngineGuard)  # host/origin/CSRF checks + CORS for the hosted web app (security.py)
    app.state.store, app.state.worker, app.state.coach = store, worker, coach
    app.state.leave = None  # serve() says how the app ends; as a part of something else it does not end itself

    @app.exception_handler(ReelForgeError)
    async def _rf_error(_req: Request, exc: ReelForgeError) -> JSONResponse:
        return JSONResponse(status_code=400, content={"error": exc.to_dict()})

    @app.exception_handler(json.JSONDecodeError)
    async def _not_json(_req: Request, _exc: json.JSONDecodeError) -> JSONResponse:
        return JSONResponse(status_code=400, content={"error": {"code": "bad_request", "message": "This request could not be read.", "fix": "Reload the page and try again."}})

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

    @app.post("/api/shutdown")
    def shutdown() -> dict[str, bool]:
        if app.state.leave is None:
            raise ReelForgeError("It cannot be shut down from here.", "Close the program that started it.")
        threading.Thread(target=app.state.leave, args=(maker, worker), name="leave", daemon=True).start()
        return {"ok": True}

    # ------------------------------------------------------------------ jobs
    @app.post("/api/jobs")
    async def create_job(path: str = Form(""), mode: str = Form("full"), inpaint: str = Form("auto"),
                         motion: str = Form("auto"), apply_motion: bool = Form(False), text_layers: bool = Form(True),
                         file: Optional[UploadFile] = File(None)) -> dict:
        source = path.strip().strip('"')
        if file is not None and file.filename:
            up = reelforge_home() / "uploads" / uuid.uuid4().hex[:8]
            up.mkdir(parents=True, exist_ok=True)
            source = str(await keep(file, up))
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
        have = store.list()
        ids = {j["id"] for j in have}
        return [_public(j) for j in have if j["options"].get("parent") not in ids]  # layers show inside their project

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
        job = job_or_404(jid)
        child = job["options"].get("layers_job")
        if child and store.get(child):
            worker.delete(child)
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

    @app.post("/api/jobs/{jid}/desktop")
    async def to_desktop(jid: str, request: Request) -> dict[str, str]:
        """The finished video into the folder Finished Reel on the desktop, under the name it has on the page."""
        from ..director import hand
        from ..editor import names

        job = job_or_404(jid)
        root = layout_of(job).root
        if job["options"].get("kind") != "remake" or not (root / "final.mp4").is_file() or job["status"] in ("queued", "running"):
            raise ReelForgeError("The video is not finished yet.", "Wait until it is done.")
        name = names.keep(root, str((await request.json()).get("name") or "")[:200]) or names.kept(root) or job.get("title") or "My reel"
        store.update(jid, title=name)
        return {"name": (await run_in_threadpool(hand.save, root / "final.mp4", name, hand.finished())).stem}

    @app.get("/api/jobs/{jid}/done")
    def what_goes(jid: str) -> dict[str, Any]:
        from ..editor import ending

        return ending.plan(job_or_404(jid), store.list())

    @app.post("/api/jobs/{jid}/done")
    async def reel_done(jid: str, request: Request) -> dict[str, int]:
        from ..editor import ending, names

        x = await request.json()
        if x.get("name") and job_or_404(jid).get("out_dir"):
            names.keep(layout_of(job_or_404(jid)).root, str(x["name"])[:200])
        return await run_in_threadpool(ending.finish, worker, job_or_404(jid), store.list(), x.get("save") is True, x.get("capcut") is True, x.get("originals") is True)

    @app.post("/api/jobs/{jid}/open-capcut")
    def open_capcut(jid: str) -> dict[str, Any]:
        """Install the job's CapCut draft (again) and start CapCut, where it is listed under Projects."""
        from ..writers.capcut import capcut_drafts_root, install_capcut_draft, launch_capcut

        from ..writers.capcut import capcut_running

        job = job_or_404(jid)
        if job["options"].get("kind") == "remake":
            made = remake.draft_of(layout_of(job).root)
            if capcut_running() and made:  # CapCut rewrites its project list when it closes
                raise ReelForgeError("CapCut is open.", "Close CapCut, then press the button again.")
            drafts = [made / "draft_content.json"] if made else []
        else:
            drafts = sorted((layout_of(job).root / "exports" / "capcut").glob("*/draft_content.json"))
        if not drafts:
            raise ReelForgeError("No CapCut draft for this job.", "Press Save & regenerate in Review (or run the job again).")
        if capcut_drafts_root() is None:
            raise ReelForgeError("CapCut desktop not found.",
                                 "Install CapCut desktop and open it once, or download the draft zip and unzip it into "
                                 "CapCut's drafts folder.")
        dest = install_capcut_draft(drafts[0].parent)
        launch_capcut()
        return {"ok": True, "draft": dest.name}

    # ------------------------------------------------------------------ the personal editor
    async def keep(up: UploadFile, folder: Path) -> Path:
        name = Path(re.sub(r'[<>:"|?*\x00-\x1f]', "_", Path(up.filename or "video.mp4").name))
        dst, n = folder / name, 2
        while dst.exists():
            dst = folder / f"{name.stem} ({n}){name.suffix}"
            n += 1
        tmp = dst.with_name(f"{dst.name}.{uuid.uuid4().hex[:6]}.part")
        try:
            with tmp.open("wb") as f:
                while chunk := await up.read(1 << 20):
                    f.write(chunk)
            tmp.replace(dst)
        finally:
            tmp.unlink(missing_ok=True)  # it broke off: half a video is of no use
        return dst

    @app.get("/api/clips")
    def list_clips() -> list[dict[str, Any]]:
        return [{"id": k, "name": p.name, "mb": round(p.stat().st_size / 1e6, 1), "removable": library.home() in p.parents, **library.pref_of(p)}
                for k, p in library.clips().items()]

    @app.post("/api/clips/{cid}/prefs")
    async def clip_prefs(cid: str, request: Request) -> dict[str, Any]:
        b = await request.json()
        kw = {k: bool(b[k]) for k in ("fav", "never") if k in b}
        if isinstance(b.get("tags"), list):
            kw["tags"] = b["tags"]
        return library.set_pref(clip_or_404(cid), **kw)

    @app.post("/api/clips")
    async def add_clips(files: list[UploadFile] = File(...)) -> dict[str, Any]:
        ids = []
        for up in files:
            if Path(up.filename or "").suffix.lower() not in library.VIDEO:
                raise ReelForgeError(f"{up.filename} is not a video.", "Use .mp4 or .mov clips.")
            p = await keep(up, library.home())
            try:
                check_video_file(p)
            except ReelForgeError:
                p.unlink(missing_ok=True)
                raise
            ids.append(library.clip_id(p))
        return {"ids": ids}

    def clip_or_404(cid: str) -> Path:
        p = library.clips().get(cid)
        if p is None:
            raise HTTPException(404, "no such clip")
        return p

    @app.delete("/api/clips/{cid}")
    def drop_clip(cid: str) -> dict[str, bool]:
        p = clip_or_404(cid)
        if library.home() not in p.parents:
            raise ReelForgeError("This clip is in your own folder.", "Delete it there.")
        p.unlink()
        return {"ok": True}

    @app.get("/api/clips/{cid}/preview")
    def clip_preview(cid: str) -> FileResponse:
        return FileResponse(library.preview(cid, clip_or_404(cid)), media_type="video/mp4")

    @app.get("/api/clips/{cid}/thumb")
    def clip_thumb(cid: str) -> FileResponse:
        return FileResponse(library.thumb(cid, clip_or_404(cid)))

    @app.post("/api/remake")
    async def make_remake(path: str = Form(""), name: str = Form(""), url: str = Form(""), file: Optional[UploadFile] = File(None)) -> dict:
        """Take a reel apart. Editing it is a second step (/edit). url: a link to the reel instead of the file."""
        source = path.strip().strip('"')
        if url.strip():
            up = reelforge_home() / "uploads" / uuid.uuid4().hex[:8]
            source = str(await asyncio.to_thread(fetch.get, url, up))
        if file is not None and file.filename:
            up = reelforge_home() / "uploads" / uuid.uuid4().hex[:8]
            up.mkdir(parents=True, exist_ok=True)
            source = str(await keep(file, up))
        if not source:
            raise ReelForgeError("No reel given.", "Drop the reel you want to recreate.")
        check_video_file(Path(source))
        clean = re.sub(r'[<>:"/\\|?*]', "", name).strip(" .")[:60] or Path(source).stem
        return {"id": worker.submit_remake(remake.RemakeOptions(source, out_root, name=clean))}

    @app.get("/api/jobs/{jid}/shotlist")
    def get_shotlist(jid: str) -> dict[str, Any]:
        return remake.shot_list(layout_of(job_or_404(jid)).root)

    def place_of(shots: list[dict], fps: float, shot: Any) -> tuple[int, float]:
        """(the shot, its seconds)"""
        try:
            i = int(shot)
        except (TypeError, ValueError):
            i = -1
        if not 0 <= i < len(shots):
            raise ReelForgeError("This shot is not in the reel.", "Reload the page.")
        return i, (shots[i]["b"] - shots[i]["a"]) / fps

    def shots_of(jid: str) -> tuple[list[dict], float]:
        root = layout_of(job_or_404(jid)).root
        return remake.load_study(root)["shots"], remake.ProbeResult.model_validate_json((root / "analysis" / "probe.json").read_text(encoding="utf-8")).fps

    placing = threading.Lock()

    @app.get("/api/jobs/{jid}/place")
    def place(jid: str, shot: int, clip: str, best: bool = False) -> dict[str, Any]:
        """How long the clip is, and with best: which part of it suits this shot. at: the moment of the clip for every frame, when the user
        does in it what is done in the reel."""
        from ..editor import vision

        shots, fps = shots_of(jid)
        i, need = place_of(shots, fps, shot)
        p = clip_or_404(clip)
        long = vision.size_of(p)[2]
        remake.fits(long, need)
        if not best:
            return {"seconds": long, "start": 0.0, "at": []}
        with placing:  # one at a time: it takes the graphics card
            at = remake.followed(layout_of(job_or_404(jid)).root, shots[i], clip, p, long, fps) or []
            return {"seconds": long, "start": at[0] if at else remake.moments(shots[i], str(p), library.look(clip, p), None, fps)[0]["t"], "at": at}

    @app.get("/api/jobs/{jid}/ref/{ms}")
    def ref_still(jid: str, ms: int) -> FileResponse:
        """A frame of the reference, without its bars."""
        from ..ffmpeg import ffmpeg as ff

        root = layout_of(job_or_404(jid)).root
        out = root / "stills" / f"{ms}.jpg"
        if not out.is_file():
            x, y, w, h = remake.load_study(root)["pic"]
            out.parent.mkdir(parents=True, exist_ok=True)
            ff(["-ss", f"{max(0, ms) / 1000:.3f}", "-i", str(root / "media" / "source.mp4"), "-frames:v", "1", "-vf",
                f"crop=iw*{w}:ih*{h}:iw*{x}:ih*{y},scale=360:-2", str(out)], what="still")
        return FileResponse(out)

    @app.get("/api/jobs/{jid}/judge")
    def job_judge(jid: str) -> dict[str, Any]:
        root = layout_of(job_or_404(jid)).root
        if not (root / "plan.json").is_file() or not (root / "final.mp4").is_file():
            raise HTTPException(404, "no edit yet")
        return card(judged(root, remake.load_plan(root), root / "final.mp4", root / "judge.json"))

    @app.get("/api/jobs/{jid}/edit-still/{ms}")
    def edit_still(jid: str, ms: int) -> FileResponse:
        root = layout_of(job_or_404(jid)).root
        f = root / "final.mp4"
        if not f.is_file():
            raise HTTPException(404, "no edit yet")
        return still(f, ms, root / "stills" / f"e{int(f.stat().st_mtime)}-{ms}.jpg")

    @app.post("/api/jobs/{jid}/edit")
    async def start_edit(jid: str, request: Request) -> dict[str, bool]:
        job = job_or_404(jid)
        remake.load_study(layout_of(job).root)
        if not library.clips():
            raise ReelForgeError("You have no clips yet.", "Add some of your own videos first.")
        b = await request.json()
        slots = None
        if isinstance(b.get("slots"), dict):
            shots, fps = shots_of(jid)
            slots = {}
            for k, q in b["slots"].items():
                i, _ = place_of(shots, fps, k)
                clip_or_404(str(q["clip"]))
                at = q.get("start")
                slots[str(i)] = {"clip": str(q["clip"]), "start": max(0.0, float(at)) if isinstance(at, (int, float)) and math.isfinite(at) else None}
                if isinstance(q.get("follow"), bool):  # the clip does what the reel does, or it begins where the user put it
                    slots[str(i)]["follow"] = q["follow"]
            if not slots:
                raise ReelForgeError("None of your clips is on the timeline.", "Click a shot and put a clip on it.")
        worker.again(jid, phase="edit", slots=slots, clips=[str(x) for x in b.get("clips", [])], **{k: None if b.get(k) is None else bool(b[k]) for k in ("effects", "captions")},
                     sound=b["sound"] if b.get("sound") in ("mine", "reel") else "",
                     assign={str(k): [str(x) for x in v] for k, v in (b.get("assign") or {}).items()})
        return {"ok": True}

    @app.post("/api/jobs/{jid}/retry")
    def retry(jid: str) -> dict[str, bool]:
        """Do the step that stopped again."""
        job_or_404(jid)
        worker.again(jid)
        return {"ok": True}

    @app.post("/api/jobs/{jid}/layers")
    async def start_layers(jid: str, request: Request) -> dict[str, str]:
        """Separate the project's reel into layers: a job of its own, kept with the project."""
        job = job_or_404(jid)
        if job["options"].get("kind") != "remake":
            raise ReelForgeError("This project is already its layers.", "")
        old = job["options"].get("layers_job")
        if old and store.get(old):
            return {"id": old}
        if not Path(job["source"]).is_file():
            raise ReelForgeError("The reel's file is gone.", "Drop the reel in again.")
        b = await request.json()
        child = worker.submit(job["source"], RunOptions(source=job["source"], out_root=out_root, inpaint=bool(b.get("remove_text"))),
                              parent=jid)
        store.set_option(jid, layers_job=child)
        return {"id": child}

    preview_lock = threading.Lock()

    @app.get("/api/jobs/{jid}/preview/{which}")
    def preview(jid: str, which: str) -> FileResponse:
        """The reel or the edit, made small and with a key frame every few pictures: moving through it is instant."""
        from ..ffmpeg import ffmpeg as ff

        root = layout_of(job_or_404(jid)).root
        src = {"source": root / "media" / "source.mp4", "final": root / "final.mp4"}.get(which)
        if src is None or not src.is_file():
            raise HTTPException(404, "no such video")
        out = root / "stills" / f"{which}-{src.stat().st_mtime_ns}.mp4"
        with preview_lock:
            if not out.is_file():
                out.parent.mkdir(parents=True, exist_ok=True)
                for old in out.parent.glob(f"{which}-*.mp4"):
                    try:
                        old.unlink()
                    except OSError:  # still being watched
                        pass
                tmp = out.with_suffix(".part.mp4")
                ff(["-i", str(src), "-vf", "scale='min(1280,iw)':'min(1280,ih)':force_original_aspect_ratio=decrease:force_divisible_by=2",
                    "-c:v", "libx264", "-preset", "veryfast", "-crf", "22", "-g", "3", "-bf", "0", "-pix_fmt", "yuv420p", "-c:a", "aac",
                    "-movflags", "+faststart", str(tmp)], what="preview")
                tmp.replace(out)
        return FileResponse(out, media_type="video/mp4")

    @app.post("/api/jobs/{jid}/adopt")
    def adopt(jid: str) -> dict[str, str]:
        """Make a project of a reel that has only been taken apart, keeping its layers."""
        job = job_or_404(jid)
        if job["options"].get("kind") == "remake":
            return {"id": jid}
        media = Path(job["out_dir"] or "") / "media" / "source.mp4"
        src = Path(job["source"]) if Path(job["source"]).is_file() else media
        if not src.is_file():
            raise ReelForgeError("The reel's file is gone.", "Add the reel again.")
        new = worker.submit_remake(remake.RemakeOptions(str(src), out_root, name=job.get("title") or src.stem))
        store.set_option(new, layers_job=jid)
        store.set_option(jid, parent=new)
        return {"id": new}

    @app.post("/api/jobs/{jid}/verdict")
    async def verdict(jid: str, request: Request) -> dict[str, Any]:
        job = job_or_404(jid)
        b = await request.json()
        v = {k: int(x) for k, x in (b.get("verdict") or {}).items() if k in ("zooms", "transitions", "text", "effects", "clips")}
        return {"learned": taste.learn_verdict(remake.load_plan(layout_of(job).root), v, str(b.get("note") or ""),
                                               job.get("title") or job["options"].get("name", ""))}

    # ---- changes in the user's own words
    @app.post("/api/jobs/{jid}/ask")
    async def ask(jid: str, request: Request) -> dict[str, Any]:
        job = job_or_404(jid)
        text = str((await request.json()).get("text") or "").strip()[:600]
        if not text:
            raise ReelForgeError("Write what you want changed first.", "")
        root = layout_of(job).root
        busy = job["status"] in ("queued", "running")
        if not busy and not (root / "plan.json").is_file():
            raise ReelForgeError("There is no edit yet.", "Add your clips and make the edit first. Then say what should be different.")
        wishes.ask(root, text)
        if not busy:
            worker.again(jid, phase="ask")
        return {"waiting": busy}

    @app.get("/api/jobs/{jid}/asks")
    def get_asks(jid: str) -> list[dict[str, Any]]:
        """What was asked for, and what came of it."""
        return wishes.asks(layout_of(job_or_404(jid)).root)

    @app.post("/api/jobs/{jid}/undo")
    def undo_edit(jid: str) -> dict[str, bool]:
        job = job_or_404(jid)
        if job["status"] in ("queued", "running"):
            raise ReelForgeError("This reel is still being edited.", "Wait until it is done.")
        if not remake.undo(layout_of(job).root):
            raise ReelForgeError("There is nothing to take back.", "")
        worker.again(jid, phase="render")
        return {"ok": True}

    @app.get("/api/jobs/{jid}/texts")
    def get_texts(jid: str) -> list[dict[str, Any]]:
        """The texts that stand on the reel, as they will be written on the edit."""
        return remake.texts_read(layout_of(job_or_404(jid)).root)

    @app.get("/api/jobs/{jid}/picture/{pid}")
    def get_picture(jid: str, pid: str) -> FileResponse:
        """A picture that stands on the reel, cut out."""
        root = layout_of(job_or_404(jid)).root
        f = next((Path(d["img"]) for d in remake.texts_read(root, False) if d["id"] == pid and d.get("img")), None)
        if f is None or not f.is_file():
            raise HTTPException(404, "no such picture")
        return FileResponse(f)

    @app.put("/api/jobs/{jid}/texts")
    async def put_texts(jid: str, request: Request) -> dict[str, bool]:
        """texts: [{id, t}]; one that is left out is not written; one without an id is new."""
        job = job_or_404(jid)
        root = layout_of(job).root
        remake.set_texts(root, (await request.json()).get("texts") or [])
        return {"ok": True}

    @app.get("/api/memory")
    def get_memory() -> list[dict[str, Any]]:
        return [{k: r[k] for k in ("id", "when", "say")} for r in taste.load()["rules"][::-1]]

    @app.delete("/api/memory/{mid}")
    def drop_memory(mid: str) -> dict[str, bool]:
        return {"ok": taste.drop_rule(mid)}

    # ---- train the model
    @app.get("/api/training")
    def get_training() -> dict[str, Any]:
        from ..director import both, fresh

        old, p = fresh.old("copier"), coach.public()
        names = {q.name: both.id_of(q) for q in trainer.reels()}
        for r in p["reels"]:
            r["old"] = r["name"] in old
            r["id"] = names.get(r["name"])
        return {**p, "clips": len(library.clips()), "links": links.public()}

    @app.post("/api/training/reels")
    async def add_training(files: list[UploadFile] = File(...)) -> dict[str, int]:
        """Example reels for both tools."""
        from ..director import both

        folder = trainer.home() / "incoming"
        folder.mkdir(parents=True, exist_ok=True)
        for up in files:
            if Path(up.filename or "").suffix.lower() not in trainer.VIDEO:
                raise ReelForgeError(f"{up.filename} is not a video.", "Use .mp4 or .mov reels.")
            p = await keep(up, folder)
            try:
                check_video_file(p)
                await run_in_threadpool(both.give, p)
            except ReelForgeError:
                p.unlink(missing_ok=True)
                raise
        coach.wake.set()
        return {"added": len(files)}

    @app.get("/api/training/reels/{name}/thumb")
    def training_thumb(name: str) -> FileResponse:
        """A small picture of a reel it trains on, from a second into it."""
        from ..ffmpeg import thumbnail

        p = next((q for q in trainer.reels() if q.name == name), None)
        if p is None:
            raise HTTPException(404, "no such reel")
        out = trainer.home() / "thumbs" / f"{trainer.result(p).stem}.jpg"
        if not out.is_file():
            thumbnail(p, out, at=1.0)
        return FileResponse(out, media_type="image/jpeg")

    @app.get("/api/training/reels/{name}/{which}")
    def training_video(name: str, which: str) -> FileResponse:
        """A reel it trains on, or its own edit of it."""
        p = next((q for q in trainer.reels() if q.name == name), None)
        f = {"reel": p, "result": trainer.result(p)}.get(which) if p else None
        if f is None or not f.is_file():
            raise HTTPException(404, "no such video")
        return FileResponse(f, media_type="video/mp4")

    judge_lock = threading.Lock()

    def judged(root: Path, E: dict, video: Path, cache: Path) -> dict:
        """The Judge's report for an edit, made once per video."""
        from ..judge import run

        if cache.is_file() and cache.stat().st_mtime >= video.stat().st_mtime:
            try:
                return json.loads(cache.read_text(encoding="utf-8"))
            except ValueError:
                pass
        with judge_lock:
            got = run.judge(root, E, video)
            cache.write_text(json.dumps(got, ensure_ascii=False, default=str), encoding="utf-8")
        return got

    def card(J: dict) -> dict:
        """What the page shows of a report."""
        keep = ("kind", "where", "at", "say", "severity", "reel", "edit")
        return {"match": J["match"], "scores": J["scores"], "cant": J.get("cant", []),
                "findings": [{k: f.get(k) for k in keep} | {"fixable": f.get("fix") is not None} for f in J["findings"][:40]]}

    def training_edit(name: str) -> tuple[Path, Path, dict, Path]:
        p = next((q for q in trainer.reels() if q.name == name), None)
        if p is None or not trainer.result(p).is_file() or not trainer.result(p).with_suffix(".json").is_file():
            raise HTTPException(404, "no edit of this reel yet")
        E = json.loads(trainer.result(p).with_suffix(".json").read_text(encoding="utf-8"))
        root = Path(E["song"]).parents[1]  # the reel's work folder: .../work/<reel>/stems/original.wav
        if not (root / "analysis" / "study.json").is_file():
            raise HTTPException(404, "the reel's analysis is gone")
        return p, root, E, trainer.result(p)

    @app.get("/api/training/judge/{name}")
    def training_judge(name: str) -> dict[str, Any]:
        p, root, E, video = training_edit(name)
        return card(judged(root, E, video, trainer.result(p).with_suffix(".card.json")))

    def still(video: Path, ms: int, out: Path, pic=None) -> FileResponse:
        from ..ffmpeg import ffmpeg as ff

        if not out.is_file():
            out.parent.mkdir(parents=True, exist_ok=True)
            crop = f"crop=iw*{pic[2]}:ih*{pic[3]}:iw*{pic[0]}:ih*{pic[1]}," if pic else ""
            ff(["-ss", f"{max(0, ms) / 1000:.3f}", "-i", str(video), "-frames:v", "1", "-vf", f"{crop}scale=480:-2", str(out)], what="still")
        return FileResponse(out, media_type="image/jpeg")

    @app.get("/api/training/still/{name}/{side}/{ms}")
    def training_still(name: str, side: str, ms: int) -> FileResponse:
        p, root, E, video = training_edit(name)
        if side not in ("reel", "edit"):
            raise HTTPException(404, "no such side")
        tag = trainer.result(p).stem
        if side == "reel":
            return still(root / "media" / "source.mp4", ms, trainer.home() / "stills" / f"{tag}-r-{ms}.jpg", remake.load_study(root)["pic"])
        v = int(video.stat().st_mtime)
        return still(video, ms, trainer.home() / "stills" / f"{tag}-e{v}-{ms}.jpg")

    @app.post("/api/training/reels/{name}/verdict")
    async def judge_training(name: str, request: Request) -> dict[str, Any]:
        b = await request.json()
        try:
            said = coach.judge(name, bool(b.get("good")), [str(x) for x in b.get("parts") or []], str(b.get("note") or "")[:1000])
        except FileNotFoundError:
            raise HTTPException(404, "no edit of this reel yet") from None
        return {"learned": said}

    @app.delete("/api/training/reels/{name}")
    def drop_training(name: str) -> dict[str, bool]:
        if not coach.remove(name):
            raise ReelForgeError("It is training on this reel right now.", "Pause training first.")
        from ..director import fresh

        fresh.show({"copier": [name]})  # another reel may get this name later
        return {"ok": True}

    def arrived(p: Path) -> None:  # a reel from a link: checked, then given to training
        from ..director import both

        try:
            check_video_file(p)
        except ReelForgeError:
            p.unlink(missing_ok=True)
            raise
        both.give(p)
        coach.wake.set()

    links = fetch.Queue(trainer.home() / "incoming", arrived)

    @app.post("/api/training/links")
    async def add_links(request: Request) -> dict[str, int]:
        return {"added": links.add(str((await request.json()).get("text") or "")[:20000])}

    @app.get("/api/settings")
    def get_settings() -> dict[str, Any]:
        return fetch.settings()

    @app.post("/api/settings")
    async def set_settings(request: Request) -> dict[str, Any]:
        b = await request.json()
        return fetch.save_settings(**{k: bool(v) for k, v in b.items()})

    @app.get("/api/backups")
    def get_backups() -> dict[str, Any]:
        from ..editor import backups

        return {"days": backups.listing()}

    @app.post("/api/backups/{name}/restore")
    def restore_backup(name: str) -> dict[str, bool]:
        from ..editor import backups

        try:
            backups.restore(name)
        except FileNotFoundError:
            raise HTTPException(404, "no such copy") from None
        return {"ok": True}

    @app.post("/api/training/again")
    async def train_again(request: Request) -> dict[str, int]:
        """reels: their names, or nothing for all. loops: exactly so many, or nothing for two to three by itself."""
        b = await request.json()
        from ..director.routes import loops_asked

        from ..director import fresh

        names = [str(x) for x in b["reels"]] if isinstance(b.get("reels"), list) else None
        fresh.show({"copier": names if names is not None else list(fresh.old("copier"))})
        n = coach.again(names, loops_asked(b))
        coach.pause(False)
        return {"reels": n}

    @app.post("/api/training/pause")
    async def pause_training(request: Request) -> dict[str, bool]:
        coach.pause(bool((await request.json()).get("on")))
        return {"ok": True}

    # ---- the reel in pieces
    @app.get("/api/jobs/{jid}/parts")
    def get_parts(jid: str) -> dict[str, Any]:
        root = layout_of(job_or_404(jid)).root
        words = remake.captions_read(root)
        return {"words": words, "sounds": [k for k in ("vocals", "music", "drums", "bass", "other") if (root / "stems" / f"{k}.wav").is_file()]}

    @app.get("/api/jobs/{jid}/plan")
    def get_plan(jid: str) -> dict[str, Any]:
        root = layout_of(job_or_404(jid)).root
        E = remake.load_plan(root)
        if all(Path(o["src"]).is_file() for q in E["shots"] for o in q.get("options", [])):
            warm(jid, root, E)
        shots = []
        for i, s in enumerate(E["shots"]):
            now = next((k for k, o in enumerate(s.get("options", [])) if o["src"] == s["src"] and o["t"] == s["t"]), None)
            shots.append({"i": i, "start": E["shots"][i - 1]["end"] / E["fps"] if i else 0, "end": s["end"] / E["fps"], "option": now,
                          "clip": Path(s["src"]).name, "reel": bool(s.get("reel")), "options": [Path(o["src"]).name for o in s.get("options", [])],
                          "tr": s.get("tr"), "zoom": s.get("zoom_kind", "reference"), "fx": s["fx"][0][0] if s.get("fx") else None,
                          "speed": "fixed" if s.get("native") else "ramp" if s.get("ramp") is not None else "normal"})
        return {"marks": E.get("marks"), "has": trainer.features(E), "shots": shots, "texts": [{"id": d["id"], "t": d["t"], "img": bool(d.get("img")), "start": d["a"], "end": d["b"]} for d in E.get("texts", [])],
                "voice": bool(E.get("voice")), "undo": any((root / "before").glob("*.json")), "transitions": remake.TRANSITIONS, "effects": remake.EFFECTS,
                "words": [{"i": k, "t": w["t"], "start": w["a"] / E["fps"], "end": w["b"] / E["fps"], "behind": bool(w.get("behind"))}
                          for k, w in enumerate(E["words"])]}

    def still_of(root: Path, E: dict, i: int, k: int) -> Path:
        import hashlib

        from ..ffmpeg import ffmpeg as ff

        s = E["shots"][i]
        o = (s.get("options") or [s])[k]
        w, h = E["pic"][2:]
        cx, cy, cw = o["crop"]
        ch = int(cw * h / w) // 2 * 2
        out = root / "stills" / (hashlib.sha1(json.dumps([o["src"], o["t"], o["crop"], w, h]).encode()).hexdigest()[:16] + ".jpg")
        if not out.is_file():
            out.parent.mkdir(parents=True, exist_ok=True)
            tmp = out.with_name(f"{out.stem}-{uuid.uuid4().hex[:6]}.jpg")
            ff(["-ss", f"{o['t'] + .2:.2f}", "-i", o["src"], "-frames:v", "1", "-vf",
                f"crop={cw}:{ch}:{int(cx - cw / 2)}:{int(cy - ch / 2)},scale=240:-2,eq=gamma=1.15", str(tmp)], what="still")
            tmp.replace(out)
        return out

    warming: set[str] = set()

    def warm(jid: str, root: Path, E: dict) -> None:
        if jid in warming:
            return
        warming.add(jid)

        def work() -> None:
            try:
                for k in range(8):
                    for i, q in enumerate(E["shots"]):
                        if k < len(q.get("options") or [q]):
                            still_of(root, E, i, k)
            except Exception as exc:  # only pictures: they are made again when asked for
                log.info("stills: %s", exc)
            finally:
                warming.discard(jid)

        threading.Thread(target=work, daemon=True).start()

    @app.get("/api/jobs/{jid}/shot/{i}/{k}")
    def shot_still(jid: str, i: int, k: int) -> FileResponse:
        """What option k of shot i looks like."""
        root = layout_of(job_or_404(jid)).root
        try:
            return FileResponse(still_of(root, remake.load_plan(root), i, k))
        except IndexError:
            raise HTTPException(404, "no such shot") from None

    @app.put("/api/jobs/{jid}/plan")
    async def put_plan(jid: str, request: Request) -> dict[str, bool]:
        job = job_or_404(jid)
        if job["status"] in ("queued", "running"):
            raise ReelForgeError("This reel is still being edited.", "Wait until it is done.")
        root = layout_of(job).root
        body = await request.json()
        try:
            shots, words = body.get("shots", []), body.get("words", [])
            E = remake.edit_plan(remake.load_plan(root), shots, words)
            if isinstance(body.get("texts"), list):
                E["texts"] = remake.with_texts(E.get("texts", []), body["texts"], E)
            taste.learn_changes(remake.load_plan(root), shots, words)
        except (IndexError, KeyError, TypeError, ValueError) as exc:
            raise ReelForgeError("That change does not fit this edit.", "Reload the page and try again.") from exc
        remake.save_plan(root, E)
        worker.again(jid, phase="render")
        return {"ok": True}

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

    from ..director import routes as director

    director.add(app, keep, maker, worker, coach)

    # ------------------------------------------------------------------ static UI
    if (WEBUI / "index.html").is_file():
        app.mount("/assets", StaticFiles(directory=WEBUI / "assets"), name="assets")

        @app.get("/{path:path}", include_in_schema=False)
        def spa(path: str) -> FileResponse:
            f = (WEBUI / path).resolve()
            if path and WEBUI in f.parents and f.is_file():
                return FileResponse(f)
            return FileResponse(WEBUI / "index.html", headers={"Cache-Control": "no-cache"})  # after an update, never the old page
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
    d["kind"] = job["options"].get("kind", "rebuild")
    if d["kind"] == "remake":
        d["layers_job"] = job["options"].get("layers_job")
        d["phase"] = job["options"].get("phase", "study")
        d["labels"] = [{"key": k, "label": remake.LABELS[k]} for k in remake.PHASES[d["phase"]]]
        d["edited"] = bool(job.get("out_dir")) and (Path(job["out_dir"]) / "final.mp4").is_file()
        d["title"] = job.get("title") or job["options"].get("name")
    d["has_thumb"] = bool(job.get("out_dir")) and (Path(job["out_dir"]) / "media" / "thumb.jpg").is_file()
    return d


def serve(port: int = 8765, open_browser: bool = True, out_root: Path = Path("out")) -> None:
    import uvicorn

    from .. import speed
    from .off import leave

    speed.keep()
    app = create_app(out_root)
    app.state.leave = leave
    url = f"http://127.0.0.1:{port}/"
    if open_browser:
        threading.Timer(1.2, lambda: webbrowser.open(url)).start()
    # a browser that stops loading a video closes the line; Windows reports that as an error, and it would bury the real ones
    logging.getLogger("asyncio").addFilter(lambda r: not (r.exc_info and isinstance(r.exc_info[1], (ConnectionResetError, ConnectionAbortedError))))
    log.info("ReelForge UI on %s (local only)", url)
    uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning")
