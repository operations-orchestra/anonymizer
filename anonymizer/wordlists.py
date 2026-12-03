"""Word lists: words a name can collide with (design, "Ambiguous hits"; dev-plan Q3, Q15, step 5).

Three tracked lists in ``data/``: ``jargon.txt`` (detector and operations terms, kept by the team),
``common_en.txt`` (a frozen English list, source and license in its header) and ``name_words.txt``
(given and family names that are English words but missing from ``common_en.txt``, such as Victor,
Dean and June: Q60 a, step 24). One entry per
line; ``#`` starts a comment. The loader folds every entry with ``normalise``, so the set compares
directly with the folded forms the variants and the matcher use.
"""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from anonymizer.normalise import normalise

__all__ = ["COMMON_EN", "JARGON", "NAME_WORDS", "common_words", "jargon_terms", "load_word_lists"]

DATA = Path(__file__).resolve().parent / "data"
JARGON = DATA / "jargon.txt"
COMMON_EN = DATA / "common_en.txt"
NAME_WORDS = DATA / "name_words.txt"


def load_word_lists(*paths: Path) -> frozenset[str]:
    """The folded forms of every entry in ``paths``, as one set. Entries that fold to nothing are skipped."""
    words: set[str] = set()
    for path in paths:
        for line in Path(path).read_text(encoding="utf-8").splitlines():
            folded = normalise(line.split("#", 1)[0]).text.strip()
            if folded:
                words.add(folded)
    return frozenset(words)


@lru_cache(maxsize=1)
def common_words() -> frozenset[str]:
    """The tracked jargon, English and name-word lists, loaded once."""
    return load_word_lists(JARGON, COMMON_EN, NAME_WORDS)


@lru_cache(maxsize=1)
def jargon_terms() -> frozenset[str]:
    """The entries of ``jargon.txt`` as written, not folded: Pass 2 compares a model's span with
    them case-sensitively (dev-plan Q39), so OSCAR the simulation does not hide Oscar the person."""
    terms = (line.split("#", 1)[0].strip() for line in JARGON.read_text(encoding="utf-8").splitlines())
    return frozenset(t for t in terms if t)
