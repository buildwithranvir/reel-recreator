"""Shut down on the page: the work can go on later, and only programs of our own are ended."""
from __future__ import annotations

import subprocess
import sys
import threading
import time
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from reelforge import speed
from reelforge.api import off
from reelforge.api.server import create_app

H = {"X-ReelForge": "1"}


@pytest.fixture()
def app(tmp_path):
    return create_app(tmp_path / "out", db_path=tmp_path / "jobs.sqlite3", start_worker=False, labels=tmp_path / "l")


def test_only_our_own_page_shuts_it_down(app):
    called = threading.Event()
    c = TestClient(app)
    assert c.post("/api/shutdown", headers=H).status_code == 400  # not started by serve()
    app.state.leave = lambda maker, worker: called.set()
    assert c.post("/api/shutdown").status_code == 403
    assert c.post("/api/shutdown", headers=H | {"Origin": "https://evil.example"}).status_code == 403
    assert not called.is_set()
    assert c.post("/api/shutdown", headers=H).json() == {"ok": True}
    assert called.wait(5)


def test_work_is_stopped_so_that_it_can_go_on(app):
    store = app.state.store
    jid = store.create("x.mp4", {"kind": "remake", "resumed": 3})
    store.update(jid, status="running")
    maker = SimpleNamespace(now="v1")

    def stop(vid):
        assert vid == "v1"
        threading.Timer(0.3, lambda: setattr(maker, "now", None)).start()

    maker.stop = stop
    off.settle(maker, SimpleNamespace(current=jid, store=store), wait=5)
    assert maker.now is None
    assert store.recover() == [jid]  # goes on at the next start, though it was started again three times before


def test_it_does_not_wait_for_ever():
    t = time.time()
    off.settle(SimpleNamespace(now="v1", stop=lambda v: None), SimpleNamespace(current=None), wait=0.3)
    assert time.time() - t < 3


@pytest.mark.skipif(sys.platform != "win32", reason="Windows only")
def test_programs_of_the_user_stay_open(monkeypatch):
    import os

    p = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
    try:
        assert p.pid in off.helpers()
        monkeypatch.setattr(speed, "_all", lambda: [(p.pid, os.getpid(), "CapCut.exe"), (p.pid, os.getpid(), "chrome.exe"), (p.pid, 1, "ffmpeg.exe")])
        assert off.helpers() == []
        monkeypatch.setattr(speed, "_all", lambda: [(4, os.getpid(), "python.exe")])  # older than the app, or not ours to look at
        assert off.helpers() == []
    finally:
        p.kill()
        p.wait()
