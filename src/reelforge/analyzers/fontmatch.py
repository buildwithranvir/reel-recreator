"""Font identification: which face, size and letter spacing draws exactly the text seen in the video.

  1. Coverage: the measured text is turned into a soft coverage map (0..1 per pixel, antialiasing kept): the
     background under the letters is estimated by inpainting it from the pixels around them, and each pixel's
     coverage is how far it moved from that background towards the fill colour. Several frames are averaged.
  2. Coarse pass over every indexed face (fontindex): the word is composed from pre-rendered glyphs, its letter
     spacing solved so that its width matches, scaled to the measured height and compared (soft IoU). Thousands
     of faces take well under a second.
  3. Fine pass over the shortlist, plus every other weight/italic of the shortlisted families: the text is
     rendered exactly (kerning, fractional size, 4x supersampled), size / spacing re-fitted, aligned to the
     measurement at sub-pixel precision, and compared after the same slight blur the video has.
  4. The best fit wins; Google Fonts popularity only breaks near-ties between look-alike faces.

The text itself is a variable too: each candidate spelling (OCR reading, case variants, the transcript's words)
is fitted and the one the pixels support best is kept.
"""

from __future__ import annotations

import difflib
import logging
import math
import re
from dataclasses import dataclass
from functools import lru_cache
from typing import Optional, Sequence

import numpy as np

from .. import fontindex, fontlib

log = logging.getLogger(__name__)

HN = 24  # coarse comparison height (px)
COARSE_TOP = 40
EXTRA_SPELL_FACES = 16
FAMILY_EXPAND = 12  # shortlisted families whose every face is refined
FINALISTS = 8
SS = 4  # supersampling of exact renders
MAX_TRACK_EM = 0.35


@dataclass
class FontFit:
    face: fontlib.FontFace
    score: float  # soft IoU of exact render vs measurement, 0..1
    size: float = 0.0  # em size in frame pixels
    tracking_px: float = 0.0  # added after each character, frame pixels
    text: str = ""  # the spelling that was fitted
    blur: float = 0.0
    phase: float = 0.0  # sub-pixel x phase of the render
    at: tuple[int, int] = (0, 0)  # top-left of the render's ink crop, in the measured ink box's coordinates
    residual: float = -1.0  # mean colour error of the pixel model (finalists; lower is better), -1 = not run


# ----------------------------------------------------------------------------- measurement

def coverage(crop: np.ndarray, glyph: np.ndarray, fill: np.ndarray, line_h: float,
             backdrop: Optional[np.ndarray] = None, with_weight: bool = False):
    """Soft coverage (float32 0..1) of the text in `crop` (RGB). `glyph`: binary mask of the fill-coloured
    letters. `backdrop`: a known colour right behind the letters (an outline / box colour), else the background
    is inpainted from around the letters. With `with_weight`, also how readable each pixel is (0..1): where the
    background is close to the fill colour (white text on a bright sky) a pixel says little either way, and the
    comparison should not count it."""
    import cv2

    r = max(2, int(round(0.12 * line_h)))
    if backdrop is not None:
        # an outline / box hugs the letters: their antialiased edge lies within a couple of pixels of the mask,
        # and further out is the outline or whatever is behind it (not the text)
        r = 2
    zone = cv2.dilate(glyph.astype(np.uint8), np.ones((2 * r + 1, 2 * r + 1), np.uint8))
    img = crop.astype(np.float32)
    if backdrop is not None:
        bg = np.broadcast_to(backdrop.astype(np.float32), img.shape)
    else:
        bg = cv2.inpaint(crop.astype(np.uint8), zone, max(3, r), cv2.INPAINT_TELEA).astype(np.float32)
    d = fill.astype(np.float32)[None, None, :] - bg
    den = (d * d).sum(axis=2)
    a = ((img - bg) * d).sum(axis=2) / np.maximum(den, 1.0)
    a = np.clip(a, 0.0, 1.0)
    weak = den < 35.0 ** 2  # background close to the fill colour: coverage unreadable, use the binary mask
    a[weak] = glyph[weak].astype(np.float32)
    a[zone == 0] = 0.0
    if not with_weight:
        return a.astype(np.float32)
    w_in = np.clip(np.sqrt(den) / 70.0, 0.05, 1.0)
    w_out = np.clip(np.linalg.norm(img - fill.astype(np.float32)[None, None, :], axis=2) / 70.0, 0.05, 1.0)
    w = np.where(zone > 0, w_in, w_out).astype(np.float32)
    return a.astype(np.float32), w


