"""Step 10 (Facade): ``Pass1Anonymizer.anonymize`` from a raw record to an ``Anonymized`` one.

Synthetic people and shifts only: ``fixtures/people.example.yaml``, its overlay and
``fixtures/shiftlist.example/`` and ``fixtures/oncall.example/``. Times are local Europe/Zurich (UTC+1 in March 2040).
"""
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from adapters.base import RawRecord

from anonymizer import Pass2Unavailable
from anonymizer.anonymizer import Pass1Anonymizer
from anonymizer.referee import FixedReferee
from anonymizer.model import StubModel
from anonymizer.people import YamlPeopleDirectory
from anonymizer.shiftlist import ShiftList
from anonymizer.types import Span

KEEP = FixedReferee("word")   # leaves every hint no finder span confirms

ZURICH = ZoneInfo("Europe/Zurich")
MORNING = int(datetime(2040, 3, 1, 10, 0, tzinfo=ZURICH).timestamp())   # Jane, Li Hua
EVENING = int(datetime(2040, 3, 1, 18, 0, tzinfo=ZURICH).timestamp())   # Mohammad, Mark
GAP = int(datetime(2040, 3, 2, 3, 0, tzinfo=ZURICH).timestamp())        # nobody on shift (Ingrid on call)


@pytest.fixture(scope="module")
def directory(fixture_path):
    return YamlPeopleDirectory(fixture_path("people.example.yaml"),
                               fixture_path("people.overlay.example.yaml"))


@pytest.fixture(scope="module")
def shifts(directory, fixture_path):
    return ShiftList.load(directory, fixture_path("shiftlist.example"), fixture_path("oncall.example"))


@pytest.fixture
def anon(directory, shifts):
    return Pass1Anonymizer(directory, shifts, StubModel(), referee=KEEP)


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
    anon = Pass1Anonymizer(directory, shifts, model=model, referee=KEEP)
    a = anon.anonymize(record("Jane Doe and Smith checked HBP02."))
    assert model.read == ["[DQM shifter/DCS shifter] and Smith checked HBP02."]
    assert a.record.text == "[DQM shifter/DCS shifter] and [person] checked HBP02."
    assert (a.replaced, a.removed, a.found_by_model) == (1, 1, 1)


def test_pass2_runs_on_every_field_string(directory, shifts):
    model = FakeModel("Smith")
    anon = Pass1Anonymizer(directory, shifts, model=model, referee=KEEP)
    a = anon.anonymize(record("ok", fields={"by": "Smith", "n": 3}))
    assert sorted(model.read) == ["Smith", "ok"]
    assert a.record.fields == {"by": "[person]", "n": 3}


def test_pass2_failure_holds_the_record_back(directory, shifts):
    anon = Pass1Anonymizer(directory, shifts, model=BrokenModel(), referee=KEEP)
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
    # Ingrid Solberg (678901) is on call all week, so she is in every crew (Q24).
    assert builds == [frozenset({123456, 234567, 678901}), frozenset({345678, 567890, 678901})]


def test_the_cache_is_bounded(directory, shifts, builds):
    anon = Pass1Anonymizer(directory, shifts, StubModel(), cache_size=1, referee=KEEP)
    for t in (MORNING, EVENING, MORNING):
        anon.anonymize(record("x", t_event=t, t_recorded=t))
    assert len(builds) == 3


# --- box 3: the trace counts the hints Pass 2 left unresolved, for the audit sample ---

def test_trace_counts_unresolved_hints(directory, shifts):
    text = "The tracker tripped. Mark the run bad."          # Mark at a sentence start: a hint
    t = Pass1Anonymizer(directory, shifts, StubModel(), referee=KEEP).trace(record(text, t_event=EVENING, t_recorded=EVENING))
    assert t.unresolved_hints == 1 and t.raw.text == text
    assert t.anonymized.record.text == text


def test_a_hint_pass2_covers_is_resolved(directory, shifts):
    anon = Pass1Anonymizer(directory, shifts, model=FakeModel("Mark"), referee=KEEP)
    t = anon.trace(record("The tracker tripped. Mark the run bad.", t_event=EVENING, t_recorded=EVENING))
    assert t.unresolved_hints == 0
    assert t.anonymized.record.text == "The tracker tripped. [Shift leader] the run bad."   # Q37


