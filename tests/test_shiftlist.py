"""Step 3 (Shift list): loading, validation, UTC conversion and the on-shift lookup.
Step 13 (On-call experts): the on-call folder, read into the same shift list.

Synthetic data only: ``tests/fixtures/shiftlist.example/``, ``tests/fixtures/oncall.example/``,
the synthetic people directory, and files written to ``tmp_path``. ``$ORCHESTRA_SHIFTLIST`` and
``$ORCHESTRA_ONCALL`` are cleared by ``conftest.py`` and only ever pointed at ``tmp_path`` here.
"""
import textwrap
from datetime import timedelta
from pathlib import Path

import pytest

from anonymizer.people import YamlPeopleDirectory
from anonymizer.shiftlist import ShiftFileError, ShiftList

JANE, LIHUA, MO, PIETER, MARK = 123456, 234567, 345678, 456789, 567890


@pytest.fixture(scope="module")
def people(fixture_path):
    return YamlPeopleDirectory(fixture_path("people.example.yaml"))


@pytest.fixture(scope="module")
def quiet_folder(tmp_path_factory):
    """One on-call week in the year 2000, far from every shift tested here."""
    folder = tmp_path_factory.mktemp("quiet_oncall")
    write(folder, "2000-w01.yaml", shift("2000-01-03T09:00", "2000-01-10T09:00",
                                         crew="  - roles: [HCAL on-call]\n    people: [123456]\n"))
    return folder


@pytest.fixture(autouse=True)
def quiet_oncall(quiet_folder, monkeypatch):
    """The on-call folder is required (Q27). For the shift-list tests, $ORCHESTRA_ONCALL points
    at a quiet one."""
    monkeypatch.setenv("ORCHESTRA_ONCALL", str(quiet_folder))
    return quiet_folder


def shifts_in(shifts: ShiftList, folder: Path) -> tuple:
    """The shifts read from ``folder``, without the quiet on-call week."""
    return tuple(s for s in shifts.shifts if s.path.is_relative_to(folder))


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
    shifts = shifts_in(ShiftList.load(people, tmp_path), tmp_path)
    assert sorted(s.path.name for s in shifts) == ["2040-03-01_morning.yaml", "2040-03-02_morning.yaml"]


def test_a_yml_file_stops_start_up(tmp_path, people):
    # A shift saved as .yml instead of .yaml would otherwise be skipped silently, and the
    # names in it never matched.
    write(tmp_path, "a.yaml", shift())
    bad = write(tmp_path, "march/b.yml", shift())
    with pytest.raises(ShiftFileError) as err:
        ShiftList.load(people, tmp_path)
    assert err.value.path == bad and "rename it to .yaml" in err.value.message


def test_load_defaults_to_the_environment_variable(tmp_path, people, monkeypatch):
    write(tmp_path, "a.yaml", shift())
    monkeypatch.setenv("ORCHESTRA_SHIFTLIST", str(tmp_path))
    assert len(shifts_in(ShiftList.load(people), tmp_path)) == 1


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
    assert [s.path.name for s in shifts_in(ShiftList.load(people, tmp_path), tmp_path)] == ["b.yaml", "c.yaml", "a.yaml"]


# --- Box 2: validation; any error stops start-up and names the file and line ---------------

def test_a_valid_file_gives_its_timezone_and_crew(tmp_path, people):
    write(tmp_path, "a.yaml", shift(crew=(
        "  - roles: [DQM shifter, DCS shifter]\n    people: [123456]\n"
        "  - roles: [HCAL DOC]\n    people: [234567, 345678]\n")))
    (s,) = shifts_in(ShiftList.load(people, tmp_path), tmp_path)
    assert s.timezone == "Europe/Zurich"
    assert [(p.roles, p.people) for p in s.crew] == [
        (("DQM shifter", "DCS shifter"), (JANE,)), (("HCAL DOC",), (LIHUA, MO))]


POSTING = "  - roles: [DQM shifter]\n    people: [123456]\n"

