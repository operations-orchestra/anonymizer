"""Step 27: measure every setup from scratch (Q67). Synthetic people and texts only.

Box 1: the harness runs one input (a text with its people on shift, roles and word list, or a
whole record against a shift list) through one setup, and records the output, the time, the
Pass 1 hints and the referee calls.
"""
from __future__ import annotations

import json
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from adapters.base import RawRecord

from anonymizer.bench import BENCH_SETUPS, BenchText, CountingReferee, bench_setup, run_text
from anonymizer.model import StubModel
from anonymizer.people import Person, YamlPeopleDirectory
from anonymizer.referee import FixedReferee
from anonymizer.setups import SETUPS, Setup, load_setup
from anonymizer.shiftlist import ShiftList
from anonymizer.types import Span

WILL = Person(id=7, familyname="Turner", givenname="Will")
SL = ("Shift leader",)
ZURICH = ZoneInfo("Europe/Zurich")
EVENING = int(datetime(2040, 3, 1, 18, 0, tzinfo=ZURICH).timestamp())   # Mohammad, Mark on shift


def p1() -> Setup:
    return bench_setup("pass1")


def with_referee(verdict: str) -> Setup:
    return Setup(f"fixed-{verdict}", StubModel(), FixedReferee(verdict))


class Raising:
    def find(self, text, hints):
        raise RuntimeError("server down")


class FindsWord:
    """A finder that returns every whole occurrence of ``word``."""

    def __init__(self, word):
        self.word = word

    def find(self, text, hints):
        at = text.find(self.word)
        return [Span(at, at + len(self.word), self.word, "name", "model")] if at >= 0 else []


# --- setups ----------------------------------------------------------------------------------

def test_the_bench_runs_pass_1_alone_and_every_named_setup():
    assert BENCH_SETUPS == ("pass1",) + SETUPS


def test_pass_1_alone_finds_nothing_and_leaves_every_hint():
    s = p1()
    assert isinstance(s.model, StubModel)
    assert isinstance(s.referee, FixedReferee) and s.referee.verdict == "word"


def test_an_unknown_bench_setup_is_refused():
    with pytest.raises(ValueError, match="unknown"):
        bench_setup("gpt")


class FakeSpacy:
    """Stands in for a loaded ``SpacyModel``: only ``nlp`` is read when it is shared."""

    nlp = object()

    def find(self, text, hints):
        return []


def test_a_loaded_spacy_model_is_shared_between_setups():
    fake = FakeSpacy()
    s = load_setup("trf", spacy_model=fake)
    assert s.model is fake
    assert s.referee._nlp is fake.nlp


def test_the_counting_referee_counts_each_call_and_passes_the_verdict_on():
    r = CountingReferee(FixedReferee("person"))
    assert r.judge("Will ran.", Span(0, 4, "Will", "name", "common-word"), "Will Turner") == "person"
    assert r.calls == 1


# --- one text ---------------------------------------------------------------------------------

def test_a_text_through_pass_1_alone():
    item = BenchText("unit", "1", "Asked Will to reset the crate.", people=(WILL,), roles={7: SL},
                     words=frozenset({"will"}))
    r = run_text(item, p1())
    assert r.outputs == ("Asked [Shift leader] to reset the crate.",)
    assert r.strings[0].replaced == ((6, 10),)
    assert (r.hints, r.referee_calls, r.held_back) == (0, 0, False)
    assert r.seconds > 0


@pytest.mark.parametrize("verdict, out", [("word", "Will reset the crate."),
                                          ("person", "[Shift leader] reset the crate.")])
def test_a_hint_goes_to_the_referee_and_is_counted(verdict, out):
    item = BenchText("unit", "2", "Will reset the crate.", people=(WILL,), roles={7: SL}, words=frozenset({"will"}))
    r = run_text(item, with_referee(verdict))
    assert r.outputs == (out,)
    assert (r.hints, r.referee_calls) == (1, 1)


def test_a_hint_under_a_finder_span_is_counted_but_not_sent_to_the_referee():
    item = BenchText("unit", "3", "Will reset the crate.", people=(WILL,), roles={7: SL}, words=frozenset({"will"}))
    r = run_text(item, Setup("finds", FindsWord("Will"), FixedReferee("word")))
    assert r.outputs == ("[Shift leader] reset the crate.",)
    assert (r.hints, r.referee_calls) == (1, 0)


def test_the_tracked_word_lists_are_used_when_none_are_given():
    item = BenchText("unit", "4", "The crate will trip again.", people=(WILL,), roles={7: SL})
    assert run_text(item, p1()).outputs == ("The crate will trip again.",)


def test_a_failing_finder_holds_the_text_back():
    item = BenchText("unit", "5", "Asked Will.", people=(WILL,), roles={7: SL})
    r = run_text(item, Setup("down", Raising(), FixedReferee("word")))
    assert r.held_back and r.outputs == () and r.error == "Pass2Unavailable"


def test_several_texts_of_one_input_are_run_in_one_context():
    item = BenchText("unit", "6", "Called Al.", people=(Person(id=7, familyname="Turner", givenname="Will",
                                                               nicknames=("Al",)),),
                     roles={7: SL}, words=frozenset({"al"}), more=("Al called.",))
    r = run_text(item, with_referee("person"))
    assert r.outputs == ("Called [Shift leader].", "[Shift leader] called.")
    assert (r.hints, r.referee_calls) == (1, 1)


# --- a whole record ---------------------------------------------------------------------------

@pytest.fixture(scope="module")
def directory(fixtures_dir):
    return YamlPeopleDirectory(fixtures_dir / "people.example.yaml", fixtures_dir / "people.overlay.example.yaml")


@pytest.fixture(scope="module")
def shifts(directory, fixtures_dir):
    return ShiftList.load(directory, fixtures_dir / "shiftlist.example", fixtures_dir / "oncall.example")


def test_a_record_through_the_whole_anonymizer(directory, shifts):
    rec = RawRecord(source="elog", native_id="1", t_event=EVENING, t_recorded=EVENING,
                    text="The tracker tripped. Mark the run bad.", fields={"by": "Mohammad", "run": 7})
    item = BenchText("unit", "7", rec.text, record=rec, directory=directory, shifts=shifts)
    r = run_text(item, with_referee("person"))
    assert r.outputs == ("The tracker tripped. [Shift leader] the run bad.",
                         json.dumps({"by": "[DQM shifter]", "run": 7}, ensure_ascii=False))
    assert [s.path for s in r.strings] == ["/text", "/fields/by"]
    assert (r.hints, r.referee_calls) == (1, 1)
