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
import statistics
import subprocess
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable, Mapping, Optional

from adapters.base import RawRecord

from anonymizer.anonymizer import DEFAULT_PASS2_DEADLINE, Pass1Anonymizer, _Counts
from anonymizer.audit import TEXT_PATH, TracedString, _covered, _occurrences
from anonymizer.model import Pass2Unavailable, StubModel
from anonymizer.people import Person, PeopleDirectory
from anonymizer.referee import FixedReferee, HintReferee, Verdict
from anonymizer.setups import SETUPS, Setup, load_setup
from anonymizer.shiftlist import ShiftList
from anonymizer.toy import _wrong
from anonymizer.types import Span

__all__ = ["BENCH_SETUPS", "PASS1", "BenchText", "CountingReferee", "Target", "TextResult", "bench_setup",
           "collect_tests", "format_set", "hint_inputs", "load_setups", "main", "matches_expected", "misses",
           "run_text", "score", "span_inputs", "suite_inputs", "summarise", "toy_inputs"]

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
    label: str          # person, word, or role: a name put back for a role token (``_put_back``),
                        # which Pass 1 replaces; never scored, never an extra replacement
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
    error: Optional[str] = None                # why the input was held back (``_why``)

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


def _why(e: BaseException) -> str:
    """``Pass2Unavailable``'s message (which never holds the text) and the type of each cause below it."""
    chain, x = [f"{type(e).__name__}: {e}"], e.__cause__
    while x is not None:
        chain.append(type(x).__name__)
        x = x.__cause__
    return " <- ".join(chain)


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
        return TextResult(item, setup.name, (), (), time.perf_counter() - t0, 0, referee.calls, _why(e))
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

# Invented people who stand behind the role tokens of the probe sentences, so Pass 1 writes them.
_BEHIND: dict[str, tuple[Person, Optional[tuple[str, ...]]]] = {
    "[Shift leader]": (Person(id=101, familyname="Zabrowsky", givenname="Quillon"), SL),
    "[DQM shifter]": (Person(id=102, familyname="Ferncastle", givenname="Ysolde"), ("DQM shifter",)),
    "[Technical shifter]": (Person(id=103, familyname="Brackwater", givenname="Ottoline"), ("Technical shifter",)),
    "[person]": (Person(id=104, familyname="Hollowbrook", givenname="Tamsin"), None),   # on shift, no role
}
_EMAIL = "[email]"
_TOKEN = re.compile("|".join(map(re.escape, [*_BEHIND, _EMAIL])))


def _put_back(text: str, targets: Iterable[Target]) -> tuple[str, tuple[Target, ...], tuple[Person, ...], dict]:
    """``text`` (Pass 1's output) with a name put back for each role token, of an invented person
    on shift with that role, and an address for each ``[email]``; the targets moved with it.
    Pass 1 then writes the tokens again, and Pass 2's clipping protects them (Q38)."""
    out, shifts, people, roles, at = [], [], {}, {}, 0
    for m in _TOKEN.finditer(text):
        token = m.group()
        if token == _EMAIL:
            name = "ops.desk@example.org"
        else:
            person, role = _BEHIND[token]
            name = f"{person.givenname} {person.familyname}"
            people[person.id] = person
            if role:
                roles[person.id] = role
        out += [text[at:m.start()], name]
        shifts.append((m.end(), len(name) - len(token)))
        at = m.end()
    out.append(text[at:])

    def move(i: int) -> int:
        return i + sum(d for end, d in shifts if end <= i)

    moved = [Target(move(t.start), move(t.end), t.label, t.name, t.path) for t in targets]
    starts = [m.start() + sum(d for end, d in shifts if end <= m.start()) for m in _TOKEN.finditer(text)]
    names = [n for n in out[1::2]]
    moved += [Target(a, a + len(n), "role", n) for a, n in zip(starts, names)]
    moved.sort(key=lambda t: (t.start, t.end))
    return "".join(out), tuple(moved), tuple(people.values()), roles