INVALID = {  # name: (file text, expected line, expected words in the message)
    "not a mapping": ("- just\n- a list\n", 1, "must be a mapping"),
    "empty file": ("", 1, "must be a mapping"),
    "missing start": ("end: 2040-03-01T15:00\ntimezone: UTC\ncrew:\n" + POSTING, 1, "missing field 'start'"),
    "missing end": ("start: 2040-03-01T07:00\ntimezone: UTC\ncrew:\n" + POSTING, 1, "missing field 'end'"),
    "missing timezone": ("start: 2040-03-01T07:00\nend: 2040-03-01T15:00\ncrew:\n" + POSTING, 1, "missing field 'timezone'"),
    "missing crew": ("start: 2040-03-01T07:00\nend: 2040-03-01T15:00\ntimezone: UTC\n", 1, "missing field 'crew'"),
    "unknown field": (shift() + "notes: hi\n", 7, "unknown field 'notes'"),
    "duplicate field": (shift() + "timezone: UTC\n", 7, "duplicate field 'timezone'"),
    "unknown timezone": (shift(tz="Mars/Olympus_Mons"), 3, "not a valid IANA time zone"),
    "timezone path": (shift(tz="../../etc/passwd"), 3, "not a valid IANA time zone"),
    "timezone not a string": (shift(tz="5"), 3, "not a valid IANA time zone"),
    "start not a time": (shift(start="tomorrow"), 1, "not an ISO 8601 local time"),
    "end with an offset": (shift(end="2040-03-01T15:00+01:00"), 2, "no UTC offset"),
    "start equals end": (shift(end="2040-03-01T07:00"), 2, "start must be before end"),
    "end before start": (shift(end="2040-03-01T06:00"), 2, "start must be before end"),
    "empty crew": (shift(crew="  []\n"), 5, "crew is empty"),
    "crew not a list": (shift(crew="  roles: [x]\n"), 5, "crew must be a list"),
    "posting not a mapping": (shift(crew="  - DQM shifter\n"), 5, "posting must be a mapping"),
    "posting without roles": (shift(crew="  - people: [123456]\n"), 5, "missing field 'roles'"),
    "posting without people": (shift(crew="  - roles: [DQM shifter]\n"), 5, "missing field 'people'"),
    "empty roles": (shift(crew="  - roles: []\n    people: [123456]\n"), 5, "roles is empty"),
    "empty people": (shift(crew="  - roles: [DQM shifter]\n    people: []\n"), 6, "people is empty"),
    "roles not a list": (shift(crew="  - roles: DQM shifter\n    people: [123456]\n"), 5, "roles must be a list"),
    "blank role": (shift(crew="  - roles: ['  ']\n    people: [123456]\n"), 5, "role must be a non-empty string"),
    "unknown posting field": (shift(crew=POSTING + "    note: x\n"), 7, "unknown field 'note'"),
    "id not an integer": (shift(crew="  - roles: [DQM shifter]\n    people: [jdoe]\n"), 6, "must be an integer"),
    "unknown id": (shift(crew="  - roles: [DQM shifter]\n    people: [123456, 999999]\n"), 6,
                   "id 999999 is not in the people directory"),
    "invalid YAML": (shift() + "  - roles: [oops\n", 8, "invalid YAML"),
}


@pytest.mark.parametrize("name", INVALID)
def test_invalid_file_stops_start_up_and_names_file_and_line(tmp_path, people, name):
    text, line, words = INVALID[name]
    good = write(tmp_path, "a_good.yaml", shift())
    bad = write(tmp_path, "b_bad.yaml", text)
    with pytest.raises(ShiftFileError) as err:
        ShiftList.load(people, tmp_path)
    assert (err.value.path, err.value.line) == (bad, line), str(err.value)
    assert words in err.value.message
    assert str(err.value).startswith(f"{bad}:{line}: ")
    assert good.exists()


# --- Box 3: local times to epoch UTC with zoneinfo; closed intervals ------------------------

def utc(text: str) -> int:
    from datetime import datetime, timezone
    return int(datetime.fromisoformat(text).replace(tzinfo=timezone.utc).timestamp())


