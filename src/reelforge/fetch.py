"""Reels from a link: Instagram, TikTok, YouTube Shorts and the many other sites yt-dlp knows. Only the video is kept."""
from __future__ import annotations

import ipaddress
import logging
import re
import socket
from pathlib import Path
from urllib.parse import urlparse

from .errors import ReelForgeError

log = logging.getLogger(__name__)
LONGEST = 240  # seconds: a reel, not a film
TITLES: dict[str, str] = {}  # file name -> what the video is called on the website


HOME = [ipaddress.ip_network(n) for n in ("0.0.0.0/8", "10.0.0.0/8", "127.0.0.0/8", "169.254.0.0/16", "172.16.0.0/12", "192.168.0.0/16",
                                          "::/128", "::1/128", "fc00::/7", "fe80::/10")]  # this computer and the network at home


def at_home(host: str) -> bool:
    """Does this name lead to this computer or to a device at home? Also when it is written as a number or hidden behind a name."""
    try:
        found = {a[4][0].split("%")[0] for a in socket.getaddrinfo(host, None)}
    except (OSError, UnicodeError):
        return False  # there is no such address: the download says so
    for a in found:
        ip = ipaddress.ip_address(a)
        ip = getattr(ip, "ipv4_mapped", None) or ip
        if any(ip.version == n.version and ip in n for n in HOME):
            return True
    return False


def check_link(url: str) -> str:
    url = url.strip().strip("<>\"' ")
    try:
        u = urlparse(url)
    except ValueError:
        raise ReelForgeError("That is not a link.", "Copy the reel's link (Share → Copy link) and paste it here.") from None
    if u.scheme not in ("http", "https") or not u.netloc or " " in url:
        raise ReelForgeError("That is not a link.", "Copy the reel's link (Share → Copy link) and paste it here.")
    host = (u.hostname or "").rstrip(".")
    if "." not in host or re.fullmatch(r"[\d.]+|0x[0-9a-f.x]+", host) or host.endswith((".local", ".localhost")):
        raise ReelForgeError("Only links to websites work here.", "Paste a link to a reel on Instagram, TikTok or YouTube.")
    return url


def links_in(text: str) -> list[str]:
    """Every link in pasted text, in order, once."""
    out: list[str] = []
    for m in re.findall(r"https?://[^\s<>\"']+", text):
        m = m.rstrip(").,;")
        if m not in out:
            out.append(m)
    return out


def download(url: str, folder: Path, cookies_from: str | None = None, longest: int = LONGEST, most: int = 0) -> Path:
    """The reel behind a link, as an mp4 in folder. cookies_from: a browser to borrow a login from, for reels that need one.
    longest: seconds; most: the longest side in pixels, when the picture only has to be looked at."""
    import yt_dlp

    url = check_link(url)
    if at_home(urlparse(url).hostname or ""):
        raise ReelForgeError("Only links to websites work here.", "Paste a link to a reel on Instagram, TikTok or YouTube.")
    folder.mkdir(parents=True, exist_ok=True)
    got: list[str] = []

    def done(d: dict) -> None:
        if d.get("status") == "finished" and d.get("filename"):
            got.append(d["filename"])

    def short(info, *, incomplete):  # noqa: ARG001
        if (info.get("duration") or 0) > longest:
            return f"longer than {longest // 60} minutes"
        return None

    opts = {
        "format": (f"bv*[width<={most}][height<={most}]+ba/b[width<={most}][height<={most}]/bv*+ba/b" if most
                   else "bv*[height<=1920][ext=mp4]+ba[ext=m4a]/b[ext=mp4]/bv*+ba/b"),
        "merge_output_format": "mp4",
        "outtmpl": str(folder / "%(extractor)s-%(id)s.%(ext)s"),
        "restrictfilenames": True,
        "noplaylist": True,
        "quiet": True,
        "no_warnings": True,
        "noprogress": True,
        "match_filter": short,
        "progress_hooks": [done],
        "socket_timeout": 30,
        "retries": 3,
    }
    if cookies_from:
        opts["cookiesfrombrowser"] = (cookies_from,)
    try:
        with yt_dlp.YoutubeDL(opts) as y:
            info = y.extract_info(url, download=True)
            if info is None:
                raise ReelForgeError("This link has no video.", "Check that the link opens a reel.")
            if info.get("_type") == "playlist":
                info = (info.get("entries") or [None])[0] or {}
            path = Path(y.prepare_filename(info)).with_suffix(".mp4")
    except ReelForgeError:
        raise
    except Exception as exc:
        text = str(exc)
        log.warning("download of %s failed: %s", url, text)
        if re.search(r"login|log in|private|cookies|rate.?limit|not available", text, re.I):
            raise ReelForgeError("The site would not give this reel without a login.",
                                 "Download it on your phone and drop the file in instead, or try another link.") from None
        if "longer than" in text or "does not pass filter" in text:
            raise ReelForgeError("That video is too long.", f"Use videos shorter than {longest // 60} minutes.") from None
        raise ReelForgeError("The reel could not be downloaded.", "Check the link, or download it and drop the file in.") from None
    if not path.is_file():
        path = next((Path(p) for p in got[::-1] if Path(p).is_file()), path)
    if not path.is_file():
        raise ReelForgeError("The reel could not be downloaded.", "Check the link, or download it and drop the file in.")
    if title := " ".join(str(info.get("title") or "").split())[:120]:
        TITLES[path.name] = title
    return path


