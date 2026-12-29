"""Changes after the first cut: by hand and in the user's own words. Only what they touch is made again."""
import json

import numpy as np
import pytest

from reelforge.director import assemble, edits, invent, learn, make, post, motion, polish
from reelforge.director.listen import Heard, Said
from reelforge.errors import ReelForgeError
from tests.test_direct import words

PLAN = {"see": "a chat", "title": "It *forgets*", "layout": "center", "links": [], "blocks": [{"id": "a", "look": "card", "name": "Chat", "parts": [{"id": "a1", "kind": "row", "text": "Hello there"}]}],
        "beats": [{"word": "one", "act": "change", "on": "a1", "text": "Bye"}]}


def talk():
    W = words("This is the opening line of it. ", 1.0) + words("Here a model has two parts and one of them forgets a lot. ", 5.0) + words("And here is the last line of all. ", 12.0) + words("बस इतना ही था आज के लिए. ", 17.0)
    h = Heard(W, np.full(2200, -65.0), "en", 22)
    for w in W:
        h.loud[int(w.a * 100):int(w.b * 100)] = -15
    return h


class Gemma:
    """Answers like the real one, and counts what it was asked."""
    asked, opened = [], 0
    ops: list = []

    def __enter__(self):
        Gemma.opened += 1
        return self

    def __exit__(self, *_):
        pass

    def ask(self, system, text, schema=None, **k):
        P = schema["properties"]
        Gemma.asked.append(next(iter(P)))
        if "about" in P:
            return {"about": "models"}
        if "fixes" in P:
            return {"fixes": []}
        if "keys" in P:
            return {"keys": [{"line": 1, "words": "opening line", "power": 2}]}
        if "moments" in P:
            return {"moments": [{"first": 2, "last": 2, "helps": 9}]}
        if "instructions" in P:
            return {"instructions": Gemma.ops}
        return {i: "bas" for i in P}


@pytest.fixture()
def work(tmp_path, monkeypatch):
    clip = tmp_path / "a.mp4"
    clip.write_text("x")
    Gemma.asked, Gemma.opened, Gemma.ops = [], 0, []
    made = {"new": 0, "changed": [], "film": 0}
    monkeypatch.setattr(make, "hear", lambda *a: [talk()])
    monkeypatch.setattr(make, "check_words", lambda *a: [])
    monkeypatch.setattr(post, "texts", lambda *a: {"titles": ["a title"], "captions": [], "descriptions": []})

    def fake_invent(*a, **k):
        made["new"] += 1
        return [invent.Try("x", json.loads(json.dumps(PLAN)), sheet=tmp_path, verdict={"explains": 8})]

    def fake_change(b, line, dur, folder, plan, wish, **k):
        made["changed"].append((bool(plan), wish))
        return ({}, ["it broke"]) if "impossible" in wish else ({**PLAN, "title": wish}, [])
    monkeypatch.setattr(invent, "invent", fake_invent)
    monkeypatch.setattr(invent, "change", fake_change)

    def fake_draw(G, o, shape, work, look=None):
        out = []
        for g in G:
            if g["plan"]:
                f = work / f"{make._stamp(g['plan'], look)}.mp4"
                f.write_text("x")
                out.append((g["a"], g["b"], f))
        return out
    monkeypatch.setattr(make, "draw", fake_draw)
    monkeypatch.setattr(assemble, "look_at", lambda p: assemble.Clip(p, 1920, 1080, (0.5, 0.4), False))
    monkeypatch.setattr(assemble, "voice", lambda *a: np.zeros(100, np.float32))
    monkeypatch.setattr(assemble, "master", lambda *a: None)
    monkeypatch.setattr(polish, "can_cut_out", lambda: False)
    monkeypatch.setattr(polish, "draw", lambda segments, *a: made.update(film=made["film"] + 1, segments=segments) or [])
    monkeypatch.setattr(polish, "join", lambda films, sound, out: out.write_text("video"))
    monkeypatch.setattr(assemble, "inspect", lambda *a: [])
    w = tmp_path / "work"
    run = lambda: make.make(make.Order(clips=[clip], beside=0), w, Gemma)
    board = lambda: edits.read(w / "board.json")
    E = edits.Edits(w)
    do = lambda **op: E.change(edits.do(op, board()))
    return run, board, do, E, made


