"""The start and the end screen, the director, the showpieces and the design of the subtitles."""
import copy
import json

import numpy as np
import pytest

from reelforge.director import assemble, brief, captions, invent, motion, screens
from reelforge.director.listen import Said

draws = pytest.mark.skipif(bool(motion.ready()), reason=motion.ready() or "ready")
END = {"see": "s", "title": "More *AI* for you", "layout": "column", "links": [], "blocks": [
    {"id": "a", "look": "bare", "parts": [{"id": "a1", "kind": "swarm", "text": "", "icon": "laptop"}]}, {"id": "b", "look": "bare", "parts": [{"id": "b1", "kind": "button", "text": "Subscribe", "icon": "bell"}]}],
    "beats": [{"word": "more", "act": "change", "on": "a1", "text": "brain"}, {"word": "runs", "act": "focus", "on": "b1"}, {"word": "your", "act": "press", "on": "b1"}, {"word": "laptop", "act": "shock", "on": "a1"}]}
LINE = "Subscribe for more AI that runs on your own laptop"


class Writer:
    def __init__(self, line):
        self.line, self.asked = line, 0

    def ask(self, *a, **k):
        self.asked += 1
        return {"line": self.line}


def test_the_end_line_always_asks_to_subscribe_and_names_the_channel():
    assert screens.write(Writer("More free AI every week 🚀"), "end", "", "", {"handle": "@me"}) == "Subscribe. More free AI every week. @me"
    b = Writer("x")
    assert screens.write(b, "end", "", "", {"ending": "Subscribe and see you soon"}) == "Subscribe and see you soon" and b.asked == 0  # their own words are taken as they are
    assert screens.write(Writer("Can AI run without the internet?"), "start", "", "", {"handle": "@me", "ending": "Bye"}) == "Can AI run without the internet?"


@pytest.mark.parametrize("which", ["start", "end"])
@pytest.mark.parametrize("n", [1, 6, 20])
def test_a_screen_lies_outside_the_speech_and_leaves_time_to_read(which, n):
    m = screens.moment(which, " ".join(["word"] * n), 60.0)
    assert (m.a, m.b) == ((-screens.LONG["start"], 0) if which == "start" else (60, 60 + screens.LONG["end"]))
    assert m.a < m.words[0].a and m.words[-1].b < m.b - 1 and len({w.id for w in m.words}) == n and {w.id.split("/")[0] for w in m.words} == {which}


def test_the_subscribe_button_has_to_be_there_pressed_and_whole():
    assert screens.faults(END, "end") == [] and screens.faults(END, "start") == [] and screens.faults(END, "") == []
    p = copy.deepcopy(END)
    p["beats"].pop(2)
    assert "nobody presses" in screens.faults(p, "end")[0]
    p["beats"].append({"word": "laptop", "act": "burst", "on": "b"})
    assert any("stay whole" in f for f in screens.faults(p, "end"))
    p["blocks"].pop()
    assert "no part of the kind" in screens.faults(p, "end")[0]


def test_the_notes_under_a_screen_are_soft_and_fade_out():
    for which in screens.LONG:
        x = screens.tune(screens.LONG[which], assemble.SR, which, [0.5, 2.0], 3)
        assert len(x) == round(screens.LONG[which] * assemble.SR) and 0.03 < np.abs(x).max() < 0.5 and abs(x[0]) < 0.01 and abs(x[-1]) < 0.01


def test_what_happens_is_found_by_its_word():
    assert screens.hits({"plan": END, "words": [[w, i / 2] for i, w in enumerate(LINE.split())]}) == [1.0, 2.5, 3.5, 4.5]


@draws
def test_a_button_can_be_pressed_in_both_shapes(tmp_path):
    p = invent.tidy(END, LINE)
    W = [[w, 0.3 + i * 0.45] for i, w in enumerate(LINE.split())]
    for name, (faults, sheet) in invent.look([(s, motion.Shot("studio", {"plan": p, "words": W}, 7.0, s)) for s in ("wide", "tall")], tmp_path).items():
        assert sheet and not faults, (name, faults)


# ---- the director
def order(made="swarm"):
    pic = lambda m: {"hero": "Wi-Fi", "made": m, "icon": "wifi", "happens": [{"word": "off", "thing": "Wi-Fi", "does": "is crossed out", "to": "leftover"}, {"word": "test", "thing": "notes", "does": "flies into", "to": "AI"}]}
    return {"means": "m", "must": [{"thing": "Wi-Fi", "word": "off"}], "title": "No internet", "one": pic(made)}


def test_the_director_orders_only_what_can_be_drawn():
    assert set(brief.DOES.values()) <= set(invent.ACTS) and set(brief.MADE) - {"cards", "bars"} <= set(invent.HEROES)
    one = brief.idea(order())
    assert "icon wifi" in one and "notes flies into AI (act move_into)" in one and "leftover" not in one and "Wi-Fi" in brief.facts(order())


