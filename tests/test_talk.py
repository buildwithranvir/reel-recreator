"""A talking reel made again: its recordings, titles and subtitles go where the user says the same."""
import numpy as np
import pytest

from reelforge.director import polish, seen, talk
from reelforge.director.direct import sentences
from reelforge.director.listen import Said
from reelforge.director.roughcut import falls_back


def said(text: str, at: float = 0.0, each: float = 0.4) -> list[Said]:
    return [Said(w, round(at + i * each, 2), round(at + (i + 1) * each - 0.05, 2), id=f"0:{at + i * each:.2f}") for i, w in enumerate(text.split())]


def title(text, a, b, y=0.4):
    return {"a": a, "b": b, "x": 0.2, "y": y, "w": 0.6, "h": 0.05, "text": [{"t": text, "x": 0.0, "y": 0.0, "w": 1.0, "h": 1.0}], "pictures": []}


def pattern(**k):
    K = {"windows": [{"a": 2, "b": 5, "box": [0.1, 0.6, 0.9, 0.88], "round": 0.1}, {"a": 8, "b": 11, "box": [0.1, 0.6, 0.9, 0.88], "round": 0.1}],
         "titles": [title("Opus 5.6", 2.1, 5), title("GitHub", 12, 14)]}
    things, tracks = talk.things(K)
    look = {"font": "Poppins-700", "size": 0.028, "ratio": 9 / 16, "colour": "#ffffff", "accent": "#fdda44", "often": 0.2, "y": 0.66, "beside": 0.55, "x": 0.5, "wide": 0.7, "words": 3, "case": "", "stops": False}
    return {"things": things, "tracks": tracks, "seconds": 20, "size": (720, 1280), "words": [], "captions": look, "opening": None} | k


class Brain:
    def __init__(self, *answers):
        self.answers = list(answers)

    def ask(self, *a, **k):
        x = self.answers.pop(0)
        if isinstance(x, Exception):
            raise x
        return x


def test_the_recording_goes_where_the_user_speaks_of_it():
    W = said("First I talk about nothing. Then this game was made by it.")
    S = sentences(W)
    R = talk.short_lines(S)
    P = pattern()
    n = len(R)
    spans = talk.lay(Brain({"lines": [{"line": n, "recording": 2}]}), P, S, lambda t: t)
    assert [q["of"] for q in spans] == ["w2"]
    T = talk.placed(P, spans, W, 12)
    w = next(t for t in T if t["what"] == "app_screen")
    assert w["of"] == "w2" and abs(w["a"] - R[-1].a) < 0.1 and w["b"] <= 12


def test_without_an_answer_the_recordings_follow_the_reel():
    W = said("one two three four five. " * 5)
    spans = talk.lay(Brain(ValueError("no")), pattern(), sentences(W), lambda t: t * 0.6)
    assert spans and {q["of"] for q in spans} <= {"w1", "w2"}


def test_a_title_comes_with_its_recording_and_a_name_when_it_is_said():
    W = said("Look what Opus 5.6 can do here now and then find it all on GitHub today okay")
    P = pattern()
    T = talk.placed(P, [{"of": "w1", "first": W[2].id, "last": W[8].id}], W, 8)
    k = {t["of"]: t for t in T}
    assert abs(k["k1"]["a"] - k["w1"]["a"]) < 0.1
    assert k["k2"]["a"] == pytest.approx(W[14].a - 0.05, abs=0.02)
    assert talk.find("Opus 5.5", W) is None  # another number is another thing


def test_a_recording_used_twice_has_two_names_and_a_line_taken_out_takes_it_along():
    W = said(" ".join(["word"] * 30))
    T = talk.placed(pattern(), [{"of": "w2", "first": W[0].id, "last": W[6].id}, {"of": "w2", "first": W[20].id, "last": W[26].id}, {"of": "w1", "first": "9:9", "last": "9:9"}], W, 12)
    assert [t["from"] for t in T if t["what"] == "app_screen"] == ["w2", "w2x2"]


def test_titles_change_only_within_their_length():
    W = said("Comment the word and I send it")
    P = pattern()
    T = talk.placed(P, [{"of": "w1", "first": W[0].id, "last": W[-1].id}], W, 5)
    ask = lambda t: talk.fitted(Brain({"titles": [{"title": 1, "lines": [t]}]}), P, T, sentences(W))
    assert ask("Opus 5.5") == {"k1": ["Opus 5.5"]}
    assert ask("Opus 5.6") == {} and ask("a very long title that nobody can read") == {}


def test_subtitles_have_two_colours_and_make_room_for_the_window():
    W = said("Aaj hum Opus 5.6 ko dekhte hain aur sab kuch banate hain.")
    R = talk.rows(pattern()["captions"], W, {W[2].id, W[3].id}, [(2.0, 5.0)])
    loud = [q for q in R if q["ink"] == "#fdda44"]
    assert [q["line"] for q in loud] == ["Opus 5.6"]
    assert {q["y"] for q in R if q["a"] > 2.2} == {0.55} and R[0]["y"] == 0.66
    assert " ".join(q["line"] for q in R) == "Aaj hum Opus 5.6 ko dekhte hain aur sab kuch banate hain"
    assert all(p["b"] <= q["a"] + 0.001 for p, q in zip(R, R[1:]))


