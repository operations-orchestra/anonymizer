"""Step 11 (Toy experiment): ``anonymizer.toy`` runs the audit on a synthetic toy set.

A toy set is what ``orchestra synth --people`` writes: ``source/raw_text/records.jsonl``,
``source/shiftlist.example/`` and ``marks.jsonl`` (Q20). It has no on-call list: ``toy`` copies
the tracked ``oncall.example/`` into ``source/oncall.example/`` (step 13, Q31). Here it is built by hand from the
synthetic fixtures, so the expected numbers are known. Times are local Europe/Zurich.
"""
import json
import shutil
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from anonymizer import toy

ZURICH = ZoneInfo("Europe/Zurich")
MORNING = int(datetime(2040, 3, 1, 10, 0, tzinfo=ZURICH).timestamp())   # Jane, Li Hua
EVENING = int(datetime(2040, 3, 1, 18, 0, tzinfo=ZURICH).timestamp())   # Mohammad, Mark

RECORDS = [  # (native_id, t, text, marked)
    ("1", MORNING, "Called Jane Doe about HBP02.", ["Jane Doe"]),                         # replaced
    ("2", EVENING, "Mark confirmed. Thanks to Mohammad for checking.", ["Mark", "Mohammad"]),  # Mark: a hint
    ("3", MORNING, "Asked Pieter van der Berg.", ["Pieter van der Berg"]),                # not on shift
    ("4", MORNING, "Ask Li Hua Yu.", []),                                                 # left unmarked
]


@pytest.fixture
def toy_set(tmp_path, fixture_path):
    raw = tmp_path / "source" / "raw_text"
    raw.mkdir(parents=True)
    lines, marks = [], []
    for nid, t, text, marked in RECORDS:
        lines.append({"source": "elog", "native_id": nid, "t_event": t, "t_recorded": t, "fields": {},
                      "text": text, "author": "jdoe", "parts": [], "attachments": []})
        marks.append({"native_id": nid, "source": "elog", "marked": marked, "wrongly_replaced": []})
    (raw / "records.jsonl").write_text("".join(json.dumps(l) + "\n" for l in lines))
    (tmp_path / "marks.jsonl").write_text("".join(json.dumps(m) + "\n" for m in marks))
    shutil.copytree(fixture_path("shiftlist.example"), tmp_path / "source" / "shiftlist.example")
    return tmp_path


@pytest.fixture
def people(fixture_path):
    return fixture_path("people.example.yaml"), fixture_path("people.overlay.example.yaml")


# --- box 3: audit() on the toy set: recall and over-redaction ---

def test_records_load_as_raw_records(toy_set):
    records = toy.load_records(toy_set / toy.RECORDS_FILE)
    assert [r.native_id for r in records] == ["1", "2", "3", "4"]
    assert records[0].text == "Called Jane Doe about HBP02." and records[0].author == "jdoe"


def test_marks_fill_the_sample_and_unmarked_replacements_count_as_wrong(toy_set, people):
    score = toy.run(toy_set, *people, model="stub")
    entries = {e["native_id"]: e for e in map(json.loads, (toy_set / "audit" / "sample.jsonl").read_text().splitlines())}
    assert entries["2"]["marked"] == ["Mark", "Mohammad"]
    assert entries["4"]["wrongly_replaced"] == ["Li Hua Yu"]
    assert entries["1"]["wrongly_replaced"] == []
    assert (score.records, score.marked, score.covered) == (4, 4, 2)      # Mark (a hint) and Pieter missed
    assert (score.replacements, score.wrong) == (3, 1)


def test_a_sampled_record_without_marks_stops_scoring(toy_set, people):
    marks = (toy_set / "marks.jsonl").read_text().splitlines()
    (toy_set / "marks.jsonl").write_text("\n".join(marks[:-1]) + "\n")
    with pytest.raises(ValueError, match="no marks"):
        toy.run(toy_set, *people, model="stub")


def test_a_second_run_needs_force(toy_set, people):
    toy.run(toy_set, *people, model="stub")
    with pytest.raises(FileExistsError):
        toy.run(toy_set, *people, model="stub")
    assert toy.run(toy_set, *people, force=True, model="stub").records == 4


def test_only_synthetic_people_files(toy_set, tmp_path, people):
    real = tmp_path / "people.yaml"
    real.write_text(people[0].read_text())
    with pytest.raises(ValueError, match="example.yaml"):
        toy.run(toy_set, real, model="stub")
    assert not (toy_set / "audit").exists()


def test_main_prints_the_score(toy_set, people, capsys):
    assert toy.main([str(toy_set), "--people", str(people[0]), "--overlay", str(people[1]), "--model", "stub"]) == 0
    out = capsys.readouterr().out
    assert "recall 0.500 (2/4 marked occurrences)" in out
    assert "over-redaction 0.333 (1/3 replacements)" in out


# --- box 4: the Pass 1 report over every record: replaced, hints, misses, false positives ---

