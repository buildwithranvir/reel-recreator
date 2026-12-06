"""Score the pipeline against hand-labelled reels in eval/labels/*.json.

Metrics (per reel and mean):
  - cut F1: predicted cuts (pipeline output, before any review corrections) vs labelled cuts, ±1 frame;
  - beat F-measure: mir_eval, ±70 ms (only when the label file has beats);
  - caption CER: character error rate of OCR captions, each labelled caption matched to the predicted caption
    with the largest time overlap (unmatched = all characters wrong).

Label format (written by the review screen's Regenerate, or by hand):
  {"reel_id": "...", "fps": 30.0, "cuts": [frames...], "beats": [seconds...],
   "captions": [{"start": s, "end": s, "text": "..."}], "source": "optional path/URL to re-run"}

Usage:
  uv run python scripts/eval.py [--labels eval/labels] [--out out] [--run] [--mode fast|full]
  --run re-runs the pipeline for labelled reels whose analysis is missing (needs "source" in the label file).
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from pathlib import Path

import numpy as np

log = logging.getLogger("eval")


def cut_f1(pred: list[int], truth: list[int], tol: int = 1) -> tuple[float, float, float]:
    pred, truth = sorted(pred), sorted(truth)
    used: set[int] = set()
    tp = 0
    for p in pred:
        best = None
        for i, t in enumerate(truth):
            if i not in used and abs(p - t) <= tol and (best is None or abs(p - t) < abs(p - truth[best])):
                best = i
        if best is not None:
            used.add(best)
            tp += 1
    prec = tp / len(pred) if pred else (1.0 if not truth else 0.0)
    rec = tp / len(truth) if truth else 1.0
    f1 = 2 * prec * rec / (prec + rec) if prec + rec else 0.0
    return f1, prec, rec


def levenshtein(a: str, b: str) -> int:
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1]


def _norm(t: str) -> str:
    return " ".join(t.casefold().split())


def caption_cer(pred: list[dict], truth: list[dict]) -> float:
    errors, total = 0, 0
    for t in truth:
        ref = _norm(t["text"])
        total += len(ref)
        best, best_ov = None, 0.0
        for p in pred:
            ov = min(p["end"], t["end"]) - max(p["start"], t["start"])
            if ov > best_ov:
                best, best_ov = p, ov
        errors += levenshtein(_norm(best["text"]), ref) if best else len(ref)
    return errors / total if total else 0.0


def score(label: dict, out_root: Path) -> dict:
    rid = label["reel_id"]
    ana = out_root / rid / "analysis"
    res: dict = {"reel_id": rid}
    cuts = json.loads((ana / "cuts.json").read_text(encoding="utf-8")) if (ana / "cuts.json").is_file() else None
    if cuts is not None:
        pred = [b["frame"] for b in cuts["boundaries"] if b["confidence"] >= cuts["accepted_threshold"]]
        f1, p, r = cut_f1(pred, label.get("cuts", []))
        res.update(cut_f1=round(f1, 4), cut_precision=round(p, 4), cut_recall=round(r, 4))
    if label.get("beats") and (ana / "beats.json").is_file():
        import mir_eval

        beats = json.loads((ana / "beats.json").read_text(encoding="utf-8"))
        ref = mir_eval.beat.trim_beats(np.asarray(label["beats"], float))
        est = mir_eval.beat.trim_beats(np.asarray(beats["beats"], float))
        res["beat_f"] = round(float(mir_eval.beat.f_measure(ref, est, f_measure_threshold=0.07)), 4)
    if label.get("captions") and (ana / "ocr.json").is_file():
        ocr = json.loads((ana / "ocr.json").read_text(encoding="utf-8"))
        pred = [e for e in ocr["events"] if e["kind"] == "caption"]
        res["caption_cer"] = round(caption_cer(pred, label["captions"]), 4)
    return res


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--labels", type=Path, default=Path("eval/labels"))
    ap.add_argument("--out", type=Path, default=Path("out"))
    ap.add_argument("--run", action="store_true")
    ap.add_argument("--mode", default="full")
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")

    files = sorted(args.labels.glob("*.json"))
    if not files:
        log.error("no label files in %s", args.labels)
        return 1
    rows = []
    for f in files:
        label = json.loads(f.read_text(encoding="utf-8"))
        if args.run and not (args.out / label["reel_id"] / "analysis" / "cuts.json").is_file():
            src = label.get("source")
            if not src:
                log.warning("%s: no analysis and no 'source' to re-run", f.name)
            else:
                from reelforge.pipeline import RunOptions, run_pipeline

                run_pipeline(RunOptions(source=src, out_root=args.out, mode=args.mode))
        rows.append(score(label, args.out))

    keys = ["cut_f1", "cut_precision", "cut_recall", "beat_f", "caption_cer"]
    print(f"{'reel':<28}" + "".join(f"{k:>14}" for k in keys))
    for r in rows:
        print(f"{r['reel_id'][:27]:<28}" + "".join(f"{r.get(k, '-'):>14}" for k in keys))
    means = {k: np.mean([r[k] for r in rows if k in r]) for k in keys if any(k in r for r in rows)}
    print(f"{'MEAN':<28}" + "".join(f"{round(means[k], 4) if k in means else '-':>14}" for k in keys))
    return 0


if __name__ == "__main__":
    sys.exit(main())
