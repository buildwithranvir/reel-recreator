"""Findings turned into changes to the plan."""
from __future__ import annotations

import copy


def apply_all(E: dict, findings: list[dict]) -> list[dict]:
    """Every fix: looks first (they name words by their place in the list), then the ones that add or drop words."""
    return apply_looks(E, findings) + apply(E, findings)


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
        elif op == "shot.zoom":
            s = E["shots"][fx["shot"]]
            from ..editor.plan import calm

            s["curve"] = calm(fx["curve"], .12)
            s.pop("zoom", None)
            done.append(f)
        elif op == "shot.gain":
            s = E["shots"][fx["shot"]]
            s["gain"] = round(float(min(2.0, max(.5, s.get("gain", 1.0) * fx["factor"]))), 3)
            done.append(f)
        elif op == "shot.look":
            s = E["shots"][fx["shot"]]
            s["match"] = fx["match"]
            E["look"] = round(min(.85, max(E.get("look", .5), .5) + .1), 3)  # lean further towards the reel's colours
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


def _many(fx: dict) -> list[int]:
    return list(fx.get("words") or ([fx["word"]] if "word" in fx else []))


def apply_looks(E: dict, findings: list[dict]) -> list[dict]:
    """The look of words: lines moved and sized as one (single words would run into each other), the rest word by word."""
    import numpy as np

    from ..editor import fontguess, plan

    done = []
    px, py, pw, ph = E["pic"]
    n = len(E["words"])
    order = {"line.move": 0, "line.size": 1, "word.size": 2}  # place, then size: sizing keeps a line inside the picture
    for f in sorted(findings, key=lambda q: order.get((q.get("fix") or {}).get("op"), 3)):
        fx = f.get("fix") or {}
        op = fx.get("op", "")
        ids = [k for k in _many(fx) if 0 <= k < n]
        if not ids or not (op.startswith("line.") or op.startswith("words.") or op in ("word.font", "word.case", "word.size")):
            continue
        group = [E["words"][k] for k in ids]
        if op in ("line.size", "word.size", "word.font", "line.move"):
            for d in group:  # the reel sets these as a plain line: not hidden behind the person
                d.pop("behind", None)
        if op == "line.move":
            for d in group:
                d["x"], d["y"] = round(d["x"] + fx["dx"] * pw, 1), round(d["y"] + fx["dy"] * ph, 1)
        elif op == "line.size":
            plan.move(group, E, None, float(np.clip(fx["factor"], .3, 6.0)))  # move() keeps it inside the picture
        elif op == "word.size":
            d = group[0]
            plan.move([d], E, None, float(np.clip(fx["factor"], .4, 2.5)))
            if fx.get("plain") or d.get("behind"):  # the reel does not set this word apart: no big chrome word here
                d.update(style="pro", font=plan.SANS if d.get("font") in (plan.HEAVY, plan.KEY) else d["font"], tr=0 if d.get("font") not in (plan.SANS,) else -40)
                d.pop("behind", None)
        elif op == "words.alpha":
            for d in group:
                d["alpha"] = fx["value"]
                if fx["value"] >= 1 and d.get("style") == "glass":
                    d["style"] = "pro"
        elif op == "words.fill":
            c = tuple(round(v / 255, 3) for v in fx["value"])
            for d in group:
                d.update(style="solid", fill=c, tint=c)
        elif op == "words.outline":
            for d in group:
                d.update(outline=tuple(round(v / 255, 3) for v in fx["value"]), outline_w=fx["w"])
        elif op == "words.box":
            from ..analyzers.textstyle import hex_to_rgb

            c = hex_to_rgb(fx["value"]) if isinstance(fx["value"], str) else np.asarray(fx["value"], np.float32)
            for d in group:
                d["box"] = tuple(round(float(v) / 255, 3) for v in c) + (.75,)
        elif op == "words.shadow":
            for d in group:
                d["shadow"] = .9
        elif op == "words.anim":
            for d in group:
                d["an"] = fx["value"]
        elif op == "word.case":
            d = group[0]
            d["t"] = d["t"].upper() if fx["upper"] else d["t"].lower()
        elif op == "word.font":
            d = group[0]
            like = fx.get("like")
            fam = like if like in fontguess.REEL_FONTS and fontguess.KIND.get(like, "sans") == fx["kind"] else \
                next((q for q, kd in fontguess.KIND.items() if kd == fx["kind"]), None)
            if fx["kind"] == "sans" or not fam:
                d["font"] = plan.KEY if d.get("font") in (plan.KEY, plan.HEAVY) else plan.SANS
            else:
                d["font"] = fontguess.REEL_FONTS[fam][0 if d.get("font") in (plan.KEY, plan.HEAVY) else 1]
            if d.get("style") == "chrome" and fx["kind"] in ("script", "serif"):
                d["style"] = "pro"
            d["tr"] = -40 if d["font"].startswith("InterTight") else 0
        done.append(f)
    return done
