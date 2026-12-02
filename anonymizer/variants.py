"""Variants: the forms a person on shift can be written in (design, "Pass 1"; dev-plan step 6).

``person_variants(person, words)`` lists every form the matcher looks for, for one person:

- both name orders, given names spaced (Li-Hua folds to "li hua") or joined, "Family, Given";
- initial plus family name (L. Yu, L.H. Yu), and given name plus initial (Li Hua Y.);
- the given name alone, each given name alone, the family name alone with and without its
  particles (van der Berg, Berg), and each of its ``family_parts`` (Espinoza García → García);
- nicknames alone and with the family name; spellings and aliases; logins and e-mails.

Every form is folded with ``normalise``, ready to compare with ``normalise(text).text``, except
**short** forms (3 characters or fewer: Yu, Mo, JD): those keep the directory's capitalisation,
because the matcher compares them whole-word and case-sensitively in the original text.

Initials are never generated alone; a nickname written as initials (JD, J.D.) has kind
``initials``. ``fuzzy_ok`` marks single given or family tokens of 5 or more characters (Q4);
everything from the overlay, logins and e-mails is exact. ``common_word`` marks a form in the
jargon or English list.
"""
from __future__ import annotations

import unicodedata
from dataclasses import dataclass
from typing import Iterable

from anonymizer.normalise import family_parts, normalise, particle_forms, variant_forms
from anonymizer.people import Person
from anonymizer.types import Kind
from anonymizer.wordlists import common_words

__all__ = ["Variant", "person_variants", "variants"]


@dataclass(frozen=True)
class Variant:
    """One form of one person's name, login or e-mail, and how the matcher may use it."""

    form: str              # folded form; for a short form, the directory's spelling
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


def _is_initials(nickname: str) -> bool:
    """A nickname written as initials: 1 to 4 capital letters, with or without dots and spaces
    (JD, J.D., J. D., JPM). Initials are never generated (design: HB, HE, HF, HO are detectors)."""
    letters = nickname.replace(".", "").replace(" ", "")
    return 0 < len(letters) <= 4 and letters.isalpha() and letters.isupper()


def _initial_forms(letters: list[str]) -> set[str]:
    """One or more initials as they are written: L, L. ; LH, L.H., L. H., L H."""
    if len(letters) == 1:
        return {letters[0], letters[0] + "."}
    return {"".join(letters), "".join(c + "." for c in letters),
            " ".join(c + "." for c in letters), " ".join(letters)}


def _given_initials(given: str) -> set[str]:
    """Initials of the first given name, and of all given names when there are several."""
    out: set[str] = set()
    for form in variant_forms(given):
        letters = [w[0] for w in form.split(" ") if w]
        out |= _initial_forms(letters[:1])
        if len(letters) > 1:
            out |= _initial_forms(letters)
    return out


FUZZY_MIN = 5  # a given or family token this long or longer may match fuzzily (Q4)
SHORT = 3  # a form of this many characters or fewer is matched whole-word, case-sensitively


def _is_short(form: str) -> bool:
    """3 characters or fewer, in a script with capital letters. A form with no cased letter (余丽华)
    has no capitalisation to keep, so it stays an ordinary exact form."""
    return len(form) <= SHORT and any(c.islower() for c in form)


def _directory_spellings(person: Person) -> dict[str, set[str]]:
    """For each folded word of the person's entries, the words as the directory writes them."""
    out: dict[str, set[str]] = {}
    sources = (person.givenname, person.familyname) + person.nicknames + person.spellings \
        + person.aliases + person.logins
    for source in sources:
        for word in {source.strip(), *_words(source)}:
            for folded in variant_forms(word):
                out.setdefault(folded, set()).add(unicodedata.normalize("NFC", word))
    return out


def _words(source: str) -> list[str]:
    """The words of a directory entry, split where normalisation puts a space (hyphens, spaces)."""
    folded = normalise(source)
    out, start = [], 0
    for i, ch in enumerate(folded.text + " "):
        if ch == " ":
            if start < i:
                a, b = folded.to_original(start, i)
                out.append(source[a:b])
            start = i + 1
    return out


def person_variants(person: Person, words: frozenset[str] | None = None) -> frozenset[Variant]:
    """Every variant of one person. ``words`` are the folded common and jargon words that set
    ``common_word``; ``None`` means the tracked lists (``wordlists.common_words()``)."""
    if words is None:
        words = common_words()
    found: dict[tuple[str, str], bool] = {}   # (form, kind) -> a given or family token (Q4)

    def add(form: str, kind: str = "name", token: bool = False) -> None:
        found[form, kind] = found.get((form, kind), False) or token

    givens = _given_forms(person.givenname)
    families = particle_forms(person.familyname)
    for g in givens:
        for f in families:
            add(f"{g} {f}")
            add(f"{f} {g}")
            add(f"{f}, {g}")
            add(f"{g} {f[0]}")
            add(f"{g} {f[0]}.")
    for i in _given_initials(person.givenname):
        for f in families:
            add(f"{i} {f}")
    for g in givens:
        add(g, token=" " not in g)
        for word in g.split(" "):
            add(word, token=True)
    for f in families | family_parts(person.familyname):
        add(f, token=" " not in f)
    for nick in person.nicknames:
        for n in variant_forms(nick):
            add(n, "initials" if _is_initials(nick) else "name")
            for f in families:
                add(f"{n} {f}")
    for name in person.spellings + person.aliases:
        for n in variant_forms(name):
            add(n)
    for login in person.logins:
        add(normalise(login).text, "login")
    for email in person.emails:
        add(normalise(email).text, "email")

    spellings = _directory_spellings(person)
    out: set[Variant] = set()
    for (form, kind), token in found.items():
        if _is_short(form):
            for cased in spellings.get(form, {form}):
                out.add(Variant(cased, kind, person.id, short=True, common_word=form in words))
        else:
            out.add(Variant(form, kind, person.id, fuzzy_ok=token and len(form) >= FUZZY_MIN,
                            common_word=form in words))
    return frozenset(out)


def variants(people: Iterable[Person], words: frozenset[str] | None = None) -> tuple[Variant, ...]:
    """The variants of everyone in ``people``, in a stable order (person id, form, kind)."""
    if words is None:
        words = common_words()
    out: set[Variant] = set()
    for p in people:
        out |= person_variants(p, words)
    return tuple(sorted(out, key=lambda v: (v.person_id, v.form, v.kind)))