# --- box 5: the trace gives every replaced stretch in raw-text offsets, Pass 2's too ---

def test_trace_maps_pass2_spans_back_to_the_raw_text(directory, shifts):
    text = "Jane Doe and Smith checked HBP02."
    t = Pass1Anonymizer(directory, shifts, model=FakeModel("Smith"), referee=KEEP).trace(record(text))
    assert [text[a:b] for a, b in t.replaced] == ["Jane Doe", "Smith"]


def test_a_pass2_span_over_a_token_is_clipped_before_it_is_mapped_back(directory, shifts):
    text = "Jane Doe and Smith checked HBP02."
    t = Pass1Anonymizer(directory, shifts, model=FakeModel("shifter] and Smith"), referee=KEEP).trace(record(text))
    assert t.anonymized.record.text == "[DQM shifter/DCS shifter] [person] checked HBP02."
    assert [text[a:b] for a, b in t.replaced] == ["Jane Doe", "and Smith"]


def test_trace_gives_each_field_string_its_path_and_stretches(directory, shifts):
    fields = {"shift": {"checks": [{"by": "Jane Doe"}, "ok"]}, "run": 7, "note": "jdoe paged Smith"}
    t = Pass1Anonymizer(directory, shifts, model=FakeModel("Smith"), referee=KEEP).trace(record("HB.", fields=fields))
    got = {s.path: (s.anonymized, [s.raw[a:b] for a, b in s.replaced]) for s in t.fields}
    assert got == {"/fields/shift/checks/0/by": ("[DQM shifter/DCS shifter]", ["Jane Doe"]),
                   "/fields/shift/checks/1": ("ok", []),
                   "/fields/note": ("[DQM shifter/DCS shifter] paged [person]", ["jdoe", "Smith"])}
    assert t.anonymized.record.fields["shift"]["checks"][0]["by"] == "[DQM shifter/DCS shifter]"


def test_a_field_key_is_escaped_in_its_path(directory, shifts):
    t = Pass1Anonymizer(directory, shifts, StubModel(), referee=KEEP).trace(record(fields={"a/b": {"c~d": "x"}}))
    assert [s.path for s in t.fields] == ["/fields/a~1b/c~0d"]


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
    anon = Pass1Anonymizer(directory, shifts, model=FailsOnSmith(), referee=KEEP)
    path = anon.audit([record("Smith", native_id="1"), record("ok", native_id="2")], tmp_path / "audit")
    assert [l for l in path.read_text().splitlines() if '"native_id": "2"' in l]
    assert len(path.read_text().splitlines()) == 1


# --- box 8: synthetic records end to end, with the default word lists, and the counts ---

