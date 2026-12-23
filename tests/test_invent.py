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


def test_it_corrects_itself_and_the_best_comes_first(tmp_path):
    class Pretend:
        asked: list[str] = []

        def ask(self, system, text, *, schema=None, images=(), **kw):
            if schema is invent.SCHEMA:
                return {"meaning": "m", "ideas": [{"object": o, "start": "a", "change": "b", "end": "c", "words": []} for o in ("jar", "tower", "wave")]}
            if schema is invent.VERDICT:
                return {"see": "", "explains": 9 if "idea2" in images[0].name else 7, "clean": 8, "beautiful": 8, "fix": "nothing"}
            self.asked.append(text)
            return "```js\n" + (GOOD if "jar" not in text or "WHAT IS WRONG" in text else "oops(") + "\n```"

    got = invent.invent(Pretend(), "Things fall", 4, tmp_path, words=[("fall", 0.5)])
    assert [q.idea["object"] for q in got][0] == "tower" and all(q.score > 7 and not q.faults for q in got)
    assert len(Pretend.asked) == 4  # three drawings, one correction
