"""The tool trains itself on the videos the user likes.

It takes moments out of them, designs the same spoken sentence itself without having seen their picture, and compares: measured (how full the
picture is, how often something moves, how long it stands still, how much colour) and by eye (the local AI sees both without being told which
is which). What the other one did better becomes a rule on trial. A rule is only kept when an exam on fixed moments comes out better with it
than without it; now and then an old rule has to prove itself again. (Tuning the pace, size and light of the drawing engine was tried too: it changed
nothing that can be measured, so that time goes into practice.)

The AI model itself is not changed. Nothing of the other videos goes into a video of the user: no picture, no word, no sound, no layout.
"""
from __future__ import annotations

import json
import logging
import random
import re
import subprocess
import time
from pathlib import Path

import numpy as np

from .. import ffmpeg
from ..paths import reelforge_home
from . import doing, edits, style

log = logging.getLogger(__name__)
EXAM, EACH = 6, 12       # moments in an exam; moments taken from one video
BETTER = 0.3             # by how much an exam (0 to 10) has to come out better: the judge itself wavers by about that much
TRIALS = 3               # practice rounds between two exams
OWN = 8                  # after this many pieces of training it practises once with a sentence of its own
LOOPS, DECENT = 3, 7.5   # training on a video ends after so many loops, or after two with this mark (0 to 10; the first 232 rounds came to 8.0 on average)
MOST = 12                # rules in the book: more are not followed
W, H = style.W, style.H

# What a close look at the five videos showed, put into words that hold for any topic. The training may throw each of them out again.
START = [
    "Show one thing at a time: the next one comes one to two seconds later, on its own word.",
    "Give a full picture two or three large things that belong together, joined by lines, never a crowd of small ones.",
    "Let bars, counters and lists run while they are being talked about, instead of being finished at once.",
    "Put believable real contents into windows: file names, prices, messages, short answers.",
    "Let the thing being talked about light up in the accent colour while the others step back.",
    "Mark only one or two words of the headline, the ones that carry the point.",
]
HAND = {  # what the engine leaves open: (usual, smallest, largest). Inside these limits everything still looks calm and clean
    "pace": (1.0, 0.75, 1.35), "size": (1.0, 0.85, 1.2), "air": (1.0, 0.7, 1.3), "light": (1.0, 0.5, 1.6), "run": (1.0, 0.7, 1.5)}


def home() -> Path:
    return reelforge_home() / "director" / "school"


def state() -> dict:
    s = {"rules": list(START), "hand": {}, "trial": [], "refused": [], "practice": [], "exams": [], "ideas": {}, "worth": {}, "sense": {}, "base": None, "turn": 0, "times": None, "loops": {}}
    return s | (edits.read(home() / "state.json") or {})


def save(s: dict) -> None:
    home().mkdir(parents=True, exist_ok=True)
    s["practice"], s["exams"], s["refused"] = s["practice"][-300:], s["exams"][-120:], s["refused"][-30:]
    edits.write(home() / "state.json", s)


def rules() -> list[str]:
    return state()["rules"]


def engine() -> str:
    """Which drawing engine and which instructions are at work: marks from before a change of them say nothing about today."""
    import hashlib
    from . import invent
    D = Path(__file__).parent / "motion"
    return hashlib.sha1(b"".join(f.read_bytes() for f in (D / "stage.js", D / "stage.css", D / "scenes" / "studio.js")) + invent.SCRIPT.encode()).hexdigest()[:12]


def hand() -> dict[str, float]:
    return {k: v for k, v in state()["hand"].items() if k in HAND}


# ---- what it is doing right now, for the bar on the page ----------------------------------------------------------------
USUAL = {"practice": 28.0, "exam": 27.0, "own": 32.0}  # seconds for one part, until it has been measured on this computer
PARTS = {"practice": 4, "exam": 1 + 3 * EXAM, "own": 9}
SAID = {"practice": ("Training round", "Gemma designs a moment from a video you like without seeing it, then compares the two."),
        "exam": ("Exam", "Gemma designs the same fixed moments again, to find out whether a change in its rules really helps."),
        "own": ("Training with a sentence of its own", "Gemma makes up a sentence and designs a graphic for it, as in a real video.")}
_run: dict = {}


def begin(what: str, parts: int = 0, title: str = "") -> None:
    _run.clear()
    _run.update(what=what, parts=parts or PARTS[what], done=0, title=title or SAID[what][0], step="", since=time.time(), at=time.time())


def tick(step: str = "", to: int | None = None) -> None:
    """The next part begins. to: this many parts are done."""
    if _run:
        _run.update(done=_run["done"] + 1 if to is None else to, at=time.time())
        _run["step"] = step or _run["step"]


def finish() -> None:
    """Remembers how long it took, so that the time left is right the next time."""
    if _run:
        f, sec = home() / "took.json", (time.time() - _run["since"]) / _run["parts"]
        d = edits.read(f) or {}
        d[_run["what"]] = [*d.get(_run["what"], []), round(sec, 1)][-6:]
        home().mkdir(parents=True, exist_ok=True)
        edits.write(f, d)
    _run.clear()