# ------------------------------------------------------------------ settings and a queue of links

BROWSERS = ("brave", "firefox", "edge", "chrome")


def settings() -> dict:
    import json

    from .paths import reelforge_home

    f = reelforge_home() / "settings.json"
    try:
        return {"browser_login": False, "judge_fix": False, **json.loads(f.read_text(encoding="utf-8"))}
    except (OSError, ValueError):
        return {"browser_login": False, "judge_fix": False}


def save_settings(**kw) -> dict:
    import json

    from .paths import reelforge_home

    s = {**settings(), **{k: v for k, v in kw.items() if k in ("browser_login", "judge_fix")}}
    (reelforge_home() / "settings.json").write_text(json.dumps(s), encoding="utf-8")
    return s


def get(url: str, folder: Path, **kw) -> Path:
    """download(), and when a site wants a login and the user allowed it, again with the login of their browser."""
    try:
        return download(url, folder, **kw)
    except ReelForgeError as exc:
        if "login" not in exc.message or not settings()["browser_login"]:
            raise
        for b in BROWSERS:
            try:
                return download(url, folder, b, **kw)
            except ReelForgeError:
                continue
        raise


class Queue:
    """Links waiting to be downloaded, one at a time, into a folder. then(path) is called for each reel that arrives."""

    def __init__(self, folder: Path, then=lambda p: None, **kw) -> None:
        import threading

        self.kw = kw  # for download()
        self.folder, self.then = folder, then
        self.items: list[dict] = []
        self.lock = threading.Lock()
        self.wake = threading.Event()
        threading.Thread(target=self._loop, name="links", daemon=True).start()

    def add(self, text: str) -> int:
        new = []
        for u in links_in(text):
            check_link(u)
            if not any(i["url"] == u and i["state"] in ("waiting", "getting") for i in self.items):
                new.append({"url": u, "state": "waiting", "error": None, "name": None})
        if not new:
            raise ReelForgeError("No links found.", "Paste one or more reel links, one per line.")
        with self.lock:
            self.items = (self.items + new)[-60:]
        self.wake.set()
        return len(new)

    def public(self) -> list[dict]:
        with self.lock:
            return [dict(i) for i in self.items]

    def _loop(self) -> None:
        while True:
            with self.lock:
                it = next((i for i in self.items if i["state"] == "waiting"), None)
                if it:
                    it["state"] = "getting"
            if it is None:
                self.wake.wait(5)
                self.wake.clear()
                continue
            try:
                p = get(it["url"], self.folder, **self.kw)
                it.update(state="done", name=TITLES.get(p.name) or p.name)
                self.then(p)
            except ReelForgeError as exc:
                it.update(state="failed", error=exc.message)
            except Exception as exc:  # pragma: no cover
                log.exception("link %s", it["url"])
                it.update(state="failed", error=str(exc)[:200])