def hint_inputs(path: Optional[os.PathLike | str] = None) -> list[BenchText]:
    """The hint probe set (``tests/fixtures/hint_probe.example.yaml``) as inputs: each sentence with
    its candidate on shift as Shift leader and the tracked word lists, so Pass 1 makes the entry's
    hint, and a name put back for each role token (``_put_back``). A hint that is not a form of the candidate's names (``HB``) is their nickname.
    The hint is the one target, labelled ``person`` or ``word``; ambiguous entries have none."""
    from anonymizer import probe
    out = []
    for n, i in enumerate(probe.load_probe_set(path or probe.DEFAULT_SET), 1):
        given, family = i.candidate.split(" ", 1)
        nick = () if i.word.lower() in (given.lower(), family.lower()) else (i.word,)
        person = Person(id=1, familyname=family, givenname=given, nicknames=nick)
        targets = () if i.label == "ambiguous" else (Target(i.hint.start, i.hint.end, i.label, i.word),)
        text, targets, others, roles = _put_back(i.sentence, targets)
        out.append(BenchText("hint", str(n), text, people=(person, *others), roles={1: SL, **roles},
                             targets=targets, group=i.group, note=i.split))
    return out


def span_inputs(path: Optional[os.PathLike | str] = None) -> list[BenchText]:
    """The span probe set (``tests/fixtures/span_probe.example.yaml``) as inputs: on shift only the
    people put back for its role tokens (``_put_back``); its own people are the ones Pass 1 cannot
    know. The tracked word lists; every labelled person and word occurrence is a target."""
    from anonymizer import span_probe
    out = []
    for n, i in enumerate(span_probe.load_span_set(path or span_probe.DEFAULT_SPAN_SET), 1):
        text, targets, people, roles = _put_back(i.text, (Target(a, b, label, name) for a, b, label, name in i.targets))
        out.append(BenchText("span", str(n), text, people=people, roles=roles, targets=targets, group=i.group,
                             note=i.split))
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
    through Pass 1 to ``out``. Returns pytest's exit code. ``test_bench.py`` is left out: it runs
    the slides and the probe sets, which are input sets of their own."""
    tests = Path(tests) if tests else Path(__file__).resolve().parents[1] / "tests"
    cmd = [sys.executable, "-m", "pytest", str(tests), "-q", "-p", "no:cacheprovider",
           "--ignore", str(tests / "test_bench.py"), "-p", "anonymizer.bench_capture", f"--bench-capture={out}"]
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


# --- scores -------------------------------------------------------------------------------------

def _touches(stretches, a: int, b: int) -> bool:
    return any(s < b and a < e for s, e in stretches)


def _row(r: TextResult, acc: dict) -> Optional[bool]:
    """Add ``r`` to the tallies in ``acc``; whether its row is right, ``None`` if it is not scored."""
    item = r.item
    scored = bool(item.expected or any(t.label != "role" for t in item.targets) or item.marks)
    if r.held_back:
        return False if scored else None
    by_path = {s.path: s for s in r.strings}
    right = True
    for t in item.targets:
        s = by_path[t.path]
        if t.label == "role":
            continue
        if t.label == "person":
            acc["people"][1] += 1
            hit = _covered(s.raw, t.start, t.end, s.replaced)
            acc["people"][0] += hit
        else:
            acc["words"][1] += 1
            hit = not _touches(s.replaced, t.start, t.end)
            acc["words"][0] += hit
        right &= hit
    for path in {t.path for t in item.targets}:
        extra = sum(not any(t.path == path and a < t.end and t.start < b for t in item.targets)
                    for a, b in by_path[path].replaced)
        acc["extra"] += extra
        right &= not extra
    if item.expected:
        right &= len(r.outputs) == len(item.expected) and all(map(matches_expected, r.outputs, item.expected))
    if item.marks:
        acc["toy"] = True
        for s in r.strings:
            names = item.marks.get(s.path, ())
            for name in dict.fromkeys(names):
                for a, b in _occurrences(s.raw, name):
                    acc["marked"] += 1
                    ok = _covered(s.raw, a, b, s.replaced)
                    acc["covered"] += ok
                    right &= ok
            listed = set(_wrong(s.raw, s.replaced, names))
            acc["replacements"] += len(s.replaced)
            wrong = sum(s.raw[a:b] in listed for a, b in s.replaced)
            acc["wrong"] += wrong
            right &= not wrong
    return right if scored else None


def score(results: Iterable[TextResult]) -> dict:
    """The scores of one setup over ``results``: ``people`` caught and ``words`` kept (``[right,
    total]`` over the labelled targets), ``extra`` replacements touching no target, ``rows``
    right (``[right, scored]``: every expected output matched, every target right and no extra
    replacement, every mark covered and nothing wrongly replaced), held-back inputs (never right;
    their targets are not counted), hints and referee calls, and time per input. With marks (the
    toy set), audit recall and over-redaction as ``audit.score`` defines them."""
    results = list(results)
    acc = {"people": [0, 0], "words": [0, 0], "extra": 0, "marked": 0, "covered": 0, "replacements": 0,
           "wrong": 0, "toy": False}
    rows = [0, 0]
    for r in results:
        right = _row(r, acc)
        if right is not None:
            rows[1] += 1
            rows[0] += right
    n = len(results)
    ms = [r.seconds * 1000 for r in results] or [0.0]
    out = {"texts": n, "held_back": sum(r.held_back for r in results), "people": acc["people"],
           "words": acc["words"], "extra": acc["extra"], "rows": rows,
           "hints": sum(r.hints for r in results), "referee_calls": sum(r.referee_calls for r in results),
           "hints_per_text": sum(r.hints for r in results) / n if n else 0.0,
           "calls_per_text": sum(r.referee_calls for r in results) / n if n else 0.0,
           "ms_mean": statistics.fmean(ms), "ms_median": statistics.median(ms), "ms_max": max(ms)}
    if acc["toy"]:
        out.update({k: acc[k] for k in ("marked", "covered", "replacements", "wrong")})
        out["recall"] = acc["covered"] / acc["marked"] if acc["marked"] else None
        out["over_redaction"] = acc["wrong"] / acc["replacements"] if acc["replacements"] else None
    return out


SPLITS = ("tune", "held-out")


def summarise(results: Iterable[TextResult]) -> dict:
    """``score`` per group (first-seen order), per probe half (``tune``, ``held-out``) and over ``all``."""
    results = list(results)
    groups: dict[str, list[TextResult]] = {}
    for r in results:
        if r.item.group:
            groups.setdefault(r.item.group, []).append(r)
    out = {g: score(rs) for g, rs in groups.items()}
    for h in SPLITS:
        sel = [r for r in results if r.item.note == h]
        if sel:
            out[h] = score(sel)
    out["all"] = score(results)
    return out


def _pair(p) -> str:
    return f"{p[0]}/{p[1]}" if p[1] else "-"


def _ratio(x: Optional[float]) -> str:
    return "-" if x is None else f"{x:.3f}"


def format_set(name: str, by_setup: Mapping[str, dict], part: str = "all") -> str:
    """One row per setup: the scores of ``part`` (``all``, a group or a half) of input set ``name``."""
    toy = any("recall" in s[part] for s in by_setup.values() if part in s)
    head = (f"{'setup':<14} {'texts':>5} {'held':>4} {'people':>9} {'words':>9} {'extra':>5} {'rows':>9} "
            f"{'hints/t':>7} {'calls/t':>7} {'ms med':>8} {'ms mean':>8}" + (f" {'recall':>7} {'over-red':>8}" if toy else ""))
    lines = [f"== {name}" + ("" if part == "all" else f" · {part}"), head]
    for setup, summary in by_setup.items():
        if part not in summary:
            continue
        s = summary[part]
        line = (f"{setup:<14} {s['texts']:>5} {s['held_back']:>4} {_pair(s['people']):>9} {_pair(s['words']):>9} "
                f"{s['extra']:>5} {_pair(s['rows']):>9} {s['hints_per_text']:>7.2f} {s['calls_per_text']:>7.2f} "
                f"{s['ms_median']:>8.1f} {s['ms_mean']:>8.1f}")
        if toy:
            line += f" {_ratio(s.get('recall')):>7} {_ratio(s.get('over_redaction')):>8}"
        lines.append(line)
    return "\n".join(lines)


def misses(r: TextResult) -> list[str]:
    """One line per thing ``r`` got wrong: held back, an output not as expected, a person missed, a
    word or other stretch replaced, a mark missed or a wrong replacement."""
    if r.held_back:
        return [f"held back ({r.error})"]
    acc = {"people": [0, 0], "words": [0, 0], "extra": 0, "marked": 0, "covered": 0, "replacements": 0,
           "wrong": 0, "toy": False}
    if _row(r, acc) is not False:
        return []
    out = []
    if r.item.expected:
        for o, e in zip(r.outputs, r.item.expected):
            if not matches_expected(o, e):
                out.append(f"got {o!r}, expected {e!r}")
    by_path = {s.path: s for s in r.strings}
    for t in r.item.targets:
        s = by_path[t.path]
        if t.label == "person" and not _covered(s.raw, t.start, t.end, s.replaced):
            out.append(f"missed person {t.name!r}")
        if t.label == "word" and _touches(s.replaced, t.start, t.end):
            out.append(f"replaced word {t.name!r}")
    for path in {t.path for t in r.item.targets}:
        s = by_path[path]
        out += [f"replaced {s.raw[a:b]!r}" for a, b in s.replaced
                if not any(t.path == path and a < t.end and t.start < b for t in r.item.targets)]
    for s in r.strings if r.item.marks else ():
        names = r.item.marks.get(s.path, ())
        out += [f"missed mark {n!r} in {s.path}" for n in dict.fromkeys(names)
                for a, b in _occurrences(s.raw, n) if not _covered(s.raw, a, b, s.replaced)]
        out += [f"wrongly replaced {w!r} in {s.path}" for w in _wrong(s.raw, s.replaced, names)]
    return out


# --- command line -------------------------------------------------------------------------------

FIXTURES = Path(__file__).resolve().parents[1] / "tests" / "fixtures"
TRF_SETUPS = ("trf", "combined", "combined-tags")


def load_setups(names: Iterable[str], *, llm_url: str, allow: Iterable[str] = ()) -> list[Setup]:
    """The bench setups ``names``, sharing one loaded ``en_core_web_trf`` pipeline."""
    names = list(names)
    spacy_model = None
    if any(n in TRF_SETUPS for n in names):
        from anonymizer.model import SpacyModel
        from anonymizer.setups import TRF_PIPELINE
        spacy_model = SpacyModel(TRF_PIPELINE)
    return [bench_setup(n) if n == PASS1 else
            bench_setup(n, llm_url=llm_url, allow=tuple(allow), spacy_model=spacy_model) for n in names]


def _inputs(item: BenchText, results: Mapping[str, TextResult]) -> list[str]:
    """The raw strings of ``item``: its texts, or a record's text and field strings."""
    if item.record is None:
        return [item.text, *item.more]
    traced = next((r.strings for r in results.values() if not r.held_back), ())
    return [s.raw for s in traced] or [item.text]


