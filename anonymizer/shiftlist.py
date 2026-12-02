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

import yaml

from anonymizer._yamlfile import DataFileError, YamlFile
from anonymizer.people import PeopleDirectory

__all__ = ["ShiftFileError", "ShiftList", "Shift", "ENV"]

ENV = "ORCHESTRA_SHIFTLIST"


class ShiftFileError(DataFileError):
    """A shift file (or the shift-list folder) is invalid. Start-up stops: a silently skipped
    shift would leak names (design, "Validation"). The message starts with ``<path>:<line>:``."""


@dataclass(frozen=True)
class Shift:
    """One shift file."""
    path: Path
    start: datetime
    end: datetime


def _read_shift(path: Path, people: PeopleDirectory) -> Shift:
    file = YamlFile(path, ShiftFileError)
    if not isinstance(file.root, yaml.MappingNode):
        raise file.error(file.root, "a shift file must be a mapping")
    values = {file.value(k): v for k, v in file.root.value}
    return Shift(path, datetime.fromisoformat(values["start"].value),
                 datetime.fromisoformat(values["end"].value))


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
