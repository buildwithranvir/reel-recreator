"""The videos the REEL EDITOR makes, in the background: one thought out on this laptop, and one by Kimi at the same time. Stopped or interrupted, a video goes on where it was."""
from __future__ import annotations

import json
import logging
import re
import shutil
import threading
import time
from pathlib import Path
from typing import Callable

from .. import speed
from ..device import free_gpu_memory
from ..errors import ReelForgeError
from .. import ffmpeg
from . import brain, doing, edits, kimi, make, shelf, style

log = logging.getLogger(__name__)
GEMMA = "gemma4:12b-it-qat"
_lock = threading.RLock()
_frames = threading.Lock()


class Stopped(Exception):
    pass


def thinker() -> tuple[Callable | None, str]:
    """(what opens the AI, its name). Gemma when it is there, else the smaller one, else none."""
    try:
        brain.Ollama(GEMMA)
        return (lambda: brain.Ollama(GEMMA, layers=30)), "Gemma"
    except RuntimeError as e:
        log.info("Gemma is not used: %s", e)
    return (brain.Brain, "Qwen") if not brain.ready() else (None, "")


def far_thinker() -> tuple[Callable, str]:
    """Kimi at NVIDIA: only for a video the user wanted made with it."""
    key = shelf.kimi_key()
    if not key:
        raise ReelForgeError("There is no NVIDIA key yet.", "Paste it under My brand.")
    open_ = lambda: kimi.Kimi(key)
    open_.far = True
    return open_, "Kimi"


def root() -> Path:
    p = shelf.home() / "videos"
    p.mkdir(parents=True, exist_ok=True)
    return p


def folder(vid: str) -> Path:
    p = root() / re.sub(r"[^0-9a-z-]", "", vid)
    if p == root() or not (p / "video.json").is_file():
        raise ReelForgeError("This video is not here any more.", "Reload the page.")
    return p


def _load(p: Path) -> dict:
    with _lock:  # Windows does not let a file be replaced while it is being read
        return json.loads((p / "video.json").read_text(encoding="utf-8"))


def _save(p: Path, d: dict) -> None:
    with _lock:
        t = p / "video.json.tmp"
        t.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
        for k in range(40):
            try:
                t.replace(p / "video.json")
                return
            except PermissionError:  # another program looks at it for a moment
                if k == 39:
                    raise
                time.sleep(0.05)


def _change(p: Path, **kw) -> None:
    with _lock:
        _save(p, _load(p) | kw)


def share_of(styles: list[dict]) -> float:
    """How much of a video graphics may fill, as the creators do it; never so much that the speaker is gone."""
    if not styles:
        return 0.4
    s = style.blend(styles)["share"]
    rest = s["graphic"] + s["face"] + s["footage"]
    return round(min(0.55, max(0.25, s["graphic"] / rest if rest else 0.4)), 2)


class Progress:
    """What the page tells about a video being made: the step, the graphic, the times measured in this very video."""

    def __init__(self, before: dict | None = None) -> None:
        self.d = {"step": "", "took": {}, "each": [], "since": time.time(), "log": []} | (before or {})
        self.last = self.start = time.time()
        for x in self.d["log"]:
            x.pop("live", None)
        self.d["since"] = self.last  # when the thing being done now began

    def add(self, more: dict) -> None:
        now, d = time.time(), self.d
        if d["step"]:
            d["took"][d["step"]] = round(d["took"].get(d["step"], 0) + now - self.last, 1)
        self.last = now
        old, new = d.get("graphic"), more.get("graphic")
        moved = more.get("step", d["step"]) != d["step"] or (new and old and new["at"] != old["at"])
        if moved:
            if d["step"] == "graphics" and old and now - d["since"] > 20:  # quicker ones were there from last time
                d["each"] = [*d["each"], round(now - d["since"])][-12:]
            d["since"] = now
        d.update(more)

    def say(self, x: dict) -> bool:
        """Something said by the part at work (see doing.py). True when it is a new thing. The last forty stay."""
        now, L = time.time(), self.d["log"]
        if L and L[-1].get("live"):
            L[-1]["took"] = round(now - L[-1]["at"], 1)
        if "what" not in x:
            if L:
                L[-1].update(x)
            return "result" in x
        if L:
            L[-1].pop("live", None)
        g = self.d.get("graphic") if self.d["step"] == "graphics" else None
        L.append({k: v for k, v in x.items() if v} | {"at": round(now, 1), "took": 0, "live": True} | ({"graphic": g["n"], "shape": g["shape"]} if g else {}))
        del L[:-40]
        return True