def attach_marks(raw: np.ndarray, main: np.ndarray, line_h: float) -> np.ndarray:
    """`main` (the letters' mask after speck removal) plus the small marks of `raw` (unfiltered fill-colour mask)
    right next to the letters: i/j dots, apostrophes, periods, commas, accents. Dropping them shifts the ink box
    and so the measured size."""
    import cv2

    if not main.any():
        return main
    ys, xs = np.nonzero(main)
    g = int(round(0.45 * line_h))
    x0, x1 = max(0, xs.min() - g), min(main.shape[1], xs.max() + 1 + g)
    y0, y1 = max(0, ys.min() - g), min(main.shape[0], ys.max() + 1 + g)
    n, lab, stats, _c = cv2.connectedComponentsWithStats(raw.astype(np.uint8), connectivity=8)
    near = cv2.dilate(main.astype(np.uint8), np.ones((2 * g + 1, 2 * g + 1), np.uint8)) > 0
    out = main.copy()
    for i in range(1, n):
        x, y, w, h, a = stats[i]
        if a < 2 or h > 0.6 * line_h or w > 0.6 * line_h:
            continue
        if x >= x0 and x + w <= x1 and y >= y0 and y + h <= y1:
            comp = lab == i
            if (comp & near).any():
                out |= comp
    return out


def ink_crop(cov: np.ndarray, thr: float = 0.35) -> tuple[np.ndarray, tuple[int, int, int, int]]:
    ys, xs = np.nonzero(cov > thr)
    if len(xs) == 0:
        return cov[:0, :0], (0, 0, 0, 0)
    x0, y0, x1, y1 = xs.min(), ys.min(), xs.max() + 1, ys.max() + 1
    return cov[y0:y1, x0:x1], (int(x0), int(y0), int(x1), int(y1))


def soft_iou(a: np.ndarray, b: np.ndarray, w: Optional[np.ndarray] = None) -> float:
    if w is None:
        mx = np.maximum(a, b).sum()
        return float(np.minimum(a, b).sum() / mx) if mx > 0 else 0.0
    mx = (w * np.maximum(a, b)).sum()
    return float((w * np.minimum(a, b)).sum() / mx) if mx > 0 else 0.0


# ----------------------------------------------------------------------------- coarse pass

def _norm_obs(cov: np.ndarray, wgt: Optional[np.ndarray] = None):
    import cv2

    h, w = cov.shape
    if h < 4 or w < 2:
        return None, None
    wn = max(2, int(round(w * HN / h)))
    c = cv2.resize(cov, (wn, HN), interpolation=cv2.INTER_AREA)
    return c, (cv2.resize(wgt, (wn, HN), interpolation=cv2.INTER_AREA) if wgt is not None else None)


def _coarse_one(idx: fontindex.GlyphIndex, fi: int, text: str, obs_n: np.ndarray,
                w_n: Optional[np.ndarray] = None) -> tuple[float, float]:
    """(score, tracking in em) of face fi drawing `text` into the normalised measurement. The spacing that makes
    the word as wide as measured is solved from the glyph metrics first, so the word is drawn once."""
    import cv2

    geo = idx.geometry(fi, text)
    if geo is None:
        return 0.0, 0.0
    h0, w0 = geo[3] - geo[1], geo[2] - geo[0]
    if h0 <= 0 or w0 <= 0:
        return 0.0, 0.0
    scale = HN / h0
    wn = obs_n.shape[1]
    gaps = len(text) - 1
    trk = 0.0
    if gaps > 0:
        trk = float(np.clip((wn / scale - w0) / gaps, -MAX_TRACK_EM * fontindex.EM, MAX_TRACK_EM * fontindex.EM))
        if abs(trk) <= 0.3:
            trk = 0.0
    img, _o, _a = idx.compose(fi, text, trk)
    if img is None:
        return 0.0, 0.0
    h0, w0 = img.shape
    scale = HN / h0
    distort = abs(math.log(max(1e-3, w0 * scale / wn)))
    r = cv2.resize(img, (wn, HN), interpolation=cv2.INTER_AREA)
    score = soft_iou(r, obs_n, w_n) * math.exp(-2.5 * distort)
    t_em = trk / fontindex.EM
    score *= math.exp(-4.0 * max(0.0, abs(t_em) - 0.08))
    return score, t_em


