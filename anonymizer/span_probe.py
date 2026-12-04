"""Probe: how well each span finder finds the people Pass 1 missed (dev-plan step 22, Q54, Q55).

The probe set is a tracked, labelled, synthetic YAML file (``tests/fixtures/span_probe.example.yaml``).
Each entry is one text as Pass 2 reads it (Pass 1's output), the people in it as written, the
words in it that are not people, and its half: ``tune`` or ``held-out``. Run it through
``python -m anonymizer.probe --finder``.
"""
from __future__ import annotations

import os
import statistics
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Optional, Sequence

from ._yamlfile import DataFileError, YamlFile
from .finder import LlamaSpanModel, _occurrences
from utils.llama import EndpointRefused

from .model import SpacyModel, SpanModel, StubModel, not_a_name
from .types import Span
from .wordlists import jargon_terms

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


# --- running and scoring ------------------------------------------------------------------

@dataclass(frozen=True)
class SpanOutcome:
    item: SpanProbeItem
    spans: tuple[Span, ...]        # what Pass 2 would keep: after the digit, detector and jargon filters
    filtered: int                  # spans the filters dropped
    not_in_text: tuple[str, ...]   # names the finder gave that the text does not hold (LLM only)
    seconds: float
    error: Optional[str]           # the exception's type name when the call failed


def run_span_probe(finder: SpanModel, items: Iterable[SpanProbeItem],
                   jargon: Optional[Iterable[str]] = None) -> list[SpanOutcome]:
    """Ask ``finder`` for the spans in every item, timing each call, and apply the filters every
    finder gets in the pipeline: ``model.not_a_name`` (step 21) and the jargon list (Q39)."""
    jargon = jargon_terms() if jargon is None else frozenset(jargon)
    out: list[SpanOutcome] = []
    for i in items:
        t0 = time.perf_counter()
        try:
            spans, error = list(finder.find(i.text, ())), None
        except Exception as e:
            spans, error = [], type(e).__name__
        seconds = time.perf_counter() - t0
        kept = tuple(s for s in spans if not not_a_name(s) and s.text not in jargon)
        missing = tuple(getattr(finder, "missing", ()) or ()) if error is None else ()
        out.append(SpanOutcome(i, kept, len(spans) - len(kept), missing, seconds, error))
    return out


def _touches(span: Span, start: int, end: int) -> bool:
    return span.start < end and start < span.end


def _score(outcomes: Sequence[SpanOutcome]) -> dict:
    caught = people = kept = words = other = 0
    for o in outcomes:
        for start, end, label, _ in o.item.targets:
            hit = any(_touches(s, start, end) for s in o.spans)
            if label == "person":
                people += 1
                caught += hit
            else:
                words += 1
                kept += not hit
        other += sum(not any(_touches(s, a, b) for a, b, _, _ in o.item.targets) for s in o.spans)
    ms = [o.seconds * 1000 for o in outcomes] or [0.0]
    return {
        "people": [caught, people],
        "words": [kept, words],
        "other": other,
        "filtered": sum(o.filtered for o in outcomes),
        "not_in_text": sum(len(o.not_in_text) for o in outcomes),
        "errors": sum(o.error is not None for o in outcomes),
        "records": len(outcomes),
        "ms_mean": statistics.fmean(ms),
        "ms_median": statistics.median(ms),
        "ms_max": max(ms),
    }


def summarise_spans(outcomes: Sequence[SpanOutcome]) -> dict:
    """Scores per group (in ``GROUPS`` order), per half, and over ``all``. ``people`` (caught) and
    ``words`` (kept) are ``[right, total]`` over labelled occurrences; ``other`` counts kept spans
    that touch no labelled stretch; time is per record."""
    out: dict = {}
    for g in GROUPS:
        sel = [o for o in outcomes if o.item.group == g]
        if sel:
            out[g] = _score(sel)
    for split in SPLITS:
        sel = [o for o in outcomes if o.item.split == split]
        if sel:
            out[split] = _score(sel)
    out["all"] = _score(outcomes)
    return out


def parse_finder(spec: str, allow: Iterable[str] = ()) -> tuple[str, SpanModel]:
    """``(name, finder)`` from a ``--finder`` spec; ``ValueError`` on a bad or refused spec."""
    kind, _, arg = spec.partition(":")
    if spec == "stub":
        return spec, StubModel()
    if kind == "spacy" and arg:
        return spec, SpacyModel(arg)
    if kind == "llm":
        label, eq, url = arg.partition("=")
        if not (label and eq and url):
            raise ValueError(f"finder {spec!r}: give llm:<label>=<url>")
        try:
            return f"llm:{label}", LlamaSpanModel(url, allow, model=label, timeout=60, retries=0, check=False)
        except EndpointRefused as e:
            raise ValueError(f"finder {spec!r}: {e}") from e
    raise ValueError(f"finder {spec!r}: give stub, spacy:<pipeline> or llm:<label>=<url>")


def _pair(p: list[int]) -> str:
    return f"{p[0]}/{p[1]}" if p[1] else "-"


def format_span_report(name: str, summary: dict) -> str:
    lines = [f"== {name}", f"{'group':<14} {'records':>7} {'people':>8} {'words':>7} {'other':>6} "
             f"{'filtered':>8} {'not in text':>11} {'errors':>6} {'ms/record':>9} {'max ms':>8}"]
    for g, s in summary.items():
        lines.append(f"{g:<14} {s['records']:>7} {_pair(s['people']):>8} {_pair(s['words']):>7} {s['other']:>6} "
                     f"{s['filtered']:>8} {s['not_in_text']:>11} {s['errors']:>6} "
                     f"{s['ms_median']:>9.1f} {s['ms_max']:>8.1f}")
    return "\n".join(lines)


def outcome_json(o: SpanOutcome) -> dict:
    return {"group": o.item.group, "split": o.item.split, "text": o.item.text,
            "people": list(o.item.people), "words": list(o.item.words),
            "spans": [s.text for s in o.spans], "filtered": o.filtered,
            "not_in_text": list(o.not_in_text), "error": o.error, "ms": o.seconds * 1000}


def misses(o: SpanOutcome) -> list[str]:
    """One line per person missed, word touched, other span, name not in the text, or error."""
    if o.error:
        return [f"error {o.error}"]
    out = []
    for start, end, label, name in o.item.targets:
        hit = any(_touches(s, start, end) for s in o.spans)
        if label == "person" and not hit:
            out.append(f"missed person {name!r}")
        if label == "word" and hit:
            out.append(f"touched word {name!r}")
    out += [f"other span {s.text!r}" for s in o.spans
            if not any(_touches(s, a, b) for a, b, _, _ in o.item.targets)]
    out += [f"not in text {n!r}" for n in o.not_in_text]
    return out
