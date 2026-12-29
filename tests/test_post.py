"""Name and posting texts: what the AI writes is only used when it holds."""
import pytest

from reelforge.director import post

SCRIPT = "Opus 5.6 builds a whole game from one prompt. Send this to a friend who still writes giant prompts."
WORDS = ["kettle", "window", "garden", "rocket", "pencil", "monkey", "silver", "thunder", "basket", "coffee", "island", "violin"]


@pytest.mark.parametrize("raw,name", [('"Opus 5.6: Game Prompts"', "Opus 5.6 Game Prompts"), ("77919", ""), ("game/prompts?", "Game prompts"), ("one two three four five six seven eight", "One two three four five six seven")])
def test_a_name_can_stand_on_a_file(raw, name):
    assert post.named(raw) == name


def test_what_cannot_be_used_is_found():
    known = post.numbers(SCRIPT)
    bad = lambda t, kind="titles": post.wrong(kind, t, t, known)
    assert not bad("Opus 5.6 can build a game?")
    assert "number" in bad("Opus 5.6 is 10x faster now") and "web" in bad("Get it at example.com today")
    assert "empty" in post.off("titles", "This game changer writes games", "", False) and "hashtag" in bad("Opus 5.6 builds games #ai")
    assert not post.wrong("captions", "Opus 5.6 builds games \U0001F605\n\n#Opus56 #games", "Opus 5.6 builds games", known)
    assert "Hindi" in bad("Opus 5.6 \u0938\u0947 game banao") and "long" in bad("x" * 90)
    assert post.put("captions", {"first": "Opus 5.6 builds games.", "face": "\U0001F62D", "rest": "Mine too.", "tags": ["ai"]})[0] == "Opus 5.6 builds games. \U0001F62D\n\nMine too.\n\n#ai"
    assert post.put("titles", "Opus 5.6 builds games \U0001F605\U0001F62D")[0] == "Opus 5.6 builds games \U0001F605"
    assert "first line" in post.wrong("captions", "y" * 200, "y" * 200, known)


class Brain:
    """Writes one title twice and one with an invented number, then what is missing."""
    def __init__(self):
        self.asked = 0

    def ask(self, how, what, schema=None, **k):
        self.asked += 1
        n, item = schema["properties"]["texts"]["minItems"], schema["properties"]["texts"]["items"]
        L = [f"{w} {w[::-1]} by Opus 5.6" for w in (WORDS if n == 10 else WORDS[::-1])[:n]]
        if n == 10:
            L[1], L[2] = L[0], "Opus 5.6 is 99 times better"
        return {"texts": L if item["type"] == "string" else [{"first": t, "rest": "Send it to a friend \U0001F605\n#old", "tags": ["#opus", "prompt ing", "games", "ai", "code"]} for t in L]}


def test_ten_of_each_and_what_fails_is_written_again():
    b = Brain()
    T = post.texts(b, SCRIPT, {"topic": "game prompts"})
    assert {k: len(v) for k, v in T.items()} == {"titles": 10, "captions": 10, "descriptions": 10}
    assert b.asked == 6 and all(len(set(v)) == 10 and "99" not in " ".join(v) for v in T.values())
    assert T["captions"][0].endswith("#opus #prompting #games #ai #code") and "#old" not in T["captions"][0]
    assert T["descriptions"][0].count("#") == 3


def test_a_bad_answer_costs_only_itself():
    class Tired(Brain):
        def ask(self, how, what, schema=None, **k):
            if schema["properties"]["texts"]["items"]["type"] == "string":
                raise OSError("asleep")
            return super().ask(how, what, schema)
    T = post.texts(Tired(), SCRIPT, {})
    assert T["titles"] == [] and len(T["captions"]) == 10


def test_a_hinglish_script_gets_hinglish_texts():
    say = lambda t: post.off("titles", t, t, True)
    assert "Hinglish" in say("Why your game looks like a mess") and not say("Tera game itna ganda kyun hai?")
    assert post.hinglish("bhai ye game kaisa hai") == 4 and post.hinglish(SCRIPT) == 0


def test_english_texts_are_better_than_none():
    said = "bhai ye game kaisa hai, Opus 5.6 se bana hai aur ganda hai"
    b = Brain()
    T = post.texts(b, said, {})
    assert {k: len(v) for k, v in T.items()} == {"titles": 10, "captions": 10, "descriptions": 10} and b.asked <= 9


def test_tags_fill_the_room_of_youtube_and_no_more():
    assert post.length(["ai", "game prompts"]) == 2 + 14 + 1
    assert post.tag('#Opus 5.6, "Prompts" \U0001F680') == "opus 5.6 prompts"

    class Tagger:
        n = 0

        def ask(self, how, what, schema=None, **k):
            self.n += 1
            return {"tags": ["Opus 5.6", "opus 5.6", "99 prompts", "see demo.com", "x", "game dev how to make games ai tools", *(f"{w} {v} prompts" for w in WORDS[(self.n - 1) * 6:self.n * 6] for v in WORDS[:3])]}
    L = post.tags(Tagger(), SCRIPT, {})
    assert L[0] == "opus 5.6" and len(set(L)) == len(L) and post.FULL <= post.length(L) <= 500
    assert not any("99" in t or "demo" in t or "," in t or len(t.split()) > 6 for t in L)


def test_without_the_ai_the_search_words_are_the_tags():
    class Off:
        def ask(self, *a, **k):
            raise OSError("asleep")
    assert post.tags(Off(), SCRIPT, {"search": ["Game Prompts", "opus"], "topic": "AI games"}) == ["game prompts", "opus", "ai games"]
