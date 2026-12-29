"""The rough cut: mistakes go, the best take stays, and nothing that was meant is lost."""
import numpy as np

from reelforge.director.listen import Heard, Said, load, save, settle
from reelforge.director import roughcut
from reelforge.director.roughcut import rough


def talk(*parts, sure=0.95) -> Heard:
    """Words of 0.25 s with 0.05 s between them; a number is a silence in seconds."""
    words, t = [], 0.5
    for p in parts:
        if isinstance(p, (int, float)):
            t += p
            continue
        for w in p.split():
            words.append(Said(w, round(t, 2), round(t + 0.25, 2), sure))
            t += 0.3
    loud = np.full(int((t + 1) * 100), -65.0)
    for w in words:
        loud[int(w.a * 100):int(w.b * 100)] = -15
    return Heard(words, loud, "en", t + 1)


said = lambda c: " ".join(p.text for p in c.pieces)


def test_a_broken_start_goes_and_the_whole_line_stays():
    c = rough([talk("They paste one giant prompt and", 2, "They paste one giant prompt and wonder why it fails.")])
    assert said(c) == "They paste one giant prompt and wonder why it fails."


def test_the_later_of_two_equal_takes_is_used_and_the_better_of_two_unequal_ones():
    line = "An agent checks its own work until it is right."
    c = rough([talk(line, 2, line)])
    assert said(c) == line and c.pieces[0].a > 3
    c = rough([talk(line, 2, "An agent um checks its its own", 0.9, "work until it is right.")])
    assert c.pieces[0].a < 1


def test_takes_are_found_across_clips_and_keep_their_place():
    c = rough([talk("This is the first point here.", 1, "Then we um um look at the", 1.5, "second point."), talk("This is the first point here.")])
    assert [p.clip for p in c.pieces][0] == 1 and said(c).startswith("This is the first point here.") and said(c).count("first point") == 1


def test_lines_that_only_look_alike_both_stay():
    for x, y in (("Mistake number one is giving it no example.", "Mistake number two is giving it no example."), ("For code I use ChatGPT.", "For code I use Gemini."),
                 ("It is good at writing long code.", "It is not good at writing long code.")):
        assert said(rough([talk(x, 1, y)])) == f"{x} {y}"


def test_ums_and_stumbles_go_but_words_said_twice_on_purpose_stay():
    assert said(rough([talk("A token is a token is", 0.2, "um", 0.2, "a small piece.")])).lower() == "a token is a small piece."
    assert said(rough([talk("This is very very slow.")])) == "This is very very slow."


def test_an_um_glued_to_its_neighbours_stays_and_is_told():
    h = talk("This um works well today.")
    h.loud[40:220] = -15
    c = rough([h])
    assert len(c.pieces) == 1 and "um" in c.unsure[0]


def test_long_silence_is_shortened_and_no_word_is_cut_into():
    h = talk("First we ask,", 0.8, "then we check.", 6, "Done with that now.")
    c = rough([h])
    assert sum(p.b - p.a for p in c.pieces) < 5
    inside = lambda w: any(p.a <= w.a and w.b <= p.b for p in c.pieces)
    assert all(inside(w) for w in h.words)


def test_words_dated_into_a_silence_are_put_right_and_made_up_ones_dropped():
    h = talk("One two three.", 2, "They paste it.")
    true = h.words[3].a
    h.words[3].a, h.words[3].b = true - 1.5, true - 1.0
    h.words.append(Said("Thanks!", h.seconds - 0.6, h.seconds - 0.2, 0.3))
    settle(h)
    assert abs(h.words[3].a - true) < 0.05 and h.words[-1].text == "it."


def test_nothing_said(tmp_path):
    h = Heard([], np.full(300, -60.0), "en", 3)
    assert rough([h]).pieces == [] and rough([]).pieces == []
    save(h, tmp_path / "h.json")
    assert load(tmp_path / "h.json").seconds == 3 and load(tmp_path / "none.json") is None


