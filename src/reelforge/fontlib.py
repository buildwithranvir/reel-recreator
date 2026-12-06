"""Fonts for caption reconstruction: a library of free reel fonts, plus the fonts already on this computer.

* `ensure_library()` downloads popular open-licence (SIL OFL / Apache) Google Fonts used in reels as static TTFs
  into <models>/fonts, and (on Windows) installs them for the current user only: copied to
  %LOCALAPPDATA%\\Microsoft\\Windows\\Fonts and registered under HKCU, which needs no admin rights. FilmCraft can
  then use them by name. `uninstall_library()` removes exactly those files and registry values.
* `candidates()` lists every face the matcher may pick: the library plus common system families (Arial, Impact,
  Segoe UI, ...). Each face carries the family and style names FilmCraft uses.
"""

from __future__ import annotations

import logging
import os
import re
import sys
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Callable, Optional

from .paths import models_dir

log = logging.getLogger(__name__)

GOOGLE_CSS = "https://fonts.googleapis.com/css2?family={family}:wght@{weights}"
_UA = "Wget/1.21"  # an old/unknown client gets static TrueType files rather than WOFF2

# family -> weights to fetch. Chosen from fonts commonly used in Instagram / TikTok / CapCut captions.
LIBRARY: dict[str, tuple[int, ...]] = {
    "Montserrat": (400, 500, 600, 700, 800, 900), "Poppins": (400, 500, 600, 700, 800, 900),
    "Inter": (400, 600, 700, 800, 900), "Roboto": (400, 500, 700, 900), "Open Sans": (400, 600, 700, 800),
    "Lato": (400, 700, 900), "Raleway": (400, 600, 700, 800, 900), "Nunito": (400, 700, 800, 900),
    "DM Sans": (400, 500, 700), "Work Sans": (400, 600, 700, 800), "Rubik": (400, 500, 700, 800, 900),
    "Manrope": (400, 600, 700, 800), "Plus Jakarta Sans": (400, 600, 700, 800), "Outfit": (400, 600, 700, 800, 900),
    "Urbanist": (400, 600, 700, 800, 900), "Lexend": (400, 600, 700, 800), "Mulish": (400, 700, 800, 900),
    "Sora": (400, 600, 700, 800), "Space Grotesk": (400, 500, 700), "Jost": (400, 500, 600, 700, 800),
    "League Spartan": (400, 600, 700, 800, 900), "Kanit": (400, 500, 600, 700, 800, 900),
    "Barlow": (400, 600, 700, 800, 900), "Barlow Condensed": (500, 600, 700, 800, 900),
    "Archivo": (400, 600, 700, 800, 900), "Archivo Black": (400,), "Archivo Narrow": (400, 700),
    "Oswald": (400, 500, 600, 700), "Bebas Neue": (400,), "Anton": (400,), "Fjalla One": (400,),
    "Teko": (400, 500, 600, 700), "Staatliches": (400,), "Passion One": (400, 700), "Russo One": (400,),
    "Bungee": (400,), "Black Ops One": (400,), "Righteous": (400,), "Bangers": (400,), "Luckiest Guy": (400,),
    "Lilita One": (400,), "Titan One": (400,), "Chewy": (400,), "Fredoka": (400, 500, 600, 700),
    "Baloo 2": (400, 600, 700, 800), "Comfortaa": (400, 700), "Quicksand": (400, 600, 700),
    "Josefin Sans": (400, 600, 700), "Exo 2": (400, 700, 800, 900), "Orbitron": (400, 700, 900),
    "Syne": (400, 700, 800), "Abril Fatface": (400,), "Alfa Slab One": (400,), "Playfair Display": (400, 700, 900),
    "Merriweather": (400, 700, 900), "Lora": (400, 700), "DM Serif Display": (400,), "Pacifico": (400,),
    "Lobster": (400,), "Dancing Script": (400, 700), "Great Vibes": (400,), "Caveat": (400, 700),
    "Permanent Marker": (400,), "Kaushan Script": (400,), "Satisfy": (400,), "Sacramento": (400,),
    "Shadows Into Light": (400,), "Indie Flower": (400,), "Courier Prime": (400, 700), "Special Elite": (400,),
    "Roboto Mono": (400, 700), "Press Start 2P": (400,),
    # Hindi / Devanagari reels
    "Noto Sans Devanagari": (400, 600, 700, 800), "Hind": (400, 600, 700), "Mukta": (400, 600, 700, 800),
    "Rozha One": (400,), "Yatra One": (400,), "Tiro Devanagari Hindi": (400,),
}

# System families worth trying (plenty of reels use the editor's default: Arial / Helvetica-like / Impact).
SYSTEM_FAMILIES = {
    "Arial", "Arial Black", "Arial Rounded MT Bold", "Impact", "Segoe UI", "Segoe UI Black", "Verdana", "Tahoma",
    "Trebuchet MS", "Georgia", "Times New Roman", "Comic Sans MS", "Calibri", "Bahnschrift", "Franklin Gothic",
    "Franklin Gothic Medium", "Century Gothic", "Courier New", "Consolas", "Gill Sans MT", "Candara", "Corbel",
    "Cambria", "Constantia", "Lucida Sans", "Rockwell", "Futura", "Helvetica", "Helvetica Neue", "Avenir",
    "Avenir Next", "Gotham", "Proxima Nova", "Nirmala UI", "Mangal",
}