def coarse_rank(idx: fontindex.GlyphIndex, lines: Sequence[tuple],
                allowed: Optional[np.ndarray] = None) -> list[tuple[float, int]]:
    """lines: (text, coverage cropped to ink[, readability weights]). Returns [(score, face index)] best first."""
    obs = []
    for ln in lines:
        t, c = ln[0], ln[1]
        o, ow = _norm_obs(c, ln[2] if len(ln) > 2 else None)
        if o is not None and t.strip():
            obs.append((t, o, ow))
    if not obs:
        return []
    wts = np.array([o.shape[1] for _t, o, _w in obs], float)
    wts /= wts.sum()
    out = []
    for fi in range(len(idx.faces)):
        if allowed is not None and not allowed[fi]:
            continue
        s = 0.0
        for (t, o, ow), w in zip(obs, wts):
            if not idx.covers(fi, t):
                s = -1.0
                break
            s += w * _coarse_one(idx, fi, t, o, ow)[0]
        if s > 0:
            out.append((s, fi))
    out.sort(reverse=True)
    return out


# ----------------------------------------------------------------------------- exact renders

@lru_cache(maxsize=512)
def _pil_font(path: str, size: float):
    from PIL import ImageFont

    return ImageFont.truetype(path, size, layout_engine=ImageFont.Layout.BASIC)


@lru_cache(maxsize=8192)
def _advances(path: str, text: str, size: float) -> tuple[float, ...]:
    """Pen advance after each character, kerning with the next one included."""
    f = _pil_font(path, size)
    out = []
    for i, c in enumerate(text):
        a = f.getlength(c)
        if i + 1 < len(text):
            n = text[i + 1]
            a += f.getlength(c + n) - f.getlength(c) - f.getlength(n)
        out.append(a)
    return tuple(out)


