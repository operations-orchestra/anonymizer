"""Step 11 (Toy experiment): ``anonymizer.toy`` runs the audit on a synthetic toy set.

A toy set is what ``orchestra synth --people`` writes: ``source/raw_text/records.jsonl``,
``source/shiftlist.example/`` and ``marks.jsonl`` (Q20). Here it is built by hand from the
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
    shutil.copytree(fixture_path("oncall.example"), tmp_path / "source" / "oncall.example")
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
    score = toy.run(toy_set, *people)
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
        toy.run(toy_set, *people)


def test_a_second_run_needs_force(toy_set, people):
    toy.run(toy_set, *people)
    with pytest.raises(FileExistsError):
        toy.run(toy_set, *people)
    assert toy.run(toy_set, *people, force=True).records == 4


def test_only_synthetic_people_files(toy_set, tmp_path, people):
    real = tmp_path / "people.yaml"
    real.write_text(people[0].read_text())
    with pytest.raises(ValueError, match="example.yaml"):
        toy.run(toy_set, real)
    assert not (toy_set / "audit").exists()


def test_main_prints_the_score(toy_set, people, capsys):
    assert toy.main([str(toy_set), "--people", str(people[0]), "--overlay", str(people[1])]) == 0
    out = capsys.readouterr().out
    assert "recall 0.500 (2/4 marked occurrences)" in out
    assert "over-redaction 0.333 (1/3 replacements)" in out


# --- box 4: the Pass 1 report over every record: replaced, hints, misses, false positives ---

def test_the_report_lists_misses_and_false_positives(toy_set, people):
    r = toy.report(toy_set, *people)
    assert (r.records, r.replaced) == (4, 3)
    assert r.hints == 1                                                   # "Mark confirmed."
    assert r.misses == (("elog", "2", "Mark"), ("elog", "3", "Pieter van der Berg"))
    assert r.false_positives == (("elog", "4", "Li Hua Yu"),)
    assert r.marked == 4


def test_the_report_needs_no_audit_folder(toy_set, people):
    toy.report(toy_set, *people)
    assert not (toy_set / "audit").exists()


def test_main_prints_the_report(toy_set, people, capsys):
    toy.main([str(toy_set), "--people", str(people[0])])
    out = capsys.readouterr().out
    assert "Pass 1 on 4 records: 3 replaced, 1 unresolved hints, 2 of 4 marked occurrences missed, 1 false positives" in out
    assert "miss: elog 3: 'Pieter van der Berg'" in out
    assert "false positive: elog 4: 'Li Hua Yu'" in out
