"""The same moves at the same time, fades through black, and places that are nobody's business."""
import subprocess

import numpy as np
import pytest

from reelforge.editor import engine, follow, plain, private, study


def acted(seconds, moves, rate=20):
    """Somebody in front of the camera. moves: (from, to, what) with what = both | one | out."""
    n = int(seconds * rate)
    B = np.zeros((n, 5, 3), np.float32)
    B[:, 0], B[:, 1], B[:, 2] = (.5, .4, 15), (.75, .6, 10), (.25, .6, 10)
    B[:, 3], B[:, 4] = (.8, .99, -2), (.2, .99, -2)
    for a, b, what in moves:
        i = np.arange(int(a * rate), min(n, int(b * rate)))
        up = np.sin(np.linspace(0, np.pi, len(i))) ** .5
        if what == "out":
            B[i, 0, 0] -= .3 * up
        for k in {"both": (3, 4), "one": (4,)}.get(what, ()):
            B[i, k, 1], B[i, k, 2] = .99 - .4 * up, 12 * up - 1
    return {"rate": rate, "body": B, "moves": np.zeros((n, 8, 6), np.float32)}


def test_the_moves_are_found_and_the_waiting_is_left_out():
    reel = acted(1.5, [(.3, .7, "both"), (1.0, 1.4, "one")])
    clip = acted(12, [(2, 2.5, "one"), (7, 7.5, "both"), (8.4, 8.8, "one")])  # the pause between the two is longer
    t = follow.find(reel, clip, 45, 12)["t"]
    assert len(t) == 45 and (np.diff(t) >= 0).all()
    assert t[15] == pytest.approx(7.25, abs=.25) and t[36] == pytest.approx(8.6, abs=.25)


def test_a_clip_without_the_move_is_not_forced():
    reel = acted(1.5, [(.3, .7, "both")])
    assert follow.find(reel, acted(8, []), 45, 8) is None
    assert follow.find(acted(1.5, []), acted(8, [(3, 4, "both")]), 45, 8) is None  # and somebody who sits still says nothing


def test_a_hand_on_a_table_is_found_by_its_movement():
    nobody = lambda n: np.zeros((n, 5, 3), np.float32)  # noqa: E731
    path = np.zeros((14, 8, 6), np.float32)
    for k in range(14):
        path[k, k // 2, 5 - k // 3] = 1
    B = np.zeros((100, 8, 6), np.float32)
    B[40:54] = path
    got = follow.find({"rate": 20, "body": nobody(14), "moves": path}, {"rate": 20, "body": nobody(100), "moves": B}, 21, 5)
    assert got["how"] == "moves" and got["t"][0] == pytest.approx(2, abs=.06) and got["t"][-1] - got["t"][0] == pytest.approx(.65, abs=.1)


def faded():
    """Two bright scenes with a fade through black, darkest at 46, and a cut that was found at 50. A line of text stands over it."""
    rng = np.random.default_rng(1)
    g = np.concatenate([np.repeat(rng.integers(90, 200, (1, 60, 40)), 46, 0), np.repeat(rng.integers(90, 200, (1, 60, 40)), 44, 0)]).astype(np.float32)
    for k in range(36, 56):
        g[k] *= abs(k - 46) / 10
    g[:, 10:13, 5:30] = 250
    return g.astype(np.uint8)


def test_the_cut_goes_to_the_black_frame_and_the_fade_is_kept():
    shots = [{"a": 0, "b": 50, "curve": [0.0] * 50}, {"a": 50, "b": 90, "curve": [0.0] * 40}]
    study.dips(faded(), shots)
    assert (shots[0]["b"], shots[1]["a"]) == (46, 46) and len(shots[0]["curve"]) == 46 and len(shots[1]["curve"]) == 44
    out, into = shots[0]["dim"][1], shots[1]["dim"][0]
    assert out == sorted(out, reverse=True) and out[-1] == pytest.approx(.1, abs=.03) and into[0] == 0 and into[5] == pytest.approx(.5, abs=.05)
    assert shots[0]["dim"][0] == [] and shots[1]["dim"][1] == []


def test_a_hard_cut_to_a_dark_scene_is_no_fade():
    g = np.full((60, 60, 40), 150, np.uint8)
    g[30:] = 6
    shots = [{"a": 0, "b": 30, "curve": [0.0] * 30}, {"a": 30, "b": 60, "curve": [0.0] * 30}]
    study.dips(g, shots)
    assert shots[1]["a"] == 30 and all(s["dim"] == [[], []] for s in shots)


def test_brightness_of_a_faded_shot():
    s = {"dim": [[0.0, .5], [.6, .2]]}
    assert [engine.dimmed(s, i, 6) for i in range(6)] == [0, .5, 1, 1, .6, .2] and engine.dimmed({}, 0, 6) == 1


def test_a_shot_with_its_own_pace_shows_those_moments():
    asked = []

    def get(s, t, n):
        asked.append((round(t, 3), n))
        k = round(t * 30)
        return np.stack([np.full((32, 32, 3), k + i, np.uint8) for i in range(n)])
    s = {"t": 1.0, "pace": [k / 30 * 2 for k in range(70)]}
    F = engine.paced(get, s, 70, 30)
    assert [int(f[0, 0, 0]) for f in F] == [30 + 2 * k for k in range(70)]
    assert max(n for _, n in asked) <= 121  # in pieces


def test_cutting_a_piece_out_keeps_the_pace():
    s = {"src": "a", "t": 1.0, "sp": 1.0, "pace": [k * .1 for k in range(30)], "dim": [[0.0, .5], [.5]], "end": 30}
    E = {"shots": [dict(s)], "fps": 30, "words": [], "sound": [{"kind": "reel", "src": "x", "t": 0, "at": 0, "dur": 1}]}
    plain.take_out(E, 0, 10)
    q = E["shots"][0]
    assert q["t"] == pytest.approx(2.0) and len(q["pace"]) == 20 and q["pace"][-1] == pytest.approx(1.9) and q["dim"] == [[], [.5]] and q["end"] == 20
    E = {"shots": [dict(s)], "fps": 30, "words": [], "sound": [{"kind": "reel", "src": "x", "t": 0, "at": 0, "dur": 1}]}
    plain.take_out(E, 10, 20)
    a, b = E["shots"]
    assert len(a["pace"]) == 10 and a["dim"] == [[0.0, .5], []] and b["t"] == pytest.approx(3.0) and len(b["pace"]) == 10


@pytest.mark.parametrize("text, hit", [("someone.else12@example.com", True), ("name@mail.example.org", True), ("somebodygmail.com", True), ("5-hour limit", False), ("@somebody", False), ("example.com", False)])
def test_what_is_an_email_address(text, hit):
    assert bool(private.MAIL.search(text)) is hit


def test_the_place_is_blurred_and_nothing_else():
    F = np.random.default_rng(0).integers(0, 255, (2, 100, 200, 3), np.uint8)
    G = private.cover(F, [[.2, .4, .7, .6]])
    assert (G[:, :40] == F[:, :40]).all() and (G[:, 60:] == F[:, 60:]).all() and G[0, 45:55, 60:120].std() < .4 * F[0, 45:55, 60:120].std()


def test_small_pictures_keep_the_shape(tmp_path):
    f = tmp_path / "v.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc=s=640x360:r=30:d=1", "-pix_fmt", "yuv420p", str(f)], check=True)
    F = follow.frames(f, rate=10)
    assert F.shape == (10, 252, 448, 3)
