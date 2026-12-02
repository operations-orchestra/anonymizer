"""Shift list: who was on shift or on call, and in which roles (design, "Shift list"; dev-plan
steps 3 and 13).

One YAML file per shift, under ``$ORCHESTRA_SHIFTLIST``:

    start: 2040-03-01T07:00
    end:   2040-03-01T15:00
    timezone: Europe/Zurich
    crew:
      - roles:  [DQM shifter, DCS shifter]
        people: [123456]

On-call experts are in their own folder, ``$ORCHESTRA_ONCALL``, in the same format with long
windows (typically a week), and are matched exactly like people on shift (dev-plan Q23, Q24).
Both folders are read into one ``ShiftList``.

The real shift list and on-call list never leave their machine (operations-orchestra/CLAUDE.md).
Only the synthetic ``tests/fixtures/shiftlist.example/`` and ``oncall.example/`` are tracked.
"""
from __future__ import annotations

import math
import os
import warnings
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import yaml

from anonymizer._yamlfile import DataFileError, YamlFile
from anonymizer.people import PeopleDirectory

__all__ = ["ENV", "ONCALL_ENV", "Posting", "Shift", "ShiftFileError", "ShiftList"]

ENV = "ORCHESTRA_SHIFTLIST"
ONCALL_ENV = "ORCHESTRA_ONCALL"


class ShiftFileError(DataFileError):
    """A shift or on-call file (or the shift-list or on-call folder) is invalid. Start-up stops: a silently skipped
    shift would leak names (design, "Validation"). The message starts with ``<path>:<line>:``."""


FIELDS = ("start", "end", "timezone", "crew")
POSTING_FIELDS = ("roles", "people")


@dataclass(frozen=True)
class Posting:
    """Each listed person held every listed role during the shift (design, "Postings")."""
    roles: tuple[str, ...]
    people: tuple[int, ...]


@dataclass(frozen=True)
class Shift:
    """One shift file: its local window, its time zone, its crew, and the window in epoch
    seconds UTC. The window is closed: ``t in shift`` for ``t_start <= t <= t_end``."""
    path: Path
    start: datetime
    end: datetime
    timezone: str
    crew: tuple[Posting, ...]
    t_start: int
    t_end: int

    def __contains__(self, t: int) -> bool:
        return self.t_start <= t <= self.t_end


def _fields(file: YamlFile, node, allowed: tuple[str, ...], what: str) -> dict:
    """{field: value node} for a mapping node holding exactly the ``allowed`` fields."""
    if not isinstance(node, yaml.MappingNode):
        raise file.error(node, f"{what} must be a mapping")
    out: dict = {}
    for key, value in node.value:
        name = file.value(key)
        if name not in allowed:
            raise file.error(key, f"unknown field {name!r}; allowed: {', '.join(allowed)}")
        if name in out:
            raise file.error(key, f"duplicate field {name!r}")
        out[name] = value
    for name in allowed:
        if name not in out:
            raise file.error(node, f"missing field {name!r}")
    return out


def _local_time(file: YamlFile, node) -> datetime:
    # The raw scalar, not the YAML timestamp: "07:00" without seconds is not a YAML timestamp.
    text = node.value if isinstance(node, yaml.ScalarNode) else None
    try:
        t = datetime.fromisoformat(text) if isinstance(text, str) else None
    except ValueError:
        t = None
    if t is None:
        raise file.error(node, f"{text!r} is not an ISO 8601 local time such as 2040-03-01T07:00")
    if t.tzinfo is not None:
        raise file.error(node, f"{text!r}: write local time with no UTC offset; the zone is in 'timezone'")
    return t


def _timezone(file: YamlFile, node) -> str:
    name = file.value(node)
    try:
        if not isinstance(name, str) or not name.strip():
            raise ValueError
        ZoneInfo(name)
    except (ValueError, ZoneInfoNotFoundError):
        raise file.error(node, f"{name!r} is not a valid IANA time zone such as Europe/Zurich") from None
    return name


def _epoch(file: YamlFile, node, local: datetime, zone: str, *, latest: bool) -> int:
    """Epoch seconds UTC for a local time. A time that happens twice (the clock falls back)
    takes the earlier instant for a start and the later for an end, so the window only grows.
    A time that never happens (the clock springs forward) stops start-up."""
    tz = ZoneInfo(zone)
    aware = local.replace(tzinfo=tz, fold=1 if latest else 0)
    if aware.astimezone(timezone.utc).astimezone(tz).replace(tzinfo=None) != local:
        raise file.error(node, f"{local:%Y-%m-%dT%H:%M} does not exist in {zone} (the clock skips it)")
    t = aware.timestamp()
    return math.ceil(t) if latest else math.floor(t)


def _list(file: YamlFile, node, what: str) -> list:
    if not isinstance(node, yaml.SequenceNode):
        raise file.error(node, f"{what} must be a list")
    if not node.value:
        raise file.error(node, f"{what} is empty")
    return node.value


