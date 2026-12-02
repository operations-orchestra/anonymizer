"""Step 8 (Replacement and fields): rewriting text, fields and the author.

Synthetic people only: the ones in ``fixtures/people.example.yaml`` and its overlay, or built
here. Roles are given as ``on_shift`` would return them. The word list is passed in.
"""
import pytest

from anonymizer.matcher import Matches, match
from anonymizer.people import Person, YamlPeopleDirectory
from anonymizer.replace import pass1
from anonymizer.types import Span
from anonymizer.variants import variants

NO_WORDS = frozenset()
JANE, LI_HUA, MOHAMMAD, PIETER, MARK = 123456, 234567, 345678, 456789, 567890
ROLES = {JANE: ("HCAL DOC",), LI_HUA: ("DQM shifter",), MOHAMMAD: ("DQM shifter", "DCS shifter"),
         PIETER: ("Shift leader",), MARK: ("Tracker DOC",)}


@pytest.fixture(scope="module")
def directory(fixture_path):
    return YamlPeopleDirectory(fixture_path("people.example.yaml"),
                               fixture_path("people.overlay.example.yaml"))


@pytest.fixture(scope="module")
def on_shift(directory):
    return variants([directory.get(i) for i in ROLES], NO_WORDS)


def run(text, vs, words=NO_WORDS, roles=ROLES):
    return pass1(text, match(text, vs, words), roles)


# --- box 1: Pass 1 applies its spans to the original text; hints are mapped into the result ---

def test_names_become_roles(on_shift):
    r = run("Called Jane Doe and Li Hua Yu about HBP02.", on_shift)
    assert r.text == "Called [HCAL DOC] and [DQM shifter] about HBP02."
    assert [s.text for s in r.replaced] == ["Jane Doe", "Li Hua Yu"]


def test_replaced_spans_keep_their_original_offsets(on_shift):
    text = "Jane Doe, then Li Hua Yu."
    r = run(text, on_shift)
    assert [text[s.start:s.end] for s in r.replaced] == ["Jane Doe", "Li Hua Yu"]


def test_hints_are_mapped_into_the_rewritten_text(directory):
    words = frozenset({"mark"})
    vs = variants([directory.get(JANE), directory.get(MARK)], words)
    r = run("Jane Doe paged. Mark the run bad, said Mohammad.", vs, words)
    assert r.text == "[HCAL DOC] paged. Mark the run bad, said Mohammad."
    (h,) = r.hints
    assert (h.text, h.reason) == ("Mark", "common-word")
    assert r.text[h.start:h.end] == "Mark"


def test_offsets_after_several_replacements_of_different_lengths(on_shift):
    text = "Straße ﬁx: Mo, then Li Hua Yu, then Pieter van der Berg; next, Jane."
    vs = on_shift
    m = match(text, vs, NO_WORDS)
    # a hint placed by hand after all the replacements: "next"
    at = text.index("next")
    hint = Span(at, at + 4, "next", "name", "model")
    r = pass1(text, Matches(m.replaced, (hint,)), ROLES)
    assert r.text == ("Straße ﬁx: [DQM shifter/DCS shifter], then [DQM shifter], "
                      "then [Shift leader]; next, [HCAL DOC].")
    (h,) = r.hints
    assert r.text[h.start:h.end] == "next"


def test_no_matches_leave_the_text_unchanged(on_shift):
    r = run("HB occupancy fine.", on_shift)
    assert (r.text, r.replaced, r.hints) == ("HB occupancy fine.", (), ())
