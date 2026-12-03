"""Step 20: the hint referee wired into Pass 2 (dev-plan Q56, Q58; design doc L4, L6).

Every hint no finder span confirms goes to the referee with its candidate person: ``person`` →
the role token, ``word`` → left in the text. A referee that fails, answers outside person/word,
or hangs holds the record back (Q16). Synthetic people and shifts only, plus Hugo Brandt (``HB``)
built here in memory.
"""
from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from adapters.base import RawRecord

from anonymizer.anonymizer import Pass1Anonymizer
from anonymizer.model import StubModel
from anonymizer.people import YamlPeopleDirectory
from anonymizer.referee import FixedReferee, HintReferee
from anonymizer.shiftlist import ShiftList
from anonymizer.types import Span

ZURICH = ZoneInfo("Europe/Zurich")
MORNING = int(datetime(2040, 3, 1, 10, 0, tzinfo=ZURICH).timestamp())   # Jane, Li Hua
EVENING = int(datetime(2040, 3, 1, 18, 0, tzinfo=ZURICH).timestamp())   # Mohammad, Mark


@pytest.fixture(scope="module")
def directory(fixture_path):
    return YamlPeopleDirectory(fixture_path("people.example.yaml"),
                               fixture_path("people.overlay.example.yaml"))


@pytest.fixture(scope="module")
def shifts(directory, fixture_path):
    return ShiftList.load(directory, fixture_path("shiftlist.example"), fixture_path("oncall.example"))


def record(text="", t=EVENING, fields=None):
    return RawRecord(source="elog", native_id="1", t_event=t, t_recorded=t, text=text, author=None,
                     fields=fields or {})


class SpyReferee:
    """Answers ``verdict`` and keeps every question it was asked: (text, hint text, candidate)."""

    def __init__(self, verdict="person"):
        self.verdict, self.asked = verdict, []

    def judge(self, text, hint, candidate):
        self.asked.append((text, hint.text, candidate))
        return self.verdict


# --- box 1: the referee is a setting next to the span finder -------------------------------

def test_the_referee_is_a_required_setting(directory, shifts):
    with pytest.raises(TypeError, match="referee"):
        Pass1Anonymizer(directory, shifts, StubModel())


def test_the_anonymizer_keeps_both_parts(directory, shifts):
    model, referee = StubModel(), FixedReferee("person")
    anon = Pass1Anonymizer(directory, shifts, model, referee)
    assert (anon.model, anon.referee) == (model, referee)
    assert isinstance(anon.referee, HintReferee)


# --- box 2: every hint no finder span confirms goes to the referee, with its candidate ------

MARK_HINT = "The tracker tripped. Mark the run bad."   # Mark (on shift in the evening) at a sentence start


def test_a_hint_the_referee_calls_a_person_is_replaced(directory, shifts):
    referee = SpyReferee("person")
    a = Pass1Anonymizer(directory, shifts, StubModel(), referee).anonymize(record(MARK_HINT))
    assert a.record.text == "The tracker tripped. [Shift leader] the run bad."
    assert referee.asked == [(MARK_HINT, "Mark", "Mark Ellis")]   # Pass 1's text, the hint, the candidate


def test_a_hint_the_referee_calls_a_word_is_left(directory, shifts):
    referee = SpyReferee("word")
    a = Pass1Anonymizer(directory, shifts, StubModel(), referee).anonymize(record(MARK_HINT))
    assert a.record.text == MARK_HINT
    assert len(referee.asked) == 1


def test_the_referee_reads_only_pass1s_rewritten_text(directory, shifts):
    referee = SpyReferee("person")
    text = "Mohammad paged. Mark the run bad."
    a = Pass1Anonymizer(directory, shifts, StubModel(), referee).anonymize(record(text))
    assert referee.asked == [("[DQM shifter] paged. Mark the run bad.", "Mark", "Mark Ellis")]
    assert a.record.text == "[DQM shifter] paged. [Shift leader] the run bad."