def _result_json(item: BenchText, results: Mapping[str, TextResult]) -> dict:
    return {"id": item.id, "group": item.group, "note": item.note, "inputs": _inputs(item, results),
            "expected": list(item.expected),
            "targets": [[t.name, t.label] for t in item.targets],
            "marks": {k: list(v) for k, v in item.marks.items()},
            "outputs": {k: list(r.outputs) if not r.held_back else f"HELD BACK ({r.error})" for k, r in results.items()},
            "ms": {k: round(r.seconds * 1000, 1) for k, r in results.items()},
            "hints": {k: r.hints for k, r in results.items()},
            "referee_calls": {k: r.referee_calls for k, r in results.items()}}


def main(argv: Optional[list[str]] = None) -> int:
    import argparse
    ap = argparse.ArgumentParser(prog="python -m anonymizer.bench", description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("collect", help="run the test suite, capturing every text it runs through Pass 1")
    c.add_argument("out", type=Path, help="the JSONL file to write")
    c.add_argument("--tests", type=Path, help="the test folder (default: the anonymizer's tests)")
    r = sub.add_parser("run", help="run the input sets through the setups and score them")
    r.add_argument("--setup", action="append", choices=BENCH_SETUPS, help="repeatable; default all")
    r.add_argument("--tests", type=Path, metavar="CAPTURE", help="the test suite's texts (from collect)")
    r.add_argument("--slides", action="store_true", help="the slides' example rows")
    r.add_argument("--hint", action="store_true", help="the hint probe set")
    r.add_argument("--span", action="store_true", help="the span probe set")
    r.add_argument("--toy", type=Path, metavar="DIR", help="a toy set (orchestra synth --people)")
    r.add_argument("--people", type=Path, default=FIXTURES / "people.example.yaml")
    r.add_argument("--overlay", type=Path, default=FIXTURES / "people.overlay.example.yaml")
    r.add_argument("--llm-url", default="http://127.0.0.1:8080")
    r.add_argument("--allow", action="append", default=[], help="extra host for --llm-url")
    r.add_argument("--limit", type=int, help="at most this many inputs per set (a quick look)")
    r.add_argument("--json", type=Path, help="write every output and the scores here")
    r.add_argument("--misses", action="store_true", help="print what each setup got wrong, input by input")
    args = ap.parse_args(argv)
    if args.cmd == "collect":
        return collect_tests(args.out, args.tests)

    from anonymizer.bench_slides import slide_inputs
    from anonymizer.people import YamlPeopleDirectory
    sets: dict[str, list[BenchText]] = {}
    if args.tests:
        sets["tests"] = suite_inputs(args.tests)
    if args.slides:
        directory = YamlPeopleDirectory(FIXTURES / "people.example.yaml", FIXTURES / "people.overlay.example.yaml")
        shifts = ShiftList.load(directory, FIXTURES / "shiftlist.example", FIXTURES / "oncall.example")
        sets["slides"] = slide_inputs(directory, shifts)
    if args.hint:
        sets["hint"] = hint_inputs()
    if args.span:
        sets["span"] = span_inputs()
    if args.toy:
        sets["toy"] = toy_inputs(args.toy, args.people, args.overlay)
    if not sets:
        ap.error("give at least one input set: --tests, --slides, --hint, --span or --toy")
    if args.limit:
        sets = {k: v[:args.limit] for k, v in sets.items()}
    setups = load_setups(args.setup or BENCH_SETUPS, llm_url=args.llm_url, allow=args.allow)
    summary: dict = {}
    results: dict = {}
    for name, items in sets.items():
        per: dict[str, list[TextResult]] = {}
        for s in setups:
            t0 = time.perf_counter()
            per[s.name] = [run_text(i, s) for i in items]
            print(f"   {name}: {s.name} over {len(items)} inputs in {time.perf_counter() - t0:.1f} s",
                  file=sys.stderr, flush=True)
        summary[name] = {k: summarise(v) for k, v in per.items()}
        results[name] = [_result_json(i, {k: v[n] for k, v in per.items()}) for n, i in enumerate(items)]
        print(format_set(name, summary[name]))
        if args.misses:
            for k, rs in per.items():
                for res in rs:
                    for line in misses(res):
                        print(f"   {k} [{res.item.id}, {res.item.group}] {line}")
        print()
    if args.json:
        args.json.write_text(json.dumps({"summary": summary, "results": results}, indent=1, ensure_ascii=False) + "\n",
                             encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
