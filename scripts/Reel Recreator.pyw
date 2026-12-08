"""Double-click to open Reel Recreator: starts it if it is not running yet, then opens it in the browser. No console window."""
import subprocess
import sys
import time
import urllib.request
import webbrowser
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
URL = "http://127.0.0.1:8765/"


def up() -> bool:
    try:
        with urllib.request.urlopen(URL + "api/health", timeout=20) as r:
            return r.status == 200
    except OSError:
        return False


if not up():
    log = open(ROOT / ".cache-reelforge.log", "w", encoding="utf-8")
    subprocess.Popen([str(Path(sys.executable).with_name("reelforge.exe")), "ui", "--no-browser", "--out", str(ROOT / "out")],
                     cwd=ROOT, stdout=log, stderr=log, creationflags=subprocess.CREATE_NO_WINDOW | subprocess.DETACHED_PROCESS)
    for _ in range(60):
        time.sleep(1)
        if up():
            break
webbrowser.open(URL)
