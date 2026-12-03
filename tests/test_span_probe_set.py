"""Step 22, box 2: the labelled synthetic probe set for the span finder (Q54, Q55).

Each entry is one text as Pass 2 reads it (Pass 1's output: known names are role tokens), the
people in it as written, and the words in it that are not people. Every entry is in the
``tune`` half or the ``held-out`` half; the held-out half is kept for any later prompt change.
"""
from __future__ import annotations

import collections

import pytest

from anonymizer.span_probe import DEFAULT_SPAN_SET, GROUPS, SPLITS, SpanProbeItem, SpanProbeSetError, load_span_set


@pytest.fixture(scope="module")
def items(fixture_path):
    return load_span_set(fixture_path("span_probe.example.yaml"))


def test_the_default_set_is_the_tracked_fixture(fixture_path):
    assert DEFAULT_SPAN_SET == fixture_path("span_probe.example.yaml")


def test_every_item_is_labelled(items):
    assert items and all(isinstance(i, SpanProbeItem) for i in items)
    assert {i.split for i in items} == set(SPLITS)
    assert {i.group for i in items} == set(GROUPS)


def test_each_labelled_stretch_is_cut_from_its_own_text(items):
    for i in items:
        for start, end, label, name in i.targets:
            assert i.text[start:end] == name and label in ("person", "word")


def test_every_group_is_in_both_halves_and_the_halves_are_about_even(items):
    by = collections.Counter((i.group, i.split) for i in items)
    for g in GROUPS:
        assert by[(g, "tune")] >= 2 and by[(g, "held-out")] >= 2, g
    n = collections.Counter(i.split for i in items)
    assert abs(n["tune"] - n["held-out"]) <= 2


def test_the_plan_cases_are_there(items):
    people = {name for i in items for _, _, label, name in i.targets if label == "person"}
    words = {name for i in items for _, _, label, name in i.targets if label == "word"}
    assert {"Smith", "Doe", "lyu", "Mo"} <= people
    assert {"Mark 1", "HB"} <= words
    assert any(i.group == "field" and len(i.text.split()) <= 3 for i in items)
    assert any("[" in i.text for i in items)        # Pass 1's role tokens are in the text


def test_a_person_inside_a_word_stretch_is_not_a_target():
    item = SpanProbeItem.build("product", "tune", "Mark tested the Mark 1 board", ("Mark",), ("Mark 1",))
    assert [(s, label) for s, _, label, _ in item.targets] == [(0, "person"), (16, "word")]


def write(tmp_path, body):
    p = tmp_path / "set.yaml"
    p.write_text(body, encoding="utf-8")
    return p


@pytest.mark.parametrize("body, message", [
    ("- {group: login, split: tune, text: 'asked lyu', people: [lyx]}\n", "not in the text"),
    ("- {group: login, split: tune, text: 'Monitor it', people: [Mo]}\n", "not in the text"),
    ("- {group: login, split: test, text: 'asked lyu', people: [lyu]}\n", "split"),
    ("- {group: nope, split: tune, text: 'asked lyu', people: [lyu]}\n", "group"),
    ("- {split: tune, text: 'asked lyu', people: [lyu]}\n", "group"),
    ("- {group: login, split: tune, text: 'asked lyu', people: lyu}\n", "list"),
    ("{group: login}\n", "list of entries"),
])
def test_an_invalid_entry_names_its_line(tmp_path, body, message):
    with pytest.raises(SpanProbeSetError) as e:
        load_span_set(write(tmp_path, "# header\n" + body))
    assert ":2:" in str(e.value) and message in str(e.value)


def test_a_record_with_no_name_and_no_labelled_word_is_allowed(tmp_path):
    (item,) = load_span_set(write(tmp_path, "- {group: run-number, split: tune, text: 'All quiet.'}\n"))
    assert item.targets == ()
