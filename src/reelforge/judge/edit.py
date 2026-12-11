"""What the edit does, from its plan: the same facts as reel.read, in the same units."""
from __future__ import annotations

from ..editor.critic import box_of
from .reel import kind


def read(E: dict) -> dict:
    """{fps, n, cuts, shots: [{a, b, kind, tr}], words: [{i, t, a, b, x, y, h, size, font, style, alpha}]}"""
    px, py, pw, ph = E["pic"]
    shots, a = [], 0
    for i, s in enumerate(E["shots"]):
        shots.append({"a": a, "b": s["end"], "tr": s.get("tr"), "kind": kind(s.get("tr")) if i else "start"})
        a = s["end"]
    words = []
    for i, d in enumerate(E["words"]):
        if d.get("gone"):
            continue
        x0, y0, x1, y1 = box_of(d)
        words.append({"i": i, "t": d["t"], "a": int(d["a"]), "b": int(d["b"]), "x": ((x0 + x1) / 2 - px) / pw, "y": ((y0 + y1) / 2 - py) / ph,
                      "h": (y1 - y0) / ph, "size": d["size"], "font": d.get("font"), "style": d.get("style"), "alpha": d.get("alpha", 1.0),
                      "behind": bool(d.get("behind")), "fixed": d.get("an") == "none" and d["b"] - d["a"] > .6 * E["shots"][-1]["end"]})
    return {"fps": E["fps"], "n": shots[-1]["b"] if shots else 0, "cuts": [s["a"] for s in shots[1:]], "shots": shots, "words": words}
