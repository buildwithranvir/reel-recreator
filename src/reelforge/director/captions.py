"""How the subtitles look and move, learned from the captions of the videos the user likes.

learn.reels() measures those captions: how words arrive, which letters the large ones have, how often one can see through them, how often a line is built
as a group around its strongest word. Here that is turned into the captions of a new video: which movement, which material and which arrangement every
line gets. The words themselves stay exactly as they are spoken.
"""
from __future__ import annotations

import random
import re
from dataclasses import dataclass, field
from functools import lru_cache

import cv2
import numpy as np

# measured in 13 reels, 322 lines; used until the user's own ones have been measured
MEASURED = {"come": {"cut": 0.64, "pop": 0.23, "slide": 0.06, "type": 0.04, "fade": 0.03}, "letters": {"serif": 0.40, "sans": 0.34, "tall": 0.08}, "through": 0.30, "group": 0.26}
FONTS = {"serif": ["DMSerifDisplay-400"], "sans": ["InterTight-800"], "tall": ["Anton-400"]}  # upright ones only
# The letters follow what a word says, as in the reels of the Reel Recreator. From its font collection, upright ones only (the user wants nothing slanted or handwritten).
# One of each row is taken for a whole video, so that a video has a hand of its own and does not jump about.
CAST = {"win": ["PlayfairDisplay-900", "AbrilFatface-400", "Fraunces-700"], "money": ["Unbounded-800", "Rubik-900", "LeagueSpartan-800"], "warning": ["Anton-400", "BebasNeue-400", "Oswald-600"],
        "calm": ["Gloock-400", "DMSerifDisplay-400", "YoungSerif-400"], "tech": ["SpaceGrotesk-700", "Syne-800", "BricolageGrotesque-800"], "plain": ["DMSerifDisplay-400", "InterTight-800", "Fraunces-700"]}
FEELS = ["win", "money", "warning", "calm", "tech", "plain"]
# what a strong word is made of, by what it says
LOOKS = {"win": ["chrome", "satin"], "money": ["gold"], "warning": ["ember"], "calm": ["glass", "satin"], "tech": ["neon", "chrome"], "plain": ["satin", "glass", "accent"]}
STEPS = 7  # pictures a word needs to arrive


@lru_cache(maxsize=64)
def _letters(font: str) -> frozenset[int]:
    from fontTools.ttLib import TTFont

    from ..modelstore import models_dir
    try:
        with TTFont(str(models_dir() / "fonts" / "google" / f"{font}.ttf"), lazy=True) as f:
            return frozenset(f.getBestCmap() or {})
    except (OSError, KeyError):
        return frozenset()


def spells(font: str, text: str) -> bool:
    """Has it every letter of this text? Many have no ₹ and would show an empty box. Also no when the font is not there."""
    have = _letters(font)
    return bool(have) and all(ord(c) in have for c in text if not c.isspace())


def even(font: str, size: int, text: str, width) -> int:
    """Wide letters a little smaller and narrow ones a little larger, so that all strong words weigh about the same."""
    return round(size * min(1.22, max(0.74, (width(text, FONTS["sans"][0], size, -0.03) / max(1.0, width(text, font, size, -0.03))) ** 0.6)))