_WEIGHT_STYLE = {100: "Thin", 200: "ExtraLight", 300: "Light", 400: "Regular", 500: "Medium", 600: "SemiBold",
                 700: "Bold", 800: "ExtraBold", 900: "Black"}


@dataclass(frozen=True)
class FontFace:
    family: str  # name FilmCraft lists (typographic family)
    style: str  # Regular, Bold, Black, ...
    path: str
    source: str  # "library" | "system"
    legacy_family: str = ""  # name IDs 1/2: some apps (FilmCraft for some fonts) list a face under these instead
    legacy_style: str = ""

    @property
    def label(self) -> str:
        return f"{self.family} {self.style}"


def library_dir() -> Path:
    return models_dir() / "fonts"


def user_fonts_dir() -> Path:
    return Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "Microsoft" / "Windows" / "Fonts"


# ----------------------------------------------------------------------------- names

def font_names(path: Path) -> Optional[tuple[str, str]]:
    """(family, style) as editors show them: typographic names (IDs 16/17) when present, else 1/2."""
    both = font_name_pairs(path)
    return both[0] if both else None


def font_name_pairs(path: Path) -> Optional[tuple[tuple[str, str], tuple[str, str]]]:
    """((typographic family, style), (legacy family, style))."""
    try:
        from fontTools.ttLib import TTFont

        f = TTFont(str(path), lazy=True, fontNumber=0)
        name = f["name"]

        def get(i: int) -> Optional[str]:
            rec = name.getName(i, 3, 1, 0x409) or name.getName(i, 1, 0, 0) or name.getName(i, 3, 1)
            return str(rec) if rec else None

        fam1, sty1 = get(1), get(2) or "Regular"
        fam = get(16) or fam1
        sty = get(17) or sty1
        f.close()
        return ((fam, sty), (fam1 or fam, sty1)) if fam else None
    except Exception as exc:  # unreadable / unsupported file
        log.debug("cannot read font names from %s: %s", path, exc)
        return None


def _full_name(path: Path) -> str:
    try:
        from fontTools.ttLib import TTFont

        f = TTFont(str(path), lazy=True, fontNumber=0)
        rec = f["name"].getName(4, 3, 1, 0x409) or f["name"].getName(4, 1, 0, 0)
        f.close()
        return str(rec) if rec else path.stem
    except Exception:
        return path.stem


# ----------------------------------------------------------------------------- download + install

def _slug(family: str, weight: int) -> str:
    return re.sub(r"[^A-Za-z0-9]+", "", family) + f"-{weight}.ttf"


def _css_urls(family: str, weights: tuple[int, ...]) -> dict[int, str]:
    import urllib.error
    import urllib.request

    def fetch(ws: tuple[int, ...]) -> str:
        url = GOOGLE_CSS.format(family=family.replace(" ", "+"), weights=";".join(map(str, ws)))
        req = urllib.request.Request(url, headers={"User-Agent": _UA})
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.read().decode("utf-8")

    try:
        css = fetch(weights)
    except urllib.error.HTTPError:  # one of the weights does not exist: ask one at a time
        css = ""
        for w in weights:
            try:
                css += fetch((w,))
            except urllib.error.HTTPError:
                log.debug("%s has no weight %d", family, w)
    out: dict[int, str] = {}
    for block in css.split("@font-face")[1:]:
        m_w = re.search(r"font-weight:\s*(\d+)", block)
        m_u = re.search(r"url\((https://[^)]+\.ttf)\)", block)
        if m_w and m_u and "font-style: normal" in block:
            out[int(m_w.group(1))] = m_u.group(1)
    return out


def download_library(progress: Optional[Callable[[int, int, str], None]] = None) -> list[Path]:
    """Fetch every LIBRARY face that is not cached yet. Returns all cached library files."""
    import urllib.request

    d = library_dir()
    d.mkdir(parents=True, exist_ok=True)
    families = list(LIBRARY.items())
    for i, (fam, weights) in enumerate(families):
        missing = tuple(w for w in weights if not (d / _slug(fam, w)).is_file())
        if progress:
            progress(i, len(families), fam)
        if not missing:
            continue
        try:
            urls = _css_urls(fam, missing)
        except Exception as exc:
            log.warning("font %s: %s", fam, exc)
            continue
        for w, url in urls.items():
            dest = d / _slug(fam, w)
            tmp = dest.with_suffix(".part")
            try:
                req = urllib.request.Request(url, headers={"User-Agent": _UA})
                with urllib.request.urlopen(req, timeout=60) as r:
                    tmp.write_bytes(r.read())
                if font_names(tmp) is None:
                    raise ValueError("not a readable font")
                tmp.replace(dest)
            except Exception as exc:
                log.warning("font %s %d: %s", fam, w, exc)
                tmp.unlink(missing_ok=True)
    if progress:
        progress(len(families), len(families), "done")
    return sorted(d.glob("*.ttf"))


