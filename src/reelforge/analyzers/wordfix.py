"""Words read off a reel, put right: misread letters, a word read in two pieces, and the half-shown words of text that is
still sliding or fading in."""
from __future__ import annotations

from functools import lru_cache

from .captions import key, speech_run

FIRM = 2.0  # how common (zipf) a word must be to count as a word


@lru_cache(maxsize=1)
def _list() -> tuple[str, ...]:
    from wordfreq import top_n_list

    return tuple(w for w in top_n_list("en", 40000) if w.isalpha() and len(w) >= 4)


def zipf(w: str) -> float:
    from wordfreq import zipf_frequency

    return zipf_frequency(w, "en") if w else 0.0


def real(tok: str, said: frozenset = frozenset()) -> bool:
    k = key(tok)
    return bool(k) and (k.isdigit() or k in said or zipf(k) >= FIRM)


def _case(like: str, w: str) -> str:
    return w.upper() if like.isupper() else w.capitalize() if like[:1].isupper() else w


def fix(tok: str, said: frozenset = frozenset()) -> str:
    """The word that was meant, when it is clear enough."""
    from rapidfuzz import fuzz, process

    k = key(tok)
    if real(tok, said) or len(k) < 5 or zipf(k) >= 1.0:  # a rare word is still a word
        return tok
    pool = [w for w in (*said, *_list()) if abs(len(w) - len(k)) <= 2]
    got = process.extractOne(k, pool, scorer=fuzz.ratio, score_cutoff=82)
    if not got or got[0][0] != k[0] and got[1] < 90:  # a first letter misread too: only when all the rest is clear
        return tok
    return _case(tok, got[0])


def mend_line(text: str, said: frozenset = frozenset()) -> str:
    toks = text.split()
    out: list[str] = []
    for t in toks:  # "rig ht": one word read as two
        if out and zipf(key(out[-1] + t)) > max(zipf(key(out[-1])), zipf(key(t))) + 1 and not (real(out[-1], said) and len(key(out[-1])) > 3 and len(key(t)) > 3):
            out[-1] += t
        else:
            out.append(t)
    return " ".join(fix(t, said) for t in out)


def quality(text: str, said: frozenset = frozenset()) -> float:
    toks = text.split()
    return sum(real(t, said) for t in toks) / len(toks) if toks else 0.0


def tidy(events: list, words) -> list:
    """TextEvents put right (copies); half-shown and unreadable ones left out. words: the speech (captions._W)."""
    said = frozenset(w.key for w in words)
    out = []
    for e in events:
        if e.kind != "caption":
            out.append(e)
            continue
        e = e.model_copy(deep=True)
        e.text = "\n".join(mend_line(q, said) for q in e.text.split("\n"))
        out.append(e)
    keep = []
    for e in out:
        if e.kind != "caption":
            keep.append(e)
            continue
        k, dur, q = key(e.text), e.end - e.start, quality(e.text, said)
        heard = words and speech_run(e.text, e.start, e.end, words)[0] >= .8
        near = [o for o in out if o is not e and o.kind == "caption" and o.start < e.end + .5 and o.end > e.start - .5
                and abs((o.bbox.y + o.bbox.h / 2) - (e.bbox.y + e.bbox.h / 2)) < .08]
        whole = {key(t) for o in near for t in o.text.split()}
        part = any(len(key(o.text)) > len(k) and k in key(o.text) for o in near) and not set(map(key, e.text.split())) <= whole  # half a word
        blink = q < 1 and dur < .2 and any(o.end - o.start > dur for o in near)
        noise = q == 0 and not heard and (dur < .25 or len(k) <= 5)
        if not (part or blink or noise):
            keep.append(e)
    return keep