@draws
def test_the_designer_builds_what_the_director_orders(tmp_path):
    """Its own ideas and the picture of the director compete, both keep to what was named, and the end screen gets its button."""
    asked = []

    class B:
        def ask(self, system, text, *, schema=None, **kw):
            P = schema["properties"]
            if "ideas" in P:
                assert "NAMED IN THIS SENTENCE" in system
                return {"meaning": "m", "ideas": ["one", "two", "three"]}
            if "explains" in P:
                return {"see": "", "explains": 8, "clean": 8, "beautiful": 8, "fix": "", "wrong": []}
            if "blocks" in P:
                asked.append((system, text))
                return copy.deepcopy(END)
            return {k: {"is": "said", "instead": ""} if k != "means" else "" for k in P}
    q = json.loads(json.dumps(order()).replace('"off"', '"more"').replace('"test"', '"your"'))
    got = invent.invent(B(), LINE, 7, tmp_path, words=[[w, 0.3 + i * 0.45] for i, w in enumerate(LINE.split())], orders=q, screen="end")
    assert invent.good(got[0]) and len(got) == 3 and "END SCREEN" in asked[0][0] and "NAMED IN" in asked[0][1] and "DIRECTOR" not in asked[0][1] and "THE DIRECTOR SUGGESTS" in asked[2][1] and "Subscribe button" in asked[2][1]


def test_a_broken_answer_of_the_director_leaves_the_moment_to_the_designer():
    class B:
        def ask(self, *a, **k):
            raise ValueError
    assert brief.video(B(), [{"id": "1", "text": "some words here", "place": "full"}], "s") == {}


# ---- the showpieces are there to learn from, not to be used
def test_a_showpiece_is_never_taken_as_it_is():
    for name, m in invent.masters().items():
        assert invent.copied(m["plan"]), name
    assert not invent.copied(invent.tidy(END, LINE))


# ---- the subtitles
def test_the_letters_of_a_strong_word_follow_what_it_says():
    d = captions.Design({"come": {"pop": 1}, "letters": {"sans": 1}}, (0.2, 0.3, 1.0), seed=1, feels={"a": "money", "b": "warning"})
    a, b = d.strong("a", False), d.strong("b", False)
    assert a["look"] in captions.LOOKS["money"] and b["look"] in captions.LOOKS["warning"]


def test_every_look_can_be_painted_in_every_moment():
    from reelforge.director import polish
    for look in captions.PAINT:
        pic = np.full((400, 900, 3), 90, np.uint8)
        w = {"t": "easy", "font": captions.FONTS["sans"][0], "size": 120, "track": -0.03, "key": 1, "x": 200, "y": 240, "a": 0, "b": 60, "look": look, "come": "pop", "tone": (0.2, 0.4, 1.0), "from": 0}
        for f in (0, 3, 30):
            polish.write(pic, [w], f)
        assert pic.std() > 3, look


def test_yellow_light_is_taken_back_only_as_far_as_it_was_measured():
    wall = lambda b: np.full((60, 80, 3), (150 - b, 150, 150), np.uint8)
    assert assemble.cast(wall(0)) == 0 and assemble.cast(wall(20)) > 4 and assemble.cast(np.zeros((60, 80, 3), np.uint8)) == 0
    clip = lambda y, hdr=False: assemble.Clip(None, 1920, 1080, (0.5, 0.4), hdr, y)
    assert assemble.grade(clip(None)) == assemble.grade(clip(8, True)) == "" and "bm=0.050" in assemble.grade(clip(8)) and "bm=0.060" in assemble.grade(clip(40))


def test_beside_the_speaker_only_one_thing_is_made_of_light():
    p = {"blocks": [{"id": "a", "look": "bare", "parts": [{"id": "a1", "kind": "core", "text": "AI"}]}, {"id": "b", "look": "bare", "name": "Notes", "parts": [{"id": "b1", "kind": "core", "text": ""}]}]}
    assert [(b["look"], b["parts"][0]["kind"], b["parts"][0]["text"]) for b in invent.one_light(p)["blocks"]] == [("bare", "core", "AI"), ("card", "row", "Notes")]


def test_a_font_is_only_used_when_it_has_every_letter():
    assert captions.spells("PlayfairDisplay-900", "₹500") and not captions.spells("DMSerifDisplay-400", "₹500") and not captions.spells("NoSuchFont-400", "a")
    d = captions.Design({}, seed=1, feels={"a": "calm"})
    d.cast["calm"] = "DMSerifDisplay-400"
    assert d.strong("a", False, "free")["font"] == "DMSerifDisplay-400" and d.strong("a", False, "₹500")["font"] == "InterTight-800"
    assert all(not f.endswith("i") and captions.spells(f, "Khata hai 500?") for L in captions.CAST.values() for f in L)  # upright ones, all there


