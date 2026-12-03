"""Probe: how well each span finder finds the people Pass 1 missed (dev-plan step 22, Q54, Q55).

The probe set is a tracked, labelled, synthetic YAML file (``tests/fixtures/span_probe.example.yaml``).
Each entry is one text as Pass 2 reads it (Pass 1's output), the people in it as written, the
words in it that are not people, and its half: ``tune`` or ``held-out``. Run it through
``python -m anonymizer.probe --finder``.
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from ._yamlfile import DataFileError, YamlFile
from .finder import _occurrences

DEFAULT_SPAN_SET = Path(__file__).resolve().parents[1] / "tests" / "fixtures" / "span_probe.example.yaml"

# People: lone family names, off-shift logins and nicknames, names in field values, lower-case
# names, non-English names. Words: run and fill numbers, channel and detector names, jargon,
# product and software names.
PERSON_GROUPS = ("family-name", "login", "nickname", "field", "lowercase", "non-english")
WORD_GROUPS = ("run-number", "detector", "jargon", "product")
GROUPS: tuple[str, ...] = PERSON_GROUPS + WORD_GROUPS
SPLITS: tuple[str, ...] = ("tune", "held-out")


class SpanProbeSetError(DataFileError):
    """The span probe set is invalid. The message starts with ``<path>:<line>:``."""


Target = tuple[int, int, str, str]   # start, end, person or word, the stretch as written


@dataclass(frozen=True)
class SpanProbeItem:
    group: str
    split: str
    text: str
    people: tuple[str, ...]
    words: tuple[str, ...]
    targets: tuple[Target, ...]   # every labelled occurrence, in text order

    @classmethod
    def build(cls, group: str, split: str, text: str, people=(), words=()) -> "SpanProbeItem":
        """Every whole-word occurrence of each word and each person; a person occurrence inside a
        word stretch (``Mark`` in ``Mark 1``) is not a target. ``ValueError`` names a label with none."""
        targets: list[Target] = []
        for w in words:
            at = _occurrences(text, w)
            if not at:
                raise ValueError(f"word {w!r} is not in the text")
            targets += [(s, e, "word", w) for s, e in at]
        word_stretches = list(targets)
        for p in people:
            at = [(s, e) for s, e in _occurrences(text, p)
                  if not any(s < we and ws < e for ws, we, _, _ in word_stretches)]
            if not at:
                raise ValueError(f"person {p!r} is not in the text (whole word, outside the words)")
            targets += [(s, e, "person", p) for s, e in at]
        return cls(group, split, text, tuple(people), tuple(words), tuple(sorted(targets)))


def _names(f: YamlFile, node, entry: dict, key: str) -> tuple[str, ...]:
    value = entry.get(key, [])
    if not isinstance(value, list) or not all(isinstance(v, str) and v.strip() for v in value):
        raise f.error(node, f"{key} must be a list of non-empty strings")
    return tuple(value)


def load_span_set(path: os.PathLike | str) -> list[SpanProbeItem]:
    """The span probe set at ``path``; ``SpanProbeSetError`` naming the file and line on any invalid entry."""
    f = YamlFile(path, SpanProbeSetError)
    root = f.root
    if root is None or root.tag != "tag:yaml.org,2002:seq":
        raise f.error(root, "the probe set must be a list of entries")
    items: list[SpanProbeItem] = []
    for node in root.value:
        entry = f.value(node)
        if not isinstance(entry, dict):
            raise f.error(node, "each entry must be a mapping")
        if entry.get("group") not in GROUPS:
            raise f.error(node, f"group {entry.get('group')!r} is not one of {list(GROUPS)}")
        if entry.get("split") not in SPLITS:
            raise f.error(node, f"split {entry.get('split')!r} is not one of {list(SPLITS)}")
        if not isinstance(entry.get("text"), str) or not entry["text"].strip():
            raise f.error(node, "text is missing or empty")
        people, words = _names(f, node, entry, "people"), _names(f, node, entry, "words")
        try:
            items.append(SpanProbeItem.build(entry["group"], entry["split"], entry["text"], people, words))
        except ValueError as e:
            raise f.error(node, str(e)) from None
    return items
