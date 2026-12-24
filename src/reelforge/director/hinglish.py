"""Hindi words in English letters, the way people type them: subtitles of mixed speech read as one language."""
from __future__ import annotations

import logging
import re

from . import doing
from .listen import Said, hindi

log = logging.getLogger(__name__)
SOUND = dict(zip("कखगघङचछजझञटठडढणतथदधनपफबभमयरलवशषसहऴळक़ख़ग़ज़ड़ढ़फ़य़", "k kh g gh n ch chh j jh n t th d dh n t th d dh n p ph b bh m y r l v sh sh s h l l".split()))
SOUND |= {"क़": "q", "ख़": "kh", "ग़": "g", "ज़": "z", "ड़": "d", "ढ़": "dh", "फ़": "f"}
VOWEL = dict(zip("अआइईउऊऋएऐओऔऑ", "a aa i ee u oo ri e ai o au o".split()))
SIGN = dict(zip("ािीुूृेैोौॉ", "a i i u oo ri e ai o au o".split()))
# the most common ones, as they are written in chats
USUAL = {"है": "hai", "हैं": "hain", "ह": "hai", "में": "mein", "मैं": "main", "नहीं": "nahi", "और": "aur", "कि": "ki", "की": "ki", "वो": "wo", "वह": "wo", "ये": "ye", "यह": "ye", "आप": "aap", "क्या": "kya", "हो": "ho", "के": "ke", "को": "ko",
         "से": "se", "पे": "pe", "पर": "par", "तो": "to", "भी": "bhi", "जो": "jo", "बहुत": "bahut", "क्योंकि": "kyunki", "करता": "karta", "करते": "karte", "करके": "karke", "मुझे": "mujhe", "मुझसे": "mujhse", "उसको": "usko", "उसके": "uske", "यार": "yaar",
         "अब": "ab", "आज": "aaj", "कल": "kal", "सब": "sab", "सबसे": "sabse", "पहले": "pehle", "फिर": "phir", "गए": "gaye", "ले": "le", "तीन": "teen", "दो": "do", "एक": "ek", "काम": "kaam", "सारा": "saara", "सारी": "saari", "दूसरा": "doosra", "ऊपर": "upar", "इसलिए": "isliye"}


def letters(w: str) -> str:
    """One word by rule: every letter by its sound, and the short a that nobody says at the end left out."""
    if w in USUAL:
        return USUAL[w]
    w = w.replace("क\u093c", "क़").replace("ज\u093c", "ज़").replace("ड\u093c", "ड़").replace("फ\u093c", "फ़").replace("ढ\u093c", "ढ़")
    out, i = [], 0
    parts = re.findall(r".\u093c?", w)
    while i < len(parts):
        c, nxt = parts[i], parts[i + 1] if i + 1 < len(parts) else ""
        if c in SOUND:
            out.append(SOUND[c])
            if nxt == "्":
                i += 1
            elif nxt not in SIGN and i + 1 < len(parts):
                out.append("a")
        elif c in SIGN or c in VOWEL:
            out.append(SIGN.get(c) or VOWEL[c])
        elif c in "ंँ":
            out.append("n")
        elif not hindi(c):
            out.append(c)
        i += 1
    return "".join(out)


ASK = """You write Hinglish subtitles for Indian creators. You get sentences of mixed Hindi and English, and a numbered list of the Hindi words in them. Write each Hindi word in English letters the way young people in India type it in a chat: है = hai, नहीं = nahi, क्योंकि = kyunki.
English words that were written in Hindi letters get their English spelling: डाउनलोड = download, फाइल = file. Never translate."""


MEND = """You check the subtitles of a creator who mixes English and Hindi (written in English letters). A machine wrote them down and misheard a few words. Find only words that make no sense where they stand and that sound almost the same as what was surely said.
Example: heard "just comment handle will send it", right "just comment and we'll send it". Do not improve grammar or style, do not translate, do not touch numbers. If nothing is wrong, give an empty list."""


