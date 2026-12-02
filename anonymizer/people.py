"""People: who can be named in a record (design, "People"; dev-plan step 2).

A ``PeopleDirectory`` gives, for each directory id, the official ``familyname``,
``givenname``, ``emails`` and ``logins``. A local overlay adds what no official directory
holds: ``nicknames``, ``spellings`` and ``aliases``. The directory is a snapshot kept in
memory only (Q13).
"""
from __future__ import annotations

import dataclasses
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Iterator, Protocol, runtime_checkable

import yaml

__all__ = ["PeopleDirectory", "PeopleFileError", "Person", "YamlPeopleDirectory"]


def _names(field: str, values) -> tuple[str, ...]:
    if isinstance(values, (str, bytes)) or not hasattr(values, "__iter__"):
        raise TypeError(f"{field} must be a list of strings, not {type(values).__name__}")
    out = tuple(values)
    for v in out:
        if not isinstance(v, str):
            raise TypeError(f"{field} must hold strings, not {type(v).__name__}")
        if not v.strip():
            raise ValueError(f"{field} holds an empty string")
    return out


@dataclass(frozen=True)
class Person:
    """One person in the directory, plus their overlay entries. All collections are tuples."""
    id: int
    familyname: str
    givenname: str
    emails: tuple[str, ...] = ()
    logins: tuple[str, ...] = ()
    nicknames: tuple[str, ...] = ()
    spellings: tuple[str, ...] = ()
    aliases: tuple[str, ...] = ()

    def __post_init__(self):
        if not isinstance(self.id, int) or isinstance(self.id, bool):
            raise TypeError(f"id must be an int, not {type(self.id).__name__}")
        for field in ("familyname", "givenname"):
            value = getattr(self, field)
            if not isinstance(value, str):
                raise TypeError(f"{field} must be a string, not {type(value).__name__}")
            if not value.strip():
                raise ValueError(f"{field} is empty")
        for field in ("emails", "logins", "nicknames", "spellings", "aliases"):
            object.__setattr__(self, field, _names(field, getattr(self, field)))


@runtime_checkable
class PeopleDirectory(Protocol):
    """One implementation per collaboration, backed by its authoritative list (design, "People")."""

    def get(self, id: int) -> Person:
        """The person with this directory id. Raises ``KeyError`` for an unknown id."""
        ...

    def ids(self) -> frozenset[int]:
        """Every id in the current snapshot."""
        ...

    def refresh(self) -> None:
        """Replace the snapshot with a fresh read of the source. Interface only for now (Q13):
        nothing calls it on a schedule yet."""
        ...


# --- YAML files --------------------------------------------------------------------------

DIRECTORY_FIELDS = ("familyname", "givenname", "emails", "logins")
OVERLAY_FIELDS = ("nicknames", "spellings", "aliases")
REQUIRED_FIELDS = ("familyname", "givenname")


class PeopleFileError(ValueError):
    """A people or overlay file is invalid. Start-up stops: a silently skipped entry would leak
    names (design, "Validation"). The message starts with ``<path>:<line>:``."""

    def __init__(self, path: os.PathLike | str, line: int, message: str):
        self.path, self.line, self.message = Path(path), line, message
        super().__init__(f"{self.path}:{line}: {message}")


class _File:
    """One YAML file, read as a node tree so that every error can name its line."""

    def __init__(self, path: os.PathLike | str):
        self.path = Path(path)
        self._loader = yaml.SafeLoader(self.path.read_text(encoding="utf-8"))
        try:
            self.root = self._loader.get_single_node()
        except yaml.YAMLError as e:
            mark = getattr(e, "problem_mark", None) or getattr(e, "context_mark", None)
            raise PeopleFileError(self.path, mark.line + 1 if mark else 1, f"invalid YAML: {e}") from None

    def error(self, node, message: str) -> PeopleFileError:
        return PeopleFileError(self.path, node.start_mark.line + 1 if node is not None else 1, message)

    def value(self, node):
        return self._loader.construct_object(node, deep=True)

    def entries(self) -> Iterator[tuple[int, yaml.Node, yaml.Node]]:
        """(id, key node, value node) for every top-level entry, each value a mapping."""
        if not isinstance(self.root, yaml.MappingNode):
            raise self.error(self.root, "the file must be a mapping from directory id to entry")
        seen: set[int] = set()
        for key, value in self.root.value:
            pid = self.value(key)
            if not isinstance(pid, int) or isinstance(pid, bool):
                raise self.error(key, f"directory id must be an integer, not {pid!r}")
            if pid in seen:
                raise self.error(key, f"duplicate directory id {pid}")
            seen.add(pid)
            if not isinstance(value, yaml.MappingNode):
                raise self.error(value, f"the entry for id {pid} must be a mapping")
            yield pid, key, value

    def fields(self, pid: int, entry: yaml.MappingNode, allowed: tuple[str, ...]) -> dict:
        out: dict = {}
        for key, value in entry.value:
            name = self.value(key)
            if name not in allowed:
                raise self.error(key, f"unknown field {name!r} for id {pid}; allowed: {', '.join(allowed)}")
            if name in out:
                raise self.error(key, f"duplicate field {name!r} for id {pid}")
            out[name] = (self.value(value), value)
        return out


def _person(file: _File, pid: int, key, values: dict) -> Person:
    for name in REQUIRED_FIELDS:
        if name not in values:
            raise file.error(key, f"missing field {name!r} for id {pid}")
    return _build(file, pid, key, values, lambda **kw: Person(id=pid, **kw))


def _build(file: _File, pid: int, key, values: dict, make):
    """Call ``make`` with the field values; a rejected value is reported at its own line."""
    try:
        return make(**{name: v for name, (v, _) in values.items()})
    except (TypeError, ValueError) as e:
        node = next((n for name, (_, n) in values.items() if name in str(e).split()), key)
        raise file.error(node, f"id {pid}: {e}") from None


def _read_directory(path: os.PathLike | str) -> dict[int, Person]:
    file = _File(path)
    return {pid: _person(file, pid, key, file.fields(pid, entry, DIRECTORY_FIELDS))
            for pid, key, entry in file.entries()}


def _apply_overlay(people: dict[int, Person], path: os.PathLike | str) -> dict[int, Person]:
    """Add each overlay entry's nicknames, spellings and aliases to that person. An id that is
    not in the directory stops start-up (Q12)."""
    file = _File(path)
    out = dict(people)
    if file.root is None:  # an empty overlay adds nothing, and hides nothing
        return out
    for pid, key, entry in file.entries():
        if pid not in people:
            raise file.error(key, f"overlay id {pid} is not in the people directory")
        values = file.fields(pid, entry, OVERLAY_FIELDS)
        out[pid] = _build(file, pid, key, values, lambda **kw: dataclasses.replace(people[pid], **kw))
    return out


class YamlPeopleDirectory:
    """A ``PeopleDirectory`` read from one YAML file and an optional overlay, for tests and toy
    experiments (Q13)."""

    def __init__(self, path: os.PathLike | str, overlay: os.PathLike | str | None = None):
        self.path = Path(path)
        self.overlay = Path(overlay) if overlay is not None else None
        self._people: dict[int, Person] = {}
        self.refresh()

    def get(self, id: int) -> Person:
        return self._people[id]

    def ids(self) -> frozenset[int]:
        return frozenset(self._people)

    def refresh(self) -> None:
        """Read both files again. On any error the old snapshot stays and the error is raised."""
        people = _read_directory(self.path)
        if self.overlay is not None:
            people = _apply_overlay(people, self.overlay)
        self._people = people
