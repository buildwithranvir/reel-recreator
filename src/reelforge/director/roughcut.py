"""From what was said to what stays: dead air, "um"s, stumbles and repeated takes go, the best take of every line stays.

Taking out something that was meant is worse than leaving something in. Whatever is not certain stays, and is listed in `unsure`.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field, replace

from rapidfuzz import fuzz

from .listen import Heard, Said

UM = {"um", "umm", "ummm", "uh", "uhh", "uhm", "erm", "er", "hmm", "hm", "mhm", "mm", "ah", "eh"}
TWICE = {"very", "really", "no", "yes", "so", "many", "bye", "ha", "had", "that", "much", "again", "way", "more", "never", "far", "blah", "wait", "please", "now", "go", "long"}  # said twice on purpose
NUMBER = {"one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "first", "second", "third", "fourth", "fifth", "last", "next", "not", "never", "no"}
PAUSE = 0.6  # a longer silence ends a line
# nobody ends a sentence on these: when a long silence follows, the speaker gave up and began again
DANGLING = {"the", "a", "an", "to", "of", "and", "because", "that", "with", "for", "my", "your", "is", "are", "but", "कि", "और", "क्योंकि", "लेकिन", "जो", "का", "की", "के", "को", "में", "से", "तो"}
AIR = 0.32  # longer silences inside the video are shortened to about this


def plain(w: str) -> str:
    return re.sub(r"[^\w'\u0900-\u0963\u0966-\u097f]", "", w.lower())  # the vowel signs of Hindi belong to the word


@dataclass
class Line:
    clip: int
    words: list[Said]
    cut: list[Said] = field(default_factory=list)  # "um"s and stumbles taken out of it
    take: int = -1  # lines with the same number say the same thing
    keep: bool = True
    why: str = ""
    score: float = 0

    @property
    def text(self) -> str:
        return " ".join(w.text for w in self.words)

    @property
    def id(self) -> str:
        return self.words[0].id

    @property
    def keys(self) -> list[str]:
        return [k for k in (plain(w.text) for w in self.words) if k]

    @property
    def a(self) -> float:
        return self.words[0].a

    @property
    def b(self) -> float:
        return self.words[-1].b

    @property
    def whole(self) -> bool:
        return bool(re.search(r"[.!?…।][\"')]*$", self.words[-1].text)) and not self.words[-1].text.endswith(("...", "…"))


@dataclass
class Piece:
    clip: int
    a: float
    b: float
    text: str


@dataclass
class Cut:
    lines: list[Line]  # all of them, in the order of the video; `keep` tells which are in it
    pieces: list[Piece]
    unsure: list[str]


def lines_of(clip: int, h: Heard) -> list[Line]:
    out: list[list[Said]] = [[]]
    for i, w in enumerate(h.words):
        out[-1].append(w)
        nxt = h.words[i + 1] if i + 1 < len(h.words) else None
        if nxt and (nxt.a - w.b > (PAUSE if not w.text.endswith(",") else 1.0) or re.search(r"[.!?।][\"')]*$", w.text)):
            out.append([])
    return [Line(clip, x) for x in out if x]


def clean(line: Line) -> None:
    """Takes "um"s, and words said twice by accident, out of a line."""
    W = line.words
    keep = [w for w in W if plain(w.text) not in UM]
    line.cut += [w for w in W if plain(w.text) in UM]
    again = True
    while again:
        again = False
        K = [plain(w.text) for w in keep]
        for n in range(min(6, len(K) // 2), 0, -1):  # "a token is, a token is a small piece": the first one goes
            for i in range(len(K) - 2 * n + 1):
                if K[i:i + n] == K[i + n:i + 2 * n] and not (n == 1 and (K[i] in TWICE or K[i].isdigit())):
                    line.cut += keep[i:i + n]
                    del keep[i:i + n]
                    again = True
                    break
            if again:
                break
    line.words = keep


def same(x: list[str], y: list[str]) -> tuple[float, list[tuple[str, str]]]:
    """(how alike two lines are 0..1, which words were swapped for others)"""
    eq = lambda p, q: p == q or (min(len(p), len(q)) > 3 and fuzz.ratio(p, q) >= 80)
    n, m = len(x), len(y)
    D = [[i + j if not i * j else 0 for j in range(m + 1)] for i in range(n + 1)]
    for i in range(1, n + 1):
        for j in range(1, m + 1):
            D[i][j] = min(D[i - 1][j - 1] + (0 if eq(x[i - 1], y[j - 1]) else 1), D[i - 1][j] + 1, D[i][j - 1] + 1)
    swaps, i, j = [], n, m
    while i and j:
        if D[i][j] == D[i - 1][j - 1] + (0 if eq(x[i - 1], y[j - 1]) else 1):
            if not eq(x[i - 1], y[j - 1]):
                swaps.append((x[i - 1], y[j - 1]))
            i, j = i - 1, j - 1
        elif D[i][j] == D[i - 1][j] + 1:
            i -= 1
        else:
            j -= 1
    return 1 - D[n][m] / max(n, m, 1), swaps


def hasty(p: Line) -> bool:
    """A single word that is a sentence of its own."""
    return p.text.endswith("!") or p.keys[0] in {"yes", "no", "okay", "ok", "right", "well", "first", "second", "third", "simple", "why", "how", "but", "and"}


def restarts(L: list[Line]) -> None:
    """"First of all it, it ... it reads the PDF": what the next line says again is taken off the end of the one before."""
    for p, q in zip(L, L[1:]):
        x, y = p.keys, q.keys
        if p.clip != q.clip or p.whole or q.a - p.b > 6 or len(x) < 3:
            continue
        for n, more in sorted(((n, m) for n in range(1, min(10, len(x), len(y) - 1) + 1) for m in range(3)), key=lambda q: (-q[0], q[1])):
            # more: up to two words that were still said before giving up ("firstly, Ollama, which ... firstly, Ollama")
            if n + more <= len(x) and x[len(x) - n - more:len(x) - more] == y[:n] and (n > 1 or not more and x[-1] not in TWICE):
                k = len(p.words) - n - more
                p.cut += p.words[k:]
                p.words = p.words[:k]
                break


def falls_back(x: list[str], y: list[str]) -> bool:
    """"Better on my page Opus 5, better ... So, better on my page Opus 5.6 is": the first try already fell back to its own beginning, and the second says it whole."""
    n = next((n for n in range(min(4, len(x) // 2), 1, -1) if x[-n:] == x[:n]), 0)
    x = x[:-n] if n else x
    if len(x) < 4:
        return False
    for o in range(3):  # a small word may stand before the second try
        z = y[o:o + len(x)]
        if len(z) < len(x) or len(y) - o <= len(x) and not n:
            continue
        if z[-1].startswith(x[-1]):  # "5" was going to be "5.6"
            z = [*z[:-1], x[-1]]
        k, swaps = same(x, z)
        if x[:2] == z[:2] and k >= (0.8 if n else 0.99) and not any(a in NUMBER or b in NUMBER or a[0].isdigit() or b[0].isdigit() for a, b in swaps):
            return True
    return False


def repeat(p: Line, q: Line) -> str:
    """Is q another try at p? "yes", "start" (p broke off and q says it whole), "maybe" or "" """
    x, y = p.keys, q.keys
    near = p.clip == q.clip and q.a - p.b < 8
    if near and x == y and 2 <= len(x) <= 3 and p.whole and q.whole:  # "Firstly, Ollama. Firstly, Ollama."
        return "yes"
    if near and len(x) == 1 and len(y) >= 4 and x[0] == y[0] and x[0] not in TWICE and not hasty(p):  # "Which? ... Which you can download"
        return "start"
    if len(x) < 2 or len(y) < 2:
        return ""
    if len(x) < len(y) and not p.whole:
        k, swaps = same(x, y[:len(x)])
        if k >= 0.99 or (len(x) >= 4 and k >= 0.8 and x[:2] == y[:2] and not any(a in NUMBER or b in NUMBER for a, b in swaps)):
            return "start"
    if near and not p.whole and falls_back(x, y):
        return "start"
    if min(len(x), len(y)) < 4:
        return ""
    k, swaps = same(x, y)
    turns = lambda K: sorted(w for w in K if w in NUMBER or w[0].isdigit() or w.endswith("n't"))
    if turns(x) != turns(y):
        return ""  # "mistake number one…", "mistake number two…"; "it is good…", "it is not good…"
    if k >= 0.99 or (k >= 0.72 and len(swaps) <= 0.12 * max(len(x), len(y))) or (k >= 0.8 and len(x) >= 8 and x[:3] == y[:3]):
        return "yes"
    return "maybe" if k >= 0.7 and x[:2] == y[:2] else ""


def rate(line: Line, h: Heard, usual: float) -> float:
    """How good a take is, 0..100: complete, without stumbles, clearly spoken, at the usual pace, loud enough."""
    gaps = sum(max(0.0, q.a - p.b - 0.3) for p, q in zip(line.words, line.words[1:]))
    pace = len(line.words) / max(0.3, line.b - line.a)
    talk = h.level(line.a, line.b)
    s = 100 if line.whole else 55
    s -= 9 * len(line.cut) + 14 * gaps
    s -= 60 * (1 - sum(w.sure for w in line.words) / len(line.words))
    s -= 25 * min(1.0, abs(pace / usual - 1))
    s -= 1.2 * max(0.0, 25 - (float(talk.max()) - h.floor)) if len(talk) else 40
    return round(max(0.0, s), 1)


def edges(h: Heard, first: Said, last: Said, before: float, after: float) -> tuple[float, float]:
    """Where to cut around words so that no sound of them is lost. before/after: where the neighbours that go stop and start."""
    a0, b0 = max(before, first.a - 0.3, 0), min(after, last.b + 0.45, h.seconds)
    a = first.a
    while a > a0 and float(h.level(a - 0.03, a).max()) > h.quiet:  # the word may start before the time that was written down
        a -= 0.01
    b = last.b
    while b < b0 and float(h.level(b, b + 0.03).max()) > h.quiet:
        b += 0.01
    return max(a0, a - 0.06), min(b0, b + 0.1)


def parts(x: Line, most: int = 14, least: int = 4) -> list[Line]:
    """A long line in its thoughts, divided at commas, so that one of them can be taken out by itself."""
    if len(x.words) <= most:
        return [x]
    runs: list[list[Said]] = [[]]
    for i, w in enumerate(x.words):
        runs[-1].append(w)
        if re.search(r"[,;:.!?।]$", w.text) and len(runs[-1]) >= least and len(x.words) - i - 1 >= least:
            runs.append([])
    if len(runs) == 1:
        return [x]
    out = []
    for i, r in enumerate(runs):
        z = runs[i + 1][0].a if i + 1 < len(runs) else 1e9
        out.append(replace(x, words=r, cut=[w for w in x.cut if (i == 0 or w.a >= r[0].a) and w.a < z]))
    return out


def whole(L: list[Line]) -> list[Line]:
    """The lines that stay; thoughts of one line that both stay are one again, so that no cut comes between them."""
    out: list[Line] = []
    last = None
    for x in L:
        if x.keep and out and last is not None and last.keep and last.take == x.take and last.clip == x.clip and last.a < x.a:
            out[-1] = replace(out[-1], words=out[-1].words + x.words, cut=out[-1].cut + x.cut)
        elif x.keep:
            out.append(x)
        last = x
    return out


def rough(clips: list[Heard], keep: dict[str, bool] | None = None) -> Cut:
    """keep: what the user decided about a line, by its id. It counts more than anything found out here."""
    for i, h in enumerate(clips):  # every word gets a name of its own, also when two begin at the same moment
        there: set[str] = set()
        for w in h.words:
            w.id = f"{i}:{w.a}"
            while w.id in there:
                w.id += "+"
            there.add(w.id)
    L = [x for i, h in enumerate(clips) for x in lines_of(i, h)]
    unsure: list[str] = []
    for x in L:
        clean(x)
    L = [x for x in L if x.words]
    restarts(L)
    L = [x for x in L if x.words]
    if not L:
        return Cut([], [], [])
    paces = sorted(len(x.words) / max(0.3, x.b - x.a) for x in L)
    usual = paces[len(paces) // 2]
    # ---- which lines are tries at the same thing
    for i, x in enumerate(L):
        x.take = i
        x.score = rate(x, clips[x.clip], usual)
    for j, q in enumerate(L):
        for i in range(j - 1, -1, -1):
            p = L[i]
            if p.clip == q.clip and (j - i > 14 or q.a - p.b > 120):
                break  # so far apart it is said again on purpose
            r = repeat(p, q)
            if r == "start" and j - i > 3:
                r = ""
            if r in ("yes", "start"):
                old = q.take
                for z in L:
                    if z.take == old:
                        z.take = p.take
                if r == "start":
                    p.score = min(p.score, 5.0)
                    p.why = "broke off and said it again"
            elif r == "maybe":
                unsure.append(f'Maybe the same line twice: "{p.text}" / "{q.text}"')
    groups: dict[int, list[Line]] = {}
    for x in L:
        groups.setdefault(x.take, []).append(x)
    for g in groups.values():
        most = max(len(x.words) for x in g)
        for x in g:
            x.score = round(x.score * len(x.words) / most, 1)  # half a line never beats a whole one
        best = max(g, key=lambda x: (x.score + 2.0 * g.index(x)))  # equally good: the later one, people stop when they are happy
        for x in g:
            x.keep = x is best
            if not x.keep:
                x.why = x.why or f"a better take of this line is used ({best.score:.0f} against {x.score:.0f})"
        if not best.whole and len(g) > 1:
            unsure.append(f'No complete take: "{best.text}"')
    for i, x in enumerate(L):  # began something and gave up: silence follows, and then something else
        nxt = next((y for y in L[i + 1:] if y.clip == x.clip), None)
        if x.keep and len(x.words) >= 2 and plain(x.words[-1].text) in DANGLING and not x.whole and (nxt is None or nxt.a - x.b > 2.0):
            if len(x.words) >= 8:  # a whole thought with a loose end: only the end goes
                while len(x.words) > 5 and plain(x.words[-1].text) in DANGLING:
                    x.cut.append(x.words.pop())
            else:
                x.keep, x.why = False, "broke off"
                unsure.append(f'Left out, because it breaks off: "{x.text}"')
    L.sort(key=lambda x: (min(L_.clip * 1e6 + L_.a for L_ in groups[x.take]), x.clip, x.a))
    L = [y for x in L for y in parts(x)]
    for x in L:
        if (mine := (keep or {}).get(x.id)) is not None and mine != x.keep:
            x.keep, x.why = mine, "" if mine else "you took it out"
    # ---- the pieces of film
    pieces: list[Piece] = []
    for x in whole(L):
        if not x.keep:
            continue
        h = clips[x.clip]
        gone = sorted((w for w in h.words if w not in x.words), key=lambda w: w.a)
        runs: list[list[Said]] = [[x.words[0]]]
        for p, q in zip(x.words, x.words[1:]):
            out = [w for w in x.cut if p.b - 0.01 <= w.a < q.a]
            if out and max(h.quietest(p.b - 0.05, out[0].a + 0.08)[1], h.quietest(out[-1].b - 0.08, q.a + 0.05)[1]) > h.quiet:
                unsure.append(f'"{" ".join(w.text for w in out)}" stays: it runs into the words around it in "{x.text}"')
                out = []
            if out or q.a - p.b > PAUSE:
                runs.append([q])
            else:
                runs[-1].append(q)
        for r in runs:
            before = max((w.b for w in gone if w.b <= r[0].a + 0.05), default=0.0)
            after = min((w.a for w in gone if w.a >= r[-1].b - 0.05), default=h.seconds)
            a, b = edges(h, r[0], r[-1], min(before, r[0].a), max(after, r[-1].b))
            t = " ".join(w.text for w in r)
            if pieces and pieces[-1].clip == x.clip and 0 <= a - pieces[-1].b < AIR - 0.1:
                pieces[-1].b, pieces[-1].text = b, pieces[-1].text + " " + t
            elif pieces and pieces[-1].clip == x.clip and -0.3 < a - pieces[-1].b < 0:
                m = h.quietest(a, pieces[-1].b)[0]
                pieces[-1].b = m
                pieces.append(Piece(x.clip, m, b, t))
            else:
                pieces.append(Piece(x.clip, a, b, t))
    return Cut(L, [Piece(p.clip, round(p.a, 3), round(p.b, 3), p.text) for p in pieces], unsure)
