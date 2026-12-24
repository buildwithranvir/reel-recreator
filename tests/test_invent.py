"""Animations the AI makes up itself: what is put right, what is refused, how they are drawn, and the loop of trying and correcting (with a pretend AI)."""
import copy
import random

import pytest

from reelforge.director import invent, motion

draws = pytest.mark.skipif(bool(motion.ready()), reason=motion.ready() or "ready")
LINE = "When the desk is full the oldest pages fall off and it forgets them"


def plan(**more) -> dict:
    return copy.deepcopy({
        "see": "s", "title": "It *forgets* you", "layout": "row",
        "blocks": [{"id": "a", "look": "window", "name": "Chat", "parts": [{"kind": "bubble_me", "text": "I'm allergic to nuts"}, {"kind": "meter", "text": "Memory", "value": 20}]},
                   {"id": "b", "look": "card", "name": "Forgotten", "icon": "trash-2", "parts": []}],
        "links": [{"from": "a", "to": "b", "look": "flow"}],
        "beats": [{"word": "full", "act": "fill", "on": "a2", "value": 100}, {"word": "oldest", "act": "focus", "on": "a1"}, {"word": "fall", "act": "drop", "on": "a1"},
                  {"word": "forgets", "act": "bad", "on": "b"}]} | more)


def shot(p: dict, dur=6.0, shape="wide", **kw) -> motion.Shot:
    return motion.Shot("studio", {"plan": invent.tidy(p, LINE), "words": [[w, 0.2 + i * 0.38] for i, w in enumerate(LINE.split())]}, dur, shape, **kw)


def test_every_lesson_keeps_its_own_rules():
    for x in invent.lessons():
        p = invent.tidy(x["plan"], x["line"])
        assert len(p["beats"]) == len(x["plan"]["beats"]), x["line"]
        assert invent.faults(p, x["line"]) == [], x["line"]


def test_lessons_are_mixed_and_of_different_layouts():
    a, b = (invent.teach(random.Random(k)) for k in (1, 2))
    assert a != b and a.count("SPOKEN:") == 4


def test_what_can_be_put_right_is_put_right():
    p = plan(title="It *forgets you", layout="hub")
    p["blocks"][0]["parts"] += [{"kind": "ring", "text": "", "value": 73}, {"kind": "row", "text": " "}, {"kind": "icons", "text": "Mail, no-such-icon|bot"}, {"kind": "number", "text": "many"}]
    p["beats"] += [{"word": "banana", "act": "bad", "on": "a"}, {"word": "off", "act": "send", "on": "a1", "to": "a"}, {"word": "off", "act": "drop", "on": "e4"}, {"word": "desk", "act": "focus", "on": "a4"}]
    q = invent.tidy(p, LINE)
    kinds = [(x["id"], x["kind"], x["text"]) for x in q["blocks"][0]["parts"]]
    assert kinds[2:] == [("a3", "meter", ""), ("a4", "icons", "mail|bot"), ("a5", "text", "many")]  # 73 % was never said; the empty row is gone
    assert [e["word"] for e in q["beats"]] == ["desk", "full", "oldest", "fall", "forgets"] or [e["word"] for e in q["beats"]] == ["full", "oldest", "fall", "forgets"]
    assert q["title"] == "It forgets you" and q["layout"] == "row"


def test_weak_plans_are_refused_with_a_reason():
    say = lambda p: " / ".join(invent.faults(invent.tidy(p, LINE), LINE))
    assert say(plan()) == ""
    assert "numbers nobody said" in say(plan(title="It forgets *97%*"))
    assert "too little happens" in say(plan(beats=[{"word": "full", "act": "focus", "on": "a"}] * 5))
    p = plan()
    p["blocks"][0]["parts"][0]["text"] = "Old page 1"
    assert "placeholders" in say(p)


