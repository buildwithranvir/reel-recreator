"""Train the model: give it reels, and it practises on them by itself.

For every reel, over and over: take it apart, make an edit with the user's clips, look for mistakes, fix them, look again. What
it finds out is kept:
  - which qualities make a clip the right pick (weights in taste.json, moved towards every pick that won),
  - which moments of the clips are good or bad,
  - how captions must look to be readable,
  - how to see cuts: it knows exactly where the cuts of its own edits are, so it can check its own cut finder on them. New
    settings are used only if they also do no worse on reels whose cuts were marked by hand.
It starts by itself when there is something to do, stops when a whole pass over the reels brings nothing more, and steps aside
at once when the user edits.
"""
from __future__ import annotations

import ctypes
import hashlib
import json
import logging
import shutil
import sys
import threading
import time
from pathlib import Path
from typing import Any, Callable

import numpy as np

from ..errors import Cancelled
from ..paths import reelforge_home
from . import taste

log = logging.getLogger(__name__)
VIDEO = {".mp4", ".mov", ".m4v", ".mkv", ".webm"}
ROUNDS = 5
PARTS = ("clips", "text", "transitions", "effects", "zooms")
LONGEST = 90 * 60  # seconds: a reel that takes longer is given up, and counts as a try
LOOPS, DECENT = 3, 80  # training on a reel ends after this many loops, or after two with this score (0 to 100; the 17 reels so far came to 78 to 88)
LABELS = Path(__file__).with_name("cutlabels.npz")


def home() -> Path:
    p = reelforge_home() / "training"
    (p / "reels").mkdir(parents=True, exist_ok=True)
    return p


def reels() -> list[Path]:
    return sorted((p for p in (home() / "reels").iterdir() if p.suffix.lower() in VIDEO), key=lambda p: p.stat().st_mtime)


def rid(p: Path) -> str:
    return f"{p.name}|{p.stat().st_size}"


def code() -> str:
    """Which version of the editor this is: when it changes, every reel is worth practising again."""
    h = hashlib.sha1()
    for f in sorted(Path(__file__).parent.glob("*.py")):
        if f.name not in ("trainer.py", "backups.py", "memory.py"):
            h.update(f.read_bytes())
    return h.hexdigest()[:10]


CODE = code()


def result(p: Path) -> Path:
    """Its best edit of a reel, to watch."""
    d = home() / "results"
    d.mkdir(exist_ok=True)
    return d / f"{hashlib.sha1(rid(p).encode()).hexdigest()[:14]}.mp4"


# ------------------------------------------------------------------ cuts

def cut_settings() -> dict:
    from ..analyzers.cuts import FAST

    return dict(FAST)


def f1(samples: list[dict], move: float, tot: float) -> float:
    """How well cut settings find known cuts, over all samples (by weight)."""
    marks, weights = [], []
    for s in samples:
        mv, tn, sg = s["move"], s["tint"], s["single"]
        t = mv + tn
        near = np.maximum.reduce([np.roll(sg, k) for k in (-1, 0, 1, 2)])
        ok = ((mv >= move) & (tn >= .09) & (t >= tot)) | ((near > .5) & (mv > .15) & (t >= tot - .08))
        ok &= t >= np.maximum(np.roll(t, 1), np.roll(t, -1)) - 1e-6
        ok[:2] = ok[-2:] = False
        found, known = np.nonzero(ok)[0], np.asarray(s["cuts"])
        blind = np.asarray(s.get("skip", ()))  # its own transitions and flashes: no one can say if they are cuts
        if len(blind):
            far = lambda v: np.array([not np.any(np.abs(blind - x) <= 3) for x in v], bool)  # noqa: E731
            found, known = found[far(found)] if len(found) else found, known[far(known)] if len(known) else known
        hit = sum(any(abs(k - f) <= 1 for f in found) for k in known)
        real = sum(any(abs(k - f) <= 1 for k in known) for f in found)
        p, r = real / max(1, len(found)), hit / max(1, len(known))
        marks.append(2 * p * r / max(1e-6, p + r) if len(known) else float(not len(found)))
        weights.append(s.get("weight", 1.0))
    return float(np.average(marks, weights=weights)) if marks else 0.0


