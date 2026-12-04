"""Probe: how well each hint referee tells a person from a word (dev-plan step 19, design doc L5).

The probe set is a tracked, labelled, synthetic YAML file (``tests/fixtures/hint_probe.example.yaml``).
Each entry is one Pass 1 hint in one sentence, its candidate person, the label ``person``,
``word`` or ``ambiguous``, and its half, ``tune`` or ``held-out`` (step 25). Ambiguous entries are
run but not scored. Each half is scored on its own: a prompt change is tried on ``tune`` and
judged on ``held-out``, which is never read while tuning.

Run it::

    python -m anonymizer.probe --referee tags:en_core_web_sm --referee llm:qwen3-8b=http://127.0.0.1:8080

Referees: ``fixed:person``, ``fixed:word``, ``tags:<spaCy pipeline>``, ``llm:<label>=<url>``. An LLM
url must pass ``check_endpoint``; ``--allow`` adds a host, e.g. ``host.docker.internal`` when the
probe runs in the container and ``llama-server`` on the host. The probe set is synthetic, so the
report may print its sentences.

With ``--finder`` (step 22) it probes span finders instead, over ``span_probe.example.yaml``::

    python -m anonymizer.probe --finder spacy:en_core_web_trf --finder llm:qwen3-8b=http://127.0.0.1:8080

Finders: ``stub``, ``spacy:<pipeline>``, ``llm:<label>=<url>`` (see ``span_probe``).
"""
from __future__ import annotations

import argparse
import json
import os
import statistics
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Optional, Sequence

from utils.llama import EndpointRefused

from . import span_probe
from ._yamlfile import DataFileError, YamlFile
from .referee import FixedReferee, HintReferee, LlamaReferee, TagReferee
from .types import Span

DEFAULT_SET = Path(__file__).resolve().parents[1] / "tests" / "fixtures" / "hint_probe.example.yaml"

LABELS: frozenset[str] = frozenset({"person", "word", "ambiguous"})
SPLITS: tuple[str, ...] = span_probe.SPLITS   # tune, held-out: the same halves as the span probe
_REQUIRED = ("group", "split", "sentence", "word", "candidate", "label")


class ProbeSetError(DataFileError):
    """The probe set is invalid. The message starts with ``<path>:<line>:``."""


@dataclass(frozen=True)
class ProbeItem:
    group: str          # the walkthrough case it probes
    split: str          # tune or held-out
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
        if entry["split"] not in SPLITS:
            raise f.error(node, f"split {entry['split']!r} is not one of {list(SPLITS)}")
        occurrence = entry.get("occurrence", 1)
        if type(occurrence) is not int or occurrence < 1:
            raise f.error(node, "occurrence must be a whole number from 1")
        start = _find(entry["sentence"], entry["word"], occurrence)
        if start < 0:
            raise f.error(node, f"{entry['word']!r} (occurrence {occurrence}) is not in {entry['sentence']!r}")
        hint = Span(start, start + len(entry["word"]), entry["word"], "name", "common-word")
        items.append(ProbeItem(entry["group"], entry["split"], entry["sentence"], entry["word"], entry["candidate"],
                               entry["label"], occurrence, hint))
    return items


@dataclass(frozen=True)
class Outcome:
    item: ProbeItem
    verdict: Optional[str]   # person, word, or None when the call failed
    seconds: float
    error: Optional[str]     # the exception's type name when the call failed


def run_probe(referee: HintReferee, items: Iterable[ProbeItem]) -> list[Outcome]:
    """Ask ``referee`` about every item, timing each call. A failing call is kept as an error."""
    out: list[Outcome] = []
    for i in items:
        t0 = time.perf_counter()
        try:
            verdict, error = referee.judge(i.sentence, i.hint, i.candidate), None
        except Exception as e:
            verdict, error = None, type(e).__name__
        out.append(Outcome(i, verdict, time.perf_counter() - t0, error))
    return out


def _score(outcomes: Sequence[Outcome]) -> dict:
    ms = [o.seconds * 1000 for o in outcomes] or [0.0]
    ambiguous: dict[str, int] = {}
    for o in outcomes:
        if o.item.label == "ambiguous" and o.verdict:
            ambiguous[o.verdict] = ambiguous.get(o.verdict, 0) + 1
    return {
        "people": [sum(o.item.label == "person" and o.verdict == "person" for o in outcomes),
                   sum(o.item.label == "person" for o in outcomes)],
        "words": [sum(o.item.label == "word" and o.verdict == "word" for o in outcomes),
                  sum(o.item.label == "word" for o in outcomes)],
        "ambiguous": ambiguous,
        "errors": sum(o.error is not None for o in outcomes),
        "calls": len(outcomes),
        "ms_mean": statistics.fmean(ms),
        "ms_median": statistics.median(ms),
        "ms_max": max(ms),
    }


def summarise(outcomes: Sequence[Outcome]) -> dict:
    """Scores per group, in first-seen order, per half (``tune``, ``held-out``) and over ``all``:
    ``people`` and ``words`` are ``[right, total]``; ``ambiguous`` counts the verdicts on unscored
    items; time is per call."""
    groups: dict[str, list[Outcome]] = {}
    for o in outcomes:
        groups.setdefault(o.item.group, []).append(o)
    halves = {h: [o for o in outcomes if o.item.split == h] for h in SPLITS}
    return {**{g: _score(os_) for g, os_ in groups.items()},
            **{h: _score(os_) for h, os_ in halves.items() if os_}, "all": _score(outcomes)}


