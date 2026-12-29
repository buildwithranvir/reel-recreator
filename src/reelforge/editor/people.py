"""Whose shot is it? In most reels the creator talks to the camera, and clips of somebody else or of something else come in between.

The creator is the face that is on screen the longest. Their shots are the ones the user films. All others are side clips: they are taken
from the reel as they are.
"""
from __future__ import annotations

import logging
from functools import lru_cache
from pathlib import Path

import cv2
import numpy as np

from ..frames import scaled_size
from . import vision

log = logging.getLogger(__name__)
SFACE = "https://huggingface.co/opencv/face_recognition_sface/resolve/main/face_recognition_sface_2021dec.onnx"
SAME = .36      # two faces this alike are one person (the model's own limit)
SMALL = .045    # of the picture's height: smaller faces are passers-by
ALIKE = .87     # a shot without a face that looks like one of the creator's: they looked away
VOICE = "https://github.com/k2-fsa/sherpa-onnx/releases/download/speaker-recongition-models/3dspeaker_speech_campplus_sv_en_voxceleb_16k.onnx"
HIS = .42       # voices this alike are one person
LOOKS = 5       # pictures of every shot


@lru_cache(maxsize=1)
def _sface():
    return cv2.FaceRecognizerSF.create(str(vision._model("sface/face.onnx", SFACE)), "")


def seen(img: np.ndarray) -> list[tuple[float, np.ndarray]]:
    """[(height of the face, 0..1; what makes it that face)], the largest first."""
    h, w = img.shape[:2]
    d = vision._yunet()
    k = min(1.0, 800 / max(h, w))
    sm = cv2.resize(img, (int(w * k), int(h * k)), interpolation=cv2.INTER_AREA) if k < 1 else img
    d.setInputSize((sm.shape[1], sm.shape[0]))
    _, f = d.detect(sm)
    out = []
    for q in [] if f is None else f:
        if q[3] / sm.shape[0] < SMALL:
            continue
        q = q.copy()
        q[:14] /= k
        e = _sface().feature(_sface().alignCrop(img, q)).ravel().astype(np.float32)
        out.append((float(q[3] / h), e / (np.linalg.norm(e) + 1e-6)))
    return sorted(out, key=lambda x: -x[0])


@lru_cache(maxsize=1)
def _voices():
    import onnxruntime

    return onnxruntime.InferenceSession(str(vision._model("voice/voice.onnx", VOICE)), providers=["CPUExecutionProvider"])


def voice(x: np.ndarray, rate: int) -> np.ndarray:
    """What makes this voice that voice. x: (n, channels) samples."""
    import torch
    import torchaudio

    y = torchaudio.functional.resample(torch.from_numpy(np.ascontiguousarray(x.mean(1))), rate, 16000)[None]
    f = torchaudio.compliance.kaldi.fbank(y, num_mel_bins=80, sample_frequency=16000, dither=0)
    e = _voices().run(None, {"x": (f - f.mean(0))[None].numpy()})[0][0]
    return e / (np.linalg.norm(e) + 1e-6)


def speaks(x: np.ndarray, rate: int, spans: list[tuple[float, float]], who: list[str]) -> list[bool | None]:
    """Is it the creator who is heard in each shot? None: nobody, or too short to tell. x: the voices of the reel."""
    from .sound import loud

    cut = [x[int(a * rate):int(b * rate)] for a, b in spans]
    full = max((loud(c) for c, w in zip(cut, who) if w == "me"), default=0)
    E = [voice(c, rate) if len(c) > .7 * rate and loud(c) > .25 * full > 0 else None for c in cut]
    mine = [e * len(c) for e, c, w in zip(E, cut, who) if e is not None and w == "me"]
    if not mine:
        return [None] * len(spans)
    ref = np.sum(mine, 0)
    ref /= np.linalg.norm(ref)
    return [None if e is None else w == "me" or bool(float(e @ ref) > HIS) for e, w in zip(E, who)]


def pictures(video: Path, probe, at: list[int], size: int = 1280) -> dict[int, np.ndarray]:
    """These frames of the video, blue green red."""
    from ..analyzers.textstyle import grab_frames

    w, h = scaled_size(probe.width, probe.height, size)
    return {k: np.ascontiguousarray(v[..., ::-1]) for k, v in grab_frames(video, w, h, sorted(set(at))).items()}


def sort(faces: list[list[tuple[float, np.ndarray]]], long: list[float], emb: np.ndarray, talks: list[float] = ()) -> list[str]:
    """"me" (the creator's own shot), "other" (somebody else) or "side" (no face) for every shot. faces: what was seen in it; long: its seconds; talks: how much is said in it."""
    who: list[dict] = []  # the people of the reel
    of: list[int | None] = []
    for i, L in enumerate(faces):
        here: dict[int, float] = {}
        for big, e in L:
            sims = [max(float(e @ q) for q in p["e"]) for p in who]
            k = int(np.argmax(sims)) if sims and max(sims) >= SAME else len(who)
            if k == len(who):
                who.append({"e": [], "time": 0.0})
            if len(who[k]["e"]) < 12:
                who[k]["e"].append(e)
            here[k] = here.get(k, 0) + big
        first = max(here, key=here.get) if here else None
        of.append(first)
        if first is not None:
            who[first]["time"] += long[i] * (1.6 if talks and talks[i] > .5 else 1.0) * (1.25 if i == 0 else 1.0)  # reels begin with their maker
    if not who:  # nobody to be seen: all of it was filmed by the creator
        return ["me"] * len(faces)
    main = max(range(len(who)), key=lambda k: who[k]["time"])
    out = ["me" if k == main else "side" if k is None else "other" for k in of]
    mine = [i for i, x in enumerate(out) if x == "me"]
    for i, k in enumerate(of):
        if k is None and len(emb) and max(float(emb[i] @ emb[j]) for j in mine) > ALIKE:
            out[i] = "me"
    return out


def who(video: Path, probe, shots: list[dict], words: list[tuple[float, float]] = ()) -> list[str]:
    """Whose is every shot of the reel. words: when something is said."""
    fps = probe.fps
    at = [sorted({int(s["a"] + (s["b"] - 1 - s["a"]) * u) for u in np.linspace(.12, .88, LOOKS if s["b"] - s["a"] > 12 else 2)}) for s in shots]
    pics = pictures(video, probe, [k for L in at for k in L])
    faces = [[q for k in L if k in pics for q in seen(pics[k])[:2]] for L in at]
    long = [(s["b"] - s["a"]) / fps for s in shots]
    talks = [sum(max(0.0, min(b, s["b"] / fps) - max(a, s["a"] / fps)) for a, b in words) / max(.1, t) for s, t in zip(shots, long)]
    return sort(faces, long, np.asarray([s["emb"] for s in shots], np.float32), talks)
