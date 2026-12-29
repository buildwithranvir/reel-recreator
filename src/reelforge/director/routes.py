"""The REEL EDITOR section of the app, as addresses under /api/director."""
from __future__ import annotations

import threading
from pathlib import Path
from typing import Any, Awaitable, Callable

from fastapi import FastAPI, File, HTTPException, Request, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse

from .. import fetch
from ..errors import ReelForgeError
from ..ingest import VIDEO_EXTS
from . import done, fresh, learn, live, shelf, train, videos

LONGEST = 3 * 3600  # seconds: creators' videos are long
SHELVES = {"clips": shelf.CLIPS, "creators": shelf.CREATORS, "reels": shelf.REELS}


def loops_asked(b: dict) -> int | None:
    n = b.get("loops")
    if n is None:
        return None
    if isinstance(n, bool) or not isinstance(n, int) or not 1 <= n <= 10:
        raise ReelForgeError("Choose 1 to 10 loops, or Auto.")
    return n


def add(app: FastAPI, keep: Callable[[UploadFile, Path], Awaitable[Path]], maker: videos.Maker, worker: Any = None, coach: Any = None) -> None:
    shelf.CREATORS.rest = shelf.REELS.rest = lambda: maker.busy() or maker.other()
    queues = {"creators": fetch.Queue(shelf.home() / "incoming", lambda p: _arrived(shelf.CREATORS, p), longest=LONGEST, most=1280),
              "reels": fetch.Queue(shelf.home() / "incoming-reels", lambda p: _arrived(shelf.REELS, p), most=1280)}
    linked = lambda: [i | {"to": k} for k, q in queues.items() for i in q.public()]
    window = threading.Lock()
    maker.learner.start()  # when it was on the last time

    def _arrived(s: shelf.Shelf, p: Path) -> None:
        dst = s.folder / p.name
        p.replace(dst)
        s.add(dst, fetch.TITLES.pop(p.name, ""))
        maker.learner.wake.set()

    def which(name: str) -> shelf.Shelf:
        if name not in SHELVES:
            raise HTTPException(404, "no such list")
        return SHELVES[name]

    def paused(do: Callable[[], Any], then: bool = False) -> None:
        """Do something to what Gemma has learned while it rests: it must not write its own count over the new one."""
        was = maker.learner.on()
        maker.learner.switch(False)
        maker.learner.wait()
        try:
            do()
        finally:
            maker.learner.switch(was or then)

    @app.get("/api/director")
    def everything() -> dict[str, Any]:
        for s in SHELVES.values():
            if any(x["state"] == "new" or s.learn and "style" not in x for x in s.items()):
                s.look()
        lists = {k: s.public(maker.using() if k == "clips" else None) for k, s in SHELVES.items()}
        done = {c["id"] for s in (shelf.CREATORS, shelf.REELS) for c in s.items() if learn.studied(c)}
        for x in [*lists["creators"], *lists["reels"]]:
            x["learned"] = x["id"] in done
        far = train.table(shelf.liked())
        for x in [*lists["creators"], *lists["reels"]]:
            x["training"] = far.get(x["id"])
        for k in ("creators", "reels"):
            old = fresh.old(k)
            for x in lists[k]:
                x["old"] = x["id"] in old
        return lists | {"fresh": bool(fresh.read()), "links": linked(), "brand": shelf.brand(), "videos": maker.public(), "learning": maker.learner.public(), "outside": live.outside()}

    @app.post("/api/director/fresh")
    async def start_fresh(request: Request) -> dict[str, bool]:
        """on: put videos away, all of them or only which: {creators, reels, copier}. end: and train on them no more.
        Off: show everything again. Nothing is deleted either way."""
        b = await request.json()
        on, end = b.get("on") is True, b.get("end") is True
        which = {k: [str(x) for x in v] for k, v in b["which"].items() if k in fresh.KINDS and isinstance(v, list)} if isinstance(b.get("which"), dict) else None

        def go() -> None:
            if not on:
                return fresh.show()
            new = fresh.put(which)
            if end:
                away = which if which is not None else fresh.read()
                if coach:
                    coach.end(list(away.get("copier") or ()))
                paused(lambda: fresh.end(away), then=which is None)
                if coach and which is None:
                    coach.pause(False)  # nothing is left to do, and what is added next begins by itself
            return None
        await run_in_threadpool(go)
        live.forget("training")
        return {"on": on}

    @app.get("/api/director/helpers")
    def helpers() -> dict[str, Any]:
        return videos.helpers()

    @app.get("/api/director/live")
    def going_on() -> dict[str, Any]:
        """What runs at this moment, for the page to ask every second."""
        d = live.public(maker, worker, coach) | {"training": live.training(maker.learner, coach)}
        for i, it in enumerate(linked()):
            if it["state"] == "getting":
                d["jobs"].append(live._job(f"link-{i}", "Reel from a link" if it["to"] == "reels" else "Creator’s video from a link", None, what="Downloading it", detail=it.get("name") or it["url"], by="This app"))
        return d

    @app.get("/api/director/beat.wav")
    def beat() -> FileResponse:
        return FileResponse(maker.beat(), media_type="audio/wav", headers={"cache-control": "no-store"})

    @app.post("/api/director/learning")
    async def learning(request: Request) -> dict[str, Any]:
        """Studying and practising while the computer is free: on or off."""
        await run_in_threadpool(maker.learner.switch, bool((await request.json()).get("on")))
        return maker.learner.public()

    @app.post("/api/director/learning/again")
    async def learn_again(request: Request) -> dict[str, int]:
        """videos: their ids, or nothing for all. loops: exactly so many, or nothing for two to three by itself."""
        b = await request.json()
        ids = b.get("videos")
        L = [c for c in shelf.liked() if not isinstance(ids, list) or c["id"] in ids]
        loops = loops_asked(b)

        def go() -> None:
            fresh.show({"creators": [c["id"] for c in L], "reels": [c["id"] for c in L]})
            paused(lambda: train.again(L, loops), bool(L))
        await run_in_threadpool(go)
        return {"videos": len(L)}

    @app.get("/api/director/learning/{which}.jpg")
    def trained(which: str) -> FileResponse:
        p = train.picture(which) if which in ("ours", "theirs") else None
        if not p or not p.is_file():
            raise ReelForgeError("There is no training picture yet.")
        return FileResponse(p, media_type="image/jpeg", headers={"cache-control": "no-store"})

    @app.post("/api/director/videos")
    async def new_video(request: Request) -> dict[str, str]:
        b = await request.json()
        return {"id": await run_in_threadpool(maker.new, [str(x) for x in b.get("shapes") or []], bool(b.get("subtitles", True)), b.get("start") is True, b.get("end") is True, b.get("beat") is True, str(b["like"]) if b.get("like") else None)}

    @app.get("/api/director/videos/{vid}/board")
    def board(vid: str) -> dict[str, Any]:
        return maker.board(vid)

    @app.post("/api/director/videos/{vid}/edit")
    async def edit(vid: str, request: Request) -> dict[str, Any]:
        await run_in_threadpool(maker.edit, vid, await request.json())
        return await run_in_threadpool(maker.board, vid)

    @app.post("/api/director/videos/{vid}/ask")
    async def ask(vid: str, request: Request) -> dict[str, Any]:
        await run_in_threadpool(maker.ask, vid, str((await request.json()).get("text") or ""))
        return await run_in_threadpool(maker.board, vid)

    @app.get("/api/director/videos/{vid}/graphic")
    def graphic(vid: str, id: str, shape: str = "wide", still: bool = False) -> FileResponse:
        if still:
            return FileResponse(maker.graphic_still(vid, id, shape), media_type="image/jpeg", headers={"cache-control": "max-age=86400"})
        return FileResponse(maker.graphic(vid, id, shape), media_type="video/mp4")

    @app.get("/api/director/videos/{vid}/frame")
    def frame(vid: str, clip: int, at: float) -> FileResponse:
        return FileResponse(maker.frame(vid, clip, at), media_type="image/jpeg", headers={"cache-control": "max-age=86400"})

    @app.post("/api/director/videos/{vid}/desktop")
    def to_desktop(vid: str, shape: str = "tall") -> dict[str, str]:
        return {"name": maker.to_desktop(vid, shape)}

    @app.post("/api/director/videos/{vid}/capcut")
    def to_capcut(vid: str, shape: str = "tall") -> dict[str, str]:
        return {"name": maker.to_capcut(vid, shape)}

    @app.post("/api/director/videos/{vid}/texts")
    def write_texts(vid: str) -> dict[str, list[str]]:
        return maker.write(vid)

    @app.post("/api/director/videos/{vid}/tags")
    async def new_tags(vid: str, request: Request) -> dict[str, list[str]]:
        return {"tags": await run_in_threadpool(maker.tags, vid, str((await request.json()).get("title") or ""))}

    @app.get("/api/director/videos/{vid}/done")
    def what_goes(vid: str) -> dict[str, Any]:
        return done.plan(vid)

    @app.post("/api/director/videos/{vid}/done")
    async def project_done(vid: str, request: Request) -> dict[str, int]:
        x = await request.json()
        return await run_in_threadpool(done.finish, maker, vid, x.get("save") is True, x.get("capcut") is True, x.get("originals") is True)

    @app.post("/api/director/videos/{vid}/keep")
    async def keep_one(vid: str, request: Request) -> dict[str, int]:
        return await run_in_threadpool(maker.keep, vid, [str(x) for x in (await request.json()).get("others") or []])

    @app.post("/api/director/videos/{vid}/name")
    async def rename(vid: str, request: Request) -> dict[str, bool]:
        maker.rename(vid, str((await request.json()).get("name") or "")[:200])
        return {"ok": True}

    @app.post("/api/director/videos/{vid}/{what}")
    def go(vid: str, what: str) -> dict[str, bool]:
        if what not in ("start", "stop"):
            raise HTTPException(404, "no such action")
        getattr(maker, what)(vid)
        return {"ok": True}

    @app.get("/api/director/videos/{vid}/{shape}.mp4")
    def watch(vid: str, shape: str, save: bool = False) -> FileResponse:
        p = maker.file(vid, shape)
        return FileResponse(p, media_type="video/mp4", filename=f"{maker.called(vid)}.mp4" if save else None)

    @app.delete("/api/director/videos/{vid}")
    def remove_video(vid: str) -> dict[str, bool]:
        maker.remove(vid)
        return {"ok": True}

    @app.post("/api/director/links")
    async def add_links(request: Request) -> dict[str, int]:
        b = await request.json()
        return {"added": queues["reels" if b.get("to") == "reels" else "creators"].add(str(b.get("text") or "")[:20000])}

    @app.put("/api/director/brand")
    async def put_brand(request: Request) -> dict[str, Any]:
        return shelf.save_brand(await request.json())

    @app.post("/api/director/brand/logo/{which_logo}")
    async def put_logo(which_logo: str, file: UploadFile = File(...)) -> dict[str, Any]:
        data = await file.read(20_000_001)
        if len(data) > 20_000_000:
            raise ReelForgeError("This logo is too big.", "Use a picture under 20 MB.")
        await run_in_threadpool(shelf.save_logo, which_logo, data)
        return shelf.brand()

    @app.delete("/api/director/brand/logo/{which_logo}")
    def drop_logo(which_logo: str) -> dict[str, Any]:
        shelf.logo(which_logo).unlink(missing_ok=True)
        return shelf.brand()

    @app.get("/api/director/brand/logo/{which_logo}")
    def get_logo(which_logo: str) -> FileResponse:
        p = shelf.logo(which_logo)
        if not p.is_file():
            raise HTTPException(404, "no logo yet")
        return FileResponse(p)

    @app.post("/api/director/{name}/files")
    async def add_files(name: str, files: list[UploadFile] = File(...)) -> dict[str, int]:
        s, n = which(name), 0
        for up in files:
            if Path(up.filename or "").suffix.lower() not in VIDEO_EXTS:
                raise ReelForgeError(f"{up.filename} is not a video.", "Use .mp4 or .mov files.")
            p = await keep(up, s.folder)
            try:
                n += await run_in_threadpool(s.add, p) is not None
            except ReelForgeError:
                p.unlink(missing_ok=True)
                raise
        return {"added": n}

    @app.post("/api/director/{name}/choose")
    def choose(name: str) -> dict[str, int]:
        """Opens the computer's own file window. The videos stay where they are."""
        s = which(name)
        if not window.acquire(blocking=False):
            raise ReelForgeError("The window for choosing files is already open.", "Look behind this window.")
        try:
            got = shelf.pick({"clips": "Choose your clips", "reels": "Choose reels you like"}.get(name, "Choose videos of creators you like"))
        finally:
            window.release()
        return {"added": sum(s.add(p) is not None for p in got)}

    @app.put("/api/director/{name}/order")
    async def order(name: str, request: Request) -> dict[str, bool]:
        which(name).order([str(x) for x in (await request.json()).get("ids") or []])
        return {"ok": True}

    @app.post("/api/director/clips/{vid}/kind")
    async def kind(vid: str, request: Request) -> dict[str, bool]:
        shelf.CLIPS.set_kind(vid, str((await request.json()).get("kind")))
        return {"ok": True}

    @app.get("/api/director/reels/{vid}/film")
    def reel_film(vid: str) -> FileResponse:
        """The reel itself, to watch next to what was made from it."""
        p = Path(shelf.REELS.get(vid)["path"])
        if not p.is_file():
            raise HTTPException(404, "the reel is gone")
        return FileResponse(p, media_type="video/mp4")

    @app.delete("/api/director/{name}/{vid}")
    def remove(name: str, vid: str) -> dict[str, bool]:
        which(name).remove(vid)
        return {"ok": True}

    @app.get("/api/director/{name}/{vid}/thumb")
    def thumb(name: str, vid: str) -> FileResponse:
        p = which(name).thumb(vid)
        if not p.is_file():
            raise HTTPException(404, "no picture yet")
        return FileResponse(p, media_type="image/jpeg")
