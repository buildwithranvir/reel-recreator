"""Decides what is on screen at every moment of the cut video: the face, or a graphic that explains what is being said."""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field

from . import doing
from .listen import Heard, Said
from .roughcut import Cut

log = logging.getLogger(__name__)
FACE_FIRST = 2.2   # seconds the video opens on the face
FACE_BETWEEN = 2.6  # and at least this much face between two graphics
SHORT, LONG = 3.6, 12.0  # how long one graphic may be


@dataclass
class Sentence:
    words: list[Said]  # times in the finished video

    @property
    def text(self) -> str:
        return " ".join(w.text for w in self.words)

    @property
    def a(self) -> float:
        return self.words[0].a

    @property
    def b(self) -> float:
        return self.words[-1].b


@dataclass
class Moment:
    a: float
    b: float
    text: str
    words: list[Said] = field(default_factory=list)


def spoken(cut: Cut, clips: list[Heard]) -> list[Said]:
    """Every word that stayed, at its time in the finished video."""
    kept = {id(w) for x in cut.lines if x.keep for w in x.words}
    out, t = [], 0.0
    for p in cut.pieces:
        out += [Said(w.text, round(max(0.0, w.a - p.a) + t, 3), round(min(w.b, p.b) - p.a + t, 3), w.sure, w.id) for w in clips[p.clip].words
                if id(w) in kept and (w.a + w.b) / 2 >= p.a and (w.a + w.b) / 2 < p.b]
        t += p.b - p.a
    return out


TURN = {"but", "and", "so", "because", "then", "now", "just", "लेकिन", "क्योंकि", "तो", "और", "इसलिए", "जिससे", "जिसमें", "मगर", "फिर"}


def sentences(words: list[Said], most: int = 22) -> list[Sentence]:
    """Up to a full stop or a real silence. Speech without marks is divided where a new thought begins, not after a number of words."""
    raw: list[list[Said]] = [[]]
    for i, w in enumerate(words):
        raw[-1].append(w)
        if re.search(r"[.!?।][\"')]*$", w.text) or i + 1 < len(words) and words[i + 1].a - w.b > 1.2:
            raw.append([])

    def split(q: list[Said]) -> list[list[Said]]:
        if len(q) <= most:
            return [q]
        def turn(i: int) -> float:
            w = re.sub(r"\W+$", "", q[i].text)
            # a capital in the middle of a line is where the ears heard a new sentence begin
            return (q[i].a - q[i - 1].b) * 2 + (0.9 if w.lower() in TURN else 0) + (0.7 if w[:1].isupper() and w[1:].islower() and w != "I" else 0) + (0.4 if q[i - 1].text.endswith(",") else 0) - abs(i / len(q) - 0.5) * 0.8
        k = max(range(4, len(q) - 3), key=turn)
        return [*split(q[:k]), *split(q[k:])]

    return [Sentence(x) for q in raw if q for x in split(q)]


CHOOSE = """You edit videos about AI for YouTube. You get the script, one numbered sentence per line. Choose the moments where an animated graphic helps the viewer to understand or remember more than the speaker's face does.
Good moments: how something works, a comparison, a list, a cause and its effect, a number, a process, an image the speaker uses ("like a desk"), a mistake and its fix.
Keep the face for: the first sentence, opinions, jokes, feelings, greetings, asking to subscribe, moving on to the next topic.
A moment is one sentence, or two or three in a row that explain one idea. Give the first and the last number of each, and how much a graphic helps there (1 to 10).
how: "full" when the graphic needs the whole picture (a process, a comparison, several things). "beside" when a small one floating next to the speaker is better, so that the viewer keeps seeing the face: a name, a number, a tool, a short list, a question, one thing that changes. Use both, and choose many moments: a good video shows something new every few seconds."""


def rules(S: list[Sentence]) -> list[tuple[int, int, float]]:
    """Without the AI: sentences that explain, compare or count."""
    hint = re.compile(r"\b(because|means|like a|instead|than|every|first|second|third|when|if|then|before|after|between|percent|times|\d+)\b", re.I)
    return [(i, i, float(min(10, 2 + 2 * len(hint.findall(s.text))))) for i, s in enumerate(S) if hint.search(s.text)]


