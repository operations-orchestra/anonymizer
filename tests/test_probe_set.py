"""Step 19, box 2: the labelled synthetic probe set for the hint referee (design doc L5).

Every sentence is invented; candidates are invented people. The set covers the walkthrough's
groups: lowercase single names, ``HB`` (person or detector), ``Will``/``Mark``/``Turner``,
``Mark 1 prototype`` and the two ``Victor``s.
"""
from __future__ import annotations

import collections

import pytest

from anonymizer.probe import LABELS, ProbeItem, ProbeSetError, load_probe_set


@pytest.fixture(scope="module")
def items(fixture_path):
    return load_probe_set(fixture_path("hint_probe.example.yaml"))


def test_every_item_is_a_probe_item_with_a_known_label(items):
    assert items and all(isinstance(i, ProbeItem) for i in items)
    assert {i.label for i in items} <= LABELS


def test_each_hint_is_cut_from_its_own_sentence(items):
    for i in items:
        assert i.sentence[i.hint.start:i.hint.end] == i.hint.text == i.word


def test_group_sizes_follow_the_walkthrough(items):
    groups = collections.Counter(i.group for i in items)
    assert groups == {"lowercase": 25, "hb": 21, "will-mark-turner": 19, "mark-1-prototype": 1, "two-victors": 2}


def test_labels_per_group_follow_the_walkthrough(items):
    by = collections.Counter((i.group, i.label) for i in items)
    assert by[("lowercase", "person")] == 13 and by[("lowercase", "word")] == 12
    assert by[("hb", "person")] == 9 and by[("hb", "word")] == 12
    assert by[("mark-1-prototype", "word")] == 1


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
    bad.write_text("- {group: g, sentence: 'Will ran.', word: Will, candidate: Will Ames, label: maybe}\n")
    with pytest.raises(ProbeSetError, match=r"bad\.example\.yaml:1: .*label"):
        load_probe_set(bad)


def test_a_word_missing_from_its_sentence_is_refused(tmp_path):
    bad = tmp_path / "bad.example.yaml"
    bad.write_text("- {group: g, sentence: 'Ran.', word: Will, candidate: Will Ames, label: person}\n")
    with pytest.raises(ProbeSetError, match="not in"):
        load_probe_set(bad)
