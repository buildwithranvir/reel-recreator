"""The whole Judge: a reel's folder, the plan of an edit and the video it became, in; the report out.

report: {match, scores: {cuts, transitions, captions, place, size, look, font, motion}, findings, words: n measured}
The reel's own measures are kept in analysis/judge_ref.json: a reel is read once.
"""
from __future__ import annotations

import json
import logging
from pathlib import Path

from . import compare, edit, looks, reel

log = logging.getLogger(__name__)
MOST = 30  # words measured per edit: the biggest and longest first
WEIGHT = {"cuts": .2, "transitions": .15, "captions": .15, "place": .1, "size": .1, "look": .1, "font": .1, "motion": .1}
VERSION = 2


def _frames(video: Path, want: set[int]):
    from ..frames import grab_frames
    from ..probe import probe

    p = probe(video)
    return grab_frames(video, p.width, p.height, sorted(want)), p


def _rest(words: list[dict], g: list[int]) -> int:
    """A frame where the whole line is up."""
    a, b = max(words[k]["a"] for k in g), min(words[k]["b"] for k in g)
    return int(a + .6 * (b - a)) if b > a else int(max(words[k]["a"] for k in g) + 2)


def _measure(video: Path, pic_frac, words: list[dict], lines: dict[int, list[int]], hint_of=lambda ws: None) -> dict[int, dict]:
    """looks.look_line + motion of lines of a video. pic_frac: (x, y, w, h) of the picture, 0..1 of the frame."""
    first = lambda g: [words[g[0]]["a"] + k for k in (0, 1, 2, 4) if words[g[0]]["a"] + k < _rest(words, g)]  # noqa: E731
    want = {f for g in lines.values() for f in [_rest(words, g), *first(g)]}
    if not want:
        return {}
    fr, p = _frames(video, want)
    pic = (pic_frac[0] * p.width, pic_frac[1] * p.height, pic_frac[2] * p.width, pic_frac[3] * p.height)
    out = {}
    for n, g in lines.items():
        f = fr.get(_rest(words, g))
        if f is None:
            continue
        ws = [words[k] for k in g]
        try:
            q = looks.look_line(f, pic, ws, hint_of(ws))
            if q:
                lead = {**ws[0], "t": " ".join(w["t"] for w in ws), "x": q["x"], "y": q["y"], "h": q["h"]}
                q["motion"] = looks.motion([fr[i] for i in first(g) if i in fr] + [f], pic, lead, q)
                out[n] = q
        except Exception as exc:  # one odd line must not stop the report
            log.warning("no look of %r: %s", " ".join(w["t"] for w in ws), exc)
    return out


def _drawn(E: dict, ids: list[int]) -> dict | None:
    """{x, y, h, w} of words as the engine draws them (the letters' own pixels, no guessing), fractions of the picture. h is the
    middle letter height of the words, like looks.look_line's."""
    import numpy as np

    from ..editor import engine

    px, py, pw, ph = E["pic"]
    boxes, hs = [], []
    for k in ids:
        d = E["words"][k]
        try:
            gl = engine.glyphs(d, E["w"], E["h"])
        except Exception:
            return None
        ys, ye, xs, xe = [], [], [], []
        for m, x0, y0 in gl:
            yy, xx = np.nonzero(m > .4)
            if len(yy):
                ys.append(y0 + yy.min()), ye.append(y0 + yy.max() + 1), xs.append(x0 + xx.min()), xe.append(x0 + xx.max() + 1)
        if not ys:
            continue
        boxes.append((min(xs), min(ys), max(xe), max(ye)))
        hs.append(max(ye) - min(ys))
    if not boxes:
        return None
    x0, y0 = min(b[0] for b in boxes), min(b[1] for b in boxes)
    x1, y1 = max(b[2] for b in boxes), max(b[3] for b in boxes)
    return {"x": ((x0 + x1) / 2 - px) / pw, "y": ((y0 + y1) / 2 - py) / ph, "h": float(np.median(hs)) / ph, "w": (x1 - x0) / pw}


def judge(root: Path, E: dict, video: Path) -> dict:
    """The report for an edit (plan E, rendered to video) of the reel in root."""
    from ..analyzers.textstyle import hex_to_rgb

    R, D = reel.read(root), edit.read(E)
    J = compare.judge(R, D)
    lines = compare.line_pairs(R, D, J["pairs"]["words"])
    lines = sorted(lines, key=lambda q: -max(R["words"][k]["h"] for k in q[0]))[:MOST]
    cache = Path(root) / "analysis" / "judge_ref.json"
    try:
        kept = json.loads(cache.read_text(encoding="utf-8")) if cache.is_file() else {}
    except ValueError:
        kept = {}
    if kept.get("v") != VERSION:
        kept = {"v": VERSION, "lines": {}}
    keyof = lambda g: "|".join(f"{R['words'][k]['t']}@{R['words'][k]['a']}" for k in g)  # noqa: E731
    need = {n: gr for n, (gr, _, _) in enumerate(lines) if keyof(gr) not in kept["lines"]}
    src = Path(root) / "media" / "source.mp4"
    if need and src.is_file():
        hint = lambda ws: next((hex_to_rgb(w["color"]) for w in ws if w.get("color")), None)  # noqa: E731
        got = _measure(src, R["pic"], R["words"], need, hint)
        for n, gr in need.items():
            kept["lines"][keyof(gr)] = got.get(n)
        cache.write_text(json.dumps(kept), encoding="utf-8")
    rl = {n: kept["lines"].get(keyof(gr)) for n, (gr, _, _) in enumerate(lines)}
    px, py, pw, ph = E["pic"]
    el = _measure(Path(video), (px / E["w"], py / E["h"], pw / E["w"], ph / E["h"]), D["words"], {n: gd for n, (_, gd, _) in enumerate(lines)})
    for n, (_, gd, _) in enumerate(lines):  # the edit's place and size are known exactly: from the letters it drew
        if n in el:
            exact = _drawn(E, [D["words"][k]["i"] for k in gd])
            if exact:
                el[n].update(exact)
    f2, s2 = compare.looks(lines, R, D, rl, el, R["fps"])
    scores = {**J["scores"], **s2}
    have = {k: v for k, v in scores.items() if k in WEIGHT}
    match = sum(WEIGHT[k] * v for k, v in have.items()) / sum(WEIGHT[k] for k in have)
    return {"match": round(match, 1), "scores": scores, "findings": sorted(J["findings"] + f2, key=lambda f: -f["severity"]),
            "lines": len(el), "cant": [f["say"] for f in J["findings"] if f["fix"] is None and f["severity"] >= .5]}