def choose(b, S: list[Sentence], story: str = "", more: str = "") -> list[tuple]:
    """(first, last, how much it helps, full or beside), asked in parts so that a long script fits."""
    if b is None:
        return rules(S)
    out: list[tuple[int, int, float]] = []
    for at in range(0, len(S), 40):
        part = S[at:at + 40]
        doing.say("Choosing the sentences that need a graphic", f"sentences {at + 1} to {at + len(part)} of {len(S)}")
        n = {"type": "integer", "minimum": at + 1, "maximum": at + len(part)}
        form = {"type": "object", "additionalProperties": False, "required": ["moments"], "properties": {"moments": {"type": "array", "maxItems": 20, "items": {
            "type": "object", "additionalProperties": False, "required": ["first", "last", "helps", "how"], "properties": {"first": n, "last": n, "helps": {"type": "integer", "minimum": 1, "maximum": 10}, "how": {"enum": ["full", "beside"]}}}}}}
        try:
            got = b.ask(CHOOSE + more, (f"THE VIDEO: {story}\n" if story else "") + "\n".join(f"{at + i + 1}. {s.text}" for i, s in enumerate(part)), schema=form, heat=0.3, most=900)
            out += [(q["first"] - 1, max(q["first"], q["last"]) - 1, float(q["helps"]), q.get("how", "full")) for q in got["moments"]]
        except (ValueError, KeyError, OSError) as e:
            log.warning("the AI could not choose the moments (%s); using rules", e)
            out += [(i + at, j + at, h) for i, j, h in rules(part)]
    return out


OPENS = 3.0  # by then something has to be on screen: the creators the user likes start within one to four seconds
BARE = 7.0  # no longer than this is only the face to be seen
BESIDE = (2.4, 9.0)  # how long a graphic floats beside the speaker


def asides(S: list[Sentence], wanted: list[tuple], there: list[Moment], share: float, total: float) -> list[Moment]:
    """Moments for graphics that float beside the speaker, in what the full ones left over: the ones asked for first, then whatever explains something."""
    out: list[Moment] = []
    room = share * total
    early = [] if any(m.a < OPENS for m in there) else [(i, i, 20 - i) for i, s in enumerate(S[:3]) if s.a < OPENS]  # the opening must not be bare: the speaker stays in view, so it is no loss
    L = early + [(i, min(j, len(S) - 1), h + (4 if how == "beside" else 0)) for i, j, h, how in (q if len(q) > 3 else (*q, "full") for q in wanted)]
    L += [(i, i, h / 3) for i, _, h in rules(S)] + [(i, i, 0.1) for i in range(len(S))]
    L = sorted(L, key=lambda q: -q[2])
    for n, (i, j, _) in enumerate([*L, *L]):  # the second time round only where it would stay bare for long
        while j > i and S[j].b - S[i].a > BESIDE[1]:
            j -= 1
        while S[j].b - S[i].a < BESIDE[0] and j + 1 < len(S) and S[j + 1].b - S[i].a <= BESIDE[1]:
            j += 1
        W = [w for s in S[i:j + 1] for w in s.words]
        while W[-1].b - W[0].a > BESIDE[1] and len(W) > 3:  # one very long sentence: its beginning
            W.pop()
        m = span([w for s in S for w in s.words], sum(len(s.words) for s in S[:i]), sum(len(s.words) for s in S[:i]) + len(W) - 1, total)
        for q in there:  # a hair of overlap is no reason to leave the sentence bare
            if 0 < q.b - m.a < 0.25:
                m.a = q.b
            if 0 < m.b - q.a < 0.25:
                m.b = q.a
        if not BESIDE[0] <= m.b - m.a <= BESIDE[1] + 0.6 or any(m.a < q.b and m.b > q.a for q in there) or any(m.a < q.b + 0.8 and m.b > q.a - 0.8 for q in out):
            continue
        near = [*there, *out]
        bare = min([q.a for q in near if q.a >= m.b], default=total) - max([q.b for q in near if q.b <= m.a], default=0.0)
        if m.b - m.a > room + 1 and not (n >= len(L) and share and bare > BARE):
            continue
        out.append(m)
        room -= m.b - m.a
    return sorted(out, key=lambda m: m.a)


