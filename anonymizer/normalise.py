"""Normalisation: the folded form names and text are compared in (design, "Matching"; dev-plan step 4).

Folding is NFKC, case-folding, and accent stripping, so José, JOSÉ and Jose compare equal.
"""
from __future__ import annotations

import unicodedata
from dataclasses import dataclass

__all__ = ["Normalised", "normalise"]

# Letters with no Unicode decomposition that a reader treats as accented Latin letters.
_EXTRA_FOLDS = {"ø": "o", "ł": "l", "đ": "d", "ħ": "h", "ı": "i", "æ": "ae", "œ": "oe"}


def _is_accent(ch: str) -> bool:
    """A combining diacritic. Other combining marks (Indic vowel signs, …) are part of the letter."""
    cp = ord(ch)
    return (0x0300 <= cp <= 0x036F or 0x1AB0 <= cp <= 0x1AFF or 0x1DC0 <= cp <= 0x1DFF
            or 0x20D0 <= cp <= 0x20FF or 0xFE20 <= cp <= 0xFE2F)


def _fold(chunk: str) -> str:
    out = unicodedata.normalize("NFKD", chunk)
    out = "".join(c for c in out if not _is_accent(c)).casefold()
    out = unicodedata.normalize("NFKD", out)            # case-folding can bring accents back (İ → i̇)
    out = "".join(_EXTRA_FOLDS.get(c, c) for c in out if not _is_accent(c))
    return unicodedata.normalize("NFKC", out)


@dataclass(frozen=True)
class Normalised:
    """Folded text."""

    text: str


def normalise(text: str) -> Normalised:
    return Normalised(_fold(text))
