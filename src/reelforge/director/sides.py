"""What a reel shows besides its maker and its graphics: clips of somebody else or of something else that stand between, and writing that stays on the
picture. The clips are taken from the reel as they are; where the maker speaks, the user does. A clip that is heard with its own sound gets a place of
its own between two sentences, all others lie over the user's voice. The writing is set again in the same letters."""
from __future__ import annotations

import copy
import logging
import re
from dataclasses import replace
from pathlib import Path

import numpy as np

from .. import ffmpeg
from ..errors import ReelForgeError
from . import borrow, doing, listen
from .direct import Sentence
from .listen import Heard, Said
from .roughcut import Piece

log = logging.getLogger(__name__)
VERSION = 5
SHORT = 0.35  # a clip is not shown for less than this
flat = lambda s: re.sub(r"[^\w]", "", s.lower())


# ---- once for every reel ---------------------------------------------------------------------------------------------
def read(video: Path, P: dict, folder: Path, b=None) -> bool:
    """Whose is every shot, and what stands on the picture. Written into P. True when there was something to find out."""
    from ..editor import overlay, people, pictures, plain, vision
    from ..probe import probe
    if P.get("talk") or P.get("sides") == VERSION:
        return False
    doing.say("Telling the maker's own shots from the clips between", video.name, by="This app")
    pr = probe(video)
    shots = [{"a": round(s["a"] * pr.fps), "b": max(round(s["a"] * pr.fps) + 1, round(s["b"] * pr.fps))} for s in P["scenes"]]
    mid = people.pictures(video, pr, [(s["a"] + s["b"]) // 2 for s in shots], 640)
    blank = np.zeros((64, 64, 3), np.uint8)
    for s, e in zip(shots, vision.embed([mid.get((s["a"] + s["b"]) // 2, blank) for s in shots])):
        s["emb"] = e
    words = [tuple(w) for w in P.get("words", [])]
    who = people.who(video, pr, shots, [(a, b) for _, a, b in words]) if len(shots) > 1 else ["me"]
    if b is not None and len(shots) > 1:
        try:
            who = people.taken(b, video, pr, shots, who, folder)
        except Exception as x:
            log.warning("nobody looked where the shots come from: %s", x)
    own = [False] * len(shots)
    if words and any(w != "me" and s["b"] - s["a"] > SHORT * pr.fps for w, s in zip(who, shots)):
        try:
            v, m, w = apart(video, folder)
            own = plain.read(shots, who, words, pr.fps, pr.duration, v, m, w)["own"]
        except Exception as x:  # then they all lie over the voice
            log.warning("the sound of the reel was not taken apart: %s", x)
    sort(P, who, own)
    doing.say("Reading what stands on the picture of the reel", by="This app")
    try:
        L = overlay.texts(video, pr, folder / "texts", side=[(s["a"] / pr.fps, s["b"] / pr.fps) for s, w in zip(shots, who) if w != "me"])
    except Exception as x:
        log.warning("the writing on the reel was not read: %s", x)
        L = []
    P["texts"] = [d for d in L if not known(d, P)]
    if b is not None:
        doing.say("Looking for pictures beside the text", by="Gemma")
        try:
            got, _ = pictures.find(b, video, pr, folder / "texts", L, [(s["a"] / pr.fps, s["b"] / pr.fps) for s, w in zip(shots, who) if w != "me"])
            P["texts"] += [d for d in got if not drawn(d, P, pr.width / pr.height)]
        except Exception as x:
            log.warning("the pictures on the reel were not read: %s", x)
    P["sides"] = VERSION
    doing.result(f"{sum(w != 'me' for w in who)} clips between, {len(P['texts'])} texts on the picture")
    return True


def drawn(d: dict, P: dict, wide: float) -> bool:
    """Is this picture one of the things that are copied anyway?"""
    from ..editor import pictures
    im = pictures.drawn(d, 720, round(720 / wide))[0]
    h = d["size"] * wide * im.shape[0] / max(1, im.shape[1])
    box = (d["x"] - d["size"] / 2, d["y"] - h / 2, d["x"] + d["size"] / 2, d["y"] + h / 2)
    a, b = d["a"], d["b"] if d.get("b") is not None else P["seconds"]
    return any(not t.get("whole") and min(b, t["b"]) - max(a, t["a"]) > 0.3 * (b - a) and pictures.meet(box, (t["x"], t["y"], t["x"] + t["w"], t["y"] + t["h"])) > 0.5 for t in P["things"])


def apart(video: Path, folder: Path) -> tuple[Path | None, Path | None, Path]:
    """The voices, the music and the whole sound of the reel, as files."""
    from ..analyzers import stems
    from ..device import detect_device
    whole, d = folder / "sound.wav", folder / "stems"
    if not whole.is_file():
        ffmpeg.extract_wav(video, whole)
    if not (d / "vocals.wav").is_file():
        stems.separate(whole, d, detect_device(), "full", None)
    there = lambda n: d / n if (d / n).is_file() else None
    return there("vocals.wav"), there("music.wav"), whole


def sort(P: dict, who: list[str], own: list[bool]) -> None:
    """The clips between become things of the reel that are taken over whole. What is seen inside one comes along with it."""
    things = P["things"]
    for n, (s, w, o) in enumerate(zip(P["scenes"], who, own)):
        if w == "me" or s["b"] - s["a"] < SHORT:
            continue
        at = next((t for t in things if t.get("whole") and t["a"] < s["b"] - 0.1 and t["b"] > s["a"] + 0.1), None)
        if s["kind"] == "graphic" or at and at.get("what") == "app_screen" or not at and s["kind"] not in ("you", "footage"):
            continue  # drawn or recorded: that has its own way into the video
        things = [t for t in things if t is not at and not (t["a"] >= s["a"] - 0.15 and t["b"] <= s["b"] + 0.15)]
        things.append({"id": f"side{n + 1}", "a": s["a"], "b": s["b"], "x": 0.0, "y": 0.0, "w": 1.0, "h": 1.0, "round": 0.0, "colour": "#000000", "colour2": "", "across": False, "come": "cut", "took": 0.0, "go": "cut", "calm": 0.0,
                       "text": [], "pictures": [], "whole": True, "what": "app_screen", "name": "", "shows": (at or {}).get("shows") or "a clip of the reel", "side": True, "own": bool(o)})
    P["things"] = sorted(things, key=lambda t: (t["a"], t["y"]))


def known(d: dict, P: dict) -> bool:
    """Is this writing on a card that is drawn again anyway, or the name of the reel's maker?"""
    if re.search(r"(^|\s)@\w", d["t"]):
        return True
    mine = {flat(w) for w in d["t"].split()} - {""}
    for t in P["things"]:
        its = {flat(w) for p in t["text"] for w in p["t"].split()} - {""}
        if mine and not t.get("whole") and len(mine & its) >= 0.6 * len(mine):
            return True
    return False


# ---- clips with their own sound ---------------------------------------------------------------------------------------
def ends(S: list[Sentence]) -> list[int]:
    """The sentences after which there is really a stop."""
    return [i for i, s in enumerate(S) if i + 1 == len(S) or re.search(r"[.!?।][\"')]*$", s.words[-1].text) or S[i + 1].a - s.b > 1.2]


def anchors(P: dict, S: list[Sentence], R: list[Sentence], pairs: dict[int, int]) -> dict[str, str]:
    """Behind which word of the user every such clip comes; "" is before everything."""
    out, stops = {}, ends(S)
    for t in P["things"]:
        if not t.get("own"):
            continue
        heard = [r for r, s in enumerate(R) if s.b <= t["a"] + 0.4]
        if not heard:
            out[t["id"]] = ""
            continue
        if len(heard) == len(R):
            out[t["id"]] = S[-1].words[-1].id
            continue
        before = [s for s, r in pairs.items() if r <= heard[-1] and s < len(S)]
        i = max(before) if before and len(pairs) >= 0.35 * min(len(S), len(R)) else round(t["a"] / max(0.1, P["seconds"]) * len(S)) - 1
        i = min(stops, key=lambda k: (abs(k - i), k))
        out[t["id"]] = S[i].words[-1].id if i >= 0 else ""
    return out


def put_in(pieces: list[Piece], H: list[Heard], what: list[tuple[int, float, str]]) -> list[Piece]:
    """The cut with these clips in it. what: (number of the clip, its seconds, behind which word it comes)."""
    where = {w.id: (c, w, h.words[k + 1] if k + 1 < len(h.words) else None) for c, h in enumerate(H) for k, w in enumerate(h.words)}
    groups: dict[str, list[Piece]] = {}
    for clip, long, after in what:
        groups.setdefault(after if after in where else "", []).append(Piece(clip, 0.0, round(long, 3), ""))
    out = [*groups.pop("", []), *pieces]
    for after, new in groups.items():
        c, w, nxt = where[after]
        i = next((i for i, p in enumerate(out) if p.clip == c and p.a <= (w.a + w.b) / 2 < p.b), None)
        if i is None:
            out += new
            continue
        p = out[i]
        cut = round(min(p.b, w.b + 0.12 if nxt is None else min(w.b + 0.12, (w.b + max(nxt.a, w.b)) / 2)), 3)
        out[i:i + 1] = [replace(p, b=cut), *new, replace(p, a=cut)] if p.b - cut > 0.15 else [p, *new]
    return out


def left(after: str, order: list[str], stayed: set[str]) -> str:
    """The word itself, or the last one before it that is still in the video."""
    if not after or after in stayed or after not in order:
        return after
    return next((w for w in reversed(order[:order.index(after)]) if w in stayed), "")


def cut_out(video: Path, t: dict, out: Path, seen: Path | None = None) -> Path:
    """The clip with its own sound, as a file. seen: its picture alone, when something was painted out of it."""
    if not out.is_file():
        out.parent.mkdir(parents=True, exist_ok=True)
        half, long = out.with_name(out.stem + ".part.mp4"), f"{t['b'] - t['a']:.3f}"
        part = ["-ss", f"{t['a']:.3f}", "-t", long, "-i", str(video)]
        ffmpeg.ffmpeg([*(["-i", str(seen), *part, "-map", "0:v", "-map", "1:a"] if seen else part), "-t", long, "-vf", f"fps={borrow.FPS},setsar=1", "-c:v", "libx264", "-crf", "12", "-preset", "veryfast", "-pix_fmt", "yuv420p",
                       "-c:a", "aac", "-b:a", "256k", str(half)], what="a clip of the reel")
        half.replace(out)
    return out


def beside(a: float, b: float, taken: list[tuple[float, float]]) -> tuple[float, float]:
    """The longest part of a..b in which nothing of the reel is heard; (a, a) when nothing of it is left."""
    for x, y in taken:
        if a < y and b > x:
            a, b = max(((a, max(a, x)), (min(b, y), b)), key=lambda q: q[1] - q[0])
    return a, b


def level(v: np.ndarray, pieces: list[Piece], foreign: set[int], rate: int, voice: float = 1.0, clips: float = 1.0) -> np.ndarray:
    """The clips of the reel as loud as the user, and each as loud as was asked for."""
    at, t = [], 0.0
    for p in pieces:
        at.append((round(t * rate), round((t + p.b - p.a) * rate), p.clip in foreign))
        t += p.b - p.a

    def loud(x: np.ndarray) -> float:
        n = rate // 10
        q = np.sqrt((x[:len(x) // n * n].reshape(-1, n) ** 2).mean(1)) if len(x) >= n else np.zeros(1)
        return float(np.percentile(q, 80))
    own = loud(np.concatenate([v[a:b] for a, b, f in at if not f] or [v]))
    out = v.copy()
    for a, b, f in at:
        out[a:b] *= clips * min(10.0, max(0.1, own / max(1e-5, loud(v[a:b])))) if f else voice
    return out


def heard(f: Path) -> Heard:
    """As a recording in which nobody of ours speaks."""
    L = listen.loudness(listen.sound(f))
    return Heard([], L, seconds=len(L) * listen.STEP)


# ---- the writing on the picture ---------------------------------------------------------------------------------------
def moment(clock, seconds: float, total: float):
    """From a second of the reel to a second of the video, also where nothing was matched."""
    said = getattr(clock, "R", None)
    few = bool(said) and len(set(clock.pairs.values())) < 0.5 * len(said)  # most of the reel is not said by the user: only the order and the shares count

    def at(t: float) -> float:
        x = None if few else clock(t)
        return min(total, max(0.0, x if x is not None else t / max(0.1, seconds) * total))
    return at


def steady(T: list[dict], old: list[dict], share: float) -> None:
    """What is matched at one end and not at the other shrinks to a blink. It stays at least half as long as its share of the video, as far as there is room."""
    for d, o in zip(T, old):
        if d.get("b") is not None and o.get("b") is not None:
            d["b"] = round(max(d["b"], d["a"] + 0.5 * (o["b"] - o["a"]) * min(1.0, share)), 3)


def stand(P: dict, clock, total: float, face: tuple[float, float] | None, tall: float, size: tuple[int, int]) -> list[dict]:
    """The texts of the reel at their moments and off the user's face."""
    from ..editor import plain
    T = plain.texts_at(copy.deepcopy(P.get("texts") or []), moment(clock, P["seconds"], total), total)
    steady(T, P.get("texts") or [], total / max(0.1, P["seconds"]))
    for d in T:
        if d.get("b") is not None:
            d["b"] = min(d["b"], round(total, 3))
    if T and face and tall and not any(t.get("side") for t in P["things"]):
        wide = 0.75 * tall * size[1] / size[0]
        his = [(s["face"][0], s["face"][1], 0.75 * s["face"][2] * size[1] / size[0], s["face"][2]) for s in P["scenes"] if s.get("face")]
        by = plain.aside([d for d in T if not d.get("img")], *size, [(face[0], face[1], wide, tall)], his)
        for d in plain.moving(T, *size) if by else ():
            d["y"] = round(d["y"] + by, 4)
    return T


def same(d: dict, P: dict) -> bool:
    """Does it stand there exactly as in the reel?"""
    from ..editor import plain
    return any(o["id"] == d["id"] and plain.same(d, o) for o in P.get("texts") or [])


def changed(P: dict, T: list[dict], t: dict) -> list[dict]:
    """The texts that are in the picture of this clip but no longer in the video as they were: they have to be painted out."""
    return [o for o in P.get("texts") or [] if (o.get("b") is None or o["b"] > t["a"]) and o["a"] < t["b"] and not any(d["id"] == o["id"] and same(d, P) for d in T)]


def without(video: Path, P: dict, t: dict, T: list[dict], folder: Path) -> tuple[Path, dict, dict]:
    """The reel, or this clip of it without the texts that were changed: (file, the reel as it is then, the clip in it)."""
    gone = changed(P, T, t)
    if not gone:
        return video, P, t
    import hashlib

    from ..editor import overlay
    from ..probe import probe
    fps = probe(video).fps
    a, b = round(t["a"] * fps), round(t["b"] * fps)
    f = folder / f"clean-{hashlib.sha1(repr((VERSION, t['id'], t['a'], t['b'], gone)).encode()).hexdigest()[:12]}.mp4"
    if not f.is_file():
        doing.say("Taking the old text out of a clip of the reel", by="This app")
        try:
            overlay.wipe(video, a, b, fps, gone, [], f)
        except ValueError:
            return video, P, t
    new = t | {"a": 0.0, "b": (b - a) / fps}
    words = [[w, x - t["a"], y - t["a"]] for w, x, y in P.get("words", []) if y > t["a"] and x < t["b"]]
    return f, P | {"things": [new], "words": words, "tracks": {}}, new


def spans(d: dict, P: dict, total: float, hide: list[tuple[float, float]]) -> list[tuple[float, float]]:
    """When it is written. Not over the clips that carry it already."""
    free = [(d["a"], min(total, d["b"]) if d.get("b") is not None else total)]
    for x, y in hide if same(d, P) else ():
        free = [q for u, v in free for q in ((u, min(v, x)), (max(u, y), v)) if q[1] - q[0] > 0.05]
    return [(round(a, 3), round(b, 3)) for a, b in free]


def films(T: list[dict], P: dict, total: float, hide: list[tuple[float, float]], size: tuple[int, int], folder: Path) -> list[tuple[float, float, Path, str]]:
    """The writing as films with nothing around it."""
    import hashlib

    import cv2

    from ..editor import overlay
    W, H = size
    by: dict[tuple[float, float], list[dict]] = {}
    for d in T:
        for q in spans(d, P, total, hide):
            by.setdefault(q, []).append(d)
    out = []
    for (a, b), L in sorted(by.items()):
        pic = np.zeros((H, W, 4), np.uint8)
        for d in L:
            im, x, y = overlay.picture(d, W, H)
            x0, y0, x1, y1 = max(0, x), max(0, y), min(W, x + im.shape[1]), min(H, y + im.shape[0])
            if x1 > x0 and y1 > y0:
                over(pic[y0:y1, x0:x1], im[y0 - y:y1 - y, x0 - x:x1 - x][..., [2, 1, 0, 3]])
        n = max(1, round(b * borrow.FPS) - round(a * borrow.FPS))
        f = folder / f"text-{hashlib.sha1(pic.tobytes() + str(n).encode()).hexdigest()[:14]}.mov"
        if not f.is_file():
            folder.mkdir(parents=True, exist_ok=True)
            still, half = f.with_suffix(".png"), f.with_name(f.stem + ".part.mov")
            cv2.imwrite(str(still), pic)
            ffmpeg.ffmpeg(["-loop", "1", "-framerate", str(borrow.FPS), "-i", str(still), "-frames:v", str(n), "-c:v", "qtrle", "-pix_fmt", "argb", str(half)], what="the text on the picture")
            still.unlink(missing_ok=True)
            half.replace(f)
        out.append((a, b, f, "as"))
    return out


def over(bg: np.ndarray, im: np.ndarray) -> None:
    """One picture with transparency on another, in place."""
    a, b = im[..., 3:].astype(np.float32) / 255, bg[..., 3:].astype(np.float32) / 255
    k = a + b * (1 - a)
    bg[..., :3] = np.where(k > 0, (im[..., :3] * a + bg[..., :3] * b * (1 - a)) / np.maximum(k, 1e-6), 0).round().astype(np.uint8)
    bg[..., 3:] = (k * 255).round().astype(np.uint8)


# ---- changes ----------------------------------------------------------------------------------------------------------
WRITING = ("add_text", "change_text", "remove_text", "move_text", "text_size", "text_colour", "text_time")


def rewrite(T: list[dict], q: dict, total: float) -> tuple[list[dict], str]:
    """An instruction about the texts, as in the Recreator: (the texts afterwards, what was done)."""
    from ..editor import wishes
    if q.get("do") not in WRITING:
        raise ReelForgeError("This change is not understood.", "Try it in other words.")
    E = {"texts": copy.deepcopy(T), "shots": [{"end": round(max(1.0, total) * 30)}], "fps": 30, "words": []}
    try:
        told = wishes.do(E, {k: q.get(k) for k in ("do", "number", "line", "text", "to", "place", "how", "start", "end")}, {})
    except wishes.Cannot as x:
        raise ReelForgeError(f"{x}.", "") from None
    return E["texts"], told
