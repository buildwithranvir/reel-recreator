"""Analyzers: each takes media paths + options and returns a pydantic model from reelforge.models.

They never import writers or the timeline builder.
"""

from __future__ import annotations

from typing import Callable, Optional

Progress = Optional[Callable[[float, str], None]]
"""progress(fraction 0-1, message). Analyzers should call it periodically; it may raise Cancelled."""


def report(progress: Progress, frac: float, msg: str = "") -> None:
    if progress is not None:
        progress(max(0.0, min(1.0, frac)), msg)
