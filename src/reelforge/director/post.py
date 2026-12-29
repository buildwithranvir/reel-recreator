"""What is needed to post a finished video: its name, ten captions, ten YouTube titles and ten YouTube descriptions.

First the script is taken apart (what is it about, for whom, what surprises, what does the speaker ask for), then every text is written from that,
each from another angle. What can be checked is checked here and not left to the AI: lengths, numbers nobody said, links nobody gave, the same thing twice."""
from __future__ import annotations

import logging
import re
from pathlib import Path

from . import doing

log = logging.getLogger(__name__)
VERSION = 2
MANY = 10
TURNS = 5       # so often what is missing is asked for again
ENOUGH = 2      # after so many, a text that is true but not quite in the right tone is taken as well
TITLE = 60      # letters; a phone cuts longer ones off
FIRST = 125     # letters of a caption that are read before "more"
KINDS = ("captions", "titles", "descriptions")
ANGLES = ("a mistake the viewer makes right now", "the result they get", "a question they have asked themselves", "a claim that sounds wrong at first", "before against after", "the one thing most people do not know",
          "a warning", "how to do it, in plain words", "the strongest line of the script, sharpened", "what a friend would say when sending this on")
EMPTY = re.compile(r"\b(game.?changer|unlock|unleash|revolutioni[sz]e|dive in|in this video|in this reel|mind.?blowing|you won'?t believe|next level|elevate|supercharge|take action|fix (?:it|your \w+) (?:now|today)|level up|stop wasting time|simple as that|changes everything|don'?t settle|learn the secret|reality check|high.quality (?:results?|outputs?)|say goodbye|look no further|whether you'?re|hidden power)\b", re.I)
EMOJI = re.compile("[\U0001F000-\U0001FAFF\u2600-\u27BF\u2B00-\u2BFF]")
MOODS = ("a friendly roast of what everybody does, the writer included", "dead serious about something silly", "a small confession", "a comparison with everyday life: food, exams, parents, traffic, cricket", "what somebody says right before it goes wrong",
         "a tiny dialogue of two lines", "far too honest", "an exaggeration nobody could take for a fact", "a proud announcement of a small thing", "a question that is already the joke")
LINK = re.compile(r"https?://\S+|www\.\S+|\b[\w-]+\.(?:com|in|io|ai|dev|org|net|app)\b/?\S*", re.I)

ABOUT = """You study short videos before they are posted. Read the whole script, look at the pictures, and answer from what is really there.
name: what you would call this video in a list, 2 to 5 words, the subject and not a slogan. No file name, no number that is not part of the subject, no quotation marks.
topic: the subject in the words people type into search. search: 3 to 6 such words or short phrases.
for: who needs this. pain: what goes wrong for them today. surprise: the least expected thing that is said. gain: what they have after watching. ask: what the speaker asks the viewer to do, word for word in meaning; empty if nothing.
best: the strongest line of the script, as spoken."""

HOW = """You are the person in the video and you type these texts yourself, on your phone, for people you like. You are quick, warm and funny. You write as you speak in the script: the same language, the same mix of languages, the same letters. Hindi is written in English letters, never in Hindi script. If the script is a mix, every sentence is a mix: no text switches into clean English halfway.
How a person sounds: short lines of different length. Half sentences are fine. Small words of talk (yaar, bhai, matlab, honestly, ok but) where they fit, not in every text. One thought in a text, not three. No advice in the tone of a poster, no order like "act today", no summary at the end.
How it gets funny: the joke comes out of what really happens in this script, a detail everybody knows from their own life, said drier than expected. The funny word stands last. The writer laughs about themselves or about a thing, never about how somebody looks, where they come from, their faith or their body. Never explain a joke, never write "haha" or "lol". If a joke does not come by itself, a plain honest line is better than a forced one.
Emojis: where a person would put one, at the end of a line, as a face to the joke. Never one in place of a word, never a row of the same, not the same one in every text. Rocket, fire and sparkles are used by everybody: take others.
Each text takes another angle and another mood, in the order given. Every one names the thing, the tool or the result; no text may fit another video as well.
Facts come from the script only. No numbers, prices, names or promises that are not in it; an exaggeration must be so big that nobody takes it for a fact. No web addresses. No dashes between parts of a sentence."""

