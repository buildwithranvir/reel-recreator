"""Fonts for caption reconstruction.

Sources the matcher tries (`candidates()`), each face with the family/style names editors show:
* library  ~60 popular reel fonts (static TTFs), downloaded and installed for this Windows user
           (`ensure_library()`; copied to %LOCALAPPDATA%\\Microsoft\\Windows\\Fonts and registered under HKCU, no
           admin rights). `uninstall_library()` removes exactly those files and registry values.
* google   the whole open-source Google Fonts catalogue for Latin (+ Devanagari) scripts, every weight, upright
           and italic, as static TTFs (`download_google()`, ~1300 families / ~5700 faces). Downloaded only: a face
           is installed for the user when a caption is matched to it (`ensure_installed()`), so that the editor can
           render it.
* custom   any .ttf/.otf you drop into <models>/fonts/custom (e.g. paid fonts you own).
* system   every font installed on this computer (symbol / icon fonts excluded).
Popularity on Google Fonts is kept per family (`rank`): it breaks near-ties between look-alike faces.
"""

from __future__ import annotations

import json
import logging
import os
import re
import sys
import threading
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Callable, Optional

from .paths import models_dir

log = logging.getLogger(__name__)

GOOGLE_CSS = "https://fonts.googleapis.com/css2?family={family}:wght@{weights}"
GOOGLE_CSS2 = "https://fonts.googleapis.com/css2?family={family}:{spec}"
GOOGLE_META = "https://fonts.google.com/metadata/fonts"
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

# icon / symbol / dingbat fonts never set caption text
_SYMBOLIC = re.compile(r"wingding|webding|symbol|marlett|mt extra|mdl2|fluent icons|hololens|emoji|bookshelf|"
                       r"reference specialty|dingbat|icons?$|ornament|holomdl|segoe ui historic", re.I)

_WEIGHT_STYLE = {100: "Thin", 200: "ExtraLight", 300: "Light", 400: "Regular", 500: "Medium", 600: "SemiBold",
                 700: "Bold", 800: "ExtraBold", 900: "Black"}


@dataclass(frozen=True)
class FontFace:
    family: str  # name FilmCraft lists (typographic family)
    style: str  # Regular, Bold, Black, ...
    path: str
    source: str  # "library" | "google" | "custom" | "system"
    legacy_family: str = ""  # name IDs 1/2: some apps (FilmCraft for some fonts) list a face under these instead
    legacy_style: str = ""
    rank: int = 5000  # Google Fonts popularity rank of the family (1 = most used); a tie-breaker only

    @property
    def label(self) -> str:
        return f"{self.family} {self.style}"


def library_dir() -> Path:
    return models_dir() / "fonts"


def google_dir() -> Path:
    return library_dir() / "google"


def custom_dir() -> Path:
    """Drop your own .ttf / .otf files here: they are tried like any other font."""
    return library_dir() / "custom"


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


def google_catalog(refresh: bool = False) -> list[dict]:
    """Open-source Google Fonts families for Latin / Devanagari text: family, category, popularity rank, and the
    faces it has ("400", "700i", ...). Cached in google/catalog.json."""
    import urllib.request

    path = google_dir() / "catalog.json"
    if path.is_file() and not refresh:
        return json.loads(path.read_text(encoding="utf-8"))
    req = urllib.request.Request(GOOGLE_META, headers={"User-Agent": _UA})
    with urllib.request.urlopen(req, timeout=60) as r:
        raw = r.read().decode("utf-8")
    meta = json.loads(raw[raw.index("{"):])  # the response starts with an anti-JSON-hijacking prefix
    out = []
    for f in meta["familyMetadataList"]:
        script = f.get("primaryScript") or ""
        if not f.get("isOpenSource", True) or f.get("isBrandFont"):
            continue
        if not ((script in ("", "Latn") and "latin" in f.get("subsets", [])) or script == "Deva"):
            continue
        out.append({"family": f["family"], "category": f.get("category", ""), "rank": int(f.get("popularity") or 9999),
                    "faces": sorted(f.get("fonts", {}))})
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(out, indent=0), encoding="utf-8")
    return out


def _gslug(family: str, key: str) -> str:
    return re.sub(r"[^A-Za-z0-9]+", "", family) + f"-{key}.ttf"


def _face_key(weight: int, italic: bool) -> str:
    return f"{weight}{'i' if italic else ''}"


def _google_urls(family: str, keys: list[str]) -> dict[str, str]:
    """Static TTF url per face key, from the CSS API (an old client gets whole TrueType files)."""
    import urllib.request

    pairs = sorted({(1 if k.endswith("i") else 0, int(k.rstrip("i"))) for k in keys})
    if any(i for i, _w in pairs):
        spec = "ital,wght@" + ";".join(f"{i},{w}" for i, w in pairs)
    else:
        spec = "wght@" + ";".join(str(w) for _i, w in pairs)
    url = GOOGLE_CSS2.format(family=family.replace(" ", "+"), spec=spec)
    req = urllib.request.Request(url, headers={"User-Agent": _UA})
    with urllib.request.urlopen(req, timeout=30) as r:
        css = r.read().decode("utf-8")
    out: dict[str, str] = {}
    for block in css.split("@font-face")[1:]:
        m_w = re.search(r"font-weight:\s*(\d+)", block)
        m_s = re.search(r"font-style:\s*(\w+)", block)
        m_u = re.search(r"url\((https://[^)]+\.ttf)\)", block)
        if m_w and m_s and m_u:
            out[_face_key(int(m_w.group(1)), m_s.group(1) == "italic")] = m_u.group(1)
    return out