def test_the_board_shows_the_whole_video(work):
    run, board, do, E, made = work
    r = run()
    b = board()
    assert r["v"] == 0 and len(b["lines"]) == 4 and all(x["keep"] and x["at"] is not None for x in b["lines"])
    assert [g["state"] for g in b["graphics"]] == ["done"] and b["graphics"][0]["words"] == {"title": "It *forgets*", "a": "Chat", "a1": "Hello there", "beat0": "Bye"}
    assert abs(b["film"][-1]["b"] - b["seconds"]) < 0.01 and abs(len(b["wave"]) - b["seconds"] * 10) < 5
    got = [i for s in b["subtitles"]["wide"] for i in s["ids"]]
    assert got == [w[0] for w in b["words"]]  # every word belongs to exactly one subtitle
    assert all(ord(c) < 0x900 for w in b["words"] for c in w[1])


def test_the_film_has_big_words_floating_graphics_and_transitions(work):
    run, board, do, E, made = work
    run()
    S = made["segments"]
    you = [s for s in S if s["kind"] == "you"]
    assert abs(sum(s["n"] for s in S) - board()["seconds"] * 30) <= 1 and S[0]["tin"] is None and S[-1]["tout"] is None
    assert [s["kind"] for s in S].count("graphic") == 1 and all(p["tout"] == q["tin"] for p, q in zip(S, S[1:]))
    big = [w["t"] for s in you for w in s["words"] if w["key"]]
    assert big == ["opening", "line"] and max(w["size"] for w in you[0]["words"] if w["key"]) > 1.5 * min(w["size"] for w in you[0]["words"])
    assert any(len(s["keys"]) > 1 for s in you)  # the camera goes closer on what matters


def test_it_learns_once_from_every_video_and_from_what_the_user_takes_out(work):
    run, board, do, E, made = work
    run()
    d = learn.know()
    assert d["videos"] == 1
    do(do="graphic_ask", id=board()["graphics"][0]["id"], text="bigger please")
    run()
    run()
    d = learn.know()
    assert d["videos"] == 1 and [w for w in d["wishes"] if "bigger please" in w] == d["wishes"]
    do(do="graphic_gone", id=board()["graphics"][0]["id"])
    run()
    assert any("Took this out" in w for w in learn.know()["wishes"]) and "bigger please" in learn.advice()


def test_only_what_was_changed_is_made_again(work):
    run, board, do, E, made = work
    run()
    before, asked = board(), len(Gemma.asked)
    opened = Gemma.opened
    do(do="line", id=before["lines"][0]["id"], keep=False)  # an earlier line goes: everything after it moves
    run()
    b = board()
    assert len(Gemma.asked) == asked and Gemma.opened == opened and made["new"] == 1  # no thinking at all
    assert b["seconds"] < before["seconds"] - 1 and b["graphics"][0]["a"] < before["graphics"][0]["a"] - 1 and b["graphics"][0]["state"] == "done"
    assert not b["lines"][0]["keep"] and b["lines"][0]["why"] == "you took it out"
    s = b["subtitles"]["wide"][0]
    do(do="words", ids=s["ids"], text="Completely other words stand here now")
    run()
    assert board()["subtitles"]["wide"][0]["text"].startswith("Completely other words") and made["new"] == 1  # also when it is said during a graphic
    E.undo()
    E.undo()
    run()
    assert board()["lines"] == before["lines"] and board()["subtitles"] == before["subtitles"] and len(Gemma.asked) == asked
    with pytest.raises(ReelForgeError):
        E.undo()


def test_graphics_by_hand(work):
    run, board, do, E, made = work
    run()
    g = board()["graphics"][0]
    first = g["files"]["wide"]
    do(do="graphic_words", id=g["id"], words={"a1": "Good morning", "nonsense": "x"})
    run()
    g = board()["graphics"][0]
    assert g["words"]["a1"] == "Good morning" and g["files"]["wide"] != first and made["changed"] == []
    do(do="graphic_ask", id=g["id"], text="make it a phone")
    run()
    assert made["changed"] == [(True, "make it a phone")] and board()["graphics"][0]["words"]["title"] == "make it a phone" and board()["graphics"][0]["asked"] == ["make it a phone"]
    do(do="graphic_ask", id=g["id"], text="something impossible")
    run()
    assert board()["graphics"][0]["words"]["title"] == "make it a phone" and "did not work out" in board()["graphics"][0]["note"]
    do(do="graphic_gone", id=g["id"], gone=True)
    r = run()
    assert board()["graphics"][0]["state"] == "gone" and r["graphics"]["wide"] == []
    do(do="graphic_gone", id=g["id"], gone=False)
    r = run()
    assert len(made["changed"]) == 2 and r["graphics"]["wide"][0]["used"]  # it was kept
    do(do="add", id=board()["lines"][2]["id"], text="a door that closes")
    run()
    assert made["changed"][-1] == (False, "a door that closes") and [q["state"] for q in board()["graphics"]] == ["done", "done"] and made["new"] == 1
    do(do="look", accent="#FF5500")
    run()
    assert made["new"] == 1 and len(made["changed"]) == 3  # a new colour is drawn, not thought of again
    with pytest.raises(ReelForgeError):
        do(do="graphic_ask", id="9:9", text="x")
    with pytest.raises(ReelForgeError):
        do(do="format_the_disk")