class Maker:
    def __init__(self, other: Callable[[], bool] = lambda: False) -> None:
        self.other = other  # is the rest of the app working for the user right now?
        self.now: dict[str, tuple[bool, threading.Event]] = {}  # what is being made: (does Kimi think for it?, stop it)
        self.outside: int | None = None  # connections to other computers, looked up while it works

    def busy(self) -> bool:
        return bool(self.now)

    def taken(self, far: bool) -> str | None:
        """The video being made by this AI right now."""
        return next((v for v, (f, _) in list(self.now.items()) if f == far), None)

    def new(self, shapes: list[str], subtitles: bool = True) -> str:
        clips = [c for c in shelf.CLIPS.items() if c.get("kind") == "talking"]
        if any(c["state"] == "new" for c in shelf.CLIPS.items()):
            raise ReelForgeError("Your clips are still being looked at.", "Try again in a moment.")
        if not clips:
            raise ReelForgeError("There is no clip in which you talk.", "Add your recording under My clips.")
        if gone := [c["name"] for c in clips if not Path(c["path"]).is_file()]:
            raise ReelForgeError(f"{gone[0]} was moved or deleted.", "Remove it from the list, or put it back.")
        shapes = [s for s in ("wide", "tall") if s in shapes]
        if not shapes:
            raise ReelForgeError("Choose a shape first.", "YouTube, Reels, or both.")
        b = shelf.brand()
        vid = time.strftime("%Y%m%d-%H%M%S")
        p = root() / vid
        with _lock:
            if self.taken(False):
                raise ReelForgeError("A video is being made already.", "Wait until it is done, or stop it.")
            p.mkdir()
            _save(p, {"id": vid, "made": time.time(), "state": "waiting", "done": 0, "doing": "", "name": Path(clips[0]["name"]).stem, "clips": [c["path"] for c in clips],
                      "extra": [c["path"] for c in shelf.CLIPS.items() if c.get("kind") == "extra" and Path(c["path"]).is_file()],
                      "shapes": shapes, "subtitles": subtitles, "accent": b["accent"], "mode": b["mode"], "words": b["words"], "music": b["music"],
                      "share": share_of([c["style"] for c in shelf.CREATORS.items() if c.get("style")])})
            self.start(vid)
        return vid

    def compare(self, vid: str) -> None:
        """The same clips and the same job once more, thought out by Kimi. Only what was heard is taken over: that is not what is compared."""
        p = folder(vid)
        d = _load(p)
        if not shelf.kimi_key():
            raise ReelForgeError("There is no NVIDIA key yet.", "Paste it under My brand.")
        if d.get("who") == "kimi":
            raise ReelForgeError("This one was made by Kimi already.", "")
        if gone := [c for c in d["clips"] if not Path(c).is_file()]:
            raise ReelForgeError(f"{Path(gone[0]).name} was moved or deleted.", "Put it back first.")
        with _lock:
            if self.taken(True) or self.other():
                raise ReelForgeError("The app is busy right now.", "Start this when it is done.")
            if self.now and not make.listened([Path(c) for c in d["clips"]], d["words"], p / "work"):  # listening and Gemma do not fit on the graphics card together
                raise ReelForgeError("Your clips are still being listened to.", "Try again in a minute.")
            new = f"{time.strftime('%Y%m%d-%H%M%S')}-kimi"
            q = root() / new
            q.mkdir()
            if (p / "work" / "heard").is_dir():
                shutil.copytree(p / "work" / "heard", q / "work" / "heard")
            same = ("name", "clips", "extra", "shapes", "subtitles", "accent", "mode", "words", "music", "share")
            _save(q, {k: d[k] for k in same if k in d} | {"id": new, "made": time.time(), "state": "waiting", "done": 0, "doing": "", "who": "kimi"})
            self.start(new)

    def start(self, vid: str) -> None:
        p = folder(vid)
        with _lock:
            far = _load(p).get("who") == "kimi"
            if self.taken(far):
                raise ReelForgeError("A video is being made already.", "Wait until it is done, or stop it.")
            if self.other():
                raise ReelForgeError("The app is working on a reel right now.", "Start this when it is done.")
            stop = threading.Event()
            self.now[vid] = far, stop
            again = {"done": 0, "progress": None} if _load(p)["state"] == "done" else {}  # made before: the bar begins anew
            _change(p, state="working", error=None, doing="starting", since=time.time(), **again)
            t = threading.Thread(target=self._run, args=(p, far, stop), name="reel-editor", daemon=True)
            t.start()
            if not far:
                threading.Thread(target=self._watch, args=(t,), name="reel-editor-watch", daemon=True).start()

    def _watch(self, t: threading.Thread) -> None:
        while t.is_alive():
            n = doing.outside()
            self.outside = None if self.taken(True) else n  # Kimi's own connection says nothing about Gemma
            t.join(15)

    def stop(self, vid: str) -> None:
        if job := self.now.get(vid):
            job[1].set()
            _change(folder(vid), doing="stopping")

    def _run(self, p: Path, away: bool, stop: threading.Event) -> None:
        d = _load(p)
        said, far, last = [0.0], [d["done"]], [""]
        P = Progress(d.get("progress"))

        def said_(x: dict) -> None:
            if stop.is_set():
                raise Stopped
            if P.say(x) or time.time() - said[0] > 0.7:
                said[0] = time.time()
                _change(p, progress=P.d)

        def tell(k: float, what: str, **more) -> None:
            if stop.is_set():
                raise Stopped
            far[0] = max(far[0], k)  # going on after a stop runs through the finished steps again: the bar does not jump back
            P.add(more)
            if time.time() - said[0] > 0.7 or k >= 1 or what != last[0]:  # a new thing is always written: the next word may be minutes away
                said[0], last[0] = time.time(), what
                _change(p, done=round(far[0], 3), doing=what, progress=P.d)

        try:
            speed.keep()
            if not self.taken(not away):
                free_gpu_memory()
            open_, name = far_thinker() if away else thinker()
            o = make.Order([Path(c) for c in d["clips"]], d["shapes"], d["accent"], d["mode"], d["words"], d["music"], d["share"], d["subtitles"], [Path(c) for c in d.get("extra", []) if Path(c).is_file()])
            with doing.told(said_):
                r = make.make(o, p / "work", open_, tell)
                while edits.Edits(p / "work").read()["v"] != r.get("v", 0):  # something was changed in the last moment
                    r = make.make(o, p / "work", open_, tell)
            if not name:
                r["notes"].insert(0, "The AI is not installed, so there are no graphics.")
            files = {k: f"{k}-{int(time.time())}.mp4" for k in r["files"]}
            for k, f in r["files"].items():  # a new name: the one before may be playing right now
                Path(f).replace(p / files[k])
            for f in [f for k in files for f in p.glob(f"{k}*.mp4") if f.name != files[k]]:
                try:
                    f.unlink()
                except OSError:
                    log.info("%s is still being watched", f.name)
            _change(p, state="done", files=files, v=r.get("v", 0), done=1, doing="", ai=name, seconds=r["seconds"], raw=r["raw"], notes=r["notes"], graphics=r["graphics"], broll=len(r.get("broll", [])))
        except Stopped:
            _change(p, state="stopped", doing="", done=round(far[0], 3))
        except ReelForgeError as e:
            _change(p, state="failed", doing="", error=f"{e.message} {e.fix}".strip())
        except Exception as e:
            log.exception("the video could not be made")
            _change(p, state="failed", doing="", error=f"Something went wrong while it was {_load(p).get('doing') or 'working'}. What is finished was kept, so you can continue. ({type(e).__name__})")
        finally:
            with _lock:
                self.now.pop(p.name, None)
            if not self.now:
                free_gpu_memory()

    def public(self) -> list[dict]:
        out = []
        for p in sorted(root().iterdir(), reverse=True):
            if not (p / "video.json").is_file():
                continue
            d = _load(p)
            if d["state"] in ("working", "waiting") and d["id"] not in self.now:  # the app was closed meanwhile
                d["state"] = "stopped"
            G = next(iter((d.get("graphics") or {}).values()), [])
            out.append({k: d.get(k) for k in ("id", "made", "state", "done", "doing", "name", "seconds", "raw", "notes", "error", "since", "broll", "progress", "ai")}
                       | {"who": d.get("who") or "gemma", "outside": self.outside if d["state"] == "working" and d.get("who") != "kimi" and not self.taken(True) else None, "progress": d.get("progress") if d["state"] == "working" else None, "graphics": sum(g["used"] for g in G), "files": [s for s in d["shapes"] if self._film(p, d, s).is_file()], "version": d.get("v", 0), "file": (d.get("files") or {}).get("wide") or (d.get("files") or {}).get("tall") or "", "shapes": d["shapes"]})
        return out

    @staticmethod
    def _film(p: Path, d: dict, shape: str) -> Path:
        return p / (d.get("files") or {}).get(shape, f"{shape}.mp4")

    # ---- the timeline, and what the user changes in it
    def board(self, vid: str) -> dict:
        """Everything the timeline shows. Empty while there is nothing yet."""
        p = folder(vid)
        b = edits.read(p / "work" / "board.json")
        if not b:
            return {}
        e = edits.Edits(p / "work").read()
        off = e["graphics"]
        for g in b.get("graphics", []):
            g["files"] = {k: Path(f).stem for k, f in g.get("files", {}).items() if Path(f).is_file()}  # not where it lies; the name changes when it does
            g["leaving"] = bool(off.get(g["id"], {}).get("gone"))
        for x in b.get("lines", []):
            x["wanted"] = e["lines"].get(x["id"], x["keep"])
        return b | {"requests": e["requests"], "v": e["v"], "made": _load(p).get("v", 0), "undo": bool(e["past"])}

    def edit(self, vid: str, op: dict) -> None:
        """A change made by hand. While the video is being made it is taken in at the next step; else it waits for start()."""
        w = folder(vid) / "work"
        E = edits.Edits(w)
        if op.get("do") == "undo":
            E.undo()
        else:
            E.change(edits.do(op, edits.read(w / "board.json") or {}))

    def ask(self, vid: str, text: str) -> None:
        """A change in the user's own words. The AI reads it as soon as it is free."""
        w = folder(vid) / "work"
        if self.taken(_load(folder(vid)).get("who") == "kimi") not in (None, vid):
            raise ReelForgeError("Another video is being made right now.", "Ask again when it is done.")
        if vid not in self.now and self.other():
            raise ReelForgeError("The app is working on a reel right now.", "Ask again when it is done.")
        if not (w / "board.json").is_file():
            raise ReelForgeError("There is no timeline yet.", "Wait until your clips were listened to.")
        edits.Edits(w).ask(text)
        if vid not in self.now:
            self.start(vid)

    def graphic(self, vid: str, gid: str, shape: str) -> Path:
        w = folder(vid) / "work"
        f = next((g["files"].get(shape) for g in (edits.read(w / "board.json") or {}).get("graphics", []) if g["id"] == gid), None)
        if not f or not Path(f).is_file():
            raise ReelForgeError("This graphic is not drawn yet.", "")
        return Path(f)

    def frame(self, vid: str, clip: int, at: float) -> Path:
        """A small picture from one of the clips, for the timeline."""
        p = folder(vid)
        clips = _load(p)["clips"]
        if not 0 <= clip < len(clips) or not 0 <= at < 36000:
            raise ReelForgeError("There is no such picture.", "")
        return self._still(Path(clips[clip]), at, p / "work" / "frames" / f"{clip}-{round(at * 10)}.jpg")

    def graphic_still(self, vid: str, gid: str, shape: str) -> Path:
        g = self.graphic(vid, gid, shape)
        sec = float(ffmpeg.ffprobe_json(g).get("format", {}).get("duration") or 1)
        return self._still(g, sec * 0.7, folder(vid) / "work" / "frames" / f"{g.stem}.jpg")

    @staticmethod
    def _still(src: Path, at: float, f: Path) -> Path:
        with _frames:  # one after the other: the laptop has a video to make
            if not f.is_file():
                f.parent.mkdir(parents=True, exist_ok=True)
                half = f.with_name(f.stem + ".part.jpg")
                ffmpeg.ffmpeg(["-ss", f"{at:.2f}", "-i", str(src), "-frames:v", "1", "-vf", "scale=-2:270", "-q:v", "4", str(half)], what="picture for the timeline")
                half.replace(f)
        return f

    def file(self, vid: str, shape: str) -> Path:
        p = self._film(folder(vid), _load(folder(vid)), shape)
        if shape not in ("wide", "tall") or not p.is_file():
            raise ReelForgeError("This video is not finished.", "Wait until it is done.")
        return p

    def remove(self, vid: str) -> None:
        if vid in self.now:
            raise ReelForgeError("This video is being made right now.", "Stop it first.")
        shutil.rmtree(folder(vid))
