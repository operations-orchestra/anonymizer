"""Step 3 (Shift list): loading, validation, UTC conversion and the on-shift lookup.

Synthetic data only: ``tests/fixtures/shiftlist.example/``, the synthetic people directory, and
files written to ``tmp_path``. ``$ORCHESTRA_SHIFTLIST`` is cleared by ``conftest.py`` and is
only ever pointed at ``tmp_path`` here.
"""
import textwrap
from pathlib import Path

import pytest

from anonymizer.people import YamlPeopleDirectory
from anonymizer.shiftlist import ShiftFileError, ShiftList

JANE, LIHUA, MO, PIETER, MARK = 123456, 234567, 345678, 456789, 567890


@pytest.fixture(scope="module")
def people(fixture_path):
    return YamlPeopleDirectory(fixture_path("people.example.yaml"))


def shift(start="2040-03-01T07:00", end="2040-03-01T15:00", tz="Europe/Zurich",
          crew="  - roles: [DQM shifter]\n    people: [123456]\n") -> str:
    return f"start: {start}\nend: {end}\ntimezone: {tz}\ncrew:\n{crew}"


def write(dir: Path, name: str, text: str) -> Path:
    path = dir / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(textwrap.dedent(text), encoding="utf-8")
    return path


# --- Box 1: load every *.yaml under $ORCHESTRA_SHIFTLIST ----------------------------------

def test_load_reads_every_yaml_file_under_the_folder(tmp_path, people):
    write(tmp_path, "2040-03-01_morning.yaml", shift())
    write(tmp_path, "march/2040-03-02_morning.yaml", shift("2040-03-02T07:00", "2040-03-02T15:00"))
    write(tmp_path, "notes.txt", "not a shift")
    write(tmp_path, "draft.yml", "not: [a shift")
    shifts = ShiftList.load(people, tmp_path)
    assert sorted(s.path.name for s in shifts.shifts) == ["2040-03-01_morning.yaml", "2040-03-02_morning.yaml"]


def test_load_defaults_to_the_environment_variable(tmp_path, people, monkeypatch):
    write(tmp_path, "a.yaml", shift())
    monkeypatch.setenv("ORCHESTRA_SHIFTLIST", str(tmp_path))
    assert len(ShiftList.load(people).shifts) == 1


def test_load_without_a_folder_stops_start_up(people):
    with pytest.raises(ShiftFileError, match="ORCHESTRA_SHIFTLIST"):
        ShiftList.load(people)


def test_missing_folder_stops_start_up(tmp_path, people):
    with pytest.raises(ShiftFileError, match="not a folder"):
        ShiftList.load(people, tmp_path / "nowhere")


def test_folder_without_shift_files_stops_start_up(tmp_path, people):
    # Nobody on shift, ever, would let every name through Pass 1 unnoticed.
    write(tmp_path, "notes.txt", "")
    with pytest.raises(ShiftFileError, match="no \\*.yaml"):
        ShiftList.load(people, tmp_path)


def test_files_are_ordered_by_start_then_path(tmp_path, people):
    write(tmp_path, "b.yaml", shift("2040-03-01T07:00", "2040-03-01T15:00"))
    write(tmp_path, "a.yaml", shift("2040-03-01T14:00", "2040-03-01T22:00"))
    write(tmp_path, "c.yaml", shift("2040-03-01T07:00", "2040-03-01T09:00"))
    assert [s.path.name for s in ShiftList.load(people, tmp_path).shifts] == ["b.yaml", "c.yaml", "a.yaml"]
