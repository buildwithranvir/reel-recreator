"""An email address on a screen that the user filmed is nobody's business: it is blurred in the edit."""
from __future__ import annotations

import logging
import re
from functools import lru_cache

import cv2
import numpy as np

from ..paths import models_dir

log = logging.getLogger("edit")
MAIL = re.compile(r"[\w.+-]{2,}\s?[@©]\s?[\w-]{2,}\s?[.,]\s?[a-z]{2,}|[\w.+-]{3,}(gmail|outlook|hotmail|yahoo|icloud|proton)\s?[.,]\s?(com|in|me|net|org)\b", re.I)


@lru_cache(maxsize=1)
def reader():
    """A quick reader: a screen has a hundred lines, and only one kind matters here."""
    from rapidocr import LangRec, ModelType, OCRVersion, RapidOCR

    return RapidOCR(params={"Global.log_level": "error", "Global.use_cls": False, "Global.model_root_dir": str(models_dir() / "rapidocr"), "Det.ocr_version": OCRVersion.PPOCRV5,
                            "Det.model_type": ModelType.MOBILE, "Rec.ocr_version": OCRVersion.PPOCRV5, "Rec.model_type": ModelType.MOBILE, "Rec.lang_type": LangRec.EN})


def boxes(pics) -> list[list[float]]:
    """[x0, y0, x1, y1] (0..1) of every email address in these pictures of one shot, big enough for all of them."""
    read, out = reader(), []
    for im in pics:
        h, w = im.shape[:2]
        try:
            r = read(im)
        except Exception as exc:
            log.warning("a picture was not read: %s", exc)
            continue
        for box, t in zip(r.boxes if r.boxes is not None else (), r.txts or ()):
            if not MAIL.search(t):
                continue
            b = np.asarray(box, np.float32)
            x0, y0, x1, y1 = b[:, 0].min(), b[:, 1].min(), b[:, 0].max(), b[:, 1].max()
            m = (y1 - y0) * .35
            new = [max(0.0, (x0 - 2 * m) / w), max(0.0, (y0 - m) / h), min(1.0, (x1 + 2 * m) / w), min(1.0, (y1 + m) / h)]
            for o in out:
                if min(o[2], new[2]) > max(o[0], new[0]) and min(o[3], new[3]) > max(o[1], new[1]):
                    o[:] = [min(o[0], new[0]), min(o[1], new[1]), max(o[2], new[2]), max(o[3], new[3])]
                    break
            else:
                out.append(new)
    return [[round(float(v), 4) for v in o] for o in out]


def cover(frames: np.ndarray, places: list[list[float]]) -> np.ndarray:
    """The frames with these places blurred beyond reading, with soft edges."""
    F = np.array(frames)
    h, w = F.shape[1:3]
    for a, b, c, d in places:
        x0, y0, x1, y1 = int(a * w), int(b * h), int(np.ceil(c * w)), int(np.ceil(d * h))
        if x1 - x0 < 4 or y1 - y0 < 4:
            continue
        k = max(2, (y1 - y0) // 6)
        soft = np.zeros((y1 - y0, x1 - x0), np.float32)
        soft[k:-k or None, (k if x0 else 0):(-k if x1 < w else None)] = 1
        soft = cv2.GaussianBlur(soft, (0, 0), k / 2)[..., None]
        for f in F:
            p = f[y0:y1, x0:x1]
            few = cv2.resize(p, (max(1, (x1 - x0) // (y1 - y0)), 1), interpolation=cv2.INTER_AREA)
            f[y0:y1, x0:x1] = (p * (1 - soft) + cv2.resize(few, (x1 - x0, y1 - y0), interpolation=cv2.INTER_CUBIC) * soft).astype(np.uint8)
    return F