@draws
def test_all_kinds_and_all_events_are_drawn_in_both_shapes(tmp_path):
    texts = {"code": "ask()|check()", "icons": "mail|bot", "chips": "fast|free", "number": "$1,200", "icon": "", "bars": "Paid 90|Yours 60", "huge": "60 lines", "draw": "M10 90 L50 10 L90 90 Z"}
    parts = [{"kind": k, "text": texts.get(k, "Some words"), "icon": "mail", "n": 9, "value": 60} for k in invent.KINDS]
    shots = []
    for i in range(0, len(parts), 4):
        p = plan(blocks=[{"id": "a", "look": "card", "name": "One", "parts": parts[i:i + 2]}, {"id": "b", "look": "solid", "name": "Two", "parts": parts[i + 2:i + 4]}], links=[])
        acts = invent.ACTS[i:i + 4]
        p["beats"] = [{"word": w, "act": a, "on": o, "to": "b" if o == "a1" else "a", "text": "New", "value": 3} for a, w, o in zip(acts, ("desk", "oldest", "fall", "forgets"), ("a1", "b1", "a1", "b"))]
        shots += [(f"{s}{i}", motion.Shot("studio", {"plan": p | {"blocks": [{**b, "parts": [{**x, "id": f"{b['id']}{k + 1}"} for k, x in enumerate(b["parts"])]} for b in p["blocks"]]}, "words": shot(plan()).props["words"]}, 6.0, s))
                  for s in ("wide", "tall")]
    for name, (faults, sheet) in invent.look(shots, tmp_path).items():
        assert sheet and not [f for f in faults if "nothing happens" not in f and "mostly empty" not in f], (name, faults)


@draws
def test_a_picture_where_nothing_happens_is_noticed(tmp_path):
    r = invent.look([("still", shot(plan(beats=[]), 9.0)), ("good", shot(plan()))], tmp_path)
    assert any("nothing happens" in f for f in r["still"][0]) and r["good"][0] == []


@draws
@pytest.mark.parametrize("weak,asked", [(("idea1-0",), 3), (("idea1-0", "idea3-0"), 5)])
def test_it_corrects_itself_and_the_best_comes_first(tmp_path, weak, asked):
    """With two sound ideas nothing is made again; with one, the others get a second chance."""
    class Pretend:
        asked: list[str] = []

        def ask(self, system, text, *, schema=None, images=(), **kw):
            if schema is invent.IDEAS:
                return {"meaning": "m", "ideas": ["jar", "tower", "wave"]}
            if schema is invent.VERDICT:
                return {"see": "", "explains": 2 if any(w in images[0].name for w in weak) else 10 if "idea2" in images[0].name else 8, "clean": 8, "beautiful": 8, "fix": "make the jar bigger"}
            if "compares" in schema["properties"]:
                return {"meaning": "m", "compares": False, "better": "none of them", "worse": "none of them"}
            if "means" in schema["properties"]:
                return {k: {"is": "said", "instead": ""} for k in schema["properties"]}
            self.asked.append(text)
            return plan()

    b = Pretend()
    b.asked = []
    got = invent.invent(b, LINE, 6, tmp_path, words=shot(plan()).props["words"])
    assert got[0].idea == "tower" and invent.good(got[0]) and sum(map(invent.good, got)) == (2 if asked == 3 else 3)
    assert len(b.asked) == asked and ("make the jar bigger" in b.asked[-1]) == (asked > 3)


def test_ollama_stays_on_this_computer():
    from reelforge.director.brain import Ollama
    with pytest.raises(RuntimeError, match="only models on this computer"):
        Ollama("gemma4:31b-cloud")


def test_small_repairs_without_asking_again():
    line = "People paste one giant prompt and wonder why the answer is a mess."
    p = {"title": "One *mess*", "layout": "row", "links": [], "blocks": [
        {"id": "a", "look": "card", "parts": [{"kind": "row", "text": "Analyze 500 leads"}, {"kind": "row", "text": "Q3 report"}, {"kind": "input", "text": "Paste the brief here"}, {"kind": "row", "text": "AI is thinking..."}]},
        {"id": "b", "look": "card", "parts": [{"kind": "page", "text": "Terms of Service: Users can request a refund via mail"}, {"kind": "number", "text": "1"}]}],
        "beats": [{"word": "paste", "act": "send", "on": "a1", "to": "b"}, {"word": "mess", "act": "bad", "on": "a3"}, {"word": "mess", "act": "bad", "on": "b1"}]}
    q = invent.tidy(p, line)
    assert [x["text"] for x in q["blocks"][0]["parts"]] == ["Analyze leads", "Q3 report"]
    assert [x["text"] for x in q["blocks"][1]["parts"]] == ["Terms of Service"]
    assert [e["on"] for e in q["beats"]] == ["a1", "b1"]  # what is gone cannot be acted on