def test_synthetic_records_end_to_end(directory, shifts, tmp_path):
    import json
    from anonymizer.audit import score
    anon = Pass1Anonymizer(directory, shifts, StubModel(), referee=KEEP)        # stub Pass 2, tracked word lists
    records = [
        record("Jane Doe and Li Hua Yu checked HBP02; cc jdoe@example.org.", native_id="1",
               author="jdoe", fields={"shifter": "Li Hua Yu", "runs": [1, 2]}),
        record("Called Mark about the tracker. Mohammad's plots look fine.", native_id="2",
               t_event=EVENING, t_recorded=EVENING, author="Mark Ellis"),
        record("The tracker tripped. Mark the run bad.", native_id="3",
               t_event=EVENING, t_recorded=EVENING, source="downtime"),
        record("Pieter van der Berg took over from Li Hua Yu.", native_id="4",
               t_event=int(datetime(2040, 3, 2, 8, 0, tzinfo=ZURICH).timestamp()),
               t_recorded=int(datetime(2040, 3, 2, 8, 0, tzinfo=ZURICH).timestamp())),
        record("Jane Doe paged nobody.", native_id="5", t_event=GAP, t_recorded=GAP, source="downtime"),
    ]
    out = [anon.anonymize(r) for r in records]

    assert out[0].record.text == "[DQM shifter/DCS shifter] and [HCAL DOC] checked HBP02; cc [email]."
    assert out[0].record.fields == {"shifter": "[HCAL DOC]", "runs": [1, 2]}
    assert (out[0].author_role, out[0].replaced, out[0].removed) == ("DQM shifter/DCS shifter", 3, 1)

    assert out[1].record.text == "Called [Shift leader] about the tracker. [DQM shifter]'s plots look fine."
    assert (out[1].author_role, out[1].replaced, out[1].removed) == ("Shift leader", 2, 0)

    assert out[2].record.text == "The tracker tripped. Mark the run bad."   # a hint, left to Pass 2
    assert (out[2].replaced, out[2].removed) == (0, 0)

    assert out[3].record.text == "[DQM shifter] took over from [Run coordinator]."
    assert out[3].replaced == 2

    assert out[4].record.text == "Jane Doe paged nobody."                   # nobody on shift
    assert (out[4].author_role, out[4].replaced, out[4].removed) == (None, 0, 0)

    assert all(a.record.author is None and a.found_by_model == 0 for a in out)

    # Q20: marks written as the generator will write them, then scored unchanged.
    path = anon.audit(records, tmp_path / "audit", n=200, seed=0)
    marks = {"1": ["Jane Doe", "Li Hua Yu"], "2": ["Mark", "Mohammad"], "3": ["Mark"],
             "4": ["Pieter van der Berg", "Li Hua Yu"], "5": ["Jane Doe"]}
    entries = [json.loads(l) for l in path.read_text(encoding="utf-8").splitlines()]
    field_marks = {("1", "/fields/shifter"): ["Li Hua Yu"]}                  # step 26: fields are audited
    assert [(e["native_id"], e["path"]) for e in entries if e["path"] != "/text"] == list(field_marks)
    for e in entries:
        e["marked"] = marks[e["native_id"]] if e["path"] == "/text" else field_marks[e["native_id"], e["path"]]
    path.write_text("".join(json.dumps(e, ensure_ascii=False) + "\n" for e in entries), encoding="utf-8")
    s = score(tmp_path / "audit")
    assert (s.records, s.strings, s.marked, s.covered) == (5, 6, 9, 7)      # Mark in 3, Jane Doe in 5 missed
    assert (s.replacements, s.wrong) == (8, 0)                         # 7 names and 1 e-mail


# --- step 13, box 8: on-call experts are matched like people on shift (Q24) ---
# oncall.example: Ingrid Solberg is HCAL on-call 2040-02-27 09:00 to 2040-03-05 09:00, Pieter
# from then to 2040-03-12 09:00; nobody is on call in the week of 2040-03-12 (the gap).

ONCALL_GAP = int(datetime(2040, 3, 15, 12, 0, tzinfo=ZURICH).timestamp())   # nobody on shift or call


@pytest.mark.parametrize("t_event, t_recorded", [(MORNING, ONCALL_GAP), (ONCALL_GAP, MORNING)],
                         ids=["at t_event", "at t_recorded"])
def test_the_oncall_only_person_becomes_their_oncall_role(anon, t_event, t_recorded):
    a = anon.anonymize(record("Paged Ingrid Solberg (isolberg).", t_event=t_event, t_recorded=t_recorded))
    assert a.record.text == "Paged [HCAL on-call] ([HCAL on-call])."


def test_the_oncall_author_role_uses_t_recorded_only(anon):
    assert anon.anonymize(record("x", t_event=ONCALL_GAP, t_recorded=MORNING, author="isolberg")).author_role \
        == "HCAL on-call"
    assert anon.anonymize(record("x", t_event=MORNING, t_recorded=ONCALL_GAP, author="isolberg")).author_role \
        is None


def test_nobody_on_call_in_the_gap_leaves_the_name(anon):
    a = anon.anonymize(record("Paged Ingrid Solberg.", t_event=ONCALL_GAP, t_recorded=ONCALL_GAP))
    assert a.record.text == "Paged Ingrid Solberg."


