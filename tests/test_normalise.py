"""Step 4 (Normalisation): folding, the offset map, variant forms, separators and particles.

Synthetic strings only.
"""
import unicodedata

import pytest

from anonymizer.normalise import (
    JOINERS, PARTICLES, family_parts, normalise, particle_forms, variant_forms,
)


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


# --- hyphens and spaces are the same ---------------------------------------------------------

@pytest.mark.parametrize("raw", [
    "Li Hua", "Li-Hua", "Li‐Hua", "Li‑Hua", "Li–Hua", "Li  Hua", "Li\tHua",
    "Li\nHua", "Li - Hua", "Li Hua", "Li　Hua",
])
def test_hyphens_and_spaces_fold_to_one_space(raw):
    assert normalise(raw).text == "li hua"


def test_a_soft_hyphen_is_dropped():
    assert normalise("Ber­g").text == "berg"


def test_a_collapsed_run_maps_back_to_the_whole_run():
    raw = "Li - Hua, Mo"
    n = normalise(raw)
    assert n.text == "li hua, mo"
    assert n.to_original(2, 3) == (2, 5)               # the one space is " - "
    assert n.to_original(0, 6) == (0, 8)               # "Li - Hua"
    s = n.text.index("mo")
    assert raw.__getitem__(slice(*n.to_original(s, s + 2))) == "Mo"


# --- optional name particles -----------------------------------------------------------------

@pytest.mark.parametrize("family, forms", [
    ("van der Berg", {"van der berg", "berg"}),
    ("Van Der Berg", {"van der berg", "berg"}),
    ("van den Broek", {"van den broek", "broek"}),
    ("von Stein", {"von stein", "stein"}),
    ("de la Cruz", {"de la cruz", "cruz"}),
    ("al-Rashid", {"al rashid", "rashid"}),
    ("bin Salem", {"bin salem", "salem"}),
    ("ibn Battuta", {"ibn battuta", "battuta"}),
    ("von Müller", {"von muller", "von mueller", "muller", "mueller"}),
    ("Vandenberg", {"vandenberg"}),                    # a particle only counts as a separate word
    ("Berg", {"berg"}),
    ("De", {"de"}),                                    # nothing left without it: kept whole
])
def test_particle_forms(family, forms):
    assert particle_forms(family) == frozenset(forms)


def test_the_particle_list_holds_the_plan_examples():
    for p in ["van", "van der", "von", "de", "de la", "al", "bin", "ibn"]:
        assert all(word in PARTICLES for word in p.split())



# --- the parts of a compound family name -----------------------------------------------------

@pytest.mark.parametrize("family, parts", [
    ("Espinoza", {"espinoza"}),
    ("Espinoza García", {"espinoza", "garcia"}),               # Spanish: paternal, maternal
    ("Pérez-Reverte", {"perez", "reverte"}),
    ("Ortega y Gasset", {"ortega", "gasset"}),                 # joined with y
    ("Silva e Santos", {"silva", "santos"}),                   # Portuguese e
    ("Puig i Cadafalch", {"puig", "cadafalch"}),               # Catalan i
    ("da Silva Santos", {"silva", "santos"}),
    ("Silva dos Santos", {"silva", "santos"}),                 # a particle inside the name
    ("de la Peña Ruiz", {"pena", "ruiz"}),
    ("van der Berg", {"berg"}),
    ("Müller-Lüdenscheidt", {"muller", "mueller", "ludenscheidt", "luedenscheidt"}),
    ("De", {"de"}),                                            # nothing left: kept whole
])
def test_family_parts(family, parts):
    assert family_parts(family) == frozenset(parts)


def test_joiners_are_not_particles():
    # y, e, i join two family names; they never start one, so particle_forms keeps them.
    assert JOINERS == frozenset({"y", "e", "i"})
    assert not JOINERS & PARTICLES


# --- round trip of the offsets ---------------------------------------------------------------

ROUND_TRIP = [
    "Called José Müller-Lüdenscheidt about HBP02.",          # accented, precomposed
    "Called José Müller about HBP02.",          # accented, decomposed
    "The ﬁnal ﬂag: Straße, Œuvre, Ǆemal, ㎏ and Ⅻ.",        # ligatures and compatibility forms
    "李华 asked 張偉 to check ＨＢ０２ (full width).",        # CJK and full-width Latin
    "ﾀﾅｶﾞﾜ and 田中 on shift; 김민준 too.",                   # half-width katakana, Hangul
    "İlker  -  Øyvind­sen\tal-Rashid",                  # dotted I, a run, a soft hyphen
]


@pytest.mark.parametrize("raw", ROUND_TRIP)
def test_every_word_round_trips(raw):
    n = normalise(raw)
    pos = 0
    for word in n.text.split(" "):
        start, end = pos, pos + len(word)
        pos = end + 1
        if not word:
            continue
        ostart, oend = n.to_original(start, end)
        assert normalise(raw[ostart:oend]).text == word, (word, raw[ostart:oend])


@pytest.mark.parametrize("raw", ROUND_TRIP)
def test_the_map_is_monotonic_and_covers_the_original(raw):
    n = normalise(raw)
    assert list(n.starts) == sorted(n.starts) and list(n.ends) == sorted(n.ends)
    assert all(s < e for s, e in zip(n.starts, n.ends))
    assert n.to_original(0, len(n.text)) == (0, len(raw))


@pytest.mark.parametrize("raw", ROUND_TRIP)
def test_folding_by_character_equals_folding_the_whole_name(raw):
    # The directory folds a name in one piece; the text is folded character by character.
    for word in raw.split():
        assert "".join(normalise(word).text.split()) == "".join(
            normalise(unicodedata.normalize("NFKC", word)).text.split())


def test_half_width_katakana_matches_the_full_width_name():
    assert normalise("ﾀﾅｶﾞﾜ").text == normalise("タナガワ").text
