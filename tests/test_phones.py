"""Step 14 (Phone numbers): Pass 1 replaces phone numbers with ``[phone]`` (Q44–Q46).

All numbers here are made up. Synthetic people only, as in the other tests.
"""
import inspect
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from adapters.base import RawRecord

import anonymizer
from anonymizer.anonymizer import Pass1Anonymizer
from anonymizer.matcher import Matches
from anonymizer.people import YamlPeopleDirectory
from anonymizer.replace import pass1, pass2
from anonymizer.shiftlist import ShiftList
from anonymizer.types import KINDS, Pass1Result, Span

MORNING = int(datetime(2040, 3, 1, 10, 0, tzinfo=ZoneInfo("Europe/Zurich")).timestamp())  # Jane, Li Hua
ROLES = {123456: ("HCAL DOC",)}


@pytest.fixture(scope="module")
def directory(fixture_path):
    return YamlPeopleDirectory(fixture_path("people.example.yaml"),
                               fixture_path("people.overlay.example.yaml"))


@pytest.fixture(scope="module")
def shifts(directory, fixture_path):
    return ShiftList.load(directory, fixture_path("shiftlist.example"), fixture_path("oncall.example"))


def record(text="", fields=None):
    return RawRecord(source="elog", native_id="1", t_event=MORNING, t_recorded=MORNING, text=text,
                     author=None, fields=fields or {})


# --- box 1: the phone kind, the [phone] token, counted as removed (Q44, Q46) ----------------

def test_phone_is_a_span_kind():
    assert "phone" in KINDS
    s = Span(4, 17, "022 767 12 34", "phone", "pattern")
    assert s.kind == "phone" and s.person_ids == ()


def test_pass1_writes_phone_as_a_token():
    text = "Tel 022 767 12 34, ask for Jane's crew."
    s = Span(4, 17, "022 767 12 34", "phone", "pattern")
    assert pass1(text, Matches((s,), ()), ROLES).text == "Tel [phone], ask for Jane's crew."


def test_pass2_writes_phone_as_a_token():
    r = Pass1Result("call 71234 now", (), ())
    text, _ = pass2(r, [Span(5, 10, "71234", "phone", "model")], ROLES)
    assert text == "call [phone] now"


class PhoneModel:
    """Marks ``number`` as a phone wherever it is in the text it reads."""

    def __init__(self, number):
        self.number = number

    def find(self, text, hints):
        i = text.find(self.number)
        return [Span(i, i + len(self.number), self.number, "phone", "model")] if i >= 0 else []


def test_a_phone_token_is_counted_as_removed(directory, shifts):
    anon = Pass1Anonymizer(directory, shifts, model=PhoneModel("71234"))
    a = anon.anonymize(record("Jane Doe: call 71234."))
    assert a.record.text == "[DQM shifter/DCS shifter]: call [phone]."
    assert (a.replaced, a.removed) == (1, 1)


def test_the_anonymized_notes_name_the_phone_token():
    assert "[phone]" in inspect.getdoc(anonymizer.Anonymized)
    src = inspect.getsource(anonymizer.Anonymized)
    removed = next(line for line in src.splitlines() if line.strip().startswith("removed:"))
    assert "[phone]" in removed