def test_the_referee_is_asked_about_hints_in_fields_too(directory, shifts):
    referee = SpyReferee("person")
    a = Pass1Anonymizer(directory, shifts, StubModel(), referee).anonymize(record("ok", fields={"note": "Mark: ok"}))
    assert a.record.fields == {"note": "[Shift leader]: ok"}
    assert referee.asked == [("Mark: ok", "Mark", "Mark Ellis")]


# --- box 3: a referee failure, or a broken answer, holds the record back (Q16) -------------

from anonymizer.model import Pass2Unavailable                     # noqa: E402
from anonymizer.referee import RefereeError                       # noqa: E402


class FailingReferee:
    def __init__(self, error):
        self.error = error

    def judge(self, text, hint, candidate):
        raise self.error


@pytest.mark.parametrize("error", [RefereeError("server down"), TimeoutError("slow"),
                                   ValueError(f"cannot parse {MARK_HINT}")])
def test_a_failing_referee_holds_the_record_back(directory, shifts, error):
    anon = Pass1Anonymizer(directory, shifts, StubModel(), FailingReferee(error))
    with pytest.raises(Pass2Unavailable) as e:
        anon.anonymize(record(MARK_HINT))
    assert "Mark" not in str(e.value) and "tracker" not in str(e.value)   # names the failure only


@pytest.mark.parametrize("answer", ["maybe", "Person", "", None, 1, True])
def test_a_broken_answer_holds_the_record_back(directory, shifts, answer):
    anon = Pass1Anonymizer(directory, shifts, StubModel(), SpyReferee(answer))
    with pytest.raises(Pass2Unavailable) as e:
        anon.anonymize(record(MARK_HINT))
    assert "Mark" not in str(e.value)


def test_a_record_with_no_hints_never_asks_the_referee(directory, shifts):
    anon = Pass1Anonymizer(directory, shifts, StubModel(), FailingReferee(RefereeError("down")))
    assert anon.anonymize(record("Mohammad paged.")).record.text == "[DQM shifter] paged."


def test_the_audit_leaves_out_records_the_referee_held_back(directory, shifts, tmp_path):
    import json
    anon = Pass1Anonymizer(directory, shifts, StubModel(), FailingReferee(RefereeError("down")))
    recs = [record("Mohammad paged."), record(MARK_HINT)]
    recs[1] = RawRecord(**{**recs[1].__dict__, "native_id": "2"})
    path = anon.audit(recs, tmp_path / "audit")
    entries = [json.loads(line) for line in path.read_text().splitlines()]
    assert [e["native_id"] for e in entries] == ["1"]


# --- box 5: a hard deadline on Pass 2 calls: a client that hangs holds the record back -----

import threading                                                  # noqa: E402
import time                                                       # noqa: E402

from anonymizer.model import run_pass2                            # noqa: E402
from anonymizer.referee import run_referee                        # noqa: E402
from anonymizer.types import Pass1Result                          # noqa: E402


@pytest.fixture
def release():
    """An event the hanging clients wait on; set at teardown so their threads end."""
    event = threading.Event()
    yield event
    event.set()


class HangingModel:
    def __init__(self, release):
        self.release = release

    def find(self, text, hints):
        self.release.wait(10)
        return []


class HangingReferee:
    def __init__(self, release):
        self.release = release

    def judge(self, text, hint, candidate):
        self.release.wait(10)
        return "word"


class SlowReferee:
    def judge(self, text, hint, candidate):
        time.sleep(0.05)
        return "person"


def test_run_pass2_holds_back_a_hanging_finder(release):
    t0 = time.monotonic()
    with pytest.raises(Pass2Unavailable, match="deadline"):
        run_pass2(HangingModel(release), Pass1Result("ok", (), ()), deadline=0.2)
    assert time.monotonic() - t0 < 2


def test_run_referee_holds_back_a_hanging_referee(release):
    h = Span(21, 25, "Mark", "name", "common-word", (567890,))
    t0 = time.monotonic()
    with pytest.raises(Pass2Unavailable, match="deadline"):
        run_referee(HangingReferee(release), MARK_HINT, h, "Mark Ellis", deadline=0.2)
    assert time.monotonic() - t0 < 2