def test_the_report_lists_misses_and_false_positives(toy_set, people):
    r = toy.report(toy_set, *people, model="stub")
    assert (r.records, r.replaced) == (4, 3)
    assert r.hints == 1                                                   # "Mark confirmed."
    assert r.misses == (("elog", "2", "Mark"), ("elog", "3", "Pieter van der Berg"))
    assert r.false_positives == (("elog", "4", "Li Hua Yu"),)
    assert r.marked == 4


def test_the_report_needs_no_audit_folder(toy_set, people):
    toy.report(toy_set, *people, model="stub")
    assert not (toy_set / "audit").exists()


def test_main_prints_the_report(toy_set, people, capsys):
    toy.main([str(toy_set), "--people", str(people[0]), "--model", "stub"])
    out = capsys.readouterr().out
    assert "Pass 1 + stub on 4 records: 3 replaced (0 by the model), 1 unresolved hints, 2 of 4 marked occurrences missed, 1 false positives" in out
    assert "miss: elog 3: 'Pieter van der Berg'" in out
    assert "false positive: elog 4: 'Li Hua Yu'" in out


# --- step 13, box 7: the toy copies oncall.example/ next to shiftlist.example/ (Q31) ---

def _files(folder):
    return {p.relative_to(folder): p.read_bytes() for p in folder.rglob("*.yaml")}


@pytest.mark.parametrize("entry", ["run", "report"])
def test_the_toy_copies_the_oncall_example_into_the_set(toy_set, people, fixture_path, entry):
    assert not (toy_set / toy.ONCALL_DIR).exists()
    getattr(toy, entry)(toy_set, *people, model="stub")
    assert _files(toy_set / toy.ONCALL_DIR) == _files(fixture_path("oncall.example"))


def test_an_oncall_list_already_in_the_set_is_kept(toy_set, people, fixture_path):
    own = toy_set / toy.ONCALL_DIR
    own.mkdir(parents=True)
    (own / "w.yaml").write_text((fixture_path("oncall.example") / "2040-w10_hcal.yaml").read_text())
    toy.report(toy_set, *people, model="stub")
    assert [p.name for p in own.iterdir()] == ["w.yaml"]


def test_the_oncall_person_is_replaced_in_the_toy_set(toy_set, people):
    # Ingrid Solberg is HCAL on-call for the week of the toy records.
    rec = toy_set / toy.RECORDS_FILE
    line = {"source": "elog", "native_id": "5", "t_event": MORNING, "t_recorded": MORNING, "fields": {},
            "text": "Paged Ingrid Solberg.", "author": "jdoe", "parts": [], "attachments": []}
    rec.write_text(rec.read_text() + json.dumps(line) + "\n")
    mark = {"native_id": "5", "source": "elog", "marked": ["Ingrid Solberg"], "wrongly_replaced": []}
    (toy_set / "marks.jsonl").write_text((toy_set / "marks.jsonl").read_text() + json.dumps(mark) + "\n")
    r = toy.report(toy_set, *people, model="stub")
    assert ("elog", "5", "Ingrid Solberg") not in r.misses and r.marked == 5


# --- step 17, box 2: the toy set through Pass 1 and a spaCy Pass 2 (Q40) ---

class _Finds:
    """A Pass 2 model that finds the given strings wherever they are in Pass 1's text."""

    def __init__(self, *names):
        self.names = names

    def find(self, text, hints):
        import re
        from anonymizer.types import Span
        return [Span(m.start(), m.end(), n, "name", "model") for n in self.names
                for m in re.finditer(re.escape(n), text)]


def test_the_report_shows_what_the_model_catches_that_pass1_missed(toy_set, people):
    r = toy.report(toy_set, *people, model=_Finds("Pieter van der Berg", "Mark"))
    assert r.caught_by_model == (("elog", "2", "Mark"), ("elog", "3", "Pieter van der Berg"))
    assert r.misses == ()
    assert r.pass1_misses == (("elog", "2", "Mark"), ("elog", "3", "Pieter van der Berg"))
    assert (r.found_by_model, r.hints, r.pass1_hints) == (2, 0, 1)    # the sentence-start hint is resolved


def test_the_report_shows_the_model_false_positives(toy_set, people):
    r = toy.report(toy_set, *people, model=_Finds("Called"))   # a word; HBP02 holds a digit and is dropped since step 21
    assert r.model_false_positives == (("elog", "1", "Called"),)
    assert r.false_positives == (("elog", "1", "Called"), ("elog", "4", "Li Hua Yu"))
    assert r.pass1_false_positives == (("elog", "4", "Li Hua Yu"),)


def test_the_audit_runs_with_the_model(toy_set, people):
    score = toy.run(toy_set, *people, model=_Finds("Pieter van der Berg"))
    assert (score.marked, score.covered) == (4, 3)


def test_the_model_is_a_spacy_pipeline_by_name(toy_set, people):
    from anonymizer.model import ModelLoadError
    with pytest.raises(ModelLoadError, match="no_such_pipeline"):
        toy.report(toy_set, *people, model="no_such_pipeline")


