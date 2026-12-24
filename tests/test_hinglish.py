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


def test_where_two_hearings_differ_the_sentence_decides():
    from reelforge.director.hinglish import doubts
    W = [Said(w, i, i + .8, 1.0, f"0:{i}") for i, w in enumerate("वो model को भेशता है। सारा काम free. just comment handle will make it".split())]

    class B:
        asked = []

        def ask(self, system, text, **k):
            self.asked.append(text)
            return {"a": "no such word", "b": "to send", "right": "भेजता", "sure": 9}

    b = B()
    out, told = doubts(b, W, [["भेशता", "भेज़ता"], ["सारा", "सारे"], ["nowhere", "anywhere"]])
    assert " ".join(w.text for w in out) == "वो model को भेजता है। सारा काम free. just comment and I will make it"
    assert len(b.asked) == 1 and "[[भेशता]]" in b.asked[0] and "सारा" not in b.asked[0]  # a different ending is no reason to ask
    assert len(told) == 2 and "bhejata" in told[1] and all(p.b <= q.a + 1e-6 for p, q in zip(out, out[1:]))


def test_what_two_hearings_have_in_common_is_not_told():
    from reelforge.director.listen import differ
    assert differ("I run the Model here".split(), "I ran the model, here".split()) == [["run", "ran"]]
