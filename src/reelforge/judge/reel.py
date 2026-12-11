"""What the reel does: cuts, the way over each cut, and every caption word with its timing and place. Units are the same
as edit.py's: frames, and fractions of the picture."""
from __future__ import annotations

import json
import logging
from pathlib import Path

log = logging.getLogger(__name__)

# the way over a cut, in the words the Judge compares in
KIND = {"flash": "flash", "neg": "flash", "blink": "flash", "burn": "flash", "whipl": "whip", "whipr": "whip", "whipu": "whip",
        "whipd": "whip", "zoomin": "zoom", "zoomout": "zoom", "spin": "spin", "hand": "hand", "object": "hand", "cover": "cover",
        "match": "match", "mask": "reveal", "glitch": "flash"}


def kind(tr: str | None, how: str | None = None) -> str:
    """One name for a transition, from study's (tr) or moves' (how)."""
    if how in ("hand", "object", "cover", "spin", "match"):
        return KIND[how]
    if how == "whip":
        return "whip"
    return KIND.get(tr or "", "cut")


def read(root: Path) -> dict:
    """{fps, n, pic, cuts, shots: [{a, b, kind, tr, curve, lab, lum}], words: [{t, a, b, x, y, h, color}], beats}. root: the
    reel's folder (a job, or a training reel's work folder)."""
    from ..editor import remake
    from ..models import ProbeResult
    from ..paths import OutputLayout

    lay = OutputLayout(root)
    st = remake.load_study(root)
    pr = ProbeResult.model_validate_json((lay.analysis / "probe.json").read_text(encoding="utf-8"))
    fps = pr.fps
    shots = [{"a": q["a"], "b": q["b"], "tr": q.get("tr"), "kind": kind(q.get("tr"), q.get("how")) if i else "start",
              "curve": q.get("curve"), "lab": q.get("lab"), "lum": q.get("lum")} for i, q in enumerate(st["shots"])]
    oc = remake._load(lay, "ocr", remake.OCRResult)
    tr = remake._load(lay, "transcript", remake.TranscriptResult)
    from ..analyzers.wordfix import quality

    events, fixed = remake.captions_of(remake.mend(oc, tr), st["pic"], st["n"], fps) if oc else ([], [])
    px, py, pw, ph = st["pic"]
    lines = [{**f, "x": (f["x"] - px) / pw, "y": (f["y"] - py) / ph, "h": f["h"] / ph, "fixed": True} for f in fixed]  # up the whole reel
    words = [{"t": e["t"], "a": int(e["a"]), "b": int(e["b"]), "x": float(e["x"]), "y": float(e["y"]), "h": float(e["h"]),
              "color": e.get("color"), "fixed": bool(e.get("fixed"))} for e in [*events, *lines]
             if quality(e["t"]) > 0 or e["b"] - e["a"] >= 8]  # what is left of a misread for a blink is no word
    beats = []
    bf = lay.analysis / "beats.json"
    if bf.is_file():
        b = json.loads(bf.read_text(encoding="utf-8"))
        beats = [round(t * fps) for t in b.get("beats", [])]
    return {"fps": fps, "n": st["n"], "pic": st["pic"], "ph": st["pic"][3] * pr.height, "cuts": [q["a"] for q in st["shots"][1:]], "shots": shots, "words": words,
            "beats": beats}