def mend(b, words: list[Said]) -> tuple[list[Said], list[str]]:
    """Misheard words put right, when the AI is sure and it sounds alike. Everything changed is told."""
    from rapidfuzz import fuzz
    if b is None or not words:
        return words, []
    flat = lambda t: re.sub(r"[^a-z0-9]", "", t.lower())
    piece = {"type": "string", "maxLength": 60}
    form = {"type": "object", "additionalProperties": False, "required": ["fixes"], "properties": {"fixes": {"type": "array", "maxItems": 12, "items": {
        "type": "object", "additionalProperties": False, "required": ["heard", "right", "sure"], "properties": {"heard": piece, "right": piece, "sure": {"type": "integer", "minimum": 1, "maximum": 10}}}}}}
    out, told = list(words), []
    for at in range(0, len(words), 400):
        doing.say("Looking for misheard words", f"words {at + 1} to {min(len(words), at + 400)} of {len(words)}")
        try:
            fixes = b.ask(MEND, " ".join(w.text for w in words[at:at + 400]), schema=form, heat=0.1, most=700)["fixes"]
        except (ValueError, KeyError, OSError) as e:
            log.warning("misheard words were not looked for: %s", e)
            continue
        for f in fixes:
            old, new = f["heard"].split(), f["right"].split()
            digits = lambda t: re.findall(r"\d+", t)
            if f["sure"] < 8 or not old or not new or len(old) > 6 or abs(len(old) - len(new)) > 2 or hindi(f["right"]) or digits(f["heard"]) != digits(f["right"]):
                continue
            if flat(f["heard"]) == flat(f["right"]) or fuzz.ratio(flat(f["heard"]), flat(f["right"])) < 68:
                continue
            K = [flat(w.text) for w in out]
            want = [flat(w) for w in old]
            i = next((i for i in range(len(K) - len(want) + 1) if K[i:i + len(want)] == want), None)
            if i is None:
                continue
            span = out[i:i + len(old)]
            a, z, n = span[0].a, span[-1].b, sum(map(len, new))
            end = re.search(r"\W*$", span[-1].text)[0]
            fresh, t = [], a
            for k, w in enumerate(new):  # their time is shared out by length
                d = (z - a) * len(w) / n
                fresh.append(Said(re.sub(r"\W+$", "", w) + end if k == len(new) - 1 else w, round(t, 3), round(t + d, 3), min(x.sure for x in span), span[min(k, len(span) - 1)].id))
                t += d
            out[i:i + len(old)] = fresh
            told.append(f'“{f["heard"]}” was changed to “{f["right"]}” in the subtitles')
    doing.result("; ".join(told) or "nothing had to be changed")
    return out, told


DOUBT = """You correct the transcript of an Indian creator who mixes Hindi and English. At ONE place, marked [[ ]], it is not sure what was said. Two machines wrote down what they heard; both may have misspelled it.
"means": what the whole sentence says in simple English. "real": are the marked words, exactly as they are written, real words that make sense there? "right": the words really said there, spelled correctly (Hindi words in Hindi letters, English words in English letters). It has to sound like what was heard. If the marked words are right, repeat them. "sure": 1 to 10."""


def swap(out: list[Said], i: int, n: int, new: list[str]) -> None:
    """n words from the i-th on become others; their time is shared out by length."""
    span = out[i:i + n]
    a, z, total = span[0].a, span[-1].b, sum(map(len, new))
    end = re.search(r"[^\w\u0900-\u0963]*$", span[-1].text)[0]
    fresh, t = [], a
    for k, w in enumerate(new):
        d = (z - a) * len(w) / total
        fresh.append(Said(re.sub(r"[^\w\u0900-\u0963]+$", "", w) + (end if k == len(new) - 1 else ""), round(t, 3), round(t + d, 3), min(x.sure for x in span), span[min(k, n - 1)].id))
        t += d
    out[i:i + n] = fresh


