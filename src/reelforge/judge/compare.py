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
    from ..analyzers.wordfix import zipf

    for i, r in enumerate(R["words"]):
        if i not in got_r and (r.get("fixed") or all(zipf(key(t)) >= 3 or t.isdigit() for t in r["t"].split())):  # misreads are not missing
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


# ------------------------------------------------------------------ how the words look (judge/looks.py on both videos)

AN = {"pop": "stamp", "fade": "soft", "slide": "slide", "type": "letters", "blur": "blur", "none": "none"}  # the engine's word in
SEEN = {v: k for k, v in AN.items()} | {"letters": "type"}


def font_kind(font: str | None) -> str:
    """The kind of letters of an engine font name like PlayfairDisplay-700."""
    from ..editor.fontguess import KIND, REEL_FONTS

    if not font:
        return "sans"
    if font.startswith("Anton"):
        return "tall"
    fam = next((k for k, v in REEL_FONTS.items() if font in v), None)
    return KIND.get(fam, "sans") if fam else "sans"


def main_kind(kinds: dict) -> str | None:
    """The kind of letters a measure is sure of (more than half of what it saw), or None."""
    if not kinds:
        return None
    k, v = max(kinds.items(), key=lambda q: q[1])
    return k if v >= .55 * sum(kinds.values()) and v >= .08 else None


def _vivid(rgb) -> bool:
    import colorsys

    h, s, v = colorsys.rgb_to_hsv(*(c / 255 for c in rgb))
    return s > .4 and v > .35


def line_pairs(R: dict, D: dict, wp: list[tuple[int, int]]) -> list[tuple[list[int], list[int], list[tuple[int, int]]]]:
    """Reel line ↔ edit line (as word index lists), by the matched words they share, with those word pairs."""
    from .looks import group

    rl, dl = group(R["words"], R["fps"]), group(D["words"], R["fps"])
    line_r = {k: n for n, g in enumerate(rl) for k in g}
    line_d = {k: n for n, g in enumerate(dl) for k in g}
    shared: dict[tuple[int, int], list] = {}
    for i, j in wp:
        shared.setdefault((line_r[i], line_d[j]), []).append((i, j))
    out, used_d = [], set()
    for (a, b), ps in sorted(shared.items(), key=lambda q: -len(q[1])):  # a reel line the edit split in two is judged in both
        if b not in used_d:
            used_d.add(b)
            out.append((rl[a], dl[b], ps))
    return out