def hand_marked() -> list[dict]:
    if not LABELS.is_file():
        return []
    z = np.load(LABELS)
    return [dict(move=z[f"move{k}"], tint=z[f"tint{k}"], single=z[f"single{k}"], cuts=z[f"cuts{k}"], weight=2.0) for k in range(int(z["n"]))]


def tune_cuts() -> str | None:
    """Better settings for the cut finder, if the edits made so far show any. Returns what changed, in words."""
    own = []
    for f in sorted((home() / "cuts").glob("*.npz")):
        z = np.load(f)
        own.append(dict(move=z["move"], tint=z["tint"], single=z["single"], cuts=z["cuts"], skip=z["skip"] if "skip" in z else (), weight=1.0))
    if not own:
        return None
    marked = hand_marked()
    now = cut_settings()
    base, safe = f1(own + marked, now["move"], now["total"]), f1(marked, now["move"], now["total"]) if marked else 0.0
    best = (base, now["move"], now["total"])
    for mv in np.arange(.18, .321, .02):
        for tot in np.arange(.34, .521, .02):
            got = f1(own + marked, mv, tot)
            if got > best[0] + .002 and (not marked or f1(marked, mv, tot) >= safe - .001):
                best = (got, round(float(mv), 3), round(float(tot), 3))
    if best[0] <= base + .002:
        return None
    from ..analyzers import cuts

    cuts.save_fast(best[1], best[2])
    return f"Finds cuts better: {base * 100:.1f} to {best[0] * 100:.1f} out of 100."


def remember_cuts(name: str, video: Path, E: dict) -> None:
    """The cuts of an edit it made are known exactly: keep them to check the cut finder on."""
    import cv2

    from ..analyzers import cuts
    from ..device import detect_device
    from ..frames import load_frames

    px, py, pw, ph = E["pic"]
    fr = load_frames(video, E["w"], E["h"])[:, py:py + ph, px:px + pw]
    f96 = np.stack([cv2.resize(q, (96, 54), interpolation=cv2.INTER_AREA) for q in fr])
    single, _ = cuts.transnet_predict(np.stack([cv2.resize(q, (48, 27), interpolation=cv2.INTER_AREA) for q in f96]), detect_device())
    mv, tn = cuts.fast_scores(f96)
    d = home() / "cuts"
    d.mkdir(exist_ok=True)
    np.savez_compressed(d / f"{name}.npz", move=mv, tint=tn, single=single, cuts=[s["end"] for s in E["shots"][:-1]],
                        skip=[a for a, s in zip(E["shots"], E["shots"][1:]) for a in [a["end"]] if s.get("tr")] + [f[1] for s in E["shots"] for f in s.get("fx", ())])


# ------------------------------------------------------------------ practising

def finished(r: dict) -> bool:
    """A reel has had its loops: as many as were asked for, or by itself two when the score is decent by then, else three, however it came out. Only a 👎 or Train again opens it once more."""
    if r.get("ended") and not r.get("redo"):
        return True  # the user ended it
    n = r.get("passes", 0) - r.get("base", 0)
    if r.get("want"):
        return not r.get("redo") and n >= r["want"]
    return not r.get("redo") and (n >= LOOPS or n >= 2 and (r.get("best") or 0) >= DECENT)


def planned(r: dict) -> int:
    """How many loops a reel gets in all, going by its score so far."""
    n = max(0, r.get("passes", 0) - r.get("base", 0))
    if finished(r) or r.get("state") == "failed":
        return n
    return max(n + 1, r.get("want") or (2 if (r.get("best") or 0) >= DECENT else LOOPS))


def each(curve: list[dict]) -> float:
    """Seconds one loop takes, from the last ones that followed each other without a break."""
    gaps = [b["when"] - a["when"] for a, b in zip(curve, curve[1:])]
    gaps = [g for g in gaps if 60 < g < LONGEST][-20:]
    return float(np.mean(gaps)) if gaps else 20 * 60.0


