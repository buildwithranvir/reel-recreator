"""The videos the REEL EDITOR makes: one at a time, in the background. Stopped or interrupted, a video goes on where it was."""
from __future__ import annotations

import hashlib
import json
import logging
import re
import shutil
import threading
import time
import urllib.request
from pathlib import Path
from typing import Callable

from .. import speed
from ..device import free_gpu_memory
from ..errors import ReelForgeError
from ..paths import models_dir
from .. import ffmpeg
from . import beats, brain, brief, doing, edits, hand, learn, make, post, shelf, style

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


def director() -> Callable | None:
    """What opens the second AI, which plans the graphics for the first one, when it is downloaded."""
    try:
        brain.Ollama(brief.MODEL)
        return lambda: brain.Ollama(brief.MODEL)
    except RuntimeError as e:
        log.info("There is no director: %s", e)
        return None


def helpers() -> dict:
    """Which AI is on this computer, and how much room it takes, in GB."""
    brain.wake()
    try:
        with urllib.request.urlopen(f"{brain.OLLAMA}/api/tags", timeout=3) as r:
            have = {m["name"]: round(m["size"] / 1e9, 1) for m in json.load(r)["models"]}
    except (OSError, ValueError, KeyError):
        have = {}
    ears = sum(f.stat().st_size for f in (models_dir() / "whisper" / "models--Systran--faster-whisper-large-v3" / "snapshots").glob("*/*"))
    return {"gemma": have.get(GEMMA), "qwen": have.get(brief.MODEL), "whisper": round(ears / 1e9, 1) or None}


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


def styles(shapes: list[str]) -> list[dict]:
    """Whose habits a video follows: an upright one the reels, every other the creators."""
    of = lambda s: [c["style"] for c in s.items() if c.get("style")]
    return (of(shelf.REELS) if shapes == ["tall"] else []) or of(shelf.CREATORS)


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
        g = self.d.get("graphic") if self.d["step"] == "graphics" else None
        return doing.note(self.d["log"], x, **({"graphic": g["n"], "shape": g["shape"]} if g else {}))


def _set(d: dict) -> str:
    """Videos made from the same clips are versions of one reel."""
    return hashlib.sha1("|".join(sorted(str(c).lower() for c in d.get("clips", []))).encode()).hexdigest()[:10] if d.get("clips") else ""


