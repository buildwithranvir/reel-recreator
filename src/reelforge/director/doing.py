"""What the tool is doing at this very moment, in plain words. Every part says it here; the page shows it.

Only the thread that makes a video is listened to, so work in the background does not mix in.
"""
from __future__ import annotations

import os
import subprocess
import tempfile
import threading
from contextlib import contextmanager
from pathlib import Path
from typing import Callable, Iterator

from ..ffmpeg import _CREATE_NO_WINDOW

_here = threading.local()


@contextmanager
def told(f: Callable[[dict], None]) -> Iterator[None]:
    """While open, f gets everything this thread says. If f raises (the user pressed Stop), the work ends there."""
    _here.f = f
    try:
        yield
    finally:
        _here.f = None


def _tell(d: dict) -> None:
    if f := getattr(_here, "f", None):
        f(d)


def say(what: str, about: str = "", by: str = "") -> None:
    """A new thing begins."""
    _tell({"what": what, "about": about, "by": by})


def now(detail: str = "", n: float | None = None, of: float | None = None, by: str = "") -> None:
    """How far the thing being done is."""
    _tell({k: v for k, v in (("detail", detail), ("n", n), ("of", of), ("by", by)) if v or v == 0})


def result(text: str) -> None:
    """What came out of the thing being done."""
    _tell({"result": text})


_heavy = threading.RLock()


@contextmanager
def turn() -> Iterator[None]:
    """For drawing and cutting: when two videos are made at the same time, they take turns, as the laptop has memory for one."""
    while not _heavy.acquire(timeout=1):
        now("waiting for its turn, the other video is being drawn")  # Stop works here too
    try:
        yield
    finally:
        _heavy.release()


def _end(p: subprocess.Popen) -> None:
    """Ends a program we started, and what it started itself."""
    if os.name == "nt":
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(p.pid)], capture_output=True, creationflags=_CREATE_NO_WINDOW)
    if p.poll() is None:
        p.kill()


def run(cmd: list[str], line: Callable[[str], None], wait: float) -> tuple[int, str, str]:
    """Runs a program and hands over each line while it works: (code, output, errors). Never leaves it running."""
    with tempfile.TemporaryFile() as err:
        p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=err, text=True, encoding="utf-8", errors="replace", creationflags=_CREATE_NO_WINDOW)
        late = threading.Event()
        clock = threading.Timer(wait, lambda: (late.set(), _end(p)))
        clock.daemon = True
        clock.start()
        out = []
        try:
            for x in p.stdout:
                out.append(x)
                line(x)
            p.wait()
        finally:
            clock.cancel()
            if p.poll() is None:
                _end(p)
                p.wait()
            p.stdout.close()
        if late.is_set():
            raise subprocess.TimeoutExpired(cmd, wait)
        err.seek(0)
        return p.returncode, "".join(out), err.read().decode("utf-8", "replace")


def outside(text: str | None = None, me: int | None = None) -> int | None:
    """Connections to other computers that this app and the AI have open right now. None: it could not be looked up."""
    if text is None:
        try:
            text = subprocess.run(["netstat", "-ano"], capture_output=True, text=True, errors="replace", timeout=20, creationflags=_CREATE_NO_WINDOW).stdout
        except (OSError, subprocess.TimeoutExpired):
            return None
    rows = [r for r in (x.split() for x in text.splitlines()) if len(r) == 5 and r[0] == "TCP"]
    if not rows:
        return None
    home = lambda a: a.startswith(("127.", "[::1]", "0.0.0.0", "[::]", "*"))
    listens = {r[1].rsplit(":", 1)[1]: r[4] for r in rows if home(r[2]) and r[2].endswith(":0") and home(r[1])}
    ours = {str(me or os.getpid())} | ({listens["11434"]} if "11434" in listens else set())  # this app, Ollama
    ours |= {listens[r[2].rsplit(":", 1)[1]] for r in rows if r[4] == listens.get("11434") and r[2].rsplit(":", 1)[1] in listens}  # and the model it runs
    return sum(r[4] in ours and not home(r[2]) and not r[2].endswith(":0") for r in rows)