ORDERS = {
    "titles": f"Write {MANY} YouTube titles. 25 to {TITLE} letters each. The subject stands in the first half. They open a question that the video answers, and never give the answer away. No hashtags, no word all in capitals except names. Every second title ends with one emoji, the others have none. About half of them are funny, the others just make curious; nobody clicks on ten jokes.",
    "captions": f"Write {MANY} Instagram captions. first: one line that stops the thumb because it is funny, true or both, at most {FIRST - 15} letters, complete by itself. rest: one to three short lines that go on with the thought as if talking to a friend, then the one thing the speaker asks for (save it, send it to a friend, comment, look at the bio: only one, and the speaker's own if there is one). The asking is worded differently every time. face: the one emoji that belongs behind the first line. At most one more in rest. tags: 3 to 5 hashtags about the subject, none that fits every video.",
    "descriptions": f"Write {MANY} YouTube descriptions. first: one line with the subject in its first words, at most {FIRST} letters, as it is seen before anyone opens the rest. rest: two to four sentences: what is shown, who it helps, what to do next, with the search words where they fit naturally. Clear first, with one dry joke in it. face: the one emoji that belongs behind the first line. tags: exactly 3 hashtags about the subject.",
}


def _form(props: dict) -> dict:
    return {"type": "object", "additionalProperties": False, "required": list(props), "properties": props}


_S = lambda n: {"type": "string", "maxLength": n}
_TAGS = {"type": "array", "minItems": 3, "maxItems": 5, "items": _S(32)}
FORMS = {"titles": _S(90), "captions": _form({"first": _S(150), "face": _S(8), "rest": _S(420), "tags": _TAGS}), "descriptions": _form({"first": _S(150), "face": _S(8), "rest": _S(600), "tags": _TAGS})}


def plain(t: str) -> str:
    """Quotation marks around it, long dashes and empty lines go."""
    t = re.sub(r"\s*[\u2013\u2014]\s*", ", ", t.replace("\r", "")).strip()
    t = re.sub(r"[ \t]+", " ", re.sub(r"\n{3,}", "\n\n", t))
    return t[1:-1].strip() if len(t) > 2 and t[0] in "\"'\u201c" and t[-1] in "\"'\u201d" else t


def named(t: str) -> str:
    """A name that can stand in a list and on a file."""
    t = re.sub(r"[\\/:*?\"<>|#\n\t]+", " ", plain(t)).strip(" .,'")
    t = " ".join(t.split()[:7])[:60].strip()
    return t[:1].upper() + t[1:] if re.search(r"[^\W\d_]{2}", t) else ""


def numbers(t: str) -> set[str]:
    return {q.rstrip(".,").replace(",", "") for q in re.findall(r"\d[\d.,]*", t)}


HINDI = set("hai hain ho hota hoti ka ki ke ko mein nahi nahin bhi tum tu mera meri mere tera teri tere tumhara tumhari tumhare apna apni apne aur ye yeh wo woh jo kya kyun kyu kaise kaisa bhai yaar raha rahi rahe tha thi kar karo karke karna wala wali wale sab bas abhi phir fir matlab lekin par maine humne hum koi kuch kab kahan jab tab agar warna gaya gayi gaye diya dekh dekho".split())


def hinglish(t: str) -> int:
    """How many small Hindi words, written in English letters, are in it."""
    return sum(w in HINDI for w in re.findall(r"[a-z]+", t.lower()))


def wrong(kind: str, text: str, first: str, known: set[str]) -> str:
    """Why a text cannot be used, or nothing."""
    if new := numbers(re.sub(r"#\w+", "", text)) - known:  # "#Opus56" is a name without its point
        return f"the number {sorted(new)[0]} is not in the script"
    if LINK.search(text):
        return "a web address"
    if re.search(r"[\u0900-\u097f]", text):
        return "Hindi script"
    if kind == "titles" and not 12 <= len(text) <= TITLE + 10:
        return "too long or too short"
    if kind == "titles" and "#" in text:
        return "a hashtag in a title"
    if kind != "titles" and not 12 <= len(first) <= FIRST + 10:
        return "the first line is cut off"
    return ""