def coming(turn: int, steps: int, n: int = 3) -> list[str]:
    """What follows after the piece that runs now."""
    kind = lambda t: "exam" if t % (TRIALS + 1) == TRIALS else "practice"
    out = ["own"] if _run.get("what") != "own" and (steps + 1) % OWN == 0 else []
    if _run.get("what") == "own":
        turn, steps = turn - 1, steps - 1  # its turn was counted already
    while len(out) < n:
        turn, steps = turn + 1, steps + 1
        out.append(kind(turn))
        if (steps + 1) % OWN == 0:
            out.append("own")
    return out[:n]


def progress(turn: int, steps: int) -> dict:
    took = edits.read(home() / "took.json") or {}
    each = lambda w: float(np.median(took[w])) if took.get(w) else USUAL[w]
    r = dict(_run)
    out: dict = {"next": [{"what": w, "title": SAID[w][0], "minutes": max(1, round(each(w) * PARTS[w] / 60))} for w in coming(turn, steps)], "now": None}
    if r:
        part = each(r["what"])
        far = min(0.99, (r["done"] + min(0.9, (time.time() - r["at"]) / part)) / r["parts"])
        out["now"] = {"what": r["what"], "title": r["title"], "why": SAID[r["what"]][1], "step": r["step"], "done": int(100 * far), "left": round(part * r["parts"] * (1 - far))}
    return out


# ---- moments ----------------------------------------------------------------------------------------------------------
def stretches(K: list[str], most: int = 14, long: int = 28) -> list[tuple[int, int]]:
    """Pieces of a video, in seconds, in which graphics are on screen, spread over its length: only these are listened to."""
    out, a = [], None
    for i, k in enumerate([*K, ""]):
        if k in ("graphic", "screen"):
            a = i if a is None else a
            if i - a < long:
                continue
        if a is not None and i - a >= 6:
            out.append((a, i))
        a = i if k in ("graphic", "screen") else None
    step = max(1.0, len(out) / most)
    return [out[int(i * step)] for i in range(min(most, len(out)))]


def words_of(video: Path, parts: list[tuple[int, int]], tell=lambda k: None) -> list[list[list]]:
    """For each piece [[word, start, end]], heard before the local AI is loaded: both do not fit on the graphics card."""
    from ..analyzers.speech import load_whisper
    from ..device import detect_device, free_gpu_memory
    model = load_whisper("fast", detect_device())[0]
    out, tongue = [], None
    for i, (a, b) in enumerate(parts):
        r = subprocess.run([ffmpeg.require("ffmpeg"), "-v", "error", "-ss", str(a), "-t", str(b - a), "-i", str(video), "-vn", "-ac", "1", "-ar", "16000", "-f", "f32le", "-"], capture_output=True, creationflags=ffmpeg._CREATE_NO_WINDOW)
        hear = lambda t: model.transcribe(np.frombuffer(r.stdout, np.float32), language=t, word_timestamps=True, beam_size=1, temperature=0.0, vad_filter=True, condition_on_previous_text=False)
        S, info = hear(tongue)  # nothing is worked out before S is read
        if tongue is None:
            tongue = "hi" if info.language in ("hi", "ur", "pa", "ne") else info.language  # spoken Hindi is often taken for Urdu
            S, _ = hear(tongue)
        W_ = []
        for s in S:
            L = [[w.word.strip(), round(w.start + a, 2), round(w.end + a, 2)] for w in s.words or [] if w.word.strip()]
            if L and not re.search(r"[.!?।]$", L[-1][0]):
                L[-1][0] += "|"  # Hindi comes without full stops: here the speaker finished a thought or took a breath
            W_ += L
        out.append(W_)
        doing.now("listening to a video you like", i + 1, len(parts))
        tell((i + 1) / len(parts))
    model = None
    free_gpu_memory()
    return out


def lines(W: list[list]) -> list[tuple[float, float, list[list]]]:
    """Whole sentences of a length one graphic can carry."""
    out, now = [], []
    for w in W:
        if now and w[1] - now[-1][2] > 0.9:
            now = []
        now.append(w)
        if re.search(r"[.!?।|]$", w[0]):
            sec = now[-1][2] - now[0][1]
            if 8 <= len(now) <= 34 and (4.5 if w[0][-1] == "|" else 3.5) <= sec <= 12:
                out.append((now[0][1], now[-1][2], [[x[0].rstrip("|"), *x[1:]] for x in now]))
                now = []
            elif len(now) > 34 or sec > 12:
                now = []
    return out


def size_of(shape: str) -> tuple[int, int]:
    """The small picture everything is measured on."""
    return (H, W) if shape == "tall" else (W, H)