def one(tmp_path, people, **kw):
    write(tmp_path, "a.yaml", shift(**kw))
    (s,) = shifts_in(ShiftList.load(people, tmp_path), tmp_path)
    return s


@pytest.mark.parametrize("start, end, tz, t_start, t_end", [
    ("2040-03-01T07:00", "2040-03-01T15:00", "Europe/Zurich", "2040-03-01T06:00", "2040-03-01T14:00"),  # CET
    ("2040-07-01T07:00", "2040-07-01T15:00", "Europe/Zurich", "2040-07-01T05:00", "2040-07-01T13:00"),  # CEST
    ("2040-07-01T07:00", "2040-07-01T15:00", "America/Chicago", "2040-07-01T12:00", "2040-07-01T20:00"),
    ("2040-03-01T23:00", "2040-03-02T07:00", "UTC", "2040-03-01T23:00", "2040-03-02T07:00"),  # overnight
])
def test_local_times_become_epoch_utc(tmp_path, people, start, end, tz, t_start, t_end):
    s = one(tmp_path, people, start=start, end=end, tz=tz)
    assert (s.t_start, s.t_end) == (utc(t_start), utc(t_end))
    assert isinstance(s.t_start, int) and isinstance(s.t_end, int)


def test_the_interval_is_closed(tmp_path, people):
    s = one(tmp_path, people)
    assert s.t_start in s and s.t_end in s
    assert s.t_start - 1 not in s and s.t_end + 1 not in s


def test_shifts_are_ordered_by_utc_start_across_time_zones(tmp_path, people):
    write(tmp_path, "a_zurich.yaml", shift("2040-03-01T08:00", "2040-03-01T16:00", "Europe/Zurich"))  # 07:00Z
    write(tmp_path, "b_utc.yaml", shift("2040-03-01T06:30", "2040-03-01T14:00", "UTC"))  # 06:30Z
    assert [s.path.name for s in shifts_in(ShiftList.load(people, tmp_path), tmp_path)] == ["b_utc.yaml", "a_zurich.yaml"]


def test_an_ambiguous_local_time_widens_the_window(tmp_path, people):
    # Zurich falls back on 2040-10-28: 02:00-03:00 happens twice. Start takes the first
    # 02:30 (00:30Z), end takes the second (01:30Z), so nobody on shift is missed.
    s = one(tmp_path, people, start="2040-10-28T02:30", end="2040-10-28T02:45", tz="Europe/Zurich")
    assert (s.t_start, s.t_end) == (utc("2040-10-28T00:30"), utc("2040-10-28T01:45"))


def test_a_local_time_that_does_not_exist_stops_start_up(tmp_path, people):
    # Zurich springs forward on 2040-03-25: 02:00-03:00 never happens.
    write(tmp_path, "a.yaml", shift(start="2040-03-25T02:30", end="2040-03-25T10:00"))
    with pytest.raises(ShiftFileError) as err:
        ShiftList.load(people, tmp_path)
    assert err.value.line == 1 and "does not exist in Europe/Zurich" in err.value.message


# --- Box 4: on_shift(t), the union over every overlapping file -----------------------------

def crew(*postings: tuple[list[str], list[int]]) -> str:
    return "".join(f"  - roles: [{', '.join(r)}]\n    people: [{', '.join(map(str, p))}]\n" for r, p in postings)


@pytest.fixture
def handover(tmp_path, people):
    """Morning 07:00-15:00 and evening 14:00-22:00 overlap for an hour (Zurich, CET)."""
    write(tmp_path, "morning.yaml", shift("2040-03-01T07:00", "2040-03-01T15:00", crew=crew(
        (["DQM shifter", "DCS shifter"], [JANE]), (["HCAL DOC"], [LIHUA]))))
    write(tmp_path, "evening.yaml", shift("2040-03-01T14:00", "2040-03-01T22:00", crew=crew(
        (["Shift leader"], [JANE, MARK]), (["DQM shifter"], [MO]))))
    return ShiftList.load(people, tmp_path)


def test_on_shift_maps_each_person_to_their_roles(handover):
    assert handover.on_shift(utc("2040-03-01T07:00")) == {
        JANE: ("DQM shifter", "DCS shifter"), LIHUA: ("HCAL DOC",)}


