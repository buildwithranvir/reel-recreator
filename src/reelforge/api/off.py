"""Shutting the app down from its own page: the work is stopped where it can go on later, and nothing stays behind."""
from __future__ import annotations

import ctypes
import json
import logging
import os
import subprocess
import sys
import time
import urllib.request
from typing import Any

from .. import speed
from ..ffmpeg import _CREATE_NO_WINDOW

log = logging.getLogger(__name__)
WAIT = 8.0  # seconds the work gets to stop by itself
# Only these are ended. CapCut or a browser that was opened from the app belongs to the user and stays open.
HELPERS = {"ffmpeg", "ffprobe", "node", "python", "pythonw", "ollama", "llama-server", "yt-dlp"}


def _born(pid: int) -> int:
    """When a program was started. 0: not known."""
    k = ctypes.windll.kernel32
    k.OpenProcess.restype = ctypes.c_void_p
    h = k.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not h:
        return 0
    try:
        t = [ctypes.c_uint64() for _ in range(4)]
        return t[0].value if k.GetProcessTimes(ctypes.c_void_p(h), *(ctypes.byref(x) for x in t)) else 0
    finally:
        k.CloseHandle(ctypes.c_void_p(h))


def helpers() -> list[int]:
    """Programs this app started itself and that still run."""
    if sys.platform != "win32":
        return []
    me = os.getpid()
    mine = _born(me)  # Windows gives numbers out again: what is older than the app was not started by it
    return [pid for pid, parent, exe in speed._all() if parent == me and exe.lower().removesuffix(".exe") in HELPERS and _born(pid) >= mine > 0]


def _let_go() -> None:
    """An Ollama the user started keeps running, but gives back the memory our models take."""
    from ..director import brain, brief, videos

    try:
        with urllib.request.urlopen(f"{brain.OLLAMA}/api/ps", timeout=2) as r:
            there = {m["name"] for m in json.load(r)["models"]}
        for name in there & {videos.GEMMA, brief.MODEL}:
            q = urllib.request.Request(f"{brain.OLLAMA}/api/generate", json.dumps({"model": name, "keep_alive": 0}).encode(), {"Content-Type": "application/json"})
            urllib.request.urlopen(q, timeout=5).close()
    except (OSError, ValueError, KeyError):
        pass


def settle(maker: Any, worker: Any, wait: float = WAIT) -> None:
    """The video being made stops as with Stop, so it can be continued. A reel that is worked on goes on by itself at the next start."""
    if (vid := maker.now) and " " not in vid:  # with a space in it, it is only writing texts or a project
        maker.stop(vid)
    if jid := worker.current:
        worker.store.set_option(jid, resumed=0)  # shut down on purpose is not a crash
    until = time.time() + wait
    while maker.now and time.time() < until:
        time.sleep(0.1)


def leave(maker: Any, worker: Any) -> None:
    """Does not come back."""
    try:
        time.sleep(0.4)  # the page gets its answer first
        settle(maker, worker)
        _let_go()
        for pid in helpers():
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(pid)], capture_output=True, creationflags=_CREATE_NO_WINDOW, timeout=10)
    except Exception:
        log.exception("not everything could be ended")
    finally:
        log.info("shut down from the page")
        logging.shutdown()
        os._exit(0)