def off(kind: str, text: str, first: str, mixed: bool) -> str:
    """What is true and can be used, but is not in the speaker's tone."""
    if m := EMPTY.search(text):
        return f"empty words: {m[0]}"
    if mixed and (not hinglish(first) or kind != "titles" and hinglish(text) < 3):
        return "plain English, the script is Hinglish"
    return ""


def fewer(t: str, most: int) -> str:
    """Only the first emojis stay."""
    n = [0]

    def one(m) -> str:
        n[0] += 1
        return m[0] if n[0] <= most else ""
    return re.sub(r"[ \t]+(?=\n|$)", "", EMOJI.sub(one, t))


def _tags(L: list[str], most: int) -> str:
    T = [re.sub(r"[^\w]", "", q) for q in L]
    return " ".join("#" + q for q in list(dict.fromkeys(q for q in T if len(q) > 1 and not q.isdigit()))[:most])


def put(kind: str, x) -> tuple[str, str]:
    """(the whole text, its first line)"""
    if kind == "titles":
        t = fewer(plain(str(x)), 1)
        return t, t
    first, rest = fewer(plain(x["first"]), 1), re.sub(r"(?:\s*#\w+)+\s*$", "", fewer(plain(x["rest"]), 2))
    if not EMOJI.search(first + rest) and (face := EMOJI.search(x.get("face") or "")):
        first += " " + face[0]
    return "\n\n".join(q for q in (first, rest, _tags(x["tags"], 5 if kind == "captions" else 3)) if q), first


def about(b, script: str, looks: list[Path] = ()) -> dict:
    """What the video is about, taken apart. script: as it is spoken in the finished video."""
    doing.say("Studying what the reel is about")
    form = _form({"name": _S(60), "topic": _S(80), "search": {"type": "array", "minItems": 3, "maxItems": 6, "items": _S(40)}, "for": _S(140), "pain": _S(200), "surprise": _S(200), "gain": _S(200), "ask": _S(160), "best": _S(200)})
    d = b.ask(ABOUT, f"The script:\n{script[:9000]}", schema=form, images=list(looks), heat=0.3, most=900)
    d["name"] = named(d["name"]) or named(d["topic"])
    return d


def texts(b, script: str, A: dict, seen: str = "", tell=lambda k, s: None) -> dict[str, list[str]]:
    """Ten of each. What fails a check is asked for again; a text that is wrong is rather left out than shown."""
    from rapidfuzz import fuzz
    known = numbers(script + " " + seen)
    mixed = hinglish(script) > 0.12 * len(script.split())
    speak = "\n\nEverything in Hinglish, as the script is spoken: Hindi sentences in English letters, with the English words people really use in them. Not one sentence in plain English." if mixed else ""
    facts = "\n".join(f"{k}: {', '.join(v) if isinstance(v, list) else v}" for k, v in A.items() if v)
    out: dict[str, list[str]] = {}
    for c, kind in enumerate(("titles", "captions", "descriptions")):
        good: list[str] = []
        bad: list[str] = []
        spare: list[str] = []
        for turn in range(TURNS):
            need = MANY - len(good)
            if not need:
                break
            tell((c + turn / TURNS) / 3, f"writing the {kind}")
            doing.say(f"Writing {need} {kind}")
            form = _form({"texts": {"type": "array", "minItems": need, "maxItems": need, "items": FORMS[kind]}})
            angles = "\n".join(f"{i + 1}. {ANGLES[(len(good) + i) % len(ANGLES)]}. Mood: {MOODS[(len(good) + i + 3 * c) % len(MOODS)]}" for i in range(need))
            more = ("\n\nThese are there already, write different ones:\n" + "\n".join(q.split("\n")[0] for q in good) if good else "") + ("\n\nNot usable were:\n" + "\n".join(bad[-6:]) if bad else "")
            try:
                got = b.ask(HOW, f"The script:\n{script[:6000]}\n\nWhat was found out about it:\n{facts}\n\n{ORDERS[kind].replace(f'Write {MANY}', f'Write {need}')}\n\nThe angles and moods:\n{angles}{more}{speak}", schema=form, heat=0.95, most=4000)["texts"]
            except (OSError, RuntimeError, ValueError, KeyError, TypeError) as x:  # one bad answer does not cost the others
                log.warning("no %s this time: %s", kind, x)
                continue
            for x in got:
                try:
                    t, first = put(kind, x)
                except (TypeError, KeyError):
                    continue
                why = wrong(kind, t, first, known) or ("too close to another one" if any(fuzz.token_sort_ratio(first.lower(), q.split("\n")[0].lower()) > 86 for q in good) else "")
                if not why and (why := off(kind, t, first, mixed)):
                    spare.append(t)
                if why:
                    bad.append(f"{first[:80]} ({why})")
                else:
                    good.append(t)
            if turn + 1 >= ENOUGH:
                for t in spare:
                    if len(good) < MANY and all(fuzz.token_sort_ratio(t.split("\n")[0].lower(), q.split("\n")[0].lower()) <= 86 for q in good):
                        good.append(t)
        if len(good) < MANY:
            log.info("%d of %d %s: %s", len(good), MANY, kind, bad)
        out[kind] = good[:MANY]
    if not any(out.values()):
        raise ValueError("nothing usable was written")
    return out


