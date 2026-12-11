"""Which typeface a reel sets its captions in, quickly: the trained recognizer, asked to choose among fonts that reels
actually use. The full fit (analyzers/textstyle) is far more exact but takes minutes; this takes seconds."""
from __future__ import annotations

import logging
from functools import lru_cache
from pathlib import Path

import numpy as np

log = logging.getLogger(__name__)
# fonts reels are made with, as files in models/fonts/google: name -> (weight for the key words, for the rest)
REEL_FONTS = {
    "Anton": ("Anton-400", "Anton-400"), "Bebas Neue": ("BebasNeue-400", "BebasNeue-400"), "Montserrat": ("Montserrat-800", "Montserrat-700"),
    "Inter Tight": ("InterTight-800", "InterTight-700"), "Poppins": ("Poppins-800", "Poppins-700"), "Oswald": ("Oswald-600", "Oswald-600"),
    "Playfair Display": ("PlayfairDisplay-900", "PlayfairDisplay-700"), "DM Serif Display": ("DMSerifDisplay-400", "DMSerifDisplay-400"),
    "Archivo Black": ("ArchivoBlack-400", "ArchivoBlack-400"), "League Spartan": ("LeagueSpartan-800", "LeagueSpartan-800"),
    "Cormorant Garamond": ("CormorantGaramond-600", "CormorantGaramond-600"), "Instrument Serif": ("InstrumentSerif-400", "InstrumentSerif-400"),
    "Syne": ("Syne-800", "Syne-800"), "Space Grotesk": ("SpaceGrotesk-700", "SpaceGrotesk-700"), "Bodoni Moda": ("BodoniModa-700", "BodoniModa-700"),
    "Fraunces": ("Fraunces-700", "Fraunces-700"), "Unbounded": ("Unbounded-800", "Unbounded-800"), "Outfit": ("Outfit-700", "Outfit-700"),
    "Manrope": ("Manrope-800", "Manrope-800"), "DM Sans": ("DMSans-700", "DMSans-700"), "Bricolage Grotesque": ("BricolageGrotesque-800", "BricolageGrotesque-800"),
    "Caveat": ("Caveat-700", "Caveat-700"), "Permanent Marker": ("PermanentMarker-400", "PermanentMarker-400"), "Pacifico": ("Pacifico-400", "Pacifico-400"),
    "Great Vibes": ("GreatVibes-400", "GreatVibes-400"), "Satisfy": ("Satisfy-400", "Satisfy-400"), "Teko": ("Teko-600", "Teko-600"),
    "Barlow Condensed": ("BarlowCondensed-800", "BarlowCondensed-800"), "Raleway": ("Raleway-800", "Raleway-800"),
    "Libre Baskerville": ("LibreBaskerville-700", "LibreBaskerville-700"), "Italiana": ("Italiana-400", "Italiana-400"),
}
KIND = {"Playfair Display": "serif", "DM Serif Display": "serif", "Cormorant Garamond": "serif", "Instrument Serif": "serif",
        "Bodoni Moda": "serif", "Fraunces": "serif", "Libre Baskerville": "serif", "Italiana": "serif",
        "Caveat": "script", "Permanent Marker": "script", "Pacifico": "script", "Great Vibes": "script", "Satisfy": "script",
        "Anton": "tall", "Bebas Neue": "tall", "Oswald": "tall", "Teko": "tall", "Barlow Condensed": "tall"}
SURE = 1.2  # how sure the recognizer must be (0..1 for each caption), summed over the captions it read


@lru_cache(maxsize=1)
def _allowed():
    from .. import fontindex

    idx = fontindex.ensure_index()
    fams = {f.lower() for f in REEL_FONTS}
    return idx, np.array([f.family.lower() in fams for f in idx.faces])


def kinds_of(cov: np.ndarray) -> tuple[dict[str, float], str | None]:
    """How much a line of letters (coverage cropped to its ink) looks like each kind (sans, serif, script, tall), 0..1, and the
    reel font it is most like. ({}, None) when it cannot tell."""
    from .. import fontnet

    try:
        idx, allowed = _allowed()
    except Exception:
        return {}, None
    if cov.size == 0 or cov.shape[0] < 8 or not allowed.any():
        return {}, None
    got = fontnet.propose(cov, k=int(allowed.sum()), allowed=allowed)
    tot = sum(p for p, _ in got) or 1.0
    kinds: dict[str, float] = {}
    best = None
    for p, i in got[:5]:
        fam = next((k for k in REEL_FONTS if k.lower() == idx.faces[i].family.lower()), None)
        if fam:
            best = best or fam
            kinds[KIND.get(fam, "sans")] = kinds.get(KIND.get(fam, "sans"), 0.0) + p / tot
    return kinds, best


def guess(video: Path, probe, events) -> dict | None:
    """{family, key, body, sure} for the reel's captions, or None when it cannot tell. events: OCR TextEvents."""
    from .. import fontnet
    from ..analyzers import fontmatch, textstyle
    from ..frames import grab_frames

    caps = sorted((e for e in events if e.kind == "caption" and len(e.text.strip()) >= 3 and e.bbox.h * probe.height >= 18),
                  key=lambda e: -(e.bbox.h * e.bbox.w * min(1.5, e.end - e.start)))[:5]
    if not caps:
        return None
    try:
        idx, allowed = _allowed()
    except Exception as exc:
        log.warning("no font index: %s", exc)
        return None
    if not allowed.any():
        return None
    W, H, fps = probe.width, probe.height, probe.fps
    frames = grab_frames(video, W, H, [int((e.start + e.end) / 2 * fps) for e in caps])
    votes: dict[str, float] = {}
    for e in caps:
        f = frames.get(int((e.start + e.end) / 2 * fps))
        if f is None:
            continue
        pad = .2 * e.bbox.h
        x0, y0 = int(max(0, e.bbox.x - pad) * W), int(max(0, e.bbox.y - pad) * H)
        x1, y1 = int(min(1, e.bbox.x + e.bbox.w + pad) * W), int(min(1, e.bbox.y + e.bbox.h + pad) * H)
        crop = f[y0:y1, x0:x1]
        line_h = e.bbox.h * H / max(1, e.lines)
        mask = textstyle.glyph_mask(crop, textstyle.hex_to_rgb(e.color), line_h)
        cov, _ = fontmatch.ink_crop(mask.astype(np.float32))
        if cov.size == 0 or cov.shape[0] < 8:
            continue
        got = fontnet.propose(cov, k=int(allowed.sum()), allowed=allowed)
        tot = sum(p for p, _ in got) or 1.0
        for p, i in got[:3]:  # how sure, among the fonts reels use
            p /= tot
            fam = idx.faces[i].family
            fam = next((k for k in REEL_FONTS if k.lower() == fam.lower()), None)
            if fam:
                votes[fam] = votes.get(fam, 0.0) + p
    if not votes:
        return None
    log.info("caption font: %s", sorted(votes.items(), key=lambda q: -q[1])[:3])
    kinds: dict[str, float] = {}  # the kind of letter is surer than the exact font
    for fam, p in votes.items():
        kinds[KIND.get(fam, "sans")] = kinds.get(KIND.get(fam, "sans"), 0.0) + p
    kind, p = max(kinds.items(), key=lambda q: q[1])
    if p < SURE * len(caps) / 5 or kind == "sans":  # plain letters: the house font is already one
        return None
    fam = max((f for f in votes if KIND.get(f, "sans") == kind), key=votes.get)
    key, body = REEL_FONTS[fam]
    return {"family": fam, "kind": kind, "key": key, "body": body, "sure": round(p, 3)}