def parse_referee(spec: str, allow: Iterable[str] = ()) -> tuple[str, HintReferee]:
    """``(name, referee)`` from a ``--referee`` spec; ``ValueError`` on a bad or refused spec."""
    kind, _, arg = spec.partition(":")
    if kind == "fixed" and arg:
        return spec, FixedReferee(arg)
    if kind == "tags" and arg:
        return spec, TagReferee(arg)
    if kind == "llm":
        label, eq, url = arg.partition("=")
        if not (label and eq and url):
            raise ValueError(f"referee {spec!r}: give llm:<label>=<url>")
        try:
            return f"llm:{label}", LlamaReferee(url, allow, model=label, check=False)
        except EndpointRefused as e:
            raise ValueError(f"referee {spec!r}: {e}") from e
    raise ValueError(f"referee {spec!r}: give fixed:person, fixed:word, tags:<pipeline> or llm:<label>=<url>")


def _pair(p: list[int]) -> str:
    return f"{p[0]}/{p[1]}" if p[1] else "-"


def format_report(name: str, summary: dict) -> str:
    lines = [f"== {name}", f"{'group':<18} {'people caught':>13} {'words kept':>11} {'ambiguous':>18} "
             f"{'errors':>6} {'ms/call':>9} {'max ms':>8}"]
    for g, s in summary.items():
        amb = ", ".join(f"{k} {v}" for k, v in sorted(s["ambiguous"].items())) or "-"
        lines.append(f"{g:<18} {_pair(s['people']):>13} {_pair(s['words']):>11} {amb:>18} "
                     f"{s['errors']:>6} {s['ms_median']:>9.1f} {s['ms_max']:>8.1f}")
    return "\n".join(lines)


def main(argv: Optional[Sequence[str]] = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m anonymizer.probe", description=__doc__.splitlines()[0])
    ap.add_argument("--set", type=Path, help="the labelled probe set (YAML); by default the tracked "
                    "hint set, or the span set with --finder")
    mode = ap.add_mutually_exclusive_group(required=True)
    mode.add_argument("--referee", action="append",
                      help="fixed:person, fixed:word, tags:<spaCy pipeline> or llm:<label>=<url>; repeatable")
    mode.add_argument("--finder", action="append",
                      help="span finder (step 22): stub, spacy:<pipeline> or llm:<label>=<url>; repeatable")
    ap.add_argument("--allow", action="append", default=[], help="extra host or network for an llm url")
    ap.add_argument("--json", type=Path, help="also write every verdict and the summaries here")
    ap.add_argument("--misses", action="store_true", help="print each wrong or failed verdict")
    args = ap.parse_args(argv)
    if args.finder:
        return _main_finder(ap, args)
    items = load_probe_set(args.set or DEFAULT_SET)
    report: dict = {}
    for spec in args.referee:
        try:
            name, referee = parse_referee(spec, args.allow)
        except ValueError as e:
            ap.error(str(e))
        outcomes = run_probe(referee, items)
        summary = summarise(outcomes)
        print(format_report(name, summary))
        if args.misses:
            for o in outcomes:
                if o.error or (o.item.label != "ambiguous" and o.verdict != o.item.label):
                    print(f"   miss [{o.item.group}, {o.item.split}] {o.item.label} -> {o.verdict or o.error}: "
                          f"{o.item.sentence!r} ({o.item.word}, occurrence {o.item.occurrence})")
        print()
        report[name] = {"summary": summary, "items": [
            {"group": o.item.group, "split": o.item.split, "sentence": o.item.sentence, "word": o.item.word,
             "occurrence": o.item.occurrence, "label": o.item.label, "verdict": o.verdict,
             "error": o.error, "ms": o.seconds * 1000} for o in outcomes]}
    if args.json:
        args.json.write_text(json.dumps(report, indent=1) + "\n", encoding="utf-8")
    return 0


def _main_finder(ap: argparse.ArgumentParser, args: argparse.Namespace) -> int:
    """``--finder``: each span finder over the span probe set (step 22)."""
    items = span_probe.load_span_set(args.set or span_probe.DEFAULT_SPAN_SET)
    report: dict = {}
    for spec in args.finder:
        try:
            name, finder = span_probe.parse_finder(spec, args.allow)
        except ValueError as e:
            ap.error(str(e))
        outcomes = span_probe.run_span_probe(finder, items)
        summary = span_probe.summarise_spans(outcomes)
        print(span_probe.format_span_report(name, summary))
        if args.misses:
            for o in outcomes:
                for line in span_probe.misses(o):
                    print(f"   [{o.item.group}, {o.item.split}] {line}: {o.item.text!r}")
        print()
        report[name] = {"summary": summary, "items": [span_probe.outcome_json(o) for o in outcomes]}
    if args.json:
        args.json.write_text(json.dumps(report, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    return 0

if __name__ == "__main__":
    sys.exit(main())