# ---- tags for YouTube -------------------------------------------------------------------------------------------------
ROOM = 500      # letters YouTube takes for all tags together
FULL = 430      # enough of them
TAGS = """You choose the tags of a YouTube video: what people type into the search when this video is what they want. Lower case, as it is typed.
Mix them: the exact subject first, then longer searches of three to five words ("how to ..."), then the tools by name, then two or three wider words of the field, then one or two ways in which people misspell the subject. If the speaker talks in Hinglish, some searches are Hinglish too, in English letters.
Every entry of the list is ONE search and never several behind each other, at most five words. Every tag fits this very video. No tool, person, channel, year or number that is not in it: tags that mislead are against the rules of YouTube. No commas, no quotation marks, no hashtags, no emojis."""


def length(L: list[str]) -> int:
    """As YouTube counts: the commas between the tags too, and two quotation marks around every tag with a space."""
    return sum(len(t) + 2 * (" " in t) for t in L) + max(0, len(L) - 1)


def tag(t: str) -> str:
    """One tag as it can be pasted."""
    t = re.sub(r"[#,<>\"\u201c\u201d|;\n\t]+", " ", plain(EMOJI.sub("", str(t))))
    return " ".join(t.lower().split()).strip(" .'-")


def fit(L: list[str], known: set[str]) -> list[str]:
    """What can be used, each once, in order, as many as YouTube takes."""
    out: list[str] = []
    for t in map(tag, L):
        if not 2 <= len(t) <= 40 or len(t.split()) > 6 or t in out or numbers(t) - known or LINK.search(t) or re.search(r"[\u0900-\u097f]", t):
            continue
        if length([*out, t]) <= ROOM:
            out.append(t)
    return out


def tags(b, script: str, A: dict, title: str = "", old: list[str] = ()) -> list[str]:
    """One set of tags that fills the room. title: made for this title. old: the set that is there, this one becomes another."""
    known = numbers(f"{script} {title}")
    doing.say("Choosing tags for YouTube")
    facts = "\n".join(f"{k}: {', '.join(A[k]) if isinstance(A[k], list) else A[k]}" for k in ("topic", "search", "for", "pain") if A.get(k))
    got: list[str] = []
    for _ in range(3):
        if length(got) >= FULL:
            break
        more = ("\n\nThese are there already, find others:\n" + ", ".join(got) if got else "") + ("\n\nThis is the older set. Keep only its two or three best and find other searches:\n" + ", ".join(old) if old else "")
        try:
            x = b.ask(TAGS, f"The script:\n{script[:6000]}\n\n{facts}" + (f"\n\nThe title of the video: {title}" if title else "") + f"\n\nWrite 30 tags.{more}",
                      schema=_form({"tags": {"type": "array", "minItems": 20, "maxItems": 40, "items": _S(60)}}), heat=0.8 if old else 0.5, most=900)["tags"]
        except (OSError, RuntimeError, ValueError, KeyError, TypeError) as e:
            log.warning("no tags this time: %s", e)
            continue
        got = fit([*got, *x], known)
    return got or fit([*A.get("search", []), A.get("topic", "")], known)
