"""Everything that is going on at this moment, in one list: videos, practice, clips being looked at, reels, the AI in memory, the graphics card.

Work that runs outside the app (a test video, for example) reports itself with Outside, and stands in the same list.
"""
from __future__ import annotations

import json
import logging
import re
import subprocess
import threading
import time
import urllib.request
from pathlib import Path

from .. import ffmpeg
from . import brief, doing, edits, shelf

QUIET = 12.0  # seconds without a sign of life: the program outside was closed
SHOWN = 24 * 3600.0  # how long the things it did stay in the list
FEED = 60
log = logging.getLogger(__name__)
_lock = threading.Lock()
_kept: dict[str, tuple[float, object]] = {}
_asking: set[str] = set()


def folder() -> Path:
    p = shelf.home() / "live"
    p.mkdir(exist_ok=True)
    return p


class Outside:
    """`with Outside("Test video") as o, doing.told(o.heard): ...` in a program of its own. The app shows it while it runs."""

    def __init__(self, title: str, since: float | None = None) -> None:
        self.d: dict = {"title": title, "since": since or time.time(), "part": "", "pieces": [], "log": []}
        self.f = folder() / f"{re.sub(r'[^a-z0-9]+', '-', title.lower()).strip('-')[:60] or 'work'}.json"
        self.end = threading.Event()

    def __enter__(self) -> "Outside":
        for f in folder().glob("*.json"):
            if time.time() - f.stat().st_mtime > SHOWN:
                f.unlink(missing_ok=True)
        self._write()
        self.thread = threading.Thread(target=self._beat, daemon=True)
        self.thread.start()
        return self

    def __exit__(self, *_) -> None:
        self.end.set()
        self.thread.join(5)
        doing.over(self.d["log"])
        self._write(over=True)

    def heard(self, x: dict) -> None:
        doing.note(self.d["log"], x)

    def _beat(self) -> None:
        while not self.end.wait(1):
            self._write()

    def _write(self, over: bool = False) -> None:
        t = self.f.with_suffix(".tmp")
        t.write_text(json.dumps(self.d | {"log": [dict(x) for x in self.d["log"]], "alive": time.time(), "over": over}, ensure_ascii=False), encoding="utf-8")
        for _ in range(20 if over else 3):  # the app may be reading it; the next beat comes in a second anyway
            try:
                t.replace(self.f)
                return
            except PermissionError:
                time.sleep(0.05)


def _outside() -> list[dict]:
    out = []
    for f in sorted(folder().glob("*.json")):
        try:
            d = json.loads(f.read_text(encoding="utf-8"))
            if time.time() - d["alive"] < SHOWN:
                out.append(d | {"id": f.stem, "runs": not d["over"] and time.time() - d["alive"] < QUIET})
        except (OSError, ValueError, KeyError):
            continue
    return out


def outside() -> list[str]:
    """What runs outside the app right now."""
    return [x["title"] for x in _outside() if x["runs"]]


def _every(name: str, seconds: float, look):
    """Looked up at most this often, however many pages are open. While it is being looked up everybody gets the last answer:
    a busy computer takes seconds for it, and a line of waiting pages would block the whole app."""
    with _lock:
        at, x = _kept.get(name, (0.0, None))
        if time.time() - at <= seconds or name in _asking:
            return x
        _asking.add(name)

    def ask() -> None:
        try:
            got = look()
            with _lock:
                _kept[name] = (time.time(), got)
        except Exception:
            log.exception("%s could not be looked up", name)
        finally:
            with _lock:
                _asking.discard(name)
    t = threading.Thread(target=ask, name=f"look-{name}", daemon=True)
    t.start()
    t.join(0.6)  # nearly always there at once
    with _lock:
        return _kept.get(name, (0.0, x))[1]


def forget(name: str) -> None:
    """Look it up anew next time: something was changed by hand. The last answer stays until then."""
    with _lock:
        if name in _kept:
            _kept[name] = (0.0, _kept[name][1])


def _models() -> list[dict] | None:
    """The AI models in memory right now. None: the program that runs them does not answer."""
    from . import videos
    names = {videos.GEMMA: "Gemma", brief.MODEL: "Qwen"}
    try:
        with urllib.request.urlopen("http://127.0.0.1:11434/api/ps", timeout=2) as r:
            return [{"name": names.get(m["name"], m["name"]), "gb": round(m["size"] / 1e9, 1), "card": round(m.get("size_vram", 0) / max(1, m["size"]), 2)} for m in json.load(r)["models"]]
    except (OSError, ValueError, KeyError):
        return None


def _card() -> dict | None:
    try:
        r = subprocess.run(["nvidia-smi", "--query-gpu=utilization.gpu,memory.used,memory.total,temperature.gpu", "--format=csv,noheader,nounits"], capture_output=True, text=True, timeout=5, creationflags=ffmpeg._CREATE_NO_WINDOW)
        busy, used, room, heat = (float(x) for x in r.stdout.splitlines()[0].split(","))
        return {"busy": round(busy), "used": round(used / 1024, 1), "room": round(room / 1024, 1), "heat": round(heat)}
    except (OSError, ValueError, IndexError, subprocess.TimeoutExpired):
        return None


def pieces(board: Path) -> list[dict]:
    """How far each graphic of a video is: waiting, making, done, or empty (the speaker is seen there)."""
    G = (edits.read(board) or {}).get("graphics", [])
    return [{"state": g["state"], "text": g.get("text", "")[:120]} for g in G if g["state"] != "gone"]


