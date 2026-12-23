"""Kimi K3.1 Pro, a very large model at NVIDIA, reached over the internet with the user's own free key. Never used unless the user chose it for a video.

What goes there: the words of the script, and test pictures of the graphics. Clips, voice and finished videos stay on the laptop.
"""
from __future__ import annotations

import base64
import json
import logging
import queue
import re
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Iterator

from ..errors import ReelForgeError
from . import doing

log = logging.getLogger(__name__)
URL, MODEL = "https://integrate.api.nvidia.com/v1/chat/completions", "moonshotai/kimi-k3.1-pro"
GONE = ("NVIDIA has taken this version of Kimi away.", "Your key is fine. The app needs the name of the newer version. Gemma still works.")
LONG = 600  # seconds without a word: when many people ask, the free access lets a question wait for minutes
GAP = 1.6  # seconds between two questions: the free access allows forty a minute


class _Stay(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):  # the key goes to this address and to no other
        return None


_open = urllib.request.build_opener(_Stay).open


def _lines(q: urllib.request.Request) -> Iterator[bytes]:
    """The answer line by line. It is read beside, so that Stop works while nothing comes."""
    got: queue.Queue = queue.Queue()
    left = threading.Event()

    def read() -> None:
        try:
            with _open(q, timeout=LONG) as r:
                for x in r:
                    if left.is_set():
                        return
                    got.put(x)
            got.put(None)
        except Exception as e:  # handed over to whoever asked
            got.put(e)
    threading.Thread(target=read, name="kimi", daemon=True).start()
    t = time.time()
    try:
        while True:
            try:
                x = got.get(timeout=1)
            except queue.Empty:
                doing.now(f"waiting for NVIDIA's answer, {time.time() - t:.0f} s")
                continue
            if x is None:
                return
            if isinstance(x, Exception):
                raise x
            t = time.time()
            yield x
    finally:
        left.set()


def fit(x, form: dict):
    """An answer in the form that was asked for. Small slips are put right; what cannot be is a ValueError."""
    if "enum" in form:
        if x in form["enum"]:
            return x
        raise ValueError(f"{str(x)[:40]!r} is not one of the choices")
    kind = form.get("type")
    if kind == "object":
        if not isinstance(x, dict):
            raise ValueError("an object was expected")
        out = {}
        for k, f in form["properties"].items():
            need = k in form.get("required", [])
            if k not in x or x[k] is None:
                if need:
                    raise ValueError(f"{k} is missing")
                continue
            try:
                out[k] = fit(x[k], f)
            except ValueError as e:
                if need:
                    raise ValueError(f"{k}: {e}") from None
        return out
    if kind == "array":
        if not isinstance(x, list):
            raise ValueError("a list was expected")
        out = []
        for q in x:
            try:
                out.append(fit(q, form["items"]))
            except ValueError as e:
                log.info("left out of a list: %s", e)
        if len(out) < form.get("minItems", 0):
            raise ValueError(f"at least {form['minItems']} valid entries are needed")
        return out[:form.get("maxItems", len(out))]
    if kind == "string":
        if not isinstance(x, (str, int, float)) or isinstance(x, bool):
            raise ValueError("text was expected")
        s, n = str(x), form.get("maxLength")
        return s if not n or len(s) <= n else s[:n].rsplit(" ", 1)[0]
    if kind == "integer":
        try:
            n = round(float(x))
        except (TypeError, ValueError, OverflowError):
            raise ValueError("a number was expected") from None
        return max(form.get("minimum", n), min(form.get("maximum", n), n))
    if kind == "boolean":
        if isinstance(x, bool):
            return x
        raise ValueError("true or false was expected")
    return x


def _json(text: str):
    a, z = text.find("{"), text.rfind("}")
    if a < 0 or z < a:
        raise ValueError("no JSON in the answer")
    return json.loads(text[a:z + 1])


