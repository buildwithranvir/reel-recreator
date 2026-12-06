from __future__ import annotations

import importlib.util
from pathlib import Path

spec = importlib.util.spec_from_file_location("evalmod", Path(__file__).parents[1] / "scripts" / "eval.py")
ev = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ev)  # type: ignore[union-attr]


def test_cut_f1_tolerance():
    f1, p, r = ev.cut_f1([10, 31, 60], [10, 30, 45])
    assert (p, r) == (2 / 3, 2 / 3) and abs(f1 - 2 / 3) < 1e-9
    assert ev.cut_f1([], [])[0] == 1.0


def test_caption_cer():
    truth = [{"start": 0, "end": 1, "text": "HELLO"}, {"start": 2, "end": 3, "text": "WORLD"}]
    pred = [{"start": 0.1, "end": 1.1, "text": "HELL0"}]
    assert abs(ev.caption_cer(pred, truth) - (1 + 5) / 10) < 1e-9
