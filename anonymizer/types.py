"""Types shared by Pass 1 and Pass 2 (dev-plan Q8).

Two texts, two coordinate systems (dev-plan Q22). Pass 1 rewrites the original text; Pass 2
reads only that rewritten text, so names Pass 1 replaced never reach the model.

- ``Pass1Result.replaced`` indexes the **original** text: Pass 1 applied them to it.
- ``Pass1Result.hints`` and Pass 2's spans index the **rewritten** text, ``Pass1Result.text``.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

Kind = Literal["name", "initials", "email", "login", "phone"]
KINDS: frozenset[str] = frozenset({"name", "initials", "email", "login", "phone"})

REASONS: frozenset[str] = frozenset({
    "exact",           # an exact variant of someone on shift
    "fuzzy",           # within the Damerau-Levenshtein limit (Q4)
    "ambiguous-word",  # a fuzzy hit that is also a common or jargon word: a hint
    "common-word",     # an exact common-word hit at a sentence start or in all caps (Q15): a hint
    "short",           # a name of 3 characters or fewer, whole word, case-sensitive
    "shared-name",     # one form, several people on shift
    "overlap",         # lost to a longer or more leftward match (Q7): a hint
    "pattern",         # an e-mail address that belongs to no one on shift, or a phone number (Q46)
    "model",           # found by Pass 2
})


@dataclass(frozen=True)
class Span:
    """A substring of the original text that names a person, or might, or a phone number."""

    start: int                         # offset in the text it was found in, inclusive
    end: int                           # offset in that text, exclusive
    text: str                          # that text[start:end]
    kind: Kind                         # name, initials, email, login or phone
    reason: str                        # why it matched; one of REASONS
    person_ids: tuple[int, ...] = ()   # directory ids it may belong to; empty when unknown

    def __post_init__(self) -> None:
        if self.kind not in KINDS:
            raise ValueError(f"Span kind {self.kind!r} is not one of {sorted(KINDS)}")
        if self.reason not in REASONS:
            raise ValueError(f"Span reason {self.reason!r} is not one of {sorted(REASONS)}")
        if not (0 <= self.start < self.end and self.end - self.start == len(self.text)):
            raise ValueError(f"Span offsets [{self.start}, {self.end}) do not fit text {self.text!r}")
        ids = tuple(self.person_ids)
        if not all(type(i) is int for i in ids):
            raise TypeError(f"Span person_ids {ids!r} must be directory ids (int)")
        object.__setattr__(self, "person_ids", ids)


@dataclass(frozen=True)
class Pass1Result:
    """What Pass 1 hands to Pass 2 (Q8, Q22). Pass 2 reads ``text``, never the original."""

    text: str                          # the original text with every replaced span rewritten
    replaced: tuple[Span, ...]         # spans Pass 1 replaced, offsets in the original text
    hints: tuple[Span, ...]            # uncertain spans left for Pass 2, offsets in ``text``

    def __post_init__(self) -> None:
        for name in ("replaced", "hints"):
            spans = tuple(getattr(self, name))
            if not all(isinstance(s, Span) for s in spans):
                raise TypeError(f"Pass1Result.{name} must hold only Span objects")
            object.__setattr__(self, name, spans)
        for h in self.hints:
            if self.text[h.start:h.end] != h.text:
                raise ValueError(f"hint {h.text!r} at [{h.start}, {h.end}) does not fit the rewritten text")