def looks(lines: list, R: dict, D: dict, rl: dict, el: dict, fps: float) -> tuple[list[dict], dict]:
    """Findings about the place, size, colour, see-through, outline, box, shadow, letters, emphasis and motion of matched lines.
    lines: line_pairs(); rl, el: {line number: looks.look_line() + {"motion"}}. Returns (findings, {part: 0..100})."""
    out, marks = [], {"place": [], "size": [], "look": [], "font": [], "motion": []}
    for n, (gr, gd, ps) in enumerate(lines):
        a, b = rl.get(n), el.get(n)
        if not a or not b:
            continue
        hr, hd = max(R["words"][k]["h"] for k in gr), max(D["words"][k]["h"] for k in gd)
        if not (.3 < a["h"] / max(1e-3, hr) < 3) or not (.3 < b["h"] / max(1e-3, hd) < 3):
            continue  # the measure did not find these letters: better no finding than a wrong one
        ids = [D["words"][j]["i"] for j in gd]
        t = " ".join(D["words"][j]["t"] for j in gd)
        at, where = R["words"][gr[0]]["a"] / fps, {"words": ids, "t": t}
        dx, dy = b["x"] - a["x"], b["y"] - a["y"]
        off = float(np.hypot(dx * .6, dy))
        marks["place"].append(float(np.clip(1 - max(0, off - .02) / .15, 0, 1)))
        if abs(dy) > .04 or abs(dx) > .07:
            out.append(_f("line.place", where, at, [round(a["x"], 3), round(a["y"], 3)], [round(b["x"], 3), round(b["y"], 3)], min(1, off / .2),
                          {"op": "line.move", "words": ids, "dx": round(-dx, 4), "dy": round(-dy, 4)},
                          f"“{t}” sits " + " and ".join(x for x in (("lower" if dy > 0 else "higher") if abs(dy) > .04 else "",
                                                                    ("further right" if dx > 0 else "further left") if abs(dx) > .07 else "") if x)
                          + " than in the reel."))
        if a["h"] > .005 and b["h"] > .005:
            k = b["h"] / a["h"]
            marks["size"].append(float(np.clip(1 - max(0, abs(np.log(k)) - .1) / .5, 0, 1)))
            if k < .8 or k > 1.25:
                out.append(_f("line.size", where, at, round(a["h"], 4), round(b["h"], 4), min(1, abs(np.log(k)) / .7),
                              {"op": "line.size", "words": ids, "factor": round(1 / k, 3)},
                              f"“{t}” is {'bigger' if k > 1 else 'smaller'} than in the reel ({k:.1f}×)."))
        look = 1.0
        if a["alpha"] < .75 and b["alpha"] - a["alpha"] > .2:
            look -= .35
            out.append(_f("line.alpha", where, at, a["alpha"], b["alpha"], .5, {"op": "words.alpha", "words": ids, "value": round(max(.25, a["alpha"]), 2)},
                          f"“{t}” is see-through in the reel ({a['alpha']:.0%} solid); the edit's is solid."))
        elif a["alpha"] > .9 and b["alpha"] < .65:
            look -= .35
            out.append(_f("line.alpha", where, at, a["alpha"], b["alpha"], .5, {"op": "words.alpha", "words": ids, "value": 1.0},
                          f"“{t}” is solid in the reel; the edit's is see-through."))
        if _vivid(a["fill"]) and np.linalg.norm(np.subtract(a["fill"], b["fill"])) > 80:
            look -= .3
            out.append(_f("line.colour", where, at, a["fill"], b["fill"], .5, {"op": "words.fill", "words": ids, "value": a["fill"]},
                          f"“{t}” is coloured in the reel; the edit's is not that colour."))
        if a["outline"] and not .03 <= a["outline_w"] <= .2:
            a = {**a, "outline": None}  # a dark picture around the letters, not an outline
        for part, say, fix in (("outline", "an outline", {"op": "words.outline", "words": ids, "value": a["outline"], "w": max(.03, a["outline_w"])}),
                               ("box", "a box behind it", {"op": "words.box", "words": ids, "value": a["box"]}),
                               ("shadow", "a shadow", {"op": "words.shadow", "words": ids})):
            if a[part] and not b[part]:
                look -= .2
                out.append(_f(f"line.{part}", where, at, a[part], None, .35, fix, f"“{t}” has {say} in the reel; the edit's has none."))
        marks["look"].append(max(0.0, look))
        # word by word, inside the line: the kind of letters, and a word set bigger than the rest
        pos_r, pos_d = {k: q for q, k in enumerate(gr)}, {k: q for q, k in enumerate(gd)}
        for i, j in ps:
            er, ed = a["each"][pos_r[i]], b["each"][pos_d[j]]
            d = D["words"][j]
            want, got = main_kind(er["kind"]), font_kind(d.get("font"))
            line_kind = main_kind(a["kind"])
            if a["h"] * R.get("ph", 1080) < 28:  # letters this small cannot tell their kind
                want = None
            if want and want != line_kind and not (len(d["t"]) >= 4 and max(er["kind"].values()) >= .75 * sum(er["kind"].values())):
                want = line_kind  # one short word is not enough to tell; the line is
            if want:
                marks["font"].append(1.0 if want == got else 0.0)
                if want != got:
                    out.append(_f("word.font", {"word": d["i"], "t": d["t"]}, R["words"][i]["a"] / fps, want, got, .6,
                                  {"op": "word.font", "word": d["i"], "kind": want, "like": er.get("font")},
                                  f"“{d['t']}” is in {want} letters in the reel{' (like ' + er['font'] + ')' if er.get('font') else ''}; the edit uses {got}."))
            if len(gr) > 1 and len(gd) > 1 and er["h"] > 0 and ed["h"] > 0:
                big_r, big_d = er["h"] >= 1.4, ed["h"] >= 1.4
                if big_r != big_d and (er["h"] <= 1.15 or ed["h"] <= 1.15):
                    out.append(_f("word.stress", {"word": d["i"], "t": d["t"]}, R["words"][i]["a"] / fps, er["h"], ed["h"], .45,
                                  {"op": "word.size", "word": d["i"], "factor": round(float(np.clip(er["h"] / ed["h"], .4, 2.5)), 3),
                                   "plain": not big_r},
                                  f"“{d['t']}” is {'set bigger than' if big_r else 'the same size as'} the rest of its line in the reel; "
                                  f"the edit's is {'bigger' if big_d else 'not'}."))
            if R["words"][i]["t"].isupper() != d["t"].isupper() and len(d["t"]) > 1:
                out.append(_f("word.case", {"word": d["i"], "t": d["t"]}, R["words"][i]["a"] / fps, R["words"][i]["t"], d["t"], .3,
                              {"op": "word.case", "word": d["i"], "upper": R["words"][i]["t"].isupper()},
                              f"“{d['t']}” is in {'capitals' if R['words'][i]['t'].isupper() else 'small letters'} in the reel."))
        mr, me = a.get("motion"), b.get("motion")
        if mr and me:
            marks["motion"].append(1.0 if mr == me else .4)
            if mr != me:  # a reel word seen "already there" may only have been read late: that never takes a motion away
                out.append(_f("line.motion", where, at, mr, me, .3, None if mr == "none" else {"op": "words.anim", "words": ids, "value": AN[mr]},
                              f"“{t}” comes on with a {mr} in the reel; the edit's with a {me}."))
    return out, {k: round(float(np.mean(v)) * 100, 1) for k, v in marks.items() if v}