def test_on_shift_takes_the_union_over_overlapping_files(handover):
    on = handover.on_shift(utc("2040-03-01T13:30"))  # 14:30 local, both shifts
    assert on == {JANE: ("DQM shifter", "DCS shifter", "Shift leader"), LIHUA: ("HCAL DOC",),
                  MARK: ("Shift leader",), MO: ("DQM shifter",)}
    assert list(on) == [JANE, LIHUA, MARK, MO]  # first appearance, earliest shift first


def test_on_shift_with_nobody_on_shift_is_empty(handover):
    assert handover.on_shift(utc("2040-03-01T23:00")) == {}


def test_a_person_in_two_postings_of_one_shift_gets_both(tmp_path, people):
    write(tmp_path, "a.yaml", shift(crew=crew((["DQM shifter"], [JANE]), (["DCS shifter", "DQM shifter"], [JANE]))))
    assert ShiftList.load(people, tmp_path).on_shift(utc("2040-03-01T10:00")) == {
        JANE: ("DQM shifter", "DCS shifter")}


# --- Box 5: on_shift_any(*ts), the union over several instants (Q1, Q6) --------------------

def test_on_shift_any_unites_the_people_at_each_instant(handover):
    t_event, t_recorded = utc("2040-03-01T07:00"), utc("2040-03-01T20:00")  # morning only, evening only
    assert handover.on_shift_any(t_event, t_recorded) == {
        JANE: ("DQM shifter", "DCS shifter", "Shift leader"), LIHUA: ("HCAL DOC",),
        MARK: ("Shift leader",), MO: ("DQM shifter",)}


def test_on_shift_any_keeps_the_order_of_the_instants(handover):
    t_event, t_recorded = utc("2040-03-01T20:00"), utc("2040-03-01T07:00")
    on = handover.on_shift_any(t_event, t_recorded)
    assert list(on) == [JANE, MARK, MO, LIHUA]
    assert on[JANE] == ("Shift leader", "DQM shifter", "DCS shifter")


def test_on_shift_any_of_one_instant_is_on_shift(handover):
    t = utc("2040-03-01T13:30")
    assert handover.on_shift_any(t) == handover.on_shift(t)


def test_on_shift_any_of_no_instants_is_empty(handover):
    assert handover.on_shift_any() == {}


# --- Box 6: the tracked synthetic shiftlist.example/ ---------------------------------------

@pytest.fixture(scope="module")
def example(people, fixture_path, quiet_folder):
    return ShiftList.load(people, fixture_path("shiftlist.example"), quiet_folder)


def test_the_example_has_a_hand_over(example):
    s = example.shifts
    assert any(a.t_end >= b.t_start for a, b in zip(s, s[1:])), "no two consecutive shifts overlap"


def test_the_example_has_a_gap(example):
    s = example.shifts
    gaps = [(a.t_end, b.t_start) for a, b in zip(s, s[1:]) if a.t_end < b.t_start]
    assert gaps
    t_end, t_start = gaps[0]
    assert example.on_shift(t_end + 1) == {} and example.on_shift(t_start - 1) == {}


def test_the_example_lists_only_synthetic_people(example, people):
    assert {pid for s in example.shifts for p in s.crew for pid in p.people} <= people.ids()


# --- Box 7: the plan's test list, on the tracked example -----------------------------------
# Times below are UTC; Zurich is UTC+1 in March 2040. Morning 06:00-14:00Z, evening
# 13:00-21:00Z, next morning 06:00Z on 2040-03-02. Each invalid case is in INVALID (box 2).

def test_example_hand_over_union(example):
    assert example.on_shift(utc("2040-03-01T13:30")) == {
        JANE: ("DQM shifter", "DCS shifter"), LIHUA: ("HCAL DOC",),
        MO: ("DQM shifter",), MARK: ("Shift leader",)}


def test_example_gap_nobody_on_shift(example):
    assert example.on_shift(utc("2040-03-02T00:00")) == {}


