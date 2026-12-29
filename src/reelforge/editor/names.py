"""A name for the finished reel: from the text on it and from what is said in it. The name of the downloaded file says nothing."""
from __future__ import annotations

import json
import logging
import re
from pathlib import Path

log = logging.getLogger(__name__)
ASK = ("You name finished short videos for the list of the person who made them. You see the words that stand on the video and the words that are heard in it. Give one name of 3 to 7 words that says what this video is about, "
       "in the language of the words. No hashtags, no emojis, no quotation marks, no file name. Take only what is really there.")


def script(E: dict, said: str = "") -> str:
    T = [" ".join(d["t"].split()) for d in E.get("texts", []) if not d.get("img")]
    return "\n".join(x for x in ("ON THE VIDEO: " + " / ".join(T) if T else "", "HEARD: " + said[:1500] if said.strip() else "") if x)


def simple(E: dict, said: str = "") -> str:
    """Without the AI: the first words that stand on it, or that are heard."""
    from ..director import post

    first = next((d["t"] for d in E.get("texts", []) if not d.get("img")), "") or said
    return post.named(re.sub(r"^\W*pov\W+", "", " ".join(first.split()), flags=re.I))


def kept(root: Path) -> str:
    try:
        return str(json.loads((root / "name.json").read_text(encoding="utf-8"))["name"])
    except (OSError, ValueError, KeyError):
        return ""


def keep(root: Path, name: str) -> str:
    from ..director import post

    name = post.named(name)
    if name:
        (root / "name.json").write_text(json.dumps({"name": name}, ensure_ascii=False), encoding="utf-8")
    return name


def give(root: Path, E: dict, said: str, other: str) -> str:
    """The name of this reel. Once it has one it keeps it. other: when there is nothing to go by."""
    if old := kept(root):
        return old
    words, name = script(E, said), ""
    if words:
        from ..director.videos import thinker

        try:
            open_, _ = thinker()
            if open_:
                with open_() as b:
                    name = b.ask(ASK, words, schema={"type": "object", "additionalProperties": False, "required": ["name"], "properties": {"name": {"type": "string", "maxLength": 70}}}, heat=.3, most=200)["name"]
        except Exception as x:  # a name is no reason to lose the video
            log.warning("the AI gave no name: %s", x)
    return keep(root, name) or keep(root, simple(E, said)) or other