def kinds(video: Path, shape: str = "wide") -> list[str]:
    """What is on screen, once a second."""
    W, H = size_of(shape)
    find = style._faces(W, H)
    cmd = [ffmpeg.require("ffmpeg"), "-v", "error", "-skip_frame", "nokey", "-i", str(video), "-an", "-vf", f"fps=1,scale={W}:{H}:force_original_aspect_ratio=decrease,pad={W}:{H}:-1:-1", "-pix_fmt", "bgr24", "-f", "rawvideo", "-"]
    out = []
    with subprocess.Popen(cmd, stdout=subprocess.PIPE, creationflags=ffmpeg._CREATE_NO_WINDOW) as r:
        while len(b := r.stdout.read(W * H * 3)) == W * H * 3:
            out.append(style.kind_of(np.frombuffer(b, np.uint8).reshape(H, W, 3), find)[0])
    return out


def pictures(video: Path, a: float, b: float, n: int = 24, shape: str = "wide") -> list[np.ndarray]:
    W, H = size_of(shape)
    cmd = [ffmpeg.require("ffmpeg"), "-v", "error", "-ss", f"{a:.2f}", "-t", f"{b - a:.2f}", "-i", str(video), "-an", "-vf", f"fps={n / (b - a):.4f},scale={W}:{H}", "-pix_fmt", "bgr24", "-f", "rawvideo", "-"]
    r = subprocess.run(cmd, capture_output=True, creationflags=ffmpeg._CREATE_NO_WINDOW).stdout
    k = len(r) // (W * H * 3)
    return list(np.frombuffer(r[:k * W * H * 3], np.uint8).reshape(k, H, W, 3)[:n])


def gather(video: Path, name: str, tell=lambda k: None, title: str = "", shape: str = "wide") -> list[dict]:
    """The moments of a video in which a graphic explains a spoken sentence, spread over its length. Worked out once."""
    f = home() / f"{name}.json"
    if (L := edits.read(f)) is not None:
        return L
    doing.say("Taking moments out of a video you like", title)
    K = kinds(video, shape)
    S = [q for w in words_of(video, stretches(K), tell) for q in lines(w)]
    drawn = lambda a, b: np.mean([k in ("graphic", "screen") for k in K[int(a):int(b) + 1]] or [0])
    good = [s for s in S if drawn(s[0], s[1]) > 0.85]
    step = max(1, len(good) / EACH)
    L = []
    for i in range(min(EACH, len(good))):
        a, b, ws = good[int(i * step)]
        m = measure(pictures(video, a, b, shape=shape), b - a, True)
        if m and 0.08 < m["fill"] < 0.8:  # more than that is filmed footage
            L.append({"id": f"{name}-{int(a)}", "video": str(video), "a": a, "b": round(b + 0.35, 2), "line": " ".join(w[0] for w in ws), "words": [[w[0], round(w[1] - a, 2)] for w in ws], "shape": shape, "is": m})
    home().mkdir(parents=True, exist_ok=True)
    edits.write(f, L)
    doing.result(f"{len(L)} moments")
    return L


# ---- what can be measured ---------------------------------------------------------------------------------------------
def measure(pics: list[np.ndarray], sec: float, face: bool = False) -> dict | None:
    """fill: share of the picture with something in it. detail: share of edges. moves: how often something changes. still: longest stop, seconds. colour: share of strong colour. span: from dark to light."""
    import cv2
    if len(pics) < 6:
        return None
    down, across = pics[0].shape[0] // 20, pics[0].shape[1] // 20  # squares of 20 points
    keep = np.ones((down, across), bool)
    find = style._faces(20 * across, 20 * down) if face else None
    if find is not None:  # the speaker in the corner always moves and is no graphic
        for p in pics[::4]:
            _, L = find.detect(p)
            for q in L if L is not None else []:
                x, y, w, h = (float(v) for v in q[:4])
                keep[max(0, int((y - h) / 20)):int((y + 2.2 * h) / 20) + 1, max(0, int((x - w) / 20)):int((x + 2 * w) / 20) + 1] = False
    if keep.sum() < 50:
        return None
    cells = lambda a: a.reshape(down, 20, across, 20).transpose(0, 2, 1, 3).reshape(down, across, -1)
    fill, detail, colour, span, change = [], [], [], [], []
    before = None
    for p in pics:
        g = cv2.cvtColor(p, cv2.COLOR_BGR2GRAY).astype(np.float32)
        hsv = cv2.cvtColor(p, cv2.COLOR_BGR2HSV)
        fine = g - cv2.GaussianBlur(g, (0, 0), 9)  # without the slow light of the ground
        fill.append(float((cells(fine).std(2) > 5)[keep].mean()))
        detail.append(float((np.abs(cv2.Laplacian(g, cv2.CV_32F)) > 40).mean()))
        colour.append(float(((hsv[..., 1] > 120) & (hsv[..., 2] > 110)).mean()))
        span.append(float(np.percentile(g, 97) - np.percentile(g, 10)) / 255)
        if before is not None:
            change.append(float((np.abs(cells(g) - cells(before)).mean(2) > 4)[keep].mean()))
        before = g
    moved, dt = [c > 0.012 for c in change], sec / len(pics)
    run = most = 0
    for m in moved:
        run = 0 if m else run + 1
        most = max(most, run)
    half = len(pics) // 2
    return {k: round(float(v), 4) for k, v in {"fill": np.mean(fill[half:]), "detail": np.mean(detail[half:]), "moves": np.mean(moved), "still": most * dt, "colour": np.mean(colour), "span": np.mean(span)}.items()}


