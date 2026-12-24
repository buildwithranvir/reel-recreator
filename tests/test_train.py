"""The tool's training against the videos the user likes: honest marks, and only what makes an exam better is kept."""
import numpy as np
import pytest

from reelforge.director import learn, train


@pytest.fixture(autouse=True)
def own_home(tmp_path, monkeypatch):
    monkeypatch.setattr(train, "reelforge_home", lambda: tmp_path)
    monkeypatch.setattr(learn, "reelforge_home", lambda: tmp_path)


def moment(i, video="v"):
    return {"id": f"{video}-{i}", "video": video, "a": 0, "b": 6, "line": "a line", "words": [["a", 0.1], ["line", 0.5]],
            "is": {"fill": 0.3 + i / 100, "detail": 0.05, "moves": 0.5, "still": 1.0 + i / 10, "colour": 0.1, "span": 0.6}}


def test_only_whole_sentences_of_a_fitting_length_are_used():
    say = lambda t, a, step=0.4: [[w, round(a + i * step, 2), round(a + i * step + 0.3, 2)] for i, w in enumerate(t.split())]
    good = "this is a whole sentence with quite enough words for one graphic."
    L = train.lines(say("too short.", 0) + say(good, 3) + say("a sentence that breaks off here and then", 20) + say("starts anew.", 40))
    assert [" ".join(w[0] for w in s[2]) for s in L] == [good]


def test_what_moves_and_what_is_full_is_measured():
    empty = np.full((180, 320, 3), 20, np.uint8)
    full = empty.copy()
    full[40:140, 60:260:8] = 230
    still, lively = train.measure([empty] * 24, 6), train.measure([empty if i % 2 else full for i in range(24)], 6)
    assert still["fill"] == 0 and still["moves"] == 0 and still["still"] > 5
    assert lively["fill"] > 0.1 and lively["moves"] == 1 and lively["still"] == 0


def test_measuring_like_them_gets_full_marks_and_far_off_gets_few():
    u = train.usual([moment(i) for i in range(12)])
    assert train.like(moment(6)["is"], u) == 10
    assert train.like({"fill": 0.0, "detail": 0.5, "moves": 0, "still": 6, "colour": 0.9, "span": 0}, u) < 2
    assert train.like(moment(6)["is"] | {"still": 0.0}, u) == 10  # less standing still is never a fault


def test_the_exam_is_never_practised_and_comes_from_all_videos():
    A = [moment(i, v) for v in "abc" for i in range(8)]
    L, exam = train.split(A)
    assert len(exam) == train.EXAM and {m["video"] for m in exam} == set("abc")
    assert not {m["id"] for m in exam} & {m["id"] for m in L} and len(L) + len(exam) == len(A)


def test_the_ai_is_not_told_which_one_is_its_own(tmp_path, monkeypatch):
    monkeypatch.setattr(train, "sheet_of", lambda m: tmp_path / "theirs.jpg")
    seen = []

    class B:
        def ask(self, s, t, *, images, **k):
            seen.append(images[0].name)
            assert "ours" not in t + s and "own" not in t.split()
            q = lambda p: dict.fromkeys(("idea", "composition", "finish"), 9 if p.name == "theirs.jpg" else 3)
            return {"first": q(images[0]), "second": q(images[1]), "better": "first" if images[0].name == "theirs.jpg" else "second", "why": "x"}
    R = [train.compare(B(), moment(1), tmp_path / "ours.jpg", seed) for seed in range(12)]
    assert set(seen) == {"ours.jpg", "theirs.jpg"} and all(r["us"] == 3 and r["them"] == 9 and not r["won"] for r in R)


@pytest.mark.parametrize("gain,kept", [(0.6, True), (0.05, False), (-1, False)])
def test_a_rule_is_kept_only_when_the_exam_gets_better(monkeypatch, gain, kept):
    new = "Let every single thing arrive on the word that names it."
    monkeypatch.setattr(train, "candidate", lambda b, s: new)
    monkeypatch.setattr(train, "sit", lambda b, s, exam, book, u, name: [{"id": m["id"], "mark": 5 + (gain if new in book else 0), "like": 5, "us": 5, "them": 8, "won": False, "sheet": None, "faults": 0} for m in exam])
    s = train.state() | {"trial": ["something"]}
    exam = [moment(i) for i in range(4)]
    e = train.examine(None, s, exam, {})
    assert e["kept"] == kept and (new in s["rules"]) == kept and (new in s["refused"]) != kept
    assert (s["base"]["rules"] == s["rules"]) and train.mean(s["base"]["L"]) == round(5 + gain * kept, 2)


