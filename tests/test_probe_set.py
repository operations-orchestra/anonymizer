"""Step 19, box 2: the labelled synthetic probe set for the hint referee (design doc L5).

Every sentence is invented; candidates are invented people. The set covers the walkthrough's
groups: lowercase single names, ``HB`` (person or detector), ``Will``/``Mark``/``Turner``,
``Mark 1 prototype`` and the two ``Victor``s.
"""
from __future__ import annotations

import collections

import pytest

from anonymizer.probe import LABELS, SPLITS, ProbeItem, ProbeSetError, load_probe_set


@pytest.fixture(scope="module")
def items(fixture_path):
    return load_probe_set(fixture_path("hint_probe.example.yaml"))


def test_every_item_is_a_probe_item_with_a_known_label(items):
    assert items and all(isinstance(i, ProbeItem) for i in items)
    assert {i.label for i in items} <= LABELS


def test_each_hint_is_cut_from_its_own_sentence(items):
    for i in items:
        assert i.sentence[i.hint.start:i.hint.end] == i.hint.text == i.word


# Step 19's set, per group: the step 25 set holds at least twice as many in each.
STEP19 = {"lowercase": 25, "hb": 21, "will-mark-turner": 19, "mark-1-prototype": 1, "two-victors": 2}


def test_every_walkthrough_group_has_grown_to_twice_its_size(items):
    groups = collections.Counter(i.group for i in items)
    for g, n in STEP19.items():
        assert groups[g] >= 2 * n, g


def test_every_group_holds_people_and_words(items):
    by = collections.Counter((i.group, i.label) for i in items)
    for g in collections.Counter(i.group for i in items):
        if g == "mark-1-prototype":
            assert by[(g, "word")] >= 2 and by[(g, "person")] == 0
            continue
        assert by[(g, "person")] >= 2 and by[(g, "word")] >= 2, g


# --- step 25, box 1: a held-out half -------------------------------------------------------

def test_every_item_is_in_a_half(items):
    assert {i.split for i in items} == set(SPLITS)


def test_every_group_has_both_halves_of_about_equal_size(items):
    by = collections.Counter((i.group, i.split) for i in items)
    for g in collections.Counter(i.group for i in items):
        assert by[(g, "tune")] >= 1 and by[(g, "held-out")] >= 1, g
        assert abs(by[(g, "tune")] - by[(g, "held-out")]) <= 2, g


def test_both_halves_hold_people_and_words(items):
    by = collections.Counter((i.split, i.label) for i in items)
    for split in SPLITS:
        assert by[(split, "person")] >= 20 and by[(split, "word")] >= 20, split


def test_a_missing_or_unknown_split_is_refused(tmp_path):
    for split in ("", "split: test, "):
        bad = tmp_path / "bad.example.yaml"
        bad.write_text("# header\n- {group: g, " + split
                       + "sentence: 'Will ran.', word: Will, candidate: Will Ames, label: person}\n")
        with pytest.raises(ProbeSetError, match=r"bad\.example\.yaml:2: .*split"):
            load_probe_set(bad)


def test_the_lowercase_leaks_of_trf_are_in_the_set(items):
    sentences = {i.sentence for i in items if i.group == "lowercase" and i.label == "person"}
    for s in ("victor checked the plots", "grant will take the night shift", "ping dean about HV",
              "hunter reset the crate", "handed over to grant at 15:00"):
        assert s in sentences


def test_occurrence_picks_the_second_victor(items):
    second = [i for i in items if i.group == "two-victors" and i.occurrence == 2]
    assert len(second) == 1
    s = second[0]
    assert s.hint.start == s.sentence.index("Victor", s.sentence.index("Victor") + 1)


def test_an_invalid_label_names_file_and_line(tmp_path):
    bad = tmp_path / "bad.example.yaml"
    bad.write_text("- {group: g, split: tune, sentence: 'Will ran.', word: Will, candidate: Will Ames, label: maybe}\n")
    with pytest.raises(ProbeSetError, match=r"bad\.example\.yaml:1: .*label"):
        load_probe_set(bad)


def test_a_word_missing_from_its_sentence_is_refused(tmp_path):
    bad = tmp_path / "bad.example.yaml"
    bad.write_text("- {group: g, split: tune, sentence: 'Ran.', word: Will, candidate: Will Ames, label: person}\n")
    with pytest.raises(ProbeSetError, match="not in"):
        load_probe_set(bad)


# --- step 25, box 2: the hint kinds new since step 24 ----------------------------------------

from anonymizer.matcher import match                      # noqa: E402
from anonymizer.people import Person                      # noqa: E402
from anonymizer.variants import variants                  # noqa: E402
from anonymizer.wordlists import NAME_WORDS, common_words, load_word_lists   # noqa: E402

NEW_GROUPS = ("name-word", "lower-will-mark", "next-to-name")
OTHER = Person(id=99, familyname="Okonkwo", givenname="Ada")   # the person behind each role token


def person(candidate: str, id: int = 1) -> Person:
    given, family = candidate.split(" ", 1)
    return Person(id=id, familyname=family, givenname=given)


def test_the_new_hint_kinds_have_their_groups(items):
    groups = {i.group for i in items}
    assert set(NEW_GROUPS) <= groups


@pytest.mark.parametrize("group", ["name-word", "lower-will-mark"])
def test_each_lower_case_entry_is_an_ambiguous_word_hint_of_pass_1(items, group):
    """With the candidate on shift and the tracked word lists, Pass 1 makes the entry's hint an
    ``ambiguous-word`` hint (step 24, Q60 a) and replaces nothing."""
    words = common_words()
    entries = [i for i in items if i.group == group]
    assert entries
    for i in entries:
        m = match(i.sentence, variants([person(i.candidate)], words), words)
        assert m.replaced == (), i.sentence
        assert [(h.start, h.end, h.reason) for h in m.hints if h.start == i.hint.start] == \
            [(i.hint.start, i.hint.end, "ambiguous-word")], i.sentence


def test_the_name_words_come_from_name_words_txt(items):
    name_words = load_word_lists(NAME_WORDS)
    assert {i.word for i in items if i.group == "name-word"} <= name_words
    assert {i.word for i in items if i.group == "lower-will-mark"} == {"will", "mark"}


def test_each_next_to_name_entry_stays_a_hint_beside_another_persons_name(items):
    """Put back a name for each role token, of someone else on shift: Pass 1 replaces it and
    leaves the entry's word a hint of the candidate, not joined to it (step 24 joins the same
    person only)."""
    words = common_words()
    entries = [i for i in items if i.group == "next-to-name"]
    assert entries
    for i in entries:
        raw = i.sentence
        for token in ("[Shift leader]", "[DQM shifter]", "[Technical shifter]"):
            raw = raw.replace(token, OTHER.familyname)
        assert "[" not in raw, i.sentence
        m = match(raw, variants([person(i.candidate), OTHER], words), words)
        assert {s.text for s in m.replaced} == {OTHER.familyname}, i.sentence
        assert any(h.text == i.word and h.person_ids == (1,) for h in m.hints), i.sentence
        assert all(r.person_ids == (OTHER.id,) for r in m.replaced), i.sentence