class Trainer:
    """One thread. busy(): is the user's own work waiting or running?"""

    def __init__(self, busy: Callable[[], bool]) -> None:
        self.busy = busy
        self.lock = threading.Lock()
        self.wake = threading.Event()
        self.now: dict[str, Any] = {}
        self.began = 0.0  # when the loop that runs now began
        self.thread = threading.Thread(target=self._loop, name="trainer", daemon=True)

    # ---- state
    def _file(self) -> Path:
        return home() / "state.json"

    def state(self) -> dict:
        try:
            s = json.loads(self._file().read_text(encoding="utf-8"))
        except (OSError, ValueError):
            s = {}
        return {"reels": {}, "paused": False, "lessons": [], "curve": [], **s}

    def _change(self, fn: Callable[[dict], None]) -> None:
        with self.lock:
            s = self.state()
            fn(s)
            tmp = self._file().with_suffix(".tmp")
            tmp.write_text(json.dumps(s, ensure_ascii=False, indent=1), encoding="utf-8")
            tmp.replace(self._file())

    def public(self) -> dict:
        s = self.state()
        out = []
        for p in reels():
            r = s["reels"].get(rid(p), {})
            out.append({"name": p.name, "state": "now" if self.now.get("reel") == p.name else r.get("state", "waiting"), "first": r.get("first"),
                        "best": r.get("best"), "passes": r.get("passes", 0), "parts": r.get("parts"), "error": r.get("error"),
                        "result": r["result"] if r.get("result") and result(p).is_file() else None, "verdict": r.get("verdict"),
                        "judge": r.get("judge"), "finished": finished(r), "loops": r.get("passes", 0) - r.get("base", 0), "want": r.get("want"), "begun": r.get("begun", r.get("first"))})
        todo = self._next() is not None
        what = "paused" if s["paused"] else "training" if self.now else "waiting" if todo else "idle"
        film: dict[str, dict] = {}
        for p in reels():  # what to film next: the shots the most reels have no clip for
            for m in s["reels"].get(rid(p), {}).get("missing") or ():
                f = film.setdefault(m["title"], {**m, "reels": 0})
                f["reels"] += 1
        return {"week": week(s), "film": sorted(film.values(), key=lambda f: -f["reels"])[:8], "reels": out, "status": what, "now": self.now or None, "lessons": s["lessons"][::-1][:40], "curve": s["curve"][-60:]}

    def ahead(self, old: set[str] = frozenset()) -> dict:
        """How far the training is, for the page: loops done and planned, reels finished, seconds left.
        old: reels from before a fresh start. They count for as long as one of them is still in training."""
        s = self.state()
        A = [(p.name in old, s["reels"].get(rid(p), {})) for p in reels()]
        rest = any(o and planned(r) > max(0, r.get("passes", 0) - r.get("base", 0)) for o, r in A)
        R = [r for o, r in A if rest or not o]
        done, of = sum(max(0, r.get("passes", 0) - r.get("base", 0)) for r in R), sum(planned(r) for r in R)
        one = each(s["curve"])
        left = (of - done) * one - (min(time.time() - self.began, 0.9 * one) if self.now else 0)
        how = "nothing" if not R else "finished" if of == done else "paused" if s["paused"] else "running" if self.now else "waiting"
        return {"state": how, "done": done, "of": of, "ready": sum(planned(r) == max(0, r.get("passes", 0) - r.get("base", 0)) for r in R), "all": len(R), "left": round(max(0.0, left))}

    def pause(self, on: bool) -> None:
        self._change(lambda s: s.update(paused=on))
        self.wake.set()

    def judge(self, name: str, good: bool, parts: list[str], note: str = "") -> list[str]:
        """The user watched its edit of a reel: 👍 or 👎, and what was off. It learns from that, and a 👎 reel is practised
        again first, its video replaced by the next try."""
        p = next((q for q in reels() if q.name == name), None)
        plan = result(p).with_suffix(".json") if p else None
        if plan is None or not plan.is_file():
            raise FileNotFoundError(name)
        E = json.loads(plan.read_text(encoding="utf-8"))
        parts = [k for k in parts if k in PARTS]
        v = {k: 1 for k in PARTS} if good else {k: -1 for k in parts}
        said = taste.learn_verdict(E, v, note, p.stem)

        def put(s: dict) -> None:
            r = s["reels"].setdefault(rid(p), {})
            r["verdict"] = {"good": good, "parts": parts, "when": time.time()}
            if not good:
                r["redo"] = True
                if r.get("result"):
                    r["result"]["score"] = -1.0  # whatever it makes next is better than this
            for t in said or [("Liked" if good else "Did not like") + " this edit."]:
                s["lessons"].append({"when": time.time(), "reel": p.stem, "text": "You: " + t})

        self._change(put)
        self.wake.set()
        return said

    def _capcut(self) -> None:
        """Learn from what the user changed in CapCut, at most every ten minutes."""
        if time.time() - getattr(self, "_cc", 0) < 600:
            return
        self._cc = time.time()
        from . import capcut_learn

        s = self.state()
        seen = dict(s.get("capcut", {}))
        got = capcut_learn.scan(seen)
        if seen != s.get("capcut", {}) or got:
            def put(st: dict) -> None:
                st["capcut"] = seen
                for proj, t in got:
                    st["lessons"].append({"when": time.time(), "reel": proj, "text": "You, in CapCut: " + t})
                st["lessons"] = st["lessons"][-200:]

            self._change(put)

    def remove(self, name: str) -> bool:
        p = next((q for q in reels() if q.name == name), None)
        if p is None or self.now.get("reel") == name:
            return False
        result(p).unlink(missing_ok=True)
        result(p).with_suffix(".json").unlink(missing_ok=True)
        p.unlink()
        return True

    # ---- which reel next
    def _next(self) -> Path | None:
        """The reel that is trained on now: one with a 👎, then new ones, then those whose loops are not done. None: everything is finished, and it stops."""
        s = self.state()
        if s["paused"]:
            return None
        open_ = [(p, r) for p in reels() if (r := s["reels"].get(rid(p), {})).get("state") != "failed" and not finished(r)]
        if not open_:
            return None
        # one that went wrong waits until the others had their turn
        return min(open_, key=lambda q: (not q[1].get("redo"), q[1].get("passes", 0), q[1].get("tries", 0)))[0]

    def again(self, names: list[str] | None = None, loops: int | None = None) -> int:
        """Train again, on these reels or on all: their loops are counted from here. loops: exactly so many; None: it stops by itself after two or three."""
        L = [p for p in reels() if names is None or p.name in names]

        def put(s: dict) -> None:
            for p in L:
                r = s["reels"].setdefault(rid(p), {})
                r.update(base=r.get("passes", 0), want=loops, begun=r.get("best"), state="waiting", tries=0, ended=False)
        self._change(put)
        self.wake.set()
        return len(L)

    def end(self, names: list[str]) -> None:
        """No more training on these reels, also when one of them is in training now. What was learned stays."""
        L = [p for p in reels() if p.name in names]

        def put(s: dict) -> None:
            for p in L:
                s["reels"].setdefault(rid(p), {}).update(ended=True, redo=False)
        self._change(put)
        self.wake.set()

    def _loop(self) -> None:
        time.sleep(5)
        while True:
            p = None
            try:
                from . import backups

                backups.daily()
                self._capcut()
                p = None if self.busy() else self._next()
                if p is not None:
                    _awake(True)
                    self._practise(p)
            except Cancelled:
                log.info("training steps aside")
            except Exception as exc:
                log.exception("training on %s failed", p)
                if p is not None and p.exists():
                    why = str(getattr(exc, "message", exc))[:200]

                    def put(s: dict) -> None:  # one hiccup is forgiven; the next reel goes first
                        r = s["reels"].setdefault(rid(p), {})
                        r["tries"] = r.get("tries", 0) + 1
                        r.update(error=why, state="failed" if r["tries"] >= 3 else "waiting")

                    self._change(put)
                    try:
                        from . import vision

                        vision.free()
                    except Exception:
                        pass
            finally:
                self.now = {}
                _awake(False)
            if p is None or self.busy():
                self.wake.wait(4)
                self.wake.clear()

    # ---- one reel
    def _show(self, p: Path, E: dict, score: float, work: Path, say) -> dict | None:
        """Keep a video of the edit, unless an earlier one was better: {score, when}."""
        from . import critic, engine

        out, had = result(p), self.state()["reels"].get(rid(p), {}).get("result")
        if had and out.is_file() and had["score"] >= score and had.get("code") == CODE:
            return had
        try:
            S = critic.small(E, 1280)
            of = len(S["shots"])
            work.mkdir(parents=True, exist_ok=True)
            engine.render(S, work, lambda t: say("Making the video to show you", (int(t.split()[1]) - 1) / of), quick=True)
            from ..ffmpeg import ffmpeg

            tmp = out.with_suffix(".part.mp4")
            ffmpeg(["-i", str(work / "final.mp4"), "-c:v", "libx264", "-preset", "fast", "-crf", "20", "-pix_fmt", "yuv420p", "-c:a", "copy",
                    "-movflags", "+faststart", str(tmp)], what="result")
            tmp.replace(out)
            out.with_suffix(".json").write_text(json.dumps(E, ensure_ascii=False, default=str), encoding="utf-8")
            return {"score": score, "when": time.time(), "code": CODE, "has": features(E)}
        except Cancelled:
            raise
        except Exception as exc:  # being watched, or the disk is full: what was learned still counts
            log.warning("no video of the edit of %s: %s", p.name, exc)
            return had if out.is_file() else None
        finally:
            shutil.rmtree(work, ignore_errors=True)

    def _practise(self, p: Path) -> None:
        from . import critic, plan, remake, vision

        key = rid(p)

        class Stop:  # looks like a threading.Event: set when the user needs the computer, pauses, or ends it
            @staticmethod
            def is_set() -> bool:
                s = self.state()
                return self.busy() or s["paused"] or bool(s["reels"].get(key, {}).get("ended"))

        began = time.monotonic()
        self.began = time.time()

        def say(text: str, part: float = 0.0) -> None:
            if Stop.is_set():
                raise Cancelled()
            if time.monotonic() - began > LONGEST:
                raise TimeoutError(f"It took more than {LONGEST // 60} minutes.")
            self.now = {"reel": p.name, "text": text, "part": round(part, 3)}

        say("Opening the reel")
        labels = {**remake.LABELS}
        root = home() / "work"

        def on(ev: dict) -> None:
            if ev.get("type") == "stage" and ev.get("status") == "running":
                self.now = {"reel": p.name, "text": labels.get(ev["stage"], ""), "part": 0.0}
            elif ev.get("type") == "progress":
                self.now = {**self.now, "reel": p.name, "part": ev["progress"]}

        opts = remake.RemakeOptions(str(p), root, phase="study")
        rep = remake.run(opts, on_event=on, cancel=Stop())  # type: ignore[arg-type]
        say("Choosing clips")
        pr, sd, lib, ev, fixed, lay = remake.prepare(rep.out_dir, [], lambda i, n: say("Watching your clips", i / n))
        E = plan.make(sd, lib, ev, fixed, round(pr.fps), (pr.width, pr.height), lay.original_wav, True)
        from . import needs

        missing = [{"title": r["title"], "tip": r["tip"], "move": bool(r.get("move"))}
                   for r in needs.shot_list(sd["shots"], pr.fps, lib) if r["clip"] is None and (not r["quick"] or r.get("move"))]
        best, marks, got = critic.improve(E, sd["shots"], rep.out_dir / "practice", ROUNDS, say, reel=rep.out_dir)
        show = self._show(p, best, got["scores"][-1], rep.out_dir / "shown", say)
        say("Learning from it", .5)
        said = taste.learn_practice(got["pairs"], got["changes"], best)
        if got.get("judge"):
            said += taste.learn_judge(got["judge"])
            result(p).with_suffix(".judge.json").write_text(json.dumps(got["judge"], ensure_ascii=False, default=str), encoding="utf-8")
        small = critic.small(best)
        critic.engine.render(small, rep.out_dir / "practice", lambda t: say("Learning from it", .7), quick=True)  # the one that won, not the last one tried
        remember_cuts(rep.reel_id, rep.out_dir / "practice" / "final.mp4", small)
        said += [x for x in [tune_cuts()] if x]
        shutil.rmtree(rep.out_dir / "practice", ignore_errors=True)
        vision.free()
        first, last = got["scores"][0], got["scores"][-1]

        def put(s: dict) -> None:
            r = s["reels"].setdefault(key, {})
            before = r.get("best")
            r.update(state="done", tries=0, first=r.get("first", first), best=max(last, before or 0), passes=r.get("passes", 0) + 1, parts=marks["parts"],
                     gain=last - (before if before is not None else first), error=None, result=show, redo=False, missing=missing, code=CODE,
                     judge={"match": got["judge"]["match"], "scores": got["judge"]["scores"]} if got.get("judge") else r.get("judge"))
            for t in said:
                s["lessons"].append({"when": time.time(), "reel": p.stem, "text": t})
            s["lessons"] = s["lessons"][-200:]
            known = [q["best"] for q in s["reels"].values() if q.get("best")]
            s["curve"].append({"when": time.time(), "reel": p.stem, "start": first, "end": last, "avg": round(float(np.mean(known)), 1)})
            s["curve"] = s["curve"][-300:]

        self._change(put)


