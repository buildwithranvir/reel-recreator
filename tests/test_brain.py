"""The AI programs around the app: started when they are needed, and none is left behind."""
import subprocess
import sys
import time
import urllib.error

import pytest

from reelforge.director import brain


class Up:
    status = 200

    def __enter__(self):
        return self

    def __exit__(self, *_):
        pass


def test_ollama_is_started_once_when_it_is_not_running(tmp_path, monkeypatch):
    started = []
    (tmp_path / "Programs" / "Ollama").mkdir(parents=True)
    (tmp_path / "Programs" / "Ollama" / "ollama.exe").write_text("x")
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setattr(brain, "_tried", -1e9)

    def get(url, timeout=0):
        if not started:
            raise urllib.error.URLError("refused")
        return Up()
    monkeypatch.setattr(brain.urllib.request, "urlopen", get)
    monkeypatch.setattr(brain.subprocess, "Popen", lambda a, **k: started.append((a[1], k["env"]["OLLAMA_HOST"])))
    assert brain.wake() and brain.wake()
    assert started == [("serve", "127.0.0.1:11434")]  # reachable from this computer only


def test_without_ollama_it_says_so_and_does_not_wait(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setattr(brain, "_tried", -1e9)
    monkeypatch.setattr(brain.shutil, "which", lambda n: None)

    def get(url, timeout=0):
        raise urllib.error.URLError("refused")
    monkeypatch.setattr(brain.urllib.request, "urlopen", get)
    monkeypatch.setattr(brain.subprocess, "Popen", lambda *a, **k: 1 / 0)
    assert brain.wake() is False


@pytest.mark.skipif(sys.platform != "win32", reason="Windows only")
def test_the_ai_ends_with_the_app_even_when_the_app_is_ended_the_hard_way():
    app = "import subprocess,sys,time;from reelforge.director import brain;p=subprocess.Popen([sys.executable,'-c','import time;time.sleep(60)']);print(p.pid if brain.tie(p) else 0,flush=True);time.sleep(60)"
    a = subprocess.Popen([sys.executable, "-c", app], stdout=subprocess.PIPE, text=True)
    pid = int(a.stdout.readline())
    there = lambda: str(pid) in subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/NH"], capture_output=True, text=True).stdout
    assert pid and there()
    a.kill()
    a.wait(10)
    until = time.time() + 10
    while there() and time.time() < until:
        time.sleep(0.2)
    assert not there()
