"""Probe: how well each hint referee tells a person from a word (dev-plan step 19, design doc L5).

The probe set is a tracked, labelled, synthetic YAML file (``tests/fixtures/hint_probe.example.yaml``).
Each entry is one Pass 1 hint in one sentence, its candidate person, and the label ``person``,
``word`` or ``ambiguous``. Ambiguous entries are run but not scored.
"""
from __future__ import annotations

import os
from dataclasses import dataclass

from ._yamlfile import DataFileError, YamlFile
from .types import Span

LABELS: frozenset[str] = frozenset({"person", "word", "ambiguous"})
_REQUIRED = ("group", "sentence", "word", "candidate", "label")


class ProbeSetError(DataFileError):
    """The probe set is invalid. The message starts with ``<path>:<line>:``."""


@dataclass(frozen=True)
class ProbeItem:
    group: str          # the walkthrough case it probes
    sentence: str       # the text the referee reads
    word: str           # the hint as written
    candidate: str      # the person Pass 1 thinks it might be
    label: str          # person, word or ambiguous
    occurrence: int     # which occurrence of ``word`` in ``sentence`` is the hint
    hint: Span          # the hint, indexing ``sentence``


def _find(sentence: str, word: str, occurrence: int) -> int:
    at = -1
    for _ in range(occurrence):
        at = sentence.find(word, at + 1)
        if at < 0:
            return -1
    return at


def load_probe_set(path: os.PathLike | str) -> list[ProbeItem]:
    """The probe set at ``path``; ``ProbeSetError`` naming the file and line on any invalid entry."""
    f = YamlFile(path, ProbeSetError)
    root = f.root
    if root is None or root.tag != "tag:yaml.org,2002:seq":
        raise f.error(root, "the probe set must be a list of entries")
    items: list[ProbeItem] = []
    for node in root.value:
        entry = f.value(node)
        if not isinstance(entry, dict):
            raise f.error(node, "each entry must be a mapping")
        missing = [k for k in _REQUIRED if not isinstance(entry.get(k), str) or not entry[k]]
        if missing:
            raise f.error(node, f"missing or empty: {', '.join(missing)}")
        if entry["label"] not in LABELS:
            raise f.error(node, f"label {entry['label']!r} is not one of {sorted(LABELS)}")
        occurrence = entry.get("occurrence", 1)
        if type(occurrence) is not int or occurrence < 1:
            raise f.error(node, "occurrence must be a whole number from 1")
        start = _find(entry["sentence"], entry["word"], occurrence)
        if start < 0:
            raise f.error(node, f"{entry['word']!r} (occurrence {occurrence}) is not in {entry['sentence']!r}")
        hint = Span(start, start + len(entry["word"]), entry["word"], "name", "common-word")
        items.append(ProbeItem(entry["group"], entry["sentence"], entry["word"], entry["candidate"],
                               entry["label"], occurrence, hint))
    return items