def test_in_the_users_own_words(work):
    run, board, do, E, made = work
    run()
    op = lambda do, number=0, text="", to="": {"do": do, "number": number, "text": text, "to": to}
    Gemma.ops = [op("cut_line", 3), op("change_graphic", 1, "bigger phone"), op("fix_words", 0, "opening line", "first line"), op("cannot", 0, "louder music"), op("cut_line", 99)]
    E.ask("take out the last line, make the phone bigger, it is called first line, and louder music")
    run()
    b, q = board(), E.read()["requests"][0]
    assert q["state"] == "done" and "Cut out" in q["answer"] and "Not possible here yet: louder music" in q["answer"]
    assert not b["lines"][2]["keep"] and made["changed"] == [(True, "bigger phone")] and "first line" in b["subtitles"]["wide"][0]["text"]
    Gemma.ops = [op("other_graphic", 1, "a phone that rings"), op("cut_line", 3), op("cannot", 0, "no line about cats")]
    E.ask("make it again with a phone that rings, cut the last line and the one about cats")
    run()
    q = E.read()["requests"][1]["answer"]
    assert made["changed"][-1] == (False, "a phone that rings") and "left out already" in q and "No line about cats was found" in q
    Gemma.ops = [op("cannot", 0, "a zoom")]
    E.ask("zoom in")
    run()
    assert E.read()["requests"][2]["state"] == "failed" and Gemma.asked.count("instructions") == 3


def test_a_change_while_it_works_is_taken_in(work, monkeypatch):
    run, board, do, E, made = work
    think = invent.invent

    def meanwhile(*a, **k):
        monkeypatch.setattr(invent, "invent", think)
        do(do="line", id=board()["lines"][3]["id"], keep=False)  # the user, while the graphic is being made
        return think(*a, **k)
    monkeypatch.setattr(invent, "invent", meanwhile)
    r = run()
    assert r["v"] == 1 and not board()["lines"][3]["keep"] and made["new"] == 1 and made["film"] == 1  # one film, with the change in it


def test_words_in_the_time_of_others():
    W = [Said("answer", 1.0, 1.4, 1, "0:1"), Said("them", 1.4, 1.6, 1, "0:2"), Said("now", 1.7, 2.0, 1, "0:3")]
    out = make.reword(W, ["0:1", "0:2"], "please download them all")
    assert [w.text for w in out] == ["please", "download", "them", "all", "now"] and len({w.id for w in out}) == 5
    assert out[0].a == 1.0 and out[3].b <= 1.6 and all(p.b <= q.a + 0.001 for p, q in zip(out, out[1:]))
    assert [w.text for w in make.reword(out, [w.id for w in out[:4]], "download")] == ["download", "now"]
    assert [w.text for w in make.reword(W, ["0:1", "0:2"], "")] == ["now"] and make.reword(W, ["7:7"], "x") == W


def test_words_that_begin_together_stay_two(work, monkeypatch):
    run, board, do, E, made = work
    h = talk()
    h.words[10].a = h.words[9].a
    monkeypatch.setattr(make, "hear", lambda *a: [h])
    run()
    ids = [w[0] for w in board()["words"]]
    assert len(set(ids)) == len(ids) and [w[1] for w in board()["words"]][:20] == [w.text for w in h.words][:20]


def test_a_missing_voice_is_noticed(tmp_path, monkeypatch):
    from reelforge.director import listen
    from reelforge.director.roughcut import rough
    h = talk()
    P = rough([h]).pieces
    loud = np.concatenate([h.loud[round(p.a * 100):round(p.b * 100)] for p in P])
    monkeypatch.setattr(listen, "sound", lambda p: None)
    monkeypatch.setattr(listen, "loudness", lambda a: loud + 3)
    assert make.check_words(tmp_path, [h], P) == []
    hole = loud.copy()
    hole[300:400] = -70
    monkeypatch.setattr(listen, "loudness", lambda a: hole)
    assert "0:03" in make.check_words(tmp_path, [h], P)[0]