def features(E: dict) -> list[str]:
    """What is in an edit, in a few words: for the results on the Train page."""
    sh = E["shots"]
    count = {
        "hand swipe": sum(s.get("tr") == "hand" for s in sh),
        "speed ramp": sum(s.get("ramp") is not None for s in sh),
        "beat punch": sum(len(s.get("pulse") or ()) for s in sh),
        "flash on you": sum(f[0] == "pflash" for s in sh for f in s.get("fx") or ()),
        "spotlight": sum(f[0] == "spot" for s in sh for f in s.get("fx") or ()),
        "3D push": sum(f[0] == "depth" for s in sh for f in s.get("fx") or ()),
        "word behind you": sum(bool(w.get("behind")) for w in E["words"]),
    }
    many = {"hand swipe": "hand swipes", "speed ramp": "speed ramps", "beat punch": "beat punches", "flash on you": "flashes on you",
            "spotlight": "spotlights", "3D push": "3D pushes", "word behind you": "words behind you"}
    out = [f"{v} {many[k] if v > 1 else k}" for k, v in count.items() if v]
    fonts = {w.get("font", "") for w in E["words"] if not w.get("behind")}
    from .fontguess import REEL_FONTS

    named = {v: k for k, vs in REEL_FONTS.items() for v in vs}
    serif = next((named.get(f, f.split("-")[0]) for f in fonts if f and not f.startswith(("InterTight", "Anton"))), None)
    return out + ([f"{serif} captions"] if serif else [])