def test_a_real_file_name_is_no_placeholder():
    plan = lambda name: {"title": "It reads *everything*", "layout": "center", "links": [], "beats": [], "blocks": [{"id": "a", "look": "card", "name": "Notes", "parts": [{"id": "a1", "kind": "row", "text": name}]}]}
    lazy = lambda name: any("placeholder" in f for f in invent.faults(plan(name), "it reads it"))
    assert not lazy("Biology_Notes.pdf") and not lazy("exam-chapter-3.pdf")
    assert lazy("file_1.pdf") and lazy("my_text") and lazy("Data 1")


def test_a_small_graphic_may_say_less(tmp_path):
    q = invent.Try("x", {"title": "x"}, sheet=tmp_path, verdict={"explains": 2})
    assert not invent.good(q)
    q.small = True
    assert invent.good(q)


def test_a_bar_is_filled_and_not_the_line_above_it():
    p = {"see": "x", "title": "One file", "layout": "row", "links": [], "blocks": [{"id": "a", "look": "window", "name": "Browser", "parts": [{"kind": "row", "text": "Ollama.exe"}, {"kind": "meter", "text": "Downloading", "value": 0}]}],
         "beats": [{"word": "download", "act": "fill", "on": "a1", "value": 100}]}
    line = "you just download one file"
    q = invent.tidy(copy.deepcopy(p), line)
    assert q["beats"][0]["on"] == "a2" and "stays empty" not in " ".join(invent.faults(q, line))
    q["beats"] = []
    assert "stays empty" in " ".join(invent.faults(q, line))


def test_a_cross_never_stands_on_what_the_speaker_praises():
    class Hears:
        def ask(self, *a, **k):
            return {"meaning": "local is slower", "compares": True, "better": "Cloud", "worse": "Laptop"}
    p = {"blocks": [{"id": "a", "name": "Cloud", "parts": []}, {"id": "b", "name": "Laptop", "parts": []}], "beats": [{"word": "x", "act": "bad", "on": "a"}]}
    assert "Cloud" in invent.opposite(Hears(), p, "x")
    p["beats"][0]["act"] = "good"
    assert not invent.opposite(Hears(), p, "x")
    p["beats"][0]["on"] = "b"
    assert "Laptop" in invent.opposite(Hears(), p, "x")
    p["beats"] = []
    assert not invent.opposite(None, p, "x")  # nothing marked, nothing asked


def test_a_headline_that_misses_the_point_is_replaced_but_never_by_a_broken_one():
    class B:
        def __init__(self, **k): self.k = {"point": "", "fits": False, "again": False, "better": "Download *it* anywhere"} | k
        def ask(self, *a, **k): return self.k
    ask = lambda before=(), **k: invent.headline(B(**k), "Your data *stays*", "get it anywhere", list(before))
    assert ask() == "Download *it* anywhere"
    assert ask(fits=True) == "Your data *stays*" and ask(["Data at home"], fits=True, again=True) == "Download *it* anywhere"
    for bad in ("Free", "Get *it", "Save 90 percent", "one two three four five six seven"):
        assert ask(better=bad) == "Your data *stays*"
    assert ask(better="Download Ollama easily") == "Download Ollama *easily*" or ask(better="Download Ollama easily") == "Download *Ollama* easily"
    assert ask(["Download it anywhere"]) == "Your data *stays*"


