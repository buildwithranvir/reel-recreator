"""A talking reel is made again from beginning to end, with the AI and the drawing replaced by quick stand-ins."""
import pytest

from reelforge.director import assemble, edits, like, make, polish, talk
from tests.test_edits import Gemma, work  # noqa: F401
from tests.test_talk import pattern


class Mind(Gemma):
    def ask(self, system, text, schema=None, **k):
        P = schema["properties"]
        if "pairs" in P:
            return {"pairs": []}
        if "marks" in P:
            return {"marks": []}
        if "lines" in P:
            return {"lines": [{"line": i + 1, "recording": i % 3} for i in range(P["lines"]["minItems"])]}
        if "titles" in P:
            return {"titles": []}
        return super().ask(system, text, schema, **k)


@pytest.fixture()
def again(work, tmp_path, monkeypatch):  # noqa: F811
    P = pattern(version=1, fps=30, area=[0, 0, 1, 1], scenes=[], talk=True, named=True, opening={"b": 4.0, "cuts": [2.0], "edge": 0.32, "film": 0, "y": 0.3, "guest": True})
    P["words"] = [[w, i * 0.4, i * 0.4 + 0.35] for i, w in enumerate("This is the opening line of it. Here a model has two parts. And here is the last line of all.".split())]
    film = tmp_path / "x.mov"
    film.write_text("x")
    drawn: list = []
    monkeypatch.setattr(like, "study", lambda *a, **k: P)
    monkeypatch.setattr(like, "named", lambda b, v, p: p)
    monkeypatch.setattr(like, "face_at", lambda *a: (0.5, 0.6, 0.3))
    monkeypatch.setattr(make, "again", lambda P, T, o, *a: [(t["a"], t["b"], film, "as") for t in T])
    monkeypatch.setattr(make, "lettered", lambda q, *a: drawn.append(q) or [(q[0]["a"], q[-1]["b"], film, "as")])
    monkeypatch.setattr(polish, "can_cut_out", lambda: True)
    monkeypatch.setattr(make, "same", lambda *a: {})
    monkeypatch.setattr(talk, "above", lambda *a: film)
    monkeypatch.setattr(talk, "guest", lambda *a: (film, 1.6))
    monkeypatch.setattr(talk, "sound", lambda v, long, rate: make.np.zeros(round(long * rate), make.np.float32))
    reel = tmp_path / "reel.mp4"
    reel.write_text("x")
    w = tmp_path / "work"
    run = lambda: make.make(make.Order(clips=[tmp_path / "a.mp4"], beside=0, shapes=["tall"], like=reel), w, Mind)
    return run, w, drawn, work


def test_from_the_reel_to_the_film_and_a_change_afterwards(again):
    run, w, drawn, (_, board, do, _, made) = again
    r = run()
    assert r["files"]["tall"] and r["post"]["titles"] == ["a title"] and made["new"] == 0
    assert drawn[-1] and {q["ink"] for q in drawn[-1]} <= {"#ffffff", "#fdda44"}
    S = made["segments"]
    assert S[0]["a"] < 0 and S[0]["kind"] == "graphic" and any(s.get("stage") for s in S)  # the reel's opening, then the user on black
    assert all(s.get("tin") is None and s.get("tout") is None for s in S)  # plain cuts, as in the reel
    kept = edits.read(w / "layers-tall.json")
    assert kept["lines"] and kept["lead"] == pytest.approx(1.6) and len(kept["segments"]) == len(S)
    asked = len(Gemma.asked)
    do(do="graphic_gone", id="guest")
    r = run()
    assert len(Gemma.asked) == asked and made["segments"][0]["a"] == 0 and r["post"]["titles"] == ["a title"]


def test_without_an_opening_and_without_subtitles_in_the_reel(again, monkeypatch):
    run, w, drawn, (*_, made) = again
    P = like.study(None) | {"opening": None, "captions": None}
    monkeypatch.setattr(like, "study", lambda *a, **k: P)
    assert run()["files"]["tall"] and made["segments"][0]["a"] == 0 and not drawn


def test_subtitles_never_go_missing(again, monkeypatch):
    run, w, _, (*_, made) = again
    monkeypatch.setattr(make, "lettered", lambda *a: [])  # they could not be drawn as in the reel
    run()
    assert any(s["words"] for s in made["segments"]) and not (w / "layers-tall.json").exists()


def test_a_reel_without_a_design_gives_an_ordinary_video(again, monkeypatch):
    run, w, drawn, (*_, made) = again
    monkeypatch.setattr(like, "only_a_screen", lambda P: True)
    r = run()
    assert r["files"]["tall"] and "like" not in r and not drawn and any("no design" in n for n in r["notes"])