@pytest.mark.parametrize("t, ids", [
    ("2040-03-01T05:59:59", set()),               # just before the first shift
    ("2040-03-01T06:00:00", {JANE, LIHUA}),       # morning start: closed
    ("2040-03-01T13:00:00", {JANE, LIHUA, MO, MARK}),  # evening start, inside the morning
    ("2040-03-01T14:00:00", {JANE, LIHUA, MO, MARK}),  # morning end: closed
    ("2040-03-01T14:00:01", {MO, MARK}),          # just after the morning
    ("2040-03-01T21:00:00", {MO, MARK}),          # evening end: closed
    ("2040-03-01T21:00:01", set()),               # the gap begins
    ("2040-03-02T05:59:59", set()),               # the gap ends
    ("2040-03-02T06:00:00", {PIETER, LIHUA}),     # next morning start
])
def test_example_boundary_instants(example, t, ids):
    assert set(example.on_shift(utc(t))) == ids


def test_touching_shifts_share_their_boundary_instant(tmp_path, people):
    write(tmp_path, "a.yaml", shift("2040-03-01T07:00", "2040-03-01T15:00", crew=crew((["DQM shifter"], [JANE]))))
    write(tmp_path, "b.yaml", shift("2040-03-01T15:00", "2040-03-01T23:00", crew=crew((["DQM shifter"], [MO]))))
    assert ShiftList.load(people, tmp_path).on_shift(utc("2040-03-01T14:00")) == {
        JANE: ("DQM shifter",), MO: ("DQM shifter",)}


def test_example_same_person_with_different_roles_in_two_iovs(example):
    day1, day2 = utc("2040-03-01T10:00"), utc("2040-03-02T10:00")
    assert example.on_shift(day1)[LIHUA] == ("HCAL DOC",)
    assert example.on_shift(day2)[LIHUA] == ("Run coordinator",)
    assert example.on_shift_any(day1, day2)[LIHUA] == ("HCAL DOC", "Run coordinator")


def test_example_q1_event_and_recorded_times(example):
    # A record written in the evening about something seen in the morning.
    t_event, t_recorded = utc("2040-03-01T07:00"), utc("2040-03-01T20:00")
    assert set(example.on_shift_any(t_event, t_recorded)) == {JANE, LIHUA, MO, MARK}
    assert set(example.on_shift(t_recorded)) == {MO, MARK}  # author_role uses t_recorded only


def test_one_invalid_file_among_valid_ones_stops_start_up(tmp_path, people, fixture_path):
    import shutil
    shutil.copytree(fixture_path("shiftlist.example"), tmp_path / "list")
    write(tmp_path / "list", "2040-03-03_morning.yaml", shift(crew=crew((["DQM shifter"], [999999]))))
    with pytest.raises(ShiftFileError, match="2040-03-03_morning.yaml:6: id 999999"):
        ShiftList.load(people, tmp_path / "list")


# === Step 13: on-call experts ===============================================================
# On-call files use the shift-file format with week-long windows (Q23), in $ORCHESTRA_ONCALL.

INGRID = 678901                                   # on call, never on shift
WEEK = timedelta(days=7)


# --- Box 6: the tracked synthetic oncall.example/ -------------------------------------------

@pytest.fixture(scope="module")
def oncall_files(people, fixture_path):
    folder = fixture_path("oncall.example")
    shifts = ShiftList.load(people, fixture_path("shiftlist.example"), folder).shifts
    return tuple(s for s in shifts if s.path.parent == folder)


def test_the_oncall_example_has_week_long_windows(oncall_files):
    # Local windows: the last week crosses the change to summer time (2040-03-25), so it is
    # an hour shorter in UTC.
    assert oncall_files and all(s.end - s.start == WEEK for s in oncall_files)


def test_oncall_roles_say_on_call_by_convention(oncall_files):
    assert {r for s in oncall_files for p in s.crew for r in p.roles} == {"HCAL on-call"}


def test_the_oncall_example_has_a_week_boundary_hand_over_and_a_gap(oncall_files):
    pairs = list(zip(oncall_files, oncall_files[1:]))
    assert any(a.t_end == b.t_start for a, b in pairs), "no hand-over at a week boundary"
    assert any(a.t_end < b.t_start for a, b in pairs), "no gap with nobody on call"


