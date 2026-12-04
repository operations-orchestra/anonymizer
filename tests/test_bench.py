"""Step 27: measure every setup from scratch (Q67). Synthetic people and texts only.

Box 1: the harness runs one input (a text with its people on shift, roles and word list, or a
whole record against a shift list) through one setup, and records the output, the time, the
Pass 1 hints and the referee calls.
"""
from __future__ import annotations

import json
import re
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
    assert r.held_back and r.outputs == () and r.error == "Pass2Unavailable: Pass 2 failed (RuntimeError); record held back <- RuntimeError"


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


# --- box 2: the input sets ----------------------------------------------------------------------

from anonymizer import bench, bench_slides, toy as toy_mod             # noqa: E402
from anonymizer.probe import load_probe_set                            # noqa: E402
from anonymizer.span_probe import load_span_set                        # noqa: E402


@pytest.mark.parametrize("output, expected, ok", [
    ("Asked [person].", "Asked [person].", True),
    ("Asked [person]!", "Asked [person].", False),
    ("Asked Mr. [person] about it.", "Asked {{Mr. [person]|[person]}} about it.", True),
    ("Asked [person] about it.", "Asked {{Mr. [person]|[person]}} about it.", True),
    ("Asked Mr. H. about it.", "Asked {{Mr. [person]|[person]}} about it.", False),
    ('ok {"by": "[person]"}', 'ok {"by": "[person]"}', True),
])
def test_an_expected_output_may_accept_alternatives(output, expected, ok):
    assert bench.matches_expected(output, expected) is ok


def test_the_hint_probe_set_becomes_one_input_per_entry(fixture_path):
    entries = load_probe_set(fixture_path("hint_probe.example.yaml"))
    inputs = bench.hint_inputs(fixture_path("hint_probe.example.yaml"))
    assert len(inputs) == len(entries)
    for e, i in zip(entries, inputs):
        assert i.group == e.group and i.note == e.split
        assert [(i.text[t.start:t.end], t.label) for t in i.targets if t.label != "role"] == \
            ([] if e.label == "ambiguous" else [(e.word, e.label)])
        assert i.people[0].id == 1 and i.roles[1] == ("Shift leader",) and i.words is None


ROLE_TOKEN = re.compile(r"\[(?:Shift leader|DQM shifter|Technical shifter|person|email)\]")


@pytest.mark.parametrize("which", ["hint", "span"])
def test_each_role_token_of_a_probe_sentence_is_put_back_as_a_name_pass_1_replaces(fixture_path, which):
    """The probe sentences are Pass 1's output: a role token stands for a name Pass 1 replaced.
    The bench puts a name back for it, of someone on shift with that role, so Pass 1 writes the
    token again and Pass 2's clipping protects it (Q38), as in the pipeline."""
    load = {"hint": (load_probe_set, "hint_probe.example.yaml", lambda e: e.sentence),
            "span": (load_span_set, "span_probe.example.yaml", lambda e: e.text)}[which]
    entries = load[0](fixture_path(load[1]))
    inputs = getattr(bench, f"{which}_inputs")(fixture_path(load[1]))
    put_back = 0
    for e, i in zip(entries, inputs):
        original = load[2](e)
        assert not ROLE_TOKEN.search(i.text), i.text
        if ROLE_TOKEN.search(original):
            put_back += 1
            out = run_text(i, bench_setup("pass1")).outputs[0]
            assert ROLE_TOKEN.findall(out) == ROLE_TOKEN.findall(original), (original, out)
    assert put_back >= 5


def test_a_hint_that_is_not_a_name_form_is_the_candidates_nickname(fixture_path):
    hb = next(i for i in bench.hint_inputs(fixture_path("hint_probe.example.yaml")) if i.group == "hb")
    assert hb.people[0].nicknames == ("HB",)
    will = next(i for i in bench.hint_inputs(fixture_path("hint_probe.example.yaml")) if "Will" in i.text)
    assert will.people[0].nicknames == ()


