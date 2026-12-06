"""`reelforge doctor`: environment checks with a pass/warn/fail table and concrete fixes."""

from __future__ import annotations

import importlib.metadata as md
import os
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Literal, Optional

from . import ffmpeg
from .paths import models_dir, reelforge_home

Status = Literal["pass", "warn", "fail"]
_NOWIN = getattr(subprocess, "CREATE_NO_WINDOW", 0)


@dataclass
class Check:
    name: str
    status: Status
    detail: str
    fix: str = ""


# default install folders, for shells opened before an installer updated PATH
_FALLBACK_DIRS = {"node": [os.path.join(os.environ.get("ProgramFiles", r"C:\Program Files"), "nodejs")]}


def _cmd_version(exe: str, *args: str) -> Optional[str]:
    path = shutil.which(exe)
    if not path and sys.platform == "win32":
        for d in _FALLBACK_DIRS.get(exe, []):
            cand = os.path.join(d, exe + ".exe")
            if os.path.isfile(cand):
                path = cand
                break
    if not path:
        return None
    try:
        out = subprocess.run([path, *args], capture_output=True, text=True, timeout=20, creationflags=_NOWIN)
        return (out.stdout or out.stderr).strip().splitlines()[0]
    except Exception:
        return None


def _file_version_windows(exe: Path) -> str:
    try:
        import ctypes
        from ctypes import wintypes

        size = ctypes.windll.version.GetFileVersionInfoSizeW(str(exe), None)
        if not size:
            return ""
        buf = ctypes.create_string_buffer(size)
        ctypes.windll.version.GetFileVersionInfoW(str(exe), 0, size, buf)
        ptr, ln = ctypes.c_void_p(), wintypes.UINT()
        ctypes.windll.version.VerQueryValueW(buf, "\\", ctypes.byref(ptr), ctypes.byref(ln))
        ffi = ctypes.cast(ptr, ctypes.POINTER(ctypes.c_uint32 * 13)).contents
        ms, ls = ffi[2], ffi[3]
        return f"{ms >> 16}.{ms & 0xFFFF}.{ls >> 16}.{ls & 0xFFFF}"
    except Exception:
        return ""


def find_premiere() -> list[tuple[str, str]]:
    """[(path, version)] of installed Premiere Pro builds."""
    found = []
    if sys.platform == "win32":
        for base in (os.environ.get("ProgramFiles", r"C:\Program Files"), r"C:\Program Files (x86)"):
            for d in Path(base, "Adobe").glob("Adobe Premiere Pro*"):
                exe = d / "Adobe Premiere Pro.exe"
                if exe.is_file():
                    found.append((str(exe), _file_version_windows(exe) or d.name))
    elif sys.platform == "darwin":
        for d in Path("/Applications").glob("Adobe Premiere Pro*"):
            app = next(d.glob("*.app"), None)
            if app:
                found.append((str(app), d.name))
    return found


PACKAGES = ["torch", "torchaudio", "demucs", "faster-whisper", "ctranslate2", "transnetv2-pytorch", "beat-this",
            "scenedetect", "paddleocr", "paddlepaddle", "easyocr", "yt-dlp", "opentimelineio", "otio-fcp-adapter",
            "fastapi", "uvicorn", "pydantic", "numpy", "opencv-python-headless", "soundfile"]


