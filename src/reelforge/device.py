"""Runtime hardware detection and model-size selection."""

from __future__ import annotations

import gc
import logging
import os
import sys
from dataclasses import dataclass
from functools import lru_cache
from typing import Literal

log = logging.getLogger(__name__)

DeviceKind = Literal["cuda", "mps", "cpu"]
Mode = Literal["fast", "full"]


@dataclass(frozen=True)
class DeviceInfo:
    kind: DeviceKind
    name: str
    vram_gb: float  # 0 for cpu / unknown

    @property
    def torch_device(self) -> str:
        return self.kind

    @property
    def has_gpu(self) -> bool:
        return self.kind in ("cuda", "mps")


@lru_cache(maxsize=1)
def detect_device() -> DeviceInfo:
    if os.environ.get("REELFORGE_DEVICE") == "cpu":
        return DeviceInfo("cpu", "forced cpu", 0.0)
    try:
        import torch
    except ImportError:
        return DeviceInfo("cpu", "torch not installed", 0.0)
    if torch.cuda.is_available():
        props = torch.cuda.get_device_properties(0)
        return DeviceInfo("cuda", props.name, round(props.total_memory / 1024**3, 1))
    if getattr(torch.backends, "mps", None) and torch.backends.mps.is_available():
        return DeviceInfo("mps", "Apple MPS", 0.0)
    return DeviceInfo("cpu", "cpu", 0.0)


def whisper_choice(mode: Mode, dev: DeviceInfo) -> tuple[str, str, str]:
    """(model name, ctranslate2 device, compute_type). faster-whisper runs on CUDA or CPU only (no MPS)."""
    if dev.kind == "cuda":
        if mode == "full" and dev.vram_gb >= 5.5:
            return "large-v3", "cuda", "int8_float16"
        return "large-v3-turbo", "cuda", "int8_float16"
    return ("small" if mode == "fast" else "medium"), "cpu", "int8"


def free_gpu_memory() -> None:
    """Release cached VRAM between model stages (6 GB budget)."""
    gc.collect()
    try:
        import torch

        if torch.cuda.is_available():
            torch.cuda.empty_cache()
    except ImportError:
        pass


def add_cuda_dll_dirs() -> None:
    """On Windows, ctranslate2 (faster-whisper) needs cuBLAS/cuDNN DLLs; reuse the ones shipped inside torch/lib."""
    if sys.platform != "win32":
        return
    try:
        import torch
    except ImportError:
        return
    lib = os.path.join(os.path.dirname(torch.__file__), "lib")
    if os.path.isdir(lib):
        try:
            os.add_dll_directory(lib)
        except OSError as exc:  # pragma: no cover
            log.debug("add_dll_directory(%s) failed: %s", lib, exc)
        os.environ["PATH"] = lib + os.pathsep + os.environ.get("PATH", "")
