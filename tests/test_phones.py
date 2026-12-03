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
from anonymizer.referee import FixedReferee
from anonymizer.matcher import Matches
from anonymizer.model import StubModel
from anonymizer.people import YamlPeopleDirectory
from anonymizer.replace import pass1, pass2
from anonymizer.shiftlist import ShiftList
from anonymizer.types import KINDS, Pass1Result, Span

KEEP = FixedReferee("word")   # leaves every hint no finder span confirms


def keep(hint):
    return "word"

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
    text, _ = pass2(r, [Span(5, 10, "71234", "phone", "model")], ROLES, judge=keep)
    assert text == "call [phone] now"


class PhoneModel:
    """Marks ``number`` as a phone wherever it is in the text it reads."""

    def __init__(self, number):
        self.number = number

    def find(self, text, hints):
        i = text.find(self.number)
        return [Span(i, i + len(self.number), self.number, "phone", "model")] if i >= 0 else []


def test_a_phone_token_is_counted_as_removed(directory, shifts):
    anon = Pass1Anonymizer(directory, shifts, model=PhoneModel("71234"), referee=KEEP)
    a = anon.anonymize(record("Jane Doe: call 71234."))
    assert a.record.text == "[DQM shifter/DCS shifter]: call [phone]."
    assert (a.replaced, a.removed) == (1, 1)


def test_the_anonymized_notes_name_the_phone_token():
    assert "[phone]" in inspect.getdoc(anonymizer.Anonymized)
    src = inspect.getsource(anonymizer.Anonymized)
    removed = next(line for line in src.splitlines() if line.strip().startswith("removed:"))
    assert "[phone]" in removed


# --- box 2: the phone regex, reason `pattern` (Q45, Q46) -------------------------------------

from anonymizer.matcher import match  # noqa: E402
from anonymizer.people import Person  # noqa: E402
from anonymizer.variants import variants  # noqa: E402

NO_WORDS = frozenset()


def phones(text, vs=(), **kw):
    return [(s.text, s.kind, s.reason, s.person_ids) for s in match(text, vs, NO_WORDS, **kw).replaced
            if s.kind == "phone"]


def test_an_international_number_is_a_phone_span():
    assert phones("Call +41 22 767 12 34 if HB trips.") == [("+41 22 767 12 34", "phone", "pattern", ())]


def test_an_international_number_of_any_country_is_caught():
    # Q45: numbers with + are always caught, whatever the country setting.
    assert phones("Vendor hotline +1 630 555 0142.") == [("+1 630 555 0142", "phone", "pattern", ())]


def test_a_national_number_with_separators_is_a_phone_span():
    assert phones("DOC phone 076 555 12 34.") == [("076 555 12 34", "phone", "pattern", ())]


def test_a_short_extension_only_after_a_cue_word():
    assert phones("Ask the DOC, tel 71234.") == [("71234", "phone", "pattern", ())]
    assert phones("Ask the DOC on 71234.") == []


def test_run_and_fill_numbers_survive():
    assert phones("Run 386451, fill 9876, 1234 LS.") == []


def test_a_phone_number_wins_over_a_name_inside_it():
    # A login that is all digits would otherwise be replaced as a name.
    p = Person(1, "Doe", "Jane", logins=("71234",))
    m = match("tel 71234", variants([p], NO_WORDS), NO_WORDS)
    assert [(s.text, s.kind) for s in m.replaced] == [("71234", "phone")]


# --- box 3: the countries are a setting, default Switzerland; France one setting away (Q45) -

from anonymizer.phones import DEFAULT_COUNTRIES, phone_pattern  # noqa: E402

FRENCH = "Ask the DOC at 04 50 55 12 34."


def test_the_default_country_is_switzerland():
    assert DEFAULT_COUNTRIES == ("CH",)
    assert phones("tel 0041 22 555 12 34") == [("0041 22 555 12 34", "phone", "pattern", ())]


def test_french_national_numbers_are_one_setting_away():
    assert phones(FRENCH) == []
    assert phones(FRENCH, phones=phone_pattern(("CH", "FR"))) == [("04 50 55 12 34", "phone", "pattern", ())]
    assert phones("0033 4 50 55 12 34", phones=phone_pattern(("FR",))) == \
        [("0033 4 50 55 12 34", "phone", "pattern", ())]