def test_a_start_and_an_end_screen_only_when_they_were_ordered(work, tmp_path):
    """They lie around the speech: no time in the video changes, and what is finished stays when they come later."""
    run, board, do, E, made = work
    run()
    before = board()
    assert before["lead"] == before["tail"] == {"wide": 0.0} and made["new"] == 1

    class Writes(Gemma):
        def ask(self, system, text, schema=None, **k):
            return {"line": "Subscribe for more about models"} if "line" in schema["properties"] else super().ask(system, text, schema, **k)
    r = make.make(make.Order(clips=[tmp_path / "a.mp4"], beside=0, end=True, start=True), tmp_path / "work", Writes)
    b = board()
    assert [g["id"] for g in b["graphics"]][0] == "start" and b["graphics"][-1]["id"] == "end" and made["new"] == 3
    assert b["lead"] == {"wide": 4.4} and b["tail"] == {"wide": 7.0} and b["subtitles"] == before["subtitles"] and abs(r["seconds"] - b["seconds"] - 11.4) < 0.02
    S = made["segments"]
    assert S[0]["kind"] == S[-1]["kind"] == "graphic" and S[0]["a"] == -132 and abs(sum(s["n"] for s in S) - r["seconds"] * 30) <= 2
    do(do="graphic_gone", id="start")
    r = make.make(make.Order(clips=[tmp_path / "a.mp4"], beside=0, end=True, start=True), tmp_path / "work", Writes)
    assert board()["lead"] == {"wide": 0.0} and board()["tail"] == {"wide": 7.0} and made["new"] == 3


def test_what_is_wanted_is_the_same_again_after_an_undo(work):
    run, board, do, E, made = work
    run()
    assert board()["wanted"] == edits.wanted(E.read())
    do(do="line", id=board()["lines"][0]["id"], keep=False)
    assert board()["wanted"] != edits.wanted(E.read())
    E.undo()
    assert board()["wanted"] == edits.wanted(E.read()) and E.read()["v"] == 2


def test_a_number_means_the_same_graphic_for_the_ai_as_on_the_page():
    G = [{"id": "start", "text": "Hello", "state": "done"}, {"id": "0:1", "text": "one", "state": "gone"}, {"id": "0:5", "text": "two", "state": "done"}, {"id": "end", "text": "Bye", "state": "done"}]
    seen = []

    class B:
        def ask(self, system, text, schema=None, **k):
            seen.append(text)
            return {"instructions": [{"do": "change_graphic", "number": n, "text": "simpler", "to": ""} for n in (2, 3, 1)]}
    ops, told = edits.understand(B(), "x", {"lines": [], "graphics": G})
    assert [q["id"] for q in ops] == ["0:5", "start", "0:1"] and told == ["Graphic 2: simpler", "Start screen: simpler", "Graphic 1: simpler"]
    assert '1. REMOVED, while they say "one"' in seen[0] and '3. START SCREEN "Hello"' in seen[0]


def test_a_change_builds_on_what_is_seen_and_never_loses_the_graphic(work, tmp_path, monkeypatch):
    run, board, do, E, made = work
    fine, base = make.draw, []
    monkeypatch.setattr(make, "draw", lambda G, *a: [] if any(g["plan"] and g["plan"]["title"] in ("first idea", "too much") for g in G) else fine(G, *a))
    ideas = iter(["first idea", "second idea"])
    monkeypatch.setattr(invent, "invent", lambda *a, **k: [invent.Try("x", {**json.loads(json.dumps(PLAN)), "title": next(ideas)}, sheet=tmp_path, verdict={"explains": 8})])
    monkeypatch.setattr(invent, "headline", lambda b, title, *a: title)
    monkeypatch.setattr(invent, "change", lambda b, line, dur, folder, plan, wish, **k: (base.append(plan["title"]), ({**plan, "title": wish}, []))[1])
    run()
    g = board()["graphics"][0]
    assert g["words"]["title"] == "second idea"
    do(do="graphic_ask", id=g["id"], text="too much")
    run()
    g = board()["graphics"][0]
    assert base == ["second idea"] and g["state"] == "done" and g["words"]["title"] == "second idea" and "from before stays" in g["note"]
    do(do="graphic_ask", id=g["id"], text="calmer")
    run()
    assert board()["graphics"][0]["words"]["title"] == "calmer" and not board()["graphics"][0]["note"]