# ------------------------------------------------------------------ camera and colour, shot by shot

def camera(R: dict, E: dict, pair: dict[int, int], fps: float) -> tuple[list[dict], float]:
    """How much each shot zooms in the reel (study's curve) against the edit's plan."""
    out, marks = [], []
    for i, k in [(0, 0), *pair.items()]:
        rc, s = R["shots"][i].get("curve"), E["shots"][k]
        if not rc or s.get("native") or s.get("card") is not None:
            continue
        want = float(np.ptp(rc))
        have = float(np.ptp(s["curve"])) if s.get("curve") else float(s.get("zoom", ("in", 0))[1]) if isinstance(s.get("zoom"), (list, tuple)) else 0.0
        if want < .03:
            marks.append(1.0 if have < .06 else .7)
            continue
        ratio = have / want
        marks.append(float(np.clip(ratio, 0, 1)) if ratio < 1 else float(np.clip(2 - ratio, .5, 1)))
        if ratio < .45:
            out.append(_f("shot.zoom", {"shot": k}, R["shots"][i]["a"] / fps, round(want, 3), round(have, 3), min(1, (1 - ratio)) * .5,
                          {"op": "shot.zoom", "shot": k, "curve": [round(float(v), 5) for v in rc]},
                          f"Shot {k + 1}: the reel {'zooms in' if rc[-1] > rc[0] else 'zooms out'} {abs(rc[-1] - rc[0]) * 100:.0f}%; the edit {'barely moves' if have < .01 else 'zooms less'}."))
    return out, float(np.mean(marks)) * 100 if marks else 100.0


def colour(R: dict, labs: dict[int, list], pair: dict[int, int], fps: float) -> tuple[list[dict], float]:
    """The light and the colour of each shot: the reel's (study.colour) against the edit's (the same measure on its video).
    labs: {edit shot: study.colour of its middle frame}."""
    out, marks = [], []
    for i, k in [(0, 0), *pair.items()]:
        a, b = R["shots"][i].get("lab"), labs.get(k)
        if not a or not b:
            continue
        dL, da, db = b[0] - a[0], b[1] - a[1], b[2] - a[2]
        tint = float(np.hypot(da, db))
        marks.append(float(np.clip(1 - max(0, abs(dL) - .05) / .25 - max(0, tint - .02) / .08, 0, 1)))
        if abs(dL) > .12:
            out.append(_f("shot.light", {"shot": k}, R["shots"][i]["a"] / fps, round(a[0], 3), round(b[0], 3), min(1, abs(dL) / .3) * .6,
                          {"op": "shot.gain", "shot": k, "factor": round(float(np.clip((a[0] + .02) / (b[0] + .02), .6, 1.6)), 3)},
                          f"Shot {k + 1} is {'brighter' if dL > 0 else 'darker'} than the reel's."))
        if tint > .05:
            warm = "warmer" if db > 0 else "cooler"
            out.append(_f("shot.colour", {"shot": k}, R["shots"][i]["a"] / fps, [round(a[1], 3), round(a[2], 3)], [round(b[1], 3), round(b[2], 3)],
                          min(1, tint / .12) * .5, {"op": "shot.look", "shot": k, "match": a},
                          f"Shot {k + 1} looks {warm} than the reel's."))
    return out, float(np.mean(marks)) * 100 if marks else 100.0
