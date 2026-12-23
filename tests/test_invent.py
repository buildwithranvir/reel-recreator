"""Animations the AI makes up itself: the pencil, the checks, and the loop of trying and correcting (with a pretend AI)."""
import pytest

from reelforge.director import invent, motion

pytestmark = pytest.mark.skipif(bool(motion.ready()), reason=motion.ready() or "ready")
GOOD = "for (let i = 0; i < 5; i++) s.circle({x: 300 + i * 250, y: 450, r: 90, color: 'accent'}).from({y: -200}, {at: s.say('fall') + i * 0.1, ease: 'bounce'});\ns.text('Fall', {x: 800, y: 760, size: 90});"


def seen(tmp_path, **draws):
    return invent.look([(k, motion.Shot("free", {"draw": v, "words": [["fall", 0.5]]}, 4)) for k, v in draws.items()], tmp_path)


def test_checks_find_what_is_wrong(tmp_path):
    r = seen(tmp_path, good=GOOD, broken="s.rect({x: nothing})", still="s.rect({x: 800, y: 450}); s.text('hello', {x: 800, y: 100})",
             page="fetch('http://example.com')", off=GOOD + "s.text('leaves the paper', {x: 1550, y: 100})", over=GOOD + "s.text('Also', {x: 800, y: 770, size: 90})")
    assert r["good"][0] == [] and r["good"][1].is_file()
    assert "nothing is not defined" in r["broken"][0][0] and r["broken"][1] is None
    assert r["still"][0] == ["almost nothing moves"]
    assert "not a function" in r["page"][0][0]
    assert len(r["off"][0]) == 1 and "leaves the picture" in r["off"][0][0]
    assert len(r["over"][0]) == 1 and "on top of each other" in r["over"][0][0]


def plan(**more):
    part = lambda color, w=100, h=100: {"shape": "rect", "x": 50, "y": 50, "w": w, "h": h, "color": color, "round": False}
    thing = lambda i, name, **k: {"id": i, "name": name, "parts": [part("card"), part("accent", 80, 20)], "aspect": 1.5, "size": "large", "many": 1, "arrange": "one", "how": "alone", "of": "none",
                                  "label": "", "icon": "none", "enters": "top", "word": "", **k}
    return {"things": [thing("A", "table"), thing("B", "paper", size="small", many=5, arrange="stack", how="on", of="A")],
            "events": [{"word": "fall", "who": "B", "which": "all", "act": "fall_off", "to": "none"}, {"word": "", "who": "A", "which": "all", "act": "shake", "to": "none"}],
            "words": {"text": "They fall", "word": ""}, **more}


def test_every_kind_of_event_is_drawn_without_faults(tmp_path):
    acts = invent.script_schema("a")["properties"]["events"]["items"]["properties"]["act"]["enum"]
    shots = [(f"p{i}", motion.Shot("free", {"plan": plan(events=[{"word": "", "who": w, "which": "all", "act": a, "to": "B" if w == "A" else "A"} for a in acts[i:i + 4] for w in "BA"]), "words": []}, 6))
             for i in range(0, len(acts), 4)]
    for name, (faults, sheet) in invent.look(shots, tmp_path).items():
        assert sheet and not [f for f in faults if "leaves" not in f], (name, faults)


def test_plans_are_tidied():
    p = plan(words={"text": "one two three four five six seven eight nine ten", "word": ""})
    p["things"].append(dict(p["things"][0]))
    p["events"] += [{"word": "", "who": "D", "which": "all", "act": "shake", "to": "none"}, {"word": "", "who": "A", "which": "all", "act": "hit", "to": "C"}]
    p = invent.tidy(p)
    assert [q["id"] for q in p["things"]] == ["A", "B"] and len(p["events"]) == 2 and p["words"]["text"] == ""


def test_it_corrects_itself_and_the_best_comes_first(tmp_path):
    class Pretend:
        asked: list[str] = []

        def ask(self, system, text, *, schema=None, images=(), **kw):
            if schema is invent.SCHEMA:
                return {"meaning": "m", "ideas": [{"object": o, "start": "a", "change": "b", "end": "c", "words": []} for o in ("jar", "tower", "wave")]}
            if schema is invent.VERDICT:
                first = "idea1-0" in images[0].name
                return {"see": "", "explains": 2 if first else 9 if "idea2" in images[0].name else 7, "clean": 8, "beautiful": 8, "fix": "make the jar bigger"}
            self.asked.append(text)
            return plan()

    got = invent.invent(Pretend(), "Things fall", 4, tmp_path, words=[("fall", 0.5)])
    assert [q.idea["object"] for q in got][0] == "tower" and all(q.score > 7 and not q.faults for q in got)
    assert len(Pretend.asked) == 4 and "make the jar bigger" in Pretend.asked[-1]  # three scripts, one correction


def test_ollama_stays_on_this_computer():
    from reelforge.director.brain import Ollama
    with pytest.raises(RuntimeError, match="only models on this computer"):
        Ollama("gemma4:31b-cloud")
