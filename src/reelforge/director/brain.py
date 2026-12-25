"""The free AI on this computer: a small open model run by llama.cpp, reachable only from this computer, started when needed."""
from __future__ import annotations

import base64
import json
import logging
import re
import os
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

from .. import speed
from . import doing
from ..ffmpeg import _CREATE_NO_WINDOW
from ..paths import models_dir

log = logging.getLogger(__name__)
MODEL, EYES = "Qwen3.5-9B-Q4_K_M.gguf", "qwen3.5-9b-mmproj-F16.gguf"


def home() -> Path:
    return models_dir() / "brain"


def program() -> Path | None:
    return next(iter(sorted(home().glob("llama-*/**/llama-server.exe"), reverse=True)), None)


def ready() -> str:
    """Empty when it can think, otherwise what is missing."""
    if not program():
        return "the program that runs the AI is not installed"
    return "" if (home() / MODEL).is_file() else "the AI model is not downloaded"


def tie(p: subprocess.Popen) -> bool:
    """Ends the AI together with the app, however the app ends; or it would stay behind and keep the graphics card's memory."""
    global _job
    if sys.platform != "win32":
        return False
    import ctypes
    from ctypes import wintypes as w

    class Basic(ctypes.Structure):
        _fields_ = [("a", ctypes.c_int64), ("b", ctypes.c_int64), ("flags", w.DWORD), ("c", ctypes.c_size_t), ("d", ctypes.c_size_t), ("e", w.DWORD), ("f", ctypes.c_size_t), ("g", w.DWORD), ("h", w.DWORD)]

    class Limits(ctypes.Structure):
        _fields_ = [("basic", Basic), ("io", ctypes.c_uint64 * 6), ("m", ctypes.c_size_t * 4)]
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.CreateJobObjectW.restype, k.CreateJobObjectW.argtypes = w.HANDLE, [w.LPVOID, w.LPCWSTR]
    k.SetInformationJobObject.argtypes = [w.HANDLE, ctypes.c_int, w.LPVOID, w.DWORD]
    k.AssignProcessToJobObject.argtypes = [w.HANDLE, w.HANDLE]
    if _job is None:
        job, limits = k.CreateJobObjectW(None, None), Limits()
        limits.basic.flags = 0x2000  # when the last one who holds the job is gone, everything in it ends
        if not job or not k.SetInformationJobObject(job, 9, ctypes.byref(limits), ctypes.sizeof(limits)):
            return False
        _job = job  # held until the app ends
    return bool(k.AssignProcessToJobObject(_job, int(p._handle)))


_job = None
OLLAMA = "http://127.0.0.1:11434"
_waking = threading.Lock()
_tried = -1e9


def wake(host: str = OLLAMA) -> bool:
    """Is Ollama running? When it is installed and is not, for example after the computer was restarted, it is started, without a window."""
    global _tried

    def up(wait: float) -> bool:
        try:
            with urllib.request.urlopen(f"{host}/api/version", timeout=wait) as r:
                return r.status == 200
        except (urllib.error.URLError, OSError):
            return False
    if up(5):
        return True
    with _waking:
        if up(2):
            return True
        exe = Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Ollama" / "ollama.exe"
        exe = str(exe) if exe.is_file() else shutil.which("ollama")
        if host != OLLAMA or not exe or time.time() - _tried < 60:  # it did not come up a moment ago
            return False
        _tried = time.time()
        log.info("Ollama is not running: starting it")
        subprocess.Popen([exe, "serve"], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=_CREATE_NO_WINDOW, env={**os.environ, "OLLAMA_HOST": "127.0.0.1:11434"})
        until = time.time() + 30
        while time.time() < until:
            if up(2):
                return True
            time.sleep(0.5)
        log.warning("Ollama did not start")
        return False


class Brain:
    """with Brain() as b: b.ask(...). It holds the graphics card's memory only while open."""

    def __init__(self, room: int = 8192) -> None:
        if (why := ready()):
            raise RuntimeError(why)
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            self.port = s.getsockname()[1]
        self.key = secrets.token_hex(16)
        self.log = tempfile.TemporaryFile()
        args = [str(program()), "-m", str(home() / MODEL), "--host", "127.0.0.1", "--port", str(self.port), "-c", str(room), "-np", "1", "--jinja", "--no-webui", "--fit-target", "200", "-fa", "on"]
        if (home() / EYES).is_file():
            args += ["--mmproj", str(home() / EYES), "--no-mmproj-offload"]  # the card is small: words get it, eyes use the processor
        env = {**os.environ, "LLAMA_API_KEY": self.key}
        self.p = subprocess.Popen(args, stdout=self.log, stderr=self.log, creationflags=_CREATE_NO_WINDOW, env=env)
        tie(self.p)
        until = time.time() + 180
        while True:
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{self.port}/health", timeout=5) as r:
                    if r.status == 200:
                        return
            except (urllib.error.URLError, OSError):
                pass
            if self.p.poll() is not None or time.time() > until:
                self.close()
                raise RuntimeError("the AI did not start: " + self.tail())
            time.sleep(0.5)

    def tail(self) -> str:
        self.log.seek(0)
        return self.log.read()[-600:].decode("utf-8", "replace")

    def __enter__(self) -> "Brain":
        return self

    def __exit__(self, *_) -> None:
        self.close()

    def close(self) -> None:
        if self.p.poll() is None:
            self.p.terminate()
            try:
                self.p.wait(10)
            except subprocess.TimeoutExpired:
                self.p.kill()

    def ask(self, system: str, text: str, *, schema: dict | None = None, images: list[Path] = (), heat: float = 0.7, most: int = 2500, think: bool = False, seed: int = -1) -> str | dict:
        parts: list[dict] = [{"type": "image_url", "image_url": {"url": f"data:image/{'png' if p.suffix == '.png' else 'jpeg'};base64," + base64.b64encode(p.read_bytes()).decode()}} for p in images]
        body = {"messages": [{"role": "system", "content": system}, {"role": "user", "content": [*parts, {"type": "text", "text": text}] if parts else text}],
                "temperature": heat, "top_p": 0.95, "max_tokens": most, "seed": seed, "chat_template_kwargs": {"enable_thinking": think}}
        if schema:
            body["response_format"] = {"type": "json_schema", "json_schema": {"name": "answer", "strict": True, "schema": schema}}
        doing.now("thinking", by="Qwen")
        q = urllib.request.Request(f"http://127.0.0.1:{self.port}/v1/chat/completions", json.dumps(body).encode(), {"Content-Type": "application/json", "Authorization": f"Bearer {self.key}"})
        with urllib.request.urlopen(q, timeout=600) as r:
            d = json.load(r)
        self.speed = d.get("timings", {}).get("predicted_per_second")
        out = re.sub(r"<think>.*?</think>", "", d["choices"][0]["message"].get("content") or "", flags=re.S).strip()
        return json.loads(out) if schema else out