def run_checks() -> list[Check]:
    checks: list[Check] = []
    v = sys.version_info
    checks.append(Check("Python", "pass" if (v.major, v.minor) == (3, 11) else "warn", sys.version.split()[0],
                        "" if (v.major, v.minor) == (3, 11) else "Use Python 3.11 (`uv python install 3.11`)."))

    for tool in ("ffmpeg", "ffprobe"):
        ver = ffmpeg.version(tool)
        checks.append(Check(tool, "pass" if ver else "fail", ver or "not found",
                            "" if ver else "Install ffmpeg (Windows: `winget install Gyan.FFmpeg`; macOS: "
                                           "`brew install ffmpeg`; Linux: `sudo apt install ffmpeg`)."))

    missing = []
    vers = []
    for p in PACKAGES:
        try:
            vers.append(f"{p} {md.version(p)}")
        except md.PackageNotFoundError:
            missing.append(p)
    checks.append(Check("Python packages", "fail" if missing else "pass",
                        ("missing: " + ", ".join(missing)) if missing else f"{len(vers)} pinned packages present",
                        "Run `uv sync --extra paddle` in the project folder." if missing else ""))

    try:
        import torch

        if torch.cuda.is_available():
            props = torch.cuda.get_device_properties(0)
            checks.append(Check("Torch device", "pass", f"CUDA {torch.version.cuda} · {props.name} · "
                                f"{props.total_memory / 1024**3:.1f} GB (torch {torch.__version__})"))
        elif getattr(torch.backends, "mps", None) and torch.backends.mps.is_available():
            checks.append(Check("Torch device", "pass", "Apple MPS"))
        else:
            fix = ""
            if shutil.which("nvidia-smi"):
                fix = ("An NVIDIA GPU is present but torch is CPU-only: reinstall with `uv sync` (the project pins "
                       "the CUDA 12.8 wheel index).")
            checks.append(Check("Torch device", "warn", f"CPU only (torch {torch.__version__})",
                                fix or "Runs on CPU (slower). For NVIDIA GPUs install the driver from "
                                       "https://www.nvidia.com/Download/index.aspx"))
    except Exception as exc:
        checks.append(Check("Torch device", "fail", f"torch import failed: {exc}", "Run `uv sync`."))

    try:
        from .device import add_cuda_dll_dirs

        add_cuda_dll_dirs()
        import ctranslate2

        n = ctranslate2.get_cuda_device_count()
        checks.append(Check("faster-whisper GPU", "pass" if n else "warn",
                            f"ctranslate2 {ctranslate2.__version__}: {n} CUDA device(s)",
                            "" if n else "Whisper will run on CPU (int8)."))
    except Exception as exc:
        checks.append(Check("faster-whisper GPU", "warn", f"ctranslate2 check failed: {exc}", "Run `uv sync`."))

    try:
        from .modelstore import specs

        ss = specs()
        missing_m = [s.label for s in ss if not s.is_cached()]
        checks.append(Check("Model cache", "warn" if missing_m else "pass",
                            (f"{len(ss) - len(missing_m)}/{len(ss)} cached in {models_dir()}" +
                             (f"; missing: {', '.join(missing_m)}" if missing_m else "")),
                            "Run `reelforge models download` (or they download on first use)." if missing_m else ""))
    except Exception as exc:
        checks.append(Check("Model cache", "warn", f"could not inspect: {exc}"))

    node = _cmd_version("node", "--version")
    checks.append(Check("Node.js", "pass" if node else "warn", node or "not found",
                        "" if node else "Only needed to rebuild the web UI: `winget install OpenJS.NodeJS.LTS`."))
    dist = Path(__file__).resolve().parent / "webui"
    checks.append(Check("Web UI build", "pass" if (dist / "index.html").is_file() else "warn",
                        str(dist) if (dist / "index.html").is_file() else "not built",
                        "" if (dist / "index.html").is_file() else "cd ui && npm ci && npm run build"))

    prem = find_premiere()
    checks.append(Check("Premiere Pro", "pass" if prem else "warn",
                        "; ".join(f"{v} ({p})" for p, v in prem) if prem else "not found on this machine",
                        "" if prem else "Install Premiere Pro (Creative Cloud) to open exports/timeline.xml. "
                                        "Exports are still written without it."))

    browsers = []
    if sys.platform == "win32":
        appdata = os.environ.get("APPDATA", "")
        if Path(appdata, "Mozilla", "Firefox", "Profiles").is_dir():
            browsers.append("firefox (profile found)")
        for name, p in (("chrome", r"C:\Program Files\Google\Chrome\Application\chrome.exe"),
                        ("edge", r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe")):
            if Path(p).is_file():
                browsers.append(name)
    has_ff = any(b.startswith("firefox") for b in browsers)
    checks.append(Check("Instagram cookies", "pass" if has_ff else "warn",
                        ", ".join(browsers) or "no supported browser found",
                        "" if has_ff else "Chrome/Edge cookies are often unreadable on Windows. Install Firefox and "
                                          "log in to Instagram, or pass --cookies cookies.txt."))

    home = reelforge_home()
    home.mkdir(parents=True, exist_ok=True)
    free = shutil.disk_usage(home).free / 1e9
    checks.append(Check("Disk space", "pass" if free > 10 else "warn", f"{free:.0f} GB free at {home}",
                        "" if free > 10 else "Models need ~6 GB; each reel ~0.5 GB."))
    return checks


def print_table(checks: list[Check]) -> int:
    from rich.console import Console
    from rich.table import Table

    t = Table(title="reelforge doctor", show_lines=False)
    t.add_column("Check")
    t.add_column("Status")
    t.add_column("Detail", overflow="fold")
    t.add_column("Fix", overflow="fold")
    style = {"pass": "[green]PASS[/]", "warn": "[yellow]WARN[/]", "fail": "[red]FAIL[/]"}
    for c in checks:
        t.add_row(c.name, style[c.status], c.detail, c.fix)
    Console().print(t)
    return 1 if any(c.status == "fail" for c in checks) else 0
