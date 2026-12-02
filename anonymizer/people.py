"""People: who can be named in a record (design, "People"; dev-plan step 2).

A ``PeopleDirectory`` gives, for each directory id, the official ``familyname``,
``givenname``, ``emails`` and ``logins``. A local overlay adds what no official directory
holds: ``nicknames``, ``spellings`` and ``aliases``. The directory is a snapshot kept in
memory only (Q13).
"""
from __future__ import annotations

from dataclasses import dataclass

__all__ = ["Person"]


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