def test_one_person_is_on_call_but_never_on_shift(oncall_files, example, people):
    on_call = {pid for s in oncall_files for p in s.crew for pid in p.people}
    on_shift = {pid for s in example.shifts for p in s.crew for pid in p.people}
    assert INGRID in on_call - on_shift and INGRID in people.ids()


# --- Box 3: ShiftList.load(people, path, oncall): the on-call folder, same rules (Q27, Q28) --

@pytest.fixture
def folders(tmp_path):
    shifts, oncall = tmp_path / "shifts", tmp_path / "oncall"
    write(shifts, "2040-03-01_morning.yaml", shift())
    write(oncall, "2040-w09.yaml", shift("2040-02-27T09:00", "2040-03-05T09:00",
                                         crew=crew((["HCAL on-call"], [INGRID]))))
    return shifts, oncall


def test_load_reads_the_oncall_folder_too(folders, people):
    shifts, oncall = folders
    loaded = ShiftList.load(people, shifts, oncall).shifts
    assert [s.path for s in loaded] == [oncall / "2040-w09.yaml", shifts / "2040-03-01_morning.yaml"]


def test_oncall_defaults_to_the_environment_variable(folders, people, monkeypatch):
    shifts, oncall = folders
    monkeypatch.setenv("ORCHESTRA_ONCALL", str(oncall))
    assert len(ShiftList.load(people, shifts).shifts) == 2


def test_oncall_unset_stops_start_up(folders, people, monkeypatch):
    monkeypatch.delenv("ORCHESTRA_ONCALL")
    with pytest.raises(ShiftFileError, match="no on-call folder given and \\$ORCHESTRA_ONCALL is not set"):
        ShiftList.load(people, folders[0])


def test_oncall_not_a_folder_stops_start_up(folders, people):
    with pytest.raises(ShiftFileError, match="not a folder") as err:
        ShiftList.load(people, folders[0], folders[1] / "nowhere")
    assert err.value.path == folders[1] / "nowhere"


def test_oncall_folder_without_yaml_files_stops_start_up(folders, people, tmp_path):
    write(tmp_path / "empty", "notes.txt", "")
    with pytest.raises(ShiftFileError, match="no \\*.yaml on-call files"):
        ShiftList.load(people, folders[0], tmp_path / "empty")


def test_a_yml_file_in_the_oncall_folder_stops_start_up(folders, people):
    bad = write(folders[1], "2040-w10.yml", shift())
    with pytest.raises(ShiftFileError) as err:
        ShiftList.load(people, *folders)
    assert err.value.path == bad and "rename it to .yaml" in err.value.message


@pytest.mark.parametrize("name", INVALID)
def test_an_invalid_oncall_file_stops_start_up_and_names_file_and_line(folders, people, name):
    text, line, words = INVALID[name]
    bad = write(folders[1], "2040-w10.yaml", text)
    with pytest.raises(ShiftFileError) as err:
        ShiftList.load(people, *folders)
    assert (err.value.path, err.value.line) == (bad, line), str(err.value)
    assert words in err.value.message


# --- Box 4: one merged ShiftList; same or nested folders warn; each file read once (Q29) ----

@pytest.fixture
def reads(monkeypatch):
    """The paths ``_read_shift`` is called with, resolved."""
    from anonymizer import shiftlist
    calls, real = [], shiftlist._read_shift

    def counting(path, people):
        calls.append(Path(path).resolve())
        return real(path, people)

    monkeypatch.setattr(shiftlist, "_read_shift", counting)
    return calls


def test_separate_folders_do_not_warn(folders, people, reads, recwarn):
    ShiftList.load(people, *folders)
    assert not recwarn.list and len(reads) == len(set(reads)) == 2


def test_the_same_folder_warns_and_reads_each_file_once(folders, people, reads):
    shifts = folders[0]
    with pytest.warns(UserWarning) as warned:
        loaded = ShiftList.load(people, shifts, shifts)
    (w,) = warned
    assert str(w.message).count(str(shifts)) == 2 and "on-call" in str(w.message)
    assert len(reads) == len(set(reads)) == len(loaded.shifts) == 1


