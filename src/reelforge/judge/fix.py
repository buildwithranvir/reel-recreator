"""Findings turned into changes to the plan."""
from __future__ import annotations

import copy


def apply(E: dict, findings: list[dict], kinds: set[str] | None = None) -> list[dict]:
    """Make the changes the findings ask for (only those of the given kinds, all when None). Returns the findings done."""
    done, drop = [], set()
    for f in findings:
        fx = f.get("fix")
        if not fx or kinds is not None and f["kind"] not in kinds:
            continue
        op = fx["op"]
        if op == "shot.end":
            i = fx["shot"]
            lo = E["shots"][i - 1]["end"] + 1 if i else 1
            hi = E["shots"][i + 1]["end"] - 1 if i + 1 < len(E["shots"]) else fx["value"]
            if i + 1 < len(E["shots"]) and lo <= fx["value"] <= hi and not E["shots"][i].get("native") and not E["shots"][i + 1].get("native"):
                E["shots"][i]["end"] = int(fx["value"])
                done.append(f)
        elif op == "shot.tr":
            s = E["shots"][fx["shot"]]
            if s.get("tr") != "hand" and not s.get("chosen_tr"):
                s["tr"] = fx["value"]
                done.append(f)
        elif op == "word.time":
            d = E["words"][fx["word"]]
            d["a"], d["b"] = int(fx["a"]), int(max(fx["a"] + 2, fx["b"]))
            done.append(f)
        elif op == "word.drop":
            drop.add(fx["word"])
            done.append(f)
        elif op == "word.add":
            r = fx["ref"]
            like = _nearest(E, r)
            if like is None:
                continue
            px, py, pw, ph = E["pic"]
            d = copy.deepcopy(like)
            for k in ("key", "behind", "gone"):
                d.pop(k, None)
            d.update(t=r["t"], a=int(r["a"]), b=int(r["b"]), al="c", x=round(px + r["x"] * pw, 1), y=round(py + (r["y"] + r["h"] * .3) * ph, 1))
            E["words"].append(d)
            done.append(f)
    if drop:
        E["words"] = [d for k, d in enumerate(E["words"]) if k not in drop]
    return done


def _nearest(E: dict, r: dict) -> dict | None:
    """The caption of the edit closest in time to a reel word: a new word is set like its neighbours."""
    cands = [d for d in E["words"] if not d.get("behind") and not d.get("gone")]
    return min(cands, key=lambda d: abs(d["a"] - r["a"]), default=None)
