"""Step 10 (Facade): ``Pass1Anonymizer.anonymize`` from a raw record to an ``Anonymized`` one.

Synthetic people and shifts only: ``fixtures/people.example.yaml``, its overlay and
``fixtures/shiftlist.example/``. Times are local Europe/Zurich (UTC+1 in March 2040).
"""
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from adapters.base import RawRecord

from anonymizer import Pass2Unavailable
from anonymizer.anonymizer import Pass1Anonymizer
from anonymizer.people import YamlPeopleDirectory
from anonymizer.shiftlist import ShiftList
from anonymizer.types import Span

ZURICH = ZoneInfo("Europe/Zurich")
MORNING = int(datetime(2040, 3, 1, 10, 0, tzinfo=ZURICH).timestamp())   # Jane, Li Hua
EVENING = int(datetime(2040, 3, 1, 18, 0, tzinfo=ZURICH).timestamp())   # Mohammad, Mark
GAP = int(datetime(2040, 3, 2, 3, 0, tzinfo=ZURICH).timestamp())        # nobody


@pytest.fixture(scope="module")
def directory(fixture_path):
    return YamlPeopleDirectory(fixture_path("people.example.yaml"),
                               fixture_path("people.overlay.example.yaml"))


@pytest.fixture(scope="module")
def shifts(directory, fixture_path):
    return ShiftList.load(directory, fixture_path("shiftlist.example"))


@pytest.fixture
def anon(directory, shifts):
    return Pass1Anonymizer(directory, shifts)


def record(text="", t_event=MORNING, t_recorded=MORNING, author=None, fields=None, **kw):
    return RawRecord(source=kw.pop("source", "elog"), native_id=kw.pop("native_id", "1"),
                     t_event=t_event, t_recorded=t_recorded, text=text, author=author,
                     fields=fields or {}, **kw)


class FakeModel:
    """Marks every occurrence of ``names`` in the text it reads, and remembers that text."""

    def __init__(self, *names):
        self.names, self.read = names, []

    def find(self, text, hints):
        self.read.append(text)
        out = []
        for name in self.names:
            i = text.find(name)
            if i >= 0:
                out.append(Span(i, i + len(name), name, "name", "model"))
        return out


class BrokenModel:
    def find(self, text, hints):
        raise TimeoutError("no answer")


# --- box 1: shift lookup → variants → matcher → Pass 1 → Pass 2 → counts ---

def test_names_and_emails_become_tokens(anon):
    a = anon.anonymize(record("Called Jane Doe about HBP02; cc lihua.yu@example.org.", author="Jane Doe"))
    assert a.record.text == "Called [DQM shifter/DCS shifter] about HBP02; cc [email]."
    assert a.record.author is None
    assert a.author_role == "DQM shifter/DCS shifter"
    assert (a.replaced, a.removed, a.found_by_model) == (1, 1, 0)


def test_the_rest_of_the_record_is_kept(anon):
    r = record("HB hot towers.", native_id="4711", parts=["HBP02"], attachments=["plot.png"])
    a = anon.anonymize(r)
    assert (a.record.source, a.record.native_id, a.record.parts, a.record.attachments) == \
        ("elog", "4711", ["HBP02"], ["plot.png"])
    assert (a.record.t_event, a.record.t_recorded) == (r.t_event, r.t_recorded)


def test_fields_are_rewritten_and_counted(anon):
    a = anon.anonymize(record(fields={"comment": ["Li Hua Yu checked", {"by": "jdoe"}], "run": 7}))
    assert a.record.fields == {"comment": ["[HCAL DOC] checked", {"by": "[DQM shifter/DCS shifter]"}], "run": 7}
    assert (a.replaced, a.removed) == (2, 0)


def test_text_uses_both_instants_and_the_author_only_t_recorded(anon):
    # Q1: Jane is on shift at t_event only, Mohammad at t_recorded only.
    a = anon.anonymize(record("Jane Doe handed over to Mohammad.", t_event=MORNING, t_recorded=EVENING,
                              author="Jane Doe"))
    assert a.record.text == "[DQM shifter/DCS shifter] handed over to [DQM shifter]."
    assert a.author_role is None
    b = anon.anonymize(record("x", t_event=MORNING, t_recorded=EVENING, author="Mohammad Haddad"))
    assert b.author_role == "DQM shifter"


def test_nobody_on_shift_leaves_names_but_not_emails(anon):
    a = anon.anonymize(record("Jane Doe, jdoe@example.org", t_event=GAP, t_recorded=GAP, author="Jane Doe"))
    assert a.record.text == "Jane Doe, [email]"
    assert (a.author_role, a.replaced, a.removed) == (None, 0, 1)


def test_pass2_reads_only_the_rewritten_text_and_its_tokens_are_counted(directory, shifts):
    model = FakeModel("Smith")
    anon = Pass1Anonymizer(directory, shifts, model=model)
    a = anon.anonymize(record("Jane Doe and Smith checked HBP02."))
    assert model.read == ["[DQM shifter/DCS shifter] and Smith checked HBP02."]
    assert a.record.text == "[DQM shifter/DCS shifter] and [person] checked HBP02."
    assert (a.replaced, a.removed, a.found_by_model) == (1, 1, 1)