def test_the_deadline_is_a_setting_of_the_anonymizer(directory, shifts):
    assert Pass1Anonymizer(directory, shifts, StubModel(), FixedReferee("word")).pass2_deadline == 30.0
    for bad in (0, -1.0):
        with pytest.raises(ValueError, match="deadline"):
            Pass1Anonymizer(directory, shifts, StubModel(), FixedReferee("word"), pass2_deadline=bad)


def test_a_hanging_finder_holds_the_record_back(directory, shifts, release):
    anon = Pass1Anonymizer(directory, shifts, HangingModel(release), FixedReferee("word"), pass2_deadline=0.2)
    t0 = time.monotonic()
    with pytest.raises(Pass2Unavailable):
        anon.anonymize(record("Mohammad paged."))
    assert time.monotonic() - t0 < 2


def test_a_hanging_referee_holds_the_record_back(directory, shifts, release):
    anon = Pass1Anonymizer(directory, shifts, StubModel(), HangingReferee(release), pass2_deadline=0.2)
    t0 = time.monotonic()
    with pytest.raises(Pass2Unavailable) as e:
        anon.anonymize(record(MARK_HINT))
    assert time.monotonic() - t0 < 2 and "Mark" not in str(e.value)


def test_a_slow_referee_within_the_deadline_is_fine(directory, shifts):
    anon = Pass1Anonymizer(directory, shifts, StubModel(), SlowReferee(), pass2_deadline=2)
    assert anon.anonymize(record(MARK_HINT)).record.text == "The tracker tripped. [Shift leader] the run bad."


def test_no_deadline_calls_the_client_directly(directory, shifts):
    seen = []

    class Where:
        def find(self, text, hints):
            seen.append(threading.current_thread() is threading.main_thread())
            return []

    Pass1Anonymizer(directory, shifts, Where(), FixedReferee("word"), pass2_deadline=None).anonymize(record("ok"))
    assert seen == [True]


# --- box 6 (L6): a listed nickname that is jargon (HB) reaches the referee as a hint --------

from pathlib import Path                                          # noqa: E402

from anonymizer.people import Person                              # noqa: E402
from anonymizer.shiftlist import Posting, Shift                   # noqa: E402

HUGO = Person(id=22, familyname="Brandt", givenname="Hugo", nicknames=("HB",))
HUGO_ROLE = "HCAL DOC"


class OnePerson:
    """A people directory holding Hugo Brandt only (synthetic)."""

    def get(self, id):
        if id != HUGO.id:
            raise KeyError(id)
        return HUGO

    def ids(self):
        return frozenset({HUGO.id})

    def refresh(self):
        pass


@pytest.fixture
def hugo_on_shift():
    start, end = datetime(2040, 3, 1, 15, tzinfo=ZURICH), datetime(2040, 3, 1, 23, tzinfo=ZURICH)
    shift = Shift(Path("hugo.example.yaml"), start, end, "Europe/Zurich", (Posting((HUGO_ROLE,), (HUGO.id,)),),
                  int(start.timestamp()), int(end.timestamp()))
    return OnePerson(), ShiftList([shift])


class SentenceReferee:
    """``person`` for the sentences in ``people``, ``word`` for any other; keeps what it was asked."""

    def __init__(self, *people):
        self.people, self.asked = people, []

    def judge(self, text, hint, candidate):
        self.asked.append((text, hint.text, candidate))
        return "person" if text in self.people else "word"


def test_hb_is_a_hint_the_referee_decides(hugo_on_shift):
    people, shifts = hugo_on_shift
    referee = SentenceReferee("Asked HB again.")
    anon = Pass1Anonymizer(people, shifts, StubModel(), referee)      # the tracked word lists: HB is jargon
    person = anon.anonymize(record("Asked HB again."))
    barrel = anon.anonymize(record("HB turned off the HO."))
    assert person.record.text == f"Asked [{HUGO_ROLE}] again."             # Hugo Brandt
    assert barrel.record.text == "HB turned off the HO."                  # the HCAL barrel
    assert referee.asked == [("Asked HB again.", "HB", "Hugo Brandt"), ("HB turned off the HO.", "HB", "Hugo Brandt")]
    assert (person.replaced, person.found_by_model) == (1, 1)
    assert (barrel.replaced, barrel.found_by_model) == (0, 0)