def test_pass_1_makes_the_hint_of_every_hint_probe_entry_but_three_kinds(fixture_path):
    """The people on shift are built so Pass 1 makes the entry's hint. Three kinds Pass 1 decides
    alone: a short lower-case name (``pat``, matched only as written: left), ``Turner`` (not in the
    word lists: replaced) and a capitalised name before a number (``Mark 1``, Q60 b: left)."""
    p = bench_setup("pass1")
    alone = set()
    for i in bench.hint_inputs(fixture_path("hint_probe.example.yaml")):
        if run_text(i, p).hints == 0:
            alone.add(i.people[0].nicknames[0] if i.people[0].nicknames else
                      next(w for w in (i.people[0].givenname, i.people[0].familyname) if w.lower() in i.text.lower()))
    assert alone == {"Pat", "Turner", "Mark"}


def test_the_span_probe_set_has_only_its_role_tokens_people_on_shift(fixture_path):
    entries = load_span_set(fixture_path("span_probe.example.yaml"))
    inputs = bench.span_inputs(fixture_path("span_probe.example.yaml"))
    assert len(inputs) == len(entries)
    for e, i in zip(entries, inputs):
        if not ROLE_TOKEN.search(e.text):
            assert i.people == () and i.text == e.text
        assert [(i.text[t.start:t.end], t.label, t.name) for t in i.targets if t.label != "role"] == \
            [(e.text[a:b], label, name) for a, b, label, name in e.targets]


def test_pass_1_alone_catches_no_span_probe_person(fixture_path):
    for i in bench.span_inputs(fixture_path("span_probe.example.yaml")):
        r = run_text(i, bench_setup("pass1"))
        assert not any(a <= t.start and t.end <= b for a, b in r.strings[0].replaced for t in i.targets
                       if t.label == "person"), i.text


@pytest.fixture(scope="module")
def slides(directory, shifts):
    return bench_slides.slide_inputs(directory, shifts)


def test_every_slide_row_has_a_right_output_per_text(slides):
    assert len(slides) >= 60
    assert len({i.id for i in slides}) == len(slides)
    for i in slides:
        n = 1 + len(i.more) if i.record is None else 1 + bool(i.record.fields)
        assert len(i.expected) == n, i.id


@pytest.mark.parametrize("row", ["1.1", "1.2", "1.3", "2.3", "3.1", "6.3", "7.4", "9.7", "10.1", "9.6"])
def test_pass_1_alone_gets_the_rows_it_is_responsible_for(slides, row):
    i = next(s for s in slides if s.id == row)
    r = run_text(i, bench_setup("pass1"))
    assert all(bench.matches_expected(o, e) for o, e in zip(r.outputs, i.expected)), r.outputs


@pytest.mark.parametrize("row", ["1.4", "1.5", "5.1", "8.2", "K.1"])
def test_pass_1_alone_misses_the_rows_left_to_pass_2(slides, row):
    i = next(s for s in slides if s.id == row)
    r = run_text(i, bench_setup("pass1"))
    assert not all(bench.matches_expected(o, e) for o, e in zip(r.outputs, i.expected))


TOY = [("1", EVENING, "Mark confirmed. Thanks to Mohammad for checking.", ["Mark", "Mohammad"], {}),
       ("2", EVENING, "ok", [], {"by": "Mohammad"})]


@pytest.fixture
def toy_set(tmp_path, fixture_path):
    import shutil
    raw = tmp_path / "source" / "raw_text"
    raw.mkdir(parents=True)
    lines, marks = [], []
    for nid, t, text, marked, fields in TOY:
        lines.append({"source": "elog", "native_id": nid, "t_event": t, "t_recorded": t, "fields": fields,
                      "text": text, "author": None, "parts": [], "attachments": []})
        marks.append({"native_id": nid, "source": "elog", "marked": marked})
        if fields:
            marks.append({"native_id": nid, "source": "elog", "path": "/fields/by", "marked": ["Mohammad"]})
    (raw / "records.jsonl").write_text("".join(json.dumps(l) + "\n" for l in lines))
    (tmp_path / "marks.jsonl").write_text("".join(json.dumps(m) + "\n" for m in marks))
    shutil.copytree(fixture_path("shiftlist.example"), tmp_path / "source" / "shiftlist.example")
    return tmp_path


