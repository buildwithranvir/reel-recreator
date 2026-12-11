"""The differences between a reel (reel.read) and its edit (edit.read): findings, and how close the two are, 0..100.

A finding: {kind, where, at (seconds), reel, edit, severity 0..1, fix (a change for fix.apply) or None, say (plain words)}.
"""
from __future__ import annotations

import numpy as np

from ..analyzers.captions import key

CAN = {"flash": "flash", "spin": "spin"}  # the ways over a cut the engine makes by itself; whips and zooms keep their direction
FILMED = {"hand", "cover", "object", "match"}  # these need clips filmed for them


def _f(kind, where, at, reel, edit, severity, fix, say):
    return {"kind": kind, "where": where, "at": round(float(at), 3), "reel": reel, "edit": edit, "severity": round(float(severity), 3),
            "fix": fix, "say": say}


def cuts(R: dict, D: dict, fps: float) -> tuple[list[dict], float, dict[int, int]]:
    """(findings, score, {reel cut index: edit shot index whose start is that cut})."""
    out, marks, pair = [], [], {}
    free = {c: k for k, c in enumerate(D["cuts"], 1)}
    for i, c in enumerate(R["cuts"], 1):
        near = min(free, key=lambda e: abs(e - c), default=None)
        if near is not None and abs(near - c) <= 4:
            pair[i] = free.pop(near)
            off = near - c
            marks.append(1.0 if abs(off) <= 1 else .6 if abs(off) <= 2 else .3)
            if abs(off) >= 2:
                out.append(_f("cut.late" if off > 0 else "cut.early", {"shot": pair[i]}, c / fps, c, near, min(1, abs(off) / 4),
                              {"op": "shot.end", "shot": pair[i] - 1, "value": int(c)},
                              f"Cut {i} is {abs(off)} frames {'late' if off > 0 else 'early'}."))
        else:
            marks.append(0.0)
            out.append(_f("cut.missing", {"reel_cut": i}, c / fps, c, None, 1.0, None, f"The reel cuts at {c / fps:.2f} s; the edit does not."))
    for e in free:  # cuts the reel does not have
        marks.append(.5)
        out.append(_f("cut.extra", {"shot": D["cuts"].index(e) + 1}, e / fps, None, e, .5, None, f"The edit cuts at {e / fps:.2f} s; the reel does not."))
    return out, float(np.mean(marks)) * 100 if marks else 100.0, pair


def transitions(R: dict, D: dict, pair: dict[int, int], fps: float) -> tuple[list[dict], float]:
    out, marks = [], []
    for i, k in pair.items():
        rs, es = R["shots"][i], D["shots"][k]
        want, got = rs["kind"], es["kind"]
        if want == got:
            marks.append(1.0)
            continue
        at = rs["a"] / fps
        if want == "cut":  # the edit adds a move the reel does not have: a choice, not a mistake
            marks.append(.85)
            out.append(_f("tr.extra", {"shot": k}, at, "cut", got, .15, None, f"Cut {i}: the edit adds a {got}; the reel just cuts."))
            continue
        marks.append(.3 if got != "cut" else 0.0)
        if want in FILMED:
            fix, say = None, f"Cut {i}: the reel uses a {want} transition. It needs clips filmed for it."
        elif want in ("whip", "zoom"):
            tr = rs["tr"] if str(rs["tr"] or "").startswith(want) else ("whipr" if want == "whip" else "zoomin")
            fix, say = {"op": "shot.tr", "shot": k, "value": tr}, f"Cut {i}: the reel {'whips' if want == 'whip' else 'zooms'}; the edit {'just cuts' if got == 'cut' else 'uses a ' + got}."
        else:
            fix, say = {"op": "shot.tr", "shot": k, "value": CAN.get(want, "flash")}, f"Cut {i}: the reel uses a {want}; the edit {'just cuts' if got == 'cut' else 'uses a ' + got}."
        out.append(_f("tr.wrong" if got != "cut" else "tr.missing", {"shot": k}, at, want, got, .7, fix, say))
    return out, float(np.mean(marks)) * 100 if marks else 100.0