_REG_KEY = r"Software\Microsoft\Windows NT\CurrentVersion\Fonts"


def install_for_user(files: list[Path]) -> int:
    """Install fonts for the current Windows user (no admin). Returns how many were newly installed."""
    if sys.platform != "win32":
        log.info("Per-user font install is only automated on Windows; install the fonts in %s yourself.",
                 library_dir())
        return 0
    import ctypes
    import shutil
    import winreg

    dst_dir = user_fonts_dir()
    dst_dir.mkdir(parents=True, exist_ok=True)
    n = 0
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, _REG_KEY) as key:
        for src in files:
            dst = dst_dir / f"reelforge-{src.name}"
            value = f"{_full_name(src)} (TrueType)"
            try:
                existing, _t = winreg.QueryValueEx(key, value)
            except FileNotFoundError:
                existing = None
            if existing and Path(existing).is_file():
                continue
            shutil.copy2(src, dst)
            winreg.SetValueEx(key, value, 0, winreg.REG_SZ, str(dst))
            ctypes.windll.gdi32.AddFontResourceW(str(dst))
            n += 1
    if n:
        HWND_BROADCAST, WM_FONTCHANGE = 0xFFFF, 0x001D
        ctypes.windll.user32.SendMessageTimeoutW(HWND_BROADCAST, WM_FONTCHANGE, 0, 0, 0x0002, 1000, None)
    return n


def uninstall_library() -> int:
    """Remove the fonts install_for_user() added (files named reelforge-*.ttf and their HKCU values)."""
    if sys.platform != "win32":
        return 0
    import winreg

    removed = 0
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _REG_KEY, 0, winreg.KEY_ALL_ACCESS) as key:
        vals = []
        i = 0
        while True:
            try:
                vals.append(winreg.EnumValue(key, i))
            except OSError:
                break
            i += 1
        for name, data, _t in vals:
            if isinstance(data, str) and Path(data).name.startswith("reelforge-"):
                winreg.DeleteValue(key, name)
                Path(data).unlink(missing_ok=True)
                removed += 1
    return removed


def installed_library_count() -> int:
    return len(list(user_fonts_dir().glob("reelforge-*.ttf"))) if sys.platform == "win32" else 0


def ensure_library(install: bool = True, progress: Optional[Callable[[int, int, str], None]] = None) -> dict:
    files = download_library(progress)
    n_new = install_for_user(files) if install else 0
    candidates.cache_clear()
    return {"cached": len(files), "installed_now": n_new, "dir": str(library_dir())}


# ----------------------------------------------------------------------------- candidates

def _system_dirs() -> list[Path]:
    if sys.platform == "win32":
        return [Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts", user_fonts_dir()]
    if sys.platform == "darwin":
        return [Path("/System/Library/Fonts"), Path("/Library/Fonts"), Path.home() / "Library/Fonts"]
    return [Path("/usr/share/fonts"), Path.home() / ".local/share/fonts", Path.home() / ".fonts"]


@lru_cache(maxsize=1)
def candidates() -> tuple[FontFace, ...]:
    faces: dict[tuple[str, str], FontFace] = {}
    lib = library_dir()
    for p in sorted(lib.glob("*.ttf")) if lib.is_dir() else []:
        pairs = font_name_pairs(p)
        if pairs:
            nm, leg = pairs
            faces[nm] = FontFace(nm[0], nm[1], str(p), "library", leg[0], leg[1])
    for d in _system_dirs():
        if not d.is_dir():
            continue
        for p in d.rglob("*"):
            if p.suffix.lower() not in (".ttf", ".otf") or p.name.startswith("reelforge-"):
                continue
            pairs = font_name_pairs(p)
            if not pairs or pairs[0] in faces:
                continue
            nm, leg = pairs
            fam, sty = nm
            if fam in SYSTEM_FAMILIES and "italic" not in sty.lower() and "oblique" not in sty.lower():
                faces[nm] = FontFace(fam, sty, str(p), "system", leg[0], leg[1])
    out = tuple(sorted(faces.values(), key=lambda f: (f.family, f.style)))
    log.debug("%d candidate font faces", len(out))
    return out


def weight_style(weight: int) -> str:
    return _WEIGHT_STYLE.get(weight, "Regular")


def resolve_for_app(face: FontFace, available: dict[str, list[str]]) -> tuple[str, str]:
    """The (family, style) under which an app (its font list: family -> styles) knows this face."""
    for fam, sty in ((face.family, face.style), (face.legacy_family, face.legacy_style)):
        if fam and fam in available and sty in available[fam]:
            return fam, sty
    if face.family in available:  # family known, style named differently: closest by weight word
        return face.family, face.style
    return face.family, face.style