def usual(L: list[dict]) -> dict[str, list[float]]:
    """Between which values the videos the user likes lie: {what: [tenth, quarter, three quarters, nine tenths]}"""
    return {k: [round(float(q), 4) for q in np.percentile([m["is"][k] for m in L], [10, 25, 75, 90])] for k in L[0]["is"]} if L else {}


def yardsticks(L: list[dict]) -> dict[str, dict[str, list[float]]]:
    """Wide videos are measured against wide ones and upright ones against reels, as soon as there are enough of that shape to say what is usual."""
    by = {s: [m for m in L if m.get("shape", "wide") == s] for s in ("wide", "tall")}
    return {s: usual(q if len(q) >= 4 else L) for s, q in by.items()}


def like(m: dict | None, u: dict[str, list[float]]) -> float:
    """0 to 10: how much it measures like them. Inside their middle half is full marks."""
    if not m or not u:
        return 0.0
    out = []
    for k, (p10, p25, p75, p90) in u.items():
        off = max(p25 - m[k], m[k] - p75, 0)
        if k == "still":
            off = max(m[k] - p75, 0)  # less standing still is never a fault
        out.append(max(0.0, 1 - off / max(0.7 * (p90 - p10), 1e-3)))
    return round(10 * float(np.mean(out)), 2)


# ---- when it is enough ------------------------------------------------------------------------------------------------
def times(s: dict) -> dict[str, int]:
    """How often each moment was trained on. Counted by itself: the list of rounds only keeps the latest."""
    if s.get("times") is None:
        s["times"] = {}
        for r in s["practice"]:
            s["times"][r["id"]] = s["times"].get(r["id"], 0) + 1
    return s["times"]


def loops(s: dict, L: list[dict]) -> int:
    """One loop: every moment of a video trained on once. L: its moments."""
    t, base = times(s), (s["loops"].get(L[0]["video"]) or {}).get("base", {})
    return min(t.get(m["id"], 0) - base.get(m["id"], 0) for m in L)


def mark_of(s: dict, L: list[dict]) -> float | None:
    """The average of a video's latest loop."""
    ids = {m["id"] for m in L}
    q = [r["mark"] for r in s["practice"] if r["id"] in ids][-len(L):]
    return round(float(np.mean(q)), 2) if q else None


def finished(s: dict, L: list[dict]) -> bool:
    """As many loops as were asked for; by itself two when the mark is decent by then, else three, however it came out."""
    k = s["loops"].get(L[0]["video"]) or {}
    n, want = loops(s, L), k.get("want")
    if k.get("ended"):
        return True  # the user ended it
    return n >= want if want else n >= LOOPS or n >= 2 and (mark_of(s, L) or 0) >= DECENT


def usable(s: dict, creators: list[dict]) -> tuple[list[dict], list[dict]] | None:
    """(to train on, for the exam) of these videos, or None while something still has to be looked at."""
    A = [m for c in creators for m in edits.read(home() / f"{c['id']}.json") or []]
    if any(not (home() / f"{c['id']}.json").is_file() for c in creators) or any(m["id"] not in s["worth"] or s["worth"][m["id"]] >= 7 and m["id"] not in s["sense"] for m in A):
        return None
    return split([m for m in A if s["worth"][m["id"]] >= 7 and s["sense"][m["id"]]])


def by_video(L: list[dict]) -> dict[str, list[dict]]:
    out: dict[str, list[dict]] = {}
    for m in L:
        out.setdefault(m["video"], []).append(m)
    return out


def todo(creators: list[dict]) -> bool:
    """Is there a video whose loops are not done? Known without waking the AI."""
    s = state()
    q = usable(s, creators)
    if q is None:
        return True
    return len(q[1]) >= 3 and any(not finished(s, L) for L in by_video(q[0]).values())


def again(creators: list[dict], want: int | None = None) -> int:
    """Train again on these videos: their loops are counted from here."""
    s = state()
    t = times(s)
    for c in creators:
        L = edits.read(home() / f"{c['id']}.json") or []
        s["loops"][c["path"]] = {"base": {m["id"]: t.get(m["id"], 0) for m in L}, "want": want, "begun": mark_of(s, L) if L else None}
    save(s)
    return len(creators)


def end(creators: list[dict]) -> None:
    """No more loops on these videos. What was learned stays."""
    if creators:
        s = state()
        for c in creators:
            s["loops"].setdefault(c["path"], {})["ended"] = True
        save(s)


