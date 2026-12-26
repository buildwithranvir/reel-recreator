"""Glyph index: every candidate face's characters pre-rendered once, so thousands of faces can be compared with a
measured word in well under a second.

For each face and each character of CHARSET the index keeps the antialiased glyph bitmap at EM pixels per em, its
ink box relative to the pen position on the baseline, and its advance width (all in pixels at EM). A word is
composed by placing glyphs at their advances (+ letter spacing): kerning is left out here; the shortlist is
re-rendered exactly (with kerning, at the measured size) by the matcher.

Stored in <fonts>/index/: meta.json (faces, in index order, with a fingerprint of the font files) and arrays.npz
(per face x character: offset into the pixel blob, w, h, x0, y0, advance, present) + pixels.npy (uint8 blob,
memory-mapped). Rebuilt when the candidate fonts change (`ensure_index()`); building ~6000 faces takes a minute
or two on several cores.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Callable, Optional

import numpy as np

from . import fontlib

log = logging.getLogger(__name__)

EM = 40
VERSION = 2
CHARSET = (" " + "".join(chr(c) for c in range(33, 127)) + "’‘“”\u2013\u2014…éè"
           "àñüöäç")
CHAR_INDEX = {c: i for i, c in enumerate(CHARSET)}


def index_dir():
    return fontlib.library_dir() / "index"


def _fingerprint(faces) -> str:
    h = hashlib.sha1(f"v{VERSION}|{EM}|{CHARSET}".encode())
    for f in faces:
        try:
            st = os.stat(f.path)
            h.update(f"{f.path}|{st.st_size}|{int(st.st_mtime)}|{f.family}|{f.style}\n".encode())
        except OSError:
            h.update(f"{f.path}|missing\n".encode())
    return h.hexdigest()


def _render_face(path: str) -> Optional[tuple[np.ndarray, np.ndarray, bytes]]:
    """(int table [C, 6]: offset-in-face-blob, w, h, x0, y0, present), advances [C], pixel blob) or None."""
    from fontTools.ttLib import TTFont
    from PIL import Image, ImageDraw, ImageFont

    try:
        tt = TTFont(path, lazy=True, fontNumber=0)
        cmap = tt.getBestCmap() or {}
        tt.close()
        if sum(1 for c in "AaEeOoRrSsTt" if ord(c) in cmap) < 8:
            return None  # not a Latin text font
        font = ImageFont.truetype(path, EM, layout_engine=ImageFont.Layout.BASIC)
    except Exception as exc:
        log.debug("index: cannot load %s: %s", path, exc)
        return None
    tab = np.zeros((len(CHARSET), 6), np.int32)
    adv = np.zeros(len(CHARSET), np.float32)
    blob = bytearray()
    size = 4 * EM
    for i, ch in enumerate(CHARSET):
        if ord(ch) not in cmap:
            continue
        try:
            adv[i] = font.getlength(ch)
        except Exception:
            continue
        tab[i, 5] = 1
        if ch == " ":
            continue
        img = Image.new("L", (size, size), 0)
        ImageDraw.Draw(img).text((EM, 2 * EM), ch, font=font, fill=255, anchor="ls")
        a = np.asarray(img)
        ys, xs = np.nonzero(a)
        if len(xs) == 0:
            continue
        x0, y0, x1, y1 = xs.min(), ys.min(), xs.max() + 1, ys.max() + 1
        g = np.ascontiguousarray(a[y0:y1, x0:x1])
        tab[i] = (len(blob), x1 - x0, y1 - y0, x0 - EM, y0 - 2 * EM, 1)
        blob += g.tobytes()
    return tab, adv, bytes(blob)


@dataclass
class GlyphIndex:
    faces: tuple  # fontlib.FontFace, index order
    tab: np.ndarray  # [F, C, 6] int32: offset (into pixels), w, h, x0, y0, present
    adv: np.ndarray  # [F, C] float32
    pixels: np.ndarray  # uint8 blob
    _cache: dict = field(default_factory=dict, repr=False)
    _rows_cache: dict = field(default_factory=dict, repr=False)

    def glyph(self, fi: int, ci: int) -> Optional[np.ndarray]:
        key = fi * len(CHARSET) + ci
        g = self._cache.get(key)
        if g is None:
            off, w, h = (int(v) for v in self.tab[fi, ci, :3])
            if w == 0 or h == 0:
                return None
            g = self.pixels[off:off + w * h].reshape(h, w)
            if len(self._cache) < 400000:
                self._cache[key] = g
        return g

    def _rows(self, fi: int):
        """Per-character metrics of face fi as plain Python lists (numpy scalar indexing is slow in loops)."""
        r = self._rows_cache.get(fi)
        if r is None:
            r = (self.tab[fi].tolist(), self.adv[fi].tolist())
            self._rows_cache[fi] = r
        return r

    def covers(self, fi: int, text: str) -> bool:
        tab, _adv = self._rows(fi)
        return all(c in CHAR_INDEX and tab[CHAR_INDEX[c]][5] for c in text)

    def geometry(self, fi: int, text: str, tracking: float = 0.0):
        """Ink box (x0, y0, x1, y1) of the composed word relative to the pen start on the baseline, without
        drawing it; None if a character is missing."""
        tab, adv = self._rows(fi)
        pen = 0.0
        X0 = Y0 = 10 ** 9
        X1 = Y1 = -10 ** 9
        for c in text:
            ci = CHAR_INDEX.get(c)
            if ci is None:
                return None
            _o, w, h, x0, y0, _p = tab[ci]
            if w and h:
                x = int(round(pen + x0))
                X0, Y0 = min(X0, x), min(Y0, y0)
                X1, Y1 = max(X1, x + w), max(Y1, y0 + h)
            pen += adv[ci] + tracking
        return None if X1 < X0 else (X0, Y0, X1, Y1)

    def compose(self, fi: int, text: str, tracking: float = 0.0):
        """Word image (float32 0..1, cropped to its ink) at EM px/em, with `tracking` px added after each
        character. Returns (image, (x0, y0) of the ink relative to the pen start on the baseline, advance)."""
        tab, adv = self._rows(fi)
        items = []
        pen = 0.0
        for c in text:
            ci = CHAR_INDEX.get(c)
            if ci is None:
                return None, None, 0.0
            _o, w, h, x0, y0, _p = tab[ci]
            if w and h:
                items.append((int(round(pen + x0)), y0, self.glyph(fi, ci)))
            pen += adv[ci] + tracking
        if not items:
            return None, None, pen
        X0 = min(x for x, _y, _g in items)
        Y0 = min(y for _x, y, _g in items)
        X1 = max(x + g.shape[1] for x, _y, g in items)
        Y1 = max(y + g.shape[0] for _x, y, g in items)
        out = np.zeros((Y1 - Y0, X1 - X0), np.uint8)
        for x, y, g in items:
            sl = out[y - Y0:y - Y0 + g.shape[0], x - X0:x - X0 + g.shape[1]]
            np.maximum(sl, g, out=sl)
        return out.astype(np.float32) * (1 / 255.0), (X0, Y0), pen - tracking


def _paths():
    d = index_dir()
    return d / "meta.json", d / "arrays.npz", d / "pixels.npy"


def build_index(faces, progress: Optional[Callable[[int, int], None]] = None, workers: Optional[int] = None) -> None:
    meta_p, arr_p, pix_p = _paths()
    meta_p.parent.mkdir(parents=True, exist_ok=True)
    paths = [f.path for f in faces]
    workers = workers or max(1, min(8, (os.cpu_count() or 2) - 1))
    results: list = [None] * len(paths)
    with ProcessPoolExecutor(max_workers=workers) as ex:
        for i, r in enumerate(ex.map(_render_face, paths, chunksize=16)):
            results[i] = r
            if progress and (i % 50 == 0 or i == len(paths) - 1):
                progress(i + 1, len(paths))
    keep = [i for i, r in enumerate(results) if r is not None]
    tab = np.zeros((len(keep), len(CHARSET), 6), np.int32)
    adv = np.zeros((len(keep), len(CHARSET)), np.float32)
    total = sum(len(results[i][2]) for i in keep)
    pix = np.lib.format.open_memmap(str(pix_p) + ".part", mode="w+", dtype=np.uint8, shape=(max(1, total),))
    off = 0
    for j, i in enumerate(keep):
        t, a, blob = results[i]
        t = t.copy()
        t[:, 0] += off
        tab[j], adv[j] = t, a
        pix[off:off + len(blob)] = np.frombuffer(blob, np.uint8)
        off += len(blob)
    pix.flush()
    del pix
    os.replace(str(pix_p) + ".part", pix_p)
    np.savez(arr_p, tab=tab, adv=adv)
    kept = [faces[i] for i in keep]
    meta = {"version": VERSION, "em": EM, "fingerprint": _fingerprint(faces),
            "faces": [[f.family, f.style, f.path, f.source, f.legacy_family, f.legacy_style, f.rank] for f in kept]}
    meta_p.write_text(json.dumps(meta), encoding="utf-8")
    load_index.cache_clear()
    log.info("font index: %d faces (%d skipped: not Latin text fonts), %.0f MB", len(kept), len(faces) - len(kept),
             total / 1e6)


def index_current(faces) -> bool:
    meta_p, arr_p, pix_p = _paths()
    if not (meta_p.is_file() and arr_p.is_file() and pix_p.is_file()):
        return False
    try:
        return json.loads(meta_p.read_text(encoding="utf-8")).get("fingerprint") == _fingerprint(faces)
    except Exception:
        return False


_checked: set = set()


def ensure_index(faces=None, progress: Optional[Callable[[int, int], None]] = None) -> GlyphIndex:
    """The index for `faces` (default: all candidates), built first if missing or stale. The fonts on disk are
    checked once per process."""
    if faces is None and "all" in _checked:
        return load_index()
    faces = faces if faces is not None else fontlib.candidates()
    if not index_current(faces):
        log.info("building the font index for %d faces (once; rebuilt when fonts change)", len(faces))
        build_index(faces, progress)
    _checked.add("all")
    return load_index()


@lru_cache(maxsize=1)
def load_index() -> GlyphIndex:
    meta_p, arr_p, pix_p = _paths()
    meta = json.loads(meta_p.read_text(encoding="utf-8"))
    arrs = np.load(arr_p)
    faces = tuple(fontlib.FontFace(fam, sty, path, src, lf, ls, int(rank))
                  for fam, sty, path, src, lf, ls, rank in meta["faces"])
    # a plain ndarray view of the memory map: slicing a np.memmap object is ~10x slower
    return GlyphIndex(faces, arrs["tab"], arrs["adv"], np.load(pix_p, mmap_mode="r").view(np.ndarray))