class Kimi:
    far = True  # not on this computer

    def __init__(self, key: str) -> None:
        if not key:
            raise ReelForgeError("There is no NVIDIA key yet.", "Paste it under My brand.")
        self._key, self._last = key, 0.0

    def __enter__(self) -> "Kimi":
        return self

    def __exit__(self, *_) -> None:
        pass

    def _wait(self, until: float, why: str) -> None:
        while (left := until - time.time()) > 0:
            doing.now(f"{why}, {left:.0f} s")  # Stop works here too
            time.sleep(min(1.0, left))

    def _post(self, body: dict) -> str:
        """One question, its answer word by word. Tried again when the service is full."""
        for k in range(6):
            self._wait(self._last + GAP, "keeping to 40 questions a minute")
            self._last = time.time()
            q = urllib.request.Request(URL, json.dumps(body).encode(), {"Content-Type": "application/json", "Accept": "text/event-stream", "Authorization": f"Bearer {self._key}"})
            out, thought, end = "", 0, None
            try:
                for raw in _lines(q):
                    line = raw.decode("utf-8", "replace").strip()
                    if not line.startswith("data:") or line == "data: [DONE]":
                        continue
                    d = json.loads(line[5:])
                    if d.get("error"):
                        raise OSError("the service reported an error")
                    for c in d.get("choices") or []:
                        m = c.get("delta") or {}
                        out += m.get("content") or ""
                        thought += len(m.get("reasoning_content") or m.get("reasoning") or "")
                        end = c.get("finish_reason") or end
                    doing.now(f"writing its answer, {len(out):,} letters so far" if out else f"thinking, {thought:,} letters so far")
                if end == "length":
                    raise ValueError("the answer was cut off")
                if end or out:
                    return out
                why = "the answer broke off"
            except urllib.error.HTTPError as e:
                if e.code in (401, 403):
                    raise ReelForgeError("NVIDIA did not accept your key.", "Make a new one on build.nvidia.com and paste it under My brand.") from None
                if e.code == 402:
                    raise ReelForgeError("Your free use at NVIDIA is used up.", "Use Gemma for this video.") from None
                if e.code in (404, 410):
                    raise ReelForgeError(*GONE) from None
                if e.code in (400, 422):
                    raise ReelForgeError(f"NVIDIA did not take the question ({e.code}).", "Kimi may have changed there. Gemma still works.") from None
                why = "NVIDIA is busy" if e.code == 429 else f"NVIDIA has a problem ({e.code})"
            except json.JSONDecodeError:
                why = "the answer came broken"
            except (urllib.error.URLError, OSError):
                why = "no connection to NVIDIA"
            self._wait(time.time() + min(60, 5 * 2 ** k), f"{why}, trying again")
        raise ReelForgeError("Kimi could not be reached at NVIDIA.", "Check your internet and press Continue. What is finished was kept.")

    def ask(self, system: str, text: str, *, schema: dict | None = None, images: list[Path] = (), heat: float = 0.7, most: int = 2500, think: bool = False, seed: int = -1) -> str | dict:
        """heat and most are for small models: Kimi does not take a temperature, and needs room to think."""
        doing.now("looking at the picture" if images else "reading the question", by="Kimi at NVIDIA")
        if schema:
            system += "\n\nAnswer with one JSON object and nothing else, exactly in this form (JSON Schema):\n" + json.dumps(schema, ensure_ascii=False, separators=(",", ":"))
        parts = [{"type": "image_url", "image_url": {"url": f"data:image/{'png' if p.suffix == '.png' else 'jpeg'};base64," + base64.b64encode(p.read_bytes()).decode()}} for p in images]
        talk = [{"role": "system", "content": system}, {"role": "user", "content": [*parts, {"type": "text", "text": text}] if parts else text}]
        body = {"model": MODEL, "messages": talk, "max_tokens": 32000, "stream": True, "reasoning_effort": "high" if most >= 2000 else "low"}
        if seed >= 0:
            body["seed"] = seed
        for k in range(2):
            out = re.sub(r"<think>.*?</think>", "", self._post(body), flags=re.S).strip()
            if not schema:
                return out
            try:
                return fit(_json(out), schema)
            except ValueError as e:
                if k:
                    raise
                log.info("Kimi's answer had the wrong form: %s", e)
                body["messages"] = [talk[0], {"role": "user", "content": [*parts, {"type": "text", "text": f"{text}\n\nYour last answer was not in the right form ({e}). Answer again, only with the JSON object."}]}]
        raise ValueError("no answer")


def check(key: str) -> None:
    """One tiny question, to see that the key works. Raises what is wrong in plain words."""
    q = urllib.request.Request(URL, json.dumps({"model": MODEL, "messages": [{"role": "user", "content": "Say yes."}], "max_tokens": 200, "stream": False, "reasoning_effort": "low"}).encode(),
                               {"Content-Type": "application/json", "Accept": "application/json", "Authorization": f"Bearer {key}"})
    try:
        with _open(q, timeout=20) as r:
            r.read()
    except urllib.error.HTTPError as e:
        if e.code in (401, 403):
            raise ReelForgeError("NVIDIA does not accept this key.", "Copy it again, the whole of it. If it still fails, your account there may not be verified yet.") from None
        if e.code in (404, 410):
            raise ReelForgeError(*GONE) from None
        if e.code not in (429, 500, 502, 503, 504):
            raise ReelForgeError(f"The key could not be tried out (NVIDIA answered {e.code}).", "Try again in a few minutes.") from None
    except TimeoutError:
        log.info("Kimi is slow right now")  # a wrong key is refused at once, so this one was accepted and waits in line
    except OSError:
        raise ReelForgeError("NVIDIA could not be reached.", "Check your internet and save the key again.") from None