@pytest.mark.parametrize("inner", ["oncall", "shifts"])
def test_nested_folders_warn_and_read_each_file_once(tmp_path, people, reads, inner):
    outer = tmp_path / "outer"
    write(outer, "2040-03-01_morning.yaml", shift())
    write(outer / "sub", "2040-w09.yaml", shift("2040-02-27T09:00", "2040-03-05T09:00",
                                                crew=crew((["HCAL on-call"], [INGRID]))))
    pair = (outer, outer / "sub") if inner == "oncall" else (outer / "sub", outer)
    with pytest.warns(UserWarning) as warned:
        loaded = ShiftList.load(people, *pair)
    (w,) = warned
    assert str(outer) in str(w.message) and str(outer / "sub") in str(w.message)
    assert len(reads) == len(set(reads)) == len(loaded.shifts) == 2


def test_the_same_folder_through_a_symlink_is_read_once(folders, people, reads, tmp_path):
    link = tmp_path / "link"
    link.symlink_to(folders[0], target_is_directory=True)
    with pytest.warns(UserWarning):
        loaded = ShiftList.load(people, folders[0], link)
    assert len(reads) == len(loaded.shifts) == 1


# --- Box 5: messages shared by both folders say "shift or on-call file" ---------------------

@pytest.mark.parametrize("folder", [0, 1], ids=["shift folder", "on-call folder"])
@pytest.mark.parametrize("name, text", [("a.yaml", "- not a mapping\n"), ("a.yml", shift())])
def test_shared_messages_name_both_kinds_of_file(folders, people, folder, name, text):
    write(folders[folder], name, text)
    with pytest.raises(ShiftFileError) as err:
        ShiftList.load(people, *folders)
    assert "shift or on-call file" in err.value.message


# --- Box 8: the plan's test list for on-call, on the tracked examples ----------------------
# Times are UTC. The on-call hand-over is 2040-03-05 09:00 Zurich = 08:00Z.

@pytest.fixture(scope="module")
def with_oncall(people, fixture_path):
    return ShiftList.load(people, fixture_path("shiftlist.example"), fixture_path("oncall.example"))


@pytest.mark.parametrize("t, on", [
    ("2040-03-05T07:59:59", {INGRID: ("HCAL on-call",)}),
    ("2040-03-05T08:00:00", {INGRID: ("HCAL on-call",), PIETER: ("HCAL on-call",)}),   # closed: both
    ("2040-03-05T08:00:01", {PIETER: ("HCAL on-call",)}),
])
def test_oncall_hand_over_at_the_week_boundary(with_oncall, t, on):
    assert with_oncall.on_shift(utc(t)) == on


def test_oncall_gap_nobody_on_call(with_oncall):
    assert with_oncall.on_shift(utc("2040-03-12T08:00:01")) == {}
    assert with_oncall.on_shift(utc("2040-03-15T12:00")) == {}


def test_the_oncall_expert_is_on_through_the_night_gap_between_shifts(with_oncall):
    assert with_oncall.on_shift(utc("2040-03-02T00:00")) == {INGRID: ("HCAL on-call",)}


def test_on_shift_and_on_call_at_once_unites_the_roles(tmp_path, people):
    write(tmp_path / "shifts", "a.yaml", shift(crew=crew((["DQM shifter"], [JANE]))))
    write(tmp_path / "oncall", "w.yaml", shift("2040-02-27T09:00", "2040-03-05T09:00",
                                               crew=crew((["DAQ on-call"], [JANE]))))
    sl = ShiftList.load(people, tmp_path / "shifts", tmp_path / "oncall")
    assert sl.on_shift(utc("2040-03-01T10:00")) == {JANE: ("DAQ on-call", "DQM shifter")}  # earliest start first
    assert sl.on_shift_any(utc("2040-03-01T10:00"), utc("2040-03-02T10:00")) == {JANE: ("DAQ on-call", "DQM shifter")}
