"""What is in a picture: faces, people, and a fingerprint for "does this look like that"."""
from __future__ import annotations

import subprocess
from functools import lru_cache
from pathlib import Path

import cv2
import numpy as np

from ..ffmpeg import _CREATE_NO_WINDOW
from ..modelstore import download_resumable
from ..paths import models_dir

YUNET = "https://huggingface.co/opencv/face_detection_yunet/resolve/main/face_detection_yunet_2023mar.onnx"
RVM = "https://github.com/PeterL1n/RobustVideoMatting/releases/download/v1.0.0/rvm_resnet50_fp32.torchscript"
CLIP = ("https://openaipublic.azureedge.net/clip/models/40d365715913c9da98579312b702a82c18be219cc2a73407c4526f58eba950af/"
        "ViT-B-32.pt")


def _model(rel: str, url: str) -> Path:
    p = models_dir() / rel
    if not p.is_file():
        p.parent.mkdir(parents=True, exist_ok=True)
        download_resumable(url, p)
    return p


def matting_model() -> Path:
    return _model("rvm/rvm_resnet50.torchscript", RVM)


@lru_cache(maxsize=1)
def _yunet():
    return cv2.FaceDetectorYN.create(str(_model("yunet/face.onnx", YUNET)), "", (320, 320), .75)


def _found(img: np.ndarray) -> list[tuple[float, float, float, float, bool]]:
    h, w = img.shape[:2]
    k = 640 / max(h, w)
    sm = cv2.resize(img, (int(w * k), int(h * k)), interpolation=cv2.INTER_AREA)
    if sm.mean() < 70:  # dark rooms: lift before looking
        sm = (np.clip(sm / 255.0, 0, 1) ** .55 * 255).astype(np.uint8)
    d = _yunet()
    d.setInputSize((sm.shape[1], sm.shape[0]))
    _, f = d.detect(sm)
    out = []
    for q in [] if f is None else f:
        x, y, fw, fh = q[:4]
        up = (q[5] + q[7]) / 2 < (q[11] + q[13]) / 2  # the eyes are above the mouth
        out.append((float((x + fw / 2) / sm.shape[1]), float((y + fh / 2) / sm.shape[0]), float(fw / sm.shape[1]),
                    float(fh / sm.shape[0]), bool(up)))
    return sorted(out, key=lambda q: -q[3])


def faces(img: np.ndarray) -> list[tuple[float, float, float, float]]:
    """Faces the right way up in a BGR picture as (centre x, centre y, width, height), 0..1, largest first."""
    return [q[:4] for q in _found(img) if q[4]]


def upside_down(img: np.ndarray) -> bool:
    f = _found(img)
    return bool(f) and not f[0][4] or not f and any(q[4] for q in _found(img[::-1, ::-1].copy()))


_clip = None


def embed(imgs: list[np.ndarray]) -> np.ndarray:
    """Unit fingerprints of BGR pictures (CLIP)."""
    import torch

    global _clip
    if _clip is None:
        dev = "cuda" if torch.cuda.is_available() else "cpu"
        _clip = torch.jit.load(str(_model("clip/ViT-B-32.pt", CLIP)), map_location=dev).eval()
        _clip = _clip if dev == "cuda" else _clip.float()
    p0 = next(_clip.visual.parameters())
    mean, std = np.array([.4815, .4578, .4082], np.float32), np.array([.2686, .2613, .2758], np.float32)
    out = []
    for i in range(0, len(imgs), 32):
        x = np.stack([(cv2.resize(m, (224, 224), interpolation=cv2.INTER_AREA)[..., ::-1] / 255.0 - mean) / std
                      for m in imgs[i:i + 32]]).astype(np.float32)
        with torch.no_grad():
            y = _clip.encode_image(torch.from_numpy(x).permute(0, 3, 1, 2).to(p0.device, p0.dtype)).float().cpu().numpy()
        out.append(y / np.linalg.norm(y, axis=1, keepdims=True))
    return np.concatenate(out) if out else np.zeros((0, 512), np.float32)


def free() -> None:
    """Give the graphics memory back."""
    global _clip
    _clip = None
    from . import base

    base._net = None
    from ..device import free_gpu_memory

    free_gpu_memory()


def size_of(path: Path) -> tuple[int, int, float]:
    """(width, height, seconds) as displayed."""
    from ..probe import probe

    p = probe(path)
    return p.width, p.height, p.duration


def sample(path: Path, fps: float, w: int, h: int) -> np.ndarray:
    r = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-vf", f"fps={fps},scale={w}:{h}", "-f", "rawvideo",
                        "-pix_fmt", "bgr24", "-"], capture_output=True, creationflags=_CREATE_NO_WINDOW)
    return np.frombuffer(r.stdout, np.uint8).reshape(-1, h, w, 3)
