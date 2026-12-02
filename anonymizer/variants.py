"""Variants: the forms a person on shift can be written in (design, "Pass 1"; dev-plan step 6).

``person_variants(person, words)`` lists every form the matcher looks for. Forms are folded
with ``normalise``, ready to compare with ``normalise(text).text``.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable

from anonymizer.normalise import normalise, particle_forms, variant_forms
from anonymizer.people import Person
from anonymizer.types import Kind

__all__ = ["Variant", "person_variants", "variants"]


@dataclass(frozen=True)
class Variant:
    """One form of one person's name, login or e-mail, and how the matcher may use it."""

    form: str              # folded form
    kind: Kind             # name, initials, email or login
    person_id: int         # directory id
    fuzzy_ok: bool = False
    short: bool = False
    common_word: bool = False


def _given_forms(given: str) -> set[str]:
    """The folded given names as written (spaced: hyphens fold to spaces) and joined."""
    out: set[str] = set()
    for form in variant_forms(given):
        out.add(form)
        out.add(form.replace(" ", ""))
    return out


def person_variants(person: Person, words: frozenset[str]) -> frozenset[Variant]:
    found: set[tuple[str, str]] = set()

    def add(form: str, kind: str = "name") -> None:
        found.add((form, kind))

    givens = _given_forms(person.givenname)
    families = particle_forms(person.familyname)
    for g in givens:
        for f in families:
            add(f"{g} {f}")
            add(f"{f} {g}")
            add(f"{f}, {g}")
    return frozenset(Variant(form, kind, person.id) for form, kind in found)


def variants(people: Iterable[Person], words: frozenset[str]) -> tuple[Variant, ...]:
    out: set[Variant] = set()
    for p in people:
        out |= person_variants(p, words)
    return tuple(sorted(out, key=lambda v: (v.person_id, v.form, v.kind)))