def test_a_toy_set_becomes_one_record_input_per_record_with_its_marks(toy_set, fixture_path):
    inputs = bench.toy_inputs(toy_set, fixture_path("people.example.yaml"), fixture_path("people.overlay.example.yaml"))
    assert [i.id for i in inputs] == ["elog/1", "elog/2"]
    assert inputs[0].marks == {"/text": ("Mark", "Mohammad")}
    assert inputs[1].marks == {"/text": (), "/fields/by": ("Mohammad",)}
    r = run_text(inputs[1], bench_setup("pass1"))
    assert r.outputs[1] == json.dumps({"by": "[DQM shifter]"})


CAPTURED_TEST = '''
from anonymizer.anonymizer import Pass1Anonymizer
from anonymizer.matcher import match
from anonymizer.model import StubModel
from anonymizer.people import Person
from anonymizer.referee import FixedReferee
from anonymizer.replace import pass1
from anonymizer.variants import variants

WILL = Person(id=7, familyname="Turner", givenname="Will")

class D:
    def get(self, i):
        return WILL

def test_matcher_only():
    m = match("Asked Will.", variants([WILL], frozenset({"will"})), frozenset({"will"}))
    assert m.replaced

def test_pass1():
    vs = variants([WILL])
    r = pass1("Will ran.", match("Will ran.", vs), {7: ("Shift leader",)})
    assert r.text == "Will ran."

def test_facade():
    a = Pass1Anonymizer(D(), None, StubModel(), FixedReferee("person"), words=frozenset({"will"}))
    from anonymizer.anonymizer import _Counts
    out, _ = a._rewrite("Will ran.", a._variants([7]), {7: ("Shift leader",)}, _Counts())
    assert out == "[Shift leader] ran."

def test_hand_made_variants():
    vs = [v for v in variants([WILL])]
    assert match("Asked Will.", vs).replaced

def test_failing():
    match("Asked Will.", variants([WILL]))
    assert False
'''


def test_the_capture_plugin_records_each_text_with_its_context(pytester):
    pytester.makepyfile(test_captured=CAPTURED_TEST)
    out = pytester.path / "capture.jsonl"
    pytester.runpytest_subprocess("-p", "anonymizer.bench_capture", f"--bench-capture={out}", "-p", "no:cacheprovider")
    caps = [json.loads(l) for l in out.read_text().splitlines()]
    by = {c["test"].split("::")[1]: c for c in caps}
    assert set(by) == {"test_matcher_only", "test_pass1", "test_facade", "test_hand_made_variants"}
    assert by["test_matcher_only"]["kind"] == "match" and by["test_matcher_only"]["words"] == ["will"]
    assert by["test_matcher_only"]["expected"] is None
    assert by["test_pass1"]["kind"] == "pass1" and by["test_pass1"]["roles"] == {"7": ["Shift leader"]}
    assert by["test_pass1"]["words"] == "default" and by["test_pass1"]["expected"] == "Will ran."
    assert by["test_facade"]["kind"] == "facade" and by["test_facade"]["expected"] == "[Shift leader] ran."
    assert by["test_facade"]["setup"] == "StubModel+FixedReferee:person"
    assert by["test_facade"]["people"][0]["givenname"] == "Will"
    assert by["test_hand_made_variants"]["people"] is None


