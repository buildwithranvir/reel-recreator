"""Looks at a finished edit, finds its mistakes and tries to fix them.

Every shot and every caption gets a mark from 0 to 1:
  shot     does it look like the reel's shot, is it as bright, is it lit at all, was it filmed on purpose, was it just seen
  caption  can a text reader read it, is it clear of faces
A fix is kept only if that shot's or caption's mark goes up. The edit's score is their average, out of 100. It says how well
the edit passes these checks, not how good it looks to a person.
"""
from __future__ import annotations

import copy
import logging
from pathlib import Path
from typing import Callable

import cv2
import numpy as np

from ..frames import load_frames
from . import base, engine, needs, plan, vision

log = logging.getLogger(__name__)
SMALL = 640  # longest side of a test render


def small(E: dict, size: int | None = None) -> dict:
    """The same edit, small enough to render quickly. size: its longer side."""
    k = min(1.0, (size or SMALL) / max(E["w"], E["h"]))
    e2 = lambda v: max(2, int(v * k) // 2 * 2)  # noqa: E731
    S = copy.deepcopy(E)
    S.update(w=e2(E["w"]), h=e2(E["h"]), pic=[e2(v) if v else 0 for v in E["pic"]], clips=Path(E["clips"]))
    for d in S["words"]:
        d.update(size=max(8, int(round(d["size"] * k))), x=d["x"] * k, y=d["y"] * k)
        if "gap" in d:
            d["gap"] *= k
    return S


def box_of(d: dict) -> tuple[float, float, float, float]:
    """A caption's box in pixels: x0, y0, x1, y1."""
    w = plan.width(d["t"], d["font"], d["size"], d.get("tr", 0))
    x = d["x"] - (w / 2 if d.get("al", "c") == "c" else 0)
    return x, d["y"] - d["size"] * .82, x + w, d["y"] + d["size"] * .26


def _meet(a: dict, b: dict) -> float:
    """How much of caption a is covered by caption b, when both are on screen."""
    if a is b or a["a"] >= b["b"] or b["a"] >= a["b"]:
        return 0.0
    x0, y0, x1, y1 = box_of(a)
    u0, v0, u1, v1 = box_of(b)
    return max(0.0, min(x1, u1) - max(x0, u0)) * max(0.0, min(y1, v1) - max(y0, v0)) / max(1.0, (x1 - x0) * (y1 - y0))


def group_of(words: list[dict], i: int) -> list[int]:
    """The captions that stand together with caption i (not the huge ones behind a person)."""
    d = words[i]
    return [k for k, q in enumerate(words) if not q.get("behind") and q["a"] < d["b"] and d["a"] < q["b"] and abs(q["y"] - d["y"]) < 2.4 * max(q["size"], d["size"])]


def _reader():
    from ..analyzers.captions import second_reader

    return second_reader()


def _legible(img: np.ndarray, d: dict, read) -> float:
    """How much of a caption the text reader gets right."""
    from rapidfuzz import fuzz

    from ..analyzers.captions import key

    H, W = img.shape[:2]
    x0, y0, x1, y1 = box_of(d)
    pad = d["size"] * .3
    c = img[max(0, int(y0 - pad)):min(H, int(y1 + pad)), max(0, int(x0 - pad)):min(W, int(x1 + pad))]
    if c.size == 0 or min(c.shape[:2]) < 6:
        return 0.0
    c = cv2.resize(c, None, fx=64 / c.shape[0], fy=64 / c.shape[0], interpolation=cv2.INTER_CUBIC)
    want = key(d["t"])
    got = key(read(c[..., ::-1])[0])
    return fuzz.ratio(want, got) / 100 if want else 1.0


def headless(v: np.ndarray, model) -> bool:
    """Someone whose head is cut off: a body that runs out of the top of the picture, and no face."""
    if vision.faces(v):
        return False
    al = base.matte([v], model)[0] > .5
    return bool(al.mean() > .12 and al[:max(1, len(al) // 40)].mean() > .07)


def review(S: dict, video: Path, ref: list[dict]) -> dict:
    """Marks for a rendered edit. S: the edit as rendered; ref: the reel's shots (study())."""
    fr = load_frames(video, S["w"], S["h"])[..., ::-1]
    px, py, pw, ph = S["pic"]
    n = len(fr)
    starts = [0, *[s["end"] for s in S["shots"][:-1]]]
    views, shots = [], []
    for a, s in zip(starts, S["shots"]):
        busy = max([f[2] for f in s.get("fx") or ()] + [a])
        m = min(n - 1, max(busy + 1, (a + s["end"]) // 2) if busy + 1 < s["end"] else (a + s["end"]) // 2)
        views.append(np.ascontiguousarray(fr[m][py:py + ph, px:px + pw]))
    emb = vision.embed(views)
    good = needs.quality(emb)
    for i, (v, e, q) in enumerate(zip(views, emb, good)):
        g = cv2.cvtColor(v, cv2.COLOR_BGR2GRAY)
        match = float(np.clip((float(e @ ref[i]["emb"]) - .5) / .35, 0, 1)) if i < len(ref) else .5
        bright = float(np.percentile(g, 98)) / 255
        light = float(np.clip((bright - .12) / .25, 0, 1) * np.clip((1.02 - g.mean() / 255) / .25, 0, 1))
        clean = float(np.clip((q + .055) / .06, 0, 1))
        if S.get("matting") and headless(v, S["matting"]):
            clean *= .2
        near = [float(e @ emb[k]) for k in range(max(0, i - 4), i)]
        fresh = float(np.clip((.95 - max(near)) / .09, 0, 1)) if near else 1.0
        lum = float(g.mean()) / 255
        tone = float(np.clip(1 - (abs(lum - ref[i]["lum"]) - .06) / .28, 0, 1)) if i < len(ref) else .5
        shots.append(dict(mark=.35 * match + .15 * tone + .1 * light + .2 * clean + .2 * fresh, match=match, tone=tone, light=light, clean=clean,
                          fresh=fresh, lum=lum))
    read = _reader()
    words = []
    for d in S["words"]:
        m = min(n - 1, d["a"] + max(1, int((d["b"] - d["a"]) * .75)))
        x0, y0, x1, y1 = box_of(d)
        area = max(1.0, (x1 - x0) * (y1 - y0))
        hit = 0.0
        if not d.get("behind"):
            for fx, fy, fw, fh in vision.faces(np.ascontiguousarray(fr[m]))[:3]:
                a0, b0, a1, b1 = (fx - fw / 2) * S["w"], (fy - fh / 2) * S["h"], (fx + fw / 2) * S["w"], (fy + fh / 2) * S["h"]
                hit = max(hit, max(0.0, min(x1, a1) - max(x0, a0)) * max(0.0, min(y1, b1) - max(y0, b0)) / area)
            hit = max([hit, *[_meet(d, q) - .12 for q in S["words"]]])  # captions running into each other
        clear = float(np.clip(1 - hit * 3, 0, 1))
        quick = d["b"] - d["a"] < 4
        legible = 1.0 if read is None or d.get("behind") or quick else _legible(fr[m], d, read)
        words.append(dict(mark=.6 * legible + .4 * clear, legible=legible, clear=clear))
    return total(S, shots, words)


def total(S: dict, shots: list[dict], words: list[dict]) -> dict:
    """The score from the marks."""
    starts = [0, *[s["end"] for s in S["shots"][:-1]]]
    t = np.array([max(1, s["end"] - a) for a, s in zip(starts, S["shots"])], np.float32) ** .5
    avg = lambda k: float(np.average([s[k] for s in shots], weights=t))  # noqa: E731
    pic = avg("mark")
    txt = float(np.mean([w["mark"] for w in words])) if words else None
    score = 100 * (pic if txt is None else .65 * pic + .35 * txt)
    parts = {"match": round(100 * avg("match")), "tone": round(100 * avg("tone")), "light": round(100 * avg("light")), "clean": round(100 * avg("clean")), "fresh": round(100 * avg("fresh"))}
    if txt is not None:
        parts["captions"] = round(100 * txt)
    return dict(score=round(score, 1), parts=parts, shots=shots, words=words)


WHY = {"match": "did not look like the reel", "light": "was too dark", "tone": "was not as bright as the reel", "clean": "was blurred or badly framed", "fresh": "had just been seen"}


def _fix(E: dict, rep: dict, tried: dict, ref: list[dict]) -> tuple[list[tuple[int, int, str]], list[tuple[tuple[int, ...], str]]]:
    """Change the worst shots and captions of E. Returns what was changed: [(shot, option, why)], [(words, how)]."""
    from . import remake

    did_s, did_w = [], []
    order = sorted(range(len(rep["shots"])), key=lambda i: rep["shots"][i]["mark"] - .5 * (rep["shots"][i]["clean"] < .4))
    for i in order:
        m, s = rep["shots"][i], E["shots"][i]
        if s.get("reel"):  # the reel's own clip is right as it is
            continue
        if m["mark"] > .86 or len(did_s) >= max(2, len(order) // 3):
            break
        why = min(("match", "tone", "light", "clean", "fresh"), key=lambda k: m[k] + (.15 if k == "match" else 0))
        seen = tried.setdefault(("s", i), set())
        if why in ("light", "tone") and "gain" not in seen:
            seen.add("gain")
            by = 1.3 if why == "light" else float(np.clip((ref[i]["lum"] / max(.02, m["lum"])) ** .5, .8, 1.35))
            s["gain"] = round(float(np.clip(s.get("gain", 1.0) * by, .6, 1.9)), 3)
            did_s.append((i, -1, why))
            continue
        now = next((k for k, o in enumerate(s.get("options", [])) if o["src"] == s["src"] and o["t"] == s["t"]), None)
        seen.add(now)
        new = next((k for k in range(len(s.get("options", []))) if k not in seen), None)
        if new is None or s.get("chosen"):  # the user's own choice stands
            continue
        seen.add(new)
        remake.use(s, new)
        did_s.append((i, new, why))
    px, py, pw, ph = E["pic"]
    moved: set[int] = set()
    for i, (m, d) in enumerate(zip(rep["words"], E["words"])):
        if m["mark"] > .8 or d.get("behind") or i in moved:
            continue
        seen = tried.setdefault(("w", i), set())
        together = group_of(E["words"], i)
        ways = ["spot", "plain", "bigger"] if m["clear"] < .7 else ["plain", "bigger", "spot"]
        how = next((w for w in ways if w not in seen and (w != "bigger" or len(together) == 1)), None)
        if how is None:
            continue
        seen.add(how)
        ids = [i]
        if how == "plain":
            d.update(style="pro", white=1, shadow=.85)
        elif how == "bigger":
            w0 = plan.width(d["t"], d["font"], d["size"], d.get("tr", 0))
            d["size"] = int(d["size"] * 1.18)
            w = plan.width(d["t"], d["font"], d["size"], d.get("tr", 0))
            if d.get("al") == "l":
                d["x"] = round(min(max(d["x"] + (w0 - w) / 2, px + 4), max(px + 4, px + pw - w - 4)), 1)
        else:  # the whole line to the other end of the picture
            ids = together
            top = min(E["words"][k]["y"] - E["words"][k]["size"] * .8 for k in ids)
            low = max(E["words"][k]["y"] + E["words"][k]["size"] * .25 for k in ids)
            by = py + ph * .95 - low if (top + low) / 2 < py + ph * .55 else py + ph * .06 - top
            for k in ids:
                E["words"][k]["y"] = round(E["words"][k]["y"] + by, 1)
                tried.setdefault(("w", k), set()).add("spot")
            moved.update(ids)
        did_w.append((tuple(ids), how))
    return did_s, did_w


def improve(E: dict, ref: list[dict], work: Path, rounds: int = 4, note: Callable[[str, float], None] = lambda t, f: None,
            goal: float = 96.0, reel: Path | None = None, judged: int = 2) -> tuple[dict, dict, dict]:
    """(better edit, its review, {scores, learned pairs, changes, judge}). Stops at the goal, or when two rounds bring nothing.
    reel: the reel's folder: then the Judge puts the edit next to the reel, and its fixes get up to `judged` more rounds."""
    work.mkdir(parents=True, exist_ok=True)

    def test(X, r):
        S = small(X)
        of = len(S["shots"])

        def step(t):
            note(f"Round {r}: trying {t}", (int(t.split()[1]) - 1) / of)

        engine.render(S, work, step, quick=True)
        note(f"Round {r}: checking its own work", 1.0)
        return review(S, work / "final.mp4", ref)

    best = copy.deepcopy(E)
    rep = test(best, 1)
    scores, pairs, changes, tried, stall = [rep["score"]], [], [], {}, 0
    for r in range(2, rounds + 2):
        if rep["score"] >= goal:
            break
        new = copy.deepcopy(best)
        did_s, did_w = _fix(new, rep, tried, ref)
        if not did_s and not did_w:
            break
        got = test(new, r)
        shots, words = list(rep["shots"]), list(rep["words"])
        for i, k, why in did_s:
            old, now = best["shots"][i], new["shots"][i]
            won = got["shots"][i]["mark"] > rep["shots"][i]["mark"] + .015
            if k >= 0 and old.get("f") and now.get("f"):
                pairs.append((now["f"], old["f"]) if won else (old["f"], now["f"]))
            if won:
                best["shots"][i], shots[i] = now, got["shots"][i]
                changes.append(dict(shot=i, why=WHY[why], bad=[old["src"], old["t"]] if k >= 0 else None, good=[now["src"], now["t"]] if k >= 0 else None))
        for ids, how in did_w:
            mean = lambda q: float(np.mean([q["words"][i]["mark"] for i in ids]))  # noqa: E731
            if mean(got) > mean(rep) + .02:
                for i in ids:
                    best["words"][i], words[i] = new["words"][i], got["words"][i]
                changes.append(dict(word=ids[0], how=how))
        rep = total(small(best), shots, words)
        scores.append(rep["score"])
        stall = stall + 1 if scores[-1] - scores[-2] < .25 else 0
        if stall >= 2:
            break
    report = None
    if reel is not None:
        best, rep, report = _judged(best, rep, ref, work, reel, judged, note, changes)
    return best, rep, dict(scores=scores, pairs=pairs, changes=changes, judge=report)


def _judged(best: dict, rep: dict, ref: list[dict], work: Path, reel: Path, rounds: int, note, changes: list) -> tuple[dict, dict, dict | None]:
    """The Judge's rounds: the edit next to the reel, every difference fixed that can be, kept when the two come closer."""
    from ..judge import fix, run

    def look(X, r):
        S = small(X, 960)  # captions must be big enough to measure
        engine.render(S, work, lambda t: note(f"Next to the reel, round {r}: {t}", 0.0), quick=True)
        note(f"Next to the reel, round {r}: comparing", 1.0)
        return run.judge(reel, X, work / "final.mp4"), review(S, work / "final.mp4", ref)

    try:
        J, rv = look(best, 1)
    except Exception as exc:  # the edit stands without the Judge
        log.warning("the Judge could not look: %s", exc)
        return best, rep, None
    for r in range(2, rounds + 2):
        new = copy.deepcopy(best)
        done = fix.apply_all(new, J["findings"])
        if not done:
            break
        try:
            J2, rv2 = look(new, r)
        except Exception as exc:
            log.warning("the Judge could not look: %s", exc)
            break
        if J2["match"] <= J["match"] + .3:
            break
        changes.append({"judge": sorted({f["kind"] for f in done}), "match": [J["match"], J2["match"]]})
        best, J, rv = new, J2, rv2
    return best, rv, J
