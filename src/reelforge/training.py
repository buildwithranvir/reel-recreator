"""Training loop over the user's own reels (`reelforge train`).

1. Font recognizer: trains (or keeps training) reelforge.fontnet on the GPU, on synthetic lines of every indexed
   font face; matching uses it to propose candidates that the exact pixel fit then confirms or rejects.
2. Reels: runs the full pipeline on every video in the training folder.
3. Scorecard: per reel, how many texts were rebuilt, how well their fonts fit, which ones are weak and why, and
   which fonts the reels use (font_prior.json in the font library, for reference and future tie-breaks).
"""

from __future__ import annotations

import json
import logging
from collections import Counter
from pathlib import Path
from typing import Any

log = logging.getLogger(__name__)

WEAK_FIT = 0.6  # a text layer whose font fit is below this is listed for review
GOOD_FIT = 0.75


def summarize_runs(runs: Path) -> dict[str, Any]:
    """Read every <runs>/<reel>/report.json; write summary.json + summary.md there and font_prior.json."""
    reels: list[dict[str, Any]] = []
    fams: Counter[str] = Counter()
    for rep_p in sorted(runs.glob("*/report.json")):
        try:
            rep = json.loads(rep_p.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            log.warning("skipping %s: %s", rep_p, exc)
            continue
        texts = (rep.get("layers") or {}).get("text") or []
        fits = [float(t.get("font_match") or 0.0) for t in texts]
        weak = [{"id": t.get("id"), "text": t.get("text"), "font": t.get("font"), "fit": t.get("font_match")}
                for t in texts if float(t.get("font_match") or 0.0) < WEAK_FIT]
        for t in texts:
            if float(t.get("font_match") or 0.0) >= GOOD_FIT:
                fams[str(t.get("font", "")).rsplit(" ", 1)[0]] += 1
        stages = {s["name"]: s["status"] for s in rep.get("stages", [])}
        cc = rep.get("capcut") or {}
        reels.append({
            "reel": rep_p.parent.name, "texts": len(texts),
            "mean_fit": round(sum(fits) / len(fits), 3) if fits else None,
            "good": sum(f >= GOOD_FIT for f in fits), "weak": weak,
            "failed_stages": [k for k, v in stages.items() if v == "failed"],
            "not_reconstructed": rep.get("not_reconstructed", []),
            "capcut": bool(cc.get("ok")), "filmcraft": bool((rep.get("filmcraft_status") or {}).get("ok")),
        })
    all_fits = [r["mean_fit"] for r in reels if r["mean_fit"] is not None]
    summary = {"reels": reels, "videos": len(reels), "texts": sum(r["texts"] for r in reels),
               "mean_fit": round(sum(all_fits) / len(all_fits), 3) if all_fits else None,
               "fonts": fams.most_common(30)}
    runs.mkdir(parents=True, exist_ok=True)
    (runs / "summary.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")
    (runs / "summary.md").write_text(_markdown(summary), encoding="utf-8")
    try:
        from .fontlib import library_dir

        total = sum(fams.values())
        if total:
            prior = {f: round(n / total, 4) for f, n in fams.most_common()}
            (library_dir() / "font_prior.json").write_text(json.dumps(prior, indent=2), encoding="utf-8")
    except Exception as exc:
        log.warning("font prior not written: %s", exc)
    return summary


def _markdown(s: dict[str, Any]) -> str:
    L = ["# Training reels: scorecard", "",
         f"{s['videos']} reels, {s['texts']} rebuilt text layers, mean font fit {s['mean_fit']}.", "",
         "| Reel | Texts | Good fit | Mean fit | Weak | Failed stages | CapCut | FilmCraft |",
         "|---|---|---|---|---|---|---|---|"]
    for r in s["reels"]:
        L.append(f"| {r['reel']} | {r['texts']} | {r['good']} | {r['mean_fit']} | {len(r['weak'])} | "
                 f"{', '.join(r['failed_stages']) or '-'} | {'yes' if r['capcut'] else 'no'} | "
                 f"{'yes' if r['filmcraft'] else 'no'} |")
    L += ["", "## Weak text layers (font fit below %.2f)" % WEAK_FIT, ""]
    for r in s["reels"]:
        for w in r["weak"]:
            L.append(f"- {r['reel']} {w['id']}: {str(w['text'])[:40]!r} -> {w['font']} ({w['fit']})")
    L += ["", "## Fonts the reels use (fit >= %.2f)" % GOOD_FIT, ""]
    L += [f"- {f}: {n}" for f, n in s["fonts"]]
    return "\n".join(L) + "\n"
