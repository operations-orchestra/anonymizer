"""Step 4 (Normalisation): folding, the offset map, variant forms, separators and particles.

Synthetic strings only.
"""
import pytest

from anonymizer.normalise import normalise


@pytest.mark.parametrize("raw, folded", [
    ("José", "jose"),
    ("JOSÉ", "jose"),
    ("José", "jose"),          # e + combining acute, already decomposed
    ("Ｊｏｓｅ", "jose"),              # full-width forms (NFKC)
    ("Straße", "strasse"),           # case-fold expands ß
    ("Łukasz Søren", "lukasz soren"),  # letters with no Unicode decomposition
    ("Ærø", "aero"),
    ("İlker", "ilker"),              # dotted capital I folds to i + U+0307, the dot is dropped
    ("Ⅻ", "xii"),                     # roman numeral (NFKC)
])
def test_fold_nfkc_casefold_strip_accents(raw, folded):
    assert normalise(raw).text == folded


def test_marks_that_are_not_accents_are_kept():
    # Devanagari vowel signs are combining marks but not accents: stripping them breaks the word.
    assert normalise("हिंदी").text == "हिंदी"