@dataclass
class Design:
    """What was learned, and what this video has used so far."""
    learned: dict = field(default_factory=dict)
    accent: tuple[float, float, float] = (0.4, 0.5, 1.0)  # red, green, blue
    seed: int = 0
    feels: dict[str, str] = field(default_factory=dict)  # word: what it says

    def __post_init__(self) -> None:
        self.l = MEASURED | {k: v for k, v in self.learned.items() if k in MEASURED and v}
        self.pick, self.was, self.move, self.groups, self.lines, self.last = random.Random(self.seed), "", "", 0, 0, -9.0
        cast = random.Random(self.seed + 41)
        self.cast = {k: cast.choice(L) for k, L in CAST.items()}

    def _one(self, of: dict[str, float], not_: str = "") -> str:
        L = {k: v for k, v in of.items() if k != not_ and v > 0} or of
        return self.pick.choices(list(L), list(L.values()))[0]

    def begin(self, word_id: str) -> None:
        """A new line. What it looks like hangs on the line itself, not on how many came before it: when a graphic is taken out, the lines after it stay as they are and need not be drawn again."""
        self.pick = random.Random(f"{self.seed}|{word_id}")

    def arrives(self, strong: bool) -> str:
        """The way a line's words come in. A plain cut is the most common one in the reels; for speech it is softened to a short blur, and rarely two alike in a row.
        A line only steps aside for what the one before it wanted by itself, so a change never runs on through all lines after it."""
        c = dict(self.l["come"])
        c["blur"] = c.pop("cut", 0) * 0.45 + c.pop("fade", 0)
        if strong:
            c["blur"] *= 0.3
        wish, before = self._one(c), self.move
        self.move = wish
        return self._one(c, before) if wish == before else wish

    def strong(self, word_id: str, number: bool, text: str = "") -> dict:
        """Letters and material of a word that matters."""
        feel = self.feels.get(word_id, "plain")
        L = list(LOOKS.get(feel, LOOKS["plain"]))
        if feel == "plain" and self.pick.random() < self.l["through"]:
            L = ["glass"]
        look, before = self.pick.choice(L), self.was
        self.was = look
        if look == before:
            look = self.pick.choice([x for x in L if x != before] or [x for x in ("satin", "glass", "accent") if x != before])
        font = self.cast.get(feel, self.cast["plain"])
        return {"look": look, "font": font if spells(font, text) else FONTS["sans"][0]}

    def group(self, a: float, words: int, power: int) -> bool:
        """Is this line built as a group beside the head? As often as in the reels, the strongest lines first, never two close together."""
        self.lines += 1
        if not 3 <= words <= 9 or a - self.last < 5 or self.groups >= max(1, self.lines * self.l["group"]) + (power > 1):
            return False
        self.groups, self.last = self.groups + 1, a
        return True


def profile(lines: list[tuple[str, dict]]) -> dict:
    """The habits of measured caption lines. lines: (its words joined by |, what was measured of it), all reels together, 'big' marks the large ones."""
    if len(lines) < 30:
        return {}
    share = lambda L: {k: round(L.count(k) / len(L), 3) for k in sorted(set(L))} if L else {}
    come = share([{"none": "cut"}.get(v.get("motion") or "none", v.get("motion")) for _, v in lines])
    kinds = share([max(v["kind"], key=v["kind"].get) for _, v in lines if v.get("big") and v.get("kind")])
    return {"come": come, "letters": {k: v for k, v in kinds.items() if k in FONTS}, "through": round(sum(v.get("alpha", 1) < 0.8 for _, v in lines) / len(lines), 3),
            "group": round(sum(k.count("|") > 0 for k, _ in lines) / len(lines), 3)}


# ---- arriving -------------------------------------------------------------------------------------------------------
@lru_cache(maxsize=512)
def _pad(key: tuple, size: int) -> np.ndarray:
    from . import polish
    return np.pad(polish.spell(*key)[0], int(size * 0.62) + 8)


