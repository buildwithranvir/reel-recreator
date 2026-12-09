"""Spellings tried for a caption (OCR reading + transcript), and the transcript check for inferred caption words."""

from reelforge.analyzers.fontmatch import spelling_candidates
from reelforge.analyzers.textstyle import _speech_match


def test_transcript_restores_dropped_space():
    sp = spelling_candidates("forthe", ["the", "week", "for", "the", "past"])
    assert sp[0] == "forthe" and sp[1] == "for the"  # tried before case variants (the coarse screen uses 3)


def test_transcript_fixes_misread_letter_with_screen_case():
    sp = spelling_candidates("Lero", ["I", "started", "at", "zero,"])
    assert sp[:2] == ["Lero", "Zero"]  # punctuation of speech dropped, capital kept from the screen


def test_speech_match():
    assert _speech_match("best?", ["my", "best?", "I'm"]) == "best?"  # on-screen punctuation kept
    assert _speech_match("aint even", ["I", "ain't", "even"]) == "aint even"  # on-screen spelling kept
    assert _speech_match("few", ["past", "few", "days,"]) == "few"
    assert _speech_match("STBND", ["the", "past", "few"]) is None  # a sign in the scene was not said


def test_filmcraft_tracks_never_share_a_frame():
    from reelforge.writers.filmcraft import _allocate, _frame_span

    fps = 24.0
    # back-to-back words whose edges fall inside the same frame (2.375 s = frame 57; 2.38 s rounds to 57 too)
    spans = [(2.167, 2.38), (2.375, 2.583), (2.583, 2.792), (0.0, 7.5)]
    alloc = _allocate(spans, fps)
    for i in range(len(spans)):
        for j in range(i + 1, len(spans)):
            if alloc[i] == alloc[j]:
                a, b = _frame_span(*spans[i], fps), _frame_span(*spans[j], fps)
                assert a[1] <= b[0] or b[1] <= a[0]


def test_misread_words_are_put_right():
    from reelforge.analyzers.wordfix import mend_line

    assert mend_line("UNEORGETTABLE") == "UNFORGETTABLE" and mend_line("rig ht now") == "right now"
    assert mend_line("i peeped you") == "i peeped you" and mend_line("ooooon") == "ooooon"  # rare words and sounds stay


def test_half_shown_words_are_left_out():
    from reelforge.analyzers.wordfix import tidy
    from reelforge.models import BBox, TextEvent

    ev = lambda t, a, b: TextEvent(id=t, text=t, start=a, end=b, bbox=BBox(x=.3, y=.5, w=.4, h=.08), color="#ffffff", font_px=40, lines=1,  # noqa: E731
                                   kind="caption", confidence=.9, samples=3)
    got = [e.text for e in tidy([ev("is", 1, 1.3), ev("is just", 1.3, 1.8), ev("UNFORGETTABLE", 2, 2.6), ev("ORGETTABLE", 2.6, 2.8), ev("OHON", 3, 3.3)], [])]
    assert got == ["is", "is just", "UNFORGETTABLE"]
