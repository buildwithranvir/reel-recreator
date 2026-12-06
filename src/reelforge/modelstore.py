"""Model weights: what each analyzer needs, whether it's cached, and how to fetch it (once)."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional

from .device import detect_device, whisper_choice
from .paths import configure_model_cache, models_dir

log = logging.getLogger(__name__)

WHISPER_REPOS = {
    "large-v3": "Systran/faster-whisper-large-v3",
    "large-v3-turbo": "mobiuslabsgmbh/faster-whisper-large-v3-turbo",
    "medium": "Systran/faster-whisper-medium",
    "small": "Systran/faster-whisper-small",
}
DEMUCS_FILE = "955717e8-8726e21a.th"  # htdemucs


@dataclass
class ModelSpec:
    key: str
    label: str
    approx_mb: float
    is_cached: Callable[[], bool]
    fetch: Callable[[], None]
    note: str = ""


def _torch_ckpt_dir() -> Path:
    return models_dir() / "torch" / "hub" / "checkpoints"


def _whisper_cached(name: str) -> bool:
    repo = WHISPER_REPOS[name]
    d = models_dir() / "whisper" / f"models--{repo.replace('/', '--')}" / "snapshots"
    return d.is_dir() and any((s / "model.bin").is_file() for s in d.iterdir())


def _whisper_size_mb(name: str) -> float:
    approx = {"large-v3": 3090, "large-v3-turbo": 1620, "medium": 1530, "small": 485}[name]
    try:
        from huggingface_hub import HfApi

        info = HfApi().model_info(WHISPER_REPOS[name], files_metadata=True, timeout=10)
        return sum((s.size or 0) for s in info.siblings) / 1e6 or approx
    except Exception:
        return approx


def _fetch_whisper(name: str) -> None:
    from faster_whisper.utils import download_model

    download_model(name, cache_dir=str(models_dir() / "whisper"))


def _demucs_cached() -> bool:
    """demucs ≥4.1 pulls htdemucs from the HF hub (adefossez/HTDemucs); older builds used a torch-hub file."""
    if (_torch_ckpt_dir() / DEMUCS_FILE).is_file():
        return True
    snaps = models_dir() / "huggingface" / "hub" / "models--adefossez--HTDemucs" / "snapshots"
    return snaps.is_dir() and any(f.is_file() and f.stat().st_size > 1e6 for s in snaps.iterdir() for f in s.rglob("*"))


def _fetch_demucs() -> None:
    from demucs.pretrained import get_model

    get_model("htdemucs")


BEAT_THIS_URL = "https://cloud.cp.jku.at/public.php/dav/files/7ik4RrBKTS273gp/{name}.ckpt"  # official (CPJKU)


def download_resumable(url: str, dest: Path, attempts: int = 30, chunk: int = 1 << 16) -> Path:
    """Download to dest via dest.part, resuming with HTTP Range after dropped connections, and only rename
    into place once the byte count matches Content-Length. (torch.hub keeps truncated files when the JKU
    server closes a connection early, which then fails to load.)"""
    import time
    import urllib.request

    part = dest.with_name(dest.name + ".part")
    dest.parent.mkdir(parents=True, exist_ok=True)
    total: Optional[int] = None
    for attempt in range(1, attempts + 1):
        have = part.stat().st_size if part.exists() else 0
        if total is not None and have >= total:
            break
        req = urllib.request.Request(url, headers={"User-Agent": "reelforge", **({"Range": f"bytes={have}-"} if have else {})})
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                if have and r.status != 206:  # server ignored Range: start over
                    have = 0
                    part.unlink(missing_ok=True)
                length = r.headers.get("Content-Length")
                if length is not None:
                    total = have + int(length)
                with open(part, "ab") as f:
                    while True:
                        buf = r.read(chunk)
                        if not buf:
                            break
                        f.write(buf)
        except Exception as exc:  # noqa: BLE001 - network errors of every kind are retried
            log.info("%s: connection dropped at %.1f MB (%s); resuming (attempt %d/%d)", dest.name,
                     (part.stat().st_size if part.exists() else 0) / 1e6, type(exc).__name__, attempt, attempts)
            time.sleep(min(2 * attempt, 15))
            continue
        if total is None or part.stat().st_size >= total:
            break
    size = part.stat().st_size if part.exists() else 0
    if total is None or size != total:
        raise RuntimeError(f"download of {url} incomplete ({size} of {total} bytes); re-run to resume")
    part.replace(dest)
    return dest


def beat_this_ckpt(name: str) -> Path:
    return _torch_ckpt_dir() / f"beat_this-{name}.ckpt"


def ensure_beat_this(name: str) -> Path:
    p = beat_this_ckpt(name)
    if not p.is_file():
        log.info("downloading beat_this %s from the official CPJKU server", name)
        download_resumable(BEAT_THIS_URL.format(name=name), p)
    return p


def _fetch_beat_this() -> None:
    ensure_beat_this("small0")
    ensure_beat_this("final0")


def _paddle_cached() -> bool:
    root = models_dir() / "paddleocr"
    return all((root / l / "rec").is_dir() and any((root / l / "rec").iterdir())
               for l in ("en",)) if root.is_dir() else False


def _fetch_paddle() -> None:
    import numpy as np

    from .analyzers.ocr import paddle_engine

    for lang in ("en", "hi"):
        paddle_engine(lang)(np.full((64, 256, 3), 255, np.uint8))


def _easyocr_cached() -> bool:
    d = models_dir() / "easyocr"
    return d.is_dir() and any(p.suffix == ".pth" and "craft" in p.name for p in d.iterdir()) and \
        any(p.name.startswith(("english", "latin")) for p in d.iterdir())


def _fetch_easyocr() -> None:
    import easyocr

    for langs in (["en"], ["hi", "en"]):
        easyocr.Reader(langs, gpu=False, model_storage_directory=str(models_dir() / "easyocr"), verbose=False)


def _transnet_cached() -> bool:
    try:
        import importlib.resources as r

        return (r.files("transnetv2_pytorch") / "transnetv2-pytorch-weights.pth").is_file()
    except Exception:
        return False


def specs(mode: str = "full", with_inpaint: bool = False, all_whisper: bool = False) -> list[ModelSpec]:
    configure_model_cache()
    dev = detect_device()
    names = {whisper_choice("full", dev)[0], whisper_choice("fast", dev)[0]}
    if all_whisper:
        names = set(WHISPER_REPOS)
    out = [
        ModelSpec("transnetv2", "TransNetV2 (bundled with transnetv2-pytorch)", 0, _transnet_cached, lambda: None,
                  "ships inside the pip package"),
        ModelSpec("htdemucs", "Demucs htdemucs", 84, _demucs_cached, _fetch_demucs),
    ]
    for n in sorted(names):
        out.append(ModelSpec(f"whisper-{n}", f"faster-whisper {n}", _whisper_size_mb(n),
                             (lambda n=n: _whisper_cached(n)), (lambda n=n: _fetch_whisper(n))))
    out.append(ModelSpec("paddleocr", "PaddleOCR det+rec (en, devanagari)", 30, _paddle_cached, _fetch_paddle))
    out.append(ModelSpec("easyocr", "EasyOCR CRAFT + en/hi (fallback)", 110, _easyocr_cached, _fetch_easyocr))
    out.append(ModelSpec("beat_this", "beat_this final0 (official JKU server; can be slow)", 81,
                         lambda: beat_this_ckpt("final0").is_file(), _fetch_beat_this,
                         "small0 (8 MB) is used until final0 is cached"))
    if with_inpaint:
        from .inpaint import propainter_cached, fetch_propainter

        out.append(ModelSpec("propainter", "ProPainter + RAFT + flow completion (non-commercial licence)", 520,
                             propainter_cached, fetch_propainter))
    return out


def download_all(mode: str = "full", with_inpaint: bool = False, confirm: Optional[Callable[[float], bool]] = None,
                 all_whisper: bool = False) -> list[tuple[str, str]]:
    ss = specs(mode, with_inpaint, all_whisper)
    todo = [s for s in ss if not s.is_cached()]
    total = sum(s.approx_mb for s in todo)
    for s in ss:
        log.info("%-48s %8.0f MB  %s", s.label, s.approx_mb, "cached" if s.is_cached() else "to download")
    log.info("Total to download: %.2f GB", total / 1000)
    if todo and confirm is not None and not confirm(total):
        return [(s.key, "skipped") for s in todo]
    results = []
    for s in todo:
        log.info("fetching %s ...", s.label)
        try:
            s.fetch()
            results.append((s.key, "ok" if s.is_cached() else "fetched (cache check inconclusive)"))
        except Exception as exc:
            log.error("failed to fetch %s: %s", s.label, exc)
            results.append((s.key, f"failed: {exc}"))
    return results