def test_pass2_runs_on_every_field_string(directory, shifts):
    model = FakeModel("Smith")
    anon = Pass1Anonymizer(directory, shifts, model=model)
    a = anon.anonymize(record("ok", fields={"by": "Smith", "n": 3}))
    assert sorted(model.read) == ["Smith", "ok"]
    assert a.record.fields == {"by": "[person]", "n": 3}


def test_pass2_failure_holds_the_record_back(directory, shifts):
    anon = Pass1Anonymizer(directory, shifts, model=BrokenModel())
    with pytest.raises(Pass2Unavailable):
        anon.anonymize(record("Jane Doe paged."))


# --- box 2: variants built once per set of people on shift ---

@pytest.fixture
def builds(monkeypatch):
    import anonymizer.anonymizer as facade
    calls = []
    real = facade.variants

    def counting(people, words=None):
        people = list(people)
        calls.append(frozenset(p.id for p in people))
        return real(people, words)

    monkeypatch.setattr(facade, "variants", counting)
    return calls


def test_variants_are_built_once_per_crew(anon, builds):
    anon.anonymize(record("Jane Doe paged."))
    anon.anonymize(record("Li Hua Yu paged.", native_id="2"))
    assert len(builds) == 1
    anon.anonymize(record("Mark Ellis paged.", t_event=EVENING, t_recorded=EVENING))
    anon.anonymize(record("Jane Doe again.", native_id="3"))
    assert builds == [frozenset({123456, 234567}), frozenset({345678, 567890})]


def test_the_cache_is_bounded(directory, shifts, builds):
    anon = Pass1Anonymizer(directory, shifts, cache_size=1)
    for t in (MORNING, EVENING, MORNING):
        anon.anonymize(record("x", t_event=t, t_recorded=t))
    assert len(builds) == 3


# --- box 3: the trace counts the hints Pass 2 left unresolved, for the audit sample ---

def test_trace_counts_unresolved_hints(directory, shifts):
    text = "The tracker tripped. Mark the run bad."          # Mark at a sentence start: a hint
    t = Pass1Anonymizer(directory, shifts).trace(record(text, t_event=EVENING, t_recorded=EVENING))
    assert t.unresolved_hints == 1 and t.raw.text == text
    assert t.anonymized.record.text == text


def test_a_hint_pass2_covers_is_resolved(directory, shifts):
    anon = Pass1Anonymizer(directory, shifts, model=FakeModel("Mark"))
    t = anon.trace(record("The tracker tripped. Mark the run bad.", t_event=EVENING, t_recorded=EVENING))
    assert t.unresolved_hints == 0
    assert t.anonymized.record.text == "The tracker tripped. [person] the run bad."


# --- box 5: the trace gives every replaced stretch in raw-text offsets, Pass 2's too ---

def test_trace_maps_pass2_spans_back_to_the_raw_text(directory, shifts):
    text = "Jane Doe and Smith checked HBP02."
    t = Pass1Anonymizer(directory, shifts, model=FakeModel("Smith")).trace(record(text))
    assert [text[a:b] for a, b in t.replaced] == ["Jane Doe", "Smith"]


def test_a_pass2_span_over_a_token_maps_to_the_whole_name(directory, shifts):
    text = "Jane Doe and Smith checked HBP02."
    t = Pass1Anonymizer(directory, shifts, model=FakeModel("shifter] and")).trace(record(text))
    assert [text[a:b] for a, b in t.replaced] == ["Jane Doe and"]


# --- box 6: Anonymizer.audit anonymizes, samples and exports for review ---

def test_audit_writes_the_sample_for_review(anon, tmp_path):
    import json
    records = [record("Called Jane Doe.", native_id=str(i)) for i in range(5)]
    path = anon.audit(records, tmp_path / "audit", n=3, seed=1, hint_cap=0)
    entries = [json.loads(l) for l in path.read_text(encoding="utf-8").splitlines()]
    assert len(entries) == 3
    assert {e["anonymized"] for e in entries} == {"Called [DQM shifter/DCS shifter]."}
    assert all(e["replaced"] == [[7, 15]] and e["marked"] == [] for e in entries)


def test_audit_with_the_same_seed_samples_the_same_records(anon, tmp_path):
    import json
    records = [record("x", native_id=str(i)) for i in range(20)]
    a = anon.audit(records, tmp_path / "a" / "audit", n=5, seed=9)
    b = anon.audit(list(reversed(records)), tmp_path / "b" / "audit", n=5, seed=9)
    assert a.read_text() == b.read_text()


def test_audit_leaves_out_records_held_back(directory, shifts, tmp_path):
    class FailsOnSmith:
        def find(self, text, hints):
            if "Smith" in text:
                raise TimeoutError
            return []
    anon = Pass1Anonymizer(directory, shifts, model=FailsOnSmith())
    path = anon.audit([record("Smith", native_id="1"), record("ok", native_id="2")], tmp_path / "audit")
    assert [l for l in path.read_text().splitlines() if '"native_id": "2"' in l]
    assert len(path.read_text().splitlines()) == 1
