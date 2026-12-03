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