def test_the_face_stays_free():
    P = pattern()
    assert talk.rooms(P, (0.5, 0.3), 0.3) == (0.0, 0.0)
    up, down = talk.rooms(P, (0.5, 0.5), 0.4)
    assert 0 < up <= talk.LIFT and 0 <= down <= talk.DOWN


def test_the_opening_shows_the_speaker_on_black_with_the_film_above():
    H, W = 320, 180
    pic, top = np.full((H, W, 3), 200, np.uint8), np.full((120, W, 3), 90, np.uint8)
    A = np.zeros((H, W), np.float32)
    A[200:] = 1
    out = polish.staged(pic, A, top, 0.32)
    assert out[10].mean() > 80 and out[150].mean() < 12 and out[300].mean() > 195


def test_a_speaker_moved_up_leaves_no_hole():
    pic = np.full((640, 360, 3), 180, np.uint8)
    assert polish.floor(pic, 0.4, 1.0, 0.0) is pic
    out = polish.floor(pic, 0.4, 1.0, 0.1)
    assert 0 < out[-1].mean() < 90 and (out[300] == 180).all()


def test_an_opening_is_only_seen_with_a_window():
    assert seen.windows(np.zeros((60, 160, 90, 3), np.uint8)) == []


def test_a_first_try_that_falls_back_is_a_mistake():
    k = lambda s: s.lower().split()
    assert falls_back(k("better on my page opus 5 better on"), k("so better on my page opus 5.6 is there"))
    assert not falls_back(k("open the first page of the site"), k("then send it to all your friends"))


def test_names_are_written_as_in_the_reel():
    from reelforge.director.listen import cased
    n = talk.names(pattern())
    assert n == ["Opus"]
    assert [cased(w, n) for w in ("opus", "github,", "game", "Opus", "githube")] == ["Opus", "GitHub,", "game", "Opus", "GitHub pe"]


def test_the_reader_follows_what_is_written_and_not_what_is_spoken(tmp_path):
    from types import SimpleNamespace as N

    from reelforge.director import like
    from tests.test_shelf import video
    v = video(tmp_path / "v.mp4", sound=True)
    assert like.in_hindi(v, lambda f: [N(text="\u0916\u0947\u0932 \u092c\u0928\u093e\u0913", conf=0.9)])
    assert not like.in_hindi(v, lambda f: [N(text="\u0935lag prompts", conf=0.9)])


def test_a_title_never_asks_for_what_the_user_does_not_ask():
    W = said("Go to GitHub now and see the guide, links bio mein")
    P = pattern()
    P["things"][2]["text"][0]["t"] = "Guide ke liye comment karo"
    T = talk.placed(P, [{"of": "w1", "first": W[0].id, "last": W[-1].id}], W, 5)
    same = {"titles": [{"title": 1, "lines": ["Guide ke liye comment karo"]}]}
    assert talk.fitted(Brain(same, {"lines": ["Follow for the guide"]}, {"lines": ["Guide GitHub pe dekh lo"]}), P, T, sentences(W)) == {"k1": ["Guide GitHub pe dekh lo"]}
    gone = talk.fitted(Brain(same, *[{"lines": ["Comment karo"]}] * 3), P, T, sentences(W))
    assert gone == {"k1": [""]} and not [t for t in talk.placed(P, [{"of": "w1", "first": W[0].id, "last": W[-1].id}], W, 5, new=gone) if t["text"]]


def test_small_words_are_not_marked_and_names_with_numbers_always_are():
    W = said("Aaj GTA 6 aur Opus wale models dekho.")
    got = talk.loud(Brain({"marks": [{"line": 1, "words": "aur Opus wale models"}]}), sentences(W), 0.2)
    assert {w.text for w in W if w.id in got} == {"GTA", "6", "Opus", "models"}


def test_a_small_word_in_front_of_a_name_is_not_coloured_with_it():
    W = said("Opus 5.6 aur Astra 6.3 dekho")
    R = talk.rows(pattern()["captions"], W, {W[i].id for i in (0, 1, 3, 4)}, [])
    assert [q["line"] for q in R if q["ink"] == "#fdda44"] == ["Opus 5.6", "Astra 6.3"]


def test_nobody_elses_facts_are_shown_when_the_speech_is_another():
    T = [{"what": "text_card", "from": i, "text": [{"t": x} for x in L]} for i, L in {"k1": ["~32 hours per model"], "k2": ["Opus demo", "somebody / demo.dev"], "k3": ["Prompting guide"]}.items()]
    S = sentences(said("Mera script quiz banata hai."))
    assert talk.foreign(T, {}, S, True) == {"k1": [""], "k2": ["Opus demo", ""]}
    assert talk.foreign(T, {}, S, False) == {"k2": ["Opus demo", ""]}  # the same speech as in the reel: its numbers belong to it
