"""Full speed on Windows laptops.

Windows takes programs without a window of their own for background work and keeps them on the slow cores at a low clock: about six
times slower here. A program may say that its work matters (SetProcessInformation, ProcessPowerThrottling). That does not pass to the
programs it starts, so a small thread says it for each of them. On battery Windows keeps deciding.
"""
from __future__ import annotations

import ctypes
import logging
import os
import sys
import threading

log = logging.getLogger(__name__)
EVERY = 0.4  # seconds between looks for new programs
_on = threading.Lock()


class _State(ctypes.Structure):
    _fields_ = [("Version", ctypes.c_ulong), ("ControlMask", ctypes.c_ulong), ("StateMask", ctypes.c_ulong)]


def plugged_in() -> bool:
    if sys.platform != "win32":
        return True
    b = (ctypes.c_ubyte * 12)()
    return not ctypes.windll.kernel32.GetSystemPowerStatus(ctypes.byref(b)) or b[0] != 0


def full(pid: int) -> bool:
    """This program is not background work."""
    if sys.platform != "win32":
        return False
    k = ctypes.windll.kernel32
    k.OpenProcess.restype = ctypes.c_void_p
    h = k.OpenProcess(0x0200, False, pid)  # PROCESS_SET_INFORMATION
    if not h:
        return False
    try:
        s = _State(1, 1, 0)  # execution speed: decided here, not slowed
        return bool(k.SetProcessInformation(ctypes.c_void_p(h), 4, ctypes.byref(s), ctypes.sizeof(s)))
    finally:
        k.CloseHandle(ctypes.c_void_p(h))


class _Entry(ctypes.Structure):
    _fields_ = [("dwSize", ctypes.c_ulong), ("cntUsage", ctypes.c_ulong), ("pid", ctypes.c_ulong), ("heap", ctypes.c_size_t), ("module", ctypes.c_ulong),
                ("threads", ctypes.c_ulong), ("parent", ctypes.c_ulong), ("pri", ctypes.c_long), ("flags", ctypes.c_ulong), ("exe", ctypes.c_wchar * 260)]


def _all() -> list[tuple[int, int, str]]:
    """(number, number of the one that started it, file name) of every program."""
    k = ctypes.windll.kernel32
    k.CreateToolhelp32Snapshot.restype = ctypes.c_void_p
    snap = ctypes.c_void_p(k.CreateToolhelp32Snapshot(2, 0))
    out = []
    e = _Entry()
    e.dwSize = ctypes.sizeof(e)
    more = k.Process32FirstW(snap, ctypes.byref(e))
    while more:
        out.append((e.pid, e.parent, e.exe))
        more = k.Process32NextW(snap, ctypes.byref(e))
    k.CloseHandle(snap)
    return out


def unslow(*names: str) -> None:
    """Helpers of ours that somebody else started, such as Ollama: no background work either, as long as the laptop is plugged in."""
    if sys.platform == "win32" and plugged_in():
        for pid, _, exe in _all():
            if exe.lower() in names:
                full(pid)


def family() -> set[int]:
    """This program and every program started by it, or by those."""
    kids: dict[int, list[int]] = {}
    for pid, parent, _ in _all():
        kids.setdefault(parent, []).append(pid)
    out, todo = set(), [os.getpid()]
    while todo:
        pid = todo.pop()
        if pid not in out:
            out.add(pid)
            todo += kids.get(pid, [])
    return out


def keep() -> bool:
    """Full speed for this program and everything it starts, from now on. Safe to call again."""
    if sys.platform != "win32" or not _on.acquire(blocking=False):
        return False

    def loop() -> None:
        done: set[int] = set()
        while not stop.wait(EVERY if plugged_in() else 20):
            if not plugged_in():
                done = set()
                continue
            now = family()
            for pid in now - done:
                full(pid)
            done = now  # a number that comes back later is a new program

    stop = threading.Event()
    if plugged_in():
        full(os.getpid())
    threading.Thread(target=loop, name="full-speed", daemon=True).start()
    return True