def test_a_block_with_nothing_in_it_is_left_out_together_with_what_happens_to_it():
    p = invent.tidy({"see": "", "title": "Study *offline*", "ground": "night", "letters": "bold", "layout": "column", "links": [{"from": "a", "to": "b", "look": "line"}],
                     "blocks": [{"id": "a", "look": "pill", "parts": []}, {"id": "b", "look": "window", "parts": [{"kind": "row", "text": "Biology notes"}]}],
                     "beats": [{"word": "off", "act": "focus", "on": "a"}, {"word": "test", "act": "show", "on": "b"}, {"word": "notes", "act": "good", "on": "b1"}]}, "my wifi is off test me on notes")
    assert [b["look"] for b in p["blocks"]] == ["window"] and p["links"] == []
    assert {(e["act"], e["on"]) for e in p["beats"]} == {("show", "a"), ("good", "a1")}


def test_beside_the_speaker_the_form_itself_allows_only_what_fits():
    one, two = invent.script_schema("so it runs here", True)["properties"]["blocks"]["anyOf"]
    assert (one["maxItems"], one["items"]["properties"]["parts"]["maxItems"]) == (1, 4) and (two["maxItems"], two["items"]["properties"]["parts"]["maxItems"]) == (2, 2)
    assert invent.script_schema("so it runs here")["properties"]["blocks"]["maxItems"] == 6


def test_code_is_not_a_placeholder():
    p = {"title": "x", "blocks": [{"id": "a", "look": "window", "name": "quiz.py", "parts": [{"id": "a1", "kind": "row", "text": "def load_pdf()"}]}], "links": [], "beats": []}
    assert not [f for f in invent.faults(p, "a script", place="right") if "placeholder" in f]


def test_trifles_are_put_right_instead_of_throwing_the_idea_away():
    h = lambda t, *said: invent.honest(t, set(said))
    assert h("Analyzing notes....") == "Analyzing notes" and h("The Treaty of...") == "The Treaty of"
    assert h("$20/mo") == "Monthly fee" and h("$20/mo", 20.0) == "$20/mo" and h("Ollama $0/mo") == "Ollama Free"
    assert h("What was the 1923 treaty?") == "What was the treaty?" and h("$20.00") == "" and h("Q3 report") == "Q3 report"
    assert h("$1,200 per year") == "Yearly fee" and h("Llama-3-8B.gguf") == "Llama-3-8B.gguf"


def test_a_no_is_never_crossed_out():
    plan = {"see": "", "title": "Offline *AI*", "ground": "night", "letters": "bold", "layout": "column", "links": [],
            "blocks": [{"id": "a", "look": "card", "name": "Status", "parts": [{"kind": "text", "text": "No internet connection"}]}, {"id": "b", "look": "card", "parts": [{"kind": "row", "text": "Monthly fee"}]}],
            "beats": [{"word": "off", "act": "strike", "on": "a"}, {"word": "test", "act": "bad", "on": "a1"}, {"word": "notes", "act": "strike", "on": "b1"}]}
    p = invent.tidy(plan, "my wifi is off test me on notes")
    assert [e["act"] for e in p["beats"] if e["on"][0] == "a"] and all(e["act"] == "focus" for e in p["beats"] if e["on"][0] == "a")
    assert [e["act"] for e in p["beats"] if e["on"] == "b1"] == ["strike"]


def test_an_upright_picture_gets_its_small_graphics_below_the_face(tmp_path, monkeypatch):
    from reelforge.director import direct, make
    from reelforge.director.listen import Said
    seen = []

    def stop(*a, place, shape, **k):
        seen.append((shape, place))
        raise KeyboardInterrupt
    monkeypatch.setattr(invent, "invent", stop)
    m = direct.Moment(0.0, 3.0, "it runs here", [Said("it", 0.1, 0.4, 1.0)])
    for shape in ("tall", "wide"):
        with pytest.raises(KeyboardInterrupt):
            make.graphics(None, [{"id": "x", "m": m, "place": "right", "kind": "beside"}], "", make.Order(clips=[], shapes=[shape]), shape, tmp_path, lambda *a, **k: None)
    assert seen == [("tall", "bottom"), ("wide", "right")]
    assert "as wide as" in invent.around("bottom") and invent.around("full") == ""