def table(creators: list[dict]) -> dict[str, dict]:
    """For the page: how far each video is. id -> {loops, want, finished, mark, begun, moments}"""
    s = state()
    ready = {c["id"] for c in creators if usable(s, [c]) is not None}  # one that is not looked at yet does not hide the others
    q = usable(s, [c for c in creators if c["id"] in ready])
    V = by_video(q[0]) if q else {}
    out = {}
    for c in creators:
        L, k = V.get(c["path"]), s["loops"].get(c["path"]) or {}
        out[c["id"]] = {"loops": loops(s, L), "want": k.get("want"), "finished": finished(s, L), "mark": mark_of(s, L), "begun": k.get("begun"), "moments": len(L)} if L else {"loops": 0, "want": k.get("want"), "finished": c["id"] in ready, "mark": None, "begun": None, "moments": 0}
    return out


def ahead(creators: list[dict], skip: set[str] = frozenset()) -> dict:
    """How far the training is: loops done and planned, videos finished, seconds left. left is None while a video still has to be looked at.
    skip: paths of videos that are not counted."""
    s = state()
    q, new = usable(s, creators), 0
    if q is None:  # a video that is not looked at yet counts with the fewest loops it can get
        known = [c for c in creators if usable(s, [c]) is not None]
        q, new = usable(s, known) or ([], []), len({c["path"] for c in creators} - {c["path"] for c in known} - skip)
    V = {k: L for k, L in by_video(q[0]).items() if k not in skip}
    done = of = ready = rounds = 0
    for L in V.values():
        n, want = loops(s, L), (s["loops"].get(L[0]["video"]) or {}).get("want")
        end = finished(s, L)
        plan = n if end else max(n + 1, want or (2 if (mark_of(s, L) or 0) >= DECENT else LOOPS))
        t, base = times(s), (s["loops"].get(L[0]["video"]) or {}).get("base", {})
        done, of, ready = done + n, of + plan, ready + end
        rounds += 0 if end else sum(max(0, plan - t.get(m["id"], 0) + base.get(m["id"], 0)) for m in L)
    return {"done": done, "of": of + 2 * new, "ready": ready, "all": len(V) + new, "left": None if new else round(rounds * each(s))}


def each(s: dict) -> float:
    """Seconds from one training round to the next, the exams between them included."""
    at = [time.mktime(time.strptime(r["at"], "%Y-%m-%d %H:%M")) for r in s["practice"][-40:]]
    gaps = [b - a for a, b in zip(at, at[1:]) if 0 <= b - a < 3600]
    return float(np.mean(gaps)) if len(gaps) >= 5 else 330.0


# ---- one design, and how it compares ----------------------------------------------------------------------------------
def draw(name: str, plan: dict, m: dict, folder: Path, hand_: dict | None = None) -> tuple[list[str], Path | None, dict | None]:
    import cv2
    from . import invent, motion
    p, shape = {**plan, "hand": hand() if hand_ is None else hand_}, m.get("shape", "wide")
    shot = motion.Shot("studio", {"plan": p, "words": m["words"], "corner": invent.corner("full", shape)}, round(m["b"] - m["a"], 2), shape, "full", False, motion.theme())
    faults, sheet = invent.look([(name, shot)], folder, more=24)[name]
    pics = [cv2.imread(str(folder / f"{name}.{k}.png")) for k in range(6, 30)] if sheet else []
    return faults, sheet, measure([cv2.resize(q, size_of(shape), interpolation=cv2.INTER_AREA) for q in pics if q is not None], m["b"] - m["a"])


def everything() -> list[dict]:
    return [m for f in sorted(home().glob("*.json")) if f.name not in ("state.json", "plans.json", "took.json") for m in edits.read(f) or []]


def near(folder: Path, name: str, sec: float) -> float | None:
    """How much a design that was just drawn (with 24 further pictures) measures like the videos the user likes. None while there are none."""
    import cv2
    s = state()["worth"]
    u = usual([m for m in everything() if s.get(m["id"], 10) >= 7 and m.get("shape", "wide") == "wide"])
    pics = [cv2.imread(str(folder / f"{name}.{k}.png")) for k in range(6, 30)] if u else []
    pics = [cv2.resize(q, (W, H), interpolation=cv2.INTER_AREA) for q in pics if q is not None]
    return like(measure(pics, sec), u) if len(pics) >= 6 else None


SIDE = {"type": "object", "additionalProperties": False, "required": ["idea", "composition", "finish"], "properties": {k: {"type": "integer", "minimum": 0, "maximum": 10} for k in ("idea", "composition", "finish")}}
COMPARE = {"type": "object", "additionalProperties": False, "required": ["first", "second", "better", "why"], "properties": {
    "first": SIDE, "second": SIDE, "better": {"type": "string", "enum": ["first", "second"]}, "why": {"type": "string", "maxLength": 260}}}
JUDGE = """You compare the motion graphics of two videos about the same spoken sentence. Each image shows six moments of one video, in reading order. Ignore a filmed person and the topic; judge only the added graphics and lettering.
Score both from 0 to 10, using the whole scale: idea (would a viewer understand the point without sound?), composition (is the picture filled, balanced, large enough to read?), finish (does it look made by a professional?).
why: one instruction for the designer of the WEAKER one, valid for any topic: what to do differently on screen. Never mention words, names, topics, brands or which image it was."""