def test_a_rule_that_does_not_help_is_thrown_out(monkeypatch):
    monkeypatch.setattr(train, "sit", lambda b, s, exam, book, u, name: [{"id": m["id"], "mark": 5, "like": 5, "us": 5, "them": 8, "won": False, "sheet": None, "faults": 0} for m in exam])
    s = train.state() | {"exams": [{"what": "new"}] * 3}
    e = train.examine(None, s, [moment(i) for i in range(4)], {})
    assert e["what"] == "without" and e["kept"] and e["rule"] not in s["rules"] and len(s["rules"]) == len(train.START) - 1


def test_the_rules_of_the_book_are_told_before_every_design():
    train.save(train.state() | {"rules": ["Show one thing at a time, each on its word."]})
    assert "Show one thing at a time" in learn.advice("full") and "Only this." in learn.advice("full", ["Only this."])
    assert train.public()["rules"] == ["Show one thing at a time, each on its word."]


def test_the_page_can_see_what_runs_how_far_it_is_and_what_follows():
    train._run.clear()
    assert train.progress(0, 0)["now"] is None
    train.begin("practice", title="Practice round 1 of 3")
    seen = [train.progress(0, 0)["now"]["done"]]
    for _ in range(3):
        train.tick()
        seen.append(train.progress(0, 0)["now"]["done"])
    p = train.progress(0, 0)
    assert seen == sorted(seen) and seen[0] < 5 and 74 <= seen[-1] < 100 and p["now"]["left"] > 0
    assert [q["what"] for q in p["next"]] == ["practice", "practice", "exam"]
    assert [q["what"] for q in train.progress(3, 3)["next"]] == ["practice", "practice", "practice"]
    assert [q["what"] for q in train.progress(7, 7)["next"]] == ["own", "practice", "practice"]
    train.begin("own")  # after piece 8: the turn has moved on already
    assert [q["what"] for q in train.progress(8, 8)["next"]] == ["practice", "practice", "practice"]
    train.finish()
    assert not train._run and "own" in train.edits.read(train.home() / "took.json")


def test_an_interrupted_exam_is_done_again(monkeypatch):
    A = [moment(i, v) for v in "abc" for i in range(8)]
    train.save(train.state() | {"turn": 3})
    monkeypatch.setattr(train, "spelled", lambda b, name: A)
    monkeypatch.setattr(train, "worth", lambda b, s, m: True)

    def stop(b, s, exam, u):
        train.save(s)
        raise KeyboardInterrupt
    monkeypatch.setattr(train, "examine", stop)
    with pytest.raises(KeyboardInterrupt):
        train.step(None, [{"id": "x"}])
    assert train.state()["turn"] == 3


def test_what_the_bar_remembers_is_not_taken_for_moments():
    train.edits.write(train.home() / "x.json", [moment(1)])
    train.begin("practice")
    train.finish()
    assert (train.home() / "took.json").is_file() and [m["id"] for m in train.everything()] == [moment(1)["id"]]


def test_a_changed_drawing_engine_makes_the_exam_start_afresh(monkeypatch):
    s, exam = train.state(), [moment(i) for i in range(6)]
    sat = []
    monkeypatch.setattr(train, "sit", lambda b, s, e, book, u, name: sat.append(name) or [{"id": m["id"], "mark": 5, "like": 5, "us": 5, "them": 5, "won": True, "sheet": None, "faults": 0} for m in e])
    monkeypatch.setattr(train, "candidate", lambda b, s: "a rule")
    s["trial"] = ["x"]
    train.examine(None, s, exam, {})
    s["trial"] = ["x"]
    train.examine(None, s, exam, {})
    assert sat == ["base", "trial", "trial"]
    monkeypatch.setattr(train, "engine", lambda: "another")
    s["trial"] = ["x"]
    train.examine(None, s, exam, {})
    assert sat[3:] == ["base", "trial"]
