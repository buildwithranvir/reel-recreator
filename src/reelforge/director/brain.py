"""The free AI on this computer: a small open model run by llama.cpp, reachable only from this computer, started when needed."""
from __future__ import annotations

import base64
import json
import logging
import re
import secrets
import socket
import subprocess
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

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


class Brain:
    """with Brain() as b: b.ask(...). It holds the graphics card's memory only while open."""

    def __init__(self, room: int = 16384) -> None:
        if (why := ready()):
            raise RuntimeError(why)
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            self.port = s.getsockname()[1]
        self.key = secrets.token_hex(16)
        self.log = tempfile.TemporaryFile()
        args = [str(program()), "-m", str(home() / MODEL), "--host", "127.0.0.1", "--port", str(self.port), "-c", str(room), "-np", "1", "--jinja", "--no-webui"]
        if (home() / EYES).is_file():
            args += ["--mmproj", str(home() / EYES), "--no-mmproj-offload"]  # the card is small: words get it, eyes use the processor
        env = {**__import__("os").environ, "LLAMA_API_KEY": self.key}
        self.p = subprocess.Popen(args, stdout=self.log, stderr=self.log, creationflags=_CREATE_NO_WINDOW, env=env)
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
        q = urllib.request.Request(f"http://127.0.0.1:{self.port}/v1/chat/completions", json.dumps(body).encode(), {"Content-Type": "application/json", "Authorization": f"Bearer {self.key}"})
        with urllib.request.urlopen(q, timeout=600) as r:
            d = json.load(r)
        self.speed = d.get("timings", {}).get("predicted_per_second")
        out = re.sub(r"<think>.*?</think>", "", d["choices"][0]["message"].get("content") or "", flags=re.S).strip()
        return json.loads(out) if schema else out