def coming(text: str, font: str, size: int, track: float, how: str, step: int) -> tuple[np.ndarray, int, int]:
    """(mask, left, up) of a word that has been arriving for so many pictures."""
    from . import polish
    key = (text, font, size, track)
    m, up, pad = _pad(key, size), polish.spell(*key)[1], int(size * 0.62) + 8
    x = min(1.0, (step + 1) / STEPS)
    e = 1 - (1 - x) ** 3
    if x < 1:
        h, w = m.shape
        if how == "pop":  # from large to its size, with the last bit of a spring
            s = 1 + 0.42 * (1 - e) - 0.05 * np.sin(np.pi * x) * x
            m = cv2.warpAffine(m, np.float32([[s, 0, w / 2 * (1 - s)], [0, s, h / 2 * (1 - s)]]), (w, h), flags=cv2.INTER_LINEAR) * min(1.0, 0.35 + 1.3 * x)
        elif how == "slide":
            m = cv2.GaussianBlur(np.roll(m, int((1 - e) * size * 0.55), 0), (0, 0), sigmaX=0.01 + (1 - e) * 1.5, sigmaY=0.01 + (1 - e) * size * 0.12) * min(1.0, 0.2 + 1.2 * x)
        elif how == "type":  # letter by letter, with a soft edge
            edge = pad + (w - 2 * pad) * x * 1.12
            m = m * np.clip((edge - np.arange(w, dtype=np.float32)) / (size * 0.28), 0, 1)[None]
        else:
            m = np.roll(cv2.GaussianBlur(m, (0, 0), (1 - e) * size * 0.11 + 0.01), int((1 - e) * size * 0.16), 0) * e
    return m, pad + 4, pad + up


# ---- material -------------------------------------------------------------------------------------------------------
METAL = {"gold": ([1.0, 1.0, 0.95, 1.0], [0.94, 0.80, 0.64, 0.84], [0.70, 0.36, 0.18, 0.46]), "chrome": ([1.0, 0.86, 0.66, 0.94], [1.0, 0.89, 0.70, 0.96], [1.0, 0.95, 0.80, 1.0])}  # red, green, blue
PAINT = {"chrome": {"style": "solid", "fill": (0.9, 0.93, 1.0), "glow": 0.30, "shadow": 0.55}, "gold": {"style": "solid", "fill": (1.0, 0.80, 0.36), "glow": 0.32, "shadow": 0.55},
         "ember": {"style": "solid", "fill": (1.0, 0.36, 0.30), "glow": 0.34, "shadow": 0.45}, "neon": {"style": "solid", "glow": 0.4, "shadow": 0.45}, "accent": {"style": "solid", "glow": 0.28, "shadow": 0.5},
         "glass": {"style": "glass", "glow": 0.34, "shadow": 0.5}, "satin": {"style": "solid", "fill": (0.97, 0.97, 1.0), "glow": 0.34, "shadow": 0.6}, "clear": {"style": "pro", "glow": 0.2, "shadow": 0.6}}


