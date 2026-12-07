"""Synthetic training data for the font recogniser (a separate module: DataLoader workers on Windows re-import the
dataset class by name, so it must live at module level, and importing torch is kept out of fontnet.py)."""

from __future__ import annotations

import random
import time
from typing import Sequence

import torch

from . import fontindex
from .fontnet import synth_from_index, synth_sample


class SynthLines(torch.utils.data.IterableDataset):
    """Endless (input, face index) pairs, balanced over faces."""

    def __init__(self, paths: Sequence[str], seed: int):
        super().__init__()
        self.paths, self.seed = list(paths), seed

    def __iter__(self):
        info = torch.utils.data.get_worker_info()
        rng = random.Random(self.seed * 1000 + (info.id if info else 0) + int(time.time() * 1000) % 100000)
        idx = fontindex.load_index()  # memory-mapped: shared by the workers
        while True:
            ci = rng.randrange(len(self.paths))
            # mostly composed from the glyph index (fast); some true renders keep kerning and sizes > EM honest
            x = synth_sample(self.paths[ci], rng) if rng.random() < 0.04 else synth_from_index(idx, ci, rng)
            if x is not None:
                yield torch.from_numpy(x)[None], ci
