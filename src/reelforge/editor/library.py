"""The user's raw clips: where they are, and what is in each of them (kept in a cache, so a clip is looked at once)."""
from __future__ import annotations

import hashlib
import json
import logging
import threading
from pathlib import Path

import cv2
import numpy as np

from ..paths import reelforge_home
from . import hand, moves, needs, vision

log = logging.getLogger(__name__)
VIDEO = {".mp4", ".mov", ".m4v", ".mkv", ".webm", ".avi"}
RATE = 2.5  # looks per second
VERSION = 4


def home() -> Path:
    """Where uploaded clips go."""
    p = reelforge_home() / "clips"
    p.mkdir(parents=True, exist_ok=True)
    return p


def folders() -> list[Path]:
    """The upload folder plus any folder listed in clip_folders.json."""
    f = reelforge_home() / "clip_folders.json"
    extra = json.loads(f.read_text(encoding="utf-8")) if f.is_file() else []
    return [home(), *[Path(x) for x in extra if Path(x).is_dir()]]


def clip_id(p: Path) -> str:
    st = p.stat()
    return hashlib.sha1(f"{VERSION}|{p.resolve()}|{st.st_size}|{st.st_mtime_ns}".encode()).hexdigest()[:14]


def clips() -> dict[str, Path]:
    """All clips of the user: those put in on the page (their list is kept by director/shelf.py) and the ones from before."""
    from ..director import shelf

    out: dict[str, Path] = {}
    seen: set[tuple] = set()
    listed = [Path(x["path"]) for x in shelf.CLIPS.items()]
    for p in [*listed, *(p for d in reversed(folders()) for p in sorted(d.rglob("*")))]:  # the user's own folders first: a copy in the app may be deleted
        if p.suffix.lower() in VIDEO and p.is_file():
            same = (p.stat().st_size, _head(p))
            if same not in seen:  # a copy of a clip is not another clip
                seen.add(same)
                out[clip_id(p)] = p
    return out


def _prefs_file() -> Path:
    return reelforge_home() / "clip_prefs.json"


def prefs() -> dict[str, dict]:
    """{clip path: {fav, never, tags}}: what the user said about their clips. By path, so a clip keeps it when it is edited."""
    try:
        return json.loads(_prefs_file().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def pref_of(p: Path) -> dict:
    return {"fav": False, "never": False, "tags": [], **prefs().get(str(p.resolve()), {})}


def set_pref(p: Path, **kw) -> dict:
    allp = prefs()
    now = pref_of(p)
    if "tags" in kw:
        kw["tags"] = sorted({str(t).strip().lower()[:24] for t in kw["tags"] if str(t).strip()})[:12]
    now.update({k: v for k, v in kw.items() if k in ("fav", "never", "tags")})
    if now["never"]:
        now["fav"] = False
    allp[str(p.resolve())] = now
    tmp = _prefs_file().with_suffix(".tmp")
    tmp.write_text(json.dumps(allp, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(_prefs_file())
    return now


def _head(p: Path) -> str:
    """The first and last part of a file: enough to tell copies."""
    with p.open("rb") as f:
        a = f.read(1 << 16)
        f.seek(max(0, p.stat().st_size - (1 << 16)))
        return hashlib.sha1(a + f.read()).hexdigest()


def _cache(cid: str) -> Path:
    d = reelforge_home() / "clips_index"
    d.mkdir(parents=True, exist_ok=True)
    return d / cid


def thumb(cid: str, p: Path) -> Path:
    out = _cache(cid).with_suffix(".jpg")
    if not out.is_file():
        from ..ffmpeg import thumbnail

        thumbnail(p, out, at=vision.size_of(p)[2] * .4)
    return out


_making = threading.Lock()


def preview(cid: str, p: Path) -> Path:
    """The clip as a browser can play it. Phones often film in a format it cannot show; then a small copy is made once."""
    from ..ffmpeg import ffmpeg, ffprobe_json

    out = _cache(cid).with_suffix(".mp4")
    if out.is_file():
        return out
    v = next((s for s in ffprobe_json(p)["streams"] if s["codec_type"] == "video"), {})
    if v.get("codec_name") == "h264" and v.get("pix_fmt") in ("yuv420p", "yuvj420p") and p.suffix.lower() in (".mp4", ".m4v", ".mov"):
        return p
    with _making:
        if not out.is_file():
            tmp = out.with_name(f"{cid}.part.mp4")
            ffmpeg(["-hwaccel", "auto", "-i", str(p), "-t", "900", "-an", "-vf", "scale='if(gt(iw,ih),-2,432)':'if(gt(iw,ih),432,-2)',fps=30,format=yuv420p", "-c:v", "libx264", "-preset", "ultrafast", "-crf", "27", "-g", "15",
                    "-movflags", "+faststart", str(tmp)], what="a copy to look at")
            tmp.replace(out)
    return out


def _moves(d: dict, p: Path) -> None:
    """Hand swipes, whips and a covered lens in the clip."""
    if "swings" not in d:
        try:
            d.update(hand.find(p, d["dur"]))
        except Exception as exc:  # the clip can still be used for everything else
            log.warning("%s: no look for hand swipes: %s", p.name, exc)
            d.update(swings=[], whips=[])
    try:
        d["covers"] = moves.covers(p, d["dur"])
    except Exception as exc:
        log.warning("%s: no look for a covered lens: %s", p.name, exc)
        d["covers"] = []


def look(cid: str, p: Path) -> dict:
    """{w, h, dur, t[], lum[], sharp[], move[], faces[], emb[n, 512]} one row per look."""
    jf, nf = _cache(cid).with_suffix(".json"), _cache(cid).with_suffix(".npy")
    if jf.is_file() and nf.is_file():
        d = json.loads(jf.read_text(encoding="utf-8"))
        d["emb"] = np.load(nf)
        if "swings" not in d or "covers" not in d:  # looked at before these were known
            _moves(d, p)
            jf.write_text(json.dumps({k: v for k, v in d.items() if k != "emb"}), encoding="utf-8")
        return d
    w, h, dur = vision.size_of(p)
    k = 640 / max(w, h)
    sw, sh = int(w * k) // 2 * 2, int(h * k) // 2 * 2
    fr = vision.sample(p, RATE, sw, sh)
    g = [cv2.cvtColor(f, cv2.COLOR_BGR2GRAY) for f in fr]
    move = [float(cv2.absdiff(a, b).mean()) for a, b in zip(g, g[1:])]
    d = dict(w=w, h=h, dur=dur, t=[round(i / RATE, 3) for i in range(len(fr))], lum=[float(x.mean()) / 255 for x in g],
             sharp=[float(cv2.Laplacian(x, cv2.CV_32F).var() / (x.var() + 60)) for x in g],
             move=move + move[-1:] if move else [0.0] * len(g), faces=[vision.faces(f) for f in fr],
             lit=[float((x > 46).mean()) for x in g])
    d["flipped"] = [vision.upside_down(f) for f in fr]  # the phone was the wrong way round here
    emb = vision.embed(list(fr))
    d["good"] = [round(float(x), 4) for x in needs.quality(emb)]
    np.save(nf, emb)
    _moves(d, p)
    jf.write_text(json.dumps(d), encoding="utf-8")
    d["emb"] = emb
    return d