def paint(part: np.ndarray, m: np.ndarray, w: dict, f: int, cv) -> tuple[np.ndarray, np.ndarray]:
    """(colour 0..1, alpha) of a word of a certain material on this piece of the picture."""
    from ..editor import engine
    d = {"t": w["t"], "size": w["size"], "x": 0, "y": 0} | PAINT[w["look"]]
    if w["look"] == "clear":  # the small words of a group: dark on a bright wall, white on everything else. Decided once, so that it never flickers
        if "ink" not in w:
            w["ink"] = float(part.mean()) > 140
        d |= {"style": "solid", "fill": (0.07, 0.08, 0.11), "glow": 0.0, "shadow": 0.0} if w["ink"] else {"style": "solid", "fill": (1.0, 1.0, 1.0), "glow": 0.0, "shadow": 0.7}
    if w["look"] in ("accent", "neon"):
        c = np.array(w["tone"], np.float32)
        d["fill"] = tuple(c + (1 - c) * (0.42 if w["look"] == "accent" else 0.52))
    if w["look"] != "clear":  # it lights up when it lands, and then burns calmly
        d["glow"] = d["glow"] + 0.55 * float(np.exp(-max(0, f - w["a"] - 2) / 4.0))
    col, al = engine.paint(part, m, d, f - w["a"], cv)
    if w["look"] == "clear":
        return col, al
    if w["look"] in METAL:  # pale at the top, deeper at the foot, one bright edge in the middle: like metal, but clean
        y = np.linspace(0, 1, m.shape[0], dtype=np.float32)
        ink = np.stack([np.interp(y, [0.2, 0.49, 0.53, 0.8], c) for c in METAL[w["look"]][::-1]], -1)[:, None, :].astype(np.float32)  # blue first
        col = np.where(m[..., None] > 0.02, ink, col)
    elif d["style"] in ("solid", "glass"):  # brighter at the top, as if lit from above; the glass gets a clear edge of light
        top = np.linspace(1.12, 0.84, m.shape[0], dtype=np.float32)[:, None, None]
        if w["look"] == "glass":
            col = np.clip(col * 1.1 + 0.10 + 0.8 * np.clip(m - np.roll(m, max(2, w["size"] // 45), 0), 0, 1)[..., None], 0, 1)
        col = np.clip(col * top, 0, 1)
    # light runs over the letters once
    at = ((f - w["a"] - 5) / 16) * (m.shape[1] * 1.3)
    yy, xx = np.mgrid[0:m.shape[0], 0:m.shape[1]].astype(np.float32)
    col = np.clip(col + (np.exp(-(((xx + yy * 0.45 - at) / (w["size"] * 0.22)) ** 2)) * 0.4 * m)[..., None], 0, 1)
    return col, al


def sheen(w: dict, f: int, x0: int, n: int) -> np.ndarray:
    """The white of the small words is not flat: they are a little grey, and light travels through the line from left to right, again and again."""
    from .assemble import FPS
    x = np.arange(x0, x0 + n, dtype=np.float32)
    at = (((f - w.get("from", w["a"])) / FPS * 900) % 1900) + w.get("left", 0) - 260
    return 0.89 + 0.11 * np.exp(-(((x - at) / 210) ** 2)) + 0.04


# ---- groups ---------------------------------------------------------------------------------------------------------
def build(row: list[dict], W: int, H: int, left: bool, width) -> list[dict]:
    """A line as a group in the empty part beside the head: the strongest word as wide as there is room, the others small above and below it, stepping to the side.
    row: the words with t, font, size, track, key. width(text, font, size, track) measures one."""
    k = max(range(len(row)), key=lambda i: (row[i]["key"], len(row[i]["t"])))
    room, x0 = 0.285 * W, 0.045 * W if left else 0.67 * W
    big, small = row[k], round(0.052 * H)
    big["size"] = 210
    while big["size"] > 70 and width(big["t"], big["font"], big["size"], big["track"]) > room:
        big["size"] -= 5
    big["w"] = width(big["t"], big["font"], big["size"], big["track"])

    def rows(L: list[dict]) -> list[list[dict]]:
        out: list[list[dict]] = []
        for r in L:
            r["size"], r["key"] = small, 0
            r["w"] = width(r["t"], r["font"], small, r["track"])
            if out and sum(q["w"] for q in out[-1]) + 0.25 * small * len(out[-1]) + r["w"] < room * 0.72:
                out[-1].append(r)
            else:
                out.append([r])
        return out
    above, below = rows(row[:k]), rows(row[k + 1:])
    tall = small * 1.12 * (len(above) + len(below)) + big["size"] * 0.92
    y = max(0.13 * H, 0.42 * H - tall / 2)
    for i, L in enumerate(above):  # they step towards the large word
        y += small * 1.12
        x = x0 + min(room * 0.10 * i, room - sum(q["w"] for q in L))
        for r in L:
            r["x"], r["y"] = x, y
            x += r["w"] + 0.25 * small
    y += big["size"] * 0.86
    big["x"], big["y"] = x0, y
    for i, L in enumerate(below):
        y += small * (1.25 if not i else 1.12)
        x = x0 + max(0.0, min(big["w"], room) - sum(q["w"] for q in L) - 0.25 * small * (len(L) - 1) - room * 0.08 * i)  # and end under its last letter
        for r in L:
            r["x"], r["y"] = x, y
            x += r["w"] + 0.25 * small
    return row


def number(t: str) -> bool:
    return bool(re.search(r"\d", t))
