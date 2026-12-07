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