def _posting(file: YamlFile, node, people: PeopleDirectory) -> Posting:
    fields = _fields(file, node, POSTING_FIELDS, "a posting")
    roles: list[str] = []
    for r in _list(file, fields["roles"], "roles"):
        role = file.value(r)
        if not isinstance(role, str) or not role.strip():
            raise file.error(r, f"a role must be a non-empty string, not {role!r}")
        if role not in roles:
            roles.append(role)
    ids: list[int] = []
    known = people.ids()
    for n in _list(file, fields["people"], "people"):
        pid = file.value(n)
        if not isinstance(pid, int) or isinstance(pid, bool):
            raise file.error(n, f"a person must be given by directory id, which must be an integer, not {pid!r}")
        if pid not in known:
            raise file.error(n, f"id {pid} is not in the people directory")
        if pid not in ids:
            ids.append(pid)
    return Posting(tuple(roles), tuple(ids))


def _read_shift(path: Path, people: PeopleDirectory) -> Shift:
    file = YamlFile(path, ShiftFileError)
    fields = _fields(file, file.root, FIELDS, "a shift or on-call file")
    start, end = _local_time(file, fields["start"]), _local_time(file, fields["end"])
    zone = _timezone(file, fields["timezone"])
    if not start < end:
        raise file.error(fields["end"], f"start must be before end ({start:%Y-%m-%dT%H:%M} >= {end:%Y-%m-%dT%H:%M})")
    t_start = _epoch(file, fields["start"], start, zone, latest=False)
    t_end = _epoch(file, fields["end"], end, zone, latest=True)
    crew = tuple(_posting(file, p, people) for p in _list(file, fields["crew"], "crew"))
    return Shift(path, start, end, zone, crew, t_start, t_end)


def _yaml_files(path: os.PathLike | str | None, env: str, folder_name: str,
                kind: str) -> tuple[Path, list[Path]]:
    """The folder ``path`` (default ``$env``) and its ``*.yaml`` files, sorted. A missing folder, a
    ``*.yml`` file, or no ``*.yaml`` file stops start-up: a list that is silently empty would let
    every name through Pass 1."""
    if path is None:
        path = os.environ.get(env)
        if not path:
            raise ShiftFileError(f"${env}", 0, f"no {folder_name} folder given and ${env} is not set")
    folder = Path(path)
    if not folder.is_dir():
        raise ShiftFileError(folder, 0, f"not a folder (the {folder_name} folder)")
    for p in sorted(folder.rglob("*.yml")):
        raise ShiftFileError(p, 0, "shift or on-call files must end in .yaml; rename it to .yaml so it is read")
    files = sorted(p for p in folder.rglob("*.yaml") if p.is_file())
    if not files:
        raise ShiftFileError(folder, 0, f"no *.yaml {kind} files in this folder")
    return folder, files


class ShiftList:
    """Every shift and on-call window, read once at start-up. A ``Shift`` carries no shift or
    on-call tag: both are matched the same way (Q24, Q28)."""

    def __init__(self, shifts):
        self.shifts: tuple[Shift, ...] = tuple(sorted(shifts, key=lambda s: (s.t_start, str(s.path))))

    @classmethod
    def load(cls, people: PeopleDirectory, path: os.PathLike | str | None = None,
             oncall: os.PathLike | str | None = None) -> "ShiftList":
        """Read every ``*.yaml`` file under the shift-list folder ``path`` (default
        ``$ORCHESTRA_SHIFTLIST``) and the on-call folder ``oncall`` (default
        ``$ORCHESTRA_ONCALL``), in subfolders too, into one shift list (Q28). Both folders are
        required (Q27). Any invalid file, or any ``*.yml`` file, stops start-up; other files are
        ignored.

        If the two folders are the same, or one is inside the other, a warning names both and
        loading goes on: some collaborations keep on-call people in the shift files. Each file
        is read once, by resolved path (Q29)."""
        shift_folder, shift_files = _yaml_files(path, ENV, "shift-list", "shift")
        oncall_folder, oncall_files = _yaml_files(oncall, ONCALL_ENV, "on-call", "on-call")
        a, b = shift_folder.resolve(), oncall_folder.resolve()
        if a == b or a.is_relative_to(b) or b.is_relative_to(a):
            how = "is" if a == b else "overlaps"
            warnings.warn(f"the shift-list folder {shift_folder} {how} the on-call folder {oncall_folder}; "
                          "each file is read once", stacklevel=2)
        files: dict[Path, Path] = {}
        for p in shift_files + oncall_files:
            files.setdefault(p.resolve(), p)
        return cls(_read_shift(p, people) for p in files.values())

    def on_shift(self, t: int) -> dict[int, tuple[str, ...]]:
        """Everyone on shift at epoch second ``t``, each with their roles: the union over every
        shift whose closed window holds ``t`` (Q6). Roles keep their first appearance, taking
        shifts in order of start and postings in file order. Nobody on shift → ``{}``."""
        roles: dict[int, list[str]] = {}
        for s in self.shifts:
            if t in s:
                for posting in s.crew:
                    for pid in posting.people:
                        held = roles.setdefault(pid, [])
                        held.extend(r for r in posting.roles if r not in held)
        return {pid: tuple(r) for pid, r in roles.items()}

    def on_shift_any(self, *ts: int) -> dict[int, tuple[str, ...]]:
        """Everyone on shift at any of the instants ``ts`` (Q1: ``t_event`` and ``t_recorded``),
        each with the union of their roles (Q6). Instants are taken in the order given."""
        roles: dict[int, list[str]] = {}
        for t in ts:
            for pid, held_at_t in self.on_shift(t).items():
                held = roles.setdefault(pid, [])
                held.extend(r for r in held_at_t if r not in held)
        return {pid: tuple(r) for pid, r in roles.items()}
