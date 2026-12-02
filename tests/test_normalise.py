"""Step 4 (Normalisation): folding, the offset map, variant forms, separators and particles.

Synthetic strings only.
"""
import pytest

from anonymizer.normalise import normalise, variant_forms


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


# --- the offset map back to the original ---------------------------------------------------

@pytest.mark.parametrize("raw, word, folded_word", [
    ("Called Straße Mo today", "Mo", "mo"),            # ß → ss: one char becomes two
    ("Called José Mo today", "Mo", "mo"),        # combining accent: two chars become one
    ("The ﬁnn team, Mo", "Mo", "mo"),                  # ligature: one char becomes two
    ("İlker and Mo", "Mo", "mo"),                      # İ: one char becomes one, via two
    ("Ｍｏ and Mo", "Ｍｏ", "mo"),                        # full width at the start
])
def test_offsets_after_a_length_change(raw, word, folded_word):
    n = normalise(raw)
    start = n.text.index(folded_word, n.text.index(" ") if word == "Mo" else 0)
    ostart, oend = n.to_original(start, start + len(folded_word))
    assert raw[ostart:oend] == word


def test_a_span_inside_an_expanded_char_covers_the_whole_char():
    n = normalise("ﬁnn")
    assert n.text == "finn"
    assert n.to_original(0, 1) == (0, 1)
    assert n.to_original(1, 2) == (0, 1)               # the "i" also comes from the ligature
    assert n.to_original(1, 4) == (0, 3)


def test_offsets_cover_every_char_and_reject_bad_spans():
    n = normalise("Straße")
    assert len(n.starts) == len(n.ends) == len(n.text)
    assert n.to_original(0, len(n.text)) == (0, len("Straße"))
    for bad in [(-1, 2), (2, 1), (0, len(n.text) + 1)]:
        with pytest.raises(ValueError):
            n.to_original(*bad)
    assert n.to_original(3, 3) == (3, 3)               # an empty span stays empty


# --- extra variant forms: ü→ue, ö→oe, ä→ae, ß→ss --------------------------------------------

@pytest.mark.parametrize("name, forms", [
    ("Müller", {"muller", "mueller"}),
    ("MÜLLER", {"muller", "mueller"}),
    ("Jörg Ähnlich", {"jorg ahnlich", "joerg aehnlich"}),
    ("Strauß", {"strauss"}),                           # ß folds to ss anyway: one form
    ("Jose", {"jose"}),                                # nothing to transliterate
    ("Mu\u0308ller", {"muller", "mueller"}),          # u + combining diaeresis
])
def test_variant_forms(name, forms):
    assert variant_forms(name) == frozenset(forms)


def test_text_written_with_ue_matches_a_variant_of_the_directory_name():
    assert normalise("Mueller").text in variant_forms("Müller")
    assert normalise("Muller").text in variant_forms("Müller")