def doubts(b, words: list[Said], other: list[list[str]]) -> tuple[list[Said], list[str]]:
    """Places where two hearings differ, each looked at alone in its sentence: a whole script at once is only skimmed. other: [heard, heard by the second model]."""
    from rapidfuzz import fuzz
    flat = lambda t: re.sub(r"[^\w\u0900-\u0963]", "", t).lower()
    say = lambda t: re.sub(r"[^a-z0-9]", "", " ".join(letters(w) if hindi(w) else w for w in re.sub(r"[।,.!?]", "", t).split()).lower())
    ending = lambda t: re.sub(r"[aeiou]+$", "", re.sub(r"([aeiou])\1", r"\1", say(t)))
    show = lambda t: " ".join(letters(re.sub(r"[।,.!?]", "", w)) if hindi(w) else w for w in t.split())
    out, told = list(words), []
    for i in range(len(out) - 2, 0, -1):  # "comment and I will" is what every creator says, and what no machine hears
        if re.fullmatch(r"(handle|under|ander|hander)", flat(out[i].text)) and flat(out[i + 1].text) == "will" and any(flat(w.text).startswith("comment") for w in out[max(0, i - 3):i]):
            told.append(f"“{out[i].text} {out[i + 1].text}” was changed to “and I will”")
            swap(out, i, 2, ["and", "I", "will"])
    seen = set()
    for x, y in other if b is not None else ():
        old = x.split()
        if (x, y) in seen or hindi(x) != hindi(y) or fuzz.ratio(say(x), say(y)) > 92 or ending(x) == ending(y) or not say(x) or len(seen) >= 12:
            continue
        seen.add((x, y))
        i = next((i for i in range(len(out) - len(old) + 1) if [flat(w.text) for w in out[i:i + len(old)]] == [flat(w) for w in old]), None)
        if i is None:  # it was cut out of the video
            continue
        a, z = i, i + len(old)
        while a > 0 and i - a < 14 and not re.search(r"[.!?।]$", out[a - 1].text):
            a -= 1
        while z < len(out) and z - i < 16 and not re.search(r"[.!?।]$", out[z - 1].text):
            z += 1
        line = " ".join([*(w.text for w in out[a:i]), f"[[{x}]]", *(w.text for w in out[i + len(old):z])])
        doing.say("Two hearings differ, so the sentence decides", f"“{show(x)}” or “{show(y)}”")
        form = {"type": "object", "additionalProperties": False, "required": ["means", "real", "right", "sure"], "properties": {
            "means": {"type": "string", "maxLength": 200}, "real": {"type": "boolean"}, "right": {"type": "string", "maxLength": 60}, "sure": {"type": "integer", "minimum": 1, "maximum": 10}}}
        try:
            got = b.ask(DOUBT, f"SENTENCE: {line}\nSECOND MACHINE heard there: {y}", schema=form, heat=0.1, most=260)
        except (ValueError, KeyError, OSError) as e:
            log.warning("a doubtful place was left as it is: %s", e)
            continue
        new = got["right"].replace("[", "").replace("]", "").split()
        t = " ".join(new)
        near = max(fuzz.ratio(say(t), say(x)), fuzz.ratio(say(t), say(y))) if new else 0
        if got["real"] or got["sure"] < 8 or hindi(t) != hindi(x) or len(new) != len(old) or say(t) == say(x) or ending(t) == ending(x) or near < 70 or re.findall(r"\d+", t) != re.findall(r"\d+", x):
            doing.result("it stays")
            continue
        swap(out, i, len(old), new)
        told.append(f"“{show(x)}” was changed to “{show(t)}”")
        doing.result(told[-1])
    return out, [f"{t} in the subtitles" for t in told]


def roman(b, words: list[Said]) -> list[Said]:
    """The same words at the same times, all in English letters."""
    split = lambda t: re.match(r"^(\W*)(.*?)([^\w\u0900-\u0963]*)$", t, re.S).groups()
    need = list(dict.fromkeys(split(w.text)[1] for w in words if hindi(w.text)))
    if not need:
        return words
    say = {w: letters(w) for w in need}
    text = " ".join(w.text for w in words)
    for at in range(0, len(need), 50) if b is not None else ():
        part = need[at:at + 50]
        doing.say("Writing the Hindi words in English letters", f"words {at + 1} to {at + len(part)} of {len(need)}")
        form = {"type": "object", "additionalProperties": False, "required": [str(i + 1) for i in range(len(part))], "properties": {str(i + 1): {"type": "string", "maxLength": 24} for i in range(len(part))}}
        try:
            got = b.ask(ASK, f"{text[:5000]}\n\nWORDS\n" + "\n".join(f"{i + 1}. {w}" for i, w in enumerate(part)), schema=form, heat=0.1, most=16 * len(part) + 100)
            for i, w in enumerate(part):
                t = str(got.get(str(i + 1), "")).strip()
                if re.fullmatch(r"[A-Za-z][A-Za-z' -]{0,23}", t) and w not in USUAL:
                    say[w] = t if t.isupper() and len(t) <= 4 else t.lower()
        except (ValueError, KeyError, OSError) as e:
            log.warning("Hindi words are written by rule: %s", e)
    out = []
    for w in words:
        a, m, z = split(w.text)
        out.append(Said(a + say[m] + z.replace("।", "."), w.a, w.b, w.sure, w.id) if m in say else w)
    return out