def _pairs(R: dict, D: dict, fps: float) -> list[tuple[int, int]]:
    """Reel word ↔ edit word: the same text, at about the same time. Greedy, best first."""
    from rapidfuzz import fuzz

    cand = []
    for i, r in enumerate(R["words"]):
        for j, d in enumerate(D["words"]):
            dt = abs(r["a"] - d["a"]) / fps
            if dt > 1.5:
                continue
            same = fuzz.ratio(key(r["t"]), key(d["t"])) / 100
            if same >= .75:
                cand.append((same - .2 * dt, i, j))
    used_r, used_d, out = set(), set(), []
    for _, i, j in sorted(cand, reverse=True):
        if i not in used_r and j not in used_d:
            used_r.add(i)
            used_d.add(j)
            out.append((i, j))
    return out


def words(R: dict, D: dict, fps: float) -> tuple[list[dict], float, list[tuple[int, int]]]:
    out, marks = [], []
    pairs = _pairs(R, D, fps)
    got_r = {i for i, _ in pairs}
    got_d = {j for _, j in pairs}
    for i, j in pairs:
        r, d = R["words"][i], D["words"][j]
        late, long = d["a"] - r["a"], (d["b"] - d["a"]) - (r["b"] - r["a"])
        marks.append(float(np.clip(1 - max(0, abs(late) - 1) / 6, 0, 1)))
        if abs(late) >= 3 or long <= -12 or long >= 8:  # ending a little early is how lines take turns
            out.append(_f("word.timing", {"word": d["i"], "t": d["t"]}, r["a"] / fps, [r["a"], r["b"]], [d["a"], d["b"]],
                          min(1, (abs(late) + abs(long) / 2) / 8), {"op": "word.time", "word": d["i"], "a": r["a"], "b": r["b"]},
                          (f"“{d['t']}” shows {abs(late)} frames {'late' if late > 0 else 'early'}" if abs(late) >= 3 else f"“{d['t']}” stays up {abs(long)} frames {'too long' if long > 0 else 'too short'}") + "."))
    for i, r in enumerate(R["words"]):
        if i not in got_r:
            marks.append(0.0)
            out.append(_f("word.missing", {"t": r["t"]}, r["a"] / fps, r["t"], None, .8, {"op": "word.add", "ref": r},
                          f"The reel shows “{r['t']}” at {r['a'] / fps:.2f} s; the edit does not."))
    for j, d in enumerate(D["words"]):
        if j not in got_d and not d["behind"]:
            marks.append(.4)
            out.append(_f("word.extra", {"word": d["i"], "t": d["t"]}, d["a"] / fps, None, d["t"], .4, {"op": "word.drop", "word": d["i"]},
                          f"The edit shows “{d['t']}”; the reel does not."))
    return out, float(np.mean(marks)) * 100 if marks else 100.0, pairs


WEIGHT = {"cuts": .3, "transitions": .2, "captions": .5}


def judge(R: dict, D: dict) -> dict:
    """{match, scores: {part: 0..100}, findings: [...], pairs} the worst findings first."""
    fps = R["fps"]
    f1, s1, pair = cuts(R, D, fps)
    f2, s2 = transitions(R, D, pair, fps)
    f3, s3, wp = words(R, D, fps)
    scores = {"cuts": round(s1, 1), "transitions": round(s2, 1), "captions": round(s3, 1)}
    have = {k: v for k, v in scores.items() if not (k == "captions" and not R["words"] and not D["words"])}
    match = sum(WEIGHT[k] * v for k, v in have.items()) / sum(WEIGHT[k] for k in have)
    return {"match": round(match, 1), "scores": scores, "findings": sorted(f1 + f2 + f3, key=lambda f: -f["severity"]),
            "pairs": {"cuts": pair, "words": wp}}
