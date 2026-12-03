"""Measure every setup from scratch (dev-plan step 27, Q67).

Every input is run end to end, Pass 1 then Pass 2, through Pass 1 alone (``pass1``: no finder,
every hint left) and through each named setup (``trf``, ``qwen``, ``combined``,
``combined-tags``; ``anonymizer.setups``). An input is either

- a **text** (with any further texts read in the same context, ``more``), its people on shift,
  their roles and the word list, run as the facade runs one string (``Pass1Anonymizer._rewrite``);
- or a whole **record** against a people directory and a shift list (``Pass1Anonymizer.trace``):
  its text and every string of its fields.

For each input and setup the harness keeps the output, the stretches of the raw text either pass
replaced, the time, the hints Pass 1 made and the calls to the hint referee. A Pass 2 failure holds
the input back, as it holds a record back (Q16). Synthetic inputs only: the people, texts and
records come from the tracked fixtures and the test suite.
"""
from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from typing import Iterable, Mapping, Optional

from adapters.base import RawRecord

from anonymizer.anonymizer import DEFAULT_PASS2_DEADLINE, Pass1Anonymizer, _Counts
from anonymizer.audit import TEXT_PATH, TracedString
from anonymizer.model import Pass2Unavailable, StubModel
from anonymizer.people import Person, PeopleDirectory
from anonymizer.referee import FixedReferee, HintReferee, Verdict
from anonymizer.setups import SETUPS, Setup, load_setup
from anonymizer.shiftlist import ShiftList
from anonymizer.types import Span

__all__ = ["BENCH_SETUPS", "PASS1", "BenchText", "CountingReferee", "Target", "TextResult", "bench_setup",
           "run_text"]

PASS1 = "pass1"
BENCH_SETUPS: tuple[str, ...] = (PASS1,) + SETUPS


def bench_setup(name: str, **kw) -> Setup:
    """``pass1`` (Pass 1 alone: ``StubModel`` and the fixed ``word`` policy), or the named setup
    ``name`` loaded by ``setups.load_setup`` with ``kw``."""
    if name == PASS1:
        return Setup(PASS1, StubModel(), FixedReferee("word"))
    if name not in SETUPS:
        raise ValueError(f"unknown setup {name!r}: choose one of {', '.join(BENCH_SETUPS)}")
    return load_setup(name, **kw)


class CountingReferee:
    """``referee``, counting the hints it is asked about."""

    def __init__(self, referee: HintReferee):
        self.referee = referee
        self.calls = 0

    def judge(self, text: str, hint: Span, candidate: str) -> Verdict:
        self.calls += 1
        return self.referee.judge(text, hint, candidate)


@dataclass(frozen=True)
class Target:
    """A labelled stretch of an input's raw text: a ``person`` to remove or a ``word`` to keep."""

    start: int
    end: int
    label: str          # person or word
    name: str           # the stretch as written
    path: str = TEXT_PATH


@dataclass(frozen=True)
class BenchText:
    """One input of one input set."""

    set: str                                   # the input set: tests, slides, hint, span, toy
    id: str                                    # its id within the set
    text: str                                  # the text (a record's text, for a record)
    people: tuple[Person, ...] = ()            # on shift, for a text
    roles: Mapping[int, tuple[str, ...]] = field(default_factory=dict)
    words: Optional[frozenset[str]] = None     # None: the tracked word lists
    more: tuple[str, ...] = ()                 # further texts in the same context
    expected: tuple[str, ...] = ()             # the accepted outputs, when the input pins one
    targets: tuple[Target, ...] = ()           # labelled stretches of the raw text
    record: Optional[RawRecord] = None         # a whole record instead of a text
    directory: Optional[PeopleDirectory] = None
    shifts: Optional[ShiftList] = None
    marks: Mapping[str, tuple[str, ...]] = field(default_factory=dict)   # toy: path -> marked names
    group: str = ""                            # a sub-group of the set, for the scores
    note: str = ""                             # where the input comes from


@dataclass(frozen=True)
class TextResult:
    item: BenchText
    setup: str
    outputs: tuple[str, ...]                   # each text's output (a record: text, then fields as JSON)
    strings: tuple[TracedString, ...]          # each string, raw and anonymized, with its replaced stretches
    seconds: float
    hints: int                                 # hints Pass 1 made
    referee_calls: int                         # hints sent to the referee
    error: Optional[str] = None                # the exception's type name when the input was held back

    @property
    def held_back(self) -> bool:
        return self.error is not None


class _Directory:
    """The people of one text, looked up by id (the anonymizer asks only ``get``)."""

    def __init__(self, people: Iterable[Person]):
        self.people = {p.id: p for p in people}

    def get(self, i: int) -> Person:
        return self.people[i]


def _paths(n: int) -> list[str]:
    return [TEXT_PATH] + [f"/more/{i}" for i in range(n)]


def run_text(item: BenchText, setup: Setup, deadline: Optional[float] = DEFAULT_PASS2_DEADLINE) -> TextResult:
    """``item`` through Pass 1 and ``setup``'s Pass 2, timed."""
    referee = CountingReferee(setup.referee)
    t0 = time.perf_counter()
    try:
        if item.record is not None:
            a = Pass1Anonymizer(item.directory, item.shifts, setup.model, referee, pass2_deadline=deadline)
            t = a.trace(item.record)
            fields = t.anonymized.record.fields
            outputs = (t.anonymized.record.text,) + ((json.dumps(fields, ensure_ascii=False),) if fields else ())
            strings, hints = t.strings, t.hints
        else:
            a = Pass1Anonymizer(_Directory(item.people), None, setup.model, referee, words=item.words,
                                pass2_deadline=deadline)
            vs = a._variants(p.id for p in item.people)
            counts = _Counts()
            strings = []
            for path, text in zip(_paths(len(item.more)), (item.text, *item.more)):
                final, stretches = a._rewrite(text, vs, item.roles, counts)
                strings.append(TracedString(path, text, final, stretches))
            strings, hints = tuple(strings), counts.hints
            outputs = tuple(s.anonymized for s in strings)
    except Pass2Unavailable as e:
        return TextResult(item, setup.name, (), (), time.perf_counter() - t0, 0, referee.calls, type(e).__name__)
    return TextResult(item, setup.name, outputs, strings, time.perf_counter() - t0, hints, referee.calls)