class Ollama:
    """The same questions, answered by a model in Ollama on this computer. Its online models are refused: nothing said in a video leaves the laptop."""

    def __init__(self, model: str, room: int = 8192, host: str = OLLAMA, layers: int | None = None) -> None:
        if "cloud" in model:
            raise RuntimeError("only models on this computer are used")
        self.model, self.room, self.host, self.speed = model, room, host, None
        self.awake = False
        wake(host)
        self.layers = layers  # how much of it the graphics card holds; None: Ollama decides, carefully
        try:
            with urllib.request.urlopen(f"{host}/api/tags", timeout=10) as r:
                have = {m["name"] for m in json.load(r)["models"]}
        except (urllib.error.URLError, OSError) as e:
            raise RuntimeError("Ollama is not running") from e
        if model not in have and f"{model}:latest" not in have:
            raise RuntimeError(f"{model} is not downloaded in Ollama")

    def __enter__(self) -> "Ollama":
        return self

    def __exit__(self, *_) -> None:
        self.close()

    def _post(self, path: str, body: dict, wait: float) -> dict:
        q = urllib.request.Request(self.host + path, json.dumps(body).encode(), {"Content-Type": "application/json"})
        with urllib.request.urlopen(q, timeout=wait) as r:
            return json.load(r)

    def close(self) -> None:
        """Gives the graphics card's memory back."""
        try:
            self._post("/api/generate", {"model": self.model, "keep_alive": 0}, 30)
        except (urllib.error.URLError, OSError):
            log.warning("Ollama did not let go of %s", self.model)

    def ask(self, system: str, text: str, *, schema: dict | None = None, images: list[Path] = (), heat: float = 0.7, most: int = 2500, think: bool = False, seed: int = -1) -> str | dict:
        user: dict = {"role": "user", "content": text}
        if images:
            user["images"] = [base64.b64encode(p.read_bytes()).decode() for p in images]
        options = {"temperature": heat, "top_p": 0.95, "top_k": 64, "num_ctx": self.room, "num_predict": most}
        if seed >= 0:
            options["seed"] = seed
        if self.layers is not None:
            options["num_gpu"] = self.layers
        speed.unslow("ollama.exe", "llama-server.exe")
        body = {"model": self.model, "messages": [{"role": "system", "content": system}, user], "stream": True, "think": think, "options": options, "keep_alive": "10m"}
        if schema:
            body["format"] = schema
        who = self.model.split(":")[0].rstrip("0123456789.").capitalize()
        for left in (2, 1, 0):  # it can run out of graphics memory for a moment and fall over: that must not cost a whole video
            try:
                out = self._answer(body, bool(images), who)
                break
            except TimeoutError:
                raise
            except OSError as e:
                if not left or getattr(e, "code", 500) < 500:
                    raise
                log.warning("%s fell over (%s): it is started again", self.model, e)
                doing.say("The AI ran out of memory and is started again", "nothing is lost")
                self.close()
                self.awake = False
                time.sleep(6)
        return json.loads(out) if schema else out

    def _answer(self, body: dict, images: bool, who: str) -> str:
        doing.now(("looking at the picture" if images else "reading the question") if self.awake else "being loaded into memory, which can take a few minutes", by=who)
        out, d = "", {}
        q = urllib.request.Request(self.host + "/api/chat", json.dumps(body).encode(), {"Content-Type": "application/json"})
        with urllib.request.urlopen(q, timeout=900) as r:
            for line in r:  # word by word, so that the page can show it and Stop works at once
                d = json.loads(line)
                if d.get("error"):
                    raise OSError(d["error"])
                out += d.get("message", {}).get("content") or ""
                if out:
                    self.awake = True
                    doing.now(f"writing its answer, {len(out):,} letters so far")
        if not d.get("done"):
            raise OSError("the AI stopped in the middle of its answer")
        self.speed = d.get("eval_count", 0) / max(1, d.get("eval_duration", 0)) * 1e9
        return out.strip()