def span(W: list[Said], i: int, j: int, total: float) -> Moment:
    """From just before word i to just after word j."""
    a, b = max(0.0, W[i].a - 0.12), W[j].b + 0.25
    if j + 1 < len(W):
        b = min(b, W[j + 1].a - 0.02) if W[j + 1].a > W[j].b + 0.04 else W[j].b
    return Moment(round(a, 3), round(min(b, total), 3), " ".join(w.text for w in W[i:j + 1]), W[i:j + 1])


def moments(S: list[Sentence], wanted: list[tuple], share: float, total: float) -> list[Moment]:
    """The best of what was asked for, with enough face around them, until graphics fill their share of the video."""
    out: list[Moment] = []
    room = share * total
    for i, j, *_ in sorted((q for q in wanted if q[3:] != ("beside",)), key=lambda q: -q[2]):
        j = min(j, len(S) - 1)
        while j > i and S[j].b - S[i].a > LONG:
            j -= 1
        while S[j].b - S[i].a < SHORT and j + 1 < len(S) and S[j + 1].b - S[i].a <= LONG:
            j += 1
        a, b = max(0.0, S[i].a - 0.12), S[j].b + 0.25
        if j + 1 < len(S):
            b = min(b, S[j + 1].a - 0.02) if S[j + 1].a > S[j].b + 0.04 else S[j].b
        b = min(b, total)
        if not SHORT - 0.6 <= b - a <= LONG + 3 or a < FACE_FIRST or b - a > room + 1:
            continue
        if any(a < m.b + FACE_BETWEEN and b > m.a - FACE_BETWEEN for m in out):
            continue
        out.append(Moment(round(a, 3), round(b, 3), " ".join(s.text for s in S[i:j + 1]), [w for s in S[i:j + 1] for w in s.words]))
        room -= b - a
    return sorted(out, key=lambda m: m.a)


def even(q: list[Said], most: int, long: int) -> list[list[Said]]:
    """One phrase in as few lines as possible, all about equally long; no line ends on a small word that belongs to the next."""
    n = len(q)
    size = lambda i, j: len(" ".join(w.text for w in q[i:j]))
    best: list[tuple[float, float, int]] = [(0, 0, 0)] + [(9e9, 9e9, 0)] * n  # (lines, unevenness, where the last line begins)
    for j in range(1, n + 1):
        for i in range(max(0, j - most), j):
            if j - i > 1 and size(i, j) > long:
                continue
            loose = 60 if j < n and re.fullmatch(r"(a|an|the|of|to|in|on|is|and|or|my|your|its|for|with|no|i|we|you|it)", q[j - 1].text, re.I) else 0
            best[j] = min(best[j], (best[i][0] + 1, best[i][1] + (long - size(i, j)) ** 2 + loose, i))
    out, j = [], n
    while j:
        i = best[j][2]
        out.append(q[i:j])
        j = i
    return out[::-1]


def lines(words: list[Said], tall: bool) -> list[tuple[float, float, list[Said]]]:
    """Short lines (from, to, words), broken where a person would breathe; never one word alone when it can be helped."""
    most, long = (4, 20) if tall else (8, 40)
    P: list[list[Said]] = [[]]  # phrases: up to a mark or a breath
    for i, w in enumerate(words):
        P[-1].append(w)
        if i + 1 < len(words) and (re.search(r"[.!?,:;।][\"')]*$", w.text) and (len(P[-1]) > 1 or re.search(r"[.!?]", w.text)) or words[i + 1].a - w.b > 0.45):
            P.append([])
    L = [x for q in P if q for x in even(q, most, long)]
    for i in range(len(L) - 1, 0, -1):  # a word all alone goes with the ones before it
        if len(L[i]) == 1 and L[i][0].a - L[i - 1][-1].b < 0.3 and not re.search(r"[.!?]", L[i - 1][-1].text) and len(" ".join(w.text for w in L[i - 1] + L[i])) <= long + 8:
            L[i - 1] += L.pop(i)
    out = []
    for i, x in enumerate(L):
        end = x[-1].b + 0.18
        if i + 1 < len(L):
            end = min(end, L[i + 1][0].a) if L[i + 1][0].a - x[-1].b < 0.5 else end
        out.append((x[0].a, round(max(end, x[0].a + 0.25), 3), x))
    return out


def captions(words: list[Said], tall: bool) -> list[tuple[float, float, str]]:
    return [(a, b, re.sub(r"[,;:.]+$", "", " ".join(w.text for w in x))) for a, b, x in lines(words, tall)]