def test_a_huge_word_stands_behind_the_head_now_and_then():
    from reelforge.director import polish
    words = [Said(t, a, a + 0.5, 1.0, t) for t, a in (("internet", 1.0), ("private", 5.0), ("computer", 14.0), ("AI", 30.0), ("locally", 50.0))]
    L = [(w.a, w.a + 2, [w]) for w in words]
    K = [{"ids": [w.id], "power": 2} for w in words]
    got = polish.across_when(K, L, [(49.0, 55.0)])
    assert [w.text for w, *_ in got] == ["internet", "computer"]  # not too close, not too short, not over a graphic
    q = polish.across(*got[0], (0.5, 0.35), {"look": "chrome", "font": "Anton-400"})[0]
    W, H = polish.SIZES["wide"]
    assert q["t"] == "INTERNET" and q["x"] >= 0.03 * W and q["x"] + polish.width(q["t"], q["font"], q["size"], q["track"]) <= 0.97 * W and q["y"] - 0.8 * q["size"] > 0


def test_a_start_screen_is_a_huge_title_and_one_thing_and_moves_until_the_end():
    line = "Setup a free offline AI to quiz your notes"
    good = {"title": "Your *private* AI", "blocks": [{"id": "a", "look": "bare", "parts": [{"id": "a1", "kind": "swarm", "text": ""}]}], "beats": [{"word": "notes", "act": "burst", "on": "a1"}]}
    assert screens.faults(good, "start", line) == []
    window = good | {"blocks": [{"id": "a", "look": "window", "parts": [{"id": f"a{i}", "kind": "row", "text": "x"} for i in range(4)]}]}
    assert any("no list" in f for f in screens.faults(window, "start", line))
    assert any("nothing happens at the end" in f for f in screens.faults(good | {"beats": [{"word": "free", "act": "burst", "on": "a1"}]}, "start", line))
    form = invent.script_schema(line, hero=True, screen="start")["properties"]["blocks"]
    assert form["maxItems"] == 2 and form["minItems"] == 1


def test_an_end_screen_shows_the_name_large_and_never_says_what_a_thing_is():
    line = "Subscribe for MORE. @somebody"
    p = {"title": "Join the *Build*", "blocks": [
        {"id": "a", "look": "bare", "name": "Call to Action", "parts": [{"id": "a1", "kind": "text", "text": "Subscribe for MORE"}]},
        {"id": "b", "look": "pill", "name": "Handle", "icon": "user", "parts": [{"id": "b1", "kind": "row", "text": "@somebody", "icon": "user"}]},
        {"id": "c", "look": "card", "name": "", "parts": [{"id": "c1", "kind": "button", "text": "Subscribe"}]}], "beats": [{"word": "more", "act": "press", "on": "c1"}]}
    q = screens.settle(p, "end")
    assert not any(b["name"] for b in q["blocks"]) and q["blocks"][1]["parts"][0]["kind"] == "text" and q["blocks"][1]["look"] == "bare"
    assert [f for f in screens.faults(q, "end", line)] == ["the button says Subscribe already: take out the other text that says it again"]
    q["blocks"].pop(1)
    assert any("@somebody is missing" in f for f in screens.faults(q, "end", line))


def test_the_huge_word_leaves_before_the_next_graphic():
    from reelforge.director import polish
    w = Said("exams,", 33.2, 33.7, 1.0, "x")
    L, K = [(32.3, 33.8, [w])], [{"ids": ["x"], "power": 2}]
    [(got, a, b)] = polish.across_when(K, L, [(34.03, 36.9)])
    assert got is w and a == 33.2 and 33.95 <= b < 34.03
    assert polish.across_when(K, L, [(33.6, 36.9)]) == [] and polish.across_when(K, L, [(30, 33.5)]) == []


def test_the_head_hides_only_the_edge_of_the_huge_word():
    from reelforge.director import polish
    W = polish.SIZES["wide"][0]
    for face in (0.3, 0.45, 0.6):
        [q] = polish.across(Said("first", 1, 1.4, 1.0, "x"), 1.0, 2.5, (face, 0.4), {"look": "chrome", "font": "Anton-400"})
        a, z = q["x"], q["x"] + polish.width(q["t"], q["font"], q["size"], q["track"])
        hidden = min(z, (face + 0.115) * W) - max(a, (face - 0.115) * W)
        assert hidden <= 0.4 * (z - a) / 5 and a >= 0.02 * W and z <= 0.98 * W and q["size"] >= 170


def test_a_screen_says_nothing_twice_and_has_no_empty_box():
    p = {"title": "Get *MORE* here", "links": [{"from": "a", "to": "b", "look": "line"}], "blocks": [
        {"id": "a", "look": "bare", "parts": [{"id": "a1", "kind": "swarm", "text": "@"}]},
        {"id": "b", "look": "card", "parts": [{"id": "b1", "kind": "button", "text": "Subscribe"}]},
        {"id": "c", "look": "bare", "parts": [{"id": "c1", "kind": "huge", "text": "MORE"}]}],
        "beats": [{"word": "more", "act": "press", "on": "b1"}, {"word": "more", "act": "show", "on": "c"}]}
    q = screens.settle(p, "end")
    assert [b["id"] for b in q["blocks"]] == ["a", "b"] and q["blocks"][1]["look"] == "bare" and len(q["beats"]) == 1 and not q["links"]