def week(s: dict, now: float | None = None) -> dict:
    """The last seven days in numbers: practice rounds, reels, how much better its edits got, and what it learned."""
    now = now or time.time()
    c = [q for q in s.get("curve", ()) if q["when"] > now - 7 * 86400]
    les = [q for q in s.get("lessons", ()) if q["when"] > now - 7 * 86400]
    votes = [r["verdict"] for r in s.get("reels", {}).values() if r.get("verdict") and r["verdict"]["when"] > now - 7 * 86400]
    return {"rounds": len(c), "reels": len({q["reel"] for q in c}), "gain": round(float(np.mean([q["end"] - q["start"] for q in c])), 1) if c else 0.0,
            "avg": c[-1]["avg"] if c else None, "was": c[0]["avg"] if c else None, "lessons": len(les),
            "liked": sum(v["good"] for v in votes), "disliked": sum(not v["good"] for v in votes)}


def _awake(on: bool) -> None:
    """Keep the computer from falling asleep while it practises (the screen may go dark), and at full speed: Windows slows
    down programs without a window ("efficiency mode") while someone uses the computer."""
    if sys.platform == "win32":
        try:
            ctypes.windll.kernel32.SetThreadExecutionState(0x80000000 | (0x1 if on else 0))
            full_speed()
        except Exception:  # pragma: no cover
            pass


def full_speed() -> None:
    """Turn efficiency mode off for this program."""
    if sys.platform != "win32":
        return

    class State(ctypes.Structure):
        _fields_ = [("Version", ctypes.c_ulong), ("ControlMask", ctypes.c_ulong), ("StateMask", ctypes.c_ulong)]

    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.GetCurrentProcess.restype = ctypes.c_void_p
    k.SetProcessInformation.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p, ctypes.c_ulong]
    k.SetPriorityClass.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
    me = k.GetCurrentProcess()
    st = State(1, 0x1 | 0x4, 0)  # speed and timer: never throttled
    if not k.SetProcessInformation(me, 4, ctypes.byref(st), ctypes.sizeof(st)):  # 4: ProcessPowerThrottling
        log.warning("efficiency mode stays on: error %s", ctypes.get_last_error())
    k.SetPriorityClass(me, 0x20)  # normal, not "background"