def test_captured_texts_become_inputs_once_each(tmp_path):
    will = {"id": 7, "familyname": "Turner", "givenname": "Will", "emails": [], "logins": [], "nicknames": [],
            "spellings": [], "aliases": []}
    lines = [
        {"test": "a", "kind": "pass1", "text": "Will ran.", "people": [will], "roles": {"7": ["Shift leader"]},
         "words": "default", "expected": "Will ran.", "setup": None},
        {"test": "b", "kind": "pass1", "text": "Will ran.", "people": [will], "roles": {"7": ["Shift leader"]},
         "words": "default", "expected": "Will ran.", "setup": None},
        {"test": "c", "kind": "facade", "text": "Will ran.", "people": [will], "roles": {"7": ["Shift leader"]},
         "words": ["will"], "expected": "[Shift leader] ran.", "setup": "StubModel+FixedReferee:person"},
        {"test": "d", "kind": "match", "text": "Asked Will.", "people": None, "roles": None, "words": "default",
         "expected": None, "setup": None},
    ]
    path = tmp_path / "c.jsonl"
    path.write_text("".join(json.dumps(l) + "\n" for l in lines))
    inputs = bench.suite_inputs(path)
    assert [(i.text, i.words, i.expected, i.group) for i in inputs] == [
        ("Will ran.", None, ("Will ran.",), "pass1"),
        ("Will ran.", frozenset({"will"}), ("[Shift leader] ran.",), "facade StubModel+FixedReferee:person")]
    assert inputs[0].roles == {7: ("Shift leader",)} and inputs[0].people[0].givenname == "Will"


# --- box 3: scores per input set and per setup ----------------------------------------------------

from anonymizer.audit import TracedString                               # noqa: E402


def result(item, outputs, stretches, *, hints=0, calls=0, seconds=0.01, error=None, paths=None):
    paths = paths or ["/text"] * len(outputs)
    raws = [item.text, *item.more] if item.record is None else [item.text]
    strings = tuple(TracedString(p, raw, o, tuple(st)) for p, raw, o, st in zip(paths, raws, outputs, stretches))
    return bench.TextResult(item, "x", tuple(outputs) if error is None else (),
                            strings if error is None else (), seconds, hints, calls, error)


def T(text, **kw):
    return BenchText("unit", text[:8], text, **kw)


def test_people_caught_words_kept_and_extra_replacements_from_the_targets():
    item = T("Smith met Mark 1 at P5.", targets=(bench.Target(0, 5, "person", "Smith"),
                                                 bench.Target(10, 16, "word", "Mark 1")))
    caught = result(item, ["[person] met Mark 1 at P5."], [[(0, 5)]])
    over = result(item, ["[person] met [person] 1 at [person]."], [[(0, 5), (10, 14), (20, 22)]])
    s = bench.score([caught])
    assert (s["people"], s["words"], s["extra"], s["rows"]) == ([1, 1], [1, 1], 0, [1, 1])
    s = bench.score([over])
    assert (s["people"], s["words"], s["extra"], s["rows"]) == ([1, 1], [0, 1], 1, [0, 1])


def test_rows_right_against_the_expected_outputs():
    item = T("Asked Mr. H.", expected=("Asked {{Mr. [person]|[person]}}.",))
    assert bench.score([result(item, ["Asked [person]."], [[(6, 12)]])])["rows"] == [1, 1]
    assert bench.score([result(item, ["Asked Mr. H."], [[]])])["rows"] == [0, 1]
    assert bench.score([result(T("no pin"), ["no pin"], [[]])])["rows"] == [0, 0]


def test_a_held_back_input_is_counted_and_never_right():
    item = T("Smith ran.", targets=(bench.Target(0, 5, "person", "Smith"),), expected=("[person] ran.",))
    s = bench.score([result(item, [], [], error="Pass2Unavailable")])
    assert s["held_back"] == 1 and s["rows"] == [0, 1] and s["people"] == [0, 0]


def test_hints_referee_calls_and_time_per_text():
    a = result(T("one"), ["one"], [[]], hints=2, calls=1, seconds=0.1)
    b = result(T("two"), ["two"], [[]], hints=0, calls=0, seconds=0.3)
    s = bench.score([a, b])
    assert (s["texts"], s["hints"], s["referee_calls"]) == (2, 2, 1)
    assert s["hints_per_text"] == 1.0 and s["calls_per_text"] == 0.5
    assert s["ms_median"] == pytest.approx(200) and s["ms_max"] == pytest.approx(300)