def sheet_of(m: dict) -> Path:
    from .learn import _sheet
    f = home() / "sheets" / f"{m['id']}.jpg"
    if not f.is_file():
        d = m["b"] - m["a"]
        _sheet(Path(m["video"]), [m["a"] + d * k for k in (0.1, 0.27, 0.43, 0.58, 0.73, 0.88)], f)
    return f


def compare(b, m: dict, ours: Path, seed: int) -> dict:
    """Both without being told which is which, in an order left to chance."""
    flip = random.Random(f"{seed}{m['id']}").random() < 0.5
    pair = [ours, sheet_of(m)]
    got = b.ask(JUDGE, f'SPOKEN: "{m["line"]}"\nThe first image is the first video, the second image the second video.', schema=COMPARE, images=pair[::-1] if flip else pair, heat=0.1, most=420, seed=seed % 10000)
    us, them = (got["second"], got["first"]) if flip else (got["first"], got["second"])
    mark = lambda q: round((q["idea"] + q["composition"] + q["finish"]) / 3, 2)
    return {"us": mark(us), "them": mark(them), "won": (got["better"] == "second") == flip, "why": " ".join(got["why"].split())}


def attempt(b, m: dict, book: list[str], u: dict[str, dict], idea: str, folder: Path, name: str, seed: int) -> dict:
    """One design for one moment with the given rules, measured and compared."""
    from . import invent
    at = _run.get("done", 0)
    doing.say("Designing a moment from a video you like, without looking at it", idea)
    try:
        plan = invent.sketch(b, m["line"], round(m["b"] - m["a"], 2), idea, book, seed, m.get("shape", "wide"))
    except ValueError:
        tick(to=at + 3)
        return {"mark": 0.0, "like": 0.0, "us": 0.0, "them": 0.0, "won": False, "why": "", "faults": ["the plan was too long"], "plan": None, "sheet": None}
    bad = invent.faults(plan, m["line"])
    tick()
    seen, sheet, is_ = draw(name, plan, m, folder)
    bad += [f for f in seen if "nothing happens" not in f]
    tick()
    if not sheet:
        tick(to=at + 3)
        return {"mark": 0.0, "like": 0.0, "us": 0.0, "them": 0.0, "won": False, "why": "", "faults": bad, "plan": plan, "sheet": None}
    doing.say("Comparing it with theirs", "without being told which is which")
    c = compare(b, m, sheet, seed)
    tick(to=at + 3)
    near = like(is_, u[m.get("shape", "wide")])
    mark = round(max(0.0, 0.45 * near + 0.55 * c["us"] - 0.5 * min(4, len(bad))), 2)
    doing.result(f"{mark} out of 10; like theirs {near}, ours {c['us']}, theirs {c['them']}")
    return {"mark": mark, "like": near, **c, "faults": bad, "plan": plan, "sheet": str(sheet), "is": is_}


# ---- training -----------------------------------------------------------------------------------------------------------
def spelled(b, name: str) -> list[dict]:
    """The moments of one video, their words in English letters as in the user's own videos. Done once."""
    from . import hinglish, listen
    f = home() / f"{name}.json"
    L = edits.read(f) or []
    if any(listen.hindi(w) for m in L for w, _ in m["words"]):
        for m in L:
            W_ = hinglish.roman(b, [listen.Said(w, t, t + 0.2, 1.0) for w, t in m["words"]])
            m["words"], m["line"] = [[w.text, round(w.a, 2)] for w in W_], " ".join(w.text for w in W_)
        edits.write(f, L)
    return L


def worth(b, s: dict, m: dict) -> bool:
    """Is this moment worth learning from? A meme or a plain photo on screen is no yardstick. Graded once."""
    if m["id"] not in s["worth"]:
        doing.say("Checking whether a moment is worth learning from", m["line"][:120])
        q = b.ask("You are a strict motion design teacher. You see six moments of one video, in reading order. Judge the ADDED graphics and lettering only, not a filmed person.",
                  "designed: is it a designed animated graphic (cards, screens, diagrams, numbers, lettering) rather than a meme, a photo, a plain screen recording or film footage? quality: how professional does it look, 0 to 10?",
                  schema={"type": "object", "additionalProperties": False, "required": ["designed", "quality"], "properties": {"designed": {"type": "boolean"}, "quality": {"type": "integer", "minimum": 0, "maximum": 10}}}, images=[sheet_of(m)], heat=0.1, most=60)
        s["worth"][m["id"]] = q["quality"] if q["designed"] else 0
        save(s)
    if s["worth"][m["id"]] < 7:
        return False
    if m["id"] not in s["sense"]:  # what was misheard cannot be designed for
        q = b.ask("You read one sentence that a machine wrote down from a video in English, Hindi or both (Hindi in English letters).", f'"{m["line"]}"\nmeaning: what does the speaker say, in simple English? clear: can the meaning be understood well enough to draw a picture for it? A sentence full of wrong or senseless words is not clear.',
                  schema={"type": "object", "additionalProperties": False, "required": ["meaning", "clear"], "properties": {"meaning": {"type": "string", "maxLength": 200}, "clear": {"type": "boolean"}}}, heat=0.1, most=120)
        s["sense"][m["id"]] = q["clear"]
        save(s)
    return s["sense"][m["id"]]


