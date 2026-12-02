"""Shift list: who was on shift, and in which roles (design, "Shift list"; dev-plan step 3).

One YAML file per shift, under ``$ORCHESTRA_SHIFTLIST``:

    start: 2040-03-01T07:00
    end:   2040-03-01T15:00
    timezone: Europe/Zurich
    crew:
      - roles:  [DQM shifter, DCS shifter]
        people: [123456]

The real shift list never leaves its machine (operations-orchestra/CLAUDE.md). Only the
synthetic ``tests/fixtures/shiftlist.example/`` is tracked.
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import yaml

from anonymizer._yamlfile import DataFileError, YamlFile
from anonymizer.people import PeopleDirectory

__all__ = ["ENV", "Posting", "Shift", "ShiftFileError", "ShiftList"]

ENV = "ORCHESTRA_SHIFTLIST"


class ShiftFileError(DataFileError):
    """A shift file (or the shift-list folder) is invalid. Start-up stops: a silently skipped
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
    """One shift file: its local window, its time zone and its crew."""
    path: Path
    start: datetime
    end: datetime
    timezone: str
    crew: tuple[Posting, ...]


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
    fields = _fields(file, file.root, FIELDS, "a shift file")
    start, end = _local_time(file, fields["start"]), _local_time(file, fields["end"])
    timezone = _timezone(file, fields["timezone"])
    if not start < end:
        raise file.error(fields["end"], f"start must be before end ({start:%Y-%m-%dT%H:%M} >= {end:%Y-%m-%dT%H:%M})")
    crew = tuple(_posting(file, p, people) for p in _list(file, fields["crew"], "crew"))
    return Shift(path, start, end, timezone, crew)


class ShiftList:
    """Every shift, read once at start-up."""

    def __init__(self, shifts):
        self.shifts: tuple[Shift, ...] = tuple(sorted(shifts, key=lambda s: (s.start, str(s.path))))

    @classmethod
    def load(cls, people: PeopleDirectory, path: os.PathLike | str | None = None) -> "ShiftList":
        """Read every ``*.yaml`` file under ``path`` (default ``$ORCHESTRA_SHIFTLIST``), in
        subfolders too. Any invalid file stops start-up."""
        if path is None:
            path = os.environ.get(ENV)
            if not path:
                raise ShiftFileError(f"${ENV}", 0, f"no shift-list folder given and ${ENV} is not set")
        folder = Path(path)
        if not folder.is_dir():
            raise ShiftFileError(folder, 0, "not a folder")
        files = sorted(p for p in folder.rglob("*.yaml") if p.is_file())
        if not files:
            raise ShiftFileError(folder, 0, "no *.yaml shift files in this folder")
        return cls(_read_shift(p, people) for p in files)
