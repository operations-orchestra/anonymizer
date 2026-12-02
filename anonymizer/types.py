"""Types shared by Pass 1 and Pass 2 (dev-plan Q8).

Every offset indexes the record's original text, never Pass 1's rewritten text, so spans from
both passes can be merged and applied right to left on the original (dev-plan step 8).
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

Kind = Literal["name", "initials", "email", "login"]
KINDS: frozenset[str] = frozenset({"name", "initials", "email", "login"})

REASONS: frozenset[str] = frozenset({
    "exact",           # an exact variant of someone on shift
    "fuzzy",           # within the Damerau-Levenshtein limit (Q4)
    "ambiguous-word",  # a fuzzy hit that is also a common or jargon word: a hint
    "common-word",     # an exact common-word hit at a sentence start or in all caps (Q15): a hint
    "short",           # a name of 3 characters or fewer, whole word, case-sensitive
    "shared-name",     # one form, several people on shift
    "overlap",         # lost to a longer or more leftward match (Q7): a hint
    "model",           # found by Pass 2
})


@dataclass(frozen=True)
class Span:
    """A substring of the original text that names a person, or might."""

    start: int                         # offset in the original text, inclusive
    end: int                           # offset in the original text, exclusive
    text: str                          # original[start:end]
    kind: Kind                         # name, initials, email or login
    reason: str                        # why it matched; one of REASONS
    person_ids: tuple[str, ...] = ()   # directory ids it may belong to; empty when unknown

    def __post_init__(self) -> None:
        if self.kind not in KINDS:
            raise ValueError(f"Span kind {self.kind!r} is not one of {sorted(KINDS)}")
        if self.reason not in REASONS:
            raise ValueError(f"Span reason {self.reason!r} is not one of {sorted(REASONS)}")
        if not (0 <= self.start < self.end and self.end - self.start == len(self.text)):
            raise ValueError(f"Span offsets [{self.start}, {self.end}) do not fit text {self.text!r}")
        object.__setattr__(self, "person_ids", tuple(self.person_ids))


@dataclass(frozen=True)
class Pass1Result:
    """What Pass 1 hands to Pass 2 and to the replacement step (Q8)."""

    text: str                          # the text with every replaced span rewritten
    replaced: tuple[Span, ...]         # spans Pass 1 replaced, in the original text
    hints: tuple[Span, ...]            # uncertain spans left for Pass 2, in the original text

    def __post_init__(self) -> None:
        for name in ("replaced", "hints"):
            spans = tuple(getattr(self, name))
            if not all(isinstance(s, Span) for s in spans):
                raise TypeError(f"Pass1Result.{name} must hold only Span objects")
            object.__setattr__(self, name, spans)