def split(L: list[dict]) -> tuple[list[dict], list[dict]]:
    """(to practise on, for the exam). The exam moments are never practised on, and come from as many videos as possible."""
    by: dict[str, list[dict]] = {}
    for m in L:
        by.setdefault(m["video"], []).append(m)
    exam: list[dict] = []
    k = 0
    while len(exam) < min(EXAM, len(L) // 3) and k < EACH:
        for q in by.values():
            if len(q) > 2 * k + 1 and len(exam) < EXAM:
                exam.append(q[2 * k + 1])
        k += 1
    ids = {m["id"] for m in exam}
    return [m for m in L if m["id"] not in ids], exam


def idea_for(b, s: dict, m: dict) -> str:
    """The exam always asks for the same idea, so that only the rules make the difference."""
    from . import invent
    if m["id"] not in s["ideas"]:
        doing.say("Thinking of an idea for an exam moment")
        s["ideas"][m["id"]] = invent.think(b, m["line"])["ideas"][0]
        save(s)
    return s["ideas"][m["id"]]


def sit(b, s: dict, exam: list[dict], book: list[str], u: dict, name: str) -> list[dict]:
    out = []
    for i, m in enumerate(exam):
        doing.source(source_of(m))
        doing.say(f"Exam, moment {i + 1} of {len(exam)}")
        tick(f"{'Rules as they are' if name == 'base' else 'With the change'}, moment {i + 1} of {len(exam)}", to=_run.get("done", 0))
        r = attempt(b, m, book, u, idea_for(b, s, m), home() / "exam" / name, f"{name}-{i}", 100 + i)
        out.append({k: r[k] for k in ("mark", "like", "us", "them", "won", "sheet")} | {"id": m["id"], "faults": len(r["faults"])})
    return out


def mean(L: list[dict], k: str = "mark") -> float:
    return round(float(np.mean([r[k] for r in L])), 2) if L else 0.0


NEW = {"type": "object", "additionalProperties": False, "required": ["rule"], "properties": {"rule": {"type": "string", "maxLength": 200}}}


def candidate(b, s: dict) -> str:
    """From what the others did better lately: the one rule that would help most and is not in the book yet."""
    from .learn import sentences
    got = b.ask("You are a motion design teacher. The designer only decides what is on screen, what it contains and what happens on which word; sizes, fonts, colours and movement are done by an engine.",
                "WHAT OTHERS DID BETTER LATELY:\n- " + "\n- ".join(s["trial"][-9:]) + "\n\nRULES THE DESIGNER ALREADY HAS:\n- " + "\n- ".join(s["rules"]) +
                ("\n\nTRIED WITHOUT SUCCESS, do not repeat:\n- " + "\n- ".join(s["refused"][-6:]) if s["refused"] else "") +
                "\n\nWrite the ONE new rule that would help most and that this designer can follow: a plain sentence of 8 to 25 words ending with a full stop, valid for any topic.", schema=NEW, heat=0.7, most=120)["rule"]
    L = sentences([got])
    return L[0] if L and L[0] not in s["rules"] else ""


def source_of(m: dict) -> str:
    """The video a moment was taken from, as the page names it."""
    from . import shelf
    return next((shelf.called(c) for c in [*shelf.REELS.items(), *shelf.CREATORS.items()] if c["path"] == m["video"]), "")


def practise(b, s: dict, L: list[dict], u: dict) -> dict:
    from . import invent, learn
    pick = random.Random(f"{s['turn']}{time.time()}")
    t, base = times(s), {k: v for q in s["loops"].values() for k, v in q["base"].items()}
    had = lambda m: t.get(m["id"], 0) - base.get(m["id"], 0)
    fewest = min(map(had, L))
    m = pick.choice([m for m in L if had(m) == fewest])
    doing.source(source_of(m))
    doing.say("Thinking of ideas for a moment", m["line"][:120])
    idea = pick.choice(invent.think(b, m["line"])["ideas"])
    tick("Designing, drawing and comparing")
    k = len(s["practice"]) % 40
    r = attempt(b, m, s["rules"], u, idea, home() / "practice", f"p{k}", pick.randrange(10 ** 6))
    learn.mistakes(r["faults"])
    if r["why"] and not r["won"]:
        s["trial"] = [*s["trial"], r["why"]][-24:]
    t[m["id"]] = t.get(m["id"], 0) + 1
    s["practice"].append({"at": time.strftime("%Y-%m-%d %H:%M"), "id": m["id"], **{q: r[q] for q in ("mark", "like", "us", "them", "won", "sheet")}, "theirs": str(sheet_of(m)), "faults": len(r["faults"])})
    return r


def examine(b, s: dict, exam: list[dict], u: dict) -> dict:
    """A new rule, or the book without one of its old ones, against the book as it is."""
    doing.source()
    fresh = not s["base"] or s["base"].get("engine") != engine() or s["base"]["rules"] != s["rules"] or [r["id"] for r in s["base"]["L"]] != [m["id"] for m in exam]
    begin("exam", 1 + 3 * len(exam) * (2 if fresh else 1))
    if fresh:
        doing.say("Sitting the exam with the rules as they are")
        L = sit(b, s, exam, s["rules"], u, "base")
        s["base"] = {"rules": list(s["rules"]), "L": L, "engine": engine()}
        s["exams"].append({"at": time.strftime("%Y-%m-%d %H:%M"), "what": "start" if not s["exams"] else "again", "rule": "", "mark": mean(L), "was": mean(L), "like": mean(L, "like"), "us": mean(L, "us"), "them": mean(L, "them"), "kept": True})
        save(s)
    n = sum(e["what"] in ("new", "without") for e in s["exams"])
    out = n % 4 == 3 or len(s["rules"]) >= MOST
    if out:
        rule = s["rules"][n // 4 % len(s["rules"])]
        book = [r for r in s["rules"] if r != rule]
    else:
        rule = candidate(b, s) if s["trial"] else ""
        if not rule:
            return {}
        book = [*s["rules"], rule]
    doing.source()
    doing.say("Trying the rules without an old one" if out else "Trying a new rule", rule)
    tick()
    if _run:
        _run["title"] = f"Exam {'without an old rule' if out else 'for a new rule'}: {rule}"
    L = sit(b, s, exam, book, u, "trial")
    doing.source()
    was, now = mean(s["base"]["L"]), mean(L)
    up = sum(a["mark"] > q["mark"] for a, q in zip(L, s["base"]["L"]))
    kept = now >= was if out else now >= was + BETTER and up * 2 >= len(L)  # a rule that does not help has no place in the book
    e = {"at": time.strftime("%Y-%m-%d %H:%M"), "what": "without" if out else "new", "rule": rule, "mark": now, "was": was, "like": mean(L, "like"), "us": mean(L, "us"), "them": mean(L, "them"), "kept": kept}
    s["exams"].append(e)
    if kept:
        s["rules"], s["base"] = book, {"rules": list(book), "engine": engine(), "L": [q | {"sheet": None} for q in L]}
    elif not out:
        s["refused"].append(rule)
    s["trial"] = s["trial"][-6:]
    doing.result(f"{'kept' if kept else 'not kept'}: {now} instead of {was}")
    return e


def step(b, creators: list[dict]) -> str:
    """One piece of training; everything is written down after each, so it can stop at any moment."""
    A = [m for c in creators for m in spelled(b, c["id"])]
    s = state()
    A = [m for m in A if worth(b, s, m)]
    L, exam = split(A)
    if len(exam) < 3:
        return ""
    L = [m for q in by_video(L).values() if not finished(s, q) for m in q]
    if not L:
        return ""  # every video has had its loops
    u = yardsticks(A)
    what = "exam" if s["turn"] % (TRIALS + 1) == TRIALS else "practice"
    if what == "practice":
        begin("practice", title=f"Training round {s['turn'] % (TRIALS + 1) + 1} of {TRIALS}")
        tick("Thinking of ideas", to=0)
        r = practise(b, s, L, u)
        if r["plan"] and not r["faults"]:
            m = next(q for q in L if q["id"] == s["practice"][-1]["id"])
            f = home() / "plans.json"
            edits.write(f, [*(edits.read(f) or []), {"m": m["id"], "plan": r["plan"]}][-24:])
    else:
        examine(b, s, exam, u)
    s["turn"] += 1  # only now: a piece that was interrupted is done again
    save(s)
    finish()
    return what


def public(steps: int = 0) -> dict:
    s = state()
    P, E = s["practice"], s["exams"]
    part = max(4, min(12, len(P) // 3))
    last = next((p for p in reversed(P) if p["sheet"] and Path(p["sheet"]).is_file()), None)
    return {"progress": progress(s["turn"], steps), "moments": len(everything()), "rounds": len(P), "rules": s["rules"], "hand": s["hand"],
            "marks": [{"mark": e["mark"], "kept": e["kept"]} for e in E if e["kept"]], "exams": [{k: e[k] for k in ("at", "what", "rule", "mark", "was", "kept", "us", "them")} for e in E[-12:]][::-1], "sat": len(E),
            "hands": sum(h["kept"] for h in s.get("hands", [])), "first": mean(P[:part]) if len(P) >= 2 * part else None, "now": mean(P[-part:]) if len(P) >= 2 * part else None,
            "won": sum(p["won"] for p in P[-20:]), "of": len(P[-20:]), "last": last and {"mark": last["mark"], "us": last["us"], "them": last["them"], "at": last["at"]}}


def picture(which: str) -> Path | None:
    """The latest pair: ours or theirs."""
    last = next((p for p in reversed(state()["practice"]) if p["sheet"] and Path(p["sheet"]).is_file()), None)
    return Path(last["sheet" if which == "ours" else "theirs"]) if last else None
