"""Plain-text sidecar exports read only from the Timeline: SRT, beats CSV, text-events JSON."""

from __future__ import annotations

import csv
import json
from pathlib import Path

from ..timeline.model import Caption, Timeline


def srt_time(t: float) -> str:
    ms = int(round(max(0.0, t) * 1000))
    h, ms = divmod(ms, 3_600_000)
    m, ms = divmod(ms, 60_000)
    s, ms = divmod(ms, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def _wrap(text: str, width: int = 42) -> str:
    if "\n" in text or len(text) <= width:
        return text
    words, lines, cur = text.split(), [], ""
    for w in words:
        if cur and len(cur) + 1 + len(w) > width:
            lines.append(cur)
            cur = w
        else:
            cur = f"{cur} {w}".strip()
    if cur:
        lines.append(cur)
    if len(lines) > 2:  # keep two balanced lines
        half = (len(words) + 1) // 2
        lines = [" ".join(words[:half]), " ".join(words[half:])]
    return "\n".join(lines)


def write_srt(captions: list[Caption], path: Path) -> int:
    path.parent.mkdir(parents=True, exist_ok=True)
    caps = [c for c in sorted(captions, key=lambda c: c.start) if c.text.strip() and c.end > c.start]
    with path.open("w", encoding="utf-8", newline="\n") as f:
        for i, c in enumerate(caps, 1):
            f.write(f"{i}\n{srt_time(c.start)} --> {srt_time(c.end)}\n{_wrap(c.text.strip())}\n\n")
    return len(caps)


def write_beats_csv(tl: Timeline, path: Path) -> int:
    rows = [m for m in tl.markers if m.kind in ("beat", "downbeat")]
    with path.open("w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["time_s", "frame", "kind", "label"])
        for m in rows:
            w.writerow([f"{tl.rate.to_seconds(m.frame):.4f}", m.frame, m.kind, m.name])
    return len(rows)


def write_text_events(tl: Timeline, path: Path) -> None:
    data = {name: [c.model_dump() for c in caps] for name, caps in tl.captions.items()}
    data["markers"] = [m.model_dump() for m in tl.markers if m.kind == "text"]
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
