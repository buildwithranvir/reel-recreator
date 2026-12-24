"""Motion graphics of the REEL EDITOR: words in, a checked video out."""
import json
import subprocess

import pytest

from reelforge.director import motion as M

draws = pytest.mark.skipif(bool(M.ready()), reason=M.ready() or "ready")
LONG = "Retrieval augmented generation quietly searches through all of your internal documents before it answers anything"
HINDI = "यह एआई आपके दस्तावेज़ पढ़ता है"


def test_theme_keeps_every_accent_readable():
    for c in ("#2a3cff", "#ffd22e", "#ffffff", "#000000", "#ff6a4d", "#7f7f7f", "#00ff88"):
        for mode, ground in (("light", "#ffffff"), ("dark", "#232936")):
            v = M.theme(c, mode)["vars"]
            assert M.contrast(v["accent"], ground) >= 3, (c, mode)
            assert M.contrast(v["accent"], v["on-accent"]) >= 4, (c, mode)
    with pytest.raises(M.MotionError):
        M.theme("url(x)")


def test_numbers_written_and_said():
    assert M.numbers("it costs $1,200 and 1.2K tokens") == {1200}
    assert 2_000_000 in M.numbers("two million people")
    assert {1200, 87} <= M.numbers("twelve hundred, then eighty-seven percent")
    assert 350 in M.numbers("three hundred and fifty")
    assert 1_000_000 in M.numbers("a context of 1 million")
    assert M.numbers("GPT is great") == set()


def test_numbers_never_said_are_found():
    said = "one automation took my bill from four thousand dollars to twelve hundred a month"
    assert M.invented("number", {"value": "$1,200", "from": "$4,000", "label": "a month"}, said) == []
    assert M.invented("number", {"value": "$1,300", "label": "a month"}, said) == ["$1,300"]
    assert M.invented("title", {"number": 2, "title": "Give it a job"}, "give it a job") == []
    assert M.invented("bars", {"bars": [{"name": "A", "value": 72, "show": "72%"}]}, "it was fast") != []


@pytest.mark.parametrize("scene,props,dur", [("nope", {}, 5), ("words", {"text": ""}, 5), ("list", {"items": ["one"]}, 5),
                                             ("diagram", {"nodes": [{"label": str(i)} for i in range(9)]}, 6), ("chat", {"ask": "hi"}, 1)])
def test_wrong_scenes_are_refused(scene, props, dur):
    with pytest.raises(M.MotionError):
        M.validate(scene, props, dur)


CASES = {
    "words": [{"text": t, "strong": s} for t, s in (("Stop", "Stop"), (LONG, "internal documents"), (HINDI, "दस्तावेज़"))],
    "title": [{"title": t, "number": n} for t, n in (("Why", 1), (LONG, 12), (HINDI, 3))],
    "list": [{"title": t, "items": i} for t, i in (("Do", ["A", "B"]), (LONG, [LONG] * 6), (HINDI, [HINDI] * 4))],
    "chat": [{"ask": a, "answer": b} for a, b in (("Hi", "Hello."), (LONG, " ".join([LONG] * 3)), (HINDI, HINDI))],
    "diagram": [{"title": t, "nodes": [{"label": x} for x in n]} for t, n in (("", ["A", "B"]), (LONG, ["Your internal documents and notes"] * 8), (HINDI, [HINDI] * 4))],
    "versus": [{"a": {"name": a}, "b": {"name": b}, "rows": r} for a, b, r in (
        ("A", "B", [["Speed", "1", "2", "b"]]), ("A long model name here", "Another long model name", [["Price for one million tokens", "$1,234.56", "$99,999.00", "a"]] * 5), (HINDI, HINDI, [[HINDI, "१", "२"]]))],
    "bars": [{"title": t, "bars": [{"name": n, "value": v, "show": s} for n, v, s in b]} for t, b in (
        ("", [("A", 0, "0"), ("B", 1, "1")]), (LONG, [("A very long name for a model", 10 ** k, f"${10 ** k:,}") for k in range(6)]), (HINDI, [(HINDI, 1, "१%"), (HINDI, 2, "२%")]))],
    "number": [{"value": v, "label": q} for v, q in (("3", ""), ("$1,234,567,890", LONG), ("87%", HINDI))],
    "tokens": [{"text": t} for t in ("Hi", LONG, HINDI)],
    "code": [{"lines": t} for t in (["ls"], ["result = some_really_long_function_name(first_argument, second_argument, third=True)"] * 5)],
}


@draws
@pytest.mark.parametrize("scene", CASES)
def test_every_scene_holds_short_long_and_hindi_text(scene, tmp_path):
    files: dict[str, str] = {}
    jobs, names = [], {}
    for n, props in enumerate(CASES[scene]):
        for shape in M.SIZES:
            places = [("full", False)] + ([("left", True)] if shape == "wide" and scene in ("words", "number", "list") else [])
            for place, clear in places:
                j = M._job(M.Shot(scene, props, 7, shape, place, clear), files)
                jobs.append({**j, "out": str(tmp_path / j["id"]), "shots": [2.6, 5.6]})
                names[j["id"]] = (n, shape, place)
    back = M._run(jobs, files, 4)
    assert len(back) == len(jobs)
    assert {names[k]: q.get("error") or q["faults"] for k, q in back.items() if q.get("error") or q["faults"]} == {}


@draws
def test_drawn_once_with_transparency_and_wrong_ones_left_out(tmp_path):
    a = M.Shot("words", {"text": "Ten hours back"}, 1.8, "wide", "left", True, fps=10)
    got = M.render([a, M.Shot("list", {"items": []}, 4), a], tmp_path, pages=2)
    assert got[0].path == got[2].path and got[0].path.suffix == ".mov"
    assert got[1].path is None and got[1].faults
    info = json.loads(subprocess.run(["ffprobe", "-v", "error", "-show_streams", "-of", "json", str(got[0].path)], capture_output=True, text=True).stdout)["streams"][0]
    assert "a" in info["pix_fmt"].replace("yuva", "a", 1)[:1] and info["width"] == 1920 and int(info["nb_frames"]) == 18
    when = got[0].path.stat().st_mtime_ns
    assert M.render([a], tmp_path)[0].path.stat().st_mtime_ns == when
    assert not list(tmp_path.glob("*.part*"))


@pytest.mark.skipif(__import__("sys").platform != "win32", reason="Windows only")
def test_started_programs_are_found_and_kept_at_full_speed():
    import os
    import sys

    from reelforge import speed

    p = subprocess.Popen([sys.executable, "-c", "import subprocess,sys;q=subprocess.Popen([sys.executable,'-c','input()'],stdin=subprocess.PIPE);print(q.pid,flush=True);input();q.communicate(b'\\n')"],
                         stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    try:
        grandchild = int(p.stdout.readline())
        assert {os.getpid(), p.pid, grandchild} <= speed.family()
        assert speed.full(p.pid) and speed.full(grandchild) and not speed.full(0)
    finally:
        p.communicate("\n")


def test_a_number_with_its_unit_is_a_number():
    assert M.numbers("Used of 16GB") == {16.0} and M.numbers("4K, 2x, 60 lines") == {4000.0, 2.0, 60.0} and not M.numbers("GPT4o, h264")


def test_a_number_in_a_name_is_no_claim_but_a_price_is():
    assert M.numbers("Llama-3-8B.gguf") == set() and M.numbers("Biology_Notes_12.pdf") == set()
    assert M.numbers("$20/mo") == {20.0} and M.numbers("twenty-three files") == {23} and 90.0 in M.numbers("Saves 90%")