def _job(id: str, title: str, since: float | None, last: dict | None = None, **more) -> dict:
    """last: what it said last. Only that counts as going on, everything before is in the feed."""
    x = last if last and last.get("live") else {}
    return {"id": id, "title": title, "since": since, "what": x.get("what") or "", "about": x.get("about") or "", "detail": x.get("detail") or "", "by": x.get("by") or "", "source": x.get("source") or "",
            "at": x.get("at"), "n": x.get("n"), "of": x.get("of"), "done": None, "part": "", "pieces": [], "video": None, "outside": False} | more


def training(learner, coach) -> list[dict]:
    """Both trainings: how many loops are done, how many are planned, and about how long the rest takes."""
    from . import fresh, train

    def look() -> list[dict]:
        out = []
        L, old = shelf.liked(), fresh.old("creators") | fresh.old("reels")
        if old and (far := train.table(L)) and all(far[c["id"]]["finished"] for c in L if c["id"] in old):
            skip = {c["path"] for c in L if c["id"] in old}  # after a fresh start the bar begins anew
        else:
            skip = set()
        if any(c["path"] not in skip for c in L):
            t = train.ahead(L, skip)
            how = "running" if learner.working else "finished" if t["left"] == 0 else "paused" if not learner.on() else "waiting"
            out.append({"who": "gemma", "state": how} | t)
        if coach:
            c = coach.ahead(fresh.old("copier"))
            if c["state"] != "nothing":
                out.append({"who": "copier"} | c)
        return out
    return _every("training", 3.0, look) or []  # type: ignore[return-value]


def public(maker, worker=None, coach=None) -> dict:
    from . import train, videos
    jobs: list[dict] = []
    logs: list[tuple[str, list[dict]]] = []

    now = maker.now
    all_ = sorted((p for p in videos.root().iterdir() if (p / "video.json").is_file() and not p.name.startswith("deleted-")), reverse=True)
    for p in [q for q in all_ if q.name == now] or all_[:1]:  # the one being made, else the latest: what it did stays readable
        d = videos._load(p)
        P = d.get("progress") or {}
        L, g = P.get("log") or [], P.get("graphic") if P.get("step") == "graphics" else None
        if p.name == now:
            last = L[-1] if L else None
            jobs.append(_job(p.name, f"Your video “{d['name']}”", d.get("since"), last, done=d["done"], video=p.name, pieces=pieces(p / "work" / "board.json"), part=f"Graphic {g['n']} of {g['of']}" if g else "")
                        | ({} if last and last.get("live") else {"what": (d.get("doing") or "working").capitalize()}))
        logs.append((f"“{d['name']}”", L))

    school = maker.learner
    if school.working:
        t = train.progress(0, 0)["now"]
        who = next((x["by"] for x in reversed(school.log) if x.get("by") in ("Gemma", "Qwen")), "Gemma")
        jobs.append(_job("practice", f"{who} is training", train._run.get("since"), school.log[-1] if school.log else None, part=t["title"] if t else "", done=t["done"] / 100 if t else None))
        jobs[-1]["what"] = jobs[-1]["what"] or "Getting ready"
    logs.append(("Training", school.log))

    for x in _outside():
        if x["runs"]:
            jobs.append(_job(x["id"], x["title"], x["since"], x["log"][-1] if x["log"] else None, part=x.get("part") or "", pieces=x.get("pieces") or [], outside=True))
        logs.append((x["title"], x["log"]))

    for s, name in ((shelf.CLIPS, "Your clip"), (shelf.CREATORS, "Creator’s video"), (shelf.REELS, "Reel")):
        if at := s.at:
            jobs.append(_job(f"shelf-{s.name}", f"{name} “{at[1]}”", at[2], what=at[0], at=at[2], by="This app"))

    if worker and (jid := worker.current) and (j := worker.store.get(jid)):
        k = next((k for k, v in j["stages"].items() if v.get("status") == "running"), None)
        q = worker.progress.get(jid, {}).get(k, {})
        jobs.append(_job(f"reel-{jid}", f"Reel {j.get('title') or Path(j['source']).stem}", j.get("started"), what=(k or "starting").replace("_", " ").capitalize(), detail=q.get("message") or "", at=j["stages"][k].get("started") if k else None, by="This app",
                         n=q.get("progress"), of=1 if q.get("progress") is not None else None))
    if coach and (c := dict(coach.now)):
        jobs.append(_job("coach", "The reel copier is training", None, source=f"reel “{Path(c.get('reel') or '').stem}”", what=c.get("text") or "Working", done=c.get("part"), by="This app"))

    feed = [{k: x.get(k) for k in ("what", "about", "result", "at", "took", "by", "graphic", "source")} | {"from": who} for who, L in logs for x in [dict(y) for y in reversed(list(L))] if not x.get("live") and x.get("at")]
    for x in feed:
        x["at"] = round(x["at"] + (x["took"] or 0), 1)  # when it was done, not when it began
    feed.sort(key=lambda x: -x["at"])
    on, done = school.on(), getattr(school, "done", False)
    return {"at": time.time(), "jobs": jobs, "feed": feed[:FEED], "practice": "on" if school.working else "off" if not on else "waits" if school.taken() else "finished" if done else "starts",
            "models": _every("models", 1.5, _models), "card": _every("card", 1.5, _card)}