class Maker:
    def __init__(self, other: Callable[[], bool] = lambda: False) -> None:
        self.ready: threading.Thread | None = None  # draws what CapCut needs, after the video is done
        self.leave = threading.Event()  # it has to stop at once
        self.learner = learn.Learner(lambda: self.busy() or self.other() or bool(self.ready and self.ready.is_alive()), thinker)
        self.other = other  # is the rest of the app working for the user right now?
        self.now: str | None = None
        self.stop_ = threading.Event()
        self.thread: threading.Thread | None = None
        self.outside: int | None = None  # connections to other computers, looked up while it works

    def busy(self) -> bool:
        return self.now is not None

    def new(self, shapes: list[str], subtitles: bool = True, start: bool = False, end: bool = False, beat: bool = False, like: str | None = None) -> str:
        """like: the reel of the list that is made again with the user in it."""
        clips = [c for c in shelf.CLIPS.items() if c.get("kind") == "talking"]
        if any(c["state"] == "new" for c in shelf.CLIPS.items()):
            raise ReelForgeError("Your clips are still being looked at.", "Try again in a moment.")
        if not clips:
            raise ReelForgeError("There is no clip in which you talk.", "Add your recording under My clips.")
        if gone := [c["name"] for c in clips if not Path(c["path"]).is_file()]:
            raise ReelForgeError(f"{gone[0]} was moved or deleted.", "Remove it from the list, or put it back.")
        reel = None
        if like:
            reel = shelf.REELS.get(like)
            if reel["state"] == "new":
                raise ReelForgeError("The reel is still being looked at.", "Try again in a moment.")
            if reel.get("problem") or not Path(reel["path"]).is_file():
                raise ReelForgeError("This reel cannot be read any more.", "Add it again.")
            shapes = ["tall" if reel.get("shape") == "tall" else "wide"]  # the same frame as the reel
            start = end = beat = False  # it opens and ends as the reel does
        shapes = [s for s in ("wide", "tall") if s in shapes]
        if not shapes:
            raise ReelForgeError("Choose a shape first.", "YouTube, Reels, or both.")
        b = shelf.brand()
        vid = time.strftime("%Y%m%d-%H%M%S")
        p = root() / vid
        with _lock:
            if self.now:
                raise ReelForgeError("A video is being made already.", "Wait until it is done, or stop it.")
            if self.other():  # before anything is written: or every press would leave an empty video behind
                raise ReelForgeError("The app is working on a reel right now.", "Start this when it is done.")
            p.mkdir()
            _save(p, {"id": vid, "made": time.time(), "state": "waiting", "done": 0, "doing": "", "name": "My new reel" if shapes == ["tall"] else "My new video", "clips": [c["path"] for c in clips],
                      "extra": [c["path"] for c in shelf.CLIPS.items() if c.get("kind") == "extra" and Path(c["path"]).is_file()],
                      "shapes": shapes, "subtitles": subtitles, "start": start, "end": end, "brand": {k: b[k] for k in ("name", "handle", "ending")}, "accent": b["accent"], "mode": b["mode"], "words": b["words"], "beat": beat,
                      "share": share_of(styles(shapes)), "like": {"id": reel["id"], "path": reel["path"], "title": shelf.called(reel)} if reel else None})
            self.start(vid)
        return vid

    @staticmethod
    def using() -> dict[str, int]:
        """How many videos are made from a clip. Without it they can be watched, but not changed."""
        n: dict[str, int] = {}
        for p in root().iterdir():
            if not p.name.startswith("deleted-") and (p / "video.json").is_file():
                d = _load(p)
                for c in {*d["clips"], *(d.get("extra") or [])}:
                    n[c] = n.get(c, 0) + 1
        return n

    def beat(self) -> Path:
        """The beat the next video would get, to listen to before."""
        n = beats.seed([Path(c["path"]) for c in shelf.CLIPS.items() if c.get("kind") == "talking"])
        f = shelf.home() / f"beat-{n:08x}.wav"
        with _lock:
            if not f.is_file():
                for old in shelf.home().glob("beat-*.wav"):
                    old.unlink(missing_ok=True)
                beats.write(f.with_name("new-beat.wav"), n).replace(f)
        return f

    def start(self, vid: str) -> None:
        p = folder(vid)
        with _lock:
            if self.now:
                raise ReelForgeError("A video is being made already.", "Wait until it is done, or stop it.")
            if self.other():
                raise ReelForgeError("The app is working on a reel right now.", "Start this when it is done.")
            self.now = vid
            self.stop_.clear()
            again = {"done": 0, "progress": None} if _load(p)["state"] == "done" else {}  # made before: the bar begins anew
            _change(p, state="working", error=None, doing="starting", since=time.time(), **again)
            self.thread = threading.Thread(target=self._run, args=(p,), name="reel-editor", daemon=True)
            self.thread.start()
            threading.Thread(target=self._watch, args=(self.thread,), name="reel-editor-watch", daemon=True).start()

    def _watch(self, t: threading.Thread) -> None:
        while t.is_alive():
            self.outside = doing.outside()
            t.join(15)

    def stop(self, vid: str) -> None:
        if self.now == vid:
            self.stop_.set()
            _change(folder(vid), doing="stopping")

    def _run(self, p: Path) -> None:
        d = _load(p)
        said, far, last = [0.0], [d["done"]], [""]
        P = Progress(d.get("progress"))

        def said_(x: dict) -> None:
            if self.stop_.is_set():
                raise Stopped
            if P.say(x) or time.time() - said[0] > 0.7:
                said[0] = time.time()
                _change(p, progress=P.d)

        def tell(k: float, what: str, **more) -> None:
            if self.stop_.is_set():
                raise Stopped
            far[0] = max(far[0], k)  # going on after a stop runs through the finished steps again: the bar does not jump back
            if (name_ := more.pop("called", "")) and not _load(p).get("named"):  # a name the user gave stays
                _change(p, name=name_)
            P.add(more)
            if time.time() - said[0] > 0.7 or k >= 1 or what != last[0]:  # a new thing is always written: the next word may be minutes away
                said[0], last[0] = time.time(), what
                _change(p, done=round(far[0], 3), doing=what, progress=P.d)

        try:
            speed.keep()
            if self.learner:
                self.learner.wait()  # it stops practising at the next letter
            free_gpu_memory()
            open_, name = thinker()
            o = make.Order(clips=[Path(c) for c in d["clips"]], shapes=d["shapes"], accent=d["accent"], mode=d["mode"], names=d["words"], beat=d.get("beat", False), share=d["share"], subtitles=d["subtitles"], start=d.get("start", False), end=d.get("end", False), brand=d.get("brand", {}), version=d.get("version", 0), extra=[Path(c) for c in d.get("extra", []) if Path(c).is_file()], like=Path(d["like"]["path"]) if d.get("like") else None)
            with doing.told(said_):
                r = make.make(o, p / "work", open_, tell, director() if name == "Gemma" else None)
                while edits.Edits(p / "work").read()["v"] != r.get("v", 0):  # something was changed in the last moment
                    r = make.make(o, p / "work", open_, tell, director() if name == "Gemma" else None)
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
            _change(p, state="done", files=files, v=r.get("v", 0), done=1, doing="", ai=name, seconds=r["seconds"], raw=r["raw"], notes=r["notes"], graphics=r["graphics"], broll=len(r.get("broll", [])), copied=r.get("like"), post=(r.get("post") or {}) | (d.get("post") or {}), about=r.get("about") or d.get("about"))
            self._prepare(p, d["shapes"])
        except Stopped:
            _change(p, state="stopped", ended=time.time(), doing="", done=round(far[0], 3))
        except ReelForgeError as e:
            _change(p, state="failed", ended=time.time(), doing="", error=f"{e.message} {e.fix}".strip())
        except Exception as e:
            log.exception("the video could not be made")
            _change(p, state="failed", ended=time.time(), doing="", error=f"Something went wrong while it was {_load(p).get('doing') or 'working'}. What is finished was kept, so you can continue. ({type(e).__name__})")
        finally:
            self.now = None
            free_gpu_memory()
            self.learner.wake.set()
            self.after()

    def public(self) -> list[dict]:
        out = []
        for p in sorted(root().iterdir(), reverse=True):
            if p.name.startswith("deleted-") or not (p / "video.json").is_file():
                continue
            d = _load(p)
            if d["state"] in ("working", "waiting") and self.now != d["id"]:  # the app was closed meanwhile
                d["state"] = "stopped"
            G = next(iter((d.get("graphics") or {}).values()), [])
            shown = {g["id"] for g in G if g["used"]} if d["state"] == "done" and G and all("id" in g for g in G) else {q for q in ("start", "end") if d.get(q)}  # what was ordered may have been left out
            out.append({k: d.get(k) for k in ("id", "made", "state", "done", "doing", "name", "seconds", "raw", "notes", "error", "since", "broll", "progress", "post")}
                       | {"set": _set(d), "start": "start" in shown, "end": "end" in shown, "beat": bool(d.get("beat")), "like": d["like"] and {"id": d["like"]["id"], "title": d["like"]["title"], "there": Path(d["like"]["path"]).is_file()} if d.get("like") else None, "copied": d.get("copied"), "outside": self.outside if d["state"] == "working" else None, "progress": d.get("progress") if d["state"] == "working" else None, "graphics": sum(g["used"] for g in G), "files": [s for s in d["shapes"] if self._film(p, d, s).is_file()], "version": d.get("v", 0), "file": (d.get("files") or {}).get("wide") or (d.get("files") or {}).get("tall") or "", "shapes": d["shapes"]})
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
        made = _load(p).get("v", 0)
        same = edits.wanted(e) == b.pop("wanted", edits.wanted(edits._empty()) if not made else "")  # changed and changed back: the video is already like that
        if same and not any(r["state"] == "waiting" for r in e["requests"]):
            made = e["v"]
        return b | {"requests": e["requests"], "v": e["v"], "made": made, "undo": bool(e["past"])}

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
        edits.Edits(folder(vid) / "work").ask(text)
        self.next()  # when something else is being made, the request waits in line. It is never refused

    def next(self) -> None:
        """Begins with the oldest request that waits, when nothing else is being made."""
        def oldest(p: Path) -> float | None:
            d = _load(p)
            since = max(d.get("since") or 0, 0 if d["state"] == "done" else d.get("ended", 0))  # it had its chance when the video was last begun, and what was stopped stays stopped
            return min((float(r["id"]) for r in edits.Edits(p / "work").read()["requests"] if r["state"] == "waiting" and float(r["id"]) > since), default=None)
        with _lock:
            if self.now or self.leave.is_set() or self.other():
                return
            line = [(t, p.name) for p in root().iterdir() if not p.name.startswith("deleted-") and (p / "work" / "edits.json").is_file() and (p / "video.json").is_file() and (t := oldest(p)) is not None]
            if line:
                self.start(min(line)[1])

    def after(self) -> None:
        """What was asked for meanwhile."""
        try:
            self.next()
        except Exception as x:
            log.warning("a request that waited could not be begun: %s", x)

    def graphic(self, vid: str, gid: str, shape: str) -> Path:
        w = folder(vid) / "work"
        f = next((g["files"].get(shape) for g in (edits.read(w / "board.json") or {}).get("graphics", []) if g["id"] == gid), None)
        if not f or not Path(f).is_file():
            raise ReelForgeError("This graphic is not drawn yet.", "")
        return Path(f)

    def frame(self, vid: str, clip: int, at: float) -> Path:
        """A small picture from one of the clips, for the timeline."""
        p = folder(vid)
        clips = [*_load(p)["clips"], *((edits.read(p / "work" / "board.json") or {}).get("more") or [])]  # behind them the clips of the reel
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

    def called(self, vid: str) -> str:
        return post.named(_load(folder(vid)).get("name") or "") or "My reel"

    def to_desktop(self, vid: str, shape: str) -> str:
        return hand.save(self.file(vid, shape), _load(folder(vid))["name"]).name

    def _prepare(self, p: Path, shapes: list[str]) -> None:
        """The film without subtitles for CapCut. Everything the user does goes first; what is drawn by then is kept."""
        L = [s for s in shapes if (p / "work" / f"layers-{s}.json").is_file()]
        if not L:
            return
        maker = threading.current_thread()

        def go_on(k: float) -> None:
            if self.now or self.leave.is_set():
                raise Stopped

        def run() -> None:
            maker.join()
            try:
                for s in L:
                    go_on(0)
                    hand.clean(p / "work", s, go_on)
            except Stopped:
                pass
            except Exception as x:  # the button draws it then
                log.warning("nothing was made ready for CapCut: %s", x)
            finally:
                self.learner.wake.set()
        self.leave.clear()
        self.ready = threading.Thread(target=run, daemon=True, name="for-capcut")
        self.ready.start()

    def _rest(self) -> None:
        """Until nothing is drawn in the background any more."""
        self.leave.set()
        if self.ready:
            self.ready.join(60)

    def to_capcut(self, vid: str, shape: str) -> str:
        """Makes the project, puts it into CapCut's list and opens CapCut."""
        from ..writers import capcut
        film = self.file(vid, shape)
        with _lock:
            if self.now:
                raise ReelForgeError("Another video is being made right now.", "Press the button again when it is done.")
            self.now = f"capcut {vid}"
        try:
            self._rest()
            self.learner.wait()
            made = hand.project(folder(vid) / "work", film, shape, _load(folder(vid))["name"], vid)
            capcut.launch_capcut()
        finally:
            self.now = None
            free_gpu_memory()
            self.learner.wake.set()
            self.after()
        return made.name

    def write(self, vid: str) -> dict:
        """New captions, titles and descriptions for a finished video, and its name when it still has none of its own."""
        def job(ai, p: Path, said: str, seen: str) -> dict:
            about = post.about(ai, said)
            texts = post.texts(ai, said, about, seen)
            texts["tags"] = (_load(p).get("post") or {}).get("tags") or post.tags(ai, said, about)
            _change(p, post=texts, about=about, **({"name": about["name"]} if about["name"] and re.fullmatch(r"[\W\d_]*|My new (reel|video)", _load(p)["name"]) else {}))
            return texts
        return self._written(vid, job)

    def tags(self, vid: str, title: str = "") -> list[str]:
        """Another set of tags for YouTube, on request for one title."""
        def job(ai, p: Path, said: str, seen: str) -> list[str]:
            d = _load(p)
            about = d.get("about") or post.about(ai, said)
            L = post.tags(ai, said, about, " ".join(title.split())[:200], (d.get("post") or {}).get("tags") or [])
            if not L:
                raise ValueError("no tag could be used")
            _change(p, post=(d.get("post") or {}) | {"tags": L}, about=about)
            return L
        return self._written(vid, job)

    def _written(self, vid: str, job: Callable):
        """What the AI writes about a finished video, while nothing else needs it."""
        p = folder(vid)
        b = edits.read(p / "work" / "board.json") or {}
        said = " ".join(t for _, t in b.get("words", []))
        if not said:
            raise ReelForgeError("Nothing is said in this video.", "Captions and tags are written from what you say.")
        with _lock:
            if self.now or self.other():
                raise ReelForgeError("The AI is busy with something else.", "Press the button again when it is done.")
            self.now = f"texts {vid}"
        try:
            self.learner.wait()
            open_, name = thinker()
            if open_ is None:
                raise ReelForgeError("The AI is not installed, so it cannot write.", "")
            seen = " | ".join(q for g in b.get("graphics", []) if g.get("state") == "done" for q in [g.get("see") or "", *(g.get("words") or {}).values()] if q)[:1500]
            with open_() as ai:
                return job(ai, p, said, seen)
        except (OSError, RuntimeError, ValueError, KeyError) as x:
            log.warning("the texts were not written: %s", x)
            raise ReelForgeError("The texts could not be written this time.", "Press the button again.") from None
        finally:
            self.now = None
            free_gpu_memory()
            self.learner.wake.set()
            self.after()

    def rename(self, vid: str, name: str) -> None:
        if not (n := post.named(name)):
            raise ReelForgeError("Write a name first.", "")
        _change(folder(vid), name=n, named=True)

    def keep(self, vid: str, others: list[str]) -> dict:
        """One of several versions becomes the main one: the others, exactly those the user saw, are deleted."""
        mine = _set(_load(folder(vid)))
        L = [o for o in dict.fromkeys(others) if o != vid]
        if not L or any(_set(_load(folder(o))) != mine for o in L):
            raise ReelForgeError("These are not versions of the same reel.", "Reload the page and choose again.")
        if self.now in L:
            raise ReelForgeError("One of the others is being made right now.", "Stop it first, or wait until it is done.")
        if self._still_film(vid) is None:
            raise ReelForgeError("This version has no finished video.", "Choose one that is finished.")
        left = 0
        for o in L:
            try:
                self.remove(o)
            except ReelForgeError as x:
                log.warning("a version stays: %s", x.message)
                left += 1
        if left:
            raise ReelForgeError(f"{left} of the others could not be deleted, because {'it is' if left == 1 else 'they are'} being played.", "Close the player, then press the button again.")
        return {"gone": len(L)}

    def _still_film(self, vid: str) -> Path | None:
        d = _load(folder(vid))
        return next((f for s in d["shapes"] if (f := self._film(folder(vid), d, s)).is_file()), None) if d["state"] == "done" else None

    def remove(self, vid: str) -> None:
        if vid in (self.now or "").split():  # also while its texts are written
            raise ReelForgeError("This video is being made right now.", "Stop it first.")
        self._rest()
        p = folder(vid)
        for old in root().glob("deleted-*"):
            shutil.rmtree(old, ignore_errors=True)
        gone = root() / f"deleted-{p.name}"
        for k in range(16):
            try:
                p.rename(gone)  # Windows does not move a folder while something in it is open: then nothing at all is touched
                break
            except PermissionError:
                if k == 15:
                    raise ReelForgeError("This video is being played right now.", "Close it everywhere, then delete it.") from None
                time.sleep(0.2)  # the page has just let go of it
        shutil.rmtree(gone, ignore_errors=True)