def download_google(progress: Optional[Callable[[int, int, str], None]] = None, italics: bool = True,
                    workers: int = 16) -> dict:
    """Fetch every catalogue face that is not cached yet (resumable; a failed family is retried next time)."""
    import urllib.request
    from concurrent.futures import ThreadPoolExecutor

    cat = google_catalog()
    d = google_dir()
    d.mkdir(parents=True, exist_ok=True)
    todo = []
    for fam in cat:
        keys = [k for k in fam["faces"] if (italics or not k.endswith("i")) and k.rstrip("i").isdigit()]
        missing = [k for k in keys if not (d / _gslug(fam["family"], k)).is_file()]
        if missing:
            todo.append((fam["family"], missing))
    lock = threading.Lock()
    state = {"done": 0, "files": 0, "failed": []}

    def one(item: tuple[str, list[str]]) -> None:
        family, keys = item
        try:
            for k, url in _google_urls(family, keys).items():
                if k not in keys:
                    continue
                dest = d / _gslug(family, k)
                tmp = dest.with_suffix(".part")
                req = urllib.request.Request(url, headers={"User-Agent": _UA})
                with urllib.request.urlopen(req, timeout=60) as r:
                    tmp.write_bytes(r.read())
                if font_names(tmp) is None:
                    tmp.unlink(missing_ok=True)
                    continue
                tmp.replace(dest)
                with lock:
                    state["files"] += 1
        except Exception as exc:  # network hiccup / family renamed: the rest still downloads
            log.debug("google font %s: %s", family, exc)
            with lock:
                state["failed"].append(family)
        with lock:
            state["done"] += 1
            if progress:
                progress(state["done"], len(todo), family)

    with ThreadPoolExecutor(max_workers=workers) as ex:
        list(ex.map(one, todo))
    candidates.cache_clear()
    n = len(list(d.glob("*.ttf")))
    if state["failed"]:
        log.warning("%d font families failed to download (re-run to retry): %s", len(state["failed"]),
                    ", ".join(state["failed"][:8]))
    return {"families": len(cat), "faces": n, "downloaded_now": state["files"], "failed": state["failed"],
            "dir": str(d)}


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


def _registered_user_fonts() -> dict[str, str]:
    if sys.platform != "win32":
        return {}
    import winreg

    out = {}
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _REG_KEY) as key:
            i = 0
            while True:
                try:
                    name, data, _t = winreg.EnumValue(key, i)
                except OSError:
                    break
                out[name] = str(data)
                i += 1
    except FileNotFoundError:
        pass
    return out


def ensure_installed(faces) -> list[str]:
    """Install (for this Windows user, no admin) the matched faces an editor cannot use yet: downloaded Google /
    custom fonts. System fonts and the installed library already are. Returns the labels installed now."""
    if sys.platform != "win32":
        return []
    todo = [f for f in faces if f.source in ("google", "custom", "library")]
    if not todo:
        return []
    have = _registered_user_fonts()
    files = []
    for f in todo:
        value = f"{_full_name(Path(f.path))} (TrueType)"
        if value in have and Path(have[value]).is_file():
            continue
        files.append(Path(f.path))
    if not files:
        return []
    n = install_for_user(files)
    log.info("installed %d matched font(s) for this user", n)
    return [_full_name(p) for p in files][:n] if n else []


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


def _names_cache() -> dict:
    p = library_dir() / "names.json"
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return {}


@lru_cache(maxsize=1)
def candidates() -> tuple[FontFace, ...]:
    """Every face the matcher may pick (see the module docstring), deduplicated by (family, style)."""
    faces: dict[tuple[str, str], FontFace] = {}
    try:
        ranks = {f["family"]: f["rank"] for f in google_catalog()} if (google_dir() / "catalog.json").is_file() else {}
    except Exception:
        ranks = {}
    cache = _names_cache()  # reading 6000 name tables takes a while: keyed by path + size + mtime
    fresh: dict = {}

    def names(p: Path):
        try:
            st = p.stat()
        except OSError:
            return None
        k = f"{p}|{st.st_size}|{int(st.st_mtime)}"
        if k in cache:
            v = cache[k]
        else:
            pr = font_name_pairs(p)
            v = [list(pr[0]), list(pr[1])] if pr else None
        fresh[k] = v
        return (tuple(v[0]), tuple(v[1])) if v else None

    def add(p: Path, source: str) -> None:
        pairs = names(p)
        if not pairs or pairs[0] in faces:
            return
        nm, leg = pairs
        if _SYMBOLIC.search(nm[0]) or _SYMBOLIC.search(leg[0]):
            return
        rank = ranks.get(nm[0], ranks.get(leg[0], 400 if nm[0] in SYSTEM_FAMILIES else 5000))
        faces[nm] = FontFace(nm[0], nm[1], str(p), source, leg[0], leg[1], rank)

    lib = library_dir()
    for p in sorted(lib.glob("*.ttf")) if lib.is_dir() else []:
        add(p, "library")
    for p in sorted(custom_dir().rglob("*")) if custom_dir().is_dir() else []:
        if p.suffix.lower() in (".ttf", ".otf"):
            add(p, "custom")
    for d in _system_dirs():
        if not d.is_dir():
            continue
        for p in sorted(d.rglob("*")):
            if p.suffix.lower() in (".ttf", ".otf") and not p.name.startswith("reelforge-"):
                add(p, "system")
    g = google_dir()
    for p in sorted(g.glob("*.ttf")) if g.is_dir() else []:
        add(p, "google")
    if fresh != cache:
        try:
            lib.mkdir(parents=True, exist_ok=True)
            (lib / "names.json").write_text(json.dumps(fresh), encoding="utf-8")
        except OSError:
            pass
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