def test_the_default_is_the_trf_setup(toy_set, people, capsys):
    toy.main([str(toy_set), "--people", str(people[0])])
    out = capsys.readouterr().out
    assert "Pass 1 + en_core_web_trf on 4 records" in out
    assert "Pass 1 alone: 2 of 4 marked occurrences missed, 1 false positives, 1 unresolved hints" in out


def test_the_report_lists_what_the_model_adds(toy_set, people):
    text = str(toy.report(toy_set, *people, model=_Finds("Pieter van der Berg", "Called")))
    assert "caught by the model: elog 3: 'Pieter van der Berg'" in text
    assert "model false positive: elog 1: 'Called'" in text


# --- step 20, box 1: the hint referee is a setting next to the model ---

@pytest.mark.parametrize("model, referee", [("stub", "FixedReferee"), ("en_core_web_sm", "TagReferee")])
def test_the_default_referee_follows_the_model(model, referee):
    from anonymizer.referee import FixedReferee
    r = toy.load_referee(None, model)
    assert type(r).__name__ == referee
    if isinstance(r, FixedReferee):
        assert r.verdict == "word"                          # Pass 1 alone leaves its hints
def test_the_referee_is_a_setting_of_the_toy_experiment(toy_set, people):
    from anonymizer.referee import FixedReferee
    r = toy.report(toy_set, *people, model="stub", referee=FixedReferee("person"))
    assert (r.hints, r.pass1_hints) == (0, 1)               # "Mark confirmed.": the referee replaced it
    assert r.misses == (("elog", "3", "Pieter van der Berg"),)
    score = toy.run(toy_set, *people, model="stub", referee=FixedReferee("person"))
    assert (score.marked, score.covered) == (4, 3)




# --- step 21, box 3: named setups; python -m anonymizer.toy --setup (Q53) ---

def test_the_toy_runs_a_named_setup(toy_set, people, capsys):
    assert toy.main([str(toy_set), "--people", str(people[0]), "--setup", "trf"]) == 0
    assert "Pass 1 + en_core_web_trf on 4 records" in capsys.readouterr().out


def test_a_setup_and_a_model_are_not_both_given(toy_set, people):
    with pytest.raises(SystemExit):
        toy.main([str(toy_set), "--people", str(people[0]), "--setup", "trf", "--model", "stub"])


def test_an_unknown_setup_is_refused_by_the_toy(toy_set, people):
    with pytest.raises(SystemExit):
        toy.main([str(toy_set), "--people", str(people[0]), "--setup", "qwen3"])


def test_the_default_model_of_the_toy_is_the_transformer_pipeline():
    assert toy.DEFAULT_MODEL == "en_core_web_trf"


# --- step 26, box 2: names in field values, marked with their path, scored with the text ---

def _add_field_record(toy_set, marks=True):
    rec = toy_set / toy.RECORDS_FILE
    line = {"source": "elog", "native_id": "6", "t_event": MORNING, "t_recorded": MORNING,
            "fields": {"shift": {"checks": [{"by": "Jane Doe", "status": "ok"}]}, "note": "Ask Smith"},
            "text": "HB hot towers.", "author": "jdoe", "parts": [], "attachments": []}
    rec.write_text(rec.read_text() + json.dumps(line) + "\n")
    lines = [("/text", []), ("/fields/shift/checks/0/by", ["Jane Doe"]), ("/fields/shift/checks/0/status", []),
             ("/fields/note", ["Smith"])]
    if marks:
        (toy_set / "marks.jsonl").write_text((toy_set / "marks.jsonl").read_text() + "".join(
            json.dumps({"native_id": "6", "source": "elog", "path": p, "marked": m, "wrongly_replaced": []}) + "\n"
            for p, m in lines))


def test_field_marks_fill_the_sample_by_path_and_are_scored(toy_set, people):
    _add_field_record(toy_set)
    score = toy.run(toy_set, *people, model="stub")
    entries = {(e["native_id"], e["path"]): e
               for e in map(json.loads, (toy_set / "audit" / "sample.jsonl").read_text().splitlines())}
    assert entries["6", "/fields/shift/checks/0/by"]["marked"] == ["Jane Doe"]
    assert entries["6", "/fields/note"]["marked"] == ["Smith"]
    assert entries["2", "/text"]["marked"] == ["Mark", "Mohammad"]      # a marks line with no path is the text
    assert (score.records, score.strings, score.marked, score.covered) == (5, 8, 6, 3)   # Smith missed too
    assert (score.replacements, score.wrong) == (4, 1)


def test_a_sampled_field_without_marks_stops_scoring(toy_set, people):
    _add_field_record(toy_set, marks=False)
    with pytest.raises(ValueError, match="no marks"):
        toy.run(toy_set, *people, model="stub")


def test_the_report_counts_misses_in_fields(toy_set, people):
    _add_field_record(toy_set)
    r = toy.report(toy_set, *people, model="stub")
    assert ("elog", "6", "Smith") in r.misses and ("elog", "6", "Jane Doe") not in r.misses
    assert r.marked == 6