def render(path: str, text: str, size: float, tracking_px: float = 0.0, dx: float = 0.0, dy: float = 0.0):
    """Antialiased coverage of `text` (one line) at `size` px/em with letter spacing, supersampled.
    Returns (image float32 0..1, (x, y) of the pen start on the baseline in that image, advance width)."""
    import cv2
    from PIL import Image, ImageDraw

    f = _pil_font(path, round(size * SS, 2))
    adv = _advances(path, text, round(size * SS, 2))
    asc, desc = f.getmetrics()
    total = sum(adv) + tracking_px * SS * max(0, len(text) - 1)
    pad = int(SS * size)
    W = int(math.ceil((abs(total) + 2 * pad) / SS)) * SS
    H = int(math.ceil((asc + desc + 2 * pad) / SS)) * SS
    img = Image.new("L", (W, H), 0)
    d = ImageDraw.Draw(img)
    ox, oy = pad + dx * SS, pad + asc + dy * SS
    x = ox
    for c, a in zip(text, adv):
        if not c.isspace():
            d.text((x, oy), c, font=f, fill=255, anchor="ls")
        x += a + tracking_px * SS
    a = np.asarray(img, np.float32) / 255.0
    small = cv2.resize(a, (W // SS, H // SS), interpolation=cv2.INTER_AREA)
    return small, (ox / SS, oy / SS), total / SS


def _blur(a: np.ndarray, sigma: float) -> np.ndarray:
    import cv2

    return cv2.GaussianBlur(a, (0, 0), sigma) if sigma > 0.05 else a


def _place(src: np.ndarray, shape: tuple[int, int], dx: int, dy: int) -> np.ndarray:
    """src pasted into a zero canvas of `shape` with its top-left at (dx, dy) (clipped)."""
    out = np.zeros(shape, np.float32)
    H, W = shape
    h, w = src.shape
    x0, y0 = max(0, dx), max(0, dy)
    x1, y1 = min(W, dx + w), min(H, dy + h)
    if x1 > x0 and y1 > y0:
        out[y0:y1, x0:x1] = src[y0 - dy:y1 - dy, x0 - dx:x1 - dx]
    return out


def _fit_size(face: fontlib.FontFace, text: str, h_obs: int, w_obs: int, size: float, trk: float):
    """Size from the ink height, spacing from the ink width (a few fixed-point rounds)."""
    gaps = max(0, len(text) - 1)
    for _ in range(3):
        img, _pen, _adv = render(face.path, text, size, trk)
        ink, _b = ink_crop(img)
        if ink.size == 0:
            return None
        size *= h_obs / ink.shape[0]
        if gaps:
            img2, _p, _a = render(face.path, text, size, trk)
            ink2, _b2 = ink_crop(img2)
            if ink2.size == 0:
                return None
            trk += (w_obs - ink2.shape[1]) / gaps
            trk = float(np.clip(trk, -MAX_TRACK_EM * size, MAX_TRACK_EM * size))
    return size, trk


def _score_at(face: fontlib.FontFace, text: str, obs: np.ndarray, size: float, trk: float, phases, blurs,
              wts: Optional[np.ndarray] = None):
    best = (0.0, 0.0, 0.0, (0, 0))
    cy_o, cx_o = _com(obs)
    for q in phases:  # sub-pixel horizontal phase
        img, _pen, _adv = render(face.path, text, size, trk, dx=q)
        ink, _box = ink_crop(img, 0.02)
        if ink.size == 0:
            continue
        cy_r, cx_r = _com(ink)  # align by the centre of mass, then search one pixel around it
        dx, dy = int(round(cx_o - cx_r)), int(round(cy_o - cy_r))
        for ddx in (-1, 0, 1):
            for ddy in (-1, 0, 1):
                placed = _place(ink, obs.shape, dx + ddx, dy + ddy)
                for sg in blurs:
                    sc = soft_iou(_blur(placed, sg), obs, wts)
                    if sc > best[0]:
                        best = (sc, sg, q, (dx + ddx, dy + ddy))
    return best


def fine_fit(face: fontlib.FontFace, text: str, cov: np.ndarray, size0: float, trk0: float,
             precise: bool = False, wgt: Optional[np.ndarray] = None) -> FontFit:
    """Exact render of `text` in `face`, size / spacing / sub-pixel offset / blur fitted to the measured coverage
    (`cov` cropped to its ink box). `precise` adds a grid search over size and spacing (for the finalists)."""
    h_obs, w_obs = cov.shape
    st = _fit_size(face, text, h_obs, w_obs, size0, trk0)
    if st is None:
        return FontFit(face, 0.0, size0, trk0, text)
    size, trk = st
    m = 2
    obs = _place(cov, (h_obs + 2 * m, w_obs + 2 * m), m, m)
    wts = None
    if wgt is not None:
        wts = np.ones_like(obs)
        wts[m:m + h_obs, m:m + w_obs] = wgt
    if not precise:
        sc, sg, q, at = _score_at(face, text, obs, size, trk, (0.0, 0.5), (0.0, 0.6), wts)
        best = (sc, size, trk, sg, q, at)
    else:
        best = (0.0, size, trk, 0.0, 0.0, (0, 0))
        gaps = max(0, len(text) - 1)
        for ks in (0.98, 0.99, 1.0, 1.01, 1.02):
            s = size * ks
            # keep the overall width: spacing compensates the size change, then +- a fraction of a pixel
            t_c = trk - (ks - 1) * w_obs / max(gaps, 1) if gaps else trk
            for dt in ((-0.4, 0.0, 0.4) if gaps else (0.0,)):
                sc, sg, q, at = _score_at(face, text, obs, s, t_c + dt, (0.0, 0.25, 0.5, 0.75),
                                          (0.0, 0.4, 0.7, 1.0), wts)
                if sc > best[0]:
                    best = (sc, s, t_c + dt, sg, q, at)
    sc, s, t, sg, q, at = best
    t_em = t / max(s, 1e-6)
    sc *= math.exp(-3.0 * max(0.0, abs(t_em) - 0.08))
    return FontFit(face, sc, s, t, text, sg, q, (at[0] - m, at[1] - m))


def residual(fit: FontFit, crop: np.ndarray, fill: np.ndarray, box_xy: tuple[int, int],
             region: Optional[np.ndarray] = None) -> tuple[float, np.ndarray]:
    """How well this fit explains the actual pixels: the render (fill colour, the fit's coverage) composited over
    a background inpainted from just outside *its own* letters, compared with the crop. Independent of any
    measured mask, so a messy mask (text over a bright sky) does not bias it. Returns (mean colour error over
    `region`, the zone this fit touches)."""
    import cv2

    img, _pen, _adv = render(fit.face.path, fit.text, fit.size, fit.tracking_px, dx=fit.phase)
    ink, _b = ink_crop(img, 0.02)
    ink = _blur(ink, fit.blur)
    H, W = crop.shape[:2]
    r = _place(ink, (H, W), box_xy[0] + fit.at[0], box_xy[1] + fit.at[1])
    zone = cv2.dilate((r > 0.02).astype(np.uint8), np.ones((5, 5), np.uint8))
    bg = cv2.inpaint(crop.astype(np.uint8), zone, 3, cv2.INPAINT_TELEA).astype(np.float32)
    pred = r[..., None] * fill.astype(np.float32)[None, None, :] + (1 - r[..., None]) * bg
    err = np.linalg.norm(crop.astype(np.float32) - pred, axis=2)
    reg = region if region is not None else zone > 0
    return float(err[reg].mean()) if reg.any() else 1e9, zone > 0


def _com(a: np.ndarray) -> tuple[float, float]:
    tot = a.sum()
    if tot <= 0:
        return a.shape[0] / 2, a.shape[1] / 2
    ys, xs = np.indices(a.shape)
    return float((ys * a).sum() / tot), float((xs * a).sum() / tot)


# ----------------------------------------------------------------------------- top level

# faces that draw blocks, bars, scribbles or icons instead of letters: they "fit" any smudge
NOT_LETTERS = re.compile(r"^(redacted|flow (block|circular|rounded)|libre barcode|adobe blank|wavefont|linefont|"
                         r"yarndings|rubik (wet paint|glitch|maze|beastly|iso|distressed|burned|dirt|storm|vinyl|marker hatch|puddles|microbe|spray paint|doodle.*|broken fax|lines|scribble|maps|80s fade|gemstones|pixels)|.*(underline|guides)|noto (color )?emoji|noto music|.*(icons?|symbols?|emoji|dingbats))|"
                         r"^(webdings|wingdings|marlett|segoe mdl2|segoe fluent|holomdl2|mt extra|bookshelf symbol|microsoft himalaya|microsoft yi baiti|mongolian baiti|p?mingliu|n?simsun)", re.I)


def _allowed(idx: fontindex.GlyphIndex, faces) -> Optional[np.ndarray]:
    """Mask of the faces to try: `faces` (default: all) without those that do not draw letters."""
    ok = _letters_mask(tuple(f.family for f in idx.faces))
    if faces is None:
        return ok
    paths = {f.path for f in faces}
    return ok & np.array([f.path in paths for f in idx.faces])


@lru_cache(maxsize=2)
def _letters_mask(families: tuple[str, ...]) -> np.ndarray:
    return np.array([not NOT_LETTERS.search(f) for f in families])


def _block_score(fit: FontFit, lines: Sequence[tuple], i_long: int) -> float:
    """Width-weighted score of a multi-line block: the other lines drawn in fit's face at its size / spacing."""
    cov_long = lines[i_long][1]
    tot, wsum = fit.score * cov_long.shape[1], cov_long.shape[1]
    for j, (spells, cov, wj) in enumerate(lines):
        if j == i_long:
            continue
        sub = max((fine_fit(fit.face, s_, cov, fit.size, fit.tracking_px, wgt=wj) for s_ in dict.fromkeys(spells)),
                  key=lambda f: f.score)
        tot += sub.score * cov.shape[1]
        wsum += cov.shape[1]
    return tot / wsum


NEURAL_K = 12  # faces the trained recognizer adds to a text's shortlist
NEURAL_GROUP_K = 16  # ... and to a caption track's


def _neural(cov: np.ndarray, allowed: Optional[np.ndarray], k: int = NEURAL_K) -> list[tuple[float, int]]:
    """Top faces from the trained font recognizer (reelforge.fontnet), [] when it isn't trained / fails."""
    try:
        from .. import fontnet

        return fontnet.propose(cov, k=k, allowed=allowed)
    except Exception as exc:  # the recognizer is an optional accelerator; the exact fit stands without it
        log.debug("fontnet: %s", exc)
        return []


def match(lines: Sequence[tuple], faces=None, top: int = 6,
          context: Optional[tuple[np.ndarray, np.ndarray, tuple[int, int]]] = None) -> list[FontFit]:
    """lines: (candidate spellings, coverage cropped to ink[, readability weights]) per text line, top to bottom.
    Every line must use the same face. Returns the best fits (exact, best first); fit.text holds the chosen
    spelling of the longest line. `context` = (crop RGB, fill colour, (x, y) of the longest line's ink box in the
    crop) enables the final pixel-model check of the finalists (`residual`)."""
    idx = fontindex.ensure_index()
    allowed = _allowed(idx, faces)
    if not lines:
        return []
    lines = [(ln[0], ln[1], ln[2] if len(ln) > 2 else None) for ln in lines]
    i_long = int(np.argmax([c.shape[1] for _t, c, _w in lines]))
    w_long = lines[i_long][2]
    # 1. coarse over every face with the OCR reading (+ its case variants); transcript spellings differ by a
    #    letter or two and are tried on the shortlist only
    best_spell: dict[int, tuple[float, str]] = {}
    spells_all = list(dict.fromkeys(lines[i_long][0]))
    for spell in spells_all[:3]:
        for sc, fi in coarse_rank(idx, [(spell, lines[i_long][1], w_long)], allowed)[:COARSE_TOP * 3]:
            if fi not in best_spell or sc > best_spell[fi][0]:
                best_spell[fi] = (sc, spell)
    ranked = sorted(((sc, fi, sp) for fi, (sc, sp) in best_spell.items()), reverse=True)
    if not ranked:
        return []
    short = ranked[:COARSE_TOP]
    fams = list(dict.fromkeys(idx.faces[fi].family for _s, fi, _sp in short))[:FAMILY_EXPAND]
    spell_of = {fi: sp for _s, fi, sp in short}
    cand = {fi for _s, fi, _sp in short}
    for fi, f in enumerate(idx.faces):
        if f.family in fams and (allowed is None or allowed[fi]):
            cand.add(fi)
            spell_of.setdefault(fi, short[0][2])
    for _p, fi in _neural(lines[i_long][1], allowed):  # the trained recognizer only adds candidates
        if fi not in cand and idx.covers(fi, short[0][2]):
            cand.add(fi)
            spell_of[fi] = short[0][2]
    # 2. fine: exact renders
    cov_long = lines[i_long][1]
    fits: list[FontFit] = []
    extra_spells = spells_all[3:]

    def fit_face(fi: int, spells: Sequence[str]) -> Optional[FontFit]:
        face, fit = idx.faces[fi], None
        for spell in spells:
            img, _o, _a = idx.compose(fi, spell)
            if img is None:
                continue
            size0 = fontindex.EM * cov_long.shape[0] / img.shape[0]
            gaps = max(1, len(spell) - 1)
            trk0 = (cov_long.shape[1] - img.shape[1] * size0 / fontindex.EM) / gaps if len(spell) > 1 else 0.0
            f1 = fine_fit(face, spell, cov_long, size0, trk0, wgt=w_long)
            if fit is None or f1.score > fit.score:
                fit = f1
        if fit is not None and len(lines) > 1:
            fit.score = _block_score(fit, lines, i_long)
        return fit

    first = [(f, fi) for fi in cand if (f := fit_face(fi, [spell_of[fi]])) is not None]
    first.sort(key=lambda q: -q[0].score)
    # the other spellings only on the faces that draw the first one best
    for n, (fit, fi) in enumerate(first):
        if n < EXTRA_SPELL_FACES and extra_spells:
            alt = fit_face(fi, [sp for sp in extra_spells if idx.covers(fi, sp)])
            if alt is not None and alt.score > fit.score:
                fit = alt
        fits.append(fit)
    # 3. finalists: precise grid fit (size, spacing, sub-pixel phase, blur) on the longest line
    fits.sort(key=lambda f: -f.score)
    if len(lines) > 1:  # every line drawn at the finalist's size / spacing
        fin = []
        for f in fits[:FINALISTS]:
            p_ = fine_fit(f.face, f.text, cov_long, f.size, f.tracking_px, precise=True, wgt=w_long)
            p_.score = _block_score(p_, lines, i_long)
            fin.append(p_ if p_.score >= f.score else f)
        fin.sort(key=lambda f: -f.score)
        fits = fin + fits[FINALISTS:]
    if len(lines) == 1:
        fin = [fine_fit(f.face, f.text, cov_long, f.size, f.tracking_px, precise=True, wgt=w_long)
               for f in fits[:FINALISTS]]
        fin.sort(key=lambda f: -f.score)
        if context is not None and fin:
            crop, fill, xy = context
            zones = [residual(f, crop, fill, xy)[1] for f in fin]
            region = np.logical_or.reduce(zones)  # one common region: errors are comparable between fits
            for f in fin:
                f.residual = residual(f, crop, fill, xy, region)[0]
            # the pixel model decides among fits whose coverage scores are close to the best
            top_sc = fin[0].score
            close = [f for f in fin if f.score >= top_sc - 0.08]
            rest = [f for f in fin if f.score < top_sc - 0.08]
            close.sort(key=lambda f: f.residual)
            return (close + rest + fits[FINALISTS:])[:top]
        fits = fin + fits[FINALISTS:]
    # 4. popularity breaks near-ties (look-alike faces)
    fits.sort(key=lambda f: -(f.score - 0.004 * math.log10(10 + f.face.rank)))
    return fits[:top]


def spelling_candidates(ocr_text: str, speech: Sequence[str] = ()) -> list[str]:
    """Spellings to try for one line, most likely first: the OCR reading, transcript word runs that look like it
    (speech-synced captions: OCR misreads a letter or drops a space - "forthe" is "for the"), then case variants.
    The coarse font screen tries only the first few, so the order matters."""
    words = [w.strip() for w in speech if w.strip()]
    key = "".join(c for c in ocr_text.lower() if c.isalnum() or c == "'")
    runs: dict[str, float] = {}
    for i in range(len(words)):
        for j in range(i + 1, min(len(words), i + 6) + 1):
            clean = "".join(c for c in " ".join(words[i:j]) if c.isalnum() or c in " '?!.,-&")
            k2 = "".join(c for c in clean.lower() if c.isalnum() or c == "'")
            if not k2 or clean.lower() == ocr_text.lower():
                continue
            r = difflib.SequenceMatcher(None, key, k2).ratio()
            if r >= 0.6:
                runs[clean] = max(runs.get(clean, 0.0), r)
    ranked = sorted(runs, key=lambda t: (-runs[t], abs(len(t) - len(ocr_text))))
    out = [ocr_text]
    # same letters, only spaces / case differ: the transcript fixes the OCR's spacing
    for t in ranked:
        if runs[t] == 1.0 and t not in out:
            out.append(t if any(c.isupper() for c in ocr_text) else t.lower())
    # the closest transcript run, cased and punctuated like the OCR reading (OCR misreads a letter: Lero = Zero)
    if ranked and runs[ranked[0]] >= 0.7:
        t = ranked[0]
        if not any(c in ".,!?;:" for c in ocr_text[-1:]):
            t = t.rstrip(" .,!?;:")
        t = t.upper() if ocr_text.isupper() else (t[:1].upper() + t[1:].lower()) if ocr_text[:1].isupper()             else t.lower()
        if t and t not in out:
            out.append(t)
    if any(c.islower() for c in ocr_text) and ocr_text.upper() not in out:
        out.append(ocr_text.upper())
    if any(c.isupper() for c in ocr_text) and ocr_text.lower() not in out:
        out.append(ocr_text.lower())
    for t in ranked:
        bare = t.strip(" .,!?;:")  # speech punctuation is often not on screen
        for v in (t, t.lower(), t.upper(), t[:1].upper() + t[1:], bare, bare.lower(), bare[:1].upper() + bare[1:]):
            if v and v not in out:
                out.append(v)
    return out


# ----------------------------------------------------------------------------- caption tracks

def coarse_vector(idx: fontindex.GlyphIndex, lines: Sequence[tuple], allowed: Optional[np.ndarray] = None,
                  n_spell: int = 3) -> np.ndarray:
    """Coarse score of every face (0 where it cannot draw the text) for one text's longest line, best over its
    first spellings."""
    lines = [(ln[0], ln[1], ln[2] if len(ln) > 2 else None) for ln in lines]
    i_long = int(np.argmax([c.shape[1] for _t, c, _w in lines]))
    spells, cov, wgt = lines[i_long]
    v = np.zeros(len(idx.faces), np.float32)
    for sp in list(dict.fromkeys(spells))[:n_spell]:
        for sc, fi in coarse_rank(idx, [(sp, cov, wgt)], allowed):
            if sc > v[fi]:
                v[fi] = sc
    return v


def best_spelling_fit(face: fontlib.FontFace, lines: Sequence[tuple], precise: bool = False,
                      idx: Optional[fontindex.GlyphIndex] = None, max_spells: int = 6) -> Optional[FontFit]:
    """One face fitted to one text (longest line), trying its first `max_spells` spellings (most likely first)."""
    idx = idx or fontindex.load_index()
    lines = [(ln[0], ln[1], ln[2] if len(ln) > 2 else None) for ln in lines]
    i_long = int(np.argmax([c.shape[1] for _t, c, _w in lines]))
    spells, cov, wgt = lines[i_long]
    fi = next((i for i, f in enumerate(idx.faces) if f.path == face.path), None)
    best = None
    for sp in list(dict.fromkeys(spells))[:max_spells]:
        if fi is not None and not idx.covers(fi, sp):
            continue
        if fi is not None:
            img, _o, _a = idx.compose(fi, sp)
            if img is None:
                continue
            size0 = fontindex.EM * cov.shape[0] / img.shape[0]
            trk0 = (cov.shape[1] - img.shape[1] * size0 / fontindex.EM) / max(1, len(sp) - 1) if len(sp) > 1 else 0.0
        else:
            size0, trk0 = cov.shape[0] * 1.4, 0.0
        f = fine_fit(face, sp, cov, size0, trk0, precise=precise, wgt=wgt)
        if best is None or f.score > best.score:
            best = f
    return best


def match_group(members: Sequence[Sequence[tuple]], weights: Sequence[float], faces=None,
                shortlist: int = 24, families: int = 6, voters: int = 12) -> list[tuple[fontlib.FontFace, float]]:
    """One face for a caption track (texts that share colour / size / outline): every member's coarse scores
    are pooled, the shortlist is fitted exactly on the most informative members, and faces are ranked by their
    mean exact fit. Returns [(face, mean score)] best first."""
    idx = fontindex.ensure_index()
    allowed = _allowed(idx, faces)
    vecs, ws, quality = [], [], []
    for lines, w in zip(members, weights):
        v = coarse_vector(idx, lines, allowed)
        quality.append(float(v.max()))
        if v.max() >= 0.35:  # a text no face draws at all (mis-measured / not text) does not vote
            vecs.append(v / v.max())
            ws.append(w)
    if not vecs:
        return []
    S = np.average(np.stack(vecs), axis=0, weights=np.asarray(ws, float))
    order = np.argsort(-S)
    cand = list(order[:shortlist])
    fams = list(dict.fromkeys(idx.faces[i].family for i in order[:shortlist]))[:families]
    for i, f in enumerate(idx.faces):
        if f.family in fams and i not in cand and (allowed is None or allowed[i]) and S[i] > 0:
            cand.append(i)
    # cleanly measured members (some face draws them well) carry the shape information, wider ones more of it;
    # a word merged with the background or in another font would drag every face down alike
    nn: dict[int, float] = {}
    for lines, w in zip(members, weights):
        if not lines:
            continue
        long_cov = max((ln[1] for ln in lines), key=lambda c: c.shape[1])
        for pr, i in _neural(long_cov, allowed, k=NEURAL_GROUP_K):
            nn[i] = nn.get(i, 0.0) + pr * float(w)
    for i, _v in sorted(nn.items(), key=lambda kv: -kv[1])[:NEURAL_GROUP_K]:
        if i not in cand:
            cand.append(i)
    clean = [i for i in range(len(members)) if quality[i] >= 0.6] or list(range(len(members)))
    voters_idx = sorted(clean, key=lambda i: -quality[i] * math.sqrt(max(1.0, float(weights[i]))))[:voters]
    ranked = []
    for fi in cand:
        face = idx.faces[fi]
        sc = []
        for mi in voters_idx:
            f = best_spelling_fit(face, members[mi], idx=idx, max_spells=3)
            sc.append(f.score if f else 0.0)
        ranked.append((face, float(np.mean(sc))))
    ranked.sort(key=lambda t: -(t[1] - 0.004 * math.log10(10 + t[0].rank)))
    return ranked
