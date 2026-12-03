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
import os
import re
import subprocess
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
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
           "collect_tests", "hint_inputs", "matches_expected", "run_text", "span_inputs", "suite_inputs",
           "toy_inputs"]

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
    expected: tuple[str, ...] = ()             # the right output of each text, when the input pins one
                                               # (``{{a|b}}`` accepts either; ``matches_expected``)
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


# --- expected outputs -------------------------------------------------------------------------

_EITHER = re.compile(r"\{\{(.*?)\}\}", re.S)


def matches_expected(output: str, expected: str) -> bool:
    """``output`` is ``expected``, where each ``{{a|b|...}}`` in ``expected`` accepts any one of its
    options at that place, and everything else is literal."""
    parts = _EITHER.split(expected)
    pattern = "".join(re.escape(p) if i % 2 == 0 else "(?:" + "|".join(map(re.escape, p.split("|"))) + ")"
                      for i, p in enumerate(parts))
    return re.fullmatch(pattern, output, re.S) is not None


def _literal(text: str) -> Optional[str]:
    """``text`` as an expected output; ``None`` if it holds ``{{``, which would read as options."""
    return None if "{{" in text else text


# --- the input sets ---------------------------------------------------------------------------

SL = ("Shift leader",)


def hint_inputs(path: Optional[os.PathLike | str] = None) -> list[BenchText]:
    """The hint probe set (``tests/fixtures/hint_probe.example.yaml``) as inputs: each sentence with
    its candidate alone on shift as Shift leader and the tracked word lists, so Pass 1 makes the
    entry's hint. A hint that is not a form of the candidate's names (``HB``) is their nickname.
    The hint is the one target, labelled ``person`` or ``word``; ambiguous entries have none."""
    from anonymizer import probe
    out = []
    for n, i in enumerate(probe.load_probe_set(path or probe.DEFAULT_SET), 1):
        given, family = i.candidate.split(" ", 1)
        nick = () if i.word.lower() in (given.lower(), family.lower()) else (i.word,)
        person = Person(id=1, familyname=family, givenname=given, nicknames=nick)
        targets = () if i.label == "ambiguous" else (Target(i.hint.start, i.hint.end, i.label, i.word),)
        out.append(BenchText("hint", str(n), i.sentence, people=(person,), roles={1: SL}, targets=targets,
                             group=i.group, note=i.split))
    return out


def span_inputs(path: Optional[os.PathLike | str] = None) -> list[BenchText]:
    """The span probe set (``tests/fixtures/span_probe.example.yaml``) as inputs: nobody on shift
    (its people are the ones Pass 1 cannot know), the tracked word lists; every labelled person and
    word occurrence is a target."""
    from anonymizer import span_probe
    out = []
    for n, i in enumerate(span_probe.load_span_set(path or span_probe.DEFAULT_SPAN_SET), 1):
        targets = tuple(Target(a, b, label, name) for a, b, label, name in i.targets)
        out.append(BenchText("span", str(n), i.text, targets=targets, group=i.group, note=i.split))
    return out


def toy_inputs(toy_set: os.PathLike | str, people: os.PathLike | str,
               overlay: Optional[os.PathLike | str] = None) -> list[BenchText]:
    """Every record of a toy set (``orchestra synth --people``), against its shift list, with the
    generator's marks per string (``toy``)."""
    from anonymizer import toy
    out_dir = Path(toy_set)
    directory, shifts = toy.load_context(out_dir, people, overlay)
    marks = toy._marks(out_dir / toy.MARKS_FILE)
    out = []
    for r in toy.load_records(out_dir / toy.RECORDS_FILE):
        mine = {path: tuple(names) for (src, nid, path), names in marks.items() if (src, nid) == (r.source, r.native_id)}
        out.append(BenchText("toy", f"{r.source}/{r.native_id}", r.text, record=r, directory=directory,
                             shifts=shifts, marks=mine, group=r.source))
    return out


def collect_tests(out: os.PathLike | str, tests: Optional[os.PathLike | str] = None) -> int:
    """Run the test suite with ``bench_capture`` in a fresh process, writing every text it runs
    through Pass 1 to ``out``. Returns pytest's exit code."""
    tests = Path(tests) if tests else Path(__file__).resolve().parents[1] / "tests"
    cmd = [sys.executable, "-m", "pytest", str(tests), "-q", "-p", "no:cacheprovider",
           "-p", "anonymizer.bench_capture", f"--bench-capture={out}"]
    return subprocess.run(cmd, check=False).returncode


def _person_from(d: dict) -> Person:
    return Person(**{k: tuple(v) if isinstance(v, list) else v for k, v in d.items()})


def suite_inputs(path: os.PathLike | str) -> list[BenchText]:
    """The texts the test suite runs through Pass 1 (``collect_tests``), each once, in its test's
    context. A text whose test built its variants by hand is left out (no people to rebuild them
    from). ``expected`` is the output the test's own run gave, when every test running that text
    in that context agrees on one; ``group`` is how the test ran it (``facade``, ``pass1``,
    ``match``) and, for ``facade``, with which finder and referee."""
    seen: dict[tuple, dict] = {}
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        c = json.loads(line)
        if c.get("people") is None or not c.get("text"):
            continue
        roles = c["roles"] or {}
        key = (c["text"], json.dumps(c["people"], sort_keys=True), json.dumps(roles, sort_keys=True),
               json.dumps(c["words"]))
        group = c["kind"] if c["kind"] != "facade" else f"facade {c['setup']}"
        if key not in seen:
            seen[key] = {**c, "roles": roles, "group": group, "expect": {c["expected"]} - {None}, "tests": [c["test"]]}
        else:
            s = seen[key]
            s["expect"] |= {c["expected"]} - {None}
            s["tests"].append(c["test"])
            if s["kind"] == "match" and c["kind"] != "match":
                s["kind"], s["group"] = c["kind"], group
    out = []
    for n, c in enumerate(seen.values(), 1):
        expected = _literal(next(iter(c["expect"]))) if len(c["expect"]) == 1 else None
        words = None if c["words"] == "default" else frozenset(c["words"])
        out.append(BenchText("tests", f"t{n}", c["text"], people=tuple(_person_from(p) for p in c["people"]),
                             roles={int(k): tuple(v) for k, v in c["roles"].items()}, words=words,
                             expected=(expected,) if expected is not None else (), group=c["group"],
                             note=c["tests"][0]))
    return out