# --- box 7: the rest of the step's tests: a finder-confirmed hint, a slow LlamaReferee, counters

import socket                                                     # noqa: E402

from anonymizer.referee import LlamaReferee                       # noqa: E402


class FindsMark:
    def find(self, text, hints):
        i = text.find("Mark")
        return [Span(i, i + 4, "Mark", "name", "model")] if i >= 0 else []


def test_a_hint_under_a_finder_span_is_never_sent_to_the_referee(directory, shifts):
    referee = SpyReferee("word")
    a = Pass1Anonymizer(directory, shifts, FindsMark(), referee).anonymize(record(MARK_HINT))
    assert a.record.text == "The tracker tripped. [Shift leader] the run bad."   # Q37, as before
    assert referee.asked == []


@pytest.fixture
def silent_server():
    """A TCP port on 127.0.0.1 that accepts connections and never answers."""
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    s.listen(8)
    yield f"http://127.0.0.1:{s.getsockname()[1]}"
    s.close()


def test_a_slow_llama_referee_holds_the_record_back(directory, shifts, silent_server):
    referee = LlamaReferee(silent_server, timeout=0.2, check=False)
    anon = Pass1Anonymizer(directory, shifts, StubModel(), referee)
    t0 = time.monotonic()
    with pytest.raises(Pass2Unavailable):
        anon.anonymize(record(MARK_HINT))
    assert time.monotonic() - t0 < 2                                     # two 0.2 s attempts


def test_an_unreachable_llama_referee_holds_the_record_back(directory, shifts):
    anon = Pass1Anonymizer(directory, shifts, StubModel(), LlamaReferee("http://127.0.0.1:9", timeout=0.5, check=False))
    with pytest.raises(Pass2Unavailable):
        anon.anonymize(record(MARK_HINT))


def test_the_counters_when_the_referee_says_person(directory, shifts):
    t = Pass1Anonymizer(directory, shifts, StubModel(), FixedReferee("person")).trace(record(MARK_HINT))
    a = t.anonymized
    assert (a.replaced, a.removed, a.found_by_model, t.unresolved_hints) == (1, 0, 1, 0)
    assert t.replaced == ((21, 25),)                                     # "Mark" in the raw text


def test_the_counters_when_the_referee_says_word(directory, shifts):
    t = Pass1Anonymizer(directory, shifts, StubModel(), FixedReferee("word")).trace(record(MARK_HINT))
    a = t.anonymized
    assert (a.replaced, a.removed, a.found_by_model, t.unresolved_hints) == (0, 0, 0, 1)
    assert t.replaced == ()


def test_the_counters_over_text_and_fields(directory, shifts):
    class ByText:
        def judge(self, text, hint, candidate):
            return "person" if text.startswith("Mark:") else "word"

    text = "Mohammad paged. Mark the run bad."
    t = Pass1Anonymizer(directory, shifts, StubModel(), ByText()).trace(record(text, fields={"a": "Mark: ok"}))
    a = t.anonymized
    assert a.record.text == "[DQM shifter] paged. Mark the run bad."
    assert a.record.fields == {"a": "[Shift leader]: ok"}
    assert (a.replaced, a.removed, a.found_by_model, t.unresolved_hints) == (2, 0, 1, 1)


# --- step 21, box 4: the anonymizer leaves a run number or channel a finder tagged as a person ---

class _Finds:
    def __init__(self, *names):
        self.names = names

    def find(self, text, hints):
        return [Span(text.index(n), text.index(n) + len(n), n, "name", "model") for n in self.names if n in text]


def test_a_run_number_a_finder_tags_is_left_and_not_counted(directory, shifts):
    text = "Run 900015 ended; masked ch13 on LV-HB-01."
    anon = Pass1Anonymizer(directory, shifts, model=_Finds("Run 900015", "ch13", "LV-HB-01"),
                           referee=FixedReferee("word"))
    a = anon.anonymize(record(text, t=MORNING))
    assert a.record.text == text
    assert (a.removed, a.found_by_model) == (0, 0)