def test_what_nobody_said_is_replaced_by_the_speakers_words():
    class B:
        def ask(self, system, text, schema=None, **k):
            assert "Study notes" not in text  # words that were spoken are not even asked about
            L = [q.split(". ", 1)[1] for q in text.split("ON SCREEN\n")[1].split("\n")]
            new = {"Photosynthesis": "My own notes", "What is mitosis?": "", "Send": "x"}
            return {"means": "", **{str(i + 1): {"is": "part" if q == "Send" else "invented", "instead": new[q]} for i, q in enumerate(L)}}
    p = {"see": "", "title": "x", "layout": "center", "links": [], "beats": [], "blocks": [{"id": "a", "look": "card", "name": "Study notes", "parts": [
        {"id": f"a{i}", "kind": "row", "text": q} for i, q in enumerate(("Photosynthesis", "What is mitosis?", "Send"), 1)]}]}
    q, left = invent.literal(B(), p, "it reads my study notes")
    assert [x["text"] for x in q["blocks"][0]["parts"]] == ["My own notes", "Send"] and not left and p["blocks"][0]["parts"][0]["text"] == "Photosynthesis"
    p["blocks"][0] |= {"name": "", "parts": [{"id": "a1", "kind": "row", "text": "What is mitosis?"}]}
    assert invent.literal(B(), p, "it reads my study notes")[1] == ["What is mitosis?"]  # nothing would be left: the design has to be made anew


def test_every_graphic_gets_other_colours():
    from reelforge.director import motion

    class B:
        def ask(self, *a, schema=None, **k):
            return {k: ["violet", "lime"] for k in schema["properties"]}
    for b in (None, B()):
        W = invent.worlds(b, ["x"] * 9, 5)
        assert len(W) == 9 and all(W[i] not in W[max(0, i - 3):i] for i in range(9)) and max(map(W.count, W)) <= 2
        assert len({motion.WORLDS[w][1] for w in W}) == 2
    assert invent.worlds(B(), ["x"], 1) == ["violet"]


def test_two_graphics_built_alike_are_noticed():
    p = plan()
    assert invent.alike(p, p) == 4 and invent.alike(p, {**p, "layout": "other", "blocks": p["blocks"][:1]}) < 3


def test_a_logo_only_when_its_name_was_spoken():
    assert invent.drawn("notion", "No Internet", "my wi-fi is off") == "wifi-off" and invent.drawn("ollama", "x", "you need Ollama") == "ollama"
    assert invent.drawn("make", "Script", "what should we make") == "file-text" and invent.drawn("clock", "", "") == "clock" and {i for _, i in invent.MEANT} <= set(invent.icons())


def test_one_huge_thing_leads_when_asked_for():
    q = invent.script_schema("it is free", True, hero=True)["properties"]["blocks"]
    a, b = q["prefixItems"]
    assert a["properties"]["look"]["enum"] == ["bare"] and a["properties"]["parts"]["items"]["properties"]["kind"]["enum"] == invent.HEROES and b["properties"]["parts"]["maxItems"] == 2


def test_the_ai_falling_over_for_a_moment_does_not_cost_the_video(monkeypatch):
    import io
    import urllib.error

    from reelforge.director import brain
    b = brain.Ollama.__new__(brain.Ollama)
    b.host, b.model, b.room, b.layers, b.awake = "http://127.0.0.1:1", "gemma4:12b", 4096, None, True
    monkeypatch.setattr(brain.time, "sleep", lambda s: None)
    monkeypatch.setattr(brain.speed, "unslow", lambda *a: None)
    monkeypatch.setattr(b, "close", lambda: None)
    calls = []

    def answer(code: int, times: int):
        def go(*a):
            calls.append(1)
            if len(calls) <= times:
                raise urllib.error.HTTPError("u", code, "m", None, io.BytesIO())
            return '{"a": 1}'
        calls.clear()
        monkeypatch.setattr(b, "_answer", go)

    answer(500, 1)
    assert b.ask("s", "t", schema={"type": "object"}) == {"a": 1} and len(calls) == 2
    answer(500, 9)
    with pytest.raises(OSError):
        b.ask("s", "t")
    assert len(calls) == 3
    answer(404, 9)  # a mistake of ours does not get better by asking again
    with pytest.raises(OSError):
        b.ask("s", "t")
    assert len(calls) == 1
