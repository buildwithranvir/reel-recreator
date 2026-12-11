"""The Reel Judge: differences between a reel and its edit, and the fixes for them."""
from __future__ import annotations

import copy

from reelforge.judge import compare, fix


def word(t, a, b, x=.5, y=.7, h=.06, **k):
    return {"t": t, "a": a, "b": b, "x": x, "y": y, "h": h, **k}


def shot(a, b, kind="cut", tr=None):
    return {"a": a, "b": b, "kind": kind, "tr": tr}


def reel():
    return {"fps": 30, "n": 120, "cuts": [30, 60, 90],
            "shots": [shot(0, 30, "start"), shot(30, 60), shot(60, 90, "whip", "whipl"), shot(90, 120, "flash", "flash")],
            "words": [word("when", 10, 40), word("nobody", 40, 70), word("wont", 70, 100)]}


def edit_of(R):
    D = {"fps": 30, "n": R["n"], "cuts": list(R["cuts"]), "shots": copy.deepcopy(R["shots"]),
         "words": [{**w, "i": k, "behind": False, "fixed": False} for k, w in enumerate(R["words"])]}
    return D


def test_a_perfect_copy_matches_completely():
    R = reel()
    J = compare.judge(R, edit_of(R))
    assert J["match"] == 100 and not J["findings"]


def test_planted_differences_are_found_with_their_fixes():
    R = reel()
    D = edit_of(R)
    D["cuts"][0] = 33  # 3 frames late
    D["shots"][1]["a"], D["shots"][0]["b"] = 33, 33
    D["shots"][2].update(kind="flash", tr="flash")  # the reel whips here
    D["words"][1].update(a=46, b=76)  # 6 frames late
    D["words"].pop(2)  # a word left out
    D["words"].append({**word("extra", 100, 110), "i": 9, "behind": False, "fixed": False})
    J = compare.judge(R, D)
    kinds = {f["kind"]: f for f in J["findings"]}
    assert kinds["cut.late"]["fix"] == {"op": "shot.end", "shot": 0, "value": 30}
    assert kinds["tr.wrong"]["fix"] == {"op": "shot.tr", "shot": 2, "value": "whipl"}
    assert kinds["word.timing"]["fix"]["a"] == 40 and kinds["word.missing"]["fix"]["op"] == "word.add"
    assert kinds["word.extra"]["fix"] == {"op": "word.drop", "word": 9}
    assert J["match"] < 90


def test_a_transition_the_reel_does_not_have_is_a_choice_not_a_mistake():
    R = reel()
    D = edit_of(R)
    D["shots"][1].update(kind="flash", tr="flash")
    J = compare.judge(R, D)
    assert [f["kind"] for f in J["findings"]] == ["tr.extra"] and J["findings"][0]["fix"] is None and J["match"] > 95


def test_filmed_transitions_cannot_be_faked():
    R = reel()
    R["shots"][1].update(kind="hand")
    J = compare.judge(R, edit_of(R) | {"shots": [*reel()["shots"]]})
    f = next(f for f in J["findings"] if f["kind"].startswith("tr."))
    assert f["fix"] is None and "filmed" in f["say"]


def test_fixes_change_the_plan():
    E = {"pic": [0, 0, 1080, 1920], "fps": 30,
         "shots": [{"end": 33}, {"end": 60, "tr": "flash"}, {"end": 90}, {"end": 120}],
         "words": [{"t": "when", "a": 10, "b": 40, "x": 500, "y": 1300, "size": 60, "font": "InterTight-700", "al": "c"},
                   {"t": "extra", "a": 100, "b": 110, "x": 500, "y": 1300, "size": 60, "font": "InterTight-700", "al": "c"}]}
    found = [{"kind": "cut.late", "fix": {"op": "shot.end", "shot": 0, "value": 30}},
             {"kind": "tr.wrong", "fix": {"op": "shot.tr", "shot": 2, "value": "whipl"}},
             {"kind": "word.missing", "fix": {"op": "word.add", "ref": word("wont", 70, 100)}},
             {"kind": "word.extra", "fix": {"op": "word.drop", "word": 1}}]
    done = fix.apply(E, found)
    assert len(done) == 4 and E["shots"][0]["end"] == 30 and E["shots"][2]["tr"] == "whipl"
    assert [w["t"] for w in E["words"]] == ["when", "wont"] and E["words"][1]["a"] == 70


def test_the_judges_fixes_are_kept_only_when_the_edit_comes_closer_to_the_reel(monkeypatch, tmp_path):
    from reelforge.editor import critic
    from reelforge.judge import run

    seen = []

    def judge(reel, X, video):
        m = 70.0 + 10 * X.get("fixed", 0)
        seen.append(m)
        return {"match": m, "scores": {}, "findings": [{"kind": "line.size", "fix": {"op": "test"}}]}

    monkeypatch.setattr(run, "judge", judge)
    monkeypatch.setattr(critic.engine, "render", lambda *a, **k: None)
    monkeypatch.setattr(critic, "review", lambda S, v, ref: {"score": 1})
    monkeypatch.setattr(critic, "small", lambda X, size=None: X)
    rounds = iter([1, 1, 0])

    def apply_all(E, found):
        if next(rounds):
            E["fixed"] = E.get("fixed", 0) + 1
            return found
        return []

    monkeypatch.setattr("reelforge.judge.fix.apply_all", apply_all)
    changes = []
    best, rv, J = critic._judged({"words": [], "shots": []}, {}, [], tmp_path, tmp_path, 3, lambda t, f: None, changes)
    assert best["fixed"] == 2 and J["match"] == 90 and len(changes) == 2


def test_what_keeps_coming_back_becomes_the_start(tmp_path, monkeypatch):
    monkeypatch.setenv("REELFORGE_HOME", str(tmp_path))
    from reelforge.editor import taste

    before = taste._raw()["size"]
    f = [{"kind": "line.size", "fix": {"op": "line.size", "factor": 1.8}} for _ in range(4)]
    f += [{"kind": "line.alpha", "fix": {"op": "words.alpha", "value": 1.0}} for _ in range(3)]
    said = taste.learn_judge({"match": 80.0, "findings": f})
    t = taste._raw()
    assert t["size"] > before and t["text"]["glass"] < 1.4 and len(said) == 3