def test_on_shift_and_on_call_at_once_gets_the_union(directory, fixture_path, tmp_path):
    # Jane on call for the week as well as on the morning shift: one token with both roles.
    (tmp_path / "w.yaml").write_text("start: 2040-02-27T09:00\nend: 2040-03-05T09:00\ntimezone: Europe/Zurich\n"
                                     "crew:\n  - roles: [DAQ on-call]\n    people: [123456]\n")
    anon = Pass1Anonymizer(directory, ShiftList.load(directory, fixture_path("shiftlist.example"), tmp_path), StubModel(), referee=KEEP)
    a = anon.anonymize(record("Jane Doe paged.", author="jdoe"))
    assert a.record.text == "[DAQ on-call/DQM shifter/DCS shifter] paged."
    assert a.author_role == "DAQ on-call/DQM shifter/DCS shifter"


# --- step 16: Pass 2 combined with Pass 1 (Q36–Q38) --------------------------------------------

def test_a_name_beside_a_token_is_replaced_and_the_token_kept(directory, shifts):
    # Mark Ellis is not on shift in the morning; Jane Doe is.
    anon = Pass1Anonymizer(directory, shifts, model=FakeModel("Mark [DQM shifter/DCS shifter]"), referee=KEEP)
    a = anon.anonymize(record("Mark Jane Doe called."))
    assert a.record.text == "[person] [DQM shifter/DCS shifter] called."
    assert (a.replaced, a.removed, a.found_by_model) == (1, 1, 1)


def test_mark_beside_his_misspelt_family_name_is_replaced_whole_by_pass_1(directory, shifts):
    # "Mark Elils": the typo is a fuzzy hit and Mark at the sentence start a hint of the same
    # person, so Pass 1 joins them (step 24): one token, nothing left to Pass 2.
    model = FakeModel("Mark")
    anon = Pass1Anonymizer(directory, shifts, model=model, referee=KEEP)
    t = anon.trace(record("Mark Elils confirmed.", t_event=EVENING, t_recorded=EVENING))
    assert t.anonymized.record.text == "[Shift leader] confirmed."
    assert model.read == ["[Shift leader] confirmed."]
    assert t.unresolved_hints == 0
    assert (t.anonymized.replaced, t.anonymized.removed, t.anonymized.found_by_model) == (1, 0, 0)


def test_a_span_entirely_inside_a_token_changes_nothing_and_counts_nothing(directory, shifts):
    anon = Pass1Anonymizer(directory, shifts, model=FakeModel("DQM shifter"), referee=KEEP)
    a = anon.anonymize(record("Jane Doe called."))
    assert a.record.text == "[DQM shifter/DCS shifter] called."
    assert (a.replaced, a.removed, a.found_by_model) == (1, 0, 0)


def test_a_hint_resolved_to_a_role_counts_as_replaced(directory, shifts):
    anon = Pass1Anonymizer(directory, shifts, model=FakeModel("Mark"), referee=KEEP)
    a = anon.anonymize(record("The tracker tripped. Mark the run bad.", t_event=EVENING, t_recorded=EVENING))
    assert a.record.text == "The tracker tripped. [Shift leader] the run bad."
    assert (a.replaced, a.removed, a.found_by_model) == (1, 0, 1)


def test_a_hint_no_span_overlaps_is_left_and_counted(directory, shifts):
    anon = Pass1Anonymizer(directory, shifts, model=FakeModel("Smith"), referee=KEEP)
    t = anon.trace(record("The tracker tripped. Mark the run bad. Smith agreed.", t_event=EVENING, t_recorded=EVENING))
    assert t.anonymized.record.text == "The tracker tripped. Mark the run bad. [person] agreed."
    assert t.unresolved_hints == 1
    assert (t.anonymized.replaced, t.anonymized.removed, t.anonymized.found_by_model) == (0, 1, 1)


def test_counters_after_clipping_count_each_name_once(directory, shifts):
    anon = Pass1Anonymizer(directory, shifts, model=FakeModel("shifter] and Smith"), referee=KEEP)
    a = anon.anonymize(record("Jane Doe and Smith checked HBP02."))
    assert a.record.text == "[DQM shifter/DCS shifter] [person] checked HBP02."
    assert (a.replaced, a.removed, a.found_by_model) == (1, 1, 1)