def test_real_speech_with_two_languages():
    """Patterns from the first real recording."""
    from reelforge.director.listen import spell
    fixed = [w.text for w in spell([Said("TagGPT,", 0, 1), Said("O", 1, 1.2), Said("-Lama.", 1.2, 1.5), Said("olama", 2, 3), Said("Llama", 3, 4), Said("chat", 4, 5), Said("GPT's", 5, 6), Said("openly", 6, 7)], [])]
    assert fixed == ["ChatGPT,", "Ollama.", "Ollama", "Llama", "ChatGPT's", "openly"]
    t, W = 0.5, []
    for text, wait in (("you need two things,", .3), ("firstly, Ollama,", .6), ("firstly, Ollama, which,", 2.2), ("firstly, Ollama, जो आप download कर सकते हैं.", 1), ("सबसे पहले, वो सारी,", 2.5), ("वो सारी PDF को समझता है.", 1), ("तो अब बताओ कि", 7), ("so now tell me what we make next.", 1)):
        for w in text.split():
            W.append(Said(w, round(t, 2), round(t + .25, 2)))
            t += .3
        t += wait
    h = Heard(W, np.full(int(t * 100) + 100, -60.0), "hi", t + 1)
    for w in W:
        h.loud[int(w.a * 100):int(w.b * 100)] = -15
    kept = " ".join(x.text for x in rough([h]).lines if x.keep)
    assert kept == "you need two things, firstly, Ollama, जो आप download कर सकते हैं. सबसे पहले, वो सारी PDF को समझता है. so now tell me what we make next."


def test_a_thought_of_a_long_line_can_go_alone():
    import numpy as np
    from reelforge.director.listen import Heard, Said
    text = "it runs on your own machine today, so it is a little bit slow, but it does all of it for free, it eats some memory of it, and that is all right"
    W = [Said(w, round(1 + i * 0.4, 2), round(1.3 + i * 0.4, 2)) for i, w in enumerate(text.split())]
    h = Heard(W, np.full(int(W[-1].b * 100) + 100, -65.0), "en", W[-1].b + 1)
    for w in W:
        h.loud[int(w.a * 100):int(w.b * 100)] = -15
    full = roughcut.rough([h])
    assert len(full.lines) == 5 and len(full.pieces) == 1  # divided for the user, not in the film
    assert [w for x in full.lines for w in x.words] == W
    less = roughcut.rough([h], {full.lines[3].id: False})
    assert len(less.pieces) == 2 and "memory" not in " ".join(p.text for p in less.pieces) and not less.lines[3].keep
    gone = full.lines[3]
    assert less.pieces[0].b <= gone.a + 0.01 and less.pieces[1].a >= gone.b - 0.01


def test_a_click_in_a_quiet_clip_is_not_a_word():
    """A clip that is mostly silence: the click is far below the voice, yet louder than the room."""
    h = talk("One two three.", 6, "I wrote it.", 9)
    k = int((h.words[2].b + 1) / 0.01)
    h.loud[k:k + 60] = float(max(h.level(w.a, w.b).max() for w in h.words)) - 13
    h.words.insert(3, Said("so", k * 0.01, k * 0.01 + 1.7, 0.97))
    settle(h)
    assert not any(w.text == "so" and w.a < h.words[-3].a - 0.5 for w in h.words)


# ---- a voice without words
def test_a_start_that_was_not_written_down_is_listened_to_again():
    from reelforge.director.listen import between, matched, silent

    h = talk(5, "jo aap kahin se bhi download kar sakte hain")
    first = h.words[0].a
    h.loud[90:250] = h.loud[400:530] = -16
    V = [(0.9, 2.5), (4.0, 5.3), (first, h.words[-1].b)]
    spots = silent(h, V)
    assert [(round(a, 1), round(b, 1)) for a, b in spots] == [(0.7, 2.7), (3.8, 5.5)]
    assert silent(h, V[2:]) == [] and silent(h, [(0.9, 1.3), V[2]]) == []  # nothing is missing, or only a cough
    W = between(h.words, [Said("Firstly,", 1.0, 1.4, .3), Said("Ollama,", 1.4, 1.9, .9), Said("which?", 1.9, 2.4, .9)], *spots[0])
    more = matched([Said("फर्स्ली,", 4.0, 4.5, .6), Said("ओ", 4.6, 4.8, .6), Said("लामा.", 4.8, 5.3, .9)], W, [])
    assert [w.text for w in more] == ["Firstly,", "Ollama."]
    h.words = between(W, more, *spots[1])
    assert said(rough([h])) == "Firstly, Ollama jo aap kahin se bhi download kar sakte hain"


def test_guessed_sounds_are_no_words():
    from reelforge.director.listen import between

    W = [Said("hello", 3, 3.4)]
    assert between(W, [Said("thanks", 1, 1.4, .2), Said("bye", 1.5, 2, .3)], .8, 2.6) == W
    assert [w.text for w in between(W, [Said("oh", 1, 1.4, .9), Said("Hello.", 2.8, 3, .9)], .8, 3)] == ["oh", "hello"]  # the next word, heard twice
