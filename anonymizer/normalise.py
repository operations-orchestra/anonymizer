"""Normalisation: the folded form names and text are compared in (design, "Matching"; dev-plan step 4).

Folding is NFKC, case-folding, and accent stripping, so José, JOSÉ and Jose compare equal.
Folding can change the length of the text (ß → ss, ﬁ → fi, e + U+0301 → e), so each folded
character keeps the span of original characters it came from: matches found in the folded text
are mapped back to the original with ``Normalised.to_original``.

Hyphens and white space are the same: any run of them folds to one space, so Li-Hua,
Li Hua and "Li - Hua" compare equal. A soft hyphen is dropped.

Text is folded in clusters: a character with the combining marks that follow it (é written as
e + U+0301, ｶ followed by the half-width voiced mark ﾞ), so NFKC composes them as it would in the
whole string. Every folded character maps to its whole cluster. This differs from folding the
whole string only where NFKC composes across clusters (conjoining Hangul jamo).
"""
from __future__ import annotations

import unicodedata
from dataclasses import dataclass

__all__ = [
    "JOINERS", "PARTICLES", "Normalised", "family_parts", "normalise", "particle_forms", "variant_forms",
]

# German transliterations, written as the extra variant forms of a name (Müller → Mueller).
_TRANSLITERATIONS = {"ü": "ue", "ö": "oe", "ä": "ae", "ß": "ss"}

# Name particles, folded: optional at the start of a family name (van der Berg = Berg). Multi-word
# particles (van der, de la) are runs of these words.
PARTICLES = frozenset({
    "al", "el", "bin", "bint", "ibn", "ben",
    "van", "von", "der", "den", "de", "del", "della", "di", "da", "das", "dos", "du", "des",
    "la", "las", "los", "le", "ter", "ten", "zu", "zum", "zur",
})

# Words that join two family names (Ortega y Gasset, Silva e Santos, Puig i Cadafalch).
JOINERS = frozenset({"y", "e", "i"})

# Hyphens folded to a space, like white space (hyphen-minus, hyphen, non-breaking hyphen,
# figure dash, en dash, small and full-width hyphen-minus).
_HYPHENS = frozenset("-\u2010\u2011\u2012\u2013\ufe63\uff0d")
_SOFT_HYPHEN = "\u00ad"

# Letters with no Unicode decomposition that a reader treats as accented Latin letters.
_EXTRA_FOLDS = {"ø": "o", "ł": "l", "đ": "d", "ħ": "h", "ı": "i", "æ": "ae", "œ": "oe"}


def _is_accent(ch: str) -> bool:
    """A combining diacritic. Other combining marks (Indic vowel signs, …) are part of the letter."""
    cp = ord(ch)
    return (0x0300 <= cp <= 0x036F or 0x1AB0 <= cp <= 0x1AFF or 0x1DC0 <= cp <= 0x1DFF
            or 0x20D0 <= cp <= 0x20FF or 0xFE20 <= cp <= 0xFE2F)


def _fold(chunk: str) -> str:
    if chunk in _HYPHENS or chunk.isspace():
        return " "
    if chunk == _SOFT_HYPHEN:
        return ""
    out = unicodedata.normalize("NFKD", chunk)
    out = "".join(c for c in out if not _is_accent(c)).casefold()
    out = unicodedata.normalize("NFKD", out)            # case-folding can bring accents back (İ → i̇)
    out = "".join(_EXTRA_FOLDS.get(c, c) for c in out if not _is_accent(c))
    return unicodedata.normalize("NFKC", out)


@dataclass(frozen=True)
class Normalised:
    """Folded text, and for each folded character the original span ``[starts[i], ends[i])``."""

    text: str
    starts: tuple[int, ...]
    ends: tuple[int, ...]
    original_length: int

    def to_original(self, start: int, end: int) -> tuple[int, int]:
        """The original span that the folded span ``[start, end)`` came from.

        A folded span that starts or ends inside an expanded character (the "i" of ﬁ) widens to
        the whole original character.
        """
        if not 0 <= start <= end <= len(self.text):
            raise ValueError(f"span [{start}, {end}) is not inside the folded text (length {len(self.text)})")
        if start == end:
            at = self.starts[start] if start < len(self.text) else self.original_length
            return at, at
        return self.starts[start], self.ends[end - 1]


def _combines(ch: str) -> bool:
    """True when ``ch`` attaches to the character before it (its decomposition starts with a mark)."""
    decomposed = unicodedata.normalize("NFKD", ch)
    return bool(decomposed) and unicodedata.combining(decomposed[0]) != 0


def _clusters(text: str):
    """(start, end) of each base character with the combining characters that follow it."""
    start = 0
    for i in range(1, len(text) + 1):
        if i == len(text) or not _combines(text[i]):
            if start < i:
                yield start, i
            start = i


def normalise(text: str) -> Normalised:
    out: list[str] = []
    starts: list[int] = []
    ends: list[int] = []
    for start, end in _clusters(text):
        folded = _fold(text[start:end])
        if folded == " " and out and out[-1].endswith(" "):
            ends[-1] = end                              # one space for the whole run
            continue
        out.append(folded)
        starts.extend([start] * len(folded))
        ends.extend([end] * len(folded))
    return Normalised("".join(out), tuple(starts), tuple(ends), len(text))


def variant_forms(name: str) -> frozenset[str]:
    """The folded forms of a directory name: as written, and with ü→ue, ö→oe, ä→ae, ß→ss.

    Folding alone turns Müller into muller; text that writes Mueller folds to mueller, so that
    form is generated too. Every form is folded, ready to compare with ``normalise(text).text``.
    """
    lowered = unicodedata.normalize("NFC", name).casefold()
    transliterated = "".join(_TRANSLITERATIONS.get(c, c) for c in lowered)
    return frozenset({normalise(name).text, normalise(transliterated).text})


def particle_forms(family: str) -> frozenset[str]:
    """The folded forms of a family name, with and without its leading particles.

    Every form from ``variant_forms`` is kept whole, and also without the run of particles it
    starts with (van der Berg → berg, al-Rashid → rashid), unless nothing would be left. Meant
    for family names only: a given name such as Al must not lose its first word.
    """
    forms: set[str] = set()
    for form in variant_forms(family):
        forms.add(form)
        words = form.split(" ")
        i = 0
        while i < len(words) - 1 and words[i] in PARTICLES:
            i += 1
        if i:
            forms.add(" ".join(words[i:]))
    return frozenset(forms)


def family_parts(family: str) -> frozenset[str]:
    """The single family names inside a compound one, folded: Espinoza García → espinoza, garcia.

    Spanish and Portuguese names carry two family names, but a log usually writes only one
    (Espinoza, or Santos). Each form from ``variant_forms`` is split on spaces (hyphens fold to
    spaces), and particles and joining words are dropped wherever they stand: Silva dos Santos →
    silva, santos; Ortega y Gasset → ortega, gasset. A simple name gives itself. A form with
    nothing left (De) is kept whole. Meant for family names only.
    """
    parts: set[str] = set()
    for form in variant_forms(family):
        words = [w for w in form.split(" ") if w and w not in PARTICLES and w not in JOINERS]
        parts.update(words or [form])
    return frozenset(parts)
