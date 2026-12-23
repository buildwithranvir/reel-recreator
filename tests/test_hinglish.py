"""Hindi words in English letters."""
from reelforge.director.hinglish import letters, roman
from reelforge.director.listen import Said


def test_common_words_by_rule():
    assert [letters(w) for w in ("है", "नहीं", "क्योंकि", "कंप्यूटर", "थोड़ा", "मशीन")] == ["hai", "nahi", "kyunki", "kanpyootar", "thoda", "mashin"]


def test_only_hindi_changes_and_times_stay():
    W = [Said("वो", 0, .2), Said("सारी,", .2, .5), Said("PDF", .5, .8), Said("डाउनलोड", .8, 1.2), Said("है।", 1.2, 1.4)]

    class B:
        def ask(self, *a, schema=None, **k):
            assert len(schema["required"]) == 4
            return {"1": "वो", "2": "saari", "3": "Download", "4": "nonsense 99"}

    R = roman(B(), W)
    assert [w.text for w in R] == ["wo", "saari,", "PDF", "download", "hai."] and [(w.a, w.b) for w in R] == [(w.a, w.b) for w in W]
    assert roman(None, W)[0].text == "wo"
    assert roman(None, W[2:3]) == W[2:3]


def test_misheard_words_only_when_they_sound_alike():
    from reelforge.director.hinglish import mend
    W = [Said(w, i, i + .8) for i, w in enumerate("You answer them just comment handle will make it. Under 60 lines".split())]

    class B:
        def ask(self, *a, **k):
            return {"fixes": [{"heard": "comment handle will", "right": "comment and we'll", "sure": 9}, {"heard": "answer them", "right": "download them", "sure": 9}, {"heard": "60 lines", "right": "16 lines", "sure": 10}, {"heard": "make it", "right": "bake it", "sure": 5}]}

    out, told = mend(B(), W)
    assert " ".join(w.text for w in out) == "You answer them just comment and we'll make it. Under 60 lines" and len(told) == 1
    assert all(p.b <= q.a + 1e-6 for p, q in zip(out, out[1:]))