def test_the_toy_set_gives_audit_recall_and_over_redaction():
    raw = "Mark confirmed. Thanks to Mohammad for checking."
    item = BenchText("toy", "elog/1", raw, marks={"/text": ("Mark", "Mohammad")}, record=object())
    r = result(item, ["Mark confirmed. Thanks to [DQM shifter] for [person]."], [[(26, 34), (39, 47)]])
    s = bench.score([r])
    assert (s["marked"], s["covered"], s["replacements"], s["wrong"]) == (2, 1, 2, 1)
    assert s["recall"] == 0.5 and s["over_redaction"] == 0.5
    assert s["rows"] == [0, 1]


def test_scores_per_group_per_half_and_over_all():
    a = result(T("a", group="g1", note="tune", targets=(bench.Target(0, 1, "person", "a"),)), ["[person]"], [[(0, 1)]])
    b = result(T("b", group="g2", note="held-out", targets=(bench.Target(0, 1, "person", "b"),)), ["b"], [[]])
    s = bench.summarise([a, b])
    assert s["g1"]["people"] == [1, 1] and s["g2"]["people"] == [0, 1]
    assert s["tune"]["people"] == [1, 1] and s["held-out"]["people"] == [0, 1]
    assert s["all"]["people"] == [1, 2]


def test_the_report_has_one_row_per_setup():
    a = result(T("a", targets=(bench.Target(0, 1, "person", "a"),)), ["[person]"], [[(0, 1)]])
    text = bench.format_set("unit", {"pass1": bench.summarise([a]), "trf": bench.summarise([a])})
    lines = text.splitlines()
    assert lines[0].startswith("== unit") and any(l.startswith("pass1") for l in lines)
    assert any(l.startswith("trf") for l in lines)


def test_main_runs_pass_1_over_the_slides_and_the_probe_sets(tmp_path, capsys):
    out = tmp_path / "bench.json"
    assert bench.main(["run", "--setup", "pass1", "--slides", "--hint", "--span", "--json", str(out)]) == 0
    printed = capsys.readouterr().out
    assert "== slides" in printed and "== hint" in printed and "== span" in printed
    report = json.loads(out.read_text())
    assert set(report["summary"]) == {"slides", "hint", "span"}
    assert report["summary"]["slides"]["pass1"]["all"]["rows"][1] >= 60
    row = report["results"]["slides"][0]
    assert {"id", "group", "inputs", "expected", "outputs"} <= set(row) and "pass1" in row["outputs"]


def test_main_refuses_an_unknown_setup(capsys):
    with pytest.raises(SystemExit):
        bench.main(["run", "--setup", "gpt", "--slides"])


def test_misses_name_marks_only_for_inputs_that_have_marks():
    item = T("Asked Smith.", expected=("Asked Smith.",))
    lines = bench.misses(result(item, ["Asked [person]."], [[(6, 11)]]))
    assert lines == ["got 'Asked [person].', expected 'Asked Smith.'"]


def test_a_put_back_name_is_neither_scored_nor_extra(fixture_path):
    """Pass 1 replaces the names put back for role tokens; that is neither a person caught nor an
    extra replacement."""
    inputs = bench.span_inputs(fixture_path("span_probe.example.yaml"))
    s = bench.score([run_text(i, bench_setup("pass1")) for i in inputs])
    assert s["extra"] == 0 and s["people"] == [0, 45] and s["words"] == [45, 45]


def test_the_llama_finder_alias_is_gone_with_the_rescoring_script():
    """``finder.LlamaFinder`` was kept only for ``docs/rescore_examples.py``, which the benchmark
    replaces (feature debt, step 23)."""
    from anonymizer import finder
    assert not hasattr(finder, "LlamaFinder")