def test_a_country_not_set_keeps_its_national_numbers():
    assert phones("DOC 076 555 12 34", phones=phone_pattern(("FR",))) == []


def test_an_unknown_country_stops_start_up():
    with pytest.raises(ValueError, match="XX.*CH"):
        phone_pattern(("XX",))


def test_the_anonymizer_takes_the_countries_as_a_setting(directory, shifts):
    assert Pass1Anonymizer(directory, shifts, StubModel(), referee=KEEP).anonymize(record(FRENCH)).record.text == FRENCH
    anon = Pass1Anonymizer(directory, shifts, StubModel(), phone_countries=("CH", "FR"), referee=KEEP)
    a = anon.anonymize(record(FRENCH))
    assert a.record.text == "Ask the DOC at [phone]."
    assert a.removed == 1


# --- box 4: spellings, cue words, bare extensions, run and fill numbers, timestamps, fields ---

BOTH = phone_pattern(("CH", "FR"))


@pytest.mark.parametrize("number", [
    "+41 22 555 12 34", "+41 (0)22 555 12 34", "+41225551234", "+41-22-555-12-34", "+41.22.555.12.34",
    "0041 22 555 12 34", "022 555 12 34", "022 555 1234", "022/555.12.34", "(022) 555 12 34",
    "076 555 12 34", "076-555-12-34",
])
def test_swiss_numbers(number):
    assert phones(f"Paged the DOC at {number}, no answer.") == [(number, "phone", "pattern", ())]


@pytest.mark.parametrize("number", [
    "+33 4 50 55 12 34", "+33 (0)4 50 55 12 34", "+33450551234", "0033 4 50 55 12 34",
    "04 50 55 12 34", "04.50.55.12.34", "04-50-55-12-34", "06 55 55 12 34",
])
def test_french_numbers(number):
    assert phones(f"Paged the DOC at {number}, no answer.", phones=BOTH) == [(number, "phone", "pattern", ())]


@pytest.mark.parametrize("text", [
    "tel 71234", "Tel. 71234", "TEL: 71234", "phone 71234", "Phone: 71234", "call 71234",
    "Call 161234", "ext 71234", "ext. 71234", "x71234", "x.71234", "mobile 161234", "Mobile: 161234",
])
def test_an_extension_after_each_cue_word(text):
    assert phones(f"HB trips: {text} for the DOC.") == [(text.split()[-1].lstrip("x."), "phone", "pattern", ())]


@pytest.mark.parametrize("text", [
    "Ask the DOC on 71234.", "71234 called back.", "Extension 71234 is the control room.",
    "Called 71234 twice.", "2 x 1234 bunches.", "telephone 71234",
])
def test_a_bare_extension_is_left_alone(text):
    assert phones(text) == []


@pytest.mark.parametrize("text", [
    "Run 386451, fill 9876, LS 1234.", "Runs 386451-386460 bad.", "Fill 9876 dumped at 02.12.2026 14:03:22.",
    "2026-12-02 14:03:22", "2026-12-02T14:03:22+01:00", "2026-12-02T14:03:22+0100", "14:03:22.123456",
    "1702001234.567", "20261202 140322", "HBP02 RBX 12 34 56", "luminosity 1.23e+34 cm-2 s-1",
    "delta +12 345 678 events", "call run 386451", "tel 386451-386460",
])
def test_run_and_fill_numbers_and_timestamps_are_left_alone(text):
    assert phones(text, phones=BOTH) == []


def test_a_phone_number_inside_fields(directory, shifts):
    a = Pass1Anonymizer(directory, shifts, StubModel(), referee=KEEP).anonymize(
        record("ok", fields={"contact": ["Jane Doe, +41 22 555 12 34", {"ext": "tel 71234"}], "run": 386451}))
    assert a.record.fields == {"contact": ["[DQM shifter/DCS shifter], [phone]", {"ext": "tel [phone]"}],
                               "run": 386451}
    assert (a.replaced, a.removed) == (1, 2)


def test_a_phone_number_next_to_an_address_and_a_possessive(directory, shifts):
    a = Pass1Anonymizer(directory, shifts, StubModel(), referee=KEEP).anonymize(
        record("cc jdoe@example.org or +41 22 555 12 34; Jane's mobile 161234."))
    assert a.record.text == "cc [email] or [phone]; [DQM shifter/DCS shifter]'s mobile [phone]."
